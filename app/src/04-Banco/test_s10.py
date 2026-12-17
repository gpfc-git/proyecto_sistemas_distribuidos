import asyncio
import json
import sqlite3
import sys
import threading
from contextlib import closing, nullcontext
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from fastapi import FastAPI

from app.comun import cliente, db

s10 = import_module("app.src.04-Banco.s10")
dominio = import_module("app.src.04-Banco.dominio")
COLAS = ("outbox", "avisos")


@pytest.fixture
def banco(tmp_path, monkeypatch):
    config = SimpleNamespace(DB_RUTA=str(tmp_path / "banco.db"))
    spec = spec_from_file_location("db_aislada", db.__file__)
    aislada = module_from_spec(spec)
    spec.loader.exec_module(aislada)
    aislada.config = config
    aislada.crear_esquema(dominio.ESQUEMA)
    trazas = []
    abrir = aislada.conectar

    def conectar():
        c = abrir()
        c.set_trace_callback(trazas.append)
        return c

    aislada.conectar = conectar
    llamada = Mock(return_value=SimpleNamespace(status_code=200))
    reloj = SimpleNamespace(ahora=1000)
    monkeypatch.setattr(s10, "db", aislada)
    monkeypatch.setattr(s10, "config", config)
    monkeypatch.setattr(
        s10, "cliente", SimpleNamespace(llamar=llamada, CircuitoAbierto=cliente.CircuitoAbierto)
    )
    monkeypatch.setattr(s10, "time", SimpleNamespace(time=lambda: reloj.ahora))
    return SimpleNamespace(db=aislada, http=llamada, reloj=reloj, trazas=trazas)


def preparar(banco, cola, destinos, intentos=0):
    with banco.db.transaccion() as c:
        for i, destino in enumerate(destinos):
            clave, cuerpo = f"k{i}", json.dumps({"n": i})
            if cola == "outbox":
                c.execute(
                    "INSERT INTO outbox(id,destino,tipo,cuerpo,intentos) VALUES(?,?,'prueba',?,?)",
                    (clave, destino, cuerpo, intentos),
                )
            else:
                c.execute(
                    "INSERT INTO avisos(clave,cuerpo,intentos) VALUES(?,?,?)", (clave, cuerpo, intentos)
                )
    banco.trazas.clear()


def estados(banco, cola):
    columna = "enviado" if cola == "outbox" else "estado"
    with banco.db.lectura() as c:
        return [tuple(f) for f in c.execute(f"SELECT {columna},intentos,proximo FROM {cola} ORDER BY rowid")]


@pytest.mark.parametrize("cola", COLAS)
def test_una_transaccion_por_lote_y_http_fuera_del_bloqueo(banco, cola):
    preparar(banco, cola, ["hacienda"] * (s10.LOTE + 1))

    def enviar(*args, **kwargs):
        with closing(sqlite3.connect(s10.config.DB_RUTA, timeout=0)) as otro:
            otro.execute("BEGIN IMMEDIATE")
            otro.rollback()
        return SimpleNamespace(status_code=202)

    banco.http.side_effect = enviar
    s10.enviar_lote(cola)
    assert banco.http.call_count == s10.LOTE
    assert banco.trazas.count("BEGIN IMMEDIATE") == banco.trazas.count("COMMIT") == 1
    entregado = 1 if cola == "outbox" else "enviado"
    assert [f[0] for f in estados(banco, cola)[:-1]] == [entregado] * s10.LOTE
    s10.enviar_lote(cola)
    s10.enviar_lote(cola)
    assert banco.http.call_count == s10.LOTE + 1
    assert banco.trazas.count("BEGIN IMMEDIATE") == banco.trazas.count("COMMIT") == 2
    assert all(f[0] == entregado for f in estados(banco, cola))


@pytest.mark.parametrize("cola", COLAS)
def test_circuito_abierto_no_escribe_ni_consume_intentos(banco, cola):
    preparar(banco, cola, ["hacienda"] * 4, intentos=2)
    antes = estados(banco, cola)
    banco.http.side_effect = cliente.CircuitoAbierto()
    s10.enviar_lote(cola)
    assert banco.http.call_count == 1
    assert "BEGIN IMMEDIATE" not in banco.trazas
    assert estados(banco, cola) == antes


def test_un_destino_caido_no_frena_a_los_demas(banco):
    preparar(banco, "outbox", ["hacienda", "hacienda", "otro", "otro"])
    banco.http.side_effect = [
        TimeoutError(),
        SimpleNamespace(status_code=204),
        SimpleNamespace(status_code=200),
    ]
    s10.enviar_lote("outbox")
    assert [c.kwargs["clave"] for c in banco.http.call_args_list] == ["k0", "k2", "k3"]
    assert [f[:2] for f in estados(banco, "outbox")] == [(0, 1), (0, 0), (1, 0), (1, 0)]
    assert banco.trazas.count("COMMIT") == 1


@pytest.mark.parametrize("cola", COLAS)
def test_respuesta_perdida_repite_misma_clave_y_cuerpo_sin_duplicar(banco, cola):
    preparar(banco, cola, ["hacienda"])
    recibidos = {}

    def aplicar(destino, metodo, ruta, *, json, clave, intentos):
        if clave not in recibidos:
            recibidos[clave] = json
            raise TimeoutError
        return SimpleNamespace(status_code=201)

    banco.http.side_effect = aplicar
    s10.enviar_lote(cola)
    assert estados(banco, cola)[0][1:] == (1, 1001)
    banco.reloj.ahora = 1000.99
    s10.enviar_lote(cola)
    assert banco.http.call_count == 1
    banco.reloj.ahora = 1001
    s10.enviar_lote(cola)
    s10.enviar_lote(cola)
    destino, ruta = (
        ("hacienda", "/v1/eventos") if cola == "outbox" else ("notificaciones", "/v1/notificaciones")
    )
    assert (
        banco.http.call_args_list == [call(destino, "POST", ruta, json={"n": 0}, clave="k0", intentos=1)] * 2
    )
    assert recibidos == {"k0": {"n": 0}}
    assert estados(banco, cola)[0][0] == (1 if cola == "outbox" else "enviado")


@pytest.mark.parametrize("intentos, espera", [(0, 1), (1, 2), (5, 32), (6, 60), (5000, 60)])
@pytest.mark.parametrize("cola", COLAS)
def test_espera_exponencial_acotada(banco, cola, intentos, espera):
    preparar(banco, cola, ["hacienda"], intentos)
    banco.http.return_value = SimpleNamespace(status_code=503)
    s10.enviar_lote(cola)
    assert estados(banco, cola) == [(0 if cola == "outbox" else "pendiente", intentos + 1, 1000 + espera)]


def test_solo_se_descartan_avisos_rechazados_de_forma_permanente(banco):
    preparar(banco, "avisos", ["notificaciones"] * 4)
    banco.http.side_effect = [SimpleNamespace(status_code=code) for code in (400, 422, 429)]
    s10.enviar_lote("avisos")
    assert [f[:2] for f in estados(banco, "avisos")] == [
        ("descartado", 1),
        ("descartado", 1),
        ("pendiente", 1),
        ("pendiente", 0),
    ]
    banco.reloj.ahora += 1
    banco.http.side_effect = None
    s10.enviar_lote("avisos")
    assert [c.kwargs["clave"] for c in banco.http.call_args_list] == ["k0", "k1", "k2", "k2", "k3"]
    preparar(banco, "outbox", ["hacienda"])
    banco.http.return_value = SimpleNamespace(status_code=400)
    s10.enviar_lote("outbox")
    assert estados(banco, "outbox") == [(0, 1, 1002)]


@pytest.mark.parametrize("cola", COLAS)
def test_respuesta_tardia_no_revierte_el_envio_de_otro_proceso(banco, cola):
    preparar(banco, cola, ["hacienda"])

    def entrega_concurrente(*args, **kwargs):
        with banco.db.transaccion() as c:
            c.execute(
                "UPDATE outbox SET enviado=1" if cola == "outbox" else "UPDATE avisos SET estado='enviado'"
            )
        raise TimeoutError

    banco.http.side_effect = entrega_concurrente
    s10.enviar_lote(cola)
    assert estados(banco, cola) == [(1 if cola == "outbox" else "enviado", 0, 0)]


@pytest.mark.parametrize("cola", COLAS)
def test_resultado_antiguo_respeta_el_reintento_mas_reciente(banco, cola):
    preparar(banco, cola, ["hacienda"])

    def reprogramar(*args, **kwargs):
        with banco.db.transaccion() as c:
            c.execute(f"UPDATE {cola} SET intentos=3,proximo=1015")
        raise TimeoutError

    banco.http.side_effect = reprogramar
    s10.enviar_lote(cola)
    assert estados(banco, cola)[0][1:] == (3, 1015)


def test_lote_se_revierte_entero_si_falla_una_actualizacion(banco):
    preparar(banco, "outbox", ["hacienda"] * 3)
    with banco.db.transaccion() as c:
        c.execute("""CREATE TRIGGER fallo BEFORE UPDATE ON outbox WHEN NEW.id='k1'
                     BEGIN SELECT RAISE(ABORT,'fallo simulado'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="fallo simulado"):
        s10.enviar_lote("outbox")
    assert estados(banco, "outbox") == [(0, 0, 0)] * 3


def test_turno_por_cola_se_libera_tras_excepcion(banco):
    pytest.importorskip("fcntl")
    with pytest.raises(RuntimeError, match="interrumpido"), s10.turno("outbox") as primero:
        assert primero
        with s10.turno("outbox") as segundo, s10.turno("avisos") as otra_cola:
            assert not segundo and otra_cola
        raise RuntimeError("interrumpido")
    with s10.turno("outbox") as siguiente:
        assert siguiente


@pytest.mark.parametrize("disponible", [True, False])
def test_despachar_respeta_el_turno_y_el_cierre(monkeypatch, disponible):
    fin = Mock()
    fin.is_set.side_effect = [False, True]
    emitir = Mock()
    monkeypatch.setattr(s10, "turno", lambda _: nullcontext(disponible))
    monkeypatch.setattr(s10, "enviar_lote", emitir)
    s10.despachar("avisos", fin)
    assert emitir.call_args_list == ([call("avisos")] if disponible else [])
    fin.wait.assert_called_once_with(1)


def test_fabrica_arranca_y_cierra_un_emisor_por_cola(banco, monkeypatch):
    aplicacion = FastAPI()
    alertas = Mock()
    emisores = [Mock(), Mock()]
    hilo = Mock(side_effect=emisores)
    monkeypatch.setitem(sys.modules, "app.main", SimpleNamespace(app=aplicacion))
    monkeypatch.setitem(
        sys.modules,
        "app",
        SimpleNamespace(dominio=SimpleNamespace(ESQUEMA=dominio.ESQUEMA, arrancar_alertas=alertas)),
    )
    monkeypatch.setattr(s10, "threading", SimpleNamespace(Event=threading.Event, Thread=hilo))
    assert s10.crear_app() is aplicacion

    async def probar():
        async with aplicacion.router.lifespan_context(aplicacion):
            alertas.assert_called_once_with()
            assert [c.kwargs["args"][0] for c in hilo.call_args_list] == list(COLAS)
            assert all(c.kwargs["target"] is s10.despachar for c in hilo.call_args_list)
            for emisor in emisores:
                emisor.start.assert_called_once_with()
                emisor.join.assert_not_called()
            cierres = [c.kwargs["args"][1] for c in hilo.call_args_list]
            assert cierres[0] is cierres[1] and not cierres[0].is_set()
        assert cierres[0].is_set()
        for emisor in emisores:
            emisor.join.assert_called_once_with(timeout=2)

    asyncio.run(probar())

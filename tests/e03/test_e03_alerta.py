"""E03 · G8: la alerta (R4). RESPONSABLE: Gonzalo.

Sin Docker ni red: revisar() es una función pura, el Avisador lleva un reloj falso y httpx.get se sustituye.
"""
import contextlib
import importlib
import logging
import sqlite3
from datetime import timedelta

import httpx
import pytest

alerta = importlib.import_module("app.src.03-Pasarela-de-pagos.ops.alerta")
modelo = importlib.import_module("app.src.03-Pasarela-de-pagos.core.modelo")

SANA = {"completados_sin_cargo_o_abono": 0, "rechazados_con_cargo_sin_compensar": 0, "atascados": 0}
RAPIDO = 80.0     # ms que tarda /metricas


def contesta_en(segundos):
    """Sustituto de httpx.get: /metricas responde 200 tras `segundos`."""
    def get(url, **k):
        r = httpx.Response(200, json={"p99_ms": 9999.0}, request=httpx.Request("GET", url))
        r.elapsed = timedelta(seconds=segundos)
        return r
    return get


def test_todo_bien_sin_alertas():
    assert alerta.revisar(SANA, RAPIDO, umbral_ms=1000) == {}


@pytest.mark.parametrize("auditoria, ms, nombre", [
    (SANA | {"completados_sin_cargo_o_abono": 1}, RAPIDO, "dinero"),
    (SANA | {"rechazados_con_cargo_sin_compensar": 2}, RAPIDO, "dinero"),
    (SANA | {"atascados": 3}, RAPIDO, "atascados"),
    (None, RAPIDO, "base"),
    (SANA, 1500.0, "lento"),
    (SANA, None, "sin_respuesta"),
])
def test_cada_condicion_salta_sola(auditoria, ms, nombre):
    assert set(alerta.revisar(auditoria, ms, umbral_ms=1000)) == {nombre}


def test_justo_en_el_umbral_no_salta():
    assert alerta.revisar(SANA, 1000.0, umbral_ms=1000) == {}


def test_sin_base_y_sin_metricas_avisa_de_las_dos(monkeypatch):
    """Perder la base no puede callar la alerta: es el peor fallo, y /metricas se comprueba igualmente."""
    def sin_tabla():
        return contextlib.closing(sqlite3.connect(":memory:"))     # como una base perdida: sin la tabla pagos

    def caido(*a, **k):
        raise httpx.ConnectError("nginx caído")

    monkeypatch.setattr(alerta.db, "lectura", sin_tabla)
    monkeypatch.setattr(httpx, "get", caido)
    avisador = alerta.Avisador()
    alerta.vuelta(avisador)
    assert set(avisador.avisadas) == {"base", "sin_respuesta"}


def test_lento_mide_la_peticion_de_ahora(monkeypatch):
    """Cuenta lo que tarda la respuesta, no el p99 que trae: ese sigue alto horas después de un ataque."""
    monkeypatch.setattr(alerta.informes, "auditoria", lambda c: SANA)
    monkeypatch.setattr(httpx, "get", contesta_en(1.5))
    avisador = alerta.Avisador()
    alerta.vuelta(avisador)
    assert set(avisador.avisadas) == {"lento"}
    monkeypatch.setattr(httpx, "get", contesta_en(0.05))
    alerta.vuelta(avisador)
    assert not avisador.avisadas


def test_base_perdida_sigue_activa_hasta_restaurar(tmp_path, monkeypatch):
    """Con base, copia y auditoría de verdad: ni reiniciar api, ni pagos nuevos, ni reiniciar alerta la dan por resuelta."""
    ruta, copias = str(tmp_path / "servicio.db"), str(tmp_path / "copias")
    monkeypatch.setattr(alerta.config, "DB_RUTA", ruta)
    monkeypatch.setattr(alerta.respaldo, "DIRECTORIO", copias)
    monkeypatch.setattr(httpx, "get", contesta_en(0.05))

    def crear(prefijo, n):
        alerta.db.crear_esquema(modelo.ESQUEMA)                   # lo que hace api al arrancar
        with alerta.db.transaccion() as c:
            c.executemany("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto)"
                          " VALUES (?, 's', 'a', 'b', 1, 'c')", [(f"{prefijo}{i}",) for i in range(n)])

    def activas(avisador):
        alerta.vuelta(avisador)
        return set(avisador.avisadas)

    avisador = alerta.Avisador()
    crear("viejo", 3)
    assert activas(avisador) == set()                             # sin copias todavía
    alerta.respaldo.copiar(ruta, copias)
    crear("otro", 1)
    assert activas(avisador) == set()                             # más pagos que en la copia: lo normal

    for f in tmp_path.glob("servicio.db*"):
        f.unlink()
    assert activas(avisador) == {"base"}
    crear("nuevo", 0)
    assert activas(avisador) == {"base"}
    crear("nuevo", 20)
    assert activas(avisador) == {"base"}
    assert activas(alerta.Avisador()) == {"base"}                 # alerta reiniciada

    alerta.respaldo.restaurar(alerta.respaldo.ultima(copias), ruta)
    assert activas(avisador) == set()


def test_sin_base_no_da_por_resueltas_las_de_dinero():
    avisador = alerta.Avisador()
    avisador.procesar({"dinero": "x", "atascados": "x", "lento": "x"})
    avisador.procesar({"base": "x"})
    assert set(avisador.avisadas) == {"base", "dinero", "atascados"}     # lento sí se ha podido comprobar
    avisador.procesar({})
    assert not avisador.avisadas


def test_avisa_al_empezar_repite_y_avisa_al_resolverse(caplog):
    ahora = [0.0]
    avisador = alerta.Avisador(repetir=300, reloj=lambda: ahora[0])

    def avisos(activas, t):
        ahora[0] = t
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="alerta"):
            avisador.procesar(activas)
        return [(r.levelname, r.getMessage()) for r in caplog.records]

    assert avisos({"atascados": "atascados=1"}, 0) == [("ALERTA", "atascados=1")]
    assert avisos({"atascados": "atascados=1"}, 15) == []                        # sigue: no repite enseguida
    assert avisos({"atascados": "atascados=2"}, 300) == [("ALERTA", "atascados=2")]   # recordatorio
    assert avisos({}, 315) == [("INFO", "resuelta: atascados")]
    assert avisos({}, 330) == []

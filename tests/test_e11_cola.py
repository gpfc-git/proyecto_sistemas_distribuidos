import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import perf_counter, sleep

import pytest

from app.comun import db, eventos
from tests.test_e11_fixtures import (  # noqa: F401
    aplicacion, base, cab, clave_rsa, cli, monkeypatch, nuevo, p08, red_bloqueada, reloj,
)

pytest_plugins = ("tests.test_e11_sondeo",)


def test_prioridad_gravedad_cinco(p08, nuevo, reloj):
    baja = nuevo(1)
    reloj.ahora += 1
    media = nuevo(4)
    reloj.ahora += 1
    alta = nuevo(5)
    assert [p08.cola.reservar().incidente_id for _ in range(3)] == [alta, media, baja]
    assert p08.cola.reservar() is None


def test_antiguedad_y_desempate_por_orden_de_insercion(p08, nuevo, reloj):
    primero = nuevo(5)
    reloj.ahora += 0.1
    segundo = nuevo(5)
    tercero = nuevo(5)
    assert [p08.cola.reservar().incidente_id for _ in range(3)] == [primero, segundo, tercero]


def test_vigencia_empieza_al_tomar_el_incidente(p08, nuevo, reloj, monkeypatch):
    incidente = nuevo(5)
    # La selección puede tardar si hay multitud de pendientes indisponibles.
    instantes = iter((reloj.ahora, reloj.ahora, reloj.ahora + 4))
    monkeypatch.setattr(p08.cola, "time", lambda: next(instantes))
    reserva = p08.cola.reservar(duracion_s=3)
    assert reserva.incidente_id == incidente
    assert reserva.vence_en == reloj.ahora + 7
    assert all(dato not in repr(reserva) for dato in (reserva.dueno, reserva.ubicacion, reserva.descripcion, reserva.token))


def test_sondeos_sin_trabajo_no_necesitan_bloqueo_de_escritura(p08, nuevo, reloj):
    nuevo(5)
    assert p08.cola.reprogramar(p08.cola.reservar(), demora_s=10)
    with db.transaccion():
        assert p08.cola.reservar() is None
        assert p08.cola.escalar_criticos() == []


def test_sondeos_con_trabajo_reintentan_tras_contencion_real(p08, nuevo, reloj):
    critico = nuevo(5)
    reloj.ahora += 3
    with db.transaccion():
        for sondear in (p08.cola.reservar, p08.cola.escalar_criticos):
            inicio = perf_counter()
            with pytest.raises(sqlite3.OperationalError) as error:
                sondear()
            assert error.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
            assert perf_counter() - inicio < 1

    assert p08.cola.escalar_criticos() == [critico]
    assert p08.cola.escalar_criticos() == []
    reserva = p08.cola.reservar()
    assert reserva.incidente_id == critico and reserva.intento == 1


def test_reservas_simultaneas_son_exclusivas(p08, nuevo, reloj):
    pendientes = {nuevo(5), nuevo(3), nuevo(1)}
    hilos = 8
    inicio = Barrier(hilos, timeout=5)

    def reservar(_):
        inicio.wait()
        limite = perf_counter() + 2
        while True:
            try:
                return p08.cola.reservar()
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY or perf_counter() >= limite:
                    raise
                sleep(0.01)

    with ThreadPoolExecutor(hilos) as pool:
        reservas = list(pool.map(reservar, range(hilos)))
    tomadas = [r for r in reservas if r is not None]
    assert len(tomadas) == len(pendientes)
    assert {r.incidente_id for r in tomadas} == pendientes
    assert len({r.token for r in tomadas}) == len(tomadas)


def test_reserva_abandonada_y_token_caducado(p08, nuevo, reloj):
    incidente = nuevo(5)
    primera = p08.cola.reservar(duracion_s=2)
    assert primera.vence_en == reloj.ahora + 2 and primera.intento == 1
    reloj.ahora += 1
    assert p08.cola.reservar() is None
    reloj.ahora += 1
    assert not p08.cola.confirmar_asignacion(primera)
    segunda = p08.cola.reservar()
    assert segunda.incidente_id == incidente and segunda.intento == 2
    assert segunda.token != primera.token
    assert not p08.cola.reprogramar(primera, demora_s=5)
    assert not p08.cola.confirmar_asignacion(primera)
    assert p08.cola.confirmar_asignacion(segunda)
    assert not p08.cola.confirmar_asignacion(segunda)
    assert p08.cola.reservar() is None


def test_reintento_y_reserva_persisten_tras_reinicio(p08, nuevo, reloj, base):
    incidente = nuevo(5)
    primera = p08.cola.reservar()
    assert p08.cola.reprogramar(primera, demora_s=8)

    programa = """
import json
import sys
from dataclasses import asdict
from importlib import import_module

from app.comun import db

dominio = import_module('app.src.11-Centro-de-emergencias-112.dominio')
db.crear_esquema(dominio.ESQUEMA)
dominio.cola.time = lambda: float(sys.argv[1])
reserva = dominio.cola.reservar()
print(json.dumps(asdict(reserva) if reserva else None))
"""

    def ejecutar_otro_proceso(instante):
        resultado = subprocess.run(
            [sys.executable, "-B", "-c", programa, str(instante)],
            env=os.environ | {"DB_RUTA": str(base)}, timeout=10, check=True, capture_output=True, text=True,
        )
        return json.loads(resultado.stdout)

    assert ejecutar_otro_proceso(reloj.ahora + 7) is None
    nueva = ejecutar_otro_proceso(reloj.ahora + 8)
    assert nueva["incidente_id"] == incidente and nueva["intento"] == 2
    assert ejecutar_otro_proceso(reloj.ahora + 9) is None
    recuperada = ejecutar_otro_proceso(nueva["vence_en"])
    assert recuperada["incidente_id"] == incidente and recuperada["intento"] == 3


def test_esquema_recupera_pendientes_anteriores(p08, base):
    # Simula la base que ya tenía el equipo antes de añadir la cola.
    with db.lectura() as c:
        c.executescript("DROP TRIGGER incidentes_encolar_al_crear; DROP TABLE cola_incidentes;")
    with db.transaccion() as c:
        datos = p08.NuevoIncidente(ubicacion="Sector ficticio", gravedad=5, descripcion="Simulación")
        previo = p08.repositorio.crear_incidente(c, "dueno-prueba", datos)
    db.crear_esquema(p08.ESQUEMA)
    reserva = p08.cola.reservar()
    assert reserva.incidente_id == previo.id
    db.crear_esquema(p08.ESQUEMA)
    assert p08.cola.reservar() is None


def test_asignacion_y_outbox_en_la_misma_transaccion(p08, nuevo, reloj):
    incidente = nuevo(5)
    reserva = p08.cola.reservar()

    def persistir_evento(c, tomada):
        assert tomada.incidente_id == incidente
        eventos.publicar(c, "destino-simulado", "prueba.asignada", {"id": tomada.incidente_id})

    assert p08.cola.confirmar_asignacion(reserva, persistir_local=persistir_evento)
    assert not p08.cola.confirmar_asignacion(reserva, persistir_local=persistir_evento)
    reloj.ahora += 3
    assert p08.cola.escalar_criticos() == []
    with db.lectura() as c:
        fila = c.execute("SELECT estado, asignado_en FROM incidentes WHERE id = ?", (incidente,)).fetchone()
        assert tuple(fila) == ("asignado", reloj.ahora - 3)
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


def test_rollback_de_asignacion_y_outbox(p08, nuevo, reloj):
    incidente = nuevo(4)
    reserva = p08.cola.reservar()

    def fallar(c, tomada):
        eventos.publicar(c, "destino-simulado", "prueba.asignada", {"id": tomada.incidente_id})
        raise sqlite3.OperationalError("fallo simulado al persistir")

    with pytest.raises(sqlite3.OperationalError, match="fallo simulado"):
        p08.cola.confirmar_asignacion(reserva, persistir_local=fallar)
    with db.lectura() as c:
        assert p08.repositorio.obtener_incidente(c, incidente)["estado"] == "recibido"
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
    assert p08.cola.confirmar_asignacion(reserva)


def test_escalado_durante_caida_simulada_del_hospital(cli, cab, p08, reloj):
    ruta = "/v1/incidentes"
    cuerpo = {"ubicacion": "Sector ficticio", "gravedad": 5, "descripcion": "Simulación"}
    alta = cli.post(ruta, json=cuerpo, headers=cab(clave="critico"))
    assert alta.status_code == 201
    incidente = alta.json()["id"]
    reserva = p08.cola.reservar(duracion_s=10)
    assert reserva.incidente_id == incidente
    fallo = Event()

    def hospital_simulado():
        assert fallo.wait(timeout=5)
        return p08.cola.reprogramar(reserva, demora_s=5)

    with ThreadPoolExecutor(1) as pool:
        intento = pool.submit(hospital_simulado)
        try:
            reloj.ahora += 2.9
            assert p08.cola.escalar_criticos() == []
            otra = cli.post(ruta, json=cuerpo | {"gravedad": 1}, headers=cab(clave="segundo"))
            assert otra.status_code == 201
            reloj.ahora += 0.2
            assert p08.cola.escalar_criticos() == [incidente]
            assert p08.cola.escalar_criticos() == []
        finally:
            fallo.set()
        assert intento.result()

    with db.lectura() as c:
        fila = c.execute(
            """SELECT i.estado, q.escalado_en - i.creado, q.disponible_en
               FROM incidentes i JOIN cola_incidentes q ON q.incidente_id = i.id WHERE i.id = ?""",
            (incidente,),
        ).fetchone()
        assert fila[0] == "recibido" and 0 <= fila[1] < 5
        assert fila[2] == reloj.ahora + 5
    assert cli.get(f"{ruta}/{incidente}", headers=cab()).json() == alta.json()


def test_escalado_por_lotes_tambien_en_espera_de_reintento(p08, nuevo, reloj):
    primero = nuevo(5)
    assert p08.cola.reprogramar(p08.cola.reservar(), demora_s=15)
    reloj.ahora += 0.5
    segundo = nuevo(5)
    nuevo(4)
    reloj.ahora += 3.5
    assert p08.cola.escalar_criticos(limite=1) == [primero]
    assert p08.cola.escalar_criticos(limite=1) == [segundo]
    assert p08.cola.escalar_criticos(limite=1) == []

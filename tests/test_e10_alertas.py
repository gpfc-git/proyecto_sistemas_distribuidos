"""E10 · Alertas (hito R4: «Métricas RED, registros JSON y una alerta»).

Un vigilante mira cada pocos segundos el estado del servicio y, si algo va mal, deja una alerta en los
registros (JSON, nivel ERROR, campo «alerta») y en GET /v1/alertas (inspector). Cuando se arregla, avisa
de que está resuelta."""
import logging
import time
import uuid

import pytest

from app.comun import cliente, db, proteccion
from tests.conftest import cab
from tests.e10_comun import E10, SINIESTROS, cubeta_por_prueba, poliza  # noqa: F401

ALERTAS = E10.alertas
INSPECTOR = cab("inspector-1", "inspector")
SANO = {"atascados": 0, "retenidos": 0, "errores_5xx": 0, "p99_ms": 10, "peticiones": 1000,
        "circuitos": {"pagos": "cerrado", "identidad": "cerrado"}}


def uid(p):
    return f"{p}-{uuid.uuid4().hex[:8]}"


# --- Las reglas, sin base de datos ---------------------------------------------------------------------

def test_todo_sano_ninguna_alerta():
    assert ALERTAS.evaluar(SANO, SANO) == {}


@pytest.mark.parametrize("cambio, alerta", [
    ({"atascados": 2}, "pagos_atascados"),
    ({"retenidos": 1}, "siniestros_retenidos"),
    ({"circuitos": {"pagos": "abierto", "identidad": "cerrado"}}, "dependencia_caida_pagos"),
    ({"circuitos": {"pagos": "cerrado", "identidad": "abierto"}}, "dependencia_caida_identidad"),
    ({"errores_5xx": 3}, "errores_5xx"),
    ({"p99_ms": 450}, "latencia_alta"),
])
def test_cada_regla_salta(cambio, alerta):
    assert alerta in ALERTAS.evaluar({**SANO, **cambio}, SANO)


def test_los_5xx_cuentan_solo_los_nuevos():
    antes = {**SANO, "errores_5xx": 7}
    assert "errores_5xx" not in ALERTAS.evaluar({**SANO, "errores_5xx": 7}, antes)       # los de siempre no
    assert "errores_5xx" in ALERTAS.evaluar({**SANO, "errores_5xx": 8}, antes)           # uno nuevo sí


def test_latencia_con_pocas_peticiones_no_salta():
    """Con 3 peticiones el p99 no significa nada (una sola lenta lo dispara)."""
    assert "latencia_alta" not in ALERTAS.evaluar({**SANO, "p99_ms": 900, "peticiones": 3}, SANO)


def test_el_umbral_se_configura(monkeypatch):
    monkeypatch.setenv("ALERTA_P99_MS", "1000")
    assert "latencia_alta" not in ALERTAS.evaluar({**SANO, "p99_ms": 450}, SANO)


# --- El vigilante contra la base de datos de verdad ----------------------------------------------------

@pytest.fixture
def vigia(monkeypatch):
    """Un vigilante limpio, con el resto de condiciones sanas para ver solo lo que provoca cada prueba."""
    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET estado='rechazado' WHERE estado IN ('pendiente','en_pago','retenido')")
    return ALERTAS.Vigia()


def siniestro_viejo(minutos):
    pol = poliza(uid("pol"), plan="completo")                       # fuera: poliza() abre su propia transacción
    with db.transaccion() as c:
        s = SINIESTROS.crear(c, pol, uid("ing"), 5_000)
        c.execute("UPDATE siniestros SET creado=? WHERE id=?", (time.time() - minutos * 60, s["id"]))
    return s


def test_pago_atascado_salta_queda_en_el_registro_y_se_resuelve(vigia, caplog):
    s = siniestro_viejo(15)
    with caplog.at_level(logging.WARNING):
        vigia.comprobar()
    assert "pagos_atascados" in vigia.activas
    alerta = [r for r in caplog.records if getattr(r, "extra_json", {}).get("alerta") == "pagos_atascados"]
    assert alerta and alerta[0].levelno == logging.ERROR             # registro JSON con nivel ERROR

    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET estado='pagado' WHERE id=?", (s["id"],))
    vigia.comprobar()
    assert "pagos_atascados" not in vigia.activas
    assert [h["estado"] for h in vigia.historial if h["alerta"] == "pagos_atascados"] == ["activa", "resuelta"]


def test_un_siniestro_reciente_no_es_un_atasco(vigia):
    siniestro_viejo(2)                                               # 2 min: Pagos aún está en ello
    vigia.comprobar()
    assert "pagos_atascados" not in vigia.activas


def test_una_alerta_que_sigue_activa_no_se_repite(vigia, caplog):
    siniestro_viejo(15)
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            vigia.comprobar()
    n = [r for r in caplog.records if getattr(r, "extra_json", {}).get("alerta") == "pagos_atascados"]
    assert len(n) == 1                                               # avisa al empezar, no en cada vuelta


def test_circuito_abierto_salta(vigia, monkeypatch):
    cc = cliente.circuito("pagos")
    monkeypatch.setattr(cc, "abierto_hasta", time.time() + 30)
    vigia.comprobar()
    assert "dependencia_caida_pagos" in vigia.activas


def test_errores_5xx_nuevos_saltan(vigia, monkeypatch):
    vigia.comprobar()
    monkeypatch.setattr(proteccion.METRICAS, "errores", proteccion.METRICAS.errores + 2)
    vigia.comprobar()
    assert "errores_5xx" in vigia.activas


# --- GET /v1/alertas ------------------------------------------------------------------------------------

def test_el_inspector_ve_las_alertas_y_nadie_mas(cli):
    r = cli.get("/v1/alertas", headers=INSPECTOR)
    assert r.status_code == 200 and {"activas", "historial"} <= set(r.json())
    assert cli.get("/v1/alertas").status_code == 401
    assert cli.get("/v1/alertas", headers=cab("servicio-hospital", "servicio")).status_code == 403

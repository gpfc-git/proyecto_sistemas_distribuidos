"""E07: analítica de recaudación por lotes (S12)."""
import time
import uuid

import pytest

from app.comun import db
from tests.conftest import cab
from tests.test_e07_cola_cobro import cargar_e07   # carga el paquete e07 y monta su router (de Marcos)

cargar_e07()
from e07 import analitica  # noqa: E402

RUTA = "/v1/analitica/recaudacion"
DIA = 86_400
LUNES = 1_797_206_400            # 2026-12-14 00:00 UTC


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    """Cada prueba empieza sin declaraciones ni lotes, y con lotes que no caducan solos."""
    monkeypatch.setattr(analitica, "CADA", 3600)
    with db.transaccion() as c:
        c.execute("DELETE FROM declaraciones")
        c.execute("DELETE FROM recaudacion_diaria")
        c.execute("DELETE FROM analitica_lotes")


def declaracion(importe=0, cobro_estado=None, cobrado=None, sub="ana"):
    """Mete una declaración ya resuelta (datos sintéticos)."""
    with db.transaccion() as c:
        c.execute("INSERT INTO declaraciones (id, contribuyente, ejercicio, ingresos_cent, iban, estado,"
                  " resultado, importe_cent, cobro_estado, cobrado) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (uuid.uuid4().hex[:16], sub, 2025, 3_000_000, f"ES-{sub}", "resuelta",
                   "a_pagar" if importe else "cero", importe, cobro_estado, cobrado))


def test_solo_inspector(cli):
    assert cli.get(RUTA).status_code == 401
    assert cli.get(RUTA, headers=cab("ana", "ciudadano")).status_code == 403
    assert cli.get(RUTA, headers=cab("inspector1", "inspector")).status_code == 200


def test_sin_cobros_sale_vacio(cli):
    r = cli.get(RUTA, headers=cab("inspector1", "inspector")).json()
    assert r["dias"] == [] and r["total_cent"] == 0


def test_agrupa_por_dia_y_solo_cuenta_completados(cli):
    declaracion(10_000, "completado", LUNES + 3_600)
    declaracion(5_000, "completado", LUNES + 7_200)
    declaracion(2_000, "completado", LUNES + DIA + 60)
    declaracion(9_999, "pendiente")                  # Pagos caído: aún no es recaudación
    declaracion(8_888, "rechazado")                  # sin saldo
    declaracion(0)                                   # salió a devolver o a cero: no se cobra
    r = cli.get(RUTA, headers=cab("inspector1", "inspector")).json()
    assert r["dias"] == [
        {"dia": "2026-12-14", "recaudado_cent": 15_000, "cobros": 2},
        {"dia": "2026-12-15", "recaudado_cent": 2_000, "cobros": 1},
    ]
    assert r["total_cent"] == 17_000


def test_es_por_lotes_no_en_cada_peticion(cli, monkeypatch):
    inspector = cab("inspector1", "inspector")
    declaracion(1_000, "completado", LUNES)
    primero = cli.get(RUTA, headers=inspector).json()
    assert primero["total_cent"] == 1_000

    declaracion(4_000, "completado", LUNES)          # llega un cobro nuevo
    segundo = cli.get(RUTA, headers=inspector).json()
    assert segundo["total_cent"] == 1_000            # mismo lote: todavía no se ve
    assert segundo["calculado"] == primero["calculado"]

    monkeypatch.setattr(analitica, "CADA", 0)        # el lote ha caducado
    tercero = cli.get(RUTA, headers=inspector).json()
    assert tercero["total_cent"] == 5_000
    assert tercero["calculado"] > primero["calculado"]


def test_dos_lotes_seguidos_no_duplican(cli):
    declaracion(1_000, "completado", LUNES)
    with db.transaccion() as c:
        analitica.recalcular(c)
        analitica.recalcular(c, ahora=time.time() + 1)
    with db.lectura() as c:
        assert c.execute("SELECT SUM(recaudado_cent) FROM recaudacion_diaria").fetchone()[0] == 1_000

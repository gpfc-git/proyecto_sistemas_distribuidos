"""E10 · El copago lo restamos nosotros (acuerdo con el Hospital, E08): nos mandan el importe completo
del ingreso y pagamos importe − copago del plan. Si la póliza no cubre el ingreso, no se paga nada."""
import pytest

from app.comun import cliente, db
from tests.e10_comun import E10, SINIESTROS, poliza, cubeta_por_prueba  # noqa: F401
from tests.test_e10_pagador import PagosFalso, estado, vaciar_cola

PAGADOR = E10.pagador


def crear(pid, ingreso, total):
    with db.transaccion() as c:
        return SINIESTROS.crear(c, pid, ingreso, total, iban_hospital="ES0000000000000000000000")


def test_basico_resta_el_copago():
    pid = poliza("pol-cop-basico", plan="basico")
    s = crear(pid, "ing-cop-1", 120000)
    assert (s["total_cent"], s["copago_cent"], s["importe_cent"]) == (120000, 3000, 117000)
    assert s["estado"] == "pendiente"


def test_completo_no_tiene_copago():
    pid = poliza("pol-cop-completo", plan="completo")
    s = crear(pid, "ing-cop-2", 120000)
    assert (s["copago_cent"], s["importe_cent"]) == (0, 120000)


def test_si_el_copago_supera_el_importe_no_queda_nada_que_pagar():
    pid = poliza("pol-cop-barato", plan="basico")
    s = crear(pid, "ing-cop-3", 2000)
    assert (s["copago_cent"], s["importe_cent"], s["estado"]) == (2000, 0, "sin_importe")


@pytest.mark.parametrize("pid", ["pol-sin-ingreso", "pol-que-no-existe"])
def test_sin_cobertura_de_ingreso_queda_no_cubierto(pid):
    if pid == "pol-sin-ingreso":
        poliza(pid, plan="solo-urgencias")          # un plan que no cubre el ingreso
    s = crear(pid, f"ing-{pid}", 50000)
    assert (s["importe_cent"], s["estado"]) == (0, "no_cubierto")
    assert s["total_cent"] == 50000                  # queda constancia de lo que pidió el hospital


def test_repetido_no_recalcula():
    pid = poliza("pol-cop-rep", plan="basico")
    primero = crear(pid, "ing-cop-rep", 10000)
    otra_vez = crear(pid, "ing-cop-rep", 99999)
    assert otra_vez == primero


def test_el_pagador_paga_el_neto_y_no_toca_los_no_cubiertos(monkeypatch):
    monkeypatch.setenv("URL_PAGOS", "http://pagos.prueba")
    monkeypatch.setenv("IBAN_ASEGURADORA", "ES00ASEGURADORA")
    monkeypatch.setenv("IBAN_HOSPITAL", "ES0000000000000000000000")      # el IBAN autorizado del Hospital
    pagos = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", pagos)
    vaciar_cola()
    con = crear(poliza("pol-cop-pag", plan="basico"), "ing-cop-pag", 50000)
    sin = crear("pol-inexistente-2", "ing-cop-sin", 50000)
    nada = crear(poliza("pol-cop-nada", plan="basico"), "ing-cop-nada", 1000)
    PAGADOR.una_vuelta()
    assert [p["importe_cent"] for p in pagos.pagos.values()] == [47000]
    assert estado(con["id"])["estado"] == "pagado"
    assert estado(sin["id"])["estado"] == "no_cubierto"
    assert estado(nada["id"])["estado"] == "sin_importe"


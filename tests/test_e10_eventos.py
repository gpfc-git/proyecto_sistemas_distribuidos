"""E10 · Eventos del Hospital por POST /v1/eventos: alta.medica crea el siniestro (uno por ingreso),
con el copago restado y el IBAN del hospital; ingreso.creado no crea nada."""
import uuid

import pytest

from app import dominio
from app.comun import db
from tests.conftest import cab
from tests.e10_comun import E10, contar, poliza, cubeta_por_prueba  # noqa: F401

HOSPITAL = cab("servicio-hospital", "servicio")
IBAN = "ES9121000418450200051332"


@pytest.fixture(autouse=True)
def eventos_a_e10(monkeypatch):
    """En las pruebas app.main carga el ejemplo (conftest.py): que /v1/eventos llegue a E10."""
    monkeypatch.setattr(dominio, "al_recibir_evento", E10.al_recibir_evento)


def evento(tipo, datos, eid=None):
    return {"id": eid or uuid.uuid4().hex, "tipo": tipo, "origen": "hospital", "datos": datos}


def alta(pid, ingreso, importe_cent=120000, iban=IBAN):
    return evento("alta.medica", {"poliza": pid, "ingreso": ingreso, "importe_cent": importe_cent,
                                  "iban_hospital": iban})


def siniestro(ingreso):
    with db.lectura() as c:
        f = c.execute("SELECT * FROM siniestros WHERE ingreso=?", (ingreso,)).fetchone()
    return dict(f) if f else None


def test_alta_medica_crea_el_siniestro_con_copago_e_iban(cli):
    pid = poliza("pol-ev-basico", plan="basico")
    r = cli.post("/v1/eventos", json=alta(pid, "ing-ev-1"), headers=HOSPITAL)
    assert r.status_code == 200 and r.json() == {"estado": "procesado"}
    s = siniestro("ing-ev-1")
    assert (s["total_cent"], s["copago_cent"], s["importe_cent"]) == (120000, 3000, 117000)
    assert s["estado"] == "pendiente" and s["iban_hospital"] == IBAN


def test_mismo_evento_dos_veces_un_solo_siniestro(cli):
    pid = poliza("pol-ev-rep")
    e = alta(pid, "ing-ev-rep")
    assert cli.post("/v1/eventos", json=e, headers=HOSPITAL).json() == {"estado": "procesado"}
    assert cli.post("/v1/eventos", json=e, headers=HOSPITAL).json() == {"estado": "repetido"}
    assert contar("ing-ev-rep") == 1


def test_mismo_ingreso_con_otro_id_no_crea_otro_ni_cambia_el_iban(cli):
    pid = poliza("pol-ev-otro-id")
    cli.post("/v1/eventos", json=alta(pid, "ing-ev-2"), headers=HOSPITAL)
    cli.post("/v1/eventos", json=alta(pid, "ing-ev-2", iban="ES0000000000000000000099"), headers=HOSPITAL)
    assert contar("ing-ev-2") == 1
    assert siniestro("ing-ev-2")["iban_hospital"] == IBAN


def test_plan_sin_ingreso_queda_no_cubierto(cli):
    pid = poliza("pol-ev-urg", plan="urgencias")
    cli.post("/v1/eventos", json=alta(pid, "ing-ev-urg"), headers=HOSPITAL)
    s = siniestro("ing-ev-urg")
    assert (s["estado"], s["importe_cent"]) == ("no_cubierto", 0)


def test_ingreso_creado_no_crea_siniestro(cli):
    pid = poliza("pol-ev-ingreso")
    e = evento("ingreso.creado", {"poliza": pid, "ingreso": "ing-ev-solo-ingreso"})
    assert cli.post("/v1/eventos", json=e, headers=HOSPITAL).json() == {"estado": "procesado"}
    assert contar("ing-ev-solo-ingreso") == 0


def test_solo_servicios_mandan_eventos(cli):
    pid = poliza("pol-ev-auth")
    assert cli.post("/v1/eventos", json=alta(pid, "ing-ev-auth")).status_code == 401
    assert cli.post("/v1/eventos", json=alta(pid, "ing-ev-auth"), headers=cab("ana")).status_code == 403
    assert contar("ing-ev-auth") == 0
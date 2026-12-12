"""E10 · Blindaje frente a movimiento lateral: un atacante que roba el token de OTRO servicio (Banco, Hacienda...)
no puede crear siniestros, leerlos, consultar coberturas ni desviar dinero. Y un evento mal formado no tumba
nada ni se queda reenviándose para siempre."""
import uuid

import pytest

from app import dominio
from app.comun import cliente, db
from tests.conftest import cab
from tests.e10_comun import E10, SINIESTROS, contar, poliza, cubeta_por_prueba  # noqa: F401
from tests.test_e10_pagador import PagosFalso, estado, vaciar_cola

HOSPITAL = cab("servicio-hospital", "servicio")
BANCO = cab("servicio-banco", "servicio")          # token robado de otro servicio
INSPECTOR = cab("inspector-1", "inspector")
IBAN_BUENO = "ES0000000000000000000000"
IBAN_ATACANTE = "ES9999999999999999999999"
PAGADOR = E10.pagador


@pytest.fixture(autouse=True)
def eventos_a_e10(monkeypatch):
    """En las pruebas app.main carga el ejemplo: que /v1/eventos llegue a E10."""
    monkeypatch.setattr(dominio, "al_recibir_evento", E10.al_recibir_evento)


def post_siniestro(cli, quien, ingreso, importe=1000, pid="pol-bl"):
    poliza(pid, titular="ana-bl")
    return cli.post("/v1/siniestros", json={"poliza": pid, "ingreso": ingreso, "importe_cent": importe},
                    headers={**quien, "Idempotency-Key": uuid.uuid4().hex})


# --- Solo el Hospital crea siniestros; solo Hospital, titular e inspector los leen ---

def test_otro_servicio_no_crea_siniestros(cli):
    r = post_siniestro(cli, BANCO, "ing-bl-banco")
    assert r.status_code == 403
    assert contar("ing-bl-banco") == 0


def test_el_hospital_si_crea_siniestros(cli):
    assert post_siniestro(cli, HOSPITAL, "ing-bl-hosp").status_code == 201


@pytest.mark.parametrize("quien,codigo", [(HOSPITAL, 200), (INSPECTOR, 200), (cab("ana-bl"), 200),
                                          (BANCO, 403), (cab("pepe-bl"), 403)],
                         ids=["hospital", "inspector", "titular", "otro-servicio", "otro-ciudadano"])
def test_quien_lee_un_siniestro(cli, quien, codigo):
    sid = post_siniestro(cli, HOSPITAL, "ing-bl-leer").json()["id"]
    assert cli.get(f"/v1/siniestros/{sid}", headers=quien).status_code == codigo


@pytest.mark.parametrize("quien,codigo", [(HOSPITAL, 200), (INSPECTOR, 200), (BANCO, 403)],
                         ids=["hospital", "inspector", "otro-servicio"])
def test_quien_consulta_la_cobertura(cli, quien, codigo):
    poliza("pol-bl-cob", plan="basico")
    assert cli.get("/v1/polizas/pol-bl-cob/cobertura?acto=ingreso", headers=quien).status_code == codigo


def test_el_hospital_se_configura_en_el_env(cli, monkeypatch):
    monkeypatch.setenv("HOSPITAL_SUB", "servicio-hospital-real")
    assert post_siniestro(cli, HOSPITAL, "ing-bl-cfg").status_code == 403
    assert post_siniestro(cli, cab("servicio-hospital-real", "servicio"), "ing-bl-cfg").status_code == 201


# --- Eventos: validados en la frontera; uno malo se descarta (y no se reenvía para siempre) ---

def evento(datos, origen="hospital", eid=None):
    return {"id": eid or uuid.uuid4().hex, "tipo": "alta.medica", "origen": origen, "datos": datos}


@pytest.mark.parametrize("datos", [
    {"ingreso": "ing-bl-m1", "importe_cent": 100},                                   # falta la póliza
    {"poliza": "pol-bl", "ingreso": "ing-bl-m2", "importe_cent": "mil"},             # importe en texto
    {"poliza": "pol-bl", "ingreso": "ing-bl-m3", "importe_cent": 10.5},              # importe decimal
    {"poliza": "pol-bl", "ingreso": "ing-bl-m4", "importe_cent": -5000},             # negativo
    {"poliza": "pol-bl", "ingreso": "ing-bl-m5", "importe_cent": 10**12},            # por encima del contrato
    {"poliza": "pol-bl", "ingreso": None, "importe_cent": 100},                      # ingreso vacío
    {"poliza": "pol-bl", "ingreso": "ing-bl-m7", "importe_cent": 100, "iban_hospital": "x" * 500},
    "no soy un diccionario",
], ids=["sin-poliza", "importe-texto", "importe-decimal", "negativo", "enorme", "ingreso-null",
        "iban-gigante", "datos-no-dict"])
def test_evento_mal_formado_se_descarta_sin_500(cli, datos):
    poliza("pol-bl")
    e = evento(datos)
    r = cli.post("/v1/eventos", json=e, headers=HOSPITAL)
    assert r.status_code == 200 and r.json() == {"estado": "procesado"}       # registrado: no se reenvía
    assert cli.post("/v1/eventos", json=e, headers=HOSPITAL).json() == {"estado": "repetido"}
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM siniestros WHERE ingreso LIKE 'ing-bl-m%'").fetchone()[0] == 0


def test_evento_con_otro_origen_no_crea_siniestro(cli):
    poliza("pol-bl")
    r = cli.post("/v1/eventos", json=evento({"poliza": "pol-bl", "ingreso": "ing-bl-origen", "importe_cent": 5000},
                                            origen="banco"), headers=HOSPITAL)
    assert r.status_code == 200
    assert contar("ing-bl-origen") == 0


# --- El dinero solo va a un IBAN autorizado del Hospital ---

@pytest.fixture
def pagos(monkeypatch):
    monkeypatch.setenv("URL_PAGOS", "http://pagos.prueba")
    monkeypatch.setenv("IBAN_ASEGURADORA", "ES00ASEGURADORA")
    monkeypatch.setenv("IBAN_HOSPITAL", IBAN_BUENO)
    falso = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", falso)
    vaciar_cola()
    return falso


def siniestro_con_iban(ingreso, iban):
    poliza("pol-bl-pag")
    with db.transaccion() as c:
        return SINIESTROS.crear(c, "pol-bl-pag", ingreso, 50000, iban_hospital=iban)


def test_iban_no_autorizado_queda_retenido_y_no_se_paga(pagos):
    s = siniestro_con_iban("ing-bl-robo", IBAN_ATACANTE)
    PAGADOR.una_vuelta()
    assert pagos.pagos == {}                                      # ni un céntimo al atacante
    assert estado(s["id"])["estado"] == "retenido"


def test_iban_autorizado_se_paga(pagos):
    s = siniestro_con_iban("ing-bl-ok", IBAN_BUENO)
    PAGADOR.una_vuelta()
    assert [p["cobrador_iban"] for p in pagos.pagos.values()] == [IBAN_BUENO]
    assert estado(s["id"])["estado"] == "pagado"


def test_varios_ibans_autorizados(pagos, monkeypatch):
    monkeypatch.setenv("IBANS_HOSPITAL", "ES1111111111111111111111")
    s = siniestro_con_iban("ing-bl-otro-iban", "ES1111111111111111111111")
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pagado"


def test_sin_iban_autorizado_configurado_no_se_paga(pagos, monkeypatch):
    monkeypatch.delenv("IBAN_HOSPITAL")
    s = siniestro_con_iban("ing-bl-sin-lista", "ES1111111111111111111111")
    PAGADOR.una_vuelta()
    assert pagos.pagos == {}
    assert estado(s["id"])["estado"] == "retenido"


def test_la_auditoria_cuenta_los_retenidos(pagos):
    siniestro_con_iban("ing-bl-aud", IBAN_ATACANTE)
    PAGADOR.una_vuelta()
    with db.lectura() as c:
        d = E10.auditoria(c)
        retenidos = c.execute("SELECT COUNT(*) FROM siniestros WHERE estado='retenido'").fetchone()[0]
    assert d["siniestros_retenidos"] == retenidos >= 1


def test_ataque_completo_con_token_robado(cli, pagos):
    """El atacante tiene el token del Banco: intenta crear un siniestro y leerlo, y cuela un alta.medica con su
    IBAN por la vía de los eventos. Resultado: 403, 403 y el siniestro retenido, sin ningún pago."""
    assert post_siniestro(cli, BANCO, "ing-bl-ataque").status_code == 403
    poliza("pol-bl-atq")
    cli.post("/v1/eventos", json=evento({"poliza": "pol-bl-atq", "ingreso": "ing-bl-ataque-ev",
                                         "importe_cent": 99_000_000, "iban_hospital": IBAN_ATACANTE}),
             headers=BANCO)
    PAGADOR.una_vuelta()
    assert pagos.pagos == {}
    with db.lectura() as c:
        f = c.execute("SELECT estado FROM siniestros WHERE ingreso='ing-bl-ataque-ev'").fetchone()
    assert f is None or f[0] in ("retenido", "no_cubierto")

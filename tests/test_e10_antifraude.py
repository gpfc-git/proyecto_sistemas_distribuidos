"""E10 · Segunda capa de defensa: aunque alguien se haga pasar por el Hospital (las claves de todos los
servicios están publicadas), no puede vaciar la cuenta ni moverse sin dejar rastro.

  · Límites antifraude en el pagador: importe máximo por siniestro, tope pagado en 24 h y máximo de
    siniestros por póliza en 24 h. Lo que se pase queda «retenido» con su motivo.
  · Registro de seguridad persistente (tabla seguridad_eventos), agrupado para no amplificar un ataque.
  · Pólizas: solo la propia Aseguradora. Analítica: solo el inspector.
"""
import uuid

import pytest

from app import dominio
from app.comun import cliente, db
from tests.conftest import cab
from tests.e10_comun import E10, SINIESTROS, entorno_e10, poliza  # noqa: F401
from tests.test_e10_pagador import PagosFalso, vaciar_cola

PAGADOR = E10.pagador
SEGURIDAD = E10.seguridad
IBAN = "ES0000000000000000000000"
HOSPITAL = cab("servicio-hospital", "servicio")
INSPECTOR = cab("inspector-1", "inspector")


def uid(p):
    return f"{p}-{uuid.uuid4().hex[:8]}"


@pytest.fixture(autouse=True)
def eventos_a_e10(monkeypatch):
    monkeypatch.setattr(dominio, "al_recibir_evento", E10.al_recibir_evento)


@pytest.fixture
def pagos(monkeypatch):
    monkeypatch.setenv("URL_PAGOS", "http://pagos.prueba")
    monkeypatch.setenv("IBAN_ASEGURADORA", "ES00ASEGURADORA")
    monkeypatch.setenv("IBAN_HOSPITAL", IBAN)
    falso = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", falso)
    vaciar_cola()
    return falso


def crear(pol, importe):
    with db.transaccion() as c:
        return SINIESTROS.crear(c, pol, uid("ing"), importe)


def estado(sid):
    with db.lectura() as c:
        return c.execute("SELECT estado FROM siniestros WHERE id=?", (sid,)).fetchone()[0]


def pedidos(pagos):
    """Claves de pago pedidas a Pagos (la clave es siniestro-<id>)."""
    return set(pagos.por_clave)


def pagar_todo():
    """Varias vueltas del pagador, sin esperar a «proximo» (en las pruebas no queremos dormir)."""
    for _ in range(4):
        with db.transaccion() as c:
            c.execute("UPDATE siniestros SET proximo=0 WHERE estado IN ('pendiente','en_pago') AND proximo < 9e17")
        PAGADOR.una_vuelta()


def registro(tipo=None, sub=None, contiene=None):
    with db.lectura() as c:
        filas = [dict(f) for f in c.execute("SELECT * FROM seguridad_eventos ORDER BY id")]
    return [f for f in filas if (tipo is None or f["tipo"] == tipo) and (sub is None or f["sub"] == sub)
            and (contiene is None or contiene in (f["detalle"] or ""))]


# --- Límites antifraude del pagador -------------------------------------------------------------------

def test_importe_por_encima_del_maximo_queda_retenido(pagos, monkeypatch):
    monkeypatch.setenv("IMPORTE_MAX_CENT", "50000")
    pol = poliza(uid("pol"), plan="completo")
    normal, enorme = crear(pol, 40_000), crear(pol, 60_000)
    pagar_todo()
    assert estado(normal["id"]) == "pagado"
    assert estado(enorme["id"]) == "retenido"
    assert f"siniestro-{enorme['id']}" not in pedidos(pagos)          # ni se pide el pago
    assert registro("siniestro_retenido", contiene=enorme["id"])     # y queda el motivo


def test_tope_de_dinero_pagado_en_24_horas(pagos, monkeypatch):
    with db.lectura() as c:
        ya = c.execute("SELECT COALESCE(SUM(importe_cent),0) FROM siniestros "
                       "WHERE estado IN ('en_pago','pagado') AND creado >= unixepoch() - 86400").fetchone()[0]
    monkeypatch.setenv("LIMITE_DIARIO_CENT", str(ya + 2_500))
    s = [crear(poliza(uid("pol"), plan="completo"), 1_000) for _ in range(3)]
    pagar_todo()
    assert [estado(x["id"]) for x in s] == ["pagado", "pagado", "retenido"]


def test_lo_que_ya_se_esta_pagando_cuenta_para_el_tope(pagos, monkeypatch):
    """Un pago en curso (en_pago) también es dinero que sale: si no contara, dos réplicas o una saga
    lenta dejarían pasar más del tope."""
    with db.lectura() as c:
        ya = c.execute("SELECT COALESCE(SUM(importe_cent),0) FROM siniestros "
                       "WHERE estado IN ('en_pago','pagado') AND creado >= unixepoch() - 86400").fetchone()[0]
    en_curso = crear(poliza(uid("pol"), plan="completo"), 1_000)
    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET estado='en_pago', pago_id='saga-lenta', proximo=9e18 WHERE id=?",
                  (en_curso["id"],))
    monkeypatch.setenv("LIMITE_DIARIO_CENT", str(ya + 1_500))
    nuevo = crear(poliza(uid("pol"), plan="completo"), 1_000)
    pagar_todo()
    assert estado(nuevo["id"]) == "retenido"


def test_maximo_de_siniestros_por_poliza_en_24_horas(pagos, monkeypatch):
    monkeypatch.setenv("MAX_SINIESTROS_POLIZA_DIA", "2")
    pol, otra = poliza(uid("pol"), plan="completo"), poliza(uid("pol"), plan="completo")
    mios = [crear(pol, 1_000) for _ in range(3)]
    ajeno = crear(otra, 1_000)
    pagar_todo()
    assert [estado(x["id"]) for x in mios] == ["pagado", "pagado", "retenido"]
    assert estado(ajeno["id"]) == "pagado"                           # las demás pólizas no se ven afectadas


def test_lo_normal_se_sigue_pagando(pagos):
    s = crear(poliza(uid("pol"), plan="completo"), 12_345)
    pagar_todo()
    assert estado(s["id"]) == "pagado"


def test_el_iban_se_compara_sin_espacios_ni_minusculas(pagos, monkeypatch):
    """El mismo IBAN escrito de otra forma (con espacios, en minúsculas) no puede dejar un siniestro retenido."""
    monkeypatch.setenv("IBAN_HOSPITAL", "es00 0000 0000 0000 0000 0000")
    pol = poliza(uid("pol"), plan="completo")
    with db.transaccion() as c:
        s = SINIESTROS.crear(c, pol, uid("ing"), 1_000, iban_hospital="ES 0000000000000000000000")
    pagar_todo()
    assert estado(s["id"]) == "pagado"
    pagado = [p for p in pagos.pagos.values() if p["importe_cent"] == 1_000][-1]
    assert pagado["cobrador_iban"] == IBAN                           # a Pagos le llega bien escrito


def test_un_retenido_no_se_vuelve_a_mirar(pagos, monkeypatch):
    monkeypatch.setenv("IMPORTE_MAX_CENT", "100")
    s = crear(poliza(uid("pol"), plan="completo"), 1_000)
    pagar_todo()
    monkeypatch.setenv("IMPORTE_MAX_CENT", "100000000")              # ni subiendo el límite se paga solo
    pagar_todo()
    assert estado(s["id"]) == "retenido"


# --- Registro de seguridad ----------------------------------------------------------------------------

def test_acceso_denegado_queda_registrado(cli):
    sub = uid("servicio-banco")
    r = cli.post("/v1/siniestros", json={"poliza": "x", "ingreso": uid("i"), "importe_cent": 1},
                 headers={**cab(sub, "servicio"), "Idempotency-Key": uid("k")})
    assert r.status_code == 403
    assert registro("acceso_denegado", sub=sub)


def test_un_ataque_no_llena_el_registro(cli):
    sub = uid("servicio-banco")
    for _ in range(30):
        cli.get("/v1/polizas/x/cobertura?acto=ingreso", headers=cab(sub, "servicio"))
    assert len(registro("acceso_denegado", sub=sub)) == 1           # agrupado: una fila por ventana


def test_evento_descartado_queda_registrado(cli):
    ev = {"id": uid("ev"), "tipo": "alta.medica", "origen": "hospital", "datos": {"poliza": "p"}}
    assert cli.post("/v1/eventos", json=ev, headers=HOSPITAL).status_code == 200
    assert registro("evento_descartado", contiene=ev["id"])


def test_evento_de_otro_origen_queda_registrado(cli):
    ev = {"id": uid("ev"), "tipo": "alta.medica", "origen": "banco",
          "datos": {"poliza": "p", "ingreso": uid("i"), "importe_cent": 1}}
    assert cli.post("/v1/eventos", json=ev, headers=HOSPITAL).status_code == 200
    assert registro("evento_descartado", contiene=ev["id"])


def test_el_inspector_ve_el_registro_y_nadie_mas(cli):
    sub = uid("servicio-banco")
    cli.get("/v1/polizas/x/cobertura?acto=ingreso", headers=cab(sub, "servicio"))
    r = cli.get("/v1/seguridad/eventos", headers=INSPECTOR)
    assert r.status_code == 200
    assert any(e["sub"] == sub for e in r.json()["eventos"])
    assert cli.get("/v1/seguridad/eventos", headers=HOSPITAL).status_code == 403
    assert cli.get("/v1/seguridad/eventos", headers=cab("ana", "ciudadano")).status_code == 403


def test_la_auditoria_avisa_de_alertas(cli):
    sub = uid("servicio-banco")
    cli.get("/v1/polizas/x/cobertura?acto=ingreso", headers=cab(sub, "servicio"))
    with db.lectura() as c:
        assert E10.auditoria(c)["alertas_seguridad_24h"] >= 1


# --- Quién puede qué -----------------------------------------------------------------------------------

def test_solo_la_aseguradora_crea_polizas(cli):
    cuerpo = {"titular": "ana", "plan": "basico", "iban": "ES00"}
    for quien, codigo in (("servicio-aseguradora", 201), ("servicio-hospital", 403), ("servicio-banco", 403)):
        r = cli.post("/v1/polizas", json=cuerpo, headers={**cab(quien, "servicio"), "Idempotency-Key": uid("k")})
        assert r.status_code == codigo, quien


def test_solo_el_inspector_ve_la_analitica(cli):
    ruta = "/v1/analitica/siniestralidad"
    assert cli.get(ruta, headers=INSPECTOR).status_code == 200
    assert cli.get(ruta, headers=HOSPITAL).status_code == 403
    assert cli.get(ruta, headers=cab("servicio-banco", "servicio")).status_code == 403

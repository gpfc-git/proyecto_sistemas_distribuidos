"""E07: API de declaraciones según el contrato P05 (S2/S7 idempotencia, S3/S4/S7 API y autorización). (Lucas)

Los endpoints están en dominio.py; aquí se demuestra que cumplen la ficha y el contrato:
  · POST /v1/declaraciones → 202, valida la entrada (400) y exige Idempotency-Key.
  · Misma clave y mismo cuerpo → misma respuesta y una sola declaración; misma clave y otro cuerpo → 409.
  · GET /v1/declaraciones/{id} y /v1/contribuyentes/{id}/situacion → solo el dueño o un inspector (403).
Cada prueba usa ciudadanos con nombre único para no chocar con el límite de 429 por usuario."""
import uuid

from app.comun import db
from tests.conftest import cab
from tests.test_e07_cola_cobro import cargar_e07   # carga el paquete e07 y monta su router

cargar_e07()

RUTA = "/v1/declaraciones"


def nuevo(nombre="ciu"):
    return f"{nombre}-{uuid.uuid4().hex[:8]}"


def cuerpo(ingresos=3_000_000, ejercicio=2025, iban="ES0000000000000000000001"):
    return {"ejercicio": ejercicio, "ingresos_cent": ingresos, "iban": iban}


def presentar(cli, sub, datos=None, clave=None, rol="ciudadano"):
    cabeceras = cab(sub, rol)
    if clave is not False:
        cabeceras["Idempotency-Key"] = clave or uuid.uuid4().hex
    return cli.post(RUTA, json=datos if datos is not None else cuerpo(), headers=cabeceras)


def declaraciones_de(sub):
    with db.lectura() as c:
        return c.execute("SELECT COUNT(*) FROM declaraciones WHERE contribuyente=?", (sub,)).fetchone()[0]


# ---------- POST /v1/declaraciones ----------

def test_post_responde_202_con_id_y_estado(cli):
    sub = nuevo()
    r = presentar(cli, sub)
    assert r.status_code == 202
    assert r.json()["id"] and r.json()["estado"] == "recibida"
    assert declaraciones_de(sub) == 1


def test_post_sin_token_401(cli):
    r = cli.post(RUTA, json=cuerpo(), headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 401


def test_post_solo_ciudadanos(cli):
    assert presentar(cli, nuevo("inspector"), rol="inspector").status_code == 403
    assert presentar(cli, nuevo("servicio"), rol="servicio").status_code == 403


def test_post_sin_idempotency_key_400(cli):
    sub = nuevo()
    r = presentar(cli, sub, clave=False)
    assert r.status_code == 400
    assert declaraciones_de(sub) == 0


def test_post_entrada_no_valida_400(cli):
    sub = nuevo()
    malos = [
        cuerpo(ingresos=-1),                                  # nada de importes negativos
        cuerpo(ingresos=100_000_001),                         # por encima del máximo del contrato
        cuerpo(ejercicio=-1),
        cuerpo(iban=""),
        {"ejercicio": 2025, "ingresos_cent": 1000},           # falta iban
        {**cuerpo(), "cuota_cent": 0},                        # campo de más (additionalProperties: false)
        {**cuerpo(), "ingresos_cent": "mucho"},
    ]
    for datos in malos:
        r = presentar(cli, sub, datos)
        assert r.status_code == 400, datos
        assert {"error", "detalle"} <= r.json().keys()        # formato de error del contrato
    assert declaraciones_de(sub) == 0


# ---------- Idempotencia (S2/S7) ----------

def test_misma_clave_mismo_cuerpo_cuenta_una_vez(cli):
    sub, clave = nuevo(), uuid.uuid4().hex
    r1 = presentar(cli, sub, clave=clave)
    r2 = presentar(cli, sub, clave=clave)                     # el cliente reintenta tras un plazo vencido
    assert r1.status_code == r2.status_code == 202
    assert r1.json() == r2.json()
    assert r2.headers.get("Idempotent-Replayed") == "true"
    assert declaraciones_de(sub) == 1


def test_misma_clave_otro_cuerpo_409(cli):
    sub, clave = nuevo(), uuid.uuid4().hex
    assert presentar(cli, sub, cuerpo(ingresos=1_000_000), clave).status_code == 202
    r = presentar(cli, sub, cuerpo(ingresos=2_000_000), clave)
    assert r.status_code == 409
    assert r.json()["error"] == "clave_reutilizada"
    assert declaraciones_de(sub) == 1


def test_la_clave_es_de_cada_usuario(cli):
    clave = uuid.uuid4().hex                                  # dos ciudadanos eligen la misma clave por casualidad
    ana, luis = nuevo("ana"), nuevo("luis")
    assert presentar(cli, ana, clave=clave).status_code == 202
    assert presentar(cli, luis, clave=clave).status_code == 202
    assert declaraciones_de(ana) == declaraciones_de(luis) == 1


# ---------- GET /v1/declaraciones/{id} (autorización por objeto) ----------

def test_get_el_dueno_ve_su_declaracion(cli):
    sub = nuevo()
    id_ = presentar(cli, sub, cuerpo(ingresos=1_234_500)).json()["id"]
    r = cli.get(f"{RUTA}/{id_}", headers=cab(sub))
    assert r.status_code == 200
    d = r.json()
    assert d["id"] == id_ and d["contribuyente"] == sub and d["ingresos_cent"] == 1_234_500
    assert {"estado", "resultado", "cuota_cent"} <= d.keys()


def test_get_otro_ciudadano_403(cli):
    id_ = presentar(cli, nuevo("duena")).json()["id"]
    assert cli.get(f"{RUTA}/{id_}", headers=cab(nuevo("curioso"))).status_code == 403


def test_get_inspector_ve_cualquiera(cli):
    id_ = presentar(cli, nuevo()).json()["id"]
    assert cli.get(f"{RUTA}/{id_}", headers=cab(nuevo("inspector"), "inspector")).status_code == 200


def test_get_no_existe_404_y_sin_token_401(cli):
    assert cli.get(f"{RUTA}/no-existe", headers=cab(nuevo())).status_code == 404
    assert cli.get(f"{RUTA}/no-existe").status_code == 401


# ---------- GET /v1/contribuyentes/{id}/situacion ----------

def test_situacion_propia(cli):
    sub = nuevo()
    ids = {presentar(cli, sub).json()["id"] for _ in range(2)}
    presentar(cli, nuevo("otro"))                             # la de otro no debe salir
    r = cli.get(f"/v1/contribuyentes/{sub}/situacion", headers=cab(sub))
    assert r.status_code == 200
    s = r.json()
    assert s["contribuyente"] == sub
    assert {d["id"] for d in s["declaraciones"]} == ids
    assert isinstance(s["movimientos"], list)


def test_situacion_de_otro_403_e_inspector_200(cli):
    sub = nuevo()
    presentar(cli, sub)
    ruta = f"/v1/contribuyentes/{sub}/situacion"
    assert cli.get(ruta, headers=cab(nuevo("curioso"))).status_code == 403
    assert cli.get(ruta, headers=cab(nuevo("servicio"), "servicio")).status_code == 403
    r = cli.get(ruta, headers=cab(nuevo("inspector"), "inspector"))
    assert r.status_code == 200 and len(r.json()["declaraciones"]) == 1

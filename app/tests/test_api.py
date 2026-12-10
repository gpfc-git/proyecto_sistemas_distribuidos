"""Contrato HTTP de Identidad (necesita fastapi y httpx; sin ellos se omiten)."""
import time
import uuid

import jwt

INSPECTOR = ("inspector-1", "clave-inspector")
SERVICIO = ("servicio-banco", "clave-banco")
ANA = ("ana", "clave-ana")


def k():
    return {"Idempotency-Key": uuid.uuid4().hex}


def test_salud_info_y_metricas(cli):
    assert cli.get("/salud/vivo").status_code == 200
    assert cli.get("/salud/listo").status_code == 200
    assert cli.get("/info").json()["dependencias"] == ["notificaciones"]
    assert "p99_ms" in cli.get("/metricas").json()


def test_tokens_y_jwks(cli):
    r = cli.post("/v1/tokens", json={"usuario": ANA[0], "clave": ANA[1]})
    assert r.status_code == 200 and r.json()["expira_en"] == 900
    j = cli.get("/.well-known/jwks.json")
    assert j.status_code == 200 and j.headers["cache-control"] == "max-age=600"
    kid = jwt.get_unverified_header(r.json()["token"])["kid"]
    assert kid in {x["kid"] for x in j.json()["keys"]}
    assert cli.post("/v1/tokens", json={"usuario": "ana", "clave": "mala"}).status_code == 401
    assert cli.post("/v1/tokens", json={"usuario": "ana"}).status_code == 400
    assert cli.post("/v1/tokens", json={"usuario": "ana", "clave": "x", "otro": 1}).status_code == 400


def test_sin_token_caducado_o_firma_mala_401(cli, esquema):
    assert cli.get("/v1/auditoria").status_code == 401
    assert cli.get("/v1/auditoria", headers={"Authorization": "Bearer basura"}).status_code == 401
    from cryptography.hazmat.primitives.asymmetric import rsa
    ajena = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = next(iter(esquema.claves_publicas()))
    ahora = int(time.time())
    for exp in (ahora - 10, ahora + 900):          # caducado, y firmado con otra clave
        t = jwt.encode({"sub": "ana", "rol": "inspector", "exp": exp}, ajena, algorithm="RS256", headers={"kid": kid})
        assert cli.get("/v1/auditoria", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_auditoria_solo_inspector(cli, cab):
    assert cli.get("/v1/auditoria", headers=cab(*ANA)).status_code == 403
    r = cli.get("/v1/auditoria", headers=cab(*INSPECTOR))
    assert r.status_code == 200 and {"tokens_emitidos", "logins_fallidos", "usuarios"} <= r.json().keys()


def test_alta_de_usuario(cli, cab):
    uid = "nuevo-" + uuid.uuid4().hex[:6]
    cuerpo = {"id": uid, "nombre": "Nuevo", "rol": "ciudadano", "clave": "pepe1234"}
    h = cab(*SERVICIO, **k())
    r = cli.post("/v1/usuarios", json=cuerpo, headers=h)
    assert r.status_code == 201 and r.json() == {"id": uid, "nombre": "Nuevo", "rol": "ciudadano"}
    assert cli.post("/v1/usuarios", json=cuerpo, headers=h).headers["Idempotent-Replayed"] == "true"      # misma clave
    assert cli.post("/v1/usuarios", json=cuerpo, headers=cab(*SERVICIO, **k())).status_code == 409         # otro intento
    assert cli.post("/v1/usuarios", json=cuerpo | {"nombre": "Otro"}, headers=h).status_code == 409        # clave reutilizada
    assert cli.post("/v1/usuarios", json=cuerpo, headers=cab(*ANA, **k())).status_code == 403
    assert cli.post("/v1/usuarios", json=cuerpo, headers=cab(*SERVICIO)).status_code == 400                # sin Idempotency-Key
    assert cli.post("/v1/usuarios", json=cuerpo | {"rol": "inspector"}, headers=cab(*SERVICIO, **k())).status_code == 400
    assert cli.post("/v1/tokens", json={"usuario": uid, "clave": "pepe1234"}).status_code == 200            # ya puede entrar


def test_leer_usuario_sin_clave(cli, cab):
    r = cli.get("/v1/usuarios/ana", headers=cab(*SERVICIO))
    assert r.status_code == 200 and r.json() == {"id": "ana", "nombre": "Ana", "rol": "ciudadano"}
    assert cli.get("/v1/usuarios/nadie", headers=cab(*SERVICIO)).status_code == 404
    assert cli.get("/v1/usuarios/ana", headers=cab(*ANA)).status_code == 403


def test_rotacion(cli, cab):
    viejo = cli.post("/v1/tokens", json={"usuario": ANA[0], "clave": ANA[1]}).json()["token"]
    assert cli.post("/v1/claves/rotacion", json={}, headers=cab(*ANA, **k())).status_code == 403
    assert cli.post("/v1/claves/rotacion", json={}, headers=cab(*INSPECTOR)).status_code == 400
    r = cli.post("/v1/claves/rotacion", json={}, headers=cab(*INSPECTOR, **k()))
    assert r.status_code == 201
    kids = {x["kid"] for x in cli.get("/.well-known/jwks.json").json()["keys"]}
    assert r.json()["kid"] in kids and jwt.get_unverified_header(viejo)["kid"] in kids
    assert cli.get("/v1/auditoria", headers={"Authorization": f"Bearer {viejo}"}).status_code == 403    # vale (no es inspector)


def test_limite_de_intentos_429(cli):
    for _ in range(5):
        assert cli.post("/v1/tokens", json={"usuario": "ana-lenta", "clave": "x"}).status_code == 401
    r = cli.post("/v1/tokens", json={"usuario": "ana-lenta", "clave": "x"})
    assert r.status_code == 429 and "retry-after" in r.headers
    assert cli.post("/v1/tokens", json={"usuario": ANA[0], "clave": ANA[1]}).status_code == 200

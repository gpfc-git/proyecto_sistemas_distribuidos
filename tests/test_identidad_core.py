"""Lógica de Identidad sin FastAPI: se puede ejecutar aunque solo estén pyjwt y cryptography."""
import time
import uuid

import jwt
import pytest

from app.comun import db


def _usuario(i, rol="ciudadano", clave="secreta"):
    uid = f"u-{uuid.uuid4().hex[:8]}"
    salt, h = i.hash_clave(clave)
    with db.transaccion() as c:
        i.crear_usuario(c, uid, "Nombre " + uid, rol, salt, h)
    return uid


def test_semilla_cargada(esquema):
    assert esquema.datos_publicos("inspector-1")["rol"] == "inspector"
    assert esquema.datos_publicos("servicio-banco")["rol"] == "servicio"
    assert esquema.cargar_semilla() == 0          # repetirla no duplica


def test_login_emite_rs256_verificable_con_el_jwks(esquema):
    r = esquema.login("servicio-banco", "clave-banco")
    assert r["expira_en"] == 900
    kid = jwt.get_unverified_header(r["token"])["kid"]
    claves = esquema.claves_publicas()
    datos = jwt.decode(r["token"], claves[kid], algorithms=["RS256"])
    assert datos["sub"] == "servicio-banco" and datos["rol"] == "servicio" and datos["servicio"] == "banco"
    assert 890 <= datos["exp"] - datos["iat"] <= 900
    jwk = esquema.jwks()["keys"][0]
    assert {"kid", "alg", "use", "n", "e"} <= jwk.keys() and "d" not in jwk      # nunca la privada


def test_clave_incorrecta_y_usuario_inexistente_dan_lo_mismo(esquema):
    for usuario, clave in (("ana", "mala"), ("no-existe", "x")):
        with pytest.raises(esquema.Fallo) as e:
            esquema.login(usuario, clave)
        assert e.value.codigo == 401 and e.value.error == "credenciales_incorrectas"


def test_429_por_usuario_sin_bloquear_a_los_demas(esquema):
    victima = _usuario(esquema)
    for _ in range(esquema.MAX_FALLOS):
        with pytest.raises(esquema.Fallo) as e:
            esquema.login(victima, "mala")
        assert e.value.codigo == 401
    with pytest.raises(esquema.Fallo) as e:
        esquema.login(victima, "secreta")          # incluso con la clave buena, mientras dura el bloqueo
    assert e.value.codigo == 429 and int(e.value.headers["Retry-After"]) >= 1
    assert esquema.login("ana", "clave-ana")["token"]       # otro usuario sigue entrando


def test_rotacion_la_anterior_sigue_valiendo_y_luego_se_retira(esquema):
    antiguo = esquema.login("ana", "clave-ana")["token"]
    kid_antigua = jwt.get_unverified_header(antiguo)["kid"]
    with db.transaccion() as c:
        nueva = esquema.rotar_claves(c)
    claves = esquema.claves_publicas(True)
    assert nueva["kid"] in claves and kid_antigua in claves
    assert jwt.decode(antiguo, claves[kid_antigua], algorithms=["RS256"])["sub"] == "ana"
    assert jwt.get_unverified_header(esquema.login("ana", "clave-ana")["token"])["kid"] == nueva["kid"]
    with db.transaccion() as c:                    # pasan 15 minutos
        c.execute("UPDATE claves SET retirar_en=? WHERE kid=?", (time.time() - 1, kid_antigua))
    assert kid_antigua not in esquema.claves_publicas(True)


def test_token_de_otra_clave_no_vale(esquema):
    from cryptography.hazmat.primitives.asymmetric import rsa
    ajena = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    falso = jwt.encode({"sub": "ana", "rol": "inspector", "exp": int(time.time()) + 900}, ajena,
                       algorithm="RS256", headers={"kid": next(iter(esquema.claves_publicas()))})
    kid = jwt.get_unverified_header(falso)["kid"]
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(falso, esquema.claves_publicas()[kid], algorithms=["RS256"])


def test_clave_con_hash_y_sal_propia(esquema):
    a, b = _usuario(esquema, clave="igual"), _usuario(esquema, clave="igual")
    with db.lectura() as c:
        fa, fb = (c.execute("SELECT salt, hash FROM usuarios WHERE id=?", (u,)).fetchone() for u in (a, b))
    assert fa["salt"] != fb["salt"] and fa["hash"] != fb["hash"] and b"igual" not in fa["hash"]


def test_alta_repetida_409_y_datos_publicos_sin_clave(esquema):
    uid = _usuario(esquema)
    salt, h = esquema.hash_clave("x")
    with pytest.raises(esquema.Fallo) as e, db.transaccion() as c:
        esquema.crear_usuario(c, uid, "otro", "ciudadano", salt, h)
    assert e.value.codigo == 409
    assert set(esquema.datos_publicos(uid)) == {"id", "nombre", "rol"}
    with pytest.raises(esquema.Fallo) as e:
        esquema.datos_publicos("nadie")
    assert e.value.codigo == 404


def test_auditoria_cuenta(esquema):
    with db.lectura() as c:
        antes = esquema.auditoria(c)
    esquema.login("ana", "clave-ana")
    with pytest.raises(esquema.Fallo):
        esquema.login("ana", "mala")
    with db.lectura() as c:
        ahora = esquema.auditoria(c)
    assert ahora["tokens_emitidos"] == antes["tokens_emitidos"] + 1
    assert ahora["logins_fallidos"] == antes["logins_fallidos"] + 1
    assert {"tokens_emitidos", "logins_fallidos", "usuarios"} <= ahora.keys()


def _outbox(tipo):
    with db.lectura() as c:
        return [r for r in c.execute("SELECT cuerpo FROM outbox WHERE tipo=?", (tipo,)).fetchall()]


def test_eventos_usuario_creado_y_sesion_sospechosa(esquema, monkeypatch):
    monkeypatch.setenv("URL_NOTIFICACIONES", "http://notificaciones.test")
    antes_u, antes_s = len(_outbox("usuario.creado")), len(_outbox("sesion.sospechosa"))
    uid = _usuario(esquema)
    assert len(_outbox("usuario.creado")) == antes_u + 1
    for _ in range(esquema.MAX_FALLOS):
        with pytest.raises(esquema.Fallo):
            esquema.login(uid, "mala")
    assert len(_outbox("sesion.sospechosa")) == antes_s + 1          # una sola vez al llegar al límite
    with pytest.raises(esquema.Fallo):
        esquema.login(uid, "mala")                                   # 429: no vuelve a avisar
    assert len(_outbox("sesion.sospechosa")) == antes_s + 1


def test_semilla_ignora_entradas_invalidas(esquema, tmp_path):
    f = tmp_path / "s.json"
    f.write_text('[{"id":"sem-ok","rol":"servicio","clave":"c"},{"id":"sem-mal","rol":"dios","clave":"c"},{"clave":"x"}]')
    assert esquema.cargar_semilla(str(f)) == 1
    assert esquema.datos_publicos("sem-ok")["nombre"] == "sem-ok"
    assert esquema.cargar_semilla(str(tmp_path)) == 0               # un directorio no rompe el arranque

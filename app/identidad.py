import hashlib
import hmac
import json
import logging
import math
import os
import threading
import time
import uuid

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import config
from app.comun import db, eventos

log = logging.getLogger("identidad")

# Tiempo va siempre en segundos
TOKEN_TTL = 900            # 15 min
GRACIA_CLAVE = 900         # la clave anterior sigue publicada 15 min tras una rotación
MAX_FALLOS = 5             # intentos fallidos por usuario ...
VENTANA = 60               # ... en esta ventana (s) → 429
CACHE_CLAVES = 5.0         # s que cada proceso recuerda las claves antes de releerlas de la BD
ROLES = ("ciudadano", "profesional", "servicio", "inspector")
SEMILLA_RUTA = os.environ.get("USUARIOS_SEMILLA") or "semilla.json"   # por defecto, junto al directorio de trabajo
SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32)    # ~16 MB: cabe en el límite de 384 MB del contenedor

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (id TEXT PRIMARY KEY, nombre TEXT NOT NULL, rol TEXT NOT NULL,
  salt BLOB NOT NULL, hash BLOB NOT NULL, creado REAL DEFAULT (unixepoch('subsec')));
CREATE TABLE IF NOT EXISTS claves (kid TEXT PRIMARY KEY, privada TEXT NOT NULL, creada REAL NOT NULL,
  activa INTEGER NOT NULL DEFAULT 1, retirar_en REAL);
CREATE TABLE IF NOT EXISTS intentos (usuario TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_intentos ON intentos (usuario, ts);
CREATE TABLE IF NOT EXISTS contadores (nombre TEXT PRIMARY KEY, valor INTEGER NOT NULL DEFAULT 0);
"""


class Fallo(Exception):
    def __init__(self, codigo: int, error: str, detalle: str, headers: dict | None = None):
        super().__init__(detalle)
        self.codigo, self.error, self.detalle, self.headers = codigo, error, detalle, headers


#### claves de usuario (scrypt con sal aleatoria por usuario)
def hash_clave(clave: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or os.urandom(16)
    return salt, hashlib.scrypt(clave.encode(), salt=salt, **SCRYPT)


def clave_correcta(clave: str, salt: bytes, esperado: bytes) -> bool:
    return hmac.compare_digest(hashlib.scrypt(clave.encode(), salt=salt, **SCRYPT), esperado)

# No sniffin' - Consistencia de tiempo en respuestas falsas
_SAL_FALSA, _HASH_FALSO = hash_clave("clave-que-nadie-tiene")


#### claves RS256 persistidas en la BD compartida
_estado = {"hasta": 0.0, "activa": None, "publicas": {}}
_cerrojo = threading.RLock()
_listo = False


def _nueva_clave(c, ahora: float) -> str:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
    kid = uuid.uuid4().hex[:12]
    c.execute("INSERT INTO claves (kid, privada, creada, activa) VALUES (?,?,?,1)", (kid, pem, ahora))
    return kid


_SQL_VIGENTES = "SELECT kid, privada, activa FROM claves WHERE activa=1 OR retirar_en>? ORDER BY creada DESC, rowid DESC"


def _estado_claves(forzar: bool = False) -> dict:
    with _cerrojo:
        ahora = time.time()
        if not forzar and ahora < _estado["hasta"] and _estado["activa"]:
            return _estado
        with db.lectura() as c:
            filas = c.execute(_SQL_VIGENTES, (ahora,)).fetchall()
        if not any(f["activa"] for f in filas):
            with db.transaccion() as c:        # nadie la ha creado aún: BEGIN IMMEDIATE evita dos claves a la vez
                if not c.execute("SELECT 1 FROM claves WHERE activa=1").fetchone():
                    _nueva_clave(c, ahora)
                filas = c.execute(_SQL_VIGENTES, (ahora,)).fetchall()
        privadas = {f["kid"]: serialization.load_pem_private_key(f["privada"].encode(), password=None) for f in filas}
        kid_activa = next(f["kid"] for f in filas if f["activa"])
        _estado.update(hasta=ahora + CACHE_CLAVES, activa=(kid_activa, privadas[kid_activa]),
                       publicas={k: p.public_key() for k, p in privadas.items()})
        return _estado


def claves_publicas(forzar: bool = False) -> dict:
    return _estado_claves(forzar)["publicas"]


def jwks() -> dict:
    keys = [jwt.algorithms.RSAAlgorithm.to_jwk(pub, as_dict=True) | {"kid": kid, "alg": "RS256", "use": "sig"}
            for kid, pub in claves_publicas(True).items()]
    return {"keys": keys}


def rotar_claves(c) -> dict:
    ahora = time.time()
    c.execute("UPDATE claves SET activa=0, retirar_en=? WHERE activa=1", (ahora + GRACIA_CLAVE,))
    kid = _nueva_clave(c, ahora)
    _estado["hasta"] = 0.0                       # este proceso relee las claves en la próxima petición
    return {"kid": kid, "anteriores_publicadas_hasta": int(ahora + GRACIA_CLAVE)}


#### contadores de auditoría
def sumar(c, nombre: str, n: int = 1):
    c.execute("INSERT INTO contadores (nombre, valor) VALUES (?,?) "
              "ON CONFLICT(nombre) DO UPDATE SET valor = valor + excluded.valor", (nombre, n))


#### arranque: clave RS256 y usuarios semilla del profesor
def _entradas_semilla(ruta: str) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    datos = datos.get("usuarios", []) if isinstance(datos, dict) else datos
    validos = [d for d in datos if isinstance(d.get("id"), str) and isinstance(d.get("clave"), str) and d.get("rol") in ROLES]
    if len(validos) < len(datos):
        log.warning("semilla: %d entradas ignoradas", len(datos) - len(validos))
    return [d | {"nombre": d.get("nombre") or d["id"]} for d in validos]


def cargar_semilla(ruta: str = "") -> int:
    ruta = ruta or SEMILLA_RUTA
    if not os.path.isfile(ruta):
        log.warning("semilla: NO se cargan usuarios, no existe el fichero %r (directorio actual: %s)", ruta, os.getcwd())
        return 0
    nuevos = 0
    with db.transaccion() as c:
        for u in _entradas_semilla(ruta):
            if c.execute("SELECT 1 FROM usuarios WHERE id=?", (u["id"],)).fetchone():
                continue
            salt, h = hash_clave(u["clave"])
            c.execute("INSERT INTO usuarios (id, nombre, rol, salt, hash) VALUES (?,?,?,?,?)",
                      (u["id"], u["nombre"], u["rol"], salt, h))
            nuevos += 1
    log.info("semilla: %d usuarios nuevos", nuevos)
    return nuevos


def iniciar():
    global _listo
    if _listo:
        return
    with _cerrojo:
        if _listo:
            return
        _estado_claves()
        cargar_semilla()
        _listo = True


#### tokens
def emitir_token(uid: str, rol: str) -> dict:
    kid, priv = _estado_claves()["activa"]
    ahora = int(time.time())
    carga = {"sub": uid, "rol": rol, "iat": ahora, "exp": ahora + TOKEN_TTL}
    if rol == "servicio":
        carga["servicio"] = uid.removeprefix("servicio-")
    return {"token": jwt.encode(carga, priv, algorithm="RS256", headers={"kid": kid}), "expira_en": TOKEN_TTL}


def login(usuario: str, clave: str) -> dict:
    iniciar()
    ahora = time.time()
    with db.lectura() as c:
        n, primero = c.execute("SELECT COUNT(*), MIN(ts) FROM intentos WHERE usuario=? AND ts>?",
                               (usuario, ahora - VENTANA)).fetchone()
        u = c.execute("SELECT * FROM usuarios WHERE id=?", (usuario,)).fetchone()
    if n >= MAX_FALLOS:                          # solo se frena a ESTE usuario; el resto sigue entrando
        espera = max(1, math.ceil(primero + VENTANA - ahora))
        raise Fallo(429, "demasiados_intentos", "demasiados intentos fallidos para este usuario",
                    {"Retry-After": str(espera)})
    if u:
        ok = clave_correcta(clave, u["salt"], u["hash"])
    else:
        clave_correcta(clave, _SAL_FALSA, _HASH_FALSO)       # mismo coste: no se distingue «no existe» de «clave mala»
        ok = False
    if not ok:
        with db.transaccion() as c:
            c.execute("INSERT INTO intentos (usuario, ts) VALUES (?,?)", (usuario, ahora))
            c.execute("DELETE FROM intentos WHERE ts<?", (ahora - VENTANA,))
            sumar(c, "logins_fallidos")
            total = c.execute("SELECT COUNT(*) FROM intentos WHERE usuario=? AND ts>?",
                              (usuario, ahora - VENTANA)).fetchone()[0]
            if total == MAX_FALLOS and config.url_de("notificaciones"):
                eventos.publicar(c, "notificaciones", "sesion.sospechosa", {"usuario": usuario, "intentos": total})
        raise Fallo(401, "credenciales_incorrectas", "usuario o clave incorrectos")
    resultado = emitir_token(u["id"], u["rol"])
    with db.transaccion() as c:
        c.execute("DELETE FROM intentos WHERE usuario=?", (usuario,))
        sumar(c, "tokens_emitidos")
    return resultado


#### usuarios
def crear_usuario(c, uid: str, nombre: str, rol: str, salt: bytes, h: bytes) -> dict:
    """Dentro de la transacción de la idempotencia. 409 si el id ya existe."""
    if c.execute("SELECT 1 FROM usuarios WHERE id=?", (uid,)).fetchone():
        raise Fallo(409, "usuario_existe", f"ya existe {uid}")
    c.execute("INSERT INTO usuarios (id, nombre, rol, salt, hash) VALUES (?,?,?,?,?)", (uid, nombre, rol, salt, h))
    if config.url_de("notificaciones"):
        eventos.publicar(c, "notificaciones", "usuario.creado", {"id": uid, "rol": rol})
    return {"id": uid, "nombre": nombre, "rol": rol}


def datos_publicos(uid: str) -> dict:
    iniciar()
    with db.lectura() as c:
        f = c.execute("SELECT id, nombre, rol FROM usuarios WHERE id=?", (uid,)).fetchone()
    if not f:
        raise Fallo(404, "no_existe", uid)
    return dict(f)

# Aqui contamos tokens emitidos, logins fallidos, usuarios creados (num total), y eventos por notificar
def auditoria(c) -> dict:
    cont = dict(c.execute("SELECT nombre, valor FROM contadores").fetchall())
    return {"tokens_emitidos": cont.get("tokens_emitidos", 0), "logins_fallidos": cont.get("logins_fallidos", 0),
            "usuarios": c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0],
            "eventos_pendientes": eventos.pendientes()}

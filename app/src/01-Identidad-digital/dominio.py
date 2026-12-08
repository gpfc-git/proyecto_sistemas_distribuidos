"""LO VUESTRO. Este fichero es un EJEMPLO con todas las piezas: sustituidlo por los endpoints de vuestra ficha.

El ejemplo: «registros» de un ciudadano con un importe. Enseña
  · idempotencia (POST con Idempotency-Key, en la misma transacción que el efecto),
  · validación de entradas (pydantic → 400),
  · autorización por objeto (solo el dueño o un inspector → si no, 403),
  · publicar un evento con outbox y recibir eventos de otros,
  · llamar a otro servicio con plazo, reintentos y cortacircuitos, y un modo degradado.
"""
import uuid
import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.comun import auth, cliente, eventos
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

#from .Redis_methods import RedisConnection
from .Tables_logic import UsersTableManager, IdempotencyTableManager
from .Request_models import ValidTokenRequest, AccessTokenRequest
from .encryption import EncryptionRSA
from .token_logic import full_token_validation


router = APIRouter(prefix="/v1")

# Servicios a los que llamáis (de vuestra ficha). Salen en /info y en /salud/listo.
DEPENDENCIAS = ["identidad", "notificaciones"]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS registros (id TEXT PRIMARY KEY, dueno TEXT, texto TEXT, importe_cent INTEGER,
  creado REAL DEFAULT (unixepoch('subsec')));
"""

#Unfortunate Globals
# I don't know how to make this properly with mee
table = UsersTableManager()
idempotency_table = IdempotencyTableManager()
#connection = RedisConnection()
encryption = EncryptionRSA() # once completed
## api subfunctions

def token_checker_api(request: AccessTokenRequest, user_table :UsersTableManager, encrypt :EncryptionRSA,
                allowed :list[str]) -> dict:
    token = full_token_validation(request.token.encode("utf-8"), user_table,  # connection,
                                  encrypt.decode_key)
    if token is None:
        raise HTTPException(status_code=400, detail={"error": "invalid token"})

    if token["user_role"] not in allowed:
        raise HTTPException(status_code=403, detail={"error": "unauthorized access"})

    return token




#### Where api starts

@router.post("/Tokens", status_code=202)
def tokens(request: ValidTokenRequest):
    REQUEST_NAME = "Tokens"
    previous = idempotency_table.load(request.idempotency_key, REQUEST_NAME)
    if previous is not None:
        return previous

    attempt = table.login(request.username, request.password)
    if attempt.get("error", None) is not None:
        raise HTTPException(status_code=400,detail={"error":attempt["error"]})

    attempt["expiration"] = datetime.datetime.now().timestamp()
    token = encryption.encrypt(attempt)

    ret = {"token": token}
    idempotency_table.store(request.idempotency_key, REQUEST_NAME, ret)
    return ret




@router.get("/.well-known/jwks.json")
def jwks():
    #in case we add redis
    # response = connection.get_public_keys
    # keys: list[str] =  [v.decode() for _,v in response.keys()]
    keys = []
    if keys == []:
        keys = [encryption.public_key]
    return {"keys": keys}


@router.post("/usuarios")
def Users(request: AccessTokenRequest):
    REQUEST_NAME = "Usuarios"
    USER_CLASS_ACCESS:list[str] = ["inspector", "servicio"]

    previous = idempotency_table.load(request.idempotency_key, REQUEST_NAME)
    if previous is not None:
        return previous

    token_checker_api(request, table, encryption, USER_CLASS_ACCESS)
    ret = table.all_users_all_info()
    idempotency_table.store(request.idempotency_key, REQUEST_NAME, ret)
    return ret





@router.get("/usuarios/{id}")
def Users_find(id: str, request: AccessTokenRequest):
    REQUEST_NAME = "Usuarios_por_id"
    USER_CLASS_ACCESS:list[str] = ["servicio"]
    previous = idempotency_table.load(request.idempotency_key, REQUEST_NAME)
    if previous is not None:
        return previous

    token_checker_api(request, table, encryption, USER_CLASS_ACCESS)
    ret = table.specific_user_limited_info(id)
    idempotency_table.store(request.idempotency_key, REQUEST_NAME, ret)
    return ret


@router.post("/claves/rotacion")
def rotate_password(request: AccessTokenRequest):
    """ no idea what the logic for this one should even be"""
    REQUEST_NAME = "Rotacion_Claves"
    USER_CLASS_ACCESS:list[str] = ["inspector"]
    previous = idempotency_table.load(request.idempotency_key, REQUEST_NAME)
    if previous is not None:
        return previous
    token = token_checker_api(request, table, encryption, USER_CLASS_ACCESS)
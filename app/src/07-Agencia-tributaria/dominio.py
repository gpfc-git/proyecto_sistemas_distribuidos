# los endpoints de declaraciones y situación son provisionales: los sustituye lucas (ver INTERFAZ.md)
import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.comun import auth, eventos
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente
from . import alerta, analitica, cola, movimientos
from . import esquema

# main.py lo usa como dominio.ESQUEMA: el de la cola y el cobro más las tablas de la analítica (S12)
ESQUEMA = esquema.ESQUEMA + analitica.ESQUEMA

# el lifespan del router es lo que arranca la cola
router = APIRouter(prefix="/v1", lifespan=cola.ciclo_de_vida)
router.include_router(analitica.router)          # GET /v1/analitica/recaudacion (S12)

DEPENDENCIAS = ["identidad", "pagos", "notificaciones"]

log = logging.getLogger("eventos")


class NuevaDeclaracion(BaseModel):
    # el contrato tiene additionalProperties: false
    model_config = ConfigDict(extra="forbid")
    ejercicio: int = Field(ge=0)
    ingresos_cent: int = Field(ge=0, le=100_000_000)
    iban: str = Field(min_length=1, max_length=200)


def vista(fila):
    return {campo: fila[campo] for campo in ("id", "contribuyente", "ejercicio", "ingresos_cent", "iban", "estado",
                                             "resultado", "cuota_cent", "retenciones_cent", "importe_cent",
                                             "cobro_estado")}


@router.post("/declaraciones", status_code=202)
def presentar(nueva: NuevaDeclaracion, idempotency_key: str | None = Header(default=None, max_length=100),
              usuario: dict = Depends(auth.con_rol("ciudadano"))):
    # solo se encola: el cálculo y el cobro los hace la cola para aguantar el pico
    def insertar(c):
        id_declaracion = uuid.uuid4().hex[:16]
        c.execute("INSERT INTO declaraciones (id, contribuyente, ejercicio, ingresos_cent, iban) VALUES (?,?,?,?,?)",
                  (id_declaracion, usuario["sub"], nueva.ejercicio, nueva.ingresos_cent, nueva.iban))
        return {"id": id_declaracion, "estado": "recibida"}
    return ejecutar_idempotente(idempotency_key, usuario["sub"], "/v1/declaraciones", nueva.model_dump(), insertar,
                                codigo_ok=202)


@router.get("/declaraciones/{id_declaracion}")
def consultar(id_declaracion: str, usuario: dict = Depends(auth.usuario_actual)):
    with lectura() as c:
        fila = c.execute("SELECT * FROM declaraciones WHERE id=?", (id_declaracion,)).fetchone()
    if not fila:
        raise HTTPException(404, {"error": "no_existe", "detalle": id_declaracion})
    if fila["contribuyente"] != usuario["sub"] and usuario.get("rol") != "inspector":
        raise HTTPException(403, {"error": "no_es_tuya", "detalle": "solo el contribuyente o un inspector"})
    return vista(fila)


@router.get("/contribuyentes/{contribuyente}/situacion")
def situacion(contribuyente: str, usuario: dict = Depends(auth.con_rol("ciudadano", "inspector"))):
    if usuario.get("rol") != "inspector" and usuario["sub"] != contribuyente:
        raise HTTPException(403, {"error": "no_es_tuya", "detalle": "solo el contribuyente o un inspector"})
    with lectura() as c:
        declaraciones = c.execute("SELECT * FROM declaraciones WHERE contribuyente=? ORDER BY creado",
                                  (contribuyente,)).fetchall()
        movs = movimientos.de_contribuyente(c, contribuyente)
    return {"contribuyente": contribuyente, "movimientos": movs,
            "declaraciones": [vista(fila) for fila in declaraciones]}


# r4: la alerta propia de hacienda, para el panel. como todo /v1, pide token
@router.get("/alertas")
def alertas(usuario: dict = Depends(auth.con_rol("inspector"))):
    return alerta.revisar()


def auditoria(c):
    def contar(sql):
        return c.execute(sql).fetchone()[0]
    return {
        "declaraciones": contar("SELECT COUNT(*) FROM declaraciones"),
        "resueltas": contar("SELECT COUNT(*) FROM declaraciones WHERE estado='resuelta'"),
        "movimientos_recibidos": contar("SELECT COUNT(*) FROM movimientos"),
        "cobros_pendientes": contar("SELECT COUNT(*) FROM declaraciones WHERE cobro_estado='pendiente'"),
        "en_cola": contar("SELECT COUNT(*) FROM declaraciones WHERE estado='recibida'"),
        "cobros_completados": contar("SELECT COUNT(*) FROM declaraciones WHERE cobro_estado='completado'"),
        "cobros_rechazados": contar("SELECT COUNT(*) FROM declaraciones WHERE cobro_estado='rechazado'"),
        "eventos_pendientes": eventos.pendientes(),
    }


# main.py ya descarta los eventos repetidos, así que aquí llega cada id una sola vez
def al_recibir_evento(c, evento):
    if evento["tipo"] != "movimiento.registrado":
        return
    if evento["origen"] != "banco":
        # 403 y no un 200 que lo ignore: la excepción deshace la transacción de main.py, así que el id no queda
        # como recibido. Si el banco real usa otro nombre de origen y lo corrige, su outbox reenvía y entra.
        log.warning("movimiento.registrado rechazado: origen %s", evento["origen"])
        raise HTTPException(403, {"error": "origen_no_permitido", "detalle": "movimiento.registrado solo se acepta del banco"})
    movimientos.registrar(c, evento)

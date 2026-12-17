"""Ingresos, altas y camas. (Andrea)."""
import asyncio
import logging
import json
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Body, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import config
from app.comun import auth, cliente, db, eventos
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente

log = logging.getLogger("hospital")
INTERVALO_REVISION = 30.0
TTL_CAMAS = 2.0
_cache_camas = {"conexion": None, "ruta": None, "hasta": 0.0, "version": None, "datos": {}}
_lock_camas = threading.Lock()


@asynccontextmanager
async def ciclo_de_vida(app):
    detener = threading.Event()
    hilo = None
    if config.SERVICIO == "hospital":
        hilo = threading.Thread(target=revisar_en_bucle, args=(detener,),
                                daemon=True, name="hospital-coberturas")
        hilo.start()
    try:
        yield
    finally:
        detener.set()
        if hilo:
            await asyncio.to_thread(hilo.join)
        cerrar_cache_camas()


router = APIRouter(prefix="/v1", lifespan=ciclo_de_vida)

IMPORTE_INGRESO_CENT = 50000

ESQUEMA = """
CREATE TABLE IF NOT EXISTS camas (
  id_cama TEXT PRIMARY KEY,
  planta INTEGER NOT NULL,
  paciente TEXT UNIQUE
);
INSERT OR IGNORE INTO camas (id_cama, planta)
VALUES ('101', 1), ('102', 1), ('201', 2), ('202', 2);
CREATE TABLE IF NOT EXISTS ingresos (
  id TEXT PRIMARY KEY,
  paciente TEXT NOT NULL,
  poliza TEXT NOT NULL,
  id_cama TEXT NOT NULL,
  motivo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'activo' CHECK (estado IN ('activo', 'alta')),
  cobertura TEXT NOT NULL CHECK (cobertura IN ('cubierto', 'pendiente', 'no_cubierto')),
  importe_cent INTEGER NOT NULL CHECK (importe_cent >= 0),
  creado TEXT NOT NULL,
  alta TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ingreso_activo_por_paciente
ON ingresos (paciente) WHERE estado = 'activo';
CREATE UNIQUE INDEX IF NOT EXISTS ingreso_activo_por_cama
ON ingresos (id_cama) WHERE estado = 'activo';
CREATE TABLE IF NOT EXISTS medicos_ingresos (
  ingreso TEXT PRIMARY KEY,
  medico TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revisiones_cobertura (
  ingreso TEXT PRIMARY KEY,
  proximo REAL NOT NULL
);
"""


def cerrar_cache_camas():
    with _lock_camas:
        if _cache_camas["conexion"] is not None:
            _cache_camas["conexion"].close()
        _cache_camas.update(conexion=None, ruta=None, hasta=0.0, version=None, datos={})


@router.get("/camas")
def camas_libres(u: dict = Depends(auth.con_rol("servicio", "inspector"))):
    # data_version cambia cuando OTRA conexión confirma una escritura.
    # Conservamos esta conexión para poder comparar sus versiones.
    with _lock_camas:
        ahora = time.monotonic()
        if (_cache_camas["conexion"] is None or _cache_camas["ruta"] != config.DB_RUTA
                or ahora >= _cache_camas["hasta"]):
            if _cache_camas["conexion"] is not None:
                _cache_camas["conexion"].close()
            _cache_camas.update(conexion=db.conectar(), ruta=config.DB_RUTA,
                                hasta=ahora + TTL_CAMAS, version=None)
        c = _cache_camas["conexion"]
        version = c.execute("PRAGMA data_version").fetchone()[0]
        if version != _cache_camas["version"]:
            filas = c.execute(
                "SELECT planta, SUM(paciente IS NULL) AS libres FROM camas GROUP BY planta"
            ).fetchall()
            _cache_camas.update(version=version, datos={f["planta"]: f["libres"] for f in filas})
        return {"libres_por_planta": dict(_cache_camas["datos"])}


def de_paciente(c, paciente_id: str) -> list[dict]:
    """Ingresos de un paciente. La usa pacientes.py para la historia."""
    filas = c.execute(
        "SELECT i.id, i.paciente, i.id_cama, i.motivo, i.estado, i.cobertura, "
        "i.importe_cent, i.creado, i.alta, m.medico "
        "FROM ingresos i LEFT JOIN medicos_ingresos m ON m.ingreso=i.id "
        "WHERE i.paciente=? ORDER BY i.creado, i.id", (paciente_id,)
    ).fetchall()
    return [dict(f) for f in filas]


def auditoria(c) -> dict:
    camas = c.execute(
        "SELECT COUNT(*) AS camas_totales, COUNT(paciente) AS camas_ocupadas FROM camas"
    ).fetchone()
    ingresos = c.execute(
        "SELECT COUNT(*) AS ingresos, COUNT(alta) AS altas FROM ingresos"
    ).fetchone()
    return {**dict(camas), **dict(ingresos)}



class NuevoIngreso(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paciente: str = Field(min_length=1, max_length=200)
    motivo: str = Field(min_length=1, max_length=200)


def consultar_cobertura(poliza: str) -> str:
    """La urgencia sigue adelante si no podemos confirmar la cobertura."""
    try:
        respuesta = cliente.llamar(
            "aseguradora", "GET",
            f"/v1/polizas/{quote(poliza, safe='')}/cobertura?acto=ingreso",
            intentos=1,
        )
        if respuesta.status_code == 404:
            return "no_cubierto"
        if respuesta.status_code != 200:
            return "pendiente"
        datos = respuesta.json()
        if not isinstance(datos, dict) or type(datos.get("cubierto")) is not bool:
            return "pendiente"
        return "cubierto" if datos["cubierto"] else "no_cubierto"
    except (httpx.HTTPError, cliente.CircuitoAbierto, RuntimeError, ValueError):
        return "pendiente"


@router.post("/ingresos", status_code=201)
def crear_ingreso(
    p: NuevoIngreso,
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=100),
    u: dict = Depends(auth.con_rol("profesional")),
):
    from . import pacientes

    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(400, {"error": "falta_idempotency_key", "detalle": "cabecera obligatoria"})
    # La llamada de red queda fuera del bloqueo de escritura de SQLite.
    with lectura() as c:
        paciente = pacientes.obtener(c, p.paciente)
    cobertura = consultar_cobertura(paciente["poliza"]) if paciente else "pendiente"

    def hacer(c):
        paciente_actual = pacientes.obtener(c, p.paciente)
        if not paciente_actual:
            raise HTTPException(404, {"error": "no_existe", "detalle": "paciente no registrado"})
        if c.execute("SELECT 1 FROM camas WHERE paciente=?", (p.paciente,)).fetchone():
            raise HTTPException(409, {"error": "ya_ingresado", "detalle": "el paciente ya tiene una cama"})
        if cobertura == "no_cubierto":
            raise HTTPException(403, {"error": "sin_cobertura", "detalle": "la póliza no cubre el ingreso"})
        cama = c.execute(
            "UPDATE camas SET paciente=? WHERE id_cama=("
            "SELECT id_cama FROM camas WHERE paciente IS NULL ORDER BY id_cama LIMIT 1) "
            "RETURNING id_cama, planta", (p.paciente,)
        ).fetchone()
        if cama is None:
            raise HTTPException(409, {"error": "sin_camas", "detalle": "no quedan camas libres"})
        ingreso_id = uuid.uuid4().hex
        creado = datetime.now(timezone.utc).isoformat()
        c.execute(
            "INSERT INTO ingresos "
            "(id, paciente, poliza, id_cama, motivo, estado, cobertura, importe_cent, creado) "
            "VALUES (?, ?, ?, ?, ?, 'activo', ?, ?, ?)",
            (ingreso_id, p.paciente, paciente_actual["poliza"], cama["id_cama"],
             p.motivo, cobertura, IMPORTE_INGRESO_CENT, creado),
        )
        c.execute("INSERT INTO medicos_ingresos (ingreso, medico) VALUES (?, ?)",
                  (ingreso_id, u["sub"]))
        eventos.publicar(c, "aseguradora", "ingreso.creado", {
            "ingreso": ingreso_id, "poliza": paciente_actual["poliza"],
            "paciente": p.paciente,
            "importe_cent": IMPORTE_INGRESO_CENT,
        })
        return {"id": ingreso_id, "paciente": p.paciente, "id_cama": cama["id_cama"],
                "planta": cama["planta"], "estado": "activo", "cobertura": cobertura,
                "creado": creado}

    from . import notificar

    res = ejecutar_idempotente(idempotency_key, u["sub"], "/v1/ingresos", p.model_dump(), hacer)
    if res.status_code == 201:
        try:
            notificar.ingreso_registrado(json.loads(res.body))
        except Exception:
            log.exception("No se pudo iniciar el aviso al paciente")
    return res


@router.post("/ingresos/{id}/alta", status_code=201)
def dar_alta(
    id: str,
    cuerpo: dict = Body(...),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=100),
    u: dict = Depends(auth.con_rol("profesional")),
):
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(400, {"error": "falta_idempotency_key", "detalle": "cabecera obligatoria"})

    def hacer(c):
        ingreso = c.execute("SELECT * FROM ingresos WHERE id=?", (id,)).fetchone()
        if ingreso is None:
            raise HTTPException(404, {"error": "no_existe", "detalle": "ingreso no encontrado"})
        fecha_alta = ingreso["alta"]
        if ingreso["estado"] == "activo":
            iban_hospital = os.environ.get("IBAN_HOSPITAL", "").strip() or None
            if iban_hospital is not None and len(iban_hospital) > 34:
                raise HTTPException(503, {"error": "configuracion_iban", "detalle": "IBAN_HOSPITAL supera 34 caracteres"})
            # Las dos condiciones evitan liberar una cama de otro paciente.
            liberada = c.execute(
                "UPDATE camas SET paciente=NULL WHERE id_cama=? AND paciente=?",
                (ingreso["id_cama"], ingreso["paciente"]),
            )
            if liberada.rowcount != 1:
                # Es un error interno: el helper debe revertir, no guardar un 4xx.
                raise HTTPException(500, {"error": "estado_inconsistente", "detalle": "cama e ingreso no coinciden"})
            fecha_alta = datetime.now(timezone.utc).isoformat()
            c.execute("UPDATE ingresos SET estado='alta', alta=? WHERE id=?", (fecha_alta, id))
            eventos.publicar(c, "aseguradora", "alta.medica", {
                "poliza": ingreso["poliza"], "ingreso": id,
                "importe_cent": ingreso["importe_cent"],
                "iban_hospital": iban_hospital,
            })
        return {"id": id, "paciente": ingreso["paciente"], "id_cama": ingreso["id_cama"],
                "estado": "alta", "alta": fecha_alta}

    from . import notificar

    res = ejecutar_idempotente(idempotency_key, u["sub"], f"/v1/ingresos/{id}/alta", cuerpo, hacer)
    if res.status_code == 201:
        try:
            notificar.alta_lista(json.loads(res.body))
        except Exception:
            log.exception("No se pudo iniciar el aviso al paciente")
    return res


def revisar_coberturas_pendientes(detener=None):
    """Reserva un lote en SQLite y consulta fuera de la transacción."""
    ahora = time.time()
    with db.transaccion() as c:
        filas = c.execute(
            "SELECT i.id, i.poliza FROM ingresos i "
            "LEFT JOIN revisiones_cobertura r ON r.ingreso=i.id "
            "WHERE i.cobertura='pendiente' AND COALESCE(r.proximo, 0)<=? "
            "ORDER BY COALESCE(r.proximo, 0), i.creado, i.id LIMIT 10", (ahora,)
        ).fetchall()
        for fila in filas:
            c.execute(
                "INSERT INTO revisiones_cobertura (ingreso, proximo) VALUES (?, ?) "
                "ON CONFLICT(ingreso) DO UPDATE SET proximo=excluded.proximo",
                (fila["id"], ahora + INTERVALO_REVISION),
            )
    for fila in filas:
        if detener is not None and detener.is_set():
            break
        cobertura = consultar_cobertura(fila["poliza"])
        if cobertura != "pendiente":
            with db.transaccion() as c:
                c.execute("UPDATE ingresos SET cobertura=? WHERE id=? AND cobertura='pendiente'",
                          (cobertura, fila["id"]))
                c.execute("DELETE FROM revisiones_cobertura WHERE ingreso=?", (fila["id"],))


def revisar_en_bucle(detener):
    while not detener.wait(INTERVALO_REVISION):
        try:
            revisar_coberturas_pendientes(detener)
        except Exception:
            log.exception("No se pudieron revisar las coberturas pendientes")

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime, timezone
from app import config
from app.comun import auth, cliente, eventos
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente


router = APIRouter(prefix="/v1")
DEPENDENCIAS = ["identidad", "hacienda", "notificaciones"]

# TODO (sprint 2): Añadir el historial de movimientos por cuenta.
ESQUEMA = """
CREATE TABLE IF NOT EXISTS cuentas (
    iban        TEXT PRIMARY KEY,
    titular     TEXT NOT NULL,
    saldo_cent  INTEGER NOT NULL DEFAULT 0 CHECK (saldo_cent >= 0),
    interna     INTEGER NOT NULL DEFAULT 0 CHECK (interna IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_cuentas_titular ON cuentas (titular);

CREATE TABLE IF NOT EXISTS movimientos (
    id            TEXT PRIMARY KEY,
    tipo          TEXT NOT NULL CHECK (tipo IN ('deposito', 'transferencia', 'cargo', 'abono')),
    iban_origen   TEXT,
    iban_destino  TEXT NOT NULL,
    importe_cent  INTEGER NOT NULL CHECK (importe_cent >= 0),
    pago          TEXT,
    fecha         REAL NOT NULL DEFAULT (unixepoch('subsec')),
    CHECK ((tipo = 'deposito') = (iban_origen IS NULL)),
    CHECK (iban_origen IS NULL OR iban_origen <> iban_destino),
    CHECK ((tipo IN ('cargo', 'abono')) = (pago IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_mov_origen  ON movimientos (iban_origen, fecha);
CREATE INDEX IF NOT EXISTS idx_mov_destino ON movimientos (iban_destino, fecha);
CREATE INDEX IF NOT EXISTS idx_mov_pago    ON movimientos (pago) WHERE pago IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_mov_fecha   ON movimientos (fecha);

INSERT OR IGNORE INTO cuentas (iban, titular, interna)
VALUES ('ES00BANC0000PUENTEPAGOS', 'banco', 1);
"""
    



Texto = Annotated[str, Field(min_length=1, max_length=200)]
Centimos = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Cuerpo(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AltaCuenta(Cuerpo):
    titular: Texto


class Deposito(Cuerpo):
    iban: Texto
    importe_cent: Centimos


class Transferencia(Cuerpo):
    origen: Texto
    destino: Texto
    importe_cent: Centimos


class MovimientoPago(Cuerpo):
    iban: Texto
    importe_cent: Centimos
    pago: Texto


RESPUESTA_PENDIENTE = {501: {"description": "Operación pendiente"}}


def pendiente(sprint: int):
    raise HTTPException(
        501, {"error": "pendiente_fase_1", "detalle": f"Operación pendiente del sprint {sprint}"}
    )


@router.post("/cuentas", status_code=201)
def crear_cuenta(cuerpo: AltaCuenta, idempotency_key: str | None = Header(default=None), 
        u: dict = Depends(auth.con_rol("servicio"))):
    def hacer(c):
        iban = "ES00BANC" + uuid.uuid4().hex[:16].upper()
        c.execute("INSERT INTO cuentas(iban, titular) VALUES (?, ?)",
        (iban, cuerpo.titular))
        return {"iban":iban}    
    
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/cuentas", cuerpo.model_dump(), hacer)

ULTIMOS_MOVIMIENTOS = 10


@router.get("/cuentas/{iban}")
def consultar_cuenta(iban: str, u: dict = Depends(auth.usuario_actual)):
    with lectura() as c:
        f = c.execute("SELECT iban, titular, saldo_cent FROM cuentas WHERE iban=?", (iban,)).fetchone()
        if not f:
            raise HTTPException(404, {"error": "no_existe", "detalle": iban})
        if f["titular"] != u["sub"] and u.get("rol") != "inspector":     # autorización POR OBJETO
            raise HTTPException(403, {"error": "no_es_tuyo", "detalle": "solo el dueño o un inspector"})
        movs = c.execute("""
            SELECT id, tipo, importe_cent, pago, fecha, 'salida' AS sentido, iban_destino AS contraparte
              FROM movimientos WHERE iban_origen = ?
            UNION ALL
            SELECT id, tipo, importe_cent, pago, fecha, 'entrada' AS sentido, iban_origen AS contraparte
              FROM movimientos WHERE iban_destino = ?
            ORDER BY fecha DESC LIMIT ?""", (iban, iban, ULTIMOS_MOVIMIENTOS)).fetchall()
    cuenta = dict(f)
    cuenta["movimientos"] = [
        {**dict(m), "fecha": datetime.fromtimestamp(m["fecha"], timezone.utc).isoformat()} for m in movs]
    return cuenta


# TODO (sprint 2): Guardar cambios y eventos de salida en la misma transacción idempotente.
# TODO (sprint 2): Autorizar a servicio o inspector y registrar el depósito junto con el saldo.
@router.post("/depositos", status_code=201)
def depositar(cuerpo: Deposito,  idempotency_key: str | None = Header(default=None),
            u: dict = Depends(auth.con_rol("servicio", "inspector"))):
    def hacer(c):
        f = c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + ? WHERE iban = ? AND interna = 0", (cuerpo.importe_cent, cuerpo.iban))
        if f.rowcount == 0:
            raise HTTPException(404, {"error": "no_existe", "detalle": cuerpo.model_dump()})
        registrar_movimiento(c, tipo='deposito', iban_origen=None, iban_destino=cuerpo.iban, importe_cent=cuerpo.importe_cent)
        return {"iban":cuerpo.iban,"importe_cent": cuerpo.importe_cent}
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/depositos", cuerpo.model_dump(), hacer)
    
def registrar_movimiento(c, tipo, iban_origen, iban_destino, importe_cent, pago=None):
    id = uuid.uuid4().hex[:16].upper()
    c.execute("INSERT INTO movimientos(id, tipo, iban_origen, iban_destino, importe_cent, pago) VALUES (?, ?, ?, ?, ?, ?)",
        (id, tipo, iban_origen, iban_destino, importe_cent, pago))
    fecha = datetime.now(timezone.utc).isoformat()
    for iban, sentido in ((iban_origen, "salida"), (iban_destino, "entrada")):
        if iban is None or iban == CUENTA_PUENTE:
            continue
        fila = c.execute("SELECT titular FROM cuentas WHERE iban = ?", (iban,)).fetchone()
        eventos.publicar(c, "hacienda", "movimiento.registrado", {
            "movimiento": id, "iban": iban, "titular": fila["titular"] if fila else None,
            "tipo": tipo, "sentido": sentido, "importe_cent": importe_cent, "fecha": fecha})


@router.post("/transferencias", status_code=201)
def transferir(cuerpo: Transferencia, idempotency_key: str | None = Header(default=None), u: dict = Depends(auth.usuario_actual)):
    
    def hacer(c):
        distinto = cuerpo.origen != cuerpo.destino
        D1 = c.execute("SELECT iban FROM cuentas WHERE iban = ? AND interna = 0", (cuerpo.destino,)).fetchone()
        D2 = c.execute("SELECT iban, titular, saldo_cent FROM cuentas WHERE iban = ? AND interna = 0", (cuerpo.origen,)).fetchone()
                                  
 
        if not distinto:
            raise HTTPException(400, {"error": "mismo iban", "detalle": cuerpo.model_dump()})
        if not D1 or not D2:
            raise HTTPException(404, {"error": "iban no existe", "detalle": cuerpo.model_dump()})
        if D2["titular"] != u["sub"]:
            raise HTTPException(403, {"error": "no es tuyo", "detalle": cuerpo.model_dump()})
        
        suficiente = c.execute("UPDATE cuentas SET saldo_cent = saldo_cent - ? WHERE saldo_cent >= ? AND iban = ?", (cuerpo.importe_cent, cuerpo.importe_cent, cuerpo.origen,))

        if suficiente.rowcount == 0:
            raise HTTPException(409, {"error": "no hay saldo suficiente", "detalle": cuerpo.model_dump()})

        f = c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + ? WHERE iban = ?", (cuerpo.importe_cent, cuerpo.destino))
        registrar_movimiento(c, tipo='transferencia', iban_origen=cuerpo.origen, iban_destino=cuerpo.destino, importe_cent=cuerpo.importe_cent)
        return {"origen":cuerpo.origen,"destino":cuerpo.destino,"importe_cent": cuerpo.importe_cent}
        

        
    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/transferencias", cuerpo.model_dump(), hacer)
    # TODO (sprint 2): Comprobar la titularidad del origen y devolver 409 si falta saldo.
    # El cargo en origen y el abono en destino deben quedar en la misma transacción.
    
    
    pendiente(2)


CUENTA_PUENTE = "ES00BANC0000PUENTEPAGOS"   
SUB_PAGOS = "servicio-pagos"              


def solo_pagos(u: dict = Depends(auth.con_rol("servicio"))) -> dict:
    """Rol servicio Y que sea Pagos: otro servicio no puede cargar cuentas."""
    if u["sub"] != SUB_PAGOS:
        raise HTTPException(403, {"error": "solo_pagos", "detalle": "cargos y abonos solo los pide Pagos"})
    return u


@router.post("/cargos", status_code=201)
def cargar(cuerpo: MovimientoPago, idempotency_key: str | None = Header(default=None),
        u: dict = Depends(solo_pagos)):
    def hacer(c):
    
        f = c.execute(
            "UPDATE cuentas SET saldo_cent = saldo_cent - ? WHERE iban = ? AND interna = 0 AND saldo_cent >= ?",
            (cuerpo.importe_cent, cuerpo.iban, cuerpo.importe_cent))
        if f.rowcount == 0:
            if c.execute("SELECT 1 FROM cuentas WHERE iban = ? AND interna = 0", (cuerpo.iban,)).fetchone() is None:
                raise HTTPException(404, {"error": "no_existe", "detalle": cuerpo.iban})
            raise HTTPException(409, {"error": "saldo_insuficiente", "detalle": cuerpo.iban})


        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + ? WHERE iban = ?",
            (cuerpo.importe_cent, CUENTA_PUENTE))


        registrar_movimiento(c, tipo='cargo', iban_origen=cuerpo.iban, iban_destino=CUENTA_PUENTE,
                             importe_cent=cuerpo.importe_cent, pago=cuerpo.pago)
        return {"iban": cuerpo.iban, "importe_cent": cuerpo.importe_cent, "pago": cuerpo.pago}

    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/cargos", cuerpo.model_dump(), hacer)


@router.post("/abonos", status_code=201)
def abonar(cuerpo: MovimientoPago, idempotency_key: str | None = Header(default=None),
        u: dict = Depends(solo_pagos)):
    def hacer(c):
        if c.execute("SELECT 1 FROM cuentas WHERE iban = ? AND interna = 0", (cuerpo.iban,)).fetchone() is None:
            raise HTTPException(404, {"error": "no_existe", "detalle": cuerpo.iban})

        disponible = c.execute(
            "SELECT COALESCE(SUM(CASE tipo WHEN 'cargo' THEN importe_cent ELSE -importe_cent END), 0)"
            " FROM movimientos WHERE pago = ? AND tipo IN ('cargo', 'abono')", (cuerpo.pago,)).fetchone()[0]
        if disponible < cuerpo.importe_cent:
            raise HTTPException(409, {"error": "sin_cargo_previo", "detalle": cuerpo.pago})

        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent - ? WHERE iban = ?",
                (cuerpo.importe_cent, CUENTA_PUENTE))
        c.execute("UPDATE cuentas SET saldo_cent = saldo_cent + ? WHERE iban = ?",
                (cuerpo.importe_cent, cuerpo.iban))
        registrar_movimiento(c, tipo='abono', iban_origen=CUENTA_PUENTE, iban_destino=cuerpo.iban,
                            importe_cent=cuerpo.importe_cent, pago=cuerpo.pago)
        return {"iban": cuerpo.iban, "importe_cent": cuerpo.importe_cent, "pago": cuerpo.pago}

    return ejecutar_idempotente(idempotency_key, u["sub"], "/v1/abonos", cuerpo.model_dump(), hacer)

def auditoria(conexion) -> dict:
    def contar(sql):
        return conexion.execute(sql).fetchone()[0]
    return {
        "cuentas": contar("SELECT COUNT(*) FROM cuentas WHERE interna = 0"),
        "suma_saldos_cent": contar("SELECT COALESCE(SUM(saldo_cent), 0) FROM cuentas"),
        "total_depositado_cent": contar("SELECT COALESCE(SUM(importe_cent), 0) FROM movimientos WHERE tipo = 'deposito'"),
        "transferencias": contar("SELECT COUNT(*) FROM movimientos WHERE tipo = 'transferencia'"),
        "cargos": contar("SELECT COUNT(*) FROM movimientos WHERE tipo = 'cargo'"),
        "abonos": contar("SELECT COUNT(*) FROM movimientos WHERE tipo = 'abono'"),
        "saldos_negativos": contar("SELECT COUNT(*) FROM cuentas WHERE saldo_cent < 0"),
    }

def al_recibir_evento(conexion, evento: dict):
    """La ficha del Banco no declara eventos consumidos."""
    pass

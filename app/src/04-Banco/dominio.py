import json
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Annotated
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime, timezone
from app import config
from app.comun import auth, cliente, eventos
from app.comun import db
from app.comun.db import lectura
from app.comun.idempotencia import ejecutar_idempotente
import os

log = logging.getLogger("avisos")


@asynccontextmanager
async def ciclo_de_vida(app):
    arrancar_avisos()
    arrancar_alertas()
    yield

router = APIRouter(prefix="/v1", lifespan=ciclo_de_vida)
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

CREATE TABLE IF NOT EXISTS avisos (
    clave     TEXT PRIMARY KEY,
    cuerpo    TEXT NOT NULL,
    estado    TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'enviado', 'descartado')),
    intentos  INTEGER NOT NULL DEFAULT 0,
    proximo   REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_avisos_pendientes ON avisos (estado, proximo);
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
def crear_cuenta(cuerpo: AltaCuenta, idempotency_key: str | None = Header(default=None, max_length=100), 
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
def depositar(cuerpo: Deposito,  idempotency_key: str | None = Header(default=None, max_length=100),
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
        if fila:
            guardar_aviso(c, id, sentido, tipo, iban, fila["titular"], importe_cent)


@router.post("/transferencias", status_code=201)
def transferir(cuerpo: Transferencia, idempotency_key: str | None = Header(default=None, max_length=100), u: dict = Depends(auth.usuario_actual)):
    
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
def cargar(cuerpo: MovimientoPago, idempotency_key: str | None = Header(default=None, max_length=100),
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
def abonar(cuerpo: MovimientoPago, idempotency_key: str | None = Header(default=None, max_length=100),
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


# ───────────── Analítica (S12): consultas por lotes sobre el libro de movimientos. Solo lee.

@router.get("/analitica")
def analitica(u: dict = Depends(auth.con_rol("inspector"))):
    with lectura() as c:
        c.execute("BEGIN")          # una sola foto: las cuatro consultas ven los mismos movimientos
        por_tipo = c.execute("""
            SELECT tipo, COUNT(*) AS movimientos, SUM(importe_cent) AS importe_cent,
                   CAST(ROUND(AVG(importe_cent)) AS INTEGER) AS importe_medio_cent
              FROM movimientos GROUP BY tipo ORDER BY tipo""").fetchall()
        por_hora = c.execute("""
            SELECT strftime('%Y-%m-%dT%H:00:00Z', fecha, 'unixepoch') AS hora,
                   COUNT(*) AS movimientos, SUM(importe_cent) AS importe_cent
              FROM movimientos GROUP BY hora ORDER BY hora DESC LIMIT 24""").fetchall()
        # Cada movimiento cuenta en sus dos cuentas: resta en el origen y suma en el destino.
        apuntes = """
            SELECT iban_origen AS iban, -importe_cent AS efecto FROM movimientos WHERE iban_origen IS NOT NULL
            UNION ALL
            SELECT iban_destino, importe_cent FROM movimientos"""
        mas_activas = c.execute(f"""
            SELECT a.iban, COUNT(*) AS movimientos, SUM(ABS(a.efecto)) AS importe_cent
              FROM ({apuntes}) a JOIN cuentas USING (iban) WHERE interna = 0
             GROUP BY a.iban ORDER BY movimientos DESC, importe_cent DESC, a.iban LIMIT 5""").fetchall()
        # Cuadre: el saldo guardado tiene que ser el que sale de sumar todos sus movimientos.
        descuadradas = c.execute(f"""
            SELECT iban, saldo_cent, COALESCE(SUM(efecto), 0) AS segun_movimientos_cent
              FROM cuentas LEFT JOIN ({apuntes}) USING (iban)
             GROUP BY iban HAVING saldo_cent <> segun_movimientos_cent""").fetchall()
    return {"por_tipo": [dict(f) for f in por_tipo], "por_hora": [dict(f) for f in por_hora],
            "cuentas_mas_activas": [dict(f) for f in mas_activas],
            "cuadra": not descuadradas, "cuentas_descuadradas": [dict(f) for f in descuadradas]}


def al_recibir_evento(conexion, evento: dict):
    """La ficha del Banco no declara eventos consumidos."""
    pass


# ───────────── Avisos a Notificaciones (P02)
# El aviso se guarda en la tabla avisos DENTRO de la transacción del dinero, y un hilo lo envía después
# con cliente.llamar (plazo 2 s, cortacircuitos). Si Notificaciones cae, el dinero ya se ha movido y el
# aviso se reintenta con la MISMA clave y el MISMO cuerpo (acordado con P02).

TEXTOS = {
    ("deposito", "entrada"): "Depósito recibido",
    ("transferencia", "salida"): "Transferencia enviada",
    ("transferencia", "entrada"): "Transferencia recibida",
    ("cargo", "salida"): "Cargo de un pago",
    ("abono", "entrada"): "Abono de un pago",
}


def guardar_aviso(c, movimiento, sentido, tipo, iban, titular, importe_cent):
    """Llamar DENTRO de la transacción del movimiento. Cuerpo fijo: sin horas, para que los reintentos sean idénticos."""
    texto = f"{TEXTOS.get((tipo, sentido), tipo.capitalize())}: {importe_cent // 100},{importe_cent % 100:02d} € en {iban}"
    cuerpo = {"destinatario": titular, "canal": "push", "texto": texto[:200], "prioridad": "normal"}
    c.execute("INSERT OR IGNORE INTO avisos (clave, cuerpo) VALUES (?, ?)",
              (f"banco-{movimiento}-{sentido}", json.dumps(cuerpo, ensure_ascii=False)))


def enviar_avisos_pendientes():
    with lectura() as c:
        filas = c.execute("SELECT clave, cuerpo, intentos FROM avisos WHERE estado = 'pendiente' AND proximo <= ?"
                          " ORDER BY rowid LIMIT 20", (time.time(),)).fetchall()
    for f in filas:
        try:
            r = cliente.llamar("notificaciones", "POST", "/v1/notificaciones",
                               json=json.loads(f["cuerpo"]), clave=f["clave"], intentos=1)
            codigo = r.status_code
        except Exception:
            codigo = None                       # caída, plazo o circuito abierto: reintentar
        with db.transaccion() as c:
            if codigo is not None and codigo < 300:
                c.execute("UPDATE avisos SET estado = 'enviado' WHERE clave = ?", (f["clave"],))
            elif codigo is not None and 400 <= codigo < 500 and codigo != 429:
                log.warning("aviso %s descartado: %s", f["clave"], codigo)    # definitivo: no insistir
                c.execute("UPDATE avisos SET estado = 'descartado', intentos = intentos + 1 WHERE clave = ?", (f["clave"],))
            else:
                espera = min(60, 2 ** f["intentos"])
                c.execute("UPDATE avisos SET intentos = intentos + 1, proximo = ? WHERE clave = ?",
                          (time.time() + espera, f["clave"]))


def arrancar_avisos(intervalo: float = 1.0):
    def bucle():
        while True:
            try:
                enviar_avisos_pendientes()
            except Exception as e:              # nunca dejar morir el hilo
                log.warning("avisos: %s", e)
            time.sleep(intervalo)
    threading.Thread(target=bucle, daemon=True, name="avisos").start()
    
# ───────────── Alertas (R4): cada 10 s se revisan unas reglas; si una salta, queda una línea ALERTA
# en el registro JSON (y otra cuando se resuelve). GET /v1/alertas enseña las activas al panel.
# Con 2 réplicas × 2 procesos, la misma alerta puede salir hasta 4 veces: cada proceso vigila por su cuenta.

log_alertas = logging.getLogger("alertas")
OUTBOX_MAX_PENDIENTES = int(os.environ.get("ALERTA_OUTBOX_MAX", "50"))
_alertas_activas: dict[str, dict] = {}


def revisar_alertas(c) -> list[dict]:
    """Reglas de alerta. Devuelve las que están saltando ahora mismo."""
    a = auditoria(c)
    pendientes = c.execute("SELECT COUNT(*) FROM outbox WHERE enviado = 0").fetchone()[0]
    alertas = []
    if a["suma_saldos_cent"] != a["total_depositado_cent"]:
        alertas.append({"regla": "dinero_descuadrado", "gravedad": "critica",
                        "detalle": f"suma de saldos {a['suma_saldos_cent']} != depositado {a['total_depositado_cent']}"})
    if a["saldos_negativos"] > 0:
        alertas.append({"regla": "saldo_negativo", "gravedad": "critica",
                        "detalle": f"{a['saldos_negativos']} cuentas con saldo negativo"})
    if pendientes > OUTBOX_MAX_PENDIENTES:
        alertas.append({"regla": "outbox_atascado", "gravedad": "aviso",
                        "detalle": f"{pendientes} eventos sin entregar a Hacienda (máximo {OUTBOX_MAX_PENDIENTES})"})
    return alertas


def comprobar_alertas() -> list[dict]:
    """Una pasada: avisa en el registro solo cuando una alerta empieza o termina (sin repetir cada minuto)."""
    with lectura() as c:
        c.execute("BEGIN")          # una sola foto: si no, un depósito entre dos consultas parece un descuadre
        ahora = {a["regla"]: a for a in revisar_alertas(c)}
    for regla, alerta in ahora.items():
        if regla not in _alertas_activas:
            log_alertas.error("ALERTA %s: %s", regla, alerta["detalle"], extra={"extra_json": {"alerta": alerta}})
    for regla in set(_alertas_activas) - set(ahora):
        log_alertas.warning("alerta resuelta: %s", regla, extra={"extra_json": {"alerta_resuelta": regla}})
    _alertas_activas.clear()
    _alertas_activas.update(ahora)
    return list(ahora.values())

def arrancar_alertas(intervalo: float = 10.0):
    def bucle():
        while True:
            try:
                comprobar_alertas()
            except Exception as e:              # nunca dejar morir el hilo
                log_alertas.warning("alertas: %s", e)
            time.sleep(intervalo)
    threading.Thread(target=bucle, daemon=True, name="alertas").start()


@router.get("/alertas")
def ver_alertas(u: dict = Depends(auth.con_rol("inspector"))):
    with lectura() as c:
        c.execute("BEGIN")          # una sola foto, como en comprobar_alertas()
        activas = revisar_alertas(c)
    return {"alertas": activas, "comprobado": datetime.now(timezone.utc).isoformat()}
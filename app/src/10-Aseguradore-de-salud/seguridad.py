"""Quién puede qué en la Aseguradora, y qué hacer cuando alguien lo intenta. Dueño: Alejandro.

Partimos de lo peor: las claves de TODOS los servicios de la ciudad están publicadas, así que un atacante
puede sacar un token como el Hospital, como Pagos o como el inspector. Por eso la defensa va en capas:

1. QUIÉN eres, no solo tu rol (movimiento lateral). El token de cualquier servicio lleva rol «servicio»;
   aquí además importa el «sub»:
     · Hospital     = rol servicio y sub en HOSPITAL_SUB (por defecto servicio-hospital). Crea siniestros,
                      lee siniestros y consulta coberturas.
     · Inspector    = rol inspector. Lee siniestros, coberturas, analítica y este registro.
   Las pólizas las crea cualquier rol servicio: lo dice el contrato P07 («Quién llama: rol servicio»).
2. A DÓNDE va el dinero. El pagador solo paga a IBAN autorizados (IBAN_HOSPITAL e IBANS_HOSPITAL).
   Ni con el token del Hospital se puede desviar un euro a otra cuenta.
3. CUÁNTO dinero puede salir (antifraude). Aunque el atacante sea «el Hospital» y el dinero vaya a su IBAN
   de verdad, no puede vaciarnos la cuenta de golpe:
     · IMPORTE_MAX_CENT            máximo por siniestro        (por defecto 100.000.000: el máximo del contrato)
     · LIMITE_DIARIO_CENT          máximo pagado en 24 h       (por defecto 50.000.000 = 500.000 €)
     · MAX_SINIESTROS_POLIZA_DIA   siniestros con importe por póliza en 24 h (por defecto 3)
   Lo que se pasa NO se retiene: se APLAZA (revisión de Iván en la #48). El siniestro sigue pendiente y se paga
   solo cuando se libera la ventana de 24 h o cuando se sube el límite en el .env, sin tocar la base de datos.
   Para que un siniestro legítimo más grande que todo el tope diario no espere para siempre, en cada ventana
   de 24 h siempre pasa al menos un pago. «Retenido» (no se paga solo) queda solo para un IBAN no autorizado.
4. RASTRO. Cada acceso denegado, evento descartado, pago aplazado y retención queda en la tabla seguridad_eventos
   (GET /v1/seguridad/eventos, solo inspector, y «alertas_seguridad_24h» en la auditoría).
   Para que un ataque de carga no se convierta en un ataque a SQLite (que escribe de uno en uno), los
   avisos de un mismo origen se agrupan: como mucho una fila cada VENTANA segundos, con «veces».

Todo se lee del .env en cada llamada: se puede ajustar sin tocar código (y en las pruebas).
"""
import logging
import os
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from . import documentacion as doc

from app.comun import auth, db

log = logging.getLogger("seguridad")

router = APIRouter(prefix="/v1")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS seguridad_eventos (id INTEGER PRIMARY KEY AUTOINCREMENT,
  cuando REAL NOT NULL, tipo TEXT NOT NULL, sub TEXT, detalle TEXT,
  veces INTEGER NOT NULL DEFAULT 1);       -- avisos agrupados en la misma ventana
CREATE INDEX IF NOT EXISTS seguridad_eventos_cuando ON seguridad_eventos(cuando);
"""

DIA = 86_400
VENTANA = 10.0          # segundos: como mucho una fila por (tipo, sub) en este tiempo


# --- Configuración ----------------------------------------------------------------------------------

def _lista(variable: str, defecto: str = "") -> set[str]:
    return {x.strip() for x in os.environ.get(variable, defecto).split(",") if x.strip()}


def _entero(variable: str, defecto: int) -> int:
    try:
        return int(os.environ.get(variable, defecto))
    except ValueError:                      # un valor mal escrito no puede dejar el límite abierto
        log.error("%s no es un número: uso %s", variable, defecto)
        return defecto


def subs_hospital() -> set[str]:
    return _lista("HOSPITAL_SUB", "servicio-hospital")


def normalizar_iban(iban: str | None) -> str:
    """Un IBAN se escribe de muchas formas («ES00 0000…», «es000…»): se compara y se envía sin espacios y en
    mayúsculas, para que el mismo IBAN escrito de otra forma no deje un siniestro retenido."""
    return "".join((iban or "").split()).upper()


def ibans_autorizados() -> set[str]:
    return {normalizar_iban(x) for x in _lista("IBAN_HOSPITAL") | _lista("IBANS_HOSPITAL")}


# --- Quién es quién ---------------------------------------------------------------------------------

def es_hospital(u: dict) -> bool:
    return u.get("rol") == "servicio" and u.get("sub") in subs_hospital()


def es_inspector(u: dict) -> bool:
    return u.get("rol") == "inspector"


def solo(*permitidos):
    """Dependencia de FastAPI: deja pasar si el usuario cumple alguna condición; si no, 403 y aviso."""
    def comprobar(u: dict = Depends(auth.usuario_actual)) -> dict:
        if not any(p(u) for p in permitidos):
            anotar("acceso_denegado", u.get("sub"), f"rol {u.get('rol')}")
            raise HTTPException(403, {"error": "no_autorizado", "detalle": "no tienes permiso para esto"})
        return u
    return comprobar


# --- Rastro ---------------------------------------------------------------------------------------

_visto: dict[tuple[str, str], tuple[float, int]] = {}     # (tipo, sub) → (última fila, avisos callados)
_cerrojo = threading.Lock()


def anotar(tipo: str, sub: str | None, detalle: str, c=None, agrupar: bool = True, clave: str | None = None) -> None:
    """Deja constancia de algo sospechoso. Con agrupar, como mucho una fila por (tipo, clave o sub) cada VENTANA s.
    Nunca lanza: que falle el registro no puede convertir un 403 en un 500."""
    log.warning("%s · %s · %s", tipo, sub, detalle)
    ahora, veces = time.time(), 1
    if agrupar:
        clave = (tipo, clave or sub or "")
        with _cerrojo:
            ultima, callados = _visto.get(clave, (0.0, 0))
            if ahora - ultima < VENTANA:
                _visto[clave] = (ultima, callados + 1)
                return
            _visto[clave] = (ahora, 0)
            veces += callados
    fila = (ahora, tipo, sub, (detalle or "")[:300], veces)
    sql = "INSERT INTO seguridad_eventos (cuando, tipo, sub, detalle, veces) VALUES (?,?,?,?,?)"
    try:
        if c is not None:
            c.execute(sql, fila)
        else:
            with db.transaccion() as c2:
                c2.execute(sql, fila)
    except Exception as e:                  # noqa: BLE001
        log.error("no se pudo guardar el aviso de seguridad: %s", e)


# --- Antifraude (lo usa el pagador antes de pedir un pago) ------------------------------------------

def revisar_pago(c, s: dict, iban: str) -> tuple[str, str] | None:
    """None si el siniestro se puede pagar ya; si no, (acción, motivo) con acción «retener» (IBAN no autorizado:
    no se paga nunca solo) o «aplazar» (un límite: se vuelve a mirar más tarde). Dentro de una transacción."""
    if normalizar_iban(iban) not in ibans_autorizados():
        return "retener", f"IBAN {iban!r} no autorizado"
    maximo = _entero("IMPORTE_MAX_CENT", 100_000_000)
    if s["importe_cent"] > maximo:
        return "aplazar", f"importe {s['importe_cent']} por encima del máximo por siniestro ({maximo})"
    desde = time.time() - DIA
    # Los creados en el mismo milisegundo se desempatan por rowid (orden de llegada), no por id (aleatorio):
    # con id, a veces se pagaba el tercero y se aplazaba uno de los dos primeros.
    fila = s.get("fila")
    if fila is None:
        f = c.execute("SELECT rowid FROM siniestros WHERE id=?", (s["id"],)).fetchone()
        fila = f[0] if f else -1
    previos = c.execute(
        "SELECT COUNT(*) FROM siniestros WHERE poliza=? AND creado>=? AND id!=? "
        "AND estado NOT IN ('no_cubierto','sin_importe') AND (creado<? OR (creado=? AND rowid<?))",
        (s["poliza"], desde, s["id"], s["creado"], s["creado"], fila)).fetchone()[0]
    tope = _entero("MAX_SINIESTROS_POLIZA_DIA", 3)
    if previos >= tope:
        return "aplazar", f"póliza {s['poliza']} con {previos + 1} siniestros en 24 h (máximo {tope})"
    pagado = c.execute("SELECT COALESCE(SUM(importe_cent),0) FROM siniestros "
                       "WHERE estado IN ('en_pago','pagado') AND creado>=?", (desde,)).fetchone()[0]
    limite = _entero("LIMITE_DIARIO_CENT", 50_000_000)
    if pagado > 0 and pagado + s["importe_cent"] > limite:      # pagado > 0: siempre pasa al menos uno
        return "aplazar", f"se pasaría del tope de 24 h ({pagado} + {s['importe_cent']} > {limite})"
    return None


# --- Lo que ve el inspector ---------------------------------------------------------------------------

def auditoria(c) -> dict:
    n = c.execute("SELECT COALESCE(SUM(veces),0) FROM seguridad_eventos WHERE cuando>=?",
                  (time.time() - DIA,)).fetchone()[0]
    return {"alertas_seguridad_24h": n}


@router.get("/seguridad/eventos", tags=[doc.INSPECTOR], summary="Registro de seguridad",
            description="Accesos denegados, eventos descartados y pagos retenidos, del más nuevo al más viejo.",
            responses=doc.respuestas(400, 401, 403, 429))
def eventos(limite: int = Query(100, ge=1, le=500), u: dict = Depends(solo(es_inspector))):
    """Últimos avisos de seguridad, del más nuevo al más viejo. Solo el inspector."""
    with db.lectura() as c:
        filas = [dict(f) for f in c.execute(
            "SELECT cuando, tipo, sub, detalle, veces FROM seguridad_eventos ORDER BY id DESC LIMIT ?", (limite,))]
    return {"eventos": filas}

import logging
import os

from app.comun import db

log = logging.getLogger("alerta")

# un cobro que ha fallado tantas veces es que pagos lleva un rato sin cobrarlo
INTENTOS = int(os.environ.get("ALERTA_INTENTOS", "3"))
UMBRAL = int(os.environ.get("ALERTA_COBROS", "10"))
activa = False


def cobros_atascados():
    with db.lectura() as c:
        return c.execute("SELECT COUNT(*) FROM declaraciones WHERE cobro_estado='pendiente' AND cobro_intentos>=?",
                         (INTENTOS,)).fetchone()[0]


def revisar():
    global activa
    atascados = cobros_atascados()
    datos = {"alerta": "cobros_atascados", "cobros_atascados": atascados, "umbral": UMBRAL}
    # solo se escribe cuando cambia, si no saldría un aviso cada medio segundo
    if atascados >= UMBRAL and not activa:
        log.warning("alerta: cobros atascados, pagos no responde", extra={"extra_json": datos})
    elif atascados < UMBRAL and activa:
        log.info("alerta resuelta: los cobros vuelven a salir", extra={"extra_json": datos})
    activa = atascados >= UMBRAL
    return datos | {"activa": activa}

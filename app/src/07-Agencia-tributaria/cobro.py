import os
import time

from app.comun import cliente, db

HACIENDA_IBAN = os.environ.get("HACIENDA_IBAN", "")
LOTE = 20
ESPERA_MAXIMA = 300


# siempre la misma clave para la misma declaración: si repetimos la llamada,
# pagos la reconoce y no cobra dos veces
def clave_pago(id_declaracion):
    return f"hacienda-{id_declaracion}"


def cobrar_pendientes():
    with db.lectura() as c:
        pendientes = c.execute("SELECT * FROM declaraciones WHERE cobro_estado='pendiente' AND cobro_proximo<=?"
                               " LIMIT ?", (time.time(), LOTE)).fetchall()
    for declaracion in pendientes:
        cobrar(declaracion)
    return len(pendientes)


def cobrar(declaracion):
    if not HACIENDA_IBAN:
        aplazar(declaracion, "falta HACIENDA_IBAN")
        return
    pago = {"pagador_iban": declaracion["iban"], "cobrador_iban": HACIENDA_IBAN,
            "importe_cent": declaracion["importe_cent"],
            "concepto": f"Cuota {declaracion['ejercicio']} declaracion {declaracion['id']}"}
    try:
        respuesta = cliente.llamar("pagos", "POST", "/v1/pagos", json=pago, clave=clave_pago(declaracion["id"]))
    except Exception as e:
        # pagos caído, 5xx o cortacircuitos abierto: el cobro espera y la declaración ya está resuelta
        aplazar(declaracion, str(e))
        return

    if respuesta.status_code in (200, 201):
        estado_pago = respuesta.json().get("estado")
        pago_id = respuesta.json().get("id")
        if estado_pago == "rechazado":
            guardar(declaracion["id"], "rechazado", pago_id, "pago rechazado")
        else:
            guardar(declaracion["id"], "completado", pago_id, None)
    elif respuesta.status_code == 401:
        aplazar(declaracion, "token caducado")
    else:
        # 4xx como el 409 sin saldo: reintentar no lo arregla
        guardar(declaracion["id"], "rechazado", None, f"pagos respondió {respuesta.status_code}")


def aplazar(declaracion, error):
    intentos = declaracion["cobro_intentos"] + 1
    # espera exponencial para no tumbar a pagos justo cuando se recupera
    espera = min(ESPERA_MAXIMA, 2 ** intentos)
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_intentos=?, cobro_proximo=?, cobro_error=? WHERE id=?",
                  (intentos, time.time() + espera, error[:200], declaracion["id"]))


def guardar(id_declaracion, estado, pago_id, error):
    cobrado = time.time() if estado == "completado" else None
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_estado=?, pago_id=?, cobro_error=?, cobrado=? WHERE id=?",
                  (estado, pago_id, error, cobrado, id_declaracion))

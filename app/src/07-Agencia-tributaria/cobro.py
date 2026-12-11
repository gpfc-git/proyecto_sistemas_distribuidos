import os
import time

from app.comun import cliente, db, eventos
from . import movimientos

HACIENDA_IBAN = os.environ.get("HACIENDA_IBAN", "")
LOTE = 20 #limtie de cobros por pasada (evitar bloquear la cola)
ESPERA_MAXIMA = 300 #espera entre reintentos
# lo que tiene una réplica para cobrar las que ha cogido antes de que otra pueda volver a cogerlas.
# con pagos lento cada cobro puede tardar unos 7 s (3 intentos de 2 s y las esperas), 20 seguidos son 140 s
RESERVA = 180
# si el banco nunca nos manda el iban, el cobro no puede quedarse pendiente para siempre
LIMITE_IBAN = float(os.environ.get("LIMITE_IBAN_HORAS", "24")) * 3600


# siempre la misma clave para la misma declaración: si repetimos la llamada,
# pagos la reconoce y no cobra dos veces
def clave_pago(id_declaracion):
    return f"hacienda-{id_declaracion}"


def cobrar_pendientes():
    # se cogen dentro de BEGIN IMMEDIATE y se les pasa cobro_proximo hacia delante,
    # así otra réplica no las ve como pendientes mientras esta llama a pagos
    with db.transaccion() as c:
        pendientes = c.execute("SELECT * FROM declaraciones WHERE cobro_estado='pendiente' AND cobro_proximo<=?"
                               " LIMIT ?", (time.time(), LOTE)).fetchall()
        for declaracion in pendientes:
            c.execute("UPDATE declaraciones SET cobro_proximo=? WHERE id=?",
                      (time.time() + RESERVA, declaracion["id"]))
    for declaracion in pendientes:
        cobrar(declaracion)
    return len(pendientes)


def cobrar(declaracion):
    if not HACIENDA_IBAN:
        aplazar(declaracion, "falta HACIENDA_IBAN")
        return
    with db.lectura() as c:
        verificado = movimientos.es_suyo(c, declaracion["iban"], declaracion["contribuyente"])
    if not verificado and time.time() - declaracion["creado"] > LIMITE_IBAN:
        rechazar_iban(declaracion)
        return
    if not verificado:
        # se cobra con nuestro token de servicio: con el iban de otro le cobraríamos a él.
        # no suma intentos porque pagos no tiene la culpa y la alerta no debe saltar por esto
        with db.transaccion() as c:
            c.execute("UPDATE declaraciones SET cobro_proximo=?, cobro_error=? WHERE id=?",
                      (time.time() + RESERVA, "iban sin verificar", declaracion["id"]))
        return
    try:
        if declaracion["pago_id"]:
            # el pago ya existe pero la saga de pagos no había terminado: solo preguntamos cómo va
            respuesta = cliente.llamar("pagos", "GET", f"/v1/pagos/{declaracion['pago_id']}")
        else:
            pago = {"pagador_iban": declaracion["iban"], "cobrador_iban": HACIENDA_IBAN,
                    "importe_cent": declaracion["importe_cent"],
                    "concepto": f"Cuota {declaracion['ejercicio']} declaracion {declaracion['id']}"}
            respuesta = cliente.llamar("pagos", "POST", "/v1/pagos", json=pago, clave=clave_pago(declaracion["id"]))
    except Exception as e:
        # pagos caído, 5xx o cortacircuitos abierto: el cobro espera y la declaración ya está resuelta
        aplazar(declaracion, str(e))
        return

    if respuesta.status_code in (200, 201):
        segun_estado(declaracion, respuesta.json())
    elif respuesta.status_code == 409:
        # sin saldo: reintentar no lo arregla
        guardar(declaracion["id"], "rechazado", None, "sin saldo")
    else:
        # el resto de 4xx (token caducado, permisos...) se puede arreglar, así que se reintenta
        aplazar(declaracion, f"pagos respondió {respuesta.status_code}")


def segun_estado(declaracion, pago):
    estado_pago = pago.get("estado")
    pago_id = pago.get("id") or declaracion["pago_id"]
    if estado_pago == "completado":
        guardar(declaracion["id"], "completado", pago_id, None)
    elif estado_pago in ("rechazado", "reembolsado"):
        guardar(declaracion["id"], "rechazado", pago_id, f"pago {estado_pago}")
    else:
        # pendiente o cargado: el dinero aún no ha llegado, se vuelve a mirar más tarde
        aplazar(declaracion, f"pago {estado_pago}", pago_id)


def aplazar(declaracion, error, pago_id=None):
    intentos = declaracion["cobro_intentos"] + 1
    # espera exponencial para no tumbar a pagos justo cuando se recupera
    espera = min(ESPERA_MAXIMA, 2 ** intentos)
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_intentos=?, cobro_proximo=?, cobro_error=?, pago_id=? WHERE id=?",
                  (intentos, time.time() + espera, error[:200], pago_id or declaracion["pago_id"], declaracion["id"]))


def rechazar_iban(declaracion):
    with db.transaccion() as c:
        # el WHERE con 'pendiente' es para que, si dos réplicas llegan a la vez, solo una avise
        cambiada = c.execute("UPDATE declaraciones SET cobro_estado='rechazado', cobro_error='iban_no_verificado'"
                             " WHERE id=? AND cobro_estado='pendiente'", (declaracion["id"],)).rowcount
        if cambiada:
            eventos.publicar(c, "notificaciones", "declaracion.resuelta", {
                "declaracion": declaracion["id"], "destinatario": declaracion["contribuyente"],
                "contribuyente": declaracion["contribuyente"], "ejercicio": declaracion["ejercicio"],
                "resultado": declaracion["resultado"], "importe_cent": declaracion["importe_cent"],
                "cobro_estado": "rechazado", "motivo": "iban_no_verificado"})


def guardar(id_declaracion, estado, pago_id, error):
    cobrado = time.time() if estado == "completado" else None
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_estado=?, pago_id=?, cobro_error=?, cobrado=? WHERE id=?",
                  (estado, pago_id, error, cobrado, id_declaracion))

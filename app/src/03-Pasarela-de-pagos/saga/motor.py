"""La saga del pago: cargo -> abono, con compensación.

Corre en un hilo de fondo en CADA proceso (2 réplicas x 2 workers de uvicorn = 4). Todos
comparten un único fichero SQLite, así que un pago solo se trabaja tras reclamarlo (lease). DESIGN.md, D2.

Máquina de estados (DESIGN.md, D3):

  paso=cargo            Banco 201 -> estado=cargado,   paso=abono
                        Banco 409/404/400 -> estado=rechazado, paso=fin   (no se cobró nada)
                        desconocido -> reintentar luego con la misma clave, nunca adivinar
  paso=abono            Banco 201 -> estado=completado, paso=fin
                        Banco 404/400 (definitivo) -> paso=compensa
                        desconocido -> reintentar luego con la misma clave
  paso=compensa         Banco 201 -> estado=rechazado, paso=fin
                        (en un reembolso: devuelve al cobrador -> vuelve a completado, paso=fin)
                        desconocido -> reintentar luego con la misma clave, siempre (hay dinero en juego)
  paso=reembolso_cargo  Banco 201 -> paso=reembolso_abono
                        Banco 409/404/400 -> vuelve a completado, paso=fin (el reembolso falló; explicarlo en motivo)
  paso=reembolso_abono  Banco 201 -> estado=reembolsado, paso=fin
                        Banco 404/400 (definitivo) -> paso=compensa (devolver el cargo al cobrador)
                        desconocido -> reintentar luego con la misma clave, siempre

Cada paso del Banco confirmado se escribe también en pagos_movimientos. Cada estado final publica
su evento a través de saga/avisos.py, EN LA MISMA TRANSACCIÓN que el cambio de estado (outbox).
"""
import logging
import os
import random
import socket
import threading
import time

from app.comun import db

from ..core import modelo
from . import avisos, banco
from .banco import Resultado

log = logging.getLogger("saga")

INTERVALO = 0.5          # segundos entre vueltas del worker
LEASE_SEGUNDOS = 10      # un pago reclamado es nuestro durante este tiempo; más que una llamada al Banco (2 s x 3)
LOTE = 1                 # un pago cada vez: así el lease cubre una sola llamada al Banco


def reclamar_lote(dueno: str) -> list[str]:
    """Reclamar hasta LOTE pagos con paso != 'fin', proximo <= ahora y lease caducado.
    Un solo db.transaccion() (BEGIN IMMEDIATE), para que dos workers nunca cojan el mismo pago."""

    with db.transaccion() as conexion:
        ahora = time.time()   # después de coger el bloqueo: la espera no se come el lease
        filas = conexion.execute(
            "SELECT id FROM pagos WHERE paso != 'fin' AND proximo <= ? AND lease_hasta < ? LIMIT ?",
            (ahora, ahora, LOTE),
        ).fetchall()
        ids = [fila["id"] for fila in filas]
        for pago_id in ids:
            conexion.execute("UPDATE pagos SET lease_dueno = ?, lease_hasta = ? WHERE id = ?",
                             (dueno, ahora + LEASE_SEGUNDOS, pago_id))
    return ids


def avanzar(pago_id: str, dueno: str) -> None:
    """Ejecutar UN paso de UN pago: llamar al Banco FUERA de cualquier transacción y luego guardar
    el resultado en una transacción que además compruebe que seguimos teniendo el lease."""

    with db.lectura() as conexion:
        pago = conexion.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone()
    if pago is None or pago["lease_dueno"] != dueno:
        return

    paso, importe = pago["paso"], pago["importe_cent"]

    match paso:
        case modelo.PASO_CARGO:
            resultado = banco.cargar(pago_id, paso, pago["pagador_iban"], importe)
        case modelo.PASO_ABONO:
            resultado = banco.abonar(pago_id, paso, pago["cobrador_iban"], importe)
        case modelo.PASO_COMPENSA:   # devolver el último cargo: al pagador, o al cobrador si es un reembolso
            cuenta = pago["pagador_iban"] if pago["estado"] == modelo.CARGADO else pago["cobrador_iban"]
            resultado = banco.abonar(pago_id, paso, cuenta, importe)
        case modelo.PASO_REEMBOLSO_CARGO:
            resultado = banco.cargar(pago_id, paso, pago["cobrador_iban"], importe)
        case modelo.PASO_REEMBOLSO_ABONO:
            resultado = banco.abonar(pago_id, paso, pago["pagador_iban"], importe)
        case _:
            return

    match (paso, resultado):
        case (modelo.PASO_CARGO, Resultado.HECHO):
            estado, siguiente, motivo = modelo.CARGADO, modelo.PASO_ABONO, None
        case (modelo.PASO_CARGO, Resultado.SIN_SALDO):
            estado, siguiente, motivo = modelo.RECHAZADO, modelo.PASO_FIN, "Saldo insuficiente"
        case (modelo.PASO_CARGO, Resultado.NO_EXISTE):
            estado, siguiente, motivo = modelo.RECHAZADO, modelo.PASO_FIN, "El Banco rechaza el cargo: la cuenta del pagador no existe o los datos no son válidos"
        case (modelo.PASO_ABONO, Resultado.HECHO):
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_FIN, None
        case (modelo.PASO_ABONO, Resultado.NO_EXISTE):
            estado, siguiente, motivo = modelo.CARGADO, modelo.PASO_COMPENSA, "El Banco rechaza el abono: la cuenta del cobrador no existe o los datos no son válidos"
        case (modelo.PASO_COMPENSA, Resultado.HECHO) if pago["estado"] == modelo.COMPLETADO:   # reembolso deshecho
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_FIN, "Reembolso fallido: el Banco rechaza el abono al pagador; importe devuelto al cobrador"
        case (modelo.PASO_COMPENSA, Resultado.HECHO):
            estado, siguiente, motivo = modelo.RECHAZADO, modelo.PASO_FIN, "El Banco rechaza el abono al cobrador; cargo devuelto"
        case (modelo.PASO_REEMBOLSO_CARGO, Resultado.HECHO):
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_REEMBOLSO_ABONO, None
        case (modelo.PASO_REEMBOLSO_CARGO, Resultado.SIN_SALDO):
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_FIN, "Reembolso fallido: el cobrador no tiene saldo"
        case (modelo.PASO_REEMBOLSO_CARGO, Resultado.NO_EXISTE):   # aún no se ha movido nada: parar es seguro
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_FIN, "Reembolso fallido: el Banco rechaza el cargo al cobrador (la cuenta no existe o los datos no son válidos)"
        case (modelo.PASO_REEMBOLSO_ABONO, Resultado.HECHO):
            estado, siguiente, motivo = modelo.REEMBOLSADO, modelo.PASO_FIN, None
        case (modelo.PASO_REEMBOLSO_ABONO, Resultado.NO_EXISTE):   # el cobrador ya pagó: devolvérselo
            estado, siguiente, motivo = modelo.COMPLETADO, modelo.PASO_COMPENSA, "Reembolso fallido: el Banco rechaza el abono al pagador (la cuenta no existe o los datos no son válidos)"
        case _:
            return aplazar(pago_id, dueno, f"Resultado {resultado.value} en el paso {paso}")

    with db.transaccion() as conexion:
        guardado = conexion.execute(
            """UPDATE pagos SET estado = ?, paso = ?, motivo = ?, intentos = 0,
                   lease_dueno = NULL, lease_hasta = 0, actualizado = unixepoch('subsec')
               WHERE id = ? AND paso = ? AND lease_dueno = ?""",
            (estado, siguiente, motivo, pago_id, paso, dueno),
        ).rowcount
        if guardado and resultado is Resultado.HECHO:
            conexion.execute("INSERT INTO pagos_movimientos (pago_id, paso, importe_cent) VALUES (?, ?, ?)",
                      (pago_id, paso, importe))
        if guardado and siguiente == modelo.PASO_FIN and estado != pago["estado"]:   # llega a un estado final nuevo
            avisos.publicar_resultado(conexion, pago, estado, motivo)


def aplazar(pago_id: str, dueno: str, motivo: str) -> None:
    """Resultado desconocido: intentos += 1, proximo = ahora + backoff exponencial con jitter, liberar el lease."""

    with db.transaccion() as conexion:
        fila = conexion.execute("SELECT intentos FROM pagos WHERE id = ? AND lease_dueno = ?", (pago_id, dueno)).fetchone()
        if fila is None:
            return 
        intentos = fila["intentos"] + 1
        # tope en el exponente: 0.1 * 2 ** 1024 no cabe en un float (OverflowError) y el pago quedaría sin aplazar
        espera = min(60, 0.1 * 2 ** min(intentos, 10)) * random.uniform(0.5, 1.5)
        conexion.execute(
            """UPDATE pagos SET intentos = ?, proximo = ?, motivo = ?,
                   lease_dueno = NULL, lease_hasta = 0, actualizado = unixepoch('subsec')
               WHERE id = ? AND lease_dueno = ?""",
            (intentos, time.time() + espera, motivo, pago_id, dueno),
        )


def arrancar_worker() -> None:
    """Arrancar el hilo daemon: bucle reclamar_lote() + avanzar(), sin dejarlo morir nunca
    (capturar y registrar, como hace app/comun/eventos.py). El hilo puede arrancar antes de que
    exista el esquema: las primeras vueltas fallarán y no pasa nada."""

    dueno = f"{socket.gethostname()}-{os.getpid()}"   # único por proceso, en todas las réplicas

    def bucle():
        while True:
            try:
                reclamados = reclamar_lote(dueno)
                for pago_id in reclamados:
                    avanzar(pago_id, dueno)
            except Exception as error:   # nunca dejar morir el hilo; lo que quede reclamado caduca solo
                log.warning("saga: %s", error)
                reclamados = []
            if not reclamados:           # sin trabajo (o tras un error) esperar; con trabajo, seguir enseguida
                time.sleep(INTERVALO)

    threading.Thread(target=bucle, daemon=True, name="saga").start()

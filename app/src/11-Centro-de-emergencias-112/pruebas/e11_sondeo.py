"""Mantiene al emisor común fuera del ámbito de los mocks E11."""
from contextlib import contextmanager
from threading import Condition, Event, current_thread, enumerate as hilos_activos

from app.comun import eventos


@contextmanager
def aislar_sondeo():
    original = eventos._enviar_pendientes
    liberado = Event()
    barrera = Condition()
    detenidos = set()

    def esperar_si_emisor():
        hilo = current_thread()
        if hilo.name == "outbox":
            with barrera:
                detenidos.add(hilo)
                barrera.notify_all()
            liberado.wait()
        return original()

    eventos._enviar_pendientes = esperar_si_emisor
    try:
        # Cada emisor vivo llega a la barrera en su siguiente sondeo, después
        # de terminar cualquier llamada anterior con sus dependencias intactas.
        emisores = {hilo for hilo in hilos_activos() if hilo.name == "outbox"}
        with barrera:
            if not barrera.wait_for(lambda: emisores <= detenidos, timeout=15):
                raise TimeoutError("El outbox común no llegó a la barrera de las pruebas E11")
        yield
    finally:
        eventos._enviar_pendientes = original
        liberado.set()

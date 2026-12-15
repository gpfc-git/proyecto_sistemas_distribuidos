"""Punto de entrada supervisable para el worker o el vigilante."""

import argparse
import signal
from threading import Event

from app.comun import registro

from . import dominio, vigilante, worker
from .inicializacion import inicializar_sqlite


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("proceso", choices=("worker", "vigilante"))
    proceso = parser.parse_args().proceso
    parar = Event()

    def detener(_senal, _marco):
        parar.set()

    signal.signal(signal.SIGTERM, detener)
    signal.signal(signal.SIGINT, detener)
    registro.configurar()
    inicializar_sqlite(dominio.ESQUEMA)
    entrada = worker.ejecutar if proceso == "worker" else vigilante.ejecutar
    entrada(parar)


if __name__ == "__main__":
    main()

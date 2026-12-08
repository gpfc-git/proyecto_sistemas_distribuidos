"""Arranca el Banco localmente con el servidor común."""

import os
from importlib import import_module

import uvicorn


def main():
    os.environ.setdefault("SERVICIO", "banco")
    os.environ.setdefault("PAREJA", "P04")
    os.environ.setdefault("DB_RUTA", "banco-local.db")
    os.environ.setdefault("IDENTIDAD_URL", "http://127.0.0.1:9000")

    package = import_module("app")
    package.dominio = import_module(f"{__package__}.dominio")
    servidor = import_module("app.main")
    uvicorn.run(servidor.app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()

"""Apoyo para tests: una app FastAPI con NUESTRO dominio, montada como app/main.py.

tests/conftest.py (compartido) ya importó app.main con el dominio de ejemplo, así que nuestros
tests no pueden reutilizar su `cli`. Esto monta una segunda app con el mismo middleware y
manejadores de errores, más nuestro router y esquema, sobre la misma base de datos temporal.
"""
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app import main
from app.comun import cliente, db
from app.comun.proteccion import Proteccion

from ..core import dominio


def crear_cliente() -> TestClient:
    app = FastAPI()
    app.add_middleware(Proteccion)
    app.add_exception_handler(HTTPException, main._http)
    app.add_exception_handler(RequestValidationError, main._validacion)
    app.add_exception_handler(cliente.CircuitoAbierto, main._circuito)
    app.add_exception_handler(Exception, main._otro)
    app.include_router(dominio.router)
    db.crear_esquema(dominio.ESQUEMA)
    return TestClient(app)

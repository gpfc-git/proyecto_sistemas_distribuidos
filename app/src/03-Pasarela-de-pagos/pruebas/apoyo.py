"""Test support: a FastAPI app with OUR domain, built like app/main.py.

tests/conftest.py (shared) already imported app.main with the example domain, so our tests
cannot reuse its `cli`. This builds a second app with the same middleware and error handlers,
plus our router and schema, on the same temporary database.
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

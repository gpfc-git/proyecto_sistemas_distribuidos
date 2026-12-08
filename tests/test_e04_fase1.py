from importlib import import_module

from fastapi import FastAPI


def test_rutas_del_banco_declaradas():
    dominio = import_module("app.src.04-Banco.dominio")
    app = FastAPI()
    app.include_router(dominio.router)
    rutas = app.openapi()["paths"]
    assert "get" in rutas["/v1/cuentas/{iban}"]
    for ruta in ("cuentas", "depositos", "transferencias", "cargos", "abonos"):
        assert "post" in rutas[f"/v1/{ruta}"]


# TODO (sprint 1): Añadir pruebas de alta, consulta, persistencia, permisos y claves repetidas.

"""E03 · G9: la prueba de carga (S10). RESPONSABLE: Gonzalo.

Sin Docker ni red: el resumen de cada escalón y el Banco falso por HTTP.
"""
import importlib

from fastapi.testclient import TestClient

carga = importlib.import_module("app.src.03-Pasarela-de-pagos.ops.carga")
banco_falso = importlib.import_module("app.src.03-Pasarela-de-pagos.ops.banco_falso")


def test_resumen_de_un_escalon():
    respuestas = [(201, 10.0, False), (200, 20.0, False), (404, 30.0, False),     # una inesperada no se esconde
                  (503, 40.0, True), (0, 10_000.0, False),                        # sin respuesta = fallo
                  (429, 1.0, True), (429, 1.0, False)]
    assert carga.resumen(respuestas) == {
        "enviadas": 7, "201": 1, "200": 1, "429": 2, "429_sin_RA": 1, "fallos": 2, "otras": 1,
        "p50_ms": 30, "p99_ms": 10_000}                                           # sin los 429


def test_resumen_solo_con_429():
    assert carga.resumen([(429, 1.0, True)])["p99_ms"] == 0


def test_banco_falso_mueve_una_vez_por_clave():
    cli = TestClient(banco_falso.app)
    antes = cli.get("/saldos").json()
    cuerpo = {"iban": banco_falso.PAGADOR, "importe_cent": 100, "pago": "p1"}
    for _ in range(2):
        assert cli.post("/v1/cargos", json=cuerpo, headers={"Idempotency-Key": "p1:cargo"}).status_code == 201
    assert cli.post("/v1/abonos", json=cuerpo | {"iban": "ES-NADIE"}, headers={"Idempotency-Key": "p1:abono"}).status_code == 404
    assert cli.get("/saldos").json() == antes | {banco_falso.PAGADOR: antes[banco_falso.PAGADOR] - 100}

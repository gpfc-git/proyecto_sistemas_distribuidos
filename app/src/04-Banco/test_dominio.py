import uuid
from importlib import import_module

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.comun import db
from tests.conftest import cab

dominio = import_module("app.src.04-Banco.dominio")


def alta(cliente, titular="carlos"):
    """Abre una cuenta con un servicio y devuelve su IBAN (para preparar los tests)."""
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": titular},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 201
    return r.json()["iban"]


@pytest.fixture(scope="module")
def cliente():
    db.crear_esquema(dominio.ESQUEMA)
    app = FastAPI()
    app.include_router(dominio.router)
    return TestClient(app)


# ───────────── Rutas

def test_rutas_del_banco_declaradas():
    app = FastAPI()
    app.include_router(dominio.router)
    rutas = app.openapi()["paths"]
    assert "get" in rutas["/v1/cuentas/{iban}"]
    for ruta in ("cuentas", "depositos", "transferencias", "cargos", "abonos"):
        assert "post" in rutas[f"/v1/{ruta}"]


# ───────────── Cuentas: alta y consulta

def test_prueba_alta(cliente):
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "carlos"},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 201
    assert r.json()["iban"].startswith("ES00BANC")


def test_persistencia_saldo_cero(cliente):
    iban = alta(cliente)
    g = cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano"))
    assert g.status_code == 200
    assert g.json()["iban"] == iban
    assert g.json()["saldo_cent"] == 0


def test_alta_ciudadano_prohibido(cliente):
    r = cliente.post(
        "/v1/cuentas",
        json={"titular": "ana"},
        headers=cab("ana", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex}),
    )
    assert r.status_code == 403


def test_consulta_permisos(cliente):
    iban = alta(cliente)
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano")).status_code == 200
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("prof", "inspector")).status_code == 200
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("luis", "ciudadano")).status_code == 403
    assert cliente.get("/v1/cuentas/ES00BANCNOEXISTE", headers=cab("prof", "inspector")).status_code == 404


def test_claves_repetidas(cliente):
    clave = uuid.uuid4().hex
    cabeceras = cab("servicio-registro", "servicio", **{"Idempotency-Key": clave})

    # Misma clave y mismo cuerpo → misma respuesta, no se abre otra cuenta
    r1 = cliente.post("/v1/cuentas", json={"titular": "carlos"}, headers=cabeceras)
    r2 = cliente.post("/v1/cuentas", json={"titular": "carlos"}, headers=cabeceras)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["iban"] == r2.json()["iban"]
    assert r2.headers.get("Idempotent-Replayed") == "true"

    # Misma clave y otro cuerpo → 409
    r3 = cliente.post("/v1/cuentas", json={"titular": "felipe"}, headers=cabeceras)
    assert r3.status_code == 409

    # Sin clave → 400
    r4 = cliente.post("/v1/cuentas", json={"titular": "carlos"}, headers=cab("servicio-registro", "servicio"))
    assert r4.status_code == 400


# ───────────── Depósitos

def test_deposito(cliente):
    iban = alta(cliente)
    cabeceras = cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})

    r = cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": 500}, headers=cabeceras)
    assert r.status_code == 201
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano")).json()["saldo_cent"] == 500

    # Repetir con la misma clave no deposita dos veces
    cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": 500}, headers=cabeceras)
    assert cliente.get(f"/v1/cuentas/{iban}", headers=cab("carlos", "ciudadano")).json()["saldo_cent"] == 500

    # Queda en el libro: de aquí sale total_depositado
    with db.lectura() as c:
        total = c.execute(
            "SELECT SUM(importe_cent) FROM movimientos WHERE tipo = 'deposito' AND iban_destino = ?", (iban,)
        ).fetchone()[0]
    assert total == 500


def test_deposito_permisos_y_no_existe(cliente):
    iban = alta(cliente)
    assert cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": 1},
        headers=cab("prof", "inspector", **{"Idempotency-Key": uuid.uuid4().hex})).status_code == 201
    assert cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": 1},
        headers=cab("carlos", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex})).status_code == 403
    assert cliente.post("/v1/depositos", json={"iban": "ES00BANCNOEXISTE", "importe_cent": 1},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})).status_code == 404


def test_deposito_avisa_a_hacienda(cliente):
    iban = alta(cliente)
    cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": 700},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}))
    with db.lectura() as c:
        n = c.execute("SELECT COUNT(*) FROM outbox WHERE destino = 'hacienda' AND cuerpo LIKE ?",
                      (f"%{iban}%",)).fetchone()[0]
    assert n == 1



# ───────────── Cargos (Pagos)

def pagos():
    """Cabeceras de Pagos con una Idempotency-Key nueva."""
    return cab("servicio-pagos", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})


def con_saldo(cliente, importe):
    iban = alta(cliente)
    cliente.post("/v1/depositos", json={"iban": iban, "importe_cent": importe},
        headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}))
    return iban


def saldo(cliente, iban):
    return cliente.get(f"/v1/cuentas/{iban}", headers=cab("prof", "inspector")).json()["saldo_cent"]


def test_cargo_mueve_el_dinero_a_la_puente(cliente):
    iban = con_saldo(cliente, 1000)
    puente_antes = saldo(cliente, "ES00BANC0000PUENTEPAGOS")

    r = cliente.post("/v1/cargos", json={"iban": iban, "importe_cent": 300, "pago": "p-1"}, headers=pagos())
    assert r.status_code == 201
    assert saldo(cliente, iban) == 700
    assert saldo(cliente, "ES00BANC0000PUENTEPAGOS") == puente_antes + 300

    with db.lectura() as c:
        m = c.execute("SELECT tipo, iban_origen, importe_cent FROM movimientos WHERE pago = 'p-1'").fetchone()
    assert tuple(m) == ("cargo", iban, 300)


def test_cargo_sin_saldo_409(cliente):
    iban = con_saldo(cliente, 100)
    r = cliente.post("/v1/cargos", json={"iban": iban, "importe_cent": 101, "pago": "p-2"}, headers=pagos())
    assert r.status_code == 409
    assert saldo(cliente, iban) == 100                          


def test_cargo_repetido_cobra_una_vez(cliente):
    iban = con_saldo(cliente, 1000)
    cabeceras = pagos()
    r1 = cliente.post("/v1/cargos", json={"iban": iban, "importe_cent": 400, "pago": "p-3"}, headers=cabeceras)
    r2 = cliente.post("/v1/cargos", json={"iban": iban, "importe_cent": 400, "pago": "p-3"}, headers=cabeceras)
    assert r1.status_code == r2.status_code == 201
    assert saldo(cliente, iban) == 600                          


def test_cargo_solo_pagos_y_cuentas_validas(cliente):
    iban = con_saldo(cliente, 1000)
    cuerpo = {"iban": iban, "importe_cent": 1, "pago": "p-4"}
    otro_servicio = cab("servicio-hacienda", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})
    ciudadano = cab("carlos", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex})
    assert cliente.post("/v1/cargos", json=cuerpo, headers=otro_servicio).status_code == 403
    assert cliente.post("/v1/cargos", json=cuerpo, headers=ciudadano).status_code == 403
    assert cliente.post("/v1/cargos", json={**cuerpo, "iban": "ES00BANCNOEXISTE"}, headers=pagos()).status_code == 404
    assert cliente.post("/v1/cargos", json={**cuerpo, "iban": "ES00BANC0000PUENTEPAGOS"},
                        headers=pagos()).status_code == 404
    assert saldo(cliente, iban) == 1000

# ───────────── Concurrencia (S5/S6)

def test_concurrencia_50_transferencias_saldo_para_10(cliente):
    """50 transferencias simultáneas de 100 desde una cuenta con 1000: solo pasan 10 y el saldo nunca baja de 0."""
    from concurrent.futures import ThreadPoolExecutor

    origen, destino = alta(cliente, "concurrente-a"), alta(cliente, "concurrente-b")
    r = cliente.post("/v1/depositos", json={"iban": origen, "importe_cent": 1000},
                     headers=cab("servicio-registro", "servicio", **{"Idempotency-Key": uuid.uuid4().hex}))
    assert r.status_code == 201

    def transferir(_):
        return cliente.post("/v1/transferencias",
                            json={"origen": origen, "destino": destino, "importe_cent": 100},
                            headers=cab("concurrente-a", "ciudadano", **{"Idempotency-Key": uuid.uuid4().hex})
                            ).status_code

    with ThreadPoolExecutor(max_workers=25) as hilos:
        codigos = list(hilos.map(transferir, range(50)))

    assert codigos.count(201) == 10
    assert codigos.count(409) == 40
    with db.lectura() as c:
        saldos = dict(c.execute("SELECT iban, saldo_cent FROM cuentas WHERE iban IN (?, ?)", (origen, destino)).fetchall())
        negativos = c.execute("SELECT COUNT(*) FROM cuentas WHERE saldo_cent < 0").fetchone()[0]
    assert saldos[origen] == 0 and saldos[destino] == 1000
    assert negativos == 0

# ───────────── Abonos (Pagos)

def cargar(cliente, iban, importe, pago):
    r = cliente.post("/v1/cargos", json={"iban": iban, "importe_cent": importe, "pago": pago}, headers=pagos())
    assert r.status_code == 201


def abonar(cliente, iban, importe, pago, cabeceras=None):
    return cliente.post("/v1/abonos", json={"iban": iban, "importe_cent": importe, "pago": pago},
                        headers=cabeceras or pagos())


def test_abono_tras_cargo_mueve_el_dinero(cliente):
    pagador, cobrador = con_saldo(cliente, 1000), alta(cliente, "tienda")
    puente_antes = saldo(cliente, "ES00BANC0000PUENTEPAGOS")
    cargar(cliente, pagador, 300, "ab-1")

    r = abonar(cliente, cobrador, 300, "ab-1")
    assert r.status_code == 201
    assert saldo(cliente, pagador) == 700
    assert saldo(cliente, cobrador) == 300
    assert saldo(cliente, "ES00BANC0000PUENTEPAGOS") == puente_antes


def test_abono_sin_cargo_previo_409(cliente):
    cobrador = alta(cliente, "tienda")
    r = abonar(cliente, cobrador, 100, "ab-sin-cargo")
    assert r.status_code == 409
    assert r.json()["error"] == "sin_cargo_previo"
    assert saldo(cliente, cobrador) == 0


def test_abono_por_mas_de_lo_cargado_409(cliente):
    pagador, cobrador = con_saldo(cliente, 1000), alta(cliente, "tienda")
    cargar(cliente, pagador, 300, "ab-2")
    assert abonar(cliente, cobrador, 200, "ab-2").status_code == 201
    assert abonar(cliente, cobrador, 200, "ab-2").status_code == 409     # solo quedan 100 de ese pago
    assert abonar(cliente, cobrador, 100, "ab-2").status_code == 201


def test_compensacion_devuelve_al_pagador(cliente):
    """Si el abono al cobrador falla, Pagos abona de vuelta al pagador con el mismo pago."""
    pagador = con_saldo(cliente, 1000)
    cargar(cliente, pagador, 400, "ab-3")
    assert abonar(cliente, pagador, 400, "ab-3").status_code == 201
    assert saldo(cliente, pagador) == 1000


def test_abono_repetido_abona_una_vez(cliente):
    pagador, cobrador = con_saldo(cliente, 1000), alta(cliente, "tienda")
    cargar(cliente, pagador, 300, "ab-4")
    cabeceras = pagos()
    r1, r2 = abonar(cliente, cobrador, 300, "ab-4", cabeceras), abonar(cliente, cobrador, 300, "ab-4", cabeceras)
    assert r1.status_code == r2.status_code == 201
    assert saldo(cliente, cobrador) == 300


def test_abono_solo_pagos_y_cuenta_valida(cliente):
    pagador, cobrador = con_saldo(cliente, 1000), alta(cliente, "tienda")
    cargar(cliente, pagador, 300, "ab-5")
    otro = cab("servicio-hacienda", "servicio", **{"Idempotency-Key": uuid.uuid4().hex})
    assert abonar(cliente, cobrador, 100, "ab-5", otro).status_code == 403
    assert abonar(cliente, "ES00NOEXISTE", 100, "ab-5").status_code == 404
    assert abonar(cliente, "ES00BANC0000PUENTEPAGOS", 100, "ab-5").status_code == 404


def test_auditoria_cuadra_con_cargos_y_abonos(cliente):
    pagador, cobrador = con_saldo(cliente, 1000), alta(cliente, "tienda")
    cargar(cliente, pagador, 250, "ab-6")
    abonar(cliente, cobrador, 250, "ab-6")
    with db.lectura() as c:
        a = dominio.auditoria(c)
    assert a["suma_saldos_cent"] == a["total_depositado_cent"]
    assert a["saldos_negativos"] == 0

# ───────────── Idempotencia en todos los POST (S2/S7)

def test_misma_clave_otro_cuerpo_409_en_todos_los_post(cliente):
    """En cada POST de dinero: misma clave y mismo cuerpo → mueve una vez; misma clave y otro cuerpo → 409; sin clave → 400."""
    origen, destino = con_saldo(cliente, 1000), alta(cliente, "idem-b")
    cargar(cliente, origen, 200, "idem-p")
    titular = cliente.get(f"/v1/cuentas/{origen}", headers=cab("prof", "inspector")).json()["titular"]

    casos = [
        ("/v1/depositos", "servicio-registro", "servicio",
         {"iban": origen, "importe_cent": 100}, {"iban": origen, "importe_cent": 101}),
        ("/v1/transferencias", titular, "ciudadano",
         {"origen": origen, "destino": destino, "importe_cent": 50}, {"origen": origen, "destino": destino, "importe_cent": 51}),
        ("/v1/cargos", "servicio-pagos", "servicio",
         {"iban": origen, "importe_cent": 10, "pago": "idem-c"}, {"iban": origen, "importe_cent": 11, "pago": "idem-c"}),
        ("/v1/abonos", "servicio-pagos", "servicio",
         {"iban": destino, "importe_cent": 20, "pago": "idem-p"}, {"iban": destino, "importe_cent": 21, "pago": "idem-p"}),
    ]
    for ruta, sub, rol, cuerpo, otro_cuerpo in casos:
        cabeceras = cab(sub, rol, **{"Idempotency-Key": uuid.uuid4().hex})
        with db.lectura() as c:
            antes = c.execute("SELECT COUNT(*) FROM movimientos").fetchone()[0]
        r1 = cliente.post(ruta, json=cuerpo, headers=cabeceras)
        r2 = cliente.post(ruta, json=cuerpo, headers=cabeceras)
        assert r1.status_code == r2.status_code == 201, ruta
        assert r2.headers.get("Idempotent-Replayed") == "true", ruta
        with db.lectura() as c:
            assert c.execute("SELECT COUNT(*) FROM movimientos").fetchone()[0] == antes + 1, ruta
        assert cliente.post(ruta, json=otro_cuerpo, headers=cabeceras).status_code == 409, ruta
        assert cliente.post(ruta, json=cuerpo, headers=cab(sub, rol)).status_code == 400, ruta
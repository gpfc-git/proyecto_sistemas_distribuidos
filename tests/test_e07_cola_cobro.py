# sin red: cliente.llamar se sustituye por un pagos falso y la cola se mueve a mano con cola.procesar()
import importlib
import importlib.util
import json
import logging
import os
import pathlib
import sys
import time
import uuid

# cola.py lo lee al importarse: tiene que estar antes de cargar_e07() o arrancan los hilos en mitad de las pruebas
os.environ.setdefault("COLA_ACTIVA", "0")

import httpx
import pytest

from app import dominio
from app.comun import cliente, db, eventos
from app.main import app
from tests.conftest import cab

CARPETA = pathlib.Path(__file__).parents[1] / "app" / "src" / "07-Agencia-tributaria"


# la carpeta empieza por número y lleva guiones, así que se carga por ruta (como cargar_e10)
def cargar_e07():
    if "e07.dominio" in sys.modules:
        return sys.modules["e07.dominio"]
    spec = importlib.util.spec_from_file_location("e07", CARPETA / "__init__.py",
                                                  submodule_search_locations=[str(CARPETA)])
    paquete = importlib.util.module_from_spec(spec)
    sys.modules["e07"] = paquete
    spec.loader.exec_module(paquete)
    return importlib.import_module("e07.dominio")


E07 = cargar_e07()
from e07 import alerta, calculo, cobro, cola, movimientos  # noqa: E402

# la app de las pruebas lleva el dominio de ejemplo: le montamos el nuestro encima
if not getattr(app.state, "e07_montado", False):
    app.include_router(E07.router)
    app.state.e07_montado = True
db.crear_esquema(E07.ESQUEMA)


# Otros equipos montan su dominio sobre esta misma app y también tienen GET /v1/alertas (R4): responde la
# ruta que esté antes. Durante nuestras pruebas van primero las nuestras; al acabar, al final, para no pisar las suyas.
def _es_de_e07(ruta):
    # según la versión de FastAPI, include_router copia cada ruta o guarda el router entero
    return (getattr(ruta, "original_router", None) is E07.router
            or getattr(getattr(ruta, "endpoint", None), "__module__", "").startswith("e07"))


def _colocar_rutas_e07(primero):
    nuestras = [r for r in app.router.routes if _es_de_e07(r)]
    assert nuestras, "no encuentro las rutas de e07 en la app de las pruebas"
    resto = [r for r in app.router.routes if r not in nuestras]
    app.router.routes[:] = nuestras + resto if primero else resto + nuestras


# /v1/auditoria y /v1/eventos están en main.py y llaman al dominio cargado: que usen el nuestro
@pytest.fixture(autouse=True)
def dominio_e07(monkeypatch):
    monkeypatch.setattr(dominio, "auditoria", E07.auditoria)
    monkeypatch.setattr(dominio, "al_recibir_evento", E07.al_recibir_evento)
    _colocar_rutas_e07(primero=True)
    yield
    _colocar_rutas_e07(primero=False)


# como el pagos real, con la misma idempotency-key cobra una sola vez
class PagosFalso:
    def __init__(self):
        self.caido = False
        self.sin_saldo = False
        self.estado = "completado"
        self.llamadas = {}
        self.cobros = {}

    def __call__(self, servicio, metodo, ruta, json=None, clave=None, **otros):
        if servicio != "pagos":
            raise httpx.ConnectError("en las pruebas solo existe Pagos")
        if self.caido:
            raise httpx.ConnectError("Pagos caído")
        peticion = httpx.Request(metodo, "http://pagos" + ruta)
        if metodo == "GET":
            pago = next(p for p in self.cobros.values() if ruta == f"/v1/pagos/{p['id']}")
            return httpx.Response(200, json=pago, request=peticion)
        if self.sin_saldo:
            return httpx.Response(409, json={"error": "sin_saldo", "detalle": "no hay saldo"}, request=peticion)
        self.llamadas[clave] = self.llamadas.get(clave, 0) + 1
        if clave not in self.cobros:
            self.cobros[clave] = {"id": uuid.uuid4().hex, "estado": self.estado}
        return httpx.Response(201, json=self.cobros[clave], request=peticion)


@pytest.fixture
def pagos(monkeypatch):
    falso = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", falso)
    monkeypatch.setattr(cobro, "HACIENDA_IBAN", "ES99HACIENDA")
    return falso


def presentar(cli, sub="ana", ingresos=3_000_000, iban=None, clave=None):
    if not iban:
        iban = f"ES-{sub}"
        # hacienda solo acepta ibanes que el banco ya le ha mandado a tu nombre
        # directo a la tabla: por /v1/eventos el pico se comería el límite de peticiones del banco
        with db.transaccion() as c:
            movimientos.registrar(c, evento_banco({"iban": iban, "importe_cent": 100, "tipo": "deposito",
                                                   "titular": sub}))
    cuerpo = {"ejercicio": 2025, "ingresos_cent": ingresos, "iban": iban}
    return cli.post("/v1/declaraciones", json=cuerpo,
                    headers=cab(sub, **{"Idempotency-Key": clave or uuid.uuid4().hex}))


def leer(id_declaracion):
    with db.lectura() as c:
        return dict(c.execute("SELECT * FROM declaraciones WHERE id=?", (id_declaracion,)).fetchone())


# para no esperar la espera exponencial en la prueba
def reintentar_ya(id_declaracion):
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_proximo=0 WHERE id=?", (id_declaracion,))


def vaciar_cola():
    while cola.procesar() != (0, 0):
        pass


def auditoria(cli):
    return cli.get("/v1/auditoria", headers=cab("prof", "inspector")).json()


def test_calculo_por_tramos():
    assert calculo.cuota_integra(0) == 0
    assert calculo.cuota_integra(555_000) == 0
    assert calculo.cuota_integra(555_000 + 1_000_000) == 190_000
    assert calculo.liquidar(3_000_000, 10**9)["resultado"] == "a_devolver"
    assert calculo.liquidar(0, 0)["resultado"] == "cero"


def test_post_responde_202_y_se_calcula_despues(cli, pagos):
    r = presentar(cli)
    assert r.status_code == 202
    id_ = r.json()["id"]
    assert leer(id_)["estado"] == "recibida"
    vaciar_cola()
    declaracion = leer(id_)
    assert declaracion["estado"] == "resuelta" and declaracion["resultado"] == "a_pagar"
    assert declaracion["cobro_estado"] == "completado"


def test_pico_ultimo_dia_no_se_pierde_ninguna(cli, pagos):
    antes = auditoria(cli)["declaraciones"]
    ids = [presentar(cli, sub=f"pico{i}").json()["id"] for i in range(300)]
    vaciar_cola()
    assert auditoria(cli)["declaraciones"] - antes == 300
    assert auditoria(cli)["en_cola"] == 0
    for id_ in ids:
        assert leer(id_)["cobro_estado"] == "completado"
        assert pagos.llamadas[cobro.clave_pago(id_)] == 1


def test_declaracion_repetida_se_cobra_una_vez(cli, pagos):
    clave = uuid.uuid4().hex
    r1 = presentar(cli, clave=clave)
    r2 = presentar(cli, clave=clave)
    assert r1.json()["id"] == r2.json()["id"]
    vaciar_cola()
    assert pagos.llamadas[cobro.clave_pago(r1.json()["id"])] == 1


def test_pagos_caido_deja_el_cobro_pendiente(cli, pagos):
    pagos.caido = True
    id_ = presentar(cli).json()["id"]
    vaciar_cola()
    declaracion = leer(id_)
    assert declaracion["estado"] == "resuelta"
    assert declaracion["cobro_estado"] == "pendiente" and declaracion["cobro_intentos"] == 1
    assert auditoria(cli)["cobros_pendientes"] >= 1

    pagos.caido = False
    reintentar_ya(id_)
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "completado"


def test_reintento_con_la_misma_clave_no_cobra_dos_veces(cli, pagos):
    id_ = presentar(cli).json()["id"]
    vaciar_cola()
    reintentar_ya(id_)
    # como si la respuesta de pagos se hubiera perdido
    with db.transaccion() as c:
        c.execute("UPDATE declaraciones SET cobro_estado='pendiente', pago_id=NULL WHERE id=?", (id_,))
    vaciar_cola()
    assert pagos.llamadas[cobro.clave_pago(id_)] == 2
    assert list(pagos.cobros).count(cobro.clave_pago(id_)) == 1


def test_sin_saldo_queda_rechazado(cli, pagos):
    pagos.sin_saldo = True
    id_ = presentar(cli).json()["id"]
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "rechazado"


def test_si_sale_a_cero_no_se_cobra(cli, pagos):
    id_ = presentar(cli, ingresos=100_000).json()["id"]
    vaciar_cola()
    assert leer(id_)["resultado"] == "cero" and leer(id_)["cobro_estado"] is None


def evento_banco(datos):
    return {"id": uuid.uuid4().hex, "tipo": "movimiento.registrado", "origen": "banco",
            "fecha": "2025-06-01T10:00:00Z", "datos": datos}


def test_movimiento_repetido_cuenta_una_vez(cli, pagos):
    banco = cab("servicio-banco", "servicio")
    antes = auditoria(cli)["movimientos_recibidos"]
    ev = evento_banco({"iban": "ES-mov", "importe_cent": 5000, "tipo": "deposito", "titular": "mov"})
    assert cli.post("/v1/eventos", json=ev, headers=banco).json()["estado"] == "procesado"
    assert cli.post("/v1/eventos", json=ev, headers=banco).json()["estado"] == "repetido"
    assert auditoria(cli)["movimientos_recibidos"] - antes == 1
    situacion = cli.get("/v1/contribuyentes/mov/situacion", headers=cab("mov")).json()
    assert len(situacion["movimientos"]) == 1


def test_movimiento_sin_campos_se_guarda_sin_error(cli):
    ev = evento_banco({"raro": True})
    respuesta = cli.post("/v1/eventos", json=ev, headers=cab("servicio-banco", "servicio"))
    assert respuesta.status_code == 200


def test_movimiento_con_origen_de_otro_se_rechaza(cli, caplog):
    antes = auditoria(cli)["movimientos_recibidos"]
    ev = evento_banco({"iban": "ES-falso", "importe_cent": 9000, "tipo": "retencion", "titular": "victima"})
    ev["origen"] = "hospital"
    respuesta = cli.post("/v1/eventos", json=ev, headers=cab("servicio-hospital", "servicio"))
    assert respuesta.status_code == 403 and respuesta.json()["error"] == "origen_no_permitido"
    assert auditoria(cli)["movimientos_recibidos"] == antes
    assert "origen hospital" in caplog.text


def test_movimiento_rechazado_no_gasta_el_id(cli):
    """Si el banco real se llama de otra forma y lo corrige, su outbox reenvía el mismo id: tiene que entrar."""
    banco = cab("servicio-banco", "servicio")
    antes = auditoria(cli)["movimientos_recibidos"]
    ev = evento_banco({"iban": "ES-nombre", "importe_cent": 100, "tipo": "retencion", "titular": "nombre"})
    ev["origen"] = "Banco"
    assert cli.post("/v1/eventos", json=ev, headers=banco).status_code == 403
    ev["origen"] = "banco"
    assert cli.post("/v1/eventos", json=ev, headers=banco).json()["estado"] == "procesado"
    assert auditoria(cli)["movimientos_recibidos"] - antes == 1


def test_pagos_con_token_caducado_se_reintenta(cli, pagos, monkeypatch):
    id_ = presentar(cli).json()["id"]
    cola.calcular_pendientes()
    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(
        401, json={"error": "token_caducado"}, request=httpx.Request("POST", "http://pagos/v1/pagos")))
    cobro.cobrar_pendientes()
    assert leer(id_)["cobro_estado"] == "pendiente" and leer(id_)["cobro_intentos"] == 1


def test_sin_iban_de_hacienda_no_se_rechaza(cli, pagos, monkeypatch):
    monkeypatch.setattr(cobro, "HACIENDA_IBAN", "")
    id_ = presentar(cli).json()["id"]
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "pendiente"
    assert leer(id_)["cobro_error"] == "falta HACIENDA_IBAN"


def test_retenciones_reducen_la_cuota(cli, pagos):
    cuota = calculo.cuota_integra(3_000_000)
    ev = evento_banco({"iban": "ES-ret", "importe_cent": cuota + 10_000, "tipo": "retencion", "titular": "ret"})
    cli.post("/v1/eventos", json=ev, headers=cab("servicio-banco", "servicio"))
    id_ = presentar(cli, sub="ret", iban="ES-ret").json()["id"]
    vaciar_cola()
    declaracion = leer(id_)
    assert declaracion["resultado"] == "a_devolver" and declaracion["importe_cent"] == 10_000


def eventos_de(id_):
    with db.lectura() as c:
        filas = c.execute("SELECT * FROM outbox WHERE tipo='declaracion.resuelta'").fetchall()
    return [f for f in filas if json.loads(f["cuerpo"])["datos"]["declaracion"] == id_]


def test_declaracion_resuelta_va_al_outbox_una_vez(cli, pagos):
    id_ = presentar(cli, sub="evt").json()["id"]
    vaciar_cola()
    vaciar_cola()
    filas = eventos_de(id_)
    assert len(filas) == 1 and filas[0]["destino"] == "notificaciones"
    datos = json.loads(filas[0]["cuerpo"])["datos"]
    assert datos["contribuyente"] == datos["destinatario"] == "evt"
    assert "texto" not in datos


# hito s8
def test_evento_entregado_tras_caida_de_notificaciones(cli, monkeypatch):
    id_ = presentar(cli, sub="s8").json()["id"]
    cola.calcular_pendientes()
    # solo este evento en el outbox, para que el envío lo coja en el primer lote
    with db.transaccion() as c:
        c.execute("UPDATE outbox SET enviado=1 WHERE cuerpo NOT LIKE ?", (f"%{id_}%",))

    def notificaciones_caida(*a, **k):
        raise httpx.ConnectError("caída")
    monkeypatch.setattr(cliente, "llamar", notificaciones_caida)
    eventos._enviar_pendientes()
    assert eventos_de(id_)[0]["enviado"] == 0

    def notificaciones_ok(servicio, metodo, ruta, **k):
        return httpx.Response(200, json={"estado": "procesado"}, request=httpx.Request(metodo, "http://n" + ruta))
    monkeypatch.setattr(cliente, "llamar", notificaciones_ok)
    with db.transaccion() as c:
        c.execute("UPDATE outbox SET proximo=0")
    eventos._enviar_pendientes()
    assert eventos_de(id_)[0]["enviado"] == 1


def test_auditoria_tiene_los_campos_de_la_ficha(cli):
    assert {"declaraciones", "resueltas", "movimientos_recibidos", "cobros_pendientes"} <= auditoria(cli).keys()


def test_dos_replicas_no_cobran_la_misma(cli, pagos, monkeypatch):
    id_ = presentar(cli).json()["id"]
    cola.calcular_pendientes()
    otra_replica = []

    def pagos_lento(servicio, *args, **kwargs):
        # mientras esta réplica espera a pagos, la otra mira la cola.
        # solo en la llamada a pagos: el hilo del outbox (común) también pasa por cliente.llamar durante las
        # pruebas, y si se colaba antes hacía él de «otra réplica» y se llevaba el cobro
        if servicio == "pagos" and not otra_replica:
            otra_replica.append(cobro.cobrar_pendientes())
        return pagos(servicio, *args, **kwargs)
    monkeypatch.setattr(cliente, "llamar", pagos_lento)
    cobro.cobrar_pendientes()
    assert otra_replica == [0]
    assert pagos.llamadas[cobro.clave_pago(id_)] == 1


def test_pago_sin_terminar_no_cuenta_como_cobrado(cli, pagos):
    pagos.estado = "cargado"
    id_ = presentar(cli).json()["id"]
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "pendiente" and leer(id_)["pago_id"]

    # pagos termina la saga: el siguiente intento consulta el pago en vez de crear otro
    pagos.cobros[cobro.clave_pago(id_)]["estado"] = "completado"
    reintentar_ya(id_)
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "completado"
    assert pagos.llamadas[cobro.clave_pago(id_)] == 1


def test_otro_4xx_no_deja_el_cobro_rechazado(cli, pagos, monkeypatch):
    id_ = presentar(cli).json()["id"]
    cola.calcular_pendientes()
    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(
        403, json={"error": "no_es_tuyo"}, request=httpx.Request("POST", "http://pagos/v1/pagos")))
    cobro.cobrar_pendientes()
    assert leer(id_)["cobro_estado"] == "pendiente"
    assert leer(id_)["cobro_error"] == "pagos respondió 403"


def test_con_el_iban_de_otro_no_se_le_cobra(cli, pagos):
    ev = evento_banco({"iban": "ES-victima", "importe_cent": 10**7, "tipo": "retencion", "titular": "victima"})
    cli.post("/v1/eventos", json=ev, headers=cab("servicio-banco", "servicio"))
    respuesta = presentar(cli, sub="listo", iban="ES-victima")
    assert respuesta.status_code == 202
    id_ = respuesta.json()["id"]
    vaciar_cola()
    declaracion = leer(id_)
    assert declaracion["estado"] == "resuelta" and declaracion["retenciones_cent"] == 0
    assert declaracion["cobro_estado"] == "pendiente" and declaracion["cobro_error"] == "iban sin verificar"
    assert declaracion["cobro_intentos"] == 0
    assert pagos.cobros == {}
    situacion = cli.get("/v1/contribuyentes/listo/situacion", headers=cab("listo")).json()
    assert situacion["movimientos"] == []


def test_cuenta_nueva_se_cobra_cuando_llega_su_movimiento(cli, pagos):
    id_ = presentar(cli, sub="nueva", iban="ES-nueva").json()["id"]
    vaciar_cola()
    assert leer(id_)["cobro_error"] == "iban sin verificar"

    ev = evento_banco({"iban": "ES-nueva", "importe_cent": 100, "tipo": "deposito", "titular": "nueva"})
    cli.post("/v1/eventos", json=ev, headers=cab("servicio-banco", "servicio"))
    reintentar_ya(id_)
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "completado"
    assert pagos.llamadas[cobro.clave_pago(id_)] == 1


def test_retenciones_de_otro_ejercicio_no_cuentan(cli, pagos):
    ev = evento_banco({"iban": "ES-viejo", "importe_cent": 10**7, "tipo": "retencion", "titular": "viejo"})
    ev["fecha"] = "2024-06-01T10:00:00Z"
    cli.post("/v1/eventos", json=ev, headers=cab("servicio-banco", "servicio"))
    id_ = presentar(cli, sub="viejo", iban="ES-viejo").json()["id"]
    vaciar_cola()
    assert leer(id_)["retenciones_cent"] == 0


# cada vuelta es un intento fallido más contra pagos
def atascar(cli, cuantas):
    ids = [presentar(cli).json()["id"] for _ in range(cuantas)]
    for _ in range(alerta.INTENTOS):
        for id_ in ids:
            reintentar_ya(id_)
        vaciar_cola()
    return ids


# hito r4
def test_alerta_salta_con_pagos_caido_y_se_apaga_al_volver(cli, pagos, monkeypatch, caplog):
    monkeypatch.setattr(alerta, "UMBRAL", alerta.cobros_atascados() + 2)
    monkeypatch.setattr(alerta, "activa", False)
    pagos.caido = True
    ids = atascar(cli, 1)
    assert cli.get("/v1/alertas", headers=cab("prof", "inspector")).json()["activa"] is False

    ids += atascar(cli, 1)
    with caplog.at_level(logging.INFO, logger="alerta"):
        assert cli.get("/v1/alertas", headers=cab("prof", "inspector")).json()["activa"] is True
        assert "cobros atascados" in caplog.text
        # sigue activa pero no se repite el aviso
        caplog.clear()
        alerta.revisar()
        assert caplog.text == ""

        pagos.caido = False
        for id_ in ids:
            reintentar_ya(id_)
        vaciar_cola()
        assert alerta.revisar()["activa"] is False
        assert "alerta resuelta" in caplog.text


def test_un_fallo_suelto_en_el_pico_no_dispara_la_alerta(cli, pagos, monkeypatch):
    monkeypatch.setattr(alerta, "UMBRAL", alerta.cobros_atascados() + 1)
    monkeypatch.setattr(alerta, "activa", False)
    pagos.caido = True
    for i in range(50):
        presentar(cli, sub=f"r4pico{i}")
    vaciar_cola()
    # 50 cobros pendientes, pero cada uno con un solo intento
    assert auditoria(cli)["cobros_pendientes"] >= 50
    assert alerta.revisar()["activa"] is False


def test_alertas_sin_ser_inspector_no_se_ven(cli):
    assert cli.get("/v1/alertas").status_code == 401
    assert cli.get("/v1/alertas", headers=cab("ana")).status_code == 403


def test_iban_sin_verificar_se_rechaza_una_vez_pasado_el_limite(cli, pagos, monkeypatch):
    id_ = presentar(cli, sub="nunca", iban="ES-nunca").json()["id"]
    vaciar_cola()
    vieja = leer(id_)
    assert vieja["cobro_estado"] == "pendiente"
    antes = auditoria(cli)["cobros_pendientes"]

    # un rato antes del límite todavía espera al banco
    reloj, ahora = time.time, time.time()
    monkeypatch.setattr(time, "time", lambda: ahora + cobro.LIMITE_IBAN - 60)
    reintentar_ya(id_)
    vaciar_cola()
    assert leer(id_)["cobro_estado"] == "pendiente"

    monkeypatch.setattr(time, "time", lambda: ahora + cobro.LIMITE_IBAN + 60)
    reintentar_ya(id_)
    vaciar_cola()
    vaciar_cola()
    # como si otra réplica lo tuviera cogido de antes
    cobro.cobrar(vieja)
    # el token de la auditoría se firma con la hora real
    monkeypatch.setattr(time, "time", reloj)

    declaracion = leer(id_)
    assert declaracion["cobro_estado"] == "rechazado" and declaracion["cobro_error"] == "iban_no_verificado"
    assert auditoria(cli)["cobros_pendientes"] < antes
    avisos = [json.loads(f["cuerpo"])["datos"] for f in eventos_de(id_)]
    assert [a.get("motivo") for a in avisos] == [None, "iban_no_verificado"]
    assert avisos[1]["contribuyente"] == "nunca" and avisos[1]["cobro_estado"] == "rechazado"
    assert cobro.clave_pago(id_) not in pagos.llamadas

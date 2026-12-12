"""E10: pagador de siniestros contra un Pagos simulado (sin red).
Hitos: S2/S7 (reintentos idempotentes), S8 (evento con outbox) y S10 (modo degradado si Pagos cae)."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.comun import cliente, db
from tests.e10_comun import E10, SINIESTROS, poliza, cubeta_por_prueba  # noqa: F401

PAGADOR = E10.pagador


class Respuesta:
    def __init__(self, codigo, cuerpo):
        self.status_code, self._cuerpo, self.text = codigo, cuerpo, str(cuerpo)

    def json(self):
        return self._cuerpo


class PagosFalso:
    """Imita a P03: la misma Idempotency-Key devuelve el mismo pago (como hace el de verdad)."""

    def __init__(self, estado_final="completado"):
        self.estado_final, self.caido = estado_final, False
        self.por_clave, self.pagos, self.lock = {}, {}, threading.Lock()

    def __call__(self, servicio, metodo, ruta, json=None, clave=None, **_):
        if servicio != "pagos":
            return Respuesta(404, {})                  # eventos hacia el hospital: aquí no nos importan
        if self.caido:
            raise httpx.ConnectError("pagos caído")
        with self.lock:
            if metodo == "POST":
                if clave not in self.por_clave:
                    pid = uuid.uuid4().hex[:8]
                    self.por_clave[clave] = pid
                    self.pagos[pid] = {"id": pid, "estado": "pendiente", **json}
                return Respuesta(201, {"id": self.por_clave[clave], "estado": "pendiente"})
            pid = ruta.rsplit("/", 1)[-1]
            self.pagos[pid]["estado"] = self.estado_final  # la saga de Pagos ha terminado
            return Respuesta(200, self.pagos[pid])


@pytest.fixture
def pagos(monkeypatch):
    monkeypatch.setenv("URL_PAGOS", "http://pagos.prueba")
    monkeypatch.setenv("IBAN_ASEGURADORA", "ES00ASEGURADORA")
    monkeypatch.setenv("IBAN_HOSPITAL", "ES00HOSPITAL")
    monkeypatch.setenv("IBANS_HOSPITAL", "ES00DEL-EVENTO,ES00PRIMERO")   # otros IBAN autorizados del Hospital
    falso = PagosFalso()
    monkeypatch.setattr(cliente, "llamar", falso)
    return falso


def siniestro(ingreso, importe=1000):
    poliza("pol-pag")
    with db.transaccion() as c:
        return SINIESTROS.crear(c, "pol-pag", ingreso, importe)


def estado(sid):
    with db.lectura() as c:
        return dict(c.execute("SELECT estado, pago_id FROM siniestros WHERE id=?", (sid,)).fetchone())


def eventos_pagado(sid):
    with db.lectura() as c:
        return c.execute("SELECT COUNT(*) FROM outbox WHERE tipo='siniestro.pagado' AND destino='hospital' "
                         "AND cuerpo LIKE ?", (f'%"{sid}"%',)).fetchone()[0]


def pasa_el_tiempo():
    """Simula que ha pasado la espera de todos los siniestros (en vez de dormir en la prueba)."""
    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET proximo=0")


def vaciar_cola():
    """Deja pagados o rechazados los siniestros de otras pruebas para que no interfieran."""
    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET estado='rechazado' WHERE estado IN ('pendiente', 'en_pago')")


def test_sin_configurar_no_hace_nada(monkeypatch):
    monkeypatch.delenv("URL_PAGOS", raising=False)
    assert PAGADOR.una_vuelta() == 0


def test_paga_un_siniestro_y_publica_el_evento(pagos):
    vaciar_cola()
    s = siniestro("pag-1", 2500)
    PAGADOR.una_vuelta()
    e = estado(s["id"])
    assert e["estado"] == "pagado" and e["pago_id"]
    assert pagos.pagos[e["pago_id"]]["importe_cent"] == 2500
    assert pagos.pagos[e["pago_id"]]["cobrador_iban"] == "ES00HOSPITAL"
    assert eventos_pagado(s["id"]) == 1
    PAGADOR.una_vuelta()                               # otra vuelta no lo vuelve a pagar
    assert len(pagos.por_clave) == 1 and eventos_pagado(s["id"]) == 1


def test_pagos_caido_espera_y_luego_paga_una_sola_vez(pagos):
    vaciar_cola()
    s = siniestro("pag-2")
    pagos.caido = True
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pendiente"   # modo degradado: espera, no se rompe nada
    pagos.caido = False
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pagado"
    assert len(pagos.por_clave) == 1 and eventos_pagado(s["id"]) == 1


def test_se_cae_despues_de_pedir_el_pago(pagos):
    """Pagos acepta el POST pero se cae antes de que preguntemos el estado: el reintento usa el mismo pago."""
    vaciar_cola()
    s = siniestro("pag-3")
    real = PagosFalso.__call__

    def solo_post(self, servicio, metodo, ruta, **kw):
        if metodo == "GET":
            raise httpx.ReadTimeout("lento")
        return real(self, servicio, metodo, ruta, **kw)
    PagosFalso.__call__ = solo_post
    try:
        PAGADOR.una_vuelta()
    finally:
        PagosFalso.__call__ = real
    assert estado(s["id"])["estado"] == "en_pago"
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pagado"
    assert len(pagos.por_clave) == 1


def test_dos_replicas_a_la_vez_un_solo_pago(pagos):
    vaciar_cola()
    s = siniestro("pag-4")
    with ThreadPoolExecutor(2) as pool:               # las dos réplicas, cada una con su pagador
        list(pool.map(lambda _: PAGADOR.una_vuelta(), range(2)))
    assert estado(s["id"])["estado"] == "pagado"
    assert len(pagos.por_clave) == 1                  # una sola clave → un solo pago en Pagos
    assert eventos_pagado(s["id"]) == 1               # y un solo evento


@pytest.mark.parametrize("a_medias", ["pendiente", "cargado"])
def test_saga_a_medias_no_cuenta_como_pagado(pagos, a_medias):
    """Mientras Pagos no diga «completado», el siniestro NO está pagado (si no, la auditoría no cuadra)."""
    vaciar_cola()
    pagos.estado_final = a_medias
    s = siniestro(f"pag-7-{a_medias}")
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "en_pago" and eventos_pagado(s["id"]) == 0
    pagos.estado_final = "completado"
    pasa_el_tiempo()
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pagado" and len(pagos.por_clave) == 1


def test_pago_rechazado_no_se_reintenta(pagos):
    vaciar_cola()
    pagos.estado_final = "rechazado"
    s = siniestro("pag-5")
    PAGADOR.una_vuelta()
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "rechazado"
    assert len(pagos.por_clave) == 1 and eventos_pagado(s["id"]) == 0


def test_auditoria_cuadra_con_pagos_completados(pagos):
    """Invariante de la ficha: pagados_cent = suma de los pagos completados a favor del hospital."""
    vaciar_cola()
    for i, imp in enumerate((100, 200, 300)):
        siniestro(f"pag-6-{i}", imp)
    PAGADOR.una_vuelta()
    completados = sum(p["importe_cent"] for p in pagos.pagos.values() if p["estado"] == "completado")
    with db.lectura() as c:
        pagados_aqui = c.execute("SELECT COALESCE(SUM(importe_cent),0) FROM siniestros WHERE ingreso LIKE 'pag-6-%' "
                                 "AND estado='pagado'").fetchone()[0]
    assert completados == pagados_aqui == 600


# ───────────── revisión de Iván (PR #9): que un siniestro problemático no atasque la cola

class PagosQueRechaza(PagosFalso):
    """Pagos que contesta 400 a los siniestros cuyo ingreso empieza por «malo» (un IBAN mal, por ejemplo)."""

    def __call__(self, servicio, metodo, ruta, json=None, clave=None, **kw):
        if servicio == "pagos" and metodo == "POST" and "(ingreso malo" in (json or {}).get("concepto", ""):
            self.rechazos = getattr(self, "rechazos", 0) + 1
            return Respuesta(400, {"error": "entrada_no_valida", "detalle": "iban"})
        return super().__call__(servicio, metodo, ruta, json=json, clave=clave, **kw)


@pytest.fixture
def pagos_que_rechaza(pagos, monkeypatch):
    falso = PagosQueRechaza()
    monkeypatch.setattr(cliente, "llamar", falso)
    return falso


def test_diez_atascados_no_impiden_pagar_uno_nuevo(pagos_que_rechaza):
    vaciar_cola()
    malos = [siniestro(f"malo-{i}") for i in range(PAGADOR.LOTE)]       # llenan un lote entero
    PAGADOR.una_vuelta()                                                # todos fallan y se aplazan
    nuevo = siniestro("bueno-1")
    PAGADOR.una_vuelta()
    assert estado(nuevo["id"])["estado"] == "pagado"
    assert all(estado(m["id"])["estado"] == "pendiente" for m in malos)


def test_los_errores_espacian_los_intentos(pagos_que_rechaza):
    vaciar_cola()
    s = siniestro("malo-espera")
    for _ in range(3):
        PAGADOR.una_vuelta()                 # sin pasar el tiempo, solo el primero llega a Pagos
    assert pagos_que_rechaza.rechazos == 1
    for _ in range(3):
        pasa_el_tiempo()
        PAGADOR.una_vuelta()
    with db.lectura() as c:
        intentos, proximo = c.execute("SELECT intentos, proximo FROM siniestros WHERE id=?", (s["id"],)).fetchone()
    assert intentos == 4 and pagos_que_rechaza.rechazos == 4
    import time
    assert 15 < proximo - time.time() <= 16                           # 2**4 = 16 s de espera
    assert PAGADOR.espera(20) == PAGADOR.ESPERA_MAX                   # con tope de 5 minutos


def test_pagos_caido_no_suma_intentos(pagos):
    vaciar_cola()
    s = siniestro("caido-1")
    pagos.caido = True
    for _ in range(3):
        PAGADOR.una_vuelta()
    with db.lectura() as c:
        assert c.execute("SELECT intentos FROM siniestros WHERE id=?", (s["id"],)).fetchone()[0] == 0


def test_reembolsado_no_queda_en_pago_ni_cuenta_como_pagado(pagos):
    vaciar_cola()
    pagos.estado_final = "reembolsado"
    s = siniestro("reemb-1", 777)
    with db.lectura() as c:
        antes = SINIESTROS.auditoria(c)["pagados_cent"]
    PAGADOR.una_vuelta()
    pasa_el_tiempo()
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "reembolsado"
    assert eventos_pagado(s["id"]) == 0 and len(pagos.por_clave) == 1
    with db.lectura() as c:
        assert SINIESTROS.auditoria(c)["pagados_cent"] == antes


# --- IBAN del hospital: llega en cada alta.medica y se paga a ese (acuerdo con E08) ---

def siniestro_con_iban(ingreso, iban, importe=1000):
    poliza("pol-pag")
    with db.transaccion() as c:
        return SINIESTROS.crear(c, "pol-pag", ingreso, importe, iban_hospital=iban)


def cobrador_del_pago(pagos, sid):
    return pagos.pagos[estado(sid)["pago_id"]]["cobrador_iban"]


def test_paga_al_iban_que_llega_con_el_siniestro(pagos):
    vaciar_cola()
    s = siniestro_con_iban("ing-iban-1", "ES00DEL-EVENTO")
    PAGADOR.una_vuelta()
    assert cobrador_del_pago(pagos, s["id"]) == "ES00DEL-EVENTO"     # no el de IBAN_HOSPITAL
    assert estado(s["id"])["estado"] == "pagado"


def test_sin_iban_en_el_siniestro_usa_el_de_la_variable(pagos):
    vaciar_cola()
    s = siniestro("ing-iban-2")                                       # POST /v1/siniestros no trae IBAN
    PAGADOR.una_vuelta()
    assert cobrador_del_pago(pagos, s["id"]) == "ES00HOSPITAL"


def test_paga_aunque_no_haya_iban_hospital_en_la_variable(pagos, monkeypatch):
    monkeypatch.delenv("IBAN_HOSPITAL")
    vaciar_cola()
    s = siniestro_con_iban("ing-iban-3", "ES00DEL-EVENTO")
    PAGADOR.una_vuelta()
    assert estado(s["id"])["estado"] == "pagado"


def test_sin_iban_en_ningun_sitio_no_pide_el_pago(pagos, monkeypatch):
    monkeypatch.delenv("IBAN_HOSPITAL")
    vaciar_cola()
    s = siniestro("ing-iban-4")
    PAGADOR.una_vuelta()
    assert pagos.pagos == {}                                          # ni se intenta: Pagos no ve nada
    assert estado(s["id"]) == {"estado": "pendiente", "pago_id": None}


def test_el_iban_no_cambia_si_el_evento_se_repite(pagos):
    vaciar_cola()
    primero = siniestro_con_iban("ing-iban-5", "ES00PRIMERO")
    repetido = siniestro_con_iban("ing-iban-5", "ES00OTRO")           # alta.medica repetida
    assert repetido["id"] == primero["id"]
    PAGADOR.una_vuelta()
    assert cobrador_del_pago(pagos, primero["id"]) == "ES00PRIMERO"

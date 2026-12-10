"""E10: pagador de siniestros contra un Pagos simulado (sin red).
Hitos: S2/S7 (reintentos idempotentes), S8 (evento con outbox) y S10 (modo degradado si Pagos cae)."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.comun import cliente, db
from tests.e10_comun import E10, SINIESTROS, poliza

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

"""E03 · Saga: máquina de estados, llamadas al Banco, leases, eventos. RESPONSABLE: Pablo.

Cada test es una especificación: quitar su skip en el mismo PR que lo implementa.
Patrón: insertar un pago directamente en la tabla, cambiar cliente.llamar por BancoFalso,
llamar a motor.avanzar() a mano (sin hilo), comprobar la fila y falso.llamadas / falso.total().
"""
import importlib
import time
import uuid

import httpx
import pytest

from app.comun import cliente, db

PAQUETE = "app.src.03-Pasarela-de-pagos"
motor = importlib.import_module(f"{PAQUETE}.saga.motor")
falsos = importlib.import_module(f"{PAQUETE}.pruebas.falsos")
banco = importlib.import_module(f"{PAQUETE}.saga.banco")
modelo = importlib.import_module(f"{PAQUETE}.core.modelo")
TODO = pytest.mark.skip(reason="TODO Pablo")


@pytest.fixture
def falso(monkeypatch):
    db.crear_esquema(modelo.ESQUEMA)
    banco_falso = falsos.BancoFalso({"ES-ANA": 10_000, "ES-BEA": 0})
    monkeypatch.setattr(cliente, "llamar", banco_falso)
    return banco_falso


def nuevo_pago(importe=1_000, pagador="ES-ANA", cobrador="ES-BEA"):
    pid = uuid.uuid4().hex
    with db.transaccion() as conexion:
        conexion.execute("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto)"
                  " VALUES (?, 'servicio-prueba', ?, ?, ?, 'test')", (pid, pagador, cobrador, importe))
    return pid


def avanzar(pid, dueno="w1"):
    """Reclamar a mano (hasta que exista reclamar_lote) y dar un paso."""
    with db.transaccion() as conexion:
        conexion.execute("UPDATE pagos SET lease_dueno = ?, lease_hasta = ? WHERE id = ?", (dueno, time.time() + 60, pid))
    motor.avanzar(pid, dueno)


def fila(pid):
    with db.lectura() as conexion:
        return dict(conexion.execute("SELECT * FROM pagos WHERE id = ?", (pid,)).fetchone())


def movimientos(pid):
    with db.lectura() as conexion:
        return [movimiento["paso"] for movimiento in conexion.execute("SELECT paso FROM pagos_movimientos WHERE pago_id = ? ORDER BY paso", (pid,))]


def test_banco_traduce_respuestas(monkeypatch):
    """banco.cargar/abonar: 201 -> HECHO, 409 -> SIN_SALDO, 404 -> NO_EXISTE,
    timeout / 5xx / 429 / CircuitoAbierto -> DUDA. Siempre envía clave_banco(pago_id, paso)."""
    Resultado = banco.Resultado
    falso = falsos.BancoFalso({"ES-ANA": 100, "ES-BEA": 0})
    monkeypatch.setattr(cliente, "llamar", falso)
    assert banco.cargar("p1", "cargo", "ES-ANA", 60) is Resultado.HECHO
    assert banco.cargar("p2", "cargo", "ES-ANA", 60) is Resultado.SIN_SALDO
    assert banco.cargar("p3", "cargo", "ES-NADIE", 1) is Resultado.NO_EXISTE
    assert banco.abonar("p1", "abono", "ES-BEA", 60) is Resultado.HECHO
    falso.caido = True
    assert banco.cargar("p4", "cargo", "ES-ANA", 1) is Resultado.DUDA
    falso.caido = False
    assert banco.cargar("p1", "cargo", "ES-ANA", 60) is Resultado.HECHO   # misma clave: no cobra otra vez
    assert falso.saldos == {"ES-ANA": 40, "ES-BEA": 60}
    assert falso.llamadas[0][3] == "p1:cargo"

    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(501))
    assert banco.abonar("p5", "abono", "ES-BEA", 1) is Resultado.DUDA

    def abierto(*a, **k):
        raise cliente.CircuitoAbierto()
    monkeypatch.setattr(cliente, "llamar", abierto)
    assert banco.cargar("p6", "cargo", "ES-ANA", 1) is Resultado.DUDA


def test_camino_feliz_completado(falso):
    """cargo 201 + abono 201 -> completado, 2 filas en pagos_movimientos, pagador -X, cobrador +X."""
    total = falso.total()
    pid = nuevo_pago(1_000)
    avanzar(pid)
    assert fila(pid)["estado"] == "cargado" and fila(pid)["paso"] == "abono"
    avanzar(pid)
    assert fila(pid)["estado"] == "completado" and fila(pid)["paso"] == "fin"
    assert movimientos(pid) == ["abono", "cargo"]
    assert falso.saldos == {"ES-ANA": 9_000, "ES-BEA": 1_000}
    assert falso.total() == total


def test_sin_saldo_rechazado_sin_cargo(falso):
    """cargo 409 -> rechazado, no se cobra nada, no se intenta el abono."""
    pid = nuevo_pago(1_000_000)
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("rechazado", "fin") and pago["motivo"]
    assert movimientos(pid) == []
    assert falso.saldos == {"ES-ANA": 10_000, "ES-BEA": 0}
    avanzar(pid)                                    # ya en fin: no llama al Banco
    assert [ruta for _, ruta, _, _ in falso.llamadas] == ["/v1/cargos"]


def test_claves_derivadas_del_pago(falso):
    """El Banco recibe Idempotency-Key '{id}:cargo' e '{id}:abono', nunca aleatorias."""
    pid = nuevo_pago()
    avanzar(pid)
    avanzar(pid)
    assert [clave for _, _, _, clave in falso.llamadas] == [f"{pid}:cargo", f"{pid}:abono"]

def test_duda_reintenta_con_la_misma_clave(falso):
    """el cargo da timeout -> sigue pendiente, intentos=1, proximo en el futuro; el siguiente intento reutiliza la clave."""
    pid = nuevo_pago()
    falso.caido = True
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"], pago["intentos"]) == ("pendiente", "cargo", 1)
    assert pago["proximo"] > time.time() and pago["lease_dueno"] is None
    assert movimientos(pid) == []

    falso.caido = False
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"], pago["intentos"]) == ("cargado", "abono", 0)
    assert [clave for _, _, _, clave in falso.llamadas] == [f"{pid}:cargo", f"{pid}:cargo"]


def test_falla_despues_de_aplicar_no_cobra_dos_veces(falso):
    """El Banco aplica el cargo pero se pierde la respuesta -> reintento con la misma clave -> se cobra una vez."""
    total = falso.total()
    pid = nuevo_pago(1_000)
    falso.falla_despues_de_aplicar = True
    avanzar(pid)                                    # el Banco cobra, pero no nos enteramos
    assert fila(pid)["paso"] == "cargo"
    assert falso.saldos["ES-ANA"] == 9_000

    falso.falla_despues_de_aplicar = False
    avanzar(pid)                                    # misma clave: el Banco devuelve la respuesta guardada
    avanzar(pid)
    assert fila(pid)["estado"] == "completado"
    assert falso.saldos == {"ES-ANA": 9_000, "ES-BEA": 1_000}
    assert falso.total() == total


def test_abono_imposible_compensa(falso):
    """abono 404 -> compensa -> rechazado; el pagador recupera el dinero; total sin cambios."""
    total = falso.total()
    pid = nuevo_pago(1_000, cobrador="ES-NADIE")
    avanzar(pid)                                    # cargo 201
    avanzar(pid)                                    # abono 404
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("cargado", "compensa")   # D3: GET sigue diciendo cargado
    assert falso.saldos["ES-ANA"] == 9_000

    avanzar(pid)                                    # compensa 201
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("rechazado", "fin") and pago["motivo"]
    assert movimientos(pid) == ["cargo", "compensa"]
    assert falso.saldos["ES-ANA"] == 10_000
    assert falso.total() == total


def test_compensa_reintenta_siempre(falso):
    """Banco caído durante compensa -> sigue en compensa, nunca se marca final hasta que salga bien."""
    pid = nuevo_pago(1_000, cobrador="ES-NADIE")
    avanzar(pid)                                    # cargo 201
    avanzar(pid)                                    # abono 404 -> compensa
    falso.caido = True
    for _ in range(5):
        avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"], pago["intentos"]) == ("cargado", "compensa", 5)
    assert falso.saldos["ES-ANA"] == 9_000

    falso.caido = False
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("rechazado", "fin")
    assert falso.saldos["ES-ANA"] == 10_000
    assert [clave for _, _, _, clave in falso.llamadas if clave.endswith(":compensa")] == [f"{pid}:compensa"] * 6


@TODO
def test_reembolso_completo():
    """completado + paso reembolso_cargo -> reembolsado; cobrador -X, pagador +X."""


@TODO
def test_lease_dos_workers_no_cogen_el_mismo():
    """Dos reclamar_lote() con distinto dueno nunca devuelven el mismo id."""


@TODO
def test_lease_caducado_lo_recoge_otro():
    """Un worker muere con un lease -> pasados LEASE_SEGUNDOS otro lo reclama."""


@TODO
def test_eventos_en_el_outbox():
    """completado -> pago.completado en el outbox para el creador y notificaciones, en la misma transacción."""

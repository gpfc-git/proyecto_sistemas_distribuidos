"""E03 · Saga: máquina de estados, llamadas al Banco, leases, eventos. RESPONSABLE: Pablo.

Cada test es una especificación: quitar su skip en el mismo PR que lo implementa.
Patrón: insertar un pago directamente en la tabla, cambiar cliente.llamar por BancoFalso,
llamar a motor.avanzar() a mano (sin hilo), comprobar la fila y falso.llamadas / falso.total().
"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import httpx
import pytest

from app import config
from app.comun import cliente, db

PAQUETE = "app.src.03-Pasarela-de-pagos"
motor = importlib.import_module(f"{PAQUETE}.saga.motor")
falsos = importlib.import_module(f"{PAQUETE}.pruebas.falsos")
banco = importlib.import_module(f"{PAQUETE}.saga.banco")
modelo = importlib.import_module(f"{PAQUETE}.core.modelo")
TODO = pytest.mark.skip(reason="TODO Pablo")


@pytest.fixture
def falso(monkeypatch):
    monkeypatch.setenv("URL_NOTIFICACIONES", "")   # sin eventos: nunca se avisa al Notificaciones de verdad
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
    """Reclamar a mano (sin reclamar_lote, para no coger pagos de otras pruebas) y dar un paso."""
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
    """banco.cargar/abonar: 201 -> HECHO, 409 en un cargo -> SIN_SALDO, 404 / 400 con {error} -> NO_EXISTE,
    409 clave_reutilizada -> CONFLICTO, timeout / 5xx / 429 / CircuitoAbierto / 409 en un abono -> DUDA.
    Siempre envía clave_banco(pago_id, paso)."""
    Resultado = banco.Resultado
    falso = falsos.BancoFalso({"ES-ANA": 100, "ES-BEA": 0})
    monkeypatch.setattr(cliente, "llamar", falso)
    assert banco.cargar("p1", "cargo", "ES-ANA", 60) is Resultado.HECHO
    assert banco.cargar("p2", "cargo", "ES-ANA", 60) is Resultado.SIN_SALDO
    assert banco.cargar("p3", "cargo", "ES-NADIE", 1) is Resultado.NO_EXISTE
    assert banco.abonar("p3", "abono", "MAL-BEA", 1) is Resultado.NO_EXISTE   # 400: definitivo, no DUDA
    assert banco.abonar("p1", "abono", "ES-BEA", 60) is Resultado.HECHO
    falso.caido = True
    assert banco.cargar("p4", "cargo", "ES-ANA", 1) is Resultado.DUDA
    falso.caido = False
    assert banco.cargar("p1", "cargo", "ES-ANA", 60) is Resultado.HECHO   # misma clave: no cobra otra vez
    assert falso.saldos == {"ES-ANA": 40, "ES-BEA": 60}
    assert falso.llamadas[0][3] == "p1:cargo"
    assert banco.cargar("p1", "cargo", "ES-ANA", 59) is Resultado.CONFLICTO   # misma clave, otro cuerpo
    assert falso.saldos == {"ES-ANA": 40, "ES-BEA": 60}

    monkeypatch.setattr(cliente, "llamar", lambda *args, **kwargs: httpx.Response(409, json={"error": "sin_cargo_previo"}))
    assert banco.abonar("p5", "abono", "ES-BEA", 1) is Resultado.DUDA

    monkeypatch.setattr(cliente, "llamar", lambda *a, **k: httpx.Response(501))
    assert banco.abonar("p5", "abono", "ES-BEA", 1) is Resultado.DUDA

    def abierto(*a, **k):
        raise cliente.CircuitoAbierto()
    monkeypatch.setattr(cliente, "llamar", abierto)
    assert banco.cargar("p6", "cargo", "ES-ANA", 1) is Resultado.DUDA

    # 404/400 sin el cuerpo de error del contrato: ruta inexistente o proxy, no la cuenta -> DUDA, nunca compensar
    monkeypatch.setattr(cliente, "llamar", lambda *args, **kwargs: httpx.Response(404, json={"detail": "Not Found"}))
    assert banco.abonar("p7", "abono", "ES-BEA", 1) is Resultado.DUDA
    monkeypatch.setattr(cliente, "llamar", lambda *args, **kwargs: httpx.Response(400, text="<html>400 Bad Request</html>"))
    assert banco.abonar("p7", "abono", "ES-BEA", 1) is Resultado.DUDA


def test_clave_reutilizada_tras_restaurar_no_rechaza(falso):
    """D8: el Banco ya cobró {id}:cargo con otro cuerpo (antes de restaurar) -> 409 clave_reutilizada -> CONFLICTO:
    sigue pendiente con el motivo a la vista, nunca rechazado y nunca se cobra otra vez."""
    pid = nuevo_pago(1_000)
    banco.cargar(pid, "cargo", "ES-ANA", 999)       # el cargo del cuerpo antiguo, que la copia no recuerda
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"], pago["intentos"]) == ("pendiente", "cargo", 1)
    assert "clave_reutilizada" in pago["motivo"]
    assert movimientos(pid) == [] and falso.saldos["ES-ANA"] == 9_001


def test_aplazar_con_muchos_intentos(falso):
    """Tras muchos fallos el backoff sigue limitado a 60 s (x1.5), sin OverflowError."""
    pid = nuevo_pago()
    with db.transaccion() as conexion:
        conexion.execute("UPDATE pagos SET intentos = 2000 WHERE id = ?", (pid,))
    falso.caido = True
    avanzar(pid)
    pago = fila(pid)
    assert pago["intentos"] == 2001 and pago["proximo"] <= time.time() + 90 and pago["lease_dueno"] is None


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


@pytest.mark.parametrize("cobrador", ["ES-NADIE", "MAL-BEA"])   # 404 y 400
def test_abono_imposible_compensa(falso, cobrador):
    """abono 404 o 400 -> compensa -> rechazado; el pagador recupera el dinero; total sin cambios."""
    total = falso.total()
    pid = nuevo_pago(1_000, cobrador=cobrador)
    avanzar(pid)                                    # cargo 201
    avanzar(pid)                                    # abono 404 / 400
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


def pago_completado_y_reembolso_pedido(importe=1_000):
    """Un pago completado al que la API (POST .../reembolso) acaba de poner paso = reembolso_cargo."""
    pid = nuevo_pago(importe)
    avanzar(pid)                                    # cargo
    avanzar(pid)                                    # abono -> completado
    with db.transaccion() as conexion:
        conexion.execute("UPDATE pagos SET paso = 'reembolso_cargo' WHERE id = ?", (pid,))
    return pid


def test_reembolso_completo(falso):
    """completado + paso reembolso_cargo -> reembolsado; cobrador -X, pagador +X."""
    total = falso.total()
    pid = pago_completado_y_reembolso_pedido(1_000)
    assert falso.saldos == {"ES-ANA": 9_000, "ES-BEA": 1_000}

    avanzar(pid)                                    # reembolso_cargo: se le quita al cobrador
    assert (fila(pid)["estado"], fila(pid)["paso"]) == ("completado", "reembolso_abono")
    avanzar(pid)                                    # reembolso_abono: se le devuelve al pagador
    pago = fila(pid)
    assert (pago["estado"], pago["paso"], pago["motivo"]) == ("reembolsado", "fin", None)
    assert movimientos(pid) == ["abono", "cargo", "reembolso_abono", "reembolso_cargo"]
    assert falso.saldos == {"ES-ANA": 10_000, "ES-BEA": 0}
    assert falso.total() == total


def test_reembolso_sin_saldo_vuelve_a_completado(falso):
    """El cobrador ya no tiene el dinero -> el reembolso falla, el pago sigue completado y no se mueve nada.
    El motivo es lo que hace que la API responda 409 reembolso_ya_intentado después (DESIGN.md, D13)."""
    pid = pago_completado_y_reembolso_pedido(1_000)
    falso.saldos["ES-BEA"] = 0                      # el cobrador se gastó el dinero
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("completado", "fin")
    assert pago["motivo"] == "Reembolso fallido: el cobrador no tiene saldo"
    assert movimientos(pid) == ["abono", "cargo"]
    assert falso.saldos["ES-ANA"] == 9_000


def test_reembolso_cuenta_cobrador_no_existe_vuelve_a_completado(falso):
    """La cuenta del cobrador ya no existe -> igual que sin saldo: falla una vez y no se queda reintentando."""
    pid = pago_completado_y_reembolso_pedido(1_000)
    del falso.saldos["ES-BEA"]
    avanzar(pid)
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("completado", "fin")
    assert pago["motivo"] == "Reembolso fallido: el Banco rechaza el cargo al cobrador (la cuenta no existe o los datos no son válidos)"
    assert movimientos(pid) == ["abono", "cargo"]


def test_reembolso_cuenta_pagador_no_existe_devuelve_al_cobrador(falso):
    """Ya se le cobró al cobrador y la cuenta del pagador desaparece -> no reintentar para siempre:
    compensa devuelve el importe al cobrador y el pago vuelve a completado con motivo (DESIGN.md, D13)."""
    total = falso.total()
    pid = pago_completado_y_reembolso_pedido(1_000)
    avanzar(pid)                                    # reembolso_cargo: se le quita al cobrador
    assert falso.saldos["ES-BEA"] == 0
    del falso.saldos["ES-ANA"]                      # la cuenta del pagador ya no existe (tenía 9_000)
    avanzar(pid)                                    # reembolso_abono: 404
    assert (fila(pid)["estado"], fila(pid)["paso"]) == ("completado", "compensa")
    falso.falla_despues_de_aplicar = True
    avanzar(pid)                                    # compensa: el Banco lo hace pero la respuesta se pierde
    assert (fila(pid)["paso"], falso.saldos["ES-BEA"]) == ("compensa", 1_000)
    falso.falla_despues_de_aplicar = False
    avanzar(pid)                                    # misma clave: el Banco repite su 201 sin abonar otra vez
    pago = fila(pid)
    assert (pago["estado"], pago["paso"]) == ("completado", "fin")
    assert pago["motivo"] == "Reembolso fallido: el Banco rechaza el abono al pagador; importe devuelto al cobrador"
    assert movimientos(pid) == ["abono", "cargo", "compensa", "reembolso_cargo"]
    assert falso.saldos == {"ES-BEA": 1_000}
    assert falso.total() == total - 9_000           # solo falta lo que había en la cuenta borrada


def reclamar_todo(dueno):
    """Llamar a reclamar_lote() hasta que no quede nada libre. La base es compartida con otras
    pruebas, así que puede devolver pagos ajenos: cada prueba mira solo los suyos."""
    reclamados = []
    while lote := motor.reclamar_lote(dueno):
        reclamados += lote
    return reclamados


def test_lease_dos_workers_no_cogen_el_mismo(falso):
    """Cuatro workers reclaman a la vez (hilos de verdad) y ningún pago acaba en dos de ellos (S5/S6)."""
    mios = {nuevo_pago() for _ in range(30)}
    por_worker = {}
    salida = threading.Barrier(4)   # los cuatro empiezan a la vez, para que choquen de verdad

    def worker(nombre):
        salida.wait()
        por_worker[nombre] = reclamar_todo(nombre)

    hilos = [threading.Thread(target=worker, args=(f"w{numero}",)) for numero in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert len(por_worker) == 4, "algún worker falló (su excepción sale arriba, en el aviso de pytest)"
    todos = [pago_id for reclamados in por_worker.values() for pago_id in reclamados]
    assert len(todos) == len(set(todos)), "un pago reclamado por dos workers"
    assert mios <= set(todos), "algún pago se quedó sin reclamar"
    for nombre, reclamados in por_worker.items():
        for pago_id in mios & set(reclamados):
            assert fila(pago_id)["lease_dueno"] == nombre


def test_lease_caducado_lo_recoge_otro(falso):
    """Un worker muere con un lease -> pasados LEASE_SEGUNDOS otro lo reclama."""
    pid = nuevo_pago()
    assert pid in reclamar_todo("w1")    # w1 lo reclama y muere sin terminarlo
    assert time.time() < fila(pid)["lease_hasta"] <= time.time() + 30   # caduca pronto: el pago no se queda colgado
    assert pid not in reclamar_todo("w2")   # su lease aún vale

    with db.transaccion() as conexion:   # pasa el tiempo: el lease caduca sin esperar de verdad
        conexion.execute("UPDATE pagos SET lease_hasta = ? WHERE id = ?", (time.time() - 1, pid))
    assert pid in reclamar_todo("w2")
    assert fila(pid)["lease_dueno"] == "w2"


# Corre en otro proceso con su propia base: un hilo del worker arrancado aquí seguiría vivo tras la
# prueba y cogería los pagos de las demás.
WORKER_DE_VERDAD = f"""
import importlib, time, uuid
from app.comun import cliente, db
motor = importlib.import_module("{PAQUETE}.saga.motor")
falsos = importlib.import_module("{PAQUETE}.pruebas.falsos")
modelo = importlib.import_module("{PAQUETE}.core.modelo")
db.crear_esquema(modelo.ESQUEMA)
banco_falso = falsos.BancoFalso({{"ES-ANA": 10_000, "ES-BEA": 0}})
cliente.llamar = banco_falso
with db.transaccion() as conexion:
    for _ in range(25):
        conexion.execute("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto)"
                         " VALUES (?, 'servicio-prueba', 'ES-ANA', 'ES-BEA', 100, 'test')", (uuid.uuid4().hex,))
motor.arrancar_worker()
motor.arrancar_worker()                     # dos workers, como en dos procesos
limite = time.time() + 20
while time.time() < limite:
    with db.lectura() as conexion:
        if conexion.execute("SELECT COUNT(*) FROM pagos WHERE paso != 'fin'").fetchone()[0] == 0:
            break
    time.sleep(0.2)
with db.lectura() as conexion:
    assert conexion.execute("SELECT COUNT(*) FROM pagos WHERE estado = 'completado'").fetchone()[0] == 25
    assert conexion.execute("SELECT COUNT(*) FROM pagos_movimientos").fetchone()[0] == 50   # un cargo y un abono cada uno
assert banco_falso.saldos == {{"ES-ANA": 7_500, "ES-BEA": 2_500}}, banco_falso.saldos   # nada cobrado dos veces
"""


def test_worker_completa_los_pagos():
    """arrancar_worker() de verdad: dos hilos completan 25 pagos, cada uno cobrado y abonado una sola vez."""
    entorno = os.environ | {"DB_RUTA": os.path.join(tempfile.mkdtemp(), "e03.db"), "SERVICIO": "pagos",
                            "URL_NOTIFICACIONES": ""}
    resultado = subprocess.run([sys.executable, "-c", WORKER_DE_VERDAD], env=entorno, capture_output=True, text=True, timeout=60)
    assert resultado.returncode == 0, resultado.stderr[-2000:]


def test_eventos_en_el_outbox(falso, monkeypatch):
    """Cada estado final nuevo deja UN evento para notificaciones en el outbox (S8). Un reembolso fallido
    (completado -> completado) no avisa: no ha cambiado nada."""
    monkeypatch.setenv("URL_NOTIFICACIONES", "http://notificaciones.prueba")
    try:   # el finally borra los eventos aunque algo falle a medias
        completado = nuevo_pago(1_000)
        avanzar(completado)
        avanzar(completado)
        rechazado = nuevo_pago(50_000)                  # más de lo que tiene ES-ANA
        avanzar(rechazado)
        reembolsado = pago_completado_y_reembolso_pedido(1_000)
        avanzar(reembolsado)
        avanzar(reembolsado)
        reembolso_fallido = pago_completado_y_reembolso_pedido(1_000)
        falso.saldos["ES-BEA"] = 0
        avanzar(reembolso_fallido)
        reembolso_devuelto = pago_completado_y_reembolso_pedido(1_000)
        avanzar(reembolso_devuelto)                     # reembolso_cargo
        del falso.saldos["ES-ANA"]
        avanzar(reembolso_devuelto)                     # reembolso_abono: 404
        avanzar(reembolso_devuelto)                     # compensa al cobrador
        assert (fila(reembolso_devuelto)["estado"], fila(reembolso_devuelto)["paso"]) == ("completado", "fin")

        with db.lectura() as conexion:
            filas = conexion.execute("SELECT destino, tipo, cuerpo FROM outbox WHERE tipo LIKE 'pago.%' ORDER BY rowid").fetchall()
        por_pago = {}
        for evento in filas:
            cuerpo = json.loads(evento["cuerpo"])
            assert evento["destino"] == "notificaciones" and cuerpo["origen"] == config.SERVICIO
            por_pago.setdefault(cuerpo["datos"]["id"], []).append(evento["tipo"])

        assert por_pago[completado] == ["pago.completado"]
        assert por_pago[rechazado] == ["pago.rechazado"]
        assert por_pago[reembolsado] == ["pago.completado", "pago.reembolsado"]
        assert por_pago[reembolso_fallido] == ["pago.completado"]
        assert por_pago[reembolso_devuelto] == ["pago.completado"]
        datos = next(json.loads(evento["cuerpo"])["datos"] for evento in filas if evento["tipo"] == "pago.rechazado")
        assert datos == {"id": rechazado, "estado": "rechazado", "pagador_iban": "ES-ANA", "cobrador_iban": "ES-BEA",
                         "importe_cent": 50_000, "concepto": "test", "motivo": "Saldo insuficiente"}
    finally:   # que el hilo del outbox no se los lleve luego al Notificaciones de verdad
        with db.transaccion() as conexion:
            conexion.execute("DELETE FROM outbox WHERE tipo LIKE 'pago.%'")

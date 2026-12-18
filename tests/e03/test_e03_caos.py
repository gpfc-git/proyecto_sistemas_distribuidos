"""E03 · Nuestro propio test de caos (hito R5), corre en CI. RESPONSABLE: Pablo.

Muchos pagos + el Banco falso fallando al azar (caído, caído solo en cargos o abonos, aplicado-pero-perdido)
mientras la saga avanza, y reembolsos pedidos a mitad. Al final se deben cumplir los invariantes del profesor.
El azar lleva semilla fija: si falla, falla siempre igual y se puede repetir en local.
"""
import importlib
import random
import uuid

from app.comun import cliente, db

PAQUETE = "app.src.03-Pasarela-de-pagos"
motor = importlib.import_module(f"{PAQUETE}.saga.motor")
falsos = importlib.import_module(f"{PAQUETE}.pruebas.falsos")
modelo = importlib.import_module(f"{PAQUETE}.core.modelo")

SEMILLA = 2026
PAGOS = 200
RONDAS = 60
PASOS_POR_RONDA = 50
CUENTAS = [f"CAOS-{numero:02d}" for numero in range(20)]   # IBAN propios: los pagos de otras pruebas no los tocan

# Qué cuenta mueve cada paso del Banco y en qué sentido.
EFECTO = {
    "cargo": ("pagador_iban", -1),
    "abono": ("cobrador_iban", +1),
    "compensa": ("pagador_iban", +1),
    "reembolso_cargo": ("cobrador_iban", -1),
    "reembolso_abono": ("pagador_iban", +1),
}

# Los movimientos que debe tener cada pago según cómo acaba.
MOVIMIENTOS_ESPERADOS = {
    "completado": [{"cargo", "abono"}, {"cargo", "abono", "reembolso_cargo", "compensa"}],   # o reembolso devuelto
    "rechazado": [set(), {"cargo", "compensa"}],          # sin cargo, o con el cargo devuelto
    "reembolsado": [{"cargo", "abono", "reembolso_cargo", "reembolso_abono"}],
}


def dar_pasos(cantidad):
    """Lo que hace el worker, a mano: reclamar un pago y avanzarlo."""
    for _ in range(cantidad):
        for pago_id in motor.reclamar_lote("caos"):
            motor.avanzar(pago_id, "caos")


def test_caos_el_dinero_cuadra(monkeypatch):
    """N pagos con importes aleatorios y los interruptores de BancoFalso cambiando durante la ejecución. Comprobar:
      - falso.total() sin cambios (ni se crea ni se pierde dinero)
      - todo completado tiene exactamente un cargo y un abono del mismo importe
      - ningún rechazado deja un cargo sin compensar
      - ninguna Idempotency-Key movió dinero dos veces
      - nada atascado: todo pago llega a paso 'fin' cuando vuelve el Banco
    """
    azar = random.Random(SEMILLA)
    monkeypatch.setenv("URL_NOTIFICACIONES", "")   # sin eventos: nunca se avisa al Notificaciones de verdad
    db.crear_esquema(modelo.ESQUEMA)
    bajas = [f"CAOS-BAJA-{numero:02d}" for numero in range(10)]   # una por pago: se cierra al pedir su reembolso
    saldos_iniciales = {cuenta: azar.randint(0, 20_000) for cuenta in CUENTAS + bajas}
    banco_falso = falsos.BancoFalso(saldos_iniciales)
    monkeypatch.setattr(cliente, "llamar", banco_falso)
    total_inicial = banco_falso.total()

    mios = []
    with db.transaccion() as conexion:
        for _ in range(PAGOS):
            pagador = bajas.pop() if bajas and azar.random() < 0.05 else azar.choice(CUENTAS)
            imposible = azar.choice(["CAOS-NADIE", "MAL-CAOS"])   # el Banco responde 404 o 400
            cobrador = imposible if azar.random() < 0.05 else azar.choice(CUENTAS)   # 5 %: obliga a compensar
            pago_id = uuid.uuid4().hex
            conexion.execute("INSERT INTO pagos (id, creador, pagador_iban, cobrador_iban, importe_cent, concepto)"
                             " VALUES (?, 'servicio-caos', ?, ?, ?, 'caos')", (pago_id, pagador, cobrador, azar.randint(1, 3_000)))
            mios.append(pago_id)
    marcas = ",".join("?" * len(mios))

    reembolsos_pedidos = set()
    cerradas = {}   # iban -> saldo que tenía al cerrarse
    for _ in range(RONDAS):
        banco_falso.caido = azar.random() < 0.3
        banco_falso.caido_en = {ruta for ruta in ("/v1/cargos", "/v1/abonos") if azar.random() < 0.3}
        banco_falso.falla_despues_de_aplicar = azar.random() < 0.3
        with db.transaccion() as conexion:
            conexion.execute(f"UPDATE pagos SET proximo = 0 WHERE id IN ({marcas})", mios)   # el tiempo pasa: se acaba el backoff
            completados = conexion.execute(f"SELECT id, pagador_iban FROM pagos WHERE id IN ({marcas}) AND estado = 'completado'"
                                           " AND paso = 'fin' AND motivo IS NULL", mios).fetchall()
            for fila in completados:   # lo que haría POST /v1/pagos/{id}/reembolso, a un 10 % (siempre a las bajas)
                baja = fila["pagador_iban"].startswith("CAOS-BAJA")
                if fila["id"] not in reembolsos_pedidos and (baja or azar.random() < 0.1):
                    conexion.execute("UPDATE pagos SET paso = 'reembolso_cargo' WHERE id = ?", (fila["id"],))
                    reembolsos_pedidos.add(fila["id"])
                    if baja:   # la cuenta del pagador desaparece: reembolso_abono recibirá un 404
                        cerradas[fila["pagador_iban"]] = banco_falso.saldos.pop(fila["pagador_iban"])
        dar_pasos(PASOS_POR_RONDA)

    # Vuelve el Banco: todo tiene que terminar.
    banco_falso.caido, banco_falso.caido_en, banco_falso.falla_despues_de_aplicar = False, set(), False
    for _ in range(100):
        with db.transaccion() as conexion:
            conexion.execute(f"UPDATE pagos SET proximo = 0 WHERE id IN ({marcas})", mios)
            sin_terminar = conexion.execute(f"SELECT COUNT(*) FROM pagos WHERE id IN ({marcas}) AND paso != 'fin'", mios).fetchone()[0]
        if sin_terminar == 0:
            break
        dar_pasos(PASOS_POR_RONDA)

    with db.lectura() as conexion:
        pagos = {fila["id"]: dict(fila) for fila in conexion.execute(f"SELECT * FROM pagos WHERE id IN ({marcas})", mios)}
        movimientos = conexion.execute(f"SELECT * FROM pagos_movimientos WHERE pago_id IN ({marcas})", mios).fetchall()

    pista = f"semilla {SEMILLA}"
    assert all(pago["paso"] == "fin" for pago in pagos.values()), f"pagos atascados ({pista})"
    assert banco_falso.total() + sum(cerradas.values()) == total_inicial, f"se ha creado o perdido dinero ({pista})"

    # Rondas 1 y 2 del profesor, pago a pago: cada estado final con sus movimientos, todos por el importe del pago.
    por_pago = {pago_id: {} for pago_id in pagos}
    for movimiento in movimientos:
        por_pago[movimiento["pago_id"]][movimiento["paso"]] = movimiento["importe_cent"]
    for pago_id, pago in pagos.items():
        pasos = por_pago[pago_id]
        assert set(pasos) in MOVIMIENTOS_ESPERADOS[pago["estado"]], f"{pago['estado']} con {sorted(pasos)} ({pista})"
        assert all(importe == pago["importe_cent"] for importe in pasos.values()), f"importe distinto ({pista})"

    # Ninguna clave movió dinero dos veces: el Banco tiene justo lo que dicen nuestros movimientos.
    esperado = dict(saldos_iniciales)
    for movimiento in movimientos:
        campo, signo = EFECTO[movimiento["paso"]]
        if movimiento["paso"] == "compensa" and pagos[movimiento["pago_id"]]["estado"] == "completado":
            campo = "cobrador_iban"   # compensa de un reembolso: vuelve al cobrador
        esperado[pagos[movimiento["pago_id"]][campo]] += signo * movimiento["importe_cent"]
    assert banco_falso.saldos | cerradas == esperado, f"el Banco no cuadra con nuestros movimientos ({pista})"

    # Que el caos haya llegado a todas partes (si no, la prueba no demuestra nada).
    estados = {pago["estado"] for pago in pagos.values()}
    assert {"completado", "rechazado", "reembolsado"} <= estados, f"faltan estados: {estados} ({pista})"
    assert any(pasos.keys() >= {"compensa"} for pasos in por_pago.values()), f"ninguna compensación ({pista})"
    assert any(pagos[pago_id]["estado"] == "completado" and "compensa" in pasos for pago_id, pasos in por_pago.items()), \
        f"ningún reembolso devuelto al cobrador ({pista})"

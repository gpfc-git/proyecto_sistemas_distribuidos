"""E03 · API: POST/GET /v1/pagos, reembolso, auditoría, analítica. RESPONSABLE: Gonzalo.

Cada test es una especificación: quitar su skip en el mismo PR que lo implementa.
Ayudas: cab(sub, rol, **headers) de tests/conftest.py y crear_cliente() de pruebas/apoyo.py.
"""
import importlib
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.comun.db import lectura, transaccion
from tests.conftest import cab, token

apoyo = importlib.import_module("app.src.03-Pasarela-de-pagos.pruebas.apoyo")
informes = importlib.import_module("app.src.03-Pasarela-de-pagos.api.informes")

PAGO = {"pagador_iban": "ES-ANA", "cobrador_iban": "ES-HACIENDA", "importe_cent": 1500, "concepto": "IRPF 2026"}


@pytest.fixture(scope="module")
def cli():
    with apoyo.crear_cliente() as c:
        yield c


def crear(cli, cuerpo, sub, rol="servicio", clave=None):
    """POST /v1/pagos con una clave nueva salvo que se pase una. Un sub por test: el límite 429 es por sub."""
    return cli.post("/v1/pagos", json=cuerpo, headers=cab(sub, rol, **{"Idempotency-Key": clave or uuid.uuid4().hex}))


def test_crear_pago_201_pendiente(cli):
    """Rol servicio + Idempotency-Key -> 201 {id, estado: 'pendiente'}."""
    r = crear(cli, PAGO, "servicio-g1-a")
    assert r.status_code == 201
    assert r.json()["estado"] == "pendiente" and len(r.json()["id"]) == 12
    with lectura() as c:
        f = c.execute("SELECT * FROM pagos WHERE id=?", (r.json()["id"],)).fetchone()
    assert f["creador"] == "servicio-g1-a" and f["paso"] == "cargo" and f["importe_cent"] == 1500


def test_crear_pago_misma_clave_mismo_pago(cli):
    """Misma clave + mismo cuerpo -> mismo id, sin segunda fila. Misma clave + otro cuerpo -> 409. Sin clave -> 400."""
    clave = uuid.uuid4().hex
    r1 = crear(cli, PAGO, "servicio-g1-b", clave=clave)
    r2 = crear(cli, PAGO, "servicio-g1-b", clave=clave)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"] and r2.headers.get("Idempotent-Replayed") == "true"
    with lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM pagos WHERE creador='servicio-g1-b'").fetchone()[0] == 1
    assert crear(cli, PAGO | {"importe_cent": 1}, "servicio-g1-b", clave=clave).status_code == 409
    sin_clave = cli.post("/v1/pagos", json=PAGO, headers=cab("servicio-g1-b", "servicio"))
    assert sin_clave.status_code == 400 and sin_clave.json()["error"] == "falta_idempotency_key"


def test_crear_pago_validacion_400(cli):
    """Importe negativo, > 100_000_000, campo que falta, campo de más, JSON roto -> 400."""
    sub = "servicio-g1-c"
    malos = [PAGO | {"importe_cent": -1}, PAGO | {"importe_cent": 100_000_001}, PAGO | {"importe_cent": "15"},
             {k: v for k, v in PAGO.items() if k != "concepto"}, PAGO | {"extra": 1},
             PAGO | {"cobrador_iban": PAGO["pagador_iban"]}]
    for cuerpo in malos:
        assert crear(cli, cuerpo, sub).status_code == 400, cuerpo
    roto = cli.post("/v1/pagos", content=b"{roto",
                    headers=cab(sub, "servicio", **{"Idempotency-Key": uuid.uuid4().hex, "Content-Type": "application/json"}))
    assert roto.status_code == 400
    assert crear(cli, PAGO | {"importe_cent": 0}, sub).status_code == 201   # el contrato permite minimum: 0


def test_crear_pago_mismo_iban_no_gasta_la_clave(cli):
    """D12: el 400 por mismo IBAN no se guarda con la clave; corregir el cuerpo y reintentar con ella da 201."""
    clave = uuid.uuid4().hex
    r1 = crear(cli, PAGO | {"cobrador_iban": PAGO["pagador_iban"]}, "servicio-g1-e", clave=clave)
    assert r1.status_code == 400 and r1.json()["error"] == "mismo_iban"
    assert crear(cli, PAGO, "servicio-g1-e", clave=clave).status_code == 201


def test_crear_pago_misma_clave_a_la_vez_un_solo_pago(cli):
    """Hito 3 (S5, S6): 10 peticiones simultáneas con la misma clave -> un solo pago, el mismo id para todas."""
    clave, n = uuid.uuid4().hex, 10
    salida = threading.Barrier(n)

    def una(_):
        salida.wait()                     # todas salen a la vez
        return crear(cli, PAGO, "servicio-g1-f", clave=clave)

    with ThreadPoolExecutor(n) as hilos:
        respuestas = list(hilos.map(una, range(n)))
    assert {r.status_code for r in respuestas} == {201}
    assert len({r.json()["id"] for r in respuestas}) == 1
    with lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM pagos WHERE creador='servicio-g1-f'").fetchone()[0] == 1


def test_crear_pago_solo_rol_servicio(cli):
    """Ciudadano -> 403. Sin token / caducado -> 401."""
    assert crear(cli, PAGO, "ana", rol="ciudadano").status_code == 403
    clave = {"Idempotency-Key": uuid.uuid4().hex}
    for auth in ({}, {"Authorization": f"Bearer {token('servicio-g1-d', 'servicio', exp=-10)}"},
                 {"Authorization": "Bearer basura"}):
        assert cli.post("/v1/pagos", json=PAGO, headers=clave | auth).status_code == 401, auth
    # Primero quién eres: sin token y con cuerpo malo -> 401, no 400 con detalles del cuerpo.
    assert cli.post("/v1/pagos", json={"x": 1}, headers=clave).status_code == 401


def test_crear_pago_clave_max_100(cli):
    """El contrato limita Idempotency-Key a 100 caracteres."""
    assert crear(cli, PAGO, "servicio-g1-g", clave="k" * 101).status_code == 400
    assert crear(cli, PAGO, "servicio-g1-g", clave="k" * 100).status_code == 201


def test_crear_pago_tras_restaurar_mismo_id(cli):
    """D8: si se pierde la base de datos (pago e idempotencia), el reintento del cliente recrea el mismo id,
    así las claves del Banco coinciden y no se cobra dos veces."""
    clave = uuid.uuid4().hex
    pid = crear(cli, PAGO, "servicio-g1-h", clave=clave).json()["id"]
    with transaccion() as c:                 # simula restaurar una copia anterior a este pago
        c.execute("DELETE FROM pagos WHERE id=?", (pid,))
        c.execute("DELETE FROM idempotencia WHERE sub=? AND clave=?", ("servicio-g1-h", clave))
    r = crear(cli, PAGO, "servicio-g1-h", clave=clave)
    assert r.status_code == 201 and "Idempotent-Replayed" not in r.headers and r.json()["id"] == pid
    assert crear(cli, PAGO, "servicio-g1-i", clave=clave).json()["id"] != pid   # otro sub, otro pago


def test_leer_pago_creador_e_inspector(cli):
    """Creador e inspector -> 200; otro servicio -> 403; id desconocido -> 404. Sin columnas internas."""
    pid = crear(cli, PAGO, "servicio-g2-a").json()["id"]
    r = cli.get(f"/v1/pagos/{pid}", headers=cab("servicio-g2-a", "servicio"))
    assert r.status_code == 200 and r.json()["estado"] == "pendiente"
    assert set(r.json()) == {"id", "estado", "pagador_iban", "cobrador_iban", "importe_cent", "concepto",
                             "motivo", "creado", "actualizado"}          # ni paso, ni lease_*, ni creador
    assert cli.get(f"/v1/pagos/{pid}", headers=cab("inspector-g2", "inspector")).status_code == 200
    assert cli.get(f"/v1/pagos/{pid}", headers=cab("servicio-g2-b", "servicio")).status_code == 403
    assert cli.get(f"/v1/pagos/{pid}", headers=cab("ana-g2", "ciudadano")).status_code == 403
    assert cli.get("/v1/pagos/noexiste", headers=cab("servicio-g2-a", "servicio")).status_code == 404
    assert cli.get(f"/v1/pagos/{pid}").status_code == 401


def poner(pid, **columnas):
    """Mueve el pago a mano, como lo haría la saga."""
    with transaccion() as c:
        c.execute(f"UPDATE pagos SET {', '.join(f'{k}=?' for k in columnas)} WHERE id=?", (*columnas.values(), pid))


def reembolso(cli, pid, sub, rol="servicio", clave=None, cuerpo=b"{}"):
    return cli.post(f"/v1/pagos/{pid}/reembolso", content=cuerpo, headers={"Content-Type": "application/json"} | cab(sub, rol, **{"Idempotency-Key": clave or uuid.uuid4().hex}))


def test_reembolso_solo_completado(cli):
    """pendiente/rechazado -> 409. completado -> 201 y paso pasa a reembolso_cargo. Repetido -> misma respuesta."""
    sub, clave = "servicio-g3-a", uuid.uuid4().hex
    pid = crear(cli, PAGO, sub).json()["id"]

    r = reembolso(cli, pid, sub, clave=clave)                     # aún pendiente: 409 que no se guarda (D13)
    assert r.status_code == 409 and r.json()["error"] == "aun_en_curso"
    poner(pid, estado="completado", paso="fin")
    r = reembolso(cli, pid, sub, clave=clave)                     # misma clave, ya completado -> 201
    assert r.status_code == 201 and r.json() == {"id": pid, "estado": "completado"}
    with lectura() as c:
        f = c.execute("SELECT paso, proximo FROM pagos WHERE id=?", (pid,)).fetchone()
    assert (f["paso"], f["proximo"]) == ("reembolso_cargo", 0)

    r = reembolso(cli, pid, sub, clave=clave)                     # reintento durante el reembolso: misma respuesta
    assert r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true"
    assert reembolso(cli, pid, sub).json()["error"] == "no_reembolsable"   # otra clave: ya en marcha
    poner(pid, estado="reembolsado", paso="fin")
    assert reembolso(cli, pid, sub, clave=clave).status_code == 201       # y también al terminar
    assert reembolso(cli, pid, sub).status_code == 409

    rechazado = crear(cli, PAGO, sub).json()["id"]
    poner(rechazado, estado="rechazado", paso="fin", motivo="Saldo insuficiente")
    assert reembolso(cli, rechazado, sub).json()["error"] == "no_reembolsable"

    fallido = crear(cli, PAGO, sub).json()["id"]                  # D13: un solo intento de reembolso
    poner(fallido, estado="completado", paso="fin", motivo="Reembolso fallido: el cobrador no tiene saldo")
    r = reembolso(cli, fallido, sub)
    assert r.status_code == 409 and r.json()["error"] == "reembolso_ya_intentado"


def test_reembolso_solo_creador(cli):
    """Otro servicio -> 403. También ciudadano 403, id desconocido 404, sin clave 400, sin token 401."""
    pid = crear(cli, PAGO, "servicio-g3-b").json()["id"]
    poner(pid, estado="completado", paso="fin")
    assert reembolso(cli, pid, "servicio-g3-c").status_code == 403
    assert reembolso(cli, pid, "ana-g3", rol="ciudadano").status_code == 403
    assert reembolso(cli, "noexiste", "servicio-g3-b").status_code == 404
    assert cli.post(f"/v1/pagos/{pid}/reembolso", json={}, headers=cab("servicio-g3-b", "servicio")).status_code == 400
    assert cli.post(f"/v1/pagos/{pid}/reembolso", json={}, headers={"Idempotency-Key": "k"}).status_code == 401
    assert reembolso(cli, pid, "servicio-g3-b").status_code == 201   # nada de lo anterior lo tocó


def test_reembolso_el_cuerpo_cuenta_para_la_clave(cli):
    """Contrato: el cuerpo es un objeto obligatorio; misma clave con otro cuerpo -> 409."""
    sub, clave = "servicio-g3-e", uuid.uuid4().hex
    pid = crear(cli, PAGO, sub).json()["id"]
    poner(pid, estado="completado", paso="fin")
    for malo in (b"", b"null", b"[]", b'"x"', b"{roto"):
        assert reembolso(cli, pid, sub, clave=clave, cuerpo=malo).status_code == 400, malo   # y no gasta la clave

    assert reembolso(cli, pid, sub, clave=clave, cuerpo=b'{"motivo": "a", "nota": 1}').status_code == 201
    r = reembolso(cli, pid, sub, clave=clave, cuerpo=b'{"nota":1,"motivo":"a"}')             # el mismo objeto
    assert r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true"
    for otro in (b"{}", b'{"motivo": "b", "nota": 1}', b'{"motivo": "\\ud800"}'):            # \ud800 suelto: no es UTF-8
        r = reembolso(cli, pid, sub, clave=clave, cuerpo=otro)
        assert r.status_code == 409 and r.json()["error"] == "clave_reutilizada", otro


def test_reembolso_a_la_vez_uno_solo(cli):
    """D13: 10 reembolsos simultáneos con claves distintas -> un solo 201; el resto, 409 no_reembolsable."""
    sub, n = "servicio-g3-d", 10
    pid = crear(cli, PAGO, sub).json()["id"]
    poner(pid, estado="completado", paso="fin")
    salida = threading.Barrier(n)

    def uno(_):
        salida.wait()                     # todos salen a la vez
        return reembolso(cli, pid, sub)

    with ThreadPoolExecutor(n) as hilos:
        respuestas = list(hilos.map(uno, range(n)))
    assert sorted(r.status_code for r in respuestas) == [201] + [409] * (n - 1)
    assert {r.json()["error"] for r in respuestas if r.status_code == 409} == {"no_reembolsable"}


def test_auditoria_regla_1_mismo_importe(cli):
    """Regla 1: un completado con cargo y abono, pero uno de ellos de otro importe, también cuenta como roto."""
    def rotos():
        with lectura() as c:
            return informes.auditoria(c)["completados_sin_cargo_o_abono"]

    antes = rotos()
    for cargo, abono in ((1500, 1499), (1499, 1500)):     # el abono mal, y luego el cargo mal
        pid = crear(cli, PAGO, "servicio-g4-b").json()["id"]
        poner(pid, estado="completado", paso="fin")
        with transaccion() as c:
            c.executemany("INSERT INTO pagos_movimientos (pago_id, paso, importe_cent) VALUES (?,?,?)",
                          [(pid, "cargo", cargo), (pid, "abono", abono)])
    assert rotos() == antes + 2


def test_auditoria_campos_de_la_ficha(cli):
    """El inspector recibe completados, rechazados, importe_completado_cent, pendientes (números reales),
    y los contadores de las reglas de integridad cuentan exactamente los pagos que las rompen."""
    def foto():
        with lectura() as c:
            return informes.auditoria(c)

    def pago(estado, paso="fin", movimientos=(), importe=1500, intentos=0):
        pid = crear(cli, PAGO | {"importe_cent": importe}, "servicio-g4-a").json()["id"]
        poner(pid, estado=estado, paso=paso, intentos=intentos)
        with transaccion() as c:
            for m in movimientos:
                c.execute("INSERT INTO pagos_movimientos (pago_id, paso, importe_cent) VALUES (?,?,?)", (pid, m, importe))
        return pid

    antes = foto()
    pago("completado", movimientos=("cargo", "abono"), importe=700)
    pago("completado", movimientos=("cargo",), importe=300)                 # rompe la regla 1: sin abono
    pago("rechazado")                                                       # sin cargo: bien
    pago("rechazado", movimientos=("cargo", "compensa"))                    # compensado: bien
    pago("rechazado", movimientos=("cargo",))                               # rompe la regla 2
    pago("reembolsado", movimientos=("cargo", "abono", "reembolso_cargo", "reembolso_abono"))
    pago("pendiente", paso="cargo", intentos=informes.ATASCADO_INTENTOS - 1)
    pago("cargado", paso="abono", intentos=informes.ATASCADO_INTENTOS)     # atascado
    # Reembolso a medias: sigue completado, pero queda trabajo.
    pago("completado", paso="reembolso_cargo", movimientos=("cargo", "abono"), importe=20)
    pago("completado", paso="reembolso_abono", movimientos=("cargo", "abono", "reembolso_cargo"), importe=3)
    despues = foto()

    delta = {k: despues[k] - antes[k] for k in despues if k != "eventos_pendientes"}
    assert delta == {"completados": 4, "rechazados": 3, "reembolsados": 1, "importe_completado_cent": 1023,
                     "pendientes": 4, "atascados": 1,
                     "completados_sin_cargo_o_abono": 1, "rechazados_con_cargo_sin_compensar": 1}
    assert {"completados", "rechazados", "importe_completado_cent", "pendientes"} <= set(despues)
    assert "sin_implementar" not in despues and isinstance(despues["eventos_pendientes"], int)


def test_analitica_por_dia(cli):
    """Solo inspector. Agrupa por día y estado; el tiempo hasta el final solo cuenta completados y rechazados."""
    assert cli.get("/v1/analitica/pagos", headers=cab("ana")).status_code == 403
    assert cli.get("/v1/analitica/pagos", headers=cab("servicio-g7", "servicio")).status_code == 403

    dia1, dia2 = 978307200.0, 978393600.0          # 2001-01-01 y 2001-01-02 UTC: ningún otro test usa esas fechas
    for estado, paso, importe, creado, segundos in (
            ("completado", "fin", 700, dia1, 2.0),
            ("completado", "fin", 300, dia1 + 60, 4.0),
            ("rechazado", "fin", 100, dia1 + 120, 6.0),
            ("reembolsado", "fin", 500, dia1 + 180, 999.0),    # el reembolso alarga actualizado: no cuenta
            ("pendiente", "cargo", 200, dia1 + 240, 0.0),
            ("pendiente", "cargo", 900, dia2, 0.0)):
        pid = crear(cli, PAGO | {"importe_cent": importe}, "servicio-g7").json()["id"]
        poner(pid, estado=estado, paso=paso, creado=creado, actualizado=creado + segundos)
    fallido = crear(cli, PAGO | {"importe_cent": 400}, "servicio-g7").json()["id"]   # D13: reembolso fallido, no cuenta
    poner(fallido, estado="completado", paso="fin", motivo="Reembolso fallido: el cobrador no tiene saldo",
          creado=dia1 + 300, actualizado=dia1 + 300 + 999.0)

    r = cli.get("/v1/analitica/pagos", headers=cab("inspector-g7", "inspector"))
    assert r.status_code == 200
    dias = {d["dia"]: d for d in r.json()["dias"]}
    assert dias["2001-01-01"] == {
        "dia": "2001-01-01",
        "por_estado": {"completado": {"pagos": 3, "importe_cent": 1400}, "rechazado": {"pagos": 1, "importe_cent": 100},
                       "reembolsado": {"pagos": 1, "importe_cent": 500}, "pendiente": {"pagos": 1, "importe_cent": 200}},
        "segundos_hasta_final": {"media": 4.0, "max": 6.0}}
    assert dias["2001-01-02"] == {"dia": "2001-01-02", "por_estado": {"pendiente": {"pagos": 1, "importe_cent": 900}},
                                  "segundos_hasta_final": None}
    orden = [d["dia"] for d in r.json()["dias"]]
    assert orden == sorted(orden, reverse=True), "el día más reciente primero"


def test_panel_publico_sin_datos_privados(cli):
    """El panel del QR: sin token, HTML, cuenta el pago nuevo y no enseña ids, IBAN ni concepto."""
    antes = cli.get("/v1/panel")
    assert antes.status_code == 200 and antes.headers["content-type"].startswith("text/html")
    pago_id = crear(cli, PAGO | {"importe_cent": 123456, "concepto": "secreto-del-panel"}, "servicio-g7").json()["id"]
    despues = cli.get("/v1/panel").text
    assert "1.234,56 €" in despues
    for privado in (pago_id, "ES-ANA", "ES-HACIENDA", "secreto-del-panel"):
        assert privado not in despues

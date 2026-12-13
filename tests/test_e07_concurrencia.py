"""E07: concurrencia sin carreras en POST /v1/declaraciones (S5/S6). (Lucas)

Las peticiones salen A LA VEZ desde varios hilos contra la misma base de datos.
Lo que protege: ejecutar_idempotente comprueba la clave y guarda la declaración dentro de la misma
transacción BEGIN IMMEDIATE, así que dos peticiones con la misma clave nunca pasan las dos el «¿existe?».

  · misma clave, mismo cuerpo, a la vez  → una sola declaración y la misma respuesta para todos
  · misma clave, cuerpos distintos       → una gana (202) y el resto recibe 409
  · claves distintas, a la vez           → todas guardadas, ninguna perdida ni repetida
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

from app.comun import db
from tests.conftest import cab
from tests.test_e07_cola_cobro import cargar_e07   # carga el paquete e07 y monta su router

cargar_e07()

RUTA = "/v1/declaraciones"
MISMO_USUARIO = 25          # por debajo de la ráfaga del límite por usuario (2 × LIMITE_RPS = 40)
USUARIOS = 120
HILOS = 20


def cuerpo(ingresos=3_000_000):
    return {"ejercicio": 2025, "ingresos_cent": ingresos, "iban": "ES0000000000000000000001"}


def a_la_vez(funcion, n):
    with ThreadPoolExecutor(max_workers=HILOS) as hilos:
        return list(hilos.map(funcion, range(n)))


def contar(sql, *args):
    with db.lectura() as c:
        return c.execute(sql, args).fetchone()[0]


def test_misma_clave_a_la_vez_una_sola_declaracion(cli):
    sub, clave = f"conc-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    cabeceras = {**cab(sub), "Idempotency-Key": clave}

    respuestas = a_la_vez(lambda _: cli.post(RUTA, json=cuerpo(), headers=cabeceras), MISMO_USUARIO)

    assert [r.status_code for r in respuestas] == [202] * MISMO_USUARIO
    assert len({r.json()["id"] for r in respuestas}) == 1
    assert contar("SELECT COUNT(*) FROM declaraciones WHERE contribuyente=?", sub) == 1
    assert contar("SELECT COUNT(*) FROM idempotencia WHERE sub=? AND clave=?", sub, clave) == 1


def test_misma_clave_cuerpos_distintos_a_la_vez_gana_uno(cli):
    sub, clave = f"conc-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    cabeceras = {**cab(sub), "Idempotency-Key": clave}

    respuestas = a_la_vez(lambda i: cli.post(RUTA, json=cuerpo(1_000_000 + i), headers=cabeceras),
                          MISMO_USUARIO)

    codigos = sorted(r.status_code for r in respuestas)
    assert codigos == [202] + [409] * (MISMO_USUARIO - 1)
    assert contar("SELECT COUNT(*) FROM declaraciones WHERE contribuyente=?", sub) == 1


def test_claves_distintas_a_la_vez_no_se_pierde_ninguna(cli):
    prefijo = f"plazo-{uuid.uuid4().hex[:6]}-"

    def presentar(i):
        cabeceras = {**cab(f"{prefijo}{i}"), "Idempotency-Key": uuid.uuid4().hex}
        return cli.post(RUTA, json=cuerpo(), headers=cabeceras)

    respuestas = a_la_vez(presentar, USUARIOS)

    assert all(r.status_code == 202 for r in respuestas)
    ids = [r.json()["id"] for r in respuestas]
    assert len(set(ids)) == USUARIOS                                   # ningún id repetido
    assert contar("SELECT COUNT(*) FROM declaraciones WHERE contribuyente LIKE ?", prefijo + "%") == USUARIOS
    assert contar("SELECT COUNT(*) FROM declaraciones WHERE contribuyente LIKE ? AND estado='recibida'",
                  prefijo + "%") == USUARIOS                           # todas en la cola, ninguna a medias


def test_reintentos_mezclados_con_peticiones_nuevas(cli):
    """El día del plazo llegan a la vez reintentos (misma clave) y declaraciones nuevas."""
    prefijo = f"mezcla-{uuid.uuid4().hex[:6]}-"
    claves = [uuid.uuid4().hex for _ in range(30)]

    def presentar(i):
        n = i % 30                                                     # cada usuario manda su POST 3 veces
        cabeceras = {**cab(f"{prefijo}{n}"), "Idempotency-Key": claves[n]}
        return cli.post(RUTA, json=cuerpo(), headers=cabeceras)

    respuestas = a_la_vez(presentar, 90)

    assert all(r.status_code == 202 for r in respuestas)
    assert contar("SELECT COUNT(*) FROM declaraciones WHERE contribuyente LIKE ?", prefijo + "%") == 30

"""E10: concurrencia sin carreras (hitos S5 y S6).
20 hilos mandan a la vez el mismo ingreso, cada uno con su propia Idempotency-Key:
tiene que quedar UN solo siniestro y todos tienen que recibir el mismo."""
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import cab
from tests.e10_comun import contar, poliza, cubeta_por_prueba  # noqa: F401

HILOS = 20


def test_20_hilos_mismo_ingreso_un_solo_siniestro(cli):
    poliza("pol-c")
    cuerpo = {"poliza": "pol-c", "ingreso": "ing-concurrente", "importe_cent": 4321}

    def enviar(i):
        return cli.post("/v1/siniestros", json=cuerpo,
                        headers=cab("servicio-hospital", "servicio", **{"Idempotency-Key": f"hilo-{i}"}))

    with ThreadPoolExecutor(HILOS) as pool:
        respuestas = list(pool.map(enviar, range(HILOS)))

    assert [r.status_code for r in respuestas] == [201] * HILOS
    assert len({r.json()["id"] for r in respuestas}) == 1
    assert contar("ing-concurrente") == 1

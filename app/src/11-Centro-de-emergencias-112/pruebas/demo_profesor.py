"""Demostraciones del P08 con ASGI en proceso y servicios simulados."""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep, time
from unittest.mock import patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

CARPETA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CARPETA.parents[2]))


def bloquear_red(*args, **kwargs):
    raise AssertionError("El ensayo del P08 no admite tráfico saliente")


def preparar_cabeceras(auth):
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth._cache.update(claves={"p08-demo": clave.public_key()}, hasta=time() + 120)
    cabeceras = {}
    for rol in ("ciudadano", "inspector"):
        jwt_local = jwt.encode(
            {"sub": f"demo-{rol}", "rol": rol, "exp": int(time()) + 120},
            clave, algorithm="RS256", headers={"kid": "p08-demo"},
        )
        cabeceras[rol] = {"Authorization": f"Bearer {jwt_local}"}
    return cabeceras


def alta(cli, ciudadano, clave, gravedad):
    return cli.post(
        "/v1/incidentes", headers=ciudadano | {"Idempotency-Key": clave},
        json={"ubicacion": "Sector ficticio", "descripcion": clave, "gravedad": gravedad},
    )


def fila(db, incidente):
    with db.lectura() as c:
        return c.execute(
            """SELECT i.estado, i.creado, i.asignado_en, q.intentos, q.disponible_en, q.escalado_en
               FROM incidentes i JOIN cola_incidentes q ON q.incidente_id = i.id WHERE i.id = ?""",
            (incidente,),
        ).fetchone()


def auditoria(cli, inspector, *, asignados, pendientes):
    respuesta = cli.get("/v1/auditoria", headers=inspector)
    respuesta.raise_for_status()
    datos = respuesta.json()
    assert datos["recibidos"] == asignados + pendientes == datos["asignados"] + datos["pendientes"] + datos["cerrados"]
    assert (datos["asignados"], datos["pendientes"], datos["cerrados"]) == (asignados, pendientes, 0)
    print("Auditoría", {k: datos[k] for k in ("recibidos", "asignados", "pendientes", "cerrados")})


def demostrar_prioridad(cli, ciudadano, inspector):
    from app.comun import db
    from equipo import cola, integraciones, worker

    leves = [alta(cli, ciudadano, f"leve-{i:03d}", 1) for i in range(500)]
    assert all(r.status_code == 201 for r in leves)
    ids_leves = [r.json()["id"] for r in leves]
    assert len(set(ids_leves)) == 500
    auditoria(cli, inspector, asignados=0, pendientes=500)
    inicio = time()
    critico = alta(cli, ciudadano, "critico-500", 5)
    assert critico.status_code == 201
    id_critico = critico.json()["id"]

    def confirmar_en_simulador(reserva):
        assert reserva.incidente_id == id_critico and reserva.intento == 1
        print(f"Primera reserva: gravedad {reserva.gravedad}, crítico {reserva.incidente_id}")
        return integraciones.ResultadoAsignacion("asignado", "confirmado_en_mock", "referencia-sintetica")

    assert worker.procesar_siguiente(confirmar_en_simulador)
    persistida = time()
    registro = fila(db, id_critico)
    assert registro["estado"] == "asignado" and registro["intentos"] == 1
    print(
        f"Asignación simulada visible: {persistida - inicio:.4f} s desde POST, "
        f"{persistida - registro['creado']:.4f} s desde el timestamp de alta"
    )
    siguiente = cola.reservar()
    assert siguiente is not None and siguiente.incidente_id == ids_leves[0]
    print(f"Segunda reserva: gravedad {siguiente.gravedad}, aviso leve más antiguo {siguiente.incidente_id}")
    with db.lectura() as c:
        assert {r[0] for r in c.execute("SELECT id FROM incidentes")} == set(ids_leves) | {id_critico}
        assert c.execute("SELECT COUNT(*) FROM cola_incidentes").fetchone()[0] == 501
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1
    auditoria(cli, inspector, asignados=1, pendientes=500)


def demostrar_hospital(cli, ciudadano, inspector):
    from app.comun import db
    from equipo import transporte
    from equipo import vigilante, worker

    inicio_http = time()
    respuesta = alta(cli, ciudadano, "critico-hospital", 5)
    assert respuesta.status_code == 201 and respuesta.json()["estado"] == "recibido"
    incidente = respuesta.json()["id"]
    replay = alta(cli, ciudadano, "critico-hospital", 5)
    assert replay.status_code == respuesta.status_code and replay.json() == respuesta.json()
    assert replay.headers["Idempotent-Replayed"] == "true"
    consulta = f"/v1/incidentes/{incidente}"
    assert cli.get(consulta, headers=ciudadano).json() == respuesta.json()
    print(f"POST HTTP {respuesta.status_code}; repetición HTTP {replay.status_code}; GET recibido, mismo ID {incidente}")

    parar = Event()
    llamadas = []

    def hospital_simulado(servicio, metodo, ruta, **kwargs):
        assert (servicio, metodo, ruta) == ("hospital", "GET", "/v1/camas")
        llamadas.append(time())
        if len(llamadas) < 4:
            print(f"Intento {len(llamadas)} a +{llamadas[-1] - inicio_http:.3f} s: Hospital no responde")
            raise httpx.ReadTimeout("Hospital simulado sin respuesta")
        print(f"Intento 4 a +{llamadas[-1] - inicio_http:.3f} s: Hospital responde con camas libres")
        return httpx.Response(200, json={"libres_por_planta": {"1": 2}})

    with patch.object(transporte, "llamar", hospital_simulado), ThreadPoolExecutor(1) as tareas:
        futuro = tareas.submit(vigilante.ejecutar, parar)
        limite = monotonic() + 20
        try:
            while len(llamadas) < 4:
                assert monotonic() < limite, "No llegaron los cuatro intentos esperados"
                if not worker.procesar_siguiente():
                    sleep(worker.CADENCIA_S)
                    continue
                registro = fila(db, incidente)
                assert registro["estado"] == "recibido" and registro["intentos"] == len(llamadas)
                print(f"  Recibido; elegible otra vez a +{registro['disponible_en'] - inicio_http:.3f} s")
        finally:
            parar.set()
        futuro.result()
    assert registro["escalado_en"] is not None and registro["asignado_en"] is None
    print(
        f"Marca local: {registro['escalado_en'] - inicio_http:.4f} s desde POST, "
        f"{registro['escalado_en'] - registro['creado']:.4f} s desde el timestamp de alta"
    )
    final = cli.get(consulta, headers=ciudadano)
    assert final.status_code == 200 and final.json() == respuesta.json()
    with db.lectura() as c:
        for tabla in ("incidentes", "cola_incidentes", "idempotencia"):
            assert c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
    auditoria(cli, inspector, asignados=0, pendientes=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("escenario", choices=("prioridad", "hospital"))
    args = parser.parse_args()
    with TemporaryDirectory(prefix="p08-demo-") as temporal:
        os.environ.update(
            DB_RUTA=str(Path(temporal) / "p08.db"), DOMINIO_CARPETA=CARPETA.name,
            SERVICIO="emergencias", PAREJA="P08", CIUDAD_JSON="", LIMITE_RPS="500",
            IDENTIDAD_URL="https://identidad.invalid", URL_HOSPITAL="https://hospital.invalid",
            URL_NOTIFICACIONES="",
        )
        from app import config
        from app.comun import registro

        config.CIUDAD = {"identidad": "https://identidad.invalid", "hospital": "http://hospital.invalid"}
        with patch.object(registro, "configurar"), \
                patch.object(httpx.HTTPTransport, "handle_request", bloquear_red), \
                patch.object(httpx.AsyncHTTPTransport, "handle_async_request", bloquear_red):
            import_module("app.dominio")  # Registra el paquete equipo con el cargador común.
            web = import_module("equipo.web")
            autenticacion = import_module("equipo.autenticacion")
            cabeceras = preparar_cabeceras(autenticacion)
            with TestClient(web.app) as cli:
                demostrar = demostrar_prioridad if args.escenario == "prioridad" else demostrar_hospital
                demostrar(cli, cabeceras["ciudadano"], cabeceras["inspector"])


if __name__ == "__main__":
    main()

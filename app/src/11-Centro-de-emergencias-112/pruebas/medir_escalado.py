"""Mide el escalado local con dos réplicas ASGI, WAL y Hospital simulado."""
import argparse
import json
import logging
import multiprocessing
import os
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter, sleep, time
from types import ModuleType

CARPETA = Path(__file__).resolve().parents[1]
RAIZ = CARPETA.parents[2]
sys.path.insert(0, str(RAIZ))


def _sin_red(*_args, **_kwargs):
    raise AssertionError("Acceso de red durante la medición local")


def _hospital_caido():
    sleep(0.015)
    raise TimeoutError("Hospital simulado sin respuesta")


def _proceso(canal, trabajar, fuente_referencia):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from fastapi.testclient import TestClient

    from app.comun import auth, eventos
    from app.main import app
    from equipo import cola

    socket.socket.connect = socket.socket.connect_ex = _sin_red
    eventos.arrancar_envio = lambda: None
    logging.disable(logging.CRITICAL)
    if fuente_referencia is not None:
        ruta = CARPETA / "cola.py"
        cola = ModuleType("equipo.cola_referencia")
        sys.modules[cola.__name__] = cola
        exec(compile(fuente_referencia, str(ruta), "exec"), cola.__dict__)

    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth._cache.update(claves={"medicion-local": privada.public_key()}, hasta=time() + 120)
    token = jwt.encode({"sub": "carga-sintetica", "rol": "ciudadano", "exp": int(time()) + 120},
                       privada, algorithm="RS256", headers={"kid": "medicion-local"})
    parar = Event()
    estadisticas = {"sondeos": 0, "ocupados": 0, "max_sondeo_s": 0.0, "fallos_hospital": 0}

    def vigilar():
        while not parar.wait(0.025):
            inicio = perf_counter()
            try:
                cola.escalar_criticos()
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                estadisticas["ocupados"] += 1
            estadisticas["sondeos"] += 1
            estadisticas["max_sondeo_s"] = max(estadisticas["max_sondeo_s"], perf_counter() - inicio)

    def asignar():
        while not parar.wait(0.025):
            if not trabajar.is_set():
                continue
            try:
                reserva = cola.reservar()
                if reserva is not None:
                    try:
                        _hospital_caido()
                    except TimeoutError:
                        estadisticas["fallos_hospital"] += 1
                        cola.reprogramar(reserva, demora_s=0.5)
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise

    with TestClient(app) as cli, ThreadPoolExecutor(2) as tareas:
        def enviar(peticion):
            clave, gravedad = peticion
            inicio = time()
            respuesta = cli.post(
                "/v1/incidentes", headers={"Authorization": f"Bearer {token}", "Idempotency-Key": clave},
                json={"ubicacion": "Sector ficticio", "gravedad": gravedad, "descripcion": clave},
            )
            assert respuesta.status_code == 201, respuesta.text
            return (clave, gravedad, inicio, respuesta.json()["id"], respuesta.headers.get("Idempotent-Replayed"))

        vigilante, worker = tareas.submit(vigilar), tareas.submit(asignar)
        ultima_reserva = None
        canal.send(os.getpid())
        try:
            while True:
                orden, dato = canal.recv()
                if orden == "cerrar":
                    break
                if orden == "altas":
                    with ThreadPoolExecutor(4) as clientes:
                        resultado = list(clientes.map(enviar, dato))
                elif orden == "reserva":
                    ultima_reserva = cola.reservar(duracion_s=dato)
                    resultado = (ultima_reserva.incidente_id, ultima_reserva.intento,
                                 ultima_reserva.token, ultima_reserva.vence_en)
                elif orden == "reprogramar":
                    resultado = cola.reprogramar(ultima_reserva, demora_s=dato)
                elif orden == "estadisticas":
                    resultado = estadisticas.copy()
                else:
                    raise ValueError(f"Orden de prueba desconocida: {orden}")
                canal.send(resultado)
        finally:
            parar.set()
            vigilante.result()
            worker.result()


def _recibir(canal):
    if not canal.poll(15):
        raise TimeoutError("La réplica de medición no respondió")
    return canal.recv()


def _pedir(canal, orden, dato=None):
    canal.send((orden, dato))
    return _recibir(canal)


@contextmanager
def _replica(contexto, trabajar, fuente):
    padre, hijo = contexto.Pipe()
    proceso = contexto.Process(target=_proceso, args=(hijo, trabajar, fuente))
    proceso.start()
    hijo.close()
    try:
        yield padre, _recibir(padre)
    finally:
        if proceso.is_alive():
            padre.send(("cerrar", None))
        proceso.join(12)
        padre.close()
        if proceso.is_alive():
            proceso.terminate()
            proceso.join()
        assert proceso.exitcode == 0, f"La réplica terminó con código {proceso.exitcode}"


def _rafaga(replicas, nombre, leves, criticos, *, repetir=False, criticos_primero=False):
    for indice, canal in enumerate(replicas):
        leves_replica = [(f"{nombre}-{indice}-leve-{i:02}", 1) for i in range(leves)]
        criticos_replica = [(f"{nombre}-{indice}-critico-{i:02}", 5) for i in range(criticos)]
        lote = criticos_replica + leves_replica if criticos_primero else leves_replica + criticos_replica
        if repetir:
            lote.append(("critico-idempotente", 5))
        canal.send(("altas", lote))


@contextmanager
def _observar_escalados(ruta):
    detener = Event()
    visibles = {}

    def observar():
        with closing(sqlite3.connect(ruta, isolation_level=None)) as c:
            while not detener.wait(0.01):
                filas = c.execute(
                    """SELECT i.id, i.creado, q.escalado_en FROM incidentes i
                       JOIN cola_incidentes q ON q.incidente_id = i.id
                       WHERE i.gravedad = 5 AND q.escalado_en IS NOT NULL""",
                ).fetchall()
                ahora = time()
                for incidente, creado, marcado in filas:
                    visibles.setdefault(incidente, (creado, marcado, ahora))

    with ThreadPoolExecutor(1) as monitor:
        observacion = monitor.submit(observar)
        try:
            yield visibles
        finally:
            detener.set()
            observacion.result()


def _medir(ruta, retencion_s, fuente):
    contexto = multiprocessing.get_context("spawn")
    trabajar = contexto.Event()
    with _replica(contexto, trabajar, fuente) as (b, pid_b), _observar_escalados(ruta) as visibles:
        with _replica(contexto, trabajar, fuente) as (a, pid_anterior):
            altas = _pedir(a, "altas", [("critico-reinicio", 5)])
            anterior = _pedir(a, "reserva", 0.8)

        with _replica(contexto, trabajar, fuente) as (a, pid_a), \
                closing(sqlite3.connect(ruta, timeout=5, isolation_level=None)) as c:
            sleep(max(0, anterior[3] - time()))
            recuperada = _pedir(a, "reserva", 3)
            assert anterior[0] == recuperada[0] == altas[0][3]
            assert anterior[1] == 1 and recuperada[1] == 2 and anterior[2] != recuperada[2]
            assert _pedir(a, "reprogramar", 0.5)
            trabajar.set()

            _rafaga((a, b), "inicial", 48, 5, repetir=True)
            primeras = _recibir(a) + _recibir(b)
            altas.extend(primeras)
            ref = next(incidente for nombre, _, _, incidente, _ in primeras if nombre == "critico-idempotente")
            creado = c.execute("SELECT creado FROM incidentes WHERE id = ?", (ref,)).fetchone()[0]
            sleep(max(0, creado + 2.85 - time()))
            c.execute("BEGIN IMMEDIATE")
            inicio_bloqueo = time()
            try:
                _rafaga((a, b), "con-bloqueo", 8, 2, criticos_primero=True)
                sleep(retencion_s)
            finally:
                c.execute("COMMIT")
            fin_bloqueo = time()
            altas.extend(_recibir(a) + _recibir(b))

            duplicadas = [(incidente, replay) for clave, _, _, incidente, replay in altas
                          if clave == "critico-idempotente"]
            assert len(duplicadas) == 2 and duplicadas[0][0] == duplicadas[1][0]
            assert sum(replay == "true" for _, replay in duplicadas) == 1
            criticos = {}
            for clave, gravedad, inicio, incidente, _ in sorted(altas, key=lambda x: x[2]):
                if gravedad == 5:
                    criticos.setdefault(incidente, (clave, inicio))

            limite = time() + 8
            while len(visibles) < len(criticos):
                if time() >= limite:
                    raise TimeoutError(f"Escalados {len(visibles)} de {len(criticos)}")
                sleep(0.02)
            total, pendientes = c.execute("SELECT COUNT(*), SUM(estado = 'recibido') FROM incidentes").fetchone()
            assert total == pendientes == len(altas) - 1
            assert c.execute("SELECT COUNT(*) FROM cola_incidentes").fetchone()[0] == total
            assert c.execute("SELECT COUNT(*) FROM idempotencia").fetchone()[0] == total
            estadisticas = [_pedir(canal, "estadisticas") for canal in (a, b)]
            medidas = []
            for incidente, (creado, marcado, visto) in visibles.copy().items():
                clave, inicio = criticos[incidente]
                medidas.append({"caso": clave, "desde_alta_s": round(marcado - creado, 4),
                                 "visible_desde_alta_s": round(visto - creado, 4),
                                 "visible_desde_envio_s": round(visto - inicio, 4)})
            return {
                "procesos": [pid_anterior, pid_a, pid_b], "intentos_tras_reinicio": recuperada[1],
                "peticiones_201": len(altas), "pendientes": pendientes, "criticos": len(medidas),
                "bloqueo_s": round(fin_bloqueo - inicio_bloqueo, 4),
                "max_sondeo_s": round(max(e["max_sondeo_s"] for e in estadisticas), 4),
                "sondeos_ocupados": sum(e["ocupados"] for e in estadisticas),
                "fallos_hospital_simulados": sum(e["fallos_hospital"] for e in estadisticas),
                "mediana_desde_alta_s": median(m["desde_alta_s"] for m in medidas),
                "mediciones": sorted(medidas, key=lambda m: m["caso"]),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retencion", type=float, default=0.65, help="segundos de bloqueo de escritura")
    parser.add_argument("--referencia", help="revisión Git de cola.py para comparar")
    args = parser.parse_args()
    fuente = None
    if args.referencia:
        fuente = subprocess.check_output(
            ["git", "show", f"{args.referencia}:{CARPETA.relative_to(RAIZ) / 'cola.py'}"], cwd=RAIZ, text=True,
        )
    with TemporaryDirectory(prefix="p08-medicion-") as temporal:
        ruta = Path(temporal) / "p08.db"
        os.environ.update(
            DB_RUTA=str(ruta), DOMINIO_CARPETA=CARPETA.name, SERVICIO="emergencias", PAREJA="P08",
            CIUDAD_JSON="", IDENTIDAD_URL="http://identidad.invalid", LIMITE_RPS="500",
        )
        print(json.dumps(_medir(ruta, args.retencion, fuente), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

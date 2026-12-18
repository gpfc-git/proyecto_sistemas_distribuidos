"""S10: prueba de carga SOLO contra nuestro servicio, en local y en modo carga (README.md, "Load test"). RESPONSABLE: Gonzalo.

Escalones de ritmo creciente, mitad POST /v1/pagos y mitad GET /v1/pagos/{id}, una fila por escalón. Mientras
corre, en otra terminal: parar una réplica o pausar el Banco falso. Al final repite con la misma clave los POST
que fallaron, espera a que la saga termine y comprueba que cada pago se cobró y se abonó una sola vez.

Ejecutar:  python -m app.src.03-Pasarela-de-pagos.ops.carga --pasos 5,10,20,40 --segundos 20 --subs 10
"""
import argparse
import asyncio
import random
import time
import uuid

import httpx

from .banco_falso import COBRADOR, PAGADOR

# Fijas a propósito: nunca contra otro equipo, ni contra la máquina de la ciudad (sus pagos van al Banco real).
PAGOS, IDENTIDAD, BANCO = "http://127.0.0.1", "http://127.0.0.1:9000", "http://127.0.0.1:9100"
CUERPO = {"pagador_iban": PAGADOR, "cobrador_iban": COBRADOR, "importe_cent": 100, "concepto": "prueba de carga"}
ESPERA_FINAL = 180
COLUMNAS = ("pet/s", "enviadas", "201", "200", "429", "429_sin_RA", "fallos", "otras", "p50_ms", "p99_ms",
            "listo_ok", "banco_abierto", "pendientes")


def resumen(respuestas: list[tuple[int, float, bool]]) -> dict:
    """respuestas: (código, ms, trae Retry-After); código 0 = sin respuesta. fallos = 5xx o sin respuesta.
    Los percentiles no cuentan los 429: son inmediatos y harían parecer rápido un servicio saturado."""
    codigos = [c for c, _, _ in respuestas]
    fallos = sum(c == 0 or c >= 500 for c in codigos)
    ms = sorted(m for c, m, _ in respuestas if c != 429)
    pct = lambda p: round(ms[min(len(ms) - 1, int(p * len(ms)))]) if ms else 0
    return {"enviadas": len(codigos), "201": codigos.count(201), "200": codigos.count(200), "429": codigos.count(429),
            "429_sin_RA": sum(c == 429 and not ra for c, _, ra in respuestas), "fallos": fallos,
            "otras": len(codigos) - fallos - sum(codigos.count(c) for c in (200, 201, 429)),
            "p50_ms": pct(0.5), "p99_ms": pct(0.99)}


class Carga:
    def __init__(self, cli: httpx.AsyncClient):
        self.cli = cli
        self.ids: dict[str, dict] = {}                # pago creado -> cabecera de su creador (solo él puede leerlo)
        self.dudosos: list[tuple[str, dict]] = []     # POST sin respuesta clara: (clave, cabecera)

    async def cabecera(self, sub: str) -> dict:
        r = await self.cli.post(f"{IDENTIDAD}/v1/tokens", json={"usuario": sub, "clave": "dev"})
        return {"Authorization": f"Bearer {r.raise_for_status().json()['token']}"}

    async def preparar(self, subs: int) -> None:
        self.clientes = [await self.cabecera(f"servicio-carga-{n}") for n in range(subs)]
        self.inspector = await self.cabecera("inspector-carga")

    async def auditoria(self) -> dict:
        while True:                                   # puede llevarse un 429 justo después de un escalón
            r = await self.cli.get(f"{PAGOS}/v1/auditoria", headers=self.inspector)
            if r.status_code == 200:
                return r.json()
            await asyncio.sleep(0.5)

    async def crear(self, clave: str, cab: dict) -> httpx.Response | None:
        try:
            r = await self.cli.post(f"{PAGOS}/v1/pagos", json=CUERPO, headers=cab | {"Idempotency-Key": clave})
        except httpx.HTTPError:
            r = None
        if r is None or r.status_code >= 500:
            self.dudosos.append((clave, cab))
        elif r.status_code == 201:
            self.ids[r.json()["id"]] = cab
        return r

    async def leer(self) -> httpx.Response | None:
        pago, cab = random.choice(list(self.ids.items()))
        try:
            return await self.cli.get(f"{PAGOS}/v1/pagos/{pago}", headers=cab)
        except httpx.HTTPError:
            return None

    async def paso(self, ritmo: int, segundos: int) -> dict:
        inicio = time.perf_counter()

        async def una(n: int):
            programada = inicio + n / ritmo           # desde la hora prevista: si nos atascamos, la espera cuenta
            await asyncio.sleep(max(0, programada - time.perf_counter()))
            if n % 2 and self.ids:
                r = await self.leer()
            else:
                r = await self.crear(uuid.uuid4().hex, self.clientes[n // 2 % len(self.clientes)])
            ms = (time.perf_counter() - programada) * 1000
            return (r.status_code, ms, "retry-after" in r.headers) if r is not None else (0, ms, False)

        async def sonda():                            # como la del profesor: /salud/listo durante el escalón
            vistas = []
            while time.perf_counter() < inicio + segundos:
                try:
                    r = await self.cli.get(f"{PAGOS}/salud/listo")
                    vistas.append(r.json()["dependencias"]["banco"] if r.status_code == 200 else None)
                except httpx.HTTPError:
                    vistas.append(None)
                await asyncio.sleep(1)
            return vistas

        sondas, *respuestas = await asyncio.gather(sonda(), *(una(n) for n in range(ritmo * segundos)))
        return {"pet/s": ritmo, **resumen(respuestas),
                "listo_ok": f"{sum(s is not None for s in sondas)}/{len(sondas)}",
                "banco_abierto": f"{sondas.count('abierto')}/{len(sondas)}",
                "pendientes": (await self.auditoria())["pendientes"]}

    async def comprobar(self, antes: dict, saldos_antes: dict) -> bool:
        repetir, self.dudosos = self.dudosos, []
        for clave, cab in repetir:
            await self.crear(clave, cab)
            await asyncio.sleep(0.1)                  # por debajo del límite por cliente
        inicio = time.monotonic()
        while (ahora := await self.auditoria())["pendientes"] and time.monotonic() - inicio < ESPERA_FINAL:
            await asyncio.sleep(1)
        saldos = (await self.cli.get(f"{BANCO}/saldos")).json()
        completados = ahora["completados"] - antes["completados"]
        importe = ahora["importe_completado_cent"] - antes["importe_completado_cent"]
        print(f"\nPOST repetidos con la misma clave: {len(repetir)} (siguen sin respuesta: {len(self.dudosos)})")
        print(f"pendientes a 0 tras {time.monotonic() - inicio:.0f} s" if not ahora["pendientes"]
              else f"siguen pendientes {ahora['pendientes']} tras {ESPERA_FINAL} s")
        pruebas = {
            f"pagos aceptados {len(self.ids)} = completados {completados}": len(self.ids) == completados,
            "reglas 1 y 2 a cero": not (ahora["completados_sin_cargo_o_abono"] or ahora["rechazados_con_cargo_sin_compensar"]),
            f"cobrado {saldos_antes[PAGADOR] - saldos[PAGADOR]} = abonado {saldos[COBRADOR] - saldos_antes[COBRADOR]}"
            f" = auditoría {importe} cent": saldos_antes[PAGADOR] - saldos[PAGADOR] == saldos[COBRADOR] - saldos_antes[COBRADOR] == importe,
            "todos los POST tienen respuesta": not self.dudosos,
        }
        for texto, bien in pruebas.items():
            print("OK  " if bien else "MAL ", texto)
        return all(pruebas.values())


async def principal(pasos: list[int], segundos: int, subs: int) -> bool:
    # 40 conexiones: nginx corta a partir de 50 por IP.
    async with httpx.AsyncClient(timeout=10, limits=httpx.Limits(max_connections=40)) as cli:
        saldos = (await cli.get(f"{BANCO}/saldos")).json()     # si no estamos en modo carga, falla aquí, antes de cargar nada
        carga = Carga(cli)
        await carga.preparar(subs)
        antes = await carga.auditoria()
        print(" | ".join(COLUMNAS))
        for ritmo in pasos:
            fila = await carga.paso(ritmo, segundos)
            print(" | ".join(str(fila[c]).rjust(len(c)) for c in COLUMNAS), flush=True)
        return await carga.comprobar(antes, saldos)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pasos", default="5,10,20,40", help="peticiones/s de cada escalón")
    p.add_argument("--segundos", type=int, default=20, help="duración de cada escalón")
    p.add_argument("--subs", type=int, default=10, help="clientes distintos (el límite es por cliente)")
    a = p.parse_args()
    raise SystemExit(0 if asyncio.run(principal([int(x) for x in a.pasos.split(",")], a.segundos, a.subs)) else 1)

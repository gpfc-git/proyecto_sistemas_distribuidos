"""Banco falso para tests y trabajo en local, en proceso: sustituye a app.comun.cliente.llamar. RESPONSABLE: Pablo.

Se usa con el monkeypatch de pytest:

    falso = BancoFalso(saldos={"ES-ANA": 10_000})
    monkeypatch.setattr(cliente, "llamar", falso)

Debe comportarse como el real: la misma Idempotency-Key mueve dinero una sola vez.
Interruptores para los tests de caos (R5): caido, lento, falla_despues_de_aplicar (lo hizo, pero
la respuesta se pierde: el caso más feo) y caídas por ruta (cargos OK, abonos caídos).
"""

import httpx


class BancoFalso:
    def __init__(self, saldos: dict[str, int] | None = None):
        self.saldos = dict(saldos or {})
        self.vistas: dict[str, tuple] = {}       # Idempotency-Key -> (cuerpo, respuesta ya dada)
        self.caido = False
        self.caido_en: set[str] = set()          # p. ej. {"/v1/abonos"}
        self.falla_despues_de_aplicar = False
        self.llamadas: list[tuple] = []          # (metodo, ruta, json, clave), para los asserts

    def __call__(self, servicio, metodo, ruta, json=None, clave=None, **otros):
        """Misma firma que cliente.llamar. Devuelve un objeto con .status_code y .json(),
        o lanza httpx.ConnectError / cliente.CircuitoAbierto cuando está apagado.
        """
        self.llamadas.append((metodo, ruta, json, clave))

        if self.caido or ruta in self.caido_en:
            raise httpx.ConnectError("Banco falso caído")

        if clave in self.vistas:
            cuerpo, respuesta = self.vistas[clave]
            if cuerpo != json:   # como app/comun/idempotencia.py: misma clave, otro cuerpo -> 409
                return httpx.Response(409, json={"error": "clave_reutilizada", "detalle": "misma clave, otra petición"})
            return respuesta

        iban, importe = json["iban"], json["importe_cent"]
        if iban.startswith("MAL-"):   # simula un 400 (entrada no válida) del Banco real
            r = httpx.Response(400, json={"error": "entrada no válida"})
        elif iban not in self.saldos:
            r = httpx.Response(404, json={"error": "la cuenta no existe"})
        elif ruta == "/v1/cargos" and self.saldos[iban] < importe:
            r = httpx.Response(409, json={"error": "sin saldo"})
        else:
            self.saldos[iban] += -importe if ruta == "/v1/cargos" else importe
            r = httpx.Response(201, json=json)
        if clave:
            self.vistas[clave] = (json, r)
        if self.falla_despues_de_aplicar:
            raise httpx.ReadTimeout("el Banco lo hizo pero la respuesta se perdió")
        return r

    def total(self) -> int:
        """Suma de todos los saldos: nunca debe cambiar durante un test (el dinero se conserva)."""
        return sum(self.saldos.values())

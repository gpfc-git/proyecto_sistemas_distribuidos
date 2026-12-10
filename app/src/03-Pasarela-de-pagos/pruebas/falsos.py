"""Fake Banco for tests and local work, in process: it replaces app.comun.cliente.llamar. OWNER: Pablo.

Use it with pytest's monkeypatch:

    falso = BancoFalso(saldos={"ES-ANA": 10_000})
    monkeypatch.setattr(cliente, "llamar", falso)

It must behave like the real one: the same Idempotency-Key moves money once.
Switches for the chaos tests (R5): caido, lento, falla_despues_de_aplicar (did it, but the
answer is lost: the nastiest case), and per-route outages (cargos OK, abonos down).
"""


class BancoFalso:
    def __init__(self, saldos: dict[str, int] | None = None):
        self.saldos = dict(saldos or {})
        self.vistas: dict[str, object] = {}      # Idempotency-Key -> answer already given
        self.caido = False
        self.caido_en: set[str] = set()          # e.g. {"/v1/abonos"}
        self.falla_despues_de_aplicar = False
        self.llamadas: list[tuple] = []          # (metodo, ruta, json, clave), to assert on

    def __call__(self, servicio, metodo, ruta, json=None, clave=None, **otros):
        """Same signature as cliente.llamar. Returns an object with .status_code and .json(),
        or raises httpx.ConnectError / cliente.CircuitoAbierto when switched off.

        TODO (Pablo)
        """
        raise NotImplementedError

    def total(self) -> int:
        """Sum of all balances: must never change across a test (money is conserved)."""
        return sum(self.saldos.values())

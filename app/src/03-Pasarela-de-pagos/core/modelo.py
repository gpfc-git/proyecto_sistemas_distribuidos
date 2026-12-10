"""Shared model between the API (Gonzalo) and the Saga (Pablo). FROZEN.

This file is the contract between the two halves of the service. Change it only in a PR
that both of you approve, and never in the same PR as a feature.

Public states (`estado`) are the ones in the OpenAPI contract and are what GET /v1/pagos/{id}
returns. The internal step (`paso`) tells the saga worker what to do next.
"""

# Public states, exactly as written in the contract.
PENDIENTE = "pendiente"
CARGADO = "cargado"
COMPLETADO = "completado"
RECHAZADO = "rechazado"
REEMBOLSADO = "reembolsado"
ESTADOS = (PENDIENTE, CARGADO, COMPLETADO, RECHAZADO, REEMBOLSADO)
FINALES = (COMPLETADO, RECHAZADO, REEMBOLSADO)   # nothing left to do, unless a refund is requested

# Internal steps: what the worker has to do next with this payment.
PASO_CARGO = "cargo"                      # charge the payer           -> key {id}:cargo
PASO_ABONO = "abono"                      # credit the payee           -> key {id}:abono
PASO_COMPENSA = "compensa"                # give the charge back       -> key {id}:compensa
PASO_REEMBOLSO_CARGO = "reembolso_cargo"  # refund: charge the payee   -> key {id}:reembolso_cargo
PASO_REEMBOLSO_ABONO = "reembolso_abono"  # refund: credit the payer   -> key {id}:reembolso_abono
PASO_FIN = "fin"                          # nothing to do
PASOS = (PASO_CARGO, PASO_ABONO, PASO_COMPENSA, PASO_REEMBOLSO_CARGO, PASO_REEMBOLSO_ABONO, PASO_FIN)


def clave_banco(pago_id: str, paso: str) -> str:
    """Idempotency-Key sent to the Banco for one step of one payment. Never random."""
    return f"{pago_id}:{paso}"


ESQUEMA = """
CREATE TABLE IF NOT EXISTS pagos (
  id             TEXT PRIMARY KEY,
  creador        TEXT NOT NULL,              -- sub of the service that created it (owner for GET and refund)
  pagador_iban   TEXT NOT NULL,
  cobrador_iban  TEXT NOT NULL,
  importe_cent   INTEGER NOT NULL CHECK (importe_cent >= 0),
  concepto       TEXT NOT NULL,
  estado         TEXT NOT NULL DEFAULT 'pendiente'
                 CHECK (estado IN ('pendiente','cargado','completado','rechazado','reembolsado')),
  paso           TEXT NOT NULL DEFAULT 'cargo'
                 CHECK (paso IN ('cargo','abono','compensa','reembolso_cargo','reembolso_abono','fin')),
  motivo         TEXT,                       -- why it was rejected, for humans
  intentos       INTEGER NOT NULL DEFAULT 0, -- attempts on the current step
  proximo        REAL NOT NULL DEFAULT 0,    -- do not retry before this time (backoff)
  lease_dueno    TEXT,                       -- worker that has claimed it
  lease_hasta    REAL NOT NULL DEFAULT 0,    -- claim expires at this time
  creado         REAL NOT NULL DEFAULT (unixepoch('subsec')),
  actualizado    REAL NOT NULL DEFAULT (unixepoch('subsec'))
);
CREATE INDEX IF NOT EXISTS idx_pagos_trabajo ON pagos (paso, proximo, lease_hasta);
CREATE INDEX IF NOT EXISTS idx_pagos_estado  ON pagos (estado);
CREATE INDEX IF NOT EXISTS idx_pagos_creado  ON pagos (creado);

-- One row per step the Banco CONFIRMED. Evidence for the integrity checks:
-- every completed payment has exactly one cargo and one abono of the same amount.
CREATE TABLE IF NOT EXISTS pagos_movimientos (
  pago_id       TEXT NOT NULL REFERENCES pagos(id),
  paso          TEXT NOT NULL,
  importe_cent  INTEGER NOT NULL,
  confirmado    REAL NOT NULL DEFAULT (unixepoch('subsec')),
  PRIMARY KEY (pago_id, paso)
);
"""

"""Modelo compartido entre la API (Gonzalo) y la Saga (Pablo). CONGELADO.

Este fichero es el contrato entre las dos mitades del servicio. Cambiarlo solo en un PR
que aprobéis los dos, y nunca en el mismo PR que una funcionalidad.

Los estados públicos (`estado`) son los del contrato OpenAPI y son lo que devuelve
GET /v1/pagos/{id}. El paso interno (`paso`) le dice al worker de la saga qué hacer después.
"""

# Estados públicos, tal cual están en el contrato.
PENDIENTE = "pendiente"
CARGADO = "cargado"
COMPLETADO = "completado"
RECHAZADO = "rechazado"
REEMBOLSADO = "reembolsado"
ESTADOS = (PENDIENTE, CARGADO, COMPLETADO, RECHAZADO, REEMBOLSADO)
FINALES = (COMPLETADO, RECHAZADO, REEMBOLSADO)   # nada pendiente, salvo que se pida un reembolso

# Pasos internos: lo siguiente que el worker tiene que hacer con este pago.
PASO_CARGO = "cargo"                      # cobrar al pagador          -> clave {id}:cargo
PASO_ABONO = "abono"                      # abonar al cobrador         -> clave {id}:abono
PASO_COMPENSA = "compensa"                # devolver el cargo          -> clave {id}:compensa
PASO_REEMBOLSO_CARGO = "reembolso_cargo"  # reembolso: cobrar al cobrador -> clave {id}:reembolso_cargo
PASO_REEMBOLSO_ABONO = "reembolso_abono"  # reembolso: abonar al pagador  -> clave {id}:reembolso_abono
PASO_FIN = "fin"                          # nada que hacer
PASOS = (PASO_CARGO, PASO_ABONO, PASO_COMPENSA, PASO_REEMBOLSO_CARGO, PASO_REEMBOLSO_ABONO, PASO_FIN)


def clave_banco(pago_id: str, paso: str) -> str:
    """Idempotency-Key que se envía al Banco para un paso de un pago. Nunca aleatoria."""
    return f"{pago_id}:{paso}"


ESQUEMA = """
CREATE TABLE IF NOT EXISTS pagos (
  id             TEXT PRIMARY KEY,
  creador        TEXT NOT NULL,              -- sub del servicio que lo creó (dueño para GET y reembolso)
  pagador_iban   TEXT NOT NULL,
  cobrador_iban  TEXT NOT NULL,
  importe_cent   INTEGER NOT NULL CHECK (importe_cent >= 0),
  concepto       TEXT NOT NULL,
  estado         TEXT NOT NULL DEFAULT 'pendiente'
                 CHECK (estado IN ('pendiente','cargado','completado','rechazado','reembolsado')),
  paso           TEXT NOT NULL DEFAULT 'cargo'
                 CHECK (paso IN ('cargo','abono','compensa','reembolso_cargo','reembolso_abono','fin')),
  motivo         TEXT,                       -- por qué se rechazó, para humanos
  intentos       INTEGER NOT NULL DEFAULT 0, -- intentos en el paso actual
  proximo        REAL NOT NULL DEFAULT 0,    -- no reintentar antes de este instante (backoff)
  lease_dueno    TEXT,                       -- worker que lo ha reclamado
  lease_hasta    REAL NOT NULL DEFAULT 0,    -- la reclamación caduca en este instante
  creado         REAL NOT NULL DEFAULT (unixepoch('subsec')),
  actualizado    REAL NOT NULL DEFAULT (unixepoch('subsec'))
);
CREATE INDEX IF NOT EXISTS idx_pagos_trabajo ON pagos (paso, proximo, lease_hasta);
CREATE INDEX IF NOT EXISTS idx_pagos_estado  ON pagos (estado);
CREATE INDEX IF NOT EXISTS idx_pagos_creado  ON pagos (creado);

-- Una fila por cada paso que el Banco CONFIRMÓ. Evidencia para las comprobaciones de integridad:
-- todo pago completado tiene exactamente un cargo y un abono del mismo importe.
CREATE TABLE IF NOT EXISTS pagos_movimientos (
  pago_id       TEXT NOT NULL REFERENCES pagos(id),
  paso          TEXT NOT NULL,
  importe_cent  INTEGER NOT NULL,
  confirmado    REAL NOT NULL DEFAULT (unixepoch('subsec')),
  PRIMARY KEY (pago_id, paso)
);
"""

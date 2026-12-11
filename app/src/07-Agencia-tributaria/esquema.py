# la tabla declaraciones es también la cola: al estar en la base de datos no se pierde
# ninguna declaración aunque se caiga una réplica
ESQUEMA = """
CREATE TABLE IF NOT EXISTS declaraciones (
  id TEXT PRIMARY KEY,
  contribuyente TEXT,
  ejercicio INTEGER,
  ingresos_cent INTEGER,
  iban TEXT,
  creado REAL DEFAULT (unixepoch('subsec')),
  estado TEXT DEFAULT 'recibida',
  resultado TEXT,
  cuota_cent INTEGER,
  retenciones_cent INTEGER,
  importe_cent INTEGER,
  cobro_estado TEXT,
  cobro_intentos INTEGER DEFAULT 0,
  cobro_proximo REAL DEFAULT 0,
  cobro_error TEXT,
  pago_id TEXT,
  cobrado REAL
);

CREATE TABLE IF NOT EXISTS movimientos (
  evento_id TEXT PRIMARY KEY,
  iban TEXT,
  titular TEXT,
  tipo TEXT,
  importe_cent INTEGER,
  retencion_cent INTEGER DEFAULT 0,
  fecha TEXT
);

-- retenciones() y la situación buscan por titular; sin índice recorrerían toda la tabla
CREATE INDEX IF NOT EXISTS movimientos_titular ON movimientos(titular);
"""

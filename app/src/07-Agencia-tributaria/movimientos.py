def registrar(c, evento):
    mov = evento["datos"]
    importe = mov.get("importe_cent") or 0
    retencion = importe if mov.get("tipo") == "retencion" else mov.get("retencion_cent") or 0
    # se guarda aunque falten campos: si diéramos error, el banco reintentaría el evento para siempre
    c.execute("INSERT INTO movimientos (evento_id, iban, titular, tipo, importe_cent, retencion_cent, fecha)"
              " VALUES (?,?,?,?,?,?,?)",
              (evento["id"], mov.get("iban"), mov.get("titular"), mov.get("tipo"), importe, retencion,
               mov.get("fecha") or evento.get("fecha")))


# por titular y no por iban: el iban lo escribe el usuario y podría poner el de otro.
# solo cuentan las del año de la declaración (la fecha empieza por el año: 2025-06-01...)
def retenciones(c, contribuyente, ejercicio):
    total = c.execute("SELECT SUM(retencion_cent) FROM movimientos WHERE titular=? AND substr(fecha, 1, 4)=?",
                      (contribuyente, str(ejercicio))).fetchone()[0]
    return total or 0


# el iban lo escribe el usuario: solo nos fiamos si el banco ya nos lo ha mandado a su nombre
def es_suyo(c, iban, contribuyente):
    return c.execute("SELECT 1 FROM movimientos WHERE iban=? AND titular=? LIMIT 1",
                     (iban, contribuyente)).fetchone() is not None


def de_contribuyente(c, contribuyente):
    filas = c.execute("SELECT * FROM movimientos WHERE titular=?", (contribuyente,)).fetchall()
    return [dict(fila) for fila in filas]

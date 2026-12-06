def registrar(c, evento):
    mov = evento["datos"]
    importe = mov.get("importe_cent") or 0
    retencion = importe if mov.get("tipo") == "retencion" else mov.get("retencion_cent") or 0
    # se guarda aunque falten campos: si diéramos error, el banco reintentaría el evento para siempre
    c.execute("INSERT INTO movimientos (evento_id, iban, titular, tipo, importe_cent, retencion_cent, fecha)"
              " VALUES (?,?,?,?,?,?,?)",
              (evento["id"], mov.get("iban"), mov.get("titular"), mov.get("tipo"), importe, retencion,
               mov.get("fecha") or evento.get("fecha")))


def retenciones(c, contribuyente, iban):
    total = c.execute("SELECT SUM(retencion_cent) FROM movimientos WHERE iban=? OR titular=?",
                      (iban, contribuyente)).fetchone()[0]
    return total or 0


def de_contribuyente(c, contribuyente):
    filas = c.execute("SELECT * FROM movimientos WHERE titular=? OR iban IN"
                      " (SELECT iban FROM declaraciones WHERE contribuyente=?)",
                      (contribuyente, contribuyente)).fetchall()
    return [dict(fila) for fila in filas]

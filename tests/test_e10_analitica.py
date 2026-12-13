"""E10 · Analítica (hito S12): GET /v1/analitica/siniestralidad."""
import uuid

from app.comun import db
from tests.conftest import cab
from tests.e10_comun import E10, SINIESTROS, POLIZAS, entorno_e10, poliza  # noqa: F401

analitica = E10.analitica

def foto():
    """La analítica en este momento, calculada directamente (sin HTTP)."""
    with db.lectura() as c:
        return analitica.calcular(c)
    
def uid(prefijo):
    """Ids únicos: la base de datos es compartida y el ingreso es UNIQUE."""
    return f"{prefijo}-{uuid.uuid4().hex[:8]}"

def siniestro(poliza_id, total_cent, pagado=False):
    """Crea un siniestro como lo haría alta.medica; si pagado=True lo marca como pagado."""
    with db.transaccion() as c:
        s = SINIESTROS.crear(c, poliza_id, uid("ing"), total_cent)
        if pagado:
            c.execute("UPDATE siniestros SET estado = 'pagado' WHERE id = ?", (s["id"],))
    return s

def test_cuenta_por_plan_y_estado():
    antes = foto()

    b1, b2, comp = poliza(uid("pol"), plan="basico"), poliza(uid("pol"), plan="basico"), poliza(uid("pol"), plan="completo")
    siniestro(b1, 10_000)                     # basico: copago 3000, queda pendiente
    siniestro(comp, 20_000, pagado=True)      # completo: sin copago, pagado
    siniestro(uid("pol-fantasma"), 5_000)     # póliza que no existe → sin_poliza / no_cubierto

    despues = foto()

    def delta(plan, campo):
        return despues["planes"][plan][campo] - antes["planes"].get(plan, analitica._vacio())[campo]

    assert delta("basico", "polizas") == 2
    assert delta("basico", "siniestros") == 1
    assert delta("basico", "total_cent") == 10_000
    assert delta("basico", "copago_cent") == 3_000
    assert delta("basico", "pagados_cent") == 0          # pendiente no cuenta como pagado

    assert delta("completo", "polizas") == 1
    assert delta("completo", "pagados_cent") == 20_000   # pagado sí cuenta

    assert delta("sin_poliza", "siniestros") == 1
    assert despues["planes"]["sin_poliza"]["por_estado"]["no_cubierto"] >= 1

    assert despues["totales"]["siniestros"] - antes["totales"]["siniestros"] == 3
    
def test_pagados_cuadra_con_auditoria():
    siniestro(poliza(uid("pol"), plan="completo"), 7_500, pagado=True)
    with db.lectura() as c:
        auditoria = SINIESTROS.auditoria(c)
        total = analitica.calcular(c)["totales"]
    assert total["pagados_cent"] == auditoria["pagados_cent"]
    assert total["siniestros"] == auditoria["siniestros"]
    
def test_solo_el_inspector(cli):
    ruta = "/v1/analitica/siniestralidad"
    assert cli.get(ruta).status_code == 401                                        # sin token
    assert cli.get(ruta, headers=cab("ana", "ciudadano")).status_code == 403       # otro rol
    assert cli.get(ruta, headers=cab("servicio-hospital", "servicio")).status_code == 403   # ni otro servicio
    r = cli.get(ruta, headers=cab("x", "inspector"))
    assert r.status_code == 200
    assert set(POLIZAS.PLANES) <= set(r.json()["planes"])                          # salen todos los planes

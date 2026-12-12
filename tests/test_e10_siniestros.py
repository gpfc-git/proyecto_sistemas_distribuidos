"""E10: siniestros con idempotencia (hitos S2 y S7). Un siniestro por ingreso, pase lo que pase."""
from app.comun import db
from tests.conftest import cab
from tests.e10_comun import SINIESTROS, contar, poliza, cubeta_por_prueba  # noqa: F401

HOSPITAL = dict(sub="servicio-hospital", rol="servicio")     # el sub del Hospital (seguridad.HOSPITAL_SUB)


def post(cli, cuerpo, clave, **quien):
    return cli.post("/v1/siniestros", json=cuerpo, headers=cab(**(quien or HOSPITAL), **{"Idempotency-Key": clave}))


def test_crea_siniestro_pendiente(cli):
    poliza("pol-1")
    r = post(cli, {"poliza": "pol-1", "ingreso": "ing-1", "importe_cent": 120000}, "k-1")
    assert r.status_code == 201
    s = r.json()
    assert s["estado"] == "pendiente" and s["ingreso"] == "ing-1" and s["importe_cent"] == 120000


def test_misma_clave_no_crea_otro(cli):
    poliza("pol-1")
    cuerpo = {"poliza": "pol-1", "ingreso": "ing-2", "importe_cent": 5000}
    r1 = post(cli, cuerpo, "k-2")
    r2 = post(cli, cuerpo, "k-2")
    assert r1.status_code == r2.status_code == 201
    assert r2.headers.get("Idempotent-Replayed") == "true"
    assert r1.json() == r2.json()
    assert contar("ing-2") == 1


def test_mismo_ingreso_con_otra_clave_devuelve_el_mismo(cli):
    poliza("pol-1")
    cuerpo = {"poliza": "pol-1", "ingreso": "ing-3", "importe_cent": 7000}
    r1 = post(cli, cuerpo, "k-3a")
    r2 = post(cli, cuerpo, "k-3b")
    assert r1.json()["id"] == r2.json()["id"]
    assert contar("ing-3") == 1


def test_misma_clave_otro_cuerpo_409(cli):
    poliza("pol-1")
    post(cli, {"poliza": "pol-1", "ingreso": "ing-4", "importe_cent": 100}, "k-4")
    r = post(cli, {"poliza": "pol-1", "ingreso": "ing-4", "importe_cent": 999}, "k-4")
    assert r.status_code == 409


def test_entradas_no_validas_400(cli):
    poliza("pol-1")
    malos = [{"poliza": "pol-1", "ingreso": "x", "importe_cent": -1},               # negativo
             {"poliza": "pol-1", "ingreso": "x", "importe_cent": 100_000_001},      # por encima del contrato
             {"poliza": "pol-1", "ingreso": "x", "importe_cent": 1, "extra": 1},    # campo de más
             {"poliza": "pol-1", "importe_cent": 1}]                                # falta el ingreso
    for i, cuerpo in enumerate(malos):
        assert post(cli, cuerpo, f"k-5-{i}").status_code == 400
    sin_clave = cli.post("/v1/siniestros", json={"poliza": "pol-1", "ingreso": "x", "importe_cent": 1},
                         headers=cab(**HOSPITAL))
    assert sin_clave.status_code == 400


def test_ciudadano_no_puede_crear_403(cli):
    poliza("pol-1")
    r = post(cli, {"poliza": "pol-1", "ingreso": "ing-6", "importe_cent": 1}, "k-6", sub="ana", rol="ciudadano")
    assert r.status_code == 403
    assert contar("ing-6") == 0


def test_poliza_inexistente_404(cli):
    r = post(cli, {"poliza": "no-existe", "ingreso": "ing-7", "importe_cent": 1}, "k-7")
    assert r.status_code == 404
    assert contar("ing-7") == 0


def test_leer_quien_puede(cli):
    poliza("pol-2", titular="luis")
    sid = post(cli, {"poliza": "pol-2", "ingreso": "ing-8", "importe_cent": 300}, "k-8").json()["id"]
    assert cli.get(f"/v1/siniestros/{sid}", headers=cab(**HOSPITAL)).status_code == 200
    assert cli.get(f"/v1/siniestros/{sid}", headers=cab("luis", "ciudadano")).status_code == 200
    assert cli.get(f"/v1/siniestros/{sid}", headers=cab("insp", "inspector")).status_code == 200
    assert cli.get(f"/v1/siniestros/{sid}", headers=cab("ana", "ciudadano")).status_code == 403
    assert cli.get("/v1/siniestros/no-existe", headers=cab(**HOSPITAL)).status_code == 404


def test_auditoria_cuenta_solo_lo_pagado(cli):
    poliza("pol-3")
    a = post(cli, {"poliza": "pol-3", "ingreso": "ing-9a", "importe_cent": 1000}, "k-9a").json()
    post(cli, {"poliza": "pol-3", "ingreso": "ing-9b", "importe_cent": 2000}, "k-9b")
    with db.lectura() as c:
        antes = SINIESTROS.auditoria(c)
    with db.transaccion() as c:
        c.execute("UPDATE siniestros SET estado='pagado' WHERE id=?", (a["id"],))
    with db.lectura() as c:
        despues = SINIESTROS.auditoria(c)
    assert despues["siniestros"] == antes["siniestros"]
    assert despues["pagados_cent"] == antes["pagados_cent"] + 1000

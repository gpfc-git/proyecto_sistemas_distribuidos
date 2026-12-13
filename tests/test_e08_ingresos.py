"""E08: camas."""
import pytest

from app.comun import db
from app.main import app
from tests.conftest import cab
from tests.test_e08_esqueleto import cargar_e08

E08 = cargar_e08()
if not getattr(app.state, "e08_montado", False):
    app.include_router(E08.router)
    app.state.e08_montado = True
db.crear_esquema(E08.ESQUEMA)


@pytest.mark.parametrize("rol", ["servicio", "inspector"])
def test_camas_libres_por_planta(cli, rol):
    r = cli.get("/v1/camas", headers=cab("x", rol))
    assert r.status_code == 200
    assert r.json() == {"libres_por_planta": {"1": 2, "2": 2}}


def test_un_ciudadano_no_ve_las_camas(cli):
    assert cli.get("/v1/camas", headers=cab("ana", "ciudadano")).status_code == 403


def test_sin_token_401(cli):
    assert cli.get("/v1/camas").status_code == 401


def test_planta_llena_sale_con_cero(cli):
    with db.transaccion() as c:
        c.execute("UPDATE camas SET paciente = id_cama WHERE planta = 1 OR id_cama = '201'")
    try:
        r = cli.get("/v1/camas", headers=cab("x", "servicio"))
        assert r.json() == {"libres_por_planta": {"1": 0, "2": 1}}
    finally:
        with db.transaccion() as c:
            c.execute("UPDATE camas SET paciente = NULL")

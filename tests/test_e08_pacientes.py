from app.comun import db
from app.main import app
from tests.conftest import cab
from tests.test_e08_esqueleto import cargar_e08

E08 = cargar_e08()
app.include_router(E08.router)
db.crear_esquema(E08.ESQUEMA)

PAC = {"id": "ana", "nombre": "Ana", "poliza": "P1"}


def alta(cli, body=PAC, key="a1", rol="servicio"):
    extra = {"Idempotency-Key": key} if key else {}
    return cli.post("/v1/pacientes", json=body, headers=cab("emergencias", rol, **extra))


def test_alta(cli):
    assert alta(cli).status_code == 201


def test_alta_idempotente(cli):
    p = {"id": "bea", "nombre": "Bea", "poliza": "P2"}
    r1, r2 = alta(cli, p, "k-bea"), alta(cli, p, "k-bea")
    assert r1.status_code == 201 and r2.status_code == 201 and r1.json() == r2.json()


def test_alta_sin_idempotency_key(cli):
    assert alta(cli, {"id": "x1", "nombre": "X", "poliza": "P"}, key=None).status_code == 400


def test_alta_campo_extra(cli):
    assert alta(cli, {**PAC, "id": "x2", "extra": 1}, "k2").status_code == 400


def test_alta_campo_vacio_o_largo(cli):
    assert alta(cli, {**PAC, "id": "x3", "nombre": ""}, "k3").status_code == 400
    assert alta(cli, {**PAC, "id": "x4", "poliza": "a" * 201}, "k4").status_code == 400
    assert alta(cli, {"id": "x5", "nombre": "X"}, "k5").status_code == 400


def test_alta_rol_incorrecto(cli):
    assert alta(cli, {**PAC, "id": "x6"}, "k6", rol="ciudadano").status_code == 403


def test_obtener():
    with db.lectura() as c:
        assert E08.pacientes.obtener(c, "ana")["nombre"] == "Ana"
        assert E08.pacientes.obtener(c, "nadie") is None


def test_historia(cli, monkeypatch):
    alta(cli, {"id": "hist1", "nombre": "H", "poliza": "P"}, "kh")
    monkeypatch.setattr(E08.ingresos, "de_paciente",
                        lambda c, id: [{"id": "i1", "motivo": "fiebre", "medico": "dra"}])
    # el propio paciente
    r = cli.get("/v1/pacientes/hist1/historia", headers=cab("hist1", "ciudadano"))
    assert r.status_code == 200 and r.json()["ingresos"][0]["id"] == "i1"
    # su médico: el profesional que lo ingresó
    r = cli.get("/v1/pacientes/hist1/historia", headers=cab("dra", "profesional"))
    assert r.status_code == 200
    # otro profesional, que no lo ingresó
    r = cli.get("/v1/pacientes/hist1/historia", headers=cab("otro", "profesional"))
    assert r.status_code == 403


def test_historia_ajeno_403(cli, monkeypatch):
    monkeypatch.setattr(E08.ingresos, "de_paciente", lambda c, id: [])
    r = cli.get("/v1/pacientes/ana/historia", headers=cab("otro", "ciudadano"))
    assert r.status_code == 403


def test_historia_no_existe_404(cli):
    assert cli.get("/v1/pacientes/nadie/historia", headers=cab("nadie", "ciudadano")).status_code == 404


def _incidente(evento_id, incidente_id="inc-001"):
    return {"id": evento_id, "tipo": "incidente.asignado", "origen": "emergencias",
            "datos": {"incidente_id": incidente_id, "llamante": "ciudadano-001",
                      "gravedad": 5, "prioridad": "alta"}}


def _contar(incidente_id):
    with db.lectura() as c:
        return c.execute("SELECT COUNT(*) FROM incidentes WHERE incidente_id=?", (incidente_id,)).fetchone()[0]


def test_incidente_asignado_se_registra():
    with db.transaccion() as c:
        E08.pacientes.al_recibir_evento(c, _incidente("ev-1"))
    assert _contar("inc-001") == 1
    with db.lectura() as c:
        assert E08.pacientes.auditoria(c)["incidentes_recibidos"] >= 1


def test_incidente_asignado_repetido_no_duplica():
    with db.transaccion() as c:
        E08.pacientes.al_recibir_evento(c, _incidente("ev-2", "inc-002"))
        E08.pacientes.al_recibir_evento(c, _incidente("ev-2", "inc-002"))      # mismo evento
        E08.pacientes.al_recibir_evento(c, _incidente("ev-3", "inc-002"))      # mismo incidente
    assert _contar("inc-002") == 1


def test_incidente_asignado_no_ingresa_a_nadie():
    with db.lectura() as c:
        antes = c.execute("SELECT COUNT(*) FROM ingresos").fetchone()[0]
    with db.transaccion() as c:
        E08.pacientes.al_recibir_evento(c, _incidente("ev-4", "inc-004"))
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM ingresos").fetchone()[0] == antes

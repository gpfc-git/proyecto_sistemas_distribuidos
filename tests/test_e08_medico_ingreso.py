"""El médico del historial procede del token que registra el ingreso."""
from app.comun import db
from tests.conftest import cab
from tests.test_e08_crear_ingreso import E08, hospital


def test_historial_conserva_medico_del_token_al_repetir_y_dar_alta(hospital):
    headers = cab("doctora-ana", "profesional", **{"Idempotency-Key": "ingreso-medico"})
    datos = {"paciente": "p0", "motivo": "Prueba"}
    primero = hospital.post("/v1/ingresos", json=datos, headers=headers)
    assert primero.status_code == 201
    repetido = hospital.post("/v1/ingresos", json=datos, headers=headers)
    assert repetido.json() == primero.json()
    ingreso_id = primero.json()["id"]
    alta = hospital.post(
        f"/v1/ingresos/{ingreso_id}/alta", json={},
        headers=cab("doctor-luis", "profesional", **{"Idempotency-Key": "alta-medico"}),
    )
    assert alta.status_code == 201
    with db.lectura() as c:
        historial = E08.ingresos.de_paciente(c, "p0")
        assert len(historial) == 1
        assert historial[0]["medico"] == "doctora-ana"
        assert historial[0]["estado"] == "alta"
        assert c.execute("SELECT COUNT(*) FROM medicos_ingresos").fetchone()[0] == 1


def test_historial_anterior_sin_medico_no_inventa_identidad(hospital):
    with db.transaccion() as c:
        c.execute(
            "INSERT INTO ingresos "
            "(id, paciente, poliza, id_cama, motivo, estado, cobertura, importe_cent, creado) "
            "VALUES ('anterior', 'p0', 'poliza-0', '101', 'Prueba', 'alta', "
            "'cubierto', 50000, '2026-12-10T10:00:00+00:00')"
        )
    with db.lectura() as c:
        assert E08.ingresos.de_paciente(c, "p0")[0]["medico"] is None

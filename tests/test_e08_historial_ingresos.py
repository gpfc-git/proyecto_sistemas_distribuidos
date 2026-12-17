"""Persistencia e historial de ingresos, sin servicios externos."""
import sqlite3

import pytest

from tests.test_e08_esqueleto import cargar_e08

E08 = cargar_e08()


@pytest.fixture
def conexion():
    with sqlite3.connect(":memory:") as c:
        c.row_factory = sqlite3.Row
        c.executescript(E08.ingresos.ESQUEMA)
        yield c


def guardar(c, id, paciente="ana", cama="101", estado="activo"):
    c.execute(
        "INSERT INTO ingresos "
        "(id, paciente, poliza, id_cama, motivo, estado, cobertura, importe_cent, creado, alta) "
        "VALUES (?, ?, 'poliza-prueba', ?, 'prueba', ?, 'cubierto', 50000, ?, ?)",
        (id, paciente, cama, estado, "2026-12-17T09:00:00+00:00",
         "2026-12-17T10:00:00+00:00" if estado == "alta" else None),
    )


def test_historia_vacia_y_solo_del_paciente(conexion):
    assert E08.ingresos.de_paciente(conexion, "ana") == []
    guardar(conexion, "ingreso-ana")
    guardar(conexion, "ingreso-luis", "luis", "202")
    historia = E08.ingresos.de_paciente(conexion, "ana")
    assert [f["id"] for f in historia] == ["ingreso-ana"]
    assert isinstance(historia[0], dict)
    assert historia[0]["id_cama"] == "101"


def test_auditoria_cuenta_ingresos_y_altas(conexion):
    assert E08.ingresos.auditoria(conexion) == {
        "camas_totales": 4, "camas_ocupadas": 0, "ingresos": 0, "altas": 0,
    }
    guardar(conexion, "anterior", estado="alta")
    guardar(conexion, "actual")
    conexion.execute("UPDATE camas SET paciente='ana' WHERE id_cama='101'")
    assert E08.ingresos.auditoria(conexion) == {
        "camas_totales": 4, "camas_ocupadas": 1, "ingresos": 2, "altas": 1,
    }
    assert [f["id"] for f in E08.ingresos.de_paciente(conexion, "ana")] == ["actual", "anterior"]


@pytest.mark.parametrize("paciente,cama", [("ana", "202"), ("luis", "101")])
def test_no_admite_dos_ingresos_activos_del_paciente_o_cama(conexion, paciente, cama):
    guardar(conexion, "primero")
    with pytest.raises(sqlite3.IntegrityError):
        guardar(conexion, "segundo", paciente, cama)

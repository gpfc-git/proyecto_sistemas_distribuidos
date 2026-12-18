"""Privacidad, retencion y lectura del observador; sin llamadas externas."""
import importlib

from fastapi.testclient import TestClient

registro = importlib.import_module("app.src.08-Hospital.observabilidad.registro")


def test_registro_acotado_y_sin_identificadores(tmp_path, monkeypatch):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "registro.db"))
    monkeypatch.setattr(registro, "MAX_FILAS", 3)
    for i in range(5):
        registro.guardar(traza=str(i), replica="api-1", origen="clientes", destino="hospital",
                         metodo="GET", ruta="/v1/pacientes/dato-privado/historia?token=oculto",
                         codigo=200, ms=4)
    filas = registro.ultimas()
    assert len(filas) == 3
    assert {f["traza"] for f in filas} == {"2", "3", "4"}
    assert all(f["ruta"] == "/v1/pacientes/{id}/historia" for f in filas)
    assert "dato-privado" not in str(filas) and "oculto" not in str(filas)


def test_observa_rechazo_sin_copiar_cuerpo_o_cabeceras(tmp_path, monkeypatch):
    mod = importlib.import_module("app.src.08-Hospital.observabilidad.servidor")
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "registro.db"))

    async def respuesta_simulada(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 429, "headers": []})
        await send({"type": "http.response.body", "body": b"{}", "more_body": False})

    monkeypatch.setattr(mod, "hospital", respuesta_simulada)
    cliente = TestClient(mod.Observador())
    respuesta = cliente.post("/v1/ingresos", content=b"privado",
                             headers={"X-Request-Id": "no-guardar", "Authorization": "no-guardar"})
    assert respuesta.status_code == 429
    fila = registro.ultimas()[0]
    assert fila["codigo"] == 429 and fila["bytes_entrada"] == 7 and fila["bytes_salida"] == 2
    assert "privado" not in str(fila) and "no-guardar" not in str(fila)
    assert len(fila["traza"]) == 32
    cliente.close()


def test_panel_rechaza_host_ajeno_y_marca_simulacion(tmp_path, monkeypatch):
    panel = importlib.import_module("app.src.08-Hospital.observabilidad.panel")
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "registro.db"))
    cliente = TestClient(panel.app)
    assert cliente.get("/api/estado", headers={"Host": "sitio-ajeno.example"}).status_code == 403
    respuesta = cliente.get("/api/estado")
    assert respuesta.status_code == 200 and respuesta.json()["simulado"] is True
    assert respuesta.headers["Cache-Control"] == "no-store"
    monkeypatch.setenv("LABORATORIO_HOSPITAL", "1")
    assert cliente.post("/api/demostracion", json={},
                        headers={"Origin": "https://sitio-ajeno.example"}).status_code == 403
    monkeypatch.setattr(panel, "SIMULADO", False)
    assert cliente.post("/api/demostracion", json={},
                        headers={"Origin": "http://testserver"}).status_code == 403
    cliente.close()

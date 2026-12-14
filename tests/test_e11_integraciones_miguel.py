import json
import time
from importlib import import_module

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import config
from app.comun import auth, cliente, db, eventos, registro
from dev import identidad_falsa
from tests.test_e11_fixtures import monkeypatch, red_bloqueada, sondeo_aislado  # noqa: F401

integraciones = import_module("app.src.11-Centro-de-emergencias-112.integraciones")
transporte_p08 = import_module("app.src.11-Centro-de-emergencias-112.transporte")
_llamar_original = cliente.llamar
_token_original = cliente.token_servicio
_enviar_pendientes_original = eventos._enviar_pendientes


@pytest.fixture(autouse=True)
def destinos_simulados(monkeypatch):
    monkeypatch.setattr(config, "IDENTIDAD_URL", "https://identidad.test")
    monkeypatch.setattr(config, "CIUDAD", {})
    monkeypatch.setenv("URL_HOSPITAL", "")
    monkeypatch.setenv("URL_NOTIFICACIONES", "")


@pytest.fixture
def transporte(monkeypatch):
    monkeypatch.setenv("URL_HOSPITAL", "https://hospital.test")
    monkeypatch.setenv("URL_NOTIFICACIONES", "https://notificaciones.test")
    monkeypatch.setattr(cliente, "_circuitos", {})
    monkeypatch.setattr(cliente, "token_servicio", lambda: "token-sintetico")

    def instalar(handler):
        def request(metodo, url, **kwargs):
            with httpx.Client(transport=httpx.MockTransport(handler)) as mock:
                return mock.request(metodo, url, **kwargs)

        monkeypatch.setattr(cliente.httpx, "request", request)
        monkeypatch.setattr(cliente, "llamar", _llamar_original)

    return instalar


@pytest.mark.parametrize(
    ("codigo", "cuerpo", "estado", "motivo"),
    [
        (200, {"urgencias": 1}, "pendiente", "asignacion_sin_acuerdo"),
        (200, {"urgencias": 0}, "pendiente", "sin_camas"),
        (200, {"libres_por_planta": {"1": 0, "2": 1}}, "pendiente", "asignacion_sin_acuerdo"),
        (200, {"libres_por_planta": {"1": 0}}, "pendiente", "sin_camas"),
        (200, {"libres_por_planta": {"1": True}}, "fallo_controlado", "respuesta_camas_invalida"),
        (200, {}, "pendiente", "sin_camas"),
        (200, {"urgencias": True}, "fallo_controlado", "respuesta_camas_invalida"),
        (200, {"urgencias": -1}, "fallo_controlado", "respuesta_camas_invalida"),
        (200, {"urgencias": "1"}, "fallo_controlado", "respuesta_camas_invalida"),
        (200, [], "fallo_controlado", "respuesta_camas_invalida"),
        (200, None, "fallo_controlado", "respuesta_camas_invalida"),
        (403, {}, "fallo_controlado", "error_http"),
        (503, {}, "fallo_controlado", "error_http"),
    ],
)
def test_hospital_respuestas(transporte, codigo, cuerpo, estado, motivo):
    def atender(peticion):
        assert peticion.method == "GET"
        assert peticion.url.path == "/v1/camas"
        assert peticion.headers["authorization"] == "Bearer token-sintetico"
        assert peticion.headers["x-request-id"] == "peticion-sintetica"
        assert all(valor == 2 for valor in peticion.extensions["timeout"].values())
        return httpx.Response(codigo, json=cuerpo)

    transporte(atender)
    contexto = registro.fijar_id("peticion-sintetica")
    try:
        assert integraciones.asignar(object()) == integraciones.ResultadoAsignacion(estado, motivo)
    finally:
        registro._id.reset(contexto)


@pytest.mark.parametrize(
    ("error", "motivo"),
    [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "dependencia_no_disponible")],
)
def test_hospital_circuito_y_recuperacion(monkeypatch, transporte, error, motivo):
    reloj = [100.0]
    monkeypatch.setattr(cliente.time, "time", lambda: reloj[0])
    llamadas = []

    def atender(peticion):
        llamadas.append(peticion)
        if reloj[0] == 100:
            raise error("fallo simulado", request=peticion)
        return httpx.Response(200, json={"urgencias": 1})

    transporte(atender)
    for intento in range(1, 6):
        assert integraciones.asignar(None).motivo == motivo
        assert len(llamadas) == intento
    assert integraciones.asignar(None).motivo == "circuito_abierto"
    assert len(llamadas) == 5
    reloj[0] += 31
    assert integraciones.asignar(None).motivo == "asignacion_sin_acuerdo"
    assert cliente.circuito("hospital").fallos == 0


def test_hospital_sin_url(monkeypatch, transporte):
    monkeypatch.setenv("URL_HOSPITAL", "")
    transporte(lambda _: pytest.fail("No debe hacer ninguna petición"))
    assert integraciones.asignar(None).motivo == "hospital_sin_configurar"


def test_reintentos_comunes_solo_idempotentes(monkeypatch, transporte):
    esperas = []
    monkeypatch.setattr(cliente.time, "sleep", esperas.append)
    monkeypatch.setattr(cliente.random, "uniform", lambda *_: 1)
    peticiones = []

    def atender(peticion):
        peticiones.append(peticion)
        return httpx.Response(503 if len(peticiones) < 3 else 200)

    transporte(atender)
    with pytest.raises(httpx.HTTPStatusError):
        cliente.llamar("hospital", "POST", "/simulado")
    assert len(peticiones) == 1
    assert esperas == []
    peticiones.clear()
    assert cliente.llamar("hospital", "GET", "/v1/camas").status_code == 200
    assert esperas == [0.1, 0.2]


def test_token_servicio_e_identidad_falsa(monkeypatch):
    identidad = TestClient(identidad_falsa.app)
    solicitudes = []
    monkeypatch.setattr(cliente, "_token", {"valor": None, "hasta": 0})
    monkeypatch.setattr(auth, "_cache", {"claves": {}, "hasta": 0})
    monkeypatch.setattr(config, "SERVICIO_USUARIO", "servicio-emergencias-sintetico")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "dev")

    def emitir(url, *, json, timeout):
        assert url.endswith("/v1/tokens") and timeout == 2
        solicitudes.append(json["usuario"])
        return identidad.post("/v1/tokens", json=json)

    monkeypatch.setattr(cliente.httpx, "post", emitir)
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: identidad.get("/.well-known/jwks.json"))
    token = cliente.token_servicio()
    assert auth.verificar(token)["rol"] == "servicio"
    assert cliente.token_servicio() == token
    assert solicitudes == ["servicio-emergencias-sintetico"]


@pytest.mark.parametrize("id_,gravedad", [(" ", 5), ("inc-1", 0), ("inc-1", True)])
def test_datos_evento_invalidos(id_, gravedad):
    with pytest.raises(ValidationError):
        integraciones.DatosIncidenteAsignado(incidente_id=id_, gravedad=gravedad)


def test_outbox_recupera_identificador_y_destino_descarta_repetidos(monkeypatch, tmp_path, transporte):
    enviar_pendientes = _enviar_pendientes_original
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    datos = integraciones.DatosAvisoAsignacion(
        incidente_id="inc-sintetico", gravedad=5, llamante="sub-ciudadano-sintetico",
    )
    monkeypatch.setattr(config, "SERVICIO", "emergencias")
    with db.lectura() as c, pytest.raises(RuntimeError):
        integraciones.encolar_incidente_asignado(c, datos)
    with pytest.raises(ValueError), db.transaccion() as c:
        integraciones.encolar_incidente_asignado(c, datos)
        raise ValueError("Rollback del cambio de estado")
    assert eventos.pendientes() == 0
    with db.transaccion() as c:
        evento_id = integraciones.encolar_incidente_asignado(c, datos)

    entregas = []
    intentos = []

    def destino(peticion):
        assert peticion.url.path == "/v1/eventos"
        cuerpo = json.loads(peticion.content)
        assert peticion.headers["idempotency-key"] == cuerpo["id"] == evento_id
        assert cuerpo["tipo"] == "incidente.asignado"
        assert set(cuerpo) == {"id", "tipo", "origen", "fecha", "datos"}
        assert cuerpo["origen"] == "emergencias"
        assert cuerpo["datos"] == {
            "incidente_id": "inc-sintetico", "gravedad": 5,
            "llamante": "sub-ciudadano-sintetico", "prioridad": "alta",
        }
        intentos.append(peticion.content)
        if len(intentos) == 1:
            return httpx.Response(503)
        # Una transacción de escritura disponible demuestra que el envío quedó fuera de ella.
        with db.transaccion() as c:
            if eventos.registrar_recibido(c, cuerpo):
                entregas.append(cuerpo["id"])
        if len(intentos) == 2:
            raise httpx.ReadTimeout("acuse perdido", request=peticion)
        return httpx.Response(200)

    transporte(destino)
    reloj = [time.time()]
    monkeypatch.setattr(eventos.time, "time", lambda: reloj[0])
    enviar_pendientes()
    assert eventos.pendientes() == 1
    enviar_pendientes()
    assert len(intentos) == 1
    reloj[0] += 1
    enviar_pendientes()
    assert eventos.pendientes() == 1
    reloj[0] += 2
    enviar_pendientes()
    assert eventos.pendientes() == 0
    assert intentos == [intentos[0]] * 3
    assert entregas == [evento_id]


def test_evento_hospital_se_encola_solo_si_se_solicita(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "destinos.sqlite"))
    db.crear_esquema()
    datos = integraciones.DatosAvisoAsignacion(
        incidente_id="inc-sintetico", gravedad=5, llamante="sub-ciudadano-sintetico",
    )
    monkeypatch.setattr(config, "SERVICIO", "emergencias")
    with db.transaccion() as c:
        aviso = integraciones.encolar_incidente_asignado(c, datos)
        hospital = integraciones.encolar_incidente_asignado(c, datos, destino="hospital")
    assert aviso != hospital
    with db.lectura() as c:
        filas = c.execute("SELECT id, destino FROM outbox").fetchall()
    assert dict(map(tuple, filas)) == {aviso: "notificaciones", hospital: "hospital"}


@pytest.mark.parametrize(
    ("variable", "motivo"),
    [("URL_HOSPITAL", "hospital_transporte_inseguro"),
     ("IDENTIDAD_URL", "identidad_transporte_inseguro")],
)
def test_worker_bloquea_http_antes_de_pedir_token(monkeypatch, transporte, variable, motivo):
    transporte(lambda _: pytest.fail("No debe hacer ninguna petición"))
    monkeypatch.setattr(cliente, "token_servicio", lambda: pytest.fail("No debe pedir token"))
    if variable == "IDENTIDAD_URL":
        monkeypatch.setattr(config, variable, "http://publico.invalid")
    else:
        monkeypatch.setenv(variable, "http://publico.invalid")
    assert integraciones.asignar(None).motivo == motivo


@pytest.mark.parametrize("variable", ["URL_HOSPITAL", "URL_NOTIFICACIONES"])
def test_web_rechaza_destino_http_heredado_de_ciudad(monkeypatch, variable):
    servicio = variable.removeprefix("URL_").lower()
    monkeypatch.setattr(config, "CIUDAD", {servicio: "http://publico.invalid"})
    monkeypatch.delenv(variable, raising=False)
    with pytest.raises(RuntimeError, match=variable):
        transporte_p08.validar_salida_web()
    monkeypatch.setenv(variable, "")
    transporte_p08.validar_salida_web()


def test_simulador_local_admite_solo_clave_sintetica(monkeypatch):
    monkeypatch.setattr(config, "IDENTIDAD_URL", "http://identidad-falsa:9000")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "clave-privada-ficticia")
    with pytest.raises(RuntimeError, match="IDENTIDAD_URL"):
        transporte_p08.validar_salida_web()
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "dev")
    transporte_p08.validar_salida_web()


def test_renovacion_token_por_plazo_caida_y_401(monkeypatch, transporte):
    reloj = [1000.0]
    monkeypatch.setattr(cliente.time, "time", lambda: reloj[0])
    monkeypatch.setattr(cliente, "_token", {"valor": None, "hasta": 0.0})
    monkeypatch.setattr(cliente, "token_servicio", _token_original)
    monkeypatch.setattr(config, "SERVICIO_USUARIO", "servicio-emergencias")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "clave-sintetica")
    solicitudes = []
    caida = False

    def emitir(url, *, json, timeout):
        assert url == "https://identidad.test/v1/tokens" and timeout == 2
        assert json == {"usuario": "servicio-emergencias", "clave": "clave-sintetica"}
        solicitudes.append(url)
        if caida:
            raise httpx.ConnectError("Identidad temporalmente caída")
        return httpx.Response(200, json={"token": f"token-{len(solicitudes)}", "expira_en": 900},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(cliente.httpx, "post", emitir)
    assert cliente.token_servicio() == "token-1"
    reloj[0] += 839
    caida = True
    assert cliente.token_servicio() == "token-1"
    reloj[0] += 1
    with pytest.raises(httpx.ConnectError):
        cliente.token_servicio()
    caida = False
    assert cliente.token_servicio() == "token-3"

    def rechazar(peticion):
        assert peticion.headers["authorization"] == "Bearer token-3"
        return httpx.Response(401)

    transporte(rechazar)
    assert integraciones.asignar(None).motivo == "error_http"
    assert cliente.token_servicio() == "token-4"


def test_jwks_rotacion_solapada_caida_y_caducidad(monkeypatch):
    momento = int(time.time())
    reloj = [momento]
    monkeypatch.setattr(auth.time, "time", lambda: reloj[0])
    monkeypatch.setattr(auth, "_cache", {"claves": {}, "hasta": 0})
    privadas = {
        kid: rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for kid in ("anterior", "actual", "desconocida")
    }
    publicadas = ["anterior"]
    solicitudes = []
    caida = False

    def jwks(url, *, timeout):
        assert url == "https://identidad.test/.well-known/jwks.json" and timeout == 2
        solicitudes.append(url)
        if caida:
            raise httpx.ConnectError("JWKS temporalmente caído")
        claves = [
            json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(privadas[kid].public_key()))
            | {"kid": kid, "alg": "RS256", "use": "sig"}
            for kid in publicadas
        ]
        return httpx.Response(200, json={"keys": claves}, request=httpx.Request("GET", url))

    def firmar(kid, exp):
        return jwt.encode({"sub": "sintetico", "rol": "ciudadano", "exp": exp},
                          privadas[kid], algorithm="RS256", headers={"kid": kid})

    monkeypatch.setattr(auth.httpx, "get", jwks)
    anterior = firmar("anterior", momento + 900)
    actual = firmar("actual", momento + 900)
    assert auth.verificar(anterior)["sub"] == "sintetico"
    publicadas.append("actual")
    assert auth.verificar(actual)["rol"] == "ciudadano"
    assert auth.verificar(anterior)["sub"] == "sintetico"
    assert len(solicitudes) == 2

    caida = True
    reloj[0] += 601
    assert auth.verificar(actual)["sub"] == "sintetico"
    assert auth.verificar(anterior)["sub"] == "sintetico"
    assert len(solicitudes) == 3
    with pytest.raises(HTTPException) as desconocida:
        auth.verificar(firmar("desconocida", momento + 900))
    assert desconocida.value.status_code == 401
    assert desconocida.value.detail["detalle"] == "clave desconocida"
    with pytest.raises(HTTPException) as expirada:
        auth.verificar(firmar("actual", momento - 1))
    assert expirada.value.detail["error"] == "token_caducado"

    caida = False
    publicadas.remove("anterior")
    reloj[0] += 31
    assert auth.verificar(actual)["sub"] == "sintetico"
    with pytest.raises(HTTPException) as retirada:
        auth.verificar(anterior)
    assert retirada.value.status_code == 401

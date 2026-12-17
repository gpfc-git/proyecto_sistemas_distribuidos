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
from app.comun import cliente, db, eventos, registro
from dev import identidad_falsa
from tests.test_e11_fixtures import monkeypatch, red_bloqueada, sondeo_aislado  # noqa: F401

integraciones = import_module("app.src.11-Centro-de-emergencias-112.integraciones")
outbox = import_module("app.src.11-Centro-de-emergencias-112.outbox")
transporte_p08 = import_module("app.src.11-Centro-de-emergencias-112.transporte")
autenticacion = import_module("app.src.11-Centro-de-emergencias-112.autenticacion")
_llamar_original = cliente.llamar
_request_original = httpx.request
_token_p08_original = transporte_p08.token_servicio


@pytest.fixture(autouse=True)
def destinos_simulados(monkeypatch):
    monkeypatch.setattr(config, "IDENTIDAD_URL", "https://identidad.test")
    monkeypatch.setattr(config, "CIUDAD", {
        "identidad": "https://identidad.test",
        "hospital": "http://hospital.test",
        "notificaciones": "http://notificaciones.test",
    })
    monkeypatch.setattr(cliente, "_circuitos", {})
    monkeypatch.setattr(transporte_p08, "_token", {"base": None, "valor": None, "hasta": 0.0})
    monkeypatch.setenv("URL_HOSPITAL", "")
    monkeypatch.setenv("URL_NOTIFICACIONES", "")
    monkeypatch.delenv("P08_AVISOS_HOSPITAL", raising=False)


@pytest.fixture
def transporte(monkeypatch):
    monkeypatch.setenv("URL_HOSPITAL", "https://hospital.test")
    monkeypatch.setenv("URL_NOTIFICACIONES", "https://notificaciones.test")
    monkeypatch.setattr(transporte_p08, "token_servicio", lambda: "token-sintetico")
    monkeypatch.setattr(httpx, "request", _request_original)

    def instalar(handler):
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, peticion: handler(peticion))

    return instalar


@pytest.mark.parametrize(
    ("codigo", "cuerpo", "estado", "motivo"),
    [
        (200, {"urgencias": 1}, "pendiente", "pendiente_confirmacion_hospital"),
        (200, {"urgencias": 0}, "pendiente", "sin_camas"),
        (200, {"libres_por_planta": {"1": 0, "2": 1}}, "pendiente", "pendiente_confirmacion_hospital"),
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
    assert integraciones.asignar(None).motivo == "pendiente_confirmacion_hospital"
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
    monkeypatch.setattr(httpx, "request", lambda *a, **k: _request_original(*a, trust_env=False, **k))
    monkeypatch.setattr(cliente, "llamar", _llamar_original)
    monkeypatch.setattr(cliente, "token_servicio", lambda: "token-sintetico")
    with pytest.raises(httpx.HTTPStatusError):
        cliente.llamar("hospital", "POST", "/simulado")
    assert len(peticiones) == 1
    assert esperas == []
    peticiones.clear()
    assert cliente.llamar("hospital", "GET", "/v1/camas").status_code == 200
    assert esperas == [0.1, 0.2]


def test_token_servicio_e_identidad_falsa(monkeypatch, transporte):
    identidad = TestClient(identidad_falsa.app)
    solicitudes = []
    monkeypatch.setattr(autenticacion, "_cache", {"claves": {}, "hasta": 0})
    monkeypatch.setattr(config, "SERVICIO_USUARIO", "servicio-emergencias-sintetico")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "dev")

    def emitir(peticion):
        if peticion.url.path == "/.well-known/jwks.json":
            return identidad.get(peticion.url.path)
        assert peticion.url.path == "/v1/tokens"
        assert all(valor == 2 for valor in peticion.extensions["timeout"].values())
        datos = json.loads(peticion.content)
        solicitudes.append(datos["usuario"])
        return identidad.post("/v1/tokens", json=datos)

    transporte(emitir)
    monkeypatch.setattr(transporte_p08, "token_servicio", _token_p08_original)
    token = transporte_p08.token_servicio()
    assert autenticacion.verificar(token)["rol"] == "servicio"
    assert transporte_p08.token_servicio() == token
    assert solicitudes == ["servicio-emergencias-sintetico"]


@pytest.mark.parametrize("id_,gravedad", [(" ", 5), ("inc-1", 0), ("inc-1", True)])
def test_datos_evento_invalidos(id_, gravedad):
    with pytest.raises(ValidationError):
        integraciones.DatosIncidenteAsignado(incidente_id=id_, gravedad=gravedad)


@pytest.mark.parametrize("servicio", ["notificaciones", "hospital"])
def test_outbox_recupera_identificador_y_destino_descarta_repetidos(monkeypatch, tmp_path, transporte, servicio):
    enviar_pendientes = outbox.enviar_pendientes
    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1")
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
        evento_id = integraciones.encolar_incidente_asignado(c, datos, destino=servicio)

    entregas = []
    intentos = []

    def destino(peticion):
        assert peticion.method == "POST"
        assert str(peticion.url) == f"https://{servicio}.test/v1/eventos"
        assert peticion.headers["authorization"] == "Bearer token-sintetico"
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
            nuevo = eventos.registrar_recibido(c, cuerpo)
            if nuevo:
                entregas.append(cuerpo["id"])
        if len(intentos) == 2:
            raise httpx.ReadTimeout("acuse perdido", request=peticion)
        return httpx.Response(200, json={"estado": "procesado" if nuevo else "repetido"})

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


def test_outbox_destino_desactivado_no_retrasa_destino_activo(monkeypatch, tmp_path, transporte):
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    monkeypatch.setenv("URL_HOSPITAL", "")
    db.crear_esquema()
    with db.transaccion() as c:
        hospital = [eventos.publicar(c, "hospital", "incidente.asignado", {"incidente_id": f"inc-{n}"})
                    for n in range(21)]
        aviso = eventos.publicar(c, "notificaciones", "incidente.asignado", {"incidente_id": "aviso"})

    acuses = []

    def destino(peticion):
        evento = json.loads(peticion.content)
        assert peticion.headers["idempotency-key"] == evento["id"]
        acuses.append(evento["id"])
        return httpx.Response(200, json={"estado": "procesado"})

    transporte(destino)
    outbox.enviar_pendientes()
    assert acuses == [aviso]
    with db.lectura() as c:
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE destino='hospital' AND enviado=0 "
                         "AND intentos=0 AND proximo=0").fetchone()[0] == 21

    monkeypatch.setenv("URL_HOSPITAL", "https://hospital.test")
    outbox.enviar_pendientes()
    assert acuses == [aviso]

    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1")
    monkeypatch.setenv("URL_HOSPITAL", "http://hospital.test")
    outbox.enviar_pendientes()
    assert acuses == [aviso]

    monkeypatch.setenv("URL_HOSPITAL", "https://hospital.test")
    outbox.enviar_pendientes()
    assert acuses == [aviso, *hospital[:20]]
    outbox.enviar_pendientes()
    assert acuses == [aviso, *hospital]
    assert eventos.pendientes() == 0


@pytest.mark.parametrize(
    ("variable", "motivo"),
    [("URL_HOSPITAL", "hospital_transporte_inseguro"),
     ("IDENTIDAD_URL", "identidad_transporte_inseguro")],
)
def test_worker_bloquea_destino_inseguro_antes_de_pedir_token(monkeypatch, transporte, variable, motivo):
    transporte(lambda _: pytest.fail("No debe hacer ninguna petición"))
    monkeypatch.setattr(transporte_p08, "token_servicio", lambda: pytest.fail("No debe pedir token"))
    if variable == "IDENTIDAD_URL":
        monkeypatch.setattr(config, variable, "http://publico.invalid")
    else:
        monkeypatch.setenv(variable, "http://publico.invalid")
    assert integraciones.asignar(None).motivo == motivo


@pytest.mark.parametrize("servicio", ["hospital", "notificaciones"])
@pytest.mark.parametrize(("publicado", "configurado"), [
    ("http", None), ("http", "http"), ("http", "https"), ("https", None), ("https", "https"),
])
def test_transporte_autorizado_en_worker_y_outbox(monkeypatch, tmp_path, transporte, servicio, publicado, configurado):
    base = f"{configurado or publicado}://{servicio}.test"
    variable = f"URL_{servicio.upper()}"
    peticiones = []

    def atender(peticion):
        assert peticion.headers["authorization"] == "Bearer token-sintetico"
        peticiones.append(str(peticion.url))
        return httpx.Response(200, json={"1": 0})

    transporte(atender)
    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1")
    monkeypatch.setitem(config.CIUDAD, servicio, f"{publicado}://{servicio}.test")
    if configurado is None:
        monkeypatch.delenv(variable, raising=False)
    else:
        monkeypatch.setenv(variable, base)
    transporte_p08.validar_salida_web()
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, servicio, "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    if servicio == "hospital" and base.startswith("http://"):
        assert eventos.pendientes() == 1
        assert peticiones == []
    else:
        assert eventos.pendientes() == 0
        assert peticiones == [f"{base}/v1/eventos"]
    if servicio == "hospital":
        assert integraciones.asignar(None).motivo == "sin_camas"
        assert peticiones[-1] == f"{base}/v1/camas"


@pytest.mark.parametrize("servicio", ["hospital", "notificaciones"])
@pytest.mark.parametrize("base", [
    "https://externo.invalid", "http://externo.invalid", "https://{servicio}.test:8443",
    "https://{servicio}.test/otra", "https://{servicio}.test?x=y", "https://{servicio}.test#x",
    "https://{servicio}.test@externo.invalid", "ftp://{servicio}.test",
])
def test_web_y_outbox_rechazan_cambios_de_destino(monkeypatch, tmp_path, servicio, base):
    monkeypatch.setenv("P08_AVISOS_HOSPITAL", "1")
    variable = f"URL_{servicio.upper()}"
    monkeypatch.setenv(variable, base.format(servicio=servicio))
    with pytest.raises(RuntimeError, match=variable):
        transporte_p08.validar_salida_web()

    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    monkeypatch.setattr(transporte_p08, "llamar", lambda *_a, **_k: pytest.fail("No debe pedir ni enviar un token"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, servicio, "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 1
    monkeypatch.setenv(variable, "")
    transporte_p08.validar_salida_web()


@pytest.mark.parametrize("servicio", ["hospital", "notificaciones"])
@pytest.mark.parametrize("puerto", ["", ":8443"])
def test_https_publicado_no_admite_http(monkeypatch, tmp_path, transporte, servicio, puerto):
    monkeypatch.setitem(config.CIUDAD, servicio, f"https://{servicio}.test{puerto}")
    monkeypatch.setenv(f"URL_{servicio.upper()}", f"http://{servicio}.test{puerto}")
    monkeypatch.setattr(transporte_p08, "token_servicio", lambda: pytest.fail("No debe pedir token"))
    with pytest.raises(RuntimeError, match=f"URL_{servicio.upper()}"):
        transporte_p08.validar_salida_web()
    with pytest.raises(ValueError, match="Destino"):
        transporte_p08.llamar(servicio, "POST", "/v1/eventos")
    if servicio == "hospital":
        assert integraciones.asignar(None).motivo == "hospital_transporte_inseguro"

    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, servicio, "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 1


@pytest.mark.parametrize(("publicada", "configurada"), [
    (None, "https://identidad.test"),
    ("http://identidad.test", "https://identidad.test"),
    ("https://identidad.test", "http://identidad.test"),
    ("https://identidad.test", "https://externo.invalid"),
    ("https://identidad.test", "https://identidad.test:8443"),
    ("https://identidad.test:8443", "https://identidad.test"),
    ("https://identidad.test", "https://identidad.test@externo.invalid"),
    ("https://identidad.test", "https://identidad.test/otro"),
    ("https://identidad.test", "https://identidad.test?otro"),
    ("https://identidad.test", "https://identidad.test#otro"),
    ("https://identidad.test", "https://identidad.test "),
])
def test_identidad_rechaza_destino_fuera_del_catalogo(monkeypatch, tmp_path, publicada, configurada):
    if publicada is None:
        monkeypatch.delitem(config.CIUDAD, "identidad")
    else:
        monkeypatch.setitem(config.CIUDAD, "identidad", publicada)
    monkeypatch.setattr(config, "IDENTIDAD_URL", configurada)
    monkeypatch.setenv("URL_IDENTIDAD", configurada)
    monkeypatch.setenv("URL_HOSPITAL", "http://hospital.test")
    monkeypatch.setenv("URL_NOTIFICACIONES", "http://notificaciones.test")
    # Una caché poblada tampoco debe permitir eludir la política.
    transporte_p08._token.update(base=configurada, valor="token-sintetico", hasta=time.time() + 900)
    with pytest.raises(ValueError, match="Identidad"):
        transporte_p08.token_servicio()
    with pytest.raises(ValueError, match="Identidad"):
        transporte_p08.consultar_jwks()
    with pytest.raises(RuntimeError, match="IDENTIDAD_URL"):
        transporte_p08.validar_salida_web()
    assert integraciones.asignar(None).motivo == "identidad_transporte_inseguro"

    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, "notificaciones", "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 1


@pytest.mark.parametrize(("publicada", "configurada"), [
    ("https://identidad.test", "https://IDENTIDAD.test:443"),
    ("https://identidad.test:8443", "https://identidad.test:8443"),
])
def test_identidad_acepta_host_y_puerto_publicados(monkeypatch, publicada, configurada):
    monkeypatch.setitem(config.CIUDAD, "identidad", publicada)
    monkeypatch.setattr(config, "IDENTIDAD_URL", configurada)
    transporte_p08.validar_salida_web()


@pytest.mark.parametrize("variable", ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"])
def test_worker_y_outbox_envian_tokens_solo_por_transporte_directo(monkeypatch, tmp_path, transporte, variable):
    import ssl

    for nombre in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(nombre, raising=False)
        monkeypatch.delenv(nombre.upper(), raising=False)
    monkeypatch.setenv(variable, "http://proxy.invalid:8080")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "certificados-no-autorizados.pem"))
    monkeypatch.setenv("URL_NOTIFICACIONES", "http://notificaciones.test")
    monkeypatch.setattr(transporte_p08, "token_servicio", _token_p08_original)
    monkeypatch.setattr(config, "SERVICIO_USUARIO", "servicio-emergencias-sintetico")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "clave-sintetica")
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, "notificaciones", "incidente.asignado", {"incidente_id": "sintetico"})
    peticiones = []

    def directo(transport, peticion):
        contexto = transport._pool._ssl_context
        assert contexto.verify_mode == ssl.CERT_REQUIRED and contexto.check_hostname
        peticiones.append(f"{peticion.url.scheme}://{peticion.url.host}{peticion.url.path}")
        if peticion.url.path == "/v1/tokens":
            assert json.loads(peticion.content) == {
                "usuario": "servicio-emergencias-sintetico", "clave": "clave-sintetica",
            }
            assert "authorization" not in peticion.headers
            return httpx.Response(200, json={"token": "token-sintetico"})
        assert peticion.headers["authorization"] == "Bearer token-sintetico"
        return httpx.Response(200, json={"1": 0})

    def proxy(*_a, **_k):
        pytest.fail("P08 no debe crear un transporte a través del proxy del entorno")

    monkeypatch.setattr(httpx.Client, "_init_proxy_transport", proxy)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", directo)
    assert integraciones.asignar(None).motivo == "sin_camas"
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 0
    assert peticiones == [
        "https://identidad.test/v1/tokens", "https://hospital.test/v1/camas", "http://notificaciones.test/v1/eventos",
    ]


@pytest.mark.parametrize("destino", ["notificaciones", "pagos"])
def test_outbox_rechaza_identidad_http_y_destino_fuera_de_p08(monkeypatch, tmp_path, destino):
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    monkeypatch.setitem(config.CIUDAD, "pagos", "https://pagos.test")
    monkeypatch.delenv("URL_NOTIFICACIONES")
    monkeypatch.setattr(transporte_p08, "llamar", lambda *_a, **_k: pytest.fail("No debe pedir ni enviar un token"))
    if destino == "notificaciones":
        monkeypatch.setattr(config, "IDENTIDAD_URL", "http://identidad-falsa:9000")
        monkeypatch.setattr(config, "SERVICIO_CLAVE", "dev")
        with pytest.raises(RuntimeError, match="IDENTIDAD_URL"):
            transporte_p08.validar_salida_web()
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, destino, "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 1


@pytest.mark.parametrize("location", ["https://externo.invalid", "http://notificaciones.test/v1/eventos"])
def test_worker_y_outbox_no_siguen_redirecciones(monkeypatch, tmp_path, transporte, location):
    peticiones = []

    def redirigir(peticion):
        assert peticion.headers["authorization"] == "Bearer token-sintetico"
        peticiones.append(str(peticion.url))
        return httpx.Response(307, headers={"Location": location})

    transporte(redirigir)
    monkeypatch.setattr(config, "DB_RUTA", str(tmp_path / "outbox.sqlite"))
    db.crear_esquema()
    with db.transaccion() as c:
        eventos.publicar(c, "notificaciones", "incidente.asignado", {"incidente_id": "sintetico"})
    outbox.enviar_pendientes()
    assert eventos.pendientes() == 1
    assert integraciones.asignar(None).motivo == "error_http"
    assert peticiones == ["https://notificaciones.test/v1/eventos", "https://hospital.test/v1/camas"]


@pytest.mark.parametrize("location", ["https://externo.invalid/v1/tokens", "http://identidad.test/v1/tokens"])
def test_identidad_no_reenvia_credenciales_en_redirecciones(monkeypatch, transporte, location):
    peticiones = []

    def redirigir(peticion):
        peticiones.append(str(peticion.url))
        return httpx.Response(307, headers={"Location": location})

    transporte(redirigir)
    monkeypatch.setattr(transporte_p08, "token_servicio", _token_p08_original)
    with pytest.raises(httpx.HTTPStatusError):
        transporte_p08.token_servicio()
    assert peticiones == ["https://identidad.test/v1/tokens"]


def test_renovacion_token_por_plazo_caida_y_401(monkeypatch, transporte):
    reloj = [1000.0]
    monkeypatch.setattr(cliente.time, "time", lambda: reloj[0])
    monkeypatch.setattr(transporte_p08, "token_servicio", _token_p08_original)
    monkeypatch.setattr(config, "SERVICIO_USUARIO", "servicio-emergencias")
    monkeypatch.setattr(config, "SERVICIO_CLAVE", "clave-sintetica")
    solicitudes = []
    caida = False

    def emitir(peticion):
        if peticion.url.path == "/v1/camas":
            assert peticion.headers["authorization"] == "Bearer token-3"
            return httpx.Response(401)
        assert str(peticion.url) == "https://identidad.test/v1/tokens"
        assert json.loads(peticion.content) == {"usuario": "servicio-emergencias", "clave": "clave-sintetica"}
        solicitudes.append(peticion.url)
        if caida:
            raise httpx.ConnectError("Identidad temporalmente caída")
        return httpx.Response(200, json={"token": f"token-{len(solicitudes)}", "expira_en": 900})

    transporte(emitir)
    assert transporte_p08.token_servicio() == "token-1"
    reloj[0] += 839
    caida = True
    assert transporte_p08.token_servicio() == "token-1"
    reloj[0] += 1
    with pytest.raises(httpx.ConnectError):
        transporte_p08.token_servicio()
    caida = False
    assert transporte_p08.token_servicio() == "token-3"
    assert integraciones.asignar(None).motivo == "error_http"
    assert transporte_p08.token_servicio() == "token-4"


def test_jwks_rotacion_solapada_caida_y_caducidad(monkeypatch, transporte):
    momento = int(time.time())
    reloj = [momento]
    monkeypatch.setattr(autenticacion, "time", lambda: reloj[0])
    monkeypatch.setattr(autenticacion, "_cache", {"claves": {}, "hasta": 0})
    privadas = {
        kid: rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for kid in ("anterior", "actual", "desconocida")
    }
    publicadas = ["anterior"]
    solicitudes = []
    caida = False

    def jwks(peticion):
        assert str(peticion.url) == "https://identidad.test/.well-known/jwks.json"
        assert all(valor == 2 for valor in peticion.extensions["timeout"].values())
        solicitudes.append(peticion.url)
        if caida:
            raise httpx.ConnectError("JWKS temporalmente caído")
        claves = [
            json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(privadas[kid].public_key()))
            | {"kid": kid, "alg": "RS256", "use": "sig"}
            for kid in publicadas
        ]
        return httpx.Response(200, json={"keys": claves})

    def firmar(kid, exp):
        return jwt.encode({"sub": "sintetico", "rol": "ciudadano", "exp": exp},
                          privadas[kid], algorithm="RS256", headers={"kid": kid})

    transporte(jwks)
    anterior = firmar("anterior", momento + 900)
    actual = firmar("actual", momento + 900)
    assert autenticacion.verificar(anterior)["sub"] == "sintetico"
    publicadas.append("actual")
    assert autenticacion.verificar(actual)["rol"] == "ciudadano"
    assert autenticacion.verificar(anterior)["sub"] == "sintetico"
    assert len(solicitudes) == 2

    caida = True
    reloj[0] += 601
    assert autenticacion.verificar(actual)["sub"] == "sintetico"
    assert autenticacion.verificar(anterior)["sub"] == "sintetico"
    assert len(solicitudes) == 3
    with pytest.raises(HTTPException) as desconocida:
        autenticacion.verificar(firmar("desconocida", momento + 900))
    assert desconocida.value.status_code == 401
    assert desconocida.value.detail["detalle"] == "clave desconocida"
    with pytest.raises(HTTPException) as expirada:
        autenticacion.verificar(firmar("actual", momento - 1))
    assert expirada.value.detail["error"] == "token_caducado"

    caida = False
    publicadas.remove("anterior")
    reloj[0] += 31
    assert autenticacion.verificar(actual)["sub"] == "sintetico"
    with pytest.raises(HTTPException) as retirada:
        autenticacion.verificar(anterior)
    assert retirada.value.status_code == 401

"""E10 · Panel público de la Aseguradora: GET / (sin token)."""
from tests.e10_comun import E10, entorno_e10  # noqa: F401

panel = E10.panel


def test_abre_sin_token_y_es_html(cli):
    r = cli.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Aseguradora de salud" in r.text


def test_firma_con_los_usuarios_de_github(cli):
    texto = cli.get("/").text
    assert "github.com/alexxblaro16" in texto
    assert "github.com/Gonsiii11" in texto


def test_cabeceras_de_seguridad(cli):
    h = cli.get("/").headers
    csp = h["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "unsafe-inline" not in csp                     # el script va por su huella, no a ciegas
    assert "frame-ancestors 'none'" in csp
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert h["cache-control"].startswith("no-store")


def test_la_huella_del_script_es_la_del_script_que_se_sirve(cli):
    r = cli.get("/")
    assert panel.HUELLA_SCRIPT in r.headers["content-security-policy"]
    assert panel.SCRIPT in r.text


def test_no_enseña_nada_privado(cli, monkeypatch):
    monkeypatch.setenv("IBAN_ASEGURADORA", "ES00SECRETOSECRETO")
    monkeypatch.setenv("HOSPITAL_SUB", "sub-secreto")
    texto = cli.get("/").text
    assert "SECRETO" not in texto and "sub-secreto" not in texto
    # solo lee rutas públicas del contrato, nunca las de datos
    for ruta in ("/v1/auditoria", "/v1/analitica", "/v1/seguridad", "/v1/alertas"):
        assert f"fetch('{ruta}" not in panel.SCRIPT


def test_otros_metodos_no(cli):
    assert cli.post("/").status_code == 405


def test_icono(cli):
    r = cli.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")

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


# --- /panel/replicas: cada réplica por separado (revisión de Iván en la #87) ---

class _Resp:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self.datos


def _preparar(monkeypatch, ips, respuestas):
    llamadas = []

    def falso_get(url, timeout):
        llamadas.append(url)
        r = respuestas[url.split("//")[1].split(":")[0]]
        if isinstance(r, Exception):
            raise r
        return _Resp(r)

    monkeypatch.setattr(panel, "_ips", lambda: ips)
    monkeypatch.setattr(panel.httpx, "get", falso_get)
    panel._cache.update(hasta=0.0, datos=None)
    return llamadas


def test_replicas_por_separado_y_la_caida_marcada(cli, monkeypatch):
    _preparar(monkeypatch, ["10.0.0.2", "10.0.0.3"], {
        "10.0.0.2": {"peticiones": 10, "errores_5xx": 0, "p99_ms": 4.0, "segundos_activo": 60, "secreto": "x"},
        "10.0.0.3": OSError("caída")})
    d = cli.get("/panel/replicas").json()
    assert d["vivas"] == 1 and d["total"] == 2
    assert [r["nombre"] for r in d["replicas"]] == ["réplica 1", "réplica 2"]
    assert d["replicas"][0]["viva"] and d["replicas"][0]["peticiones"] == 10
    assert d["replicas"][1] == {"nombre": "réplica 2", "viva": False}


def test_no_publica_ip_ni_campos_de_mas(cli, monkeypatch):
    _preparar(monkeypatch, ["10.0.0.2"], {"10.0.0.2": {"peticiones": 1, "secreto": "x"}})
    texto = cli.get("/panel/replicas").text
    assert "10.0.0" not in texto and "secreto" not in texto


def test_si_dns_pierde_una_replica_sigue_contando_dos(cli, monkeypatch):
    _preparar(monkeypatch, ["10.0.0.2"], {"10.0.0.2": {"peticiones": 1}})
    d = cli.get("/panel/replicas").json()
    assert d["total"] == 2 and d["vivas"] == 1


def test_cache_no_multiplica_las_peticiones(cli, monkeypatch):
    llamadas = _preparar(monkeypatch, ["10.0.0.2", "10.0.0.3"],
                         {"10.0.0.2": {"peticiones": 1}, "10.0.0.3": {"peticiones": 2}})
    for _ in range(5):
        cli.get("/panel/replicas")
    assert len(llamadas) == 2


def test_sin_red_de_docker_enseña_las_propias(cli, monkeypatch):
    llamadas = _preparar(monkeypatch, [], {})
    d = cli.get("/panel/replicas").json()
    assert llamadas == [] and d["total"] == 1 and d["vivas"] == 1
    assert "peticiones" in d["replicas"][0]


def test_la_nota_del_p99_dice_la_verdad(cli):
    assert "p99 de las últimas 2.000 peticiones" in cli.get("/").text

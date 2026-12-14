"""E10 · Documentación: secciones en /openapi.json y la página /api."""
from tests.e10_comun import E10, entorno_e10  # noqa: F401

api_docs = E10.api_docs


def _spec(cli):
    """Solo con nuestras rutas: en las pruebas otros equipos montan las suyas en la misma app y alguna se llama
    igual (Hacienda también tiene /v1/alertas). En el servidor solo se carga la carpeta de E10."""
    from fastapi.openapi.utils import get_openapi
    return get_openapi(title="aseguradora", version="v1", routes=E10.router.routes)


def _operaciones(spec):
    return {(m, r): op for r, ms in spec["paths"].items() for m, op in ms.items()}


def test_cada_ruta_nuestra_tiene_seccion_resumen_y_errores(cli):
    ops = _operaciones(_spec(cli))
    nuestras = {("get", "/v1/polizas/{poliza_id}/cobertura"): "Hospital", ("post", "/v1/siniestros"): "Hospital",
                ("get", "/v1/siniestros/{sid}"): "Hospital", ("post", "/v1/polizas"): "Pólizas",
                ("get", "/v1/analitica/siniestralidad"): "Inspector", ("get", "/v1/seguridad/eventos"): "Inspector",
                ("get", "/v1/alertas"): "Inspector"}
    for clave, seccion in nuestras.items():
        op = ops[clave]
        assert op["tags"] == [seccion], clave
        assert op["summary"] and op["description"], clave
        assert "401" in op["responses"], clave


def test_los_ejemplos_cumplen_el_contrato(cli):
    esquemas = _spec(cli)["components"]["schemas"]
    assert esquemas["NuevaPoliza"]["examples"][0]["plan"] == "basico"
    assert set(esquemas["NuevoSiniestro"]["examples"][0]) == {"poliza", "ingreso", "importe_cent"}


def test_un_campo_de_mas_sigue_siendo_400(cli):
    """Poner ejemplos no puede abrir el modelo: extra='forbid' tiene que seguir."""
    from tests.conftest import cab
    r = cli.post("/v1/polizas", headers=cab("servicio-aseguradora", "servicio"),
                 json={"titular": "ana", "plan": "basico", "iban": "ES00", "colado": 1})
    assert r.status_code == 400


def test_pagina_api(cli):
    r = cli.get("/api")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    assert api_docs.HUELLA_SCRIPT_API in csp and "unsafe-inline" not in csp
    assert "github.com/alexxblaro16" in r.text and "github.com/Gonsiii11" in r.text
    assert "fetch('/openapi.json'" in api_docs.SCRIPT_API
    assert "innerHTML" not in api_docs.SCRIPT_API

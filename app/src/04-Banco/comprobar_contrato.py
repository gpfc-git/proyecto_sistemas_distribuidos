"""Comprueba un Banco en marcha contra docs/contratos/P04_banco.openapi.yaml, ruta por ruta.

Es nuestro: no es el conformidad.py del profesor. Crea cuentas y mueve dinero de prueba, así que solo se usa en
local, con la identidad falsa:

    python app/src/04-Banco/comprobar_contrato.py http://127.0.0.1:8000 http://127.0.0.1:9000
"""
import pathlib
import sys
import uuid

import httpx
import yaml

CONTRATO = pathlib.Path(__file__).parents[3] / "docs/contratos/P04_banco.openapi.yaml"
NO_VALIDOS = {"integer": [-1, 1.5, "100", 100_000_001], "string": ["", "x" * 201, 7]}


def comprobar(base: str, identidad: str) -> list[tuple[bool, str, str]]:
    rutas = yaml.safe_load(CONTRATO.read_text(encoding="utf-8"))["paths"]
    web = httpx.Client(base_url=base, timeout=10)
    tokens, resultados = {}, []

    def cab(usuario, clave=True):
        if usuario not in tokens:
            r = httpx.post(f"{identidad}/v1/tokens", json={"usuario": usuario, "clave": "dev"}, timeout=10)
            tokens[usuario] = f"Bearer {r.json()['token']}"
        return {"Authorization": tokens[usuario]} | ({"Idempotency-Key": uuid.uuid4().hex} if clave else {})

    def ver(metodo, ruta, caso, esperado, url=None, **peticion):
        """Pide y anota si el código es el esperado, si el contrato lo admite y si el error lleva su formato."""
        r = web.request(metodo, url or ruta, **peticion)
        falla = []
        if r.status_code != esperado:
            falla.append(f"da {r.status_code}")
        if str(r.status_code) not in rutas[ruta][metodo.lower()]["responses"]:
            falla.append("código fuera del contrato")
        if r.status_code >= 400 and not {"error", "detalle"} <= r.json().keys():
            falla.append("error sin {error, detalle}")
        resultados.append((not falla, f"{metodo} {ruta}", f"{caso}: {esperado}" + (f"  ({', '.join(falla)})" if falla else "")))
        return r

    def campos(ruta, r, esperados):
        faltan = set(esperados) - r.json().keys()
        resultados.append((not faltan, f"GET {ruta}", "campos" + (f"  (faltan {sorted(faltan)})" if faltan else "")))

    # Contrato común
    for ruta in ("/salud/vivo", "/salud/listo"):
        ver("GET", ruta, "responde", 200)
    campos("/info", ver("GET", "/info", "responde", 200), ["servicio", "pareja", "version", "dependencias"])
    campos("/metricas", ver("GET", "/metricas", "responde", 200), ["peticiones", "errores_5xx", "p50_ms", "p99_ms", "en_curso"])
    inspector = cab("inspector", clave=False)
    ver("GET", "/v1/auditoria", "ciudadano", 403, headers=cab("ana", clave=False))
    campos("/v1/auditoria", ver("GET", "/v1/auditoria", "inspector", 200, headers=inspector),
           ["suma_saldos_cent", "total_depositado_cent", "cuentas", "transferencias"])
    evento = {"id": uuid.uuid4().hex, "tipo": "prueba", "origen": "hospital", "fecha": "2026-12-17T12:00:00Z", "datos": {}}
    ver("POST", "/v1/eventos", "evento nuevo", 200, json=evento, headers=cab("servicio-hospital"))
    ver("POST", "/v1/eventos", "evento repetido", 200, json=evento, headers=cab("servicio-hospital"))

    # Datos de prueba
    ana, luis = (web.post("/v1/cuentas", json={"titular": t}, headers=cab("servicio-registro")).json()["iban"] for t in ("ana", "luis"))
    web.post("/v1/depositos", json={"iban": ana, "importe_cent": 1000}, headers=cab("servicio-registro"))
    posts = {   # ruta: (quién puede, quién no, cuerpo correcto)
        "/v1/cuentas": ("servicio-registro", "ana", {"titular": "eva"}),
        "/v1/depositos": ("servicio-registro", "ana", {"iban": ana, "importe_cent": 500}),
        "/v1/transferencias": ("ana", "luis", {"origen": ana, "destino": luis, "importe_cent": 100}),
        "/v1/cargos": ("servicio-pagos", "servicio-registro", {"iban": ana, "importe_cent": 100, "pago": "p1"}),
        "/v1/abonos": ("servicio-pagos", "servicio-registro", {"iban": luis, "importe_cent": 100, "pago": "p1"}),
    }

    # Todo lo que pide token lo exige de verdad
    for ruta, metodos in rutas.items():
        for metodo, operacion in metodos.items():
            if operacion.get("security"):
                peticion = {"url": ruta.replace("{iban}", ana)} | ({"json": posts.get(ruta, (0, 0, evento))[2]} if metodo == "post" else {})
                ver(metodo.upper(), ruta, "sin token", 401, **peticion)
                ver(metodo.upper(), ruta, "token falso", 401, headers={"Authorization": "Bearer a.b.c"}, **peticion)

    consulta = "/v1/cuentas/{iban}"
    r = ver("GET", consulta, "titular", 200, url=f"/v1/cuentas/{ana}", headers=cab("ana", clave=False))
    campos(consulta, r, ["iban", "titular", "saldo_cent", "movimientos"])
    ver("GET", consulta, "inspector", 200, url=f"/v1/cuentas/{ana}", headers=inspector)
    ver("GET", consulta, "cuenta de otro", 403, url=f"/v1/cuentas/{ana}", headers=cab("luis", clave=False))
    ver("GET", consulta, "no existe", 404, url="/v1/cuentas/ES00NOEXISTE", headers=inspector)

    for ruta, (puede, no_puede, cuerpo) in posts.items():
        esquema = rutas[ruta]["post"]["requestBody"]["content"]["application/json"]["schema"]
        cabeceras = cab(puede)
        primera = ver("POST", ruta, "correcta", 201, json=cuerpo, headers=cabeceras)
        repetida = ver("POST", ruta, "repetida con la misma clave", 201, json=cuerpo, headers=cabeceras)
        resultados.append((primera.json() == repetida.json(), f"POST {ruta}", "la repetida devuelve la misma respuesta"))
        otro = cuerpo | ({"titular": "otra"} if ruta == "/v1/cuentas" else {"importe_cent": 1})
        ver("POST", ruta, "misma clave, otro cuerpo", 409, json=otro, headers=cabeceras)
        ver("POST", ruta, "sin Idempotency-Key", 400, json=cuerpo, headers=cab(puede, clave=False))
        ver("POST", ruta, "Idempotency-Key de 101 caracteres", 400, json=cuerpo, headers=cab(puede) | {"Idempotency-Key": "k" * 101})
        ver("POST", ruta, "quien no puede", 403, json=cuerpo, headers=cab(no_puede))
        ver("POST", ruta, "JSON roto", 400, content=b"{roto", headers=cab(puede) | {"Content-Type": "application/json"})
        ver("POST", ruta, "cuerpo de más de 64 KB", 413, json=cuerpo | {"relleno": "x" * 70_000}, headers=cab(puede))
        ver("POST", ruta, "campo de más", 400, json=cuerpo | {"sobra": 1}, headers=cab(puede))
        for campo in esquema["required"]:
            ver("POST", ruta, f"sin {campo}", 400, json={k: v for k, v in cuerpo.items() if k != campo}, headers=cab(puede))
        for campo, tipo in esquema["properties"].items():
            for valor in NO_VALIDOS[tipo["type"]]:
                caso = f"{campo} = {valor!r}" if len(str(valor)) < 20 else f"{campo} de {len(valor)} caracteres"
                ver("POST", ruta, caso, 400, json=cuerpo | {campo: valor}, headers=cab(puede))
        if "iban" in cuerpo or "destino" in cuerpo:
            campo = "iban" if "iban" in cuerpo else "destino"
            ver("POST", ruta, "cuenta que no existe", 404, json=cuerpo | {campo: "ES00NOEXISTE"}, headers=cab(puede))
    for ruta in ("/v1/transferencias", "/v1/cargos"):
        ver("POST", ruta, "sin saldo", 409, json=posts[ruta][2] | {"importe_cent": 1_000_000}, headers=cab(posts[ruta][0]))

    a = web.get("/v1/auditoria", headers=inspector).json()
    resultados.append((a["suma_saldos_cent"] == a["total_depositado_cent"], "GET /v1/auditoria", "al acabar, el dinero cuadra"))
    return resultados


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    res = comprobar(*sys.argv[1:3])
    for bien, operacion, caso in res:
        print("  OK  " if bien else "FALLO ", f"{operacion:<26}", caso)
    fallos = sum(not bien for bien, *_ in res)
    print(f"\n{len(res) - fallos} de {len(res)} comprobaciones bien")
    sys.exit(bool(fallos))

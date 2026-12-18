"""S10: el BancoFalso de Pablo servido por HTTP, para cargar nuestro servicio sin tocar el Banco real. RESPONSABLE: Gonzalo.

Solo en modo carga (ops/compose.carga.yaml). Saldos y claves viven en memoria: para simular una caída,
`docker pause` (los conserva), no `docker stop`.

Ejecutar:  python -m app.src.03-Pasarela-de-pagos.ops.banco_falso
"""
from typing import Literal

import uvicorn
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from ..pruebas.falsos import BancoFalso

PAGADOR, COBRADOR = "ES-CARGA-PAGADOR", "ES-CARGA-COBRADOR"

banco = BancoFalso({PAGADOR: 10**12, COBRADOR: 0})
app = FastAPI(title="banco falso (solo carga)")


# async: las peticiones se atienden de una en una, porque BancoFalso no está pensado para varios hilos.
@app.post("/v1/{operacion}")
async def mover(operacion: Literal["cargos", "abonos"], cuerpo: dict, idempotency_key: str = Header()):
    r = banco("banco", "POST", f"/v1/{operacion}", json=cuerpo, clave=idempotency_key)
    return JSONResponse(r.json(), r.status_code)


@app.get("/saldos")
async def saldos():
    return banco.saldos


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9100, access_log=False)

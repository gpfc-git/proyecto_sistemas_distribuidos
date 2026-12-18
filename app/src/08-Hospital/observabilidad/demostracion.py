"""Recorrido finito con datos ficticios. Solo funciona en el laboratorio aislado."""
import asyncio
import os
import uuid

import httpx

async def ejecutar(estado):
    if os.environ.get("LABORATORIO_HOSPITAL") != "1":
        raise RuntimeError("La demostracion requiere el laboratorio")
    estado.update(estado="ejecutando", paso="Preparando credenciales ficticias")
    paciente = "demo-" + uuid.uuid4().hex
    async with httpx.AsyncClient(timeout=8) as client:
        async def token(usuario):
            r = await client.post("http://identidad:9000/v1/tokens",
                                  json={"usuario": usuario, "clave": "dev"})
            r.raise_for_status()
            return {"Authorization": "Bearer " + r.json()["token"]}
        servicio = await token("servicio-demo")
        medico = await token("medico-demo")
        base = "http://entrada:8080"
        estado["paso"] = "Una consulta sin credencial recibe 401"
        r = await client.get(base + "/v1/camas")
        if r.status_code != 401:
            raise RuntimeError("Respuesta inesperada en consulta sin credencial")
        await asyncio.sleep(3)
        estado["paso"] = "Registrando un paciente ficticio"
        r = await client.post(base + "/v1/pacientes",
            headers={**servicio, "Idempotency-Key": paciente},
            json={"id": paciente, "nombre": "Paciente de demostración", "poliza": "poliza-demo"})
        r.raise_for_status()
        await asyncio.sleep(3)
        estado["paso"] = "Solicitando el ingreso y consultando cobertura"
        r = await client.post(base + "/v1/ingresos",
            headers={**medico, "Idempotency-Key": paciente + "-ingreso"},
            json={"paciente": paciente, "motivo": "Demostración de clase"})
        r.raise_for_status()
        ingreso = r.json()["id"]
        try:
            await asyncio.sleep(4)
            estado["paso"] = "Consultando las camas después del ingreso"
            r = await client.get(base + "/v1/camas", headers=servicio)
            r.raise_for_status()
            await asyncio.sleep(3)
        finally:
            estado["paso"] = "Registrando el alta y liberando la cama de prueba"
            r = await client.post(base + "/v1/ingresos/" + ingreso + "/alta",
                headers={**medico, "Idempotency-Key": paciente + "-alta"}, json={})
            r.raise_for_status()
    estado.update(estado="terminada", paso="Recorrido terminado; la cama de prueba quedó libre")

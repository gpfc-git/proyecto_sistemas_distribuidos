"""Textos de la documentación de la API (/docs y /openapi.json): secciones y códigos de respuesta.
No cambia ningún comportamiento: solo describe lo que ya hace cada ruta. Dueño: Alejandro."""

HOSPITAL = "Hospital"
POLIZAS = "Pólizas"
INSPECTOR = "Inspector"

_ERROR = {"content": {"application/json": {"example": {"error": "codigo", "detalle": "qué ha pasado"}}}}


def respuestas(*codigos: int) -> dict:
    """Las respuestas de error que puede dar una ruta, con su significado en nuestra API."""
    textos = {
        400: "La entrada no vale (campo que falta, de más o fuera de rango). Nunca un 500.",
        401: "Sin token, token falso o caducado.",
        403: "Token válido, pero no es tu rol o tu recurso (p. ej. otro servicio que no es el Hospital).",
        404: "No existe.",
        409: "Misma Idempotency-Key con otro cuerpo.",
        429: "Demasiadas peticiones desde tu IP: espera y reintenta.",
    }
    return {c: {"description": textos[c], **_ERROR} for c in codigos}

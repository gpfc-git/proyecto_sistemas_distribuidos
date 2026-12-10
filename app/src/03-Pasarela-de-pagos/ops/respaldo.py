"""S9: copia periódica de la base de datos SQLite a un segundo volumen. RESPONSABLE: Gonzalo.

La decisión (CP, por qué una copia de seguridad y no una réplica) está en DESIGN.md, D8.

Ejecutarlo como contenedor propio en compose.pagos.yaml (no dentro de los procesos de la API,
o todos los workers copiarían a la vez):  python -m app.src.03-Pasarela-de-pagos.ops.respaldo
"""


def copiar(origen: str, destino_dir: str) -> str:
    """Copia consistente con sqlite3.Connection.backup(), nombrada por marca de tiempo. Devuelve su ruta.

    TODO (Gonzalo): conservar las últimas N copias y borrar las más antiguas.
    """
    raise NotImplementedError


def restaurar(copia: str, destino: str) -> None:
    """Qué hacemos si se pierde la base de datos: parar api, copiar de vuelta, arrancar. También en DESIGN.md.

    TODO (Gonzalo)
    """
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit("TODO (Gonzalo): loop copiar() every RESPALDO_SEGUNDOS")

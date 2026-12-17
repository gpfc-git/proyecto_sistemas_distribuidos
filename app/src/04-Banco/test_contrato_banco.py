"""El Banco cumple su contrato OpenAPI (S3, S4, S7), comprobado con el servicio en marcha."""
from importlib import import_module

ciudad = import_module("app.src.04-Banco.test_caos").ciudad      # el mismo montaje: réplicas e identidad falsa
comprobar = import_module("app.src.04-Banco.comprobar_contrato").comprobar


def test_el_banco_cumple_su_contrato(ciudad):
    identidad, replicas, *_ = ciudad
    resultados = comprobar(f"http://127.0.0.1:{replicas[0]}", f"http://127.0.0.1:{identidad}")
    assert len(resultados) > 100
    fallos = [f"{operacion}: {caso}" for bien, operacion, caso in resultados if not bien]
    assert not fallos, "\n".join(fallos)

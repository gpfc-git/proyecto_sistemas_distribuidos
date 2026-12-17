import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import trafico

FIN = 1800000000
AGENTE = "P04-observador/1.0"
CLAVES = {
    "server",
    "from",
    "until",
    "total",
    "panel",
    "health",
    "info",
    "reads",
    "writes",
    "other",
    "limited",
    "errors",
}


def acceso(edad=1, ruta="/info", metodo="GET", agente="cliente", estado=200):
    momento = trafico.datetime.fromtimestamp(FIN - edad, trafico.UTC)
    marca = momento.strftime("%d/Jan/%Y:%H:%M:%S +0000")
    return (
        f'192.0.2.1 - usuario [{marca}] "{metodo} {ruta} HTTP/1.1" {estado} 93 '
        f'"https://example.invalid/oculto" "{agente}"'
    ).encode()


class TraficoTests(unittest.TestCase):
    def test_minuto_completo_incluye_inicio_y_excluye_segundo_actual(self):
        resumen = trafico.resumir([acceso(i) for i in [65, 61, 60, 59, 1, 0, -1]], FIN + 0.99, "EVO")
        self.assertEqual(resumen["total"], 3)
        self.assertEqual(resumen["from"], "2027-01-15T07:59:00Z")
        self.assertEqual(resumen["until"], "2027-01-15T08:00:00Z")
        self.assertEqual(trafico.instante(b"15/Jan/2027:09:00:00 +0100"), FIN)
        self.assertEqual(trafico.instante(b"15/Jan/2027:03:00:00 -0500"), FIN)

    def test_categorias_excluyentes_y_errores_superpuestos(self):
        lineas = [acceso(61)]
        lineas.extend(
            acceso(ruta=ruta, agente=AGENTE) for ruta in ("/info", "/metricas", "/salud/vivo", "/salud/listo")
        )
        lineas.extend(
            [
                acceso(ruta="/salud/interna", estado=503),
                acceso(ruta="/salud/listo", agente=AGENTE + "x"),
                acceso(ruta="/metricas"),
                acceso(ruta="/info?token=secreto"),
                acceso(ruta="/v1/cuentas/secreto", agente=AGENTE, estado=429),
                acceso(ruta="/v1/cuentas", metodo="POST", estado=502),
                acceso(ruta="/v1/cuentas", metodo="DELETE", estado=404),
                acceso(ruta="/panel/", estado=200),
            ]
        )
        resumen = trafico.resumir(lineas, FIN, "Respaldo")
        self.assertEqual(set(resumen), CLAVES)
        self.assertEqual(resumen["server"], "Respaldo")
        self.assertEqual([resumen[key] for key in trafico.CATEGORIAS], [4, 2, 2, 1, 1, 2])
        self.assertEqual(sum(resumen[key] for key in trafico.CATEGORIAS), resumen["total"])
        self.assertEqual((resumen["limited"], resumen["errors"]), (1, 2))
        for texto in ("secreto", "192.0.2.1", "usuario", "oculto", AGENTE):
            self.assertNotIn(texto, json.dumps(resumen))

    def test_cobertura_insuficiente_y_minuto_realmente_vacio(self):
        for lineas in ([], [acceso(60), acceso(1)], [acceso(1)] * 4096, [b"invalida", acceso(10)]):
            self.assertIsNone(trafico.resumir(lineas, FIN, "EVO"))
        self.assertEqual(trafico.resumir([acceso(61)], FIN, "EVO")["total"], 0)
        self.assertIsNone(trafico.resumir([acceso(61).replace(b"Jan", b"XYZ"), acceso(1)], FIN, "EVO"))

    def test_docker_solo_lee_contenedores_conocidos_y_descarta_fallos(self):
        with (
            patch.object(trafico.time, "time", return_value=FIN),
            patch.object(trafico.subprocess, "run") as docker,
        ):
            with self.assertRaises(KeyError):
                trafico.consultar("desconocido")
            docker.assert_not_called()
            salida = b"\n".join([acceso(61), b"mensaje privado", acceso(1)])
            docker.return_value = subprocess.CompletedProcess([], 0, salida)
            self.assertEqual(trafico.consultar("banco-lb-1")["total"], 1)
            self.assertEqual(docker.call_args.args[0], ["docker", "logs", "--tail", "4096", "banco-lb-1"])
            self.assertEqual(docker.call_args.kwargs["stderr"], subprocess.DEVNULL)
            docker.return_value = subprocess.CompletedProcess([], 1, salida)
            self.assertIsNone(trafico.consultar("banco-lb-1"))
            docker.side_effect = subprocess.TimeoutExpired("docker", 4)
            self.assertIsNone(trafico.consultar("banco-lb-1"))

    def test_el_respaldo_parado_o_recien_iniciado_no_recicla_accesos(self):
        with (
            patch.object(trafico.time, "time", return_value=FIN),
            patch.object(trafico.subprocess, "run") as docker,
        ):
            for inicio in ("", "sin fecha", trafico.iso(FIN - 59)):
                docker.return_value = subprocess.CompletedProcess([], 0, inicio)
                self.assertIsNone(trafico.consultar("banco-respaldo-lb-1"))
                self.assertEqual(docker.call_args.args[0][:2], ["docker", "inspect"])
            docker.side_effect = [
                subprocess.CompletedProcess([], 0, trafico.iso(FIN - 80)),
                subprocess.CompletedProcess([], 0, b"\n".join([acceso(61), acceso()])),
            ]
            self.assertEqual(trafico.consultar("banco-respaldo-lb-1")["total"], 1)

    def test_entrada_estandar_sin_docker_ni_fugas(self):
        for filas, esperada in (([acceso(61), acceso(2, ruta="/v1/cuentas/privado")], 0), ([acceso()], 1)):
            entrada = io.TextIOWrapper(io.BytesIO(b"\n".join(filas)))
            salida, errores = io.StringIO(), io.StringIO()
            with (
                patch.object(sys, "argv", ["trafico.py", "--stdin", "--container", "banco-respaldo-lb-1"]),
                patch.object(sys, "stdin", entrada),
                patch.object(trafico.time, "time", return_value=FIN),
                patch.object(trafico, "consultar", side_effect=AssertionError),
                redirect_stdout(salida),
                redirect_stderr(errores),
            ):
                self.assertEqual(trafico.main(), esperada)
            self.assertEqual(errores.getvalue(), "")
            self.assertNotIn("privado", salida.getvalue())
            if esperada:
                self.assertEqual(salida.getvalue(), "")
            else:
                self.assertEqual(json.loads(salida.getvalue()), trafico.resumir(filas, FIN, "Respaldo"))

    def test_reemplazo_atomico_y_sin_residuos(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "traffic.json"
            datos = trafico.resumir([acceso(61), acceso()], FIN, "EVO")
            trafico.publicar(path, datos)
            with patch.object(trafico.os, "replace", side_effect=OSError), self.assertRaises(OSError):
                trafico.publicar(path, {})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), datos)
            self.assertEqual(list(path.parent.iterdir()), [path])


if __name__ == "__main__":
    unittest.main()

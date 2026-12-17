"""Descarga solo los dos modulos de Three.js y su licencia; verifica el SHA-512 fijado."""
import base64
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).parent
lock = json.loads((RAIZ / "three.lock.json").read_text())
with urllib.request.urlopen(lock["url"], timeout=30) as r:
    datos = r.read(8 * 1024 * 1024)
digest = "sha512-" + base64.b64encode(hashlib.sha512(datos).digest()).decode()
if digest != lock["integrity"]:
    raise SystemExit("La descarga de Three.js no coincide con su integridad fijada")
destino = RAIZ / "static" / "vendor"
destino.mkdir(parents=True, exist_ok=True)
with tarfile.open(fileobj=io.BytesIO(datos), mode="r:gz") as tar:
    for nombre in ("three.module.js", "three.core.js"):
        (destino / nombre).write_bytes(tar.extractfile("package/build/" + nombre).read())
    (destino / "LICENSE").write_bytes(tar.extractfile("package/LICENSE").read())
print("Three.js verificado y preparado")

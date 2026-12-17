"""Emite por la salida estándar una lectura contable sin identificadores por intervalo."""
import json
import signal
import threading
import time
from pathlib import Path

from private_reader import INVALID, live

ROOT = Path(__file__).resolve().parent
TRAFFIC = Path("/run/p04-trafico/traffic.json")


def main():
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    while not stop.is_set():
        inicio = time.monotonic()
        try:
            resumen = live(ROOT, "origen", time.time())
        except INVALID:
            resumen = {"source": "unavailable"}
        try:
            if not TRAFFIC.is_symlink() and TRAFFIC.stat().st_size <= 1024:
                resumen["traffic"] = json.loads(TRAFFIC.read_bytes())
        except (OSError, ValueError):
            pass
        print(json.dumps(resumen, allow_nan=False, separators=(",", ":")), flush=True)
        stop.wait(max(0.2, 2 - (time.monotonic() - inicio)))


if __name__ == "__main__":
    main()

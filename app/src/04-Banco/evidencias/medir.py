"""Reproduce las cifras del vigilante del Banco con los minutos de la ventana publicada."""
import csv
from datetime import datetime, timedelta
from pathlib import Path


def resumen(path):
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    start = datetime(2026, 12, 14, 9)
    end = datetime(2026, 12, 17, 18, 21)
    if len(rows) != (end - start) // timedelta(minutes=1) + 1:
        raise ValueError("Ventana incompleta")
    ok, latency = [], []
    retries = 0
    for i, row in enumerate(rows):
        clock = datetime.strptime(row["minuto_madrid"], "%Y-%m-%d %H:%M")
        if clock != start + timedelta(minutes=i):
            raise ValueError("Hay minutos ausentes, repetidos o fuera de orden")
        if row["http_publico"] in ("200", "200r"):
            ok.append(clock)
            latency.append(float(row["segundos"]))
            retries += int(row["http_publico"] == "200r")
    latency.sort()
    minutes, first, last = max(((b-a)//timedelta(minutes=1), a, b) for a,b in zip(ok,ok[1:]))
    print(f"{len(ok)} de {len(rows)} minutos con éxito ({100*len(ok)/len(rows):.2f} %).")
    print(f"{retries} minutos recuperados en el segundo intento.")
    for p in (50,95,99):
        index = p * len(latency) // 100
        print(f"p{p} = {latency[index]:.6f} s (índice {index} desde cero)")
    print(f"Mayor intervalo entre éxitos: {minutes} min, de {first} a {last}.")
    print(f"Minutos fallidos intermedios: {minutes-1}.")


if __name__ == "__main__":
    resumen(Path(__file__).with_name("vigilante.csv"))

import hashlib
import json
import os
import re
import signal
import sqlite3
import stat
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

STATE = Path("/state")
SESSIONS = Path("/sessions")
OUTPUT = Path("/publish/ledger.json")
LIMIT = 100
TYPES = ("deposito", "transferencia", "cargo", "abono")
FIELDS = (
    "accounts",
    "balances_cents",
    "bridge_cents",
    "deposits_cents",
    "negative_accounts",
    "mismatched_accounts",
    "pending_events",
    "sent_events",
    "pending_notices",
    "movements",
)
BOOT = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
EPOCH = re.compile(r"[a-f0-9]{32}")
DIGEST = re.compile(r"[a-f0-9]{64}")
INVALID = (OSError, ValueError, OverflowError, sqlite3.Error)


class Routing(NamedTuple):
    route: str
    phase: str
    epoch: str = ""
    owner: str = ""


def utc(stamp):
    return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def boot_clock():
    boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    uptime = Path("/proc/uptime").read_text(encoding="ascii").partition(".")[0]
    return boot, number(uptime)


def number(text):
    if not re.fullmatch(r"0|[1-9][0-9]{0,18}", text) or int(text) >= 2**63:
        raise ValueError
    return int(text)


def regular(path, maximum):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
        raise ValueError
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def line(path):
    regular(path, 512)
    with path.open("rb") as f:
        raw = f.read(513)
    text = raw.decode("ascii").removesuffix("\n")
    if len(raw) > 512 or any(char in text for char in "\t\r\n"):
        raise ValueError
    return text.split(" ")


def route(state, clock=boot_clock):
    unknown = Routing("Sin servicio", "UNKNOWN")
    passive = Routing("Sin servicio", "PASSIVE")
    try:
        if not stat.S_ISDIR(state.lstat().st_mode):
            return unknown
        try:
            owner = line(state / "owner")
        except FileNotFoundError:
            owner = None
        if owner is not None:
            phase, epoch, base, final = owner
            if not EPOCH.fullmatch(epoch) or not DIGEST.fullmatch(base):
                return unknown
            if phase in ("ACTIVE", "START", "DRAIN") and final == "-":
                target = "Respaldo" if phase == "ACTIVE" else "Transición"
            elif phase in ("CONFLICT", "RETURN") and DIGEST.fullmatch(final):
                target = "Respaldo" if phase == "CONFLICT" else "Transición"
            else:
                return unknown
            return Routing(target, phase, epoch, " ".join(owner))
    except INVALID:
        return unknown
    try:
        hb, at, status, identifier, since, wall = line(state / "latido")
        lb, issued, stamp = line(state / "lease")
        boot, now = clock()
        if not BOOT.fullmatch(boot) or hb != boot or lb != boot:
            return passive
        if not (0 <= now - number(at) < 50 and 0 <= now - number(issued) < 50):
            return passive
        if number(since) > number(at) or number(stamp) == 0 or number(wall) == 0:
            return passive
        if not (
            (status in ("ONLINE", "WAIT") and identifier == "-")
            or (status == "DONE" and EPOCH.fullmatch(identifier))
        ):
            return passive
        try:
            (state / "owner").lstat()
        except FileNotFoundError:
            return Routing("EVO", "PASSIVE")
        return unknown
    except INVALID:
        return passive


def aggregate(path, immutable, isolate=False):
    suffix = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    with ExitStack() as stack:
        db = stack.enter_context(
            closing(sqlite3.connect(path.absolute().as_uri() + suffix, uri=True, timeout=1))
        )
        if isolate:
            snapshot = stack.enter_context(closing(sqlite3.connect(":memory:")))
            db.backup(snapshot)
            db = snapshot
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        if isolate and db.execute("PRAGMA integrity_check").fetchmany(2) != [("ok",)]:
            raise ValueError
        row = db.execute("""
            WITH apuntes AS (
                SELECT iban_origen AS iban, -importe_cent AS valor FROM movimientos WHERE iban_origen IS NOT NULL
                UNION ALL SELECT iban_destino, importe_cent FROM movimientos
            ), descuadres AS (
                SELECT iban FROM cuentas LEFT JOIN apuntes USING(iban)
                GROUP BY iban HAVING saldo_cent <> coalesce(sum(valor),0)
            )
            SELECT
              (SELECT count(*) FROM cuentas WHERE interna=0),
              (SELECT coalesce(sum(saldo_cent),0) FROM cuentas),
              (SELECT coalesce(sum(saldo_cent),0) FROM cuentas WHERE interna=1),
              (SELECT coalesce(sum(importe_cent),0) FROM movimientos WHERE tipo='deposito'),
              (SELECT count(*) FROM cuentas WHERE saldo_cent<0),
              (SELECT count(*) FROM descuadres),
              (SELECT count(*) FROM outbox WHERE enviado=0),
              (SELECT count(*) FROM outbox WHERE enviado=1),
              (SELECT count(*) FROM avisos WHERE estado='pendiente'),
              (SELECT count(*) FROM movimientos)
        """).fetchone()
        if any(type(n) is not int for n in row):
            raise ValueError
        data = dict(zip(FIELDS, row, strict=True))
        data["balanced"] = (
            data["balances_cents"] == data["deposits_cents"]
            and data["negative_accounts"] == data["mismatched_accounts"] == 0
        )
        data["by_type"] = []
        for kind, count, cents in db.execute(
            "SELECT tipo,count(*),sum(importe_cent) FROM movimientos GROUP BY tipo ORDER BY tipo"
        ):
            if kind not in TYPES or type(cents) is not int or cents < 0:
                raise ValueError
            data["by_type"].append({"type": kind, "count": count, "cents": cents})
        data["recent"] = []
        for stamp, kind, cents in db.execute(
            """
            SELECT strftime('%Y-%m-%dT%H:%M:%SZ',fecha,'unixepoch'),tipo,importe_cent FROM movimientos
            ORDER BY fecha DESC,rowid DESC LIMIT ?
        """,
            (LIMIT,),
        ):
            if not stamp or kind not in TYPES or type(cents) is not int or cents < 0:
                raise ValueError
            data["recent"].append({"time": stamp, "type": kind, "cents": cents})
        return data


def saved(state, now):
    if not stat.S_ISDIR(state.lstat().st_mode):
        raise ValueError
    receipt = line(state / "ultima.fecha")
    created, expected, received = receipt
    stamp = number(created)
    datetime.strptime(received, "%Y-%m-%dT%H:%M:%SZ")
    if len(created) != 10 or not DIGEST.fullmatch(expected) or not 0 < stamp <= now + 30:
        raise ValueError
    path = state / "ultima.db"
    identity = regular(path, 64 << 20)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError
    data = aggregate(path, immutable=True)
    if regular(path, 64 << 20) != identity or line(state / "ultima.fecha") != receipt:
        raise ValueError
    age = max(0, int(now) - stamp)
    lag = f"{age // 60} min {age % 60} s" if age >= 60 else f"{age} s"
    data.update(
        source="saved",
        captured_at=utc(stamp),
        reason=f"Copia de hace {lag}.",
    )
    return data


def quiet_state(path):
    directory = path.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode):
        raise ValueError
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            continue
        raise ValueError
    return (
        directory.st_dev,
        directory.st_ino,
        directory.st_mtime_ns,
        directory.st_ctime_ns,
        regular(path, 64 << 20),
        path.lstat().st_ctime_ns,
    )


def quiet_wal(path):
    identity = quiet_state(path)
    with path.open("rb") as file:
        header = file.read(20)
        if header[:16] != b"SQLite format 3\0" or header[18:20] != b"\x02\x02":
            raise ValueError
        file.seek(0)
        before = hashlib.file_digest(file, "sha256").digest()
    if identity != quiet_state(path):
        raise ValueError
    data = aggregate(path, immutable=True, isolate=True)
    if identity != quiet_state(path):
        raise ValueError
    with path.open("rb") as file:
        after = hashlib.file_digest(file, "sha256").digest()
    if before != after or identity != quiet_state(path):
        raise ValueError
    return data


def live(sessions, epoch, now):
    directory = sessions / epoch / "live"
    for folder in (sessions, sessions / epoch, directory):
        if not stat.S_ISDIR(folder.lstat().st_mode):
            raise ValueError
    path = directory / "servicio.db"
    identity = regular(path, 1 << 30)
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            if not stat.S_ISREG(Path(str(path) + suffix).lstat().st_mode):
                raise ValueError
        except FileNotFoundError:
            pass
    try:
        data = aggregate(path, immutable=False)
    except sqlite3.OperationalError as exc:
        if getattr(exc, "sqlite_errorcode", 0) & 255 != sqlite3.SQLITE_CANTOPEN:
            raise
        data = quiet_wal(path)
    if regular(path, 1 << 30)[:2] != identity[:2]:
        raise ValueError
    data.update(source="live", captured_at=utc(now), reason=None)
    return data


def read_status(state=STATE, sessions=SESSIONS, clock=boot_clock):
    initial = route(state, clock)
    data = None
    if initial.route == "Respaldo":
        try:
            data = live(sessions, initial.epoch, time.time())
        except INVALID:
            pass
    current = route(state, clock)
    if data is None or initial != current:
        try:
            data = saved(state, time.time())
        except INVALID:
            data = dict(
                dict.fromkeys(FIELDS),
                source="unavailable",
                captured_at=None,
                balanced=None,
                by_type=[],
                recent=[],
                reason="No hay una copia verificada disponible.",
            )
        current = route(state, clock)
        if data["source"] == "saved":
            if current.route == "EVO":
                data["reason"] += " EVO crea una copia cada cinco minutos. El envío puede tardar más."
            elif current.route == "Respaldo":
                data["reason"] += " No se ha podido confirmar la lectura del libro activo."
            else:
                data["reason"] += " No hay una ruta de escritura confirmada."
    return {"route": current.route, "phase": current.phase, "updated_at": utc(time.time()), "ledger": data}


def publish(result, destination=OUTPUT):
    fd, temp = tempfile.mkstemp(prefix=".ledger-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temp, 0o640)
        os.replace(temp, destination)
    finally:
        Path(temp).unlink(missing_ok=True)


def main():
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    while not stop.is_set():
        started = time.monotonic()
        try:
            publish(read_status())
        except INVALID:
            print("No se pudo actualizar el resumen del banco.", file=sys.stderr, flush=True)
        stop.wait(max(0.1, 5 - (time.monotonic() - started)))


if __name__ == "__main__":
    main()

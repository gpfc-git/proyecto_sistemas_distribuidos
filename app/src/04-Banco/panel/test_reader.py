import hashlib
import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import private_reader as reader

BOOT = "120a1234-5678-abcd-a111-123456789abc"
EPOCH = "b" * 32
HASH = "f" * 64
SCHEMA = """
CREATE TABLE cuentas(iban TEXT, saldo_cent INTEGER, interna INTEGER);
CREATE TABLE movimientos(iban_origen TEXT, iban_destino TEXT, importe_cent INTEGER, tipo TEXT, fecha REAL);
CREATE TABLE outbox(enviado INTEGER);
CREATE TABLE avisos(estado TEXT);
INSERT INTO cuentas VALUES('private-a',800,0),('private-b',0,0),('private-c',200,1);
INSERT INTO movimientos VALUES(NULL,'private-a',1000,'deposito',100);
INSERT INTO movimientos VALUES('private-a','private-c',200,'cargo',101);
INSERT INTO outbox VALUES(1),(1),(0);
INSERT INTO avisos VALUES('pendiente'),('enviado');
"""


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / "state"
        self.dir = Path(temp.name) / "sessions"
        self.live = self.dir / EPOCH / "live" / "servicio.db"
        self.live.parent.mkdir(parents=True)
        self.state.mkdir()
        self.base = self.state / "ultima.db"
        for path in (self.base, self.live):
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA)
        self.stamp = int(time.time()) - 420
        self.receipt()
        self.write("lease", f"{BOOT} 990 1700000000")
        self.write("latido", f"{BOOT} 990 ONLINE - 900 1700000000")

    def receipt(self):
        digest = hashlib.sha256(self.base.read_bytes()).hexdigest()
        self.write("ultima.fecha", f"{self.stamp} {digest} 2026-01-02T03:04:05Z")

    def write(self, name, text):
        (self.state / name).write_bytes((text + "\n").encode())

    def owner(self, phase):
        final = HASH if phase in ("RETURN", "CONFLICT") else "-"
        self.write("owner", f"{phase} {EPOCH} {HASH} {final}")

    def read(self, ticks=1000):
        return reader.read_status(self.state, self.dir, lambda: (BOOT, ticks))

    def test_primary_uses_verified_copy_and_origin_time(self):
        before = self.base.read_bytes()
        for status in ("ONLINE -", "WAIT -", "DONE " + EPOCH):
            self.write("latido", f"{BOOT} 990 {status} 900 1700000000")
            result = self.read()
            self.assertEqual((result["route"], result["phase"]), ("EVO", "PASSIVE"))
            ledger = result["ledger"]
            self.assertEqual(ledger["source"], "saved")
            self.assertEqual(ledger["captured_at"], reader.utc(self.stamp))
            self.assertIn("7 min", ledger["reason"])
            self.assertEqual((ledger["accounts"], ledger["movements"]), (2, 2))
            self.assertEqual(
                (ledger["balances_cents"], ledger["deposits_cents"], ledger["bridge_cents"]),
                (1000, 1000, 200),
            )
            self.assertEqual(
                (ledger["pending_events"], ledger["sent_events"], ledger["pending_notices"]), (1, 2, 1)
            )
            self.assertTrue(ledger["balanced"])
            self.assertEqual(ledger["recent"][0]["type"], "cargo")
        self.assertEqual(before, self.base.read_bytes())

    def test_gateway_freshness_and_boot(self):
        self.assertEqual(self.read(1039)["route"], "EVO")
        self.assertEqual(self.read(1040)["route"], "Sin servicio")
        for name, value in (
            ("latido", f"{BOOT} 990 DOWN - 900 1700000000"),
            ("latido", f"{BOOT} 990 WAIT {EPOCH} 900 1700000000"),
            ("latido", f"{BOOT} 990 DONE - 900 1700000000"),
            ("latido", f"{BOOT} 990 ONLINE - 996 1700000000"),
            ("latido", f"{BOOT} 0990 ONLINE - 900 1700000000"),
            ("latido", f"{BOOT} 950 ONLINE - 900 1700000000"),
            ("latido", f"{BOOT} 990 ONLINE - 900 0"),
            ("lease", f"{BOOT} 1001 1700000000"),
            ("lease", f"{BOOT} 950 1700000000"),
            ("lease", f"{BOOT} 990 1700000000\r"),
            ("lease", f"{BOOT[:-1]}2 990 1700000000"),
            ("lease", f"{BOOT} 990 0"),
        ):
            with self.subTest(name=name, value=value):
                old = (self.state / name).read_bytes()
                self.write(name, value)
                self.assertEqual(self.read()["route"], "Sin servicio")
                (self.state / name).write_bytes(old)
        (self.state / "latido").unlink()
        self.assertEqual(self.read()["route"], "Sin servicio")

    def test_bad_owner_cannot_fall_back_to_primary(self):
        for value in (
            "",
            "b" * 513,
            f"ACTIVE ../outside {HASH} -",
            f"ACTIVE {EPOCH} {HASH} {HASH}",
            f"CONFLICT {EPOCH} {HASH} -",
            f"ACTIVE {EPOCH} {HASH} -\nextra",
        ):
            self.write("owner", value)
            result = self.read()
            self.assertEqual((result["route"], result["phase"]), ("Sin servicio", "UNKNOWN"))
            self.assertEqual(result["ledger"]["source"], "saved")

    def test_transitions_never_use_live(self):
        for phase in ("START", "DRAIN", "RETURN"):
            self.owner(phase)
            with patch.object(reader, "live", side_effect=AssertionError):
                result = self.read()
            self.assertEqual((result["route"], result["phase"]), ("Transición", phase))
            self.assertEqual(result["ledger"]["source"], "saved")

    def test_active_and_conflict_read_uncheckpointed_wal(self):
        with closing(sqlite3.connect(self.live)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.executescript("""
                UPDATE cuentas SET saldo_cent=900 WHERE iban='private-a';
                INSERT INTO movimientos VALUES(NULL,'private-a',100,'deposito',102);
            """)
            wal = Path(str(self.live) + "-wal")
            before = self.live.read_bytes(), wal.read_bytes()
            for phase in ("ACTIVE", "CONFLICT"):
                self.owner(phase)
                result = self.read()
                ledger = result["ledger"]
                self.assertEqual(
                    (result["route"], result["phase"], ledger["source"]), ("Respaldo", phase, "live")
                )
                self.assertEqual(ledger["balances_cents"], 1100)
                self.assertTrue(ledger["balanced"])
                self.assertNotIn(EPOCH, json.dumps(result))
                self.assertNotIn(HASH, json.dumps(result))
            self.assertEqual((self.live.read_bytes(), wal.read_bytes()), before)

    def quiet_db(self):
        self.owner("ACTIVE")
        with closing(sqlite3.connect(self.live)) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                UPDATE cuentas SET saldo_cent=900 WHERE iban='private-a';
                INSERT INTO movimientos VALUES(NULL,'private-a',100,'deposito',102);
            """)
        self.assertEqual(self.live.read_bytes()[18:20], b"\x02\x02")
        self.assertEqual(list(self.live.parent.iterdir()), [self.live])

    def simulate_ro_mount(self, mutation=None, error=sqlite3.SQLITE_CANTOPEN):
        normal = reader.aggregate

        def guarded(path, immutable, isolate=False):
            if not immutable:
                failure = sqlite3.OperationalError("unable to open database file")
                failure.sqlite_errorcode = error
                raise failure
            data = normal(path, immutable, isolate)
            if isolate and mutation:
                mutation()
            return data

        with patch.object(reader, "aggregate", side_effect=guarded):
            return self.read()["ledger"]

    def test_quiet_wal_read_only_mount(self):
        self.quiet_db()
        before = self.live.read_bytes()
        ledger = self.simulate_ro_mount()
        self.assertEqual(ledger["source"], "live")
        self.assertEqual(ledger["balances_cents"], 1100)
        self.assertEqual(self.live.read_bytes(), before)
        self.assertEqual(list(self.live.parent.iterdir()), [self.live])

    def test_only_cantopen_without_sidecars_permits_fallback(self):
        self.owner("ACTIVE")
        self.assertEqual(self.simulate_ro_mount()["source"], "saved")
        self.quiet_db()
        self.assertEqual(self.simulate_ro_mount(error=sqlite3.SQLITE_BUSY)["source"], "saved")
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(str(self.live) + suffix)
            side.touch()
            self.assertEqual(self.simulate_ro_mount()["source"], "saved")
            side.unlink()

    def test_writer_or_sidecar_during_immutable_copy(self):
        self.quiet_db()
        wal = Path(str(self.live) + "-wal")
        self.assertEqual(self.simulate_ro_mount(wal.touch)["source"], "saved")
        wal.unlink()

        def deposit():
            with closing(sqlite3.connect(self.live)) as db:
                db.executescript("""
                    UPDATE cuentas SET saldo_cent=1000 WHERE iban='private-a';
                    INSERT INTO movimientos VALUES(NULL,'private-a',100,'deposito',103);
                """)

        self.assertEqual(self.simulate_ro_mount(deposit)["source"], "saved")
        self.assertEqual(self.simulate_ro_mount()["balances_cents"], 1200)

    def test_changed_digest_disqualifies_quiet_wal(self):
        self.quiet_db()
        regular = hashlib.file_digest

        def different_after(file, algorithm):
            if file.name == str(self.live) or file.name == self.live:
                different_after.calls += 1
                if different_after.calls == 2:
                    return hashlib.sha256(b"changed")
            return regular(file, algorithm)

        different_after.calls = 0
        with patch.object(reader.hashlib, "file_digest", side_effect=different_after):
            self.assertEqual(self.simulate_ro_mount()["source"], "saved")
        self.assertEqual(different_after.calls, 2)

    def test_role_changes_during_read(self):
        self.owner("ACTIVE")
        original = reader.live

        def transition(*args):
            result = original(*args)
            self.owner("DRAIN")
            return result

        with patch.object(reader, "live", side_effect=transition):
            result = self.read()
        self.assertEqual(result["phase"], "DRAIN")
        self.assertEqual(result["ledger"]["source"], "saved")

    def test_missing_live_and_tampered_copy(self):
        self.owner("ACTIVE")
        self.live.unlink()
        self.assertEqual(self.read()["ledger"]["source"], "saved")
        self.base.write_bytes(b"bad")
        result = self.read()
        self.assertEqual(result["ledger"]["source"], "unavailable")
        self.assertIsNone(result["ledger"]["balanced"])
        self.assertIsNone(result["ledger"]["accounts"])

    def test_receipt_must_match_current_database(self):
        self.write("ultima.fecha", f"{self.stamp} {HASH} 2026-01-02T03:04:05Z")
        self.assertEqual(self.read()["ledger"]["source"], "unavailable")
        self.stamp = int(time.time()) + 90
        self.receipt()
        self.assertEqual(self.read()["ledger"]["source"], "unavailable")
        self.stamp = int(time.time())
        self.receipt()
        original = reader.aggregate

        def replaced(*args, **kwargs):
            data = original(*args, **kwargs)
            self.write("ultima.fecha", f"{self.stamp} {HASH} 2026-01-02T03:04:05Z")
            return data

        with patch.object(reader, "aggregate", side_effect=replaced):
            self.assertEqual(self.read()["ledger"]["source"], "unavailable")

    def test_sanitized_movements_and_reconciliation(self):
        self.owner("ACTIVE")
        with closing(sqlite3.connect(self.live)) as db, db:
            db.executemany(
                "INSERT INTO movimientos VALUES(NULL,'private-a',?,'deposito',?)",
                ((i, 500 + i) for i in range(150)),
            )
        result = self.read()
        rows = result["ledger"]["recent"]
        self.assertEqual([x["cents"] for x in rows], list(range(149, 49, -1)))
        self.assertTrue(all(set(x) == {"time", "type", "cents"} for x in rows))
        self.assertFalse(result["ledger"]["balanced"])
        self.assertEqual(result["ledger"]["mismatched_accounts"], 1)
        self.assertNotIn("private-", json.dumps(result))
        with closing(sqlite3.connect(self.live)) as db, db:
            db.execute("UPDATE movimientos SET tipo='private-data'")
        self.assertEqual(self.read()["ledger"]["source"], "saved")

    def test_publish_is_atomic(self):
        path = self.state.parent / "ledger.json"
        result = self.read()
        reader.publish(result, path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        with patch.object(reader.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            reader.publish({}, path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
        self.assertEqual(list(path.parent.glob(".ledger-*")), [])


if __name__ == "__main__":
    unittest.main()

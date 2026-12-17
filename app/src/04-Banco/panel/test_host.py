import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import host


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        state = self.directory / "status.json"
        ledger = dict.fromkeys(host.LEDGER_FIELDS, 0)
        ledger.update(
            accounts=2,
            balances_cents=500,
            deposits_cents=500,
            movements=1,
            source="saved",
            captured_at=host.now(),
            secret="NO_PUBLICAR",
            recent=[
                {
                    "type": "deposito",
                    "time": host.now(),
                    "cents": 500,
                    "titular": "NO_PUBLICAR",
                }
            ],
            by_type=[
                {"type": "deposito", "count": 1, "cents": 500, "iban": "NO_PUBLICAR"}
            ],
        )
        state.write_text(
            json.dumps({"route": "EVO", "phase": "PASSIVE", "ledger": ledger})
        )
        (self.directory / "origen.json").write_text(
            json.dumps(dict(ledger, source="live"))
        )
        self.config = patch.multiple(host, DATA=state, HISTORY=[], LAST=None)
        self.config.start()
        self.addCleanup(self.config.stop)
        self.server = host.ThreadingHTTPServer(("127.0.0.1", 0), host.Dashboard)
        worker = threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        )
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def send(self, path, body=None, cookie=None):
        with closing(
            http.client.HTTPConnection(*self.server.server_address, timeout=3)
        ) as c:
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            if cookie:
                headers["Cookie"] = cookie
            c.request("POST" if body else "GET", path, body, headers)
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()

    def populate(self, code=200):
        def probe(path):
            return (
                code,
                7,
                {
                    "estado": "listo",
                    "servicio": "banco",
                    "dependencias": {k: "cerrado" for k in host.DEPS},
                    "errores_5xx": 1,
                    "private": "NO_PUBLICAR",
                },
            )

        with patch.object(host, "probe", side_effect=probe):
            host.sample()

    def test_public_view_only_shows_anonymous_measurements(self):
        self.populate()
        status, headers, data = self.send("/panel/api/status")
        self.assertEqual(status, 200)
        result = json.loads(data)
        self.assertTrue(result["public"]["ok"])
        self.assertEqual(result["ledger"]["accounts"], 2)
        self.assertEqual(result["ledger"]["source"], "live")
        self.assertEqual(set(result["ledger"]["recent"][0]), {"type", "time", "cents"})
        self.assertNotIn(b"NO_PUBLICAR", data)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.send("/panel/privado/api/status")[0], 404)
        self.assertEqual(self.send("/panel/access.sha256")[0], 404)
        self.assertEqual(self.send("/panel/private.html")[0], 404)
        self.assertEqual(self.send("/panel/privado/")[0], 303)
        self.assertEqual(self.send("/panel/v1/auditoria")[0], 404)

    def test_unknown_data_never_produces_a_balance(self):
        self.populate()
        for change in (
            {"source": "demo"},
            {"source": "saved"},
            {"captured_at": None},
            {"movements": 99},
            {"recent": [{"type": "unknown", "cents": 0, "time": host.now()}]},
        ):
            data = dict(host.state()[2], source="live")
            data.update(change)
            self.assertEqual(host.summary(data)["source"], "unavailable")
            self.assertNotIn("balances_cents", host.summary(data))

    def window(self, server="EVO", seconds=60, age=0):
        end = datetime.now(UTC) - timedelta(seconds=age)
        start = end - timedelta(seconds=seconds)
        return {
            "server": server,
            "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "until": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total": 14,
            "panel": 6,
            "health": 3,
            "info": 1,
            "reads": 1,
            "writes": 1,
            "other": 2,
            "limited": 1,
            "errors": 2,
        }

    def test_traffic_only_exposes_valid_counters_from_active_server(self):
        self.populate()
        path = self.directory / "origen.json"
        window = self.window()
        data = json.loads(path.read_text())
        data["traffic"] = dict(window, raw="NO_PUBLICAR")
        path.write_text(json.dumps(data))
        public = host.view()
        self.assertEqual(public["traffic"], window)
        self.assertNotIn("traffic", public["ledger"])
        self.assertNotIn("NO_PUBLICAR", json.dumps(public))
        self.populate(502)
        self.assertIsNone(host.view()["traffic"])

    def test_traffic_rejects_crossed_incomplete_stale_and_impossible_counts(self):
        valid = self.window()
        for item in (
            None,
            {},
            self.window(age=15),
            self.window(age=-10),
            self.window(seconds=59),
            self.window("Respaldo"),
            dict(valid, errors=14),
            dict(valid, reads=True),
            dict(valid, other=1),
            dict(valid, limited=-1),
            dict(valid, total=15),
        ):
            self.assertIsNone(host.traffic(item, "EVO"))

    def test_standby_traffic_requires_active_route_and_local_window(self):
        window = self.window("Respaldo")
        (self.directory / "traffic.json").write_text(json.dumps(window))
        self.populate()
        self.assertIsNone(host.view()["traffic"])
        with patch.object(host, "state", return_value=("Respaldo", "ACTIVE", {})):
            self.assertIsNone(host.view()["traffic"])
            self.populate()
            self.assertEqual(host.view()["traffic"], window)

    def test_probes_use_a_recognizable_user_agent(self):
        with patch.object(host.http.client, "HTTPConnection") as factory:
            factory.return_value.getresponse.return_value.status = 503
            host.probe("/salud/listo")
            headers = factory.return_value.request.call_args.kwargs["headers"]
            self.assertEqual(headers["User-Agent"], "P04-observador/1.0")

    def test_failures_stay_visible_during_handoff(self):
        self.populate()
        self.populate(503)
        self.assertEqual(host.view()["route"], "Sin servicio")
        self.assertEqual([x["code"] for x in host.view()["history"]], [200, 503])
        with patch.object(host, "state", return_value=("Respaldo", "ACTIVE", {})):
            self.populate()
        self.assertEqual(host.view()["route"], "Respaldo")

    def test_stale_snapshot_is_not_live(self):
        self.populate()
        with patch.object(host.time, "time", return_value=host.time.time() + 60):
            self.assertEqual(host.view()["ledger"]["source"], "unavailable")

    def test_no_fallback_to_a_backup_while_evo_is_active(self):
        self.populate()
        (self.directory / "origen.json").unlink()
        self.assertNotIn("accounts", host.view()["ledger"])

    def test_changes_in_ownership_hide_the_old_ledger(self):
        self.populate()
        active = dict(host.state()[2], source="live", accounts=3)
        with patch.object(host, "state", return_value=("Respaldo", "ACTIVE", active)):
            self.assertEqual(host.view()["ledger"]["source"], "unavailable")
            self.populate()
            self.assertEqual(host.view()["ledger"]["accounts"], 3)
            self.populate(503)
            self.assertEqual(host.view()["ledger"]["source"], "unavailable")

    def test_stale_live_data_never_shows_old_amounts(self):
        self.populate()
        raw = json.loads((self.directory / "origen.json").read_text())
        raw["captured_at"] = "2020-01-01T10:00:00Z"
        (self.directory / "origen.json").write_text(json.dumps(raw))
        self.assertNotIn("balances_cents", host.view()["ledger"])


if __name__ == "__main__":
    unittest.main()

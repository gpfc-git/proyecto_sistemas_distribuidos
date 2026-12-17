import hashlib
import http.client
import json
import secrets
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import host


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.key = secrets.token_urlsafe(32)
        secret = self.directory / "hash"
        secret.write_text(hashlib.sha256(self.key.encode()).hexdigest())
        state = self.directory / "status.json"
        state.write_text(json.dumps({"route":"EVO","phase":"PASSIVE","ledger":{"accounts":7}}))
        self.config = patch.multiple(host, SECRET=secret, DATA=state, HISTORY=[], LAST=None)
        self.config.start()
        self.addCleanup(self.config.stop)
        self.server = host.ThreadingHTTPServer(("127.0.0.1",0), host.Dashboard)
        worker = threading.Thread(target=self.server.serve_forever,args=(0.01,),daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def send(self, path, body=None, cookie=None):
        with closing(http.client.HTTPConnection(*self.server.server_address,timeout=3)) as c:
            headers = {"Content-Type":"application/x-www-form-urlencoded"}
            if cookie:
                headers["Cookie"] = cookie
            c.request("POST" if body else "GET",path,body,headers)
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()

    def populate(self,code=200):
        def probe(path):
            return code,7,{"estado":"listo","servicio":"banco","dependencias":{
                k:"cerrado" for k in host.DEPS},"errores_5xx":1,"private":"NO_PUBLICAR"}
        with patch.object(host,"probe",side_effect=probe):
            host.sample()

    def test_public_view_has_no_ledger(self):
        self.populate()
        status,_,data=self.send("/panel/api/status")
        self.assertEqual(status,200)
        self.assertTrue(json.loads(data)["public"]["ok"])
        self.assertNotIn(b"ledger",data)
        self.assertNotIn(b"NO_PUBLICAR",data)
        self.assertNotIn(b"accounts",data)
        self.assertEqual(self.send("/panel/privado/api/status")[0],401)
        self.assertEqual(self.send("/panel/access.sha256")[0],404)
        self.assertEqual(self.send("/panel/private.html")[0],404)

    def test_session_requires_presenter_access(self):
        self.populate()
        self.assertEqual(self.send("/entrada","access=error")[0],403)
        code,headers,_=self.send("/panel/entrada","access="+self.key)
        self.assertEqual(code,303)
        cookie=headers["Set-Cookie"]
        self.assertIn("HttpOnly",cookie)
        self.assertIn("Secure",cookie)
        self.assertNotIn(self.key,cookie)
        value=cookie.split(";")[0]
        self.assertEqual(self.send("/privado/api/status",cookie=value+"X")[0],401)
        code,_,body=self.send("/panel/privado/api/status",cookie=value)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(body)["ledger"]["accounts"],7)
        with patch.object(host.time,"time",return_value=host.time.time()+22000):
            self.assertEqual(self.send("/panel/privado/api/status",cookie=value)[0],401)

    def test_failures_stay_visible_during_handoff(self):
        self.populate()
        self.populate(503)
        self.assertEqual(host.view()["route"],"Sin servicio")
        self.assertEqual([x["code"] for x in host.view()["history"]],[200,503])
        with patch.object(host,"state",return_value=("Respaldo","ACTIVE",{})):
            self.populate()
        self.assertEqual(host.view()["route"],"Respaldo")

    def test_stale_snapshot_is_not_live(self):
        self.populate()
        with patch.object(host.time,"time",return_value=host.time.time()+60):
            self.assertEqual(host.view(True)["ledger"]["source"],"unavailable")


if __name__=="__main__":
    unittest.main()

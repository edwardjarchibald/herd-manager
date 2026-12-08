#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "bin", "herd-webhook-server")


def load_server():
    loader = importlib.machinery.SourceFileLoader("hws", SERVER)
    spec = importlib.util.spec_from_loader("hws", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class WebhookServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_server()

    def setUp(self):
        self.mod.STATE.recent.clear()
        self.tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({
            "listen": "127.0.0.1:0",
            "path": "/hooks/herd",
            "secret": "test-secret",
            "notify": False,
            "log_file": tempfile.mktemp(suffix=".jsonl"),
            "max_recent": 50,
        }, self.tmp)
        self.tmp.close()
        os.environ["HERD_WEBHOOK_LISTEN"] = "127.0.0.1:0"
        os.environ["HERD_WEBHOOK_SECRET"] = "test-secret"
        self._old_cfg = self.mod.SERVER_CFG
        self.mod.SERVER_CFG = self.tmp.name
        cfg = self.mod._load_cfg()
        host, _ = self.mod._parse_listen(cfg["listen"])
        from http.server import ThreadingHTTPServer
        self.httpd = ThreadingHTTPServer((host, 0), self.mod.Handler)
        self.httpd.herd_cfg = cfg
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.mod.SERVER_CFG = self._old_cfg
        os.environ.pop("HERD_WEBHOOK_LISTEN", None)
        os.environ.pop("HERD_WEBHOOK_SECRET", None)
        os.unlink(self.tmp.name)

    def _post(self, path, body, secret="test-secret"):
        data = json.dumps(body).encode()
        req = urllib.request.Request(
            self.base + path, data=data, method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {secret}"},
        )
        return urllib.request.urlopen(req, timeout=3)

    def test_health(self):
        with urllib.request.urlopen(self.base + "/health", timeout=3) as r:
            self.assertEqual(json.load(r)["ok"], True)

    def test_post_stores_event(self):
        body = {"session": "ee-1", "new_status": "blocked", "previous_status": "working"}
        with self._post("/hooks/herd", body) as r:
            self.assertEqual(json.load(r)["ok"], True)
        with self.mod.STATE.lock:
            self.assertEqual(len(self.mod.STATE.recent), 1)
        req = urllib.request.Request(
            self.base + "/events/recent.json",
            headers={"Authorization": "Bearer test-secret"},
        )
        with urllib.request.urlopen(req, timeout=3) as r:
            events = json.load(r)["events"]
        self.assertEqual(events[0]["payload"]["session"], "ee-1")

    def test_bad_auth_rejected(self):
        body = {"session": "x", "new_status": "done"}
        req = urllib.request.Request(
            self.base + "/hooks/herd", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "Authorization": "Bearer wrong"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
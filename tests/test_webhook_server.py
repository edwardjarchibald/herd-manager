#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
        self._state = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self._state.close()
        os.environ["HERD_WEBHOOK_STATE"] = self._state.name
        self.mod._delivery_write({})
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
        os.environ.pop("HERD_WEBHOOK_STATE", None)
        os.unlink(self.tmp.name)
        try:
            os.unlink(self._state.name)
        except OSError:
            pass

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


class ForwardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_server()

    def setUp(self):
        self.mod.STATE.recent.clear()
        self.mod._NOTIFY_HOOK = None
        self._state = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self._state.close()
        os.environ["HERD_WEBHOOK_STATE"] = self._state.name
        os.environ["HERD_WEBHOOK_FORWARD_RETRY_S"] = "0.05"
        self.mod._delivery_write({})
        self.received = []
        self.stub_status = 200
        outer = self

        class Stub(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode())
                outer.received.append((self.headers.get("Authorization"), body, outer.stub_status))
                self.send_response(outer.stub_status)
                self.end_headers()

            def log_message(self, *_args):
                return

        self.stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        self.stub_port = self.stub.server_address[1]
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.log = tempfile.NamedTemporaryFile(delete=False)
        self.log.close()
        os.environ["HERD_WEBHOOK_SERVER_LOG"] = self.log.name
        os.environ["HERD_WEBHOOK_LISTEN"] = "127.0.0.1:0"
        os.environ["HERD_WEBHOOK_SECRET"] = "test-secret"
        self._old_cfg = self.mod.SERVER_CFG

    def tearDown(self):
        if getattr(self, "httpd", None):
            self.httpd.shutdown()
        self.stub.shutdown()
        self.mod.SERVER_CFG = self._old_cfg
        self.mod._NOTIFY_HOOK = None
        os.environ.pop("HERD_WEBHOOK_STATE", None)
        os.environ.pop("HERD_WEBHOOK_FORWARD_RETRY_S", None)
        try:
            os.unlink(self._state.name)
        except OSError:
            pass
        os.environ.pop("HERD_WEBHOOK_SERVER_LOG", None)
        os.environ.pop("HERD_WEBHOOK_LISTEN", None)
        os.environ.pop("HERD_WEBHOOK_SECRET", None)
        os.unlink(self.log.name)

    def _serve(self, extra):
        cfg_path = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        body = {
            "listen": "127.0.0.1:0",
            "path": "/hooks/herd",
            "secret": "test-secret",
            "notify": False,
            "log_file": tempfile.mktemp(suffix=".jsonl"),
            "max_recent": 50,
        }
        body.update(extra)
        json.dump(body, cfg_path)
        cfg_path.close()
        self.cfg_path = cfg_path.name
        self.mod.SERVER_CFG = cfg_path.name
        cfg = self.mod._load_cfg()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.mod.Handler)
        self.httpd.herd_cfg = cfg
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def _post(self, payload):
        data = json.dumps(payload).encode()
        req = urllib.request.Request(
            self.base + "/hooks/herd", data=data, method="POST",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-secret"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status, json.load(resp)

    def _wait(self, n, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if len(self.received) >= n:
                return True
            time.sleep(0.05)
        return False

    def _wait_status(self, status, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(item[2] == status for item in self.received):
                return True
            time.sleep(0.05)
        return False

    def _forward_url(self):
        return f"http://127.0.0.1:{self.stub_port}/hook"

    def test_done_forwarded_once_with_bearer(self):
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        payload = {"session": "ee-1", "new_status": "done", "previous_status": "working", "host": "frog"}
        status, body = self._post(payload)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(self._wait(1))
        time.sleep(0.6)
        self.assertEqual(len(self.received), 1)
        auth, got, _status = self.received[0]
        self.assertEqual(auth, "Bearer forward-secret")
        self.assertEqual(got["session"], "ee-1")
        self.assertEqual(got["new_status"], "done")
        log = open(self.log.name).read()
        self.assertNotIn("forward-secret", log)
        self.assertNotIn("Authorization", log)

    def test_blocked_forwarded(self):
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        status, _body = self._post({"session": "ee-2", "new_status": "blocked"})
        self.assertEqual(status, 200)
        self.assertTrue(self._wait(1))
        self.assertEqual(self.received[0][1]["new_status"], "blocked")

    def test_working_to_idle_is_forwarded(self):
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        payload = {"session": "ee-1349", "previous_status": "working", "new_status": "idle", "host": "frog"}
        status, body = self._post(payload)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(self._wait(1))
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0][1]["previous_status"], "working")
        self.assertEqual(self.received[0][1]["new_status"], "idle")

    def test_done_to_idle_is_not_forwarded(self):
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        status, _body = self._post({"session": "ee-1349", "previous_status": "done", "new_status": "idle"})
        self.assertEqual(status, 200)
        time.sleep(0.4)
        self.assertEqual(self.received, [])

    def test_working_logged_not_forwarded(self):
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        status, _body = self._post({"session": "ee-3", "new_status": "working"})
        self.assertEqual(status, 200)
        time.sleep(0.4)
        self.assertEqual(self.received, [])
        with self.mod.STATE.lock:
            self.assertEqual(self.mod.STATE.recent[-1]["payload"]["session"], "ee-3")

    def test_missing_or_placeholder_does_not_forward(self):
        self._serve({"forward_secret": "forward-secret"})
        status, _body = self._post({"session": "ee-4", "new_status": "done"})
        self.assertEqual(status, 200)
        time.sleep(0.3)
        self.assertEqual(self.received, [])
        self.httpd.shutdown()
        self.httpd = None
        self._serve({"forward_url": self._forward_url(), "forward_secret": "REPLACE_WITH_ROUTINE_SECRET"})
        status, _body = self._post({"session": "ee-5", "new_status": "blocked"})
        self.assertEqual(status, 200)
        time.sleep(0.3)
        self.assertEqual(self.received, [])

    def test_failing_forward_still_succeeds(self):
        self.stub_status = 500
        self._serve({"forward_url": self._forward_url(), "forward_secret": "forward-secret"})
        status, body = self._post({"session": "ee-6", "new_status": "done"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(self._wait(2, timeout=2.5))
        self.stub_status = 200
        self.assertTrue(self._wait_status(200))
        time.sleep(0.3)
        self.assertEqual(sum(1 for item in self.received if item[2] == 200), 1)

    def test_duplicate_delivery_notifies_and_forwards_once(self):
        notes = []
        self.mod._NOTIFY_HOOK = lambda payload: notes.append(payload["event_id"])
        self._serve({
            "forward_url": self._forward_url(),
            "forward_secret": "forward-secret",
            "notify": True,
            "notify_on": ["done", "blocked"],
        })
        payload = {
            "event_id": "same-event",
            "session": "ee-7",
            "previous_status": "working",
            "new_status": "done",
        }
        status, _body = self._post(payload)
        self.assertEqual(status, 200)
        status, _body = self._post(payload)
        self.assertEqual(status, 200)
        self.assertTrue(self._wait(1))
        time.sleep(0.35)
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0][1]["event_id"], "same-event")
        self.assertEqual(notes, ["same-event"])

    def test_restart_resumes_pending_forward_without_second_notification(self):
        notes = []
        self.mod._NOTIFY_HOOK = lambda payload: notes.append(payload["event_id"])
        self._serve({
            "forward_url": self._forward_url(),
            "forward_secret": "forward-secret",
            "notify": True,
            "notify_on": ["done", "blocked"],
        })
        payload = {
            "event_id": "left-behind",
            "session": "ee-8",
            "previous_status": "working",
            "new_status": "blocked",
        }
        self.mod._delivery_write({
            payload["event_id"]: {
                "payload": payload,
                "notified": True,
                "needs_forward": True,
                "forwarded": False,
            }
        })
        self.mod._delivery_resume()
        self.assertTrue(self._wait(1))
        time.sleep(0.35)
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0][1]["event_id"], "left-behind")
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main()
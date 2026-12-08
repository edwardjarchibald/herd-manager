#!/usr/bin/env python3
"""Webhook notifier tests (stdlib only; no live manager or external URL)."""
import importlib.util
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HERD = os.path.join(ROOT, "bin", "herd")


def load_herd():
    import importlib.machinery
    loader = importlib.machinery.SourceFileLoader("herd_mod", HERD)
    spec = importlib.util.spec_from_loader("herd_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class WebhookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.herd = load_herd()
        cls._log_fd, cls._log_path = tempfile.mkstemp(prefix="herd-test-log-")
        os.close(cls._log_fd)
        os.environ["HERD_TEST_LOG"] = cls._log_path

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("HERD_TEST_LOG", None)
        os.unlink(cls._log_path)

    def setUp(self):
        self.herd._WEBHOOK_POST = None
        self._outbox = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self._outbox.close()
        os.unlink(self._outbox.name)
        os.environ["HERD_WEBHOOK_OUTBOX"] = self._outbox.name
        os.environ["HERD_WEBHOOK_RETRY_S"] = "0.05"
        os.environ["HERD_WEBHOOK_CONFIG"] = os.path.join(tempfile.gettempdir(), "herd-webhook-missing-unittest.json")
        open(self._log_path, "w").close()

    def tearDown(self):
        try:
            os.unlink(self._outbox.name)
        except OSError:
            pass

    def _cfg(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"url": "http://127.0.0.1:9/", "secret": "x"}, f)
        f.close()
        os.environ["HERD_WEBHOOK_CONFIG"] = f.name
        return f.name

    def test_no_config_is_noop(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda *_a, **_k: posts.append(1)
        os.environ["HERD_WEBHOOK_CONFIG"] = os.path.join(tempfile.gettempdir(), "herd-webhook-missing-unittest.json")
        row = {"name": "s1", "is_agent": True, "agent_kind": "claude", "pane": "p1", "wsid": "w1", "agent": ""}
        wh.on_agent_status(row, "", "blocked", 1, None)
        self.assertEqual(posts, [])
        self.assertEqual(open(self._log_path).read(), "")

    def test_no_config_does_not_raise(self):
        wh = self.herd.WebhookNotifier()
        row = {"name": "s1", "is_agent": True, "agent_kind": "claude", "pane": "p1", "wsid": "w1"}
        wh.on_agent_status(row, "working", "blocked", 3, None)

    def test_first_snapshot_still_quiet(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        rows = [{"name": "s1", "is_agent": True, "agent": "blocked", "att": "blocked:7", "agent_kind": "c", "pane": "p", "wsid": "w"}]
        wh.after_structural(rows, 1, True)
        wh.on_agent_status(rows[0], "blocked", "blocked", 7, None)
        self.assertEqual(posts, [])
        os.unlink(cfg)

    def test_structural_snapshot_after_dropped_status_event(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "s1", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        done_row = dict(row, agent="done", att="done:99")
        wh.after_structural([done_row], 1, False)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["previous_status"], "working")
        self.assertEqual(posts[0]["new_status"], "done")
        self.assertIn("webhook: posted s1", open(self._log_path).read())
        os.unlink(cfg)

    def test_later_structural_with_initial_true_still_posts(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "s1", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        done_row = dict(row, agent="done", att="done:50")
        wh.after_structural([done_row], 1, True)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["new_status"], "done")
        os.unlink(cfg)

    def test_pane_resync_does_not_swallow_other_session_change(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        a = {"name": "ee-1", "is_agent": True, "agent_kind": "c", "pane": "p1", "wsid": "w1", "agent": "working"}
        b = {"name": "ee-2", "is_agent": True, "agent_kind": "c", "pane": "p2", "wsid": "w2", "agent": "working"}
        wh.after_structural([a, b], 1, True)
        b2 = dict(b, agent="blocked", att="blocked:3")
        wh.after_structural([a, b2], 2, False)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["session"], "ee-2")
        os.unlink(cfg)

    def test_local_seq_then_herdr_seq_no_duplicate(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "s1", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        ev = dict(row, agent="done", att="done:L88")
        wh.on_agent_status(ev, "working", "done", None, None)
        snap = dict(ev, att="done:1437")
        wh.after_structural([snap], 1, False)
        self.assertEqual(len(posts), 1)
        os.unlink(cfg)

    def test_new_done_sequence_posts_once(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "s1", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "done", "att": "done:10"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, att="done:20"), "done", "done", 20, None)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["sequence"], "20")
        os.unlink(cfg)

    def test_transition_posts_off_thread(self):
        wh = self.herd.WebhookNotifier()
        got = []

        def capture(url, secret, payload):
            got.append((url, secret, payload))

        self.herd._WEBHOOK_POST = capture
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"url": "http://127.0.0.1:1/hook", "secret": "sekrit"}, f)
            cfg = f.name
        os.environ["HERD_WEBHOOK_CONFIG"] = cfg
        row = {"name": "ee-1", "is_agent": True, "agent_kind": "claude", "pane": "pane-9", "wsid": "ws-9", "agent": ""}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="blocked", att="blocked:42"), "working", "blocked", 42, 1_700_000_000.0)
        self.assertEqual(len(got), 1)
        url, secret, payload = got[0]
        self.assertEqual(url, "http://127.0.0.1:1/hook")
        self.assertEqual(secret, "sekrit")
        self.assertEqual(payload["session"], "ee-1")
        self.assertEqual(payload["new_status"], "blocked")
        os.unlink(cfg)

    def test_production_emit_runs_off_main_thread(self):
        wh = self.herd.WebhookNotifier()
        cfg = self._cfg()
        threads = []
        done = threading.Event()
        real = self.herd._webhook_deliver

        def track(url, secret, payload):
            threads.append(threading.current_thread())
            real(url, secret, payload)
            done.set()

        self.herd._WEBHOOK_POST = None
        self.herd._webhook_deliver = track
        try:
            row = {"name": "z", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": ""}
            wh.after_structural([row], 1, True)
            wh.on_agent_status(dict(row, agent="working"), "", "working", None, None)
            self.assertTrue(done.wait(2.0))
            self.assertNotEqual(threads[0], threading.main_thread())
        finally:
            self.herd._webhook_deliver = real
            os.unlink(cfg)

    def test_failed_http_does_not_raise(self):
        def boom(*_a, **_k):
            raise OSError("network down")

        self.herd._WEBHOOK_POST = boom
        cfg = self._cfg()
        wh = self.herd.WebhookNotifier()
        row = {"name": "s", "is_agent": True, "agent_kind": "a", "pane": "p", "wsid": "w"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="done", att="done:1"), "", "done", 1, None)
        threading.Event().wait(1.2)
        os.unlink(cfg)

    def test_working_to_idle_is_a_finish(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "ee-1349", "is_agent": True, "agent_kind": "claude", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        idle = dict(row, agent="idle", att=None)
        wh.on_agent_status(idle, "working", "idle", None, None)
        wh.on_agent_status(idle, "idle", "idle", None, None)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["previous_status"], "working")
        self.assertEqual(posts[0]["new_status"], "idle")
        self.assertEqual(posts[0]["session"], "ee-1349")
        os.unlink(cfg)

    def test_done_to_idle_is_not_a_finish(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "ee-1349", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "done", "att": "done:4"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="idle", att=None), "done", "idle", None, None)
        wh.after_structural([dict(row, agent="idle", att=None)], 1, False)
        self.assertEqual(posts, [])
        os.unlink(cfg)

    def test_idle_without_working_is_not_a_finish(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda _u, _s, p: posts.append(p)
        cfg = self._cfg()
        row = {"name": "s", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "blocked"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="idle"), "blocked", "idle", None, None)
        wh.on_agent_status(dict(row, agent="idle"), "", "idle", None, None)
        self.assertEqual(posts, [])
        os.unlink(cfg)

    def _catcher(self):
        got = []

        class Catch(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                got.append(json.loads(self.rfile.read(n).decode()))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_args):
                return

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Catch)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd, got, f"http://127.0.0.1:{port}/hook"

    def _point(self, url):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"url": url, "secret": "local-secret"}, f)
        f.close()
        os.environ["HERD_WEBHOOK_CONFIG"] = f.name
        return f.name

    def _wait_until(self, pred, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if pred():
                return True
            time.sleep(0.05)
        return False

    def test_receiver_down_then_back(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        url = f"http://127.0.0.1:{port}/hook"
        cfg = self._point(url)
        wh = self.herd.WebhookNotifier()
        row = {"name": "ee-1", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="done", att="done:3"), "working", "done", 3, None)
        self.assertTrue(self._wait_until(lambda: bool(self.herd._webhook_outbox_read())))
        got = []

        class Catch(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                got.append(json.loads(self.rfile.read(n).decode()))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_args):
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", port), Catch)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            self.assertTrue(self._wait_until(lambda: len(got) == 1))
            time.sleep(0.25)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["new_status"], "done")
            self.assertEqual(self.herd._webhook_outbox_read(), {})
        finally:
            httpd.shutdown()
            os.unlink(cfg)

    def test_restart_delivers_pending_event(self):
        httpd, got, url = self._catcher()
        cfg = self._point(url)
        payload = {
            "event_id": "pending-restart",
            "session": "ee-2",
            "previous_status": "working",
            "new_status": "blocked",
        }
        self.herd._webhook_outbox_write({payload["event_id"]: {"payload": payload}})
        self.herd._webhook_ensure_drainer()
        try:
            self.assertTrue(self._wait_until(lambda: len(got) == 1))
            time.sleep(0.25)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["event_id"], "pending-restart")
            self.assertEqual(self.herd._webhook_outbox_read(), {})
        finally:
            httpd.shutdown()
            os.unlink(cfg)

    def test_missing_config_does_not_queue(self):
        wh = self.herd.WebhookNotifier()
        row = {"name": "s", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w", "agent": "working"}
        wh.after_structural([row], 1, True)
        wh.on_agent_status(dict(row, agent="done", att="done:1"), "working", "done", 1, None)
        self.assertFalse(os.path.exists(self._outbox.name))

    def test_working_to_idle_without_config_is_quiet(self):
        wh = self.herd.WebhookNotifier()
        os.environ["HERD_WEBHOOK_CONFIG"] = os.path.join(tempfile.gettempdir(), "herd-webhook-missing-unittest.json")
        row = {"name": "s", "is_agent": True, "agent_kind": "c", "pane": "p", "wsid": "w"}
        wh.on_agent_status(row, "working", "idle", None, None)

    def test_no_agent_row_skipped(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda *_: posts.append(1)
        cfg = self._cfg()
        wh.on_agent_status({"name": "plain", "is_agent": False}, "", "blocked", 1, None)
        self.assertEqual(posts, [])
        os.unlink(cfg)


if __name__ == "__main__":
    unittest.main()
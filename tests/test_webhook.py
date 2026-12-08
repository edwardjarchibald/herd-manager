#!/usr/bin/env python3
"""Webhook notifier tests (stdlib only; no live manager or external URL)."""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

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

    def setUp(self):
        self.herd._WEBHOOK_POST = None
        os.environ.pop("HERD_WEBHOOK_CONFIG", None)

    def test_no_config_is_noop(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda *_a, **_k: posts.append(1)
        os.environ["HERD_WEBHOOK_CONFIG"] = os.path.join(tempfile.gettempdir(), "herd-webhook-missing-unittest.json")
        row = {"name": "s1", "is_agent": True, "agent_kind": "claude", "pane": "p1", "wsid": "w1", "agent": ""}
        wh.on_agent_status(row, "", "blocked", 1, None)
        self.assertEqual(posts, [])

    def test_no_config_does_not_raise(self):
        wh = self.herd.WebhookNotifier()
        row = {"name": "s1", "is_agent": True, "agent_kind": "claude", "pane": "p1", "wsid": "w1"}
        wh.on_agent_status(row, "working", "blocked", 3, None)

    def test_baseline_skips_existing(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda url, secret, p: posts.append(p)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"url": "http://127.0.0.1:9/", "secret": "x"}, f)
            cfg = f.name
        os.environ["HERD_WEBHOOK_CONFIG"] = cfg
        rows = [{"name": "s1", "is_agent": True, "agent": "blocked", "att": "blocked:7", "agent_kind": "c", "pane": "p", "wsid": "w"}]
        wh.maybe_resync(rows, 1, True)
        wh.on_agent_status(rows[0], "blocked", "blocked", 7, None)
        self.assertEqual(posts, [])
        os.unlink(cfg)

    def test_transition_posts_off_thread(self):
        wh = self.herd.WebhookNotifier()
        got = []
        threads = []
        done = threading.Event()

        def capture(url, secret, payload):
            threads.append(threading.current_thread())
            got.append((url, secret, payload))
            done.set()

        self.herd._WEBHOOK_POST = capture
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"url": "http://127.0.0.1:1/hook", "secret": "sekrit"}, f)
            cfg = f.name
        os.environ["HERD_WEBHOOK_CONFIG"] = cfg
        row = {"name": "ee-1", "is_agent": True, "agent_kind": "claude", "pane": "pane-9", "wsid": "ws-9", "agent": ""}
        wh.maybe_resync([row], 1, True)
        main = threading.main_thread()
        wh.on_agent_status(row, "working", "blocked", 42, 1_700_000_000.0)
        self.assertTrue(done.wait(2.0), "webhook POST did not run in background")
        self.assertNotEqual(threads[0], main)
        self.assertEqual(len(got), 1)
        url, secret, payload = got[0]
        self.assertEqual(url, "http://127.0.0.1:1/hook")
        self.assertEqual(secret, "sekrit")
        self.assertEqual(payload["session"], "ee-1")
        self.assertEqual(payload["pane_id"], "pane-9")
        self.assertEqual(payload["workspace_id"], "ws-9")
        self.assertEqual(payload["agent_kind"], "claude")
        self.assertEqual(payload["previous_status"], "working")
        self.assertEqual(payload["new_status"], "blocked")
        self.assertEqual(payload["sequence"], "42")
        self.assertIn("timestamp", payload)
        os.unlink(cfg)

    def test_failed_http_does_not_raise(self):
        def boom(*_a, **_k):
            raise OSError("network down")

        self.herd._WEBHOOK_POST = boom
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"url": "http://127.0.0.1:9/"}, f)
            cfg = f.name
        os.environ["HERD_WEBHOOK_CONFIG"] = cfg
        wh = self.herd.WebhookNotifier()
        row = {"name": "s", "is_agent": True, "agent_kind": "a", "pane": "p", "wsid": "w"}
        wh.maybe_resync([row], 1, True)
        wh.on_agent_status(row, "", "done", 1, None)
        threading.Event().wait(1.2)
        os.unlink(cfg)

    def test_no_agent_row_skipped(self):
        wh = self.herd.WebhookNotifier()
        posts = []
        self.herd._WEBHOOK_POST = lambda *_: posts.append(1)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"url": "http://127.0.0.1:9/"}, f)
            cfg = f.name
        os.environ["HERD_WEBHOOK_CONFIG"] = cfg
        wh.on_agent_status({"name": "plain", "is_agent": False}, "", "blocked", 1, None)
        self.assertEqual(posts, [])
        os.unlink(cfg)


if __name__ == "__main__":
    unittest.main()
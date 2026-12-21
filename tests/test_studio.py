"""Exercise the same HTTP entry points used by the local browser."""

import http.client
import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sheetforge.studio.server import Handler, Studio, compile_request
from tests.test_handoff_features import TOTAL


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Studio(("127.0.0.1", 0))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = cls.server.origin

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, path, data=None, **headers):
        body = data
        if data is not None and not isinstance(data, bytes):
            body = json.dumps(data).encode()
        if body:
            headers = {
                "Origin": self.url,
                "Content-Type": "application/json",
                "X-SheetForge-Token": self.server.token,
                **headers,
            }
        request = Request(self.url + path, data=body, headers=headers)
        try:
            with urlopen(request, timeout=60) as response:
                return response.status, response.headers, response.read()
        except HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def test_assets_and_config_are_self_contained(self):
        for font in ("/manrope.woff2", "/jetbrains-mono.woff2"):
            status, headers, body = self.request(font)
            self.assertEqual(
                (status, headers["Content-Type"], body[:4]), (200, "font/woff2", b"wOF2")
            )
        for path in ("/", "/app.js", "/style.css"):
            status, headers, body = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            self.assertGreater(len(body), 1000)
        status, _, body = self.request("/api/config")
        config = json.loads(body)
        self.assertEqual(len(config["examples"]), 4)
        qr = next(e for e in config["examples"] if e["id"] == "qr_v3")
        self.assertEqual(qr["values"]["message"], "https://codeolympics.com/winter-2026/")
        self.assertEqual(qr["bitmap"], "matrix")
        self.assertEqual(qr["sample"]["status"], "RETURNED")
        self.assertNotIn("download", qr["sample"])
        self.assertEqual(qr["sample"]["outputs"]["chosen_mask"], 2)
        self.assertEqual(self.request("/legacy.xlsx")[0], 404)
        for example in config["examples"]:
            self.assertEqual(example["sample"]["interface"]["name"], example["id"])
        self.assertEqual(config["token"], self.server.token)

    def test_unknown_function_two_exports_and_edit_semantics(self):
        status, _, body = self.request("/api/inspect", {"source": TOTAL})
        self.assertEqual(status, 200)
        self.assertEqual([p["name"] for p in json.loads(body)["inputs"]], ["prices", "threshold"])
        links = []
        for threshold, expected in ((10, 32), (20, 20), (21, 0)):
            status, _, body = self.request(
                "/api/export",
                {"source": TOTAL, "values": {"prices": [8, 12, 20, 5], "threshold": threshold}},
            )
            self.assertEqual(status, 200, body)
            result = json.loads(body)
            self.assertEqual(result["outputs"], {"amount": expected})
            self.assertEqual(result["cost"]["formulas"], 30)
            links.append(result["download"])
            status, headers, xlsx = self.request(result["download"])
            self.assertEqual(status, 200)
            self.assertTrue(xlsx.startswith(b"PK"))
            self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(len(set(links)), len(links))

    def test_eight_downloads_stay_readable_until_the_ninth_export(self):
        links = []
        for i in range(9):
            status, _, body = self.request(
                "/api/export", {"source": f"def f(): return {i}", "values": {}}
            )
            self.assertEqual(status, 200, body)
            links.append(json.loads(body)["download"])
            if len(links) in (7, 8):
                for _ in range(2):
                    self.assertEqual(self.request(links[0])[0], 200)
        self.assertEqual(self.request(links[0])[0], 404)
        for url in links[1:]:
            self.assertEqual(self.request(url)[0], 200)

    def test_compile_slot_is_free_before_reply_on_success_and_error(self):
        observed = []
        send = Handler.send

        def observe(handler, status, body, *args, **kwargs):
            if handler.server is self.server:
                observed.append((status, handler.server.work.locked()))
            return send(handler, status, body, *args, **kwargs)

        data = {"source": "def f(x:int): return x+1", "values": {"x": 7}}
        with patch.object(Handler, "send", observe):
            for route in ("/api/preview", "/api/export"):
                self.assertEqual(self.request(route, dict(data, max_rows=0))[0], 400)
                self.assertEqual(self.request(route, data)[0], 200)
        self.assertEqual(observed, [(400, False), (200, False)] * 2)

    def test_helper_row_limit_matches_preview_and_download(self):
        data = {"source": "def f(x:int): return x+1", "values": {"x": 7}}
        for route in ("/api/preview", "/api/export"):
            for limit in (True, 0, 1, 400001):
                status, _, body = self.request(route, dict(data, max_rows=limit))
                self.assertEqual(status, 400)
                self.assertNotIn("download", json.loads(body))
            status, _, body = self.request(route, dict(data, max_rows=320000))
            self.assertEqual(status, 200, body)
            self.assertEqual(list(json.loads(body)["outputs"].values()), [8])

    def test_source_nul_is_an_input_error_before_tokenization(self):
        for route in ("inspect", "preview", "export"):
            data = {"source": "def f(): return 1\n# bad\x00comment"}
            if route != "inspect":
                data["values"] = {}
            status, _, body = self.request("/api/" + route, data)
            self.assertEqual(status, 400, body)
            self.assertIn("NUL", json.loads(body)["error"]["message"])
            self.assertNotIn("download", json.loads(body))
        valid = {"source": "def f(): return 1\n# escaped \\x00"}
        self.assertEqual(self.request("/api/inspect", valid)[0], 200)

    def test_syntax_column_counts_utf8_bytes(self):
        for name in ("测试a", "abc", "αβ"):
            line = f" return {name} ? 2"
            status, _, body = self.request(
                "/api/inspect", {"source": f"def f({name}:int):\n{line}"}
            )
            self.assertEqual(status, 400)
            error = json.loads(body)["error"]
            self.assertEqual((error["line"], error["column"]), (2, line.encode().index(b"?") + 1))

    def test_dangerous_or_invalid_source_has_no_download(self):
        for source in (
            "import os",
            'def f():\n return __import__("os")',
            "def f(a): return a",
            "def f(:",
        ):
            status, _, body = self.request("/api/export", {"source": source, "values": {}})
            self.assertEqual(status, 400)
            self.assertNotIn("download", json.loads(body))
        status, _, body = self.request(
            "/api/export", {"source": TOTAL, "values": {"prices": [1, 2, 3, 4], "threshold": "bad"}}
        )
        self.assertEqual(status, 400)
        self.assertNotIn("download", json.loads(body))

    def test_duplicate_fields_do_not_silently_replace_source_or_inputs(self):
        for payload in (
            b'{"source":"def f(): return 1","source":"def f(): return 2","values":{}}',
            b'{"source":"def f(x:int): return x","values":{"x":1,"x":2}}',
        ):
            for mode in ("preview", "export"):
                status, _, body = self.request("/api/" + mode, payload)
                self.assertEqual(status, 400, body)
                self.assertIn("Duplicate input", json.loads(body)["error"]["message"])
                self.assertNotIn("download", json.loads(body))

    def test_preview_matches_initial_workbook_text_validation(self):
        for mode in ("preview", "export"):
            for text in ("中文", "\t", "valid"):
                data = {"source": 'def f(s:"Text<8>"): return s', "values": {"s": text}}
                status, _, body = self.request("/api/" + mode, data)
                result = json.loads(body)
                if text == "valid":
                    self.assertEqual(status, 200, body)
                    self.assertEqual(result["outputs"], {"s": text})
                else:
                    self.assertEqual(status, 400, body)
                    self.assertIn("printable ASCII", result["error"]["message"])
                    self.assertNotIn("download", result)

    def test_invalid_values_fail_before_planning_or_export(self):
        data = {"source": 'def f(s:"Text<53>"): return s', "values": {"s": "é"}}
        with (
            patch("sheetforge.studio.server.plan") as plan,
            patch("sheetforge.studio.server.export") as export,
        ):
            for mode in ("preview", "export"):
                status, _, body = self.request("/api/" + mode, data)
                self.assertEqual(status, 400, body)
                self.assertIn("printable ASCII", json.loads(body)["error"]["message"])
            plan.assert_not_called()
            export.assert_not_called()

    def test_assertion_failure_remains_exportable(self):
        source = "def f(n:int):\n assert n>0\n return n"
        status, _, body = self.request("/api/export", {"source": source, "values": {"n": 0}})
        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertEqual(result["status"], "ASSERTION_FAILED")
        self.assertIn("download", result)

    def test_origins_tokens_and_path_traversal(self):
        data = {"source": TOTAL}
        self.assertEqual(self.request("/api/inspect", data, Origin="http://evil.example")[0], 403)
        self.assertEqual(
            self.request("/api/inspect", data, **{"X-SheetForge-Token": "wrong"})[0], 403
        )
        self.assertEqual(self.request("/api/config", **{"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("/api/config", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request("/download/../server.py")[0], 404)
        self.assertEqual(self.request("/../server.py")[0], 404)

    def test_idle_connection_cannot_compile_after_server_close(self):
        with Studio(("127.0.0.1", 0)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            self.addCleanup(client.close)
            try:
                client.request("GET", "/")
                client.getresponse().read()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(5)
            headers = {
                "Origin": server.origin,
                "Content-Type": "application/json",
                "X-SheetForge-Token": server.token,
            }
            client.request("POST", "/api/inspect", json.dumps({"source": TOTAL}), headers)
            reply = client.getresponse()
            reply.read()
            self.assertEqual(reply.status, 503)
            self.assertTrue(reply.will_close)

    def test_close_during_export_does_not_publish_a_dead_link(self):
        started, resume = threading.Event(), threading.Event()
        files, replies = [], []

        def pause(data, destination):
            result = compile_request(data, destination)
            files.append(destination)
            started.set()
            resume.wait(10)
            return result

        # Shut down only this disposable instance, never the shared test server.
        self.server = Studio(("127.0.0.1", 0))
        self.url = self.server.origin
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        payload = {"source": "def f(): return 42", "values": {}}
        with patch("sheetforge.studio.server.compile_request", pause):
            client = threading.Thread(
                target=lambda: replies.append(self.request("/api/export", payload))
            )
            client.start()
            try:
                self.assertTrue(started.wait(10))
                self.server.shutdown()
                self.server.server_close()
                resume.set()
                client.join(10)
                self.assertTrue(self.server.work.acquire(timeout=5))
                self.server.work.release()
                self.assertEqual(replies[0][0], 503)
                self.assertNotIn("download", json.loads(replies[0][2]))
                self.assertFalse(self.server.exports)
                self.assertFalse(files[0].parent.exists())
            finally:
                resume.set()
                self.server.shutdown()
                self.server.server_close()
                thread.join()
                client.join(10)

    def test_overlap_and_body_envelope(self):
        self.server.work.acquire()
        try:
            self.assertEqual(self.request("/api/inspect", {"source": TOTAL})[0], 409)
        finally:
            self.server.work.release()
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.putrequest("POST", "/api/inspect")
        for key, value in {
            "Origin": self.url,
            "X-SheetForge-Token": self.server.token,
            "Content-Type": "application/json",
            "Content-Length": "1048577",
        }.items():
            connection.putheader(key, value)
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)
        connection.close()
        self.assertEqual(self.request("/api/inspect", {"source": " " * 40_000})[0], 400)
        self.assertEqual(self.request("/api/inspect", {"source": TOTAL})[0], 200)

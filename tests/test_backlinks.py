"""外链台账巡检自测：本地起一个 HTTP 服务，覆盖 存活 / nofollow / 未找到 / 页面 404 四种判定。"""
from __future__ import annotations

import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from core.audit.options import CrawlOptions
from core.backlinks import check_backlink, find_backlink, url_key

TARGET = "http://example.test/landing"

PAGES = {
    "/ok": b'<html><body><a href="http://example.test/landing">target</a></body></html>',
    "/nofollow": b'<html><body><a rel="nofollow" href="http://example.test/landing">link</a></body></html>',
    "/sponsored": b'<html><body><a rel="sponsored noopener" href="http://example.test/landing">ad</a></body></html>',
    "/missing": b'<html><body><a href="http://example.test/other">x</a></body></html>',
    "/utm": b'<html><body><a href="http://example.test/landing?utm_source=a&spm=b">x</a></body></html>',
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = PAGES.get(self.path)
        if body is None:
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html>not found</html>")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class BacklinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def _check(self, path: str) -> dict:
        opts = CrawlOptions(max_urls=1, timeout=10, only_html=True)
        return check_backlink(self._url(path), TARGET, opts)

    def test_url_key_ignores_scheme_and_tracking(self):
        self.assertEqual(url_key("https://A.com/x/?utm_source=1"), url_key("http://a.com/x"))
        self.assertNotEqual(url_key("http://a.com/x"), url_key("http://a.com/y"))

    def test_alive(self):
        res = self._check("/ok")
        self.assertEqual(res["status"], "ok", res)
        self.assertTrue(res["found"])
        self.assertEqual(res["http"], 200)

    def test_nofollow(self):
        res = self._check("/nofollow")
        self.assertEqual(res["status"], "nofollow", res)
        self.assertTrue(res["nofollow"])
        self.assertIn("nofollow", res["rel"])

    def test_sponsored_counts_as_weightless(self):
        res = self._check("/sponsored")
        self.assertEqual(res["status"], "nofollow", res)

    def test_missing(self):
        res = self._check("/missing")
        self.assertEqual(res["status"], "missing", res)
        self.assertFalse(res["found"])

    def test_http_error(self):
        res = self._check("/nope-404")
        self.assertEqual(res["status"], "http_error", res)
        self.assertEqual(res["http"], 404)

    def test_utm_link_matches(self):
        res = self._check("/utm")
        self.assertEqual(res["status"], "ok", res)

    def test_pick_prefers_dofollow(self):
        hit = find_backlink([
            {"href": TARGET, "rel": ["nofollow"], "anchor": "a"},
            {"href": "http://example.test/landing?utm_source=x", "rel": [], "anchor": "b"},
        ], TARGET)
        self.assertIsNotNone(hit)
        self.assertNotIn("nofollow", hit["rel"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
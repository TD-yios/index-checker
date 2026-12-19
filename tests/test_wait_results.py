"""结果等待与零结果页识别的测试。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from core import checker as C
from core.engines import BaiduEngine


class _Page:
    def __init__(self, has_selector: bool, body: str) -> None:
        self.has_selector = has_selector
        self.body = body
        self.waits: list[int] = []
        self.selector_checks = 0

    def query_selector(self, sel):
        self.selector_checks += 1
        return object() if self.has_selector else None

    def inner_text(self, sel):
        return self.body

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


class WaitResultsTests(unittest.TestCase):
    def _sess(self, has_selector: bool, body: str, markers: tuple[str, ...]):
        engine = SimpleNamespace(wait_selector="#content_left", empty_markers=markers)
        page = _Page(has_selector, body)
        return SimpleNamespace(page=page, engine=engine), page

    def test_returns_results_when_container_present(self) -> None:
        sess, page = self._sess(True, "", ("未找到相关结果",))
        self.assertEqual(C.BrowserSession.wait_results(sess, 3), "results")
        self.assertEqual(page.waits, [])

    def test_returns_empty_on_zero_result_page(self) -> None:
        sess, _ = self._sess(False, "抱歉，未找到相关结果。", ("未找到相关结果",))
        self.assertEqual(C.BrowserSession.wait_results(sess, 5), "empty")

    def test_times_out_without_container_or_marker(self) -> None:
        sess, _ = self._sess(False, "加载中", ())
        self.assertEqual(C.BrowserSession.wait_results(sess, 0.5), "timeout")

    def test_wait_page_ready_prefers_wait_results(self) -> None:
        calls: list = []

        class _S:
            engine = SimpleNamespace(wait_selector="#content_left")
            page = SimpleNamespace(wait_for_timeout=lambda ms: calls.append(ms))

            def wait_results(self, timeout_s):
                calls.append(("wait_results", round(timeout_s, 2)))
                return "empty"

            def dismiss_overlays(self):
                calls.append("overlays")

        C._wait_page_ready(_S(), SimpleNamespace(wait_timeout=25))
        self.assertEqual(calls[0], ("wait_results", 12.5))
        self.assertIn("overlays", calls)

    def test_baidu_has_empty_markers(self) -> None:
        self.assertIn("未找到相关结果", BaiduEngine.empty_markers)


if __name__ == "__main__":
    unittest.main()
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import core.checker as checker
from core.config import JobConfig
from core.engines import get_engine


class FakePage:
    """够 run_job 用最小页面：不联网，按调用次数返回固定结果。"""

    def __init__(self) -> None:
        self.url = "https://www.baidu.com/s?wd=%E7%A4%BA%E4%BE%8B%E5%93%81%E7%89%8C"
        self.waits: list[int] = []

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)

    def wait_for_selector(self, *args, **kwargs) -> None:
        return None

    def dismiss_overlays(self) -> None:
        return None

    def evaluate(self, js: str, payload=None):
        if payload is not None:
            return 1
        return [{
            "kind": "organic",
            "hit_id": "ic-1",
            "title": "示例品牌",
            "href": "https://www.example.com/",
            "mu": "",
            "extra_mu": [],
            "display": "www.example.com",
            "snippet": "",
            "links": ["https://www.example.com/"],
        }]

    def screenshot(self, **kwargs) -> None:
        return None

    def content(self) -> str:
        return "<html></html>"

    def inner_text(self, selector: str) -> str:
        return ""


class FakeSession:
    """替代 BrowserSession：按 reason_plan 依次返回安全验证原因，并记录重启次数。"""

    reason_plan: list[str] = []
    navigations: list[int] = []
    starts = 0
    closes = 0
    fail_start_after: int | None = None

    def __init__(self, engine_name: str, cfg: JobConfig, emit) -> None:
        self.name = engine_name
        self.cfg = cfg
        self.emit = emit
        self.engine = get_engine(engine_name)
        self.page = FakePage()
        self.reasons = list(FakeSession.reason_plan)
        FakeSession.navigations = []
        FakeSession.starts = 0
        FakeSession.closes = 0

    def start(self) -> None:
        FakeSession.starts += 1
        if (FakeSession.fail_start_after is not None
                and FakeSession.starts > FakeSession.fail_start_after):
            raise RuntimeError("模拟浏览器启动失败")

    def close(self) -> None:
        FakeSession.closes += 1

    def navigate_search(self, keyword: str, page_no: int, per_page: int,
                        target_url: str = "") -> str:
        FakeSession.navigations.append(page_no)
        return self.page.url

    def reopen_page(self, keyword: str, page_no: int, per_page: int,
                    target_url: str = "") -> str:
        FakeSession.navigations.append(page_no)
        return self.page.url

    def warm_up(self) -> None:
        return None

    def blocked_reason(self, url: str) -> str:
        return self.reasons.pop(0) if self.reasons else ""

    def dismiss_overlays(self) -> None:
        return None

    def enrich(self, items, target: str = "") -> None:
        return None

    def capture(self, path: Path, hits=None):
        return None


def make_cfg(outdir: Path, captcha_retry: int) -> JobConfig:
    return JobConfig(
        tasks=[{
            "brand": "示例品牌",
            "keyword": "示例品牌",
            "target_url": "https://www.example.com/",
            "library_id": 1,
        }],
        engines={
            "baidu": {"enabled": True, "proxy": ""},
            "google": {"enabled": False, "proxy": ""},
            "bing": {"enabled": False, "proxy": ""},
            "toutiao": {"enabled": False, "proxy": ""},
        },
        max_pages=1,
        captcha_retry=captcha_retry,
        captcha_retry_delay=0.01,
        output_dir=str(outdir),
    )


class CaptchaRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._origin = checker.BrowserSession
        checker.BrowserSession = FakeSession
        FakeSession.fail_start_after = None
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        checker.BrowserSession = self._origin
        self.tmp.cleanup()

    def _run(self, reasons: list[str], captcha_retry: int):
        events: list[dict] = []
        FakeSession.reason_plan = reasons
        cfg = make_cfg(Path(self.tmp.name), captcha_retry)
        result = checker.run_job(cfg, events.append)
        return events, result

    def test_retry_until_captcha_clears(self) -> None:
        events, result = self._run(
            ["百度安全验证（验证码）", "百度安全验证（验证码）", ""], captcha_retry=2
        )
        self.assertEqual(len(FakeSession.navigations), 3)
        self.assertEqual(FakeSession.starts, 3)
        self.assertEqual(FakeSession.closes, FakeSession.starts)
        self.assertEqual(result["summary"]["hit_tasks"], 1)
        done = [e for e in events if e["type"] == "task_done"][0]
        self.assertEqual(done["status"], "hit")
        self.assertTrue(any("重启浏览器后重试通过" in e.get("message", "") for e in events))

    def test_retry_exhausted_marks_captcha(self) -> None:
        events, result = self._run(
            ["百度安全验证（验证码）", "百度安全验证（验证码）"], captcha_retry=1
        )
        self.assertEqual(len(FakeSession.navigations), 2)
        self.assertEqual(FakeSession.starts, 2)
        self.assertEqual(FakeSession.closes, FakeSession.starts)
        self.assertEqual(result["summary"]["hit_tasks"], 0)
        done = [e for e in events if e["type"] == "task_done"][0]
        self.assertEqual(done["status"], "error")
        self.assertIn("已重启浏览器重试 1 次", done["summary"])

    def test_restart_failure_marks_error(self) -> None:
        FakeSession.fail_start_after = 1
        events, result = self._run(
            ["百度安全验证（验证码）", "百度安全验证（验证码）"], captcha_retry=2
        )
        self.assertEqual(len(FakeSession.navigations), 1)
        self.assertEqual(result["summary"]["hit_tasks"], 0)
        page_ev = [e for e in events if e["type"] == "page"][0]
        self.assertIn("浏览器重启失败", page_ev["message"])
        done = [e for e in events if e["type"] == "task_done"][0]
        self.assertEqual(done["status"], "error")


if __name__ == "__main__":
    unittest.main()

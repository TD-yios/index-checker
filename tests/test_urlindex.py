from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import urlindex as U
from core.config import JobConfig
from core.engines import ResultItem


def _cfg(*enabled: str) -> JobConfig:
    cfg = JobConfig()
    cfg.engines = {n: {"enabled": n in enabled, "proxy": ""} for n in ("baidu", "google", "bing", "toutiao")}
    cfg.delay_min = 0.0
    cfg.delay_max = 0.0
    return cfg


def _item(url: str, rank: int = 1, kind: str = "organic", title: str = "标题",
          hit_id: str = "") -> ResultItem:
    return ResultItem(rank=rank, title=title, href=url, display="", real_url=url, kind=kind,
                      hit_id=hit_id)


class ParseInputTests(unittest.TestCase):
    def test_adds_scheme_and_strips_fragment(self) -> None:
        valid, invalid = U.parse_url_input("energee.geely.com/zh/news/1#top\nhttps://example.com/a?b=1\n")
        self.assertEqual(valid, ["https://energee.geely.com/zh/news/1",
                                 "https://example.com/a?b=1"])
        self.assertEqual(invalid, [])

    def test_dedupes_by_normalized_key(self) -> None:
        valid, _ = U.parse_url_input(
            "example.com/a\nhttps://www.example.com/a/\nhttp://example.com/a#x\n"
        )
        self.assertEqual(len(valid), 1)

    def test_skips_blank_lines(self) -> None:
        valid, invalid = U.parse_url_input("\n\n   \n example.com\n")
        self.assertEqual(valid, ["https://example.com/"])
        self.assertEqual(invalid, [])

    def test_invalid_lines_reported(self) -> None:
        valid, invalid = U.parse_url_input("ftp://example.com/x\n不是链接\nexample.com/有 空格\n")
        self.assertEqual(valid, [])
        self.assertEqual(len(invalid), 3)

    def test_empty_input(self) -> None:
        self.assertEqual(U.parse_url_input(""), ([], []))


class QueryTests(unittest.TestCase):
    def test_bare_address_for_most_engines(self) -> None:
        url = "https://www.example.com/news/1?x=1#frag"
        for engine in ("baidu", "bing", "toutiao"):
            self.assertEqual(U.build_query(engine, url), "example.com/news/1", engine)

    def test_google_uses_site_operator(self) -> None:
        url = "https://www.example.com/news/1/"
        self.assertEqual(U.build_query("google", url), "site:example.com/news/1")
        self.assertEqual(U.build_query("google", "https://example.com/"), "site:example.com")

    def test_empty_key_falls_back_to_raw_url(self) -> None:
        self.assertEqual(U.build_query("baidu", "https://"), "https://")


class MatchHitTests(unittest.TestCase):
    def test_exact_organic_match(self) -> None:
        url = "https://example.com/news/1"
        items = [_item("https://www.example.com/news/1/", rank=4, title="文章标题",
                       hit_id="hit-9")]
        hit = U.match_hit(items, url, "baidu")
        self.assertTrue(hit["matched"])
        self.assertEqual(hit["position"], 4)
        self.assertEqual(hit["title"], "文章标题")
        self.assertEqual(hit["note"], "")
        self.assertEqual(hit["hit_id"], "hit-9")

    def test_ignores_non_organic_items(self) -> None:
        url = "https://example.com/news/1"
        items = [_item(url, rank=1, kind="ad")]
        self.assertFalse(U.match_hit(items, url, "baidu")["matched"])

    def test_inner_page_other_path_is_not_a_hit(self) -> None:
        url = "https://example.com/news/1"
        items = [_item("https://example.com/news/2")]
        self.assertFalse(U.match_hit(items, url, "baidu")["matched"])

    def test_homepage_falls_back_to_same_domain_result(self) -> None:
        url = "https://example.com/"
        items = [_item("https://example.com/home", rank=2)]
        hit = U.match_hit(items, url, "bing")
        self.assertTrue(hit["matched"])
        self.assertEqual(hit["note"], "首页：同域名结果")
        self.assertEqual(hit["position"], 2)

    def test_homepage_fallback_does_not_apply_to_inner_pages(self) -> None:
        url = "https://example.com/news/1"
        items = [_item("https://example.com/news/2")]
        self.assertFalse(U.match_hit(items, url, "bing")["matched"])

    def test_extra_urls_are_considered(self) -> None:
        url = "https://example.com/news/1"
        item = _item("https://example.com/other")
        item.extra_urls = ["http://example.com/news/1"]
        self.assertTrue(U.match_hit([item], url, "baidu")["matched"])

    def test_empty_items(self) -> None:
        self.assertFalse(U.match_hit([], "https://example.com/", "baidu")["matched"])


class RedirectTests(unittest.TestCase):
    def test_returns_final_url_when_changed(self) -> None:
        resp = SimpleNamespace(url="https://example.com/news/x", close=lambda: None)
        with mock.patch("requests.get", return_value=resp) as get:
            final = U.resolve_redirect("https://example.com/zh/news/x", "")
        self.assertEqual(final, "https://example.com/news/x")
        get.assert_called_once()

    def test_returns_empty_when_same(self) -> None:
        resp = SimpleNamespace(url="https://www.example.com/news/x/", close=lambda: None)
        with mock.patch("requests.get", return_value=resp):
            self.assertEqual(U.resolve_redirect("https://example.com/news/x", ""), "")

    def test_request_failure_returns_empty(self) -> None:
        with mock.patch("requests.get", side_effect=RuntimeError("boom")):
            self.assertEqual(U.resolve_redirect("https://example.com/news/x", ""), "")


class SummarizeTests(unittest.TestCase):
    def test_counts(self) -> None:
        rows = [
            {"status": "indexed"}, {"status": "not_indexed"}, {"status": "captcha"},
            {"status": "network_error"}, {"status": "error"}, {"status": "indexed"},
        ]
        self.assertEqual(U.summarize(rows),
                         {"total": 6, "indexed": 2, "not_indexed": 1, "abnormal": 3})

    def test_empty(self) -> None:
        self.assertEqual(U.summarize([]), {"total": 0, "indexed": 0, "not_indexed": 0, "abnormal": 0})


class RetryPlanTests(unittest.TestCase):
    def test_groups_abnormal_only_by_engine_in_order(self) -> None:
        rows = [
            {"engine": "baidu", "url": "https://example.com/a", "status": "indexed"},
            {"engine": "baidu", "url": "https://example.com/b", "status": "captcha"},
            {"engine": "google", "url": "https://example.com/b", "status": "network_error"},
            {"engine": "baidu", "url": "https://example.com/b", "status": "captcha"},
            {"engine": "bing", "url": "https://example.com/c", "status": "not_indexed"},
            {"engine": "toutiao", "url": "https://example.com/d", "status": "error"},
        ]
        self.assertEqual(U.retry_plan(rows), {
            "baidu": ["https://example.com/b"],
            "google": ["https://example.com/b"],
            "toutiao": ["https://example.com/d"],
        })

    def test_empty_or_all_normal(self) -> None:
        self.assertEqual(U.retry_plan([]), {})
        self.assertEqual(
            U.retry_plan([{"engine": "baidu", "url": "https://example.com/a", "status": "indexed"}]),
            {},
        )


class ExportTests(unittest.TestCase):
    def test_csv_headers_and_labels(self) -> None:
        rows = [{
            "url": "https://example.com/news/1", "engine_label": "百度",
            "status": "indexed", "position": 3, "title": "文章标题",
            "hit_url": "https://www.example.com/news/1/", "note": "",
            "query": "example.com/news/1", "checked_at": "2026-12-16 18:30:00",
            "screenshot": "C:/shots/001.png",
        }, {
            "url": "https://example.com/news/2", "engine_label": "谷歌",
            "status": "not_indexed", "position": "", "title": "",
            "hit_url": "", "note": "结果 0 条",
            "query": "site:example.com/news/2", "checked_at": "2026-12-16 18:30:05",
        }]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            back = U.export_csv(path, rows)
            raw = Path(back).read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8-sig")
        self.assertTrue(text.startswith("URL,搜索引擎,设备,状态,自然排名,命中标题,命中URL,备注,查询词,检查时间"))
        self.assertIn("已收录", text)
        self.assertIn("未收录", text)
        self.assertIn("结果 0 条", text)
        # CSV 不写截图存储路径；截图只嵌入 Excel 报告的单元格
        self.assertNotIn("C:/shots/001.png", text)
        self.assertNotIn("截图", text)
        self.assertEqual(len(text.strip().splitlines()), 3)


class DeviceDimensionTests(unittest.TestCase):
    def test_retry_plan_by_device_keeps_engine_and_device(self) -> None:
        rows = [
            {"engine": "baidu", "device": "desktop", "url": "https://example.com/a", "status": "error"},
            {"engine": "baidu", "device": "mobile", "url": "https://example.com/a", "status": "timeout"},
            {"engine": "baidu", "device": "mobile", "url": "https://example.com/b", "status": "captcha"},
            {"engine": "google", "device": "desktop", "url": "https://example.com/c", "status": "indexed"},
        ]
        self.assertEqual(U.retry_plan_by_device(rows), {
            ("baidu", "desktop"): ["https://example.com/a"],
            ("baidu", "mobile"): ["https://example.com/a", "https://example.com/b"],
        })

    def test_export_report_contains_device_column_and_split_summary(self) -> None:
        import tempfile
        from openpyxl import load_workbook

        rows = [
            {"url": "https://example.com/", "engine": "baidu", "engine_label": "百度",
             "device": "desktop", "device_label": "桌面端", "status": "indexed",
             "position": 1, "title": "桌面标题", "hit_url": "https://example.com/",
             "note": "", "query": "example.com/", "checked_at": "2026-12-19 10:00:00",
             "screenshot": ""},
            {"url": "https://example.com/", "engine": "baidu", "engine_label": "百度",
             "device": "mobile", "device_label": "移动端", "status": "not_indexed",
             "position": "", "title": "", "hit_url": "", "note": "结果 0 条",
             "query": "example.com/", "checked_at": "2026-12-19 10:00:05",
             "screenshot": ""},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.xlsx"
            U.export_report(out, rows)
            wb = load_workbook(out)
            ws = wb["汇总"]
            labels = [ws.cell(row=r, column=1).value for r in (9, 10)]
            self.assertEqual(labels, ["百度 · 桌面端", "百度 · 移动端"])
            ws2 = wb["明细"]
            dev_col = U.REPORT_DETAIL_COLS.index("设备") + 1
            self.assertEqual(ws2.cell(row=2, column=dev_col).value, "桌面端")
            self.assertEqual(ws2.cell(row=3, column=dev_col).value, "移动端")


class UrlReportTests(unittest.TestCase):
    def test_export_report_has_summary_detail_and_embedded_screenshot(self) -> None:
        import shutil
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "shot.png"
            shutil.copyfile(Path(__file__).resolve().parents[1] / "assets" / "check.png", shot)
            rows = [
                {"url": "https://example.com/", "engine": "baidu", "engine_label": "百度",
                 "status": "indexed", "position": 1, "title": "首页标题",
                 "hit_url": "https://example.com/", "note": "",
                 "query": "example.com/", "checked_at": "2026-12-18 22:00:00",
                 "screenshot": str(shot)},
                {"url": "https://example.com/a", "engine": "baidu", "engine_label": "百度",
                 "status": "not_indexed", "position": "", "title": "", "hit_url": "",
                 "note": "结果 0 条", "query": "example.com/a",
                 "checked_at": "2026-12-18 22:00:02", "screenshot": ""},
                {"url": "https://example.com/b", "engine": "google", "engine_label": "谷歌",
                 "status": "error", "position": "", "title": "", "hit_url": "",
                 "note": "timeout", "query": "site:example.com/b",
                 "checked_at": "2026-12-18 22:00:05", "screenshot": ""},
            ]
            out = Path(tmp) / "URL收录查询报告.xlsx"
            saved = U.export_report(out, rows)
            self.assertEqual(saved, str(out))
            self.assertTrue(out.is_file())
            wb = load_workbook(out)
            self.assertEqual(wb.sheetnames, ["汇总", "明细"])
            ws = wb["汇总"]
            self.assertEqual(ws["A1"].value, "URL 收录查询报告")
            self.assertEqual([ws.cell(row=4, column=i).value for i in range(1, 6)],
                             ["检查项", "已收录", "未收录", "异常", "已收录率"])
            self.assertEqual([ws.cell(row=5, column=i).value for i in range(1, 6)],
                             [3, 1, 1, 1, "33.3%"])
            self.assertEqual([ws.cell(row=8, column=i).value for i in range(1, 7)],
                             ["搜索引擎", "检查项", "已收录", "未收录", "异常", "已收录率"])
            self.assertEqual([ws.cell(row=9, column=i).value for i in range(1, 7)],
                             ["百度", 2, 1, 1, 0, "50.0%"])
            self.assertEqual([ws.cell(row=10, column=i).value for i in range(1, 7)],
                             ["谷歌", 1, 0, 0, 1, "0.0%"])
            ws2 = wb["明细"]
            self.assertEqual([ws2.cell(row=1, column=i).value for i in range(1, len(U.REPORT_DETAIL_COLS) + 1)],
                             U.REPORT_DETAIL_COLS)
            status_col = U.REPORT_DETAIL_COLS.index("状态") + 1
            self.assertEqual(ws2.cell(row=2, column=status_col).value, "已收录")
            self.assertEqual(ws2.cell(row=4, column=status_col).value, "页面异常")
            self.assertGreaterEqual(len(ws2._images), 1)
            # 截图列必须是真正的单元格嵌入图，单元格里不能留下路径文本
            self.assertIsNone(ws2.cell(row=2, column=U.REPORT_DETAIL_COLS.index("截图") + 1).value)

    def test_export_report_rejects_empty_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                U.export_report(Path(tmp) / "x.xlsx", [])


class _FakeSession:
    def __init__(self, engine_name, cfg, emit):
        self.name = engine_name
        self.cfg = cfg
        self.emit = emit
        self.page = SimpleNamespace(url="")
        self.closed = False

    def start(self) -> None:
        pass

    def warm_up(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class CheckUrlsTests(unittest.TestCase):
    def _run(self, cfg, urls, ask, redirect=None, stop=None, session_cls=_FakeSession,
             engine_urls=None):
        events: list[dict] = []
        with mock.patch.object(U, "BrowserSession", session_cls), \
                mock.patch.object(U, "_ask_engine", side_effect=ask), \
                mock.patch.object(U, "resolve_redirect", return_value=redirect or ""):
            results = U.check_urls(cfg, urls, on_event=events.append, should_stop=stop,
                                   engine_urls=engine_urls)
        return results, events

    def test_indexed_result_and_event_order(self) -> None:
        url = "https://example.com/news/1"
        items = [_item("https://www.example.com/news/1/", rank=4, title="文章标题")]

        def ask(sess, cfg, emit, engine_name, label, query, host):
            self.assertEqual(query, "example.com/news/1")
            return ("ok", items, "", "https://www.baidu.com/s?wd=x", True)

        results, events = self._run(_cfg("baidu"), [url], ask)
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["status"], "indexed")
        self.assertEqual(row["engine"], "baidu")
        self.assertEqual(row["engine_label"], "百度")
        self.assertEqual(row["position"], 4)
        self.assertEqual(row["title"], "文章标题")
        self.assertEqual(row["hit_url"], "https://www.example.com/news/1/")
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("url_result", kinds)
        self.assertEqual(kinds[-1], "done")
        self.assertEqual(events[-1]["total"], 1)
        self.assertEqual(events[-1]["stopped"], False)
        start = events[0]
        self.assertEqual((start["total"], start["urls"], start["engines"]), (1, 1, ["baidu"]))

    def test_not_indexed_when_results_do_not_match(self) -> None:
        url = "https://example.com/news/1"

        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("ok", [_item("https://other.example.com/news/1")], "", "u", True)

        results, _ = self._run(_cfg("baidu"), [url], ask)
        self.assertEqual(results[0]["status"], "not_indexed")
        self.assertIn("未见该 URL", results[0]["note"])

    def test_not_indexed_with_zero_results(self) -> None:
        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("ok", [], "", "u", True)

        results, _ = self._run(_cfg("baidu"), ["https://example.com/news/1"], ask)
        self.assertEqual(results[0]["note"], "结果 0 条")

    def test_redirect_recheck_hits_new_address(self) -> None:
        url = "https://example.com/zh/news/x"
        final = "https://example.com/news/x"
        calls: list[str] = []

        def ask(sess, cfg, emit, engine_name, label, query, host):
            calls.append(query)
            if query == "example.com/zh/news/x":
                return ("ok", [], "", "u1", True)
            if query == "example.com/news/x":
                return ("ok", [_item(final, rank=2, title="跳转后标题")], "", "u2", True)
            return ("ok", [], "", "u", True)

        results, events = self._run(_cfg("baidu"), [url], ask, redirect=final)
        self.assertEqual(calls, ["example.com/zh/news/x", "example.com/news/x"])
        self.assertEqual(results[0]["status"], "indexed")
        self.assertEqual(results[0]["note"], f"原地址跳转至 {final}")
        self.assertEqual(results[0]["query"], "example.com/news/x")
        self.assertTrue(any("跳转到" in e.get("message", "") for e in events))

    def test_redirect_recheck_still_not_indexed(self) -> None:
        url = "https://example.com/zh/news/x"
        final = "https://example.com/news/x"

        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("ok", [], "", "u", True)

        results, _ = self._run(_cfg("baidu"), [url], ask, redirect=final)
        self.assertEqual(results[0]["status"], "not_indexed")
        self.assertEqual(results[0]["query"], "example.com/news/x")

    def test_captcha_and_network_are_abnormal(self) -> None:
        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("captcha", [], "安全验证", "u", True)

        results, events = self._run(_cfg("baidu"), ["https://example.com/a", "https://example.com/b"], ask)
        self.assertEqual([r["status"] for r in results], ["captcha", "captcha"])
        self.assertEqual(results[0]["note"], "安全验证")
        self.assertEqual(U.summarize(results)["abnormal"], 2)
        self.assertEqual(events[-1]["total"], 2)

    def test_browser_start_failure_marks_every_url_error(self) -> None:
        class _BrokenSession(_FakeSession):
            def start(self) -> None:
                raise RuntimeError("chrome 启动失败")

        results, events = self._run(
            _cfg("baidu"), ["https://example.com/a", "https://example.com/b"],
            lambda *a, **k: ("ok", [], "", "", True), session_cls=_BrokenSession,
        )
        self.assertEqual([r["status"] for r in results], ["error", "error"])
        self.assertIn("chrome 启动失败", results[0]["note"])
        self.assertTrue(any(e.get("level") == "error" for e in events))

    def test_empty_inputs_emit_done(self) -> None:
        results, events = self._run(_cfg("baidu"), [], lambda *a, **k: ("ok", [], "", "", True))
        self.assertEqual(results, [])
        self.assertEqual(events[-1]["type"], "done")

    def test_stop_halts_further_urls(self) -> None:
        called: list[str] = []

        def ask(sess, cfg, emit, engine_name, label, query, host):
            called.append(query)
            return ("ok", [], "", "u", True)

        results, events = self._run(
            _cfg("baidu"), ["https://example.com/a", "https://example.com/b"], ask,
            stop=lambda: True,
        )
        self.assertEqual(results, [])
        self.assertEqual(called, [])
        self.assertTrue(events[-1]["stopped"])

    def test_engine_urls_restricts_engine_and_url_pairs(self) -> None:
        calls: list[tuple[str, str]] = []

        def ask(sess, cfg, emit, engine_name, label, query, host):
            calls.append((engine_name, query))
            return ("ok", [], "", "u", True)

        results, events = self._run(
            _cfg("baidu", "google"), ["https://example.com/base"], ask,
            engine_urls={
                "baidu": ["https://example.com/b", "https://example.com/b"],
                "google": ["https://example.com/c"],
            },
        )
        self.assertEqual(sorted(calls), [("baidu", "example.com/b"), ("google", "site:example.com/c")])
        self.assertEqual([(r["engine"], r["url"]) for r in results], [
            ("baidu", "https://example.com/b"),
            ("google", "https://example.com/c"),
        ])
        self.assertEqual(events[0]["total"], 2)
        self.assertEqual(events[0]["engines"], ["baidu", "google"])
        self.assertEqual(events[0]["urls"], 2)

    def test_engine_urls_skips_engines_without_entries(self) -> None:
        calls: list[str] = []

        def ask(sess, cfg, emit, engine_name, label, query, host):
            calls.append(engine_name)
            return ("ok", [], "", "u", True)

        results, events = self._run(
            _cfg("baidu", "google"), [], ask,
            engine_urls={"baidu": ["https://example.com/a"]},
        )
        self.assertEqual(calls, ["baidu"])
        self.assertEqual(len(results), 1)
        self.assertEqual(events[0]["total"], 1)
        self.assertEqual(events[0]["engines"], ["baidu"])

    def test_multiple_engines_multiply_total(self) -> None:
        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("ok", [], "", "u", True)

        results, events = self._run(
            _cfg("baidu", "google"), ["https://example.com/a"],
            ask,
        )
        self.assertEqual(len(results), 2)
        self.assertEqual({r["engine"] for r in results}, {"baidu", "google"})
        self.assertEqual(events[0]["total"], 2)
        google_row = [r for r in results if r["engine"] == "google"][0]
        self.assertEqual(google_row["query"], "site:example.com/a")


class _ManualPage:
    def __init__(self) -> None:
        self.url = "https://www.baidu.com/s?wd=aws"
        self.front = 0
        self.goto_urls: list[str] = []

    def bring_to_front(self) -> None:
        self.front += 1

    def goto(self, url: str, wait_until=None, timeout=None) -> None:
        self.goto_urls.append(url)


class _ManualSession:
    def __init__(self, headless: bool = True) -> None:
        self.cfg = _cfg("baidu")
        self.cfg.headless = headless
        self.cfg.captcha_wait = 5
        self.page = _ManualPage()
        self.engine = SimpleNamespace(wait_selector="div")
        self.restarted = 0
        self.restart_error: Exception | None = None

    def restart_visible(self) -> None:
        self.restarted += 1
        if self.restart_error is not None:
            raise self.restart_error
        self.cfg = copy.copy(self.cfg)
        self.cfg.headless = False


class ManualVerifyTests(unittest.TestCase):
    def test_headless_auto_pops_visible_window_and_waits(self) -> None:
        sess = _ManualSession(headless=True)
        events: list[dict] = []
        with mock.patch.object(U, "_wait_manual_verify", return_value=True) as wait:
            ok = U._manual_verify(sess, sess.cfg, events.append)
        self.assertTrue(ok)
        self.assertEqual(sess.restarted, 1)
        self.assertFalse(sess.cfg.headless)
        self.assertEqual(sess.page.goto_urls, ["https://www.baidu.com/s?wd=aws"])
        self.assertEqual(sess.page.front, 1)
        self.assertTrue(any("已弹出浏览器" in e.get("message", "") for e in events))
        args, kwargs = wait.call_args
        self.assertFalse(args[1].headless)
        self.assertIs(kwargs.get("announce"), False)

    def test_visible_mode_uses_existing_browser_window(self) -> None:
        sess = _ManualSession(headless=False)
        events: list[dict] = []
        with mock.patch.object(U, "_wait_manual_verify", return_value=True):
            ok = U._manual_verify(sess, sess.cfg, events.append)
        self.assertTrue(ok)
        self.assertEqual(sess.restarted, 0)
        self.assertEqual(sess.page.front, 1)
        self.assertEqual(sess.page.goto_urls, [])
        self.assertTrue(any("请在浏览器中完成安全验证" in e.get("message", "") for e in events))

    def test_popup_failure_returns_false(self) -> None:
        sess = _ManualSession(headless=True)
        sess.restart_error = RuntimeError("窗口启动失败")
        events: list[dict] = []
        with mock.patch.object(U, "_wait_manual_verify", return_value=True) as wait:
            ok = U._manual_verify(sess, sess.cfg, events.append)
        self.assertFalse(ok)
        wait.assert_not_called()
        self.assertTrue(any("弹出浏览器窗口失败" in e.get("message", "") for e in events))

    def test_zero_wait_skips_manual_verify(self) -> None:
        sess = _ManualSession(headless=True)
        sess.cfg.captcha_wait = 0
        events: list[dict] = []
        with mock.patch.object(U, "_wait_manual_verify", return_value=True) as wait:
            ok = U._manual_verify(sess, sess.cfg, events.append)
        self.assertFalse(ok)
        self.assertEqual(sess.restarted, 0)
        wait.assert_not_called()
        self.assertEqual(events, [])


class _NavRacePage:
    def __init__(self, fail_times: int = 1) -> None:
        self.url = "https://www.google.com/search?q=x"
        self.fail_times = fail_times
        self.eval_calls = 0
        self.waits: list[int] = []
        self.load_waits = 0

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)

    def wait_for_load_state(self, state: str, timeout=None) -> None:
        self.load_waits += 1

    def evaluate(self, js: str):
        self.eval_calls += 1
        if self.eval_calls <= self.fail_times:
            raise RuntimeError(
                "Execution context was destroyed, most likely because of a navigation"
            )
        return ["raw"]


class _NavRaceSession:
    def __init__(self, fail_times: int = 1, blocked_after: bool = False) -> None:
        self.page = _NavRacePage(fail_times)
        self.engine = SimpleNamespace(
            extract_js=lambda: "js",
            parse_items=lambda raw: [_item("https://aws.amazon.com/cn/what-is/canary-release/")],
        )
        self.blocked_after = blocked_after
        self.blocked_calls = 0
        self.enriched = 0

    def navigate_search(self, keyword: str, page_no: int, per_page: int,
                        target_url: str = "") -> str:
        return self.page.url

    def blocked_reason(self, url: str) -> str:
        self.blocked_calls += 1
        if self.blocked_after and self.blocked_calls >= 2:
            return "谷歌触发异常流量验证"
        return ""

    def enrich(self, items, target: str = "") -> None:
        self.enriched += 1


class NavigationRetryTests(unittest.TestCase):
    def test_parse_retries_after_navigation_destroys_context(self) -> None:
        sess = _NavRaceSession(fail_times=1)
        cfg = _cfg("google")
        cfg.captcha_retry = 0
        events: list[dict] = []
        with mock.patch.object(U, "_wait_page_ready", return_value=None):
            status, items, message, search_url, sess_ok = U._ask_engine(
                sess, cfg, events.append, "google", "谷歌", "site:aws.amazon.com/x", "aws.amazon.com"
            )
        self.assertEqual(status, "ok")
        self.assertEqual(len(items), 1)
        self.assertEqual(sess.page.eval_calls, 2)
        self.assertEqual(sess.page.load_waits, 1)
        self.assertTrue(any("页面正在跳转" in e.get("message", "") for e in events))
        self.assertEqual(sess.enriched, 1)

    def test_persistent_navigation_error_still_marks_page_error(self) -> None:
        sess = _NavRaceSession(fail_times=99)
        cfg = _cfg("google")
        cfg.captcha_retry = 0
        events: list[dict] = []
        with mock.patch.object(U, "_wait_page_ready", return_value=None):
            status, items, message, search_url, sess_ok = U._ask_engine(
                sess, cfg, events.append, "google", "谷歌", "site:aws.amazon.com/x", "aws.amazon.com"
            )
        self.assertEqual(status, "error")
        self.assertEqual(items, [])
        self.assertIn("Execution context was destroyed", message)
        self.assertEqual(sess.page.eval_calls, 5)

    def test_mobile_url_query_uses_mobile_extract_js(self) -> None:
        from core.engines import get_engine

        captured: list[str] = []

        class _Page:
            url = "https://www.baidu.com/s?wd=geely.com"

            def evaluate(self, js: str):
                captured.append(js)
                return [{"kind": "organic", "title": "Geely", "href": "https://www.geely.com/",
                         "mu": "https://www.geely.com/", "display": "geely.com", "links": []}]

            def wait_for_timeout(self, ms: int) -> None:
                pass

            def wait_for_load_state(self, state: str, timeout=None) -> None:
                pass

        sess = _NavRaceSession()
        sess.page = _Page()
        sess.engine = get_engine("baidu")
        cfg = _cfg("baidu")
        cfg.device = "mobile"
        cfg.captcha_retry = 0
        events: list[dict] = []
        with mock.patch.object(U, "_wait_page_ready", return_value=None):
            status, items, message, search_url, sess_ok = U._ask_engine(
                sess, cfg, events.append, "baidu", "百度", "geely.com", "geely.com"
            )
        self.assertEqual(status, "ok")
        self.assertEqual(len(items), 1)
        self.assertEqual(len(captured), 1)
        self.assertIn("smartapps", captured[0])
        self.assertEqual(sess.enriched, 1)

    def test_late_captcha_after_navigation_is_not_marked_not_indexed(self) -> None:
        sess = _NavRaceSession(fail_times=1, blocked_after=True)
        cfg = _cfg("google")
        cfg.captcha_retry = 0
        events: list[dict] = []
        with mock.patch.object(U, "_wait_page_ready", return_value=None), \
                mock.patch.object(U, "_try_solve_captcha", return_value=False), \
                mock.patch.object(U, "_manual_verify", return_value=False):
            status, items, message, search_url, sess_ok = U._ask_engine(
                sess, cfg, events.append, "google", "谷歌", "site:aws.amazon.com/x", "aws.amazon.com"
            )
        self.assertEqual(status, "captcha")
        self.assertIn("谷歌触发异常流量验证", message)
        self.assertEqual(items, [])
        self.assertEqual(sess.enriched, 0)


class _RestartSession:
    """记录 start/close 次数的假会话，用于验证断连后的重建。"""

    instances: list["_RestartSession"] = []

    def __init__(self, engine_name, cfg, emit):
        self.name = engine_name
        self.cfg = cfg
        self.emit = emit
        self.page = SimpleNamespace(url="")
        self.starts = 0
        self.closes = 0
        _RestartSession.instances.append(self)

    def start(self) -> None:
        self.starts += 1

    def warm_up(self) -> None:
        pass

    def close(self) -> None:
        self.closes += 1


class SessionRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        _RestartSession.instances = []

    def test_ask_engine_marks_session_dead_on_closed_connection(self) -> None:
        class _DeadSession:
            page = SimpleNamespace(url="")
            engine = SimpleNamespace()

            def navigate_search(self, *args, **kwargs):
                raise RuntimeError("Playwright connection closed")

        events: list[dict] = []
        status, items, message, search_url, sess_ok = U._ask_engine(
            _DeadSession(), _cfg("baidu"), events.append, "baidu", "百度",
            "example.com/news/1", "example.com",
        )
        self.assertEqual(status, "error")
        self.assertEqual(items, [])
        self.assertFalse(sess_ok)
        self.assertIn("Playwright connection closed", message)

    def test_check_urls_restarts_session_and_retries_same_url(self) -> None:
        urls = ["https://example.com/1", "https://example.com/2"]
        calls = {"n": 0}

        def ask(sess, cfg, emit, engine_name, label, query, host):
            calls["n"] += 1
            if calls["n"] == 1:
                return ("error", [], "Playwright connection closed", "", False)
            return ("ok", [_item("https://" + query)], "", "u", True)

        events: list[dict] = []
        with mock.patch.object(U, "BrowserSession", _RestartSession), \
                mock.patch.object(U, "_ask_engine", side_effect=ask), \
                mock.patch.object(U, "resolve_redirect", return_value=""):
            results = U.check_urls(_cfg("baidu"), urls, on_event=events.append)

        self.assertEqual(len(results), 2)
        self.assertEqual([r["status"] for r in results], ["indexed", "indexed"])
        self.assertTrue(any("重启会话" in e.get("message", "") for e in events))
        self.assertGreaterEqual(_RestartSession.instances[0].starts, 2)

    def test_check_urls_stops_after_restart_limit(self) -> None:
        urls = [f"https://example.com/{i}" for i in range(5)]

        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("error", [], "Playwright connection closed", "", False)

        events: list[dict] = []
        with mock.patch.object(U, "BrowserSession", _RestartSession), \
                mock.patch.object(U, "_ask_engine", side_effect=ask), \
                mock.patch.object(U, "resolve_redirect", return_value=""):
            results = U.check_urls(_cfg("baidu"), urls, on_event=events.append)

        self.assertEqual(len(results), 5)
        self.assertTrue(all(r["status"] == "error" for r in results))
        self.assertTrue(any("无法检查" in e.get("message", "") for e in events))
        self.assertEqual(_RestartSession.instances[0].starts, 4)   # 首次 + 3 次重启


class _ShotSession:
    """假会话：capture 只落空文件并记录路径与标注重载。"""

    instances: list["_ShotSession"] = []

    def __init__(self, engine_name, cfg, emit):
        self.name = engine_name
        self.cfg = cfg
        self.emit = emit
        self.page = SimpleNamespace(url="")
        self.shots: list[tuple[str, list[dict] | None]] = []
        _ShotSession.instances.append(self)

    def start(self) -> None:
        pass

    def warm_up(self) -> None:
        pass

    def close(self) -> None:
        pass

    def capture(self, path, hits=None):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        self.shots.append((str(path), hits))
        return str(path)


class ScreenshotTests(unittest.TestCase):
    def setUp(self) -> None:
        _ShotSession.instances = []

    def test_every_result_saves_screenshot_and_indexed_is_marked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg("baidu")
            cfg.output_dir = str(Path(tmp) / "shots")
            urls = ["https://example.com/a", "https://example.com/b", "https://example.com/c"]

            def ask(sess, cfg, emit, engine_name, label, query, host):
                if query.endswith("/a"):
                    return ("ok", [_item("https://example.com/a", rank=2,
                                         hit_id="hit-a")], "", "u", True)
                if query.endswith("/b"):
                    return ("ok", [], "", "u", True)
                return ("error", [], "boom", "u", True)

            events: list[dict] = []
            with mock.patch.object(U, "BrowserSession", _ShotSession), \
                    mock.patch.object(U, "_ask_engine", side_effect=ask), \
                    mock.patch.object(U, "resolve_redirect", return_value=""):
                results = U.check_urls(cfg, urls, on_event=events.append)

            self.assertEqual([r["status"] for r in results],
                             ["indexed", "not_indexed", "error"])
            for result in results:
                path = Path(result["screenshot"])
                self.assertTrue(path.is_file(), result)
                self.assertTrue(str(path).startswith(str(Path(tmp) / "shots" / "baidu")))
            sess = _ShotSession.instances[0]
            self.assertEqual(len(sess.shots), 3)
            indexed_hits = sess.shots[0][1]
            self.assertEqual(indexed_hits, [{
                "hit_id": "hit-a", "kind": "organic", "global_rank": 2, "type": "已收录",
                "label": "已收录",
            }])
            self.assertIsNone(sess.shots[1][1])
            self.assertIsNone(sess.shots[2][1])
            self.assertTrue(results[0]["screenshot"].endswith("_indexed.png"))
            self.assertTrue(results[1]["screenshot"].endswith("_not_indexed.png"))
            self.assertTrue(results[2]["screenshot"].endswith("_error.png"))

    def test_redirect_hit_screenshot_is_marked_on_second_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg("baidu")
            cfg.output_dir = str(Path(tmp) / "shots")
            calls = {"n": 0}

            def ask(sess, cfg, emit, engine_name, label, query, host):
                calls["n"] += 1
                if calls["n"] == 1:
                    return ("ok", [], "", "u1", True)
                return ("ok", [_item("https://example.com/x", rank=3,
                                     hit_id="hit-redirect")], "", "u2", True)

            events: list[dict] = []
            with mock.patch.object(U, "BrowserSession", _ShotSession), \
                    mock.patch.object(U, "_ask_engine", side_effect=ask), \
                    mock.patch.object(U, "resolve_redirect",
                                      return_value="https://example.com/x"):
                results = U.check_urls(cfg, ["https://example.com/zh/x"], on_event=events.append)

            self.assertEqual(len(results), 1)
            row = results[0]
            self.assertEqual(row["status"], "indexed")
            self.assertIn("跳转至", row["note"])
            self.assertTrue(Path(row["screenshot"]).is_file())
            sess = _ShotSession.instances[0]
            self.assertEqual(sess.shots[0][1], [{
                "hit_id": "hit-redirect", "kind": "organic", "global_rank": 3, "type": "已收录",
                "label": "已收录",
            }])

    def test_urlindex_hit_mark_label_is_indexed_and_keyword_label_unchanged(self) -> None:
        from core.checker import BrowserSession
        sess = object.__new__(BrowserSession)
        captured: dict = {}
        def fake_eval(js, payload):
            captured["p"] = payload
            return len(payload)
        sess.page = SimpleNamespace(evaluate=fake_eval)
        n = sess.mark_hits(U._hit_marks({"hit_id": "h1", "position": 1}))
        self.assertEqual(n, 1)
        self.assertEqual(captured["p"], [{"id": "h1", "label": "已收录", "color": "#15803D"}])
        sess.mark_hits([{"hit_id": "h2", "kind": "organic", "global_rank": 3}])
        self.assertEqual(captured["p"][0]["label"], "#3 自然排名")

    def test_empty_output_dir_keeps_legacy_no_screenshot(self) -> None:
        def ask(sess, cfg, emit, engine_name, label, query, host):
            return ("ok", [], "", "u", True)

        with mock.patch.object(U, "BrowserSession", _ShotSession), \
                mock.patch.object(U, "_ask_engine", side_effect=ask), \
                mock.patch.object(U, "resolve_redirect", return_value=""):
            results = U.check_urls(_cfg("baidu"), ["https://example.com/a"])
        self.assertEqual(results[0]["screenshot"], "")
        self.assertEqual(_ShotSession.instances[0].shots, [])


if __name__ == "__main__":
    unittest.main()
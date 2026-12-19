from __future__ import annotations

import json
import re
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from core.library import KeywordLibrary, normalize_target_url
from core.proxy import normalize_proxy
from core.config import JobConfig
from core.engines import (
    ResultItem, calc_global_rank, decode_wrapped_url, get_engine, judge_hit,
)


class LibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.library = KeywordLibrary(Path(self.tmp.name) / "library.db")

    def tearDown(self) -> None:
        self.library.close()
        self.tmp.cleanup()

    def test_add_and_unique(self) -> None:
        row = self.library.add("示例品牌", "北京装修", "example.com")
        self.assertEqual(row["target_domain"], "example.com")
        with self.assertRaises(ValueError):
            self.library.add("示例品牌", "北京装修", "https://other.example")
        with self.assertRaises(ValueError):
            self.library.add("示例品牌", "北京装修 ", "https://other.example")

    def test_update_record(self) -> None:
        row = self.library.add("品牌A", "关键词A", "https://a.example")
        self.library.update_record(row["id"], "品牌B", "关键词B", "https://b.example/x")
        updated = self.library.get(row["id"])
        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertEqual(updated["brand"], "品牌B")
        self.assertEqual(updated["keyword"], "关键词B")
        self.assertEqual(updated["target_domain"], "b.example")

    def test_rename_brand_keeps_records(self) -> None:
        self.library.add("旧品牌", "词1", "https://a.example")
        self.library.add("旧品牌", "词2", "https://b.example")
        moved, merged = self.library.rename_brand("旧品牌", "新品牌")
        self.assertEqual((moved, merged), (2, 0))
        self.assertEqual({r["brand"] for r in self.library.all()}, {"新品牌"})

    def test_merge_brand_reports_conflicts(self) -> None:
        self.library.add("旧品牌", "词1", "https://old.example")
        self.library.add("旧品牌", "词2", "https://old.example/2")
        self.library.add("目标品牌", "词1", "https://target.example")
        with self.assertRaises(ValueError):
            self.library.rename_brand("旧品牌", "目标品牌")
        moved, merged = self.library.rename_brand("旧品牌", "目标品牌", merge=True)
        self.assertEqual((moved, merged), (1, 1))
        rows = [(r["brand"], r["keyword"]) for r in self.library.all()]
        self.assertIn(("目标品牌", "词1"), rows)
        self.assertIn(("目标品牌", "词2"), rows)

    def test_import_validation(self) -> None:
        parsed = self.library.parse_import_text(
            "品牌,关键词,目标URL\n示例品牌,装修,https://www.example.com\n"
        )
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["check"], "valid")

    def test_brand_url_inherited_by_one_line_import(self) -> None:
        self.library.upsert_brand("品牌A", "a.example.com")
        rows = self.library.parse_import_text(
            "品牌,关键词\n词1\n词2\n词1\n", brand="品牌A"
        )
        self.assertEqual([r["check"] for r in rows], ["valid", "valid", "duplicate"])
        self.assertEqual(rows[0]["target_url"], "https://a.example.com/")
        self.assertEqual(self.library.import_valid(rows), 2)
        records = self.library.all()
        self.assertEqual({r["target_domain"] for r in records}, {"a.example.com"})

    def test_two_column_import_uses_brand_url(self) -> None:
        self.library.upsert_brand("品牌B", "https://b.example.com")
        rows = self.library.parse_import_text("品牌B,词1\n")
        self.assertEqual(rows[0]["check"], "valid")
        self.assertEqual(rows[0]["target_url"], "https://b.example.com/")

    def test_keyword_without_brand_url_is_invalid(self) -> None:
        rows = self.library.parse_import_text("孤立词\n")
        self.assertEqual(rows[0]["check"], "invalid")
        with self.assertRaises(ValueError):
            self.library.add("未登记品牌", "词1")
        with self.assertRaises(ValueError):
            self.library.add("未登记品牌", "词1", "")

    def test_update_brand_url_syncs_inherited_keywords(self) -> None:
        self.library.upsert_brand("品牌A", "https://a.example.com")
        inherited = self.library.add("品牌A", "词1")
        self.assertEqual(inherited["target_url"], "https://a.example.com/")
        overridden = self.library.add("品牌A", "词2", "https://c.example.com")
        self.library.upsert_brand("品牌A", "https://d.example.com")
        self.assertEqual(self.library.get(inherited["id"])["target_url"], "https://d.example.com/")
        self.assertEqual(self.library.get(overridden["id"])["target_url"], "https://c.example.com/")

    def test_rename_brand_moves_brand_url(self) -> None:
        self.library.upsert_brand("旧品牌", "https://old.example.com")
        self.library.add("旧品牌", "词1")
        self.library.rename_brand("旧品牌", "新品牌")
        self.assertEqual(self.library.brand_url("新品牌"), "https://old.example.com/")
        self.assertIsNone(self.library.get_brand("旧品牌"))

    def test_rename_empty_brand(self) -> None:
        self.library.upsert_brand("空品牌", "https://empty.example.com")
        moved, merged = self.library.rename_brand("空品牌", "空品牌2")
        self.assertEqual((moved, merged), (0, 0))
        self.assertEqual(self.library.brand_url("空品牌2"), "https://empty.example.com/")


class EngineTests(unittest.TestCase):
    def test_global_rank_page1_pos1(self) -> None:
        self.assertEqual(calc_global_rank(1, 1, 10), 1)

    def test_global_rank_page2_pos2(self) -> None:
        self.assertEqual(calc_global_rank(2, 2, 10), 12)

    def test_global_rank_page3_pos5(self) -> None:
        self.assertEqual(calc_global_rank(3, 5, 10), 25)

    def test_global_rank_custom_per_page(self) -> None:
        self.assertEqual(calc_global_rank(2, 3, 20), 23)

    def test_global_rank_invalid_input(self) -> None:
        with self.assertRaises(ValueError):
            calc_global_rank(0, 1, 10)

    def test_global_rank_actual_previous_count(self) -> None:
        self.assertEqual(calc_global_rank(2, 1, 10, previous_organic=9), 10)
        self.assertEqual(calc_global_rank(2, 2, 10, previous_organic=9), 11)
        with self.assertRaises(ValueError):
            calc_global_rank(2, 1, 10, previous_organic=-1)

    def test_google_display_fallback_records_visible_domain(self) -> None:
        item = ResultItem(
            rank=1,
            title="示例品牌",
            href="https://www.google.com.hk/goto?url=encrypted",
            display="www.example.com",
        )
        matched, url = judge_hit(item, "example.com", "google")
        self.assertTrue(matched)
        self.assertEqual(url, "https://www.example.com")

    def test_toutiao_nested_jump_is_unwrapped(self) -> None:
        href = (
            "https://sou.toutiao.com/search/jump?url=https%3A%2F%2Fsou.toutiao.com"
            "%2Fsearch%2Fjump%3Furl%3Dhttp%253A%252F%252Fwww.example.com%252F"
            "%26aid%3D4916%26jtoken%3D&aid=4916&jtoken="
        )
        self.assertEqual(
            decode_wrapped_url(href, "toutiao"),
            "http://www.example.com/",
        )
        item = ResultItem(rank=1, title="示例品牌", href=href, display="示例品牌")
        matched, url = judge_hit(item, "example.com", "toutiao")
        self.assertTrue(matched)
        self.assertEqual(url, "http://www.example.com/")

    def test_toutiao_mobile_zlink_jump_is_unwrapped(self) -> None:
        from urllib.parse import urlencode

        inner = "https://article.zlink.toutiao.com/J4dQM?" + urlencode(
            {"h5_url": "https://www.example.com/path?a=1"}
        )
        href = "https://sou.toutiao.com/search/jump?" + urlencode(
            {"aid": "1455", "url": inner}
        )
        self.assertEqual(
            decode_wrapped_url(href, "toutiao"),
            "https://www.example.com/path?a=1",
        )
        item = ResultItem(rank=1, title="示例品牌", href=href, display="")
        matched, url = judge_hit(item, "example.com", "toutiao")
        self.assertTrue(matched)
        self.assertEqual(url, "https://www.example.com/path?a=1")

    def test_toutiao_engine_is_registered(self) -> None:
        engine = get_engine("toutiao")
        self.assertEqual(engine.name, "toutiao")
        self.assertIn("so.toutiao.com", engine.build_url("示例品牌", 1, 10))

    def test_mobile_engine_selectors_and_builders(self) -> None:
        from core import engines

        bao = engines.get_engine("baidu")
        self.assertIs(bao.extract_js(True), engines.BAIDU_MOBILE_JS)
        self.assertIn("smartapps", engines.BAIDU_MOBILE_JS)
        self.assertIn("video/page", engines.BAIDU_MOBILE_JS)
        google = engines.get_engine("google")
        self.assertIs(google.extract_js(True), engines.GOOGLE_MOBILE_JS)
        tj = engines.get_engine("toutiao")
        self.assertIs(tj.extract_js(True), engines.TOUTIAO_MOBILE_JS)
        self.assertIn("natural-card", engines.TOUTIAO_MOBILE_JS)
        self.assertIn("zlink.toutiao.com", engines.TOUTIAO_MOBILE_JS)
        self.assertIn(".suggest-div", bao.suggest_selectors_for(True))
        self.assertIn(".sug", bao.mobile_suggest_items)
        self.assertTrue(any("middle-panel_" in s for s in tj.suggest_selectors_for(True)))
        self.assertTrue(any("associate-item_" in s for s in tj.mobile_suggest_items))
        self.assertEqual(tj.wait_selector_for(True), ".result-content")
        self.assertEqual(tj.home_url_for(True), "https://m.toutiao.com/")
        page1 = tj.build_url("吉利汽车", 1, 10, mobile=True)
        self.assertIn("dvpf=wap", page1)
        self.assertNotIn("start_index=", page1)
        page2 = tj.build_url("吉利汽车", 2, 10, mobile=True)
        self.assertIn("start_index=10", page2)
        self.assertIn("offset=10", page2)
        bing = engines.get_engine("bing")
        bing_url = bing.build_url("测试", 2, 10, mobile=True)
        self.assertIn("first=11", bing_url)
        self.assertNotIn("count=", bing_url)


class ProxyTests(unittest.TestCase):
    def test_normalize_proxy(self) -> None:
        self.assertEqual(normalize_proxy("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(normalize_proxy("http://127.0.0.1:7890/"), "http://127.0.0.1:7890")
        with self.assertRaises(ValueError):
            normalize_proxy("socks5://127.0.0.1:1080")
        with self.assertRaises(ValueError):
            normalize_proxy("")

    def test_normalize_target_url(self) -> None:
        self.assertEqual(normalize_target_url("example.com"), "https://example.com/")
        with self.assertRaises(ValueError):
            normalize_target_url("ftp://example.com")


class ConfigTests(unittest.TestCase):
    def test_device_default_and_override(self) -> None:
        self.assertEqual(JobConfig().device, "desktop")
        self.assertEqual(JobConfig.from_dict({}).device, "desktop")
        self.assertEqual(JobConfig.from_dict({"device": " MOBILE "}).device, "mobile")
        self.assertEqual(JobConfig.from_dict({"device": "tablet"}).device, "desktop")

    def test_captcha_retry_defaults(self) -> None:
        cfg = JobConfig.from_dict({})
        self.assertEqual(cfg.captcha_retry, 3)
        self.assertEqual(cfg.captcha_retry_delay, 5.0)

    def test_captcha_retry_from_dict(self) -> None:
        cfg = JobConfig.from_dict({"captcha_retry": 0, "captcha_retry_delay": 8})
        self.assertEqual(cfg.captcha_retry, 0)
        self.assertEqual(cfg.captcha_retry_delay, 8.0)

    def test_humanize_defaults_and_override(self) -> None:
        cfg = JobConfig.from_dict({})
        self.assertTrue(cfg.humanize)
        self.assertEqual(cfg.warmup_urls, [])
        cfg = JobConfig.from_dict({"humanize": False,
                                   "warmup_urls": ["https://example.com/", "bad-value", " "]})
        self.assertFalse(cfg.humanize)
        self.assertEqual(cfg.warmup_urls, ["https://example.com/"])

    def test_every_engine_has_homepage_and_search_box(self) -> None:
        from core.engines import ENGINES
        for name, engine in ENGINES.items():
            self.assertTrue(engine.home_url.startswith("https://"), name)
            self.assertTrue(engine.search_inputs, name)
            self.assertTrue(engine.wait_selector, name)


class ReportTests(unittest.TestCase):
    def test_global_rank_columns_are_written(self) -> None:
        from core.report import HIT_COLS, SUMMARY_COLS, write_reports

        self.assertIn("页内位次", HIT_COLS)
        self.assertIn("全局排名", HIT_COLS)
        self.assertIn("自然首现全局位", SUMMARY_COLS)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            summary = [{
                "时间": "2026-01-01", "品牌": "品牌", "关键词": "词",
                "目标URL": "https://example.com", "搜索引擎": "百度", "是否命中": "是",
                "自然首现页": 2, "自然首现页内位": 2, "自然首现全局位": 12,
            }]
            hit = [{
                "时间": "2026-01-01", "品牌": "品牌", "关键词": "词",
                "目标URL": "https://example.com", "搜索引擎": "百度", "页码": 2,
                "页内位次": 2, "全局排名": 12, "类型": "自然结果",
                "标题": "标题", "URL": "https://example.com", "截图": "",
            }]
            write_reports(out, summary, [], hit, {"目标域名": "example.com"})
            text = (out / "查询汇总.csv").read_text(encoding="utf-8-sig")
            self.assertIn("自然首现全局位", text)
            hit_text = (out / "命中明细.csv").read_text(encoding="utf-8-sig")
            self.assertIn("页内位次", hit_text)
            self.assertIn("全局排名", hit_text)

    def test_hit_screenshots_are_embedded(self) -> None:
        from PIL import Image
        from openpyxl import load_workbook
        from core.report import write_reports

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            shot = out / "shot.png"
            Image.new("RGB", (800, 1200), "white").save(shot)
            hit = [{
                "时间": "2026-01-01", "品牌": "品牌", "关键词": "词",
                "目标URL": "https://example.com", "搜索引擎": "百度", "页码": 1,
                "页内位次": 1, "全局排名": 1, "类型": "自然结果",
                "标题": "标题", "URL": "https://example.com", "截图": str(shot),
            }]
            write_reports(out, [], [], hit, {"目标域名": "example.com"})
            report = out / "收录查询报告.xlsx"
            ws = load_workbook(report)["命中明细"]
            self.assertEqual(len(ws._images), 1)
            self.assertIsNone(ws.cell(row=4, column=12).value)
            self.assertGreater(ws.row_dimensions[4].height, 58)
            with zipfile.ZipFile(report) as zf:
                drawing = zf.read("xl/drawings/drawing1.xml").decode("utf-8")
                ext = re.search(r'<ext cx="(\d+)" cy="(\d+)"', drawing)
                self.assertIsNotNone(ext)
                self.assertLessEqual(int(ext.group(1)) / 9525, 160.5)
                self.assertLessEqual(int(ext.group(2)) / 9525, 300.5)
                media = [n for n in zf.namelist() if n.startswith("xl/media/")]
                self.assertEqual(len(media), 1)
                with Image.open(BytesIO(zf.read(media[0]))) as embedded:
                    self.assertEqual(embedded.size, (800, 1200))

    def test_summary_meta_is_one_row(self) -> None:
        from openpyxl import load_workbook
        from core.report import write_reports

        meta = {"目标域名": "example.com", "品牌": "吉醒", "开始时间": "2026-01-01 10:00:00",
                "结束时间": "2026-01-01 10:00:05", "关键词数": 1, "引擎数": 1, "翻页上限": 2,
                "任务数": 1, "命中任务数": 1, "命中记录数": 1, "检查页数": 1}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_reports(out, [], [], [], meta)
            ws = load_workbook(out / "收录查询报告.xlsx")["汇总"]
            labels = [c.value for c in ws[2]][:11]
            values = [c.value for c in ws[3]][:11]
            self.assertEqual(labels, ["目标域名", "品牌", "开始时间", "结束时间", "关键词数", "引擎数",
                                      "翻页上限", "任务数", "命中任务数", "命中记录数", "检查页数"])
            self.assertEqual(values[0], "example.com")
            self.assertEqual(values[1], "吉醒")
            self.assertEqual(values[6], 2)
            self.assertEqual(values[10], 1)
            # 参数区只占 2、3 两行，表头从第 5 行开始
            self.assertIsNone(ws.cell(row=4, column=1).value)
            self.assertEqual(ws.cell(row=5, column=1).value, "时间")


class BrowserEnvTests(unittest.TestCase):
    def test_init_script_keeps_native_fingerprint(self) -> None:
        from core import checker

        script = checker._init_script()
        self.assertIn("navigator.webdriver", script)
        self.assertNotIn("plugins", script)
        self.assertNotIn("languages", script)
        self.assertNotIn("window.chrome", script)

    def test_mobile_init_script_overrides_platform(self) -> None:
        from core import checker

        desktop = checker._init_script()
        mobile = checker._init_script(True)
        self.assertNotIn("Linux armv8l", desktop)
        self.assertIn("Linux armv8l", mobile)
        self.assertIn("navigator.webdriver", mobile)
        self.assertNotIn("plugins", mobile)


class ProxyGeoTests(unittest.TestCase):
    def setUp(self) -> None:
        from core import proxy

        proxy._GEO_CACHE.clear()

    def tearDown(self) -> None:
        from core import proxy

        proxy._GEO_CACHE.clear()

    @staticmethod
    def _fake_opener(payload):
        from unittest import mock
        body = json.dumps(payload).encode("utf-8")

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return body

        opener = mock.MagicMock()
        opener.open.return_value = _Resp()
        return opener

    def test_lookup_parses_and_caches(self) -> None:
        from unittest import mock
        from core import proxy

        payload = {
            "status": "success", "country": "Hong Kong", "countryCode": "HK",
            "regionName": "Kowloon", "city": "Hong Kong",
            "timezone": "Asia/Hong_Kong", "query": "203.0.113.9",
        }
        opener = self._fake_opener(payload)
        with mock.patch.object(proxy.urllib.request, "build_opener", return_value=opener):
            first = proxy.lookup_exit_location("http://127.0.0.1:17897")
            second = proxy.lookup_exit_location("http://127.0.0.1:17897")
        self.assertEqual(first["timezone"], "Asia/Hong_Kong")
        self.assertEqual(first["country_code"], "HK")
        self.assertEqual(second, first)
        self.assertEqual(opener.open.call_count, 1)

    def test_lookup_failure_and_bad_timezone_fallback_empty(self) -> None:
        from unittest import mock
        from core import proxy

        opener = mock.MagicMock()
        opener.open.side_effect = OSError("blocked")
        with mock.patch.object(proxy.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(proxy.lookup_exit_location("http://127.0.0.1:17898"), {})

        payload = {
            "status": "success", "country": "X", "countryCode": "XX",
            "city": "Y", "timezone": "../../etc/passwd", "query": "203.0.113.10",
        }
        opener2 = self._fake_opener(payload)
        with mock.patch.object(proxy.urllib.request, "build_opener", return_value=opener2):
            self.assertEqual(proxy.lookup_exit_location("http://127.0.0.1:17899"), {})
        self.assertEqual(proxy.lookup_exit_location(""), {})

    def test_browser_session_aligns_timezone_screen_and_init_script(self) -> None:
        from unittest import mock
        from core import checker
        from core.browser import BrowserChoice

        events = []
        cfg = JobConfig()
        cfg.engines["google"]["proxy"] = "http://127.0.0.1:7897"
        cfg.headless = False
        ctx = mock.MagicMock()
        ctx.pages = []
        page = mock.MagicMock()
        ctx.new_page.return_value = page
        browser = mock.MagicMock()
        browser.launch_persistent_context.return_value = ctx
        pw = mock.MagicMock()
        pw.chromium = browser
        sync_pw = mock.MagicMock()
        sync_pw.start.return_value = pw
        choice = BrowserChoice("chrome", Path("C:/fake/chrome.exe"), "chrome",
                               "159.0.0.0", "chrome")
        geo = {"timezone": "Asia/Hong_Kong", "country": "Hong Kong",
               "country_code": "HK", "city": "Hong Kong"}
        root = Path(__file__).resolve().parent.parent / ".tmp"
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            with mock.patch("playwright.sync_api.sync_playwright", return_value=sync_pw), \
                 mock.patch.object(checker, "select_browser", return_value=choice), \
                 mock.patch.object(checker, "lookup_exit_location", return_value=geo), \
                 mock.patch.object(checker, "_screen_size", return_value=(1920, 1080)), \
                 mock.patch.object(checker, "data_dir", return_value=Path(tmp)):
                sess = checker.BrowserSession("google", cfg, events.append)
                sess.start()
        opts = browser.launch_persistent_context.call_args.kwargs
        self.assertEqual(opts["timezone_id"], "Asia/Hong_Kong")
        self.assertEqual(opts["locale"], "zh-CN")
        self.assertEqual(opts["screen"], {"width": 1920, "height": 1080})
        self.assertEqual(opts["viewport"], {"width": 1440, "height": 900})
        self.assertNotIn("extra_http_headers", opts)
        self.assertIn("--force-webrtc-ip-handling-policy=default_public_interface_only",
                      opts["args"])
        script = ctx.add_init_script.call_args.args[0]
        self.assertNotIn("plugins", script)
        self.assertTrue(any("代理出口" in e.get("message", "") and
                            "Asia/Hong_Kong" in e.get("message", "") for e in events))

    def test_browser_session_mobile_emulation_options(self) -> None:
        from unittest import mock
        from core import checker
        from core.browser import BrowserChoice

        events = []
        cfg = JobConfig()
        cfg.device = "mobile"
        cfg.headless = False
        ctx = mock.MagicMock()
        ctx.pages = []
        page = mock.MagicMock()
        ctx.new_page.return_value = page
        browser = mock.MagicMock()
        browser.launch_persistent_context.return_value = ctx
        pw = mock.MagicMock()
        pw.devices = {}
        pw.chromium = browser
        sync_pw = mock.MagicMock()
        sync_pw.start.return_value = pw
        choice = BrowserChoice("chrome", Path("C:/fake/chrome.exe"), "chrome",
                               "159.0.0.0", "chrome")
        root = Path(__file__).resolve().parent.parent / ".tmp"
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            with mock.patch("playwright.sync_api.sync_playwright", return_value=sync_pw), \
                 mock.patch.object(checker, "select_browser", return_value=choice), \
                 mock.patch.object(checker, "_screen_size", return_value=(1920, 1080)), \
                 mock.patch.object(checker, "data_dir", return_value=Path(tmp)):
                sess = checker.BrowserSession("baidu", cfg, events.append)
                sess.start()
        opts = browser.launch_persistent_context.call_args.kwargs
        self.assertTrue(opts["is_mobile"])
        self.assertTrue(opts["has_touch"])
        self.assertEqual(opts["device_scale_factor"], 2.625)
        self.assertEqual(opts["viewport"], {"width": 412, "height": 839})
        self.assertEqual(opts["screen"], {"width": 412, "height": 915})
        self.assertIn("Android 14; Pixel 7", opts["user_agent"])
        self.assertIn("Mobile Safari", opts["user_agent"])
        self.assertTrue(str(opts["user_data_dir"]).endswith("baidu_mobile"))
        self.assertTrue(any("移动端模式" in e.get("message", "") and
                            "Pixel 7" in e.get("message", "") for e in events))


class _FakeAnchor:
    def __init__(self, href: str, page, index: int, hidden: bool = False) -> None:
        self.href = href
        self.page = page
        self.index = index
        self.hidden = hidden
        self.clicked = False

    def get_attribute(self, name: str):
        return self.href if name == "href" else None

    def bounding_box(self):
        if self.hidden:
            return {"width": 0, "height": 0}
        return {"x": 10, "y": 10, "width": 64, "height": 24}

    def click(self, timeout=None):
        self.clicked = True
        self.page.url = "https://so.toutiao.com/search?" + self.href.split("?", 1)[1]
        self.page.clicked.append(self.index)


class _FakeToutiaoPage:
    def __init__(self) -> None:
        self.url = "https://so.toutiao.com/search?keyword=x&dvpf=wap"
        self.clicked: list[int] = []
        self.anchors = [
            _FakeAnchor("/search?keyword=x&start_index=10&offset=10", self, 0),
            _FakeAnchor("/search?keyword=x&start_index=20&offset=20", self, 1, hidden=True),
        ]
        self.waits: list[int] = []

    def query_selector_all(self, selector: str):
        return self.anchors

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)


class MobileToutiaoPaginationTests(unittest.TestCase):
    def test_mobile_next_page_clicks_matching_start_index(self) -> None:
        from core import checker

        cfg = JobConfig()
        cfg.device = "mobile"
        cfg.wait_timeout = 1
        sess = checker.BrowserSession("toutiao", cfg, lambda ev: None)
        page = _FakeToutiaoPage()
        sess.page = page
        self.assertTrue(sess._toutiao_next_page(2, 10))
        self.assertEqual(page.clicked, [0])
        self.assertIn("start_index=10", page.url)
        self.assertTrue(page.anchors[0].clicked)
        self.assertFalse(page.anchors[1].clicked)

    def test_mobile_reopen_page_replays_from_page_one(self) -> None:
        from core import checker

        cfg = JobConfig()
        cfg.device = "mobile"
        cfg.wait_timeout = 1
        sess = checker.BrowserSession("toutiao", cfg, lambda ev: None)
        calls: list[int] = []
        sess.navigate_search = lambda kw, p, per, target="": (calls.append(p), "u")[1]
        self.assertEqual(sess.reopen_page("x", 3, 10), "u")
        self.assertEqual(calls, [1, 2, 3])


class _FakeBaiduAnchor:
    def __init__(self, href: str, cls: str = "new-nextpage-only") -> None:
        self.href = href
        self.cls = cls

    def get_attribute(self, name: str):
        if name == "href":
            return self.href
        if name == "class":
            return self.cls
        return None


class _FakeBaiduPage:
    def __init__(self) -> None:
        self.url = "https://www.baidu.com/s?wd=x&pn=0"
        self.next_href = (
            "https://m.baidu.com/from=844b/s?pn=10&word=x"
            "&rsv_pq=1&rsv_t=abc"
        )
        self.anchors = [
            _FakeBaiduAnchor(self.next_href),
            _FakeBaiduAnchor("https://m.baidu.com/from=844b/s?pn=0&word=x", ""),
        ]
        self.goto_urls: list[str] = []
        self.waits: list[int] = []

    def query_selector_all(self, selector: str):
        return self.anchors

    def goto(self, url: str, wait_until=None, timeout=None):
        self.goto_urls.append(url)
        self.url = url

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)


class MobileBaiduPaginationTests(unittest.TestCase):
    def test_mobile_next_page_uses_generated_pn_link(self) -> None:
        from core import checker

        cfg = JobConfig()
        cfg.device = "mobile"
        cfg.wait_timeout = 1
        sess = checker.BrowserSession("baidu", cfg, lambda ev: None)
        page = _FakeBaiduPage()
        sess.page = page
        got = sess.navigate_search("x", 2, 10)
        self.assertEqual(got, page.next_href)
        self.assertEqual(page.goto_urls, [page.next_href])
        self.assertTrue(any("700" in str(ms) for ms in page.waits) or page.waits)

    def test_mobile_next_page_returns_false_without_matching_link(self) -> None:
        from core import checker

        cfg = JobConfig()
        cfg.device = "mobile"
        cfg.wait_timeout = 1
        sess = checker.BrowserSession("baidu", cfg, lambda ev: None)
        page = _FakeBaiduPage()
        page.anchors = [_FakeBaiduAnchor("https://m.baidu.com/s?pn=0&word=x", "")]
        sess.page = page
        self.assertFalse(sess._baidu_mobile_next_page(2, 10))
        self.assertEqual(page.goto_urls, [])


if __name__ == "__main__":
    unittest.main()

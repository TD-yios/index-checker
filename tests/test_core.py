from __future__ import annotations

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

    def test_toutiao_engine_is_registered(self) -> None:
        engine = get_engine("toutiao")
        self.assertEqual(engine.name, "toutiao")
        self.assertIn("so.toutiao.com", engine.build_url("示例品牌", 1, 10))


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


if __name__ == "__main__":
    unittest.main()

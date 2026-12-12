# -*- coding: utf-8 -*-
# 下拉词 / 相关搜索截图开关的回归测试。
import unittest

from core.config import JobConfig
from core.engines import ENGINES, RELATED_LABELS
from core.report import DETAIL_COLS


class ScreenshotSwitchesTest(unittest.TestCase):
    def test_defaults_off(self):
        cfg = JobConfig()
        self.assertFalse(cfg.screenshot_suggest)
        self.assertFalse(cfg.screenshot_related)

    def test_from_dict_reads_switches(self):
        cfg = JobConfig.from_dict({"screenshot_suggest": True, "screenshot_related": True})
        self.assertTrue(cfg.screenshot_suggest)
        self.assertTrue(cfg.screenshot_related)

    def test_every_engine_has_suggest_selectors(self):
        for name, engine in ENGINES.items():
            self.assertTrue(engine.suggest_selectors, name)
            self.assertTrue(engine.suggest_items, name)

    def test_related_labels_cover_engines(self):
        for label in ("相关搜索", "大家还在搜", "用户还搜索了", "Related searches"):
            self.assertIn(label, RELATED_LABELS)

    def test_detail_report_has_new_columns(self):
        for col in ("下拉词", "下拉词截图", "相关搜索截图"):
            self.assertIn(col, DETAIL_COLS)


if __name__ == "__main__":
    unittest.main()

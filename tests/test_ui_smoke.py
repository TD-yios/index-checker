from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@unittest.skipUnless(os.environ.get("IC_UI_SMOKE") == "1", "set IC_UI_SMOKE=1 to run UI smoke")
class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["LOCALAPPDATA"] = cls.tmp.name
        os.environ["APPDATA"] = cls.tmp.name
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_main_window_and_dialogs(self) -> None:
        from app import MainWindow
        from ui_submit import AccountDialog
        from ui_dialogs import (
            AboutDialog, BrandDialog, BrandRenameDialog, ImportDialog, KeywordDialog,
            QueryConfigDialog,
        )
        from ui_shared import APP_VERSION

        window = MainWindow()
        self.assertIn(f"v{APP_VERSION}", window.windowTitle())
        self.assertTrue(window.logger.path.name.startswith("run_"))

        about = AboutDialog(window)
        self.assertLessEqual(about.sizeHint().width(), 620)
        query = QueryConfigDialog(window.query_settings, 2, 1, window)
        self.assertEqual(set(query.proxy_buttons), {"baidu", "google", "bing", "toutiao"})
        self.assertLessEqual(query.sizeHint().height(), 640)
        self.assertEqual(query.outdir_edit.toolTip(), query.outdir_edit.text())
        self.assertEqual(query.engine_checks["baidu"].objectName(), "EngineCheck")
        self.assertEqual(window.query_page.results.columnCount(), 11)
        self.assertIn("submit", window.nav_buttons)
        self.assertIn("history", window.nav_buttons)
        self.assertEqual(window.history_page.run_table.columnCount(), 5)
        self.assertEqual(window.history_page.result_table.columnCount(), 7)
        run_id = window.library.start_query_run(
            1, 1, 1, str(Path(self.tmp.name) / "query-out"), ["baidu"]
        )
        window.library.record_query_result(run_id, {
            "brand": "测试品牌", "keyword": "词1", "engine": "baidu",
            "engine_label": "百度", "target_url": "https://www.example.com/",
            "status": "hit", "summary": "自然 #3", "hit_count": 1,
            "natural_global_rank": 3,
        })
        window.library.finish_query_run(run_id, "completed")
        window.history_page.refresh()
        self.assertEqual(window.history_page.run_table.rowCount(), 1)
        self.assertEqual(window.history_page.result_table.rowCount(), 1)
        self.assertEqual(window.history_page.result_table.item(0, 5).text(), "首次命中")
        self.assertEqual(window.submit_page.account_table.columnCount(), 7)
        self.assertEqual(window.submit_page.batch_btn.text(), "批量导入 CK")
        self.assertIn("CK 自动切换", window.submit_page.auto_switch_check.text())
        account_dlg = AccountDialog(window.submit_page.store, parent=window)
        self.assertEqual(account_dlg.engine_combo.count(), 4)
        self.assertFalse(account_dlg.key_location_edit.isVisible())
        self.assertEqual(account_dlg.import_ck_btn.text(), "导入 CK")
        self.assertIsNotNone(account_dlg.import_ck_btn.menu())
        account_dlg.engine_combo.setCurrentIndex(
            account_dlg.engine_combo.findData("baidu_ck")
        )
        self.assertTrue(account_dlg.import_ck_btn.isVisibleTo(account_dlg))
        account_dlg.engine_combo.setCurrentIndex(
            account_dlg.engine_combo.findData("bing")
        )
        self.assertFalse(account_dlg.import_ck_btn.isVisibleTo(account_dlg))
        self.assertFalse(query.values()["screenshot_suggest"])
        library = window.pages["library"]
        self.assertEqual(library.table.columnCount(), 5)
        self.assertEqual(library.table.horizontalHeaderItem(3).text(), "命中分布")
        self.assertEqual(query.captcha_spin.value(), 3)
        self.assertEqual(query.values()["captcha_retry"], 3)
        self.assertTrue(query.humanize.isChecked())
        self.assertTrue(query.values()["humanize"])
        self.assertTrue(query.warmup_edit.isEnabled())
        self.assertEqual(query.values()["warmup"], "")
        query.warmup_edit.setText("https://www.example.com/，https://www.example.org/")
        self.assertIn("https://www.example.org/", query.values()["warmup"])

        # 先建品牌（品牌持有 URL）
        brand_dlg = BrandDialog(window.library, parent=window)
        brand_dlg.name_edit.setText("测试品牌")
        brand_dlg.url_edit.setText("https://www.example.com")
        brand_dlg._save()
        self.assertEqual(window.library.brand_url("测试品牌"), "https://www.example.com/")
        self.assertEqual(window.library.brands()[0]["keyword_count"], 0)

        # 品牌里一行一个关键词，URL 自动继承品牌
        imp = ImportDialog(window.library, window, brand="测试品牌")
        imp.text_edit.setPlainText("词1\n词2")
        imp._validate()
        self.assertEqual([x["check"] for x in imp.parsed], ["valid", "valid"])
        self.assertEqual(window.library.import_valid(imp.parsed), 2)
        self.assertEqual(
            {r["target_domain"] for r in window.library.all()}, {"example.com"}
        )

        # 新增关键词时，选品牌自动带出 URL
        kw = KeywordDialog(window.library, parent=window)
        self.assertEqual(kw.brand_edit.currentText(), "测试品牌")
        self.assertEqual(kw.url_edit.text(), "https://www.example.com/")

        brand = BrandRenameDialog(window.library, "测试品牌", 2, window)
        self.assertIsNotNone(brand.new_edit)

        # 查询页收到 page 事件后，统计条与结果表必须同步刷新
        page = window.query_page
        page.reset_run(2, 1, 1, ["baidu"], str(Path(self.tmp.name) / "out"))
        self.assertEqual(page.hit_summary.text(), "命中 0 · 任务 0 · 页面 0")
        page.handle_event({
            "type": "page", "brand": "测试品牌", "keyword": "词1",
            "target_url": "https://www.example.com/", "engine": "baidu",
            "engine_label": "百度", "page": 1, "status": "ok",
            "screenshot": "",
            "hits": [{"rank": 1, "global_rank": 1, "kind": "organic",
                      "type": "自然结果", "url": "https://www.example.com/"}],
        })
        self.assertEqual(page.hit_summary.text(), "命中 1 · 命中任务 1 · 页面 1")
        self.assertEqual(page.results.rowCount(), 1)
        self.assertEqual(page.class_table.rowCount(), 1)

        window.library.close()
        window.close()

    def test_theme_switch(self) -> None:
        from PySide6.QtCore import QSettings

        import ui_theme
        from app import MainWindow

        window = MainWindow()
        window.settings = QSettings(str(Path(self.tmp.name) / "theme.ini"), QSettings.IniFormat)
        try:
            window.set_theme_mode("dark")
            self.assertEqual(ui_theme.current_theme(), "dark")
            sheet = self.app.styleSheet()
            self.assertIn(ui_theme.BG, sheet)
            self.assertIn("QLabel#DotPending", sheet)
            self.assertTrue(window.theme_buttons["dark"].isChecked())
            self.assertFalse(window.theme_buttons["light"].isChecked())
            self.assertEqual(str(window.settings.value("ui/theme")), "dark")
            # 已经 import 过旧值的模块也要跟着换色
            import ui_library
            self.assertEqual(ui_library.TEXT_SUB, ui_theme.TEXT_SUB)

            window.set_theme_mode("light")
            self.assertEqual(ui_theme.current_theme(), "light")
            self.assertIn(ui_theme.BG, self.app.styleSheet())
            self.assertTrue(window.theme_buttons["light"].isChecked())
            self.assertEqual(str(window.settings.value("ui/theme")), "light")
        finally:
            ui_theme.set_theme("light")
            self.app.setStyleSheet(ui_theme.STYLE)
            window.library.close()
            window.close()


if __name__ == "__main__":
    unittest.main()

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
        from PySide6.QtCore import Qt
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
        self.assertEqual(query.device_combo.count(), 2)
        self.assertEqual(query.device_combo.itemData(0), "desktop")
        self.assertEqual(query.device_combo.itemData(1), "mobile")
        self.assertEqual(query.values()["device"], "desktop")
        query.device_combo.setCurrentIndex(1)
        self.assertEqual(query.values()["device"], "mobile")
        query.device_combo.setCurrentIndex(0)
        self.assertEqual(query.outdir_edit.toolTip(), query.outdir_edit.text())
        self.assertEqual(query.engine_checks["baidu"].objectName(), "EngineCheck")
        self.assertEqual(window.query_page.results.columnCount(), 11)
        self.assertIn("submit", window.nav_buttons)
        self.assertIn("history", window.nav_buttons)
        self.assertIn("urlindex", window.nav_buttons)
        self.assertEqual(window.urlindex_page.table.columnCount(), 9)
        self.assertEqual(window.urlindex_page.google_proxy_edit.text(), str((window.query_settings.get("proxies") or {}).get("google") or ""))
        self.assertTrue(hasattr(window.urlindex_page, "google_proxy_test_btn"))
        self.assertTrue(hasattr(window.urlindex_page, "google_proxy_status"))
        saved_proxy = window.urlindex_page.google_proxy_edit.text()
        window.urlindex_page.google_proxy_edit.setText("")
        window.urlindex_page._test_google_proxy()
        self.assertEqual(window.urlindex_page.google_proxy_status.property("state"), "error")
        window.urlindex_page.google_proxy_edit.setText(saved_proxy)
        self.assertTrue(hasattr(window.urlindex_page, "retry_btn"))
        self.assertFalse(window.urlindex_page.retry_btn.isEnabled())
        self.assertTrue(hasattr(window.urlindex_page, "report_btn"))
        self.assertEqual(window.urlindex_page.report_btn.text(), "导出报告")
        self.assertEqual(window.side_run.text(), "当前没有查询")
        window.set_side_task("urlindex", "URL 收录查询中 · 0/3")
        self.assertEqual(window.side_run.text(), "URL 收录查询中 · 0/3")
        window.set_side_task("query", "查询中 · 2 个关键词")
        self.assertEqual(window.side_run.text(), "URL 收录查询中 · 0/3；查询中 · 2 个关键词")
        window.set_side_task("query", "")
        self.assertEqual(window.side_run.text(), "URL 收录查询中 · 0/3")
        window.set_side_task("urlindex", "")
        self.assertEqual(window.side_run.text(), "当前没有查询")
        self.assertEqual(window.urlindex_page.device_combo.count(), 3)
        self.assertEqual(window.urlindex_page.device_combo.itemData(2), "both")
        window.urlindex_page.device_combo.setCurrentIndex(1)
        self.assertEqual(window.query_settings.get("device"), "mobile")
        url_cfg = window.urlindex_page._build_config(["baidu", "google"])
        self.assertEqual(url_cfg.enabled_engines(), ["baidu", "google"])
        self.assertEqual(url_cfg.device, "mobile")
        self.assertEqual(url_cfg.max_pages, 1)
        self.assertEqual(url_cfg.results_per_page, 10)
        self.assertTrue(url_cfg.screenshot_on_hit)
        self.assertTrue(url_cfg.screenshot_all_pages)
        self.assertIn("URL收录查询", url_cfg.output_dir)
        query_mobile = QueryConfigDialog(window.query_settings, 2, 1, window)
        self.assertEqual(query_mobile.device_combo.currentData(), "mobile")
        window.urlindex_page.device_combo.setCurrentIndex(2)
        self.assertEqual(window.urlindex_page._selected_devices(), ["desktop", "mobile"])
        self.assertEqual(window.query_settings.get("device"), "mobile")
        window.urlindex_page.device_combo.setCurrentIndex(0)
        shot_path = Path(self.tmp.name) / "urlindex-shot.png"
        shot_path.write_bytes(b"png")
        window.urlindex_page._render_row({
            "url": "https://example.com/a", "engine": "baidu", "engine_label": "百度",
            "device": "desktop", "device_label": "桌面端",
            "status": "indexed", "position": 1, "title": "标题", "hit_url": "",
            "note": "", "query": "", "search_url": "", "checked_at": "2026-12-18 12:00:00",
            "screenshot": str(shot_path),
        })
        shot_cell = window.urlindex_page.table.item(0, 6)
        self.assertEqual(shot_cell.text(), "查看")
        self.assertEqual(shot_cell.data(Qt.UserRole), str(shot_path))
        self.assertEqual(window.urlindex_page.table.horizontalHeaderItem(6).text(), "截图")
        self.assertEqual(window.urlindex_page.table.item(0, 2).text(), "桌面端")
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

    def test_audit_page_mainline(self) -> None:
        from app import MainWindow
        from ui_audit import AuditSettingsDialog

        from PySide6.QtCore import QSettings

        window = MainWindow()
        try:
            page = window.audit_page
            page._settings = QSettings(str(Path(self.tmp.name) / "audit.ini"), QSettings.IniFormat)
            self.assertEqual(
                [page.result_tabs.tabText(i) for i in range(page.result_tabs.count())],
                ["② 优先修复", "问题与页面", "历史趋势"],
            )
            self.assertEqual(page.mode_combo.count(), 3)
            self.assertEqual(
                [page.mode_combo.itemData(i) for i in range(page.mode_combo.count())],
                ["spider", "list", "sitemap"],
            )
            page.mode_combo.setCurrentIndex(page.mode_combo.findData("list"))
            self.assertEqual(page.values["source"], "list")
            self.assertEqual(page.step_label.text(), "① 网址列表")
            self.assertFalse(page.site.isVisibleTo(page))
            self.assertTrue(page.source_edit.isVisibleTo(page))
            self.assertTrue(page.browse_btn.isVisibleTo(page))
            page.mode_combo.setCurrentIndex(page.mode_combo.findData("sitemap"))
            self.assertEqual(page.step_label.text(), "① Sitemap")
            self.assertIn("sitemap", page.source_edit.placeholderText())
            page._save_settings({**page.values, "source": "spider", "source_path": ""})
            self.assertEqual(page._mode(), "spider")
            self.assertTrue(page.site.isVisibleTo(page))
            self.assertEqual(page.fix_sev_filter.currentData(), "hm")
            self.assertEqual(page.kind_sev_filter.currentData(), "hm")
            self.assertIsNotNone(page.tools_btn.menu())
            submenus = [a.menu() for a in page.tools_btn.menu().actions() if a.menu() is not None]
            self.assertEqual(len(submenus), 5)
            self.assertEqual(len(page._export_actions), 4)
            self.assertEqual(len(page._tool_actions_data), 23)

            dlg = AuditSettingsDialog(page.values, window)
            self.assertEqual(
                [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())],
                ["① 抓取范围", "② 渲染与网络", "③ 登录与报告"],
            )
            dlg._apply_preset("quick")
            self.assertEqual(dlg.max_urls.value(), 500)
            self.assertEqual(dlg.max_depth.value(), 5)
            self.assertEqual(dlg.workers.value(), 6)
            dlg._apply_preset("deep")
            self.assertTrue(dlg.render.isChecked())
            self.assertTrue(dlg.render_axe.isChecked())
            self.assertTrue(dlg.probe_images.isChecked())
            self.assertTrue(dlg.values()["probe_images"])
            dlg._apply_preset("standard")
            self.assertFalse(dlg.render.isChecked())
            self.assertEqual(dlg.max_urls.value(), 3000)
        finally:
            window.library.close()
            window.close()

    def test_theme_switch(self) -> None:
        from PySide6.QtCore import QSettings

        import ui_theme
        from PySide6.QtCore import Qt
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

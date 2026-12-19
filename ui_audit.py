"""整站审计页面：抓取、诊断、看问题、导报告。

独立模块：只读写自己的 audit_* 表，不影响关键词库与查询流程。
"""

from __future__ import annotations

import json
import math
import random
from datetime import datetime
from pathlib import Path

from dataclasses import fields as dc_fields
from urllib.parse import urlsplit

from PySide6.QtCore import QPointF, QRectF, QSettings, QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core.audit import CrawlOptions
from core.audit.compare import compare, export_compare
from core.audit.crawler import crawl
from core.audit.dupgroup import build_groups as build_dup_groups
from core.audit.sitemapcov import coverage as sitemap_coverage
from core.audit.sitemapcov import fetch_sitemaps
from core.audit import hreflangmx as hreflang_mod
from core.audit import pagination as pg_mod
from core.audit import anchors as anchor_mod
from core.audit import fixqueue as fixq_mod
from core.audit import trend as trend_mod
from core.audit import acceptance as accept_mod
from core.audit import robots as robots_mod
from core.audit import serp as serp_mod
from core.audit import linkrank as linkrank_mod
from core.audit import directives as directives_mod
from core.audit import external as external_mod
from core.audit import metakeywords as metakeywords_mod
from core.audit import psi as psi_mod
from core.audit import gsc as gsc_mod
from core.audit.textsuggest import analyze as analyze_text
from core.audit.textsuggest import export_csv as export_text_csv
from core.audit.extract import coerce_rules
from core.audit.report import export_csv as write_csv_files, export_report
from core.audit.rules import diagnose
from core.audit.search import search as regex_search
from core.audit import fulltext as fulltext_search
from core.audit.sitemap import export_sitemap
from core.audit.store import AuditStore
from ui_shared import app_data_dir, ghost_button, link_button, make_page_head, open_path, primary_button
from ui_theme import (
    BG, BORDER_SOFT, DANGER, PAGE_GAP, PAGE_MARGINS, SUCCESS, TABLE_ROW_HEIGHT,
    TEXT_MUTED, TEXT_SUB, WARNING, bold_font, plain,
)

SEV_ORDER = {"高": 0, "中": 1, "低": 2}
SEV_COLOR = {"高": DANGER, "中": WARNING, "低": TEXT_MUTED}
ACCENT = "#EA5A0B"


def _site_host(site: str) -> str:
    """把起始 URL 压成适合放进文件名的 host。"""
    raw = str(site or "").strip()
    if not raw:
        return "site"
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = urlsplit(raw).netloc or urlsplit(raw).path
    except Exception:
        host = raw
    host = host.split("/")[0].split("@")[-1].split(":")[0] or "site"
    safe = "".join(ch if (ch.isalnum() or ch in ".-_") else "_" for ch in host)
    return safe.strip("._") or "site"


class AuditWorker(QThread):
    event = Signal(dict)
    done = Signal(int, dict)
    failed = Signal(str)

    def __init__(self, site: str, options: CrawlOptions, parent=None, resume_run: int = 0):
        super().__init__(parent)
        self.site = site
        self.options = options
        self.resume_run = int(resume_run or 0)
        self._stop = False

    def run(self) -> None:
        store = None
        try:
            store = AuditStore()
            result = crawl(self.site, self.options, store=store,
                           on_event=self.event.emit, should_stop=lambda: self._stop,
                           resume_run=self.resume_run)
            self.event.emit({"type": "diagnose"})
            diagnose(store, int(result["run_id"]))
            self.done.emit(int(result["run_id"]), store.stats(int(result["run_id"])))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}：{exc}")
        finally:
            if store is not None:
                store.close()

    def stop(self) -> None:
        self._stop = True


class AuditSettingsDialog(QDialog):
    """整站审计设置：常用项放第一页，渲染/网络和登录/报告分页收纳，支持一键预设。"""

    def __init__(self, values: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("整站审计设置")
        self.setMinimumSize(720, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        tip = QLabel("不知道改什么就保持默认。预设只填充下面的输入框，点「保存」后才生效。")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        head.addWidget(tip, 1)
        for label, key, tip_text in [
            ("快速体检", "quick", "最多 500 页、深度 5、6 并发；适合先快速看站点大致健康度"),
            ("标准整站", "standard", "最多 3000 页、深度 8、8 并发；默认推荐"),
            ("深度渲染", "deep", "开启 JS 渲染、axe 无障碍与图片体积探测；更全但更慢"),
        ]:
            btn = ghost_button(label)
            btn.setToolTip(tip_text)
            btn.clicked.connect(lambda _=False, k=key: self._apply_preset(k))
            head.addWidget(btn)
        lay.addLayout(head)

        self.tabs = QTabWidget()

        # ---------- 第 1 页：抓取范围 ----------
        tab_basic = QWidget()
        form_basic = QFormLayout(tab_basic)
        form_basic.setContentsMargins(16, 14, 16, 14)
        form_basic.setSpacing(10)
        form_basic.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.max_urls = QSpinBox()
        self.max_urls.setRange(10, 500000)
        self.max_urls.setSingleStep(500)
        self.max_urls.setValue(int(values.get("max_urls", 3000)))
        self.max_urls.setToolTip("整站最多抓取多少个 URL；到上限后会停止发现新链接")

        self.max_depth = QSpinBox()
        self.max_depth.setRange(1, 30)
        self.max_depth.setValue(int(values.get("max_depth", 8)))

        self.workers = QSpinBox()
        self.workers.setRange(1, 32)
        self.workers.setValue(int(values.get("workers", 8)))
        self.workers.setToolTip("同时请求的页面数；遇到限流可降到 3-4")

        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(values.get("timeout", 20)))

        self.delay = QSpinBox()
        self.delay.setRange(0, 30)
        self.delay.setSuffix(" 秒")
        self.delay.setValue(int(values.get("delay", 0)))

        self.robots = QCheckBox("遵守 robots.txt（不抓被禁止的 URL）")
        self.robots.setChecked(bool(values.get("respect_robots", True)))
        self.subdomains = QCheckBox("包含子域名")
        self.subdomains.setChecked(bool(values.get("include_subdomains", False)))
        self.nofollow = QCheckBox("跟随 nofollow 链接")
        self.nofollow.setChecked(bool(values.get("follow_nofollow", False)))

        self.source = QComboBox()
        for label, key in [("普通抓取（跟随内链）", "spider"), ("网址列表文件", "list"),
                           ("XML Sitemap", "sitemap")]:
            self.source.addItem(label, key)
        idx = self.source.findData(str(values.get("source", "spider")))
        self.source.setCurrentIndex(max(0, idx))

        self.source_path = QLineEdit(str(values.get("source_path", "")))
        self.source_path.setPlaceholderText("列表：txt/csv 一行一个网址；Sitemap：xml 地址或本地文件")
        self.pick_btn = ghost_button("浏览")
        self.pick_btn.clicked.connect(self._pick_source)
        path_row = QWidget()
        pr = QHBoxLayout(path_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(6)
        pr.addWidget(self.source_path, 1)
        pr.addWidget(self.pick_btn)
        self.source.currentIndexChanged.connect(self._sync_source)
        self._sync_source()

        for label, widget in [
            ("起始方式", self.source), ("列表 / Sitemap", path_row),
            ("最大 URL 数", self.max_urls), ("最大深度", self.max_depth),
            ("并发线程", self.workers), ("单页超时", self.timeout),
            ("请求间隔", self.delay),
        ]:
            form_basic.addRow(QLabel(label), widget)
        opts = QWidget()
        opt_lay = QVBoxLayout(opts)
        opt_lay.setContentsMargins(0, 4, 0, 0)
        opt_lay.setSpacing(6)
        opt_lay.addWidget(self.robots)
        opt_lay.addWidget(self.subdomains)
        opt_lay.addWidget(self.nofollow)
        form_basic.addRow(QLabel("抓取策略"), opts)
        self.tabs.addTab(tab_basic, "① 抓取范围")

        # ---------- 第 2 页：渲染与网络 ----------
        tab_adv = QWidget()
        form_adv = QFormLayout(tab_adv)
        form_adv.setContentsMargins(16, 14, 16, 14)
        form_adv.setSpacing(10)
        form_adv.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.render = QCheckBox("用内置 Chrome 渲染 JS 页面（单线程，速度慢一些）")
        self.render.setChecked(bool(values.get("render", False)))
        self.render_wait = QSpinBox()
        self.render_wait.setRange(0, 15000)
        self.render_wait.setSingleStep(200)
        self.render_wait.setSuffix(" ms")
        self.render_wait.setValue(int(values.get("render_wait_ms", 1200)))
        self.render_shots = QCheckBox("每个页面存一张截图")
        self.render_shots.setChecked(bool(values.get("render_shots", False)))
        self.render_axe = QCheckBox("渲染时跑 axe 无障碍检查（WCAG 规则，稍慢）")
        self.render_axe.setChecked(bool(values.get("render_axe", False)))
        self.probe_images = QCheckBox("探测图片体积（每张图一次 HEAD，较慢）")
        self.probe_images.setChecked(bool(values.get("probe_images", False)))
        self.custom_js = QLineEdit(str(values.get("custom_js", "")))
        self.custom_js.setPlaceholderText("渲染后执行的 JS 表达式，例如 document.title（需开启渲染）")
        self.include = QLineEdit(str(values.get("include_regex", "")))
        self.include.setPlaceholderText("只抓匹配的 URL（正则，分号分隔，留空=全部）")
        self.exclude = QLineEdit(str(values.get("exclude_regex", "")))
        self.exclude.setPlaceholderText("排除匹配的 URL（如 \\?utm_|/tag/|/search）")
        self.proxy = QLineEdit(str(values.get("proxy", "")))
        self.proxy.setPlaceholderText("如 http://127.0.0.1:7897，留空直连")
        self.insecure = QCheckBox("忽略证书错误（自签证书站点）")
        self.insecure.setChecked(bool(values.get("insecure", False)))
        self.throttle = QSpinBox()
        self.throttle.setRange(0, 5)
        self.throttle.setSuffix(" 次")
        self.throttle.setValue(int(values.get("throttle_retries", 2)))

        for label, widget in [
            ("渲染等待", self.render_wait), ("页面脚本", self.custom_js),
            ("只抓这些 URL", self.include), ("排除这些 URL", self.exclude),
            ("代理", self.proxy), ("限流重试", self.throttle),
        ]:
            form_adv.addRow(QLabel(label), widget)
        checks = QWidget()
        chk_lay = QVBoxLayout(checks)
        chk_lay.setContentsMargins(0, 4, 0, 0)
        chk_lay.setSpacing(6)
        for box in (self.render, self.render_shots, self.render_axe, self.probe_images, self.insecure):
            chk_lay.addWidget(box)
        form_adv.addRow(QLabel("渲染与网络"), checks)
        self.tabs.addTab(tab_adv, "② 渲染与网络")

        # ---------- 第 3 页：登录与报告 ----------
        tab_auth = QWidget()
        form_auth = QFormLayout(tab_auth)
        form_auth.setContentsMargins(16, 14, 16, 14)
        form_auth.setSpacing(10)
        form_auth.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.auth_mode = QComboBox()
        for label, key in [("不需要登录", "none"), ("HTTP Basic", "basic"), ("表单登录", "form")]:
            self.auth_mode.addItem(label, key)
        idx = self.auth_mode.findData(str(values.get("auth_mode", "none")))
        self.auth_mode.setCurrentIndex(max(0, idx))
        self.auth_mode.currentIndexChanged.connect(self._sync_auth)
        self.auth_user = QLineEdit(str(values.get("auth_user", "")))
        self.auth_user.setPlaceholderText("登录用户名")
        self.auth_pass = QLineEdit(str(values.get("auth_pass", "")))
        self.auth_pass.setEchoMode(QLineEdit.Password)
        self.auth_pass.setPlaceholderText("登录密码（只存本机设置）")
        self.login_url = QLineEdit(str(values.get("login_url", "")))
        self.login_url.setPlaceholderText("表单登录页地址，例如 https://site.com/login")
        self.login_fields = QLineEdit(
            f'{values.get("login_user_field", "username")} / {values.get("login_pass_field", "password")}')
        self.login_fields.setPlaceholderText("用户名字段 / 密码字段，默认 username / password")
        self.login_extra = QLineEdit(str(values.get("login_extra", "")))
        self.login_extra.setPlaceholderText("额外表单字段，如 csrf_token=abc;submit=登录")
        self.cookie = QLineEdit(str(values.get("cookie", "")))
        self.cookie.setPlaceholderText("可粘贴登录态 Cookie，用于抓内页")
        self.ua = QLineEdit(str(values.get("user_agent", "")))
        self.ua.setPlaceholderText("留空使用默认 Chrome UA")
        self.report_title = QLineEdit(str(values.get("report_title", "")))
        self.report_title.setPlaceholderText("报告封面主标题，留空用默认")
        self.report_client = QLineEdit(str(values.get("report_client", "")))
        self.report_client.setPlaceholderText("客户名 / 项目名，可留空")

        for label, widget in [
            ("认证方式", self.auth_mode), ("登录账号", self.auth_user),
            ("登录密码", self.auth_pass), ("登录地址", self.login_url),
            ("登录字段名", self.login_fields), ("额外字段", self.login_extra),
            ("Cookie", self.cookie), ("User-Agent", self.ua),
            ("报告标题", self.report_title), ("客户 / 项目", self.report_client),
        ]:
            form_auth.addRow(QLabel(label), widget)
        self._sync_auth()
        self.tabs.addTab(tab_auth, "③ 登录与报告")
        lay.addWidget(self.tabs, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = ghost_button("取消")
        cancel.clicked.connect(self.reject)
        ok = primary_button("保存")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def _apply_preset(self, key: str) -> None:
        presets = {
            "quick": {"max_urls": 500, "max_depth": 5, "workers": 6, "timeout": 15, "delay": 0,
                      "render": False, "render_shots": False, "render_axe": False, "probe_images": False},
            "standard": {"max_urls": 3000, "max_depth": 8, "workers": 8, "timeout": 20, "delay": 0,
                         "render": False, "render_shots": False, "render_axe": False, "probe_images": False},
            "deep": {"max_urls": 3000, "max_depth": 10, "workers": 6, "timeout": 30, "delay": 0,
                     "render": True, "render_wait_ms": 1500, "render_axe": True, "probe_images": True},
        }
        vals = presets.get(key)
        if not vals:
            return
        self.max_urls.setValue(int(vals["max_urls"]))
        self.max_depth.setValue(int(vals["max_depth"]))
        self.workers.setValue(int(vals["workers"]))
        self.timeout.setValue(int(vals["timeout"]))
        self.delay.setValue(int(vals["delay"]))
        self.render.setChecked(bool(vals["render"]))
        self.render_shots.setChecked(bool(vals.get("render_shots", False)))
        self.render_axe.setChecked(bool(vals["render_axe"]))
        self.probe_images.setChecked(bool(vals["probe_images"]))
        if "render_wait_ms" in vals:
            self.render_wait.setValue(int(vals["render_wait_ms"]))
        self.tabs.setCurrentIndex(0)

    def _sync_source(self) -> None:
        mode = self.source.currentData()
        needs = mode in ("list", "sitemap")
        self.source_path.setEnabled(needs)
        self.pick_btn.setEnabled(needs)
        self.source_path.setPlaceholderText(
            "列表：txt/csv 一行一个网址" if mode == "list"
            else "Sitemap：https://site.com/sitemap.xml 或本地 xml")

    def _sync_auth(self) -> None:
        mode = self.auth_mode.currentData()
        self.auth_user.setEnabled(mode != "none")
        self.auth_pass.setEnabled(mode != "none")
        form_mode = mode == "form"
        for w in (self.login_url, self.login_fields, self.login_extra):
            w.setEnabled(form_mode)

    def _pick_source(self) -> None:
        if self.source.currentData() == "list":
            path, _ = QFileDialog.getOpenFileName(self, "选择网址列表", "", "网址列表 (*.txt *.csv);;所有文件 (*.*)")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "选择 Sitemap", "", "Sitemap (*.xml *.xml.gz *.txt);;所有文件 (*.*)")
        if path:
            self.source_path.setText(path)

    def values(self) -> dict:
        return {
            "max_urls": self.max_urls.value(),
            "max_depth": self.max_depth.value(),
            "workers": self.workers.value(),
            "timeout": self.timeout.value(),
            "delay": self.delay.value(),
            "respect_robots": self.robots.isChecked(),
            "include_subdomains": self.subdomains.isChecked(),
            "follow_nofollow": self.nofollow.isChecked(),
            "cookie": self.cookie.text().strip(),
            "user_agent": self.ua.text().strip(),
            "auth_mode": self.auth_mode.currentData(),
            "auth_user": self.auth_user.text().strip(),
            "auth_pass": self.auth_pass.text(),
            "login_url": self.login_url.text().strip(),
            "login_user_field": (self.login_fields.text().split("/")[0].strip() or "username"),
            "login_pass_field": (self.login_fields.text().split("/")[-1].strip() or "password"),
            "login_extra": self.login_extra.text().strip(),
            "source": self.source.currentData(),
            "source_path": self.source_path.text().strip(),
            "render": self.render.isChecked(),
            "render_wait_ms": self.render_wait.value(),
            "render_shots": self.render_shots.isChecked(),
            "render_axe": self.render_axe.isChecked(),
            "probe_images": self.probe_images.isChecked(),
            "custom_js": self.custom_js.text().strip(),
            "include_regex": self.include.text().strip(),
            "exclude_regex": self.exclude.text().strip(),
            "proxy": self.proxy.text().strip(),
            "insecure": self.insecure.isChecked(),
            "throttle_retries": self.throttle.value(),
            "report_title": self.report_title.text().strip(),
            "report_client": self.report_client.text().strip(),
        }


class ExtractRulesDialog(QDialog):
    """自定义抽取规则：CSS / XPath / 正则，结果单独一表并可导出。"""

    def __init__(self, rules: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("自定义抽取规则")
        self.setMinimumSize(700, 380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        tip = QLabel("按页取内容：CSS 选择器（如 h1、.price）、XPath（//div[@id='x']）、"
                     "正则（价格：(\\d+)）。每列一条规则，结果进「自定义抽取」表。")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["列名", "类型", "表达式", "取属性(可选)"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        for i, w in enumerate([140, 90, 340, 110]):
            self.table.setColumnWidth(i, w)
        hh.setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        for rule in rules:
            self._add_row(rule.get("name", ""), rule.get("mode", "css"),
                          rule.get("expr", ""), rule.get("attr", ""))

        row = QHBoxLayout()
        add = ghost_button("添加一行")
        add.clicked.connect(lambda: self._add_row("", "css", "", ""))
        drop = ghost_button("删除选中")
        drop.clicked.connect(self._remove_row)
        row.addWidget(add)
        row.addWidget(drop)
        row.addStretch(1)
        cancel = ghost_button("取消")
        cancel.clicked.connect(self.reject)
        ok = primary_button("保存")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def _add_row(self, name: str, mode: str, expr: str, attr: str) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(name))
        combo = QComboBox()
        for label, key in [("CSS", "css"), ("XPath", "xpath"), ("正则", "regex")]:
            combo.addItem(label, key)
        combo.setCurrentIndex(max(0, combo.findData(mode or "css")))
        self.table.setCellWidget(r, 1, combo)
        self.table.setItem(r, 2, QTableWidgetItem(expr))
        self.table.setItem(r, 3, QTableWidgetItem(attr))

    def _remove_row(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def rules(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            combo = self.table.cellWidget(r, 1)
            mode = combo.currentData() if isinstance(combo, QComboBox) else "css"
            expr = (self.table.item(r, 2).text() if self.table.item(r, 2) else "").strip()
            attr = (self.table.item(r, 3).text() if self.table.item(r, 3) else "").strip()
            if name and expr:
                out.append({"name": name, "mode": mode, "expr": expr, "attr": attr})
        return out


class CompareDialog(QDialog):
    """两次抓取对比：新增/消失、状态与标题变化、新出与修复的问题。"""

    def __init__(self, runs: list[dict], current_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("对比两次抓取")
        self.setMinimumSize(860, 560)
        self.runs = runs
        self.result: dict = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.old = QComboBox()
        self.new = QComboBox()
        for combo in (self.old, self.new):
            for run in runs:
                stats = run.get("stats") or {}
                combo.addItem(f"{run['started_at'][5:16]} · {stats.get('urls', 0)} URL · {run['site'][:40]}",
                              int(run["id"]))
            combo.setMinimumWidth(320)
        if len(runs) >= 2:
            self.new.setCurrentIndex(0)
            self.old.setCurrentIndex(1)
        top.addWidget(QLabel("旧"))
        top.addWidget(self.old, 1)
        top.addWidget(QLabel("新"))
        top.addWidget(self.new, 1)
        go = primary_button("对比")
        go.clicked.connect(self.run_compare)
        top.addWidget(go)
        lay.addLayout(top)

        self.summary = QLabel("选择两次抓取后点「对比」")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        self.table = _table(["类型", "URL", "说明"], [90, None, 260])
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.export_btn = ghost_button("导出对比 Excel")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.export)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(self.export_btn)
        row.addWidget(close)
        lay.addLayout(row)

    def run_compare(self) -> None:
        old_id = int(self.old.currentData() or 0)
        new_id = int(self.new.currentData() or 0)
        if not old_id or not new_id or old_id == new_id:
            self.summary.setText("请选择两次不同的抓取")
            return
        store = AuditStore()
        try:
            self.result = compare(store, old_id, new_id)
        finally:
            store.close()
        counts = self.result["counts"]
        self.summary.setText(
            f"新增 {counts['added']} · 消失 {counts['removed']} · 状态变化 {counts['status_changed']} · "
            f"标题变化 {counts['title_changed']} · 新问题 {counts['new_problems']} · 已修复 {counts['fixed']}"
        )
        rows: list[tuple[str, str, str]] = []
        for r in self.result["added"]:
            rows.append(("新增", r["url"], f"{r['status']} · {r['title']}"))
        for r in self.result["removed"]:
            rows.append(("消失", r["url"], f"{r['status']} · {r['title']}"))
        for r in self.result["status_changed"]:
            rows.append(("状态码", r["url"], f"{r['old']} → {r['new']}"))
        for r in self.result["title_changed"]:
            rows.append(("标题", r["url"], f"{r['old'][:40]} → {r['new'][:40]}"))
        for r in self.result["new_problems"]:
            rows.append(("新问题", r["url"], f"{r['severity']} {r['kind']}"))
        for r in self.result["fixed"]:
            rows.append(("已修复", r["url"], f"{r['severity']} {r['kind']}"))
        self.table.setRowCount(0)
        for kind, url, detail in rows[:800]:
            i = self.table.rowCount()
            self.table.insertRow(i)
            self.table.setRowHeight(i, TABLE_ROW_HEIGHT)
            for col, value in enumerate((kind, url, detail)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 0:
                    item.setForeground(QColor(SUCCESS if kind in ("已修复",) else
                                              (DANGER if kind in ("消失", "新问题") else TEXT_SUB)))
                self.table.setItem(i, col, item)
        self.export_btn.setEnabled(bool(rows))

    def export(self) -> None:
        if not self.result:
            return
        outdir = app_data_dir() / "audits"
        path = outdir / f"抓取对比_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        store = AuditStore()
        try:
            export_compare(store, self.result["old_run"], self.result["new_run"], path)
        finally:
            store.close()
        self.summary.setText(f"已导出：{path.name}")
        open_path(path)


class SearchDialog(QDialog):
    """检索抓取结果：全文按词查（FTS5 索引），或正则扫字段。"""

    MODES = ("全文检索", "正则检索")

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("检索抓取结果")
        self.setMinimumSize(860, 540)
        self.run_id = run_id
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(list(self.MODES))
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.pattern = QLineEdit()
        self.pattern.returnPressed.connect(self.run_search)
        go = primary_button("检索")
        go.clicked.connect(self.run_search)
        top.addWidget(self.mode)
        top.addWidget(self.pattern, 1)
        top.addWidget(go)
        lay.addLayout(top)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        self.table = _table(["URL", "标题", "命中内容"], [None, 200, 460])
        self.table.cellDoubleClicked.connect(self._open)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)
        self._mode_changed()

    def _mode_changed(self) -> None:
        if self.mode.currentText() == "全文检索":
            self.pattern.setPlaceholderText("查正文里的词，例如 长租公寓 押金（空格分词，多个词同时命中）")
            self.summary.setText("按词检索全站正文（索引在抓取时生成，中文按词切分）")
        else:
            self.pattern.setPlaceholderText("正则，例如 旧域名\\.com|(品牌A|品牌B)|\\.pdf$")
            self.summary.setText("输入正则后回车；命中的页面与字段会列在下面")

    def run_search(self) -> None:
        pattern = self.pattern.text().strip()
        if not pattern or not self.run_id:
            return
        store = AuditStore()
        try:
            if self.mode.currentText() == "全文检索":
                rows = fulltext_search.search(store.conn, self.run_id, pattern, limit=500)
                shaped = [(r["url"], r["title"], r["snippet"]) for r in rows]
                total = fulltext_search.indexed_count(store.conn, self.run_id)
            else:
                try:
                    rows = regex_search(store, self.run_id, pattern, limit=500)
                except ValueError as exc:
                    self.summary.setText(str(exc))
                    return
                shaped = [(r["url"], r["title"], r["hits"]) for r in rows]
                total = 0
        finally:
            store.close()

        self.table.setRowCount(0)
        for url, title, hit in shaped:
            i = self.table.rowCount()
            self.table.insertRow(i)
            self.table.setRowHeight(i, TABLE_ROW_HEIGHT)
            for col, value in enumerate((url, title, hit)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 0:
                    item.setForeground(QColor(TEXT_SUB))
                elif col == 2:
                    item.setForeground(QColor(WARNING))
                self.table.setItem(i, col, item)
        if self.mode.currentText() == "全文检索":
            if not total:
                self.summary.setText("这次抓取没有建索引（可能是恢复旧任务），重新抓一次即可检索")
            else:
                self.summary.setText(f"命中 {len(shaped)} 个页面（索引 {total} 页，最多显示 500）")
        else:
            self.summary.setText(f"命中 {len(shaped)} 个页面（最多显示 500）")

    def _open(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item and item.text().startswith("http"):
            QDesktopServices.openUrl(QUrl(item.text()))


def structure_tree(pages, issue_counts: dict[str, int]) -> dict:
    """把 URL 路径折成目录树：每层统计页面数与问题数。"""
    from urllib.parse import urlsplit

    root: dict = {"__count": 0, "__issues": 0, "__url": "", "__children": {}}
    for page in pages:
        path = urlsplit(page["url"]).path
        segs = [s for s in path.strip("/").split("/") if s] or ["/"]
        node = root
        node["__count"] += 1
        node["__issues"] += issue_counts.get(page["url"], 0)
        for seg in segs:
            node = node["__children"].setdefault(
                seg, {"__count": 0, "__issues": 0, "__url": "", "__children": {}})
            node["__count"] += 1
            node["__issues"] += issue_counts.get(page["url"], 0)
        node["__url"] = page["url"]
    return root


class HtmlStatsDialog(QDialog):
    """HTML 统计：标签 / class / id 的复用情况，对着 SF 的同名 tab。"""

    KINDS = (("tag", "标签"), ("class", "Class"), ("id", "ID"))

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HTML 统计")
        self.setMinimumSize(820, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        store = AuditStore()
        try:
            self.rows = store.conn.execute(
                "SELECT kind, name, pages, total FROM audit_html_stats WHERE run_id=? "
                "ORDER BY total DESC", (run_id,)).fetchall()
        finally:
            store.close()

        tabs = QTabWidget() if "QTabWidget" in globals() else None
        if tabs is None:
            from PySide6.QtWidgets import QTabWidget as _T
            tabs = _T()
        self.tabs = tabs
        for kind, label in self.KINDS:
            table = QTableWidget(0, 3)
            table.setHorizontalHeaderLabels(["名称", "出现页数", "出现次数"])
            table.verticalHeader().setVisible(False)
            table.setColumnWidth(0, 380)
            data = [r for r in self.rows if r[0] == kind]
            table.setRowCount(len(data))
            for i, (_, name, pages, total) in enumerate(data):
                table.setItem(i, 0, QTableWidgetItem(name))
                table.setItem(i, 1, QTableWidgetItem(str(pages)))
                table.setItem(i, 2, QTableWidgetItem(str(total)))
            tabs.addTab(table, f"{label}（{len(data)}）")
        lay.addWidget(tabs, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)


class RobotsDialog(QDialog):
    """robots.txt 面板：解析规则、按 Google 最长匹配口径判断哪些 URL 被挡。"""

    def __init__(self, run_id: int, parent=None, site: str = ""):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.site = site
        self.payload: dict = {"blocked": [], "allowed": 0, "rule_hits": []}
        self.setWindowTitle("robots.txt")
        self.setMinimumSize(1060, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("robots 地址"))
        self.url_edit = QLineEdit(site.rstrip("/") + "/robots.txt" if site else "")
        row.addWidget(self.url_edit, 1)
        row.addWidget(QLabel("按 UA 判定"))
        self.ua_edit = QLineEdit("*")
        self.ua_edit.setMaximumWidth(150)
        row.addWidget(self.ua_edit)
        self.fetch_btn = ghost_button("拉取并判定")
        self.fetch_btn.clicked.connect(self.reload)
        row.addWidget(self.fetch_btn)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        row.addWidget(self.csv_btn)
        lay.addLayout(row)

        self.tabs = QTabWidget()
        self.blocked_table = self._make_table(["URL", "命中规则", "来源"])
        self.rules_table = self._make_table(["User-agent 组", "类型", "路径", "挡住的 URL 数"])
        self.rules_table.setColumnWidth(0, 220)
        self.rules_table.setColumnWidth(1, 110)
        self.rules_table.setColumnWidth(3, 120)
        self.rules_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.raw_view = QPlainTextEdit()
        self.raw_view.setReadOnly(True)
        self.raw_view.setPlaceholderText("拉取后显示 robots.txt 原文")
        self.tabs.addTab(self.blocked_table, "被挡 URL")
        self.tabs.addTab(self.rules_table, "规则")
        self.tabs.addTab(self.raw_view, "原文")
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def _make_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 560)
        table.itemDoubleClicked.connect(lambda item: QDesktopServices.openUrl(
            QUrl(table.item(item.row(), 0).text())))
        return table

    def _targets(self) -> list[dict]:
        store = AuditStore()
        try:
            pages = [dict(r) for r in store.conn.execute(
                "SELECT url FROM audit_pages WHERE run_id=? ORDER BY depth, rowid",
                (self.run_id,))]
            sitemap = [r[0] for r in store.conn.execute(
                "SELECT url FROM audit_sitemap WHERE run_id=?", (self.run_id,))]
        finally:
            store.close()
        seen: set[tuple[str, str]] = set()
        out: list[dict] = []
        for row in pages:
            path = urlsplit(row["url"]).path or "/"
            path = path + (("?" + urlsplit(row["url"]).query) if urlsplit(row["url"]).query else "")
            if (path, "抓到") in seen:
                continue
            seen.add((path, "抓到"))
            out.append({"url": row["url"], "path": path, "source": "抓到"})
        for item in sitemap:
            path = urlsplit(item).path or "/"
            if (path, "Sitemap") in seen:
                continue
            seen.add((path, "Sitemap"))
            out.append({"url": item, "path": path, "source": "Sitemap"})
        return out

    def reload(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.summary.setText("先填 robots.txt 地址（默认取站点根目录）")
            return
        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("拉取中…")
        try:
            status, text, _url = robots_mod.fetch(url)
        finally:
            self.fetch_btn.setEnabled(True)
            self.fetch_btn.setText("拉取并判定")
        self.raw_view.setPlainText(text)
        if status != 200:
            self.summary.setText(f"{url} 返回 {status or '连接失败'}，"
                                 "没有规则可判定（站点可能没写 robots.txt）")
            self._fill(self.blocked_table, [])
            self._fill(self.rules_table, [])
            self.tabs.setTabText(0, "被挡 URL 0")
            self.tabs.setTabText(1, "规则 0")
            return
        parsed = robots_mod.parse(text)
        targets = self._targets()
        self.payload = robots_mod.check_urls(parsed, targets, self.ua_edit.text().strip() or "*")
        agents = sum(len(g.agents) for g in parsed["groups"])
        rules = sum(len(g.rules) for g in parsed["groups"])
        self.summary.setText(
            f"{url} · HTTP {status}：{len(parsed['groups'])} 组 / {rules} 条规则 / "
            f"命中 UA 数 {agents}；本次比对 {len(targets)} 个 URL，"
            f"被挡 {len(self.payload['blocked'])} 个，放行 {self.payload['allowed']} 个；"
            f"Sitemap 指令 {len(parsed['sitemaps'])} 条")
        group_rows = []
        for idx, group in enumerate(parsed["groups"], 1):
            for rule in group.rules:
                hits = next((r["hits"] for r in self.payload["rule_hits"]
                             if r["type"] == rule["type"] and r["path"] == rule["path"]), 0)
                group_rows.append([f"第 {idx} 组：{', '.join(group.agents) or '*'}", 
                                   "Allow" if rule["type"] == "allow" else "Disallow",
                                   rule["path"], hits])
        self._fill(self.blocked_table,
                   [[b["url"], b["rule"], b["source"]] for b in self.payload["blocked"]])
        self._fill(self.rules_table, group_rows)
        self.tabs.setTabText(0, f"被挡 URL {len(self.payload['blocked'])}")
        self.tabs.setTabText(1, f"规则 {rules}")

    def _fill(self, table: QTableWidget, rows: list[list]) -> None:
        table.setRowCount(0)
        for cells in rows:
            r = table.rowCount()
            table.insertRow(r)
            for c, text in enumerate(cells):
                table.setItem(r, c, QTableWidgetItem(str(text)))

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出被挡 URL", "robots被挡URL.csv",
                                             "CSV 文件 (*.csv)")
        if not path:
            return
        robots_mod.export_csv(self.payload, path)
        self.summary.setText(f"已导出 {len(self.payload['blocked'])} 条 → {path}")


class HreflangDialog(QDialog):
    """hreflang 矩阵：按语言组摊开每页声明，标出回指、单向、断链与缺口。"""

    COLORS = {"ok": "SUCCESS", "no_back": "WARNING", "bad_target": "DANGER",
              "inbound": "INFO", "gap": "TEXT_MUTED", "self": "TEXT_SUB", "dup": "DANGER"}

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"codes": [], "clusters": [], "totals": {}, "issues": []}
        self.setWindowTitle("hreflang 矩阵")
        self.setMinimumSize(1240, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        legend = QLabel("✓ 已回指   → 单向声明   ✗ 目标不可用   ← 被指认   缺 缺口   自 自引用   重 重复")
        legend.setObjectName("Muted")
        bar.addWidget(legend)
        bar.addStretch(1)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        bar.addWidget(self.csv_btn)
        lay.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.cluster_table = QTableWidget(0, 4)
        self.cluster_table.setHorizontalHeaderLabels(["组", "页数", "语言", "问题"])
        self.cluster_table.verticalHeader().setVisible(False)
        self.cluster_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.cluster_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.cluster_table.setSelectionMode(QAbstractItemView.SingleSelection)
        head = self.cluster_table.horizontalHeader()
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        self.cluster_table.setColumnWidth(0, 46)
        self.cluster_table.setColumnWidth(1, 56)
        self.cluster_table.setColumnWidth(3, 56)
        self.cluster_table.setMinimumWidth(360)
        self.cluster_table.setMaximumWidth(430)
        self.cluster_table.itemSelectionChanged.connect(self._sync)
        body.addWidget(self.cluster_table)

        self.tabs = QTabWidget()
        self.matrix = QTableWidget(0, 2)
        self.matrix.verticalHeader().setVisible(False)
        self.matrix.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.matrix.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.matrix.itemDoubleClicked.connect(self._open)
        self.issue_table = QTableWidget(0, 4)
        self.issue_table.setHorizontalHeaderLabels(["页面", "规则", "级别", "说明"])
        self.issue_table.verticalHeader().setVisible(False)
        self.issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ih = self.issue_table.horizontalHeader()
        ih.setSectionResizeMode(3, QHeaderView.Stretch)
        self.issue_table.setColumnWidth(0, 320)
        self.issue_table.setColumnWidth(1, 150)
        self.issue_table.setColumnWidth(2, 56)
        self.issue_table.itemDoubleClicked.connect(self._open)
        self.tabs.addTab(self.matrix, "矩阵")
        self.tabs.addTab(self.issue_table, "问题")
        body.addWidget(self.tabs, 1)
        lay.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = hreflang_mod.build(store, self.run_id)
        finally:
            store.close()
        totals = self.payload["totals"]
        self.summary.setText(
            f"{totals['clusters']} 组 / {totals['pages']} 个页面 / {totals['entries']} 条 hreflang / "
            f"{totals['codes']} 个语言代码；单向声明 {totals['single_way']} 处、"
            f"目标不可用 {totals['broken']} 处、缺 x-default {totals['no_xdefault']} 组；"
            f"hreflang 问题 {totals['issues']} 条（与左侧清单同源）"
        )
        self.cluster_table.setRowCount(0)
        for cluster in self.payload["clusters"]:
            r = self.cluster_table.rowCount()
            self.cluster_table.insertRow(r)
            self.cluster_table.setItem(r, 0, QTableWidgetItem(str(cluster["no"])))
            self.cluster_table.setItem(r, 1, QTableWidgetItem(str(cluster["pages"])))
            codes = "、".join(cluster["codes"]) or "—"
            code_item = QTableWidgetItem(codes)
            code_item.setToolTip(codes)
            self.cluster_table.setItem(r, 2, code_item)
            issue_item = QTableWidgetItem(str(cluster["issues"]))
            if cluster["issues"]:
                issue_item.setForeground(QColor(WARNING))
            self.cluster_table.setItem(r, 3, issue_item)

        self.issue_table.setRowCount(0)
        for item in self.payload["issues"]:
            r = self.issue_table.rowCount()
            self.issue_table.insertRow(r)
            self.issue_table.setItem(r, 0, QTableWidgetItem(item["url"]))
            self.issue_table.setItem(r, 1, QTableWidgetItem(item["kind"]))
            level = QTableWidgetItem(item["severity"])
            level.setForeground(QColor(SEV_COLOR.get(item["severity"], TEXT_MUTED)))
            self.issue_table.setItem(r, 2, level)
            self.issue_table.setItem(r, 3, QTableWidgetItem(item["detail"] or ""))
        self.tabs.setTabText(1, f"问题 {len(self.payload['issues'])}")

        if self.payload["clusters"]:
            self.cluster_table.selectRow(0)
            self._show(self.payload["clusters"][0])
        else:
            self.matrix.setRowCount(0)
            self.matrix.setColumnCount(2)
            self.matrix.setHorizontalHeaderLabels(["页面", "语言"])
            self.tabs.setTabText(0, "矩阵")

    def _sync(self) -> None:
        rows = self.cluster_table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if 0 <= idx < len(self.payload["clusters"]):
            self._show(self.payload["clusters"][idx])

    def _show(self, cluster: dict) -> None:
        codes = cluster["codes"]
        self.matrix.setColumnCount(2 + len(codes))
        self.matrix.setHorizontalHeaderLabels(["页面", "语言"] + codes)
        self.matrix.setRowCount(0)
        for row in cluster["rows"]:
            r = self.matrix.rowCount()
            self.matrix.insertRow(r)
            url_item = QTableWidgetItem(row["url"])
            url_item.setToolTip(row["url"])
            self.matrix.setItem(r, 0, url_item)
            self.matrix.setItem(r, 1, QTableWidgetItem(row["lang"] or "—"))
            for c, code in enumerate(codes, 2):
                cell = row["cells"].get(code) or {"mark": "", "href": "", "detail": ""}
                item = QTableWidgetItem(hreflang_mod.MARKS.get(cell["mark"], ""))
                color = self.COLORS.get(cell["mark"])
                if color:
                    item.setForeground(QColor(globals()[color]))
                tip = [code, cell["detail"] or ""]
                if cell["href"]:
                    tip.append(cell["href"])
                item.setToolTip("\n".join(t for t in tip if t))
                item.setTextAlignment(Qt.AlignCenter)
                self.matrix.setItem(r, c, item)
        head = self.matrix.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        self.matrix.setColumnWidth(0, 330)
        self.matrix.setColumnWidth(1, 60)
        for c in range(2, 2 + len(codes)):
            self.matrix.setColumnWidth(c, 68)
        self.tabs.setTabText(0, f"矩阵 {cluster['pages']} 页")

    def _open(self, item: QTableWidgetItem) -> None:
        table = item.tableWidget()
        cell = table.item(item.row(), 0)
        if cell and cell.text().startswith("http"):
            QDesktopServices.openUrl(QUrl(cell.text()))

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出 hreflang 矩阵", "hreflang矩阵.csv",
                                             "CSV 文件 (*.csv)")
        if not path:
            return
        n = hreflang_mod.export_csv(self.payload, path)
        self.summary.setText(f"已导出 {n} 个标记格子 → {path}")


class PaginationDialog(QDialog):
    """分页序列：沿 rel=next 串链，逐页看顺序、缺号、canonical 与状态。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"chains": [], "totals": {}, "issues": []}
        self.setWindowTitle("分页序列")
        self.setMinimumSize(1240, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        legend = QLabel("标记：canonical 非自指 / 多个 rel / 第 2 页起缺 prev / 末页缺 next")
        legend.setObjectName("Muted")
        bar.addWidget(legend)
        bar.addStretch(1)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        bar.addWidget(self.csv_btn)
        lay.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.chain_table = QTableWidget(0, 4)
        self.chain_table.setHorizontalHeaderLabels(["链", "页数", "页码风格", "问题"])
        self.chain_table.verticalHeader().setVisible(False)
        self.chain_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.chain_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.chain_table.setSelectionMode(QAbstractItemView.SingleSelection)
        head = self.chain_table.horizontalHeader()
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        self.chain_table.setColumnWidth(0, 44)
        self.chain_table.setColumnWidth(1, 52)
        self.chain_table.setColumnWidth(3, 52)
        self.chain_table.setMinimumWidth(380)
        self.chain_table.setMaximumWidth(430)
        self.chain_table.itemSelectionChanged.connect(self._sync)
        body.addWidget(self.chain_table)

        self.tabs = QTabWidget()
        self.page_table = QTableWidget(0, 8)
        self.page_table.setHorizontalHeaderLabels(
            ["顺序", "页码", "URL", "标题", "状态", "内链", "canonical", "标记"])
        self.page_table.verticalHeader().setVisible(False)
        self.page_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.page_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ph = self.page_table.horizontalHeader()
        ph.setSectionResizeMode(2, QHeaderView.Stretch)
        for col, width in ((0, 50), (1, 50), (3, 120), (4, 52), (5, 52), (6, 74), (7, 196)):
            self.page_table.setColumnWidth(col, width)
        self.page_table.itemDoubleClicked.connect(self._open)

        self.issue_table = QTableWidget(0, 4)
        self.issue_table.setHorizontalHeaderLabels(["页面", "规则", "级别", "说明"])
        self.issue_table.verticalHeader().setVisible(False)
        self.issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ih = self.issue_table.horizontalHeader()
        ih.setSectionResizeMode(3, QHeaderView.Stretch)
        self.issue_table.setColumnWidth(0, 300)
        self.issue_table.setColumnWidth(1, 210)
        self.issue_table.setColumnWidth(2, 50)
        self.issue_table.itemDoubleClicked.connect(self._open)

        wrap = QWidget()
        wlay = QVBoxLayout(wrap)
        wlay.setContentsMargins(0, 0, 0, 0)
        wlay.setSpacing(6)
        self.chain_note = QLabel("")
        self.chain_note.setObjectName("Muted")
        self.chain_note.setWordWrap(True)
        wlay.addWidget(self.chain_note)
        wlay.addWidget(self.page_table, 1)
        self.tabs.addTab(wrap, "序列")
        self.tabs.addTab(self.issue_table, "问题")
        body.addWidget(self.tabs, 1)
        lay.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = pg_mod.build(store, self.run_id)
        finally:
            store.close()
        totals = self.payload["totals"]
        self.summary.setText(
            f"{totals['chains']} 条链 / {totals['pages']} 个分页页；缺号 {totals['gaps']} 页、"
            f"异常页 {totals['bad']} 个；分页问题 {totals['issues']} 条（与清单同源）"
        )
        self.chain_table.setRowCount(0)
        for chain in self.payload["chains"]:
            r = self.chain_table.rowCount()
            self.chain_table.insertRow(r)
            self.chain_table.setItem(r, 0, QTableWidgetItem(str(chain["no"])))
            self.chain_table.setItem(r, 1, QTableWidgetItem(str(len(chain["pages"]))))
            styles = "、".join(chain["styles"]) or "rel"
            style_item = QTableWidgetItem(styles)
            style_item.setToolTip(chain["base"])
            self.chain_table.setItem(r, 2, style_item)
            issue_item = QTableWidgetItem(str(len(chain["issues"])))
            if chain["issues"]:
                issue_item.setForeground(QColor(WARNING))
            self.chain_table.setItem(r, 3, issue_item)

        self.issue_table.setRowCount(0)
        for item in self.payload["issues"]:
            r = self.issue_table.rowCount()
            self.issue_table.insertRow(r)
            self.issue_table.setItem(r, 0, QTableWidgetItem(item["url"]))
            self.issue_table.setItem(r, 1, QTableWidgetItem(item["kind"]))
            level = QTableWidgetItem(item["severity"])
            level.setForeground(QColor(SEV_COLOR.get(item["severity"], TEXT_MUTED)))
            self.issue_table.setItem(r, 2, level)
            self.issue_table.setItem(r, 3, QTableWidgetItem(item["detail"] or ""))
        self.tabs.setTabText(1, f"问题 {len(self.payload['issues'])}")

        if self.payload["chains"]:
            self.chain_table.selectRow(0)
            self._show(self.payload["chains"][0])
        else:
            self.page_table.setRowCount(0)
            self.chain_note.setText("本次抓取没有 rel=next/prev 组成的分页链")

    def _sync(self) -> None:
        rows = self.chain_table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if 0 <= idx < len(self.payload["chains"]):
            self._show(self.payload["chains"][idx])

    def _show(self, chain: dict) -> None:
        pages = chain["pages"]
        self.chain_note.setText(
            f"链 {chain['no']}：{chain['base']} · {chain['kind']} · {len(pages)} 页"
            + ("；" + "；".join(chain["issues"]) if chain["issues"] else "；序列连续，无缺号")
        )
        self.page_table.setRowCount(0)
        last = len(pages)
        for p in pages:
            r = self.page_table.rowCount()
            self.page_table.insertRow(r)
            self.page_table.setItem(r, 0, QTableWidgetItem(str(p["order"])))
            self.page_table.setItem(r, 1, QTableWidgetItem(
                str(p["no"]) if p["no"] is not None else "—"))
            url_item = QTableWidgetItem(p["url"])
            url_item.setToolTip(p["url"])
            self.page_table.setItem(r, 2, url_item)
            title_item = QTableWidgetItem(p["title"])
            title_item.setToolTip(p["title"])
            self.page_table.setItem(r, 3, title_item)
            status_item = QTableWidgetItem(str(p["status"]))
            if p["status"] != 200:
                status_item.setForeground(QColor(DANGER))
            self.page_table.setItem(r, 4, status_item)
            self.page_table.setItem(r, 5, QTableWidgetItem(str(p["inlinks"])))
            canon_item = QTableWidgetItem("自指" if p["canonical_self"] else "指向他页")
            if not p["canonical_self"]:
                canon_item.setForeground(QColor(WARNING))
            self.page_table.setItem(r, 6, canon_item)
            marks = []
            if not p["canonical_self"]:
                marks.append("canonical 非自指")
            if p["multi"]:
                marks.append("多个 rel")
            if p["order"] > 1 and not p["has_prev"]:
                marks.append("缺 prev")
            if p["order"] == last and not p["has_next"] and chain["gaps"]:
                marks.append("缺 next")
            mark_item = QTableWidgetItem("；".join(marks))
            if marks:
                mark_item.setForeground(QColor(WARNING))
            self.page_table.setItem(r, 7, mark_item)
        self.tabs.setTabText(0, f"序列 {len(pages)} 页")

    def _open(self, item: QTableWidgetItem) -> None:
        table = item.tableWidget()
        col = 0 if table is self.issue_table else 2
        cell = table.item(item.row(), col)
        if cell and cell.text().startswith("http"):
            QDesktopServices.openUrl(QUrl(cell.text()))

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出分页序列", "分页序列.csv",
                                             "CSV 文件 (*.csv)")
        if not path:
            return
        n = pg_mod.export_csv(self.payload, path)
        self.summary.setText(f"已导出 {n} 个分页页 → {path}")


class AnchorDialog(QDialog):
    """内链锚文本分布：目标页收到哪些锚文本、通用词占比、是否过度集中。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"targets": [], "totals": {}, "issues": [], "kinds": {}}
        self.setWindowTitle("锚文本分布")
        self.setMinimumSize(1240, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部目标页", "只看有问题的", "内链数 ≥ 5"])
        self.filter_box.currentIndexChanged.connect(self._fill_targets)
        bar.addWidget(self.filter_box)
        legend = QLabel("判定只有问题/无问题；通用词表与「非描述性锚文本」规则同源")
        legend.setObjectName("Muted")
        bar.addWidget(legend)
        bar.addStretch(1)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        bar.addWidget(self.csv_btn)
        lay.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.target_table = QTableWidget(0, 5)
        self.target_table.setHorizontalHeaderLabels(["目标页", "内链", "锚文本数", "通用占比", "问题"])
        self.target_table.verticalHeader().setVisible(False)
        self.target_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.target_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.target_table.setSelectionMode(QAbstractItemView.SingleSelection)
        th = self.target_table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in ((1, 44), (2, 62), (3, 66), (4, 132)):
            self.target_table.setColumnWidth(col, width)
        self.target_table.setMinimumWidth(430)
        self.target_table.setMaximumWidth(500)
        self.target_table.itemSelectionChanged.connect(self._sync)
        body.addWidget(self.target_table)

        self.tabs = QTabWidget()
        self.anchor_table = QTableWidget(0, 4)
        self.anchor_table.setHorizontalHeaderLabels(["锚文本", "类型", "次数", "占比"])
        self.anchor_table.verticalHeader().setVisible(False)
        self.anchor_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.anchor_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ah = self.anchor_table.horizontalHeader()
        ah.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in ((1, 70), (2, 54), (3, 64)):
            self.anchor_table.setColumnWidth(col, width)

        self.issue_table = QTableWidget(0, 4)
        self.issue_table.setHorizontalHeaderLabels(["页面", "规则", "级别", "说明"])
        self.issue_table.verticalHeader().setVisible(False)
        self.issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        ih = self.issue_table.horizontalHeader()
        ih.setSectionResizeMode(3, QHeaderView.Stretch)
        self.issue_table.setColumnWidth(0, 250)
        self.issue_table.setColumnWidth(1, 160)
        self.issue_table.setColumnWidth(2, 44)
        # 说明列是唯一 Stretch，窄屏下折行显示比截断更有用
        self.issue_table.setWordWrap(True)
        self.issue_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.issue_table.itemDoubleClicked.connect(self._open)

        wrap = QWidget()
        wlay = QVBoxLayout(wrap)
        wlay.setContentsMargins(0, 0, 0, 0)
        wlay.setSpacing(6)
        self.target_note = QLabel("")
        self.target_note.setObjectName("Muted")
        self.target_note.setWordWrap(True)
        wlay.addWidget(self.target_note)
        wlay.addWidget(self.anchor_table, 1)
        self.tabs.addTab(wrap, "锚文本")
        self.tabs.addTab(self.issue_table, "问题")
        body.addWidget(self.tabs, 1)
        lay.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = anchor_mod.build(store, self.run_id)
        finally:
            store.close()
        t = self.payload["totals"]
        kinds = self.payload["kinds"]
        total = max(t["links"], 1)
        self.summary.setText(
            f"{t['targets']} 个目标页收到 {t['links']} 条内链、{t['distinct']} 种锚文本；"
            f"描述性 {round(kinds.get('描述性', 0) / total * 100)}%、"
            f"通用 {round(kinds.get('通用', 0) / total * 100)}%、"
            f"空 {round(kinds.get('空', 0) / total * 100)}%、"
            f"纯URL {round(kinds.get('纯URL', 0) / total * 100)}%；"
            f"过度集中 {t['concentrated']} 页、全通用 {t['all_generic']} 页，"
            f"锚文本问题 {t['issues']} 条（与清单同源）"
        )
        self._fill_targets()
        self.issue_table.setRowCount(0)
        for item in self.payload["issues"]:
            r = self.issue_table.rowCount()
            self.issue_table.insertRow(r)
            self.issue_table.setItem(r, 0, QTableWidgetItem(item["url"]))
            self.issue_table.setItem(r, 1, QTableWidgetItem(item["kind"]))
            level = QTableWidgetItem(item["severity"])
            level.setForeground(QColor(SEV_COLOR.get(item["severity"], TEXT_MUTED)))
            self.issue_table.setItem(r, 2, level)
            self.issue_table.setItem(r, 3, QTableWidgetItem(item["detail"] or ""))
        self.tabs.setTabText(1, f"问题 {len(self.payload['issues'])}")
        self.issue_table.resizeRowsToContents()

    def _visible(self) -> list[dict]:
        mode = self.filter_box.currentIndex()
        items = self.payload["targets"]
        if mode == 1:
            return [t for t in items if t["problems"]]
        if mode == 2:
            return [t for t in items if t["total"] >= 5]
        return items

    def _fill_targets(self) -> None:
        rows = self._visible()
        self.target_table.setRowCount(0)
        for t in rows:
            r = self.target_table.rowCount()
            self.target_table.insertRow(r)
            # 左表只放路径，域名对每个目标页都一样，挤掉列宽反而看不到重点
            short = (urlsplit(t["dst_url"]).path or "/")
            if urlsplit(t["dst_url"]).query:
                short += "?" + urlsplit(t["dst_url"]).query
            url_item = QTableWidgetItem(short)
            url_item.setToolTip(t["dst_url"])
            url_item.setData(Qt.UserRole, t)
            self.target_table.setItem(r, 0, url_item)
            self.target_table.setItem(r, 1, QTableWidgetItem(str(t["total"])))
            self.target_table.setItem(r, 2, QTableWidgetItem(str(t["distinct"])))
            generic = t["kinds"].get("通用", 0) + t["kinds"].get("空", 0) + t["kinds"].get("纯URL", 0)
            share_item = QTableWidgetItem(f"{round(generic / t['total'] * 100)}%" if t["total"] else "—")
            if t["total"] and generic / t["total"] >= 0.5:
                share_item.setForeground(QColor(WARNING))
            self.target_table.setItem(r, 3, share_item)
            prob_item = QTableWidgetItem("；".join(t["problems"]) or "无")
            if t["problems"]:
                prob_item.setForeground(QColor(WARNING))
            self.target_table.setItem(r, 4, prob_item)
        if rows:
            self.target_table.selectRow(0)
            self._show(rows[0])
        else:
            self.anchor_table.setRowCount(0)
            self.target_note.setText("当前筛选下没有目标页")

    def _sync(self) -> None:
        rows = self.target_table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.target_table.item(rows[0].row(), 0)
        if item is not None:
            self._show(item.data(Qt.UserRole))

    def _show(self, t: dict) -> None:
        self.target_note.setText(
            f"{t['dst_url']} · 内链 {t['total']} 条 / 锚文本 {t['distinct']} 种；"
            f"最高频占 {round(t['top_share'] * 100)}%"
            + ("；" + "；".join(t["problems"]) if t["problems"] else "；分布正常")
        )
        self.anchor_table.setRowCount(0)
        for anchor, count in t["top"]:
            r = self.anchor_table.rowCount()
            self.anchor_table.insertRow(r)
            anchor_item = QTableWidgetItem(anchor or "（空锚文本）")
            anchor_item.setToolTip(anchor or "（空锚文本）")
            self.anchor_table.setItem(r, 0, anchor_item)
            kind = anchor_mod.classify(anchor, t["dst_url"])
            kind_item = QTableWidgetItem(kind)
            if kind != "描述性":
                kind_item.setForeground(QColor(WARNING))
            self.anchor_table.setItem(r, 1, kind_item)
            self.anchor_table.setItem(r, 2, QTableWidgetItem(str(count)))
            self.anchor_table.setItem(r, 3, QTableWidgetItem(
                f"{round(count / t['total'] * 100)}%" if t["total"] else "—"))
        self.tabs.setTabText(0, f"锚文本 {len(t['top'])}/{t['distinct']}")

    def _open(self, item: QTableWidgetItem) -> None:
        cell = self.issue_table.item(item.row(), 0)
        if cell and cell.text().startswith("http"):
            QDesktopServices.openUrl(QUrl(cell.text()))

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出锚文本分布", "锚文本分布.csv",
                                             "CSV 文件 (*.csv)")
        if not path:
            return
        n = anchor_mod.export_csv(self.payload, path)
        self.summary.setText(f"已导出 {n} 行锚文本记录 → {path}")


class DirectivesDialog(QDialog):
    """robots 指令面板：meta robots 与 X-Robots-Tag 合并后的指令集与不可索引原因。"""

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.rows: list[dict] = []
        self.setWindowTitle("robots 指令")
        self.setMinimumSize(1220, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "不可索引", "带 noindex", "robots 拦截"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["URL", "状态", "可索引", "meta robots", "X-Robots-Tag", "合并指令", "不可索引原因"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, w in ((1, 70), (2, 80), (3, 150), (4, 150), (5, 190), (6, 260)):
            self.table.setColumnWidth(col, w)
        lay.addWidget(self.table, 1)

        note = QLabel("同一页可能被 meta 与响应头各声明一次，任一处出现 noindex / none 即不可索引；"
                      "原因按 robots.txt 拦截 → 状态码 → noindex → canonical 指向他页 的顺序取第一条。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.rows = directives_mod.build(store, self.run_id)
        finally:
            store.close()
        blocked = sum(1 for r in self.rows if not r["indexable"])
        self.summary.setText(f"{len(self.rows)} 页 · 不可索引 {blocked} 页")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.rows
        if mode == "不可索引":
            rows = [r for r in rows if not r["indexable"]]
        elif mode == "带 noindex":
            rows = [r for r in rows if r["noindex"]]
        elif mode == "robots 拦截":
            rows = [r for r in rows if r["reason"].startswith("robots.txt")]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            url_item = QTableWidgetItem(r["url"])
            url_item.setToolTip(r["url"])
            self.table.setItem(i, 0, url_item)
            self.table.setItem(i, 1, QTableWidgetItem(str(r["status"])))
            self.table.setItem(i, 2, QTableWidgetItem("是" if r["indexable"] else "否"))
            self.table.setItem(i, 3, QTableWidgetItem(r["robots"]))
            self.table.setItem(i, 4, QTableWidgetItem(r["xrobots"]))
            self.table.setItem(i, 5, QTableWidgetItem(r["directives"]))
            reason_item = QTableWidgetItem(r["reason"])
            reason_item.setToolTip(r["reason"])
            self.table.setItem(i, 6, reason_item)


def _fmt_ms(v) -> str:
    if v is None:
        return "—"
    v = float(v)
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def _fmt_num(v, digits: int) -> str:
    return "—" if v is None else f"{float(v):.{digits}f}"


class PsiWorker(QThread):
    """串行跑 PageSpeed Insights，逐页发事件。"""

    event = Signal(dict)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, run_id: int, urls: list[str], key: str, strategy: str,
                 interval: float = 0.5, proxy: str = "", parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.urls = list(urls)
        self.key = key
        self.strategy = strategy
        self.interval = interval
        self.proxy = proxy
        self._stop = False

    def run(self) -> None:
        store = None
        try:
            store = AuditStore()
            res = psi_mod.run(store, self.run_id, self.urls, self.key, self.strategy,
                              interval=self.interval, on_event=self.event.emit,
                              should_stop=lambda: self._stop, proxy=self.proxy)
            store.flush(force=True)
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}：{exc}")
        finally:
            if store is not None:
                store.close()

    def stop(self) -> None:
        self._stop = True


class PageSpeedDialog(QDialog):
    """PageSpeed 页签：调 PSI v5 拿 Lighthouse 分数与 CrUX 实测分位数。"""

    COLS = ["URL", "性能", "可访问性", "SEO", "最佳实践",
            "LCP(实验)", "CLS(实验)", "TBT", "LCP(实测)", "CLS(实测)", "INP(实测)", "备注"]

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "total": 0, "measured": 0, "failed": 0,
                              "avg": None, "bad": 0, "ok": 0}
        self.worker: PsiWorker | None = None
        self.setWindowTitle("PageSpeed")
        self.setMinimumSize(1320, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        bar.addWidget(QLabel("设备"))
        self.strategy_box = QComboBox()
        self.strategy_box.addItems(["移动", "桌面"])
        bar.addWidget(self.strategy_box)
        bar.addWidget(QLabel("API key"))
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("可留空，但 Google 匿名额度极低（建议申请免费的 PSI key）")
        self.key_edit.setMinimumWidth(360)
        self.key_edit.setText(str(QSettings("IndexChecker", "Audit").value("psi_key", "")))
        bar.addWidget(self.key_edit, 1)
        bar.addWidget(QLabel("最多"))
        self.limit_box = QSpinBox()
        self.limit_box.setRange(1, 500)
        self.limit_box.setValue(20)
        bar.addWidget(self.limit_box)
        bar.addWidget(QLabel("页"))
        self.start_btn = primary_button("开始测速")
        self.start_btn.clicked.connect(self.start)
        bar.addWidget(self.start_btn)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.setEnabled(False)
        bar.addWidget(self.stop_btn)
        lay.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar2.addWidget(self.summary)
        bar2.addStretch(1)
        bar2.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "性能不达标（<50）", "待改进（50–89）",
                                  "良好（≥90）", "失败", "有实测数据"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar2.addWidget(self.filter_box)
        lay.addLayout(bar2)

        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(len(self.COLS) - 1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 360)
        for col in range(1, len(self.COLS) - 1):
            self.table.setColumnWidth(col, 84)
        lay.addWidget(self.table, 1)

        note = QLabel("口径对齐 SF：GET runPagespeed，category=PERFORMANCE 恒定，"
                      "另带 SEO + BEST_PRACTICES；超时 120 秒；只测状态 200 的 HTML 页，串行限速。"
                      "「实验」是 Lighthouse 实验室数据，「实测」是 CrUX 真实用户分位数。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def _strategy(self) -> str:
        return "desktop" if self.strategy_box.currentText() == "桌面" else "mobile"

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = psi_mod.build(store, self.run_id)
        finally:
            store.close()
        d = self.payload
        avg = "—" if d["avg"] is None else f"{d['avg']}"
        self.summary.setText(f"已测 {d['measured']} 页 · 平均性能 {avg} · "
                             f"不达标 {d['bad']} · 良好 {d['ok']} · 失败 {d['failed']}")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "性能不达标（<50）":
            rows = [r for r in rows if r["performance"] is not None and r["performance"] < 50]
        elif mode == "待改进（50–89）":
            rows = [r for r in rows if r["performance"] is not None and 50 <= r["performance"] < 90]
        elif mode == "良好（≥90）":
            rows = [r for r in rows if r["performance"] is not None and r["performance"] >= 90]
        elif mode == "失败":
            rows = [r for r in rows if r["error"]]
        elif mode == "有实测数据":
            rows = [r for r in rows if r["field_lcp_ms"] is not None]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            url_item = QTableWidgetItem(r["url"])
            url_item.setToolTip(r["url"])
            self.table.setItem(i, 0, url_item)
            scores = [r["performance"], r["accessibility"], r["seo"], r["best_practices"]]
            for j, v in enumerate(scores, start=1):
                item = QTableWidgetItem("—" if v is None else str(v))
                if v is not None:
                    item.setForeground(QColor("#c0392b" if v < 50 else
                                              "#b9770e" if v < 90 else "#1e8449"))
                self.table.setItem(i, j, item)
            self.table.setItem(i, 5, QTableWidgetItem(_fmt_ms(r["lcp_ms"])))
            self.table.setItem(i, 6, QTableWidgetItem(_fmt_num(r["cls"], 3)))
            self.table.setItem(i, 7, QTableWidgetItem(_fmt_ms(r["tbt_ms"])))
            self.table.setItem(i, 8, QTableWidgetItem(_fmt_ms(r["field_lcp_ms"])))
            self.table.setItem(i, 9, QTableWidgetItem(_fmt_num(r["field_cls"], 3)))
            self.table.setItem(i, 10, QTableWidgetItem(_fmt_ms(r["field_inp_ms"])))
            err_item = QTableWidgetItem(r["error"] or "")
            err_item.setToolTip(r["error"] or "")
            self.table.setItem(i, 11, err_item)

    def start(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        key = self.key_edit.text().strip()
        QSettings("IndexChecker", "Audit").setValue("psi_key", key)
        limit = int(self.limit_box.value())
        store = AuditStore()
        try:
            urls = psi_mod.targets(store, self.run_id, limit)
            proxy = psi_mod.run_proxy(store, self.run_id)
        finally:
            store.close()
        if not urls:
            self.summary.setText("这次抓取里没有可测的 200 HTML 页面")
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.summary.setText(f"开始测 {len(urls)} 页，设备：{self.strategy_box.currentText()}"
                             + (f"，代理：{proxy}" if proxy else "，直连") + "…")
        self.worker = PsiWorker(self.run_id, urls, key, self._strategy(),
                                interval=0.5, proxy=proxy, parent=self)
        self.worker.event.connect(self._on_event)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def stop(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.stop_btn.setEnabled(False)

    def _on_event(self, ev: dict) -> None:
        if ev.get("type") == "psi":
            tail = f" · 失败：{ev['error'][:60]}" if ev.get("error") else ""
            self.summary.setText(f"测速中 {ev['done']}/{ev['total']}：{ev['url'][:70]}{tail}")

    def _on_done(self, res: dict) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reload()
        self.summary.setText(f"测完 {res['done']}/{res['total']} 页 · 成功 {res['ok']} · 失败 {res['failed']}"
                             + " · " + self.summary.text())

    def _on_failed(self, msg: str) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.summary.setText(f"测速中断：{msg}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
        super().closeEvent(event)


class GscAuthWorker(QThread):
    """跑一次 SF 同款授权：本机回环 + 浏览器，然后把属性列表拿回来。"""

    connected = Signal(list)
    failed = Signal(str)

    def run(self) -> None:
        try:
            creds = gsc_mod.load_credentials()
            if creds is None:
                creds = gsc_mod.authorize()
            service = gsc_mod.build_service(creds)
            sites = gsc_mod.list_sites(service)
            self.connected.emit(sites)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}：{exc}")


class GscWorker(QThread):
    """串行跑 URL Inspection：一次一个 URL、失败 10 次 × 100ms、配额短路。"""

    event = Signal(dict)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, run_id: int, urls: list[str], sites: list[str],
                 default_site: str, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.urls = list(urls)
        self.sites = list(sites)
        self.default_site = default_site
        self._stop = False

    def run(self) -> None:
        store = None
        try:
            creds = gsc_mod.load_credentials()
            if creds is None:
                raise RuntimeError("没有可用的授权，请先连接 Search Console")
            service = gsc_mod.build_service(creds)
            store = AuditStore()
            res = gsc_mod.run(store, service, self.run_id, self.urls, self.sites,
                              self.default_site, on_event=self.event.emit,
                              should_stop=lambda: self._stop)
            store.flush(force=True)
            self.done.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}：{exc}")
        finally:
            if store is not None:
                store.close()

    def stop(self) -> None:
        self._stop = True


class GscDialog(QDialog):
    """Search Console 页签：URL Inspection 的 20 列，口径与 SF 逐条对齐。"""

    COLS = ["URL", "状态", "Summary", "Coverage", "Crawl Allowed",
            "Indexing Allowed", "Page Fetch", "Crawled As", "Last Crawl", "Days",
            "Google Canonical", "User Canonical", "Mobile Usability",
            "Rich Results", "Rich Types", "Type Errors", "Type Warnings",
            "站点属性", "备注"]

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "total": 0, "ok": 0, "failed": 0,
                              "skipped": 0, "not_indexed": 0, "issues": 0, "rich_bad": 0}
        self.sites: list[str] = []
        self.worker: GscWorker | None = None
        self.auth_worker: GscAuthWorker | None = None
        self.setWindowTitle("Search Console · URL Inspection")
        self.setMinimumSize(1460, 780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.auth_label = QLabel("")
        self.auth_label.setObjectName("Muted")
        bar.addWidget(self.auth_label)
        self.secrets_btn = ghost_button("导入 client_secrets.json")
        self.secrets_btn.setToolTip("Google Cloud 桌面应用下载的 OAuth 客户端 JSON，放到 ~/.index-checker/google/")
        self.secrets_btn.clicked.connect(self.import_secrets)
        bar.addWidget(self.secrets_btn)
        self.connect_btn = primary_button("连接 Search Console")
        self.connect_btn.clicked.connect(self.connect_account)
        bar.addWidget(self.connect_btn)
        bar.addStretch(1)
        lay.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.setSpacing(10)
        bar2.addWidget(QLabel("站点属性"))
        self.site_box = QComboBox()
        self.site_box.setMinimumWidth(300)
        self.site_box.setEditable(True)
        self.site_box.setToolTip("默认属性：URL 匹配不到任何已验证属性时用它（SF 同款回退）")
        bar2.addWidget(self.site_box)
        bar2.addWidget(QLabel("最多"))
        self.limit_box = QSpinBox()
        self.limit_box.setRange(1, 2000)
        self.limit_box.setValue(20)
        bar2.addWidget(self.limit_box)
        bar2.addWidget(QLabel("页"))
        self.start_btn = primary_button("开始检查")
        self.start_btn.clicked.connect(self.start)
        bar2.addWidget(self.start_btn)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.setEnabled(False)
        bar2.addWidget(self.stop_btn)
        lay.addLayout(bar2)

        bar3 = QHBoxLayout()
        bar3.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar3.addWidget(self.summary)
        bar3.addStretch(1)
        bar3.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "未进 Google", "已收录但有问题", "富媒体 Invalid",
                                  "失败", "跳过（配额）"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar3.addWidget(self.filter_box)
        lay.addLayout(bar3)

        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(len(self.COLS) - 1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 300)
        widths = {1: 70, 2: 200, 3: 170, 4: 100, 5: 150, 6: 150, 7: 130, 8: 150,
                  9: 60, 10: 230, 11: 230, 12: 170, 13: 110, 14: 150, 15: 130, 16: 150,
                  17: 210}
        for col, w in widths.items():
            self.table.setColumnWidth(col, w)
        lay.addWidget(self.table, 1)

        note = QLabel("口径对齐 SF：官方 searchconsole v1 的 urlInspection.index.inspect，"
                      "请求体只有 inspectionUrl + siteUrl；一次查一个 URL、并发 1；"
                      "失败重试 10 次 × 100ms；每个属性每天 2000 次配额，超额后不再发请求、"
                      "直接写「Request skipped, quota exceeded」；原始响应整段留档。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self._refresh_auth_label()
        self.reload()

    # ---------------- 授权 ----------------
    def _refresh_auth_label(self) -> None:
        creds = None
        try:
            creds = gsc_mod.load_credentials()
        except Exception:
            creds = None
        self.auth_label.setText("已授权（token 已保存）" if creds else "未授权：先导入 client_secrets.json，再点连接")
        self.site_box.setEnabled(True)

    def import_secrets(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 client_secrets.json", "",
                                              "JSON (*.json)")
        if not path:
            return
        try:
            dst = gsc_mod.import_secrets(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导入失败", f"{type(exc).__name__}：{exc}")
            return
        self.auth_label.setText(f"已导入：{dst}")
        self._refresh_auth_label()

    def connect_account(self) -> None:
        if self.auth_worker is not None and self.auth_worker.isRunning():
            return
        self.connect_btn.setEnabled(False)
        self.auth_label.setText("正在授权：浏览器里完成 Google 登录后，这个窗口会自动继续…")
        self.auth_worker = GscAuthWorker(parent=self)
        self.auth_worker.connected.connect(self._on_connected)
        self.auth_worker.failed.connect(self._on_auth_failed)
        self.auth_worker.start()

    def _on_connected(self, sites: list) -> None:
        self.connect_btn.setEnabled(True)
        self.sites = list(sites or [])
        self.site_box.clear()
        self.site_box.addItems(self.sites)
        saved = str(QSettings("IndexChecker", "Audit").value("gsc_property", ""))
        if saved and saved in self.sites:
            self.site_box.setCurrentText(saved)
        elif self.sites:
            self.site_box.setCurrentText(self.sites[0])
        self.auth_label.setText(f"已连接 · 可用属性 {len(self.sites)} 个")

    def _on_auth_failed(self, msg: str) -> None:
        self.connect_btn.setEnabled(True)
        self.auth_label.setText(f"授权失败：{msg[:120]}")

    # ---------------- 表格 ----------------
    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = gsc_mod.build(store, self.run_id)
        finally:
            store.close()
        d = self.payload
        self.summary.setText(
            f"已查 {d['total']} 页 · 未进 Google {d['not_indexed']} · "
            f"收录但有问题 {d['issues']} · 富媒体 Invalid {d['rich_bad']} · "
            f"失败 {d['failed']} · 跳过 {d['skipped']}")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "未进 Google":
            rows = [r for r in rows if r.get("summary") == "URL is not on Google"]
        elif mode == "已收录但有问题":
            rows = [r for r in rows if r.get("summary") == "URL is on Google, but has issues"]
        elif mode == "富媒体 Invalid":
            rows = [r for r in rows if r.get("rich_verdict") == "Invalid"]
        elif mode == "失败":
            rows = [r for r in rows if r.get("status") == "失败"]
        elif mode == "跳过（配额）":
            rows = [r for r in rows if r.get("status") == "跳过"]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            keys = ["url", "status", "summary", "coverage_state", "crawl_allowed",
                    "indexing_allowed", "page_fetch", "crawled_as", "last_crawl",
                    "days_since", "google_canonical", "user_canonical",
                    "mobile_verdict", "rich_verdict", "rich_types", "rich_errors",
                    "rich_warnings", "site_url", "error"]
            for j, key in enumerate(keys):
                v = r.get(key)
                text = "" if v is None else str(v)
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if j == 1:
                    item.setForeground(QColor(DANGER if text == "失败" else
                                              WARNING if text == "跳过" else SUCCESS))
                elif j == 2 and text.startswith("URL is not on Google"):
                    item.setForeground(QColor(DANGER))
                elif j == 2 and "issues" in text:
                    item.setForeground(QColor(WARNING))
                elif j in (5, 6) and text.startswith("No"):
                    item.setForeground(QColor(DANGER))
                elif j == 13 and text == "Invalid":
                    item.setForeground(QColor(DANGER))
                elif j in (15, 16) and text:
                    item.setForeground(QColor(WARNING))
                self.table.setItem(i, j, item)

    # ---------------- 执行 ----------------
    def start(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        if gsc_mod.load_credentials() is None:
            self.summary.setText("还没有授权：先导入 client_secrets.json 并点「连接 Search Console」")
            return
        if not self.sites:
            self.site_box.currentText().strip() and self.sites.append(self.site_box.currentText().strip())
        default_site = self.site_box.currentText().strip()
        if not default_site:
            self.summary.setText("请先选一个站点属性（点「连接」会自动拉到已验证属性列表）")
            return
        QSettings("IndexChecker", "Audit").setValue("gsc_property", default_site)
        limit = int(self.limit_box.value())
        store = AuditStore()
        try:
            urls = gsc_mod.targets(store, self.run_id, limit)
        finally:
            store.close()
        if not urls:
            self.summary.setText("这次抓取里没有可查的 200 HTML 页面")
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.summary.setText(f"开始查 {len(urls)} 页，默认属性：{default_site}…")
        self.worker = GscWorker(self.run_id, urls, self.sites or [default_site],
                                default_site, parent=self)
        self.worker.event.connect(self._on_event)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def stop(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.stop_btn.setEnabled(False)

    def _on_event(self, ev: dict) -> None:
        if ev.get("type") != "gsc":
            return
        tail = f" · 失败：{ev['error'][:60]}" if ev.get("error") else ""
        if ev.get("notice"):
            tail += " · 配额已满，后续跳过"
        self.summary.setText(f"检查中 {ev['done']}/{ev['total']}：{ev['url'][:70]}{tail}")

    def _on_done(self, res: dict) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reload()
        self.summary.setText(f"查完 {res['done']}/{res['total']} 页 · 成功 {res['ok']} · "
                             f"失败 {res['failed']} · 跳过 {res['skipped']} ｜ "
                             + self.summary.text())

    def _on_failed(self, msg: str) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.summary.setText(f"检查中断：{msg}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
        super().closeEvent(event)


class GscSaWorker(QThread):
    """拉取 Search Analytics 报告（dimensions=["page"]，25000 一页翻完）。"""

    page = Signal(dict)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, run_id: int, site: str, start: str, end: str,
                 search_type: str, device: str, country: str, query: str,
                 operator: str, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.site = site
        self.start_date = start
        self.end_date = end
        self.search_type = search_type
        self.device = device
        self.country = country
        self.query = query
        self.operator = operator
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        store = None
        try:
            creds = gsc_mod.load_credentials()
            if creds is None:
                raise RuntimeError("没有可用的授权，请先连接 Search Console")
            service = gsc_mod.build_service(creds)
            store = AuditStore()
            res = gsc_mod.run_sa(store, service, self.run_id, self.site,
                                 self.start_date, self.end_date, self.search_type, self.device,
                                 self.country, self.query, self.operator,
                                 on_page=self.page.emit,
                                 should_stop=lambda: self._stop)
            store.flush(force=True)
            self.done.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}：{exc}")
        finally:
            if store is not None:
                store.close()


class GscSaDialog(QDialog):
    """Search Analytics 页签：Clicks / Impressions / CTR / Position，按页面一行。"""

    COLS = ["URL", "Clicks", "Impressions", "CTR", "平均排名", "HTTP", "页面标题"]

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "total": 0, "clicks": 0, "impressions": 0,
                              "ctr": 0, "avg_pos": 0, "with_clicks": 0,
                              "pages": 0, "no_data": 0}
        self.sites: list[str] = []
        self.worker: GscSaWorker | None = None
        self.auth_worker: GscAuthWorker | None = None
        self.setWindowTitle("Search Console · Search Analytics")
        self.setMinimumSize(1360, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.auth_label = QLabel("")
        self.auth_label.setObjectName("Muted")
        bar.addWidget(self.auth_label)
        self.connect_btn = ghost_button("连接 / 刷新属性")
        self.connect_btn.clicked.connect(self.connect_account)
        bar.addWidget(self.connect_btn)
        bar.addStretch(1)
        lay.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.setSpacing(10)
        bar2.addWidget(QLabel("属性"))
        self.site_box = QComboBox()
        self.site_box.setEditable(True)
        self.site_box.setMinimumWidth(300)
        bar2.addWidget(self.site_box)
        bar2.addWidget(QLabel("最近"))
        self.days_box = QSpinBox()
        self.days_box.setRange(1, 480)
        self.days_box.setValue(28)
        bar2.addWidget(self.days_box)
        bar2.addWidget(QLabel("天"))
        bar2.addWidget(QLabel("类型"))
        self.type_box = QComboBox()
        self.type_box.addItems(["全部", "网页", "图片", "视频", "新闻", "Discover"])
        bar2.addWidget(self.type_box)
        bar2.addWidget(QLabel("设备"))
        self.dev_box = QComboBox()
        self.dev_box.addItems(["全部", "桌面", "移动", "平板"])
        bar2.addWidget(self.dev_box)
        lay.addLayout(bar2)

        bar3 = QHBoxLayout()
        bar3.setSpacing(10)
        bar3.addWidget(QLabel("国家"))
        self.country_edit = QLineEdit()
        self.country_edit.setPlaceholderText("ISO-3，如 CHN，留空=全部")
        self.country_edit.setMaximumWidth(180)
        bar3.addWidget(self.country_edit)
        bar3.addWidget(QLabel("关键词过滤"))
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("留空=不按关键词过滤")
        bar3.addWidget(self.query_edit, 1)
        self.op_box = QComboBox()
        self.op_box.addItems(["包含", "不包含", "等于"])
        bar3.addWidget(self.op_box)
        self.start_btn = primary_button("拉取报告")
        self.start_btn.clicked.connect(self.start)
        bar3.addWidget(self.start_btn)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.setEnabled(False)
        bar3.addWidget(self.stop_btn)
        lay.addLayout(bar3)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)
        bar4 = QHBoxLayout()
        bar4.setSpacing(10)
        bar4.addStretch(1)
        bar4.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "有点击", "无点击有曝光", "前 10 名", "无数据页"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar4.addWidget(self.filter_box)
        lay.addLayout(bar4)

        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(len(self.COLS) - 1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 430)
        for col in range(1, len(self.COLS) - 1):
            self.table.setColumnWidth(col, 110)
        lay.addWidget(self.table, 1)

        note = QLabel("口径对齐 SF：POST /webmasters/v3/sites/{site}/searchAnalytics/query，"
                      "dimensions 固定 [\"page\"]、rowLimit 25000、startRow 翻页；"
                      "类型不是「全部」才带 searchType；设备 / 国家 / 关键词过滤合并进同一个 "
                      "dimensionFilterGroups。GSC 数据有 2 天延迟，结束日期默认取今天减 2 天。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self._refresh_auth_label()
        self.reload()

    def _refresh_auth_label(self) -> None:
        try:
            ok = gsc_mod.load_credentials() is not None
        except Exception:
            ok = False
        self.auth_label.setText("已授权" if ok else "未授权：先到「GSC 收录」里导入 client_secrets.json 并连接")
        self.connect_btn.setEnabled(True)

    def connect_account(self) -> None:
        if self.auth_worker is not None and self.auth_worker.isRunning():
            return
        self.connect_btn.setEnabled(False)
        self.auth_label.setText("正在连接…")
        self.auth_worker = GscAuthWorker(parent=self)
        self.auth_worker.connected.connect(self._on_connected)
        self.auth_worker.failed.connect(self._on_auth_failed)
        self.auth_worker.start()

    def _on_connected(self, sites: list) -> None:
        self.connect_btn.setEnabled(True)
        self.sites = list(sites or [])
        self.site_box.clear()
        self.site_box.addItems(self.sites)
        saved = str(QSettings("IndexChecker", "Audit").value("gsc_property", ""))
        if saved and saved in self.sites:
            self.site_box.setCurrentText(saved)
        elif self.sites:
            self.site_box.setCurrentText(self.sites[0])
        self.auth_label.setText(f"已连接 · 可用属性 {len(self.sites)} 个")

    def _on_auth_failed(self, msg: str) -> None:
        self.connect_btn.setEnabled(True)
        self.auth_label.setText(f"连接失败：{msg[:120]}")

    def _range(self) -> tuple[str, str]:
        from datetime import date, timedelta

        end = date.today() - timedelta(days=2)
        start = end - timedelta(days=int(self.days_box.value()) - 1)
        return start.isoformat(), end.isoformat()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = gsc_mod.build_sa(store, self.run_id)
        finally:
            store.close()
        d = self.payload
        self.summary.setText(
            f"有数据 {d['total']} 页 · 点击 {d['clicks']} · 曝光 {d['impressions']} · "
            f"CTR {d['ctr']}% · 平均排名 {d['avg_pos']} · 无数据 {d['no_data']} 页")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "有点击":
            rows = [r for r in rows if (r["clicks"] or 0) > 0]
        elif mode == "无点击有曝光":
            rows = [r for r in rows if (r["clicks"] or 0) == 0 and (r["impressions"] or 0) > 0]
        elif mode == "前 10 名":
            rows = [r for r in rows if 0 < (r["position"] or 0) <= 10]
        elif mode == "无数据页":
            store = AuditStore()
            try:
                urls = gsc_mod.sa_targets(store, self.run_id)
            finally:
                store.close()
            seen = {r["url"] for r in self.payload["rows"]}
            rows = [{"url": u, "clicks": 0, "impressions": 0, "ctr": 0,
                     "position": 0, "http_status": "", "title": ""}
                    for u in urls if u not in seen]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            url_item = QTableWidgetItem(str(r.get("url") or ""))
            url_item.setToolTip(str(r.get("url") or ""))
            self.table.setItem(i, 0, url_item)
            self.table.setItem(i, 1, QTableWidgetItem(f"{int(r.get('clicks') or 0)}"))
            self.table.setItem(i, 2, QTableWidgetItem(f"{int(r.get('impressions') or 0)}"))
            ctr = (r.get("ctr") or 0) * 100
            self.table.setItem(i, 3, QTableWidgetItem(f"{ctr:.2f}%"))
            pos = r.get("position") or 0
            pos_item = QTableWidgetItem(f"{pos:.1f}" if pos else "—")
            if 0 < pos <= 3:
                pos_item.setForeground(QColor(SUCCESS))
            elif 0 < pos <= 10:
                pos_item.setForeground(QColor(WARNING))
            self.table.setItem(i, 4, pos_item)
            self.table.setItem(i, 5, QTableWidgetItem(str(r.get("http_status") or "")))
            title_item = QTableWidgetItem(str(r.get("title") or ""))
            title_item.setToolTip(str(r.get("title") or ""))
            self.table.setItem(i, 6, title_item)

    def start(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        if gsc_mod.load_credentials() is None:
            self.summary.setText("还没有授权：先到「GSC 收录」里导入 client_secrets.json 并连接")
            return
        site = self.site_box.currentText().strip()
        if not site:
            self.summary.setText("请先选一个站点属性（点「连接 / 刷新属性」可拉取列表）")
            return
        start, end = self._range()
        type_map = {"全部": "", "网页": "web", "图片": "image", "视频": "video",
                    "新闻": "news", "Discover": "discover"}
        dev_map = {"全部": "", "桌面": "DESKTOP", "移动": "MOBILE", "平板": "TABLET"}
        op_map = {"包含": "", "不包含": "notContains", "等于": "equals"}
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.summary.setText(f"拉取 {site} · {start} ~ {end} …")
        self.worker = GscSaWorker(self.run_id, site, start, end,
                                  type_map[self.type_box.currentText()],
                                  dev_map[self.dev_box.currentText()],
                                  self.country_edit.text().strip().upper(),
                                  self.query_edit.text().strip(),
                                  op_map[self.op_box.currentText()], parent=self)
        self.worker.page.connect(self._on_page)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def stop(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.stop_btn.setEnabled(False)

    def _on_page(self, ev: dict) -> None:
        self.summary.setText(f"拉取中：已收 {ev.get('fetched', 0)} 行…")

    def _on_done(self, res: dict) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reload()
        self.summary.setText(f"拉完 {res['rows']} 页 · 点击 {res['clicks']} · "
                             f"曝光 {res['impressions']} ｜ " + self.summary.text())

    def _on_failed(self, msg: str) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.summary.setText(f"拉取失败：{msg}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
        super().closeEvent(event)


class MetaKeywordsDialog(QDialog):
    """Meta 关键词页签：每页关键词串 / 个数 / 同组重复，以及全站关键词频次。"""

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "top": [], "pages": 0, "has": 0,
                              "missing": 0, "dup_pages": 0, "distinct": 0}
        self.setWindowTitle("Meta 关键词")
        self.setMinimumSize(1200, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "有关键词", "没有关键词", "同组重复", "关键词 5 个以上"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        lay.addLayout(bar)

        tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["URL", "关键词个数", "关键词", "同组页数"])
        page_tab = QWidget()
        pl = QVBoxLayout(page_tab)
        pl.setContentsMargins(0, 8, 0, 0)
        pl.addWidget(self.table)
        tabs.addTab(page_tab, "页面")

        self.kw_table = QTableWidget(0, 2)
        self.kw_table.setHorizontalHeaderLabels(["关键词", "出现页数"])
        kw_tab = QWidget()
        kl = QVBoxLayout(kw_tab)
        kl.setContentsMargins(0, 8, 0, 0)
        kl.addWidget(self.kw_table)
        tabs.addTab(kw_tab, "全站关键词")

        for tb in (self.table, self.kw_table):
            tb.verticalHeader().setVisible(False)
            tb.setEditTriggers(QAbstractItemView.NoEditTriggers)
            tb.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for col, w in ((1, 96), (3, 110)):
            self.table.setColumnWidth(col, w)
        self.kw_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.kw_table.setColumnWidth(1, 120)

        note = QLabel("meta keywords 已不被 Google / Bing 作为排名依据，这里只做盘点："
                      "哪些页写了、写了多少个、哪些页用了完全相同的关键词组、全站哪些词被反复使用。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = metakeywords_mod.build(store, self.run_id)
        finally:
            store.close()
        d = self.payload
        self.summary.setText(
            f"{d["pages"]} 页 · 有关键词 {d["has"]} · 没有 {d["missing"]} · "
            f"同组重复 {d["dup_pages"]} · 全站不同关键词 {d["distinct"]}")
        self._fill()
        self._fill_kw()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "有关键词":
            rows = [r for r in rows if r["count"]]
        elif mode == "没有关键词":
            rows = [r for r in rows if not r["count"]]
        elif mode == "同组重复":
            rows = [r for r in rows if r["dup"]]
        elif mode == "关键词 5 个以上":
            rows = [r for r in rows if r["count"] > 5]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            url_item = QTableWidgetItem(r["url"])
            url_item.setToolTip(r["url"])
            self.table.setItem(i, 0, url_item)
            self.table.setItem(i, 1, QTableWidgetItem(str(r["count"]) if r["count"] else "—"))
            kw_item = QTableWidgetItem(", ".join(r["keywords"]) if r["keywords"] else "—")
            kw_item.setToolTip(r["raw"])
            self.table.setItem(i, 2, kw_item)
            self.table.setItem(i, 3, QTableWidgetItem(str(r["dup"]) if r["dup"] else ""))

    def _fill_kw(self) -> None:
        top = self.payload["top"]
        self.kw_table.setRowCount(len(top))
        for i, r in enumerate(top):
            self.kw_table.setItem(i, 0, QTableWidgetItem(r["keyword"]))
            self.kw_table.setItem(i, 1, QTableWidgetItem(str(r["pages"])))


class ExternalDialog(QDialog):
    """外链页签：站外链接按目标 URL 聚合，看链出去多少、谁链的、有没有 nofollow。"""

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "hosts": [], "urls": 0, "domains": 0,
                              "links": 0, "nofollow": 0}
        self.setWindowTitle("外链")
        self.setMinimumSize(1180, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "带 nofollow", "只链了一次", "多页都链"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["目标 URL", "域名", "链接数", "来源页数", "nofollow", "锚文本示例"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, w in ((1, 200), (2, 80), (3, 90), (4, 90), (5, 240)):
            self.table.setColumnWidth(col, w)
        lay.addWidget(self.table, 1)

        note = QLabel("外链只统计被抓页面上指向站外的链接（含 nofollow，不受抓取时是否跟随 rel 影响），"
                      "不进内链图、不参与「内链权重」；同一 URL 被多页链接会合并计数。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = external_mod.build(store, self.run_id)
        finally:
            store.close()
        d = self.payload
        self.summary.setText(
            f"{d["urls"]} 个外链 URL · {d["domains"]} 个域名 · {d["links"]} 条链接"
            f"（nofollow {d["nofollow"]} 条）")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "带 nofollow":
            rows = [r for r in rows if r["nofollow"]]
        elif mode == "只链了一次":
            rows = [r for r in rows if r["links"] == 1]
        elif mode == "多页都链":
            rows = [r for r in rows if r["pages"] > 1]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            url_item = QTableWidgetItem(r["url"])
            url_item.setToolTip(r["url"])
            self.table.setItem(i, 0, url_item)
            self.table.setItem(i, 1, QTableWidgetItem(r["host"]))
            self.table.setItem(i, 2, QTableWidgetItem(str(r["links"])))
            self.table.setItem(i, 3, QTableWidgetItem(str(r["pages"])))
            self.table.setItem(i, 4, QTableWidgetItem(str(r["nofollow"])))
            anchor_item = QTableWidgetItem(r["anchor"])
            anchor_item.setToolTip(r["anchor"])
            self.table.setItem(i, 5, anchor_item)


class LinkScoreDialog(QDialog):
    """内链权重：PageRank(d=0.85) 归一化到 0-100，看谁在站内“被投票”最多。"""

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "pages": 0, "edges": 0, "damping": linkrank_mod.DAMPING}
        self.setWindowTitle("内链权重")
        self.setMinimumSize(1060, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "零内链", "前 20"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["排名", "URL", "内链数", "权重", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 90)
        self.table.setColumnWidth(4, 80)
        lay.addWidget(self.table, 1)

        note = QLabel("权重 = PageRank(damping 0.85) 线性映射到 0-100，最高分页记 100；"
                      "nofollow 链接与站外链接不计入，同页重复链接只算一条边。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = linkrank_mod.build(store, self.run_id)
        finally:
            store.close()
        self.summary.setText(
            f"{self.payload['pages']} 页 · {self.payload['edges']} 条内链 · "
            f"damping {self.payload['damping']}")
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        rows = self.payload["rows"]
        if mode == "零内链":
            rows = [r for r in rows if r["inlinks"] == 0]
        elif mode == "前 20":
            rows = rows[:20]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(str(r["rank"])))
            self.table.setItem(i, 1, QTableWidgetItem(r["url"]))
            self.table.setItem(i, 2, QTableWidgetItem(str(r["inlinks"])))
            item = QTableWidgetItem(f"{r['score']:.1f}")
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(i, 3, item)
            self.table.setItem(i, 4, QTableWidgetItem(str(r["status"])))


class SerpPreviewDialog(QDialog):
    """SERP 摘要预览：按像素上限截断后的 Google 桌面结果卡片。"""

    def __init__(self, run_id: int, parent=None) -> None:
        super().__init__(parent)
        self.run_id = int(run_id)
        self.rows: list[dict] = []
        self.setWindowTitle("SERP 摘要预览")
        self.setMinimumSize(1280, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "标题被截断", "描述被截断", "两者都被截断"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        lay.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setMinimumWidth(300)
        self.list.setMaximumWidth(400)
        self.list.currentRowChanged.connect(self._show)
        body.addWidget(self.list)

        self.card = QFrame()
        self.card.setObjectName("Panel")
        self.card.setAttribute(Qt.WA_StyledBackground, True)
        self.card.setFixedWidth(620)
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(24, 22, 24, 22)
        cl.setSpacing(8)
        self.url_label = QLabel("")
        self.url_label.setObjectName("SerpUrl")
        self.title_label = QLabel("")
        self.title_label.setWordWrap(True)
        self.title_label.setObjectName("SerpTitle")
        self.desc_label = QLabel("")
        self.desc_label.setWordWrap(True)
        self.desc_label.setObjectName("SerpDesc")
        self.badge = QLabel("")
        self.badge.setWordWrap(True)
        self.badge.setObjectName("Muted")
        cl.addWidget(self.url_label)
        cl.addWidget(self.title_label)
        cl.addWidget(self.desc_label)
        cl.addSpacing(6)
        cl.addWidget(self.badge)
        cl.addStretch(1)
        body.addWidget(self.card, 0, Qt.AlignTop)

        raw_box = QFrame()
        raw_box.setObjectName("Panel")
        raw_box.setAttribute(Qt.WA_StyledBackground, True)
        raw_box.setMinimumWidth(280)
        rl = QVBoxLayout(raw_box)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(6)
        cap = QLabel("原始值（未截断）")
        cap.setObjectName("Muted")
        rl.addWidget(cap)
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setPlaceholderText("title / meta description 原文")
        rl.addWidget(self.raw, 1)
        body.addWidget(raw_box, 1)
        lay.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.rows = serp_mod.rows_for(store, self.run_id)
        finally:
            store.close()
        self._fill()

    def _fill(self) -> None:
        mode = self.filter_box.currentText()
        self._keep_idx: list[int] = []
        keep = []
        for i, r in enumerate(self.rows):
            if mode == "标题被截断" and not r["title_cut"]:
                continue
            if mode == "描述被截断" and not r["desc_cut"]:
                continue
            if mode == "两者都被截断" and not (r["title_cut"] and r["desc_cut"]):
                continue
            keep.append(r)
            self._keep_idx.append(i)
        self.list.blockSignals(True)
        self.list.clear()
        for i in self._keep_idx:
            item = QListWidgetItem(self.rows[i]["url"])
            item.setData(Qt.UserRole, i)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.summary.setText(
            f"{len(keep)} / {len(self.rows)} 页 · 标题上限 {serp_mod.TITLE_MAX_PX}px · "
            f"描述上限 {serp_mod.DESC_MAX_PX}px")
        if keep:
            self.list.setCurrentRow(0)
        else:
            self.url_label.setText("")
            self.title_label.setText("（没有符合条件的页面）")
            self.desc_label.setText("")
            self.badge.setText("")
            self.raw.setPlainText("")

    def _show(self, row: int) -> None:
        if row < 0 or row >= self.list.count():
            return
        idx = self.list.item(row).data(Qt.UserRole)
        r = self.rows[idx] if isinstance(idx, int) else None
        if r is None:
            return
        self.url_label.setText(r["display_url"])
        self.title_label.setText(r["title_shown"] or "（无标题）")
        self.desc_label.setText(r["desc_shown"] or "（无描述）")
        t = (f"标题截断于第 {r['title_keep']} 字（{r['title_px']}px / 上限 {r['title_max']}px）"
             if r["title_cut"] else f"标题完整（{r['title_px']}px / 上限 {r['title_max']}px）")
        d = (f"描述截断于第 {r['desc_keep']} 字（{r['desc_px']}px / 上限 {r['desc_max']}px）"
             if r["desc_cut"] else f"描述完整（{r['desc_px']}px / 上限 {r['desc_max']}px）")
        self.badge.setText(t + " ｜ " + d)
        self.raw.setPlainText(f"标题：{r['title_full']}\n描述：{r['desc_full']}")


class TextSuggestDialog(QDialog):
    """标题 / 描述改写建议：按 SF 像素阈值判定，给出截断位置与可直接用的替代文案。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "counts": {}, "total_pages": 0}
        self.setWindowTitle("标题 / 描述改写建议")
        self.setMinimumSize(1180, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("品牌后缀"))
        self.brand_edit = QLineEdit("")
        self.brand_edit.setPlaceholderText("可留空，如「住好房」")
        self.brand_edit.setMaximumWidth(220)
        bar.addWidget(self.brand_edit)
        self.refresh_btn = ghost_button("重新生成")
        self.refresh_btn.clicked.connect(self.reload)
        bar.addWidget(self.refresh_btn)
        bar.addSpacing(12)
        bar.addWidget(QLabel("只看"))
        self.filter_box = QComboBox()
        self.filter_box.addItems(["全部", "标题缺失", "标题过长", "标题像素宽度过长",
                                  "标题过短", "描述缺失", "描述过长",
                                  "描述像素宽度过长", "描述过短"])
        self.filter_box.currentTextChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.filter_box)
        bar.addStretch(1)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        bar.addWidget(self.csv_btn)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["页面", "规则", "现状", "建议文本", "建议宽度", "说明"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 270)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 110)
        self.table.setColumnWidth(4, 90)
        self.table.setColumnWidth(5, 230)
        self.table.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = analyze_text(store, self.run_id, brand=self.brand_edit.text().strip())
        finally:
            store.close()
        counts = self.payload["counts"]
        self.summary.setText(
            f"扫描 {self.payload['total_pages']} 个可索引页面，命中 "
            f"{sum(counts.values())} 条："
            f"标题 缺失 {counts['标题缺失']} / 过长 {counts['标题过长']} / 像素超宽 "
            f"{counts['标题像素宽度过长']} / 过短 {counts['标题过短']}；"
            f"描述 缺失 {counts['描述缺失']} / 过长 {counts['描述过长']} / 像素超宽 "
            f"{counts['描述像素宽度过长']} / 过短 {counts['描述过短']}。"
            "阈值：标题 200–561px、30–60 字；描述 400–985px、70–155 字"
        )
        self._fill()

    def _rows(self) -> list[tuple[str, dict]]:
        want = self.filter_box.currentText()
        out: list[tuple[str, dict]] = []
        for res in self.payload["rows"]:
            for item in res["items"]:
                if want != "全部" and item["rule"] != want:
                    continue
                out.append((res["url"], item))
        return out

    def _fill(self) -> None:
        rows = self._rows()
        self.table.setRowCount(0)
        for url, item in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            url_item = QTableWidgetItem(url)
            url_item.setToolTip(url)
            self.table.setItem(r, 0, url_item)
            rule_item = QTableWidgetItem(item["rule"])
            rule_item.setForeground(QColor(WARNING))
            self.table.setItem(r, 1, rule_item)
            self.table.setItem(r, 2, QTableWidgetItem(f"{item['px']}px / {item['chars']} 字"))
            self.table.setItem(r, 3, QTableWidgetItem(item["suggestion"]))
            self.table.setItem(r, 4, QTableWidgetItem(f"{item['suggestion_px']}px"))
            note = item["note"]
            self.table.setItem(r, 5, QTableWidgetItem(note))

    def _open(self, item: QTableWidgetItem) -> None:
        cell = self.table.item(item.row(), 0)
        if cell and cell.text():
            QDesktopServices.openUrl(QUrl(cell.text()))

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出标题描述建议", "标题描述建议.csv",
                                             "CSV 文件 (*.csv)")
        if not path:
            return
        export_text_csv(self.payload, path)
        self.summary.setText(f"已导出 {sum(len(r['items']) for r in self.payload['rows'])} 条 → {path}")


class SitemapCovDialog(QDialog):
    """Sitemap 覆盖率：声明 URL 与实际抓取结果的双向差集，可现场拉 sitemap 对比。"""

    def __init__(self, run_id: int, parent=None, site: str = ""):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.site = site
        self.setWindowTitle("Sitemap 覆盖率")
        self.setMinimumSize(1000, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Sitemap 地址"))
        self.src_edit = QLineEdit("")
        self.src_edit.setPlaceholderText("不填则只对比本次抓取已记录的 Sitemap")
        if site:
            self.src_edit.setText(site.rstrip("/") + "/sitemap.xml")
        row.addWidget(self.src_edit, 1)
        self.fetch_btn = ghost_button("拉取并对比")
        self.fetch_btn.clicked.connect(self._fetch)
        row.addWidget(self.fetch_btn)
        lay.addLayout(row)

        self.tabs = QTabWidget()
        self.undeclared = self._make_table(["URL", "状态"])
        self.missing = self._make_table(["Sitemap 里的 URL", "原因"])
        self.blocked = self._make_table(["Sitemap 里的 URL", "状态", "原因"])
        self.tabs.addTab(self.undeclared, "抓到但未声明")
        self.tabs.addTab(self.missing, "声明但未抓到")
        self.tabs.addTab(self.blocked, "声明但不可索引")
        lay.addWidget(self.tabs, 1)

        self.files_label = QLabel("")
        self.files_label.setObjectName("Muted")
        self.files_label.setWordWrap(True)
        lay.addWidget(self.files_label)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        store = AuditStore()
        try:
            self._render(sitemap_coverage(store, self.run_id))
        finally:
            store.close()

    def _make_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 520)
        table.itemDoubleClicked.connect(lambda item: QDesktopServices.openUrl(
            QUrl(table.item(item.row(), 0).text())))
        return table

    def _fill(self, table: QTableWidget, rows: list[list[str]]) -> None:
        table.setRowCount(0)
        for cells in rows:
            r = table.rowCount()
            table.insertRow(r)
            for c, text in enumerate(cells):
                table.setItem(r, c, QTableWidgetItem(str(text)))

    def _render(self, data: dict) -> None:
        st = data["stats"]
        if st["declared"]:
            rate = st["both"] / st["declared"] * 100
            self.summary.setText(
                f"Sitemap 声明 {st['declared']} 条，其中 {st['both']} 条抓到且可索引（{rate:.0f}%）；"
                f"站内可索引 HTML 共 {st['indexable_pages']} 个，"
                f"{st['crawled_missing']} 个没进 Sitemap")
        else:
            self.summary.setText("这次抓取没有 Sitemap 记录：填地址后点「拉取并对比」，"
                                 "或先用 Sitemap 方式抓一次")
        self._fill(self.undeclared, [[r["url"], r["status"]] for r in data["crawled_missing"]])
        self._fill(self.missing, [[r["url"], r["reason"]] for r in data["declared_missing"]])
        self._fill(self.blocked, [[r["url"], r["status"], r["reason"]]
                                  for r in data["declared_blocked"]])
        self.tabs.setTabText(0, f"抓到但未声明 {len(data['crawled_missing'])}")
        self.tabs.setTabText(1, f"声明但未抓到 {len(data['declared_missing'])}")
        self.tabs.setTabText(2, f"声明但不可索引 {len(data['declared_blocked'])}")

    def _fetch(self) -> None:
        url = self.src_edit.text().strip()
        if not url:
            return
        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("拉取中…")
        try:
            urls_, files = fetch_sitemaps(url)
        finally:
            self.fetch_btn.setEnabled(True)
            self.fetch_btn.setText("拉取并对比")
        store = AuditStore()
        try:
            data = sitemap_coverage(store, self.run_id, extra_urls=urls_)
        finally:
            store.close()
        self._render(data)
        detail = "；".join(f"{Path(f['url']).name or f['url']} {f['status']} · {f['urls']} 条"
                          for f in files[:8])
        self.files_label.setText(f"拉了 {len(files)} 个 Sitemap 文件，共 {len(urls_)} 条 URL：{detail}")


class DupGroupDialog(QDialog):
    """重复内容分组：按完全相同 / 近似重复把页面聚成组，点组看成员。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("重复内容分组")
        self.setMinimumSize(980, 660)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        store = AuditStore()
        try:
            data = build_dup_groups(store, run_id)
        finally:
            store.close()
        self._groups = data["groups"]

        self.summary = QLabel(
            f"{data['pages']} 个页面中，{data['compared']} 个参与相似度比较；"
            f"聚成 {len(self._groups)} 组（阈值 {int(round(data['threshold'] * 100))}%）")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        split = QHBoxLayout()
        split.setSpacing(12)
        self.groups_table = QTableWidget(0, 4)
        self.groups_table.setHorizontalHeaderLabels(["组 / 类型", "页面数", "相似度", "代表页面"])
        self.groups_table.verticalHeader().setVisible(False)
        self.groups_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.groups_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.groups_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.groups_table.horizontalHeader().setStretchLastSection(True)
        self.groups_table.setColumnWidth(0, 150)
        self.groups_table.setColumnWidth(1, 70)
        self.groups_table.setColumnWidth(2, 70)
        self.groups_table.itemSelectionChanged.connect(self._on_group)
        for idx, g in enumerate(self._groups, 1):
            row = self.groups_table.rowCount()
            self.groups_table.insertRow(row)
            self.groups_table.setItem(row, 0, QTableWidgetItem(f"第 {idx} 组 · {g['kind']}"))
            self.groups_table.setItem(row, 1, QTableWidgetItem(str(g["size"])))
            self.groups_table.setItem(row, 2, QTableWidgetItem(f"{g['sim'] * 100:.0f}%"))
            item = QTableWidgetItem(g["rep_title"] or g["rep_url"])
            item.setToolTip(g["rep_url"])
            self.groups_table.setItem(row, 3, item)
        split.addWidget(self.groups_table, 2)

        self.members_table = QTableWidget(0, 4)
        self.members_table.setHorizontalHeaderLabels(["URL", "标题", "字数", "可索引"])
        self.members_table.verticalHeader().setVisible(False)
        self.members_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.members_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.members_table.setSelectionMode(QAbstractItemView.SingleSelection)
        members_head = self.members_table.horizontalHeader()
        members_head.setSectionResizeMode(1, QHeaderView.Stretch)
        self.members_table.setColumnWidth(0, 330)
        self.members_table.setColumnWidth(2, 64)
        self.members_table.setColumnWidth(3, 64)
        self.members_table.itemDoubleClicked.connect(self._open_member)
        split.addWidget(self.members_table, 3)
        lay.addLayout(split, 1)

        if self._groups:
            self.groups_table.selectRow(0)
        else:
            self.summary.setText("没有重复内容：参与比较的页面相似度都低于阈值")

        row = QHBoxLayout()
        row.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)

    def _on_group(self) -> None:
        rows = self.groups_table.selectionModel().selectedRows()
        if not rows:
            return
        group = self._groups[rows[0].row()]
        self.members_table.setRowCount(0)
        for m in group["urls"]:
            r = self.members_table.rowCount()
            self.members_table.insertRow(r)
            url_item = QTableWidgetItem(m["url"])
            url_item.setToolTip(m["url"])
            self.members_table.setItem(r, 0, url_item)
            self.members_table.setItem(r, 1, QTableWidgetItem(m["title"]))
            self.members_table.setItem(r, 2, QTableWidgetItem(str(m["words"])))
            self.members_table.setItem(r, 3, QTableWidgetItem("是" if m["indexable"] else "否"))

    def _open_member(self, item: QTableWidgetItem) -> None:
        cell = self.members_table.item(item.row(), 0)
        if cell and cell.text():
            QDesktopServices.openUrl(QUrl(cell.text()))


class StructureDialog(QDialog):
    """站点结构：把 URL 路径折成目录树，看哪一层页面多、问题集中。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("站点结构")
        self.setMinimumSize(760, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        store = AuditStore()
        try:
            pages = store.all_pages(run_id)
            issue_counts = dict(store.conn.execute(
                "SELECT url, COUNT(*) FROM audit_issues WHERE run_id=? GROUP BY url", (run_id,)).fetchall())
        finally:
            store.close()

        tree = structure_tree(pages, issue_counts)

        self.summary = QLabel(f"共 {len(pages)} 个页面，按路径层级折叠")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["目录 / 页面", "页面数", "问题数"])
        self.tree.setColumnWidth(0, 520)
        self.tree.setAlternatingRowColors(False)
        lay.addWidget(self.tree, 1)

        self._fill(None, tree["__children"])
        row = QHBoxLayout()
        row.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)

    def _fill(self, parent: QTreeWidgetItem | None, children: dict[str, dict]) -> None:
        for name in sorted(children, key=lambda k: (-children[k]["__count"], k)):
            node = children[name]
            label = "首页（/）" if name == "/" else name
            item = QTreeWidgetItem([label, str(node["__count"]), str(node["__issues"])])
            if node["__url"]:
                item.setToolTip(0, node["__url"])
            if node["__issues"]:
                item.setForeground(2, QColor(WARNING))
            if parent is None:
                self.tree.addTopLevelItem(item)
            else:
                parent.addChild(item)
            if node["__children"]:
                self._fill(item, node["__children"])


class SegmentsDialog(QDialog):
    """分段：自定义 URL 正则规则，分组看规模与问题，可导出 Excel。"""

    def __init__(self, run_id: int, parent=None, settings: QSettings | None = None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self._settings = settings or QSettings("IndexChecker", "IndexChecker")
        self.setWindowTitle("分段分析")
        self.setMinimumSize(880, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        hint = QLabel("按 URL 正则分组，先命中先算；没命中任何规则的归到「未分组」。")
        hint.setObjectName("Muted")
        lay.addWidget(hint)

        self.rules_table = QTableWidget(0, 2)
        self.rules_table.setHorizontalHeaderLabels(["分段名称", "URL 正则"])
        self.rules_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.rules_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.rules_table.setMinimumHeight(150)
        lay.addWidget(self.rules_table)

        bar = QHBoxLayout()
        for label, slot in [("添加一行", self.add_row), ("删除选中", self.del_row),
                            ("恢复默认", self.reset_rules)]:
            btn = ghost_button(label)
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        bar.addStretch(1)
        run_btn = primary_button("运行分段")
        run_btn.clicked.connect(self.run_segments)
        exp = ghost_button("导出 Excel")
        exp.clicked.connect(self.export)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        bar.addWidget(exp)
        bar.addWidget(run_btn)
        bar.addWidget(close)
        lay.addLayout(bar)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        self.result = QTableWidget(0, 8)
        self.result.setHorizontalHeaderLabels(
            ["分段", "URL 数", "可索引", "错误页", "问题数", "高", "中", "低"])
        self.result.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.result.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.result, 1)

        self._load_saved()

    def _load_saved(self) -> None:
        from core.audit.segments import DEFAULT_SEGMENTS, coerce_segment_rules

        raw = self._settings.value("audit/segments", "")
        rules = []
        if raw:
            try:
                rules = coerce_segment_rules(json.loads(raw))
            except Exception:
                rules = []
        self._set_rules(rules or DEFAULT_SEGMENTS)

    def _set_rules(self, rules) -> None:
        self.rules_table.setRowCount(0)
        for r in rules:
            self.add_row(r.get("name", ""), r.get("regex", ""))

    def add_row(self, name: str = "", expr: str = "") -> None:
        row = self.rules_table.rowCount()
        self.rules_table.insertRow(row)
        self.rules_table.setItem(row, 0, QTableWidgetItem(str(name)))
        self.rules_table.setItem(row, 1, QTableWidgetItem(str(expr)))

    def del_row(self) -> None:
        rows = sorted({i.row() for i in self.rules_table.selectedIndexes()}, reverse=True)
        if not rows and self.rules_table.rowCount():
            rows = [self.rules_table.rowCount() - 1]
        for row in rows:
            self.rules_table.removeRow(row)

    def reset_rules(self) -> None:
        from core.audit.segments import DEFAULT_SEGMENTS

        self._set_rules(DEFAULT_SEGMENTS)

    def rules(self) -> list[dict]:
        from core.audit.segments import coerce_segment_rules

        out = []
        for row in range(self.rules_table.rowCount()):
            name_item = self.rules_table.item(row, 0)
            expr_item = self.rules_table.item(row, 1)
            out.append({"name": (name_item.text() if name_item else "").strip(),
                        "regex": (expr_item.text() if expr_item else "").strip()})
        good = coerce_segment_rules(out)
        self._settings.setValue("audit/segments", json.dumps(good, ensure_ascii=False))
        return good

    def run_segments(self) -> None:
        from core.audit.segments import segment_rows

        rules = self.rules()
        if not rules:
            self.summary.setText("先填至少一条可用的正则规则")
            return
        store = AuditStore()
        try:
            rows = segment_rows(store, self.run_id, rules)
        finally:
            store.close()
        self.result.setRowCount(0)
        for r in rows:
            i = self.result.rowCount()
            self.result.insertRow(i)
            values = [r["name"], r["urls"], r["indexable"], r["errors"],
                      r["issues"], r["high"], r["mid"], r["low"]]
            for col, val in enumerate(values):
                cell = QTableWidgetItem(str(val))
                if col >= 5 and int(val or 0) > 0:
                    cell.setForeground(QColor(WARNING if col in (5, 6) else TEXT_MUTED))
                self.result.setItem(i, col, cell)
        total = sum(r["urls"] for r in rows)
        self.summary.setText(f"{len(rows)} 个分段，覆盖 {total} 个 URL")

    def export(self) -> None:
        from core.audit.segments import export_segments

        rules = self.rules()
        if not rules:
            self.summary.setText("先填至少一条可用的正则规则")
            return
        folder = app_data_dir() / "audits"
        path = folder / f"分段_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        store = AuditStore()
        try:
            export_segments(store, self.run_id, path, rules)
        except Exception as exc:
            self.summary.setText(f"导出失败：{exc}")
            return
        finally:
            store.close()
        self.summary.setText(f"已导出：{path}")
        open_path(path.parent)


class GraphView(QWidget):
    """力导向站点图：滚轮缩放、拖动平移、双击打开页面。"""

    def __init__(self, nodes: list[dict], edges: list[tuple[str, str]],
                 pos: dict[str, tuple[float, float]], edge_stats: dict | None = None,
                 parent=None):
        super().__init__(parent)
        self.nodes = nodes
        self.edges = edges
        self.pos = pos
        self.edge_stats = edge_stats or {}
        self.anchor_mode = True
        self.focus: tuple[str, str] | None = None
        self._hover_edge: tuple[str, str] | None = None
        self.scale = 1.0
        self.offset = QPointF(0, 0)
        self._drag_from = None
        self._dragged = False
        self._hover = ""
        self.setMinimumSize(820, 560)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

    # ---- 坐标换算 ----
    def _base(self) -> tuple[float, float, float, float]:
        w, h = self.width(), self.height()
        pad = 24
        side = min(w, h) - pad * 2
        return pad + (w - pad * 2 - side) / 2, pad + (h - pad * 2 - side) / 2, side, side

    def _to_screen(self, x: float, y: float) -> QPointF:
        ox, oy, side, _ = self._base()
        return QPointF(ox + x * side * self.scale + self.offset.x(),
                       oy + y * side * self.scale + self.offset.y())

    def _node_at(self, point: QPointF) -> dict | None:
        for node in self.nodes:
            xy = self.pos.get(node["key"])
            if not xy:
                continue
            center = self._to_screen(*xy)
            radius = self._radius(node)
            if (point.x() - center.x()) ** 2 + (point.y() - center.y()) ** 2 <= (radius + 3) ** 2:
                return node
        return None

    @staticmethod
    def _radius(node: dict) -> float:
        return 4.0 + min(7.0, math.sqrt(max(0, node["inlinks"])) * 2.0)

    @staticmethod
    def _color(node: dict) -> str:
        if node["high"] or node["status"] >= 400 or node["status"] == 0:
            return DANGER
        if node["mid"]:
            return WARNING
        if node["low"]:
            return "#8FA3BF"
        return TEXT_MUTED

    def _pen(self, src: str, dst: str) -> QPen:
        stat = self.edge_stats.get((src, dst)) if self.anchor_mode else None
        if self.focus is not None and (src, dst) == self.focus:
            return QPen(QColor(ACCENT), 3.0)
        if self._hover_edge is not None and (src, dst) == self._hover_edge:
            return QPen(QColor(TEXT_SUB), 2.0)
        if not stat:
            return QPen(QColor(BORDER_SOFT), 1.0)
        quality = stat.get("quality")
        if quality == "bad":
            return QPen(QColor(DANGER), 1.8)
        if quality == "warn":
            return QPen(QColor(WARNING), 1.3)
        return QPen(QColor(BORDER_SOFT), 1.0)

    def _edge_at(self, point: QPointF) -> tuple[str, str] | None:
        """点到线段的距离小于 6px 即算命中，取最近的一条。"""
        best, best_d = None, 6.0
        for src, dst in self.edges:
            a, b = self.pos.get(src), self.pos.get(dst)
            if not a or not b:
                continue
            pa, pb = self._to_screen(*a), self._to_screen(*b)
            vx, vy = pb.x() - pa.x(), pb.y() - pa.y()
            wx, wy = point.x() - pa.x(), point.y() - pa.y()
            length2 = vx * vx + vy * vy
            t = 0.0 if not length2 else max(0.0, min(1.0, (wx * vx + wy * vy) / length2))
            dx, dy = wx - vx * t, wy - vy * t
            dist = math.hypot(dx, dy)
            if dist < best_d:
                best, best_d = (src, dst), dist
        return best

    # ---- 绘制 ----
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(BG))
        for src, dst in self.edges:
            if self.focus is not None and (src, dst) == self.focus:
                continue                      # 聚焦的那条最后画，压在最上层
            a = self.pos.get(src)
            b = self.pos.get(dst)
            if not a or not b:
                continue
            painter.setPen(self._pen(src, dst))
            painter.drawLine(self._to_screen(*a), self._to_screen(*b))
        if self.focus is not None:
            src, dst = self.focus
            a, b = self.pos.get(src), self.pos.get(dst)
            if a and b:
                painter.setPen(self._pen(src, dst))
                painter.drawLine(self._to_screen(*a), self._to_screen(*b))

        font = QFont(self.font())
        font.setPointSize(8)
        painter.setFont(font)
        for node in self.nodes:
            xy = self.pos.get(node["key"])
            if not xy:
                continue
            center = self._to_screen(*xy)
            radius = self._radius(node) * (0.7 + 0.3 * min(1.0, self.scale))
            painter.setPen(QPen(QColor(node["key"] == self._hover and TEXT_SUB or "transparent"),
                               2 if node["key"] == self._hover else 0))
            painter.setBrush(QColor(self._color(node)))
            painter.drawEllipse(center, radius, radius)
            # 页面不多时直接标出路径，否则图上只有一堆点，认不出是哪条边
            if (self.scale >= 1.6 or node["inlinks"] >= 8
                    or node["key"] == self._hover or len(self.nodes) <= 40):
                painter.setPen(QPen(QColor(TEXT_SUB)))
                label = node["url"].split("://")[-1]
                label = label if len(label) <= 34 else "…" + label[-33:]
                painter.drawText(QPointF(center.x() + radius + 4, center.y() + 3), label)

    # ---- 交互 ----
    def wheelEvent(self, event) -> None:  # noqa: N802
        old = self.scale
        self.scale = min(4.0, max(0.4, self.scale * (1.15 if event.angleDelta().y() > 0 else 0.87)))
        cursor = event.position()
        factor = self.scale / old
        self.offset = QPointF(cursor.x() - (cursor.x() - self.offset.x()) * factor,
                              cursor.y() - (cursor.y() - self.offset.y()) * factor)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_from = event.position()
            self._dragged = False
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None:
            delta = event.position() - self._drag_from
            if abs(delta.x()) + abs(delta.y()) > 2:
                self._dragged = True
            self.offset = self.offset + delta
            self._drag_from = event.position()
            self.update()
            return
        node = self._node_at(event.position())
        key = node["key"] if node else ""
        edge = None if node else self._edge_at(event.position())
        if key != self._hover or edge != self._hover_edge:
            self._hover = key
            self._hover_edge = edge
            if node:
                self.setToolTip(f"{node['url']}\n问题 高 {node['high']} / 中 {node['mid']} / "
                                f"低 {node['low']} · 内链 {node['inlinks']}")
            elif edge and self.anchor_mode:
                self.setToolTip(self.edge_tip(edge))
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_from = None
        self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        node = self._node_at(event.position())
        if node:
            QDesktopServices.openUrl(QUrl(node["url"]))

    def edge_tip(self, edge: tuple[str, str]) -> str:
        stat = self.edge_stats.get(edge) or {}
        if not stat:
            return f"{edge[0]} → {edge[1]}"
        anchors = " / ".join(f"“{a or '（空）'}”×{c}" for a, c in stat["top"])
        return (f"{edge[0]}\n→ {edge[1]}\n{stat['links']} 条内链，"
                f"非描述性 {stat['non_desc']} 条（{round(stat['share'] * 100)}%）\n{anchors}")

    def reset_view(self) -> None:
        self.scale = 1.0
        self.offset = QPointF(0, 0)
        self.update()


class GraphDialog(QDialog):
    """站点图对话框：构建图 → 力导向布局 → 自绘。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        from core.audit.graph import build_graph, force_layout

        self.setWindowTitle("站点图 · 锚文本着色")
        self.resize(1180, 900)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)

        store = AuditStore()
        try:
            data = build_graph(store, run_id, limit=600)
        finally:
            store.close()
        self._nodes = data["nodes"]
        self._edges = data["edges"]
        self._edge_stats = data.get("edge_stats") or {}
        self._edge_summary = data.get("edge_summary") or {}
        self._pos = force_layout(self._nodes, self._edges)
        self._urls = {n["key"]: n["url"] for n in self._nodes}

        head = QHBoxLayout()
        es = self._edge_summary
        title = QLabel(f"站点图 · {len(self._nodes)} 个页面 / {len(self._edges)} 条内链"
                       f"（坏边 {es.get('bad', 0)} / 警告 {es.get('warn', 0)}）")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        self.legend = QLabel(
            f"边：<span style='color:{DANGER}'>● 全通用/空锚</span> "
            f"<span style='color:{WARNING}'>● 过半非描述</span> "
            f"<span style='color:{TEXT_MUTED}'>● 正常</span>"
            f"　节点：<span style='color:{DANGER}'>● 高</span> "
            f"<span style='color:{WARNING}'>● 中</span>"
            f"<span style='color:#8FA3BF'>● 低</span>")
        self.legend.setObjectName("Muted")
        head.addWidget(self.legend)
        head.addStretch(1)
        self.anchor_box = QCheckBox("按锚文本着色")
        self.anchor_box.setChecked(True)
        self.anchor_box.toggled.connect(self._toggle_anchor)
        head.addWidget(self.anchor_box)
        reset = ghost_button("重置视图")
        reset.clicked.connect(lambda: self.view.reset_view())
        again = ghost_button("重新布局")
        again.clicked.connect(self.relayout)
        exp = ghost_button("导出图片")
        exp.clicked.connect(self._export)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        for btn in (reset, again, exp, close):
            head.addWidget(btn)
        lay.addLayout(head)

        self.view = GraphView(self._nodes, self._edges, self._pos, self._edge_stats)
        lay.addWidget(self.view, 1)

        # 坏边排行：图上一条线只看得见颜色，具体是什么锚文本还得有个清单
        self.edge_table = QTableWidget(0, 4)
        self.edge_table.setHorizontalHeaderLabels(["源 → 目标", "内链", "非描述性", "主要锚文本"])
        self.edge_table.verticalHeader().setVisible(False)
        self.edge_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.edge_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.edge_table.setSelectionMode(QAbstractItemView.SingleSelection)
        eh = self.edge_table.horizontalHeader()
        eh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.edge_table.setColumnWidth(1, 52)
        self.edge_table.setColumnWidth(2, 76)
        self.edge_table.setColumnWidth(3, 360)
        self.edge_table.setFixedHeight(180)   # 表头 + 5 行，正好不被裁半行
        self.edge_table.itemSelectionChanged.connect(self._focus_edge)
        lay.addWidget(self.edge_table)
        self._fill_edges()

        tip = QLabel("滚轮缩放 · 拖动平移 · 悬停看详情（节点或连线）· 双击节点打开页面 · "
                     "点下表的边可在图上高亮")
        tip.setObjectName("Muted")
        lay.addWidget(tip)

    def relayout(self) -> None:
        from core.audit.graph import force_layout

        self._pos = force_layout(self._nodes, self._edges, seed=random.randint(1, 9999))
        self.view.pos = self._pos
        self.view.reset_view()

    def _toggle_anchor(self, on: bool) -> None:
        self.view.anchor_mode = bool(on)
        self.view.update()

    def _edge_rows(self) -> list[tuple[tuple[str, str], dict]]:
        order = {"bad": 0, "warn": 1, "good": 2}
        rows = [(pair, stat) for pair, stat in self._edge_stats.items()]
        rows.sort(key=lambda it: (order.get(it[1]["quality"], 3), -it[1]["share"], -it[1]["links"]))
        return rows

    def _fill_edges(self) -> None:
        self.edge_table.setRowCount(0)
        for pair, stat in self._edge_rows()[:200]:
            r = self.edge_table.rowCount()
            self.edge_table.insertRow(r)
            src = urlsplit(self._urls.get(pair[0], pair[0])).path or "/"
            dst = urlsplit(self._urls.get(pair[1], pair[1])).path or "/"
            path_item = QTableWidgetItem(f"{src} → {dst}")
            path_item.setToolTip(f"{self._urls.get(pair[0], pair[0])}\n→ {self._urls.get(pair[1], pair[1])}")
            path_item.setData(Qt.UserRole, pair)
            self.edge_table.setItem(r, 0, path_item)
            self.edge_table.setItem(r, 1, QTableWidgetItem(str(stat["links"])))
            share_item = QTableWidgetItem(f"{round(stat['share'] * 100)}%")
            if stat["quality"] == "bad":
                share_item.setForeground(QColor(DANGER))
            elif stat["quality"] == "warn":
                share_item.setForeground(QColor(WARNING))
            self.edge_table.setItem(r, 2, share_item)
            anchors = "；".join(f"{a or '（空）'}×{c}" for a, c in stat["top"])
            anchor_item = QTableWidgetItem(anchors)
            anchor_item.setToolTip(anchors)
            self.edge_table.setItem(r, 3, anchor_item)

    def _focus_edge(self) -> None:
        rows = self.edge_table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.edge_table.item(rows[0].row(), 0)
        if item is None:
            return
        self.view.focus = item.data(Qt.UserRole)
        self.view.update()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "保存站点图", str(app_data_dir() / "audits" / "站点图.png"), "PNG 图片 (*.png)")
        if path:
            self.view.grab().save(path)


class AcceptanceDialog(QDialog):
    """验收报告预览：结论 + 已修复 + 待办 Top10，一键导出 Word。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {}
        self.setWindowTitle("验收报告")
        self.setMinimumSize(1060, 700)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        store = AuditStore()
        try:
            history = fixq_mod.recent_runs(store, self.run_id, limit=2)
            base = history[0]["run_id"] if len(history) > 1 else 0
            self.payload = accept_mod.build(store, self.run_id, base, limit=10)
        finally:
            store.close()

        run = self.payload["run"]
        title = QLabel(f"整站审计验收报告 · {run['site']}")
        title.setFont(bold_font(13))
        lay.addWidget(title)

        self.summary = QLabel(accept_mod.headline(self.payload))
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        points = self.payload["trend"]["points"]
        self.chart = TrendChart()
        self.chart.setMinimumHeight(150)
        self.chart.setMaximumHeight(150)
        self.chart.set_points(points if len(points) > 1 else [])
        self.chart.setVisible(len(points) > 1)
        lay.addWidget(self.chart)

        fixed = self.payload.get("fixed") or []
        fixed_head = QLabel(
            f"本轮已修复 {len(fixed)} 类（表格可滚动查看全部）" if fixed
            else "本轮没有可对比的历史抓取")
        fixed_head.setFont(bold_font(10))
        lay.addWidget(fixed_head)
        self.fixed_table = _table(["规则", "级别", "涉及页面", "页面地址"], [220, 52, 70, None])
        self.fixed_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.fixed_table.setMaximumHeight(200)
        for item in fixed:
            i = self.fixed_table.rowCount()
            self.fixed_table.insertRow(i)
            self.fixed_table.setItem(i, 0, QTableWidgetItem(item["kind"]))
            self.fixed_table.setItem(i, 1, QTableWidgetItem(item["severity"]))
            self.fixed_table.setItem(i, 2, QTableWidgetItem(str(item["pages"])))
            urls = item["urls"]
            cell = QTableWidgetItem("、".join(urls[:2]) + (f" 等 {len(urls)} 页" if len(urls) > 2 else ""))
            cell.setToolTip("\n".join(urls))
            self.fixed_table.setItem(i, 3, cell)
        self.fixed_table.clearSelection()
        self.fixed_table.setCurrentCell(-1, -1)
        lay.addWidget(self.fixed_table)

        todo = self.payload.get("todo") or []
        todo_head = QLabel(f"待办 Top {len(todo)}")
        todo_head.setFont(bold_font(10))
        lay.addWidget(todo_head)
        self.todo_table = _table(["#", "规则", "级别", "影响页", "建议动作"], [40, 200, 52, 64, None])
        for row in todo:
            i = self.todo_table.rowCount()
            self.todo_table.insertRow(i)
            self.todo_table.setItem(i, 0, QTableWidgetItem(str(row["rank"])))
            self.todo_table.setItem(i, 1, QTableWidgetItem(row["kind"]))
            sev_item = QTableWidgetItem(row["severity"])
            sev_item.setForeground(QColor(SEV_COLOR.get(row["severity"], TEXT_MUTED)))
            self.todo_table.setItem(i, 2, sev_item)
            self.todo_table.setItem(i, 3, QTableWidgetItem(str(row["pages"])))
            action = row["action"]
            cell = QTableWidgetItem(action if len(action) <= 90 else action[:89] + "…")
            cell.setToolTip(action)
            self.todo_table.setItem(i, 4, cell)
        lay.addWidget(self.todo_table, 1)

        foot = QHBoxLayout()
        self.hint = QLabel("Word 里带基本信息、结论、趋势、已修复清单与待办 Top10")
        self.hint.setObjectName("Muted")
        foot.addWidget(self.hint)
        foot.addStretch(1)
        pdf = ghost_button("导出 PDF")
        pdf.clicked.connect(self.export_pdf)
        foot.addWidget(pdf)
        export = primary_button("导出 Word")
        export.clicked.connect(self.export)
        foot.addWidget(export)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

    def _chart_file(self) -> Path | None:
        points = (self.payload.get("trend") or {}).get("points") or []
        if len(points) < 2:
            return None
        outdir = app_data_dir() / "audits" / ".cache"
        outdir.mkdir(parents=True, exist_ok=True)
        target = outdir / f"ic_trend_{self.run_id}.png"
        return trend_png(points, target)

    def export(self) -> None:
        run = self.payload.get("run") or {}
        default = f"验收报告_{_site_host(str(run.get('site', '')))}.docx"
        path, _ = QFileDialog.getSaveFileName(self, "导出验收报告", default,
                                              "Word 文档 (*.docx)")
        if not path:
            return
        try:
            out = accept_mod.export_docx(self.payload, path, chart_png=self._chart_file())
        except Exception as exc:  # noqa: BLE001
            self.hint.setText(f"导出失败：{exc}")
            return
        self.hint.setText(f"已导出 → {out}")

    def export_pdf(self) -> None:
        run = self.payload.get("run") or {}
        default = f"验收报告_{_site_host(str(run.get('site', '')))}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "导出验收报告 PDF", default,
                                              "PDF 文件 (*.pdf)")
        if not path:
            return
        try:
            out = accept_mod.export_pdf(self.payload, path, chart_png=self._chart_file())
        except Exception as exc:  # noqa: BLE001
            self.hint.setText(f"导出失败：{exc}")
            return
        self.hint.setText(f"已导出 → {out}")


class FixQueueDialog(QDialog):
    """修复队列：待办按优先级排序，另有一页追踪「和上次比修掉了多少」。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        self.run_id = int(run_id)
        self.payload: dict = {"rows": [], "totals": {}}
        self.diff_payload: dict = {"rows": [], "totals": {}}
        self.history: list[dict] = []
        self.setWindowTitle("修复队列")
        self.setMinimumSize(1260, 800)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_queue_tab(), "待办")
        self.tabs.addTab(self._build_diff_tab(), "对比上次")
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.reload()

    # ---- 待办页 ----
    def _build_queue_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.sev_box = QComboBox()
        self.sev_box.addItems(["全部级别", "高", "中", "低"])
        self.sev_box.currentIndexChanged.connect(self._fill)
        bar.addWidget(self.sev_box)
        self.cat_box = QComboBox()
        self.cat_box.addItems(["全部分类"] + list(fixq_mod.CATEGORIES))
        self.cat_box.currentIndexChanged.connect(self._fill)
        bar.addWidget(self.cat_box)
        note = QLabel("优先级 = 影响页数 × 权重（高 3 / 中 2 / 低 1）；动作优先取 SF 语言包官方建议")
        note.setObjectName("Muted")
        bar.addWidget(note)
        bar.addStretch(1)
        self.copy_btn = ghost_button("复制待办")
        self.copy_btn.clicked.connect(self.copy_markdown)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.csv_btn)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["#", "规则", "分类", "级别", "影响页", "占全站", "优先级", "最小动作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(7, QHeaderView.Stretch)
        for col, width in ((0, 40), (1, 210), (2, 96), (3, 46), (4, 62), (5, 62), (6, 62)):
            self.table.setColumnWidth(col, width)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.table, 1)
        return tab

    # ---- 对比页 ----
    def _build_diff_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        self.diff_summary = QLabel("")
        self.diff_summary.setObjectName("Muted")
        self.diff_summary.setWordWrap(True)
        lay.addWidget(self.diff_summary)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("对比基准"))
        self.base_box = QComboBox()
        self.base_box.currentIndexChanged.connect(self._reload_diff)
        bar.addWidget(self.base_box)
        hint = QLabel("同站点的历史抓取；状态按规则类型做差，双击一行看具体页面")
        hint.setObjectName("Muted")
        bar.addWidget(hint)
        bar.addStretch(1)
        self.diff_csv_btn = ghost_button("导出对比 CSV")
        self.diff_csv_btn.clicked.connect(self.export_diff)
        bar.addWidget(self.diff_csv_btn)
        lay.addLayout(bar)

        self.diff_table = QTableWidget(0, 8)
        self.diff_table.setHorizontalHeaderLabels(
            ["状态", "规则", "分类", "级别", "上次", "本次", "增减", "最小动作"])
        self.diff_table.verticalHeader().setVisible(False)
        self.diff_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.diff_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.diff_table.setSelectionMode(QAbstractItemView.SingleSelection)
        dhead = self.diff_table.horizontalHeader()
        dhead.setSectionResizeMode(7, QHeaderView.Stretch)
        for col, width in ((0, 70), (1, 210), (2, 96), (3, 46), (4, 56), (5, 56), (6, 56)):
            self.diff_table.setColumnWidth(col, width)
        self.diff_table.setWordWrap(True)
        self.diff_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.diff_table.itemDoubleClicked.connect(self._open_diff)
        lay.addWidget(self.diff_table, 1)
        return tab

    # ---- 数据 ----
    def reload(self) -> None:
        store = AuditStore()
        try:
            self.payload = fixq_mod.build(store, self.run_id)
            self.history = fixq_mod.recent_runs(store, self.run_id, limit=6)
        finally:
            store.close()
        t = self.payload["totals"]
        self.summary.setText(
            f"{t['kinds']} 类问题 / {t['issues']} 条，涉及 {t['pages']} 个页面；"
            f"高 {t['high']} 类、中 {t['mid']} 类、低 {t['low']} 类；"
            f"总优先级 {t['score']}，其中 {t['sf']} 类用 SF 语言包的官方建议"
        )
        self._fill()

        self.base_box.blockSignals(True)
        self.base_box.clear()
        for run in reversed(self.history):
            if run["run_id"] == self.run_id:
                continue
            self.base_box.addItem(
                f"#{run['run_id']} · {run['started_at'][5:16]} · {run['issues']} 条问题",
                run["run_id"])
        self.base_box.blockSignals(False)
        self._reload_diff()

    def _fill(self) -> None:
        rows = self._rows()
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            self.table.setItem(i, 0, QTableWidgetItem(str(r["rank"])))
            kind_item = QTableWidgetItem(r["kind"])
            kind_item.setToolTip("样例：\n" + "\n".join(r["sample"]))
            self.table.setItem(i, 1, kind_item)
            self.table.setItem(i, 2, QTableWidgetItem(r["category"]))
            sev_item = QTableWidgetItem(r["severity"])
            sev_item.setForeground(QColor(SEV_COLOR.get(r["severity"], TEXT_MUTED)))
            self.table.setItem(i, 3, sev_item)
            self.table.setItem(i, 4, QTableWidgetItem(str(r["pages"])))
            self.table.setItem(i, 5, QTableWidgetItem(f"{round(r['share'] * 100)}%"))
            score_item = QTableWidgetItem(str(r["score"]))
            score_item.setForeground(QColor(ACCENT if r["score"] >= 30 else TEXT_SUB))
            self.table.setItem(i, 6, score_item)
            # 表格里只放前 80 字，完整建议在 tooltip 与导出文件里
            short = r["action"] if len(r["action"]) <= 80 else r["action"][:79] + "…"
            action_item = QTableWidgetItem(short)
            action_item.setToolTip(f"来源：{'SF 官方建议' if r['source'] == 'sf' else '项目自建规则'}\n{r['action']}")
            self.table.setItem(i, 7, action_item)
        self.table.resizeRowsToContents()

    def _rows(self) -> list[dict]:
        rows = self.payload["rows"]
        sev = self.sev_box.currentText()
        cat = self.cat_box.currentText()
        if sev != "全部级别":
            rows = [r for r in rows if r["severity"] == sev]
        if cat != "全部分类":
            rows = [r for r in rows if r["category"] == cat]
        return rows

    def _reload_diff(self) -> None:
        self.diff_table.setRowCount(0)
        base_id = self.base_box.currentData()
        if not base_id:
            self.diff_summary.setText("这是该站点的第一次抓取，没有可对比的历史；下次抓完再来看修复效果")
            self.diff_payload = {"rows": [], "totals": {}, "base_run_id": 0,
                                 "run_id": self.run_id}
            return
        store = AuditStore()
        try:
            self.diff_payload = fixq_mod.diff(store, self.run_id, int(base_id))
        finally:
            store.close()
        t = self.diff_payload["totals"]
        trend = " → ".join(str(r["issues"]) for r in self.history) if self.history else ""
        self.diff_summary.setText(
            f"对比 #{base_id}：问题 {t['issues_before']} → {t['issues_now']} 条；"
            f"已修复 {t['fixed']} 类、新增 {t['new']} 类、变多 {t['worse']} 类、"
            f"仍存在 {t['same']} 类、已减少 {t['better']} 类"
            + (f"；最近 {len(self.history)} 次问题数 {trend}" if trend else "")
        )
        for r in self.diff_payload["rows"]:
            i = self.diff_table.rowCount()
            self.diff_table.insertRow(i)
            status_item = QTableWidgetItem(r["status"])
            if r["status"] in (fixq_mod.STATUS_NEW, fixq_mod.STATUS_WORSE):
                status_item.setForeground(QColor(DANGER))
            elif r["status"] == fixq_mod.STATUS_FIXED:
                status_item.setForeground(QColor(SUCCESS))
            elif r["status"] == fixq_mod.STATUS_BETTER:
                status_item.setForeground(QColor(SUCCESS))
            else:
                status_item.setForeground(QColor(WARNING))
            self.diff_table.setItem(i, 0, status_item)
            self.diff_table.setItem(i, 1, QTableWidgetItem(r["kind"]))
            self.diff_table.setItem(i, 2, QTableWidgetItem(r["category"]))
            self.diff_table.setItem(i, 3, QTableWidgetItem(r["severity"]))
            self.diff_table.setItem(i, 4, QTableWidgetItem(str(r["before"])))
            self.diff_table.setItem(i, 5, QTableWidgetItem(str(r["now"])))
            delta = QTableWidgetItem(f"{r['delta']:+d}" if r["delta"] else "0")
            if r["delta"] > 0:
                delta.setForeground(QColor(DANGER))
            elif r["delta"] < 0:
                delta.setForeground(QColor(SUCCESS))
            self.diff_table.setItem(i, 6, delta)
            short = r["action"] if len(r["action"]) <= 80 else r["action"][:79] + "…"
            self.diff_table.setItem(i, 7, QTableWidgetItem(short))
        self.diff_table.resizeRowsToContents()

    # ---- 交互 ----
    def _open(self, item: QTableWidgetItem) -> None:
        rows = self._rows()
        if not (0 <= item.row() < len(rows)):
            return
        sample = rows[item.row()]["sample"]
        if sample:
            QDesktopServices.openUrl(QUrl(sample[0]))

    def copy_markdown(self) -> None:
        text = fixq_mod.markdown(self.payload, limit=30)
        QApplication.clipboard().setText(text)
        self.summary.setText(f"已复制前 30 条待办到剪贴板（共 {len(self.payload['rows'])} 条）")

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出修复队列", "修复队列.csv",
                                              "CSV 文件 (*.csv)")
        if not path:
            return
        n = fixq_mod.export_csv(self.payload, path)
        self.summary.setText(f"已导出 {n} 条待办 → {path}")

    def export_diff(self) -> None:
        if not self.diff_payload.get("rows"):
            self.diff_summary.setText("没有可导出的对比结果")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出对比结果", "修复对比.csv",
                                              "CSV 文件 (*.csv)")
        if not path:
            return
        n = fixq_mod.diff_csv(self.diff_payload, path)
        self.diff_summary.setText(f"已导出 {n} 条对比记录 → {path}")

    def _open_diff(self, item: QTableWidgetItem) -> None:
        rows = self.diff_payload.get("rows") or []
        base_id = self.base_box.currentData()
        if not base_id or not (0 <= item.row() < len(rows)):
            return
        r = rows[item.row()]
        dlg = DiffPagesDialog(self.run_id, int(base_id), r["kind"], r["status"], self)
        dlg.exec()


class DiffPagesDialog(QDialog):
    """某条规则的页面级去向：上次报过这次干净、这次新报、两次都报。"""

    def __init__(self, run_id: int, base_run_id: int, kind: str, status: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.base_run_id = int(base_run_id)
        self.setWindowTitle(f"{kind} · 逐页追踪")
        self.resize(940, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        head = QLabel(f"规则：{kind}　状态：{status}")
        head.setFont(bold_font(12))
        lay.addWidget(head)

        store = AuditStore()
        try:
            payload = fixq_mod.diff_pages(store, run_id, base_run_id, kind)
        finally:
            store.close()
        self.summary = QLabel(
            f"对比 #{base_run_id}：上次 {payload['before']} 页报过 → 这次 {payload['now']} 页；"
            f"已修复 {len(payload['fixed'])} 页、新报 {len(payload['new'])} 页、"
            f"两次都报 {len(payload['stayed'])} 页")
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._page_table(payload["fixed"], "上次报过，这次没再出现"),
                         f"已修复 {len(payload['fixed'])}")
        self.tabs.addTab(self._page_table(payload["new"], "这次新报的页面"),
                         f"新增 {len(payload['new'])}")
        self.tabs.addTab(self._page_table(payload["stayed"], "两次都报了，还没修"),
                         f"两次都报 {len(payload['stayed'])}")
        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        self.hint = QLabel("双击一行打开页面")
        self.hint.setObjectName("Muted")
        foot.addWidget(self.hint)
        foot.addStretch(1)
        copy = ghost_button("复制列表")
        copy.clicked.connect(self.copy_list)
        foot.addWidget(copy)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

    def _page_table(self, rows: list[dict], tip: str) -> QWidget:
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["URL", "说明"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        head = table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setSectionResizeMode(1, QHeaderView.Interactive)
        table.setColumnWidth(1, 300)
        table.setWordWrap(True)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setToolTip(tip)
        for r in rows:
            i = table.rowCount()
            table.insertRow(i)
            url_item = QTableWidgetItem(r["url"])
            url_item.setData(Qt.UserRole, r["url"])
            table.setItem(i, 0, url_item)
            table.setItem(i, 1, QTableWidgetItem(r.get("detail") or ""))
        table.resizeRowsToContents()
        table.itemDoubleClicked.connect(self._open)
        return table

    def _open(self, item: QTableWidgetItem) -> None:
        url = item.data(Qt.UserRole)
        if not url:
            first = item.tableWidget().item(item.row(), 0)
            url = first.text() if first else ""
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def copy_list(self) -> None:
        names = {0: "已修复", 1: "新增", 2: "两次都报"}
        table = self.tabs.currentWidget()
        idx = self.tabs.currentIndex()
        lines = [f"{self.kind} · {names.get(idx, '')}（{table.rowCount()} 页）"]
        for i in range(table.rowCount()):
            url = table.item(i, 0).text()
            detail = table.item(i, 1).text() if table.item(i, 1) else ""
            lines.append(f"- {url}" + (f"  // {detail}" if detail else ""))
        QApplication.clipboard().setText("\n".join(lines))
        self.hint.setText(f"已复制 {table.rowCount()} 行到剪贴板")


class BarChart(QWidget):
    """自绘横向条形图：不引 QtCharts，打包体积不变。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: list[tuple[str, int, str]] = []
        self.setMinimumHeight(110)

    def set_data(self, rows, color: str = ACCENT) -> None:
        self._data = [(str(label), int(count), color) for label, count in rows][:12]
        self.setFixedHeight(max(90, 26 * len(self._data) + 10))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(TEXT_MUTED)))
        if not self._data:
            painter.drawText(self.rect(), Qt.AlignCenter, "无数据")
            return
        width, height = self.width(), self.height()
        top = max(count for _, count, _ in self._data) or 1
        row_h = height / len(self._data)
        label_w = min(170.0, max(70.0, width * 0.3))
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)
        for index, (label, count, color) in enumerate(self._data):
            y = index * row_h
            painter.setPen(QPen(QColor(TEXT_SUB)))
            text = painter.fontMetrics().elidedText(
                label, Qt.ElideRight, int(label_w - 10))
            painter.drawText(QRectF(0, y, label_w - 8, row_h),
                             Qt.AlignRight | Qt.AlignVCenter, text)
            bar_w = max(2.0, (width - label_w - 48) * count / top)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(label_w, y + row_h * 0.24, bar_w, row_h * 0.52), 3, 3)
            painter.setPen(QPen(QColor(TEXT_SUB)))
            painter.drawText(QRectF(label_w + bar_w + 6, y, 42, row_h),
                             Qt.AlignLeft | Qt.AlignVCenter, str(count))


class DashboardDialog(QDialog):
    """分布面板：状态码、索引、深度、问题类型、响应、体积。"""

    def __init__(self, run_id: int, parent=None):
        super().__init__(parent)
        from core.audit.dashboard import distributions

        self.setWindowTitle("分布面板")
        self.resize(1080, 780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        store = AuditStore()
        try:
            data = distributions(store, run_id)
        finally:
            store.close()

        head = QHBoxLayout()
        title = QLabel(f"分布面板 · {data['total']} 个页面")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        exp = ghost_button("导出图片")
        exp.clicked.connect(self._export)
        close = ghost_button("关闭")
        close.clicked.connect(self.reject)
        head.addWidget(exp)
        head.addWidget(close)
        lay.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        def card(row: int, col: int, name: str, hint: str) -> BarChart:
            panel, box, _ = _panel(name, hint)
            chart = BarChart()
            box.addWidget(chart, 0, Qt.AlignTop)
            grid.addWidget(panel, row, col)
            return chart

        chart = card(0, 0, "状态码分布", "按返回码")
        chart.set_data([(label, n) for label, n in data["status"]],
                       color=SUCCESS)
        # 4xx/5xx 与失败用警示色重画
        chart._data = [(label, n, DANGER if label not in ("200", "301", "302") else SUCCESS)
                       for label, n in data["status"]][:12]

        card(0, 1, "索引状态", "可索引 / 不可索引").set_data(
            data["indexable"], color=SUCCESS)

        card(1, 0, "内链深度", "点击几层到").set_data(data["depth"])

        issue_chart = card(1, 1, "问题类型 Top 10", "按条数")
        issue_chart.set_data([(f"{k}（{s}）", n) for k, s, n in data["issues"]])
        issue_chart._data = [(f"{k}（{s}）", n,
                              DANGER if s == "高" else WARNING if s == "中" else TEXT_MUTED)
                             for k, s, n in data["issues"]][:12]

        card(2, 0, "响应时间", "首字节到收完").set_data(data["ms"])
        card(2, 1, "页面体积", "HTML 大小").set_data(data["size"])

        scroll.setWidget(body)
        lay.addWidget(scroll, 1)
        self._data = data

    def _export(self) -> None:
        folder = app_data_dir() / "audits"
        path, _ = QFileDialog.getSaveFileName(
            self, "保存分布图", str(folder / "分布面板.png"), "PNG 图片 (*.png)")
        if path:
            self.grab().save(path)


def _panel(title: str, hint: str = "") -> tuple[QWidget, QVBoxLayout, QHBoxLayout]:
    panel = QWidget()
    panel.setObjectName("Panel")
    panel.setAttribute(Qt.WA_StyledBackground, True)
    v = QVBoxLayout(panel)
    v.setContentsMargins(14, 12, 14, 10)
    v.setSpacing(10)
    top = QHBoxLayout()
    name = QLabel(title)
    name.setObjectName("SectionTitle")
    top.addWidget(name)
    if hint:
        sub = QLabel(hint)
        sub.setObjectName("Muted")
        top.addWidget(sub)
    top.addStretch(1)
    v.addLayout(top)
    return panel, v, top


def _table(headers: list[str], widths: list[int | None]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setShowGrid(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(False)
    hh = table.horizontalHeader()
    hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for idx, width in enumerate(widths):
        if width is None:
            hh.setSectionResizeMode(idx, QHeaderView.Stretch)
        else:
            hh.setSectionResizeMode(idx, QHeaderView.Fixed)
            table.setColumnWidth(idx, width)
    return table


def _paint_trend(painter: QPainter, width: int, height: int, points: list[dict],
                 base_font: QFont | None = None,
                 font_pt: int = 8) -> list[tuple[QPointF, int]]:
    """把折线画到给定 painter 上；返回折点坐标供命中判定。窗口与导出 PNG 共用这一份。"""
    painter.setRenderHint(QPainter.Antialiasing)
    hits: list[tuple[QPointF, int]] = []
    if not points:
        painter.setPen(QPen(QColor(TEXT_MUTED)))
        painter.drawText(0, 0, width, height, Qt.AlignCenter, "还没有可对比的抓取")
        return hits
    left = int(24 + font_pt * 3.2)
    right, top = 14, max(8, font_pt)
    bottom = int(8 + font_pt * 2.2)
    chart_w = width - left - right
    chart_h = height - top - bottom
    if chart_w <= 20 or chart_h <= 20:
        return hits
    peak = max(max(p["issues"] for p in points), 1)
    # 小数值（单条规则常见 0~5 条）不能按 3 等分硬拉到 30，否则线贴在地上
    if peak <= 6:
        step = 1
    elif peak <= 30:
        step = 5
    else:
        step = int(math.ceil(peak / 30.0) * 10)
    ceil_value = step * 3

    font = QFont(base_font) if base_font is not None else QFont()
    font.setPointSize(font_pt)
    painter.setFont(font)
    for i in range(4):
        y = top + chart_h - chart_h * i / 3
        painter.setPen(QPen(QColor(BORDER_SOFT)))
        painter.drawLine(int(left), int(y), int(left + chart_w), int(y))
        painter.setPen(QPen(QColor(TEXT_MUTED)))
        painter.drawText(0, int(y) - 9, left - 10, 18,
                         Qt.AlignRight | Qt.AlignVCenter, str(step * i))
    count = len(points)
    single = "high" not in points[0]

    def xs(i: int) -> float:
        return left + (chart_w * i / (count - 1) if count > 1 else chart_w / 2)

    def ys(value: int) -> float:
        return top + chart_h - chart_h * min(value, ceil_value) / ceil_value

    series = [("issues", ACCENT, False, 3.2)]
    if not single:
        series.append(("high", DANGER, True, 2.4))
    for key, color, dashed, dot in series:
        pen = QPen(QColor(color))
        pen.setWidthF(2.0 if not dashed else 1.4)
        if dashed:
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        coords = [QPointF(xs(i), ys(p[key])) for i, p in enumerate(points)]
        if len(coords) > 1:
            painter.drawPolyline(QPolygonF(coords))
        for point in coords:
            painter.drawEllipse(point, dot, dot)
    for i, p in enumerate(points):
        hits.append((QPointF(xs(i), ys(p["issues"])), p["run_id"]))

    painter.setPen(QPen(QColor(TEXT_MUTED)))
    for i, p in enumerate(points):
        label = f"#{p['run_id']} {p['started_at'][5:10]}"
        bx = max(2, min(int(xs(i)) - 60, width - 124))
        painter.drawText(bx, int(top + chart_h + 4), 120, 20,
                         Qt.AlignHCenter | Qt.AlignTop, label)

    last = points[-1]
    painter.setPen(QPen(QColor(ACCENT)))
    painter.drawText(int(xs(count - 1)) - 40, int(ys(last["issues"])) - 20, 80, 16,
                     Qt.AlignHCenter | Qt.AlignBottom, str(last["issues"]))
    return hits


class TrendChart(QWidget):
    """问题条数折线，QPainter 自绘；点折点切到那次抓取。"""

    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.points: list[dict] = []
        self._hits: list[tuple[QPointF, int]] = []
        self.setMinimumHeight(118)
        self.setMouseTracking(True)

    def set_points(self, points: list[dict]) -> None:
        self.points = list(points or [])
        self._hits = []
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        self._hits = _paint_trend(painter, self.width(), self.height(), self.points, self.font())

    def _near(self, pos) -> int:
        for point, run_id in self._hits:
            if (point.x() - pos.x()) ** 2 + (point.y() - pos.y()) ** 2 <= 144:
                return run_id
        return 0

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            run_id = self._near(event.position())
            if run_id:
                self.picked.emit(run_id)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.setCursor(Qt.PointingHandCursor if self._near(event.position()) else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)


class TrendPanel(QWidget):
    """审计页顶部趋势条：一行结论 + 折线 + 规则选择；同一站点不足两次抓取时整块隐藏。"""

    kind_changed = Signal(str)
    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 8)
        lay.setSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(12)
        title = QLabel("站点趋势")
        title.setFont(bold_font(11))
        row.addWidget(title)
        self.kind_box = QComboBox()
        self.kind_box.setMinimumWidth(170)
        self.kind_box.setToolTip("只看某一条规则的走势")
        self.kind_box.currentIndexChanged.connect(self._on_kind)
        row.addWidget(self.kind_box)
        self.caption = QLabel("")
        self.caption.setObjectName("Muted")
        row.addWidget(self.caption, 1)
        self.legend_all = []
        for text, color in (("问题总数", ACCENT), ("高风险", DANGER)):
            tag = QLabel(f"<span style='color:{color}'>●</span> {text}")
            tag.setObjectName("Muted")
            row.addWidget(tag)
            self.legend_all.append(tag)
        lay.addLayout(row)

        self.chart = TrendChart()
        self.chart.picked.connect(self.picked)
        lay.addWidget(self.chart)
        self.setVisible(False)

    def set_data(self, payload: dict, kinds: list[str] | None = None,
                 keep: str = "") -> None:
        points = (payload or {}).get("points") or []
        self.kind_box.blockSignals(True)
        self.kind_box.clear()
        self.kind_box.addItem("全部规则", "")
        for kind in (kinds or []):
            self.kind_box.addItem(kind, kind)
        if keep:
            index = self.kind_box.findData(keep)
            self.kind_box.setCurrentIndex(index if index >= 0 else 0)
        else:
            self.kind_box.setCurrentIndex(0)
        self.kind_box.blockSignals(False)
        self._apply(points, trend_mod.summary(payload))

    def show_kind(self, payload: dict) -> None:
        self._apply((payload or {}).get("points") or [], trend_mod.kind_summary(payload))

    def _apply(self, points: list[dict], caption: str) -> None:
        if len(points) < 2:
            self.setVisible(False)
            self.chart.set_points([])
            return
        self.chart.set_points(points)
        self.caption.setText(caption)
        single = "high" not in points[0]
        self.legend_all[1].setVisible(not single)
        self.setVisible(True)

    def _on_kind(self, index: int) -> None:
        self.kind_changed.emit(self.kind_box.itemData(index) or "")


def trend_png(points: list[dict], path: str | Path,
              width: int = 1100, height: int = 340) -> Path | None:
    """把趋势折线渲染成白底 PNG，供 Word / PDF 报告插图（不依赖窗口）。"""
    if len(points) < 2:
        return None
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    # Word/PDF 里按 720px 显示，字号要按缩放比放大，否则 8pt 缩到 5pt 读不清
    _paint_trend(painter, width, height, points, font_pt=max(8, round(8 * width / 720)))
    painter.end()
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(out))
    return out


class AuditPage(QWidget):
    """整站审计主页面：把「抓取 → 看优先修复 → 导出」做成一条主线。"""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.worker: AuditWorker | None = None
        self.run_id = 0
        self._runs: list[dict] = []
        self._kind = ""
        self._trend_kind = ""
        self._stats: dict = {}
        self._groups: list[dict] = []
        self._fix_payload: dict = {"rows": [], "totals": {}}
        self._fix_rows: list[dict] = []
        self._settings = QSettings("IndexChecker", "IndexChecker")
        self._tool_actions_data: list = []
        self._tool_actions_compare: list = []
        self._export_actions: list = []
        self._crawl_errors = 0
        self._progress_total = 0
        self._current_max_urls = 3000
        self._current_render = False
        self.values = self._load_settings()
        self._build_ui()
        self.refresh()

    # ---------------- 设置 ----------------
    def _load_settings(self) -> dict:
        raw = self._settings.value("audit/settings", "")
        base = {"max_urls": 3000, "max_depth": 8, "workers": 8, "timeout": 20, "delay": 0,
                "respect_robots": True, "include_subdomains": False,
                "follow_nofollow": False, "cookie": "", "user_agent": "",
                "auth_mode": "none", "auth_user": "", "auth_pass": "", "login_url": "",
                "login_user_field": "username", "login_pass_field": "password", "login_extra": "",
                "source": "spider", "source_path": "", "render": False,
                "render_wait_ms": 1200, "render_shots": False, "render_axe": False,
                "probe_images": False, "custom_js": "",
                "include_regex": "", "exclude_regex": "", "proxy": "", "insecure": False,
                "throttle_retries": 2, "report_title": "", "report_client": ""}
        if raw:
            try:
                base.update(json.loads(raw))
            except Exception:
                pass
        rules = self._settings.value("audit/extract_rules", "")
        if rules:
            try:
                base["extract_rules"] = json.loads(rules)
            except Exception:
                pass
        base.setdefault("extract_rules", [])
        return base

    def _save_settings(self, values: dict) -> None:
        self.values = values
        self._settings.setValue("audit/settings", json.dumps(values, ensure_ascii=False))
        if hasattr(self, "mode_combo"):
            mode = str(values.get("source", "spider"))
            if mode not in ("spider", "list", "sitemap"):
                mode = "spider"
            self.mode_combo.blockSignals(True)
            idx = self.mode_combo.findData(mode)
            self.mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.mode_combo.blockSignals(False)
            if mode != "spider":
                self.source_edit.setText(str(values.get("source_path", "") or ""))
            self._sync_mode_ui()
        self._update_config_hint()

    # ---------------- 界面 ----------------
    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        self._tool_actions_data = []
        self._tool_actions_compare = []
        self._export_actions = []
        self._fix_rows = []
        self._fix_payload = {"rows": [], "totals": {}}
        self._stats = {}
        self._groups = []

        self.accept_btn = ghost_button("验收报告")
        self.accept_btn.setToolTip("打开验收报告预览，可导出 Word / PDF")
        self.accept_btn.setEnabled(False)
        self.accept_btn.clicked.connect(self.open_acceptance)

        self.export_btn = ghost_button("导出 ▾")
        self.export_btn.setEnabled(False)
        export_menu = QMenu(self)
        for text, slot in [
            ("验收报告（Word / PDF）…", self.open_acceptance),
            ("Excel 明细…", self.export),
            ("CSV 文件包…", self.export_csv),
            ("Sitemap XML…", self.export_sitemap),
        ]:
            act = export_menu.addAction(text)
            act.triggered.connect(slot)
            self._export_actions.append(act)
        export_menu.addSeparator()
        act = export_menu.addAction("打开导出目录")
        act.triggered.connect(self.open_outdir)
        self.export_btn.setMenu(export_menu)

        self.tools_btn = ghost_button("更多工具 ▾")
        tools_menu = QMenu(self)
        self._build_tools_menu(tools_menu)
        self.tools_btn.setMenu(tools_menu)

        head = make_page_head(
            "整站审计",
            "① 选择模式并填写目标开始抓取 → ② 先看「优先修复」清单 → ③ 导出验收报告。其余诊断收在「更多工具」。",
            "技术 SEO",
            [self.accept_btn, self.export_btn, self.tools_btn],
        )
        lay.addWidget(head)

        # 第一步：输入网址 + 历史记录 + 当前配置
        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(16, 12, 16, 12)
        pv.setSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.step_label = QLabel("① 输入网址")
        self.step_label.setFont(bold_font(10))
        row.addWidget(self.step_label)
        mode_label = QLabel("模式")
        mode_label.setObjectName("FieldLabel")
        row.addWidget(mode_label)
        self.mode_combo = QComboBox()
        for label, key, tip in [
            ("整站抓取", "spider", "输入域名或网址，跟随内链抓整站"),
            ("网址列表", "list", "读取 txt / csv 文件，一行一个网址"),
            ("Sitemap", "sitemap", "填 sitemap.xml 地址，或选本地 xml / sitemapindex"),
        ]:
            self.mode_combo.addItem(label, key)
            self.mode_combo.setItemData(self.mode_combo.count() - 1, tip, Qt.ToolTipRole)
        self.mode_combo.setMinimumWidth(126)
        self.mode_combo.setToolTip("整站抓取：填网址跟内链；网址列表：导入 txt / csv；Sitemap：填地址或选文件")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        row.addWidget(self.mode_combo)
        self.site = QLineEdit(str(self._settings.value("audit/last_site", "")))
        self.site.setPlaceholderText("https://www.example.com  或直接填域名")
        self.site.returnPressed.connect(self.start)
        row.addWidget(self.site, 1)
        self.source_edit = QLineEdit(str(self.values.get("source_path", "") or ""))
        self.source_edit.returnPressed.connect(self.start)
        self.source_edit.hide()
        row.addWidget(self.source_edit, 1)
        self.browse_btn = ghost_button("浏览")
        self.browse_btn.setToolTip("选择本地网址列表文件（txt / csv）或 Sitemap 文件")
        self.browse_btn.clicked.connect(self._pick_source)
        self.browse_btn.hide()
        row.addWidget(self.browse_btn)
        self.start_btn = primary_button("开始审计")
        self.start_btn.clicked.connect(self.start)
        row.addWidget(self.start_btn)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        row.addWidget(self.stop_btn)
        self.resume_btn = ghost_button("继续未完成")
        self.resume_btn.setToolTip("继续上次被中断/停止的抓取，已抓过的 URL 不会重抓")
        self.resume_btn.clicked.connect(self.resume_last)
        self.resume_btn.hide()
        row.addWidget(self.resume_btn)
        pv.addLayout(row)
        init_mode = str(self.values.get("source", "spider"))
        if init_mode not in ("spider", "list", "sitemap"):
            init_mode = "spider"
        self.mode_combo.blockSignals(True)
        init_idx = self.mode_combo.findData(init_mode)
        self.mode_combo.setCurrentIndex(init_idx if init_idx >= 0 else 0)
        self.mode_combo.blockSignals(False)
        self._sync_mode_ui()

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        hist_label = QLabel("历史记录")
        hist_label.setObjectName("FieldLabel")
        row2.addWidget(hist_label)
        self.history = QComboBox()
        self.history.setMinimumWidth(320)
        self.history.setMaximumWidth(520)
        self.history.currentIndexChanged.connect(self._on_history)
        row2.addWidget(self.history)
        self.config_hint = QLabel("")
        self.config_hint.setObjectName("Muted")
        row2.addWidget(self.config_hint, 1)
        self.settings_btn = ghost_button("抓取设置")
        self.settings_btn.setToolTip("默认标准整站即可：3000 页、深度 8、8 并发、不渲染；也可一键套用快速体检 / 深度渲染")
        self.settings_btn.clicked.connect(self.open_settings)
        row2.addWidget(self.settings_btn)
        pv.addLayout(row2)
        lay.addWidget(panel)
        self._update_config_hint()

        # 指标条
        self.strip = QWidget()
        self.strip.setObjectName("SummaryStrip")
        self.strip.setAttribute(Qt.WA_StyledBackground, True)
        self.strip.setFixedHeight(64)
        s = QHBoxLayout(self.strip)
        s.setContentsMargins(20, 0, 20, 0)
        s.setSpacing(14)
        self.metrics: dict[str, QLabel] = {}
        for key, label, color in [
            ("urls", "已抓 URL", None), ("high", "高危", DANGER), ("mid", "中危", WARNING),
            ("low", "低危", TEXT_MUTED), ("errors", "错误页", DANGER), ("avg_ms", "平均响应", None),
        ]:
            num = QLabel("0")
            num.setObjectName("StatNumberSmall")
            if color:
                num.setStyleSheet(f"color: {color};")
            cap = QLabel(label)
            cap.setObjectName("StatLabel")
            s.addWidget(num)
            s.addWidget(cap)
            self.metrics[key] = num
        s.addStretch(1)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(170)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        s.addWidget(self.progress)
        self.status = QLabel("等待开始")
        self.status.setObjectName("Caption")
        self.status.setMaximumWidth(320)
        s.addWidget(self.status)
        lay.addWidget(self.strip)

        # 第二步 / 第三步：三个结果标签页
        self.result_tabs = QTabWidget()
        self.result_tabs.addTab(self._build_fix_tab(), "② 优先修复")
        self.result_tabs.addTab(self._build_issues_tab(), "问题与页面")
        self.result_tabs.addTab(self._build_trend_tab(), "历史趋势")
        lay.addWidget(self.result_tabs, 1)

    def _build_tools_menu(self, menu: QMenu) -> None:
        def add(m, text: str, slot, data: bool = True, compare: bool = False):
            act = m.addAction(text)
            act.triggered.connect(slot)
            if data:
                self._tool_actions_data.append(act)
            if compare:
                self._tool_actions_compare.append(act)
            return act

        m = menu.addMenu("报告与对比")
        add(m, "完整修复队列（含低优先级）", self.open_fixqueue)
        add(m, "历史对比…", self.open_compare, data=False, compare=True)
        add(m, "分布图（状态码 / 深度 / 体积）", self.open_dashboard)

        m = menu.addMenu("内容与链接")
        add(m, "重复内容", self.open_dup_groups)
        add(m, "锚文本", self.open_anchor)
        add(m, "外链", self.open_external)
        add(m, "内链权重", self.open_linkrank)
        add(m, "Meta 关键词", self.open_metakw)
        add(m, "标题 / 描述建议", self.open_text_suggest)
        add(m, "SERP 预览", self.open_serp)
        add(m, "HTML 统计", self.open_html_stats)

        m = menu.addMenu("索引与规范")
        add(m, "robots.txt", self.open_robots)
        add(m, "索引指令（meta / X-Robots-Tag）", self.open_directives)
        add(m, "hreflang", self.open_hreflang)
        add(m, "分页", self.open_pagination)
        add(m, "Sitemap 覆盖", self.open_sitemap_cov)
        add(m, "正则检索", self.open_search)

        m = menu.addMenu("结构与性能")
        add(m, "站点结构", self.open_structure)
        add(m, "分段", self.open_segments)
        add(m, "站点图", self.open_graph)
        add(m, "PageSpeed", self.open_psi)
        add(m, "GSC 收录", self.open_gsc)
        add(m, "GSC 流量", self.open_gsc_sa)

        m = menu.addMenu("自定义与导出")
        add(m, "抽取规则…", self.open_extract_rules, data=False)
        add(m, "生成 Sitemap XML…", self.export_sitemap)
        add(m, "打开导出目录", self.open_outdir, data=False)

    def _build_fix_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.fix_hint = QLabel("优先修复清单")
        self.fix_hint.setFont(bold_font(10))
        top.addWidget(self.fix_hint)
        top.addStretch(1)
        fl = QLabel("显示")
        fl.setObjectName("Muted")
        top.addWidget(fl)
        self.fix_sev_filter = QComboBox()
        self.fix_sev_filter.addItem("高 + 中（推荐）", "hm")
        self.fix_sev_filter.addItem("仅高危", "h")
        self.fix_sev_filter.addItem("全部（含低危）", "all")
        self.fix_sev_filter.setMinimumWidth(190)
        self.fix_sev_filter.currentIndexChanged.connect(self._fill_fixes)
        top.addWidget(self.fix_sev_filter)
        self.fix_open_btn = ghost_button("完整修复队列")
        self.fix_open_btn.setToolTip("完整版修复队列：含低优先级、分类筛选、导出 CSV / Markdown")
        self.fix_open_btn.clicked.connect(self.open_fixqueue)
        top.addWidget(self.fix_open_btn)
        lay.addLayout(top)

        self.fix_table = _table(
            ["#", "类别", "级别", "问题", "影响页", "修复动作", "样例 URL"],
            [40, 86, 48, 170, 64, None, 220],
        )
        self.fix_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.fix_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.fix_table.cellClicked.connect(self._on_fix_pick)
        self.fix_table.cellDoubleClicked.connect(self._open_fix_detail)
        lay.addWidget(self.fix_table, 1)
        self.fix_footer = QLabel("按严重度排序：先修完高危，再看中危；双击一行查看涉及页面，完整版里可看低优先级。")
        self.fix_footer.setObjectName("Muted")
        self.fix_footer.setWordWrap(True)
        lay.addWidget(self.fix_footer)
        return w

    def _build_issues_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(12)

        left, left_lay, left_top = _panel("问题类型", "点击查看对应 URL")
        self.kind_hint = QLabel("0 类")
        self.kind_hint.setObjectName("Muted")
        left_top.addWidget(self.kind_hint)
        self.kind_sev_filter = QComboBox()
        self.kind_sev_filter.addItem("高 + 中（推荐）", "hm")
        self.kind_sev_filter.addItem("仅高危", "h")
        self.kind_sev_filter.addItem("全部（含低危）", "all")
        self.kind_sev_filter.setMinimumWidth(190)
        self.kind_sev_filter.currentIndexChanged.connect(self._on_kind_filter_changed)
        left_top.addWidget(self.kind_sev_filter)
        self.kind_table = _table(["类型", "级别", "数量"], [None, 44, 56])
        self.kind_table.cellClicked.connect(self._on_kind)
        left_lay.addWidget(self.kind_table, 1)
        body.addWidget(left, 2)

        right, right_lay, right_top = _panel("URL 明细", "")
        self.kind_filter_label = QLabel("")
        self.kind_filter_label.setObjectName("Muted")
        self.kind_filter_label.setMaximumWidth(240)
        right_top.addWidget(self.kind_filter_label)
        self.clear_kind_btn = ghost_button("清除")
        self.clear_kind_btn.setToolTip("清除问题类型筛选，回到全部 URL")
        self.clear_kind_btn.clicked.connect(self._clear_kind)
        self.clear_kind_btn.hide()
        right_top.addWidget(self.clear_kind_btn)
        right_top.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索 URL / 标题")
        self.search.setFixedWidth(200)
        self.search.textChanged.connect(lambda _t: self._fill_pages())
        right_top.addWidget(self.search)
        self.only_issue = QCheckBox("只看有问题")
        self.only_issue.stateChanged.connect(lambda _s: self._fill_pages())
        right_top.addWidget(self.only_issue)
        self.pages_table = _table(
            ["URL", "状态", "渲染", "标题", "深度", "内链", "问题", "响应"],
            [None, 52, 44, 200, 52, 52, 52, 70],
        )
        self.pages_table.cellDoubleClicked.connect(self._open_page)
        right_lay.addWidget(self.pages_table, 1)
        body.addWidget(right, 5)
        lay.addLayout(body)
        return w

    def _build_trend_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        self.trend_note = QLabel("说明：趋势只统计同一站点已入库的诊断结果；旧版本若未运行诊断可能显示 0，请以本次结果为准。可在图表左上角切换全部规则或单条规则。")
        self.trend_note.setObjectName("Muted")
        self.trend_note.setWordWrap(True)
        lay.addWidget(self.trend_note)
        self.trend_empty = QLabel("同一站点抓取两次以上后，这里会显示问题数与高危数走势。")
        self.trend_empty.setObjectName("Muted")
        self.trend_empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.trend_empty)
        self.trend = TrendPanel()
        self.trend.kind_changed.connect(self._on_trend_kind)
        self.trend.picked.connect(self._on_trend_pick)
        lay.addWidget(self.trend)
        lay.addStretch(1)
        return w

    def _update_config_hint(self) -> None:
        if not hasattr(self, "config_hint"):
            return
        v = self.values
        source = {"spider": "整站抓取", "list": "网址列表", "sitemap": "Sitemap"}.get(
            str(v.get("source", "spider")), "整站抓取")
        parts = [
            source,
            f"最多 {int(v.get('max_urls', 3000))} 页",
            f"深度 {int(v.get('max_depth', 8))}",
            f"并发 {int(v.get('workers', 8))}",
            "JS 渲染" if v.get("render") else "不渲染",
        ]
        if v.get("proxy"):
            parts.append("已配代理")
        self.config_hint.setText("当前设置：" + " · ".join(parts))

    def _mode(self) -> str:
        return str(self.mode_combo.currentData() or "spider")

    def _sync_mode_ui(self) -> None:
        if not hasattr(self, "mode_combo"):
            return
        mode = self._mode()
        is_spider = mode == "spider"
        self.site.setVisible(is_spider)
        self.source_edit.setVisible(not is_spider)
        self.browse_btn.setVisible(not is_spider)
        if is_spider:
            self.step_label.setText("① 输入网址")
            self.site.setPlaceholderText("https://www.example.com  或直接填域名")
        elif mode == "list":
            self.step_label.setText("① 网址列表")
            self.source_edit.setPlaceholderText("选择或粘贴 txt / csv 文件路径（一行一个网址）")
        else:
            self.step_label.setText("① Sitemap")
            self.source_edit.setPlaceholderText("https://site.com/sitemap.xml，或选择本地 xml 文件")

    def _set_input_mode(self, mode: str, source_path: str | None = None) -> None:
        if mode not in ("spider", "list", "sitemap"):
            mode = "spider"
        self.values["source"] = mode
        if source_path is not None and (mode != "spider" or source_path):
            self.values["source_path"] = source_path
            self.source_edit.setText(source_path)
        self.mode_combo.blockSignals(True)
        idx = self.mode_combo.findData(mode)
        self.mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.mode_combo.blockSignals(False)
        self._sync_mode_ui()
        self._update_config_hint()

    def _on_mode_changed(self, _index: int = 0) -> None:
        mode = self._mode()
        path = self.source_edit.text().strip() if mode != "spider" else str(self.values.get("source_path", "") or "")
        self._save_settings({**self.values, "source": mode, "source_path": path})
        if mode == "spider":
            self._set_status("已切换到「整站抓取」：输入网址后点开始审计")
        elif mode == "list":
            self._set_status("已切换到「网址列表」：选择或粘贴 txt / csv 文件")
        else:
            self._set_status("已切换到「Sitemap」：填写 sitemap.xml 地址或选择本地 xml")

    def _pick_source(self) -> None:
        mode = self._mode()
        if mode == "list":
            path, _ = QFileDialog.getOpenFileName(
                self, "选择网址列表", "", "网址列表 (*.txt *.csv);;所有文件 (*.*)")
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择 Sitemap", "", "Sitemap (*.xml *.xml.gz *.txt);;所有文件 (*.*)")
        if path:
            self.source_edit.setText(path)
            self._save_settings({**self.values, "source": mode, "source_path": path})
            self._set_status(f"已选择：{Path(path).name}", tooltip=path)

    @staticmethod
    def _sev_match(sev: str, mode: str) -> bool:
        if mode == "all":
            return True
        if mode == "h":
            return sev == "高"
        return sev in ("高", "中")

    # ---------------- 数据加载 ----------------
    def refresh(self) -> None:
        store = AuditStore()
        try:
            self._runs = store.runs(30)
            latest = store.latest_run()
            unfinished = bool(store.unfinished_runs(1))
        finally:
            store.close()
        self.history.blockSignals(True)
        self.history.clear()
        for run in self._runs:
            stats = run.get("stats") or {}
            urls = int(stats.get("urls") or 0)
            self.history.addItem(
                f"{run['site']} · {run['started_at'][5:16]} · {urls} 页",
                int(run["id"]),
            )
        self.history.blockSignals(False)
        running = self.is_running()
        self.resume_btn.setVisible(unfinished and not running)
        self.resume_btn.setEnabled(unfinished and not running)
        self.compare_enabled = len(self._runs) >= 2
        if latest:
            self.history.blockSignals(True)
            self.history.setCurrentIndex(0)
            self.history.blockSignals(False)
            self.load_run(int(latest["id"]))
        else:
            self.run_id = 0
            self._reset_empty_state()

    def _reset_empty_state(self) -> None:
        self.run_id = 0
        self._stats = {}
        self._groups = []
        self._fix_payload = {"rows": [], "totals": {}}
        self._fix_rows = []
        self.fix_table.setRowCount(0)
        self.kind_table.setRowCount(0)
        self.pages_table.setRowCount(0)
        self.kind_hint.setText("0 类")
        self.fix_hint.setText("还没有审计记录，先在上方输入网址开始抓取。")
        self._reset_metrics()
        self._set_status("还没有审计记录")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.accept_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        for act in self._export_actions:
            act.setEnabled(False)
        self._sync_tool_actions(False)
        self.trend.hide()
        self.trend_empty.show()

    def _sync_tool_actions(self, has_data: bool) -> None:
        for act in self._tool_actions_data:
            act.setEnabled(has_data)
        for act in self._tool_actions_compare:
            act.setEnabled(bool(getattr(self, "compare_enabled", False)))

    def _sync_kind_controls(self) -> None:
        has_kind = bool(self._kind)
        self.kind_filter_label.setText(f"筛选：{self._kind}" if has_kind else "")
        self.kind_filter_label.setToolTip(self._kind if has_kind else "")
        self.clear_kind_btn.setVisible(has_kind)
        self.search.setEnabled(not has_kind)
        self.only_issue.setEnabled(not has_kind)
        if has_kind:
            self.search.setToolTip("已按问题类型筛选，点「清除」后可搜索全部 URL")
            self.only_issue.setToolTip("已按问题类型筛选，点「清除」后可按问题筛选页面")
        else:
            self.search.setToolTip("")
            self.only_issue.setToolTip("")

    def _on_history(self, index: int) -> None:
        if index < 0:
            return
        run_id = self.history.itemData(index)
        if run_id:
            self.load_run(int(run_id))

    def _on_trend_kind(self, kind: str) -> None:
        self._trend_kind = kind
        store = AuditStore()
        try:
            if kind:
                payload, full, kinds = trend_mod.kind_series(
                    store, self.run_id, kind, limit=10), None, []
            else:
                payload = None
                full = trend_mod.series(store, self.run_id, limit=10)
                kinds = trend_mod.kind_list(store, self.run_id, limit=10)
        finally:
            store.close()
        if kind and payload:
            self.trend.show_kind(payload)
            points = payload.get("points") or []
        elif full:
            self.trend.set_data(full, kinds=kinds, keep="")
            points = full.get("points") or []
        else:
            points = []
        self.trend_empty.setVisible(len(points) < 2)

    def _on_trend_pick(self, run_id: int) -> None:
        index = self.history.findData(int(run_id))
        if index < 0:
            return
        self.history.blockSignals(True)
        self.history.setCurrentIndex(index)
        self.history.blockSignals(False)
        self.load_run(int(run_id))

    def load_run(self, run_id: int) -> None:
        self.run_id = int(run_id)
        self._kind = ""
        store = AuditStore()
        try:
            stats = store.stats(self.run_id)
            groups = store.issue_groups(self.run_id)
            run = next((r for r in store.runs(50) if int(r["id"]) == self.run_id), None)
            trend = trend_mod.series(store, self.run_id, limit=10)
            kinds = trend_mod.kind_list(store, self.run_id, limit=10)
            keep = self._trend_kind if self._trend_kind in kinds else ""
            kind_trend = trend_mod.kind_series(store, self.run_id, keep, limit=10) if keep else None
            fix_payload = fixq_mod.build(store, self.run_id)
        finally:
            store.close()

        self._stats = stats
        self._groups = groups
        self._fix_payload = fix_payload
        if self._trend_kind not in kinds:
            self._trend_kind = ""

        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.fix_sev_filter.blockSignals(True)
        idx = self.fix_sev_filter.findData("hm")
        if idx >= 0:
            self.fix_sev_filter.setCurrentIndex(idx)
        self.fix_sev_filter.blockSignals(False)
        self.kind_sev_filter.blockSignals(True)
        idx = self.kind_sev_filter.findData("hm")
        if idx >= 0:
            self.kind_sev_filter.setCurrentIndex(idx)
        self.kind_sev_filter.blockSignals(False)

        self._set_metrics(stats)
        self._fill_fixes()
        self._fill_kinds()
        self._fill_pages()

        self.trend.set_data(trend, kinds=kinds, keep=keep)
        points = trend.get("points") or []
        if kind_trend:
            self.trend.show_kind(kind_trend)
            points = kind_trend.get("points") or []
        self.trend_empty.setVisible(len(points) < 2)
        self.trend.setVisible(len(points) >= 2)

        has_data = int(stats.get("urls") or 0) > 0
        self.accept_btn.setEnabled(has_data)
        self.export_btn.setEnabled(has_data)
        for act in self._export_actions:
            act.setEnabled(has_data)
        self._sync_tool_actions(has_data)

        if run:
            self._apply_run_inputs(run)
            if not self.is_running():
                self._set_status(f"{run['started_at']} · {'已完成' if run['status'] == 'done' else run['status']}")
                self.progress.setRange(0, 100)
                self.progress.setValue(100 if has_data else 0)

    def _apply_run_inputs(self, run: dict) -> None:
        try:
            raw = json.loads(run.get("options_json") or "{}")
            if not isinstance(raw, dict):
                raw = {}
        except Exception:
            raw = {}
        mode = str(raw.get("source") or "spider").lower()
        if mode not in ("spider", "list", "sitemap"):
            mode = "spider"
        self._set_input_mode(mode, str(raw.get("source_path") or ""))
        if run.get("site"):
            self.site.setText(str(run.get("site") or ""))

    def _set_metrics(self, stats: dict) -> None:
        self.metrics["urls"].setText(str(stats.get("urls", 0)))
        self.metrics["high"].setText(str(stats.get("high", 0)))
        self.metrics["mid"].setText(str(stats.get("mid", 0)))
        self.metrics["low"].setText(str(stats.get("low", 0)))
        self.metrics["errors"].setText(str(stats.get("errors", 0)))
        self.metrics["avg_ms"].setText(f"{stats.get('avg_ms', 0)}ms")

    def _reset_metrics(self) -> None:
        for key in ("urls", "high", "mid", "low", "errors", "avg_ms"):
            self.metrics[key].setText("0")

    def _update_sev_filter_labels(self) -> None:
        totals = (self._fix_payload or {}).get("totals") or {}
        low_kinds = int(totals.get("low") or 0)
        hm_kinds = int(totals.get("high") or 0) + int(totals.get("mid") or 0)
        for combo in (self.fix_sev_filter, self.kind_sev_filter):
            idx = combo.findData("all")
            if idx >= 0:
                combo.setItemText(idx, f"全部（含低危 {low_kinds} 类）")
            idx = combo.findData("hm")
            if idx >= 0:
                combo.setItemText(idx, f"高 + 中（推荐 · {hm_kinds} 类）")

    def _fill_fixes(self) -> None:
        if not hasattr(self, "fix_table"):
            return
        self._update_sev_filter_labels()
        rows = list((self._fix_payload or {}).get("rows") or [])
        mode = self.fix_sev_filter.currentData() or "hm"
        filtered = [r for r in rows if self._sev_match(str(r.get("severity") or ""), mode)]
        self._fix_rows = filtered
        self.fix_table.setRowCount(0)
        for r in filtered:
            row = self.fix_table.rowCount()
            self.fix_table.insertRow(row)
            self.fix_table.setRowHeight(row, 38)
            action = str(r.get("action") or "")
            samples = list(r.get("sample") or [])
            vals = [
                str(r.get("rank") or ""),
                str(r.get("category") or ""),
                str(r.get("severity") or ""),
                str(r.get("kind") or ""),
                str(r.get("pages") or 0),
                action,
                samples[0] if samples else "—",
            ]
            for col, value in enumerate(vals):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setForeground(QColor(TEXT_MUTED))
                elif col == 2:
                    item.setForeground(QColor(SEV_COLOR.get(str(r.get("severity")), TEXT_SUB)))
                    item.setFont(bold_font())
                elif col == 4:
                    item.setForeground(QColor(TEXT_SUB))
                if col in (3, 5):
                    tip = value
                    if samples:
                        tip += "\n\n样例页：\n" + "\n".join(samples)
                    item.setToolTip(tip)
                elif col == 6:
                    item.setToolTip(value)
                self.fix_table.setItem(row, col, item)
        stats = self._stats or {}
        total_rows = len(rows)
        if not filtered:
            if total_rows == 0:
                self.fix_hint.setText("没有发现问题 —— 当前抓取与诊断没有命中的规则。")
            elif mode == "h":
                self.fix_hint.setText("没有高危问题；可把右侧筛选切到「高 + 中」或「全部」继续看。")
            else:
                self.fix_hint.setText("没有高/中危问题；低优先级项可在右侧筛选切到「全部」查看。")
        else:
            if mode == "all":
                self.fix_hint.setText(
                    f"共 {len(filtered)} 类问题 · 高 {stats.get('high', 0)} 条 / 中 {stats.get('mid', 0)} 条 / 低 {stats.get('low', 0)} 条")
            else:
                self.fix_hint.setText(
                    f"优先修复 {len(filtered)} 类（高 {stats.get('high', 0)} 条 / 中 {stats.get('mid', 0)} 条）"
                    f" · 低优先级 {stats.get('low', 0)} 条已折叠")
        self.fix_open_btn.setEnabled(self.run_id > 0)

    def _fill_kinds(self) -> None:
        if not hasattr(self, "kind_table"):
            return
        mode = self.kind_sev_filter.currentData() or "hm"
        groups = [g for g in self._groups if self._sev_match(str(g.get("severity") or ""), mode)]
        hidden = max(0, len(self._groups) - len(groups))
        if self._kind and not any(g.get("kind") == self._kind for g in groups):
            self._kind = ""
        self.kind_table.setRowCount(0)
        for g in groups:
            row = self.kind_table.rowCount()
            self.kind_table.insertRow(row)
            self.kind_table.setRowHeight(row, 36)
            name = QTableWidgetItem(str(g["kind"]))
            from core.audit.sf_help import help_for
            _d, _t = help_for(str(g["kind"]))
            name.setToolTip(str(g["kind"]) + ("\n\n" + _d if _d else "")
                            + ("\n修复：" + _t if _t else ""))
            self.kind_table.setItem(row, 0, name)
            sev = QTableWidgetItem(str(g["severity"]))
            sev.setForeground(QColor(SEV_COLOR.get(g["severity"], TEXT_SUB)))
            sev.setFont(bold_font())
            self.kind_table.setItem(row, 1, sev)
            count = QTableWidgetItem(str(g["n"]))
            count.setForeground(QColor(TEXT_SUB))
            self.kind_table.setItem(row, 2, count)
        if mode == "all":
            self.kind_hint.setText(f"{len(groups)} 类")
        elif hidden:
            self.kind_hint.setText(f"{len(groups)} 类（低危 {hidden} 类已藏）")
        else:
            self.kind_hint.setText(f"{len(groups)} 类")

    def _fill_pages(self) -> None:
        if not self.run_id:
            return
        self._sync_kind_controls()
        store = AuditStore()
        try:
            if self._kind:
                rows = store.urls_by_kind(self.run_id, self._kind, 800)
            else:
                rows = store.pages(self.run_id, self.search.text().strip(),
                                   self.only_issue.isChecked(), 800)
        finally:
            store.close()
        self.pages_table.setRowCount(0)
        for r in rows:
            row = self.pages_table.rowCount()
            self.pages_table.insertRow(row)
            self.pages_table.setRowHeight(row, TABLE_ROW_HEIGHT)
            status = int(r.get("status") or 0)
            values = [
                str(r.get("url") or ""), str(status),
                "JS" if r.get("rendered") else "",
                str(r.get("title") or ""),
                str(r.get("depth") or 0), str(r.get("inlinks") or 0),
                str(r.get("issues") or 0), f"{r.get('ms') or 0}ms",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 0:
                    item.setForeground(QColor(TEXT_SUB))
                elif col == 1:
                    item.setForeground(QColor(SUCCESS if status == 200 else DANGER))
                elif col == 6 and value not in ("0", ""):
                    item.setForeground(QColor(WARNING))
                    item.setFont(bold_font())
                self.pages_table.setItem(row, col, item)

    # ---------------- 交互 ----------------
    def _on_kind_filter_changed(self, _index: int = 0) -> None:
        self._kind = ""
        self.kind_table.clearSelection()
        self._fill_kinds()
        self._fill_pages()

    def _on_kind(self, row: int, _col: int) -> None:
        item = self.kind_table.item(row, 0)
        if not item:
            return
        self._kind = item.text()
        self._fill_pages()
        self._set_status(f"筛选问题：{self._kind}（{self.pages_table.rowCount()} 页）")

    def _clear_kind(self) -> None:
        self._kind = ""
        self.kind_table.clearSelection()
        self._fill_pages()
        self._set_status("已清除问题类型筛选")

    def _on_fix_pick(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._fix_rows):
            r = self._fix_rows[row]
            self._set_status(f"#{r.get('rank')} {r.get('kind')}：{r.get('action')}")

    def _open_fix_detail(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._fix_rows):
            self._open_issue_detail(str(self._fix_rows[row].get("kind") or ""))

    def _open_issue_detail(self, kind: str) -> None:
        if not kind:
            return
        group = next((g for g in self._groups if g.get("kind") == kind), None)
        if group:
            mode = self.kind_sev_filter.currentData() or "hm"
            if not self._sev_match(str(group.get("severity") or ""), mode):
                idx = self.kind_sev_filter.findData("all")
                if idx >= 0:
                    self.kind_sev_filter.blockSignals(True)
                    self.kind_sev_filter.setCurrentIndex(idx)
                    self.kind_sev_filter.blockSignals(False)
        self._kind = kind
        self._fill_kinds()
        self._fill_pages()
        for r in range(self.kind_table.rowCount()):
            item = self.kind_table.item(r, 0)
            if item and item.text() == kind:
                self.kind_table.selectRow(r)
                break
        self.result_tabs.setCurrentIndex(1)
        self._set_status(f"筛选问题：{kind}（{self.pages_table.rowCount()} 页）")

    def _open_page(self, row: int, _col: int) -> None:
        item = self.pages_table.item(row, 0)
        if item:
            QDesktopServices.openUrl(QUrl(item.text()))

    # ---------------- 工具入口 ----------------
    def open_settings(self) -> None:
        if self.is_running():
            self._set_status("抓取进行中，先停止再改设置")
            return
        dlg = AuditSettingsDialog(self.values, self)
        if dlg.exec() == QDialog.Accepted:
            self._save_settings({**self.values, **dlg.values()})
            self._set_status("设置已保存，下次抓取生效")

    def open_extract_rules(self) -> None:
        dlg = ExtractRulesDialog(list(self.values.get("extract_rules") or []), self)
        if dlg.exec() == QDialog.Accepted:
            rules = dlg.rules()
            self.values["extract_rules"] = rules
            self._settings.setValue("audit/extract_rules", json.dumps(rules, ensure_ascii=False))
            self._set_status(f"已保存 {len(rules)} 条抽取规则")

    def open_compare(self) -> None:
        store = AuditStore()
        try:
            runs = store.runs(30)
        finally:
            store.close()
        if len(runs) < 2:
            self._set_status("至少要有两次抓取才能对比")
            return
        CompareDialog(runs, self.run_id, self).exec()

    def open_search(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再检索")
            return
        SearchDialog(self.run_id, self).exec()

    def open_html_stats(self) -> None:
        if not self.run_id:
            return
        HtmlStatsDialog(self.run_id, self).exec()

    def open_structure(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看结构")
            return
        StructureDialog(self.run_id, self).exec()

    def open_pagination(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看分页")
            return
        PaginationDialog(self.run_id, self).exec()

    def open_anchor(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看锚文本")
            return
        AnchorDialog(self.run_id, self).exec()

    def open_acceptance(self) -> None:
        if not self.run_id:
            return
        AcceptanceDialog(self.run_id, self).exec()

    def open_fixqueue(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看修复队列")
            return
        FixQueueDialog(self.run_id, self).exec()

    def open_directives(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 robots 指令")
            return
        DirectivesDialog(self.run_id, self).exec()

    def open_hreflang(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 hreflang")
            return
        HreflangDialog(self.run_id, self).exec()

    def open_robots(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 robots")
            return
        RobotsDialog(self.run_id, self, site=self.site.text().strip()).exec()

    def open_serp(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 SERP 预览")
            return
        SerpPreviewDialog(self.run_id, self).exec()

    def open_text_suggest(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看标题描述")
            return
        TextSuggestDialog(self.run_id, self).exec()

    def open_sitemap_cov(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 Sitemap 覆盖")
            return
        SitemapCovDialog(self.run_id, self, site=self.site.text().strip()).exec()

    def open_dup_groups(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看重复内容")
            return
        DupGroupDialog(self.run_id, self).exec()

    def open_psi(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再用 PageSpeed")
            return
        PageSpeedDialog(self.run_id, self).exec()

    def open_gsc(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 GSC 收录")
            return
        GscDialog(self.run_id, self).exec()

    def open_gsc_sa(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 GSC 流量")
            return
        GscSaDialog(self.run_id, self).exec()

    def open_metakw(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看 Meta 关键词")
            return
        MetaKeywordsDialog(self.run_id, self).exec()

    def open_external(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看外链")
            return
        ExternalDialog(self.run_id, self).exec()

    def open_linkrank(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看内链权重")
            return
        LinkScoreDialog(self.run_id, self).exec()

    def open_graph(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看站点图")
            return
        GraphDialog(self.run_id, self).exec()

    def open_dashboard(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再看分布")
            return
        DashboardDialog(self.run_id, self).exec()

    def open_segments(self) -> None:
        if not self.run_id:
            self._set_status("先抓一次再分段")
            return
        SegmentsDialog(self.run_id, self, self._settings).exec()

    def _segments(self) -> list[dict]:
        from core.audit.segments import coerce_segment_rules

        raw = self._settings.value("audit/segments", "")
        if not raw:
            return []
        try:
            return coerce_segment_rules(json.loads(raw))
        except Exception:
            return []

    def resume_last(self) -> None:
        if self.is_running():
            self._set_status("正在抓取，先停止再继续")
            return
        store = AuditStore()
        try:
            pending = store.unfinished_runs(1)
            if not pending:
                self._set_status("没有未完成的抓取")
                return
            run = pending[0]
            detail = next((r for r in store.runs(50) if int(r["id"]) == int(run["id"])), {})
            raw = json.loads((detail or {}).get("options_json") or "{}") if detail else {}
        finally:
            store.close()
        allowed = {f.name for f in dc_fields(CrawlOptions)}
        kwargs = {k: v for k, v in raw.items() if k in allowed}
        try:
            options = CrawlOptions(**kwargs)
        except Exception:
            options = CrawlOptions()
        mode = str(getattr(options, "source", "spider") or "spider").lower()
        self._set_input_mode(mode, str(getattr(options, "source_path", "") or ""))
        if run.get("site"):
            self.site.setText(str(run.get("site", "")))
        self._launch(str(run.get("site", "")), options, int(run["id"]))
        self._set_status(f"继续抓取 #{run['id']}（已抓过的页面不会重抓）")

    # ---------------- 运行 ----------------
    def is_running(self) -> bool:
        return bool(self.worker and self.worker.isRunning())

    def start(self) -> None:
        if self.is_running():
            return
        mode = self._mode()
        self.values["source"] = mode
        v = self.values
        source = mode
        site = self.site.text().strip()
        if source in ("list", "sitemap"):
            source_path = self.source_edit.text().strip()
            self.values["source_path"] = source_path
            if not source_path:
                self._set_status("请先选择或填写网址列表文件" if source == "list"
                                 else "请先填写 Sitemap 地址或选择本地 xml 文件")
                self.source_edit.setFocus()
                return
            if site:
                self._settings.setValue("audit/last_site", site)
        else:
            source_path = str(v.get("source_path", "")).strip()
            if not site:
                self._set_status("请先填写起始网址")
                self.site.setFocus()
                return
            self._settings.setValue("audit/last_site", site)
        self._save_settings({**self.values, "source": source, "source_path": source_path})
        options = CrawlOptions(
            max_urls=int(v.get("max_urls", 3000)),
            max_depth=int(v.get("max_depth", 8)),
            workers=int(v.get("workers", 8)),
            timeout=int(v.get("timeout", 20)),
            delay=float(v.get("delay", 0)),
            respect_robots=bool(v.get("respect_robots", True)),
            include_subdomains=bool(v.get("include_subdomains", False)),
            follow_nofollow=bool(v.get("follow_nofollow", False)),
            cookie=str(v.get("cookie", "")),
            auth_mode=str(v.get("auth_mode", "none")),
            auth_user=str(v.get("auth_user", "")),
            auth_pass=str(v.get("auth_pass", "")),
            login_url=str(v.get("login_url", "")),
            login_user_field=str(v.get("login_user_field", "username")),
            login_pass_field=str(v.get("login_pass_field", "password")),
            login_extra=str(v.get("login_extra", "")),
            source=source,
            source_path=source_path,
            render=bool(v.get("render", False)),
            render_wait_ms=int(v.get("render_wait_ms", 1200)),
            render_shots=bool(v.get("render_shots", False)),
            render_axe=bool(v.get("render_axe", False)),
            probe_images=bool(v.get("probe_images", False)),
            custom_js=str(v.get("custom_js", "")),
            extract_rules=list(v.get("extract_rules") or []),
            include_regex=str(v.get("include_regex", "")),
            exclude_regex=str(v.get("exclude_regex", "")),
            proxy=str(v.get("proxy", "")),
            insecure=bool(v.get("insecure", False)),
            throttle_retries=int(v.get("throttle_retries", 2)),
        )
        if v.get("user_agent"):
            options.user_agent = str(v["user_agent"])
        self._launch(site, options)

    def _launch(self, site: str, options: CrawlOptions, resume_run: int = 0) -> None:
        self._kind = ""
        self._fix_rows = []
        self.fix_table.setRowCount(0)
        self.kind_table.setRowCount(0)
        self.pages_table.setRowCount(0)
        self._reset_metrics()
        self._crawl_errors = 0
        self._progress_total = 0
        self._current_max_urls = max(1, int(options.max_urls or 3000))
        self._current_render = bool(options.render)
        self.progress.setRange(0, 0)
        self._set_status("正在续抓…" if resume_run else "正在启动抓取…")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.resume_btn.hide()
        self.mode_combo.setEnabled(False)
        self.site.setEnabled(False)
        self.source_edit.setEnabled(False)
        self.browse_btn.setEnabled(False)
        self.settings_btn.setEnabled(False)
        self.accept_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        for act in self._export_actions:
            act.setEnabled(False)
        for act in self._tool_actions_data:
            act.setEnabled(False)
        for act in self._tool_actions_compare:
            act.setEnabled(False)
        self.fix_hint.setText("抓取进行中，完成后会在这里显示优先修复清单…")
        self.result_tabs.setCurrentIndex(0)

        self.worker = AuditWorker(site, options, self, resume_run=resume_run)
        self.worker.event.connect(self._on_event)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def stop(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.stop_btn.setEnabled(False)
            self._set_status("正在停止…已抓页面会保留，可点「继续未完成」续抓")

    def _on_event(self, ev: dict) -> None:
        etype = ev.get("type")
        if etype == "start":
            seeds = int(ev.get("seeds") or 0)
            self._progress_total = max(1, seeds)
            self.progress.setRange(0, self._progress_total)
            self.progress.setValue(0)
            self._set_status(
                f"开始抓取 · 种子 {seeds} 页 · {'JS 渲染' if self._current_render else '快速抓取'}")
        elif etype == "log":
            text = str(ev.get("text") or "").strip()
            if text:
                self._set_status(text)
        elif etype == "page":
            crawled = int(ev.get("crawled") or 0)
            queued = int(ev.get("queued") or 0)
            inflight = int(ev.get("inflight") or 0)
            known = max(1, crawled + queued + inflight)
            if self._progress_total <= 0:
                self._progress_total = known
            self._progress_total = max(self._progress_total, known)
            self.progress.setRange(0, self._progress_total)
            self.progress.setValue(min(crawled, self._progress_total))
            self.metrics["urls"].setText(str(crawled))
            if int(ev.get("status") or 0) != 200:
                self._crawl_errors += 1
                self.metrics["errors"].setText(str(self._crawl_errors))
            url = str(ev.get("url") or "")
            short = url if len(url) <= 52 else url[:49] + "…"
            self._set_status(
                f"抓取中 · 已抓 {crawled} · 待抓 {queued + inflight} · {short}", tooltip=url)
        elif etype == "diagnose":
            self.progress.setRange(0, 0)
            self._set_status("抓取完成，正在生成诊断与修复优先级…")

    def _on_done(self, run_id: int, stats: dict) -> None:
        self.worker = None
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.mode_combo.setEnabled(True)
        self.site.setEnabled(True)
        self.source_edit.setEnabled(True)
        self.browse_btn.setEnabled(True)
        self.settings_btn.setEnabled(True)
        self._set_metrics(stats)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.refresh()
        self.load_run(int(run_id))
        self.result_tabs.setCurrentIndex(0)
        self._set_status(
            f"完成：{stats.get('urls', 0)} 页 · 高危 {stats.get('high', 0)} 条 / 中危 {stats.get('mid', 0)} 条"
            f" / 低危 {stats.get('low', 0)} 条（低危已折叠）")

    def _on_failed(self, message: str) -> None:
        self.worker = None
        attempted_mode = self._mode()
        attempted_path = self.source_edit.text().strip()
        attempted_site = self.site.text().strip()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.mode_combo.setEnabled(True)
        self.site.setEnabled(True)
        self.source_edit.setEnabled(True)
        self.browse_btn.setEnabled(True)
        self.settings_btn.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.refresh()
        self._set_input_mode(attempted_mode, attempted_path)
        if attempted_site:
            self.site.setText(attempted_site)
        self._set_status(f"抓取失败：{message}")

    # ---------------- 导出 ----------------
    def _default_export_dir(self) -> Path:
        raw = str(self._settings.value("audit/export_dir", "") or "").strip()
        if raw and Path(raw).is_dir():
            return Path(raw)
        loc = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        base = Path(loc) if loc else (Path.home() / "Documents")
        if not base.is_dir():
            base = Path.home()
        return base

    def _remember_export_dir(self, path: str | Path) -> None:
        p = Path(path)
        folder = p if p.is_dir() else p.parent
        if folder.is_dir():
            self._settings.setValue("audit/export_dir", str(folder))

    def _run_site(self) -> str:
        if self.run_id:
            store = AuditStore()
            try:
                run = next((r for r in store.runs(50) if int(r["id"]) == self.run_id), None)
                if run:
                    return str(run.get("site") or "")
            finally:
                store.close()
        return self.site.text().strip() or "site"

    def export(self) -> None:
        if not self.run_id:
            return
        host = _site_host(self._run_site())
        default = str(self._default_export_dir() / f"整站审计_{host}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出整站审计 Excel", default,
                                              "Excel 工作簿 (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        store = AuditStore()
        try:
            export_report(store, self.run_id, path,
                          segments=self._segments(),
                          title=str(self.values.get("report_title", "")),
                          client=str(self.values.get("report_client", "")))
        except Exception as exc:
            self._set_status(f"导出失败：{exc}")
            return
        finally:
            store.close()
        self._remember_export_dir(path)
        self._set_status(f"已导出 Excel：{Path(path).name}", tooltip=path)
        open_path(Path(path).parent)

    def export_csv(self) -> None:
        if not self.run_id:
            return
        chosen = QFileDialog.getExistingDirectory(self, "选择 CSV 导出位置", str(self._default_export_dir()))
        if not chosen:
            return
        host = _site_host(self._run_site())
        outdir = Path(chosen) / f"整站审计_CSV_{host}_{datetime.now().strftime('%Y%m%d_%H%M')}"
        store = AuditStore()
        try:
            files = write_csv_files(store, self.run_id, outdir)
        except Exception as exc:
            self._set_status(f"CSV 导出失败：{exc}")
            return
        finally:
            store.close()
        self._remember_export_dir(chosen)
        self._set_status(f"已导出 {len(files)} 个 CSV 到 {outdir.name}", tooltip=str(outdir))
        open_path(outdir)

    def export_sitemap(self) -> None:
        if not self.run_id:
            return
        host = _site_host(self._run_site())
        default = str(self._default_export_dir() / f"sitemap_{host}_{datetime.now().strftime('%Y%m%d_%H%M')}.xml")
        path, _ = QFileDialog.getSaveFileName(self, "导出 Sitemap XML", default, "Sitemap XML (*.xml)")
        if not path:
            return
        if not path.lower().endswith(".xml"):
            path += ".xml"
        store = AuditStore()
        try:
            export_sitemap(store, self.run_id, path)
            total = len(store.conn.execute(
                "SELECT 1 FROM audit_pages WHERE run_id=?", (self.run_id,)).fetchall())
        except Exception as exc:
            self._set_status(f"Sitemap 导出失败：{exc}")
            return
        finally:
            store.close()
        self._remember_export_dir(path)
        self._set_status(f"Sitemap 已生成：{Path(path).name}（候选 {total} 页，已按可索引/自 canonical 过滤）",
                         tooltip=path)
        open_path(path)

    def open_outdir(self) -> None:
        target = self._default_export_dir()
        if target == Path.home():
            target = app_data_dir() / "audits"
        if not target.is_dir():
            target = app_data_dir() / "audits"
        target.mkdir(parents=True, exist_ok=True)
        open_path(target)

    def _set_status(self, text: str, tooltip: str | None = None) -> None:
        self.status.setText(text)
        self.status.setToolTip(tooltip or text)


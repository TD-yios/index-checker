"""URL 收录查询页面：检查一批 URL 在百度 / 谷歌 / 必应 / 头条是否已被收录。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core.config import ENGINE_LABEL, JobConfig
from core.proxy import normalize_proxy
from core.urlindex import (
    DEVICE_LABEL, STATUS_LABEL, check_urls, export_csv, export_report as export_report_file,
    parse_url_input, retry_plan_by_device, summarize,
)
from ui_dialogs import ProxyTestThread
from ui_shared import (
    ENGINE_ORDER, default_outdir, ghost_button, make_page_head, open_path, primary_button,
    remember_good_proxy, save_query_settings,
)
from ui_theme import (
    BUTTON_HEIGHT_SMALL, CARD_MARGINS, LINK, PAGE_GAP, PAGE_MARGINS, ROW_ERROR_BG, ROW_HIT_BG,
    TABLE_ROW_HEIGHT, repolish,
)

COLUMNS = ["URL", "引擎", "设备", "状态", "排名", "命中标题", "截图", "备注", "检查时间"]
DEFAULT_STATUS = "粘贴 URL、勾选引擎后点「开始查询」。谷歌代理可在本页填写并测试，其余设置沿用「查询设置」。"
SETTINGS_KEY = "urlindex_settings"


class UrlIndexThread(QThread):
    event = Signal(dict)

    def __init__(self, configs: list[JobConfig] | JobConfig, urls: list[str], parent=None,
                 plans: list[dict[str, list[str]] | None] | None = None):
        super().__init__(parent)
        if isinstance(configs, JobConfig):
            configs = [configs]
        self.configs = list(configs)
        self.urls = list(urls)
        self.plans = list(plans) if plans is not None else [None] * len(self.configs)
        if len(self.plans) != len(self.configs):
            raise ValueError("plans 与 configs 数量不一致")
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    @staticmethod
    def _plan_total(cfg: JobConfig, urls: list[str],
                    plan: dict[str, list[str]] | None) -> int:
        if plan is None:
            return len([u for u in urls if (u or "").strip()]) * len(cfg.enabled_engines())
        total = 0
        for engine in cfg.enabled_engines():
            seen: set[str] = set()
            for url in (plan.get(engine) or []):
                value = str(url or "").strip()
                if value and value not in seen:
                    seen.add(value)
                    total += 1
        return total

    def run(self) -> None:
        try:
            multi = len(self.configs) > 1
            totals = [self._plan_total(cfg, self.urls, plan)
                      for cfg, plan in zip(self.configs, self.plans)]
            overall = sum(totals)
            engines_union: list[str] = []
            for cfg in self.configs:
                for engine in cfg.enabled_engines():
                    if engine not in engines_union:
                        engines_union.append(engine)
            all_urls: set[str] = set()
            for plan in self.plans:
                if plan is None:
                    all_urls.update(u for u in self.urls if (u or "").strip())
                else:
                    for bucket in plan.values():
                        all_urls.update(str(u or "").strip() for u in (bucket or [])
                                        if str(u or "").strip())
            self.event.emit({
                "type": "start", "total": overall, "engines": engines_union,
                "urls": len(all_urls), "devices": len(self.configs),
            })
            offset = 0
            stopped = False
            for idx, (cfg, plan) in enumerate(zip(self.configs, self.plans)):
                if self._stop:
                    stopped = True
                    break
                prefix = f"[{DEVICE_LABEL.get(cfg.device, cfg.device)}] " if multi else ""
                state = {"stopped": False}
                base_offset = offset

                def forward(ev, prefix=prefix, state=state, base_offset=base_offset):
                    kind = ev.get("type")
                    if kind == "start":
                        return
                    if kind == "url_result":
                        self.event.emit(ev)
                    elif kind == "progress":
                        self.event.emit({
                            "type": "progress",
                            "done": base_offset + int(ev.get("done") or 0),
                            "total": overall,
                        })
                    elif kind == "done":
                        state["stopped"] = bool(ev.get("stopped"))
                    elif kind == "log":
                        item = dict(ev)
                        if prefix:
                            item["message"] = prefix + str(ev.get("message") or "")
                        self.event.emit(item)

                check_urls(cfg, self.urls, on_event=forward, should_stop=lambda: self._stop,
                           engine_urls=plan)
                if state["stopped"] or self._stop:
                    stopped = True
                    break
                offset += totals[idx]
            self.event.emit({"type": "done", "stopped": stopped, "total": overall})
        except Exception as exc:  # 线程兜底，避免静默死掉
            self.event.emit({"type": "fatal", "message": f"{type(exc).__name__}: {exc}"})


class UrlIndexPage(QWidget):
    def __init__(self, main=None):
        super().__init__(main)
        self.main = main
        self.thread: UrlIndexThread | None = None
        self.rows: list[dict[str, Any]] = []
        self._invalid: list[str] = []
        self._stopped = False
        self._busy = False
        self._proxy_test_worker: ProxyTestThread | None = None
        self._build_ui()
        self._load_state()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        lay.addWidget(make_page_head(
            "URL 收录查询",
            "粘贴一批 URL，逐引擎检查是否已被收录。百度 / 必应 / 头条搜裸地址，谷歌用 site: 限定该地址。",
            eyebrow="收录体检",
        ))

        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        grid = QGridLayout(panel)
        grid.setContentsMargins(*CARD_MARGINS)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        url_label = QLabel("URL")
        url_label.setObjectName("FieldLabel")
        grid.addWidget(url_label, 0, 0, Qt.AlignTop)
        self.url_edit = QPlainTextEdit()
        self.url_edit.setPlaceholderText("一行一个，例如：\nhttps://energee.geely.com/\nhttps://energee.geely.com/zh/news/...")
        self.url_edit.setFixedHeight(88)
        grid.addWidget(self.url_edit, 0, 1, 1, 3)

        engine_label = QLabel("引擎")
        engine_label.setObjectName("FieldLabel")
        grid.addWidget(engine_label, 1, 0)
        engine_box = QWidget()
        engine_row = QHBoxLayout(engine_box)
        engine_row.setContentsMargins(0, 0, 0, 0)
        engine_row.setSpacing(12)
        self.engine_checks: dict[str, QCheckBox] = {}
        for key in ENGINE_ORDER:
            box = QCheckBox(ENGINE_LABEL.get(key, key))
            if key == "google":
                box.setToolTip("需要谷歌代理有海外出口，否则会超时；可在下方「谷歌代理」填写")
            self.engine_checks[key] = box
            engine_row.addWidget(box)
        engine_row.addSpacing(10)
        device_label = QLabel("设备")
        device_label.setObjectName("FieldLabel")
        self.device_combo = QComboBox()
        self.device_combo.addItem("PC 端", "desktop")
        self.device_combo.addItem("移动端", "mobile")
        self.device_combo.addItem("两端都跑", "both")
        self.device_combo.setMinimumWidth(104)
        self.device_combo.setToolTip(
            "可选 PC 端 / 移动端 / 两端都跑；两端都跑会依次用桌面浏览器和手机模拟各查一遍，"
            "结果分别标注设备。"
        )
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        device_label.setBuddy(self.device_combo)
        engine_row.addWidget(device_label)
        engine_row.addWidget(self.device_combo)
        engine_row.addStretch(1)
        grid.addWidget(engine_box, 1, 1, 1, 3)

        proxy_label = QLabel("谷歌代理")
        proxy_label.setObjectName("FieldLabel")
        grid.addWidget(proxy_label, 2, 0)
        self.google_proxy_edit = QLineEdit()
        self.google_proxy_edit.setPlaceholderText("http://127.0.0.1:7897（仅谷歌使用，留空则直连）")
        self.google_proxy_edit.setToolTip("仅支持 HTTP / HTTPS 代理，例：http://127.0.0.1:7897；修改后随「开始查询」保存到「查询设置」")
        self.google_proxy_edit.setClearButtonEnabled(True)
        grid.addWidget(self.google_proxy_edit, 2, 1)
        self.google_proxy_test_btn = ghost_button("测试")
        self.google_proxy_test_btn.setFixedWidth(56)
        self.google_proxy_test_btn.setFixedHeight(BUTTON_HEIGHT_SMALL)
        self.google_proxy_test_btn.setToolTip("通过当前填写的谷歌代理访问 Google，测试连通性")
        self.google_proxy_test_btn.clicked.connect(self._test_google_proxy)
        grid.addWidget(self.google_proxy_test_btn, 2, 2, Qt.AlignVCenter)
        self.google_proxy_status = QLabel("")
        self.google_proxy_status.setObjectName("ProxyStatus")
        self.google_proxy_status.setMinimumWidth(70)
        grid.addWidget(self.google_proxy_status, 2, 3)

        actions = QWidget()
        arow = QHBoxLayout(actions)
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(8)
        self.start_btn = primary_button("开始查询")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.retry_btn = ghost_button("重试异常")
        self.retry_btn.setEnabled(False)
        self.retry_btn.setToolTip("只重新查询状态为安全验证 / 网络超时 / 页面异常的结果")
        self.retry_btn.clicked.connect(self.retry_abnormal)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        self.report_btn = ghost_button("导出报告")
        self.report_btn.setToolTip("导出 Excel 报告：汇总统计 + 逐条明细（嵌入结果截图），并登记到报告中心")
        self.report_btn.clicked.connect(self.export_report)
        self.clear_btn = ghost_button("清空结果")
        self.clear_btn.clicked.connect(self.clear_results)
        for btn in (self.start_btn, self.stop_btn, self.retry_btn, self.csv_btn,
                    self.report_btn, self.clear_btn):
            arow.addWidget(btn)
        arow.addStretch(1)
        grid.addWidget(actions, 3, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        lay.addWidget(panel)

        stats = QWidget()
        stats.setObjectName("Panel")
        stats.setAttribute(Qt.WA_StyledBackground, True)
        stats_row = QHBoxLayout(stats)
        stats_row.setContentsMargins(16, 10, 16, 10)
        stats_row.setSpacing(22)
        self.stat_total = self._stat(stats_row, "检查项", "0")
        self.stat_indexed = self._stat(stats_row, "已收录", "0")
        self.stat_not_indexed = self._stat(stats_row, "未收录", "0")
        self.stat_bad = self._stat(stats_row, "异常", "0")
        stats_row.addStretch(1)
        self.status = QLabel(DEFAULT_STATUS)
        self.status.setObjectName("Caption")
        stats_row.addWidget(self.status)
        lay.addWidget(stats)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("ResultTable")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setColumnWidth(1, 76)
        self.table.setColumnWidth(2, 62)
        self.table.setColumnWidth(3, 80)
        self.table.setColumnWidth(4, 52)
        self.table.setColumnWidth(6, 54)
        self.table.setColumnWidth(7, 220)
        self.table.setColumnWidth(8, 76)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4, 6, 7, 8):
            header.setSectionResizeMode(col, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.doubleClicked.connect(self._open_cell)
        lay.addWidget(self.table, 1)

    @staticmethod
    def _stat(row: QHBoxLayout, label: str, value: str) -> QLabel:
        box = QVBoxLayout()
        box.setSpacing(2)
        cap = QLabel(label)
        cap.setObjectName("Caption")
        num = QLabel(value)
        num.setObjectName("StatValue")
        box.addWidget(cap)
        box.addWidget(num)
        row.addLayout(box)
        return num

    # ---------------- 状态持久化 ----------------
    def _query_defaults(self) -> dict[str, Any]:
        return dict(getattr(self.main, "query_settings", None) or {})

    def _read_state(self) -> dict[str, Any]:
        settings = getattr(self.main, "settings", None)
        if settings is not None:
            try:
                raw = settings.value(SETTINGS_KEY, "")
                if raw:
                    loaded = json.loads(raw)
                    if isinstance(loaded, dict):
                        return loaded
            except Exception:
                pass
        return {}

    def _saved_device_mode(self) -> str:
        raw = str(self._read_state().get("device") or "").strip().lower()
        return raw if raw in ("desktop", "mobile", "both") else ""

    def _set_device_combo(self, device: str) -> None:
        idx = {"desktop": 0, "mobile": 1, "both": 2}.get(str(device or "").strip().lower(), 0)
        self.device_combo.blockSignals(True)
        self.device_combo.setCurrentIndex(idx)
        self.device_combo.blockSignals(False)

    def _load_state(self) -> None:
        data = self._read_state()
        defaults = self._query_defaults().get("engines") or {}
        chosen = data.get("engines") if isinstance(data.get("engines"), list) else None
        if chosen is None:
            chosen = [n for n in ENGINE_ORDER if defaults.get(n)]
        if not chosen:
            chosen = ["baidu", "bing"]
        for key, box in self.engine_checks.items():
            box.setChecked(key in chosen)
        self.url_edit.setPlainText(str(data.get("urls") or ""))
        proxies = self._query_defaults().get("proxies") or {}
        self.google_proxy_edit.setText(str(proxies.get("google") or ""))
        if self._saved_device_mode() == "both":
            self._set_device_combo("both")
        else:
            device = str(self._query_defaults().get("device") or "desktop").strip().lower()
            self._set_device_combo(device)

    def _save_state(self) -> None:
        settings = getattr(self.main, "settings", None)
        if settings is None:
            return
        try:
            settings.setValue(SETTINGS_KEY, json.dumps({
                "engines": [k for k, b in self.engine_checks.items() if b.isChecked()],
                "urls": self.url_edit.toPlainText(),
                "device": self._selected_device(),
            }, ensure_ascii=False))
        except Exception:
            pass

    def refresh(self) -> None:
        """切页时调用：结果保留，空闲且没有结果时把状态条恢复成提示语。"""
        if not self.is_running() and hasattr(self, "device_combo"):
            if self._saved_device_mode() == "both":
                device = "both"
            else:
                device = str(self._query_defaults().get("device") or "desktop").strip().lower()
            idx = {"desktop": 0, "mobile": 1, "both": 2}.get(device, 0)
            if self.device_combo.currentIndex() != idx:
                self._set_device_combo(device)
        if not self.rows and not self.is_running() and self.status.text() != DEFAULT_STATUS:
            self._set_status(DEFAULT_STATUS)

    def _set_status(self, text: str) -> None:
        """状态条只放一行：过长就截断，完整内容挂 tooltip。"""
        short = text if len(text) <= 58 else text[:57] + "…"
        self.status.setText(short)
        self.status.setToolTip(text)

    def _notify_side(self, text: str) -> None:
        """把本页运行状态同步到主窗口侧栏（与关键词查询共用侧栏状态位）。"""
        setter = getattr(self.main, "set_side_task", None)
        if callable(setter):
            try:
                setter("urlindex", text)
            except Exception:
                pass

    # ---------------- 配置 ----------------
    def _selected_device(self) -> str:
        value = str(self.device_combo.currentData() or "").strip().lower()
        return value if value in ("desktop", "mobile", "both") else "desktop"

    def _selected_devices(self) -> list[str]:
        mode = self._selected_device()
        return ["desktop", "mobile"] if mode == "both" else [mode]

    def _persist_device(self, device: str | None = None) -> None:
        mode = str(device or self._selected_device()).strip().lower()
        if mode not in ("desktop", "mobile", "both"):
            mode = "desktop"
        # 「查询设置」只有桌面端 / 移动端两档；URL 页选「两端都跑」时不覆盖关键词查询配置
        if mode == "both":
            return
        main = getattr(self, "main", None)
        qs = getattr(main, "query_settings", None) if main is not None else None
        if not isinstance(qs, dict) or qs.get("device") == mode:
            return
        qs["device"] = mode
        settings = getattr(main, "settings", None)
        if settings is not None:
            try:
                save_query_settings(settings, qs)
            except Exception:
                pass

    def _on_device_changed(self, _index: int | None = None) -> None:
        self._persist_device()
        self._save_state()

    def _build_config(self, engines: list[str], device: str | None = None,
                      output_dir: str | None = None) -> JobConfig:
        mode = str(device or self._selected_device()).strip().lower()
        if mode not in ("desktop", "mobile"):
            mode = "desktop"
        values = self._query_defaults()
        proxies = values.get("proxies") or {}
        delay_avg = float(values.get("delay") or 2.0)
        warmup_raw = str(values.get("warmup") or "")
        warmup_urls = [
            u for u in (x.strip() for x in warmup_raw.replace("，", ",").replace("；", ",").split(","))
            if u.startswith("http")
        ]
        return JobConfig(
            engines={
                n: {"enabled": n in engines, "proxy": str(proxies.get(n) or "")}
                for n in ENGINE_ORDER
            },
            max_pages=1,
            results_per_page=10,
            headless=bool(values.get("headless", True)),
            device=mode,
            humanize=bool(values.get("humanize", True)),
            captcha_retry=int(values.get("captcha_retry", 3) or 0),
            captcha_solver=str(values.get("captcha_solver") or "none"),
            captcha_platform=str(values.get("captcha_platform") or "ttshitu"),
            captcha_user=str(values.get("captcha_user") or ""),
            captcha_pass=str(values.get("captcha_pass") or ""),
            captcha_typeid=str(values.get("captcha_typeid") or ""),
            delay_min=delay_avg * 0.7,
            delay_max=delay_avg * 1.5,
            warmup_urls=warmup_urls,
            screenshot_on_hit=True,
            screenshot_all_pages=True,
            output_dir=str(output_dir or (default_outdir() / "URL收录查询" / datetime.now().strftime("%Y%m%d_%H%M%S"))),
        )

    # ---------------- 谷歌代理测试（与「查询设置」共用 ProxyTestThread） ----------------
    def _set_google_proxy_status(self, text: str, state: str = "idle") -> None:
        label = self.google_proxy_status
        label.setText(text)
        label.setToolTip(text)
        label.setProperty("state", state)
        repolish(label)

    def _test_google_proxy(self) -> None:
        proxy = self.google_proxy_edit.text().strip()
        if not proxy:
            self._set_google_proxy_status("先填写代理地址", "error")
            return
        self.google_proxy_test_btn.setEnabled(False)
        self._set_google_proxy_status("测试中…", "busy")
        worker = ProxyTestThread("google", proxy, self)
        self._proxy_test_worker = worker
        worker.result.connect(self._on_google_proxy_result)
        worker.finished.connect(self._on_google_proxy_test_finished)
        worker.start()

    def _on_google_proxy_result(self, engine: str, ok: bool, message: str) -> None:
        if engine != "google":
            return
        if ok:
            proxy = self.google_proxy_edit.text().strip()
            settings = getattr(self.main, "settings", None)
            if settings is not None:
                try:
                    remember_good_proxy(settings, "google", proxy)
                except Exception:
                    pass
            message += " · 已记住"
        self._set_google_proxy_status(message, "ok" if ok else "error")
        self.google_proxy_test_btn.setEnabled(True)

    def _on_google_proxy_test_finished(self) -> None:
        self.google_proxy_test_btn.setEnabled(True)
        worker = self._proxy_test_worker
        self._proxy_test_worker = None
        if worker is not None:
            worker.deleteLater()

    def _persist_google_proxy(self, proxy: str) -> None:
        """把谷歌代理同步写回 query_settings（与「查询设置」共用同一份配置）。"""
        values = self._query_defaults()
        proxies = dict(values.get("proxies") or {})
        if str(proxies.get("google") or "").strip() == proxy:
            return
        proxies["google"] = proxy
        values["proxies"] = proxies
        if self.main is not None:
            self.main.query_settings = values
        settings = getattr(self.main, "settings", None)
        if settings is not None:
            try:
                save_query_settings(settings, values)
            except Exception:
                pass

    # ---------------- 运行 ----------------
    def is_running(self) -> bool:
        return bool(self._busy)

    def _resolve_google_proxy(self) -> bool:
        """校验本页谷歌代理并写回 query_settings；返回是否可以继续。"""
        proxy = self.google_proxy_edit.text().strip()
        if proxy:
            try:
                proxy = normalize_proxy(proxy)
            except ValueError as exc:
                QMessageBox.warning(self, "谷歌代理地址无效", str(exc))
                self.google_proxy_edit.setFocus()
                return False
            self.google_proxy_edit.setText(proxy)
        else:
            ret = QMessageBox.question(
                self, "谷歌未配置代理",
                "谷歌代理为空，境内直连大概率超时。\n仍要检查谷歌吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if ret != QMessageBox.Yes:
                return False
        self._persist_google_proxy(proxy)
        return True

    def _launch(self, plans_by_device: dict[str, dict[str, list[str]]], status_text: str) -> None:
        self._busy = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.retry_btn.setEnabled(False)
        self._set_status(status_text)
        devices = [d for d in ("desktop", "mobile") if plans_by_device.get(d)]
        clean: dict[str, dict[str, list[str]]] = {}
        all_urls: list[str] = []
        total = 0
        out_dir = str(default_outdir() / "URL收录查询" / datetime.now().strftime("%Y%m%d_%H%M%S"))
        configs: list[JobConfig] = []
        plans: list[dict[str, list[str]]] = []
        for dev in devices:
            plan_d = plans_by_device.get(dev) or {}
            cleaned: dict[str, list[str]] = {}
            for engine in ENGINE_ORDER:
                bucket: list[str] = []
                seen: set[str] = set()
                for url in (plan_d.get(engine) or []):
                    value = str(url or "").strip()
                    if value and value not in seen:
                        seen.add(value)
                        bucket.append(value)
                if bucket:
                    cleaned[engine] = bucket
                    total += len(bucket)
                    for url in bucket:
                        if url not in all_urls:
                            all_urls.append(url)
            if not cleaned:
                continue
            engines_d = [n for n in ENGINE_ORDER if cleaned.get(n)]
            configs.append(self._build_config(engines_d, device=dev, output_dir=out_dir))
            plans.append(cleaned)
        self._notify_side(f"URL 收录查询中 · 0/{total}")
        self.thread = UrlIndexThread(configs, all_urls, self, plans=plans)
        self.thread.event.connect(self.on_event)
        self.thread.finished.connect(self.on_finished)
        self.thread.start()

    @staticmethod
    def _device_of(row: dict[str, Any]) -> str:
        return "mobile" if str(row.get("device") or "").strip().lower() == "mobile" else "desktop"

    def retry_abnormal(self) -> None:
        """只重试状态为异常的条目（安全验证 / 网络超时 / 页面异常），保留各自的设备模式。"""
        if self.is_running():
            return
        grouped = retry_plan_by_device(self.rows)
        if not grouped:
            QMessageBox.information(self, "没有异常项", "当前没有状态为安全验证 / 网络超时 / 页面异常的记录。")
            return
        plans_by_device: dict[str, dict[str, list[str]]] = {}
        for (engine, device), urls in grouped.items():
            plans_by_device.setdefault(device, {}).setdefault(engine, []).extend(urls)
        all_engines = {engine for engine, _ in grouped}
        if "google" in all_engines and not self._resolve_google_proxy():
            return
        self._persist_device()
        keys = {(engine, device, url) for (engine, device), urls in grouped.items()
                for url in urls}
        self.rows = [
            r for r in self.rows
            if (str(r.get("engine") or ""), self._device_of(r), str(r.get("url") or "")) not in keys
        ]
        self._rebuild_table()
        self._refresh_stats()
        self._invalid = []
        self._stopped = False
        count = sum(len(v) for v in grouped.values())
        self._launch(plans_by_device, f"正在重试 {count} 个异常项…")

    def start(self) -> None:
        if self.is_running():
            return
        urls, invalid = parse_url_input(self.url_edit.toPlainText())
        if not urls:
            QMessageBox.information(self, "缺少 URL", "先粘贴要检查的 URL，一行一个。")
            return
        engines = [k for k, b in self.engine_checks.items() if b.isChecked()]
        if not engines:
            QMessageBox.information(self, "没有选引擎", "至少勾选一个搜索引擎。")
            return
        if "google" in engines and not self._resolve_google_proxy():
            return
        self._persist_device()
        self._save_state()
        self._invalid = invalid
        self._stopped = False
        self.rows = []
        self.table.setRowCount(0)
        self._refresh_stats()
        modes = self._selected_devices()
        plan = {e: list(urls) for e in engines}
        plans_by_device = {dev: {e: list(urls) for e in engines} for dev in modes}
        device_part = f" × {len(modes)} 个设备" if len(modes) > 1 else ""
        self._launch(
            plans_by_device,
            f"正在启动浏览器…（{len(urls)} 个 URL × {len(engines)} 个引擎{device_part}）",
        )

    def stop(self) -> None:
        if self.thread is not None:
            self.thread.stop()
            self._set_status("正在停止…")
            if self.is_running():
                self._notify_side("正在停止 URL 收录查询…")

    # ---------------- 事件 ----------------
    def on_event(self, event: dict[str, Any]) -> None:
        logger = getattr(self.main, "logger", None)
        if logger is not None:
            try:
                record = dict(event)
                record.setdefault("page", "urlindex")
                logger.write(record)
            except Exception:
                pass
        kind = event.get("type")
        if kind == "start":
            total = int(event.get("total") or 0)
            note = f"（已忽略 {len(self._invalid)} 行无效输入）" if self._invalid else ""
            devices = int(event.get("devices") or 1)
            device_text = f" × {devices} 个设备" if devices > 1 else ""
            self._set_status(
                f"开始检查 {event.get('urls')} 个 URL × {len(event.get('engines') or [])} 个引擎{device_text}，共 {total} 项{note}"
            )
        elif kind == "log":
            msg = str(event.get("message") or "")
            if msg:
                self._set_status(msg)
        elif kind == "url_result":
            self._add_row(dict(event.get("result") or {}))
            self._refresh_stats()
        elif kind == "progress":
            done = int(event.get("done") or 0)
            total = int(event.get("total") or 0)
            s = summarize(self.rows)
            self._set_status(
                f"{done}/{total} · 已收录 {s['indexed']} · 未收录 {s['not_indexed']} · 异常 {s['abnormal']}"
            )
            self._notify_side(f"URL 收录查询中 · {done}/{total}")
        elif kind == "done":
            self._stopped = bool(event.get("stopped"))
        elif kind == "fatal":
            QMessageBox.warning(self, "URL 收录查询中断", str(event.get("message") or "未知错误"))
            self._set_status(f"中断：{event.get('message')}")

    def on_finished(self) -> None:
        self._busy = False
        self._notify_side("")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        s = summarize(self.rows)
        self.retry_btn.setEnabled(s["abnormal"] > 0)
        if not self.rows:
            self._set_status("没有结果，检查 URL 和引擎后重试。")
            return
        head = "已停止" if self._stopped else "完成"
        self._set_status(
            f"{head}：{s['total']} 项 · 已收录 {s['indexed']} · 未收录 {s['not_indexed']} · 异常 {s['abnormal']}"
        )

    def _refresh_stats(self) -> None:
        s = summarize(self.rows)
        self.stat_total.setText(str(s["total"]))
        self.stat_indexed.setText(str(s["indexed"]))
        self.stat_not_indexed.setText(str(s["not_indexed"]))
        self.stat_bad.setText(str(s["abnormal"]))
        if hasattr(self, "retry_btn"):
            self.retry_btn.setEnabled((not self.is_running()) and s["abnormal"] > 0)

    def _add_row(self, result: dict[str, Any]) -> None:
        self.rows.append(result)
        self._render_row(result)

    def _rebuild_table(self) -> None:
        self.table.setRowCount(0)
        for result in self.rows:
            self._render_row(result)

    def _render_row(self, result: dict[str, Any]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        status = str(result.get("status") or "")
        position = result.get("position")
        checked_at = str(result.get("checked_at") or "")
        screenshot = str(result.get("screenshot") or "")
        device_key = str(result.get("device") or "").strip().lower()
        device_text = str(result.get("device_label") or "").strip()
        if not device_text:
            device_text = {"desktop": "桌面端", "mobile": "移动端"}.get(device_key, "—")
        cells = [
            str(result.get("url") or ""),
            str(result.get("engine_label") or ""),
            device_text,
            STATUS_LABEL.get(status, status),
            str(position) if position not in (None, "") else "—",
            str(result.get("title") or ""),
            "查看" if screenshot else "—",
            str(result.get("note") or ""),
            checked_at[-8:] if len(checked_at) >= 8 else checked_at,
        ]
        for col, text in enumerate(cells):
            cell = QTableWidgetItem(text)
            if col == 0:
                tip = text
                query = str(result.get("query") or "")
                hit_url = str(result.get("hit_url") or "")
                if query:
                    tip += f"\n查询词：{query}"
                if hit_url:
                    tip += f"\n命中链接：{hit_url}"
                cell.setToolTip(tip)
            elif col == 5:
                hit_url = str(result.get("hit_url") or "")
                cell.setToolTip(f"{text}\n{hit_url}".strip() if hit_url else text)
            elif col == 6:
                if screenshot:
                    cell.setData(Qt.UserRole, screenshot)
                    cell.setToolTip(Path(screenshot).name)
                    cell.setForeground(QColor(LINK))
                else:
                    cell.setToolTip("未生成截图")
            elif col in (7, 8):
                cell.setToolTip(checked_at if col == 8 and checked_at else text)
            self.table.setItem(row, col, cell)
        color = QColor()
        if status == "indexed":
            color = QColor(ROW_HIT_BG)
        elif status not in ("not_indexed",):
            color = QColor(ROW_ERROR_BG)
        if color.isValid():
            for col in range(len(COLUMNS)):
                cell = self.table.item(row, col)
                if cell:
                    cell.setBackground(color)

    def _open_cell(self, index) -> None:
        row, col = index.row(), index.column()
        if row < 0 or row >= len(self.rows):
            return
        if col == 6:
            screenshot = str(self.rows[row].get("screenshot") or "")
            if screenshot:
                open_path(screenshot)
            return
        self.open_row(row)

    def open_row(self, row: int | None = None) -> None:
        if row is None:
            row = self.table.currentRow()
        if row < 0 or row >= len(self.rows):
            return
        result = self.rows[row]
        target = str(result.get("search_url") or result.get("hit_url") or result.get("url") or "")
        if target.startswith("http"):
            QDesktopServices.openUrl(QUrl(target))

    # ---------------- 导出 / 清空 ----------------
    def export(self) -> None:
        if not self.rows:
            QMessageBox.information(self, "没有结果", "先跑一次查询再导出。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 URL 收录结果", "URL收录查询.csv", "CSV (*.csv)")
        if not path:
            return
        saved = export_csv(path, self.rows)
        self._set_status(f"已导出：{saved}")

    def export_report(self) -> None:
        if not self.rows:
            QMessageBox.information(self, "没有结果", "先跑一次查询再导出报告。")
            return
        base_dir = None
        for row in self.rows:
            shot = str(row.get("screenshot") or "").strip()
            if shot:
                candidate = Path(shot).parent.parent
                if candidate.exists():
                    base_dir = candidate
                    break
        if base_dir is None:
            base_dir = default_outdir() / "URL收录查询" / datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            base_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        default = base_dir / "URL收录查询报告.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "导出 URL 收录报告", str(default), "Excel 报告 (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            saved = export_report_file(path, self.rows)
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        main = getattr(self, "main", None)
        if main is not None:
            try:
                if hasattr(main, "_remember_report_dir"):
                    main._remember_report_dir(str(Path(saved).parent))
                page = getattr(main, "reports_page", None)
                if page is not None:
                    page.refresh()
            except Exception:
                pass
        self._set_status(f"报告已导出：{saved}")

    def clear_results(self) -> None:
        if self.is_running():
            QMessageBox.information(self, "查询进行中", "先停止当前查询再清空。")
            return
        self.rows = []
        self.table.setRowCount(0)
        self._refresh_stats()
        self._set_status(DEFAULT_STATUS)
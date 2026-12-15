"""关键词挖掘页面：六引擎下拉词递归收割，结果可直接进关键词库。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QGridLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.suggest import (
    ENGINE_LABELS, ENGINE_ORDER, NEEDS_PROXY, HarvestOptions, SuggestItem,
    export_csv, google_ready, harvest, load_settings, save_settings,
)
from ui_shared import ghost_button, make_divider, make_page_head, primary_button
from ui_theme import CARD_MARGINS, PAGE_GAP, PAGE_MARGINS, TEXT_MUTED, bold_font


class HarvestThread(QThread):
    event = Signal(dict)

    def __init__(self, options: HarvestOptions, parent=None):
        super().__init__(parent)
        self.options = options
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            harvest(self.options, on_event=self.event.emit, should_stop=lambda: self._stop)
        except Exception as exc:  # 兜底，避免线程静默死掉
            self.event.emit({"type": "fatal", "message": f"{type(exc).__name__}: {exc}"})


class CheckThread(QThread):
    done = Signal(bool, str)

    def __init__(self, proxy: str, parent=None):
        super().__init__(parent)
        self.proxy = proxy

    def run(self) -> None:
        try:
            ok, msg = google_ready(self.proxy)
        except Exception as exc:
            ok, msg = False, f"{type(exc).__name__}: {exc}"
        self.done.emit(ok, msg)


class ProxyDialog(QDialog):
    """只存一个代理地址，格式与 URL 提交模块一致。"""

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Google 出口代理")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(10)

        title = QLabel("Google 出口代理")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel("Google 联想接口在境内直连会超时。填一个海外出口的 http 或 socks5 代理，"
                     "只用于 Google 这一栏，其它引擎仍走直连。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.edit = QLineEdit(current)
        self.edit.setPlaceholderText("http://127.0.0.1:7897 或 socks5://127.0.0.1:7891")
        lay.addWidget(self.edit)

        hint = QLabel("留空表示不使用代理，Google 将被跳过。")
        hint.setObjectName("Caption")
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = ghost_button("取消")
        cancel.clicked.connect(self.reject)
        ok = primary_button("保存")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def value(self) -> str:
        return self.edit.text().strip()


class SuggestPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.app = parent
        self.library = getattr(parent, "library", None)
        self.thread: HarvestThread | None = None
        self.checker: CheckThread | None = None
        self.items: dict[str, SuggestItem] = {}
        self.rows: dict[str, int] = {}
        self.errors = 0
        self.requests_made = 0
        self.settings = load_settings()
        self._build_ui()
        self._load_settings()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        lay.addWidget(make_page_head(
            "关键词挖掘",
            "六引擎下拉词递归收割，去重合并后可直接进关键词库。",
            eyebrow="关键词资产",
        ))

        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        grid = QGridLayout(panel)
        grid.setContentsMargins(*CARD_MARGINS)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        seed_label = QLabel("种子词")
        seed_label.setObjectName("FieldLabel")
        grid.addWidget(seed_label, 0, 0, Qt.AlignTop)
        self.seed_edit = QPlainTextEdit()
        self.seed_edit.setPlaceholderText("一行一个，例如：\n储能\n储能电池")
        self.seed_edit.setFixedHeight(88)
        grid.addWidget(self.seed_edit, 0, 1, 1, 3)

        engine_label = QLabel("引擎")
        engine_label.setObjectName("FieldLabel")
        grid.addWidget(engine_label, 1, 0)
        engine_box = QWidget()
        engine_row = QHBoxLayout(engine_box)
        engine_row.setContentsMargins(0, 0, 0, 0)
        engine_row.setSpacing(12)
        self.engine_checks: dict[str, QCheckBox] = {}
        for key in ENGINE_ORDER:
            box = QCheckBox(ENGINE_LABELS[key])
            if key in NEEDS_PROXY:
                box.setToolTip("境内直连会超时，需要单独配海外出口")
            self.engine_checks[key] = box
            engine_row.addWidget(box)
        self.proxy_btn = ghost_button("Google 代理")
        self.proxy_btn.clicked.connect(self.edit_proxy)
        engine_row.addWidget(self.proxy_btn)
        self.proxy_state = QLabel("")
        self.proxy_state.setObjectName("Caption")
        engine_row.addWidget(self.proxy_state)
        engine_row.addStretch(1)
        grid.addWidget(engine_box, 1, 1, 1, 3)

        params = QWidget()
        prow = QHBoxLayout(params)
        prow.setContentsMargins(0, 0, 0, 0)
        prow.setSpacing(8)

        def add_param(label: str, widget: QWidget) -> None:
            cap = QLabel(label)
            cap.setObjectName("Caption")
            prow.addWidget(cap)
            prow.addWidget(widget)

        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(1, 3)
        self.depth_spin.setValue(2)
        self.depth_spin.setFixedWidth(64)
        add_param("递归层数", self.depth_spin)

        self.cap_spin = QSpinBox()
        self.cap_spin.setRange(5, 300)
        self.cap_spin.setValue(60)
        self.cap_spin.setFixedWidth(76)
        add_param("每层扩展", self.cap_spin)

        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.0, 2.0)
        self.delay_spin.setSingleStep(0.05)
        self.delay_spin.setValue(0.15)
        self.delay_spin.setFixedWidth(76)
        add_param("间隔秒", self.delay_spin)

        prow.addStretch(1)
        grid.addWidget(params, 2, 1, 1, 3)

        actions = QWidget()
        arow = QHBoxLayout(actions)
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(8)
        self.start_btn = primary_button("开始挖掘")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn = ghost_button("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.copy_btn = ghost_button("复制全部")
        self.copy_btn.clicked.connect(self.copy_all)
        self.csv_btn = ghost_button("导出 CSV")
        self.csv_btn.clicked.connect(self.export)
        self.import_btn = ghost_button("导入关键词库")
        self.import_btn.clicked.connect(self.import_to_library)
        for btn in (self.start_btn, self.stop_btn, self.copy_btn, self.csv_btn, self.import_btn):
            arow.addWidget(btn)
        arow.addStretch(1)
        grid.addWidget(actions, 3, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        lay.addWidget(panel)

        self.status = QLabel("填种子词后点「开始挖掘」。Google 需要先配海外出口，否则会跳过。")
        self.status.setObjectName("Caption")
        lay.addWidget(self.status)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["关键词", "来源引擎", "引擎数", "层级"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setColumnWidth(1, 300)
        self.table.setColumnWidth(2, 62)
        self.table.setColumnWidth(3, 52)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        lay.addWidget(self.table, 1)

    # ---------------- 配置 ----------------
    def _load_settings(self) -> None:
        proxy = str(self.settings.get("google_proxy") or "")
        self.google_proxy = proxy
        engines = self.settings.get("engines") or ENGINE_ORDER[:5]
        for key, box in self.engine_checks.items():
            box.setChecked(key in engines)
        self.depth_spin.setValue(int(self.settings.get("depth") or 2))
        self.cap_spin.setValue(int(self.settings.get("cap") or 60))
        self.delay_spin.setValue(float(self.settings.get("delay") or 0.15))
        self.seed_edit.setPlainText(str(self.settings.get("seeds") or ""))
        self._sync_proxy_label()
        if self.engine_checks["google"].isChecked() and not proxy:
            self.engine_checks["google"].setChecked(False)

    def _save_settings(self) -> None:
        self.settings = {
            "google_proxy": self.google_proxy,
            "engines": [k for k, b in self.engine_checks.items() if b.isChecked()],
            "depth": self.depth_spin.value(),
            "cap": self.cap_spin.value(),
            "delay": round(self.delay_spin.value(), 2),
            "seeds": self.seed_edit.toPlainText(),
        }
        save_settings(self.settings)

    def _sync_proxy_label(self) -> None:
        if self.google_proxy:
            self.proxy_state.setText("已配置代理")
            self.proxy_state.setToolTip(self.google_proxy)
        else:
            self.proxy_state.setText("未配置代理")
            self.proxy_state.setToolTip("Google 在境内直连会超时，配了代理才能勾选")

    def edit_proxy(self) -> None:
        dlg = ProxyDialog(self.google_proxy, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.google_proxy = dlg.value()
        self._sync_proxy_label()
        self._save_settings()

    # ---------------- 运行 ----------------
    def seeds(self) -> list[str]:
        return [line.strip() for line in self.seed_edit.toPlainText().splitlines() if line.strip()]

    def start(self) -> None:
        if self.thread is not None and self.thread.isRunning():
            return
        seeds = self.seeds()
        if not seeds:
            QMessageBox.information(self, "缺少种子词", "先在「种子词」里每行填一个关键词。")
            return
        engines = [k for k, b in self.engine_checks.items() if b.isChecked()]
        if not engines:
            QMessageBox.information(self, "没有选引擎", "至少勾选一个搜索引擎。")
            return
        self._save_settings()
        if "google" in engines:
            self.status.setText("正在校验 Google 出口…")
            self.checker = CheckThread(self.google_proxy, self)
            self.checker.done.connect(lambda ok, msg: self._checked(ok, msg, engines, seeds))
            self.checker.start()
            self.start_btn.setEnabled(False)
            return
        self._run(engines, seeds)

    def _checked(self, ok: bool, message: str, engines: list[str], seeds: list[str]) -> None:
        self.start_btn.setEnabled(True)
        if ok:
            self.status.setText(f"Google 出口可用：{message}")
            self._run(engines, seeds)
            return
        self.engine_checks["google"].setChecked(False)
        QMessageBox.warning(
            self, "Google 跳过",
            f"{message}\n\n本次先跑其它引擎；配好代理后再勾选 Google。",
        )
        rest = [e for e in engines if e != "google"]
        if rest:
            self._run(rest, seeds)

    def _run(self, engines: list[str], seeds: list[str]) -> None:
        options = HarvestOptions(
            seeds=seeds,
            engines=engines,
            depth=self.depth_spin.value(),
            cap_per_layer=self.cap_spin.value(),
            delay=round(self.delay_spin.value(), 2),
            google_proxy=self.google_proxy,
        )
        self.items.clear()
        self.rows.clear()
        self.errors = 0
        self.requests_made = 0
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.stop_btn.setEnabled(True)
        self.start_btn.setEnabled(False)
        self.status.setText("开始抓取…")

        self.thread = HarvestThread(options, self)
        self.thread.event.connect(self.on_event)
        self.thread.finished.connect(self.on_finished)
        self.thread.start()

    def stop(self) -> None:
        if self.thread is not None:
            self.thread.stop()
            self.status.setText("正在停止…")

    def on_finished(self) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.table.rowCount():
            self.table.setSortingEnabled(True)
            self.table.sortItems(2, Qt.DescendingOrder)
        self.status.setText(
            f"完成：{self.table.rowCount()} 个词 · 请求 {self.requests_made} 次 · 失败 {self.errors} 次"
            if self.table.rowCount() else "没有抓到结果，检查种子词和网络后重试。"
        )

    # ---------------- 事件 ----------------
    def on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind in ("word", "hit"):
            word = str(event.get("word") or "")
            row = self.rows.get(word)
            if row is None:
                row = self.table.rowCount()
                self.table.insertRow(row)
                self.rows[word] = row
                self.table.setItem(row, 0, QTableWidgetItem(word))
                self.table.setItem(row, 1, QTableWidgetItem(""))
                self.table.setItem(row, 2, QTableWidgetItem("0"))
                self.table.setItem(row, 3, QTableWidgetItem(""))
                item = SuggestItem(word)
                self.items[word] = item
            sources = str(event.get("sources") or "")
            self.table.item(row, 1).setText(sources)
            self.table.item(row, 2).setText(str(event.get("count") or 0))
            if not self.table.item(row, 3).text():
                self.table.item(row, 3).setText(str(event.get("layer") or ""))
        elif kind == "progress":
            self.requests_made = int(event.get("requests") or 0)
            self.errors = int(event.get("errors") or 0)
            self.status.setText(
                f"第 {event.get('layer')} 层 {event.get('done')}/{event.get('total')} · "
                f"已收 {event.get('words')} 词 · 请求 {self.requests_made} · 失败 {self.errors}"
            )
        elif kind == "error":
            self.errors += 1
            label = ENGINE_LABELS.get(str(event.get("engine")), str(event.get("engine")))
            self.status.setText(f"{label} 抓「{event.get('word')}」失败：{event.get('message')}")
        elif kind == "fatal":
            QMessageBox.warning(self, "挖掘中断", str(event.get("message") or "未知错误"))
            self.status.setText(f"中断：{event.get('message')}")

    # ---------------- 导出 / 导入 ----------------
    def _selected_items(self) -> list[SuggestItem]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows:
            rows = list(range(self.table.rowCount()))
        out: list[SuggestItem] = []
        for row in rows:
            word = self.table.item(row, 0).text()
            sources = self.table.item(row, 1).text()
            item = self.items.get(word) or SuggestItem(word)
            item.engines = {k for k, label in ENGINE_LABELS.items() if label in sources}
            item.layer = int(self.table.item(row, 3).text() or 1)
            out.append(item)
        return out

    def copy_all(self) -> None:
        words = [self.table.item(row, 0).text() for row in range(self.table.rowCount())]
        if not words:
            return
        QGuiApplication.clipboard().setText("\n".join(words))
        self.status.setText(f"已复制 {len(words)} 个关键词到剪贴板。")

    def export(self) -> None:
        if not self.table.rowCount():
            QMessageBox.information(self, "没有结果", "先跑一次挖掘再导出。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出关键词", "关键词挖掘.csv", "CSV (*.csv)")
        if not path:
            return
        saved = export_csv(path, self._selected_items())
        self.status.setText(f"已导出：{saved}")

    def import_to_library(self) -> None:
        if self.library is None:
            QMessageBox.warning(self, "无法导入", "关键词库未初始化。")
            return
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows:
            rows = list(range(self.table.rowCount()))
        if not rows:
            QMessageBox.information(self, "没有结果", "先跑一次挖掘再导入。")
            return
        brands = [b["brand"] for b in self.library.brands() if b.get("brand")]
        if brands:
            brand, ok = QInputDialog.getItem(
                self, "导入到哪个品牌", f"将导入 {len(rows)} 个关键词：", brands, 0, False
            )
            if not ok:
                return
        else:
            brand, ok = QInputDialog.getText(self, "新建品牌", "品牌名：")
            if not ok or not brand.strip():
                return
            brand = brand.strip()
        target = self.library.brand_url(brand) if hasattr(self.library, "brand_url") else ""
        entries = [{
            "brand": brand,
            "keyword": self.table.item(row, 0).text(),
            "target_url": target,
        } for row in rows]
        added = self.library.add_many(entries)
        skipped = len(entries) - int(added or 0)
        QMessageBox.information(
            self, "导入完成",
            f"品牌「{brand}」新增 {added} 个关键词，跳过重复 {skipped} 个。",
        )
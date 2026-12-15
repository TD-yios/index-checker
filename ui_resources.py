"""外链资源库对话框：从 seolink 公共页抓资源、分类查看、批量自动提交。"""
from __future__ import annotations

import csv
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.backlink_submit import SubmitOptions, Submitter
from core.seolink import (
    KIND_LABEL, ResourceStore, SeolinkClient, crawl, normalize_domain,
)
from ui_shared import danger_button, ghost_button, primary_button
from ui_theme import (
    CARD_MARGINS, DIALOG_GAP, DIALOG_MARGINS, ROW_ERROR_BG, ROW_HIT_BG,
    TABLE_ROW_HEIGHT,
)

STATUS_LABEL = {
    "pending": "待提交", "ok": "已打开", "http_error": "HTTP 异常",
    "verify": "遇验证", "error": "失败",
}


class CrawlThread(QThread):
    progress = Signal(str)
    done = Signal(dict)

    def __init__(self, store: ResourceStore, domain: str, pages: int):
        super().__init__()
        self.store = store
        self.domain = domain
        self.pages = pages
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            already = self.store.crawled_pages(self.domain)
            todo = [p for p in range(1, self.pages + 1) if p not in already]
            if not todo:
                self.done.emit({"added": 0, "fetched": 0, "stored": self.store.stats(self.domain)["total"]})
                return
            info = crawl(self.store, self.domain, pages=todo, sleep=0.5,
                         on_progress=lambda e: self.progress.emit(
                             f"第 {e.get('page')} 页：{e.get('rows', 0)} 条，累计新增 {e.get('added', 0)}"),
                         should_stop=lambda: self._stop)
            self.done.emit(info)
        except Exception as exc:
            self.progress.emit(f"抓取出错：{exc}")
            self.done.emit({"error": str(exc)})


class SubmitThread(QThread):
    one = Signal(dict)
    done = Signal(dict)

    def __init__(self, store: ResourceStore, ids: list[int], options: SubmitOptions):
        super().__init__()
        self.store = store
        self.ids = ids
        self.options = options
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            sub = Submitter(self.store, self.options, on_event=self.one.emit,
                            should_stop=lambda: self._stop)
            self.done.emit(sub.run(self.ids))
        except Exception as exc:
            self.done.emit({"error": str(exc)})


class ResourceDialog(QDialog):
    def __init__(self, parent=None, store: ResourceStore | None = None, domain: str = ""):
        super().__init__(parent)
        self.store = store or ResourceStore()
        self.setWindowTitle("外链资源库 · Seolink")
        self.resize(1180, 760)
        self.thread: QThread | None = None
        self.submit_thread: SubmitThread | None = None
        self.rows: list[dict[str, Any]] = []
        self._build_ui()
        if domain:
            self.domain_edit.setText(normalize_domain(domain))
        self.refresh()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        top = QWidget()
        top.setObjectName("Panel")
        row = QHBoxLayout(top)
        row.setContentsMargins(*CARD_MARGINS)
        row.setSpacing(8)
        row.addWidget(QLabel("目标域名"))
        self.domain_edit = QLineEdit()
        self.domain_edit.setPlaceholderText("www.example.com")
        self.domain_edit.setMinimumWidth(220)
        row.addWidget(self.domain_edit)
        row.addWidget(QLabel("抓取页数"))
        self.pages_spin = QSpinBox()
        self.pages_spin.setRange(1, 2148)
        self.pages_spin.setValue(5)
        self.pages_spin.setToolTip("公共页每页 10 条，全量约 2148 页 / 21476 条")
        row.addWidget(self.pages_spin)
        self.crawl_btn = primary_button("抓取资源")
        self.crawl_btn.clicked.connect(self.start_crawl)
        row.addWidget(self.crawl_btn)
        self.open_page_btn = ghost_button("打开官方执行页")
        self.open_page_btn.setToolTip("seolink 自带的浏览器端自动执行页（?autorun=1）")
        self.open_page_btn.clicked.connect(self.open_autorun)
        row.addWidget(self.open_page_btn)
        row.addStretch(1)
        self.stat_label = QLabel("—")
        self.stat_label.setObjectName("Caption")
        row.addWidget(self.stat_label)
        lay.addWidget(top)

        hint = QLabel(
            "说明：这批资源里绝大多数是「?q=域名」查询页，打开即完成，属于曝光而非可传权重的外链；"
            "能真正留下链接的是目录/黄页类，需要人工补表单。提交层只做真实打开与记录，不绕验证码。"
        )
        hint.setObjectName("Caption")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("分类"))
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("全部", "")
        for key, label in KIND_LABEL.items():
            self.kind_combo.addItem(label, key)
        self.kind_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.kind_combo)
        bar.addWidget(QLabel("状态"))
        self.status_combo = QComboBox()
        self.status_combo.addItem("全部", "")
        for key, label in STATUS_LABEL.items():
            self.status_combo.addItem(label, key)
        self.status_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.status_combo)
        bar.addStretch(1)
        bar.addWidget(QLabel("本次提交"))
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 500)
        self.batch_spin.setValue(50)
        bar.addWidget(self.batch_spin)
        bar.addWidget(QLabel("条"))
        self.visible_check = QCheckBox("显示浏览器窗口")
        self.visible_check.setChecked(True)
        bar.addWidget(self.visible_check)
        self.submit_btn = primary_button("开始提交")
        self.submit_btn.clicked.connect(self.start_submit)
        bar.addWidget(self.submit_btn)
        self.stop_btn = danger_button("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_all)
        bar.addWidget(self.stop_btn)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setObjectName("ResultTable")
        self.table.setHorizontalHeaderLabels(["ID", "资源 URL", "分类", "状态", "HTTP", "时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (2, 3, 4, 5):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        self.progress_label = QLabel("空闲")
        self.progress_label.setObjectName("Caption")
        foot.addWidget(self.progress_label)
        foot.addStretch(1)
        self.reset_btn = ghost_button("重置失败项")
        self.reset_btn.clicked.connect(self.reset_failed)
        self.export_btn = ghost_button("导出 CSV")
        self.export_btn.clicked.connect(self.export_csv)
        close = ghost_button("关闭")
        close.clicked.connect(self.accept)
        foot.addWidget(self.reset_btn)
        foot.addWidget(self.export_btn)
        foot.addWidget(close)
        lay.addLayout(foot)

    # ---------------- 数据 ----------------
    def domain(self) -> str:
        return normalize_domain(self.domain_edit.text())

    def refresh(self) -> None:
        dom = self.domain()
        if not dom:
            return
        fixed = self.store.pick_domain(dom)
        if fixed and fixed != dom:
            self.domain_edit.setText(fixed)
            dom = fixed
        self.rows = self.store.items(
            dom,
            kind=str(self.kind_combo.currentData() or ""),
            status=str(self.status_combo.currentData() or ""),
            limit=500,
        )
        st = self.store.stats(dom)
        kinds = dict(self.store.kind_stats(dom))
        total = st["total"]
        self.stat_label.setText(
            f"已入库 {total} 条 · 待提交 {st['pending']} · 完成 {st['done']} "
            f"（查询曝光 {kinds.get('query', 0)} / 目录 {kinds.get('directory', 0)} / "
            f"其它 {kinds.get('other', 0) + kinds.get('whois', 0)}）"
        )
        self.table.setRowCount(len(self.rows))
        for i, item in enumerate(self.rows):
            status = str(item.get("last_status") or "pending")
            cells = [str(item["id"]), item["url"], KIND_LABEL.get(item["kind"], item["kind"]),
                     STATUS_LABEL.get(status, status), str(item.get("last_http") or "-"),
                     item.get("last_run_at") or "-"]
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if c == 1:
                    cell.setToolTip(item.get("detail") or text)
                self.table.setItem(i, c, cell)
            color = None
            if status == "ok":
                color = QColor_(ROW_HIT_BG)
            elif status in ("http_error", "verify", "error"):
                color = QColor_(ROW_ERROR_BG)
            if color is not None:
                for c in range(6):
                    it = self.table.item(i, c)
                    if it:
                        it.setBackground(color)

    # ---------------- 动作 ----------------
    def start_crawl(self) -> None:
        if self.thread and self.thread.isRunning():
            return
        dom = self.domain()
        self.crawl_btn.setEnabled(False)
        self.progress_label.setText("准备抓取…")
        self.thread = CrawlThread(self.store, dom, self.pages_spin.value())
        self.thread.progress.connect(self.progress_label.setText)
        self.thread.done.connect(self._crawl_done)
        self.thread.start()

    def _crawl_done(self, info: dict) -> None:
        self.crawl_btn.setEnabled(True)
        if info.get("error"):
            self.progress_label.setText(f"抓取失败：{info['error']}")
        else:
            self.progress_label.setText(
                f"抓取完成：新增 {info.get('added', 0)} 条，库内共 {info.get('stored', 0)} 条")
        self.refresh()

    def start_submit(self) -> None:
        if self.submit_thread and self.submit_thread.isRunning():
            return
        dom = self.domain()
        kind = str(self.kind_combo.currentData() or "")
        ids = self.store.pending_ids(dom, kind=kind, limit=self.batch_spin.value())
        if not ids:
            self.progress_label.setText("没有待提交的资源，换分类或先抓取")
            return
        opt = SubmitOptions(
            workers=1, timeout_ms=20000, wait_ms=500, retry=0,
            headless=not self.visible_check.isChecked(), delay=0.3,
        )
        self.submit_btn.setEnabled(False)
        self.crawl_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.progress_label.setText(f"提交中 0/{len(ids)}")
        self.submit_thread = SubmitThread(self.store, ids, opt)
        self.submit_thread.one.connect(self._on_one)
        self.submit_thread.done.connect(self._submit_done)
        self.submit_thread.start()

    def _on_one(self, event: dict) -> None:
        self.progress_label.setText(
            f"提交中 {event.get('done')}/{event.get('total')} · "
            f"{STATUS_LABEL.get(event.get('status'), event.get('status'))} · "
            f"{(event.get('url') or '')[:60]}"
        )

    def _submit_done(self, info: dict) -> None:
        self.submit_btn.setEnabled(True)
        self.crawl_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if info.get("error"):
            self.progress_label.setText(f"提交失败：{info['error']}")
        else:
            self.progress_label.setText(
                f"提交完成：成功 {info.get('ok', 0)} · 失败 {info.get('fail', 0)} "
                f"（其中遇验证 {info.get('verify', 0)}）")
        self.refresh()

    def stop_all(self) -> None:
        if self.thread and self.thread.isRunning():
            self.thread.stop()
        if self.submit_thread and self.submit_thread.isRunning():
            self.submit_thread.stop()
        self.progress_label.setText("正在停止…")

    def reset_failed(self) -> None:
        n = self.store.reset_failed(self.domain())
        self.progress_label.setText(f"已重置 {n} 条失败记录为待提交")
        self.refresh()

    def open_autorun(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        url = SeolinkClient().autorun_url(self.domain())
        QDesktopServices.openUrl(QUrl(url))
        self.progress_label.setText(f"已用默认浏览器打开：{url}")

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出资源库", "外链资源.csv", "CSV (*.csv)")
        if not path:
            return
        rows = self.store.items(self.domain(), limit=100000)
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(["ID", "URL", "分类", "状态", "HTTP", "时间", "详情"])
                for r in rows:
                    w.writerow([r["id"], r["url"], KIND_LABEL.get(r["kind"], r["kind"]),
                                STATUS_LABEL.get(r["last_status"], r["last_status"]),
                                r["last_http"], r["last_run_at"], r["detail"]])
        except Exception as exc:
            QMessageBox.warning(self, "外链资源库", f"导出失败：{exc}")
            return
        self.progress_label.setText(f"已导出 {len(rows)} 条到 {path}")


def QColor_(hex_value: str):
    from PySide6.QtGui import QColor

    return QColor(hex_value)
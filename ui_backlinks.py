"""外链台账页面：录入外部站点的链接，定期巡检存活 / nofollow / 页面异常。"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.audit.options import CrawlOptions
from core.backlinks import (
    STATUS_ERROR, STATUS_HTTP_ERROR, STATUS_LABEL, STATUS_MISSING, STATUS_NOFOLLOW,
    STATUS_OK, STATUS_UNCHECKED, BacklinkStore, check_backlink, normalize_range,
)
from ui_shared import danger_button, ghost_button, make_page_head, primary_button
from ui_theme import (
    CARD_MARGINS, DIALOG_GAP, DIALOG_MARGINS, PAGE_GAP, PAGE_MARGINS, ROW_ERROR_BG,
    ROW_HIT_BG, TABLE_ROW_HEIGHT,
)

COLUMNS = ["站点", "外链页面", "目标 URL", "锚文本", "状态", "HTTP", "上次巡检"]


class BacklinkCheckThread(QThread):
    """后台串行巡检：慢站点不拖住界面，逐个回传结果。"""

    progress = Signal(int, int)
    one_done = Signal(int, dict)
    finished_all = Signal()

    def __init__(self, store: BacklinkStore, ids: list[int], options: CrawlOptions | None = None):
        super().__init__()
        self.store = store
        self.ids = list(ids)
        self.options = options

    def run(self) -> None:  # noqa: D401
        total = len(self.ids)
        for index, item_id in enumerate(self.ids, start=1):
            item = self.store.get(item_id)
            if item:
                res = check_backlink(item["page_url"], item["target_url"], self.options)
                if not self.isInterruptionRequested():
                    self.store.save_check(item_id, res)
                    self.one_done.emit(item_id, res)
            self.progress.emit(index, total)
        self.finished_all.emit()


class BacklinkDialog(QDialog):
    """新增 / 编辑一条外链记录。"""

    def __init__(self, parent=None, record: dict | None = None):
        super().__init__(parent)
        self.record = record or {}
        self.setWindowTitle("编辑外链" if record else "新增外链")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        card = QWidget()
        card.setObjectName("Panel")
        form = QGridLayout(card)
        form.setContentsMargins(*CARD_MARGINS)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)

        self.site_edit = QLineEdit(str(self.record.get("site") or ""))
        self.site_edit.setPlaceholderText("例如：知乎回答 / 搜狐号软文 / 行业目录")
        self.page_edit = QLineEdit(str(self.record.get("page_url") or ""))
        self.page_edit.setPlaceholderText("外链所在的页面地址，例如 https://zhuanlan.zhihu.com/p/xxx")
        self.target_edit = QLineEdit(str(self.record.get("target_url") or ""))
        self.target_edit.setPlaceholderText("要保护的落地页，例如 https://energee.geely.com/")
        self.anchor_edit = QLineEdit(str(self.record.get("anchor") or ""))
        self.anchor_edit.setPlaceholderText("可选：当时的锚文本，方便核对是否被改")
        self.note_edit = QPlainTextEdit(str(self.record.get("note") or ""))
        self.note_edit.setPlaceholderText("可选：备注，例如「2026-12 发布，编辑已确认」")
        self.note_edit.setFixedHeight(70)

        rows = [
            ("站点", self.site_edit),
            ("外链页面", self.page_edit),
            ("目标 URL", self.target_edit),
            ("锚文本", self.anchor_edit),
        ]
        for row, (label, widget) in enumerate(rows):
            lab = QLabel(label)
            lab.setObjectName("FieldLabel")
            form.addWidget(lab, row, 0)
            form.addWidget(widget, row, 1)
        lab = QLabel("备注")
        lab.setObjectName("FieldLabel")
        form.addWidget(lab, 4, 0, Qt.AlignTop)
        form.addWidget(self.note_edit, 4, 1)
        form.setColumnStretch(1, 1)
        lay.addWidget(card)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = ghost_button("取消")
        cancel.clicked.connect(self.reject)
        save = primary_button("保存")
        save.clicked.connect(self._save)
        footer.addWidget(cancel)
        footer.addWidget(save)
        lay.addLayout(footer)

    def _save(self) -> None:
        page = normalize_range(self.page_edit.text())
        target = normalize_range(self.target_edit.text())
        if not page or not target:
            QMessageBox.warning(self, "外链台账", "外链页面和目标 URL 都要填。")
            return
        if not page.startswith("http") or not target.startswith("http"):
            QMessageBox.warning(self, "外链台账", "两个地址都要是 http(s) 开头。")
            return
        self.accept()

    def values(self) -> dict[str, str]:
        return {
            "site": self.site_edit.text().strip(),
            "page_url": normalize_range(self.page_edit.text()),
            "target_url": normalize_range(self.target_edit.text()),
            "anchor": self.anchor_edit.text().strip(),
            "note": self.note_edit.toPlainText().strip(),
        }


class BacklinksPage(QWidget):
    def __init__(self, main, store: BacklinkStore | None = None):
        super().__init__()
        self.main = main
        self.store = store or BacklinkStore()
        self.thread: BacklinkCheckThread | None = None
        self._rows: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        self.add_btn = primary_button("新增外链")
        self.add_btn.clicked.connect(self.add_item)
        self.head = make_page_head(
            "外链台账",
            "记录别人站点上指向你的链接，定期巡检：还活着吗、有没有被改成 nofollow、页面是不是挂了。",
            "站外权重",
            [self.add_btn],
        )
        lay.addWidget(self.head)

        stats = QWidget()
        stats.setObjectName("Panel")
        stats.setAttribute(Qt.WA_StyledBackground, True)
        stats_row = QHBoxLayout(stats)
        stats_row.setContentsMargins(16, 10, 16, 10)
        stats_row.setSpacing(22)
        self.stat_total = self._stat(stats_row, "台账", "0")
        self.stat_ok = self._stat(stats_row, "存活", "0")
        self.stat_nofollow = self._stat(stats_row, "nofollow", "0")
        self.stat_bad = self._stat(stats_row, "异常 / 丢失", "0")
        stats_row.addStretch(1)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("Caption")
        stats_row.addWidget(self.status_label)
        lay.addWidget(stats)

        panel = QWidget()
        panel.setObjectName("Panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(16, 12, 16, 12)
        panel_lay.setSpacing(8)

        bar = QHBoxLayout()
        title = QLabel("外链清单")
        title.setObjectName("SectionTitle")
        bar.addWidget(title)
        hint = QLabel("双击打开外链页面；巡检会抓取页面并匹配指向目标 URL 的链接。")
        hint.setObjectName("Caption")
        bar.addWidget(hint)
        bar.addStretch(1)
        self.res_btn = ghost_button("资源库")
        self.res_btn.setToolTip("从 seolink 公共页抓外链资源并批量自动提交")
        self.res_btn.clicked.connect(self.open_resources)
        self.check_all_btn = ghost_button("巡检全部")
        self.check_all_btn.clicked.connect(lambda: self.check_items(all_items=True))
        self.check_sel_btn = ghost_button("巡检选中")
        self.check_sel_btn.clicked.connect(lambda: self.check_items(all_items=False))
        self.import_btn = ghost_button("导入 CSV")
        self.import_btn.clicked.connect(self.import_csv)
        self.export_btn = ghost_button("导出 CSV")
        self.export_btn.clicked.connect(self.export_csv)
        self.edit_btn = ghost_button("编辑")
        self.edit_btn.clicked.connect(self.edit_item)
        self.del_btn = danger_button("删除")
        self.del_btn.clicked.connect(self.delete_items)
        for b in (self.res_btn, self.check_all_btn, self.check_sel_btn, self.import_btn,
                  self.export_btn, self.edit_btn, self.del_btn):
            bar.addWidget(b)
        panel_lay.addLayout(bar)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("ResultTable")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        for col in (4, 5, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(self.open_row)
        panel_lay.addWidget(self.table, 1)
        lay.addWidget(panel, 1)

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

    # ---------------- 数据 ----------------
    def refresh(self) -> None:
        self._rows = self.store.items()
        self._fill_table()
        self._refresh_stats()

    def _refresh_stats(self) -> None:
        s = self.store.summary()
        self.stat_total.setText(str(s["total"]))
        self.stat_ok.setText(str(s["ok"]))
        self.stat_nofollow.setText(str(s["nofollow"]))
        self.stat_bad.setText(str(s["bad"]))

    def _fill_table(self) -> None:
        self.table.setRowCount(len(self._rows))
        for row, item in enumerate(self._rows):
            self._fill_row(row, item)
        self.check_all_btn.setEnabled(bool(self._rows) and not self._running())
        self.check_sel_btn.setEnabled(bool(self._rows) and not self._running())

    def _fill_row(self, row: int, item: dict) -> None:
        status = str(item.get("last_status") or STATUS_UNCHECKED)
        cells = [
            item.get("site") or "-",
            item.get("page_url") or "",
            item.get("target_url") or "",
            item.get("anchor") or "-",
            STATUS_LABEL.get(status, status),
            str(item.get("last_http") or "-"),
            item.get("last_check_at") or "未巡检",
        ]
        for col, text in enumerate(cells):
            cell = QTableWidgetItem(str(text))
            if col in (1, 2):
                cell.setToolTip(str(text))
            self.table.setItem(row, col, cell)

        color = QColor()
        if status == STATUS_OK:
            color = QColor(ROW_HIT_BG)
        elif status in (STATUS_NOFOLLOW, STATUS_HTTP_ERROR, STATUS_MISSING, STATUS_ERROR):
            color = QColor(ROW_ERROR_BG)
        if color.isValid():
            for col in range(len(COLUMNS)):
                cell = self.table.item(row, col)
                if cell:
                    cell.setBackground(color)
        detail = item.get("last_detail") or ""
        if detail:
            for col in range(len(COLUMNS)):
                cell = self.table.item(row, col)
                if cell:
                    cell.setToolTip(f"{cell.text()}\n{detail}")

    def _running(self) -> bool:
        return bool(self.thread and self.thread.isRunning())

    # ---------------- 操作 ----------------
    def add_item(self) -> None:
        dlg = BacklinkDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        values = dlg.values()
        item_id = self.store.add(values["site"], values["page_url"],
                                 values["target_url"], values["anchor"], values["note"])
        if not item_id:
            QMessageBox.information(self, "外链台账", "这条记录已经存在（同一页面 + 同一目标）。")
            return
        self.refresh()
        self.table.selectRow(0)

    def current_item(self) -> dict | None:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        if not rows:
            return None
        row = rows[0]
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def selected_items(self) -> list[dict]:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [self._rows[r] for r in rows if 0 <= r < len(self._rows)]

    def edit_item(self) -> None:
        item = self.current_item()
        if not item:
            return
        dlg = BacklinkDialog(self, item)
        if dlg.exec() != QDialog.Accepted:
            return
        self.store.update(int(item["id"]), **dlg.values())
        self.refresh()

    def delete_items(self) -> None:
        items = self.selected_items()
        if not items:
            return
        if QMessageBox.question(self, "外链台账", f"删除选中的 {len(items)} 条记录？") != QMessageBox.Yes:
            return
        self.store.delete([int(x["id"]) for x in items])
        self.refresh()

    def open_row(self) -> None:
        item = self.current_item()
        if not item:
            return
        QDesktopServices.openUrl(QUrl(str(item.get("page_url") or "")))

    def open_resources(self) -> None:
        from PySide6.QtCore import QUrl

        from ui_resources import ResourceDialog

        domain = ""
        if self._rows:
            domain = str(self._rows[0].get("target_url") or "")
            try:
                domain = QUrl(domain).host() or domain
            except Exception:
                pass
        dlg = ResourceDialog(self, domain=domain)
        dlg.exec()
        self.refresh()

    def check_items(self, all_items: bool) -> None:
        if self._running():
            return
        targets = self._rows if all_items else self.selected_items()
        ids = [int(x["id"]) for x in targets]
        if not ids:
            QMessageBox.information(self, "外链台账", "先选中要巡检的记录。")
            return
        self.status_label.setText(f"巡检中 0/{len(ids)}")
        self.thread = BacklinkCheckThread(self.store, ids, CrawlOptions(max_urls=1, timeout=20, only_html=True))
        self.thread.progress.connect(self._on_progress)
        self.thread.one_done.connect(self._on_one_done)
        self.thread.finished_all.connect(self._on_all_done)
        self.check_all_btn.setEnabled(False)
        self.check_sel_btn.setEnabled(False)
        self.thread.start()

    def _on_progress(self, done: int, total: int) -> None:
        self.status_label.setText(f"巡检中 {done}/{total}")

    def _on_one_done(self, item_id: int, res: dict) -> None:
        for row, item in enumerate(self._rows):
            if int(item["id"]) == int(item_id):
                item.update({
                    "last_status": res.get("status"),
                    "last_http": res.get("http"),
                    "last_nofollow": 1 if res.get("nofollow") else 0,
                    "last_detail": res.get("detail"),
                })
                self._fill_row(row, item)
                break
        self._refresh_stats()

    def _on_all_done(self) -> None:
        self.status_label.setText("巡检完成")
        self.check_all_btn.setEnabled(bool(self._rows))
        self.check_sel_btn.setEnabled(bool(self._rows))

    def import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入外链台账", "", "CSV (*.csv);;所有文件 (*.*)")
        if not path:
            return
        try:
            added = self.store.import_csv(path)
        except Exception as exc:
            QMessageBox.warning(self, "外链台账", f"导入失败：{exc}")
            return
        self.refresh()
        QMessageBox.information(self, "外链台账", f"导入 {added} 条。")

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出外链台账", "外链台账.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            count = self.store.export_csv(path)
        except Exception as exc:
            QMessageBox.warning(self, "外链台账", f"导出失败：{exc}")
            return
        QMessageBox.information(self, "外链台账", f"已导出 {count} 条到 {path}")
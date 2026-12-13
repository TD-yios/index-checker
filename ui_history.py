from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.query_history import change_counts, diff_results
from ui_shared import ghost_button, make_page_head, open_path
from ui_theme import (
    DANGER, PAGE_GAP, PAGE_MARGINS, SUCCESS, TABLE_ROW_HEIGHT, TEXT_FAINT,
    TEXT_SUB, WARNING, bold_font,
)

RUN_STATUS = {
    "running": "进行中",
    "completed": "已完成",
    "stopped": "已停止",
    "interrupted": "已中断",
    "error": "失败",
}

CHANGE_FILTERS = [
    ("全部变化", "all"),
    ("新收录 / 恢复", "new"),
    ("掉收录", "lost"),
    ("排名上升", "up"),
    ("排名下降", "down"),
    ("本次异常", "error"),
]


def _panel(title: str, subtitle: str = "") -> tuple[QWidget, QVBoxLayout, QHBoxLayout]:
    panel = QWidget()
    panel.setObjectName("Panel")
    panel.setAttribute(Qt.WA_StyledBackground, True)
    v = QVBoxLayout(panel)
    v.setContentsMargins(16, 14, 16, 12)
    v.setSpacing(12)
    top = QHBoxLayout()
    title_label = QLabel(title)
    title_label.setObjectName("SectionTitle")
    top.addWidget(title_label)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        top.addWidget(sub)
    top.addStretch(1)
    v.addLayout(top)
    return panel, v, top


class HistoryPage(QWidget):
    """按批次查看每次查询，并与上一批次做新收录 / 掉收录 / 排名变化对比。"""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.library = main.library
        self._runs: list[dict] = []
        self._rows: list[dict] = []
        self._selected_run_id = 0
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        self.refresh_btn = ghost_button("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        self.export_btn = ghost_button("导出本次 CSV")
        self.export_btn.clicked.connect(self._export_rows)
        self.export_btn.setEnabled(False)
        head = make_page_head(
            "查询历史",
            "每次查询按关键词 × 引擎落一条记录；选中批次后自动和上一批次对比，直接看新收录、掉收录和自然排名变化。",
            "结果追踪",
            [self.refresh_btn, self.export_btn],
        )
        lay.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(12)

        left, left_lay, left_top = _panel("查询批次", "按时间倒序")
        self.dir_btn = ghost_button("打开目录")
        self.dir_btn.clicked.connect(self._open_selected_dir)
        self.dir_btn.setEnabled(False)
        left_top.addWidget(self.dir_btn)
        self.run_table = QTableWidget(0, 5)
        self.run_table.setHorizontalHeaderLabels(["时间", "关键词", "引擎", "命中", "状态"])
        self.run_table.verticalHeader().setVisible(False)
        self.run_table.setShowGrid(False)
        self.run_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.run_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.run_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.run_table.setWordWrap(False)
        self.run_table.itemSelectionChanged.connect(self._on_run_selected)
        self.run_table.cellDoubleClicked.connect(lambda *_: self._open_selected_dir())
        rh = self.run_table.horizontalHeader()
        rh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for col, width in [(0, 104), (1, 52), (2, 48), (3, 48), (4, 70)]:
            rh.setSectionResizeMode(col, QHeaderView.Fixed)
            self.run_table.setColumnWidth(col, width)
        rh.setSectionResizeMode(4, QHeaderView.Fixed)
        left_lay.addWidget(self.run_table, 1)
        self.run_empty = QLabel("还没有查询历史。\n执行一次查询后，每个关键词在每个引擎的结果都会记在这里。")
        self.run_empty.setObjectName("Muted")
        self.run_empty.setWordWrap(True)
        self.run_empty.setAlignment(Qt.AlignCenter)
        left_lay.addWidget(self.run_empty, 1)
        left.setMinimumWidth(360)
        body.addWidget(left, 2)

        right, right_lay, right_top = _panel("本次结果", "与上一批次对比")
        self.filter_combo = QComboBox()
        for label, key in CHANGE_FILTERS:
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(self._fill_results)
        right_top.addWidget(self.filter_combo)
        self.result_info = QLabel("")
        self.result_info.setObjectName("Muted")
        right_top.addWidget(self.result_info)
        self.result_table = QTableWidget(0, 7)
        self.result_table.setHorizontalHeaderLabels(
            ["品牌", "关键词", "引擎", "状态", "自然排名", "变化", "摘要"]
        )
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setShowGrid(False)
        self.result_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.result_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.result_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_table.setWordWrap(False)
        hh = self.result_table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for col, width in [(0, 90), (1, 132), (2, 54), (3, 66), (4, 64), (5, 86)]:
            hh.setSectionResizeMode(col, QHeaderView.Fixed)
            self.result_table.setColumnWidth(col, width)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        right_lay.addWidget(self.result_table, 1)
        self.result_empty = QLabel("选一个查询批次，查看每个关键词的引擎结果和变化。")
        self.result_empty.setObjectName("Muted")
        self.result_empty.setWordWrap(True)
        self.result_empty.setAlignment(Qt.AlignCenter)
        right_lay.addWidget(self.result_empty, 1)
        body.addWidget(right, 5)
        lay.addLayout(body, 1)

        self.footer = QLabel("")
        self.footer.setObjectName("Caption")
        lay.addWidget(self.footer)

    def refresh(self) -> None:
        try:
            runs = self.library.query_runs(100)
        except Exception as exc:
            self.footer.setText(f"读取查询历史失败：{exc}")
            runs = []
        self._runs = runs
        self.run_table.blockSignals(True)
        self.run_table.setRowCount(0)
        for run in runs:
            row = self.run_table.rowCount()
            self.run_table.insertRow(row)
            self.run_table.setRowHeight(row, TABLE_ROW_HEIGHT)
            started = str(run.get("started_at") or "")
            if len(started) >= 16:
                started = started[5:16]
            values = [
                started,
                str(run.get("keyword_count") or 0),
                str(run.get("engine_count") or 0),
                f"{run.get('hit_count', 0)}/{run.get('miss_count', 0)}",
                RUN_STATUS.get(str(run.get("status") or ""), str(run.get("status") or "")),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 0:
                    item.setFont(bold_font())
                if col == 3:
                    item.setForeground(QColor(SUCCESS if run.get("hit_count") else TEXT_SUB))
                if col == 4:
                    status = str(run.get("status") or "")
                    item.setForeground(QColor(
                        WARNING if status == "running" else
                        DANGER if status in ("error", "interrupted") else TEXT_SUB
                    ))
                self.run_table.setItem(row, col, item)
        has_runs = bool(runs)
        self.run_table.setVisible(has_runs)
        self.run_empty.setVisible(not has_runs)
        self.dir_btn.setEnabled(has_runs)

        if not has_runs:
            self.run_table.blockSignals(False)
            self._selected_run_id = 0
            self._rows = []
            self._fill_results()
            self.result_empty.setText("还没有查询历史。")
            self.result_table.setVisible(False)
            self.result_empty.setVisible(True)
            self.export_btn.setEnabled(False)
            self.footer.setText("共 0 次查询")
            return

        target_row = 0
        if self._selected_run_id:
            for index, run in enumerate(runs):
                if int(run.get("id") or 0) == int(self._selected_run_id):
                    target_row = index
                    break
        self.run_table.selectRow(target_row)
        self.run_table.blockSignals(False)
        self._show_run(target_row)

    def _current_run(self) -> dict | None:
        row = self.run_table.currentRow()
        if row < 0 or row >= len(self._runs):
            return None
        return self._runs[row]

    def _on_run_selected(self) -> None:
        self._show_run(self.run_table.currentRow())

    def _show_run(self, row: int) -> None:
        if row < 0 or row >= len(self._runs):
            return
        run = self._runs[row]
        run_id = int(run.get("id") or 0)
        self._selected_run_id = run_id
        current = self.library.query_run_results(run_id)
        previous = []
        if row + 1 < len(self._runs):
            previous = self.library.query_run_results(int(self._runs[row + 1].get("id") or 0))
        self._rows = diff_results(current, previous)
        counts = change_counts(self._rows)
        status = RUN_STATUS.get(str(run.get("status") or ""), str(run.get("status") or ""))
        self.result_info.setText(
            f"{len(current)} 条结果 · 新 {counts['new']} · 掉 {counts['lost']} · "
            f"升 {counts['up']} · 降 {counts['down']} · 异常 {counts['error']}"
        )
        self.footer.setText(
            f"{run.get('started_at', '')} 开始 · {run.get('finished_at') or '未结束'} · "
            f"状态：{status} · 输出：{run.get('output_dir') or '—'}"
        )
        self._fill_results()

    def _filtered_rows(self) -> list[dict]:
        key = str(self.filter_combo.currentData() or "all")
        if key == "all":
            return self._rows
        return [r for r in self._rows if str(r.get("change_kind") or "") == key]

    def _fill_results(self) -> None:
        rows = self._filtered_rows()
        self.result_table.setRowCount(0)
        for row_data in rows:
            row = self.result_table.rowCount()
            self.result_table.insertRow(row)
            self.result_table.setRowHeight(row, TABLE_ROW_HEIGHT)
            rank = str(row_data.get("natural_global_rank") or "").strip()
            rank_text = f"#{rank}" if rank and not rank.startswith("#") else (rank or "—")
            values = [
                str(row_data.get("brand") or ""),
                str(row_data.get("keyword") or ""),
                str(row_data.get("engine_label") or row_data.get("engine") or ""),
                "命中" if row_data.get("status") == "hit" else (
                    "未命中" if row_data.get("status") == "miss" else "异常"
                ),
                rank_text,
                str(row_data.get("change") or "—"),
                str(row_data.get("summary") or ""),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 1:
                    item.setFont(bold_font())
                if col == 3:
                    item.setForeground(QColor(
                        SUCCESS if row_data.get("status") == "hit" else
                        DANGER if row_data.get("status") == "error" else TEXT_SUB
                    ))
                if col == 4:
                    item.setForeground(QColor(SUCCESS if rank else TEXT_FAINT))
                if col == 5:
                    kind = str(row_data.get("change_kind") or "")
                    item.setForeground(QColor(
                        SUCCESS if kind in ("new", "up") else
                        DANGER if kind in ("lost", "down") else
                        WARNING if kind == "error" else TEXT_FAINT
                    ))
                if col == 6:
                    item.setForeground(QColor(TEXT_SUB))
                self.result_table.setItem(row, col, item)
        has_rows = bool(rows)
        self.result_table.setVisible(has_rows)
        self.result_empty.setVisible(not has_rows)
        if not self._rows:
            self.result_empty.setText("这次查询没有结果，可能还没开始或全部任务被跳过。")
        elif not rows:
            self.result_empty.setText("当前筛选没有匹配记录，换一个变化类型看看。")
        self.export_btn.setEnabled(has_rows)

    def _open_selected_dir(self) -> None:
        run = self._current_run()
        if not run:
            return
        folder = str(run.get("output_dir") or "").strip()
        if folder:
            open_path(Path(folder))

    def _export_rows(self) -> None:
        run = self._current_run()
        rows = self._filtered_rows()
        if not run or not rows:
            return
        default = Path(str(run.get("output_dir") or ".")) / f"query_history_{run.get('id')}.csv"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出查询历史", str(default), "CSV 文件 (*.csv)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow([
                    "时间", "品牌", "关键词", "目标URL", "引擎", "状态",
                    "自然排名", "变化", "摘要",
                ])
                for row in rows:
                    writer.writerow([
                        row.get("checked_at", ""), row.get("brand", ""),
                        row.get("keyword", ""), row.get("target_url", ""),
                        row.get("engine_label") or row.get("engine", ""),
                        row.get("status", ""), row.get("natural_global_rank", ""),
                        row.get("change", ""), row.get("summary", ""),
                    ])
        except Exception as exc:
            self.footer.setText(f"导出失败：{exc}")
            return
        self.footer.setText(f"已导出 {len(rows)} 条到 {path}")

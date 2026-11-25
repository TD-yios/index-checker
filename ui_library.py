from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta
from html import escape
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ui_dialogs import BrandDialog, BrandRenameDialog, ImportDialog, KeywordDialog
from ui_shared import (
    ENGINE_ORDER, ENGINE_LABEL, danger_button, ghost_button, make_page_head,
    primary_button,
)
from ui_theme import (
    BRAND_PALETTE, CHECK_ICON, PAGE_GAP, PAGE_MARGINS,
    TABLE_ROW_HEIGHT, TEXT_FAINT, TEXT_MUTED, TEXT_SUB, bold_font, plain,
)

STATUS_LABEL = {
    "pending": ("待查", "StatusPending"),
    "running": ("查询中", "StatusRunning"),
    "hit": ("已命中", "StatusHit"),
    "miss": ("未命中", "StatusMiss"),
    "error": ("异常", "StatusError"),
}


def friendly_time(raw: str) -> str:
    """把 2026-11-25 10:17:59 压缩成今天/昨天 + 时分，减少表格里的重复年份。"""
    if not raw:
        return "未查询"
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return raw
    today = datetime.now().date()
    if dt.date() == today:
        return "今天 " + dt.strftime("%H:%M")
    if dt.date() == today - timedelta(days=1):
        return "昨天 " + dt.strftime("%H:%M")
    if dt.year == today.year:
        return dt.strftime("%m-%d %H:%M")
    return dt.strftime("%Y-%m-%d")


class LibraryPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.library = main.library
        self.records: list[dict[str, Any]] = []
        self.visible_records: list[dict[str, Any]] = []
        self.selected_ids: set[int] = set()
        self.current_filter = "all"
        self.search_text = ""
        self.row_checks: dict[int, QPushButton] = {}
        self.group_checks: dict[str, QPushButton] = {}
        self.ids_by_brand: dict[str, list[int]] = {}
        self.row_ids: dict[int, int] = {}
        self.brand_colors: dict[str, str] = {}
        self._syncing = False
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(PAGE_MARGINS[0], PAGE_MARGINS[1], PAGE_MARGINS[2], 20)
        lay.setSpacing(PAGE_GAP)

        self.brand_btn = ghost_button("新建品牌")
        self.brand_btn.clicked.connect(self.open_brand)
        self.import_btn = ghost_button("导入关键词")
        self.import_btn.clicked.connect(lambda: self.open_import())
        self.add_btn = primary_button("新增关键词")
        self.add_btn.clicked.connect(self.open_add)
        self.head = make_page_head(
            "关键词库",
            "按品牌管理目标 URL；勾选关键词后批量查询，结果自动回写状态。",
            "关键词资产",
            [self.brand_btn, self.import_btn, self.add_btn],
        )
        lay.addWidget(self.head)

        meta = QHBoxLayout()
        meta.setContentsMargins(2, 0, 2, 0)
        meta.setSpacing(12)
        self.counts_label = QLabel("")
        self.counts_label.setObjectName("Caption")
        self.mode_label = QLabel("")
        self.mode_label.setObjectName("Caption")
        meta.addWidget(self.counts_label)
        meta.addStretch(1)
        meta.addWidget(self.mode_label)
        lay.addLayout(meta)

        self.panel = QWidget()
        self.panel.setObjectName("Panel")
        self.panel.setAttribute(Qt.WA_StyledBackground, True)
        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(0, 0, 0, 0)
        panel_lay.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("Toolbar")
        toolbar.setAttribute(Qt.WA_StyledBackground, True)
        toolbar_lay = QHBoxLayout(toolbar)
        toolbar_lay.setContentsMargins(16, 10, 16, 10)
        toolbar_lay.setSpacing(12)
        tabs_box = QWidget()
        tabs_box.setObjectName("TabsBox")
        tabs_box.setAttribute(Qt.WA_StyledBackground, True)
        tabs_lay = QHBoxLayout(tabs_box)
        tabs_lay.setContentsMargins(3, 3, 3, 3)
        tabs_lay.setSpacing(2)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, text in [("all", "全部"), ("pending", "待查"), ("hit", "已命中"),
                          ("miss", "未命中"), ("error", "异常")]:
            btn = QPushButton(text)
            btn.setObjectName("FilterTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self.filter_group.addButton(btn)
            tabs_lay.addWidget(btn)
            self.filter_buttons[key] = btn
        self.filter_buttons["all"].setChecked(True)
        toolbar_lay.addWidget(tabs_box)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索品牌 / 关键词 / 目标 URL")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        self.search.textChanged.connect(self._on_search)
        toolbar_lay.addWidget(self.search)
        toolbar_lay.addStretch(1)
        hint = QLabel("双击关键词编辑 · Ctrl+F 搜索")
        hint.setObjectName("Caption")
        toolbar_lay.addWidget(hint)
        panel_lay.addWidget(toolbar)

        batch = QWidget()
        batch.setObjectName("BatchBar")
        batch.setAttribute(Qt.WA_StyledBackground, True)
        batch_lay = QHBoxLayout(batch)
        batch_lay.setContentsMargins(16, 8, 16, 8)
        batch_lay.setSpacing(11)
        self.select_all = QCheckBox("全选")
        self.select_all.setTristate(True)
        self.select_all.stateChanged.connect(self._select_all_changed)
        batch_lay.addWidget(self.select_all)
        self.selected_label = QLabel("勾选关键词后可批量查询")
        self.selected_label.setObjectName("Caption")
        self.selected_label.setTextFormat(Qt.RichText)
        batch_lay.addWidget(self.selected_label)

        actions_box = plain(QWidget())
        actions = QHBoxLayout(actions_box)
        actions.setContentsMargins(10, 0, 0, 0)
        actions.setSpacing(7)
        self.query_btn = primary_button("批量查询")
        self.query_btn.clicked.connect(self._query_selected)
        self.edit_btn = ghost_button("编辑")
        self.edit_btn.clicked.connect(self._edit_selected)
        self.delete_btn = danger_button("删除")
        self.delete_btn.clicked.connect(self._delete_selected)
        self.clear_btn = QPushButton("取消选择")
        self.clear_btn.setObjectName("RowLink")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear_selection)
        self.clear_btn.setVisible(False)
        actions.addWidget(self.query_btn)
        actions.addWidget(self.edit_btn)
        actions.addWidget(self.delete_btn)
        actions.addWidget(self.clear_btn)
        batch_lay.addWidget(actions_box)

        batch_lay.addStretch(1)
        panel_lay.addWidget(batch)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("LibraryTable")
        self.table.setHorizontalHeaderLabels(["选", "关键词", "最近查询", "命中分布", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setWordWrap(False)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.cellDoubleClicked.connect(self._open_cell)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setStretchLastSection(False)
        self.table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignCenter)
        for col, width in [(0, 40), (2, 140), (3, 200), (4, 108)]:
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.stack.addWidget(self.table)

        self.empty = QWidget()
        empty_lay = QVBoxLayout(self.empty)
        empty_lay.setContentsMargins(16, 60, 16, 60)
        empty_lay.setSpacing(8)
        empty_lay.setAlignment(Qt.AlignCenter)
        empty_title = QLabel("还没有关键词")
        empty_title.setObjectName("EmptyTitle")
        empty_title.setAlignment(Qt.AlignCenter)
        empty_sub = QLabel("先点「新建品牌」填好目标 URL，再导入关键词（一行一个）。快捷键：Ctrl+I 导入，Ctrl+N 新增。")
        empty_sub.setObjectName("PageSub")
        empty_sub.setAlignment(Qt.AlignCenter)
        empty_btn = primary_button("新建品牌")
        empty_btn.clicked.connect(self.open_brand)
        empty_lay.addWidget(empty_title)
        empty_lay.addWidget(empty_sub)
        empty_lay.addSpacing(6)
        empty_lay.addWidget(empty_btn, 0, Qt.AlignCenter)
        self.stack.addWidget(self.empty)
        panel_lay.addWidget(self.stack, 1)

        lay.addWidget(self.panel, 1)
        self.update_mode_label()

    # ---------------- data ----------------
    def refresh(self) -> None:
        self.records = self.library.all()
        self.brands = self.library.brands()
        self.brand_urls = {str(b["brand"]): str(b["target_url"] or "") for b in self.brands}
        brands = sorted({r["brand"] for r in self.records} | set(self.brand_urls))
        self.brand_colors = {b: BRAND_PALETTE[i % len(BRAND_PALETTE)] for i, b in enumerate(brands)}
        last = max((r.get("last_query_at", "") for r in self.records), default="")
        counts = self._counts()
        note = f"最近查询 {friendly_time(last)}" if last else "还没有查询记录"
        self.counts_label.setText(
            f"{len(self.records)} 个关键词 · {len(self.brands)} 个品牌 · "
            f"{counts['hit']} 个已命中 · {note}"
        )
        for key in ("all", "pending", "hit", "miss", "error"):
            self.filter_buttons[key].setText(f"{self._filter_label(key)} {counts.get(key, 0)}")
        self._rebuild()
        self.update_mode_label()

    def _counts(self) -> dict[str, int]:
        counts = {"all": len(self.records), "pending": 0, "hit": 0, "miss": 0, "error": 0}
        for r in self.records:
            status = r.get("last_status") or "pending"
            if status in ("pending", "running"):
                counts["pending"] += 1
            elif status in counts:
                counts[status] += 1
            else:
                counts["error"] += 1
        return counts

    @staticmethod
    def _filter_label(key: str) -> str:
        return {"all": "全部", "pending": "待查", "hit": "已命中",
                "miss": "未命中", "error": "异常"}[key]

    def _filtered_records(self) -> list[dict[str, Any]]:
        term = self.search_text.strip().lower()
        result = []
        for r in self.records:
            status = r.get("last_status") or "pending"
            if self.current_filter == "pending":
                status_ok = status in ("pending", "running")
            elif self.current_filter != "all":
                status_ok = status == self.current_filter
            else:
                status_ok = True
            if not status_ok:
                continue
            text = f"{r.get('brand','')} {r.get('keyword','')} {r.get('target_url','')}".lower()
            if term and term not in text:
                continue
            result.append(r)
        return result

    def _set_filter(self, key: str) -> None:
        self.current_filter = key
        self.filter_buttons[key].setChecked(True)
        self._rebuild()

    def _on_search(self, text: str) -> None:
        self.search_text = text
        self._rebuild()

    # ---------------- table ----------------
    def _rebuild(self) -> None:
        self.table.setRowCount(0)
        self.table.clearSpans()
        self.table.clearContents()
        self.row_checks.clear()
        self.group_checks.clear()
        self.ids_by_brand.clear()
        self.row_ids.clear()
        self.visible_records = self._filtered_records()

        if not self.records and not self.brand_urls:
            self.stack.setCurrentWidget(self.empty)
            self._refresh_batch()
            return
        self.stack.setCurrentWidget(self.table)

        groups: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        for r in self.visible_records:
            groups.setdefault(r["brand"], []).append(r)
        # 只建了品牌还没加词的，也列出来，方便在品牌行里直接加词
        if self.current_filter == "all":
            term = self.search_text.strip().lower()
            for info in self.brands:
                name = str(info["brand"])
                if name in groups:
                    continue
                text = f"{name} {info.get('target_url', '')}".lower()
                if term and term not in text:
                    continue
                groups[name] = []
        if not groups:
            self._refresh_batch()
            return

        for brand, group in groups.items():
            self._insert_group_header(brand, group)
            for record in group:
                self._insert_record_row(record)

        self._refresh_batch()

    def _make_check(self) -> QPushButton:
        btn = QPushButton("")
        btn.setObjectName("RowCheck")
        btn.setCheckable(True)
        btn.setFixedSize(18, 18)
        btn.setIconSize(QSize(14, 14))
        btn.setCursor(Qt.PointingHandCursor)
        btn.toggled.connect(lambda checked, b=btn: b.setIcon(QIcon(CHECK_ICON if checked else "")))
        btn.setIcon(QIcon(CHECK_ICON if btn.isChecked() else ""))
        return btn

    def _insert_group_header(self, brand: str, group: list[dict[str, Any]]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setSpan(row, 0, 1, 5)
        self.table.setRowHeight(row, TABLE_ROW_HEIGHT)
        header = QWidget()
        header.setObjectName("BrandGroupHeader")
        header.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 12, 0)
        h.setSpacing(8)
        accent = QLabel()
        accent.setFixedSize(3, 26)
        accent.setStyleSheet(f"background:{self.brand_colors.get(brand, TEXT_SUB)};border-radius:1px;")
        h.addWidget(accent)
        check = self._make_check()
        ids = [int(r["id"]) for r in group]
        self.group_checks[brand] = check
        self.ids_by_brand[brand] = ids
        check.toggled.connect(lambda checked, b=brand: self._toggle_group(b, checked))
        h.addWidget(check)
        name = QLabel(brand)
        name.setObjectName("BrandGroupName")
        h.addWidget(name)
        count = QLabel(f"{len(group)} 个关键词")
        count.setObjectName("GroupCount")
        h.addWidget(count)
        brand_url = self.brand_urls.get(brand, "")
        if not brand_url and group:
            brand_url = str(group[0].get("target_url") or "")
        urls = QLabel()
        urls.setObjectName("GroupUrls")
        if brand_url:
            shown = QFontMetrics(urls.font()).elidedText(brand_url, Qt.ElideMiddle, 360)
            urls.setText(
                f'<a href="{escape(brand_url)}" style="color:{TEXT_MUTED};text-decoration:none;">'
                f'{escape(shown)}</a>'
            )
            urls.setOpenExternalLinks(True)
            urls.setToolTip(f"点击打开：{brand_url}")
            urls.setCursor(Qt.PointingHandCursor)
        else:
            urls.setText("未设置 URL")
        h.addWidget(urls)
        h.addStretch(1)
        if not group:
            empty = QLabel("还没有关键词，点「加词」一行一个导入")
            empty.setObjectName("Caption")
            h.addWidget(empty)

        def group_link(text: str) -> QPushButton:
            btn = QPushButton(text)
            btn.setObjectName("GroupLink")
            btn.setCursor(Qt.PointingHandCursor)
            return btn

        set_url = group_link("改 URL")
        set_url.clicked.connect(lambda _=False, b=brand: self._set_brand_url(b))
        h.addWidget(set_url)
        add_word = group_link("加词")
        add_word.clicked.connect(lambda _=False, b=brand: self.open_import(brand=b))
        h.addWidget(add_word)
        rename_brand = group_link("重命名")
        rename_brand.clicked.connect(lambda _=False, b=brand, c=len(group): self._rename_brand(b, c))
        h.addWidget(rename_brand)
        query_brand = group_link("查询本品牌")
        query_brand.setEnabled(bool(group))
        query_brand.clicked.connect(lambda _=False, b=brand: self._query_brand(b))
        h.addWidget(query_brand)
        self.table.setCellWidget(row, 0, header)
        self.table.setRowHeight(row, TABLE_ROW_HEIGHT)

    def _insert_record_row(self, record: dict[str, Any]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, TABLE_ROW_HEIGHT)
        record_id = int(record["id"])
        self.row_ids[row] = record_id
        for col in range(5):
            item = QTableWidgetItem("")
            item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, col, item)

        check = self._make_check()
        self.row_checks[record_id] = check
        check.setChecked(record_id in self.selected_ids)
        check.toggled.connect(lambda checked, rid=record_id: self._toggle_record(rid, checked))
        check_wrap = QWidget()
        plain(check_wrap)
        cw = QHBoxLayout(check_wrap)
        cw.setContentsMargins(0, 0, 0, 0)
        cw.addWidget(check, 0, Qt.AlignCenter)
        self.table.setCellWidget(row, 0, check_wrap)

        url = record.get("target_url", "")
        brand_url = self.brand_urls.get(record.get("brand", ""), "")
        overridden = bool(brand_url) and url.rstrip("/") != brand_url.rstrip("/")
        keyword_text = record.get("keyword", "")
        keyword_item = QTableWidgetItem(keyword_text + ("  · 自定义" if overridden else ""))
        keyword_item.setData(Qt.UserRole, record_id)
        keyword_item.setToolTip(
            f"{keyword_text}\n自定义 URL：{url}" if overridden else keyword_text
        )
        keyword_item.setFont(bold_font())
        keyword_item.setForeground(QColor(TEXT_SUB))
        self.table.setItem(row, 1, keyword_item)

        date_wrap = QWidget()
        plain(date_wrap)
        dv = QVBoxLayout(date_wrap)
        dv.setContentsMargins(11, 4, 4, 4)
        dv.setSpacing(1)
        date = QLabel(friendly_time(record.get("last_query_at") or ""))
        date.setObjectName("MetaStrong")
        engine = QLabel(record.get("last_engine") or "—")
        engine.setObjectName("Meta")
        dv.addWidget(date)
        dv.addWidget(engine)
        self.table.setCellWidget(row, 2, date_wrap)

        hits_wrap = QWidget()
        plain(hits_wrap)
        hv = QHBoxLayout(hits_wrap)
        hv.setContentsMargins(8, 0, 4, 0)
        hv.setSpacing(4)
        status = record.get("last_status") or "pending"
        summary = record.get("last_summary") or ""
        if status in ("pending", "running"):
            text, object_name = STATUS_LABEL[status]
            tag = QLabel(text)
            tag.setObjectName(object_name)
            hv.addWidget(tag, 0, Qt.AlignVCenter)
        elif status in ("miss", "error"):
            text, object_name = STATUS_LABEL[status]
            tag = QLabel(text)
            tag.setObjectName(object_name)
            hv.addWidget(tag, 0, Qt.AlignVCenter)
        elif not summary or summary in ("0 命中", "—"):
            tag = QLabel("已命中" if status == "hit" else "0 命中")
            tag.setObjectName("StatusHit" if status == "hit" else "TagGray")
            hv.addWidget(tag, 0, Qt.AlignVCenter)
        else:
            for part in summary.split(" · "):
                label = QLabel(part)
                if part.startswith("品牌"):
                    label.setObjectName("TagBrand")
                elif part.startswith("卡片"):
                    label.setObjectName("TagCard")
                elif part.startswith("竞价"):
                    label.setObjectName("TagAd")
                elif part.startswith("自然"):
                    label.setObjectName("TagOrganic")
                else:
                    label.setObjectName("TagGray")
                hv.addWidget(label, 0, Qt.AlignVCenter)
        hv.addStretch(1)
        self.table.setCellWidget(row, 3, hits_wrap)

        action_wrap = QWidget()
        plain(action_wrap)
        av = QHBoxLayout(action_wrap)
        av.setContentsMargins(4, 0, 4, 0)
        av.setSpacing(3)
        run = QPushButton("查询")
        run.setObjectName("RowPrimary")
        run.setCursor(Qt.PointingHandCursor)
        run.clicked.connect(lambda _=False, r=record: self.main.start_records([r]))
        edit = QPushButton("编辑")
        edit.setObjectName("RowLink")
        edit.setCursor(Qt.PointingHandCursor)
        edit.clicked.connect(lambda _=False, r=record: self._edit_record(r))
        av.addWidget(run)
        av.addWidget(edit)
        self.table.setCellWidget(row, 4, action_wrap)

    # ---------------- selection ----------------
    def _toggle_record(self, record_id: int, checked: bool) -> None:
        if checked:
            self.selected_ids.add(record_id)
        else:
            self.selected_ids.discard(record_id)
        self._refresh_batch()

    def _toggle_group(self, brand: str, checked: bool) -> None:
        for rid in self.ids_by_brand.get(brand, []):
            if checked:
                self.selected_ids.add(rid)
            else:
                self.selected_ids.discard(rid)
        self._refresh_batch()

    def _select_all_changed(self, state: int) -> None:
        if self._syncing:
            return
        checked = self.select_all.checkState() == Qt.Checked
        for r in self.visible_records:
            rid = int(r["id"])
            if checked:
                self.selected_ids.add(rid)
            else:
                self.selected_ids.discard(rid)
        self._refresh_batch()

    def _refresh_batch(self) -> None:
        self._syncing = True
        visible_ids = {int(r["id"]) for r in self.visible_records}
        selected = [r for r in self.visible_records if int(r["id"]) in self.selected_ids]
        if selected:
            brands = {r["brand"] for r in selected}
            self.selected_label.setText(
                f"已选 <b>{len(selected)}</b> / {len(self.visible_records)} 个关键词 · "
                f"覆盖 <b>{len(brands)}</b> 个品牌"
            )
        else:
            self.selected_label.setText("勾选关键词后可批量查询")
        self.clear_btn.setVisible(bool(selected))
        self.query_btn.setText(f"批量查询 {len(selected)}" if selected else "批量查询")
        self.query_btn.setEnabled(bool(selected))
        self.edit_btn.setEnabled(len(selected) == 1)
        self.delete_btn.setEnabled(bool(selected))

        visible_selected = {rid for rid in visible_ids if rid in self.selected_ids}
        for rid, check in self.row_checks.items():
            if rid not in visible_ids:
                continue
            check.blockSignals(True)
            check.setChecked(rid in self.selected_ids)
            check.setIcon(QIcon(CHECK_ICON if check.isChecked() else ""))
            check.blockSignals(False)
        for brand, check in self.group_checks.items():
            ids = self.ids_by_brand.get(brand, [])
            chosen = [rid for rid in ids if rid in self.selected_ids]
            check.blockSignals(True)
            check.setChecked(bool(ids) and len(chosen) == len(ids))
            check.setIcon(QIcon(CHECK_ICON if check.isChecked() else ""))
            check.blockSignals(False)
        self.select_all.blockSignals(True)
        if not visible_ids:
            self.select_all.setCheckState(Qt.Unchecked)
        elif len(visible_selected) == len(visible_ids):
            self.select_all.setCheckState(Qt.Checked)
        elif visible_selected:
            self.select_all.setCheckState(Qt.PartiallyChecked)
        else:
            self.select_all.setCheckState(Qt.Unchecked)
        self.select_all.blockSignals(False)
        self._syncing = False

    def select_ids(self, ids: list[int]) -> None:
        self.selected_ids.update(int(x) for x in ids)
        self._refresh_batch()

    def clear_selection(self) -> None:
        self.selected_ids.clear()
        self._refresh_batch()

    # ---------------- actions ----------------
    def update_mode_label(self) -> None:
        defaults = self.main.query_defaults()
        engines = [ENGINE_LABEL[n] for n in ENGINE_ORDER
                   if (defaults.get("engines") or {}).get(n)]
        self.mode_label.setText(
            f"引擎 {' + '.join(engines) or '未选择'} · 每词最多 {defaults.get('pages', 2)} 页"
        )

    def open_brand(self) -> None:
        if self.main.is_running():
            QMessageBox.information(self.main, "查询进行中", "查询进行中，先等这一轮结束再建品牌。")
            return
        dlg = BrandDialog(self.library, parent=self.main)
        if dlg.exec() == QDialog.Accepted:
            self.main.after_library_change()

    def _set_brand_url(self, brand: str) -> None:
        dlg = BrandDialog(self.library, brand, self.main)
        if dlg.exec() == QDialog.Accepted:
            self.main.after_library_change()

    def open_import(self, brand: str = "") -> None:
        if self.main.is_running():
            QMessageBox.information(self.main, "查询进行中", "查询进行中，先等这一轮结束再导入关键词。")
            return
        dlg = ImportDialog(self.library, self, brand=brand)
        if dlg.exec() == QDialog.Accepted:
            self.selected_ids.clear()
            self.main.after_library_change()

    def open_add(self) -> None:
        dlg = KeywordDialog(self.library, parent=self)
        if dlg.exec() == QDialog.Accepted:
            self.main.after_library_change()

    def _edit_record(self, record: dict[str, Any]) -> None:
        dlg = KeywordDialog(self.library, record, self)
        if dlg.exec() == QDialog.Accepted:
            self.main.after_library_change()

    def _edit_selected(self) -> None:
        records = [r for r in self.visible_records if int(r["id"]) in self.selected_ids]
        if len(records) != 1:
            QMessageBox.information(self, "提示", "一次只编辑一个关键词。")
            return
        self._edit_record(records[0])

    def _rename_brand(self, brand: str, count: int) -> None:
        dlg = BrandRenameDialog(self.library, brand, count, self)
        if dlg.exec() == QDialog.Accepted:
            self.selected_ids.clear()
            self.main.after_library_change()
            self.main.dashboard_page.refresh()
            self.main.reports_page.refresh()

    def _delete_selected(self) -> None:
        records = [r for r in self.visible_records if int(r["id"]) in self.selected_ids]
        if not records:
            return
        answer = QMessageBox.question(
            self, "删除关键词",
            f"确定删除选中的 {len(records)} 个关键词？此操作不会删除历史报告。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.library.delete([int(r["id"]) for r in records])
        self.selected_ids.difference_update(int(r["id"]) for r in records)
        self.main.after_library_change()

    def _query_selected(self) -> None:
        records = [r for r in self.visible_records if int(r["id"]) in self.selected_ids]
        if records:
            self.main.start_records(records)

    def _query_brand(self, brand: str) -> None:
        records = [r for r in self.records if r["brand"] == brand]
        if records:
            self.main.start_records(records)

    def _open_cell(self, row: int, col: int) -> None:
        record_id = self.row_ids.get(row)
        if not record_id:
            return
        record = next((r for r in self.visible_records if int(r["id"]) == record_id), None)
        if record is None:
            return
        if col == 1:
            self._edit_record(record)

    def _open_url(self, record: dict[str, Any]) -> None:
        QDesktopServices.openUrl(QUrl(record.get("target_url", "")))

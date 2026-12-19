from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Iterable

from PySide6.QtCore import QSettings, QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from core.library import KeywordLibrary, normalize_target_url
from core.proxy import test_proxy
from ui_shared import (
    APP_AUTHOR, APP_COPYRIGHT, APP_GITHUB_HANDLE, APP_GITHUB_URL, APP_NAME, APP_VERSION,
    ENGINE_ORDER, browser_summary, danger_button, default_outdir, ghost_button,
    logs_dir, make_divider, primary_button, remember_good_proxy,
)
from ui_theme import (
    BUTTON_HEIGHT_SMALL, CARD_MARGINS, DIALOG_GAP, DIALOG_MARGINS, FONT_BODY, LINK, repolish,
)
from core.config import ENGINE_LABEL


def _read_text_smart(path: Path) -> str:
    """Excel 导出的 CSV/TXT 有时是 GBK，按 UTF-8 读取失败时自动回退。"""
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise last_error or ValueError("文件编码无法识别")


def _read_csv_smart(path: Path) -> list[list[str]]:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            with path.open("r", encoding=encoding, newline="") as f:
                return list(csv.reader(f))
        except UnicodeDecodeError as exc:
            last_error = exc
    raise last_error or ValueError("CSV 编码无法识别")


class ProxyTestThread(QThread):
    """在后台检查代理能否访问对应引擎，避免卡住查询设置窗口。"""

    result = Signal(str, bool, str)

    def __init__(self, engine: str, proxy: str, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.proxy = proxy

    def run(self) -> None:
        try:
            code, elapsed = test_proxy(self.proxy, self.engine, timeout=8)
            self.result.emit(self.engine, True, f"可访问 · HTTP {code} · {elapsed:.2f}s")
        except Exception as exc:
            self.result.emit(self.engine, False, f"失败：{exc}")


_ACTIVE_PROXY_TESTS: set[ProxyTestThread] = set()


class KeywordDialog(QDialog):
    def __init__(self, library: KeywordLibrary, record: dict[str, Any] | None = None, parent=None):
        super().__init__(parent)
        self.library = library
        self.record = record
        self.result_record: dict[str, Any] | None = None
        self.setWindowTitle("编辑关键词" if record else "新增关键词")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("编辑关键词" if record else "新增关键词")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel("同品牌下关键词唯一；选好品牌会自动带出品牌 URL，也可以给这条关键词单独改。")
        sub.setObjectName("DialogSub")
        lay.addWidget(sub)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        form = QGridLayout(card)
        form.setContentsMargins(*CARD_MARGINS)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(10)

        self.brand_edit = QComboBox()
        self.brand_edit.setEditable(True)
        brands = library.brands()
        self._brand_urls = {str(b["brand"]): str(b["target_url"] or "") for b in brands}
        self.brand_edit.addItems([str(b["brand"]) for b in brands])
        if record:
            self.brand_edit.setCurrentText(str(record.get("brand") or ""))
        elif brands:
            self.brand_edit.setCurrentText(str(brands[0]["brand"]))
        self.keyword_edit = QLineEdit((record or {}).get("keyword", ""))
        self.url_edit = QLineEdit((record or {}).get("target_url", ""))
        self.url_edit.setPlaceholderText("选择品牌后自动带出，也可单独改")
        self._auto_url = ""
        self.brand_edit.currentTextChanged.connect(self._brand_changed)
        for row, (label, edit) in enumerate([
            ("品牌", self.brand_edit), ("关键词", self.keyword_edit), ("目标 URL", self.url_edit),
        ]):
            lab = QLabel(label)
            lab.setObjectName("FieldLabel")
            form.addWidget(lab, row, 0)
            form.addWidget(edit, row, 1)
        self._brand_changed(self.brand_edit.currentText())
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

    def _brand_changed(self, brand: str) -> None:
        """选了品牌就带出品牌 URL；用户自己改过 URL 的保留原值。"""
        url = self._brand_urls.get((brand or "").strip(), "")
        if not url:
            return
        current = self.url_edit.text().strip()
        if not current or current == self._auto_url:
            self.url_edit.setText(url)
            self._auto_url = url

    def _save(self) -> None:
        try:
            if self.record:
                self.library.update_record(
                    int(self.record["id"]),
                    self.brand_edit.currentText(),
                    self.keyword_edit.text(),
                    self.url_edit.text(),
                )
                self.result_record = self.library.get(int(self.record["id"]))
            else:
                self.result_record = self.library.add(
                    self.brand_edit.currentText(), self.keyword_edit.text(), self.url_edit.text()
                )
        except Exception as exc:
            QMessageBox.warning(self, "无法保存", str(exc))
            return
        self.accept()


class BrandDialog(QDialog):
    """新建品牌，或修改已有品牌的目标 URL；品牌 URL 会成为该品牌关键词的默认 URL。"""

    def __init__(self, library: KeywordLibrary, brand: str = "", parent=None):
        super().__init__(parent)
        self.library = library
        self.existing = library.get_brand(brand) if brand else None
        self.brand_name = ""
        edit_mode = self.existing is not None
        self.setWindowTitle("修改品牌 URL" if edit_mode else "新建品牌")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("修改品牌 URL" if edit_mode else "新建品牌")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel("先给品牌设置目标 URL，之后这个品牌下的关键词导入时一行一个即可。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        form = QGridLayout(card)
        form.setContentsMargins(*CARD_MARGINS)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(10)
        self.name_edit = QLineEdit(str((self.existing or {}).get("brand", "")))
        self.name_edit.setPlaceholderText("品牌名称，例如：示例品牌")
        if edit_mode:
            self.name_edit.setReadOnly(True)
        self.url_edit = QLineEdit(str((self.existing or {}).get("target_url", "")))
        self.url_edit.setPlaceholderText("https://www.example.com")
        for row, (label, edit) in enumerate([
            ("品牌", self.name_edit), ("目标 URL", self.url_edit),
        ]):
            lab = QLabel(label)
            lab.setObjectName("FieldLabel")
            form.addWidget(lab, row, 0)
            form.addWidget(edit, row, 1)
        form.setColumnStretch(1, 1)
        lay.addWidget(card)

        note = QLabel("修改品牌 URL 时，仍在使用旧品牌 URL 的关键词会一起同步；单独改过 URL 的关键词保持原样。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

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
        brand = self.name_edit.text().strip() or str((self.existing or {}).get("brand", ""))
        url = self.url_edit.text().strip()
        if not brand:
            QMessageBox.warning(self, "品牌名", "品牌不能为空。")
            return
        if not url:
            QMessageBox.warning(self, "目标 URL", "请填写品牌的目标 URL。")
            return
        try:
            record = self.library.upsert_brand(brand, url)
        except Exception as exc:
            QMessageBox.warning(self, "无法保存", str(exc))
            return
        self.brand_name = str(record.get("brand") or brand)
        self.accept()


class BrandRenameDialog(QDialog):
    """品牌重命名 / 合并；合并时保留目标品牌已有词，删除重复来源词。"""

    def __init__(self, library: KeywordLibrary, brand: str, count: int, parent=None):
        super().__init__(parent)
        self.library = library
        self.brand = brand
        self.setWindowTitle("重命名 / 合并品牌")
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("重命名 / 合并品牌")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel(f"当前品牌「{brand}」下有 {count} 个关键词。改成已有品牌时，可选择合并。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        form = QGridLayout(card)
        form.setContentsMargins(*CARD_MARGINS)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(10)
        old_label = QLabel("原品牌")
        old_label.setObjectName("FieldLabel")
        old_edit = QLineEdit(brand)
        old_edit.setReadOnly(True)
        new_label = QLabel("新品牌")
        new_label.setObjectName("FieldLabel")
        self.new_edit = QLineEdit(brand)
        self.new_edit.setPlaceholderText("输入新的品牌名称")
        self.new_edit.selectAll()
        form.addWidget(old_label, 0, 0)
        form.addWidget(old_edit, 0, 1)
        form.addWidget(new_label, 1, 0)
        form.addWidget(self.new_edit, 1, 1)
        form.setColumnStretch(1, 1)
        lay.addWidget(card)

        note = QLabel("重命名会移动该品牌下所有关键词；目标品牌已有同名词时，合并只保留目标品牌那一份。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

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
        new_brand = self.new_edit.text().strip()
        if not new_brand:
            QMessageBox.warning(self, "品牌名", "新品牌不能为空。")
            return
        if new_brand == self.brand:
            self.accept()
            return
        try:
            moved, merged = self.library.rename_brand(self.brand, new_brand, merge=False)
        except ValueError as exc:
            if "请选择合并" not in str(exc):
                QMessageBox.warning(self, "无法重命名", str(exc))
                return
            answer = QMessageBox.question(
                self, "合并品牌",
                f"目标品牌「{new_brand}」下已有同名关键词。\n"
                "继续合并会保留目标品牌已有词，并删除本品牌中的重复词。确定合并吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
            try:
                moved, merged = self.library.rename_brand(self.brand, new_brand, merge=True)
            except Exception as merge_exc:
                QMessageBox.warning(self, "合并失败", str(merge_exc))
                return
        except Exception as exc:
            QMessageBox.warning(self, "无法重命名", str(exc))
            return
        QMessageBox.information(
            self, "完成",
            f"已移动到「{new_brand}」：{moved} 个关键词"
            + (f"，合并删除重复词 {merged} 个。" if merged else "。"),
        )
        self.accept()


class ImportDialog(QDialog):
    def __init__(self, library: KeywordLibrary, parent=None, brand: str = ""):
        super().__init__(parent)
        self.library = library
        self.parsed: list[dict[str, str]] = []
        self.file_rows: list[list[Any]] | None = None
        self.setWindowTitle("导入关键词")
        self.resize(800, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("导入关键词")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel("先选品牌（没有就点「新建品牌」填好 URL），再把关键词一行一个粘进来；也兼容两列、三列写法。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        body = QVBoxLayout(card)
        body.setContentsMargins(*CARD_MARGINS)
        body.setSpacing(9)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand_title = QLabel("品牌")
        brand_title.setObjectName("FieldLabel")
        brand_row.addWidget(brand_title)
        self.brand_box = QComboBox()
        self.brand_box.setMinimumWidth(200)
        self.brand_box.currentIndexChanged.connect(self._brand_changed)
        brand_row.addWidget(self.brand_box)
        self.brand_url_label = QLabel("")
        self.brand_url_label.setObjectName("Caption")
        brand_row.addWidget(self.brand_url_label, 1)
        new_brand = ghost_button("新建品牌")
        new_brand.clicked.connect(self._new_brand)
        brand_row.addWidget(new_brand)
        body.addLayout(brand_row)

        format_label = QLabel(
            "一行一个关键词；两列写 <b>品牌,关键词</b>；三列写 <b>品牌,关键词,目标URL</b>。重复按“品牌 + 关键词”判断"
        )
        format_label.setObjectName("Caption")
        format_label.setTextFormat(Qt.RichText)
        body.addWidget(format_label)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(104)
        self.text_edit.textChanged.connect(self._text_changed)
        body.addWidget(self.text_edit)

        file_row = QHBoxLayout()
        choose = ghost_button("选择 Excel / CSV / TXT")
        choose.clicked.connect(self._choose_file)
        self.file_label = QLabel("也可以直接选择表格文件")
        self.file_label.setObjectName("Caption")
        file_row.addWidget(choose)
        file_row.addWidget(self.file_label, 1)
        validate = primary_button("校验数据")
        validate.clicked.connect(self._validate)
        file_row.addWidget(validate)
        body.addLayout(file_row)

        self.preview = QTableWidget(0, 4)
        self.preview.setHorizontalHeaderLabels(["品牌", "关键词", "目标 URL", "校验"])
        self.preview.verticalHeader().setVisible(False)
        self.preview.setShowGrid(False)
        self.preview.setWordWrap(False)
        self.preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview.setSelectionMode(QAbstractItemView.NoSelection)
        self.preview.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.preview.setColumnWidth(0, 120)
        self.preview.setColumnWidth(1, 165)
        self.preview.setColumnWidth(2, 285)
        preview_header = self.preview.horizontalHeader()
        preview_header.setStretchLastSection(False)
        preview_header.setSectionResizeMode(2, QHeaderView.Stretch)
        preview_header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.preview.setColumnWidth(3, 145)
        self.preview.setFixedHeight(230)
        body.addWidget(self.preview)

        self.status_label = QLabel("等待校验")
        self.status_label.setObjectName("Muted")
        body.addWidget(self.status_label)
        lay.addWidget(card)
        lay.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = ghost_button("取消")
        cancel.clicked.connect(self.reject)
        self.import_btn = primary_button("导入")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._import)
        footer.addWidget(cancel)
        footer.addWidget(self.import_btn)
        lay.addLayout(footer)
        self._reload_brands(select=brand)

    def _reload_brands(self, select: str = "") -> None:
        current = (select or self.brand_box.currentText()).strip()
        self.brand_box.blockSignals(True)
        self.brand_box.clear()
        brands = self.library.brands()
        self.brand_box.addItems([str(b["brand"]) for b in brands])
        if brands:
            index = self.brand_box.findText(current)
            self.brand_box.setCurrentIndex(index if index >= 0 else 0)
        self.brand_box.blockSignals(False)
        self._brand_changed()

    def _brand_changed(self) -> None:
        brand = self.brand_box.currentText().strip()
        url = self.library.brand_url(brand) if brand else ""
        if url:
            self.brand_url_label.setText(f"URL：{url}")
            self.text_edit.setPlaceholderText(f"一行一个关键词，例如：\n{brand}\n{brand}合肥")
        else:
            self.brand_url_label.setText("该品牌还没有 URL" if brand else "还没有品牌，先新建")
            self.text_edit.setPlaceholderText(
                "先新建品牌并填 URL，或按两列 / 三列粘贴：\n"
                "示例品牌,示例品牌\n"
                "示例品牌,示例品牌,https://www.example.com"
            )
        if self.parsed:
            self._validate()

    def _new_brand(self) -> None:
        dlg = BrandDialog(self.library, parent=self)
        if dlg.exec() == QDialog.Accepted:
            self._reload_brands(select=dlg.brand_name)
            self._validate()

    def _text_changed(self) -> None:
        if self.file_rows is not None:
            self.file_rows = None
            self.file_label.setText("已切换到粘贴文本")

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择关键词文件", "", "表格 / 文本 (*.xlsx *.xlsm *.csv *.txt);;所有文件 (*.*)"
        )
        if not path:
            return
        p = Path(path)
        try:
            if p.suffix.lower() in (".xlsx", ".xlsm"):
                from openpyxl import load_workbook
                wb = load_workbook(p, read_only=True, data_only=True)
                ws = wb.active
                self.file_rows = [list(row) for row in ws.iter_rows(values_only=True)]
                wb.close()
                self.text_edit.blockSignals(True)
                self.text_edit.setPlainText("")
                self.text_edit.blockSignals(False)
            elif p.suffix.lower() == ".csv":
                self.file_rows = _read_csv_smart(p)
                self.text_edit.blockSignals(True)
                self.text_edit.setPlainText("")
                self.text_edit.blockSignals(False)
            else:
                text = _read_text_smart(p)
                self.file_rows = None
                self.text_edit.setPlainText(text)
            self.file_label.setText(f"已选择：{p.name}")
            self._validate()
        except Exception as exc:
            QMessageBox.warning(self, "读取失败", str(exc))

    def _validate(self) -> None:
        brand = self.brand_box.currentText().strip()
        if self.file_rows is not None:
            self.parsed = self.library.parse_import_rows(self.file_rows, brand=brand)
        else:
            self.parsed = self.library.parse_import_text(self.text_edit.toPlainText(), brand=brand)
        self.preview.setRowCount(0)
        valid = duplicate = invalid = 0
        for item in self.parsed:
            row = self.preview.rowCount()
            self.preview.insertRow(row)
            for col, value in enumerate([
                item.get("brand", ""), item.get("keyword", ""),
                item.get("target_url", ""), item.get("message", ""),
            ]):
                cell = QTableWidgetItem(str(value))
                cell.setToolTip(str(value))
                self.preview.setItem(row, col, cell)
            check = item.get("check")
            if check == "valid":
                valid += 1
                self.preview.item(row, 3).setForeground(Qt.darkGreen)
            elif check == "duplicate":
                duplicate += 1
                self.preview.item(row, 3).setForeground(Qt.darkYellow)
            else:
                invalid += 1
                self.preview.item(row, 3).setForeground(Qt.red)
        self.status_label.setText(f"{len(self.parsed)} 行数据 · {valid} 行可导入 · {duplicate} 行重复 · {invalid} 行无效")
        self.import_btn.setEnabled(valid > 0)
        self.import_btn.setText(f"导入 {valid} 个关键词" if valid else "导入")

    def _import(self) -> None:
        try:
            added = self.library.import_valid(self.parsed)
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        QMessageBox.information(self, "导入完成", f"已导入 {added} 个关键词。")
        self.accept()


class QueryConfigDialog(QDialog):
    def __init__(self, defaults: dict[str, Any], record_count: int, brand_count: int, parent=None):
        super().__init__(parent)
        self.defaults = defaults
        self.settings = QSettings("IndexChecker", "IndexChecker")
        self._last_good = dict(defaults.get("last_good_proxies") or {})
        self.setWindowTitle("查询设置")
        self.setMinimumWidth(860)
        self.setMaximumWidth(980)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("查询设置")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel(f"本次查询 {record_count} 个关键词 / {brand_count} 个品牌，各用自己的目标 URL。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        body = QHBoxLayout()
        body.setSpacing(16)
        left_col = QVBoxLayout()
        left_col.setSpacing(12)
        right_col = QVBoxLayout()
        right_col.setSpacing(16)
        body.addLayout(left_col, 1)
        body.addLayout(right_col, 1)
        lay.addLayout(body, 1)

        engine_card, engine_lay = self._section("搜索引擎", "可多选；谷歌在国内通常需要代理。")
        engine_grid = QGridLayout()
        engine_grid.setHorizontalSpacing(8)
        engine_grid.setVerticalSpacing(6)
        self.engine_checks: dict[str, QCheckBox] = {}
        for idx, name in enumerate(ENGINE_ORDER):
            cb = QCheckBox(ENGINE_LABEL[name])
            cb.setObjectName("EngineCheck")
            cb.setMinimumHeight(34)
            cb.setChecked(bool((defaults.get("engines") or {}).get(name, name != "google")))
            self.engine_checks[name] = cb
            engine_grid.addWidget(cb, 0, idx)
            engine_grid.setColumnStretch(idx, 1)
        engine_lay.addLayout(engine_grid)
        device_row = QHBoxLayout()
        device_row.setSpacing(8)
        device_lbl = QLabel("设备模式")
        device_lbl.setObjectName("FieldLabel")
        self.device_combo = QComboBox()
        self.device_combo.addItem("桌面端（电脑浏览器）", "desktop")
        self.device_combo.addItem("移动端（手机浏览器）", "mobile")
        self.device_combo.setToolTip(
            "移动端模拟 Pixel 7 手机：Android Chrome UA、手机视口与触控，"
            "各引擎使用手机版结果页；与桌面端浏览器配置隔离。"
        )
        init_device = str(defaults.get("device") or "desktop").strip().lower()
        self.device_combo.setCurrentIndex(1 if init_device == "mobile" else 0)
        device_lbl.setBuddy(self.device_combo)
        device_row.addWidget(device_lbl)
        device_row.addWidget(self.device_combo, 1)
        engine_lay.addLayout(device_row)
        left_col.addWidget(engine_card)

        range_card, range_lay = self._section("查询范围", "每个关键词最多翻到设定页数；模拟人工会先访问预热页再搜索。")
        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(7)
        form.setColumnMinimumWidth(0, 76)
        form.setColumnMinimumWidth(2, 76)

        def field_label(text: str) -> QLabel:
            label = QLabel(text)
            label.setObjectName("FieldLabel")
            return label

        form.addWidget(field_label("翻页上限"), 0, 0)
        self.pages_spin = QSpinBox()
        self.pages_spin.setRange(1, 20)
        self.pages_spin.setValue(int(defaults.get("pages", 2)))
        self.pages_spin.setSuffix(" 页")
        self.pages_spin.setFixedWidth(104)
        self.pages_spin.setToolTip("每个关键词最多检查几页；命中即停开启时会提前结束")
        form.addWidget(self.pages_spin, 0, 1)
        form.addWidget(field_label("翻页间隔"), 0, 2)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.5, 30.0)
        self.delay_spin.setSingleStep(0.5)
        self.delay_spin.setValue(float(defaults.get("delay", 2.0)))
        self.delay_spin.setSuffix(" 秒")
        self.delay_spin.setFixedWidth(110)
        self.delay_spin.setToolTip("每翻一页后等待的时间，过短更容易触发安全验证")
        form.addWidget(self.delay_spin, 0, 3)

        form.addWidget(field_label("验证码重试"), 1, 0)
        self.captcha_spin = QSpinBox()
        self.captcha_spin.setRange(0, 5)
        self.captcha_spin.setValue(int(defaults.get("captcha_retry", 3)))
        self.captcha_spin.setSuffix(" 次")
        self.captcha_spin.setFixedWidth(104)
        self.captcha_spin.setToolTip("触发安全验证时，重启该引擎浏览器后重试；0 表示不重试直接记异常")
        form.addWidget(self.captcha_spin, 1, 1)
        self.screenshot_all = QCheckBox("每页都截图")
        self.screenshot_all.setChecked(bool(defaults.get("screenshot_all", False)))
        self.screenshot_all.setToolTip("无论是否命中，每一页都保留截图；报告会更大")
        form.addWidget(self.screenshot_all, 1, 3)

        self.stop_on_hit = QCheckBox("命中即停止翻页")
        self.stop_on_hit.setChecked(bool(defaults.get("stop_on_hit", True)))
        self.stop_on_hit.setToolTip("只在检测到自然结果时提前结束；聚合卡片、广告不会触发停止")
        form.addWidget(self.stop_on_hit, 2, 1)
        self.headless = QCheckBox("后台运行（无头）")
        self.headless.setChecked(bool(defaults.get("headless", True)))
        self.headless.setToolTip("不弹出浏览器窗口，速度更快；关闭后可以看到查询过程")
        form.addWidget(self.headless, 2, 3)

        self.organic_only = QCheckBox("只查自然排名（屏蔽广告 / 品牌专区）")
        self.organic_only.setChecked(bool(defaults.get("organic_only", False)))
        self.organic_only.setToolTip("竞价广告、品牌专区、聚合卡片一律不算命中；排名只按自然结果计算")
        form.addWidget(self.organic_only, 5, 0, 1, 2)

        self.lock_target = QCheckBox("目标 URL 锁定具体链接")
        self.lock_target.setChecked(bool(defaults.get("lock_target_url", False)))
        self.lock_target.setToolTip("按目标 URL 的完整路径比对，只认这一页；不勾选则整个域名都算命中")
        form.addWidget(self.lock_target, 5, 2, 1, 2)

        self.shot_suggest = QCheckBox("截图：搜索框下拉词")
        self.shot_suggest.setChecked(bool(defaults.get("screenshot_suggest", False)))
        self.shot_suggest.setToolTip("在结果页搜索框重新输入关键词，截取联想下拉面板；每个词多花约 2–4 秒。"
                                     "无头模式下必应等引擎通常不返回下拉词")
        form.addWidget(self.shot_suggest, 6, 0, 1, 2)

        self.shot_related = QCheckBox("截图：相关搜索区块")
        self.shot_related.setChecked(bool(defaults.get("screenshot_related", False)))
        self.shot_related.setToolTip("截取结果页的「相关搜索 / 大家还在搜」区块，按关键词第 1 页保存一张")
        form.addWidget(self.shot_related, 6, 2, 1, 2)

        self.humanize = QCheckBox("模拟人工搜索")
        self.humanize.setChecked(bool(defaults.get("humanize", True)))
        self.humanize.setToolTip("先访问预热页/引擎首页，再输入关键词回车；更接近真人，每个词多花 2–5 秒")
        form.addWidget(self.humanize, 3, 0, 1, 4)
        form.addWidget(field_label("预热网址"), 4, 0)
        self.warmup_edit = QLineEdit(str(defaults.get("warmup") or ""))
        self.warmup_edit.setPlaceholderText("可选；多个网址用逗号分隔，留空只用引擎首页")
        self.warmup_edit.setToolTip("比如自己的站点、公众号主页。要求以 http 开头，不符合的会被忽略")
        form.addWidget(self.warmup_edit, 4, 1, 1, 3)
        self.humanize.toggled.connect(self.warmup_edit.setEnabled)
        self.warmup_edit.setEnabled(self.humanize.isChecked())
        form.addWidget(field_label("验证码识别"), 7, 0)
        self.captcha_solver = QComboBox()
        self.captcha_solver.addItem("不识别（回落到人工）", "none")
        self.captcha_solver.addItem("只用打码平台", "platform")
        self.captcha_solver.addItem("本地优先 + 平台兜底", "auto")
        _solver = str(defaults.get("captcha_solver") or "none")
        self.captcha_solver.setCurrentIndex(max(0, self.captcha_solver.findData(_solver)))
        self.captcha_solver.setToolTip("遇到百度安全验证时先自动识别；识别失败才回落到人工等待")
        form.addWidget(self.captcha_solver, 7, 1)
        form.addWidget(field_label("打码平台"), 7, 2)
        self.captcha_platform = QComboBox()
        self.captcha_platform.addItem("图鉴 ttshitu", "ttshitu")
        self.captcha_platform.addItem("云码 jfbym", "yunma")
        _plat = str(defaults.get("captcha_platform") or "ttshitu")
        self.captcha_platform.setCurrentIndex(max(0, self.captcha_platform.findData(_plat)))
        self.captcha_platform.setToolTip("图鉴填账号+密码；云码把令牌填在账号里、密码留空")
        form.addWidget(self.captcha_platform, 7, 3)
        form.addWidget(field_label("平台账号"), 8, 0)
        self.captcha_user_edit = QLineEdit(str(defaults.get("captcha_user") or ""))
        self.captcha_user_edit.setPlaceholderText("图鉴用户名，或云码令牌")
        form.addWidget(self.captcha_user_edit, 8, 1)
        form.addWidget(field_label("平台密码"), 8, 2)
        self.captcha_pass_edit = QLineEdit(str(defaults.get("captcha_pass") or ""))
        self.captcha_pass_edit.setEchoMode(QLineEdit.Password)
        self.captcha_pass_edit.setPlaceholderText("图鉴密码；云码留空")
        form.addWidget(self.captcha_pass_edit, 8, 3)
        form.addWidget(field_label("验证码类型"), 9, 0)
        self.captcha_typeid_edit = QLineEdit(str(defaults.get("captcha_typeid") or ""))
        self.captcha_typeid_edit.setPlaceholderText("留空用默认：4~6 位字母数字（图鉴 3 / 云码 10110）")
        self.captcha_typeid_edit.setToolTip("平台类目 id；百度安全验证以 4~6 位字符为主，出现点选再改")
        form.addWidget(self.captcha_typeid_edit, 9, 1, 1, 3)
        self.humanize.toggled.connect(self.warmup_edit.setEnabled)
        self.warmup_edit.setEnabled(self.humanize.isChecked())
        range_lay.addLayout(form)
        left_col.addWidget(range_card)
        left_col.addStretch(1)

        proxy_card, proxy_lay = self._section("代理设置", "只支持 HTTP / HTTPS；不填则直连。谷歌建议配本机代理端口。")
        proxy_grid = QGridLayout()
        proxy_grid.setHorizontalSpacing(8)
        proxy_grid.setVerticalSpacing(8)
        proxy_grid.setColumnMinimumWidth(0, 52)
        proxy_grid.setColumnStretch(1, 1)
        self.proxy_edits: dict[str, QLineEdit] = {}
        self.proxy_status: dict[str, QLabel] = {}
        self.proxy_buttons: dict[str, QPushButton] = {}
        for row, name in enumerate(ENGINE_ORDER):
            label = QLabel(ENGINE_LABEL[name])
            label.setObjectName("FieldLabel")
            proxy_grid.addWidget(label, row, 0)
            edit = QLineEdit(
                str((defaults.get("proxies") or {}).get(name, ""))
                or str(self._last_good.get(name, ""))
            )
            edit.setPlaceholderText("建议配置，如 7897" if name == "google" else "未配置（直连）")
            edit.setToolTip("示例：http://127.0.0.1:7897；填好后点右侧测试")
            edit.setClearButtonEnabled(True)
            self.proxy_edits[name] = edit
            proxy_grid.addWidget(edit, row, 1)
            test = ghost_button("测试")
            test.setFixedWidth(56)
            test.setFixedHeight(BUTTON_HEIGHT_SMALL)
            test.clicked.connect(lambda _=False, n=name: self._test_proxy(n))
            self.proxy_buttons[name] = test
            proxy_grid.addWidget(test, row, 2, Qt.AlignVCenter)
            status = QLabel("")
            status.setObjectName("ProxyStatus")
            status.setMinimumWidth(70)
            self.proxy_status[name] = status
            proxy_grid.addWidget(status, row, 3)
        proxy_lay.addLayout(proxy_grid)
        right_col.addWidget(proxy_card)

        out_card, out_lay = self._section("输出目录", "每次查询会在这里新建时间戳子文件夹，报告和截图都放进去。")
        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        self.outdir_edit = QLineEdit(str(defaults.get("outdir") or default_outdir()))
        self.outdir_edit.setToolTip(self.outdir_edit.text())
        self.outdir_edit.setCursorPosition(0)
        browse = ghost_button("选择")
        browse.setFixedWidth(64)
        browse.clicked.connect(self._choose_outdir)
        out_row.addWidget(self.outdir_edit, 1)
        out_row.addWidget(browse)
        out_lay.addLayout(out_row)
        right_col.addWidget(out_card)
        right_col.addStretch(1)

        lay.addWidget(make_divider())
        footer = QHBoxLayout()
        footer.setSpacing(12)
        note = QLabel(f"浏览器：{browser_summary()}")
        note.setObjectName("Caption")
        footer.addWidget(note)
        footer.addStretch(1)
        cancel = ghost_button("取消")
        cancel.setFixedWidth(80)
        cancel.clicked.connect(self.reject)
        start = primary_button("开始查询")
        start.setFixedWidth(100)
        start.clicked.connect(self._accept)
        footer.addWidget(cancel)
        footer.addWidget(start)
        lay.addLayout(footer)
        self.resize(920, 620)

    def _section(self, title: str, subtitle: str = "") -> tuple[QWidget, QVBoxLayout]:
        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabel(title)
        head.setObjectName("SectionTitle")
        lay.addWidget(head)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("Caption")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        return card, lay

    def _set_proxy_status(self, engine: str, text: str, state: str = "idle") -> None:
        label = self.proxy_status[engine]
        label.setText(text)
        label.setProperty("state", state)
        repolish(label)

    def _test_proxy(self, engine: str) -> None:
        proxy = self.proxy_edits[engine].text().strip()
        if not proxy:
            self._set_proxy_status(engine, "先填写代理地址", "error")
            return
        self.proxy_buttons[engine].setEnabled(False)
        self._set_proxy_status(engine, "测试中…", "busy")
        worker = ProxyTestThread(engine, proxy)
        _ACTIVE_PROXY_TESTS.add(worker)
        worker.result.connect(self._on_proxy_result)
        worker.finished.connect(lambda w=worker: _ACTIVE_PROXY_TESTS.discard(w))
        worker.start()

    def _on_proxy_result(self, engine: str, ok: bool, message: str) -> None:
        if ok:
            proxy = self.proxy_edits[engine].text().strip()
            self._last_good[engine] = proxy
            remember_good_proxy(self.settings, engine, proxy)
            message += " · 已记住"
        self._set_proxy_status(engine, message, "ok" if ok else "error")
        self.proxy_status[engine].setToolTip(message)
        self.proxy_buttons[engine].setEnabled(True)

    def _choose_outdir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择输出目录", self.outdir_edit.text())
        if d:
            self.outdir_edit.setText(d)
            self.outdir_edit.setToolTip(d)
            self.outdir_edit.setCursorPosition(0)

    def _accept(self) -> None:
        if not any(cb.isChecked() for cb in self.engine_checks.values()):
            QMessageBox.warning(self, "请选择引擎", "至少选择一个搜索引擎。")
            return
        if not self.outdir_edit.text().strip():
            QMessageBox.warning(self, "输出目录", "请选择输出目录。")
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "engines": {n: self.engine_checks[n].isChecked() for n in ENGINE_ORDER},
            "proxies": {n: self.proxy_edits[n].text().strip() for n in ENGINE_ORDER},
            "last_good_proxies": dict(self._last_good),
            "pages": self.pages_spin.value(),
            "headless": self.headless.isChecked(),
            "device": self.device_combo.currentData() or "desktop",
            "stop_on_hit": self.stop_on_hit.isChecked(),
            "organic_only": self.organic_only.isChecked(),
            "lock_target_url": self.lock_target.isChecked(),
            "screenshot_all": self.screenshot_all.isChecked(),
            "screenshot_suggest": self.shot_suggest.isChecked(),
            "screenshot_related": self.shot_related.isChecked(),
            "outdir": self.outdir_edit.text().strip() or str(default_outdir()),
            "delay": self.delay_spin.value(),
            "captcha_retry": self.captcha_spin.value(),
            "captcha_solver": self.captcha_solver.currentData(),
            "captcha_platform": self.captcha_platform.currentData(),
            "captcha_user": self.captcha_user_edit.text().strip(),
            "captcha_pass": self.captcha_pass_edit.text(),
            "captcha_typeid": self.captcha_typeid_edit.text().strip(),
            "humanize": self.humanize.isChecked(),
            "warmup": self.warmup_edit.text().strip(),
        }


class AboutDialog(QDialog):
    """关于窗口：作者、GitHub、版本和版权。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"关于{APP_NAME}")
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumWidth(500)
        self.setMaximumWidth(620)
        

        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(20, 18, 20, 16)
        card_lay.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(14)
        icon = QLabel()
        icon.setFixedSize(68, 68)
        icon.setAlignment(Qt.AlignCenter)
        pixmap = QApplication.windowIcon().pixmap(68, 68)
        if pixmap.isNull():
            icon.setText("收")
            icon.setObjectName("AboutMark")
        else:
            icon.setPixmap(pixmap)
        header.addWidget(icon)

        head_text = QVBoxLayout()
        head_text.setSpacing(3)
        title = QLabel(APP_NAME)
        title.setObjectName("DialogTitle")
        subtitle = QLabel(f"多品牌关键词收录查询 · v{APP_VERSION}")
        subtitle.setObjectName("Caption")
        head_text.addWidget(title)
        head_text.addWidget(subtitle)
        head_text.addStretch(1)
        header.addLayout(head_text, 1)
        card_lay.addLayout(header)

        line = make_divider()
        card_lay.addWidget(line)

        fields = QGridLayout()
        fields.setHorizontalSpacing(14)
        fields.setVerticalSpacing(10)
        fields.setColumnStretch(1, 1)

        def add_row(row: int, label: str, value: str, rich: bool = False) -> None:
            key = QLabel(label)
            key.setObjectName("FieldLabel")
            val = QLabel(value)
            val.setWordWrap(True)
            val.setObjectName("ValueText")
            if not rich and len(value) > 46:
                from PySide6.QtGui import QFontMetrics
                val.setText(QFontMetrics(val.font()).elidedText(value, Qt.ElideMiddle, 330))
                val.setToolTip(value)
            if rich:
                val.setTextFormat(Qt.RichText)
                val.setOpenExternalLinks(True)
                val.setObjectName("ValueText")
            fields.addWidget(key, row, 0)
            fields.addWidget(val, row, 1)

        link_style = f"font-size:{FONT_BODY}px;color:{LINK};text-decoration:none;"
        add_row(0, "作者", APP_AUTHOR)
        add_row(1, "GitHub", f'<a href="{APP_GITHUB_URL}" style="{link_style}">{APP_GITHUB_HANDLE}</a>', True)
        add_row(2, "地址", f'<a href="{APP_GITHUB_URL}" style="{link_style}">{APP_GITHUB_URL}</a>', True)
        add_row(3, "版本", f"v{APP_VERSION}")
        add_row(4, "版权", APP_COPYRIGHT)
        add_row(5, "运行日志", str(logs_dir()))
        card_lay.addLayout(fields)

        note = QLabel("本地运行 · 关键词不上传 · 报告可追溯")
        note.setObjectName("Caption")
        card_lay.addWidget(note)

        lay.addWidget(card)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close = primary_button("关闭")
        close.setFixedWidth(94)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        lay.addLayout(footer)
        self.adjustSize()


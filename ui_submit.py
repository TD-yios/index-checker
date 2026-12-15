from __future__ import annotations

import csv
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core.submit import ENGINE_LABELS, ENGINE_ORDER, SubmitStore, build_submitter, engine_label
from core.submit.account_import import parse_accounts_text
from core.submit.cookies import cookie_stats, parse_cookie_text
from core.submit.indexnow import new_key as indexnow_new_key
from core.submit.indexnow import write_key_file as indexnow_write_key
from core.submit.http import (
    EgressMismatch, ProxyError, build_session, egress_key, proxy_label, verify_egress,
)
from core.submit.secrets import mask
from core.submit.urls import dedupe_urls, same_site, site_host
from core.submit.worker import submit_accounts
from ui_shared import (
    danger_button, ghost_button, make_page_head, primary_button,
)
from ui_theme import (
    CARD_MARGINS, DIALOG_GAP, DIALOG_MARGINS, LINK, PAGE_GAP, PAGE_MARGINS,
    ROW_ERROR_BG, ROW_HIT_BG, TABLE_ROW_HEIGHT, TEXT_MUTED, bold_font, plain,
)

STATUS_TEXT = {
    "unchecked": "未检测",
    "ready": "正常",
    "ip_mismatch": "IP 不一致",
    "proxy_error": "代理异常",
    "ck_expired": "CK 失效",
    "verification": "需安全验证",
    "quota": "配额用完",
    "error": "异常",
}


class AccountDialog(QDialog):
    def __init__(self, store: SubmitStore, record: dict[str, Any] | None = None, parent=None):
        super().__init__(parent)
        self.store = store
        self.record = record or {}
        self.setWindowTitle("编辑提交账号" if record else "新增提交账号")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(DIALOG_GAP)

        title = QLabel("编辑提交账号" if record else "新增提交账号")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        sub = QLabel("一个账号只绑定一个站点和一个固定出口；切换账号时自动切换代理。")
        sub.setObjectName("DialogSub")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        form = QGridLayout(card)
        form.setContentsMargins(*CARD_MARGINS)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)

        self.engine_combo = QComboBox()
        for key in ENGINE_ORDER:
            self.engine_combo.addItem(ENGINE_LABELS[key], key)
        self.engine_combo.setCurrentIndex(
            max(0, self.engine_combo.findData(self.record.get("engine", "baidu_token")))
        )
        self.label_edit = QLineEdit(str(self.record.get("label") or ""))
        self.label_edit.setPlaceholderText("例如：官网-百度-账号 A")
        self.site_edit = QLineEdit(str(self.record.get("site") or ""))
        self.site_edit.setPlaceholderText("https://www.example.com")
        self.credential_edit = QLineEdit(str(self.record.get("credential") or ""))
        self.credential_edit.setEchoMode(QLineEdit.Password)
        self.gen_key_btn = ghost_button("生成 key")
        self.gen_key_btn.setToolTip("生成 32 位 IndexNow key，并导出 txt 用于上传到站点根目录")
        self.gen_key_btn.clicked.connect(self.generate_indexnow_key)
        self.import_ck_btn = ghost_button("导入 CK")
        import_menu = QMenu(self.import_ck_btn)
        import_menu.addAction("从文件导入…", self.import_cookie_file)
        import_menu.addAction("从剪贴板导入", self.import_cookie_clipboard)
        self.import_ck_btn.setMenu(import_menu)
        cred_wrap = QWidget()
        cred_row = QHBoxLayout(cred_wrap)
        cred_row.setContentsMargins(0, 0, 0, 0)
        cred_row.setSpacing(6)
        cred_row.addWidget(self.credential_edit, 1)
        cred_row.addWidget(self.gen_key_btn)
        cred_row.addWidget(self.import_ck_btn)
        self.key_location_edit = QLineEdit(
            str((self.record.get("extra") or {}).get("key_location") or "")
        )
        self.key_location_edit.setPlaceholderText("可选，例如 https://www.example.com/xxxx.txt")
        self.key_label = QLabel("key 文件地址")
        self.key_label.setObjectName("FieldLabel")

        rows = [
            ("渠道", self.engine_combo),
            ("账号备注", self.label_edit),
            ("站点", self.site_edit),
            ("凭证", cred_wrap),
        ]
        for row, (label, widget) in enumerate(rows):
            lab = QLabel(label)
            lab.setObjectName("FieldLabel")
            form.addWidget(lab, row, 0)
            form.addWidget(widget, row, 1)
        form.addWidget(self.key_label, 4, 0)
        form.addWidget(self.key_location_edit, 4, 1)

        divider = QLabel("出口隔离")
        divider.setObjectName("FieldLabel")
        form.addWidget(divider, 5, 0, 1, 2)

        self.proxy_edit = QLineEdit(str(self.record.get("proxy_url") or ""))
        self.proxy_edit.setPlaceholderText("http://host:port 或 socks5://host:port；留空为直连")
        self.proxy_user_edit = QLineEdit(str(self.record.get("proxy_username") or ""))
        self.proxy_user_edit.setPlaceholderText("代理用户名，可选")
        self.proxy_pass_edit = QLineEdit(str(self.record.get("proxy_password") or ""))
        self.proxy_pass_edit.setEchoMode(QLineEdit.Password)
        self.proxy_pass_edit.setPlaceholderText("代理密码，可选")
        self.expected_ip_edit = QLineEdit(str(self.record.get("expected_ip") or ""))
        self.expected_ip_edit.setPlaceholderText("必填时校验出口 IP，例如 1.2.3.4")
        for row, (label, widget) in enumerate([
            ("代理地址", self.proxy_edit),
            ("代理账号", self.proxy_user_edit),
            ("代理密码", self.proxy_pass_edit),
            ("期望出口 IP", self.expected_ip_edit),
        ], start=6):
            lab = QLabel(label)
            lab.setObjectName("FieldLabel")
            form.addWidget(lab, row, 0)
            form.addWidget(widget, row, 1)

        hint = QLabel("同一站点默认只保留一个 CK；开启提交页的「CK 自动切换」后，可同时勾选多个 CK，但每个 CK 必须独立出口。")
        hint.setObjectName("Caption")
        hint.setWordWrap(True)
        form.addWidget(hint, 10, 0, 1, 2)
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

        self.engine_combo.currentIndexChanged.connect(self._sync_engine)
        self._sync_engine()

    def _sync_engine(self) -> None:
        key = str(self.engine_combo.currentData() or "")
        self.key_label.setVisible(key == "indexnow")
        self.key_location_edit.setVisible(key == "indexnow")
        self.gen_key_btn.setVisible(key == "indexnow")
        self.import_ck_btn.setVisible(key == "baidu_ck")
        self.credential_edit.setEchoMode(
            QLineEdit.Normal if key == "indexnow" else QLineEdit.Password
        )
        placeholders = {
            "baidu_token": "百度搜索资源平台 token",
            "baidu_ck": "百度账号完整 Cookie，需包含 BDUSS",
            "bing": "Bing Webmaster API key",
            "indexnow": "IndexNow key（字母数字，建议 32 位）",
        }
        self.credential_edit.setPlaceholderText(placeholders.get(key, "凭证"))
        if key == "baidu_ck":
            self.credential_edit.setToolTip("CK 会加密存储；只用于对应站点的提交，不共享给其他账号")
        else:
            self.credential_edit.setToolTip("")

    def import_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入百度 CK", "",
            "Cookie 文件 (*.txt *.json);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = Path(path).read_text(encoding="gbk")
            except Exception as exc:
                QMessageBox.warning(self, "读取失败", str(exc))
                return
        except Exception as exc:
            QMessageBox.warning(self, "读取失败", str(exc))
            return
        self._apply_imported_cookie(text, "文件")

    def import_cookie_clipboard(self) -> None:
        text = QApplication.clipboard().text()
        if not text.strip():
            QMessageBox.information(self, "剪贴板为空", "请先复制浏览器 Cookie 或 Cookie 编辑器导出的内容。")
            return
        self._apply_imported_cookie(text, "剪贴板")

    def _apply_imported_cookie(self, text: str, source: str) -> None:
        cookie = parse_cookie_text(text)
        stats = cookie_stats(cookie)
        if not cookie:
            QMessageBox.warning(self, "无法识别", "没有从内容里识别到有效的 Cookie。")
            return
        if not stats["has_bduss"]:
            QMessageBox.warning(
                self, "缺少 BDUSS",
                f"已识别 {stats['count']} 个 Cookie，但没有 BDUSS。\n"
                "请确认导出的是百度账号 Cookie，而不是其他站点。",
            )
            return
        self.credential_edit.setText(cookie)
        QMessageBox.information(
            self, "CK 已导入",
            f"已从{source}导入 {stats['count']} 个 Cookie，包含 BDUSS。\n"
            "保存后会加密存储。",
        )

    def generate_indexnow_key(self) -> None:
        key = indexnow_new_key()
        self.credential_edit.setText(key)
        host = site_host(self.site_edit.text().strip())
        if host:
            self.key_location_edit.setText(f"https://{host}/{key}.txt")
        base = Path.home() / "Desktop"
        if not base.is_dir():
            base = Path.home()
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 IndexNow key 文件",
            str(base / f"{key}.txt"), "文本文件 (*.txt)",
        )
        if not path:
            QMessageBox.information(
                self, "key 已生成",
                f"key：{key}\n\n没有选择保存位置，之后可再点「生成 key」重新导出。",
            )
            return
        try:
            saved = indexnow_write_key(path, key)
        except Exception as exc:
            QMessageBox.warning(self, "写入失败", f"{type(exc).__name__}: {exc}")
            return
        target = f"https://{host}/{key}.txt" if host else f"https://<你的域名>/{key}.txt"
        QMessageBox.information(
            self, "key 文件已保存",
            f"文件：{saved}\n\n把该 txt 上传到站点根目录，确认能打开：\n{target}\n\n"
            "文件内容就是这一串 key，不要加别的内容。",
        )

    def values(self) -> dict[str, Any]:
        return {
            "id": int(self.record.get("id") or 0),
            "engine": str(self.engine_combo.currentData() or ""),
            "label": self.label_edit.text().strip(),
            "site": self.site_edit.text().strip(),
            "credential": self.credential_edit.text().strip(),
            "extra": {"key_location": self.key_location_edit.text().strip()},
            "proxy_url": self.proxy_edit.text().strip(),
            "proxy_username": self.proxy_user_edit.text().strip(),
            "proxy_password": self.proxy_pass_edit.text().strip(),
            "expected_ip": self.expected_ip_edit.text().strip(),
        }

    def _save(self) -> None:
        values = self.values()
        if not values["engine"]:
            QMessageBox.warning(self, "缺少渠道", "请选择提交渠道。")
            return
        if not values["site"]:
            QMessageBox.warning(self, "缺少站点", "请填写站点域名或 URL。")
            return
        if not values["credential"]:
            QMessageBox.warning(self, "缺少凭证", "请填写 token、CK、API key 或 IndexNow key。")
            return
        if values["expected_ip"] and not values["proxy_url"]:
            QMessageBox.warning(self, "缺少代理", "填写了期望出口 IP，就必须绑定代理。")
            return
        if values["engine"] == "baidu_ck" and "BDUSS" not in values["credential"]:
            QMessageBox.warning(self, "CK 不完整", "百度 CK 需要包含 BDUSS，请从已登录浏览器复制完整 Cookie。")
            return
        try:
            self.store.save_account(values)
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.accept()


class CheckThread(QThread):
    event = Signal(dict)

    def __init__(self, db_path: Path, account_ids: list[int], parent=None):
        super().__init__(parent)
        self.db_path = Path(db_path)
        self.account_ids = account_ids
        self._stop = threading.Event()

    def run(self) -> None:
        store = SubmitStore(self.db_path)
        try:
            for account_id in self.account_ids:
                if self._stop.is_set():
                    break
                account = store.account(account_id, reveal=True)
                if not account:
                    continue
                self.event.emit({"type": "check_start", "account_id": account_id,
                                 "label": account.get("label") or account.get("site")})
                session = None
                try:
                    session = build_session(account)
                    submitter = build_submitter(account, session=session)
                    message = submitter.test_connection()
                    store.set_status(account_id, "ready")
                    self.event.emit({"type": "check_done", "account_id": account_id,
                                     "ok": True, "message": message})
                except EgressMismatch as exc:
                    store.set_status(account_id, "ip_mismatch")
                    self.event.emit({"type": "check_done", "account_id": account_id,
                                     "ok": False, "message": f"出口校验失败：{exc}"})
                except ProxyError as exc:
                    store.set_status(account_id, "proxy_error")
                    self.event.emit({"type": "check_done", "account_id": account_id,
                                     "ok": False, "message": f"代理异常：{exc}"})
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    if "CK" in message or "登录" in message:
                        status = "ck_expired"
                    elif "验证码" in message or "安全验证" in message:
                        status = "verification"
                    else:
                        status = "error"
                    store.set_status(account_id, status)
                    self.event.emit({"type": "check_done", "account_id": account_id,
                                     "ok": False, "message": message})
                finally:
                    if session is not None:
                        try:
                            session.close()
                        except Exception:
                            pass
        finally:
            store.close()

    def stop(self) -> None:
        self._stop.set()


class SubmitWorker(QThread):
    event = Signal(dict)

    def __init__(self, db_path: Path, account_ids: list[int], urls: list[str],
                 auto_switch: bool = False, parent=None):
        super().__init__(parent)
        self.db_path = Path(db_path)
        self.account_ids = account_ids
        self.urls = urls
        self.auto_switch = auto_switch
        self._stop = threading.Event()

    def run(self) -> None:
        submit_accounts(self.db_path, self.account_ids, self.urls,
                        self.event.emit, self._stop, auto_switch_ck=self.auto_switch)

    def stop(self) -> None:
        self._stop.set()


class SubmitPage(QWidget):
    def __init__(self, main, store: SubmitStore | None = None):
        super().__init__()
        self.main = main
        self.store = store or SubmitStore()
        self.worker: SubmitWorker | None = None
        self.check_thread: CheckThread | None = None
        self._rows: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(PAGE_GAP)

        self.add_btn = primary_button("新增账号")
        self.add_btn.clicked.connect(self.add_account)
        self.head = make_page_head(
            "URL 提交",
            "主动推送新页面或更新页面。每个账号绑定固定出口，切换账号时自动切换代理。",
            "收录加速",
            [self.add_btn],
        )
        lay.addWidget(self.head)

        stats = QWidget()
        stats.setObjectName("Panel")
        stats.setAttribute(Qt.WA_StyledBackground, True)
        stats_row = QHBoxLayout(stats)
        stats_row.setContentsMargins(16, 10, 16, 10)
        stats_row.setSpacing(22)
        self.stat_accounts = self._stat(stats_row, "账号", "0")
        self.stat_urls = self._stat(stats_row, "待提交 URL", "0")
        self.stat_success = self._stat(stats_row, "成功", "0")
        self.stat_failed = self._stat(stats_row, "失败", "0")
        stats_row.addStretch(1)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("Caption")
        stats_row.addWidget(self.status_label)
        lay.addWidget(stats)

        account_panel = QWidget()
        account_panel.setObjectName("Panel")
        account_panel.setAttribute(Qt.WA_StyledBackground, True)
        account_lay = QVBoxLayout(account_panel)
        account_lay.setContentsMargins(16, 12, 16, 12)
        account_lay.setSpacing(8)
        account_top = QHBoxLayout()
        title = QLabel("提交账号")
        title.setObjectName("SectionTitle")
        account_top.addWidget(title)
        hint = QLabel("同一站点同一渠道默认只能勾选一个；开启下方自动切换后，同站点可勾选多个 CK，但每个 CK 必须独立出口。")
        hint.setObjectName("Caption")
        account_top.addWidget(hint)
        account_top.addStretch(1)
        self.batch_btn = ghost_button("批量导入 CK")
        self.batch_btn.clicked.connect(self.batch_import_accounts)
        self.edit_btn = ghost_button("编辑")
        self.edit_btn.clicked.connect(self.edit_account)
        self.del_btn = danger_button("删除")
        self.del_btn.clicked.connect(self.delete_account)
        self.check_btn = ghost_button("检测账号 / 出口")
        self.check_btn.clicked.connect(self.check_accounts)
        account_top.addWidget(self.batch_btn)
        account_top.addWidget(self.edit_btn)
        account_top.addWidget(self.del_btn)
        account_top.addWidget(self.check_btn)
        account_lay.addLayout(account_top)

        self.account_table = QTableWidget(0, 7)
        self.account_table.setObjectName("ResultTable")
        self.account_table.setHorizontalHeaderLabels([
            "选", "渠道", "备注", "站点", "代理 / 出口", "今日 / 剩余", "状态",
        ])
        self.account_table.verticalHeader().setVisible(False)
        self.account_table.setShowGrid(False)
        self.account_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.account_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.account_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.account_table.setWordWrap(False)
        self.account_table.setFixedHeight(220)
        header = self.account_table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, width in enumerate([36, 170, 145, 200, 220, 82, 95]):
            header.setSectionResizeMode(i, QHeaderView.Fixed)
            self.account_table.setColumnWidth(i, width)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.account_table.cellDoubleClicked.connect(lambda *_: self.edit_account())
        account_lay.addWidget(self.account_table)
        self.auto_switch_check = QCheckBox("CK 自动切换：配额用完或失效时，按顺序换同站点的下一个 CK")
        self.auto_switch_check.setToolTip(
            "只对百度 CK 生效。同站点勾选多个 CK 时，前一个 CK 配额用完、CK 失效或触发验证码，"
            "自动把剩余 URL 交给下一个 CK；每个 CK 仍使用自己的代理出口。"
            "注意：这会消耗下一个百度账号的当日额度，请确认账号均归你所有并遵守平台规则。"
        )
        account_lay.addWidget(self.auto_switch_check)
        lay.addWidget(account_panel)

        url_panel = QWidget()
        url_panel.setObjectName("Panel")
        url_panel.setAttribute(Qt.WA_StyledBackground, True)
        url_lay = QVBoxLayout(url_panel)
        url_lay.setContentsMargins(16, 10, 16, 10)
        url_lay.setSpacing(6)
        url_top = QHBoxLayout()
        url_title = QLabel("待提交 URL")
        url_title.setObjectName("SectionTitle")
        url_top.addWidget(url_title)
        url_hint = QLabel("每行一个，自动去重；只提交与账号站点同域的 URL。")
        url_hint.setObjectName("Caption")
        url_top.addWidget(url_hint)
        url_top.addStretch(1)
        self.url_count = QLabel("0 条")
        self.url_count.setObjectName("Caption")
        url_top.addWidget(self.url_count)
        url_lay.addLayout(url_top)
        self.url_edit = QPlainTextEdit()
        self.url_edit.setObjectName("UrlInput")
        self.url_edit.setFixedHeight(76)
        self.url_edit.setPlaceholderText("https://www.example.com/page-1\nhttps://www.example.com/page-2")
        self.url_edit.textChanged.connect(self._sync_url_count)
        url_lay.addWidget(self.url_edit)
        url_buttons = QHBoxLayout()
        self.import_btn = ghost_button("导入 txt / csv")
        self.import_btn.clicked.connect(self.import_urls)
        self.clear_btn = ghost_button("清空")
        self.clear_btn.clicked.connect(lambda: self.url_edit.clear())
        url_buttons.addWidget(self.import_btn)
        url_buttons.addWidget(self.clear_btn)
        url_buttons.addStretch(1)
        self.stop_btn = danger_button("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.start_btn = primary_button("开始提交")
        self.start_btn.clicked.connect(self.start)
        url_buttons.addWidget(self.stop_btn)
        url_buttons.addWidget(self.start_btn)
        url_lay.addLayout(url_buttons)
        lay.addWidget(url_panel)

        tabs = QWidget()
        tabs.setObjectName("Toolbar")
        tabs.setAttribute(Qt.WA_StyledBackground, True)
        tab_row = QHBoxLayout(tabs)
        tab_row.setContentsMargins(16, 8, 16, 8)
        tab_row.setSpacing(2)
        self.tab_stack = QStackedWidget()
        self.tab_buttons: dict[str, QPushButton] = {}
        for index, key in enumerate(("results", "log")):
            btn = QPushButton("提交结果" if key == "results" else "运行日志")
            btn.setObjectName("FilterTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=index: self._switch_tab(i))
            self.tab_buttons[key] = btn
            tab_row.addWidget(btn)
        tab_row.addStretch(1)
        self.export_btn = ghost_button("导出 CSV")
        self.export_btn.clicked.connect(self.export_csv)
        tab_row.addWidget(self.export_btn)
        lay.addWidget(tabs)

        self.result_table = QTableWidget(0, 7)
        self.result_table.setObjectName("ResultTable")
        self.result_table.setHorizontalHeaderLabels([
            "时间", "渠道", "账号", "URL", "状态", "HTTP", "信息",
        ])
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setShowGrid(False)
        self.result_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.result_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_table.setWordWrap(False)
        rheader = self.result_table.horizontalHeader()
        rheader.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, width in enumerate([120, 145, 115, 330, 62, 52, 250]):
            rheader.setSectionResizeMode(i, QHeaderView.Fixed)
            self.result_table.setColumnWidth(i, width)
        rheader.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tab_stack.addWidget(self.result_table)

        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("提交日志会显示在这里…")
        self.tab_stack.addWidget(self.log)
        lay.addWidget(self.tab_stack, 1)
        self.tab_buttons["results"].setChecked(True)

    @staticmethod
    def _stat(row: QHBoxLayout, label: str, value: str) -> QLabel:
        lab = QLabel(label)
        lab.setObjectName("StatLabel")
        row.addWidget(lab)
        val = QLabel(value)
        val.setObjectName("StatNumberSmall")
        row.addWidget(val)
        return val

    def _switch_tab(self, index: int) -> None:
        self.tab_stack.setCurrentIndex(index)
        for i, key in enumerate(("results", "log")):
            self.tab_buttons[key].setChecked(i == index)

    def _checked_ids(self) -> list[int]:
        ids: list[int] = []
        for row in range(self.account_table.rowCount()):
            item = self.account_table.item(row, 0)
            if item and item.checkState() == Qt.Checked:
                try:
                    ids.append(int(item.data(Qt.UserRole)))
                except Exception:
                    pass
        return ids

    def _selected_id(self) -> int:
        row = self.account_table.currentRow()
        if row < 0:
            return 0
        item = self.account_table.item(row, 0)
        try:
            return int(item.data(Qt.UserRole)) if item else 0
        except Exception:
            return 0

    def refresh(self) -> None:
        checked = set(self._checked_ids())
        accounts = self.store.accounts()
        self.account_table.setRowCount(len(accounts))
        for row, account in enumerate(accounts):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check.setCheckState(Qt.Checked if int(account["id"]) in checked else Qt.Unchecked)
            check.setData(Qt.UserRole, int(account["id"]))
            self.account_table.setItem(row, 0, check)
            values = [
                engine_label(str(account.get("engine") or "")),
                str(account.get("label") or ""),
                str(account.get("site") or ""),
                self._proxy_text(account),
                self._quota_text(account),
                STATUS_TEXT.get(str(account.get("status") or ""), str(account.get("status") or "")),
            ]
            for col, text in enumerate(values, start=1):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.account_table.setItem(row, col, item)
            self.account_table.setRowHeight(row, TABLE_ROW_HEIGHT)
        self.stat_accounts.setText(str(len(accounts)))
        self._sync_url_count()

    def _quota_text(self, account: dict[str, Any]) -> str:
        today = self.store.today_success(int(account["id"]))
        remain = account.get("remain")
        return f"{today} / {'—' if remain is None else remain}"

    @staticmethod
    def _proxy_text(account: dict[str, Any]) -> str:
        base = proxy_label(account)
        expected = str(account.get("expected_ip") or "").strip()
        return f"{base} · {expected}" if expected else base

    def _sync_url_count(self) -> None:
        count = len([line for line in self.url_edit.toPlainText().splitlines() if line.strip()])
        self.url_count.setText(f"{count} 条")
        if hasattr(self, "stat_urls") and self.stat_urls is not None:
            self.stat_urls.setText(str(count))

    def add_account(self) -> None:
        if AccountDialog(self.store, parent=self).exec() == QDialog.Accepted:
            self.refresh()

    def batch_import_accounts(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "批量导入百度 CK", "",
            "CK 账号表 (*.csv *.json *.txt);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = Path(path).read_text(encoding="gbk")
            except Exception as exc:
                QMessageBox.warning(self, "读取失败", str(exc))
                return
        except Exception as exc:
            QMessageBox.warning(self, "读取失败", str(exc))
            return

        drafts, errors = parse_accounts_text(text, Path(path).name)
        if not drafts:
            detail = "\n".join(errors[:5]) or "没有识别到账号"
            QMessageBox.warning(self, "没有可导入的账号", detail)
            return

        existing = self.store.accounts(reveal=True)
        existing_keys: set[tuple[str, str]] = set()
        for account in existing:
            if account.get("engine") != "baidu_ck":
                continue
            cookie = parse_cookie_text(str(account.get("credential") or ""))
            if cookie:
                existing_keys.add((site_host(str(account.get("site") or "")), cookie))

        kept: list[dict[str, Any]] = []
        duplicate = 0
        for draft in drafts:
            key = (site_host(str(draft.get("site") or "")), str(draft.get("credential") or ""))
            if key in existing_keys:
                duplicate += 1
                continue
            existing_keys.add(key)
            kept.append(draft)
        if not kept:
            QMessageBox.information(self, "没有新增账号", "这些 CK 都已经在账号表里。")
            return

        no_proxy = sum(1 for draft in kept if not draft.get("proxy_url"))
        lines = [
            f"文件识别 {len(drafts)} 个，格式错误跳过 {len(errors)} 个。",
            f"准备导入 {len(kept)} 个百度 CK 账号。",
        ]
        if duplicate:
            lines.append(f"重复账号跳过 {duplicate} 个。")
        if no_proxy:
            lines.append(
                f"其中 {no_proxy} 个没有填写代理地址；多 CK 提交前必须各自绑定独立出口。"
            )
        if errors:
            lines.append("错误示例：" + errors[0])
        lines.append("\n导入后会加密存储。继续？")
        if QMessageBox.question(self, "批量导入 CK", "\n".join(lines)) != QMessageBox.Yes:
            return

        imported = 0
        failures: list[str] = []
        for draft in kept:
            try:
                self.store.save_account(draft)
                imported += 1
            except Exception as exc:
                failures.append(f"{draft.get('label') or draft.get('site')}：{exc}")
        self.refresh()
        message = f"已导入 {imported} 个百度 CK 账号。"
        if failures:
            message += "\n失败 " + str(len(failures)) + " 个：\n" + "\n".join(failures[:5])
        QMessageBox.information(self, "批量导入完成", message)

    def edit_account(self) -> None:
        account_id = self._selected_id()
        if not account_id:
            QMessageBox.information(self, "选择账号", "先在表格里选中一行账号。")
            return
        account = self.store.account(account_id, reveal=True)
        if not account:
            return
        if AccountDialog(self.store, account, self).exec() == QDialog.Accepted:
            self.refresh()

    def delete_account(self) -> None:
        account_id = self._selected_id()
        if not account_id:
            QMessageBox.information(self, "选择账号", "先在表格里选中一行账号。")
            return
        if QMessageBox.question(self, "删除账号", "确定删除这个提交账号？历史记录会保留。") != QMessageBox.Yes:
            return
        self.store.delete_account(account_id)
        self.refresh()

    def check_accounts(self) -> None:
        ids = self._checked_ids() or ([self._selected_id()] if self._selected_id() else [])
        if not ids:
            QMessageBox.information(self, "选择账号", "勾选或选中要检测的账号。")
            return
        if self.check_thread and self.check_thread.isRunning():
            return
        self.status_label.setText("正在检测…")
        self.check_thread = CheckThread(Path(self.store.path), ids)
        self.check_thread.event.connect(self._on_check_event)
        self.check_thread.finished.connect(lambda: self.status_label.setText("空闲"))
        self.check_thread.start()

    def _on_check_event(self, ev: dict[str, Any]) -> None:
        if ev.get("type") == "check_start":
            self._log(f"检测 {ev.get('label')}")
        elif ev.get("type") == "check_done":
            level = "成功" if ev.get("ok") else "失败"
            self._log(f"{ev.get('label')}：{level} · {ev.get('message')}")
            self.refresh()

    def import_urls(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入 URL", "", "文本 / CSV (*.txt *.csv);;所有文件 (*.*)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = Path(path).read_text(encoding="gbk")
            except Exception as exc:
                QMessageBox.warning(self, "读取失败", str(exc))
                return
        except Exception as exc:
            QMessageBox.warning(self, "读取失败", str(exc))
            return
        lines = []
        for line in text.replace(",", "\n").splitlines():
            value = line.strip()
            if value.startswith("http"):
                lines.append(value)
        if not lines:
            QMessageBox.information(self, "没有 URL", "文件里没有找到 http/https 链接。")
            return
        existing = [x.strip() for x in self.url_edit.toPlainText().splitlines() if x.strip()]
        self.url_edit.setPlainText("\n".join(existing + lines))

    def add_urls(self, urls: list[str]) -> None:
        existing = [x.strip() for x in self.url_edit.toPlainText().splitlines() if x.strip()]
        self.url_edit.setPlainText("\n".join(existing + [u for u in urls if u.strip()]))
        if self.main is not None and hasattr(self.main, "switch_page"):
            self.main.switch_page("submit")

    def start(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        ids = self._checked_ids()
        if not ids:
            QMessageBox.information(self, "选择账号", "先勾选要使用的提交账号。")
            return
        accounts = [self.store.account(i, reveal=False) for i in ids]
        accounts = [a for a in accounts if a]
        auto_switch = self.auto_switch_check.isChecked()
        site_accounts = accounts if not auto_switch else [
            a for a in accounts if a.get("engine") != "baidu_ck"
        ]
        sites = [(str(a.get("engine") or ""), site_host(str(a.get("site") or "")))
                 for a in site_accounts]
        if len(set(sites)) != len(sites):
            QMessageBox.warning(
                self, "站点重复",
                "同一站点在同一渠道只能选择一个账号；百度、必应等不同渠道可以同时勾选。",
            )
            return
        seen_egress: dict[tuple[str, ...], str] = {}
        for account in accounts:
            if account.get("engine") != "baidu_ck":
                continue
            key = egress_key(account)
            label = str(account.get("label") or account.get("site") or "")
            if key in seen_egress:
                QMessageBox.warning(
                    self, "CK 出口未隔离",
                    f"{label} 与 {seen_egress[key]} 共用同一出口。\n"
                    "请为每个 CK 绑定独立代理和期望 IP 后再提交。",
                )
                return
            seen_egress[key] = label
        raw_urls = [x.strip() for x in self.url_edit.toPlainText().splitlines() if x.strip()]
        urls, skipped = dedupe_urls(raw_urls)
        if not urls:
            QMessageBox.information(self, "没有 URL", "请先粘贴或导入要提交的 URL。")
            return
        if skipped:
            self._log(f"预检跳过 {len(skipped)} 条：" + "；".join(f"{u}（{r}）" for u, r in skipped[:5]))
        self.result_table.setRowCount(0)
        self.log.clear()
        if auto_switch:
            self._log("已开启 CK 自动切换：配额用完或失效时按顺序换同站点的下一个 CK。")
        self._rows.clear()
        self.stat_success.setText("0")
        self.stat_failed.setText("0")
        self.stat_urls.setText(str(len(urls)))
        self.status_label.setText("提交中…")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.worker = SubmitWorker(Path(self.store.path), ids, urls, auto_switch=auto_switch)
        self.worker.event.connect(self._on_event)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def stop(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.status_label.setText("正在停止…")
            self.stop_btn.setEnabled(False)

    def shutdown(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(3000)
        if self.check_thread and self.check_thread.isRunning():
            self.check_thread.stop()
            self.check_thread.wait(3000)

    def _finished(self) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if not self.status_label.text().startswith("已停止"):
            self.status_label.setText("已完成")
        self.refresh()

    def _on_event(self, ev: dict[str, Any]) -> None:
        etype = ev.get("type")
        if etype == "account_start":
            self._log(f"开始账号：{ev.get('label')}（{engine_label(str(ev.get('engine') or ''))}）")
        elif etype == "log":
            self._log(str(ev.get("message") or ""), str(ev.get("level") or "info"))
        elif etype == "item":
            self._append_result(ev)
        elif etype == "account_done":
            self._log(
                f"账号结束：成功 {ev.get('success', 0)} · 失败 {ev.get('failed', 0)}"
                f" · 跳过 {ev.get('skipped', 0)}"
                + (f" · {ev.get('message')}" if ev.get("message") else "")
            )
        elif etype == "done":
            self.stat_success.setText(str(ev.get("success", 0)))
            self.stat_failed.setText(str(ev.get("failed", 0)))
            self.status_label.setText("已停止" if ev.get("stopped") else "已完成")

    def _append_result(self, ev: dict[str, Any]) -> None:
        row = self.result_table.rowCount()
        self.result_table.insertRow(row)
        status = str(ev.get("status") or "")
        status_text = {"success": "成功", "failed": "失败", "skipped": "跳过"}.get(status, status)
        values = [
            datetime.now().strftime("%H:%M:%S"),
            engine_label(str(ev.get("engine") or "")), str(ev.get("label") or ""),
            str(ev.get("url") or ""), status_text, str(ev.get("http_status") or ""),
            str(ev.get("message") or ""),
        ]
        for col, text in enumerate(values):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if status == "success":
                item.setBackground(QColor(ROW_HIT_BG))
            elif status == "failed":
                item.setBackground(QColor(ROW_ERROR_BG))
            self.result_table.setItem(row, col, item)
        self.result_table.setRowHeight(row, TABLE_ROW_HEIGHT)
        self.result_table.scrollToBottom()
        self._rows.append(ev)

    def _log(self, message: str, level: str = "info") -> None:
        prefix = {"error": "[错误] ", "warn": "[警告] "}.get(level, "")
        self.log.appendPlainText(prefix + message)
        if level == "error":
            self.status_label.setText("有错误，见运行日志")

    def export_csv(self) -> None:
        rows = self.store.recent_items(5000)
        if not rows:
            QMessageBox.information(self, "没有记录", "还没有提交记录。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出提交结果", "URL提交结果.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["时间", "渠道", "账号", "站点", "URL", "状态", "HTTP", "信息"])
                for row in rows:
                    writer.writerow([
                        row.get("submitted_at", ""), engine_label(str(row.get("engine") or "")),
                        row.get("label", ""), row.get("site", ""), row.get("url", ""),
                        row.get("status", ""), row.get("http_status", ""), row.get("message", ""),
                    ])
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "导出完成", path)

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from core.browser import select_browser
from core.config import ENGINE_LABEL
from ui_theme import DOT_SIZE, FONT_MICRO, PRIMARY_DARK, STAT_STRIP_HEIGHT, plain

APP_NAME = "收录查询工具"
APP_VERSION = "6.55.0"
APP_AUTHOR = "aromer"
APP_GITHUB_HANDLE = "@TD-yios"
APP_GITHUB_URL = "https://github.com/TD-yios/index-checker"
APP_COPYRIGHT = "© 2026 aromer · MIT License"
ENGINE_ORDER = ["baidu", "google", "bing", "toutiao"]
TYPE_ORDER = [("brand", "品牌专区"), ("card", "聚合卡片"), ("ad", "竞价广告"), ("organic", "自然排名")]
TYPE_LABEL = dict(TYPE_ORDER)
TYPE_COLOR = {"brand": "#FEF3C7", "card": "#DBEAFE", "ad": "#FEE2E2", "organic": "#DCFCE7"}


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / "IndexChecker"
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_outdir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "IndexChecker" / "outputs"
    else:
        base = Path(__file__).resolve().parent / "outputs"
    return base


def logs_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "IndexChecker" / "logs"
    base.mkdir(parents=True, exist_ok=True)
    return base


class RunLogger:
    """每次查询写一份 JSONL 运行日志，方便排查代理、验证码和进程问题。"""

    def __init__(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = logs_dir() / f"run_{stamp}.jsonl"

    def write(self, event: dict) -> None:
        try:
            record = {
                "ts": datetime.now().isoformat(timespec="seconds"),
                "event": event,
            }
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass


class SingleInstance:
    """Windows 本地单实例：第二次启动时把已打开的窗口唤到前台。"""

    def __init__(self, key: str = "IndexChecker_SingleInstance_v3"):
        self.key = key
        self.server: QLocalServer | None = None

    def activate_existing(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.key)
        if not socket.waitForConnected(500):
            return False
        socket.write(b"show")
        socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return True

    def listen(self, window) -> bool:
        self.server = QLocalServer()
        QLocalServer.removeServer(self.key)
        if not self.server.listen(self.key):
            return False
        self.server.newConnection.connect(lambda: self._handle_connection(window))
        return True

    def _handle_connection(self, window) -> None:
        if not self.server:
            return
        while self.server.hasPendingConnections():
            connection = self.server.nextPendingConnection()
            if connection is None:
                continue
            connection.waitForReadyRead(300)
            try:
                connection.readAll()
            except Exception:
                pass
            window.showNormal()
            window.raise_()
            window.activateWindow()
            connection.disconnectFromServer()


def open_path(path: str | Path) -> None:
    if not path:
        return
    p = Path(path)
    if not p.exists():
        return
    try:
        os.startfile(str(p))
    except Exception:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child = item.layout()
        if widget is not None:
            widget.deleteLater()
        elif child is not None:
            clear_layout(child)


def default_query_settings() -> dict[str, Any]:
    return {
        "engines": {"baidu": True, "google": False, "bing": True, "toutiao": False},
        "pages": 2,
        "proxies": {n: "" for n in ENGINE_ORDER},
        "last_good_proxies": {n: "" for n in ENGINE_ORDER},
        "headless": True,
        "device": "desktop",
        "stop_on_hit": True,
        "organic_only": False,
        "lock_target_url": False,
        "screenshot_all": False,
        "screenshot_suggest": False,
        "screenshot_related": False,
        "outdir": str(default_outdir()),
        "delay": 2.0,
        "captcha_retry": 3,
        "captcha_solver": "none",
        "captcha_platform": "ttshitu",
        "captcha_user": "",
        "captcha_pass": "",
        "captcha_typeid": "",
        "humanize": True,
        "warmup": "",
    }


def load_query_settings(settings: QSettings) -> dict[str, Any]:
    data = default_query_settings()
    raw = settings.value("query_settings", "")
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                for key in ("pages", "headless", "device", "stop_on_hit", "screenshot_all", "outdir", "delay",
                            "captcha_retry", "humanize", "warmup", "organic_only", "lock_target_url",
                        "captcha_solver", "captcha_platform", "captcha_user", "captcha_pass", "captcha_typeid",
                            "screenshot_suggest", "screenshot_related"):
                    if key in loaded:
                        data[key] = loaded[key]
                for key in ("engines", "proxies", "last_good_proxies"):
                    if isinstance(loaded.get(key), dict):
                        data[key].update(loaded[key])
        except Exception:
            pass
    if data.get("device") not in ("desktop", "mobile"):
        data["device"] = "desktop"
    return data


def save_query_settings(settings: QSettings, data: dict[str, Any]) -> None:
    settings.setValue("query_settings", json.dumps(data, ensure_ascii=False))


def remember_good_proxy(settings: QSettings, engine: str, proxy: str) -> None:
    if not proxy:
        return
    data = load_query_settings(settings)
    data.setdefault("last_good_proxies", {})[engine] = proxy
    save_query_settings(settings, data)


def browser_summary() -> str:
    choice = select_browser()
    return choice.status_text()


def make_divider(vertical: bool = False) -> QWidget:
    """统一的分隔线：横向 1px 高，纵向 1px 宽、24px 高。"""
    line = QWidget()
    line.setObjectName("Divider")
    line.setAttribute(Qt.WA_StyledBackground, True)
    if vertical:
        line.setFixedWidth(1)
        line.setFixedHeight(24)
    else:
        line.setFixedHeight(1)
    return line


def empty_block(title: str, hint: str, action_text: str = "", action=None,
                primary: bool = False) -> QWidget:
    """统一空态：标题 + 一句说明 + 可选按钮，整体垂直居中。"""
    box = QWidget()
    plain(box)
    v = QVBoxLayout(box)
    v.setContentsMargins(24, 24, 24, 24)
    v.setSpacing(8)
    v.addStretch(1)
    title_label = QLabel(title)
    title_label.setObjectName("EmptyTitle")
    title_label.setAlignment(Qt.AlignCenter)
    v.addWidget(title_label)
    hint_label = QLabel(hint)
    hint_label.setObjectName("Caption")
    hint_label.setAlignment(Qt.AlignCenter)
    hint_label.setWordWrap(True)
    v.addWidget(hint_label)
    if action_text and action is not None:
        btn = primary_button(action_text) if primary else ghost_button(action_text)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.addStretch(1)
        row.addWidget(btn)
        row.addStretch(1)
        v.addLayout(row)
        btn.clicked.connect(action)
        box.action_button = btn
    v.addStretch(1)
    return box


def make_page_head(title: str, subtitle: str, eyebrow: str = "",
                   actions: list[QWidget] | None = None) -> QWidget:
    head = QWidget()
    h = QHBoxLayout(head)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(16)
    left = QVBoxLayout()
    left.setSpacing(6)
    if eyebrow:
        eyebrow_label = QLabel(eyebrow)
        eyebrow_label.setObjectName("Eyebrow")
        left.addWidget(eyebrow_label)
    title_label = QLabel(title)
    title_label.setObjectName("PageTitle")
    left.addWidget(title_label)
    sub = QLabel(subtitle)
    sub.setObjectName("PageSub")
    sub.setWordWrap(True)
    left.addWidget(sub)
    h.addLayout(left, 1)
    if actions:
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        for widget in actions:
            action_row.addWidget(widget)
        h.addLayout(action_row, 0)
    return head


def primary_button(text: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("PrimaryButton")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def ghost_button(text: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("GhostButton")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def danger_button(text: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("DangerButton")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def link_button(text: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("LinkButton")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


class StatStrip(QWidget):
    """紧凑状态条：总数 + 四个状态 + 最近查询提示。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SummaryStrip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(STAT_STRIP_HEIGHT)
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 20, 0)
        h.setSpacing(12)

        self.total = QLabel("0")
        self.total.setObjectName("StatNumber")
        h.addWidget(self.total)
        total_label = QLabel("个关键词")
        total_label.setObjectName("StatLabel")
        h.addWidget(total_label)
        self.brand_label = QLabel("0 个品牌")
        self.brand_label.setObjectName("Caption")
        h.addWidget(self.brand_label)

        line = make_divider(vertical=True)
        h.addWidget(line)

        self.items: dict[str, QLabel] = {}
        labels = [("pending", "待查", "DotPending"), ("hit", "已命中", "DotHit"),
                  ("miss", "未命中", "DotMiss"), ("error", "异常", "DotError")]
        for key, text, dot_name in labels:
            dot = QLabel()
            dot.setObjectName(dot_name)
            dot.setFixedSize(DOT_SIZE, DOT_SIZE)
            h.addWidget(dot)
            number = QLabel("0")
            number.setObjectName("StatNumberSmall")
            h.addWidget(number)
            label = QLabel(text)
            label.setObjectName("StatLabel")
            h.addWidget(label)
            self.items[key] = number

        h.addStretch(1)
        self.note = QLabel("")
        self.note.setObjectName("Caption")
        h.addWidget(self.note)

    def set_values(self, total: int, brands: int, pending: int, hit: int, miss: int,
                   error: int, note: str = "") -> None:
        self.total.setText(str(total))
        self.brand_label.setText(f"{brands} 个品牌")
        self.items["pending"].setText(str(pending))
        self.items["hit"].setText(str(hit))
        self.items["miss"].setText(str(miss))
        self.items["error"].setText(str(error))
        self.note.setText(note)


class RunnerThread(QThread):
    event = Signal(dict)
    finished_code = Signal(int)

    def __init__(self, config_path: Path, stopfile: Path, parent=None):
        super().__init__(parent)
        self.config_path = config_path
        self.stopfile = Path(stopfile)
        self.proc: subprocess.Popen | None = None

    def run(self) -> None:
        try:
            self.stopfile.unlink(missing_ok=True)
        except Exception:
            pass
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--cli"]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve().parent / "runner.py")]
        cmd += ["--config", str(self.config_path), "--stopfile", str(self.stopfile)]

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                env=env, creationflags=flags, cwd=str(Path(__file__).resolve().parent),
            )
        except Exception as exc:
            self.event.emit({"type": "fatal", "message": f"无法启动查询进程：{exc}"})
            self.finished_code.emit(1)
            return

        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except Exception:
                event = {"type": "log", "level": "info", "message": line}
            self.event.emit(event)
        self.finished_code.emit(self.proc.wait())

    def request_stop(self) -> None:
        try:
            self.stopfile.parent.mkdir(parents=True, exist_ok=True)
            self.stopfile.write_text("1", encoding="utf-8")
        except Exception:
            pass

    def kill_tree(self) -> None:
        """停止查询进程及其浏览器子进程，避免关闭窗口后残留 Chrome。"""
        if not self.proc or self.proc.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                    capture_output=True, text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                return
            except Exception:
                pass
        try:
            self.proc.kill()
        except Exception:
            pass

    def stop(self) -> None:
        self.request_stop()
        if self.proc and self.proc.poll() is None:
            for _ in range(30):
                if self.proc.poll() is not None:
                    return
                self.msleep(200)
            try:
                self.proc.terminate()
            except Exception:
                pass

STYLE = ""  # 已废弃：样式表统一从 ui_theme.STYLE 取，随主题切换重新生成

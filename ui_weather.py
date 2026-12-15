"""本地天气界面：侧栏一行小条 + 详情对话框。

侧栏条只显示「图标 城市 温度」，点开看实况 12 项、24 小时和 7 天。
所有网络请求都在 QThread 里跑，主线程不阻塞；失败在界面写明原因，不静默。
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from core.weather import (
    Place, Weather, WeatherError, WeatherService, geocode, locate_by_ip, uv_level,
)
from ui_shared import clear_layout, ghost_button, make_divider
from ui_theme import DANGER, TEXT_MUTED, bold_font


class TaskThread(QThread):
    """把任意无参函数丢到后台跑，结果用信号回主线程。"""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except Exception as exc:  # 异常一律带回界面，不吞
            self.failed.emit(str(exc) or type(exc).__name__)


class WeatherChip(QPushButton):
    """侧栏底部的一行天气，点击打开详情。"""

    def __init__(self, service: WeatherService, parent=None):
        super().__init__(parent)
        self.service = service
        self._thread: TaskThread | None = None
        self.setObjectName("WeatherChip")
        self.setCursor(Qt.PointingHandCursor)
        self.setText("⛅ 天气加载中…")
        self.setToolTip("点击查看 24 小时与 7 天预报")
        self.refresh(False)

        self._timer = QTimer(self)
        self._timer.setInterval(600_000)   # 10 分钟，和 Open-Meteo 缓存粒度一致
        self._timer.timeout.connect(lambda: self.refresh(True))
        self._timer.start()

    def refresh(self, force: bool = True) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        if force or self.service.last is None:
            self.setText("⛅ 天气加载中…")
        thread = TaskThread(lambda: self.service.load(refresh=force), self)
        thread.done.connect(self._apply)
        thread.failed.connect(self._fail)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        thread.start()

    def _apply(self, weather: Weather) -> None:
        cur = weather.current
        tail = " · 缓存" if weather.stale else ""
        self.setText(f"{weather.city} {cur.temp:.0f}° {cur.desc}{tail}")
        lines = [
            f"{weather.city} · {cur.desc} {cur.temp:.1f}°C（体感 {cur.feels:.0f}°）",
            f"最高 {weather.days[0].tmax:.0f}° / 最低 {weather.days[0].tmin:.0f}°"
            if weather.days else "",
            f"湿度 {cur.humidity}% · 风 {cur.wind_text} · 云量 {cur.cloud}%",
            f"更新于 {weather.fetched_text} · 点击查看 24 小时与 7 天",
        ]
        if weather.stale and weather.error:
            lines.insert(0, f"更新失败：{weather.error}")
        self.setToolTip("\n".join(x for x in lines if x))

    def _fail(self, message: str) -> None:
        self.setText("⛅ 天气不可用")
        self.setToolTip(f"加载失败：{message}\n点击重试")


class WeatherDialog(QDialog):
    """实况 + 24 小时 + 7 天，城市可搜索更换。"""

    def __init__(self, service: WeatherService, parent=None):
        super().__init__(parent)
        self.service = service
        self._thread: TaskThread | None = None
        self.setWindowTitle("本地天气")
        self.setMinimumSize(800, 800)
        self.resize(820, 840)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("本地天气")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.updated = QLabel("")
        self.updated.setObjectName("Caption")
        head.addWidget(self.updated)
        self.refresh_btn = ghost_button("刷新")
        self.refresh_btn.clicked.connect(lambda: self.load(True))
        head.addWidget(self.refresh_btn)
        lay.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(6)
        tag = QLabel("城市")
        tag.setObjectName("FieldLabel")
        row.addWidget(tag)
        self.city_edit = QLineEdit(self.service.city)
        self.city_edit.setPlaceholderText("例如 上海 / 杭州 / 东京")
        self.city_edit.setFixedWidth(180)
        self.city_edit.returnPressed.connect(self.search)
        row.addWidget(self.city_edit)
        self.search_btn = ghost_button("搜索")
        self.search_btn.clicked.connect(self.search)
        row.addWidget(self.search_btn)
        self.here_btn = ghost_button("按网络定位")
        self.here_btn.clicked.connect(self.locate)
        row.addWidget(self.here_btn)
        row.addStretch(1)
        lay.addLayout(row)

        card = QWidget()
        card.setObjectName("Panel")
        card.setAttribute(Qt.WA_StyledBackground, True)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(18, 14, 18, 16)
        card_lay.setSpacing(10)

        self.city_label = QLabel(self.service.city)
        self.city_label.setFont(bold_font(16))
        card_lay.addWidget(self.city_label)

        self.icon_label = QLabel("⛅")
        self.icon_label.setStyleSheet("font-size: 34px;")
        self.temp_label = QLabel("--°")
        self.temp_label.setFont(bold_font(40))
        self.desc_label = QLabel("正在获取…")
        self.desc_label.setObjectName("Caption")
        self.range_label = QLabel("")
        self.range_label.setObjectName("Caption")

        current_row = QHBoxLayout()
        current_row.setSpacing(10)
        current_row.addWidget(self.icon_label)
        current_row.addWidget(self.temp_label)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.addWidget(self.desc_label)
        text_col.addWidget(self.range_label)
        current_row.addLayout(text_col)
        current_row.addStretch(1)
        card_lay.addLayout(current_row)
        card_lay.addWidget(make_divider())

        self.metric_values: dict[str, QLabel] = {}
        metrics = [
            ("体感", "feels"), ("湿度", "humidity"), ("风速", "wind"),
            ("阵风", "gust"), ("风向", "wind_deg"), ("云量", "cloud"),
            ("气压", "pressure"), ("降水", "precip"), ("能见度", "visibility"),
            ("紫外线", "uv"), ("日出", "sunrise"), ("日落", "sunset"),
        ]
        mbox = QWidget()
        mgrid = QGridLayout(mbox)
        mgrid.setContentsMargins(0, 0, 0, 0)
        mgrid.setHorizontalSpacing(18)
        mgrid.setVerticalSpacing(10)
        for index, (label, key) in enumerate(metrics):
            cell = QWidget()
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(1)
            cap = QLabel(label)
            cap.setObjectName("Caption")
            val = QLabel("--")
            val.setFont(bold_font(15))
            v.addWidget(cap)
            v.addWidget(val)
            mgrid.addWidget(cell, index // 4, index % 4)
            self.metric_values[key] = val
        for col in range(4):
            mgrid.setColumnStretch(col, 1)
        card_lay.addWidget(mbox)
        lay.addWidget(card)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {DANGER}; font-size: 12px;")
        lay.addWidget(self.error_label)

        hours_head = QLabel("24 小时")
        hours_head.setObjectName("FieldLabel")
        lay.addWidget(hours_head)
        self.hours_scroll = QScrollArea()
        self.hours_scroll.setWidgetResizable(True)
        self.hours_scroll.setFixedHeight(108)
        self.hours_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.hours_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.hours_inner = QWidget()
        self.hours_row = QHBoxLayout(self.hours_inner)
        self.hours_row.setContentsMargins(2, 2, 2, 2)
        self.hours_row.setSpacing(4)
        self.hours_scroll.setWidget(self.hours_inner)
        lay.addWidget(self.hours_scroll)

        lay.addWidget(make_divider())

        days_head = QLabel("7 天趋势")
        days_head.setObjectName("FieldLabel")
        lay.addWidget(days_head)
        self.days_box = QVBoxLayout()
        self.days_box.setSpacing(4)
        days_wrap = QWidget()
        days_wrap.setLayout(self.days_box)
        lay.addWidget(days_wrap)
        lay.addStretch(1)

        foot = QLabel("数据源 Open-Meteo（免密钥）· 定位 BigDataCloud · 10 分钟内复用缓存")
        foot.setObjectName("Faint")
        lay.addWidget(foot)

        self.load(False)

    # ---------------- 交互 ----------------
    def _run(self, fn: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        thread = TaskThread(fn, self)
        thread.done.connect(on_done)
        thread.failed.connect(self._fail)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        thread.start()

    def load(self, force: bool = True, city: str | None = None) -> None:
        self.error_label.setText("")
        if force:
            self.updated.setText("获取中…")
        self._run(lambda: self.service.load(refresh=force, city=city), self._fill)

    def search(self) -> None:
        name = self.city_edit.text().strip()
        if not name:
            return
        self.error_label.setText("")
        self._run(lambda: geocode(name, count=5), self._choose)

    def locate(self) -> None:
        self.error_label.setText("")
        self._run(lambda: locate_by_ip(), self._located)

    def _located(self, place: Place | None) -> None:
        if place is None:
            self.error_label.setText("按网络定位失败：拿不到城市（接口不可用或返回为空），可手动搜索城市。")
            return
        self._pick(place)

    def _choose(self, places: list[Place]) -> None:
        if not places:
            self.error_label.setText(f"没有找到「{self.city_edit.text().strip()}」，换个写法试试。")
            return
        if len(places) == 1:
            self._pick(places[0])
            return
        menu = QMenu(self)
        for place in places:
            action = menu.addAction(place.title)
            action.triggered.connect(lambda _=False, p=place: self._pick(p))
        menu.exec(self.search_btn.mapToGlobal(self.search_btn.rect().bottomLeft()))

    def _pick(self, place: Place) -> None:
        self.service.set_city(place.name, place.lat, place.lon)
        self.city_edit.setText(place.name)
        self.load(True)

    # ---------------- 渲染 ----------------
    def _fill(self, weather: Weather) -> None:
        cur = weather.current
        self.city_label.setText(weather.city + ("（缓存）" if weather.stale else ""))
        self.icon_label.setText(cur.icon)
        self.temp_label.setText(f"{cur.temp:.0f}°")
        self.desc_label.setText(f"{cur.desc} · 体感 {cur.feels:.0f}°")
        if weather.days:
            self.range_label.setText(
                f"最高 {weather.days[0].tmax:.0f}° / 最低 {weather.days[0].tmin:.0f}°"
            )
        self.updated.setText(f"更新于 {weather.fetched_text}")

        values = {
            "feels": f"{cur.feels:.0f}°",
            "humidity": f"{cur.humidity}%",
            "wind": f"{cur.wind:.0f} km/h",
            "gust": f"{cur.gust:.0f} km/h",
            "wind_deg": f"{cur.wind_deg:.0f}°",
            "cloud": f"{cur.cloud}%",
            "pressure": f"{cur.pressure:.0f} hPa",
            "precip": f"{cur.precip:.1f} mm",
            "visibility": f"{cur.visibility_km:.0f} km",
            "uv": f"{cur.uv:.1f}（{uv_level(cur.uv)}）",
            "sunrise": weather.sunrise or "--:--",
            "sunset": weather.sunset or "--:--",
        }
        for key, text in values.items():
            self.metric_values[key].setText(text)

        clear_layout(self.hours_row)
        for point in weather.hours[:24]:
            cell = QWidget()
            cell.setFixedWidth(52)
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            hour = QLabel(point.label)
            hour.setObjectName("Caption")
            hour.setAlignment(Qt.AlignCenter)
            icon = QLabel(point.icon)
            icon.setAlignment(Qt.AlignCenter)
            icon.setStyleSheet("font-size: 18px;")
            temp = QLabel(f"{point.temp:.0f}°")
            temp.setFont(bold_font(13))
            temp.setAlignment(Qt.AlignCenter)
            pop = QLabel(f"💧{point.pop}%")
            pop.setObjectName("Caption")
            pop.setAlignment(Qt.AlignCenter)
            for widget in (hour, icon, temp, pop):
                v.addWidget(widget)
            self.hours_row.addWidget(cell)
        self.hours_row.addStretch(1)

        clear_layout(self.days_box)
        for day in weather.days[:7]:
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(10)
            label = QLabel(day.label)
            label.setFixedWidth(44)
            label.setFont(bold_font(13))
            icon = QLabel(day.icon)
            icon.setFixedWidth(24)
            desc = QLabel(day.desc)
            desc.setMinimumWidth(120)
            span = QLabel(f"{day.tmin:.0f}° ~ {day.tmax:.0f}°")
            span.setObjectName("Caption")
            span.setFixedWidth(96)
            span.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(label)
            h.addWidget(icon)
            h.addWidget(desc, 1)
            h.addWidget(span)
            self.days_box.addWidget(line)

        if weather.stale and weather.error:
            self.error_label.setText(f"刷新失败，显示的是上次数据：{weather.error}")
        else:
            self.error_label.setText("")

    def _fail(self, message: str) -> None:
        self.updated.setText("")
        self.error_label.setText(f"加载失败：{message}")
"""本地天气：数据直接取自 Open-Meteo（免密钥），不经过任何中间服务。

- 实况 / 24 小时 / 7 天一次请求拿全（字段与 Open-Meteo 官方一致）
- 城市用 Open-Meteo Geocoding 解析，选中后把经纬度写进 weather.json
- 10 分钟内复用内存结果；刷新失败时保留上一次数据并标注「缓存」
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .library import library_data_dir

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
REVERSE_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"

DEFAULT_CITY = "北京"
DEFAULT_LAT = 39.9042
DEFAULT_LON = 116.4074
CACHE_TTL = 600          # 秒；侧栏 10 分钟自动刷新一次
TIMEOUT = 15

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)

WMO: dict[int, tuple[str, str]] = {
    0: ("☀️", "晴"),
    1: ("🌤️", "晴间少云"),
    2: ("⛅", "多云"),
    3: ("☁️", "阴"),
    45: ("🌫️", "雾"),
    48: ("🌫️", "雾凇"),
    51: ("🌦️", "小毛毛雨"),
    53: ("🌦️", "毛毛雨"),
    55: ("🌧️", "大毛毛雨"),
    56: ("🌧️", "冻毛毛雨"),
    57: ("🌧️", "强冻毛毛雨"),
    61: ("🌦️", "小雨"),
    63: ("🌧️", "中雨"),
    65: ("🌧️", "大雨"),
    66: ("🌧️", "冻雨"),
    67: ("🌧️", "强冻雨"),
    71: ("🌨️", "小雪"),
    73: ("🌨️", "中雪"),
    75: ("❄️", "大雪"),
    77: ("❄️", "雪粒"),
    80: ("🌦️", "阵雨"),
    81: ("🌧️", "强阵雨"),
    82: ("⛈️", "暴雨"),
    85: ("🌨️", "阵雪"),
    86: ("❄️", "强阵雪"),
    95: ("⛈️", "雷阵雨"),
    96: ("⛈️", "雷阵雨伴冰雹"),
    99: ("⛈️", "强雷雨伴冰雹"),
}

_WIND = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]
_WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


class WeatherError(RuntimeError):
    """请求或解析失败，消息直接给用户看。"""


# ---------------- 纯函数 ----------------
def describe(code: Any) -> tuple[str, str]:
    try:
        return WMO.get(int(code), ("⛅", "未知天气"))
    except (TypeError, ValueError):
        return ("⛅", "未知天气")


def wind_dir(deg: Any) -> str:
    try:
        value = float(deg) % 360
    except (TypeError, ValueError):
        return "--"
    return _WIND[int((value + 22.5) // 45) % 8]


def uv_level(value: Any) -> str:
    try:
        uv = float(value)
    except (TypeError, ValueError):
        return "--"
    if uv < 3:
        return "低"
    if uv < 6:
        return "中等"
    if uv < 8:
        return "高"
    if uv < 11:
        return "很高"
    return "极高"


def _clock(value: Any) -> str:
    text = str(value or "")
    return text[11:16] if "T" in text else "--:--"


def _at(seq: Any, index: int, default: Any = None) -> Any:
    try:
        item = seq[index]
    except (IndexError, KeyError, TypeError):
        return default
    return default if item is None else item


# ---------------- 数据结构 ----------------
@dataclass(frozen=True)
class Place:
    name: str
    region: str
    country: str
    lat: float
    lon: float

    @property
    def title(self) -> str:
        bits = [self.name]
        if self.region and self.region != self.name:
            bits.append(self.region)
        if self.country and self.country not in bits:
            bits.append(self.country)
        return " · ".join(bits)


@dataclass
class Current:
    temp: float
    feels: float
    humidity: int
    wind: float
    gust: float
    wind_deg: float
    cloud: int
    pressure: float
    precip: float
    visibility_km: float
    uv: float
    code: int
    icon: str
    desc: str

    @property
    def wind_text(self) -> str:
        return f"{self.wind:.0f} km/h {wind_dir(self.wind_deg)}"


@dataclass
class HourPoint:
    label: str
    temp: float
    pop: int
    icon: str
    code: int


@dataclass
class DayPoint:
    label: str
    date: str
    icon: str
    desc: str
    tmax: float
    tmin: float
    code: int


@dataclass
class Weather:
    city: str
    lat: float
    lon: float
    timezone: str
    current: Current
    hours: list[HourPoint] = field(default_factory=list)
    days: list[DayPoint] = field(default_factory=list)
    sunrise: str = ""
    sunset: str = ""
    fetched_at: float = 0.0
    stale: bool = False
    error: str = ""

    @property
    def fetched_text(self) -> str:
        if not self.fetched_at:
            return "--:--"
        return datetime.fromtimestamp(self.fetched_at).strftime("%H:%M")

    @property
    def range_text(self) -> str:
        if not self.days:
            return "--"
        day = self.days[0]
        return f"{day.tmax:.0f}° / {day.tmin:.0f}°"


# ---------------- 网络 ----------------
def _get_json(url: str, timeout: int = TIMEOUT) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except Exception as exc:  # URLError / 超时 / DNS 都在这里
        raise WeatherError(f"网络请求失败：{type(exc).__name__}: {exc}") from exc
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise WeatherError("返回内容不是合法 JSON") from exc
    if not isinstance(data, dict):
        raise WeatherError("返回结构异常")
    return data


def forecast_url(lat: float, lon: float) -> str:
    params = [
        f"latitude={lat:.4f}",
        f"longitude={lon:.4f}",
        "timezone=auto",
        "current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,"
        "wind_speed_10m,wind_gusts_10m,wind_direction_10m,cloud_cover,surface_pressure,"
        "precipitation,visibility,uv_index",
        "hourly=temperature_2m,precipitation_probability,weather_code",
        "daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset",
    ]
    return f"{FORECAST_URL}?{'&'.join(params)}"


def geocode(name: str, *, count: int = 5, lang: str = "zh", timeout: int = TIMEOUT) -> list[Place]:
    query = urllib.parse.urlencode(
        {"name": name.strip(), "count": count, "language": lang, "format": "json"}
    )
    data = _get_json(f"{GEOCODE_URL}?{query}", timeout)
    places: list[Place] = []
    for item in data.get("results") or []:
        try:
            places.append(Place(
                name=str(item.get("name") or name),
                region=str(item.get("admin1") or ""),
                country=str(item.get("country") or ""),
                lat=float(item["latitude"]),
                lon=float(item["longitude"]),
            ))
        except (KeyError, TypeError, ValueError):
            continue
    return places


def locate_by_ip(timeout: int = TIMEOUT) -> Place | None:
    """按出口 IP 猜城市；失败返回 None，不抛异常。"""
    try:
        data = _get_json(f"{REVERSE_URL}?localityLanguage=zh", timeout)
    except WeatherError:
        return None
    city = str(data.get("city") or data.get("locality") or "").strip()
    try:
        lat = float(data["latitude"])
        lon = float(data["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    if not city:
        return None
    return Place(city, str(data.get("principalSubdivision") or ""), str(data.get("countryName") or ""), lat, lon)


def parse_forecast(payload: dict[str, Any], city: str, lat: float, lon: float) -> Weather:
    cur = payload.get("current") or {}
    if not cur:
        raise WeatherError("返回缺少 current 字段")
    try:
        code = int(cur.get("weather_code") or 0)
    except (TypeError, ValueError):
        code = 0
    icon, desc = describe(code)

    def num(value: Any, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    current = Current(
        temp=num(cur.get("temperature_2m")),
        feels=num(cur.get("apparent_temperature"), num(cur.get("temperature_2m"))),
        humidity=int(num(cur.get("relative_humidity_2m"))),
        wind=num(cur.get("wind_speed_10m")),
        gust=num(cur.get("wind_gusts_10m")),
        wind_deg=num(cur.get("wind_direction_10m")),
        cloud=int(num(cur.get("cloud_cover"))),
        pressure=num(cur.get("surface_pressure")),
        precip=num(cur.get("precipitation")),
        visibility_km=num(cur.get("visibility")) / 1000.0,
        uv=num(cur.get("uv_index")),
        code=code,
        icon=icon,
        desc=desc,
    )

    hourly = payload.get("hourly") or {}
    times = [str(t) for t in hourly.get("time") or []]
    cur_time = str(cur.get("time") or "")
    start = 0
    for index, stamp in enumerate(times):
        if stamp >= cur_time:
            start = index
            break
    hours: list[HourPoint] = []
    temps = hourly.get("temperature_2m") or []
    pops = hourly.get("precipitation_probability") or []
    codes = hourly.get("weather_code") or []
    for index in range(start, min(len(times), start + 24)):
        hcode = int(_at(codes, index, 0) or 0)
        hicon, _ = describe(hcode)
        hours.append(HourPoint(
            label=times[index][11:16],
            temp=num(_at(temps, index)),
            pop=int(num(_at(pops, index))),
            icon=hicon,
            code=hcode,
        ))

    daily = payload.get("daily") or {}
    dates = [str(d) for d in daily.get("time") or []]
    dcode_list = daily.get("weather_code") or []
    tmax_list = daily.get("temperature_2m_max") or []
    tmin_list = daily.get("temperature_2m_min") or []
    days: list[DayPoint] = []
    for index, date in enumerate(dates[:7]):
        dcode = int(_at(dcode_list, index, 0) or 0)
        dicon, ddesc = describe(dcode)
        if index == 0:
            label = "今天"
        elif index == 1:
            label = "明天"
        else:
            try:
                label = _WEEK[datetime.strptime(date, "%Y-%m-%d").weekday()]
            except ValueError:
                label = date[5:]
        days.append(DayPoint(
            label=label,
            date=date,
            icon=dicon,
            desc=ddesc,
            tmax=num(_at(tmax_list, index)),
            tmin=num(_at(tmin_list, index)),
            code=dcode,
        ))

    return Weather(
        city=city,
        lat=lat,
        lon=lon,
        timezone=str(payload.get("timezone") or ""),
        current=current,
        hours=hours,
        days=days,
        sunrise=_clock(_at(daily.get("sunrise") or [], 0)),
        sunset=_clock(_at(daily.get("sunset") or [], 0)),
        fetched_at=time.time(),
    )


# ---------------- 服务 ----------------
class WeatherService:
    """保存城市，做 10 分钟内存缓存，失败时回退到上一次数据。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else (library_data_dir() / "weather.json")
        self._state: dict[str, Any] = {}
        self._weather: Weather | None = None
        self._at = 0.0
        self._load()

    # ---- 配置 ----
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if isinstance(data, dict):
            self._state = data

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass  # 配置落盘失败不影响本次使用

    @property
    def city(self) -> str:
        return str(self._state.get("city") or DEFAULT_CITY)

    @property
    def point(self) -> tuple[float, float]:
        try:
            return float(self._state["lat"]), float(self._state["lon"])
        except (KeyError, TypeError, ValueError):
            return DEFAULT_LAT, DEFAULT_LON

    @property
    def last(self) -> Weather | None:
        return self._weather

    def set_city(self, city: str, lat: float | None = None, lon: float | None = None) -> None:
        self._state["city"] = (city or "").strip() or DEFAULT_CITY
        if lat is not None and lon is not None:
            self._state["lat"] = float(lat)
            self._state["lon"] = float(lon)
        self._save()
        self._at = 0.0

    # ---- 取数 ----
    def load(
        self,
        *,
        refresh: bool = False,
        city: str | None = None,
        timeout: int = TIMEOUT,
    ) -> Weather:
        if city:
            place = (geocode(city, count=1, timeout=timeout) or [None])[0]
            if place is None:
                raise WeatherError(f"没有找到城市「{city}」")
            self.set_city(place.name, place.lat, place.lon)
        if not refresh and self._weather is not None and time.monotonic() - self._at < CACHE_TTL:
            return self._weather
        name = self.city
        lat, lon = self.point
        try:
            payload = _get_json(forecast_url(lat, lon), timeout)
            weather = parse_forecast(payload, name, lat, lon)
        except WeatherError as exc:
            if self._weather is not None:
                self._weather.stale = True
                self._weather.error = str(exc)
                return self._weather
            raise
        self._weather = weather
        self._at = time.monotonic()
        return weather
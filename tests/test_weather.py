from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import weather as W


def _payload() -> dict:
    times = [f"2026-12-15T{h:02d}:00" for h in range(24)] + [
        f"2026-12-16T{h:02d}:00" for h in range(24)
    ]
    temps = [float(10 - (h % 12)) for h in range(len(times))]
    pops = [(h * 3) % 100 for h in range(len(times))]
    codes = [0 if h % 3 else 61 for h in range(len(times))]
    dates = [f"2026-12-{15 + i:02d}" for i in range(7)]
    return {
        "timezone": "Asia/Shanghai",
        "current": {
            "time": "2026-12-15T13:00",
            "temperature_2m": -3.4,
            "relative_humidity_2m": 29,
            "apparent_temperature": -7.1,
            "weather_code": 2,
            "wind_speed_10m": 9.4,
            "wind_gusts_10m": 17.0,
            "wind_direction_10m": 315,
            "cloud_cover": 40,
            "surface_pressure": 1012.0,
            "precipitation": 0.0,
            "visibility": 24000.0,
            "uv_index": 1.6,
        },
        "hourly": {
            "time": times,
            "temperature_2m": temps,
            "precipitation_probability": pops,
            "weather_code": codes,
        },
        "daily": {
            "time": dates,
            "weather_code": [2, 61, 3, 0, 71, 95, 1],
            "temperature_2m_max": [3, 4, 5, 6, 7, 8, 9],
            "temperature_2m_min": [-6, -5, -4, -3, -2, -1, 0],
            "sunrise": [f"{d}T07:28" for d in dates],
            "sunset": [f"{d}T16:52" for d in dates],
        },
    }


class DescribeTests(unittest.TestCase):
    def test_known_codes(self):
        self.assertEqual(W.describe(0), ("☀️", "晴"))
        self.assertEqual(W.describe(61)[1], "小雨")
        self.assertEqual(W.describe(95)[1], "雷阵雨")

    def test_unknown_code_falls_back(self):
        self.assertEqual(W.describe(999), ("⛅", "未知天气"))
        self.assertEqual(W.describe(None), ("⛅", "未知天气"))

    def test_wind_dir(self):
        self.assertEqual(W.wind_dir(0), "北")
        self.assertEqual(W.wind_dir(45), "东北")
        self.assertEqual(W.wind_dir(90), "东")
        self.assertEqual(W.wind_dir(180), "南")
        self.assertEqual(W.wind_dir(270), "西")
        self.assertEqual(W.wind_dir(350), "北")
        self.assertEqual(W.wind_dir(None), "--")

    def test_uv_level(self):
        self.assertEqual(W.uv_level(0), "低")
        self.assertEqual(W.uv_level(4), "中等")
        self.assertEqual(W.uv_level(7), "高")
        self.assertEqual(W.uv_level(9), "很高")
        self.assertEqual(W.uv_level(12), "极高")
        self.assertEqual(W.uv_level("x"), "--")


class ParseTests(unittest.TestCase):
    def test_current_and_range(self):
        w = W.parse_forecast(_payload(), "北京", 39.9, 116.4)
        self.assertEqual(w.city, "北京")
        self.assertAlmostEqual(w.current.temp, -3.4)
        self.assertEqual(w.current.humidity, 29)
        self.assertEqual(w.current.icon, "⛅")
        self.assertEqual(w.current.desc, "多云")
        self.assertAlmostEqual(w.current.visibility_km, 24.0)
        self.assertEqual(w.range_text, "3° / -6°")
        self.assertEqual(w.sunrise, "07:28")
        self.assertEqual(w.sunset, "16:52")
        self.assertEqual(w.current.wind_text, "9 km/h 西北")

    def test_hours_start_at_current_hour(self):
        w = W.parse_forecast(_payload(), "北京", 39.9, 116.4)
        self.assertEqual(len(w.hours), 24)
        self.assertEqual(w.hours[0].label, "13:00")
        self.assertEqual(w.hours[-1].label, "12:00")

    def test_day_labels(self):
        w = W.parse_forecast(_payload(), "北京", 39.9, 116.4)
        self.assertEqual(len(w.days), 7)
        self.assertEqual([d.label for d in w.days[:3]], ["今天", "明天", "周四"])
        self.assertEqual(w.days[0].desc, "多云")

    def test_missing_current_raises(self):
        with self.assertRaises(W.WeatherError):
            W.parse_forecast({"hourly": {}}, "北京", 0, 0)

    def test_partial_payload_does_not_crash(self):
        payload = {"current": {"temperature_2m": 5}}
        w = W.parse_forecast(payload, "北京", 0, 0)
        self.assertAlmostEqual(w.current.temp, 5.0)
        self.assertEqual(w.hours, [])
        self.assertEqual(w.days, [])


class ServiceTests(unittest.TestCase):
    def test_cache_and_stale_fallback(self):
        calls: list[str] = []
        payload = _payload()

        def fake(url, timeout=15):
            calls.append(url)
            if len(calls) == 3:
                raise W.WeatherError("boom")
            return payload

        original = W._get_json
        W._get_json = fake
        try:
            with tempfile.TemporaryDirectory() as tmp:
                svc = W.WeatherService(Path(tmp) / "weather.json")
                svc.set_city("北京", 39.9, 116.4)
                first = svc.load()
                self.assertFalse(first.stale)
                svc.load()                      # 命中 10 分钟缓存，不再请求
                self.assertEqual(len(calls), 1)
                svc.load(refresh=True)          # 主动刷新，第二次请求
                self.assertEqual(len(calls), 2)
                stale = svc.load(refresh=True)  # 第三次失败，回退旧数据
                self.assertEqual(len(calls), 3)
                self.assertTrue(stale.stale)
                self.assertIn("boom", stale.error)
                self.assertAlmostEqual(stale.current.temp, -3.4)
        finally:
            W._get_json = original

    def test_city_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weather.json"
            svc = W.WeatherService(path)
            svc.set_city("上海", 31.22, 121.46)
            again = W.WeatherService(path)
            self.assertEqual(again.city, "上海")
            self.assertAlmostEqual(again.point[0], 31.22)

    def test_unknown_city_raises(self):
        original = W._get_json
        W._get_json = lambda url, timeout=15: {"results": []}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                svc = W.WeatherService(Path(tmp) / "weather.json")
                with self.assertRaises(W.WeatherError):
                    svc.load(city="不存在的地方")
        finally:
            W._get_json = original


if __name__ == "__main__":
    unittest.main()
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


PROXY_TEST_URLS = {
    "baidu": "https://www.baidu.com/",
    "google": "https://www.google.com/generate_204",
    "bing": "https://cn.bing.com/",
    "toutiao": "https://so.toutiao.com/",
}

_GEO_URL = (
    "http://ip-api.com/json/"
    "?fields=status,country,countryCode,regionName,city,timezone,query"
)
_TZ_RE = re.compile(r"^(?:UTC|[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+)+)$")
_GEO_CACHE: dict[str, tuple[float, dict]] = {}
_GEO_CACHE_TTL = 600.0


def normalize_proxy(raw: str) -> str:
    """校验代理地址，统一成 http://host:port 形式。"""
    value = (raw or "").strip()
    if not value:
        raise ValueError("代理地址为空")
    if "://" not in value:
        value = "http://" + value
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("只支持 HTTP / HTTPS 代理，例如 http://127.0.0.1:7890")
    if not parts.hostname:
        raise ValueError("代理缺少主机地址")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("代理端口无效") from exc
    if port is None:
        port = 443 if parts.scheme.lower() == "https" else 80
    return f"{parts.scheme.lower()}://{parts.hostname}:{port}"


def test_proxy(raw: str, engine: str = "google", timeout: int = 10) -> tuple[int, float]:
    """通过代理访问对应引擎，返回 (HTTP 状态码, 耗时秒)。"""
    proxy = normalize_proxy(raw)
    if not proxy:
        raise ValueError("代理地址为空")
    url = PROXY_TEST_URLS.get(engine, PROXY_TEST_URLS["google"])
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "IndexChecker/3.0 proxy-check"},
    )
    started = time.perf_counter()
    try:
        with opener.open(request, timeout=timeout) as response:
            code = int(response.getcode() or 0)
    except urllib.error.HTTPError as exc:
        code = int(exc.code or 0)
    except Exception as exc:
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    elapsed = time.perf_counter() - started
    if code >= 500:
        raise RuntimeError(f"代理返回 HTTP {code}")
    return code, elapsed


def _valid_timezone(value: str) -> bool:
    return bool(value and len(value) <= 64 and _TZ_RE.fullmatch(value))


def lookup_exit_location(raw: str, timeout: float = 3.0,
                         cache_ttl: float = _GEO_CACHE_TTL) -> dict:
    """经代理查询出口 IP 的国家/城市/时区；失败返回空 dict。

    同一次运行内按代理地址缓存 10 分钟，避免会话重启时重复请求；
    查询失败也短暂缓存，防止代理拦截 ip-api 时每次启动都白等。
    """
    try:
        proxy = normalize_proxy(raw)
    except ValueError:
        return {}
    now = time.monotonic()
    cached = _GEO_CACHE.get(proxy)
    if cached and cache_ttl > 0:
        age = now - cached[0]
        if age < (cache_ttl if cached[1] else min(cache_ttl, 60.0)):
            return dict(cached[1])

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    request = urllib.request.Request(
        _GEO_URL,
        headers={"User-Agent": "IndexChecker/3.0 geo-check"},
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        _GEO_CACHE[proxy] = (now, {})
        return {}
    if not isinstance(payload, dict) or payload.get("status") != "success":
        _GEO_CACHE[proxy] = (now, {})
        return {}
    tz = str(payload.get("timezone") or "").strip()
    if not _valid_timezone(tz):
        _GEO_CACHE[proxy] = (now, {})
        return {}
    location = {
        "ip": str(payload.get("query") or ""),
        "country": str(payload.get("country") or ""),
        "country_code": str(payload.get("countryCode") or ""),
        "region": str(payload.get("regionName") or ""),
        "city": str(payload.get("city") or ""),
        "timezone": tz,
    }
    _GEO_CACHE[proxy] = (now, location)
    return dict(location)

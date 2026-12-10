from __future__ import annotations

import gzip
import ssl
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field

from .options import CrawlOptions

THROTTLE_CODES = (429, 503)


@dataclass
class FetchResult:
    url: str
    final_url: str = ""
    status: int = 0
    content_type: str = ""
    charset: str = ""
    body: bytes = b""
    elapsed_ms: int = 0
    error: str = ""
    throttled: int = 0             # 被 429/503 挡下后重试的次数
    redirects: list[tuple[int, str]] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def is_html(self) -> bool:
        ct = self.content_type.lower()
        return "html" in ct or (not ct and self.body[:200].lstrip().startswith(b"<"))


class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        self.chain: list[tuple[int, str]] = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        self.chain.append((int(code), str(newurl)))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _decompress(raw: bytes, encoding: str) -> bytes:
    enc = (encoding or "").lower()
    try:
        if "gzip" in enc:
            return gzip.decompress(raw)
        if "deflate" in enc:
            try:
                return zlib.decompress(raw)
            except zlib.error:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        return raw
    return raw


def _build_opener(options: CrawlOptions, recorder: _RedirectRecorder):
    handlers: list = [recorder]
    if options.proxy:
        handlers.append(urllib.request.ProxyHandler(
            {"http": options.proxy, "https": options.proxy}))
    if options.insecure:
        ctx = ssl._create_unverified_context()
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def _retry_after(headers: dict[str, str]) -> float:
    raw = (headers.get("retry-after") or "").strip()
    if not raw:
        return 0.0
    try:
        return max(0.0, min(float(raw), 60.0))
    except ValueError:
        pass
    try:                            # HTTP 日期格式
        from email.utils import parsedate_to_datetime
        from datetime import datetime

        when = parsedate_to_datetime(raw)
        return max(0.0, min((when - datetime.now(when.tzinfo)).total_seconds(), 60.0))
    except Exception:
        return 0.0


def _fetch_once(url: str, options: CrawlOptions) -> FetchResult:
    result = FetchResult(url=url)
    recorder = _RedirectRecorder()
    opener = _build_opener(options, recorder)
    req = urllib.request.Request(url, headers=options.merged_headers())
    started = time.perf_counter()
    resp = None
    try:
        resp = opener.open(req, timeout=options.timeout)
        result.status = int(resp.status)
        result.final_url = resp.geturl()
        result.headers = {k.lower(): v for k, v in resp.headers.items()}
        result.content_type = resp.headers.get("Content-Type", "")
        result.charset = resp.headers.get_content_charset() or ""
        raw = resp.read(options.max_bytes)
        result.body = _decompress(raw, resp.headers.get("Content-Encoding", ""))
    except urllib.error.HTTPError as exc:
        result.status = int(exc.code)
        result.final_url = exc.geturl() or url
        result.headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        result.content_type = (exc.headers or {}).get("Content-Type", "")
        try:
            raw = exc.read(options.max_bytes)
            result.body = _decompress(raw, (exc.headers or {}).get("Content-Encoding", ""))
        except Exception:
            pass
        result.error = f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        result.error = f"连接失败：{getattr(exc, 'reason', exc)}"
    except Exception as exc:  # SSL、超时、编码等
        result.error = f"{type(exc).__name__}：{exc}"
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        result.redirects = list(recorder.chain)
        if not result.final_url:
            result.final_url = url
    return result


def fetch(url: str, options: CrawlOptions) -> FetchResult:
    """抓一个 URL。429/503 自动退避重试；不抛异常，失败都落在 result.error。"""
    retries = max(0, int(options.throttle_retries))
    result = _fetch_once(url, options)
    attempt = 0
    while result.status in THROTTLE_CODES and attempt < retries:
        attempt += 1
        wait = _retry_after(result.headers) or min(30.0, float(2 ** attempt))
        time.sleep(wait)
        result = _fetch_once(url, options)
        result.throttled += attempt
    return result

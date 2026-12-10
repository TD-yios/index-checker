"""图片体积探测（对齐 SF SpiderFilterWatermarkConfig.imageMaxSizeKiloBytes=100）。

只发 HEAD，拿不到 Content-Length 时用 Range: bytes=0-0 兜底，不下载整张图。
"""
from __future__ import annotations

from urllib import request as urlrequest

from .fetcher import _build_opener, _RedirectRecorder
from .options import CrawlOptions


def image_size(url: str, options: CrawlOptions) -> int:
    """返回图片字节数，失败返回 0。"""
    opener = _build_opener(options, _RedirectRecorder())
    headers = dict(options.merged_headers())
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = urlrequest.Request(url, headers={**headers, **extra}, method=method)
            with opener.open(req, timeout=min(options.timeout, 15)) as resp:
                length = resp.headers.get("Content-Length")
                if length and length.isdigit():
                    return int(length)
                crange = resp.headers.get("Content-Range")
                if crange and "/" in crange:
                    tail = crange.rsplit("/", 1)[-1]
                    if tail.isdigit():
                        return int(tail)
        except Exception:
            continue
    return 0

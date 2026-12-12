"""URL 规范化与去重：提交前把同一页面的不同写法收敛成一条。"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_PREFIXES = ("utm_", "gclid", "fbclid", "msclkid", "yclid", "spm_")


def normalize_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValueError("URL 为空")
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("只支持 http / https 网址")
    host = (parts.hostname or "").strip(".").lower()
    if not host:
        raise ValueError("URL 缺少域名")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise ValueError("不能提交本机或内网地址")
    if "." not in host and ":" not in host:
        raise ValueError("域名不完整")
    port = parts.port
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parts.path or "/"
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not any(k.lower().startswith(prefix) for prefix in _TRACKING_PREFIXES)
    ]
    return urlunsplit((scheme, netloc, path, urlencode(query, doseq=True), ""))


def url_host(raw: str) -> str:
    return (urlsplit(normalize_url(raw)).hostname or "").lower()


def site_host(site: str) -> str:
    value = (site or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    try:
        return (urlsplit(value).hostname or "").strip(".").lower()
    except Exception:
        return ""


def same_site(url: str, site: str) -> bool:
    host = url_host(url)
    root = site_host(site)
    if not host or not root:
        return False
    return host == root or host.endswith("." + root)


def dedupe_urls(urls: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """返回 (可提交 URL, 被跳过的 (原值, 原因))。"""
    good: list[str] = []
    skipped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in urls:
        try:
            url = normalize_url(raw)
        except Exception as exc:
            skipped.append((str(raw), str(exc)))
            continue
        if url in seen:
            continue
        seen.add(url)
        good.append(url)
    return good, skipped

"""提交通道的 HTTP 会话、代理与出口 IP 校验。"""

from __future__ import annotations

import ipaddress
import json
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests

IP_ECHO_URLS = (
    "https://api.ipify.org?format=json",
    "https://ifconfig.me/ip",
    "https://icanhazip.com",
)


class ProxyError(RuntimeError):
    pass


class EgressMismatch(ProxyError):
    pass


def _auth_part(username: str, password: str) -> str:
    if not username:
        return ""
    return f"{quote(username, safe='')}:{quote(password, safe='')}@"


def proxy_url_for(account: dict[str, Any]) -> str:
    raw = str(account.get("proxy_url") or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https", "socks5", "socks5h"):
        raise ProxyError("代理只支持 HTTP / HTTPS / SOCKS5")
    if not parts.hostname:
        raise ProxyError("代理缺少主机地址")
    try:
        port = parts.port
    except ValueError as exc:
        raise ProxyError("代理端口无效") from exc
    if port is None:
        port = 1080 if scheme.startswith("socks") else 80
    username = str(account.get("proxy_username") or "") or unquote(parts.username or "")
    password = str(account.get("proxy_password") or "") or unquote(parts.password or "")
    auth = _auth_part(username, password)
    return f"{scheme}://{auth}{parts.hostname}:{port}"


def egress_key(account: dict[str, Any]) -> tuple[str, ...]:
    """账号出口指纹：用于检查多个 CK 是否共用同一出口。"""
    expected = str(account.get("expected_ip") or "").strip()
    raw = str(account.get("proxy_url") or "").strip()
    if not raw:
        return ("direct", expected)
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    port = parts.port or (1080 if parts.scheme.startswith("socks") else 80)
    return (parts.scheme.lower(), (parts.hostname or "").lower(), str(port), expected)


def proxy_label(account: dict[str, Any]) -> str:
    try:
        value = proxy_url_for(account)
    except Exception:
        return "代理配置错误"
    if not value:
        return "直连"
    parts = urlsplit(value)
    if parts.username:
        return f"{parts.scheme}://{parts.hostname}:{parts.port}（账密）"
    return f"{parts.scheme}://{parts.hostname}:{parts.port}"


def build_session(account: dict[str, Any], timeout: int = 20) -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
    })
    proxy = proxy_url_for(account)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
    session.request_timeout = timeout  # type: ignore[attr-defined]
    return session


def _extract_ip(text: str) -> str:
    value = (text or "").strip()
    if not value:
        return ""
    try:
        data = json.loads(value)
        if isinstance(data, dict):
            value = str(data.get("ip") or data.get("origin") or "").split(",")[0].strip()
    except Exception:
        pass
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ""


def probe_ip(session: requests.Session, timeout: int = 10) -> str:
    errors: list[str] = []
    for url in IP_ECHO_URLS:
        try:
            response = session.get(url, timeout=timeout)
            if response.status_code >= 400:
                errors.append(f"{url} HTTP {response.status_code}")
                continue
            ip = _extract_ip(response.text)
            if ip:
                return ip
            errors.append(f"{url} 返回无法识别")
        except Exception as exc:
            errors.append(f"{url} {type(exc).__name__}: {exc}")
    raise ProxyError("无法检测出口 IP：" + "；".join(errors[-2:]))


def verify_egress(account: dict[str, Any], session: requests.Session | None = None) -> str:
    expected = str(account.get("expected_ip") or "").strip()
    proxy = str(account.get("proxy_url") or "").strip()
    if expected and not proxy:
        raise EgressMismatch("已填写期望 IP，但没有绑定代理")
    if not proxy:
        return ""
    session = session or build_session(account)
    actual = probe_ip(session)
    if expected and actual != expected:
        raise EgressMismatch(f"出口 IP 不一致：期望 {expected}，实际 {actual}")
    return actual

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit, urljoin


def absolute(raw: str, base: str = "") -> str:
    """把相对地址补成绝对地址，非法/非 http(s) 返回空串。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith(("javascript:", "mailto:", "tel:", "data:", "#")):
        return ""
    if base:
        s = urljoin(base, s)
    s = s.strip()
    parts = urlsplit(s)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return s


def normalize(url: str) -> str:
    """统一大小写、去默认端口、去片段，保留路径与查询串。"""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = parts.netloc.lower()
    if scheme == "http" and host.endswith(":80"):
        host = host[:-3]
    elif scheme == "https" and host.endswith(":443"):
        host = host[:-4]
    path = parts.path or "/"
    return urlunsplit((scheme, host, path, parts.query, ""))


def key(url: str) -> str:
    """去重键：规范化后再忽略末尾斜杠差异（目录页与首页不重复计）。"""
    u = normalize(url)
    parts = urlsplit(u)
    path = parts.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path or "/", parts.query, ""))


def host_of(url: str) -> str:
    return urlsplit(url).netloc.lower().split(":")[0]


def bare_host(host: str) -> str:
    host = (host or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def is_internal(url: str, root_host: str, include_subdomains: bool = False) -> bool:
    host = host_of(url)
    root = bare_host(root_host)
    if not host:
        return False
    if bare_host(host) == root:
        return True
    return include_subdomains and host.endswith("." + root)


def start_url(raw: str) -> str:
    """用户输入的域名补全成起始地址。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    return normalize(s)


def depth_hint(url: str) -> int:
    """按路径段粗估层级，用于「目录过深」类规则。"""
    path = urlsplit(url).path.strip("/")
    return len([p for p in path.split("/") if p]) if path else 0

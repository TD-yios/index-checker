"""百度 CK 导入：兼容浏览器复制、Cookie 编辑器 JSON、cURL 和 Netscape cookies.txt。"""

from __future__ import annotations

import json
import re
from typing import Any

_ATTRIBUTE_NAMES = {
    "path", "domain", "expires", "max-age", "samesite", "secure", "httponly",
    "priority", "partitioned",
}


def _is_baidu(domain: str) -> bool:
    value = (domain or "").strip().lower()
    return not value or "baidu.com" in value


def _pairs_from_items(items: list[Any]) -> list[str]:
    pairs: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or name.lower() in _ATTRIBUTE_NAMES:
            continue
        if not _is_baidu(str(item.get("domain") or "")):
            continue
        value = str(item.get("value") or "")
        if name in seen:
            continue
        seen.add(name)
        pairs.append(f"{name}={value}")
    return pairs


def _from_json(data: Any) -> str:
    if isinstance(data, list):
        return "; ".join(_pairs_from_items(data))
    if isinstance(data, dict):
        if isinstance(data.get("cookies"), list):
            return "; ".join(_pairs_from_items(data["cookies"]))
        if "name" in data and "value" in data:
            return "; ".join(_pairs_from_items([data]))
        pairs = []
        for name, value in data.items():
            if str(name).lower() in _ATTRIBUTE_NAMES:
                continue
            if isinstance(value, (str, int, float, bool)):
                pairs.append(f"{name}={value}")
        return "; ".join(pairs)
    return ""


def _from_netscape(lines: list[str]) -> str:
    pairs: list[str] = []
    seen: set[str] = set()
    for line in lines:
        cols = line.split("\t")
        if len(cols) < 7:
            continue
        domain, _flag, _path, _secure, _expiry, name, value = cols[:7]
        if not _is_baidu(domain) or not name or name in seen:
            continue
        seen.add(name)
        pairs.append(f"{name}={value}")
    return "; ".join(pairs)


def parse_cookie_text(text: str) -> str:
    """把多种常见 CK 导出格式收敛成单行 Cookie 头。"""
    raw = (text or "").strip().lstrip("\ufeff")
    if not raw:
        return ""

    if raw[:1] in "[{":
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = None
        if parsed is not None:
            return _from_json(parsed)

    lines = [line for line in raw.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if lines and all(len(line.split("\t")) >= 7 for line in lines):
        return _from_netscape(lines)

    if re.search(r"(?i)cookie\s*:", raw):
        chunks = re.findall(r"(?is)cookie\s*:\s*([^\'\"\r\n]+)", raw)
        if chunks:
            raw = "; ".join(chunks)
    raw = re.sub(r"(?is)^\s*cookie\s*:\s*", "", raw)

    pairs: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[;\n\r]+", raw):
        item = part.strip().strip("'\"")
        if "=" not in item:
            continue
        name, value = item.split("=", 1)
        name = name.strip()
        value = value.strip().strip("'\"")
        if not name or name.lower() in _ATTRIBUTE_NAMES or name in seen:
            continue
        seen.add(name)
        pairs.append(f"{name}={value}")
    return "; ".join(pairs)


def cookie_stats(cookie: str) -> dict[str, Any]:
    names = []
    for part in (cookie or "").split(";"):
        if "=" in part:
            names.append(part.split("=", 1)[0].strip())
    return {
        "count": len(names),
        "has_bduss": any(name.upper() == "BDUSS" for name in names),
        "names": names,
    }

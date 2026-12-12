"""批量导入百度 CK 账号：CSV / JSON / 竖线或 Tab 分隔文本。"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from .cookies import cookie_stats, parse_cookie_text
from .urls import site_host

FIELDS = (
    "site", "cookie", "label", "proxy_url", "proxy_username",
    "proxy_password", "expected_ip",
)

ALIASES = {
    "site": ("site", "站点", "域名", "网址", "website", "host"),
    "cookie": ("cookie", "ck", "凭证", "cookie头", "cookies", "credential"),
    "label": ("label", "备注", "账号备注", "名称", "name"),
    "proxy_url": ("proxy_url", "proxy", "代理", "代理地址"),
    "proxy_username": ("proxy_username", "代理账号", "代理用户名"),
    "proxy_password": ("proxy_password", "代理密码"),
    "expected_ip": ("expected_ip", "期望出口ip", "期望ip", "出口ip"),
}


def parse_accounts_text(text: str, filename: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """返回 (可导入账号, 错误说明)。所有账号固定为百度 CK 渠道。"""
    raw = (text or "").strip().lstrip("\ufeff")
    if not raw:
        return [], ["内容为空"]

    suffix = (filename or "").lower().rsplit(".", 1)[-1]
    if raw[:1] in "[{":
        return _from_json(raw)
    if suffix == "json":
        try:
            json.loads(raw)
        except Exception as exc:
            return [], [f"JSON 解析失败：{exc}"]
        return _from_json(raw)

    if suffix == "csv" or _looks_csv(raw):
        return _from_csv(raw)
    return _from_text(raw)


def _from_json(raw: str) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        data = json.loads(raw)
    except Exception as exc:
        return [], [f"JSON 解析失败：{exc}"]
    if isinstance(data, dict):
        rows = data.get("accounts") if isinstance(data.get("accounts"), list) else [data]
    elif isinstance(data, list):
        rows = data
    else:
        return [], ["JSON 顶层需要是数组，或包含 accounts 数组的对象"]

    drafts: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            errors.append(f"第 {index} 项：不是对象")
            continue
        draft, error = _draft(row, f"第 {index} 项", seen)
        if error:
            errors.append(error)
        else:
            drafts.append(draft)
    return drafts, errors


def _from_csv(raw: str) -> tuple[list[dict[str, Any]], list[str]]:
    drafts: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    reader = csv.DictReader(io.StringIO(raw))
    fields = [str(name or "") for name in (reader.fieldnames or [])]
    if fields and _has_field(fields, "site") and _has_field(fields, "cookie"):
        for line_no, row in enumerate(reader, start=2):
            draft, error = _draft(row, f"第 {line_no} 行", seen)
            if error:
                errors.append(error)
            else:
                drafts.append(draft)
        return drafts, errors

    for line_no, cols in enumerate(csv.reader(io.StringIO(raw)), start=1):
        if not cols or not any(str(col).strip() for col in cols):
            continue
        if line_no == 1 and _looks_header(cols):
            continue
        row = dict(zip(FIELDS, [str(col).strip() for col in cols]))
        draft, error = _draft(row, f"第 {line_no} 行", seen)
        if error:
            errors.append(error)
        else:
            drafts.append(draft)
    if not drafts and not errors:
        errors.append("CSV 需要表头 site,cookie，或按 site,cookie,label,proxy_url 顺序排列")
    return drafts, errors


def _from_text(raw: str) -> tuple[list[dict[str, Any]], list[str]]:
    drafts: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for line_no, line in enumerate(raw.splitlines(), start=1):
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if "|" in value:
            cols = [part.strip() for part in value.split("|")]
        elif "\t" in value:
            cols = [part.strip() for part in value.split("\t")]
        else:
            errors.append(f"第 {line_no} 行：请用 | 或 Tab 分隔站点和 Cookie")
            continue
        row = dict(zip(FIELDS, cols))
        draft, error = _draft(row, f"第 {line_no} 行", seen)
        if error:
            errors.append(error)
        else:
            drafts.append(draft)
    return drafts, errors


def _draft(row: dict[str, Any], where: str,
           seen: set[tuple[str, str]]) -> tuple[dict[str, Any] | None, str]:
    site_value = _pick(row, "site")
    if not site_value:
        return None, f"{where}：缺少站点"
    host = site_host(site_value)
    if not host:
        return None, f"{where}：站点无效（{site_value}）"

    cookie = parse_cookie_text(_pick(row, "cookie"))
    stats = cookie_stats(cookie)
    if not cookie:
        return None, f"{where}：没有识别到 Cookie"
    if not stats["has_bduss"]:
        return None, f"{where}：缺少 BDUSS"

    proxy_url = _pick(row, "proxy_url")
    expected_ip = _pick(row, "expected_ip")
    if expected_ip and not proxy_url:
        return None, f"{where}：填了期望出口 IP 但没有代理地址"

    label = _pick(row, "label") or f"百度CK-{host}"
    key = (host, cookie)
    if key in seen:
        return None, f"{where}：站点和 Cookie 与前面重复"
    seen.add(key)
    return {
        "engine": "baidu_ck",
        "label": label,
        "site": f"https://{host}",
        "credential": cookie,
        "extra": {},
        "proxy_url": proxy_url,
        "proxy_username": _pick(row, "proxy_username"),
        "proxy_password": _pick(row, "proxy_password"),
        "expected_ip": expected_ip,
    }, ""


def _pick(row: dict[str, Any], field: str) -> str:
    normalized = {
        str(key).strip().lower(): value
        for key, value in (row or {}).items()
        if key is not None
    }
    for key in ALIASES[field]:
        if key in normalized:
            value = normalized[key]
            return "" if value is None else str(value).strip()
    return ""


def _has_field(fields: list[str], field: str) -> bool:
    lowered = {str(name).strip().lower() for name in fields}
    return any(key in lowered for key in ALIASES[field])


def _looks_csv(raw: str) -> bool:
    first = next((line for line in raw.splitlines() if line.strip()), "")
    if "," not in first:
        return False
    lower = first.lower()
    return any(key in lower for key in (*ALIASES["site"], *ALIASES["cookie"]))


def _looks_header(cols: list[str]) -> bool:
    lowered = [str(col).strip().lower() for col in cols]
    return any(key in lowered for key in (*ALIASES["site"], *ALIASES["cookie"]))

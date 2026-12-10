"""自定义检索（对标 Custom Search）：在抓取结果里按正则找东西。

检索范围：URL、标题、描述、H1、canonical、以及自定义抽取出来的值。
返回命中的页面和命中的字段/片段，用于找"哪些页写了某个品牌词""哪些页还挂着旧域名"。
"""

from __future__ import annotations

import re
from typing import Any

from .store import AuditStore

FIELDS = ("url", "title", "meta_desc", "h1", "canonical")


def search(store: AuditStore, run_id: int, pattern: str, fields: tuple[str, ...] = FIELDS,
           limit: int = 500) -> list[dict[str, Any]]:
    try:
        rx = re.compile(pattern, re.I)
    except re.error as exc:
        raise ValueError(f"正则写法有误：{exc}") from exc

    extracts: dict[str, list[tuple[str, str]]] = {}
    for row in store.conn.execute(
            "SELECT url, name, value FROM audit_extract WHERE run_id=?", (run_id,)):
        extracts.setdefault(row["url"], []).append((row["name"], row["value"]))

    out: list[dict[str, Any]] = []
    for row in store.all_pages(run_id):
        hits: list[str] = []
        for field in fields:
            value = str(row.get(field) or "")
            if value and rx.search(value):
                hits.append(f"{field}：{_snippet(value, rx)}")
        for name, value in extracts.get(row["url"], []):
            if value and rx.search(value):
                hits.append(f"抽取[{name}]：{_snippet(value, rx)}")
        if hits:
            out.append({"url": row["url"], "status": row["status"], "depth": row["depth"],
                        "title": row["title"], "hits": "；".join(hits[:4])})
            if len(out) >= limit:
                break
    return out


def _snippet(value: str, rx: re.Pattern[str], width: int = 30) -> str:
    m = rx.search(value)
    if not m:
        return value[:60]
    start = max(0, m.start() - width)
    end = min(len(value), m.end() + width)
    text = value[start:end].replace("\n", " ")
    return ("…" if start > 0 else "") + text + ("…" if end < len(value) else "")

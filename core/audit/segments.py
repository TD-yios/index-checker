"""分段（Segments）：按 URL 正则把抓取结果分组，看每组规模与问题分布。

对标 Screaming Frog 的 Segments：规则由用户定义，可保存复用，可导出。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .store import AuditStore

HEAD_FILL = PatternFill("solid", fgColor="EA5A0B")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=11)
SEV_ORDER = {"高": 0, "中": 1, "低": 2}


DEFAULT_SEGMENTS: list[dict[str, str]] = [
    {"name": "首页", "regex": r"^https?://[^/]+/?$"},
    {"name": "产品 / 服务", "regex": r"/(product|products|service|services|item|goods|p)/"},
    {"name": "新闻 / 博客", "regex": r"/(news|blog|article|post|press)/"},
    {"name": "分类 / 列表", "regex": r"/(category|tag|list|page)/"},
    {"name": "帮助 / 支持", "regex": r"/(help|faq|support|guide)/"},
]


def coerce_segment_rules(raw: Iterable[dict[str, Any]] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in raw or []:
        name = str(item.get("name", "") or "").strip()
        expr = str(item.get("regex", "") or "").strip()
        if not name or not expr:
            continue
        try:
            re.compile(expr)
        except re.error:
            continue
        out.append({"name": name[:40], "regex": expr})
    return out


def _compile(rules: list[dict[str, str]]) -> list[tuple[str, re.Pattern]]:
    return [(r["name"], re.compile(r["regex"])) for r in rules]


def segment_rows(store: AuditStore, run_id: int,
                 rules: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """按规则分组统计；未命中任何规则的归到「未分组」。"""
    compiled = _compile(coerce_segment_rules(rules) or DEFAULT_SEGMENTS)
    stats: dict[str, dict[str, Any]] = {}
    for name, _ in compiled:
        stats[name] = {"name": name, "urls": 0, "indexable": 0, "errors": 0,
                       "issues": 0, "high": 0, "mid": 0, "low": 0}
    stats["未分组"] = {"name": "未分组", "urls": 0, "indexable": 0, "errors": 0,
                      "issues": 0, "high": 0, "mid": 0, "low": 0}

    severity = {
        r["url"]: r
        for r in store.conn.execute(
            "SELECT url, COUNT(*) AS n, "
            " SUM(CASE WHEN severity='高' THEN 1 ELSE 0 END) AS high, "
            " SUM(CASE WHEN severity='中' THEN 1 ELSE 0 END) AS mid, "
            " SUM(CASE WHEN severity='低' THEN 1 ELSE 0 END) AS low "
            "FROM audit_issues WHERE run_id=? GROUP BY url", (run_id,))
    }
    for page in store.conn.execute(
            "SELECT url, status, indexable FROM audit_pages WHERE run_id=?", (run_id,)):
        url = str(page["url"])
        name = next((n for n, pat in compiled if pat.search(url)), "未分组")
        row = stats[name]
        row["urls"] += 1
        row["indexable"] += int(page["indexable"] or 0)
        if int(page["status"] or 0) == 0 or int(page["status"] or 0) >= 400:
            row["errors"] += 1
        hit = severity.get(url)
        if hit:
            row["issues"] += int(hit["n"] or 0)
            row["high"] += int(hit["high"] or 0)
            row["mid"] += int(hit["mid"] or 0)
            row["low"] += int(hit["low"] or 0)
    rows = list(stats.values())
    rows.sort(key=lambda r: (r["name"] == "未分组", -r["urls"]))
    return rows


def segment_urls(store: AuditStore, run_id: int, name: str,
                 rules: list[dict[str, str]] | None = None, limit: int = 5000) -> list[str]:
    """取某个分段下的 URL 清单（用于明细）。"""
    compiled = _compile(coerce_segment_rules(rules) or DEFAULT_SEGMENTS)
    pat = next((p for n, p in compiled if n == name), None)
    if name != "未分组" and pat is None:
        return []
    out: list[str] = []
    for page in store.conn.execute(
            "SELECT url FROM audit_pages WHERE run_id=? ORDER BY rowid LIMIT ?", (run_id, limit)):
        url = str(page["url"])
        if name == "未分组":
            if not any(p.search(url) for _, p in compiled):
                out.append(url)
        elif pat is not None and pat.search(url):
            out.append(url)
    return out


def export_segments(store: AuditStore, run_id: int, path: str | Path,
                    rules: list[dict[str, str]] | None = None) -> Path:
    rules = coerce_segment_rules(rules) or DEFAULT_SEGMENTS
    rows = segment_rows(store, run_id, rules)
    wb = Workbook()
    ws = wb.active
    ws.title = "分段"
    ws.append(["分段", "规则（正则）", "URL 数", "可索引", "错误页", "问题数", "高", "中", "低"])
    rule_of = {r["name"]: r["regex"] for r in rules}
    for r in rows:
        ws.append([r["name"], rule_of.get(r["name"], ""), r["urls"], r["indexable"],
                   r["errors"], r["issues"], r["high"], r["mid"], r["low"]])
    widths = [18, 46, 9, 9, 9, 9, 7, 7, 7]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for cell in ws[1]:
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    detail = wb.create_sheet("分段明细")
    detail.append(["分段", "URL", "状态", "深度"])
    for r in rows:
        for url in segment_urls(store, run_id, r["name"], rules):
            info = store.conn.execute(
                "SELECT status, depth FROM audit_pages WHERE run_id=? AND url=?",
                (run_id, url)).fetchone()
            detail.append([r["name"], url, int(info["status"] or 0) if info else 0,
                           int(info["depth"] or 0) if info else 0])
    detail.column_dimensions["A"].width = 16
    detail.column_dimensions["B"].width = 80
    for cell in detail[1]:
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
    detail.freeze_panes = "A2"

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path

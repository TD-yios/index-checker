"""两次抓取对比（对标 Crawl Comparison）。

按 URL（规范化 key）比对同一站点的两次抓取，回答四个问题：
1. 新增了哪些页面、消失了哪些；
2. 状态码变化（含新增 4xx/5xx）；
3. 标题 / 描述变更；
4. 新出现的问题、修好的问题。
"""

from __future__ import annotations

from typing import Any

from .store import AuditStore


def _pages(store: AuditStore, run_id: int) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in store.all_pages(run_id)}


def _issues(store: AuditStore, run_id: int) -> dict[tuple[str, str], str]:
    rows = store.conn.execute(
        "SELECT url, kind, severity FROM audit_issues WHERE run_id=?", (run_id,)).fetchall()
    return {(r["url"], r["kind"]): r["severity"] for r in rows}


def compare(store: AuditStore, old_run: int, new_run: int) -> dict[str, Any]:
    old = _pages(store, old_run)
    new = _pages(store, new_run)
    old_issues = _issues(store, old_run)
    new_issues = _issues(store, new_run)

    added = [new[k] for k in new.keys() - old.keys()]
    removed = [old[k] for k in old.keys() - new.keys()]
    status_changed: list[dict[str, Any]] = []
    title_changed: list[dict[str, Any]] = []
    for key in old.keys() & new.keys():
        a, b = old[key], new[key]
        if int(a["status"] or 0) != int(b["status"] or 0):
            status_changed.append({"url": b["url"], "old": a["status"], "new": b["status"]})
        if (a["title"] or "") != (b["title"] or ""):
            title_changed.append({"url": b["url"], "old": a["title"] or "", "new": b["title"] or ""})

    new_problems = [{"url": u, "kind": k, "severity": s}
                    for (u, k), s in new_issues.items() if (u, k) not in old_issues]
    fixed = [{"url": u, "kind": k, "severity": s}
             for (u, k), s in old_issues.items() if (u, k) not in new_issues]

    return {
        "old_run": old_run,
        "new_run": new_run,
        "added": sorted(added, key=lambda r: r["url"]),
        "removed": sorted(removed, key=lambda r: r["url"]),
        "status_changed": sorted(status_changed, key=lambda r: r["url"]),
        "title_changed": sorted(title_changed, key=lambda r: r["url"]),
        "new_problems": sorted(new_problems, key=lambda r: (r["url"], r["kind"])),
        "fixed": sorted(fixed, key=lambda r: (r["url"], r["kind"])),
        "counts": {
            "added": len(added), "removed": len(removed),
            "status_changed": len(status_changed), "title_changed": len(title_changed),
            "new_problems": len(new_problems), "fixed": len(fixed),
        },
    }


def export_compare(store: AuditStore, old_run: int, new_run: int, path) -> Any:
    """把对比结果写成一页一类的 Excel。"""
    from pathlib import Path

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    from .report import HEAD_FILL, HEAD_FONT, SEV_FILL, _header

    result = compare(store, old_run, new_run)
    wb = Workbook()
    ws = wb.active
    ws.title = "对比概览"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "两次抓取对比"
    ws["A1"].font = Font(bold=True, size=15, color="1F2933")
    old = store.conn.execute("SELECT site, started_at FROM audit_runs WHERE id=?", (old_run,)).fetchone()
    new = store.conn.execute("SELECT site, started_at FROM audit_runs WHERE id=?", (new_run,)).fetchone()
    ws["A2"] = f"旧：{(old['started_at'] if old else '')}  ·  {result['counts']}"
    ws["A3"] = f"新：{(new['started_at'] if new else '')}"
    rows = [
        ("新增页面", "added"), ("消失页面", "removed"), ("状态码变化", "status_changed"),
        ("标题变化", "title_changed"), ("新出现问题", "new_problems"), ("已修复问题", "fixed"),
    ]
    ws["A5"], ws["B5"] = "类型", "数量"
    for c in ("A5", "B5"):
        ws[c].fill = HEAD_FILL
        ws[c].font = HEAD_FONT
    for i, (label, key) in enumerate(rows, start=6):
        ws.cell(row=i, column=1, value=label)
        ws.cell(row=i, column=2, value=result["counts"][key])
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 10

    ws2 = wb.create_sheet("新增与消失")
    _header(ws2, [("变化", 10), ("URL", 70), ("状态", 8), ("标题", 50)])
    for r in result["added"]:
        ws2.append(["新增", r["url"], r["status"], r["title"]])
    for r in result["removed"]:
        ws2.append(["消失", r["url"], r["status"], r["title"]])

    ws3 = wb.create_sheet("状态与标题")
    _header(ws3, [("类型", 12), ("URL", 66), ("旧值", 40), ("新值", 40)])
    for r in result["status_changed"]:
        ws3.append(["状态码", r["url"], r["old"], r["new"]])
    for r in result["title_changed"]:
        ws3.append(["标题", r["url"], r["old"], r["new"]])

    ws4 = wb.create_sheet("问题变化")
    _header(ws4, [("变化", 10), ("严重度", 9), ("问题类型", 24), ("URL", 66)])
    for r in result["new_problems"]:
        ws4.append(["新出现", r["severity"], r["kind"], r["url"]])
        fill = SEV_FILL.get(r["severity"])
        if fill:
            ws4.cell(row=ws4.max_row, column=2).fill = PatternFill("solid", fgColor=fill)
    for r in result["fixed"]:
        ws4.append(["已修复", r["severity"], r["kind"], r["url"]])

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return result

"""整站趋势：同一站点多次抓取的问题数、严重度分布与页面规模。

只读 audit_issues / audit_pages / audit_runs，不额外存表。
"""
from __future__ import annotations

from typing import Any

from .rules import SEV_HIGH, SEV_LOW, SEV_MID
from .store import AuditStore


def _recent(store: AuditStore, run_id: int, limit: int) -> list:
    """同一站点、不晚于当前这次抓取的最近 limit 次运行，按时间升序。"""
    row = store.conn.execute("SELECT site FROM audit_runs WHERE id=?", (run_id,)).fetchone()
    site = (row["site"] if row else "") or ""
    rows = store.conn.execute(
        "SELECT id, started_at FROM audit_runs WHERE site=? AND id<=? "
        "ORDER BY id DESC LIMIT ?", (site, run_id, limit)).fetchall()
    return list(reversed(rows))


def series(store: AuditStore, run_id: int, limit: int = 10) -> dict[str, Any]:
    """问题总数 + 三个严重度，逐次抓取。"""
    rows = _recent(store, run_id, limit)

    points = []
    for r in rows:
        sev = {x["severity"]: int(x["n"]) for x in store.conn.execute(
            "SELECT severity, COUNT(*) AS n FROM audit_issues WHERE run_id=? "
            "GROUP BY severity", (r["id"],))}
        pages = store.conn.execute(
            "SELECT COUNT(*) FROM audit_pages WHERE run_id=?", (r["id"],)).fetchone()[0]
        points.append({
            "run_id": int(r["id"]), "started_at": r["started_at"],
            "issues": sum(sev.values()),
            "high": sev.get(SEV_HIGH, 0), "mid": sev.get(SEV_MID, 0),
            "low": sev.get(SEV_LOW, 0), "pages": int(pages),
        })

    row = store.conn.execute("SELECT site FROM audit_runs WHERE id=?", (run_id,)).fetchone()
    site = (row["site"] if row else "") or ""
    first = points[0]["issues"] if points else 0
    last = points[-1]["issues"] if points else 0
    peak = max(points, key=lambda p: p["issues"]) if points else None
    best = min(points, key=lambda p: p["issues"]) if points else None
    return {
        "site": site,
        "points": points,
        "first": first,
        "last": last,
        "delta": last - first,
        "peak": peak,
        "best": best,
        "runs": len(points),
    }


def summary(payload: dict[str, Any]) -> str:
    """一行结论：最近 N 次、首末问题数、最少与最多的一次。"""
    points = payload.get("points") or []
    if len(points) < 2:
        return ""
    delta = payload["delta"]
    trend = f"{delta:+d}" if delta else "持平"
    best = payload.get("best") or {}
    peak = payload.get("peak") or {}
    text = (f"最近 {len(points)} 次抓取：问题 {payload['first']} → {payload['last']} 条（{trend}）；"
            f"最少一次 #{best.get('run_id', 0)} 有 {best.get('issues', 0)} 条")
    if int(peak.get("issues", 0)) > payload["last"]:
        text += f"，最多一次 #{peak.get('run_id', 0)} 有 {peak.get('issues', 0)} 条"
    return text


def kind_series(store: AuditStore, run_id: int, kind: str, limit: int = 10) -> dict[str, Any]:
    """单条规则在最近若干次抓取里的条数走势。"""
    points = []
    for r in _recent(store, run_id, limit):
        n = store.conn.execute(
            "SELECT COUNT(*) FROM audit_issues WHERE run_id=? AND kind=?",
            (r["id"], kind)).fetchone()[0]
        points.append({"run_id": int(r["id"]), "started_at": r["started_at"],
                       "issues": int(n), "pages": int(n)})
    first = points[0]["issues"] if points else 0
    last = points[-1]["issues"] if points else 0
    return {"kind": kind, "points": points, "first": first, "last": last,
            "delta": last - first, "runs": len(points)}


def kind_summary(payload: dict[str, Any]) -> str:
    """单条规则的一行结论。"""
    points = payload.get("points") or []
    if len(points) < 2:
        return ""
    delta = payload["delta"]
    trend = f"{delta:+d}" if delta else "持平"
    return (f"「{payload.get('kind', '')}」最近 {len(points)} 次："
            f"{payload['first']} → {payload['last']} 条（{trend}）")


def kind_list(store: AuditStore, run_id: int, limit: int = 10) -> list[str]:
    """趋势窗口里出现过的所有规则类型，按累计条数从多到少；已修掉的规则也要能选。"""
    ids = [int(r["id"]) for r in _recent(store, run_id, limit)]
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    rows = store.conn.execute(
        f"SELECT kind, COUNT(*) AS n FROM audit_issues WHERE run_id IN ({marks}) "
        "GROUP BY kind ORDER BY n DESC, kind", tuple(ids)).fetchall()
    return [r["kind"] for r in rows]

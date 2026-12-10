"""分布统计：状态码 / 内链深度 / 问题类型 / 响应时间 / 页面体积 / 索引状态。

只做聚合，给分布面板和导出用；阈值按国内常见站点的验收口径取整。
"""

from __future__ import annotations

from typing import Any

from .store import AuditStore


def _rows(store: AuditStore, sql: str, args: tuple = ()) -> list[Any]:
    return store.conn.execute(sql, args).fetchall()


def distributions(store: AuditStore, run_id: int) -> dict[str, Any]:
    total = int(_rows(store, "SELECT COUNT(*) FROM audit_pages WHERE run_id=?", (run_id,))[0][0])

    status: list[tuple[str, int]] = []
    raw_status = _rows(store,
                       "SELECT status, COUNT(*) FROM audit_pages WHERE run_id=? "
                       "GROUP BY status ORDER BY COUNT(*) DESC", (run_id,))
    for status_code, count in raw_status:
        code = int(status_code or 0)
        label = "抓取失败" if code == 0 else str(code)
        status.append((label, int(count)))

    depth = [(f"{int(d)} 层", int(c)) for d, c in _rows(
        store, "SELECT depth, COUNT(*) FROM audit_pages WHERE run_id=? "
               "GROUP BY depth ORDER BY depth", (run_id,))]

    issues = []
    for kind, sev, count in _rows(
            store, "SELECT kind, severity, COUNT(*) AS n FROM audit_issues WHERE run_id=? "
                   "GROUP BY kind, severity ORDER BY n DESC LIMIT 10", (run_id,)):
        issues.append((str(kind), str(sev), int(count)))

    ms = [(label, int(count)) for label, count in _rows(
        store,
        "SELECT CASE WHEN ms<200 THEN '<200ms' WHEN ms<500 THEN '200-500ms' "
        "WHEN ms<1000 THEN '0.5-1s' WHEN ms<2000 THEN '1-2s' ELSE '≥2s' END AS bucket, COUNT(*) "
        "FROM audit_pages WHERE run_id=? AND ms>0 GROUP BY bucket "
        "ORDER BY MIN(ms)", (run_id,))]

    size = [(label, int(count)) for label, count in _rows(
        store,
        "SELECT CASE WHEN size<50*1024 THEN '<50KB' WHEN size<100*1024 THEN '50-100KB' "
        "WHEN size<300*1024 THEN '100-300KB' WHEN size<1024*1024 THEN '0.3-1MB' ELSE '≥1MB' END AS bucket, "
        "COUNT(*) FROM audit_pages WHERE run_id=? AND size>0 GROUP BY bucket ORDER BY MIN(size)",
        (run_id,))]

    indexable = []
    for flag, count in _rows(
            store, "SELECT indexable, COUNT(*) FROM audit_pages WHERE run_id=? "
                   "GROUP BY indexable ORDER BY indexable DESC", (run_id,)):
        indexable.append(("可索引" if int(flag or 0) else "不可索引", int(count)))

    return {"total": total, "status": status, "depth": depth, "issues": issues,
            "ms": ms, "size": size, "indexable": indexable}

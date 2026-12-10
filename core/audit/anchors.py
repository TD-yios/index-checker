"""内链锚文本分布：每个目标页收到了哪些锚文本、各多少条、有没有被通用词稀释。

词表与归一化直接复用 ``rules.NON_DESCRIPTIVE_ANCHORS_SET`` / ``_anchor_norm``，
不另立一套判定，避免面板与诊断规则对不上。
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from .rules import NON_DESCRIPTIVE_ANCHORS_SET, _anchor_norm
from .store import AuditStore

TYPES = ("描述性", "通用", "空", "纯URL")
CONCENTRATED_MIN_LINKS = 20
CONCENTRATED_RATIO = 0.8
ALL_GENERIC_MIN_LINKS = 5


def classify(anchor: str, dst_url: str = "") -> str:
    """按 SF 的口径把锚文本分四类。"""
    norm = _anchor_norm(anchor or "")
    if not norm:
        return "空"
    if norm in NON_DESCRIPTIVE_ANCHORS_SET:
        return "通用"
    dst = (dst_url or "").strip().lower().rstrip("/")
    if dst and (norm == dst or norm == dst.split("://")[-1]):
        return "纯URL"
    if norm.startswith(("http://", "https://", "www.")):
        return "纯URL"
    return "描述性"


def stats(rows: list[dict]) -> list[dict[str, Any]]:
    """rows: [{src_key, dst_key, dst_url, anchor}]；按目标页汇总锚文本分布。"""
    per_target: dict[str, list[dict]] = {}
    for r in rows:
        if r["src_key"] == r["dst_key"]:
            continue                      # 自引用链接不算锚文本质量
        per_target.setdefault(r["dst_key"], []).append(r)

    out: list[dict[str, Any]] = []
    for dst, items in per_target.items():
        kinds: Counter[str] = Counter()
        anchors: Counter[str] = Counter()
        for r in items:
            label = (r.get("anchor") or "").strip()
            kinds[classify(label, r.get("dst_url") or "")] += 1
            anchors[label] += 1
        total = len(items)
        top_count = anchors.most_common(1)[0][1] if anchors else 0
        concentrated = (total >= CONCENTRATED_MIN_LINKS
                        and top_count / total >= CONCENTRATED_RATIO)
        all_generic = (total >= ALL_GENERIC_MIN_LINKS
                       and kinds.get("描述性", 0) == 0
                       and kinds.get("纯URL", 0) == 0
                       and kinds.get("通用", 0) > 0)
        problems = []
        if concentrated:
            problems.append("锚文本过度集中")
        if all_generic:
            problems.append("锚文本全是通用词")
        out.append({
            "dst_key": dst,
            "dst_url": (items[0].get("dst_url") or dst),
            "total": total,
            "distinct": len(anchors),
            "kinds": {k: kinds.get(k, 0) for k in TYPES},
            "top": anchors.most_common(8),
            "top_share": round(top_count / total, 3) if total else 0.0,
            "concentrated": concentrated,
            "all_generic": all_generic,
            "problems": problems,
        })
    out.sort(key=lambda t: (-len(t["problems"]), -t["total"], t["dst_url"]))
    return out


def build(store: AuditStore, run_id: int) -> dict[str, Any]:
    conn = store.conn
    rows = [dict(r) for r in conn.execute(
        "SELECT l.src_key, l.dst_key, l.anchor, p.url AS dst_url "
        "FROM audit_links l LEFT JOIN audit_pages p "
        "ON p.run_id = l.run_id AND p.key = l.dst_key "
        "WHERE l.run_id=? AND l.internal=1", (run_id,))]
    targets = stats(rows)
    issues = [dict(r) for r in conn.execute(
        "SELECT url, kind, severity, detail FROM audit_issues "
        "WHERE run_id=? AND kind LIKE '%锚文本%'", (run_id,))]
    totals_kinds = Counter()
    for r in rows:
        if r["src_key"] == r["dst_key"]:
            continue
        totals_kinds[classify(r.get("anchor") or "", r.get("dst_url") or "")] += 1
    total = sum(totals_kinds.values())
    return {
        "targets": targets,
        "links": total,
        "kinds": {k: totals_kinds.get(k, 0) for k in TYPES},
        "totals": {
            "targets": len(targets),
            "links": total,
            "distinct": len({_anchor_norm(r.get("anchor") or "") for r in rows
                             if r["src_key"] != r["dst_key"]}),
            "concentrated": sum(1 for t in targets if t["concentrated"]),
            "all_generic": sum(1 for t in targets if t["all_generic"]),
            "issues": len(issues),
        },
        "issues": issues,
    }


def export_csv(payload: dict[str, Any], path: str | Path) -> int:
    n = 0
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["目标页", "内链数", "不同锚文本", "类型", "锚文本", "次数", "占比"])
        for t in payload["targets"]:
            for anchor, count in t["top"]:
                writer.writerow([t["dst_url"], t["total"], t["distinct"],
                                 classify(anchor, t["dst_url"]), anchor or "（空）",
                                 count, round(count / t["total"], 3) if t["total"] else 0])
                n += 1
    return n

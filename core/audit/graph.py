"""站点图：把页面当节点、内链当边，用 networkx 跑力导向布局。"""

from __future__ import annotations

from collections import Counter
from typing import Any

import networkx as nx

from .anchors import classify
from .store import AuditStore

BAD, WARN, GOOD = "bad", "warn", "good"


def edge_quality(counts: Counter[str]) -> dict[str, Any]:
    """一条边（源→目标）上所有锚文本的质量判定。

    描述性一条都没有 = 坏边；非描述性占一半以上 = 警告；其余正常。
    纯 URL 锚文本按 anchors.classify 的口径单独计数。
    """
    total = sum(counts.values())
    kinds = Counter()
    for anchor, count in counts.items():
        kinds[classify(anchor, "")] += count
    descriptive = kinds.get("描述性", 0)
    non_desc = total - descriptive
    if not total:
        quality = BAD
    elif descriptive == 0:
        quality = BAD
    elif non_desc / total >= 0.5:
        quality = WARN
    else:
        quality = GOOD
    return {"links": total, "descriptive": descriptive,
            "generic": kinds.get("通用", 0), "empty": kinds.get("空", 0),
            "url": kinds.get("纯URL", 0), "non_desc": non_desc,
            "share": round(non_desc / total, 3) if total else 0.0,
            "quality": quality, "top": counts.most_common(3)}


def build_graph(store: AuditStore, run_id: int, limit: int = 600) -> dict[str, Any]:
    """取最多 limit 个页面（优先首页和高内链页）及其内部链接。"""
    pages = [dict(r) for r in store.conn.execute(
        "SELECT key, url, depth, status, inlinks FROM audit_pages WHERE run_id=? "
        "ORDER BY depth, inlinks DESC, rowid LIMIT ?", (run_id, limit * 3))]
    sev = {r["url"]: dict(r) for r in store.conn.execute(
        "SELECT url, SUM(CASE WHEN severity='高' THEN 1 ELSE 0 END) AS high, "
        " SUM(CASE WHEN severity='中' THEN 1 ELSE 0 END) AS mid, "
        " SUM(CASE WHEN severity='低' THEN 1 ELSE 0 END) AS low "
        "FROM audit_issues WHERE run_id=? GROUP BY url", (run_id,))}

    if len(pages) > limit:
        home = pages[0]
        rest = sorted(pages[1:], key=lambda p: -int(p["inlinks"] or 0))[: limit - 1]
        pages = [home] + rest
    keys = {p["key"] for p in pages}
    nodes = []
    for p in pages:
        hit = sev.get(p["url"], {})
        nodes.append({
            "key": p["key"], "url": p["url"], "depth": int(p["depth"] or 0),
            "status": int(p["status"] or 0), "inlinks": int(p["inlinks"] or 0),
            "high": int(hit.get("high") or 0), "mid": int(hit.get("mid") or 0),
            "low": int(hit.get("low") or 0),
        })

    # 同一条边可能有多条链接、多种锚文本，按 (src, dst) 聚合锚文本频次
    agg: dict[tuple[str, str], Counter[str]] = {}
    for r in store.conn.execute(
            "SELECT src_key, dst_key, anchor FROM audit_links "
            "WHERE run_id=? AND internal=1", (run_id,)):
        src, dst = str(r["src_key"]), str(r["dst_key"])
        if src == dst or src not in keys or dst not in keys:
            continue
        agg.setdefault((src, dst), Counter())[(r["anchor"] or "").strip()] += 1

    edges = list(agg)
    edge_stats = {pair: edge_quality(counts) for pair, counts in agg.items()}
    summary = {
        "edges": len(edges),
        "bad": sum(1 for e in edge_stats.values() if e["quality"] == BAD),
        "warn": sum(1 for e in edge_stats.values() if e["quality"] == WARN),
        "good": sum(1 for e in edge_stats.values() if e["quality"] == GOOD),
    }
    return {"nodes": nodes, "edges": edges, "edge_stats": edge_stats,
            "edge_summary": summary, "total": len(pages)}



def force_layout(nodes: list[dict], edges: list[tuple[str, str]],
                 iterations: int = 50, seed: int = 42) -> dict[str, tuple[float, float]]:
    """networkx 的 Fruchterman-Reingold 布局，坐标归一化到 0..1。"""
    keys = [str(n["key"]) for n in nodes]
    if not keys:
        return {}
    if len(keys) == 1:
        return {keys[0]: (0.5, 0.5)}

    graph = nx.Graph()
    graph.add_nodes_from(keys)
    known = set(keys)
    graph.add_edges_from((src, dst) for src, dst in edges
                         if src in known and dst in known and src != dst)

    raw = nx.spring_layout(graph, iterations=iterations, seed=seed,
                           scale=1.0, center=(0.5, 0.5))
    xs = [float(raw[key][0]) for key in keys]
    ys = [float(raw[key][1]) for key in keys]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = (max_x - min_x) or 1.0
    span_y = (max_y - min_y) or 1.0
    out: dict[str, tuple[float, float]] = {}
    for key in keys:
        x = 0.02 + (float(raw[key][0]) - min_x) / span_x * 0.96
        y = 0.02 + (float(raw[key][1]) - min_y) / span_y * 0.96
        out[key] = (x, y)
    return out

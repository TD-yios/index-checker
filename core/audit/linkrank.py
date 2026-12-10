"""内链权重：把站内链接图当有向图跑 PageRank（damping 0.85），分数线性映射到 0-100。

思路对齐 Screaming Frog 的 Link Score：一个页面被越多、且越高权重的页面链接，分数越高。
图算法直接复用 networkx.pagerank，不自己写迭代。
"""

from __future__ import annotations

import networkx as nx

DAMPING = 0.85
MAX_NODES = 20000


def build(store, run_id: int, limit: int = MAX_NODES) -> dict:
    """返回 {rows, pages, edges, damping}；rows 按权重降序且带 rank。"""
    pages = store.conn.execute(
        "SELECT url, key, inlinks, status FROM audit_pages WHERE run_id=? ORDER BY url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()
    keep = {str(r["key"]) for r in pages}
    g = nx.DiGraph()
    g.add_nodes_from(keep)
    for r in store.conn.execute(
            "SELECT src_key, dst_key FROM audit_links "
            "WHERE run_id=? AND internal=1 AND nofollow=0", (int(run_id),)):
        s, d = str(r["src_key"]), str(r["dst_key"])
        if s in keep and d in keep and s != d:
            g.add_edge(s, d)
    try:
        scores = nx.pagerank(g, alpha=DAMPING, max_iter=200) if g.number_of_edges() else {}
    except Exception:
        scores = {}
    top = max(scores.values()) if scores else 0.0
    rows = []
    for r in pages:
        k = str(r["key"])
        raw = float(scores.get(k, 0.0))
        rows.append({
            "url": r["url"],
            "key": k,
            "inlinks": int(r["inlinks"] or 0),
            "raw": raw,
            "score": round(raw / top * 100, 1) if top else 0.0,
            "status": int(r["status"] or 0),
        })
    rows.sort(key=lambda x: (-x["raw"], x["url"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return {"rows": rows, "pages": len(rows), "edges": g.number_of_edges(), "damping": DAMPING}

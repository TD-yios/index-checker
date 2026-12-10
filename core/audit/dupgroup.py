"""重复内容分组：把「完全相同」和「高度相似」的页面聚成组，供界面按组查看。

复用抓取阶段已经算好的两份数据：`dup_key`（正文前 4000 字 SHA1）做完全相同判定，
`minhash`（128 置换 MinHash 指纹）做近似判定；这里只做并查集聚类，不重新抓取、不重算指纹。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from datasketch import MinHashLSH

from .content import NUM_PERM, from_fingerprint, jaccard
from .store import AuditStore

EXACT = "完全相同"
NEAR = "近似重复"


def build_groups(store: AuditStore, run_id: int, threshold: float = 0.85,
                 min_words: int = 80, max_groups: int = 300) -> dict[str, Any]:
    """返回 {groups: [...], pages: 参与比较的页面数, threshold}。"""
    rows = [dict(r) for r in store.conn.execute(
        "SELECT key, url, title, words, minhash, dup_key, indexable, status "
        "FROM audit_pages WHERE run_id=?", (run_id,))]
    parent: dict[str, str] = {r["key"]: r["key"] for r in rows}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # 完全相同：同一个 dup_key
    by_dup: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        if r["dup_key"]:
            by_dup[r["dup_key"]].append(r["key"])
    for keys in by_dup.values():
        for key in keys[1:]:
            union(keys[0], key)

    # 近似重复：LSH 出候选，再用 Jaccard 复核。阈值与诊断规则「内容近似重复」保持一致，
    # 否则弹窗里看到的组数和问题清单对不上。
    usable = [r for r in rows if r["minhash"] and int(r["words"] or 0) >= min_words]
    scores: dict[tuple[str, str], float] = {}
    by_key = {r["key"]: r for r in usable}
    if len(usable) > 1:
        lsh = MinHashLSH(threshold=threshold, num_perm=NUM_PERM)
        for r in usable:
            lsh.insert(r["key"], from_fingerprint(r["minhash"]))
        for r in usable:
            for other in lsh.query(from_fingerprint(r["minhash"])):
                if other <= r["key"]:
                    continue
                score = jaccard(r["minhash"], by_key[other]["minhash"])
                if score >= threshold:
                    scores[(r["key"], other)] = score
                    union(r["key"], other)

    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[find(r["key"])].append(r)

    groups: list[dict[str, Any]] = []
    for members in buckets.values():
        if len(members) < 2:
            continue
        keys = [m["key"] for m in members]
        dup_keys = {m["dup_key"] for m in members if m["dup_key"]}
        exact = len(dup_keys) == 1 and all(m["dup_key"] for m in members)
        pair_scores = [v for (a, b), v in scores.items() if a in keys and b in keys]
        sim = 1.0 if exact else (min(pair_scores) if pair_scores else 0.0)
        members.sort(key=lambda m: (-int(m["words"] or 0), m["url"]))
        groups.append({
            "kind": EXACT if exact else NEAR,
            "sim": round(sim, 3),
            "size": len(members),
            "rep_url": members[0]["url"],
            "rep_title": members[0]["title"] or "",
            "urls": [{"url": m["url"], "title": m["title"] or "",
                      "words": int(m["words"] or 0),
                      "indexable": int(m["indexable"] or 0)} for m in members],
        })
    groups.sort(key=lambda g: (-g["size"], -g["sim"], g["rep_url"]))
    return {"groups": groups[:max_groups], "pages": len(rows),
            "compared": len(usable), "threshold": threshold}

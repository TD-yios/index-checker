"""hreflang 矩阵：把每页声明的语言版本摊成一张表，标出回指、断链和缺口。

判断口径与 ``rules.diagnose()`` 里的 hreflang 校验同源：页面状态、可索引性、
canonical 全部读 ``audit_pages``，声明读 ``audit_hreflang``。矩阵只做重排展示，
不引入第二套判断；「问题」页签直接读 ``audit_issues`` 里 name 以 hreflang 开头的行，
保证清单和矩阵永远说同一件事。
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import urls as urls_mod
from .store import AuditStore

MARKS = {
    "ok": "\u2713",
    "no_back": "\u2192",
    "bad_target": "\u2717",
    "inbound": "\u2190",
    "gap": "\u7f3a",
    "self": "\u81ea",
    "dup": "\u91cd",
    "none": "",
}

MARK_TEXT = {
    "ok": "已回指：对方也声明了同一语言代码并指回本页",
    "no_back": "单向声明：目标页没有回指本页",
    "bad_target": "目标不可用：不在抓取范围 / 非 200 / noindex / canonical 指向别处",
    "inbound": "被指认：别的页面把本页当作该语言版本，但本页没声明",
    "gap": "缺口：本组存在该语言版本，本页没有声明",
    "self": "自引用",
    "dup": "重复声明同一语言代码",
    "none": "",
}


def _load(store: AuditStore, run_id: int) -> tuple[list[dict], list[dict], list[dict]]:
    conn = store.conn
    pages = [dict(r) for r in conn.execute(
        "SELECT key, url, status, indexable, canonical, lang FROM audit_pages "
        "WHERE run_id=? ORDER BY url", (run_id,))]
    pairs = [dict(r) for r in conn.execute(
        "SELECT src_key, lang, href FROM audit_hreflang WHERE run_id=?", (run_id,))]
    issues = [dict(r) for r in conn.execute(
        "SELECT url, kind, severity, detail FROM audit_issues "
        "WHERE run_id=? AND kind LIKE 'hreflang%'", (run_id,))]
    return pages, pairs, issues


def _sort_codes(codes: set[str]) -> list[str]:
    plain = sorted(c for c in codes if c and c != "x-default")
    return plain + (["x-default"] if "x-default" in codes else [])


def build(store: AuditStore, run_id: int) -> dict[str, Any]:
    """返回 {codes, clusters, totals}。clusters 按语言组给出每页每语言的标记。"""
    pages, pairs, issues = _load(store, run_id)
    page_by_key = {p["key"]: p for p in pages}
    known = set(page_by_key)

    parent = {p["key"]: p["key"] for p in pages}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    touched: set[str] = set()
    for pr in pairs:
        src = pr["src_key"]
        dst = urls_mod.key(pr["href"] or "")
        touched.add(src)
        if dst in known and dst != src:
            ra, rb = find(src), find(dst)
            if ra != rb:
                parent[rb] = ra

    roots: dict[str, list[dict]] = defaultdict(list)
    for p in pages:
        roots[find(p["key"])].append(p)

    groups = [items for items in roots.values()
              if len(items) > 1 or any(p["key"] in touched for p in items)]
    groups.sort(key=lambda items: items[0]["url"])

    decl: dict[tuple[str, str], list[str]] = defaultdict(list)
    decl_keys: dict[tuple[str, str], set[str]] = defaultdict(set)
    inbound: dict[tuple[str, str], set[str]] = defaultdict(set)
    for pr in pairs:
        src = pr["src_key"]
        code = (pr["lang"] or "").strip().lower()
        href = pr["href"] or ""
        dk = urls_mod.key(href)
        decl[(src, code)].append(href)
        if dk:
            decl_keys[(src, code)].add(dk)
            if dk != src:
                inbound[(dk, code)].add(src)

    issue_by_url: dict[str, list[dict]] = defaultdict(list)
    for it in issues:
        issue_by_url[it["url"]].append(it)

    all_codes: set[str] = set()
    clusters: list[dict[str, Any]] = []
    for no, items in enumerate(groups, 1):
        codes = _sort_codes({(pr["lang"] or "").strip().lower() for pr in pairs
                             if pr["src_key"] in {p["key"] for p in items}})
        rows: list[dict[str, Any]] = []
        confirmed = single = 0
        issues_here = 0
        for page in items:
            key = page["key"]
            cells: dict[str, dict[str, str]] = {}
            for code in codes:
                hrefs = decl.get((key, code)) or []
                if len(hrefs) > 1:
                    cells[code] = {"mark": "dup", "href": hrefs[0],
                                   "detail": f"同一代码声明了 {len(hrefs)} 次"}
                    continue
                if hrefs:
                    href = hrefs[0]
                    dst = urls_mod.key(href)
                    if dst == key:
                        cells[code] = {"mark": "self", "href": href, "detail": MARK_TEXT["self"]}
                        continue
                    tgt = page_by_key.get(dst)
                    if tgt is None:
                        cells[code] = {"mark": "bad_target", "href": href,
                                       "detail": "目标不在本次抓取范围"}
                        continue
                    if int(tgt["status"] or 0) != 200:
                        cells[code] = {"mark": "bad_target", "href": href,
                                       "detail": f"目标返回 {tgt['status']}"}
                        continue
                    if not int(tgt["indexable"] or 0):
                        cells[code] = {"mark": "bad_target", "href": href,
                                       "detail": "目标不可索引"}
                        continue
                    canon = (tgt["canonical"] or "").strip()
                    if canon and urls_mod.key(canon) != dst:
                        cells[code] = {"mark": "bad_target", "href": href,
                                       "detail": "目标的 canonical 指向别处"}
                        continue
                    # 与 rules.py「hreflang 缺少返回链接」同口径：目标页只要在它自己的
                    # 任意一条 hreflang 里指回本页，就算闭环（语言代码由目标页自报）。
                    back = any(k2 == dst and key in keys
                               for (k2, _c), keys in decl_keys.items())
                    if back:
                        cells[code] = {"mark": "ok", "href": href, "detail": MARK_TEXT["ok"]}
                        confirmed += 1
                    else:
                        cells[code] = {"mark": "no_back", "href": href,
                                       "detail": MARK_TEXT["no_back"]}
                    single += 1
                    continue
                if inbound.get((key, code)):
                    cells[code] = {"mark": "inbound", "href": "",
                                   "detail": "被 " + "、".join(
                                       sorted(inbound[(key, code)])[:3]) + " 指认为该语言版本"}
                    continue
                if code in codes:
                    cells[code] = {"mark": "gap", "href": "", "detail": MARK_TEXT["gap"]}
                else:
                    cells[code] = {"mark": "none", "href": "", "detail": ""}
            issues_here += len(issue_by_url.get(page["url"], []))
            rows.append({"key": key, "url": page["url"], "lang": page["lang"] or "",
                         "title": "", "cells": cells})
        all_codes.update(codes)
        clusters.append({
            "no": no,
            "codes": codes,
            "rows": rows,
            "issues": issues_here,
            "has_xdefault": "x-default" in codes,
            "confirm_rate": round(confirmed / single, 3) if single else 0.0,
            "pages": len(rows),
        })

    totals = {
        "clusters": len(clusters),
        "pages": sum(c["pages"] for c in clusters),
        "entries": len(pairs),
        "codes": len(all_codes),
        "issues": len(issues),
        "no_xdefault": sum(1 for c in clusters if not c["has_xdefault"]),
        "single_way": sum(1 for c in clusters for r in c["rows"]
                          for v in r["cells"].values() if v["mark"] == "no_back"),
        "broken": sum(1 for c in clusters for r in c["rows"]
                      for v in r["cells"].values() if v["mark"] == "bad_target"),
    }
    return {"codes": _sort_codes(all_codes), "clusters": clusters, "totals": totals,
            "issues": issues}


def export_csv(payload: dict[str, Any], path: str | Path) -> int:
    """导出矩阵：一行一个「页面 × 语言」，只写有标记的格子。返回写出行数。"""
    n = 0
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["组", "页面", "hreflang", "标记", "目标", "说明"])
        for cluster in payload["clusters"]:
            for row in cluster["rows"]:
                for code, cell in row["cells"].items():
                    if not cell["mark"]:
                        continue
                    writer.writerow([cluster["no"], row["url"], code,
                                     cell["mark"], cell["href"], cell["detail"]])
                    n += 1
    return n

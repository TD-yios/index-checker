"""分页序列：沿 rel=next 把一组分页页串成链，标出缺页、断链、顺序回退与自指问题。

链条构建是纯函数，``rules.diagnose()`` 与界面共用同一套判断：
``chains()`` 负责串链和找缺号，``build()`` 再补上库里查得到的状态、内链、canonical。
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from . import urls as urls_mod
from .store import AuditStore

PAGE_PARAMS = ("page", "paged", "pg", "p")
_PATTERNS = [
    (re.compile(r"[?&](?:page|paged|pg|p)=(-?\d+)"), "query:page"),
    (re.compile(r"/page/(-?\d+)", re.I), "path:page"),
    (re.compile(r"/p/(-?\d+)(?:/|$)"), "path:p"),
]
_MAX_CHAIN = 300


def page_no(url: str) -> int | None:
    """从 URL 里取页码；取不到返回 None（纯 rel 链）。"""
    for rx, _kind in _PATTERNS:
        m = rx.search(url or "")
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return None
    return None


def style_of(url: str) -> str:
    for rx, kind in _PATTERNS:
        if rx.search(url or ""):
            return kind
    return ""


def base_of(url: str) -> str:
    """去掉页码参数后的组键，用来把同一组列表页归到一起。"""
    for rx, _kind in _PATTERNS:
        if rx.search(url or ""):
            return rx.sub("", url).rstrip("?&/")
    return url or ""


def chains(rows: list[dict]) -> list[dict[str, Any]]:
    """按 rel=next 串链，返回 [{pages, gaps, issues, kind}]，纯函数好测。"""
    by_key = {r["key"]: (r if isinstance(r, dict) else dict(r))
              for r in rows if r["key"]}
    next_of = {k: urls_mod.key(v.get("next_url") or "") for k, v in by_key.items()
               if v.get("next_url")}
    prev_of = {k: urls_mod.key(v.get("prev_url") or "") for k, v in by_key.items()
               if v.get("prev_url")}
    used: set[str] = set()
    out: list[list[dict]] = []

    starts = [k for k in by_key
              if k in next_of and (k not in prev_of or prev_of[k] not in by_key)]
    starts.sort(key=lambda k: (page_no(by_key[k]["url"]) or 0, by_key[k]["url"]))

    def walk(start: str) -> list[dict]:
        page_list: list[dict] = []
        cur = start
        while cur and cur not in used and len(page_list) < _MAX_CHAIN:
            page_list.append(by_key[cur])
            used.add(cur)
            nxt = next_of.get(cur, "")
            cur = nxt if (nxt in by_key and nxt not in used) else ""
        return page_list

    for s in starts:
        page_list = walk(s)
        if page_list:
            out.append(page_list)

    for k in by_key:
        if k in used or (k not in next_of and k not in prev_of):
            continue
        page_list = walk(k)
        if page_list:
            out.append(page_list)

    result: list[dict[str, Any]] = []
    for page_list in out:
        nums = [page_no(p["url"]) for p in page_list]
        numbered = [n for n in nums if n is not None]
        gaps: list[int] = []
        issues: list[str] = []
        if numbered and len(numbered) == len(nums):
            lo, hi = min(numbered), max(numbered)
            gaps = [n for n in range(lo, hi + 1) if n not in numbered]
            if gaps:
                issues.append("缺第 " + "、".join(str(n) for n in gaps[:6]) + " 页")
            for a, b in zip(numbered, numbered[1:]):
                if b <= a:
                    issues.append(f"顺序回退：第 {a} 页的 next 指到第 {b} 页")
                    break
        else:
            issues.append("页码无法解析，只能按 rel 顺序看")
        last = page_list[-1]
        nxt = next_of.get(last["key"], "")
        if nxt and nxt not in by_key:
            issues.append("末页仍声明 next，但目标不在本次抓取里")
        titles: dict[str, int] = {}
        for p in page_list:
            t = (p.get("title") or "").strip()
            if t:
                titles[t] = titles.get(t, 0) + 1
        dups = [t for t, n in titles.items() if n > 1]
        if dups:
            issues.append(f"{len(dups)} 个标题在链里重复")
        result.append({
            "kind": "数字序列" if numbered and len(numbered) == len(nums) else "rel 链",
            "base": base_of(page_list[0]["url"]),
            "pages": page_list,
            "nums": nums,
            "gaps": gaps,
            "issues": issues,
            "styles": sorted({style_of(p["url"]) for p in page_list if style_of(p["url"])}),
        })
    result.sort(key=lambda c: (-len(c["pages"]), c["base"]))
    return result


def build(store: AuditStore, run_id: int) -> dict[str, Any]:
    """界面用：在纯链条基础上补状态、内链、canonical 与审计问题。"""
    conn = store.conn
    rows = [dict(r) for r in conn.execute(
        "SELECT key, url, status, title, inlinks, canonical, next_url, prev_url, "
        "next_count, prev_count, depth FROM audit_pages WHERE run_id=? ORDER BY url",
        (run_id,))]
    issue_rows = [dict(r) for r in conn.execute(
        "SELECT url, kind, severity, detail FROM audit_issues "
        "WHERE run_id=? AND kind LIKE '分页%'", (run_id,))]
    issue_by_url: dict[str, list[dict]] = {}
    for it in issue_rows:
        issue_by_url.setdefault(it["url"], []).append(it)

    out_chains = []
    for no, chain in enumerate(chains(rows), 1):
        pages = []
        for idx, p in enumerate(chain["pages"], 1):
            canon = (p.get("canonical") or "").strip()
            pages.append({
                "order": idx,
                "no": page_no(p["url"]),
                "url": p["url"],
                "title": p.get("title") or "",
                "status": int(p.get("status") or 0),
                "inlinks": int(p.get("inlinks") or 0),
                "canonical_self": (not canon) or urls_mod.key(canon) == p["key"],
                "has_prev": bool(p.get("prev_url")),
                "has_next": bool(p.get("next_url")),
                "multi": int(p.get("next_count") or 0) > 1 or int(p.get("prev_count") or 0) > 1,
                "issues": issue_by_url.get(p["url"], []),
            })
        out_chains.append({
            "no": no,
            "base": chain["base"],
            "kind": chain["kind"],
            "styles": chain["styles"],
            "pages": pages,
            "gaps": chain["gaps"],
            "issues": chain["issues"],
        })

    return {
        "chains": out_chains,
        "totals": {
            "chains": len(out_chains),
            "pages": sum(len(c["pages"]) for c in out_chains),
            "gaps": sum(len(c["gaps"]) for c in out_chains),
            "bad": sum(1 for c in out_chains for p in c["pages"]
                       if p["status"] != 200 or not p["canonical_self"] or p["multi"]),
            "issues": len(issue_rows),
        },
        "issues": issue_rows,
    }


def export_csv(payload: dict[str, Any], path: str | Path) -> int:
    n = 0
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["链", "顺序", "页码", "URL", "标题", "状态", "内链",
                         "canonical 自指", "有 prev", "有 next", "备注"])
        for chain in payload["chains"]:
            for p in chain["pages"]:
                writer.writerow([chain["no"], p["order"], p["no"] if p["no"] is not None else "",
                                 p["url"], p["title"], p["status"], p["inlinks"],
                                 "是" if p["canonical_self"] else "否",
                                 "是" if p["has_prev"] else "否",
                                 "是" if p["has_next"] else "否",
                                 "；".join(i["kind"] for i in p["issues"])])
                n += 1
    return n

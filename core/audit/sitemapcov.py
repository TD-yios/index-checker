"""Sitemap 覆盖率：把「Sitemap 声明的 URL」和「本次实际抓到的页面」做双向差集。

诊断规则里已经有「URL 不在 Sitemap / Sitemap 孤岛 URL / Sitemap 含不可索引页」三条**问题**，
这里是它们的**视图**：按桶统计、能逐条看原因、还能临时拉一个 sitemap.xml 现场对比
（Screaming Frog 的 Sitemap 面板同样是先抓 Sitemap 再和爬取结果对账）。
"""
from __future__ import annotations

import gzip
from typing import Any, Iterable

import requests

from . import urls
from .crawler import parse_sitemap
from .store import AuditStore

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
MAX_FILES = 20
MAX_URLS = 50000


def fetch_sitemaps(url: str, timeout: float = 10.0) -> tuple[list[str], list[dict]]:
    """拉 sitemap（含 sitemapindex 展开），返回 (页面 URL 列表, 文件清单)。

    文件清单每项 {url, status, urls}，方便界面告诉用户哪个子 sitemap 挂了。
    """
    seen: set[str] = set()
    pages: list[str] = []
    files: list[dict] = []
    queue = [url]
    while queue and len(files) < MAX_FILES:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        try:
            resp = requests.get(current, timeout=timeout, headers={"User-Agent": UA})
        except Exception as exc:                      # 网络异常也要记进清单
            files.append({"url": current, "status": 0, "urls": 0, "error": str(exc)[:120]})
            continue
        text = resp.text
        if current.lower().endswith(".gz") or resp.content[:2] == b"\x1f\x8b":
            try:
                text = gzip.decompress(resp.content).decode("utf-8", "ignore")
            except Exception:
                text = resp.text
        found, children = parse_sitemap(text)
        files.append({"url": current, "status": resp.status_code, "urls": len(found)})
        for child in children:
            if child not in seen:
                queue.append(child)
        for item in found:
            if len(pages) >= MAX_URLS:
                break
            pages.append(item)
    return pages, files


def coverage(store: AuditStore, run_id: int,
             extra_urls: Iterable[str] | None = None) -> dict[str, Any]:
    """返回 {declared, both, crawled_missing, declared_missing, declared_blocked, stats}。"""
    declared_raw = [r[0] for r in store.conn.execute(
        "SELECT url FROM audit_sitemap WHERE run_id=? AND url<>''", (run_id,))]
    declared_raw += [u for u in (extra_urls or []) if u]

    declared: list[str] = []
    seen: set[str] = set()
    for item in declared_raw:
        clean = item.strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        declared.append(clean)

    rows = [dict(r) for r in store.conn.execute(
        "SELECT key, url, status, indexable, content_type FROM audit_pages WHERE run_id=?",
        (run_id,))]
    pages = {}
    for row in rows:
        pages[row["key"]] = row

    both: list[str] = []
    declared_missing: list[dict] = []
    declared_blocked: list[dict] = []
    declared_keys: set[str] = set()
    for item in declared:
        key = urls.key(item)
        declared_keys.add(key)
        row = pages.get(key)
        if row is None:
            declared_missing.append({"url": item, "reason": "本次抓取没有这个 URL"})
        elif int(row["status"] or 0) != 200:
            declared_blocked.append({"url": item, "status": int(row["status"] or 0),
                                     "reason": f"状态码 {int(row['status'] or 0)}"})
        elif not int(row["indexable"] or 0):
            declared_blocked.append({"url": item, "status": 200, "reason": "noindex / 不可索引"})
        elif "html" not in (row["content_type"] or "").lower():
            declared_blocked.append({"url": item, "status": 200,
                                     "reason": f"不是 HTML（{row['content_type'] or '未知'}）"})
        else:
            both.append(item)

    crawled_missing: list[dict] = []
    for row in rows:
        if int(row["status"] or 0) != 200 or not int(row["indexable"] or 0):
            continue
        if "html" not in (row["content_type"] or "").lower():
            continue
        if row["key"] in declared_keys:
            continue
        crawled_missing.append({"url": row["url"], "status": int(row["status"] or 0)})

    stats = {
        "declared": len(declared),
        "both": len(both),
        "crawled_missing": len(crawled_missing),
        "declared_missing": len(declared_missing),
        "declared_blocked": len(declared_blocked),
        "indexable_pages": sum(1 for r in rows
                               if int(r["status"] or 0) == 200 and int(r["indexable"] or 0)
                               and "html" in (r["content_type"] or "").lower()),
    }
    return {"declared": declared, "both": both, "crawled_missing": crawled_missing,
            "declared_missing": declared_missing, "declared_blocked": declared_blocked,
            "stats": stats}

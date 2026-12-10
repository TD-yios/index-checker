"""生成 XML Sitemap：把这次抓取里「该收录的页面」导成 sitemap.xml。"""

from __future__ import annotations

import gzip
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .store import AuditStore

LIMIT = 50000


def collect_urls(store: AuditStore, run_id: int) -> list[str]:
    """只收 200、可索引、canonical 为空或指向自己的 HTML 页面。"""
    rows = store.conn.execute(
        "SELECT url, canonical, canonical_self, indexable, status, content_type "
        "FROM audit_pages WHERE run_id=? ORDER BY depth, rowid", (run_id,)).fetchall()
    out: list[str] = []
    seen: set[str] = set()
    for r in rows:
        if int(r["status"] or 0) != 200 or not int(r["indexable"] or 0):
            continue
        if "html" not in (r["content_type"] or "").lower():
            continue
        if (r["canonical"] or "").strip() and not int(r["canonical_self"] or 0):
            continue          # 别的页面的 canonical 版本，不进 sitemap
        url = r["url"]
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out[:LIMIT]


def build_sitemap(store: AuditStore, run_id: int) -> str:
    urls = collect_urls(store, run_id)
    lastmod = datetime.now().strftime("%Y-%m-%d")
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        parts.append(f"  <url><loc>{escape(url)}</loc><lastmod>{lastmod}</lastmod></url>")
    parts.append("</urlset>")
    return "\n".join(parts)


def export_sitemap(store: AuditStore, run_id: int, path: str | Path,
                   gzip_it: bool = False) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = build_sitemap(store, run_id)
    data = text.encode("utf-8")
    if gzip_it or path.suffix == ".gz":
        path.write_bytes(gzip.compress(data, compresslevel=9))
    else:
        path.write_bytes(data)
    return path

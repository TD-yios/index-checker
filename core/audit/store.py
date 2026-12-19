"""整站审计的数据落地：与关键词库共用同一个 SQLite 文件，但独立建表。

表一律以 audit_ 前缀命名，和 keywords / brands / meta 互不影响；
每次抓取生成一条 audit_runs 记录，明细按 run_id 隔离，历史可回看、可对比。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from ..library import library_data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    status TEXT DEFAULT 'running',
    options_json TEXT DEFAULT '{}',
    stats_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS audit_pages (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    key TEXT NOT NULL,
    status INTEGER DEFAULT 0,
    final_url TEXT DEFAULT '',
    content_type TEXT DEFAULT '',
    size INTEGER DEFAULT 0,
    ms INTEGER DEFAULT 0,
    depth INTEGER DEFAULT 0,
    inlinks INTEGER DEFAULT 0,
    title TEXT DEFAULT '',
    title_len INTEGER DEFAULT 0,
    meta_desc TEXT DEFAULT '',
    meta_desc_len INTEGER DEFAULT 0,
    og_title TEXT DEFAULT '',
    og_description TEXT DEFAULT '',
    h1 TEXT DEFAULT '',
    h1_count INTEGER DEFAULT 0,
    h2_count INTEGER DEFAULT 0,
    canonical TEXT DEFAULT '',
    canonical_self INTEGER DEFAULT 0,
    robots TEXT DEFAULT '',
    indexable INTEGER DEFAULT 1,
    words INTEGER DEFAULT 0,
    images INTEGER DEFAULT 0,
    img_noalt INTEGER DEFAULT 0,
    jsonld INTEGER DEFAULT 0,
    hreflang INTEGER DEFAULT 0,
    lang TEXT DEFAULT '',
    is_https INTEGER DEFAULT 0,
    mixed INTEGER DEFAULT 0,
    dup_key TEXT DEFAULT '',
    error TEXT DEFAULT '',
    rendered INTEGER DEFAULT 0,
    canonical_count INTEGER DEFAULT 0,
    is_amp INTEGER DEFAULT 0,
    amp_link TEXT DEFAULT '',
    next_prev TEXT DEFAULT '',
    js_errors INTEGER DEFAULT 0,
    js_error_text TEXT DEFAULT '',
    js_files INTEGER DEFAULT 0,
    css_files INTEGER DEFAULT 0,
    pdf_pages INTEGER DEFAULT 0,
    throttled INTEGER DEFAULT 0,
    viewport TEXT DEFAULT '',
    forms INTEGER DEFAULT 0,
    inputs_unlabeled INTEGER DEFAULT 0,
    iframes INTEGER DEFAULT 0,
    iframe_no_title INTEGER DEFAULT 0,
    buttons_empty INTEGER DEFAULT 0,
    simhash INTEGER DEFAULT 0,
    minhash BLOB,
    det_lang TEXT DEFAULT '',
    readability REAL DEFAULT 0,
    grade REAL DEFAULT 0,
    misspellings INTEGER DEFAULT 0,
    misspell_words TEXT DEFAULT '',
    sd_types TEXT DEFAULT '',
    sd_errors INTEGER DEFAULT 0,
    sd_error_text TEXT DEFAULT '',
    PRIMARY KEY (run_id, key)
);
CREATE INDEX IF NOT EXISTS idx_audit_pages_status ON audit_pages(run_id, status);
CREATE INDEX IF NOT EXISTS idx_audit_pages_depth ON audit_pages(run_id, depth);

CREATE TABLE IF NOT EXISTS audit_links (
    run_id INTEGER NOT NULL,
    src_key TEXT NOT NULL,
    dst_key TEXT NOT NULL,
    anchor TEXT DEFAULT '',
    nofollow INTEGER DEFAULT 0,
    internal INTEGER DEFAULT 1,
    pos TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_links_dst ON audit_links(run_id, dst_key);
CREATE INDEX IF NOT EXISTS idx_audit_links_src ON audit_links(run_id, src_key);

CREATE TABLE IF NOT EXISTS audit_external (
    run_id INTEGER NOT NULL,
    src_key TEXT NOT NULL,
    dst_url TEXT NOT NULL,
    anchor TEXT DEFAULT '',
    nofollow INTEGER DEFAULT 0,
    rel TEXT DEFAULT '',
    pos TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_external_dst ON audit_external(run_id, dst_url);

CREATE TABLE IF NOT EXISTS audit_psi (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    strategy TEXT DEFAULT 'mobile',
    performance INTEGER,
    accessibility INTEGER,
    seo INTEGER,
    best_practices INTEGER,
    fcp_ms REAL, lcp_ms REAL, cls REAL, tbt_ms REAL, si_ms REAL, tti_ms REAL, ttfb_ms REAL,
    field_lcp_ms REAL, field_cls REAL, field_inp_ms REAL, field_fid_ms REAL,
    field_ttfb_ms REAL, origin_lcp_ms REAL, origin_cls REAL,
    error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_psi_url ON audit_psi(run_id, url);

CREATE TABLE IF NOT EXISTS audit_gsc (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    site_url TEXT DEFAULT '',
    status TEXT DEFAULT '',
    error TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    coverage_state TEXT DEFAULT '',
    last_crawl TEXT DEFAULT '',
    days_since INTEGER,
    crawled_as TEXT DEFAULT '',
    crawl_allowed TEXT DEFAULT '',
    indexing_allowed TEXT DEFAULT '',
    page_fetch TEXT DEFAULT '',
    user_canonical TEXT DEFAULT '',
    google_canonical TEXT DEFAULT '',
    mobile_verdict TEXT DEFAULT '',
    mobile_issues TEXT DEFAULT '',
    amp_verdict TEXT DEFAULT '',
    amp_issues TEXT DEFAULT '',
    rich_verdict TEXT DEFAULT '',
    rich_types TEXT DEFAULT '',
    rich_errors TEXT DEFAULT '',
    rich_warnings TEXT DEFAULT '',
    raw_json TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_gsc_url ON audit_gsc(run_id, url);

CREATE TABLE IF NOT EXISTS audit_gsc_sa (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    site_url TEXT DEFAULT '',
    clicks REAL DEFAULT 0,
    impressions REAL DEFAULT 0,
    ctr REAL DEFAULT 0,
    position REAL DEFAULT 0,
    start_date TEXT DEFAULT '',
    end_date TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_gsc_sa_url ON audit_gsc_sa(run_id, url);

CREATE TABLE IF NOT EXISTS audit_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    detail TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_issues_kind ON audit_issues(run_id, kind);

CREATE TABLE IF NOT EXISTS audit_extract (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_extract_name ON audit_extract(run_id, name);

CREATE TABLE IF NOT EXISTS audit_hreflang (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    src_key TEXT NOT NULL,
    lang TEXT DEFAULT '',
    href TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_hreflang_src ON audit_hreflang(run_id, src_key);

CREATE TABLE IF NOT EXISTS audit_resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    page_key TEXT NOT NULL,
    kind TEXT DEFAULT '',
    url TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_resources ON audit_resources(run_id, kind);

CREATE TABLE IF NOT EXISTS audit_sitemap (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    src TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_sitemap ON audit_sitemap(run_id, url);

CREATE TABLE IF NOT EXISTS audit_html_stats (
    run_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    pages INTEGER DEFAULT 0,
    total INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_audit_html_stats ON audit_html_stats(run_id, kind);

CREATE TABLE IF NOT EXISTS audit_fragments (
    run_id INTEGER NOT NULL,
    src_key TEXT NOT NULL,
    dst_key TEXT NOT NULL,
    frag TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_fragments ON audit_fragments(run_id, dst_key);

CREATE TABLE IF NOT EXISTS audit_sitemap_file (
    run_id INTEGER NOT NULL,
    src TEXT DEFAULT '',
    size INTEGER DEFAULT 0,
    urls INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_queue (
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    depth INTEGER DEFAULT 0,
    PRIMARY KEY (run_id, url)
);
"""

STATS_DEFAULT = {
    "urls": 0, "errors": 0, "issues": 0, "high": 0, "mid": 0, "low": 0, "avg_ms": 0,
}


class AuditStore:
    """审计数据访问层。每次抓取一个 run_id，表名与关键词库共存不冲突。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else library_data_dir() / "library.db"
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()
        self._pending = 0

    # v3.6 起追加的列：老库自动补，不重建
    EXTRA_COLUMNS = {
        "rendered": "INTEGER DEFAULT 0",
        "canonical_count": "INTEGER DEFAULT 0",
        "is_amp": "INTEGER DEFAULT 0",
        "amp_link": "TEXT DEFAULT ''",
        "res_blocked": "INTEGER DEFAULT 0",
        "res_blocked_sample": "TEXT DEFAULT ''",
        "tw_title": "TEXT DEFAULT ''",
        "tw_description": "TEXT DEFAULT ''",
        "isr_desc_changed": "INTEGER DEFAULT 0",
        "next_prev": "TEXT DEFAULT ''",
        "meta_keywords": "TEXT DEFAULT ''",
        "kw_count": "INTEGER DEFAULT 0",
        "js_errors": "INTEGER DEFAULT 0",
        "js_error_text": "TEXT DEFAULT ''",
        "js_files": "INTEGER DEFAULT 0",
        "css_files": "INTEGER DEFAULT 0",
        "pdf_pages": "INTEGER DEFAULT 0",
        "throttled": "INTEGER DEFAULT 0",
        "viewport": "TEXT DEFAULT ''",
        "forms": "INTEGER DEFAULT 0",
        "inputs_unlabeled": "INTEGER DEFAULT 0",
        "iframes": "INTEGER DEFAULT 0",
        "iframe_no_title": "INTEGER DEFAULT 0",
        "buttons_empty": "INTEGER DEFAULT 0",
        "simhash": "INTEGER DEFAULT 0",
        "minhash": "BLOB",
        "det_lang": "TEXT DEFAULT ''",
        "readability": "REAL DEFAULT 0",
        "grade": "REAL DEFAULT 0",
        "misspellings": "INTEGER DEFAULT 0",
        "misspell_words": "TEXT DEFAULT ''",
        "sd_types": "TEXT DEFAULT ''",
        "sd_errors": "INTEGER DEFAULT 0",
        "sd_error_text": "TEXT DEFAULT ''",
        "axe_violations": "INTEGER DEFAULT 0",
        "axe_impact": "TEXT DEFAULT ''",
        "axe_rules": "TEXT DEFAULT ''",
        "title_count": "INTEGER DEFAULT 0",
        "sec_hsts": "INTEGER DEFAULT 0",
        "sec_csp": "INTEGER DEFAULT 0",
        "sec_xfo": "INTEGER DEFAULT 0",
        "sec_xcto": "INTEGER DEFAULT 0",
        "sec_referrer": "INTEGER DEFAULT 0",
        "og_missing": "INTEGER DEFAULT 0",
        "og_incomplete": "INTEGER DEFAULT 0",
        "tw_missing": "INTEGER DEFAULT 0",
        "tw_incomplete": "INTEGER DEFAULT 0",
        "lorem": "INTEGER DEFAULT 0",
        "has_head": "INTEGER DEFAULT 1",
        "has_body": "INTEGER DEFAULT 1",
        "doctype_ok": "INTEGER DEFAULT 1",
        "has_charset": "INTEGER DEFAULT 1",
        "title_outside_head": "INTEGER DEFAULT 0",
        "canonical_outside_head": "INTEGER DEFAULT 0",
        "canonical_relative": "INTEGER DEFAULT 0",
        "canonical_fragment": "INTEGER DEFAULT 0",
        "next_url": "TEXT DEFAULT ''",
        "prev_url": "TEXT DEFAULT ''",
        "next_count": "INTEGER DEFAULT 0",
        "prev_count": "INTEGER DEFAULT 0",
        "og_outside_head": "INTEGER DEFAULT 0",
        "og_image": "TEXT DEFAULT ''",
        "og_image_relative": "INTEGER DEFAULT 0",
        "og_image_status": "INTEGER DEFAULT 0",
        "og_image_size": "INTEGER DEFAULT 0",
        "og_image_w": "INTEGER DEFAULT 0",
        "og_image_h": "INTEGER DEFAULT 0",
        "js_links": "INTEGER DEFAULT 0",
        "unsafe_blank": "INTEGER DEFAULT 0",
        "ids": "TEXT DEFAULT ''",
        "h1_img_alt": "INTEGER DEFAULT 0",
        "js_text": "INTEGER DEFAULT 0",
        "unavail_after": "INTEGER DEFAULT 0",
        "img_no_dim": "INTEGER DEFAULT 0",
        "h_jump": "INTEGER DEFAULT 0",
        "h1_len": "INTEGER DEFAULT 0",
        "h2_len": "INTEGER DEFAULT 0",
        "alt_max": "INTEGER DEFAULT 0",
        "head_text": "TEXT DEFAULT ''",
        "img_big": "INTEGER DEFAULT 0",
        "img_big_kb": "INTEGER DEFAULT 0",
        "og_title": "TEXT DEFAULT ''",
        "og_description": "TEXT DEFAULT ''",
        "dup_h1": "INTEGER DEFAULT 0",
        "dup_h2": "INTEGER DEFAULT 0",
        "h1_first": "INTEGER DEFAULT 1",
        "head_first": "INTEGER DEFAULT 1",
        "hreflang_outside": "INTEGER DEFAULT 0",
        "forms_insecure": "INTEGER DEFAULT 0",
        "head_invalid": "INTEGER DEFAULT 0",
        "head_invalid_tags": "TEXT DEFAULT ''",
        "ctype_mismatch": "TEXT DEFAULT ''",
        "isr_title": "INTEGER DEFAULT 0",
        "isr_title_changed": "INTEGER DEFAULT 0",
        "isr_desc": "INTEGER DEFAULT 0",
        "isr_h1": "INTEGER DEFAULT 0",
        "isr_h1_changed": "INTEGER DEFAULT 0",
        "isr_canon": "INTEGER DEFAULT 0",
        "isr_canon_diff": "TEXT DEFAULT ''",
        "isr_noindex": "INTEGER DEFAULT 0",
        "isr_nofollow": "INTEGER DEFAULT 0",
        "title_px": "INTEGER DEFAULT 0",
        "desc_px": "INTEGER DEFAULT 0",
        "cdn": "TEXT DEFAULT ''",
        "redirect_hops": "INTEGER DEFAULT 0",
        "desc_count": "INTEGER DEFAULT 0",
        "desc_outside_head": "INTEGER DEFAULT 0",
        "head_tag_count": "INTEGER DEFAULT 0",
        "body_tag_count": "INTEGER DEFAULT 0",
        "body_before_html": "INTEGER DEFAULT 0",
        "canonical_bad_attrs": "INTEGER DEFAULT 0",
        "canonical_distinct": "INTEGER DEFAULT 0",
        "og_dup": "INTEGER DEFAULT 0",
        "tw_dup": "INTEGER DEFAULT 0",
        "tw_property": "INTEGER DEFAULT 0",
        "tw_outside_head": "INTEGER DEFAULT 0",
        "tw_image_relative": "INTEGER DEFAULT 0",
        "proto_rel": "INTEGER DEFAULT 0",
        "frag_meta": "INTEGER DEFAULT 0",
        "old_ajax": "INTEGER DEFAULT 0",
        "og_url": "TEXT DEFAULT ''",
        "tw_image": "TEXT DEFAULT ''",
        "tw_image_status": "INTEGER DEFAULT 0",
        "tw_image_size": "INTEGER DEFAULT 0",
        "tw_image_w": "INTEGER DEFAULT 0",
        "tw_image_h": "INTEGER DEFAULT 0",
        "og_image_type": "TEXT DEFAULT ''",
        "tw_image_type": "TEXT DEFAULT ''",
        "res_big": "INTEGER DEFAULT 0",
        "res_max_kb": "INTEGER DEFAULT 0",
        "assets_kb": "INTEGER DEFAULT 0",
        "is_amp": "INTEGER DEFAULT 0",
        "amp_boilerplate": "INTEGER DEFAULT 0",
        "amp_script": "INTEGER DEFAULT 0",
        "amp_custom": "INTEGER DEFAULT 0",
        "amp_img_no_dim": "INTEGER DEFAULT 0",
        "amp_inline_style": "INTEGER DEFAULT 0",
        "amp_on_handler": "INTEGER DEFAULT 0",
        "amp_bad_script": "INTEGER DEFAULT 0",
        "amp_link": "TEXT DEFAULT ''",
        "res_blocked": "INTEGER DEFAULT 0",
        "res_blocked_sample": "TEXT DEFAULT ''",
        "tw_title": "TEXT DEFAULT ''",
        "tw_description": "TEXT DEFAULT ''",
        "isr_desc_changed": "INTEGER DEFAULT 0",
        "xrobots": "TEXT DEFAULT ''",
    }

    def _migrate(self) -> None:
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(audit_pages)").fetchall()}
        for name, ddl in self.EXTRA_COLUMNS.items():
            if name not in cols:
                self.conn.execute(f"ALTER TABLE audit_pages ADD COLUMN {name} {ddl}")
        link_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(audit_links)").fetchall()}
        if "pos" not in link_cols:
            self.conn.execute("ALTER TABLE audit_links ADD COLUMN pos TEXT DEFAULT ''")

    # ---------------- 运行记录 ----------------
    def create_run(self, site: str, options: dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO audit_runs (site, started_at, status, options_json) VALUES (?,?,?,?)",
            (site, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "running",
             json.dumps(options, ensure_ascii=False)),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def finish_run(self, run_id: int, status: str, stats: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE audit_runs SET finished_at=?, status=?, stats_json=? WHERE id=?",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), status,
             json.dumps(stats, ensure_ascii=False), run_id),
        )
        self.conn.commit()

    def runs(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM audit_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["stats"] = json.loads(d.pop("stats_json") or "{}")
            except Exception:
                d["stats"] = {}
            out.append(d)
        return out

    def latest_run(self) -> dict[str, Any] | None:
        rows = self.runs(1)
        return rows[0] if rows else None

    def purge_run(self, run_id: int) -> None:
        for table in ("audit_pages", "audit_links", "audit_issues", "audit_extract",
                      "audit_hreflang", "audit_resources", "audit_queue"):
            self.conn.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
        self.conn.execute("DELETE FROM audit_runs WHERE id=?", (run_id,))
        self.conn.commit()

    # ---------------- 明细写入 ----------------
    def resume_run(self, run_id: int) -> None:
        """继续一次被中断的抓取：状态改回 running，清掉 finished_at。"""
        self.conn.execute(
            "UPDATE audit_runs SET status='running', finished_at='' WHERE id=?", (run_id,))
        self.conn.commit()

    # ---------------- 抓取队列（断点续抓） ----------------
    def add_queue(self, run_id: int, rows: Iterable[tuple[str, int]]) -> None:
        items = [(run_id, str(u), int(d)) for u, d in rows if u]
        if items:
            self.conn.executemany(
                "INSERT OR IGNORE INTO audit_queue (run_id, url, depth) VALUES (?,?,?)", items)

    def queue_rows(self, run_id: int) -> list[tuple[str, int]]:
        return [(r["url"], int(r["depth"] or 0)) for r in self.conn.execute(
            "SELECT url, depth FROM audit_queue WHERE run_id=? ORDER BY rowid", (run_id,))]

    def queue_count(self, run_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM audit_queue WHERE run_id=?", (run_id,)).fetchone()
        return int(row[0] if row else 0)

    def drop_queue(self, run_id: int, urls: Iterable[str]) -> None:
        items = [(run_id, str(u)) for u in urls if u]
        if items:
            self.conn.executemany(
                "DELETE FROM audit_queue WHERE run_id=? AND url=?", items)

    def unfinished_runs(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, site, started_at, status FROM audit_runs "
            "WHERE status IN ('running','stopped') ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def add_page(self, run_id: int, row: dict[str, Any]) -> None:
        row = dict(row)
        row["run_id"] = run_id
        cols = ",".join(row.keys())
        marks = ",".join("?" for _ in row)
        self.conn.execute(f"INSERT OR REPLACE INTO audit_pages ({cols}) VALUES ({marks})",
                          tuple(row.values()))
        self._pending += 1

    def add_html_stats(self, run_id: int, rows: Iterable[tuple[str, str, int, int]]) -> None:
        data = [(run_id, k, n, p, c) for k, n, p, c in rows]
        if data:
            self.conn.executemany(
                "INSERT INTO audit_html_stats (run_id, kind, name, pages, total) VALUES (?,?,?,?,?)",
                data)
            self._pending += 1

    def add_fragments(self, run_id: int, src_key: str, links: Iterable[dict[str, Any]]) -> None:
        rows = [(run_id, src_key, l["dst_key"], l["frag"]) for l in links if l.get("frag")]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_fragments (run_id, src_key, dst_key, frag) VALUES (?,?,?,?)",
                rows)
            self._pending += 1

    def add_sitemap(self, run_id: int, urls_in: Iterable[str], src: str = "") -> None:
        rows = [(run_id, str(u), src) for u in urls_in if u]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_sitemap (run_id, url, src) VALUES (?,?,?)", rows)
            self._pending += 1

    def add_links(self, run_id: int, src_key: str, links: Iterable[dict[str, Any]]) -> None:
        rows = [
            (run_id, src_key, str(l.get("dst_key", "")), str(l.get("anchor", ""))[:200],
             1 if l.get("nofollow") else 0, 1 if l.get("internal", True) else 0,
             str(l.get("pos", ""))[:20])
            for l in links if l.get("dst_key")
        ]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_links (run_id, src_key, dst_key, anchor, nofollow, internal, pos) "
                "VALUES (?,?,?,?,?,?,?)", rows)

    def add_external(self, run_id: int, src_key: str,
                     links: Iterable[dict[str, Any]]) -> None:
        rows = [
            (run_id, src_key, str(l.get("dst_url", ""))[:500], str(l.get("anchor", ""))[:200],
             1 if l.get("nofollow") else 0, str(l.get("rel", ""))[:100],
             str(l.get("pos", ""))[:20])
            for l in links if l.get("dst_url")
        ]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_external (run_id, src_key, dst_url, anchor, nofollow, rel, pos) "
                "VALUES (?,?,?,?,?,?,?)", rows)

    def clear_psi(self, run_id: int, strategy: str) -> None:
        self.conn.execute("DELETE FROM audit_psi WHERE run_id=? AND strategy=?",
                          (int(run_id), str(strategy)))

    def add_psi(self, run_id: int, url: str, strategy: str, m: dict) -> None:
        cols = ["performance", "accessibility", "seo", "best_practices",
                "fcp_ms", "lcp_ms", "cls", "tbt_ms", "si_ms", "tti_ms", "ttfb_ms",
                "field_lcp_ms", "field_cls", "field_inp_ms", "field_fid_ms",
                "field_ttfb_ms", "origin_lcp_ms", "origin_cls"]
        vals = [m.get(c) for c in cols]
        self.conn.execute(
            "INSERT INTO audit_psi (run_id, url, strategy, " + ",".join(cols) + ", error) "
            "VALUES (" + ",".join("?" for _ in range(len(cols) + 4)) + ")",
            (int(run_id), url, str(strategy), *vals, str(m.get("error", ""))[:300]))
        self._pending += 1

    def clear_gsc(self, run_id: int) -> None:
        self.conn.execute("DELETE FROM audit_gsc WHERE run_id=?", (int(run_id),))

    def add_gsc(self, run_id: int, url: str, site_url: str, row: dict) -> None:
        cols = ["status", "error", "summary", "coverage_state", "last_crawl", "days_since",
                "crawled_as", "crawl_allowed", "indexing_allowed", "page_fetch",
                "user_canonical", "google_canonical", "mobile_verdict", "mobile_issues",
                "amp_verdict", "amp_issues", "rich_verdict", "rich_types",
                "rich_errors", "rich_warnings", "raw_json"]
        vals = []
        for c in cols:
            v = row.get(c)
            if isinstance(v, str):
                v = v[:4000]
            vals.append(v)
        self.conn.execute(
            "INSERT INTO audit_gsc (run_id, url, site_url, " + ",".join(cols) + ") "
            "VALUES (" + ",".join("?" for _ in range(len(cols) + 3)) + ")",
            (int(run_id), url, site_url, *vals))
        self._pending += 1

    def clear_gsc_sa(self, run_id: int) -> None:
        self.conn.execute("DELETE FROM audit_gsc_sa WHERE run_id=?", (int(run_id),))

    def add_gsc_sa(self, run_id: int, url: str, site_url: str, m: dict,
                   start_date: str = "", end_date: str = "") -> None:
        self.conn.execute(
            "INSERT INTO audit_gsc_sa (run_id, url, site_url, clicks, impressions, "
            "ctr, position, start_date, end_date) VALUES (?,?,?,?,?,?,?,?,?)",
            (int(run_id), url, site_url, float(m.get("clicks") or 0),
             float(m.get("impressions") or 0), float(m.get("ctr") or 0),
             float(m.get("position") or 0), start_date, end_date))
        self._pending += 1

    def add_issue(self, run_id: int, url: str, kind: str, severity: str, detail: str = "") -> None:
        self.conn.execute(
            "INSERT INTO audit_issues (run_id, url, kind, severity, detail) VALUES (?,?,?,?,?)",
            (run_id, url, kind, severity, detail[:500]),
        )

    def add_resources(self, run_id: int, page_key: str,
                      items: Iterable[tuple[str, str]]) -> None:
        rows = [(run_id, page_key, str(kind)[:20], str(url)[:500]) for kind, url in items if url]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_resources (run_id, page_key, kind, url) VALUES (?,?,?,?)", rows)

    def resource_summary(self, run_id: int, kind: str = "", limit: int = 5000) -> list[dict[str, Any]]:
        sql = ("SELECT kind, url, COUNT(DISTINCT page_key) AS pages FROM audit_resources "
               "WHERE run_id=? ")
        args: list[Any] = [run_id]
        if kind:
            sql += "AND kind=? "
            args.append(kind)
        sql += "GROUP BY kind, url ORDER BY pages DESC, kind LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def add_hreflang(self, run_id: int, src_key: str, pairs: Iterable[tuple[str, str]]) -> None:
        rows = [(run_id, src_key, str(lang)[:20], str(href)[:500]) for lang, href in pairs if href]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_hreflang (run_id, src_key, lang, href) VALUES (?,?,?,?)", rows)

    def add_extract(self, run_id: int, url: str, items: Iterable[tuple[str, str]]) -> None:
        rows = [(run_id, url, str(name), str(value)[:2000]) for name, value in items]
        if rows:
            self.conn.executemany(
                "INSERT INTO audit_extract (run_id, url, name, value) VALUES (?,?,?,?)", rows)

    def extract_names(self, run_id: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT name FROM audit_extract WHERE run_id=? ORDER BY name", (run_id,))]

    def extract_rows(self, run_id: int, limit: int = 20000) -> list[dict[str, str]]:
        """按 URL 透视成一行一条，列名就是规则名，方便直接导出 Excel。"""
        out: dict[str, dict[str, str]] = {}
        order: list[str] = []
        for r in self.conn.execute(
                "SELECT url, name, value FROM audit_extract WHERE run_id=? ORDER BY id LIMIT ?",
                (run_id, limit * 5)):
            url = r["url"]
            if url not in out:
                out[url] = {"url": url}
                order.append(url)
            out[url][r["name"]] = r["value"]
        return [out[u] for u in order[:limit]]

    def set_inlinks(self, run_id: int) -> None:
        """抓完一次汇总内链数，供孤岛页、内链深度等规则使用。"""
        self.conn.execute(
            "UPDATE audit_pages SET inlinks = COALESCE(("
            "  SELECT COUNT(*) FROM audit_links l "
            "  WHERE l.run_id = audit_pages.run_id AND l.dst_key = audit_pages.key "
            "    AND l.internal = 1), 0) WHERE run_id = ?", (run_id,))
        self.conn.commit()

    def flush(self, force: bool = False) -> None:
        if force or self._pending >= 40:
            self.conn.commit()
            self._pending = 0

    # ---------------- 读取 ----------------
    def stats(self, run_id: int) -> dict[str, int]:
        c = self.conn
        total = c.execute("SELECT COUNT(*) FROM audit_pages WHERE run_id=?", (run_id,)).fetchone()[0]
        errors = c.execute(
            "SELECT COUNT(*) FROM audit_pages WHERE run_id=? AND (status >= 400 OR status = 0)",
            (run_id,)).fetchone()[0]
        high = c.execute("SELECT COUNT(*) FROM audit_issues WHERE run_id=? AND severity='高'",
                         (run_id,)).fetchone()[0]
        mid = c.execute("SELECT COUNT(*) FROM audit_issues WHERE run_id=? AND severity='中'",
                        (run_id,)).fetchone()[0]
        low = c.execute("SELECT COUNT(*) FROM audit_issues WHERE run_id=? AND severity='低'",
                        (run_id,)).fetchone()[0]
        avg_ms = c.execute("SELECT AVG(ms) FROM audit_pages WHERE run_id=? AND ms>0",
                           (run_id,)).fetchone()[0] or 0
        return {
            "urls": int(total), "errors": int(errors), "issues": int(high + mid + low),
            "high": int(high), "mid": int(mid), "low": int(low), "avg_ms": int(avg_ms),
        }

    def issue_groups(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT kind, severity, COUNT(*) AS n FROM audit_issues WHERE run_id=? "
            "GROUP BY kind, severity ORDER BY CASE severity WHEN '高' THEN 0 WHEN '中' THEN 1 "
            "ELSE 2 END, n DESC", (run_id,)).fetchall()
        return [dict(r) for r in rows]

    def urls_by_kind(self, run_id: int, kind: str, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT i.url, i.detail, p.status, p.title, p.depth, p.inlinks, p.ms, "
            "p.rendered, "
            "(SELECT COUNT(*) FROM audit_issues i2 "
            " WHERE i2.run_id = i.run_id AND i2.url = i.url) AS issues "
            "FROM audit_issues i LEFT JOIN audit_pages p "
            "  ON p.run_id = i.run_id AND p.url = i.url "
            "WHERE i.run_id=? AND i.kind=? ORDER BY p.depth DESC, i.id LIMIT ?",
            (run_id, kind, limit)).fetchall()
        return [dict(r) for r in rows]

    def pages(self, run_id: int, search: str = "", only_issue: bool = False,
              limit: int = 800) -> list[dict[str, Any]]:
        sql = ("SELECT p.url, p.status, p.title, p.title_len, p.meta_desc_len, p.h1_count, "
               "p.depth, p.inlinks, p.words, p.images, p.img_noalt, p.ms, p.canonical, "
               "p.robots, p.indexable, p.error, p.rendered, "
               "(SELECT COUNT(*) FROM audit_issues i WHERE i.run_id=p.run_id AND i.url=p.url) AS issues "
               "FROM audit_pages p WHERE p.run_id=? ")
        args: list[Any] = [run_id]
        if search:
            sql += "AND (p.url LIKE ? OR p.title LIKE ?) "
            args += [f"%{search}%", f"%{search}%"]
        if only_issue:
            sql += "AND EXISTS (SELECT 1 FROM audit_issues i WHERE i.run_id=p.run_id AND i.url=p.url) "
        sql += "ORDER BY p.depth, p.rowid LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def all_pages(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM audit_pages WHERE run_id=? ORDER BY depth, rowid", (run_id,)).fetchall()]

    def all_issues(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT url, kind, severity, detail FROM audit_issues WHERE run_id=? ORDER BY "
            "CASE severity WHEN '高' THEN 0 WHEN '中' THEN 1 ELSE 2 END, id", (run_id,)).fetchall()]

    def has_run(self, run_id: int) -> bool:
        return bool(self.conn.execute(
            "SELECT 1 FROM audit_runs WHERE id=?", (run_id,)).fetchone())

    def close(self) -> None:
        try:
            self.conn.commit()
            self.conn.close()
        except Exception:
            pass


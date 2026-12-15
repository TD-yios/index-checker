"""Seolink 外链资源库：抓取公共资源页、归类、入库。

背景：github.com/esncy/seolink 这个仓库本身只是 SKILL 客户端，真正的外链资源库
不在仓库里，而是由公开接口逐页吐出：

    GET http://www.emnn.net/seolink/data.php?p=<页>&dn=<域名>

每页 10 条，页面顶部写着（当前条数/总条数），例如「（10/21476）」。本模块负责：
1. 按页抓取 -> 解析 <a href> -> 还原成该域名专属的外链 URL；
2. 按 host / 参数特征粗分类（查询曝光型、目录站、WHOIS、AI 搜索等）；
3. 落进 library.db 的 backlink_resources 表，支持断点续抓。

注意：这 2 万多条里绝大多数是「?q=域名」这类查询页，打开只是让目标域名出现在
第三方面页面上（曝光），不等于拿到一条可传权重的外链。分类的意义就是让用户
自己决定要先跑哪一类，而不是把 2 万条当成 2 万条高权重外链。
"""
from __future__ import annotations

import sqlite3
import time
import threading
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib import parse, request

from .library import library_data_dir

DEFAULT_BASE = "http://www.emnn.net/seolink"
PAGE_SIZE = 10
DEFAULT_DOMAIN = "www.emnn.net"

# 查询/曝光型：参数里带 q/wd/query 之类，打开就是一次搜索
QUERY_HOSTS = {
    "baidu.com", "sogou.com", "so.com", "bing.com", "sm.cn", "chinaso.com",
    "toutiao.com", "so.toutiao.com", "n.cn", "metaso.cn", "kimi.com",
    "seo.chinaz.com", "seo.aizhan.com", "link.aizhan.com", "whois.aizhan.com",
    "alexa.com", "alexatool.com.cn", "alexano1.com", "alexasir.com", "alexaz.com",
}
# 目录 / 黄页 / 导航站：真正能留下条目的一类
DIRECTORY_HOSTS = {
    "souho.net", "hao6123.cn", "52hdl.cn", "wealink.com", "baike.com",
    "so.baike.com", "wangguai.com", "tvmao.com", "kankan.com", "114.org",
}
AI_HOSTS = {"metaso.cn", "n.cn", "kimi.com", "chat.baidu.com", "yuanbao.tencent.com"}


def _root(host: str) -> str:
    """取可注册域名的粗粒度形式：a.b.example.com.cn -> example.com.cn 级别的近似。"""
    parts = [p for p in (host or "").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    # 粗略处理二级后缀
    two = {"com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "co.jp", "com.hk", "com.tw"}
    if ".".join(parts[-2:]) in two:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def classify(url: str) -> str:
    """按 host 和查询参数粗分类，只求可用，不追求精确。"""
    try:
        parts = parse.urlsplit(url)
    except Exception:
        return "other"
    host = (parts.hostname or "").lower()
    root = _root(host)
    query = (parts.query or "").lower()
    if root in AI_HOSTS or host.endswith("metaso.cn"):
        return "ai_search"
    if root in QUERY_HOSTS:
        return "query"
    if root in DIRECTORY_HOSTS:
        return "directory"
    if "whois" in host or "whois" in query:
        return "whois"
    if any(k in query for k in ("q=", "wd=", "query=", "keyword=", "kw=")):
        return "query"
    return "other"


KIND_LABEL = {
    "query": "查询曝光",
    "directory": "目录/黄页",
    "ai_search": "AI 搜索",
    "whois": "WHOIS",
    "other": "其它",
}


def normalize_domain(target: str) -> str:
    """从任意输入里取出 hostname，保留 www.，去掉协议/路径/端口。"""
    raw = (target or "").strip()
    if not raw:
        return DEFAULT_DOMAIN
    if "://" not in raw:
        raw = "http://" + raw
    try:
        host = parse.urlsplit(raw).hostname or ""
    except Exception:
        return DEFAULT_DOMAIN
    host = host.strip().lower()
    if not host:
        return DEFAULT_DOMAIN
    if raw.startswith(("http://www.", "https://www.")) or raw.lower().startswith("www."):
        if not host.startswith("www."):
            host = "www." + host
    return host


class SeolinkError(RuntimeError):
    pass


class SeolinkClient:
    def __init__(self, base_url: str = DEFAULT_BASE, timeout: int = 25):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def page_url(self, page: int, domain: str) -> str:
        return f"{self.base_url}/data.php?" + parse.urlencode({"p": int(page), "dn": domain})

    def autorun_url(self, domain: str) -> str:
        return f"{self.base_url}/?" + parse.urlencode({"d": domain, "autorun": 1})

    def fetch_page(self, page: int, domain: str) -> tuple[list[dict], int]:
        """返回 (本页行, 总条数)。总条数解析不到时为 0。"""
        url = self.page_url(page, domain)
        req = request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36",
            "Accept": "text/html",
            "Referer": self.base_url + "/",
        })
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                html = resp.read().decode("utf-8", "replace")
        except Exception as exc:
            raise SeolinkError(f"第 {page} 页抓取失败：{exc}") from exc
        rows = parse_rows(html)
        return rows, parse_total(html)


def parse_rows(html: str) -> list[dict]:
    import re
    out = []
    for m in re.finditer(
        r'<span class="num">(\d+)</span>\s*</td>\s*<td>\s*<a[^>]*href="([^"]+)"',
        html or "",
    ):
        out.append({"row_no": int(m.group(1)), "url": unescape(m.group(2))})
    return out


def parse_total(html: str) -> int:
    import re
    m = re.search(r"（\s*\d+\s*/\s*(\d+)\s*）", html or "")
    return int(m.group(1)) if m else 0


class ResourceStore:
    """backlink_resources 表：和台账同一个 library.db。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else library_data_dir() / "library.db"
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS backlink_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_domain TEXT NOT NULL,
                url TEXT NOT NULL,
                host TEXT DEFAULT '',
                kind TEXT DEFAULT 'other',
                created_at TEXT NOT NULL,
                last_status TEXT DEFAULT 'pending',
                last_http INTEGER DEFAULT 0,
                last_run_at TEXT DEFAULT '',
                detail TEXT DEFAULT '',
                UNIQUE(target_domain, url)
            );
            CREATE INDEX IF NOT EXISTS idx_res_domain ON backlink_resources(target_domain);
            CREATE INDEX IF NOT EXISTS idx_res_kind ON backlink_resources(kind);
            CREATE INDEX IF NOT EXISTS idx_res_status ON backlink_resources(last_status);
            CREATE TABLE IF NOT EXISTS seolink_crawl (
                target_domain TEXT NOT NULL,
                page INTEGER NOT NULL,
                rows INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                crawled_at TEXT NOT NULL,
                PRIMARY KEY(target_domain, page)
            );
            """
        )
        self.conn.commit()

    def add_many(self, domain: str, rows: list[dict]) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        added = 0
        with self._lock:
            for row in rows:
                url = str(row.get("url") or "").strip()
                if not url.startswith("http"):
                    continue
                host = ""
                try:
                    host = (parse.urlsplit(url).hostname or "").lower()
                except Exception:
                    pass
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO backlink_resources"
                    "(target_domain, url, host, kind, created_at) VALUES(?,?,?,?,?)",
                    (domain, url, host, classify(url), now),
                )
                added += 1 if cur.rowcount else 0
            self.conn.commit()
        return added

    def crawled_pages(self, domain: str) -> set[int]:
        rows = self.conn.execute(
            "SELECT page FROM seolink_crawl WHERE target_domain=?", (domain,)
        ).fetchall()
        return {int(r["page"]) for r in rows}

    def mark_page(self, domain: str, page: int, rows: int, total: int) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO seolink_crawl(target_domain, page, rows, total, crawled_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(target_domain, page) DO UPDATE SET "
                "rows=excluded.rows, total=excluded.total, crawled_at=excluded.crawled_at",
                (domain, int(page), int(rows), int(total),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            self.conn.commit()

    def total_rows(self, domain: str) -> int:
        row = self.conn.execute(
            "SELECT MAX(total) AS t FROM seolink_crawl WHERE target_domain=?", (domain,)
        ).fetchone()
        return int(row["t"] or 0) if row else 0

    def pick_domain(self, raw: str) -> str:
        """带/不带 www 的写法都试一遍，返回库里有数据且条数最多的那个；都没有就返回原值。"""
        base = normalize_domain(raw)
        bare = base[4:] if base.startswith("www.") else base
        variants = [base, bare, "www." + bare]
        best, best_n = base, 0
        for cand in variants:
            row = self.conn.execute(
                "SELECT COUNT(*) AS n FROM backlink_resources WHERE target_domain=?", (cand,)
            ).fetchone()
            n = int(row["n"] or 0) if row else 0
            if n > best_n:
                best, best_n = cand, n
        return best

    def stats(self, domain: str) -> dict:
        out = {"total": 0, "pending": 0, "ok": 0, "fail": 0, "done": 0}
        for r in self.conn.execute(
            "SELECT last_status AS s, COUNT(*) AS n FROM backlink_resources "
            "WHERE target_domain=? GROUP BY last_status", (domain,)
        ):
            n = int(r["n"])
            out["total"] += n
            s = str(r["s"] or "pending")
            if s == "pending":
                out["pending"] += n
            elif s == "ok":
                out["ok"] += n
                out["done"] += n
            else:
                out["fail"] += n
                out["done"] += n
        return out

    def kind_stats(self, domain: str) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT kind, COUNT(*) AS n FROM backlink_resources WHERE target_domain=? "
            "GROUP BY kind ORDER BY n DESC", (domain,)
        ).fetchall()
        return [(str(r["kind"]), int(r["n"])) for r in rows]

    def items(self, domain: str, kind: str = "", status: str = "", limit: int = 500) -> list[dict]:
        sql = "SELECT * FROM backlink_resources WHERE target_domain=?"
        args: list = [domain]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if status:
            sql += " AND last_status=?"
            args.append(status)
        sql += " ORDER BY id LIMIT ?"
        args.append(int(limit))
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def pending_ids(self, domain: str, kind: str = "", limit: int = 0) -> list[int]:
        sql = "SELECT id FROM backlink_resources WHERE target_domain=? AND last_status='pending'"
        args: list = [domain]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY id"
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        return [int(r["id"]) for r in self.conn.execute(sql, args).fetchall()]

    def get(self, rid: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM backlink_resources WHERE id=?", (int(rid),)).fetchone()
        return dict(row) if row else None

    def mark_run(self, rid: int, status: str, http_code: int = 0, detail: str = "") -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE backlink_resources SET last_status=?, last_http=?, last_run_at=?, detail=? "
                "WHERE id=?",
                (status, int(http_code or 0), datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 (detail or "")[:300], int(rid)),
            )
            self.conn.commit()

    def reset_failed(self, domain: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                "UPDATE backlink_resources SET last_status='pending' "
                "WHERE target_domain=? AND last_status NOT IN ('pending','ok')", (domain,)
            )
            self.conn.commit()
            return int(cur.rowcount or 0)


def crawl(store: ResourceStore, domain: str, pages: list[int] | None = None,
          sleep: float = 0.6, on_progress=None, should_stop=None) -> dict:
    """逐页抓取，已抓过的页自动跳过。返回累计统计。"""
    client = SeolinkClient()
    done = store.crawled_pages(domain)
    total = store.total_rows(domain)
    page_list = pages or list(range(1, (total // PAGE_SIZE) + 2 if total else 1))
    added = 0
    fetched = 0
    for page in page_list:
        if should_stop and should_stop():
            break
        if page in done:
            continue
        try:
            rows, page_total = client.fetch_page(page, domain)
        except SeolinkError as exc:
            if on_progress:
                on_progress({"page": page, "error": str(exc), "added": added, "fetched": fetched})
            raise
        total = page_total or total
        added += store.add_many(domain, rows)
        store.mark_page(domain, page, len(rows), total)
        fetched += 1
        if on_progress:
            on_progress({"page": page, "rows": len(rows), "total": total,
                         "added": added, "fetched": fetched})
        if not rows:
            break
        time.sleep(sleep)
    return {"added": added, "fetched": fetched, "total": total,
            "stored": store.stats(domain)["total"]}
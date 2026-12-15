"""外链台账：记录我们在别人站点留下的链接，定期巡检是否还活着、是否被改成 nofollow。

设计取舍
- 只做「可验证」的事：抓取外链所在页面，判断页面里还有没有指向目标 URL 的链接、
  rel 里有没有 nofollow / sponsored / ugc、页面本身是不是 4xx/5xx。
- 不做自动提交：国内站点普遍要登录 + 验证码，批量群发属于链接作弊，风险大于收益；
  提交层只留「人工确认」，本模块不碰。
- 抓取复用 core.audit.fetcher（同一套 UA / 代理 / 证书策略），不另造轮子。
"""
from __future__ import annotations

import csv
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from .audit.fetcher import fetch
from .audit.options import CrawlOptions
from .library import library_data_dir

# 比对时忽略的跟踪参数：同一个落地页带不带这些参数，对 SEO 是同一条外链
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "from", "share_token", "ref", "referrer",
}

STATUS_OK = "ok"
STATUS_NOFOLLOW = "nofollow"
STATUS_MISSING = "missing"
STATUS_HTTP_ERROR = "http_error"
STATUS_ERROR = "error"
STATUS_UNCHECKED = "unchecked"

STATUS_LABEL = {
    STATUS_OK: "存活",
    STATUS_NOFOLLOW: "nofollow",
    STATUS_MISSING: "未找到链接",
    STATUS_HTTP_ERROR: "页面异常",
    STATUS_ERROR: "抓取失败",
    STATUS_UNCHECKED: "未巡检",
}

# 会让链接「不算权重」的 rel 值
WEIGHTLESS_REL = {"nofollow", "sponsored", "ugc"}


def _split(raw: str) -> tuple[str, str, str, str]:
    """返回 (scheme, host, path, query)，scheme 统一小写、path 去掉尾斜杠。"""
    s = (raw or "").strip()
    if not s:
        return "", "", "", ""
    if not s.lower().startswith(("http://", "https://")):
        s = "http://" + s
    parts = urlsplit(s)
    scheme = (parts.scheme or "http").lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    pairs.sort()
    return scheme, host, path, urlencode(pairs)


def url_key(raw: str) -> str:
    """用于比对的归一化键：忽略协议（http/https）、忽略跟踪参数。"""
    _scheme, host, path, query = _split(raw)
    return f"{host}{path}" + (f"?{query}" if query else "")


def normalize_range(raw: str) -> str:
    """入库前把 URL 补全成 http(s) 形式。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if not s.lower().startswith(("http://", "https://")):
        s = "https://" + s
    return s


def parse_links(html: str, base_url: str) -> list[dict]:
    """解析页面里所有 <a href>，返回 href / rel / anchor。解析失败返回空列表。"""
    if not html:
        return []
    try:
        from lxml import html as lhtml
    except Exception:
        return []
    try:
        doc = lhtml.fromstring(html)
    except Exception:
        return []
    out: list[dict] = []
    for el in doc.iter("a"):
        href = (el.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        try:
            absolute = urljoin(base_url, href)
        except Exception:
            continue
        if not absolute.lower().startswith(("http://", "https://")):
            continue
        rel = (el.get("rel") or "").lower().split()
        text = " ".join((el.text_content() or "").split())[:200]
        out.append({"href": absolute, "rel": rel, "anchor": text})
    return out


def find_backlink(links: list[dict], target_url: str) -> dict | None:
    """在页面链接里找目标；先精确匹配（忽略协议差异），再退一步按 host 命中。"""
    want = url_key(target_url)
    if not want:
        return None
    exact = [x for x in links if url_key(x["href"]) == want]
    if exact:
        # 优先返回可传递权重的那个（没有 nofollow）
        exact.sort(key=lambda x: 1 if WEIGHTLESS_REL & set(x["rel"]) else 0)
        return exact[0]
    return None


def check_backlink(page_url: str, target_url: str, options: CrawlOptions | None = None) -> dict:
    """抓外链所在页面，判断链接是否还在、是否 nofollow。"""
    page = normalize_range(page_url)
    target = normalize_range(target_url)
    res = {
        "status": STATUS_ERROR, "http": 0, "found": False, "nofollow": False,
        "rel": "", "anchor": "", "final_url": "", "detail": "", "elapsed_ms": 0,
    }
    if not page or not target:
        res["detail"] = "外链页面或目标 URL 为空"
        return res

    opts = options or CrawlOptions(max_urls=1, timeout=20, only_html=True)
    try:
        got = fetch(page, opts)
    except Exception as exc:  # 网络层异常（DNS/连接/证书）
        res["detail"] = f"{type(exc).__name__}: {exc}"
        return res

    res["http"] = int(got.status or 0)
    res["final_url"] = got.final_url or got.url or page
    res["elapsed_ms"] = int(got.elapsed_ms or 0)
    if not got.status:
        res["detail"] = got.error or "没有拿到 HTTP 状态码"
        return res
    if got.status >= 400:
        res["status"] = STATUS_HTTP_ERROR
        res["detail"] = f"页面返回 HTTP {got.status}"
        return res
    if got.error:
        res["detail"] = got.error
        return res
    if not got.is_html:
        res["detail"] = f"不是 HTML：{got.content_type or '未知类型'}"
        return res

    charset = (got.charset or "utf-8").lower()
    try:
        html = got.body.decode(charset, "replace")
    except LookupError:
        html = got.body.decode("utf-8", "replace")

    links = parse_links(html, res["final_url"])
    hit = find_backlink(links, target)
    if hit is None:
        res["status"] = STATUS_MISSING
        res["detail"] = f"页面共 {len(links)} 条链接，没有一条指向目标"
        return res

    rel = " ".join(hit["rel"])
    nofollow = bool(WEIGHTLESS_REL & set(hit["rel"]))
    res.update({
        "found": True,
        "nofollow": nofollow,
        "rel": rel,
        "anchor": hit["anchor"],
        "status": STATUS_NOFOLLOW if nofollow else STATUS_OK,
        "detail": f"命中链接（锚文本：{hit['anchor'] or '空'}）" + (f"，rel={rel}" if rel else ""),
    })
    return res


class BacklinkStore:
    """外链台账的 SQLite 存储。表建在与关键词库同一个 library.db 里（不同表）。"""

    def __init__(self, path: Path | None = None):
        # 和关键词库共用一个 library.db：一个工具一个数据文件，备份/迁移不会漏表。
        self.path = Path(path) if path else library_data_dir() / "library.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")   # 与 KeywordLibrary 一致，读写不互相卡死
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.migration_error = ""
        self._init_schema()
        self._migrate_legacy()

    def _migrate_legacy(self) -> None:
        """把早期独立库 backlinks.db 的数据并进 library.db，成功后把旧文件改名留档。"""
        legacy = self.path.parent / "backlinks.db"
        try:
            if not legacy.exists() or legacy.resolve() == self.path.resolve():
                return
        except Exception:
            return
        try:
            self.conn.execute("ATTACH DATABASE ? AS legacy_db", (str(legacy),))
            tables = {
                str(r[0]) for r in self.conn.execute(
                    "SELECT name FROM legacy_db.sqlite_master WHERE type='table'"
                )
            }
            if "backlinks" in tables:
                self.conn.execute(
                    "INSERT OR IGNORE INTO backlinks(id, site, page_url, target_url, anchor, note, "
                    "created_at, last_check_at, last_status, last_http, last_detail, last_nofollow) "
                    "SELECT id, site, page_url, target_url, anchor, note, created_at, last_check_at, "
                    "last_status, last_http, last_detail, last_nofollow FROM legacy_db.backlinks"
                )
            if "backlink_checks" in tables:
                self.conn.execute(
                    "INSERT OR IGNORE INTO backlink_checks(id, item_id, checked_at, status, http, "
                    "nofollow, anchor, final_url, detail, elapsed_ms) "
                    "SELECT id, item_id, checked_at, status, http, nofollow, anchor, final_url, "
                    "detail, elapsed_ms FROM legacy_db.backlink_checks"
                )
            self.conn.commit()
            self.conn.execute("DETACH DATABASE legacy_db")
        except Exception as exc:
            self.migration_error = f"{type(exc).__name__}: {exc}"
            try:
                self.conn.execute("DETACH DATABASE legacy_db")
            except Exception:
                pass
            return
        try:
            legacy.rename(legacy.with_name("backlinks.db.migrated"))
        except Exception:
            pass

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS backlinks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site TEXT NOT NULL DEFAULT '',
                page_url TEXT NOT NULL,
                target_url TEXT NOT NULL,
                anchor TEXT DEFAULT '',
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                last_check_at TEXT DEFAULT '',
                last_status TEXT DEFAULT 'unchecked',
                last_http INTEGER DEFAULT 0,
                last_detail TEXT DEFAULT '',
                last_nofollow INTEGER DEFAULT 0,
                UNIQUE(page_url, target_url)
            );
            CREATE INDEX IF NOT EXISTS idx_backlinks_status ON backlinks(last_status);
            CREATE TABLE IF NOT EXISTS backlink_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                checked_at TEXT NOT NULL,
                status TEXT NOT NULL,
                http INTEGER DEFAULT 0,
                nofollow INTEGER DEFAULT 0,
                anchor TEXT DEFAULT '',
                final_url TEXT DEFAULT '',
                detail TEXT DEFAULT '',
                elapsed_ms INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_checks_item ON backlink_checks(item_id, checked_at);
            """
        )
        self.conn.commit()

    # ---------- 台账 ----------
    def add(self, site: str, page_url: str, target_url: str,
            anchor: str = "", note: str = "") -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO backlinks(site, page_url, target_url, anchor, note, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (site.strip(), normalize_range(page_url), normalize_range(target_url),
                 anchor.strip(), note.strip(), now),
            )
            self.conn.commit()
            if cur.lastrowid:
                return int(cur.lastrowid)
            row = self.conn.execute(
                "SELECT id FROM backlinks WHERE page_url=? AND target_url=?",
                (normalize_range(page_url), normalize_range(target_url)),
            ).fetchone()
            return int(row["id"]) if row else 0

    def update(self, item_id: int, **fields) -> None:
        allowed = {"site", "page_url", "target_url", "anchor", "note"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        sql = "UPDATE backlinks SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?"
        with self._lock:
            self.conn.execute(sql, (*sets.values(), int(item_id)))
            self.conn.commit()

    def delete(self, ids: list[int]) -> int:
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        with self._lock:
            cur = self.conn.execute(f"DELETE FROM backlinks WHERE id IN ({marks})", [int(i) for i in ids])
            self.conn.execute(f"DELETE FROM backlink_checks WHERE item_id IN ({marks})", [int(i) for i in ids])
            self.conn.commit()
            return int(cur.rowcount or 0)

    def items(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM backlinks ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def get(self, item_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM backlinks WHERE id=?", (int(item_id),)).fetchone()
        return dict(row) if row else None

    def summary(self) -> dict:
        rows = self.conn.execute(
            "SELECT last_status AS s, COUNT(*) AS n FROM backlinks GROUP BY last_status"
        ).fetchall()
        out = {"total": 0, "ok": 0, "nofollow": 0, "bad": 0, "unchecked": 0}
        for r in rows:
            n = int(r["n"])
            out["total"] += n
            s = str(r["s"] or STATUS_UNCHECKED)
            if s == STATUS_OK:
                out["ok"] += n
            elif s == STATUS_NOFOLLOW:
                out["nofollow"] += n
            elif s == STATUS_UNCHECKED:
                out["unchecked"] += n
            else:
                out["bad"] += n
        return out

    def save_check(self, item_id: int, res: dict) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self.conn.execute(
                "INSERT INTO backlink_checks(item_id, checked_at, status, http, nofollow, anchor, "
                "final_url, detail, elapsed_ms) VALUES(?,?,?,?,?,?,?,?,?)",
                (int(item_id), now, res.get("status", STATUS_ERROR), int(res.get("http") or 0),
                 1 if res.get("nofollow") else 0, res.get("anchor", ""), res.get("final_url", ""),
                 res.get("detail", ""), int(res.get("elapsed_ms") or 0)),
            )
            self.conn.execute(
                "UPDATE backlinks SET last_check_at=?, last_status=?, last_http=?, last_detail=?, "
                "last_nofollow=? WHERE id=?",
                (now, res.get("status", STATUS_ERROR), int(res.get("http") or 0),
                 res.get("detail", ""), 1 if res.get("nofollow") else 0, int(item_id)),
            )
            self.conn.commit()

    def history(self, item_id: int, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM backlink_checks WHERE item_id=? ORDER BY id DESC LIMIT ?",
            (int(item_id), int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]

    # ---------- CSV ----------
    def export_csv(self, path: str | Path) -> int:
        rows = self.items()
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["站点", "外链页面", "目标 URL", "锚文本", "状态", "HTTP", "上次巡检", "备注"])
            for r in rows:
                w.writerow([
                    r["site"], r["page_url"], r["target_url"], r["anchor"],
                    STATUS_LABEL.get(r["last_status"], r["last_status"]),
                    r["last_http"], r["last_check_at"], r["note"],
                ])
        return len(rows)

    def import_csv(self, path: str | Path) -> int:
        """CSV 四列起：站点, 外链页面, 目标 URL, 锚文本（可省略表头）。"""
        added = 0
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                if not row or len(row) < 3:
                    continue
                site, page, target = row[0].strip(), row[1].strip(), row[2].strip()
                anchor = row[3].strip() if len(row) > 3 else ""
                if not page.startswith("http"):
                    continue
                if self.add(site, page, target, anchor):
                    added += 1
        return added

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
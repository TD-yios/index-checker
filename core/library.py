from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit, urlunsplit

from .config import normalize_domain


def library_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / "IndexChecker"
    p.mkdir(parents=True, exist_ok=True)
    return p


def normalize_target_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        raise ValueError("目标 URL 为空")
    if "://" not in s:
        s = "https://" + s
    parts = urlsplit(s)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("只支持 http / https 网址")
    host = (parts.hostname or "").strip(".").lower()
    if not host or "." not in host:
        raise ValueError("网址缺少有效域名")
    if any(ch.isspace() for ch in host):
        raise ValueError("域名中不能有空格")
    netloc = parts.netloc
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), netloc, path, parts.query, parts.fragment))


class KeywordLibrary:
    """本地关键词库：品牌 + 关键词 + 目标 URL + 最近查询状态。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else library_data_dir() / "library.db"
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                keyword TEXT NOT NULL,
                target_url TEXT NOT NULL,
                target_domain TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_query_at TEXT DEFAULT '',
                last_status TEXT DEFAULT 'pending',
                last_summary TEXT DEFAULT '',
                last_engine TEXT DEFAULT '',
                UNIQUE(brand, keyword)
            );
            CREATE INDEX IF NOT EXISTS idx_keywords_brand ON keywords(brand);
            CREATE INDEX IF NOT EXISTS idx_keywords_status ON keywords(last_status);
            CREATE TABLE IF NOT EXISTS brands (
                brand TEXT PRIMARY KEY,
                target_url TEXT NOT NULL DEFAULT '',
                target_domain TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS query_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT DEFAULT '',
                status TEXT DEFAULT 'running',
                keyword_count INTEGER DEFAULT 0,
                engine_count INTEGER DEFAULT 0,
                task_count INTEGER DEFAULT 0,
                output_dir TEXT DEFAULT '',
                engines TEXT DEFAULT '',
                note TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS query_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                library_id INTEGER DEFAULT 0,
                brand TEXT DEFAULT '',
                keyword TEXT DEFAULT '',
                target_url TEXT DEFAULT '',
                engine TEXT DEFAULT '',
                engine_label TEXT DEFAULT '',
                status TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                hit_count INTEGER DEFAULT 0,
                first_page TEXT DEFAULT '',
                first_rank TEXT DEFAULT '',
                natural_first_page TEXT DEFAULT '',
                natural_global_rank TEXT DEFAULT '',
                checked_at TEXT DEFAULT '',
                UNIQUE(run_id, brand, keyword, engine)
            );
            CREATE INDEX IF NOT EXISTS idx_query_results_run ON query_results(run_id);
            CREATE INDEX IF NOT EXISTS idx_query_results_keyword ON query_results(brand, keyword);
            CREATE INDEX IF NOT EXISTS idx_query_runs_started ON query_runs(started_at);
            """
        )
        self.conn.commit()
        self._seed_brands_from_keywords()

    def _seed_brands_from_keywords(self) -> None:
        """旧库升级：按关键词里已有的品牌补建品牌记录，URL 取该品牌第一条关键词。

        品牌表是新增的，老用户库里只有关键词；这里补齐后界面才能按品牌改 URL。
        """
        rows = self.conn.execute(
            "SELECT k.brand AS brand, k.target_url AS target_url "
            "FROM keywords k JOIN ("
            "  SELECT brand, MIN(id) AS first_id FROM keywords GROUP BY brand"
            ") f ON k.id = f.first_id"
        ).fetchall()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for row in rows:
            brand = str(row["brand"] or "").strip()
            if not brand:
                continue
            exists = self.conn.execute(
                "SELECT 1 FROM brands WHERE lower(brand)=lower(?)", (brand,)
            ).fetchone()
            if exists:
                continue
            url = ""
            try:
                if row["target_url"]:
                    url = normalize_target_url(str(row["target_url"]))
            except Exception:
                url = ""
            self.conn.execute(
                "INSERT OR IGNORE INTO brands(brand, target_url, target_domain, created_at) "
                "VALUES(?,?,?,?)",
                (brand, url, normalize_domain(url) if url else "", now),
            )
        self.conn.commit()

    def get_meta(self, key: str) -> str:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return str(row[0]) if row else ""

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        self.conn.commit()

    def all(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM keywords ORDER BY brand COLLATE NOCASE, keyword COLLATE NOCASE"
        ).fetchall()
        return [dict(r) for r in rows]

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM keywords").fetchone()[0])

    # ---------------- 品牌 ----------------
    def brands(self) -> list[dict[str, Any]]:
        """品牌列表，带品牌级目标 URL 和关键词数量。"""
        rows = self.conn.execute(
            "SELECT b.brand, b.target_url, b.target_domain, b.created_at, "
            "(SELECT COUNT(*) FROM keywords k WHERE lower(k.brand)=lower(b.brand)) AS keyword_count "
            "FROM brands b ORDER BY b.brand COLLATE NOCASE"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_brand(self, brand: str) -> dict[str, Any] | None:
        brand = (brand or "").strip()
        if not brand:
            return None
        row = self.conn.execute(
            "SELECT * FROM brands WHERE lower(brand)=lower(?)", (brand,)
        ).fetchone()
        return dict(row) if row else None

    def brand_url(self, brand: str) -> str:
        row = self.conn.execute(
            "SELECT target_url FROM brands WHERE lower(brand)=lower(?)",
            ((brand or "").strip(),),
        ).fetchone()
        return str(row["target_url"] or "") if row else ""

    def upsert_brand(self, brand: str, target_url: str) -> dict[str, Any]:
        """新建品牌，或更新已有品牌的目标 URL。

        更新 URL 时，只同步仍在用旧品牌 URL 的关键词；单独改过 URL 的关键词保持原样。
        """
        brand = (brand or "").strip()
        if not brand:
            raise ValueError("品牌不能为空")
        url = normalize_target_url(target_url)
        domain = normalize_domain(url)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = self.conn.execute(
            "SELECT brand, target_url FROM brands WHERE lower(brand)=lower(?)", (brand,)
        ).fetchone()
        if row:
            old_url = str(row["target_url"] or "")
            self.conn.execute(
                "UPDATE brands SET target_url=?, target_domain=? WHERE lower(brand)=lower(?)",
                (url, domain, brand),
            )
            if old_url and old_url != url:
                self.conn.execute(
                    "UPDATE keywords SET target_url=?, target_domain=? "
                    "WHERE lower(brand)=lower(?) AND target_url=?",
                    (url, domain, brand, old_url),
                )
            self.conn.commit()
            brand_name = str(row["brand"])
        else:
            self.conn.execute(
                "INSERT INTO brands(brand, target_url, target_domain, created_at) VALUES(?,?,?,?)",
                (brand, url, domain, now),
            )
            self.conn.commit()
            brand_name = brand
        return self.get_brand(brand_name) or {
            "brand": brand_name, "target_url": url, "target_domain": domain,
        }

    def get(self, record_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM keywords WHERE id=?", (int(record_id),)).fetchone()
        return dict(row) if row else None

    def add(self, brand: str, keyword: str, target_url: str = "") -> dict[str, Any]:
        brand = (brand or "").strip()
        keyword = (keyword or "").strip()
        if not brand:
            raise ValueError("品牌不能为空")
        if not keyword:
            raise ValueError("关键词不能为空")
        raw_url = (target_url or "").strip()
        if raw_url:
            url = normalize_target_url(raw_url)
        else:
            url = self.brand_url(brand)
            if not url:
                raise ValueError("该品牌还没有目标 URL，请先在品牌里添加")
        domain = normalize_domain(url)
        duplicate = self.conn.execute(
            "SELECT id FROM keywords WHERE lower(brand)=lower(?) AND lower(keyword)=lower(?)",
            (brand, keyword),
        ).fetchone()
        if duplicate:
            raise ValueError("同品牌下已存在这个关键词")
        # 关键词自己带了 URL，但品牌还没登记时，顺手把品牌建出来
        if raw_url and not self.brand_url(brand):
            self.upsert_brand(brand, url)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            cur = self.conn.execute(
                "INSERT INTO keywords(brand, keyword, target_url, target_domain, created_at) "
                "VALUES(?,?,?,?,?)",
                (brand, keyword, url, domain, now),
            )
            self.conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError("同品牌下已存在这个关键词") from exc
        record = self.get(int(cur.lastrowid))
        assert record is not None
        return record

    def add_many(self, entries: Iterable[dict[str, Any]]) -> int:
        added = 0
        for item in entries:
            try:
                self.add(item.get("brand", ""), item.get("keyword", ""), item.get("target_url", ""))
                added += 1
            except Exception:
                continue
        return added

    def update_url(self, record_id: int, target_url: str) -> None:
        url = normalize_target_url(target_url)
        domain = normalize_domain(url)
        self.conn.execute(
            "UPDATE keywords SET target_url=?, target_domain=? WHERE id=?",
            (url, domain, int(record_id)),
        )
        self.conn.commit()

    def update_record(self, record_id: int, brand: str, keyword: str, target_url: str) -> None:
        """完整编辑一条关键词记录，品牌、关键词、目标 URL 都可改。"""
        brand = (brand or "").strip()
        keyword = (keyword or "").strip()
        if not brand:
            raise ValueError("品牌不能为空")
        if not keyword:
            raise ValueError("关键词不能为空")
        raw_url = (target_url or "").strip()
        if raw_url:
            url = normalize_target_url(raw_url)
        else:
            url = self.brand_url(brand)
            if not url:
                raise ValueError("该品牌还没有目标 URL，请先在品牌里添加")
        domain = normalize_domain(url)
        duplicate = self.conn.execute(
            "SELECT id FROM keywords "
            "WHERE lower(brand)=lower(?) AND lower(keyword)=lower(?) AND id<>?",
            (brand, keyword, int(record_id)),
        ).fetchone()
        if duplicate:
            raise ValueError("同品牌下已存在这个关键词")
        try:
            self.conn.execute(
                "UPDATE keywords SET brand=?, keyword=?, target_url=?, target_domain=? WHERE id=?",
                (brand, keyword, url, domain, int(record_id)),
            )
            self.conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError("同品牌下已存在这个关键词") from exc

    def rename_brand(self, old_brand: str, new_brand: str, merge: bool = False) -> tuple[int, int]:
        """重命名品牌；目标品牌已存在时可选择合并。

        返回 (移动的关键词数, 合并时删除的重复关键词数)。merge=False 时，
        如果目标品牌下已有同名关键词会抛 ValueError，避免静默丢数据。
        """
        old_brand = (old_brand or "").strip()
        new_brand = (new_brand or "").strip()
        if not old_brand:
            raise ValueError("原品牌为空")
        if not new_brand:
            raise ValueError("新品牌不能为空")
        if old_brand == new_brand:
            return 0, 0
        rows = self.conn.execute(
            "SELECT * FROM keywords WHERE brand=?", (old_brand,)
        ).fetchall()
        if not rows:
            # 只建了品牌、还没关键词时也允许改名
            if self.get_brand(old_brand):
                if self.get_brand(new_brand):
                    raise ValueError("目标品牌已存在，空品牌不能合并，请换个名称")
                self._move_brand_record(old_brand, new_brand)
                return 0, 0
            raise ValueError("原品牌下没有关键词")
        conflicts = self.conn.execute(
            "SELECT keyword FROM keywords WHERE lower(brand)=lower(?) "
            "AND lower(keyword) IN ("
            "SELECT lower(keyword) FROM keywords WHERE brand=?"
            ")",
            (new_brand, old_brand),
        ).fetchall()
        if conflicts and not merge:
            names = "、".join(str(r["keyword"]) for r in conflicts[:5])
            more = " 等" if len(conflicts) > 5 else ""
            raise ValueError(f"目标品牌下已有同名关键词：{names}{more}，请选择合并")

        moved = 0
        merged = 0
        try:
            with self.conn:
                for row in rows:
                    duplicate = self.conn.execute(
                        "SELECT id FROM keywords WHERE lower(brand)=lower(?) "
                        "AND lower(keyword)=lower(?) AND id<>?",
                        (new_brand, row["keyword"], int(row["id"])),
                    ).fetchone()
                    if duplicate:
                        if not merge:
                            raise ValueError("目标品牌下已有同名关键词")
                        self.conn.execute("DELETE FROM keywords WHERE id=?", (int(row["id"]),))
                        merged += 1
                        continue
                    self.conn.execute(
                        "UPDATE keywords SET brand=? WHERE id=?",
                        (new_brand, int(row["id"])),
                    )
                    moved += 1
        except sqlite3.IntegrityError as exc:
            raise ValueError("品牌重命名失败：目标品牌存在重复关键词") from exc
        self._move_brand_record(old_brand, new_brand)
        return moved, merged

    def _move_brand_record(self, old_brand: str, new_brand: str) -> None:
        """关键词搬完后，同步品牌表：目标品牌已存在则合并，否则改名。"""
        old_row = self.conn.execute(
            "SELECT brand, target_url FROM brands WHERE lower(brand)=lower(?)", (old_brand,)
        ).fetchone()
        if not old_row:
            return
        new_row = self.conn.execute(
            "SELECT brand, target_url FROM brands WHERE lower(brand)=lower(?)", (new_brand,)
        ).fetchone()
        if new_row:
            if not str(new_row["target_url"] or "") and str(old_row["target_url"] or ""):
                url = str(old_row["target_url"])
                self.conn.execute(
                    "UPDATE brands SET target_url=?, target_domain=? WHERE lower(brand)=lower(?)",
                    (url, normalize_domain(url), new_brand),
                )
            self.conn.execute("DELETE FROM brands WHERE lower(brand)=lower(?)", (old_brand,))
        else:
            self.conn.execute(
                "UPDATE brands SET brand=? WHERE lower(brand)=lower(?)", (new_brand, old_brand)
            )
        self.conn.commit()

    def delete(self, record_ids: Iterable[int]) -> int:
        ids = [int(x) for x in record_ids]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        self.conn.execute(f"DELETE FROM keywords WHERE id IN ({placeholders})", ids)
        self.conn.commit()
        return len(ids)

    def mark_status(self, record_ids: Iterable[int], status: str) -> None:
        ids = [int(x) for x in record_ids]
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        self.conn.execute(
            f"UPDATE keywords SET last_status=? WHERE id IN ({placeholders})",
            [status, *ids],
        )
        self.conn.commit()

    def reset_stale_running(self) -> int:
        """上次进程异常退出时，库里的“查询中”会永久卡住；启动时恢复为待查。"""
        cur = self.conn.execute(
            "UPDATE keywords SET last_status='pending', last_summary='上次查询未完成' "
            "WHERE last_status='running'"
        )
        self.conn.commit()
        return int(cur.rowcount or 0)

    def record_result(self, record_id: int | None, status: str, summary: str, engine: str) -> None:
        if not record_id:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            "UPDATE keywords SET last_query_at=?, last_status=?, last_summary=?, last_engine=? WHERE id=?",
            (now, status, summary, engine, int(record_id)),
        )
        self.conn.commit()

    # ---------------- 查询历史 ----------------
    def start_query_run(self, keyword_count: int, engine_count: int,
                        task_count: int, output_dir: str,
                        engines: Iterable[str]) -> int:
        """开始一批查询，返回 run_id；后续每条 task_done 都挂到这个批次。"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.execute(
            "INSERT INTO query_runs(started_at, status, keyword_count, engine_count, "
            "task_count, output_dir, engines) VALUES(?,?,?,?,?,?,?)",
            (now, "running", int(keyword_count), int(engine_count), int(task_count),
             str(output_dir or ""), json.dumps(list(engines), ensure_ascii=False)),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def record_query_result(self, run_id: int, event: dict[str, Any]) -> None:
        """把核心进程的 task_done 事件落成一条历史结果；同键重复事件覆盖。"""
        if not run_id:
            return
        brand = str(event.get("brand") or "").strip()
        keyword = str(event.get("keyword") or "").strip()
        engine = str(event.get("engine") or "").strip()
        if not brand or not keyword or not engine:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            "INSERT INTO query_results(run_id, library_id, brand, keyword, target_url, "
            "engine, engine_label, status, summary, hit_count, first_page, first_rank, "
            "natural_first_page, natural_global_rank, checked_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(run_id, brand, keyword, engine) DO UPDATE SET "
            "library_id=excluded.library_id, target_url=excluded.target_url, "
            "engine_label=excluded.engine_label, status=excluded.status, "
            "summary=excluded.summary, hit_count=excluded.hit_count, "
            "first_page=excluded.first_page, first_rank=excluded.first_rank, "
            "natural_first_page=excluded.natural_first_page, "
            "natural_global_rank=excluded.natural_global_rank, checked_at=excluded.checked_at",
            (
                int(run_id), int(event.get("library_id") or 0), brand, keyword,
                str(event.get("target_url") or ""), engine,
                str(event.get("engine_label") or engine), str(event.get("status") or ""),
                str(event.get("summary") or ""), int(event.get("hit_count") or 0),
                str(event.get("first_page") or ""), str(event.get("first_rank") or ""),
                str(event.get("natural_first_page") or ""),
                str(event.get("natural_global_rank") or ""), now,
            ),
        )
        self.conn.commit()

    def finish_query_run(self, run_id: int, status: str, note: str = "") -> None:
        if not run_id:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            "UPDATE query_runs SET finished_at=?, status=?, note=? WHERE id=?",
            (now, str(status or "completed"), str(note or ""), int(run_id)),
        )
        self.conn.commit()

    def reset_stale_query_runs(self) -> int:
        """上次进程异常退出时，把 running 批次标成 interrupted，避免永远显示进行中。"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.execute(
            "UPDATE query_runs SET status='interrupted', finished_at=?, "
            "note=CASE WHEN note='' THEN '上次查询未完成' ELSE note END "
            "WHERE status='running'",
            (now,),
        )
        self.conn.commit()
        return int(cur.rowcount or 0)

    def query_runs(self, limit: int = 80) -> list[dict[str, Any]]:
        limit = max(1, min(500, int(limit or 80)))
        rows = self.conn.execute(
            "SELECT r.*, "
            "(SELECT COUNT(*) FROM query_results x WHERE x.run_id=r.id) AS result_count, "
            "(SELECT COUNT(*) FROM query_results x WHERE x.run_id=r.id AND x.status='hit') AS hit_count, "
            "(SELECT COUNT(*) FROM query_results x WHERE x.run_id=r.id AND x.status='miss') AS miss_count, "
            "(SELECT COUNT(*) FROM query_results x WHERE x.run_id=r.id AND x.status='error') AS error_count "
            "FROM query_runs r ORDER BY r.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def query_run_results(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM query_results WHERE run_id=? "
            "ORDER BY brand COLLATE NOCASE, keyword COLLATE NOCASE, engine",
            (int(run_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    def seed_from_last_config(self, config_path: Path | None = None) -> int:
        if self.count() > 0:
            return 0
        path = Path(config_path) if config_path else Path(os.environ.get("APPDATA") or str(Path.home())) / "IndexChecker" / "last_config.json"
        if not path.exists():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        keywords = [str(x).strip() for x in (data.get("keywords") or []) if str(x).strip()]
        domain = str(data.get("target_domain") or "").strip()
        if not keywords or not domain:
            return 0
        brand = keywords[0]
        url = "https://" + domain
        added = 0
        for kw in keywords:
            try:
                self.add(brand, kw, url)
                added += 1
            except Exception:
                continue
        return added

    @staticmethod
    def _is_header_row(c0: str, c1: str) -> bool:
        low0, low1 = c0.lower(), c1.lower()
        if low0 in ("品牌", "brand") and (low1 in ("关键词", "keyword") or not low1):
            return True
        if low0 in ("关键词", "keyword") and not low1:
            return True
        return False

    def parse_import_rows(
        self, rows: Iterable[Iterable[Any]], brand: str = ""
    ) -> list[dict[str, str]]:
        """解析导入行，支持三种写法：

        - 一行一个关键词（需要先指定品牌，URL 取品牌 URL）
        - 两列：品牌,关键词（URL 取该品牌 URL）
        - 三列：品牌,关键词,目标URL（保留单条关键词覆盖 URL 的能力）
        """
        context = (brand or "").strip()
        context_url = self.brand_url(context) if context else ""
        existing = {(r["brand"].lower(), r["keyword"].lower()) for r in self.all()}
        seen: set[tuple[str, str]] = set()
        result: list[dict[str, str]] = []
        for raw in rows:
            cells = [str(x).strip() if x is not None else "" for x in raw]
            while len(cells) < 3:
                cells.append("")
            c0, c1, c2 = cells[0], cells[1], cells[2]
            if not any((c0, c1, c2)):
                continue
            if self._is_header_row(c0, c1):
                continue
            if c2:
                row_brand, keyword, url = c0, c1, c2
            elif c1:
                row_brand, keyword = c0, c1
                url = self.brand_url(c0)
            else:
                row_brand, keyword, url = context, c0, context_url
            item = {"brand": row_brand, "keyword": keyword, "target_url": url}
            if not row_brand:
                result.append({**item, "check": "invalid", "message": "先选择品牌，或按“品牌,关键词”两列填写"})
                continue
            if not keyword:
                result.append({**item, "check": "invalid", "message": "三列都要填写"})
                continue
            if not url:
                result.append({**item, "check": "invalid", "message": "该品牌还没有目标 URL，请先在品牌里添加"})
                continue
            try:
                normalized = normalize_target_url(url)
            except Exception as exc:
                result.append({**item, "check": "invalid", "message": str(exc)})
                continue
            item["target_url"] = normalized
            key = (row_brand.lower(), keyword.lower())
            if key in existing or key in seen:
                result.append({**item, "check": "duplicate", "message": "重复，导入时跳过"})
                continue
            seen.add(key)
            result.append({**item, "check": "valid", "message": "可导入"})
        return result

    def parse_import_text(self, text: str, brand: str = "") -> list[dict[str, str]]:
        import csv
        rows: list[list[str]] = []
        for line in (text or "").splitlines():
            line = line.strip()
            if not line:
                continue
            if "\t" in line and "," not in line:
                rows.append([x.strip() for x in line.split("\t")])
            else:
                rows.append([x.strip() for x in next(csv.reader([line], skipinitialspace=True))])
        return self.parse_import_rows(rows, brand=brand)

    def import_valid(self, checked_rows: Iterable[dict[str, str]]) -> int:
        entries = [r for r in checked_rows if r.get("check") == "valid"]
        return self.add_many(entries)

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

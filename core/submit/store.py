"""URL 提交的数据访问层：账号、CK/代理绑定、运行记录与明细分。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ..library import library_data_dir
from .secrets import protect, unprotect

SCHEMA = """
CREATE TABLE IF NOT EXISTS submit_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    engine TEXT NOT NULL,
    label TEXT DEFAULT '',
    site TEXT DEFAULT '',
    credential TEXT DEFAULT '',
    extra_json TEXT DEFAULT '{}',
    proxy_url TEXT DEFAULT '',
    proxy_username TEXT DEFAULT '',
    proxy_password TEXT DEFAULT '',
    expected_ip TEXT DEFAULT '',
    status TEXT DEFAULT 'unchecked',
    remain INTEGER,
    last_checked TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submit_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    engine TEXT DEFAULT '',
    label TEXT DEFAULT '',
    site TEXT DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    status TEXT DEFAULT 'running',
    total INTEGER DEFAULT 0,
    success INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    message TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS submit_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    http_status INTEGER DEFAULT 0,
    message TEXT DEFAULT '',
    submitted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_submit_items_run ON submit_items(run_id);
CREATE INDEX IF NOT EXISTS idx_submit_items_url ON submit_items(url);
CREATE INDEX IF NOT EXISTS idx_submit_runs_account ON submit_runs(account_id, started_at);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    try:
        data["extra"] = json.loads(data.pop("extra_json", "{}") or "{}")
    except Exception:
        data["extra"] = {}
    return data


class SubmitStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else library_data_dir() / "library.db"
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    # ---------------- accounts ----------------
    def accounts(self, reveal: bool = False) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM submit_accounts ORDER BY id"
        ).fetchall()
        result = []
        for row in rows:
            item = _row(row)
            if reveal:
                item["credential"] = self._decrypt(item.get("credential", ""))
                item["proxy_password"] = self._decrypt(item.get("proxy_password", ""))
            else:
                item["credential"] = ""
                item["proxy_password"] = ""
            result.append(item)
        return result

    def account(self, account_id: int, reveal: bool = True) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM submit_accounts WHERE id=?", (int(account_id),)
        ).fetchone()
        if not row:
            return None
        item = _row(row)
        if reveal:
            item["credential"] = self._decrypt(item.get("credential", ""))
            item["proxy_password"] = self._decrypt(item.get("proxy_password", ""))
        else:
            item["credential"] = ""
            item["proxy_password"] = ""
        return item

    def save_account(self, data: dict[str, Any]) -> int:
        account_id = int(data.get("id") or 0)
        now = _now()
        credential = str(data.get("credential") or "")
        proxy_password = str(data.get("proxy_password") or "")
        extra = data.get("extra") or {}
        if not isinstance(extra, dict):
            extra = {}
        values = {
            "engine": str(data.get("engine") or ""),
            "label": str(data.get("label") or ""),
            "site": str(data.get("site") or "").strip(),
            "credential": protect(credential),
            "extra_json": json.dumps(extra, ensure_ascii=False),
            "proxy_url": str(data.get("proxy_url") or "").strip(),
            "proxy_username": str(data.get("proxy_username") or "").strip(),
            "proxy_password": protect(proxy_password),
            "expected_ip": str(data.get("expected_ip") or "").strip(),
        }
        if account_id:
            if not credential:
                old = self.conn.execute(
                    "SELECT credential FROM submit_accounts WHERE id=?", (account_id,)
                ).fetchone()
                if old:
                    values["credential"] = old["credential"]
            if not proxy_password:
                old = self.conn.execute(
                    "SELECT proxy_password FROM submit_accounts WHERE id=?", (account_id,)
                ).fetchone()
                if old:
                    values["proxy_password"] = old["proxy_password"]
            self.conn.execute(
                """UPDATE submit_accounts SET engine=?, label=?, site=?, credential=?,
                   extra_json=?, proxy_url=?, proxy_username=?, proxy_password=?,
                   expected_ip=?, updated_at=? WHERE id=?""",
                (values["engine"], values["label"], values["site"], values["credential"],
                 values["extra_json"], values["proxy_url"], values["proxy_username"],
                 values["proxy_password"], values["expected_ip"], now, account_id),
            )
        else:
            cur = self.conn.execute(
                """INSERT INTO submit_accounts
                   (engine, label, site, credential, extra_json, proxy_url,
                    proxy_username, proxy_password, expected_ip, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,'unchecked',?,?)""",
                (values["engine"], values["label"], values["site"], values["credential"],
                 values["extra_json"], values["proxy_url"], values["proxy_username"],
                 values["proxy_password"], values["expected_ip"], now, now),
            )
            account_id = int(cur.lastrowid)
        self.conn.commit()
        return account_id

    def delete_account(self, account_id: int) -> None:
        self.conn.execute("DELETE FROM submit_accounts WHERE id=?", (int(account_id),))
        self.conn.commit()

    def set_status(self, account_id: int, status: str, remain: int | None = None,
                   checked: bool = True) -> None:
        fields = ["status=?", "updated_at=?"]
        params: list[Any] = [status, _now()]
        if remain is not None:
            fields.append("remain=?")
            params.append(int(remain))
        if checked:
            fields.append("last_checked=?")
            params.append(_now())
        params.append(int(account_id))
        self.conn.execute(
            f"UPDATE submit_accounts SET {', '.join(fields)} WHERE id=?", params
        )
        self.conn.commit()

    # ---------------- runs / items ----------------
    def create_run(self, account: dict[str, Any], total: int) -> int:
        cur = self.conn.execute(
            """INSERT INTO submit_runs
               (account_id, engine, label, site, started_at, total)
               VALUES (?,?,?,?,?,?)""",
            (int(account["id"]), str(account.get("engine") or ""),
             str(account.get("label") or ""), str(account.get("site") or ""),
             _now(), int(total)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_item(self, run_id: int, result: Any) -> None:
        self.conn.execute(
            """INSERT INTO submit_items
               (run_id, url, status, http_status, message, submitted_at)
               VALUES (?,?,?,?,?,?)""",
            (int(run_id), result.url, result.status, int(result.http_status or 0),
             result.message or "", _now()),
        )
        self.conn.commit()

    def finish_run(self, run_id: int, status: str, total: int, success: int,
                   failed: int, skipped: int, message: str = "") -> None:
        self.conn.execute(
            """UPDATE submit_runs SET finished_at=?, status=?, total=?, success=?,
               failed=?, skipped=?, message=? WHERE id=?""",
            (_now(), status, total, success, failed, skipped, message, int(run_id)),
        )
        self.conn.commit()

    def recent_items(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """SELECT i.*, r.label, r.engine, r.site
               FROM submit_items i JOIN submit_runs r ON r.id=i.run_id
               ORDER BY i.id DESC LIMIT ?""",
            (int(limit),),
        ).fetchall()
        return [dict(row) for row in rows]

    def runs(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM submit_runs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(row) for row in rows]

    def today_success(self, account_id: int) -> int:
        row = self.conn.execute(
            """SELECT COUNT(*) AS n FROM submit_items i
               JOIN submit_runs r ON r.id=i.run_id
               WHERE r.account_id=? AND i.status='success'
                 AND substr(i.submitted_at,1,10)=date('now','localtime')""",
            (int(account_id),),
        ).fetchone()
        return int(row["n"] if row else 0)

    @staticmethod
    def _decrypt(value: str) -> str:
        try:
            return unprotect(value)
        except Exception:
            return ""

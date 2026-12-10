"""站内全文检索（对标 Screaming Frog 的 Lucene 索引）：用 SQLite FTS5 落地。

Screaming Frog 把抓到的正文灌进 Lucene，供内置检索按词查全站；
这换成了 SQLite 自带的 FTS5 虚拟表 + jieba 分词（中文按词切、英文按空格），
查询走 bm25 排序，命中片段从原文里截，检索完全离线、不开新依赖。

表 audit_fts 与审计表同库不同表，按 run_id 隔离，一次抓取一份索引。
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Iterable

TABLE = "audit_fts"
MAX_TEXT = 20000                    # 单页入库上限，避免十万页把库撑爆
_CJK = re.compile(r"[\u4e00-\u9fff]")
_ASCII_WORD = re.compile(r"[A-Za-z0-9_\-\.]+")
_jieba = None


def _get_jieba():
    global _jieba
    if _jieba is None:
        import jieba

        jieba.setLogLevel(60)
        _jieba = jieba
    return _jieba


def ensure(conn: sqlite3.Connection) -> None:
    """建 FTS5 表；老库首次打开时自动补。"""
    conn.execute(
        f"CREATE VIRTUAL TABLE IF NOT EXISTS {TABLE} USING fts5("
        "run_id UNINDEXED, url UNINDEXED, seg, raw UNINDEXED, tokenize='unicode61')")


def segment(text: str) -> str:
    """中文用 jieba 切词，其余按字母数字切，全部小写后用空格拼接。"""
    if not text:
        return ""
    text = text[:MAX_TEXT]
    if not _CJK.search(text):
        return " ".join(w.lower() for w in _ASCII_WORD.findall(text))
    jieba = _get_jieba()
    out: list[str] = []
    buf: list[str] = []
    for tok in jieba.cut(text, cut_all=False):
        tok = tok.strip()
        if not tok:
            continue
        if _CJK.search(tok):
            if buf:
                out.extend(w.lower() for w in _ASCII_WORD.findall(" ".join(buf)))
                buf = []
            out.append(tok)
        elif _ASCII_WORD.search(tok):
            buf.append(tok)
        else:
            if buf:
                out.extend(w.lower() for w in _ASCII_WORD.findall(" ".join(buf)))
                buf = []
    if buf:
        out.extend(w.lower() for w in _ASCII_WORD.findall(" ".join(buf)))
    return " ".join(out)


def query_terms(query: str) -> list[str]:
    """把用户输入切成检索词：空格分词，每段再按语种切一次。"""
    terms: list[str] = []
    for piece in re.split(r"\s+", (query or "").strip()):
        if not piece:
            continue
        for tok in segment(piece).split():
            if tok and tok not in terms:
                terms.append(tok)
    return terms


def index_docs(conn: sqlite3.Connection, run_id: int,
               docs: Iterable[tuple[str, str, str]], reset: bool = True) -> int:
    """写入索引。docs = (url, title, 正文)。

    reset=True 时先清掉该 run 的旧索引（重抓覆盖），续抓时传 False 追加。
    """
    ensure(conn)
    if reset:
        conn.execute(f"DELETE FROM {TABLE} WHERE run_id=?", (run_id,))
    batch: list[tuple[int, str, str, str]] = []
    total = 0
    for url, title, text in docs:
        body = (text or "")[:MAX_TEXT]
        seg = segment(f"{title or ''} {body}")
        if not seg:
            continue
        batch.append((run_id, url, seg, f"{title or ''}\n{body}"[:MAX_TEXT]))
        if len(batch) >= 200:
            conn.executemany(
                f"INSERT INTO {TABLE} (run_id, url, seg, raw) VALUES (?,?,?,?)", batch)
            total += len(batch)
            batch.clear()
    if batch:
        conn.executemany(
            f"INSERT INTO {TABLE} (run_id, url, seg, raw) VALUES (?,?,?,?)", batch)
        total += len(batch)
    conn.commit()
    return total


def indexed_count(conn: sqlite3.Connection, run_id: int) -> int:
    ensure(conn)
    row = conn.execute(f"SELECT COUNT(*) FROM {TABLE} WHERE run_id=?", (run_id,)).fetchone()
    return int(row[0]) if row else 0


def search(conn: sqlite3.Connection, run_id: int, query: str,
           limit: int = 200) -> list[dict[str, Any]]:
    """按词检索，bm25 排序，返回 URL + 命中片段。"""
    terms = query_terms(query)
    if not terms:
        return []
    ensure(conn)
    match = " AND ".join(f'"{t}"' for t in terms)
    try:
        rows = conn.execute(
            f"SELECT url, raw, bm25({TABLE}) AS score FROM {TABLE} "
            f"WHERE {TABLE} MATCH ? AND run_id=? ORDER BY score LIMIT ?",
            (match, run_id, limit)).fetchall()
    except sqlite3.OperationalError:
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        raw = row[1] or ""
        title, _, body = raw.partition("\n")
        out.append({
            "url": row[0], "title": title, "score": float(row[2] or 0),
            "snippet": snippet(body or raw, terms),
        })
    return out


def snippet(text: str, terms: list[str], width: int = 60) -> str:
    """从原文里截命中位置周围的一段，纯文本、去掉多余空白。"""
    flat = re.sub(r"\s+", " ", text or "").strip()
    if not flat:
        return ""
    low = flat.lower()
    pos = -1
    for term in terms:
        pos = low.find(term.lower())
        if pos >= 0:
            break
    if pos < 0:
        return flat[:width * 2]
    start = max(0, pos - width)
    end = min(len(flat), pos + width)
    return ("…" if start else "") + flat[start:end] + ("…" if end < len(flat) else "")

"""robots 指令面板：把 meta robots 与 X-Robots-Tag 合并成每页最终的指令集与不可索引原因。

对齐 Screaming Frog 的 Directives 页签：同一个 URL 可能被 meta 和响应头各声明一次，
任意一处出现 noindex / none 即视为不可索引（更严格的声明生效）。
"""

from __future__ import annotations

INDEXING_OFF = ("noindex", "none")
FOLLOW_OFF = ("nofollow", "none")


def tokens(text: str) -> list[str]:
    """把 "noindex, nofollow" / "NOINDEX NOFOLLOW" 拆成小写 token。"""
    out: list[str] = []
    buf = ""
    for ch in (text or "").lower():
        if ch in ",; ":
            if buf:
                out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def merge(meta: str, header: str) -> dict:
    """合并两处声明：去重保序，并给出是否禁索引/禁跟随。"""
    seen: list[str] = []
    for tok in tokens(meta) + tokens(header):
        if tok not in seen:
            seen.append(tok)
    return {
        "tokens": seen,
        "text": ", ".join(seen),
        "noindex": any(t in INDEXING_OFF for t in seen),
        "nofollow": any(t in FOLLOW_OFF for t in seen),
        "in_meta": bool(tokens(meta)),
        "in_header": bool(tokens(header)),
    }


def reason(row) -> str:
    """不可索引的第一原因；可索引返回空串。"""
    keys = row.keys() if hasattr(row, "keys") else ()
    get = (lambda k: row[k] if k in keys else "") if keys else (lambda k: row.get(k, ""))
    status = int(get("status") or 0)
    err = str(get("error") or "")
    if "robots" in err.lower():
        return "robots.txt 禁止抓取"
    if status and status != 200:
        return f"HTTP {status}"
    merged = merge(str(get("robots") or ""), str(get("xrobots") or ""))
    if merged["noindex"]:
        where = "、".join(x for x, on in (("meta robots", merged["in_meta"]),
                                          ("X-Robots-Tag", merged["in_header"])) if on)
        return f"noindex（{where}）"
    canon = str(get("canonical") or "")
    if canon and not int(get("canonical_self") or 0):
        return f"canonical 指向 {canon}"
    return ""


def build(store, run_id: int, limit: int = 20000) -> list[dict]:
    """按 URL 输出指令面板数据。"""
    rows = store.conn.execute(
        "SELECT url, status, error, robots, xrobots, indexable, canonical, canonical_self "
        "FROM audit_pages WHERE run_id=? ORDER BY url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()
    out = []
    for r in rows:
        merged = merge(str(r["robots"] or ""), str(r["xrobots"] or ""))
        why = reason(r)
        out.append({
            "url": r["url"],
            "status": int(r["status"] or 0),
            "indexable": (int(r["indexable"] or 0) if not why else 0),
            "robots": str(r["robots"] or ""),
            "xrobots": str(r["xrobots"] or ""),
            "directives": merged["text"],
            "noindex": merged["noindex"],
            "nofollow": merged["nofollow"],
            "reason": why,
        })
    return out

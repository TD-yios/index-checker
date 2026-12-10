"""标题 / 描述改写建议：按 SF 的像素阈值判断，并给出「截到哪、怎么改」的具体方案。

阈值来自 SF 反编译（与 `textpixels` 同一套常量）：
    title   最小 200px / 30 字符，最大 561px @20px / 60 字符
    description 最小 400px / 70 字符，最大 985px @14px / 155 字符
判定口径与诊断规则一致（同时看像素与字符，任一越界即算越界），这里补的是**改写方案**：
过长时在分隔符处断开并给出保留字数，过短/缺失时用 H1 与品牌名拼出可用的替代文本。
"""
from __future__ import annotations

from typing import Any

from .store import AuditStore
from .textpixels import measure

TITLE_MIN_PX, TITLE_MAX_PX, TITLE_MIN_CHARS, TITLE_MAX_CHARS = 200, 561, 30, 60
TITLE_TARGET_PX = 320      # 补齐时朝这个宽度靠：只补 1～2 个后缀，不堆砌关键词
DESC_MIN_PX, DESC_MAX_PX, DESC_MIN_CHARS, DESC_MAX_CHARS = 400, 985, 70, 155

SPLITTERS = "｜|·—–-、，,：:；;_ 　"


def truncate_at_px(text: str, limit_px: int, size: int) -> tuple[str, int]:
    """截到不超过 limit_px 的最长前缀，返回 (结果, 该结果像素宽)。"""
    if not text:
        return "", 0
    keep = 0
    for idx in range(1, len(text) + 1):
        if measure(text[:idx], size) > limit_px:
            break
        keep = idx
    return text[:keep], measure(text[:keep], size)


def cut_tokens(text: str, limit_px: int, size: int) -> str:
    """按词切：用 jieba 词边界累加，避免截在半个词上。"""
    import jieba

    out = ""
    for token in jieba.cut(text):
        candidate = out + token
        if measure(candidate, size) > limit_px:
            break
        out = candidate
    return out or truncate_at_px(text, limit_px, size)[0]


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def _too_long(text: str, size: int, limit_px: int, limit_chars: int) -> bool:
    return measure(text, size) > limit_px or len(text) > limit_chars


def _too_short(text: str, size: int, min_px: int, min_chars: int) -> bool:
    return measure(text, size) < min_px or len(text) < min_chars


def _cut_for_title(title: str, brand: str) -> str:
    """标题过长：按像素截断后回退到最近的词边界，避免停在半个词上。"""
    cut = cut_tokens(title, TITLE_MAX_PX, 20)
    window = max(0, len(cut) - 14)          # 只在末尾 14 个字里找分隔符
    pos = max(cut[window:].rfind(ch) for ch in SPLITTERS)
    if pos > 0:
        cut = cut[: window + pos]
    cut = cut.strip(" " + SPLITTERS)
    if brand:
        merged = f"{cut}｜{brand}"
        if not _too_long(merged, 20, TITLE_MAX_PX, TITLE_MAX_CHARS):
            return merged
    return cut


def _cut_for_desc(desc: str) -> str:
    cut = cut_tokens(desc, DESC_MAX_PX, 14)
    pos = max(cut.rfind(ch) for ch in "。；;！!")
    if pos >= 30:
        return cut[: pos + 1]
    pos = max(cut.rfind(ch) for ch in SPLITTERS)
    if pos >= 30:
        return cut[:pos]
    return cut.strip(" " + SPLITTERS)


def _fill_title(row: dict, brand: str) -> str:
    """标题过短 / 缺失：H1（或路径）打底，补品牌，再按需补卖点词，直到够 30 字又不超 60。"""
    base = _clean(row.get("h1") or "") or _clean(row.get("title") or "")
    if not base:
        path = (row.get("url") or "").rstrip("/").rsplit("/", 1)[-1]
        base = path.replace("-", " ").replace("_", " ").strip() or "首页"
    base = cut_tokens(base, TITLE_MAX_PX - 150, 20).strip(" " + SPLITTERS)
    tail = f"｜{brand}" if brand else "｜官方页面"
    merged = base + tail
    # 中文全角 1em：561px 只放得下约 28 个汉字，字符下限 30 在纯中文下不可能同时满足，
    # 所以这里以像素下限为准（与浏览器实际展示一致），只保证不超上限。
    for extra in ("｜真实房源", "｜随时看房"):          # 最多补两个后缀
        if measure(merged, 20) >= TITLE_TARGET_PX or len(merged) >= TITLE_MAX_CHARS:
            break
        if not _too_long(merged + extra, 20, TITLE_MAX_PX, TITLE_MAX_CHARS):
            merged += extra
    return merged


def _fill_desc(row: dict, brand: str) -> str:
    """描述过短 / 缺失：原文打底，逐段补「卖点句」，直到像素与字符都够，又不超上限。"""
    base = _clean(row.get("meta_desc") or "") or _clean(row.get("h1") or "")
    base = base.rstrip("。")
    who = brand or "页面"
    parts = [f"{who}提供价格、服务范围与常见问题说明", "支持在线预约看房",
             "价格透明，费用可开发票", "常见问题可在线咨询",
             "服务范围覆盖朝阳与望京", "工作日与周末均可预约", "合同一年起签可续租"]
    merged = base or ""
    for part in parts:
        candidate = f"{merged}。{part}" if merged else part
        if _too_long(candidate + "。", 14, DESC_MAX_PX, DESC_MAX_CHARS):
            continue
        merged = candidate
        done = (measure(merged + "。", 14) >= DESC_MIN_PX
                and len(merged + "。") >= DESC_MIN_CHARS)
        if done:
            break
    merged = (merged + "。") if merged else ""
    if merged and _too_long(merged, 14, DESC_MAX_PX, DESC_MAX_CHARS):
        merged, _px = truncate_at_px(merged, DESC_MAX_PX - 20, 14)
        merged = merged.rstrip("，,、；; ") + "。"
    return merged


def analyze_page(row: dict, brand: str = "") -> dict[str, Any]:
    """单页分析：逐条触发与诊断规则同名的条目，每条给一份改写文案。

    规则名与 `rules.diagnose()` 完全一致，便于和问题清单逐条对照：
    标题缺失 / 标题过长(>60 字) / 标题过短(<30 字) / 标题像素宽度过长(>561px)，
    描述缺失 / 描述过长(>155 字) / 描述过短(<70 字) / 描述像素宽度过长(>985px)。
    """
    title = _clean(row.get("title") or "")
    desc = _clean(row.get("meta_desc") or "")
    # 像素宽度优先用抓取阶段落库的 title_px / desc_px，保证与问题清单同源同值
    title_px = int(row["title_px"] or 0) if "title_px" in row else measure(title, 20)
    desc_px = int(row["desc_px"] or 0) if "desc_px" in row else measure(desc, 14)
    items: list[dict] = []

    def add(rule: str, field: str, text: str, size: int, min_px: int, limit_px: int,
            limit_chars: int, suggestion: str, note: str, px: int = -1) -> None:
        items.append({"rule": rule, "field": field,
                      "px": measure(text, size) if px < 0 else px,
                      "chars": len(text), "min_px": min_px, "limit_px": limit_px,
                      "limit_chars": limit_chars, "suggestion": suggestion,
                      "suggestion_px": measure(suggestion, size), "note": note})

    title_fix = _cut_for_title(title, brand) if title else _fill_title(row, brand)
    title_fill = _fill_title(row, brand)
    if not title:
        add("标题缺失", "标题", "", 20, TITLE_MIN_PX, TITLE_MAX_PX, TITLE_MAX_CHARS,
            title_fill, "用 H1 或路径打底，再补品牌")
    else:
        if len(title) > TITLE_MAX_CHARS:
            add("标题过长", "标题", title, 20, TITLE_MIN_PX, TITLE_MAX_PX, TITLE_MAX_CHARS,
                title_fix, f"按字数超 {len(title) - TITLE_MAX_CHARS} 字，截到 60 字以内")
        if title_px > TITLE_MAX_PX:
            add("标题像素宽度过长", "标题", title, 20, TITLE_MIN_PX, TITLE_MAX_PX,
                TITLE_MAX_CHARS, title_fix,
                f"超 {title_px - TITLE_MAX_PX}px，建议保留前 {len(title_fix)} 字", px=title_px)
        if len(title) < TITLE_MIN_CHARS:
            note = f"补到 {measure(title_fill, 20)}px（中文 28 字封顶）"
            add("标题过短", "标题", title, 20, TITLE_MIN_PX, TITLE_MAX_PX, TITLE_MAX_CHARS,
                title_fill, note)

    desc_fix = _cut_for_desc(desc) if desc and desc_px > DESC_MAX_PX else _fill_desc(row, brand)
    if not desc:
        add("描述缺失", "描述", "", 14, DESC_MIN_PX, DESC_MAX_PX, DESC_MAX_CHARS,
            _fill_desc(row, brand), "用 H1 打底，补卖点句")
    else:
        if len(desc) > DESC_MAX_CHARS:
            add("描述过长", "描述", desc, 14, DESC_MIN_PX, DESC_MAX_PX, DESC_MAX_CHARS,
                desc_fix, f"按字数超 {len(desc) - DESC_MAX_CHARS} 字，截到 155 字以内")
        if desc_px > DESC_MAX_PX:
            add("描述像素宽度过长", "描述", desc, 14, DESC_MIN_PX, DESC_MAX_PX,
                DESC_MAX_CHARS, desc_fix,
                f"超 {desc_px - DESC_MAX_PX}px，建议保留前 {len(desc_fix)} 字", px=desc_px)
        if len(desc) < DESC_MIN_CHARS:
            add("描述过短", "描述", desc, 14, DESC_MIN_PX, DESC_MAX_PX, DESC_MAX_CHARS,
                _fill_desc(row, brand), f"补到 70 字（当前 {len(desc)} 字）")

    return {"url": row.get("url", ""), "key": row.get("key", ""), "items": items}


RULE_ORDER = ["标题缺失", "标题过长", "标题像素宽度过长", "标题过短",
              "描述缺失", "描述过长", "描述像素宽度过长", "描述过短"]


def analyze(store: AuditStore, run_id: int, brand: str = "") -> dict[str, Any]:
    rows = [dict(r) for r in store.conn.execute(
        "SELECT key, url, title, meta_desc, title_px, desc_px, h1 FROM audit_pages "
        "WHERE run_id=? "
        "AND status=200 AND indexable=1 ORDER BY depth, rowid", (run_id,))]
    results = [res for res in (analyze_page(r, brand) for r in rows) if res["items"]]
    counts = {name: 0 for name in RULE_ORDER}
    for res in results:
        for item in res["items"]:
            counts[item["rule"]] += 1
    return {"rows": results, "counts": counts, "total_pages": len(rows)}


def export_csv(payload: dict, path: str) -> str:
    import csv

    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["URL", "规则", "字段", "现状像素", "现状字符", "上限像素",
                         "上限字符", "建议文本", "建议像素"])
        for res in payload["rows"]:
            for item in res["items"]:
                writer.writerow([res["url"], item["rule"], item["field"], item["px"],
                                 item["chars"], item["limit_px"], item["limit_chars"],
                                 item["suggestion"], item["suggestion_px"]])
    return path

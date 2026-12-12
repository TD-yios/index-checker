"""查询历史的结果对比。

这里只做纯函数，不碰数据库和界面：
- 同一次查询内，按「品牌 + 关键词 + 引擎」对齐上一批次；
- 输出人话变化：新收录 / 掉收录 / 上升 N 位 / 下降 N 位 / 本次异常。
"""

from __future__ import annotations

import re
from typing import Any, Iterable


def rank_number(value: Any) -> int | None:
    """把 12、'12'、'#12'、'第 12 位' 统一转成整数；没有数字返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None


def result_key(row: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(row.get("brand") or "").strip().lower(),
        str(row.get("keyword") or "").strip().lower(),
        str(row.get("engine") or "").strip().lower(),
    )


def describe_change(current: dict[str, Any], previous: dict[str, Any] | None) -> str:
    """给当前结果一句变化描述。previous 是同键的上一次结果。"""
    cur_status = str(current.get("status") or "")
    prev_status = str(previous.get("status") or "") if previous else ""
    cur_hit = cur_status == "hit"
    prev_hit = prev_status == "hit"

    if cur_status == "error" and prev_status != "error":
        return "本次异常"
    if cur_status == "error" and prev_status == "error":
        return "连续异常"
    if previous is None:
        if cur_hit:
            return "首次命中"
        return "首次记录"
    if cur_hit and prev_status == "error":
        return "恢复命中"
    if cur_hit and not prev_hit:
        return "新收录"
    if prev_hit and not cur_hit:
        return "掉收录"
    if cur_hit and prev_hit:
        cur_rank = rank_number(current.get("natural_global_rank"))
        prev_rank = rank_number(previous.get("natural_global_rank"))
        if cur_rank is not None and prev_rank is not None:
            delta = prev_rank - cur_rank
            if delta > 0:
                return f"上升 {delta} 位"
            if delta < 0:
                return f"下降 {abs(delta)} 位"
            return "排名持平"
        if cur_rank is not None:
            return "进入自然排名"
        if prev_rank is not None:
            return "掉出自然排名"
    return "—"


def change_kind(label: str) -> str:
    """把变化文案归成 6 类，供界面筛选和统计。"""
    text = str(label or "")
    if text in ("新收录", "恢复命中", "首次命中"):
        return "new"
    if text == "掉收录":
        return "lost"
    if text.startswith("上升"):
        return "up"
    if text.startswith("下降"):
        return "down"
    if "异常" in text:
        return "error"
    return "same"


def diff_results(
    current: Iterable[dict[str, Any]],
    previous: Iterable[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """逐条补上 change / change_kind，保持 current 的顺序。"""
    prev_map = {result_key(row): row for row in (previous or [])}
    rows: list[dict[str, Any]] = []
    for row in current:
        item = dict(row)
        label = describe_change(item, prev_map.get(result_key(item)))
        item["change"] = label
        item["change_kind"] = change_kind(label)
        rows.append(item)
    return rows


def change_counts(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts = {"new": 0, "lost": 0, "up": 0, "down": 0, "error": 0, "same": 0}
    for row in rows:
        kind = str(row.get("change_kind") or change_kind(str(row.get("change") or "")))
        if kind in counts:
            counts[kind] += 1
    return counts

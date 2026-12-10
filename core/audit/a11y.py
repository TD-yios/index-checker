"""axe-core 无障碍检查（对标 Screaming Frog 的 Accessibility 集成）。

Screaming Frog 把 axe-core 注入渲染后的页面跑一遍 WCAG 规则；
这里同样用渲染器注入 `assets/axe.min.js`，拿到 violations 后按影响级别汇总，
只留规则 id、影响、命中节点数，够定位问题又不把库撑大。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"]

RUN_JS = """async () => {
  if (typeof axe === "undefined") return "[]";
  const res = await axe.run(document, {
    resultTypes: ["violations"],
    runOnly: {type: "tag", values: %s}
  });
  return JSON.stringify(res.violations.map(v => ({
    id: v.id, impact: v.impact || "", help: v.help || "", nodes: v.nodes.length
  })));
}""" % json.dumps(_TAGS)


def axe_path() -> Path | None:
    """开发态取仓库 assets，打包后取 _MEIPASS/assets。"""
    cands: list[Path] = []
    base = getattr(sys, "_MEIPASS", "")
    if base:
        cands.append(Path(base) / "assets" / "axe.min.js")
    cands.append(Path(__file__).resolve().parents[2] / "assets" / "axe.min.js")
    for path in cands:
        if path.exists():
            return path
    return None


def summarize(raw: str) -> dict[str, Any]:
    """把 axe 返回的 JSON 折成「总数 / 各级别数 / 规则摘要」。"""
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        items = []
    if not isinstance(items, list):
        items = []
    counts = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    total_nodes = 0
    parts: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        impact = str(item.get("impact") or "minor")
        nodes = int(item.get("nodes") or 1)
        total_nodes += nodes
        if impact in counts:
            counts[impact] += 1
        parts.append(f"{item.get('id', '?')}({nodes})")
    worst = ""
    for level in ("critical", "serious", "moderate", "minor"):
        if counts[level]:
            worst = level
            break
    return {
        "violations": len(items),
        "nodes": total_nodes,
        "critical": counts["critical"],
        "serious": counts["serious"],
        "moderate": counts["moderate"],
        "minor": counts["minor"],
        "impact": worst,
        "rules": "；".join(parts[:8])[:400],
    }


IMPACT_ZH = {"critical": "致命", "serious": "严重", "moderate": "中等", "minor": "轻微"}

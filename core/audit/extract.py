"""自定义抽取（对标 Screaming Frog 的 Custom Extraction）。

三种取法：CSS 选择器、XPath、正则表达式；可选取元素属性而不是文本。
依赖 lxml + cssselect（已随应用打包）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

MAX_ITEMS = 5      # 单个规则最多取几个匹配
MAX_CHARS = 300    # 单个值截断长度


@dataclass
class Rule:
    name: str
    mode: str      # css / xpath / regex
    expr: str
    attr: str = ""

    def key(self) -> str:
        return f"{self.mode}:{self.attr}:{self.expr}"


def coerce_rules(raw: Iterable[Any]) -> list[Rule]:
    rules: list[Rule] = []
    for item in raw or []:
        if isinstance(item, Rule):
            rules.append(item)
            continue
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        mode = str(item.get("mode") or "css").strip().lower()
        expr = str(item.get("expr") or "").strip()
        attr = str(item.get("attr") or "").strip().lstrip("@")
        if not name or not expr:
            continue
        if mode not in ("css", "xpath", "regex"):
            mode = "css"
        rules.append(Rule(name=name, mode=mode, expr=expr, attr=attr))
    return rules


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:MAX_CHARS]


class Extractor:
    """一次解析、多规则复用，抓取时按页调用。"""

    def __init__(self, rules: Iterable[Any]) -> None:
        self.rules = coerce_rules(rules)
        self._compiled: dict[str, Any] = {}
        for rule in self.rules:
            if rule.mode == "regex":
                try:
                    self._compiled[rule.key()] = re.compile(rule.expr, re.S | re.I)
                except re.error:
                    self._compiled[rule.key()] = None

    def __bool__(self) -> bool:
        return bool(self.rules)

    def run(self, html: str, url: str = "") -> list[tuple[str, str]]:
        """返回 [(规则名, 值)]，值可能为空字符串。"""
        if not self.rules or not html:
            return []
        tree = None
        if any(r.mode in ("css", "xpath") for r in self.rules):
            try:
                from lxml import html as lxml_html

                tree = lxml_html.fromstring(html)
            except Exception:
                tree = None
        out: list[tuple[str, str]] = []
        for rule in self.rules:
            value = ""
            try:
                if rule.mode == "regex":
                    value = self._regex(rule, html)
                elif tree is not None:
                    value = self._css(rule, tree) if rule.mode == "css" else self._xpath(rule, tree)
            except Exception:
                value = ""
            out.append((rule.name, value))
        return out

    def _regex(self, rule: Rule, html: str) -> str:
        rx = self._compiled.get(rule.key())
        if rx is None:
            return ""
        hits: list[str] = []
        for match in rx.finditer(html):
            hits.append(match.group(1) if match.groups() else match.group(0))
            if len(hits) >= MAX_ITEMS:
                break
        return _clean(" | ".join(hits))

    def _css(self, rule: Rule, tree: Any) -> str:
        nodes = tree.cssselect(rule.expr)
        return self._from_nodes(nodes, rule)

    def _xpath(self, rule: Rule, tree: Any) -> str:
        nodes = tree.xpath(rule.expr)
        return self._from_nodes(nodes, rule)

    def _from_nodes(self, nodes: Any, rule: Rule) -> str:
        vals: list[str] = []
        for node in nodes or []:
            if isinstance(node, str):
                vals.append(node)
            elif rule.attr:
                got = node.get(rule.attr) if hasattr(node, "get") else None
                if got:
                    vals.append(got)
            else:
                vals.append(node.text_content() if hasattr(node, "text_content") else str(node))
            if len(vals) >= MAX_ITEMS:
                break
        return _clean(" | ".join(vals))

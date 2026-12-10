"""robots.txt 解析与命中判定（Google 口径），以及「哪些 URL 被哪条规则挡住」的核对。

规则细节按 Google 文档实现：
- 组（group）= 一组连续的 User-agent 行 + 后面的规则行；空行分隔组，新的 UA 行开启新组。
- UA 匹配：大小写不敏感的「包含」匹配；`*` 匹配所有爬虫。
- Allow / Disallow 同时命中时取**最长前缀**；长度相同则 Allow 胜。
- 支持 `*` 通配与结尾 `$` 锚定；`Crawl-delay` / `Sitemap` 只做展示，不参与判定。
"""
from __future__ import annotations

import re
from typing import Any, Iterable

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


class Group:
    def __init__(self) -> None:
        self.agents: list[str] = []
        self.rules: list[dict] = []          # {type: allow|disallow, path}
        self.delay: str = ""
        self.sitemaps: list[str] = []
        self.comments: list[str] = []


def parse(text: str) -> dict[str, Any]:
    """解析 robots.txt，返回 {groups, sitemaps, lines}。"""
    groups: list[Group] = []
    sitemaps: list[str] = []
    current: Group | None = None
    last_was_agent = False
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            last_was_agent = False
            continue
        if ":" not in line:
            continue
        field, value = line.split(":", 1)
        field = field.strip().lower()
        value = value.strip()
        if field == "user-agent":
            if current is None or not last_was_agent:
                current = Group()
                groups.append(current)
            current.agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if field == "sitemap":
            sitemaps.append(value)
            if current is not None:
                current.sitemaps.append(value)
            continue
        if current is None:
            continue
        if field == "crawl-delay":
            current.delay = value
        elif field in ("allow", "disallow"):
            current.rules.append({"type": field, "path": value})
    return {"groups": groups, "sitemaps": sitemaps}


def _pattern_regex(pattern: str) -> re.Pattern:
    body = re.escape(pattern).replace("\\*", ".*")
    if body.endswith("\\$"):
        body = body[:-2] + "$"
    return re.compile("^" + body)


def _match_len(pattern: str, path: str) -> int:
    """返回命中长度（0 表示不命中）。`*` 与 `$` 按 Google 语义处理。"""
    if not pattern:
        return 0
    if pattern == "/":
        return 1 if path.startswith("/") else 0
    return len(pattern) if _pattern_regex(pattern).match(path) else 0


def groups_for(groups: Iterable[Group], ua: str = "*") -> list[Group]:
    ua = (ua or "*").lower()
    picked = []
    for group in groups:
        for agent in group.agents:
            if agent == "*" or (ua != "*" and agent and agent in ua):
                picked.append(group)
                break
    return picked


def decide(path: str, groups: list[Group], ua: str = "*") -> dict[str, Any]:
    """对该 UA 生效的最长匹配规则；返回 {allowed, rule, path}。"""
    chosen = groups_for(groups, ua) or [g for g in groups if "*" in g.agents]
    best_len = 0
    best: dict | None = None
    for group in chosen:
        for rule in group.rules:
            hit = _match_len(rule["path"], path)
            if not hit:
                continue
            if hit > best_len or (hit == best_len and rule["type"] == "allow"
                                  and (best is None or best["type"] != "allow")):
                best_len, best = hit, rule
    if best is None:
        return {"allowed": True, "rule": None, "path": path}
    return {"allowed": best["type"] == "allow", "rule": best, "path": path}


def fetch(site: str, timeout: float = 10.0) -> tuple[int, str, str]:
    """拉站点 robots.txt，返回 (status, text, url)。"""
    base = site.strip().rstrip("/")
    url = base if base.lower().endswith("/robots.txt") else base + "/robots.txt"
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": UA})
        return resp.status_code, resp.text, url
    except Exception as exc:
        return 0, str(exc)[:200], url


def check_urls(parsed: dict, targets: Iterable[dict], ua: str = "*") -> dict[str, Any]:
    """targets: [{url, path, source}]；返回 {blocked: [...], allowed: n, rules: [...]}。"""
    groups = parsed["groups"]
    blocked: list[dict] = []
    allowed = 0
    per_rule: dict[tuple[str, str], int] = {}
    for item in targets:
        verdict = decide(item["path"], groups, ua)
        if verdict["allowed"]:
            allowed += 1
            continue
        rule = verdict["rule"]
        blocked.append({"url": item["url"], "path": item["path"],
                        "rule": rule["path"], "source": item.get("source", "")})
        key = (rule["type"], rule["path"])
        per_rule[key] = per_rule.get(key, 0) + 1
    rows = [{"type": t, "path": p, "hits": n} for (t, p), n in
            sorted(per_rule.items(), key=lambda kv: -kv[1])]
    return {"blocked": blocked, "allowed": allowed, "rule_hits": rows}


def export_csv(payload: dict, path: str) -> str:
    import csv

    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["URL", "路径", "来源", "命中规则"])
        for item in payload["blocked"]:
            writer.writerow([item["url"], item["path"], item["source"], item["rule"]])
    return path

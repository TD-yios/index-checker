"""整站审计命令行：适合放进计划任务 / CI，抓完直接出报告。

示例：
    python -m core.audit.cli --site https://www.example.com --excel out.xlsx
    python -m core.audit.cli --sitemap https://www.example.com/sitemap.xml --render --csv csv_dir
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .crawler import crawl
from .extract import coerce_rules
from .options import CrawlOptions
from .report import export_csv, export_report
from .rules import diagnose
from .sitemap import export_sitemap
from .store import AuditStore


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="index-checker-audit", description="整站抓取审计（命令行）")
    p.add_argument("--site", default="", help="起始网址")
    p.add_argument("--list", default="", help="网址列表文件（一行一个）")
    p.add_argument("--sitemap", default="", help="XML Sitemap 地址或本地文件")
    p.add_argument("--render", action="store_true", help="用内置 Chrome 渲染 JS")
    p.add_argument("--render-wait", type=int, default=1200, help="渲染后等待毫秒数")
    p.add_argument("--shots", action="store_true", help="渲染时每页截图")
    p.add_argument("--max-urls", type=int, default=3000)
    p.add_argument("--depth", type=int, default=8)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--timeout", type=int, default=20)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--cookie", default="")
    p.add_argument("--ua", default="")
    p.add_argument("--include", default="", help="只抓匹配的 URL（正则，分号分隔）")
    p.add_argument("--exclude", default="", help="排除匹配的 URL（正则，分号分隔）")
    p.add_argument("--no-robots", action="store_true", help="不遵守 robots.txt")
    p.add_argument("--extract", default="", help="抽取规则 JSON 文件")
    p.add_argument("--excel", default="", help="导出 Excel 的路径")
    p.add_argument("--csv", default="", help="导出 CSV 的目录")
    p.add_argument("--sitemap-out", default="", help="导出 sitemap.xml 的路径")
    p.add_argument("--db", default="", help="指定数据库文件（默认与关键词库共用）")
    p.add_argument("--quiet", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    if not (args.site or args.list or args.sitemap):
        print("需要 --site / --list / --sitemap 之一", file=sys.stderr)
        return 2

    source, source_path = "spider", ""
    site = args.site
    if args.list:
        source, source_path = "list", args.list
    elif args.sitemap:
        source, source_path = "sitemap", args.sitemap

    rules = []
    if args.extract:
        import json

        raw = json.loads(Path(args.extract).read_text(encoding="utf-8-sig"))
        rules = coerce_rules(raw if isinstance(raw, list) else raw.get("rules", []))

    options = CrawlOptions(
        max_urls=args.max_urls, max_depth=args.depth, workers=args.workers,
        timeout=args.timeout, delay=args.delay, respect_robots=not args.no_robots,
        cookie=args.cookie, source=source, source_path=source_path,
        render=args.render, render_wait_ms=args.render_wait, render_shots=args.shots,
        extract_rules=rules, include_regex=args.include, exclude_regex=args.exclude,
    )
    if args.ua:
        options.user_agent = args.ua

    store = AuditStore(Path(args.db) if args.db else None)
    started = time.time()
    try:
        result = crawl(site, options, store=store,
                       on_event=None if args.quiet else _print_event)
        summary = diagnose(store, int(result["run_id"]))
        print(f"抓取完成：{result['urls']} 个 URL，{summary['total']} 个问题 "
              f"（高 {summary['by_severity'].get('高', 0)} / 中 {summary['by_severity'].get('中', 0)} / "
              f"低 {summary['by_severity'].get('低', 0)}），用时 {time.time() - started:.1f}s")
        if args.excel:
            path = export_report(store, int(result["run_id"]), args.excel)
            print(f"Excel：{path}")
        if args.csv:
            files = export_csv(store, int(result["run_id"]), args.csv)
            print("CSV：" + "、".join(str(f) for f in files))
        if args.sitemap_out:
            path = export_sitemap(store, int(result["run_id"]), args.sitemap_out)
            print(f"Sitemap：{path}")
        return 0
    except Exception as exc:                       # noqa: BLE001
        print(f"失败：{type(exc).__name__}：{exc}", file=sys.stderr)
        return 1
    finally:
        store.close()


def _print_event(ev: dict) -> None:
    if ev.get("type") == "page":
        print(f"[{ev.get('crawled', 0)}] {ev.get('status')} {ev.get('url')}")


if __name__ == "__main__":
    raise SystemExit(main())

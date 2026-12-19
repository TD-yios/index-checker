"""整站审计内核的单测：解析、规则、离线抓取，全部不依赖外网。"""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audit.crawler import crawl
from core.audit.options import CrawlOptions
from core.audit.parser import parse_html
from core.audit.rules import diagnose
from core.audit.store import AuditStore
from core.audit import serp
from core.audit import linkrank
from core.audit import directives

HTML = """<!doctype html><html lang="zh-CN"><head>
<title>吉醒通行 · 新能源出行服务</title>
<meta name="description" content="面向企业与个人的新能源出行解决方案，覆盖租车、通勤与充电服务。">
<link rel="canonical" href="/">
</head><body>
<h1>新能源出行</h1><h2>服务范围</h2>
<a href="/about">关于我们</a><a href="/x" rel="nofollow">外部</a>
<img src="/a.png" alt=""><img src="/b.png">
<script type="application/ld+json">{"@type":"WebSite"}</script>
<p>正文内容正文内容正文内容。</p>
</body></html>"""


class ParserTest(unittest.TestCase):
    def test_parse_core_fields(self) -> None:
        page = parse_html(HTML, "https://example.com/")
        self.assertIn("吉醒通行", page.title)
        self.assertTrue(page.meta_description)
        self.assertEqual(page.h1, ["新能源出行"])
        self.assertEqual(page.h2, ["服务范围"])
        self.assertEqual(page.canonical, "https://example.com/")
        self.assertEqual(len(page.links), 2)
        self.assertTrue(page.links[1].nofollow)
        self.assertEqual(len(page.images), 2)
        self.assertEqual(sum(1 for i in page.images if i.alt is None or not i.alt.strip()), 2)
        self.assertEqual(len(page.jsonld), 1)
        self.assertEqual(page.lang, "zh-CN")
        self.assertGreater(page.word_count, 0)

    def test_relative_links_resolved(self) -> None:
        page = parse_html('<a href="../a">x</a>', "https://e.com/dir/page")
        self.assertEqual(page.links[0].href, "https://e.com/a")


class RulesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AuditStore(Path(self.tmp.name) / "t.db")
        self.run_id = self.store.create_run("https://e.com/", {})

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _page(self, **kw) -> dict:
        row = {
            "url": "https://e.com/", "key": "https://e.com/", "status": 200,
            "final_url": "https://e.com/", "content_type": "text/html",
            "size": 1000, "ms": 120, "depth": 0, "inlinks": 0,
            "title": "正常标题正常标题", "title_len": 8, "meta_desc": "描述" * 30,
            "meta_desc_len": 60, "h1": "标题", "h1_count": 1, "h2_count": 2,
            "canonical": "https://e.com/", "canonical_self": 1, "robots": "",
            "indexable": 1, "words": 300, "images": 2, "img_noalt": 0,
            "jsonld": 1, "hreflang": 0, "lang": "zh-CN", "is_https": 1,
            "mixed": 0, "dup_key": "", "error": "",
        }
        row.update(kw)
        self.store.add_page(self.run_id, row)
        return row

    def test_missing_title_and_h1(self) -> None:
        self._page(url="https://e.com/a", key="https://e.com/a", title="", title_len=0,
                   h1_count=0, h1="")
        self.store.flush(force=True)
        self.store.set_inlinks(self.run_id)
        summary = diagnose(self.store, self.run_id)
        kinds = summary["by_kind"]
        self.assertIn("标题缺失", kinds)
        self.assertIn("H1 缺失", kinds)

    def test_duplicate_titles(self) -> None:
        for i in range(3):
            self._page(url=f"https://e.com/{i}", key=f"https://e.com/{i}",
                       title="同一个标题同一个标题", title_len=10)
        self.store.flush(force=True)
        summary = diagnose(self.store, self.run_id)
        self.assertIn("标题重复", summary["by_kind"])

    def test_canonical_and_amp_rules(self) -> None:
        self._page(url="https://e.com/a", key="https://e.com/a",
                   canonical="https://e.com/b", canonical_self=0, canonical_count=2)
        self._page(url="https://e.com/b", key="https://e.com/b",
                   canonical="https://e.com/c", canonical_self=0)
        self._page(url="https://e.com/c", key="https://e.com/c",
                   canonical="https://e.com/c", canonical_self=1)
        self._page(url="https://e.com/amp", key="https://e.com/amp",
                   canonical="", canonical_count=0, is_amp=1)
        self.store.flush(force=True)
        summary = diagnose(self.store, self.run_id)
        self.assertIn("多个 Canonical 标签", summary["by_kind"])
        self.assertIn("Canonical 链", summary["by_kind"])
        self.assertIn("AMP 页面缺少 canonical", summary["by_kind"])

    def test_scope_filter_and_paging(self) -> None:
        self._page(url="https://e.com/page/2", key="https://e.com/page/2",
                   canonical="https://e.com/page/2", canonical_self=1, next_prev="")
        self.store.flush(force=True)
        summary = diagnose(self.store, self.run_id)
        self.assertIn("分页缺少 rel next/prev", summary["by_kind"])

    def test_js_error_rule(self) -> None:
        self._page(url="https://e.com/js", key="https://e.com/js",
                   canonical="https://e.com/js", canonical_self=1,
                   js_errors=1, js_error_text="TypeError: x is undefined")
        self.store.flush(force=True)
        summary = diagnose(self.store, self.run_id)
        self.assertIn("页面 JS 报错", summary["by_kind"])

    def test_hreflang_backlink(self) -> None:
        self._page(url="https://e.com/a", key="https://e.com/a",
                   canonical="https://e.com/a", canonical_self=1)
        self._page(url="https://e.com/b", key="https://e.com/b",
                   canonical="https://e.com/b", canonical_self=1)
        self.store.add_hreflang(self.run_id, "https://e.com/a",
                                [("en", "https://e.com/b")])
        self.store.add_hreflang(self.run_id, "https://e.com/b",
                                [("zh", "https://e.com/a")])
        self.store.add_hreflang(self.run_id, "https://e.com/a",
                                [("ja", "https://e.com/c")])   # c 未抓取，不判
        self.store.flush(force=True)
        summary = diagnose(self.store, self.run_id)
        self.assertNotIn("hreflang 缺少返回链接", summary["by_kind"])

    def test_status_and_orphan(self) -> None:
        self._page(url="https://e.com/404", key="https://e.com/404", status=404,
                   depth=2, inlinks=0)
        self._page(url="https://e.com/orphan", key="https://e.com/orphan",
                   depth=3, inlinks=0)
        self.store.flush(force=True)
        self.store.set_inlinks(self.run_id)
        summary = diagnose(self.store, self.run_id)
        self.assertIn("客户端错误 (4xx)", summary["by_kind"])
        self.assertIn("孤岛页面", summary["by_kind"])


class ScopeFilterTest(unittest.TestCase):
    def test_include_exclude(self) -> None:
        from core.audit.crawler import _Crawler

        crawler = _Crawler.__new__(_Crawler)
        crawler.options = CrawlOptions(include_regex="/blog/", exclude_regex="\\?utm_|/tag/")
        crawler._include = _Crawler._compile_patterns(crawler.options.include_regex)
        crawler._exclude = _Crawler._compile_patterns(crawler.options.exclude_regex)
        self.assertTrue(crawler._in_scope("https://e.com/blog/a"))
        self.assertFalse(crawler._in_scope("https://e.com/about"))
        self.assertFalse(crawler._in_scope("https://e.com/blog/a?utm_source=x"))
        self.assertFalse(crawler._in_scope("https://e.com/blog/tag/seo"))


class _Handler(BaseHTTPRequestHandler):
    pages = {
        "/": '<html><head><title>首页标题够长了吧</title>'
             '<meta name="description" content="首页描述够长够长够长够长够长够长够长够长够长够长够长够长">'
             "</head><body><h1>首页</h1><a href='/a'>A</a><a href='/missing'>B</a></body></html>",
        "/a": '<html><head><title>第二个页面标题</title></head>'
              "<body><h1>A</h1><a href='/'>回首页</a></body></html>",
    }

    def do_GET(self) -> None:  # noqa: N802
        body = self.pages.get(self.path)
        if body is None:
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body>not found</body></html>")
            return
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


class CrawlTest(unittest.TestCase):
    def test_local_site_crawl(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            opts = CrawlOptions(max_urls=10, workers=2, timeout=5, respect_robots=True)
            events: list[dict] = []
            result = crawl(base, opts, store=store, on_event=events.append)
            self.assertEqual(result["urls"], 3)  # / 、/a、/missing
            self.assertGreaterEqual(result["errors"], 1)
            summary = diagnose(store, result["run_id"])
            self.assertIn("客户端错误 (4xx)", summary["by_kind"])
            self.assertTrue(any(e["type"] == "done" for e in events))
            self.assertTrue(store.runs())
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class ExtractTest(unittest.TestCase):
    SAMPLE = """<html><body><h1>整站审计 v3.6</h1>
    <div class="price">￥1,299</div><div class="price">￥2,999</div>
    <a class="buy" href="/cart?sku=9">加入购物车</a>
    <p>库存 42 件，库存 17 件</p></body></html>"""

    def test_css_text_and_attr(self) -> None:
        from core.audit.extract import Extractor

        ex = Extractor([
            {"name": "H1", "mode": "css", "expr": "h1"},
            {"name": "价格", "mode": "css", "expr": "div.price"},
            {"name": "购买链接", "mode": "css", "expr": "a.buy", "attr": "href"},
        ])
        got = dict(ex.run(self.SAMPLE))
        self.assertEqual(got["H1"], "整站审计 v3.6")
        self.assertIn("￥1,299", got["价格"])
        self.assertIn("￥2,999", got["价格"])
        self.assertEqual(got["购买链接"], "/cart?sku=9")

    def test_xpath_and_regex(self) -> None:
        from core.audit.extract import Extractor

        ex = Extractor([
            {"name": "X", "mode": "xpath", "expr": "//div[@class='price']"},
            {"name": "库存", "mode": "regex", "expr": r"库存\s*(\d+)"},
        ])
        got = dict(ex.run(self.SAMPLE))
        self.assertIn("1,299", got["X"])
        self.assertEqual(got["库存"], "42 | 17")

    def test_bad_rule_is_empty_not_crash(self) -> None:
        from core.audit.extract import Extractor

        ex = Extractor([{"name": "坏", "mode": "regex", "expr": "([unclosed"}])
        self.assertEqual(dict(ex.run(self.SAMPLE))["坏"], "")


class SitemapTest(unittest.TestCase):
    def test_parse_urlset_and_index(self) -> None:
        from core.audit.crawler import parse_sitemap

        urlset = ('<?xml version="1.0"?><urlset><url><loc>https://e.com/a</loc></url>'
                  '<url><loc> https://e.com/b </loc></url></urlset>')
        pages, children = parse_sitemap(urlset)
        self.assertEqual(pages, ["https://e.com/a", "https://e.com/b"])
        self.assertEqual(children, [])

        index = ('<sitemapindex><sitemap><loc>https://e.com/s1.xml</loc></sitemap>'
                 "</sitemapindex>")
        pages, children = parse_sitemap(index)
        self.assertEqual(children, ["https://e.com/s1.xml"])
        self.assertEqual(pages, [])

    def test_read_url_list(self) -> None:
        from core.audit.crawler import read_url_list

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "urls.txt"
            path.write_text("# 注释\nhttps://e.com/a\n\nhttps://e.com/b\n不是网址\n"
                            "https://e.com/a\n", encoding="utf-8")
            self.assertEqual(read_url_list(str(path)), ["https://e.com/a", "https://e.com/b"])


class ListModeCrawlTest(unittest.TestCase):
    def test_crawl_from_list_file(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            urls_file = Path(tmp.name) / "urls.txt"
            urls_file.write_text(f"{base}\n{base}a\n{base}missing\n", encoding="utf-8")
            opts = CrawlOptions(max_urls=10, workers=2, timeout=5,
                                source="list", source_path=str(urls_file))
            result = crawl("", opts, store=store)
            self.assertEqual(result["urls"], 3)
            self.assertTrue(store.runs()[0]["site"].startswith("http://127.0.0.1"))
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class ReportCsvTest(unittest.TestCase):
    def test_export_csv_files(self) -> None:
        from core.audit.report import export_csv

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "t.db")
            try:
                run_id = store.create_run("https://e.com/", {})
                store.add_page(run_id, {
                    "url": "https://e.com/", "key": "https://e.com/", "status": 200,
                    "title": "首页", "depth": 0, "ms": 88, "rendered": 1,
                })
                store.add_issue(run_id, "https://e.com/", "标题缺失", "高", "")
                store.add_extract(run_id, "https://e.com/", [("价格", "￥99")])
                store.flush(force=True)
                folder = Path(tmp) / "csv"
                files = export_csv(store, run_id, folder)
                names = {p.name for p in files}
                self.assertEqual(names, {"问题清单.csv", "URL明细.csv", "自定义抽取.csv"})
                text = (folder / "自定义抽取.csv").read_text(encoding="utf-8-sig")
                self.assertIn("价格", text)
                self.assertIn("￥99", text)
                page_csv = (folder / "URL明细.csv").read_text(encoding="utf-8-sig")
                self.assertIn("https://e.com/", page_csv)
            finally:
                store.close()


class CompareTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AuditStore(Path(self.tmp.name) / "t.db")
        self.old = self.store.create_run("https://e.com/", {})
        self.new = self.store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "ms": 50, "depth": 0,
                "indexable": 1, "canonical_self": 1}
        # 旧：首页 + about；新：首页（标题改了、状态变了）+ news
        self.store.add_page(self.old, {**base, "url": "https://e.com/", "key": "https://e.com/",
                                       "title": "旧标题", "canonical": "https://e.com/"})
        self.store.add_page(self.old, {**base, "url": "https://e.com/about", "key": "https://e.com/about",
                                       "title": "关于", "canonical": "https://e.com/about"})
        self.store.add_page(self.new, {**base, "url": "https://e.com/", "key": "https://e.com/",
                                       "status": 500, "title": "新标题", "canonical": "https://e.com/"})
        self.store.add_page(self.new, {**base, "url": "https://e.com/news", "key": "https://e.com/news",
                                       "status": 404, "title": "新闻", "canonical": ""})
        self.store.add_issue(self.old, "https://e.com/about", "标题缺失", "高")
        self.store.add_issue(self.new, "https://e.com/news", "客户端错误 (4xx)", "高")
        self.store.flush(force=True)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_compare_counts(self) -> None:
        from core.audit.compare import compare

        result = compare(self.store, self.old, self.new)
        counts = result["counts"]
        self.assertEqual(counts["added"], 1)          # news
        self.assertEqual(counts["removed"], 1)        # about
        self.assertEqual(counts["status_changed"], 1)
        self.assertEqual(counts["title_changed"], 1)
        self.assertEqual(counts["new_problems"], 1)
        self.assertEqual(counts["fixed"], 1)

    def test_export_compare_sheets(self) -> None:
        from core.audit.compare import export_compare

        path = Path(self.tmp.name) / "cmp.xlsx"
        export_compare(self.store, self.old, self.new, path)
        self.assertGreater(path.stat().st_size, 3000)


class SitemapBuildTest(unittest.TestCase):
    def test_filters_and_xml(self) -> None:
        from core.audit.sitemap import build_sitemap, collect_urls

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "t.db")
            try:
                run = store.create_run("https://e.com/", {})
                base = {"status": 200, "content_type": "text/html", "indexable": 1, "depth": 0}
                store.add_page(run, {**base, "url": "https://e.com/", "key": "https://e.com/",
                                     "canonical": "https://e.com/", "canonical_self": 1})
                store.add_page(run, {**base, "url": "https://e.com/a", "key": "https://e.com/a",
                                     "canonical": "https://e.com/b", "canonical_self": 0})
                store.add_page(run, {**base, "url": "https://e.com/noindex", "key": "https://e.com/noindex",
                                     "indexable": 0})
                store.add_page(run, {**base, "url": "https://e.com/404", "key": "https://e.com/404",
                                     "status": 404})
                store.flush(force=True)
                self.assertEqual(collect_urls(store, run), ["https://e.com/"])
                xml = build_sitemap(store, run)
                self.assertIn("<loc>https://e.com/</loc>", xml)
                self.assertNotIn("/a", xml)
            finally:
                store.close()


class SearchTest(unittest.TestCase):
    def test_regex_search(self) -> None:
        from core.audit.search import search

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "t.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/old-domain", "key": "https://e.com/old-domain",
                                     "status": 200, "content_type": "text/html", "indexable": 1,
                                     "title": "旧域名页面", "depth": 0})
                store.add_page(run, {"url": "https://e.com/fine", "key": "https://e.com/fine",
                                     "status": 200, "content_type": "text/html", "indexable": 1,
                                     "title": "正常页面", "depth": 0})
                store.add_extract(run, "https://e.com/fine", [("品牌", "吉醒通行")])
                store.flush(force=True)
                hits = search(store, run, "旧域名")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["url"], "https://e.com/old-domain")
                hits = search(store, run, "吉醒")
                self.assertEqual(hits[0]["url"], "https://e.com/fine")
                self.assertIn("抽取[品牌]", hits[0]["hits"])
                with self.assertRaises(ValueError):
                    search(store, run, "([bad")
            finally:
                store.close()


class ResourceTest(unittest.TestCase):
    def test_summary_counts_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "t.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_resources(run, "https://e.com/", [("js", "https://e.com/a.js")])
                store.add_resources(run, "https://e.com/x", [("js", "https://e.com/a.js")])
                store.flush(force=True)
                rows = store.resource_summary(run, "js")
                self.assertEqual(rows[0]["url"], "https://e.com/a.js")
                self.assertEqual(rows[0]["pages"], 2)
            finally:
                store.close()


class CliTest(unittest.TestCase):
    def test_cli_exports(self) -> None:
        from core.audit import cli

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            code = cli.main(["--site", base, "--max-urls", "10", "--workers", "2",
                             "--db", str(Path(tmp.name) / "cli.db"),
                             "--excel", str(Path(tmp.name) / "out.xlsx"),
                             "--csv", str(Path(tmp.name) / "csv"),
                             "--sitemap-out", str(Path(tmp.name) / "sitemap.xml"),
                             "--no-robots", "--quiet"])
            self.assertEqual(code, 0)
            self.assertTrue((Path(tmp.name) / "out.xlsx").exists())
            self.assertTrue((Path(tmp.name) / "sitemap.xml").exists())
            self.assertTrue((Path(tmp.name) / "csv" / "URL明细.csv").exists())
        finally:
            tmp.cleanup()
            server.shutdown()


class ResumeTest(unittest.TestCase):
    def test_stop_then_resume_keeps_run(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "r.db")
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            flag = {"stop": False}

            def on_event(ev: dict) -> None:
                if ev.get("type") == "page":
                    flag["stop"] = True          # 抓完第一页就掐断

            first = crawl(base, CrawlOptions(max_urls=10, workers=1, timeout=5, respect_robots=False),
                          store=store, on_event=on_event, should_stop=lambda: flag["stop"])
            run_id = first["run_id"]
            self.assertTrue(first["stopped"])
            self.assertEqual(first["urls"], 1)
            self.assertGreater(store.queue_count(run_id), 0)
            pending = store.unfinished_runs(1)
            self.assertEqual(int(pending[0]["id"]), run_id)

            second = crawl(base, CrawlOptions(max_urls=10, workers=2, timeout=5, respect_robots=False),
                           store=store, resume_run=run_id)
            self.assertEqual(second["run_id"], run_id)     # 复用同一次记录
            self.assertEqual(second["urls"], 3)            # 已抓的不重抓
            self.assertEqual(store.queue_count(run_id), 0)
            rows = store.conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT key) FROM audit_pages WHERE run_id=?", (run_id,)
            ).fetchone()
            self.assertEqual(rows[0], rows[1])             # 无重复页面
            self.assertEqual(store.unfinished_runs(1), [])
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class PdfTest(unittest.TestCase):
    def test_pdf_parse_never_raises(self) -> None:
        from core.audit.pdf import parse_pdf

        info = parse_pdf(b"%PDF-1.4 not really a pdf")
        self.assertIn("pages", info)
        self.assertIn("title", info)
        self.assertEqual(info["pages"], 0)

    def test_pdf_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "p.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/guide.pdf", "key": "https://e.com/guide.pdf",
                                     "status": 200, "content_type": "application/pdf", "depth": 1,
                                     "pdf_pages": 4, "words": 900, "indexable": 1})
                store.flush(force=True)
                summary = diagnose(store, run)
                self.assertIn("PDF 页面（无 HTML 版本）", summary["by_kind"])
            finally:
                store.close()


class LinkPosTest(unittest.TestCase):
    def test_link_position(self) -> None:
        html = """<html><body><header><a href="/h">头部</a></header>
        <nav><a href="/n">导航</a></nav><main><a href="/m">正文</a></main>
        <aside><a href="/s">侧栏</a></aside><footer><a href="/f">页脚</a></footer>
        <p><a href="/b">普通</a></p></body></html>"""
        page = parse_html(html, "https://e.com/")
        got = {link.href: link.pos for link in page.links}
        self.assertEqual(got["https://e.com/h"], "header")
        self.assertEqual(got["https://e.com/n"], "nav")
        self.assertEqual(got["https://e.com/m"], "main")
        self.assertEqual(got["https://e.com/s"], "aside")
        self.assertEqual(got["https://e.com/f"], "footer")
        self.assertEqual(got["https://e.com/b"], "")


class StructureTreeTest(unittest.TestCase):
    def test_fold_paths(self) -> None:
        from ui_audit import structure_tree

        pages = [{"url": "https://e.com/"}, {"url": "https://e.com/news/"},
                 {"url": "https://e.com/news/1"}, {"url": "https://e.com/news/2"},
                 {"url": "https://e.com/about"}]
        tree = structure_tree(pages, {"https://e.com/news/1": 2})
        self.assertEqual(tree["__count"], 5)
        self.assertEqual(tree["__issues"], 2)
        news = tree["__children"]["news"]
        self.assertEqual(news["__count"], 3)
        self.assertEqual(news["__issues"], 2)
        names = set(tree["__children"])
        self.assertEqual(names, {"news", "about", "/"})


class _ThrottleHandler(BaseHTTPRequestHandler):
    hits: dict[str, int] = {}

    def do_GET(self) -> None:  # noqa: N802
        self.hits[self.path] = self.hits.get(self.path, 0) + 1
        if self.path == "/flaky" and self.hits[self.path] == 1:
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"slow down")
            return
        data = (b"<!doctype html><html><head><title>ok</title></head>"
                b"<body><h1>ok</h1></body></html>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


class ThrottleTest(unittest.TestCase):
    def test_retry_on_429(self) -> None:
        _ThrottleHandler.hits = {}
        server = ThreadingHTTPServer(("127.0.0.1", 0), _ThrottleHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            url = f"http://127.0.0.1:{server.server_port}/flaky"
            result = crawl(url, CrawlOptions(max_urls=1, workers=1, timeout=5,
                                             respect_robots=False, throttle_retries=1), store=store)
            row = store.conn.execute(
                "SELECT status, throttled FROM audit_pages WHERE run_id=?",
                (result["run_id"],)).fetchone()
            self.assertEqual(row["status"], 200)
            self.assertEqual(row["throttled"], 1)
            summary = diagnose(store, result["run_id"])
            self.assertIn("抓取被限流（429/503）", summary["by_kind"])
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class SegmentsTest(unittest.TestCase):
    def test_rule_stats_and_export(self) -> None:
        from core.audit.segments import export_segments, segment_rows

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "s.db")
            try:
                run = store.create_run("https://e.com/", {})
                base = {"status": 200, "content_type": "text/html", "indexable": 1}
                for url, status in [("https://e.com/", 200), ("https://e.com/news/1", 200),
                                    ("https://e.com/news/2", 404), ("https://e.com/x", 200)]:
                    store.add_page(run, {**base, "url": url, "key": url, "status": status})
                store.add_issue(run, "https://e.com/news/2", "客户端错误 (4xx)", "高")
                store.flush(force=True)
                rules = [{"name": "首页", "regex": r"^https?://[^/]+/?$"},
                         {"name": "新闻", "regex": r"/news/"}]
                rows = {r["name"]: r for r in segment_rows(store, run, rules)}
                self.assertEqual(rows["首页"]["urls"], 1)
                self.assertEqual(rows["新闻"]["urls"], 2)
                self.assertEqual(rows["新闻"]["errors"], 1)
                self.assertEqual(rows["新闻"]["high"], 1)
                self.assertEqual(rows["未分组"]["urls"], 1)
                path = export_segments(store, run, Path(tmp) / "seg.xlsx", rules)
                self.assertGreater(path.stat().st_size, 3000)
            finally:
                store.close()

    def test_report_cover_and_segment_sheet(self) -> None:
        from openpyxl import load_workbook

        from core.audit.report import export_report

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "c.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/", "key": "https://e.com/",
                                     "status": 200, "content_type": "text/html",
                                     "title": "首页", "indexable": 1})
                store.flush(force=True)
                path = Path(tmp) / "r.xlsx"
                export_report(store, run, path, segments=[{"name": "首页", "regex": "e\\.com/?$"}],
                              title="吉醒通行 SEO 月报", client="吉醒通行")
                wb = load_workbook(path)
                self.assertEqual(wb.sheetnames[0], "封面")
                self.assertIn("概览", wb.sheetnames)
                self.assertIn("分段", wb.sheetnames)
                self.assertEqual(wb["封面"]["B2"].value, "吉醒通行 SEO 月报")
            finally:
                store.close()

    def test_report_distribution_sheet_has_charts(self) -> None:
        from openpyxl import load_workbook

        from core.audit.report import export_report

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "c.db")
            try:
                run = store.create_run("https://e.com/", {})
                for i, status in enumerate((200, 200, 404)):
                    store.add_page(run, {"url": f"https://e.com/p{i}", "key": f"https://e.com/p{i}",
                                         "status": status, "depth": i,
                                         "content_type": "text/html", "indexable": 1})
                store.flush(force=True)
                store.add_issue(run, "https://e.com/p2", "状态码 404", "高", "页面不存在")
                path = export_report(store, run, Path(tmp) / "r.xlsx")
                wb = load_workbook(path)
                self.assertIn("分布图", wb.sheetnames)
                ws = wb["分布图"]
                self.assertGreaterEqual(len(ws._charts), 3)
                self.assertEqual(ws["A1"].value, "状态码")
                self.assertEqual(ws["A2"].value, "200")
                self.assertEqual(ws["B2"].value, 2)
            finally:
                store.close()


class AccessibilityTest(unittest.TestCase):
    def test_parse_a11y_fields(self) -> None:
        html = """<html><head><meta name="viewport" content="width=device-width"></head><body>
        <form><input name="q"><input name="p" aria-label="价格"></form>
        <button></button><button>提交</button>
        <iframe src="/x"></iframe><iframe src="/y" title="视频"></iframe></body></html>"""
        page = parse_html(html, "https://e.com/")
        self.assertEqual(page.viewport, "width=device-width")
        self.assertEqual(page.forms, 1)
        self.assertEqual(page.inputs_unlabeled, 1)
        self.assertEqual(page.iframes, 2)
        self.assertEqual(page.iframe_no_title, 1)
        self.assertEqual(page.buttons_empty, 1)

    def test_a11y_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "a.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/", "key": "https://e.com/",
                                     "status": 200, "content_type": "text/html", "indexable": 1,
                                     "viewport": "", "inputs_unlabeled": 2,
                                     "iframe_no_title": 1, "buttons_empty": 1})
                store.flush(force=True)
                summary = diagnose(store, run)
                for kind in ("移动视口缺失", "表单控件缺少标签", "iframe 缺少标题", "按钮无可读文本"):
                    self.assertIn(kind, summary["by_kind"])
            finally:
                store.close()


class NearDuplicateTest(unittest.TestCase):
    TEXT = ("企业长租方案面向通勤与商务接待，包含司机、保险、充电和维保服务。"
            "车辆以新能源为主，按月计费，可随时增补车辆，合同一年起签。"
            "用车过程中出现故障，平台在两小时内调度替换车，费用由服务方承担。"
            "结算支持月结与季度结算，发票开具增值税专用发票，报销流程简单。")

    def _page(self, store, run, url, text) -> None:
        from core.audit.content import fingerprint

        store.add_page(run, {"url": url, "key": url, "status": 200,
                             "content_type": "text/html", "indexable": 1,
                             "words": 120, "minhash": fingerprint(text)})

    def test_near_duplicate_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "n.db")
            try:
                run = store.create_run("https://e.com/", {})
                self._page(store, run, "https://e.com/a", self.TEXT)
                self._page(store, run, "https://e.com/b",
                           self.TEXT.replace("平台在两小时内调度替换车", "平台在一小时内调度替换车"))
                self._page(store, run, "https://e.com/c", "完全不同的内容，讲的是另一件事。" * 20)
                store.flush(force=True)
                summary = diagnose(store, run)
                self.assertIn("内容近似重复", summary["by_kind"])
                urls_ = {i["url"] for i in store.all_issues(run) if i["kind"] == "内容近似重复"}
                self.assertEqual(urls_, {"https://e.com/a", "https://e.com/b"})
            finally:
                store.close()


class RobotsTest(unittest.TestCase):
    TXT = """User-agent: *
Disallow: /admin
Allow: /admin/public
Disallow: /*.pdf$
Sitemap: https://e.com/sitemap.xml

User-agent: BadBot
Disallow: /
"""

    def test_parse_groups(self) -> None:
        from core.audit import robots

        parsed = robots.parse(self.TXT)
        self.assertEqual([g.agents for g in parsed["groups"]], [["*"], ["badbot"]])
        self.assertEqual(len(parsed["groups"][0].rules), 3)
        self.assertEqual(parsed["sitemaps"], ["https://e.com/sitemap.xml"])

    def test_longest_match_and_allow_tie(self) -> None:
        from core.audit import robots

        groups = robots.parse(self.TXT)["groups"]
        self.assertFalse(robots.decide("/admin/x", groups)["allowed"])
        self.assertTrue(robots.decide("/admin/public/x", groups)["allowed"])
        self.assertTrue(robots.decide("/rent/1", groups)["allowed"])
        # 同长度时 Allow 胜
        tie = robots.parse("User-agent: *\nDisallow: /a\nAllow: /a\n")["groups"]
        self.assertTrue(robots.decide("/a", tie)["allowed"])

    def test_wildcard_and_dollar(self) -> None:
        from core.audit import robots

        groups = robots.parse(self.TXT)["groups"]
        self.assertFalse(robots.decide("/files/a.pdf", groups)["allowed"])
        self.assertTrue(robots.decide("/files/a.pdf?x=1", groups)["allowed"])
        star = robots.parse("User-agent: *\nDisallow: /*/tmp\n")["groups"]
        self.assertFalse(robots.decide("/a/tmp/b", star, "*")["allowed"])

    def test_check_urls_from_store(self) -> None:
        from core.audit import robots

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "rb.db")
            try:
                run = store.create_run("https://e.com/", {})
                for path in ["/", "/admin/panel", "/admin/public/x", "/rent/1"]:
                    url = "https://e.com" + path
                    store.add_page(run, {"url": url, "key": url, "status": 200,
                                         "indexable": 1, "content_type": "text/html"})
                store.add_sitemap(run, ["https://e.com/admin/secret"])
                store.flush(force=True)
                targets = []
                for path in ["/", "/admin/panel", "/admin/public/x", "/rent/1"]:
                    targets.append({"url": "https://e.com" + path, "path": path,
                                    "source": "抓到"})
                targets.append({"url": "https://e.com/admin/secret",
                                "path": "/admin/secret", "source": "Sitemap"})
                payload = robots.check_urls(robots.parse(self.TXT), targets)
                self.assertEqual({b["path"] for b in payload["blocked"]},
                                 {"/admin/panel", "/admin/secret"})
                self.assertEqual(payload["allowed"], 3)
                self.assertEqual(sum(r["hits"] for r in payload["rule_hits"]), 2)
                csv_path = Path(tmp) / "r.csv"
                robots.export_csv(payload, str(csv_path))
                self.assertEqual(len(csv_path.read_text(encoding="utf-8-sig").strip().splitlines()),
                                 3)
            finally:
                store.close()

    def test_fetch_local(self) -> None:
        from core.audit import robots

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):                        # noqa: N802
                if self.path == "/robots.txt":
                    data = self.server.payload.encode()
                    self.send_response(200)
                else:
                    data = b""
                    self.send_response(404)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.payload = self.TXT
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            status, text, url = robots.fetch(f"http://127.0.0.1:{srv.server_port}")
            self.assertEqual(status, 200)
            self.assertIn("Disallow: /admin", text)
            self.assertTrue(url.endswith("/robots.txt"))
        finally:
            srv.shutdown()
            srv.server_close()


class RobotsFetchUrlTest(unittest.TestCase):
    """回归：地址框里已是完整 robots.txt URL 时，不能再拼一次 /robots.txt。"""

    def test_full_robots_url_not_doubled(self) -> None:
        from core.audit import robots

        seen: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):                        # noqa: N802
                seen.append(self.path)
                ok = self.path == "/robots.txt"
                data = b"User-agent: *\nDisallow: /admin\n" if ok else b""
                self.send_response(200 if ok else 404)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}"
            status, text, url = robots.fetch(base + "/robots.txt")
            self.assertEqual(status, 200)
            self.assertIn("Disallow: /admin", text)
            self.assertEqual(seen, ["/robots.txt"])
            self.assertEqual(url, base + "/robots.txt")
            # 尾斜杠 + 目录形式也要收敛到同一个地址
            status2, _t, url2 = robots.fetch(base + "/")
            self.assertEqual(status2, 200)
            self.assertEqual(url2, base + "/robots.txt")
        finally:
            srv.shutdown()
            srv.server_close()


class TextSuggestTest(unittest.TestCase):
    LONG_TITLE = ("北京朝阳整租房源_金台里两居室南北通透近地铁六号线月付可谈"
                  "随时看房业主直租无中介费欢迎咨询预约看房")

    def test_long_title_cut_within_limit(self) -> None:
        from core.audit.textsuggest import (TITLE_MAX_CHARS, TITLE_MAX_PX, analyze_page,
                                            measure)

        res = analyze_page({"url": "https://e.com/a", "title": self.LONG_TITLE,
                            "meta_desc": "", "h1": "金台里两居室"}, brand="住好房")
        rules = {i["rule"]: i for i in res["items"]}
        self.assertIn("标题像素宽度过长", rules)
        item = rules["标题像素宽度过长"]
        self.assertLessEqual(measure(item["suggestion"], 20), TITLE_MAX_PX)
        self.assertLessEqual(len(item["suggestion"]), TITLE_MAX_CHARS)
        self.assertLess(item["suggestion_px"], item["px"])

    def test_short_and_missing_filled_from_h1(self) -> None:
        from core.audit.textsuggest import analyze_page, measure

        res = analyze_page({"url": "https://e.com/b", "title": "租房",
                            "meta_desc": "整租一居室", "h1": "望京整租两居室"}, brand="住好房")
        rules = {i["rule"] for i in res["items"]}
        self.assertEqual(rules, {"标题过短", "描述过短"})
        title = next(i for i in res["items"] if i["rule"] == "标题过短")
        desc = next(i for i in res["items"] if i["rule"] == "描述过短")
        self.assertIn("望京整租两居室", title["suggestion"])
        self.assertIn("住好房", title["suggestion"])
        self.assertLessEqual(measure(title["suggestion"], 20), 561)
        self.assertGreaterEqual(len(desc["suggestion"]), 60)
        self.assertLessEqual(measure(desc["suggestion"], 14), 985)

        empty = analyze_page({"url": "https://e.com/c", "title": "", "meta_desc": "",
                              "h1": ""}, brand="")
        self.assertEqual({i["rule"] for i in empty["items"]}, {"标题缺失", "描述缺失"})
        self.assertTrue(all(i["suggestion"] for i in empty["items"]))

    def test_analyze_counts_and_csv(self) -> None:
        from core.audit.textsuggest import analyze, export_csv

        from core.audit.textpixels import measure

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "tx.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/long", "key": "https://e.com/long",
                                     "status": 200, "indexable": 1, "content_type": "text/html",
                                     "title": self.LONG_TITLE, "meta_desc": "短", "h1": "x",
                                     "title_px": measure(self.LONG_TITLE, 20),
                                     "desc_px": measure("短", 14)})
                store.add_page(run, {"url": "https://e.com/ok", "key": "https://e.com/ok",
                                     "status": 200, "indexable": 1, "content_type": "text/html",
                                     "title": "北京朝阳整租一居室近地铁六号线月付可谈含保洁与维修服务",
                                     "meta_desc": "北京朝阳整租一居室，近地铁六号线，月付可谈，含保洁与维修，家电齐全，"
                                                  "拎包入住，押一付一，随时看房，业主直租无中介费，可开发票，长租有优惠，"
                                                  "欢迎预约看房。",
                                     "h1": "整租一居室",
                                     "title_px": measure("北京朝阳整租一居室近地铁六号线月付可谈含保洁与维修服务", 20),
                                     "desc_px": measure("北京朝阳整租一居室，近地铁六号线，月付可谈，含保洁与维修，家电齐全，"
                                                        "拎包入住，押一付一，随时看房，业主直租无中介费，可开发票，长租有优惠，"
                                                        "欢迎预约看房。", 14)})
                store.add_page(run, {"url": "https://e.com/noindex", "key": "https://e.com/noindex",
                                     "status": 200, "indexable": 0, "content_type": "text/html",
                                     "title": "", "meta_desc": "", "h1": ""})
                store.flush(force=True)
                data = analyze(store, run)
                self.assertEqual(data["total_pages"], 2)      # noindex 页不参与
                self.assertEqual(data["counts"]["标题像素宽度过长"], 1)
                self.assertEqual(data["counts"]["描述过短"], 1)
                csv_path = Path(tmp) / "out.csv"
                export_csv(data, str(csv_path))
                text = csv_path.read_text(encoding="utf-8-sig")
                self.assertIn("规则", text.splitlines()[0])
                total_items = sum(len(r["items"]) for r in data["rows"])
                self.assertEqual(len(text.strip().splitlines()), 1 + total_items)
            finally:
                store.close()

    def test_counts_match_diagnose(self) -> None:
        """视图与问题清单同一口径：同一批页面，两边计数必须一致。"""
        from core.audit.rules import diagnose
        from core.audit.textsuggest import analyze

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "cmp.db")
            try:
                run = store.create_run("https://e.com/", {})
                rows = [
                    {"url": "https://e.com/1", "title": self.LONG_TITLE,
                     "meta_desc": "短", "h1": "金台里两居室"},
                    {"url": "https://e.com/2", "title": "租房", "meta_desc": "",
                     "h1": "望京整租两居室"},
                    {"url": "https://e.com/3", "title": "北京朝阳整租一居室近地铁六号线月付可谈含保洁",
                     "meta_desc": "北京朝阳整租一居室，近地铁六号线，月付可谈，含保洁与维修，家电齐全，"
                                  "拎包入住，押一付一，随时看房，业主直租无中介费，可开发票，长租有优惠，"
                                  "欢迎预约看房。", "h1": "整租一居室"},
                ]
                for row in rows:
                    row.update({"key": row["url"], "status": 200, "indexable": 1,
                                "content_type": "text/html", "words": 300,
                                "h1_count": 1, "h2_count": 2, "title_len": len(row["title"]),
                                "meta_desc_len": len(row["meta_desc"]),
                                "title_px": __import__("core.audit.textpixels", fromlist=["measure"]).measure(row["title"], 20),
                                "desc_px": __import__("core.audit.textpixels", fromlist=["measure"]).measure(row["meta_desc"], 14)})
                    store.add_page(run, row)
                store.flush(force=True)
                summary = diagnose(store, run)
                view = analyze(store, run)["counts"]
                for rule in ["标题过长", "标题过短", "标题像素宽度过长",
                             "描述过长", "描述过短", "描述像素宽度过长"]:
                    self.assertEqual(view[rule], int(summary["by_kind"].get(rule, 0)), rule)
            finally:
                store.close()


class SitemapCoverageViewTest(unittest.TestCase):
    def _page(self, store, run, url, status=200, indexable=1, ctype="text/html") -> None:
        store.add_page(run, {"url": url, "key": url, "status": status,
                             "content_type": ctype, "indexable": indexable, "words": 300})

    def test_buckets(self) -> None:
        from core.audit.sitemapcov import coverage

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "sm.db")
            try:
                run = store.create_run("https://e.com/", {})
                self._page(store, run, "https://e.com/ok")
                self._page(store, run, "https://e.com/extra")
                self._page(store, run, "https://e.com/gone", status=404, indexable=0)
                self._page(store, run, "https://e.com/noindex", indexable=0)
                self._page(store, run, "https://e.com/pic.png", ctype="image/png")
                store.add_sitemap(run, ["https://e.com/ok", "https://e.com/gone",
                                        "https://e.com/noindex", "https://e.com/pic.png",
                                        "https://e.com/unseen"])
                store.flush(force=True)
                data = coverage(store, run)
                st = data["stats"]
                self.assertEqual(data["both"], ["https://e.com/ok"])
                self.assertEqual([r["url"] for r in data["declared_missing"]],
                                 ["https://e.com/unseen"])
                self.assertEqual({r["url"] for r in data["declared_blocked"]},
                                 {"https://e.com/gone", "https://e.com/noindex",
                                  "https://e.com/pic.png"})
                self.assertEqual([r["url"] for r in data["crawled_missing"]],
                                 ["https://e.com/extra"])
                self.assertEqual(st["declared"], 5)
                self.assertEqual(st["indexable_pages"], 2)
            finally:
                store.close()

    def test_extra_urls_merge_and_dedup(self) -> None:
        from core.audit.sitemapcov import coverage

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "sm2.db")
            try:
                run = store.create_run("https://e.com/", {})
                self._page(store, run, "https://e.com/a")
                store.add_sitemap(run, ["https://e.com/a"])
                store.flush(force=True)
                data = coverage(store, run, extra_urls=["https://e.com/a", "https://e.com/b"])
                self.assertEqual(data["stats"]["declared"], 2)
                self.assertEqual(data["both"], ["https://e.com/a"])
                self.assertEqual([r["url"] for r in data["declared_missing"]],
                                 ["https://e.com/b"])
            finally:
                store.close()

    def test_fetch_sitemapindex(self) -> None:
        from core.audit.sitemapcov import fetch_sitemaps

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):                        # noqa: N802
                if self.path == "/sitemap.xml":
                    body = ('<?xml version="1.0"?><sitemapindex>'
                            "<sitemap><loc>http://127.0.0.1:%d/sub.xml</loc></sitemap>"
                            "</sitemapindex>" % self.server.server_port)
                else:
                    body = ('<?xml version="1.0"?><urlset>'
                            "<url><loc>https://e.com/1</loc></url>"
                            "<url><loc>https://e.com/2</loc></url></urlset>")
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            pages, files = fetch_sitemaps(f"http://127.0.0.1:{srv.server_port}/sitemap.xml")
            self.assertEqual(pages, ["https://e.com/1", "https://e.com/2"])
            self.assertEqual(len(files), 2)
            self.assertTrue(all(f["status"] == 200 for f in files))
        finally:
            srv.shutdown()
            srv.server_close()


class DupGroupTest(unittest.TestCase):
    TEXT = NearDuplicateTest.TEXT

    def _page(self, store, run, url, text, dup_key="") -> None:
        from core.audit.content import fingerprint

        store.add_page(run, {"url": url, "key": url, "status": 200,
                             "content_type": "text/html", "indexable": 1,
                             "words": 120, "minhash": fingerprint(text),
                             "dup_key": dup_key})

    def test_exact_and_near_groups(self) -> None:
        from core.audit.dupgroup import build_groups

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "g.db")
            try:
                run = store.create_run("https://e.com/", {})
                self._page(store, run, "https://e.com/a", self.TEXT, "k1")
                self._page(store, run, "https://e.com/a-copy", self.TEXT, "k1")
                self._page(store, run, "https://e.com/b",
                           self.TEXT.replace("平台在两小时内调度替换车", "平台在一小时内调度替换车"))
                self._page(store, run, "https://e.com/solo", "完全不同的内容，讲的是另一件事。" * 20, "k2")
                store.flush(force=True)
                data = build_groups(store, run)
                self.assertEqual(len(data["groups"]), 1)
                group = data["groups"][0]
                self.assertEqual(group["kind"], "近似重复")
                self.assertEqual(group["size"], 3)
                self.assertEqual({m["url"] for m in group["urls"]},
                                 {"https://e.com/a", "https://e.com/a-copy", "https://e.com/b"})
                self.assertGreater(group["sim"], 0.9)
            finally:
                store.close()

    def test_exact_only_group_is_identical(self) -> None:
        from core.audit.dupgroup import build_groups

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "g2.db")
            try:
                run = store.create_run("https://e.com/", {})
                other = "另一套文案，讲的是租车年检与保险理赔流程，与前面的正文完全不重叠。" * 10
                self._page(store, run, "https://e.com/x", self.TEXT, "same")
                self._page(store, run, "https://e.com/y", self.TEXT, "same")
                self._page(store, run, "https://e.com/z", other, "diff")
                store.flush(force=True)
                groups = build_groups(store, run)["groups"]
                self.assertEqual(len(groups), 1)
                self.assertEqual(groups[0]["kind"], "完全相同")
                self.assertEqual(groups[0]["sim"], 1.0)
                self.assertEqual(groups[0]["size"], 2)
            finally:
                store.close()

    def test_no_duplicates(self) -> None:
        from core.audit.dupgroup import build_groups

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "g3.db")
            try:
                run = store.create_run("https://e.com/", {})
                self._page(store, run, "https://e.com/1", self.TEXT, "a")
                self._page(store, run, "https://e.com/2",
                           "第二个页面讲售后维修预约与配件价格，内容与首页没有交集。" * 10, "b")
                store.flush(force=True)
                self.assertEqual(build_groups(store, run)["groups"], [])
            finally:
                store.close()


class DashboardTest(unittest.TestCase):
    def test_distributions(self) -> None:
        from core.audit.dashboard import distributions

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "d.db")
            try:
                run = store.create_run("https://e.com/", {})
                base = {"content_type": "text/html", "indexable": 1}
                rows = [("https://e.com/", 200, 0, 120, 20 * 1024),
                        ("https://e.com/a", 301, 1, 600, 80 * 1024),
                        ("https://e.com/b", 404, 1, 2500, 400 * 1024),
                        ("https://e.com/c", 0, 2, 0, 0)]
                for url, status, depth, ms, size in rows:
                    store.add_page(run, {**base, "url": url, "key": url, "status": status,
                                         "depth": depth, "ms": ms, "size": size,
                                         "indexable": 0 if status == 404 else 1})
                store.add_issue(run, "https://e.com/b", "客户端错误 (4xx)", "高")
                store.flush(force=True)
                data = distributions(store, run)
                self.assertEqual(data["total"], 4)
                status = dict(data["status"])
                self.assertEqual(status["200"], 1)
                self.assertEqual(status["抓取失败"], 1)
                self.assertEqual(dict(data["depth"])["2 层"], 1)
                self.assertEqual(data["issues"][0][0], "客户端错误 (4xx)")
                self.assertEqual(data["issues"][0][1], "高")
                self.assertEqual(dict(data["indexable"])["不可索引"], 1)
                self.assertTrue(any(label == "≥2s" for label, _ in data["ms"]))
                self.assertTrue(any(label == "≥1MB" or label == "0.3-1MB" for label, _ in data["size"]))
            finally:
                store.close()


class AcceptanceTest(unittest.TestCase):
    """v6.25：验收报告——结论、已修复清单、待办 Top N 与 Word 导出。"""

    BASE = {"status": 200, "content_type": "text/html", "indexable": 1, "title": "标题",
            "h1": "H1", "words": 200, "title_count": 1}

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "acc.db")
        self.addCleanup(store.close)
        self.tmp = tmp
        return store

    def _two_runs(self, store):
        old = store.create_run("https://e.com/", {})
        for path in ("a", "b"):
            store.add_page(old, {**self.BASE, "url": f"https://e.com/{path}", "key": path,
                                 "sec_csp": 0, "sec_xfo": 0})
        store.flush(force=True)
        diagnose(store, old)
        new = store.create_run("https://e.com/", {})
        for path in ("a", "b"):
            store.add_page(new, {**self.BASE, "url": f"https://e.com/{path}", "key": path,
                                 "sec_csp": 1, "sec_xfo": 1})
        store.flush(force=True)
        diagnose(store, new)
        return old, new

    def test_payload(self) -> None:
        from core.audit import acceptance

        store = self._store()
        old, new = self._two_runs(store)
        payload = acceptance.build(store, new, old, limit=5)

        self.assertEqual(payload["run"]["id"], new)
        self.assertEqual(payload["base_run_id"], old)
        self.assertEqual(payload["stats"]["urls"], 2)
        kinds = {item["kind"] for item in payload["fixed"]}
        self.assertIn("缺少 CSP 头", kinds)
        self.assertIn("缺少 X-Frame-Options", kinds)
        csp = next(i for i in payload["fixed"] if i["kind"] == "缺少 CSP 头")
        self.assertEqual(csp["pages"], 2)
        self.assertEqual(len(csp["urls"]), 2)
        self.assertLessEqual(len(payload["todo"]), 5)
        self.assertEqual(payload["todo"][0]["rank"], 1)
        text = acceptance.headline(payload)
        self.assertIn("本轮抓取 2 个 URL", text)
        self.assertIn(f"与 #{old} 相比", text)

    def test_export_docx(self) -> None:
        from docx import Document

        from core.audit import acceptance

        store = self._store()
        old, new = self._two_runs(store)
        payload = acceptance.build(store, new, old, limit=5)
        out = acceptance.export_docx(payload, Path(self.tmp.name) / "验收报告.docx")
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 8000)

        doc = Document(str(out))
        self.assertEqual(doc.paragraphs[0].text, "整站审计验收报告")
        heads = [p.text for p in doc.paragraphs]
        self.assertIn("结论", heads)
        self.assertIn("本轮已修复", heads)
        self.assertIn("待办 Top 5", heads)
        self.assertEqual(doc.tables[0].rows[0].cells[0].text, "站点")

    def test_first_run_without_base(self) -> None:
        from core.audit import acceptance

        store = self._store()
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {**self.BASE, "url": "https://e.com/a", "key": "a"})
        store.flush(force=True)
        diagnose(store, run)

        payload = acceptance.build(store, run, None, limit=5)
        self.assertIsNone(payload["compare"])
        self.assertEqual(payload["fixed"], [])
        self.assertEqual(payload["base_run_id"], 0)
        self.assertNotIn("相比", acceptance.headline(payload))
        out = acceptance.export_docx(payload, Path(self.tmp.name) / "first.docx")
        self.assertTrue(out.exists())


class TrendTest(unittest.TestCase):
    """v6.23：整站趋势——同一站点多次抓取的问题数与严重度分布。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "trend.db")
        self.addCleanup(store.close)
        return store

    def test_series_counts_and_order(self) -> None:
        from core.audit import trend

        store = self._store()
        runs = []
        for counts in ((3, 2, 1), (1, 1, 0), (2, 0, 0)):
            run = store.create_run("https://e.com/", {})
            for severity, count in zip(("高", "中", "低"), counts):
                for i in range(count):
                    store.add_issue(run, f"https://e.com/{severity}{i}", "标题缺失", severity)
            runs.append(run)
        store.flush(force=True)

        payload = trend.series(store, runs[-1], limit=10)
        self.assertEqual([p["run_id"] for p in payload["points"]], runs)
        self.assertEqual([p["issues"] for p in payload["points"]], [6, 2, 2])
        self.assertEqual([(p["high"], p["mid"], p["low"]) for p in payload["points"]],
                         [(3, 2, 1), (1, 1, 0), (2, 0, 0)])
        self.assertEqual((payload["first"], payload["last"], payload["delta"]), (6, 2, -4))
        self.assertEqual(payload["best"]["run_id"], runs[1])
        self.assertEqual(payload["peak"]["run_id"], runs[0])
        self.assertEqual(payload["runs"], 3)

    def test_limit_keeps_latest(self) -> None:
        from core.audit import trend

        store = self._store()
        runs = []
        for i in range(4):
            run = store.create_run("https://e.com/", {})
            for j in range(i + 1):
                store.add_issue(run, f"https://e.com/{j}", "标题缺失", "低")
            runs.append(run)
        store.flush(force=True)

        payload = trend.series(store, runs[-1], limit=2)
        self.assertEqual([p["run_id"] for p in payload["points"]], runs[-2:])
        self.assertEqual([p["issues"] for p in payload["points"]], [3, 4])

    def test_other_site_ignored_and_summary(self) -> None:
        from core.audit import trend

        store = self._store()
        first = store.create_run("https://e.com/", {})
        store.add_issue(first, "https://e.com/a", "H1 缺失", "高")
        second = store.create_run("https://e.com/", {})
        other = store.create_run("https://other.com/", {})
        for i in range(9):
            store.add_issue(other, f"https://other.com/{i}", "H1 缺失", "高")
        store.flush(force=True)

        payload = trend.series(store, second, limit=10)
        self.assertEqual([p["run_id"] for p in payload["points"]], [first, second])
        self.assertEqual(payload["last"], 0)
        text = trend.summary(payload)
        self.assertIn("最近 2 次抓取", text)
        self.assertIn("1 → 0", text)

    def test_single_run_has_no_summary(self) -> None:
        from core.audit import trend

        store = self._store()
        run = store.create_run("https://e.com/", {})
        store.flush(force=True)
        payload = trend.series(store, run)
        self.assertEqual(len(payload["points"]), 1)
        self.assertEqual(trend.summary(payload), "")


class StructIssueTest(unittest.TestCase):
    """v6.28：结构层 20 条规则——重复标签、位置错误、robots 细指令、社媒标签、协议相对、GA 参数。"""

    def _row(self, **extra) -> dict:
        base = {
            "url": "https://e.com/a", "key": "a", "status": 200,
            "content_type": "text/html; charset=utf-8", "indexable": 1,
            "title": "标题", "h1": "H1", "words": 300, "title_count": 1,
        }
        base.update(extra)
        return base

    def _kinds(self, row: dict) -> set[str]:
        from core.audit import rules as rules_mod

        sql_row = {
            "url": row["url"], "desc_count": 0, "desc_outside_head": 0,
            "canonical_distinct": 0, "canonical_bad_attrs": 0,
            "head_tag_count": 0, "body_tag_count": 0, "body_before_html": 0,
            "robots": "", "xrobots": "", "frag_meta": 0, "proto_rel": 0, "old_ajax": 0,
            "og_url": "", "canonical": "", "tw_image_status": 0, "tw_image_size": 0,
            "tw_image_w": 0, "tw_image_h": 0, "og_image_type": "", "tw_image_type": "",
            "res_big": 0, "res_max_kb": 0, "assets_kb": 0,
            "res_blocked": 0, "res_blocked_sample": "",
            "og_dup": 0, "tw_dup": 0, "tw_property": 0, "tw_outside_head": 0,
            "tw_image_relative": 0,
        }
        sql_row.update({k: v for k, v in row.items() if k in sql_row})
        return {item[1] for item in rules_mod._struct_issues(sql_row)}

    def test_duplicate_and_position(self) -> None:
        kinds = self._kinds(self._row(desc_count=2, head_tag_count=2, body_tag_count=2,
                                      canonical_distinct=2, body_before_html=1))
        self.assertEqual(kinds, {"多个描述标签", "多个 head 标签", "多个 body 标签",
                                 "Canonical 冲突", "body 在 html 之前"})

    def test_robots_directives_from_header(self) -> None:
        kinds = self._kinds(self._row(xrobots="noindex, noydir, notranslate"))
        self.assertEqual(kinds, {"noydir 指令", "notranslate 指令"})
        self.assertEqual(self._kinds(self._row(robots="noodp,noimageindex")),
                         {"noodp 指令", "noimageindex 指令"})

    def test_url_level(self) -> None:
        kinds = self._kinds(self._row(url="https://e.com/a?utm_source=x&gclid=1"))
        self.assertIn("URL 含 GA 跟踪参数", kinds)
        self.assertIn("旧 AJAX 抓取方案", self._kinds(self._row(url="https://e.com/#!/a")))
        self.assertIn("旧 AJAX 抓取方案", self._kinds(self._row(old_ajax=3)))
        self.assertEqual(self._kinds(self._row(frag_meta=1, proto_rel=2)),
                         {"meta fragment 标签", "协议相对资源链接"})

    def test_social_tags(self) -> None:
        kinds = self._kinds(self._row(og_dup=1, tw_dup=2, tw_property=1,
                                      tw_outside_head=1, tw_image_relative=1))
        self.assertEqual(kinds, {"OG 标签重复", "X 卡片标签重复", "X 卡片用 property 声明",
                                 "X 卡片在 head 外", "X 卡片图片为相对地址"})

    def test_social_images_and_og_url(self) -> None:
        kinds = self._kinds(self._row(
            og_url="https://e.com/other", canonical="https://e.com/a",
            tw_image_status=200, tw_image_size=6 * 1024 * 1024,
            tw_image_w=600, tw_image_h=600))
        self.assertEqual(kinds, {"OG URL 与 canonical 不一致", "X 卡片图片超过 5MB",
                                 "X 卡片图片尺寸不符"})
        self.assertEqual(self._kinds(self._row(tw_image_status=404)),
                         {"X 卡片图片非 200"})
        # 未探测（status=0）时一条都不该报
        self.assertEqual(self._kinds(self._row(tw_image_size=6 * 1024 * 1024)), set())
        # og:url 与 canonical 一致不报
        self.assertEqual(self._kinds(self._row(og_url="https://e.com/a",
                                               canonical="https://e.com/a")), set())

    def test_image_type_and_assets(self) -> None:
        kinds = self._kinds(self._row(og_image_type="svg", tw_image_status=200,
                                      tw_image_type="gif", tw_image_w=1200,
                                      tw_image_h=630, tw_image_size=1024,
                                      res_big=2, res_max_kb=3400))
        self.assertEqual(kinds, {"OG 图格式不支持", "X 卡片图片格式不支持",
                                 "资源文件超过 2MB"})
        self.assertEqual(self._kinds(self._row(og_image_type="png")), set())

    def test_blocked_resources(self) -> None:
        self.assertEqual(
            self._kinds(self._row(res_blocked=2, res_blocked_sample="/img/a.png、/js/app.js")),
            {"资源被 robots 挡住"})
        self.assertEqual(self._kinds(self._row()), set())

    def test_robots_blocked_resources_helper(self) -> None:
        from core.audit import robots as robots_mod
        from core.audit.crawler import blocked_resources

        parsed = robots_mod.parse("User-agent: *\nDisallow: /img/\nDisallow: /js/app.js\n")
        got = blocked_resources(["/img/a.png", "/js/app.js", "/css/s.css", "data:x",
                                 "/img/b.png?w=1"],
                                "https://e.com/post", parsed)
        self.assertEqual(got, ["/img/a.png", "/js/app.js", "/img/b.png?w=1"])
        self.assertEqual(blocked_resources(["/img/a.png"], "https://e.com/", {}), [])

    def test_clean_row_has_no_struct_issues(self) -> None:
        self.assertEqual(self._kinds(self._row()), set())

    def test_diagnose_persists_struct_issues(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "struct.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "title": "标题", "h1": "H1", "words": 300, "title_count": 1}
        store.add_page(run, {**base, "url": "https://e.com/a", "key": "a", "desc_count": 2})
        store.add_page(run, {**base, "url": "https://e.com/b", "key": "b"})
        store.flush(force=True)
        diagnose(store, run)
        rows = store.conn.execute(
            "SELECT url, kind FROM audit_issues WHERE run_id=? AND kind='多个描述标签'",
            (run,)).fetchall()
        self.assertEqual([r["url"] for r in rows], ["https://e.com/a"])



class AmpRuleTest(unittest.TestCase):
    """v6.30：AMP 家族八条——缺 boilerplate / v0.js / 禁用 HTML / 组件缺尺寸 / canonical 指向 AMP
    或不可索引页 / 非 AMP 缺回链 / 缺 html amp 标记。"""

    def test_parser_collects_amp_facts(self) -> None:
        html = ("<!doctype html><html amp lang='zh'><head><meta charset='utf-8'>"
                "<title>AMP</title><link rel='canonical' href='/post'>"
                "<script async src='https://cdn.ampproject.org/v0.js'></script>"
                "<style amp-boilerplate>body{visibility:hidden}</style>"
                "<style amp-custom>h1{color:#000}</style></head>"
                "<body style='margin:0'><amp-img src='/a.png' width='600' height='400'></amp-img>"
                "<amp-img src='/b.png'></amp-img><img src='/c.png' onclick='go()'>"
                "<script>var a=1;</script></body></html>")
        page = parse_html(html, "https://e.com/amp/p1")
        self.assertTrue(page.amp)
        self.assertTrue(page.amp_boilerplate)
        self.assertTrue(page.amp_script)
        self.assertTrue(page.amp_custom)
        self.assertEqual(page.amp_img_no_dim, 1)
        self.assertEqual(page.amp_inline_style, 1)
        self.assertEqual(page.amp_on_handler, 1)
        self.assertEqual(page.amp_bad_script, 1)

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "amp.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html; charset=utf-8",
                "indexable": 1, "title": "标题", "h1": "H1", "words": 300,
                "title_count": 1, "size": 2048, "has_head": 1, "has_body": 1}
        store.add_page(run, {**base, "url": "https://e.com/amp1", "key": "https://e.com/amp1",
                             "is_amp": 1, "canonical": "https://e.com/amp2"})
        store.add_page(run, {**base, "url": "https://e.com/amp2", "key": "https://e.com/amp2",
                             "is_amp": 1, "amp_boilerplate": 1, "amp_script": 1,
                             "canonical": "https://e.com/post"})
        store.add_page(run, {**base, "url": "https://e.com/post", "key": "https://e.com/post",
                             "indexable": 0, "robots": "noindex"})
        store.add_page(run, {**base, "url": "https://e.com/page", "key": "https://e.com/page",
                             "amp_link": "https://e.com/amp3"})
        store.add_page(run, {**base, "url": "https://e.com/amp3", "key": "https://e.com/amp3"})
        store.add_page(run, {**base, "url": "https://e.com/amp4", "key": "https://e.com/amp4",
                             "is_amp": 1, "amp_boilerplate": 1, "amp_script": 1,
                             "images": 2, "amp_inline_style": 1, "amp_img_no_dim": 1,
                             "canonical": "https://e.com/post2"})
        store.add_page(run, {**base, "url": "https://e.com/post2", "key": "https://e.com/post2",
                             "amp_link": "https://e.com/amp4"})
        store.flush(force=True)
        diagnose(store, run)
        return store, run

    def _hit(self, store, run, kind) -> list[str]:
        return sorted(r["url"] for r in store.conn.execute(
            "SELECT url FROM audit_issues WHERE run_id=? AND kind=?", (run, kind)))

    def test_amp_structure_rules(self) -> None:
        store, run = self._store()
        self.assertEqual(self._hit(store, run, "AMP 缺 boilerplate"), ["https://e.com/amp1"])
        self.assertEqual(self._hit(store, run, "AMP 缺 v0.js 脚本"), ["https://e.com/amp1"])
        self.assertEqual(self._hit(store, run, "AMP 用了禁用 HTML"), ["https://e.com/amp4"])
        self.assertEqual(self._hit(store, run, "AMP 组件缺尺寸"), ["https://e.com/amp4"])

    def test_amp_canonical_and_links(self) -> None:
        store, run = self._store()
        self.assertEqual(self._hit(store, run, "AMP canonical 指向 AMP"), ["https://e.com/amp1"])
        self.assertEqual(self._hit(store, run, "AMP canonical 指向不可索引页"),
                         ["https://e.com/amp2"])
        self.assertEqual(self._hit(store, run, "非 AMP 页缺 amphtml 回链"),
                         ["https://e.com/amp1", "https://e.com/amp2"])
        self.assertEqual(self._hit(store, run, "缺少 html amp 标记"), ["https://e.com/page"])


class PaginationCarbonTest(unittest.TestCase):
    """v6.29：分页锚文本 / 分页不可索引 / 碳排评级 F——三条都要真落到对应页面。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "pc.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html; charset=utf-8",
                "indexable": 1, "title": "标题", "h1": "H1", "words": 300,
                "title_count": 1, "size": 2048}
        store.add_page(run, {**base, "url": "https://e.com/p2", "key": "p2",
                             "next_url": "https://e.com/p3"})
        store.add_page(run, {**base, "url": "https://e.com/p3", "key": "p3"})
        store.add_page(run, {**base, "url": "https://e.com/p4", "key": "p4",
                             "next_url": "https://e.com/p5"})
        store.add_page(run, {**base, "url": "https://e.com/p5", "key": "p5"})
        store.add_page(run, {**base, "url": "https://e.com/p6", "key": "p6",
                             "next_url": "https://e.com/p7", "indexable": 0,
                             "robots": "noindex"})
        store.add_page(run, {**base, "url": "https://e.com/huge", "key": "huge",
                             "size": 3 * 1024 * 1024})
        from core.audit import urls as urls_mod

        store.add_links(run, "p2", [{"dst_key": urls_mod.key("https://e.com/p3"),
                                     "anchor": "下一页", "internal": True}])
        store.flush(force=True)
        diagnose(store, run)
        return store, run

    def test_pagination_anchor_presence(self) -> None:
        store, run = self._store()
        rows = store.conn.execute(
            "SELECT url FROM audit_issues WHERE run_id=? AND kind='分页地址未出现在锚文本'",
            (run,)).fetchall()
        self.assertEqual(sorted(r["url"] for r in rows),
                         ["https://e.com/p4", "https://e.com/p6"])

    def test_non_indexable_pagination(self) -> None:
        store, run = self._store()
        rows = store.conn.execute(
            "SELECT url FROM audit_issues WHERE run_id=? AND kind='分页页不可索引'",
            (run,)).fetchall()
        self.assertEqual([r["url"] for r in rows], ["https://e.com/p6"])

    def test_carbon_rating_f(self) -> None:
        store, run = self._store()
        rows = store.conn.execute(
            "SELECT url, detail FROM audit_issues WHERE run_id=? AND kind='碳排评级 F'",
            (run,)).fetchall()
        self.assertEqual([r["url"] for r in rows], ["https://e.com/huge"])
        self.assertIn("g CO2e", rows[0]["detail"])



class ReportFileTest(unittest.TestCase):
    """v6.26：报告插图与 PDF——同一份 payload 出 Word / PDF 两种交付。"""

    BASE = AcceptanceTest.BASE

    def _payload(self):
        from core.audit import acceptance

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp
        store = AuditStore(Path(tmp.name) / "rf.db")
        self.addCleanup(store.close)
        old = store.create_run("https://e.com/", {})
        for path in ("a", "b"):
            store.add_page(old, {**self.BASE, "url": f"https://e.com/{path}", "key": path,
                                 "sec_csp": 0})
        store.flush(force=True)
        diagnose(store, old)
        new = store.create_run("https://e.com/", {})
        for path in ("a", "b"):
            store.add_page(new, {**self.BASE, "url": f"https://e.com/{path}", "key": path,
                                 "sec_csp": 1, "og_missing": 1})
        store.flush(force=True)
        diagnose(store, new)
        return acceptance.build(store, new, old, limit=5)

    def test_html_contains_sections(self) -> None:
        from core.audit import acceptance

        html = acceptance.report_html(self._payload(), "chart.png")
        self.assertIn("整站审计验收报告", html)
        self.assertIn("本轮已修复", html)
        self.assertIn("待办 Top", html)
        self.assertIn("缺少 CSP 头", html)
        self.assertIn("chart.png", html)
        # 级别底色与长地址软换行
        self.assertIn("#FFF4E5", html)
        self.assertIn("\u200b", html)

    def test_chart_png_and_pdf(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextDocument
        from PySide6.QtWidgets import QApplication

        from core.audit import acceptance
        from ui_audit import trend_png

        app = QApplication.instance() or QApplication([])  # noqa: F841
        payload = self._payload()
        chart = trend_png(payload["trend"]["points"], Path(self.tmp.name) / "trend.png")
        self.assertIsNotNone(chart)
        self.assertGreater(chart.stat().st_size, 3000)

        doc = acceptance.pdf_document(payload, chart)
        self.assertFalse(doc.resource(QTextDocument.ImageResource, QUrl(chart.name)).isNull())

        pdf = acceptance.export_pdf(payload, Path(self.tmp.name) / "报告.pdf", chart_png=chart)
        self.assertTrue(pdf.exists())
        self.assertGreater(pdf.stat().st_size, 10000)
        self.assertEqual(pdf.read_bytes()[:4], b"%PDF")

    def test_soft_wrap_keeps_text(self) -> None:
        from core.audit import acceptance

        url = "https://example.com/very/long/path/segment/that/keeps/going/and/going/page.html"
        wrapped = acceptance.soft_wrap(url)
        self.assertIn("\u200b", wrapped)
        self.assertEqual(wrapped.replace("\u200b", ""), url)
        self.assertEqual(acceptance.soft_wrap("https://a.com/x"), "https://a.com/x")

    def test_pdf_pages_have_footer(self) -> None:
        from PySide6.QtWidgets import QApplication

        from core.audit import acceptance
        from ui_audit import trend_png

        app = QApplication.instance() or QApplication([])  # noqa: F841
        self.assertEqual(acceptance.pdf_footer_text(2, 3), "第 2 / 3 页")

        payload = self._payload()
        chart = trend_png(payload["trend"]["points"], Path(self.tmp.name) / "trend3.png")
        pages = acceptance.pdf_page_images(payload, chart, limit=1)
        self.assertEqual(len(pages), 1)
        self.assertGreater(pages[0].width(), 1000)
        # 页脚印的是浅灰字，页面底部必须存在非纯白像素（正文可能提前结束）
        band = [(x, y) for x in range(60, 900, 10)
                for y in range(pages[0].height() - 190, pages[0].height() - 60, 4)]
        self.assertTrue(any(pages[0].pixelColor(x, y).red() < 250 for x, y in band))

    def test_docx_embeds_chart(self) -> None:
        from PySide6.QtWidgets import QApplication
        from docx import Document

        from core.audit import acceptance
        from ui_audit import trend_png

        app = QApplication.instance() or QApplication([])  # noqa: F841
        payload = self._payload()
        chart = trend_png(payload["trend"]["points"], Path(self.tmp.name) / "trend2.png")
        out = acceptance.export_docx(payload, Path(self.tmp.name) / "带图.docx", chart_png=chart)
        doc = Document(str(out))
        self.assertEqual(len(doc.inline_shapes), 1)


class KindTrendTest(unittest.TestCase):
    """v6.24：单条规则在多次抓取里的走势。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "ktrend.db")
        self.addCleanup(store.close)
        return store

    def test_kind_counts_per_run(self) -> None:
        from core.audit import trend

        store = self._store()
        runs = []
        for count in (3, 1, 0):
            run = store.create_run("https://e.com/", {})
            for i in range(count):
                store.add_issue(run, f"https://e.com/{i}", "标题过短", "中")
            store.add_issue(run, "https://e.com/x", "H2 缺失", "低")
            runs.append(run)
        store.flush(force=True)

        payload = trend.kind_series(store, runs[-1], "标题过短", limit=10)
        self.assertEqual([p["issues"] for p in payload["points"]], [3, 1, 0])
        self.assertEqual((payload["first"], payload["last"], payload["delta"]), (3, 0, -3))
        self.assertIn("标题过短", trend.kind_summary(payload))
        self.assertIn("3 → 0", trend.kind_summary(payload))

    def test_other_kind_not_mixed(self) -> None:
        from core.audit import trend

        store = self._store()
        first = store.create_run("https://e.com/", {})
        store.add_issue(first, "https://e.com/a", "标题过短", "中")
        second = store.create_run("https://e.com/", {})
        store.add_issue(second, "https://e.com/b", "H2 缺失", "低")
        store.flush(force=True)

        payload = trend.kind_series(store, second, "标题过短", limit=10)
        self.assertEqual([p["issues"] for p in payload["points"]], [1, 0])

    def test_unknown_kind_all_zero(self) -> None:
        from core.audit import trend

        store = self._store()
        first = store.create_run("https://e.com/", {})
        second = store.create_run("https://e.com/", {})
        store.add_issue(second, "https://e.com/a", "标题过短", "中")
        store.flush(force=True)

        payload = trend.kind_series(store, second, "没有这条规则", limit=10)
        self.assertEqual([p["issues"] for p in payload["points"]], [0, 0])
        self.assertEqual(payload["runs"], 2)


class KindListTest(unittest.TestCase):
    """v6.24：趋势下拉列的是窗口内出现过的规则，已修掉的也要能选。"""

    def test_union_of_window(self) -> None:
        from core.audit import trend

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "klist.db")
        self.addCleanup(store.close)
        first = store.create_run("https://e.com/", {})
        store.add_issue(first, "https://e.com/a", "缺少 CSP 头", "低")
        store.add_issue(first, "https://e.com/a", "标题过短", "中")
        second = store.create_run("https://e.com/", {})
        store.add_issue(second, "https://e.com/a", "标题过短", "中")
        store.add_issue(second, "https://e.com/b", "标题过短", "中")
        store.flush(force=True)

        kinds = trend.kind_list(store, second, limit=10)
        self.assertEqual(kinds[0], "标题过短")
        self.assertIn("缺少 CSP 头", kinds)


class IssueAttributionTest(unittest.TestCase):
    """v6.22 回归：标题结构 / URL 形式 / 安全响应头 / 社交标签必须记在各自页面上。"""

    def _run(self, pages: list[dict]) -> tuple[AuditStore, int, tempfile.TemporaryDirectory, object]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "attr.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {
            "status": 200, "content_type": "text/html; charset=utf-8", "indexable": 1,
            "title": "标题", "h1": "H1", "words": 300, "title_count": 1,
        }
        for extra in pages:
            store.add_page(run, {**base, **extra})
        store.flush(force=True)
        diagnose(store, run)
        return store, run, tmp, None

    def _kinds_by_url(self, store, run) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for r in store.conn.execute(
                "SELECT url, kind FROM audit_issues WHERE run_id=?", (run,)):
            out.setdefault(r["kind"], set()).add(r["url"])
        return out

    def test_header_issues_stay_on_their_pages(self) -> None:
        store, run, _, _ = self._run([
            {"url": "https://e.com/a", "key": "a", "sec_csp": 0, "sec_xfo": 0},
            {"url": "https://e.com/b", "key": "b", "sec_csp": 1, "sec_xfo": 1},
            {"url": "https://e.com/c", "key": "c", "sec_csp": 0, "sec_xfo": 0},
        ])
        kinds = self._kinds_by_url(store, run)
        self.assertEqual(kinds["缺少 CSP 头"], {"https://e.com/a", "https://e.com/c"})
        self.assertEqual(kinds["缺少 X-Frame-Options"], {"https://e.com/a", "https://e.com/c"})

    def test_title_and_url_issues_follow_page(self) -> None:
        store, run, _, _ = self._run([
            {"url": "https://e.com/a", "key": "a", "title_count": 2},
            {"url": "https://e.com/b", "key": "b", "title_count": 1},
            {"url": "https://e.com/c c", "key": "c", "title_count": 1},
        ])
        kinds = self._kinds_by_url(store, run)
        self.assertEqual(kinds["多个 title 标签"], {"https://e.com/a"})
        self.assertEqual(kinds["URL 含空格"], {"https://e.com/c c"})

    def test_og_and_robots_follow_page(self) -> None:
        store, run, _, _ = self._run([
            {"url": "https://e.com/a", "key": "a", "og_missing": 1},
            {"url": "https://e.com/b", "key": "b", "og_missing": 0},
            {"url": "https://e.com/c", "key": "c", "robots": "noindex"},
        ])
        kinds = self._kinds_by_url(store, run)
        self.assertEqual(kinds["缺少 OG 标签"], {"https://e.com/a"})
        self.assertEqual(kinds["noindex 指令"], {"https://e.com/c"})


class FixDiffTest(unittest.TestCase):
    """v6.21：修复追踪——两次抓取按规则类型做差、排序、趋势与导出。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "fd.db")
        self.addCleanup(store.close)
        return store

    def _seed(self, store, run, kinds: dict[str, int], page: str = "https://e.com/p"):
        from core.audit.rules import KIND_LEVEL

        for kind, count in kinds.items():
            for i in range(count):
                store.add_issue(run, f"{page}{i}", kind, KIND_LEVEL.get(kind, "低"))

    def test_status_per_kind(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        self._seed(store, old, {"标题缺失": 3, "H1 缺失": 2, "描述过短": 3,
                                "URL 过长": 4, "图片缺少 alt": 1})
        new = store.create_run("https://e.com/", {})
        self._seed(store, new, {"标题缺失": 5, "描述过短": 3, "URL 过长": 1,
                                "内链指向 404": 2})
        store.flush(force=True)

        payload = fixqueue.diff(store, new, old)
        status = {r["kind"]: r["status"] for r in payload["rows"]}
        self.assertEqual(status["H1 缺失"], fixqueue.STATUS_FIXED)
        self.assertEqual(status["图片缺少 alt"], fixqueue.STATUS_FIXED)
        self.assertEqual(status["内链指向 404"], fixqueue.STATUS_NEW)
        self.assertEqual(status["标题缺失"], fixqueue.STATUS_WORSE)
        self.assertEqual(status["描述过短"], fixqueue.STATUS_SAME)
        self.assertEqual(status["URL 过长"], fixqueue.STATUS_BETTER)

    def test_order_and_totals(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        self._seed(store, old, {"标题缺失": 3, "H1 缺失": 2, "描述过短": 2})
        new = store.create_run("https://e.com/", {})
        self._seed(store, new, {"标题缺失": 4, "描述过短": 2, "内链指向 404": 1})
        store.flush(force=True)

        payload = fixqueue.diff(store, new, old)
        self.assertEqual([r["status"] for r in payload["rows"]],
                         [fixqueue.STATUS_WORSE, fixqueue.STATUS_NEW,
                          fixqueue.STATUS_SAME, fixqueue.STATUS_FIXED])
        self.assertEqual([r["kind"] for r in payload["rows"]][-1], "H1 缺失")
        t = payload["totals"]
        self.assertEqual((t["issues_before"], t["issues_now"]), (7, 7))
        self.assertEqual((t["fixed"], t["new"], t["worse"], t["same"], t["better"]), (1, 1, 1, 1, 0))
        self.assertEqual(payload["rows"][0]["delta"], 1)

    def test_action_dropped_for_fixed(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        self._seed(store, old, {"H1 缺失": 1})
        new = store.create_run("https://e.com/", {})
        store.flush(force=True)
        row = fixqueue.diff(store, new, old)["rows"][0]
        self.assertEqual(row["status"], fixqueue.STATUS_FIXED)
        self.assertEqual(row["action"], "")
        self.assertEqual(row["source"], "")

    def test_recent_runs_ascending_and_limited(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        runs = []
        for i in range(4):
            run = store.create_run("https://e.com/", {})
            self._seed(store, run, {"H1 缺失": i + 1})
            runs.append(run)
        other = store.create_run("https://other.com/", {})
        self._seed(store, other, {"H1 缺失": 9}, page="https://other.com/p")
        store.flush(force=True)

        history = fixqueue.recent_runs(store, runs[-1], limit=3)
        self.assertEqual([h["run_id"] for h in history], runs[-3:])
        self.assertEqual([h["issues"] for h in history], [2, 3, 4])
        self.assertTrue(all(h["pages"] == 0 for h in history))

    def test_diff_csv(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        self._seed(store, old, {"H1 缺失": 1})
        new = store.create_run("https://e.com/", {})
        self._seed(store, new, {"内链指向 404": 2})
        store.flush(force=True)
        payload = fixqueue.diff(store, new, old)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "diff.csv"
            n = fixqueue.diff_csv(payload, path)
            self.assertEqual(n, 2)
            lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
            self.assertEqual(lines[0].split(",")[0], "状态")
            self.assertIn("内链指向 404", lines[1])
            self.assertIn("+2", lines[1])


class FixDiffPageTest(unittest.TestCase):
    """v6.22：点开一条规则，看它在两次抓取之间的页面级去向。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "fdp.db")
        self.addCleanup(store.close)
        return store

    def test_split_fixed_new_stayed(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        for url, detail in (("https://e.com/a", "标题为空"),
                            ("https://e.com/b", "标题为空"),
                            ("https://e.com/c", "标题为空")):
            store.add_issue(old, url, "H1 缺失", "高", detail)
        new = store.create_run("https://e.com/", {})
        store.add_issue(new, "https://e.com/c", "H1 缺失", "高", "只有 <h2>")
        store.add_issue(new, "https://e.com/d", "H1 缺失", "高", "标题为空")
        store.flush(force=True)

        payload = fixqueue.diff_pages(store, new, old, "H1 缺失")
        self.assertEqual((payload["before"], payload["now"]), (3, 2))
        self.assertEqual([r["url"] for r in payload["fixed"]],
                         ["https://e.com/a", "https://e.com/b"])
        self.assertEqual([r["url"] for r in payload["new"]], ["https://e.com/d"])
        self.assertEqual([r["url"] for r in payload["stayed"]], ["https://e.com/c"])
        self.assertEqual(payload["stayed"][0]["detail"], "只有 <h2>")
        self.assertEqual(payload["fixed"][0]["detail"], "标题为空")

    def test_unknown_kind_is_empty(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        new = store.create_run("https://e.com/", {})
        store.add_issue(new, "https://e.com/a", "H1 缺失", "高")
        store.flush(force=True)

        payload = fixqueue.diff_pages(store, new, old, "不存在的规则")
        self.assertEqual((payload["before"], payload["now"]), (0, 0))
        self.assertEqual((payload["fixed"], payload["new"], payload["stayed"]), ([], [], []))

    def test_kind_filtered_not_crossed(self) -> None:
        from core.audit import fixqueue

        store = self._store()
        old = store.create_run("https://e.com/", {})
        store.add_issue(old, "https://e.com/a", "H1 缺失", "高")
        store.add_issue(old, "https://e.com/b", "标题缺失", "高")
        new = store.create_run("https://e.com/", {})
        store.add_issue(new, "https://e.com/b", "标题缺失", "高")
        store.flush(force=True)

        payload = fixqueue.diff_pages(store, new, old, "H1 缺失")
        self.assertEqual(len(payload["fixed"]), 1)
        self.assertEqual(payload["fixed"][0]["url"], "https://e.com/a")
        self.assertEqual(payload["stayed"], [])


class FixQueueTest(unittest.TestCase):
    """v6.20：修复队列——分类、动作来源、优先级排序与导出。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "fq.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _pages(self, store, run, count):
        base = {"status": 200, "content_type": "text/html", "indexable": 1, "depth": 1}
        urls = []
        for i in range(count):
            url = f"https://e.com/p{i}"
            store.add_page(run, {**base, "url": url, "key": url})
            urls.append(url)
        return urls

    def test_category_mapping(self) -> None:
        from core.audit.fixqueue import category_of

        self.assertEqual(category_of("hreflang 缺 x-default"), "国际化")
        self.assertEqual(category_of("内链指向 404"), "链接")      # 不能落到「抓取与状态」
        self.assertEqual(category_of("锚文本全是通用词"), "链接")
        self.assertEqual(category_of("标题像素宽度过长"), "标题与描述")
        self.assertEqual(category_of("Canonical 缺失"), "索引")
        self.assertEqual(category_of("axe 无障碍违规"), "无障碍")
        self.assertEqual(category_of("图片体积过大"), "图片与资源")
        self.assertEqual(category_of("非 HTTPS"), "安全与响应头")
        self.assertEqual(category_of("分页缺页"), "链接")

    def test_action_source(self) -> None:
        from core.audit.fixqueue import action_for
        from core.audit.sf_help import help_for

        advice, source = action_for("H1 多个")
        self.assertEqual(source, "sf")
        self.assertEqual(advice, help_for("H1 多个")[1])
        hint, source = action_for("分页缺页")
        self.assertEqual(source, "ours")
        self.assertIn("缺页", hint + "分页缺页")
        auto, source = action_for("不存在的规则", "详情原文")
        self.assertEqual(source, "auto")
        self.assertEqual(auto, "详情原文")

    def test_priority_ranking_and_totals(self) -> None:
        from core.audit import fixqueue

        store, run = self._store()
        urls = self._pages(store, run, 4)
        for u in urls:                       # 4 页 × 高 = 12
            store.add_issue(run, u, "标题缺失", "高", "缺 title")
        for u in urls[:3]:                   # 3 页 × 中 = 6
            store.add_issue(run, u, "描述过短", "中")
        for u in urls[:4]:                   # 4 页 × 低 = 4
            store.add_issue(run, u, "URL 含参数", "低")
        store.flush(force=True)

        payload = fixqueue.build(store, run)
        self.assertEqual([r["kind"] for r in payload["rows"]],
                         ["标题缺失", "描述过短", "URL 含参数"])
        self.assertEqual([r["score"] for r in payload["rows"]], [12, 6, 4])
        self.assertEqual([r["rank"] for r in payload["rows"]], [1, 2, 3])
        self.assertEqual(payload["rows"][0]["share"], 1.0)
        self.assertEqual(payload["rows"][1]["share"], 0.75)
        totals = payload["totals"]
        self.assertEqual((totals["kinds"], totals["issues"], totals["score"]), (3, 11, 22))
        self.assertEqual((totals["high"], totals["mid"], totals["low"]), (1, 1, 1))

    def test_severity_beats_page_count(self) -> None:
        """高危只影响 1 页，也要排在影响 100 页的低危项前面。"""
        from core.audit import fixqueue

        store, run = self._store()
        urls = self._pages(store, run, 100)
        store.add_issue(run, urls[0], "标题缺失", "高", "缺 title")
        store.add_issue(run, urls[0], "图片缺少 alt", "中")
        for u in urls:
            store.add_issue(run, u, "缺少 CSP 头", "低")
        store.flush(force=True)

        rows = fixqueue.build(store, run)["rows"]
        self.assertEqual([r["kind"] for r in rows], ["标题缺失", "图片缺少 alt", "缺少 CSP 头"])
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])
        self.assertGreater(rows[2]["score"], rows[0]["score"])

    def test_samples_capped_at_three(self) -> None:
        from core.audit import fixqueue

        store, run = self._store()
        urls = self._pages(store, run, 6)
        for u in urls:
            store.add_issue(run, u, "H1 缺失", "中")
        store.flush(force=True)
        row = fixqueue.build(store, run)["rows"][0]
        self.assertEqual(row["pages"], 6)
        self.assertEqual(len(row["sample"]), 3)
        self.assertEqual(row["sample"][0], "https://e.com/p0")

    def test_markdown_and_csv(self) -> None:
        from core.audit import fixqueue

        store, run = self._store()
        urls = self._pages(store, run, 2)
        store.add_issue(run, urls[0], "H1 缺失", "中")
        store.add_issue(run, urls[1], "图片缺少 alt", "高")
        store.flush(force=True)
        payload = fixqueue.build(store, run)

        text = fixqueue.markdown(payload, limit=10)
        self.assertIn("# 修复队列", text)
        self.assertIn("- [ ] **#1 图片缺少 alt**", text)
        self.assertIn("H1 缺失", text)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fix.csv"
            n = fixqueue.export_csv(payload, path)
            self.assertEqual(n, 2)
            lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0].split(",")[0], "排名")
            self.assertIn("图片缺少 alt", lines[1])


class GraphAnchorTest(unittest.TestCase):
    """v6.19：站点图的边按锚文本质量着色——边级判定、聚合、汇总计数。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "ga.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _pages(self, store, run, urls):
        base = {"status": 200, "content_type": "text/html", "indexable": 1}
        for url in urls:
            store.add_page(run, {**base, "url": url, "key": url, "depth": 1})

    def test_edge_quality_thresholds(self) -> None:
        from collections import Counter

        from core.audit.graph import edge_quality

        self.assertEqual(edge_quality(Counter({"点击这里": 3, "更多": 1}))["quality"], "bad")
        self.assertEqual(edge_quality(Counter({"": 2}))["quality"], "bad")
        self.assertEqual(edge_quality(Counter({"风神 L8": 1, "点击这里": 1}))["quality"], "warn")
        self.assertEqual(edge_quality(Counter({"风神 L8": 1, "点击这里": 3}))["quality"], "warn")
        good = edge_quality(Counter({"风神 L8": 3, "点击这里": 1}))
        self.assertEqual(good["quality"], "good")
        self.assertEqual(good["links"], 4)
        self.assertEqual(good["non_desc"], 1)
        self.assertEqual(good["share"], 0.25)

    def test_edge_quality_counts_kinds(self) -> None:
        from collections import Counter

        from core.audit.graph import edge_quality

        stat = edge_quality(Counter({"点击这里": 2, "": 1, "https://e.com/b": 1, "风神 L8": 4}))
        self.assertEqual(stat["generic"], 2)
        self.assertEqual(stat["empty"], 1)
        self.assertEqual(stat["url"], 1)
        self.assertEqual(stat["descriptive"], 4)
        self.assertEqual(stat["top"][0], ("风神 L8", 4))

    def test_build_graph_aggregates_anchors(self) -> None:
        from core.audit.graph import build_graph

        store, run = self._store()
        self._pages(store, run, ["https://e.com/", "https://e.com/b", "https://e.com/c"])
        store.add_links(run, "https://e.com/", [
            {"dst_key": "https://e.com/b", "anchor": "风神 L8", "internal": True},
            {"dst_key": "https://e.com/b", "anchor": "风神 L8", "internal": True},
            {"dst_key": "https://e.com/b", "anchor": "点击这里", "internal": True},
            {"dst_key": "https://e.com/b", "anchor": "更多", "internal": True},
            {"dst_key": "https://e.com/c", "anchor": "点击这里", "internal": True},
            {"dst_key": "https://e.com/", "anchor": "首页", "internal": True},   # 自引用
            {"dst_key": "https://e.com/c", "anchor": "站外", "internal": False},  # 外链
        ])
        store.flush(force=True)
        data = build_graph(store, run)
        pair = ("https://e.com/", "https://e.com/b")
        self.assertEqual(len(data["edges"]), 2)
        stat = data["edge_stats"][pair]
        self.assertEqual(stat["links"], 4)
        self.assertEqual(stat["top"][0], ("风神 L8", 2))
        self.assertEqual(stat["quality"], "warn")     # 2 描述 / 4 条 = 50%
        self.assertEqual(stat["share"], 0.5)
        self.assertEqual(data["edge_stats"][("https://e.com/", "https://e.com/c")]["quality"], "bad")
        self.assertEqual(data["edge_summary"],
                         {"edges": 2, "bad": 1, "warn": 1, "good": 0})

    def test_edges_outside_node_limit_dropped(self) -> None:
        from core.audit.graph import build_graph

        store, run = self._store()
        urls = [f"https://e.com/p{i}" for i in range(6)]
        self._pages(store, run, urls)
        for url in urls[1:]:
            store.add_links(run, "https://e.com/p0",
                            [{"dst_key": url, "anchor": "点击这里", "internal": True}])
        store.flush(force=True)
        data = build_graph(store, run, limit=3)
        keys = {n["key"] for n in data["nodes"]}
        self.assertEqual(len(keys), 3)
        for src, dst in data["edges"]:
            self.assertIn(src, keys)
            self.assertIn(dst, keys)
        self.assertEqual(len(data["edges"]), len(data["edge_stats"]))


class GraphTest(unittest.TestCase):
    def test_build_and_layout(self) -> None:
        from core.audit.graph import build_graph, force_layout

        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "g.db")
            try:
                run = store.create_run("https://e.com/", {})
                base = {"status": 200, "content_type": "text/html", "indexable": 1}
                for url, depth in [("https://e.com/", 0), ("https://e.com/a", 1),
                                   ("https://e.com/b", 1), ("https://e.com/c", 2)]:
                    store.add_page(run, {**base, "url": url, "key": url, "depth": depth})
                store.add_links(run, "https://e.com/", [
                    {"dst_key": "https://e.com/a", "anchor": "A", "internal": True},
                    {"dst_key": "https://e.com/b", "anchor": "B", "internal": True},
                    {"dst_key": "https://e.com/", "anchor": "首页", "internal": True},
                ])
                store.add_links(run, "https://e.com/a", [
                    {"dst_key": "https://e.com/c", "anchor": "C", "internal": True},
                    {"dst_key": "https://e.com/", "anchor": "首页", "internal": True},
                ])
                store.add_issue(run, "https://e.com/c", "标题缺失", "高")
                store.flush(force=True)
                store.set_inlinks(run)
                data = build_graph(store, run)
                self.assertEqual(len(data["nodes"]), 4)
                self.assertEqual(len(data["edges"]), 4)      # 自链接被丢掉
                node_c = next(n for n in data["nodes"] if n["key"] == "https://e.com/c")
                self.assertEqual(node_c["high"], 1)
                pos = force_layout(data["nodes"], data["edges"], iterations=30)
                self.assertEqual(len(pos), 4)
                for x, y in pos.values():
                    self.assertGreaterEqual(x, 0.0)
                    self.assertLessEqual(x, 1.0)
                    self.assertGreaterEqual(y, 0.0)
                    self.assertLessEqual(y, 1.0)
                self.assertEqual(pos, force_layout(data["nodes"], data["edges"], iterations=30))
            finally:
                store.close()


class ReadabilityTest(unittest.TestCase):
    def test_analyze_english_and_chinese(self) -> None:
        from core.audit.readability import analyze

        english = ("This is a simple sentence with a speling mistake and recieve errors. "
                   "The page explains how to rent a car for bussiness travel. " * 8)
        result = analyze(english)
        self.assertEqual(result["lang"], "en")
        self.assertGreater(float(result["readability"]), 0.0)
        self.assertGreaterEqual(int(result["misspellings"]), 2)
        self.assertIn("speling", str(result["misspell_words"]))

        chinese = analyze("企业长租方案覆盖司机、保险、充电与维保，按年计费，适合通勤与商务接待。" * 6)
        self.assertTrue(str(chinese["lang"]).startswith("zh"))
        self.assertEqual(chinese["readability"], 0.0)
        self.assertEqual(chinese["misspellings"], 0)

    def test_rules_for_spelling_and_language(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp) / "r.db")
            try:
                run = store.create_run("https://e.com/", {})
                store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                                     "status": 200, "content_type": "text/html", "indexable": 1,
                                     "words": 400, "lang": "en", "det_lang": "en",
                                     "readability": 12.0, "grade": 14.0,
                                     "misspellings": 5, "misspell_words": "speling、recieve"})
                store.add_page(run, {"url": "https://e.com/b", "key": "https://e.com/b",
                                     "status": 200, "content_type": "text/html", "indexable": 1,
                                     "words": 300, "lang": "en", "det_lang": "zh-cn"})
                store.flush(force=True)
                summary = diagnose(store, run)
                kinds = summary["by_kind"]
                self.assertIn("拼写错误", kinds)
                self.assertIn("语言声明不符", kinds)
                self.assertIn("可读性偏低", kinds)
            finally:
                store.close()


class StructuredDataTest(unittest.TestCase):
    def test_jsonld_article(self) -> None:
        from core.audit.structured import analyze

        good = ('<script type="application/ld+json">{"@context":"https://schema.org",'
                '"@type":"Article","headline":"标题","author":{"@type":"Person","name":"张三"},'
                '"datePublished":"2026-01-01"}</script>')
        result = analyze(good, "https://e.com/a")
        self.assertIn("Article", result["types"])
        self.assertEqual(result["errors"], [])

        bad = ('<script type="application/ld+json">{"@context":"https://schema.org",'
               '"@type":"Article","headline":"标题"}</script>')
        result = analyze(bad, "https://e.com/a")
        self.assertIn("Article", result["types"])
        self.assertTrue(any("Article 缺少" in e for e in result["errors"]))

    def test_microdata_product(self) -> None:
        from core.audit.structured import analyze

        html = ('<div itemscope itemtype="https://schema.org/Product">'
                '<span itemprop="name">车载支架</span>'
                '<div itemprop="offers" itemscope itemtype="https://schema.org/Offer">'
                '<meta itemprop="price" content="99"><meta itemprop="priceCurrency" content="CNY">'
                '</div></div>')
        result = analyze(html, "https://e.com/p")
        self.assertIn("Product", result["types"])
        self.assertEqual(result["errors"], [])


class FullTextTest(unittest.TestCase):
    def _store(self, tmp: str) -> tuple[AuditStore, int]:
        store = AuditStore(Path(tmp) / "ft.db")
        run = store.create_run("https://e.com/", {})
        return store, run

    def test_segment_chinese(self) -> None:
        from core.audit.fulltext import segment

        seg = segment("长租公寓的押金退还规则")
        self.assertIn("押金", seg)
        self.assertIn(" ", seg)

    def test_segment_mixed_lang(self) -> None:
        from core.audit.fulltext import segment

        seg = segment("联系我们\nWe rent apartments in Shanghai 北京门店")
        self.assertIn("shanghai", seg.split())
        self.assertIn("北京", seg)
        self.assertNotIn("werentapartments", seg)

    def test_index_and_search(self) -> None:
        from core.audit import fulltext

        with tempfile.TemporaryDirectory() as tmp:
            store, run = self._store(tmp)
            try:
                n = fulltext.index_docs(store.conn, run, [
                    ("https://e.com/a", "长租公寓", "押金在退租后七个工作日内退还，逾期可投诉。"),
                    ("https://e.com/b", "短租", "按天计费，不含押金。"),
                    ("https://e.com/c", "About", "We rent apartments in Shanghai."),
                ])
                self.assertEqual(n, 3)
                hits = fulltext.search(store.conn, run, "押金")
                self.assertEqual(len(hits), 2)
                self.assertTrue(any("退还" in h["snippet"] for h in hits))
                hits = fulltext.search(store.conn, run, "退租 押金")
                self.assertEqual([h["url"] for h in hits], ["https://e.com/a"])
                hits = fulltext.search(store.conn, run, "Shanghai")
                self.assertEqual([h["url"] for h in hits], ["https://e.com/c"])
                self.assertEqual(fulltext.search(store.conn, run, "不存在的词"), [])
                self.assertEqual(fulltext.indexed_count(store.conn, run), 3)
            finally:
                store.close()

    def test_snippet_marks_edges(self) -> None:
        from core.audit.fulltext import snippet

        text = "开头" * 50 + "关键词" + "结尾" * 50
        out = snippet(text, ["关键词"], width=10)
        self.assertIn("关键词", out)
        self.assertTrue(out.startswith("…") and out.endswith("…"))


class AxeTest(unittest.TestCase):
    def test_summarize_counts(self) -> None:
        from core.audit.a11y import summarize

        raw = ('[{"id":"color-contrast","impact":"serious","help":"x","nodes":3},'
               '{"id":"image-alt","impact":"critical","help":"y","nodes":1}]')
        info = summarize(raw)
        self.assertEqual(info["violations"], 2)
        self.assertEqual(info["nodes"], 4)
        self.assertEqual(info["critical"], 1)
        self.assertEqual(info["serious"], 1)
        self.assertEqual(info["impact"], "critical")
        self.assertIn("color-contrast(3)", info["rules"])

    def test_summarize_bad_input(self) -> None:
        from core.audit.a11y import summarize

        for raw in ("", "null", "not json", "{}", None):
            info = summarize(raw)  # type: ignore[arg-type]
            self.assertEqual(info["violations"], 0)
            self.assertEqual(info["impact"], "")

    def test_axe_asset_present(self) -> None:
        from core.audit.a11y import axe_path

        path = axe_path()
        self.assertIsNotNone(path)
        self.assertGreater(path.stat().st_size, 300_000)  # type: ignore[union-attr]


class SafetyAndSocialTest(unittest.TestCase):
    def _run(self, **over):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "s.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        row = {"url": "https://e.com/p", "key": "https://e.com/p", "status": 200,
               "content_type": "text/html", "indexable": 1, "depth": 0,
               "title": "同一句标题", "h1": "同一句标题", "h1_count": 1,
               "title_count": 2, "robots": "noindex, nofollow, nosnippet",
               "sec_hsts": 0, "sec_csp": 0, "sec_xfo": 0, "sec_xcto": 0, "sec_referrer": 0,
               "og_missing": 1, "tw_missing": 1, "lorem": 1, "words": 400,
               "canonical": "https://e.com/p", "canonical_self": 1, "is_https": 1}
        row.update(over)
        store.add_page(run, row)
        store.flush(force=True)
        return diagnose(store, run)["by_kind"]

    def test_new_rules_fire(self) -> None:
        kinds = self._run()
        for kind in ("多个 title 标签", "标题与 H1 相同", "noindex 指令", "nofollow 指令",
                     "nosnippet 指令", "缺少 HSTS 头", "缺少 CSP 头", "缺少 X-Frame-Options",
                     "缺少 X-Content-Type-Options", "缺少 Referrer-Policy",
                     "缺少 OG 标签", "缺少 X 卡片", "占位文本（Lorem Ipsum）"):
            self.assertIn(kind, kinds, kind)

    def test_headers_and_social_quiet_when_ok(self) -> None:
        kinds = self._run(title_count=1, robots="", sec_hsts=1, sec_csp=1, sec_xfo=1,
                          sec_xcto=1, sec_referrer=1, og_missing=0, tw_missing=0, lorem=0,
                          title="另一个标题")
        for kind in ("缺少 HSTS 头", "缺少 CSP 头", "缺少 OG 标签", "占位文本（Lorem Ipsum）"):
            self.assertNotIn(kind, kinds)


class HreflangStructureTest(unittest.TestCase):
    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hl.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url, status=200, indexable=1, canonical=""):
        store.add_page(run, {"url": url, "key": url, "status": status, "depth": 0,
                             "content_type": "text/html", "indexable": indexable,
                             "canonical": canonical or url, "canonical_self": 1,
                             "title": url, "h1": url, "words": 400, "is_https": 1})

    def test_good_pair_is_quiet(self) -> None:
        store, run = self._store()
        for loc in ("https://e.com/en", "https://e.com/fr"):
            self._page(store, run, loc)
        store.add_hreflang(run, "https://e.com/en", [("en", "https://e.com/en"),
                                                    ("fr", "https://e.com/fr"),
                                                    ("x-default", "https://e.com/en")])
        store.add_hreflang(run, "https://e.com/fr", [("en", "https://e.com/en"),
                                                    ("fr", "https://e.com/fr"),
                                                    ("x-default", "https://e.com/en")])
        for src, dst in (("https://e.com/en", "https://e.com/fr"),
                         ("https://e.com/fr", "https://e.com/en")):
            store.add_links(run, src, [{"dst_key": dst, "anchor": "switch", "internal": True}])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for kind in ("hreflang 缺自引用", "hreflang 只有自引用", "hreflang 缺 x-default",
                     "hreflang 重复条目", "hreflang 代码错误", "hreflang 目标非 200",
                     "hreflang 返回页 noindex", "hreflang 返回页非 canonical",
                     "hreflang 目标未链接", "hreflang 确认页不一致"):
            self.assertNotIn(kind, kinds, kind)

    def test_bad_annotations_fire(self) -> None:
        store, run = self._store()
        self._page(store, run, "https://e.com/a")
        self._page(store, run, "https://e.com/b", status=404, indexable=0)
        self._page(store, run, "https://e.com/c", canonical="https://e.com/a")
        store.add_hreflang(run, "https://e.com/a", [("english", "https://e.com/b"),
                                                    ("en", "https://e.com/b"),
                                                    ("de", "https://e.com/c")])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for kind in ("hreflang 缺自引用", "hreflang 缺 x-default", "hreflang 代码错误",
                     "hreflang 目标非 200", "hreflang 返回页非 canonical"):
            self.assertIn(kind, kinds, kind)


class PaginationViewTest(unittest.TestCase):
    """v6.17：分页序列——页码解析、串链、缺号、顺序回退，以及规则同源。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "pg.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url, next_url="", prev_url="", status=200,
              inlinks=5, title="list", canonical=""):
        from core.audit import urls as urls_mod

        store.add_page(run, {"url": url, "key": urls_mod.key(url), "status": status,
                             "depth": 1, "content_type": "text/html", "indexable": 1,
                             "canonical": canonical or url, "canonical_self": 1,
                             "title": title, "h1": title, "words": 300, "is_https": 1,
                             "inlinks": inlinks, "next_url": next_url, "prev_url": prev_url})

    def test_page_no_parsing(self) -> None:
        from core.audit.pagination import page_no, style_of

        self.assertEqual(page_no("https://e.com/list?page=3"), 3)
        self.assertEqual(page_no("https://e.com/list?p=2&x=1"), 2)
        self.assertEqual(page_no("https://e.com/page/4"), 4)
        self.assertEqual(page_no("https://e.com/p/5/"), 5)
        self.assertIsNone(page_no("https://e.com/list"))
        self.assertEqual(style_of("https://e.com/list?page=3"), "query:page")
        self.assertEqual(style_of("https://e.com/page/3"), "path:page")

    def test_continuous_chain(self) -> None:
        from core.audit import pagination

        store, run = self._store()
        for n in (1, 2, 3):
            url = f"https://e.com/list?page={n}"
            self._page(store, run, url,
                       next_url=f"https://e.com/list?page={n + 1}" if n < 3 else "",
                       prev_url=f"https://e.com/list?page={n - 1}" if n > 1 else "")
        store.flush(force=True)
        payload = pagination.build(store, run)
        self.assertEqual(payload["totals"]["chains"], 1)
        self.assertEqual([p["no"] for p in payload["chains"][0]["pages"]], [1, 2, 3])
        self.assertEqual(payload["chains"][0]["gaps"], [])
        self.assertEqual(payload["chains"][0]["kind"], "数字序列")

    def test_gap_detected(self) -> None:
        from core.audit import pagination

        store, run = self._store()
        self._page(store, run, "https://e.com/list?page=1",
                   next_url="https://e.com/list?page=2")
        self._page(store, run, "https://e.com/list?page=2",
                   next_url="https://e.com/list?page=4",
                   prev_url="https://e.com/list?page=1")
        self._page(store, run, "https://e.com/list?page=4",
                   prev_url="https://e.com/list?page=2")
        store.flush(force=True)
        chain = pagination.build(store, run)["chains"][0]
        self.assertEqual(chain["gaps"], [3])
        self.assertIn("缺第 3 页", chain["issues"][0])

    def test_rollback_and_style_mix(self) -> None:
        from core.audit import pagination

        store, run = self._store()
        self._page(store, run, "https://e.com/list?page=1",
                   next_url="https://e.com/list?page=2")
        self._page(store, run, "https://e.com/list?page=2",
                   next_url="https://e.com/page/1")
        store.flush(force=True)
        payload = pagination.build(store, run)
        chain = payload["chains"][0]
        self.assertEqual([p["no"] for p in chain["pages"]], [1, 2])
        # next 指到未抓取的 /page/1，链条在这里断掉
        self.assertTrue(any("末页仍声明 next" in msg for msg in chain["issues"]))

    def test_rule_counts_match_diagnose(self) -> None:
        from core.audit import pagination
        from core.audit.rules import diagnose

        store, run = self._store()
        self._page(store, run, "https://e.com/list?page=1",
                   next_url="https://e.com/list?page=2")
        self._page(store, run, "https://e.com/list?page=2",
                   next_url="https://e.com/list?page=4",
                   prev_url="https://e.com/list?page=1")
        self._page(store, run, "https://e.com/list?page=4",
                   prev_url="https://e.com/list?page=2",
                   canonical="https://e.com/list")
        store.flush(force=True)
        by_kind = diagnose(store, run)["by_kind"]
        self.assertEqual(by_kind.get("分页缺页"), 1)
        self.assertEqual(by_kind.get("分页 canonical 指向其他页"), 1)
        payload = pagination.build(store, run)
        self.assertEqual(payload["totals"]["issues"], sum(
            v for k, v in by_kind.items() if k.startswith("分页")))

    def test_export_csv_rows(self) -> None:
        from core.audit import pagination

        store, run = self._store()
        self._page(store, run, "https://e.com/list?page=1",
                   next_url="https://e.com/list?page=2")
        self._page(store, run, "https://e.com/list?page=2",
                   prev_url="https://e.com/list?page=1")
        store.flush(force=True)
        payload = pagination.build(store, run)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pg.csv"
            n = pagination.export_csv(payload, path)
            self.assertEqual(n, 2)
            lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("https://e.com/list?page=1", lines[1])


class AnchorViewTest(unittest.TestCase):
    """v6.18：锚文本分布——分类、目标页聚合、过度集中/全通用，以及与诊断规则同源。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "anchor.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url, status=200):
        store.add_page(run, {"url": url, "key": url, "status": status, "depth": 1,
                             "content_type": "text/html", "indexable": 1,
                             "canonical": url, "canonical_self": 1,
                             "title": url, "h1": url, "words": 300, "is_https": 1})

    def _link(self, store, run, src, dst, anchor, internal=1):
        store.add_links(run, src, [{"dst_key": dst, "anchor": anchor, "internal": internal}])

    def test_classify(self) -> None:
        from core.audit.anchors import classify

        self.assertEqual(classify(""), "空")
        self.assertEqual(classify("   "), "空")
        self.assertEqual(classify("点击这里"), "通用")
        self.assertEqual(classify("Read More!"), "通用")
        self.assertEqual(classify("https://e.com/b"), "纯URL")
        self.assertEqual(classify("https://e.com/b", "https://e.com/b/"), "纯URL")
        self.assertEqual(classify("e.com/b", "https://e.com/b"), "纯URL")
        self.assertEqual(classify("风神 L8 试驾"), "描述性")

    def test_target_aggregation(self) -> None:
        from core.audit import anchors

        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        self._page(store, run, "https://e.com/c")
        self._link(store, run, "https://e.com/", "https://e.com/b", "风神 L8 试驾")
        self._link(store, run, "https://e.com/c", "https://e.com/b", "风神 L8 试驾")
        self._link(store, run, "https://e.com/", "https://e.com/b", "点击这里")
        self._link(store, run, "https://e.com/", "https://e.com/b", "")
        self._link(store, run, "https://e.com/b", "https://e.com/b", "自己")   # 自引用不计
        self._link(store, run, "https://e.com/", "https://e.com/c", "https://e.com/c")
        self._link(store, run, "https://e.com/", "https://e.com/c", "站外", internal=0)
        store.flush(force=True)

        payload = anchors.build(store, run)
        by_url = {t["dst_url"]: t for t in payload["targets"]}
        self.assertEqual(by_url["https://e.com/b"]["total"], 4)
        self.assertEqual(by_url["https://e.com/b"]["distinct"], 3)
        self.assertEqual(by_url["https://e.com/b"]["kinds"],
                         {"描述性": 2, "通用": 1, "空": 1, "纯URL": 0})
        self.assertEqual(by_url["https://e.com/b"]["top"][0], ("风神 L8 试驾", 2))
        self.assertEqual(by_url["https://e.com/c"]["total"], 1)   # 外链与自引用都不算
        self.assertEqual(by_url["https://e.com/c"]["kinds"]["纯URL"], 1)
        self.assertEqual(payload["totals"]["links"], 5)

    def test_concentrated_threshold(self) -> None:
        from core.audit import anchors

        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        for _ in range(20):
            self._link(store, run, "https://e.com/", "https://e.com/b", "风神 L8")
        store.flush(force=True)
        target = anchors.build(store, run)["targets"][0]
        self.assertEqual(target["total"], 20)
        self.assertTrue(target["concentrated"])
        self.assertFalse(target["all_generic"])
        self.assertIn("锚文本过度集中", target["problems"])

    def test_under_threshold_not_flagged(self) -> None:
        from core.audit import anchors

        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        for _ in range(19):
            self._link(store, run, "https://e.com/", "https://e.com/b", "风神 L8")
        store.flush(force=True)
        target = anchors.build(store, run)["targets"][0]
        self.assertEqual(target["total"], 19)
        self.assertFalse(target["concentrated"])

    def test_all_generic(self) -> None:
        from core.audit import anchors

        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        for word in ("点击这里", "了解更多", "更多", "here", "read more"):
            self._link(store, run, "https://e.com/", "https://e.com/b", word)
        store.flush(force=True)
        target = anchors.build(store, run)["targets"][0]
        self.assertTrue(target["all_generic"])
        self.assertIn("锚文本全是通用词", target["problems"])

    def test_all_generic_needs_no_descriptive(self) -> None:
        from core.audit import anchors

        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        for word in ("点击这里", "了解更多", "更多", "here"):
            self._link(store, run, "https://e.com/", "https://e.com/b", word)
        self._link(store, run, "https://e.com/", "https://e.com/b", "风神 L8 试驾")
        store.flush(force=True)
        target = anchors.build(store, run)["targets"][0]
        self.assertEqual(target["total"], 5)
        self.assertFalse(target["all_generic"])

    def test_rules_share_same_verdict(self) -> None:
        from core.audit import anchors, rules

        store, run = self._store()
        store.add_page(run, {"url": "https://e.com/", "key": "https://e.com/", "status": 200,
                             "depth": 0, "content_type": "text/html", "indexable": 1,
                             "canonical": "https://e.com/", "canonical_self": 1,
                             "title": "首页 - 站点导航与产品介绍", "h1": "首页",
                             "meta_desc": "首页描述，包含足够长度的正文说明，用于通过最小长度检查。",
                             "words": 500, "is_https": 1, "lang": "zh-cn"})
        for url in ("https://e.com/hot", "https://e.com/gen"):
            self._page(store, run, url)
        for _ in range(22):
            self._link(store, run, "https://e.com/", "https://e.com/hot", "风神 L8")
        for word in ("点击这里", "了解更多", "更多", "here", "read more"):
            self._link(store, run, "https://e.com/", "https://e.com/gen", word)
        store.flush(force=True)

        rules.diagnose(store, run)          # 面板读的 audit_issues 由诊断写入
        payload = anchors.build(store, run)
        kind_by_url = {}
        for item in payload["issues"]:
            if item["kind"] in ("锚文本过度集中", "锚文本全是通用词"):
                kind_by_url.setdefault(item["url"], set()).add(item["kind"])

        rows = store.conn.execute(
            "SELECT url, kind FROM audit_issues WHERE run_id=? AND kind IN "
            "('锚文本过度集中','锚文本全是通用词')", (run,)).fetchall()
        seeded = {}
        for r in rows:
            seeded.setdefault(r["url"], set()).add(r["kind"])
        self.assertEqual(len(kind_by_url), 2)      # 源页维度的两条旧规则不在本次对照内
        self.assertEqual(kind_by_url, seeded)
        self.assertIn("锚文本过度集中", seeded["https://e.com/hot"])
        self.assertIn("锚文本全是通用词", seeded["https://e.com/gen"])


class HreflangMatrixTest(unittest.TestCase):
    """v6.16：矩阵只重排既有判断，格子标记必须和 audit_issues 对得上。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hm.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url, status=200, indexable=1, canonical=""):
        store.add_page(run, {"url": url, "key": url, "status": status, "depth": 0,
                             "content_type": "text/html", "indexable": indexable,
                             "canonical": canonical or url, "canonical_self": 1,
                             "title": url, "h1": url, "words": 400, "is_https": 1,
                             "lang": "en"})

    @staticmethod
    def _marks(payload, kind):
        out = []
        for cluster in payload["clusters"]:
            for row in cluster["rows"]:
                for code, cell in row["cells"].items():
                    if cell["mark"] == kind:
                        out.append((row["url"], code))
        return out

    def test_mutual_pair_all_confirmed(self) -> None:
        from core.audit import hreflangmx

        store, run = self._store()
        for loc in ("https://e.com/en", "https://e.com/fr"):
            self._page(store, run, loc)
        for src in ("https://e.com/en", "https://e.com/fr"):
            store.add_hreflang(run, src, [("en", "https://e.com/en"),
                                          ("fr", "https://e.com/fr"),
                                          ("x-default", "https://e.com/en")])
        store.flush(force=True)
        payload = hreflangmx.build(store, run)
        self.assertEqual(payload["codes"], ["en", "fr", "x-default"])
        self.assertEqual(len(payload["clusters"]), 1)
        self.assertEqual(self._marks(payload, "no_back"), [])
        self.assertEqual(payload["clusters"][0]["confirm_rate"], 1.0)
        self.assertTrue(payload["clusters"][0]["has_xdefault"])
        # /en 的 en 与 x-default、/fr 的 fr 是自引用
        self.assertEqual(len(self._marks(payload, "self")), 3)
        self.assertEqual(payload["totals"]["broken"], 0)

    def test_one_way_declaration_marked(self) -> None:
        from core.audit import hreflangmx

        store, run = self._store()
        self._page(store, run, "https://e.com/a")
        self._page(store, run, "https://e.com/b")
        store.add_hreflang(run, "https://e.com/a", [("en", "https://e.com/b")])
        store.add_hreflang(run, "https://e.com/b", [("en", "https://e.com/b")])
        store.flush(force=True)
        payload = hreflangmx.build(store, run)
        self.assertEqual(self._marks(payload, "no_back"), [("https://e.com/a", "en")])
        self.assertEqual(payload["totals"]["single_way"], 1)

    def test_bad_target_marked(self) -> None:
        from core.audit import hreflangmx

        store, run = self._store()
        self._page(store, run, "https://e.com/a")
        self._page(store, run, "https://e.com/b", status=404, indexable=0)
        store.add_hreflang(run, "https://e.com/a", [("en", "https://e.com/b")])
        store.add_hreflang(run, "https://e.com/b", [("en", "https://e.com/b")])
        store.flush(force=True)
        payload = hreflangmx.build(store, run)
        self.assertEqual(self._marks(payload, "bad_target"), [("https://e.com/a", "en")])
        self.assertEqual(payload["totals"]["broken"], 1)

    def test_duplicate_and_gap(self) -> None:
        from core.audit import hreflangmx

        store, run = self._store()
        for loc in ("https://e.com/a", "https://e.com/b", "https://e.com/c"):
            self._page(store, run, loc)
        store.add_hreflang(run, "https://e.com/a", [("en", "https://e.com/b"),
                                                    ("en", "https://e.com/b"),
                                                    ("ja", "https://e.com/c")])
        store.add_hreflang(run, "https://e.com/b", [("en", "https://e.com/b")])
        store.add_hreflang(run, "https://e.com/c", [("ja", "https://e.com/c")])
        store.flush(force=True)
        payload = hreflangmx.build(store, run)
        self.assertEqual(self._marks(payload, "dup"), [("https://e.com/a", "en")])
        gaps = self._marks(payload, "gap")
        self.assertIn(("https://e.com/b", "ja"), gaps)
        self.assertIn(("https://e.com/c", "en"), gaps)

    def test_issue_count_matches_diagnose(self) -> None:
        from core.audit import hreflangmx
        from core.audit.rules import diagnose

        store, run = self._store()
        self._page(store, run, "https://e.com/a")
        self._page(store, run, "https://e.com/b", status=404, indexable=0)
        store.add_hreflang(run, "https://e.com/a", [("english", "https://e.com/b"),
                                                    ("en", "https://e.com/b")])
        store.flush(force=True)
        expected = sum(v for k, v in diagnose(store, run)["by_kind"].items()
                       if k.startswith("hreflang"))
        payload = hreflangmx.build(store, run)
        self.assertEqual(payload["totals"]["issues"], expected)
        self.assertTrue(payload["issues"])
        self.assertTrue(all(item["kind"].startswith("hreflang") for item in payload["issues"]))

    def test_export_csv_only_marked_cells(self) -> None:
        from core.audit import hreflangmx

        store, run = self._store()
        self._page(store, run, "https://e.com/a")
        self._page(store, run, "https://e.com/b")
        store.add_hreflang(run, "https://e.com/a", [("en", "https://e.com/b")])
        store.add_hreflang(run, "https://e.com/b", [("en", "https://e.com/b")])
        store.flush(force=True)
        payload = hreflangmx.build(store, run)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            n = hreflangmx.export_csv(payload, path)
            self.assertEqual(n, 2)          # 只有 /a 的单向声明和 /b 的自引用
            lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
            self.assertEqual(len(lines), n + 1)
            self.assertTrue(any("单向声明" in line for line in lines))


class SitemapCoverageTest(unittest.TestCase):
    def test_coverage_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "sm.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {"source": "sitemap"})

        def page(url, status=200, indexable=1):
            store.add_page(run, {"url": url, "key": url, "status": status, "depth": 0,
                                 "content_type": "text/html", "indexable": indexable,
                                 "title": url, "h1": url, "words": 400, "is_https": 1,
                                 "canonical": url, "canonical_self": 1})

        page("https://e.com/a")                 # 可索引但不在 sitemap
        page("https://e.com/b")                 # 在 sitemap，正常
        page("https://e.com/c", status=404, indexable=0)   # 在 sitemap 但 404
        store.add_sitemap(run, ["https://e.com/b", "https://e.com/b",
                                "https://e.com/c", "https://e.com/d"])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("URL 不在 Sitemap", kinds)
        self.assertIn("Sitemap 含不可索引页", kinds)
        self.assertIn("Sitemap 孤岛 URL", kinds)
        self.assertIn("URL 出现在多个 Sitemap", kinds)

    def test_no_sitemap_means_no_noise(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "sm2.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "a", "h1": "a", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertNotIn("URL 不在 Sitemap", kinds)


class HtmlStructureTest(unittest.TestCase):
    def test_parser_flags(self) -> None:
        from core.audit.parser import parse_html

        bad = parse_html("<html><body><title>t</title>"
                         "<link rel='canonical' href='../a#x'></body></html>",
                         "https://e.com/d/b")
        self.assertFalse(bad.has_head)
        self.assertTrue(bad.has_body)
        self.assertFalse(bad.doctype_ok)
        self.assertFalse(bad.title_in_head)
        self.assertTrue(bad.canonical_relative)
        self.assertTrue(bad.canonical_fragment)

        good = parse_html("<!doctype html><html lang='zh'><head><meta charset='utf-8'>"
                          "<meta name='viewport' content='width=device-width'>"
                          "<title>t</title><link rel='canonical' href='https://e.com/a'>"
                          "</head><body><h1>t</h1></body></html>", "https://e.com/a")
        self.assertTrue(good.has_head and good.has_body and good.doctype_ok)
        self.assertTrue(good.has_charset and good.title_in_head)
        self.assertFalse(good.canonical_relative)

    def test_structure_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "st.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "title": "t", "h1": "t", "depth": 0}
        store.add_page(run, dict(base, url="https://e.com/bad", key="https://e.com/bad",
                                 has_head=0, has_body=0, doctype_ok=0, has_charset=0,
                                 viewport="", title_outside_head=1,
                                 canonical="https://e.com/gone", canonical_self=0,
                                 canonical_relative=1, canonical_fragment=1,
                                 canonical_outside_head=1))
        store.add_page(run, dict(base, url="https://e.com/gone", key="https://e.com/gone",
                                 status=404, indexable=0, canonical="", canonical_self=0))
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("缺少 head 标签", "缺少 body 标签", "doctype/html 异常",
                  "缺少 meta charset", "缺少 meta viewport", "title 在 head 外",
                  "canonical 在 head 外", "canonical 是相对路径", "canonical 含锚点",
                  "canonical 指向不可索引页", "canonical 目标未被链接"):
            self.assertIn(k, kinds, k)


class PaginationTest(unittest.TestCase):
    def test_pagination_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "pg.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "title": "t", "h1": "t", "depth": 1}

        def page(url, **kw):
            store.add_page(run, dict(base, url=url, key=url, **kw))

        page("https://e.com/list?page=1", next_url="https://e.com/list?page=2", inlinks=3)
        page("https://e.com/list?page=2", next_url="https://e.com/list?page=1",
             prev_url="https://e.com/list?page=1", inlinks=1)
        page("https://e.com/list?page=3", next_url="https://e.com/list?page=9", inlinks=0)
        page("https://e.com/list?page=9", status=404)
        page("https://e.com/list?page=4", next_count=2,
             next_url="https://e.com/list?page=5", inlinks=2)
        page("https://e.com/list?page=5", prev_url="https://e.com/list?page=4")
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("分页成环", "分页状态码异常", "分页未被链接", "分页序列异常"):
            self.assertIn(k, kinds, k)

    def test_sequence_error(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "pg2.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "title": "t", "h1": "t", "depth": 1}
        store.add_page(run, dict(base, url="https://e.com/p1", key="https://e.com/p1",
                                 next_url="https://e.com/p2", inlinks=1))
        store.add_page(run, dict(base, url="https://e.com/p2", key="https://e.com/p2",
                                 prev_url="https://e.com/p8", inlinks=1))
        store.flush(force=True)
        self.assertIn("分页顺序错误", diagnose(store, run)["by_kind"])


class SocialImageTest(unittest.TestCase):
    def test_parser_og_and_links(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><meta charset='utf-8'>"
                          "<title>t</title></head><body><h1>t</h1>"
                          "<a href='javascript:void(0)'>x</a>"
                          "<a href='/b' target='_blank'>y</a>"
                          "<meta property='og:title' content='o'></body></html>", "https://e.com/")
        self.assertEqual(page.js_links, 1)
        self.assertEqual(page.unsafe_blank, 1)
        self.assertTrue(page.og_outside_head)

    def test_og_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "og.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "h1": "t", "depth": 1,
                "og_title": "同一标题", "og_description": "同一描述"}
        store.add_page(run, dict(base, url="https://e.com/1", key="https://e.com/1",
                                 title="a", og_image="https://e.com/gone.png",
                                 og_image_status=404, og_image_relative=1))
        store.add_page(run, dict(base, url="https://e.com/2", key="https://e.com/2",
                                 title="b", og_image="https://e.com/big.png",
                                 og_image_status=200, og_image_size=6 * 1024 * 1024))
        store.add_page(run, dict(base, url="https://e.com/3", key="https://e.com/3",
                                 title="c", og_image="https://e.com/small.png",
                                 og_image_status=200, og_image_size=900,
                                 og_image_w=120, og_image_h=60,
                                 og_outside_head=1, js_links=2, unsafe_blank=1))
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("OG 图 404", "OG 图相对路径", "OG 图超 5MB", "OG 图尺寸不符",
                  "OG 标签在 head 外", "OG 标题重复", "OG 描述重复",
                  "JS 伪链接", "跨域不安全链接"):
            self.assertIn(k, kinds, k)


class AmpAndSitemapLimitTest(unittest.TestCase):
    def test_amp_and_sitemap_limits(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "amp.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"content_type": "text/html", "words": 400, "is_https": 1,
                "title": "t", "h1": "t", "depth": 1}
        store.add_page(run, dict(base, url="https://e.com/amp", key="https://e.com/amp",
                                 status=200, indexable=0, is_amp=1, canonical=""))
        store.add_page(run, dict(base, url="https://e.com/amp2", key="https://e.com/amp2",
                                 status=500, indexable=0, is_amp=1, canonical="https://e.com/amp2"))
        store.conn.execute("INSERT INTO audit_sitemap_file (run_id, src, size, urls) "
                           "VALUES (?,?,?,?)", (run, "big.xml", 60 * 1024 * 1024, 60001))
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("AMP 页面不可索引", "AMP 状态码异常", "Sitemap 超体积", "Sitemap 超 URL 数"):
            self.assertIn(k, kinds, k)


class AnchorAndDirectivesTest(unittest.TestCase):
    def test_anchor_h1_directive_js(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><meta charset='utf-8'>"
                          "<meta name='robots' content='noindex, unavailable_after: 01 Jan 2027'>"
                          "<title>t</title></head><body>"
                          "<h1><img src='/a.png' alt='标题图'></h1><div id='top'>x</div>"
                          "<p>var a = 1; var b = 2; var c = 3; if (a == b) {}</p>"
                          "</body></html>", "https://e.com/p")
        self.assertEqual(page.ids, ["top"])
        self.assertEqual(page.h1_img_alt, 1)
        self.assertTrue(page.unavailable_after)
        self.assertTrue(page.js_in_text)

    def test_anchor_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "an.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "h1": "t", "depth": 1}
        store.add_page(run, dict(base, url="https://e.com/a", key="https://e.com/a",
                                 title="a", ids="top,mid"))
        store.add_page(run, dict(base, url="https://e.com/b", key="https://e.com/b",
                                 title="b", h1_img_alt=1, js_text=1, unavail_after=1))
        store.add_fragments(run, "https://e.com/a",
                            [{"dst_key": "https://e.com/b", "frag": "missing"}])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("锚点失效", "H1 里用图片 alt 顶替", "无法索引有效期指令", "正文含 JS 代码"):
            self.assertIn(k, kinds, k)


class Soft404Test(unittest.TestCase):
    def test_soft_404_and_http_form(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "s404.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"content_type": "text/html", "indexable": 1, "is_https": 1,
                "words": 40, "depth": 1}
        store.add_page(run, dict(base, url="https://e.com/gone", key="https://e.com/gone",
                                 status=200, title="404 Not Found", h1="页面不存在"))
        store.add_page(run, dict(base, url="http://e.com/form", key="http://e.com/form",
                                 status=200, title="报名", h1="报名", words=400,
                                 is_https=0, forms=1))
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("软 404 页面", kinds)
        self.assertIn("表单不安全（HTTP）", kinds)


class HtmlStatsTest(unittest.TestCase):
    def test_stats_collected(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hs.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_html_stats(run, [("tag", "div", 3, 42), ("class", "card", 2, 9),
                                   ("id", "main", 1, 1)])
        store.flush(force=True)
        rows = store.conn.execute(
            "SELECT name, pages, total FROM audit_html_stats WHERE run_id=? AND kind='tag'",
            (run,)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [("div", 3, 42)])


class CanonicalisedTest(unittest.TestCase):
    def test_canonicalised_and_repeat_path(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "can.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html", "indexable": 1,
                "words": 400, "is_https": 1, "h1": "t", "title": "t", "depth": 1}
        store.add_page(run, dict(base, url="https://e.com/a", key="https://e.com/a",
                                 canonical="https://e.com/b", canonical_self=0))
        store.add_page(run, dict(base, url="https://e.com/b", key="https://e.com/b",
                                 canonical="https://e.com/b", canonical_self=1))
        store.add_page(run, dict(base, url="https://e.com/shop/shop/x",
                                 key="https://e.com/shop/shop/x", canonical="", canonical_self=0))
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("被 Canonical 化", kinds)
        self.assertIn("路径重复片段", kinds)


class HeadingsAndImagesTest(unittest.TestCase):
    def test_parser_heading_jump_and_img_dim(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><meta charset='utf-8'>"
                          "<title>t</title></head><body><h1>a</h1><h4>b</h4>"
                          "<img src='/a.png' alt='x'><img src='/b.png' alt='y' width='10' height='10'>"
                          "</body></html>", "https://e.com/")
        self.assertEqual(page.headings, [1, 4])
        self.assertEqual(page.img_no_dim, 1)

    def test_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hd.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "h_jump": 1, "img_no_dim": 3})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("标题层级跳跃", kinds)
        self.assertIn("图片缺宽高属性", kinds)


class LengthThresholdTest(unittest.TestCase):
    def test_parser_alt_max(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><meta charset='utf-8'><title>t</title></head>"
                          "<body><h1>a</h1><img src='/a.png' alt='" + "x" * 130 + "'></body></html>",
                          "https://e.com/")
        self.assertEqual(page.alt_max, 130)

    def test_rules(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "ln.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "h1_len": 81, "h2_len": 75, "alt_max": 120})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("H1 过长", "H2 过长", "图片 Alt 文本过长"):
            self.assertIn(k, kinds)


class Soft404Test(unittest.TestCase):
    def _run(self, **page) -> dict:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "s4.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"url": "https://e.com/a", "key": "https://e.com/a", "status": 200,
                "content_type": "text/html", "indexable": 1, "title": "t", "h1": "t",
                "words": 400, "is_https": 1, "canonical": "https://e.com/a",
                "canonical_self": 1}
        base.update(page)
        store.add_page(run, base)
        store.flush(force=True)
        return diagnose(store, run)["by_kind"]

    def test_phrase_under_500_words(self) -> None:
        kinds = self._run(title="Page Not Found", head_text="Oops", words=300)
        self.assertIn("软 404 页面", kinds)

    def test_phrase_over_500_words_not_flagged(self) -> None:
        kinds = self._run(title="Page Not Found", words=900)
        self.assertNotIn("软 404 页面", kinds)

    def test_404_suffix(self) -> None:
        kinds = self._run(url="https://e.com/404", key="https://e.com/404",
                          title="内容页", words=100)
        self.assertIn("软 404 页面", kinds)

    def test_title_short_30(self) -> None:
        kinds = self._run(title="二十个字符以下的标题示例", words=400)
        self.assertIn("标题过短", kinds)

    def test_desc_bounds(self) -> None:
        kinds = self._run(meta_desc="x" * 156)
        self.assertIn("描述过长", kinds)


class NonDescriptiveAnchorTest(unittest.TestCase):
    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "nd.db")
        self.addCleanup(store.close)
        return store

    def test_anchor_norm(self) -> None:
        from core.audit.rules import _anchor_norm
        self.assertEqual(_anchor_norm("  Click Here! "), "click here")
        self.assertEqual(_anchor_norm("READ MORE."), "read more")

    def test_rule_hits_and_skips_self(self) -> None:
        store = self._store()
        run = store.create_run("https://e.com/", {})
        for u in ("https://e.com/a", "https://e.com/b"):
            store.add_page(run, {"url": u, "key": u, "status": 200, "content_type": "text/html",
                                 "indexable": 1, "title": u[-1], "h1": u[-1], "words": 300,
                                 "is_https": 1, "canonical": u, "canonical_self": 1})
        store.add_links(run, "https://e.com/a", [
            {"dst_key": "https://e.com/b", "anchor": "点击这里", "internal": True},
            {"dst_key": "https://e.com/b", "anchor": "两居室价格", "internal": True},
        ])
        store.add_links(run, "https://e.com/b", [
            {"dst_key": "https://e.com/b", "anchor": "click here", "internal": True},
        ])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        rows = store.conn.execute(
            "SELECT url FROM audit_issues WHERE run_id=? AND kind='非描述性锚文本'", (run,)).fetchall()
        self.assertEqual([r[0] for r in rows], ["https://e.com/a"])
        self.assertIn("非描述性锚文本", kinds)


class ImageSizeProbeTest(unittest.TestCase):
    def test_rule_from_columns(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "im.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "img_big": 2, "img_big_kb": 480})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("图片体积过大", kinds)

    def test_no_rule_when_zero(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "im2.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1})
        store.flush(force=True)
        self.assertNotIn("图片体积过大", diagnose(store, run)["by_kind"])

    def test_probe_reads_content_length(self) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from core.audit import CrawlOptions
        from core.audit.imgprobe import image_size

        class H(BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", "204800")
                self.end_headers()
            do_GET = do_HEAD
            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_port}/a.png"
        self.assertEqual(image_size(url, CrawlOptions(timeout=5)), 204800)


if __name__ == "__main__":
    unittest.main()

class StructureParityTest(unittest.TestCase):
    """v6.6：重复 H1/H2、H1 非首个标题、head 非首元素、hreflang 位置与 lang、表单 action、站内搜索。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "sp.db")
        self.addCleanup(store.close)
        return store

    def _run(self, store, **page) -> dict:
        run = store.create_run("https://e.com/", {})
        base = {"url": "https://e.com/a", "key": "https://e.com/a", "status": 200,
                "content_type": "text/html", "indexable": 1, "title": "t", "h1": "t",
                "words": 400, "is_https": 1, "canonical": "https://e.com/a",
                "canonical_self": 1}
        base.update(page)
        store.add_page(run, base)
        store.flush(force=True)
        return run

    def test_parser_fields(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<p>x</p><html lang='zh-CN'><head><title>t</title>"
                          "<link rel='alternate' hreflang='en' href='/en/'></head><body>"
                          "<h2>a</h2><h1>b</h1><h2>a</h2><h1>b</h1>"
                          "<form action='http://x.com/p'></form>"
                          "<link rel='alternate' hreflang='ja' href='/ja/'></body></html>",
                          "https://e.com/")
        self.assertEqual(page.dup_h1, 1)
        self.assertEqual(page.dup_h2, 1)
        self.assertFalse(page.h1_first)
        self.assertFalse(page.head_first)
        self.assertEqual(page.hreflang_outside, 1)
        self.assertEqual(page.forms_insecure, 1)

    def test_rules_from_columns(self) -> None:
        store = self._store()
        run = self._run(store, dup_h1=1, dup_h2=2, h1_count=1, h1_first=0, head_first=0,
                        hreflang_outside=1, forms_insecure=1)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("重复 H1", "重复 H2", "H1 不是首个标题", "head 不是首元素",
                  "hreflang 在 head 外", "表单 action 指向 HTTP"):
            self.assertIn(k, kinds)

    def test_internal_search_param(self) -> None:
        store = self._store()
        run = self._run(store, url="https://e.com/search?q=abc",
                        key="https://e.com/search?q=abc")
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("内部搜索结果页", kinds)

    def test_normal_param_not_flagged(self) -> None:
        store = self._store()
        run = self._run(store, url="https://e.com/list?page=2",
                        key="https://e.com/list?page=2")
        kinds = diagnose(store, run)["by_kind"]
        self.assertNotIn("内部搜索结果页", kinds)

    def test_hreflang_lang_mismatch(self) -> None:
        store = self._store()
        run = self._run(store, lang="ja-JP")
        store.add_hreflang(run, "https://e.com/a",
                           [("zh-CN", "https://e.com/a"), ("x-default", "https://e.com/a")])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("hreflang 与 lang 不符", kinds)

class ContentTypeMismatchTest(unittest.TestCase):
    """v6.7：实际内容 vs 响应头声明（bad_content_type）。"""

    def test_pdf_behind_html_header(self) -> None:
        from core.audit.ctype import mismatch
        self.assertIn("application/pdf", mismatch("text/html", b"%PDF-1.4\n..."))

    def test_image_behind_html_header(self) -> None:
        from core.audit.ctype import mismatch
        self.assertIn("image/png", mismatch("text/html", b"\x89PNG\r\n\x1a\n" + b"0" * 64))

    def test_html_is_fine(self) -> None:
        from core.audit.ctype import mismatch
        self.assertEqual(mismatch("text/html; charset=utf-8", b"<!doctype html><html></html>"), "")

    def test_same_family_not_flagged(self) -> None:
        from core.audit.ctype import mismatch
        self.assertEqual(mismatch("application/xhtml+xml", b"<html><body>x</body></html>"), "")

    def test_rule_from_column(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "ct.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "ctype_mismatch": "声明 text/html，实际 application/pdf"})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("内容类型不符", kinds)


class HeadInvalidElementTest(unittest.TestCase):
    """v6.7：head 里出现非法元素。"""

    def test_parser_counts(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><div>摘要</div><title>t</title>"
                          "<p>x</p><meta charset='utf-8'></head><body><div>y</div></body></html>",
                          "https://e.com/")
        self.assertEqual(page.head_invalid, 2)
        self.assertEqual(page.head_invalid_tags, "div,p")

    def test_valid_head_not_counted(self) -> None:
        from core.audit.parser import parse_html
        page = parse_html("<!doctype html><html><head><meta charset='utf-8'><title>t</title>"
                          "<style>a{}</style><script>1</script><link rel='canonical' href='/'>"
                          "<noscript><meta name='x' content='y'></noscript></head><body></body></html>",
                          "https://e.com/")
        self.assertEqual(page.head_invalid, 0)

    def test_rule_from_column(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hi.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "head_invalid": 2, "head_invalid_tags": "div,p"})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("head 内非法元素", kinds)

class RenderedDiffTest(unittest.TestCase):
    """v6.8：渲染前后对比（标题/描述/H1/canonical/robots）。"""

    def _pages(self, raw_html: str, rendered_html: str):
        from core.audit.parser import parse_html
        return parse_html(raw_html, "https://e.com/a"), parse_html(rendered_html, "https://e.com/a")

    def test_canonical_mismatch(self) -> None:
        from core.audit.rendered import diff
        raw, ren = self._pages(
            "<html><head><link rel='canonical' href='https://e.com/a'></head><body></body></html>",
            "<html><head><link rel='canonical' href='https://e.com/b'></head><body></body></html>")
        out = diff(raw, ren)
        self.assertIn("https://e.com/b", out["isr_canon_diff"])

    def test_canonical_only_rendered(self) -> None:
        from core.audit.rendered import diff
        raw, ren = self._pages(
            "<html><head></head><body></body></html>",
            "<html><head><link rel='canonical' href='https://e.com/b'></head><body></body></html>")
        out = diff(raw, ren)
        self.assertEqual(out["isr_canon"], 1)
        self.assertEqual(out["isr_canon_diff"], "")

    def test_title_and_desc_js(self) -> None:
        from core.audit.rendered import diff
        raw, ren = self._pages(
            "<html><head><title>旧标题</title></head><body><h1>旧 H1</h1></body></html>",
            "<html><head><title>新标题</title><meta name='description' content='渲染后才有的描述'>"
            "</head><body><h1>新 H1</h1></body></html>")
        out = diff(raw, ren)
        self.assertEqual(out["isr_title_changed"], 1)
        self.assertEqual(out["isr_desc"], 1)
        self.assertEqual(out["isr_h1_changed"], 1)

    def test_h1_only_and_title_only(self) -> None:
        from core.audit.rendered import diff
        raw, ren = self._pages(
            "<html><head></head><body><p>x</p></body></html>",
            "<html><head><title>注入的标题</title></head><body><h1>注入的标题</h1></body></html>")
        out = diff(raw, ren)
        self.assertEqual(out["isr_h1"], 1)
        self.assertEqual(out["isr_title"], 1)

    def test_noindex_only_original(self) -> None:
        from core.audit.rendered import diff
        raw, ren = self._pages(
            "<html><head><meta name='robots' content='noindex'></head><body></body></html>",
            "<html><head></head><body></body></html>")
        out = diff(raw, ren)
        self.assertEqual(out["isr_noindex"], 1)
        self.assertEqual(out["isr_nofollow"], 0)

    def test_identical_pages_clean(self) -> None:
        from core.audit.rendered import diff
        html = ("<html><head><title>t</title><link rel='canonical' href='https://e.com/a'></head>"
                "<body><h1>t</h1></body></html>")
        raw, ren = self._pages(html, html)
        out = diff(raw, ren)
        self.assertEqual(sum(v for k, v in out.items() if k != "isr_canon_diff"), 0)


class PixelWidthTest(unittest.TestCase):
    """v6.8：标题/描述像素宽度（SF 561px / 985px）。"""

    def test_cjk_full_width(self) -> None:
        from core.audit.textpixels import measure
        self.assertEqual(measure("北京", 20), 40)

    def test_latin_measured(self) -> None:
        from core.audit.textpixels import measure
        self.assertGreater(measure("Beijing rentals", 20), 100)

    def test_long_title_flagged(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "px.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "title_px": 700, "desc_px": 1200})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("标题像素宽度过长", kinds)
        self.assertIn("描述像素宽度过长", kinds)


class RenderRuleColumnTest(unittest.TestCase):
    """v6.8：渲染差异列能转成问题条目。"""

    def test_rules_from_columns(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "isr.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a",
                             "status": 200, "content_type": "text/html", "indexable": 1,
                             "title": "t", "h1": "t", "words": 400, "is_https": 1,
                             "canonical": "https://e.com/a", "canonical_self": 1,
                             "isr_title": 1, "isr_title_changed": 1, "isr_desc": 1,
                             "isr_h1": 1, "isr_h1_changed": 1, "isr_canon": 1,
                             "isr_canon_diff": "原始 HTML 指向 https://e.com/a，渲染后变成 https://e.com/b",
                             "isr_noindex": 1, "isr_nofollow": 1})
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for k in ("标题仅渲染后出现", "标题被 JS 改写", "描述仅渲染后出现", "H1 仅渲染后出现",
                  "H1 被 JS 改写", "canonical 仅渲染后出现", "canonical 渲染前后不一致",
                  "noindex 仅原始 HTML", "nofollow 仅原始 HTML"):
            self.assertIn(k, kinds)

class HreflangConfirmTest(unittest.TestCase):
    """v6.9：hreflang 目标未链接 / 双向确认代码不一致 / CDN 识别。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "hl2.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url):
        store.add_page(run, {"url": url, "key": url, "status": 200, "depth": 0,
                             "content_type": "text/html", "indexable": 1,
                             "canonical": url, "canonical_self": 1,
                             "title": url, "h1": url, "words": 400, "is_https": 1})

    def test_unlinked_target(self) -> None:
        store, run = self._store()
        for loc in ("https://e.com/a", "https://e.com/b"):
            self._page(store, run, loc)
        store.add_hreflang(run, "https://e.com/a", [("a", "https://e.com/a"),
                                                    ("en", "https://e.com/b"),
                                                    ("x-default", "https://e.com/a")])
        store.add_hreflang(run, "https://e.com/b", [("a", "https://e.com/a"),
                                                    ("en", "https://e.com/b"),
                                                    ("x-default", "https://e.com/a")])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("hreflang 目标未链接", kinds)

    def test_confirmation_mismatch(self) -> None:
        store, run = self._store()
        for loc in ("https://e.com/en", "https://e.com/fr"):
            self._page(store, run, loc)
        store.add_hreflang(run, "https://e.com/en", [("en", "https://e.com/en"),
                                                    ("fr", "https://e.com/fr"),
                                                    ("x-default", "https://e.com/en")])
        # 目标页把自己写成 de，和来源页声明的 fr 对不上
        store.add_hreflang(run, "https://e.com/fr", [("de", "https://e.com/fr"),
                                                    ("en", "https://e.com/en"),
                                                    ("x-default", "https://e.com/en")])
        for src, dst in (("https://e.com/en", "https://e.com/fr"),
                         ("https://e.com/fr", "https://e.com/en")):
            store.add_links(run, src, [{"dst_key": dst, "anchor": "switch", "internal": True}])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("hreflang 确认页不一致", kinds)


class CdnDetectTest(unittest.TestCase):
    def test_cloudflare(self) -> None:
        from core.audit.cdn import detect
        self.assertEqual(detect({"cf-ray": "8c1-ABC"}), "Cloudflare")

    def test_cloudfront_and_aliyun(self) -> None:
        from core.audit.cdn import detect
        self.assertEqual(detect({"x-amz-cf-id": "abc"}), "Amazon CloudFront")
        self.assertEqual(detect({"via": "1.1 kunlun9.cn1234"}), "阿里云 CDN")

    def test_unknown_is_blank(self) -> None:
        from core.audit.cdn import detect
        self.assertEqual(detect({"server": "nginx"}), "")

class AuthTest(unittest.TestCase):
    """v6.10：HTTP Basic 与表单登录（含 CSRF 隐藏字段）。"""

    def _serve(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from urllib.parse import parse_qs

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/login":
                    body = ("<html><body><form method='post' action='/login'>"
                            "<input type='hidden' name='csrf' value='t0ken'>"
                            "<input name='username'><input name='password' type='password'>"
                            "</form></body></html>").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                ok = "sess=1" in (self.headers.get("Cookie") or "")
                if self.path == "/private" and not ok:
                    self.send_response(401)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = ("<html><head><title>私有页</title></head><body><h1>私有页</h1>"
                        "<a href='/private'>private</a></body></html>").encode() if ok else \
                       ("<html><head><title>首页</title></head><body><h1>首页</h1>"
                        "<a href='/private'>private</a></body></html>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode())
                good = (form.get("csrf", [""])[0] == "t0ken"
                        and form.get("username", [""])[0] == "u"
                        and form.get("password", [""])[0] == "p")
                if good:
                    self.send_response(302)
                    self.send_header("Set-Cookie", "sess=1; Path=/")
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}"

    def test_basic_header(self) -> None:
        from core.audit.auth import basic_header
        from core.audit.options import CrawlOptions
        self.assertEqual(basic_header("u", "p"), "Basic dTpw")
        hdr = CrawlOptions(auth_mode="basic", auth_user="u", auth_pass="p").merged_headers()
        self.assertEqual(hdr.get("Authorization"), "Basic dTpw")
        self.assertNotIn("Authorization", CrawlOptions().merged_headers())

    def test_extra_fields(self) -> None:
        from core.audit.auth import parse_extra
        self.assertEqual(parse_extra("a=1; b=2\nc=3"), {"a": "1", "b": "2", "c": "3"})

    def test_form_login_injects_cookie(self) -> None:
        from core.audit.crawler import crawl
        from core.audit.options import CrawlOptions
        base = self._serve()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "auth.db")
        self.addCleanup(store.close)
        res = crawl(base + "/", CrawlOptions(
            max_urls=5, workers=1, respect_robots=False, auth_mode="form",
            login_url=base + "/login", auth_user="u", auth_pass="p"), store=store)
        rows = {r["url"]: int(r["status"] or 0) for r in store.conn.execute(
            "SELECT url, status FROM audit_pages WHERE run_id=?", (int(res["run_id"]),))}
        self.assertEqual(rows.get(base + "/private"), 200, rows)

    def test_auth_failure_flagged(self) -> None:
        from core.audit.crawler import crawl
        from core.audit.options import CrawlOptions
        base = self._serve()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "auth2.db")
        self.addCleanup(store.close)
        res = crawl(base + "/", CrawlOptions(
            max_urls=5, workers=1, respect_robots=False, auth_mode="form",
            login_url=base + "/login", auth_user="u", auth_pass="bad"), store=store)
        kinds = diagnose(store, int(res["run_id"]))["by_kind"]
        self.assertIn("登录状态未生效", kinds)

class LinkRedirectTest(unittest.TestCase):
    """v6.11：内链指向 404 / 跳转页、canonical 指向跳转页、重定向链过长。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "ln.db")
        self.addCleanup(store.close)
        return store, store.create_run("https://e.com/", {})

    def _page(self, store, run, url, status=200, canonical=None, hops=0):
        store.add_page(run, {"url": url, "key": url, "status": status, "depth": 1,
                             "content_type": "text/html", "indexable": 1 if status == 200 else 0,
                             "canonical": canonical or url, "redirect_hops": hops,
                             "canonical_self": 1 if (canonical or url) == url else 0,
                             "title": url, "h1": url, "words": 400, "is_https": 1})

    def test_links_to_404_and_redirect(self) -> None:
        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/gone", status=404)
        self._page(store, run, "https://e.com/old", status=301)
        store.add_links(run, "https://e.com/", [
            {"dst_key": "https://e.com/gone", "anchor": "gone"},
            {"dst_key": "https://e.com/old", "anchor": "old"},
        ])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("内链指向 404", kinds)
        self.assertIn("链接指向跳转页", kinds)

    def test_canonical_to_redirect(self) -> None:
        store, run = self._store()
        self._page(store, run, "https://e.com/a", canonical="https://e.com/old")
        self._page(store, run, "https://e.com/old", status=302)
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("canonical 指向跳转页", kinds)

    def test_redirect_chain_long(self) -> None:
        store, run = self._store()
        self._page(store, run, "https://e.com/a", hops=4)
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        self.assertIn("重定向链过长", kinds)

    def test_clean_site_quiet(self) -> None:
        store, run = self._store()
        self._page(store, run, "https://e.com/")
        self._page(store, run, "https://e.com/b")
        store.add_links(run, "https://e.com/", [{"dst_key": "https://e.com/b", "anchor": "b"}])
        store.flush(force=True)
        kinds = diagnose(store, run)["by_kind"]
        for kind in ("内链指向 404", "链接指向跳转页", "canonical 指向跳转页", "重定向链过长"):
            self.assertNotIn(kind, kinds, kind)

class Semantic632Test(unittest.TestCase):
    """v6.32：多条 H2 / 标题与描述像素过短 / X 标题与描述重复 / 描述被 JS 改写。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "s632.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        base = {"status": 200, "content_type": "text/html; charset=utf-8",
                "indexable": 1, "title": "标题", "h1": "H1", "words": 300,
                "title_count": 1, "size": 2048, "has_head": 1, "has_body": 1,
                "doctype_ok": 1, "meta_desc": "描述", "canonical": "", "viewport": 1}
        store.add_page(run, {**base, "url": "https://e.com/a", "key": "https://e.com/a",
                             "h2_count": 3, "title_px": 150, "desc_px": 300,
                             "tw_title": "同一个 X 标题", "tw_description": "同一个 X 描述",
                             "isr_desc_changed": 1})
        store.add_page(run, {**base, "url": "https://e.com/b", "key": "https://e.com/b",
                             "h2_count": 1, "tw_title": "同一个 X 标题",
                             "tw_description": "同一个 X 描述"})
        store.flush(force=True)
        diagnose(store, run)
        return store, run

    def _hit(self, store, run, kind) -> list[str]:
        return sorted(r["url"] for r in store.conn.execute(
            "SELECT url FROM audit_issues WHERE run_id=? AND kind=?", (run, kind)))

    def test_pixel_and_h2(self) -> None:
        store, run = self._store()
        self.assertEqual(self._hit(store, run, "标题像素宽度过短"), ["https://e.com/a"])
        self.assertEqual(self._hit(store, run, "描述像素宽度过短"), ["https://e.com/a"])
        self.assertEqual(self._hit(store, run, "多个 H2 标签"), ["https://e.com/a"])

    def test_x_card_duplicates(self) -> None:
        store, run = self._store()
        self.assertEqual(self._hit(store, run, "X 标题重复"),
                         ["https://e.com/a", "https://e.com/b"])
        self.assertEqual(self._hit(store, run, "X 描述重复"),
                         ["https://e.com/a", "https://e.com/b"])

    def test_desc_rewritten_by_js(self) -> None:
        store, run = self._store()
        self.assertEqual(self._hit(store, run, "描述被 JS 改写"), ["https://e.com/a"])

class SerpPreviewTest(unittest.TestCase):
    """v6.33：SERP 摘要预览按 561px / 985px 截断，且与像素规则同源。"""

    def test_short_text_untouched(self) -> None:
        p = serp.preview({"url": "https://e.com/a", "title": "短标题", "meta_desc": "短描述"})
        self.assertFalse(p["title_cut"])
        self.assertFalse(p["desc_cut"])
        self.assertEqual(p["title_shown"], "短标题")
        self.assertLess(p["title_px"], serp.TITLE_MAX_PX)

    def test_long_title_clipped(self) -> None:
        p = serp.preview({"url": "https://e.com/a", "title": "很长的标题" * 60, "meta_desc": ""})
        self.assertTrue(p["title_cut"])
        self.assertTrue(p["title_shown"].endswith("…"))
        self.assertLessEqual(p["title_px"], serp.TITLE_MAX_PX)
        self.assertEqual(p["title_keep"], len(p["title_shown"]) - 1)

    def test_long_desc_clipped(self) -> None:
        p = serp.preview({"url": "https://e.com/a", "title": "", "meta_desc": "很长的描述" * 120})
        self.assertTrue(p["desc_cut"])
        self.assertLessEqual(p["desc_px"], serp.DESC_MAX_PX)

    def test_display_url_breadcrumb(self) -> None:
        self.assertEqual(serp.display_url("https://e.com/a/b/c"), "e.com › a › b › c")
        self.assertEqual(serp.display_url("https://e.com/"), "e.com")

    def test_rows_for_skips_non_200(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "serp.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/ok", "key": "https://e.com/ok",
                             "status": 200, "title": "有标题", "meta_desc": "有描述"})
        store.add_page(run, {"url": "https://e.com/gone", "key": "https://e.com/gone",
                             "status": 404, "title": "丢了", "meta_desc": ""})
        store.add_page(run, {"url": "https://e.com/empty", "key": "https://e.com/empty",
                             "status": 200, "title": "", "meta_desc": ""})
        store.flush(force=True)
        rows = serp.rows_for(store, run)
        self.assertEqual([r["url"] for r in rows], ["https://e.com/ok"])

class LinkRankTest(unittest.TestCase):
    """v6.34：内链权重用 PageRank(d=0.85)，nofollow 与站外不计入。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "rank.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        for name in ("a", "b", "c", "d"):
            store.add_page(run, {"url": f"https://e.com/{name}", "key": f"https://e.com/{name}",
                                 "status": 200, "title": name, "inlinks": 0})
        store.add_links(run, "https://e.com/a", [
            {"dst_key": "https://e.com/b", "anchor": "b"},
            {"dst_key": "https://e.com/c", "anchor": "c"},
        ])
        store.add_links(run, "https://e.com/b", [
            {"dst_key": "https://e.com/c", "anchor": "c"},
            {"dst_key": "https://e.com/d", "anchor": "d", "nofollow": True},
        ])
        store.flush(force=True)
        return store, run

    def test_pagerank_order(self) -> None:
        store, run = self._store()
        payload = linkrank.build(store, run)
        rows = {r["url"].rsplit("/", 1)[-1]: r for r in payload["rows"]}
        self.assertEqual(payload["pages"], 4)
        self.assertEqual(rows["c"]["rank"], 1)
        self.assertEqual(rows["c"]["score"], 100.0)
        self.assertGreater(rows["c"]["score"], rows["b"]["score"])
        self.assertGreater(rows["b"]["score"], rows["a"]["score"])

    def test_nofollow_excluded(self) -> None:
        store, run = self._store()
        payload = linkrank.build(store, run)
        rows = {r["url"].rsplit("/", 1)[-1]: r for r in payload["rows"]}
        self.assertEqual(rows["d"]["rank"], 4)

    def test_empty_run(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "empty.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        payload = linkrank.build(store, run)
        self.assertEqual(payload["rows"], [])
        self.assertEqual(payload["edges"], 0)

class DirectivesTest(unittest.TestCase):
    """v6.35：meta robots 与 X-Robots-Tag 合并、不可索引原因优先级。"""

    def test_tokens_and_merge(self) -> None:
        self.assertEqual(directives.tokens("NOINDEX, nofollow"), ["noindex", "nofollow"])
        merged = directives.merge("noindex, nofollow", "noarchive")
        self.assertEqual(merged["text"], "noindex, nofollow, noarchive")
        self.assertTrue(merged["noindex"])
        self.assertTrue(merged["nofollow"])
        self.assertFalse(directives.merge("index,follow", "")["noindex"])
        self.assertTrue(directives.merge("none", "")["noindex"])
        self.assertTrue(directives.merge("none", "")["nofollow"])

    def test_reason_precedence(self) -> None:
        self.assertEqual(directives.reason({"status": 200, "error": "robots.txt 禁止抓取"}), "robots.txt 禁止抓取")
        self.assertEqual(directives.reason({"status": 404, "error": ""}), "HTTP 404")
        self.assertEqual(directives.reason({"status": 200, "robots": "noindex,follow"}),
                         "noindex（meta robots）")
        self.assertEqual(directives.reason({"status": 200, "xrobots": "noindex"}),
                         "noindex（X-Robots-Tag）")
        self.assertEqual(directives.reason({"status": 200, "canonical": "https://e.com/other",
                                            "canonical_self": 0}),
                         "canonical 指向 https://e.com/other")
        self.assertEqual(directives.reason({"status": 200, "canonical": "https://e.com/a",
                                            "canonical_self": 1}), "")

    def test_build_flags(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = AuditStore(Path(tmp.name) / "dir.db")
        self.addCleanup(store.close)
        run = store.create_run("https://e.com/", {})
        store.add_page(run, {"url": "https://e.com/a", "key": "https://e.com/a", "status": 200,
                             "indexable": 0, "robots": "noindex", "xrobots": "noarchive"})
        store.add_page(run, {"url": "https://e.com/b", "key": "https://e.com/b", "status": 200,
                             "indexable": 1})
        store.flush(force=True)
        rows = {r["url"].rsplit("/", 1)[-1]: r for r in directives.build(store, run)}
        self.assertTrue(rows["a"]["noindex"])
        self.assertEqual(rows["a"]["directives"], "noindex, noarchive")
        self.assertEqual(rows["a"]["reason"], "noindex（meta robots、X-Robots-Tag）")
        self.assertEqual(rows["b"]["reason"], "")
        self.assertEqual(rows["b"]["directives"], "")


class ExternalTabTest(unittest.TestCase):
    """外链页签：站外链接单独入库、按目标 URL 聚合，且不污染内链。"""

    def test_external_links_collected_and_grouped(self) -> None:
        from core.audit import external as external_mod

        class H(BaseHTTPRequestHandler):
            pages = {
                "/": "<html><head><title>外链测试首页标题</title></head><body><h1>首页</h1>"
                     "<a href='/a'>A</a>"
                     "<a href='https://partner.example/x'>合作方</a>"
                     "<a href='https://vendor.example/y' rel='nofollow'>供应商</a>"
                     "</body></html>",
                "/a": "<html><head><title>第二个页面标题</title></head><body><h1>A</h1>"
                      "<a href='/'>回首页</a>"
                      "<a href='https://partner.example/x'>合作方</a>"
                      "</body></html>",
            }

            def do_GET(self) -> None:  # noqa: N802
                body = self.pages.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            opts = CrawlOptions(max_urls=10, workers=2, timeout=5, respect_robots=False)
            result = crawl(base, opts, store=store)
            payload = external_mod.build(store, result["run_id"])
            self.assertEqual(payload["urls"], 2)
            self.assertEqual(payload["domains"], 2)
            self.assertEqual(payload["links"], 3)
            self.assertEqual(payload["nofollow"], 1)
            top = payload["rows"][0]
            self.assertEqual(top["url"], "https://partner.example/x")
            self.assertEqual(top["links"], 2)
            self.assertEqual(top["pages"], 2)
            self.assertEqual(top["anchor"], "合作方")
            nf = [r for r in payload["rows"] if r["host"] == "vendor.example"][0]
            self.assertEqual(nf["nofollow"], 1)
            # 外链不进内链表，内链图与内链权重不受影响
            internal = store.conn.execute(
                "SELECT COUNT(*) FROM audit_links WHERE run_id=? AND internal=0",
                (result["run_id"],)).fetchone()[0]
            self.assertEqual(internal, 0)
            self.assertEqual(result["urls"], 2)
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class MetaKeywordsTest(unittest.TestCase):
    """Meta 关键词页签：拆分、个数、同组重复与全站词频。"""

    def test_split_keywords(self) -> None:
        from core.audit.metakeywords import split_keywords

        self.assertEqual(split_keywords("电池, 储能、动力电池；Battery | battery"),
                         ["电池", "储能", "动力电池", "Battery"])
        self.assertEqual(split_keywords("  ,,  "), [])
        self.assertEqual(split_keywords(""), [])

    def test_build_groups_and_frequency(self) -> None:
        from core.audit import metakeywords as mk

        class H(BaseHTTPRequestHandler):
            pages = {
                "/": "<html><head><title>关键词测试首页</title>"
                     "<meta name='keywords' content='电池, 储能, 动力电池'></head>"
                     "<body><h1>首页</h1><a href='/a'>A</a><a href='/b'>B</a></body></html>",
                "/a": "<html><head><title>关键词测试页 A</title>"
                      "<meta name='keywords' content='动力电池、储能、电池'></head>"
                      "<body><h1>A</h1><a href='/'>回首页</a></body></html>",
                "/b": "<html><head><title>关键词测试页 B</title></head>"
                      "<body><h1>B</h1><a href='/'>回首页</a></body></html>",
            }

            def do_GET(self) -> None:  # noqa: N802
                body = self.pages.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            result = crawl(base, CrawlOptions(max_urls=10, workers=2, timeout=5,
                                              respect_robots=False), store=store)
            payload = mk.build(store, result["run_id"])
            self.assertEqual(payload["pages"], 3)
            self.assertEqual(payload["has"], 2)
            self.assertEqual(payload["missing"], 1)
            self.assertEqual(payload["distinct"], 3)
            # / 与 /a 关键词集合相同（顺序无关），互为同组，两组页数都是 2
            dup = sorted(r["dup"] for r in payload["rows"] if r["dup"])
            self.assertEqual(dup, [2, 2])
            top = {r["keyword"]: r["pages"] for r in payload["top"]}
            self.assertEqual(top["电池"], 2)
            self.assertEqual(top["储能"], 2)
            self.assertEqual(top["动力电池"], 2)
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class PageSpeedTest(unittest.TestCase):
    """PageSpeed 页签：请求参数、响应解析与入库聚合（用本地假 PSI 服务，不消耗额度）。"""

    @staticmethod
    def _payload(perf=0.72):
        return {
            "lighthouseResult": {
                "categories": {
                    "performance": {"score": perf},
                    "accessibility": {"score": 0.91},
                    "seo": {"score": 1.0},
                    "best-practices": {"score": 0.83},
                },
                "audits": {
                    "first-contentful-paint": {"numericValue": 1812.3},
                    "largest-contentful-paint": {"numericValue": 3421.7},
                    "cumulative-layout-shift": {"numericValue": 0.052},
                    "total-blocking-time": {"numericValue": 210.4},
                    "speed-index": {"numericValue": 2900.1},
                    "interactive": {"numericValue": 4100.0},
                    "server-response-time": {"numericValue": 320.0},
                },
            },
            "loadingExperience": {
                "metrics": {
                    "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 4100},
                    "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 8},
                    "INTERACTION_TO_NEXT_PAINT": {"percentile": 210},
                    "EXPERIMENTAL_TIME_TO_FIRST_BYTE": {"percentile": 900},
                }
            },
            "originLoadingExperience": {
                "metrics": {
                    "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 3800},
                    "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 5},
                }
            },
        }

    def test_query_params(self) -> None:
        from core.audit import psi

        q = psi.build_query("https://example.com/a?x=1&y=2", "KEY123", "desktop", True)
        self.assertIn("url=https%3A%2F%2Fexample.com%2Fa", q)
        self.assertIn("key=KEY123", q)
        self.assertIn("strategy=desktop", q)
        self.assertIn("category=PERFORMANCE", q)
        self.assertIn("category=ACCESSIBILITY", q)
        self.assertIn("category=SEO", q)
        self.assertIn("category=BEST_PRACTICES", q)
        # 不给可访问性时就不该带 ACCESSIBILITY；无 key 时不带 key 参数
        q2 = psi.build_query("https://example.com/", "", "mobile", False)
        self.assertNotIn("ACCESSIBILITY", q2)
        self.assertNotIn("key=", q2)
        self.assertIn("strategy=mobile", q2)

    def test_parse_response(self) -> None:
        from core.audit import psi

        m = psi.parse(self._payload())
        self.assertEqual(m["performance"], 72)
        self.assertEqual(m["accessibility"], 91)
        self.assertEqual(m["seo"], 100)
        self.assertEqual(m["best_practices"], 83)
        self.assertEqual(m["fcp_ms"], 1812.3)
        self.assertEqual(m["lcp_ms"], 3421.7)
        self.assertEqual(m["cls"], 0.052)
        self.assertEqual(m["tbt_ms"], 210.4)
        self.assertEqual(m["field_lcp_ms"], 4100)
        self.assertEqual(m["field_cls"], 0.08)
        self.assertEqual(m["field_inp_ms"], 210)
        self.assertEqual(m["origin_lcp_ms"], 3800)
        self.assertEqual(m["error"], "")

    def test_run_against_fake_api(self) -> None:
        import json as _json
        from core.audit import psi

        calls = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                calls.append(self.path)
                body = _json.dumps(PageSpeedTest._payload()).encode("utf-8")
                if "boom" in urllib.parse.unquote(self.path):
                    self.send_response(429)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error":{"code":429,"message":"Quota exceeded"}}')
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            run_id = store.create_run("https://example.com/", {})
            store.add_page(run_id, {"url": "https://example.com/a", "key": "https://example.com/a",
                                    "status": 200, "content_type": "text/html"})
            store.add_page(run_id, {"url": "https://example.com/boom", "key": "https://example.com/boom",
                                    "status": 200, "content_type": "text/html"})
            store.add_page(run_id, {"url": "https://example.com/p.pdf", "key": "https://example.com/p.pdf",
                                    "status": 200, "content_type": "application/pdf"})
            store.flush(force=True)
            urls = psi.targets(store, run_id, 10)
            self.assertEqual(urls, ["https://example.com/a", "https://example.com/boom"])

            endpoint = f"http://127.0.0.1:{server.server_port}/psi"
            res = psi.run(store, run_id, urls, "K", "mobile", interval=0,
                          endpoint=endpoint)
            self.assertEqual(res, {"done": 2, "ok": 1, "failed": 1, "total": 2})
            self.assertEqual(len(calls), 2)
            self.assertTrue(all("category=PERFORMANCE" in c for c in calls))
            self.assertTrue(all("strategy=mobile" in c for c in calls))

            payload = psi.build(store, run_id)
            self.assertEqual(payload["total"], 2)
            self.assertEqual(payload["measured"], 1)
            self.assertEqual(payload["failed"], 1)
            self.assertEqual(payload["avg"], 72.0)
            ok_row = [r for r in payload["rows"] if not r["error"]][0]
            self.assertEqual(ok_row["performance"], 72)
            self.assertEqual(ok_row["field_lcp_ms"], 4100)
            bad_row = [r for r in payload["rows"] if r["error"]][0]
            self.assertIn("429", bad_row["error"])
            self.assertIn("Quota", bad_row["error"])
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class GscTest(unittest.TestCase):
    """Search Console URL Inspection：属性匹配、20 列映射、配额短路（本地假 API）。"""

    @staticmethod
    def _payload(verdict="PASS", rich="PARTIAL", mobile="MOBILE_FRIENDLY"):
        return {
            "inspectionResult": {
                "inspectionResultLink": "https://search.google.com/search-console/inspect?x=1",
                "indexStatusResult": {
                    "verdict": verdict,
                    "coverageState": "Submitted and indexed",
                    "robotsTxtState": "ALLOWED",
                    "indexingState": "INDEXING_ALLOWED",
                    "lastCrawlTime": "2026-12-01T03:04:05Z",
                    "crawledAs": "MOBILE",
                    "pageFetchState": "SUCCESSFUL",
                    "googleCanonical": "https://example.com/a",
                    "userCanonical": "https://example.com/a",
                },
                "mobileUsabilityResult": {
                    "verdict": mobile,
                    "issues": [{"issueType": "CONTENT_WIDER_THAN_SCREEN",
                                "message": "Content wider than screen"}],
                },
                "richResultsResult": {
                    "verdict": rich,
                    "detectedItems": [
                        {"richResultType": "Product snippets",
                         "items": [{"name": "x", "issues": [
                             {"severity": "WARNING", "issueMessage": "w"},
                             {"severity": "ERROR", "issueMessage": "e"}]}]},
                        {"richResultType": "Breadcrumbs",
                         "items": [{"name": "y", "issues": [
                             {"severity": "WARNING", "issueMessage": "w2"}]}]},
                    ],
                },
                "ampResult": {"verdict": "PASS", "issues": []},
            }
        }

    def test_property_match(self) -> None:
        from core.audit import gsc

        sites = ["sc-domain:example.com", "https://example.com/blog/tech/",
                 "https://example.com/shop/cn/", "https://other.com/"]
        # 路径匹配更长的那条优先于域属性
        self.assertEqual(gsc.match_property("https://example.com/blog/tech/post-1", sites),
                         "https://example.com/blog/tech/")
        self.assertEqual(gsc.match_property("https://example.com/shop/cn/a/b", sites),
                         "https://example.com/shop/cn/")
        # 同分时按 sites 顺序取第一条（SF 就是 n <= best 就跳过）
        self.assertEqual(gsc.match_property("https://example.com/blog/post-1", sites),
                         "sc-domain:example.com")
        # 域名带 www 也能落到域属性
        self.assertEqual(gsc.match_property("https://www.example.com/x", sites),
                         "sc-domain:example.com")
        # 都不匹配时退回默认属性
        self.assertEqual(gsc.match_property("https://nope.org/x", sites,
                                            "https://example.com/"),
                         "https://example.com/")

    def test_parse_mapping(self) -> None:
        from core.audit import gsc

        row = gsc.parse(self._payload())
        self.assertEqual(row["summary"], "URL is on Google")
        self.assertEqual(row["coverage_state"], "Submitted and indexed")
        self.assertEqual(row["crawl_allowed"], "Yes")
        self.assertEqual(row["indexing_allowed"], "Yes")
        self.assertEqual(row["page_fetch"], "Successful")
        self.assertEqual(row["crawled_as"], "Mobile user agent")
        self.assertEqual(row["mobile_verdict"], "Page is mobile friendly")
        self.assertEqual(row["mobile_issues"], "Content wider than screen")
        self.assertEqual(row["rich_verdict"], "Valid with warnings")
        self.assertEqual(row["rich_types"], "Product snippets, Breadcrumbs")
        self.assertEqual(row["rich_errors"], "Product snippets")
        self.assertEqual(row["rich_warnings"], "Product snippets, Breadcrumbs")
        self.assertIsInstance(row["days_since"], int)

        bad = gsc.parse(self._payload(verdict="PASS", rich="FAIL",
                                      mobile="NOT_MOBILE_FRIENDLY"))
        self.assertEqual(bad["summary"], "URL is on Google, but has issues")
        self.assertEqual(bad["rich_verdict"], "Invalid")
        self.assertEqual(bad["mobile_verdict"], "Page is not mobile friendly")

        out = gsc.parse(self._payload(verdict="FAIL"))
        self.assertEqual(out["summary"], "URL is not on Google")

    def test_run_against_fake_api(self) -> None:
        import json as _json
        from google.oauth2.credentials import Credentials
        from core.audit import gsc

        calls = []
        bodies = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = _json.loads(self.rfile.read(length) or b"{}")
                calls.append(self.path)
                bodies.append(body)
                url = body.get("inspectionUrl", "")
                if "quota" in url:
                    payload = _json.dumps({"error": {
                        "code": 403, "message": "Quota exceeded for quota metric 'Queries'"}})
                    self.send_response(403)
                elif "noidx" in url:
                    payload = _json.dumps({"inspectionResult": {"inspectionResultLink": "x"}})
                    self.send_response(200)
                else:
                    payload = _json.dumps(GscTest._payload())
                    self.send_response(200)
                data = payload.encode("utf-8")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                data = _json.dumps({"siteEntry": [
                    {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"},
                    {"siteUrl": "https://unverified.com/", "permissionLevel": "siteUnverifiedUser"},
                ]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            service = gsc.build_service(
                Credentials(token="fake"),
                endpoint=f"http://127.0.0.1:{server.server_port}/", timeout=10)
            sites = gsc.list_sites(service)
            self.assertEqual(sites, ["sc-domain:example.com"])

            run_id = store.create_run("https://example.com/", {})
            urls = ["https://example.com/a", "https://example.com/noidx",
                    "https://example.com/quota", "https://example.com/later"]
            res = gsc.run(store, service, run_id, urls, sites, wait=0)
            store.flush(force=True)
            self.assertEqual(res, {"done": 4, "ok": 1, "failed": 2,
                                   "skipped": 1, "total": 4})
            # 配额命中后最后一条被短路，没再发请求
            self.assertEqual(len(calls), 3)
            self.assertTrue(all(c.startswith("/v1/urlInspection/index:inspect") for c in calls))
            for body in bodies:
                self.assertEqual(set(body), {"inspectionUrl", "siteUrl"})
                self.assertEqual(body["siteUrl"], "sc-domain:example.com")

            rows = {r["url"]: r for r in gsc.build(store, run_id)["rows"]}
            self.assertEqual(rows["https://example.com/a"]["status"], "成功")
            self.assertEqual(rows["https://example.com/noidx"]["status"], "失败")
            self.assertIn("Inspection Result not found", rows["https://example.com/noidx"]["error"])
            self.assertEqual(rows["https://example.com/later"]["status"], "跳过")
            self.assertEqual(rows["https://example.com/later"]["error"],
                             gsc.QUOTA_SHORTCIRCUIT)
            self.assertIn("coverage_state", gsc.build(store, run_id)["rows"][0])
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()


class GscSearchAnalyticsTest(unittest.TestCase):
    """Search Analytics：请求体、翻页、指标解析与入库（本地假 GSC 服务）。"""

    def test_query_body(self) -> None:
        from core.audit import gsc

        body = gsc.build_sa_query("2026-11-01", "2026-11-28", 0, 25000)
        self.assertEqual(body["dimensions"], ["page"])
        self.assertEqual(body["rowLimit"], 25000)
        self.assertEqual(body["startRow"], 0)
        self.assertNotIn("searchType", body)
        self.assertNotIn("dimensionFilterGroups", body)

        body = gsc.build_sa_query("2026-11-01", "2026-11-28", 25000, 120,
                                  "image", "MOBILE", "CHN", "示例品牌", "notContains")
        self.assertEqual(body["searchType"], "image")
        filters = body["dimensionFilterGroups"][0]["filters"]
        self.assertEqual(filters[0], {"dimension": "device", "expression": "MOBILE"})
        self.assertEqual(filters[1], {"dimension": "country", "expression": "CHN"})
        self.assertEqual(filters[2], {"dimension": "query", "expression": "示例品牌",
                                      "operator": "notContains"})

    def test_run_against_fake_api(self) -> None:
        import json as _json
        from google.oauth2.credentials import Credentials
        from core.audit import gsc

        bodies = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = _json.loads(self.rfile.read(n) or b"{}")
                bodies.append(body)
                start = int(body.get("startRow") or 0)
                rows = [
                    {"keys": ["https://example.com/a"], "clicks": 10, "impressions": 100,
                     "ctr": 0.1, "position": 3.2},
                    {"keys": ["https://example.com/b"], "clicks": 0, "impressions": 20,
                     "ctr": 0.0, "position": 12.5},
                    {"keys": ["https://example.com/c"], "clicks": 2, "impressions": 8,
                     "ctr": 0.25, "position": 7.0},
                ]
                payload = {"rows": rows[start:start + 2]}
                data = _json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        store = AuditStore(Path(tmp.name) / "t.db")
        try:
            service = gsc.build_service(
                Credentials(token="fake"),
                endpoint=f"http://127.0.0.1:{server.server_port}/", timeout=10)
            run_id = store.create_run("https://example.com/", {})
            for u in ("https://example.com/a", "https://example.com/b",
                      "https://example.com/c", "https://example.com/d"):
                store.add_page(run_id, {"url": u, "key": u, "status": 200,
                                        "content_type": "text/html", "depth": 1})
            store.flush(force=True)

            res = gsc.run_sa(store, service, run_id, "https://example.com/",
                             "2026-11-01", "2026-11-28", row_limit=2)
            store.flush(force=True)
            self.assertEqual(res["rows"], 3)
            self.assertEqual(res["clicks"], 12.0)
            self.assertEqual(res["impressions"], 128.0)
            # 3 行、每页 2 行 → 两页请求；第二页 startRow=2
            self.assertEqual(len(bodies), 2)
            self.assertEqual(bodies[1]["startRow"], 2)

            agg = gsc.build_sa(store, run_id)
            self.assertEqual(agg["total"], 3)
            self.assertEqual(agg["clicks"], 12.0)
            self.assertEqual(agg["impressions"], 128.0)
            self.assertEqual(agg["no_data"], 1)  # /d 没有数据
            self.assertAlmostEqual(agg["ctr"], 9.38, places=2)
            self.assertEqual(agg["rows"][0]["url"], "https://example.com/a")
        finally:
            store.close()
            tmp.cleanup()
            server.shutdown()

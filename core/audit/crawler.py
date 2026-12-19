"""BFS 抓取调度：线程池抓取、主线程落库，十万级 URL 也能边抓边存。"""

from __future__ import annotations

import hashlib
import re
import threading
import urllib.robotparser
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from typing import Any, Callable

from . import urls
from .extract import Extractor
from .metakeywords import split_keywords as _split_keywords
from .ctype import mismatch as ctype_mismatch
from .imgprobe import image_size
from .fetcher import FetchResult, fetch
from .options import CrawlOptions
from .ogimg import probe as og_probe
from .parser import Link, decode_body, parse_html
from .content import fingerprint
from .readability import analyze
from .rendered import diff as render_diff
from . import textpixels
from . import cdn
from . import auth as auth_mod
from . import robots as robots_mod
from .structured import analyze as sd_analyze
from . import fulltext
from .pdf import parse_pdf
from .store import AuditStore

Event = Callable[[dict[str, Any]], None]


def _empty_row(url: str, key: str, depth: int) -> dict[str, Any]:
    return {
        "url": url, "key": key, "status": 0, "final_url": "", "content_type": "",
        "size": 0, "ms": 0, "depth": depth, "inlinks": 0,
        "title": "", "title_len": 0, "meta_desc": "", "meta_desc_len": 0,
        "h1": "", "h1_count": 0, "h2_count": 0,
        "canonical": "", "canonical_self": 0, "robots": "", "indexable": 1,
        "words": 0, "images": 0, "img_noalt": 0, "jsonld": 0, "hreflang": 0,
        "lang": "", "is_https": 0, "mixed": 0, "dup_key": "", "error": "",
        "rendered": 0, "canonical_count": 0, "is_amp": 0, "amp_link": "",
        "next_prev": "", "js_errors": 0, "js_error_text": "",
        "js_files": 0, "css_files": 0,
    }


def read_url_list(path: str) -> list[str]:
    """读取网址列表文件：一行一个 URL，自动忽略空行/注释，保留顺序去重。"""
    out: list[str] = []
    seen: set[str] = set()
    raw = Path(path).read_text(encoding="utf-8-sig", errors="ignore")
    for line in raw.splitlines():
        line = line.strip().strip('"').strip("'")
        if not line or line.startswith("#"):
            continue
        if "," in line:            # CSV 里第一列当 URL
            line = line.split(",")[0].strip().strip('"')
        if not re.match(r"(?i)^(https?|file)://", line):
            continue
        if line in seen:
            continue
        seen.add(line)
        out.append(line)
    return out


def parse_sitemap(xml_text: str) -> tuple[list[str], list[str]]:
    """解析 sitemap.xml，返回 (页面 URL, 子 sitemap URL)。兼容 sitemapindex 与纯文本清单。"""
    pages: list[str] = []
    children: list[str] = []
    blocks = re.findall(r"<url>(.*?)</url>", xml_text, re.S | re.I)
    for block in blocks:
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S | re.I)
        if loc:
            pages.append(re.sub(r"\s+", "", loc.group(1)))
    for block in re.findall(r"<sitemap>(.*?)</sitemap>", xml_text, re.S | re.I):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S | re.I)
        if loc:
            children.append(re.sub(r"\s+", "", loc.group(1)))
    if not pages and not children:      # 纯文本 sitemap
        pages = [ln.strip() for ln in xml_text.splitlines()
                 if ln.strip().lower().startswith("http")]
    return pages, children



class _Crawler:
    def __init__(self, site: str, options: CrawlOptions, store: AuditStore,
                 on_event: Event | None, should_stop: Callable[[], bool] | None,
                 resume_run: int = 0) -> None:
        self.options = options
        self.store = store
        self.on_event = on_event or (lambda _e: None)
        self.should_stop = should_stop or (lambda: False)
        self.resume = int(resume_run or 0)
        self.entry = urls.start_url(site) if site else ""
        self.seeds: list[str] = self._build_seeds()
        self.seed = self.seeds[0] if self.seeds else self.entry
        if self.resume:
            row = store.conn.execute(
                "SELECT site FROM audit_runs WHERE id=?", (self.resume,)).fetchone()
            if row and row["site"]:
                self.seed = urls.start_url(row["site"]) or row["site"]
                self.entry = self.seed
        self.root_host = urls.host_of(self.seed) if self.seed else ""
        self.robots: urllib.robotparser.RobotFileParser | None = None
        self._robots_parsed: dict | None = None
        self.extractor = Extractor(options.extract_rules)
        self._include = self._compile_patterns(options.include_regex)
        self._exclude = self._compile_patterns(options.exclude_regex)
        self._renderer: Any = None
        self._render_error = ""
        self._shots_dir: Path | None = None
        self._seen: set[str] = set()
        self._lock = threading.Lock()
        self._tags: Counter = Counter()
        self._tag_pages: Counter = Counter()
        self._classes: Counter = Counter()
        self._class_pages: Counter = Counter()
        self._ids: Counter = Counter()
        self._id_pages: Counter = Counter()

    def _build_seeds(self) -> list[str]:
        src = (self.options.source or "spider").lower()
        path = (self.options.source_path or "").strip()
        if src == "list" and path:
            return [urls.normalize(u) for u in read_url_list(path)][: self.options.max_urls]
        if src == "sitemap" and path:
            self.sitemap_files: list[tuple[str, int, int]] = []
            bodies: list[str] = []
            queue = [path]
            while queue and len(bodies) < 5:
                target = queue.pop(0)
                try:
                    if target.lower().startswith("http"):
                        res = fetch(target, self.options)
                        text = decode_body(res.body, res.charset)
                    else:
                        text = Path(target).read_text(encoding="utf-8-sig", errors="ignore")
                except Exception:
                    continue
                bodies.append(text)
                _pages_now, children = parse_sitemap(text)
                self.sitemap_files.append((target, len(text.encode("utf-8", "ignore")),
                                           len(_pages_now)))
                _, children = parse_sitemap(text)
                queue.extend(children)
            pages: list[str] = []
            raw: list[str] = []
            seen: set[str] = set()
            for text in bodies:
                for u in parse_sitemap(text)[0]:
                    if u:
                        raw.append(u)
                    if u and u not in seen:
                        seen.add(u)
                        pages.append(urls.normalize(u))
            self.sitemap_urls = raw
            return pages[: self.options.max_urls]
        return [self.entry] if self.entry else []

    # ---------------- 抓取范围 ----------------
    @staticmethod
    def _compile_patterns(text: str) -> list[re.Pattern[str]]:
        out: list[re.Pattern[str]] = []
        for line in re.split(r"[\r\n;]+", text or ""):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(re.compile(line, re.I))
            except re.error:
                continue
        return out

    def _in_scope(self, url: str) -> bool:
        if self._exclude and any(p.search(url) for p in self._exclude):
            return False
        if self._include and not any(p.search(url) for p in self._include):
            return False
        return True

    # ---------------- 渲染 ----------------
    def _ensure_renderer(self) -> Any:
        if self._renderer is not None or self._render_error:
            return self._renderer
        try:
            from .renderer import Renderer

            self._renderer = Renderer(wait_ms=self.options.render_wait_ms,
                                      timeout_ms=max(10, self.options.timeout) * 1000,
                                      screenshot_dir=self._shots_dir)
            self._renderer.start()
        except Exception as exc:
            self._render_error = f"渲染不可用：{exc}"
            self._renderer = None
        return self._renderer


    # ---------------- robots ----------------
    def _site_robots(self) -> dict:
        """整站 robots.txt 规则，一次抓取只拉一次；拿不到就返回空 dict。"""
        if self._robots_parsed is not None:
            return self._robots_parsed
        self._robots_parsed = {}
        if not getattr(self.options, "check_resource_robots", True):
            return self._robots_parsed
        try:
            status, text, _ = robots_mod.fetch(self.seed,
                                               timeout=min(self.options.timeout, 10))
            if status == 200 and text:
                self._robots_parsed = robots_mod.parse(text)
        except Exception:
            pass
        return self._robots_parsed

    def _load_robots(self) -> None:
        if not self.options.respect_robots:
            return
        parts = urlsplit(self.seed)
        probe = f"{parts.scheme}://{parts.netloc}/robots.txt"
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(probe)
        try:
            res = fetch(probe, self.options)
            if res.status == 200 and res.body:
                rp.parse(decode_body(res.body, res.charset).splitlines())
            else:
                rp.parse([])
        except Exception:
            rp.parse([])
        self.robots = rp

    def _allowed(self, url: str) -> bool:
        if not self.robots:
            return True
        try:
            return self.robots.can_fetch(self.options.user_agent, url)
        except Exception:
            return True

    # ---------------- 单页 ----------------
    def _worker(self, url: str, depth: int) -> tuple[dict[str, Any], list[dict[str, Any]],
                                                    list[tuple[str, str]], list[tuple[str, str]],
                                                    list[tuple[str, str]], str]:
        key = urls.key(url)
        if not self._allowed(url):
            row = _empty_row(url, key, depth)
            row["error"] = "robots.txt 禁止抓取"
            row["indexable"] = 0
            return row, [], [], [], [], ""
        if self.options.delay > 0:
            threading.Event().wait(min(self.options.delay, 10))
        res: FetchResult = fetch(url, self.options)
        rendered = 0
        html_text = ""
        raw_html = ""
        js_errors = 0
        js_text = ""
        js_result = ""
        if res.status == 200 and res.is_html and res.body:
            html_text = decode_body(res.body, res.charset)
            raw_html = html_text
            if self.options.render:
                renderer = self._ensure_renderer()
                if renderer is not None:
                    shot = hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()[:12]
                    got = renderer.render(url, shot_name=shot if self.options.render_shots else "",
                                          script=self.options.custom_js,
                                          axe=self.options.render_axe)
                    if got.html:
                        html_text = got.html
                        rendered = 1
                        res.body = html_text.encode("utf-8", "ignore")
                        res.charset = "utf-8"
                    js_errors = got.js_errors
                    js_text = got.error_text
                    if got.js_result:
                        js_result = got.js_result
                    if got.error and not self._render_error:
                        self._render_error = got.error
                elif self._render_error:
                    res.error = (res.error + " " + self._render_error).strip()
        row = self._row_from(url, key, depth, res)
        row["rendered"] = rendered
        if rendered and raw_html and html_text:
            try:
                row.update(render_diff(parse_html(raw_html, res.final_url or url),
                                      parse_html(html_text, res.final_url or url)))
            except Exception:
                pass
        row["js_errors"] = js_errors
        row["js_error_text"] = js_text
        if rendered and self.options.render_axe and got is not None:
            row["axe_violations"] = got.axe_violations
            row["axe_impact"] = got.axe_impact
            row["axe_rules"] = got.axe_rules
        extracts: list[tuple[str, str]] = []
        hreflang: list[tuple[str, str]] = []
        resources: list[tuple[str, str]] = []
        full_text = ""
        if row["status"] == 200 and html_text:
            try:
                page = parse_html(html_text, res.final_url or url)
            except Exception:
                page = None
            if page is not None:
                full_text = page.text or ""
                hreflang = page.hreflang
                resources = ([("js", s) for s in page.scripts[:40]]
                             + [("css", s) for s in page.styles[:40]]
                             + [("img", i.src) for i in page.images[:60]])
            if self.extractor:
                try:
                    extracts = self.extractor.run(html_text, url)
                except Exception:
                    extracts = []
            if js_result:
                extracts.append(("自定义JS", js_result))
        links, externals = (self._links_from(url, res)
                            if row["status"] == 200 and res.is_html else ([], []))
        return row, links, externals, extracts, hreflang, resources, full_text

    def _probe_assets(self, page, base_url: str = "") -> tuple[int, int, int]:
        """探测页面上 JS/CSS 的体积（每页最多 12 个）：返回 (超过 2MB 的数量, 最大 KB, 合计 KB)。"""
        cache = getattr(self, "_asset_cache", None)
        if cache is None:
            cache = self._asset_cache = {}
        key = base_url
        if key in cache:
            return cache[key]
        items = [("js", s) for s in getattr(page, "scripts", [])[:8]] \
            + [("css", s) for s in getattr(page, "styles", [])[:4]]
        seen: set[str] = set()
        big = total = 0
        max_kb = 0
        for _kind, src in items:
            if not src or src.startswith(("data:", "javascript:")):
                continue
            full = urls.normalize(urljoin(base_url, src)) if base_url else src
            if full in seen:
                continue
            seen.add(full)
            size = image_size(full, self.options)
            if size <= 0:
                continue
            kb = size // 1024
            total += kb
            max_kb = max(max_kb, kb)
            if size > 2 * 1024 * 1024:
                big += 1
        out = (big, max_kb, total)
        cache[key] = out
        return out

    def _probe_images(self, page, base_url: str = "") -> tuple[int, int]:
        """统计超过 image_max_kb 的图片数量与最大体积（KB）。默认关闭，每页最多探 25 张。"""
        key = id(page)
        cache = getattr(self, "_img_cache", None)
        if cache is None:
            cache = self._img_cache = {}
        if key in cache:
            return cache[key]
        limit = int(getattr(self.options, "image_max_kb", 100) or 100) * 1024
        big = 0
        max_kb = 0
        seen: set[str] = set()
        for img in list(getattr(page, "images", []))[:25]:
            src = getattr(img, "src", "") or ""
            if not src:
                continue
            full = urls.normalize(urljoin(base_url, src)) if base_url else src
            if full in seen or full.startswith(("data:", "javascript:")):
                continue
            seen.add(full)
            size = image_size(full, self.options)
            if size <= 0:
                continue
            max_kb = max(max_kb, size // 1024)
            if size > limit:
                big += 1
        out = (big, max_kb)
        cache[key] = out
        return out

    def _row_from(self, url: str, key: str, depth: int, res: FetchResult) -> dict[str, Any]:
        row = _empty_row(url, key, depth)
        row.update({
            "status": res.status,
            "final_url": urls.normalize(res.final_url) if res.final_url else url,
            "content_type": (res.content_type or "").split(";")[0].strip()[:80],
            "size": len(res.body),
            "ms": res.elapsed_ms,
            "error": res.error,
            "is_https": 1 if url.startswith("https://") else 0,
            "throttled": int(res.throttled or 0),
            "ctype_mismatch": ctype_mismatch(res.content_type, res.body),
            "cdn": cdn.detect({k.lower(): (v or "") for k, v in (res.headers or {}).items()}),
            "redirect_hops": len(res.redirects or []),
        })
        ctype = (res.content_type or "").lower()
        if res.status == 200 and "pdf" in ctype and res.body:
            info = parse_pdf(res.body)
            title = (info.get("title") or "").strip() or url.rstrip("/").rsplit("/", 1)[-1]
            row.update({
                "title": title[:300], "title_len": len(title),
                "words": int(info.get("words") or 0),
                "pdf_pages": int(info.get("pages") or 0),
            })
            return row
        if res.status != 200 or not res.is_html or not res.body:
            if res.status >= 400 or res.status == 0:
                row["indexable"] = 0
            return row
        try:
            html_text = decode_body(res.body, res.charset)
            page = parse_html(html_text, res.final_url or url)
        except Exception as exc:
            row["error"] = f"解析失败：{exc}"
            return row
        title = page.title
        desc = page.meta_description
        robots = page.meta_robots
        xrobots = ""
        for _k, _v in (res.headers or {}).items():
            if _k.lower() == "x-robots-tag":
                xrobots = _v or ""
        indexable = not ("noindex" in robots.lower()
                         or "noindex" in xrobots.lower() or res.status != 200)
        canon = urls.normalize(page.canonical) if page.canonical else ""
        images = len(page.images)
        noalt = sum(1 for i in page.images if i.alt is None or not i.alt.strip())
        mixed = 0
        if url.startswith("https://"):
            mixed = 1 if any(i.src.startswith("http://") for i in page.images) else 0
        with self._lock:
            for tag, cnt in page.tag_counts.items():
                self._tags[tag] += cnt
                self._tag_pages[tag] += 1
            for cls in page.classes:
                self._classes[cls] += 1
                self._class_pages[cls] += 1
            for pid in page.ids:
                self._ids[pid] += 1
                self._id_pages[pid] += 1
        analysis = analyze(page.text) if page.word_count >= 30 else {}
        structured = sd_analyze(html_text, res.final_url or url)
        dup = ""
        if page.text and page.word_count >= 50:
            dup = hashlib.sha1(page.text[:4000].encode("utf-8", "ignore")).hexdigest()
        hdrs = {k.lower(): (v or "") for k, v in (res.headers or {}).items()}
        og = {k: v for k, v in page.metas.items() if k.startswith("og:")}
        tw = {k: v for k, v in page.metas.items() if k.startswith("twitter:")}
        og_need = ("og:title", "og:description", "og:image")
        tw_need = ("twitter:card", "twitter:title", "twitter:description")
        _probe = (self._probe_images(page, res.final_url or url)
                  if getattr(self.options, "probe_images", False) else (0, 0))
        _blocked: list[str] = []
        if getattr(self.options, "check_resource_robots", True):
            _blocked = blocked_resources(
                list(page.scripts) + list(page.styles) + [i.src for i in page.images],
                res.final_url or url, self._site_robots())
        _assets = (self._probe_assets(page, res.final_url or url)
                   if getattr(self.options, "probe_images", False) else (0, 0, 0))
        row.update({
            "title_count": int(page.title_count or 0),
            "sec_hsts": 1 if hdrs.get("strict-transport-security") else 0,
            "sec_csp": 1 if hdrs.get("content-security-policy") else 0,
            "sec_xfo": 1 if hdrs.get("x-frame-options") else 0,
            "sec_xcto": 1 if hdrs.get("x-content-type-options") else 0,
            "sec_referrer": 1 if hdrs.get("referrer-policy") else 0,
            "og_url": (og.get("og:url") or "").strip()[:500],
            "tw_image": (urls.normalize(urljoin(res.final_url or url, tw["twitter:image"]))
                         if tw.get("twitter:image") else ""),
            "og_title": (og.get("og:title") or "")[:300],
            "tw_title": (tw.get("twitter:title") or "")[:300],
            "tw_description": (tw.get("twitter:description") or "")[:500],
            "og_description": (og.get("og:description") or "")[:500],
            "og_missing": 1 if not og else 0,
            "og_incomplete": 1 if og and any(not og.get(k) for k in og_need) else 0,
            "tw_missing": 1 if not tw else 0,
            "tw_incomplete": 1 if tw and any(not tw.get(k) for k in tw_need) else 0,
            "lorem": 1 if "lorem ipsum" in (page.text or "").lower() else 0,
            "has_head": 1 if page.has_head else 0,
            "has_body": 1 if page.has_body else 0,
            "doctype_ok": 1 if page.doctype_ok else 0,
            "has_charset": 1 if page.has_charset else 0,
            "title_outside_head": 0 if page.title_in_head else 1,
            "canonical_outside_head": 1 if page.canonical_raw and not page.canonical_in_head else 0,
            "canonical_relative": 1 if page.canonical_raw and not page.canonical_raw.lower().startswith(("http://", "https://", "//")) else 0,
            "canonical_fragment": 1 if "#" in page.canonical_raw else 0,
            "title": title[:500], "title_len": len(title),
            "meta_desc": desc[:1000], "meta_desc_len": len(desc),
            "meta_keywords": (page.metas.get("keywords") or "").strip()[:500],
            "kw_count": len([k for k in _split_keywords(page.metas.get("keywords") or "")]),
            "h1": (page.h1[0] if page.h1 else "")[:300],
            "h1_count": len(page.h1), "h2_count": len(page.h2),
            "canonical": canon,
            "canonical_self": 1 if canon and urls.key(canon) == key else 0,
            "robots": robots[:200], "indexable": 1 if indexable else 0,
            "words": page.word_count, "images": images, "img_noalt": noalt,
            "jsonld": len([j for j in page.jsonld if j.strip()]),
            "hreflang": len(page.hreflang), "lang": page.lang[:40],
            "mixed": mixed, "dup_key": dup,
            "canonical_count": len(page.canonicals),            "is_amp": 1 if page.amp else 0,
            "amp_link": (page.amphtml[0] if page.amphtml else "")[:300],
            "next_prev": ",".join(k for k, v in (("next", page.next_url), ("prev", page.prev_url)) if v),
            "og_outside_head": 1 if page.og_outside_head else 0,
            "og_image": urls.normalize(urljoin(res.final_url or url, page.metas["og:image"])) if page.metas.get("og:image") else "",
            "og_image_relative": 1 if page.metas.get("og:image") and not page.metas["og:image"].lower().startswith(("http://", "https://", "//")) else 0,
            "desc_count": int(page.desc_count),
            "desc_outside_head": 1 if page.desc_outside_head else 0,
            "head_tag_count": int(page.head_count),
            "body_tag_count": int(page.body_count),
            "body_before_html": 1 if page.body_before_html else 0,
            "canonical_bad_attrs": int(page.canonical_bad_attrs),
            "canonical_distinct": len({urls.normalize(c) for c in page.canonicals if c}),
            "og_dup": sum(1 for k in ("og:url", "og:title", "og:description", "og:image")
                          if page.meta_counts.get(k, 0) > 1),
            "tw_dup": sum(1 for k in ("twitter:card", "twitter:site", "twitter:creator",
                                      "twitter:title", "twitter:description", "twitter:image")
                          if page.meta_counts.get(k, 0) > 1),
            "tw_property": int(page.tw_property),
            "tw_outside_head": 1 if page.tw_outside_head else 0,
            "tw_image_relative": 1 if page.metas.get("twitter:image")
            and not page.metas["twitter:image"].lower().startswith(("http://", "https://", "//")) else 0,
            "proto_rel": int(page.proto_rel),
            "frag_meta": 1 if page.frag_meta else 0,
            "old_ajax": int(page.old_ajax),
            "xrobots": (hdrs.get("x-robots-tag") or "")[:200],
            "is_amp": 1 if page.amp else 0,
            "amp_boilerplate": 1 if page.amp_boilerplate else 0,
            "amp_script": 1 if page.amp_script else 0,
            "amp_custom": 1 if page.amp_custom else 0,
            "amp_img_no_dim": page.amp_img_no_dim,
            "amp_inline_style": page.amp_inline_style,
            "amp_on_handler": page.amp_on_handler,
            "amp_bad_script": page.amp_bad_script,
            "amp_link": (urls.normalize(page.amphtml[0]) if page.amphtml else ""),
            "res_blocked": len(_blocked),
            "res_blocked_sample": "、".join(_blocked[:3])[:300],
            "res_big": int(_assets[0]),
            "res_max_kb": int(_assets[1]),
            "assets_kb": int(_assets[2]),
            "js_links": int(page.js_links or 0),
            "unsafe_blank": int(page.unsafe_blank or 0),
            "ids": ",".join(page.ids)[:4000],
            "h1_img_alt": int(page.h1_img_alt or 0),
            "dup_h1": int(page.dup_h1 or 0),
            "dup_h2": int(page.dup_h2 or 0),
            "h1_first": 1 if page.h1_first else 0,
            "head_first": 1 if page.head_first else 0,
            "hreflang_outside": int(page.hreflang_outside or 0),
            "forms_insecure": int(page.forms_insecure or 0),
            "head_invalid": int(page.head_invalid or 0),
            "head_invalid_tags": (page.head_invalid_tags or "")[:200],
            "title_px": textpixels.measure(page.title, 20),
            "desc_px": textpixels.measure(page.meta_description, 14),
            "img_no_dim": int(page.img_no_dim or 0),
            "h1_len": max((len(x) for x in page.h1), default=0),
            "h2_len": max((len(x) for x in page.h2), default=0),
            "alt_max": int(page.alt_max or 0),
            "head_text": (page.head_text or "")[:2000],
            "img_big": int(_probe[0]), "img_big_kb": int(_probe[1]),
            "h_jump": 1 if any(page.headings[i] - page.headings[i - 1] > 1
                               for i in range(1, len(page.headings))) else 0,
            "js_text": 1 if page.js_in_text else 0,
            "unavail_after": 1 if page.unavailable_after else 0,
            "next_url": urls.normalize(page.next_url) if page.next_url else "",
            "prev_url": urls.normalize(page.prev_url) if page.prev_url else "",
            "next_count": int(page.next_count or 0),
            "prev_count": int(page.prev_count or 0),
            "js_files": len(page.scripts),
            "css_files": len(page.styles),
            "viewport": page.viewport[:200], "forms": page.forms,
            "inputs_unlabeled": page.inputs_unlabeled, "iframes": page.iframes,
            "iframe_no_title": page.iframe_no_title, "buttons_empty": page.buttons_empty,
            "minhash": fingerprint(page.text) if page.word_count >= 80 else b"",
            "det_lang": str(analysis.get("lang") or "")[:20],
            "readability": float(analysis.get("readability") or 0),
            "grade": float(analysis.get("grade") or 0),
            "misspellings": int(analysis.get("misspellings") or 0),
            "misspell_words": str(analysis.get("misspell_words") or "")[:200],
            "sd_types": ",".join(structured["types"])[:300],
            "sd_errors": len(structured["errors"]),
            "sd_error_text": "；".join(structured["errors"])[:500],
        })
        return row

    def _links_from(self, url: str, res: FetchResult) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """返回 (内链, 外链)。外链不过 nofollow 过滤，单独入库给外链页签看。"""
        try:
            page = parse_html(decode_body(res.body, res.charset), res.final_url or url)
        except Exception:
            return [], []
        out: list[dict[str, Any]] = []
        ext: list[dict[str, Any]] = []
        # rel=next/prev 属于分页链接，SF 也会顺着抓，这里补成隐式内链
        extra = []
        if page.next_url:
            extra.append(Link(href=page.next_url, text="[next]", rel="next", pos="head"))
        if page.prev_url:
            extra.append(Link(href=page.prev_url, text="[prev]", rel="prev", pos="head"))
        for link in page.links + extra:
            absolute = urls.normalize(link.href)
            if not absolute:
                continue
            internal = urls.is_internal(absolute, self.root_host, self.options.include_subdomains)
            if not internal:
                ext.append({
                    "dst_url": absolute, "anchor": link.text,
                    "nofollow": link.nofollow, "rel": link.rel, "pos": link.pos,
                })
                continue
            if link.nofollow and not self.options.follow_nofollow:
                continue
            out.append({
                "dst_key": urls.key(absolute), "anchor": link.text,
                "nofollow": link.nofollow, "internal": True, "pos": link.pos,
                "frag": link.href.split("#", 1)[1] if "#" in link.href else "",
            })
        return out, ext

    # ---------------- 主循环 ----------------
    def run(self) -> dict[str, Any]:
        if not self.seeds:
            raise ValueError("起始网址无效：请填写站点地址，或提供有效的网址列表 / Sitemap")
        options = self.options
        if options.render:                      # 渲染走单线程，避免多实例抢浏览器
            options.workers = 1
        self._load_robots()
        login_note = ""
        if options.auth_mode == "form" and options.login_url:
            cookie, err = auth_mod.form_login(options)
            if cookie:
                options.cookie = (options.cookie + "; " + cookie).strip("; ") if options.cookie else cookie
            login_note = err or "表单登录成功，Cookie 已注入"
            self.on_event({"type": "log", "level": "warn" if err else "info",
                           "text": login_note})
        store = self.store
        if options.render_shots:
            self._shots_dir = self.store.path.parent / "audits" / "shots" / (
                f"{self.root_host}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
        meta = asdict(options)
        queue: deque[tuple[str, int]] = deque()
        crawled = 0
        if self.resume and store.has_run(self.resume):
            run_id = self.resume
            resumed = True
            store.resume_run(run_id)
            existing = {r[0] for r in store.conn.execute(
                "SELECT key FROM audit_pages WHERE run_id=?", (run_id,))}
            queue = deque(store.queue_rows(run_id))
            self._seen = set(existing) | {urls.key(u) for u, _ in queue}
            crawled = len(existing)
            self.on_event({"type": "start", "run_id": run_id, "site": self.seed,
                           "seeds": len(queue), "render": bool(options.render), "resume": True})
        else:
            run_id = store.create_run(self.seed, meta)
            for seed in self.seeds[: options.max_urls]:
                key = urls.key(seed)
                if key in self._seen:
                    continue
                self._seen.add(key)
                queue.append((seed, 0))
            store.add_queue(run_id, list(queue))
            if (self.options.source or "").lower() == "sitemap":
                store.add_sitemap(run_id, getattr(self, "sitemap_urls", self.seeds), self.options.source_path or "")
                for fsrc, fsize, fcount in getattr(self, "sitemap_files", []):
                    store.conn.execute(
                        "INSERT INTO audit_sitemap_file (run_id, src, size, urls) VALUES (?,?,?,?)",
                        (run_id, fsrc, fsize, fcount))
            self.on_event({"type": "start", "run_id": run_id, "site": self.seed,
                           "seeds": len(self.seeds), "render": bool(options.render)})

        failed = 0
        in_flight: dict[Future, str] = {}
        stopped = False
        resumed = False
        docs: list[tuple[str, str, str]] = []      # 全文检索索引的原始素材

        with ThreadPoolExecutor(max_workers=max(1, options.workers)) as pool:
            while (queue or in_flight) and not stopped:
                if self.should_stop():
                    stopped = True
                    break
                while queue and len(in_flight) < options.workers * 2 and crawled + len(in_flight) < options.max_urls:
                    url, depth = queue.popleft()
                    in_flight[pool.submit(self._worker, url, depth)] = url
                if not in_flight:
                    break
                done, _ = wait(list(in_flight), timeout=1.0, return_when=FIRST_COMPLETED)
                for fut in done:
                    url = in_flight.pop(fut, "")
                    try:
                        row, links, externals, extracts, hreflang, resources, full_text = fut.result()
                    except Exception as exc:
                        row = _empty_row(url, urls.key(url), 0)
                        row["error"] = f"{type(exc).__name__}：{exc}"
                        links, externals, extracts, hreflang, resources = [], [], [], [], []
                        full_text = ""
                    crawled += 1
                    if row["status"] != 200:
                        failed += 1
                    store.add_page(run_id, row)
                    if full_text:
                        docs.append((row["url"], row["title"], full_text))
                    store.drop_queue(run_id, [row["url"]])
                    if extracts:
                        store.add_extract(run_id, row["url"], extracts)
                    if hreflang:
                        store.add_hreflang(run_id, row["key"], hreflang)
                    if resources:
                        store.add_resources(run_id, row["key"], resources)
                    if externals:
                        store.add_external(run_id, row["key"], externals)
                    if links:
                        store.add_links(run_id, row["key"], links)
                        store.add_fragments(run_id, row["key"], links)
                        depth = int(row["depth"]) + 1
                        if depth <= options.max_depth:
                            fresh: list[tuple[str, int]] = []
                            with self._lock:
                                for link in links:
                                    if link["dst_key"] in self._seen:
                                        continue
                                    if crawled + len(queue) >= options.max_urls:
                                        break
                                    if not self._in_scope(link["dst_key"]):
                                        continue
                                    self._seen.add(link["dst_key"])
                                    queue.append((link["dst_key"], depth))
                                    fresh.append((link["dst_key"], depth))
                            store.add_queue(run_id, fresh)
                    store.flush()
                    self.on_event({
                        "type": "page", "run_id": run_id, "url": row["url"],
                        "status": row["status"], "depth": row["depth"],
                        "crawled": crawled, "queued": len(queue),
                        "inflight": len(in_flight),
                        "title": row["title"], "error": row["error"],
                    })
            if self._renderer is not None:      # 在同一线程里关掉 Playwright
                try:
                    pool.submit(self._renderer.close).result(timeout=20)
                except Exception:
                    pass
                self._renderer = None
        if queue:                            # 受 max_urls 截断，仍有待抓 URL → 可续抓
            stopped = True
        store.set_inlinks(run_id)
        store.flush(force=True)
        try:
            self._probe_og_images(run_id, store)
        except Exception:
            pass
        try:
            indexed = fulltext.index_docs(store.conn, run_id, docs, reset=not resumed)
        except Exception:
            indexed = 0
        try:
            self._write_html_stats(run_id, store)
        except Exception:
            pass
        stats = store.stats(run_id)
        stats["indexed"] = indexed
        stats["rendered"] = int(store.conn.execute(
            "SELECT COUNT(*) FROM audit_pages WHERE run_id=? AND rendered=1", (run_id,)).fetchone()[0])
        stats["extract_rules"] = len(self.extractor.rules)
        stats["throttled"] = int(store.conn.execute(
            "SELECT COUNT(*) FROM audit_pages WHERE run_id=? AND throttled>0", (run_id,)).fetchone()[0])
        store.finish_run(run_id, "stopped" if stopped else "done", stats)
        result = {"run_id": run_id, "site": self.seed, "stopped": stopped,
                  "failed": failed, "render_error": self._render_error,
                  "shots_dir": str(self._shots_dir or ""), **stats}
        self.on_event({"type": "done", **result})
        return result


    def _write_html_stats(self, run_id: int, store: AuditStore) -> None:
        rows: list[tuple[str, str, int, int]] = []
        for kind, counter, totals in (("tag", self._tags, self._tag_pages),
                                      ("class", self._classes, self._class_pages)):
            for name, count in counter.most_common(400):
                rows.append((kind, name, totals.get(name, 0), count))
        for name, count in self._ids.most_common(400):
            rows.append(("id", name, self._id_pages.get(name, 0), count))
        store.add_html_stats(run_id, rows)

    def _probe_og_images(self, run_id: int, store: AuditStore, limit: int = 200) -> None:
        rows = store.conn.execute(
            "SELECT DISTINCT og_image FROM audit_pages WHERE run_id=? AND og_image<>'' LIMIT ?",
            (run_id, limit)).fetchall()
        for (img,) in rows:
            info = og_probe(img, self.options.proxy, self.options.insecure)
            store.conn.execute(
                "UPDATE audit_pages SET og_image_status=?, og_image_size=?, og_image_w=?, "
                "og_image_h=?, og_image_type=? WHERE run_id=? AND og_image=?",
                (info["status"], info["size"], info["width"], info["height"],
                 info.get("type", ""), run_id, img))
        tw_rows = store.conn.execute(
            "SELECT DISTINCT tw_image FROM audit_pages WHERE run_id=? AND tw_image<>'' LIMIT ?",
            (run_id, limit)).fetchall()
        for (img,) in tw_rows:
            info = og_probe(img, self.options.proxy, self.options.insecure)
            store.conn.execute(
                "UPDATE audit_pages SET tw_image_status=?, tw_image_size=?, tw_image_w=?, "
                "tw_image_h=?, tw_image_type=? WHERE run_id=? AND tw_image=?",
                (info["status"], info["size"], info["width"], info["height"],
                 info.get("type", ""), run_id, img))
        store.flush(force=True)

def blocked_resources(resources, base_url: str, parsed: dict,
                      ua: str = "*", limit: int = 200) -> list[str]:
    """返回被 robots.txt 挡住的资源路径（图片 / JS / CSS），去重后最多 limit 条。"""
    groups = (parsed or {}).get("groups") or []
    if not groups:
        return []
    out: list[str] = []
    for src in list(resources)[:limit]:
        if not src or src.startswith(("data:", "javascript:", "#")):
            continue
        full = urls.normalize(urljoin(base_url, src))
        parts = urlsplit(full)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        if not robots_mod.decide(path, groups, ua)["allowed"]:
            out.append(path)
    return out


def crawl(site: str, options: CrawlOptions | None = None, store: AuditStore | None = None,
          on_event: Event | None = None, should_stop: Callable[[], bool] | None = None,
          resume_run: int = 0) -> dict[str, Any]:
    options = options or CrawlOptions()
    own = store is None
    store = store or AuditStore()
    try:
        return _Crawler(site, options, store, on_event, should_stop,
                        resume_run=resume_run).run()
    finally:
        if own:
            store.close()


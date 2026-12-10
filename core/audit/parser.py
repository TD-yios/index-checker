"""容错 HTML 解析：只取 SEO 审计需要的字段，不依赖第三方库。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin

_HEAD_OK = {
    "head", "html", "title", "meta", "link", "style", "script",
    "base", "noscript", "template",
}

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-]*")
_SPACE = re.compile(r"\s+")
_CHARSET = re.compile(rb"charset=[\"']?([\w\-]+)", re.I)
_META_CHARSET = re.compile(rb"<meta[^>]+charset=[\"']?([\w\-]+)", re.I)


@dataclass
class Link:
    href: str
    text: str = ""
    rel: str = ""
    pos: str = ""
    target: str = ""          # nav / header / footer / main / aside / body

    @property
    def nofollow(self) -> bool:
        return "nofollow" in self.rel.split()


@dataclass
class Image:
    src: str
    alt: str | None = None
    loading: str = ""
    width: str = ""
    height: str = ""


@dataclass
class Page:
    title: str = ""
    title_count: int = 0
    metas: dict[str, str] = field(default_factory=dict)
    h1: list[str] = field(default_factory=list)
    h2: list[str] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    styles: list[str] = field(default_factory=list)
    canonical: str = ""
    canonicals: list[str] = field(default_factory=list)
    hreflang: list[tuple[str, str]] = field(default_factory=list)
    base_href: str = ""
    jsonld: list[str] = field(default_factory=list)
    text: str = ""
    lang: str = ""
    amp: bool = False
    amphtml: list[str] = field(default_factory=list)
    next_url: str = ""
    prev_url: str = ""
    next_count: int = 0
    prev_count: int = 0
    viewport: str = ""
    forms: int = 0
    inputs_unlabeled: int = 0
    iframes: int = 0
    iframe_no_title: int = 0
    buttons_empty: int = 0
    og_outside_head: bool = False
    js_links: int = 0
    unsafe_blank: int = 0
    ids: list[str] = field(default_factory=list)
    h1_img_alt: int = 0
    js_in_text: bool = False
    unavailable_after: bool = False
    tag_counts: dict[str, int] = field(default_factory=dict)
    headings: list[int] = field(default_factory=list)
    img_no_dim: int = 0
    alt_max: int = 0
    head_text: str = ""
    dup_h1: int = 0
    dup_h2: int = 0
    h1_first: bool = True
    head_first: bool = True
    hreflang_outside: int = 0
    forms_insecure: int = 0
    head_invalid: int = 0
    head_invalid_tags: str = ""
    classes: list[str] = field(default_factory=list)
    has_head: bool = False
    has_body: bool = False
    has_charset: bool = False
    doctype_ok: bool = False
    title_in_head: bool = True
    canonical_in_head: bool = True
    canonical_raw: str = ""
    canonical_relative: bool = False
    canonical_fragment: bool = False
    desc_count: int = 0
    desc_outside_head: bool = False
    head_count: int = 0
    body_count: int = 0
    body_before_html: bool = False
    canonical_bad_attrs: int = 0
    meta_counts: dict[str, int] = field(default_factory=dict)
    tw_property: int = 0
    tw_outside_head: int = 0
    proto_rel: int = 0
    frag_meta: bool = False
    old_ajax: int = 0
    amp_boilerplate: bool = False
    amp_script: bool = False
    amp_custom: bool = False
    amp_img_no_dim: int = 0
    amp_inline_style: int = 0
    amp_on_handler: int = 0
    amp_bad_script: int = 0
    amp_link: str = ""

    @property
    def word_count(self) -> int:
        cjk = len(_CJK.findall(self.text))
        words = len(_WORD.findall(_CJK.sub(" ", self.text)))
        return cjk + words

    @property
    def meta_description(self) -> str:
        return self.metas.get("description", "")

    @property
    def meta_robots(self) -> str:
        return self.metas.get("robots", "")

    @property
    def robots_unavailable_after(self) -> bool:
        return "unavailable_after" in self.meta_robots.lower()

    @property
    def og_title(self) -> str:
        return self.metas.get("og:title", "")

    @property
    def twitter_card(self) -> str:
        return self.metas.get("twitter:card", "")


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = Page()
        self._stack: list[str] = []
        self._chunk: list[str] = []
        self._title: list[str] = []
        self._h1: list[str] = []
        self._h2: list[str] = []
        self._heads: list[str] = []
        self._anchor: list[str] | None = None
        self._button: list[str] | None = None
        self._anchor_href = ""
        self._anchor_rel = ""
        self._anchor_target = ""
        self._jsonld: list[str] | None = None
        self._text: list[str] = []
        self._skip = 0
        self._seen_heading = False
        self._head_seen = False
        self._html_seen = False

    # ---- 标签处理 ----
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "head":
            self._head_seen = True
            self.page.head_count += 1
        elif tag == "body":
            self.page.body_count += 1
            self.page.has_body = True
            if not self._html_seen:
                self.page.body_before_html = True
            if not self._head_seen:
                self.page.head_first = False
        elif tag == "html":
            self._html_seen = True
        elif "head" in self._stack and tag not in _HEAD_OK:
            self.page.head_invalid += 1
            if tag not in self.page.head_invalid_tags.split(","):
                self.page.head_invalid_tags = (
                    (self.page.head_invalid_tags + "," + tag).strip(","))[:200]
        elif tag != "html" and not self._head_seen:
            self.page.head_first = False
        if tag in ("script", "style", "noscript", "template"):
            if tag == "script" and "ld+json" in a.get("type", "").lower():
                self._jsonld = []
            else:
                self._skip += 1
        if tag == "html":
            self.page.lang = a.get("lang", "")
            self.page.amp = ("amp" in a) or ("⚡" in a) or ("amp4ads" in a)
        if a.get("style"):
            self.page.amp_inline_style += 1
        if any(k.lower().startswith("on") for k in a):
            self.page.amp_on_handler += 1
        if tag == "style" and a.get("amp-boilerplate") is not None:
            self.page.amp_boilerplate = True
        if tag == "style" and a.get("amp-custom") is not None:
            self.page.amp_custom = True
        if tag == "script":
            src = (a.get("src") or "").strip().lower()
            if src.endswith("cdn.ampproject.org/v0.js"):
                self.page.amp_script = True
            elif not src and "json" not in (a.get("type") or "").lower():
                self.page.amp_bad_script += 1
        if tag == "amp-img" and not (a.get("width") and a.get("height")):
            self.page.amp_img_no_dim += 1
        elif tag == "base":
            if not self.page.base_href:
                self.page.base_href = a.get("href", "")
        elif tag == "head":
            self.page.has_head = True
        elif tag == "body":
            self.page.has_body = True
        elif tag == "title":
            self.page.title_in_head = "head" in self._stack
            self._chunk = []
        elif tag == "meta":
            if a.get("charset"):
                self.page.has_charset = True
            name = (a.get("name") or a.get("property") or a.get("itemprop") or "").lower().strip()
            content = a.get("content", "")
            if name:
                self.page.meta_counts[name] = self.page.meta_counts.get(name, 0) + 1
                if name == "description":
                    self.page.desc_count += 1
                    if "head" not in self._stack:
                        self.page.desc_outside_head = True
                elif name == "fragment":
                    self.page.frag_meta = True
                elif name.startswith("twitter:"):
                    if a.get("property") and not a.get("name"):
                        self.page.tw_property += 1
                    if "head" not in self._stack:
                        self.page.tw_outside_head += 1
            if name.startswith("og:") and "head" not in self._stack:
                self.page.og_outside_head = True
            if name and name not in self.page.metas:
                self.page.metas[name] = content
            if name in ("charset",) or (name == "content-type" and "charset" in content.lower()):
                self.page.has_charset = True
            if name == "viewport" and not self.page.viewport:
                self.page.viewport = content
        elif tag == "form":
            self.page.forms += 1
            if (a.get("action") or "").strip().lower().startswith("http://"):
                self.page.forms_insecure += 1
        elif tag == "input":
            kind = (a.get("type") or "text").lower()
            if kind not in ("hidden", "submit", "button", "reset", "image"):
                named = any(a.get(k) for k in ("aria-label", "aria-labelledby", "title", "placeholder"))
                if not named and not a.get("id"):
                    self.page.inputs_unlabeled += 1
        elif tag == "iframe":
            self.page.iframes += 1
            if not a.get("title"):
                self.page.iframe_no_title += 1
        elif tag == "button":
            if not (a.get("aria-label") or a.get("aria-labelledby") or a.get("title")):
                self.page.buttons_empty += 1      # 结束时有文本再减
            self._button = []
        elif tag == "a" and not a.get("href"):
            pass
        elif tag == "link":
            rel = a.get("rel", "").lower()
            href = a.get("href", "")
            if "canonical" in rel and href:
                if any(k in a and a[k] for k in ("hreflang", "lang", "media")):
                    self.page.canonical_bad_attrs += 1
                if href.startswith("//"):
                    self.page.proto_rel += 1
                if not self.page.canonical_raw:
                    self.page.canonical_raw = href
                    self.page.canonical_in_head = "head" in self._stack
                self.page.canonicals.append(href)
                if not self.page.canonical:
                    self.page.canonical = href
            elif "amphtml" in rel and href:
                self.page.amphtml.append(href)
            elif "alternate" in rel and a.get("hreflang") and href:
                self.page.hreflang.append((a["hreflang"], href))
                if "head" not in self._stack:
                    self.page.hreflang_outside += 1
            elif "next" in rel.split() and href:
                self.page.next_count += 1
                if not self.page.next_url:
                    self.page.next_url = href
            elif "prev" in rel.split() and href:
                self.page.prev_count += 1
                if not self.page.prev_url:
                    self.page.prev_url = href
            elif "stylesheet" in rel and href:
                if href.startswith("//"):
                    self.page.proto_rel += 1
                self.page.styles.append(href)
        elif tag == "a":
            self._anchor_href = a.get("href", "")
            self._anchor_rel = a.get("rel", "").lower()
            self._anchor_target = (a.get("target") or "").lower()
            _href = self._anchor_href.strip().lower()
            if _href.startswith("javascript:"):
                self.page.js_links += 1
            if "#!" in self._anchor_href:
                self.page.old_ajax += 1
            if self._anchor_target == "_blank" and "noopener" not in self._anchor_rel \
                    and "noreferrer" not in self._anchor_rel:
                self.page.unsafe_blank += 1
            self._anchor = []
        elif tag == "img":
            _src = a.get("src", "") or a.get("data-src", "")
            if _src.startswith("//"):
                self.page.proto_rel += 1
            self.page.images.append(Image(
                src=a.get("src", "") or a.get("data-src", ""),
                alt=(a["alt"] if "alt" in a else None),
                loading=a.get("loading", ""),
                width=a.get("width", ""),
                height=a.get("height", ""),
            ))
        elif tag == "script" and a.get("src"):
            if a["src"].startswith("//"):
                self.page.proto_rel += 1
            self.page.scripts.append(a["src"])
        elif tag == "h1":
            self._chunk = []
        elif tag == "h2":
            self._chunk = []
        self.page.tag_counts[tag] = self.page.tag_counts.get(tag, 0) + 1
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and len(self.page.headings) < 400:
            if not self._seen_heading:
                self._seen_heading = True
                if tag != "h1":
                    self.page.h1_first = False
            self.page.headings.append(int(tag[1]))
        if tag == "img" and not (a.get("width") and a.get("height")):
            self.page.img_no_dim += 1
        if tag == "img" and a.get("alt"):
            self.page.alt_max = max(self.page.alt_max, len(a["alt"].strip()))
        for cls in (a.get("class") or "").split():
            if cls not in self.page.classes and len(self.page.classes) < 800:
                self.page.classes.append(cls)
        if a.get("id") and len(self.page.ids) < 2000:
            self.page.ids.append(a["id"])
        if tag == "img" and "h1" in self._stack and (a.get("alt") or "").strip():
            self.page.h1_img_alt += 1
        self._stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if self._stack and self._stack[-1] == tag:
            self._stack.pop()

    def _link_pos(self) -> str:
        for tag in reversed(self._stack):
            if tag in ("nav", "header", "footer", "main", "aside"):
                return tag
        return ""

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "template"):
            if tag == "script" and self._jsonld is not None:
                self.page.jsonld.append("".join(self._jsonld).strip())
                self._jsonld = None
            elif self._skip > 0:
                self._skip -= 1
        if tag == "title":
            self.page.title_count += 1
            if not self.page.title:
                self.page.title = _clean("".join(self._chunk))
        elif tag == "h1":
            text = _clean("".join(self._chunk))
            if text:
                self._h1.append(text)
                self._heads.append(text)
        elif tag == "h2":
            text = _clean("".join(self._chunk))
            if text:
                self._h2.append(text)
                self._heads.append(text)
        elif tag in ("h3", "h4", "h5", "h6"):
            text = _clean("".join(self._chunk))
            if text and len(self._heads) < 40:
                self._heads.append(text)
        elif tag == "button" and self._button is not None:
            if _clean("".join(self._button)):
                self.page.buttons_empty = max(0, self.page.buttons_empty - 1)
            self._button = None
        elif tag == "a" and self._anchor is not None:
            self.page.links.append(Link(
                href=self._anchor_href,
                text=_clean("".join(self._anchor))[:200],
                rel=self._anchor_rel,
                pos=self._link_pos(),
                target=self._anchor_target,
            ))
            self._anchor = None
        if tag in self._stack:
            for i in range(len(self._stack) - 1, -1, -1):
                if self._stack[i] == tag:
                    del self._stack[i:]
                    break

    def handle_data(self, data: str) -> None:
        if self._jsonld is not None:
            self._jsonld.append(data)
            return
        if self._skip:
            return
        if "title" in self._stack or "h1" in self._stack or "h2" in self._stack:
            self._chunk.append(data)
        if self._anchor is not None:
            self._anchor.append(data)
        if self._button is not None:
            self._button.append(data)
        self._text.append(data)

    def close(self) -> None:
        super().close()
        self.page.h1 = self._h1
        self.page.h2 = self._h2
        self.page.dup_h1 = sum(c - 1 for c in Counter(x.lower() for x in self._h1).values() if c > 1)
        self.page.dup_h2 = sum(c - 1 for c in Counter(x.lower() for x in self._h2).values() if c > 1)
        self.page.head_text = " | ".join(self._heads)[:2000]
        self.page.text = _clean(" ".join(self._text))[:20000]


def _clean(text: str) -> str:
    return _SPACE.sub(" ", text or "").strip()


def decode_body(raw: bytes, header_charset: str = "") -> str:
    """按 header → meta → utf-8 → gbk 的顺序猜编码，避免中文站乱码。"""
    candidates: list[str] = []
    if header_charset:
        candidates.append(header_charset)
    m = _CHARSET.search(raw[:4096]) or _META_CHARSET.search(raw[:4096])
    if m:
        candidates.append(m.group(1).decode("ascii", "ignore"))
    candidates += ["utf-8", "gb18030", "latin-1"]
    for enc in candidates:
        enc = (enc or "").strip().lower()
        if not enc or enc in ("none", "unknown"):
            continue
        try:
            return raw.decode(enc, errors="strict")
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_like_js(text: str) -> bool:
    low = (text or "").lower()
    return low.count("function(") >= 2 or (low.count("var ") >= 3 and "==" in low)


def parse_html(html: str, page_url: str) -> Page:
    p = _Parser()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    page = p.page
    base = urljoin(page_url, page.base_href) if page.base_href else page_url
    for link in page.links:
        link.href = _resolve(link.href, base)
    for img in page.images:
        img.src = _resolve(img.src, base)
    page.images = [i for i in page.images if i.src]
    page.links = [l for l in page.links if l.href]
    page.js_in_text = _looks_like_js(page.text)
    page.unavailable_after = "unavailable_after" in page.meta_robots.lower()
    page.doctype_ok = bool(re.match(r"^\s*<!doctype\s+html", html[:200], re.I))
    if page.canonical_raw:
        raw = page.canonical_raw.strip()
        page.canonical_relative = not raw.lower().startswith(("http://", "https://", "//"))
        page.canonical_fragment = "#" in raw
    if page.canonical:
        page.canonical = _resolve(page.canonical, base)
    page.canonicals = [_resolve(c, base) for c in page.canonicals]
    page.canonicals = [c for c in page.canonicals if c]
    page.hreflang = [(code, _resolve(href, base)) for code, href in page.hreflang]
    page.amphtml = [_resolve(h, base) for h in page.amphtml]
    page.amphtml = [h for h in page.amphtml if h]
    page.next_url = _resolve(page.next_url, base)
    page.prev_url = _resolve(page.prev_url, base)
    return page


def _resolve(href: str, base: str) -> str:
    href = (href or "").strip()
    if not href or href.startswith(("javascript:", "mailto:", "tel:", "data:")):
        return ""
    if href.startswith("#"):
        return ""
    try:
        return urljoin(base, href)
    except Exception:
        return ""


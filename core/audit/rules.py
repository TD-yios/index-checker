"""诊断规则：从抓取结果里算出可执行的问题清单。

判定标准按国内常见站点的验收口径设定，和 Screaming Frog 的默认阈值接近，
但说明文字用中文、直接写"怎么改"，方便交付给客户。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any, Iterable
from urllib.parse import urlsplit

from . import pagination as pagination_mod
from . import urls
from .content import find_near_duplicates
from .store import AuditStore

SEV_HIGH, SEV_MID, SEV_LOW = "高", "中", "低"

# 类型 -> 严重度（同一类型固定一个级别，方便界面聚合）
NON_DESCRIPTIVE_ANCHORS = (
    "click here", "click this", "find out more", "go", "here", "learn more", "more",
    "over here", "read here", "read more", "right here", "start", "this",
    # 中文站点补充
    "点击这里", "点击此处", "点这里", "了解更多", "更多", "这里", "详情",
)
NON_DESCRIPTIVE_ANCHORS_SET = set(NON_DESCRIPTIVE_ANCHORS)


def _anchor_norm(text: str) -> str:
    """SF 归一化：去首尾空白与 \" ' ! . 字符，忽略大小写。"""
    return text.strip().strip("\"'!.").strip().lower()


SOFT404_PHRASES = (
    "404 not found", "404 error", "410 not found", "can't find the page",
    "can't seem to find that page", "couldn't find that page", "couldn't find the page",
    "couldn't find what you're looking for", "error 404", "error occurred",
    "no products found", "no results found", "no search results", "page can't be found",
    "page cannot be displayed", "page couldn't be found", "page doesn't exist",
    "page no longer exists", "page not found", "page which no longer exists",
    "page you are looking for cannot be found", "page you are looking for does not exist",
    "page you are looking for doesn't exist", "page you requested can't be found",
    "page you requested couldn't be found", "page you requested does not exist",
    "page you requested was not found", "page you were looking for is not here",
    "page you're looking for cannot be found", "page you're looking for does not exist",
    "page you're looking for doesn't exist", "requested url was not found",
    "resource not found", "search returned no results", "unable to locate the requested page",
    # 中文站点补充
    "页面不存在", "页面未找到", "找不到该页面", "找不到此页面", "您访问的页面不存在",
)


KIND_LEVEL = {
    "服务器错误 (5xx)": SEV_HIGH,
    "客户端错误 (4xx)": SEV_HIGH,
    "页面无法访问": SEV_HIGH,
    "跳转链": SEV_HIGH,
    "noindex 页面被内链": SEV_HIGH,
    "标题缺失": SEV_HIGH,
    "H1 缺失": SEV_HIGH,
    "canonical 指向外部": SEV_HIGH,
    "混合内容": SEV_HIGH,
    "多个 Canonical 标签": SEV_MID,
    "Canonical 链": SEV_MID,
    "AMP 页面缺少 canonical": SEV_MID,
    "hreflang 缺少返回链接": SEV_MID,
    "hreflang 重复条目": SEV_MID,
    "hreflang 代码错误": SEV_LOW,
    "hreflang 缺自引用": SEV_LOW,
    "hreflang 只有自引用": SEV_LOW,
    "hreflang 缺 x-default": SEV_LOW,
    "hreflang 目标非 200": SEV_MID,
    "hreflang 返回页 noindex": SEV_MID,
    "hreflang 返回页非 canonical": SEV_MID,
    "hreflang 目标未链接": SEV_LOW,
    "登录状态未生效": SEV_HIGH,
    "内链指向 404": SEV_HIGH,
    "链接指向跳转页": SEV_MID,
    "canonical 指向跳转页": SEV_MID,
    "重定向链过长": SEV_LOW,
    "hreflang 确认页不一致": SEV_MID,
    "URL 不在 Sitemap": SEV_LOW,
    "Sitemap 孤岛 URL": SEV_MID,
    "Sitemap 含不可索引页": SEV_MID,
    "URL 出现在多个 Sitemap": SEV_LOW,
    "多个描述标签": SEV_MID,
    "描述在 head 外": SEV_LOW,
    "Canonical 冲突": SEV_MID,
    "Canonical 带多余属性": SEV_LOW,
    "多个 head 标签": SEV_MID,
    "多个 body 标签": SEV_MID,
    "body 在 html 之前": SEV_LOW,
    "noimageindex 指令": SEV_LOW,
    "noodp 指令": SEV_LOW,
    "notranslate 指令": SEV_LOW,
    "noydir 指令": SEV_LOW,
    "URL 含 GA 跟踪参数": SEV_LOW,
    "旧 AJAX 抓取方案": SEV_MID,
    "meta fragment 标签": SEV_LOW,
    "协议相对资源链接": SEV_LOW,
    "OG 标签重复": SEV_LOW,
    "X 卡片标签重复": SEV_LOW,
    "X 卡片用 property 声明": SEV_LOW,
    "X 卡片在 head 外": SEV_LOW,
    "X 卡片图片为相对地址": SEV_LOW,
    "OG URL 与 canonical 不一致": SEV_LOW,
    "X 卡片图片非 200": SEV_MID,
    "X 卡片图片超过 5MB": SEV_MID,
    "X 卡片图片尺寸不符": SEV_LOW,
    "碳排评级 F": SEV_LOW,
    "分页地址未出现在锚文本": SEV_LOW,
    "分页页不可索引": SEV_MID,
    "OG 图格式不支持": SEV_LOW,
    "X 卡片图片格式不支持": SEV_LOW,
    "资源文件超过 2MB": SEV_LOW,
    "资源被 robots 挡住": SEV_MID,
    "标题像素宽度过短": SEV_LOW,
    "描述像素宽度过短": SEV_LOW,
    "多个 H2 标签": SEV_LOW,
    "X 标题重复": SEV_LOW,
    "X 描述重复": SEV_LOW,
    "描述被 JS 改写": SEV_LOW,
    "AMP 缺 boilerplate": SEV_MID,
    "AMP 缺 v0.js 脚本": SEV_HIGH,
    "AMP 用了禁用 HTML": SEV_MID,
    "AMP 组件缺尺寸": SEV_LOW,
    "AMP canonical 指向 AMP": SEV_MID,
    "AMP canonical 指向不可索引页": SEV_MID,
    "非 AMP 页缺 amphtml 回链": SEV_LOW,
    "缺少 html amp 标记": SEV_MID,
    "缺少 head 标签": SEV_MID,
    "缺少 body 标签": SEV_MID,
    "doctype/html 异常": SEV_LOW,
    "缺少 meta charset": SEV_LOW,
    "缺少 meta viewport": SEV_LOW,
    "title 在 head 外": SEV_MID,
    "canonical 在 head 外": SEV_MID,
    "canonical 是相对路径": SEV_MID,
    "canonical 含锚点": SEV_LOW,
    "canonical 指向不可索引页": SEV_MID,
    "canonical 目标未被链接": SEV_LOW,
    "分页成环": SEV_HIGH,
    "分页顺序错误": SEV_MID,
    "分页状态码异常": SEV_MID,
    "分页未被链接": SEV_MID,
    "分页序列异常": SEV_MID,
    "分页缺页": SEV_MID,
    "分页 canonical 指向其他页": SEV_LOW,
    "分页参数风格不一致": SEV_LOW,
    "OG 图 404": SEV_MID,
    "OG 图相对路径": SEV_MID,
    "OG 图超 5MB": SEV_LOW,
    "OG 图尺寸不符": SEV_LOW,
    "OG 标签在 head 外": SEV_LOW,
    "OG 标题重复": SEV_LOW,
    "OG 描述重复": SEV_LOW,
    "JS 伪链接": SEV_MID,
    "跨域不安全链接": SEV_LOW,
    "AMP 状态码异常": SEV_MID,
    "AMP 页面不可索引": SEV_MID,
    "Sitemap 超体积": SEV_MID,
    "Sitemap 超 URL 数": SEV_MID,
    "锚点失效": SEV_LOW,
    "H1 里用图片 alt 顶替": SEV_LOW,
    "无法索引有效期指令": SEV_LOW,
    "正文含 JS 代码": SEV_LOW,
    "软 404 页面": SEV_HIGH,
    "表单不安全（HTTP）": SEV_MID,
    "被 Canonical 化": SEV_LOW,
    "路径重复片段": SEV_LOW,
    "标题层级跳跃": SEV_LOW,
    "图片缺宽高属性": SEV_LOW,
    "H1 过长": SEV_LOW,
    "H2 过长": SEV_LOW,
    "图片 Alt 文本过长": SEV_LOW,
    "非描述性锚文本": SEV_LOW,
    "图片体积过大": SEV_MID,
    "Canonical 缺失": SEV_LOW,
    "分页缺少 rel next/prev": SEV_LOW,
    "页面 JS 报错": SEV_LOW,
    "标题重复": SEV_MID,
    "标题过长": SEV_MID,
    "标题过短": SEV_MID,
    "描述缺失": SEV_MID,
    "描述重复": SEV_MID,
    "描述过长": SEV_MID,
    "H1 多个": SEV_MID,
    "内容重复": SEV_MID,
    "孤岛页面": SEV_MID,
    "内链深度过深": SEV_MID,
    "跳转页面 (3xx)": SEV_MID,
    "非 HTTPS": SEV_MID,
    "图片缺少 alt": SEV_MID,
    "响应过慢": SEV_MID,
    "页面体积过大": SEV_MID,
    "描述过短": SEV_LOW,
    "正文过少": SEV_LOW,
    "H2 缺失": SEV_LOW,
    "结构化数据缺失": SEV_LOW,
    "URL 含参数": SEV_LOW,
    "URL 含大写": SEV_LOW,
    "URL 过长": SEV_LOW,
    "URL 含下划线": SEV_LOW,
    "目录层级过深": SEV_LOW,
    "语言未声明": SEV_LOW,
    "内链无锚文本": SEV_LOW,
    "锚文本过度集中": SEV_LOW,
    "锚文本全是通用词": SEV_LOW,
    "外链 JS 过多": SEV_LOW,
    "外链 CSS 过多": SEV_LOW,
    "PDF 页面（无 HTML 版本）": SEV_LOW,
    "抓取被限流（429/503）": SEV_LOW,
    "移动视口缺失": SEV_MID,
    "表单控件缺少标签": SEV_MID,
    "iframe 缺少标题": SEV_LOW,
    "按钮无可读文本": SEV_LOW,
    "内容近似重复": SEV_MID,
    "拼写错误": SEV_LOW,
    "语言声明不符": SEV_LOW,
    "可读性偏低": SEV_LOW,
    "结构化数据错误": SEV_MID,
    "axe 无障碍违规": SEV_MID,
    "多个 title 标签": SEV_MID,
    "标题与 H1 相同": SEV_LOW,
    "URL 多斜杠": SEV_LOW,
    "URL 含空格": SEV_MID,
    "URL 含非 ASCII": SEV_LOW,
    "缺少 HSTS 头": SEV_LOW,
    "缺少 CSP 头": SEV_LOW,
    "缺少 X-Frame-Options": SEV_LOW,
    "缺少 X-Content-Type-Options": SEV_LOW,
    "缺少 Referrer-Policy": SEV_LOW,
    "noindex 指令": SEV_LOW,
    "nofollow 指令": SEV_LOW,
    "none 指令": SEV_LOW,
    "nosnippet 指令": SEV_LOW,
    "noarchive 指令": SEV_LOW,
    "noimageindex 指令": SEV_LOW,
    "notranslate 指令": SEV_LOW,
    "noodp 指令": SEV_LOW,
    "noydir 指令": SEV_LOW,
    "缺少 OG 标签": SEV_LOW,
    "OG 标签不完整": SEV_LOW,
    "缺少 X 卡片": SEV_LOW,
    "X 卡片不完整": SEV_LOW,
    "占位文本（Lorem Ipsum）": SEV_LOW,
    "重复 H1": SEV_LOW,
    "重复 H2": SEV_LOW,
    "H1 不是首个标题": SEV_LOW,
    "head 不是首元素": SEV_LOW,
    "hreflang 在 head 外": SEV_LOW,
    "hreflang 与 lang 不符": SEV_LOW,
    "表单 action 指向 HTTP": SEV_MID,
    "内部搜索结果页": SEV_LOW,
    "内容类型不符": SEV_MID,
    "head 内非法元素": SEV_LOW,
    "标题仅渲染后出现": SEV_LOW,
    "标题被 JS 改写": SEV_LOW,
    "描述仅渲染后出现": SEV_LOW,
    "H1 仅渲染后出现": SEV_LOW,
    "H1 被 JS 改写": SEV_LOW,
    "canonical 仅渲染后出现": SEV_LOW,
    "canonical 渲染前后不一致": SEV_MID,
    "noindex 仅原始 HTML": SEV_MID,
    "nofollow 仅原始 HTML": SEV_MID,
    "标题像素宽度过长": SEV_MID,
    "描述像素宽度过长": SEV_LOW,
}

# 站内搜索常见参数（对齐 SF internal_search 的判定思路）
SEARCH_PARAMS = {
    "q", "s", "search", "query", "keyword", "keywords", "kw", "wd", "word", "term",
    "srch", "searchterm", "search_query", "searchquery", "txt", "text", "k",
}

_UNDERSCORE = re.compile(r"_")
_PAGED = re.compile(r"(?i)([?&]page=\d+|/page/\d+|_\d+\.html?$|/p\d+$)")


def _short(text: str, limit: int = 60) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text[:limit] + ("…" if len(text) > limit else "")


GA_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "gclid", "gclsrc", "dclid", "gbraid", "wbraid", "_ga", "_gl",
}


def _struct_issues(r) -> list[tuple[str, str, str, str]]:
    """v6.28：结构层检查——标签重复/位置错误、robots 细粒度指令、社媒标签、协议相对、GA 参数。

    这一批全部来自 SF 语言包里独立成条的 issue，按本地 HTML 就能判定，不依赖任何第三方接口。
    """
    url = r["url"]
    out: list[tuple[str, str, str, str]] = []

    if int(r["desc_count"] or 0) > 1:
        out.append((url, "多个描述标签", SEV_MID, f"{int(r['desc_count'])} 个 meta description，搜索引擎只认第一个"))
    if int(r["desc_count"] or 0) and int(r["desc_outside_head"] or 0):
        out.append((url, "描述在 head 外", SEV_LOW, "meta description 出现在 body 里，可能不被识别"))
    if int(r["canonical_distinct"] or 0) > 1:
        out.append((url, "Canonical 冲突", SEV_MID,
                    f"{int(r['canonical_distinct'])} 个不同的 canonical 地址，搜索引擎会忽略这些信号"))
    if int(r["canonical_bad_attrs"] or 0):
        out.append((url, "Canonical 带多余属性", SEV_LOW,
                    f"{int(r['canonical_bad_attrs'])} 处 rel=canonical 带了 hreflang / lang / media"))
    if int(r["head_tag_count"] or 0) > 1:
        out.append((url, "多个 head 标签", SEV_MID, f"{int(r['head_tag_count'])} 个 <head>，解析结果不可预期"))
    if int(r["body_tag_count"] or 0) > 1:
        out.append((url, "多个 body 标签", SEV_MID, f"{int(r['body_tag_count'])} 个 <body>"))
    if int(r["body_before_html"] or 0):
        out.append((url, "body 在 html 之前", SEV_LOW, "<body> 出现在 <html> 开始标签之前"))

    robots = f"{r['robots'] or ''},{r['xrobots'] or ''}".lower()
    for token, label in (("noimageindex", "noimageindex 指令"),
                         ("noodp", "noodp 指令"),
                         ("notranslate", "notranslate 指令"),
                         ("noydir", "noydir 指令")):
        if token in robots:
            out.append((url, label, SEV_LOW, f"robots 里声明了 {token}，确认是刻意为之"))

    params = {p.split("=", 1)[0].strip().lower() for p in urlsplit(url).query.split("&") if p}
    ga_hit = params & GA_PARAMS
    if ga_hit:
        out.append((url, "URL 含 GA 跟踪参数", SEV_LOW,
                    "带 " + "、".join(sorted(ga_hit)[:3]) + "，建议 canonical 指向干净地址"))

    if "#!" in url or int(r["old_ajax"] or 0):
        hits = int(r["old_ajax"] or 0)
        out.append((url, "旧 AJAX 抓取方案", SEV_MID,
                    f"页面上有 {hits} 个 #! 链接" if hits
                    else "URL 含 #!，Google 2015 年已废弃该方案，内容要靠渲染才拿得到"))
    if int(r["frag_meta"] or 0):
        out.append((url, "meta fragment 标签", SEV_LOW,
                    "页面还有 <meta name=\"fragment\">，属于旧 AJAX 方案的残留"))
    if int(r["proto_rel"] or 0):
        out.append((url, "协议相对资源链接", SEV_LOW,
                    f"{int(r['proto_rel'])} 处资源用 // 开头，建议写全 https://"))

    if int(r["og_dup"] or 0):
        out.append((url, "OG 标签重复", SEV_LOW,
                    f"{int(r['og_dup'])} 个 og 标签重复声明（og:url/title/description/image）"))
    if int(r["tw_dup"] or 0):
        out.append((url, "X 卡片标签重复", SEV_LOW, f"{int(r['tw_dup'])} 个 twitter 标签重复声明"))
    if int(r["tw_property"] or 0):
        out.append((url, "X 卡片用 property 声明", SEV_LOW,
                    f"{int(r['tw_property'])} 个 twitter 标签用了 property 而不是 name"))
    if int(r["tw_outside_head"] or 0):
        out.append((url, "X 卡片在 head 外", SEV_LOW, "twitter 标签写在 body 里，抓取端可能读不到"))
    if int(r["tw_image_relative"] or 0):
        out.append((url, "X 卡片图片为相对地址", SEV_LOW, "twitter:image 用相对路径，部分平台不解析"))

    og_url = (r["og_url"] or "").strip()
    canon = (r["canonical"] or "").strip()
    if og_url and canon and urls.key(og_url) != urls.key(canon):
        out.append((url, "OG URL 与 canonical 不一致", SEV_LOW,
                    f"og:url={og_url}，canonical={canon}"))

    tw_status = int(r["tw_image_status"] or 0)
    if tw_status:
        if tw_status != 200:
            out.append((url, "X 卡片图片非 200", SEV_MID,
                        f"twitter:image 返回 {tw_status}"))
        else:
            size = int(r["tw_image_size"] or 0)
            if size > 5 * 1024 * 1024:
                out.append((url, "X 卡片图片超过 5MB", SEV_MID,
                            f"{size / 1024 / 1024:.1f} MB，抓取端可能放弃"))
            w, h = int(r["tw_image_w"] or 0), int(r["tw_image_h"] or 0)
            if w and h and (w < 1200 or h < 630 or not 1.6 <= w / h <= 2.2):
                out.append((url, "X 卡片图片尺寸不符", SEV_LOW,
                            f"{w}×{h}，官方建议 1200×630（约 1.91:1）"))
            kind = (r["tw_image_type"] or "").lower()
            if kind and kind not in ("jpeg", "png", "webp"):
                out.append((url, "X 卡片图片格式不支持", SEV_LOW,
                            f"实际是 {kind}，X 只认 JPG / PNG / WebP"))

    og_kind = (r["og_image_type"] or "").lower()
    if og_kind and og_kind not in ("jpeg", "png", "webp"):
        out.append((url, "OG 图格式不支持", SEV_LOW,
                    f"实际是 {og_kind}，Facebook / 微信只认 JPG / PNG / WebP"))

    if int(r["res_blocked"] or 0):
        out.append((url, "资源被 robots 挡住", SEV_MID,
                    f"{int(r['res_blocked'])} 个图片/JS/CSS 命中 robots.txt 的 Disallow："
                    f"{r['res_blocked_sample']}，搜索引擎渲染时取不到这些资源"))

    if int(r["res_big"] or 0):
        out.append((url, "资源文件超过 2MB", SEV_LOW,
                    f"{int(r['res_big'])} 个 JS/CSS 超过 2MB（最大 {int(r['res_max_kb'])} KB）"))
    return out


def diagnose(store: AuditStore, run_id: int) -> dict[str, Any]:
    """对一次抓取跑全部规则，返回问题统计。可重复执行（先清空旧结果）。"""
    conn = store.conn
    conn.execute("DELETE FROM audit_issues WHERE run_id=?", (run_id,))
    conn.commit()

    rows = conn.execute(
        "SELECT url, key, status, final_url, content_type, size, ms, depth, inlinks, "
        "title, title_len, meta_desc, meta_desc_len, h1, h1_count, h2_count, canonical, "
        "canonical_self, robots, indexable, words, images, img_noalt, jsonld, lang, "
        "is_https, mixed, dup_key, error, canonical_count, is_amp, amp_link, next_prev, "
        "js_errors, js_error_text, js_files, css_files, pdf_pages, throttled, viewport, forms, inputs_unlabeled, iframes, iframe_no_title, buttons_empty, minhash, det_lang, readability, grade, misspellings, misspell_words, sd_types, sd_errors, sd_error_text, axe_violations, axe_impact, axe_rules, title_count, sec_hsts, sec_csp, sec_xfo, sec_xcto, sec_referrer, og_missing, og_incomplete, tw_missing, tw_incomplete, lorem, has_head, has_body, doctype_ok, has_charset, title_outside_head, canonical_outside_head, canonical_relative, canonical_fragment, next_url, prev_url, next_count, prev_count, og_outside_head, og_image, og_image_relative, og_image_status, og_image_size, og_image_w, og_image_h, js_links, unsafe_blank, og_title, og_description, ids, h1_img_alt, js_text, unavail_after, img_no_dim, h_jump, h1_len, h2_len, alt_max, head_text, img_big, img_big_kb, dup_h1, dup_h2, h1_first, head_first, hreflang_outside, forms_insecure, head_invalid, head_invalid_tags, ctype_mismatch, isr_title, isr_title_changed, isr_desc, isr_h1, isr_h1_changed, isr_canon, isr_canon_diff, isr_noindex, isr_nofollow, title_px, desc_px, redirect_hops, desc_count, desc_outside_head, head_tag_count, body_tag_count, body_before_html, canonical_bad_attrs, canonical_distinct, og_dup, tw_dup, tw_property, tw_outside_head, tw_image_relative, proto_rel, frag_meta, old_ajax, xrobots, og_url, tw_image, tw_image_status, tw_image_size, tw_image_w, tw_image_h, og_image_type, tw_image_type, res_big, res_max_kb, assets_kb, amp_boilerplate, amp_script, amp_custom, amp_img_no_dim, amp_inline_style, amp_on_handler, amp_bad_script, res_blocked, res_blocked_sample, tw_title, tw_description, isr_desc_changed FROM audit_pages WHERE run_id=?", (run_id,)
    ).fetchall()

    run_opts: dict[str, Any] = {}
    try:
        raw_opts = conn.execute("SELECT options_json FROM audit_runs WHERE id=?",
                                (run_id,)).fetchone()
        if raw_opts and raw_opts[0]:
            run_opts = json.loads(raw_opts[0])
    except Exception:
        run_opts = {}
    auth_mode = str(run_opts.get("auth_mode") or "none")

    issues: list[tuple[str, str, str, str]] = []
    titles: dict[str, list[str]] = defaultdict(list)
    descs: dict[str, list[str]] = defaultdict(list)
    dups: dict[str, list[str]] = defaultdict(list)
    canon_map: dict[str, str] = {}
    outlinks: dict[str, set[str]] = defaultdict(set)
    # rel=next/prev 的边是抓取时补出来的（锚文本记作 [next]/[prev]），判「有没有可点链接」时不算
    for lr in conn.execute("SELECT src_key, dst_key FROM audit_links WHERE run_id=? "
                           "AND anchor NOT IN ('[next]', '[prev]')", (run_id,)):
        outlinks[lr["src_key"]].add(lr["dst_key"])

    for r in rows:
        url = r["url"]
        status = int(r["status"] or 0)
        html_ok = status == 200 and "html" in (r["content_type"] or "").lower()
        if status == 0:
            issues.append((url, "页面无法访问", SEV_HIGH, r["error"] or "请求失败"))
        elif 500 <= status < 600:
            issues.append((url, "服务器错误 (5xx)", SEV_HIGH, f"状态码 {status}"))
        elif 400 <= status < 500 and status != 404:
            issues.append((url, "客户端错误 (4xx)", SEV_HIGH, f"状态码 {status}"))
        elif status == 404:
            issues.append((url, "客户端错误 (4xx)", SEV_HIGH, "状态码 404"))
        if int(r["redirect_hops"] or 0) >= 3:
            issues.append((url, "重定向链过长", SEV_LOW,
                           f"经过 {int(r['redirect_hops'])} 次跳转才到终页，建议直接链到最终地址"))
        if auth_mode in ("basic", "form") and status in (401, 403):
            issues.append((url, "登录状态未生效", SEV_HIGH,
                           f"已配置{'HTTP Basic' if auth_mode == 'basic' else '表单登录'}，"
                           f"但这里仍返回 {status}，检查账号权限或登录字段"))

        if r["final_url"] and r["final_url"] != url:
            if 300 <= status < 400:
                issues.append((url, "跳转页面 (3xx)", SEV_MID, f"跳转到 {r['final_url']}"))
            elif status == 200 and r["key"]:
                issues.append((url, "跳转链", SEV_HIGH, f"最终落到 {r['final_url']}"))

        issues.extend(_struct_issues(r))

        # 碳排评级：SF 用 Sustainable Web Design 模型，按传输体积折算 gCO2e/次浏览
        kb = (int(r["size"] or 0) + int(r["assets_kb"] or 0) * 1024) / 1024
        grams = kb * 1024 * 3.58e-7
        if grams >= 0.85:
            issues.append((url, "碳排评级 F", SEV_LOW,
                           f"约 {grams:.2f} g CO2e/次浏览（HTML {kb:.0f} KB），"
                           f"已落到 F 档，压缩图片与脚本能直接降档"))

        for tgt in (r["next_url"], r["prev_url"]):
            if tgt and urls.key(tgt) not in outlinks.get(r["key"], set()):
                issues.append((url, "分页地址未出现在锚文本", SEV_LOW,
                               f"{tgt} 只写在 rel 里，页面上没有可点的链接"))
        if (r["next_url"] or r["prev_url"]) and not int(r["indexable"] or 0):
            issues.append((url, "分页页不可索引", SEV_MID,
                           "分页序列里的页面被 noindex，后续页拿不到内链权重"))

        # URL 结构与链接位置类问题：4xx/5xx 页面同样要算，所以放在 HTML 判定之前
        path = urlsplit(url).path
        params = {p.split("=", 1)[0].strip().lower()
                  for p in urlsplit(url).query.split("&") if p}
        if params:
            issues.append((url, "URL 含参数", SEV_LOW, "带查询参数，注意规范与去重"))
            hit = params & SEARCH_PARAMS
            if hit:
                issues.append((url, "内部搜索结果页", SEV_LOW,
                               "参数像站内搜索（" + "、".join(sorted(hit)[:3]) + "），建议 noindex 并从 Sitemap 排除"))
        if any(ch.isupper() for ch in path):
            issues.append((url, "URL 含大写", SEV_LOW, "路径含大写字母，统一小写更稳"))
        if len(url) > 115:
            issues.append((url, "URL 过长", SEV_LOW, f"{len(url)} 字符"))
        if _UNDERSCORE.search(path):
            issues.append((url, "URL 含下划线", SEV_LOW, "建议用连字符 - 代替 _"))
        segs = [s for s in path.strip("/").split("/") if s]
        if len(segs) > 4:
            issues.append((url, "目录层级过深", SEV_LOW, f"{len(segs)} 层目录"))
        if int(r["depth"] or 0) > 3:
            issues.append((url, "内链深度过深", SEV_MID, f"点击深度 {r['depth']}"))
        if int(r["depth"] or 0) > 0 and int(r["inlinks"] or 0) == 0:
            issues.append((url, "孤岛页面", SEV_MID, "没有其他页面链接到它"))

        if status == 200 and "pdf" in (r["content_type"] or "").lower():
            issues.append((url, "PDF 页面（无 HTML 版本）", SEV_LOW,
                           f"{int(r['pdf_pages'] or 0)} 页 · 约 {r['words']} 字，建议提供 HTML 版"))

        if int(r["throttled"] or 0) > 0:
            issues.append((url, "抓取被限流（429/503）", SEV_LOW,
                           f"重试 {int(r['throttled'])} 次后取回，建议降低并发或加请求间隔"))

        if not html_ok:
            continue

        if not (r["viewport"] or "").strip():
            issues.append((url, "移动视口缺失", SEV_MID, "没有 meta viewport，移动端会按桌面宽度缩放"))
        if int(r["inputs_unlabeled"] or 0) > 0:
            issues.append((url, "表单控件缺少标签", SEV_MID,
                           f"{int(r['inputs_unlabeled'])} 个输入框没有 label / aria-label"))
        if int(r["iframe_no_title"] or 0) > 0:
            issues.append((url, "iframe 缺少标题", SEV_LOW,
                           f"{int(r['iframe_no_title'])} 个 iframe 没有 title"))
        if int(r["buttons_empty"] or 0) > 0:
            issues.append((url, "按钮无可读文本", SEV_LOW,
                           f"{int(r['buttons_empty'])} 个按钮没有文字或 aria-label"))

        title = (r["title"] or "").strip()
        if not title:
            issues.append((url, "标题缺失", SEV_HIGH, "页面没有 <title>"))
        else:
            titles[title].append(url)
            if len(title) > 60:
                issues.append((url, "标题过长", SEV_MID, f"{len(title)} 字符：{_short(title)}"))
            elif len(title) < 30:
                issues.append((url, "标题过短", SEV_LOW, f"{len(title)} 字符：{title}（SF 阈值 30）"))

        desc = (r["meta_desc"] or "").strip()
        if not desc:
            issues.append((url, "描述缺失", SEV_MID, "页面没有 meta description"))
        else:
            descs[desc].append(url)
            if len(desc) > 155:
                issues.append((url, "描述过长", SEV_MID, f"{len(desc)} 字符（SF 阈值 155）"))
            elif len(desc) < 70:
                issues.append((url, "描述过短", SEV_LOW, f"{len(desc)} 字符"))

        if int(r["h1_count"] or 0) == 0:
            issues.append((url, "H1 缺失", SEV_HIGH, "页面没有 H1"))
        elif int(r["h1_count"]) > 1:
            issues.append((url, "H1 多个", SEV_MID, f"共 {r['h1_count']} 个 H1"))
        if int(r["h2_count"] or 0) == 0:
            issues.append((url, "H2 缺失", SEV_LOW, "页面没有 H2"))

        if int(r["indexable"] or 0) == 0 and int(r["inlinks"] or 0) > 0:
            issues.append((url, "noindex 页面被内链", SEV_HIGH,
                           f"{r['inlinks']} 条内链指向不可索引页"))

        canon = (r["canonical"] or "").strip()
        if canon:
            page_host = urlsplit(url).netloc.lower()
            canon_host = urlsplit(canon).netloc.lower()
            if canon_host and canon_host != page_host:
                issues.append((url, "canonical 指向外部", SEV_HIGH, canon))

        ccount = int(r["canonical_count"] or 0)
        if ccount > 1:
            issues.append((url, "多个 Canonical 标签", SEV_MID,
                           f"{ccount} 个 canonical，搜索引擎只认一个"))
        elif not canon and int(r["indexable"] or 0):
            issues.append((url, "Canonical 缺失", SEV_LOW, "未声明 canonical，建议自引用"))
        if canon:
            canon_map[r["key"]] = canon
        if int(r["is_amp"] or 0) and not canon:
            issues.append((url, "AMP 页面缺少 canonical", SEV_MID,
                           "AMP 页需 canonical 指回标准版"))
        if not (r["next_prev"] or "").strip() and _PAGED.search(url):
            issues.append((url, "分页缺少 rel next/prev", SEV_LOW,
                           "分页页未声明 rel=next/prev，收录与权重传递都会弱"))
        if int(r["js_errors"] or 0) > 0:
            issues.append((url, "页面 JS 报错", SEV_LOW,
                           _short(r["js_error_text"] or "", 100)))
        if int(r["js_files"] or 0) > 20:
            issues.append((url, "外链 JS 过多", SEV_LOW, f"{r['js_files']} 个外链脚本"))
        if int(r["css_files"] or 0) > 8:
            issues.append((url, "外链 CSS 过多", SEV_LOW, f"{r['css_files']} 个外链样式表"))

        if int(r["img_noalt"] or 0) > 0:
            issues.append((url, "图片缺少 alt", SEV_MID,
                           f"{r['img_noalt']}/{r['images']} 张图片没有 alt"))

        if int(r["mixed"] or 0):
            issues.append((url, "混合内容", SEV_HIGH, "HTTPS 页面里加载了 http 资源"))

        if not int(r["is_https"] or 0):
            issues.append((url, "非 HTTPS", SEV_MID, "页面仍走 http"))

        if int(r["words"] or 0) < 150:
            issues.append((url, "正文过少", SEV_LOW, f"约 {r['words']} 字"))

        if int(r["jsonld"] or 0) == 0:
            issues.append((url, "结构化数据缺失", SEV_LOW, "没有 JSON-LD 结构化数据"))

        if not (r["lang"] or "").strip():
            issues.append((url, "语言未声明", SEV_LOW, "<html> 缺少 lang"))

        if int(r["ms"] or 0) > 1500:
            issues.append((url, "响应过慢", SEV_MID, f"{r['ms']} ms"))

        if int(r["size"] or 0) > 2 * 1024 * 1024:
            issues.append((url, "页面体积过大", SEV_MID,
                           f"{r['size'] / 1024 / 1024:.1f} MB，超出 Googlebot 索引的 2MB 上限"))

        key = r["dup_key"] or ""
        if key:
            dups[key].append(url)

    # ---- 站级重复 ----
    for title, url_list in titles.items():
        if len(url_list) > 1:
            for u in url_list:
                issues.append((u, "标题重复", SEV_MID,
                               f"{len(url_list)} 个页面共用：{_short(title, 40)}"))
    for desc, url_list in descs.items():
        if len(url_list) > 1:
            for u in url_list:
                issues.append((u, "描述重复", SEV_MID, f"{len(url_list)} 个页面共用同一描述"))
    # SF DuplicateConfig：onlyIndexableForDuplicates=true，只对可索引页面判重
    indexable_urls = {r["url"] for r in rows if int(r["indexable"] or 0) == 1}
    for urls_ in dups.values():
        hit = [u for u in urls_ if u in indexable_urls]
        if len(hit) > 1:
            for u in hit:
                issues.append((u, "内容重复", SEV_MID, f"{len(hit)} 个可索引页面正文相同"))

    # ---- 近似重复：MinHash + LSH，阈值 90%（SF 默认）----
    key_url = {r["key"]: r["url"] for r in rows}
    near = find_near_duplicates([dict(r) for r in rows if int(r["indexable"] or 0) == 1])
    for key, (other_url, score) in near.items():
        issues.append((key_url.get(key, other_url), "内容近似重复", SEV_MID,
                       f"与 {other_url} 高度相似（相似度 {score:.0%}）"))

    # ---- 拼写 / 可读性 / 语言声明（langdetect + textstat + pyspellchecker）----
    for r in rows:
        # 这轮循环原先把上一轮循环残留的 url / status / path 拿来用，
        # 导致标题结构、URL 形式、安全响应头、社交标签等十几类问题全被记到最后一张页面上
        url = r["url"]
        status = int(r["status"] or 0)
        html_ok = status == 200 and "html" in (r["content_type"] or "").lower()
        path = urlsplit(url).path

        spell = int(r["misspellings"] or 0)
        if spell >= 3:
            issues.append((r["url"], "拼写错误", SEV_LOW,
                           f"疑似拼写错误 {spell} 处：{r['misspell_words'] or ''}"))
        lang = (r["det_lang"] or "").lower()
        declared = (r["lang"] or "").strip().lower()
        if lang and declared and lang.split("-")[0] != declared.split("-")[0]:
            issues.append((r["url"], "语言声明不符", SEV_LOW,
                           f"HTML lang=\"{declared}\"，识别结果 {lang}"))
        read = float(r["readability"] or 0)
        if lang.startswith("en") and read and read < 30 and int(r["words"] or 0) >= 100:
            issues.append((r["url"], "可读性偏低", SEV_LOW,
                           f"Flesch 阅读难度 {read:.0f}（低于 30 属难读），建议拆句"))

        if int(r["sd_errors"] or 0) > 0:
            issues.append((r["url"], "结构化数据错误", SEV_MID,
                           r["sd_error_text"] or "结构化数据必填项缺失"))

        axe_n = int(r["axe_violations"] or 0)
        if axe_n > 0:
            impact = (r["axe_impact"] or "").lower()
            level = SEV_HIGH if impact == "critical" else (
                SEV_MID if impact == "serious" else SEV_LOW)
            issues.append((r["url"], "axe 无障碍违规", level,
                           f"{axe_n} 条规则违规（最高 {impact or 'minor'}）：{r['axe_rules'] or ''}"))

        # ---- 标题结构 / URL 形式 / 安全响应头 / robots 指令 / 社交标签 ----
        if int(r["title_count"] or 0) > 1:
            issues.append((url, "多个 title 标签", SEV_MID, f"{r['title_count']} 个 <title>"))
        if (r["title"] or "").strip() and (r["title"] or "").strip() == (r["h1"] or "").strip():
            issues.append((url, "标题与 H1 相同", SEV_LOW, "标题与 H1 完全一致，浪费一次排序机会"))

        clean_path = path
        if "//" in clean_path:
            issues.append((url, "URL 多斜杠", SEV_LOW, "路径里出现连续斜杠"))
        if " " in url:
            issues.append((url, "URL 含空格", SEV_MID, "URL 里带空格，需编码为 %20"))
        if any(ord(ch) > 127 for ch in url):
            issues.append((url, "URL 含非 ASCII", SEV_LOW, "URL 含中文等非 ASCII 字符"))

        robots_txt = (r["robots"] or "").lower()
        if status == 200 and html_ok:
            if robots_txt:
                tokens = {t.strip() for t in robots_txt.replace(",", " ").split()}
                for token, kind_name in (
                    ("noindex", "noindex 指令"), ("nofollow", "nofollow 指令"),
                    ("none", "none 指令"), ("nosnippet", "nosnippet 指令"),
                    ("noarchive", "noarchive 指令"), ("noimageindex", "noimageindex 指令"),
                    ("notranslate", "notranslate 指令"), ("noodp", "noodp 指令"),
                    ("noydir", "noydir 指令"),
                ):
                    if token in tokens:
                        issues.append((url, kind_name, SEV_LOW, f"meta robots 含 {token}"))
            if int(r["sec_hsts"] or 0) == 0 and url.startswith("https://"):
                issues.append((url, "缺少 HSTS 头", SEV_LOW, "没有 Strict-Transport-Security"))
            if int(r["sec_csp"] or 0) == 0:
                issues.append((url, "缺少 CSP 头", SEV_LOW, "没有 Content-Security-Policy"))
            if int(r["sec_xfo"] or 0) == 0:
                issues.append((url, "缺少 X-Frame-Options", SEV_LOW, "可被 iframe 嵌套"))
            if int(r["sec_xcto"] or 0) == 0:
                issues.append((url, "缺少 X-Content-Type-Options", SEV_LOW, "没有 nosniff"))
            if int(r["sec_referrer"] or 0) == 0:
                issues.append((url, "缺少 Referrer-Policy", SEV_LOW, "未声明 referrer 策略"))
            if int(r["og_missing"] or 0):
                issues.append((url, "缺少 OG 标签", SEV_LOW, "没有 og:title/description/image"))
            elif int(r["og_incomplete"] or 0):
                issues.append((url, "OG 标签不完整", SEV_LOW, "og:title/description/image 缺项"))
            if int(r["tw_missing"] or 0):
                issues.append((url, "缺少 X 卡片", SEV_LOW, "没有 twitter:* 标签"))
            elif int(r["tw_incomplete"] or 0):
                issues.append((url, "X 卡片不完整", SEV_LOW, "twitter:card/title/description 缺项"))
            if int(r["lorem"] or 0):
                issues.append((url, "占位文本（Lorem Ipsum）", SEV_LOW, "正文里有 lorem ipsum"))

    # ---- Canonical 链：A 指向 B，B 又指向 C ----
    for src_key, canon in canon_map.items():
        target_key = urls.key(canon)
        if target_key == src_key:
            continue
        second = canon_map.get(target_key, "")
        if second and urls.key(second) != target_key:
            issues.append((key_url.get(src_key, canon), "Canonical 链", SEV_MID,
                           f"{canon} 又 canonical 到 {second}，应直接指向最终版"))

    # ---- hreflang 返回链接校验 ----
    pairs = conn.execute(
        "SELECT src_key, lang, href FROM audit_hreflang WHERE run_id=?", (run_id,)).fetchall()
    declared = {(p["src_key"], urls.key(p["href"])) for p in pairs}
    known = set(key_url)
    flagged: set[str] = set()
    for p in pairs:
        dst = urls.key(p["href"])
        if dst == p["src_key"] or dst not in known or p["src_key"] in flagged:
            continue
        if (dst, p["src_key"]) not in declared:
            flagged.add(p["src_key"])
            issues.append((key_url.get(p["src_key"], p["href"]), "hreflang 缺少返回链接",
                           SEV_MID, f"{p['lang']} 版本指向 {p['href']}，但对方没有回指"))

    # ---- hreflang 结构校验：重复、代码、自引用、x-default、目标页状态 ----
    page_meta = {r["key"]: r for r in rows}
    by_src: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p in pairs:
        by_src[p["src_key"]].append(((p["lang"] or "").strip(), p["href"] or ""))
    code_rx = re.compile(r"^(x-default|[a-z]{2,3}(-[a-zA-Z0-9]{2,8})*)$")
    for src_key, items in by_src.items():
        page = page_meta.get(src_key)
        url_src = page["url"] if page else src_key
        langs = [l for l, _h in items]
        hrefs = [urls.key(h) for _l, h in items if h]
        if len(langs) != len(set(langs)):
            issues.append((url_src, "hreflang 重复条目", SEV_MID, "同一语言代码出现多次"))
        elif len(items) != len({(l, urls.key(h)) for l, h in items if h}):
            issues.append((url_src, "hreflang 重复条目", SEV_MID, "存在完全重复的 hreflang 条目"))
        bad = [l for l in langs if l and not code_rx.match(l)]
        if bad:
            issues.append((url_src, "hreflang 代码错误", SEV_LOW,
                           "可疑代码：" + "、".join(bad[:5])))
        if src_key not in hrefs:
            issues.append((url_src, "hreflang 缺自引用", SEV_LOW, "列表里没有指向自己的条目"))
        elif len(items) == 1:
            issues.append((url_src, "hreflang 只有自引用", SEV_LOW, "只声明了自己，等于没做"))
        declared_lang = ((page["lang"] if page else "") or "").strip().lower()
        if declared_lang and langs:
            base_lang = declared_lang.split("-")[0]
            self_codes = [l.lower() for l, h in items
                          if h and urls.key(h) == src_key and l.lower() != "x-default"]
            codes = [l.lower() for l in langs if l and l.lower() != "x-default"]
            if self_codes and all(c.split("-")[0] != base_lang for c in self_codes):
                issues.append((url_src, "hreflang 与 lang 不符", SEV_LOW,
                               f"自引用 hreflang 为 {', '.join(self_codes)}，但 <html lang=\"{declared_lang}\">"))
            elif not self_codes and codes and all(c.split("-")[0] != base_lang for c in codes):
                issues.append((url_src, "hreflang 与 lang 不符", SEV_LOW,
                               f"hreflang 全部为 {', '.join(codes[:3])}，但 <html lang=\"{declared_lang}\">"))
        if not any(l.lower() == "x-default" for l in langs):
            issues.append((url_src, "hreflang 缺 x-default", SEV_LOW, "没有 x-default 兜底版本"))
        for lang, href in items:
            dst = urls.key(href)
            if not dst or dst == src_key:
                continue
            target = page_meta.get(dst)
            if target is None:
                continue
            if int(target["status"] or 0) != 200:
                issues.append((url_src, "hreflang 目标非 200", SEV_MID,
                               f"{lang} → {href} 返回 {target['status']}"))
            elif int(target["indexable"] or 0) == 0:
                issues.append((url_src, "hreflang 返回页 noindex", SEV_MID,
                               f"{lang} → {href} 不可索引"))
            elif (target["canonical"] or "") and urls.key(target["canonical"]) != dst:
                issues.append((url_src, "hreflang 返回页非 canonical", SEV_MID,
                               f"{lang} → {href} 的 canonical 指向别处"))

    # ---- hreflang 双向确认：目标页自引用代码必须与本页声明一致，且页面上要真的有链接 ----
    link_set = {(l["src_key"], l["dst_key"]) for l in conn.execute(
        "SELECT src_key, dst_key FROM audit_links WHERE run_id=? AND internal=1", (run_id,))}
    self_lang: dict[str, set[str]] = defaultdict(set)
    for src_key, items in by_src.items():
        for lang, href in items:
            if href and urls.key(href) == src_key:
                self_lang[src_key].add((lang or "").strip().lower())
    for p_ in pairs:
        src = p_["src_key"]
        lang = (p_["lang"] or "").strip().lower()
        href = p_["href"] or ""
        dst = urls.key(href)
        if not dst or dst == src:
            continue
        if (src, dst) not in link_set:
            issues.append((key_url.get(src, href), "hreflang 目标未链接", SEV_LOW,
                           f"{p_['lang']} → {href}，页面上没有指向它的 <a> 链接"))
        target_self = self_lang.get(dst)
        if len(langs := target_self or set()) and lang and lang != "x-default":
            base = lang.split("-")[0]
            if all(code.split("-")[0] != base for code in langs):
                issues.append((key_url.get(src, href), "hreflang 确认页不一致", SEV_MID,
                               f"本页声明 {p_['lang']} → {href}，但目标页自引用写的是 "
                               + "、".join(sorted(langs)[:3])))

    # ---- 内链指向跳转页 / 404：SF 在 Redirects、Response Codes 视图里的同类口径 ----
    status_map = {k: int(v["status"] or 0) for k, v in page_meta.items()}
    # 被抓取器跟随过的页面会记成 200 + final_url，所以「跳转页」要同时看状态码和实际跳转次数
    redirecting = {
        k for k, v in page_meta.items()
        if 300 <= int(v["status"] or 0) < 400
        or (int(v["redirect_hops"] or 0) > 0 and v["final_url"]
            and urls.key(v["final_url"]) != k)
    }
    to_redirect: dict[str, set[str]] = defaultdict(set)
    to_404: dict[str, set[str]] = defaultdict(set)
    for l in conn.execute("SELECT src_key, dst_key FROM audit_links "
                          "WHERE run_id=? AND internal=1", (run_id,)):
        dst = l["dst_key"]
        st = status_map.get(dst)
        if st is None or dst == l["src_key"]:
            continue
        if dst in redirecting:
            to_redirect[l["src_key"]].add(dst)
        elif st == 404:
            to_404[l["src_key"]].add(dst)
    for src, dsts in to_404.items():
        sample = "、".join(sorted(dsts)[:3])
        issues.append((key_url.get(src, sample), "内链指向 404", SEV_HIGH,
                       f"{len(dsts)} 条内链指向已 404 的页面：{sample}"))
    for src, dsts in to_redirect.items():
        sample = "、".join(sorted(dsts)[:3])
        issues.append((key_url.get(src, sample), "链接指向跳转页", SEV_MID,
                       f"{len(dsts)} 条内链先跳到中间地址再落地，改成直接指向终页：{sample}"))
    for k, v in page_meta.items():
        canon = (v["canonical"] or "").strip()
        if not canon:
            continue
        ck = urls.key(canon)
        st = status_map.get(ck)
        if ck in redirecting:
            issues.append((v["url"], "canonical 指向跳转页", SEV_MID,
                           f"canonical 写的是 {canon}（{st}），应直接写最终地址"))

    # ---- Sitemap 覆盖校验（只有以 Sitemap 为起点抓取时才有数据）----
    sm_rows = conn.execute(
        "SELECT url FROM audit_sitemap WHERE run_id=?", (run_id,)).fetchall()
    if sm_rows:
        sm_keys = [urls.key(r[0]) for r in sm_rows if r[0]]
        sm_counter = Counter(sm_keys)
        sm_set = set(sm_counter)
        for key, count in sm_counter.items():
            if count > 1:
                issues.append((key, "URL 出现在多个 Sitemap", SEV_LOW,
                               f"同一 URL 在 Sitemap 里出现 {count} 次"))
        for r in rows:
            key = r["key"]
            if (r["status"] == 200 and int(r["indexable"] or 0) == 1
                    and "html" in (r["content_type"] or "").lower() and key not in sm_set):
                issues.append((r["url"], "URL 不在 Sitemap", SEV_LOW,
                               "可索引页面没有被 Sitemap 收录"))
            elif key in sm_set and (int(r["status"] or 0) != 200
                                    or int(r["indexable"] or 0) == 0):
                issues.append((r["url"], "Sitemap 含不可索引页", SEV_MID,
                               f"Sitemap 里的页面状态 {r['status']} / 可索引 {r['indexable']}"))
        if len(sm_set) <= len(page_meta) + 5:      # 抓取被 max_urls 截断时不判孤岛，避免刷屏
            for key in sm_set - set(page_meta):
                issues.append((key, "Sitemap 孤岛 URL", SEV_MID, "Sitemap 里有，但本次抓取没爬到"))

    # ---- 长度阈值（对齐 SF 首选项默认值）----
    for r in rows:
        if int(r["h1_len"] or 0) > 70:
            issues.append((r["url"], "H1 过长", SEV_LOW, f"{r['h1_len']} 字符，超过 70"))
        if int(r["h2_len"] or 0) > 70:
            issues.append((r["url"], "H2 过长", SEV_LOW, f"{r['h2_len']} 字符，超过 70"))
        if int(r["img_big"] or 0) > 0:
            issues.append((r["url"], "图片体积过大", SEV_MID,
                           f"{int(r['img_big'])} 张图超过 100KB，最大 {int(r['img_big_kb'])}KB"))
        if int(r["alt_max"] or 0) > 100:
            issues.append((url0 := r["url"], "图片 Alt 文本过长", SEV_LOW,
                           f"最长 alt {r['alt_max']} 字符，超过 100"))

    # ---- 标题层级 / 图片尺寸 ----
    for r in rows:
        if int(r["dup_h1"] or 0) > 0:
            issues.append((r["url"], "重复 H1", SEV_LOW,
                           f"{int(r['dup_h1'])} 个 H1 与同页其他 H1 文本重复"))
        if int(r["dup_h2"] or 0) > 0:
            issues.append((r["url"], "重复 H2", SEV_LOW,
                           f"{int(r['dup_h2'])} 个 H2 与同页其他 H2 文本重复"))
        if int(r["h1_count"] or 0) > 0 and int(r["h1_first"] if r["h1_first"] is not None else 1) == 0:
            issues.append((r["url"], "H1 不是首个标题", SEV_LOW,
                           "页面上先出现 H2-H6 才是 H1，标题顺序应从 H1 开始"))
        if int(r["head_first"] if r["head_first"] is not None else 1) == 0:
            issues.append((r["url"], "head 不是首元素", SEV_LOW,
                           "<head> 之前出现了其他 HTML 元素，浏览器会自行纠正结构"))
        if int(r["hreflang_outside"] or 0) > 0:
            issues.append((r["url"], "hreflang 在 head 外", SEV_LOW,
                           f"{int(r['hreflang_outside'])} 条 hreflang 写在 </head> 之后"))
        if int(r["isr_title"] or 0):
            issues.append((r["url"], "标题仅渲染后出现", SEV_LOW,
                           "原始 HTML 里没有 <title>，靠 JS 注入；爬虫不执行 JS 时标题为空"))
        if int(r["isr_title_changed"] or 0):
            issues.append((r["url"], "标题被 JS 改写", SEV_LOW,
                           "渲染后的标题与原始 HTML 不一致，索引可能取到旧标题"))
        if int(r["isr_desc_changed"] or 0):
            issues.append((r["url"], "描述被 JS 改写", SEV_LOW,
                           "渲染后的 meta description 与原始 HTML 不同，索引可能取到旧描述"))
        if int(r["isr_desc"] or 0):
            issues.append((r["url"], "描述仅渲染后出现", SEV_LOW,
                           "原始 HTML 没有 meta description，渲染后才写入"))
        if int(r["isr_h1"] or 0):
            issues.append((r["url"], "H1 仅渲染后出现", SEV_LOW,
                           "原始 HTML 没有 H1，渲染后才生成"))
        if int(r["isr_h1_changed"] or 0):
            issues.append((r["url"], "H1 被 JS 改写", SEV_LOW,
                           "渲染后的 H1 文本与原始 HTML 不同"))
        if int(r["isr_canon"] or 0):
            issues.append((r["url"], "canonical 仅渲染后出现", SEV_LOW,
                           "原始 HTML 没有 canonical，渲染后才插入，抓取方可能读不到"))
        if (r["isr_canon_diff"] or "").strip():
            issues.append((r["url"], "canonical 渲染前后不一致", SEV_MID,
                           r["isr_canon_diff"]))
        if int(r["isr_noindex"] or 0):
            issues.append((r["url"], "noindex 仅原始 HTML", SEV_MID,
                           "原始 HTML 带 noindex、渲染后消失，引擎可能仍按 noindex 处理"))
        if int(r["isr_nofollow"] or 0):
            issues.append((r["url"], "nofollow 仅原始 HTML", SEV_MID,
                           "原始 HTML 带 nofollow、渲染后消失，链接权重可能不传递"))
        if int(r["title_px"] or 0) > 561:
            issues.append((r["url"], "标题像素宽度过长", SEV_MID,
                           f"{int(r['title_px'])}px，超过 Google 桌面端 561px，会被截断（{len(r['title'] or '')} 字符）"))
        if 0 < int(r["title_px"] or 0) < 200:
            issues.append((r["url"], "标题像素宽度过短", SEV_LOW,
                           f"{int(r['title_px'])}px，低于 Google 建议的 200px，标题显示不充分"))
        if 0 < int(r["desc_px"] or 0) < 400:
            issues.append((r["url"], "描述像素宽度过短", SEV_LOW,
                           f"{int(r['desc_px'])}px，低于建议的 400px，摘要位置被浪费"))
        if int(r["desc_px"] or 0) > 985:
            issues.append((r["url"], "描述像素宽度过长", SEV_LOW,
                           f"{int(r['desc_px'])}px，超过 985px，摘要会被截断"))
        if (r["ctype_mismatch"] or "").strip():
            issues.append((r["url"], "内容类型不符", SEV_MID,
                           r["ctype_mismatch"] + "，按实际类型处理才会被正确收录"))
        if int(r["head_invalid"] or 0) > 0:
            issues.append((r["url"], "head 内非法元素", SEV_LOW,
                           f"{int(r['head_invalid'])} 个不该出现在 head 里的标签：{r['head_invalid_tags'] or ''}"))
        if int(r["forms_insecure"] or 0) > 0:
            issues.append((r["url"], "表单 action 指向 HTTP", SEV_MID,
                           f"{int(r['forms_insecure'])} 个表单提交到 http:// 地址，数据明文传输"))
        if int(r["h_jump"] or 0):
            issues.append((r["url"], "标题层级跳跃", SEV_LOW, "标题从 H2 直接跳到 H4/H5"))
        if int(r["img_no_dim"] or 0) > 0:
            issues.append((r["url"], "图片缺宽高属性", SEV_LOW,
                           f"{int(r['img_no_dim'])} 张图没写 width/height，会引发布局抖动"))

    # ---- 被 Canonical 化 / 路径重复 ----
    for r in rows:
        if (r["canonical"] and int(r["canonical_self"] or 0) == 0
                and int(r["status"] or 0) == 200
                and "html" in (r["content_type"] or "").lower()):
            tgt = page_meta.get(urls.key(r["canonical"]))
            if tgt is not None and int(tgt["status"] or 0) == 200:
                issues.append((r["url"], "被 Canonical 化", SEV_LOW,
                               f"本页 canonical 指向 {r['canonical']}，等于自我降权"))
        segs = [x for x in urlsplit(r["url"]).path.split("/") if x]
        if any(segs[i] == segs[i + 1] for i in range(len(segs) - 1)):
            issues.append((r["url"], "路径重复片段", SEV_LOW, "URL 路径里有连续重复的目录名"))

    # ---- 软 404（对齐 SF ContentConfig 实现）/ 表单安全 ----
    # SF 原文：短语命中 title / h1-h6 / 正文，且正文 < 500 词；URL 以 /404 结尾直接判定。
    for r in rows:
        if (int(r["status"] or 0) == 200 and int(r["indexable"] or 0) == 1
                and "html" in (r["content_type"] or "").lower()):
            head = f"{r['title'] or ''} {r['head_text'] or ''}"
            low = head.lower()
            phrase = next((p for p in SOFT404_PHRASES if p in low), "")
            by_url = urlsplit(r["url"]).path.rstrip("/").endswith("/404")
            if phrase and int(r["words"] or 0) < 500:
                issues.append((r["url"], "软 404 页面", SEV_HIGH,
                               f"返回值 200，但标题/标题层级里命中“{phrase}”，正文仅 {r['words']} 词"))
            elif by_url and int(r["words"] or 0) < 500:
                issues.append((r["url"], "软 404 页面", SEV_HIGH,
                               f"URL 以 /404 结尾且正文仅 {r['words']} 词，基本可判定为错误页"))
        if r["url"].startswith("http://") and int(r["forms"] or 0) > 0:
            issues.append((r["url"], "表单不安全（HTTP）", SEV_MID,
                           "HTTP 页面里有表单，提交内容明文传输"))

    # ---- 锚点 / H1 / 指令 / JS 泄漏 ----
    id_map = {r["key"]: set(x for x in (r["ids"] or "").split(",") if x) for r in rows}
    for f in conn.execute(
            "SELECT src_key, dst_key, frag FROM audit_fragments WHERE run_id=?", (run_id,)).fetchall():
        ids = id_map.get(f["dst_key"])
        if ids is None:
            continue
        if f["frag"] and f["frag"] not in ids:
            issues.append((f["src_key"], "锚点失效", SEV_LOW,
                           f"链接指向 #{f['frag']}，目标页没有这个 id"))
    for r in rows:
        if int(r["h1_img_alt"] or 0) > 0:
            issues.append((r["url"], "H1 里用图片 alt 顶替", SEV_LOW,
                           "H1 里只有图片，靠 alt 传递标题"))
        if int(r["unavail_after"] or 0):
            issues.append((r["url"], "无法索引有效期指令", SEV_LOW,
                           "robots 里有 unavailable_after，到期后自动掉出索引"))
        if int(r["js_text"] or 0):
            issues.append((r["url"], "正文含 JS 代码", SEV_LOW,
                           "可见正文里出现了脚本片段"))

    # ---- AMP 家族 ----
    amp_keys = {r["key"] for r in rows if int(r["is_amp"] or 0)}
    for r in rows:
        if int(r["is_amp"] or 0) and int(r["status"] or 0) == 200 \
                and "html" in (r["content_type"] or "").lower():
            u = r["url"]
            if not int(r["amp_boilerplate"] or 0):
                issues.append((u, "AMP 缺 boilerplate", SEV_MID,
                               "没有 <style amp-boilerplate>，AMP 校验直接失败"))
            if not int(r["amp_script"] or 0):
                issues.append((u, "AMP 缺 v0.js 脚本", SEV_HIGH,
                               "没有 <script async src=\"https://cdn.ampproject.org/v0.js\">"))
            bad = []
            if int(r["images"] or 0):
                bad.append(f"{int(r['images'])} 个 <img>（应用 <amp-img>）")
            if int(r["amp_inline_style"] or 0):
                bad.append(f"{int(r['amp_inline_style'])} 处 style 属性")
            if int(r["amp_on_handler"] or 0):
                bad.append(f"{int(r['amp_on_handler'])} 个 on* 事件")
            if int(r["amp_bad_script"] or 0):
                bad.append(f"{int(r['amp_bad_script'])} 个内联 script")
            if bad:
                issues.append((u, "AMP 用了禁用 HTML", SEV_MID, "、".join(bad)))
            if int(r["amp_img_no_dim"] or 0):
                issues.append((u, "AMP 组件缺尺寸", SEV_LOW,
                               f"{int(r['amp_img_no_dim'])} 个 <amp-img> 没有 width/height，布局会抖"))
            canon_key = urls.key(r["canonical"]) if r["canonical"] else ""
            if canon_key and canon_key in amp_keys and canon_key != r["key"]:
                issues.append((u, "AMP canonical 指向 AMP", SEV_MID,
                               f"canonical 指向另一个 AMP 页 {r['canonical']}，应指向非 AMP 版本"))
            if canon_key and canon_key != r["key"]:
                tgt = page_meta.get(canon_key)
                if tgt is not None:
                    if int(tgt["indexable"] or 0) == 0:
                        issues.append((u, "AMP canonical 指向不可索引页", SEV_MID,
                                       f"canonical 目标 {tgt['url']} 被 noindex"))
                    back = urls.key(tgt["amp_link"]) if tgt["amp_link"] else ""
                    if back != r["key"]:
                        issues.append((u, "非 AMP 页缺 amphtml 回链", SEV_LOW,
                                       f"{tgt['url']} 没有 rel=amphtml 指回这个 AMP 地址"))
        if int(r["is_amp"] or 0):
            if int(r["status"] or 0) != 200:
                issues.append((r["url"], "AMP 状态码异常", SEV_MID, f"AMP 页返回 {r['status']}"))
            if int(r["indexable"] or 0) == 0:
                issues.append((r["url"], "AMP 页面不可索引", SEV_MID,
                               "AMP 页本身被 noindex 或状态异常"))
        if r["amp_link"]:
            tgt = page_meta.get(urls.key(r["amp_link"]))
            if tgt is not None and not int(tgt["is_amp"] or 0) and int(tgt["status"] or 0) == 200:
                issues.append((r["url"], "缺少 html amp 标记", SEV_MID,
                               f"amphtml 指向 {tgt['url']}，但那个页面没有 <html amp>"))
            if tgt is not None and int(tgt["status"] or 0) != 200:
                issues.append((r["url"], "AMP 状态码异常", SEV_MID,
                               f"amphtml 指向 {tgt['url']}，返回 {tgt['status']}"))

    # ---- Sitemap 体积与 URL 数 ----
    for f in conn.execute(
            "SELECT src, size, urls FROM audit_sitemap_file WHERE run_id=?", (run_id,)).fetchall():
        if int(f["size"] or 0) > 50 * 1024 * 1024:
            issues.append((f["src"], "Sitemap 超体积", SEV_MID,
                           f"{int(f['size']) // 1024 // 1024}MB，超过 50MB 上限"))
        if int(f["urls"] or 0) > 50000:
            issues.append((f["src"], "Sitemap 超 URL 数", SEV_MID,
                           f"{int(f['urls'])} 条，超过 50000 上限"))

    # ---- 社交分享图（OG）与链接安全性 ----
    og_titles = Counter(r["og_title"] for r in rows if r["og_title"])
    og_descs = Counter(r["og_description"] for r in rows if r["og_description"])
    tw_titles = Counter(r["tw_title"] for r in rows if r["tw_title"])
    tw_descs = Counter(r["tw_description"] for r in rows if r["tw_description"])
    for r in rows:
        u = r["url"]
        if int(r["og_outside_head"] or 0):
            issues.append((u, "OG 标签在 head 外", SEV_LOW, "og: 系列标签写在 </head> 之后"))
        if r["tw_title"] and tw_titles[r["tw_title"]] > 1:
            issues.append((u, "X 标题重复", SEV_LOW, "多个页面用了同一个 twitter:title"))
        if r["tw_description"] and tw_descs[r["tw_description"]] > 1:
            issues.append((u, "X 描述重复", SEV_LOW, "多个页面用了同一个 twitter:description"))
        if r["og_title"] and og_titles[r["og_title"]] > 1:
            issues.append((u, "OG 标题重复", SEV_LOW, "多个页面用了同一个 og:title"))
        if r["og_description"] and og_descs[r["og_description"]] > 1:
            issues.append((u, "OG 描述重复", SEV_LOW, "多个页面用了同一个 og:description"))
        if r["og_image"]:
            if int(r["og_image_relative"] or 0):
                issues.append((u, "OG 图相对路径", SEV_MID, "og:image 用了相对地址，抓取方会取不到"))
            st = int(r["og_image_status"] or 0)
            if st and st != 200:
                issues.append((u, "OG 图 404", SEV_MID, f"og:image 返回 {st}"))
            elif int(r["og_image_size"] or 0) > 5 * 1024 * 1024:
                issues.append((u, "OG 图超 5MB", SEV_LOW,
                               f"图片 {int(r['og_image_size']) // 1024 // 1024}MB，超过 5MB"))
            w, h = int(r["og_image_w"] or 0), int(r["og_image_h"] or 0)
            if w and h and (w < 200 or h < 200):
                issues.append((u, "OG 图尺寸不符", SEV_LOW, f"当前 {w}×{h}，建议 1200×630"))
        if int(r["js_links"] or 0) > 0:
            issues.append((u, "JS 伪链接", SEV_MID, f"{int(r['js_links'])} 个 href=\"javascript:\" 链接"))
        if int(r["unsafe_blank"] or 0) > 0:
            issues.append((u, "跨域不安全链接", SEV_LOW,
                           f"{int(r['unsafe_blank'])} 个 target=_blank 缺 rel=noopener"))

    # ---- 分页序列（rel next/prev）----
    for r in rows:
        if int(r["next_count"] or 0) > 1 or int(r["prev_count"] or 0) > 1:
            issues.append((r["url"], "分页序列异常", SEV_MID,
                           "同一页出现多个 rel=next/prev 标签"))
        nx = urls.key(r["next_url"]) if r["next_url"] else ""
        if nx:
            tgt = page_meta.get(nx)
            if tgt is not None:
                if int(tgt["status"] or 0) != 200:
                    issues.append((r["url"], "分页状态码异常", SEV_MID,
                                   f"next 指向 {tgt['url']}，返回 {tgt['status']}"))
                elif (tgt["prev_url"] or "") and urls.key(tgt["prev_url"]) != r["key"]:
                    issues.append((r["url"], "分页顺序错误", SEV_MID,
                                   f"next 页的 rel=prev 指回 {tgt['prev_url']}，不是当前页"))
            seen = {r["key"]}
            cur = nx
            for _ in range(50):
                if cur in seen:
                    if cur == r["key"]:
                        issues.append((r["url"], "分页成环", SEV_HIGH,
                                       "沿 rel=next 一路走下去会回到本页"))
                    break
                seen.add(cur)
                nxt = page_meta.get(cur)
                cur = urls.key(nxt["next_url"]) if nxt and nxt["next_url"] else ""
                if not cur:
                    break
        if (re.search(r"[?&]page=\d+|/page/\d+", r["url"] or "")
                and int(r["inlinks"] or 0) == 0 and int(r["depth"] or 0) > 0):
            issues.append((r["url"], "分页未被链接", SEV_MID,
                           "这个分页页没有任何内链指向它"))

    # ---- 分页链条级检查：缺号 / 页码风格混用 / canonical 不指自己 ----
    for chain in pagination_mod.chains(rows):
        pages_in = chain["pages"]
        if len(pages_in) < 2 and not chain["gaps"]:
            continue
        head = pages_in[0]["url"]
        if chain["gaps"]:
            issues.append((head, "分页缺页", SEV_MID,
                           "rel 链里缺第 " + "、".join(str(n) for n in chain["gaps"][:6]) + " 页"))
        if len(chain["styles"]) > 1:
            issues.append((head, "分页参数风格不一致", SEV_LOW,
                           "同一链里混用 " + "、".join(chain["styles"])))
        for p in pages_in:
            canon = (p.get("canonical") or "").strip()
            if canon and urls.key(canon) != p["key"]:
                issues.append((p["url"], "分页 canonical 指向其他页", SEV_LOW,
                               f"第 {pagination_mod.page_no(p['url']) or '?'} 页的 canonical 指向 "
                               f"{canon}，分页页应自指"))

    # ---- HTML 结构 / Canonical 细节 ----
    link_targets = {r["key"] for r in conn.execute(
        "SELECT DISTINCT dst_key AS key FROM audit_links WHERE run_id=? AND internal=1",
        (run_id,)).fetchall()}
    for r in rows:
        if "html" not in (r["content_type"] or "").lower():
            continue
        u = r["url"]
        if int(r["status"] or 0) != 200:
            continue
        if not int(r["has_head"] or 0):
            issues.append((u, "缺少 head 标签", SEV_MID, "文档没有 <head>"))
        if not int(r["has_body"] or 0):
            issues.append((u, "缺少 body 标签", SEV_MID, "文档没有 <body>"))
        if int(r["h2_count"] or 0) > 1:
            issues.append((u, "多个 H2 标签", SEV_LOW,
                           f"{int(r['h2_count'])} 个 H2，单主标题结构更清晰"))
        if not int(r["doctype_ok"] or 0):
            issues.append((u, "doctype/html 异常", SEV_LOW, "缺少 <!doctype html>"))
        if not int(r["has_charset"] or 0):
            issues.append((u, "缺少 meta charset", SEV_LOW, "没有声明字符集"))
        if not (r["viewport"] or "").strip():
            issues.append((u, "缺少 meta viewport", SEV_LOW, "没有移动端 viewport 声明"))
        if int(r["title_outside_head"] or 0):
            issues.append((u, "title 在 head 外", SEV_MID, "<title> 出现在 head 之外"))
        if r["canonical"]:
            ckey = urls.key(r["canonical"])
            if int(r["canonical_outside_head"] or 0):
                issues.append((u, "canonical 在 head 外", SEV_MID, "canonical 标签不在 head 里"))
            if int(r["canonical_relative"] or 0):
                issues.append((u, "canonical 是相对路径", SEV_MID, f"canonical 写成了 {r['canonical']}"))
            if int(r["canonical_fragment"] or 0):
                issues.append((u, "canonical 含锚点", SEV_LOW, "canonical 里带了 #fragment"))
            target = page_meta.get(ckey)
            if target and int(target["indexable"] or 0) == 0 and target["key"] != r["key"]:
                issues.append((u, "canonical 指向不可索引页", SEV_MID,
                               f"canonical 目标 {r['canonical']} 本身不可索引"))
            if ckey and ckey != r["key"] and ckey not in link_targets:
                issues.append((u, "canonical 目标未被链接", SEV_LOW,
                               "canonical 指向的页面没有任何内链指向它"))

    # ---- 空锚文本 ----
    empty_anchor = conn.execute(
        "SELECT DISTINCT l.src_key FROM audit_links l JOIN audit_pages p "
        "ON p.run_id = l.run_id AND p.key = l.src_key "
        "WHERE l.run_id=? AND l.internal=1 AND TRIM(l.anchor) = ''", (run_id,)
    ).fetchall()
    for row in empty_anchor:
        issues.append((row[0], "内链无锚文本", SEV_LOW, "存在没有文字的链接，权重传递弱"))

    # ---- 非描述性锚文本（对齐 SF LinksFilterConfig）----
    rows_anchor = conn.execute(
        "SELECT l.src_key, l.dst_key, l.anchor FROM audit_links l "
        "WHERE l.run_id=? AND l.internal=1", (run_id,)
    ).fetchall()
    nd_hits: dict[str, list[str]] = {}
    for a in rows_anchor:
        if a["src_key"] == a["dst_key"]:
            continue                      # SF：跳过自引用链接
        norm = _anchor_norm(a["anchor"] or "")
        if norm and norm in NON_DESCRIPTIVE_ANCHORS_SET:
            nd_hits.setdefault(a["src_key"], []).append(norm)
    for src, words in nd_hits.items():
        uniq = sorted(set(words))
        issues.append((src, "非描述性锚文本", SEV_LOW,
                       f"{len(words)} 条内链的锚文本是“{'/'.join(uniq[:3])}”，不传递语义"))

    # ---- 目标页维度的锚文本质量（v6.18.0）----
    from . import anchors as anchor_mod
    anchor_rows = [{"src_key": r["src_key"], "dst_key": r["dst_key"],
                    "dst_url": r["dst_url"] or r["dst_key"], "anchor": r["anchor"] or ""}
                   for r in conn.execute(
        "SELECT l.src_key, l.dst_key, l.anchor, p.url AS dst_url FROM audit_links l "
        "LEFT JOIN audit_pages p ON p.run_id = l.run_id AND p.key = l.dst_key "
        "WHERE l.run_id=? AND l.internal=1", (run_id,))]
    for t in anchor_mod.stats(anchor_rows):
        if t["concentrated"]:
            anchor, count = t["top"][0]
            issues.append((t["dst_url"], "锚文本过度集中", SEV_LOW,
                           f"{t['total']} 条内链中有 {count} 条锚文本是“{anchor or '（空）'}”，"
                           f"占比 {round(count / t['total'] * 100)}%"))
        if t["all_generic"]:
            issues.append((t["dst_url"], "锚文本全是通用词", SEV_LOW,
                           f"{t['total']} 条内链的锚文本都是通用词，没有一条描述性文本"))

    if issues:
        conn.executemany(
            "INSERT INTO audit_issues (run_id, url, kind, severity, detail) VALUES (?,?,?,?,?)",
            [(run_id, u, k, s, d[:500]) for u, k, s, d in issues],
        )
    conn.commit()
    return summarize(issues)


def summarize(issues: Iterable[tuple[str, str, str, str]]) -> dict[str, Any]:
    counter: Counter[str] = Counter()
    severity: Counter[str] = Counter()
    for _url, kind, sev, _detail in issues:
        counter[kind] += 1
        severity[sev] += 1
    return {
        "total": sum(counter.values()),
        "by_kind": dict(counter.most_common()),
        "by_severity": dict(severity),
    }



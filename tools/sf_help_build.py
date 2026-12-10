import json
from pathlib import Path

zh = json.loads((Path(__file__).resolve().parents[1] / "tools/sf_issue_text_zh.json").read_text(encoding="utf-8"))
en = json.loads((Path(__file__).resolve().parents[1] / "tools/sf_issue_text.json").read_text(encoding="utf-8"))

MAP = {
 "服务器错误 (5xx)": "internal.server_error",
 "客户端错误 (4xx)": "internal.client_error",
 "页面无法访问": "internal.noresponse",
 "跳转链": "internal.redirect_chain",
 "noindex 页面被内链": "links.non_indexable_page_inlinks_only",
 "标题缺失": "missing_title",
 "H1 缺失": "missing_h1",
 "混合内容": "mixed_content",
 "多个 Canonical 标签": "multiple_canonical",
 "AMP 页面缺少 canonical": "amp_missing_canonical",
 "缺少 head 标签": "missing_head",
 "缺少 body 标签": "missing_body",
 "缺少 meta charset": "missing_invalid_meta_charset_tag",
 "缺少 meta viewport": "missing_invalid_meta_viewport_tag",
 "title 在 head 外": "title_outside_head",
 "canonical 在 head 外": "canonical_outside_head",
 "canonical 是相对路径": "canonical_is_relative",
 "canonical 含锚点": "canonical_contains_fragment",
 "canonical 指向不可索引页": "non_indexable_canonical",
 "canonical 目标未被链接": "canonical_unlinked",
 "canonical 指向外部": "canonical_mismatch",
 "分页成环": "pagination_loop",
 "分页顺序错误": "pagination_sequence_error",
 "分页状态码异常": "non_200_pagination_url",
 "分页未被链接": "unlinked_pagination_url",
 "分页序列异常": "multiple_pagination_urls",
 "分页缺少 rel next/prev": "pagination_url_not_in_anchor",
 "OG 图 404": "social_og_image_non_200",
 "OG 图相对路径": "social_og_image_relative",
 "OG 图超 5MB": "social_og_image_over_5mb",
 "OG 图尺寸不符": "social_og_image_incorrect_size",
 "OG 标签在 head 外": "social_og_outside_head",
 "OG 标题重复": "social_og_duplicate_title",
 "OG 描述重复": "social_og_duplicate_description",
 "缺少 OG 标签": "social_og_missing",
 "OG 标签不完整": "social_og_incomplete",
 "缺少 X 卡片": "social_x_missing",
 "X 卡片不完整": "social_x_incomplete",
 "跨域不安全链接": "unsafe_cross_origin_links",
 "JS 伪链接": "contains_javascript_links",
 "Sitemap 超体积": "xml_sitemap_over_size_limit",
 "Sitemap 超 URL 数": "xml_sitemap_with_over_url_limit",
 "Sitemap 孤岛 URL": "sitemap_orphan_urls",
 "Sitemap 含不可索引页": "non_indexable_urls_in_sitemap",
 "URL 出现在多个 Sitemap": "urls_in_multiple_sitemaps",
 "URL 不在 Sitemap": "urls_not_in_sitemap",
 "锚点失效": "broken_bookmark",
 "H1 里用图片 alt 顶替": "alt_text_in_h1",
 "正文含 JS 代码": "contains_javascript_content",
 "软 404 页面": "soft_404_pages",
 "表单不安全（HTTP）": "form_on_http_url",
 "被 Canonical 化": "canonicalised",
 "路径重复片段": "repetitive_path",
 "标题层级跳跃": "h2_non_sequential",
 "图片缺宽高属性": "images.missing_explicit_dimens",
 "标题重复": "duplicate_title",
 "标题过长": "long_title",
 "标题过短": "short_title",
 "描述缺失": "missing_description",
 "描述重复": "duplicate_description",
 "描述过长": "long_description",
 "描述过短": "short_description",
 "H1 多个": "multiple_h1",
 "H2 缺失": "missing_h2",
 "多个 title 标签": "multiple_titles",
 "标题与 H1 相同": "title_same_as_h1",
 "内容重复": "exact_duplicates",
 "内容近似重复": "near_duplicates",
 "跳转页面 (3xx)": "internal.redirection_3xx",
 "图片缺少 alt": "images.missing.alt.attribute",
 "页面体积过大": "html_doc_over_size_limit",
 "正文过少": "low_content",
 "结构化数据缺失": "missing_sd",
 "结构化数据错误": "sd_validation_errors",
 "URL 含参数": "parameters",
 "URL 含大写": "uppercase",
 "URL 过长": "over_x_chars",
 "URL 含下划线": "underscores",
 "URL 多斜杠": "multiple_slashes",
 "URL 含空格": "contains_space",
 "URL 含非 ASCII": "non_ascii_characters",
 "语言未声明": "axe.html_has_lang",
 "语言声明不符": "axe.html_lang_valid",
 "内链无锚文本": "links.no.anchor.text.outlinks",
 "移动视口缺失": "mobile.viewport_not_set",
 "表单控件缺少标签": "axe.label",
 "iframe 缺少标题": "axe.frame_title",
 "按钮无可读文本": "axe.button_name",
 "拼写错误": "spelling_errors",
 "可读性偏低": "readability_difficult",
 "占位文本（Lorem Ipsum）": "lorem_ipsum",
 "缺少 HSTS 头": "missing_hsts_header",
 "缺少 CSP 头": "missing_csp_header",
 "缺少 X-Frame-Options": "missing_x_frames_options_header",
 "缺少 X-Content-Type-Options": "missing_x_content_type_options_header",
 "缺少 Referrer-Policy": "missing_secure_referrer_policy_header",
 "noindex 指令": "directives_noindex",
 "nofollow 指令": "directives_nofollow",
 "none 指令": "directives_none",
 "nosnippet 指令": "directives_nosnippet",
  "noimageindex 指令": "directives_no_image_index",
 "notranslate 指令": "directives_no_translate",
 "noodp 指令": "directives_no_odp",
 "noydir 指令": "directives_no_ydir",
 "无法索引有效期指令": "directives_unavailable_after",
 "OG 图相对路径 ": "social_og_image_relative",
}

def clean(s: str) -> str:
    s = s.replace("\\'", "'").replace("\\n", "\n").replace("\\:", ":").replace("\\=", "=")
    return " ".join(s.split())

out, missing = {}, []
for kind, key in MAP.items():
    rec = zh.get(key) or {}
    desc = clean(rec.get("description", ""))
    tip = clean(rec.get("tip", ""))
    if not desc:
        missing.append((kind, key)); continue
    out[kind] = (desc, tip)

lines = ['"""Screaming Frog 官方问题说明（中文语言包逆向，逐条原样保留）。',
         '',
         '来源：ScreamingFrogSEOSpider.jar → translations/SeoSpider_zh.properties',
         '生成：tools/sf_help_build.py（勿手改）',
         '"""',
         'from __future__ import annotations',
         '',
         'HELP: dict[str, tuple[str, str]] = {']
for k, (d, t) in sorted(out.items()):
    lines.append(f"    {k!r}: ({d!r}, {t!r}),")
lines += ["}", "", "", "def help_for(kind: str) -> tuple[str, str]:", '    """返回 (说明, 修复建议)，未收录则返回空串。"""',
          "    return HELP.get(kind, (\"\", \"\"))", ""]
out_path = Path(__file__).resolve().parents[1] / "core/audit/sf_help.py"
out_path.write_text("\n".join(lines), encoding="utf-8")
print("mapped", len(out), "missing", len(missing))
for m in missing: print("  MISS", m)

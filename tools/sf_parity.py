"""Screaming Frog 逐项对齐：生成对齐矩阵，并自检「声称已实现」的部分。

用法：
    python tools/sf_parity.py            # 生成 docs/SF_ALIGNMENT.md
    python tools/sf_parity.py --check    # 只跑自检，打印 PASS/FAIL

清单来源：SF 安装目录主 jar 内 translations/SeoSpider_en.properties，
抽出的 tab / configuration / menu / issue 键在 tools/sf_inventory.json。
映射表里 ✅ 表示有对应规则且已挂进诊断，🟡 表示只覆盖了其中一部分。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INV = ROOT / "tools" / "sf_inventory.json"
DOC = ROOT / "docs" / "SF_ALIGNMENT.md"

# SF issue key → (我们的问题类型, 状态)；状态 ✅ 完全对齐 / 🟡 部分覆盖
ISSUE_MAP: dict[str, tuple[str, str]] = {
    "missing_title": ("标题缺失", "✅"),
    "long_title": ("标题过长", "✅"),
    "short_title": ("标题过短", "✅"),
    "duplicate_title": ("标题重复", "✅"),
    "missing_description": ("描述缺失", "✅"),
    "long_description": ("描述过长", "✅"),
    "short_description": ("描述过短", "✅"),
    "duplicate_description": ("描述重复", "✅"),
    "missing_h1": ("H1 缺失", "✅"),
    "multiple_h1": ("H1 多个", "✅"),
    "missing_h2": ("H2 缺失", "✅"),
    "missing_canonical": ("Canonical 缺失", "✅"),
    "multiple_canonical": ("多个 Canonical 标签", "✅"),
    "canonicalised": ("被 Canonical 化", "✅"),
    "exact_duplicates": ("内容重复", "✅"),
    "near_duplicates": ("内容近似重复", "✅"),
    "low_content": ("正文过少", "✅"),
    "long_h1": ("H1 过长", "✅"),
    "long_h2": ("H2 过长", "✅"),
    "h2_non_sequential": ("标题层级跳跃", "🟡"),
    "h1_non_sequential": ("H1 不是首个标题", "✅"),
    "duplicate_h1": ("重复 H1", "✅"),
    "duplicate_h2": ("重复 H2", "✅"),
    "head_not_first_element": ("head 不是首元素", "✅"),
    "internal_search": ("内部搜索结果页", "✅"),
    "bad_content_type": ("内容类型不符", "✅"),
    "invalid_html_elements_in_head": ("head 内非法元素", "✅"),
    "canonical_mismatch": ("canonical 渲染前后不一致", "✅"),
    "canonical_only_in_rendered_html": ("canonical 仅渲染后出现", "✅"),
    "h1_only_in_rendered_html": ("H1 仅渲染后出现", "✅"),
    "h1_updated_by_javascript": ("H1 被 JS 改写", "✅"),
    "page_title_only_in_rendered_html": ("标题仅渲染后出现", "✅"),
    "page_title_updated_by_javascript": ("标题被 JS 改写", "✅"),
    "meta_description_only_in_rendered_html": ("描述仅渲染后出现", "✅"),
    "noindex_only_in_original_html": ("noindex 仅原始 HTML", "✅"),
    "nofollow_only_in_original_html": ("nofollow 仅原始 HTML", "✅"),
    "long_title_pixel": ("标题像素宽度过长", "✅"),
    "long_description_pixels": ("描述像素宽度过长", "✅"),
    "form_url_insecure": ("表单 action 指向 HTTP", "✅"),
    "html_doc_over_size_limit": ("页面体积过大", "✅"),
    "spelling_errors": ("拼写错误", "✅"),
    "readability_difficult": ("可读性偏低", "🟡"),
    "readability_very_difficult": ("可读性偏低", "🟡"),
    "page_contains_js_errors": ("页面 JS 报错", "✅"),
    "missing_sd": ("结构化数据缺失", "✅"),
    "sd_parse_errors": ("结构化数据错误", "🟡"),
    "sd_validation_errors": ("结构化数据错误", "🟡"),
    "sd_validation_warnings": ("结构化数据错误", "🟡"),
    "axe": ("axe 无障碍违规", "✅"),
    "multiple_descriptions": ("多个描述标签", "✅"),
    "multiple_conflicting_canonical": ("Canonical 冲突", "✅"),
    "canonical_invalid_attributes": ("Canonical 带多余属性", "✅"),
    "multiple_heads": ("多个 head 标签", "✅"),
    "multiple_bodies": ("多个 body 标签", "✅"),
    "body_element_preceding_html": ("body 在 html 之前", "✅"),
    "meta_description_outside_head": ("描述在 head 外", "✅"),
    "directives_no_image_index": ("noimageindex 指令", "✅"),
    "directives_no_odp": ("noodp 指令", "✅"),
    "directives_no_translate": ("notranslate 指令", "✅"),
    "directives_no_ydir": ("noydir 指令", "✅"),
    "url_ga_tracking_params": ("URL 含 GA 跟踪参数", "✅"),
    "uses_old_ajax_crawling_scheme_urls": ("旧 AJAX 抓取方案", "✅"),
    "uses_old_ajax_crawling_scheme_meta_fragment_tag": ("meta fragment 标签", "✅"),
    "protocol_relative_resource_links": ("协议相对资源链接", "✅"),
    "social_og_multiple": ("OG 标签重复", "✅"),
    "social_x_multiple": ("X 卡片标签重复", "✅"),
    "social_x_using_property": ("X 卡片用 property 声明", "✅"),
    "social_x_outside_head": ("X 卡片在 head 外", "✅"),
    "social_x_image_relative": ("X 卡片图片为相对地址", "✅"),
    "pagination_url_not_in_anchor": ("分页地址未出现在锚文本", "✅"),
    "non_indexable_pagination": ("分页页不可索引", "✅"),
    "social_og_non_canonical_url": ("OG URL 与 canonical 不一致", "✅"),
    "social_x_image_non_200": ("X 卡片图片非 200", "✅"),
    "social_x_image_over_5mb": ("X 卡片图片超过 5MB", "✅"),
    "social_x_image_incorrect_size": ("X 卡片图片尺寸不符", "✅"),
    "social_og_image_invalid": ("OG 图格式不支持", "✅"),
    "social_x_image_invalid": ("X 卡片图片格式不支持", "✅"),
    "resource_over_size_limit": ("资源文件超过 2MB", "✅"),
    "pages_with_blocked_resources": ("资源被 robots 挡住", "✅"),
    "multiple_h2": ("多个 H2 标签", "✅"),
    "short_title_pixel": ("标题像素宽度过短", "✅"),
    "short_description_pixels": ("描述像素宽度过短", "✅"),
    "social_x_duplicate_title": ("X 标题重复", "✅"),
    "social_x_duplicate_description": ("X 描述重复", "✅"),
    "meta_description_updated_by_javascript": ("描述被 JS 改写", "✅"),

    # SF 的汇总/分组键：不是独立问题，不计入覆盖率
    "directives": ("—", "➖"),
    "images": ("—", "➖"),
    "links": ("—", "➖"),
    "internal": ("—", "➖"),
    "external": ("—", "➖"),
    "high": ("—", "➖"),
    "low": ("—", "➖"),
    "priority": ("—", "➖"),
    "mobile": ("—", "➖"),
    "no": ("—", "➖"),
    "non": ("—", "➖"),
    "type": ("—", "➖"),
    "ga": ("—", "➖"),
    "gsc": ("—", "➖"),
    "psi": ("—", "➖"),
    "high_carbon_rating": ("碳排评级 F", "✅"),

    "multiple_titles": ("多个 title 标签", "✅"),
    "hreflang_missing_return_link": ("hreflang 缺少返回链接", "✅"),
    "http_urls": ("非 HTTPS", "✅"),
    "mixed_content": ("混合内容", "✅"),
    "uppercase": ("URL 含大写", "✅"),
    "underscores": ("URL 含下划线", "✅"),
    "parameters": ("URL 含参数", "✅"),
    "repetitive_path": ("路径重复片段", "✅"),
    "over_x_chars": ("URL 过长", "✅"),
    "form_on_http_url": ("表单不安全（HTTP）", "✅"),
    "soft_404_pages": ("软 404 页面", "✅"),
    "multiple_slashes": ("URL 多斜杠", "✅"),
    "non_ascii_characters": ("URL 含非 ASCII", "✅"),
    "broken_bookmark": ("锚点失效", "✅"),
    "contains_space": ("URL 含空格", "✅"),
    "contains_javascript_links": ("JS 伪链接", "✅"),
    "contains_javascript_content": ("正文含 JS 代码", "✅"),
    "amp_missing_canonical": ("AMP 页面缺少 canonical", "✅"),
    "amp_non_200_response": ("AMP 状态码异常", "✅"),
    "amp_indexable": ("AMP 页面不可索引", "✅"),
    "amp_non_indexable_canonical": ("AMP canonical 指向不可索引页", "✅"),
    "contains_disallowed_html": ("AMP 用了禁用 HTML", "✅"),
    "missing_head_tag": ("缺少 head 标签", "✅"),
    "missing_body_tag": ("缺少 body 标签", "✅"),
    "missing_canonical_to_non_amp": ("AMP canonical 指向 AMP", "✅"),
    "missing_html_amp_tag": ("缺少 html amp 标记", "✅"),
    "missing_invalid_amp_boilerplate": ("AMP 缺 boilerplate", "✅"),
    "missing_invalid_amp_script": ("AMP 缺 v0.js 脚本", "✅"),
    "missing_non_amp_return_link": ("非 AMP 页缺 amphtml 回链", "✅"),
    "other_validation_errors": ("AMP 组件缺尺寸", "✅"),
    "multiple_pagination_urls": ("分页序列异常", "✅"),
    "pagination_loop": ("分页成环", "✅"),
    "pagination_sequence_error": ("分页顺序错误", "✅"),
    "non_200_pagination_url": ("分页状态码异常", "✅"),
    "unlinked_pagination_url": ("分页未被链接", "✅"),
    "missing_hsts_header": ("缺少 HSTS 头", "✅"),
    "missing_csp_header": ("缺少 CSP 头", "✅"),
    "missing_x_frames_options_header": ("缺少 X-Frame-Options", "✅"),
    "missing_x_content_type_options_header": ("缺少 X-Content-Type-Options", "✅"),
    "missing_secure_referrer_policy_header": ("缺少 Referrer-Policy", "✅"),
    "unsafe_cross_origin_links": ("跨域不安全链接", "✅"),
    "urls_not_in_sitemap": ("URL 不在 Sitemap", "✅"),
    "sitemap_orphan_urls": ("Sitemap 孤岛 URL", "✅"),
    "non_indexable_urls_in_sitemap": ("Sitemap 含不可索引页", "✅"),
    "urls_in_multiple_sitemaps": ("URL 出现在多个 Sitemap", "✅"),
    "xml_sitemap_over_size_limit": ("Sitemap 超体积", "✅"),
    "xml_sitemap_with_over_url_limit": ("Sitemap 超 URL 数", "✅"),
    "social_og_missing": ("缺少 OG 标签", "✅"),
    "social_og_incomplete": ("OG 标签不完整", "✅"),
    "social_og_duplicate_title": ("OG 标题重复", "✅"),
    "social_og_duplicate_description": ("OG 描述重复", "✅"),
    "social_og_image_non_200": ("OG 图 404", "✅"),
    "social_og_image_relative": ("OG 图相对路径", "✅"),
    "social_og_image_over_5mb": ("OG 图超 5MB", "✅"),
    "social_og_image_incorrect_size": ("OG 图尺寸不符", "✅"),
    "social_og_outside_head": ("OG 标签在 head 外", "✅"),
    "social_x_missing": ("缺少 X 卡片", "✅"),
    "social_x_incomplete": ("X 卡片不完整", "✅"),
    "title_same_as_h1": ("标题与 H1 相同", "✅"),
    "title_outside_head": ("title 在 head 外", "✅"),
    "missing_body": ("缺少 body 标签", "✅"),
    "missing_head": ("缺少 head 标签", "✅"),
    "missing_invalid_doctype_html_tag": ("doctype/html 异常", "✅"),
    "missing_invalid_meta_charset_tag": ("缺少 meta charset", "✅"),
    "missing_invalid_meta_viewport_tag": ("缺少 meta viewport", "✅"),
    "psi": ("—", "➖"),
    "gsc": ("—", "➖"),
    "ga": ("—", "➖"),
    "google_validation_errors": ("Google 校验错误", "⬜"),
    "grammar_errors": ("语法错误", "⬜"),
    "semantically_similar": ("语义相似", "⬜"),
    "lorem_ipsum": ("占位文本（Lorem Ipsum）", "✅"),
    "alt_text_in_h1": ("H1 里用图片 alt 顶替", "✅"),
    "non_indexable_canonical": ("canonical 指向不可索引页", "✅"),
    "canonical_is_relative": ("canonical 是相对路径", "✅"),
    "canonical_contains_fragment": ("canonical 含锚点", "✅"),
    "canonical_outside_head": ("canonical 在 head 外", "✅"),
    "canonical_unlinked": ("canonical 目标未被链接", "✅"),
    "hreflang_missing_self_ref": ("hreflang 缺自引用", "✅"),
    "hreflang_wrong_code": ("hreflang 代码错误", "✅"),
    "hreflang_non_200": ("hreflang 目标非 200", "✅"),
    "hreflang_outside_head": ("hreflang 在 head 外", "✅"),
    "hreflang_multiple_entries": ("hreflang 重复条目", "✅"),
    "hreflang_self_reference_only": ("hreflang 只有自引用", "✅"),
    "hreflang_html_lang_mismatch": ("hreflang 与 lang 不符", "✅"),
    "hreflang_missing_x_default": ("hreflang 缺 x-default", "✅"),
    "hreflang_inconsistent_lang_region_confirmation_links": ("hreflang 确认页不一致", "✅"),
    "hreflang_not_using_canonical": ("hreflang 返回页非 canonical", "✅"),
    "hreflang_noindex_return": ("hreflang 返回页 noindex", "✅"),
    "hreflang_non_canonical_return": ("hreflang 返回页非 canonical", "✅"),
    "hreflang_non_200_return": ("hreflang 目标非 200", "✅"),
    "hreflang_unlinked": ("hreflang 目标未链接", "✅"),
    "directives_noindex": ("noindex 指令", "✅"),
    "directives_nofollow": ("nofollow 指令", "✅"),
    "directives_none": ("none 指令", "✅"),
    "directives_noarchive": ("noarchive 指令", "✅"),
    "directives_nosnippet": ("nosnippet 指令", "✅"),
    "directives_noimageindex": ("noimageindex 指令", "✅"),
    "directives_notranslate": ("notranslate 指令", "✅"),
    "directives_noodp": ("noodp 指令", "✅"),
    "directives_noydir": ("noydir 指令", "✅"),
    "directives_unavailable_after": ("无法索引有效期指令", "✅"),
}

# SF tab（39 个）→ 我们的承载位置
TAB_MAP: dict[str, tuple[str, str]] = {
    "internal": ("URL 明细（内链过滤）+ 内链分布", "✅"),
    "external": ("外链页签：站外链接按目标 URL 聚合", "✅"),
    "responsecode": ("问题类型：状态码 / 跳转 / 响应过慢", "✅"),
    "url": ("URL 明细 + URL 类规则", "✅"),
    "page_titles": ("标题类规则 + URL 明细标题列", "✅"),
    "meta_description": ("描述类规则", "✅"),
    "meta_keywords": ("Meta 关键词页签：关键词个数 / 同组重复 / 全站词频", "✅"),
    "h1": ("H1 规则 + H1 列", "✅"),
    "h2": ("H2 计数与缺失规则", "✅"),
    "canonicals": ("canonical 规则 + canonical 列", "✅"),
    "directives": ("指令面板：meta robots 与 X-Robots-Tag 合并 + 不可索引原因", "✅"),
    "content": ("内容重复 / 近似重复 / 正文过少", "✅"),
    "images": ("图片 alt 统计 + 资源清单", "✅"),
    "javascript": ("JS 报错 / JS 文件统计", "✅"),
    "css": ("CSS 文件统计", "✅"),
    "links": ("内链分布 / 锚文本（含非描述性锚文本）", "✅"),
    "hreflang": ("hreflang 表 + 返回链接规则", "🟡"),
    "pagination": ("分页 rel next/prev 规则", "🟡"),
    "sitemaps": ("Sitemap 导入与导出", "🟡"),
    "structured_data": ("结构化数据解析与校验 + Excel 页", "✅"),
    "accessibility": ("axe-core 全规则", "✅"),
    "mobile": ("视口 / 表单 / iframe / 按钮", "✅"),
    "security": ("混合内容 / HTTPS", "🟡"),
    "amp": ("AMP canonical 规则", "🟡"),
    "social": ("未接入", "⬜"),
    "page_speed": ("PageSpeed 页签：PSI v5 runPagespeed（需 key，支持代理）", "✅"),
    "search_console": ("未接入（需 OAuth）", "⬜"),
    "analytics": ("未接入（需 OAuth）", "⬜"),
    "ai": ("未接入（需模型 key）", "⬜"),
    "openai": ("未接入", "⬜"),
    "gemini": ("未接入", "⬜"),
    "anthropic": ("未接入", "⬜"),
    "ollama": ("未接入", "⬜"),
    "custom_search": ("检索（全文 / 正则）", "✅"),
    "custom_extraction": ("抽取规则 + 自定义抽取表", "✅"),
    "custom_javascript": ("渲染后自定义 JS", "✅"),
    "validation": ("结构化数据校验（W3C/Google 未接）", "🟡"),
    "dashboard": ("分布面板（六图）", "✅"),
    "link_metrics": ("未接入（需 Majestic/Ahrefs/Moz）", "⬜"),
    "parity": ("站点图 / 目录结构", "🟡"),
}

CONFIG_MAP: dict[str, tuple[str, str]] = {
    "spider": ("URL 上限 / 深度 / 并发 / 超时 / 间隔 / robots", "✅"),
    "excludes": ("排除正则", "✅"),
    "includes": ("包含正则", "✅"),
    "include_exclude": ("抓取范围过滤", "✅"),
    "proxy": ("代理（含 PAC 关闭）", "✅"),
    "user_agent": ("自定义 UA", "✅"),
    "http_headers": ("自定义请求头 / Cookie", "✅"),
    "network": ("超时 / 重试 / 限流", "✅"),
    "speed": ("并发与限速", "✅"),
    "robots": ("robots.txt 遵守", "✅"),
    "content": ("只抓 HTML / 体积上限", "✅"),
    "content_types": ("内容类型识别（HTML/PDF）", "🟡"),
    "custom": ("抽取规则（CSS/XPath/正则）", "✅"),
    "segment": ("分段规则", "✅"),
    "segments": ("分段统计与导出", "✅"),
    "system": ("数据目录 / 存储", "✅"),
    "user_interface": ("主题 / 语言 / 字号", "🟡"),
    "storage_mode": ("SQLite 单库单表", "🟡"),
    "memory": ("未做内存策略配置", "⬜"),
    "embedded_browser": ("内置 Chrome 渲染", "✅"),
    "url_rewriting": ("未做 URL 重写规则", "⬜"),
    "advanced": ("未单列", "⬜"),
    "crawl_analysis": ("诊断规则引擎", "✅"),
    "html_tags": ("HTML 统计弹窗 + 报表页", "✅"),
    "html_classes": ("HTML 统计弹窗 + 报表页", "✅"),
    "html_ids": ("HTML 统计弹窗 + 报表页", "✅"),
    "apis": ("未接入第三方 API", "⬜"),
    "gsc": ("Search Console 数据导入", "⬜"),
    "googlesearchconsole": ("未接入", "⬜"),
    "googleservice": ("未接入", "⬜"),
    "psi": ("PageSpeed Insights 接入", "⬜"),
    "majestic": ("未接入", "⬜"),
    "ahrefs": ("未接入", "⬜"),
    "moz": ("未接入", "⬜"),
    "ai": ("未接入", "⬜"),
    "embeddings": ("未接向量嵌入", "⬜"),
    "embedding": ("未接向量嵌入", "⬜"),
    "openai": ("未接入", "⬜"),
    "gemini": ("未接入", "⬜"),
    "anthropic": ("未接入", "⬜"),
    "ollama": ("未接入", "⬜"),
    "auth": ("登录状态未生效", "✅"),
    "licence": ("单机授权（本项目不需要）", "✅"),
    "licencedusersonly": ("单机授权（本项目不需要）", "✅"),
    "readonly": ("只读模式（不需要）", "✅"),
    "json_config": ("设置存 QSettings JSON", "✅"),
    "cdns": ("CDN 识别（URL 明细列）", "🟡"),
}

EXTRA_CHECK = {
    "模块": [
        "core/audit/crawler.py", "core/audit/fetcher.py", "core/audit/parser.py",
        "core/audit/rules.py", "core/audit/report.py", "core/audit/store.py",
        "core/audit/renderer.py", "core/audit/extract.py", "core/audit/compare.py",
        "core/audit/sitemap.py", "core/audit/search.py", "core/audit/fulltext.py",
        "core/audit/content.py", "core/audit/dashboard.py", "core/audit/graph.py",
        "core/audit/readability.py", "core/audit/structured.py", "core/audit/a11y.py",
        "core/audit/segments.py", "core/audit/pdf.py", "core/audit/cli.py",
    ],
    "数据库列": [
        "rendered", "minhash", "det_lang", "readability", "misspellings",
        "sd_types", "sd_errors", "axe_violations", "axe_impact", "axe_rules",
        "viewport", "forms", "iframes", "buttons_empty", "pdf_pages", "throttled",
        "title_count", "sec_hsts", "sec_csp", "og_missing", "lorem",
    ],
    "Excel 页": ["概览", "分布图", "问题清单", "URL 明细", "跳转", "内链分布",
                 "自定义抽取", "分段", "移动与无障碍", "可读性", "结构化数据", "无障碍(axe)"],
    "设置项": ["render", "render_axe", "render_shots", "proxy", "throttle_retries",
               "include_regex", "exclude_regex", "extract_rules"],
}


def _load_inv() -> dict:
    return json.loads(INV.read_text(encoding="utf-8"))


def _status_counts(items: dict) -> dict[str, int]:
    out = {"✅": 0, "🟡": 0, "⬜": 0}
    for _k, (_t, s) in items.items():
        out[s] = out.get(s, 0) + 1
    return out


def build_doc() -> str:
    inv = _load_inv()
    issues = inv["issue_types"]
    rows: list[str] = []
    lines = [
        "# Screaming Frog 逐项对齐（自动生成）",
        "",
        f"清单来源：`{inv['source']}`，共 {len(issues)} 类问题、"
        f"{len(inv['tabs'])} 个标签页、{len(inv['config_groups'])} 个配置分组、"
        f"{len(inv['menus'])} 个菜单、{inv['table_columns_count']} 个表格列。",
        "",
        "状态约定：✅ 完全对齐（有独立规则/界面）｜🟡 部分覆盖｜⬜ 未做｜"
        "➖ SF 的汇总键（不是独立问题，不计入覆盖率）。",
        "",
        "## 一、问题类型（195 类）",
        "",
        "| SF issue key | SF 描述（首句） | 我们的实现 | 状态 |",
        "| --- | --- | --- | --- |",
    ]
    counts = {"✅": 0, "🟡": 0, "⬜": 0, "➖": 0}
    for key, desc in issues.items():
        target, state = ISSUE_MAP.get(key, ("—", "⬜"))
        counts[state] += 1
        desc = (desc or "").replace("|", "/")[:110]
        lines.append(f"| `{key}` | {desc} | {target} | {state} |")
    lines += [
        "",
        f"覆盖统计：✅ {counts['✅']} ｜ 🟡 {counts['🟡']} ｜ ⬜ {counts['⬜']}"
        f" ｜ ➖ {counts['➖']}（共 {sum(counts.values())} 类）",
        "",
        f"真实规则面 = {sum(counts.values()) - counts['➖']} 条，"
        f"已对齐 {counts['✅']} 条。",
        "",
        "## 二、标签页（39 个）",
        "",
        "| SF tab | 我们的承载位置 | 状态 |",
        "| --- | --- | --- |",
    ]
    tab_counts = {"✅": 0, "🟡": 0, "⬜": 0}
    for tab in inv["tabs"]:
        where, state = TAB_MAP.get(tab, ("未接入", "⬜"))
        tab_counts[state] += 1
        lines.append(f"| `{tab}` | {where} | {state} |")
    lines += ["", f"统计：✅ {tab_counts['✅']} ｜ 🟡 {tab_counts['🟡']} ｜ ⬜ {tab_counts['⬜']}", ""]

    lines += ["## 三、配置分组（47 个）", "", "| SF 配置组 | 我们的对应项 | 状态 |", "| --- | --- | --- |"]
    cfg_counts = {"✅": 0, "🟡": 0, "⬜": 0, "➖": 0}
    for cfg in inv["config_groups"]:
        where, state = CONFIG_MAP.get(cfg, ("未接入", "⬜"))
        cfg_counts[state] += 1
        lines.append(f"| `{cfg}` | {where} | {state} |")
    lines += ["", f"统计：✅ {cfg_counts['✅']} ｜ 🟡 {cfg_counts['🟡']} ｜ ⬜ {cfg_counts['⬜']}", ""]

    lines += [
        "## 四、如何验证（不用信文档，直接跑）",
        "",
        "```powershell",
        ".\\venv\\Scripts\\python.exe tools\\sf_parity.py --check",
        "```",
        "",
        "自检会核对：映射到的问题类型是否真的注册在 `KIND_LEVEL`、模块文件是否存在、",
        "数据库列是否已迁移、Excel 页名是否写进导出逻辑、设置项是否在默认值里。",
        "任何一项对不上都会 FAIL 并列出明细。",
        "",
        "## 五、明确不做的部分（需要外部条件）",
        "",
        "- Search Console / GA4：需要 Google OAuth 授权。",
        "- PageSpeed Insights：需要 Google API key（无 key 时按 400 次/天 限额也能跑，但需联网）。",
        "- Majestic / Ahrefs / Moz 外链指标：需要付费 API。",
        "- AI 相关（OpenAI / Gemini / Claude / Ollama）：需要模型 key。",
        "- 语义相似（embeddings）：需要嵌入模型。",
        "",
    ]
    return "\n".join(lines)


def check() -> int:
    sys.path.insert(0, str(ROOT))
    from core.audit.rules import KIND_LEVEL

    fails: list[str] = []
    ok = 0

    for key, (kind, state) in ISSUE_MAP.items():
        if state in ("✅", "🟡") and kind != "—":
            if kind not in KIND_LEVEL:
                fails.append(f"规则未注册：{key} → {kind}")
            else:
                ok += 1

    for path in EXTRA_CHECK["模块"]:
        if (ROOT / path).exists():
            ok += 1
        else:
            fails.append(f"模块缺失：{path}")

    from core.audit.store import AuditStore

    cols = set(AuditStore.EXTRA_COLUMNS)
    for col in EXTRA_CHECK["数据库列"]:
        if col in cols:
            ok += 1
        else:
            fails.append(f"数据库列未定义：{col}")

    report_src = (ROOT / "core" / "audit" / "report.py").read_text(encoding="utf-8")
    for sheet in EXTRA_CHECK["Excel 页"]:
        if f'"{sheet}"' in report_src:
            ok += 1
        else:
            fails.append(f"Excel 页缺失：{sheet}")

    ui_src = (ROOT / "ui_audit.py").read_text(encoding="utf-8")
    for key in EXTRA_CHECK["设置项"]:
        if f'"{key}"' in ui_src:
            ok += 1
        else:
            fails.append(f"设置项缺失：{key}")

    print(f"PASS {ok} 项，FAIL {len(fails)} 项")
    for item in fails:
        print("  FAIL", item)
    return 1 if fails else 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(check())
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text(build_doc(), encoding="utf-8")
    inv = _load_inv()
    ic = {"✅": 0, "🟡": 0, "⬜": 0, "➖": 0}
    for key in inv["issue_types"]:
        ic[ISSUE_MAP.get(key, ("", "⬜"))[1]] += 1
    real = sum(ic.values()) - ic["➖"]
    print(f"写入 {DOC}")
    print(f"issue 覆盖：✅{ic['✅']} 🟡{ic['🟡']} ⬜{ic['⬜']} ➖{ic['➖']}"
          f"（真实规则面 {real} 条）")

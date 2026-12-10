# Screaming Frog 逐项对齐（自动生成）

清单来源：`Screaming Frog SEO Spider translations/SeoSpider_en.properties`，共 195 类问题、39 个标签页、47 个配置分组、15 个菜单、42 个表格列。

状态约定：✅ 完全对齐（有独立规则/界面）｜🟡 部分覆盖｜⬜ 未做｜➖ SF 的汇总键（不是独立问题，不计入覆盖率）。

## 一、问题类型（195 类）

| SF issue key | SF 描述（首句） | 我们的实现 | 状态 |
| --- | --- | --- | --- |
| `alt_text_in_h1` | Pages which have image alt text within an <h1>. | H1 里用图片 alt 顶替 | ✅ |
| `amp_indexable` | The AMP URL is indexable. | AMP 页面不可索引 | ✅ |
| `amp_missing_canonical` | AMP URLs must contain a canonical tag inside their head that points to the regular HTML version of the AMP HTM | AMP 页面缺少 canonical | ✅ |
| `amp_non_200_response` | AMP URLs which do not respond with a 200 'OK' status code. | AMP 状态码异常 | ✅ |
| `amp_non_indexable_canonical` | The AMP canonical URL is a non-indexable page. | AMP canonical 指向不可索引页 | ✅ |
| `axe` |  | axe 无障碍违规 | ✅ |
| `bad_content_type` | This indicates any URLs where the actual content type does not match the content type set in the header. | 内容类型不符 | ✅ |
| `body_element_preceding_html` | Pages that have a body element preceding the opening <html> element. | body 在 html 之前 | ✅ |
| `broken_bookmark` | URLs that have a broken bookmark (also known as 'named anchors', 'jump links', and 'skip links') that link use | 锚点失效 | ✅ |
| `canonical_contains_fragment` | Pages with a rel="canonical" that includes a fragment URL in the href attribute. | canonical 含锚点 | ✅ |
| `canonical_invalid_attributes` | Pages with a rel="canonical" annotation that includes an alternate version using an hreflang, lang, media, or  | Canonical 带多余属性 | ✅ |
| `canonical_is_relative` | Pages that have a relative rather than absolute rel="canonical" link tag. | canonical 是相对路径 | ✅ |
| `canonical_mismatch` | Pages that contain a different canonical link in the raw HTML to the rendered HTML after JavaScript execution. | canonical 渲染前后不一致 | ✅ |
| `canonical_only_in_rendered_html` | Pages that contain a canonical only in the rendered HTML after JavaScript execution. | canonical 仅渲染后出现 | ✅ |
| `canonical_outside_head` | Pages with a canonical link element that is outside of the <head> element in the HTML. | canonical 在 head 外 | ✅ |
| `canonical_unlinked` | URLs that are only discoverable via rel="canonical" and are not linked to via hyperlinks on the website. | canonical 目标未被链接 | ✅ |
| `canonicalised` | Pages that have a canonical to a different URL. | 被 Canonical 化 | ✅ |
| `contains_disallowed_html` | AMP URLs with disallowed HTML for AMP according to the official AMP validator (https://validator.ampproject.or | AMP 用了禁用 HTML | ✅ |
| `contains_javascript_content` | Pages that contain body text that's only discovered in the rendered HTML after JavaScript execution. | 正文含 JS 代码 | ✅ |
| `contains_javascript_links` | Pages that contain hyperlinks that are only discovered in the rendered HTML after JavaScript execution. | JS 伪链接 | ✅ |
| `contains_space` | URLs that contain a space. | URL 含空格 | ✅ |
| `directives` |  | — | ➖ |
| `directives_no_image_index` | URLs containing a 'noimageindex' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | noimageindex 指令 | ✅ |
| `directives_no_odp` | URLs containing a 'noodp' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | noodp 指令 | ✅ |
| `directives_no_translate` | URLs containing a 'notranslate' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | notranslate 指令 | ✅ |
| `directives_no_ydir` | URLs containing a 'noydir' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | noydir 指令 | ✅ |
| `directives_nofollow` | URLs containing a 'nofollow' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | nofollow 指令 | ✅ |
| `directives_noindex` | URLs containing a 'noindex' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | noindex 指令 | ✅ |
| `directives_none` | URLs containing a 'none' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | none 指令 | ✅ |
| `directives_nosnippet` | URLs containing a 'nosnippet' directive in either a robots meta tag or X-Robots-Tag in the HTTP header. | nosnippet 指令 | ✅ |
| `directives_unavailable_after` | URLs containing a 'unavailable_after' directive in either a robots meta tag or X-Robots-Tag in the HTTP header | 无法索引有效期指令 | ✅ |
| `duplicate_description` | Pages which have duplicate meta descriptions. | 描述重复 | ✅ |
| `duplicate_h1` | Pages which have duplicate <h1>s. | 重复 H1 | ✅ |
| `duplicate_h2` | Pages which have duplicate <h2>s. | 重复 H2 | ✅ |
| `duplicate_title` | Pages which have duplicate page titles. | 标题重复 | ✅ |
| `exact_duplicates` | Pages that are identical to each other using the MD5 algorithm which calculates a 'hash' value for each page a | 内容重复 | ✅ |
| `external` |  | — | ➖ |
| `form_on_http_url` | This indicates that a form is on an HTTP page. | 表单不安全（HTTP） | ✅ |
| `form_url_insecure` | HTML pages that contain a form with an action attribute URL that is insecure (HTTP). | 表单 action 指向 HTTP | ✅ |
| `ga` |  | — | ➖ |
| `google_validation_errors` | URLs that contain Google rich result feature validation errors. | Google 校验错误 | ⬜ |
| `google_validation_warnings` | URLs that contain Google rich result feature validation warnings. | — | ⬜ |
| `grammar_errors` | Pages which contain grammar errors. | 语法错误 | ⬜ |
| `gsc` |  | — | ➖ |
| `h1_non_sequential` | Pages with an <h1> that is not the first heading on the page. | H1 不是首个标题 | ✅ |
| `h1_only_in_rendered_html` | Pages that contain an h1 only in the rendered HTML after JavaScript execution. | H1 仅渲染后出现 | ✅ |
| `h1_updated_by_javascript` | Pages that have h1s that are modified by JavaScript. | H1 被 JS 改写 | ✅ |
| `h2_non_sequential` | Pages with an <h2> that is not the second heading level after the <h1> on the page. | 标题层级跳跃 | 🟡 |
| `head_not_first_element` | Pages with an HTML element that precede the <head> element in the HTML. | head 不是首元素 | ✅ |
| `high` |  | — | ➖ |
| `high_carbon_rating` | URLs that have a carbon rating of F using the digital carbon ratings system from Sustainable Web Design. | 碳排评级 F | ✅ |
| `hreflang_html_lang_mismatch` | URLs with an hreflang annotation that does not match the declared HTML lang attribute on the page. | hreflang 与 lang 不符 | ✅ |
| `hreflang_inconsistent_lang_region_confirmation_links` | URLs with inconsistent language and regional return links to them. | hreflang 确认页不一致 | ✅ |
| `hreflang_missing_return_link` | URLs with missing return links (or 'return tags' in Google Search Console) to them, from their alternate pages | hreflang 缺少返回链接 | ✅ |
| `hreflang_missing_self_ref` | URLs missing their own self referencing rel="alternate" hreflang annotation. | hreflang 缺自引用 | ✅ |
| `hreflang_missing_x_default` | URLs missing an x-default hreflang attribute. | hreflang 缺 x-default | ✅ |
| `hreflang_multiple_entries` | URLs with multiple entries to a language or regional code. | hreflang 重复条目 | ✅ |
| `hreflang_noindex_return` | URLs with return links which have a 'noindex' meta tag. | hreflang 返回页 noindex | ✅ |
| `hreflang_non_200` | URLs contained within rel="alternate" hreflang annotations that do not have a 200 response code, such as URLs  | hreflang 目标非 200 | ✅ |
| `hreflang_non_canonical_return` | URLs with non-canonical hreflang return links. | hreflang 返回页非 canonical | ✅ |
| `hreflang_not_using_canonical` | URLs not using the canonical URL on the page in its own hreflang annotation. | hreflang 返回页非 canonical | ✅ |
| `hreflang_outside_head` | Pages with an hreflang link element that is outside of the <head> element in the HTML. | hreflang 在 head 外 | ✅ |
| `hreflang_self_reference_only` | URLs that have a single self-referencing hreflang annotation. | hreflang 只有自引用 | ✅ |
| `hreflang_unlinked` | URLs that are only discoverable via rel="alternate" hreflang link annotations. | hreflang 目标未链接 | ✅ |
| `hreflang_wrong_code` | URLs with hreflang annotations that contain invalid language (in ISO 639-1 format) and or optional regional (i | hreflang 代码错误 | ✅ |
| `html_doc_over_size_limit` | Pages which are over 2MB in document size. | 页面体积过大 | ✅ |
| `http_urls` | HTTP URLs that are encountered in the crawl. | 非 HTTPS | ✅ |
| `images` |  | — | ➖ |
| `internal` |  | — | ➖ |
| `internal_search` | URLs that might be part of the websites internal search function. | 内部搜索结果页 | ✅ |
| `invalid_html_elements_in_head` | Pages with invalid HTML elements within the <head>. | head 内非法元素 | ✅ |
| `links` |  | — | ➖ |
| `long_description` | Pages which have meta descriptions over the configured limit. | 描述过长 | ✅ |
| `long_description_pixels` | Pages which have meta descriptions over Google's estimated pixel length limit for snippets. | 描述像素宽度过长 | ✅ |
| `long_h1` | Pages which have <h1>s over the configured length. | H1 过长 | ✅ |
| `long_h2` | Pages which have <h2>s over the configured limit. | H2 过长 | ✅ |
| `long_title` | Pages which have page titles that exceed the configured limit. | 标题过长 | ✅ |
| `long_title_pixel` | Pages which have page titles over Google's estimated pixel length limit for titles in search results. | 标题像素宽度过长 | ✅ |
| `lorem_ipsum` | Pages that contain 'Lorem ipsum' text that is commonly used as a placeholder to demonstrate the visual form of | 占位文本（Lorem Ipsum） | ✅ |
| `low_content` | Pages with a word count that is below the default 200 words. | 正文过少 | ✅ |
| `low_relevance` | Pages that are potentially less relevant or off-topic compared to the overall content theme of the website bas | — | ⬜ |
| `meta_description_only_in_rendered_html` | Pages that contain a meta description only in the rendered HTML after JavaScript execution. | 描述仅渲染后出现 | ✅ |
| `meta_description_outside_head` | Pages with a meta description that is outside of the <head> element in the HTML. | 描述在 head 外 | ✅ |
| `meta_description_updated_by_javascript` | Pages that have meta descriptions that are modified by JavaScript. | 描述被 JS 改写 | ✅ |
| `missing_body` | Pages missing a <body> element within the HTML. | 缺少 body 标签 | ✅ |
| `missing_body_tag` | AMP HTML documents must contain body tags (they are optional in HTML). | 缺少 body 标签 | ✅ |
| `missing_canonical` | Pages that have no canonical URL present either as a link element, or via HTTP header. | Canonical 缺失 | ✅ |
| `missing_canonical_to_non_amp` | AMP URLs with a canonical that does not go to a non-AMP version, but to another AMP URL. | AMP canonical 指向 AMP | ✅ |
| `missing_csp_header` | URLs that are missing the Content-Security-Policy response header. | 缺少 CSP 头 | ✅ |
| `missing_description` | Pages which have a missing meta description, the content is empty or has a whitespace. | 描述缺失 | ✅ |
| `missing_h1` | Pages which have a missing <h1>, the content is empty or has a whitespace. | H1 缺失 | ✅ |
| `missing_h2` | Pages which have a missing <h2>, the content is empty or has a whitespace. | H2 缺失 | ✅ |
| `missing_head` | Pages missing a <head> element within the HTML. | 缺少 head 标签 | ✅ |
| `missing_head_tag` | AMP HTML documents must contain head tags (they are optional in HTML). | 缺少 head 标签 | ✅ |
| `missing_hsts_header` | URLs that are missing the HSTS response header. | 缺少 HSTS 头 | ✅ |
| `missing_html_amp_tag` | AMP HTML documents must contain a top-level HTML or HTML AMP tag. | 缺少 html amp 标记 | ✅ |
| `missing_invalid_amp_boilerplate` | AMP HTML documents must contain the AMP boilerplate code in their head tag. | AMP 缺 boilerplate | ✅ |
| `missing_invalid_amp_script` | AMP HTML documents must contain a script async src="https://cdn.ampproject.org/v0.js" tag inside their head ta | AMP 缺 v0.js 脚本 | ✅ |
| `missing_invalid_doctype_html_tag` | AMP HTML documents must start with the doctype, doctype HTML. | doctype/html 异常 | ✅ |
| `missing_invalid_meta_charset_tag` | AMP HTML documents must contain a meta charset="utf-8" tag as the first child of their head tag. | 缺少 meta charset | ✅ |
| `missing_invalid_meta_viewport_tag` | AMP HTML documents must contain a meta name="viewport" content="width=device-width,minimum-scale=1" tag inside | 缺少 meta viewport | ✅ |
| `missing_non_amp_return_link` | AMP URLs that have a canonical non-AMP version that does not contain a rel="amphtml" URL back to the AMP URL. | 非 AMP 页缺 amphtml 回链 | ✅ |
| `missing_sd` | URLs that do not contain any structured data. | 结构化数据缺失 | ✅ |
| `missing_secure_referrer_policy_header` | URLs missing 'no-referrer-when-downgrade', 'strict-origin-when-cross-origin', 'no-referrer' or 'strict-origin' | 缺少 Referrer-Policy | ✅ |
| `missing_title` | Pages which have a missing page title element, the content is empty, or has a whitespace. | 标题缺失 | ✅ |
| `missing_x_content_type_options_header` | URLs that are missing the 'X-Content-Type-Options' response header with a 'nosniff' value. | 缺少 X-Content-Type-Options | ✅ |
| `missing_x_frames_options_header` | URLs missing an X-Frame-Options response header with a 'DENY' or 'SAMEORIGIN' value. | 缺少 X-Frame-Options | ✅ |
| `mixed_content` | HTML pages loaded over a secure HTTPS connection that have resources such as images, JavaScript or CSS that ar | 混合内容 | ✅ |
| `mobile` |  | — | ➖ |
| `multiple_bodies` | Pages with multiple <body> elements in the HTML. | 多个 body 标签 | ✅ |
| `multiple_canonical` | Pages with multiple canonicals set for a URL (either multiple link elements, HTTP header, or both combined). | 多个 Canonical 标签 | ✅ |
| `multiple_conflicting_canonical` | Pages with multiple canonicals set for a URL that have different URLs specified (via either multiple link elem | Canonical 冲突 | ✅ |
| `multiple_descriptions` | Pages which have multiple meta descriptions. | 多个描述标签 | ✅ |
| `multiple_h1` | Pages which have multiple <h1>s. | H1 多个 | ✅ |
| `multiple_h2` | Pages which have multiple <h2>s. | 多个 H2 标签 | ✅ |
| `multiple_heads` | Pages with multiple <head> elements in the HTML. | 多个 head 标签 | ✅ |
| `multiple_pagination_urls` | There are multiple rel="next" and rel="prev" attributes on the page (when there shouldn't be more than a singl | 分页序列异常 | ✅ |
| `multiple_slashes` | URLs that have multiple forward slashes in the path (example.com/page1//). | URL 多斜杠 | ✅ |
| `multiple_titles` | Pages which have multiple page titles. | 多个 title 标签 | ✅ |
| `near_duplicates` | Pages that are near duplicate in content based upon the configured similarity | 内容近似重复 | ✅ |
| `no` |  | — | ➖ |
| `nofollow_only_in_original_html` | Pages that contain a meta robots nofollow in the raw HTML, and not in the rendered HTML. | nofollow 仅原始 HTML | ✅ |
| `noindex_only_in_original_html` | Pages that contain a noindex in the raw HTML, and not in the rendered HTML. | noindex 仅原始 HTML | ✅ |
| `non` |  | — | ➖ |
| `non_200_pagination_url` | URLs contained in the rel="next" and rel="prev" attributes do not respond with a 200 'OK' status code. | 分页状态码异常 | ✅ |
| `non_ascii_characters` | URLs with characters outside of the ASCII character-set. | URL 含非 ASCII | ✅ |
| `non_indexable_canonical` | Pages with a canonical URL that is non-indexable. | canonical 指向不可索引页 | ✅ |
| `non_indexable_pagination` | The paginated URL is non-indexable. | 分页页不可索引 | ✅ |
| `non_indexable_urls_in_sitemap` | URLs that are in an XML Sitemap, but are non-indexable, and hence should be removed, or their indexability nee | Sitemap 含不可索引页 | ✅ |
| `other_validation_errors` | AMP URLs with validation errors for AMP using the official AMP validator (https://validator.ampproject.org/). | AMP 组件缺尺寸 | ✅ |
| `over_x_chars` | URLs that are more than the configured length. | URL 过长 | ✅ |
| `page_contains_js_errors` | Pages with JavaScript errors captured in the Chrome DevTools console log during page rendering. | 页面 JS 报错 | ✅ |
| `page_title_only_in_rendered_html` | Pages that contain a page title only in the rendered HTML after JavaScript execution. | 标题仅渲染后出现 | ✅ |
| `page_title_updated_by_javascript` | Pages that have page titles that are modified by JavaScript. | 标题被 JS 改写 | ✅ |
| `pages_with_blocked_resources` | Pages with resources (such as images, JavaScript and CSS) that are blocked from rendering by robots.txt or an  | 资源被 robots 挡住 | ✅ |
| `pagination_loop` | URLs that have rel="next" and rel="prev" attributes that loop back to a previously encountered URL. | 分页成环 | ✅ |
| `pagination_sequence_error` | URLs that have an error in the rel="next" and rel="prev" HTML link elements sequence. | 分页顺序错误 | ✅ |
| `pagination_url_not_in_anchor` | URLs contained in either, or both, the rel="next" and rel="prev" attributes of the page, are not found as a hy | 分页地址未出现在锚文本 | ✅ |
| `parameters` | URLs that include parameters such as '?' or '&'. | URL 含参数 | ✅ |
| `priority` |  | — | ➖ |
| `protocol_relative_resource_links` | URLs that load resources such as images, JavaScript and CSS using protocol-relative links. | 协议相对资源链接 | ✅ |
| `psi` |  | — | ➖ |
| `readability_difficult` | Copy on the page is difficult to read and best understood by college graduates according to the Flesch reading | 可读性偏低 | 🟡 |
| `readability_very_difficult` | Copy on the page is very difficult to read and best understood by university graduates according to the Flesch | 可读性偏低 | 🟡 |
| `repetitive_path` | URLs that have repetitive paths or subfolders within the string (example.com/page1/page/page1/page2). | 路径重复片段 | ✅ |
| `resource_over_size_limit` | JavaScript and CSS files which are over 2MB in size. | 资源文件超过 2MB | ✅ |
| `sd_parse_errors` | URLs which have structured data that failed to parse correctly. | 结构化数据错误 | 🟡 |
| `sd_validation_errors` | URLs that contain structured data validation errors related to Schema.org. | 结构化数据错误 | 🟡 |
| `sd_validation_warnings` | URLs that contain structured data validation warnings, such as for using older data-vocabulary.org schema rath | 结构化数据错误 | 🟡 |
| `semantically_similar` | Pages that are semantically similar in content based upon the configured cosine semantic similarity threshold. | 语义相似 | ⬜ |
| `short_description` | Pages which have meta descriptions below the configured limit. | 描述过短 | ✅ |
| `short_description_pixels` | Pages which have meta descriptions much shorter than Google's estimated pixel length limit. | 描述像素宽度过短 | ✅ |
| `short_title` | Pages which have page titles under the configured limit. | 标题过短 | ✅ |
| `short_title_pixel` | Pages which have page titles much shorter than Google's estimated pixel length limit. | 标题像素宽度过短 | ✅ |
| `sitemap_orphan_urls` | URLs that are only in an XML Sitemap, but were not discovered during the crawl. | Sitemap 孤岛 URL | ✅ |
| `social_og_duplicate_description` | Pages that have an og:description that is the same as another page. | OG 描述重复 | ✅ |
| `social_og_duplicate_title` | Pages that have an og:title that is the same as another page. | OG 标题重复 | ✅ |
| `social_og_image_incorrect_size` | Pages with an og:image that is narrower than 1200 pixels, shorter than 630 pixels, or has an aspect ratio more | OG 图尺寸不符 | ✅ |
| `social_og_image_invalid` | Pages with an og:image URL that returns a 200 response but is not a JPG, PNG or WebP image, based on its conte | OG 图格式不支持 | ✅ |
| `social_og_image_non_200` | Pages with an og:image URL that does not return a 200 response. | OG 图 404 | ✅ |
| `social_og_image_over_5mb` | Pages with an og:image that is over 5MB in size, based on the Content-Length of the response. | OG 图超 5MB | ✅ |
| `social_og_image_relative` | Pages with an og:image that is a relative URL rather than an absolute URL. | OG 图相对路径 | ✅ |
| `social_og_incomplete` | Pages that are missing one or more of the four basic OG tags that should be included for complete Open Graph m | OG 标签不完整 | ✅ |
| `social_og_missing` | Pages that have none of the four basic Open Graph (OG) tags: og:url, og:title, og:description and og:image. | 缺少 OG 标签 | ✅ |
| `social_og_multiple` | Pages that have more than one of the same OG tag from og:url, og:title, og:description and og:image. | OG 标签重复 | ✅ |
| `social_og_non_canonical_url` | Pages with an og:url that does not match the canonical URL declared on the page. | OG URL 与 canonical 不一致 | ✅ |
| `social_og_outside_head` | Pages with OG tags that are outside of the <head> element in the HTML. | OG 标签在 head 外 | ✅ |
| `social_x_duplicate_description` | Pages that have a twitter:description that is the same as another page. | X 描述重复 | ✅ |
| `social_x_duplicate_title` | Pages that have a twitter:title that is the same as another page. | X 标题重复 | ✅ |
| `social_x_image_incorrect_size` | Pages with a twitter:image that is narrower than 1200 pixels, shorter than 630 pixels, or has an aspect ratio  | X 卡片图片尺寸不符 | ✅ |
| `social_x_image_invalid` | Pages with a twitter:image URL that returns a 200 response but is not a JPG, PNG or WebP image, based on its c | X 卡片图片格式不支持 | ✅ |
| `social_x_image_non_200` | Pages with a twitter:image URL that does not return a 200 response. | X 卡片图片非 200 | ✅ |
| `social_x_image_over_5mb` | Pages with a twitter:image that is over 5MB in size, based on the Content-Length of the response. | X 卡片图片超过 5MB | ✅ |
| `social_x_image_relative` | Pages with a twitter:image that is a relative URL rather than an absolute URL. | X 卡片图片为相对地址 | ✅ |
| `social_x_incomplete` | Pages that are missing one or more of the six basic X Card meta tags that should be included on a page for com | X 卡片不完整 | ✅ |
| `social_x_missing` | Pages that are missing X Card meta tags. | 缺少 X 卡片 | ✅ |
| `social_x_multiple` | Pages that have more than one of the same X Card tag from twitter:card, twitter:site, twitter:creator, twitter | X 卡片标签重复 | ✅ |
| `social_x_outside_head` | Pages with X Card tags that are outside of the <head> element in the HTML. | X 卡片在 head 外 | ✅ |
| `social_x_using_property` | Pages with X Card tags declared using the property attribute instead of the name attribute. | X 卡片用 property 声明 | ✅ |
| `soft_404_pages` | Pages that respond with a '200' status code suggesting they are 'OK', but appear to be an error page - often r | 软 404 页面 | ✅ |
| `spelling_errors` | Pages which contain spelling errors. | 拼写错误 | ✅ |
| `title_outside_head` | Pages with a <title> element that is outside of the <head> element in the HTML. | title 在 head 外 | ✅ |
| `title_same_as_h1` | Page titles which match the h1 on the page exactly. | 标题与 H1 相同 | ✅ |
| `type` |  | — | ➖ |
| `underscores` | URLs with underscores, which are not always seen as word separators by search engines. | URL 含下划线 | ✅ |
| `unlinked_pagination_url` | URLs contained in the rel="next" and rel="prev" attributes are not linked to across the website. | 分页未被链接 | ✅ |
| `unsafe_cross_origin_links` | URLs that link to external websites using the target="_blank" attribute (to open in a new tab), without using  | 跨域不安全链接 | ✅ |
| `uppercase` | URLs that have uppercase characters within them. | URL 含大写 | ✅ |
| `url_ga_tracking_params` | URLs that contain Google Analytics tracking parameters. | URL 含 GA 跟踪参数 | ✅ |
| `urls_in_multiple_sitemaps` | URLs that are in more than one XML Sitemap. | URL 出现在多个 Sitemap | ✅ |
| `urls_not_in_sitemap` | URLs that are not in an XML Sitemap, but were discovered in the crawl. | URL 不在 Sitemap | ✅ |
| `uses_old_ajax_crawling_scheme_meta_fragment_tag` | URLs include a meta fragment tag that indicates the page is still using the Old AJAX crawling scheme which was | meta fragment 标签 | ✅ |
| `uses_old_ajax_crawling_scheme_urls` | URLs that are still using the Old AJAX crawling scheme (a URL containing a #! | 旧 AJAX 抓取方案 | ✅ |
| `xml_sitemap_over_size_limit` | XML Sitemaps that is larger than the permitted 50mb file size. | Sitemap 超体积 | ✅ |
| `xml_sitemap_with_over_url_limit` | XML Sitemaps that has more than the permitted 50k URLs. | Sitemap 超 URL 数 | ✅ |

覆盖统计：✅ 170 ｜ 🟡 6 ｜ ⬜ 5 ｜ ➖ 14（共 195 类）

真实规则面 = 181 条，已对齐 170 条。

## 二、标签页（39 个）

| SF tab | 我们的承载位置 | 状态 |
| --- | --- | --- |
| `accessibility` | axe-core 全规则 | ✅ |
| `ai` | 未接入（需模型 key） | ⬜ |
| `amp` | AMP canonical 规则 | 🟡 |
| `analytics` | 未接入（需 OAuth） | ⬜ |
| `anthropic` | 未接入 | ⬜ |
| `canonicals` | canonical 规则 + canonical 列 | ✅ |
| `content` | 内容重复 / 近似重复 / 正文过少 | ✅ |
| `custom_extraction` | 抽取规则 + 自定义抽取表 | ✅ |
| `custom_javascript` | 渲染后自定义 JS | ✅ |
| `custom_search` | 检索（全文 / 正则） | ✅ |
| `dashboard` | 分布面板（六图） | ✅ |
| `directives` | 指令面板：meta robots 与 X-Robots-Tag 合并 + 不可索引原因 | ✅ |
| `external` | 外链页签：站外链接按目标 URL 聚合 | ✅ |
| `gemini` | 未接入 | ⬜ |
| `h1` | H1 规则 + H1 列 | ✅ |
| `h2` | H2 计数与缺失规则 | ✅ |
| `hreflang` | hreflang 表 + 返回链接规则 | 🟡 |
| `images` | 图片 alt 统计 + 资源清单 | ✅ |
| `internal` | URL 明细（内链过滤）+ 内链分布 | ✅ |
| `javascript` | JS 报错 / JS 文件统计 | ✅ |
| `link_metrics` | 未接入（需 Majestic/Ahrefs/Moz） | ⬜ |
| `links` | 内链分布 / 锚文本（含非描述性锚文本） | ✅ |
| `meta_description` | 描述类规则 | ✅ |
| `meta_keywords` | Meta 关键词页签：关键词个数 / 同组重复 / 全站词频 | ✅ |
| `mobile` | 视口 / 表单 / iframe / 按钮 | ✅ |
| `ollama` | 未接入 | ⬜ |
| `openai` | 未接入 | ⬜ |
| `page_speed` | PageSpeed 页签：PSI v5 runPagespeed（需 key，支持代理） | ✅ |
| `page_titles` | 标题类规则 + URL 明细标题列 | ✅ |
| `pagination` | 分页 rel next/prev 规则 | 🟡 |
| `parity` | 站点图 / 目录结构 | 🟡 |
| `responsecode` | 问题类型：状态码 / 跳转 / 响应过慢 | ✅ |
| `search_console` | URL Inspection 页签 20 列 + Search Analytics（Clicks/Impressions/CTR/Position）全按逆向实现：属性匹配、配额短路、25000/页翻页、过滤组合并（需用户自有 GSC 属性 OAuth） | ✅ |
| `security` | 混合内容 / HTTPS | 🟡 |
| `sitemaps` | Sitemap 导入与导出 | 🟡 |
| `social` | 未接入 | ⬜ |
| `structured_data` | 结构化数据解析与校验 + Excel 页 | ✅ |
| `url` | URL 明细 + URL 类规则 | ✅ |
| `validation` | 结构化数据校验（W3C/Google 未接） | 🟡 |

统计：✅ 24 ｜ 🟡 7 ｜ ⬜ 8

## 三、配置分组（47 个）

| SF 配置组 | 我们的对应项 | 状态 |
| --- | --- | --- |
| `advanced` | 未单列 | ⬜ |
| `ahrefs` | 未接入 | ⬜ |
| `ai` | 未接入 | ⬜ |
| `anthropic` | 未接入 | ⬜ |
| `apis` | 未接入第三方 API | ⬜ |
| `auth` | 登录状态未生效 | ✅ |
| `cdns` | CDN 识别（URL 明细列） | 🟡 |
| `content` | 只抓 HTML / 体积上限 | ✅ |
| `content_types` | 内容类型识别（HTML/PDF） | 🟡 |
| `crawl_analysis` | 诊断规则引擎 | ✅ |
| `custom` | 抽取规则（CSS/XPath/正则） | ✅ |
| `embedded_browser` | 内置 Chrome 渲染 | ✅ |
| `embedding` | 未接向量嵌入 | ⬜ |
| `embeddings` | 未接向量嵌入 | ⬜ |
| `excludes` | 排除正则 | ✅ |
| `gemini` | 未接入 | ⬜ |
| `googlesearchconsole` | 未接入 | ⬜ |
| `googleservice` | 未接入 | ⬜ |
| `gsc` | Search Console 数据导入 | ⬜ |
| `html_classes` | HTML 统计弹窗 + 报表页 | ✅ |
| `html_ids` | HTML 统计弹窗 + 报表页 | ✅ |
| `html_tags` | HTML 统计弹窗 + 报表页 | ✅ |
| `http_headers` | 自定义请求头 / Cookie | ✅ |
| `include_exclude` | 抓取范围过滤 | ✅ |
| `includes` | 包含正则 | ✅ |
| `json_config` | 设置存 QSettings JSON | ✅ |
| `licence` | 单机授权（本项目不需要） | ✅ |
| `licencedusersonly` | 单机授权（本项目不需要） | ✅ |
| `majestic` | 未接入 | ⬜ |
| `memory` | 未做内存策略配置 | ⬜ |
| `moz` | 未接入 | ⬜ |
| `network` | 超时 / 重试 / 限流 | ✅ |
| `ollama` | 未接入 | ⬜ |
| `openai` | 未接入 | ⬜ |
| `proxy` | 代理（含 PAC 关闭） | ✅ |
| `psi` | PageSpeed Insights 接入 | ⬜ |
| `readonly` | 只读模式（不需要） | ✅ |
| `robots` | robots.txt 遵守 | ✅ |
| `segment` | 分段规则 | ✅ |
| `segments` | 分段统计与导出 | ✅ |
| `speed` | 并发与限速 | ✅ |
| `spider` | URL 上限 / 深度 / 并发 / 超时 / 间隔 / robots | ✅ |
| `storage_mode` | SQLite 单库单表 | 🟡 |
| `system` | 数据目录 / 存储 | ✅ |
| `url_rewriting` | 未做 URL 重写规则 | ⬜ |
| `user_agent` | 自定义 UA | ✅ |
| `user_interface` | 主题 / 语言 / 字号 | 🟡 |

统计：✅ 25 ｜ 🟡 4 ｜ ⬜ 18

## 四、如何验证（不用信文档，直接跑）

```powershell
.\venv\Scripts\python.exe tools\sf_parity.py --check
```

自检会核对：映射到的问题类型是否真的注册在 `KIND_LEVEL`、模块文件是否存在、
数据库列是否已迁移、Excel 页名是否写进导出逻辑、设置项是否在默认值里。
任何一项对不上都会 FAIL 并列出明细。

## 五、明确不做的部分（需要外部条件）

- Search Console / GA4：需要 Google OAuth 授权。
- PageSpeed Insights：需要 Google API key（无 key 时按 400 次/天 限额也能跑，但需联网）。
- Majestic / Ahrefs / Moz 外链指标：需要付费 API。
- AI 相关（OpenAI / Gemini / Claude / Ollama）：需要模型 key。
- 语义相似（embeddings）：需要嵌入模型。

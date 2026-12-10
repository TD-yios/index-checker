# Screaming Frog 外部服务功能的逆向结论

> 证据来源：`C:\Program Files (x86)\Screaming Frog SEO Spider\ScreamingFrogSEOSpider.jar`（6118 个 class），用 CFR 0.152 反编译；自带 JRE 为 `jre\bin\java.exe`（Temurin 25）。关键反编译片段已留在 `tools/sf_src/out4/`。
> 类名被混淆成 `id1595569444` 这类，方法体里的**字符串常量与参数名没有被混淆**，所以接口地址、请求字段、命令名都是原样可读的。

## 一、结论速览

| SF 功能 | 真实实现方式 | 是否必须外部 | 我们的现状 |
| --- | --- | --- | --- |
| PageSpeed 页签 | Google PSI API `runPagespeed` v5，抓取时逐 URL 调 | 要 API key（免费） | 未接 |
| Search Console 页签 | Search Analytics API（page 维度）+ URL Inspection API | 要 Google OAuth | 未接 |
| Analytics 页签 | GA4 Data API `runReport` + Admin API 列属性 | 要 Google OAuth | 未接 |
| Link Metrics | Majestic `api/json`、Ahrefs v3、Moz `jsonrpc` 三家分别接 | 要付费 key / OAuth | 未接 |
| 语法错误（grammar_errors） | **本地 LanguageTool 库，进程内跑，不联网** | 不需要 | 之前误判为外部 |
| 校验（validation 页签的 W3C / Rich Results） | 只是右键菜单拼 URL 打开浏览器，**不解析结果** | 不需要 | 我们已自带结构化数据校验 |
| AI 四家（openai/gemini/anthropic/ollama） | 各家原生 REST，base URL 可改 | 要模型 key（Ollama 本地不要） | 未接 |

两个纠正：

1. **语法检查不是外部服务**。`uk/co/screamingfrog/seospider/languagetool/id523839099` 直接 `new JLanguageTool(language)` 在本进程跑，`Languages.getLanguageForLocale(locale)` 选语言，按配置开关拼写规则。这条我们其实可以补，不用任何 key。
2. **W3C 校验和 Google 富媒体测试不是集成**。只有两个右键菜单项：
   - `urlcontextmenu.w3cvalidator` → `http://validator.w3.org/check?uri=<url>`
   - `urlcontextmenu.googlerichresultstest` → `https://search.google.com/test/rich-results?url=<url>`

   打开浏览器就完事，没有任何结果解析。SF 里真正的 Google 校验错误（`google_validation_errors` / `google_validation_warnings`）来自 Search Console 的 URL Inspection 返回的 `richResultsResult`，不是单独调校验服务。

## 二、PageSpeed Insights

接口（`api/pagespeed/a/id523839099`）：

```
https://www.googleapis.com/pagespeedonline/v5/runPagespeed
    ?url=<page>
    &key=<api key>
    &strategy=mobile|desktop
    &category=PERFORMANCE
    [&category=ACCESSIBILITY]
    [&category=SEO]
    [&category=BEST_PRACTICES]
```

细节：

- `category=PERFORMANCE` 恒定带上；勾了可访问性指标才加 `ACCESSIBILITY`；指标集合里出现 SEO 类指标时再加 `SEO` + `BEST_PRACTICES`（`id523839099` 第 79-87 行）。
- 连接/读取超时都是 120000ms，`User-Agent` 用 SF 自己的常量。
- 响应不是 JSON 时按 HTTP 状态码判错；是 JSON 且 `error` 非空时取 `error.code` / `error.message`。
- 触发时机：`SpiderPageSpeedConfig` 的类注释写明「per internal HTML URL that returns 200 as it is crawled」，即抓到一个 200 的 HTML 就发一次请求，抓取过程中限速排队，抓取结束后等它们跑完。
- 指标枚举共 **131** 个名字（`seo/spider/columndata/PageSpeedMetricsItem`），默认配置勾选 66 个。分成三类：
  - Lighthouse 实验数据：`PERFORMANCE_SCORE`、`ACCESSIBILITY_SCORE`、`FIRST_CONTENTFUL_PAINT`、`LARGEST_CONTENTFUL_PAINT`、`CUMULATIVE_LAYOUT_SHIFT`、`TOTAL_BLOCKING_TIME`、`SPEED_INDEX`、`TIME_TO_INTERACTIVE`、`TOTAL_DOM_ELEMENTS` 等；
  - CrUX 真实用户数据：`LOADING_EXPERIENCE_*`（URL 级）与 `ORIGIN_*`（源站级），如 `LOADING_EXPERIENCE_LARGEST_CONTENTFUL_PAINT_TIME`、`ORIGIN_LOADING_EXPERIENCE_TIME_TO_FIRST_BYTE_MS`；
  - 诊断/机会项：`TEXT_COMPRESSION_MS`、`MINIFY_CSS_SIZE`、`REMOVE_UNUSED_JAVASCRIPT_MS`、`THIRD_PARTY_SIZE`、`USES_*` 一类。

我们复刻的可行性：**最高**。一个 GET、一个免费 key（25k 次/天），返回体里 `lighthouseResult.categories.*.score` 与 `audits.*` 直接对应上表。不用 OAuth。

## 三、Search Console

两个接口，都走 `https://searchconsole.googleapis.com/`，scope 只有 `https://www.googleapis.com/auth/webmasters.readonly`。SF 用的是 **Google 官方 Java SDK**：`google-api-services-searchconsole:v1`（`com.google.api.services.searchconsole.v1.SearchConsole`）+ `google-api-client`，`setApplicationName("ScreamingFrog.SEOSpider")`。

### 1. Search Analytics（点击/曝光/CTR/排名）

`seo/spider/google/searchconsole/a/id705949983`（用 SDK 的 `SearchAnalyticsQueryRequest`）：

```java
request.setDimensions(List.of("page"));      // 只有 page 一个维度
request.setStartDate(...); request.setEndDate(...);
request.setStartRow(n);                      // 分页游标
request.setRowLimit(25000);                  // 单次上限 25000 行
request.setSearchType(...);                  // web / image / video / news / discover
request.setDimensionFilterGroups(...);       // device、country、query（含 notExpression 排除）
```

对应 REST：`POST /webmasters/v3/sites/{siteUrl}/searchAnalytics/query`，body 同上。返回每行 `keys[0]` 是页面 URL，配 `clicks/impressions/ctr/position`。SF 的 `GSCUrlMetrics` 就只存这四个字段（`getClicks/getImpressions/getCtr/getPosition`），**不存 query、不存 device 拆分**——维度写死 page 就是为了「一行一个 URL」。分页用 `Math.min(25000, total - fetched)` 控制剩余量。

### 2. URL Inspection：请求链路

请求体只有两个字段（`api/inspection/json/URLInspectionRequest`，`@Key`）：

```java
@Key private final String inspectionUrl;   // 要查的页面
@Key private final String siteUrl;         // GSC 里已验证的资源标识
```

- 端点：`https://searchconsole.googleapis.com/v1/urlInspection/index:inspect`。SF 没手写 HTTP，而是给官方 SDK 的 `AbstractGoogleJsonClient.Builder` 塞了个 rootUrl `https://searchconsole.googleapis.com/v1/urlInspection/` + method `index:inspect`（`api/inspection/a/id523839099`），走 SDK 的 JSON 序列化和错误映射。
- `siteUrl` 不是随便填的，有**就近匹配算法**（`api/inspection/id1595569444`）：候选来自 `sites().list`（过滤掉 `permissionLevel == "siteUnverifiedUser"`）。
  - `sc-domain:example.com` 这类域属性：比 host（去掉 `www.`）。
  - `https://example.com/blog/` 这类 URL 前缀属性：把两边都按 `/` 切成段，逐段比，**取匹配路径最长的那条**；都不匹配就退回默认属性。
  - 意义：一个账号里同时有域属性和子目录属性时，每个 URL 用哪个 property 查是算出来的，不是固定的。
  - 细节：比较的是「已匹配的路径层数」，同分时**按 `sites` 返回顺序取第一条**（`n <= best` 直接跳过），所以 `sc-domain:` 常压过一层子目录属性。
- 批处理：**一次请求只带一个 URL**，代码里硬校验 `urls must be a list with a single item`；并发度 1（`id850207755()` 返回 `1`）。

### 3. URL Inspection：20 个列怎么来的

`api/inspection/id850912242` 是个枚举，一个常量一列，带列名、类型、取值函数。完整清单（`getDevName` 原文）：

| 列（SF 表头） | 数据来源 |
| --- | --- |
| URL Inspection API Status | 请求状态枚举（成功 / 失败 / 跳过） |
| URL Inspection API Error | 异常消息原文 |
| Summary | 本地计算，见下 |
| Coverage | `indexStatusResult.coverageState` |
| Last Crawl | `indexStatusResult.lastCrawlTime`（ISO 字符串原样存） |
| Days Since Last Crawled | 由 `lastCrawlTime` 和当前时间算天数 |
| Crawled As | `indexStatusResult.crawledAs` → `Desktop user agent` / `Mobile user agent` / `Unknown user agent` |
| Crawl Allowed | `indexStatusResult.robotsTxtState` → `Yes` / `No` / `N/A` |
| Indexing Allowed | `indexStatusResult.indexingState` → `Yes` / `No: 'noindex' detected in 'robots' meta tag` / `No: 'noindex' detected in 'X-Robots-Tag' http header` / `No: 'noindex' not detected in robots.txt` / `N/A` |
| Page Fetch | `indexStatusResult.pageFetchState` → `Successful` / `Soft 404` / `Blocked by robots.txt` / `Not found (404)` / `Blocked due to unauthorized request (401)` / `Server error (5xx)` / `Redirection error` / `Blocked due to access forbidden (403)` / `Blocked due to other 4xx issue (not 403, 404)` / `Internal error` / `Invalid URL` / `Unknown` |
| User-Declared Canonical | `indexStatusResult.userCanonical` |
| Google-Selected Canonical | `indexStatusResult.googleCanonical` |
| Mobile Usability | `mobileUsabilityResult.verdict` → `Page is mobile friendly` / `Page is not mobile friendly` / `N/A` |
| Mobile Usability Issues | `mobileUsabilityResult.issues[].issueType` 的文案（`Viewport not set`、`Content wider than screen`、`Text too small to read`、`Clickable elements too close together`、`Uses incompatible plugins`…），逗号拼接 |
| AMP Results | `ampResult.verdict` → `Valid` / `Valid with warnings` / `Invalid` / `N/A` |
| AMP Issues | `ampResult.issues[].issueMessage` 逗号拼接 |
| Rich Results | `richResultsResult.verdict` → `Valid` / `Valid with warnings` / `Invalid` / `N/A` |
| Rich Results Types | `richResultsResult.detectedItems[].richResultType` 去重 |
| Rich Results Type Errors | 上面这些类型里 `items[].issues[].severity == ERROR` 个数 > 0 的类型，去重 |
| Rich Results Type Warnings | 同上但 `severity == WARNING` |
| URL Inspection JSON | **整段原始响应存 BLOB**，导出时可拿原始 JSON |

`Summary` 是拼出来的，不是 API 字段（`api/inspection/json/id398034486`）：

```java
String s = "URL is not on Google";
if (indexStatus.verdict() == PASS) {
    boolean ok = mobileVerdict != NOT_FRIENDLY && ampVerdict != INVALID && richVerdict != INVALID;
    s = ok ? "URL is on Google" : "URL is on Google, but has issues";
}
```

两个 issue 键的真正口径（语言包原文）：`google_validation_errors` = 富媒体**必需属性**缺失/实现错误，`google_validation_warnings` = **推荐属性**问题；两者都从上面的 Rich Results Type Errors / Warnings 派生，属于「Structured Data」页签里的过滤器（`tab.structured_data.filter.google_validation_errors`），不是本地解析 HTML 得出的。

### 4. 配额、重试、限速

- **每天每属性 2000 次**。语言包原文：`You have reached the 2k queries per day quota limit for the URL Inspection API for this property. No more requests will be made.` 附 Google 官方 limit 链接。
- 超配额后的行为不是「继续请求然后报错」，而是**短路**：`api.url_inspection.nocredits.short_circuit_response = Request skipped, quota exceeded`，后续 URL 直接写这一行，一个网络包都不发。只对默认属性做这个短路（`id2015206484` 这个 list 记录哪些属性还有额度）。
- 重试：失败最多 **10 次**，间隔 **100ms**（`id1302500759() == 10`、`id850912242() == 100L`）。
- HTTP 层另外一层：连接超时 60s（`gsc.connect_timeout_secs`）、读超时 120s（`gsc.read_timeout_secs`）、SDK 内部 IO 重试 3 次（`gsc.max_io_retries`）、`ExponentialBackOff` 500ms→5000ms、总退避上限 30s。这三项都是可改的配置键。
- 响应异常分三类落库：JSON 解析失败 / IO 异常 → 写 Error 列；返回里没有 `inspectionResult` → `URL Inspection Response not found in JSON: <url>`；有 `inspectionResult` 但没有 `indexStatusResult` → `Inspection Result not found in response: <url>`。

### 5. OAuth 怎么做的（这是复刻的真正门槛）

`uk/co/screamingfrog/utils/v/a/id1220036145`：

```java
GoogleClientSecrets secrets = GoogleClientSecrets.load(jsonFactory, reader);  // 从 jar 内 /google_secrets/search_console_client_secrets.json
GoogleAuthorizationCodeFlow flow = new GoogleAuthorizationCodeFlow.Builder(transport, jsonFactory, secrets, SCOPES)
        .setDataStoreFactory(new FileDataStoreFactory(userDir)).build();
new AuthorizationCodeInstalledApp(flow, new LocalServerReceiver(), url -> { openBrowser(url); })
        .authorize("user");
```

- **SF 自己带了一个 OAuth 客户端**（client_secrets 打包在 jar 里，路径 `/google_secrets/`），用户不用建项目；这也是为什么 SF 里「Connect」点一下就能授权。
- 回调是 `LocalServerReceiver`（`127.0.0.1` + 随机端口），授权后 token 用 `FileDataStoreFactory` 落盘，key 是 `user`；有效性判断是 `refreshToken != null || 过期时间 - now > 60s`。
- 无头/自动化模式会跳过授权（直接复用已有 token 文件）。
- 结论：复刻只有两条路——① 用户自己在 Google Cloud 建项目、开 Search Console API、建 OAuth 客户端（桌面类型），我们做同样的 loopback 授权；② 允许用户粘贴 refresh token。没有第三方客户端可借用。

### 6. Python 复刻要点

- 客户端：`google-api-python-client` 的 `build("searchconsole", "v1", credentials=creds)`，`service.urlInspection().index().inspect(body={"inspectionUrl": u, "siteUrl": prop}).execute()`；`sites().list()` 拿属性列表。这与 SF 的 SDK 调用一一对应，属于「现成成熟库」路线。
- 授权：`google-auth-oauthlib` 的 `InstalledAppFlow.from_client_secrets_file(...).run_local_server(port=0)`，token 存 `google-auth` 的 Credentials JSON。
- 抓取编排：一次一个 URL、并发 1、失败重试 10×100ms、按属性计数 2000/天并在超额后短路——这几条要照抄，否则很容易把配额打爆还被 Google 限流。
- 数据结构：`audit_gsc_inspection(run_id, url, site_url, status, error, summary, coverage_state, last_crawl, days_since, crawled_as, crawl_allowed, indexing_allowed, page_fetch, user_canonical, google_canonical, mobile_verdict, mobile_issues, amp_verdict, amp_issues, rich_verdict, rich_types, rich_errors, rich_warnings, raw_json)`。

> 已落地（v6.39.0 URL Inspection / v6.40.0 Search Analytics）：`core/audit/gsc.py` + 整站审计页签「GSC 收录」，表 `audit_gsc`；授权走 `google_auth_oauthlib` 的 installed-app 流程，token 存 `~/.index-checker/google/token_user.json`。


## 四、Analytics（GA4）

两个 host（`api/ga4/id1595569444`）：

```
https://analyticsadmin.googleapis.com/v1beta/     // 列账号/属性
https://analyticsdata.googleapis.com/v1beta/      // 取数
```

取数走 `POST {host}{property}:runReport`，body 由 `api/ga4/b/b/id1595569444` 拼（第 58-118 行）：

```json
{
  "dimensions": [{"name": "pagePath"}],
  "metrics":    [{"name": "screenPageViews"}],
  "dateRanges": [{"startDate": "2026-11-01", "endDate": "2026-11-30"}],
  "dimensionFilter": {"andGroup": {"expressions": [
      {"notExpression": {"filter": {"fieldName": "pagePath",
        "stringFilter": {"value": "(not set)"}}}}
  ]}},
  "limit": 250000,
  "offset": 0
}
```

细节：会主动排除 `(not set)` 维度值（`notExpression` + `stringFilter`），支持按维度值再过滤（`DimensionFilterType` 为 ANY 时不加），分页用 `limit/offset`。scope 是 `analytics.readonly`。

我们复刻的可行性：同 GSC，卡在 OAuth；数据面本身是纯 JSON。

## 五、链接指标（三家）

### Majestic

`https://api.majestic.com/api/json`，命令枚举 `api/majestic/id1302500759` 里只有四个：

```java
GetIndexItemInfo   // 单 URL 的 CitationFlow / TrustFlow / 外链数等
GetTopPages        // 站点热门页
GetAnchorText      // 锚文本分布
GetTopics          // 主题分类
```

参数是 `app_api_key` + `cmd` + `item`（可多个）+ `datasource`（fresh / historic）。每个 URL 一次请求，按指标集合决定调哪几个命令。

### Ahrefs

`https://api.ahrefs.com/v3` + OAuth：

```
authorize: https://app.ahrefs.com/web/oauth/authorize
token:     https://ahrefs.com/oauth/token
```

有意思的是 SF 还留了一个自家中转：`https://www.screamingfrog.co.uk/apis/ahref/`——Ahrefs 的 OAuth 客户端凭据是 SF 官方的，用户授权后由 SF 服务器换 token。我们自己接就必须在 Ahrefs 建自己的 OAuth 应用。

### Moz

`https://api.moz.com/jsonrpc`，JSON-RPC 2.0，方法名与指标在 `api/c/b/c` 里；老的 Mozscape 配置（`SpiderMozscapeConfig`）还在，但新接口已经换成 jsonrpc。

我们复刻的可行性：低（除非你有这三家的付费账号）。建议做成「可插拔 provider」，先把字段位留出来。

## 六、语法检查：本地 LanguageTool

`uk/co/screamingfrog/seospider/languagetool/id523839099`：

```java
Language language = Languages.getLanguageForLocale(locale);
JLanguageTool tool = new JLanguageTool(language);
for (Rule rule : tool.getAllActiveRules()) {
    if (config.spellingDisabled()) tool.disableRule(rule.getId());   // 拼写类可关
    if (rule instanceof SpellingCheckRule && ...) tool.disableRule(rule.getId());
}
tool.check(text);   // 纯本地
```

没有 HTTP、没有 key。SF 把 LanguageTool 的词典/规则包打进安装包（这也是它安装体积大的原因之一）。

我们复刻的可行性：可以做，但要权衡——`language-tool-python` 会拉 Python 版 JVM 镜像（约 200MB+），且中文只支持 `zh-CN` 的有限规则，误报率不低。建议做成「可选组件」，默认关闭，不进主安装包。

## 七、校验（validation 页签）

SF 的 validation 页签展示的是**本地结构化数据校验结果**（`uk/co/screamingfrog/seospider/structured/data/` 下 170 个类，自己按 schema.org 规范校验），外加 GSC URL Inspection 带回来的 Google 富媒体结论。

W3C 和 Google 富媒体测试只存在于右键菜单：

```java
super(id, "urlcontextmenu.w3cvalidator", "http://validator.w3.org/check?uri=", url);
super(id, "urlcontextmenu.googlerichresultstest",
      "https://search.google.com/test/rich-results?url=", url);
```

即打开浏览器，不解析。**所以这块我们并不缺功能**：本地已有结构化数据校验，只是没把 W3C / 富媒体测试做成右键快捷入口；要补也只是加两个菜单项。

## 八、AI 四家

| Provider | 端点 | 备注 |
| --- | --- | --- |
| OpenAI | `{base}/v1/chat/completions` | base 可改（兼容 Azure/自建网关） |
| Anthropic | `{base}/v1/messages` | `x-api-key` + `anthropic-version` |
| Gemini | `{base}/v1beta/models/{model}:generateContent` | 走 `generativelanguage.googleapis.com` |
| Ollama | `{base}/api/chat` | base 默认 `http://localhost:11434`，完全本地 |

每家都有模型清单接口与限速参数（`AnthropicAiRateLimitVals` 一类），请求结构就是各家原生格式，没有统一抽象。

## 九、落地顺序建议

1. **PSI（page_speed）**：一个 GET + 免费 key，能立刻把 `page_speed` 页签从 ⬜ 变 ✅，131 个指标名可原样做成列。风险最低、收益最直接。
2. **GSC URL Inspection**：能顺带补齐 `google_validation_errors/warnings` 两个 ⬜ 规则键；需要你在 Google Cloud 建项目并配置 OAuth。
3. **GA4**：同上，OAuth 一次配好可以两个页签共用。
4. **LanguageTool**：不需要 key，但包体和误报要权衡，建议做可选下载。
5. **Majestic / Ahrefs / Moz**：依赖付费账号，做成可插拔，先留字段。
6. **AI 四家**：最后做，四套请求格式各写一遍，价值主要在「批量生成标题/描述」这类场景。

## 十、证据文件

`tools/sf_src/out4/`：

- `PSI_client.java` —— PSI 请求构造、category 规则、120s 超时
- `SpiderPageSpeedConfig.java` —— 开关、指标集合、strategy 说明
- `GSC_searchanalytics_query.java` —— dimensions=["page"]、rowLimit 25000、过滤组
- `URLInspectionRequest.java` —— `inspectionUrl` + `siteUrl`
- `GA4_runReport_payload.java` —— runReport body 拼装、`(not set)` 过滤、分页
- `Majestic_commands.java` —— 四个命令名
- `Moz_jsonrpc_client.java` —— `api.moz.com/jsonrpc`
- `LanguageTool_local.java` —— 进程内 `JLanguageTool`，无 HTTP

`tools/sf_src/out5/`（URL Inspection 全套，本轮新增）：

- `inspection_service_executor.java` —— 一次一个 URL、并发 1、10 次重试 100ms、配额短路、响应三类异常落库
- `inspection_columns_enum.java` —— 20 列枚举（列名 + 类型 + 取值函数）
- `inspection_property_match.java` —— siteUrl 就近匹配（域属性比 host、URL 前缀比路径段取最长）
- `inspection_service_builder.java` —— 给官方 SDK 塞 rootUrl `.../v1/urlInspection/` + `index:inspect`
- `URLInspectionRequest.java` —— 请求体两个 `@Key` 字段
- `URLInspectionResult_model.java` —— `inspectionResult` 结构 + Summary 拼装 + 富媒体类型去重
- `GSC_client_auth.java` —— 官方 `SearchConsole` 客户端、scope、超时/重试配置键、`sites().list` 过滤
- `google_oauth_installed_app.java` —— jar 内 client_secrets + `AuthorizationCodeInstalledApp` + `LocalServerReceiver`
- `GSC_search_analytics.java` —— Search Analytics 调度侧
- `enum_PageFetchState.java` / `enum_IndexingState.java` / `enum_MobileUsabilityIssueType.java` —— 取值到文案的完整映射

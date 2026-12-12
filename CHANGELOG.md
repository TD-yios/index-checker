## v6.44.0

- 新增「查询历史」页：每次查询开始时创建 `query_runs` 批次，每个关键词 × 引擎的 `task_done` 结果实时写入 `query_results`，记录状态、命中数、首现页、自然排名和摘要。
- 批次列表按时间倒序，显示关键词数、引擎数、命中/未命中数和运行状态；双击或点「打开目录」直接回到当次输出目录。
- 选中批次后自动和上一批次按「品牌 + 关键词 + 引擎」对齐，标出「新收录 / 掉收录 / 上升 N 位 / 下降 N 位 / 恢复命中 / 本次异常」，可按变化类型筛选并导出 CSV。
- 进程异常退出时，启动阶段把遗留的 `running` 批次标成「已中断」，不会永久显示查询中。
- 新增 3 项查询历史单测（批次生命周期、变化判定、中断恢复），全量 328 项单测通过；UI 冒烟补查询历史页面。

## v6.43.1

- 新增「批量导入 CK」：账号表右上角按 CSV / JSON / TXT 一次导入多个百度 CK；CSV 支持 site,cookie,label,proxy_url,proxy_username,proxy_password,expected_ip 表头，JSON 支持数组或 accounts 数组，TXT 每行「站点|Cookie|备注」；自动过滤缺少 BDUSS、站点无效、期望 IP 无代理、重复站点+Cookie 的行，缺代理会提示但不阻断导入。
- CK 提交前增加登录态预检：每个 CK 只先用 `linksubmit/index` 检查一次，失效时直接把该账号所有 URL 记为跳过，不再按 4 秒间隔逐条撞接口。
- CK 提交遇到登录失效、验证码或安全验证时停止该账号剩余 URL，剩余项统一记为跳过；账号状态新增「需安全验证」，避免误显示成普通异常。
- 「检测 IP / 配置」改为「检测账号 / 出口」，明确会同时检查 CK 登录态和代理出口。
- 新增「CK 自动切换」：勾选后同一站点可同时勾选多个百度 CK；某个 CK 配额用完、CK 失效或触发验证码时，按账号表顺序把剩余 URL 交给下一个 CK，切换时自动切到该 CK 绑定的代理，仍保持一 CK 一出口。
- 新增 15 项单测（CK 登录态预检、失效/验证码停止、配额接力、出口/全失败状态保留、批量 CSV/JSON/TXT 解析与校验）；全量 325 项单测通过。

## v6.43.0

- 新增「URL 提交」页：百度已验证站点 token、百度未验证站点 CK、必应 Webmaster API、IndexNow 四个通道；支持批量粘贴 / 导入 txt、csv，按通道自动分批（百度 token 2000、必应 500、IndexNow 10000），提交结果逐条落库并导出 CSV。
- 查询结果表支持右键「加入 URL 提交」，目标 URL 直接带到提交页；提交页也会自动去重并过滤非本站域名。
- 百度 CK 支持导入：账号对话框可直接从文件或剪贴板导入，兼容浏览器复制的 Cookie 头、cURL、Cookie 编辑器 JSON、Netscape cookies.txt；自动过滤非百度域并检查 BDUSS，缺少 BDUSS 时拒绝保存。
- 多账号隔离：一个 CK / API key 一条账号记录，可绑定固定代理、账密或期望出口 IP；每个 CK 必须使用独立出口，检测到共用代理、共用直连出口，或代理不同但实际出口 IP 相同时直接拒绝执行。切换账号时自动切到它绑定的代理，不做请求级 IP 轮换，也不在同一站点上轮换多个账号刷额度。
- 支持 HTTP / HTTPS / SOCKS5 代理（新增 PySocks 依赖），代理账密可直接写在代理 URL 里；出口 IP 不一致、代理失效、CK 登录态失效会分别落状态，不静默降级为直连。
- 凭证用 Windows DPAPI 加密后存 SQLite，界面与账号列表默认只显示掩码；同一站点同一渠道的重复账号、多个 CK 共用出口在页面和后台执行器双重拦截。
- 百度 token 通道按 `success` / `remain` / `not_same_site` / `not_valid` 逐条标记，先排除被拒绝 URL 再按成功数匹配，避免把排在前面的非法 URL 误判成成功；`remain` 为 0 时停止后续批次并逐条记「配额用完，未提交」。
- 百度 CK 通道按账号 Cookie 逐条 POST，提交前可先检测登录态，识别登录页、验证码、401/403；百度返回 `status=4`（当日额度用完）时把 `remain` 置 0 并停止后续 URL，`status=6`（中文链接自动转码）按成功处理；必应、IndexNow 按官方批量接口实现，IndexNow 提交前先校验 key 文件可访问。
- 新增 `core/submit/`：`secrets`、`urls`、`http`、`base`、`baidu`、`bing`、`indexnow`、`store`、`worker`；新增 `ui_submit.py`，主界面导航接入「URL 提交」，账号表显示「今日 / 剩余」与「未检测 / 正常 / IP 不一致 / CK 失效 / 配额用完」等状态。
- 新增 30 项提交模块单测（URL 规范化 / 去重、四通道请求与返回映射、百度成功数匹配、配额停止、代理出口校验与 CK 出口隔离、DPAPI 入库、同渠道重复站点拦截、CK 导入解析的 Cookie 头 / cURL / JSON / Netscape 格式），UI 冒烟补提交页、账号对话框和 CK 导入按钮显隐断言；全量 310 项单测通过。
- 实测：用错误 token / 无效 CK / 无效必应 key / 不存在的 IndexNow key 请求真实接口，分别得到百度 400 `site init fail`、百度 CK 403、必应 400 `InvalidApiKey`、IndexNow key 文件 404，错误路径和提示均能正确落库；未使用真实有效凭证做成功提交，首次使用请先「检测 IP / 配置」。
- 说明：百度未验证站点走的是 `ziyuan.baidu.com/linksubmit/urlsubmit` 的 CK 协议，返回结构会随百度页面调整；如果接口变更，程序会明确报协议失败，不会伪造成功。

## v6.42.0

- 查询设置新增「截图：搜索框下拉词」：在结果页搜索框重新输入关键词，截取真实的联想下拉面板（含搜索框与全部词条），词条同时写入分页明细的「下拉词」列，报告里可直接看到每个关键词的下拉词。
- 查询设置新增「截图：相关搜索区块」：自动识别「相关搜索 / 大家还在搜 / 用户还搜索了 / Related searches」等区块，按关键词第 1 页截一张，多个候选时优先取面积最大的完整区块。
- 分页明细新增「下拉词 / 下拉词截图 / 相关搜索截图」三列，Excel 内直接嵌入两类截图；查询结果表新增「下拉词」「相关搜索」两列，双击可打开原图。
- 两个开关随其他查询设置持久化，并写入每次运行的 `run_config.json`；`JobConfig` 新增 `screenshot_suggest`、`screenshot_related`。
- 实测：百度、头条、谷歌（代理）三类截图均正常；必应能截下拉词，但当前必应结果页不渲染「相关搜索」区块，会记一条跳过日志。无头模式下必应等引擎通常不返回下拉词，设置页与运行日志都会提示。
- 单测全部通过；具体站点、关键词与排名数据不在仓库文档中记录。

## v6.41.1

- 修复谷歌「锁定具体链接」永远不命中：谷歌结果链接是 `/goto?url=` 加密串，无法解码；现在当结果可见域名属于目标站时，开临时页跟随一次跳转拿真实落地 URL（每页通常 1–3 条，单条约 1 秒），再做精确比对。顺带让谷歌报告里的命中 URL 不再是伪地址。
- 必应首次打开搜索页偶尔返回空白结果，解析不到结果时自动等待 1.5 秒重试一次（与头条同一套重试）。
- 四个引擎均完成真机验证：锁定链接时目标页命中、同域其它页面不命中；具体站点、关键词与排名数据不在仓库文档中记录。
- 单测 275 项全部通过。

## v6.41.0

- 查询设置新增「只查自然排名（屏蔽广告 / 品牌专区）」：命中判定直接跳过 `kind != organic` 的结果，竞价广告、品牌专区、聚合卡片不再算命中，`命中即停` 也只在自然结果上触发；分类统计同样只留自然结果，避免广告位把「已收录」误报成命中。
- 查询设置新增「目标 URL 锁定具体链接」：勾选后按 `host + 路径` 精确比对（新增 `normalize_url_key`，忽略 http/https、`www.`、末尾斜杠、查询参数与锚点），只认目标这一条页面的排名；不勾选时保持原整域匹配（含子域）。
- 两项开关随其他查询设置一起持久化，也写入每次运行的 `run_config.json`；`JobConfig` 新增 `organic_only`、`lock_target_url`，`_job_tasks` 为每条任务计算 `exact_url`。
- 真机验证与单测通过；具体站点与排名数据不在仓库文档中记录。

## v6.40.0

- 新增「GSC 流量」面板：Search Console Search Analytics 全量对接，按页面给出点击 / 曝光 / CTR / 平均排名。
- 请求体按反编译（`GSC_searchanalytics_query.java`）复刻：`dimensions=["page"]`、`rowLimit=25000` + `startRow` 翻页、非「全部」才带 `searchType`、设备 / 国家 / 关键词合并为同一 `dimensionFilterGroups`。
- 日期区间默认「今天减 2 天」倒推 N 天（GSC 数据延迟 2 天）；失败与进度在面板内实时提示，可中途停止。
- 结果入库 `audit_gsc_sa`，与抓取页按 URL 对齐，补出「站内有几页完全没曝光」。
- 单测新增 `GscSearchAnalyticsTest`（请求体断言 + 本地假 GSC 服务端到端翻页校验）。

## v6.39.0

- 新增「GSC 收录」页签，把 SF 的 Search Console URL Inspection 逐条复刻：官方 `searchconsole v1` 的 `urlInspection.index.inspect`，请求体只有 `inspectionUrl` + `siteUrl` 两个字段；返回的 20 列（Summary / Coverage / Crawl Allowed / Indexing Allowed / Page Fetch / Crawled As / Last Crawl / Days Since Last Crawled / User-Declared 与 Google-Selected Canonical / Mobile Usability 及 issues / AMP 及 issues / Rich Results 及 Types、Type Errors、Type Warnings）全部按反编译出的取值函数推导，原始响应整段存 `audit_gsc.raw_json`。
- 编排逻辑照抄 SF：一次请求只查一个 URL（并发 1）；失败重试 10 次、间隔 100ms；连接超时 60s、读超时 120s；每个属性每天 2000 次配额，超额后不再发请求，直接写 `Request skipped, quota exceeded`。
- siteUrl 就近匹配：候选来自 `sites().list`（过滤 `siteUnverifiedUser`）；`sc-domain:` 属性比 host（去 `www.`），URL 前缀属性按 `/` 切段取匹配最长，同分按返回顺序，都不中退回默认属性。
- 授权照 SF 的 installed-app 流程：导入 Google Cloud 桌面应用的 `client_secrets.json`（存 `~/.index-checker/google/`）→ 本机回环随机端口 + 浏览器登录；token 落盘按 SF 规则判有效（有 refresh_token，或剩余有效期 > 60 秒）。
- 新增表 `audit_gsc`（run_id / url / site_url / status / error / 20 列 / raw_json），`store.clear_gsc`、`store.add_gsc`；面板支持「未进 Google / 已收录但有问题 / 富媒体 Invalid / 失败 / 跳过（配额）」筛选。
- 单测 260 项（新增 GscTest 3 项：属性匹配、20 列映射、本地假 GSC 服务端到端含配额短路），`tools/sf_parity.py --check` PASS 244 / FAIL 0；tab 统计 ✅23 ｜ 🟡8 ｜ ⬜8（`search_console` 由 ⬜ 转 🟡，Search Analytics 还没接）。
- 截图说明：本机没有 Google OAuth 凭据，面板用本地假 GSC 服务的同结构响应渲染，不是真实账号数据。

## v6.38.0

- 新增「PageSpeed」页签，按反编译出的 SF 口径接 PageSpeed Insights v5：`GET runPagespeed`，`category=PERFORMANCE` 恒定带上，另加 `SEO` + `BEST_PRACTICES`（勾可访问性时再加 `ACCESSIBILITY`），超时 120 秒；只测状态 200 的 HTML 页，串行限速（0.5s 间隔）。
- 面板给每页四个分数（性能 / 可访问性 / SEO / 最佳实践，按 <50、50–89、≥90 三色）、Lighthouse 实验指标（FCP/LCP/CLS/TBT/SI/TTI/TTFB）与 CrUX 实测分位数（LCP/CLS/INP），失败保留 Google 返回的 error.code + message；结果入新表 `audit_psi`，重测同一策略会先清空旧行。
- PSI 走本次抓取配置的代理，解决境内直连 `googleapis.com` 超时的问题。
- 实测：本机匿名额度已被 Google 用完（429 `Quota exceeded ... project_number:583797351490`），需要自己的免费 PSI key；带 key 的路径由单测（本地假 PSI 服务）覆盖，界面截图用同结构响应渲染。
- 逆向对照：39 个 tab 中 `page_speed` 由 ⬜ 转 ✅；tab 统计 ✅23 ｜ 🟡7 ｜ ⬜9。单测 257 项，`sf_parity --check` PASS 244 / FAIL 0。

## v6.37.0

- 新增「Meta 关键词」页签（对齐 SF 的 Meta Keywords 视图）：抓取时记录每页 `meta keywords`（`audit_pages` 新增 `meta_keywords` / `kw_count` 两列），面板列出每页关键词个数、拆分后的词表、同组页数，另有「全站关键词」页签按出现页数排序；支持「有关键词 / 没有关键词 / 同组重复 / 关键词 5 个以上」筛选。
- 关键词拆分兼容英文逗号、中文逗号、顿号、分号与竖线，同页重复词去重（忽略大小写）；同组判定按词集合比较，顺序不同也算同一组。
- SF 没有 meta keywords 对应的 issue 规则（该标签已不被搜索引擎作为排名依据），因此本版只做盘点视图，不新增问题规则。
- 逆向对照：39 个 tab 中 `meta_keywords` 转 ✅、`directives` 由 🟡 转 ✅（v6.35 已实现面板）；tab 统计 ✅22 ｜ 🟡7 ｜ ⬜10。单测 254 项，`sf_parity --check` PASS 244 / FAIL 0。
- 验收抓取改用真实企业站点（域名不公开）：81 页 / 0 错误，47 页有关键词、34 页没有、6 页同组重复、全站 130 个不同关键词。

## v6.36.0

- 新增「外链」页签（对齐 SF 的 External 视图）：抓取时把指向站外的链接写入新表 `audit_external`（来源页、目标 URL、锚文本、nofollow、rel、位置），面板按目标 URL 聚合链接数 / 来源页数 / nofollow 数 / 锚文本示例，支持「带 nofollow」「只链了一次」「多页都链」筛选。
- 外链单独成表，不进 `audit_links`，因此内链图、内链权重、锚文本统计不受影响；nofollow 外链也记录（不受「是否跟随 nofollow」开关影响），与 SF 口径一致。
- 逆向对照：39 个 tab 里 `external` 由 🟡 转 ✅；`tools/sf_parity.py --check` PASS 244 / FAIL 0，单测 252 项。

## v6.35.0

- 新增「指令」面板：meta robots 与 X-Robots-Tag 合并去重，任一处 noindex / none 即不可索引；不可索引原因按 robots.txt 拦截 → 状态码 → noindex（标注来源）→ canonical 指向他页 顺序取第一条，支持四种筛选。
- 修 `_load_robots()` 的探测地址：原来用 `urls.host_of()` 拼 robots.txt，把端口丢了（`http://127.0.0.1:64510/` → `http://127.0.0.1/robots.txt`），非默认端口站点上 robots 实际从未生效；改用 `urlsplit(seed).netloc` 后 Disallow 才能命中。
- 指令面板的可索引列与原因列口径统一：canonical 指向他页也算不可索引（与 SF 的 Canonicalised 一致）。
- 单测 251 项全绿（新增 DirectivesTest 3 项）。

## v6.34.0

- 新增「内链权重」：站内链接图跑 PageRank（damping 0.85，复用 networkx），分数映射到 0-100，列出排名 / 内链数 / 权重 / 状态，支持「零内链」「前 20」筛选；nofollow 与站外链接不计入，同页重复链接只算一条边。
- 假站 14 页 60 条内链验证：首页 100.0、/guide 99.4（入链 28）、/about 75.1、栏目页 19.9、/deep 16.4、单入链页 8.6，排序与链接结构一致。
- 单测 248 项全绿（新增 LinkRankTest 3 项）。
- 打包脚本沿用 v6.33 的 chrome-win64 自动复制 + 校验。

## v6.33.0

- 新增「SERP 预览」：按 561px / 985px 上限把标题与描述截断后渲染成结果卡片（面包屑 + 蓝标题 + 灰摘要），标注截断位置、当前像素与上限，支持按「标题被截断 / 描述被截断 / 两者都被截断」筛选，右侧并排显示未截断原文。
- 截断逻辑抽成 `core/audit/serp.py`，阈值与像素规则同源，保证问题清单与预览口径一致。
- 打包脚本修缺陷：`build_v633.bat` 在 PyInstaller 之后自动复制 `vendor\chrome-win64` 并校验 `chrome.exe`，缺失即失败退出（v6.32 手工补的坑）。
- 单测 245 项全绿（新增 SerpPreviewTest 5 项）。

## v6.32.0

- 新增 6 条纯本地规则：多个 H2 标签、标题像素宽度过短（<200px）、描述像素宽度过短（<400px）、X 标题重复、X 描述重复、描述被 JS 改写。
- 抓取落库新增 `tw_title` / `tw_description`（twitter:title / twitter:description）与 `isr_desc_changed`（渲染后描述与原始 HTML 不同）。
- 对齐口径修正：SF 的 14 个汇总/分组键（directives、images、links、ga、gsc、psi 等）标为 ➖ 不再计入覆盖率分母，真实规则面 181 条，已对齐 170 条。
- 单测 240 项全绿，parity PASS 244 / FAIL 0。

# Changelog

## v6.31.0

- 新增「资源被 robots 挡住」：整站 robots.txt 抓一次缓存，按 Google 的「最长前缀、长度相同 Allow 胜」语义逐条比对页面上的图片 / JS / CSS，命中即报，detail 里给出前三条被挡路径。规则总量 204 条。
- 判定逻辑抽成纯函数 `crawler.blocked_resources(resources, base_url, parsed)`，不碰网络、可单测；robots 规则复用已有的 `core/audit/robots.py`，不另写解析器。
- robots.txt 只在整次抓取开始时拉一次，开关 `check_resource_robots` 默认开；拿不到就退化为不判定，不会因为 robots 404 就整站报错。
- 假站实测：robots 里 `Disallow: /assets/` 加 `Allow: /assets/logo.png`，被挡页命中 4 个资源（main.js / app.css / hero.png / js/app.js），白名单 logo.png 正确放行，静态目录对照页 0 误报。
- 单测 2 项：纯函数（通配目录、精确文件、带查询串、data: 跳过、空规则）；规则行命中与干净行不报；全量 237 项全绿；parity PASS 238 / FAIL 0，issue 覆盖 ✅164 🟡6 ⬜25。

## v6.30.0

- 补齐 AMP 专项 8 条，全部本地判定：AMP 缺 boilerplate、AMP 缺 v0.js 脚本、AMP 用了禁用 HTML、AMP 组件缺尺寸、AMP canonical 指向 AMP、AMP canonical 指向不可索引页、非 AMP 页缺 amphtml 回链、缺少 html amp 标记。规则总量 203 条。
- 解析器新记 7 个 AMP 事实：`amp_boilerplate`、`amp_script`（v0.js）、`amp_custom`、`amp_img_no_dim`、`amp_inline_style`、`amp_on_handler`、`amp_bad_script`（内联脚本），外加首条 `amp_link`。判 AMP 页不再只看 URL 里有没有 `/amp`，以 `<html amp>` / `⚡` 为准。
- 「缺少 html amp 标记」按关系判：谁被 `rel=amphtml` 指向、自己却没有 `<html amp>`，问题记在被指向页——比按 URL 猜准确得多。
- 「非 AMP 页缺 amphtml 回链」反查 canonical：AMP 页 canonical 到站内某页，而那页的 `amphtml` 没指回来，就报在 AMP 页上。
- 单测 3 项：解析侧七个事实（含 `<amp-img>` 缺尺寸、`onclick`、内联 script）、结构四条、canonical 与回链四条；全量 235 项全绿；parity 自检 PASS 237 / FAIL 0，issue 覆盖 ✅163 🟡6 ⬜26。
- 假站实拍：8 页站点里 8 条规则各命中（回链 2 次），正常 AMP 页零 AMP 问题，非 AMP 对照页无 amp 相关误报。

## v6.29.0

- 补齐 SF 里最后 10 条纯本地可判定项，规则总量到 195 条，与 SF 的 195 类问题清单同规模：
  - 社媒：OG URL 与 canonical 不一致、X 卡片图片非 200、X 卡片图片超过 5MB、X 卡片图片尺寸不符、OG 图格式不支持、X 卡片图片格式不支持。
  - 资源与性能：资源文件超过 2MB（单页 JS/CSS 逐个量体积）、碳排评级 F。
  - 分页：分页地址未出现在锚文本、分页页不可索引。
- 图片格式真判：新增 `ogimg.sniff_image_type()`，按文件头认 JPG / PNG / WebP / GIF / SVG，`probe()` 把 `type` 一并带回，落库成 `og_image_type` / `tw_image_type`——不靠扩展名猜（.jpg 里塞 GIF 也能抓住）。
- 资源体积探测 `_probe_assets()`：每页最多 12 个 JS/CSS，走 HEAD、拿不到长度再 `Range: bytes=0-0`，同一页面结果缓存一次，不重复下载。
- 碳排口径升级：从「只看 HTML 体积」改为 HTML + 已探测资源体积（`assets_kb`），开了探测才计入，没开仍按 HTML 判，不会因为没探测就把页面判轻。
- 所有探测都在「探测图片体积」开关下，关掉则相关规则不触发（`tw_image_status=0` 时全部跳过），避免未探测导致成片误报。
- 单测 1 项：格式不支持 ×2 + 资源超限一起命中，`png` 不报；全量 232 项全绿；parity 自检 PASS 227 / FAIL 0，issue 覆盖 ✅153 🟡6 ⬜36。
- 顺带修掉 parity 里 `high_carbon_rating` 重复登记（一对 ✅ 一对 ⬜，后者把前者覆盖成未做）。

## v6.28.0

- 一次补齐 SF 里 20 条「结构层」问题，全部只靠本地 HTML 判定，不依赖任何第三方接口：多个描述标签、描述在 head 外、Canonical 冲突、Canonical 带多余属性、多个 head 标签、多个 body 标签、body 在 html 之前、noimageindex / noodp / notranslate / noydir 四条指令、URL 含 GA 跟踪参数、旧 AJAX 抓取方案、meta fragment 标签、协议相对资源链接、OG 标签重复、X 卡片标签重复、X 卡片用 property 声明、X 卡片在 head 外、X 卡片图片为相对地址。
- 解析器新增结构事实：`desc_count`、`head_count` / `body_count`、`body_before_html`、`canonical_bad_attrs`、`canonical_distinct`、`meta_counts`（同名 meta 计数）、`tw_property` / `tw_outside_head`、`proto_rel`、`frag_meta`、`old_ajax`（页面里 #! 链接数）。X-Robots-Tag 响应头也进库（`xrobots`），指令不再只看 meta。
- 「旧 AJAX 抓取方案」踩过一个坑：抓取入库前 URL 已规范化，`#!/legacy` 这类链接的 `#!` 根本留不下来，只看 URL 会永远 0 命中。改成解析阶段统计页面上的 `#!` 链接数（`old_ajax`），URL 命中与页面命中合并判。
- 数据库列全部走 `EXTRA_COLUMNS` 增量迁移，老库打开自动 `ALTER TABLE`，不用重建。
- 单测 6 项：重复/位置类 5 条一起命中、X-Robots-Tag 里的指令、URL 层（GA 参数 / #! / meta fragment / 协议相对）、社媒 5 条、干净页零误报、`diagnose` 落库只记在出事的那一页。全量 227 项全绿；parity 自检 PASS 217 / FAIL 0，issue 覆盖 ✅143 🟡6 ⬜46。
- 假站实拍：3 页站点里 13 条新规则在真实抓取中各命中 1 次，干净对照页只报原有的通用项，没有一条新规则误报。

## v6.27.0

- PDF 换成逐页自绘（`_paint_page` + `QAbstractTextDocumentLayout`）：页脚画一条分隔线，左边「整站审计验收报告 · IndexChecker」，右边「第 N / M 页」，正文页高底部预留 46px，页脚不会压到最后一行字上。
- `pdf_page_images()` 用同一套分页与页脚绘制把任意页渲染成图片——预览、自检、截图都走这份，不再为了看一眼 PDF 再装 PyMuPDF。
- 表格按级别上色：高 `#FDECEA`、中 `#FFF4E5`、低 `#F1F3F5`（`sev_fill()`），已修复表和待办表都生效，扫一眼就知道哪几行最要紧。
- 长地址软换行（`soft_wrap()`）：在 URL 和长建议文案里每 26 字符插一个零宽空格，换行点优先落在 `/` 上；PDF 里表格不再被一条 200 字地址顶宽，复制出来也不带多余字符（剥离零宽空格后与原文完全一致）。
- 试过但没留：给 `<th>` 写 `width='30%'` 想固定列宽，Qt 富文本把百分比按“像素近似”处理，反而把列挤坏、行高翻倍，回退成等分列宽。
- 单测 2 项：软换行（插了零宽空格、剥离后还原、短链接不动）、PDF 页脚（`pdf_footer_text(2,3) == "第 2 / 3 页"`、`pdf_page_images()` 出的 A4 页宽 >1000px、页面底部存在页脚像素）；全量 221 项全绿，parity PASS 197 / FAIL 0。
- 假站实拍：样例 PDF 121 KB，A4@150dpi 一页装完，页脚「第 1 / 1 页」；已修复表 16 行、待办表 10 行都带级别底色。

## v6.26.0

- 报告出图：趋势折线渲染成白底 PNG（`ui_audit.trend_png()`，1100×340）嵌进 Word 与 PDF；Word 里 `add_picture(width=Inches(6.2))` 插在「最近抓取趋势」小节，PDF 里按 720px 宽显示。
- 折线绘制抽成纯函数 `_paint_trend(painter, w, h, points, font_pt)`，窗口 `TrendChart.paintEvent` 与导出 PNG 共用一份代码——图上看到什么、报告里就是什么，不会两套画法打架。顺带修掉一个崩溃：原来 `trend_png()` 直接 `QWidget.render()`，在没有窗口的测试进程里会 `0xC0000409` 整进程挂掉，改成 QImage + QPainter 后彻底消失。
- 新增 PDF 导出（`acceptance.export_pdf()`）：`QTextDocument.print_(QPdfWriter)`，A4、15mm 页边距、150dpi，复用与 Word 同源的 `report_html()`，不引 reportlab / weasyprint 等新依赖；验收报告弹窗右下角多一个「导出 PDF」。
- 两个 Qt 渲染坑记一笔：① 趋势图必须用 `QImage` 资源注入（`addResource(..., QUrl(name), QImage)`），exFAT 路径里 `\` 和 `/` 混着给 `setBaseUrl` 会静默加载失败、只剩一个灰框；② `<table>` 的 `width:100%` 写在 CSS 里 Qt 不认（解析成 0=auto，表格按内容缩成一小条），必须写 `width='100%'` 属性，报告里的表格才铺满页宽。
- 插图字号按缩放比放大（`font_pt = 8 × width / 720`），否则 8pt 缩到 5pt 在纸上读不清。
- 单测 3 项：HTML 含标题 / 已修复 / 待办 Top / 图片引用；PNG >3KB、PDF 以 `%PDF` 开头且 >10KB、且 `pdf_document()` 里的图片资源非空（防灰框回归）；docx `inline_shapes == 1` 证明图真的嵌进去了。全量 219 项全绿，parity PASS 197 / FAIL 0。
- 假站实拍：两轮抓取后预览多出趋势图，导出 55 KB docx（含 1 张 17.8 KB 趋势图）与 118 KB PDF（3 页，正文与 Word 完全同源）。

## v6.25.0

- 新增「验收报告」（`core/audit/acceptance.py` + `AcceptanceDialog`）：审计页顶部按钮打开预览，一屏给结论、已修复清单与待办 Top10，点「导出 Word」落盘。
- Word 结构：标题「整站审计验收报告」+ 站点与抓取时间副标题 → 基本信息表（站点 / 抓取 / 状态 / URL 数 / 问题数含高中低 / 错误页 / 平均响应 / 对比基准）→ 结论段 → 最近抓取趋势表 → 本轮已修复表（规则 / 级别 / 涉及页数 / 具体页面，超过 3 页显示「等 N 页」并在预览里给 tooltip）→ 待办 Top10 表（含最小动作）→ 灰色口径说明。
- `acceptance.build()` 自动取同站点上一次抓取当基准，已修复清单里每条都用 `fixqueue.diff_pages()` 补出具体 URL；结论句 `headline()` 与 Word 里那段完全同源，不会出现“界面一个数、文档另一个数”。
- 报告字体统一微软雅黑（`w:eastAsia` 也设了，中文不回退宋体），表格套 `Light Grid Accent 1`；`requirements.txt` 增加 python-docx>=1.1。
- 单测 3 项：payload（严重度分桶 / 已修复类与页数 / 待办上限 / 结论含对比）、Word 导出（文件大小、标题段、四个小节标题、首表首格「站点」）、首次抓取无基准（compare 为 None、已修复为空、结论不含“相比”）；全量 216 项全绿。
- 假站实拍：两轮抓取后预览显示「问题从 60 条降到 30 条，已修复 16 类」，导出 39 KB 的 docx，含 4 张表（8 行信息表、趋势表、16 行已修复表、10 行待办表）。

## v6.24.0

- 趋势可下钻：`TrendChart` 记录每个折点的坐标，点击（12px 内命中）发 `picked(run_id)`，审计页把历史下拉切到那一次并重新加载；悬停折点时鼠标变手型。
- 单规则走势：趋势条左上加了规则下拉（「全部规则」+ 窗口内出现过的规则，按累计条数排序），选中后调 `trend.kind_series()` 只画这一条，结论改成「缺少 CSP 头」最近 4 次：3 → 0 条（-3），高风险图例自动隐藏。
- 下拉取的是**趋势窗口内**出现过的规则并集（`trend.kind_list()`），不是「当前这次还有的规则」——否则刚修掉的规则正好从列表里消失，最想确认的一件事反而查不到。
- 单规则数值普遍很小，纵轴改成自适应：峰值 ≤6 用 1 一档、≤30 用 5 一档，再往上按 10 取整；3 条问题不会画成贴着底边的直线。
- 单测 4 项：单规则逐次计数与差值、不同规则不串、未知规则全 0、`kind_list()` 窗口并集含已修掉规则；全量 213 项全绿。
- 假站实拍：4 次抓取后选中「缺少 CSP 头」得 3 → 0 → 0 → 0，点第 2 个折点跳回 #2（46 条问题、4 URL）。

## v6.23.0

- 新增「站点趋势」（`core/audit/trend.py` + `TrendChart` / `TrendPanel`）：审计页指标条下方画最近 10 次抓取的问题折线，实线是问题总条数、虚线是高危条数，横轴 `#run号 + 日期`，纵轴自动取整到 3 等分刻度；没有趋势的站点（只抓过一次）整块隐藏，不占地方。
- 一行结论写在图上方：「最近 4 次抓取：问题 58 → 24 条（-34）；最少一次 #4 有 24 条，最多一次 #1 有 58 条」，不用自己数点。
- 折线用 QPainter 自绘（`QPolygonF` + `drawPolyline`），不引 QtCharts；最后一个点的当前值直接标在图上，首尾 x 轴标签做了边界收拢，不会再被面板边缘切掉。
- `trend.series()` 只读 `audit_runs / audit_issues / audit_pages`，按 site 过滤、`id <= 当前` 取最近 N 次并升序，severity 分组计数得到高 / 中 / 低构成；`trend.summary()` 单独出文案。
- 单测 4 项：严重度分桶与升序、首末差值与最好/最多判定、limit 只留最近 N 次、跨站点不串且单次抓取不出结论；全量 209 项全绿。
- 假站实拍：同一个站点连抓 4 次（首发 → 加响应头 → 修标题/视口/alt → 补 OG/H2），问题 58 → 46 → 28 → 24，图上四条折点与结论一致。

## v6.22.0

- 修复队列「对比上次」支持逐页下钻：双击一行打开 `DiffPagesDialog`，按「已修复 N / 新增 N / 两次都报 N」三个页签列出具体 URL 与该次的判定说明，双击打开页面，「复制列表」把这几页 URL 复制走；底层新增 `fixqueue.diff_pages()`，按 URL 集合做差，只算这一条规则。
- 修掉一个长期存在的问题归属 bug：`rules.diagnose()` 第二个 `for r in rows` 循环沿用了上一轮循环残留的 `url / status / path`，导致「多个 title 标签」「标题与 H1 相同」「URL 多斜杠」「URL 含空格」「URL 含非 ASCII」「缺少 HSTS / CSP / X-Frame-Options / X-Content-Type-Options / Referrer-Policy」「缺少 OG 标签 / X 卡片」「占位文本」「noindex 等 meta robots 指令」这十几类问题全部记到最后一张页面上——条数看着对，URL 全错。现在循环内重新取 `url`、`status`、`html_ok`、`path`，各自归位。
- 顺带补上 `QApplication` 缺失的导入：上一版「复制待办」写剪贴板会 NameError，单测没覆盖到，这次一起修（`DiffPagesDialog.copy_list` 也用同一个导入）。
- 单测 6 项：逐页三分类与说明字段、未知规则返回空、跨规则不串、安全响应头按页归属、title 与 URL 形式按页归属、OG 与 robots 按页归属；全量 205 项全绿。
- 截图假站里同步验证：同一站点两轮抓取，CSP 由「5 条全指向最后一页」变成「/、/a、/b 各一条」，逐页追踪里正是这三页。

## v6.21.0

- 「修复队列」加第二页签「对比上次」（`fixqueue.diff()` + `recent_runs()`）：默认基准是同一站点的上一次抓取，按规则类型做差，五种状态 —— 已修复（上次有、这次 0）、新增（上次 0、这次有）、变多、仍存在、已减少。
- 对比汇总一行给结论：「问题 68 → 30 条；已修复 16 类、新增 0 类、变多 3 类、仍存在 8 类」外加「最近 N 次问题数 68 → 30」的趋势，比自己数表格快。
- 基准可换：下拉列出同站点最近 6 次抓取（含问题条数与时间），换个基准立刻重算；没有历史时直接提示「这是第一次抓取」，不显示空表。
- 状态着色：变多 / 新增红、已修复 / 已减少绿、仍存在黄；增减列带正负号（+2 / -1）同色标注。已修复的行不再给动作与来源（问题没了，不需要再修）。
- 导出对比 CSV（状态 / 规则 / 分类 / 级别 / 上次 / 本次 / 增减 / 动作 / 来源），UTF-8-BOM 直接双击可读。
- 单测 5 项：五种状态判定、排序（变多→新增→仍存在→已减少→已修复）与 totals 计数、已修复行动作清空、`recent_runs` 只取同站点且升序限量、对比 CSV 列头与行数；全量 199 项全绿。

## v6.20.0

- 新增「修复队列」面板（`core/audit/fixqueue.py` + `FixQueueDialog`）：把 `audit_issues` 按「影响页数 × 严重度权重（高 3 / 中 2 / 低 1）」排序，一屏给出「先修哪个」以及每条的最小动作，支持按级别 / 分类筛选。
- 修复建议两级来源：优先取 `sf_help.help_for()` 的语言包官方建议（169 类规则里覆盖 105 类），其余 64 类本项目自建规则走 `FIX_HINTS` 手写一句话动作；语言包里两条 AMP 语境的条目（缺少 meta viewport / meta charset）用本地版本覆盖，不套错。
- 13 个分类（国际化 / 链接 / 标题与描述 / 移动与渲染 / 索引 / 无障碍 / 结构化与社交 / 图片与资源 / 安全与响应头 / 内容 / 抓取与状态 / 站点结构 / 其他），按关键词顺序命中，「内链指向 404」归链接而不是状态码。
- 「复制待办」输出 Markdown checkbox 清单（前 30 条）到剪贴板，「导出 CSV」输出排名、分类、级别、影响页数、占全站、优先级、完整动作与样例页；双击一行打开样例页。
- 单测 5 项：分类映射、动作来源（sf / ours / auto）、优先级排序与汇总、样例最多 3 条、Markdown 与 CSV；全量 194 项全绿。

## v6.19.0

- 站点图连线按锚文本质量着色（`graph.edge_quality()` + `GraphView._pen()`）：一条边上的内链锚文本全是通用词/空锚 → 红（全通用/空锚），非描述性占一半以上 → 黄（警告），其余 → 灰（正常）；右上「按锚文本着色」可切回单色。
- 站点图新增「坏边排行」表：源 → 目标（只显示路径，完整 URL 在 tooltip）、内链数、非描述性占比、主要锚文本，按坏→警告→占比排序；点一行在图上用橙色高亮那条边，图上连线也能悬停看「N 条内链 / 非描述性几条 / 主要锚文本」。
- `build_graph()` 改为按 (src, dst) 聚合全部内链的锚文本频次（原先只留一条边、丢掉 anchor），返回 `edge_stats` 与 `edge_summary`（坏/警告/正常边数）；页面数 ≤ 40 时直接标出节点路径，不再只靠放大和悬停认点。
- 单测 4 项：边级三档阈值与占比、四种锚文本类型计数、按边聚合与摘要计数、超出节点上限的边被丢弃；全量 189 项全绿。

## v6.18.0

- 新增「锚文本」面板（`core/audit/anchors.py` + `AnchorDialog`）：按目标页汇总内链锚文本，左侧一页一行（内链数、锚文本种数、非描述性占比、问题），右侧列出该页收到的每种锚文本、类型与占比，可筛「只看有问题的 / 内链数 ≥ 5」，可导出 CSV。
- 锚文本分四类：描述性 / 通用 / 空 / 纯URL；通用词表与「非描述性锚文本」规则共用 `rules.NON_DESCRIPTIVE_ANCHORS_SET` 与 `_anchor_norm()`，不另立一套词表，面板与清单判定不会分叉。纯URL 判定同时比目标 URL 与去掉协议的 host+path。
- 新增 2 条规则（总数 169）：「锚文本过度集中」（≥20 条内链且单一锚文本占 80% 以上，低）、「锚文本全是通用词」（≥5 条内链且没有一条描述性锚文本，低）；规则直接调 `anchors.stats()`，与面板同一份聚合结果。
- 自引用链接（源 = 目标）不计入锚文本质量，与 SF 口径一致。
- 单测 7 项：四类判定、按目标页聚合、20 条集中阈值、19 条不触发、全通用、混入一条描述性即不触发、规则与面板结果同源；全量 185 项全绿。
- 顺带修工具栏与问题表：按钮加到 15 个后内边距收到 6px 防切字；面板问题表「说明」列改为折行（`ResizeToContents`），窄屏下长说明不再被截成省略号。

## v6.17.0

- 新增「分页序列」面板（`core/audit/pagination.py` + `PaginationDialog`）：沿 rel=next 串链，逐页列出顺序、页码、URL、标题、状态、内链、canonical，标出缺号、顺序回退、末页断链与链内标题重复。
- 新增 3 条规则（总数 167）：「分页缺页」（rel 链里缺第 N 页，中）、「分页 canonical 指向其他页」（分页页应自指，低）、「分页参数风格不一致」（同一链混用 `?page=` 与 `/page/`，低）。规则与面板共用同一个 `pagination.chains()`，两边的缺口数不会打架。
- 页码识别覆盖 `?page=` / `?paged=` / `?pg=` / `?p=`、`/page/N`、`/p/N`，取不到页码的纯 rel 链也会列出但标注「页码无法解析」。
- 单测 6 项：页码解析、连续链、缺号、断链与风格、规则数与 diagnose 一致、CSV 导出；全量 178 项全绿。

## v6.16.0

- 新增「hreflang 矩阵」面板（`core/audit/hreflangmx.py` + `HreflangDialog`）：按 hreflang 互指关系并查集成组，行是页面、列是语言代码，格子里标出 ✓ 已回指 / → 单向声明 / ✗ 目标不可用 / ← 被指认 / 缺 缺口 / 自 自引用 / 重 重复，hover 能看到命中的目标 URL。
- 判定口径与 `rules.diagnose()` 完全同源：页面状态、可索引、canonical 读 `audit_pages`，声明读 `audit_hreflang`；「问题」页签直接读 `audit_issues` 里 `kind LIKE 'hreflang%'` 的行，矩阵与清单不会各说一套。
- 左侧按组列出页数 / 语言 / 问题数，右侧矩阵随选中切换，支持导出 CSV（一行一个「页面 × 语言」）。
- 顺带修工具栏：按钮加到 13 个后「Sitemap 覆盖」被窗口边缘切字，收窄按钮内边距与间距。
- 单测 6 项：双向闭环、单向声明、目标 404、重复声明与缺口、问题数与 diagnose 一致、CSV 只导出有标记的格子；全量 172 项全绿。

## v6.15.0

- 新增「robots.txt」面板（`core/audit/robots.py` + `RobotsDialog`）：解析 User-agent 组、Allow / Disallow、Crawl-delay、Sitemap 指令，支持 `*` 通配与结尾 `$` 锚定。
- 命中判定按 Google 口径：最长前缀胜，长度相同 Allow 胜；可切换按哪个 UA 判定（默认 `*`）。
- 把本次抓到的 URL 与 Sitemap 声明 URL 一起比对，列出「被挡 URL + 命中规则 + 来源」，规则页签显示每条规则实际挡住了多少 URL，原文页签直接看 robots.txt，可导出 CSV。
- 单测 6 项：分组解析、最长匹配与 Allow 平局、通配与 `$`、库内 URL 比对（含 Sitemap 来源）、本地拉取、完整 robots URL 不重复拼接（回归）；全量 166 项全绿。

## v6.14.0

- 新增「标题 / 描述改写建议」视图（`core/audit/textsuggest.py` + `TextSuggestDialog`）：只扫 200 且可索引的 HTML 页，条目名与诊断规则一一对应（标题缺失 / 标题过长 / 标题像素宽度过长 / 标题过短，描述同理），并给出可直接用的替代文案与建议宽度。
- 阈值沿用 SF：标题 200–561px、30–60 字；描述 400–985px、70–155 字。像素值直接读抓取阶段落库的 `title_px / desc_px`，和问题清单同源同值，不会出现「视图说有、清单说没有」。
- 过长：按像素截断后用 jieba 词边界回退，避免截在半个词上；有品牌后缀且放得下就补品牌。过短 / 缺失：用 H1（无则 URL 末段）打底，补品牌与卖点句，逐段追加到达标又不超上限。
- 界面支持品牌后缀输入、按规则筛选、双击打开页面、导出 CSV（含规则列）。
- 单测 4 项：截断不越界、补齐与缺失兜底、CSV 行数、**视图计数与 `diagnose()` 逐规则对齐**；全量 159 项全绿。

## v6.13.0

- 新增「Sitemap 覆盖」视图（`core/audit/sitemapcov.py` + `SitemapCovDialog`）：把 Sitemap 声明的 URL 与本次抓到的页面做双向差集，分三个页签——抓到但未声明、声明但未抓到、声明但不可索引（带状态码/原因），页签标题直接带条数。
- 支持现场拉 Sitemap：输入框默认 `站点/sitemap.xml`，点「拉取并对比」自动展开 sitemapindex（最多 20 个文件、5 万条 URL）、兼容 .gz，底部列出每个子 sitemap 的状态与条数。
- 复用已有诊断口径：本次以 Sitemap 为起点抓取时直接用 `audit_sitemap` 表；否则可临时拉取合并对比，不写库。
- 单测 3 项：四个桶的分类正确性、临时 URL 与库内声明去重合并、sitemapindex 递归抓取；全量 156 项全绿。

## v6.12.0

- 新增「重复内容」分组视图（对标 SF Duplicates 分组界面）：工具栏新按钮，左侧列出每组（完全相同 / 近似重复、页面数、组内最低相似度、代表页面），右侧列出组成员 URL / 标题 / 字数 / 是否可索引，双击打开页面。
- 分组逻辑放 `core/audit/dupgroup.py` 的 `build_groups()`：复用抓取时已算好的 `dup_key`（正文前 4000 字 SHA1）与 `minhash`（128 置换 MinHash），完全相同按 `dup_key` 合并，近似重复用 `MinHashLSH` 出候选再 `jaccard` 复核，阈值与诊断规则「内容近似重复」统一取 85%（保证分组数和问题清单一致），并用并查集把传递性重复（A≈B、B≈C）收进同一组。
- 单测 3 项：完全相同+近似混合成组、纯相同组相似度恒 1.0、无重复时空列表；全量 153 项全绿。

## v6.11.0

- 新增「内链指向 404」：站内链接指向已返回 404 的页面，按来源页聚合并列出最多 3 个示例 URL（SF Response Codes 视图的同类口径）。
- 新增「链接指向跳转页」：链接地址先跳一次才落地，建议直接改成最终地址，省一次请求。
- 新增「canonical 指向跳转页」：canonical 写的是会跳转的中间地址，会削弱权威传递。
- 新增「重定向链过长」：同一 URL 经过 3 跳以上才到终页，`audit_pages` 新增 `redirect_hops` 记录实际跳转次数。
- 跳转页判定同时看状态码和 `redirect_hops`——抓取器跟随跳转后页面会记成 200 + final_url，只看状态码会漏判。
- 规则 160 → 164；单测 146 → 150；PASS 197 / FAIL 0。

## v6.10.0

- 新增 `core/audit/auth.py`：登录认证。HTTP Basic 直接拼 Authorization 头；表单登录先 GET 登录页解析第一个 `method=post` 表单，收集 hidden 字段（csrf token 等），按配置的字段名 POST 账号密码，把 Set-Cookie 汇总成 Cookie 注入后续抓取。
- 设置里新增「认证方式 / 登录账号 / 登录密码 / 登录地址 / 登录字段名 / 额外字段」六项；密码用 QLineEdit 掩码，只存本机设置。
- 新增规则「登录状态未生效」：已配置认证但页面仍返回 401/403 时报一条，直接指出账号权限或字段名可能配错。
- 规则 159 → 160；单测 142 → 146；PASS 197 / FAIL 0。

## v6.9.0

- 新增「hreflang 目标未链接」：hreflang 声明的语言版本，页面上没有对应的 `<a>` 链接（搜索引擎只能靠爬取发现，等于白声明）。
- 新增「hreflang 确认页不一致」：A 声明 `fr → B`，但 B 的自引用 hreflang 写的是别的语言代码，双向确认不上。
- 补齐 SF 的 `hreflang_not_using_canonical`：与已有「hreflang 返回页非 canonical」是同一判定，映射过去。
- 新增 `core/audit/cdn.py`：按响应头识别 16 家 CDN（Cloudflare / CloudFront / Akamai / Fastly / 七牛 / 又拍 / 阿里云 / 腾讯云 / 百度云加速 / Vercel / Netlify / Bunny / Sucuri / Imperva / 华为云 / Google Cloud），结果写 `audit_pages.cdn`，「URL 明细」多一列 CDN。
- 规则 157 → 159；单测 137 → 142；PASS 194 → 197 / FAIL 0；issue 覆盖 ✅120 → ✅123 / ⬜69 → ⬜66。

## v6.8.0

- 新增 `core/audit/rendered.py`：`diff(raw, rendered)` 一次算出 9 个渲染对比字段，覆盖 JS 改写标题 / 描述 / H1、仅渲染后出现的标题 / 描述 / H1 / canonical、canonical 渲染前后不一致、noindex / nofollow 只在原始 HTML。
- 新增 `core/audit/textpixels.py`：标题 / 描述像素宽度。阈值取自 SF 反编译常量（`seo/spider/h/id1274404172`：561 / 985），宽度用 PIL + Arial 真字形量算，CJK / 假名 / 泰文按全角 1em。
- 抓取层：渲染模式下保留原始 HTML，渲染完成后做对比写入 `isr_*` 列；每页顺带算 `title_px` / `desc_px`。
- `audit_pages` 新增 11 列：isr_title / isr_title_changed / isr_desc / isr_h1 / isr_h1_changed / isr_canon / isr_canon_diff / isr_noindex / isr_nofollow / title_px / desc_px。
- 规则 147 → 157；单测 127 → 137；PASS 183 → 194 / FAIL 0；issue 覆盖 ✅109 → ✅120。

## v6.7.0

- 新增「内容类型不符」：实际响应体与 Content-Type 声明不符（对齐 SF 的 bad_content_type）。判定只跨大类（html / xml / pdf / image / json / text），同族差异（jpeg vs png）不报，避免噪音。
- 新增 `core/audit/ctype.py`：二进制用 `filetype`（魔数库，纯 Python，已加入 requirements），HTML / XML 按开头标记补充判定。
- 新增「head 内非法元素」：按 HTML 规范只允许 title/meta/link/style/script/base/noscript/template，head 里出现 div/p/img 等记一条，并列出标签名。
- `audit_pages` 新增 head_invalid / head_invalid_tags / ctype_mismatch。
- 规则 145 → 147；单测 119 → 127；PASS 181 → 183 / FAIL 0；issue 覆盖 ✅107 → ✅109。

## v6.6.0

- 新增 8 条结构类规则：重复 H1、重复 H2、H1 不是首个标题、head 不是首元素、hreflang 在 head 外、hreflang 与 lang 不符、表单 action 指向 HTTP、内部搜索结果页。
- 解析器新增 dup_h1 / dup_h2 / h1_first / head_first / hreflang_outside / forms_insecure，全部在 HTMLParser 一次遍历里算完，不额外下载。
- 表单安全从「页面是 http 且有表单」细化为 SF 的 form_url_insecure：页面里 form action 指向 http:// 即命中。
- 对齐表新增映射：html_doc_over_size_limit（页面体积过大 >2MB 已实现，此前漏映射）。
- 规则 137 → 145；单测 114 → 119；PASS 172 → 181 / FAIL 0；issue 覆盖 ✅98 → ✅107。

## v6.5.0

- 新增「图片体积过大」（> 100KB，取自 SpiderFilterWatermarkConfig）。
- 新增 `core/audit/imgprobe.py`：HEAD 取 Content-Length，失败回落到 `Range: bytes=0-0`，不下载整图。
- 探测默认关闭，设置里勾选「探测图片体积」才执行，每页最多 25 张，避免抓取量翻倍。
- `audit_pages` 新增 img_big / img_big_kb；单测 111 → 114；PASS 172 / FAIL 0。

## v6.4.0

- 新增「非描述性锚文本」：对齐 LinksFilterConfig 的 13 条默认短语，整段匹配、忽略大小写、剥离空白与 `" ' ! .`，仅内部出链、跳过自引用，另补 7 条中文短语。
- 判重对齐 DuplicateConfig：onlyIndexableForDuplicates=true，完全重复与 MinHash 近似重复只统计可索引页面。
- 纠正上一轮口述：SF 的 DuplicateConfig 只有 3 个字段（开关、阈值 90、仅可索引），不存在 minWords / shingle 配置项。
- 单测 109 → 111；PASS 172 / FAIL 0。

## v6.3.0

- 反编译 SF（CFR 0.152）：提取 ContentConfig / SpiderFilterWatermarkConfig / DuplicateConfig / LinksFilterConfig / SeoElementFilterKey。
- 软 404 按官方实现重写：37 条短语（+5 条中文）、命中 title 与 h1-h6、词数阈值 500、URL 以 /404 结尾直判；新增 head_text 列。
- 阈值纠正：标题过短 10 → 30、描述过长 160 → 155、描述过短 50 → 70；合并重名的「标题过短 (少于10字)」。
- 单测 105 → 109 项全绿；PASS 172 / FAIL 0；覆盖 ✅98 / 🟡6 / ⬜91。

## v6.2.0

- 新增 3 条规则：H1 过长（>70 字符）、H2 过长（>70 字符）、图片 Alt 文本过长（>100 字符），阈值取自 SF「首选项」默认值。
- 解析器新增 alt_max，`audit_pages` 新增 h1_len / h2_len / alt_max。
- parity：long_h1、long_h2 转 ✅；规则 132 → 135，单测 103 → 105，PASS 172 / FAIL 0，覆盖 ✅98 / 🟡6 / ⬜91。

## v6.1.0

- 逆向 SF 语言包：抽出 351 条官方问题说明 + 修复建议（英文 `SeoSpider_en`、中文 `SeoSpider_zh`），落 `tools/sf_issue_text*.json`。
- 新增 `core/audit/sf_help.py`（106 条规则与官方条目对齐）：审计页问题悬停显示官方说明，Excel「问题清单」新增第 5 列。
- 阈值按官方定义修正：页面体积 500KB → 2MB；正文过少 150 → 200 词。
- 新增文档 `docs/SF_INTERNALS.md`（包体结构、混淆方式、分类学差异、阈值表）。

## v6.0.0

- 新增 2 条规则：标题层级跳跃、图片缺宽高属性（累计布局偏移风险）。
- 解析器记录标题序列与无尺寸图片数，`audit_pages` 新增 h_jump / img_no_dim。
- tab 级补齐：h2、images 转 ✅。
- 规则总量 130 → 132；单测 101 → 103 项全绿；sf_parity PASS 169 / FAIL 0。

## v5.9.0

- 新增 2 条规则：被 Canonical 化（canonical 指向别的 200 页）、路径重复片段（/shop/shop/）。
- 🟡 转 ✅：canonicalised、repetitive_path、over_x_chars、amp_missing_canonical。
- 规则总量 128 → 130；单测 100 → 101 项全绿；sf_parity PASS 169 / FAIL 0，覆盖 ✅96 / 🟡5 / ⬜94。

## v5.8.0

- 新增 HTML 统计：抓取时累计标签、class、id 的出现次数与出现页数，落 `audit_html_stats`。
- UI 新增「HTML 统计」按钮与三页签弹窗；Excel 新增「HTML 统计」页。
- 单测 99 → 100 项全绿；sf_parity PASS 169 / FAIL 0，tab 级对齐补充 html_tags/html_classes/html_ids。

## v5.7.0

- 新增 2 条规则：软 404 页面（200 + 404 文案 + 正文 <120 字）、表单不安全（HTTP 页面含表单）。
- 规则总量 126 → 128；单测 98 → 99 项全绿；sf_parity PASS 169 / FAIL 0，SF 覆盖 ✅92 / 🟡9 / ⬜94。

## v5.6.0

- 新增 4 条规则：锚点失效、H1 里用图片 alt 顶替、无法索引有效期指令（unavailable_after）、正文含 JS 代码。
- 解析器收集页面 id 列表、H1 内图片 alt 数、正文字符特征；新增 `audit_fragments(run_id, src_key, dst_key, frag)`。
- 规则总量 122 → 126；单测 96 → 98 项全绿；sf_parity PASS 167 / FAIL 0，SF 覆盖 ✅90 / 🟡9 / ⬜96。

## v5.5.0

- 新增 4 条规则：AMP 状态码异常、AMP 页面不可索引、Sitemap 超体积（>50MB）、Sitemap 超 URL 数（>50000）。
- 新增 `audit_sitemap_file(run_id, src, size, urls)` 记录每个 Sitemap 的体积与条目数。
- 修正：抓取被 max_urls 截断时不再批量误报「Sitemap 孤岛 URL」。
- 规则总量 118 → 122；单测 95 → 96 项全绿；sf_parity PASS 163 / FAIL 0，SF 覆盖 ✅86 / 🟡9 / ⬜100。

## v5.4.0

- 新增 9 条规则：OG 图 404 / 相对路径 / 超 5MB / 尺寸不符、OG 标签在 head 外、OG 标题重复、OG 描述重复、JS 伪链接、跨域不安全链接（target=_blank 缺 noopener）。
- 新增 `core/audit/ogimg.py`：按 og:image 实际发起请求，取状态码、字节数与像素尺寸（Pillow 解析，最多 6MB）。
- 规则总量 109 → 118；单测 93 → 95 项全绿；sf_parity PASS 159 / FAIL 0，SF 覆盖 ✅82 / 🟡9 / ⬜104。

## v5.3.0

- 新增 5 条分页序列规则：分页成环、分页顺序错误、分页状态码异常、分页未被链接、分页序列异常（多个 rel=next/prev）。
- 解析器记录 next/prev 首个目标与出现次数，`audit_pages` 新增 next_url/prev_url/next_count/prev_count。
- 规则总量 104 → 109；单测 91 → 93 项全绿；sf_parity PASS 150 / FAIL 0，SF 覆盖 ✅73 / 🟡9 / ⬜113。

## v5.2.0

- 新增 11 条 HTML 结构 / canonical 细节规则：缺 head、缺 body、doctype 异常、缺 charset、缺 viewport、title 在 head 外、canonical 在 head 外 / 相对路径 / 带锚点 / 指向不可索引页 / 目标未被内链。
- 解析器补齐 has_head/has_body/doctype_ok/has_charset/title_in_head/canonical_raw/canonical_relative/canonical_fragment 字段，落 `audit_pages` 8 列。
- 规则总量 93 → 104；单测 89 → 91 项全绿；sf_parity PASS 145 / FAIL 0，SF 覆盖 ✅68 / 🟡9 / ⬜118。

## v5.1.0

- 新增 `audit_sitemap` 记录表（run_id/url/src），Sitemap 抓取时落库。
- 新增 4 条 Sitemap 覆盖规则：URL 不在 Sitemap、Sitemap 孤岛 URL、Sitemap 含不可索引页、URL 出现在多个 Sitemap。
- 规则总量 89 → 93；单测 87 → 89 项全绿；sf_parity 自检 PASS 134 / FAIL 0。

## v5.0.0 — 2026-12-07

- hreflang 从「只查返回链接」升级为完整交叉校验，新增 8 类规则：重复条目、语言代码格式错误、缺自引用、只有自引用、缺 x-default、目标页非 200、目标页 noindex、目标页非 canonical。
- 校验基于 `audit_hreflang` 与页面表联查：目标页必须是本次抓到的页面才有结论，未抓到的不误报。
- 规则总数 81 → 89；对标 SF 的 195 类问题中 ✅ 53、🟡 9、⬜ 133，自检 PASS 130 / FAIL 0。
- 全量 87 项单测通过。

## v4.9.0 — 2026-12-06

- 逆向 Screaming Frog 主 jar 的 `translations/SeoSpider_en.properties`，抽出 195 类问题、39 个标签页、47 个配置分组、15 个菜单、42 个表格列，落到 `tools/sf_inventory.json`。
- 生成 `docs/SF_ALIGNMENT.md`：每类问题逐条给出我们的实现与状态（✅/🟡/⬜），不靠嘴说。
- 新增自检 `tools/sf_parity.py --check`：核对映射的规则是否真的注册、模块是否存在、列是否迁移、Excel 页与设置项是否存在，当前 PASS 121 / FAIL 0。
- 新增 24 条规则：多个 title 标签、标题与 H1 相同、URL 多斜杠/空格/非 ASCII、HSTS/CSP/X-Frame-Options/X-Content-Type-Options/Referrer-Policy 五项安全响应头、9 个 robots 指令（noindex/nofollow/none/nosnippet/noarchive/noimageindex/notranslate/noodp/noydir）、OG 缺失与不完整、X 卡片缺失与不完整、Lorem Ipsum 占位文本。
- 抓取时记录响应头与社交标签状态，数据库新增 `title_count / sec_* / og_* / tw_* / lorem` 列；规则总数 57 → 81。
- 全量 85 项单测通过。

## v4.8.0 — 2026-12-06

- 新增 axe-core 无障碍检查（对标 SF 的 Accessibility 集成）：渲染时注入 `assets/axe.min.js`，按 WCAG 2.0/2.1 A/AA 与 best-practice 跑完整规则集。
- 违规按 critical / serious / moderate / minor 汇总为「axe 无障碍违规」问题，最高致命进「高」、严重进「中」，其余「低」，附规则名与命中节点数。
- 数据库新增 `axe_violations / axe_impact / axe_rules` 列；设置里加「渲染时跑 axe 无障碍检查」开关；Excel 新增「无障碍(axe)」页。
- 全量 83 项单测通过。

## v4.7.0 — 2026-12-06

- 新增站内全文检索（对标 SF 的 Lucene 索引）：抓取时把正文灌进 SQLite FTS5 虚拟表 `audit_fts`，中文用 `jieba` 切词（替代 hanlp），英文按字母数字切，按 `run_id` 隔离。
- 检索结果走 bm25 排序，片段从原文截取并标注省略号；「检索」对话框可在「全文检索 / 正则检索」之间切换，双击结果直接打开页面。
- 续抓任务不清旧索引，只追加本次抓到的页面；重抓则整体重建。
- 全量 79 项单测通过。

## v4.6.0 — 2026-12-06

- 新增结构化数据解析与校验：`extruct`（底层 rdflib / lxml，对应 SF 的 jena / titanium / semargl）解析 JSON-LD、Microdata、RDFa，汇总页面类型。
- 按 schema.org 常见类型检查必填项（Article、NewsArticle、Product、Offer、BreadcrumbList、Organization、LocalBusiness、WebSite、FAQPage、Event、Recipe、VideoObject、Person），缺项报「结构化数据错误」并列出字段。
- 数据库新增 `sd_types / sd_errors / sd_error_text` 列；Excel 新增「结构化数据」页；问题类型增至 56 条。
- 全量 76 项单测通过。

## v4.5.0 — 2026-12-06

- 新增拼写检查：英文页用 `pyspellchecker`（对应 SF 的 hunspell / morfologik），≥3 处进「拼写错误」问题，附疑似词样例。
- 新增可读性：`textstat` 算 Flesch Reading Ease 与 Flesch-Kincaid 年级，英文页 Flesch < 30 且正文 ≥100 词提示「可读性偏低」。
- 新增语种识别：`langdetect`（对应 SF 的 language-detector）识别实际语种，与 HTML lang 前缀不一致提示「语言声明不符」。
- 数据库新增 `det_lang / readability / grade / misspellings / misspell_words` 列；Excel 新增「可读性」页；问题类型增至 55 条。
- 打包补 `spellchecker`、`pyphen` 数据文件；全量 74 项单测通过。

## v4.4.0 — 2026-12-06

- 近似重复检测改为成熟库：`datasketch` 的 MinHash（128 置换）+ MinHashLSH，中文先用 `jieba` 分词（对应 Screaming Frog 的 minhash / hanlp 组合），替换自写的 64 位 SimHash 与 4 段分桶，相似度阈值 85% 可调。
- 站点图布局改为 `networkx.spring_layout`（Fruchterman-Reingold，固定 seed 可复现），替换自写的网格近似斥力，600 节点约 1.4 秒。
- 数据库新增 `audit_pages.minhash` BLOB 列；旧抓取的 `simhash` 列保留不动，重抓后才有新指纹。
- 新增依赖 `datasketch`、`networkx`、`jieba`、`numpy`；打包 spec / bat 同步 collect jieba 词典。
- 全量 72 项单测通过。

## v4.3.0 — 2026-12-06

- 报表新增「分布图」sheet（对标 Excel / Sheets 导出里的图表）：状态码、内链深度、问题类型 Top 10 三张原生 openpyxl 条形图，数据块与图表并排，客户可直接改数据、换图型、复制进月报。
- `report._charts` 复用 `dashboard.distributions` 的同一套口径，图形和界面「分布」面板数字一致；无数据的维度只留表头、不画空图。
- 新增 1 项单测（分布图 sheet 存在、三类数据、图表数量），全量 72 项通过。

## v4.2.0 — 2026-12-06

- 新增「站点图」（对标 Force-Directed Site Graph）：页面当节点、内链当边，取最多 600 页（首页优先 + 内链数排序）跑力导向布局；节点按高/中/低问题着色、按内链数放大，支持滚轮缩放、拖动平移、悬停看 URL 与问题数、双击打开页面、重新布局与导出 PNG。
- 布局算法 `core.audit.graph`：Fruchterman-Reingold 的网格近似（只和 8 邻格算斥力），600 节点约 1 秒，零第三方依赖；同 seed 布局可复现。
- 新增 1 项单测（建图去自链接、问题聚合、布局边界与确定性），全量 71 项通过。

## v4.1.0 — 2026-12-06

- 新增「分布」面板（对标 Dashboard）：状态码、索引状态、内链深度、问题类型 Top 10、响应时间、页面体积六张横向条形图，按严重度着色（绿/橙/红/灰），一键导出 PNG。图表自绘（QPainter），不引 QtCharts，打包体积不变。
- 新增分布聚合模块 core.audit.dashboard：状态码按实际码聚合（0 记为「抓取失败」），响应时间分 <200ms / 200-500ms / 0.5-1s / 1-2s / ≥2s，体积分五档，问题类型带严重度。
- 新增 1 项单测（六类分布计数与分档），全量 70 项通过。

## v4.0.0 — 2026-12-06

- 新增内容近似重复（对标 Near Duplicates）：抓取时对正文算 64 位 SimHash（中文按字二元组 + 英文词），存 `audit_pages.simhash`；诊断阶段按 4 段 16 位分桶找候选，再用汉明距离 ≤ 3 确认，命中双方都报「内容近似重复」并给出相似页面 URL，避免 O(n²) 全量比对。
- 新增移动与无障碍基础检查：`meta viewport` 缺失（中）、表单输入框没有 label / aria-label / placeholder / id（中）、iframe 缺 title（低）、按钮无文字也无 aria-label（低）；解析器新增 viewport / forms / inputs_unlabeled / iframes / iframe_no_title / buttons_empty 字段。
- Excel 新增「移动与无障碍」页：只列有问题的页面，含视口、表单数、缺标签输入框数、iframe 数、空按钮数。
- 数据库沿用同一 `library.db`：`audit_pages` 补上述 6 个字段与 `simhash` 列，老库自动迁移。
- 新增 3 项单测（无障碍字段解析与规则、近似重复命中、报告含移动页），全量 69 项通过。

## v3.9.0 — 2026-12-06

- 新增自动节流重试（对标 Auto Throttle）：遇 429 / 503 先看 `Retry-After`，没有就按 2s、4s 指数退避，最多重试次数可设（默认 2）；重试后取回的页面记 `throttled` 次数，新增「抓取被限流（429/503）」提示，概览里能看到被限流页数。
- 新增「分段」分析（对标 Segments）：自定义 URL 正则分组，名称 + 正则两列可增删改、可恢复默认、自动保存；运行后列出每段的 URL 数、可索引、错误页、问题数（高/中/低），先命中先算，没命中的进「未分组」；可导出两页 Excel（分段、分段明细）。
- 报告可品牌化（对标 Report Branding）：设置里填「报告标题」「客户 / 项目」，导出的 Excel 首屏多一页封面（标题、客户、站点、抓取时间、规模），有分段规则时再加「分段」页。
- 抓取支持代理与自签证书：设置里可填 HTTP/HTTPS 代理（如 `http://127.0.0.1:7897`），可勾选忽略证书错误，适合内网或测试站。
- 数据库沿用同一 `library.db`：`audit_pages` 补 `throttled` 列，老库自动迁移。
- 新增 3 项单测（429 重试与限流规则、分段统计与导出、封面与分段页），全量 66 项通过。

## v3.8.0 — 2026-12-06

- 新增断点续抓（对标 Resume Crawl）：待抓队列实时写 `audit_queue` 表，停止、崩溃、被 URL 上限截断的抓取都算「未完成」；工具条新增「继续未完成」，用原记录的配置接着抓，已抓页面跳过、不产生重复行。一条抓取记录全程复用同一个 `run_id`。
- 新增 PDF 解析（对标 PDF 处理）：抓到的 PDF 用 pypdf 取页数、标题与正文词数，明细表带 `pdf_pages` 列，并新增「PDF 页面（无 HTML 版本）」规则提示补 HTML 版；坏文件静默降级，不影响抓取。
- 新增链接位置识别（对标 Link Position）：解析锚点时记录所在区域（nav / header / footer / main / aside），`audit_links` 加 `pos` 列，内链分布表新增「主要位置」列，能看出导航/页脚链接的分布。
- 新增「站点结构」目录树（对标 Site Structure）：把 URL 路径折成树，每层显示页面数与问题数，问题层标色，双击可查看代表 URL。
- 修一处边界：抓取因 `max_urls` 截断而停下时，之前会被记成 done；现在队列非空即记 stopped，可直接续抓。
- 数据库沿用同一 `library.db`：新增 `audit_queue` 表，`audit_pages` 补 `pdf_pages` 列、`audit_links` 补 `pos` 列，老库自动迁移。
- 依赖新增 pypdf，打包 hiddenimports 与 `打包exe.bat` 已同步。
- 新增 5 项单测（停止后续抓不重抓不重复、PDF 坏文件降级、PDF 规则、链接位置、结构树折叠），全量 63 项通过。

## v3.7.0 — 2026-12-06

- 新增「对比两次抓取」（对标 Crawl Comparison）：任选两次历史抓取，按 URL 比对新增 / 消失、状态码变化、标题变化、新出现的问题与已修复的问题；一页一览，可导出四页 Excel（对比概览、新增与消失、状态与标题、问题变化）。
- 新增「生成 Sitemap」：从抓取结果直接导 `sitemap.xml`，只收 200、可索引、canonical 为空或指向自己的 HTML 页（canonical 到别处的页面不进），单次上限 5 万条，可选 gzip。
- 新增资源统计：解析时统计每页外链 JS / CSS 数量，资源 URL 单独进 `audit_resources` 表；Excel 新增「资源清单」页（JS/CSS/图片被多少页面引用），明细表加 JS、CSS 两列；新增「外链 JS 过多」「外链 CSS 过多」两条规则。
- 新增「正则检索」（对标 Custom Search）：用正则跨 URL、标题、描述、H1、canonical 以及自定义抽取列检索，命中页与命中片段直接列出，双击可打开页面。
- 新增 Custom JavaScript：渲染模式下可填一段 JS 表达式（如 `document.querySelector('.price').textContent`），每页执行结果进「自定义JS」抽取列，失败只记一行错误不中断抓取。
- 新增命令行：`python -m core.audit.cli --site https://x.com --excel out.xlsx`，支持 `--list` / `--sitemap` / `--render` / `--shots` / `--csv` / `--sitemap-out` / `--include` / `--exclude` / `--db`，适合挂计划任务或 CI；退出码 0/1/2 可直接判断。
- 数据库沿用同一 `library.db`：新增 `audit_resources` 表，`audit_pages` 补 `js_files / css_files` 列，老库自动迁移。
- 新增 6 项单测（对比计数、对比导出、Sitemap 过滤与 XML、正则检索、资源聚合、CLI 全链路导出），全量 58 项通过。

## v3.6.0 — 2026-12-06

- 起始方式补齐三种：普通站点抓取（跟随内链）、网址列表文件（txt/csv，一行一个，自动去重去注释）、XML Sitemap（支持 sitemapindex 递归取子图、纯文本 sitemap、本地或远程文件）。列表 / Sitemap 模式下每个地址都按种子起抓，域名从首个地址推断。
- 新增 JS 渲染：用项目内置 Chrome（vendor\chrome-win64，经 `core.audit.renderer` 直接交给 Playwright 启动），等 `render_wait_ms` 后取渲染后的 DOM 再解析，SPA、懒加载、前端注入的标题/H1/价格都能抓到；渲染串行执行，开启时抓取自动降到单线程；可选每页截图，落在 `%LOCALAPPDATA%\IndexChecker\audits\shots\<host>_<时间>\`。
- 新增自定义抽取（对标 Custom Extraction）：CSS 选择器 / XPath / 正则三种取法，可只取元素属性（如链接 href、图片 src），每页多列，值以 ` | ` 合并并截断；结果独立存 `audit_extract` 表，Excel 多一页「自定义抽取」，CSV 也能单独导出。规则在「抽取规则」对话框里增删，存在 `audit/extract_rules`。
- 新增 CSV 导出：问题清单 / URL 明细 / 自定义抽取三个 UTF-8-BOM 文件，一次落到 `audits\csv_<host>_<时间>\`，Excel 双击不乱码。
- URL 明细与 Excel 明细表新增「渲染」列，能看出哪些页面是渲染后解析的；「概览」统计里带渲染页数与抽取规则数。
- 数据库沿用同一 `library.db`，新增 `audit_extract` 表；老库自动迁移补 `audit_pages.rendered` 列，不需要重建。
- 依赖新增 lxml 6.2 + cssselect（CSS/XPath 解析），打包 hiddenimports 与 `打包exe.bat` 已同步。
- 新增 7 项单测（CSS/XPath/正则抽取、坏规则不崩、Sitemap 解析、列表读取、列表模式抓取、CSV 导出），全量 47 项通过；另用本地假站实测内置 Chrome 渲染链路通过（2 URL，含 JS 注入标题与价格，截图 2 张）。

## v3.5.0 — 2026-12-05

- 新增独立模块「整站审计」：输入域名即可整站抓取，按技术 SEO 口径诊断并出 Excel，对应 Screaming Frog 的抓取 / 诊断 / 报告主线。侧栏新增第五个入口，原有四个页面与查询流程零改动。
- 抓取内核用标准库实现：BFS + 线程池（默认 8 并发）、robots.txt 遵守、跳转链记录、gzip/deflate 解压、超时与重试上限、Cookie / UA 自定义、子域名开关；解析器自写容错 HTML 解析（标题、描述、H1/H2、canonical、hreflang、图片 alt、JSON-LD、锚文本、正文词数），不引第三方依赖。
- 数据结构与关键词库共用 `library.db`，但独立建表：`audit_runs / audit_pages / audit_links / audit_issues`，按 `run_id` 隔离每次抓取，历史可回看；WAL 模式，抓十万级 URL 边抓边落库不占内存。
- 诊断规则 30 条：状态码、跳转链、标题缺失/过长/重复、描述缺失/过短/重复、H1 缺失/多个、canonical 指向外部、noindex 被内链、图片缺 alt、混合内容、非 HTTPS、孤岛页、内链深度、内容重复、URL 参数/大写/过长/下划线、目录过深、响应过慢、体积过大、结构化数据缺失、语言未声明等。
- 导出 Excel 五个 sheet：概览、问题清单、URL 明细、跳转、内链分布；表头冻结、列宽与严重度底色按报告习惯排好。
- 新增 6 项单测（解析、规则、离线抓取），全量 40 项测试通过。

## v3.4.0 — 2026-12-05

- 新增明暗主题切换：侧边栏底部「浅色 / 深色」两枚胶囊，选择写入 `ui/theme`，下次启动沿用；查询进行中禁止切换并给出提示。
- 配色拆成 `_LIGHT / _DARK` 两套令牌，样式表由 `build_style()` 现算；`set_theme()` 同时把新令牌推给已加载的 `ui_*` 模块，避免样式换了、表格文字仍是旧色。
- 深色下重配语义色与 soft 底色（成功 / 警告 / 危险 / 信息、链接、选中行、命中行、异常行、控制台、tooltip），标签与状态徽标在深底上保持可读。
- 状态圆点从内联 `setStyleSheet` 改为 `DotPending / DotHit / DotMiss / DotError` 具名样式，跟随主题变化；侧栏版本号改为独立一行右对齐，给主题胶囊让位。
- 新增主题回归测试：切换后样式表、模块令牌、按钮状态与持久化值都要同步。

## v3.3.7 — 2026-11-26

- 修复 Excel 报告「命中明细」「分页明细」的截图被压成 116×72 缩略图：不再裁剪页面顶部、不再缩放重采样，直接把原图字节嵌进 xlsx。单元格里只按 160×300 的框做显示缩放，保持完整页面和原始分辨率；在 Excel 里点开图片或另存图片，取到的就是原始截图。
- 截图列宽从 18 调到 24，行高按图片显示高度自动计算（最低 58、最高 409），避免原图被压扁或盖住相邻行。
- 新增回归测试：解包 xlsx 比对 `xl/media` 里的图片尺寸必须与源图一致，并校验单元格内的显示尺寸没有越界。

## v3.3.6 — 2026-11-25

- 提升文字对比度：次级文字 `#7C8799 → #5F6B7C`（3.6:1 → 5.4:1），主正文色加深到 `#4D596C → #445066`（8.1:1）；成功/警告/危险/信息四组语义色同步加深，标签和状态不再发灰。表头字号从 11 提到 12。
- 关键词库勾选框从 16px 放大到 18px、勾图标 12→14px，未选边框加深到 `#8A94A6`（3.1:1 图形对比度），选中为橙底白勾；表头空列改为「选」并居中，避免不知道这列是干什么的。修掉批量刷新时 `blockSignals` 阻断导致「橙底 + 文字对勾」重叠的隐患。
- 引擎芯片选中态增加 1px 橙色描边、文字用深橙加粗；未选中边框加深，选中范围一眼可辨。
- 查询设置代理说明缩短一行，消除末尾「口。」孤字换行。

## v3.3.5 — 2026-11-25

- 关键词库页重构信息层级：去掉与筛选标签重复的统计条和底栏；状态与命中分布合并成一列；逐行重复的目标 URL 收进品牌行（可点击打开），只有单独覆盖 URL 的关键词才显示「自定义」标记；最近查询压缩成「今天 10:17」；行内操作改为文字链接；固定列宽适配 1366 屏，不再出现横向滚动条。
- 查询设置改为四张分区卡片、左右两列配平：引擎改为 2×2 可点芯片；翻页/延迟/重试/截图等表单按两列对齐；代理输入框统一等宽、占位改为「未配置（直连）」；输出目录显示路径开头并提供完整路径提示；底部浏览器信息和按钮同栏。
- 数字输入框改用自绘圆角上下箭头，替换系统原生小三角；勾选框文字恢复正文色，避免像禁用态。

## v3.3.4 — 2026-11-25

- Excel 报告「命中明细」和「分页明细」的截图列改为嵌入缩略图：截取页面顶部按比例缩放（最长边 116×72），行高 58、列宽 18，单元格不再写本地图片路径；图片缺失时退回文件名。打包同步带上 Pillow。

## v3.3.3 — 2026-11-25

- 修复查询任务页右上角统计条一直停在「命中 0 · 任务 0 · 页面 0」：分类统计渲染时引用了未导入的 `TYPE_TEXT_COLOR`，每来一页就抛 `NameError`，后面的统计刷新被跳过；补上导入并加回归测试，结果表、分类统计、命中统计同步更新。

## v3.3.2 — 2026-11-24

- 修复查询设置里的勾选框被窗口底色刷成整条灰块、勾选态退回纯文字对勾的问题，恢复 16px 圆角橙底白勾。
- Excel 汇总页的参数区由竖排 11 行改为横向一行：目标域名、品牌（直接写品牌名，超过 5 个显示前 5 个和总数）、开始/结束时间、关键词数、引擎数、翻页上限、任务数、命中任务数、命中记录数、检查页数各占一列，结果表从第 5 行开始。
- 谷歌未配置代理时的提示改为如实说明：仍会直连尝试，网络不通则逐个任务记为异常，不再声称会跳过该引擎。

## v3.3.1 — 2026-11-24

- 界面统一到 `ui_theme.py` 一套设计令牌：字号收敛为 11/12/13/15/20/26 六档，字重 400/600/700/800 四档，颜色、间距、圆角、控件高度全部令牌化。
- 页面与五个对话框的内联 `setStyleSheet` 全部替换为具名样式（PageTitle / DialogTitle / FieldLabel / Caption / Status* / Tag* 等），按钮、输入框、表格、卡片尺寸统一。
- 查询设置改为双列布局（左：引擎 + 代理；右：查询范围 + 输出），窗口 900×500，1366×768 屏幕也能完整显示；验证码与「每页截图」合并到一行。
- 勾选框补上白色对勾图标（`assets/check.png`），打包脚本与 spec 同步带上该资源。
- 工作台、报告中心改用统一空态组件（标题 + 说明 + 可选按钮），不再只摆一行灰字。
- 状态与命中徽标改为贴合文字高度的圆角标签；表格滚动条、输入框、工具栏视觉统一；关于页的运行日志路径显示真实目录。
- 选择块统一为 16px 圆角方框：全选框、表格行选择块、查询设置的勾选框同一尺寸，选中都是橙底白勾。
- 按钮补齐禁用态：主按钮不再变土黄，改成中性浅灰；次要按钮和删除按钮禁用时保持描边、文字转浅灰，不再“消失”在条上。
- 查询任务页的「命中类型」从裸勾选框改为和页面卡片一致的条状容器，左侧说明、右侧命中统计对齐。
- 第二轮统一：字号去掉 17/18/22/28 四个越档值（Logo 单独两档 18/26，统计数字改用 20）；表格行高收敛为 44（原 38/40/42/44/48 混用）；工具栏、批量条、页脚横向边距统一 16；标签圆角统一 6、勾选框 4 并纳入令牌；品牌点与统计点统一 6px，品牌分组去掉重复色点。
- 查询任务的「查询结果 / 分类统计 / 运行日志」由带下划线的 QTabBar 改为与关键词库一致的胶囊切换，放在白色工具条上。

## v3.3.0 — 2026-11-24

- 关键词库改为“品牌持有 URL”：先新建品牌并设置目标 URL，关键词默认继承品牌 URL。
- 导入支持一行一个关键词（按当前选中品牌继承 URL），同时兼容两列、三列写法。
- 品牌行新增「改 URL」「加词」，改品牌 URL 会同步仍在用旧 URL 的关键词，单独改过 URL 的关键词保持原样。
- 新增关键词时选品牌自动带出品牌 URL，仍可单条覆盖。
- 百度等触发安全验证时自动重启该引擎的浏览器会话（保留 profile / Cookie）再重试，默认 3 次、间隔约 5 秒，查询设置里可调；可见模式先等人工过验证，次数用完才记异常。
- 新增「模拟人工搜索」（默认开启）：会话先访问引擎首页，每个关键词先看一眼目标页，再从首页搜索框逐字输入回车，第 2 页起才直接翻页；翻页间隔改为在平均值附近随机浮动。百度新版 AI 搜索框回车仍进经典结果页，头条因首页跳转资讯站不做输入框路径。
- 查询设置里新增「预热网址」输入框（逗号分隔、只认 http 开头），配置项为 `warmup_urls`，CLI 仍可用 JSON 写入。
- 旧库自动补建品牌记录，无需重新导入。
- 修正 CLI 描述漏掉头条搜索。

## v3.2.1 — 2026-11-23

- 头条搜索首屏等待选择器改为 `div.text-xl`，首次解析不到自然结果时自动重试一次。
- 头条聚合卡片后缀扩展到视频、小视频、用户、图片、直播、微头条、问答、话题、相关。
- 头条找不到“下一页”时按末页处理，不再抛出异常。
- 自然排名改为按前面页实际自然结果数累计，适配头条等每页条数不固定的引擎。
- 界面辅助字号统一上调，查询结果表加宽引擎和命中类型列。
- 同步关键词库、查询设置、关于、真实查询结果和头条真实查询截图。

## v3.2.0 — 2026-11-23

- 新增头条搜索：普通自然结果、聚合卡片和跳转链接分开处理。
- 支持头条“下一页”翻页并沿用首屏 `search_id`。
- 查询设置、代理测试、CLI 引擎参数和报告接入头条搜索。

## v3.1.0 — 2026-11-22

- 自然排名按全局连续位次显示。
- 命中截图默认只保存标注图，框选命中位置并标注类型 / 自然排名。
- 补充真实百度、必应、谷歌查询截图和验收记录。

## v3.0.0 — 2026-11-21

- 关键词库改为按品牌分组，每个关键词绑定独立目标 URL。
- 支持多品牌勾选批量查询、品牌重命名 / 合并和导入校验。
- 查询结果按品牌专区、聚合卡片、竞价广告、自然排名四类分开统计。
- 桌面端改为工具型全宽表格与紧凑状态条，导入使用弹窗。


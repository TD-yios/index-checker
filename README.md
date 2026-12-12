# 收录查询工具（百度 / 谷歌 / 必应 / 头条搜索）

Windows 桌面端的多品牌关键词收录查询工具。关键词库按品牌分组，每个关键词绑定自己的目标 URL，支持一次勾选多个品牌的多个关键词批量查询；命中后截图存档，结束后把结果回写到关键词库，并生成 Excel / CSV 报告。工具自带 Chrome 内核，换电脑不用另外安装浏览器。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[GitHub 仓库](https://github.com/TD-yios/index-checker)


## 功能

- 关键词库按品牌分组：每个品牌一个分组行，品牌下可放多个关键词，每个关键词独立目标 URL
- 品牌持有目标 URL：先新建品牌并填 URL，品牌里的关键词一行一个导入，默认继承品牌 URL；个别关键词仍可单独覆盖
- 百度等触发安全验证时自动重试：关闭并重启该引擎的浏览器会话（profile 和 Cookie 保留），再打开该页；默认 3 次、间隔约 5 秒，次数用完才记异常
- 品牌和关键词可编辑：支持品牌重命名、目标品牌同名时合并；单条关键词的品牌 / 关键词 / URL 可完整修改
- 多品牌批量查询：勾选任意关键词，跨品牌一起查询；也支持按品牌整组查询
- 导入先校验：选品牌后一行一个粘贴关键词，也兼容两列 / 三列或选择 Excel / CSV / TXT，预览里直接标出“可导入 / 重复跳过 / 缺少 URL”，只导入有效行
- 查询结果与关键词库联动：查询结束后自动写回最近查询时间、状态、命中摘要和所用引擎
- 四大引擎：百度、必应、谷歌、头条搜索（每个引擎可单独配置代理，查询设置里可先点「测试」检查连通性）
- 桌面工具化：单实例运行、Ctrl+N / Ctrl+I / Ctrl+F / F5 / Ctrl+Q 快捷键、每次查询生成 JSONL 运行日志
- 内置 Chrome 内核：本机有 Chrome 时优先用本机，没有则自动用随工具打包的 Chrome
- 翻页次数可控：每个关键词 1–20 页，可设置命中即停（仅自然结果命中时停，品牌专区/广告命中会继续翻页，方便拿自然排名）
- 命中判定按真实 URL，不依赖页面上显示的域名文本
- 只查自然排名：一键屏蔽竞价广告、品牌专区、聚合卡片，只有自然结果算命中，排名也只按自然结果计
- 目标 URL 锁定具体链接：按 host + 完整路径比对（忽略 http/https、www.、末尾斜杠、查询参数），只认这一条页面的排名，不再整个域名都算
- 品牌专区、聚合卡片、竞价广告、自然排名四类命中分开统计，界面可按类型筛选
- 自然排名按全局连续位次显示：默认按前面页实际自然结果数累计；百度/必应/谷歌一页通常 10 条，第 2 页第 2 位为 `#12`；头条等一页实际条数不同的引擎按实际条数累计，不再强行按 10 条补位；品牌专区、聚合卡片、竞价广告不占自然位
- 命中页自动整页截图，并在截图上框选命中结果、标注 `#12 自然排名` 或对应类型；只保留标注图
- 可选截图：搜索框下拉词（真实联想面板 + 词条写入报告）、结果页「相关搜索 / 大家还在搜」区块；两类截图随报告一起嵌入 Excel
- 输出文件：汇总 CSV + 命中明细 CSV + 分页明细 CSV + 三张表的 Excel + 截图目录
- 报告中心记录每次查询的输出目录，历次报告即使更换过输出目录也能打开
- 查询历史按批次留存每个关键词 × 引擎的结果，和上一批次对比新收录、掉收录、排名升降，可筛选并导出 CSV

## 查询历史（v6.44.0）

侧栏「查询历史」按批次保存每次查询，不和报告文件绑定，换输出目录也能回看。

- 每个「品牌 + 关键词 + 引擎」一条记录，含状态、命中数、首现页、自然排名和摘要。
- 选中批次后自动和上一批次对比，标出「新收录 / 掉收录 / 上升 N 位 / 下降 N 位 / 恢复命中 / 本次异常」，可按变化类型筛选。
- 批次列表显示关键词数、引擎数、命中/未命中数和运行状态；双击批次或点「打开目录」回到当次输出目录。
- 「导出本次 CSV」导出当前筛选结果；进程异常退出时，遗留批次会在下次启动标成「已中断」。

## URL 提交（v6.43.1）

侧栏「URL 提交」是独立的主动推送模块，读写自己的 `submit_*` 表，不碰关键词库和查询流程。查询结果表可右键「加入 URL 提交」，把目标 URL 直接带到提交页。

- 四个通道：百度普通收录（已验证站点 token）、百度未验证站点（账号 CK 协议）、必应 Webmaster URL Submission、IndexNow。
- 账号隔离：一个 CK / API key 一条账号记录，可绑定固定 HTTP / HTTPS / SOCKS5 代理和期望出口 IP；同一站点可在不同渠道各选一个账号；多个 CK 必须使用不同出口，共用代理或共用直连会被拒绝执行。
- CK 自动切换：勾选账号表下方「CK 自动切换」后，同一站点可以同时选多个 CK；前一个 CK 配额用完、CK 失效或触发验证码时，按账号顺序把剩余 URL 交给下一个 CK，并自动切到该 CK 的代理出口。
- CK 导入：新增/编辑百度 CK 账号时，可点「导入 CK」从文件或剪贴板导入；支持浏览器 Cookie 头、cURL、Cookie 编辑器 JSON、Netscape cookies.txt，自动过滤非百度域并要求包含 BDUSS。
- 批量导入 CK：账号表右上角「批量导入 CK」支持 CSV、JSON、TXT；CSV 表头为 site,cookie,label,proxy_url,proxy_username,proxy_password,expected_ip，JSON 为对象数组或 `{"accounts": [...]}`，TXT 每行 `站点|Cookie|备注`。缺少 BDUSS、站点无效、重复站点+Cookie 的行会被跳过；未填代理可以导入，但多 CK 提交前必须各自绑定独立出口。
- CK 提交前会先检查一次登录态；登录失效、验证码或安全验证会停止该账号剩余 URL，并统一记为跳过，不再逐条等待重试。
- 不静默降级：出口 IP 不一致、代理失效、CK 登录态失效、触发验证码都会单独落状态和日志；不会自动换 IP 重试，也不会借用其他账号的 CK。
- 配额：百度 token 按接口返回的 `remain` 记账，用完即停止后续批次并逐条记「配额用完，未提交」；必应和 IndexNow 按各自批量上限切分。
- 结果：每次提交落 `submit_runs` / `submit_items`，界面显示今日成功 / 剩余配额、逐条状态与 HTTP 返回，可导出 CSV；凭证用 Windows DPAPI 加密存储，列表只显示掩码。
- 使用顺序：新增账号 → 填站点和凭证 → 绑定代理 / 期望 IP → 点「检测 IP / 配置」→ 粘贴或导入 URL → 勾选账号 → 开始提交。
- 说明：百度未验证通道依赖百度账号 Cookie 和页面接口，接口调整时会明确报错；请只提交自己有权提交的站点。

## 整站审计（v6.40.0）

侧栏「整站审计」是独立模块，只读写自己的 `audit_*` 表，不碰关键词库和查询流程。

- 输入域名即整站抓取，默认 3000 URL、8 线程、深度 8；设置里可改 URL 上限、深度、并发、超时、请求间隔、是否遵守 robots、是否含子域名、是否跟随 nofollow，也可填 Cookie 抓登录后页面。
- 抓完自动跑 150 余条诊断规则：状态码、跳转链、标题/描述缺失与重复、H1、canonical、noindex 被内链、图片 alt、混合内容、非 HTTPS、孤岛页、内链深度、内容重复、URL 规范、响应与体积、PDF 页面等，按高/中/低分级。
- 左侧按问题类型聚合，点一类即筛出对应 URL；右侧 URL 明细可按 URL/标题搜索、只看有问题，双击直接打开页面。
- 「验收报告」：把本次结果、与上次抓取的对比、已修复清单（含具体页面）、待办 Top10 和最近抓取趋势拼成一份 Word，标题 / 基本信息表 / 结论 / 趋势表 / 已修复表 / 待办表 / 口径说明齐全，可以直接发给客户签字（python-docx 生成，无需装 Office）。
- 「导出报告」生成五个 sheet 的 Excel：概览、问题清单、URL 明细、跳转、内链分布。
- 趋势可下钻：点折线任意一个折点直接切到那次抓取（下拉同步跳过去）；左上「全部规则」可换成任意一条规则，只看它自己的走势——已修掉的规则也在列表里（列的是趋势窗口内出现过的），不会因为「这次没了」就查不到；单规则视图纵轴按 0~6 自适应，不会把 3 条压成一条贴地的线。
- 同一站点抓过两次以上时，指标条下面自动出现「站点趋势」：一条问题总数实线 + 一条高风险虚线，配一行结论（最近 N 次、问题 58 → 24 条、最少/最多是哪一次）；自己用 QPainter 画，不引 QtCharts，包体不加一分。
- 每次抓取在 `audit_runs` 留一条记录，顶部下拉可回看历史抓取；数据量和关键词库共用一个 `library.db`，表名独立。
- 起始方式三选一：直接抓站点（跟随内链）、导入网址列表文件（txt/csv 一行一个）、导入 XML Sitemap（支持 sitemapindex 递归与纯文本 sitemap）。
- 可开启 JS 渲染：用项目内置 Chrome（vendor\chrome-win64）跑 Playwright，等页面渲染完再解析，SPA / 前端渲染站点的标题、H1、价格等才抓得到；渲染串行走单线程，可选每页存一张截图。
- 自定义抽取：设置里按行配 CSS / XPath / 正则（可只取某属性），结果进 `audit_extract` 表，Excel 多一页「自定义抽取」，也可单独导 CSV。
- 渲染前后对比 9 条：开着 JS 渲染抓取时，同一 URL 的原始 HTML 与渲染后 DOM 一起比对 —— 标题 / 描述 / H1 被 JS 改写、标题 / 描述 / H1 / canonical 只在渲染后才出现、canonical 渲染前后指向不一致、noindex / nofollow 只存在于原始 HTML（对齐 SF 的 Only in HTML / Only in Rendered HTML 系列）。
- hreflang 双向确认：除了原有 10 条（返回链接、重复、代码、自引用、x-default、目标状态、返回页 noindex / 非 canonical），再补「hreflang 目标未链接」（声明的语言版本页面上没有 `<a>` 入口）与「hreflang 确认页不一致」（本页声明 fr，目标页自引用却写 de）。
- 链接与跳转（对齐 SF 的 Redirects / Response Codes 视图口径）：内链指向 404 页、内链指向会跳转的中间地址、canonical 写的是跳转页、重定向链超过 3 跳，都会单列出来，并给出示例 URL。
- 登录认证：设置里可选「不需要登录 / HTTP Basic / 表单登录」。表单登录会先 GET 登录页收集 hidden 字段（csrf token 一类）再按字段名 POST，成功后把 Cookie 注入整轮抓取；配了认证仍返回 401/403 的页面会单独报「登录状态未生效」，不会和普通 4xx 混在一起。
- CDN 识别：按响应头判定 Cloudflare / CloudFront / Akamai / Fastly / 七牛 / 又拍 / 阿里云 / 腾讯云 / 百度云加速 / Vercel / Netlify / Bunny / Sucuri / Imperva / 华为云 / Google Cloud，结果进「URL 明细」的 CDN 列，不接第三方 API。
- 标题 / 描述像素宽度：SF 的阈值是从它安装包里反编译出来的真实常量 —— 标题 561px（20px 字号）、描述 985px（14px 字号）；用 PIL 加载 Arial 量真实字宽，中日韩等全角字符按 1em 计算，不靠字符数估算。
-「导出 Excel」五个 sheet 或六个（有抽取规则时）；「导出 CSV」一次导出问题清单、URL 明细、自定义抽取三个 UTF-8-BOM 文件，Excel 直接双击可读。
- URL 明细新增「渲染」列，标出哪些页面是渲染后解析的。
- 「对比两次抓取」：任选两次历史抓取按 URL 比对新增/消失、状态码与标题变化、新出与修复的问题，可导出四页 Excel。
- 「生成 Sitemap」：按 200 + 可索引 + 自指向 canonical 过滤后直接导出 sitemap.xml。
- 内容类型与 head 结构（v6.7）：实际字节与响应头声明不符（跨大类才算，用 `filetype` 魔数库识别 PDF/图片等），以及 head 里出现 div/p/img 之类非法元素，共 2 条新规则。
- 结构细节（v6.6）：重复 H1 / 重复 H2、H1 不是首个标题、head 不是首元素、hreflang 在 head 外、hreflang 与 lang 不符、表单 action 指向 HTTP、内部搜索结果页，共 8 条新规则，全在解析器一次遍历里算出。
- 工具条「分页」：沿 rel=next 把一组分页页串成链，逐页看顺序、页码、状态、内链、canonical，标出缺号、顺序回退、断链与标题重复；新增「分页缺页」「分页 canonical 指向其他页」「分页参数风格不一致」三条规则。
- 「对比上次」里双击任意一行，打开该规则的逐页追踪：左边「已修复 N」列出上次报过、这次不再出现的具体 URL，右边「新增 N」是这次新冒出来的页面，第三个页签「两次都报 N」是还没修的；每行带当次的判定说明，双击打开页面，「复制列表」导出这几页 URL。
- 工具条「修复队列」的第二个页签「对比上次」：默认拿同一站点上一次抓取当基准，按规则类型做差，分成「已修复 / 新增 / 变多 / 仍存在 / 已减少」五种状态，红（变多、新增）绿（已修复、已减少）黄（仍存在）着色，并汇总「问题 68 → 30 条、已修复 16 类」与最近 6 次抓取的问题数趋势；可切任意历史抓取当基准、导出对比 CSV。
- 工具条「修复队列」：把问题清单翻成待办——按「影响页数 × 权重（高 3 / 中 2 / 低 1）」排序，每条给出一句最小动作，可按级别 / 分类筛选；动作优先取 SF 语言包里的官方修复建议（覆盖 105 类），本项目自建的 64 类规则走手写 hint；支持导出 CSV 与「复制待办」（Markdown checklist 前 30 条）。
- 工具条「锚文本」：按目标页汇总内链锚文本，一条目标页一行（内链数、锚文本种数、通用占比、问题），右侧列出该页收到的每种锚文本、类型（描述性 / 通用 / 空 / 纯URL）与占比；通用词表直接用「非描述性锚文本」规则那份常量，并新增「锚文本过度集中」（≥20 条内链且单一锚文本占 80% 以上）与「锚文本全是通用词」（≥5 条内链且无一条描述性）两条规则。
- 工具条「hreflang」：把多语言站点按语言组摊成矩阵，行是页面、列是语言代码，格子标出「已回指 / 单向声明 / 目标不可用 / 被指认 / 缺口 / 自引用 / 重复」，问题页签直接复用清单结果。
- 工具条「robots」：解析 robots.txt（组 / Allow / Disallow / `*` 与 `$`、Crawl-delay、Sitemap 指令），按 Google 最长匹配口径判断本次抓到的 URL 和 Sitemap 里的 URL 哪些被挡、被哪条规则挡。
- 工具条「标题描述」：按 SF 像素阈值（561px/985px）判定标题与描述过长/过短/缺失，直接给出「保留前 N 字」的改写文案与建议宽度，可导出 CSV。
- 工具条「SERP 预览」：把每页标题/描述按 561px、985px 上限截断后画成结果卡片（面包屑 + 蓝色标题 + 灰色摘要），标注「截断于第 N 字 / 当前 px / 上限 px」，可按「标题被截断 / 描述被截断 / 两者都被截断」筛选，右侧并排显示未截断原文。
- 工具条「内链权重」：把站内链接图跑 PageRank（damping 0.85，复用 networkx），权重线性映射到 0-100，列出每页的排名 / 内链数 / 权重，支持「零内链」「前 20」筛选；nofollow 与站外链接不计入，同页重复链接只算一条边。
- 工具条「指令」：把 meta robots 与 X-Robots-Tag 合并成每页最终指令集，列 URL / 状态 / 可索引 / 两处原始声明 / 合并结果 / 不可索引原因，支持「不可索引」「带 noindex」「robots 拦截」筛选。
- 工具条「PageSpeed」：按 SF 的口径调 PageSpeed Insights v5（`runPagespeed`，`category=PERFORMANCE` 恒定、另带 SEO + BEST_PRACTICES，超时 120 秒），面板里填 PSI key、选移动/桌面、限定页数后串行测速；每页给出性能/可访问性/SEO/最佳实践四个分数、Lighthouse 实验指标（LCP/CLS/TBT）与 CrUX 实测分位数（LCP/CLS/INP），失败单独记原因；走本次抓取配置的代理（境内访问 googleapis 必需）。只测状态 200 的 HTML 页，结果入库 `audit_psi`。
- 工具条「GSC 收录」：按反编译出的 SF 逻辑接 Search Console URL Inspection（官方 `searchconsole v1` 的 `urlInspection.index.inspect`，请求体只有 `inspectionUrl` + `siteUrl`）。OAuth 走本机回环 + 浏览器授权（`client_secrets.json` 导入到 `~/.index-checker/google/`，token 按 SF 规则判有效：有 refresh_token 或剩余有效期 > 60 秒）；每个 URL 自动匹配最具体的已验证属性（域属性比 host，URL 前缀属性按路径段取最长，同分按返回顺序），一次只查一个 URL、并发 1、失败重试 10 次 × 100ms，每属性每天 2000 次配额用满后短路不再发请求。面板给 20 列（Summary / Coverage / Crawl Allowed / Indexing Allowed / Page Fetch / Crawled As / Last Crawl / 天数 / 两个 canonical / Mobile Usability / Rich Results 及类型、错误、警告），原始响应整段留档到 `audit_gsc.raw_json`。
- 工具条「GSC 流量」：接 Search Console 的 Search Analytics（`POST /webmasters/v3/sites/{site}/searchAnalytics/query`），口径照抄 SF：`dimensions` 固定 `[\"page\"]`、每页 `rowLimit` 25000 按 `startRow` 翻页拉完、搜索类型选「全部」时不带 `searchType`、设备 / 国家 / 关键词三类过滤合并进同一个 `dimensionFilterGroups[0].filters`（关键词可选包含 / 不包含 / 等于）。面板给每页一行 Clicks / Impressions / CTR / 平均排名，并把指标并入本页 HTTP 状态与标题；顶部汇总总点击、总曝光、整体 CTR、平均排名与「站内 200 页里有几页完全没曝光」。日期默认取「今天减 2 天」往前推 N 天（GSC 有 2 天延迟），可筛「有点击 / 无点击有曝光 / 前 10 名 / 无数据页」，结果入库 `audit_gsc_sa`。
- 工具条「Meta 关键词」：盘点每页 `<meta name="keywords">`——关键词个数、拆分后的词表、同组页数（哪些页用了完全相同的一组词，与顺序无关），第二个页签按出现页数排全站关键词频次；可筛「有关键词 / 没有关键词 / 同组重复 / 关键词 5 个以上」。只做盘点，不加排名类规则。
- 工具条「外链」：把下一页指向站外的链接单独收一张表 `audit_external`（来源页 / 目标 URL / 锚文本 / nofollow / rel / 位置），按目标 URL 聚合出链接数、来源页数、nofollow 数，可筛「带 nofollow」「只链了一次」「多页都链」；外链不入内链图、不参与内链权重，nofollow 外链也照样记账（不受抓取时是否跟随 rel 影响）。
- 工具条「Sitemap 覆盖」：Sitemap 声明的 URL 与实际抓取结果做双向差集（抓到但未声明 / 声明但未抓到 / 声明但不可索引），可现场拉 sitemap.xml（自动展开 sitemapindex）再对比。
- 除问题清单外，工具条还有「重复内容」：把完全相同 / 近似重复的页面聚成组，按组看成员与相似度。
- v6.22 修正了问题归属：标题结构、URL 形式、安全响应头、社交标签等十几类问题之前会把整站都记到最后一个抓到的页面上（CSP 报 5 条其实全是同一个 URL），现在各记各的页面，逐页追踪才对得上。
- 规则总量 210 条；对标 Screaming Frog 的 195 个 issue 键（其中 14 个是汇总键，真实规则面 181 条）见 `docs/SF_ALIGNMENT.md`，自检跑 `python tools/sf_parity.py --check`。
- 无障碍：可勾选渲染时跑 axe-core（WCAG 2.0/2.1 A/AA + best-practice），违规按致命/严重/中等/轻微分级，进「axe 无障碍违规」问题，Excel 多一页「无障碍(axe)」。
- 「检索」：全文按词查全站正文（FTS5 索引 + jieba 分词，bm25 排序、命中片段直接列出，对应 SF 的 Lucene 索引检索），也可切到正则跨 URL/标题/描述/H1/canonical/抽取列搜。
- 资源统计：每页外链 JS/CSS 数、资源清单表（Excel「资源清单」页，按被引用页数排序）。
- 自定义 JS：渲染模式下可填一段表达式（如取 .price 文本），结果进「自定义JS」抽取列。
- 命令行：`python -m core.audit.cli --site https://x.com --excel out.xlsx`，同样支持列表 / Sitemap / 渲染 / CSV / sitemap 导出，可挂计划任务。
- 断点续抓：抓取队列落 `audit_queue` 表，中断或被 URL 上限截断的抓取，点「继续未完成」接着抓，已抓过的页面不重抓、不产生重复记录。
- 「站点结构」：把 URL 路径折成目录树，每层显示页面数与问题数，一眼看出哪个栏目最大、问题最集中。
- PDF 解析：遇到 PDF 直接取页数、标题与正文词数（pypdf），并给出「PDF 页面（无 HTML 版本）」提示；链接位置识别 nav / header / footer / main / aside，内链分布表新增「主要位置」列。
- 自动节流：429 / 503 按 Retry-After 或指数退避重试（次数可设），被限流的页面会提示，适合大规模抓取时防封。
- 「分段」：自定义 URL 正则分组，按段看 URL 数、索引状态、错误页与问题分布，可导出两页 Excel。
- 报告品牌化：设置里填报告标题与客户名，导出 Excel 首屏生成封面，交付客户更直接。
- 抓取可走 HTTP/HTTPS 代理，也可忽略证书错误（自签证书站点）。
- 内容近似重复：抓取时给每页算 64 位 SimHash 指纹，诊断阶段用分段桶 + 汉明距离（≤3）找出高度相似的页面，避免改个标题就重复收录。
- 移动与无障碍基础检查：meta viewport 缺失、表单输入框没有 label / aria-label、iframe 没有 title、按钮无文字，Excel 多一页「移动与无障碍」。
- 报告带图表页：导出的 Excel 多一页「分布图」，状态码、内链深度、问题类型 Top 10 三张原生 Excel 条形图直接摆在数据旁边，客户能改数据、换图型、贴进月报，不用再截图。
- 底层改成成熟库：近似重复用 `datasketch` 的 MinHash + LSH（中文先经 `jieba` 分词，对应 SF 的 minhash / hanlp），站点图布局用 `networkx` 的 Fruchterman-Reingold，不再自己写哈希分桶和斥力迭代。
- 拼写 / 可读性 / 语种：英文页用 `pyspellchecker` 查拼写、`textstat` 算 Flesch 阅读难度与年级，`langdetect` 识别实际语种并与 HTML lang 比对；问题清单多「拼写错误」「可读性偏低」「语言声明不符」，Excel 多一页「可读性」。
- 结构化数据：`extruct` 解析 JSON-LD / Microdata / RDFa，按 schema.org 常见类型（Article、Product、BreadcrumbList、FAQPage、Event 等）检查必填项，缺项报「结构化数据错误」，Excel 多一页「结构化数据」。

能力对标与后续版本计划见 `docs/PARITY.md`。

## 关键词库与数据

关键词库保存在：

```
%LOCALAPPDATA%\IndexChecker\library.db
```

字段包括品牌、关键词、目标 URL、目标域名、最近查询时间、最近状态、最近命中摘要、最近引擎。品牌 + 关键词唯一；同一品牌可以挂多个不同 URL 的关键词，不同品牌也可以查同一个关键词。

库里分两层实体：

- **品牌**：品牌名 + 目标 URL，是 URL 的来源，也是分组和批量查询的单位
- **关键词**：挂在品牌下，默认继承品牌 URL；需要时（例如一个品牌有多个落地页）可以给单条关键词改 URL

修改品牌 URL 时，仍在使用旧品牌 URL 的关键词会一起同步；单独改过 URL 的关键词保持原样。旧版只有关键词的库会在启动时自动补建品牌记录，URL 取该品牌第一条关键词。

报告历史索引保存在 `%APPDATA%\IndexChecker\reports.json`，只记录每次查询的输出目录，不复制报告文件。

首次启动时，如果库为空且存在旧版 `%APPDATA%\IndexChecker\last_config.json`，会把旧关键词导入成初始记录，并写入一次性迁移标记；之后以库里的数据为准，清空关键词库后重启也不会再把旧关键词写回。


推荐流程是先建品牌、再导入关键词，粘贴时一行一个即可：

```
品牌：示例品牌　目标 URL：https://www.example.com

关键词（一行一个）：
示例品牌
示例品牌合肥
品牌
```

也兼容两列和三列写法（适合从表格导入）：

```
示例品牌,示例品牌
示例品牌,示例品牌合肥
示例品牌B,示例品牌B,https://www.example.org
```

- 两列：`品牌,关键词`，URL 取该品牌已设置的品牌 URL
- 三列：`品牌,关键词,目标URL`，给这条关键词单独指定 URL
- 单列：只写关键词，使用导入弹窗里选中的品牌
- 目标 URL 支持完整网址或裸域名；裸域名会自动补 `https://`。重复按“品牌 + 关键词”判断。

## 命中判定逻辑（重点）

百度品牌词场景下，结果页的域名位置经常不显示真实域名，而是被替换成品牌名或“官方”标识，例如搜索“示例品牌”时顶部品牌专区只显示“示例品牌-专注家装，筑安心家 官方”。如果只看页面文字，会漏判。

本工具按以下顺序取真实地址：

1. 结果节点 `mu` 属性（百度自然结果）
2. `data-mu` / `data-landurl` 属性（品牌专区、品牌广告，真实地址写在属性里）
3. 跳转链接还原（百度 `link?url=` / `baidu.php?url=`，谷歌 `/url?q=`，必应 `/ck/a?u=`，头条 `sou.toutiao.com/search/jump?url=`，头条的嵌套跳转最多拆三层）
4. 可见域名文本兜底

只有前三步都取不到、且页面可见域名文本命中时，才按文本判定。判定采用域名后缀匹配，`www.xxx.com`、`m.xxx.com`、`hfm.xxx.com` 都算命中 `xxx.com`。

## 快速开始

仓库只提交源码、测试和说明文档，不提交 `dist/`、`vendor/`、`outputs/`、截图和 300MB 级发布包。

### 源码运行

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

也可以双击 `安装依赖.bat` 自动创建 `.venv` 并安装依赖，再双击 `启动工具.bat`。第一次运行如果本机没有 Chrome，可先执行 `准备内置浏览器.ps1` 下载 Chrome for Testing。

### 打包成 exe

```bat
准备内置浏览器.ps1
打包exe.bat
```

`打包exe.bat` 会调用 PyInstaller 构建 `dist\IndexChecker`，并把 `vendor\chrome-win64` 复制到 `browser\` 子目录。整个 `IndexChecker` 文件夹一起拷贝才能免安装运行，不能只拷 exe。

换机器时：

1. 直接拷贝整个 `IndexChecker` 文件夹（含 `browser` 子目录），双击 exe 就能用，不需要安装 Python 或 Chrome。
2. 源码运行需要 Python 3.10+ 和 `requirements.txt`；打包需要 PyInstaller。

浏览器使用顺序：本机 Chrome → 随工具打包的内置 Chrome（Chrome for Testing，品牌版）→ 系统 Edge → Playwright Chromium。内置 Chrome 与真实 Chrome 指纹一致，实测百度品牌词搜索不会掉进安全验证页。

运行自动测试：双击 `运行测试.bat`，或执行：

```bash
python -m unittest discover -s tests -v
```

UI smoke 需要先设置 `IC_UI_SMOKE=1`。

## 界面用法

1. 打开左侧「关键词库」，先点「新建品牌」填品牌名和目标 URL。
2. 在品牌分组行点「加词」，把关键词一行一个粘进去（URL 自动继承品牌）；也可以点「导入关键词」按两列 / 三列从表格导入。勾选要查的关键词；批量条会显示“已选几个关键词、覆盖几个品牌”。也可以点品牌分组行右侧的「查询本品牌」整组查询；分组行的「重命名」可改名或合并品牌，「改 URL」可更新品牌 URL。
3. 点「批量查询」弹出查询设置：搜索引擎、翻页次数、命中即停、后台运行、每页截图、翻页间隔、验证码重试次数、模拟人工搜索与预热网址、各引擎代理、输出目录。代理输入框右侧可点「测试」先检查连通性。
4. 查询过程中在「查询任务」看实时进度：每页状态、命中数、全局自然排名（如 `自然#12`）、截图；「分类统计」按品牌 / 关键词 / 引擎 / 类型展开；「运行日志」保留每个引擎的执行信息。
5. 查询完成后，状态自动回写到关键词库。报告在「报告中心」，可打开 Excel 或对应输出文件夹。

快捷键：`Ctrl+N` 新增关键词，`Ctrl+I` 导入，`Ctrl+F` 搜索，`Ctrl+Enter` 查询已选关键词，`F5` 刷新，`Ctrl+Q` 退出。



“后台运行（无头）”默认开启。遇到百度/必应安全验证时，取消勾选重跑，浏览器窗口会弹出，手工完成验证后工具会自动继续（默认等 90 秒），Cookie 会保存在 `%LOCALAPPDATA%\IndexChecker\profiles` 里，后续一般不再触发。

## 界面规范

所有界面的颜色、字号、间距只从 `ui_theme.py` 取，页面和对话框不再写散乱的内联样式。

- 字号 6 档：11 辅助 / 12 正文 / 13 小标题 / 15 空态标题 / 20 对话框标题 / 26 页面标题。
- 字重 4 档：400 常规 / 600 中等 / 700 半粗 / 800 粗。
- 颜色令牌：`BG / SURFACE / BORDER / TEXT / TEXT_SUB / TEXT_MUTED / PRIMARY / LINK / SUCCESS / WARNING / DANGER / INFO` 及各自的 soft 变体；行底色 `ROW_HIT_BG / ROW_ERROR_BG / ROW_SELECT_BG`；品牌色 `BRAND_PALETTE`。
- 尺寸：按钮高 34、行内小按钮 28、导航高 40、表格表头 40、数据行 44、统计条 64、进度条 12；圆角 4（勾选框）/6（输入框、标签）/8（按钮）/10（卡片）；页面边距 `(24,20,24,16)`，卡片内边距 `(16,14,16,12)`，对话框内边距 `(20,18,20,16)`。
- 视图切换统一用 `TabsBox + FilterTab` 胶囊按钮（关键词库筛选、查询任务的查询结果 / 分类统计 / 运行日志），不再用带下划线的 QTabBar。
- 控件样式用具名对象：`PageTitle / PageSub / SectionTitle / DialogTitle / FieldLabel / Caption / Meta / ValueStrong / PrimaryButton / GhostButton / Status* / Tag*` 等；不要再临时 `setStyleSheet` 拼颜色（品牌色圆点这类运行时取值的除外）。
- 状态用动态属性：`RunStatus[state]`、`ProxyStatus[state]`，改属性后调用 `repolish(widget)` 重刷。
- 空列表统一用 `ui_shared.empty_block(标题, 说明, 按钮文案, 回调)`，不要再单独摆一行灰字。
- 勾选图标为 `assets/check.png`（透明底白色对勾），走 `ui_theme.asset_url()` 解析，打包时需要一起带上 `assets/check.png`。
- 已知例外（有意保留）：Logo 字标用 `FONT_LOGO=18 / FONT_LOGO_LARGE=26` 两档专用字号；侧栏宽 214、搜索框 250、导入文本框 104、预览表 230 这类单点布局尺寸仍在各页面写死；数字框 / 下拉框的上下箭头沿用系统绘制。

### 明暗主题

侧边栏底部有「浅色 / 深色」两枚胶囊切换，选择写入 `QSettings` 的 `ui/theme`，下次启动自动沿用；查询进行中不允许切换（会提示等本轮结束）。

- 主题只改 `ui_theme.py` 里的令牌字典 `_LIGHT / _DARK`，样式表由 `build_style()` 按当前令牌生成，不再有第二份配色。
- `set_theme(mode)` 会重新生成 `STYLE`，并把新令牌推给已经 `import` 过旧值的界面模块（`_sync_modules`），避免出现“样式换了、表格文字还是旧色”。
- 切换后四个页面各刷新一次（查询页重新渲染结果表），把 `QColor(...)` 这类内联取值一起重绘。
- 深色下 `PRIMARY_DARK / LINK / SUCCESS / WARNING / DANGER / INFO` 都换成了适合深底的浅色调，标签底色同步换成暗色 soft 版；状态圆点改用 `DotPending / DotHit / DotMiss / DotError` 具名样式，随主题自动变色。

## 输出结构

```
outputs/20261121_143000/
├── 收录查询报告.xlsx     # 汇总 + 命中明细 + 分页明细，带筛选、类型配色、冻结首行
├── 查询汇总.csv          # 每个品牌×关键词×引擎一行，四类数量分列
├── 命中明细.csv          # 每条命中一行（品牌、关键词、页码、页内位次、全局排名、URL、截图）
├── 分页明细.csv          # 每一页一行
├── baidu/
│   ├── 示例品牌_baidu_p1.png
│   └── 示例品牌_示例品牌合肥_baidu_p1.png
└── bing/
    └── 示例品牌_bing_p1.png
```

汇总表字段：时间、品牌、关键词、目标URL、搜索引擎、是否命中、品牌专区数、品牌首现页、聚合卡片数、卡片首现页、竞价广告数、广告首现页、自然排名数、自然首现页、自然首现页内位、自然首现全局位、命中URL、命中总数、检查页数、状态。“自然首现页内位”是当页自然位次，“自然首现全局位”是按前面页实际自然结果数累计后的全局位次；品牌专区、聚合卡片和竞价广告不占自然位。

命中明细里保留“页码 / 页内位次 / 全局排名”三列：自然结果填完整，品牌专区、聚合卡片、竞价广告留空。

Excel 的“命中明细”按每条命中记录展开，类型列有四种底色，可直接用表头筛选只看品牌专区、聚合卡片、竞价广告或自然排名；“分页明细”保留每一页的状态、命中数与截图路径。


## 关于

左侧导航底部有「关于」入口，窗口标题和「关于」里都会显示当前版本。关于窗口包含：

- 作者：aromer
- GitHub：@TD-yios
- 地址：https://github.com/TD-yios
- **Sitemap 覆盖校验（v5.1）**：以 Sitemap 为起点抓取时，落地 `audit_sitemap` 表，新增 4 条校验——可索引页面不在 Sitemap、Sitemap 里的孤岛 URL（本次没爬到）、Sitemap 含不可索引页（4xx/5xx/noindex）、同一 URL 出现在多个 Sitemap。非 Sitemap 抓取不会产生噪音。
- **HTML 结构与 Canonical 细节（v5.2）**：11 条新规则——缺 head/body、doctype 异常、缺 meta charset、缺 meta viewport、title 在 head 外、canonical 在 head 外/相对路径/带锚点/指向不可索引页/目标无内链。解析器新增 has_head/has_body/doctype/charset/title_in_head/canonical_raw 等字段。
- **分页序列校验（v5.3）**：5 条新规则——分页成环、分页顺序错误（next 页的 prev 不回指）、分页状态码异常、分页未被链接（inlinks=0）、同一页多个 rel=next/prev。
- **OG 分享图与链接安全（v5.4）**：9 条新规则——OG 图 404 / 相对路径 / 超 5MB / 尺寸不符、OG 标签在 head 外、OG 标题/描述重复、JS 伪链接、target=_blank 缺 noopener。新增 `core/audit/ogimg.py` 实际探测分享图状态、体积和像素尺寸。
- **AMP 与 Sitemap 限额（v5.5）**：4 条新规则——AMP 状态码异常、AMP 页面不可索引、Sitemap 超 50MB、Sitemap 超 50000 条 URL；Sitemap 体积与条目数在导入时记录，抓取被截断时不再误报孤岛。
- **锚点与指令（v5.6）**：4 条新规则——锚点失效（`#id` 在目标页不存在）、H1 用图片 alt 顶替、robots 里的 unavailable_after、正文泄漏 JS 代码；新增 `audit_fragments` 表按目标页比对 id。
- **软 404 与表单安全（v5.7）**：2 条新规则——软 404（200 但标题/H1 是 404 文案且正文极短）、HTTP 页面含表单。
- **HTML 统计（v5.8）**：新增 `audit_html_stats` 表、审计页「HTML 统计」弹窗（标签/Class/ID 三个页签，列出现页数与总次数）与 Excel「HTML 统计」页，对应 SF 的 html_tags / html_classes / html_ids 三个 tab。
- **被 Canonical 化与重复路径（v5.9）**：2 条新规则——本页 canonical 指向另一个 200 页（自我降权）、URL 路径出现连续重复目录；同时把 canonicalised / repetitive_path / over_x_chars / amp_missing_canonical 四个 🟡 转 ✅。
- **标题层级与图片尺寸（v6.0）**：2 条新规则——标题层级跳跃（H2 直接跳 H4/H5）、图片缺 width/height（CLS 风险）；同时把 h2 / images 两个 tab 从 🟡 转 ✅。
- **官方文案与阈值对齐**：从 SF 安装包抽出 351 条官方问题说明与修复建议（中英双语），106 条规则已对上；页面体积阈值 500KB→2MB、正文过少 150→200 词按官方定义修正。
- **长度阈值**：按 SF 首选项默认值新增 H1 过长（>70 字符）、H2 过长（>70）、图片 Alt 文本过长（>100）；long_h1 / long_h2 两个过滤项转 ✅。
- **反编译对齐**：CFR 反编译 SF 配置类，取到官方阈值默认值与软 404 真实实现；软 404 改为 37 条短语 + 500 词阈值 + /404 直判；标题过短 30、描述 155/70 三个阈值同时纠正。
- **锚文本与判重对齐**：新增「非描述性锚文本」（SF 13 条默认短语 + 中文补充，整段匹配、跳过自链接）；完全重复 / 近似重复按 SF `onlyIndexableForDuplicates` 只覆盖可索引页面。
- **图片体积**：「图片体积过大」按 SF 100KB 阈值判定；探测为可选项（设置里勾选，每图一次 HEAD / Range 兜底），默认关闭以免拖慢抓取。
- 版本：v6.5.0
- 版权：© 2026 aromer，MIT License
- 运行日志：`%LOCALAPPDATA%\IndexChecker\logs`


## 开源协议

本项目使用 MIT License，版权归 aromer（GitHub: [@TD-yios](https://github.com/TD-yios)）所有。你可以自由使用、修改、分发和商用，但需保留原始版权声明和许可证文本；完整条款见 [LICENSE](LICENSE)。

## 参与开发

- 提交问题或建议：https://github.com/TD-yios/index-checker/issues
- 修改代码后请先运行 `python -m unittest discover -s tests -v`。
- 不要把 `outputs/`、`dist/`、`vendor/`、代理配置、Cookie、关键词库或运行日志提交到仓库。
- 新增搜索引擎时，请在 `core/engines.py` 增加适配器，并在 `core/config.py`、UI 查询设置和测试中同步注册。

## 命令行用法

适合定时任务或批处理。旧版单关键词参数仍兼容：

```bat
python runner.py --keywords "示例品牌,北京装修公司" --domain example.com --engines baidu,bing --pages 3 --outdir outputs\run1
```

多品牌推荐用 JSON 配置：

```bat
python runner.py --config config.json
```

`config.json` 示例：

```json
{
  "tasks": [
    {"brand": "示例品牌", "keyword": "示例品牌", "target_url": "https://www.example.com", "library_id": 1},
    {"brand": "示例品牌", "keyword": "示例品牌合肥", "target_url": "https://www.example.com", "library_id": 2},
    {"brand": "示例品牌B", "keyword": "示例品牌B", "target_url": "https://www.example.org", "library_id": 3}
  ],
  "engines": {
    "baidu": {"enabled": true, "proxy": ""},
    "google": {"enabled": true, "proxy": "http://127.0.0.1:7890"},
    "bing": {"enabled": true, "proxy": ""},
    "toutiao": {"enabled": true, "proxy": ""}
  },
  "max_pages": 3,
  "stop_on_hit": true,
  "screenshot_on_hit": true,
  "screenshot_all_pages": false,
  "headless": true,
  "captcha_retry": 3,
  "humanize": true,
  "warmup_urls": [],
  "delay_min": 2.0,
  "delay_max": 4.0,
  "output_dir": "C:\\path\\to\\outputs\\run1"
}
```

命令行运行时输出 JSON Lines 事件流（`start` / `page` / `task_done` / `progress` / `done`），便于接入其他系统。常用开关：`--captcha-retry N` 调整重启重试次数，`--no-humanize` 关闭模拟人工搜索（直接打开结果页，速度快一些）。

## 实现说明

- 桌面端使用 Python 3.13 + PySide6；Playwright 驱动浏览器，按“本机 Chrome → 内置 Chrome → 系统 Edge → Playwright Chromium”顺序自动选择
- 内置 Chrome 为官方 Chrome for Testing 品牌版，UA、TLS 指纹与真实 Chrome 一致，实测百度品牌词不会触发安全验证
- 每个引擎独立持久化 profile（`%LOCALAPPDATA%\IndexChecker\profiles`），Cookie 复用；换浏览器内核时 profile 分开存放，互不干扰
- 每个任务独立携带品牌、关键词、目标 URL，查询时按任务循环，同一品牌多个 URL 也不会串
- 每页加载后先等结果容器出现，再解析；百度品牌专区取 `#top-ad`，自然结果取 `tpl=www_*` 节点，广告取 `u2a6nht` / `ec_` / `[data-placeid]`，其余结果卡片归为聚合卡片；必应自然结果取 `li.b_algo`、广告取 `li.b_ad`；谷歌自然结果取 `#rso` 内卡片、广告取 `#tads` / `#tadsb` / `#bottomads`；头条搜索取 `div.cs-card-content` 内带 `div.text-xl a` 的结果卡片，视频 / 小视频 / 用户聚合卡片单独归为聚合卡片、不占自然位，跳过页首“头条热榜”，翻页点击“下一页”以沿用首屏 `search_id`
- 自然结果排位单独计数（广告、卡片不占自然位），因此“自然第 1 位”与页面第几条不是一回事
- 默认开启“模拟人工搜索”：会话启动先打开引擎首页（可再逛预热网址），每个关键词先看一眼自己的目标页，再回首页搜索框逐字输入关键词并回车，得到带 referer 的自然结果页；第 2 页起才直接翻页。每页条数不是 10 时退回直连，保证分页口径一致
- 翻页间隔在界面给的平均值上下浮动（约 0.7–1.5 倍，外加随机抖动），避免整齐的固定节奏
- 百度新版首页的搜索框已是 AI 输入框（`#chat-textarea`），回车仍会进入经典 `/s?wd=` 结果页，不需要额外适配
- 头条搜索的 `so.toutiao.com` 会跳转到资讯首页，所以头条不做“输入框回车”，只保留先访问首页的预热
- 触发安全验证时记录状态并截图，按“重启该引擎浏览器会话”的策略重试

## 目录结构

```
index-checker/
├── app.py               # 桌面端主窗口（左侧导航 + 页面切换）
├── runner.py            # 查询入口（CLI / 供界面子进程调用）
├── core/
│   ├── browser.py       # 浏览器探测：本机 Chrome / 内置 Chrome / Edge / Playwright
│   ├── config.py        # 配置、多任务 tasks 校验、域名归一化
│   ├── engines.py       # 四引擎适配、结果解析、跳转还原、命中判定
│   ├── checker.py       # 浏览器会话、多任务调度、截图、事件输出
│   ├── proxy.py         # HTTP / HTTPS 代理校验与连通性测试
│   ├── library.py       # SQLite 关键词库、品牌 URL、品牌重命名 / 合并、导入校验、状态回写
│   └── report.py        # CSV / Excel 报告
├── ui_shared.py         # 全局样式、RunnerThread、状态条、单实例、运行日志
├── ui_dialogs.py        # 新增 / 编辑关键词、品牌管理、导入校验、查询设置、关于
├── ui_library.py        # 关键词库页（品牌分组、勾选、批量操作）
├── ui_query.py          # 查询任务页（进度、结果、分类统计、日志）
├── ui_pages.py          # 工作台 / 报告中心
├── tests/               # 核心单元测试 + 可选 UI smoke
├── assets/              # 应用图标（app.ico 放大镜版 / app_plain.ico 简版备用）
├── requirements.txt
├── 启动工具.bat
├── 安装依赖.bat
├── 准备内置浏览器.ps1   # 下载/更新 Chrome for Testing
├── 打包exe.bat
├── CHANGELOG.md
├── LICENSE
└── outputs/             # 默认输出目录（不提交）
```

`dist/`、`vendor/`、`outputs/` 和运行日志都在 `.gitignore` 中，不进入仓库。

## 常见问题

**Q：关键词库里的状态什么时候变？**

查询过程中显示“查询中”；每个任务结束后写回一次结果；全部结束时按引擎聚合为已命中 / 未命中 / 异常。异常会保留摘要，方便判断是网络、验证码还是页面结构问题。

**Q：为什么百度结果里没看到域名，工具却判断命中了？**

品牌专区/品牌广告把域名位置换成了品牌名，真实地址在 `data-mu` 属性里。工具读的是真实地址，截图里也能看到“官方”标识那块就是命中位置。

**Q：提示百度安全验证怎么办？**

工具默认会自动重试：触发验证后关闭这个引擎的浏览器会话、重新启动（profile 和 Cookie 保留），再重新打开该页；默认重试 3 次、间隔约 5 秒，查询设置里可调「验证码重试次数」，0 表示不重启直接记异常。没有勾「后台运行」时，会先给你 90 秒在窗口里手动过验证，没通过再自动重启会话。重试通过就继续解析，次数用完才把这一页记为“安全验证”并停止该关键词（状态里会注明重启重试了几次）。想少触发验证，更有效的是保持「模拟人工搜索」开启：先访问自己的目标页、再从引擎首页搜索框逐字输入回车，间隔也带随机，比直接打开 `/s?wd=` 更像真人；代价是每页多 2–5 秒。同一区域的「预热网址」可以再填几个跟自己业务相关的页面（你自己的站点、公众号主页之类，逗号分隔、只认 `http` 开头），会话启动时先逛一遍再开搜；不填就只逛引擎首页。还可以把翻页间隔调到 4–6 秒、减少一次查询的关键词数量。

**Q：换一台没有装 Chrome 的电脑还能用吗？**

能。打包版已内置 Chrome（`dist\IndexChecker\browser\chrome-win64`，约 450MB），拷贝整个 `IndexChecker` 文件夹过去即可，不需要安装浏览器或 Python。界面上会显示当前用的是本机 Chrome 还是内置 Chrome。

**Q：内置浏览器怎么更新？**

在项目目录运行 `准备内置浏览器.ps1` 会下载最新的 Chrome for Testing 稳定版到 `vendor\chrome-win64`，然后重新执行 `打包exe.bat`，会自动复制到 `dist\IndexChecker\browser`。

**Q：谷歌一直网络超时？**

谷歌需要代理。先启动 v2rayN、Clash 等客户端，提供本地 HTTP 代理端口；在“查询设置-代理设置-谷歌”里填 `http://127.0.0.1:7890` 这类地址，点右侧「测试」确认能访问 Google，再开始查询。工具只接受 HTTP / HTTPS 代理，不直接导入 `sub://` 订阅链接。

**Q：想用订阅节点怎么办？**

把订阅导入 v2rayN / Clash 等客户端，开启本地 HTTP 入站端口，再把该端口地址填进工具的代理设置。第三方订阅的时效和稳定性不由工具控制，重要查询建议用稳定节点并保留截图。

**Q：广告、品牌专区算不算收录？**

工具把命中位置拆成四类分别计数：品牌专区、聚合卡片、竞价广告、自然排名。查询结果上方可以只勾选“自然排名”查看纯自然结果，也可以四类全看；Excel“命中明细”页签的类型列支持直接筛选。自然排名单独计算，不会被广告或卡片挤占；跨页时按全局位次编号，第 2 页第 2 位就是 `#12`。

**Q：同一关键词两次结果不一样？**

搜索结果是动态的，必应/谷歌还受地域、代理节点和个性化影响，品牌专区与广告位也会变化。工具记录的是当次真实页面并保留截图，重点词建议隔天复跑 2–3 次看趋势。

**Q：能定时跑吗？**

可以，用命令行方式配合 Windows 任务计划程序，例如每天 9 点执行 `runner.py --config ...`。


- 「分布」面板：状态码、索引状态、内链深度、问题类型 Top 10、响应时间、页面体积六张横向条形图，可导出 PNG。
- 「站点图」：页面当节点、内链当边，力导向布局；按问题等级着色、按内链数放大，滚轮缩放、拖动平移、悬停看 URL 与问题数、双击打开页面。v6.19 起连线按锚文本质量着色（全是通用词/空锚＝红、过半非描述＝黄、正常＝灰），可一键切回单色；下方「坏边排行」列出源→目标、内链数、非描述性占比与主要锚文本，点一行即在图上高亮那条边，悬停连线也能看到锚文本明细。

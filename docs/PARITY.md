# 能力对照表（对标 Screaming Frog SEO Spider 25.x）

目标：功能覆盖对齐，不是做"精简版"。逐项推进，每版把 🟡 变成 ✅。
✅ 已可用 v6.11.0（逐项清单见 SF_ALIGNMENT.md） ｜ 🟡 部分可用 ｜ ⬜ 待做（括号内为计划版本）

## 一、抓取调度
- ✅ 起始方式：站点抓取、URL 列表文件、XML Sitemap（sitemapindex 递归 / 纯文本 sitemap）
- ✅ BFS + 多线程并发、最大 URL / 深度 / 超时 / 请求间隔
- ✅ robots.txt 遵守与开关
- ✅ 跳转链记录、gzip 解压、失败重试上限
- ✅ 自定义 UA / Cookie / 请求头
- 🟡 子域名、nofollow 跟随（已实现开关）
- ✅ include / exclude 正则过滤（v3.6）
- ✅ 自动节流：429/503 读 Retry-After + 指数退避，重试次数可设（v3.9）
- ✅ 断点续抓：队列落 `audit_queue`，停止/崩溃/上限截断均可续，已抓不重抓（v3.8）

## 二、解析与渲染
- ✅ 容错 HTML 解析：title、meta、H1/H2、canonical、hreflang、图片 alt、JSON-LD、锚文本、正文词数、lang
- ✅ charset 猜测（header → meta → utf-8 → gb18030）
- ✅ 无头浏览器渲染：内置 Chrome + Playwright，渲染后 DOM 再解析，可每页截图（串行，单线程抓取）
- ✅ JS 报错采集、iframe 内容拼接（v3.6）；Shadow DOM 展开待 v3.9
- ✅ JS / CSS / 图片资源统计（每页外链数 + 资源清单，按被引用页数排序）
- ✅ PDF 页面解析：页数 / 标题 / 正文字数（pypdf）；iframe 资源单独统计待 v3.9

## 三、审计维度
- ✅ 状态码（2xx/3xx/4xx/5xx/失败）、跳转链、临时跳转
- ✅ 标题：缺失 / 过长 / 过短 / 重复
- ✅ 描述：缺失 / 过短 / 过长 / 重复
- ✅ H1 缺失、H1 多个、H2 缺失
- ✅ canonical 指向外部；✅ canonical 链与自引用校验（v3.6）
- ✅ noindex 被内链、noindex 统计
- ✅ 图片 alt 缺失
- ✅ 混合内容、非 HTTPS
- ✅ 孤岛页面、内链深度、内链分布、空锚文本
- ✅ 内容重复（正文哈希）+ 近似重复（datasketch MinHash + LSH，jieba 分词，Jaccard≥85%）（v4.4）
- ✅ URL 规范：参数 / 大写 / 过长 / 下划线 / 目录层级
- ✅ 响应时间、页面体积、结构化数据缺失、语言未声明
- ✅ 结构化数据解析与校验：extruct 解析 JSON-LD / Microdata / RDFa，按 schema.org 必填项报错（v4.6）
- ✅ hreflang 返回链接校验、AMP 校验、分页 rel next/prev（v3.6）
- ✅ 拼写（英文，pyspellchecker/hunspell 等价）、可读性（textstat：Flesch / 年级）、语种识别与 lang 比对（langdetect）（v4.5）
- 🟡 语法检查（LanguageTool 全套，需 Java 服务）待做
- 🟡 近似重复已覆盖 N-gram 场景（v4.4）
- 🟡 移动与无障碍基础：viewport / 表单标签 / iframe title / 空按钮（v4.0）；axe-core 完整规则待 v4.1

## 四、抽取与自定义
- ✅ Custom Extraction：CSS / XPath / 正则 + 属性取值，多列独立成表、可导出
- ✅ Custom Search：正则跨 URL / 标题 / 描述 / H1 / canonical / 抽取列检索
- ✅ axe-core 无障碍：渲染时注入 axe.min.js，WCAG A/AA + best-practice 全规则，按影响级别入问题与 Excel
- ✅ 站内全文检索：SQLite FTS5 + jieba 分词，bm25 排序、片段高亮（对标 Lucene 索引检索）
- ✅ Custom JavaScript：渲染后执行 JS 表达式，结果进「自定义JS」列（点击/滚动等交互模拟待 v3.9）
- ✅ 链接位置识别：nav / header / footer / main / aside（v3.8）

## 五、外部数据
- ⬜ Google Search Console（收录状态、点击/曝光/CTR/均位）（v3.9）
- ⬜ GA4（会话/转化并入 URL）（v3.9）
- ⬜ PageSpeed Insights / Lighthouse 指标（v3.9）
- ⬜ Majestic / Ahrefs / Moz 外链指标（v3.9）
- ⬜ AI 接入（OpenAI 兼容 / Gemini / Claude / Ollama）：批量判定与建议（v3.10）
- ⬜ 向量嵌入：语义相似、内容离群、跳转映射（v3.10）

## 六、分析与可视化
- ✅ 概览指标条、问题类型聚合、URL 明细表、筛选与搜索
- ✅ Crawl Comparison：两次抓取对比（新增/消失、状态、标题、问题增删）+ 四页 Excel
- ✅ 站点结构目录树：按路径折叠，层级页面数 / 问题数（v3.8）；力导向图待 v3.9
- ✅ 分段 Segments：自定义 URL 正则分组，统计规模 / 索引 / 错误 / 问题并导出（v3.9）
- ✅ 分布面板：状态码 / 索引 / 深度 / 问题类型 / 响应 / 体积六图，可导 PNG（v4.1）
- ✅ 力导向站点图：节点着色 / 缩放平移 / 悬停详情 / 导出 PNG（v4.2，v4.4 起布局用 networkx）

## 七、输出
- ✅ Excel 五表：概览 / 问题清单 / URL 明细 / 跳转 / 内链分布
- ✅ 严重度着色、冻结表头、自动筛选
- 🟡 CSV 导出（问题 / 明细 / 抽取三表）已通；Google Sheets、批量导出待 v3.9
- ✅ XML Sitemap 生成（按 200 / 可索引 / 自 canonical 过滤，可选 gzip）
- ✅ 报告模板与品牌封面：标题 / 客户名 + 封面页 + 分段页（v3.9）
- ✅ 报告图表页：状态码 / 深度 / 问题 Top 10 原生 Excel 条形图，数据与图并排（v4.3）

## 八、自动化
- ⬜ 定时任务（v3.7）
- ✅ 命令行：`python -m core.audit.cli`（抓取 / Excel / CSV / sitemap，退出码可用）；邮件通知待 v3.9
- ✅ 历史抓取记录与回看（audit_runs）

## 九、工程化
- ✅ SQLite 存储（与关键词库共用文件、独立表）、WAL、按 run_id 隔离
- 🟡 十万级 URL 支撑（分页 + 流式写入已具备，实测待压测）
- ⬜ 多项目 / 多客户隔离（v3.10）
- ✅ 代理（HTTP/HTTPS）与忽略证书错误（v3.9）







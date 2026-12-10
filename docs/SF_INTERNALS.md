# Screaming Frog 逆向笔记（v6.1.0）

对象：`C:\Program Files (x86)\Screaming Frog SEO Spider\ScreamingFrogSEOSpider.jar`（16.3 MB）+ `lib\` 约 300 个 jar + 内置 `jre`。
目的：不靠猜，直接从安装包里取 SF 自己的定义、阈值和文案，反过来校准 IndexChecker。

## 一、包体结构

- 6442 个 entry，其中 4784 个 class 在 `uk/co/screamingfrog/`，业务代码在 `seo/spider/`（`ui` 444、`config` 241、`spider` 174、`seoelements` 44）。
- 混淆方式：类名、方法名被重命名为 `id<数字>`，字段名部分保留——所以**逐行还原算法不现实**，但资源文件、配置 POJO 名字、语言包全部是明文。
- UI 是 JavaFX；进程内起了一个 Spring Boot（`application.properties` 里 `server.shutdown=immediate`），`/api` 目录有 `seospider/api/...` 的 rest 控制器，供 CLI 与界面通信。
- 内嵌资源里有 `axe-core/`、`dashboard/default_layout.json`、`javascript_snippets/sample_snippets/*.json`（官方自定义 JS 片段模板）、`ai_presets/{openai,gemini,anthropic,ollama}_presets/*.json`——说明 SF 的 AI 能力只是"把页面文本塞进各家 API 的 prompt 模板"，模板本身是明文 JSON。

## 二、真正的规格书：语言包

`translations/SeoSpider_en.properties` 5497 键，其中 `issue.*` 708 键；按 `issue.<key>.description` / `.tip` 拆开是 **351 条问题定义 + 351 条修复建议**。
SF 还自带中文包 `SeoSpider_zh.properties`（5473 键），同一套键，说明这些文案是官方翻译，可直接复用。

已抽出并落库：

- `tools/sf_issue_text.json`（英，351 条）
- `tools/sf_issue_text_zh.json`（中，351 条）
- `tools/sf_help_build.py` → 生成 `core/audit/sf_help.py`（本工程 132 条规则中 **106 条**已对上官方条目）

用途：审计页问题类型悬停显示 SF 原文说明 + 修复建议；Excel「问题清单」新增第 5 列，逐行带官方说明。

## 三、从官方文案里抄到的阈值（此前我们写错过）

| 项 | 我们原来的实现 | SF 官方定义 | 处理 |
| --- | --- | --- | --- |
| 页面体积 | > 500 KB | > 2 MB（Googlebot 索引只取前 2MB） | 改为 2MB，v6.1.0 |
| 正文过少 | < 150 词 | < 200 词（默认值，按"内容区域"统计） | 改为 200 词，v6.1.0 |
| 近似重复 | MinHash Jaccard ≥ 0.9 | 默认相似度阈值 90%，MinHash | 一致，不改 |
| 完全重复 | MD5 全文 HTML | MD5 全文 HTML | 一致 |
| 低相关 | 未做 | 与站点质心余弦 < 0.4（默认） | 需 embedding 模型，暂不做 |
| 语义相似 | 未做 | 余弦 ≥ 0.95（默认） | 同上 |
| 标题过长 | > 60 字符 | 字符阈值 + Google 像素阈值两套 | 字符版已对齐，像素版未做 |

## 四、分类学差异（重要）

SF 的 195 个过滤项（安装包里以 `high/medium/low/axe/...` 汇总键 + 具体键混排）与我们按"问题"切分的粒度不同：

- `images` 是一个汇总过滤项，内部由 `images.missing.alt.attribute`、`images.missing_explicit_dimens`、`images.incorrectly_sized_images`、`images.background_images` 等组成。
- 标题类拆成 `h1_non_sequential` / `h2_non_sequential` / `h1_non_sequential`，语义是"**H2 不是 H1 之后的第二个层级**"，比我们的"层级跳跃（任意跳级）"更窄。
- `directives_*` 一整套（noindex/nofollow/none/nosnippet/noimageindex/notranslate/noodp/noydir/unavailable_after），我们没有 noarchive（SF 也没这条文案）。

结论：parity 表里 `h2_non_sequential` 标 🟡（我们实现的是更严格的超集，但没单独判"H2 是第二层"），不硬凑 ✅。

## 五、为什么没有继续硬啃字节码

- 无 JDK：安装目录只有 `jre`，没有 `javap`/`javac`；class 名全被重命名成 `id123...`，反编译出来的调用链不可读。
- 真正决定规则行为的常量在 `seo/spider/config/*` 的 POJO 默认值里，而默认值写在 `<clinit>` 的字节码常量池，需要按指令序列解析才能拿到；成本高于收益。
- 官方文案 + 官方中文翻译已经把"每条规则是什么、阈值多少、怎么修"讲清楚了，这是能直接落地、且可被验证的部分。

## 六、可复现步骤

```powershell
# 1. 抽语言包
.\.venv\Scripts\python.exe tools\sf_extract_text.py      # 生成 tools/sf_issue_text*.json
# 2. 生成说明模块
.\.venv\Scripts\python.exe tools\sf_help_build.py        # 生成 core/audit/sf_help.py
# 3. 校验对齐
.\.venv\Scripts\python.exe tools\sf_parity.py --check
```

## 七、反编译（v6.3.0 起）

用 CFR 0.152 反编译（`tools/decompiler/cfr.jar`，安装包自带 Temurin 25 可运行）：

```powershell
$java = "C:\Program Files (x86)\Screaming Frog SEO Spider\jre\bin\java.exe"
& $java -jar tools\decompiler\cfr.jar <某个.class> --outputdir tools\sf_src\out
```

产出在 `tools/sf_src/out/`（含 `seo/spider/config/*.java`），已提取的类：

- `seo.spider.config.ContentConfig` —— 内容区域定义、软 404 短语表
- `seo.spider.config.SpiderFilterWatermarkConfig` —— **全部阈值默认值**
- `seo.spider.config.DuplicateConfig` / `LinksFilterConfig` / `IgnoreWordsConfig`
- `seo.spider.seoelements.SeoElementFilterKey` —— 过滤项全量枚举
- `uk.co.screamingfrog.seospider.ui.crawl_config.n.id705949983` —— 首选项界面绑定

### 7.1 官方阈值默认值（取自 SpiderFilterWatermarkConfig 构造器，不是猜的）

| 项 | 默认值 |
| --- | --- |
| 标题最小像素 / 字符 | 200 px / 30 字符 |
| 标题最大像素 / 字符 | 动态计算 / 60 字符 |
| 描述最小像素 / 字符 | 400 px / 70 字符 |
| 描述最大像素 / 字符 | 动态计算 / 155 字符 |
| 外部出站链接过多 | > 10 |
| 内部出站链接过多 | > 1000 |
| 抓取深度过大 | > 3 |
| URL 最大字符 | 115 |
| H1 / H2 最大字符 | 70 / 70 |
| 图片最大体积 | 100 KB |
| 图片 Alt 最大字符 | 100 |
| 低内容词数 | 200 |
| 有效文档 / 资源最大体积 | 2 MB / 2 MB |

### 7.2 软 404 的真实实现（ContentConfig）

```java
private static final List<String> SOFT404 = List.of(
    "404 Not Found", "404 error", "410 Not Found", "can't find the page", ... 共 37 条);
// 判定：status 200 + 内部 HTML 页，短语（忽略大小写）出现在 title / h1-h6 / 内容区域文本，
// 且内容区域词数 < 500；URL 以 /404 结尾的无条件判定为软 404。
// 内容区域默认包含隐藏元素（includeHiddenContent = true），默认不含 alt 文本（checkAltText = false）。
```

我们 v6.3.0 已按此重写：37 条英文短语 + 5 条中文补充，阈值 500 词，`/404` 后缀直判，标题与 h1-h6 文本都参与匹配（新增 `head_text` 列）。

### 7.3 顺带纠正的阈值

| 规则 | 之前 | 官方 | 现在 |
| --- | --- | --- | --- |
| 标题过短 | < 10 字符 | < 30 字符 | 30 |
| 描述过长 | > 160 字符 | > 155 字符 | 155 |
| 描述过短 | < 50 字符 | < 70 字符 | 70 |
| 软 404 词数上限 | < 120 | < 500 | 500 |

### 7.4 还没抄完的部分

- `DuplicateConfig`（近似重复的 minWords / shingle 参数）与 `LinksFilterConfig` 已反编译，待逐字段对齐。
- 图片体积（100KB）规则需要抓取图片字节，目前只对 OG 图做了探测，普通 `<img>` 未取 `Content-Length`。
- 出站链接阈值（10 / 1000）需要新增内部/外部出站链接计数字段。

### 7.5 DuplicateConfig 的真实默认值（v6.4.0 核对，纠正此前口述）

反编译 `seo/spider/config/DuplicateConfig.java` 构造器，实际只有三个字段：

```java
this.mNearDuplicateChecking = false;      // 近似重复检测默认关闭
this.mNearDuplicateThreshold = 90;       // 阈值 90（百分比）
this.mOnlyIndexableForDuplicates = true; // 只对可索引页面判重
```

即：SF 里**没有** minWords / shingleSize / numPermutations 这些可配项（那是算法内部常量）。我们此前提到的 200 词下限、3-shingle 属于推测，已从文档与代码说明中删除；实际对齐的是两条：

1. 阈值 90%（我们原本就是 0.9，一致）；
2. **判重只覆盖可索引页面**（v6.4.0 已实施：完全重复按可索引 URL 过滤，MinHash 只喂可索引页面）。

### 7.6 LinksFilterConfig：非描述性锚文本

```java
private static List<String> DEFAULTS = List.of(
  "click here","click this","find out more","go","here","learn more","more",
  "over here","read here","read more","right here","start","this");   // 13 条
```

匹配规则（官方注释原文要点）：

- **整段锚文本**匹配，不是包含匹配（"click here for more" 不命中）；
- 忽略大小写，且两侧都去掉空白与 `" ' ! .` 字符；
- 只作用于**内部出站链接**，跳过自引用链接；
- 锚文本为空时回落到图片 alt。

v6.4.0 已实现：13 条英文 + 7 条中文（点击这里/了解更多/更多…），`_anchor_norm()` 做同样的归一化，跳过 `src==dst`，命中后按来源页汇总条数。

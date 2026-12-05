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
- 品牌专区、聚合卡片、竞价广告、自然排名四类命中分开统计，界面可按类型筛选
- 自然排名按全局连续位次显示：默认按前面页实际自然结果数累计；百度/必应/谷歌一页通常 10 条，第 2 页第 2 位为 `#12`；头条等一页实际条数不同的引擎按实际条数累计，不再强行按 10 条补位；品牌专区、聚合卡片、竞价广告不占自然位
- 命中页自动整页截图，并在截图上框选命中结果、标注 `#12 自然排名` 或对应类型；只保留标注图
- 输出文件：汇总 CSV + 命中明细 CSV + 分页明细 CSV + 三张表的 Excel + 截图目录
- 报告中心记录每次查询的输出目录，历次报告即使更换过输出目录也能打开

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
- 版本：v3.4.0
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
from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)


@dataclass
class CrawlOptions:
    """一次整站抓取的参数。默认值照顾「单站几千页」的常规客户审计。"""

    max_urls: int = 3000
    max_depth: int = 8
    workers: int = 8
    timeout: int = 20
    respect_robots: bool = True
    include_subdomains: bool = False
    follow_nofollow: bool = False
    user_agent: str = DEFAULT_UA
    delay: float = 0.0             # 每个请求之间的固定间隔（秒），0 表示不等待
    max_bytes: int = 3_000_000     # 单页最多读取 3MB
    only_html: bool = True         # 只解析 HTML，其它资源仅记录状态码
    cookie: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    proxy: str = ""                # 例：http://127.0.0.1:7897，空表示直连
    insecure: bool = False         # 忽略证书错误（自签证书站点）
    throttle_retries: int = 2      # 遇 429/503 的重试次数，尊重 Retry-After

    # ---- 登录认证（对齐 SF 的 Authentication：HTTP Basic / 表单登录）----
    auth_mode: str = "none"        # none / basic / form
    auth_user: str = ""
    auth_pass: str = ""
    login_url: str = ""            # 表单登录：登录页地址
    login_user_field: str = "username"
    login_pass_field: str = "password"
    login_extra: str = ""          # 额外表单字段，a=1;b=2

    # ---- 起始方式：spider 普通抓取 / list 网址列表 / sitemap XML 站点地图 ----
    source: str = "spider"
    source_path: str = ""          # list: 本地 txt/csv；sitemap: URL 或本地 xml

    # ---- JS 渲染（用项目内置 Chrome，串行执行）----
    probe_images: bool = False   # 逐张图片探测 Content-Length（每页最多 25 张，慢）
    image_max_kb: int = 100      # SF 默认：图片体积超过 100KB 计为过大
    check_resource_robots: bool = True   # 按 robots.txt 判定页面资源是否被挡（一次请求，结果缓存）
    render: bool = False
    render_wait_ms: int = 1200
    render_shots: bool = False     # 是否给每个页面存截图
    custom_js: str = ""            # 渲染后执行的 JS 表达式，结果进自定义抽取
    render_axe: bool = False       # 渲染后跑 axe-core 无障碍检查

    # ---- 抓取范围过滤（正则，多行/分号分隔；只能命中 include，且不能命中 exclude）----
    include_regex: str = ""
    exclude_regex: str = ""

    # ---- 自定义抽取规则 [{name, mode, expr, attr}] ----
    extract_rules: list[dict] = field(default_factory=list)

    def merged_headers(self) -> dict[str, str]:
        base = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        }
        if self.cookie:
            base["Cookie"] = self.cookie
        if self.auth_mode == "basic" and self.auth_user:
            from .auth import basic_header
            base["Authorization"] = basic_header(self.auth_user, self.auth_pass)
        base.update({str(k): str(v) for k, v in self.headers.items() if k})
        return base

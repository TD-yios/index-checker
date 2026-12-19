from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from typing import Any


ENGINE_DEFAULT_HOST = {
    "baidu": "www.baidu.com",
    "google": "www.google.com",
    "bing": "cn.bing.com",
    "toutiao": "so.toutiao.com",
}

ENGINE_LABEL = {"baidu": "百度", "google": "谷歌", "bing": "必应", "toutiao": "头条搜索"}


@dataclass
class JobConfig:
    keywords: list[str] = field(default_factory=list)
    target_domain: str = ""
    tasks: list[dict[str, Any]] = field(default_factory=list)
    engines: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "baidu": {"enabled": True, "proxy": ""},
            "google": {"enabled": False, "proxy": ""},
            "bing": {"enabled": True, "proxy": ""},
            "toutiao": {"enabled": False, "proxy": ""},
        }
    )
    max_pages: int = 3
    results_per_page: int = 10
    stop_on_hit: bool = True
    organic_only: bool = False       # 只认自然结果：广告 / 品牌专区 / 聚合卡片不算命中
    lock_target_url: bool = False    # 目标 URL 锁定具体链接：只认这一页，不按整域匹配
    screenshot_on_hit: bool = True
    screenshot_all_pages: bool = False
    screenshot_suggest: bool = False   # 额外截取搜索框下拉词面板
    screenshot_related: bool = False   # 额外截取页面「相关搜索 / 大家还在搜」区块
    save_html: bool = False
    headless: bool = True
    wait_timeout: int = 25          # 单页加载等待上限（秒）
    captcha_wait: int = 90          # 可见模式下等待人工过验证的时长（秒）
    captcha_retry: int = 3          # 触发安全验证后，自动重试该页的次数
    captcha_retry_delay: float = 5.0  # 每次重试前的等待（秒）
    captcha_solver: str = "none"     # none / platform / auto（auto=本地 ddddocr 优先，平台兜底）
    captcha_platform: str = "ttshitu"  # ttshitu=图鉴 / yunma=云码
    captcha_user: str = ""           # 图鉴用账号；云码把令牌填在这里
    captcha_pass: str = ""           # 图鉴用密码；云码留空
    captcha_typeid: str = ""         # 留空用平台默认类目（4~6 位字母数字）
    humanize: bool = True           # 模拟人工：先访问目标页/引擎首页，再在搜索框输入回车
    warmup_urls: list[str] = field(default_factory=list)  # 搜索前额外逛的页面（可选）
    delay_min: float = 2.0
    delay_max: float = 4.0
    output_dir: str = ""
    device: str = "desktop"          # desktop=电脑浏览器 / mobile=移动端模拟（手机 UA、视口、触控）

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "JobConfig":
        cfg = JobConfig()
        cfg.keywords = [str(k).strip() for k in (d.get("keywords") or []) if str(k).strip()]
        cfg.target_domain = str(d.get("target_domain") or "").strip()
        cfg.tasks = []
        for item in (d.get("tasks") or []):
            if not isinstance(item, dict):
                continue
            keyword = str(item.get("keyword") or "").strip()
            target_url = str(item.get("target_url") or "").strip()
            if not keyword or not target_url:
                continue
            cfg.tasks.append({
                "brand": str(item.get("brand") or "").strip(),
                "keyword": keyword,
                "target_url": target_url,
                "library_id": item.get("library_id"),
            })
        engines = d.get("engines") or {}
        merged: dict[str, dict[str, Any]] = {}
        for name in ("baidu", "google", "bing", "toutiao"):
            base = dict(cfg.engines[name])
            user = engines.get(name) or {}
            base.update({k: user[k] for k in ("enabled", "proxy") if k in user})
            merged[name] = base
        cfg.engines = merged
        for key in (
            "max_pages", "results_per_page", "wait_timeout", "captcha_wait",
            "captcha_retry",
        ):
            if d.get(key) is not None:
                setattr(cfg, key, int(d[key]))
        for key in (
            "stop_on_hit", "screenshot_on_hit", "screenshot_all_pages",
            "screenshot_suggest", "screenshot_related",
            "save_html", "headless", "humanize", "organic_only", "lock_target_url",
        ):
            if d.get(key) is not None:
                setattr(cfg, key, bool(d[key]))
        for key in ("captcha_solver", "captcha_platform", "captcha_user",
                    "captcha_pass", "captcha_typeid"):
            if d.get(key) is not None:
                setattr(cfg, key, str(d[key]).strip())
        for key in ("delay_min", "delay_max", "captcha_retry_delay"):
            if d.get(key) is not None:
                setattr(cfg, key, float(d[key]))
        raw_warm = d.get("warmup_urls")
        if isinstance(raw_warm, list):
            cfg.warmup_urls = [str(u).strip() for u in raw_warm
                               if str(u).strip().startswith("http")]
        cfg.output_dir = str(d.get("output_dir") or "")
        raw_device = str(d.get("device") or "desktop").strip().lower()
        cfg.device = "mobile" if raw_device == "mobile" else "desktop"
        return cfg

    def enabled_engines(self) -> list[str]:
        return [n for n in ("baidu", "google", "bing", "toutiao") if self.engines.get(n, {}).get("enabled")]

    def validate(self) -> list[str]:
        errs = []
        if self.tasks:
            for idx, item in enumerate(self.tasks, start=1):
                if not normalize_domain(item.get("target_url", "")):
                    errs.append(f"第 {idx} 个任务的目标 URL 无效")
            if not self.enabled_engines():
                errs.append("请至少选择一个搜索引擎")
            if self.max_pages < 1:
                errs.append("翻页次数至少为 1")
            return errs
        if not self.keywords:
            errs.append("请至少填写一个关键词")
        if not self.target_domain:
            errs.append("请填写目标域名")
        if not self.enabled_engines():
            errs.append("请至少选择一个搜索引擎")
        if self.max_pages < 1:
            errs.append("翻页次数至少为 1")
        return errs


def normalize_domain(raw: str) -> str:
    """把用户输入的域名/网址统一成 host，去掉协议、路径、www. 前缀。"""
    s = (raw or "").strip().lower()
    if not s:
        return ""
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    s = s.split("@")[-1]
    if ":" in s:
        s = s.split(":", 1)[0]
    while s.startswith("www."):
        s = s[4:]
    s = s.strip(".")
    return s


def normalize_url_key(raw: str) -> str:
    """把 URL 归一成 host/path 形式的比对键。

    锁定具体链接时用：协议（http/https）、www. 前缀、末尾斜杠、查询参数、
    锚点都不参与比较，其余路径大小写原样保留。
    """
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    try:
        p = urllib.parse.urlparse(s)
    except Exception:
        return ""
    host = (p.hostname or "").lower().strip(".")
    if not host:
        return ""
    if host.startswith("www."):
        host = host[4:]
    path = p.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return host + path


def host_matches(host: str, target: str) -> bool:
    host = (host or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host == target or host.endswith("." + target)

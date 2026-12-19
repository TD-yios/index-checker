from __future__ import annotations

import copy
import os
import random
import re
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from .browser import select_browser
from .config import ENGINE_LABEL, JobConfig, normalize_domain, normalize_url_key
from .proxy import lookup_exit_location
from .engines import (KIND_LABEL, RELATED_JS, RELATED_LABELS, SUGGEST_JS, UA, ResultItem,
                      calc_global_rank, decode_wrapped_url, get_engine, judge_hit)
from .report import write_reports

Emit = Callable[[dict[str, Any]], None]


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / "IndexChecker"
    p.mkdir(parents=True, exist_ok=True)
    return p

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


MARK_HITS_JS = r"""
(hits) => {
  document.querySelectorAll('.ic-hit-mark, .ic-hit-label').forEach((el) => el.remove());
  let count = 0;
  const scrollX = window.scrollX || window.pageXOffset || 0;
  const scrollY = window.scrollY || window.pageYOffset || 0;
  hits.forEach((h) => {
    if (!h.id) return;
    const el = document.querySelector(`[data-ic-hit="${h.id}"]`);
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const x = Math.max(0, r.left + scrollX - 3);
    const y = Math.max(0, r.top + scrollY - 3);
    const box = document.createElement('div');
    box.className = 'ic-hit-mark';
    box.style.position = 'absolute';
    box.style.left = x + 'px';
    box.style.top = y + 'px';
    box.style.width = Math.max(2, r.width + 6) + 'px';
    box.style.height = Math.max(2, r.height + 6) + 'px';
    box.style.border = '3px solid ' + h.color;
    box.style.borderRadius = '5px';
    box.style.boxSizing = 'border-box';
    box.style.zIndex = '2147483646';
    box.style.pointerEvents = 'none';
    document.body.appendChild(box);

    const label = document.createElement('div');
    label.className = 'ic-hit-label';
    label.textContent = h.label;
    label.style.position = 'absolute';
    label.style.left = Math.max(0, r.left + scrollX - 3) + 'px';
    label.style.top = Math.max(0, r.top + scrollY - 27) + 'px';
    label.style.zIndex = '2147483647';
    label.style.padding = '3px 7px';
    label.style.borderRadius = '4px';
    label.style.background = h.color;
    label.style.color = '#ffffff';
    label.style.font = 'bold 15px/1.2 "Microsoft YaHei", Arial, sans-serif';
    label.style.whiteSpace = 'nowrap';
    label.style.boxShadow = '0 1px 4px rgba(0,0,0,.28)';
    label.style.pointerEvents = 'none';
    document.body.appendChild(label);
    count += 1;
  });
  return count;
}
"""


def _ua_for(version: str) -> str:
    major = version.split(".")[0] if version else ""
    ver = f"{major}.0.0.0" if major else "131.0.0.0"
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{ver} Safari/537.36"
    )


_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/{ver} Mobile Safari/537.36"
)


def _mobile_device(pw: Any, version: str) -> dict[str, Any]:
    """取 Playwright 内置 Pixel 7 描述并同步本机 Chrome 主版本，避免 UA/UA-CH 打架。"""
    dev: dict[str, Any] = {}
    try:
        devices = getattr(pw, "devices", {}) or {}
        dev = dict(devices.get("Pixel 7") or {})
    except Exception:
        dev = {}
    major = (version or "").split(".")[0].strip()
    ver = f"{major}.0.0.0" if major.isdigit() else "131.0.0.0"
    ua = str(dev.get("user_agent") or _ANDROID_UA.format(ver=ver))
    if major.isdigit():
        ua = re.sub(r"Chrome/\d+(?:\.\d+)*", f"Chrome/{ver}", ua)
    viewport = dev.get("viewport") or {"width": 412, "height": 839}
    screen = dev.get("screen") or {"width": 412, "height": 915}
    return {
        "name": "Pixel 7",
        "user_agent": ua,
        "viewport": {"width": int(viewport.get("width") or 412),
                     "height": int(viewport.get("height") or 839)},
        "screen": {"width": int(screen.get("width") or 412),
                   "height": int(screen.get("height") or 915)},
        "device_scale_factor": float(dev.get("device_scale_factor") or 2.625),
    }


def _screen_size() -> tuple[int, int]:
    """取主显示器分辨率（CSS 像素）；拿不到时退回 1920x1080。"""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        if width >= 800 and height >= 600:
            return width, height
    except Exception:
        pass
    return 1920, 1080


def _init_script(mobile: bool = False) -> str:
    """只兜底 webdriver；移动端额外对齐 platform，语言/插件/显卡保持 Chrome 原生。"""
    extra = ""
    if mobile:
        extra = """
  try {
    Object.defineProperty(navigator, 'platform', {get: () => 'Linux armv8l'});
  } catch (e) {}
"""
    return """
(() => {
  if (navigator.webdriver !== false) {
    Object.defineProperty(navigator, 'webdriver', {get: () => false});
  }
""" + extra + "})();\n"


def safe_name(text: str, limit: int = 40) -> str:
    s = _BAD_CHARS.sub("_", text).strip(" ._")
    return (s[:limit] or "keyword")


class BrowserSession:
    """单个搜索引擎的浏览器会话（独立 cookie / 代理 / 可见性）。"""

    def __init__(self, engine_name: str, cfg: JobConfig, emit: Emit):
        self.engine = get_engine(engine_name)
        self.name = engine_name
        self.cfg = cfg
        self.emit = emit
        self._pw = None
        self.ctx = None
        self.page = None
        self._visited_target = ""

    @property
    def is_mobile(self) -> bool:
        return str(getattr(self.cfg, "device", "desktop") or "desktop").strip().lower() == "mobile"

    def start(self) -> None:
        from playwright.sync_api import sync_playwright

        proxy = (self.cfg.engines.get(self.name) or {}).get("proxy") or ""
        if self.name == "google" and not proxy and self.cfg.headless:
            self.emit({"type": "log", "level": "warn",
                       "message": "谷歌未配置代理，将按直连尝试；若网络不通，会逐个任务记录为异常。"})

        choice = select_browser()
        if choice.mode == "bundled":
            self.emit({"type": "log", "level": "info",
                       "message": f"{ENGINE_LABEL[self.name]} 使用内置 Chrome {choice.major}（免安装）"})
        elif choice.mode == "playwright":
            self.emit({"type": "log", "level": "warn",
                       "message": "未检测到本机 Chrome / Edge 和内置浏览器，将尝试 Playwright Chromium"})
        profile_name = f"{self.name}_mobile" if self.is_mobile else self.name
        profile = data_dir() / "profiles" / choice.profile_key / profile_name
        profile.mkdir(parents=True, exist_ok=True)

        geo = lookup_exit_location(proxy) if proxy else {}
        timezone_id = str(geo.get("timezone") or "Asia/Shanghai")
        if geo:
            country = str(geo.get("country") or geo.get("country_code") or "").strip()
            city = str(geo.get("city") or "").strip()
            place = country if (not city or city.lower() in country.lower()) else f"{country} {city}".strip()
            self.emit({"type": "log", "level": "info",
                       "message": f"{ENGINE_LABEL[self.name]} 代理出口：{place or '未知'} · 时区 {timezone_id}"})
        screen_w, screen_h = _screen_size()
        locale = "zh-CN"
        self._pw = sync_playwright().start()
        launch_opts: dict[str, Any] = dict(
            user_data_dir=str(profile),
            headless=self.cfg.headless,
            proxy={"server": proxy} if proxy else None,
            locale=locale,
            timezone_id=timezone_id,
            viewport={"width": min(1440, screen_w),
                      "height": min(900, max(600, screen_h - 140))},
            screen={"width": screen_w, "height": screen_h},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--force-webrtc-ip-handling-policy=default_public_interface_only",
                "--lang=zh-CN",
            ],
        )
        if choice.channel:
            launch_opts["channel"] = choice.channel
        elif choice.executable:
            launch_opts["executable_path"] = str(choice.executable)
        if self.is_mobile:
            mob = _mobile_device(self._pw, choice.version)
            launch_opts.update({
                "user_agent": mob["user_agent"],
                "viewport": mob["viewport"],
                "screen": mob["screen"],
                "device_scale_factor": mob["device_scale_factor"],
                "is_mobile": True,
                "has_touch": True,
            })
            self.emit({"type": "log", "level": "info",
                       "message": f"{ENGINE_LABEL[self.name]} 移动端模式：{mob['name']} · "
                                  f"{mob['viewport']['width']}×{mob['viewport']['height']} @"
                                  f"{mob['device_scale_factor']:g}x · 触控"})
        else:
            launch_opts["user_agent"] = _ua_for(choice.version)
        self.ctx = self._pw.chromium.launch_persistent_context(**launch_opts)
        try:
            self.ctx.add_init_script(_init_script(self.is_mobile))
        except Exception:
            pass
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(self.cfg.wait_timeout * 1000)
        if self.cfg.screenshot_suggest and self.cfg.headless and self.name in ("bing", "google"):
            self.emit({"type": "log", "level": "warn",
                       "message": f"{ENGINE_LABEL[self.name]} 在无头模式下通常不返回下拉词；"
                                  "要截下拉词请关闭「后台运行（无头）」"})

    def restart_visible(self) -> None:
        """关闭当前无头会话，以可见浏览器窗口重启（用于弹出人工过验证码）。"""
        self.close()
        old_cfg = self.cfg
        cfg = copy.copy(self.cfg)
        cfg.headless = False
        self.cfg = cfg
        try:
            self.start()
            try:
                self.page.bring_to_front()
            except Exception:
                pass
        except Exception:
            self.cfg = old_cfg
            try:
                self.close()
            except Exception:
                pass
            raise

    # ---------- helpers ----------
    def dismiss_overlays(self) -> None:
        texts = ["全部接受", "接受所有", "接受", "同意并继续", "同意", "Accept all", "Accept", "我知道了"]
        for text in texts:
            try:
                btn = self.page.get_by_role("button", name=text, exact=False)
                if btn.count() > 0:
                    btn.first.click(timeout=1500)
                    self.page.wait_for_timeout(300)
            except Exception:
                continue

    # ---------- 拟人化：先逛再搜，降低触发安全验证的概率 ----------
    def _dwell(self, low: float, high: float) -> None:
        self.page.wait_for_timeout(int(random.uniform(low, high) * 1000))

    def wait_results(self, timeout_s: float, poll_ms: int = 400) -> str:
        """等结果容器出现；零结果页没有容器，靠引擎的空结果文案提前结束等待。

        返回 results（有结果容器）/ empty（零结果页）/ timeout（都没等到）。
        """
        deadline = time.time() + max(0.5, float(timeout_s))
        mobile = bool(getattr(self, "is_mobile", False))
        if mobile and hasattr(self.engine, "wait_selector_for"):
            wait_sel = self.engine.wait_selector_for(True)
        else:
            wait_sel = getattr(self.engine, "wait_selector", "")
        if mobile and hasattr(self.engine, "empty_markers_for"):
            markers = tuple(self.engine.empty_markers_for(True) or ())
        else:
            markers = tuple(getattr(self.engine, "empty_markers", ()) or ())
        captcha_sels = tuple(getattr(self.engine, "captcha_selectors", ()) or ())
        while True:
            try:
                if self.page.query_selector(wait_sel):
                    return "results"
            except Exception:
                return "timeout"
            for sel in captcha_sels:
                try:
                    el = self.page.query_selector(sel)
                    if el is not None and (not hasattr(el, "is_visible") or el.is_visible()):
                        return "captcha"
                except Exception:
                    pass
            if markers:
                try:
                    body = self.page.inner_text("body")[:1500]
                except Exception:
                    body = ""
                if body and any(m in body for m in markers):
                    return "empty"
            if time.time() >= deadline:
                return "timeout"
            try:
                self.page.wait_for_timeout(poll_ms)
            except Exception:
                return "timeout"

    def _safe_goto(self, url: str, timeout_s: float = 20.0) -> bool:
        if not url:
            return False
        try:
            self.page.goto(url, wait_until="domcontentloaded",
                           timeout=int(min(self.cfg.wait_timeout, timeout_s) * 1000))
            return True
        except Exception:
            return False

    def visit_target(self, url: str) -> None:
        """先看一眼自己的站点再回搜索引擎，像真人一样带上来路。"""
        if not self.cfg.humanize or not url:
            return
        key = url.rstrip("/")
        if key == self._visited_target:
            return
        if self._safe_goto(url):
            self._visited_target = key
            self._dwell(1.5, 3.5)

    def warm_up(self) -> None:
        """会话刚启动时先逛一逛：预热网址（可选）→ 引擎首页。"""
        if not self.cfg.humanize:
            return
        for url in self.cfg.warmup_urls:
            if self._safe_goto(url):
                self._dwell(1.5, 3.5)
        home = (self.engine.home_url_for(bool(getattr(self, "is_mobile", False)))
                if hasattr(self.engine, "home_url_for") else self.engine.home_url)
        if home and self._safe_goto(home):
            self._dwell(1.2, 2.6)

    def _pick_search_input(self):
        """优先用引擎指定的搜索框；新版页面常把可见框换成 textarea，退化为“最大的可见输入框”。"""
        mobile = bool(getattr(self, "is_mobile", False))
        inputs = (self.engine.search_inputs_for(mobile)
                  if hasattr(self.engine, "search_inputs_for") else self.engine.search_inputs)
        for sel in inputs:
            try:
                el = self.page.query_selector(sel)
            except Exception:
                el = None
            if not el:
                continue
            try:
                if el.is_visible():
                    return el
            except Exception:
                continue
        try:
            candidates = self.page.query_selector_all(
                'textarea, input[type="text"], input[type="search"], input:not([type])')
        except Exception:
            candidates = []
        best, best_area = None, 0.0
        for el in candidates:
            try:
                if not el.is_visible():
                    continue
                box = el.bounding_box() or {}
                area = float(box.get("width", 0)) * float(box.get("height", 0))
            except Exception:
                continue
            if area > best_area:
                best, best_area = el, area
        return best

    def human_search(self, keyword: str, target_url: str = "") -> bool:
        """从首页搜索框逐字输入关键词再回车，返回是否成功提交搜索。"""
        if not self.cfg.humanize:
            return False
        mobile = bool(getattr(self, "is_mobile", False))
        home = (self.engine.home_url_for(mobile)
                if hasattr(self.engine, "home_url_for") else self.engine.home_url)
        if not home or not self.engine.human_typing:
            return False
        self.visit_target(target_url)
        if self.page.url.rstrip("/") != home.rstrip("/"):
            if not self._safe_goto(home):
                return False
            self._dwell(0.8, 1.6)
        el = self._pick_search_input()
        if not el:
            return False
        try:
            el.click(timeout=5000)
            self._dwell(0.25, 0.6)
            try:
                el.fill("")
            except Exception:
                pass
            el.type(keyword, delay=random.uniform(70, 140))
            try:
                if (el.input_value() or "").strip() != keyword.strip():
                    el.fill(keyword)   # 输入法/中文兜底：直接填入
            except Exception:
                pass
            self._dwell(0.3, 0.8)
            el.press("Enter")
        except Exception:
            return False
        try:
            self.page.wait_for_load_state(
                "domcontentloaded", timeout=int(min(self.cfg.wait_timeout, 15) * 1000))
        except Exception:
            pass
        self.wait_results(self.cfg.wait_timeout)
        url = (self.page.url or "").lower()
        tokens = (self.engine.search_url_tokens_for(mobile)
                  if hasattr(self.engine, "search_url_tokens_for") else self.engine.search_url_tokens)
        if tokens and not any(t in url for t in tokens):
            return False   # 没进结果页（可能落到 AI 对话页），交给调用方回退到直连
        return url.rstrip("/") != home.rstrip("/").lower()

    def _baidu_mobile_next_page(self, page_no: int, per_page: int) -> bool:
        """手机百度下一页链接带一次性参数，直接拿页面里的链接跳转才有效。"""
        target = (page_no - 1) * per_page
        try:
            anchors = self.page.query_selector_all('a.new-nextpage-only, a[href*="pn="]')
        except Exception:
            anchors = []
        chosen_href = ""
        for a in anchors:
            try:
                href = a.get_attribute("href") or ""
            except Exception:
                continue
            if not href:
                continue
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                values = [str(v) for v in (q.get("pn") or [])]
            except Exception:
                continue
            if str(target) not in values:
                continue
            if not chosen_href:
                chosen_href = href
            try:
                cls = a.get_attribute("class") or ""
            except Exception:
                cls = ""
            if "new-nextpage" in cls:
                chosen_href = href
                break
        if not chosen_href:
            return False
        url = urllib.parse.urljoin(self.page.url or "", chosen_href)
        try:
            self.page.goto(url, wait_until="domcontentloaded",
                           timeout=self.cfg.wait_timeout * 1000)
        except Exception:
            return False
        deadline = time.time() + min(float(self.cfg.wait_timeout), 10.0)
        while time.time() < deadline:
            cur = self.page.url or ""
            if f"pn={target}" in cur:
                break
            self.page.wait_for_timeout(200)
        self.page.wait_for_timeout(700)
        return True

    def _toutiao_next_page(self, page_no: int, per_page: int) -> bool:
        """点击头条结果页已有的翻页入口；手机版依赖首屏生成的 search_id 和 start_index。"""
        mobile = bool(getattr(self, "is_mobile", False))
        if mobile:
            target = (page_no - 1) * per_page
            chosen = None
            try:
                anchors = self.page.query_selector_all('a[href*="start_index="]')
            except Exception:
                anchors = []
            for a in anchors:
                try:
                    href = a.get_attribute("href") or ""
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    idx = int((q.get("start_index") or [""])[0] or -1)
                except Exception:
                    continue
                if idx != target:
                    continue
                try:
                    box = a.bounding_box()
                    if not box or box.get("width", 0) <= 0 or box.get("height", 0) <= 0:
                        continue
                except Exception:
                    pass
                chosen = a
                break
            if not chosen:
                return False
            try:
                chosen.click(timeout=min(self.cfg.wait_timeout, 10) * 1000)
            except Exception:
                return False
            deadline = time.time() + min(float(self.cfg.wait_timeout), 10.0)
            while time.time() < deadline:
                cur = self.page.url or ""
                if f"start_index={target}" in cur:
                    break
                self.page.wait_for_timeout(200)
            # 结果列表由前端异步渲染，等切换稳定后再交给 wait_results 解析。
            self.page.wait_for_timeout(900)
            return True

        next_link = self.page.get_by_text("下一页", exact=True)
        if next_link.count() == 0:
            return False
        next_link.first.click(timeout=self.cfg.wait_timeout * 1000)
        # 头条翻页是前端请求，URL 会在点击后带上 search_id。
        self.page.wait_for_timeout(1200)
        return True

    def navigate_search(self, keyword: str, page_no: int, per_page: int,
                        target_url: str = "") -> str:
        """打开指定搜索结果页。头条的翻页依赖首屏 search_id，改用“下一页”链接。"""
        if page_no == 1 and per_page == self.engine.page_size and self.cfg.humanize:
            if self.human_search(keyword, target_url):
                return self.page.url
        mobile = bool(getattr(self, "is_mobile", False))
        if self.name == "toutiao" and page_no > 1:
            if not self._toutiao_next_page(page_no, per_page):
                return ""
            return self.page.url
        if mobile and page_no > 1 and getattr(self.engine, "mobile_paginate_click", False):
            if self.name == "baidu":
                if not self._baidu_mobile_next_page(page_no, per_page):
                    return ""
                return self.page.url

        if mobile and getattr(self.engine, "mobile_build_url", False):
            url = self.engine.build_url(keyword, page_no, per_page, mobile=True)
        else:
            url = self.engine.build_url(keyword, page_no, per_page)
        self.page.goto(url, timeout=self.cfg.wait_timeout * 1000, wait_until="domcontentloaded")
        return self.page.url

    def reopen_page(self, keyword: str, page_no: int, per_page: int,
                    target_url: str = "") -> str:
        """会话重启后回到刚才那一页：依赖页面翻页链接的引擎要从第 1 页重放过去。"""
        click_pages = (self.name == "toutiao"
                       or (self.is_mobile and getattr(self.engine, "mobile_paginate_click", False)))
        if page_no > 1 and click_pages:
            last = self.navigate_search(keyword, 1, per_page, target_url)
            if not last:
                return ""
            for p in range(2, page_no + 1):
                last = self.navigate_search(keyword, p, per_page)
                if not last:
                    return ""
            return last or ""
        return self.navigate_search(keyword, page_no, per_page, target_url)

    def resolve_url(self, url: str) -> str:
        """解析百度等跳转链接的真实落地地址（不跟随完整页面内容）。"""
        if not url:
            return ""
        try:
            resp = self.ctx.request.get(url, max_redirects=0, timeout=8000)
            loc = resp.headers.get("location") or resp.headers.get("Location")
            if loc:
                return loc if loc.startswith("http") else "https://" + loc.lstrip("/")
            return resp.url or url
        except Exception:
            return ""

    def _resolve_goto(self, url: str) -> str:
        """谷歌 /goto?url=CAES... 是加密串，只能开临时页跟一次跳转拿真实地址。"""
        page = None
        try:
            page = self.ctx.new_page()
            page.goto(url, wait_until="commit", timeout=8000)
            for _ in range(12):
                if "google." not in page.url and "/goto?" not in page.url:
                    return page.url
                page.wait_for_timeout(250)
            return ""
        except Exception:
            return ""
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def enrich(self, items: list[ResultItem], target: str = "") -> None:
        for item in items:
            if self.name == "google" and item.href and "/goto?" in item.href:
                # 只在可见域名就是目标站时才还原（每页通常 1–3 条），避免整页 10 条各开一次临时页
                if target and target in (item.display or "").lower():
                    resolved = self._resolve_goto(item.href)
                    if resolved:
                        item.real_url = resolved
                continue
            if item.real_url and "baidu.com/link" not in item.real_url:
                continue
            if item.href and "baidu.com/link" in item.href:
                resolved = self.resolve_url(item.href)
                if resolved:
                    item.real_url = resolved
            elif not item.real_url:
                item.real_url = decode_wrapped_url(item.href, self.name)

    def blocked_reason(self, url: str) -> str:
        try:
            body = self.page.inner_text("body")[:2000]
        except Exception:
            body = ""
        reason = self.engine.blocked_reason(url, body)
        if reason:
            return reason
        for sel in tuple(getattr(self.engine, "captcha_selectors", ()) or ()):
            try:
                el = self.page.query_selector(sel)
                if el is not None and (not hasattr(el, "is_visible") or el.is_visible()):
                    return f"{self.engine.label}触发安全验证，请降低频率或在可见模式下人工验证"
            except Exception:
                continue
        return ""

    def mark_hits(self, hits: list[dict[str, Any]]) -> int:
        if not hits:
            return 0
        payload = []
        for h in hits:
            global_rank = h.get("global_rank")
            if h.get("kind") == "organic" and global_rank:
                label = f"#{global_rank} 自然排名"
                color = "#15803D"
            elif h.get("kind") == "brand":
                label, color = "品牌专区", "#B45309"
            elif h.get("kind") == "card":
                label, color = "聚合卡片", "#1D4ED8"
            elif h.get("kind") == "ad":
                label, color = "竞价广告", "#B91C1C"
            else:
                label, color = str(h.get("type") or "命中"), "#475467"
            if h.get("label"):
                label = str(h["label"])
            payload.append({"id": h.get("hit_id") or "", "label": label, "color": color})
        try:
            return int(self.page.evaluate(MARK_HITS_JS, payload) or 0)
        except Exception:
            return 0

    def clear_hit_marks(self) -> None:
        try:
            self.page.evaluate(
                "() => document.querySelectorAll('.ic-hit-mark, .ic-hit-label')"
                ".forEach((el) => el.remove())"
            )
        except Exception:
            pass

    def _shot_region(self, path: Path, x: float, y: float, w: float, h: float,
                     pad: int = 8, max_h: int = 900) -> bool:
        """按页面坐标截一块区域（可截视口外的内容）。"""
        if w <= 0 or h <= 0:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            vh = int((self.page.viewport_size or {}).get("height") or 900)
            vw = int((self.page.viewport_size or {}).get("width") or 1440)
            # clip 以当前视口为坐标；区块在首屏外时先滚过去
            scroll_y = float(self.page.evaluate("window.scrollY") or 0)
            if y < scroll_y or y + min(float(h), float(max_h)) > scroll_y + vh:
                self.page.evaluate("(yy) => window.scrollTo(0, Math.max(0, yy - 80))", float(y))
                self.page.wait_for_timeout(350)
                scroll_y = float(self.page.evaluate("window.scrollY") or 0)
            left = max(0.0, float(x) - pad)
            top = max(0.0, float(y) - scroll_y - pad)
            clip_w = min(max(1.0, float(w) + pad * 2), max(1.0, vw - left))
            clip_h = min(max(1.0, float(h) + pad * 2), float(max_h), max(1.0, vh - top))
            self.page.screenshot(path=str(path), clip={
                "x": round(left), "y": round(top),
                "width": round(clip_w), "height": round(clip_h),
            })
            return True
        except Exception:
            return False

    def capture_suggestions(self, keyword: str, path: Path) -> list[str]:
        """在结果页搜索框里重新输入关键词，截取联想下拉面板并返回词条。"""
        origin_url = ""
        try:
            origin_url = self.page.url or ""
        except Exception:
            origin_url = ""
        el = self._pick_search_input()
        if not el:
            return []
        try:
            el.click(timeout=4000)
            self._dwell(0.15, 0.35)
            try:
                el.fill("")
            except Exception:
                pass
            el.type(keyword, delay=random.uniform(55, 110))
            try:
                if (el.input_value() or "").strip() != keyword.strip():
                    el.fill(keyword)
            except Exception:
                pass
        except Exception:
            return []

        payload: dict[str, Any] | None = None
        deadline = time.time() + 3.2
        while time.time() < deadline:
            try:
                mobile = bool(getattr(self, "is_mobile", False))
                sels = (self.engine.suggest_selectors_for(mobile)
                        if hasattr(self.engine, "suggest_selectors_for") else self.engine.suggest_selectors)
                item_sels = (self.engine.suggest_items_for(mobile)
                             if hasattr(self.engine, "suggest_items_for") else self.engine.suggest_items)
                payload = self.page.evaluate(SUGGEST_JS, {
                    "sels": list(sels),
                    "itemSels": list(item_sels),
                })
            except Exception:
                payload = None
            if payload and payload.get("words"):
                break
            self.page.wait_for_timeout(300)

        words = [str(w) for w in ((payload or {}).get("words") or []) if str(w).strip()]
        if words and payload:
            rect = payload.get("rect") or {}
            try:
                box = el.bounding_box() or {}
                sx, sy = self.page.evaluate("[window.scrollX || 0, window.scrollY || 0]")
                left = min(float(box.get("x", 0)) + sx, float(rect.get("x", 0)))
                top = min(float(box.get("y", 0)) + sy, float(rect.get("y", 0)))
                right = max(float(box.get("x", 0)) + sx + float(box.get("width", 0)),
                            float(rect.get("x", 0)) + float(rect.get("w", 0)))
                bottom = max(float(box.get("y", 0)) + sy + float(box.get("height", 0)),
                             float(rect.get("y", 0)) + float(rect.get("h", 0)))
                self._shot_region(path, left, top, right - left, bottom - top, pad=10)
            except Exception:
                pass
        try:
            self.page.keyboard.press("Escape")
        except Exception:
            pass
        if self.is_mobile and origin_url:
            try:
                self.page.goto(origin_url, wait_until="domcontentloaded",
                               timeout=int(min(self.cfg.wait_timeout, 15) * 1000))
                self.wait_results(min(self.cfg.wait_timeout, 15))
            except Exception:
                pass
        return words

    def capture_related(self, path: Path) -> str:
        """截取「相关搜索 / 大家还在搜」区块，返回截图路径；截完恢复原滚动位置。"""
        try:
            origin_y = float(self.page.evaluate("window.scrollY") or 0)
        except Exception:
            origin_y = 0.0
        try:
            try:
                info = self.page.evaluate(RELATED_JS, list(RELATED_LABELS))
            except Exception:
                info = None
            if not info:
                # 部分引擎的相关搜索要滚到底部才渲染，且移动端可能异步加载，轮询等待几秒
                try:
                    self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    for _ in range(10):
                        self.page.wait_for_timeout(400)
                        info = self.page.evaluate(RELATED_JS, list(RELATED_LABELS))
                        if info:
                            break
                except Exception:
                    info = None
            if not info:
                return ""
            if self._shot_region(path, float(info.get("x", 0)), float(info.get("y", 0)),
                                 float(info.get("w", 0)), float(info.get("h", 0)),
                                 pad=12, max_h=800):
                return str(path)
            return ""
        except Exception:
            return ""
        finally:
            try:
                self.page.evaluate("(y) => window.scrollTo(0, y)", origin_y)
                self.page.wait_for_timeout(150)
            except Exception:
                pass

    def capture(self, path: Path, hits: Optional[list[dict[str, Any]]] = None) -> Optional[str]:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if hits:
                self.mark_hits(hits)
            self.page.screenshot(path=str(path), full_page=True)
            return str(path)
        except Exception:
            try:
                self.page.screenshot(path=str(path), full_page=False)
                return str(path)
            except Exception:
                return None
        finally:
            self.clear_hit_marks()

    def close(self) -> None:
        try:
            if self.ctx:
                self.ctx.close()
        except Exception:
            pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass


def _wait_manual_verify(sess: BrowserSession, cfg: JobConfig, announce: bool = True) -> bool:
    """可见模式下等待用户在浏览器里通过验证码。"""
    if cfg.headless or cfg.captcha_wait <= 0:
        return False
    if announce:
        sess.emit({
            "type": "log",
            "level": "warn",
            "message": "检测到安全验证，请在弹出的浏览器窗口中完成验证（最多等待 %d 秒）" % cfg.captcha_wait,
        })
    deadline = time.time() + cfg.captcha_wait
    mobile = str(getattr(cfg, "device", "desktop") or "desktop").lower() == "mobile"
    if mobile and hasattr(sess.engine, "wait_selector_for"):
        wait_sel = sess.engine.wait_selector_for(True)
    else:
        wait_sel = sess.engine.wait_selector
    while time.time() < deadline:
        sess.page.wait_for_timeout(1500)
        if sess.page.query_selector(wait_sel):
            if not sess.blocked_reason(sess.page.url):
                return True
    return False

def _try_solve_captcha(sess: BrowserSession, cfg: JobConfig, emit, tag: str) -> bool:
    """先自动识别验证码（本地/打码平台），通过返回 True；未配置或失败返回 False。"""
    try:
        from .captcha import CaptchaError, SolverConfig, solve_baidu
    except Exception:
        return False
    sc = SolverConfig.from_job(cfg)
    if not sc.ready:
        return False
    try:
        solve_baidu(sess.page, sc, emit)
    except CaptchaError as exc:
        emit({"type": "log", "level": "warn", "message": f"{tag} 自动识别验证码失败：{exc}"})
        return False
    except Exception as exc:
        emit({"type": "log", "level": "warn", "message": f"{tag} 自动识别验证码异常：{exc}"})
        return False
    passed = not sess.blocked_reason(sess.page.url)
    emit({"type": "log", "level": "ok" if passed else "warn",
          "message": f"{tag} 验证码自动识别后{'已通过' if passed else '仍在验证页'}"})
    return passed


def _wait_page_ready(sess: BrowserSession, cfg: JobConfig) -> None:
    """等结果容器出现、关掉 Cookie 弹窗；失败不抛异常，交给后面的解析。"""
    waiter = getattr(sess, "wait_results", None)
    try:
        if callable(waiter):
            waiter(cfg.wait_timeout / 2.0)
        else:
            sess.page.wait_for_selector(sess.engine.wait_selector,
                                        timeout=cfg.wait_timeout * 1000 // 2)
    except Exception:
        pass
    sess.page.wait_for_timeout(1200)
    sess.dismiss_overlays()


def _job_tasks(cfg: JobConfig) -> list[dict[str, Any]]:
    if cfg.tasks:
        tasks: list[dict[str, Any]] = []
        for item in cfg.tasks:
            url = str(item.get("target_url") or "").strip()
            tasks.append({
                "brand": str(item.get("brand") or "").strip(),
                "keyword": str(item.get("keyword") or "").strip(),
                "target_url": url,
                "target_domain": normalize_domain(url),
                "exact_url": normalize_url_key(url) if cfg.lock_target_url else "",
                "library_id": item.get("library_id"),
            })
        return [t for t in tasks if t["keyword"] and t["target_domain"]]
    target = normalize_domain(cfg.target_domain)
    return [
        {"brand": "", "keyword": kw, "target_url": cfg.target_domain,
         "target_domain": target,
         "exact_url": normalize_url_key(cfg.target_domain) if cfg.lock_target_url else "",
         "library_id": None}
        for kw in cfg.keywords if kw and target
    ]


def _hit_summary(type_stats: dict[str, dict[str, Any]]) -> str:
    labels = {"brand": "品牌", "card": "卡片", "ad": "竞价", "organic": "自然"}
    parts = [f"{labels[k]} {type_stats[k]['count']}" for k in ("brand", "card", "ad", "organic")
             if type_stats[k]["count"]]
    return " · ".join(parts) if parts else "0 命中"


def _brands_label(brands: list[str], limit: int = 5) -> str:
    """报告参数区里的品牌，直接写品牌名，不再只给一个数字。"""
    if not brands:
        return "—"
    shown = "、".join(brands[:limit])
    if len(brands) > limit:
        shown += f" 等 {len(brands)} 个品牌"
    return shown


def run_job(cfg: JobConfig, emit: Emit, stop_flag: Optional[Callable[[], bool]] = None,
            outdir: Optional[Path] = None) -> dict[str, Any]:
    tasks = _job_tasks(cfg)
    targets = sorted({t["target_domain"] for t in tasks if t["target_domain"]})
    brands = sorted({t["brand"] for t in tasks if t["brand"]})
    if len(targets) == 1:
        target_label = targets[0]
    elif len(brands) == 1:
        target_label = f"{brands[0]}（{len(targets)} 个目标）"
    else:
        target_label = f"多品牌（{len(targets)} 个目标）"
    if outdir is None and cfg.output_dir:
        outdir = Path(cfg.output_dir)
    if outdir is None:
        base = (data_dir() / "outputs") if getattr(sys, "frozen", False) else (
            Path(__file__).resolve().parent.parent / "outputs")
        outdir = base / datetime.now().strftime("%Y%m%d_%H%M%S")
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    cfg.output_dir = str(outdir)

    engines = cfg.enabled_engines()
    total_tasks = len(engines) * len(tasks)
    done = 0
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    emit({"type": "start", "total": total_tasks, "outdir": str(outdir),
          "target": target_label, "targets": targets, "brands": brands,
          "engines": engines, "tasks": len(tasks)})

    detail_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    hit_rows: list[dict[str, Any]] = []
    stats = {"tasks": 0, "hit_tasks": 0, "pages": 0, "hits": 0}

    for engine_name in engines:
        if stop_flag and stop_flag():
            break
        label = ENGINE_LABEL[engine_name]
        sess = BrowserSession(engine_name, cfg, emit)
        try:
            emit({"type": "log", "level": "info", "message": f"[{label}] 启动浏览器…"})
            sess.start()
        except Exception as e:
            emit({"type": "log", "level": "error", "message": f"[{label}] 浏览器启动失败：{e}"})
            for task in tasks:
                summary_rows.append({
                    "时间": started_at, "品牌": task["brand"], "关键词": task["keyword"],
                    "目标URL": task["target_url"], "搜索引擎": label, "是否命中": "否",
                    "品牌专区数": 0, "品牌首现页": "", "聚合卡片数": 0, "卡片首现页": "",
                    "竞价广告数": 0, "广告首现页": "", "自然排名数": 0, "自然首现页": "",
                    "自然首现页内位": "", "自然首现全局位": "", "命中URL": "", "命中总数": 0, "检查页数": 0,
                    "状态": "浏览器启动失败",
                })
                emit({"type": "task_done", "library_id": task.get("library_id"),
                      "brand": task["brand"], "keyword": task["keyword"],
                      "target_url": task["target_url"], "engine": engine_name,
                      "engine_label": label, "status": "error", "summary": "浏览器启动失败",
                      "hit_count": 0})
                done += 1
                emit({"type": "progress", "done": done, "total": total_tasks})
            continue

        if cfg.humanize:
            try:
                emit({"type": "log", "level": "info",
                      "message": f"[{label}] 预热：先访问首页{'和预热网址' if cfg.warmup_urls else ''}…"})
                sess.warm_up()
            except Exception as exc:
                emit({"type": "log", "level": "warn", "message": f"[{label}] 预热失败，忽略：{exc}"})

        try:
            sess_ok = True
            for task in tasks:
                if not sess_ok or (stop_flag and stop_flag()):
                    break
                kw = task["keyword"]
                brand = task["brand"]
                target = task["target_domain"]
                target_url = task["target_url"]
                library_id = task.get("library_id")
                hit_list: list[dict[str, Any]] = []
                first_page = None
                first_rank: Any = None
                first_url = ""
                hit_types: list[str] = []
                type_stats = {
                    k: {"count": 0, "first_page": None, "first_rank": "",
                        "first_global_rank": "", "url": ""}
                    for k in ("brand", "card", "ad", "organic")
                }
                pages_checked = 0
                task_status = "正常"
                organic_before = 0
                fname_base = safe_name(f"{brand}_{kw}" if brand and brand != kw else kw)

                for page_no in range(1, cfg.max_pages + 1):
                    if stop_flag and stop_flag():
                        break
                    mobile = str(getattr(cfg, "device", "desktop") or "desktop").lower() == "mobile"
                    if mobile and getattr(sess.engine, "mobile_build_url", False):
                        url = sess.engine.build_url(kw, page_no, cfg.results_per_page, mobile=True)
                    else:
                        url = sess.engine.build_url(kw, page_no, cfg.results_per_page)
                    emit({"type": "log", "level": "info",
                          "message": f"[{label}] {kw} · 第 {page_no} 页"})
                    status = "ok"
                    message = ""
                    items: list[ResultItem] = []
                    organic_on_page = 0
                    attempt = 0
                    shot = None
                    suggest_words: list[str] = []
                    suggest_shot = ""
                    related_shot = ""
                    try:
                        navigated = sess.navigate_search(kw, page_no, cfg.results_per_page, target_url)
                        url = sess.page.url
                        if not navigated:
                            status = "no_results"
                            message = "已到末页（没有找到“下一页”入口）"
                        else:
                            _wait_page_ready(sess, cfg)
                            reason = sess.blocked_reason(url)
                            retries = max(0, int(cfg.captcha_retry))
                            # 配了识别器就直接过验证；没配或失败再看能不能等人工
                            if reason and _try_solve_captcha(sess, cfg, emit, f"[{label}] {kw}"):
                                reason = ""
                            # 可见模式下先等人工过验证，避免把用户正在操作的窗口关掉
                            if reason and not cfg.headless and cfg.captcha_wait > 0:
                                if _wait_manual_verify(sess, cfg):
                                    reason = ""
                            # 仍被拦：关掉这个引擎的浏览器会话，重启后重新打开该页
                            while reason and attempt < retries and status == "ok":
                                attempt += 1
                                wait_s = max(0.0, float(cfg.captcha_retry_delay)) + random.uniform(0.5, 1.5)
                                emit({"type": "log", "level": "warn",
                                      "message": f"[{label}] {kw} · 第 {page_no} 页遇到{reason}；"
                                                 f"{wait_s:.1f}s 后关闭浏览器会话并重启（{attempt}/{retries}）"})
                                sess.page.wait_for_timeout(int(wait_s * 1000))
                                try:
                                    sess.close()
                                    sess.start()
                                except Exception as exc:
                                    status = "error"
                                    message = f"浏览器重启失败：{exc}"
                                    sess_ok = False
                                    emit({"type": "log", "level": "error",
                                          "message": f"[{label}] 浏览器重启失败：{exc}"})
                                    break
                                emit({"type": "log", "level": "info",
                                      "message": f"[{label}] 浏览器会话已重启，重新打开第 {page_no} 页"})
                                try:
                                    navigated = sess.reopen_page(kw, page_no, cfg.results_per_page,
                                                                 target_url)
                                except Exception:
                                    navigated = False
                                if not navigated:
                                    status = "error"
                                    message = "浏览器重启后未能打开该页"
                                    break
                                url = sess.page.url
                                _wait_page_ready(sess, cfg)
                                reason = sess.blocked_reason(url)
                                if not reason:
                                    emit({"type": "log", "level": "ok",
                                          "message": f"[{label}] {kw} · 第 {page_no} 页重启浏览器后重试通过"
                                                     f"（第 {attempt} 次）"})
                            if status == "ok" and reason:
                                if _try_solve_captcha(sess, cfg, emit, f"[{label}] {kw}"):
                                    reason = ""
                                elif _wait_manual_verify(sess, cfg):
                                    reason = ""
                                else:
                                    status = "captcha"
                                    message = reason if not attempt else f"{reason}（已重启浏览器重试 {attempt} 次）"
                            if status == "ok":
                                # 头条页首热榜/聚合卡片可能比自然结果先渲染，
                                # 第一次只看到非自然卡片时再等一次，避免慢网误报无结果。
                                for parse_attempt in range(2):
                                    mobile = str(getattr(cfg, "device", "desktop") or "desktop").lower() == "mobile"
                                    if mobile:
                                        raw = sess.page.evaluate(sess.engine.extract_js(True)) or []
                                    else:
                                        raw = sess.page.evaluate(sess.engine.extract_js()) or []
                                    items = sess.engine.parse_items(raw)
                                    sess.enrich(items, target)
                                    if (sess.name in ("toutiao", "bing") and parse_attempt == 0
                                            and not any(i.kind == "organic" for i in items)):
                                        sess.page.wait_for_timeout(1500)
                                        continue
                                    break
                                if page_no == 1 and cfg.screenshot_related:
                                    related_path = (outdir / engine_name /
                                                    f"{fname_base}_{engine_name}_p1_related.png")
                                    related_shot = sess.capture_related(related_path)
                                    if related_shot:
                                        emit({"type": "log", "level": "ok",
                                              "message": f"[{label}] {kw} · 已截取相关搜索区块"})
                                    else:
                                        emit({"type": "log", "level": "info",
                                              "message": f"[{label}] {kw} · 未找到相关搜索区块"})
                                organic_on_page = sum(1 for i in items if i.kind == "organic")
                                if not items:
                                    status = "no_results"
                                    message = "该页未解析到自然结果（可能已到末页或页面结构变化）"
                    except Exception as e:
                        status = "network_error" if "timeout" in str(e).lower() else "error"
                        message = str(e).split("\n")[0][:200]

                    pages_checked += 1
                    stats["pages"] += 1

                    hits_this_page = []
                    if items:
                        for item in items:
                            if cfg.organic_only and item.kind != "organic":
                                continue
                            matched, hit_url = judge_hit(item, target, engine_name,
                                                         task.get("exact_url", ""))
                            if matched:
                                global_rank = None
                                if item.kind == "organic" and item.rank:
                                    global_rank = calc_global_rank(
                                        page_no, item.rank, cfg.results_per_page,
                                        previous_organic=organic_before,
                                    )
                                hits_this_page.append({
                                    "rank": item.rank,
                                    "page": page_no,
                                    "pos_in_page": item.rank if item.kind == "organic" else "",
                                    "global_rank": global_rank,
                                    "pos": item.pos,
                                    "kind": item.kind,
                                    "type": KIND_LABEL.get(item.kind, item.kind),
                                    "title": item.title,
                                    "url": hit_url or item.real_url or item.href,
                                    "display": item.display,
                                    "hit_id": item.hit_id,
                                })

                    need_shot = bool(hits_this_page) and cfg.screenshot_on_hit or cfg.screenshot_all_pages or status in ("captcha", "error", "network_error")
                    if need_shot:
                        fname = f"{fname_base}_{engine_name}_p{page_no}"
                        if status in ("captcha", "error", "network_error"):
                            fname += "_" + status
                        shot = sess.capture(outdir / engine_name / f"{fname}.png", hits_this_page)

                    if cfg.save_html and (hits_this_page or status != "ok"):
                        try:
                            html_path = outdir / engine_name / f"{fname_base}_{engine_name}_p{page_no}.html"
                            html_path.write_text(sess.page.content(), encoding="utf-8")
                        except Exception:
                            pass

                    # 下拉词截图会改写结果页搜索框（移动端还会打开联想浮层），放到结果截图和解析之后，
                    # 避免影响命中判定、整页截图和后续翻页。
                    if status == "ok" and page_no == 1 and cfg.screenshot_suggest:
                        suggest_path = (outdir / engine_name /
                                        f"{fname_base}_{engine_name}_p1_suggest.png")
                        emit({"type": "log", "level": "info",
                              "message": f"[{label}] {kw} · 截取搜索框下拉词…"})
                        suggest_words = sess.capture_suggestions(kw, suggest_path)
                        if suggest_words and suggest_path.is_file():
                            suggest_shot = str(suggest_path)
                            emit({"type": "log", "level": "ok",
                                  "message": f"[{label}] {kw} · 下拉词 {len(suggest_words)} 条"})
                        else:
                            suggest_words = []
                            emit({"type": "log", "level": "warn",
                                  "message": f"[{label}] {kw} · 未获取到下拉词"
                                             "（该引擎未返回联想面板，或当前为无头模式）"})

                    if hits_this_page:
                        stats["hits"] += len(hits_this_page)
                        hit_types.extend(h["type"] for h in hits_this_page)
                        if first_page is None:
                            first_page = page_no
                            first_hit = hits_this_page[0]
                            first_rank = (first_hit["global_rank"]
                                          if first_hit["kind"] == "organic" else first_hit["type"])
                            first_url = first_hit["url"]
                        for h in hits_this_page:
                            st = type_stats[h["kind"]]
                            st["count"] += 1
                            if st["first_page"] is None:
                                st["first_page"] = page_no
                                st["first_rank"] = h["rank"] if h["kind"] == "organic" else ""
                                st["first_global_rank"] = h["global_rank"] if h["kind"] == "organic" else ""
                                st["url"] = h["url"]
                            hit_rows.append({
                                "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "品牌": brand,
                                "关键词": kw,
                                "目标URL": target_url,
                                "搜索引擎": label,
                                "页码": page_no,
                                "页内位次": h["pos_in_page"],
                                "全局排名": h["global_rank"] if h["kind"] == "organic" else "",
                                "类型": h["type"],
                                "标题": h["title"],
                                "URL": h["url"],
                                "截图": shot or "",
                            })
                        hit_list.extend(hits_this_page)

                    detail_rows.append({
                        "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "品牌": brand,
                        "关键词": kw,
                        "目标URL": target_url,
                        "搜索引擎": label,
                        "页码": page_no,
                        "状态": {"ok": "正常", "no_results": "无结果/末页", "captcha": "安全验证",
                                 "network_error": "网络超时", "error": "页面异常"}.get(status, status),
                        "命中数": len(hits_this_page),
                        "命中类型": "、".join(sorted({h["type"] for h in hits_this_page})) or "",
                        "命中排位": "、".join(
                            (f"自然#{h['global_rank']}" if h["kind"] == "organic" else h["type"])
                            for h in hits_this_page
                        ),
                        "命中URL": "\n".join(h["url"] for h in hits_this_page),
                        "命中标题": "\n".join(h["title"] for h in hits_this_page),
                        "截图": shot or "",
                        "下拉词": " / ".join(suggest_words),
                        "下拉词截图": suggest_shot,
                        "相关搜索截图": related_shot,
                        "搜索URL": url,
                        "备注": message,
                    })

                    emit({"type": "page", "keyword": kw, "brand": brand, "target_url": target_url,
                          "target_domain": target, "library_id": library_id,
                          "engine": engine_name, "engine_label": label,
                          "page": page_no, "status": status, "message": message,
                          "hits": hits_this_page, "screenshot": shot, "search_url": url,
                          "suggestions": suggest_words, "suggest_screenshot": suggest_shot,
                          "related_screenshot": related_shot})

                    if status in ("captcha", "network_error", "error"):
                        task_status = {"captcha": "安全验证", "network_error": "网络超时"}.get(status, "页面异常")
                        if status == "captcha" and attempt:
                            task_status += f"（已重启浏览器重试 {attempt} 次）"
                        break
                    if hits_this_page and cfg.stop_on_hit and any(h["kind"] == "organic" for h in hits_this_page):
                        break
                    if status == "no_results" and page_no >= 1:
                        break
                    organic_before += organic_on_page
                    time.sleep(random.uniform(cfg.delay_min, cfg.delay_max))

                stats["tasks"] += 1
                if hit_list:
                    stats["hit_tasks"] += 1
                summary_rows.append({
                    "时间": started_at,
                    "品牌": brand,
                    "关键词": kw,
                    "目标URL": target_url,
                    "搜索引擎": label,
                    "是否命中": "是" if hit_list else "否",
                    "品牌专区数": type_stats["brand"]["count"],
                    "品牌首现页": type_stats["brand"]["first_page"] or "",
                    "聚合卡片数": type_stats["card"]["count"],
                    "卡片首现页": type_stats["card"]["first_page"] or "",
                    "竞价广告数": type_stats["ad"]["count"],
                    "广告首现页": type_stats["ad"]["first_page"] or "",
                    "自然排名数": type_stats["organic"]["count"],
                    "自然首现页": type_stats["organic"]["first_page"] or "",
                    "自然首现页内位": type_stats["organic"]["first_rank"] or "",
                    "自然首现全局位": type_stats["organic"]["first_global_rank"] or "",
                    "命中URL": type_stats["organic"]["url"] or first_url,
                    "命中总数": len(hit_list),
                    "检查页数": pages_checked,
                    "状态": task_status,
                })
                done += 1
                result_status = "error" if task_status != "正常" else ("hit" if hit_list else "miss")
                result_summary = _hit_summary(type_stats) if hit_list else (
                    task_status if task_status != "正常" else "0 命中"
                )
                emit({"type": "task_done", "library_id": library_id, "brand": brand,
                      "keyword": kw, "target_url": target_url, "engine": engine_name,
                      "engine_label": label, "status": result_status,
                      "summary": result_summary, "hit_count": len(hit_list),
                      "first_page": first_page, "first_rank": first_rank,
                      "natural_first_page": type_stats["organic"]["first_page"],
                      "natural_global_rank": type_stats["organic"]["first_global_rank"]})
                emit({"type": "progress", "done": done, "total": total_tasks})
                if hit_list:
                    natural_page = type_stats["organic"]["first_page"]
                    natural_rank = type_stats["organic"]["first_global_rank"]
                    if natural_page:
                        msg = f"[{label}] {kw} → 命中，自然首现第 {natural_page} 页（#{natural_rank}）"
                    else:
                        pos_desc = f"第{first_rank}位" if isinstance(first_rank, int) else str(first_rank or "")
                        msg = f"[{label}] {kw} → 命中，首现第 {first_page} 页（{pos_desc}）"
                else:
                    msg = f"[{label}] {kw} → 未命中"
                emit({"type": "log", "level": "ok" if hit_list else "info", "message": msg})
                time.sleep(random.uniform(0.5, 1.5))
            if stop_flag and stop_flag():
                break
        finally:
            sess.close()
            emit({"type": "log", "level": "info", "message": f"[{label}] 浏览器已关闭"})

    paths = write_reports(outdir, summary_rows, detail_rows, hit_rows, {
        "目标域名": target_label,
        "品牌": _brands_label(brands),
        "开始时间": started_at,
        "结束时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "关键词数": len(tasks),
        "引擎数": len(engines),
        "翻页上限": cfg.max_pages,
        "任务数": stats["tasks"],
        "命中任务数": stats["hit_tasks"],
        "命中记录数": stats["hits"],
        "检查页数": stats["pages"],
    })

    result = {
        "type": "done",
        "outdir": str(outdir),
        "csv": paths.get("csv", ""),
        "xlsx": paths.get("xlsx", ""),
        "summary": {
            "tasks": stats["tasks"], "hit_tasks": stats["hit_tasks"],
            "hits": stats["hits"], "pages": stats["pages"],
            "keywords": len(tasks), "engines": len(engines),
            "brands": len(brands), "targets": targets,
        },
    }
    emit(result)
    return result

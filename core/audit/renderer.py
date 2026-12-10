"""用项目内置的 Chrome 做 JS 渲染，拿到渲染后的 DOM 再解析。

设计取舍：
- 渲染是串行的（和 Screaming Frog 一样），开启渲染时抓取并发降到 1，避免多实例抢 GPU/端口；
- 浏览器只用 `vendor/chrome-win64`（打包后 `browser/chrome-win64`），不依赖用户装没装 Chrome；
- 渲染失败不影响主流程，退回静态 HTML 并记 error。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..browser import bundled_chrome
from .a11y import RUN_JS, axe_path, summarize


@dataclass
class RenderResult:
    html: str = ""
    final_url: str = ""
    screenshot: str = ""
    error: str = ""
    js_errors: int = 0
    error_text: str = ""
    frames: int = 0
    js_result: str = ""
    axe_raw: str = "[]"
    axe_violations: int = 0
    axe_impact: str = ""
    axe_rules: str = ""


class Renderer:
    def __init__(self, wait_ms: int = 1200, timeout_ms: int = 30000,
                 screenshot_dir: str | Path | None = None, headless: bool = True,
                 width: int = 1366, height: int = 900) -> None:
        self.wait_ms = max(0, int(wait_ms))
        self.timeout_ms = max(3000, int(timeout_ms))
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else None
        self.headless = headless
        self.size = (width, height)
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None

    def __enter__(self) -> "Renderer":
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def start(self) -> None:
        if self._browser is not None:
            return
        from playwright.sync_api import sync_playwright

        found = bundled_chrome()
        if not found:
            raise RuntimeError("未找到内置 Chrome，请先运行「准备内置浏览器.ps1」")
        exe, _version = found
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            executable_path=str(exe), headless=self.headless,
            args=["--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                  "--no-first-run", "--no-default-browser-check", "--mute-audio"],
        )
        self._context = self._browser.new_context(
            viewport={"width": self.size[0], "height": self.size[1]},
            ignore_https_errors=True,
        )
        self._context.set_default_timeout(self.timeout_ms)

    def render(self, url: str, shot_name: str = "", script: str = "",
               axe: bool = False) -> RenderResult:
        out = RenderResult()
        if self._context is None:
            try:
                self.start()
            except Exception as exc:
                out.error = f"渲染器启动失败：{exc}"
                return out
        page = None
        try:
            page = self._context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(f"JS 异常：{exc}"))
            page.on("console", lambda msg: errors.append(f"console.error：{msg.text}")
                    if getattr(msg, "type", "") == "error" else None)
            resp = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            if self.wait_ms:
                page.wait_for_timeout(self.wait_ms)
            out.html = page.content()
            out.final_url = page.url
            # iframe 内容也拼进 DOM，链在 iframe 里的内页才不会漏
            child_frames = [f for f in page.frames if f != page.main_frame]
            out.frames = len(child_frames)
            for frame in child_frames:
                try:
                    inner = frame.content()
                    if inner:
                        out.html += f"\n<!-- iframe: {frame.url} -->\n" + inner
                except Exception:
                    continue
            out.js_errors = len(errors)
            out.error_text = " | ".join(errors[:5])[:500]
            if script:
                try:
                    value = page.evaluate(script)
                    out.js_result = "" if value is None else str(value)[:2000]
                except Exception as exc:
                    msg = f"{type(exc).__name__}：{exc}".replace("\n", " ")
                    out.js_result = ("执行失败：" + msg)[:160]
            if axe:
                try:
                    lib = axe_path()
                    if lib is not None:
                        page.add_script_tag(path=str(lib))
                        out.axe_raw = page.evaluate(RUN_JS) or "[]"
                        info = summarize(out.axe_raw)
                        out.axe_violations = info["violations"]
                        out.axe_impact = info["impact"]
                        out.axe_rules = info["rules"]
                except Exception as exc:
                    out.error = (out.error + f" axe 失败：{type(exc).__name__}").strip()
            if self.screenshot_dir and shot_name:
                self.screenshot_dir.mkdir(parents=True, exist_ok=True)
                target = self.screenshot_dir / f"{shot_name}.png"
                page.screenshot(path=str(target), full_page=False)
                out.screenshot = str(target)
            if resp is not None and resp.status >= 400:
                out.error = f"渲染返回 HTTP {resp.status}"
        except Exception as exc:
            out.error = f"{type(exc).__name__}：{exc}"
        finally:
            try:
                if page is not None:
                    page.close()
            except Exception:
                pass
        return out

    def close(self) -> None:
        for item in (self._context, self._browser):
            try:
                if item is not None:
                    item.close()
            except Exception:
                pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._context = self._browser = self._pw = None

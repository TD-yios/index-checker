"""外链自动提交执行器：用内置 Chrome 逐条打开资源 URL，记录真实 HTTP 状态。

这一层刻意只做「打开 + 观察 + 记录」，不做：
- 绕过验证码 / 伪造指纹；
- 批量注册、自动填手机号；
- 对目标站做并发轰炸（默认串行，且带间隔）。

原因：这 2 万多条资源里，能真正留链接的是目录站/黄页的提交表单，那种必须
登录 + 手机号，自动化成本和封号风险都不划算；占绝大多数的「?q=域名」查询页，
打开一次就等于完成，不需要也不该高频重复请求。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .browser import bundled_chrome

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")

VERIFY_HINTS = ("安全验证", "验证码", "滑动验证", "人机验证", "verify", "captcha", "Just a moment")


@dataclass
class SubmitOptions:
    workers: int = 1          # 并发标签页数，每个线程一个独立 Chromium
    timeout_ms: int = 20000
    wait_ms: int = 600        # 打开后停留，确保页面完成首屏请求
    retry: int = 1            # 失败重试次数（仅网络类错误）
    headless: bool = True
    delay: float = 0.4        # 每条之间的基础间隔（秒）

    def clamp(self) -> "SubmitOptions":
        self.workers = max(1, min(int(self.workers or 1), 4))
        self.timeout_ms = max(5000, min(int(self.timeout_ms or 20000), 60000))
        self.wait_ms = max(0, min(int(self.wait_ms or 0), 5000))
        self.retry = max(0, min(int(self.retry or 0), 3))
        self.delay = max(0.0, min(float(self.delay or 0), 10.0))
        return self


class Submitter:
    """串行/小并发地打开资源 URL，并把结果写回 backlink_resources。"""

    def __init__(self, store, options: SubmitOptions | None = None,
                 on_event=None, should_stop=None):
        self.store = store
        self.opt = (options or SubmitOptions()).clamp()
        self.on_event = on_event
        self.should_stop = should_stop or (lambda: False)
        self._lock = threading.Lock()
        self.stats = {"total": 0, "done": 0, "ok": 0, "fail": 0, "verify": 0}

    # ---------- 对外 ----------
    def run(self, ids: list[int]) -> dict:
        self.stats["total"] = len(ids)
        if not ids:
            return self.stats
        exe = bundled_chrome()
        if not exe:
            raise RuntimeError("未找到内置 Chrome，请先运行「准备内置浏览器.ps1」")
        exe_path = str(exe[0])

        if self.opt.workers <= 1:
            self._run_worker(exe_path, ids)
        else:
            chunks = [ids[i::self.opt.workers] for i in range(self.opt.workers)]
            threads = [
                threading.Thread(target=self._run_worker, args=(exe_path, part), daemon=True)
                for part in chunks if part
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        return self.stats

    # ---------- 内部 ----------
    def _run_worker(self, exe_path: str, ids: list[int]) -> None:
        from playwright.sync_api import sync_playwright

        pw = browser = ctx = None
        try:
            pw = sync_playwright().start()
            browser = pw.chromium.launch(
                executable_path=exe_path, headless=self.opt.headless,
                args=["--no-first-run", "--no-default-browser-check", "--mute-audio",
                      "--disable-background-timer-throttling", "--disable-renderer-backgrounding"],
            )
            ctx = browser.new_context(viewport={"width": 1280, "height": 800},
                                      ignore_https_errors=True, user_agent=UA)
            ctx.set_default_timeout(self.opt.timeout_ms)
            for rid in ids:
                if self.should_stop():
                    break
                item = self.store.get(rid)
                if not item:
                    continue
                res = self._one(ctx, item["url"])
                self.store.mark_run(rid, res["status"], res["http"], res["detail"])
                with self._lock:
                    self.stats["done"] += 1
                    if res["status"] == "ok":
                        self.stats["ok"] += 1
                    elif res["status"] == "verify":
                        self.stats["verify"] += 1
                        self.stats["fail"] += 1
                    else:
                        self.stats["fail"] += 1
                if self.on_event:
                    self.on_event({"id": rid, "url": item["url"], **res,
                                   "done": self.stats["done"], "total": self.stats["total"]})
                if self.opt.delay:
                    time.sleep(self.opt.delay)
        finally:
            for obj in (ctx, browser):
                try:
                    obj.close() if obj else None
                except Exception:
                    pass
            try:
                pw.stop() if pw else None
            except Exception:
                pass

    def _one(self, ctx, url: str) -> dict:
        """打开一个 URL，返回状态。不含任何绕过手段，失败就是失败。"""
        last = {"status": "error", "http": 0, "detail": "", "final_url": "", "elapsed_ms": 0}
        for attempt in range(self.opt.retry + 1):
            page = None
            started = time.time()
            try:
                page = ctx.new_page()
                resp = page.goto(url, wait_until="domcontentloaded",
                                 timeout=self.opt.timeout_ms)
                if self.opt.wait_ms:
                    page.wait_for_timeout(self.opt.wait_ms)
                code = int(resp.status) if resp else 0
                final_url = page.url or url
                title = ""
                try:
                    title = (page.title() or "")[:120]
                except Exception:
                    pass
                low = title.lower()
                elapsed = int((time.time() - started) * 1000)
                if code >= 400:
                    last = {"status": "http_error", "http": code,
                            "detail": f"HTTP {code} {title}".strip(),
                            "final_url": final_url, "elapsed_ms": elapsed}
                elif any(h.lower() in low for h in VERIFY_HINTS):
                    last = {"status": "verify", "http": code,
                            "detail": f"疑似验证页：{title}",
                            "final_url": final_url, "elapsed_ms": elapsed}
                else:
                    last = {"status": "ok", "http": code, "detail": title,
                            "final_url": final_url, "elapsed_ms": elapsed}
                return last
            except Exception as exc:
                msg = f"{type(exc).__name__}: {exc}".split("\n")[0][:160]
                last = {"status": "error", "http": 0, "detail": msg, "final_url": "",
                        "elapsed_ms": int((time.time() - started) * 1000)}
                if attempt < self.opt.retry:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                return last
            finally:
                try:
                    page.close() if page else None
                except Exception:
                    pass
        return last
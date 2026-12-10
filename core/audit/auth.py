"""登录认证：HTTP Basic 与表单登录。

只做一件事 —— 把「有登录态」的 Cookie / Authorization 准备好，交给原有抓取器用。
表单登录会先 GET 登录页，收集 hidden 字段（csrf token 一类），再按字段名 POST 账号密码，
所以只靠「用户名 / 密码 / 登录地址」三项就能上大多数常规后台。
"""
from __future__ import annotations

import base64
import http.cookiejar
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from .options import CrawlOptions

_PASSWORD_TYPES = ("password",)


class _LoginForm(HTMLParser):
    """取第一个 method=post 的表单：action + 可提交字段（含 hidden）。"""

    def __init__(self) -> None:
        super().__init__()
        self.action = ""
        self.fields: list[tuple[str, str]] = []
        self._inside = False
        self._done = False

    def handle_starttag(self, tag: str, attrs) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "form" and not self._done:
            self._inside = (a.get("method") or "get").strip().lower() == "post"
            if self._inside:
                self.action = (a.get("action") or "").strip()
            return
        if self._inside and tag == "input" and a.get("name"):
            if (a.get("type") or "text").lower() in ("hidden", "text", "email", "password", "submit"):
                self.fields.append((a["name"], a.get("value", "")))

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._inside:
            self._inside = False
            self._done = True


def basic_header(user: str, password: str) -> str:
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def parse_extra(text: str) -> dict[str, str]:
    """把 "a=1;b=2" 或按行写的额外表单字段解析成字典。"""
    out: dict[str, str] = {}
    for part in re.split(r"[;\n]", text or ""):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        if key.strip():
            out[key.strip()] = value.strip()
    return out


def _opener(options: CrawlOptions, jar: http.cookiejar.CookieJar):
    handlers: list = [urllib.request.HTTPCookieProcessor(jar)]
    if options.proxy:
        handlers.append(urllib.request.ProxyHandler(
            {"http": options.proxy, "https": options.proxy}))
    if options.insecure:
        handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    return urllib.request.build_opener(*handlers)


def jar_to_cookie(jar: http.cookiejar.CookieJar) -> str:
    return "; ".join(f"{c.name}={c.value}" for c in jar)


def form_login(options: CrawlOptions) -> tuple[str, str]:
    """执行表单登录，返回 (Cookie 字符串, 错误说明)。错误为空表示拿到了 Cookie。"""
    url = (options.login_url or "").strip()
    if not url:
        return "", "未填写登录地址"
    jar = http.cookiejar.CookieJar()
    opener = _opener(options, jar)
    headers = options.merged_headers()
    headers.pop("Cookie", None)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    form = _LoginForm()
    try:
        with opener.open(urllib.request.Request(url, headers=headers),
                         timeout=options.timeout) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            form.feed(resp.read(600_000).decode(charset, "ignore"))
    except Exception as exc:
        return "", f"打开登录页失败：{type(exc).__name__}：{exc}"
    data = {k: v for k, v in form.fields}
    extra = parse_extra(options.login_extra)
    user_field = options.login_user_field or "username"
    pass_field = options.login_pass_field or "password"
    data.update(extra)
    data[user_field] = options.auth_user
    data[pass_field] = options.auth_pass
    for key in [k for k, v in form.fields if k in (user_field, pass_field)]:
        data.setdefault(key, "")
    body = urllib.parse.urlencode(data).encode()
    target = urllib.parse.urljoin(url, form.action or url)
    try:
        req = urllib.request.Request(target, data=body, headers=headers, method="POST")
        with opener.open(req, timeout=options.timeout) as resp:
            resp.read(200_000)
            status = int(resp.status)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
    except Exception as exc:
        return "", f"提交登录表单失败：{type(exc).__name__}：{exc}"
    cookie = jar_to_cookie(jar)
    if not cookie:
        return "", f"登录后没有拿到 Cookie（POST 返回 {status}），检查字段名或额外参数"
    if status >= 400:
        return cookie, f"登录 POST 返回 {status}，Cookie 已拿到但可能无效"
    return cookie, ""

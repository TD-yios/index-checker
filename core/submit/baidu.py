"""百度提交适配器：验证站点 token 与未验证站点 CK 两套协议。"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from .base import SubmitResult, Submitter, fail_all
from .http import verify_egress


class BaiduTokenSubmitter(Submitter):
    engine = "baidu_token"
    label = "百度普通收录（已验证）"
    max_batch = 2000
    endpoint = "http://data.zz.baidu.com/urls"

    def submit(self, urls: list[str]) -> list[SubmitResult]:
        if not urls:
            return []
        try:
            response = self.session.post(
                self.endpoint,
                params={"site": _site_param(self.site), "token": self.credential},
                data="\n".join(urls).encode("utf-8"),
                headers={"Content-Type": "text/plain"},
                timeout=self.timeout,
            )
        except Exception as exc:
            return fail_all(urls, f"请求失败：{type(exc).__name__}: {exc}")

        try:
            data = response.json()
        except Exception:
            return fail_all(urls, f"HTTP {response.status_code}：{response.text[:200]}",
                            http_status=response.status_code)

        if not isinstance(data, dict):
            return fail_all(urls, f"接口返回异常：{str(data)[:200]}",
                            http_status=response.status_code)
        if data.get("error"):
            return fail_all(urls, str(data.get("message") or data.get("error")),
                            http_status=response.status_code,
                            remain=_int_or_none(data.get("remain")))

        success = _int_or_none(data.get("success")) or 0
        remain = _int_or_none(data.get("remain"))
        invalid = set(_as_list(data.get("not_valid")))
        other_site = set(_as_list(data.get("not_same_site")))
        message = str(data.get("message") or data.get("msg") or "")

        # success 是“成功条数”，不是“前 N 条”。先把明确被拒绝的 URL 排除，
        # 再按接口返回的成功数量标记，避免把排在前面的非法 URL 误判为成功。
        blocked = invalid | other_site
        candidates = [url for url in urls if url not in blocked]
        success_urls = set(candidates[:max(0, min(success, len(candidates)))])

        results: list[SubmitResult] = []
        for url in urls:
            if url in invalid:
                results.append(SubmitResult(url, False, "failed", response.status_code,
                                            "URL 不合法（not_valid）", remain))
            elif url in other_site:
                results.append(SubmitResult(url, False, "failed", response.status_code,
                                            "不属于该站点（not_same_site）", remain))
            elif url in success_urls:
                results.append(SubmitResult(url, True, "success", response.status_code,
                                            message or "已接收", remain))
            else:
                results.append(SubmitResult(url, False, "failed", response.status_code,
                                            message or "百度未返回该 URL 的成功计数", remain))
        return results


class BaiduCKSubmitter(Submitter):
    engine = "baidu_ck"
    label = "百度未验证（CK 协议）"
    max_batch = 1
    endpoint = "https://ziyuan.baidu.com/linksubmit/urlsubmit"

    def validate(self) -> list[str]:
        errors = super().validate()
        cookie = normalize_cookie(self.credential)
        if cookie and "BDUSS" not in cookie.upper():
            errors.append("CK 需要包含 BDUSS（从已登录百度的浏览器复制完整 Cookie）")
        return errors

    def check_login(self) -> str:
        """只检查 CK 登录态，不重复校验代理出口。"""
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))
        try:
            response = self.session.get(
                "https://ziyuan.baidu.com/linksubmit/index",
                headers={"Cookie": normalize_cookie(self.credential)},
                timeout=self.timeout,
                allow_redirects=True,
            )
        except Exception as exc:
            raise ValueError(f"CK 登录态检测失败：{type(exc).__name__}: {exc}") from exc
        final_url = str(getattr(response, "url", "") or "")
        text = response.text or ""
        if _looks_logged_out(text, final_url):
            raise ValueError("CK 已失效或未登录，请重新复制百度账号 Cookie")
        return "CK 登录态可用"

    def test_connection(self) -> str:
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))
        ip = verify_egress(self.account, self.session)
        message = self.check_login()
        tail = f"；出口 IP {ip}" if ip else ""
        return f"{message}{tail}"

    def submit(self, urls: list[str]) -> list[SubmitResult]:
        results: list[SubmitResult] = []
        for url in urls:
            results.append(self._submit_one(url))
        return results

    def _submit_one(self, url: str) -> SubmitResult:
        try:
            response = self.session.post(
                self.endpoint,
                data={"url": url},
                headers={
                    "Cookie": normalize_cookie(self.credential),
                    "Referer": "https://ziyuan.baidu.com/linksubmit/index",
                    "Origin": "https://ziyuan.baidu.com",
                    "X-Requested-With": "XMLHttpRequest",
                },
                timeout=self.timeout,
            )
        except Exception as exc:
            return SubmitResult(url, False, "failed", 0,
                                f"请求失败：{type(exc).__name__}: {exc}")

        text = (response.text or "").strip()
        if response.status_code in (401, 403):
            return SubmitResult(url, False, "failed", response.status_code,
                                "CK 失效或被百度拒绝，请重新登录")
        if _looks_logged_out(text, str(getattr(response, "url", "") or "")):
            return SubmitResult(url, False, "failed", response.status_code,
                                "CK 已失效，需要重新登录百度账号")
        if "验证码" in text or "安全验证" in text:
            return SubmitResult(url, False, "failed", response.status_code,
                                "触发百度安全验证，请人工处理")

        try:
            data = json.loads(text) if text else response.json()
        except Exception:
            if "今日的链接提交量已达上限" in text or "提交量已达上限" in text:
                return SubmitResult(url, False, "failed", response.status_code,
                                    "今日提交量已达上限", 0)
            if response.status_code == 200 and ("成功" in text or "success" in text.lower()):
                return SubmitResult(url, True, "success", 200, "已提交")
            return SubmitResult(url, False, "failed", response.status_code,
                                f"HTTP {response.status_code}：{text[:200]}")

        if not isinstance(data, dict):
            return SubmitResult(url, False, "failed", response.status_code,
                                f"接口返回异常：{str(data)[:200]}")
        code = data.get("code", data.get("status"))
        try:
            code_int = int(code) if code is not None else None
        except (TypeError, ValueError):
            code_int = None
        remain = _int_or_none(data.get("remain"))
        message = str(data.get("msg") or data.get("message") or "")
        # 百度页面脚本里的状态码：4=当日额度用完，6=中文链接已转码后提交成功，
        # 101=验证码信息有误。额度用完必须把 remain 置 0，执行器才会停止后续 URL。
        if code_int == 4:
            return SubmitResult(url, False, "failed", response.status_code,
                                message or "今日提交量已达上限", 0)
        if code_int == 6:
            return SubmitResult(url, True, "success", response.status_code,
                                message or "已提交（中文链接已自动转码）", remain)
        if code_int == 101:
            return SubmitResult(url, False, "failed", response.status_code,
                                message or "验证码信息有误，需要人工完成安全验证", remain)
        ok = bool(data.get("success")) or code_int in (0, 200)
        if not message:
            message = {1: "链接长度超过 1024", 2: "链接有误",
                       5: "提交失败，请重试"}.get(code_int, "已提交" if ok else "提交失败")
        return SubmitResult(url, ok, "success" if ok else "failed",
                            response.status_code, message, remain)


def _site_param(site: str) -> str:
    """百度 API 的 site 参数只接受域名，不接受带协议/路径的 URL。"""
    value = (site or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "http://" + value
    return (urlsplit(value).hostname or "").strip(".").lower()


def normalize_cookie(value: str) -> str:
    """把浏览器复制来的 Cookie 规整成 requests 可用的单行字符串。"""
    cookie = (value or "").strip()
    if cookie.lower().startswith("cookie:"):
        cookie = cookie[7:].strip()
    parts = [part.strip() for part in re.split(r"[;\n\r]+", cookie) if part.strip()]
    return "; ".join(parts)


def _looks_logged_out(text: str, final_url: str = "") -> bool:
    if "passport.baidu.com" in (final_url or "").lower():
        return True
    lower = (text or "").lower()
    markers = ("请登录", "登录百度账号", "passport.baidu.com", "not login", "未登录")
    return any(marker in lower for marker in markers)


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    if value:
        return [str(value)]
    return []

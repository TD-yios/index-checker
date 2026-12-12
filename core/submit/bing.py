"""必应 Webmaster URL Submission API。"""

from __future__ import annotations

from urllib.parse import urlsplit

from .base import SubmitResult, Submitter, fail_all
from .http import verify_egress


def site_url(raw: str) -> str:
    value = (raw or "").strip().rstrip("/")
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    if not parts.hostname:
        return ""
    return f"{parts.scheme}://{parts.hostname}"


class BingSubmitter(Submitter):
    engine = "bing"
    label = "必应 URL 提交"
    max_batch = 500
    endpoint = "https://ssl.bing.com/webmaster/api.svc/json/SubmitUrlbatch"
    sites_endpoint = "https://ssl.bing.com/webmaster/api.svc/json/GetUserSites"

    def validate(self) -> list[str]:
        errors = super().validate()
        if self.site and not site_url(self.site):
            errors.append("站点 URL 无效")
        return errors

    def submit(self, urls: list[str]) -> list[SubmitResult]:
        if not urls:
            return []
        try:
            response = self.session.post(
                self.endpoint,
                params={"apikey": self.credential},
                json={"siteUrl": site_url(self.site), "urlList": urls},
                timeout=self.timeout,
            )
        except Exception as exc:
            return fail_all(urls, f"请求失败：{type(exc).__name__}: {exc}")
        if 200 <= response.status_code < 300:
            return [SubmitResult(url, True, "success", response.status_code, "已接收")
                    for url in urls]
        return fail_all(urls, f"HTTP {response.status_code}：{response.text[:200]}",
                        http_status=response.status_code)

    def test_connection(self) -> str:
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))
        ip = verify_egress(self.account, self.session)
        response = self.session.get(
            self.sites_endpoint, params={"apikey": self.credential}, timeout=self.timeout
        )
        if response.status_code >= 400:
            raise RuntimeError(f"必应 API 返回 HTTP {response.status_code}")
        return f"必应 API key 可用；出口 IP {ip}" if ip else "必应 API key 可用"

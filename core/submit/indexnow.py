"""IndexNow 提交适配器。"""

from __future__ import annotations

import secrets
from pathlib import Path
from urllib.parse import urlsplit

from .base import SubmitResult, Submitter, fail_all
from .http import verify_egress


def _host(site: str) -> str:
    value = (site or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    return (urlsplit(value).hostname or "").strip(".").lower()


def _key_url(site: str, key: str, key_location: str = "") -> str:
    if key_location:
        return key_location.strip()
    value = site.strip()
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    scheme = parts.scheme or "https"
    host = parts.hostname or value
    return f"{scheme}://{host}/{key}.txt"


class IndexNowSubmitter(Submitter):
    engine = "indexnow"
    label = "IndexNow"
    max_batch = 10000
    endpoint = "https://api.indexnow.org/indexnow"

    @property
    def key_location(self) -> str:
        return str((self.account.get("extra") or {}).get("key_location") or "").strip()

    def validate(self) -> list[str]:
        errors = super().validate()
        if not _host(self.site):
            errors.append("站点域名无效")
        if self.credential and not self.credential.replace("-", "").isalnum():
            errors.append("IndexNow key 只能包含字母、数字和短横线")
        return errors

    def _check_key(self) -> None:
        url = _key_url(self.site, self.credential, self.key_location)
        response = self.session.get(url, timeout=self.timeout)
        if response.status_code >= 400:
            raise RuntimeError(f"key 文件不可访问：HTTP {response.status_code}（{url}）")
        if self.credential not in (response.text or ""):
            raise RuntimeError(f"key 文件内容不匹配：{url}")

    def test_connection(self) -> str:
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))
        ip = verify_egress(self.account, self.session)
        self._check_key()
        tail = f"；出口 IP {ip}" if ip else ""
        return f"key 文件校验通过{tail}"

    def submit(self, urls: list[str]) -> list[SubmitResult]:
        if not urls:
            return []
        try:
            self._check_key()
        except Exception as exc:
            return fail_all(urls, str(exc))
        host = _host(self.site)
        payload = {"host": host, "key": self.credential, "urlList": urls}
        if self.key_location:
            payload["keyLocation"] = self.key_location
        try:
            response = self.session.post(self.endpoint, json=payload, timeout=self.timeout)
        except Exception as exc:
            return fail_all(urls, f"请求失败：{type(exc).__name__}: {exc}")
        if response.status_code in (200, 202):
            return [SubmitResult(url, True, "success", response.status_code, "已接收")
                    for url in urls]
        if response.status_code == 422:
            return fail_all(urls, "IndexNow 拒绝：URL 不合法或 host/key 不匹配", 422)
        if response.status_code == 403:
            return fail_all(urls, "IndexNow 拒绝：key 文件无效", 403)
        return fail_all(urls, f"HTTP {response.status_code}：{response.text[:200]}",
                        http_status=response.status_code)

ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


def new_key(length: int = 32) -> str:
    """生成符合 IndexNow 规范的 key：小写字母 + 数字，默认 32 位。"""
    if length < 8:
        raise ValueError("key 至少 8 位")
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def write_key_file(path, key: str) -> str:
    """把 key 写成可直接上传到站点根目录的 txt，返回实际写入路径。"""
    text = (key or "").strip()
    if not text:
        raise ValueError("key 不能为空")
    target = Path(path)
    if target.suffix.lower() != ".txt":
        target = target.with_suffix(".txt")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\n", encoding="utf-8", newline="\n")
    return str(target)

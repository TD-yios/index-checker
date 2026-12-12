"""提交通道适配器基类。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import requests

from .http import build_session, verify_egress


@dataclass
class SubmitResult:
    url: str
    ok: bool
    status: str = "failed"      # success / failed / skipped
    http_status: int = 0
    message: str = ""
    remain: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "ok": self.ok,
            "status": self.status,
            "http_status": self.http_status,
            "message": self.message,
            "remain": self.remain,
        }


def fail_all(urls: Iterable[str], message: str, http_status: int = 0,
             remain: int | None = None) -> list[SubmitResult]:
    return [
        SubmitResult(url=url, ok=False, status="failed", http_status=http_status,
                     message=message, remain=remain)
        for url in urls
    ]


class Submitter:
    engine = ""
    label = ""
    max_batch = 100

    def __init__(self, account: dict[str, Any], session: requests.Session | None = None,
                 timeout: int = 30):
        self.account = account
        self.timeout = timeout
        self.session = session or build_session(account, timeout=timeout)

    @property
    def site(self) -> str:
        return str(self.account.get("site") or "").strip()

    @property
    def credential(self) -> str:
        return str(self.account.get("credential") or "")

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.site:
            errors.append("站点不能为空")
        if not self.credential:
            errors.append("凭证不能为空")
        return errors

    def test_connection(self) -> str:
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))
        ip = verify_egress(self.account, self.session)
        return f"出口 IP {ip}" if ip else "直连可用"

    def submit(self, urls: list[str]) -> list[SubmitResult]:
        raise NotImplementedError

    @staticmethod
    def chunks(urls: list[str], size: int) -> Iterable[list[str]]:
        size = max(1, size)
        for i in range(0, len(urls), size):
            yield urls[i:i + size]

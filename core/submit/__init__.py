"""URL 提交：百度 token / 百度 CK / 必应 / IndexNow。"""

from __future__ import annotations

from typing import Any

from .baidu import BaiduCKSubmitter, BaiduTokenSubmitter
from .base import SubmitResult, Submitter
from .bing import BingSubmitter
from .indexnow import IndexNowSubmitter
from .store import SubmitStore

ENGINE_LABELS = {
    "baidu_token": "百度普通收录（已验证）",
    "baidu_ck": "百度未验证（CK 协议）",
    "bing": "必应 URL 提交",
    "indexnow": "IndexNow",
}
ENGINE_ORDER = ["baidu_token", "baidu_ck", "bing", "indexnow"]


def engine_label(key: str) -> str:
    return ENGINE_LABELS.get(key, key)


def build_submitter(account: dict[str, Any], session=None) -> Submitter:
    engine = str(account.get("engine") or "")
    cls = {
        "baidu_token": BaiduTokenSubmitter,
        "baidu_ck": BaiduCKSubmitter,
        "bing": BingSubmitter,
        "indexnow": IndexNowSubmitter,
    }.get(engine)
    if cls is None:
        raise ValueError(f"不支持的提交渠道：{engine}")
    return cls(account, session=session)


__all__ = [
    "BaiduCKSubmitter", "BaiduTokenSubmitter", "BingSubmitter", "IndexNowSubmitter",
    "SubmitResult", "SubmitStore", "Submitter", "build_submitter", "engine_label",
    "ENGINE_LABELS", "ENGINE_ORDER",
]

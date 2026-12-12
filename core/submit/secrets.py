"""提交凭证的本地加密。

Windows 下使用 DPAPI（当前用户绑定），数据库里只存密文；
非 Windows 环境退化为 base64，仅用于测试和开发，不作为生产安全边界。
"""

from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

_PREFIX_DPAPI = "dpapi:"
_PREFIX_B64 = "b64:"


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi_protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _keep = _blob(data)
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
    )
    if not ok:
        raise OSError("DPAPI 加密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _keep = _blob(data)
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
    )
    if not ok:
        raise OSError("DPAPI 解密失败（可能换了 Windows 用户）")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect(text: str) -> str:
    raw = (text or "").encode("utf-8")
    if not raw:
        return ""
    if os.name == "nt":
        return _PREFIX_DPAPI + base64.b64encode(_dpapi_protect(raw)).decode("ascii")
    return _PREFIX_B64 + base64.b64encode(raw).decode("ascii")


def unprotect(token: str) -> str:
    value = (token or "").strip()
    if not value:
        return ""
    if value.startswith(_PREFIX_DPAPI):
        try:
            return _dpapi_unprotect(base64.b64decode(value[len(_PREFIX_DPAPI):])).decode("utf-8")
        except Exception as exc:
            raise ValueError(f"凭证解密失败：{exc}") from exc
    if value.startswith(_PREFIX_B64):
        return base64.b64decode(value[len(_PREFIX_B64):]).decode("utf-8")
    # 兼容早期直接存明文的数据
    return value


def mask(text: str, keep: int = 4) -> str:
    value = text or ""
    if len(value) <= keep * 2:
        return "•" * len(value)
    return value[:keep] + "…" + value[-keep:]

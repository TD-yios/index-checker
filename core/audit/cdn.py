"""CDN 识别 —— 只看响应头，不接第三方 API。

SF 的 CDN 判定同样来自响应头特征，这里按各家公开文档里稳定出现的头名 / 头值匹配，
越具体的头越先判，认不出就留空，绝不猜。
"""
from __future__ import annotations


def _v(headers: dict[str, str], name: str) -> str:
    return (headers.get(name) or "").lower()


def detect(headers: dict[str, str]) -> str:
    """headers 必须是全小写键的字典。返回 CDN 名称，识别不出返回空串。"""
    h = headers
    server = _v(h, "server")
    via = " ".join((_v(h, "via"), _v(h, "x-cache"), _v(h, "x-served-by"),
                    _v(h, "x-cache-status"), _v(h, "x-proxy-cache")))
    if "cf-ray" in h or "cf-cache-status" in h:
        return "Cloudflare"
    if "x-amz-cf-id" in h or "x-amz-cf-pop" in h or "cloudfront" in server or "cloudfront" in via:
        return "Amazon CloudFront"
    if any(k.startswith("x-akamai") for k in h) or "akamaighost" in server:
        return "Akamai"
    if "x-fastly-request-id" in h or "x-timer" in h or "fastly" in via or "fastly" in server:
        return "Fastly"
    if any(k.startswith("x-qiniu") for k in h) or "qiniu" in server:
        return "七牛云"
    if any(k.startswith("x-upyun") for k in h) or "upyun" in server:
        return "又拍云"
    if "ali-swift-global-savetime" in h or "aliyun" in via or "kunlun" in via or "alicdn" in via:
        return "阿里云 CDN"
    if "x-nws-log-uuid" in h or "nws" in server or "tencent" in server:
        return "腾讯云 CDN"
    if "yunjiasu" in server or "bcs" in server:
        return "百度云加速"
    if "x-vercel-id" in h or "vercel" in server:
        return "Vercel"
    if "x-nf-request-id" in h or "netlify" in server:
        return "Netlify"
    if "cdn-requestid" in h or "bunnycdn" in server:
        return "Bunny CDN"
    if "x-sucuri-id" in h:
        return "Sucuri"
    if "x-iinfo" in h or "incapsula" in server:
        return "Imperva"
    if "huawei" in server or "hwclouds" in server:
        return "华为云 CDN"
    if "google frontend" in server or "x-goog-generation" in h:
        return "Google Cloud"
    return ""

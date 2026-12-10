"""结构化数据：用 extruct 解析 JSON-LD / Microdata / RDFa，再按 schema.org 必填项检查。

对应 Screaming Frog 打包的 jena / titanium / semargl（RDF 与 JSON-LD）一套，
这里用 extruct（底层 rdflib、lxml）解析，必填项规则按 Google 常见富媒体类型列。
"""

from __future__ import annotations

from typing import Any

REQUIRED: dict[str, list[str]] = {
    "Article": ["headline", "author", "datePublished"],
    "NewsArticle": ["headline", "author", "datePublished"],
    "BlogPosting": ["headline", "author", "datePublished"],
    "Product": ["name", "offers"],
    "Offer": ["price", "priceCurrency"],
    "BreadcrumbList": ["itemListElement"],
    "Organization": ["name", "url"],
    "LocalBusiness": ["name", "address"],
    "WebSite": ["url", "name"],
    "FAQPage": ["mainEntity"],
    "Event": ["name", "startDate", "location"],
    "Recipe": ["name", "recipeIngredient", "recipeInstructions"],
    "VideoObject": ["name", "description", "thumbnailUrl", "uploadDate"],
    "Person": ["name"],
}


def _types(item: Any) -> list[str]:
    if not isinstance(item, dict):
        return []
    raw = item.get("@type") or item.get("type") or ""
    if isinstance(raw, str):
        return [raw.split("/")[-1]]
    if isinstance(raw, list):
        return [str(t).split("/")[-1] for t in raw]
    return []


def _walk(items: list[Any], out_types: list[str], out_errors: list[str]) -> None:
    for item in items:
        if not isinstance(item, dict):
            continue
        for name in _types(item):
            if name not in out_types:
                out_types.append(name)
            required = REQUIRED.get(name)
            if not required:
                continue
            missing = [key for key in required if not item.get(key)]
            if missing:
                out_errors.append(f"{name} 缺少 {'、'.join(missing)}")
        for value in item.values():
            if isinstance(value, list) and any(isinstance(v, dict) for v in value):
                _walk([v for v in value if isinstance(v, dict)], out_types, out_errors)
            elif isinstance(value, dict):
                _walk([value], out_types, out_errors)


def analyze(html: str, url: str) -> dict[str, Any]:
    """返回 {types: [...], errors: [...]}；解析失败当作没有结构化数据。"""
    result: dict[str, Any] = {"types": [], "errors": []}
    if not html.strip():
        return result
    try:
        import extruct

        data = extruct.extract(html, base_url=url,
                               syntaxes=["json-ld", "microdata", "rdfa"],
                               uniform=True)
    except Exception:
        return result
    for syntax in ("json-ld", "microdata", "rdfa"):
        _walk(list(data.get(syntax) or []), result["types"], result["errors"])
    return result

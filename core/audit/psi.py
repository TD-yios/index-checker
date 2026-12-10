"""PageSpeed Insights：按 SF 的口径调 PSI v5 的 runPagespeed。

反编译依据（tools/sf_src/out4/PSI_client.java、SpiderPageSpeedConfig.java）：
- GET https://www.googleapis.com/pagespeedonline/v5/runPagespeed
- 参数 url、key、strategy(mobile/desktop)、category：PERFORMANCE 恒定；
  需要可访问性分数才加 ACCESSIBILITY；要 SEO 分数才加 SEO + BEST_PRACTICES
- 超时 120 秒；先看 HTTP 状态，再看 JSON 里的 error.code / error.message
- 只测内部、状态 200 的 HTML 页面；串行限速，抓取完成后再跑
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
UA = "Mozilla/5.0 (compatible; IndexChecker/1.0)"

CATEGORIES = {
    "performance": "PERFORMANCE",
    "accessibility": "ACCESSIBILITY",
    "seo": "SEO",
    "best_practices": "BEST_PRACTICES",
}


def build_query(url: str, key: str = "", strategy: str = "mobile",
                with_a11y: bool = False) -> str:
    """拼请求串。PERFORMANCE 必带；SEO 分数默认要，所以带上 SEO + BEST_PRACTICES。"""
    pairs: list[tuple[str, str]] = [("url", url)]
    if key:
        pairs.append(("key", key))
    pairs.append(("strategy", "desktop" if strategy == "desktop" else "mobile"))
    cats = [CATEGORIES["performance"]]
    if with_a11y:
        cats.append(CATEGORIES["accessibility"])
    cats += [CATEGORIES["seo"], CATEGORIES["best_practices"]]
    for c in cats:
        pairs.append(("category", c))
    return ENDPOINT + "?" + urllib.parse.urlencode(pairs, doseq=True)


def _score(cats: dict, name: str):
    node = cats.get(name) or {}
    v = node.get("score")
    return None if v is None else int(round(float(v) * 100))


def _num(audits: dict, key: str):
    node = audits.get(key) or {}
    v = node.get("numericValue")
    return None if v is None else round(float(v), 3)


def _pct(metrics: dict, key: str):
    node = metrics.get(key) or {}
    v = node.get("percentile")
    return None if v is None else round(float(v), 3)


def parse(payload: dict) -> dict:
    """把 PSI 响应摊平成一行：Lab（Lighthouse）分数 + 核心指标，Field（CrUX）分位数。"""
    lh = payload.get("lighthouseResult") or {}
    cats = lh.get("categories") or {}
    audits = lh.get("audits") or {}
    field = (payload.get("loadingExperience") or {}).get("metrics") or {}
    origin = (payload.get("originLoadingExperience") or {}).get("metrics") or {}
    cls_lab = _num(audits, "cumulative-layout-shift")
    crux_cls = _pct(field, "CUMULATIVE_LAYOUT_SHIFT_SCORE")
    return {
        "performance": _score(cats, "performance"),
        "accessibility": _score(cats, "accessibility"),
        "seo": _score(cats, "seo"),
        "best_practices": _score(cats, "best-practices"),
        "fcp_ms": _num(audits, "first-contentful-paint"),
        "lcp_ms": _num(audits, "largest-contentful-paint"),
        "cls": cls_lab,
        "tbt_ms": _num(audits, "total-blocking-time"),
        "si_ms": _num(audits, "speed-index"),
        "tti_ms": _num(audits, "interactive"),
        "ttfb_ms": _num(audits, "server-response-time"),
        "field_lcp_ms": _pct(field, "LARGEST_CONTENTFUL_PAINT_MS"),
        "field_cls": None if crux_cls is None else round(crux_cls / 100, 3),
        "field_inp_ms": _pct(field, "INTERACTION_TO_NEXT_PAINT"),
        "field_fid_ms": _pct(field, "FIRST_INPUT_DELAY_MS"),
        "field_ttfb_ms": _pct(field, "EXPERIMENTAL_TIME_TO_FIRST_BYTE"),
        "origin_lcp_ms": _pct(origin, "LARGEST_CONTENTFUL_PAINT_MS"),
        "origin_cls": (lambda v: None if v is None else round(v / 100, 3))(
            _pct(origin, "CUMULATIVE_LAYOUT_SHIFT_SCORE")),
        "error": "",
    }


def _opener(proxy: str = ""):
    """googleapis.com 在境内通常要代理；显式传 proxy 时优先用它。"""
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)
    return urllib.request.build_opener()


def measure(url: str, key: str = "", strategy: str = "mobile",
            with_a11y: bool = False, timeout: int = 120,
            endpoint: str | None = None, proxy: str = "") -> dict:
    """测一个 URL。返回 parse() 的结果；失败时只填 error。"""
    qs = build_query(url, key, strategy, with_a11y)
    if endpoint:
        qs = qs.replace(ENDPOINT, endpoint, 1)
    req = urllib.request.Request(qs, headers={"User-Agent": UA})
    opener = _opener(proxy)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        msg = ""
        try:
            err = json.loads(body).get("error") or {}
            msg = f"{err.get('code', exc.code)} {err.get('message', '')}".strip()
        except Exception:
            msg = f"HTTP {exc.code}"
        return {"error": msg or f"HTTP {exc.code}"}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    try:
        payload = json.loads(raw)
    except Exception:
        return {"error": "响应不是 JSON"}
    err = payload.get("error") or {}
    if err:
        return {"error": f"{err.get('code', '')} {err.get('message', '')}".strip()}
    return parse(payload)


def run_proxy(store, run_id: int) -> str:
    """取这次抓取时用的代理（PSI 走同一个出口）。"""
    row = store.conn.execute("SELECT options_json FROM audit_runs WHERE id=?",
                             (int(run_id),)).fetchone()
    if not row:
        return ""
    try:
        return str((json.loads(row["options_json"] or "{}") or {}).get("proxy", "") or "")
    except Exception:
        return ""


def targets(store, run_id: int, limit: int) -> list[str]:
    rows = store.conn.execute(
        "SELECT url FROM audit_pages WHERE run_id=? AND status=200 "
        "AND (content_type LIKE '%html%' OR content_type='') "
        "ORDER BY depth, url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()
    return [str(r["url"]) for r in rows]


def run(store, run_id: int, urls: list[str], key: str = "", strategy: str = "mobile",
        with_a11y: bool = False, interval: float = 0.5,
        on_event=None, should_stop=None, endpoint: str | None = None,
        proxy: str = "") -> dict:
    """串行测速并入库。每测完一页发一次事件，页面失败也继续。"""
    store.clear_psi(int(run_id), strategy)
    ok = 0
    failed = 0
    for i, url in enumerate(urls, 1):
        if should_stop and should_stop():
            break
        res = measure(url, key, strategy, with_a11y, endpoint=endpoint, proxy=proxy)
        if res.get("error"):
            failed += 1
        else:
            ok += 1
        store.add_psi(int(run_id), url, strategy, res)
        if on_event:
            on_event({"type": "psi", "done": i, "total": len(urls), "url": url,
                      "error": res.get("error", "")})
        if i < len(urls):
            time.sleep(max(0.0, float(interval)))
    return {"done": ok + failed, "ok": ok, "failed": failed, "total": len(urls)}


def build(store, run_id: int) -> dict:
    rows = store.conn.execute(
        "SELECT * FROM audit_psi WHERE run_id=? ORDER BY "
        "CASE WHEN performance IS NULL THEN 1 ELSE 0 END, performance ASC, url",
        (int(run_id),),
    ).fetchall()
    out = [dict(r) for r in rows]
    scored = [r for r in out if r.get("performance") is not None]
    return {
        "rows": out,
        "total": len(out),
        "measured": len(scored),
        "failed": sum(1 for r in out if r.get("error")),
        "avg": round(sum(r["performance"] for r in scored) / len(scored), 1) if scored else None,
        "bad": sum(1 for r in scored if r["performance"] < 50),
        "ok": sum(1 for r in scored if r["performance"] >= 90),
    }

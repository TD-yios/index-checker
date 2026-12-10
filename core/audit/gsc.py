"""Search Console URL Inspection：按 SF 的反编译实现逐条复刻。

反编译依据（tools/sf_src/out5/，CFR 产物）：
- 官方 SDK google-api-services-searchconsole:v1；rootUrl `.../v1/urlInspection/`，method `index:inspect`
- 请求体只有 inspectionUrl + siteUrl（URLInspectionRequest）
- siteUrl 就近匹配：sc-domain 属性比 host（去 www），URL 前缀属性按 `/` 切段取匹配最长
- 一次一个 URL（硬校验 "urls must be a list with a single item"），并发 1
- 失败重试 10 次、间隔 100ms；连接 60s / 读 120s
- 每属性每天 2000 次配额，超额短路写 "Request skipped, quota exceeded"，不再发请求
- 20 列全部由 inspectionResult 派生，原始响应整段存 BLOB（这里存 TEXT）
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from datetime import datetime, timezone

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
ROOT = "https://searchconsole.googleapis.com/"
INSPECTION_ROOT = "https://searchconsole.googleapis.com/v1/urlInspection/"
APP_NAME = "IndexChecker"
RETRY_MAX = 10
RETRY_WAIT = 0.1
DAILY_CAP = 2000
SA_ROW_LIMIT = 25000
SA_SEARCH_TYPES = {"": "全部", "web": "网页", "image": "图片", "video": "视频",
                   "news": "新闻", "discover": "Discover"}
SA_DEVICES = {"": "全部", "DESKTOP": "桌面", "MOBILE": "移动", "TABLET": "平板"}
SA_OPERATORS = {"": "包含", "notContains": "不包含", "equals": "等于"}
CONNECT_TIMEOUT = 60
READ_TIMEOUT = 120

QUOTA_MESSAGE = ("You have reached the 2k queries per day quota limit for the URL Inspection API "
                 "for this property. No more requests will be made.")
QUOTA_SHORTCIRCUIT = "Request skipped, quota exceeded"

CRAWLED_AS = {
    "DESKTOP": "Desktop user agent",
    "MOBILE": "Mobile user agent",
}
ROBOTS_TXT = {
    "ALLOWED": "Yes",
    "DISALLOWED": "No",
}
INDEXING = {
    "INDEXING_ALLOWED": "Yes",
    "BLOCKED_BY_META_TAG": "No: 'noindex' detected in 'robots' meta tag",
    "BLOCKED_BY_HTTP_HEADER": "No: 'noindex' detected in 'X-Robots-Tag' http header",
    "BLOCKED_BY_ROBOTS_TXT": "No: 'noindex' not detected in robots.txt",
}
PAGE_FETCH = {
    "SUCCESSFUL": "Successful",
    "SOFT_404": "Soft 404",
    "BLOCKED_ROBOTS_TXT": "Blocked by robots.txt",
    "NOT_FOUND": "Not found (404)",
    "ACCESS_DENIED": "Blocked due to unauthorized request (401)",
    "SERVER_ERROR": "Server error (5xx)",
    "REDIRECT_ERROR": "Redirection error",
    "ACCESS_FORBIDDEN": "Blocked due to access forbidden (403)",
    "BLOCKED_4XX": "Blocked due to other 4xx issue (not 403, 404)",
    "INTERNAL_CRAWL_ERROR": "Internal error",
    "INVALID_URL": "Invalid URL",
}
VERDICT = {
    "PASS": "Valid",
    "PARTIAL": "Valid with warnings",
    "FAIL": "Invalid",
}
MOBILE_VERDICT = {
    "MOBILE_FRIENDLY": "Page is mobile friendly",
    "NOT_MOBILE_FRIENDLY": "Page is not mobile friendly",
}
MOBILE_ISSUE = {
    "USES_INCOMPATIBLE_PLUGINS": "Uses incompatible plugins",
    "VIEWPORT_NOT_SET": "Viewport not set",
    "VIEWPORT_NOT_SET_TO_DEVICE_WIDTH": "Viewport not set to device-width",
    "CONTENT_WIDER_THAN_SCREEN": "Content wider than screen",
    "TEXT_TOO_SMALL_TO_READ": "Text too small to read",
    "CLICKABLE_ELEMENTS_TOO_CLOSE_TOGETHER": "Clickable elements too close together",
}


# ---------------------------------------------------------------- 凭据与客户端

def app_dir() -> str:
    """凭据目录，对齐 SF 的 /google_secrets + 账号 token 文件。"""
    base = os.path.join(os.path.expanduser("~"), ".index-checker", "google")
    return base


def secrets_path() -> str:
    return os.path.join(app_dir(), "search_console_client_secrets.json")


def token_path() -> str:
    return os.path.join(app_dir(), "token_user.json")


def import_secrets(src: str) -> str:
    """把用户下载的 OAuth 客户端 JSON 放到约定位置。"""
    os.makedirs(app_dir(), exist_ok=True)
    dst = secrets_path()
    with open(src, "rb") as fh:
        data = fh.read()
    json.loads(data.decode("utf-8"))  # 先验一下格式
    with open(dst, "wb") as fh:
        fh.write(data)
    return dst


def save_credentials(creds) -> str:
    os.makedirs(app_dir(), exist_ok=True)
    info = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes or SCOPES),
        "expiry": creds.expiry.isoformat() if getattr(creds, "expiry", None) else "",
    }
    path = token_path()
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=2)
    return path


def load_credentials():
    """读 token 文件。有效性判定照抄 SF：refresh_token 在、或过期时间 > 60 秒后。"""
    from google.oauth2.credentials import Credentials

    path = token_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            info = json.load(fh)
    except Exception:
        return None
    if not (info.get("refresh_token") or info.get("token")):
        return None
    expiry = None
    if info.get("expiry"):
        try:
            expiry = datetime.fromisoformat(str(info["expiry"]).replace("Z", "+00:00"))
        except Exception:
            expiry = None
    if info.get("refresh_token") is None:
        if expiry is None:
            return None
        if (expiry - datetime.now(timezone.utc)).total_seconds() <= 60:
            return None
    return Credentials(
        token=info.get("token"),
        refresh_token=info.get("refresh_token"),
        token_uri=info.get("token_uri") or "https://oauth2.googleapis.com/token",
        client_id=info.get("client_id"),
        client_secret=info.get("client_secret"),
        scopes=info.get("scopes") or SCOPES,
        expiry=expiry.replace(tzinfo=None) if expiry else None,
    )


def authorize(secrets_file: str = "", on_url=None):
    """走 SF 同款流程：AuthorizationCodeInstalledApp + LocalServerReceiver(随机端口)。"""
    from google_auth_oauthlib.flow import InstalledAppFlow

    sf = secrets_file or secrets_path()
    if not os.path.exists(sf):
        raise FileNotFoundError(
            "缺少 OAuth 客户端文件：%s\n请到 Google Cloud 建桌面应用并下载 client_secrets.json 后导入。" % sf)
    flow = InstalledAppFlow.from_client_secrets_file(sf, SCOPES)
    # port=0 对应 LocalServerReceiver 的随机端口
    creds = flow.run_local_server(port=0, open_browser=True,
                                  authorization_prompt_message="")
    save_credentials(creds)
    return creds


def _http(creds, timeout: int = READ_TIMEOUT):
    import httplib2
    from google_auth_httplib2 import AuthorizedHttp

    return AuthorizedHttp(creds, http=httplib2.Http(timeout=timeout))


def build_service(creds, endpoint: str = "", timeout: int = READ_TIMEOUT):
    """对应 SF 的 new SearchConsole.Builder(...).setApplicationName(...).build()。"""
    from googleapiclient.discovery import build

    kwargs = {}
    if endpoint:
        kwargs["client_options"] = {"api_endpoint": endpoint}
    # SDK 不允许 http 与 credentials 同时给：授权后的 http 已带凭据
    return build("searchconsole", "v1", http=_http(creds, timeout),
                 cache_discovery=False, **kwargs)


def list_sites(service) -> list[str]:
    """sites().list，过滤 siteUnverifiedUser（SF 同款过滤）。"""
    resp = service.sites().list().execute()
    out = []
    for entry in resp.get("siteEntry") or []:
        if str(entry.get("permissionLevel") or "") == "siteUnverifiedUser":
            continue
        url = str(entry.get("siteUrl") or "")
        if url:
            out.append(url)
    return out


# ---------------------------------------------------------------- siteUrl 匹配

def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return ""


def _segments(url: str) -> list[str]:
    try:
        path = urllib.parse.urlsplit(url).path or "/"
    except Exception:
        path = "/"
    return [p for p in path.split("/") if p]


def _site_key(site: str) -> str:
    if site.startswith("sc-domain:"):
        host = site[len("sc-domain:"):].strip().lower()
        return host[4:] if host.startswith("www.") else host
    host = _host(site)
    return host[4:] if host.startswith("www.") else host


def match_property(url: str, sites: list[str], default: str = "") -> str:
    """SF 的 id1595569444(id, sites)：返回路径匹配最长的那条属性，都不中退回默认。"""
    if not sites:
        return default
    url_host = _site_key_maybe(url)
    best, best_n = "", 0
    for site in sites:
        if not site.startswith("sc-domain:") and _site_key(site) != url_host:
            continue
        if site.startswith("sc-domain:"):
            n = 1 if _site_key(site) == url_host else 0
            need = 1
        else:
            seg = _segments(site)
            u = _segments(url)
            n = 0
            while n < len(seg) and n < len(u) and seg[n] == u[n]:
                n += 1
            need = len(seg)
        if n < need or n <= best_n:
            continue
        best, best_n = site, n
    return best or default


def _site_key_maybe(url: str) -> str:
    host = _host(url)
    return host[4:] if host.startswith("www.") else host


# ---------------------------------------------------------------- 结果解析

def _txt(node, key: str) -> str:
    v = (node or {}).get(key)
    return "" if v is None else str(v)


def _days_since(stamp: str):
    if not stamp:
        return None
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except Exception:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - t).total_seconds() // 86400))


def _rich_types(rich: dict):
    """detectedItems[].richResultType 去重；错误/警告按 items[].issues[].severity 计数。"""
    types, errs, warns = [], [], []
    for item in rich.get("detectedItems") or []:
        name = str(item.get("richResultType") or "")
        if name and name not in types:
            types.append(name)
        n_err = n_warn = 0
        for sub in item.get("items") or []:
            for issue in sub.get("issues") or []:
                sev = str(issue.get("severity") or "").upper()
                if sev == "ERROR":
                    n_err += 1
                elif sev == "WARNING":
                    n_warn += 1
        if n_err and name and name not in errs:
            errs.append(name)
        if n_warn and name and name not in warns:
            warns.append(name)
    return types, errs, warns


def parse(payload: dict) -> dict:
    """把 index:inspect 的响应摊平成 SF 的 20 列。"""
    res = (payload or {}).get("inspectionResult") or {}
    idx = res.get("indexStatusResult") or {}
    rich = res.get("richResultsResult") or {}
    amp = res.get("ampResult") or {}
    mob = res.get("mobileUsabilityResult") or {}

    verdict = str(idx.get("verdict") or "").upper()
    mob_verdict = str(mob.get("verdict") or "").upper()
    amp_verdict = str(amp.get("verdict") or "").upper()
    rich_verdict = str(rich.get("verdict") or "").upper()

    if verdict == "PASS":
        clean = (mob_verdict != "NOT_MOBILE_FRIENDLY"
                 and amp_verdict != "FAIL" and rich_verdict != "FAIL")
        summary = "URL is on Google" if clean else "URL is on Google, but has issues"
    else:
        summary = "URL is not on Google"

    types, errs, warns = _rich_types(rich)
    mob_issues = []
    for issue in mob.get("issues") or []:
        key = str(issue.get("issueType") or "").upper()
        mob_issues.append(MOBILE_ISSUE.get(key, str(issue.get("message") or key)))
    amp_issues = [str(i.get("issueMessage") or "") for i in (amp.get("issues") or [])]

    return {
        "summary": summary,
        "coverage_state": _txt(idx, "coverageState"),
        "last_crawl": _txt(idx, "lastCrawlTime"),
        "days_since": _days_since(_txt(idx, "lastCrawlTime")),
        "crawled_as": CRAWLED_AS.get(str(idx.get("crawledAs") or "").upper(),
                                     "Unknown user agent"),
        "crawl_allowed": ROBOTS_TXT.get(str(idx.get("robotsTxtState") or "").upper(), "N/A"),
        "indexing_allowed": INDEXING.get(str(idx.get("indexingState") or "").upper(), "N/A"),
        "page_fetch": PAGE_FETCH.get(str(idx.get("pageFetchState") or "").upper(), "Unknown"),
        "user_canonical": _txt(idx, "userCanonical"),
        "google_canonical": _txt(idx, "googleCanonical"),
        "mobile_verdict": MOBILE_VERDICT.get(mob_verdict, "N/A"),
        "mobile_issues": ", ".join(mob_issues),
        "amp_verdict": VERDICT.get(amp_verdict, "N/A"),
        "amp_issues": ", ".join([i for i in amp_issues if i]),
        "rich_verdict": VERDICT.get(rich_verdict, "N/A"),
        "rich_types": ", ".join(types),
        "rich_errors": ", ".join(errs),
        "rich_warnings": ", ".join(warns),
    }


def empty_row() -> dict:
    return {
        "status": "", "error": "",
        "summary": "", "coverage_state": "", "last_crawl": "", "days_since": None,
        "crawled_as": "", "crawl_allowed": "", "indexing_allowed": "", "page_fetch": "",
        "user_canonical": "", "google_canonical": "", "mobile_verdict": "",
        "mobile_issues": "", "amp_verdict": "", "amp_issues": "",
        "rich_verdict": "", "rich_types": "", "rich_errors": "", "rich_warnings": "",
    }


# ---------------------------------------------------------------- 单次请求

def _is_quota_error(exc) -> bool:
    text = str(exc).lower()
    if "quota" in text or "rate limit" in text:
        return True
    status = getattr(getattr(exc, "resp", None), "status", None)
    try:
        code = int(status)
    except Exception:
        code = 0
    return code == 429


def inspect_once(service, url: str, site_url: str) -> dict:
    """一次 index:inspect。请求体只有两个字段，与 SF 一致。"""
    body = {"inspectionUrl": url, "siteUrl": site_url}
    return service.urlInspection().index().inspect(body=body).execute()


def inspect(service, url: str, site_url: str, retries: int = RETRY_MAX,
            wait: float = RETRY_WAIT):
    """返回 (payload, error, quota_hit)。重试次数与间隔照抄 SF。"""
    last = ""
    for attempt in range(max(1, int(retries))):
        try:
            return inspect_once(service, url, site_url), "", False
        except Exception as exc:  # noqa: BLE001
            last = "%s: %s" % (type(exc).__name__, exc)
            if _is_quota_error(exc):
                return None, last, True
            if attempt + 1 < retries:
                time.sleep(max(0.0, float(wait)))
    return None, last, False


def row_from_payload(url: str, site_url: str, payload: dict) -> dict:
    """把响应变成一行；缺节点按 SF 的文案落错误。"""
    row = empty_row()
    res = (payload or {}).get("inspectionResult")
    if not res:
        row["status"] = "失败"
        row["error"] = "URL Inspection Response not found in JSON: %s" % url
    elif not res.get("indexStatusResult"):
        row["status"] = "失败"
        row["error"] = "Inspection Result not found in response: %s" % url
    else:
        row["status"] = "成功"
        row.update(parse(payload))
    row["raw_json"] = json.dumps(payload, ensure_ascii=False)
    return row


# ---------------------------------------------------------------- Search Analytics

def build_sa_query(start: str, end: str, start_row: int = 0, row_limit: int = SA_ROW_LIMIT,
                   search_type: str = "", device: str = "", country: str = "",
                   query: str = "", query_operator: str = "") -> dict:
    """按 SF 的 SearchAnalyticsQueryRequest 构造请求体。

    反编译依据（GSC_searchanalytics_query.java）：dimensions 固定 ["page"]，
    rowLimit 25000，startRow 翻页；searchType 不是「全部」才带；
    device / country / query 三类过滤塞进同一个 dimensionFilterGroups[0].filters。
    """
    body: dict = {
        "dimensions": ["page"],
        "startDate": start,
        "endDate": end,
        "startRow": int(start_row),
        "rowLimit": int(row_limit),
    }
    if search_type:
        body["searchType"] = search_type
    filters = []
    if device:
        filters.append({"dimension": "device", "expression": device})
    if country:
        filters.append({"dimension": "country", "expression": country})
    if query:
        item = {"dimension": "query", "expression": query}
        if query_operator:
            item["operator"] = query_operator
        filters.append(item)
    if filters:
        body["dimensionFilterGroups"] = [{"filters": filters}]
    return body


def parse_sa_rows(rows) -> dict:
    """GSC 每行 keys[0] 是页面，指标是 clicks / impressions / ctr / position。"""
    out = {}
    for row in rows or []:
        keys = row.get("keys") or []
        if not keys:
            continue
        out[str(keys[0])] = {
            "clicks": float(row.get("clicks") or 0),
            "impressions": float(row.get("impressions") or 0),
            "ctr": float(row.get("ctr") or 0),
            "position": float(row.get("position") or 0),
        }
    return out


def search_analytics(service, site_url: str, start: str, end: str,
                     search_type: str = "", device: str = "", country: str = "",
                     query: str = "", query_operator: str = "",
                     row_limit: int = SA_ROW_LIMIT, on_page=None,
                     should_stop=None) -> dict:
    """分页把整份报告拉完。SF 最后一页用 min(25000, total - fetched) 收口。"""
    collected: dict = {}
    start_row = 0
    fetched = 0
    while True:
        if should_stop is not None and should_stop():
            break
        limit = int(row_limit)
        body = build_sa_query(start, end, start_row, limit, search_type, device,
                              country, query, query_operator)
        resp = service.searchanalytics().query(siteUrl=site_url, body=body).execute()
        rows = resp.get("rows") or []
        chunk = parse_sa_rows(rows)
        collected.update(chunk)
        fetched += len(rows)
        if on_page:
            on_page({"type": "gsc_sa", "rows": len(chunk), "fetched": fetched,
                     "url": site_url})
        if len(rows) < limit:
            break
        start_row += len(rows)
    return collected


def sa_targets(store, run_id: int, limit: int = 0) -> list[str]:
    sql = ("SELECT url FROM audit_pages WHERE run_id=? AND status=200 "
           "AND (content_type LIKE '%html%' OR content_type='') ORDER BY depth, url")
    args: list = [int(run_id)]
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [str(r["url"]) for r in store.conn.execute(sql, args).fetchall()]


def run_sa(store, service, run_id: int, site_url: str, start: str, end: str,
           search_type: str = "", device: str = "", country: str = "",
           query: str = "", query_operator: str = "", on_page=None,
           row_limit: int = SA_ROW_LIMIT, should_stop=None) -> dict:
    """拉一次 Search Analytics 并入库；页面按 URL 对齐抓取结果。"""
    store.clear_gsc_sa(int(run_id))
    data = search_analytics(service, site_url, start, end, search_type, device,
                            country, query, query_operator, row_limit=row_limit,
                            on_page=on_page, should_stop=should_stop)
    for url, m in data.items():
        store.add_gsc_sa(int(run_id), url, site_url, m, start, end)
    return {"rows": len(data), "clicks": round(sum(m["clicks"] for m in data.values()), 1),
            "impressions": round(sum(m["impressions"] for m in data.values()), 1)}


def build_sa(store, run_id: int) -> dict:
    rows = store.conn.execute(
        "SELECT s.* , p.title, p.status AS http_status FROM audit_gsc_sa s "
        "LEFT JOIN audit_pages p ON p.run_id=s.run_id AND p.url=s.url "
        "WHERE s.run_id=? ORDER BY s.clicks DESC, s.impressions DESC, s.url",
        (int(run_id),),
    ).fetchall()
    out = [dict(r) for r in rows]
    imps = sum(r["impressions"] or 0 for r in out)
    clicks = sum(r["clicks"] or 0 for r in out)
    pages = store.conn.execute(
        "SELECT COUNT(*) FROM audit_pages WHERE run_id=? AND status=200 "
        "AND (content_type LIKE '%html%' OR content_type='')", (int(run_id),)
    ).fetchone()[0]
    return {
        "rows": out,
        "total": len(out),
        "clicks": round(clicks, 1),
        "impressions": round(imps, 1),
        "ctr": round(clicks / imps * 100, 2) if imps else 0.0,
        "avg_pos": round(sum(r["position"] or 0 for r in out) / len(out), 1) if out else 0.0,
        "with_clicks": sum(1 for r in out if (r["clicks"] or 0) > 0),
        "pages": int(pages or 0),
        "no_data": max(0, int(pages or 0) - len(out)),
    }


# ---------------------------------------------------------------- 批量跑

def targets(store, run_id: int, limit: int) -> list[str]:
    rows = store.conn.execute(
        "SELECT url FROM audit_pages WHERE run_id=? AND status=200 "
        "AND (content_type LIKE '%html%' OR content_type='') "
        "ORDER BY depth, url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()
    return [str(r["url"]) for r in rows]


def run(store, service, run_id: int, urls: list[str], sites: list[str],
        default_site: str = "", on_event=None, should_stop=None,
        retries: int = RETRY_MAX, wait: float = RETRY_WAIT,
        daily_cap: int = DAILY_CAP) -> dict:
    """串行跑。配额超额后对默认属性短路，不再发请求（SF 同款行为）。"""
    store.clear_gsc(int(run_id))
    used = {s: 0 for s in sites}
    no_credits: set[str] = set()
    ok = failed = skipped = 0
    for i, url in enumerate(urls, 1):
        if should_stop and should_stop():
            break
        site = match_property(url, sites, default_site)
        if not site:
            failed += 1
            row = empty_row()
            row.update({"status": "失败", "error": "siteUrl cannot be null", "raw_json": ""})
            store.add_gsc(int(run_id), url, "", row)
            if on_event:
                on_event({"type": "gsc", "done": i, "total": len(urls), "url": url,
                          "error": "siteUrl cannot be null", "summary": ""})
            continue
        if site in no_credits and (not default_site or site == default_site):
            skipped += 1
            row = empty_row()
            row.update({"status": "跳过", "error": QUOTA_SHORTCIRCUIT, "raw_json": ""})
            store.add_gsc(int(run_id), url, site, row)
            if on_event:
                on_event({"type": "gsc", "done": i, "total": len(urls), "url": url,
                          "error": QUOTA_SHORTCIRCUIT, "summary": ""})
            continue
        if used.get(site, 0) >= int(daily_cap):
            no_credits.add(site)
            skipped += 1
            row = empty_row()
            row.update({"status": "跳过", "error": QUOTA_SHORTCIRCUIT, "raw_json": ""})
            store.add_gsc(int(run_id), url, site, row)
            if on_event:
                on_event({"type": "gsc", "done": i, "total": len(urls), "url": url,
                          "error": QUOTA_SHORTCIRCUIT, "summary": "",
                          "notice": QUOTA_MESSAGE})
            continue
        used[site] = used.get(site, 0) + 1
        payload, err, quota = inspect(service, url, site, retries, wait)
        if payload is None:
            failed += 1
            row = empty_row()
            row.update({"status": "失败", "error": err or "unknown error", "raw_json": ""})
            if quota:
                no_credits.add(site)
                row["error"] = QUOTA_SHORTCIRCUIT if not err else err
            store.add_gsc(int(run_id), url, site, row)
            if on_event:
                on_event({"type": "gsc", "done": i, "total": len(urls), "url": url,
                          "error": row["error"], "summary": "",
                          "notice": QUOTA_MESSAGE if quota else ""})
            continue
        row = row_from_payload(url, site, payload)
        if row["status"] == "成功":
            ok += 1
        else:
            failed += 1
        store.add_gsc(int(run_id), url, site, row)
        if on_event:
            on_event({"type": "gsc", "done": i, "total": len(urls), "url": url,
                      "error": row["error"], "summary": row["summary"]})
    return {"done": ok + failed + skipped, "ok": ok, "failed": failed,
            "skipped": skipped, "total": len(urls)}


def build(store, run_id: int) -> dict:
    rows = store.conn.execute(
        "SELECT * FROM audit_gsc WHERE run_id=? ORDER BY "
        "CASE status WHEN '失败' THEN 2 WHEN '跳过' THEN 1 ELSE 0 END, url",
        (int(run_id),),
    ).fetchall()
    out = [dict(r) for r in rows]
    return {
        "rows": out,
        "total": len(out),
        "ok": sum(1 for r in out if r.get("status") == "成功"),
        "failed": sum(1 for r in out if r.get("status") == "失败"),
        "skipped": sum(1 for r in out if r.get("status") == "跳过"),
        "not_indexed": sum(1 for r in out if r.get("summary") == "URL is not on Google"),
        "issues": sum(1 for r in out if r.get("summary") == "URL is on Google, but has issues"),
        "rich_bad": sum(1 for r in out if r.get("rich_verdict") == "Invalid"),
    }

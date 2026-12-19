"""URL 收录查询：检查一批 URL 在百度 / 谷歌 / 必应 / 头条是否已被收录。

查询口径（2026-12 实测，见 .tmp/probe_*.py）：
- 百度 / 必应 / 头条：直接搜裸地址（去掉协议，如 `example.com/news/1`），
  在第 1 页自然结果里找该 URL。必应必须开拟人化（从首页搜索框输入），
  否则直连结果页会被喂无关结果。
- 谷歌：`site:example.com/news/1`（谷歌的 site: 支持路径过滤）。
- 命中判定：结果项的真实 URL 与目标 URL 归一后一致（忽略协议 / www / 末尾斜杠 /
  查询参数 / 锚点）即已收录；首页（路径为 /）未精确命中时，出现同域名结果也算已收录
  （必应常把首页展示成 /home）。
- 没命中时若原地址 301/302 到了规范地址（如 /zh/news/x → /news/x），按跳转后的地址再查一次。
"""

from __future__ import annotations

import csv
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit, urlunsplit

from core.checker import (
    BrowserSession, _try_solve_captcha, _wait_manual_verify, _wait_page_ready, safe_name,
)
from core.config import ENGINE_LABEL, JobConfig, normalize_url_key
from core.engines import ResultItem, judge_hit

STATUS_LABEL: dict[str, str] = {
    "indexed": "已收录",
    "not_indexed": "未收录",
    "captcha": "安全验证",
    "network_error": "网络超时",
    "error": "页面异常",
}

DEVICE_LABEL: dict[str, str] = {"desktop": "桌面端", "mobile": "移动端"}


def _row_device(row: dict[str, Any]) -> str:
    raw = str(row.get("device") or "").strip().lower()
    return "mobile" if raw == "mobile" else "desktop"


def _row_device_label(row: dict[str, Any]) -> str:
    label = str(row.get("device_label") or "").strip()
    if label:
        return label
    raw = str(row.get("device") or "").strip().lower()
    return DEVICE_LABEL.get(raw, "")


CSV_HEADERS = ["URL", "搜索引擎", "设备", "状态", "自然排名", "命中标题", "命中URL", "备注", "查询词", "检查时间"]
REPORT_DETAIL_COLS = ["URL", "搜索引擎", "设备", "状态", "排名", "命中标题", "命中URL", "备注", "查询词", "检查时间", "截图"]

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


# ---------------------------------------------------------------- 输入与查询词
def parse_url_input(text: str) -> tuple[list[str], list[str]]:
    """按行解析用户粘贴的 URL：去空行、补协议、去锚点、按归一化键去重。

    返回 (合法 URL 列表, 无法识别的原始行列表)。
    """
    valid: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for raw_line in (text or "").splitlines():
        raw = raw_line.strip().strip("\u3000").strip()
        if not raw:
            continue
        if any(ch.isspace() for ch in raw):
            invalid.append(raw_line.strip())
            continue
        cand = raw if "://" in raw else "https://" + raw
        try:
            parts = urlsplit(cand)
        except Exception:
            invalid.append(raw_line.strip())
            continue
        host = (parts.hostname or "").lower().strip(".")
        if parts.scheme not in ("http", "https") or "." not in host:
            invalid.append(raw_line.strip())
            continue
        path = parts.path or "/"
        netloc = parts.netloc.lower()
        url = urlunsplit((parts.scheme.lower(), netloc, path, parts.query, ""))
        key = normalize_url_key(url)
        if not key or key in seen:
            continue
        seen.add(key)
        valid.append(url)
    return valid, invalid


def build_query(engine: str, url: str) -> str:
    """按引擎拼查询词：百度/必应/头条搜裸地址，谷歌用 site: 限定该地址。"""
    key = normalize_url_key(url)
    if not key:
        return (url or "").strip()
    if engine == "google":
        return "site:" + key.rstrip("/")
    return key


def match_hit(items: Iterable[ResultItem], url: str, engine: str) -> dict[str, Any]:
    """在结果项里找目标 URL：先精确比对，首页再回退到同域名结果。"""
    key = normalize_url_key(url)
    host = key.split("/", 1)[0] if key else ""
    organic = [it for it in items if getattr(it, "kind", "") == "organic"]
    for it in organic:
        matched, hit_url = judge_hit(it, "", engine, key)
        if matched:
            return {"matched": True, "hit_url": hit_url, "position": it.rank or None,
                    "title": it.title or "", "note": "",
                    "hit_id": getattr(it, "hit_id", "") or ""}
    if key.endswith("/") and host:
        for it in organic:
            matched, hit_url = judge_hit(it, host, engine, "")
            if matched:
                return {"matched": True, "hit_url": hit_url, "position": it.rank or None,
                        "title": it.title or "", "note": "首页：同域名结果",
                        "hit_id": getattr(it, "hit_id", "") or ""}
    return {"matched": False, "hit_url": "", "position": None, "title": "", "note": "",
            "hit_id": ""}


def resolve_redirect(url: str, proxy: str = "", timeout: float = 8.0) -> str:
    """跟随跳转拿规范地址（如 /zh/news/x → /news/x）；没跳转或失败返回空串。"""
    try:
        import requests
    except Exception:
        return ""
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, proxies=proxies,
                            timeout=timeout, allow_redirects=True, stream=True)
        try:
            final = resp.url or ""
        finally:
            resp.close()
    except Exception:
        return ""
    if not final or normalize_url_key(final) == normalize_url_key(url):
        return ""
    return final


def summarize(results: Iterable[dict[str, Any]]) -> dict[str, int]:
    """汇总检查结果：总数 / 已收录 / 未收录 / 异常（安全验证、网络超时、页面异常）。"""
    out = {"total": 0, "indexed": 0, "not_indexed": 0, "abnormal": 0}
    for row in results:
        out["total"] += 1
        status = row.get("status")
        if status == "indexed":
            out["indexed"] += 1
        elif status == "not_indexed":
            out["not_indexed"] += 1
        else:
            out["abnormal"] += 1
    return out


def retry_plan(results: Iterable[dict[str, Any]]) -> dict[str, list[str]]:
    """从已有结果汇总异常项（非已收录 / 未收录），按引擎分组并保持首次出现顺序。"""
    plan: dict[str, list[str]] = {}
    for row in results:
        status = str(row.get("status") or "")
        if status in ("indexed", "not_indexed"):
            continue
        engine = str(row.get("engine") or "").strip()
        url = str(row.get("url") or "").strip()
        if not engine or not url:
            continue
        bucket = plan.setdefault(engine, [])
        if url not in bucket:
            bucket.append(url)
    return plan


def retry_plan_by_device(results: Iterable[dict[str, Any]]) -> dict[tuple[str, str], list[str]]:
    """从已有结果汇总异常项，按（引擎, 设备）分组并保持首次出现顺序。"""
    plan: dict[tuple[str, str], list[str]] = {}
    for row in results:
        status = str(row.get("status") or "")
        if status in ("indexed", "not_indexed"):
            continue
        engine = str(row.get("engine") or "").strip()
        url = str(row.get("url") or "").strip()
        if not engine or not url:
            continue
        key = (engine, _row_device(row))
        bucket = plan.setdefault(key, [])
        if url not in bucket:
            bucket.append(url)
    return plan


def export_csv(path: str | Path, results: Iterable[dict[str, Any]]) -> str:
    target = Path(path)
    with open(target, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADERS)
        for row in results:
            writer.writerow([
                row.get("url", ""), row.get("engine_label", ""), _row_device_label(row),
                STATUS_LABEL.get(str(row.get("status")), str(row.get("status") or "")),
                row.get("position", ""), row.get("title", ""), row.get("hit_url", ""),
                row.get("note", ""), row.get("query", ""), row.get("checked_at", ""),
            ])
    return str(target)


def _xlsx_safe(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def export_report(path: str | Path, results: Iterable[dict[str, Any]]) -> str:
    """导出 URL 收录查询的 Excel 报告：汇总（分引擎统计）+ 明细（嵌入截图）。"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except Exception as exc:
        raise RuntimeError("缺少 openpyxl，无法生成 Excel 报告") from exc
    from core.report import embed_screenshots

    source = [dict(r) for r in results]
    if not source:
        raise ValueError("没有可导出的结果")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    summary = summarize(source)
    detail_rows: list[dict[str, Any]] = []
    for row in source:
        status = str(row.get("status") or "")
        pos = row.get("position")
        detail_rows.append({
            "URL": row.get("url", ""),
            "搜索引擎": row.get("engine_label") or ENGINE_LABEL.get(str(row.get("engine") or ""), str(row.get("engine") or "")),
            "设备": _row_device_label(row),
            "状态": STATUS_LABEL.get(status, status),
            "排名": pos if pos not in (None, "") else "",
            "命中标题": row.get("title", ""),
            "命中URL": row.get("hit_url", ""),
            "备注": row.get("note", ""),
            "查询词": row.get("query", ""),
            "检查时间": row.get("checked_at", ""),
            "截图": row.get("screenshot", ""),
            "_status": status,
            "_engine": str(row.get("engine") or ""),
        })

    wb = Workbook()
    title_font = Font(name="微软雅黑", size=14, bold=True, color="1F2937")
    section_font = Font(name="微软雅黑", size=11, bold=True, color="1F2937")
    head_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10)
    head_fill = PatternFill("solid", fgColor="2563EB")
    label_fill = PatternFill("solid", fgColor="F3F4F6")
    thin = Side(style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    green_fill = PatternFill("solid", fgColor="DCFCE7")
    red_fill = PatternFill("solid", fgColor="FEE2E2")
    gray_fill = PatternFill("solid", fgColor="F3F4F6")

    # ---------- 汇总 ----------
    ws = wb.active
    ws.title = "汇总"
    ws["A1"] = "URL 收录查询报告"
    ws["A1"].font = title_font
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=6)
    ws.row_dimensions[1].height = 28

    times = sorted(str(r.get("checked_at") or "").strip() for r in source if str(r.get("checked_at") or "").strip())
    time_range = times[0] if times and times[0] == times[-1] else (f"{times[0]} ~ {times[-1]}" if times else "")
    ws["A2"] = "检查时间范围"
    ws["A2"].font = Font(name="微软雅黑", size=10, bold=True, color="475467")
    ws["A2"].fill = label_fill
    ws["A2"].border = border
    ws.merge_cells(start_row=2, start_column=2, end_row=2, end_column=6)
    ws["B2"] = _xlsx_safe(time_range or "—")
    ws["B2"].font = body_font
    ws["B2"].alignment = Alignment(vertical="center")
    for col in range(2, 7):
        ws.cell(row=2, column=col).border = border
    ws.row_dimensions[2].height = 22

    total = int(summary.get("total") or 0)
    metrics = [
        ("检查项", total),
        ("已收录", int(summary.get("indexed") or 0)),
        ("未收录", int(summary.get("not_indexed") or 0)),
        ("异常", int(summary.get("abnormal") or 0)),
        ("已收录率", f"{(summary.get('indexed', 0) / total * 100):.1f}%" if total else "0.0%"),
    ]
    for idx, (label, value) in enumerate(metrics, start=1):
        c = ws.cell(row=4, column=idx, value=label)
        c.font = Font(name="微软雅黑", size=10, bold=True, color="475467")
        c.fill = label_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
        v = ws.cell(row=5, column=idx, value=_xlsx_safe(value))
        v.font = Font(name="微软雅黑", size=14, bold=True, color="1F2937")
        v.alignment = Alignment(horizontal="center", vertical="center")
        v.border = border
    ws.row_dimensions[4].height = 22
    ws.row_dimensions[5].height = 30

    ws["A7"] = "分引擎统计"
    ws["A7"].font = section_font
    engine_heads = ["搜索引擎", "检查项", "已收录", "未收录", "异常", "已收录率"]
    for idx, name in enumerate(engine_heads, start=1):
        c = ws.cell(row=8, column=idx, value=name)
        c.font = head_font
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    engine_order: list[tuple[str, str]] = []
    for row in source:
        key = (str(row.get("engine") or ""), str(row.get("device") or "").strip().lower())
        if key not in engine_order:
            engine_order.append(key)
    r_idx = 8
    for key, dev in engine_order:
        group = [r for r in source
                 if str(r.get("engine") or "") == key
                 and str(r.get("device") or "").strip().lower() == dev]
        s = summarize(group)
        r_idx += 1
        label = next((str(r.get("engine_label") or "") for r in group if r.get("engine_label")), "") or ENGINE_LABEL.get(key, key)
        dev_label = next((str(r.get("device_label") or "") for r in group if r.get("device_label")), "") or DEVICE_LABEL.get(dev, "")
        if dev_label:
            label = f"{label} · {dev_label}"
        vals = [label, s["total"], s["indexed"], s["not_indexed"], s["abnormal"],
                f"{(s['indexed'] / s['total'] * 100):.1f}%" if s["total"] else "0.0%"]
        for c_idx, value in enumerate(vals, start=1):
            c = ws.cell(row=r_idx, column=c_idx, value=_xlsx_safe(value))
            c.font = body_font
            c.alignment = Alignment(horizontal="center" if c_idx > 1 else "left", vertical="center")
            c.border = border
    for idx, width in enumerate([24, 12, 12, 12, 12, 12], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    # ---------- 明细 ----------
    ws2 = wb.create_sheet("明细")
    for idx, name in enumerate(REPORT_DETAIL_COLS, start=1):
        c = ws2.cell(row=1, column=idx, value=name)
        c.font = head_font
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    for r_idx, data in enumerate(detail_rows, start=2):
        for c_idx, name in enumerate(REPORT_DETAIL_COLS, start=1):
            c = ws2.cell(row=r_idx, column=c_idx, value=_xlsx_safe(data.get(name, "")))
            c.font = body_font
            c.border = border
            c.alignment = Alignment(vertical="center", wrap_text=True)
        status = data.get("_status")
        fill = green_fill if status == "indexed" else (gray_fill if status == "not_indexed" else red_fill)
        ws2.cell(row=r_idx, column=REPORT_DETAIL_COLS.index("状态") + 1).fill = fill
    for idx, width in enumerate([46, 10, 9, 12, 8, 42, 44, 28, 30, 19, 22], start=1):
        ws2.column_dimensions[get_column_letter(idx)].width = width
    ws2.freeze_panes = "A2"
    last_row = max(1, len(detail_rows) + 1)
    ws2.auto_filter.ref = f"A1:{get_column_letter(len(REPORT_DETAIL_COLS))}{last_row}"
    shot_buffers: list[Any] = []
    embed_screenshots(ws2, detail_rows, 1, REPORT_DETAIL_COLS.index("截图") + 1, shot_buffers, col_width=22)
    ws2.row_dimensions[1].height = 22

    wb.save(target)
    return str(target)


# ---------------------------------------------------------------- 内部工具
def _make_result(url: str, engine: str, status: str, *, position: int | None = None,
                 title: str = "", hit_url: str = "", note: str = "", query: str = "",
                 search_url: str = "", screenshot: str = "") -> dict[str, Any]:
    return {
        "url": url,
        "engine": engine,
        "engine_label": ENGINE_LABEL.get(engine, engine),
        "status": status,
        "position": position or "",
        "title": title or "",
        "hit_url": hit_url or "",
        "note": note or "",
        "query": query or "",
        "search_url": search_url or "",
        "screenshot": screenshot or "",
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


_NAV_RACE_MARKERS = (
    "execution context was destroyed",
    "most likely because of a navigation",
    "cannot find context with specified id",
    "frame was detached",
)


def _is_navigation_race(exc: Exception) -> bool:
    """页面二次跳转时 Playwright evaluate 会抛 Execution context was destroyed。"""
    text = str(exc).lower()
    return any(marker in text for marker in _NAV_RACE_MARKERS)


_SESSION_DEAD_MARKERS = (
    "playwright connection closed",
    "target closed",
    "has been closed",
    "browser closed",
    "browser has crashed",
    "connection closed",
    "page crashed",
    "page closed",
)


def _is_session_dead(exc: BaseException) -> bool:
    """浏览器 / 页面被关掉或崩溃后，后续所有操作都会立刻失败，必须重建会话。"""
    text = str(exc).lower()
    return any(marker in text for marker in _SESSION_DEAD_MARKERS)


def _hit_marks(hit: dict[str, Any]) -> list[dict[str, Any]]:
    """把 URL 收录的命中项转成截图标注重载（与关键词查询同一套 mark_hits）。"""
    pos = hit.get("position")
    return [{
        "hit_id": hit.get("hit_id") or "",
        "kind": "organic" if pos else "urlindex",
        "global_rank": pos or None,
        "type": "已收录",
        "label": "已收录",
    }]


def _capture_shot(sess: BrowserSession, shot_root: Optional[Path], engine_name: str,
                  idx: int, url: str, suffix: str,
                  hits: Optional[list[dict[str, Any]]] = None) -> str:
    """保存当前结果页整页截图；命中项会框出并标注排名。失败返回空串，不影响结果。"""
    if shot_root is None:
        return ""
    stem = f"{idx + 1:03d}_{safe_name(normalize_url_key(url), 48)}"
    if suffix:
        stem += "_" + safe_name(str(suffix), 24)
    sess_cfg = getattr(sess, "cfg", None)
    if str(getattr(sess_cfg, "device", "desktop") or "desktop").lower() == "mobile":
        stem = "mobile_" + stem
    path = shot_root / engine_name / f"{stem}.png"
    try:
        saved = sess.capture(path, hits or None)
    except Exception:
        saved = None
    return str(saved or "")


def _manual_verify(sess: BrowserSession, cfg: JobConfig,
                   emit: Callable[[dict], None]) -> bool:
    """人工过验证：无头模式下自动弹出可见浏览器窗口，最多等待 captcha_wait 秒。"""
    wait_s = int(getattr(cfg, "captcha_wait", 90) or 0)
    if wait_s <= 0:
        return False
    sess_cfg = getattr(sess, "cfg", cfg)
    was_headless = bool(getattr(sess_cfg, "headless", getattr(cfg, "headless", True)))
    if was_headless:
        saved_url = ""
        try:
            saved_url = sess.page.url if sess.page else ""
        except Exception:
            saved_url = ""
        emit({
            "type": "log",
            "level": "warn",
            "message": f"已弹出浏览器，请完成安全验证（最多 {wait_s} 秒）",
        })
        try:
            sess.restart_visible()
        except Exception as exc:
            emit({"type": "log", "level": "warn", "message": f"弹出浏览器窗口失败：{exc}"})
            return False
        if saved_url:
            try:
                sess.page.goto(saved_url, wait_until="domcontentloaded",
                               timeout=int(min(cfg.wait_timeout, 20.0) * 1000))
            except Exception:
                pass
        try:
            sess.page.bring_to_front()
        except Exception:
            pass
    else:
        emit({
            "type": "log",
            "level": "warn",
            "message": f"请在浏览器中完成安全验证（最多 {wait_s} 秒）",
        })
        try:
            sess.page.bring_to_front()
        except Exception:
            pass
    return _wait_manual_verify(sess, sess.cfg, announce=False)


def _ask_engine(sess: BrowserSession, cfg: JobConfig, emit: Callable[[dict], None],
                engine_name: str, label: str, query: str, host: str
                ) -> tuple[str, list[ResultItem], str, str, bool]:
    """打开一次搜索结果页并解析自然结果。

    返回 (status, items, message, search_url, sess_ok)。status: ok / captcha /
    network_error / error。被拦截时按 run_job 同样的办法：先打码器、再人工等待、
    再关浏览器重试。
    """
    status = "ok"
    message = ""
    items: list[ResultItem] = []
    search_url = ""
    sess_ok = True
    attempt = 0
    try:
        navigated = sess.navigate_search(query, 1, cfg.results_per_page, "")
        search_url = (sess.page.url or "") if sess.page else ""
        if not navigated:
            return "error", [], "未能打开搜索结果页", search_url, True
        _wait_page_ready(sess, cfg)
        reason = sess.blocked_reason(search_url)
        retries = max(0, int(cfg.captcha_retry))
        if reason and _try_solve_captcha(sess, cfg, emit, f"[{label}] {query}"):
            reason = ""
        if reason and _manual_verify(sess, cfg, emit):
            reason = ""
        while reason and attempt < retries and status == "ok":
            attempt += 1
            wait_s = max(0.0, float(cfg.captcha_retry_delay)) + random.uniform(0.5, 1.5)
            emit({"type": "log", "level": "warn",
                  "message": f"[{label}] {query} 遇到{reason}；{wait_s:.1f}s 后关闭浏览器会话并重启（{attempt}/{retries}）"})
            sess.page.wait_for_timeout(int(wait_s * 1000))
            try:
                sess.close()
                sess.start()
            except Exception as exc:
                status = "error"
                message = f"浏览器重启失败：{exc}"
                sess_ok = False
                emit({"type": "log", "level": "error", "message": f"[{label}] {message}"})
                break
            emit({"type": "log", "level": "info", "message": f"[{label}] 浏览器会话已重启，重新打开结果页"})
            try:
                navigated = sess.reopen_page(query, 1, cfg.results_per_page, "")
            except Exception:
                navigated = False
            if not navigated:
                status = "error"
                message = "浏览器重启后未能打开结果页"
                break
            search_url = sess.page.url or ""
            _wait_page_ready(sess, cfg)
            reason = sess.blocked_reason(search_url)
            if not reason:
                emit({"type": "log", "level": "ok",
                      "message": f"[{label}] {query} 重启浏览器后重试通过（第 {attempt} 次）"})
        if status == "ok" and reason:
            if _try_solve_captcha(sess, cfg, emit, f"[{label}] {query}"):
                reason = ""
            elif _manual_verify(sess, cfg, emit):
                reason = ""
            else:
                status = "captcha"
                message = reason if not attempt else f"{reason}（已重启浏览器重试 {attempt} 次）"
        if status == "ok":
            # 页面结果容器出现后仍可能发生二次跳转（例如谷歌从 .com 跳到 .com.hk），
            # 此时 evaluate 会报 Execution context was destroyed，等待加载完成后再解析。
            parse_round = 0
            max_parse_rounds = 5
            while parse_round < max_parse_rounds:
                parse_round += 1
                late_reason = sess.blocked_reason(sess.page.url or search_url)
                if late_reason:
                    if _try_solve_captcha(sess, cfg, emit, f"[{label}] {query}"):
                        late_reason = ""
                    elif _manual_verify(sess, cfg, emit):
                        late_reason = ""
                    else:
                        status = "captcha"
                        message = late_reason
                        items = []
                        break
                try:
                    mobile = str(getattr(cfg, "device", "desktop") or "desktop").lower() == "mobile"
                    if mobile:
                        raw = sess.page.evaluate(sess.engine.extract_js(True)) or []
                    else:
                        raw = sess.page.evaluate(sess.engine.extract_js()) or []
                except Exception as exc:
                    if not _is_navigation_race(exc):
                        raise
                    if parse_round >= max_parse_rounds:
                        raise
                    emit({"type": "log", "level": "warn",
                          "message": f"[{label}] {query} 页面正在跳转，等待稳定后重新解析"
                                     f"（{parse_round}/{max_parse_rounds - 1}）"})
                    try:
                        sess.page.wait_for_load_state(
                            "domcontentloaded",
                            timeout=int(min(cfg.wait_timeout, 15) * 1000),
                        )
                    except Exception:
                        pass
                    sess.page.wait_for_timeout(800 + parse_round * 400)
                    continue
                search_url = (sess.page.url or search_url) if sess.page else search_url
                items = sess.engine.parse_items(raw)
                sess.enrich(items, host)
                # 头条 / 必应的聚合卡片有时比自然结果先渲染，第一次没看到自然结果就再等一会
                if (engine_name in ("toutiao", "bing") and parse_round == 1
                        and not any(i.kind == "organic" for i in items)):
                    sess.page.wait_for_timeout(1500)
                    continue
                break
    except Exception as exc:
        text = str(exc)
        low = text.lower()
        if _is_session_dead(exc):
            status = "error"
            sess_ok = False
        elif "timeout" in low or "timed out" in low or "net::err" in low:
            status = "network_error"
        else:
            status = "error"
        message = text.split("\n")[0][:200]
        items = []
    return status, items, message, search_url, sess_ok


def _sleep_with_stop(seconds: float, stop: Callable[[], bool]) -> None:
    deadline = time.time() + max(0.0, seconds)
    while time.time() < deadline:
        if stop():
            return
        time.sleep(min(0.2, max(0.0, deadline - time.time())))


# ---------------------------------------------------------------- 主流程
def check_urls(cfg: JobConfig, urls: Iterable[str],
               on_event: Callable[[dict[str, Any]], None] | None = None,
               should_stop: Callable[[], bool] | None = None,
               engine_urls: dict[str, Iterable[str]] | None = None) -> list[dict[str, Any]]:
    """逐引擎、逐 URL 检查收录情况。

    传入 engine_urls 时只检查其中列出的「引擎 → URL」组合（用于重试异常项），
    未列出的引擎和 URL 不参与本次检查。
    事件：start / log / url_result（每条结果）/ progress(done,total) / done。
    返回与 url_result 相同的结果字典列表。
    """
    emit = on_event or (lambda _e: None)
    stop = should_stop or (lambda: False)
    device = _row_device({"device": getattr(cfg, "device", "desktop")})
    device_label = DEVICE_LABEL.get(device, device)
    base_urls = [u for u in urls if (u or "").strip()]
    all_engines = cfg.enabled_engines()
    if engine_urls is None:
        per_engine = {e: base_urls for e in all_engines}
    else:
        per_engine = {}
        for e in all_engines:
            seen_u: set[str] = set()
            bucket: list[str] = []
            for u in (engine_urls.get(e) or []):
                val = str(u or "").strip()
                if val and val not in seen_u:
                    seen_u.add(val)
                    bucket.append(val)
            if bucket:
                per_engine[e] = bucket
    engines = [e for e in all_engines if per_engine.get(e)]
    unique_urls = {u for bucket in per_engine.values() for u in bucket}
    total = sum(len(bucket) for bucket in per_engine.values())
    results: list[dict[str, Any]] = []
    done = 0
    stopped = False

    emit({"type": "start", "total": total, "engines": engines, "urls": len(unique_urls)})

    def push(result: dict[str, Any]) -> None:
        nonlocal done
        result.setdefault("device", device)
        result.setdefault("device_label", device_label)
        results.append(result)
        done += 1
        emit({"type": "url_result", "result": result})
        emit({"type": "progress", "done": done, "total": total})

    if not unique_urls or not engines:
        emit({"type": "done", "results": results, "stopped": False, "total": total})
        return results

    raw_outdir = str(getattr(cfg, "output_dir", "") or "").strip()
    shot_root = Path(raw_outdir) if raw_outdir else None

    for engine_name in engines:
        if stop():
            stopped = True
            break
        label = ENGINE_LABEL.get(engine_name, engine_name)
        proxy = str((cfg.engines.get(engine_name) or {}).get("proxy") or "")
        sess = BrowserSession(engine_name, cfg, emit)
        try:
            emit({"type": "log", "level": "info", "message": f"[{label}] 启动浏览器…"})
            sess.start()
        except Exception as exc:
            msg = f"浏览器启动失败：{exc}"
            emit({"type": "log", "level": "error", "message": f"[{label}] {msg}"})
            for url in per_engine.get(engine_name) or []:
                push(_make_result(url, engine_name, "error", note=msg,
                                  query=build_query(engine_name, url)))
            continue

        if cfg.humanize:
            try:
                sess.warm_up()
            except Exception as exc:
                emit({"type": "log", "level": "warn", "message": f"[{label}] 预热失败，忽略：{exc}"})
        if engine_name == "bing" and not cfg.humanize:
            emit({"type": "log", "level": "warn",
                  "message": "[必应] 未开启「模拟人工」时必应结果页容易被喂入无关结果，"
                             "建议到「查询设置」里勾上"})

        sess_ok = True
        engine_list = per_engine.get(engine_name) or []
        restarts = 0
        max_restarts = 3
        idx = 0
        try:
            while idx < len(engine_list):
                if not sess_ok:
                    remaining = len(engine_list) - idx
                    if restarts >= max_restarts:
                        msg = f"浏览器会话连续断开 {restarts} 次，剩余 {remaining} 项无法检查"
                        emit({"type": "log", "level": "error", "message": f"[{label}] {msg}"})
                        for rest in engine_list[idx:]:
                            push(_make_result(rest, engine_name, "error", note="浏览器会话已断开",
                                              query=build_query(engine_name, rest)))
                        break
                    restarts += 1
                    emit({"type": "log", "level": "warn",
                          "message": f"[{label}] 浏览器连接已断开，重启会话后重试该 URL"
                                     f"（第 {restarts}/{max_restarts} 次，剩余 {remaining} 项）"})
                    try:
                        sess.close()
                        sess.start()
                        sess_ok = True
                    except Exception as exc:
                        emit({"type": "log", "level": "error",
                              "message": f"[{label}] 浏览器重启失败：{exc}"})
                    continue
                if stop():
                    stopped = True
                    break
                url = engine_list[idx]
                key = normalize_url_key(url)
                host = key.split("/", 1)[0] if key else ""
                query = build_query(engine_name, url)
                emit({"type": "log", "level": "info",
                      "message": f"[{label}] {url} · 查询「{query}」"})
                status, items, message, search_url, sess_ok = _ask_engine(
                    sess, cfg, emit, engine_name, label, query, host)
                if not sess_ok:
                    continue    # 会话已断开：这次结果不落库，重启后重试同一个 URL
                restarts = 0
                if status != "ok":
                    shot = _capture_shot(sess, shot_root, engine_name, idx, url, status)
                    push(_make_result(url, engine_name, status, note=message,
                                      query=query, search_url=search_url, screenshot=shot))
                else:
                    hit = match_hit(items, url, engine_name)
                    if hit["matched"]:
                        shot = _capture_shot(sess, shot_root, engine_name, idx, url,
                                             "indexed", _hit_marks(hit))
                        push(_make_result(url, engine_name, "indexed",
                                          position=hit["position"], title=hit["title"],
                                          hit_url=hit["hit_url"], note=hit["note"],
                                          query=query, search_url=search_url, screenshot=shot))
                    else:
                        pushed = False
                        shot = ""
                        # 首页不做跳转复查；内页没命中时看看是不是跳到了规范地址
                        if not key.endswith("/"):
                            final = resolve_redirect(url, proxy)
                            if final and normalize_url_key(final) != key:
                                q2 = build_query(engine_name, final)
                                emit({"type": "log", "level": "info",
                                      "message": f"[{label}] {url} 跳转到 {final}，按新地址复查「{q2}」"})
                                status2, items2, message2, search2, sess_ok = _ask_engine(
                                    sess, cfg, emit, engine_name, label, q2, host)
                                if not sess_ok:
                                    continue
                                if status2 == "ok":
                                    hit2 = match_hit(items2, final, engine_name)
                                    if hit2["matched"]:
                                        shot = _capture_shot(sess, shot_root, engine_name, idx,
                                                             url, "indexed", _hit_marks(hit2))
                                        push(_make_result(url, engine_name, "indexed",
                                                          position=hit2["position"], title=hit2["title"],
                                                          hit_url=hit2["hit_url"],
                                                          note=f"原地址跳转至 {final}",
                                                          query=q2, search_url=search2, screenshot=shot))
                                        pushed = True
                                    else:
                                        shot = _capture_shot(sess, shot_root, engine_name, idx,
                                                             url, "not_indexed")
                                        status, items, message, query, search_url = (
                                            "ok", items2, "", q2, search2)
                                else:
                                    shot = _capture_shot(sess, shot_root, engine_name, idx,
                                                         url, status2)
                                    status, message, query, search_url = status2, message2, q2, search2
                        if not pushed:
                            if status == "ok":
                                if not shot:
                                    shot = _capture_shot(sess, shot_root, engine_name, idx,
                                                         url, "not_indexed")
                                note = ("结果 0 条" if not items
                                        else f"前 {min(len(items), 10)} 条自然结果中未见该 URL")
                                push(_make_result(url, engine_name, "not_indexed", note=note,
                                                  query=query, search_url=search_url,
                                                  screenshot=shot))
                            else:
                                if not shot:
                                    shot = _capture_shot(sess, shot_root, engine_name, idx,
                                                         url, status)
                                push(_make_result(url, engine_name, status, note=message,
                                                  query=query, search_url=search_url,
                                                  screenshot=shot))
                idx += 1
                if idx < len(engine_list) and not stopped:
                    _sleep_with_stop(random.uniform(cfg.delay_min, max(cfg.delay_min, cfg.delay_max)), stop)
        finally:
            try:
                sess.close()
            except Exception:
                pass

    emit({"type": "done", "results": results, "stopped": stopped, "total": total})
    return results
"""把抓取 + 诊断结果导出成一份可交付的 Excel / CSV。"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .rules import KIND_LEVEL
from .sf_help import help_for
from .a11y import IMPACT_ZH
from .store import AuditStore

HEAD_FILL = PatternFill("solid", fgColor="1F2933")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(bold=True, size=10)
THIN = Side(style="thin", color="D8DEE6")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
SEV_FILL = {"高": "FDE2E1", "中": "FEF3C7", "低": "E8EEF6"}


def _header(ws, cols: list[tuple[str, int]]) -> None:
    ws.append([c for c, _ in cols])
    for idx, (_name, width) in enumerate(cols, start=1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 22


def _a11y(ws, store: AuditStore, run_id: int) -> None:
    """移动与无障碍：视口、表单标签、iframe 标题、空按钮。"""
    _header(ws, [("URL", 70), ("状态", 9), ("视口", 16), ("表单", 7),
                 ("缺标签输入框", 13), ("iframe", 9), ("iframe 缺标题", 13), ("空按钮", 9)])
    for r in store.conn.execute(
        "SELECT url, status, viewport, forms, inputs_unlabeled, iframes, iframe_no_title, "
        "buttons_empty FROM audit_pages WHERE run_id=? AND "
        "(TRIM(COALESCE(viewport,''))='' OR inputs_unlabeled>0 OR iframe_no_title>0 "
        " OR buttons_empty>0) ORDER BY inputs_unlabeled DESC, iframe_no_title DESC LIMIT 5000",
        (run_id,)
    ):
        ws.append([r["url"], r["status"], r["viewport"] or "", r["forms"],
                   r["inputs_unlabeled"], r["iframes"], r["iframe_no_title"], r["buttons_empty"]])


def _readability(ws, store: AuditStore, run_id: int) -> None:
    """可读性：识别语种、Flesch 分数、年级、拼写错误。"""
    _header(ws, [("URL", 70), ("状态", 9), ("识别语种", 12), ("HTML lang", 12),
                 ("Flesch 阅读难度", 16), ("年级", 8), ("拼写错误", 11), ("疑似拼写词", 40)])
    for r in store.conn.execute(
        "SELECT url, status, det_lang, lang, readability, grade, misspellings, misspell_words "
        "FROM audit_pages WHERE run_id=? AND (TRIM(COALESCE(det_lang,''))<>'' "
        " OR misspellings>0) ORDER BY misspellings DESC, readability LIMIT 5000", (run_id,)
    ):
        ws.append([r["url"], r["status"], r["det_lang"] or "", r["lang"] or "",
                   r["readability"], r["grade"], r["misspellings"], r["misspell_words"] or ""])


def _structured(ws, store: AuditStore, run_id: int) -> None:
    """结构化数据：解析到的类型与必填项问题。"""
    _header(ws, [("URL", 70), ("状态", 9), ("类型", 36), ("错误数", 9), ("问题", 60)])
    for r in store.conn.execute(
        "SELECT url, status, sd_types, sd_errors, sd_error_text FROM audit_pages "
        "WHERE run_id=? AND (TRIM(COALESCE(sd_types,''))<>'' OR sd_errors>0) "
        "ORDER BY sd_errors DESC LIMIT 5000", (run_id,)
    ):
        ws.append([r["url"], r["status"], r["sd_types"] or "", r["sd_errors"],
                   r["sd_error_text"] or ""])


def _axe(ws, store: AuditStore, run_id: int) -> None:
    """axe-core 无障碍：按规则统计违规，影响级别越高越靠前。"""
    _header(ws, [("URL", 70), ("状态", 9), ("违规规则数", 11), ("最高影响", 10), ("规则明细", 60)])
    for r in store.conn.execute(
        "SELECT url, status, axe_violations, axe_impact, axe_rules FROM audit_pages "
        "WHERE run_id=? AND axe_violations>0 "
        "ORDER BY CASE axe_impact WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 "
        "WHEN 'moderate' THEN 2 ELSE 3 END, axe_violations DESC LIMIT 5000", (run_id,)
    ):
        ws.append([r["url"], r["status"], r["axe_violations"],
                   IMPACT_ZH.get(r["axe_impact"] or "", r["axe_impact"] or ""), r["axe_rules"] or ""])


def _charts(ws, store: AuditStore, run_id: int) -> None:
    """分布图：原生 Excel 图表，客户可以直接改数据、换图型。"""
    from openpyxl.chart import BarChart, Reference

    from .dashboard import distributions

    data = distributions(store, run_id)
    blocks = [("状态码", data["status"], "A"),
              ("内链深度", data["depth"], "D"),
              ("问题类型 Top 10", [(k, n) for k, _s, n in data["issues"]], "G")]
    anchors = ["A14", "D14", "G14"]
    for (title, rows, col), anchor in zip(blocks, anchors):
        ws[f"{col}1"] = title
        ws[f"{col}1"].font = Font(bold=True, size=11, color="1F2933")
        other = chr(ord(col) + 1)
        ws[f"{other}1"] = "数量"
        ws[f"{other}1"].font = Font(bold=True, size=11, color="1F2933")
        for i, (label, count) in enumerate(rows[:12], start=2):
            ws[f"{col}{i}"] = str(label)
            ws[f"{other}{i}"] = int(count)
        if not rows:
            continue
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = title
        chart.height = 7.2
        chart.width = 12
        chart.legend = None
        last = 1 + min(12, len(rows))
        chart.add_data(Reference(ws, min_col=ord(other) - 64, min_row=1, max_row=last),
                       titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=ord(col) - 64, min_row=2, max_row=last))
        ws.add_chart(chart, anchor)
        ws.column_dimensions[col].width = 22
        ws.column_dimensions[other].width = 10


def _cover(ws, store: AuditStore, run_id: int, run, title: str, client: str) -> None:
    """报告封面：标题 / 客户 / 站点 / 日期 / 总量，方便直接交客户。"""
    stats = store.stats(run_id)
    ws.sheet_view.showGridLines = False
    ws["B2"] = title or "整站技术 SEO 审计报告"
    ws["B2"].font = Font(bold=True, size=26, color="1F2933")
    ws["B3"] = "Screaming Frog 口径 · 整站抓取与诊断"
    ws["B3"].font = Font(size=11, color="667085")
    lines = [
        ("站点", run["site"]),
        ("客户 / 项目", client or "—"),
        ("抓取时间", run["started_at"]),
        ("规模", f"{stats['urls']} 个 URL · {stats['issues']} 个问题"
                 f"（高 {stats.get('high', 0)} / 中 {stats.get('mid', 0)} / 低 {stats.get('low', 0)}）"),
    ]
    row = 5
    for label, value in lines:
        ws.cell(row=row, column=2, value=label).font = Font(bold=True, size=11, color="475467")
        cell = ws.cell(row=row, column=3, value=str(value))
        cell.font = Font(size=11, color="1F2933")
        row += 1
    ws.column_dimensions["A"].width = 4
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 78


def _html_stats_sheet(ws, store: AuditStore, run_id: int) -> None:
    rows = store.conn.execute(
        "SELECT kind, name, pages, total FROM audit_html_stats WHERE run_id=? "
        "ORDER BY kind, total DESC", (run_id,)).fetchall()
    ws.append(["类型", "名称", "出现页数", "出现次数"])
    labels = {"tag": "标签", "class": "Class", "id": "ID"}
    for r in rows:
        ws.append([labels.get(r["kind"], r["kind"]), r["name"], r["pages"], r["total"]])
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 34
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 12


def _segments_sheet(ws, store: AuditStore, run_id: int, rules) -> None:
    from .segments import segment_rows

    _header(ws, [("分段", 20), ("URL 数", 9), ("可索引", 9), ("错误页", 9),
                 ("问题数", 9), ("高", 7), ("中", 7), ("低", 7)])
    for r in segment_rows(store, run_id, rules):
        ws.append([r["name"], r["urls"], r["indexable"], r["errors"],
                   r["issues"], r["high"], r["mid"], r["low"]])


def export_report(store: AuditStore, run_id: int, path: str | Path,
                  segments=None, title: str = "", client: str = "") -> Path:
    conn = store.conn
    run = conn.execute("SELECT * FROM audit_runs WHERE id=?", (run_id,)).fetchone()
    if not run:
        raise ValueError("抓取记录不存在")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    first = wb.active
    if title or client:
        first.title = "封面"
        _cover(first, store, run_id, run, title, client)
        _overview(wb.create_sheet("概览"), store, run_id, run)
    else:
        _overview(first, store, run_id, run)
    if store.stats(run_id)["urls"]:
        _charts(wb.create_sheet("分布图"), store, run_id)
    _issues(wb.create_sheet("问题清单"), store, run_id)
    _pages(wb.create_sheet("URL 明细"), store, run_id)
    _redirects(wb.create_sheet("跳转"), store, run_id)
    _inlinks(wb.create_sheet("内链分布"), store, run_id)
    if store.resource_summary(run_id, limit=1):
        _resources(wb.create_sheet("资源清单"), store, run_id)
    if store.extract_names(run_id):
        _extract(wb.create_sheet("自定义抽取"), store, run_id)
    if segments:
        _segments_sheet(wb.create_sheet("分段"), store, run_id, segments)
    if store.conn.execute(
            "SELECT 1 FROM audit_pages WHERE run_id=? AND (TRIM(COALESCE(viewport,''))='' "
            "OR inputs_unlabeled>0 OR iframe_no_title>0 OR buttons_empty>0) LIMIT 1",
            (run_id,)).fetchone():
        _a11y(wb.create_sheet("移动与无障碍"), store, run_id)
    _html_stats_sheet(wb.create_sheet("HTML 统计"), store, run_id)
    if store.conn.execute(
            "SELECT 1 FROM audit_pages WHERE run_id=? AND (TRIM(COALESCE(det_lang,''))<>'' "
            "OR misspellings>0) LIMIT 1", (run_id,)).fetchone():
        _readability(wb.create_sheet("可读性"), store, run_id)
    if store.conn.execute(
            "SELECT 1 FROM audit_pages WHERE run_id=? AND axe_violations>0 LIMIT 1",
            (run_id,)).fetchone():
        _axe(wb.create_sheet("无障碍(axe)"), store, run_id)
    if store.conn.execute(
            "SELECT 1 FROM audit_pages WHERE run_id=? AND (TRIM(COALESCE(sd_types,''))<>'' "
            "OR sd_errors>0) LIMIT 1", (run_id,)).fetchone():
        _structured(wb.create_sheet("结构化数据"), store, run_id)
    wb.save(str(path))
    return path


def export_csv(store: AuditStore, run_id: int, folder: str | Path) -> list[Path]:
    """CSV 导出：问题清单 / URL 明细 / 自定义抽取，UTF-8-BOM 方便 Excel 直接双击。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []

    issues = folder / "问题清单.csv"
    with issues.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["严重度", "问题类型", "URL", "说明"])
        w.writerows((r["severity"], r["kind"], r["url"], r["detail"]) for r in store.all_issues(run_id))
    out.append(issues)

    pages = folder / "URL明细.csv"
    cols = ["url", "status", "title", "title_len", "meta_desc_len", "h1_count", "h2_count",
            "depth", "inlinks", "words", "images", "img_noalt", "js_files", "css_files",
            "ms", "indexable", "canonical", "rendered", "error"]
    with pages.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for row in store.all_pages(run_id):
            w.writerow([row.get(c, "") for c in cols])
    out.append(pages)

    names = store.extract_names(run_id)
    if names:
        ext = folder / "自定义抽取.csv"
        rows = store.extract_rows(run_id)
        with ext.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["url"] + names)
            for row in rows:
                w.writerow([row.get("url", "")] + [row.get(n, "") for n in names])
        out.append(ext)
    return out


def _extract(ws, store: AuditStore, run_id: int) -> None:
    names = store.extract_names(run_id)
    _header(ws, [("URL", 60)] + [(n, 28) for n in names])
    for row in store.extract_rows(run_id):
        ws.append([row.get("url", "")] + [row.get(n, "") for n in names])
    ws.auto_filter.ref = f"A1:{get_column_letter(len(names) + 1)}{max(ws.max_row, 1)}"



def _overview(ws, store: AuditStore, run_id: int, run) -> None:
    ws.title = "概览"
    ws.sheet_view.showGridLines = False
    stats = store.stats(run_id)
    ws["A1"] = "整站抓取审计报告"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = f"站点：{run['site']}"
    ws["A3"] = f"抓取时间：{run['started_at']}  →  {run['finished_at'] or '进行中'}"
    ws["A4"] = "生成工具：收录查询 · 整站审计"

    rows = [
        ("抓取 URL 数", stats["urls"]),
        ("问题总数", stats["issues"]),
        ("高优先级", stats["high"]),
        ("中优先级", stats["mid"]),
        ("低优先级", stats["low"]),
        ("错误页（4xx/5xx/失败）", stats["errors"]),
        ("平均响应（ms）", stats["avg_ms"]),
    ]
    ws["A6"] = "总览"
    ws["A6"].font = TITLE_FONT
    for i, (label, value) in enumerate(rows, start=7):
        ws.cell(row=i, column=1, value=label).font = Font(size=10, color="445066")
        cell = ws.cell(row=i, column=2, value=value)
        cell.font = Font(bold=True, size=11)

    ws["D6"] = "问题分布"
    ws["D6"].font = TITLE_FONT
    groups = store.issue_groups(run_id)
    ws.cell(row=7, column=4, value="类型").font = HEAD_FONT
    ws.cell(row=7, column=5, value="严重度").font = HEAD_FONT
    ws.cell(row=7, column=6, value="数量").font = HEAD_FONT
    for c in (4, 5, 6):
        ws.cell(row=7, column=c).fill = HEAD_FILL
    for i, g in enumerate(groups, start=8):
        ws.cell(row=i, column=4, value=g["kind"])
        ws.cell(row=i, column=5, value=g["severity"])
        ws.cell(row=i, column=6, value=g["n"])
        fill = SEV_FILL.get(g["severity"])
        if fill:
            ws.cell(row=i, column=5).fill = PatternFill("solid", fgColor=fill)
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 3
    ws.column_dimensions["D"].width = 30
    ws.column_dimensions["E"].width = 10
    ws.column_dimensions["F"].width = 8


def _issues(ws, store: AuditStore, run_id: int) -> None:
    _header(ws, [("严重度", 9), ("问题类型", 24), ("URL", 70), ("说明", 60),
                 ("官方说明 / 修复建议（Screaming Frog）", 80)])
    for row in store.conn.execute(
        "SELECT severity, kind, url, detail FROM audit_issues WHERE run_id=? ORDER BY "
        "CASE severity WHEN '高' THEN 0 WHEN '中' THEN 1 ELSE 2 END, kind, id", (run_id,)
    ):
        desc, tip = help_for(row[1])
        ws.append([row[0], row[1], row[2], row[3],
                   ("【说明】" + desc + "\n【修复】" + tip) if desc else ""])
        fill = SEV_FILL.get(row[0])
        if fill:
            ws.cell(row=ws.max_row, column=1).fill = PatternFill("solid", fgColor=fill)
    ws.auto_filter.ref = f"A1:E{max(ws.max_row, 1)}"


def _pages(ws, store: AuditStore, run_id: int) -> None:
    _header(ws, [
        ("URL", 62), ("状态码", 8), ("标题", 40), ("标题长度", 9), ("描述长度", 9),
        ("H1 数", 7), ("H2 数", 7), ("深度", 6), ("内链数", 7), ("字数", 7),
        ("图片", 6), ("缺 alt", 7), ("JS", 6), ("CSS", 6), ("响应 ms", 8),
        ("可索引", 7), ("Canonical", 40), ("CDN", 16), ("渲染", 6), ("问题数", 7), ("备注", 30),
    ])
    issue_counts = dict(store.conn.execute(
        "SELECT url, COUNT(*) FROM audit_issues WHERE run_id=? GROUP BY url", (run_id,)
    ).fetchall())
    for r in store.conn.execute(
        "SELECT url, status, title, title_len, meta_desc_len, h1_count, h2_count, depth, "
        "inlinks, words, images, img_noalt, js_files, css_files, ms, indexable, canonical, "
        "cdn, rendered, error FROM audit_pages WHERE run_id=? ORDER BY depth, rowid", (run_id,)
    ):
        ws.append([
            r["url"], r["status"], r["title"], r["title_len"], r["meta_desc_len"],
            r["h1_count"], r["h2_count"], r["depth"], r["inlinks"], r["words"],
            r["images"], r["img_noalt"], r["js_files"], r["css_files"], r["ms"],
            "是" if r["indexable"] else "否",
            r["canonical"], r["cdn"], "是" if r["rendered"] else "",
            issue_counts.get(r["url"], 0), r["error"],
        ])
    ws.auto_filter.ref = f"A1:U{max(ws.max_row, 1)}"


def _resources(ws, store: AuditStore, run_id: int) -> None:
    _header(ws, [("类型", 8), ("资源 URL", 80), ("被多少页面引用", 12)])
    kind_name = {"js": "JS", "css": "CSS", "img": "图片"}
    for r in store.resource_summary(run_id, limit=5000):
        ws.append([kind_name.get(r["kind"], r["kind"]), r["url"], r["pages"]])
    ws.auto_filter.ref = f"A1:C{max(ws.max_row, 1)}"


def _redirects(ws, store: AuditStore, run_id: int) -> None:
    _header(ws, [("原始 URL", 64), ("状态码", 8), ("最终 URL", 64)])
    for r in store.conn.execute(
        "SELECT url, status, final_url FROM audit_pages WHERE run_id=? AND final_url != url "
        "AND final_url != '' ORDER BY status, rowid", (run_id,)
    ):
        ws.append([r["url"], r["status"], r["final_url"]])


def _inlinks(ws, store: AuditStore, run_id: int) -> None:
    _header(ws, [("目标 URL", 70), ("内链数", 9), ("锚文本样例", 40), ("主要位置", 10)])
    for r in store.conn.execute(
        "SELECT p.url, p.inlinks, (SELECT l.anchor FROM audit_links l WHERE l.run_id=p.run_id "
        " AND l.dst_key=p.key AND TRIM(l.anchor) != '' LIMIT 1) AS anchor, "
        " (SELECT l.pos FROM audit_links l WHERE l.run_id=p.run_id AND l.dst_key=p.key "
        "  AND TRIM(l.pos) != '' LIMIT 1) AS pos "
        "FROM audit_pages p WHERE p.run_id=? ORDER BY p.inlinks DESC, p.depth LIMIT 3000",
        (run_id,)
    ):
        ws.append([r["url"], r["inlinks"], r["anchor"] or "", r["pos"] or ""])

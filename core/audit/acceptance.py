"""验收报告：把一次抓取的结果、与上次的对比、待办 Top N 拼成可直接交付的 Word。

数据全部来自 audit_* 表，不额外存表；导出用 python-docx（已随包分发）。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import fixqueue as fixq
from . import trend as trend_mod
from .rules import SEV_HIGH, SEV_LOW, SEV_MID
from .store import AuditStore


def build(store: AuditStore, run_id: int, base_run_id: int | None = None,
          limit: int = 10) -> dict[str, Any]:
    run = store.conn.execute(
        "SELECT id, site, started_at, finished_at, status FROM audit_runs WHERE id=?",
        (run_id,)).fetchone()
    if not run:
        raise ValueError(f"没有这次抓取：{run_id}")
    stats = store.stats(run_id)
    sev = {r["severity"]: int(r["n"]) for r in store.conn.execute(
        "SELECT severity, COUNT(*) AS n FROM audit_issues WHERE run_id=? GROUP BY severity",
        (run_id,))}
    queue = fixq.build(store, run_id)
    compare = None
    fixed = []
    if base_run_id:
        compare = fixq.diff(store, run_id, int(base_run_id))
        for row in compare["rows"]:
            if row["status"] != fixq.STATUS_FIXED:
                continue
            detail = fixq.diff_pages(store, run_id, int(base_run_id), row["kind"])
            fixed.append({"kind": row["kind"], "category": row["category"],
                          "severity": row["severity"], "pages": row["before"],
                          "urls": [u["url"] for u in detail["fixed"]]})
        fixed.sort(key=lambda r: (-r["pages"], r["kind"]))
    return {
        "run": {"id": int(run["id"]), "site": run["site"],
                "started_at": run["started_at"], "finished_at": run["finished_at"] or "",
                "status": run["status"]},
        "stats": stats,
        "severity": {"high": sev.get(SEV_HIGH, 0), "mid": sev.get(SEV_MID, 0),
                     "low": sev.get(SEV_LOW, 0)},
        "compare": compare,
        "base_run_id": int(base_run_id) if base_run_id else 0,
        "fixed": fixed,
        "todo": queue["rows"][:limit],
        "totals": queue["totals"],
        "trend": trend_mod.series(store, run_id, limit=10),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def headline(payload: dict[str, Any]) -> str:
    """一句话结论，对话框和 Word 都用它。"""
    stats = payload["stats"]
    sev = payload["severity"]
    totals = payload.get("totals") or {}
    priority_kinds = int(totals.get("high", 0)) + int(totals.get("mid", 0))
    text = (f"本轮抓取 {stats.get('urls', 0)} 个 URL，命中 {stats.get('issues', 0)} 条问题；"
            f"优先处理高/中危 {priority_kinds} 类（高 {sev['high']} 条 / 中 {sev['mid']} 条），"
            f"低优先级 {sev['low']} 条建议后续排期")
    compare = payload.get("compare")
    if compare:
        t = compare["totals"]
        text += (f"；与 #{payload['base_run_id']} 相比，问题从 {t['issues_before']} 条降到 "
                 f"{t['issues_now']} 条，已修复 {t['fixed']} 类")
        if t["new"]:
            text += f"，另有 {t['new']} 类新增"
    return text + "。"


def report_html(payload: dict[str, Any], chart_name: str = "") -> str:
    """HTML 版报告：Word 与 PDF 共用同一份数据，PDF 走 QTextDocument 渲染。"""
    run = payload["run"]
    stats = payload["stats"]
    sev = payload["severity"]

    def esc(text: Any) -> str:
        return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    meta = [
        ("站点", run["site"]),
        ("本次抓取", f"#{run['id']} · {run['started_at']}"),
        ("状态", "已完成" if run["status"] == "done" else run["status"]),
        ("抓取 URL", stats.get("urls", 0)),
        ("问题总数", f"{stats.get('issues', 0)}（高 {sev['high']} / 中 {sev['mid']} / 低 {sev['low']}）"),
        ("错误页", stats.get("errors", 0)),
        ("平均响应", f"{stats.get('avg_ms', 0)} ms"),
        ("对比基准", f"#{payload['base_run_id']}" if payload["base_run_id"] else "首次抓取，无对比"),
    ]
    parts = [
        "<html><head><meta charset='utf-8'><style>",
        "body { font-family: 'Microsoft YaHei'; font-size: 10pt; color: #222; }",
        "h1 { font-size: 20pt; text-align: center; margin: 0 0 4pt 0; }",
        ".sub { text-align: center; color: #666; font-size: 9pt; margin-bottom: 10pt; }",
        "h2 { font-size: 12pt; margin: 12pt 0 4pt 0; color: #EA5A0B; }",
        "table { border-collapse: collapse; width: 100%; margin-top: 4pt; }",
        "th, td { border: 1px solid #d8d8d8; padding: 3pt 5pt; font-size: 9pt; }",
        "th { background: #f5f5f5; text-align: left; }",
        ".k { width: 110pt; font-weight: bold; }",
        ".note { color: #888; font-size: 8pt; margin-top: 10pt; }",
        "img { margin: 2pt 0 10pt 0; }",
        "</style></head><body>",
        "<h1>整站审计验收报告</h1>",
        f"<div class='sub'>{esc(run['site'])} · 抓取于 {esc(run['started_at'])}</div>",
        "<table width='100%'>",
    ]
    for key, value in meta:
        parts.append(f"<tr><td class='k'>{esc(key)}</td><td>{esc(soft_wrap(value))}</td></tr>")
    parts.append("</table>")
    parts.append("<h2>结论</h2>")
    parts.append(f"<p>{esc(headline(payload))}</p>")

    points = payload["trend"]["points"]
    if chart_name:
        parts.append("<h2>最近抓取趋势</h2>")
        parts.append(f"<img src='{esc(chart_name)}' width='720'/>")
    if len(points) > 1:
        parts.append("<table width='100%'><tr><th>抓取</th><th>时间</th><th>问题数</th><th>高风险</th></tr>")
        for p in points:
            parts.append(f"<tr><td>#{p['run_id']}</td><td>{esc(p['started_at'][5:16])}</td>"
                         f"<td>{p['issues']}</td><td>{p['high']}</td></tr>")
        parts.append("</table>")

    fixed = payload.get("fixed") or []
    if fixed:
        parts.append("<h2>本轮已修复</h2>")
        parts.append("<table width='100%'><tr><th>规则</th><th>级别</th><th>涉及页面</th><th>页面地址</th></tr>")
        for item in fixed:
            urls = item["urls"]
            cell = "、".join(urls[:2]) + (f" 等 {len(urls)} 页" if len(urls) > 2 else "")
            fill = sev_fill(item["severity"])
            style = f" style='background:{fill}'" if fill else ""
            parts.append(f"<tr><td>{esc(item['kind'])}</td><td{style}>{esc(item['severity'])}</td>"
                         f"<td>{esc(item['pages'])}</td>"
                         f"<td>{esc(soft_wrap(cell))}</td></tr>")
        parts.append("</table>")

    todo = payload.get("todo") or []
    if todo:
        parts.append(f"<h2>待办 Top {len(todo)}</h2>")
        parts.append("<table width='100%'><tr><th>#</th><th>规则</th><th>级别</th><th>影响页</th><th>建议动作</th></tr>")
        for row in todo:
            fill = sev_fill(row["severity"])
            style = f" style='background:{fill}'" if fill else ""
            parts.append(f"<tr><td>{row['rank']}</td><td>{esc(row['kind'])}</td>"
                         f"<td{style}>{esc(row['severity'])}</td><td>{esc(row['pages'])}</td>"
                         f"<td>{esc(soft_wrap(row['action']))}</td></tr>")
        parts.append("</table>")

    parts.append(
        f"<p class='note'>口径：本轮命中 {payload['totals'].get('kinds', 0)} 类共 "
        f"{payload['totals'].get('issues', 0)} 条问题，修复建议优先取 Screaming Frog 语言包官方文案；"
        f"数据来自本机抓取，生成于 {esc(payload['generated_at'])}。</p>")
    parts.append("</body></html>")
    return "".join(parts)


def pdf_document(payload: dict[str, Any], chart_png: str | Path | None = None):
    """构造 PDF 用的 QTextDocument：趋势图以 QImage 资源注入，避开路径分隔符解析问题。"""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QImage, QTextDocument

    doc = QTextDocument()
    chart_name = ""
    if chart_png:
        chart_path = Path(chart_png)
        image = QImage(str(chart_path))
        if not image.isNull():
            chart_name = chart_path.name
            doc.addResource(QTextDocument.ImageResource, QUrl(chart_name), image)
    doc.setHtml(report_html(payload, chart_name))
    return doc


SEV_FILL = {"高": "#FDECEA", "中": "#FFF4E5", "低": "#F1F3F5"}


def soft_wrap(text: Any, chunk: int = 26) -> str:
    """在长 URL 里插零宽空格，避免 PDF 表格被一长串地址撑破（换行点优先落在 / 上）。"""
    raw = str(text)
    if len(raw) <= chunk:
        return raw
    out: list[str] = []
    buf = ""
    for ch in raw:
        buf += ch
        if len(buf) >= chunk or (ch == "/" and len(buf) >= chunk // 2):
            out.append(buf + "\u200b")
            buf = ""
    if buf:
        out.append(buf)
    return "".join(out)


def sev_fill(severity: Any) -> str:
    return SEV_FILL.get(str(severity), "")


def pdf_footer_text(index: int, total: int) -> str:
    return f"第 {index} / {total} 页"


def _draw_footer(painter, width: int, paint_height: int, index: int, total: int) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPen

    line_y = paint_height - 40
    painter.save()
    painter.setPen(QPen(QColor("#D8D8D8")))
    painter.drawLine(16, line_y, width - 16, line_y)
    font = QFont("Microsoft YaHei")
    font.setPointSizeF(7.5)
    painter.setFont(font)
    painter.setPen(QPen(QColor("#8A8A8A")))
    painter.drawText(QRectF(16, line_y + 2, width - 150, 30),
                     Qt.AlignLeft | Qt.AlignVCenter, "整站审计验收报告 · IndexChecker")
    painter.drawText(QRectF(width - 150, line_y + 2, 140, 30),
                     Qt.AlignRight | Qt.AlignVCenter, pdf_footer_text(index, total))
    painter.restore()


def _paint_page(painter, doc, index: int, paint_width: int, paint_height: int,
                total: int) -> None:
    """画第 index 页正文 + 页脚；painter 已平移到本页内容原点。"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QAbstractTextDocumentLayout

    painter.save()
    ctx = QAbstractTextDocumentLayout.PaintContext()
    ctx.clip = QRectF(0, 0, paint_width, doc.pageSize().height())
    painter.translate(0, -index * doc.pageSize().height())
    doc.documentLayout().draw(painter, ctx)
    painter.restore()
    _draw_footer(painter, paint_width, paint_height, index + 1, total)


def _pdf_setup(doc, chart_png):
    """统一的页面几何：A4@150dpi、15mm 边距，正文页高底部预留 46px 给页脚。"""
    from PySide6.QtCore import QSizeF

    mm = 150 / 25.4
    page_w, page_h = round(210 * mm), round(297 * mm)
    margin = round(15 * mm)
    paint_w, paint_h = page_w - 2 * margin, page_h - 2 * margin
    doc.setPageSize(QSizeF(paint_w, paint_h - 46))
    return doc, page_w, page_h, margin, paint_w, paint_h


def export_pdf(payload: dict[str, Any], path: str | Path,
               chart_png: str | Path | None = None) -> Path:
    """PDF：QTextDocument 逐页自绘，页脚加落款与「第 N / M 页」，不引额外依赖。"""
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = pdf_document(payload, chart_png)
    _, page_w, page_h, margin, paint_w, paint_h = _pdf_setup(doc, chart_png)

    writer = QPdfWriter(str(out))
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Millimeter)
    writer.setResolution(150)
    writer.setTitle("整站审计验收报告")
    writer.setCreator("IndexChecker")

    total = doc.pageCount()
    painter = QPainter(writer)
    for i in range(total):
        if i:
            writer.newPage()
        _paint_page(painter, doc, i, paint_w, paint_h, total)
    painter.end()
    return out


def pdf_page_images(payload: dict[str, Any], chart_png: str | Path | None = None,
                    limit: int = 1) -> list:
    """把 PDF 前几页渲染成图片（与导出走同一套分页与页脚绘制），用于预览和自检。"""
    from PySide6.QtGui import QColor, QImage, QPainter

    doc = pdf_document(payload, chart_png)
    _, page_w, page_h, margin, paint_w, paint_h = _pdf_setup(doc, chart_png)
    total = doc.pageCount()
    images = []
    for i in range(min(limit, total)):
        image = QImage(page_w, page_h, QImage.Format_ARGB32)
        image.fill(QColor("#FFFFFF"))
        painter = QPainter(image)
        painter.translate(margin, margin)
        _paint_page(painter, doc, i, paint_w, paint_h, total)
        painter.end()
        images.append(image)
    return images


def export_docx(payload: dict[str, Any], path: str | Path,
               chart_png: str | Path | None = None) -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    if chart_png:
        payload = {**payload, "_chart_png": str(chart_png)}
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)
    style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "微软雅黑")

    run = payload["run"]
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head = title.add_run("整站审计验收报告")
    head.bold = True
    head.font.size = Pt(20)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run(f"{run['site']} · 抓取于 {run['started_at']}").font.size = Pt(9)

    stats = payload["stats"]
    sev = payload["severity"]
    rows = [
        ("站点", run["site"]),
        ("本次抓取", f"#{run['id']} · {run['started_at']}"),
        ("状态", "已完成" if run["status"] == "done" else run["status"]),
        ("抓取 URL", str(stats.get("urls", 0))),
        ("问题总数", f"{stats.get('issues', 0)}（高 {sev['high']} / 中 {sev['mid']} / 低 {sev['low']}）"),
        ("错误页", str(stats.get("errors", 0))),
        ("平均响应", f"{stats.get('avg_ms', 0)} ms"),
        ("对比基准", f"#{payload['base_run_id']}" if payload["base_run_id"] else "首次抓取，无对比"),
    ]
    table = doc.add_table(rows=0, cols=2)
    table.style = "Light Grid Accent 1"
    for key, value in rows:
        cells = table.add_row().cells
        cells[0].text = key
        cells[1].text = value
    for row in table.rows:
        row.cells[0].paragraphs[0].runs[0].bold = True

    doc.add_paragraph()
    doc.add_heading("结论", level=2)
    doc.add_paragraph(headline(payload))

    points = payload["trend"]["points"]
    if len(points) > 1:
        doc.add_heading("最近抓取趋势", level=2)
        chart_png = payload.get("_chart_png")
        if chart_png and Path(chart_png).exists():
            doc.add_picture(str(chart_png), width=Inches(6.2))
        t = doc.add_table(rows=1, cols=4)
        t.style = "Light Grid Accent 1"
        for cell, text in zip(t.rows[0].cells, ("抓取", "时间", "问题数", "高风险")):
            cell.text = text
        for p in points:
            cells = t.add_row().cells
            cells[0].text = f"#{p['run_id']}"
            cells[1].text = p["started_at"][5:16]
            cells[2].text = str(p["issues"])
            cells[3].text = str(p["high"])

    fixed = payload.get("fixed") or []
    if fixed:
        doc.add_heading("本轮已修复", level=2)
        t = doc.add_table(rows=1, cols=4)
        t.style = "Light Grid Accent 1"
        for cell, text in zip(t.rows[0].cells, ("规则", "级别", "涉及页面", "页面地址")):
            cell.text = text
        for item in fixed:
            cells = t.add_row().cells
            cells[0].text = item["kind"]
            cells[1].text = item["severity"]
            cells[2].text = str(item["pages"])
            cells[3].text = "\n".join(item["urls"][:3]) + (" …" if len(item["urls"]) > 3 else "")

    todo = payload.get("todo") or []
    if todo:
        doc.add_heading("待办 Top %d" % len(todo), level=2)
        t = doc.add_table(rows=1, cols=5)
        t.style = "Light Grid Accent 1"
        for cell, text in zip(t.rows[0].cells, ("#", "规则", "级别", "影响页", "建议动作")):
            cell.text = text
        for row in todo:
            cells = t.add_row().cells
            cells[0].text = str(row["rank"])
            cells[1].text = row["kind"]
            cells[2].text = row["severity"]
            cells[3].text = str(row["pages"])
            cells[4].text = row["action"]

    doc.add_paragraph()
    note = doc.add_paragraph()
    note_run = note.add_run(
        f"口径：本轮命中 {payload['totals'].get('kinds', 0)} 类共 "
        f"{payload['totals'].get('issues', 0)} 条问题，"
        f"修复建议优先取 Screaming Frog 语言包官方文案；"
        f"数据来自本机抓取，生成于 {payload['generated_at']}。")
    note_run.font.size = Pt(9)
    note_run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out

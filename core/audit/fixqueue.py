"""修复队列：把 audit_issues 按「影响页数 × 严重度」排成一份可执行的待办。

修复建议优先取 SF 语言包里的官方文案（``sf_help.help_for``），语言包没收录的
（本项目自建的规则）走 ``FIX_HINTS`` 的手写一句话动作。
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .rules import KIND_LEVEL, SEV_HIGH, SEV_LOW, SEV_MID
from .sf_help import help_for
from .store import AuditStore

WEIGHT = {SEV_HIGH: 3, SEV_MID: 2, SEV_LOW: 1}

CATEGORIES = ("国际化", "链接", "标题与描述", "移动与渲染", "索引", "无障碍",
              "结构化与社交", "图片与资源", "安全与响应头", "内容", "抓取与状态",
              "站点结构", "其他")

# 顺序即优先级：先命中的先归类（「内链指向 404」应算链接，不算状态码）
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("国际化", ("hreflang", "语言", "lang")),
    ("链接", ("锚文本", "内链", "外链", "链接", "分页", "孤岛", "深度", "指向跳转")),
    ("标题与描述", ("标题", "描述", "H1", "H2", "像素")),
    ("移动与渲染", ("视口", "viewport", "移动", "渲染", "JS 报错", "JS 改写")),
    ("无障碍", ("axe", "无障碍", "表单控件", "iframe", "按钮")),
    ("索引", ("canonical", "索引", "noindex", "nofollow", "noarchive", "AMP")),
    ("结构化与社交", ("结构化", "OG", "X 卡片", "微数据", "schema")),
    ("图片与资源", ("图片", "alt", "体积", "CSS", "JS")),
    ("安全与响应头", ("HTTPS", "CSP", "Referrer", "X-", "表单", "安全", "跨域")),
    ("内容", ("内容", "重复", "正文", "词", "可读", "拼写", "渲染")),
    ("抓取与状态", ("状态码", "跳转", "404", "5xx", "4xx", "响应", "抓取",
                    "robots", "限流", "无响应", "软 404", "PDF")),
    ("站点结构", ("Sitemap", "目录", "URL", "DOCTYPE", "doctype", "head", "body")),
)

# 语言包没收录的规则（本项目自建或改写过的），给一句话最小动作
FIX_HINTS: dict[str, str] = {
    "Canonical 链": "检查 canonical 是否互相指向或串成 2 跳以上，统一收敛到一个自指的最终页。",
    "hreflang 缺少返回链接": "在目标语言页补一条指回本页的 hreflang，双向确认才生效。",
    "hreflang 重复条目": "同一语言代码只保留一条 hreflang，删掉重复声明。",
    "hreflang 代码错误": "语言代码用小写 ISO 639-1（如 fr），地区用大写 ISO 3166-1（如 FR），不要自造。",
    "hreflang 缺自引用": "每个语言版本都要在自身 head 里声明自己那条 hreflang。",
    "hreflang 只有自引用": "自引用之外还要列出其它语言版本，否则集群不成立。",
    "hreflang 缺 x-default": "在多语言组里补一条 x-default 指向默认/选择页。",
    "hreflang 目标非 200": "把 hreflang 指向的 URL 修成可直接返回 200，或改指最终地址。",
    "hreflang 返回页 noindex": "确认页能被索引，去掉 noindex 或改指可索引版本。",
    "hreflang 返回页非 canonical": "确认页的 canonical 要指向自己，不能指向别的语言版本。",
    "hreflang 目标未链接": "在页面上补一个指向该语言版本的 <a> 入口，光声明不链接等于没做。",
    "hreflang 确认页不一致": "统一两边声明的语言代码，让本页与确认页对同一对 URL 说法一致。",
    "hreflang 在 head 外": "把 hreflang 的 link 标签移进 <head>，否则搜索引擎忽略。",
    "hreflang 与 lang 不符": "让 <html lang> 与自引用那条 hreflang 的语言代码一致。",
    "登录状态未生效": "检查登录表单字段名与 Cookie 作用域，确认抓取时 Cookie 被带到目标页。",
    "内链指向 404": "把这些内链改成最终有效地址或直接删掉，别让权重流向死链。",
    "链接指向跳转页": "内链直接写最终 URL，省掉一次 3xx 跳转。",
    "canonical 指向跳转页": "canonical 写最终 200 地址，不要写会跳转的中间地址。",
    "重定向链过长": "把多跳跳转合并成一次 301，内链直接指向终点。",
    "doctype/html 异常": "补标准 <!DOCTYPE html> 与唯一 <html> 根元素。",
    "分页缺页": "补齐断掉的页码，或让 rel=next 直接跳到存在的下一页。",
    "分页 canonical 指向其他页": "分页页 canonical 指向自身（第 1 页除外，可指向列表主页）。",
    "分页参数风格不一致": "同一组分页统一用 ?page=N 或 /page/N，别混用。",
    "AMP 状态码异常": "AMP 页要能直接返回 200，不能靠跳转或错误页承载。",
    "AMP 页面不可索引": "去掉 AMP 页上的 noindex，或让它 canonical 到可索引的 HTML 版本。",
    "H1 过长": "把 H1 压到 70 个字符以内，只留主关键词与品牌。",
    "H2 过长": "把 H2 压到 70 个字符以内，拆成两个小节标题。",
    "图片 Alt 文本过长": "Alt 压到 100 字符以内，描述图片内容而不是堆关键词。",
    "非描述性锚文本": "把「点击这里 / read more」改成能说明目标页内容的锚文本。",
    "锚文本过度集中": "给同一目标页换几种描述性锚文本，别全站用同一个词。",
    "锚文本全是通用词": "至少让一部分内链使用含目标关键词的描述性锚文本。",
    "图片体积过大": "压缩到 100KB 以内，优先转 WebP/AVIF 并按容器尺寸输出。",
    "Canonical 缺失": "给重要页面补自指 canonical，避免参数与大小写变体分散权重。",
    "页面 JS 报错": "在控制台复现该报错并修掉，渲染失败会连带影响标题与正文抓取。",
    "孤岛页面": "从相关页面加入口链到该页，或从 Sitemap 里移除。",
    "内链深度过深": "把该页提到 3 次点击以内，从栏目页或相关页加直链。",
    "非 HTTPS": "全站切 HTTPS，并把 HTTP 统一 301 到 HTTPS 版本。",
    "响应过慢": "排查 TTFB：加缓存、减少后端查询、必要时上 CDN。",
    "目录层级过深": "压平 URL 目录层级，重要页面控制在 3 层以内。",
    "外链 JS 过多": "合并/延迟加载第三方脚本，非必要的外链 JS 直接去掉。",
    "外链 CSS 过多": "合并外链样式表，首屏关键 CSS 内联。",
    "PDF 页面（无 HTML 版本）": "为重要 PDF 提供 HTML 版本，PDF 只作为下载补充。",
    "抓取被限流（429/503）": "降低并发与请求频率，必要时加请求间隔后重抓。",
    "axe 无障碍违规": "按 axe 报告逐条修：补 alt、补 label、提高对比度、修正 ARIA 角色。",
    "noarchive 指令": "确认是否真要禁止快照；不需要就去掉 noarchive。",
    "重复 H1": "每个页面只保留一个 H1，其余降级为 H2。",
    "重复 H2": "同一页里相同的 H2 合并或改写，避免结构重复。",
    "H1 不是首个标题": "把 H1 移到正文最前面，标题顺序按 h1→h2→h3 排。",
    "head 不是首元素": "把 <head> 放到 <html> 下的第一个位置，<body> 在其后。",
    "表单 action 指向 HTTP": "把表单 action 改成 HTTPS，避免明文提交。",
    "内部搜索结果页": "站内搜索结果页加 noindex，并从内链与 Sitemap 中排除。",
    "内容类型不符": "让响应的 Content-Type 与实际字节一致（PDF 别声明成 text/html）。",
    "head 内非法元素": "把 div/p/img 之类元素移出 <head>，head 只放元数据。",
    "标题仅渲染后出现": "把标题改成服务端输出，别只靠 JS 注入。",
    "标题被 JS 改写": "确认最终标题以服务端渲染版本为准，避免爬虫与用户看到两个标题。",
    "描述仅渲染后出现": "描述改由服务端输出，保证原始 HTML 里就有 meta description。",
    "H1 仅渲染后出现": "H1 改由服务端输出，别等 JS 执行后才插入。",
    "H1 被 JS 改写": "统一服务端与前端渲染的 H1，避免两套文案。",
    "canonical 仅渲染后出现": "canonical 直接写在服务端 HTML 的 head 里。",
    "canonical 渲染前后不一致": "只保留一个 canonical，服务端与前端渲染结果必须相同。",
    "noindex 仅原始 HTML": "确认 noindex 是否该保留；前后不一致会让索引行为不可预测。",
    "nofollow 仅原始 HTML": "统一 nofollow 的输出来源，别让渲染后丢掉该属性。",
    "缺少 meta viewport": "在 <head> 加 <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">。",
    "缺少 meta charset": "把 <meta charset=\"utf-8\"> 放到 <head> 的第一个子元素位置。",
    "标题像素宽度过长": "按 561px 截断重写标题，把关键词放前 30 个字符内。",
    "描述像素宽度过长": "按 985px 截断重写描述，保留完整句子并前置卖点。",
}


def category_of(kind: str) -> str:
    text = kind.lower()
    for name, keys in _CATEGORY_RULES:
        if any(k.lower() in text for k in keys):
            return name
    return "其他"


def action_for(kind: str, detail: str = "") -> tuple[str, str]:
    """返回 (动作, 来源)。来源 = sf（语言包官方建议）或 ours（本项目手写）。"""
    hint = FIX_HINTS.get(kind)
    if hint:
        return hint, "ours"
    advice = help_for(kind)[1]
    if advice:
        return advice, "sf"
    return (detail or f"按清单里的样例页逐条核对「{kind}」的判定条件并修复。"), "auto"


def build(store: AuditStore, run_id: int) -> dict[str, Any]:
    conn = store.conn
    total_pages = int(conn.execute(
        "SELECT COUNT(*) FROM audit_pages WHERE run_id=?", (run_id,)).fetchone()[0])
    agg: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
            "SELECT kind, severity, detail, url FROM audit_issues "
            "WHERE run_id=? ORDER BY kind, url", (run_id,)):
        item = agg.setdefault(row["kind"], {"kind": row["kind"], "severity": row["severity"],
                                            "pages": 0, "urls": [], "detail": row["detail"] or ""})
        item["pages"] += 1
        if len(item["urls"]) < 3 and row["url"] not in item["urls"]:
            item["urls"].append(row["url"])

    rows = []
    for item in agg.values():
        severity = item["severity"] if item["severity"] in WEIGHT else KIND_LEVEL.get(item["kind"], SEV_LOW)
        weight = WEIGHT.get(severity, 1)
        action, source = action_for(item["kind"], item["detail"])
        rows.append({
            "kind": item["kind"],
            "category": category_of(item["kind"]),
            "severity": severity,
            "weight": weight,
            "pages": item["pages"],
            "score": item["pages"] * weight,
            "share": round(item["pages"] / total_pages, 3) if total_pages else 0.0,
            "sample": item["urls"],
            "action": action,
            "source": source,
        })
    # 先按严重度分档（高 → 中 → 低），同档再按「影响页数 × 权重」排序；
    # 避免 200 页的低危项压过 7 页的高危项，导致 Top 清单看不出真正先修什么。
    rows.sort(key=lambda r: (-r["weight"], -r["score"], -r["share"], r["kind"]))
    for index, row in enumerate(rows, 1):
        row["rank"] = index

    totals = {
        "pages": total_pages,
        "issues": sum(r["pages"] for r in rows),
        "kinds": len(rows),
        "high": sum(1 for r in rows if r["severity"] == SEV_HIGH),
        "mid": sum(1 for r in rows if r["severity"] == SEV_MID),
        "low": sum(1 for r in rows if r["severity"] == SEV_LOW),
        "score": sum(r["score"] for r in rows),
        "sf": sum(1 for r in rows if r["source"] == "sf"),
    }
    return {"rows": rows, "totals": totals}


def export_csv(payload: dict[str, Any], path: str | Path) -> int:
    rows = payload["rows"]
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["排名", "规则", "分类", "级别", "影响页数", "占全站", "优先级", "最小动作", "样例页"])
        for r in rows:
            writer.writerow([r["rank"], r["kind"], r["category"], r["severity"], r["pages"],
                             f"{round(r['share'] * 100)}%", r["score"], r["action"],
                             r["sample"][0] if r["sample"] else ""])
    return len(rows)


def markdown(payload: dict[str, Any], limit: int = 30) -> str:
    rows = payload["rows"][:limit]
    t = payload["totals"]
    lines = [f"# 修复队列（{t['kinds']} 类 / {t['issues']} 条 / 总优先级 {t['score']}）", ""]
    for r in rows:
        lines.append(f"- [ ] **#{r['rank']} {r['kind']}**（{r['severity']}，影响 {r['pages']} 页）"
                     f"：{r['action']}")
    lines.append("")
    lines.append(f"（共 {len(rows)} 条，按优先级排序）")
    return "\n".join(lines)

# ---- 与历史抓取对比（v6.21）----

STATUS_FIXED = "已修复"
STATUS_NEW = "新增"
STATUS_WORSE = "变多"
STATUS_SAME = "仍存在"
STATUS_BETTER = "已减少"
_STATUS_ORDER = {STATUS_WORSE: 0, STATUS_NEW: 1, STATUS_SAME: 2, STATUS_BETTER: 3, STATUS_FIXED: 4}


def run_site(store: AuditStore, run_id: int) -> str:
    row = store.conn.execute("SELECT site FROM audit_runs WHERE id=?", (run_id,)).fetchone()
    return (row["site"] if row else "") or ""


def recent_runs(store: AuditStore, run_id: int, limit: int = 5) -> list[dict[str, Any]]:
    """同一站点、不晚于当前这次抓取的最近 limit 次运行（含本次），按时间升序。"""
    site = run_site(store, run_id)
    rows = store.conn.execute(
        "SELECT id, started_at FROM audit_runs WHERE site=? AND id<=? "
        "ORDER BY id DESC LIMIT ?", (site, run_id, limit)).fetchall()
    out = []
    for r in reversed(rows):
        issues = store.conn.execute(
            "SELECT COUNT(*) FROM audit_issues WHERE run_id=?", (r["id"],)).fetchone()[0]
        pages = store.conn.execute(
            "SELECT COUNT(*) FROM audit_pages WHERE run_id=?", (r["id"],)).fetchone()[0]
        out.append({"run_id": int(r["id"]), "started_at": r["started_at"],
                    "issues": int(issues), "pages": int(pages)})
    return out


def _kind_counts(store: AuditStore, run_id: int) -> dict[str, int]:
    return {r["kind"]: int(r["pages"]) for r in store.conn.execute(
        "SELECT kind, COUNT(*) AS pages FROM audit_issues WHERE run_id=? GROUP BY kind",
        (run_id,))}


def diff(store: AuditStore, run_id: int, base_run_id: int) -> dict[str, Any]:
    """当前抓取与指定历史抓取按规则类型做差。"""
    cur = _kind_counts(store, run_id)
    old = _kind_counts(store, base_run_id)
    rows = []
    for kind in set(cur) | set(old):
        now, before = cur.get(kind, 0), old.get(kind, 0)
        if before and not now:
            status = STATUS_FIXED
        elif now and not before:
            status = STATUS_NEW
        elif now > before:
            status = STATUS_WORSE
        elif now < before:
            status = STATUS_BETTER
        else:
            status = STATUS_SAME
        severity = KIND_LEVEL.get(kind, SEV_LOW)
        action, source = action_for(kind) if status != STATUS_FIXED else ("", "")
        rows.append({
            "kind": kind, "category": category_of(kind), "severity": severity,
            "before": before, "now": now, "delta": now - before, "status": status,
            "score": now * WEIGHT.get(severity, 1), "action": action, "source": source,
        })
    rows.sort(key=lambda r: (_STATUS_ORDER.get(r["status"], 9), -r["score"],
                             -r["delta"], r["kind"]))

    totals = {
        "fixed": sum(1 for r in rows if r["status"] == STATUS_FIXED),
        "new": sum(1 for r in rows if r["status"] == STATUS_NEW),
        "worse": sum(1 for r in rows if r["status"] == STATUS_WORSE),
        "same": sum(1 for r in rows if r["status"] == STATUS_SAME),
        "better": sum(1 for r in rows if r["status"] == STATUS_BETTER),
        "issues_before": sum(old.values()),
        "issues_now": sum(cur.values()),
    }
    return {"rows": rows, "totals": totals, "base_run_id": int(base_run_id),
            "run_id": int(run_id)}


def diff_pages(store: AuditStore, run_id: int, base_run_id: int,
               kind: str) -> dict[str, Any]:
    """某一类问题在两次抓取之间的页面级去向。"""
    def rows(rid: int) -> dict[str, str]:
        cur = store.conn.execute(
            "SELECT url, detail FROM audit_issues WHERE run_id=? AND kind=?",
            (rid, kind))
        return {r["url"]: (r["detail"] or "") for r in cur}

    old, cur = rows(base_run_id), rows(run_id)
    fixed = [{"url": u, "detail": old[u]} for u in old if u not in cur]
    new = [{"url": u, "detail": cur[u]} for u in cur if u not in old]
    stayed = [{"url": u, "detail": cur[u]} for u in cur if u in old]
    for group in (fixed, new, stayed):
        group.sort(key=lambda d: d["url"])
    return {"kind": kind, "before": len(old), "now": len(cur),
            "fixed": fixed, "new": new, "stayed": stayed}


def diff_csv(payload: dict[str, Any], path: str | Path) -> int:
    rows = payload["rows"]
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["状态", "规则", "分类", "级别", "上次条数", "本次条数", "增减", "最小动作"])
        for r in rows:
            writer.writerow([r["status"], r["kind"], r["category"], r["severity"],
                             r["before"], r["now"], f"{r['delta']:+d}" if r["delta"] else "0",
                             r["action"]])
    return len(rows)

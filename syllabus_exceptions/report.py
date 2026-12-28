"""Self-contained print-friendly HTML. No scripts, URLs or external fonts."""

import csv
import io
import unicodedata
from collections import Counter
from datetime import datetime
from html import escape

from .models import Change

CSV_HEADER = [
    "uid",
    "source_date",
    "action",
    "start",
    "end",
    "new_start",
    "new_end",
    "reason",
    "note",
]


def _csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    text = "".join(
        char for char in text if unicodedata.category(char) not in {"Cc", "Cf"}
    )
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def render_changes_csv(changes: list[Change]) -> bytes:
    """Render a UTF-8 BOM CSV with neutralized spreadsheet formulas."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for item in changes:
        rule = item.rule
        source = rule.source.isoformat() if rule and rule.source else ""
        makeup = rule.makeup.isoformat() if rule and rule.makeup else ""
        start = item.start.isoformat() if item.start is not None else source
        new_start = item.new_start.isoformat() if item.new_start is not None else makeup
        writer.writerow([
            _csv_cell(item.uid),
            _csv_cell(source),
            _csv_cell(item.action),
            _csv_cell(start),
            _csv_cell(item.end.isoformat() if item.end is not None else ""),
            _csv_cell(new_start),
            _csv_cell(item.new_end.isoformat() if item.new_end is not None else ""),
            _csv_cell(rule.reason if rule else ""),
            _csv_cell(item.note),
        ])
    return buffer.getvalue().encode("utf-8-sig")

LABELS = {
    "move": "Move · 补课",
    "cancel": "Cancel · 停课",
    "review": "Review · 待确认",
    "skip": "Skip · 跳过",
}


def span(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "—"
    fmt = "%H:%M:%S" if start.second or end.second else "%H:%M"
    suffix = "" if start.date() == end.date() else f"{end.date()} "
    offset = start.strftime("%z")
    offset = f"UTC{offset[:3]}:{offset[3:]}"
    if end.utcoffset() != start.utcoffset():
        offset += " → " + end.strftime("UTC%z")
    return (
        f"<strong>{start.date()}</strong><br>{start:{fmt}} – {suffix}{end:{fmt}}"
        f"<small>{offset}</small>"
    )


def row(item: Change) -> str:
    rule = item.rule
    name = escape(
        item.title
        or ("No matching class · 未匹配课程" if item.action == "skip" else "(untitled)")
    )
    old = span(item.start, item.end)
    if item.start is None and rule:
        old = str(rule.source)
    new = span(item.new_start, item.new_end)
    if item.new_start is None and rule and rule.makeup:
        new = f"{rule.makeup}<small>Requested · 计划日期</small>"
    if item.action == "cancel":
        new = "No class · 停课"
    note = escape(item.note)
    if rule and rule.reason:
        note = f"<b>{escape(rule.reason)}</b> {note}"
    identity = ""
    if item.uid:
        identity = f"<details><summary>UID</summary><code>{escape(item.uid)}</code></details>"
    return f"""<article class="{item.action}">
    <div><span class="tag">{LABELS[item.action]}</span><h3>{name}</h3>{identity}</div>
    <div><small class="mobile">Original · 原时间</small>{old}</div>
    <div><small class="mobile">Proposed · 变更后</small>{new}</div>
    <div class="note">{note or "—"}</div></article>"""


def render_summary(changes: list[Change]) -> str:
    """Render an escaped Markdown table for the same transaction bundle."""

    def cell(value: object) -> str:
        text = escape(str(value), quote=True)
        return " ".join(text.split()).replace("|", "&#124;")

    lines = [
        "# 课表例外摘要 / Class changes summary",
        "",
        "| Source | Makeup / action | Class | Note & reason |",
        "| --- | --- | --- | --- |",
    ]
    ordered = sorted(
        changes, key=lambda c: (str(c.rule.source) if c.rule else "", str(c.start), c.title)
    )
    for item in ordered:
        rule = item.rule
        source = rule.source.isoformat() if rule and rule.source else ""
        makeup = (
            rule.makeup.isoformat()
            if rule and rule.makeup
            else ("cancel / 停课" if item.action == "cancel" else item.action)
        )
        note = f"{rule.reason} {item.note}".strip() if rule else item.note
        title = item.title or "(untitled)"
        lines.append(
            f"| {cell(source)} | {cell(makeup)} | {cell(title)} | {cell(note)} |"
        )
    if not ordered:
        lines.append("| — | — | No changes | — |")
    lines.extend([
        "",
        "Review 项仍需人工核对；本摘要不会放宽 exceptions.ics 的导出条件。",
    ])
    return "\n".join(lines) + "\n"


def render(changes: list[Change], zone: str, emitted: bool) -> str:
    counts = Counter(c.action for c in changes)
    cards = "".join(
        f'<div class="{key}"><em>{counts[key]}</em>{label}</div>'
        for key, label in LABELS.items()
    )
    body = "".join(
        row(c)
        for c in sorted(
            changes, key=lambda c: (str(c.rule.source) if c.rule else "", str(c.start), c.title)
        )
    )
    if emitted:
        status = "exceptions.ics · Moves and cancellations only · 仅导出补课和停课"
    else:
        status = "No ICS written · 未写入 ICS"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Class changes · 课表例外单</title><style>{STYLE}</style></head>
<body><main>
<header><div>SYLLABUS EXCEPTIONS</div><div>{escape(zone)}</div></header>
<h1>Class changes <span lang="zh-CN">课表例外单</span></h1>
<p>Campus time · 按校区时间显示</p>
<section aria-label="Totals">{cards}</section>
<aside><b>{status}</b><br>Check review items by hand. Test any import on a copy of the original series.
<br>待确认项请手动处理。请先用原课表副本测试，普通导入可能忽略例外或产生重复。</aside>
<div class="head"><div>Class · 课程</div><div>Original · 原时间</div>
<div>Proposed · 变更后</div><div>Reason · 原因</div></div>
{body}
<footer>Local report · 文件含课程信息，请妥善保管</footer></main></body></html>"""


STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f6f6f1;color:#192f34;font:16px/1.55 system-ui,sans-serif}
main{margin:auto;padding:36px 5vw;max-width:1250px}
header,footer,.head,small,summary,p{font-size:13px;color:#53666b}
header{display:flex;gap:1rem;justify-content:space-between;border-bottom:2px solid #214641;
    padding-bottom:14px;font-weight:650;letter-spacing:.06em;overflow-wrap:anywhere}
h1{font-size:clamp(27px,4vw,46px);line-height:1.25;letter-spacing:-.035em;margin:32px 0 0}
h1 span{font-size:.7em;color:#427168;display:inline-block}
p{margin:6px 0 18px}
section{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
.move{--ink:#12654f;--tint:#ddf1e6}
.cancel{--ink:#8d3941;--tint:#f9e6e3}
.review{--ink:#814900;--tint:#ffedcb}
.skip{--ink:#49586c;--tint:#e7ebf1}
section div,.tag{background:var(--tint);color:var(--ink);font-size:14px;font-weight:600}
section div{padding:14px 20px;border-radius:12px}
em{display:block;font-size:32px;font-style:normal;font-variant-numeric:tabular-nums}
aside{font-size:14px;margin:20px 0 26px;border-left:3px solid #348772;padding:4px 15px}
article,.head{display:grid;grid-template-columns:1.3fr 1fr 1fr 1.15fr;gap:18px;
    padding:18px 20px;overflow-wrap:anywhere;break-inside:avoid}
.head{padding-block:9px;font-weight:650}
article{border:1px solid #dce2de;background:white;border-radius:12px;margin-bottom:9px;
    font-size:15px;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:2px 8px;border-radius:5px;font-size:12px}
h3{margin:5px 0;font-size:17px}
summary{cursor:pointer;width:max-content}
small,.note b{display:block}
code{font-size:12px}
.note{font-size:14px}
.mobile{display:none}
footer{margin:24px 0}
@media(max-width:780px){
    main{padding:22px 4vw}section,article{grid-template-columns:repeat(2,minmax(0,1fr))}
    section div{padding:10px 14px}.head{display:none}.mobile{display:block}
    article div:first-child,.note{grid-column:1/-1}article{gap:12px;padding:15px}
}
@media print{body{background:white}main{padding:0}.tag,section div{border:1px solid}
    header,aside,h1,section,.head{break-after:avoid}summary{display:none}}
"""

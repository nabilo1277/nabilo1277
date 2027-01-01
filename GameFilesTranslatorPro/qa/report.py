#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تصدير تقرير فحص الجودة — HTML / CSV / JSON / Markdown.
لا اعتماد على مكتبات خارجية. الـHTML مكتفٍ بذاته (CSS مضمّن)
ليُفتح في أي متصفّح أو في معاينة داخل التطبيق.
"""

from __future__ import annotations

import csv
import html
import io
from datetime import datetime

from .models import QAReport, category_ar


# ══════════════════════════════════════════════════════════════════
#  مساعدات
# ══════════════════════════════════════════════════════════════════

def _grade_color(score: int) -> str:
    if score >= 94:
        return "#34d399"
    if score >= 85:
        return "#a3e635"
    if score >= 72:
        return "#fbbf24"
    if score >= 60:
        return "#fb923c"
    return "#f87171"


def _stamp(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _e(text: str, limit: int = 300) -> str:
    text = (text or "").replace("\n", "\\n")
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return html.escape(text)


# ══════════════════════════════════════════════════════════════════
#  JSON
# ══════════════════════════════════════════════════════════════════

def to_json(report: QAReport) -> str:
    return report.to_json()


# ══════════════════════════════════════════════════════════════════
#  CSV (BOM ليفتح صحيحاً في Excel العربي)
# ══════════════════════════════════════════════════════════════════

def to_csv(report: QAReport) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["#", "الخطورة", "القاعدة", "التصنيف", "المفتاح",
                "النص الأصلي", "الترجمة", "الوصف", "قابل للإصلاح"])
    for n, i in enumerate(report.sorted_issues(), 1):
        w.writerow([n, i.severity.ar, f"{i.rule_id} {i.rule_name}",
                    category_ar(i.category), i.key,
                    i.source, i.target, i.message,
                    "نعم" if i.fixable else "لا"])
    return "\ufeff" + buf.getvalue()


# ══════════════════════════════════════════════════════════════════
#  Markdown
# ══════════════════════════════════════════════════════════════════

def to_markdown(report: QAReport, max_rows: int = 500) -> str:
    lines = [
        f"# تقرير فحص الجودة — {report.file_name or 'بدون ملف'}",
        "",
        f"- **التاريخ:** {_stamp(report.timestamp)}",
        f"- **الإصدار:** {report.app_version or '—'}",
        f"- **الدرجة:** {report.score}/100 ({report.grade}) — {report.verdict_ar}",
        f"- **الأسطر المفحوصة:** {report.entries_checked} من {report.entries_total}",
        f"- **أخطاء / تحذيرات / معلومات:** {report.errors} / {report.warnings} / {report.infos}",
        f"- **أسطر نظيفة:** {report.entries_clean} — نسبة السلامة {report.pass_rate}%",
        f"- **مدة الفحص:** {report.duration_ms} ms",
        *([f"- ⚠️ **مُقتطع:** عُرضت أول {report.total} مشكلة فقط (سقف الأداء)؛ "
           f"الدرجة محسوبة على كل الأسطر."] if report.truncated else []),
        "",
        "## التوزيع حسب التصنيف",
        "",
        "| التصنيف | العدد |",
        "|---|---|",
    ]
    for cat, n in report.by_category().items():
        lines.append(f"| {category_ar(cat)} | {n} |")

    lines += ["", "## المشاكل", "",
              "| # | الخطورة | القاعدة | المفتاح | الأصل | الترجمة | الوصف |",
              "|---|---|---|---|---|---|---|"]
    for n, i in enumerate(report.sorted_issues()[:max_rows], 1):
        cells = [str(n), i.severity.ar, f"{i.rule_id} {i.rule_name}",
                 i.key, i.source, i.target, i.message]
        cells = [c.replace("|", "\\|").replace("\n", "\\n")[:120] for c in cells]
        lines.append("| " + " | ".join(cells) + " |")
    if report.total > max_rows:
        lines.append(f"\n_… و{report.total - max_rows} مشكلة أخرى (انظر CSV/JSON)._")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
#  HTML
# ══════════════════════════════════════════════════════════════════

def to_html(report: QAReport, max_rows: int = 5000) -> str:
    color = _grade_color(report.score)
    cats = report.by_category()
    total_for_bars = max(cats.values()) if cats else 1

    cards = [
        ("الدرجة", f"{report.score}<small>/100</small>", color),
        ("التقدير", report.grade, color),
        ("أخطاء", str(report.errors), "#f87171"),
        ("تحذيرات", str(report.warnings), "#fbbf24"),
        ("معلومات", str(report.infos), "#5ac8ff"),
        ("نسبة السلامة", f"{report.pass_rate}<small>%</small>", "#a3e635"),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="cval" style="color:{c}">{v}</div>'
        f'<div class="clbl">{html.escape(k)}</div></div>' for k, v, c in cards
    )

    bars_html = "".join(
        f'<div class="barrow"><span class="barlbl">{html.escape(category_ar(cat))}</span>'
        f'<span class="bar"><i style="width:{max(3, int(n / total_for_bars * 100))}%"></i></span>'
        f'<span class="barnum">{n}</span></div>'
        for cat, n in cats.items()
    )

    rows = []
    for n, i in enumerate(report.sorted_issues()[:max_rows], 1):
        rows.append(f"""
        <tr class="s{int(i.severity)}">
          <td class="num">{n}</td>
          <td><span class="sev" style="background:{i.severity.color}1f;color:{i.severity.color};
               border-color:{i.severity.color}55">{i.severity.ar}</span></td>
          <td><b>{html.escape(i.rule_name)}</b><div class="rid">{i.rule_id}</div></td>
          <td class="key">{_e(i.key, 60)}</td>
          <td class="src">{_e(i.source, 160)}</td>
          <td class="tgt">{_e(i.target, 160)}</td>
          <td class="msg">{_e(i.message, 200)}</td>
        </tr>""")

    more = (f'<p class="note">عُرض {max_rows} من {report.total} مشكلة — '
            f'استخدم CSV أو JSON للقائمة الكاملة.</p>'
            if report.total > max_rows else "")

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>تقرير فحص الجودة — {html.escape(report.file_name or '')}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:28px 22px; background:#0f1117; color:#e6e9ef;
         font-family:"Segoe UI",Tahoma,"Noto Sans Arabic",sans-serif; }}
  .wrap {{ max-width:1180px; margin:0 auto; }}
  header {{ display:flex; flex-wrap:wrap; align-items:flex-end; gap:14px;
           border-bottom:1px solid #262b36; padding-bottom:16px; margin-bottom:22px; }}
  h1 {{ font-size:21px; margin:0; font-weight:600; }}
  .sub {{ color:#8b93a7; font-size:12.5px; line-height:1.9; }}
  .verdict {{ margin-inline-start:auto; text-align:center; padding:10px 20px;
             border-radius:12px; background:{color}14; border:1px solid {color}44; }}
  .verdict b {{ display:block; font-size:26px; color:{color}; }}
  .verdict span {{ font-size:12px; color:#9aa3b8; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(132px,1fr));
           gap:12px; margin-bottom:24px; }}
  .card {{ background:#161a22; border:1px solid #242a36; border-radius:10px;
          padding:14px 12px; text-align:center; }}
  .cval {{ font-size:23px; font-weight:700; }}
  .cval small {{ font-size:12px; color:#7b8499; font-weight:400; }}
  .clbl {{ font-size:12px; color:#8b93a7; margin-top:4px; }}
  h2 {{ font-size:15px; color:#a7b0c4; font-weight:600; margin:26px 0 12px; }}
  .barrow {{ display:flex; align-items:center; gap:12px; margin-bottom:8px; font-size:12.5px; }}
  .barlbl {{ width:150px; color:#9aa3b8; }}
  .bar {{ flex:1; height:9px; background:#1b202a; border-radius:99px; overflow:hidden; }}
  .bar i {{ display:block; height:100%; background:linear-gradient(90deg,#3b82f6,#8b5cf6); }}
  .barnum {{ width:44px; text-align:left; color:#6f7891; font-variant-numeric:tabular-nums; }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; background:#131720;
          border:1px solid #242a36; border-radius:10px; overflow:hidden; }}
  th {{ background:#181d27; color:#9fb0cc; text-align:right; padding:9px 10px;
       font-weight:600; font-size:11.5px; border-bottom:1px solid #262b36; }}
  td {{ padding:8px 10px; border-bottom:1px solid #1c2130; vertical-align:top; }}
  tr:last-child td {{ border-bottom:none; }}
  tr:hover td {{ background:#171c26; }}
  .num {{ color:#5c6579; width:38px; font-variant-numeric:tabular-nums; }}
  .rid {{ color:#5c6579; font-size:10.5px; }}
  .key {{ color:#8ab4f8; font-family:ui-monospace,Consolas,monospace; font-size:11px;
         word-break:break-all; max-width:170px; }}
  .src {{ color:#c3cad9; max-width:250px; word-wrap:break-word; }}
  .tgt {{ color:#d7dceb; max-width:250px; word-wrap:break-word; }}
  .msg {{ color:#9aa3b8; }}
  .sev {{ display:inline-block; padding:2px 9px; border-radius:99px; font-size:11px;
         border:1px solid; }}
  .note {{ color:#8b93a7; font-size:12px; margin-top:12px; }}
  footer {{ margin-top:30px; color:#5c6579; font-size:11.5px;
           border-top:1px solid #1e2432; padding-top:14px; }}
</style>
</head>
<body><div class="wrap">
<header>
  <div>
    <h1>تقرير فحص الجودة العربي</h1>
    <div class="sub">{html.escape(report.file_name or '—')}<br>
      {_stamp(report.timestamp)} · {report.entries_checked} سطراً مفحوصاً
      من {report.entries_total} · {report.duration_ms} ms</div>
  </div>
  <div class="verdict"><b>{report.grade}</b><span>{html.escape(report.verdict_ar)}</span></div>
</header>

<div class="cards">{cards_html}</div>

<h2>التوزيع حسب التصنيف</h2>
{bars_html or '<p class="note">لا مشاكل — ملف نظيف.</p>'}

<h2>المشاكل ({report.total})</h2>
<table>
  <thead><tr><th>#</th><th>الخطورة</th><th>القاعدة</th><th>المفتاح</th>
  <th>النص الأصلي</th><th>الترجمة</th><th>الوصف</th></tr></thead>
  <tbody>{''.join(rows) or '<tr><td colspan="7" class="note">لا مشاكل.</td></tr>'}</tbody>
</table>
{more}

{('<p class="note">⚠️ مُقتطع: عُرضت أول %d مشكلة فقط (سقف الأداء). '
  'الدرجة محسوبة على كل الأسطر المفحوصة.</p>' % report.total) if report.truncated else ''}
<footer>أُنشئ بواسطة {html.escape(report.app_version or 'Game Files Translator Pro')}
 · قواعد مشغّلة: {report.rules_run}
 · إعفاءات: {report.waived}</footer>
</div></body></html>"""


# ══════════════════════════════════════════════════════════════════
#  حفظ
# ══════════════════════════════════════════════════════════════════

EXPORTERS = {
    ".html": ("تقرير HTML", to_html),
    ".csv":  ("جدول CSV",   to_csv),
    ".json": ("بيانات JSON", to_json),
    ".md":   ("Markdown",   to_markdown),
}


def export(report: QAReport, path: str) -> str:
    """يصدّر التقرير حسب امتداد المسار ويُرجعه."""
    import os
    ext = os.path.splitext(path)[1].lower()
    if ext not in EXPORTERS:
        raise ValueError(f"امتداد غير مدعوم: {ext}")
    content = EXPORTERS[ext][1](report)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return path

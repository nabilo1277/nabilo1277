#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
فحص الجودة من سطر الأوامر — مفيد للـ CI وللمراجعة قبل النشر.

أمثلة:
    python -m qa.cli game.json
    python -m qa.cli game.json --format html --out qa.html
    python -m qa.cli game.json --only QA010,QA030 --fail-under 92
    python -m qa.cli game.json --rules            # اعرض القواعد
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import argparse
import os
import sys
from typing import List

# السماح بالتشغيل من جذر المشروع أو من داخله
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from qa import QAChecker, RULES
from qa.report import export


def _parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="qa", description="فحص جودة الترجمة العربية لملفات الألعاب")
    p.add_argument("file", nargs="?", help="ملف اللعبة المراد فحصه")
    p.add_argument("--target", "-t",
                   help="ملف الترجمة (نفس الصيغة) للمقارنة مع الأصل سطراً بسطر")
    p.add_argument("--format", "-f", default="text",
                   choices=["text", "html", "csv", "json", "md"],
                   help="صيغة الخرج (افتراضي: نص في الطرفية)")
    p.add_argument("--out", "-o", help="مسار ملف التقرير")
    p.add_argument("--only", help="قواعد محددة بالفواصل: QA010,QA030")
    p.add_argument("--skip", help="قواعد تُعطّل: QA053,QA055")
    p.add_argument("--fail-under", type=int, default=None,
                   help="اخرج بالرمز 1 إذا كانت الدرجة أقل من هذا الرقم (للـ CI)")
    p.add_argument("--max-length-ratio", type=float, default=1.6)
    p.add_argument("--glossary", help="ملف مسرد JSON لفحص المصطلحات")
    p.add_argument("--quiet", "-q", action="store_true")
    p.add_argument("--rules", action="store_true", help="اعرض كل القواعد ثم اخرج")
    p.add_argument("--no-color", action="store_true")
    return p.parse_args(argv)


def _list_rules() -> int:
    print("\n  القواعد المتاحة\n" + "  " + "─" * 62)
    for r in RULES:
        mark = "●" if r.default_enabled else "○"
        print(f"  {mark} {r.id}  {r.severity.ar:<7} {r.name_ar:<22} {r.desc_ar}")
    print("\n  ● مفعّلة افتراضياً   ○ معطّلة افتراضياً (شغّلها بـ --only)\n")
    return 0


def _print_text(report, color: bool) -> None:
    C = {
        "err": "\033[91m", "warn": "\033[93m", "info": "\033[96m",
        "ok": "\033[92m", "dim": "\033[90m", "b": "\033[1m", "0": "\033[0m",
    } if color else {k: "" for k in ("err", "warn", "info", "ok", "dim", "b", "0")}

    print(f"\n{C['b']}  فحص الجودة — {report.file_name or '—'}{C['0']}")
    print("  " + "─" * 62)
    print(f"  الأسطر: {report.entries_checked} مفحوصاً / {report.entries_total} إجمالاً "
          f"({report.entries_skipped} متخطّى)   المدة: {report.duration_ms} ms")
    print(f"  الدرجة: {C['b']}{report.score}/100 ({report.grade}){C['0']} — {report.verdict_ar}")
    print(f"  {C['err']}أخطاء {report.errors}{C['0']} · "
          f"{C['warn']}تحذيرات {report.warnings}{C['0']} · "
          f"{C['info']}معلومات {report.infos}{C['0']} · "
          f"سلامة {report.pass_rate}%")

    if report.by_category():
        print(f"\n  {C['dim']}التصنيفات:{C['0']}")
        for cat, n in report.by_category().items():
            from qa.models import category_ar
            print(f"    {category_ar(cat):<20} {n}")

    if report.total:
        print(f"\n  {C['dim']}أول 25 مشكلة:{C['0']}")
        for i in report.sorted_issues()[:25]:
            col = {"خطأ": C["err"], "تحذير": C["warn"]}.get(i.severity.ar, C["info"])
            print(f"    {col}{i.severity.ar:<6}{C['0']} {i.rule_id} {i.rule_name}")
            print(f"           {C['dim']}{i.key or '(بلا مفتاح)'}{C['0']} — {i.message}")
            if i.target:
                print(f"           {C['dim']}→ {i.target[:90]}{C['0']}")
        if report.total > 25:
            print(f"    {C['dim']}… و{report.total - 25} مشكلة أخرى{C['0']}")
    else:
        print(f"\n  {C['ok']}لا مشاكل — الملف نظيف.{C['0']}")
    print()


def main(argv: List[str] = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    if args.rules:
        return _list_rules()
    if not args.file:
        _parse_args(["--help"])
        return 2

    # ── القواعد ────────────────────────────────────────────────
    enabled = None
    if args.only:
        enabled = [x.strip().upper() for x in args.only.split(",") if x.strip()]
    if args.skip and enabled is None:
        enabled = [r.id for r in RULES if r.default_enabled]
    if args.skip:
        drop = {x.strip().upper() for x in args.skip.split(",")}
        enabled = [r for r in (enabled or [r.id for r in RULES if r.default_enabled])
                   if r not in drop]

    # ── المسرد ─────────────────────────────────────────────────
    glossary, g_enabled = {}, False
    if args.glossary:
        import json
        with open(args.glossary, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        glossary = data.get("terms", data) if isinstance(data, dict) else {}
        g_enabled = True

    # ── القراءة ────────────────────────────────────────────────
    try:
        from qa.checker import entries_from_files
        entries = entries_from_files(args.file, args.target)
    except Exception as exc:
        _swallowed()
        print(f"تعذّر قراءة الملف: {exc}", file=sys.stderr)
        return 3

    # ── الفحص ──────────────────────────────────────────────────
    checker = QAChecker(enabled_rules=enabled, glossary=glossary,
                        glossary_enabled=g_enabled,
                        length_ratio_max=args.max_length_ratio)
    if not args.quiet:
        print(f"  فحص {len(entries)} سطراً بـ {len(checker.enabled_rules)} قاعدة…")
    report = checker.check(entries, file_name=os.path.basename(args.file),
                           app_version="QA CLI")

    # ── الخرج ──────────────────────────────────────────────────
    if args.format == "text":
        _print_text(report, color=not args.no_color and sys.stdout.isatty())
    else:
        ext = {"html": ".html", "csv": ".csv", "json": ".json", "md": ".md"}[args.format]
        out = args.out or os.path.splitext(args.file)[0] + f"_qa{ext}"
        export(report, out)
        if not args.quiet:
            print(f"  التقرير: {out}")

    if args.fail_under is not None and report.score < args.fail_under:
        if not args.quiet:
            print(f"  فشل: الدرجة {report.score} < {args.fail_under}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

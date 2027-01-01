#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
خطّاف بدء التشغيل للنسخة المجمّعة (PyInstaller runtime hook).

يُنفَّذ قبل أي كود من البرنامج، ومهمّته:
  1) جعل مجلّد الـEXE هو مجلّد العمل (كل مسارات البرنامج نسبية).
  2) إنشاء مجلّد resources. (منذ 3.8.1 السجلات والنماذج والإعدادات في مجلد
     بيانات المستخدم — utils/app_paths.py — فلا تُنشأ بجانب الـEXE.)
  3) الاستشفاء الذاتي: PyInstaller 6 يضع ملفات البيانات داخل `_internal`
     (أو في مجلّد مؤقّت في وضع onefile)، والبرنامج يقرأها من جوار الـEXE.
     فننسخ الناقص فقط — ولا نلمس موجوداً أبداً (glossary.json يعدّله المستخدم).

الدالة `bootstrap()` منفصلة عن الشرط حتى يمكن اختبارها بلا تجميد
(انظر tests/test_packaging.py).
"""

from __future__ import annotations

import os
import shutil
import sys

#: نُسخ افتراضية بجانب الـEXE — يُنسخ منها إلى مجلد المستخدم مرة واحدة أول تشغيل.
DATA_FILES = ("glossary.json", "custom_protection.json", "json_patterns.json")

#: مجلّدات بيانات (نُنسخ ما ينقص داخلها فقط).
DATA_DIRS = ("assets", "resources")

#: مجلّدات عمل تُنشأ دائماً (البقية في مجلد بيانات المستخدم منذ 3.8.1).
WORK_DIRS = ("resources",)


def _copy_missing_tree(src: str, dst: str) -> int:
    """ينسخ من src إلى dst ما لا وجود له في dst فقط. يُرجع عدد الملفات المنسوخة."""
    copied = 0
    for base, _dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        target_dir = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target_dir, exist_ok=True)
        for name in files:
            target = os.path.join(target_dir, name)
            if os.path.exists(target):
                continue
            try:
                shutil.copy2(os.path.join(base, name), target)
                copied += 1
            except OSError:
                pass
    return copied


def bootstrap(exe_dir: str, meipass: str | None) -> dict:
    """يهيّئ مجلّد التشغيل ويُرجع تقريراً بما حدث (للتشخيص والاختبار)."""
    report = {"exe_dir": exe_dir, "chdir": False, "dirs": [], "files": 0}

    try:
        os.chdir(exe_dir)
        report["chdir"] = True
    except OSError:
        pass

    for name in WORK_DIRS:
        try:
            os.makedirs(os.path.join(exe_dir, name), exist_ok=True)
            report["dirs"].append(name)
        except OSError:
            pass

    if not meipass or os.path.abspath(meipass) == os.path.abspath(exe_dir):
        return report

    for name in DATA_FILES:
        target = os.path.join(exe_dir, name)
        source = os.path.join(meipass, name)
        if os.path.exists(target) or not os.path.exists(source):
            continue
        try:
            shutil.copy2(source, target)
            report["files"] += 1
        except OSError:
            pass

    for name in DATA_DIRS:
        source = os.path.join(meipass, name)
        if os.path.isdir(source):
            report["files"] += _copy_missing_tree(source, os.path.join(exe_dir, name))

    return report


if getattr(sys, "frozen", False):                      # pragma: no cover
    bootstrap(os.path.dirname(sys.executable), getattr(sys, "_MEIPASS", None))

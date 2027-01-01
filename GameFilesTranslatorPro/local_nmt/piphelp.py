#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تشخيص فشل تثبيت الاعتماديات (pip) — بلا Qt وبلا شبكة.

الغرض: بدل «فشل التثبيت» المبهمة، نقرأ مخرجات pip الحقيقية ونصنّفها إلى سبب
معروف ثم نعطي **الحل بالعربية** وأمراً جاهزاً للنسخ.

الأسباب الواقعية التي رصدناها، ولماذا يهم كل واحد:
  • لا يوجد pip في هذه النسخة من بايثون          ⇒ ensurepip أو إعادة تثبيت بايثون.
  • بايثون 32-بت                                  ⇒ لا يوجد ويل win32 لـctranslate2 إطلاقاً.
  • بايثون أقدم من 3.9                            ⇒ الويلات تبدأ من cp39.
  • صلاحيات: مجلد site-packages محمي على ويندوز    ⇒ --user.
  • بيئة مُدارة (PEP 668 على لينكس/بريو)          ⇒ --user أو venv أو الكسر الصريح.
  • شبكة/بروكسي/شهادة                             ⇒ تحميل الويلات يدوياً.
"""

from __future__ import annotations

import re
import struct
import sys
from dataclasses import dataclass
from typing import List, Tuple

PKGS = ("ctranslate2>=3.22", "tokenizers")


@dataclass(frozen=True)
class Diagnosis:
    kind: str            # pip_missing | old_python | 32bit | permission | pep668 | no_wheel | network | unknown
    title: str           # عنوان عربي قصير
    hint: str            # ما الذي تفعله الآن
    command: str = ""    # أمر جاهز للنسخ (إن وُجد)

    @property
    def is_permission(self) -> bool:
        return self.kind == "permission"


def python_tag() -> str:
    """«Python 3.13 · 64-بت» — يُعرض في شاشة التثبيت ليعرف المستخدم بيئته."""
    bits = struct.calcsize("P") * 8
    return "Python {} · {}-بت".format(".".join(str(x) for x in sys.version_info[:3]), bits)


def is_32bit() -> bool:
    return struct.calcsize("P") * 8 == 32


def python_too_old() -> bool:
    return sys.version_info < (3, 9)


def install_commands() -> List[Tuple[str, List[str]]]:
    """محاولات التثبيت بالترتيب: عادي ثم --user (لو الصلاحيات هي المشكلة)."""
    base = [sys.executable, "-m", "pip", "install", "--upgrade",
            "--disable-pip-version-check", "--no-input", *PKGS]
    return [
        ("عادي", base),
        ("بصلاحيات المستخدم (--user)",
         base[:6] + ["--user"] + list(PKGS)),
    ]


def upgrade_pip_command() -> str:
    return "{} -m pip install --upgrade pip".format(sys.executable)


def manual_command() -> str:
    return "{} -m pip install --upgrade {}".format(sys.executable, " ".join(PKGS))


def classify(output: str) -> Diagnosis:
    """يقرأ مخرجات pip ويُرجع تشخيصاً عربياً واحداً."""
    low = (output or "").lower()

    if re.search(r"no module named pip|pip is not recognized|unknown option: -m\s*pip", low):
        return Diagnosis(
            "pip_missing", "لا يوجد pip في نسخة بايثون هذه",
            "شغّل «python -m ensurepip --upgrade» ثم أعد المحاولة، أو أعد تثبيت بايثون "
            "من python.org مع خيار pip.",
            "{} -m ensurepip --upgrade".format(sys.executable))

    if re.search(r"no matching distribution|not a supported wheel|could not find a version", low):
        if is_32bit():
            return Diagnosis(
                "32bit", "بايثون 32-بت — لا توجد حزمة ctranslate2 لويندوز 32-بت",
                "لا حلّ لهذه النسخة: ثبّت بايثون 64-بت من python.org ومن نفس الإصدار، "
                "ثم شغّل البرنامج به. (الحزم المنشورة لويندوز 64-بت فقط.)")
        if python_too_old():
            return Diagnosis(
                "old_python", "نسخة بايثون أقدم من 3.9",
                "ثبّت بايثون 3.10 أو أحدث (64-بت) وشغّل البرنامج به.",
                manual_command())
        return Diagnosis(
            "no_wheel", "لا توجد حزمة جاهزة لهذه النسخة/المنصة",
            "غالباً pip قديم لا يعرف نسخة بايثون عندك. حدّثه أولاً ثم أعد المحاولة:\n"
            "  python -m pip install --upgrade pip\n"
            "وإن استمر: تأكد أنك على 64-بت وبايثون 3.9+، أو نزّل الويل يدوياً من pypi.org.",
            upgrade_pip_command())

    if re.search(r"externally-managed-environment", low):
        return Diagnosis(
            "pep668", "بايثون النظام محمي (PEP 668)",
            "استعمل بيئة افتراضية: python -m venv venv ثم شغّل البرنامج من داخلها، "
            "أو أعد المحاولة بخيار --user.",
            "{} -m venv venv && venv/bin/pip install {}".format(
                sys.executable, " ".join(PKGS)))

    if re.search(r"permission denied|access is denied|winerror 5|errno 13|"
                 r"could not install packages due to an oserror|defaulting to user installation", low):
        return Diagnosis(
            "permission", "صلاحيات مجلد الحزم",
            "أعد المحاولة بخيار --user (الزر أسفل) — يثبّت في مجلدك بلا حاجة لمسؤول.",
            manual_command().replace("install", "install --user"))

    if re.search(r"ssl|certificate|proxy|getaddrinfo|name or service not known|"
                 r"temporary failure in name resolution|max retries exceeded|"
                 r"connection (aborted|reset|refused)|read timed out|timed out|"
                 r"newconnectionerror|proxyerror", low):
        return Diagnosis(
            "network", "تعذّر الوصول إلى خادم الحزم",
            "افحص الإنترنت/الجدار الناري، أو إن كنت خلف بروكسي اضبط HTTPS_PROXY ثم أعد "
            "المحاولة. بديل: نزّل الحزم من جهاز آخر: {}".format(manual_command()),
            manual_command())

    return Diagnosis(
        "unknown", "فشل غير مصنّف",
        "اقرأ آخر 5 أسطر في السجل أعلاه — فيها نص الخطأ الحقيقي. أرسله لي إن لم يكن واضحاً.",
        manual_command())


def summarize(output: str, max_lines: int = 6) -> str:
    """آخر أسطر ذات معنى من مخرجات pip (تجاهل التقدّم والنقاط)."""
    lines = []
    for raw in (output or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("Collecting ", "Downloading ", "Using cached ",
                         "Requirement already satisfied", "Installing collected")):
            continue
        if set(s) <= {".", "-", " "}:
            continue
        lines.append(s)
    return "\n".join(lines[-max_lines:])

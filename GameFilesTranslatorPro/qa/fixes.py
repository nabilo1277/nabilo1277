#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الإصلاحات التلقائية الآمنة — فقط ما لا يغيّر المعنى.

كل مُصلح يأخذ النص ويُعيده. لا يمسّ:
  • المتغيّرات أو الوسوم،
  • الكلمات،
  • ترتيب المقاطع.
لذلك يمكن تشغيلها على ملف كامل بثقة، والتراجع عنها بـ Ctrl+Z.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable

from . import textscan as ts


def _fix_control(text: str) -> str:
    return ts.strip_control_chars(text)


def _fix_punct(text: str) -> str:
    return ts.arabic_punct_fixes(text)


def _fix_spaces(text: str) -> str:
    return ts.tidy_spaces(text)


FIXERS: Dict[str, Callable[[str], str]] = {
    "QA030": _fix_control,   # محارف تحكّم
    "QA032": _fix_punct,     # ترقيم لاتيني
    "QA051": _fix_spaces,    # مسافات مزدوجة
    "QA052": _fix_spaces,    # مسافة قبل ترقيم
}


def is_fixable(rule_id: str) -> bool:
    return rule_id in FIXERS


def apply_rule(rule_id: str, text: str) -> str:
    """يطبّق إصلاح قاعدة واحدة."""
    fn = FIXERS.get(rule_id)
    return fn(text) if fn else text


def apply_rules(rule_ids: Iterable[str], text: str) -> str:
    """
    يطبّق عدة إصلاحات بالترتيب الآمن (محارف → ترقيم → مسافات)
    حتى لا يفسد إصلاحٌ إصلاحاً آخر.
    """
    order = ["QA030", "QA032", "QA051", "QA052"]
    wanted = set(rule_ids)
    out = text
    for rid in order:
        if rid in wanted:
            out = FIXERS[rid](out)
    # أي مُصلح خارج الترتيب المعروف
    for rid in wanted - set(order):
        out = apply_rule(rid, out)
    return out


def diff_summary(before: str, after: str) -> str:
    """وصف قصير للتغيير — للعرض في تأكيد الإصلاح."""
    if before == after:
        return "بلا تغيير"
    return f"{len(before)} ← {len(after)} محرفاً"

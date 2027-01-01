#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
حالات السطر (status) — مصدر الحقيقة الوحيد
==========================================
قبل هذا الملف كانت الحالة سلسلة نصية مفتوحة تُكتب يدوياً في 40+ موضعاً
(`"✅"`, `"⏭️"`, `"skip"`, `"✅ TM"`, ...). أي اختلاف حرف = سطر يُعتبر
«غير مترجم» بصمت.

القاعدة الذهبية: **القيم هي نفسها النصوص القديمة**، لذلك
`Status.DONE == "✅"` تبقى صحيحة ولا ينكسر أي كود قائم.
`normalize()` تُحوّل الصيغ القديمة/الغريبة إلى حالة قانونية واحدة.
"""

from __future__ import annotations

from enum import Enum
from typing import Iterable


class Status(str, Enum):
    """حالة سطر الترجمة. القيمة النصية = التمثيل التاريخي في الواجهة."""

    NEW      = ""        # لم يُلمس
    DONE     = "✅"      # مترجم (آلي أو يدوي)
    SKIP     = "⏭️"      # متجاوَز (كود/معرّف/مفتاح ممنوع)
    ERROR    = "❌"      # فشلت الترجمة
    EDITED   = "edited"  # عُدّل يدوياً بعد الترجمة
    PASTED   = "pasted"  # لُصق يدوياً
    FUZZY    = "🔶"      # مطابقة تقريبية من ذاكرة الترجمة، تحتاج مراجعة
    PENDING  = "..."     # قيد التنفيذ

    def __str__(self) -> str:          # للطباعة/الحفظ بصيغة قديمة
        return self.value

    @property
    def is_final(self) -> bool:
        """هل السطر «منتهٍ» (لا يحتاج ترجمة)؟"""
        return self in (Status.DONE, Status.SKIP, Status.EDITED, Status.PASTED)


# ── استعارات قديمة/مركّبة تُقبل وتُطبَّع ────────────────────────────
_ALIASES = {
    "done": Status.DONE, "ok": Status.DONE, "translated": Status.DONE,
    "✅ tm": Status.DONE, "tm": Status.DONE,
    "skip": Status.SKIP, "skipped": Status.SKIP, "⏭": Status.SKIP,
    "error": Status.ERROR, "failed": Status.ERROR, "fail": Status.ERROR,
    "edit": Status.EDITED,
    "paste": Status.PASTED,
    "fuzzy": Status.FUZZY,
    "⚠️": Status.FUZZY,
    "...": Status.PENDING, "pending": Status.PENDING, "running": Status.PENDING,
    "": Status.NEW, "new": Status.NEW, "none": Status.NEW,
}


def normalize(value) -> Status:
    """
    يحوّل أي قيمة حالة (Enum أو str فارغة أو مركّبة مثل "✅ TM" أو "🔶 92%")
    إلى Status قانونية. لا يرفع استثناء أبداً.
    """
    if isinstance(value, Status):
        return value
    if value is None:
        return Status.NEW
    text = str(value).strip()
    if not text:
        return Status.NEW
    exact = _ALIASES.get(text.lower())
    if exact is not None:
        return exact
    # الحالات المركّبة: "🔶 92%" / "✅ TM (99%)" ⇒ الحالة الأولى
    for st in (Status.DONE, Status.SKIP, Status.ERROR, Status.FUZZY, Status.PENDING):
        if text.startswith(st.value):
            return st
    if text.startswith("⚠️"):
        return Status.FUZZY
    for alias, st in _ALIASES.items():
        if alias and text.lower().startswith(alias):
            return st
    return Status.NEW


def get(entry: dict) -> Status:
    """حالة سطر (dict) بشكل قانوني."""
    return normalize(entry.get("status"))


def set_(entry: dict, status: Status, **extra) -> dict:
    """يضبط الحالة (وبيانات إضافية) على سطر."""
    entry["status"] = str(normalize(status))
    entry.update(extra)
    return entry


def is_done(entry: dict) -> bool:
    """منتهٍ: مترجم/متجاوَز/معدّل/ملصوق."""
    return get(entry).is_final


def is_source_changed(entry: dict) -> bool:
    """هل السطر معلَّم بـ «الأصل تغيّر» من تحديث اللعبة ويحمل ترجمة سابقة للمراجعة؟"""
    if not isinstance(entry, dict):
        return False
    if entry.get("old_value"):
        return True
    raw = str(entry.get("status", "") or "").strip()
    return raw.startswith(("🔶 تغيّر", "⚠️"))


def is_translatable(entry: dict) -> bool:
    """يحتاج ترجمة الآن؟ (السطر المتغيّر أصله لا يُترجم آلياً حتى يقرّر المترجم — 63-02)."""
    st = get(entry)
    if st.is_final:
        return False
    if is_source_changed(entry) and bool((entry.get("translated") or "").strip()):
        return False
    return bool((entry.get("value") or "").strip())


def counts(entries: Iterable[dict]) -> dict:
    """إحصاء الحالات — للتقرير/شريط الحالة."""
    out = {s: 0 for s in Status}
    for e in entries:
        out[get(e)] += 1
    return out

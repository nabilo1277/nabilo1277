#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""أدوات مشتركة بين وحدات واجهة المحترف (ثيم + بيانات المرشحات/الحالة)."""

import re
from PySide6.QtGui import QColor
from ui import pro_theme as T




# ══════════════════════════════════════════════════════════════════
#  نموذج الجدول + الرسّامين
# ══════════════════════════════════════════════════════════════════

STATUS_LABELS = {
    "new":            "جديد",
    "done":           "مترجم",
    "edited":         "معدّل",
    "pasted":         "ملصوق",
    "fuzzy":          "تقريبي",
    "source_changed": "تغيّر الأصل",
    "ph_check":       "راجع المتغيّر",
    "error":          "خطأ",
    "skip":           "متخطّى",
    "pending":        "جارٍ",
}




# ══════════════════════════════════════════════════════════════════
#  النافذة الرئيسية الاحترافية
# ══════════════════════════════════════════════════════════════════

FILTERS_STATUS = [
    ("all",          "list",           "كل الأسطر",        "accent"),
    ("untranslated", "circle",         "غير مترجم",        "accent"),
    ("translated",   "check-circle",   "مترجم",            "success"),
    ("fuzzy",        "alert-triangle", "تقريبي — للمراجعة", "warning"),
    ("error",        "x-circle",       "أخطاء",            "danger"),
    ("skipped",      "skip",           "متخطّى",           "accent"),
    ("pending",      "loader",         "قيد الترجمة",      "info"),
]


FILTERS_SMART = [
    ("edited",       "pen",            "معدّل يدوياً"),
    ("pasted",       "clipboard",      "ملصوق"),
    ("tm_only",      "database",       "من ذاكرة الترجمة"),
    ("glossary_only", "book",          "من القاموس"),
    ("long_50",      "ruler",          "أطول من 50 حرفاً"),
    ("long_100",     "ruler",          "أطول من 100 حرف"),
    ("has_tags",     "code",           "يحتوي وسوماً"),
    ("numbers_only", "hash",           "أرقام فقط"),
]


# لون بلاطة الأيقونة لكل عنصر في الشريط الجانبي (تجميلي فقط)
NAV_ICON_COLORS = {
    # الحالة
    "all": "accent", "untranslated": "orange", "translated": "success", "fuzzy": "warning",
    "error": "danger", "skipped": "muted", "pending": "info",
    # الفلاتر الذكية
    "edited": "violet", "pasted": "teal", "tm_only": "pink", "glossary_only": "warning", "long_50": "warning",
    "long_100": "orange", "has_tags": "info", "numbers_only": "accent",
    # الأدوات
    "tool:scan-check": "success", "tool:eye": "info", "tool:gamepad": "orange",
    "tool:book": "warning", "tool:brain": "pink", "tool:message": "violet",
    "tool:layers": "teal", "tool:refresh": "accent_h", "tool:type": "indigo",
    "tool:filter": "teal", "tool:sparkles": "warning",
    # الأسفل
    "settings": "text2", "keys": "warning", "theme_dark": "warning", "theme_light": "violet",
}


FILTER_LABELS = {k: lbl for k, _i, lbl, _a in FILTERS_STATUS}


FILTER_LABELS.update({k: lbl for k, _i, lbl in FILTERS_SMART})



_TAG_RE = re.compile(r'\{[^}]+\}|<[^>]+>|\[[^\]]+\]|<<[^>]+>>|\[\[[^\]]+\]\]')


_NUM_RE = re.compile(r'^[\d\s\W]+$')


_LETTER_RE = re.compile(r'[a-zA-Z\u0600-\u06FF]')



SUPPORTED_FORMATS = ["JSON", "XML", "CSV", "TXT", "PO / POT", "YAML", "Lua", "INI / CFG",
                     "Ren'Py", "SRT", "SCS SUI", "RESX", ".strings", "Unreal LOCRES", "Unreal PAK",
                     "Unity Bundle", "Unity LocTable", "PSB"]




# ══════════════════════════════════════════════════════════════════
#  حالة الثيم المشتركة للودجتس المرسومة يدوياً
# ══════════════════════════════════════════════════════════════════

class _ThemeState:
    mode = "dark"

    @classmethod
    def t(cls, key):
        return T.tok(cls.mode)[key]

    @classmethod
    def c(cls, key):
        return QColor(T.tok(cls.mode)[key])




def _soft(color: QColor, alpha: int) -> QColor:
    c = QColor(color)
    c.setAlpha(alpha)
    return c




def _syntax_patterns(mode):
    s = T.SYNTAX[mode]
    return [
        (re.compile(r'\{[^}]*\}'),            QColor(s["var"])),
        (re.compile(r'\[[^\[\]]+\]'),          QColor(s["bracket"])),
        (re.compile(r'<[^<>]+>'),              QColor(s["tag"])),
        (re.compile(r'%(?:\d+\$)?[-+ 0#]*\d*(?:\.\d+)?[sdifxXcuoeg]|%%'), QColor(s["var"])),
        (re.compile(r'§[0-9a-fklmnorA-FKLMNOR]'), QColor(s["tag"])),
        (re.compile(r'\\n'),                   QColor(s["escape"])),
        (re.compile(r'\b\d+(?:[.,]\d+)*\b'),  QColor(s["num"])),
        (re.compile(r'[.،,!?:;…\-–—]'),       QColor(s["punct"])),
    ]




class _ThemedSyntaxMixin:
    def set_mode(self, mode):
        self.PATTERNS = _syntax_patterns(mode)
        self.CLR_TEXT = QColor(T.SYNTAX[mode]["text"])
        tk = T.tok(mode)
        self.CLR_SEARCH_BG = _soft(QColor(tk["warning"]), 110 if mode == "dark" else 160)
        self.CLR_SEARCH_FG = QColor("#ffffff" if mode == "dark" else "#111827")
        self.CLR_KEY_TEXT = QColor(tk["text2"])
        self.__dict__.pop("_lc", None)

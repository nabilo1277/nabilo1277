#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تحليل النص الخام — استخراج المتغيّرات والوسوم وقياس خصائص النص.
بلا اعتماد على أي مكتبة خارجية أو PySide6.
"""

from __future__ import annotations

import re
from functools import lru_cache
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import List, Tuple


# ══════════════════════════════════════════════════════════════════
#  1) استخراج المتغيّرات / الوسوم
# ══════════════════════════════════════════════════════════════════

# ترتيب البدائل مهم: الأطول/الأخص أولاً حتى لا يُقتطع.
_TOKEN_RE = re.compile(
    r"""
      (?P<escaped>%% )
    | (?P<percent>(?:(?<!\d)%(?:\d+\$)?[-+\ 0#]*|%(?:\d+\$)?[-+0#]*)\d*(?:\.\d+)?[sdifxXoegc])
    | (?P<dollar_brace>\$\{[A-Za-z0-9_.]+\})
    | (?P<dollar_index>\$\d+)
    | (?P<br><br\s*/?>)
    | (?P<brace>\{[^{}\n]{1,80}\})
    | (?P<bracket>\[/?[A-Za-z_][A-Za-z0-9_ =:#.\-]{0,39}\])
    | (?P<html></?[A-Za-z][A-Za-z0-9]*[^<>\n]{0,80}/?>)
    | (?P<newline>\\n)
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int

    @property
    def norm(self) -> str:
        """صيغة موحّدة للمقارنة (تتجاهل فروق المسافات داخل الوسم)."""
        if self.kind in ("brace", "dollar_brace", "html", "bracket"):
            return re.sub(r"\s+", "", self.text)
        return self.text

    @property
    def is_positional(self) -> bool:
        """هل هو متغيّر مرقّم حساس للترتيب؟ ({0} · %1$s · $1)"""
        return self.kind in ("brace", "percent", "dollar_index") and bool(
            re.search(r"\d", self.text)
        )


@lru_cache(maxsize=16384)
def _tokens(text: str) -> tuple:
    return tuple(Token(m.lastgroup, m.group(), m.start(), m.end())
                 for m in _TOKEN_RE.finditer(text))


def tokenize(text: str) -> List[Token]:
    """يُرجع كل المتغيّرات/الوسوم في النص بترتيب ظهورها.

    مُخزَّن مؤقتاً: القواعد تطلب رموز النص نفسه ~8 مرات لكل سطر (كان أثقل جزء في الفحص)."""
    if not text:
        return []
    return list(_tokens(text))


@lru_cache(maxsize=16384)
def _token_counts(text: str, kinds) -> tuple:
    c: Counter = Counter()
    for t in _tokens(text):
        if kinds and t.kind not in kinds:
            continue
        c[t.norm] += 1
    return tuple(c.items())


def token_counter(text: str, kinds: Tuple[str, ...] = None) -> Counter:
    """عدّاد المتغيّرات (بصيغة موحّدة) — اختيارياً لأنواع محددة."""
    if not text:
        return Counter()
    return Counter(dict(_token_counts(text, tuple(kinds) if kinds else None)))


def tag_stack_balanced(text: str) -> Tuple[bool, str]:
    """
    فحص توازن وسوم HTML/XML/BBCode في النص.
    يُرجع (متوازن؟، وصف أول خلل).
    """
    tags = [t for t in tokenize(text) if t.kind in ("html", "bracket")]
    stack: List[str] = []
    for t in tags:
        raw = re.sub(r"\s+", "", t.text).lower()
        m = re.match(r"<(/?)([a-z][a-z0-9]*)([^>]*)>", raw)
        if m:                                   # <b> .. </b>
            closing, name, rest = m.group(1) == "/", m.group(2), m.group(3)
            self_closing = rest.endswith("/")
        else:
            m = re.match(r"\[(/?)([a-z][a-z0-9_]*)([^\]]*)\]", raw)
            if not m:
                continue
            closing, name, rest = m.group(1) == "/", m.group(2), m.group(3)
            self_closing = rest.endswith("/")
        if name in ("br", "hr", "img"):
            continue
        if self_closing:
            continue
        if closing:
            if not stack:
                return False, f"وسم إغلاق بلا فتح: </{name}>"
            if stack[-1] != name:
                return False, f"إغلاق غير متوقّع </{name}> — المتوقع </{stack[-1]}>"
            stack.pop()
        else:
            stack.append(name)
    if stack:
        return False, "وسوم لم تُغلق: " + ", ".join(f"<{n}>" for n in stack)
    return True, ""


# ══════════════════════════════════════════════════════════════════
#  2) خصائص الحروف
# ══════════════════════════════════════════════════════════════════

ARABIC_RE   = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
ARABIC_LO   = re.compile(r"[\u0600-\u06FF]")            # الحروف المنطقية فقط
PRESENTATION = re.compile(r"[\uFB50-\uFDEF\uFE70-\uFEFC]")  # الأشكال البصرية (بلا ليغاتورات FDF0-FDFF)
LATIN_RE    = re.compile(r"[A-Za-z]")
CJK_RE      = re.compile(r"[\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
THAI_RE     = re.compile(r"[\u0E00-\u0E7F]")

TASHKEEL_RE = re.compile(r"[\u064B-\u0652\u0653-\u0655\u0670]")

# محارف تحكّم BiDi / صفرية العرض
BIDI_CONTROLS = {
    "\u200B": "ZERO WIDTH SPACE",
    "\u200C": "ZWNJ",
    "\u200D": "ZWJ",
    "\u200E": "LRM",
    "\u200F": "RLM",
    "\u202A": "LRE", "\u202B": "RLE", "\u202C": "PDF",
    "\u202D": "LRO", "\u202E": "RLO",
    "\u2066": "LRI", "\u2067": "RLI", "\u2068": "FSI", "\u2069": "PDI",
    "\uFEFF": "BOM",
    "\u00AD": "SOFT HYPHEN",
}


def has_arabic(text: str) -> bool:
    return bool(text and ARABIC_RE.search(text))


def has_latin_word(text: str, min_len: int = 3) -> bool:
    return bool(text and re.search(r"[A-Za-z]{%d,}" % min_len, text))


def arabic_ratio(text: str) -> float:
    """نسبة الحروف العربية من كل الحروف (بلا مسافات/أرقام/علامات)."""
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if ARABIC_RE.match(c)) / len(letters)


# محارف يضعها المترجم عمداً لضبط اتجاه النص العربي أو وصل الحروف داخل اللعبة:
# لا تُعدّ خللاً ولا يحذفها الإصلاح التلقائي.
INTENTIONAL_FORMAT = frozenset("\u200C\u200D\u200E\u200F\u061C")


def find_control_chars(text: str) -> List[Tuple[int, str, str]]:
    """يُرجع [(الموضع، المحرف، اسمه)] لمحارف التحكّم غير المرئية."""
    out = []
    for i, ch in enumerate(text or ""):
        if ch in INTENTIONAL_FORMAT:
            continue
        if ch in BIDI_CONTROLS:
            out.append((i, ch, BIDI_CONTROLS[ch]))
        elif unicodedata.category(ch) in ("Cc", "Cf") and ch not in "\n\r\t":
            out.append((i, ch, unicodedata.name(ch, "CONTROL")))
    return out


def strip_control_chars(text: str) -> str:
    return "".join(ch for ch in (text or "")
                   if ch in "\n\r\t" or ch in INTENTIONAL_FORMAT or (ch not in BIDI_CONTROLS
                                         and unicodedata.category(ch) not in ("Cc", "Cf")))


MOJIBAKE_MARKERS = ("Ã", "Â", "â€", "ï¿½", "Ø", "Ù", "\ufffd", "Ð", "Ñ")


def looks_mojibake(text: str) -> bool:
    """
    يكتشف نصاً فُكّ ترميزه خطأً (UTF-8 قُرئ كـLatin-1).
    العلامات وحدها ليست كافية ⇒ نطلب علامة + دليل نسبي.
    """
    if not text:
        return False
    if "\ufffd" in text:                      # علامة الاستبدال: دليل قاطع
        return True
    hits = sum(text.count(m) for m in MOJIBAKE_MARKERS)
    if not hits:
        return False
    # نصوص عربية سليمة لا تحتوي Ø/Ù/Ã/â€ أصلاً
    return not has_arabic(text) or hits >= 3


# ══════════════════════════════════════════════════════════════════
#  3) الترقيم
# ══════════════════════════════════════════════════════════════════

# ترقيم لاتيني يجب أن يصبح عربياً داخل نص عربي
PUNCT_MAP = {
    ",": "،",
    ";": "؛",
    "?": "؟",
}

TERMINALS = (".", "!", "?", "…", ":", "،", "؛", "؟", "-", "»", ")", "]")


def arabic_punct_fixes(text: str) -> str:
    """
    يستبدل `, ; ?` بعلامات عربية عندما تكون العلامة في سياق عربي:
      • الحرف السابق عربي، أو
      • الحرف التالي (بعد المسافات) عربي.
    ولا يمسّ:
      • فواصل الأرقام مثل 1,000 أو 3,5 (رقم من الجهتين)،
      • الروابط والمسارات،
      • النص اللاتيني الخالص.
    """
    if not text:
        return text

    def is_ar(ch):
        return bool(ch) and bool(ARABIC_RE.match(ch))

    out = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch in PUNCT_MAP:
            prev = text[i - 1] if i else ""
            nxt = ""
            j = i + 1
            while j < n and text[j] in " \t":
                j += 1
            if j < n:
                nxt = text[j]

            numeric = prev.isdigit() and nxt.isdigit()
            if not numeric and (is_ar(prev) or is_ar(nxt)):
                out.append(PUNCT_MAP[ch])
                continue
        out.append(ch)
    return "".join(out)


# (?<![ \t]) يثبّت البحث على بداية سلسلة المسافات: بدونه يُعاد المسح من كل مسافة
# فيصير الزمن تربيعياً ويتجمّد البرنامج على سطر فيه آلاف المسافات المتتالية.
SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<![ \t])[ \t]+([،؛؟!.,:])")
MULTISPACE_RE = re.compile(r"[ \t]{2,}")


def tidy_spaces(text: str) -> str:
    """إصلاحات مسافات آمنة: قبل الترقيم + مسافات مزدوجة."""
    if not text:
        return text
    fixed = SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    fixed = MULTISPACE_RE.sub(" ", fixed)
    return fixed

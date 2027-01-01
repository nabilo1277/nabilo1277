#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بحث واستبدال — المنطق فقط (بلا Qt).

الخيارات:
  • مطابقة حالة الأحرف · كلمة كاملة · تعبير نمطي (Regex مع ‎$1‎ أو ‎\\1‎ في الاستبدال)
  • تجاهل التشكيل والهمزات (العربية): «الأَمر» = «الامر»، «إلى» = «الي»، «مدينة» = «مدينه»
    — المطابقة على نص مُطبَّع، والاستبدال على المقطع الأصلي بدقّة (مع تشكيله).
  • حماية الرموز: لا تطابق داخل ‎{0}‎ ‎<b>‎ ‎%s‎ ‎\\n‎ … (translation_engine.inline_tags)
  • الحقل: الترجمة (قابل للاستبدال) · الأصل · المفتاح (بحث فقط — الأصل لا يُعدَّل).

الواجهة في ui/find_replace_dialog.py.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

FIELD_TRANSLATION = "translated"
FIELD_SOURCE = "value"
FIELD_KEY = "key"
FIELDS = (FIELD_TRANSLATION, FIELD_SOURCE, FIELD_KEY)


class FindError(ValueError):
    """خطأ في نمط البحث — الرسالة بالعربية."""


# ══════════════════════════════════════════════════════════════════
#  تطبيع العربية
# ══════════════════════════════════════════════════════════════════

# حركات التشكيل + الشدّة + السكون + الألف الخنجرية + التطويل
_MARKS = set(chr(c) for c in range(0x064B, 0x0660)) | {"\u0670", "\u0640"}
_FOLD = {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه"}

_TRANS = {ord(m): None for m in _MARKS}
_TRANS.update({ord(k): v for k, v in _FOLD.items()})


def normalize_ar(text: str) -> str:
    """تطبيع سريع (str.translate) — للعرض/الفلترة المسبقة."""
    return (text or "").translate(_TRANS)


def _fold_char(c: str, case: bool) -> str:
    c = _FOLD.get(c, c)
    if not case:
        low = c.lower()
        if len(low) == 1:
            c = low
    return c


def normalize_with_map(text: str, case: bool = False) -> Tuple[str, List[int]]:
    """(النص المُطبَّع, خريطة موضع كل حرف مُطبَّع ← موضعه في الأصل)."""
    out, pos = [], []
    for i, c in enumerate(text):
        if c in _MARKS:
            continue
        out.append(_fold_char(c, case))
        pos.append(i)
    return "".join(out), pos


# ══════════════════════════════════════════════════════════════════
#  الخيارات والنتائج
# ══════════════════════════════════════════════════════════════════

@dataclass
class Options:
    query: str = ""
    replacement: str = ""
    regex: bool = False
    case: bool = False
    whole_word: bool = False
    ignore_marks: bool = True       # تجاهل التشكيل والهمزات (يُعطَّل تلقائياً مع Regex)
    protect_tags: bool = True
    field: str = FIELD_TRANSLATION

    @property
    def can_replace(self) -> bool:
        return self.field == FIELD_TRANSLATION


@dataclass
class Match:
    start: int
    end: int
    replacement: str = ""           # النص البديل لهذا التطابق (بعد ‎$1‎ …)


@dataclass
class Hit:
    index: int                      # فهرس السطر في entries
    field: str
    text: str                       # النص كما بُحث فيه
    matches: List[Match] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.matches)

    def replaced_text(self, selected: Optional[Sequence[int]] = None) -> str:
        return apply_matches(self.text, self.matches, selected)


# ══════════════════════════════════════════════════════════════════
#  التجميع والمطابقة
# ══════════════════════════════════════════════════════════════════

_DOLLAR_RE = re.compile(r"\$(\d+|\{(\w+)\})")


def _convert_replacement(rep: str) -> str:
    """‎$1‎ / ‎${name}‎ ⇒ ‎\\g<1>‎ / ‎\\g<name>‎ (صيغة Python)، و‎$$‎ ⇒ ‎$‎."""
    rep = rep.replace("$$", "\x00DOLLAR\x00")
    rep = _DOLLAR_RE.sub(lambda m: "\\g<{}>".format(m.group(2) or m.group(1)), rep)
    return rep.replace("\x00DOLLAR\x00", "$")


class Matcher:
    """يجد التطابقات في نص واحد حسب الخيارات."""

    def __init__(self, opts: Options, tag_finder: Optional[Callable[[str], list]] = None):
        self.opts = opts
        q = opts.query or ""
        if not q:
            raise FindError("اكتب نصاً للبحث.")
        self.normalized = bool(opts.ignore_marks and not opts.regex)
        flags = 0 if opts.case else re.IGNORECASE
        flags |= re.UNICODE
        self._tag_finder = tag_finder
        if opts.regex:
            pat = q
            if opts.whole_word:
                pat = r"(?<!\w)(?:" + pat + r")(?!\w)"
            try:
                self.rx = re.compile(pat, flags | re.MULTILINE)
            except re.error as exc:
                raise FindError("التعبير النمطي غير صالح: {}".format(exc)) from exc
            self._template = _convert_replacement(opts.replacement or "")
            # تحقّق من القالب مبكراً (‎\\g<3>‎ بلا مجموعة ثالثة …)
            try:
                probe = self.rx.search(q) or None
                if probe is not None:
                    probe.expand(self._template)
            except (re.error, IndexError) as exc:
                raise FindError("نص الاستبدال يشير إلى مجموعة غير موجودة: {}".format(exc)) from exc
        else:
            base = q
            if self.normalized:
                base, _ = normalize_with_map(q, opts.case)
                if not base:
                    raise FindError("نص البحث يتكوّن من تشكيل فقط.")
            pat = re.escape(base)
            if opts.whole_word:
                pat = r"(?<!\w)" + pat + r"(?!\w)"
            # النص المُطبَّع مُصغَّر يدوياً ⇒ لا نحتاج IGNORECASE (لكنه لا يضرّ)
            self.rx = re.compile(pat, flags)
            self._template = None
            self._fast = normalize_ar(base) if self.normalized else base
            if not opts.case:
                self._fast = self._fast.lower()

    _hay_cache: dict = {}

    def _hay(self, text: str) -> str:
        """النص بعد التطبيع/التصغير (C فقط) — مع ذاكرة مؤقتة مشتركة بين عمليات البحث."""
        key = (text, self.normalized, self.opts.case)
        hay = Matcher._hay_cache.get(key)
        if hay is None:
            hay = normalize_ar(text) if self.normalized else text
            if not self.opts.case:
                hay = hay.lower()
            if len(Matcher._hay_cache) > 400_000:
                Matcher._hay_cache.clear()
            Matcher._hay_cache[key] = hay
        return hay

    def _maybe(self, text: str) -> bool:
        """فلترة مسبقة سريعة قبل المطابقة الدقيقة."""
        if self.opts.regex:
            return True
        return self._fast in self._hay(text)

    def find(self, text: str) -> List[Match]:
        if not text or not self._maybe(text):
            return []
        out: List[Match] = []
        if self.normalized:
            hay = self._hay(text)
            if len(hay) == len(text):
                # لا تشكيل يُحذف ⇒ المواضع متطابقة (المسار السريع — أغلب النصوص)
                norm, pos = hay, None
            else:
                norm, pos = normalize_with_map(text, self.opts.case)
            for m in self.rx.finditer(norm):
                if m.end() <= m.start():
                    continue
                if pos is None:
                    out.append(Match(m.start(), m.end(), self.opts.replacement or ""))
                    continue
                s = pos[m.start()]
                e = pos[m.end() - 1] + 1
                while e < len(text) and text[e] in _MARKS:   # ضمّ تشكيل الحرف الأخير
                    e += 1
                out.append(Match(s, e, self.opts.replacement or ""))
        else:
            for m in self.rx.finditer(text):
                if m.end() <= m.start():
                    continue
                if self._template is not None:
                    try:
                        rep = m.expand(self._template)
                    except (re.error, IndexError) as exc:
                        raise FindError("نص الاستبدال يشير إلى مجموعة غير موجودة: {}".format(exc)) from exc
                else:
                    rep = self.opts.replacement or ""
                out.append(Match(m.start(), m.end(), rep))
        if out and self.opts.protect_tags and self._tag_finder is not None:
            try:
                tags = self._tag_finder(text) or []
            except Exception:
                _swallowed()
                tags = []
            if tags:
                out = [m for m in out if not any(m.start < te and ts < m.end for ts, te in tags)]
        return out


def _default_tag_finder():
    try:
        from translation_engine.inline_tags import find_tags
        return find_tags
    except Exception:
        _swallowed()
        return None


def compile_matcher(opts: Options) -> Matcher:
    return Matcher(opts, _default_tag_finder() if opts.protect_tags else None)


# ══════════════════════════════════════════════════════════════════
#  البحث والاستبدال على entries
# ══════════════════════════════════════════════════════════════════

def search(entries: Sequence[dict], opts: Options, indices: Optional[Iterable[int]] = None,
           matcher: Optional[Matcher] = None) -> List[Hit]:
    """كل الأسطر المطابقة (بالترتيب). indices = نطاق اختياري (المعروض/المحدد)."""
    m = matcher or compile_matcher(opts)
    fld = opts.field if opts.field in FIELDS else FIELD_TRANSLATION
    rng = range(len(entries)) if indices is None else sorted(set(i for i in indices
                                                                 if 0 <= i < len(entries)))
    hits: List[Hit] = []
    for i in rng:
        e = entries[i]
        if not isinstance(e, dict):
            continue
        text = e.get(fld) or ""
        if not isinstance(text, str) or not text:
            continue
        found = m.find(text)
        if found:
            hits.append(Hit(i, fld, text, found))
    return hits


def apply_matches(text: str, matches: Sequence[Match], selected: Optional[Sequence[int]] = None) -> str:
    """يستبدل التطابقات (كلها أو المحددة بأرقامها) من الآخر للأول."""
    chosen = list(range(len(matches))) if selected is None else sorted(set(selected))
    out = text
    for k in reversed(chosen):
        if 0 <= k < len(matches):
            mt = matches[k]
            out = out[:mt.start] + mt.replacement + out[mt.end:]
    return out


def replace(entries: List[dict], hits: Sequence[Hit], status: str = "edited") -> List[int]:
    """يطبّق الاستبدال على الأسطر — يُعيد فهارس الأسطر التي تغيّرت فعلاً.

    لا يُطبَّق إلا على حقل الترجمة، ويتجاهل السطر إن تغيّر نصّه منذ البحث
    (حماية من الاستبدال في نص قديم).
    """
    changed: List[int] = []
    for h in hits:
        if h.field != FIELD_TRANSLATION or not (0 <= h.index < len(entries)):
            continue
        e = entries[h.index]
        if (e.get(FIELD_TRANSLATION) or "") != h.text:
            continue
        new = h.replaced_text()
        if new != h.text:
            e[FIELD_TRANSLATION] = new
            if status:
                e["status"] = status
            changed.append(h.index)
    return changed


def snippet(text: str, matches: Sequence[Match], radius: int = 48) -> Tuple[str, List[Tuple[int, int]], int]:
    """مقطع حول أول تطابق — (النص, مواضع التطابقات داخل المقطع, إزاحة البداية)."""
    if not matches:
        return text[: radius * 2], [], 0
    first = matches[0]
    s = max(0, first.start - radius)
    e = min(len(text), max(first.end + radius, s + radius * 2))
    spans = [(m.start - s, m.end - s) for m in matches if m.start >= s and m.end <= e]
    return text[s:e], spans, s


def summarize(hits: Sequence[Hit]) -> Tuple[int, int]:
    """(عدد التطابقات, عدد الأسطر)."""
    return sum(h.count for h in hits), len(hits)

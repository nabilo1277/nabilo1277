#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الرموز المقفلة (Inline tags) — مثل memoQ / Trados.

الرمز = جزء من النص يجب أن يبقى حرفياً في الترجمة، وإلا تعطّل النص في اللعبة:
    {player}  {0}  {{name}}  %s  %1$d  %NAME%  ${var}  $gold
    <color=red> </color> <b> <br/> <IMG> <>  </>
    [b] [/b] [name]   \\V[1] \\C[2] \\! \\. \\| (RPG Maker)   \\t \\u00e9

هذه الوحدة بلا PySide6: البحث، المقارنة بين الأصل والترجمة، وإدراج الناقص.
ملاحظة: «\\n» ليس رمزاً هنا — المحرر يعرضه كسطر جديد حقيقي، وله تنبيه خاص.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import re
from collections import Counter
from typing import Iterable, List, Optional, Tuple

# الترتيب مهم: الأطول/الأخص أولاً.
_BUILTIN = [
    r"\{\{[^{}\n]{1,60}\}\}",                                   # {{template}}
    r"\{[^{}\n]{1,60}\}",                                       # {0} {player} {1:N0}
    r"</?[A-Za-z][A-Za-z0-9_.:\-]*(?:\s*=\s*[^<>\n]{0,80}|\s+[^<>\n]{0,100})?/?>",  # <b> <color=red> <br/>
    r"</?>",                                                    # <> و </>  (NMS / Unreal)
    r"\\[A-Za-z]{1,3}\[[^\]\n]{1,10}\]",                        # \V[1] \C[2] \FS[24]
    r"\\[!.|><^{}$]",                                           # أوامر RPG Maker القصيرة
    r"\\u[0-9a-fA-F]{4}", r"\\x[0-9a-fA-F]{2}", r"\\[tr]",      # escapes (بلا \n و \" و \\)
    r"%%",                                                      # escaped percent in printf: 50%%
    r"%(?:\d+\$)?[-+0#]*\d*(?:\.\d+)?[sdifuxXcegEG@](?![A-Za-z])",  # printf: %s %d %1$s %.2f
    r"%[A-Za-z_][A-Za-z0-9_]*%",                                # %NAME%
    r"\$\{[^}\n]{1,60}\}", r"\$[A-Za-z_][A-Za-z0-9_]*",         # ${var} $gold
    r"\[/?[A-Za-z_][A-Za-z0-9_]*(?:\s*=\s*[^\]\n]{0,40})?\]",   # [b] [/b] [color=red] [name]
    r"&(?:[A-Za-z][A-Za-z0-9]{1,31}|#\d{1,7}|#x[0-9a-fA-F]{1,6});",  # HTML/XML entities: &amp; &lt; &#160;
]

_extra: List[str] = []
_rx: Optional[re.Pattern] = None


def _compile():
    global _rx
    parts = []
    for p in list(_extra) + _BUILTIN:
        try:
            re.compile(p)
            parts.append("(?:%s)" % p)
        except re.error:
            continue
    _rx = re.compile("|".join(parts))


def set_custom_patterns(patterns: Iterable[str]):
    """أنماط المستخدم من «حماية الرموز» (custom_protection.json) — تُعامل كرموز أيضاً."""
    global _extra
    _extra = [p for p in (patterns or []) if p and p.strip()]
    _compile()


def load_custom_from_protector():
    try:
        from translation_engine.text_protector import TextProtector
        set_custom_patterns(p.get("pattern", "") for p in TextProtector().get_custom_patterns())
    except Exception:
        _swallowed()
        _compile()


_compile()


# ── البحث ────────────────────────────────────────────────────────
def find_tags(text: str) -> List[Tuple[int, int]]:
    """مواضع الرموز (start, end) بالترتيب، بلا تداخل."""
    if not text:
        return []
    return [(m.start(), m.end()) for m in _rx.finditer(text) if m.end() > m.start()]


def tag_list(text: str) -> List[str]:
    return [text[s:e] for s, e in find_tags(text)]


def tag_inside(text: str, pos: int) -> Optional[Tuple[int, int]]:
    """الرمز الذي يقع pos داخله تماماً (start < pos < end)، أو None."""
    for s, e in find_tags(text):
        if s < pos < e:
            return s, e
        if s >= pos:
            break
    return None


def tag_ending_at(text: str, pos: int) -> Optional[Tuple[int, int]]:
    for s, e in find_tags(text):
        if s < pos <= e:
            return s, e
    return None


def tag_starting_at(text: str, pos: int) -> Optional[Tuple[int, int]]:
    for s, e in find_tags(text):
        if s <= pos < e:
            return s, e
    return None


def expand_to_tags(text: str, a: int, b: int) -> Tuple[int, int]:
    """يوسّع مدى التحديد [a, b) ليشمل أي رمز مقطوع جزئياً."""
    a, b = min(a, b), max(a, b)
    for s, e in find_tags(text):
        if s < a < e:
            a = s
        if s < b < e:
            b = e
    return a, b


# ── المقارنة ─────────────────────────────────────────────────────
def diff_tags(source: str, target: str) -> Tuple[List[str], List[str]]:
    """(الناقص بترتيب الأصل، الزائد بترتيب الترجمة)."""
    need, got = Counter(tag_list(source)), Counter(tag_list(target))
    missing, seen = [], Counter()
    for t in tag_list(source):
        seen[t] += 1
        if seen[t] > got.get(t, 0):
            missing.append(t)
    extra, seen = [], Counter()
    for t in tag_list(target):
        seen[t] += 1
        if seen[t] > need.get(t, 0):
            extra.append(t)
    return missing, extra


def next_missing(source: str, target: str) -> Optional[str]:
    m, _ = diff_tags(source, target)
    return m[0] if m else None


def insert_missing(source: str, target: str) -> str:
    """يضيف الرموز الناقصة: ما كان في بداية الأصل يذهب للبداية، والباقي للنهاية."""
    missing, _ = diff_tags(source, target)
    if not missing:
        return target
    lead_tags, pos = [], 0
    for s, e in find_tags(source):
        if source[pos:s].strip():
            break
        lead_tags.append(source[s:e])
        pos = e
    head, tail = [], []
    pool = Counter(lead_tags)
    for t in missing:
        if pool.get(t):
            pool[t] -= 1
            head.append(t)
        else:
            tail.append(t)
    return "".join(head) + target + "".join(tail)


def summary_ar(source: str, target: str) -> str:
    """نص قصير للتنبيه أسفل المحرر ('' إن لا رموز في الأصل ولا الترجمة)."""
    src_tags = tag_list(source)
    missing, extra = diff_tags(source, target)
    if not src_tags and not extra:
        return ""
    parts = []
    if missing:
        parts.append("ينقص: " + "  ".join(missing))
    if extra:
        parts.append("زائد: " + "  ".join(extra))
    if not parts:
        return f"الرموز سليمة ({len(src_tags)})"
    return " — ".join(parts)

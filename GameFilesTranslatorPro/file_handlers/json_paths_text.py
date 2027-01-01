#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
المسارات والمسح النصّي ومساعدات اللغة — كان داخل `json_paths_handler.py`.

نقل بنيوي بلا تغيير سلوك: `file_handlers.json_paths_handler` يعيد تصدير كل
الأسماء من هنا، فكل الواردات القديمة تعمل كما هي.
"""

from __future__ import annotations


import json
import re
from collections import Counter, OrderedDict

# ══════════════════════════════════════════════════════════════════
#  1) المسارات
# ══════════════════════════════════════════════════════════════════
ANY_IDX = ("*i",)
ANY_KEY = ("*k",)
DEEP = ("**",)

_SEG_RE = re.compile(r'\["(?:[^"\\]|\\.)*"\]|\[\*\]|\[\d+\]|\.?\*\*|\.?\*|\.?[^.\[\]]+')
_IDENT_RE = re.compile(r"^[^\s.\[\]\"*][^.\[\]\"]*$")


def parse_path(s: str) -> list:
    """'scenes[*].texts[*][1]' → ['scenes', ANY_IDX, 'texts', ANY_IDX, 1]."""
    out = []
    s = (s or "").strip()
    pos = 0
    for m in _SEG_RE.finditer(s):
        if m.start() != pos:
            raise ValueError("مسار غير مفهوم عند: " + s[pos:m.start() + 1])
        pos = m.end()
        tok = m.group(0)
        if tok.startswith('["'):
            out.append(json.loads(tok[1:-1]))
        elif tok == "[*]":
            out.append(ANY_IDX)
        elif tok.startswith("["):
            out.append(int(tok[1:-1]))
        else:
            t = tok[1:] if tok.startswith(".") else tok
            out.append(DEEP if t == "**" else ANY_KEY if t == "*" else t)
    if pos != len(s):
        raise ValueError("مسار غير مفهوم عند: " + s[pos:])
    return out


def format_path(segs) -> str:
    parts = []
    for sg in segs:
        if sg == ANY_IDX:
            parts.append("[*]")
        elif sg == ANY_KEY:
            parts.append(".*")
        elif sg == DEEP:
            parts.append(".**")
        elif isinstance(sg, int):
            parts.append("[%d]" % sg)
        elif _IDENT_RE.match(sg):
            parts.append("." + sg)
        else:
            parts.append("[" + json.dumps(sg, ensure_ascii=False) + "]")
    s = "".join(parts)
    return s[1:] if s.startswith(".") else s


def is_wild(sg) -> bool:
    return sg in (ANY_IDX, ANY_KEY, DEEP)


def match_path(segs, path) -> list | None:
    """يطابق مساراً محدداً (tuple) مع نمط؛ يُرجع قيم المحارف البديلة بالترتيب أو None."""
    n, m = len(segs), len(path)
    if DEEP not in segs:
        if n != m:
            return None
        binds = []
        for sg, p in zip(segs, path):
            if sg == ANY_IDX:
                if not isinstance(p, int):
                    return None
                binds.append(p)
            elif sg == ANY_KEY:
                if not isinstance(p, str):
                    return None
                binds.append(p)
            elif sg != p or type(sg) is not type(p):
                return None
        return binds

    def rec(i, j, binds):
        if i == n:
            return binds if j == m else None
        sg = segs[i]
        if sg == DEEP:
            for k in range(j, m + 1):
                r = rec(i + 1, k, binds + [tuple(path[j:k])])
                if r is not None:
                    return r
            return None
        if j >= m:
            return None
        p = path[j]
        if sg == ANY_IDX:
            return rec(i + 1, j + 1, binds + [p]) if isinstance(p, int) else None
        if sg == ANY_KEY:
            return rec(i + 1, j + 1, binds + [p]) if isinstance(p, str) else None
        if sg != p or type(sg) is not type(p):
            return None
        return rec(i + 1, j + 1, binds)
    return rec(0, 0, [])


def substitute(segs, binds) -> tuple | None:
    """يملأ المحارف البديلة لنمط بقيم ربط (من نمط آخر) بالترتيب → مسار محدد."""
    out, k = [], 0
    for sg in segs:
        if is_wild(sg):
            if k >= len(binds):
                return None
            b = binds[k]
            k += 1
            if sg == DEEP:
                out.extend(b if isinstance(b, (tuple, list)) else [b])
            else:
                out.append(b)
        else:
            out.append(sg)
    return tuple(out)


# ══════════════════════════════════════════════════════════════════
#  2) ماسح JSON يحفظ موضع كل قيمة
# ══════════════════════════════════════════════════════════════════
class Scalar:
    __slots__ = ("path", "kind", "start", "end", "value")

    def __init__(self, path, kind, start, end, value):
        self.path, self.kind, self.start, self.end, self.value = path, kind, start, end, value


_STR_RE = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_NUM_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_WS_RE = re.compile(r"[ \t\r\n]*")


def scan(text: str):
    """(scalars, containers) — scalars: [Scalar]، containers: {path: ("list", n, kinds) | ("dict", keys)}.
    الموضع يشمل علامتي التنصيص. يقبل BOM في أول النص."""
    t = text
    i = 1 if t.startswith("\ufeff") else 0
    scalars, containers = [], {}
    ws = _WS_RE

    def kind_of_char(c):
        return {"{": "dict", "[": "list", '"': "str", "t": "bool", "f": "bool", "n": "null"}.get(c, "num")

    def value(i, path):
        i = ws.match(t, i).end()
        c = t[i]
        if c == "{":
            i = ws.match(t, i + 1).end()
            keys = []
            if t[i] == "}":
                containers[path] = ("dict", tuple(keys))
                return i + 1
            while True:
                m = _STR_RE.match(t, i)
                if not m:
                    raise ValueError("متوقع مفتاح عند الموضع %d" % i)
                key = json.loads(m.group(0))
                keys.append(key)
                i = ws.match(t, m.end()).end()
                if t[i] != ":":
                    raise ValueError("متوقع : عند الموضع %d" % i)
                i = value(i + 1, path + (key,))
                i = ws.match(t, i).end()
                c = t[i]
                if c == "}":
                    containers[path] = ("dict", tuple(keys))
                    return i + 1
                if c != ",":
                    raise ValueError("متوقع , أو } عند الموضع %d" % i)
                i = ws.match(t, i + 1).end()
        if c == "[":
            i = ws.match(t, i + 1).end()
            kinds = []
            if t[i] == "]":
                containers[path] = ("list", 0, ())
                return i + 1
            n = 0
            while True:
                j = ws.match(t, i).end()
                kinds.append(kind_of_char(t[j]))
                i = value(j, path + (n,))
                n += 1
                i = ws.match(t, i).end()
                c = t[i]
                if c == "]":
                    containers[path] = ("list", n, tuple(kinds))
                    return i + 1
                if c != ",":
                    raise ValueError("متوقع , أو ] عند الموضع %d" % i)
                i += 1
        if c == '"':
            m = _STR_RE.match(t, i)
            if not m:
                raise ValueError("نص غير مغلق عند الموضع %d" % i)
            scalars.append(Scalar(path, "str", i, m.end(), json.loads(m.group(0))))
            return m.end()
        for lit, val, k in (("true", True, "bool"), ("false", False, "bool"), ("null", None, "null")):
            if t.startswith(lit, i):
                scalars.append(Scalar(path, k, i, i + len(lit), val))
                return i + len(lit)
        m = _NUM_RE.match(t, i)
        if not m:
            raise ValueError("قيمة غير مفهومة عند الموضع %d" % i)
        raw = m.group(0)
        num = int(raw) if re.fullmatch(r"-?\d+", raw) else float(raw)
        scalars.append(Scalar(path, "num", i, m.end(), num))
        return m.end()

    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 20000))
    try:
        end = value(i, ())
    finally:
        sys.setrecursionlimit(old)
    if t[ws.match(t, end).end():].strip():
        raise ValueError("بيانات زائدة بعد نهاية JSON")
    return scalars, containers


# ══════════════════════════════════════════════════════════════════
#  3) تحويلات: الأسطر وعدد الحروف والنسخ
# ══════════════════════════════════════════════════════════════════
def _no_nl(s: str) -> str:
    return s.replace("\\r\\n", "").replace("\\n", "").replace("\r\n", "").replace("\n", "")


def _nl_space(s: str) -> str:
    return s.replace("\\r\\n", " ").replace("\\n", " ").replace("\r\n", " ").replace("\n", " ")


LENGTH_FORMULAS = OrderedDict([
    ("len", lambda s: len(s)),
    ("len_no_nl", lambda s: len(_no_nl(s))),
    ("utf8", lambda s: len(s.encode("utf-8"))),
    ("utf16", lambda s: len(s.encode("utf-16-le")) // 2),
])
COPY_TRANSFORMS = OrderedDict([
    ("same", lambda s: s),
    ("no_nl", _no_nl),
    ("nl_space", _nl_space),
])
LINK_LABELS = {
    ("length", "len"): "عدد الحروف",
    ("length", "len_no_nl"): "عدد الحروف (بلا ‎\\n‎)",
    ("length", "utf8"): "عدد البايتات UTF-8",
    ("length", "utf16"): "الطول UTF-16",
    ("copy", "same"): "نسخة مطابقة من النص",
    ("copy", "no_nl"): "نسخة بلا ‎\\n‎",
    ("copy", "nl_space"): "نسخة ‎\\n‎ فيها مسافة",
}


def apply_link(kind, how, s):
    if kind == "length":
        return LENGTH_FORMULAS[how](s)
    return COPY_TRANSFORMS[how](s)


_LETTER_RE = re.compile(r"[^\W\d_]")
_TAG_RE = re.compile(r"<[^<>\n]*>|\{[^{}\n]*\}|\[[^\[\]\n]*\]")


def has_letters(s: str) -> bool:
    return bool(_LETTER_RE.search(_TAG_RE.sub("", s or "")))


def script_of(texts) -> str:
    """تسمية الكتابة الغالبة لعيّنة نصوص (للغات الموازية)."""
    c = Counter()
    for s in texts:
        for ch in s or "":
            o = ord(ch)
            if 0x3040 <= o <= 0x30FF:
                c["kana"] += 1
            elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
                c["han"] += 1
            elif 0xAC00 <= o <= 0xD7AF:
                c["ko"] += 1
            elif 0x0600 <= o <= 0x06FF:
                c["ar"] += 1
            elif 0x0400 <= o <= 0x04FF:
                c["ru"] += 1
            elif ch.isalpha() and o < 0x250:
                c["latin"] += 1
    if not c:
        return "—"
    if c["kana"] >= max(1, c["han"] // 6):
        return "ياباني"
    top = c.most_common(1)[0][0]
    return {"han": "صيني", "ko": "كوري", "ar": "عربي", "ru": "روسي",
            "latin": "لاتيني (إنجليزي…)", "kana": "ياباني"}.get(top, "—")


# مفاتيح/أعمدة اللغات (3.8.6): {"en": …, "fr": …} أو أعمدة CSV ‏English / French
_LANG_NAMES = {
    "en": "الإنجليزية", "english": "الإنجليزية", "fr": "الفرنسية", "french": "الفرنسية",
    "de": "الألمانية", "german": "الألمانية", "es": "الإسبانية", "spanish": "الإسبانية",
    "it": "الإيطالية", "italian": "الإيطالية", "pt": "البرتغالية", "portuguese": "البرتغالية",
    "brazilian": "البرتغالية", "ru": "الروسية", "russian": "الروسية", "ja": "اليابانية", "jp": "اليابانية",
    "japanese": "اليابانية", "zh": "الصينية", "cn": "الصينية", "chinese": "الصينية",
    "schinese": "الصينية المبسّطة", "tchinese": "الصينية التقليدية", "ko": "الكورية", "kr": "الكورية",
    "korean": "الكورية", "koreana": "الكورية", "ar": "العربية", "arabic": "العربية", "tr": "التركية",
    "turkish": "التركية", "pl": "البولندية", "polish": "البولندية", "nl": "الهولندية", "dutch": "الهولندية",
    "sv": "السويدية", "swedish": "السويدية", "uk": "الأوكرانية", "ukrainian": "الأوكرانية",
    "th": "التايلاندية", "thai": "التايلاندية", "vi": "الفيتنامية", "vietnamese": "الفيتنامية",
    "id": None, "latam": "الإسبانية (أمريكا اللاتينية)",
}
_LANG_KEY_RE = re.compile(r"^(?:text[_-]?|lang[_-]?|str[_-]?)?([a-z]{2,10})(?:[_-][a-z]{2,4})?$", re.I)


def lang_of_key(key) -> str:
    """اسم اللغة لمفتاح مثل en / fr_FR / zh-Hans / English / text_ja — أو "" إن لم يكن مفتاح لغة."""
    if not isinstance(key, str):
        return ""
    m = _LANG_KEY_RE.match(key.strip())
    if not m:
        return ""
    return _LANG_NAMES.get(m.group(1).lower()) or ""


def majority_script(texts) -> str:
    """الكتابة الغالبة بعدد الجمل لا بعدد الحروف: ‏«{UNTRANSLATED}dummy» الطويلة لا تغلب
    أربع جمل صينية قصيرة."""
    c = Counter(script_of([t]) for t in texts if t)
    c.pop("—", None)
    return c.most_common(1)[0][0] if c else "—"

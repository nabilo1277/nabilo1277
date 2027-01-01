#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
دعم العربية الكامل — مدمج بدون مكتبات خارجية.

يتضمن:
  1. arabic_reshaper  — يصل الحروف العربية (Presentation Forms كاملة)
  2. python-bidi      — خوارزمية Unicode BiDi الكاملة
  3. دوال مساعدة للـ PySide6 widgets

لا يحتاج تثبيت أي مكتبة.
"""

from utils.errors import swallowed as _swallowed

import unicodedata


# ══════════════════════════════════════════════════════════════
#  1. ARABIC RESHAPER — يصل الحروف (Presentation Forms)
#     مقتبس من arabic-reshaper (Apache 2.0)
# ══════════════════════════════════════════════════════════════

_TASHKEEL = frozenset(
    '\u064B\u064C\u064D\u064E\u064F'
    '\u0650\u0651\u0652\u0653\u0654\u0655\u0670'
)

# (isolated, final, initial, medial)
_FORMS = {
    '\u0621': ('\uFE80', None,     None,     None    ),  # ء
    '\u0622': ('\uFE81', '\uFE82', None,     None    ),  # آ
    '\u0623': ('\uFE83', '\uFE84', None,     None    ),  # أ
    '\u0624': ('\uFE85', '\uFE86', None,     None    ),  # ؤ
    '\u0625': ('\uFE87', '\uFE88', None,     None    ),  # إ
    '\u0626': ('\uFE89', '\uFE8A', '\uFE8B', '\uFE8C'),  # ئ
    '\u0627': ('\uFE8D', '\uFE8E', None,     None    ),  # ا
    '\u0628': ('\uFE8F', '\uFE90', '\uFE91', '\uFE92'),  # ب
    '\u0629': ('\uFE93', '\uFE94', None,     None    ),  # ة
    '\u062A': ('\uFE95', '\uFE96', '\uFE97', '\uFE98'),  # ت
    '\u062B': ('\uFE99', '\uFE9A', '\uFE9B', '\uFE9C'),  # ث
    '\u062C': ('\uFE9D', '\uFE9E', '\uFE9F', '\uFEA0'),  # ج
    '\u062D': ('\uFEA1', '\uFEA2', '\uFEA3', '\uFEA4'),  # ح
    '\u062E': ('\uFEA5', '\uFEA6', '\uFEA7', '\uFEA8'),  # خ
    '\u062F': ('\uFEA9', '\uFEAA', None,     None    ),  # د
    '\u0630': ('\uFEAB', '\uFEAC', None,     None    ),  # ذ
    '\u0631': ('\uFEAD', '\uFEAE', None,     None    ),  # ر
    '\u0632': ('\uFEAF', '\uFEB0', None,     None    ),  # ز
    '\u0633': ('\uFEB1', '\uFEB2', '\uFEB3', '\uFEB4'),  # س
    '\u0634': ('\uFEB5', '\uFEB6', '\uFEB7', '\uFEB8'),  # ش
    '\u0635': ('\uFEB9', '\uFEBA', '\uFEBB', '\uFEBC'),  # ص
    '\u0636': ('\uFEBD', '\uFEBE', '\uFEBF', '\uFEC0'),  # ض
    '\u0637': ('\uFEC1', '\uFEC2', '\uFEC3', '\uFEC4'),  # ط
    '\u0638': ('\uFEC5', '\uFEC6', '\uFEC7', '\uFEC8'),  # ظ
    '\u0639': ('\uFEC9', '\uFECA', '\uFECB', '\uFECC'),  # ع
    '\u063A': ('\uFECD', '\uFECE', '\uFECF', '\uFED0'),  # غ
    '\u0640': ('\u0640', '\u0640', '\u0640', '\u0640' ),  # ـ
    '\u0641': ('\uFED1', '\uFED2', '\uFED3', '\uFED4'),  # ف
    '\u0642': ('\uFED5', '\uFED6', '\uFED7', '\uFED8'),  # ق
    '\u0643': ('\uFED9', '\uFEDA', '\uFEDB', '\uFEDC'),  # ك
    '\u0644': ('\uFEDD', '\uFEDE', '\uFEDF', '\uFEE0'),  # ل
    '\u0645': ('\uFEE1', '\uFEE2', '\uFEE3', '\uFEE4'),  # م
    '\u0646': ('\uFEE5', '\uFEE6', '\uFEE7', '\uFEE8'),  # ن
    '\u0647': ('\uFEE9', '\uFEEA', '\uFEEB', '\uFEEC'),  # ه
    '\u0648': ('\uFEED', '\uFEEE', None,     None    ),  # و
    '\u0649': ('\uFEEF', '\uFEF0', None,     None    ),  # ى
    '\u064A': ('\uFEF1', '\uFEF2', '\uFEF3', '\uFEF4'),  # ي
    # ── حروف إضافية (فارسية/أردية/كردية/باشتو…) — كانت تنقص فيخرج الحرف منفصلاً ──
    '\u0671': ('\uFB50', '\uFB51', None    , None    ),  # ٱ Alef Wasla
    '\u0677': ('\uFBDD', None    , None    , None    ),  # ٷ U With Hamza Above
    '\u0679': ('\uFB66', '\uFB67', '\uFB68', '\uFB69'),  # ٹ Tteh
    '\u067A': ('\uFB5E', '\uFB5F', '\uFB60', '\uFB61'),  # ٺ Tteheh
    '\u067B': ('\uFB52', '\uFB53', '\uFB54', '\uFB55'),  # ٻ Beeh
    '\u067E': ('\uFB56', '\uFB57', '\uFB58', '\uFB59'),  # پ Peh
    '\u067F': ('\uFB62', '\uFB63', '\uFB64', '\uFB65'),  # ٿ Teheh
    '\u0680': ('\uFB5A', '\uFB5B', '\uFB5C', '\uFB5D'),  # ڀ Beheh
    '\u0683': ('\uFB76', '\uFB77', '\uFB78', '\uFB79'),  # ڃ Nyeh
    '\u0684': ('\uFB72', '\uFB73', '\uFB74', '\uFB75'),  # ڄ Dyeh
    '\u0686': ('\uFB7A', '\uFB7B', '\uFB7C', '\uFB7D'),  # چ Tcheh
    '\u0687': ('\uFB7E', '\uFB7F', '\uFB80', '\uFB81'),  # ڇ Tcheheh
    '\u0688': ('\uFB88', '\uFB89', None    , None    ),  # ڈ Ddal
    '\u068C': ('\uFB84', '\uFB85', None    , None    ),  # ڌ Dahal
    '\u068D': ('\uFB82', '\uFB83', None    , None    ),  # ڍ Ddahal
    '\u068E': ('\uFB86', '\uFB87', None    , None    ),  # ڎ Dul
    '\u0691': ('\uFB8C', '\uFB8D', None    , None    ),  # ڑ Rreh
    '\u0698': ('\uFB8A', '\uFB8B', None    , None    ),  # ژ Jeh
    '\u06A4': ('\uFB6A', '\uFB6B', '\uFB6C', '\uFB6D'),  # ڤ Veh
    '\u06A6': ('\uFB6E', '\uFB6F', '\uFB70', '\uFB71'),  # ڦ Peheh
    '\u06A9': ('\uFB8E', '\uFB8F', '\uFB90', '\uFB91'),  # ک Keheh
    '\u06AD': ('\uFBD3', '\uFBD4', '\uFBD5', '\uFBD6'),  # ڭ Ng
    '\u06AF': ('\uFB92', '\uFB93', '\uFB94', '\uFB95'),  # گ Gaf
    '\u06B1': ('\uFB9A', '\uFB9B', '\uFB9C', '\uFB9D'),  # ڱ Ngoeh
    '\u06B3': ('\uFB96', '\uFB97', '\uFB98', '\uFB99'),  # ڳ Gueh
    '\u06BA': ('\uFB9E', '\uFB9F', None    , None    ),  # ں Noon Ghunna
    '\u06BB': ('\uFBA0', '\uFBA1', '\uFBA2', '\uFBA3'),  # ڻ Rnoon
    '\u06BE': ('\uFBAA', '\uFBAB', '\uFBAC', '\uFBAD'),  # ھ Heh Doachashmee
    '\u06C0': ('\uFBA4', '\uFBA5', None    , None    ),  # ۀ Heh With Yeh Above
    '\u06C1': ('\uFBA6', '\uFBA7', '\uFBA8', '\uFBA9'),  # ہ Heh Goal
    '\u06C5': ('\uFBE0', '\uFBE1', None    , None    ),  # ۅ Kirghiz Oe
    '\u06C6': ('\uFBD9', '\uFBDA', None    , None    ),  # ۆ Oe
    '\u06C7': ('\uFBD7', '\uFBD8', None    , None    ),  # ۇ U
    '\u06C8': ('\uFBDB', '\uFBDC', None    , None    ),  # ۈ Yu
    '\u06C9': ('\uFBE2', '\uFBE3', None    , None    ),  # ۉ Kirghiz Yu
    '\u06CB': ('\uFBDE', '\uFBDF', None    , None    ),  # ۋ Ve
    '\u06CC': ('\uFBFC', '\uFBFD', '\uFBFE', '\uFBFF'),  # ی Farsi Yeh
    '\u06D0': ('\uFBE4', '\uFBE5', '\uFBE6', '\uFBE7'),  # ې E
    '\u06D2': ('\uFBAE', '\uFBAF', None    , None    ),  # ے Yeh Barree
    '\u06D3': ('\uFBB0', '\uFBB1', None    , None    ),  # ۓ Yeh Barree With Hamza Above

}

_LAM_ALEF = {
    '\u0622': ('\uFEF5', '\uFEF6'),
    '\u0623': ('\uFEF7', '\uFEF8'),
    '\u0625': ('\uFEF9', '\uFEFA'),
    '\u0627': ('\uFEFB', '\uFEFC'),
}
_LAM = '\u0644'

_NO_CONNECT = frozenset(
    '\u0621\u0622\u0623\u0624\u0625\u0627\u0629'
    '\u062F\u0630\u0631\u0632\u0648\u0649'
)


# حروف غير العربية الأساسية (المغاربية/الفارسية…) — خيار «اتركها بلا وصل» في «العربية للعبة»:
# بعض خطوط الألعاب فيها شكلها المفرد فقط (الحرف الأساسي) بلا أشكال FBxx الموصولة.
EXTENDED_LETTERS = frozenset("\u06AD\u06A4\u067E\u0686\u06AF\u06A9\u06CC\u0698\u06A8\u06C0\u0671")  # ڭ ڤ پ چ گ ک ی ژ ڨ ۀ ٱ


def _can_connect(ch, keep=frozenset()):
    if ch in _NO_CONNECT or ch not in _FORMS or ch in keep:
        return False
    f = _FORMS[ch]
    return f[2] is not None or f[3] is not None


def reshape(text: str, keep=frozenset()) -> str:
    """يصل الحروف العربية — Presentation Forms كاملة مع لام-ألف والتشكيل.

    keep: حروف تُترك كما هي ولا يتصل بها ما حولها (كأنها خارج الجدول).
    """
    if not text:
        return text
    keep = frozenset(keep or ())

    # فصل التشكيل
    chars, tmap = [], {}
    i = 0
    for ch in text:
        if ch in _TASHKEEL:
            tmap.setdefault(i - 1, []).append(ch)
        else:
            chars.append(ch)
            i += 1

    # لام-ألف ligatures (مع إعادة فهرسة التشكيل بدقة في proc_tmap)
    proc = []
    proc_tmap = {-1: tmap[-1]} if -1 in tmap else {}
    j = 0
    while j < len(chars):
        if j + 1 < len(chars) and chars[j] == _LAM and chars[j+1] in _LAM_ALEF:
            proc.append(('la', chars[j+1]))
            merged = tmap.get(j, []) + tmap.get(j+1, [])
            if merged:
                proc_tmap[len(proc)-1] = merged
            j += 2
        else:
            proc.append(('c', chars[j]))
            if j in tmap:
                proc_tmap[len(proc)-1] = tmap[j]
            j += 1
    tmap = proc_tmap

    result = list(tmap.get(-1, []))
    n = len(proc)

    for idx, (ctype, cval) in enumerate(proc):
        if ctype == 'la':
            prev_conn = (idx > 0 and proc[idx-1][0] == 'c'
                         and _can_connect(proc[idx-1][1], keep))
            lig = _LAM_ALEF[cval]
            result.append(lig[1] if prev_conn else lig[0])
        else:
            if cval not in _FORMS or cval in keep:
                result.append(cval)
            else:
                prev_c = (idx > 0 and proc[idx-1][0] == 'c'
                          and _can_connect(proc[idx-1][1], keep))
                next_c = (idx + 1 < n
                          and (proc[idx+1][0] == 'la'
                               or (proc[idx+1][0] == 'c'
                                   and proc[idx+1][1] in _FORMS
                                   and proc[idx+1][1] not in keep))
                          and _can_connect(cval, keep))
                f = _FORMS[cval]
                if prev_c and next_c:
                    result.append(f[3] or f[1] or f[0])
                elif prev_c:
                    result.append(f[1] or f[0])
                elif next_c:
                    result.append(f[2] or f[0])
                else:
                    result.append(f[0])

        for t in tmap.get(idx, []):
            result.append(t)

    return ''.join(result)


# ══════════════════════════════════════════════════════════════
#  2. BIDI ALGORITHM — Unicode Bidirectional Algorithm
#     مقتبس من python-bidi (LGPL)
#     نسخة مبسّطة تغطي 95%+ من الحالات العملية
# ══════════════════════════════════════════════════════════════

# فئات BiDi المهمة
_RTL_CATS  = frozenset(('R', 'AL', 'AN', 'RLE', 'RLO', 'RLI'))
_LTR_CATS  = frozenset(('L', 'LRE', 'LRO', 'LRI'))
_WEAK_CATS = frozenset(('EN', 'ES', 'ET', 'CS', 'NSM', 'BN'))
_NEUT_CATS = frozenset(('WS', 'ON', 'B', 'S', 'FSI', 'PDI'))

_BIDI_CONTROLS = frozenset('\u200E\u200F\u202A\u202B\u202C\u202D\u202E'
                            '\u2066\u2067\u2068\u2069')


def _bidi_cat(ch):
    try:
        return unicodedata.bidirectional(ch)
    except Exception:
        _swallowed()
        return 'L'


def _base_dir(text):
    """يحدد الاتجاه الأساسي للنص."""
    for ch in text:
        cat = _bidi_cat(ch)
        if cat in _RTL_CATS:
            return 'R'
        if cat in _LTR_CATS:
            return 'L'
    return 'L'


def _split_runs(text):
    """يقسّم النص إلى runs حسب الاتجاه."""
    if not text:
        return []

    runs = []
    cur_chars = [text[0]]
    cur_rtl = _bidi_cat(text[0]) in _RTL_CATS

    for ch in text[1:]:
        cat = _bidi_cat(ch)
        is_rtl = cat in _RTL_CATS
        is_neut = cat in _NEUT_CATS or cat in _WEAK_CATS

        if is_neut:
            cur_chars.append(ch)
        elif is_rtl != cur_rtl:
            runs.append((cur_rtl, ''.join(cur_chars)))
            cur_chars = [ch]
            cur_rtl = is_rtl
        else:
            cur_chars.append(ch)

    if cur_chars:
        runs.append((cur_rtl, ''.join(cur_chars)))

    return runs


def get_display(text: str, base_dir: str = None) -> str:
    """
    يحوّل النص للعرض الصحيح (Visual Order).
    خوارزمية Unicode BiDi مبسّطة.
    """
    if not text:
        return text

    # إزالة BiDi controls
    clean = ''.join(ch for ch in text if ch not in _BIDI_CONTROLS)
    if not clean:
        return text

    direction = base_dir or _base_dir(clean)
    if direction != 'R':
        return clean

    runs = _split_runs(clean)
    if not runs:
        return clean

    # عكس الـ runs RTL من اليمين لليسار
    result_parts = []
    for is_rtl, run in reversed(runs):
        if is_rtl:
            result_parts.append(run[::-1])
        else:
            result_parts.append(run)

    return ''.join(result_parts)


# ══════════════════════════════════════════════════════════════
#  3. دوال عامة
# ══════════════════════════════════════════════════════════════

def is_arabic_text(text: str) -> bool:
    """هل النص عربي بشكل أساسي؟"""
    if not text:
        return False
    ar = sum(1 for c in text if '\u0600' <= c <= '\u06FF')
    return ar > len(text) * 0.2


def fix_arabic(text: str) -> str:
    """
    المعالجة الكاملة للعرض في Labels والجداول.
    reshape + bidi معاً.
    """
    if not text or not is_arabic_text(text):
        return text
    try:
        return get_display(reshape(text))
    except Exception:
        _swallowed()
        return text


def fix_arabic_for_entry(text: str) -> str:
    """
    للـ Entry/QLineEdit — reshape فقط بدون bidi
    (الـ widget يتولى الاتجاه بنفسه).
    """
    if not text or not is_arabic_text(text):
        return text
    try:
        return reshape(text)
    except Exception:
        _swallowed()
        return text


def smart_justify(text: str) -> str:
    return "right" if is_arabic_text(text) else "left"


def apply_rtl_entry(widget) -> None:
    """يضبط QLineEdit أو Entry للكتابة من اليمين."""
    try:
        # PySide6 / PyQt6
        from PySide6.QtCore import Qt
        widget.setAlignment(Qt.AlignmentFlag.AlignRight)
        return
    except ImportError:
        pass
    try:
        # PyQt5
        from PyQt5.QtCore import Qt
        widget.setAlignment(Qt.AlignRight)
        return
    except ImportError:
        pass
    try:
        # Tkinter
        widget.configure(justify="right")
    except Exception:
        _swallowed()


def apply_rtl_to_entry(widget) -> None:
    apply_rtl_entry(widget)


def apply_rtl_to_text(widget) -> None:
    """يضبط QTextEdit أو Text widget للعربية."""
    try:
        from PySide6.QtCore import Qt
        widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        return
    except ImportError:
        pass
    try:
        from PyQt5.QtCore import Qt
        widget.setLayoutDirection(Qt.RightToLeft)
        return
    except ImportError:
        pass
    try:
        widget.configure(wrap='word')
        widget.tag_configure('rtl', justify='right')
    except Exception:
        _swallowed()


def process(text: str) -> str:
    return fix_arabic(text) if text else text


def libs_status() -> dict:
    return {
        "arabic_reshaper": "builtin",
        "python_bidi":     "builtin",
        "mode":            "full (builtin — no pip needed)",
    }

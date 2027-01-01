#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
محاكاة رؤية اللاعب — كيف يظهر النص العربي في لعبة لا تدعم العربية.
بلا PySide6: دوال نصية خالصة تُختبر مستقلة وتُستخدم من الواجهة.

خمس حالات عرض:

  rtl_native  لعبة تدعم RTL — المرجع الصحيح (تشكيل + ترتيب منطقي)
  fixed       لعبة LTR بعد التعريب (تشكيل + قلب بصري) — الهدف الذي نصنعه
  raw         لعبة LTR بلا دعم: ترتيب مقلوب حرفاً حرفاً، تشكيل عشوائي
  isolated    محرك بلا shaping: كل حرف بشكله المعزول (مقطّع)
  tofu        خط اللعبة لا يملك الحروف: مربعات وسطور فارغة
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from dataclasses import dataclass
from typing import Dict, List, Tuple

try:
    from utils.arabic_support import reshape as _reshape
except Exception:                                    # pragma: no cover
    _swallowed()
    def _reshape(t):
        return t

try:
    from utils.ltr_game_flip import flip_for_ltr_game as _flip
except Exception:                                    # pragma: no cover
    _swallowed()
    def _flip(t):
        return t

try:
    from utils.arabic_shaper import ARABIC_FORMS as _FORMS
except Exception:                                    # pragma: no cover
    _swallowed()
    _FORMS = {}


# ══════════════════════════════════════════════════════════════════
#  تعريف الحالات
# ══════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Mode:
    key: str
    name_ar: str
    name_en: str
    note_ar: str
    broken: bool          # هل هذا عرض «معطوب» بالنسبة للاعب؟


MODES: Dict[str, Mode] = {
    "rtl_native": Mode(
        "rtl_native", "لعبة تدعم العربية", "Native RTL",
        "المحرك يدعم RTL/BiDi — هذا هو الشكل الصحيح المرجعي.", broken=False),
    "fixed": Mode(
        "fixed", "بعد التعريب (LTR)", "Fixed for LTR engine",
        "وصل الحروف + قلب الترتيب البصري + حماية الوسوم — ما يفعله زر «قلب LTR».", broken=False),
    "raw": Mode(
        "raw", "لعبة LTR بلا دعم", "LTR engine, no support",
        "المحرك يوصل الحروف لكنه لا يعرف BiDi ⇒ الجملة تُرسم من اليسار فتُقرأ مقلوبة.", broken=True),
    "isolated": Mode(
        "isolated", "محرك بلا وصل", "No shaping",
        "لا shaping ولا BiDi: حروف معزولة وترتيب مقلوب ⇒ نص مقطّع لا يُقرأ.", broken=True),
    "tofu": Mode(
        "tofu", "خط بلا عربية", "Font without Arabic",
        "خط اللعبة لا يملك محارف عربية ⇒ مربعات فارغة أو لا شيء.", broken=True),
}

MODE_ORDER: Tuple[str, ...] = ("raw", "isolated", "tofu", "fixed", "rtl_native")


# ══════════════════════════════════════════════════════════════════
#  أدوات نصية
# ══════════════════════════════════════════════════════════════════

ARABIC_RANGE = ((0x0600, 0x06FF), (0x0750, 0x077F),
                (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))

TOFU_CHAR = "□"        # ما ترسمه معظم المحركات عند غياب الحرف
MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{",
          "<": ">", ">": "<", "«": "»", "»": "«"}


def is_arabic_char(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ARABIC_RANGE)


def has_arabic(text: str) -> bool:
    return any(is_arabic_char(c) for c in (text or ""))


def reverse_visual(text: str) -> str:
    """
    يقلب السطر بصرياً **بلا** وصل حروف وأبسط من flip_for_ltr_game:
    هذا ما يفعله محرك ساذج يرسم المقاطع من اليسار. الأسطر تُقلب منفصلة.
    """
    if not text:
        return text
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        out.append("".join(MIRROR.get(c, c) for c in reversed(line)))
    return "\n".join(out)


def to_isolated(text: str) -> str:
    """يحوّل كل حرف عربي إلى شكله المعزول (بلا وصل) — محاكاة محرك بلا shaping."""
    if not text:
        return text
    out = []
    for ch in text:
        form = _FORMS.get(ch)
        out.append(form[0] if form and form[0] else ch)
    return "".join(out)


def to_tofu(text: str, latin_ok: bool = True) -> str:
    """
    يستبدل الحروف العربية بمربعات (كخط لا يغطي العربية).
    اللاتيني والأرقام والمسافات تبقى كما هي لأن الخط يغطيها عادةً.
    """
    if not text:
        return text
    out = []
    for ch in text:
        if is_arabic_char(ch):
            out.append(TOFU_CHAR)
        elif latin_ok:
            out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def count_uncovered(text: str, covered: str) -> int:
    """عدد الحروف التي لا يغطيها الخط (تقدير من نص المرجع)."""
    return sum(1 for c in (text or "") if is_arabic_char(c))


# ══════════════════════════════════════════════════════════════════
#  المحاكاة
# ══════════════════════════════════════════════════════════════════

@dataclass
class SimResult:
    text: str                 # النص كما سيُرسم فعلياً
    mode: str
    broken: bool
    note: str
    arabic_letters: int = 0
    hidden_by_font: int = 0   # حروف ستظهر مربعات


def simulate(text: str, mode: str = "raw") -> SimResult:
    """يُرجع النص النهائي الذي سيراه اللاعب في هذه الحالة."""
    if mode not in MODES:
        mode = "raw"

    if mode == "rtl_native":
        # محرك يدعم RTL يتولّى التشكيل والترتيب بنفسه ⇒ نمرّر النص المنطقي كما هو
        out = text or ""
        note = MODES[mode].note_ar
        hidden = 0
    elif mode == "fixed":
        # بعد التعريب: وصل + قلب بصري (ما يفعله زر «قلب LTR»)
        out = _flip(text or "")
        note = MODES[mode].note_ar
        hidden = 0
    elif mode == "isolated":
        # محرك بلا وصل ولا BiDi: الحروف معزولة والترتيب منطقي ⇒ تُرسم من اليسار
        out = to_isolated(text or "")
        note = MODES[mode].note_ar
        hidden = 0
    elif mode == "tofu":
        out = to_tofu(text or "")
        note = MODES[mode].note_ar
        hidden = count_uncovered(text, out)
    else:
        # raw: المحرك يوصل الحروف (shaping) لكنه يرسم السلسلة كما هي من اليسار
        # (بلا BiDi) ⇒ الكلمات تظهر بترتيب معكوس. هذا هو الشكل الشائع في الألعاب.
        out = _reshape(text or "")
        note = MODES[mode].note_ar
        hidden = 0

    return SimResult(text=out, mode=mode, broken=MODES[mode].broken,
                     note=note, arabic_letters=count_uncovered(text or "", ""),
                     hidden_by_font=hidden)


def simulate_all(text: str) -> Dict[str, SimResult]:
    """كل الحالات دفعة واحدة — للمقارنة والعرض الجماعي."""
    return {k: simulate(text, k) for k in MODE_ORDER}


# ══════════════════════════════════════════════════════════════════
#  قياس الفيض (بلا Qt: تقدير نسبي يُستخدم للتحذير المبكر)
# ══════════════════════════════════════════════════════════════════

def estimate_overflow(text_units: float, box_units: float) -> float:
    """
    نسبة الفيض المتوقّعة: > 0 تعني أن النص يتجاوز الصندوق.
    تُستخدم في تقرير QA وفي المعاينة كمؤشّر (المعاينة الدقيقة تقيسها Qt).
    """
    if box_units <= 0:
        return 0.0
    return max(0.0, (text_units - box_units) / box_units)


def wrap_lines(text: str, max_chars: int) -> List[str]:
    """تقسيم تقديري للأسطر (بالمحارف) — للاختبار وللتقارير النصية."""
    if max_chars <= 0:
        return [text] if text else []
    lines: List[str] = []
    for paragraph in (text or "").split("\n"):
        words, cur = paragraph.split(" "), ""
        for w in words:
            candidate = (cur + " " + w) if cur else w
            if len(candidate) <= max_chars:
                cur = candidate
            else:
                if cur:
                    lines.append(cur)
                cur = w
        lines.append(cur)
    return lines

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ترجمة الأسطر **حول** الرموز المحمية — بلا إخفائها ولا إسقاطها.

المشكلة التي حلّها هذا الملف (مقيسة على Argos الحقيقي)
=====================================================
نماذج Argos تُسقط الرموز المحمية أو تُفسدها. جرّبت سبعة أنماط إخفاء
(`\\ue0001\\ue001` · `__1__` · `<1>` · `{1}` · `%1%` · `#1#` · `⟦1⟧`) و`[E]` نفسه:
**كلها** ضاعت أو تحوّلت، ومرة خرج النص كله شرطات سفلية `_____`.

الحل: لا نرسل الرمز إلى النموذج إطلاقاً.
  1. نُحمّي النص بالمحمي القائم (فيصير `__1__` مكان `<b>` وهكذا).
  2. **نُجزّئ** النص المَحمي على الرموز: [نص قابل للترجمة] [رمز] [نص] [رمز] …
  3. نترجم المقاطع النصية فقط — كلها في دفعة واحدة (لا نُبطئ العمل).
  4. نُعيد تركيب السطر بالترتيب نفسه: الرموز في مواضعها حرفياً، والمقاطع مترجمة.

النتيجة: الرمز لا يضيع ولا يتحرك، والسطر يُترجم كاملاً حوله. والمواضع تبقى صحيحة
حتى في العربية (RTL) لأن الرموز تُلصق كما هي بلا أن يراها النموذج.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

#: نمط الرموز التي يولّدها TextProtector (البادئة واللاحقة `__`).
PLACEHOLDER_RE = re.compile(r"__\d+__")

#: أقل عدد حروف حقيقية يستحق الترجمة (وإلا نُبقي المقطع كما هو).
_WORDY = re.compile(r"[^\W\d_]")


def split_masked(masked: str) -> List[Tuple[bool, str]]:
    """يُجزّئ نصاً محمياً إلى [(هل هو رمز؟, النص)].

    `split_masked("اضغط __1__ لإغلاق __2__")` ⇒
        [(False, "اضغط "), (True, "__1__"), (False, " لإغلاق "), (True, "__2__")]
    """
    if not masked:
        return []
    out: List[Tuple[bool, str]] = []
    pos = 0
    for m in PLACEHOLDER_RE.finditer(masked):
        if m.start() > pos:
            out.append((False, masked[pos:m.start()]))
        out.append((True, m.group(0)))
        pos = m.end()
    if pos < len(masked):
        out.append((False, masked[pos:]))
    return out


def plan_segments(masked_lines: Sequence[str]) -> Tuple[List[str], List[List[object]]]:
    """يبني خطة: قائمة النصوص المطلوب ترجمتها + بنية إعادة التركيب لكل سطر.

    يُرجع `(texts, plans)` حيث `plans[i]` = [("t", فهرس النص) | ("k", نص الرمز)].
    """
    texts: List[str] = []
    plans: List[List[object]] = []
    for line in masked_lines:
        plan: List[object] = []
        for is_tok, piece in split_masked(line):
            if is_tok:
                plan.append(("k", piece))
            else:
                # نفصل المسافات عن النص: المسافة تبقى كما هي، والنواة تُترجم.
                # لولا ذلك لأكل النموذج المسافات المحيطة بالرموز فالتصقت الكلمات.
                lead = piece[:len(piece) - len(piece.lstrip())]
                trail = piece[len(piece.rstrip()):]
                core = piece.strip()
                if lead:
                    plan.append(("k", lead))
                if core and _WORDY.search(core):
                    plan.append(("t", len(texts)))
                    texts.append(core)
                elif core:
                    plan.append(("k", core))   # ترقيم فقط ⇒ يبقى كما هو
                if trail:
                    plan.append(("k", trail))
        plans.append(plan)
    return texts, plans


def rebuild(plan: List[object], translated: Sequence[str]) -> str:
    """يُعيد تركيب السطر من الخطة والمقاطع المترجمة."""
    parts: List[str] = []
    for kind, value in plan:
        if kind == "t":
            seg = translated[value] if value < len(translated) else ""
            parts.append(seg if seg else "")
        else:
            parts.append(str(value))
    return "".join(parts)


def translate_masked_lines(masked_lines: Sequence[str],
                           translate_many) -> List[str]:
    """يترجم أسطراً محمية مع الحفاظ التام على الرموز.

    `translate_many(list[str]) -> list[str]` — دالة الدفعة (طلب واحد للنموذج).
    """
    texts, plans = plan_segments(masked_lines)
    translated = translate_many(texts) if texts else []
    if len(translated) != len(texts):
        raise ValueError("عدد المقاطع المترجمة لا يطابق المطلوب")
    return [rebuild(plan, translated) for plan in plans]


# ══════════════════════════════════════════════════════════════════
#  حاجز الجودة: رفض الناتج التالف بدل كتابته في المشروع
# ══════════════════════════════════════════════════════════════════

_CORRUPT_RUN = re.compile(r"_{4,}")


def looks_corrupted(source: str, output: str) -> bool:
    """هل هذا الناتج تالف؟

    شوهد فعلياً مع Argos: سطر محمي بالكامل في الرموز يعود هكذا
        <b>________________</b>_______________________________________{name}_____
    وهذا نص لا يجوز كتابته في ملف لعبة. القاعدة صريحة:
      • سلسلة شرطات سفلية (4+) ظهرت والنص الأصلي لا يحويها ⇒ تالف.
      • عدد «__» تضاعف بفارق كبير ⇒ رموز مشوّهة.
      • تكرار الرمز نفسه 8 مرات أو أكثر ⇒ تالف.
    """
    src = source or ""
    out = output or ""
    if _CORRUPT_RUN.search(out) and not _CORRUPT_RUN.search(src):
        return True
    if out.count("__") > src.count("__") + 2:
        return True
    if re.search(r"(.)\1{7,}", out) and not re.search(r"(.)\1{7,}", src):
        return True
    return False


def mark_corrupted(sources: Sequence[str], outputs: Sequence[Optional[str]]) -> List[Optional[str]]:
    """يحوّل النواتج التالفة إلى None (فيسجّلها المحرك ❌ ولا يكتبها)."""
    res: List[Optional[str]] = []
    for src, out in zip(sources, outputs):
        if out is None:
            res.append(None)
        elif looks_corrupted(src, out):
            res.append(None)
        else:
            res.append(out)
    return res


# ══════════════════════════════════════════════════════════════════
#  إعادة محاولة قصيرة: Argos يُرجع بعض العبارات القصيرة بلا ترجمة
# ══════════════════════════════════════════════════════════════════

_END_PUNCT = ".!?:;؟،…"


_LETTERS = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def _words(text: str) -> int:
    """عدد الكلمات الحقيقية (حرفان فأكثر) — الأرقام والرموز لا تُحتسب."""
    return len(_LETTERS.findall(text or ""))


def needs_retry(source: str, output: str) -> bool:
    """هل عاد النص كما هو تماماً بلا ترجمة؟ (مقيس: `Iron Sword` ⇒ `Iron Sword`)

    Argos (Marian) لا يُترجم بعض العبارات الاسمية القصيرة بلا علامة نهاية،
    بينما يترجمها مع نقطة: `Iron Sword.` ⇒ «السيف الحديدي». لذلك نُعيد المحاولة
    بنقطة **فقط** حين لا تغيّر النتيجة شيئاً — لا نغيّر أي سطر تُرجم فعلاً.
    الشرطان: كلمتان أو أكثر، وبلا علامة نهاية أصلية (كي لا نفسد نصاً سليماً).
    """
    src = (source or "").strip()
    out = (output or "").strip()
    if not src or not out:
        return False
    if src.casefold() != out.casefold():
        return False
    if src.rstrip()[-1:] in _END_PUNCT:
        return False
    return _words(src) >= 2

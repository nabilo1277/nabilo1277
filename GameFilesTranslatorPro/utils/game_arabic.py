#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تجهيز العربية للألعاب التي لا تدعم العربية.

المحرك الذي لا يدعم العربية يرسم السلسلة حرفاً حرفاً من اليسار، بلا وصل وبلا اتجاه.
لذلك نكتب النص في الجدول بترتيبه *البصري* وبأشكال الحروف المتصلة. يعالج كل المشاكل المعروفة:

  1. الحروف مقطّعة         ← وصل (Presentation Forms) مع لام-ألف.
  2. الكلمات معكوسة        ← قلب السطر، والإنجليزي والأرقام (1,000 / 3.5 / 10%) تبقى مقروءة.
  3. الأسطر معكوسة         ← كل سطر يُقلب وحده — يشمل «\\n» المكتوبة داخل النص (كانت تُعامَل
                              كرمز داخل سطر واحد فتنعكس الأسطر: آخر الجملة في الأعلى).
  4. الالتفاف التلقائي      ← لفّ منطقي بطول سطر اللعبة قبل القلب (وإلا لفّ المحرك النص المقلوب
                              فظهرت نهاية الجملة في السطر الأول).
  5. الرموز والوسوم         ← كتل ذرّية لا تُقلب من الداخل؛ الوسم المزدوج المقطوع باللفّ يُغلق في آخر
                              السطر ويُفتح في أول التالي.
  6. الأقواس               ← تُعكس شكلاً ( ) [ ] « ».
  7. التشكيل               ← يُحذف اختيارياً (خطوط الألعاب لا تضعه فوق الحرف).
  8. الترقيم العربي        ← ، ؛ ؟ تُستبدل اختيارياً بـ , ; ? للخطوط التي لا تملكها.
  9. رموز الاتجاه الخفية   ← تُحذف (تظهر مربعات في اللعبة).
 10. التجهيز مرتين         ← النص المجهّز (فيه أشكال عرض) لا يُجهّز ثانية؛ والإرجاع يعيده مقروءاً.

بلا PySide6 — المنطق فقط.
"""
from __future__ import annotations

import re
import math
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Tuple

from utils.arabic_support import EXTENDED_LETTERS
from utils.ltr_game_flip import (PROTECT_RE, _B_CLOSE, _B_OPEN, _CLOSE, _CS, _ET, _MIRROR, _OPEN,
                                 _find_tag_pairs, _flip_line, has_arabic)

# ── فواصل الأسطر بكل أشكالها في ملفات الألعاب ────────────────────────────
NL_RE = re.compile(r"(\\r\\n|\\n|\r\n|\n|\r|<br\s*/?>)", re.IGNORECASE)
_NL_CHOICES = ("\\n", "\n", "<br>")

# أشكال العرض الحقيقية فقط. FDF0–FDFF كتلة *ليغاتورات* يكتبها الناس في نص منطقي عادي
# (ﷲ ﷺ ﷻ)، فعدّها «مجهّزة» كان يمنع تجهيز السطر كله بصمت. وFEFF هو BOM لا شكل حرف.
_PRESENTATION = re.compile(r"[\uFB50-\uFDEF\uFE70-\uFEFC]")
_BASE_ARABIC = re.compile(r"[\u0621-\u064A\u0671-\u06D3]")
# حروف «يجب» أن تصير أشكال عرض عند التجهيز: الحروف الأساسية بلا التطويل (ـ لا شكل عرض له)
# وبلا الحروف الموسّعة (ڭ ڤ پ… قد تُترك عمداً بخيار، وڨ لا شكل لها أصلاً).
# وجود أحدها بجانب أشكال العرض ⇒ سطر عُدّل بعد التجهيز (MIXED).
_MUST_SHAPE = re.compile(r"[\u0621-\u063F\u0641-\u064A]")

# ── ليغاتورات كاملة الكلمة (FDF0–FDFF): لا خط لعبة يحملها → تُفكّ إلى حروف عادية ──
LIGATURES = {
    "\uFDF2": "الله",                        # ﷲ
    "\uFDF3": "أكبر",                        # ﷳ
    "\uFDF4": "محمد",                        # ﷴ
    "\uFDF5": "صلى الله عليه وسلم",           # ﷵ
    "\uFDF6": "رسول",                        # ﷶ
    "\uFDF7": "عليه",                        # ﷷ
    "\uFDF8": "وسلم",                        # ﷸ
    "\uFDF9": "صلى",                         # ﷹ
    "\uFDFA": "صلى الله عليه وسلم",           # ﷺ
    "\uFDFB": "جل جلاله",                    # ﷻ
    "\uFDFC": "ريال",                        # ﷼ (NFKC يعطي حروفاً فارسية)
}
_LIG_RE = re.compile("[" + "".join(LIGATURES) + "]")


def decompose_ligatures(text: str) -> str:
    """يفكّ ليغاتورات الكلمات (ﷲ ﷺ ﷻ …) إلى حروف، ليعمل الوصل والقلب وتحملها خطوط الألعاب."""
    return _LIG_RE.sub(lambda m: LIGATURES[m.group()], text or "")
_INVISIBLE = re.compile("[\u200B-\u200F\u202A-\u202E\u2066-\u2069\u061C\uFEFF]")
_TASHKEEL_RE = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_AR_PUNCT = str.maketrans({"،": ",", "؛": ";", "؟": "?"})
# وسوم تنسيق لا تُرسم (عرضها صفر عند حساب طول السطر)
_ZERO_W = re.compile(r"<(?!/?[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFC])[^<>\n]+>|\[/[A-Za-z_]\w*\]|\[(?:b|i|u|s|color|size|font|url|center|sup|sub)"
                     r"(?:[= ][^\]\n]*)?\]", re.IGNORECASE)
_MASK_BASE = 0xF0000                       # محارف خاصة (Plane 15) لإخفاء الرموز أثناء التقسيم


@dataclass
class Options:
    width: int = 0                 # عرض تقديري بالحروف · 0 = بلا لفّ
    newline: str = "\\n"           # الفاصل الذي يُدرج عند اللفّ (كما في ملف اللعبة)
    strip_tashkeel: bool = True
    latin_punct: bool = False
    keep_extended: bool = False    # ڭ ڤ پ چ گ… تبقى بلا وصل (لخطوط الألعاب التي لا تحوي أشكالها)
    pixel_width: float = 0.0       # عرض بالبكسل عند توفر خط اللعبة الحقيقي
    measure: Optional[Callable[[str], float]] = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict:
        # لا نحفظ دالة القياس (قد تحمل QRawFont) في الإعدادات أو التقدم.
        return {"width": self.width, "newline": self.newline,
                "strip_tashkeel": self.strip_tashkeel, "latin_punct": self.latin_punct,
                "keep_extended": self.keep_extended, "pixel_width": self.pixel_width}

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "Options":
        d = dict(d or {})
        nl = d.get("newline", "\\n")
        try:
            pixel_width = max(0.0, float(d.get("pixel_width", 0) or 0))
        except (TypeError, ValueError):
            pixel_width = 0.0
        try:                                   # 77-01: كان `int("bad")` يرفع ValueError
            width = max(0, int(d.get("width", 0) or 0))
        except (TypeError, ValueError):
            width = 0                          # إعداد تالف (config محرَّر يدوياً) ⇒ الافتراضي لا انهيار
        return cls(width=width,
                   newline=nl if nl in _NL_CHOICES else "\\n",
                   strip_tashkeel=bool(d.get("strip_tashkeel", True)),
                   latin_punct=bool(d.get("latin_punct", False)),
                   keep_extended=bool(d.get("keep_extended", False)),
                   pixel_width=pixel_width)


# ══════════════════════════════════════════════════════════════════
#  الحالة
# ══════════════════════════════════════════════════════════════════
PLAIN, PREPARED, MIXED, NONE = "plain", "prepared", "mixed", "none"


def _has_arabic_letters(t: str) -> bool:
    """هل في النص حرف عربي فعلي (لا ترقيم/أرقام/تشكيل فقط)؟

    ``has_arabic`` في ltr_game_flip يفحص كتلة الحروف كلها (\u0600-\u06FF)، فالترقيم
    العربي (؟ ! ، ؛) والأرقام (١٢٣) كانت تُعدّ «عربية» ⇒ سطر مثل «؟!» يبقى PLAIN
    بعد تجهيزه، فيُقلب من جديد مع كل تجهيز ويعود كما كان، ويُكتب ناتج القلب فوق
    «النص المقروء» المحفوظ (ar_logical) فيفسد الإرجاع.
    """
    for ch in t:
        if "\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" or "\u08A0" <= ch <= "\u08FF":
            if unicodedata.category(ch).startswith("L"):     # L* = حرف (لا Mn/Po/Nd)
                return True
    return False


def state(text: str) -> str:
    """plain = عربي مقروء يحتاج تجهيزاً · prepared = مجهّز · mixed = جزء مجهّز وجزء لا · none = بلا عربية.

    «بلا عربية» تشمل ما فيه ترقيم/أرقام عربية بلا حروف (مثل «؟!» أو «١٠٠٪»): لا حروف
    تُوصل ولا كلمات تُقلب ⇒ لا شيء يُجهَّز، وتبقى الحالة ثابتة لا تتذبذب.
    """
    t = text or ""
    pres = bool(_PRESENTATION.search(t))
    plain_t = decompose_ligatures(t)          # ﷲ ⇒ الله، فتُقاس الحروف على المفكوك
    base = bool(_BASE_ARABIC.search(plain_t))
    if pres:
        return MIXED if _MUST_SHAPE.search(plain_t) else PREPARED
    return PLAIN if (base or _has_arabic_letters(plain_t)) else NONE


def has_arabic_chars(text: str) -> bool:
    """هل في النص أي محرف عربي (حرفاً أو ترقيماً/رقماً)؟ — للعرض في الجداول فقط.

    الأسطر التي فيها ترقيم/أرقام عربية بلا حروف لا تُجهَّز، لكنها تبقى ظاهرة في
    «جدول الأسطر» ليعرف المستخدم أنها لن تتغيّر.
    """
    t = text or ""
    return bool(_PRESENTATION.search(t)) or has_arabic(t)


def is_prepared(text: str) -> bool:
    return state(text) == PREPARED


# ══════════════════════════════════════════════════════════════════
#  طول السطر
# ══════════════════════════════════════════════════════════════════
def visible_len(s: str) -> int:
    """عدد الحروف التي يرسمها المحرك: بلا وسوم التنسيق وبلا التشكيل."""
    s = _ZERO_W.sub("", s or "")
    return sum(1 for ch in s if not unicodedata.combining(ch))


def paragraphs(text: str) -> List[str]:
    return [p for i, p in enumerate(NL_RE.split(text or "")) if i % 2 == 0]


def suggest_width(sources: Iterable[str], measure: Optional[Callable[[str], float]] = None) -> Tuple[float, str]:
    """(العرض, الأساس) من النصوص الأصلية؛ تقدير بالحروف أو بالبكسل عبر خط اللعبة.

    عند توافر الخط لا نفترض أن طول السطر المكتوب يساوي عرض صندوق الحوار — فالأسطر
    قد تكون قصيرة عمداً. نأخذ العرض التقديري القديم بالحروف ثم نحوّله بمتوسط عرض
    المحارف المقاس من النص الأصلي بالخط المختار. الالتفاف الفعلي لكل سطر يُقاس بالبكسل.
    """
    broken_text, single_text = [], []
    for s in sources:
        if not s or not str(s).strip():
            continue
        parts = [p.strip() for p in paragraphs(str(s))]
        if len(parts) > 1:
            broken_text.extend(p for p in parts[:-1] if p)
        single_text.extend(p for p in parts if p)

    broken_counts = [visible_len(p) for p in broken_text]
    single_counts = [visible_len(p) for p in single_text]
    if len(broken_counts) >= 3:
        sorted_counts = sorted(broken_counts)
        char_width, basis = max(12, sorted_counts[int(0.95 * (len(sorted_counts) - 1))]), "broken"
    elif single_counts:
        char_width, basis = max(12, min(max(single_counts), 50)), "longest"
    else:
        return 0, "none"

    if not measure:
        return char_width, basis
    drawable_count = sum(visible_len(PROTECT_RE.sub("", p)) for p in single_text)
    px_total = sum(float(measure(p)) for p in single_text)
    avg_px = px_total / max(1, drawable_count)
    return max(12, math.ceil(char_width * max(avg_px, 1.0))), basis


def detect_newline(sources: Iterable[str]) -> str:
    """فاصل الأسطر المستعمل في ملف اللعبة (الأكثر تكراراً)؛ الافتراضي «\\n» المكتوبة."""
    counts = {"\\n": 0, "\n": 0, "<br>": 0}
    for s in sources:
        for sep in NL_RE.findall(str(s or "")):
            key = "<br>" if sep.lower().startswith("<br") else ("\\n" if sep.startswith("\\") else "\n")
            counts[key] += 1
    best = max(counts, key=counts.get)
    return best if counts[best] else "\\n"


# ══════════════════════════════════════════════════════════════════
#  اللفّ
# ══════════════════════════════════════════════════════════════════
def _mask(text: str):
    atoms: List[str] = []

    def grab(m):
        atoms.append(m.group(0))
        return chr(_MASK_BASE + len(atoms) - 1)
    return PROTECT_RE.sub(grab, text), atoms


def _unmask(text: str, atoms: List[str]) -> str:
    return "".join(atoms[ord(c) - _MASK_BASE] if ord(c) >= _MASK_BASE else c for c in text)


def wrap(para: str, width: float, measure: Optional[Callable[[str], float]] = None) -> List[str]:
    """يقسم فقرة إلى أسطر متوازنة بالكلمات، اختيارياً بعرض الخط الحقيقي بالبكسل."""
    metric = measure or visible_len
    if width <= 0 or metric(para) <= width:
        return [para]
    masked, atoms = _mask(para)
    matches = list(re.finditer(r"\S+", masked))
    if len(matches) <= 1:
        return [para]

    # نحافظ على المسافات الأصلية بين الكلمات داخل السطر؛ تُحذف فقط مساحة الفصل
    # التي تتحول إلى فاصل سطر، كما يحدث في الالتفاف المعتاد.
    words = [m.group(0) for m in matches]
    separators = [masked[matches[i].end():matches[i + 1].start()]
                  for i in range(len(matches) - 1)]
    lengths = [float(metric(_unmask(word, atoms))) for word in words]
    gaps = [float(metric(_unmask(sep, atoms))) for sep in separators]
    n = len(words)

    # برمجة ديناميكية: تقلّل تفاوت امتلاء الأسطر بدل الالتفاف الجشع. تحدّ عدد
    # الكلمات المرشحة عند العرض، لذلك يبقى العمل قريباً من O(عدد الكلمات × العرض).
    # نعاقب السطر الأخير ذي الكلمة الوحيدة كي نختار تقسيماً أمتن متى أمكن.
    best = [float("inf")] * (n + 1)
    next_break = [-1] * n
    best[n] = 0.0
    width_sq = float(width * width)
    for i in range(n - 1, -1, -1):
        line_len = 0
        for j in range(i, n):
            if j == i:
                line_len = lengths[j]
            else:
                line_len += gaps[j - 1] + lengths[j]
            # كلمة أطول من الحد تبقى وحدها في سطرها، ولا تُقطع.
            oversized = lengths[i] > width
            if line_len > width and not (j == i and oversized):
                break
            if oversized and j != i:
                break
            slack = max(0, width - line_len)
            final = j == n - 1
            line_cost = slack * slack * (0.20 if final else 1.0)
            if final and j == i and n > 1:
                line_cost += width_sq * 1.5
            cost = line_cost + best[j + 1]
            if cost < best[i]:
                best[i], next_break[i] = cost, j + 1

    chunks = []
    i = 0
    while i < n:
        j = next_break[i]
        if j <= i:                         # حراسة احتياطية لأي كلمة شاذة الطول
            j = i + 1
        chunks.append(masked[matches[i].start():matches[j - 1].end()])
        i = j

    if len(chunks) == 1:
        return [para]

    # الوسوم المزدوجة التي يقطعها اللفّ: أغلقها آخر السطر وافتحها أول التالي.
    pairs = _find_tag_pairs(atoms)
    closes = {c: o for o, c in pairs.items()}
    out, stack = [], []
    for text in chunks:
        prefix = "".join(atoms[k] for k in stack)
        for ch in text:
            k = ord(ch) - _MASK_BASE
            if k < 0:
                continue
            if k in pairs:
                stack.append(k)
            elif k in closes and closes[k] in stack:
                stack.remove(closes[k])
        suffix = "".join(atoms[pairs[k]] for k in reversed(stack))
        out.append(prefix + _unmask(text, atoms) + suffix)
    return out


# ══════════════════════════════════════════════════════════════════
#  التجهيز والإرجاع
# ══════════════════════════════════════════════════════════════════
def clean(text: str, opt: Options) -> str:
    t = _INVISIBLE.sub("", decompose_ligatures(text) or "")
    if opt.strip_tashkeel:
        t = _TASHKEEL_RE.sub("", t)
    if opt.latin_punct:
        t = t.translate(_AR_PUNCT)
    return t


def would_wrap(text: str, opt: Options) -> bool:
    """هل ستضيف الإعدادات فواصل التفاف إلى النص؟ يدعم قياس الخط بالبكسل."""
    use_measure = opt.measure if opt.measure is not None and opt.pixel_width > 0 else None
    width = opt.pixel_width if use_measure is not None else opt.width
    if width <= 0:
        return False
    return any(len(wrap(clean(p, opt), width, measure=use_measure)) > 1
               for p in paragraphs(text or ""))


def _flip_keep_edges(line: str, keep=frozenset()) -> str:
    core = line.strip(" ")
    if not core:
        return line
    lead = line[:len(line) - len(line.lstrip(" "))]
    trail = line[len(line.rstrip(" ")):]
    return lead + _flip_line(core, keep) + trail


def prepare(text: str, opt: Optional[Options] = None) -> str:
    """النص المقروء ← النص كما يجب أن يُكتب لمحرك لا يدعم العربية. لا يغيّر نصاً مجهّزاً أو بلا عربية."""
    text = decompose_ligatures(text)
    opt = opt or Options()
    if state(text) != PLAIN:
        return text
    parts = NL_RE.split(clean(text, opt))
    keep = EXTENDED_LETTERS if opt.keep_extended else frozenset()
    out = []
    use_measure = opt.measure if opt.measure is not None and opt.pixel_width > 0 else None
    width = opt.pixel_width if use_measure is not None else opt.width
    for i, part in enumerate(parts):
        if i % 2:
            out.append(part)                       # الفاصل الأصلي كما هو
            continue
        out.append(opt.newline.join(_flip_keep_edges(l, keep)
                                    for l in wrap(part, width, measure=use_measure)))
    return "".join(out)


# ── الإرجاع التقديري (حين لا يتوفر النص الأصلي المحفوظ) ────────────────
def _kind_visual(ch: str) -> str:
    if ord(ch) >= _MASK_BASE:
        return "N"
    c = unicodedata.bidirectional(ch)
    if c in ("R", "AL"):
        return "R"
    if c in ("L", "EN", "AN"):
        return "L"
    return "N"


def _unshape(s: str) -> str:
    out = []
    for ch in s:
        if _PRESENTATION.match(ch):
            n = unicodedata.normalize("NFKC", ch)
            out.append(n.strip() if n.strip() else n)     # أشكال التشكيل المعزولة: «ً» لا « ً»
        else:
            out.append(ch)
    return "".join(out)


def _unflip_line(line: str) -> str:
    """عكس _flip_line لسطر بصري: نفس إعادة الترتيب (العملية متناظرة) ثم فكّ أشكال الحروف."""
    if not _PRESENTATION.search(line):
        return line
    masked, atoms = _mask(line)
    items = []
    for ch in masked:
        if unicodedata.combining(ch) and items:
            items[-1][0] += ch
        else:
            items.append([ch, _kind_visual(ch)])
    n = len(items)
    # نفس قواعد _flip_line: فاصل/لاحقة الرقم جزء منه، والوسم المزدوج يرث اتجاه محتواه
    def is_digit(k):
        return items[k][0][0].isdigit()
    for k in range(n):
        c = items[k][0]
        if items[k][1] != "N" or ord(c[0]) >= _MASK_BASE:
            continue
        if c in _CS and 0 < k < n - 1 and is_digit(k - 1) and is_digit(k + 1):
            items[k][1] = "L"
        elif c in _ET and ((k + 1 < n and is_digit(k + 1)) or (k > 0 and is_digit(k - 1))):
            items[k][1] = "L"
    pos_of = {ord(it[0][0]) - _MASK_BASE: k for k, it in enumerate(items) if ord(it[0][0]) >= _MASK_BASE}
    for oi, ci in _find_tag_pairs(atoms).items():
        a, b = pos_of.get(oi), pos_of.get(ci)
        if a is None or b is None:
            continue
        inner = {items[x][1] for x in range(a + 1, b) if items[x][1] in ("L", "R")}
        if len(inner) == 1:
            items[a][1] = items[b][1] = next(iter(inner))
    kinds = [k for _, k in items]
    res = list(kinds)
    i = 0
    while i < n:
        if kinds[i] != "N":
            i += 1
            continue
        j = i
        while j < n and kinds[j] == "N":
            j += 1
        left = kinds[i - 1] if i > 0 else "R"
        right = kinds[j] if j < n else "R"
        for k in range(i, j):
            res[k] = left if left == right else "R"
        i = j
    order = list(range(n))[::-1]
    out_idx, k = [], 0
    while k < n:
        if res[order[k]] == "L":
            m = k
            while m < n and res[order[m]] == "L":
                m += 1
            out_idx.extend(order[k:m][::-1])
            k = m
        else:
            out_idx.append(order[k])
            k += 1
    parts = []
    for idx in out_idx:
        val = items[idx][0]
        if res[idx] == "R" and val in _MIRROR:
            val = _MIRROR[val]
        parts.append(val)
    text = "".join(parts)
    # الوسوم المزدوجة: بعد إعادة الترتيب قد يسبق الإغلاقُ الفتحَ — أعِدهما
    seq = [ord(c) - _MASK_BASE for c in text if ord(c) >= _MASK_BASE]
    toks = [atoms[k] for k in seq]
    swap = {}
    for pos, tok in enumerate(toks):
        if _CLOSE.match(tok) or _B_CLOSE.match(tok):
            name = tok.strip("</[]> ").lower()
            for q in range(pos + 1, len(toks)):
                m = _OPEN.match(toks[q]) or _B_OPEN.match(toks[q])
                if m and (m.group(1) or (m.lastindex and m.group(m.lastindex)) or "").lower() == name \
                        and seq[q] not in swap:
                    swap[seq[pos]], swap[seq[q]] = seq[q], seq[pos]
                    break
    text = "".join(chr(_MASK_BASE + swap.get(ord(c) - _MASK_BASE, ord(c) - _MASK_BASE))
                   if ord(c) >= _MASK_BASE else c for c in text)
    return _unshape(_unmask(text, atoms))


def unprepare(text: str) -> str:
    """النص المجهّز ← عربي مقروء (تقديري: أسطر اللفّ تبقى أسطراً)."""
    if state(text) not in (PREPARED, MIXED):
        return text
    parts = NL_RE.split(text or "")
    return "".join(p if i % 2 else _unflip_line(p) for i, p in enumerate(parts))


# ══════════════════════════════════════════════════════════════════
#  على مستوى الجدول
# ══════════════════════════════════════════════════════════════════
LOGICAL_KEY = "ar_logical"          # النص المقروء قبل التجهيز (إرجاع دقيق)
PREPARED_KEY = "ar_prepared"        # ناتج التجهيز — إن تغيّرت الترجمة بعده يُستعمل الإرجاع التقديري


def entry_state(entry: dict) -> str:
    """حالة السطر مع ما نعرفه عنه: سطر جُهّز وكل حروفه متروكة بلا وصل (ڭ ڤ… بالخيار)
    لا أشكال عرض فيه، فـ state() تراه «يحتاج تجهيزاً» — لكن ar_prepared يشهد أنه مجهّز."""
    t = entry.get("translated", "") or ""
    st = state(t)
    if st == PLAIN and t and entry.get(PREPARED_KEY) == t and entry.get(LOGICAL_KEY):
        return PREPARED
    return st


def prepare_entry(entry: dict, opt: Options) -> bool:
    t = entry.get("translated", "") or ""
    if entry_state(entry) != PLAIN:
        return False
    new = prepare(t, opt)
    if new == t:
        return False
    entry[LOGICAL_KEY], entry[PREPARED_KEY] = t, new
    entry["translated"] = new
    return True


def unprepare_entry(entry: dict) -> bool:
    t = entry.get("translated", "") or ""
    if entry_state(entry) not in (PREPARED, MIXED):
        # تنظيف علامات قديمة على سطر بلا حروف عربية (كانت تُترك بعد قلب «؟!» مثلاً)
        if entry.get(PREPARED_KEY) == t:
            entry.pop(PREPARED_KEY, None)
            entry.pop(LOGICAL_KEY, None)
        return False
    if entry.get(PREPARED_KEY) == t and entry.get(LOGICAL_KEY):
        new = entry[LOGICAL_KEY]
    else:
        new = unprepare(t)
    entry.pop(LOGICAL_KEY, None)
    entry.pop(PREPARED_KEY, None)
    if new == t:
        return False
    entry["translated"] = new
    return True


@dataclass
class Report:
    arabic: int = 0
    plain: int = 0
    prepared: int = 0
    mixed: int = 0
    will_wrap: int = 0
    multiline: int = 0
    tashkeel: int = 0
    invisible: int = 0
    arabic_punct: int = 0
    mixed_rows: List[int] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.arabic > 0 and self.plain == 0 and self.mixed == 0


def analyze(entries: Iterable[dict], opt: Options, indices: Optional[Iterable[int]] = None) -> Report:
    r = Report()
    rows = list(entries)
    for i in (indices if indices is not None else range(len(rows))):
        t = rows[i].get("translated", "") or ""
        st = entry_state(rows[i])
        if st == NONE:
            continue
        r.arabic += 1
        if st == PREPARED:
            r.prepared += 1
            continue
        if st == MIXED:
            r.mixed += 1
            r.mixed_rows.append(i)
            continue
        r.plain += 1
        paras = paragraphs(t)
        if len(paras) > 1:
            r.multiline += 1
        if would_wrap(t, opt):
            r.will_wrap += 1
        if _TASHKEEL_RE.search(t):
            r.tashkeel += 1
        if _INVISIBLE.search(t):
            r.invisible += 1
        if any(c in t for c in "،؛؟"):
            r.arabic_punct += 1
    return r


def required_chars(texts: Iterable[str]) -> set:
    """المحارف التي يجب أن يملكها خط اللعبة لرسم هذه النصوص (بعد التجهيز)."""
    need = set()
    for t in texts:
        masked, _ = _mask(t or "")
        need.update(ch for ch in masked if ord(ch) < _MASK_BASE and not ch.isspace()
                    and (ord(ch) > 0x7E))
    return need

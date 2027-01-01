#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
قواعد فحص الجودة — كل قاعدة دالة مستقلّة قابلة للتعطيل.
لا اعتماد على PySide6: تُشغَّل من الواجهة ومن سطر الأوامر ومن الاختبارات.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List

from .models import Severity
from . import engine_codes as ec
from . import textscan as ts


# ══════════════════════════════════════════════════════════════════
#  تعريف القاعدة
# ══════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Rule:
    id:       str
    name_ar:  str
    name_en:  str
    severity: Severity
    category: str
    desc_ar:  str
    hint_ar:  str = ""
    fixable:  bool = False
    default_enabled: bool = True
    scope:    str = "entry"           # entry | file


# ── أدوات مساعدة داخل القواعد ────────────────────────────────────
def _text(v) -> str:
    """قيمة غير نصية (رقم/قائمة) لا تُسقط الفحص كله."""
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _src(e: dict) -> str:
    return _text(e.get("value") or e.get("original") or e.get("source") or "")


def _tgt(e: dict) -> str:
    return _text(e.get("translated") or "")


def _key(e: dict) -> str:
    return str(e.get("key") or e.get("path") or "")


def _short(text: str, n: int = 120) -> str:
    text = (text or "").replace("\n", "\\n")
    return text if len(text) <= n else text[:n - 1] + "…"


@dataclass
class RuleContext:
    """سياق مشترك بين القواعد (يُبنى مرة واحدة لكل فحص)."""
    length_ratio_max: float = 1.6
    length_ratio_min: float = 0.35
    glossary: Dict[str, str] = field(default_factory=dict)
    glossary_enabled: bool = False
    keep_identical: set = field(default_factory=set)
    engine_profile: str = "generic"          # ملف رموز المحرك (GameMaker/RPG Maker/…)
    reserved_chars: str = ""                 # فارغ = لا فحص (القائمة تختلف من لعبة لأخرى)
    slot_encoding: str = "utf-8"             # ترميز الحفظ — لفحص سعة الخانة
    # خرائط تُبنى على مستوى الملف (قاعدة الاتساق)
    source_variants: Dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    # فهرس المسرد (تعبير واحد لكل المصطلحات) — يُبنى عند أول استعمال
    glossary_index: object = None


# ══════════════════════════════════════════════════════════════════
#  القواعد — سطر بسطر
# ══════════════════════════════════════════════════════════════════

def _r_empty_translation(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if src.strip() and not tgt.strip() and ts.LATIN_RE.search(src):
        yield dict(message="النص الأصلي غير مترجم (الترجمة فارغة)",
                   detail="Source text has no translation.",
                   hint="ترجم السطر أو ضع حالته على «متخطّى» إن كان غير قابل للترجمة.")


def _r_untranslated(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not src.strip() or not tgt.strip():
        return
    if src.strip() != tgt.strip():
        return
    if src.strip() in ctx.keep_identical:
        return
    # تجاهل الاختصارات والأكواد والأسماء القصيرة
    if src.strip().upper() == src.strip() or len(src.strip()) <= 3:
        return
    if not ts.has_latin_word(src, 4):
        return
    yield dict(message="الترجمة مطابقة للأصل (لم تُترجم)",
               detail="Translation is identical to the source string.",
               hint="ترجم السطر، أو أضفه إلى قائمة «نصوص تُترك كما هي» إن كان مقصوداً.")


def _r_placeholder_missing(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    PLACE_KINDS = ("escaped", "percent", "dollar_brace", "dollar_index",
                   "brace", "bracket", "html")
    need, got = ts.token_counter(src, PLACE_KINDS), ts.token_counter(tgt, PLACE_KINDS)
    lost = [(tok, n - got.get(tok, 0)) for tok, n in need.items() if got.get(tok, 0) < n]
    if lost:
        names = "، ".join(f"{t} (ناقص {c})" if c > 1 else t for t, c in lost)
        yield dict(message=f"متغيّر/وسم مفقود في الترجمة: {names}",
                   detail="Missing placeholders: " + ", ".join(t for t, _ in lost),
                   hint="أعِد إدراج المتغيّر كما هو حرفياً (لا تترجم محتواه).")


def _r_placeholder_extra(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    PLACE_KINDS = ("escaped", "percent", "dollar_brace", "dollar_index",
                   "brace", "bracket", "html")
    need, got = ts.token_counter(src, PLACE_KINDS), ts.token_counter(tgt, PLACE_KINDS)
    extra = [(tok, n - need.get(tok, 0)) for tok, n in got.items() if need.get(tok, 0) < n]
    if extra:
        names = "، ".join(t for t, _ in extra)
        yield dict(message=f"متغيّر/وسم زائد في الترجمة (غير موجود في الأصل): {names}",
                   detail="Unexpected placeholders: " + ", ".join(t for t, _ in extra),
                   hint="احذف الوسم الزائد أو أعِد صياغة السطر.")


def _r_placeholder_order(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return

    def order(text):
        seen = []
        for t in ts.tokenize(text):
            if t.is_positional and t.norm not in seen:
                seen.append(t.norm)
        return seen

    a, b = order(src), order(tgt)
    common = [x for x in a if x in b]
    if len(common) >= 2 and common != [x for x in b if x in a]:
        yield dict(message="ترتيب المتغيّرات المرقّمة تغيّر: " + " ← ".join(common),
                   detail=f"Placeholder order changed: {a} -> {b}",
                   hint="أعِد ترتيب المتغيّرات كما في الأصل (بعض المحركات تعتمد على الترتيب).")
        return

    # ‎%s و‎%d بلا أرقام تُملأ بالترتيب: تبديل نوعين مختلفين يعرض قيمة خاطئة أو يُسقط اللعبة.
    def plain(text):
        return [t.text for t in ts.tokenize(text)
                if t.kind == "percent" and "$" not in t.text]

    pa, pb = plain(src), plain(tgt)
    if len(pa) >= 2 and pa != pb and sorted(pa) == sorted(pb) \
            and [x[-1] for x in pa] != [x[-1] for x in pb]:
        yield dict(message="ترتيب المتغيّرات تغيّر: {} ← {}".format(" ".join(pa), " ".join(pb)),
                   detail=f"printf placeholder order changed: {pa} -> {pb}",
                   hint="‎%s و‎%d تُملأ بترتيب ظهورها: أبقِها بترتيب الأصل، أو أعِد صياغة الجملة.")


def _r_tag_unbalanced(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if not tgt.strip():
        return
    ok_src, _ = ts.tag_stack_balanced(_src(e))
    ok_tgt, why = ts.tag_stack_balanced(tgt)
    if not ok_tgt and ok_src:
        yield dict(message="وسوم غير متوازنة في الترجمة — " + why,
                   detail="Unbalanced markup tags: " + why,
                   hint="تأكد أن كل <فتح> له </إغلاق> بنفس الترتيب.")


def _r_linebreak_mismatch(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    def count(text):
        # ‎\n المكتوبة + <br> + الأسطر الجديدة الحقيقية (‎\r\n تُعدّ واحداً)
        return (len(re.findall(r"\\n", text)) + len(re.findall(r"<br\s*/?>", text, re.I))
                + text.replace("\r\n", "\n").replace("\r", "\n").count("\n"))

    n_src, n_tgt = count(src), count(tgt)
    if n_src != n_tgt:
        yield dict(message=f"عدد فواصل الأسطر مختلف (الأصل {n_src} — الترجمة {n_tgt})",
                   detail=f"Line breaks: source={n_src}, target={n_tgt}",
                   hint="حافظ على نفس عدد فواصل الأسطر لتجنّب قصّ النص في الواجهة.")


def _r_control_chars(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    found = ts.find_control_chars(tgt)
    if found:
        names = sorted({n for _, _, n in found})
        yield dict(message=f"محارف تحكّم غير مرئية في الترجمة ({len(found)}): " + "، ".join(names),
                   detail="Invisible control characters: " + ", ".join(names),
                   hint="احذفها — تُخرِّب العرض في محركات الألعاب وقد تمنع مطابقة النصوص.")


def _r_mojibake(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if tgt and ts.looks_mojibake(tgt):
        yield dict(message="النص يبدو مشوّشاً (مشكلة ترميز/Encoding)",
                   detail="Text looks like mojibake (wrong encoding).",
                   hint="أعِد ترجمة السطر أو احفظ الملف بترميز UTF-8.")


def _r_presentation_forms(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if tgt and ts.PRESENTATION.search(tgt):
        yield dict(message="الترجمة بأشكال الحروف البصرية (Presentation Forms) لا بالحروف المنطقية",
                   detail="Arabic presentation forms detected (U+FB50–FEFF).",
                   hint="اترك القلب لمرحلة التصدير حتى لا يُقلب النص مرتين.")


def _r_arabic_punct(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if not tgt or not ts.has_arabic(tgt):
        return
    fixed = ts.arabic_punct_fixes(tgt)
    if fixed != tgt:
        used = sorted({c for c in ",;?" if c in tgt})
        yield dict(message="ترقيم لاتيني داخل نص عربي: " + " ".join(used),
                   detail="Latin punctuation used inside Arabic text: " + " ".join(used),
                   hint="استبدلها بـ ، ؛ ؟ — يمكن الإصلاح تلقائياً.",
                   fixed_text=fixed)


def _r_terminal_punct(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e).rstrip(), _tgt(e).rstrip()
    if not src or not tgt:
        return
    a, b = src[-1], tgt[-1]
    if a not in ts.TERMINALS or b not in ts.TERMINALS:
        return
    if a == b:
        return
    if {a, b} <= {".", "!", "?", "…"}:
        yield dict(message=f"علامة نهاية الجملة مختلفة (الأصل «{a}» — الترجمة «{b}»)",
                   detail=f"Terminal punctuation differs: '{a}' vs '{b}'",
                   hint="وحّد علامة النهاية لتطابق نبرة النص الأصلي.")


def _r_whitespace_edge(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not tgt:
        return
    lead_s, lead_t = len(src) - len(src.lstrip()), len(tgt) - len(tgt.lstrip())
    trail_s, trail_t = len(src) - len(src.rstrip()), len(tgt) - len(tgt.rstrip())
    if (lead_s > 0) != (lead_t > 0) or (trail_s > 0) != (trail_t > 0):
        fixed = (" " if lead_s else "") + tgt.strip(" ") + (" " if trail_s else "")
        yield dict(message="مسافات البداية/النهاية لا تطابق الأصل",
                   detail="Leading/trailing whitespace mismatch.",
                   hint="بعض المحركات تلصق النصوص ببعضها فتحتاج المسافة.",
                   fixed_text=fixed)


def _r_double_space(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if tgt and ts.MULTISPACE_RE.search(tgt):
        yield dict(message="مسافات مزدوجة داخل النص",
                   detail="Double spaces found.",
                   hint="يمكن الإصلاح تلقائياً.",
                   fixed_text=ts.MULTISPACE_RE.sub(" ", tgt))


def _r_space_before_punct(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if tgt and ts.SPACE_BEFORE_PUNCT_RE.search(tgt):
        yield dict(message="مسافة قبل علامة ترقيم",
                   detail="Space before punctuation.",
                   hint="احذف المسافة — يمكن الإصلاح تلقائياً.",
                   fixed_text=ts.tidy_spaces(tgt))


def _r_length_overflow(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e).strip(), _tgt(e).strip()
    if not src or not tgt:
        return
    if len(src) < 8:
        # أصل قصير جداً (زر/كلمة): النسبة مضلِّلة، فلا ننبّه إلا على فرق فادح
        if len(tgt) >= max(24, 4 * len(src)):
            yield dict(message=f"ترجمة طويلة جداً لأصل قصير ({len(tgt)}/{len(src)})",
                       detail=f"Very long translation for a short source ({len(tgt)}/{len(src)})",
                       hint="الأصل زر أو كلمة قصيرة — قد تُقص الترجمة في الواجهة.")
        return
    ratio = len(tgt) / max(1, len(src))
    if ratio > ctx.length_ratio_max:
        yield dict(message=f"الترجمة أطول من الأصل بنسبة {int((ratio - 1) * 100)}% ({len(tgt)}/{len(src)})",
                   detail=f"Length ratio {ratio:.2f} exceeds {ctx.length_ratio_max}",
                   hint="قد تُقص في الواجهة — اختصر أو راجع حدود الصندوق في اللعبة.")


def _r_length_short(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e).strip(), _tgt(e).strip()
    if len(src) < 20 or not tgt:
        return
    ratio = len(tgt) / max(1, len(src))
    if ratio < ctx.length_ratio_min:
        yield dict(message=f"الترجمة أقصر بكثير من الأصل ({int(ratio * 100)}%) — قد تكون مبتورة",
                   detail=f"Length ratio {ratio:.2f} below {ctx.length_ratio_min}",
                   hint="راجع السطر: قد تكون الترجمة ناقصة أو حُذف جزء منها.")


def _r_wrong_script(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    if not tgt:
        return
    for name, rx in (("صينية/يابانية/كورية", ts.CJK_RE),
                     ("سيريلية", ts.CYRILLIC_RE),
                     ("تايلاندية", ts.THAI_RE)):
        if rx.search(tgt):
            yield dict(message=f"الترجمة تحتوي حروفاً {name} — لغة خاطئة",
                       detail=f"Wrong script in translation: {name}",
                       hint="أعِد الترجمة إلى العربية.")
            return


def _r_no_arabic(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e).strip()
    if not tgt or ts.has_arabic(tgt):
        return
    if not ts.has_latin_word(src, 4):
        return
    if not ts.LATIN_RE.search(tgt):
        return                       # أرقام/رموز فقط — لا حكم
    if tgt == (src or "").strip():
        return                       # مطابق للأصل ⇒ تكفيه قاعدة «لم تُترجم»
    yield dict(message="الترجمة بلا حروف عربية",
               detail="Translation contains no Arabic letters.",
               hint="تأكد أن السطر تُرجم فعلاً إلى العربية.")


def _r_tashkeel(ctx, e, idx) -> Iterator[dict]:
    tgt = _tgt(e)
    # تنوين واحد في كلمة مثل «مرحباً» طبيعي ولا يستحق تنبيهاً؛
    # نبلّغ فقط عند تشكيل كثيف (3 حركات فأكثر) وهو ما يُرسم خطأً في الألعاب.
    if tgt and len(ts.TASHKEEL_RE.findall(tgt)) >= 3:
        yield dict(message="النص يحتوي تشكيلاً (حركات)",
                   detail="Arabic diacritics present.",
                   hint="معظم واجهات الألعاب ترسم التشكيل بشكل خاطئ — احذفه إلا إذا كان مقصوداً.")


_AR_DIAC_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_AR_NORM = str.maketrans("أإآٱىة", "اااايه")
_AR_SUFFIXES = ("ات", "ون", "ين", "ان", "ه", "ي", "ا")


def _ar_norm(text: str) -> str:
    return _AR_DIAC_RE.sub("", text or "").translate(_AR_NORM)


def _ar_stem(word: str) -> str:
    """جذع تقريبي: بلا «ال» وبلا لاحقة جمع/تأنيث — ليقبل «عملة» حيث المسرد «عملات»."""
    w = _ar_norm(word)
    if w.startswith("ال") and len(w) > 4:
        w = w[2:]
    for suf in _AR_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[:-len(suf)]
    return w


def _glossary_index(ctx):
    """تعبير واحد لكل مصطلحات المسرد (كان: تعبير لكل مصطلح لكل سطر ⇒ ~90% من زمن الفحص)."""
    idx = ctx.glossary_index
    if idx is not None:
        return idx
    terms = {}
    for term, arabic in ctx.glossary.items():
        term, arabic = str(term or "").strip(), str(arabic or "").strip()
        if not term or not arabic:
            continue
        alts = [a.strip() for a in re.split(r"[/|،,؛;]", arabic) if a.strip()] or [arabic]
        stems = [[_ar_stem(w) for w in a.split() if w] for a in alts]
        terms[term.casefold()] = (term, arabic, alts, stems)
    rx = None
    if terms:
        body = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        rx = re.compile(r"(?<![A-Za-z])(?:" + body + r")(?![A-Za-z])", re.I)
    idx = ctx.glossary_index = (rx, terms)
    return idx


def _r_glossary(ctx, e, idx) -> Iterator[dict]:
    if not ctx.glossary_enabled or not ctx.glossary:
        return
    src, tgt = _src(e), _tgt(e)
    if not src or not tgt.strip():
        return
    rx, terms = _glossary_index(ctx)
    if rx is None:
        return
    # المتغيّرات والوسوم ليست كلمات: ‎{player} لا يعني أن «Player» يجب أن تُترجم
    hits = {m.group().casefold() for m in rx.finditer(_strip_tokens(src))}
    if not hits:
        return
    norm_tgt = None
    missing = []
    for key in sorted(hits):
        rec = terms.get(key)
        if rec is None:
            continue
        term, arabic, alts, stems = rec
        if any(a in tgt for a in alts):
            continue
        if norm_tgt is None:
            norm_tgt = _ar_norm(tgt)
        if any(st and all(w in norm_tgt for w in st) for st in stems):
            continue
        missing.append(f"{term} → {arabic}")
    if missing:
        yield dict(message="مخالفة المسرد: " + "، ".join(missing[:3]),
                   detail="Glossary violations: " + ", ".join(missing),
                   hint="استخدم المصطلح المعتمد من المسرد (يُقبل اختلاف «ال» والجمع والتأنيث).")


def _r_source_empty(ctx, e, idx) -> Iterator[dict]:
    if not _src(e).strip() and _tgt(e).strip():
        yield dict(message="ترجمة موجودة لمفتاح أصله فارغ",
                   detail="Translation exists but source is empty.",
                   hint="تأكد أنك لا تكتب في سطر خاطئ.")


# ══════════════════════════════════════════════════════════════════
#  القواعد — على مستوى الملف
# ══════════════════════════════════════════════════════════════════

def _r_inconsistent(ctx, e, idx) -> Iterator[dict]:
    """النسخة السطرية من قاعدة الاتساق: تقارن بترجمة الملف الشائعة."""
    src, tgt = _src(e).strip(), _tgt(e).strip()
    if len(src) < 4 or not tgt:
        return
    counter = ctx.source_variants.get(src)
    if not counter or len(counter) < 2:
        return
    top, top_n = counter.most_common(1)[0]
    if tgt != top and counter[tgt] < top_n:
        yield dict(message=f"نفس النص الأصلي تُرجم بشكل مختلف ({counter[tgt]} مرة مقابل {top_n} للصيغة الشائعة)",
                   detail=f"Inconsistent translation. Most common: {top!r}",
                   hint="وحّد الترجمة، أو تجاهل إن كان الاختلاف مقصوداً بحسب السياق.")


# ══════════════════════════════════════════════════════════════════
#  السجل
# ══════════════════════════════════════════════════════════════════

RULES: List[Rule] = [
    # ── الاكتمال ────────────────────────────────────────────────
    Rule("QA001", "ترجمة فارغة", "Empty translation",
         Severity.ERROR, "completeness",
         "نص أصلي غير مترجم إطلاقاً.", "ترجم السطر أو ضع حالته على «متخطّى».",
         scope="entry"),
    Rule("QA002", "مطابقة للأصل", "Untranslated",
         Severity.ERROR, "completeness",
         "الترجمة مطابقة للأصل حرفياً.", "ترجم السطر أو أضفه لقائمة الاستثناءات.",
         scope="entry"),
    Rule("QA003", "ترجمة بلا أصل", "Orphan translation",
         Severity.WARN, "completeness",
         "ترجمة موجودة بينما الأصل فارغ.", "تحقق من صحة المفتاح.",
         scope="entry"),

    # ── المتغيّرات والوسوم ─────────────────────────────────────
    Rule("QA010", "متغيّر مفقود", "Missing placeholder",
         Severity.ERROR, "placeholders",
         "{0} · %s · [TAG] · <color> مفقود في الترجمة.",
         "أعِد إدراج المتغيّر حرفياً دون ترجمة محتواه.", scope="entry"),
    Rule("QA011", "متغيّر زائد", "Extra placeholder",
         Severity.ERROR, "placeholders",
         "متغيّر في الترجمة غير موجود في الأصل.",
         "احذف الوسم الزائد.", scope="entry"),
    Rule("QA012", "ترتيب المتغيّرات", "Placeholder order",
         Severity.WARN, "placeholders",
         "تغيّر ترتيب المتغيّرات المرقّمة.", "أعِد الترتيب كما في الأصل.", scope="entry"),

    # ── البنية ─────────────────────────────────────────────────
    Rule("QA020", "وسوم غير متوازنة", "Unbalanced tags",
         Severity.ERROR, "structure",
         "وسم فتح/إغلاق ناقص أو بترتيب خاطئ.", "طابق كل <فتح> مع </إغلاق>.", scope="entry"),
    Rule("QA021", "فواصل أسطر", "Line break mismatch",
         Severity.WARN, "structure",
         "عدد فواصل الأسطر مختلف عن الأصل.", "حافظ على عددها.", scope="entry"),

    # ── جودة العربية ───────────────────────────────────────────
    Rule("QA030", "محارف تحكّم", "Control characters",
         Severity.ERROR, "arabic",
         "محارف BiDi/صفرية العرض تسرّبت إلى النص.",
         "احذفها — الإصلاح التلقائي متاح.", fixable=True, scope="entry"),
    Rule("QA031", "ترميز مشوّش", "Mojibake",
         Severity.ERROR, "arabic",
         "نص فُكّ ترميزه خطأً.", "أعِد الترجمة/الحفظ بترميز UTF-8.", scope="entry"),
    Rule("QA032", "ترقيم لاتيني بدل العربي", "Latin punctuation",
         Severity.WARN, "arabic",
         "استخدام , ; ? بدل ، ؛ ؟", "الإصلاح التلقائي متاح.",
         fixable=True, scope="entry"),
    Rule("QA033", "لغة خاطئة", "Wrong script",
         Severity.ERROR, "arabic",
         "حروف من لغة أخرى (صينية/سيريلية…).", "أعِد الترجمة إلى العربية.", scope="entry"),
    Rule("QA034", "بلا حروف عربية", "No Arabic",
         Severity.WARN, "arabic",
         "الترجمة لا تحتوي أي حرف عربي.", "تحقق أن الترجمة تمت فعلاً.", scope="entry"),
    Rule("QA035", "تشكيل", "Diacritics",
         Severity.INFO, "arabic",
         "حركات عربية قد تُرسم خطأً في محرك اللعبة.", "احذفها إلا إذا كانت مقصودة.",
         scope="entry"),
    Rule("QA036", "أشكال العرض", "Presentation forms",
         Severity.INFO, "arabic",
         "نص بصري مقلوب بدل الحروف المنطقية.",
         "اترك القلب لمرحلة التصدير.", default_enabled=False, scope="entry"),

    # ── الاتساق ────────────────────────────────────────────────
    Rule("QA040", "اختلاف الترجمة", "Inconsistent translation",
         Severity.WARN, "consistency",
         "نفس النص الأصلي تُرجم بصيغ مختلفة.", "وحّد الصيغة أو اعفِ السطر.",
         scope="entry"),
    Rule("QA041", "مخالفة المسرد", "Glossary violation",
         Severity.WARN, "consistency",
         "مصطلح في الأصل لم يُترجم كما في المسرد.", "استخدم المصطلح المعتمد.",
         scope="entry"),

    # ── التنسيق والطول ─────────────────────────────────────────
    Rule("QA050", "مسافات الأطراف", "Edge whitespace",
         Severity.WARN, "format",
         "مسافة البداية/النهاية لا تطابق الأصل.", "الإصلاح التلقائي متاح.",
         fixable=True, scope="entry"),
    Rule("QA051", "مسافات مزدوجة", "Double spaces",
         Severity.INFO, "format",
         "مسافتان متتاليتان.", "الإصلاح التلقائي متاح.",
         fixable=True, scope="entry"),
    Rule("QA052", "مسافة قبل ترقيم", "Space before punctuation",
         Severity.WARN, "format",
         "مسافة زائدة قبل علامة ترقيم.", "الإصلاح التلقائي متاح.",
         fixable=True, scope="entry"),
    Rule("QA053", "نهاية الجملة", "Terminal punctuation",
         Severity.WARN, "format",
         "علامة نهاية الجملة لا تطابق الأصل.", "وحّد علامة النهاية.", scope="entry"),
    Rule("QA054", "أطول من اللازم", "Overflow risk",
         Severity.WARN, "format",
         "الترجمة أطول بكثير وقد تُقص في الواجهة.", "اختصر النص.", scope="entry"),
    Rule("QA055", "أقصر من اللازم", "Suspiciously short",
         Severity.WARN, "format",
         "الترجمة أقصر بكثير وقد تكون مبتورة.", "راجع اكتمال الترجمة.", scope="entry"),
    Rule("QA056", "دقة الأرقام", "Numbers changed",
         Severity.WARN, "structure",
         "الأرقام في الترجمة تختلف عن الأصل أو انقلب ترتيبها.",
         "أعِد الأرقام كما هي (60 لا 06).", scope="entry"),
    Rule("QA057", "رموز محرك", "Engine codes changed",
         Severity.ERROR, "structure",
         "رموز المحرك (^5 · \\C[2] · \\\\n) تغيّر عددها.",
         "أعِدها كما في الأصل — اللعبة تنفّذها ولا تعرضها.", scope="entry"),
    Rule("QA058", "رموز محجوزة", "Reserved characters",
         Severity.ERROR, "structure",
         "محارف يحجزها المحرك أو بنك الخط أُضيفت في الترجمة.",
         "استبدلها بصياغة أخرى (أو بدل الشرطة المائلة…).", scope="entry"),
    Rule("QA059", "سعة الخانة", "Slot byte overflow",
         Severity.WARN, "format",
         "النص أطول من سعة خانته الثابتة بالبايت.",
         "اختصر النص أو راجع حدّ الطول في اللعبة.", scope="entry"),
    Rule("QA060", "عبارة إنجليزية داخل سطر عربي", "English phrase in Arabic line",
         Severity.INFO, "arabic",
         "يوجد مقطع من كلمتين إنجليزيتين أو أكثر داخل الترجمة العربية.",
         "تحقق هل هو اسم/مصطلح مقصود أم عبارة بقيت دون ترجمة.", scope="entry"),
    Rule("QA061", "معرّف داخلي قد يكون تُرجم", "Possible translated internal identifier",
         Severity.INFO, "structure",
         "النص يشبه معرّفاً داخلياً (مثل room_03 أو myname) وقد لا ينبغي ترجمته.",
         "راجع المفتاح وسياق اللعبة؛ اترك المعرّف كما هو إذا كانت اللعبة تقارنه برمجياً.",
         scope="entry"),
    Rule("QA062", "متغيّر وسط كلمة", "Placeholder inside a word",
         Severity.ERROR, "placeholders",
         "متغيّر مثل {0} أو %s واقع بين حروف كلمة عربية واحدة (ع{0}ملات).",
         "انقل المتغيّر إلى موضعه الصحيح بين الكلمات.", scope="entry"),
]

def _r_numbers_changed(ctx, e, idx) -> Iterator[dict]:
    """الأرقام في الترجمة تختلف عن الأصل — أو انقلب ترتيبها (60 ← 06)."""
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    a, b = ec.numbers(src, ctx.engine_profile), ec.numbers(tgt, ctx.engine_profile)
    if not a and not b:
        return
    if a == b:
        return
    lost, added = [x for x in a if x not in b], [x for x in b if x not in a]
    parts = []
    if lost:
        parts.append("ضائع: " + "، ".join(str(x) for x in lost))
    if added:
        parts.append("زائد: " + "، ".join(str(x) for x in added))
    if not parts:                        # نفس الأعداد بترتيب مختلف فقط
        parts.append("العدد نفسه بترتيب مختلف")
    yield dict(message="الأرقام تغيّرت (" + " · ".join(parts) + ")",
               detail="Numbers differ: {!r} -> {!r}".format(a, b),
               hint="أعِد الأرقام كما في الأصل. رقم مقلوب («06» بدل «60») يكسر اللعب.")


def _r_reserved_chars(ctx, e, idx) -> Iterator[dict]:
    """رموز محجوزة أضافها المترجم — قد تُقرأ أوامر داخل المحرك."""
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    added = [c for c in ec.reserved_hits(tgt, ctx.reserved_chars)
             if c not in src]
    if added:
        shown = " ".join(repr(c) for c in added)
        yield dict(message="رموز محجوزة في الترجمة: " + shown,
                   detail="Reserved chars added: {!r}".format(added),
                   hint="استبدلها بصياغة أخرى (مثلاً «أو» بدل «/»، و«بالمئة» بدل «%»).")


def _r_slot_bytes(ctx, e, idx) -> Iterator[dict]:
    """تجاوز سعة الخانة الثابتة (RESX maxLength · خانة بايت في محرك قديم)."""
    tgt = _tgt(e)
    if not tgt.strip():
        return
    limit = None
    for k in ("max_len", "max_length", "maxLength", "max_bytes", "slot_bytes"):
        v = e.get(k)
        if isinstance(v, int) and v > 0:
            limit = v
            break
    if not limit:
        return
    enc = str(e.get("encoding") or ctx.slot_encoding or "utf-8")
    try:
        size = len(tgt.encode(enc, errors="replace"))
    except (LookupError, UnicodeError):
        return
    if size > limit:
        yield dict(message="تجاوزت سعة الخانة: {} بايت من {}".format(size, limit),
                   detail="Slot bytes: {} > {} ({})".format(size, limit, enc),
                   hint="اختصر النص أو تحقق من حدّ الطول في اللعبة.")


def _r_engine_codes(ctx, e, idx) -> Iterator[dict]:
    """رموز المحرك (^5 · \\C[2] · \\\\n …) تغيّرت عدداً."""
    if (ctx.engine_profile or "generic") == "generic":
        return                            # العامة مغطّاة بقواعد المتغيّرات
    src, tgt = _src(e), _tgt(e)
    if not tgt.strip():
        return
    a, b = ec.code_counter(src, ctx.engine_profile), ec.code_counter(tgt, ctx.engine_profile)
    if a == b:
        return
    lost = {k: a[k] - b.get(k, 0) for k in a if b.get(k, 0) < a[k]}
    extra = {k: b[k] - a.get(k, 0) for k in b if a.get(k, 0) < b[k]}
    parts = []
    if lost:
        parts.append("ناقص: " + "، ".join("{!r}×{}".format(k, v) for k, v in lost.items()))
    if extra:
        parts.append("زائد: " + "، ".join("{!r}×{}".format(k, v) for k, v in extra.items()))
    yield dict(message="رموز محرك «{}» تغيّرت — {}".format(ctx.engine_profile, " · ".join(parts)),
               detail="Engine codes ({}) differ: {!r} -> {!r}".format(
                   ctx.engine_profile, dict(a), dict(b)),
               hint="أعِد الرموز كما في الأصل عدداً وموضعاً (تُنفّذها اللعبة ولا تُعرض).")


# معرّفات قد تقارنها اللعبة حرفياً. التنبيه معلوماتي فقط؛ فقد تكون قيمة الاسم
# أو النوع نصاً معروضاً للاعب، لذا لا تُجرى أي إعادة كتابة تلقائية.
_INTERNAL_ID_WORDS = frozenset({"name", "myname", "sprite", "type", "room", "song", "state", "key"})
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'’-]*")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I)
_ARABIC_LETTER_RANGES = ((0x0600, 0x08FF), (0xFB50, 0xFEFC))


def _strip_tokens(text: str) -> str:
    """يحذف المتغيّرات والوسوم قبل فحوص اللغات/المعرّفات."""
    text = str(text or "")
    for tok in reversed(ts.tokenize(text)):
        text = text[:tok.start] + " " + text[tok.end:]
    return text


def _has_arabic_letter(text: str) -> bool:
    return any(unicodedata.category(ch).startswith("L") and
               any(lo <= ord(ch) <= hi for lo, hi in _ARABIC_LETTER_RANGES)
               for ch in text or "")


def _r_mixed_language_line(ctx, e, idx) -> Iterator[dict]:
    """عبارة لاتينية متصلة داخل ترجمة عربية؛ كلمة مفردة (اسم/اختصار) لا تكفي."""
    tgt = _tgt(e)
    if not tgt or not _has_arabic_letter(tgt):
        return
    words = _LATIN_WORD_RE.findall(_URL_RE.sub(" ", _strip_tokens(tgt)))
    if len(words) < 2 or sum(sum(ch.isalpha() for ch in w) for w in words) < 8:
        return
    yield dict(message="عبارة إنجليزية داخل سطر عربي: " + " ".join(words[:4]),
               detail="English phrase embedded in an Arabic translation.",
               hint="تحقق هل هي عبارة مقصودة أو جزء بقي دون ترجمة؛ اسم زر أو اسم علم مفرد لا يُبلَّغ عنه.")


_AR_LETTER = "\u0621-\u064A\u066E-\u06D3"
_PH_IN_WORD_RE = re.compile(
    "(?<=[" + _AR_LETTER + "])"
    r"(\{[^{}\s]{0,40}\}|\$\{[^{}\s]{0,40}\}|%\d+\$[sdif]|%[-+]?\d*\.?\d*[sdifgx]|%[A-Za-z_][A-Za-z0-9_]{0,30}%)"
    "(?=[" + _AR_LETTER + "])"
)
_PH_GLUED_SRC_RE = re.compile(r"\w(\{[^{}\s]{0,40}\}|\$\{[^{}\s]{0,40}\}|%\d+\$[sdif]|%[-+]?\d*\.?\d*[sdifgx]|%[A-Za-z_][A-Za-z0-9_]{0,30}%)\w")


def _r_placeholder_in_word(ctx, e, idx) -> Iterator[dict]:
    """متغيّر محشور بين حرفين عربيين: أثر زرعٍ آلي بعد أن أسقطه النموذج، أو لصق خاطئ."""
    tgt = _tgt(e)
    if not tgt or ("{" not in tgt and "%" not in tgt):
        return
    hits = [m.group(1) for m in _PH_IN_WORD_RE.finditer(tgt)]
    if not hits:
        return
    # إن كان المتغيّر نفسه ملتصقاً بحروف من الجانبين في الأصل فهو مقصود (مثل Lv{0}up)
    glued_src = {m.group(1) for m in _PH_GLUED_SRC_RE.finditer(_src(e))}
    hits = [h for h in hits if h not in glued_src]
    if hits:
        names = "، ".join(dict.fromkeys(hits))
        yield dict(message=f"متغيّر وسط كلمة عربية: {names}",
                   detail="Placeholder glued between Arabic letters: " + ", ".join(dict.fromkeys(hits)),
                   hint="المتغيّر شقّ الكلمة — انقله إلى موضعه الصحيح بين الكلمات.")


def _is_internal_identifier(text: str) -> bool:
    s = (text or "").strip()
    if not s or len(s) > 80 or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:/-]*", s):
        return False
    if s.casefold() in _INTERNAL_ID_WORDS:
        return True
    # ترقيم نهاية الجملة ليس علامة بنيوية: «Loading...» و«Name:» و«Done.» كلمات عادية
    s = s.rstrip(".:")
    if not s:
        return False
    # لا نعدّ كلمة إنجليزية عادية معزولة معرّفاً. نطلب علامة بنيوية واضحة:
    # فاصل/رقم أو CamelCase، كي لا نحذّر على «John» مثلاً.
    return bool(re.search(r"[_./:-]|\d|[a-z][A-Z]", s))


def _r_internal_identifier(ctx, e, idx) -> Iterator[dict]:
    src, tgt = _src(e), _tgt(e)
    if not src or not tgt or src.strip() == tgt.strip() or not _has_arabic_letter(tgt):
        return
    # دعم المسارات مثل $.actors[0].room وmenu.name، دون افتراض أن الاسم
    # وحده دليل كافٍ على أن القيمة معرّف برمجي.
    fields = {part.casefold() for part in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", _key(e))}
    known_field = bool(fields & _INTERNAL_ID_WORDS)
    if not _is_internal_identifier(src):
        return
    if not known_field and src.strip().casefold() not in _INTERNAL_ID_WORDS \
            and not re.search(r"[_./:-]|\d|[a-z][A-Z]", src.strip().rstrip(".:")):
        return
    yield dict(message="قد يكون «{}» معرّفاً داخلياً تُرجم".format(src.strip()[:50]),
               detail="A code-like source identifier was translated.",
               hint="تحقق من المفتاح/المسار. إذا كانت اللعبة تقارن القيمة برمجياً فاتركها كما هي؛ أما أسماء العرض فتُترجم حسب السياق.")


IMPLEMENTATIONS: Dict[str, Callable] = {
    "QA001": _r_empty_translation,
    "QA002": _r_untranslated,
    "QA003": _r_source_empty,
    "QA010": _r_placeholder_missing,
    "QA011": _r_placeholder_extra,
    "QA012": _r_placeholder_order,
    "QA020": _r_tag_unbalanced,
    "QA021": _r_linebreak_mismatch,
    "QA030": _r_control_chars,
    "QA031": _r_mojibake,
    "QA032": _r_arabic_punct,
    "QA033": _r_wrong_script,
    "QA034": _r_no_arabic,
    "QA035": _r_tashkeel,
    "QA036": _r_presentation_forms,
    "QA040": _r_inconsistent,
    "QA041": _r_glossary,
    "QA050": _r_whitespace_edge,
    "QA051": _r_double_space,
    "QA052": _r_space_before_punct,
    "QA053": _r_terminal_punct,
    "QA054": _r_length_overflow,
    "QA055": _r_length_short,
    "QA056": _r_numbers_changed,
    "QA057": _r_engine_codes,
    "QA058": _r_reserved_chars,
    "QA059": _r_slot_bytes,
    "QA060": _r_mixed_language_line,
    "QA061": _r_internal_identifier,
    "QA062": _r_placeholder_in_word,
}

RULES_BY_ID: Dict[str, Rule] = {r.id: r for r in RULES}

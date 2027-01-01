#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عين اللاعب — النواة (بلا Qt).

السؤال الوحيد الذي تجيب عنه الأداة: **هل سيقرأ اللاعب هذا السطر داخل اللعبة؟**

الفكرة: نحاكي السلسلة الكاملة كما تحدث فعلاً، بدل «أوضاع» مجرّدة:

    النص في الجدول ──(تحويل الحفظ)──▶ النص في ملف اللعبة ──(قدرات المحرك + الخط)──▶ ما يُرسم

* **تحويل الحفظ:** كما هو / «إصلاح للعبة» / «قلب LTR».
* **قدرات المحرك:** محوران مستقلان — هل يوصل الحروف (Shaping)؟ هل يعكس الاتجاه (BiDi)؟
* **الخط:** هل يحتوي فعلاً كل محرف سيُرسم؟ (اللعبة لا تستعير محارف من خط آخر كما يفعل النظام)

ومن هنا تخرج مشاكل حقيقية تفوت المعاينات البسيطة، مثل **القلب المزدوج** (إصلاح نص
لمحرك يدعم العربية أصلاً) و**الالتفاف التلقائي الذي يعكس ترتيب الأسطر** في النص المقلوب،
و**خط فيه الحروف العربية لكن بلا «أشكال العرض»** التي يكتبها الإصلاح.
"""
from __future__ import annotations

from utils.errors import swallowed as _swallowed

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

try:
    from utils.arabic_support import reshape as _reshape
except Exception:                                    # pragma: no cover
    _swallowed()
    def _reshape(t):
        return t

try:
    from utils.ltr_game_flip import flip_for_ltr_game as _flip, is_already_flipped
except Exception:                                    # pragma: no cover
    _swallowed()
    def _flip(t):
        return t

    def is_already_flipped(t):
        return False

from qa.simulate import TOFU_CHAR, has_arabic, is_arabic_char, to_isolated

# ══════════════════════════════════════════════════════════════════
#  ملفات المحركات
# ══════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class EngineProfile:
    key: str
    name: str            # التسمية في القائمة
    examples: str        # أمثلة (إرشادية — الإعداد الحقيقي يختلف حسب المشروع)
    shaping: bool
    bidi: bool


PROFILES: Dict[str, EngineProfile] = {
    "none": EngineProfile(
        "none", "محرك بلا دعم للعربية",
        "مثل Unity · TextMeshPro بلا إضافة RTL، GameMaker، الخطوط النقطية القديمة",
        shaping=False, bidi=False),
    "shaping": EngineProfile(
        "shaping", "يوصل الحروف دون اتجاه",
        "محركات مخصّصة توصل الحروف لكنها ترسم من اليسار",
        shaping=True, bidi=False),
    "native": EngineProfile(
        "native", "يدعم العربية بالكامل",
        "مثل Godot 4، Unreal Engine 5، Ren'Py مع config.rtl، ألعاب المتصفح",
        shaping=True, bidi=True),
}
PROFILE_ORDER: Tuple[str, ...] = ("none", "shaping", "native")


def profile_for(shaping: bool, bidi: bool) -> str:
    """مفتاح الملف المطابق للقدرات، أو "custom"."""
    for key, prof in PROFILES.items():
        if prof.shaping == shaping and prof.bidi == bidi:
            return key
    return "custom"


# ══════════════════════════════════════════════════════════════════
#  تحويل الحفظ (ما يُكتب في ملف اللعبة)
# ══════════════════════════════════════════════════════════════════

TRANSFORMS: Tuple[Tuple[str, str], ...] = (
    ("none", "كما في الجدول"),
    ("fix", "بعد «إصلاح للعبة»"),
    ("flip", "بعد «قلب LTR»"),
)


def game_text(text: str, transform: str = "none",
              fixer: Optional[Callable[[str], str]] = None) -> str:
    """النص الذي سيصل إلى ملف اللعبة بعد تحويل الحفظ.

    ``fixer`` = دالة «إصلاح للعبة» الفعلية من النافذة (ArabicTextProcessor)،
    وإلا يُستخدم «قلب LTR». النص المقلوب مسبقاً لا يُقلب مرة ثانية — نفس سلوك الحفظ.
    """
    text = text or ""
    if transform == "none" or not has_arabic(text) or is_already_flipped(text):
        return text
    if transform == "fix" and fixer is not None:
        try:
            return fixer(text)
        except Exception:
            _swallowed()
            return _flip(text)
    return _flip(text)


# ══════════════════════════════════════════════════════════════════
#  خطة الرسم
# ══════════════════════════════════════════════════════════════════

@dataclass
class RenderPlan:
    text: str                  # السلسلة التي ستُرسم
    native: bool               # True = تخطيط كامل (BiDi + وصل) · False = حرفاً حرفاً من اليسار
    file_text: str             # النص كما في ملف اللعبة
    prefixed: bool             # النص في الملف مقلوب/موصول مسبقاً (أشكال عرض)
    missing: List[str] = field(default_factory=list)   # محارف لا يملكها الخط (فريدة)
    tofu_count: int = 0


def render_plan(file_text: str, shaping: bool, bidi: bool,
                covers: Optional[Callable[[str], bool]] = None) -> RenderPlan:
    """ما سيرسمه المحرك لنص الملف — مع استبدال المحارف غير الموجودة في الخط بمربعات."""
    prefixed = is_already_flipped(file_text)
    if bidi:
        drawn = file_text if shaping else to_isolated(file_text)
        native = True
    else:
        drawn = _reshape(file_text) if shaping else file_text
        native = False

    missing: List[str] = []
    tofu = 0
    if covers is not None and drawn:
        seen = set()
        out = []
        for ch in drawn:
            if ch in ("\n", " ", "\t") or ord(ch) < 0x20:
                out.append(ch)
                continue
            if covers(ch):
                out.append(ch)
            else:
                out.append(TOFU_CHAR)
                tofu += 1
                if ch not in seen:
                    seen.add(ch)
                    missing.append(ch)
        drawn = "".join(out)
    return RenderPlan(drawn, native, file_text, prefixed, missing, tofu)


def reference_plan(intended_text: str) -> RenderPlan:
    """الشكل الصحيح المقصود (للمقارنة) — من نص الجدول كما كتبه المترجم:
    نص منطقي ⇒ يُرسم كمحرك يدعم العربية؛ نص مقلوب أصلاً في الجدول ⇒ يُرسم من اليسار."""
    if is_already_flipped(intended_text):
        return RenderPlan(intended_text, False, intended_text, True)
    return RenderPlan(intended_text, True, intended_text, False)


# ══════════════════════════════════════════════════════════════════
#  ترتيب الكلمات كما يقرؤه اللاعب
# ══════════════════════════════════════════════════════════════════

def _arabic_words(text: str) -> List[str]:
    """الكلمات العربية فقط، بلا تشكيل/ترقيم — للمقارنة."""
    import unicodedata
    out = []
    for raw in unicodedata.normalize("NFKC", text).split():
        w = "".join(c for c in raw if is_arabic_char(c) and not unicodedata.combining(c)
                    and unicodedata.category(c).startswith("L"))
        if w:
            out.append(w)
    return out


def read_order_ok(intended: str, file_text: str) -> bool:
    """في محرك يرسم من اليسار: هل يقرأ اللاعب (من اليمين لليسار) الكلمات بنفس ترتيب النص المقصود؟

    نعكس السلسلة المرسومة محرفاً محرفاً — هذا بالضبط ما تراه العين حين تقرأ من اليمين —
    ثم نقارن تسلسل الكلمات العربية. فرق الأشكال (FExx) يُزال بـNFKC."""
    if not has_arabic(intended) or is_already_flipped(intended):
        return True
    lines_seen = [_arabic_words(line[::-1]) for line in file_text.split("\n")]
    seen = [w for ws in lines_seen for w in ws]
    want = [w for line in intended.split("\n") for w in _arabic_words(line)]
    return seen == want


# ══════════════════════════════════════════════════════════════════
#  التشخيص
# ══════════════════════════════════════════════════════════════════

OK, INFO, WARN, ERROR = 0, 1, 2, 3

ISSUE_KINDS: Dict[str, str] = {
    "reversed": "كلمات معكوسة",
    "isolated": "حروف مقطّعة",
    "double_flip": "قلب مزدوج",
    "order": "ترتيب كلمات خاطئ",
    "tofu": "محارف ناقصة في الخط",
    "wrap_order": "الالتفاف يعكس الأسطر",
    "overflow": "نص خارج الصندوق",
    "long": "أطول بكثير من الأصل",
}


@dataclass
class Issue:
    kind: str
    severity: int
    title: str
    fix: str


@dataclass
class Diagnosis:
    severity: int
    issues: List[Issue]

    @property
    def verdict(self) -> str:
        return {OK: "مقروء", INFO: "مقروء", WARN: "مقروء مع ملاحظات", ERROR: "لن يُقرأ"}[self.severity]

    def kinds(self) -> List[str]:
        return [i.kind for i in self.issues]


def _is_presentation(ch: str) -> bool:
    cp = ord(ch)
    return 0xFB50 <= cp <= 0xFDFF or 0xFE70 <= cp <= 0xFEFF


def diagnose(plan: RenderPlan, shaping: bool, bidi: bool, *,
             lines: int = 1, explicit_lines: int = 1, clipped: int = 0,
             source_text: str = "", intended: str = "") -> Diagnosis:
    """يحوّل خطة الرسم + قياسات التخطيط (من الواجهة) إلى حكم ومشاكل وحلول."""
    issues: List[Issue] = []
    arabic = has_arabic(plan.file_text)

    if arabic:
        if plan.prefixed and bidi:
            issues.append(Issue(
                "double_flip", ERROR, "قلب مزدوج: المحرك يعكس النص المقلوب مرة ثانية",
                "هذا المحرك يدعم العربية بنفسه — احفظ النص كما هو بلا «إصلاح للعبة» أو «قلب LTR»."))
        elif not plan.prefixed and not bidi:
            issues.append(Issue(
                "reversed", ERROR, "الكلمات ستظهر معكوسة (من اليسار إلى اليمين)",
                "اختر «إصلاح للعبة» أو «قلب LTR» كتحويل عند الحفظ، أو فعّل الإصلاح عند الحفظ من الإعدادات."))
        if plan.prefixed and not bidi and intended and not read_order_ok(intended, plan.file_text):
            issues.append(Issue(
                "order", ERROR, "ترتيب الكلمات مختلط — اللاعب لن يقرأ الجملة بترتيبها الصحيح",
                "التحويل يعكس كل مقطع (بين علامات الترقيم والمتغيّرات) وحده. جرّب «قلب LTR» أو "
                "وضع الإصلاح غير الذكي، أو قارن مع «الشكل الصحيح»."))
        if not plan.prefixed and not shaping:
            issues.append(Issue(
                "isolated", ERROR, "الحروف ستظهر مقطّعة غير موصولة",
                "المحرك لا يوصل الحروف: «إصلاح للعبة» يكتبها موصولة مسبقاً (أشكال العرض)."))

    if plan.tofu_count:
        pres = [c for c in plan.missing if _is_presentation(c)]
        if pres and len(pres) == len(plan.missing):
            fix = ("الخط يحتوي الحروف العربية الأساسية لكن ليس «أشكال العرض» (U+FE70–FEFF) التي يكتبها "
                   "الإصلاح — استخدم خطاً يغطيها أو محركاً يوصل الحروف بنفسه.")
        else:
            fix = "خط اللعبة لا يدعم هذه المحارف — استبدله بخط عربي أو أضف المحارف الناقصة إليه."
        issues.append(Issue(
            "tofu", ERROR, "{} محرفاً سيظهر مربعات (□) — {} محرفاً مختلفاً ناقصاً".format(
                plan.tofu_count, len(plan.missing)), fix))

    if arabic and not plan.native and plan.prefixed and lines > explicit_lines:
        issues.append(Issue(
            "wrap_order", WARN, "الالتفاف التلقائي يعكس ترتيب الأسطر — نهاية الجملة تظهر في الأعلى",
            "اختصر النص ليبقى سطراً واحداً، أو كبّر صندوق النص، أو ضع فواصل أسطر يدوية قبل الإصلاح."))

    if clipped > 0:
        issues.append(Issue(
            "overflow", ERROR if clipped >= 2 else WARN,
            "{} سطراً خارج الصندوق — لن يراه اللاعب".format(clipped),
            "اختصر الترجمة، أو صغّر الخط، أو وسّع صندوق النص."))

    src = (source_text or "").strip()
    if src and arabic and len(src) >= 6:
        ratio = len(plan.file_text.strip()) / max(1, len(src))
        if ratio >= 1.6:
            issues.append(Issue(
                "long", INFO, "أطول من الأصل بنسبة {:.0%}".format(ratio - 1),
                "الأزرار والقوائم مصمّمة لطول النص الأصلي — جرّب صياغة أقصر."))

    sev = max([i.severity for i in issues], default=OK)
    return Diagnosis(sev, issues)


def guess_scene(key: str) -> str:
    """مشهد مناسب حسب مفتاح السطر."""
    k = (key or "").lower()
    if any(w in k for w in ("sub", "caption", "cine", "cutscene", "voice")):
        return "subtitle"
    if any(w in k for w in ("item", "desc", "weapon", "armor", "skill", "ability", "tooltip", "perk")):
        return "item"
    if any(w in k for w in ("menu", "button", "btn", "option", "setting", "ui.", "ui_", "label",
                            "title", "tab", "hud", "prompt")):
        return "menu"
    return "dialogue"

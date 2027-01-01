#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
سجلّ مزوّدي الترجمة — مصدر واحد لكل ما يخص المزوّد (بلا Qt وبلا شبكة).

كل مزوّد يُعرَّف هنا مرة واحدة: اسمه في القائمة، نوعه، هل يحتاج مفتاحاً،
روابط الحصول على المفتاح والتوثيق، شكل المفتاح المتوقّع، العنوان الافتراضي،
والنموذج الافتراضي وبدائله. محرك الترجمة ونافذة «المزوّدون ومفاتيح API»
والاختبارات تقرأ كلها من هنا حتى لا تختلف القوائم.

الأسماء المعروضة (label) للمزوّدين القدامى لم تتغيّر لأنها محفوظة في
config.json باسم "provider".
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# أنواع المزوّدين (للتجميع في الواجهة)
FREE, MT, CLOUD_AI, LOCAL = "free", "mt", "cloud_ai", "local"

GROUP_LABELS_AR = {
    FREE: "مجاني بلا مفتاح",
    MT: "ترجمة آلية احترافية",
    CLOUD_AI: "ذكاء اصطناعي سحابي",
    LOCAL: "محلي على جهازك",
}

# بروتوكولات الاتصال
P_GOOGLE, P_MYMEMORY, P_MICROSOFT = "google", "mymemory", "microsoft"
P_OPENAI_RESPONSES = "openai_responses"
P_GEMINI = "gemini"
P_ANTHROPIC = "anthropic"
P_OPENAI_CHAT = "openai_chat"      # /chat/completions المتوافق مع OpenAI
P_DEEPL = "deepl"
P_LM_STUDIO = "lm_studio"
P_NLLB = "nllb_local"          # نموذج ترجمة عصبي يعمل على الجهاز (بلا شبكة)
P_ARGOS = "argos_local"         # حزم Argos Translate الصغيرة (زوج لغوي لكل حزمة)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str                      # الاسم في قائمة المزوّد (ومحفوظ في الإعدادات)
    group: str
    protocol: str
    needs_key: bool = False
    key_optional: bool = False      # يقبل مفتاحاً اختيارياً (خادم مخصّص)
    key_url: str = ""
    docs_url: str = ""
    key_prefixes: Tuple[str, ...] = ()
    key_hint: str = ""              # مثال لشكل المفتاح (يظهر في الحقل الفارغ)
    base_url: str = ""              # العنوان الافتراضي (لبروتوكول openai_chat)
    url_editable: bool = False
    default_model: str = ""
    fallback_models: Tuple[str, ...] = ()
    suggested_models: Tuple[str, ...] = ()
    has_models: bool = True
    description_ar: str = ""
    extra_headers: Tuple[Tuple[str, str], ...] = ()

    @property
    def is_ai(self) -> bool:
        return self.group in (CLOUD_AI, LOCAL)

    @property
    def models(self) -> List[str]:
        out: List[str] = []
        for m in (self.default_model,) + tuple(self.suggested_models) + tuple(self.fallback_models):
            if m and m not in out:
                out.append(m)
        return out


# ══════════════════════════════════════════════════════════════════
#  التعريفات (الترتيب = ترتيب القائمة في الواجهة)
# ══════════════════════════════════════════════════════════════════

# النماذج الافتراضية لـ OpenAI/Gemini تبقى في ai_providers (يستوردها المحرك منذ زمن)
try:
    from translation_engine.ai_providers import (OPENAI_DEFAULT_MODEL as _OPENAI_DEFAULT,
                                                 OPENAI_FALLBACK_MODELS as _OPENAI_FALLBACKS,
                                                 GEMINI_DEFAULT_MODEL as _GEMINI_DEFAULT,
                                                 GEMINI_FALLBACK_MODELS as _GEMINI_FALLBACKS)
except Exception:  # pragma: no cover - تشغيل الملف منفرداً
    _swallowed()
    _OPENAI_DEFAULT = "gpt-5.6-terra"
    _OPENAI_FALLBACKS = ("gpt-5.6-terra", "gpt-5.6-sol", "gpt-4o-mini")
    _GEMINI_DEFAULT = "gemini-3.8-flash"
    _GEMINI_FALLBACKS = ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash",
                         "gemini-2.5-flash")

SPECS: Tuple[ProviderSpec, ...] = (
    # ── مجاني ──────────────────────────────────────────────────
    ProviderSpec(
        "google", "Google Translate", FREE, P_GOOGLE, has_models=False,
        description_ar="ترجمة Google المجانية — سريعة ولا تحتاج مفتاحاً، جودة عامة متوسطة للألعاب."),
    ProviderSpec(
        "mymemory", "MyMemory", FREE, P_MYMEMORY, has_models=False,
        docs_url="https://mymemory.translated.net/doc/usagelimits.php",
        description_ar="ذاكرة ترجمة عامة مجانية بحدّ يومي محدود — مناسبة للتجربة فقط."),
    ProviderSpec(
        "microsoft", "Microsoft Translator", FREE, P_MICROSOFT, has_models=False,
        description_ar="ترجمة Bing المجانية عبر مكتبة translators — بلا مفتاح."),

    # ── ترجمة آلية ─────────────────────────────────────────────
    ProviderSpec(
        "deepl", "DeepL", MT, P_DEEPL, needs_key=True, has_models=False,
        key_url="https://www.deepl.com/your-account/keys",
        docs_url="https://developers.deepl.com/docs",
        key_hint="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx:fx",
        description_ar="محرك ترجمة آلية احترافي ودقيق. الخطة المجانية 500 ألف حرف شهرياً "
                       "(مفتاحها ينتهي بـ \u2066:fx\u2069) — يُكتشف نوع الخطة تلقائياً."),

    # ── ذكاء اصطناعي سحابي ─────────────────────────────────────
    ProviderSpec(
        "chatgpt", "ChatGPT (OpenAI)", CLOUD_AI, P_OPENAI_RESPONSES, needs_key=True,
        key_url="https://platform.openai.com/api-keys",
        docs_url="https://platform.openai.com/docs/models",
        key_prefixes=("sk-",), key_hint="sk-proj-…",
        default_model=_OPENAI_DEFAULT, fallback_models=_OPENAI_FALLBACKS,
        description_ar="نماذج OpenAI — فهم ممتاز للسياق والحوار. مدفوع حسب الاستهلاك."),
    ProviderSpec(
        "gemini", "Gemini (Google AI)", CLOUD_AI, P_GEMINI, needs_key=True,
        key_url="https://aistudio.google.com/app/apikey",
        docs_url="https://ai.google.dev/gemini-api/docs/models",
        key_prefixes=("AIza",), key_hint="AIza…",
        default_model=_GEMINI_DEFAULT, fallback_models=_GEMINI_FALLBACKS,
        description_ar="نماذج Google Gemini — سريعة ورخيصة، ولها حصة مجانية يومية."),
    ProviderSpec(
        "claude", "Claude (Anthropic)", CLOUD_AI, P_ANTHROPIC, needs_key=True,
        key_url="https://console.anthropic.com/settings/keys",
        docs_url="https://docs.anthropic.com/en/docs/about-claude/models",
        key_prefixes=("sk-ant-",), key_hint="sk-ant-…",
        default_model="claude-sonnet-5-5",
        suggested_models=("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"),
        fallback_models=("claude-sonnet-5-5", "claude-sonnet-5", "claude-haiku-4-5"),
        description_ar="نماذج Claude — أسلوب عربي طبيعي والتزام دقيق بالرموز والتعليمات."),
    ProviderSpec(
        "deepseek", "DeepSeek", CLOUD_AI, P_OPENAI_CHAT, needs_key=True,
        key_url="https://platform.deepseek.com/api_keys",
        docs_url="https://api-docs.deepseek.com/",
        key_prefixes=("sk-",), key_hint="sk-…",
        base_url="https://api.deepseek.com",
        default_model="deepseek-flash",
        suggested_models=("deepseek-flash", "deepseek-v4-pro"),
        fallback_models=("deepseek-flash", "deepseek-v4-flash"),
        description_ar="نماذج DeepSeek — جودة جيدة بسعر منخفض جداً."),
    ProviderSpec(
        "mistral", "Mistral AI", CLOUD_AI, P_OPENAI_CHAT, needs_key=True,
        key_url="https://console.mistral.ai/api-keys",
        docs_url="https://docs.mistral.ai/getting-started/models/",
        base_url="https://api.mistral.ai/v1",
        default_model="mistral-large-latest",
        suggested_models=("mistral-large-latest", "mistral-medium-latest", "mistral-small-latest"),
        fallback_models=("mistral-large-latest", "mistral-small-latest"),
        description_ar="نماذج Mistral الأوروبية — متوازنة بين الجودة والسعر."),
    ProviderSpec(
        "grok", "Grok (xAI)", CLOUD_AI, P_OPENAI_CHAT, needs_key=True,
        key_url="https://console.x.ai/",
        docs_url="https://docs.x.ai/developers/models",
        key_prefixes=("xai-",), key_hint="xai-…",
        base_url="https://api.x.ai/v1",
        default_model="grok-4.7",
        suggested_models=("grok-4.7", "grok-4.6"),
        fallback_models=("grok-4.7",),
        description_ar="نماذج Grok من xAI."),
    ProviderSpec(
        "groq", "Groq (سريع جداً)", CLOUD_AI, P_OPENAI_CHAT, needs_key=True,
        key_url="https://console.groq.com/keys",
        docs_url="https://console.groq.com/docs/models",
        key_prefixes=("gsk_",), key_hint="gsk_…",
        base_url="https://api.groq.com/openai/v1",
        default_model="openai/gpt-oss-120b",
        suggested_models=("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"),
        fallback_models=("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
        description_ar="نماذج مفتوحة بسرعة عالية جداً، مع حصة مجانية يومية."),
    ProviderSpec(
        "openrouter", "OpenRouter", CLOUD_AI, P_OPENAI_CHAT, needs_key=True,
        key_url="https://openrouter.ai/settings/keys",
        docs_url="https://openrouter.ai/models",
        key_prefixes=("sk-or-",), key_hint="sk-or-v1-…",
        base_url="https://openrouter.ai/api/v1",
        default_model="openrouter/auto",
        suggested_models=("openrouter/auto",),
        fallback_models=("openrouter/auto",),
        extra_headers=(("HTTP-Referer", "https://github.com/game-files-translator"),
                       ("X-Title", "Game Files Translator Pro")),
        description_ar="بوابة واحدة لمئات النماذج (OpenAI · Claude · Gemini · Llama …) بمفتاح واحد. "
                       "اضغط «جلب النماذج» لاختيار نموذج محدّد."),

    # ── محلي ───────────────────────────────────────────────────
    ProviderSpec(
        "lm_studio", "LM Studio (Local)", LOCAL, P_LM_STUDIO,
        docs_url="https://lmstudio.ai/docs",
        base_url="http://localhost:1234", url_editable=True,
        description_ar="نموذج يعمل على جهازك عبر LM Studio — مجاني وخاص. "
                       "الحرارة والبرومبت المخصّص في «الإعدادات»."),
    ProviderSpec(
        "ollama", "Ollama (Local)", LOCAL, P_OPENAI_CHAT,
        docs_url="https://ollama.com/library",
        base_url="http://localhost:11434/v1", url_editable=True,
        default_model="",
        description_ar="نموذج يعمل على جهازك عبر Ollama — مجاني وخاص. شغّل Ollama ثم اضغط «جلب النماذج»."),
    ProviderSpec(
        "nllb_local", "NLLB محلي — بلا إنترنت", LOCAL, P_NLLB, has_models=False,
        docs_url="https://huggingface.co/OpenNMT/nllb-200-distilled-1.3B-ct2-int8",
        description_ar="ترجمة عصبية على جهازك بلا أي طلب شبكة: النموذج يُحمَّل مرة واحدة "
                       "من «مدير النماذج» (650 ميغا للنموذج المُوصى به). لا مفاتيح ولا حصص، "
                       "ويعمل على الحاسوب وحده — لكنه أبطأ من السحابة وأضعف في المصطلحات."),
    ProviderSpec(
        "argos_local", "Argos محلي — بلا إنترنت", LOCAL, P_ARGOS, has_models=False,
        docs_url="https://www.argosopentech.com/",
        description_ar="حزم Argos Translate: حزمة صغيرة لكل اتجاه لغوي (~88 ميغا)، "
                       "أسرع وأخف بكثير من NLLB (قياس: 63 سطر/ث و182 ميغا رام) "
                       "لكن جودتها في مصطلحات الألعاب أضعف. نزّلها من «حزم Argos» "
                       "في مدير النماذج. لا مفاتيح ولا شبكة بعد التحميل."),
    ProviderSpec(
        "custom_openai", "خادم مخصّص (OpenAI API)", LOCAL, P_OPENAI_CHAT, key_optional=True,
        docs_url="https://platform.openai.com/docs/api-reference/chat",
        base_url="http://localhost:8000/v1", url_editable=True,
        description_ar="أي خادم متوافق مع OpenAI ‏(vLLM · llama.cpp · Jan · Together · Azure …). "
                       "أدخل العنوان والمفتاح (إن وُجد) واسم النموذج."),
)

BY_ID: Dict[str, ProviderSpec] = {s.id: s for s in SPECS}
BY_LABEL: Dict[str, ProviderSpec] = {s.label: s for s in SPECS}

# label → id (بنفس ترتيب SPECS) — يستخدمه TranslationEngine.PROVIDERS
LABEL_TO_ID: Dict[str, str] = {s.label: s.id for s in SPECS}

# المزوّدون الذين يستفيدون من «سياق الترجمة» (تعليمات نصية)
AI_IDS = frozenset(s.id for s in SPECS if s.is_ai)

# المزوّدون الذين يُترجَمون عبر ai_providers.translate_with_fallback
CLIENT_IDS = frozenset(s.id for s in SPECS
                       if s.protocol in (P_OPENAI_RESPONSES, P_GEMINI, P_ANTHROPIC, P_OPENAI_CHAT))

# المزوّدون الذين لهم مفتاح (إلزامي أو اختياري) يُحفظ في مخزن المفاتيح
KEY_IDS = tuple(s.id for s in SPECS if s.needs_key or s.key_optional)


def get(pid: str) -> Optional[ProviderSpec]:
    return BY_ID.get((pid or "").strip().lower())


def label_for(pid: str) -> str:
    s = get(pid)
    return s.label if s else pid


def id_for_label(label: str, default: str = "google") -> str:
    return LABEL_TO_ID.get(label, default)


# ══════════════════════════════════════════════════════════════════
#  أدوات المفاتيح (بلا شبكة)
# ══════════════════════════════════════════════════════════════════

def mask_key(key: str) -> str:
    """«sk-proj-…a1B2» — يُظهر البادئة وآخر 4 أحرف فقط."""
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 10:
        return "•" * len(key)
    head = key[:3]
    for p in ("sk-proj-", "sk-ant-", "sk-or-v1-", "sk-or-", "xai-", "gsk_", "AIza", "sk-"):
        if key.startswith(p):
            head = p
            break
    return "{}…{}".format(head, key[-4:])


def deepl_is_free_key(key: str) -> bool:
    return (key or "").strip().endswith(":fx")


def check_key_format(pid: str, key: str) -> Tuple[str, str]:
    """فحص شكلي سريع للمفتاح — (الحالة, رسالة عربية).

    الحالة: "empty" | "ok" | "warn". لا يرفض أي مفتاح (المزوّد هو الحكم)،
    فقط ينبّه إلى الأخطاء الشائعة: مسافات، علامات تنصيص، مفتاح مزوّد آخر.
    """
    spec = get(pid)
    raw = key or ""
    key = raw.strip()
    if not key:
        return ("empty", "")
    if any(c.isspace() for c in key):
        return ("warn", "المفتاح يحتوي مسافة أو سطراً — تأكّد أنك نسخته كاملاً بلا فراغات.")
    if key[0] in "\"'«" or key[-1] in "\"'»":
        return ("warn", "احذف علامات التنصيص من حول المفتاح.")
    if len(key) < 16:
        return ("warn", "المفتاح قصير على غير العادة — ربما لم يُنسخ كاملاً.")
    # مفتاح مزوّد آخر؟
    foreign = (("sk-ant-", "claude"), ("sk-or-", "openrouter"), ("gsk_", "groq"),
               ("xai-", "grok"), ("AIza", "gemini"))
    for prefix, owner in foreign:
        if key.startswith(prefix) and owner != pid and not (spec and spec.key_optional):
            return ("warn", "هذا المفتاح يبدو مفتاح {} وليس {}.".format(
                label_for(owner), spec.label if spec else pid))
    if spec is None:
        return ("ok", "")
    if pid == "deepl":
        plan = "الخطة المجانية (api-free.deepl.com)" if deepl_is_free_key(key) else "خطة Pro ‏(api.deepl.com)"
        return ("ok", "سيُستخدم عنوان " + plan + " تلقائياً.")
    if spec.key_prefixes and not key.startswith(spec.key_prefixes):
        return ("warn", "مفاتيح {} تبدأ عادةً بـ \u2066{}\u2069 — تحقّق أنك نسخت المفتاح الصحيح.".format(
            spec.label, " / ".join(spec.key_prefixes)))
    return ("ok", "الصيغة تبدو صحيحة.")


# ══════════════════════════════════════════════════════════════════
#  رسائل الأخطاء بالعربية (حسب فئة AIProviderError)
# ══════════════════════════════════════════════════════════════════

ERROR_AR = {
    "authentication": "المفتاح مرفوض — تأكّد أنه منسوخ كاملاً وما زال فعّالاً.",
    "authorization": "الوصول مرفوض — تحقّق من تفعيل الفوترة وصلاحية الوصول إلى هذا النموذج.",
    "quota": "تجاوزت الحد المسموح أو نفد الرصيد — انتظر قليلاً أو راجع حصّتك لدى المزوّد.",
    "model": "النموذج غير موجود أو غير متاح لحسابك — اختر نموذجاً آخر أو اضغط «جلب النماذج».",
    "request": "الطلب غير مقبول — غالباً بسبب اسم النموذج أو قيود على المفتاح.",
    "provider": "خدمة المزوّد غير متاحة مؤقتاً — أعد المحاولة بعد قليل.",
    "timeout": "انتهت مهلة الاتصال — تحقّق من الإنترنت أو جرّب لاحقاً.",
    "network": "تعذّر الاتصال بالخادم — تحقّق من الإنترنت أو من العنوان.",
    "configuration": "الإعداد غير مكتمل — أدخل المفتاح واختر النموذج.",
    "response": "ردّ المزوّد غير متوقّع أو فارغ.",
}


def error_ar(category: str, default: str = "فشل الاتصال بالمزوّد.") -> str:
    return ERROR_AR.get(category or "", default)

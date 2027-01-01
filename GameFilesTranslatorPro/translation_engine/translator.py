"""
محرك الترجمة مع نظام مكافحة الحظر والحماية
"""

from utils.errors import swallowed as _swallowed

import re

_BIDI_RE_TR = re.compile(
    r'[\u200F\u200E\u202B\u202A\u202C\u202D\u202E'
    r'\u2066\u2067\u2068\u2069\u200B\uFEFF\u061C'
    r'\u200C\u200D\u2028\u2029]'
)

import threading
import time as _time

import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.translation_memory import TranslationMemory

# ── استيرادات ثقيلة تُؤجَّل إلى أول استخدام فعلي (3.8.29) ────────────────
# deep-translator يجرّ requests + bs4 (≈210ms) وlangdetect/translators ≈140ms،
# ولا يُحتاج أيٌّ منها إلا لمسار MyMemory أو كشف اللغة. كانت تُحمَّل على مسار
# الإقلاع دائماً، فيدفع المستخدم ثمنها قبل أن يترجم سطراً واحداً.
# (أُزيل استيراد translators: لم يكن مستخدماً في هذا الملف أصلاً — الرجوع
#  المباشر صار في _extra_providers. وGoogleTranslator ميت: Google يُنادى مباشرة.)
_MYMEMORY_CLASS = None
_DETECT_FN = None


def _my_memory_translator():
    """صفّ MyMemoryTranslator من deep-translator — يُحمَّل مرة واحدة عند الحاجة."""
    global _MYMEMORY_CLASS
    if _MYMEMORY_CLASS is None:
        try:
            from deep_translator import MyMemoryTranslator as _cls
        except ImportError:
            _cls = False          # False = فحص سابق فاشل، لا نعيد المحاولة كل سطر
        _MYMEMORY_CLASS = _cls
    return _MYMEMORY_CLASS or None


def _detect_fn():
    """دالة كشف اللغة من langdetect — كسولة مثل أختها."""
    global _DETECT_FN
    if _DETECT_FN is None:
        try:
            from langdetect import detect as _fn
        except ImportError:
            _fn = False
        _DETECT_FN = _fn
    return _DETECT_FN or None

try:
    from translation_engine.text_protector import TextProtector, ProtectedTranslator
except ImportError:
    TextProtector = None
    ProtectedTranslator = None

try:
    from translation_engine.post_processor import PostProcessor
except ImportError:
    PostProcessor = None

try:
    from translation_engine.glossary import Glossary
except ImportError:
    Glossary = None

from contextlib import contextmanager, nullcontext

from translation_engine.ai_context import (
    CONTEXT_AWARE_PROVIDERS,
    build_context,
    build_context_for_entries,
)

from translation_engine import provider_registry as _REG

from translation_engine import cancel as _cancel
from translation_engine import output_guard as _guard
from translation_engine import _cloud_pool

from translation_engine.ai_providers import (
    GEMINI_DEFAULT_MODEL,
    GEMINI_FALLBACK_MODELS,
    OPENAI_DEFAULT_MODEL,
    OPENAI_FALLBACK_MODELS,
)

from translation_engine._translation_error import TranslationError
from translation_engine._google_backend import _GoogleBackendMixin
from translation_engine._batch_engine import _BatchEngineMixin
from translation_engine._extra_providers import _ExtraProvidersMixin
from translation_engine._config_api import _ConfigApiMixin

__all__ = ["TranslationError", "TranslationEngine"]


class TranslationEngine(_GoogleBackendMixin, _BatchEngineMixin, _ExtraProvidersMixin, _ConfigApiMixin):
    SUPPORTED_LANGUAGES = {
        "\u0627\u0644\u0639\u0631\u0628\u064a\u0629": "ar",
        "English": "en",
        "Fran\u00e7ais": "fr",
        "Deutsch": "de",
        "Espa\u00f1ol": "es",
        "Italiano": "it",
        "Portugu\u00eas": "pt",
        "\u0420\u0443\u0441\u0441\u043a\u0438\u0439": "ru",
        "\u4e2d\u6587": "zh-CN",
        "\u65e5\u672c\u8a9e": "ja",
        "\ud55c\uad6d\uc5b4": "ko",
        "T\u00fcrk\u00e7e": "tr",
        "Nederlands": "nl",
        "Polski": "pl",
        "Svenska": "sv",
        "Dansk": "da",
        "Norsk": "nb",
        "Suomi": "fi",
        "\u010ce\u0161tina": "cs",
        "Magyar": "hu",
        "Rom\u00e2n\u0103": "ro",
        "\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac": "el",
        "\u0939\u093f\u0928\u094d\u0926\u0940": "hi",
        "\u0e44\u0e17\u0e22": "th",
        "Ti\u1ebfng Vi\u1ec7t": "vi",
        "Bahasa Indonesia": "id",
        "Bahasa Melayu": "ms",
        "Filipino": "tl",
        "\u0641\u0627\u0631\u0633\u06cc": "fa",
        "\u05e2\u05d1\u05e8\u05d9\u05ea": "he",
        "\u0627\u0631\u062f\u0648": "ur",
    }

    PROVIDERS = dict(_REG.LABEL_TO_ID)

    _models = {s.id: s.default_model for s in _REG.SPECS
               if s.id in _REG.CLIENT_IDS}

    _models["chatgpt"] = OPENAI_DEFAULT_MODEL

    _models["gemini"] = GEMINI_DEFAULT_MODEL

    _MODEL_FALLBACKS = {s.id: list(s.fallback_models) for s in _REG.SPECS
                        if s.id in _REG.CLIENT_IDS}

    _MODEL_FALLBACKS["chatgpt"] = list(OPENAI_FALLBACK_MODELS)

    _MODEL_FALLBACKS["gemini"] = list(GEMINI_FALLBACK_MODELS)

    _api_keys = {pid: "" for pid in _REG.KEY_IDS}

    _base_urls = {}

    def __init__(self):
        self.provider = "google"
        self.source_lang = "auto"
        self.target_lang = "ar"
        self.batch_size = 50
        self.delay_between_batches = 0.5
        self.batch_enabled = True
        self.cloud_concurrency = _cloud_pool.DEFAULT_CONCURRENCY
        self._run_rate_gate = None
        self._stop_flag = False
        self._pause_flag = False
        self._run_token = None          # رمز إيقاف التشغيل الجاري (translation_engine/cancel.py)
        self._cache = {}
        self._lock = threading.Lock()
        self.skip_prefixes     = []   # ← بادئات التخطي بالقيمة
        self.skip_key_prefixes = []   # ← بادئات التخطي بالمفتاح

        # سياق الترجمة لمزوّدي الذكاء الاصطناعي (ai_context.AIContextSettings أو None)
        # context_entries = قائمة كل أسطر الملف لإيجاد الجيران حول كل دفعة.
        self.ai_context = None
        self.context_entries = None
        self.glossary_in_prompt = True
        self._ctx_local = threading.local()
        self._ctx_index_key = None
        self._ctx_index_map = {}

        # Translation Memory
        self.tm_enabled = True
        self.tm_fuzzy   = False   # Fuzzy match (أبطأ قليلاً)
        self.tm_fuzzy_threshold = 0.85
        try:
            self._tm = TranslationMemory()
        except Exception:
            _swallowed()
            self._tm = None
            self.tm_enabled = False

        # نظام الحماية
        if ProtectedTranslator is not None:
            self._protector = ProtectedTranslator()
            self.protection_enabled = True
        else:
            self._protector = None
            self.protection_enabled = False

        # محرك المعالجة اللاحقة العالمي
        if PostProcessor is not None:
            self._post_processor = PostProcessor(target_lang=self.target_lang)
        else:
            self._post_processor = None

        # نظام القاموس المخصص
        if Glossary is not None:
            self._glossary = Glossary()
        else:
            self._glossary = None

        # آخر سبب فشل حقيقي (نص عربي). يُملأ عند فشل المزوّد المحلي كي تعرضه
        # الواجهة بدل أن تبقى الخانات ❌ صامتة بلا تفسير.
        self.last_error = ""

    def close(self):
        """إغلاق موارد المحرك المحلية، خصوصاً اتصال ذاكرة الترجمة SQLite."""
        tm, self._tm = getattr(self, "_tm", None), None
        if tm is not None:
            try:
                tm.close()
            except Exception:
                _swallowed()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            return

    @contextmanager
    def context_for(self, items):
        """يحدد الأسطر الجاري ترجمتها في هذا الخيط حتى يُبنى سياقها عند الطلب."""
        prev = getattr(self._ctx_local, "items", None)
        self._ctx_local.items = list(items) if items else None
        try:
            yield
        finally:
            self._ctx_local.items = prev

    def _context_indices(self, items):
        entries = self.context_entries
        if not entries:
            return None
        key = (id(entries), len(entries))
        with self._lock:
            if self._ctx_index_key != key:
                self._ctx_index_map = {id(e): i for i, e in enumerate(entries)}
                self._ctx_index_key = key
            idx_map = self._ctx_index_map
        idx = []
        for it in items:
            i = idx_map.get(id(it))
            if i is None or i >= len(entries) or entries[i] is not it:
                return None
            idx.append(i)
        return idx

    def effective_concurrency(self) -> int:
        """التوازي الفعلي للمزوّد الحالي (1 للمحلي أو وضع «آمن»، وحتى 8 للسحابة)."""
        return _cloud_pool.effective_concurrency(
            self.provider,
            getattr(self, "cloud_concurrency", _cloud_pool.DEFAULT_CONCURRENCY),
            getattr(self, "delay_between_batches", 0.5),
            self.get_base_url(self.provider),
        )

    def _active_rate_gate(self):
        return _cloud_pool.current_rate_gate() or getattr(self, "_run_rate_gate", None)

    def current_context(self, source_texts=None):
        """نص السياق والقاموس للطلب الحالي — فارغ لغير مزوّدي الذكاء الاصطناعي أو عند التعطيل."""
        if self.provider not in CONTEXT_AWARE_PROVIDERS:
            return ""
        settings = self.ai_context
        glossary = self._glossary if getattr(self, "glossary_in_prompt", True) else None
        ai_enabled = settings is not None and bool(getattr(settings, "enabled", False))
        glossary_enabled = glossary is not None and bool(getattr(glossary, "enabled", True))
        if not ai_enabled and not glossary_enabled:
            return ""
        try:
            items = getattr(self._ctx_local, "items", None) or []
            if items:
                idx = self._context_indices(items)
                if idx is not None:
                    return build_context_for_entries(
                        settings, self.context_entries, idx,
                        target_lang=self.target_lang, glossary=glossary,
                    )
                return build_context(
                    settings, target_lang=self.target_lang, items=items, glossary=glossary,
                )
            fallback_items = [{"value": t} for t in (source_texts or ()) if t]
            return build_context(
                settings, target_lang=self.target_lang, items=fallback_items, glossary=glossary,
            )
        except Exception:
            _swallowed()
            return ""   # السياق والقاموس البرومبتي تحسين اختياري — لا يُسمح له بإيقاف الترجمة

    def set_provider(self, provider_name):
        """تغيير المزوّد.

        ذاكرة الجلسة (`_cache`) تُفرَّغ عند التغيير: كانت المفاتيح
        (لغة المصدر/الهدف + النص) بلا مزوّد، فتبديل المزوّد يعيد ترجمة
        المزوّد السابق بصمت — تُقاس فعلاً: Google ثم Argos ⇒ نفس نص Google.
        """
        self._breaker_reset()
        new_id = self.PROVIDERS.get(provider_name, "google")
        if new_id != self.provider:
            with self._lock:
                self._cache.clear()
        self.provider = new_id

    def cache_key(self, text: str) -> str:
        """مفتاح ذاكرة الجلسة: المزوّد والنموذج والاتجاه والنص.

        المزوّد داخل المفتاح ضرورة لا ترف: NLLB وArgos وGoogle تعطي نصوصاً
        مختلفة للسطر نفسه، والمستخدم يبدّل بينها ليقارن.
        """
        provider = self.provider or "google"
        model = ""
        if provider == "nllb_local":
            model = self.get_nllb_model() or ""
        elif provider == "argos_local":
            model = "{}→{}".format(self.source_lang, self.target_lang)
        return "{}\x00{}\x00{}_{}\x00{}".format(provider, model, self.source_lang, self.target_lang, text)

    def set_languages(self, source, target):
        self.source_lang = source
        self.target_lang = target
        if self._post_processor:
            self._post_processor = PostProcessor(target_lang=target) if PostProcessor else None

    def detect_language(self, text):
        try:
            detect = _detect_fn()
            if detect is not None and text and len(text.strip()) > 3:
                return detect(text)
        except Exception:
            _swallowed()
        return "unknown"

    def translate_text(self, text, bypass_cache: bool = False):
        """ترجمة نص واحد؛ bypass_cache=True يطلب ترجمة جديدة عند إعادة المحاولة صراحةً."""
        if not text or not text.strip():
            return text

        if re.match(r'^[\d\s\W]+$', text) and not re.search(r'[a-zA-Z\u0600-\u06FF]', text):
            return text

        # فحص كود برمجي
        if self.protection_enabled and self._protector:
            if self._protector.protector.should_skip(text):
                return text

        cache_key = self.cache_key(text)
        if not bypass_cache:
            with self._lock:
                if cache_key in self._cache:
                    return self._cache[cache_key]

        try:
            def _raw_translate(t):
                return self._do_translate(t)

            has_ctx = bool(getattr(self._ctx_local, "items", None))
            ctx_guard = nullcontext() if has_ctx else self.context_for([{"value": text}])
            with ctx_guard:
                if self.protection_enabled and self._protector:
                    result = self._protector.translate_with_protection(text, _raw_translate)
                else:
                    result = _raw_translate(text)

            if result and _guard.looks_untranslated(text, result, self.target_lang):
                # المزوّد أعاد الجملة كما هي: كانت تُعلَّم ✅ وتبقى إنجليزية في الملف.
                self.untranslated = int(getattr(self, "untranslated", 0) or 0) + 1
                raise TranslationError(
                    "المزوّد ({}) أعاد السطر كما هو دون ترجمة: {}".format(self.provider, text[:60]),
                    category="response")
            if result:
                # ── حذف BiDi فوراً — يمنع ظهورها في Notepad++ ──
                result = _BIDI_RE_TR.sub("", result)
                # تطبيق المعالجة اللاحقة العالمية
                if self._post_processor and result != text:
                    result = self._post_processor.process(result, original=text)
                # تطبيق القاموس المخصص
                if self._glossary:
                    result = self._glossary.apply(result, original=text)
                with self._lock:
                    self._cache[cache_key] = result
                return result
            # مزوّد أعاد نصاً فارغاً: لا يجوز إرجاع الأصل كأنه ترجمة —
            # كان ذلك يُعلَّم ✅ ويكتب الإنجليزية في ملف اللعبة (عيب صامت).
            raise TranslationError(
                "المزوّد ({}) أعاد نصاً فارغاً للسطر: {}".format(self.provider, text[:60]))

        except TranslationError:
            raise
        except Exception as e:
            # الرسالة كانت إنجليزية في واجهة عربية: "Translation error (google)"
            raise TranslationError("خطأ ترجمة ({}): {}".format(self.provider, e))

    _ESCAPE_MAP = {
        "\\n": "⟨BR⟩",
        "\\t": "⟨TAB⟩",
        "\\r": "⟨CR⟩",
    }

    _NL_PLACEHOLDER = "⟨BR⟩"      # محفوظ للتوافق مع أي كود قديم

    _NL_LITERAL     = "\\n"       # backslash + n كما يُخزّن في القيمة

    _ESCAPE_VARIANTS = {
        "\\n": ("⟨ br ⟩", "⟨br⟩", "< BR >", "<BR>", "<br>", "< br >"),
        "\\t": ("⟨ tab ⟩", "⟨tab⟩", "< TAB >", "<TAB>", "<tab>", "< tab >"),
        "\\r": ("⟨ cr ⟩", "⟨cr⟩", "< CR >", "<CR>", "<cr>", "< cr >"),
    }

    @classmethod
    def _protect_newlines(cls, text):
        """استبدال تسلسلات الهروب الحرفية بـ placeholders قبل الإرسال للـ API"""
        for literal, placeholder in cls._ESCAPE_MAP.items():
            text = text.replace(literal, placeholder)
        return text

    @classmethod
    def _restore_newlines(cls, text):
        """
        إعادة تسلسلات الهروب بعد استقبال الترجمة.
        يتعامل مع الحالات التي يحوّل فيها الـ API الـ placeholder:
          - يبقيه كما هو:  ⟨BR⟩  → \\n
          - يترجمه:        <BR>  → \\n  (نادر)
          - يضع مسافة:     ' '   — لا نصلح هذا تلقائياً
        """
        result = text
        for literal, placeholder in cls._ESCAPE_MAP.items():
            result = result.replace(placeholder, literal)
        # بعض الـ APIs تترجم الأقواس فتصير هكذا
        for literal, variants in cls._ESCAPE_VARIANTS.items():
            for v in variants:
                if v in result:
                    result = result.replace(v, literal)
        return result

    _LINE_SEP_RE = re.compile(r'(\\n|\r\n|\n|\r)')

    @classmethod
    def _count_seps(cls, t):
        return len(cls._LINE_SEP_RE.findall(t))

    # ── MyMemory مباشرةً عبر https ─────────────────────────────────
    # كان يمرّ عبر deep-translator: عنوان http غير مشفّر، بلا مهلة، ونص تحذير
    # انتهاء الحصة («MYMEMORY WARNING…») يُعاد كأنه ترجمة فيُكتب في الملف بعلامة ✅.
    _MYMEMORY_URL = "https://api.mymemory.translated.net/get"
    _MYMEMORY_TIMEOUT = (8, 25)
    _MYMEMORY_MAX_CHARS = 500
    _MYMEMORY_CODES = {"zh": "zh-CN", "zh-cn": "zh-CN", "zh-tw": "zh-TW", "he": "he", "iw": "he"}

    def _translate_mymemory(self, text):
        import requests
        if len(text) > self._MYMEMORY_MAX_CHARS:
            raise TranslationError(
                "MyMemory: السطر أطول من {} حرف — وهو حدّ الخدمة المجانية للطلب الواحد.".format(
                    self._MYMEMORY_MAX_CHARS), category="request")
        src = self.source_lang if self.source_lang and self.source_lang != "auto" else "en"
        tgt = self.target_lang or "ar"
        src = self._MYMEMORY_CODES.get(str(src).lower(), src)
        tgt = self._MYMEMORY_CODES.get(str(tgt).lower(), tgt)
        quota_msg = ("MyMemory: انتهت الحصة المجانية اليومية — انتظر حتى الغد أو اختر مزوّداً آخر "
                     "(Google Translate مجاني بلا حصة يومية).")
        try:
            resp = requests.get(self._MYMEMORY_URL,
                                params={"q": text, "langpair": "{}|{}".format(src, tgt)},
                                timeout=self._MYMEMORY_TIMEOUT)
        except requests.exceptions.Timeout:
            raise TranslationError("MyMemory: انتهت مهلة الاتصال — تحقّق من الإنترنت أو جرّب لاحقاً.",
                                   category="timeout")
        except requests.exceptions.SSLError as exc:
            raise TranslationError("MyMemory: خطأ شهادة SSL — قد يكون بروكسي أو برنامج حماية "
                                   "يعترض الاتصال. ({})".format(exc), category="network")
        except requests.RequestException as exc:
            raise TranslationError("MyMemory: تعذّر الاتصال بالخادم — تحقّق من الإنترنت. ({})".format(
                str(exc)[:160] or exc.__class__.__name__), category="network")
        code = int(getattr(resp, "status_code", 0) or 0)
        if code == 429:
            raise TranslationError(quota_msg, http_code=429, category="quota", fatal=True)
        try:
            data = resp.json()
        except (ValueError, TypeError):
            data = None
        if not isinstance(data, dict):
            raise TranslationError(
                "MyMemory: ردّ غير مفهوم من الخادم (HTTP {}).".format(code or "?"),
                http_code=code or None, category="provider" if code >= 500 or not code else "response")
        rdata = data.get("responseData") if isinstance(data.get("responseData"), dict) else {}
        out = rdata.get("translatedText")
        out = out if isinstance(out, str) else ""
        status = str(data.get("responseStatus") or code or "")
        details = str(data.get("responseDetails") or "")
        if (status == "429" or data.get("quotaFinished") is True
                or out.upper().startswith("MYMEMORY WARNING")
                or "USED ALL AVAILABLE FREE TRANSLATIONS" in (out + details).upper()):
            raise TranslationError(quota_msg, http_code=429, category="quota", fatal=True)
        if status not in ("200", "") or code >= 400:
            raise TranslationError(
                "MyMemory: الخادم رفض الطلب ({}) — {}".format(status or code, details[:160] or "بلا تفاصيل"),
                http_code=code or None, category="provider" if status.startswith("5") else "request")
        if not out.strip():
            raise TranslationError("MyMemory: الخادم لم يُرجع ترجمة لهذا السطر.", category="response")
        return out

    # ── قاطع الأخطاء الدائمة ───────────────────────────────────────
    # مفتاح مرفوض · رصيد منتهٍ · لا إنترنت: كان المحرك يحاول مع كل سطر حتى آخر
    # الملف (آلاف الطلبات الفاشلة، ودقائق من الانتظار مع Google). الآن: خطأ
    # دائم واحد، أو ‎_BREAKER_LIMIT‎ إخفاقات شبكة متتالية بلا أي نجاح بينها،
    # يوقف إرسال الطلبات؛ الأسطر الباقية تفشل فوراً بالسبب نفسه.
    _BREAKER_LIMIT = 4
    _BREAKER_TTL = 5.0
    _BREAKER_IGNORED = ("response", "request", "model", "aborted")
    _brk_lock = threading.Lock()

    def _breaker_reset(self):
        self._brk_fatal = ""
        self._brk_streak = 0
        self._brk_at = 0.0
        self.fatal_error = ""

    def _breaker_check(self):
        reason = getattr(self, "_brk_fatal", "")
        if not reason:
            return
        if (getattr(self, "_run_token", None) is None
                and _time.monotonic() - getattr(self, "_brk_at", 0.0) > self._BREAKER_TTL):
            self._breaker_reset()          # خارج تشغيل دفعي: يُعاد الفحص بعد مهلة قصيرة
            return
        raise TranslationError(reason, category="aborted", fatal=True)

    def _breaker_note(self, exc=None):
        with self._brk_lock:
            if exc is None:
                self._brk_streak = 0
                return
            cat = getattr(exc, "category", "") or ""
            fatal = bool(getattr(exc, "fatal", False)) or getattr(exc, "http_code", None) in (401, 402, 403, 456)
            if not fatal:
                if cat in self._BREAKER_IGNORED:
                    return
                self._brk_streak = getattr(self, "_brk_streak", 0) + (2 if getattr(exc, "retried", False) else 1)
                fatal = self._brk_streak >= self._BREAKER_LIMIT
            if fatal and not getattr(self, "_brk_fatal", ""):
                self._brk_fatal = str(exc)
                self._brk_at = _time.monotonic()
                self.fatal_error = str(exc)

    def _guarded_call(self, fn, *args):
        """طلب شبكة قابل للإيقاف، يمرّ عبر قاطع الأخطاء الدائمة."""
        self._breaker_check()
        try:
            result = _cancel.call(fn, *args)
        except TranslationError as exc:
            self._breaker_note(exc)
            raise
        except Exception as exc:
            self._breaker_note(exc)
            raise
        self._breaker_note(None)
        return result

    def _is_ai_provider(self):
        return self.provider == "lm_studio" or self.provider in _REG.AI_IDS

    def _guard_segment(self, source, result):
        """فحص سطر واحد عاد من المزوّد: اعتذار النموذج ⇒ خطأ؛ اقتباس مُضاف ⇒ يُحذف."""
        if not isinstance(result, str) or not result:
            return result
        if self._is_ai_provider():
            if (self.target_lang or "").split("-")[0].lower() != "en" and _guard.is_refusal(result, source):
                raise TranslationError(
                    "النموذج اعتذر عن ترجمة السطر بدل ترجمته: «{}»".format(result.strip()[:80]),
                    category="response")
            result = _guard.strip_wrapping_quotes(source, result)
        return result

    def _do_translate(self, text, preserve_lines=True):
        """
        ترجمة مع الحفاظ على بنية الأسطر.
        1) تجربة الترجمة دفعة واحدة؛ إن حافظ الناتج على عدد فواصل الأسطر نكتفي به.
        2) وإلا (المحرك دمج الأسطر/حذف الفقرات) نترجم كل سطر على حدة
           ونعيد الفواصل كما هي حرفياً.
        """
        result = self._do_translate_raw(text)
        if isinstance(result, str) and text:
            result = _guard.fix_placeholders(text, result)
            if self._BATCH_SEP not in text:
                result = self._guard_segment(text, result)
        if not preserve_lines or not text:
            return result
        n = self._count_seps(text)
        if n == 0 or self._count_seps(result) == n:
            return result

        parts = self._LINE_SEP_RE.split(text)
        out = []
        for i, part in enumerate(parts):
            if i % 2 == 1 or not re.search(r'[^\W\d_]', part):
                out.append(part)          # فاصل أو سطر بلا حروف: يبقى كما هو
                continue
            lead = part[:len(part) - len(part.lstrip())]
            trail = part[len(part.rstrip()):]
            core = part.strip()
            out.append(lead + self._do_translate_raw(core) + trail)
        return "".join(out)

    def _do_translate_raw(self, text):
        """كل طلب ترجمة يمرّ من هنا: يُفحص الإيقاف قبله، وطلب الشبكة يُترك فور الإيقاف.
        النماذج المحلية (حساب على المعالج) لا تُترك في الخلفية — يُفحص الإيقاف قبلها فقط."""
        if self.provider in self._LOCAL_PROVIDERS:
            _cancel.check()
            return self._do_translate_raw_impl(text)
        self._breaker_check()
        # سياق الأسطر (context_for) محفوظ لكل خيط ⇒ يُنقل إلى خيط الطلب المساعد
        ctx_local = getattr(self, "_ctx_local", None)
        ctx_items = getattr(ctx_local, "items", None) if ctx_local is not None else None

        def _request(t):
            if ctx_local is not None:
                ctx_local.items = ctx_items
            return self._do_translate_raw_impl(t)
        try:
            result = _cancel.call(_request, text)
        except Exception as exc:                 # TranslationStopped ليست Exception
            self._breaker_note(exc)
            raise
        self._breaker_note(None)
        return result

    def _do_translate_raw_impl(self, text):
        """تنفيذ الترجمة الفعلية مع حماية تسلسلات الهروب ‎\\n ‎\\t ‎\\r"""
        # حماية تسلسلات الهروب الحرفية قبل الإرسال
        has_nl      = any(lit in text for lit in self._ESCAPE_MAP)
        clean_text  = self._protect_newlines(text) if has_nl else text

        if self.provider == "google":
            result = self._translate_google(clean_text)

        elif self.provider == "mymemory":
            result = self._translate_mymemory(clean_text)

        elif self.provider == "microsoft":
            result = self._translate_microsoft(clean_text)

        elif self.provider == "chatgpt":
            result = self._translate_chatgpt(clean_text)

        elif self.provider == "gemini":
            result = self._translate_gemini(clean_text)

        elif self.provider == "lm_studio":
            result = self._translate_lm_studio(clean_text)

        elif self.provider == "nllb_local":
            result = self._translate_nllb(clean_text)

        elif self.provider == "argos_local":
            result = self._translate_argos_multi([clean_text])[0]

        elif self.provider == "deepl" or self.provider in _REG.CLIENT_IDS:
            # DeepL · Claude · DeepSeek · Mistral · Grok · Groq · OpenRouter · Ollama · مخصّص
            result = self._translate_ai_provider(self.provider, clean_text)

        else:
            result = self._translate_google(clean_text)

        # استعادة \\n بعد الترجمة
        if has_nl:
            result = self._restore_newlines(result)

        return result

    @staticmethod
    def _restore_edge_ws(original, translated):
        """
        يزيل الضوضاء التي يضيفها المترجم حول فاصل الدفعة، ثم يُعيد
        المسافات/الأسطر الجديدة البادئة والتابعة تماماً كما في الأصل.

        كان الكود السابق يعمل ‎[p.strip() for p in parts]‎ فكان يحذف
        بصمت أي سطر جديد أو مسافة بادئة في بداية/نهاية النص الأصلي —
        تلف لا يكتشفه فحص الـ placeholders لأن ‎_TOKEN_RE‎ يطابق
        ‎\\n‎ الحرفية فقط ولا يطابق السطر الحقيقي.
        """
        if not isinstance(translated, str) or not isinstance(original, str):
            return translated
        lead  = original[:len(original) - len(original.lstrip())]
        trail = original[len(original.rstrip()):]
        return lead + translated.strip() + trail

    def stop(self):
        """يوقف فوراً: يقطع الانتظار، ويترك الطلب الجاري (تُهمل نتيجته)، ولا يبدأ طلباً جديداً."""
        self._stop_flag = True
        tok = getattr(self, "_run_token", None)
        if tok is not None:
            tok.cancel()

    def pause(self):
        self._pause_flag = True

    def resume(self):
        self._pause_flag = False

    def clear_cache(self):
        with self._lock:
            self._cache.clear()

    def set_protection(self, enabled):
        self.protection_enabled = enabled

    def get_protection_stats(self):
        if self._protector:
            return self._protector.get_stats()
        return {}

    def reset_protection_stats(self):
        if self._protector:
            self._protector.reset_stats()

    @classmethod
    def get_language_code(cls, name):
        return cls.SUPPORTED_LANGUAGES.get(name, "ar")

    @classmethod
    def get_language_name(cls, code):
        for n, c in cls.SUPPORTED_LANGUAGES.items():
            if c == code:
                return n
        return code

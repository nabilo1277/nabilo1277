#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مزودو الترجمة الإضافيون — كانوا جزءاً من TranslationEngine."""

from contextlib import nullcontext
from utils.errors import swallowed as _swallowed
from typing import List
from translation_engine import cancel as _cancel
from translation_engine import _cloud_pool
from translation_engine.ai_providers import AIProviderError, translate_with_fallback
from translation_engine._translation_error import TranslationError
from utils.safe_url import safe_request, safe_urlopen   # http/https فقط + فحص التحويلات


class _ExtraProvidersMixin:
    """مزودو الترجمة الإضافيون: Microsoft/AI/LM Studio/Argos/NLLB/MyMemory."""

    _lm_studio_url   = "http://localhost:1234"

    _lm_studio_model = ""   # فارغ = أول موديل محمّل

    _nllb_model = ""        # فارغ = النموذج المُوصى به (nllb-600m)

    _lm_studio_temperature = 0.3   # ثابت مناسب للترجمة (حدّ الإخراج يُحسب من طول النص)

    _MYMEMORY_LANGS = {
        "en": "english", "ar": "arabic", "fr": "french", "de": "german",
        "es": "spanish", "it": "italian", "pt": "portuguese", "ru": "russian",
        "zh-cn": "chinese simplified", "zh-tw": "chinese traditional",
        "ja": "japanese", "ko": "korean", "tr": "turkish", "nl": "dutch",
        "pl": "polish", "sv": "swedish", "da": "danish", "nb": "norwegian bokmål",
        "no": "norwegian bokmål", "fi": "finnish", "cs": "czech", "hu": "hungarian",
        "ro": "romanian", "el": "greek", "hi": "hindi", "th": "thai",
        "vi": "vietnamese", "id": "indonesian", "ms": "malay", "tl": "filipino",
        "fa": "persian", "he": "hebrew", "ur": "urdu", "auto": "auto",
    }

    @classmethod
    def _mymemory_lang(cls, code):
        if not code:
            return "auto"
        c = str(code).strip().lower()
        if c in cls._MYMEMORY_LANGS:
            return cls._MYMEMORY_LANGS[c]
        # إن كان الاسم الإنجليزي أصلاً (english/arabic...) اقبله كما هو
        if c in cls._MYMEMORY_LANGS.values():
            return c
        return c

    _LOCAL_PROVIDERS = ("nllb_local", "argos_local")

    def _translate_microsoft(self, text):
        try:
            import translators as _ts
        except Exception:
            raise TranslationError("translators module not installed or no internet")
        try:
            src = self.source_lang if self.source_lang != "auto" else "auto"
            lang_map = {"zh-CN": "zh-Hans", "zh-TW": "zh-Hant"}
            tgt = lang_map.get(self.target_lang, self.target_lang)
            if src in lang_map:
                src = lang_map[src]
            result = _ts.translate_text(text, translator="bing",
                                        from_language=src, to_language=tgt)
            if not result or not str(result).strip():
                # لا يُعاد الأصل كأنه ترجمة (كان يُعلَّم ✅)
                raise TranslationError("Microsoft: الخادم لم يُرجع ترجمة لهذا السطر.", category="response")
            return result
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError("Microsoft: {}".format(e))

    def _fallback_context_texts(self, text):
        """يوفّر نصوصاً لاستخراج مصطلحات القاموس عند الاستدعاء المباشر بلا `context_for`."""
        if getattr(getattr(self, "_ctx_local", None), "items", None):
            return None
        if not text:
            return None
        raw = str(text)
        escape_map = getattr(self, "_ESCAPE_MAP", None)
        if escape_map:
            for literal, placeholder in escape_map.items():
                if placeholder in raw:
                    raw = raw.replace(placeholder, literal)
        sep = getattr(self, "_BATCH_SEP", "\n||||\n")
        return raw.split(sep) if sep in raw else [raw]

    def _translate_ai_provider(self, provider, text):
        from translation_engine.translator import TranslationEngine
        """Translate through the rebuilt OpenAI/Gemini clients.

        The HTTP client is independent from Qt.  Batch translation already runs
        in a worker thread; the Settings dialog uses a dedicated test thread.
        Only a confirmed model-not-found response activates a model fallback.
        """
        api_key = TranslationEngine._api_keys.get(provider, "").strip()
        context = self.current_context(source_texts=self._fallback_context_texts(text))

        def _once():
            return translate_with_fallback(
                provider,
                api_key=api_key,
                models=TranslationEngine.models_chain(provider),
                text=text,
                source_lang=self.source_lang,
                target_lang=self.target_lang,
                context=context,
                base_url=TranslationEngine.get_base_url(provider),
            )
        try:
            return self._with_transient_retry(_once)
        except AIProviderError as exc:
            raise self._ai_error_to_translation_error(exc, api_key) from exc

    # خطأ عابر (429 «rate limit» · 5xx · مهلة · انقطاع لحظي): ننتظر ونعيد قبل أن
    # تفشل الدفعة كلها وتُعاد سطراً سطراً (كان طلبان فاشلان يكلّفان ~50 طلباً).
    _TRANSIENT_WAITS = {"quota": (2.0, 6.0), "provider": (1.5, 4.0), "timeout": (1.0,), "network": (1.0,)}

    def _with_transient_retry(self, fn):
        from translation_engine.output_guard import retry_hint_seconds
        attempt = 0
        while True:
            try:
                return fn()
            except AIProviderError as exc:
                waits = self._TRANSIENT_WAITS.get(exc.category, ())
                if not exc.is_transient or attempt >= len(waits):
                    raise
                wait = waits[attempt]
                if exc.category == "quota":
                    wait = retry_hint_seconds(getattr(exc, "detail", ""), wait)
                attempt += 1
                _cancel.sleep(wait)

    @staticmethod
    def _ai_error_to_translation_error(exc, api_key=""):
        """رسالة عربية مفهومة + التفصيل الأصلي بين قوسين، بلا مفتاح."""
        from translation_engine import provider_registry as _R
        from translation_engine.output_guard import scrub_secrets
        detail = scrub_secrets(str(exc), api_key)
        cat = getattr(exc, "category", "") or ""
        head = _R.ERROR_AR.get(cat)
        if cat == "quota" and exc.is_permanent:
            head = "نفد الرصيد أو الحصة لدى المزوّد — راجع خطتك والفوترة."
        msg = "{} ({})".format(head, detail) if head else detail
        err = TranslationError(
            msg, http_code=getattr(exc, "status_code", None),
            category=cat, fatal=bool(getattr(exc, "is_permanent", False)))
        # خطأ عابر استنفد إعادات المحاولة: يُحسب مضاعفاً في قاطع الأخطاء حتى لا
        # ننتظر دقائق قبل إعلان أن المزوّد لا يستجيب.
        err.retried = bool(getattr(exc, "is_transient", False))
        return err

    def _translate_chatgpt(self, text):
        """Translate through OpenAI Responses API."""
        return self._translate_ai_provider("chatgpt", text)

    def _translate_gemini(self, text):
        """Translate through Gemini GenerateContent API."""
        return self._translate_ai_provider("gemini", text)

    def _translate_nllb(self, text):
        """ترجمة سطر واحد عبر النموذج المحلي (عملية فرعية معزولة)."""
        out = self._translate_nllb_multi([text])
        return out[0] if out else text

    def _translate_nllb_multi(self, texts):
        """دفعة حقيقية للنموذج المحلي: طلب واحد لعدة أسطر (يضاعف السرعة)."""
        from local_nmt import client as _LN
        try:
            res = _LN.translate_batch(texts, model_id=self.get_nllb_model(),
                                      src=self.source_lang, tgt=self.target_lang)
        except _LN.LocalNMTError as exc:
            raise TranslationError(str(exc)) from exc
        except Exception as exc:                       # noqa: BLE001
            raise TranslationError("تعذّرت الترجمة المحلية: {}".format(exc)) from exc
        if len(res) != len(texts):
            raise TranslationError("الترجمة المحلية أعادت عدداً مختلفاً من الأسطر.")
        return [self._restore_edge_ws(t, r) for t, r in zip(texts, res)]

    def _translate_argos_multi(self, texts):
        """دفعة عبر حزمة Argos المثبّتة لاتجاه (source_lang → target_lang).

        الرموز المحمية **لا تُرسَل للنموذج**: نُحمّيها ثم نُجزّئ السطر ونترجم
        المقاطع النصية فقط، ثم نُعيد تركيب السطر بالرموز في مواضعها.
        السبب مقيس: Argos يُسقط `[E]` و`__1__` و`<1>` و`{1}` و`%1%` … كلها،
        وأحياناً يُفسد السطر كله بشرطات سفلية طويلة.
        """
        from local_nmt import client as _LN
        from local_nmt import segments as _SEG

        protector = self._protector if self.protection_enabled else None
        masked: List[str] = []
        states: List[dict] = []          # خريطة رموز كل سطر على حدة (protect يمسح المشتركة)
        for t in texts:
            state: dict = {}
            try:
                masked.append(protector.protector.protect(t) if protector else t)
                if protector and t and t.strip():
                    state = dict(protector.protector._placeholders)
            except Exception:                          # noqa: BLE001
                _swallowed()
                masked.append(t)
            states.append(state)

        def _run(batch):
            try:
                out = _LN.translate_argos(batch, src=self.source_lang, tgt=self.target_lang)
            except _LN.LocalNMTError as exc:
                self.last_error = str(exc)
                raise TranslationError(str(exc)) from exc
            except Exception as exc:                   # noqa: BLE001
                self.last_error = "تعذّرت ترجمة Argos: {}".format(exc)
                raise TranslationError(self.last_error) from exc
            if len(out) != len(batch):
                raise TranslationError("حزمة Argos أعادت عدداً مختلفاً من الأسطر.")
            return out

        try:
            rebuilt = _SEG.translate_masked_lines(masked, _run)
        except ValueError as exc:
            raise TranslationError(str(exc)) from exc

        # إعادة محاولة مُوجَّهة: Argos يُرجع بعض العبارات القصيرة بلا ترجمة
        # (`Iron Sword` ⇒ `Iron Sword`) بينما يترجمها مع نقطة. نُعيد المحاولة
        # لهذه الأسطر فقط، ونقبل الناتج إن اختلف فعلاً، ثم ننزع النقطة الزائدة.
        retry = [i for i, (orig, line) in enumerate(zip(texts, rebuilt))
                 if _SEG.needs_retry(orig, line)]
        if retry:
            try:
                second = _SEG.translate_masked_lines(
                    [masked[i].rstrip() + "." for i in retry], _run)
            except Exception:                      # noqa: BLE001
                _swallowed()
                second = []
            for i, cand in zip(retry, second):
                if not cand:
                    continue
                clean = cand.strip()
                if clean.endswith("."):
                    clean = clean[:-1].rstrip()
                if clean and clean.casefold() != str(texts[i]).strip().casefold():
                    rebuilt[i] = clean

        out: List[str] = []
        for orig, line, state in zip(texts, rebuilt, states):
            if protector is not None:
                try:
                    line = protector.protector.unprotect(line, state=state)
                except Exception:                      # noqa: BLE001
                    _swallowed()
            out.append(self._restore_edge_ws(orig, line))
        # حاجز الجودة: سطر تالف ⇒ None ليُعلَّم ❌ ولا يُكتب في المشروع
        guarded = _SEG.mark_corrupted(texts, out)
        rejected = sum(1 for x in guarded if x is None)
        if rejected:
            self.rejected += rejected
            if not self.last_error:
                self.last_error = ("رُفض {} سطراً لاحتمال تلف الناتج (رموز/شرطات سفلية). "
                                   "أعد ترجمتها، أو بدّل المزوّد لهذه الأسطر.".format(rejected))
        return guarded

    def _translate_lm_studio(self, text):
        from translation_engine.translator import TranslationEngine
        """ترجمة عبر LM Studio (OpenAI-compatible local API)"""
        import urllib.request, json as _json
        base_url = (TranslationEngine._lm_studio_url or "http://localhost:1234").rstrip("/")
        model    = TranslationEngine._lm_studio_model or None
        temperature = TranslationEngine._lm_studio_temperature
        # حدّ الإخراج من طول النص (كان 1000 ثابتاً فيقطع الدفعات الطويلة).
        # يستعمل LM Studio نفس تعليمات المزودين الآخرين حتى لا تختلف قواعد التنسيق.
        from translation_engine.ai_providers import _instructions, _output_budget
        max_tokens = _output_budget(text)

        src = self.source_lang if self.source_lang != "auto" else "English"
        tgt = self.target_lang
        context = self.current_context(source_texts=self._fallback_context_texts(text))
        segments = text.count(self._BATCH_SEP) + 1 if self._BATCH_SEP in text else 1
        prompt = "{}\n\nText to translate:\n{}".format(
            _instructions(src, tgt, context, segments), text)

        payload = {"messages": [{"role": "user", "content": prompt}],
                   "temperature": temperature, "max_tokens": max_tokens}
        if model:
            payload["model"] = model

        try:
            req = safe_request(
                "{}/v1/chat/completions".format(base_url),
                data=_json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with safe_urlopen(req, timeout=60) as resp:
                data = _json.loads(resp.read().decode("utf-8"))

            # Validate response structure
            if "choices" not in data or not data["choices"]:
                raise TranslationError("LM Studio: Invalid response format - no choices")
            if "message" not in data["choices"][0]:
                raise TranslationError("LM Studio: Invalid response format - no message")

            from translation_engine.output_guard import clean_ai_reply
            choice = data["choices"][0]
            result = clean_ai_reply(str(choice["message"].get("content") or "")).strip()
            if not result:
                # كان يُعاد النص الأصلي فيُعلَّم ✅ ويُكتب بالإنجليزية في ملف اللعبة.
                raise TranslationError(
                    "LM Studio: النموذج لم يُرجع نصاً (ردّ فارغ أو تفكير فقط) — جرّب نموذجاً آخر "
                    "أو قلّل حجم الدفعة.", category="response")
            if str(choice.get("finish_reason") or "") == "length":
                raise TranslationError(
                    "LM Studio: الرد مبتور (بلغ النموذج حدّ الإخراج) — قلّل حجم الدفعة.",
                    category="response")
            return result
        except urllib.error.HTTPError as e:
            from translation_engine.output_guard import scrub_secrets
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                body = ""
            raise TranslationError(
                "LM Studio: الخادم ردّ بخطأ HTTP {} — {}".format(e.code, scrub_secrets(body or str(e.reason))),
                http_code=e.code, category="provider")
        except urllib.error.URLError as e:
            err = str(e.reason) if hasattr(e, 'reason') else str(e)
            raise TranslationError(
                "LM Studio: تعذّر الاتصال ({}) — تأكد أن LM Studio مفتوح، وأن Local Server "
                "يعمل، وأن العنوان صحيح: {}".format(err, base_url), category="network")
        except TranslationError:
            raise
        except Exception as e:
            err = str(e)
            if "Connection refused" in err or "111" in err or "10061" in err:
                raise TranslationError(
                    "LM Studio: لا يمكن الاتصال — تأكد أن LM Studio مفتوح وأن "
                    "Local Server يعمل على {}".format(base_url))
            if "404" in err:
                raise TranslationError(
                    "LM Studio: Endpoint not found - check your URL and model configuration")
            if "timeout" in err.lower() or "timed out" in err.lower():
                raise TranslationError(
                    "LM Studio: انتهت المهلة — النموذج ما زال يُحمَّل أو أنه بطيء جداً.",
                    category="timeout")
            raise TranslationError("LM Studio error: {}".format(e))

    _DEEPL_MAX_TEXTS = 50

    def _translate_multi_deepl(self, texts):
        """دفعة DeepL الحقيقية: ‎"text": [..]‎ — كل سطر عنصر مستقل في الطلب."""
        from translation_engine.translator import TranslationEngine
        from translation_engine.ai_providers import DeepLClient
        api_key = TranslationEngine._api_keys.get("deepl", "").strip()
        out = []
        for start in range(0, len(texts), self._DEEPL_MAX_TEXTS):
            chunk = list(texts[start:start + self._DEEPL_MAX_TEXTS])
            flags = [any(lit in t for lit in self._ESCAPE_MAP) for t in chunk]
            sent = [self._protect_newlines(t) if f else t for t, f in zip(chunk, flags)]

            def _request(payload=sent):
                client = DeepLClient(api_key)
                try:
                    return self._with_transient_retry(lambda: client.translate_many(
                        payload, source_lang=self.source_lang, target_lang=self.target_lang))
                except AIProviderError as exc:
                    raise self._ai_error_to_translation_error(exc, api_key) from exc

            res = self._guarded_call(_request)
            for src_t, f, r in zip(chunk, flags, res):
                if f:
                    r = self._restore_newlines(r)
                out.append(self._restore_edge_ws(src_t, r))
        return out

    def _translate_multi(self, texts, items=None):
        """
        ترجمة عدة نصوص في طلب واحد باستخدام separator نادر.
        يُعيد قائمة بنفس الترتيب.
        """
        if not texts:
            return []
        if len(texts) == 1:
            return [self._do_translate(texts[0])]

        # Google Translate لا يضمن الحفاظ على فاصل الدفعة داخل النص المترجم.
        # إرسال عدة أسطر في q واحد قد يؤدي إلى دمج/إعادة صياغة الفاصل،
        # ثم يفشل parser في معرفة أين ينتهي كل سطر. لذلك Google يستخدم
        # طلبات مستقلة هنا مع تأخير صغير لتقليل احتمالية rate-limit.
        # النموذج المحلي يترجم القائمة كلها في طلب واحد — لا حاجة لفاصل نصي
        if self.provider == "nllb_local":
            _cancel.check()
            return self._translate_nllb_multi(texts)
        if self.provider == "argos_local":
            _cancel.check()
            return self._translate_argos_multi(texts)

        if self.provider == "google":
            return self._translate_multi_google(texts)

        # MyMemory: حدّ 500 حرف للطلب ولا يضمن بقاء فاصل الدفعة ⇒ سطر لكل طلب.
        if self.provider == "mymemory":
            return [self._restore_edge_ws(t, self._do_translate(t)) for t in texts]

        # DeepL يقبل قائمة نصوص في الطلب الواحد — لا حاجة لفاصل نصي قد يغيّره.
        if self.provider == "deepl":
            return self._translate_multi_deepl(texts)

        has_ctx = bool(getattr(getattr(self, "_ctx_local", None), "items", None))
        ctx_items = list(items) if items and len(items) == len(texts) else [{"value": t} for t in texts]
        ctx_guard = nullcontext() if has_ctx else self.context_for(ctx_items)
        with ctx_guard:
            combined = self._BATCH_SEP.join(texts)
            result   = self._do_translate(combined, preserve_lines=False)

        # تقسيم النتيجة
        parts = result.split(self._BATCH_SEP)
        if len(parts) == len(texts):
            parts = [self._guard_segment(texts[i], p) for i, p in enumerate(parts)]

        # إذا اختلف عدد الأجزاء → حاول بـ separator بديل أو ارجع للفردي
        if len(parts) != len(texts):
            # محاولة بـ \n||\n (اختصار)
            parts2 = result.split("\n||\n")
            if len(parts2) == len(texts):
                return [self._restore_edge_ws(texts[i], self._guard_segment(texts[i], p))
                        for i, p in enumerate(parts2)]
            # fallback: ترجم كل سطر على حدة (متوازياً عند التفعيل ومن خارج خيط عامل)
            limit = self.effective_concurrency() if hasattr(self, "effective_concurrency") else 1
            gate = self._active_rate_gate() if hasattr(self, "_active_rate_gate") else None
            if limit > 1 and len(texts) > 1 and not _cloud_pool.in_cloud_worker():
                if items and len(items) == len(texts):
                    def _one_with_ctx(pair):
                        t_one, it_one = pair
                        with self.context_for([it_one]):
                            return self._restore_edge_ws(t_one, self._do_translate(t_one))
                    return _cloud_pool.parallel_map(
                        list(zip(texts, items)),
                        _one_with_ctx,
                        limit=limit,
                        gate=gate,
                        is_stopped=lambda: bool(getattr(self, "_stop_flag", False)),
                    )
                return _cloud_pool.parallel_map(
                    list(texts),
                    lambda t_one: self._restore_edge_ws(t_one, self._do_translate(t_one)),
                    limit=limit,
                    gate=gate,
                    is_stopped=lambda: bool(getattr(self, "_stop_flag", False)),
                )
            if items and len(items) == len(texts):
                out = []
                for t, it in zip(texts, items):
                    with self.context_for([it]):
                        out.append(self._restore_edge_ws(t, self._do_translate(t)))
                return out
            return [self._restore_edge_ws(t, self._do_translate(t)) for t in texts]

        return [self._restore_edge_ws(texts[i], p) for i, p in enumerate(parts)]

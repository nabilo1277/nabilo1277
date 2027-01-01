#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""واجهة الضبط العامة — كانت جزءاً من TranslationEngine."""

from utils.errors import swallowed as _swallowed
from translation_engine import provider_registry as _REG
from translation_engine.ai_providers import GEMINI_DEFAULT_MODEL, OPENAI_DEFAULT_MODEL


class _ConfigApiMixin:
    """واجهة الضبط العامة: مفاتيح، نماذج، روابط، إعدادات LM Studio و NLLB."""

    @classmethod
    def set_api_key(cls, provider, key):
        """حفظ مفتاح API"""
        cls._api_keys[provider] = key.strip()

    @classmethod
    def set_model(cls, provider, model):
        """تخصيص نموذج LLM لمزوّد (يُحفظ في الإعدادات)"""
        model = (model or "").strip()
        if model:
            cls._models[provider] = model

    @classmethod
    def reset_model(cls, provider):
        """إرجاع النموذج إلى الافتراضي في السجلّ."""
        spec = _REG.get(provider)
        if provider == "chatgpt":
            cls._models[provider] = OPENAI_DEFAULT_MODEL
        elif provider == "gemini":
            cls._models[provider] = GEMINI_DEFAULT_MODEL
        elif spec is not None:
            cls._models[provider] = spec.default_model

    @classmethod
    def set_base_url(cls, provider, url):
        """عنوان خادم مخصّص (فارغ = الافتراضي)."""
        url = (url or "").strip().rstrip("/")
        if url:
            cls._base_urls[provider] = url
        else:
            cls._base_urls.pop(provider, None)

    @classmethod
    def get_base_url(cls, provider):
        if provider == "lm_studio":
            return cls._lm_studio_url
        if cls._base_urls.get(provider):
            return cls._base_urls[provider]
        spec = _REG.get(provider)
        return spec.base_url if spec is not None else ""

    @classmethod
    def get_model(cls, provider):
        """النموذج الحالي لمزوّد"""
        return cls._models.get(provider, "")

    @classmethod
    def models_chain(cls, provider):
        """النموذج المختار أولاً ثم البدائل المعروفة"""
        chain = [cls._models.get(provider, "")]
        chain += cls._MODEL_FALLBACKS.get(provider, [])
        out = []
        for m in chain:
            if m and m not in out:
                out.append(m)
        return out

    @classmethod
    def get_api_key(cls, provider):
        """الحصول على مفتاح API"""
        return cls._api_keys.get(provider, "")

    @classmethod
    def set_lm_studio_url(cls, url):
        cls._lm_studio_url = url.rstrip("/") if url.strip() else "http://localhost:1234"

    @classmethod
    def get_lm_studio_url(cls):
        return cls._lm_studio_url

    @classmethod
    def set_lm_studio_model(cls, model):
        cls._lm_studio_model = model.strip()

    @classmethod
    def get_lm_studio_model(cls):
        return cls._lm_studio_model

    @classmethod
    def set_nllb_model(cls, model_id):
        cls._nllb_model = (model_id or "").strip().lower()

    @classmethod
    def get_nllb_model(cls):
        if cls._nllb_model:
            return cls._nllb_model
        try:
            from local_nmt.specs import DEFAULT_MODEL_ID
            return DEFAULT_MODEL_ID
        except Exception:
            _swallowed()
            return "nllb-600m"

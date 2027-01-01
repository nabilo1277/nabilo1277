#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إعدادات المزوّدين — الجسر بين config.json ومخزن المفاتيح ومحرك الترجمة (بلا Qt).

  • المفاتيح  → utils/secret_store (مشفّرة، خارج config.json)
  • النماذج   → config["provider_models"]  {id: model}
  • العناوين  → config["provider_urls"]    {id: url}   (Ollama / مخصّص / LM Studio)
  • آخر اختبار → config["provider_status"] {id: {"ok": bool, "ts": epoch, "msg": str, "ms": int}}

الترحيل: المفاتيح القديمة chatgpt_key / gemini_key في config.json (ونسخها
الاحتياطية .bak1-3) تُنقل إلى المخزن وتُمحى من الملفات تلقائياً عند أول تشغيل.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os
import time
from typing import Dict, Optional, Tuple

from translation_engine import provider_registry as R

LEGACY_KEY_FIELDS = {"chatgpt": "chatgpt_key", "gemini": "gemini_key"}
LEGACY_MODEL_FIELDS = {"chatgpt": "chatgpt_model", "gemini": "gemini_model"}


def _store(store=None):
    if store is not None:
        return store
    from utils.secret_store import get_store
    return get_store()


def _engine():
    from translation_engine.translator import TranslationEngine
    return TranslationEngine


# ══════════════════════════════════════════════════════════════════
#  الترحيل
# ══════════════════════════════════════════════════════════════════

def _scrub_backups(config_path: str) -> None:
    """امحُ المفاتيح الصريحة من config.json.bak1..3 (تُكتب بلا تغيير آخر)."""
    for i in range(1, 6):
        path = "{}.bak{}".format(config_path, i)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                continue
            if not any(doc.get(k) for k in LEGACY_KEY_FIELDS.values()):
                continue
            for k in LEGACY_KEY_FIELDS.values():
                if k in doc:
                    doc[k] = ""
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=4)
            os.replace(tmp, path)
        except Exception:
            _swallowed()
            continue


def migrate_legacy_keys(config, store=None) -> list:
    """انقل chatgpt_key/gemini_key من config إلى المخزن — يُعيد المعرّفات المنقولة."""
    store = _store(store)
    moved = []
    values = {}
    for pid, field in LEGACY_KEY_FIELDS.items():
        val = (config.get(field, "") or "").strip()
        if val:
            if not store.get(pid):
                values[pid] = val
            moved.append(pid)
    if not moved:
        return []
    try:
        if values:
            store.set_many(values)
    except Exception:
        _swallowed()
        return []          # فشل المخزن ⇒ لا نمحو شيئاً من config
    for pid in moved:
        config.set(LEGACY_KEY_FIELDS[pid], "")
    try:
        config.save()
    except Exception:
        _swallowed()
    path = getattr(config, "config_path", "")
    if path:
        _scrub_backups(path)
    return moved


# ══════════════════════════════════════════════════════════════════
#  التحميل إلى المحرك
# ══════════════════════════════════════════════════════════════════

def load_into_engine(config, store=None) -> None:
    """يُستدعى مرة عند بدء النافذة الرئيسية."""
    store = _store(store)
    TE = _engine()
    migrate_legacy_keys(config, store)
    keys = {}
    try:
        keys = store.all()
    except Exception:
        _swallowed()
        keys = {}
    for pid in R.KEY_IDS:
        TE.set_api_key(pid, keys.get(pid, ""))

    models = dict(config.get("provider_models", {}) or {})
    for pid, field in LEGACY_MODEL_FIELDS.items():
        if pid not in models and config.get(field, ""):
            models[pid] = config.get(field, "")
    for pid, model in models.items():
        if pid == "lm_studio":
            continue
        if model:
            TE.set_model(pid, model)

    urls = dict(config.get("provider_urls", {}) or {})
    for pid, url in urls.items():
        if pid == "lm_studio":
            continue
        TE.set_base_url(pid, url)


def current_values(pid: str) -> Dict[str, str]:
    """القيم الفعّالة الآن في المحرك (لتعبئة النافذة)."""
    TE = _engine()
    if pid == "lm_studio":
        return {"key": "", "model": TE.get_lm_studio_model(), "url": TE.get_lm_studio_url()}
    return {"key": TE.get_api_key(pid), "model": TE.get_model(pid), "url": TE.get_base_url(pid)}


def save_values(config, values: Dict[str, Dict[str, str]], store=None) -> None:
    """values = {pid: {"key":..., "model":..., "url":...}} — يحفظ ويطبّق فوراً."""
    store = _store(store)
    TE = _engine()
    keys = {pid: (v.get("key") or "").strip() for pid, v in values.items()
            if "key" in v and pid in R.KEY_IDS}
    if keys:
        store.set_many(keys)       # قد يرفع استثناء ⇒ لا نغيّر شيئاً آخر
        for pid, k in keys.items():
            TE.set_api_key(pid, k)

    models = dict(config.get("provider_models", {}) or {})
    urls = dict(config.get("provider_urls", {}) or {})
    for pid, v in values.items():
        if "model" in v:
            m = (v.get("model") or "").strip()
            if pid == "lm_studio":
                TE.set_lm_studio_model(m)
                config.set("lm_studio_model", m)
            else:
                if m:
                    models[pid] = m
                    TE.set_model(pid, m)
                else:
                    models.pop(pid, None)
                    TE.reset_model(pid)
                if pid in LEGACY_MODEL_FIELDS:
                    config.set(LEGACY_MODEL_FIELDS[pid], m)
        if "url" in v:
            u = (v.get("url") or "").strip()
            if pid == "lm_studio":
                TE.set_lm_studio_url(u)
                config.set("lm_studio_url", TE.get_lm_studio_url())
            else:
                spec = R.get(pid)
                if spec is not None and u and u.rstrip("/") != spec.base_url.rstrip("/"):
                    urls[pid] = u.rstrip("/")
                else:
                    urls.pop(pid, None)
                TE.set_base_url(pid, u)
    config.set("provider_models", models)
    config.set("provider_urls", urls)
    config.save()


# ══════════════════════════════════════════════════════════════════
#  الجاهزية وآخر اختبار
# ══════════════════════════════════════════════════════════════════

def readiness(pid: str, src: Optional[str] = None, tgt: Optional[str] = None) -> Tuple[bool, str]:
    """(جاهز؟, سبب عربي) — فحص محلي بلا شبكة قبل بدء الترجمة.

    المزوّدان المحليان (NLLB / Argos) يُفحصان أيضاً: نموذج ناقص أو حزمة لغوية
    غير مثبّتة تعني ❌ صامتة عند الترجمة، فالأفضل إخبار المستخدم قبل البدء.
    `src`/`tgt` مطلوبان لـ Argos لأنه زوج لغوي لكل حزمة.
    """
    spec = R.get(pid)
    if spec is None:
        return True, ""
    vals = current_values(pid)
    if spec.needs_key and not vals["key"]:
        return False, "{} يحتاج مفتاح API ولم يُحفظ مفتاح بعد.".format(spec.label)
    if spec.protocol == R.P_OPENAI_CHAT and spec.url_editable:
        if not vals["url"]:
            return False, "أدخل عنوان خادم {}.".format(spec.label)
        if not vals["model"]:
            return False, "اختر نموذجاً لـ {} (زر «جلب النماذج»).".format(spec.label)
    if pid == R.P_ARGOS:
        try:
            from local_nmt import client as _LN
            return _LN.argos_readiness(src or "en", tgt or "ar")
        except Exception as exc:                         # noqa: BLE001
            _swallowed()
            return False, "تعذّر فحص حزم Argos: {}".format(exc)
    if pid == R.P_NLLB:
        try:
            from local_nmt import client as _LN
            return _LN.nllb_readiness(_nllb_model_id())
        except Exception as exc:                         # noqa: BLE001
            _swallowed()
            return False, "تعذّر فحص النموذج المحلي: {}".format(exc)
    return True, ""


def _nllb_model_id() -> str:
    """النموذج المحلي المختار في الإعدادات (فارغ = الافتراضي)."""
    try:
        from translation_engine.translator import TranslationEngine
        return (TranslationEngine._nllb_model or "").strip() or "nllb-600m"
    except Exception:                                    # noqa: BLE001
        _swallowed()
        return "nllb-600m"


def get_status(config, pid: str) -> Optional[dict]:
    st = (config.get("provider_status", {}) or {}).get(pid)
    return st if isinstance(st, dict) else None


def set_status(config, pid: str, ok: Optional[bool], msg: str = "", ms: int = 0,
               save: bool = True) -> None:
    allst = dict(config.get("provider_status", {}) or {})
    if ok is None:
        allst.pop(pid, None)
    else:
        allst[pid] = {"ok": bool(ok), "ts": int(time.time()), "msg": (msg or "")[:200], "ms": int(ms)}
    config.set("provider_status", allst)
    if save:
        try:
            config.save()
        except Exception:
            _swallowed()


def ago_ar(ts: int, now: Optional[float] = None) -> str:
    """«منذ 5 دقائق» — صياغة مختصرة."""
    if not ts:
        return ""
    d = int((now or time.time()) - ts)
    if d < 60:
        return "الآن"
    if d < 3600:
        return "منذ {} د".format(d // 60)
    if d < 86400:
        return "منذ {} س".format(d // 3600)
    return "منذ {} يوم".format(d // 86400)

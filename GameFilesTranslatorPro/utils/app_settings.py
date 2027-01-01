#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إعدادات التطبيق العامة (بلا Qt): القيم الافتراضية، الترحيل من الإصدارات القديمة، والتطبيق على المحرك.

ما تغيّر عن الإصدار القديم:
  • «التأخير بين الطلبات» صار 3 خيارات (سريع / متوازن / آمن) — وكان يُحفظ ولا يُقرأ عند التشغيل.
  • «الترجمة المجمّعة» (مربّع منفصل) أُلغيت: حجم الدفعة 1 = سطراً بسطر، وأكبر = مجمّعة.
  • أُزيلت مفاتيح لم يعد لها أي أثر (LM Studio المكررة في نافذة المزوّدين، البرومبت المخصص، وضع السرعة…).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import Any, Dict, Optional

try:
    from _version import __version__ as _APP_VERSION
except ImportError:
    _APP_VERSION = ""

# (المعرّف، الاسم، التأخير بالثواني، الوصف)
SPEED_PRESETS = (
    ("fast", "سريع", 0.2, "أقصر انتظار بين الطلبات — للمزوّدين المدفوعين والخوادم المحلية."),
    ("balanced", "متوازن", 0.5, "الافتراضي — مناسب لأغلب الحالات ومنها Google المجاني."),
    ("safe", "آمن", 1.5, "انتظار أطول — عند ظهور «طلبات كثيرة» (429) أو الحظر المؤقت."),
)
SPEED_IDS = tuple(p[0] for p in SPEED_PRESETS)
DEFAULT_SPEED = "balanced"

BATCH_MIN, BATCH_MAX, DEFAULT_BATCH = 1, 500, 50
CONCURRENCY_MIN, CONCURRENCY_MAX, DEFAULT_CONCURRENCY = 1, 8, 4
FUZZY_MIN, FUZZY_MAX, DEFAULT_FUZZY = 60, 99, 85

ENCODINGS = (
    ("", "تلقائي — نفس ترميز الملف الأصلي (موصى به)"),
    ("utf-8", "UTF-8"),
    ("utf-8-sig", "UTF-8 مع BOM — بعض الألعاب تحتاجه"),
    ("utf-16", "UTF-16"),
    ("utf-16-le", "UTF-16 LE"),
    ("cp1256", "Windows-1256 (عربي قديم)"),
    ("cp1252", "Windows-1252 (غربي قديم)"),
    ("latin-1", "Latin-1"),
    ("ascii", "ASCII"),
    ("shift_jis", "Shift-JIS (ياباني)"),
    ("euc-kr", "EUC-KR (كوري)"),
    ("gb2312", "GB2312 (صيني)"),
)

# مفاتيح بلا أي أثر بعد التنظيف — تُحذف من config.json عند التشغيل
OBSOLETE_KEYS = (
    "lm_studio_enabled",          # كان يُحفظ ولا يقرؤه أي جزء من البرنامج
    "lm_studio_custom_prompt",    # البرومبت المخصص (LM Studio فقط) ← «سياق الترجمة والأسلوب»
    "lm_studio_temperature",      # ثابت 0.3
    "lm_studio_max_tokens",       # يُحسب من طول النص
    "speed_mode",                 # بقايا لا تُستعمل
    "batch_enabled",              # ← حجم الدفعة 1
    "new_feature",                # بقايا قديمة بلا أي مستهلك في الكود
    "fix_on_save_mode",           # بقايا قديمة قبل نظام game_arabic
)


def _provider_labels():
    try:
        from translation_engine import provider_registry as _REG
        return [s.label for s in _REG.SPECS]
    except ImportError:
        return None


def speed_delay(speed_id: str) -> float:
    for pid, _n, d, _ in SPEED_PRESETS:
        if pid == speed_id:
            return d
    return speed_delay(DEFAULT_SPEED)


def speed_from_delay(delay: Any) -> str:
    """أقرب خيار لتأخير قديم (من الشريط السابق 0.05–5 ثوانٍ)."""
    try:
        d = float(delay)
    except (TypeError, ValueError):
        return DEFAULT_SPEED
    return min(SPEED_PRESETS, key=lambda p: abs(p[2] - d))[0]


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def migrate(cfg) -> bool:
    """يحوّل إعدادات الإصدارات القديمة ويحذف المفاتيح الميتة. يُرجع True إن تغيّر شيء."""
    changed = False
    data = getattr(cfg, "config", None)
    if data is None:
        data = getattr(cfg, "data", None)

    def has(k):
        try:
            return k in data if data is not None else cfg.get(k, None) is not None
        except Exception:
            _swallowed()
            return False

    if not has("speed"):
        cfg.set("speed", speed_from_delay(cfg.get("delay", 0.5)))
        changed = True
    if has("batch_enabled") and cfg.get("batch_enabled", True) is False:
        cfg.set("batch_size", 1)          # «الترجمة المجمّعة» كانت متوقفة ⇒ سطراً بسطر
        changed = True
    for k in OBSOLETE_KEYS:
        if has(k):
            try:
                if data is not None:
                    data.pop(k, None)
                else:
                    cfg.set(k, None)
                changed = True
            except Exception:
                _swallowed()
    sid = cfg.get("speed", DEFAULT_SPEED)
    if sid not in SPEED_IDS:
        cfg.set("speed", DEFAULT_SPEED)
        sid = DEFAULT_SPEED
        changed = True
    if cfg.get("delay", None) != speed_delay(sid):
        cfg.set("delay", speed_delay(sid))
        changed = True
    if cfg.get("theme", None) == "darkly":
        cfg.set("theme", "dark")
        changed = True
    if _APP_VERSION and has("version") and cfg.get("version", None) != _APP_VERSION:
        cfg.set("version", _APP_VERSION)
        changed = True
    if has("available_providers"):
        labels = _provider_labels()
        if labels and cfg.get("available_providers", None) != labels:
            cfg.set("available_providers", labels)
            changed = True
    return changed


def apply_to_engine(cfg, engine) -> None:
    """يطبّق الإعدادات المحفوظة على محرك الترجمة (عند التشغيل وبعد «حفظ»)."""
    engine.delay_between_batches = speed_delay(cfg.get("speed", DEFAULT_SPEED))
    size = _clamp(cfg.get("batch_size", DEFAULT_BATCH), BATCH_MIN, BATCH_MAX, DEFAULT_BATCH)
    engine.batch_size = size
    engine.batch_enabled = size > 1
    engine.cloud_concurrency = _clamp(
        cfg.get("cloud_concurrency", DEFAULT_CONCURRENCY),
        CONCURRENCY_MIN, CONCURRENCY_MAX, DEFAULT_CONCURRENCY,
    )
    engine.tm_fuzzy = bool(cfg.get("tm_fuzzy", False))
    engine.tm_fuzzy_threshold = _clamp(cfg.get("tm_fuzzy_threshold", DEFAULT_FUZZY),
                                       FUZZY_MIN, FUZZY_MAX, DEFAULT_FUZZY) / 100.0
    prev_gl_prompt = bool(getattr(engine, "glossary_in_prompt", True))
    new_gl_prompt = bool(cfg.get("glossary_in_prompt", True))
    engine.glossary_in_prompt = new_gl_prompt
    if prev_gl_prompt != new_gl_prompt and hasattr(engine, "clear_cache"):
        engine.clear_cache()


def snapshot(cfg) -> Dict[str, Any]:
    """القيم الحالية كما تعرضها نافذة الإعدادات."""
    return {
        "speed": cfg.get("speed", DEFAULT_SPEED) if cfg.get("speed", DEFAULT_SPEED) in SPEED_IDS else DEFAULT_SPEED,
        "batch_size": _clamp(cfg.get("batch_size", DEFAULT_BATCH), BATCH_MIN, BATCH_MAX, DEFAULT_BATCH),
        "cloud_concurrency": _clamp(
            cfg.get("cloud_concurrency", DEFAULT_CONCURRENCY),
            CONCURRENCY_MIN, CONCURRENCY_MAX, DEFAULT_CONCURRENCY,
        ),
        "tm_fuzzy": bool(cfg.get("tm_fuzzy", False)),
        "tm_fuzzy_threshold": _clamp(cfg.get("tm_fuzzy_threshold", DEFAULT_FUZZY), FUZZY_MIN, FUZZY_MAX,
                                     DEFAULT_FUZZY),
        "glossary_in_prompt": bool(cfg.get("glossary_in_prompt", True)),
        "encoding": str(cfg.get("encoding", "") or ""),
        "locked_tags": bool(cfg.get("locked_tags", True)),
        "tm_learn_edits": bool(cfg.get("tm_learn_edits", True)),
        "auto_propagate": bool(cfg.get("auto_propagate", True)),
        "tm_panel_visible": bool(cfg.get("tm_panel_visible", True)),
        "engine_profile": str(cfg.get("engine_profile", "generic") or "generic"),
        "reserved_chars": str(cfg.get("reserved_chars", "") or ""),
        "theme": "light" if cfg.get("theme", "dark") == "light" else "dark",
    }


def save(cfg, values: Dict[str, Any], engine: Optional[object] = None) -> None:
    """يحفظ القيم العامة (ما يخص النافذة الرئيسية تطبّقه النافذة نفسها لتتزامن قوائمها)."""
    sid = values.get("speed", DEFAULT_SPEED)
    if sid not in SPEED_IDS:
        sid = DEFAULT_SPEED
    cfg.set("speed", sid)
    cfg.set("delay", speed_delay(sid))
    cfg.set("batch_size", _clamp(values.get("batch_size", DEFAULT_BATCH), BATCH_MIN, BATCH_MAX, DEFAULT_BATCH))
    if "cloud_concurrency" in values:
        cfg.set("cloud_concurrency", _clamp(
            values.get("cloud_concurrency", DEFAULT_CONCURRENCY),
            CONCURRENCY_MIN, CONCURRENCY_MAX, DEFAULT_CONCURRENCY,
        ))
    cfg.set("tm_fuzzy", bool(values.get("tm_fuzzy", False)))
    cfg.set("tm_fuzzy_threshold", _clamp(values.get("tm_fuzzy_threshold", DEFAULT_FUZZY),
                                         FUZZY_MIN, FUZZY_MAX, DEFAULT_FUZZY))
    if "glossary_in_prompt" in values:
        cfg.set("glossary_in_prompt", bool(values["glossary_in_prompt"]))
    cfg.set("encoding", str(values.get("encoding", "") or ""))
    cfg.set("engine_profile", str(values.get("engine_profile", "generic") or "generic"))
    cfg.set("reserved_chars", str(values.get("reserved_chars", "") or ""))
    if engine is not None:
        apply_to_engine(cfg, engine)

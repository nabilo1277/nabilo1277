#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
load_plan.py — قرار فتح الملف: **أي معالج؟ وأي إجراء؟** — منطق نقي بلا Qt.

قبل 3.8.30 كان هذا القرار مبعثراً داخل `_load_file` في
`ui/main_window/controllers/files.py`: دالة واحدة بـ≈360 سطراً وتعقيد
سيكلوماتي **104**، فيها 16 فرع `elif ext == ... and X.can_handle(path)`
مخلوطة بأزرار الواجهة وحفظ التقدّم وكاش الجلسة. النتيجة: إضافة صيغة جديدة
تعني تعديل دالة لا يغطيها أي اختبار، وأي خطأ في شرط يمنع فتح كل الصيغ.

الآن القرار هنا وحده، كجدول مرتّب (`HANDLER_RULES`) — **مصدر واحد للحقيقة**
بنفس فلسفة `file_handlers.SPECS`:

    plan = decide_load("/games/foo.json")
    plan.kind, plan.handler_factory, plan.needs_uasset_columns ...

الترتيب مهم ويُحفظ حرفياً كما كان (الكشف بالمحتوى يسبق الامتداد)، والاختبارات
في `tests/test_load_plan_characterization.py` تُجمّد هذا السلوك لكل امتداد
ولكل حالة كشف حقيقية، فلا ينزلق تفكيك لاحق.

لا يستورد Qt ولا واجهة: يمكن اختباره وحده، ويُستدعى من طبقة التحكم فقط.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Callable, Optional

from file_handlers import HANDLER_FACTORIES, STRUCTURED_EXTS, _handler_class

# ── أنواع القرار ────────────────────────────────────────────────────────
OPEN = "open"                    # افتح الملف بالمعالج المحدَّد
IOSTORE_REDIRECT = "iostore"     # .utoc/.ucas ⇒ يُفتح الـ .pak المرافق بدلاً منه
NO_IOSTORE_PAK = "no_iostore"    # حاوية UE5 بلا pak مرافق ⇒ رسالة توضيحية
FOREIGN_PAK = "foreign_pak"      # .pak ليس من Unreal ⇒ عرض «ثنائي بالمثال»
UNSUPPORTED = "unsupported"      # لا معالج ولا نمط مخصص


@dataclass(frozen=True)
class LoadPlan:
    """نتيجة قرار الفتح — بيانات فقط، لا سلوك."""
    kind: str
    path: str
    ext: str
    handler_factory: Optional[Callable[[], object]] = None
    # ← المعالج يُبنى فوراً بعد القرار (dialogs الأعمدة تحتاج كائن المعالج)
    direct_custom: bool = False        # مأخوذ من «نمط مخصص» (لا يحتاج configure)
    needs_columns_ask: bool = False    # نافذة اختيار أعمدة uasset (وضع ملف واحد)
    is_pak: bool = False               # يمرّ بـ_load_pak_with_key
    is_psb: bool = False               # يمرّ بـ_load_psb_archive
    is_bethesda: bool = False
    note: str = ""                     # سبب القرار (للتشخيص والسجل)

    def with_handler(self, factory, *, direct_custom: bool = False) -> "LoadPlan":
        return replace(self, kind=OPEN, handler_factory=factory,
                       direct_custom=direct_custom)


# ══════════════════════════════════════════════════════════════════════
#  جدول القواعد — الترتيب هو السلوك (محفوظ حرفياً من الشيفرة السابقة)
# ══════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class HandlerRule:
    """قاعدة واحدة: امتدادات (أو الكل) + كاشف محتوى اختياري + معالج."""
    name: str
    exts: Optional[tuple]           # None = أي امتداد
    handler: str                    # اسم الصفّ في file_handlers
    detector: Optional[str] = None  # دالة can_handle على الصفّ (كشف بالمحتوى)
    needs_columns_ask: bool = False
    is_pak: bool = False
    is_psb: bool = False

    def matches(self, path: str, ext: str) -> bool:
        if self.exts is not None and ext not in self.exts:
            return False
        if self.detector is None:
            return True
        cls = _handler_class(self.handler)
        detector = getattr(cls, self.detector, None)
        return bool(detector and detector(path))


HANDLER_RULES: tuple[HandlerRule, ...] = (
    # ── .txt: كشف بالمحتوى قبل TxtHandler ─────────────────────────────
    HandlerRule("unity_loctable", (".txt",), "UnityLocTableHandler", "can_handle"),
    HandlerRule("valve_vdf_txt", (".txt",), "CfgHandler", "can_handle_vdf_txt"),
    # ── XML العائلة: XLIFF ثم XmlL10n ثم No Man's Sky ثم MXML ─────────
    HandlerRule("xliff", (".xliff", ".xlf"), "XliffHandler"),
    HandlerRule("xliff_in_xml", (".xml",), "XliffHandler", "can_handle"),
    HandlerRule("xml_l10n", (".xml",), "XmlL10nHandler", "can_handle"),
    HandlerRule("nms", (".mxml", ".exml", ".xml"), "NmsHandler", "can_handle"),
    HandlerRule("mxml", (".mxml", ".fxml"), "MxmlHandler", "can_handle"),
    # ── JSON: RPG Maker ثم JSON مفتاح/قيمة ────────────────────────────
    HandlerRule("rpgmaker", (".json",), "RpgMakerHandler", "can_handle"),
    HandlerRule("json_key_value", (".json",), "JsonPatternHandler", "can_handle"),
    # ── بقية الصيغ النصية ─────────────────────────────────────────────
    HandlerRule("po", (".po", ".pot"), "PoHandler", "can_handle"),
    HandlerRule("scs_sui", (".sui",), "SuiHandler", "can_handle"),
    HandlerRule("apple_strings", (".strings",), "StringsHandler", "can_handle"),
    HandlerRule("resx", (".resx", ".resw"), "ResxHandler", "can_handle"),
    HandlerRule("renpy", (".rpy",), "RpyHandler", "can_handle"),
    HandlerRule("subtitles", (".srt", ".vtt", ".ass", ".ssa"), "SrtHandler", "can_handle"),
    HandlerRule("godot", (".tscn", ".tres"), "GodotHandler", "can_handle"),
    # ── ثنائيات/حاويات بلا كشف: الامتداد كافٍ ─────────────────────────
    HandlerRule("msbt", (".msbt",), "MsbtHandler"),
    HandlerRule("sqlite", (".db", ".sqlite", ".sqlite3"), "SqliteHandler"),
    HandlerRule("psb", None, "PsbArchiveHandler", is_psb=True),          # يُفعّل بالكشف أدناه
    HandlerRule("locres", (".locres",), "LocresHandler"),
    HandlerRule("uasset", (".uasset", ".uexp"), "UassetHandler", needs_columns_ask=True),
    HandlerRule("unreal_pak", (".pak",), "UnrealPakHandler", is_pak=True),
    HandlerRule("unity_bundle", (".bundle", ".assets", ".unity3d", ".ab", ".cy"),
                "UnityBundleHandler"),
)

# الأنماط المخصصة لا تُطبَّق على هذه الصيغ المهيكلة (ثنائيات/قواعد بيانات)
CUSTOM_PATTERN_EXCLUDED_HANDLERS = frozenset({"PsbArchiveHandler", "BethesdaStringsHandler"})


def _normalize_ext(ext: str) -> str:
    ext = (ext or "").lower()
    return ext if not ext or ext.startswith(".") else "." + ext


def resolve_iostore(path: str, sibling_pak: Optional[Callable[[str], Optional[str]]] = None) -> LoadPlan:
    """`.utoc/.ucas` حاوية UE5: الأصول فقط، والـ locres في الـ .pak المرافق."""
    if sibling_pak is None:
        from file_handlers.unreal_pak_handler import iostore_sibling_pak as sibling_pak
    pak = sibling_pak(path)
    if not pak:
        return LoadPlan(NO_IOSTORE_PAK, path, os.path.splitext(path)[1].lower(),
                        note="حاوية UE5 بلا pak مرافق")
    return LoadPlan(IOSTORE_REDIRECT, pak, ".pak", note="فتح الـ pak المرافق")


def _psb_or_registry(path: str, ext: str):
    """PSB يُكتشف بالمحتوى للامتدادات الغامضة (.m/.bin)، وإلا فالسجل بالامتداد."""
    if ext in (".m", ".bin"):
        psb = _handler_class("PsbArchiveHandler")
        if psb.can_handle(path):
            return psb, True
    return HANDLER_FACTORIES.get(ext), False


def _detect_context(path: str, ext: str):
    """كشف السياق من المحتوى: (hcls من السجل/PSB, is_psb, is_bethesda, non_unreal_pak)."""
    is_bethesda = False
    if ext in (".strings", ".dlstrings", ".ilstrings"):
        is_bethesda = _handler_class("BethesdaStringsHandler").can_handle(path)

    hcls, is_psb = _psb_or_registry(path, ext)
    if is_bethesda:
        hcls, is_psb = _handler_class("BethesdaStringsHandler"), False

    non_unreal_pak = False
    if ext == ".pak":
        non_unreal_pak = not _handler_class("UnrealPakHandler").can_handle_content(path)
        if non_unreal_pak:
            hcls = None
    return hcls, is_psb, is_bethesda, non_unreal_pak


def _plan_without_handler(path: str, ext: str, non_unreal_pak: bool, try_custom_pattern):
    """لا معالج معروف: نمط مخصص يكفي، وإلا .pak غريب، وإلا صيغة غير مدعومة."""
    custom = try_custom_pattern(path) if try_custom_pattern else None
    if custom is not None:
        return LoadPlan(OPEN, path, ext, handler_factory=lambda: custom,
                        direct_custom=True, note="نمط مخصص")
    if non_unreal_pak:
        return LoadPlan(FOREIGN_PAK, path, ext, note="pak ليس من Unreal")
    return LoadPlan(UNSUPPORTED, path, ext)


def _plan_from_custom_pattern(path: str, ext: str, hcls, try_custom_pattern):
    """الأنماط المخصصة تتقدّم على المعالج — إلا للصيغ المهيكلة/الثنائية."""
    if try_custom_pattern is None:
        return None
    if ext in STRUCTURED_EXTS or getattr(hcls, "__name__", "") in CUSTOM_PATTERN_EXCLUDED_HANDLERS:
        return None
    custom = try_custom_pattern(path)
    if custom is None:
        return None
    return LoadPlan(OPEN, path, ext, handler_factory=lambda: custom,
                    direct_custom=True, note="نمط مخصص (أولوية)")


def _plan_from_rules(path: str, ext: str, in_folder_mode: bool, is_psb: bool):
    """جدول القواعد بالترتيب (الكشف بالمحتوى يسبق الامتداد)."""
    for rule in HANDLER_RULES:
        if rule.is_psb and not is_psb:
            continue
        if rule.matches(path, ext):
            return LoadPlan(
                OPEN, path, ext,
                handler_factory=_handler_class(rule.handler),
                needs_columns_ask=rule.needs_columns_ask and not in_folder_mode,
                is_pak=rule.is_pak,
                is_psb=rule.is_psb or is_psb,
                note=rule.name,
            )
    return None


def decide_load(
    path: str,
    *,
    try_custom_pattern: Optional[Callable[[str], object]] = None,
    sibling_pak: Optional[Callable[[str], Optional[str]]] = None,
    in_folder_mode: bool = False,
) -> LoadPlan:
    """القرار الكامل لفتح `path` — بلا أي أثر جانبي على الواجهة.

    `try_custom_pattern(path)` يُحقَن من طبقة التحكم (يعرض/يقرأ أنماط المستخدم)،
    و`sibling_pak` اختياري للاختبار.
    """
    ext = _normalize_ext(os.path.splitext(path or "")[1])
    if ext in (".utoc", ".ucas"):
        redirect = resolve_iostore(path, sibling_pak)
        if redirect.kind == NO_IOSTORE_PAK:
            return redirect
        path, ext = redirect.path, redirect.ext

    hcls, is_psb, is_bethesda, non_unreal_pak = _detect_context(path, ext)
    if hcls is None:
        return _plan_without_handler(path, ext, non_unreal_pak, try_custom_pattern)

    custom_plan = _plan_from_custom_pattern(path, ext, hcls, try_custom_pattern)
    if custom_plan is not None:
        return custom_plan

    if is_bethesda:
        return LoadPlan(OPEN, path, ext,
                        handler_factory=_handler_class("BethesdaStringsHandler"),
                        is_bethesda=True, note="Bethesda .strings (ثنائي)")

    return (_plan_from_rules(path, ext, in_folder_mode, is_psb)
            or LoadPlan(OPEN, path, ext, handler_factory=hcls, note="registry"))


def load_in_background(path: str, ext: str, *, size_threshold: int = 96 * 1024,
                       offscreen: bool = False) -> bool:
    """هل تُقرأ الصيغة في خيط خلفي (منع تجمّد الواجهة)؟

    كان القرار مضمّناً في `_load_file`؛ هنا صار دالة صغيرة قابلة للاختبار:
    الملفات > 96KB أو الحاويات الثنائية الثقيلة تُقرأ في الخلفية.
    """
    if offscreen:
        return False
    ext = _normalize_ext(ext)
    if ext in (".bundle", ".assets", ".unity3d", ".ab", ".cy",
               ".locres", ".db", ".sqlite", ".sqlite3", ".msbt"):
        return True
    try:
        return os.path.getsize(path) > size_threshold
    except OSError:
        return False

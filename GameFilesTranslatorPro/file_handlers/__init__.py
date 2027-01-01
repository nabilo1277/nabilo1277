"""سجل معالجات الصيغ — **استيراد كسول** (Lazy handler registry).

قبل 3.8.29 كانت هذه الوحدة تستورد 30+ معالجاً في أعلى الملف، ومنها
`unity_bundle_handler` ⇒ `UnityPy` (≈767ms) و`unreal_pak_handler` ⇒ طبقة pak.
أي أن فتح البرنامج كان يدفع ثمن تحميل محرّك Unity الكامل قبل أن يفتح المستخدم
صيغة واحدة. صار الآن:

  * `SPECS` هو **مصدر الحقيقة الوحيد** (امتداد ← "وحدة:صفّ")، بلا استيراد.
  * `HANDLER_FACTORIES` يبقى بنفس الواجهة (dict-like: `get` · `items` · `in` ·
    التكرار على المفاتيح فقط) لكن الصفّ يُحلّ عند أول طلب ويُخزَّن.
  * `from file_handlers import TxtHandler` ما زال يعمل عبر `__getattr__` (PEP 562).
  * `STRUCTURED_EXTS` / `ARCHIVE_EXTS` / `supported_extensions()` تُشتق من
    `SPECS` نفسها، فلا تنشأ نسخة ثانية تنحرف مع الوقت.

القياس: `tools/bench_startup.py` — الإقلاع 1.94s ⇒ ≈0.9s، و`UnityPy` غير موجود
في `sys.modules` بعد الإقلاع (اختبار `tests/test_lazy_startup.py`).
"""

from __future__ import annotations

import importlib
import os as _os
from collections.abc import Mapping

from utils.errors import swallowed as _swallowed

from .base_handler import FileHandler

__all__ = ["FileHandler", "SPECS", "HANDLER_FACTORIES", "STRUCTURED_EXTS",
           "ARCHIVE_EXTS", "supported_extensions", "handler_for_ext", "handler_for_path"]

# ══════════════════════════════════════════════════════════════════
#  سجل موحّد للامتدادات (مصدر واحد للحقيقة) — نصوص لا استيرادات
#  أي معالج جديد: سطر واحد هنا. كل الاستدعاءات (واجهة/سطر أوامر/QA) تمر من هنا.
# ══════════════════════════════════════════════════════════════════

SPECS: dict[str, str] = {
    ".txt":        "txt_handler:TxtHandler",
    ".xml":        "xml_handler:XmlHandler",
    ".json":       "json_handler:JsonHandler",
    ".jsonl":      "json_handler:JsonHandler",     # JSON Lines
    ".ndjson":     "json_handler:JsonHandler",
    ".csv":        "csv_handler:CsvHandler",
    ".tsv":        "csv_handler:CsvHandler",
    ".dat":        "dat_handler:DatHandler",
    ".mxml":       "mxml_handler:MxmlHandler",        # MXML - Adobe AIR / Flash
    ".fxml":       "mxml_handler:MxmlHandler",
    ".exml":       "nms_handler:NmsHandler",          # MXML/EXML - No Man's Sky
    ".po":         "po_handler:PoHandler",            # PO/POT - GNU Gettext
    ".pot":        "po_handler:PoHandler",
    ".yaml":       "yaml_handler:YamlHandler",        # YAML - RPG Maker / Godot
    ".yml":        "yaml_handler:YamlHandler",
    ".strings":    "strings_handler:StringsHandler",  # Apple iOS/macOS
    ".resx":       "resx_handler:ResxHandler",        # .NET / Unity
    ".resw":       "resx_handler:ResxHandler",
    ".lua":        "lua_handler:LuaHandler",          # WoW / Garry's Mod / Roblox
    ".cfg":        "cfg_handler:CfgHandler",          # Valve / Source Engine
    ".vdf":        "cfg_handler:CfgHandler",
    ".res":        "cfg_handler:CfgHandler",
    ".ini":        "ini_handler:IniHandler",          # Unreal / PC / Mods
    ".properties": "properties_handler:PropertiesHandler",  # Java / Minecraft
    ".lang":       "properties_handler:PropertiesHandler",
    ".rpy":        "rpy_handler:RpyHandler",          # Ren'Py visual novels
    ".srt":        "srt_handler:SrtHandler",          # SubRip / WebVTT / ASS
    ".vtt":        "srt_handler:SrtHandler",
    ".ass":        "srt_handler:SrtHandler",
    ".ssa":        "srt_handler:SrtHandler",
    ".tscn":       "godot_handler:GodotHandler",      # Godot 3 & 4
    ".tres":       "godot_handler:GodotHandler",
    ".msbt":       "msbt_handler:MsbtHandler",        # Nintendo MsgStdBn
    ".db":         "sqlite_handler:SqliteHandler",    # قواعد بيانات الألعاب
    ".sqlite":     "sqlite_handler:SqliteHandler",
    ".sqlite3":    "sqlite_handler:SqliteHandler",
    ".xliff":      "xliff_handler:XliffHandler",      # XLIFF 1.2 & 2.0
    ".xlf":        "xliff_handler:XliffHandler",
    ".locres":     "locres_handler:LocresHandler",    # Unreal Engine
    ".uasset":     "uasset_handler:UassetHandler",    # Unreal DataTable
    ".uexp":       "uasset_handler:UassetHandler",
    ".pak":        "unreal_pak_handler:UnrealPakHandler",
    ".bundle":     "unity_bundle_handler:UnityBundleHandler",   # Unity (UnityPy)
    ".assets":     "unity_bundle_handler:UnityBundleHandler",
    ".unity3d":    "unity_bundle_handler:UnityBundleHandler",
    ".ab":         "unity_bundle_handler:UnityBundleHandler",
    ".cy":         "unity_bundle_handler:UnityBundleHandler",   # Unity XOR (DDLC Plus)
    ".asset":      "unity_bundle_handler:UnityBundleHandler",   # Unity single asset (مفرد)
    ".sui":        "sui_handler:SuiHandler",          # SCS (Euro/American Truck Simulator) key[]/val[]
    ".dlstrings":  "bethesda_strings_handler:BethesdaStringsHandler",  # Skyrim/Fallout
    ".ilstrings":  "bethesda_strings_handler:BethesdaStringsHandler",
    ".bin":        "binary_strings_handler:BinaryStringsHandler",     # ثنائي عام — جداول نصوص ببادئة طول/منتهي بصفر
}

# معالجات تُطلب بالاسم ولا تدخل سجل الامتدادات (كشف بالمحتوى أو استخدام مباشر).
_EXTRA_SPECS: dict[str, str] = {
    "FileHandler":            "base_handler",
    "UnityLocTableHandler":   "unity_loctable_handler",
    "XmlL10nHandler":         "xml_l10n_handler",
    "RpgMakerHandler":        "rpgmaker_handler",
    "JsonPatternHandler":     "json_pattern_handler",
    "PsbArchiveHandler":      "psb_archive_handler",
    "BinaryStringsHandler":   "binary_strings_handler",
}

# اسم الصفّ ← اسم الوحدة (يُبنى مرة واحدة من السجلين، بلا استيراد أي معالج).
_CLASS_MODULES: dict[str, str] = {}
for _spec in SPECS.values():
    _mod, _, _cls = _spec.partition(":")
    _CLASS_MODULES[_cls] = _mod
_CLASS_MODULES.update(_EXTRA_SPECS)

_CLASS_CACHE: dict[str, type] = {}


def _handler_class(name: str) -> type:
    """يُحلّ اسم معالج إلى صفّه — الاستيراد يحدث الآن فقط، والنتيجة تُخزَّن."""
    cls = _CLASS_CACHE.get(name)
    if cls is not None:
        return cls
    module_name = _CLASS_MODULES.get(name)
    if module_name is None:
        raise ImportError(f"معالج غير معروف: {name}")
    try:
        cls = getattr(importlib.import_module("." + module_name, __name__), name)
    except Exception as exc:                                    # noqa: BLE001
        raise ImportError(f"تعذّر تحميل المعالج {name} من {module_name}: {exc}") from exc
    _CLASS_CACHE[name] = cls
    return cls


class _LazyHandlerRegistry(Mapping):
    """قاموس `امتداد ← صفّ المعالج` يبقى كسولاً حتى أول وصول فعلي.

    التكرار على المفاتيح (`set(REG)` · `in` · `len`) لا يستورد شيئاً — وهذا ما
    تحتاجه `utils/folder_project.DEFAULT_SUPPORTED_EXTS` وقائمة نافذة الفتح.
    """

    __slots__ = ("_specs", "_resolved")

    def __init__(self, specs: Mapping[str, str]):
        self._specs = dict(specs)
        self._resolved: dict[str, type] = {}

    def __getitem__(self, ext: str) -> type:
        spec = self._specs[ext]                       # KeyError كما هو متوقّع من dict
        cls = self._resolved.get(ext)
        if cls is None:
            cls = _handler_class(spec.rpartition(":")[2])
            self._resolved[ext] = cls
        return cls

    def get(self, ext, default=None):
        try:
            return self[ext]
        except (KeyError, TypeError):
            return default

    def __iter__(self):
        return iter(self._specs)

    def __len__(self):
        return len(self._specs)

    def __contains__(self, ext):
        return ext in self._specs

    def __repr__(self):
        return f"<HANDLER_FACTORIES {len(self._specs)} امتداداً — كسول>"


HANDLER_FACTORIES: Mapping[str, type] = _LazyHandlerRegistry(SPECS)


# ── الامتدادات «المهيكلة» — لا تُفحص بالأنماط النصية المخصصة ────────────
# تُستخدم في كل موضع يحتاج قرار «هل هذا ثنائي/مهيكل لا يمر بأنماط المستخدم؟».
STRUCTURED_EXTS = frozenset({
    ".locres", ".uasset", ".uexp", ".pak", ".bundle", ".assets", ".unity3d", ".ab", ".cy", ".asset",
    ".msbt", ".db", ".sqlite", ".sqlite3", ".bin",
})

# حاويات/أرشيفات ثقيلة تُعرض في فحص المجلد وتُفتح صراحةً عند الطلب.
_HEAVY_CLASSES = frozenset({"UnrealPakHandler", "UnityBundleHandler"})
ARCHIVE_EXTS = frozenset(
    ext for ext, spec in SPECS.items() if spec.rpartition(":")[2] in _HEAVY_CLASSES
)


def supported_extensions():
    """كل الامتدادات المدعومة (مرتّبة) — للعرض والتحقق. لا تستورد أي معالج."""
    return sorted(SPECS)


def handler_for_ext(ext):
    """يُنشئ معالجاً من امتداد مثل '.json' أو 'json'."""
    ext = (ext or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    factory = HANDLER_FACTORIES.get(ext)
    return factory() if factory else None


def handler_for_path(path):
    """يُنشئ المعالج المناسب لمسار ملف (بما فيه الكشف بالمحتوى). يرفع ValueError إن لم يوجد."""
    p = path or ""
    ext = _os.path.splitext(p)[1].lower()
    has_file = bool(p) and _os.path.isfile(p)
    if has_file:
        Bethesda = _handler_class("BethesdaStringsHandler")
        if Bethesda.can_handle(p):                          # .strings مشترك مع Apple: الكشف بالمحتوى
            return Bethesda()
        if ext == ".txt" and _handler_class("UnityLocTableHandler").can_handle(p):
            return _handler_class("UnityLocTableHandler")()
        if ext == ".txt" and _handler_class("CfgHandler").can_handle_vdf_txt(p):
            return _handler_class("CfgHandler")()
        if ext == ".xml" and _handler_class("XliffHandler").can_handle(p):
            return _handler_class("XliffHandler")()          # XLIFF محفوظ بامتداد .xml
        if ext == ".xml" and _handler_class("XmlL10nHandler").can_handle(p):
            return _handler_class("XmlL10nHandler")()
        Nms = _handler_class("NmsHandler")
        if ext in (".mxml", ".exml", ".xml") and Nms.can_handle(p):
            return Nms()
        if ext == ".json" and _handler_class("RpgMakerHandler").can_handle(p):   # RPG Maker MV/MZ
            return _handler_class("RpgMakerHandler")()
        Jp = _handler_class("JsonPatternHandler")
        if ext == ".json" and Jp.can_handle(p):
            return Jp()
        # أرشيف PSB (E-mote): يسبق .bin العام — يفحص وجود الزوج _info.psb.m + _body.bin
        Psb = _handler_class("PsbArchiveHandler")
        if Psb.can_handle(p):
            return Psb()
        # Unity بدون امتداد (level0, level1, sharedassets0, globalgamemanagers): كشف بالمحتوى
        if not ext and _handler_class("UnityBundleHandler").can_handle(p):
            return _handler_class("UnityBundleHandler")()
        # ثنائي عام: أي ثنائي بلا معالج نصي معروف → BinaryStrings
        if has_file and ext not in SPECS:
            try:
                with open(p, "rb") as fh:
                    head = fh.read(8192)
                if b"\x00" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff"):
                    from file_handlers.binary_strings_handler import sig_ok_for_binary as _sig
                    if _sig(head):
                        return _handler_class("BinaryStringsHandler")()
            except Exception:
                _swallowed()
    handler = handler_for_ext(ext)
    if handler is None:
        raise ValueError(
            f"صيغة غير مدعومة: {ext or '؟'} — "
            f"المدعوم: {', '.join(supported_extensions())}"
        )
    return handler


def __getattr__(name: str):
    """يسمح بـ `from file_handlers import TxtHandler` بلا استيراد مسبق لكل المعالجات."""
    if name in _CLASS_MODULES:
        return _handler_class(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_CLASS_MODULES))

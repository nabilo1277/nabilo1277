#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج حزم Unity: .bundle / .assets / .unity3d / .ab (عبر مكتبة UnityPy)

يفتح الحزمة ويستخرج النصوص القابلة للترجمة من:
  • TextAsset      → يُحلَّل محتواه بالمعالج المناسب (JSON / XML / CSV / TXT / Unity Loc Dump)
  • MonoBehaviour  → جداول Unity Localization (m_Localized) عبر الـ type tree
                     + وضع «كل النصوص» اختياري للأنظمة الأخرى (I2 Localization ...)

ملفات .ab (AssetBundle): بعض الألعاب تضيف بايتات زائدة قبل توقيع «UnityFS» لتمويه الملف
(مثلاً 17 بايت عشوائية). يكتشف المعالج موضع التوقيع تلقائياً، يفتح الحزمة من بعده،
ويعيد إلحاق نفس البايتات في بداية الملف عند الحفظ ليبقى متوافقاً مع اللعبة.
(ملف .ab بصيغة Android Backup ليس حزمة Unity ويُرفض برسالة واضحة.)

ملفات .cy (مثل langen-us.cy في DDLC Plus): حزمة UnityFS كاملة مشفّرة بـ XOR ببايت واحد
(لكل بايت في الملف). يكتشف المعالج المفتاح تلقائياً من توقيع «UnityFS» (مثلاً 0x28)، يفك الملف
في الذاكرة، ويعيد تشفيره بنفس المفتاح عند الحفظ ليبقى متوافقاً مع اللعبة. الملف الأصلي لا يُمس.

كتل الحوار {label, keys[], values[]} (RenPyParser / DDLC): تُلتقط نصوص values فقط
ويُترك label (اسم المشهد) والمفاتيح كما هي — تلقائياً دون «الوضع العام».

استبدال الخطوط: كائنات Font (TTF/OTF الديناميكية) تُعرض وتُستبدل ببيانات خط جديد (مثلاً خط
عربي) عبر set_font_replacement(). يُتحقَّق من توقيع الملف، وتُطبَّق عند الحفظ مع الترجمات.
(TMP_FontAsset / الخطوط المخبوزة كصور تحتاج إعادة توليد atlas ولا يغطيها هذا الاستبدال.)

باقي الكائنات (Texture2D, Mesh, ...) لا تُمس، وتظهر في اللوحة اليسارية كعدّاد فقط.

الحفظ: تُعاد قراءة الحزمة من القرص، تُطبَّق الترجمات على الكائنات المعنية فقط،
ثم تُكتب الحزمة بنفس نمط الضغط الأصلي (packer="original").
كل كائن غير معدّل يبقى بايتاً بايت كما هو.
"""

from utils.errors import swallowed as _swallowed

import os
import re
import shutil
import tempfile
from collections import Counter
from functools import lru_cache

from .base_handler import FileHandler

try:                                    # UnityPy اختيارية: لا تكسر بقية البرنامج
    import UnityPy
    _UNITYPY_ERR = None
except Exception as _exc:               # pragma: no cover
    _swallowed()
    UnityPy = None
    _UNITYPY_ERR = _exc

BUNDLE_EXTENSIONS = (".bundle", ".assets", ".unity3d", ".ab", ".cy", ".asset")
_PLAIN_BUNDLE_EXT = (".bundle", ".assets", ".unity3d", ".asset")   # امتدادات نثق بها دون فحص المحتوى
_CONTENT_CHECKED_EXT = (".ab", ".cy")                    # قد تكون Android Backup / مشفّرة / غير Unity
_SIGNATURES = (b"UnityFS\0", b"UnityWeb\0", b"UnityRaw\0")
_SCAN_LIMIT = 4096                       # أقصى بادئة زائدة نبحث عن التوقيع بعدها
_ANDROID_BACKUP_MAGIC = b"ANDROID BACKUP\n"


def find_bundle_offset(head: bytes) -> int:
    """موضع توقيع حزمة Unity داخل بداية الملف، أو -1 إن لم يوجد.

    0 → حزمة عادية. أكبر من 0 → ملف فيه بادئة زائدة (يحدث كثيراً في ملفات .ab).
    يتحقق من أن بعد التوقيع رقم إصدار منطقي (1..9) لتجنب مطابقات عرضية.
    """
    best = -1
    for sig in _SIGNATURES:
        start = 0
        while True:
            i = head.find(sig, start, _SCAN_LIMIT + len(sig))
            if i < 0:
                break
            j = i + len(sig)
            if len(head) >= j + 4:
                ver = int.from_bytes(head[j:j + 4], "big")
                if 1 <= ver <= 9 and (best < 0 or i < best):
                    best = i
                    break
            elif best < 0 or i < best:   # مقطوع: نقبل بحذر
                best = i
                break
            start = i + 1
    return best

@lru_cache(maxsize=256)
def _xor_table(key: int) -> bytes:
    return bytes(b ^ key for b in range(256))


def xor_bytes(data: bytes, key: int) -> bytes:
    """XOR لكل بايت بمفتاح واحد (0..255). متماثل: نفس الدالة تفك وتشفّر. سريع (translate)."""
    if not key:
        return bytes(data)
    return bytes(data).translate(_xor_table(key & 0xFF))


def detect_xor_key(head: bytes):
    """مفتاح XOR (بايت واحد) الذي يحوّل بداية الملف إلى توقيع Unity، أو None.

    يتحقق من التوقيع كاملاً (UnityFS\\0 ...) ثم من رقم إصدار الصيغة بعده (1..9)
    فلا تحدث مطابقة عرضية على ملفات عشوائية. المفتاح 0 (ملف غير مشفّر) يُرجع None.
    """
    for sig in _SIGNATURES:
        n = len(sig)
        if len(head) < n + 4:
            continue
        key = head[0] ^ sig[0]
        if key == 0 or any((head[i] ^ key) != sig[i] for i in range(n)):
            continue
        ver = int.from_bytes(xor_bytes(head[n:n + 4], key), "big")
        if 1 <= ver <= 9:
            return key
    return None


# مفاتيح نصية في MonoBehaviour لا تُترجم أبداً في الوضع العام
_SKIP_KEYS = {
    "m_Name", "m_PathName", "m_AssemblyName", "m_ClassName", "m_Namespace",
    "m_Key", "m_KeyName", "m_Guid", "m_GUID", "guid", "m_AssetGUID", "m_AssetGuid",
    "m_SubObjectName", "m_Address", "m_RuntimeKey", "m_TableCollectionName",
    "m_TableCollectionNameGuid", "m_Code", "m_LocaleId", "m_SortOrder", "m_CultureName",
    "Key", "key", "Term", "term", "Name", "name", "ID", "Id", "id",
}
_ID_LIKE = re.compile(r"^[A-Za-z0-9_.\-/\\:#@$]+$")
_HEX_ID = re.compile(r"^[0-9a-fA-F\-]{16,}$")


def _looks_like_text(s: str) -> bool:
    """ترجيحي: هل هذه سلسلة نص بشري وليست معرّفاً/مساراً/GUID؟"""
    s = s.strip()
    if len(s) < 2 or not any(ch.isalpha() for ch in s):
        return False
    if _HEX_ID.match(s):
        return False
    if " " not in s and _ID_LIKE.match(s) and any(c in s for c in "/\\._:#@") :
        return False
    if " " not in s and s.isupper() and "_" in s:
        return False
    return True


_FONT_MAGICS = {                         # توقيع ملف الخط → النوع
    b"\x00\x01\x00\x00": "TTF", b"true": "TTF", b"OTTO": "OTF", b"ttcf": "TTC",
}
_MAX_FONT_BYTES = 64 * 1024 * 1024


_FONT_EXT = {"TTF": ".ttf", "OTF": ".otf", "TTC": ".ttc"}
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_font_filename(name: str) -> str:
    """اسم ملف صالح على ويندوز من اسم الخط في Unity (بلا امتداد)."""
    n = _BAD_NAME_CHARS.sub("_", str(name or "")).strip(" .")
    if n.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?i)(COM|LPT)\d", n):
        n = "_" + n
    return n[:80] or "font"


def font_kind(data: bytes) -> str:
    """نوع الخط من توقيعه (TTF / OTF / TTC) أو "" إن لم يكن خطاً مدعوماً. WOFF مرفوض (Unity لا يقرؤه)."""
    return _FONT_MAGICS.get(bytes(data[:4]), "")


def unitypy_available() -> bool:
    return UnityPy is not None


class UnityBundleHandler(FileHandler):
    """معالج حزم Unity (.bundle / .assets / .asset / .unity3d)."""

    SUPPORTED_EXTENSIONS = list(BUNDLE_EXTENSIONS)
    TEXT_TYPES = ("TextAsset",)
    MONO_TYPES = ("MonoBehaviour",)

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"
        self.has_bom = False
        self.assets: list[dict] = []        # كائنات قابلة للترجمة (للوحة اليسارية)
        self.type_counts: Counter = Counter()  # كل أنواع الكائنات في الحزمة
        self.generic_mono = False
        self.packer = "original"
        self.unity_version = ""
        self.container_kind = ""
        self.prefix = b""                    # بايتات زائدة قبل توقيع الحزمة (ملفات .ab)
        self.xor_key = None                  # مفتاح XOR لملفات .cy المشفّرة (None = غير مشفّر)
        self.fonts: list[dict] = []          # كائنات Font و TMP_FontAsset في الحزمة
        self.font_replacements: dict = {}    # (file, path_id) → مسار ملف الخط البديل
        self._font_src = None                # الملف الذي تخصّه font_replacements
        self._tmp = None
        self._subs = {}                      # asset id → sub handler (TextAsset)

    # ── الكشف ────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        if ext in _PLAIN_BUNDLE_EXT:
            return True
        # .ab / .cy قد تكون Android Backup أو حزمة Unity (عادية أو مشفّرة XOR) → نفحص المحتوى
        try:
            with open(file_path, "rb") as f:
                head = f.read(_SCAN_LIMIT + 64)
        except Exception:
            _swallowed()
            return False
        return find_bundle_offset(head) >= 0 or detect_xor_key(head) is not None

    def _open_env(self):
        """يفتح الحزمة ويرجع env. يضبط self.prefix (بايتات ما قبل التوقيع) و self.xor_key."""
        self.xor_key = None
        with open(self.file_path, "rb") as f:
            head = f.read(_SCAN_LIMIT + 64)
        if head.startswith(_ANDROID_BACKUP_MAGIC):
            raise ValueError(
                "هذا ملف نسخة احتياطية لأندرويد (Android Backup .ab) وليس حزمة Unity. "
                "استخرج منه ملفات اللعبة أولاً (مثلاً بأداة android-backup-extractor)، "
                "ثم افتح ملفات .ab / .bundle الناتجة.")
        off = find_bundle_offset(head)
        if off < 0:
            key = detect_xor_key(head)
            if key is not None:                      # .cy: كل الملف XOR ببايت واحد
                with open(self.file_path, "rb") as f:
                    data = f.read()
                self.prefix = b""
                self.xor_key = key
                return UnityPy.load(xor_bytes(data, key))
            if os.path.splitext(self.file_path)[1].lower() in _CONTENT_CHECKED_EXT:
                raise ValueError(
                    "هذا الملف لا يحتوي توقيع Unity (UnityFS) في بدايته، ولا يبدو مشفّراً بـ XOR ببايت واحد — "
                    "قد يكون مشفّراً بطريقة أخرى (مفتاح أطول/AES) أو من نوع آخر.")
            self.prefix = b""
            return UnityPy.load(self.file_path)
        if off == 0:
            self.prefix = b""
            return UnityPy.load(self.file_path)
        with open(self.file_path, "rb") as f:
            data = f.read()
        self.prefix = data[:off]
        return UnityPy.load(data[off:])

    def __del__(self):
        self._cleanup()

    def _cleanup(self):
        tmp, self._tmp = getattr(self, "_tmp", None), None
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    # ── أدوات داخلية ─────────────────────────────────────────
    @staticmethod
    def _need_unitypy():
        if UnityPy is None:
            raise RuntimeError(
                "مكتبة UnityPy غير مثبّتة. ثبّتها بالأمر:  pip install UnityPy\n"
                f"({_UNITYPY_ERR})")

    @staticmethod
    def _obj_key(obj):
        af = getattr(obj, "assets_file", None)
        return (getattr(af, "name", "") or "", obj.path_id)

    @staticmethod
    def _peek_name(obj) -> str:
        try:
            n = obj.peek_name()
            if n:
                return str(n)
        except Exception:
            _swallowed()
        return ""

    def _new_asset(self, obj, kind, name):
        a = {
            "id": len(self.assets),
            "name": name or f"{obj.type.name}_{obj.path_id}",
            "type": obj.type.name,
            "path_id": obj.path_id,
            "file": self._obj_key(obj)[0],
            "kind": kind,                 # text | mono
            "fmt": "",
            "count": 0,
            "status": "",
        }
        self.assets.append(a)
        return a

    # ── TextAsset ────────────────────────────────────────────
    def _sub_handler_for(self, a, raw: bytes):
        """يجرّب المعالجات المناسبة لمحتوى الـ TextAsset ويرجع (handler, entries)."""
        from .json_handler import JsonHandler
        from .json_pattern_handler import JsonPatternHandler
        from .xml_handler import XmlHandler
        from .xml_l10n_handler import XmlL10nHandler
        from .csv_handler import CsvHandler
        from .txt_handler import TxtHandler
        from .unity_loctable_handler import UnityLocTableHandler

        head = raw[:4096].decode("utf-8", errors="ignore").lstrip("﻿ \t\r\n")
        lname = a["name"].lower()
        cands = []                           # (label, ext, factory, pre-check)
        if head[:1] in ("{", "["):
            # قوائم {Key, Value}: نلتقط حقل القيمة فقط (لا Key/Version/Title)
            cands.append(("JSON Key/Value", ".json", JsonPatternHandler, JsonPatternHandler.can_handle))
            cands.append(("JSON", ".json", JsonHandler, None))
        elif head[:1] == "<":
            cands.append(("XML", ".xml", XmlL10nHandler, XmlL10nHandler.can_handle))
            cands.append(("XML", ".xml", XmlHandler, None))
        elif lname.endswith((".csv", ".tsv")):
            cands.append(("CSV", ".csv", CsvHandler, None))
        else:
            cands.append(("Unity Loc Dump", ".txt", UnityLocTableHandler, UnityLocTableHandler.can_handle))
        cands.append(("TXT", ".txt", TxtHandler, None))

        if self._tmp is None:
            self._tmp = tempfile.mkdtemp(prefix="unity_ta_")
        safe = re.sub(r"[^\w.\-]+", "_", a["name"])[:60] or "asset"
        for label, ext, factory, pre in cands:
            path = os.path.join(self._tmp, f"{a['id']}_{safe}{ext}")
            with open(path, "wb") as f:
                f.write(raw)
            try:
                if pre is not None and not pre(path):
                    continue
                h = factory()
                ents = h.load(path)
            except Exception:
                _swallowed()
                continue
            if ents:
                return label, h, ents
        return "", None, []

    def _scan_text(self, obj):
        name = self._peek_name(obj)
        a = self._new_asset(obj, "text", name)
        try:
            tree = obj.read_typetree()
            script = tree.get("m_Script", "")
            raw = script.encode("utf-8", "surrogateescape") if isinstance(script, str) else bytes(script)
        except Exception as exc:
            _swallowed()
            a["status"] = f"تعذّرت القراءة: {exc}"[:80]
            return
        if not raw.strip():
            a["status"] = "فارغ"
            return
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            a["status"] = "ثنائي (ليس نصاً)"
            return
        label, h, ents = self._sub_handler_for(a, raw)
        if not ents:
            a["status"] = "لا نصوص قابلة للترجمة"
            return
        a["fmt"] = label
        a["count"] = len(ents)
        self._subs[a["id"]] = h
        for i, e in enumerate(ents):
            e["asset"] = a["id"]
            e["unity_kind"] = "text"
            e.setdefault("path", str(i))
            self.entries.append(e)

    # ── MonoBehaviour ────────────────────────────────────────
    @staticmethod
    def _dialogue_block(node):
        """(label, values) إن كانت العقدة كتلة حوار {label: str, keys: [..], values: [str..]}.

        بنية RenPyParser.VGPrompter (DDLC Plus): label = اسم المشهد (يستعمله السكربت فلا يُترجم)،
        keys = معرّفات الأسطر (hash)، values = نصوص الحوار. نشترط تساوي طول keys و values
        حتى لا نلتقط قوائم عادية تصادف أن فيها حقلاً اسمه label.
        """
        if not isinstance(node, dict):
            return None
        label, values, keys = node.get("label"), node.get("values"), node.get("keys")
        if not isinstance(label, str) or not isinstance(values, list) or not values:
            return None
        if not isinstance(keys, list) or len(keys) != len(values):
            return None
        if not all(isinstance(v, str) for v in values):
            return None
        return label, values

    @staticmethod
    def _walk_strings(node, generic, path=(), parent=None, out=None):
        """يجمع (path, value, label_hint). m_Localized وكتل الحوار دائماً؛ الباقي في الوضع العام."""
        if out is None:
            out = []
        if isinstance(node, dict):
            blk = UnityBundleHandler._dialogue_block(node)
            if blk is not None:                   # label/keys لا تُمس: فقط نصوص values
                label, values = blk
                for i, v in enumerate(values):
                    if v.strip():
                        out.append((path + ("values", i), v, f"{label}:{i}"))
                return out
            for k, v in node.items():
                UnityBundleHandler._walk_strings(v, generic, path + (k,), node, out)
        elif isinstance(node, (list, tuple)):
            for i, v in enumerate(node):
                UnityBundleHandler._walk_strings(v, generic, path + (i,), parent, out)
        elif isinstance(node, str) and path:
            k = path[-1]
            key = k if isinstance(k, str) else next((p for p in reversed(path) if isinstance(p, str)), "")
            if key == "m_Localized":
                if node.strip():
                    out.append((path, node, parent.get("m_Id") if isinstance(parent, dict) else None))
            elif generic and key not in _SKIP_KEYS and _looks_like_text(node):
                out.append((path, node, parent.get("m_Id") if isinstance(parent, dict) else None))
        return out

    def _scan_mono(self, obj, generic, existing_paths=None):
        """يرجع عدد الإدخالات المضافة. existing_paths لتجنب التكرار عند الوضع العام."""
        try:
            tree = obj.read_typetree()
        except Exception:
            _swallowed()
            self.type_counts["MonoBehaviour (بلا type tree)"] += 1
            return 0
        if not isinstance(tree, dict):
            return 0
        if "m_GlyphTable" in tree or "m_glyphInfoList" in tree:
            self._scan_tmp_font(obj, tree)
        found = self._walk_strings(tree, generic)
        if not found:
            return 0
        key = self._obj_key(obj)
        a = next((x for x in self.assets if x["kind"] == "mono"
                  and (x["file"], x["path_id"]) == key), None)
        if a is None:
            a = self._new_asset(obj, "mono", str(tree.get("m_Name", "") or ""))
            if any(p[-1] == "m_Localized" for p, _, _ in found):
                a["fmt"] = "Localization"
            elif any(len(p) >= 2 and p[-2] == "values" for p, _, _ in found):
                a["fmt"] = "Dialogue"             # كتل {label, keys, values} (DDLC / RenPyParser)
            else:
                a["fmt"] = "MonoBehaviour"
        added = 0
        for path, text, id_ in found:
            sig = (a["id"], path)
            if existing_paths is not None and sig in existing_paths:
                continue
            if existing_paths is not None:
                existing_paths.add(sig)
            label = str(id_) if id_ is not None else "/".join(str(p) for p in path)
            self.entries.append({
                "key": f'{a["name"]}/{label}',
                "value": text,
                "path": f'{a["id"]}:' + "/".join(str(p) for p in path),
                "type": "unity_mono",
                "asset": a["id"],
                "unity_kind": "mono",
                "tree_path": list(path),
            })
            added += 1
        a["count"] += added
        return added

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        self._need_unitypy()
        self.file_path = file_path
        self.original_bytes = b""            # لا نُبقي الحزمة كاملة في الذاكرة
        self.original_content = ""
        self.entries, self.assets, self._subs = [], [], {}
        self.type_counts = Counter()
        self.fonts = []
        if self._font_src != file_path:      # ملف مختلف: لا ننقل اختيارات الخطوط (إعادة تحميل نفس الملف تحفظها)
            self.font_replacements = {}
            self._font_src = file_path
        self._cleanup()

        try:
            env = self._open_env()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"تعذّر فتح حزمة Unity: {exc}") from exc
        f = env.file
        self.container_kind = type(f).__name__
        self.unity_version = str(getattr(f, "version_engine", "") or
                                 getattr(f, "unity_version", "") or "")

        objects = list(env.objects)
        if not objects:
            raise ValueError(
                "لم يُعثر على أي كائنات في الملف — قد يكون تالفاً أو مشفّراً "
                "(حزم الألعاب المشفّرة تحتاج مفتاح فك التشفير) أو ليس ملف Unity.")
        seen_paths = set()
        for obj in objects:
            tname = obj.type.name
            self.type_counts[tname] += 1
            try:
                if tname in self.TEXT_TYPES:
                    self._scan_text(obj)
                elif tname in self.MONO_TYPES:
                    self._scan_mono(obj, self.generic_mono, seen_paths)
                elif tname == "Font":
                    self._scan_font(obj)
            except Exception:                # كائن تالف لا يوقف الباقي
                _swallowed()
                self.type_counts[f"{tname} (خطأ قراءة)"] += 1
        return self.entries

    # ── الخطوط ───────────────────────────────────────────────
    @staticmethod
    def _font_bytes(tree) -> bytes:
        d = tree.get("m_FontData") if isinstance(tree, dict) else None
        if d is None:
            return b""
        if isinstance(d, str):               # بعض الإصدارات تُرجع surrogateescape
            return d.encode("utf-8", "surrogateescape")
        return bytes(d)

    def _scan_font(self, obj):
        tree = obj.read_typetree()
        data = self._font_bytes(tree)
        key = self._obj_key(obj)
        tex_ref = tree.get("m_Texture") if isinstance(tree, dict) else None
        tex_pid = tex_ref.get("m_PathID", 0) if isinstance(tex_ref, dict) else 0
        self.fonts.append({
            "id": len(self.fonts),
            "name": str(tree.get("m_Name", "") or self._peek_name(obj) or f"Font_{obj.path_id}"),
            "key": key,                       # (file, path_id)
            "path_id": obj.path_id,
            "size": len(data),
            "kind": font_kind(data) or ("مضمَّن في النظام" if not data else "غير معروف"),
            "baked": bool(tree.get("m_CharacterRects")),   # خط مخبوز كصورة: لا ينفع فيه تبديل TTF وحده
            "is_tmp": False,
            "atlas_path_id": tex_pid,
        })

    def _scan_tmp_font(self, obj, tree: dict):
        """يسجّل كائن TextMeshPro (TMP_FontAsset) ضمن قائمة خطوط الحزمة."""
        key = self._obj_key(obj)
        if any(f["key"] == key for f in self.fonts):
            return
        atlas_pid = 0
        atlas_texs = tree.get("m_AtlasTextures")
        if isinstance(atlas_texs, list) and atlas_texs and isinstance(atlas_texs[0], dict):
            atlas_pid = atlas_texs[0].get("m_PathID", 0)
        elif isinstance(tree.get("atlas"), dict):
            atlas_pid = tree["atlas"].get("m_PathID", 0)
        glyphs = tree.get("m_GlyphTable") or tree.get("m_glyphInfoList") or []
        self.fonts.append({
            "id": len(self.fonts),
            "name": str(tree.get("m_Name", "") or self._peek_name(obj) or f"TMP_Font_{obj.path_id}"),
            "key": key,
            "path_id": obj.path_id,
            "size": len(glyphs) * 64,
            "kind": "TMP_FontAsset",
            "baked": True,
            "is_tmp": True,
            "atlas_path_id": atlas_pid,
            "glyph_count": len(glyphs),
        })

    def set_font_replacement(self, font_id: int, font_path: str) -> str:
        """يخصّص ملف خط (TTF/OTF/TTC) بديلاً لكائن Font. يرجع نوع الخط. يرفع ValueError عند خطأ."""
        if not (0 <= font_id < len(self.fonts)):
            raise ValueError("رقم الخط غير موجود في هذه الحزمة.")
        size = os.path.getsize(font_path)
        if size <= 0 or size > _MAX_FONT_BYTES:
            raise ValueError("حجم ملف الخط غير معقول (فارغ أو أكبر من 64 ميغابايت).")
        with open(font_path, "rb") as fh:
            kind = font_kind(fh.read(4))
        if not kind:
            raise ValueError("الملف ليس خط TTF/OTF/TTC صالحاً (WOFF/WOFF2 غير مدعومة في Unity).")
        self.font_replacements[self.fonts[font_id]["key"]] = font_path
        return kind

    def clear_font_replacement(self, font_id: int):
        if 0 <= font_id < len(self.fonts):
            k = self.fonts[font_id]["key"]
            self.font_replacements.pop(k, None)

    def font_replacement_for(self, font_id: int) -> str:
        if 0 <= font_id < len(self.fonts):
            k = self.fonts[font_id]["key"]
            return self.font_replacements.get(k, "")
        return ""

    def extract_fonts(self, font_ids, out_dir: str):
        """يستخرج بيانات الخطوط **الأصلية** من الحزمة إلى ملفات TTF/OTF/TTC (لا البدائل المختارة).

        يرجع (saved, skipped): saved = [(اسم الخط، المسار)]، skipped = [(اسم الخط، السبب)].
        • الامتداد من توقيع البيانات لا من الاسم. • ‎.cy‎ المشفّر يُفك في الذاكرة كالعادة.
        • خطان بنفس الاسم لا يكتب أحدهما فوق الآخر؛ وإعادة الاستخراج لنفس المجلد لا تُكرّر الملفات.
        """
        self._need_unitypy()
        ids = [i for i in font_ids if 0 <= i < len(self.fonts)]
        if not ids:
            return [], []
        os.makedirs(out_dir, exist_ok=True)
        env = self._open_env()
        objs = {self._obj_key(o): o for o in env.objects if o.type.name == "Font"}
        saved, skipped, used = [], [], set()
        for i in ids:
            f = self.fonts[i]
            obj = objs.get(f["key"])
            if obj is None:
                skipped.append((f["name"], "لم يُعثر عليه في الحزمة"))
                continue
            try:
                data = self._font_bytes(obj.read_typetree())
            except Exception as exc:                     # كائن تالف لا يوقف الباقي
                _swallowed()
                skipped.append((f["name"], f"تعذّرت قراءته: {exc}"))
                continue
            if not data:
                skipped.append((f["name"], "خط من النظام — لا بيانات خط داخل الحزمة"))
                continue
            kind = font_kind(data)
            ext = _FONT_EXT.get(kind, ".bin")
            base = safe_font_filename(f["name"])
            path, n = os.path.join(out_dir, base + ext), 1
            while True:
                if path.lower() not in used:
                    if not os.path.exists(path):
                        break
                    with open(path, "rb") as fh:          # نفس الملف من استخراج سابق ⇒ يُعاد استعماله
                        if fh.read() == data:
                            break
                n += 1
                path = os.path.join(out_dir, f"{base}_{n}{ext}")
            used.add(path.lower())
            with open(path, "wb") as fh:
                fh.write(data)
            saved.append((f["name"], path))
            if not kind:
                skipped.append((f["name"], "نوع غير معروف — حُفظ ‎.bin‎ كما هو"))
        return saved, skipped

    def _apply_fonts(self, objs):
        """يكتب بيانات الخطوط البديلة. يرجع (عدد المستبدل, تحذيرات)."""
        n, warns = 0, []
        for f in self.fonts:
            path = self.font_replacements.get(f["key"])
            if not path:
                continue
            obj = objs.get(f["key"])
            if obj is None:
                warns.append(f'لم يُعثر على الخط «{f["name"]}» في الحزمة')
                continue
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                warns.append(f'تعذّرت قراءة ملف الخط «{path}»: {exc}')
                continue
            if not font_kind(data):
                warns.append(f'«{os.path.basename(path)}» ليس خطاً صالحاً')
                continue
            tree = obj.read_typetree()
            cur = tree.get("m_FontData")
            tree["m_FontData"] = list(data) if isinstance(cur, list) else bytes(data)
            obj.save_typetree(tree)
            n += 1
            if f.get("baked"):
                warns.append(f'«{f["name"]}» خط مخبوز كصورة (Font Texture): قد لا يظهر الخط الجديد')
        return n, warns

    def scan_generic(self) -> list:
        """يضيف كل نصوص MonoBehaviour (ما عدا المعرّفات) دون فقد الترجمات الحالية."""
        self._need_unitypy()
        self.generic_mono = True
        env = self._open_env()
        existing = {(e["asset"], tuple(e["tree_path"])) for e in self.entries
                    if e.get("unity_kind") == "mono"}
        for obj in env.objects:
            if obj.type.name in self.MONO_TYPES:
                try:
                    self._scan_mono(obj, True, existing)
                except Exception:
                    _swallowed()
        return self.entries

    # ── الحفظ ────────────────────────────────────────────────
    @staticmethod
    def _set_path(tree, path, old, new) -> bool:
        node = tree
        for p in path[:-1]:
            try:
                node = node[p]
            except (KeyError, IndexError, TypeError):
                return False
        try:
            if node[path[-1]] != old:
                return False                  # الحزمة تغيّرت منذ التحميل
            node[path[-1]] = new
            return True
        except (KeyError, IndexError, TypeError):
            return False

    def _apply(self, env, entries):
        """يطبّق الترجمات على كائنات env. يرجع (عدد المعدّل, تحذيرات)."""
        from utils.safe_save import SafeSaveManager
        by_asset = {}
        for e in entries or []:
            tr = e.get("translated", "")
            if tr and tr != e.get("value", "") and e.get("asset") is not None:
                by_asset.setdefault(e["asset"], []).append(e)
        if not by_asset and not self.font_replacements:
            return 0, []
        objs = {self._obj_key(o): o for o in env.objects}
        changed, warns = 0, []
        if self.font_replacements:
            nf, fw = self._apply_fonts(objs)
            changed += nf
            warns += fw

        for aid, ents in by_asset.items():
            a = self.assets[aid]
            obj = objs.get((a["file"], a["path_id"]))
            if obj is None:
                warns.append(f'لم يُعثر على الكائن «{a["name"]}» في الحزمة')
                continue
            if a["kind"] == "text":
                sub = self._subs[aid]
                sub_entries = [x for x in self.entries if x.get("asset") == aid]
                SafeSaveManager.validate_line_structure(sub, sub_entries)
                enc = getattr(sub, "encoding", None) or "utf-8"
                try:                           # عربية؟ فاحتاج UTF-8
                    for x in sub_entries:
                        (x.get("translated") or "").encode(enc, errors="strict")
                except (UnicodeEncodeError, LookupError):
                    enc = "utf-8"
                out = os.path.join(self._tmp or tempfile.gettempdir(), f"out_{aid}.tmp")
                sub.save(out, sub_entries, encoding=enc)
                with open(out, "rb") as fh:
                    data = fh.read()
                os.remove(out)
                tree = obj.read_typetree()
                tree["m_Script"] = data.decode("utf-8", "surrogateescape")
                obj.save_typetree(tree)
                changed += len(ents)
            else:
                tree = obj.read_typetree()
                ok = 0
                for e in ents:
                    if self._set_path(tree, e["tree_path"], e["value"], e["translated"]):
                        ok += 1
                    else:
                        warns.append(f'تعذّر تطبيق «{e["key"]}»')
                if ok:
                    obj.save_typetree(tree)
                changed += ok
        return changed, warns

    def build_bytes(self, entries) -> bytes:
        self._need_unitypy()
        env = self._open_env()
        changed, warns = self._apply(env, entries)
        if warns:
            print("⚠️ UnityBundle:", "; ".join(warns[:5]))
        f = env.file
        if changed == 0:                       # لا تعديل → الملف الأصلي حرفياً
            with open(self.file_path, "rb") as fh:
                return fh.read()
        out = self.prefix + f.save(packer=self.packer)
        if self.xor_key:                       # .cy: أعد التشفير بنفس المفتاح الأصلي
            out = xor_bytes(out, self.xor_key)
        return out

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        data = self.build_bytes(entries)
        with open(file_path, "wb") as fh:
            fh.write(data)
        return True

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        return {
            "format":        f"Unity Bundle ({self.container_kind or 'UnityPy'})"
                             + (f" {self.unity_version}" if self.unity_version else "")
                             + (f" — XOR 0x{self.xor_key:02X}" if self.xor_key else ""),
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "assets":        len(self.assets),
            "prefix_bytes":  len(self.prefix),
            "xor_key":       self.xor_key,
            "fonts":         len(self.fonts),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return list(BUNDLE_EXTENSIONS)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
utils/unity_explorer.py
=======================
«مستكشف Unity» — منطق بلا Qt: فتح حزم AssetBundle (`.bundle` / `.unity3d` / `.assets` / `.ab`،
بما فيها `.cy` المشفّرة بـ XOR)، فهرسة كائناتها، استخراجها إلى القرص، استبدال محتوى
TextAsset من ملف، وحفظ «نسخة معدّلة» منها.

حدّ الأمان: لا يبني حزمة من الصفر (UnityPy لا يدعم ذلك) — الحفظ = إعادة كتابة الحزمة
المفتوحة بعد تعديل كائنات فيها، بنفس آلية `save_typetree` + `env.file.save(packer='original')`
المستخدمة في ترجمة TextAsset في البرنامج.
"""

from __future__ import annotations

import io
import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from file_handlers.unity_bundle_handler import (
    _ANDROID_BACKUP_MAGIC, _CONTENT_CHECKED_EXT, _SCAN_LIMIT,
    detect_xor_key, find_bundle_offset, xor_bytes,
)
from utils.pak_explorer import extract_text_sample, sanitize_entry_path

TEXT_PREVIEW_LIMIT = 256 * 1024


class BundleError(ValueError):
    """خطأ مفهوم عند فتح/قراءة/حفظ حزمة Unity."""


@dataclass
class UnityObjectRow:
    path_id: int
    name: str
    type: str
    size: int
    container: str


@dataclass
class BundleSession:
    env: object
    path: str
    prefix: bytes = b""
    xor_key: Optional[int] = None
    objects_by_id: Dict[int, object] = field(default_factory=dict)
    dirty: set = field(default_factory=set)


def _make_session(path: str, prefix: bytes, xor_key: Optional[int], source) -> BundleSession:
    try:
        import UnityPy
        env = UnityPy.load(source)
    except Exception as exc:
        raise BundleError(f"تعذّرت قراءة الحزمة: {exc}") from exc
    session = BundleSession(env=env, path=path, prefix=prefix, xor_key=xor_key)
    try:
        for obj in env.objects:
            try:
                session.objects_by_id[int(obj.path_id)] = obj
            except Exception:
                continue
    except Exception as exc:
        raise BundleError(f"تعذّر سرد محتويات الحزمة: {exc}") from exc
    return session


def open_bundle(path: str) -> BundleSession:
    """يفتح حزمة Unity أياً كان نوعها المعروف. يرمي BundleError برسالة مفهومة عند الفشل."""
    with open(path, "rb") as fh:
        head = fh.read(_SCAN_LIMIT + 64)
    if head.startswith(_ANDROID_BACKUP_MAGIC):
        raise BundleError(
            "هذا ملف نسخة احتياطية لأندرويد (Android Backup .ab) وليس حزمة Unity. "
            "استخرج منه ملفات اللعبة أولاً (مثلاً بأداة android-backup-extractor) "
            "ثم افتح ملفات .ab / .bundle الناتجة.")
    off = find_bundle_offset(head)
    if off < 0:
        key = detect_xor_key(head)
        if key is not None:                       # .cy: الملف كله XOR ببايت واحد
            with open(path, "rb") as fh:
                data = fh.read()
            return _make_session(path, b"", key, xor_bytes(data, key))
        if os.path.splitext(path)[1].lower() in _CONTENT_CHECKED_EXT:
            raise BundleError(
                "هذا الملف لا يحتوي توقيع Unity (UnityFS) في بدايته، ولا يبدو مشفّراً بـ XOR "
                "ببايت واحد — قد يكون مشفّراً بطريقة أخرى أو من نوع آخر.")
        return _make_session(path, b"", None, path)
    if off == 0:
        return _make_session(path, b"", None, path)
    with open(path, "rb") as fh:
        data = fh.read()
    return _make_session(path, data[:off], None, data[off:])


def list_objects(session: BundleSession) -> List[UnityObjectRow]:
    cont: Dict[int, str] = {}
    try:
        for cpath, robj in (getattr(session.env, "container", {}) or {}).items():
            try:
                cont[int(robj.path_id)] = str(cpath)
            except Exception:
                continue
    except Exception:
        cont = {}
    rows = []
    for pid, obj in session.objects_by_id.items():
        try:
            name = str(obj.peek_name() or "")
        except Exception:
            name = ""
        rows.append(UnityObjectRow(
            path_id=pid,
            name=name,
            type=str(getattr(getattr(obj, "type", None), "name", "?")),
            size=int(getattr(obj, "byte_size", 0) or 0),
            container=cont.get(pid, ""),
        ))
    rows.sort(key=lambda r: (r.container.lower(), r.name.lower(), r.path_id))
    return rows


def summarize(rows: List[UnityObjectRow]) -> Counter:
    return Counter(r.type for r in rows)


# ── الاستخراج ─────────────────────────────────────────────────
def _safe_label(row: UnityObjectRow) -> str:
    """اسم ملف آمن نسبي داخل الوجهة. يُبقي الشجرة الفرعية (مثل مستكشف Pak) ويمنع المسارات المؤذية."""
    cand = row.container or row.name or f"{row.type}_{row.path_id}"
    rel = sanitize_entry_path(cand)
    if rel:
        # مسار حاوية ينتهي بمجلد؟ أرفق سطراً افتراضياً بالتسليح بالمعامل
        if rel.endswith("/"):
            rel = rel + f"{row.type}_{row.path_id}"
        return rel
    flat = os.path.basename(cand.replace("\\", "/").rstrip("/")) or f"{row.type}_{row.path_id}"
    rel = sanitize_entry_path(flat)
    return rel or f"{row.type}_{row.path_id}"


def _original_text_ext(row: UnityObjectRow) -> str:
    """الامتداد الأصلي لملف TextAsset من مسار الحاوية/الاسم، أو .txt عند غيابه.

    يحفظ الصيغة التي تعرفها اللعبة (.json/.xml/.csv…) بدل فرض .txt.
    يقيّد الشكل (2–15 حرفاً أبجدياً رقمياً) حتى لا يتسرّب شيء شاذ لاسم الملف.
    """
    for cand in (row.container, row.name):
        if not cand:
            continue
        base = cand.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        ext = os.path.splitext(base)[1].lower()
        if 2 <= len(ext) <= 16 and ext[1:].isalnum():
            return ext
    return ".txt"


def _pending(obj) -> Optional[bytes]:
    """بايتات الكائن بعد تعديله في هذه الجلسة (UnityPy يُبقي القراءة على الأصل حتى الحفظ)."""
    d = getattr(obj, "data", None)
    return bytes(d) if d else None


def _raw_bytes(obj) -> bytes:
    d = _pending(obj)
    return d if d is not None else bytes(obj.get_raw_data())


def _cur_tree(obj):
    """حقول الكائن **الحالية**: من التعديل المعلَّق إن وُجد، وإلا من الملف.

    بدون هذا كانت القراءة بعد أي تعديل تُرجع القيم القديمة، فيضيع التعديل الأول
    عند تعديل الكائن نفسه مرة ثانية، و«تصدير» بعد «استبدال» يكتب الأصل.
    """
    data = _pending(obj)
    if data is None:
        return obj.read_typetree()
    from UnityPy.helpers import TypeTreeHelper
    from UnityPy.streams import EndianBinaryReader
    node = obj._get_typetree_node(None)
    reader = EndianBinaryReader(data, endian=obj.reader.endian)
    return TypeTreeHelper.read_typetree(node, reader, as_dict=True,
                                        assetsfile=obj.assets_file, byte_size=len(data))


def _text_asset_bytes(obj) -> bytes:
    tree = _cur_tree(obj)
    val = (tree or {}).get("m_Script", "") if isinstance(tree, dict) else ""
    return val if isinstance(val, bytes) else str(val).encode("utf-8")


def _texture_png_bytes(obj) -> Optional[bytes]:
    try:
        img = getattr(obj.read(), "image", None)
        if img is None:
            return None
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        return None


def extract_objects(session: BundleSession, rows: List[UnityObjectRow], dest_dir: str) -> Tuple[List[str], List[Tuple[str, str]]]:
    """يستخرج الكائنات المحددة. TextAsset يُكتب بالصيغة نفسها من الحاوية (.json…) و.txt عند غيابها.
    يرجع (الملفات المحفوظة, [(الاسم, السبب) للمتخطّاة])."""
    saved: List[str] = []
    skipped: List[Tuple[str, str]] = []
    root = os.path.abspath(dest_dir)
    os.makedirs(root, exist_ok=True)
    used = set()
    for row in rows:
        if row.type == "AssetBundle":
            skipped.append((row.name or str(row.path_id), "كائن فهرس الحزمة نفسها — لا محتوى قابل للاستخراج"))
            continue
        obj = session.objects_by_id.get(row.path_id)
        if obj is None:
            skipped.append((row.name or str(row.path_id), "لم يُعثر على الكائن في الحزمة"))
            continue
        label = _safe_label(row)
        stem, _ = os.path.splitext(label)
        try:
            if row.type == "TextAsset":
                data, ext = _text_asset_bytes(obj), _original_text_ext(row)
            elif row.type == "Texture2D":
                if _pending(obj) is not None:
                    skipped.append((label, "صورة عُدّلت في هذه الجلسة — احفظ نسخة معدّلة وافتحها لاستخراجها"))
                    continue
                data, ext = _texture_png_bytes(obj), ".png"
                if data is None:
                    data, ext = _raw_bytes(obj), ".bin"
            elif row.type == "Font":
                fdata, kind = font_bytes(session, row.path_id)
                if fdata and kind:
                    data, ext = fdata, "." + kind.lower()
                else:                      # خط مخبوز كصورة: لا ملف خط داخله
                    data, ext = _raw_bytes(obj), ".bin"
            else:
                data, ext = _raw_bytes(obj), ".bin"
        except Exception as exc:
            skipped.append((label, f"تعذّرت القراءة: {exc}"))
            continue
        dest = os.path.join(root, stem + ext)
        dest_abs = os.path.abspath(dest)
        if not dest_abs.startswith(root + os.sep) and dest_abs != root:
            skipped.append((label, "مسار يتجاوز مجلد الوجهة"))
            continue
        if dest_abs.lower() in used:
            i = 2
            while f"{stem}_{i}{ext}".lower() in used:
                i += 1
            dest_abs = os.path.join(os.path.dirname(dest_abs), f"{stem}_{i}{ext}")
        try:
            os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
            tmp = dest_abs + ".part"
            with open(tmp, "wb") as out:
                out.write(data)
            os.replace(tmp, dest_abs)
        except OSError as exc:
            skipped.append((label, f"تعذّرت الكتابة: {exc}"))
            continue
        used.add(dest_abs.lower())
        saved.append(dest_abs)
    return saved, skipped


# ── نصوص TextAsset: قراءة/استبدال/حفظ نسخة معدّلة ──────────────
def _ensure_text_asset(session: BundleSession, path_id: int):
    obj = session.objects_by_id.get(path_id)
    if obj is None:
        raise BundleError("لم يُعثر على الكائن في الحزمة.")
    t = str(getattr(getattr(obj, "type", None), "name", ""))
    if t != "TextAsset":
        raise BundleError(f"هذا الكائن من نوع «{t}» وليس TextAsset — الاستبدال متاح للنصوص فقط.")
    return obj


def read_text_asset_text(session: BundleSession, path_id: int) -> str:
    obj = _ensure_text_asset(session, path_id)
    tree = _cur_tree(obj)
    return str((tree or {}).get("m_Script", "")) if isinstance(tree, dict) else ""


def replace_text_asset(session: BundleSession, path_id: int, text: str) -> None:
    obj = _ensure_text_asset(session, path_id)
    tree = _cur_tree(obj)
    if not isinstance(tree, dict) or "m_Script" not in tree:
        raise BundleError("بنية TextAsset غير متوقعة (لا يوجد m_Script) — لا يمكن استبداله بأمان.")
    tree["m_Script"] = text
    obj.save_typetree(tree)
    session.dirty.add(path_id)


def save_bundle(session: BundleSession, dest_path: str) -> int:
    """يعيد كتابة الحزمة إلى dest_path (لا يلمس الأصل). يرجع حجم الملف الناتج."""
    f = getattr(session.env, "file", None)
    if f is None:
        raise BundleError("هذه حزمة منقسمة/متعددة الملفات — لا يمكن إعادة حفظها من هنا.")
    try:
        raw = f.save(packer="original")
    except Exception as exc:
        raise BundleError(f"تعذّر حفظ الحزمة: {exc}") from exc
    out = session.prefix + raw
    if session.xor_key is not None:
        out = xor_bytes(out, session.xor_key)
    tmp = dest_path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(out)
    os.replace(tmp, dest_path)
    session.dirty.clear()
    return len(out)


def object_preview_text(session: BundleSession, path_id: int, limit: int = TEXT_PREVIEW_LIMIT):
    """معاينة نصية تقريبية (أو None) لأي كائن — بلا افتراض البنية."""
    obj = session.objects_by_id.get(path_id)
    if obj is None:
        return None
    try:
        raw = _raw_bytes(obj)
    except Exception:
        return None
    return extract_text_sample(raw, limit)


# ── استيراد مجلد مترجم (حلقة الترجمة الكاملة) ──────────────────
_TEXT_LIKE_EXTS = {
    ".txt", ".json", ".xml", ".csv", ".tsv", ".yaml", ".yml", ".ini", ".md",
    ".po", ".pot", ".strings", ".resx", ".xliff", ".html", ".htm", ".js",
    ".css", ".lua", ".toml", ".cfg", ".properties", ".lang", ".vdf", ".sjson",
}


@dataclass
class ImportReport:
    applied: List[str]                    # المسارات النسبية المستبدلة فعلياً
    failed: List[Tuple[str, str]]         # (المسار النسبي, السبب)
    unmatched: List[str]                  # ملفات نصية في المجلد بلا TextAsset مقابل
    untouched: List[str]                  # نصوص في الحزمة لم تجد ملفاً في المجلد


def _text_row_relpath(row: UnityObjectRow) -> Optional[str]:
    rel = sanitize_entry_path(row.container or row.name or "")
    return rel or None


def apply_translated_folder(session: BundleSession, folder: str) -> ImportReport:
    """يطبّق الشجرة المترجمة: كل TextAsset يجد ملفاً مطابقاً لمساره داخل folder يُستبدل نصه.

    لا يكتب شيئاً على القرص — التعديل في ذاكرة الجلسة فقط حتى «احفظ نسخة معدّلة».
    المطابقة: نفس مسار الاستخراج (الحاوية ← stem + الامتداد الأصلي، مع رجوع .txt).
    """
    root = os.path.abspath(folder)
    if not os.path.isdir(root):
        raise BundleError(f"المجلد غير موجود أو ليس مجلداً: {folder}")

    def _target(text_row: UnityObjectRow):
        rel = _text_row_relpath(text_row)
        if not rel:
            return None, None
        stem, _ = os.path.splitext(rel)
        ext = _original_text_ext(text_row)
        candidates = [(stem + ext, ext)]
        if ext != ".txt":
            candidates.append((stem + ".txt", ".txt"))
        for suffix, _e in candidates:
            full = os.path.join(root, *suffix.split("/"))
            if os.path.isfile(full):
                return full, suffix
        return None, stem + ext

    report = ImportReport([], [], [], [])
    text_rows = [r for r in list_objects(session) if r.type == "TextAsset"]
    expected = set()
    for row in text_rows:
        rel = _text_row_relpath(row)
        if not rel:
            continue
        stem, _ = os.path.splitext(rel)
        ext = _original_text_ext(row)
        expected.add((stem + ext).lower())
        if ext != ".txt":
            expected.add((stem + ".txt").lower())

    applied_targets: set = set()
    for row in text_rows:
        target, rel_posix = _target(row)
        if not rel_posix:
            report.failed.append((str(row.path_id), "لا مسار حاوية — لا يمكن مطابقته"))
            continue
        if target is None:
            report.untouched.append(rel_posix)
            continue
        rel_key = os.path.relpath(target, root).replace(os.sep, "/")
        try:
            with open(target, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            report.failed.append((rel_key, f"تعذّرت القراءة: {exc}"))
            continue
        text = None
        for enc in ("utf-8-sig", "utf-16"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            report.failed.append((rel_key, "الترميز ليس UTF-8 أو UTF-16 — لم يُستبدل شيء"))
            continue
        try:
            replace_text_asset(session, row.path_id, text)
        except BundleError as exc:
            report.failed.append((rel_key, str(exc)))
            continue
        report.applied.append(rel_key)
        applied_targets.add(os.path.normcase(os.path.abspath(target)))

    expected_lower = {e.lower() for e in expected}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(dirpath, name)
            low = os.path.splitext(name)[1].lower()
            if low not in _TEXT_LIKE_EXTS:
                continue
            rel_posix = os.path.relpath(full, root).replace(os.sep, "/")
            if os.path.normcase(os.path.abspath(full)) in applied_targets:
                continue
            if rel_posix.lower() in expected_lower:
                continue        # موجود في المتوقع لكنه فشل صراحةً — أُبلغ عنه هناك
            report.unmatched.append(rel_posix)

    report.applied.sort()
    report.failed.sort(key=lambda x: x[0])
    report.unmatched.sort()
    report.untouched.sort()
    return report


# ── التحقق من النسخة المحفوظة ───────────────────────────────────
def verify_bundle(src_path: str, dest_path: str) -> Tuple[bool, List[str]]:
    """يعيد فتح dest_path ويطابق كائناتها مع src_path (المعرفات + مسارات الحاوية)."""
    try:
        src = open_bundle(src_path)
        dst = open_bundle(dest_path)
    except BundleError as exc:
        return False, [f"تعذّرت إعادة الفتح للتحقق: {exc}"]
    s_rows, d_rows = list_objects(src), list_objects(dst)
    s_ids = {r.path_id for r in s_rows}
    d_ids = {r.path_id for r in d_rows}
    s_cont = sorted(r.container for r in s_rows)
    d_cont = sorted(r.container for r in d_rows)
    notes: List[str] = []
    if len(s_rows) != len(d_rows):
        notes.append(f"عدد الكائنات اختلف: الأصل {len(s_rows)} مقابل النسخة {len(d_rows)}")
    if s_ids != d_ids:
        missing, extra = len(s_ids - d_ids), len(d_ids - s_ids)
        if missing:
            notes.append(f"كائنات مفقودة في النسخة: {missing}")
        if extra:
            notes.append(f"كائنات إضافية في النسخة: {extra}")
    if s_cont != d_cont:
        notes.append("مسارات الحاوية (container) اختلفت بين الأصل والنسخة")
    if notes:
        return False, notes
    return True, [f"مطابقة كاملة — {len(d_rows)} كائناً بنفس المعرفات والمسارات والأنواع."]


# ══════════════════════════════════════════════════════════════════
#  أدوات على نمط UABEA: Dump (JSON) · خام · صور · خطوط
# ══════════════════════════════════════════════════════════════════
import base64 as _b64
import json as _json
import math as _math
import re as _re

DUMP_EXT = ".json"
_BYTES_KEY = "$bytes"                 # حقل ثنائي يُكتب base64 داخل الـ Dump
_NONFINITE_KEY = "$float"             # NaN / Infinity لا يقبلها JSON القياسي
_DUMP_ID_RE = _re.compile(r"-(-?\d+)\.json$", _re.IGNORECASE)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp")
FONT_EXTS = (".ttf", ".otf", ".ttc")


def _get_obj(session: BundleSession, path_id: int):
    obj = session.objects_by_id.get(path_id)
    if obj is None:
        raise BundleError("لم يُعثر على الكائن في الحزمة.")
    return obj


def _type_name(obj) -> str:
    return str(getattr(getattr(obj, "type", None), "name", "") or "")


def _read_tree(obj) -> dict:
    """شجرة الحقول (typetree). ترمي BundleError برسالة تشرح السبب الشائع عند الفشل."""
    try:
        tree = _cur_tree(obj)
    except Exception as exc:
        if _type_name(obj) == "MonoBehaviour":
            raise BundleError(
                "تعذّرت قراءة حقول هذا الـ MonoBehaviour: الملف لا يحمل وصف البنية (typetree) "
                "— شائع في ملفات ‎.assets‎ الخام (resources.assets / level / sharedassets). "
                "يحتاج ملفات DLL من مجلد Managed لتوليد البنية، وهذا غير مدعوم هنا بعد. "
                "«استخراج خام» و«استيراد خام» يعملان عليه.\n\n({})".format(exc)) from exc
        raise BundleError("تعذّرت قراءة حقول الكائن: {}".format(exc)) from exc
    if not isinstance(tree, dict):
        raise BundleError("بنية الكائن غير متوقعة (ليست جدول حقول).")
    return tree


def _to_jsonable(x):
    if isinstance(x, (bytes, bytearray, memoryview)):
        return {_BYTES_KEY: _b64.b64encode(bytes(x)).decode("ascii")}
    if isinstance(x, dict):
        return {str(k): _to_jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_to_jsonable(v) for v in x]
    if isinstance(x, float) and not _math.isfinite(x):
        return {_NONFINITE_KEY: "nan" if _math.isnan(x) else ("inf" if x > 0 else "-inf")}
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def _from_jsonable(x):
    if isinstance(x, dict):
        if len(x) == 1 and _BYTES_KEY in x:
            try:
                return _b64.b64decode(x[_BYTES_KEY], validate=True)
            except Exception as exc:
                raise BundleError("حقل ثنائي ($bytes) تالف في الـ Dump: {}".format(exc)) from exc
        if len(x) == 1 and _NONFINITE_KEY in x:
            return float(x[_NONFINITE_KEY])
        return {k: _from_jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_from_jsonable(v) for v in x]
    return x


def _shape_errors(old, new, path="", out=None, limit=8):
    """يقارن بنية الـ Dump المستورد بالأصل: نفس الحقول ونفس الأنواع. القوائم قد يتغيّر طولها."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    where = path or "الجذر"
    if isinstance(old, dict):
        if not isinstance(new, dict):
            out.append("{}: متوقَّع جدول حقول".format(where))
            return out
        missing = [k for k in old if k not in new]
        extra = [k for k in new if k not in old]
        if missing:
            out.append("{}: حقول ناقصة: {}".format(where, "، ".join(missing[:5])))
        if extra:
            out.append("{}: حقول غير موجودة في الأصل: {}".format(where, "، ".join(extra[:5])))
        for k in old:
            if k in new:
                _shape_errors(old[k], new[k], (path + "." if path else "") + str(k), out, limit)
    elif isinstance(old, tuple):
        # زوج (مفتاح، قيمة) غير متجانس — يُقارن عنصراً بعنصر وبالطول نفسه
        if not isinstance(new, (list, tuple)) or len(new) != len(old):
            out.append("{}: متوقَّع زوج من {} عناصر".format(where, len(old)))
            return out
        for i, item in enumerate(old):
            _shape_errors(item, new[i], "{}[{}]".format(path, i), out, limit)
    elif isinstance(old, list):
        if isinstance(new, (bytes, bytearray)):
            return out                       # مصفوفة بايتات: القائمة والـ bytes متكافئتان
        if not isinstance(new, list):
            out.append("{}: متوقَّع قائمة".format(where))
            return out
        if old:
            for i, item in enumerate(new):
                _shape_errors(old[0], item, "{}[{}]".format(path, i), out, limit)
                if len(out) >= limit:
                    break
    elif isinstance(old, (bytes, bytearray)):
        if not isinstance(new, (bytes, bytearray, list)):
            out.append("{}: متوقَّع بيانات ثنائية ($bytes)".format(where))
    elif isinstance(old, bool):
        if not isinstance(new, bool):
            out.append("{}: متوقَّع true/false".format(where))
    elif isinstance(old, int):
        if isinstance(new, bool) or not isinstance(new, int):
            out.append("{}: متوقَّع عدد صحيح".format(where))
    elif isinstance(old, float):
        if isinstance(new, bool) or not isinstance(new, (int, float)):
            out.append("{}: متوقَّع عدد".format(where))
    elif isinstance(old, str):
        if not isinstance(new, str):
            out.append("{}: متوقَّع نص".format(where))
    return out


def _restore_tuples(old, new):
    """JSON لا يعرف الأزواج (tuple): أعدها كما كانت في الأصل قبل الكتابة."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {k: (_restore_tuples(old[k], v) if k in old else v) for k, v in new.items()}
    if isinstance(old, tuple) and isinstance(new, (list, tuple)) and len(old) == len(new):
        return tuple(_restore_tuples(o, n) for o, n in zip(old, new))
    if isinstance(old, list) and isinstance(new, list) and old:
        return [_restore_tuples(old[0], n) for n in new]
    return new


def export_dump_text(session: BundleSession, path_id: int) -> str:
    """كل حقول الكائن نص JSON قابل للتعديل (مقابل «Export Dump» في UABEA)."""
    tree = _read_tree(_get_obj(session, path_id))
    return _json.dumps(_to_jsonable(tree), ensure_ascii=False, indent=2)


def import_dump_text(session: BundleSession, path_id: int, text: str) -> None:
    """يستبدل حقول الكائن بمحتوى Dump معدَّل (مقابل «Import Dump»). يرفض بنية مختلفة عن الأصل."""
    obj = _get_obj(session, path_id)
    old = _read_tree(obj)
    try:
        parsed = _json.loads(text.lstrip("\ufeff"))
    except ValueError as exc:
        raise BundleError("ملف الـ Dump ليس JSON صالحاً: {}".format(exc)) from exc
    new = _from_jsonable(parsed)
    errs = _shape_errors(old, new)
    if errs:
        raise BundleError("بنية الـ Dump لا تطابق الكائن — لم يُغيَّر شيء:\n• " + "\n• ".join(errs))
    new = _restore_tuples(old, new)
    backup = getattr(obj, "data", None)      # التعديل المعلَّق السابق (أو None = الأصل)
    try:
        obj.save_typetree(new)
        _cur_tree(obj)                       # تحقق: ما كُتب يُقرأ من جديد
    except Exception as exc:
        obj.data = backup
        raise BundleError("تعذّرت كتابة الـ Dump في الكائن (أُعيد الأصل): {}".format(exc)) from exc
    session.dirty.add(path_id)


def dump_filename(row: UnityObjectRow) -> str:
    """«الاسم-المعرّف.json» — المعرّف في الاسم ليُعاد الملف إلى كائنه عند الاستيراد."""
    base = _re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", row.name or row.type or "object").strip(" .")[:80] or "object"
    return "{}-{}{}".format(base, row.path_id, DUMP_EXT)


def export_dumps(session: BundleSession, rows: List[UnityObjectRow], dest_dir: str):
    """يكتب Dump لكل كائن محدد. يرجع (الملفات المحفوظة, [(الاسم, السبب)])."""
    saved, skipped = [], []
    os.makedirs(dest_dir, exist_ok=True)
    for row in rows:
        try:
            text = export_dump_text(session, row.path_id)
        except BundleError as exc:
            skipped.append((row.name or str(row.path_id), str(exc).split("\n")[0]))
            continue
        dest = os.path.join(dest_dir, dump_filename(row))
        try:
            with open(dest + ".part", "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            os.replace(dest + ".part", dest)
        except OSError as exc:
            skipped.append((row.name or str(row.path_id), "تعذّرت الكتابة: {}".format(exc)))
            continue
        saved.append(dest)
    return saved, skipped


def import_dump_folder(session: BundleSession, folder: str):
    """يستورد كل ملفات «…-المعرّف.json» من مجلد. يرجع (المطبَّق, [(الملف, السبب)], غير المطابِق)."""
    applied, failed, unmatched = [], [], []
    for root, _dirs, files in os.walk(folder):
        for fn in sorted(files):
            if not fn.lower().endswith(DUMP_EXT):
                continue
            m = _DUMP_ID_RE.search(fn)
            pid = int(m.group(1)) if m else None
            if pid is None or pid not in session.objects_by_id:
                unmatched.append(fn)
                continue
            try:
                with open(os.path.join(root, fn), "r", encoding="utf-8-sig") as fh:
                    text = fh.read()
                before = export_dump_text(session, pid)
                if _json.loads(text) == _json.loads(before):
                    continue                              # لم يتغيّر — لا تُعلَّم الحزمة معدَّلة
                import_dump_text(session, pid, text)
                applied.append(fn)
            except (BundleError, OSError, ValueError) as exc:
                failed.append((fn, str(exc).split("\n")[0]))
    return applied, failed, unmatched


# ── خام ───────────────────────────────────────────────────────
def export_raw(session: BundleSession, path_id: int) -> bytes:
    try:
        return _raw_bytes(_get_obj(session, path_id))
    except BundleError:
        raise
    except Exception as exc:
        raise BundleError("تعذّرت قراءة البيانات الخام: {}".format(exc)) from exc


def import_raw(session: BundleSession, path_id: int, data: bytes) -> None:
    """يستبدل بايتات الكائن كما هي (مقابل «Import Raw»). لا تحقق من البنية — مسؤولية المستخدم."""
    obj = _get_obj(session, path_id)
    if not data:
        raise BundleError("الملف فارغ — لم يُغيَّر شيء.")
    try:
        obj.set_raw_data(bytes(data))
    except Exception as exc:
        raise BundleError("تعذّر استيراد البيانات الخام: {}".format(exc)) from exc
    session.dirty.add(path_id)


# ── الصور (Texture2D) ─────────────────────────────────────────
def texture_info(session: BundleSession, path_id: int) -> dict:
    obj = _get_obj(session, path_id)
    if _type_name(obj) != "Texture2D":
        raise BundleError("هذا الكائن ليس صورة (Texture2D).")
    tree = _read_tree(obj)
    fmt = tree.get("m_TextureFormat")
    try:
        from UnityPy.enums import TextureFormat
        fmt_name = TextureFormat(fmt).name
    except Exception:
        fmt_name = str(fmt)
    return {"width": int(tree.get("m_Width", 0) or 0), "height": int(tree.get("m_Height", 0) or 0),
            "format": fmt_name, "mips": int(tree.get("m_MipCount", 1) or 1)}


def replace_texture(session: BundleSession, path_id: int, image_path: str) -> List[str]:
    """يستبدل صورة Texture2D بملف PNG/JPG… ويُبقي صيغة الضغط الأصلية. يرجع ملاحظات للمستخدم."""
    obj = _get_obj(session, path_id)
    info = texture_info(session, path_id)
    try:
        from PIL import Image
        img = Image.open(image_path)
        img.load()
    except Exception as exc:
        raise BundleError("تعذّرت قراءة الصورة: {}".format(exc)) from exc
    notes: List[str] = []
    new_size = img.size
    if img.mode not in ("RGBA", "RGB"):
        img = img.convert("RGBA")
    backup = getattr(obj, "data", None)
    try:
        data = obj.read()
        data.image = img
        data.save()
        _cur_tree(obj)                       # تحقق: ما كُتب يُقرأ من جديد
    except Exception as exc:
        obj.data = backup
        raise BundleError("تعذّر استبدال الصورة بصيغة {} (أُعيد الأصل): {}".format(info["format"], exc)) from exc
    after = texture_info(session, path_id)
    if new_size != (info["width"], info["height"]):
        if (after["width"], after["height"]) == (info["width"], info["height"]):
            notes.append("أبعاد صورتك {}×{} تختلف عن الأصل {}×{} — مُدِّدت إلى أبعاد الأصل؛ "
                         "لأفضل نتيجة استعمل الأبعاد نفسها.".format(
                             new_size[0], new_size[1], info["width"], info["height"]))
        else:
            notes.append("تغيّرت أبعاد الصورة من {}×{} إلى {}×{} — العناصر المقصوصة منها (Sprite) "
                         "تبقى بإحداثياتها القديمة وقد تظهر مزاحة.".format(
                             info["width"], info["height"], after["width"], after["height"]))
    if after["format"] != info["format"]:
        notes.append("صيغة الضغط تغيّرت من {} إلى {} (الصيغة الأصلية لا يمكن الكتابة بها).".format(
            info["format"], after["format"]))
    if info["mips"] > 1 and after["mips"] != info["mips"]:
        notes.append("مستويات التصغير (mipmaps) تغيّرت من {} إلى {}.".format(info["mips"], after["mips"]))
    session.dirty.add(path_id)
    return notes


# ── الخطوط (Font) ─────────────────────────────────────────────
def _font_data(tree: dict) -> bytes:
    d = tree.get("m_FontData")
    if isinstance(d, (bytes, bytearray)):
        return bytes(d)
    if isinstance(d, list):
        try:
            return bytes(bytearray(int(v) & 0xFF for v in d))
        except Exception:
            return b""
    return b""


def font_bytes(session: BundleSession, path_id: int) -> Tuple[bytes, str]:
    """(بيانات الخط, النوع TTF/OTF/TTC أو "" إن كان مخبوزاً كصورة)."""
    from file_handlers.unity_bundle_handler import font_kind
    obj = _get_obj(session, path_id)
    if _type_name(obj) != "Font":
        raise BundleError("هذا الكائن ليس خطاً (Font).")
    data = _font_data(_read_tree(obj))
    return data, font_kind(data) if data else ""


def replace_font(session: BundleSession, path_id: int, font_path: str) -> List[str]:
    """يستبدل ملف الخط داخل كائن Font بخط TTF/OTF/TTC. يرجع ملاحظات."""
    from file_handlers.unity_bundle_handler import font_kind
    obj = _get_obj(session, path_id)
    if _type_name(obj) != "Font":
        raise BundleError("هذا الكائن ليس خطاً (Font). خطوط TextMeshPro كائنات MonoBehaviour + صورة: "
                          "عدّلها بـ «Dump» و«استبدال صورة».")
    try:
        with open(font_path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise BundleError("تعذّرت قراءة ملف الخط: {}".format(exc)) from exc
    kind = font_kind(data)
    if not kind:
        raise BundleError("«{}» ليس خطاً مدعوماً (TTF / OTF / TTC). ملفات WOFF لا يقرؤها Unity.".format(
            os.path.basename(font_path)))
    tree = _read_tree(obj)
    if "m_FontData" not in tree:
        raise BundleError("بنية الخط غير متوقعة (لا يوجد m_FontData).")
    cur = tree.get("m_FontData")
    notes: List[str] = []
    if not _font_data(tree):
        notes.append("الخط الأصلي مخبوز كصورة (بلا ملف خط داخله) — قد لا يستعمل المحرّك الخط الجديد.")
    tree["m_FontData"] = list(data) if isinstance(cur, list) else bytes(data)
    try:
        obj.save_typetree(tree)
    except Exception as exc:
        raise BundleError("تعذّرت كتابة الخط: {}".format(exc)) from exc
    session.dirty.add(path_id)
    notes.insert(0, "استُبدل الخط ({}، {:,} بايت).".format(kind, len(data)))
    return notes


def replace_from_file(session: BundleSession, row: UnityObjectRow, file_path: str) -> List[str]:
    """«استبدال بملف» الذكي: يختار العملية من نوع الكائن وامتداد الملف. يرجع ملاحظات."""
    ext = os.path.splitext(file_path)[1].lower()
    if row.type == "Texture2D" and ext in IMAGE_EXTS:
        return ["استُبدلت الصورة."] + replace_texture(session, row.path_id, file_path)
    if row.type == "Font" and ext in FONT_EXTS:
        return replace_font(session, row.path_id, file_path)
    if ext == DUMP_EXT and row.type != "TextAsset":
        with open(file_path, "r", encoding="utf-8-sig") as fh:
            import_dump_text(session, row.path_id, fh.read())
        return ["استُوردت الحقول من الـ Dump."]
    if ext in (".bin", ".dat", ".raw"):
        with open(file_path, "rb") as fh:
            import_raw(session, row.path_id, fh.read())
        return ["استُوردت البيانات الخام كما هي (بلا تحقق من البنية)."]
    if row.type == "TextAsset":
        with open(file_path, "rb") as fh:
            raw = fh.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("utf-16", errors="replace")
        replace_text_asset(session, row.path_id, text)
        return ["استُبدل النص."]
    want = {"Texture2D": "صورة (PNG/JPG/TGA…)", "Font": "خط (TTF/OTF/TTC)"}.get(row.type, "Dump (‎.json‎) أو خام (‎.bin‎)")
    raise BundleError("لا أعرف كيف أستورد «{}» في كائن من نوع {} — المتوقَّع: {}، أو Dump (‎.json‎)، أو خام (‎.bin‎).".format(
        os.path.basename(file_path), row.type, want))

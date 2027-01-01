#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ‎.uasset / .uexp‎ — جداول DataTable في Unreal Engine (مثل ‎DT_Translation_*‎ في Manor Lords)

يفتح أي من الملفين (يجد الآخر بجانبه تلقائياً)، ويعرض كل صف كنص واحد للترجمة:
    المفتاح  = اسم الصف (مثلاً ‎current_effect‎)
    القيمة   = نص «عمود المصدر» (الافتراضي: العمود 0 — الإنجليزية في اللعبة الأصلية)
    الكتابة  = في «عمود الهدف» (الافتراضي: نفس عمود المصدر، أي استبدال في المكان)

بقية أعمدة اللغات (الصينية، الألمانية، …) لا تُمَسّ أبداً.

الإعداد (اختياري) عبر ‎config.json‎:
    "uasset_source_column": 0      ← العمود الذي يُقرأ منه النص الأصلي
    "uasset_target_column": null   ← العمود الذي تُكتب فيه الترجمة (null = نفس المصدر)

الحفظ يكتب الملفين معاً (uasset: يُرقَّع فيه ‎SerialSize/BulkDataStartOffset‎ فقط) ويحتفظ بكل الصفوف
غير المعدَّلة بنفس بايتاتها. التفاصيل التقنية في ‎uasset_format.py‎.
"""

from utils.errors import swallowed as _swallowed

import os

from .base_handler import FileHandler
from .uasset_format import (
    UassetFile, UassetError, PACKAGE_TAG_BYTES, MANOR_LORDS_LANGS,
)

_EXTS = (".uasset", ".uexp")


def _sibling(path: str, ext: str):
    """مسار الملف الشقيق بالامتداد المطلوب (يتسامح مع اختلاف حالة الأحرف) أو None."""
    base = os.path.splitext(path)[0]
    for cand in (base + ext, base + ext.upper()):
        if os.path.isfile(cand):
            return cand
    return None


def _atomic_write(path: str, data: bytes):
    d = os.path.dirname(os.path.abspath(path))
    tmp = os.path.join(d, f".{os.path.basename(path)}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class UassetHandler(FileHandler):
    """معالج أصول Unreal المطبوخة (.uasset + .uexp) من نوع DataTable."""

    SUPPORTED_EXTENSIONS = list(_EXTS)
    binary_output = True               # الحفظ الآمن لا يفك الناتج كنص

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"        # للعرض فقط (الكتابة 8-bit/UTF-16LE تلقائياً)
        self.has_bom = False
        self.source_column = 0
        self.target_column = None      # None = نفس عمود المصدر
        self.read_written = False      # المدقّق بعد الحفظ: اقرأ من عمود الهدف
        self.uasset_path = ""
        self.uexp_path = ""
        self.uasset_bytes = b""
        self.uexp_bytes = b""
        self.package: UassetFile | None = None
        self._kind = ".uasset"         # أي الملفين فُتح (يُكتب هو الأساس عند الحفظ)
        self._index = {}
        self._pending = None
        self.last_save_note = ""

    # ── إعداد ────────────────────────────────────────────────
    def configure(self, source_column=None, target_column=None):
        """يضبط عمودي القراءة والكتابة (قبل load). target_column=None ← الكتابة في عمود المصدر نفسه."""
        if source_column is not None:
            self.source_column = int(source_column)
        self.target_column = None if target_column is None else int(target_column)
        return self

    @property
    def writes_elsewhere(self) -> bool:
        return self.target_column is not None and self.target_column != self.source_column

    @property
    def _tcol(self) -> int:
        return self.source_column if self.target_column is None else self.target_column

    # ── الكشف ────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in _EXTS:
            return False
        if ext == ".uasset":
            try:
                with open(file_path, "rb") as f:
                    return f.read(4) == PACKAGE_TAG_BYTES
            except OSError:
                _swallowed()
                return False
        return True

    # ── نظرة سريعة على الأعمدة (لنافذة الاختيار) ──────────────
    @classmethod
    def peek_columns(cls, file_path: str) -> list:
        """[{index, label, filled, sample}] لكل عمود في الجدول، بلا تغيير أي حالة. يرفع ValueError عند الفشل."""
        h = cls()
        h.load(file_path)
        tables = h.package.tables
        ncols = max(t.ncols for t in tables)
        out = []
        for c in range(ncols):
            texts = [t.get(ri, c) for t in tables for ri in range(len(t.rows))]
            texts = [x for x in texts if x.strip()]
            out.append({"index": c, "label": h.column_label(c), "filled": len(texts),
                        "sample": (texts[0] if texts else "")})
        return out

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in _EXTS:
            raise ValueError("الامتداد غير مدعوم هنا: المطلوب ‎.uasset‎ أو ‎.uexp‎.")
        self._kind = ext
        other = ".uexp" if ext == ".uasset" else ".uasset"
        sib = _sibling(file_path, other)
        if not sib:
            raise ValueError(
                f"الصيغة المطبوخة تحتاج الملفين معاً: لم يُعثر على ملف «{other}» بجانب "
                f"«{os.path.basename(file_path)}» بنفس الاسم. ضعهما في مجلد واحد وأعد المحاولة.")
        self.file_path = file_path
        self.uasset_path, self.uexp_path = (file_path, sib) if ext == ".uasset" else (sib, file_path)
        with open(self.uasset_path, "rb") as f:
            ua = f.read()
        with open(self.uexp_path, "rb") as f:
            ux = f.read()
        self.load_bytes(ua, ux)
        self.original_bytes = ua if ext == ".uasset" else ux
        return self.entries

    def load_bytes(self, uasset: bytes, uexp: bytes, path_prefix: str = "") -> list:
        """تحميل من bytes (مثلاً مستخرجَين من حزمة pak). path_prefix يُضاف لحقل path."""
        try:
            pkg = UassetFile(uasset, uexp)
        except UassetError as exc:
            raise ValueError(f"تعذّر قراءة ملف uasset/uexp: {exc}") from exc
        self.uasset_bytes, self.uexp_bytes = bytes(uasset), bytes(uexp)
        self.original_content = ""
        self.package = pkg
        ncols = max(t.ncols for t in pkg.tables)
        for label, c in (("المصدر", self.source_column), ("الهدف", self._tcol)):
            if not (0 <= c < ncols):
                raise ValueError(f"عمود {label} رقم {c} خارج النطاق: في هذا الجدول {ncols} عموداً (0…{ncols - 1}).")
        read_col = self._tcol if self.read_written else self.source_column
        multi = len(pkg.tables) > 1
        self.entries, self._index = [], {}
        for ti, t in enumerate(pkg.tables):
            for ri, r in enumerate(t.rows):
                self._index[(ti, r.name)] = ri
                text = t.get(ri, read_col)
                if not text.strip():
                    continue
                self.entries.append({
                    "key":        f"{t.name}::{r.name}" if multi else r.name,
                    "value":      text,
                    "path":       f"{path_prefix}{ti}/{ri}",
                    "type":       "uasset_row",
                    "table":      t.name,
                    "table_index": ti,
                    "row_index":  ri,
                    "row_name":   r.name,
                    "column":     read_col,
                })
        return self.entries

    # ── البناء ───────────────────────────────────────────────
    def _collect_changes(self, entries) -> dict:
        changes = {}
        tables = self.package.tables
        for e in entries or []:
            tr = e.get("translated", "")
            if not tr or tr == e.get("value", ""):
                continue
            ti, ri = e.get("table_index"), e.get("row_index")
            ok = (isinstance(ti, int) and isinstance(ri, int)
                  and 0 <= ti < len(tables) and 0 <= ri < len(tables[ti].rows)
                  and tables[ti].rows[ri].name == e.get("row_name", tables[ti].rows[ri].name))
            if not ok:                     # جلسة محفوظة/ترتيب مختلف → ابحث بالاسم
                if ti is None or not isinstance(ti, int):
                    ti = 0
                ri = self._index.get((ti, e.get("row_name", e.get("key", ""))))
                if ri is None:
                    continue
            changes[(ti, ri)] = tr
        return changes

    def build_bytes(self, entries) -> tuple:
        """(uasset_bytes, uexp_bytes) — بلا تعديلات: الأصلان حرفياً."""
        if self.package is None:
            raise ValueError("لم يتم تحميل أي ملف uasset.")
        changes = self._collect_changes(entries)
        if not changes:
            return self.uasset_bytes, self.uexp_bytes
        fresh = UassetFile(self.uasset_bytes, self.uexp_bytes)      # نسخة نظيفة: البناء متكرر الاستدعاء
        col = self._tcol
        for (ti, ri), tr in changes.items():
            fresh.tables[ti].set(ri, col, tr)
        return fresh.build()

    # ── الحفظ ────────────────────────────────────────────────
    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        ua, ux = self.build_bytes(entries)
        # تحقق ذاتي: الناتج يُقرأ ويحوي نفس عدد الجداول والصفوف
        chk = UassetFile(ua, ux)
        if [len(t.rows) for t in chk.tables] != [len(t.rows) for t in self.package.tables]:
            raise ValueError("فشل التحقق: عدد الصفوف في الناتج مختلف عن الأصل.")
        self._pending = (ua, ux)
        _atomic_write(file_path, ux if self._kind == ".uexp" else ua)
        if os.path.splitext(file_path)[1].lower() in _EXTS:          # حفظ مباشر (لا ملف تدريج): اكتب الشقيق الآن
            self.write_companions(file_path)
        return True

    def write_companions(self, out_path: str):
        """يكتب الملف الشقيق بجانب out_path (بعد أن يكتب الحفظ الآمن الملف الأساسي)."""
        if self._pending is None:
            return
        ua, ux = self._pending
        ext = os.path.splitext(out_path)[1].lower()
        base = os.path.splitext(out_path)[0]
        if ext == ".uexp":
            _atomic_write(base + ".uasset", ua)
        elif ext == ".uasset":
            _atomic_write(base + ".uexp", ux)
        else:                                   # امتداد غير معتاد: اكتب الشقيق لما فُتح
            other = ".uasset" if self._kind == ".uexp" else ".uexp"
            _atomic_write(base + other, ua if other == ".uasset" else ux)
        stem = os.path.basename(base)
        orig = os.path.splitext(os.path.basename(self.file_path or ""))[0]
        self.last_save_note = "كُتب الملفان «{0}.uasset» و«{0}.uexp» معاً".format(stem) + (
            f" — عند وضعهما في الحزمة/اللعبة أعد تسميتهما إلى «{orig}» بالاسم الأصلي." if orig and orig != stem else ".")

    # ── معلومات ──────────────────────────────────────────────
    def column_label(self, col: int) -> str:
        ncols = max((t.ncols for t in self.package.tables), default=0) if self.package else 0
        if ncols == len(MANOR_LORDS_LANGS) and 0 <= col < ncols:
            return f"{col} · {MANOR_LORDS_LANGS[col]}"
        return f"{col}"

    def get_file_info(self) -> dict:
        pkg = self.package
        size = 0
        for p in (self.uasset_path, self.uexp_path):
            if p and os.path.exists(p):
                size += os.path.getsize(p)
        if not size:
            size = len(self.uasset_bytes) + len(self.uexp_bytes)
        info = {
            "format":        "Unreal Engine DataTable (.uasset + .uexp)",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "tables":        len(pkg.tables) if pkg else 0,
            "rows":          sum(len(t.rows) for t in pkg.tables) if pkg else 0,
            "columns":       max((t.ncols for t in pkg.tables), default=0) if pkg else 0,
            "file_size":     size,
        }
        if pkg:
            info["source_column"] = self.column_label(self.source_column)
            info["target_column"] = self.column_label(self._tcol)
        return info

    @staticmethod
    def get_supported_extensions() -> list:
        return list(UassetHandler.SUPPORTED_EXTENSIONS)

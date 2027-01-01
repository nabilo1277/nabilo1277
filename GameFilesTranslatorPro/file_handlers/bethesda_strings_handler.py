#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات نصوص Bethesda الثنائية: .STRINGS / .DLSTRINGS / .ILSTRINGS
(Skyrim / Skyrim SE / Fallout 4 / Fallout 76 / Starfield).

الصيغة (Little-Endian):
    uint32 count        عدد النصوص
    uint32 data_size    حجم كتلة البيانات
    count × (uint32 id, uint32 offset)     الإزاحة نسبةً لبداية كتلة البيانات
    data[data_size]
        STRINGS              : نص منتهٍ بـ \\0
        DLSTRINGS / ILSTRINGS: uint32 length (يشمل \\0) + نص + \\0

• أكثر من معرّف قد يشير إلى الإزاحة نفسها — عند البناء تُدمج النصوص المتطابقة بايتياً.
• الترميز: UTF-8 إن كان الملف كله UTF-8 صالحاً، وإلا Windows-1252 (الإنجليزية الافتراضية).
  عند الحفظ يبقى الترميز الأصلي إن استوعب كل النصوص، وإلا يُحوَّل الملف كاملاً إلى UTF-8
  (العربية لا تُكتب بـ 1252) — مع إعادة ترميز النصوص الأصلية بشكل صحيح.
• الامتداد ‎.strings‎ مشترك مع Apple: الكشف بالمحتوى (البنية الثنائية متسقة تماماً).
"""

import os
import struct

from .base_handler import FileHandler

__all__ = ["BethesdaStringsHandler", "BethesdaStringsError", "is_bethesda_strings_bytes", "parse", "build"]

_MAX_COUNT = 10_000_000


class BethesdaStringsError(ValueError):
    """ملف نصوص Bethesda تالف."""


def _kind_from_ext(path_or_ext: str) -> str:
    ext = os.path.splitext(path_or_ext)[1].lower() or path_or_ext.lower()     # ".dlstrings" وحده → splitext يرجع ""
    return {".dlstrings": "DLSTRINGS", ".ilstrings": "ILSTRINGS"}.get(ext, "STRINGS")


def is_bethesda_strings_bytes(data: bytes) -> bool:
    """البنية الثنائية متسقة: 8 + 8×count + data_size == حجم الملف."""
    if len(data) < 8:
        return False
    count, size = struct.unpack_from("<II", data, 0)
    if count > _MAX_COUNT:
        return False
    return 8 + 8 * count + size == len(data)


def parse(data: bytes, kind: str):
    """→ (records, raw_by_offset). records: [(id, offset)] بترتيب الدليل؛ raw_by_offset: {offset: bytes بلا \\0}."""
    if not is_bethesda_strings_bytes(data):
        raise BethesdaStringsError("ليست بنية نصوص Bethesda صالحة (الحجم لا يطابق الترويسة).")
    count, size = struct.unpack_from("<II", data, 0)
    base = 8 + 8 * count
    records = [struct.unpack_from("<II", data, 8 + 8 * i) for i in range(count)]
    raw = {}
    for sid, off in records:
        if off in raw:
            continue
        p = base + off
        if off >= size:
            raise BethesdaStringsError(f"إزاحة خارج البيانات للمعرّف {sid}.")
        if kind == "STRINGS":
            end = data.find(b"\0", p, base + size)
            if end < 0:
                raise BethesdaStringsError(f"نص بلا نهاية للمعرّف {sid}.")
            raw[off] = data[p:end]
        else:
            if p + 4 > base + size:
                raise BethesdaStringsError(f"طول مقطوع للمعرّف {sid}.")
            (ln,) = struct.unpack_from("<I", data, p)
            if ln == 0 or p + 4 + ln > base + size:
                raise BethesdaStringsError(f"طول غير منطقي للمعرّف {sid}.")
            raw[off] = data[p + 4:p + 4 + ln].split(b"\0", 1)[0]
    return records, raw


def build(ids_and_bytes, kind: str) -> bytes:
    """[(id, bytes بلا \\0)] → ملف كامل. النصوص المتطابقة تُكتب مرة واحدة."""
    pool, data, dir_ = {}, bytearray(), bytearray()
    for sid, b in ids_and_bytes:
        off = pool.get(b)
        if off is None:
            off = len(data)
            pool[b] = off
            if kind == "STRINGS":
                data += b + b"\0"
            else:
                data += struct.pack("<I", len(b) + 1) + b + b"\0"
        dir_ += struct.pack("<II", sid, off)
    return struct.pack("<II", len(ids_and_bytes), len(data)) + bytes(dir_) + bytes(data)


class BethesdaStringsHandler(FileHandler):
    """نصوص Bethesda الثنائية (Skyrim / Fallout / Starfield)."""

    SUPPORTED_EXTENSIONS = [".strings", ".dlstrings", ".ilstrings"]

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"          # للواجهة: يسمح بالعربية؛ الترميز الفعلي في text_encoding
        self.has_bom = False
        self.text_encoding = "utf-8"
        self.kind = "STRINGS"
        self.records = []                # [(id, offset)]
        self.texts = {}                  # offset → نص مفكوك
        self._by_id = {}                 # id → فهرس في records
        self.last_save_note = ""
        self.saved_encoding = ""

    # ── الكشف ────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if os.path.splitext(file_path)[1].lower() not in cls.SUPPORTED_EXTENSIONS:
            return False
        try:
            if os.path.getsize(file_path) > 512 * 1024 * 1024:
                return False
            with open(file_path, "rb") as f:
                return is_bethesda_strings_bytes(f.read())
        except OSError:
            return False

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.load_raw(file_path)
        self.original_content = ""
        self.kind = _kind_from_ext(file_path)
        try:
            self.records, raw = parse(self.original_bytes, self.kind)
        except BethesdaStringsError as exc:
            raise ValueError(f"تعذّر قراءة ملف نصوص Bethesda: {exc}") from exc
        try:
            for b in raw.values():
                b.decode("utf-8")
            self.text_encoding = "utf-8"
        except UnicodeDecodeError:
            self.text_encoding = "cp1252"
        dec = "cp1252" if self.text_encoding == "cp1252" else "utf-8"
        self.texts = {off: b.decode(dec, errors="replace") for off, b in raw.items()}
        self._by_id = {sid: i for i, (sid, _o) in enumerate(self.records)}

        self.entries = []
        for i, (sid, off) in enumerate(self.records):
            text = self.texts[off]
            if not text.strip():
                continue
            self.entries.append({
                "key":       f"{sid:08X}",
                "value":     text,
                "path":      str(i),
                "type":      "bethesda_string",
                "string_id": sid,
                "rec_index": i,
            })
        return self.entries

    # ── البناء ───────────────────────────────────────────────
    def _changes(self, entries) -> dict:
        """{فهرس السجل: نص جديد}"""
        out = {}
        for e in entries or []:
            tr = e.get("translated", "")
            if not tr or tr == e.get("value", ""):
                continue
            i, sid = e.get("rec_index"), e.get("string_id")
            if not (isinstance(i, int) and 0 <= i < len(self.records) and self.records[i][0] == sid):
                i = self._by_id.get(sid)          # جلسة محفوظة/ترتيب مختلف → بالمعرّف
                if i is None:
                    continue
            out[i] = tr.replace("\0", "")
        return out

    def build_bytes(self, entries) -> bytes:
        changes = self._changes(entries)
        self.saved_encoding = self.text_encoding
        if not changes:
            return self.original_bytes
        final = [changes.get(i, self.texts[off]) for i, (_sid, off) in enumerate(self.records)]
        enc = self.text_encoding
        if enc != "utf-8":
            try:
                for t in final:
                    t.encode(enc)
            except UnicodeEncodeError:
                enc = "utf-8"                     # العربية: الملف كاملاً UTF-8
        self.saved_encoding = enc
        return build([(sid, t.encode(enc)) for (sid, _o), t in zip(self.records, final)], self.kind)

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if not self.records and not self.original_bytes:
            raise ValueError("لم يتم تحميل أي ملف نصوص Bethesda.")
        data = self.build_bytes(entries)
        recs, _raw = parse(data, self.kind)       # تحقق ذاتي قبل الكتابة
        if [r[0] for r in recs] != [r[0] for r in self.records]:
            raise ValueError("فشل التحقق: المعرّفات في الناتج تختلف عن الأصل.")
        with open(file_path, "wb") as f:
            f.write(data)
        name = os.path.basename(self.file_path or "")
        note = f"لكي تقرأه اللعبة: انسخه إلى مجلد Strings وأعد تسميته إلى الاسم الأصلي «{name}» (احتفظ بنسخة من الأصل)."
        if self.saved_encoding == "utf-8" and self.text_encoding != "utf-8":
            note += "\nحُوِّل الملف من Windows-1252 إلى UTF-8 لأن العربية لا تُكتب بغيره — تحتاج اللعبة خطاً يدعم العربية."
        self.last_save_note = note
        return True

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        enc = "UTF-8" if self.text_encoding == "utf-8" else "Windows-1252"
        return {
            "format":        f"Bethesda {self.kind} · {enc}",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "strings":       len(self.records),
            "file_size":     len(self.original_bytes),
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return list(BethesdaStringsHandler.SUPPORTED_EXTENSIONS)

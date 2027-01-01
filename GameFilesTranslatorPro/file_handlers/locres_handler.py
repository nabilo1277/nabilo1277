#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات LOCRES - Unreal Engine (Game.locres)

ملف ثنائي تُخزَّن فيه نصوص اللعبة مرتبةً حسب (Namespace, Key).
يدعم كل إصدارات الصيغة:
    0  Legacy                       (بدون Magic، النص داخل كل مفتاح)
    1  Compact                      (مصفوفة نصوص مشتركة + فهرس)
    2  Optimized_CRC32              (+ هاش للمفاتيح + عدّاد مراجع لكل نص)
    3  Optimized_CityHash64_UTF16   (نفس بنية 2، خوارزمية هاش مختلفة)

البنية (little-endian):
    [Magic 16B][version u8][string_array_offset i64]      ← للإصدار ≥ 1
    [total_entries u32]                                    ← للإصدار ≥ 2
    [ns_count u32]
      لكل Namespace:  [ns_hash u32 (≥2)] [FString name] [key_count u32]
        لكل Key:      [key_hash u32 (≥2)] [FString key] [source_hash u32]
                      [string_index u32]  (≥1)   أو   [FString text]  (0)
    -- عند string_array_offset --
    [count u32]  ثم لكل نص: [FString text] [refcount i32 (≥2)]

FString: int32 length ثم الأحرف (مع \\0 النهائي):
    length > 0 → بايتات 8-bit    |    length < 0 → UTF-16LE بعدد |length| وحدة

مبادئ الأمان في إعادة البناء:
  • كل الهاشات (مفاتيح / نصوص مصدرية) تبقى كما هي — اللعبة تبحث بها.
  • النصوص غير المعدّلة تُكتب بنفس بايتاتها الأصلية.
  • إن لم يُعدَّل أي نص يُكتب الملف الأصلي كما هو (byte-identical).
  • النص العربي/غير ASCII يُكتب UTF-16LE (الطريقة القياسية في UE).
  • مفتاحان كانا يشتركان في نص واحد يُفصلان تلقائياً إذا ترجمتَ أحدهما فقط.
"""

from utils.errors import swallowed as _swallowed

import os
import struct
from .base_handler import FileHandler

LOCRES_MAGIC = bytes.fromhex("0E147475674A03FC4A15909DC3377F1B")

V_LEGACY, V_COMPACT, V_OPTIMIZED, V_CITYHASH = 0, 1, 2, 3
VERSION_NAMES = {
    V_LEGACY:    "Legacy (v0)",
    V_COMPACT:   "Compact (v1)",
    V_OPTIMIZED: "Optimized CRC32 (v2)",
    V_CITYHASH:  "Optimized CityHash64 (v3)",
}


class LocresError(ValueError):
    """ملف locres تالف أو بصيغة غير مدعومة."""


# ──────────────────────────────────────────────────────────────
#  FString
# ──────────────────────────────────────────────────────────────
def _decode_8bit(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def encode_fstring(text: str) -> bytes:
    """يرمّز نصاً بصيغة FString: ASCII → 8-bit، غيره → UTF-16LE."""
    s = text + "\0"
    if s.isascii():
        return struct.pack("<i", len(s)) + s.encode("ascii")
    # surrogatepass: يحافظ على أي surrogates كما هي بدل الفشل
    enc = s.encode("utf-16-le", errors="surrogatepass")
    return struct.pack("<i", -(len(enc) // 2)) + enc


class _Reader:
    __slots__ = ("d", "p", "n")

    def __init__(self, data: bytes, pos: int = 0):
        self.d, self.p, self.n = data, pos, len(data)

    def need(self, k: int):
        if k < 0 or self.p + k > self.n:
            raise LocresError(f"الملف مقطوع أو تالف عند الموضع {self.p}")

    def u32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def i32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def fstring(self):
        """يرجع (text, raw_bytes) حيث raw يشمل بادئة الطول."""
        start = self.p
        ln = self.i32()
        if ln == 0:
            return "", self.d[start:self.p]
        if ln > 0:
            self.need(ln)
            body = self.d[self.p:self.p + ln]
            self.p += ln
            text = _decode_8bit(body.rstrip(b"\0"))
        else:
            size = -ln * 2
            self.need(size)
            body = self.d[self.p:self.p + size]
            self.p += size
            text = body.decode("utf-16-le", errors="replace").rstrip("\0")
        return text, self.d[start:self.p]


# ──────────────────────────────────────────────────────────────
#  Parsing
# ──────────────────────────────────────────────────────────────
class LocresFile:
    """تمثيل داخلي مُحلَّل لملف locres مع الاحتفاظ بكل ما يلزم لإعادة البناء."""

    def __init__(self):
        self.version = V_CITYHASH
        self.namespaces = []   # [{hash, name, name_raw, keys:[{...}]}]
        self.strings = []      # [{text, raw}]  (Compact+)
        self.total_entries = 0

    # ---------- قراءة ----------
    @classmethod
    def parse(cls, data: bytes) -> "LocresFile":
        f = cls()
        has_magic = data[:16] == LOCRES_MAGIC
        r = _Reader(data)
        if has_magic:
            r.p = 16
            r.need(1)
            f.version = data[r.p]
            r.p += 1
            if f.version not in VERSION_NAMES:
                raise LocresError(f"إصدار locres غير مدعوم: {f.version}")
            r.need(8)
            arr_off = struct.unpack_from("<q", data, r.p)[0]
            r.p += 8
            if not (r.p <= arr_off < len(data) + 1):
                raise LocresError("موضع مصفوفة النصوص خارج الملف")
            ar = _Reader(data, arr_off)
            count = ar.u32()
            if count > len(data):            # كل نص يأخذ ≥ 4 بايت
                raise LocresError("عدد النصوص غير منطقي")
            for _ in range(count):
                text, raw = ar.fstring()
                if f.version >= V_OPTIMIZED:
                    ar.i32()                 # refcount — يُعاد حسابه عند الحفظ
                f.strings.append({"text": text, "raw": raw})
        else:
            f.version = V_LEGACY

        opt = f.version >= V_OPTIMIZED
        if opt:
            f.total_entries = r.u32()
        ns_count = r.u32()
        if ns_count > len(data):
            raise LocresError("عدد الـ Namespaces غير منطقي")
        for _ in range(ns_count):
            ns_hash = r.u32() if opt else None
            name, name_raw = r.fstring()
            kc = r.u32()
            if kc > len(data):
                raise LocresError("عدد المفاتيح غير منطقي")
            ns = {"hash": ns_hash, "name": name, "name_raw": name_raw, "keys": []}
            for _ in range(kc):
                k_hash = r.u32() if opt else None
                key, key_raw = r.fstring()
                src_hash = r.u32()
                k = {"hash": k_hash, "key": key, "key_raw": key_raw, "src_hash": src_hash}
                if f.version >= V_COMPACT:
                    idx = r.u32()
                    if idx >= len(f.strings):
                        raise LocresError(f"فهرس نص خارج المصفوفة: {idx}")
                    k["idx"] = idx
                    k["text"] = f.strings[idx]["text"]
                else:
                    k["text"], k["text_raw"] = r.fstring()
                ns["keys"].append(k)
            f.namespaces.append(ns)
        return f

    # ---------- كتابة ----------
    def build(self, changes: dict) -> bytes:
        """
        changes: {(ns_index, key_index): new_text}
        يُنتج bytes لملف locres كامل بنفس إصدار الأصل.
        """
        v = self.version
        out = bytearray()
        if v >= V_COMPACT:
            out += LOCRES_MAGIC
            out += struct.pack("<B", v)
            out += b"\0" * 8                       # offset يُرقَّع لاحقاً

        total = sum(len(ns["keys"]) for ns in self.namespaces)
        if v >= V_OPTIMIZED:
            out += struct.pack("<I", total)
        out += struct.pack("<I", len(self.namespaces))

        # ── جدول النصوص الجديد (Compact+) ─────────────────────
        new_strings = []      # [(raw_bytes)]
        refcounts = []
        slot_of = {}          # identity → index في new_strings

        def slot(identity, raw):
            i = slot_of.get(identity)
            if i is None:
                i = len(new_strings)
                slot_of[identity] = i
                new_strings.append(raw)
                refcounts.append(0)
            refcounts[i] += 1
            return i

        # الحفاظ على ترتيب النصوص الأصلية قدر الإمكان: نحجز مواقعها أولاً
        if v >= V_COMPACT:
            used = set()
            for ns in self.namespaces:
                for k in ns["keys"]:
                    used.add(k["idx"])
            # الفهارس الأصلية المستخدمة فقط، بترتيبها الأصلي
            for i, s in enumerate(self.strings):
                if i in used:
                    slot_of[("o", i)] = len(new_strings)
                    new_strings.append(s["raw"])
                    refcounts.append(0)

        for ni, ns in enumerate(self.namespaces):
            if v >= V_OPTIMIZED:
                out += struct.pack("<I", ns["hash"])
            out += ns["name_raw"]
            out += struct.pack("<I", len(ns["keys"]))
            for ki, k in enumerate(ns["keys"]):
                if v >= V_OPTIMIZED:
                    out += struct.pack("<I", k["hash"])
                out += k["key_raw"]
                out += struct.pack("<I", k["src_hash"])
                new_text = changes.get((ni, ki))
                if v >= V_COMPACT:
                    if new_text is None:
                        i = slot(("o", k["idx"]), self.strings[k["idx"]]["raw"])
                    else:
                        i = slot(("t", new_text), encode_fstring(new_text))
                    out += struct.pack("<I", i)
                else:
                    out += k["text_raw"] if new_text is None else encode_fstring(new_text)

        if v >= V_COMPACT:
            arr_off = len(out)
            struct.pack_into("<q", out, 17, arr_off)
            out += struct.pack("<I", len(new_strings))
            # strict=True: في كاتب ثنائي، القصّ الصامت يعني ملف ‎.locres‎
            # ناقص حقول refcount — أي ملف تالف يكسر اللعبة دون أي خطأ.
            for raw, rc in zip(new_strings, refcounts, strict=True):
                out += raw
                if v >= V_OPTIMIZED:
                    out += struct.pack("<i", rc)
        return bytes(out)


# ──────────────────────────────────────────────────────────────
#  Handler
# ──────────────────────────────────────────────────────────────
class LocresHandler(FileHandler):
    """معالج ملفات .locres (Unreal Engine Localization Resource)."""

    SUPPORTED_EXTENSIONS = [".locres"]

    def __init__(self):
        super().__init__()
        # الملف ثنائي: الترميز هنا للعرض فقط (الكتابة UTF-16LE تلقائياً عند الحاجة)
        self.encoding = "utf-8"
        self.has_bom = False
        self.locres: LocresFile = None
        self._index = {}

    # ── الكشف ────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if os.path.splitext(file_path)[1].lower() in cls.SUPPORTED_EXTENSIONS:
            return True
        try:
            with open(file_path, "rb") as f:
                return f.read(16) == LOCRES_MAGIC
        except Exception:
            _swallowed()
            return False

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.load_raw(file_path)
        return self.load_bytes(self.original_bytes)

    def load_bytes(self, data: bytes, path_prefix: str = "") -> list:
        """تحميل من bytes (مثلاً مستخرجاً من حزمة pak). path_prefix يُضاف لحقل path."""
        self.original_bytes = data
        self.original_content = ""
        try:
            self.locres = LocresFile.parse(data)
        except LocresError as exc:
            raise ValueError(f"تعذّر قراءة ملف locres: {exc}") from exc

        self.entries = []
        self._index = {}
        n = 0
        for ni, ns in enumerate(self.locres.namespaces):
            for ki, k in enumerate(ns["keys"]):
                self._index[(ns["name"], k["key"])] = (ni, ki)
                if not k["text"].strip():
                    continue
                disp = f'{ns["name"]}::{k["key"]}' if ns["name"] else k["key"]
                self.entries.append({
                    "key":        disp,
                    "value":      k["text"],
                    "path":       f"{path_prefix}{ni}/{ki}",
                    "type":       "locres_entry",
                    "namespace":  ns["name"],
                    "raw_key":    k["key"],
                    "ns_index":   ni,
                    "key_index":  ki,
                    "source_hash": k["src_hash"],
                })
                n += 1
        return self.entries

    # ── البناء ───────────────────────────────────────────────
    def _collect_changes(self, entries: list) -> dict:
        changes = {}
        ns_list = self.locres.namespaces
        for e in entries or []:
            tr = e.get("translated", "")
            if not tr or tr == e.get("value", ""):
                continue
            ni, ki = e.get("ns_index"), e.get("key_index")
            ok = (isinstance(ni, int) and isinstance(ki, int)
                  and 0 <= ni < len(ns_list) and 0 <= ki < len(ns_list[ni]["keys"])
                  and ns_list[ni]["name"] == e.get("namespace", ns_list[ni]["name"])
                  and ns_list[ni]["keys"][ki]["key"] == e.get("raw_key", ns_list[ni]["keys"][ki]["key"]))
            if not ok:  # جلسة محفوظة/ملف مختلف الترتيب → ابحث بالاسم
                pos = self._index.get((e.get("namespace", ""), e.get("raw_key", e.get("key", ""))))
                if pos is None:
                    continue
                ni, ki = pos
            changes[(ni, ki)] = tr
        return changes

    def build_bytes(self, entries: list) -> bytes:
        changes = self._collect_changes(entries)
        # بدون تعديلات → الملف الأصلي حرفياً
        if not changes:
            return self.original_bytes
        return self.locres.build(changes)

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if self.locres is None:
            raise ValueError("لم يتم تحميل أي ملف locres.")
        data = self.build_bytes(entries)
        # تحقق ذاتي: الناتج يجب أن يُقرأ ويحوي نفس عدد المفاتيح
        chk = LocresFile.parse(data)
        if sum(len(n["keys"]) for n in chk.namespaces) != \
           sum(len(n["keys"]) for n in self.locres.namespaces):
            raise ValueError("فشل التحقق: عدد المفاتيح في الناتج مختلف عن الأصل.")
        with open(file_path, "wb") as f:
            f.write(data)
        return True

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        lr = self.locres
        return {
            "format":        "Unreal Engine .locres - " + VERSION_NAMES.get(lr.version, "?") if lr else "Unreal Engine .locres",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "namespaces":    len(lr.namespaces) if lr else 0,
            "file_size":     os.path.getsize(self.file_path) if self.file_path and os.path.exists(self.file_path) else len(self.original_bytes),
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return LocresHandler.SUPPORTED_EXTENSIONS

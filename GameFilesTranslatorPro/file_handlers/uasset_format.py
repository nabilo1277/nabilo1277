#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
محرك قراءة/كتابة أصول Unreal Engine المطبوخة: ‎.uasset + .uexp‎ (جداول DataTable).

يستهدف جداول الترجمة في الألعاب التي تخزّن نصوصها داخل DataTable بدل ‎.locres‎
(مثل Manor Lords: ‎/Game/Translation/…/DT_Translation_*‎): كل صف اسمه مفتاح،
وكل عمود نص بلغة (FString)، وهيكل الصف ‎LocalizedText‎ بـ 19 عموداً.

الملفان:
    ‎.uasset‎  ترويسة الحزمة (جدول الأسماء + الاستيراد + التصدير) — حجمها = TotalHeaderSize
    ‎.uexp‎    بيانات التصدير (الصفوف) + توقيع ختامي 4 بايت (0x9E2A83C1)

الخصائص «غير المُنسَّخة» (Unversioned) — نسخ الملفات المطبوخة بلا ‎.usmap‎:
    لا يوجد وصف للحقول في الملف، فنفكّ الصف هيكلياً:
        [FName: index i32, number i32]
        [ترويسة: شظايا u16 …] (SkipNum:7 | HasZero:1 | IsLast:1 | ValueNum:7)
        [قناع الأصفار إن وُجدت شظية HasZero: 1 أو 2 أو 4·n بايت]
        [قيم FString متتالية]
    ونتحقق أن فكّ كل الصفوف ينتهي بالضبط عند نهاية التصدير؛ وإلا نرفض الملف برسالة
    واضحة بدل أن نخمّن (جداول فيها أعمدة غير نصية غير مدعومة).

مبادئ الأمان في إعادة البناء:
  • الصف غير المعدَّل يُكتب بنفس بايتاته الأصلية حرفياً.
  • إن لم يتغيّر أي نص يُرجَع الملفان كما هما (byte-identical).
  • كل ما لا يخص النصوص (ترويسة الحزمة، الأسماء، الاستيراد) يبقى كما هو؛
    ويُرقَّع فقط ما يتغيّر بتغيّر الحجم: ‎SerialSize / SerialOffset‎ للتصدير و‎BulkDataStartOffset‎.
  • النص غير ASCII (العربية) يُكتب UTF-16LE، وASCII يُكتب 8-bit — كما يفعل المحرك.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

PACKAGE_TAG = 0x9E2A83C1
PACKAGE_TAG_BYTES = struct.pack("<I", PACKAGE_TAG)

# ترتيب أعمدة اللغات في جداول Manor Lords (يُستعمل للتسمية فقط عند وجود 19 عموداً)
MANOR_LORDS_LANGS = [
    "English", "Chinese (Simplified)", "Chinese (Traditional)", "Japanese", "Korean",
    "German", "Spanish", "French", "Portuguese", "Polish", "Russian", "Italian",
    "Turkish", "Czech", "Hungarian", "Ukrainian", "Danish", "Dutch", "Swedish",
]


class UassetError(ValueError):
    """ملف uasset/uexp تالف أو بصيغة غير مدعومة."""


class _Bad(Exception):
    """فشل داخلي في تجربة فكّ (يُستعمل للانتقال إلى المرشّح التالي)."""


# ──────────────────────────────────────────────────────────────
#  FString
# ──────────────────────────────────────────────────────────────
def encode_fstring(text: str) -> bytes:
    """FString: ASCII → 8-bit بطول موجب، غيره → UTF-16LE بطول سالب (الطول يشمل الصفر النهائي)."""
    s = text + "\0"
    if s.isascii():
        return struct.pack("<i", len(s)) + s.encode("ascii")
    enc = s.encode("utf-16-le", errors="surrogatepass")
    return struct.pack("<i", -(len(enc) // 2)) + enc


def _read_fstring(d: bytes, p: int, end: int):
    """يرجع (text, pos_after) أو يرفع _Bad إن لم تكن البايتات FString سليمة."""
    if p + 4 > end:
        raise _Bad("fstring truncated")
    (ln,) = struct.unpack_from("<i", d, p)
    p += 4
    if ln == 0:
        return "", p
    if ln > 0:
        if ln > end - p or ln > (1 << 24):
            raise _Bad("fstring length")
        body = d[p:p + ln]
        if body[-1] != 0 or 0 in body[:-1]:
            raise _Bad("fstring terminator")
        try:
            text = body[:-1].decode("utf-8")
        except UnicodeDecodeError:
            text = body[:-1].decode("latin-1")
        return text, p + ln
    if ln == -2147483648:
        raise _Bad("fstring length")
    n = -ln
    size = n * 2
    if size > end - p or n > (1 << 23):
        raise _Bad("fstring length")
    body = d[p:p + size]
    if body[-2:] != b"\0\0":
        raise _Bad("fstring terminator")
    text = body[:-2].decode("utf-16-le", errors="surrogatepass")
    if "\0" in text:
        raise _Bad("fstring embedded NUL")
    return text, p + size


# ──────────────────────────────────────────────────────────────
#  ترويسة الخصائص غير المُنسَّخة (FUnversionedHeader)
# ──────────────────────────────────────────────────────────────
_SKIP_MASK, _ZERO_MASK, _LAST_MASK, _VALUE_SHIFT = 0x007F, 0x0080, 0x0100, 9


def _zero_mask_bytes(nbits: int) -> int:
    if nbits <= 0:
        return 0
    if nbits <= 8:
        return 1
    if nbits <= 16:
        return 2
    return 4 * ((nbits + 31) // 32)


def _read_unversioned_header(d: bytes, p: int, end: int):
    """يرجع (fragments, zero_mask_int, pos_after_header_and_mask).
    fragment = (skip, has_zero, value_num)."""
    frags = []
    zero_vals = 0
    for _ in range(256):
        if p + 2 > end:
            raise _Bad("header truncated")
        (f,) = struct.unpack_from("<H", d, p)
        p += 2
        skip, hz, vn = f & _SKIP_MASK, bool(f & _ZERO_MASK), f >> _VALUE_SHIFT
        frags.append((skip, hz, vn))
        if hz:
            zero_vals += vn
        if f & _LAST_MASK:
            break
    else:
        raise _Bad("too many fragments")
    nb = _zero_mask_bytes(zero_vals)
    if p + nb > end:
        raise _Bad("zero mask truncated")
    mask = int.from_bytes(d[p:p + nb], "little") if nb else 0
    return frags, mask, p + nb


# حالات العمود داخل الصف
SKIP, ZERO, DATA = "S", "Z", "D"


def _encode_header(states: list) -> bytes:
    """يبني ترويسة + قناع أصفار قانونيين لقائمة حالات الأعمدة (S/Z/D)."""
    n = len(states)
    while n and states[n - 1] == SKIP:       # الأعمدة الافتراضية الأخيرة لا تُكتب
        n -= 1
    frags = []                               # (skip, has_zero, [states])
    i = 0
    while i < n:
        skip = 0
        while i < n and states[i] == SKIP and skip < 127:
            skip += 1
            i += 1
        j = i
        while j < n and states[j] != SKIP and j - i < 127:
            j += 1
        vals = states[i:j]
        frags.append((skip, any(s == ZERO for s in vals), vals))
        i = j
    if not frags:
        frags.append((0, False, []))
    out = bytearray()
    bits, nbit = 0, 0
    for k, (skip, hz, vals) in enumerate(frags):
        packed = skip | (_ZERO_MASK if hz else 0) | (len(vals) << _VALUE_SHIFT)
        if k == len(frags) - 1:
            packed |= _LAST_MASK
        out += struct.pack("<H", packed)
        if hz:
            for s in vals:
                if s == ZERO:
                    bits |= 1 << nbit
                nbit += 1
    nb = _zero_mask_bytes(nbit)
    if nb:
        out += bits.to_bytes(nb, "little")
    return bytes(out)


# ──────────────────────────────────────────────────────────────
#  صف DataTable
# ──────────────────────────────────────────────────────────────
@dataclass
class Row:
    name_index: int
    name_number: int
    name: str
    states: list                       # حالة كل عمود: S/Z/D
    texts: list                        # نص كل عمود ('' إن لم يكن D)
    raw: bytes                         # البايتات الأصلية للصف كاملاً (FName + ترويسة + قيم)
    header_len: int                    # طول (ترويسة + قناع) داخل raw بعد الـFName
    dirty: bool = False
    _orig_states: list = field(default_factory=list)

    def encode(self) -> bytes:
        if not self.dirty:
            return self.raw
        head = struct.pack("<ii", self.name_index, self.name_number)
        if self.states == self._orig_states:
            hdr = self.raw[8:8 + self.header_len]          # نفس الترويسة بالضبط
        else:
            hdr = _encode_header(self.states)
        body = b"".join(encode_fstring(t) for s, t in zip(self.states, self.texts) if s == DATA)
        return head + hdr + body


def _parse_row(d: bytes, p: int, end: int, names: list) -> tuple:
    start = p
    if p + 8 > end:
        raise _Bad("row truncated")
    ni, nn = struct.unpack_from("<ii", d, p)
    if not (0 <= ni < len(names)) or not (0 <= nn < 1 << 20):
        raise _Bad("bad row name")
    p += 8
    frags, mask, p2 = _read_unversioned_header(d, p, end)
    header_len = p2 - p
    p = p2
    states, texts = [], []
    zi = 0
    for skip, hz, vn in frags:
        states.extend([SKIP] * skip)
        texts.extend([""] * skip)
        for _ in range(vn):
            if hz:
                is_zero = bool((mask >> zi) & 1)
                zi += 1
                if is_zero:
                    states.append(ZERO)
                    texts.append("")
                    continue
            t, p = _read_fstring(d, p, end)
            states.append(DATA)
            texts.append(t)
    nm = names[ni] + (f"_{nn - 1}" if nn > 0 else "")
    row = Row(ni, nn, nm, states, texts, d[start:p], header_len)
    row._orig_states = list(states)
    return row, p


def _parse_rows(d: bytes, p: int, end: int, names: list) -> list:
    """يفكّ [NumRows i32][صفوف…] ويشترط أن ينتهي بالضبط عند end."""
    if p + 4 > end:
        raise _Bad("no row count")
    (n,) = struct.unpack_from("<i", d, p)
    p += 4
    if not (0 <= n <= 5_000_000):
        raise _Bad("row count")
    rows = []
    for _ in range(n):
        row, p = _parse_row(d, p, end, names)
        rows.append(row)
    if p != end:
        raise _Bad("trailing bytes")
    return rows


class DataTable:
    """جدول مفكوك: prefix (قبل NumRows) + صفوف."""

    def __init__(self, prefix: bytes, rows: list, export_index: int, name: str):
        self.prefix = prefix
        self.rows = rows
        self.export_index = export_index
        self.name = name

    @property
    def ncols(self) -> int:
        return max((len(r.states) for r in self.rows), default=0)

    def get(self, row: int, col: int) -> str:
        r = self.rows[row]
        return r.texts[col] if col < len(r.texts) else ""

    def set(self, row: int, col: int, text: str) -> bool:
        """يضبط نص خلية؛ يرجع True إن تغيّر شيء فعلاً."""
        r = self.rows[row]
        if self.get(row, col) == text:
            return False
        while len(r.states) <= col:
            r.states.append(SKIP)
            r.texts.append("")
        r.texts[col] = text
        r.states[col] = DATA if text != "" else ZERO
        r.dirty = True
        return True

    def build(self) -> bytes:
        return self.prefix + struct.pack("<i", len(self.rows)) + b"".join(r.encode() for r in self.rows)


def parse_datatable_export(d: bytes, start: int, end: int, names: list,
                           export_index: int = 0, name: str = "") -> DataTable:
    """يفكّ تصدير DataTable واحداً من d[start:end]."""
    try:
        frags, _mask, hdr_end = _read_unversioned_header(d, start, end)
    except _Bad as exc:
        raise UassetError(f"ترويسة كائن DataTable غير مفهومة: {exc}") from exc
    nvals = sum(f[2] for f in frags)
    cands = []
    if nvals == 1:                       # RowStruct (مرجع كائن 4 بايت) + 4 بايت (UObject) ثم عدد الصفوف
        cands.append(hdr_end + 8)
    cands.extend(range(hdr_end, min(hdr_end + 256, end - 3)))
    seen = set()
    last_err = None
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        try:
            rows = _parse_rows(d, c, end, names)
        except _Bad as exc:
            last_err = exc
            continue
        except (struct.error, IndexError) as exc:      # pragma: no cover - دفاع إضافي
            last_err = exc
            continue
        return DataTable(bytes(d[start:c]), rows, export_index, name)
    raise UassetError(
        "تعذّر فكّ صفوف الجدول: يبدو أن فيه أعمدة غير نصية أو بنية غير مدعومة "
        f"(هذا المحرك يدعم جداول أعمدتها كلها FString). السبب الأخير: {last_err}")


# ──────────────────────────────────────────────────────────────
#  ترويسة الحزمة (.uasset)
# ──────────────────────────────────────────────────────────────
class _Cur:
    __slots__ = ("d", "p")

    def __init__(self, d: bytes, p: int = 0):
        self.d, self.p = d, p

    def i32(self) -> int:
        if self.p + 4 > len(self.d):
            raise UassetError("ترويسة uasset مقطوعة")
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def u32(self) -> int:
        return self.i32() & 0xFFFFFFFF

    def fstring(self) -> str:
        try:
            t, self.p = _read_fstring(self.d, self.p, len(self.d))
        except _Bad as exc:
            raise UassetError(f"نص غير صالح في ترويسة uasset: {exc}") from exc
        return t


@dataclass
class ExportInfo:
    entry_pos: int
    class_index: int
    class_name: str
    object_name: str
    serial_size: int
    serial_offset: int


class UassetPackage:
    """ترويسة .uasset: الأسماء والاستيراد والتصدير (قراءة فقط) + إمكان ترقيع الأحجام."""

    def __init__(self, data: bytes):
        self.data = bytes(data)
        d = self.data
        if len(d) < 64 or d[:4] != PACKAGE_TAG_BYTES:
            raise UassetError("الملف ليس uasset صالحاً (التوقيع 0x9E2A83C1 غير موجود).")
        c = _Cur(d, 4)
        self.legacy = c.i32()
        if self.legacy >= 0 or self.legacy > -7:
            raise UassetError(f"إصدار ترويسة Unreal قديم/غير مدعوم (legacy={self.legacy}).")
        c.i32()                                    # LegacyUE3Version
        self.ue4_version = c.i32()
        self.ue5_version = c.i32() if self.legacy <= -8 else 0
        c.i32()                                    # FileVersionLicenseeUE
        ncv = c.i32()
        if not (0 <= ncv < 4096):
            raise UassetError("عدد النسخ المخصصة غير منطقي.")
        c.p += ncv * 20                            # FGuid(16) + int32
        self.total_header_size = c.i32()
        self.package_name = c.fstring()
        self.package_flags = c.u32()
        self.name_count = c.i32()
        self.name_offset = c.i32()
        if self.legacy <= -8 and (self.ue5_version == 0 or self.ue5_version >= 1008):
            c.i32()
            c.i32()                                # SoftObjectPaths count/offset
        if not (self.package_flags & 0x80000000):  # لم يُحذف محتوى المحرّر → LocalizationId موجود
            c.fstring()
        c.i32()
        c.i32()                                    # GatherableTextData
        self.export_count = c.i32()
        self.export_offset = c.i32()
        self.import_count = c.i32()
        self.import_offset = c.i32()
        self.depends_offset = c.i32()
        if self.total_header_size <= 0 or self.total_header_size > len(d):
            raise UassetError("TotalHeaderSize لا يطابق حجم ملف uasset.")
        if not (0 < self.name_count < 5_000_000):
            raise UassetError("عدد الأسماء غير منطقي.")
        self._read_names()
        self._read_imports()
        self._read_exports()

    # ── الأسماء ──
    def _read_names(self):
        d = self.data
        bounds = [o for o in (self.import_offset, self.export_offset, self.depends_offset,
                              self.total_header_size) if o > self.name_offset]
        limit = min(bounds) if bounds else len(d)
        last = None
        for hashes in (4, 0):                      # NameHash u16×2 موجودان في ‎UE4.12+‎ عادةً
            try:
                names, p = [], self.name_offset
                for _ in range(self.name_count):
                    t, p = _read_fstring(d, p, len(d))
                    names.append(t)
                    p += hashes
                if p == limit or (hashes == 0 and p <= limit):
                    self.names, self.name_hashes = names, hashes
                    return
                last = f"نهاية جدول الأسماء {p} ≠ {limit}"
            except _Bad as exc:
                last = str(exc)
        raise UassetError(f"تعذّر قراءة جدول الأسماء: {last}")

    def fname(self, index: int, number: int = 0) -> str:
        if not (0 <= index < len(self.names)):
            return f"<name {index}>"
        s = self.names[index]
        return s + (f"_{number - 1}" if number > 0 else "")

    # ── الاستيراد ──
    def _read_imports(self):
        self.imports = []                          # [(class_name, object_name)]
        n = self.import_count
        if n <= 0:
            return
        span = self.export_offset - self.import_offset
        if span <= 0 or span % n:
            return
        size = span // n
        if size < 28:
            return
        d = self.data
        for i in range(n):
            b = self.import_offset + i * size
            cls_i, cls_n = struct.unpack_from("<ii", d, b + 8)
            obj_i, obj_n = struct.unpack_from("<ii", d, b + 20)
            self.imports.append((self.fname(cls_i, cls_n), self.fname(obj_i, obj_n)))

    # ── التصدير ──
    def _read_exports(self):
        n = self.export_count
        if n <= 0:
            raise UassetError("الحزمة بلا تصديرات.")
        span = self.depends_offset - self.export_offset
        if span <= 0 or span % n:
            raise UassetError("تعذّر تحديد حجم سجل التصدير في هذه النسخة من المحرك.")
        self.export_entry_size = span // n
        if self.export_entry_size < 44:
            raise UassetError("سجل تصدير أصغر من المتوقع.")
        d = self.data
        self.exports = []
        for i in range(n):
            b = self.export_offset + i * self.export_entry_size
            cls_idx = struct.unpack_from("<i", d, b)[0]
            oi, on = struct.unpack_from("<ii", d, b + 16)
            size, off = struct.unpack_from("<qq", d, b + 28)
            if size < 0 or off < self.total_header_size:
                raise UassetError("إزاحة/حجم تصدير غير منطقيين.")
            cname = ""
            if cls_idx < 0 and -cls_idx - 1 < len(self.imports):
                cname = self.imports[-cls_idx - 1][1]
            self.exports.append(ExportInfo(b, cls_idx, cname, self.fname(oi, on), size, off))

    def datatable_exports(self) -> list:
        res = [i for i, e in enumerate(self.exports) if e.class_name == "DataTable"]
        if not res and not self.imports and len(self.exports) == 1 and "DataTable" in self.names:
            res = [0]
        return res


# ──────────────────────────────────────────────────────────────
#  الحزمة كاملة: uasset + uexp
# ──────────────────────────────────────────────────────────────
class UassetFile:
    """زوج uasset+uexp مع جداول DataTable المفكوكة."""

    def __init__(self, uasset: bytes, uexp: bytes):
        if not uexp:
            raise UassetError("ملف ‎.uexp‎ مفقود أو فارغ — الصيغة المطبوخة تحتاج الملفين معاً.")
        self.pkg = UassetPackage(uasset)
        self.uasset = bytes(uasset)
        self.uexp = bytes(uexp)
        if len(self.pkg.data) != self.pkg.total_header_size:
            raise UassetError("ملف uasset غير مجزّأ (فيه بيانات تصدير) — غير مدعوم؛ المدعوم زوج uasset+uexp المطبوخ.")
        if self.uexp[-4:] != PACKAGE_TAG_BYTES:
            raise UassetError("ملف uexp بلا التوقيع الختامي — ليس الزوج الصحيح لهذا الـuasset.")
        self.tables = []
        for ei in self.pkg.datatable_exports():
            e = self.pkg.exports[ei]
            s = e.serial_offset - self.pkg.total_header_size
            t = s + e.serial_size
            if s < 0 or t > len(self.uexp) - 4 or t < s:
                raise UassetError("حدود تصدير DataTable خارج ملف uexp — الملفان غير متطابقين.")
            self.tables.append(parse_datatable_export(self.uexp, s, t, self.pkg.names, ei, e.object_name))
        if not self.tables:
            raise UassetError("لا يحتوي هذا الأصل على جدول DataTable قابل للقراءة.")

    # ── البناء ──
    def build(self) -> tuple:
        """يرجع (uasset_bytes, uexp_bytes). بلا تعديل → الأصل حرفياً."""
        if not any(r.dirty for t in self.tables for r in t.rows):
            return self.uasset, self.uexp
        pkg = self.pkg
        hdr = pkg.total_header_size
        by_export = {t.export_index: t for t in self.tables}
        order = sorted(range(len(pkg.exports)), key=lambda i: pkg.exports[i].serial_offset)
        out = bytearray()
        pos = 0                                      # موضع داخل uexp الأصلي
        new_info = {}                                # export idx → (offset, size) الجديدان
        for i in order:
            e = pkg.exports[i]
            s = e.serial_offset - hdr
            out += self.uexp[pos:s]                  # فجوة (إن وُجدت) كما هي
            new_off = hdr + len(out)
            if i in by_export:
                blob = by_export[i].build()
            else:
                blob = self.uexp[s:s + e.serial_size]
            out += blob
            new_info[i] = (new_off, len(blob))
            pos = s + e.serial_size
        out += self.uexp[pos:]                       # الذيل (التوقيع الختامي)
        new_uexp = bytes(out)

        ua = bytearray(self.uasset)
        for i, e in enumerate(pkg.exports):
            off, size = new_info[i]
            struct.pack_into("<qq", ua, e.entry_pos + 28, size, off)
        # BulkDataStartOffset: نهاية بيانات التصدير = حجم الحزمة − توقيع الختام
        old_val = hdr + len(self.uexp) - 4
        new_val = hdr + len(new_uexp) - 4
        if old_val != new_val:
            needle = struct.pack("<q", old_val)
            limit = min(pkg.name_offset, len(ua))
            hits = []
            k = ua.find(needle, 0, limit)
            while k != -1:
                hits.append(k)
                k = ua.find(needle, k + 1, limit)
            if len(hits) == 1:
                struct.pack_into("<q", ua, hits[0], new_val)
            elif len(hits) > 1:
                raise UassetError("أكثر من حقل BulkDataStartOffset محتمل في الترويسة — رُفض الحفظ حمايةً للملف.")
        return bytes(ua), new_uexp

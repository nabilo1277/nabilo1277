#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
صيغة PSB (محرك M2 / E-mote / Kirikiri Z) وغلاف MDF المشفّر.

  • MDF:  "mdf\\0" + حجم الأصل (u32) + zlib   — وقد تُشفَّر بيانات zlib بـ XOR
          مع تدفق مفتاح من MT19937 مُبذَّر بـ MD5(المفتاح + اسم الملف).
  • PSB:  حاويات ثنائية (قواميس/قوائم/نصوص/أعداد) بجدول أسماء وجدول نصوص.

نقرأ شجرة PSB مع الاحتفاظ بفهارس النصوص ومواضع الأعداد، وبذلك نعدّل نصاً أو عدداً
في مكانه دون إعادة ترميز بقية الملف (إلا جدول النصوص).
"""
import bisect
import hashlib
import struct
import zlib


class PsbError(ValueError):
    pass


# ══════════════════════════════════════════════════════════════
#  MT19937 (init_by_array) — مطابق لـ mt19937ar
# ══════════════════════════════════════════════════════════════
class MT19937:
    def __init__(self, key_words):
        mt = [0] * 624
        mt[0] = 19650218
        for i in range(1, 624):
            mt[i] = (1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF
        i, j = 1, 0
        for _ in range(max(624, len(key_words))):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1664525)) + key_words[j] + j) & 0xFFFFFFFF
            i += 1; j += 1
            if i >= 624: mt[0] = mt[623]; i = 1
            if j >= len(key_words): j = 0
        for _ in range(623):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1566083941)) - i) & 0xFFFFFFFF
            i += 1
            if i >= 624: mt[0] = mt[623]; i = 1
        mt[0] = 0x80000000
        self.mt, self.idx = mt, 624

    def next_u32(self):
        mt = self.mt
        if self.idx >= 624:
            for k in range(624):
                y = (mt[k] & 0x80000000) | (mt[(k + 1) % 624] & 0x7FFFFFFF)
                mt[k] = mt[(k + 397) % 624] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
            self.idx = 0
        y = mt[self.idx]; self.idx += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return y & 0xFFFFFFFF


def _keystream(seed: str, n: int) -> bytes:
    h = hashlib.md5(seed.encode("utf-8")).digest()
    mt = MT19937(list(struct.unpack("<4I", h)))
    out = bytearray()
    while len(out) < n:
        out += struct.pack("<I", mt.next_u32())
    return bytes(out[:n])


def _xor(data: bytes, ks: bytes) -> bytes:
    """data ⊕ ks (ks يُكرَّر دورياً)."""
    n = len(data)
    if n == 0:
        return b""
    rep = (ks * (n // len(ks) + 1))[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(rep, "little")).to_bytes(n, "little")


DEFAULT_KEY_LENGTH = 131


def mdf_crypt(payload: bytes, seed: str, key_length) -> bytes:
    """يفك/يشفّر (XOR متماثل). key_length=None → تدفق كامل بلا تكرار."""
    if key_length is None:
        return _xor(payload, _keystream(seed, len(payload)))
    return _xor(payload, _keystream(seed, (key_length // 4 + 1) * 4)[:key_length])


def is_mdf(blob: bytes) -> bool:
    return blob[:4] == b"mdf\0"


def mdf_decode(blob: bytes, seed: str = "", key_lengths=(DEFAULT_KEY_LENGTH, None)):
    """يفك MDF → (bytes الأصل, key_length المستعمل). يرفع PsbError عند فشل المفتاح."""
    if not is_mdf(blob) or len(blob) < 10:
        raise PsbError("ليس ملف MDF")
    size = struct.unpack_from("<I", blob, 4)[0]
    body = blob[8:]
    if body[:1] == b"\x78" and body[1:2] in (b"\x9c", b"\xda", b"\x01", b"\x5e"):
        try:                                    # غير مشفّر
            raw = zlib.decompress(body)
            if len(raw) == size:
                return raw, 0
        except zlib.error:
            pass
    for kl in key_lengths:
        try:
            raw = zlib.decompress(mdf_crypt(body, seed, kl))
        except zlib.error:
            continue
        if len(raw) == size:
            return raw, kl
    raise PsbError("تعذّر فك MDF — المفتاح أو اسم الملف غير صحيح")


def mdf_encode(raw: bytes, seed: str, key_length) -> bytes:
    comp = zlib.compress(raw, 9)
    if key_length != 0:
        comp = mdf_crypt(comp, seed, key_length)
    return b"mdf\0" + struct.pack("<I", len(raw)) + comp


# ══════════════════════════════════════════════════════════════
#  PSB
# ══════════════════════════════════════════════════════════════
class PStr(str):
    """نص من جدول النصوص مع فهرسه."""
    idx = -1
    pos = -1          # موضع حقل الفهرس داخل الإدخال
    nbytes = 0


class PInt(int):
    """عدد مع موضعه وعرضه (لتعديله في مكانه)."""
    pos = -1
    nbytes = 0


class PFloat(float):
    bits = 32


class PArr(list):
    """مصفوفة أعداد مضغوطة (ArrayN)."""


def _min_uint_bytes(v):
    n = 1
    while v >> (8 * n):
        n += 1
    return n


def _min_int_bytes(v):
    n = 1
    while not -(1 << (8 * n - 1)) <= v < (1 << (8 * n - 1)):
        n += 1
    return n


class Psb:
    """قارئ/معدّل PSB (الإصدارات 2 و3)."""

    def __init__(self, data: bytes):
        d = self.d = bytes(data)
        if d[:4] != b"PSB\0":
            raise PsbError("ليس ملف PSB")
        (self.ver, self.henc, self.hlen, self.off_names, self.off_strings, self.off_sdata,
         self.off_choff, self.off_chlen, self.off_chdata, self.off_entries) = struct.unpack_from("<HHIIIIIIII", d, 4)
        if self.ver not in (2, 3):
            raise PsbError(f"إصدار PSB غير مدعوم ({self.ver})")
        if self.henc:
            raise PsbError("ترويسة PSB مشفّرة")
        self.p = self.off_strings
        self.str_arr_start = self.off_strings
        self.str_cnt_bytes = d[self.p] - 0xD + 1
        self.str_offsets = self._arr()
        self.str_arr_end = self.p
        self.str_entry_bytes = d[self.str_arr_start + 1 + self.str_cnt_bytes] - 0xC
        self.p = self.off_names
        charset, namesdata, nameidx = self._arr(), self._arr(), self._arr()
        self.names = []
        for i in nameidx:
            c, lst = namesdata[i], []
            while c != 0:
                code = namesdata[c]
                lst.append(c - charset[code]); c = code
            self.names.append(bytes(reversed(lst)).decode("utf-8", "replace"))
        self.name_index = {}
        for i, n in enumerate(self.names):
            self.name_index.setdefault(n, i)
        self._root = None

    # ── قراءة ──
    def _uint(self, n):
        v = int.from_bytes(self.d[self.p:self.p + n], "little"); self.p += n; return v

    def _arr(self, n=None):
        if n is None:
            n = self.d[self.p] - 0xD + 1; self.p += 1
        cnt = self._uint(n)
        el = self.d[self.p] - 0xC; self.p += 1
        if cnt * el > len(self.d):
            raise PsbError("مصفوفة غير منطقية")
        d, p = self.d, self.p
        self.p = p + cnt * el
        if el == 1:
            return list(d[p:p + cnt])
        if el in (2, 4, 8):
            return list(struct.unpack_from("<%d%s" % (cnt, {2: "H", 4: "I", 8: "Q"}[el]), d, p))
        return [int.from_bytes(d[p + i * el:p + (i + 1) * el], "little") for i in range(cnt)]

    def _string(self, idx):
        o = self.off_sdata + self.str_offsets[idx]
        s = PStr(self.d[o:self.d.index(b"\0", o)].decode("utf-8", "replace"))
        s.idx = idx
        return s

    def _value(self):
        d = self.d
        t = d[self.p]; self.p += 1
        if t in (0, 1): return None
        if t == 2: return False
        if t == 3: return True
        if t == 4:
            v = PInt(0); v.pos, v.nbytes = self.p, 0; return v
        if 5 <= t <= 12:
            n = t - 4
            v = PInt(int.from_bytes(d[self.p:self.p + n], "little", signed=True))
            v.pos, v.nbytes = self.p, n
            self.p += n
            return v
        if 0xD <= t <= 0x14: return PArr(self._arr(t - 0xD + 1))
        if 0x15 <= t <= 0x18:
            n = t - 0x14; pos = self.p
            v = self._string(self._uint(n)); v.pos, v.nbytes = pos, n
            return v
        if 0x19 <= t <= 0x1C: return ("res", self._uint(t - 0x18))
        if t == 0x1D: return PFloat(0.0)
        if t == 0x1E:
            v = PFloat(struct.unpack_from("<f", d, self.p)[0]); self.p += 4; return v
        if t == 0x1F:
            v = PFloat(struct.unpack_from("<d", d, self.p)[0]); v.bits = 64; self.p += 8; return v
        if t == 0x20:
            offs = self._arr(); base = self.p; out = []
            for o in offs:
                self.p = base + o; out.append(self._value())
            return out
        if t == 0x21:
            names = self._arr(); offs = self._arr(); base = self.p; out = {}
            # عدم التطابق يعني ملفاً تالفاً: zip بلا تحقق كان يقصّ الأطول
            # بصمت فينتج قاموس ناقص، ثم يُبنى عليه ملف محفوظ تالف.
            if len(names) != len(offs):
                raise PsbError(
                    f"قاموس PSB تالف: {len(names)} اسم مقابل {len(offs)} موضع")
            for n, o in zip(names, offs):
                self.p = base + o; out[self.names[n]] = self._value()
            return out
        if 0x22 <= t <= 0x25: return ("extra", self._uint(t - 0x21))
        raise PsbError(f"نوع PSB غير معروف {t:#x}")

    # ── مشي سطحي (بلا تحليل الفروع الثقيلة) ──
    def type_at(self, pos):
        return self.d[pos]

    def walk_dict(self, pos):
        """{اسم: موضع القيمة} لقاموس عند pos (النوع 0x21)."""
        if self.d[pos] != 0x21:
            raise PsbError("ليس قاموساً")
        self.p = pos + 1
        names = self._arr(); offs = self._arr(); base = self.p
        if len(names) != len(offs):
            raise PsbError(
                f"قاموس PSB تالف: {len(names)} اسم مقابل {len(offs)} موضع")
        return {self.names[n]: base + o for n, o in zip(names, offs)}

    def walk_list(self, pos):
        if self.d[pos] != 0x20:
            raise PsbError("ليست قائمة")
        self.p = pos + 1
        offs = self._arr(); base = self.p
        return [base + o for o in offs]

    def value_at(self, pos):
        self.p = pos
        return self._value()

    @property
    def root_pos(self):
        return self.off_entries

    @property
    def root(self):
        if self._root is None:
            self.p = self.off_entries
            self._root = self._value()
        return self._root

    # ── كتابة ──
    @staticmethod
    def _enc_arr(vals, cnt_bytes=None, entry_bytes=None):
        cb = cnt_bytes or _min_uint_bytes(len(vals))
        eb = entry_bytes or _min_uint_bytes(max(vals) if vals else 0)
        out = bytearray([0xD + cb - 1]) + len(vals).to_bytes(cb, "little") + bytes([0xC + eb])
        for v in vals:
            out += v.to_bytes(eb, "little")
        return bytes(out)

    def _header(self, d, deltas):
        """يحدّث حقول الإزاحات (+ checksum v3) بعد تغيّر أحجام الأقسام."""
        offs = list(struct.unpack_from("<6I", d, 12))     # names,strings,sdata,choff,chlen,chdata
        entries = struct.unpack_from("<I", d, 36)[0]
        return offs, entries

    def rebuild(self, str_edits=None, int_map=None) -> bytes:
        """str_edits: [(PStr, نص جديد)] — لكل تعديل نص مستقل يُلحَق بالجدول ويُعاد توجيه المرجع
        (فلا تتأثر مواضع أخرى تشترك بنفس النص). int_map: {PInt: قيمة}.

        إن كان حقل فهرس أضيق من الفهرس الجديد (جدول نصوص > 256 أو > 65536) يُعاد ترميز شجرة
        الـ entries كاملة بفهارس أعرض. كان يستبدل النص المشترك نفسه فيتغيّر في كل مكان يستعمله —
        ومنه معرّفات الشخصيات في أوامر السيناريو — فيتعطّل الملف في اللعبة."""
        str_edits = list(str_edits or [])
        int_map = dict(int_map or {})
        raws = []
        if str_edits:
            for o in self.str_offsets:
                a = self.off_sdata + o
                raws.append(self.d[a:self.d.index(b"\0", a)])
        smap = {}                                   # موضع حقل الفهرس → الفهرس الجديد
        for ref, text in str_edits:
            smap[ref.pos] = len(raws)
            raws.append(text.encode("utf-8"))
        def _int_fits(pi, val):
            """هل تسع القيمة حقلها الحالي؟ (وإلا فالحقل يجب أن يُعاد ترميزه أعرض، لا أن تُهمل القيمة)."""
            if not getattr(pi, "nbytes", 0):
                return False
            half = 1 << (8 * pi.nbytes - 1)
            return -half <= int(val) < half

        narrow = (any(not ref.nbytes or smap[ref.pos] >= (1 << (8 * ref.nbytes)) for ref, _ in str_edits)
                  # عدد لا يسع حقله: كان يُسقَط بصمت ويُحفظ الملف بالقيمة القديمة
                  or any(not _int_fits(pi, v) for pi, v in int_map.items()))

        if narrow:
            imap = {pi.pos: int(v) for pi, v in int_map.items() if getattr(pi, "pos", -1) >= 0 and pi.nbytes}
            # إعادة بناء الحاويات التي تحوي تعديلاً فقط؛ الباقي يُنسخ كما هو (إعادة ترميز الشجرة
            # كاملة كانت تجمّد البرنامج دقائق على أرشيف لعبة حقيقية)
            marks = sorted(set(smap) | set(imap))
            entries = self._splice(self.off_entries, self.off_strings, smap, imap, marks)
        else:
            d = bytearray(self.d)
            for pi, val in int_map.items():
                if pi.nbytes and -(1 << (8 * pi.nbytes - 1)) <= val < (1 << (8 * pi.nbytes - 1)):
                    d[pi.pos:pi.pos + pi.nbytes] = int(val).to_bytes(pi.nbytes, "little", signed=True)
            for ref, _ in str_edits:
                d[ref.pos:ref.pos + ref.nbytes] = smap[ref.pos].to_bytes(ref.nbytes, "little")
            if not str_edits:
                return bytes(d)
            entries = bytes(d[self.off_entries:self.off_strings])
        return self._assemble(entries, raws if str_edits else None)

    def _splice(self, pos, end, smap, imap, marks) -> bytes:
        """يعيد ترميز القيمة عند pos (تنتهي قبل end) مع تعديلات smap/imap.
        أي فرع بلا تعديل يُنسخ بايتاته كما هي؛ تُعاد كتابة جداول الإزاحات على مسار التعديل فقط."""
        d = self.d
        i = bisect.bisect_left(marks, pos)
        if i >= len(marks) or marks[i] >= end:
            return d[pos:end]                                   # لا تعديل تحت هذا الفرع
        t = d[pos]
        if 0x15 <= t <= 0x18 and pos + 1 in smap:
            idx = smap[pos + 1]
            n = _min_uint_bytes(idx)
            return bytes([0x14 + n]) + idx.to_bytes(n, "little")
        if 5 <= t <= 12 and pos + 1 in imap:
            v = imap[pos + 1]
            if v == 0:
                return b"\x04"
            n = _min_int_bytes(v)
            return bytes([4 + n]) + int(v).to_bytes(n, "little", signed=True)
        if t not in (0x20, 0x21):
            return d[pos:end]
        self.p = pos + 1
        names = self._arr() if t == 0x21 else None
        offs = self._arr()
        base = self.p
        uniq = sorted(set(offs))                                # إزاحة مشتركة = قيمة مشتركة تبقى مشتركة
        bounds = uniq[1:] + [end - base]
        newoff, parts, cur = {}, [], 0
        for o, e in zip(uniq, bounds):
            part = self._splice(base + o, base + e, smap, imap, marks)
            newoff[o] = cur
            parts.append(part)
            cur += len(part)
        head = bytes([t]) + (self._enc_arr(names) if names is not None else b"")
        return head + self._enc_arr([newoff[o] for o in offs]) + b"".join(parts)

    def _assemble(self, entries: bytes, raws=None) -> bytes:
        """header+names | entries | (جدول النصوص) | الموارد — مع تحديث الإزاحات و checksum."""
        d = self.d
        head = d[:self.off_entries]
        if raws is None:
            strings = d[self.off_strings:self.off_choff]
            arr_len = self.off_sdata - self.off_strings
        else:
            offs, pos, blob = [], 0, bytearray()
            for r in raws:
                offs.append(pos); blob += r + b"\0"; pos += len(r) + 1
            arr = self._enc_arr(offs, max(self.str_cnt_bytes, _min_uint_bytes(len(offs))),
                                max(self.str_entry_bytes, _min_uint_bytes(max(offs or [0]))))
            gap = d[self.str_arr_end:self.off_sdata]             # فراغ محتمل بين المصفوفة والبيانات
            strings = arr + gap + bytes(blob)
            arr_len = len(arr) + len(gap)
        out = bytearray(head + entries + strings + d[self.off_choff:])
        off_strings = self.off_entries + len(entries)
        delta = off_strings + len(strings) - self.off_choff
        struct.pack_into("<I", out, 16, off_strings)
        struct.pack_into("<I", out, 20, off_strings + arr_len)
        for pos_hdr, val in ((24, self.off_choff), (28, self.off_chlen), (32, self.off_chdata)):
            struct.pack_into("<I", out, pos_hdr, val + delta)
        if self.ver >= 3:
            struct.pack_into("<I", out, 40, zlib.adler32(bytes(out[8:40])) & 0xFFFFFFFF)
        return bytes(out)

    def _encode(self, v, smap=None, imap=None) -> bytes:
        """ترميز قيمة PSB (شجرة كاملة). smap/imap: استبدال فهرس نص/قيمة عدد حسب موضعه الأصلي."""
        smap, imap = smap or {}, imap or {}

        def enc_int(x):
            if x == 0:
                return b"\x04"
            n = _min_int_bytes(x)
            return bytes([4 + n]) + int(x).to_bytes(n, "little", signed=True)

        def enc(x):
            if x is None: return b"\x01"
            if x is True: return b"\x03"
            if x is False: return b"\x02"
            if isinstance(x, PStr):
                idx = smap.get(x.pos, x.idx) if x.pos >= 0 else x.idx
                n = _min_uint_bytes(idx)
                return bytes([0x14 + n]) + idx.to_bytes(n, "little")
            if isinstance(x, PInt):
                return enc_int(imap.get(x.pos, int(x)) if x.nbytes else int(x))
            if isinstance(x, int): return enc_int(x)
            if isinstance(x, float):
                if x == 0.0 and not getattr(x, "bits", 32) == 64: return b"\x1d"
                return (b"\x1f" + struct.pack("<d", x)) if getattr(x, "bits", 32) == 64 else (b"\x1e" + struct.pack("<f", x))
            if isinstance(x, tuple) and len(x) == 2 and x[0] in ("res", "extra"):
                n = _min_uint_bytes(x[1])
                return bytes([(0x18 if x[0] == "res" else 0x21) + n]) + x[1].to_bytes(n, "little")
            if isinstance(x, PArr): return self._enc_arr(list(x))
            if isinstance(x, list):
                parts = [enc(y) for y in x]
                offs, pos = [], 0
                for p in parts:
                    offs.append(pos); pos += len(p)
                return b"\x20" + self._enc_arr(offs) + b"".join(parts)
            if isinstance(x, dict):
                items = sorted(((self.name_index[k], enc(y)) for k, y in x.items()))
                offs, pos = [], 0
                for _, p in items:
                    offs.append(pos); pos += len(p)
                return b"\x21" + self._enc_arr([i for i, _ in items]) + self._enc_arr(offs) + b"".join(p for _, p in items)
            raise PsbError(f"نوع غير مدعوم للكتابة: {type(x).__name__}")

        return enc(v)

    def rebuild_entries(self, root) -> bytes:
        """يعيد ترميز قسم الـ entries كاملاً من شجرة (قواميس/قوائم/نصوص PStr/أعداد) — للملفات الصغيرة."""
        return self._assemble(self._encode(root))

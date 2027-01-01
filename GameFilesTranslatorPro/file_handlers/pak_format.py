#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
قارئ/كاتب حزم Unreal Engine (.pak) — الإصدارات V1 … V13 (UE4 وUE5 حتى 5.7+).

مبني على مواصفات الصيغة كما في تنفيذ repak المرجعي، ويدعم:
  • قراءة الفهرس (القديم V1–V9، والجديد V10/V11 بـ Path-Hash + Full-Directory index)
  • V12 (UE5 الحديث): أسماء الدليل بـ UTF-8 — نفس البنية
  • V13: دليل «مسطّح» FPakFlatDirectoryIndex — يُقرأ، وعند إعادة البناء يُكتب بصيغة V12
    (المحرك يقرأ الإصدارات الأقدم دائماً، وصيغة V12 موثّقة بالكامل)
  • فك التشفير AES-256 (الفهرس و/أو الملفات) عند توفر المفتاح
  • فك الضغط: Zlib / Gzip / LZ4 / Zstd، و Oodle عبر oo2core*.dll إن وُجدت
  • إعادة بناء الحزمة باستبدال ملفات محددة

استراتيجية إعادة البناء (آمنة وسريعة):
  [منطقة البيانات الأصلية كما هي] + [سجلات الملفات المستبدلة] + [فهرس جديد] + [ذيل جديد]
  فلا يُعاد ضغط/تشفير أي ملف لم يتغيّر، وكل إزاحاته تبقى صالحة.
  الملفات المستبدلة تُكتب بدون ضغط وبدون تشفير (مسموح في الصيغة لكل ملف على حدة).
"""

import base64
import hashlib
import os
import struct
import zlib
from collections import OrderedDict

MAGIC = 0x5A6F12E1
_MIN_I32 = -2147483648

# (الاسم، رقم الإصدار المخزّن في الذيل) من الأحدث إلى الأقدم — للكشف بالتجربة
VERSIONS = [("V13", 13), ("V12", 12), ("V11", 11), ("V10", 10), ("V9", 9), ("V8B", 8), ("V8A", 8), ("V7", 7),
            ("V6", 6), ("V5", 5), ("V4", 4), ("V3", 3), ("V2", 2), ("V1", 1)]
_RANK = {n: i for i, (n, _) in enumerate(reversed(VERSIONS))}   # V1 < V2 < … < V13
_FLAT_DIR_MAGIC = 0x50464451    # 'PFDQ' — الدليل المسطّح (V13)
_MAJOR = dict(VERSIONS)


class PakError(ValueError):
    """حزمة تالفة أو صيغة غير مدعومة."""


class PakEncryptedError(PakError):
    """مفتاح AES مطلوب أو غير صحيح."""


# ── أدوات ثنائية ─────────────────────────────────────────────
def _rd_str(buf, pos):
    if pos + 4 > len(buf):
        raise PakError("مقطوع عند قراءة نص")
    (ln,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if ln < 0:
        n = -ln * 2
        if n > len(buf) - pos or n > 1 << 22:
            raise PakError("طول نص غير منطقي")
        s = buf[pos:pos + n].decode("utf-16-le", errors="replace")
        return s.split("\0", 1)[0], pos + n
    if ln > len(buf) - pos or ln > 1 << 22:
        raise PakError("طول نص غير منطقي")
    s = buf[pos:pos + ln].decode("utf-8", errors="replace")
    return s.split("\0", 1)[0], pos + ln


def _wr_str(s: str) -> bytes:
    z = s + "\0"
    if z.isascii():
        return struct.pack("<i", len(z)) + z.encode("ascii")
    e = z.encode("utf-16-le")
    return struct.pack("<i", -(len(e) // 2)) + e


def _wr_str_utf8(s: str) -> bytes:
    """FUtf8String (V12+): الطول موجب دائماً والبايتات UTF-8."""
    z = (s + "\0").encode("utf-8")
    return struct.pack("<i", len(z)) + z


def _fnv64_path(path: str, seed: int) -> int:
    """تجزئة المسار في Path-Hash Index (V11+ بعد إصلاح Fnv64): FNV-1a 64 على UTF-16LE للمسار بأحرف صغيرة."""
    h = (0xCBF29CE484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for b in path.lower().encode("utf-16-le"):
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def _pad16(b: bytes) -> bytes:
    return b + b"\0" * (-len(b) % 16)


def _sha1(b: bytes) -> bytes:
    return hashlib.sha1(b).digest()


# ── AES-256 ECB (مكتبة أي من: pycryptodome / pycryptodomex / cryptography) ──
def parse_aes_key(text) -> bytes:
    """يقبل hex (مع/بدون 0x) أو base64. يرجع 32 بايت."""
    if isinstance(text, (bytes, bytearray)):
        k = bytes(text)
    else:
        t = (text or "").strip().strip('"').strip("'")
        if not t:
            raise PakEncryptedError("المفتاح فارغ")
        h = t[2:] if t.lower().startswith("0x") else t
        try:
            k = bytes.fromhex(h) if len(h) == 64 else base64.b64decode(t, validate=True)
        except Exception:
            raise PakEncryptedError("صيغة المفتاح غير صحيحة (hex من 64 خانة أو base64)")
    if len(k) != 32:
        raise PakEncryptedError(f"المفتاح يجب أن يكون 256 بت (32 بايت)، وجدنا {len(k)}")
    return k


def _aes(key: bytes):
    """يرجع (encrypt_fn, decrypt_fn) لـ AES-256-ECB."""
    for mod in ("Crypto.Cipher.AES", "Cryptodome.Cipher.AES"):
        try:
            AES = __import__(mod, fromlist=["x"])
            c = AES.new(key, AES.MODE_ECB)
            return c.encrypt, c.decrypt
        except ImportError:
            continue
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        def enc(d):
            e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
            return e.update(d) + e.finalize()

        def dec(d):
            e = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
            return e.update(d) + e.finalize()
        return enc, dec
    except ImportError:
        raise PakError("فك التشفير يحتاج مكتبة AES. ثبّتها بالأمر:  pip install pycryptodome")


# ── الضغط ────────────────────────────────────────────────────
_oodle_cache = {}


def _find_oodle(hint, pak_path):
    names = ("oo2core_9_win64.dll", "oo2core_8_win64.dll", "oo2core_7_win64.dll",
             "oo2core_6_win64.dll", "oo2core_5_win64.dll", "oo2core_3_win64.dll",
             "liboo2corelinux64.so.9", "liboo2coremac64.2.9.10.dylib")
    cands = [hint] if hint else []
    d = os.path.dirname(os.path.abspath(pak_path or "."))
    dirs = [os.getcwd()]
    for _ in range(7):
        dirs.append(d)
        for sub in ("", "Engine/Binaries/ThirdParty/Oodle/Win64", "Binaries/Win64"):
            dirs.append(os.path.join(d, sub))
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    for dd in dirs:
        for n in names:
            cands.append(os.path.join(dd, n))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def _oodle_decompress(src: bytes, raw_len: int, hint, pak_path) -> bytes:
    import ctypes
    path = _find_oodle(hint, pak_path)
    if not path:
        raise PakError(
            "هذا الملف مضغوط بـ Oodle. انسخ ملف oo2core_*_win64.dll (من مجلد اللعبة) "
            "بجانب البرنامج أو بجانب ملف الـ pak ثم أعد المحاولة.\n"
            "ألعاب Unreal Engine 5 غالباً تدمج Oodle داخل ملف exe ولا ترفق الملف — "
            "يمكن أخذ oo2core_9_win64.dll من أي لعبة Unreal أخرى مثبّتة.")
    fn = _oodle_cache.get(path)
    if fn is None:
        lib = ctypes.CDLL(path)
        fn = lib.OodleLZ_Decompress
        fn.restype = ctypes.c_ssize_t
        fn.argtypes = [ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_ssize_t,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                       ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_ssize_t, ctypes.c_int]
        _oodle_cache[path] = fn
    out = ctypes.create_string_buffer(raw_len)
    n = fn(src, len(src), out, raw_len, 1, 0, 0, None, 0, None, None, None, 0, 3)
    if n != raw_len:
        raise PakError("فشل فك ضغط Oodle")
    return out.raw


def _decompress(method: str, data: bytes, raw_len: int, hint, pak_path) -> bytes:
    m = (method or "").lower()
    if m == "zlib":
        return zlib.decompress(data)
    if m == "gzip":
        return zlib.decompress(data, 16 + zlib.MAX_WBITS)
    if m == "oodle":
        return _oodle_decompress(data, raw_len, hint, pak_path)
    if m == "lz4":
        try:
            import lz4.block as lb
        except ImportError:
            raise PakError("ضغط LZ4 يحتاج:  pip install lz4")
        return lb.decompress(data, uncompressed_size=raw_len)
    if m == "zstd":
        try:
            import zstandard
            return zstandard.ZstdDecompressor().decompress(data, max_output_size=raw_len)
        except ImportError:
            pass
        for mod in ("compression.zstd", "backports.zstd"):   # Python 3.14+ / backport
            try:
                return __import__(mod, fromlist=["x"]).decompress(data)
            except ImportError:
                continue
        raise PakError("ضغط Zstd يحتاج:  pip install zstandard")
    raise PakError(f"طريقة ضغط غير مدعومة: {method or '؟'}")


# ── مدخل ملف ─────────────────────────────────────────────────
class PakEntry:
    __slots__ = ("path", "offset", "compressed", "uncompressed", "slot", "timestamp",
                 "hash", "blocks", "flags", "block_size", "enc_raw", "loc", "new_data")

    def __init__(self):
        self.path = ""
        self.offset = 0
        self.compressed = 0
        self.uncompressed = 0
        self.slot = None            # None = بلا ضغط، وإلا فهرس في جدول الضغط
        self.timestamp = 0
        self.hash = b"\0" * 20
        self.blocks = None          # [(start, end)]
        self.flags = 0
        self.block_size = 0
        self.enc_raw = None         # بايتات المدخل المرمّز الأصلية (V10+)
        self.loc = None             # موضعه في الفهرس الأصلي (V10+)
        self.new_data = None        # محتوى بديل عند إعادة البناء

    @property
    def encrypted(self):
        return bool(self.flags & 1)

    @property
    def deleted(self):
        return bool((self.flags >> 1) & 1)


class PakFile:
    """حزمة pak مقروءة. لا تُبقي بيانات الملفات في الذاكرة (فهرس فقط)."""

    def __init__(self):
        self.path = ""
        self.version = "V11"
        self.major = 11
        self.mount_point = ""
        self.encrypted_index = False
        self.key_guid = b"\0" * 16
        self.frozen = 0
        self.names_raw = b""
        self.compression = []       # أسماء طرق الضغط حسب الفهرس
        self.index_offset = 0
        self.index_size = 0
        self.data_end = 0           # نهاية منطقة بيانات الملفات
        self.path_hash_seed = 0
        self.has_phi = False
        self.phi = []               # [(hash, loc)]
        self.fdi = []               # [(dir, [(file, loc)])]
        self.nonenc_count = 0
        self.flat_dir = False       # V13: الدليل كان مسطّحاً
        self.phi_regen = False      # يُعاد توليد Path-Hash Index عند إعادة البناء
        self.entries = OrderedDict()
        self._key = None
        self.oodle_hint = None

    # ── مساعدات الإصدار ──────────────────────────────────────
    def _ge(self, name):
        return _RANK[self.version] >= _RANK[name]

    @staticmethod
    def _footer_size(name, major):
        s = 4 + 4 + 8 + 8 + 20
        if major >= 7: s += 16
        if major >= 4: s += 1
        if major == 9: s += 1
        if _RANK[name] >= _RANK["V8A"]: s += 128
        if _RANK[name] >= _RANK["V8B"]: s += 32
        return s

    # ── فتح ─────────────────────────────────────────────────
    @classmethod
    def open(cls, path, key=None, oodle=None):
        self = cls()
        self.path = path
        self.oodle_hint = oodle
        self._key = parse_aes_key(key) if key else None
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            self._read_footer(f, size)
            self._read_index(f, size)
        return self

    def _parse_footer_bytes(self, b: bytes, fstart: int, size: int):
        """يفحص مرشحي FPakInfo داخل شريحة بايتات؛ يرجع False إن لم يطابق MAGIC/version."""
        for name, major in VERSIONS:
            fs = self._footer_size(name, major)
            if len(b) < fs:
                continue
            off = len(b) - fs
            p = off
            uuid = b"\0" * 16
            if major >= 7:
                uuid, p = b[p:p + 16], p + 16
            enc = 0
            if major >= 4:
                enc, p = b[p], p + 1
            magic, ver = struct.unpack_from("<II", b, p)
            if magic != MAGIC or ver != major:
                continue
            p += 8
            io_, is_ = struct.unpack_from("<QQ", b, p)
            p += 16
            h = b[p:p + 20]
            p += 20
            frozen = 0
            if major == 9:
                frozen, p = b[p], p + 1
            n_names = 0 if _RANK[name] < _RANK["V8A"] else (4 if name == "V8A" else 5)
            names_raw = b[p:p + 32 * n_names]
            actual_start = fstart + off
            if io_ + is_ > actual_start and size >= fs and actual_start == size - fs:
                pass  # سيُبلغ أدناه «موضع الفهرس خارج الملف»
            elif io_ + is_ > actual_start:
                continue
            self.version, self.major = name, major
            self.key_guid, self.encrypted_index = uuid, bool(enc)
            self.index_offset, self.index_size, self.index_hash = io_, is_, h
            self.frozen, self.names_raw = frozen, names_raw
            if major >= 8:
                self.compression = [names_raw[i * 32:(i + 1) * 32].split(b"\0", 1)[0].decode("ascii", "ignore")
                                    for i in range(n_names)]
            else:
                self.compression = ["Zlib", "Gzip", "Oodle"]
            if frozen:
                raise PakError("الحزمة بفهرس مجمّد (Frozen Index) غير مدعومة.")
            if io_ + is_ > actual_start:
                raise PakError("موضع الفهرس خارج الملف — الحزمة تالفة.")
            return True
        return False

    def _read_footer(self, f, size):
        max_fs = max(self._footer_size(n, m) for n, m in VERSIONS)
        tail_read = min(size, max_fs)
        if tail_read > 0:
            f.seek(size - tail_read)
            tail_end = f.read(tail_read)
            if self._parse_footer_bytes(tail_end, size - tail_read, size):
                return

        # احتياط: حزم Unreal التي أُلحق بنهايتها حشو/توقيع/بيانات إضافية بعد ذيل FPakInfo (ضمن آخر 64 KB)
        scan_len = min(size, 65536)
        if scan_len > 0:
            scan_start = size - scan_len
            f.seek(scan_start)
            buf = f.read(scan_len)
            magic_bytes = struct.pack("<I", MAGIC)
            pos = len(buf)
            while True:
                mpos = buf.rfind(magic_bytes, 0, pos)
                if mpos < 0:
                    break
                for name, major in VERSIONS:
                    delta = (16 if major >= 7 else 0) + (1 if major >= 4 else 0)
                    fs = self._footer_size(name, major)
                    cand_start = mpos - delta
                    cand_end = cand_start + fs
                    if cand_start < 0 or cand_end > len(buf):
                        continue
                    ver = struct.unpack_from("<I", buf, mpos + 4)[0]
                    if ver != major:
                        continue
                    if self._parse_footer_bytes(buf[cand_start:cand_end], scan_start + cand_start, size):
                        return
                # كشف إصدار Unreal أحدث (مثلاً V14+) برسالة واضحة بدل «ليست حزمة pak صالحة»
                if mpos + 8 <= len(buf):
                    ver = struct.unpack_from("<I", buf, mpos + 4)[0]
                    if 13 < ver <= 30:
                        raise PakError(f"إصدار حزمة Unreal Pak (V{ver}) أحدث من الإصدارات المدعومة حالياً (V1–V13).")
                pos = mpos
        raise PakError("ليست حزمة pak صالحة (لم يُعثر على ترويسة Unreal Pak).")

    @classmethod
    def looks_like_unreal_pak(cls, path: str) -> bool:
        """هل يحمل الملف توقيع Unreal Pak (V1–V13 أو ذيل متأخر ضمن آخر 64 KB)؟"""
        try:
            with open(path, "rb") as f:
                size = f.seek(0, 2)
                if size < 44:
                    return False
                scan_len = min(size, 65536)
                f.seek(size - scan_len)
                buf = f.read(scan_len)
        except OSError:
            return False
        magic_bytes = struct.pack("<I", MAGIC)
        if magic_bytes not in buf:
            return False
        # التحقق أن التوقيع يتبع بنية FPakInfo لإصدار معروف (أو إصدار أحدث 14..30 ليُعطي رسالة واضحة)
        probe = cls()
        pos = len(buf)
        scan_start = size - scan_len
        while True:
            mpos = buf.rfind(magic_bytes, 0, pos)
            if mpos < 0:
                return False
            if mpos + 8 <= len(buf):
                ver = struct.unpack_from("<I", buf, mpos + 4)[0]
                if 13 < ver <= 30:
                    return True
                for name, major in VERSIONS:
                    if ver != major:
                        continue
                    delta = (16 if major >= 7 else 0) + (1 if major >= 4 else 0)
                    fs = probe._footer_size(name, major)
                    cand_start = mpos - delta
                    cand_end = cand_start + fs
                    if 0 <= cand_start and cand_end <= len(buf):
                        io_, is_ = struct.unpack_from("<QQ", buf, mpos + 8)
                        if io_ + is_ <= scan_start + cand_start or cand_end == len(buf):
                            return True
            pos = mpos

    @staticmethod
    def inspect_non_unreal_magic(path: str):
        """يعرّف نوع حاوية .pak غير Unreal إن كان معروفاً من ترويستها، وإلا None."""
        try:
            with open(path, "rb") as f:
                head = f.read(16)
        except OSError:
            return None
        if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            return "أرشيف ZIP (مثل CryEngine / Kingdom Come / Godot)"
        if head.startswith(b"PACK"):
            return "حزمة Quake / Half-Life (PACK)"
        if head.startswith(b"KPKA"):
            return "حزمة Capcom RE Engine (KPKA)"
        if head.startswith(b"SBVJ01"):
            return "حزمة Starbound (SBVJ01)"
        if head.startswith(b"GDPC"):
            return "حزمة Godot PCK (GDPC)"
        if len(head) >= 8 and head[:4] in (b"\x04\x00\x00\x00", b"\x05\x00\x00\x00"):
            cnt = struct.unpack_from("<I", head, 4)[0]
            if 0 < cnt < 500000:
                return "حزمة Chromium / Electron / NW.js (.pak)"
        return None

    def _decrypt(self, data: bytes) -> bytes:
        if self._key is None:
            raise PakEncryptedError("الحزمة مشفّرة — أدخل مفتاح AES.")
        if len(data) % 16:
            raise PakError("حجم البيانات المشفّرة غير مضاعف لـ 16.")
        return _aes(self._key)[1](data)

    # ── الإدخالات ────────────────────────────────────────────
    def _ci_size(self):
        return 1 if self.version == "V8A" else 4

    def header_size(self, slot, nblocks):
        s = 24 + self._ci_size() + (8 if self.major == 1 else 0) + 20
        if self.major >= 3:
            if slot is not None:
                s += 4 + 16 * nblocks
            s += 1 + 4
        return s

    def _read_entry(self, b, p):
        e = PakEntry()
        e.offset, e.compressed, e.uncompressed = struct.unpack_from("<QQQ", b, p)
        p += 24
        if self._ci_size() == 1:
            c, p = b[p], p + 1
        else:
            (c,), p = struct.unpack_from("<I", b, p), p + 4
        e.slot = None if c == 0 else c - 1
        if self.major == 1:
            (e.timestamp,), p = struct.unpack_from("<Q", b, p), p + 8
        e.hash, p = b[p:p + 20], p + 20
        if self.major >= 3:
            if e.slot is not None:
                (n,), p = struct.unpack_from("<I", b, p), p + 4
                if n > 1 << 20:
                    raise PakError("عدد كتل الضغط غير منطقي")
                e.blocks = [struct.unpack_from("<QQ", b, p + 16 * i) for i in range(n)]
                p += 16 * n
            e.flags, p = b[p], p + 1
            (e.block_size,), p = struct.unpack_from("<I", b, p), p + 4
        return e, p

    def _write_entry(self, e, location_index: bool) -> bytes:
        o = struct.pack("<QQQ", e.offset if location_index else 0, e.compressed, e.uncompressed)
        c = 0 if e.slot is None else e.slot + 1
        o += struct.pack("<B", c) if self._ci_size() == 1 else struct.pack("<I", c)
        if self.major == 1:
            o += struct.pack("<Q", e.timestamp or 0)
        o += e.hash
        if self.major >= 3:
            if e.slot is not None:
                o += struct.pack("<I", len(e.blocks or []))
                for s, en in (e.blocks or []):
                    o += struct.pack("<QQ", s, en)
            o += struct.pack("<B", e.flags) + struct.pack("<I", e.block_size)
        return o

    def _decode_encoded(self, b, p):
        start = p
        (bits,), p = struct.unpack_from("<I", b, p), p + 4
        c = (bits >> 23) & 0x3F
        e = PakEntry()
        e.slot = None if c == 0 else c - 1
        enc = bool(bits & (1 << 22))
        nblocks = (bits >> 6) & 0xFFFF
        bs = bits & 0x3F
        if bs == 0x3F:
            (bs,), p = struct.unpack_from("<I", b, p), p + 4
        else:
            bs <<= 11
        e.block_size = bs

        def var(bit, p):
            if bits & (1 << bit):
                return struct.unpack_from("<I", b, p)[0], p + 4
            return struct.unpack_from("<Q", b, p)[0], p + 8
        e.offset, p = var(31, p)
        e.uncompressed, p = var(30, p)
        if e.slot is None:
            e.compressed = e.uncompressed
        else:
            e.compressed, p = var(29, p)
        base = self.header_size(e.slot, nblocks)
        if nblocks == 1 and not enc:
            e.blocks = [(base, base + e.compressed)]
        elif nblocks > 0:
            idx, blocks = base, []
            for _ in range(nblocks):
                (sz,), p = struct.unpack_from("<I", b, p), p + 4
                blocks.append((idx, idx + sz))
                idx += (sz + 15) & ~15 if enc else sz
            e.blocks = blocks
        e.flags = 1 if enc else 0
        e.enc_raw = bytes(b[start:p])
        return e, p

    @staticmethod
    def encode_plain_entry(offset: int, size: int, encrypted: bool = False) -> bytes:
        """مدخل مرمّز لملف بلا ضغط (للإدخالات المستبدلة في V10+)."""
        bits = (1 << 22) if encrypted else 0
        if size <= 0xFFFFFFFF: bits |= 1 << 30
        if offset <= 0xFFFFFFFF: bits |= 1 << 31
        bits |= 1 << 29
        o = struct.pack("<I", bits)
        o += struct.pack("<I", offset) if offset <= 0xFFFFFFFF else struct.pack("<Q", offset)
        o += struct.pack("<I", size) if size <= 0xFFFFFFFF else struct.pack("<Q", size)
        return o

    # ── الفهرس ───────────────────────────────────────────────
    def _read_index(self, f, size):
        f.seek(self.index_offset)
        raw = f.read(self.index_size)
        try:
            idx = self._decrypt(raw) if self.encrypted_index else raw
            self._parse_index(f, idx, size)
        except PakEncryptedError:
            raise
        except (PakError, struct.error, IndexError, UnicodeError) as exc:
            if self.encrypted_index:
                raise PakEncryptedError("مفتاح AES غير صحيح (تعذّرت قراءة الفهرس).") from exc
            raise PakError(f"فهرس الحزمة تالف: {exc}") from exc

    def _read_secondary(self, f, off, sz):
        f.seek(off)
        d = f.read(sz)
        return self._decrypt(d) if self.encrypted_index else d

    def _parse_index(self, f, b, size):
        mp, p = _rd_str(b, 0)
        self.mount_point = mp
        (count,), p = struct.unpack_from("<I", b, p), p + 4
        if count > 50_000_000:
            raise PakError("عدد الملفات غير منطقي")
        if self.major < 10:
            for _ in range(count):
                name, p = _rd_str(b, p)
                e, p = self._read_entry(b, p)
                e.path = name
                self.entries[name] = e
            self.data_end = self.index_offset
            return
        (self.path_hash_seed,), p = struct.unpack_from("<Q", b, p), p + 8
        (has_phi,), p = struct.unpack_from("<I", b, p), p + 4
        phi_off = phi_sz = fdi_off = fdi_sz = None
        if has_phi:
            phi_off, phi_sz = struct.unpack_from("<QQ", b, p)
            p += 16 + 20
        (has_fdi,), p = struct.unpack_from("<I", b, p), p + 4
        if has_fdi:
            fdi_off, fdi_sz = struct.unpack_from("<QQ", b, p)
            p += 16 + 20
        (esz,), p = struct.unpack_from("<I", b, p), p + 4
        blob = b[p:p + esz]
        p += esz
        (nn,), p = struct.unpack_from("<I", b, p), p + 4
        nonenc = []
        for _ in range(nn):
            e, p = self._read_entry(b, p)
            nonenc.append(e)
        self.nonenc_count = nn
        self.has_phi = bool(has_phi)
        self.phi_regen = False
        if has_phi:
            d = self._read_secondary(f, phi_off, phi_sz)
            (n,) = struct.unpack_from("<I", d, 0)
            if 4 + 12 * n <= len(d):
                self.phi = [struct.unpack_from("<Qi", d, 4 + 12 * i) for i in range(n)]
            elif self.major >= 13:
                self.phi_regen = True        # بنية غير معروفة: تُولَّد من جديد عند إعادة البناء
            else:
                raise PakError("Path-Hash Index مقطوع")
        if not has_fdi:
            raise PakError("الحزمة بلا Full Directory Index — لا يمكن معرفة أسماء الملفات.")
        d = self._read_secondary(f, fdi_off, fdi_sz)
        if self.major >= 13 and len(d) >= 4 and struct.unpack_from("<I", d, 0)[0] == _FLAT_DIR_MAGIC:
            self.flat_dir = True
            self.phi_regen = self.phi_regen or self.has_phi
            dirs = self._parse_flat_dir(d)
        else:
            dirs = self._iter_classic_dir(d)
        for dname, files in dirs:
            for fname, loc in files:
                if loc == _MIN_I32:
                    continue
                if loc >= 0:
                    e, _end = self._decode_encoded(blob, loc)
                else:
                    e = nonenc[-loc - 1]
                e = _clone_entry(e)
                e.loc = loc
                e.path = (dname[1:] if dname.startswith("/") else dname) + fname
                self.entries[e.path] = e
            self.fdi.append((dname, files))
        starts = [x for x in (self.index_offset, phi_off, fdi_off) if x is not None]
        self.data_end = min(starts)

    @staticmethod
    def _iter_classic_dir(d):
        """FDI التقليدي: [عدد] ثم لكل دليل: اسم + [عدد] + (اسم ملف، موضع)."""
        (nd,), q = struct.unpack_from("<I", d, 0), 4
        out = []
        for _ in range(nd):
            dname, q = _rd_str(d, q)
            (nf,), q = struct.unpack_from("<I", d, q), q + 4
            files = []
            for _ in range(nf):
                fname, q = _rd_str(d, q)
                (loc,), q = struct.unpack_from("<i", d, q), q + 4
                files.append((fname, loc))
            out.append((dname, files))
        return out

    @staticmethod
    def _parse_flat_dir(d):
        """FPakFlatDirectoryIndex (V13) — كما يقرؤه CUE4Parse."""
        (_magic, nd, nf, restart, dir_bytes, file_bytes, nph, _pad) = struct.unpack_from("<8i", d, 0)
        if min(nd, nf, dir_bytes, file_bytes, nph) < 0 or restart <= 0:
            raise PakError("دليل مسطّح تالف")
        q = 32
        anchors = (nd + restart - 1) // restart
        q += nph * 8 + nph * 4 + (anchors + 1) * 4          # جداول التسريع — لا نحتاجها
        def arr(n):
            nonlocal q
            v = struct.unpack_from(f"<{n}i", d, q)
            q += 4 * n
            return v
        dir_start = arr(nd + 1)
        name_off = arr(nf + 1)
        locs = arr(nf)
        dir_blob = d[q:q + dir_bytes]; q += dir_bytes
        file_blob = d[q:q + file_bytes]
        if len(file_blob) != file_bytes:
            raise PakError("دليل مسطّح مقطوع")
        out, name, p = [], b"", 0
        for i in range(nd):
            shared, suffix = struct.unpack_from("<ii", dir_blob, p)
            p += 8
            name = name[:shared] + dir_blob[p:p + suffix]
            p += suffix
            files = []
            for g in range(dir_start[i], dir_start[i + 1]):
                fn = file_blob[name_off[g]:name_off[g + 1]].decode("utf-8", "replace")
                files.append((fn, locs[g]))
            out.append((name.decode("utf-8", "replace"), files))
        return out

    @property
    def out_major(self) -> int:
        """إصدار الحزمة الناتجة عند إعادة البناء: V13 تُكتب بصيغة V12 (الدليل التقليدي)."""
        return 12 if self.major >= 13 else self.major

    # ── قراءة ملف ────────────────────────────────────────────
    def read_entry(self, f, e: PakEntry) -> bytes:
        hs = self.header_size(e.slot, len(e.blocks or []))
        data_off = e.offset + hs
        f.seek(data_off)
        n = (e.compressed + 15) & ~15 if e.encrypted else e.compressed
        data = f.read(n)
        if len(data) != n:
            raise PakError(f"بيانات الملف «{e.path}» مقطوعة.")
        if e.encrypted:
            data = self._decrypt(data)[:e.compressed]
        if e.slot is None:
            return data[:e.uncompressed] if e.uncompressed <= len(data) else data
        try:
            method = self.compression[e.slot]
        except IndexError:
            raise PakError("فهرس ضغط غير معروف")
        if not e.blocks:
            return _decompress(method, data, e.uncompressed, self.oodle_hint, self.path)
        out = bytearray()
        shift = (data_off - e.offset) if self.major >= 5 else data_off
        remaining = e.uncompressed
        for s, en in e.blocks:
            chunk = data[s - shift:en - shift]
            raw_len = min(e.block_size or remaining, remaining) if len(e.blocks) > 1 else e.uncompressed
            out += _decompress(method, chunk, raw_len, self.oodle_hint, self.path)
            remaining -= raw_len
        return bytes(out)

    # ── إعادة البناء ─────────────────────────────────────────
    def rebuild(self, dst: str, replacements: dict, encrypt_new: bool = False,
                encrypt_index=None):
        """يكتب حزمة جديدة في dst مع استبدال {path: bytes}. المصدر لا يُعدَّل."""
        if os.path.abspath(dst) == os.path.abspath(self.path):
            raise PakError("لا يمكن الكتابة فوق الحزمة المصدر مباشرة.")
        for p in replacements:
            if p not in self.entries:
                raise PakError(f"الملف غير موجود في الحزمة: {p}")
        if encrypt_index is not None:          # للاختبار: فرض/إلغاء تشفير الفهرس
            self.encrypted_index = bool(encrypt_index)
        enc_fn = None
        if self.encrypted_index or encrypt_new:
            if self._key is None:
                raise PakEncryptedError("إعادة البناء تحتاج مفتاح AES.")
            enc_fn = _aes(self._key)[0]
        news = {}

        with open(self.path, "rb") as src, open(dst, "wb") as out:
            # 1) البيانات الأصلية حرفياً
            src.seek(0)
            left = self.data_end
            while left > 0:
                chunk = src.read(min(left, 1 << 22))
                if not chunk:
                    raise PakError("الحزمة المصدر مقطوعة.")
                out.write(chunk)
                left -= len(chunk)
            pos = self.data_end

            # 2) سجلات الملفات المستبدلة (بلا ضغط ولا تشفير)
            for path, data in replacements.items():
                e = self.entries[path]
                n = PakEntry()
                n.path = path
                n.offset = pos
                n.compressed = n.uncompressed = len(data)
                n.slot = None
                n.timestamp = e.timestamp
                n.hash = _sha1(data)
                n.blocks = None
                n.flags = (e.flags & ~1) | (1 if encrypt_new else 0)   # التشفير اختياري (الافتراضي: بدون)
                n.block_size = 0
                rec = self._write_entry(n, location_index=False)
                rec += enc_fn(_pad16(data)) if encrypt_new else data
                out.write(rec)
                pos += len(rec)
                n.loc = e.loc
                news[path] = n

            new_entries = news
            # 3) الفهرس
            if self.major < 10:
                index_buf = self._index_old(new_entries)
                secondary = b""
                stored = _pad16(index_buf) if self.encrypted_index else index_buf
                if self.encrypted_index:
                    stored = enc_fn(stored)
            else:
                stored, secondary = self._index_new(new_entries, pos, enc_fn)
            index_offset = pos
            out.write(stored)
            out.write(secondary)
            # 4) الذيل
            out.write(self._footer(index_offset, len(stored), _sha1(stored)))

    def _index_old(self, new_entries):
        b = bytearray(_wr_str(self.mount_point) + struct.pack("<I", len(self.entries)))
        for path, e in self.entries.items():
            b += _wr_str(path) + self._write_entry(new_entries.get(path, e), location_index=True)
        return bytes(b)

    def _index_new(self, new_entries, index_offset, enc_fn):
        # المدخلات المرمّزة: الأصلية الموجودة بترتيب موضعها، ثم الجديدة
        enc_list = [e for e in self.entries.values()
                    if e.path not in new_entries and e.loc is not None and e.loc >= 0]
        enc_list.sort(key=lambda e: e.loc)
        raw_list = [e for e in self.entries.values()
                    if e.path not in new_entries and e.loc is not None and e.loc < 0 and e.loc != _MIN_I32]
        raw_list.sort(key=lambda e: -e.loc - 1)

        blob = bytearray()
        new_loc = {}                     # path → موضع جديد
        old2new = {}                     # موضع قديم → جديد (لجدول PHI)
        for e in enc_list:
            new_loc[e.path] = len(blob)
            old2new.setdefault(e.loc, len(blob))
            blob += e.enc_raw
        for path, n in new_entries.items():
            new_loc[path] = len(blob)
            old = self.entries[path].loc
            if old is not None:
                old2new[old] = len(blob)
            blob += self.encode_plain_entry(n.offset, n.compressed, n.encrypted)
        nonenc = bytearray()
        for i, e in enumerate(raw_list):
            new_loc[e.path] = -(i + 1)
            old2new.setdefault(e.loc, -(i + 1))
            nonenc += self._write_entry(e, location_index=True)

        # Full Directory Index بنفس ترتيب الأصل وأسمائه
        wstr = _wr_str_utf8 if self.out_major >= 12 else _wr_str
        fdi = bytearray(struct.pack("<I", len(self.fdi)))
        for dname, files in self.fdi:
            fdi += wstr(dname) + struct.pack("<I", len(files))
            for fname, loc in files:
                if loc == _MIN_I32:
                    nl = loc
                else:
                    full = (dname[1:] if dname.startswith("/") else dname) + fname
                    nl = new_loc.get(full, old2new.get(loc, loc))
                fdi += wstr(fname) + struct.pack("<i", nl)
        phi = bytearray()
        if self.has_phi and self.phi_regen:
            # V13 → V12: Path-Hash Index بالصيغة التقليدية من المسارات نفسها
            rows = []
            for dname, files in self.fdi:
                for fname, loc in files:
                    if loc == _MIN_I32:
                        continue
                    full = (dname[1:] if dname.startswith("/") else dname) + fname
                    rows.append((_fnv64_path(full, self.path_hash_seed), new_loc.get(full, old2new.get(loc, loc))))
            phi += struct.pack("<I", len(rows))
            for h, loc in rows:
                phi += struct.pack("<Qi", h, loc)
            phi += struct.pack("<I", 0)
        elif self.has_phi:
            phi += struct.pack("<I", len(self.phi))
            for h, loc in self.phi:
                phi += struct.pack("<Qi", h, old2new.get(loc, loc))
            phi += struct.pack("<I", 0)
        fdi, phi, nonenc = bytes(fdi), bytes(phi), bytes(nonenc)
        if self.encrypted_index:
            phi = enc_fn(_pad16(phi)) if phi else phi
            fdi = enc_fn(_pad16(fdi))

        mp = _wr_str(self.mount_point)
        hdr_len = len(mp) + 4 + 8 + 4 + (36 if self.has_phi else 0) + 4 + 36 + 4 + len(blob) + 4 + len(nonenc)
        stored_len = (hdr_len + 15) & ~15 if self.encrypted_index else hdr_len
        phi_off = index_offset + stored_len
        fdi_off = phi_off + len(phi)
        prim = mp + struct.pack("<IQ", len(self.entries), self.path_hash_seed)
        prim += struct.pack("<I", 1 if self.has_phi else 0)
        if self.has_phi:
            prim += struct.pack("<QQ", phi_off, len(phi)) + _sha1(phi)
        prim += struct.pack("<I", 1) + struct.pack("<QQ", fdi_off, len(fdi)) + _sha1(fdi)
        prim += struct.pack("<I", len(blob)) + bytes(blob)
        prim += struct.pack("<I", len(raw_list)) + nonenc
        assert len(prim) == hdr_len, (len(prim), hdr_len)
        if self.encrypted_index:
            prim = enc_fn(_pad16(prim))
        return prim, phi + fdi

    def _footer(self, index_offset, index_size, index_hash) -> bytes:
        f = b""
        if self.major >= 7:
            f += self.key_guid
        if self.major >= 4:
            f += struct.pack("<B", 1 if self.encrypted_index else 0)
        f += struct.pack("<II", MAGIC, self.out_major)
        f += struct.pack("<QQ", index_offset, index_size) + index_hash
        if self.major == 9:
            f += struct.pack("<B", 0)
        f += self.names_raw
        return f


def _clone_entry(e: PakEntry) -> PakEntry:
    n = PakEntry()
    for s in PakEntry.__slots__:
        setattr(n, s, getattr(e, s))
    return n

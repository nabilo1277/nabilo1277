# -*- coding: utf-8 -*-
"""
«ثنائي بالمثال» — جداول النصوص داخل الملفات الثنائية البسيطة. بلا Qt.

المستخدم يكتب جملة (أو جزءاً منها) يراها في اللعبة؛ البرنامج يجدها في الملف ويستنتج
كيف تُخزَّن النصوص، ثم يجد كل النصوص المخزّنة بالطريقة نفسها:

  البادئة (طول النص قبله):  u8 · u16 · u32 (LE/BE) · varint (.NET BinaryWriter / C#)
  وحدة الطول:               بايتات · أو حروف UTF-16
  الترميز:                  UTF-8 · UTF-16 LE/BE
  منتهٍ بصفر:               الطول يشمل الصفر الأخير أم لا (FString في Unreal يشمله)
  أو بلا بادئة:             نص منتهٍ بصفر (C string) — يُكتب في مكانه فقط

الحفظ:
  • بادئة طول ⇒ يُعاد بناء الملف وتُحدَّث البادئة بطول الترجمة (يتغيّر حجم الملف).
  • «لا تغيّر حجم الملف» أو نص منتهٍ بصفر ⇒ الترجمة في المكان نفسه، والفارق يُملأ
    (مسافات أو أصفار)، والأطول من مكانه يُرفض بقائمة واضحة.
  • بعد البناء يُعاد مسح الناتج والتحقق من كل نص قبل الكتابة.

حدود صريحة: الملفات المضغوطة أو المشفّرة لا نصوص مقروءة فيها أصلاً؛ والملفات التي
فيها جدول مواضع (offsets) منفصل قد تتعطّل إن تغيّر حجمها — لهذا خيار «لا تغيّر الحجم».
"""
from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
import re
import struct
from typing import List, Optional

from file_handlers.base_handler import FileHandler

BINARY_TYPE = "binary_strings"
PREFIXES = ("u8", "u16le", "u16be", "u32le", "u32be", "varint", "nul")
ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be")
# اللاتيني معزول (LRI…PDI) حتى لا يقلب ترتيب الجملة العربية في واجهة اتجاهها LTR
_L = "\u2066{}\u2069".format
PREFIX_LABELS = {"u8": "بايت واحد", "u16le": "رقم 16-بت " + _L("LE"), "u16be": "رقم 16-بت " + _L("BE"),
                 "u32le": "رقم 32-بت " + _L("LE"), "u32be": "رقم 32-بت " + _L("BE"),
                 "varint": "طول متغيّر " + _L(".NET/C#"), "nul": "بلا طول — منتهٍ بصفر"}
ENC_LABELS = {"utf-8": _L("UTF-8"), "utf-16-le": _L("UTF-16 LE"), "utf-16-be": _L("UTF-16 BE")}
_MAX_LEN = 1 << 16
_MAX_SCAN = 256 * 1024 * 1024
_DETECT_BYTES = 2 * 1024 * 1024
_RANK_WINDOW = 1024 * 1024


def sig_ok_for_binary(data: bytes) -> bool:
    """النمط الثنائي لا يُطبَّق على ملف نصّي (لا NUL في بدايته، أو UTF-16 بـ BOM)."""
    head = data[:8192]
    return b"\x00" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff")
_LETTER = re.compile(r"[^\W\d_]")
_BAD_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd\ue000-\uf8ff]")

# مقاطع «نصية» محتملة: لتسريع المسح (لا نجرّب كل بايت في الملف)
_RUN = {
    "utf-8": re.compile(rb"(?:[\x09\x0a\x0d\x20-\x7e]|[\xc2-\xf4][\x80-\xbf]{1,3})+"),
    "utf-16-le": re.compile(rb"(?:[\x09\x0a\x0d\x20-\x7e\xa0-\xff]\x00|[\x00-\xff][\x04\x05\x06\x20\x30\x4e-\x9f\xac-\xd7\xfe\xff])+"),
    "utf-16-be": re.compile(rb"(?:\x00[\x09\x0a\x0d\x20-\x7e\xa0-\xff]|[\x04\x05\x06\x20\x30\x4e-\x9f\xac-\xd7\xfe\xff][\x00-\xff])+"),
}


def unit_of(enc: str) -> int:
    return 2 if enc.startswith("utf-16") else 1


class Fmt:
    """طريقة تخزين النص: بادئة + ترميز + وحدة الطول + صفر ضمن الطول."""
    __slots__ = ("prefix", "enc", "chars", "z")

    def __init__(self, prefix="u16le", enc="utf-8", chars=False, z=False):
        self.prefix, self.enc, self.chars, self.z = prefix, enc, bool(chars), bool(z)

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        p = d.get("prefix", "u16le")
        e = d.get("encoding", "utf-8")
        if p not in PREFIXES or e not in ENCODINGS:
            raise ValueError("صيغة نصوص ثنائية غير معروفة")
        return cls(p, e, d.get("unit") == "chars", d.get("z", False))

    def to_dict(self):
        return {"prefix": self.prefix, "encoding": self.enc,
                "unit": "chars" if self.chars else "bytes", "z": self.z}

    def key(self):
        return (self.prefix, self.enc, self.chars, self.z)

    def label(self):
        """وصف عربي؛ ملفوف بعزل RTL (RLI…PDI) ليُقرأ من اليمين داخل واجهة LTR."""
        if self.prefix == "nul":
            t = "{} · {}".format(PREFIX_LABELS["nul"], ENC_LABELS[self.enc])
        else:
            t = "الطول قبل النص: {} بعدد {} · {}{}".format(
                PREFIX_LABELS[self.prefix], "الحروف" if self.chars else "البايتات", ENC_LABELS[self.enc],
                " · يشمل الصفر الأخير" if self.z else "")
        return "\u2067" + t + "\u2069"

    # ── البادئة ──
    def psize(self, data, s) -> Optional[int]:
        """حجم البادئة المنتهية عند s (varint: يُبحث للخلف)."""
        p = self.prefix
        if p == "nul":
            return 0
        if p == "varint":
            for n in (1, 2, 3):
                if s - n < 0:
                    return None
                b = data[s - n:s]
                if all(x & 0x80 for x in b[:-1]) and not (b[-1] & 0x80):
                    if n == 1 or (s - n - 1 < 0 or not (data[s - n - 1] & 0x80)):
                        return n
            return None
        return {"u8": 1, "u16le": 2, "u16be": 2, "u32le": 4, "u32be": 4}[p]

    def read_len(self, data, s) -> Optional[int]:
        n = self.psize(data, s)
        if not n or s - n < 0:
            return None
        b = data[s - n:s]
        p = self.prefix
        if p == "u8":
            return b[0]
        if p == "u16le":
            return struct.unpack("<H", b)[0]
        if p == "u16be":
            return struct.unpack(">H", b)[0]
        if p == "u32le":
            return struct.unpack("<I", b)[0]
        if p == "u32be":
            return struct.unpack(">I", b)[0]
        v, shift = 0, 0
        for x in b:
            v |= (x & 0x7F) << shift
            shift += 7
        return v

    def write_len(self, n: int) -> bytes:
        p = self.prefix
        lim = {"u8": 0xFF, "u16le": 0xFFFF, "u16be": 0xFFFF}.get(p, 0xFFFFFFFF)
        if n > lim:
            raise ValueError("الطول {} أكبر مما تحمله البادئة".format(n))
        if p == "u8":
            return bytes([n])
        if p == "u16le":
            return struct.pack("<H", n)
        if p == "u16be":
            return struct.pack(">H", n)
        if p == "u32le":
            return struct.pack("<I", n)
        if p == "u32be":
            return struct.pack(">I", n)
        out = bytearray()
        while True:
            b = n & 0x7F
            n >>= 7
            out.append(b | (0x80 if n else 0))
            if not n:
                return bytes(out)

    def str_end(self, data, s) -> Optional[int]:
        u = unit_of(self.enc)
        if self.prefix == "nul":
            z = b"\x00" * u
            e = s
            while e + u <= len(data) and data[e:e + u] != z:
                e += u
                if e - s > _MAX_LEN:
                    return None
            return e if e + u <= len(data) else None
        L = self.read_len(data, s)
        if L is None or L <= 0 or L > _MAX_LEN:
            return None
        nbytes = L * (u if self.chars else 1)
        if nbytes % u:
            return None
        e = s + nbytes
        return e if e <= len(data) else None

    def text_span(self, data, s, e):
        """(النص، نهاية النص بلا الصفر) — None إن لم يكن نصاً سليماً."""
        u = unit_of(self.enc)
        te = e
        if self.z:
            if e - s < u or data[e - u:e] != b"\x00" * u:
                return None
            te = e - u
        try:
            t = data[s:te].decode(self.enc)
        except UnicodeDecodeError:
            return None
        if not t or _BAD_CHARS.search(t):
            return None
        return t, te

    def encode(self, text: str) -> bytes:
        b = text.encode(self.enc)
        return b + (b"\x00" * unit_of(self.enc) if self.z else b"")


class Item:
    __slots__ = ("ps", "s", "te", "e", "text")

    def __init__(self, ps, s, te, e, text):
        self.ps, self.s, self.te, self.e, self.text = ps, s, te, e, text   # بداية البادئة · النص · نهايته · نهاية الحقل


# كتل يونيكود الشائعة في نصوص الألعاب — غيرها (CJK Ext-A، IPA، رموز نادرة…) علامة بيانات عشوائية
_COMMON = ((0x20, 0x7E), (0xA0, 0x24F), (0x370, 0x3FF), (0x400, 0x4FF), (0x590, 0x5FF),
           (0x600, 0x6FF), (0x750, 0x77F), (0xE00, 0xE7F), (0x2000, 0x206F), (0x20A0, 0x20BF),
           (0x2100, 0x215F), (0x2190, 0x21FF), (0x2500, 0x25FF), (0x2600, 0x26FF), (0x3000, 0x30FF),
           (0x4E00, 0x9FFF), (0xAC00, 0xD7A3), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF), (0xFF00, 0xFFEF))


def _common(c: str) -> bool:
    o = ord(c)
    if c in "\t\n\r":
        return True
    for a, b in _COMMON:
        if a <= o <= b:
            return True
    return o > 0xFFFF                          # رموز تعبيرية وما شابه


def _family(c: str) -> str:
    o = ord(c)
    if o < 0x250:
        return "latin"
    if 0x370 <= o <= 0x3FF:
        return "greek"
    if 0x400 <= o <= 0x4FF:
        return "cyrillic"
    if 0x590 <= o <= 0x5FF:
        return "hebrew"
    if 0x600 <= o <= 0x77F or 0xFB50 <= o <= 0xFEFF:
        return "arabic"
    if 0xE00 <= o <= 0xE7F:
        return "thai"
    if 0x3000 <= o <= 0x30FF or 0x4E00 <= o <= 0x9FFF or 0xFF00 <= o <= 0xFFEF:
        return "cjk"                           # الصينية واليابانية (كانجي + كانا) عائلة واحدة
    if 0xAC00 <= o <= 0xD7A3:
        return "hangul"
    return "other"


def looks_texty(t: str, min_len=2) -> bool:
    core = t.strip()
    if len(core) < min_len or not _LETTER.search(core):
        return False
    if not all(_common(c) for c in core):
        return False
    letters = [c for c in core if c.isalpha()]
    if sum(1 for c in core if c.isalpha() or c.isspace()) < 0.6 * len(core):
        return False
    fams = {}
    for c in letters:
        f = _family(c)
        fams[f] = fams.get(f, 0) + 1
    # اللاتينية مع كتابة واحدة أخرى طبيعي (اسم إنجليزي في جملة عربية/يابانية والعكس)؛
    # أما كتابتان غير لاتينيتين معاً (هانغول + صيني + عربي…) فعلامة بايتات عشوائية
    other = sorted((v for k, v in fams.items() if k != "latin"), reverse=True)
    if fams.get("other", 0) > 0.15 * len(letters):
        return False
    if len(other) > 1 and sum(other[1:]) > 0.15 * sum(other):
        return False
    # الإنجليزية مع اسم أو رمز بكتابة أخرى مقبولة؛ لكن نص صيني/كوري قصير جداً بلا ترقيم مريب
    if len(core) <= 3 and max(fams, key=fams.get) in ("cjk", "hangul") and len(core) < max(2, min_len):
        return False
    return True


def scan(data: bytes, fmt: Fmt, min_len=2, cluster=64, hidden=None, lo=0, hi=None) -> List[Item]:
    """كل النصوص المخزّنة بهذه الطريقة. cluster: النص المعزول (لا جار له خلال N بايت) يُهمَل
    — جداول النصوص متجاورة، أما المصادفات داخل البيانات الثنائية فمتفرّقة.
    hidden: قائمة تُملأ بالحقول السليمة بنيوياً غير المعروضة (مفاتيح مثل line_001، أسماء ملفات…)."""
    rx = _RUN[fmt.enc]
    u = unit_of(fmt.enc)
    raw: List[tuple] = []                    # (Item, نصّي؟)
    pos, n = lo, min(len(data) if hi is None else hi, _MAX_SCAN)
    zlen = u if (fmt.z or fmt.prefix == "nul") else 0
    need = max(1, min_len) * u
    while pos < n:
        m = rx.search(data, pos, n)
        if not m:
            break
        rs, re_ = m.start(), m.end()
        if re_ - rs < need:                 # مقطع أقصر من أقصر نص (أغلب «المقاطع» في البيانات العشوائية)
            pos = re_
            continue
        found = None
        # البادئة قد تكون بايتاً «مقروءاً» (طول 65 = 'A') فتُبتلع في أول المقطع
        # و UTF-16: المقطع قد يبدأ ببايت غير محاذٍ (‎\x00O‎ يشبه حرفاً صينياً) ⇒ جرّب الإزاحة +1 أيضاً
        starts = (rs, rs + 1, rs + 2, rs + 3, rs + 4, rs + 5) if u == 2 else (rs, rs + 1, rs + 2, rs + 4)
        for s in starts:
            if s >= re_:
                continue
            if fmt.prefix == "nul" and s > 0 and data[s - u:s] != b"\x00" * u:
                continue
            e = fmt.str_end(data, s)
            # النص كله داخل المقطع المقروء بالضرورة (+وحدة: مقطع UTF-16 قد يبدأ غير محاذٍ فينتهي قبله ببايت)
            if e is None or e <= s or e > re_ + zlen + u:
                continue
            ts = fmt.text_span(data, s, e)
            if ts is None:
                continue
            t, te = ts
            ps = s - (fmt.psize(data, s) or 0)
            cand = (Item(ps, s, te, e if fmt.prefix != "nul" else te, t), looks_texty(t, min_len))
            # النص الحقيقي يتقدّم على حقل عابر (معرّف + طول يُقرأ «‎\nGo‎»)، والأطول على الأقصر:
            # طول عشوائي نادراً ما يفكّ نصاً طويلاً سليماً
            if found is None or (cand[1], len(t)) > (found[1], len(found[0].text)):
                found = cand
        if found:
            raw.append(found)
            pos = max(found[0].e, rs + 1)       # حقل سليم (ولو مفتاحاً) ⇒ ما بعده مباشرة
        else:
            pos = re_ if re_ > rs else rs + 1
    texts = [it for it, t in raw if t]
    # الجوار بين النصوص فقط: الحقول القصيرة العابرة كثيفة في البيانات العشوائية فلا تصلح دليلاً.
    # (مفتاح مثل line_001 بين جملتين لا يقطع الجدول: الفجوة ما تزال أقل من cluster)
    if cluster and len(texts) > 2:
        # سلاسل: نصوص متتالية كل فجوة بينها ≤ cluster. السلسلة تُقبل إن كان فيها ٣ نصوص على الأقل
        # ونص «حقيقي» واحد على الأقل (٥ أحرف فأكثر) — المصادفات العشوائية قصيرة ومتفرّقة.
        kept, chain = [], [texts[0]]
        for it in texts[1:] + [None]:
            if it is not None and it.ps - chain[-1].e <= cluster:
                chain.append(it)
                continue
            if len(chain) >= 3 and any(len(c.text.strip()) >= 5 for c in chain):
                kept.extend(chain)
            if it is not None:
                chain = [it]
        texts = kept
    if hidden is not None and texts:
        # المخفي = الحقول غير النصية داخل منطقة الجدول فقط
        a, b = texts[0].ps - cluster, texts[-1].e + cluster
        hidden.extend(it for it, t in raw if not t and a <= it.ps <= b)
    return texts


def candidate_formats(data: bytes, example: str):
    """الصيغ التي تفسّر موضع المثال في الملف: [(Fmt, Item)] — الأكثر نصوصاً أولاً."""
    example = (example or "").strip()
    if not example:
        return []
    seen, res = set(), []
    for enc in ENCODINGS:
        needle = example.encode(enc)
        u = unit_of(enc)
        start = 0
        hits = 0
        while hits < 20:
            h = data.find(needle, start)
            if h < 0:
                break
            hits += 1
            start = h + 1
            if h % u and enc.startswith("utf-16"):
                pass                           # UTF-16 غير المحاذي ممكن في الملفات المضغوطة البنية
            fmts = []
            for p in PREFIXES:
                for chars in ((False, True) if u == 2 and p != "nul" else (False,)):
                    for z in ((False, True) if p != "nul" else (False,)):
                        fmts.append(Fmt(p, enc, chars, z))
            for f in fmts:
                if f.key() in seen:
                    continue
                for s in range(h, max(-1, h - 1024), -u):
                    if f.prefix == "nul" and s > 0 and data[s - u:s] != b"\x00" * u:
                        continue
                    e = f.str_end(data, s)
                    if e is None or e < h + len(needle):
                        if f.prefix == "nul":
                            break
                        continue
                    ts = f.text_span(data, s, e)
                    if ts is None:
                        continue
                    if example not in ts[0]:
                        continue
                    seen.add(f.key())
                    res.append((f, h))
                    break
    # الأكثر نصوصاً في الملف = التفسير الصحيح (البادئة العشوائية لا تُنتج جدولاً)
    # الملفات الكبيرة: الترتيب على نافذة حول المثال (الجدول حوله) — المسح الكامل لاحقاً للمختارة فقط
    scored = []
    for f, h in res:
        if len(data) > 3 * _RANK_WINDOW:
            lo = max(0, h - _RANK_WINDOW)
            items = scan(data, f, lo=lo, hi=min(len(data), h + _RANK_WINDOW))
            if lo and items and items[0].ps - lo < 64:      # أول نص مقطوع عند حافة النافذة
                items = items[1:]
        else:
            items = scan(data, f)
        if any(example in it.text for it in items):
            solid = sum(1 for it in items if len(it.text.strip()) >= 4)   # القصير جداً قد يكون مصادفة
            scored.append((solid * 10000 + len(items), f, items))
    # تعادل: varint (.NET/C#) قبل u8 — متطابقان لكل نص أقصر من 128 بايت، والأول أشيع
    # ويحمل الترجمات الأطول (العربية UTF-8 ضعف الحجم تقريباً)
    rank = {"varint": 0, "u32le": 1, "u16le": 2, "u32be": 3, "u16be": 4, "u8": 5, "nul": 6}
    # و LE قبل BE: نص UTF-16 LE مُزاح بايتاً واحداً يُقرأ BE صالحاً
    scored.sort(key=lambda x: (-x[0], x[1].enc == "utf-16-be", rank.get(x[1].prefix, 9), x[1].z))
    # قراءة BE لنصوص هي نفسها نصوص قراءة LE = ملف LE مقروء بإزاحة بايت: الحفظ بها يُفسد الملف
    le_texts = set()
    for _n, f, items in scored:
        if f.enc == "utf-16-le":
            le_texts.update(it.text for it in items)
    if le_texts:
        def _dup(f, items):
            if f.enc != "utf-16-be" or not items:
                return False
            return sum(1 for it in items if it.text in le_texts) >= 0.5 * len(items)
        # تُؤخَّر لا تُحذف: ملف BE حقيقي متناظر تماماً (يُقرأ LE بإزاحة بايت)؛ LE افتراضياً لأنه
        # صيغة كل ألعاب الحاسوب والجوال تقريباً، و BE يبقى في القائمة للأجهزة القديمة
        scored = ([x for x in scored if not _dup(x[1], x[2])] + [x for x in scored if _dup(x[1], x[2])])
    return [(f, items) for _n, f, items in scored]


def signature_of(data: bytes) -> str:
    """أول 4 بايتات (التوقيع السحري) إن بدت توقيعاً."""
    head = data[:4]
    return head.hex() if len(head) == 4 and any(head) else ""


def detect_score(pattern: dict, path: str, content: str = "") -> float:
    exts = [e.lower() for e in (pattern.get("extensions") or [])]
    if exts and not str(path).lower().endswith(tuple(exts)):
        return 0.0
    try:
        with open(path, "rb") as f:
            data = f.read(_DETECT_BYTES)            # الكشف يجري عند كل فتح ملف: البداية تكفي
        fmt = Fmt.from_dict(pattern.get("format"))
    except Exception:
        _swallowed()
        return 0.0
    if not sig_ok_for_binary(data):
        return 0.0
    sig = pattern.get("signature") or ""
    if sig and data[:4].hex() != sig:
        return 0.0
    items = scan(data, fmt, int(pattern.get("min_len", 2) or 2), int(pattern.get("cluster", 64) or 0))
    if not items:
        return 0.0
    return 0.85 if sig else 0.6


class BinaryStringsHandler(FileHandler):
    """نصوص داخل ملف ثنائي بطريقة تخزين واحدة (بادئة طول أو صفر في الآخر)."""

    SUPPORTED_EXTENSIONS: list = [".bin"]
    binary_output = True               # الحفظ الآمن لا يفك الناتج كنص (يتحقّق المعالج بنفسه)

    def __init__(self, pattern: dict | None = None):
        super().__init__()
        self.custom_pattern = pattern or {}
        self.detected_pattern = self.custom_pattern.get("name", BINARY_TYPE)
        self._pattern_forced = True
        self.separator = ""
        self.items: List[Item] = []
        self.hidden_count = 0
        self.last_save_note = ""

    @property
    def fmt(self) -> Fmt:
        return Fmt.from_dict((self.custom_pattern or {}).get("format"))

    def _opts(self):
        p = self.custom_pattern or {}
        return int(p.get("min_len", 2) or 2), int(p.get("cluster", 64) or 0), bool(p.get("keep_size"))

    @staticmethod
    def _display(v: str) -> str:
        return v.replace("\r\n", "\\r\\n").replace("\r", "\\r").replace("\n", "\\n")

    @staticmethod
    def _to_raw(t: str) -> str:
        return t.replace("\\r\\n", "\r\n").replace("\\r", "\r").replace("\\n", "\n")

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        data = self.load_raw(file_path)
        fmt = self.fmt
        self.encoding = "utf-16" if fmt.enc.startswith("utf-16") else "utf-8"   # الترجمة العربية تُكتب به
        min_len, cluster, _keep = self._opts()
        hidden = []
        self.items = scan(data, fmt, min_len, cluster, hidden)
        self.entries = []
        for i, it in enumerate(self.items):
            # المفتاح رقم تسلسلي لا الموضع: المواضع تتزحزح حين يتغيّر طول سطر قبلها
            self.entries.append({"key": "{:04d}".format(i + 1), "value": self._display(it.text),
                                 "type": BINARY_TYPE, "item": i, "offset": it.s,
                                 "context": "0x{:X} · {:,} بايت".format(it.s, it.te - it.s)})
        self.hidden_count = len(hidden)
        return self.entries

    def save(self, file_path, entries, encoding=None):
        if not self.items:
            raise ValueError("حمّل الملف أولاً.")
        fmt = self.fmt
        _min, _cl, keep = self._opts()
        in_place = keep or fmt.prefix == "nul"
        data = self.original_bytes
        u = unit_of(fmt.enc)
        repl = {}
        too_long = []
        for e in entries or []:
            if e.get("type") != BINARY_TYPE:
                continue
            tr = e.get("translated", "") or ""
            if not tr.strip() or tr == e.get("value", "") or e.get("status") in ("⏭️", "skip"):
                continue
            i = e.get("item")
            if not isinstance(i, int) or not (0 <= i < len(self.items)):
                continue
            it = self.items[i]
            if it.s != e.get("offset") or self._display(it.text) != e.get("value", ""):
                raise ValueError("تعذّر تحديد موضع السطر {} في الملف الأصلي.".format(e.get("key", "")))
            new_text = self._to_raw(tr)
            if in_place:
                room = it.te - it.s
                body = new_text.encode(fmt.enc)
                if len(body) > room:
                    too_long.append("السطر {} — {} بايت والمكان {} — «{}»".format(
                        e.get("key", ""), len(body), room, e.get("value", "")[:30]))
                    continue
                pad = (b"\x00" if fmt.prefix == "nul" else " ".encode(fmt.enc)[:u]) * ((room - len(body)) // u)
                new_val = new_text + ("" if fmt.prefix == "nul" else " " * ((room - len(body)) // u))
                repl[i] = (it.s, it.te, body + pad, new_val)
            else:
                body = fmt.encode(new_text)
                L = len(body) // (u if fmt.chars else 1)
                try:
                    pre = fmt.write_len(L)
                except ValueError as exc:
                    too_long.append("السطر {} ({})".format(e.get("key", ""), exc))
                    continue
                repl[i] = (it.ps, it.e, pre + body, new_text)
        if too_long:
            raise ValueError("{} سطر أطول من مكانه في الملف — اختصرها أولاً:\n{}".format(
                len(too_long), "\n".join(too_long[:8]) + ("\n…" if len(too_long) > 8 else "")))
        if not repl:
            with open(file_path, "wb") as f:
                f.write(data)
            return True
        out = bytearray()
        last = 0
        new_s = {}                                   # موضع بداية كل نص في الناتج
        order = sorted(range(len(self.items)), key=lambda k: self.items[k].ps)
        for i in order:
            it = self.items[i]
            if i in repl:
                a, b, chunk, _v = repl[i]
                out += data[last:a]
                head = len(out)
                out += chunk
                last = b
                new_s[i] = head + (it.s - a if in_place else len(chunk) - (len(fmt.encode(repl[i][3]))))
            else:
                out += data[last:it.s]
                new_s[i] = len(out)
                last = it.s
        out += data[last:]
        result = bytes(out)
        # تحقّق: كل نص يُقرأ من موضعه الجديد بالطريقة نفسها كما أُريد
        for i, it in enumerate(self.items):
            w = repl[i][3] if i in repl else it.text
            s2 = new_s[i]
            e2 = fmt.str_end(result, s2)
            ts = fmt.text_span(result, s2, e2) if e2 is not None else None
            if ts is None or ts[0] != w:
                raise ValueError("تحقّق الحفظ فشل عند 0x{:08X} — أُلغي.".format(it.s))
        with open(file_path, "wb") as f:
            f.write(result)
        grow = len(result) - len(data)
        self.last_save_note = ("حجم الملف تغيّر {:+,} بايت — إن تعطّلت اللعبة فعّل «لا تغيّر حجم الملف» في النمط"
                               .format(grow) if grow else "")
        return True

    def expected_readback(self, entry, written):
        return written

    def fit_translation(self, entry, text: str) -> str:
        """للتحقق التجريبي: في الحفظ داخل المكان تُقصّ الترجمة لتسع مكان الأصل."""
        fmt = self.fmt
        if not (self._opts()[2] or fmt.prefix == "nul"):
            return text
        i = entry.get("item")
        if not isinstance(i, int) or not (0 <= i < len(self.items)):
            return text
        it = self.items[i]
        room = it.te - it.s
        while text and len(self._to_raw(text).encode(fmt.enc)) > room:
            text = text[:-1]
            if text.endswith("\\"):            # لا تقطع «‎\n‎» من وسطه
                text = text[:-1]
        return text

    def get_file_info(self) -> dict:
        return {"format": "ثنائي بالمثال — {}".format(self.detected_pattern),
                "encoding": self.fmt.enc, "total_entries": len(self.entries),
                "file_size": os.path.getsize(self.file_path) if self.file_path else 0}

    @staticmethod
    def get_supported_extensions():
        return []

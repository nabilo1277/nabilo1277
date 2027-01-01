#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الفئة الأساسية لمعالجات الملفات - محدّث وآمن لتعريب الألعاب
✅ يحل مشكلة استبدال النصوص المكررة في الأسطر غير المترجمة
✅ يحافظ على BOM، نهايات الأسطر (\n / \r\n)، والترميز الأصلي
"""

from utils.errors import swallowed as _swallowed
from abc import ABC, abstractmethod
try:
    import chardet
except ImportError:  # pragma: no cover
    chardet = None
import codecs
import functools
import logging
import re

# يُرسل إلى سجلّ التطبيق (utils.logger يضبط معالجات "GameTranslator")
# ولا يطبع في stdout — كان print يضيع في نسخة EXE بلا نافذة طرفية.
_log = logging.getLogger("GameTranslator.handlers")

# ══════════════════════════════════════════════════════════════
#  أدوات XML مشتركة (xml / resx / mxml / xml_l10n)
#  القيم تُحمَّل بعد فك الـ entities، لذلك عند الحفظ يجب:
#   1) إيجاد النص الأصلي بأي شكل entities مكتوب به في الملف
#   2) كتابة الترجمة بعد escape صحيح (وإلا يصبح XML غير صالح)
# ══════════════════════════════════════════════════════════════
def xml_escape_text(s: str) -> str:
    """Escape لمحتوى عنصر XML (& < >)."""
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def xml_escape_attr(s: str, quote: str = '"') -> str:
    """
    Escape لقيمة خاصية XML. الأسطر/التبويب تُكتب كـ character references
    (الأسطر الخام داخل الخاصية تتحول لمسافة عند قراءة XML).
    """
    s = (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
          .replace('"', "&quot;")
          .replace("\r", "&#xD;").replace("\n", "&#xA;").replace("\t", "&#x9;"))
    if quote == "'":
        s = s.replace("'", "&apos;")
    return s


_XML_CHAR_FORMS = {
    "&":  r"(?:&amp;|&#0*38;|&#[xX]0*26;)",
    "<":  r"(?:&lt;|&#0*60;|&#[xX]0*3[cC];)",
    ">":  r"(?:&gt;|>|&#0*62;|&#[xX]0*3[eE];)",
    '"':  r'(?:&quot;|&#0*34;|&#[xX]0*22;|")',
    "'":  r"(?:&apos;|&#0*39;|&#[xX]0*27;|')",
    "\n": r"(?:\r\n|\n|&#0*10;|&#[xX]0*[aA];)",
    "\t": r"(?:\t|&#0*9;|&#[xX]0*9;)",
    "\r": r"(?:\r|&#0*13;|&#[xX]0*[dD];)",
}


def xml_value_regex(value: str) -> str:
    """regex يطابق القيمة (بعد فك entities) بكل أشكال كتابتها في الملف."""
    return "".join(_XML_CHAR_FORMS.get(ch) or re.escape(ch) for ch in value)


def xml_locate_re(content: str, before_re: str, value: str, after_re: str,
                  used: set, flags: int = 0):
    """
    يرجع (start, end) لأول موضع غير مستخدم للقيمة بين before_re و after_re،
    أو None. المواضع المستخدمة تُسجَّل في used حتى لا تتكرر مع النصوص المكررة.
    """
    pat = re.compile(before_re + "(?P<v>" + xml_value_regex(value) + ")" + after_re, flags)
    for m in pat.finditer(content):
        st, en = m.span("v")
        if st not in used:
            used.add(st)
            return st, en
    return None


def xml_locate(content: str, before: str, after: str, value: str, escaper,
               used: set, before_re: str = None, after_re: str = None,
               flags: int = 0):
    """مسار سريع بالبحث النصي المباشر، ثم regex يتسامح مع entities والمسافات."""
    for cand in dict.fromkeys([escaper(value), value]):
        needle = before + cand + after
        i = content.find(needle)
        while i != -1:
            st = i + len(before)
            # اسم الخاصية يجب أن يبدأ عند حد كلمة (text= لا تطابق subtext=)
            if before[:1].isalnum() and i > 0 and (content[i - 1].isalnum() or content[i - 1] in "_-:."):
                i = content.find(needle, i + 1)
                continue
            if st not in used:
                used.add(st)
                return st, st + len(cand)
            i = content.find(needle, i + 1)
    return xml_locate_re(
        content,
        before_re if before_re is not None else re.escape(before),
        value,
        after_re if after_re is not None else re.escape(after),
        used, flags)



# ══════════════════════════════════════════════════════════════
#  ترميزات «BOM + ترتيب بايتات ثابت» — utf-16-be-sig / utf-32-be-sig
#  مرمِّز «utf-16» القياسي يستهلك BOM عند القراءة لكنه يكتب دائماً بترتيب
#  الجهاز (LE)، فملف يبدأ بـ FE FF كان يُحفظ FF FE: الترتيب ينقلب حتى في حفظ
#  بلا أي تعديل. هذان المرمِّزان يقرآن ويكتبان BE مع BOM، ويعملان مع
#  bytes.decode / str.encode / open(encoding=…) بلا تغيير في المعالجات.
# ══════════════════════════════════════════════════════════════
def _make_bom_codec(name, bom, enc_fn, dec_fn):
    def encode(text, errors="strict"):
        data, n = enc_fn(text, errors)
        return bom + data, n

    def decode(data, errors="strict"):
        data = bytes(data)
        off = len(bom) if data.startswith(bom) else 0
        text, n = dec_fn(data[off:], errors, True)
        return text, n + off

    class IncrementalEncoder(codecs.IncrementalEncoder):
        def __init__(self, errors="strict"):
            super().__init__(errors)
            self._first = True

        def encode(self, text, final=False):
            data = enc_fn(text, self.errors)[0]
            if self._first:
                self._first = False
                return bom + data
            return data

        def reset(self):
            self._first = True

        def getstate(self):
            return 0 if self._first else 1

        def setstate(self, state):
            self._first = not state

    class IncrementalDecoder(codecs.BufferedIncrementalDecoder):
        def __init__(self, errors="strict"):
            super().__init__(errors)
            self._started = False

        def _buffer_decode(self, data, errors, final):
            data = bytes(data)
            off = 0
            if not self._started:
                if len(data) < len(bom) and not final and bom.startswith(data):
                    return "", 0
                self._started = True
                if data.startswith(bom):
                    off = len(bom)
            text, n = dec_fn(data[off:], errors, final)
            return text, n + off

        def reset(self):
            super().reset()
            self._started = False

    class StreamWriter(codecs.StreamWriter):
        def __init__(self, stream, errors="strict"):
            super().__init__(stream, errors)
            self._first = True

        def encode(self, text, errors="strict"):
            data, n = enc_fn(text, errors)
            if self._first:
                self._first = False
                return bom + data, n
            return data, n

    class StreamReader(codecs.StreamReader):
        def decode(self, data, errors="strict"):
            return decode(data, errors)

    return codecs.CodecInfo(
        name=name, encode=encode, decode=decode,
        incrementalencoder=IncrementalEncoder, incrementaldecoder=IncrementalDecoder,
        streamwriter=StreamWriter, streamreader=StreamReader)


_BOM_CODECS = {
    "utf_16_be_sig": _make_bom_codec("utf_16_be_sig", codecs.BOM_UTF16_BE,
                                     codecs.utf_16_be_encode, codecs.utf_16_be_decode),
    "utf_32_be_sig": _make_bom_codec("utf_32_be_sig", codecs.BOM_UTF32_BE,
                                     codecs.utf_32_be_encode, codecs.utf_32_be_decode),
}


def _bom_codec_search(name):
    return _BOM_CODECS.get((name or "").lower().replace("-", "_"))


codecs.register(_bom_codec_search)


# ── ترميزات آسيوية: chardet يسمّي المجموعة الضيّقة، وملفات الألعاب تكتب بالأوسع ──
# (Shift-JIS بحروف Windows الإضافية ⇒ cp932 · GB2312 ⇒ GB18030 الذي يشمل GBK كلها …)
# فكّ الملف بالضيّق كان يستبدل تلك الحروف بـ «�» فتُفسد أسطراً لم يلمسها المستخدم.
_WIDER = {"shift_jis": "cp932", "gb2312": "gb18030", "gbk": "gb18030",
          "euc_kr": "cp949", "big5": "cp950"}


def widen_encoding(enc: str) -> str:
    """الترميز الأوسع المتوافق بايتياً (لا يتغيّر غيره)."""
    try:
        name = codecs.lookup(enc).name
    except (LookupError, TypeError):
        return enc
    return _WIDER.get(name, enc)


_CJK_PREFIX = ("cp932", "shift_jis", "gb", "big5", "cp950", "euc_", "cp949", "johab", "hz")


def sniff_legacy_encoding(raw: bytes, min_conf: float = 0.5):
    """ترميز ملف ليس UTF-8 — أو None إن لم يُعرف بثقة.

    الملفات القصيرة (عشرات الأسطر) تعطي chardet ثقة منخفضة حتى حين يصيب
    (GBK ≈ 0.49 · سطران يابانيان ≈ 0.34)، فكان يُرفض تخمينه ويُقرأ الملف UTF-8
    مشوّهاً. الترميزات الآسيوية متعددة البايتات نادراً ما تفكّ ملفاً غريباً بلا خطأ،
    فنقبلها بثقة أدنى بشرط أن تفكّ العيّنة كاملة دون أي خطأ."""
    try:
        if hasattr(chardet, "detect_all"):
            res = chardet.detect_all(raw, ignore_threshold=True) or []
        else:
            res = [chardet.detect(raw) or {}]
    except Exception:
        _swallowed()
        return None
    if not res:
        return None
    top = res[0] or {}
    enc, conf = top.get("encoding"), top.get("confidence") or 0
    if not enc or enc.lower().replace("_", "-") in ("ascii", "us-ascii"):
        return None
    try:
        name = codecs.lookup(enc).name
    except LookupError:
        return None
    # توحيد الاسم إلى الاسم القياسي في بايثون: chardet يسمّيها عرضاً
    # («Windows-1252») بينما الكود والمقارنات تتوقع الاسم القياسي («cp1252»).
    enc = name
    cjk = name.startswith(_CJK_PREFIX)
    if conf < min_conf and not (cjk and conf >= 0.05):
        return None
    for cand in (widen_encoding(enc), enc):
        if decodes_cleanly(raw, cand):
            return cand
    return None


def decodes_cleanly(raw: bytes, enc: str, partial: bool = True) -> bool:
    """يفكّ البايتات دون أي خطأ؛ partial: العيّنة قد تقطع حرفاً متعدد البايتات في آخرها فقط."""
    try:
        codecs.getincrementaldecoder(enc)().decode(raw, final=not partial)
        return True
    except (UnicodeDecodeError, LookupError):
        return False


def _utf8_damage(full: bytes):
    """(تسلسلات UTF-8 متعددة البايتات الصالحة، البايتات التالفة) — بلا فكّ الملف كله مرتين."""
    text = full.decode("utf-8", errors="replace")
    bad = text.count("\ufffd")
    good = sum(1 for c in text if ord(c) > 127 and c != "\ufffd")
    return good, bad


def _fallback_encoding(full: bytes) -> str:
    """ليس UTF-8 صالحاً وchardet غير واثق: UTF-8 فيه بايتات تالفة قليلة يبقى UTF-8،
    وإلا فـ cp1252 (ملفات ألعاب أوروبية قصيرة: «Début» كانت تُقرأ «D�but» ويفشل حفظها).

    تسلسل UTF-8 متعدد البايتات لا يظهر صدفةً في نص cp1252 إلا نادراً جداً (يحتاج
    «Ã©» حرفياً)، فوجود ولو تسلسل صالح واحد مع ≤3 بايتات تالفة يعني UTF-8 أُتلف
    فيه بايت — لا ملف cp1252 (كان «café» يُقرأ «cafÃ©» ويُحفظ مشوّهاً)."""
    good, bad = _utf8_damage(full)
    if good >= 4 * bad or (good >= 1 and bad <= 3):
        return "utf-8"
    return "cp1252" if decodes_cleanly(full, "cp1252", partial=False) else "latin-1"


# ── UTF-16 بلا BOM ────────────────────────────────────────────────
def sniff_utf16_no_bom(raw: bytes):
    """«utf-16-le» أو «utf-16-be» لملف UTF-16 بلا BOM، وإلا None.

    هذه الملفات (تخرجها أدوات Windows و Unity) كانت تُقرأ UTF-8 فيظهر بعد كل حرف
    «\\x00». الدليل: بايتات NUL كثيرة في خانات فردية (LE) أو زوجية (BE) فقط،
    والعيّنة تُفكّ كاملةً إلى نص مقروء. الملف الثنائي الحقيقي لا يحقق الشرطين معاً."""
    n = len(raw) - (len(raw) % 2)
    if n < 4 or b"\x00" not in raw:
        return None
    sample = raw[:n]
    even_nul = sample[0::2].count(0)
    odd_nul = sample[1::2].count(0)
    half = n // 2
    for enc, hi_nul, lo_nul in (("utf-16-le", odd_nul, even_nul), ("utf-16-be", even_nul, odd_nul)):
        # الخانة «العليا» صفر في كل حرف ASCII (مفاتيح، مسافات، أسطر)؛ «الدنيا» شبه خالية منه
        if hi_nul < max(2, half // 10) or lo_nul > max(1, half // 50):
            continue
        try:
            text = sample.decode(enc)
        except UnicodeDecodeError:
            continue
        printable = sum(1 for c in text if c.isprintable() or c in "\r\n\t")
        if printable >= 0.97 * len(text):
            return enc
    return None


# ── صفحات الترميز أحادية البايت: chardet يميل إلى cp1252 في الملفات القصيرة ──
_LATIN_GUESSES = ("cp1252", "iso8859-1", "iso8859-15", "mac-roman", "mac_roman", "cp437", "cp850")
_NON_LATIN_SBCS = ("cp1251", "koi8-r", "koi8-u", "iso8859-5", "mac-cyrillic", "cp866",
                   "cp1253", "iso8859-7", "cp1255", "iso8859-8", "cp1256", "iso8859-6", "cp874")
# بايتات هي حروف بولندية/تشيكية في cp1250 لكنها رموز (¹ ³ ¿ £ ¥ ¯ ¼ ¾) في cp1252
_CP1250_TELL = frozenset(b"\xb9\xb3\xbf\xa3\xa5\xaf\xbc\xbe")
# ş ğ ı İ Ş Ğ في cp1254 — وهي þ ð ý Ý Þ Ð (آيسلندية) في cp1252
_CP1254_TELL = frozenset(b"\xfe\xf0\xfd\xdd\xde\xd0")
_ICELANDIC_TELL = frozenset(b"\xe1\xed\xf3\xfa\xe6\xc6")   # á í ó ú æ Æ: تركية لا تستعملها


def _is_ascii_letter(b: int) -> bool:
    return 65 <= b <= 90 or 97 <= b <= 122


def refine_single_byte(raw: bytes, guess):
    """يصحّح تخمين chardet حين يقول «لاتيني» (أو لا يقول شيئاً) والبايتات تقول غير ذلك.

    * كلمات مكوّنة كلها تقريباً من بايتات عليا ⇒ ليست لاتينية (روسية/يونانية/عبرية…):
      في اللاتينية الحروف المشكّلة جزر بين حروف ASCII، وفي السيريلية الكلمة كلها عليا.
      كان ملف روسي من بضعة أسطر يُقرأ «Íà÷àòü èãðó» ويُحفظ هكذا نهائياً.
    * رمز مثل ¹ أو ³ ملتصق بحرف داخل كلمة ⇒ cp1250 (بولندية: «now¹» هي «nową»).
    * þ ð ý بلا أي حرف آيسلندي آخر ⇒ cp1254 (تركية: «baþla» هي «başla»).
    يُرجع اسم ترميز، أو None إن لم يجد دليلاً (يبقى تخمين chardet كما هو)."""
    try:
        name = codecs.lookup(guess).name if guess else ""
    except LookupError:
        name = ""
    latin_names = set()
    for g in _LATIN_GUESSES:
        try:
            latin_names.add(codecs.lookup(g).name)
        except LookupError:
            pass
    if name and name not in latin_names:
        return None
    high = sum(1 for b in raw if b >= 0x80)
    if not high:
        return None

    # ── 1) كثافة البايتات العليا داخل «الكلمات» ──
    hi_in_words = lo_in_words = 0
    for b in raw:
        if b >= 0xC0:
            hi_in_words += 1
        elif _is_ascii_letter(b):
            lo_in_words += 1
    if hi_in_words >= 8 and hi_in_words >= 2 * max(lo_in_words, 1) or \
            (hi_in_words >= 8 and _dense_high_words(raw)):
        try:
            cands = chardet.detect_all(raw, ignore_threshold=True) if hasattr(chardet, "detect_all") else []
        except Exception:
            cands = []
        allowed = set()
        for g in _NON_LATIN_SBCS:
            try:
                allowed.add(codecs.lookup(g).name)
            except LookupError:
                pass
        for c in cands or ():
            try:
                cn = codecs.lookup(c.get("encoding") or "").name
            except LookupError:
                continue
            if cn in allowed and decodes_cleanly(raw, cn):
                return cn
        return "cp1251" if decodes_cleanly(raw, "cp1251") else None

    # ── 2) cp1250: رمز ملتصق بحرف ──
    tell = 0
    for i, b in enumerate(raw):
        if b in _CP1250_TELL:
            prev_l = i > 0 and (_is_ascii_letter(raw[i - 1]) or raw[i - 1] >= 0xC0)
            next_l = i + 1 < len(raw) and (_is_ascii_letter(raw[i + 1]) or raw[i + 1] >= 0xC0)
            # «¿Qué» الإسبانية و«£5»: الرمز في أول الكلمة بعد فراغ — لا يُحسب إلا إن سبقه حرف
            if prev_l or (next_l and b not in (0xBF, 0xA3, 0xA5)):
                tell += 1
    if tell >= 2 and decodes_cleanly(raw, "cp1250"):
        return "cp1250"
    # بايتات غير معرّفة في cp1252 (8D 8F 9D) هي Ť Ź ť في cp1250 (تشيكية/سلوفاكية/بولندية)
    if any(b in (0x8D, 0x8F, 0x9D) for b in raw) and not decodes_cleanly(raw, "cp1252") \
            and decodes_cleanly(raw, "cp1250"):
        return "cp1250"

    # ── 3) cp1254 ──
    turk = sum(1 for b in raw if b in _CP1254_TELL)
    if turk >= 2 and not any(b in _ICELANDIC_TELL for b in raw) and decodes_cleanly(raw, "cp1254"):
        return "cp1254"
    return None


def _dense_high_words(raw: bytes) -> bool:
    """أغلب الكلمات التي فيها بايت عالٍ مكوّنة كلها من بايتات عليا (≥3 أحرف)."""
    dense = sparse = 0
    for word in re.split(rb"[^A-Za-z\x80-\xff]+", raw):
        hi = sum(1 for b in word if b >= 0x80)
        if not hi:
            continue
        if len(word) >= 3 and hi >= len(word) - 1:
            dense += 1
        else:
            sparse += 1
    return dense >= 3 and dense >= 2 * sparse


def encoding_family(enc: str) -> str:
    """utf-8 و utf-8-sig عائلة واحدة، وكذا utf-16 / -le / -be."""
    try:
        # الاسم القياسي بشرطة ("utf-8-sig") والمقارنة أدناه بشرطة سفلية: بلا هذا التوحيد
        # لم تكن أي عائلة تتطابق قط، فعُدّ utf-8 و utf-8-sig ترميزين مختلفين.
        name = codecs.lookup(enc).name.replace("-", "_").lower()
    except (LookupError, TypeError):
        return (enc or "").lower()
    for fam in ("utf_8", "utf_16", "utf_32"):
        if name.startswith(fam):
            return fam
    return name

def sniff_file_encoding(full: bytes):
    """(الترميز، BOM؟) لمحتوى ملف كامل — القاعدة الوحيدة التي يستعملها تحميل الملفات
    ومعالج الأنماط وكشف النمط المحفوظ، حتى يرى الثلاثة النص نفسه."""
    raw = full[:10000]
    # ── كشف BOM أولاً ──────────────────────────────────────
    # utf-16/utf-32 (بلا -le/-be): المرمِّز يستهلك BOM عند القراءة ويكتبه عند الحفظ؛
    # «utf-16-le» كانت تُبقي \ufeff داخل النص فيفشل JSON/XML وتتضاعف BOM عند الحفظ.
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", True
    if raw.startswith(b"\xff\xfe\x00\x00"):
        return "utf-32", True
    if raw.startswith(b"\x00\x00\xfe\xff"):
        return "utf-32-be-sig", True      # BE يُحفظ BE (utf-32 يكتب بترتيب الجهاز)
    if raw.startswith(b"\xff\xfe"):
        return "utf-16", True
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be-sig", True      # كان «utf-16»: الملف يُحفظ LE فينقلب ترتيبه
    # ── UTF-16 بلا BOM (قبل UTF-8: نص ASCII بـ UTF-16 «صالح» كـ UTF-8 مليء بـ NUL) ──
    u16 = sniff_utf16_no_bom(raw)
    if u16:
        return u16, False
    # ── UTF-8 الصارم على الملف كاملاً (أدق من عينة chardet) ──
    try:
        full.decode("utf-8")
        return "utf-8", False
    except UnicodeDecodeError:
        pass
    # ── chardet للباقي (Shift-JIS / GBK / Big5 / cp1252 …) ─────
    # ASCII مجموعة جزئية من UTF-8 ولا يحمل العربية ⇒ UTF-8 (يعيده None).
    guess = sniff_legacy_encoding(raw)
    good, bad = _utf8_damage(full)
    if good >= 1 and bad <= 3:
        return "utf-8", False             # UTF-8 فيه بايت تالف، لا صفحة ترميز قديمة
    refined = refine_single_byte(raw, guess)
    return (refined or guess or _fallback_encoding(full)), False


def read_text_file(path: str, limit_bytes: int = 0) -> str:
    """نص الملف كما يقرؤه تحميل الملفات (نفس كشف الترميز). لا يرفع بسبب الترميز."""
    with open(path, "rb") as f:
        full = f.read(limit_bytes) if limit_bytes else f.read()
    try:
        enc, _bom = sniff_file_encoding(full)
    except Exception:
        _swallowed()
        enc = "utf-8"
    try:
        text = full.decode(enc, errors="replace")
    except LookupError:
        text = full.decode("utf-8", errors="replace")
    return text[1:] if text.startswith("\ufeff") else text


# ── الحفاظ على البايتات التي لا تُفكّ ───────────────────────────
# البايت التالف يُفكّ رمزاً بديلاً (surrogateescape) ثم يعود بايتاً كما هو عند الكتابة.
_RAW_RE = re.compile("[\udc80-\udcff]")


def _keep_handler(fallback):
    def handler(exc):
        if not isinstance(exc, UnicodeEncodeError):
            raise exc
        ch = exc.object[exc.start]
        if "\udc80" <= ch <= "\udcff":
            return bytes([ord(ch) - 0xDC00]), exc.start + 1
        if fallback is None:
            raise exc
        return fallback(ch), exc.start + 1
    return handler


codecs.register_error("gft_strict", _keep_handler(None))
codecs.register_error("gft_replace", _keep_handler(lambda c: "?"))
codecs.register_error("gft_xml", _keep_handler(lambda c: "&#{};".format(ord(c))))


def read_errors(enc: str) -> str:
    name = (enc or "").lower().replace("_", "-")
    return "replace" if name.startswith(("utf-16", "utf-32")) else "surrogateescape"


def decode_keep(raw: bytes, enc: str) -> str:
    try:
        return raw.decode(enc, errors=read_errors(enc))
    except UnicodeDecodeError:          # ترميز متعدد البايتات لا يقبل البديل
        return raw.decode(enc, errors="replace")


def clean_raw(value):
    """للعرض والذاكرة والتقدم: لا رموز بديلة خارج المعالج."""
    return _RAW_RE.sub("\ufffd", value) if isinstance(value, str) else value


class FileHandler(ABC):
    """فئة مجردة لجميع معالجات الملفات"""

    # تعبير نمطي لحماية العناصر النائبة مثل {NPC.Name} أو {[Gender:m|f]} من التعديل العشوائي
    PLACEHOLDER_RE = re.compile(r'\{[^}]*\}')

    #: المعالجات التي تعيد البايتات التالفة كما هي
    KEEP_BYTES = False

    @property
    def has_raw_bytes(self) -> bool:
        return self.KEEP_BYTES and bool(_RAW_RE.search(self.original_content or ""))

    def __init__(self):
        self.file_path: str = ""
        self.encoding: str = "utf-8"
        self.has_bom: bool = False
        self.original_content: str = ""
        self.original_bytes: bytes = b""
        self.entries: list[dict] = []
        self._cached_raw_path: str = ""
        self._cached_raw_bytes: bytes | None = None

    def detect_encoding(self, file_path: str) -> str:
        """كشف ترميز الملف تلقائياً مع دعم BOM (مع قراءة الملف مرة واحدة لتسريع التحميل)."""
        try:
            with open(file_path, "rb") as f:
                full = f.read()
            self._cached_raw_path = file_path
            self._cached_raw_bytes = full
            enc, self.has_bom = sniff_file_encoding(full)
            return enc
        except Exception:
            _swallowed()
            return "utf-8"

    def _decode_original(self, enc: str) -> str:
        """البايتات الأصلية كنص — بترميز التحميل نفسه، فتبقى المواضع المحسوبة عند التحميل صحيحة.

        ترميز الحفظ قد يختلف عن ترميز الملف (ملف Shift-JIS/GBK/cp1252 يُحفظ UTF-8 لأن
        ترميزه لا يحمل العربية)؛ فكّه بترميز الحفظ كان يفشل أو يُخرج نصاً آخر."""
        # errors="replace" كما في التحميل: ملف UTF-8 فيه بايت تالف كان يُفتح ثم يتعذّر
        # حفظه (UnicodeDecodeError)، والمواضع المحسوبة عند التحميل مبنية على النص نفسه.
        if self.encoding and encoding_family(enc) != encoding_family(self.encoding):
            enc = self.encoding
        if self.KEEP_BYTES:
            return decode_keep(self.original_bytes, enc)
        return self.original_bytes.decode(enc, errors="replace")

    # ── تصريح ‎<?xml encoding="…"?>‎ يتبع ترميز الحفظ الفعلي ─────────────
    _XML_DECL_RE = re.compile(
        r'(?P<head>\A\ufeff?\s*<\?xml\b[^>]*?\bencoding\s*=\s*)(?P<q>["\'])(?P<enc>[^"\']+)(?P=q)')
    _XML_ENC_LABELS = {"utf_8": "utf-8", "utf_16": "utf-16", "utf_32": "utf-32",
                       "cp1252": "windows-1252", "cp1250": "windows-1250",
                       "cp1251": "windows-1251", "cp1253": "windows-1253",
                       "cp1254": "windows-1254", "cp1255": "windows-1255",
                       "cp1256": "windows-1256", "cp932": "Shift_JIS", "cp949": "EUC-KR",
                       "cp950": "Big5", "gb18030": "GB18030", "iso8859-1": "ISO-8859-1"}

    def sync_xml_declaration(self, text: str, enc: str) -> str:
        """يحدّث encoding في تصريح XML حين يُحفظ الملف بترميز غير المصرَّح به.

        ملف `encoding="ISO-8859-1"` لا يحمل العربية فيُحفظ UTF-8؛ بقاء التصريح القديم
        يجعل كل قارئ XML (واللعبة) يفكّ بايتات UTF-8 كلاتينية: «Ø¹Ø±Ø¨Ù». لا يُمسّ
        التصريح إن كان يطابق ترميز الحفظ أصلاً (حفظ بلا تغيير ترميز = بلا أي فرق)."""
        try:
            m = self._XML_DECL_RE.match(text)
            if not m or not enc:
                return text
            target = encoding_family(enc)
            try:
                declared = encoding_family(m.group("enc").strip())
            except Exception:
                declared = ""
            if declared == target:
                return text
            label = self._XML_ENC_LABELS.get(target) or codecs.lookup(enc).name.replace("_", "-")
            if m.group("enc").isupper():
                label = label.upper()
            return text[:m.start("enc")] + label + text[m.end("enc"):]
        except Exception:
            _swallowed()
            return text

    def load_raw(self, file_path: str) -> bytes:
        """يقرأ الملف كـ raw bytes ويحفظها للاستخدام عند الحفظ."""
        if self._cached_raw_bytes is not None and self._cached_raw_path == file_path:
            self.original_bytes = self._cached_raw_bytes
            self._cached_raw_bytes = None
        else:
            with open(file_path, "rb") as f:
                self.original_bytes = f.read()
        self._cr_only = False
        if self.NORMALIZE_CR_ONLY:
            self.original_bytes = self._normalize_cr_only(self.original_bytes)
        return self.original_bytes

    # ── نهايات أسطر ‎CR‎ وحدها (Mac الكلاسيكي) ────────────────────────────
    #: المعالجات السطرية تضعها True: الملف يُحلَّل كأن نهاياته ‎LF‎ ثم تُعاد ‎CR‎ عند الحفظ.
    #: بلا ذلك كان الملف كله يُقرأ «سطراً واحداً» فيُفتح بصفر نصوص دون أي رسالة.
    NORMALIZE_CR_ONLY = False

    def _normalize_cr_only(self, data: bytes) -> bytes:
        if b"\r" not in data:
            return data
        enc = self.encoding or "utf-8"
        try:
            text = data.decode(enc)
            if "\n" in text or "\r" not in text:
                return data
            out = text.replace("\r", "\n").encode(enc)
        except (UnicodeError, LookupError):
            return data
        self._cr_only = True
        return out

    def _restore_cr_only(self, file_path, encoding) -> None:
        """بعد الحفظ: يعيد ‎LF‎ إلى ‎CR‎ في الملف الناتج (يُستدعى آلياً — انظر __init_subclass__)."""
        for enc in (encoding, self.encoding, "utf-8"):
            if not enc:
                continue
            try:
                with open(file_path, "rb") as f:
                    raw = f.read()
                text = decode_keep(raw, enc) if self.KEEP_BYTES else raw.decode(enc)
                data = text.replace("\r\n", "\r").replace("\n", "\r").encode(enc, errors="gft_strict")
            except (UnicodeError, LookupError, OSError):
                continue
            with open(file_path, "wb") as f:
                f.write(data)
            return

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        save = cls.__dict__.get("save")
        if save is None or getattr(save, "_cr_wrapped", False):
            return

        @functools.wraps(save)
        def wrapped(self, file_path, entries=None, encoding=None, *args, **kw):
            if encoding is None:
                result = save(self, file_path, entries, *args, **kw)
            else:
                result = save(self, file_path, entries, encoding, *args, **kw)
            if getattr(self, "_cr_only", False):
                self._restore_cr_only(file_path, encoding)
            return result

        wrapped._cr_wrapped = True
        cls.save = wrapped

    def save_by_index(self, file_path: str, entries: list[dict], encoding: str = None) -> bool:
        """
        ✅ الدالة الآمنة للحفظ: تستبدل النصوص حسب الفهرس فقط.
        ⛔ تتجاهل تماماً الأسطر غير المعلّمة بـ is_modified=True.
        
        entries يجب أن تكون قائمة من القواميس بالصيغة:
        [
            {"index": 0, "text": "نص مترجم جديد", "is_modified": True},
            {"index": 1, "text": "نص أصلي لم يمس", "is_modified": False},
            ...
        ]
        """
        if not self.original_bytes:
            return False

        enc = encoding or self.encoding

        try:
            # 1. فك الملف إلى أسطر مع الاحتفاظ بنهايات الأسطر الأصلية
            original_text = self._decode_original(enc)
            lines = original_text.splitlines(keepends=True)

            # 2. تحديث الأسطر المعدلة فقط
            for entry in entries:
                idx = entry.get("index")
                if idx is None or not entry.get("is_modified", False):
                    continue

                new_text = str(entry.get("text", "")).strip()

                # حماية العناصر النائبة {PLACEHOLDER} من الحذف أو التعديل الخاطئ
                if self.PLACEHOLDER_RE.search(str(entry.get("original", ""))) and not self.PLACEHOLDER_RE.search(new_text):
                    _log.warning("السطر %s يفتقر إلى عناصر نائبة كانت في الأصل", idx)

                if 0 <= idx < len(lines):
                    # استخراج نهاية السطر الأصلية (\n أو \r\n)
                    old_line = lines[idx]
                    line_ending = "\r\n" if old_line.endswith("\r\n") else "\n" if old_line.endswith("\n") else ""
                    lines[idx] = new_text + line_ending

            # 3. إعادة التجميع والكتابة
            new_content = "".join(lines).encode(enc)
            with open(file_path, "wb") as f:
                f.write(new_content)
            return True

        except UnicodeDecodeError as e:
            _log.error("خطأ في الترميز: %s — جرّب تحديد encoding يدوياً.", e)
            return False
        except Exception as e:
            _log.error("فشل الحفظ الآمن: %s", e)
            return False

    def get_save_encoding(self) -> str:
        """يُرجع الترميز الصحيح للحفظ — نفس الملف الأصلي."""
        return self.encoding

    def save_bytes(self, file_path: str, old_texts: list[str], new_texts: list[str], encoding: str = None) -> bool:
        """
        ✅ استبدال النصوص على مستوى البايتات — طريقة آمنة تحافظ على:
           - BOM
           - line endings الأصلية (\n / \r\n)
           - الترميز الأصلي
           - كل شيء آخر في الملف
        
        old_texts: قائمة النصوص الأصلية المراد استبدالها
        new_texts: قائمة النصوص الجديدة (نفس الطول)
        
        ⚠️ ملاحظة: هذه الدالة تجد أول ظهور فقط لكل نص.
           للحصول على دقة كاملة، استخدم save_by_spans() بدلاً منها.
        """
        if not self.original_bytes:
            return False

        enc = encoding or self.encoding

        try:
            # فك البايتات إلى نص؛ start/end هنا offsets على مستوى الأحرف، لا البايتات.
            content = self._decode_original(enc)

            # استبدال كل نص قديم بالنص الجديد (أول ظهور فقط)
            for old_text, new_text in zip(old_texts, new_texts, strict=True):
                if old_text and new_text and old_text != new_text:
                    # استبدال أول ظهور فقط
                    idx = content.find(old_text)
                    if idx != -1:
                        content = content[:idx] + new_text + content[idx + len(old_text):]

            # إعادة الترميز والكتابة
            new_bytes = content.encode(enc)
            with open(file_path, "wb") as f:
                f.write(new_bytes)
            return True

        except (UnicodeDecodeError, UnicodeEncodeError) as e:
            _log.error("خطأ في الترميز: %s", e)
            return False
        except Exception as e:
            _log.error("فشل save_bytes: %s", e)
            return False

    def save_by_spans(self, file_path: str, spans: list[dict], encoding: str = None) -> bool:
        """
        ✅ الاستبدال الدقيق بالمواضع — يحل مشكلة النصوص المكررة تماماً!
        
        كل span يجب أن يكون:
        {
            "start": 1234,      # بداية النص الأصلي في الملف (byte offset)
            "end": 1250,        # نهاية النص الأصلي في الملف
            "new_text": "نص مترجم جديد"
        }
        
        ⚡ الميزة: الاستبدال من النهاية للبداية لعدم إزاحة المواضع!
        """
        if not self.original_bytes:
            return False

        enc = encoding or self.encoding

        try:
            # فك البايتات إلى نص؛ start/end هنا offsets على مستوى الأحرف، لا البايتات.
            content = self._decode_original(enc)

            # تحقق من صحة المواضع ثم استبدال بتمريرة واحدة (كان يُنسخ الملف كله لكل سطر)
            valid = []
            for span in spans:
                start, end = span["start"], span["end"]
                if start < 0 or end > len(content) or start >= end:
                    _log.warning("موضع غير صالح: start=%s, end=%s", start, end)
                    continue
                valid.append((start, end, span["new_text"]))
            from file_handlers.filter_core import apply_spans
            content = apply_spans(content, valid)
            content = self.sync_xml_declaration(content, enc)   # لا أثر على غير XML

            # إعادة الترميز والكتابة
            new_bytes = content.encode(enc, errors="gft_strict")
            with open(file_path, "wb") as f:
                f.write(new_bytes)
            return True

        except (UnicodeDecodeError, UnicodeEncodeError) as e:
            _log.error("خطأ في الترميز: %s", e)
            return False
        except Exception as e:
            _log.error("فشل save_by_spans: %s", e)
            return False

    # ── الدوال المجردة (يجب تطبيقها في الفئات الفرعية) ─────────────
    @abstractmethod
    def load(self, file_path: str) -> list[dict]:
        pass

    @abstractmethod
    def save(self, file_path: str, entries: list[dict], encoding: str = "utf-8"):
        pass

    @abstractmethod
    def get_file_info(self) -> dict:
        pass

    @staticmethod
    def get_supported_extensions() -> list[str]:
        return [".txt", ".xml", ".json", ".csv", ".locres"]
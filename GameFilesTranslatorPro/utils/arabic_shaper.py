#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Arabic Shaper Engine — مقتبس من Arabic Game Fixer PRO
يحل مشكلة عرض العربية في الألعاب التي لا تدعم RTL/BiDi.

الفئات الرئيسية:
  ArabicShaper   — تشكيل الحروف + ligatures لام-ألف + حروف تشكيل
  TextProcessor  — معالجة النص مع Smart Radar (يحافظ على الإنجليزي)

الاستخدام:
    from utils.arabic_shaper import TextProcessor
    proc = TextProcessor()
    fixed = proc.process_text("مرحبا Hello 123")  # Smart Radar
    fixed = proc.process_text("مرحبا",  smart_radar=False)  # Full reverse
"""

import re


# ══════════════════════════════════════════════════════════════════
#  ثوابت
# ══════════════════════════════════════════════════════════════════

# الحروف التي لا تتصل بما بعدها
NON_CONNECTING_LETTERS = set('ادذرزوؤأإآة')

# حروف التشكيل (تنوين، شدة، مد...)
TASHKEEL = set(
    '\u064B\u064C\u064D\u064E\u064F'
    '\u0650\u0651\u0652\u0653\u0654\u0655\u0670'
)

# جدول Presentation Forms الكامل
# (isolated, final, initial, medial)
ARABIC_FORMS = {
    '\u0621': ('\uFE80', None,     None,     None    ),  # ء
    '\u0622': ('\uFE81', '\uFE82', None,     None    ),  # آ
    '\u0623': ('\uFE83', '\uFE84', None,     None    ),  # أ
    '\u0624': ('\uFE85', '\uFE86', None,     None    ),  # ؤ
    '\u0625': ('\uFE87', '\uFE88', None,     None    ),  # إ
    '\u0626': ('\uFE89', '\uFE8A', '\uFE8B', '\uFE8C'),  # ئ
    '\u0627': ('\uFE8D', '\uFE8E', None,     None    ),  # ا
    '\u0628': ('\uFE8F', '\uFE90', '\uFE91', '\uFE92'),  # ب
    '\u0629': ('\uFE93', '\uFE94', None,     None    ),  # ة
    '\u062A': ('\uFE95', '\uFE96', '\uFE97', '\uFE98'),  # ت
    '\u062B': ('\uFE99', '\uFE9A', '\uFE9B', '\uFE9C'),  # ث
    '\u062C': ('\uFE9D', '\uFE9E', '\uFE9F', '\uFEA0'),  # ج
    '\u062D': ('\uFEA1', '\uFEA2', '\uFEA3', '\uFEA4'),  # ح
    '\u062E': ('\uFEA5', '\uFEA6', '\uFEA7', '\uFEA8'),  # خ
    '\u062F': ('\uFEA9', '\uFEAA', None,     None    ),  # د
    '\u0630': ('\uFEAB', '\uFEAC', None,     None    ),  # ذ
    '\u0631': ('\uFEAD', '\uFEAE', None,     None    ),  # ر
    '\u0632': ('\uFEAF', '\uFEB0', None,     None    ),  # ز
    '\u0633': ('\uFEB1', '\uFEB2', '\uFEB3', '\uFEB4'),  # س
    '\u0634': ('\uFEB5', '\uFEB6', '\uFEB7', '\uFEB8'),  # ش
    '\u0635': ('\uFEB9', '\uFEBA', '\uFEBB', '\uFEBC'),  # ص
    '\u0636': ('\uFEBD', '\uFEBE', '\uFEBF', '\uFEC0'),  # ض
    '\u0637': ('\uFEC1', '\uFEC2', '\uFEC3', '\uFEC4'),  # ط
    '\u0638': ('\uFEC5', '\uFEC6', '\uFEC7', '\uFEC8'),  # ظ
    '\u0639': ('\uFEC9', '\uFECA', '\uFECB', '\uFECC'),  # ع
    '\u063A': ('\uFECD', '\uFECE', '\uFECF', '\uFED0'),  # غ
    '\u0640': ('\u0640', '\u0640', '\u0640', '\u0640' ),  # ـ tatweel
    '\u0641': ('\uFED1', '\uFED2', '\uFED3', '\uFED4'),  # ف
    '\u0642': ('\uFED5', '\uFED6', '\uFED7', '\uFED8'),  # ق
    '\u0643': ('\uFED9', '\uFEDA', '\uFEDB', '\uFEDC'),  # ك
    '\u0644': ('\uFEDD', '\uFEDE', '\uFEDF', '\uFEE0'),  # ل
    '\u0645': ('\uFEE1', '\uFEE2', '\uFEE3', '\uFEE4'),  # م
    '\u0646': ('\uFEE5', '\uFEE6', '\uFEE7', '\uFEE8'),  # ن
    '\u0647': ('\uFEE9', '\uFEEA', '\uFEEB', '\uFEEC'),  # ه
    '\u0648': ('\uFEED', '\uFEEE', None,     None    ),  # و
    '\u0649': ('\uFEEF', '\uFEF0', None,     None    ),  # ى
    '\u064A': ('\uFEF1', '\uFEF2', '\uFEF3', '\uFEF4'),  # ي
    # ── حروف إضافية (فارسية/أردية/كردية/باشتو…) — كانت تنقص فيخرج الحرف منفصلاً ──
    '\u0671': ('\uFB50', '\uFB51', None    , None    ),  # ٱ Alef Wasla
    '\u0677': ('\uFBDD', None    , None    , None    ),  # ٷ U With Hamza Above
    '\u0679': ('\uFB66', '\uFB67', '\uFB68', '\uFB69'),  # ٹ Tteh
    '\u067A': ('\uFB5E', '\uFB5F', '\uFB60', '\uFB61'),  # ٺ Tteheh
    '\u067B': ('\uFB52', '\uFB53', '\uFB54', '\uFB55'),  # ٻ Beeh
    '\u067E': ('\uFB56', '\uFB57', '\uFB58', '\uFB59'),  # پ Peh
    '\u067F': ('\uFB62', '\uFB63', '\uFB64', '\uFB65'),  # ٿ Teheh
    '\u0680': ('\uFB5A', '\uFB5B', '\uFB5C', '\uFB5D'),  # ڀ Beheh
    '\u0683': ('\uFB76', '\uFB77', '\uFB78', '\uFB79'),  # ڃ Nyeh
    '\u0684': ('\uFB72', '\uFB73', '\uFB74', '\uFB75'),  # ڄ Dyeh
    '\u0686': ('\uFB7A', '\uFB7B', '\uFB7C', '\uFB7D'),  # چ Tcheh
    '\u0687': ('\uFB7E', '\uFB7F', '\uFB80', '\uFB81'),  # ڇ Tcheheh
    '\u0688': ('\uFB88', '\uFB89', None    , None    ),  # ڈ Ddal
    '\u068C': ('\uFB84', '\uFB85', None    , None    ),  # ڌ Dahal
    '\u068D': ('\uFB82', '\uFB83', None    , None    ),  # ڍ Ddahal
    '\u068E': ('\uFB86', '\uFB87', None    , None    ),  # ڎ Dul
    '\u0691': ('\uFB8C', '\uFB8D', None    , None    ),  # ڑ Rreh
    '\u0698': ('\uFB8A', '\uFB8B', None    , None    ),  # ژ Jeh
    '\u06A4': ('\uFB6A', '\uFB6B', '\uFB6C', '\uFB6D'),  # ڤ Veh
    '\u06A6': ('\uFB6E', '\uFB6F', '\uFB70', '\uFB71'),  # ڦ Peheh
    '\u06A9': ('\uFB8E', '\uFB8F', '\uFB90', '\uFB91'),  # ک Keheh
    '\u06AD': ('\uFBD3', '\uFBD4', '\uFBD5', '\uFBD6'),  # ڭ Ng
    '\u06AF': ('\uFB92', '\uFB93', '\uFB94', '\uFB95'),  # گ Gaf
    '\u06B1': ('\uFB9A', '\uFB9B', '\uFB9C', '\uFB9D'),  # ڱ Ngoeh
    '\u06B3': ('\uFB96', '\uFB97', '\uFB98', '\uFB99'),  # ڳ Gueh
    '\u06BA': ('\uFB9E', '\uFB9F', None    , None    ),  # ں Noon Ghunna
    '\u06BB': ('\uFBA0', '\uFBA1', '\uFBA2', '\uFBA3'),  # ڻ Rnoon
    '\u06BE': ('\uFBAA', '\uFBAB', '\uFBAC', '\uFBAD'),  # ھ Heh Doachashmee
    '\u06C0': ('\uFBA4', '\uFBA5', None    , None    ),  # ۀ Heh With Yeh Above
    '\u06C1': ('\uFBA6', '\uFBA7', '\uFBA8', '\uFBA9'),  # ہ Heh Goal
    '\u06C5': ('\uFBE0', '\uFBE1', None    , None    ),  # ۅ Kirghiz Oe
    '\u06C6': ('\uFBD9', '\uFBDA', None    , None    ),  # ۆ Oe
    '\u06C7': ('\uFBD7', '\uFBD8', None    , None    ),  # ۇ U
    '\u06C8': ('\uFBDB', '\uFBDC', None    , None    ),  # ۈ Yu
    '\u06C9': ('\uFBE2', '\uFBE3', None    , None    ),  # ۉ Kirghiz Yu
    '\u06CB': ('\uFBDE', '\uFBDF', None    , None    ),  # ۋ Ve
    '\u06CC': ('\uFBFC', '\uFBFD', '\uFBFE', '\uFBFF'),  # ی Farsi Yeh
    '\u06D0': ('\uFBE4', '\uFBE5', '\uFBE6', '\uFBE7'),  # ې E
    '\u06D2': ('\uFBAE', '\uFBAF', None    , None    ),  # ے Yeh Barree
    '\u06D3': ('\uFBB0', '\uFBB1', None    , None    ),  # ۓ Yeh Barree With Hamza Above
}

# ligatures لام-ألف
LAM_ALEF = {
    '\u0622': ('\uFEF5', '\uFEF6'),  # لآ
    '\u0623': ('\uFEF7', '\uFEF8'),  # لأ
    '\u0625': ('\uFEF9', '\uFEFA'),  # لإ
    '\u0627': ('\uFEFB', '\uFEFC'),  # لا
}
LAM = '\u0644'


# ══════════════════════════════════════════════════════════════════
#  ArabicShaper
# ══════════════════════════════════════════════════════════════════

class ArabicShaper:
    """يصل الحروف العربية ويطبّق Presentation Forms الكاملة."""

    @staticmethod
    def is_arabic_letter(ch: str) -> bool:
        return ch in ARABIC_FORMS

    @staticmethod
    def is_tashkeel(ch: str) -> bool:
        return ch in TASHKEEL

    @staticmethod
    def can_connect_to_next(ch: str) -> bool:
        if ch in NON_CONNECTING_LETTERS:
            return False
        if ch in ARABIC_FORMS:
            f = ARABIC_FORMS[ch]
            return f[2] is not None or f[3] is not None
        return False

    @classmethod
    def shape_text(cls, text: str) -> str:
        """تشكيل النص العربي مع دعم التشكيل ولام-ألف."""
        if not text:
            return text

        # فصل حروف التشكيل
        chars = []
        tashkeel_map: dict = {}
        idx = 0
        for ch in text:
            if cls.is_tashkeel(ch):
                if idx > 0:
                    tashkeel_map.setdefault(idx - 1, []).append(ch)
            else:
                chars.append(ch)
                idx += 1

        # معالجة لام-ألف (مع إعادة فهرسة التشكيل بدقة)
        processed = []
        proc_tashkeel: dict = {}
        i = 0
        while i < len(chars):
            if (i + 1 < len(chars) and
                    chars[i] == LAM and
                    chars[i + 1] in LAM_ALEF):
                processed.append(('lam_alef', chars[i + 1]))
                merged = tashkeel_map.get(i, []) + tashkeel_map.get(i + 1, [])
                if merged:
                    proc_tashkeel[len(processed) - 1] = merged
                i += 2
            else:
                processed.append(('char', chars[i]))
                if i in tashkeel_map:
                    proc_tashkeel[len(processed) - 1] = tashkeel_map[i]
                i += 1
        tashkeel_map = proc_tashkeel

        # تحديد شكل كل حرف
        result = []
        n = len(processed)
        for i, (ctype, cval) in enumerate(processed):

            if ctype == 'lam_alef':
                prev_connects = (
                    i > 0 and
                    processed[i-1][0] == 'char' and
                    cls.is_arabic_letter(processed[i-1][1]) and
                    cls.can_connect_to_next(processed[i-1][1])
                )
                lig = LAM_ALEF[cval]
                result.append(lig[1] if prev_connects else lig[0])

            else:
                if not cls.is_arabic_letter(cval):
                    result.append(cval)
                else:
                    prev_conn = (
                        i > 0 and
                        processed[i-1][0] == 'char' and
                        cls.is_arabic_letter(processed[i-1][1]) and
                        cls.can_connect_to_next(processed[i-1][1])
                    )
                    next_conn = (
                        i + 1 < n and
                        processed[i+1][0] in ('char', 'lam_alef') and
                        (processed[i+1][0] == 'lam_alef' or
                         cls.is_arabic_letter(processed[i+1][1])) and
                        cls.can_connect_to_next(cval)
                    )
                    forms = ARABIC_FORMS.get(cval)
                    if not forms:
                        result.append(cval)
                    elif prev_conn and next_conn:
                        result.append(forms[3] or forms[1] or forms[0])
                    elif prev_conn:
                        result.append(forms[1] or forms[0])
                    elif next_conn:
                        result.append(forms[2] or forms[0])
                    else:
                        result.append(forms[0])

            # إضافة التشكيل
            for t in tashkeel_map.get(i, []):
                result.append(t)

        return ''.join(result)


# ══════════════════════════════════════════════════════════════════
#  TextProcessor — المعالج الرئيسي
# ══════════════════════════════════════════════════════════════════

class TextProcessor:
    """
    معالج النص مع دعم Smart Radar.

    smart_radar=True  → ترتيب بصري صحيح، يحافظ على الإنجليزي والأرقام والوسوم مقروءة
    smart_radar=False → يعكس السطر كاملاً (وضع كلاسيكي)
    """

    _ARABIC_WORD = re.compile(
        r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF'
        r'\u064B-\u0655\u0670]+'
    )
    _HAS_ARABIC = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]')

    def __init__(self):
        self.shaper = ArabicShaper()
        self.stats  = {'lines_processed': 0, 'arabic_segments': 0}

    def reset_stats(self):
        self.stats = {'lines_processed': 0, 'arabic_segments': 0}

    def contains_arabic(self, text: str) -> bool:
        return bool(self._HAS_ARABIC.search(text))

    def _shape_and_reverse(self, text: str) -> str:
        """تشكيل + عكس مع حماية الترقيم في نهاية النص."""
        import re
        # افصل الترقيم في النهاية
        m = re.match(r'^(.*?)([\.\!\?\،\,\:\;\…]*)$', text, re.DOTALL)
        if m and m.group(2):
            core   = m.group(1)
            suffix = m.group(2)
            return self.shaper.shape_text(core)[::-1] + suffix
        return self.shaper.shape_text(text)[::-1]

    def process_line_smart(self, line: str) -> str:
        """Smart Radar: ترتيب بصري صحيح لمحرك يرسم من اليسار، مع إبقاء الإنجليزي والأرقام
        والوسوم/المتغيّرات مقروءة كما هي.

        كان سابقاً يعكس كل مقطع عربي *وحده* ويُبقي المقاطع بترتيبها المنطقي، فحين يحتوي السطر
        أكثر من مقطع (ترقيم في الوسط، متغيّر، كلمة لاتينية، رقم) كان اللاعب يقرأ المقاطع معكوسة:
        «استخدم WASD للحركة» ← «للحركة WASD استخدم». الآن يُعاد ترتيب السطر كاملاً بخوارزمية
        اتجاه مبسّطة (utils/ltr_game_flip) فيُقرأ من اليمين بترتيبه الصحيح.
        """
        if not line.strip():
            return line
        self.stats['lines_processed'] += 1
        if not self.contains_arabic(line):
            return line
        from utils.ltr_game_flip import _flip_line
        self.stats['arabic_segments'] += len(self._ARABIC_WORD.findall(line))
        return _flip_line(line)

    def _protect_punctuation(self, text: str):
        """
        يحمي علامات الترقيم في نهاية/بداية النص قبل العكس.
        يُرجع (النص بدون ترقيم، بادئة، لاحقة).
        """
        import re
        # علامات الترقيم التي يجب أن تبقى في نهاية النص
        m = re.match(r'^([\s]*)(.*?)([\.\!\?\،\,\:\;\…\s]*)$', text, re.DOTALL)
        if m:
            prefix = m.group(1)
            core   = m.group(2)
            suffix = m.group(3)
            return prefix, core, suffix
        return "", text, ""

    def process_line_full(self, line: str) -> str:
        """Full mode: يعكس السطر كاملاً بعد التشكيل مع حماية الترقيم."""
        if not line.strip():
            return line
        self.stats['lines_processed'] += 1
        if self.contains_arabic(line):
            self.stats['arabic_segments'] += 1
            prefix, core, suffix = self._protect_punctuation(line)
            reversed_core = self.shaper.shape_text(core)[::-1]
            # الترقيم يبقى في نهاية السطر
            return prefix + reversed_core + suffix
        return line

    def process_text(self, text: str, smart_radar: bool = True) -> str:
        """معالجة نص متعدد الأسطر."""
        self.reset_stats()
        lines = text.split('\n')
        if smart_radar:
            return '\n'.join(self.process_line_smart(l) for l in lines)
        return '\n'.join(self.process_line_full(l) for l in lines)

    def fix_for_display(self, text: str) -> str:
        """
        للعرض في PySide6 فقط (بدون عكس) —
        يصل الحروف فقط لعرض صحيح في الـ widget.
        """
        if not text or not self.contains_arabic(text):
            return text
        return self.shaper.shape_text(text)

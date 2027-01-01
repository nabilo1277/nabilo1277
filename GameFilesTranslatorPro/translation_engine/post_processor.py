#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
محرك المعالجة اللاحقة العالمي - Global Post-Processing Engine
يعمل تلقائياً على كل نص مترجم قبل الحفظ.
"""

import re
from typing import Optional

# ثوابت Unicode
RLM  = "\u200F"   # Right-to-Left Mark
LRM  = "\u200E"   # Left-to-Right Mark
ZWNJ = "\u200C"   # Zero Width Non-Joiner


class PostProcessor:
    """
    محرك المعالجة اللاحقة العالمي.
    يطبق 4 قواعد على كل نص مترجم:

    1. Universal Punctuation Glue     — إزالة المسافة قبل علامات الترقيم
    2. Contextual Whitespace Sync     — مزامنة المسافات حول الـ tags بين الأصل والترجمة
    3. Global BiDi Enforcement        — إدراج RLM بعد كل tag وكل كلمة إنجليزية قبل عربي
    4. Bullet Alignment               — إزالة المسافة بين break/newline والنقطة •
    """

    # ===============================================================
    #  الأنماط المُجمَّعة مسبقاً لكفاءة أعلى
    # ===============================================================

    # علامات الترقيم التي يجب أن تلتصق بالكلمة قبلها
    _PUNCT_GLUE = re.compile(r' +([;:,\.!\?؛،])')

    # tag عام: <...> أو {...} أو placeholder __N__
    _TAG_ANY    = re.compile(r'(?:<[^>]{0,60}>|\{[^}\n]{0,60}\}|__\d+__)')

    # كلمة إنجليزية أو رقم متبوعة بعربي (للـ BiDi)
    _ENG_BEFORE_AR = re.compile(
        r'([A-Za-z0-9][A-Za-z0-9\.\-_]*)'   # كلمة إنجليزية/رقم
        r'(?=\s*[\u0600-\u06FF])'            # متبوعة بعربي
    )

    # tag متبوع بعربي مباشرة (للـ BiDi)
    _TAG_BEFORE_AR = re.compile(
        r'((?:<[^>]{0,60}>|\{[^}\n]{0,60}\}|__\d+__))'
        r'(?=[\u0600-\u06FF\s]*[\u0600-\u06FF])'
    )

    # نقطة • بعد tag أو \n مع مسافات
    _BULLET_AFTER_BREAK = re.compile(
        r'((?:<[^>]{0,60}>|\\n|\n))\s+(•)'
    )

    # مسافة بعد tag مباشرة
    _SPACE_AFTER_TAG = re.compile(r'(<[^>]{0,60}>)\s+')

    # مسافة قبل tag مباشرة
    _SPACE_BEFORE_TAG = re.compile(r'\s+(<[^>]{0,60}>)')

    # وسوم متبوعة بمسافة ونص عربي — لحماية المسافة بين {tag} والنص العربي
    _TAG_BEFORE_ARABIC = re.compile(
        r'(\{[^}\n]{0,60}\}|<[^>]{0,60}>)\s+([\u0600-\u06FF])'
    )

    # RLM مكرر
    _MULTI_RLM = re.compile(r'(?:\u200F){2,}')

    def __init__(self, target_lang: str = "ar", enable_bidi: bool = True):
        self.target_lang  = target_lang
        self.enable_bidi  = enable_bidi and self._is_rtl_lang(target_lang)

    @staticmethod
    def _is_rtl_lang(lang: str) -> bool:
        return lang in {"ar", "he", "fa", "ur", "yi", "dv", "ku"}

    @staticmethod
    def _has_arabic(text: str) -> bool:
        return bool(re.search(r'[\u0600-\u06FF]', text))

    # ===============================================================
    #  القاعدة 1 — Universal Punctuation Glue
    # ===============================================================

    def rule_punctuation_glue(self, text: str) -> str:
        """
        أزل أي مسافة قبل : ; , . ! ? ؛ ،
        مثال: "تلة ;" → "تلة;"
              "نهاية ."→ "نهاية."
        لكن لا تمس المسافة بعد علامة الترقيم.
        """
        if not text:
            return text
        return self._PUNCT_GLUE.sub(r'\1', text)

    # ===============================================================
    #  القاعدة 2 — Contextual Whitespace Sync
    # ===============================================================

    def rule_whitespace_sync(self, original: str, translated: str) -> str:
        """
        قارن المسافات حول كل tag في الأصل والترجمة.
        إذا كان الـ tag في الأصل بلا مسافة → أزل المسافة في الترجمة.
        إذا كان الـ tag في الأصل بمسافة واحدة → تأكد من وجود مسافة واحدة فقط.
        """
        if not original or not translated:
            return translated

        # اجمع تباعد كل tag عبر كل ظهوراته في الأصل.
        # القاعدة تُطبَّق على الـ tag فقط إذا كان تباعده متسقاً في كل المواضع؛
        # وإلا (مثل <> في وسط السطر ثم في آخره) نتركه كما ترجمه المحرك.
        spacing = {}
        for m in self._TAG_ANY.finditer(original):
            start, end = m.start(), m.end()
            before = start > 0 and original[start - 1] == ' '
            after  = end < len(original) and original[end] == ' '
            spacing.setdefault(m.group(0), []).append((before, after))

        for raw_tag, occ in spacing.items():
            tag = re.escape(raw_tag)
            befores = {o[0] for o in occ}
            afters  = {o[1] for o in occ}

            if befores == {False}:
                translated = re.sub(r'[ \t]+(' + tag + r')', r'\1', translated)
            if afters == {False}:
                translated = re.sub(r'(' + tag + r')[ \t]+', r'\1', translated)
            elif afters == {True}:
                translated = re.sub(r'(' + tag + r')[ \t]*', r'\1 ', translated)

        return translated

    # ===============================================================
    #  القاعدة 6 — Protect Spacing Before Arabic Text
    # ===============================================================

    def rule_protect_arabic_spacing(self, text: str) -> str:
        """
        يضمن وجود مسافة واحدة بين الوسوم مثل {Objective} أو <br>
        والنص العربي الذي يليها، حتى لو أزالت القاعدة 2 المسافة.
        """
        if not text:
            return text
        return self._TAG_BEFORE_ARABIC.sub(r'\1 \2', text)

    # ===============================================================
    #  القاعدة 3 — Global BiDi Enforcement
    # ===============================================================

    def rule_bidi_enforcement(self, text: str) -> str:
        """
        أدرج RLM (U+200F) في المواضع الحساسة لضمان عرض صحيح للنص ثنائي الاتجاه:
        - بعد كل tag متبوع بعربي
        - بعد كل كلمة إنجليزية/رقم متبوعة بعربي
        """
        if not self.enable_bidi or not text or not self._has_arabic(text):
            return text

        result = text

        # أدرج RLM بعد كل كلمة إنجليزية/رقم متبوعة بعربي أو tag
        result = self._ENG_BEFORE_AR.sub(
            lambda m: m.group(1) + RLM,
            result
        )

        # أدرج RLM بعد كل tag متبوع بعربي
        result = self._TAG_BEFORE_AR.sub(
            lambda m: m.group(1) + RLM,
            result
        )

        # أدرج RLM بعد كلمة إنجليزية متبوعة بـ tag متبوع بعربي
        result = re.sub(
            r'([A-Za-z0-9][A-Za-z0-9\._-]*)(?=<[^>]{0,60}>)',
            lambda m: m.group(1) + RLM,
            result
        )

        # أزل أي RLM مكرر
        result = self._MULTI_RLM.sub(RLM, result)

        return result

    # ===============================================================
    #  القاعدة 4 — Bullet Alignment
    # ===============================================================

    def rule_bullet_alignment(self, text: str) -> str:
        """
        أزل أي مسافة بين break tag أو newline والنقطة •
        مثال: "<br> • Windows" → "<br>• Windows"
              "\\n • نص"      → "\\n• نص"
        """
        if not text or '•' not in text:
            return text
        return self._BULLET_AFTER_BREAK.sub(r'\1\2', text)

    # نمط [X] أو [F1] أو [Ctrl] — مفاتيح اللعبة
    _BRACKET_KEY = re.compile(r'\[([^\]]{1,20})\]')

    # ===============================================================
    #  القاعدة 5 — Bracket Key BiDi Fix
    # ===============================================================

    def rule_bracket_key_bidi(self, text: str) -> str:
        """
        يُصلح مشكلة انعكاس الجملة العربية عند وجود [T] أو [F1] وسطها.

        المشكلة:
          "اضغط على [T] لفتح قائمة العلاج"
          يظهر ← "لفتح قائمة العلاج [T] اضغط على"

        الحل:
          - نضيف RLM قبل وبعد كل [KEY] داخل نص عربي
          - نضيف RLE (U+202B) في بداية الجملة لإجبار المحرك على RTL
        """
        if not self.enable_bidi or not text or not self._has_arabic(text):
            return text
        if not self._BRACKET_KEY.search(text):
            return text

        result = text

        # أضف RLM قبل وبعد كل [KEY] لعزله عن تأثير BiDi
        def wrap_key(m):
            return RLM + m.group(0) + RLM
        result = self._BRACKET_KEY.sub(wrap_key, result)

        # أضف RLE في البداية إذا النص يبدأ بعربي أو لا يبدأ بـ [KEY]
        if not result.startswith('\u202B'):
            result = '\u202B' + result

        return result

    # ===============================================================
    #  المحرك الرئيسي — process()
    # ===============================================================

    def process(self, translated: str, original: str = "") -> str:
        """
        طبّق كل القواعد الخمس بالترتيب على النص المترجم.
        """
        if not translated or not translated.strip():
            return translated

        result = translated

        # القاعدة 4: النقاط
        result = self.rule_bullet_alignment(result)

        # القاعدة 2: مزامنة المسافات
        if original:
            result = self.rule_whitespace_sync(original, result)

        # القاعدة 6: حماية مسافة الوسوم قبل النص العربي
        result = self.rule_protect_arabic_spacing(result)

        # القاعدة 1: التصاق علامات الترقيم
        result = self.rule_punctuation_glue(result)

        # القاعدة 5: إصلاح [KEY] BiDi — قبل القاعدة 3
        if self.enable_bidi:
            result = self.rule_bracket_key_bidi(result)

        # القاعدة 3: BiDi عام
        if self.enable_bidi:
            result = self.rule_bidi_enforcement(result)

        return result

    def process_batch(self, pairs: list) -> list:
        """
        طبّق المحرك على قائمة من (original, translated).

        Args:
            pairs: [(original, translated), ...]

        Returns:
            [translated_processed, ...]
        """
        return [self.process(tr, orig) for orig, tr in pairs]


# ===============================================================
#  دالة مساعدة للاستخدام المباشر
# ===============================================================

_default_processor: Optional[PostProcessor] = None


def get_processor(target_lang: str = "ar") -> PostProcessor:
    """احصل على نسخة مشتركة من المحرك"""
    global _default_processor
    if _default_processor is None or _default_processor.target_lang != target_lang:
        _default_processor = PostProcessor(target_lang=target_lang)
    return _default_processor


def post_process(translated: str, original: str = "", target_lang: str = "ar") -> str:
    """دالة مساعدة: طبّق المعالجة اللاحقة مباشرة"""
    return get_processor(target_lang).process(translated, original)

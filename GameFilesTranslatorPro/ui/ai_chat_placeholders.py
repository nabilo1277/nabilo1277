#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
حماية الأكواد والرموز البديلة في محادثة الذكاء الاصطناعي — منقولة من `ui/ai_chat_dialog.py`.

فصل بنيوي فقط (لا تغيير سلوك): التحقق أن كل ⟪n⟫ ورمز أصلي عاد كما كان بعد الترجمة.
"""

from utils.errors import swallowed as _swallowed

import re


class AIChatPlaceholderMixin:
    """حماية/استعادة الأكواد وفحص الرموز البديلة في ردّ النموذج."""

    def _protect_codes(self, text):
        """
        يستبدل الكودات البرمجية بـ placeholders (تمريرة واحدة).
        التمريرة الواحدة تمنع إعادة التقاط الـ placeholders نفسها
        (مثل [[1]] أو <1>) بالأنماط اللاحقة.
        """
        placeholders = {}
        by_value = {}
        counter = [0]
        ph_fmt = self._get_ph_format()

        def replacer(m):
            val = m.group(0)
            # الأقواس المربعة قد تكون نصًا عاديًا مثل [Captain]. لا نحميها إلا إذا
            # بدت كرمز تحكم/متغير/اختصار زر شائع.
            if m.lastgroup == 'bracket':
                inner = val[1:-1].strip()
                looks_like_code = bool(re.match(
                    r'^(?:[A-Z0-9_]{2,}|\d+|[EQWASD]|'
                    r'F\d{1,2}|Ctrl|Alt|Shift|Enter|Esc|Escape|Tab|Space|'
                    r'Mouse\d?|LMB|RMB|[A-Za-z_]\w*[.:=][^\]]+)$', inner
                ))
                if not looks_like_code:
                    return val
            if val in by_value:
                return by_value[val]
            counter[0] += 1
            key = ph_fmt.format(n=counter[0])
            placeholders[key] = val
            by_value[val] = key
            return key

        return self._PROTECT_RE.sub(replacer, text), placeholders

    def _protect_escapes(self, text):
        """
        يحمي تسلسلات الهروب فقط (\\n \\t \\\\ \\uXXXX …) دون بقية الأكواد.

        تُستخدم في وضع "بلا Clean" حيث تُعرض الوسوم والمتغيرات للـ AI كما هي،
        لكن تسلسلات الهروب تبقى كوداً برمجياً لا يجوز أن يلمسه النموذج.
        """
        if not text:
            return text, {}
        placeholders = {}
        by_value = {}
        counter = [0]
        ph_fmt = self._get_ph_format()

        def replacer(m):
            val = m.group(0)
            if val in by_value:
                return by_value[val]
            counter[0] += 1
            key = ph_fmt.format(n=counter[0])
            placeholders[key] = val
            by_value[val] = key
            return key

        return self._ESC_RE.sub(replacer, text), placeholders

    @staticmethod
    def _key_regex(keys):
        """regex يطابق المفاتيح الأطول أولاً (حتى لا يطابق %1 داخل %10)."""
        ordered = sorted(keys, key=len, reverse=True)
        return re.compile("|".join(re.escape(k) for k in ordered)) if ordered else None

    def _count_keys(self, text, keys):
        """عدد مرات ظهور كل مفتاح، مع تفضيل المفتاح الأطول."""
        counts = {k: 0 for k in keys}
        rx = self._key_regex(keys)
        if rx:
            for m in rx.finditer(text):
                counts[m.group(0)] += 1
        return counts

    def _placeholder_variants(self, key):
        num_m = re.search(r'\d+', key)
        if not num_m:
            return []
        n = num_m.group()
        variants = []
        for _, fmt in getattr(self, '_ph_styles', []):
            try:
                variants.append(fmt.format(n=n))
            except Exception:
                _swallowed()
        variants += [
            f"\u27ea {n} \u27eb", f"\u00ab{n}\u00bb", f"\u2039{n}\u203a",
            f"({n})", f"[{n}]", f"<{n}>", "{" + n + "}", f"[tag{n}]",
            f"TAG{n}", f"tag{n}", f"VAR{n}", f"[[{n}]]", f"{{{{{n}}}}}",
            f"##{n}##", f"__{n}__",
        ]
        seen = set()
        return [v for v in variants if v != key and not (v in seen or seen.add(v))]

    def _normalize_placeholders(self, text, expected):
        """
        Fuzzy normalize: إذا نقص placeholder في رد الـ AI (غيّر شكله)،
        أعده إلى شكله الأصلي قبل فحص العدّ.
        """
        counts = self._count_keys(text, expected.keys())
        for key, want in expected.items():
            if counts.get(key, 0) >= want:
                continue
            for v in self._placeholder_variants(key):
                while counts[key] < want and v in text and v not in expected:
                    text = text.replace(v, key, 1)
                    counts[key] += 1
                if counts[key] >= want:
                    break
        return text

    def _restore_codes(self, text, placeholders):
        """
        يُعيد الكودات الأصلية في تمريرة واحدة (المفاتيح الأطول أولاً).
        الاستعادة حرفية دون إدخال مسافات؛ والتطبيع المرن يتم قبلها
        عبر _normalize_placeholders.
        """
        if not placeholders:
            return text
        rx = self._key_regex(placeholders.keys())
        return rx.sub(lambda m: placeholders[m.group(0)], text)

    def _verify_placeholders(self, placeholders, restored_text, expected=None):
        """يُرجع قائمة الكودات المفقودة (أو ناقصة العدد) بعد الاستعادة."""
        missing = []
        for key, orig in placeholders.items():
            need = max(1, (expected or {}).get(key, 1))
            if restored_text.count(orig) < need:
                missing.append(orig)
        return missing

    # أشكال الـ placeholders التي لا يمكن أن ترد في نص ترجمة عادي.
    # الأشكال الملتبسة ({N} و%N و<N>) مستثناة لأن %(5) و{5} شائعة في النصوص.
    _STRICT_PH_SHAPES = (
        r'⟪\d+⟫',
        r'\{\{\d+\}\}',
        r'##\d+##',
        r'__\d+__',
        r'\[\[\d+\]\]',
    )

    def _find_stray_placeholders(self, text, expected_keys):
        """
        يكشف الـ placeholders التي لم يطلبها الـ AI (أي أنها لم تكن في الـ Prompt).

        بدون هذا الفحص كانت الصفوف التي لا تحتوي أكواداً محمية تمرّ بلا تحقق،
        فيتسرّب إلى الملف ما اخترعه النموذج من رموز مثل ⟪7⟫.
        """
        if not text:
            return []
        expected_nums = set()
        for key in expected_keys or ():
            num = re.search(r'\d+', key)
            if num:
                expected_nums.add(num.group())

        patterns = list(self._STRICT_PH_SHAPES)
        # نمط المستخدم المختار إن كان من الأشكال غير الملتبسة
        idx = self.cmb_ph_style.currentIndex() if hasattr(self, "cmb_ph_style") else 0
        if 0 <= idx < len(self._ph_styles):
            label = self._ph_styles[idx][0]
            if label in ("⟪N⟫", "[[N]]", "{{N}}", "##N##", "__N__"):
                # escape أولاً: شكل [[N]] بلا هروب يُقرأ في re كمجموعة متداخلة
                # فيتحوّل إلى «محرف من [ \d + ثم ]» ولا يطابق [[7]] أبداً
                patterns.append(re.escape(label).replace("N", r"\d+"))

        stray = []
        seen = set()
        for pat in patterns:
            for m in re.finditer(pat, text):
                token = m.group(0)
                num = re.search(r'\d+', token)
                if num and num.group() in expected_nums:
                    continue
                if token in seen:
                    continue
                seen.add(token)
                stray.append(token)
        return stray

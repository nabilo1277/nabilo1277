#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبارات نضج شاملة لحماية الوسوم، حارس المخرجات، الفحص الآلي، ومعالجة العربية."""

import unittest

from qa.checker import QAChecker
from translation_engine import inline_tags, output_guard
from translation_engine.text_protector import TextProtector
from utils import arabic_support, ltr_game_flip


class TagProtectionMaturityTests(unittest.TestCase):
    def test_roundtrip_real_world_game_strings(self):
        tp = TextProtector()
        cases = [
            "<color=#FF0000>Warning:</color> Low health ({0}%)",
            '<sprite name="btn_a"> Press to jump',
            "<b>{player}</b> dealt <c=red>%d</c> damage!",
            "<size=24><b>Title</b></size>",
            "Score: %+08.2f points",
            "Player %1$s won %2$d of %3$d rounds",
            "Discount: 50%% off!",
            "Hello {name}, level {level:D2} / {max:.0f}",
            "{{double_braces}} and {single}",
            r"\C[2]Hero\C[0] gained \V[10] \G!\!",
            r"\N[1] used \I[5]Potion\.",
            "[color=#00ff00][b]Quest Complete[/b][/color]",
            "Press [KEY_JUMP] or [btn=A]",
            "Line 1\\nLine 2\\tTabbed\\r\\nLine 3",
            "Line 1\nLine 2\r\nLine 3",
            "ATK &gt; DEF &amp; HP &lt; 100",
            "item_{0}_count",
            "foo_<b>bar</b>_baz",
            "prefix_%d_suffix",
            "<b>{0}</b>",
            "<i>[NAME]</i>",
            "{a}{b}",
            "Hello<>World</>!",
            "First<br/>Second<hr/>Third",
            "Cost: ${price} ($gold)",
        ]
        for s in cases:
            with self.subTest(source=s):
                prot = tp.protect(s)
                rest = tp.unprotect(prot, source=s)
                self.assertEqual(rest, s)

    def test_mangled_placeholder_recovery_and_literal_escapes(self):
        tp = TextProtector()
        orig = "Press <color=#FF0000>{0}</color> to deal %d damage!"
        prot = tp.protect(orig)
        state = dict(tp._placeholders)
        positions = dict(tp._placeholder_positions)

        # أرقام عربية هندية + أقواس/مسافات
        ar_mangled = prot.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
        ar_fixed = output_guard.fix_placeholders(prot, ar_mangled)
        self.assertEqual(
            tp.unprotect(ar_fixed, state=state, positions=positions, source=prot),
            orig,
        )

        # تشويه بأقواس مربعة ودائرية مع إبقاء الرموز السليمة
        bracket_mangled = prot.replace("__1__", "[1]").replace("__2__", "( 2 )")
        bracket_fixed = output_guard.fix_placeholders(prot, bracket_mangled)
        self.assertEqual(bracket_fixed, prot)

        # عدم المساس بـ (1) أو [2] إذا كان الرمز الأصلي سليماً أصلاً
        safe_src = "__1__ test"
        safe_out = "__1__ (1) test"
        self.assertEqual(output_guard.fix_placeholders(safe_src, safe_out), safe_out)

        # عدم تحويل \n الحرفية إلى سطر جديد عند مسار re.sub الاحتياطي
        tp2 = TextProtector()
        esc_orig = "Line1\\nLine2"
        esc_prot = tp2.protect(esc_orig)
        esc_mangled = esc_prot.replace("__1__", "_1_")
        self.assertEqual(tp2.unprotect(esc_mangled, source=esc_prot), esc_orig)

        # إعادة زرع الرمز المحذوف
        deleted = prot.replace("__1__", "")
        reinserted = tp.unprotect(deleted, state=state, positions=positions, source=prot)
        self.assertIn("{0}", reinserted)

    def test_inline_tags_detects_percent_and_html_entities(self):
        self.assertIn("%%", inline_tags.tag_list("Discount: 50%% off!"))
        missing, extra = inline_tags.diff_tags("Discount: 50%% off!", "خصم: 50%!")
        self.assertEqual(missing, ["%%"])
        self.assertEqual(extra, [])

        ent_tags = inline_tags.tag_list("ATK &gt; DEF &amp; HP &#160; &#x20;")
        self.assertEqual(ent_tags, ["&gt;", "&amp;", "&#160;", "&#x20;"])
        m2, e2 = inline_tags.diff_tags("ATK &amp; DEF", "الهجوم و الدفاع")
        self.assertEqual(m2, ["&amp;"])
        self.assertEqual(e2, [])

    def test_arabic_support_and_ltr_flip(self):
        self.assertTrue(arabic_support.reshape("\u064eمرحبا").startswith("\u064e"))
        self.assertEqual(arabic_support.reshape("\u064e\u0651لا"), "\u064e\u0651\ufefb")
        self.assertEqual(arabic_support.reshape("كـتاب"), "ﻛـﺘﺎﺏ")

        f_lit = ltr_game_flip.flip_for_ltr_game("السطر الأول\\nالسطر الثاني")
        f_real = ltr_game_flip.flip_for_ltr_game("السطر الأول\nالسطر الثاني")
        self.assertEqual(f_lit.split("\\n"), f_real.split("\n"))

    def test_qa_checker_catches_tag_and_quality_issues(self):
        checker = QAChecker()
        entries = [
            {"key": "ok", "value": "Hello {0}!", "translated": "مرحباً {0}!"},
            {"key": "missing_ph", "value": "Hello {0}!", "translated": "مرحباً!"},
            {"key": "extra_ph", "value": "Hello!", "translated": "مرحباً {0}!"},
            {"key": "broken_tag", "value": "<b>Start</b>", "translated": "<b>ابدأ"},
            {"key": "ph_in_word", "value": "You have {0} coins", "translated": "لديك ع{0}ملات"},
        ]
        report = checker.check(entries, file_name="test.json")
        by_key = {}
        for iss in report.issues:
            by_key.setdefault(iss.key, set()).add(iss.rule_id)

        self.assertNotIn("ok", by_key)
        self.assertTrue(by_key.get("missing_ph"), "Expected issue on missing_ph")
        self.assertTrue(by_key.get("extra_ph"), "Expected issue on extra_ph")
        self.assertTrue(by_key.get("broken_tag"), "Expected issue on broken_tag")
        self.assertIn("QA062", by_key.get("ph_in_word", set()))


if __name__ == "__main__":
    unittest.main(verbosity=2)

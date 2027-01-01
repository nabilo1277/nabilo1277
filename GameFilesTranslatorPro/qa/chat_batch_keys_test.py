#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبار صيغة المفتاح في مترجم المحادثة (بلا Qt):  python -m qa.chat_batch_keys_test"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GTP_PORTABLE", "1")

from utils import chat_batch as C  # noqa: E402


def entries(keys_vals):
    return [{"key": k, "value": v, "translated": "", "status": ""} for k, v in keys_vals]


DATA = [
    ("hint_engine_title", "Start the engine"),
    ("hint_engine_text", "Use $KEY_engine$ to start the engine."),
    ("hint_lights_text", "Use $KEY_light$ to activate lights.<br>Cycle modes."),
]


def make(use_keys, data=DATA):
    es = entries(data)
    b = C.build_batch(es, list(range(len(es))), 40, C.Codec(0), clean=True, use_keys=use_keys)
    return es, b


class KeyMode(unittest.TestCase):
    def test_prompt_uses_keys_and_reply_maps_back_out_of_order(self):
        es, b = make(True)
        self.assertTrue(b.use_keys)
        p = C.build_prompt(b, C.PromptOptions())
        self.assertIn("hint_engine_text|Use ⟪1⟫ to start the engine.", p)
        self.assertIn("hint_lights_text|Use ⟪1⟫ to activate lights.⟪2⟫Cycle modes.", p)
        self.assertIn("KEY|TRANSLATION", p)
        self.assertNotIn("\n1|", p)
        self.assertEqual(list(b.items[1].placeholders.values()), ["$KEY_engine$"])   # حماية صيغة SCS
        ph = list(b.items[1].placeholders)[0]
        a, br = list(b.items[2].placeholders)[:2]
        reply = ("```\n"
                 "hint_lights_text|استخدم {a} لتشغيل الأضواء.{br}تنقّل بين الأوضاع.\n"   # خارج الترتيب
                 "hint_engine_title|تشغيل المحرّك\n"
                 "**hint_engine_text**|استخدم {b} لتشغيل المحرّك.\n"
                 "```").format(a=a, br=br, b=ph)
        res = C.parse_response(b, reply)
        self.assertEqual(sorted(res.ok), [1, 2, 3], res.problems)
        self.assertIn("$KEY_engine$", res.ok[2])           # الكود المحمي عاد
        self.assertIn("<br>", res.ok[3])
        # النموذج غيّر المتغير ⇒ يُرفض السطر بدل أن يمر
        bad = C.parse_response(b, "hint_engine_text|استخدم $KEY_engin$ لتشغيل المحرّك.\n")
        self.assertNotIn(2, bad.ok)
        self.assertFalse(res.rejected)

    def test_unknown_key_is_missing_not_misapplied(self):
        es, b = make(True)
        res = C.parse_response(b, "hint_engine_title|تشغيل المحرّك\nwrong_key|نص\n")
        self.assertEqual(list(res.ok), [1])
        self.assertIn(2, res.problems)
        self.assertIn(3, res.problems)

    def test_fallback_to_numbers(self):
        for bad in ([("a b", "Hello there")], [("", "Hello")], [("k", "Hello"), ("k", "World")], [("123", "Hi")]):
            es, b = make(True, bad)
            self.assertFalse(b.use_keys)
            self.assertTrue(b.keys_note)
            self.assertIn("\n1|", "\n" + C.build_prompt(b, C.PromptOptions()))

    def test_numbers_mode_unchanged_and_toggle_after_partial(self):
        es, b = make(False)
        self.assertIn("1|Start the engine", C.build_prompt(b, C.PromptOptions()))
        res = C.parse_response(b, "1|تشغيل المحرّك\n")
        C.absorb(b, res)
        self.assertTrue(C.set_key_mode(b, True))            # بعد قبول جزء
        rep = C.build_prompt(b, C.PromptOptions(), repair=True)
        self.assertIn("hint_engine_text|", rep)
        self.assertNotIn("hint_engine_title|", rep)          # المقبول لا يُعاد
        res = C.parse_response(b, "hint_engine_title|مكرر\nhint_engine_text|x\n")
        self.assertIn(1, [n for n in b.accepted])            # الرقم الداخلي ما زال يعمل


if __name__ == "__main__":
    unittest.main()

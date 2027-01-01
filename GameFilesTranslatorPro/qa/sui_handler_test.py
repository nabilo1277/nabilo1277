#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبار معالج SCS .sui — لا يحتاج Qt ولا ملف لعبة:

    python -m qa.sui_handler_test
    python -m qa.sui_handler_test --sample /path/to/localization.sui   # + ملفك الحقيقي
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GTP_PORTABLE", "1")

from file_handlers import SuiHandler, handler_for_path  # noqa: E402

SAMPLE = (
    '#+ Name of language\n\n'
    '\tkey[]: "lang_name"\n\tval[]: "English"\n\n'
    '#!{\n\tkey[]: "url"\n\tval[]: "https://example.com/x"\n#!}\n\n'
    '\tkey[]: "usa.mbd"\n\tval[]: "California" # DONTLOCALIZE\n\n'
    '\tkey[]: "loading"\n\tval[]: "LOADING ..." #+ Text on the loading screen.\n\n'
    '\tkey[] : "q"\n\tval[] : "Say \\"hi\\" to $NAME$"\n\n'
    '\tkey[]: "color"\n\tval[]: "FF00FFBB"\n\n'
    '\tkey[]: "ref"\n\tval[]: "@@some_label@@ - @@other@@"\n\n'
    '#\tval[]: "commented out"\n'
    '\tkey[]: "nl"\n\tval[]: "Line1\\nLine2"\n'
)


class SuiTests(unittest.TestCase):
    def _write(self, text, name="localization.sui", newline="\n"):
        d = tempfile.mkdtemp(prefix="gtp ترجمة ")
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace("\n", newline))
        return p

    def test_registry_and_rules(self):
        p = self._write(SAMPLE)
        self.assertIs(type(handler_for_path(p)), SuiHandler)
        h = SuiHandler()
        e = h.load(p)
        self.assertEqual([x["key"] for x in e], ["lang_name", "loading", "q", "nl"])
        self.assertEqual(e[1]["context"], "Text on the loading screen.")
        self.assertEqual(e[2]["value"], 'Say \\"hi\\" to $NAME$')
        self.assertEqual(h.skipped, {"dontlocalize": 1, "links": 1, "nonlinguistic": 2})

    def test_identity_save_and_roundtrip(self):
        for nl in ("\n", "\r\n"):
            p = self._write(SAMPLE, newline=nl)
            raw = open(p, "rb").read()
            h = SuiHandler()
            e = h.load(p)
            out = p + ".out"
            h.save(out, e, "utf-8")
            self.assertEqual(open(out, "rb").read(), raw)            # بلا ترجمة = مطابق بايت ببايت
            e[0]["translated"] = 'العربية "تجربة"\nسطر'
            e[1]["translated"] = "جارٍ التحميل ..."
            h.save(out, e, "utf-8")
            got = open(out, "rb").read()
            self.assertEqual(got.count(b"\n"), got.count(b"\r\n") if nl == "\r\n" else got.count(b"\n"))
            back = SuiHandler().load(out)
            self.assertEqual(len(back), len(e))
            for a, b in zip(e, back):
                self.assertEqual(b["value"], h.expected_readback(a, a.get("translated") or a["value"]))
            text = got.decode("utf-8")
            self.assertIn("#+ Text on the loading screen.", text)     # التعليق محفوظ
            self.assertIn("# DONTLOCALIZE", text)

    def test_not_a_localization_file(self):
        p = self._write('SiiNunit\n{\ntruck : t\n{\n name: "a"\n}\n}\n', "def.sui")
        self.assertFalse(SuiHandler.can_handle(p))
        with self.assertRaises(ValueError):
            SuiHandler().load(p)


def _real(sample):
    h = SuiHandler()
    e = h.load(sample)
    out = tempfile.mkdtemp() + "/o.sui"
    h.save(out, e, h.encoding)
    assert open(out, "rb").read() == open(sample, "rb").read()
    for x in e:
        x["translated"] = "ترجمة \"س\"\nص"
    h.save(out, e, "utf-8")
    back = SuiHandler().load(out)
    assert len(back) == len(e) and all(
        b["value"] == h.expected_readback(a, a["translated"]) for a, b in zip(e, back))
    print("real file: %d entries, skipped %s, round-trip OK" % (len(e), h.skipped))


if __name__ == "__main__":
    if "--sample" in sys.argv:
        i = sys.argv.index("--sample")
        _real(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    unittest.main()

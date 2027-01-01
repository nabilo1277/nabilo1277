#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبارات انحدار لإصلاحات معالجات JSON وJsonFields وCSV."""

import os
import tempfile
import unittest

from file_handlers.csv_handler import CsvHandler
from file_handlers.json_fields_handler import JsonFieldsHandler
from file_handlers.json_handler import JsonHandler


class JsonCsvIniFixesTest(unittest.TestCase):
    def test_json_mixed_line_endings_preserved_with_translation(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mix.json")
            out = os.path.join(d, "mix_out.json")
            raw = b'{\n  "a": "Hello",\r\n  "b": "World"\n}\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = JsonHandler()
            entries = h.load(p)
            entries[0]["translated"] = "مرحبا"
            h.save(out, entries, encoding="utf-8")
            with open(out, "rb") as f:
                got = f.read()
            expected = b'{\n  "a": "\xd9\x85\xd8\xb1\xd8\xad\xd8\xa8\xd8\xa7",\r\n  "b": "World"\n}\n'
            self.assertEqual(got, expected)

    def test_json_fields_saves_all_jsonl_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "lines.json")
            out = os.path.join(d, "lines_out.json")
            raw = (
                '{"id": 1, "text": "First line"}\n'
                '{"id": 2, "text": "Second line"}\n'
                '{"id": 3, "text": "Third line"}\n'
            )
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(raw)
            h = JsonFieldsHandler({
                "type": "json_fields", "name": "test",
                "translate": ["text"], "context": [],
                "signature": ["id", "text"], "extensions": [".json"],
            })
            entries = h.load(p)
            for e in entries:
                e["translated"] = "ترجمة " + e["value"]
            h.save(out, entries, encoding="utf-8")
            with open(out, "r", encoding="utf-8") as f:
                got = f.read()
            self.assertIn('"text": "ترجمة First line"', got)
            self.assertIn('"text": "ترجمة Second line"', got)
            self.assertIn('"text": "ترجمة Third line"', got)

    def test_csv_preserves_cell_leading_and_trailing_spaces(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sp.csv")
            out = os.path.join(d, "sp_out.csv")
            raw = b'key,text\n"k1","  Hello  "\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = CsvHandler()
            entries = h.load(p)
            entries[0]["translated"] = "مرحبا"
            h.save(out, entries, encoding="utf-8")
            with open(out, "r", encoding="utf-8") as f:
                got = f.read()
            self.assertEqual(got, 'key,text\n"k1","  مرحبا  "\n')


    def test_json_literal_backslash_n_not_turned_into_newline(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bs.json")
            out = os.path.join(d, "bs_out.json")
            raw = '{"path": "Open C:\\\\new\\\\test"}\n'.encode("utf-8")
            with open(p, "wb") as f:
                f.write(raw)
            h = JsonHandler()
            entries = h.load(p)
            self.assertEqual(entries[0]["value"], r"Open C:\new\test")
            entries[0]["translated"] = r"افتح C:\new\test"
            h.save(out, entries, encoding="utf-8")
            with open(out, "r", encoding="utf-8") as f:
                got = json.load(f)
            self.assertEqual(got["path"], r"افتح C:\new\test")

    def test_json_real_newline_still_unflattened(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "nl.json")
            out = os.path.join(d, "nl_out.json")
            raw = '{"msg": "Line 1\\nLine 2"}\n'.encode("utf-8")
            with open(p, "wb") as f:
                f.write(raw)
            h = JsonHandler()
            entries = h.load(p)
            self.assertEqual(entries[0]["value"], r"Line 1\nLine 2")
            entries[0]["translated"] = r"السطر 1\nالسطر 2"
            h.save(out, entries, encoding="utf-8")
            with open(out, "r", encoding="utf-8") as f:
                got = json.load(f)
            self.assertEqual(got["msg"], "السطر 1\nالسطر 2")

    def test_json_fields_literal_backslash_n_preserved(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bsf.json")
            out = os.path.join(d, "bsf_out.json")
            raw = '{"path": "Open C:\\\\new\\\\test"}\n'.encode("utf-8")
            with open(p, "wb") as f:
                f.write(raw)
            h = JsonFieldsHandler({
                "type": "json_fields", "name": "test",
                "translate": ["path"], "context": [],
                "signature": ["path"], "extensions": [".json"],
            })
            entries = h.load(p)
            entries[0]["translated"] = r"افتح C:\new\test"
            h.save(out, entries, encoding="utf-8")
            with open(out, "r", encoding="utf-8") as f:
                got = json.load(f)
            self.assertEqual(got["path"], r"افتح C:\new\test")


if __name__ == "__main__":
    unittest.main(verbosity=2)

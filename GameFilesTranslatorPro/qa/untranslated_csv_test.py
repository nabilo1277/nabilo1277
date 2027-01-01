#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبار تصدير/استيراد غير المترجم بـ CSV/TSV (بلا Qt):  python -m qa.untranslated_csv_test"""
import csv
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GTP_PORTABLE", "1")

from utils import untranslated_io as U  # noqa: E402

ENTRIES = [
    {"key": "a", "value": "Hello, world; this has commas, and semicolons;", "context": "greeting"},
    {"key": "b", "value": 'Say "hi"\nnext line', "context": ""},
    {"key": "c", "value": "Plain", "context": "note\nwith newline"},
]


def dump(header, rows, delim):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delim, lineterminator="\r\n")
    w.writerow(header)
    w.writerows(rows)
    return "﻿" + buf.getvalue()


class CsvExport(unittest.TestCase):
    def test_header_and_context_column(self):
        h, rows = U.export_table_rows(ENTRIES, [0, 1, 2], with_context=False)
        self.assertEqual(h, ["ID", "Source_EN", "Target_AR"])
        h, rows = U.export_table_rows(ENTRIES, [0, 1, 2], with_context=True)
        self.assertEqual(h, ["ID", "Source_EN", "Context", "Target_AR"])
        self.assertEqual(rows[0][2], "greeting")
        self.assertEqual(rows[2][2], "note with newline")        # سطر واحد
        self.assertEqual(rows[1][1], 'Say "hi"\\nnext line')     # \n حرفية

    def test_delimiter_from_header_not_from_comma_count(self):
        h, rows = U.export_table_rows(ENTRIES, [0, 1, 2], with_context=True)
        for delim in (",", ";", "\t"):
            text = dump(h, rows, delim)
            self.assertEqual(U.detect_delimiter(text), delim)

    def test_roundtrip_all_delimiters_and_context_ignored(self):
        for ctx in (False, True):
            h, rows = U.export_table_rows(ENTRIES, [0, 1, 2], with_context=ctx)
            for delim in (",", ";", "\t"):
                filled = [list(r) for r in rows]
                for r in filled:
                    r[-1] = "ترجمة, \"س\"; " + r[0]
                kv = U.parse_tsv_text(dump(h, filled, delim))
                self.assertEqual(kv, {"a": 'ترجمة, "س"; a', "b": 'ترجمة, "س"; b', "c": 'ترجمة, "س"; c'},
                                 (ctx, delim))
                self.assertEqual(U.parse_tsv_ordered(dump(h, filled, delim)),
                                 ['ترجمة, "س"; a', 'ترجمة, "س"; b', 'ترجمة, "س"; c'])


if __name__ == "__main__":
    unittest.main()

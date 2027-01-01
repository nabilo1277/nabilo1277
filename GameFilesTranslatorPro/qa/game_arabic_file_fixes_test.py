"""Regression tests for Arabic preparation and function-call file saving.

Run: python -m qa.game_arabic_file_fixes_test
Synthetic data only. For the user's real source and progress, use the
separate integration test and do not distribute the user's private files.
"""
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from file_handlers.filter_core import round_trip_check
from file_handlers.txt_handler import TxtHandler
from utils import game_arabic as GA
from utils.ltr_game_flip import PROTECT_RE


class ArabicPreparationTests(unittest.TestCase):
    def test_arabic_in_angles_inside_color_tag(self):
        text = '<color=#bbbbbbff><خانة فارغة></color>'
        self.assertEqual(PROTECT_RE.findall(text), ['<color=#bbbbbbff>', '</color>'])
        prepared = GA.prepare(text)
        self.assertNotEqual(prepared, text)
        self.assertEqual(GA.state(prepared), GA.PREPARED)
        self.assertEqual(PROTECT_RE.findall(prepared), ['<color=#bbbbbbff>', '</color>'])
        self.assertEqual(GA.unprepare(prepared), text)
        self.assertEqual(GA.visible_len(text), GA.visible_len(prepared))
        self.assertEqual(GA.visible_len(text), len('<خانة فارغة>'))

    def test_markup_and_placeholders_preserved(self):
        text = '<b>مرحباً {player}</b> ${name} %s [TAG_1] <sprite name=أحمد>'
        result = GA.prepare(text)
        self.assertEqual(Counter(PROTECT_RE.findall(text)), Counter(PROTECT_RE.findall(result)))
        self.assertLess(result.index('<b>'), result.index('</b>'))
        self.assertEqual(GA.prepare(result), result)
        e = {'translated': text}
        self.assertTrue(GA.prepare_entry(e, GA.Options()))
        self.assertFalse(GA.prepare_entry(e, GA.Options()))
        self.assertTrue(GA.unprepare_entry(e))
        self.assertEqual(e['translated'], text)


class FunctionCallSaveTests(unittest.TestCase):
    def load(self, path):
        h = TxtHandler(); entries = h.load(str(path))
        self.assertEqual(h.detected_pattern, 'function_call')
        return h, entries

    def test_spaces_tabs_newline_and_skeleton(self):
        srcdata = (b'\xef\xbb\xbf// header\r\n'
                   b'String ( "one" , "First" , 7 )\r\n'
                   b'String("two","First\r\nsecond\r\nthird")\n'
                   b'String("three","Unchanged")\r\n')
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt'; out=Path(td)/'out.txt'; src.write_bytes(srcdata)
            h, es=self.load(src)
            es[0]['translated']='  أهلاً  \t'
            es[1]['translated']='سطر واحد'
            h.save(str(out),es,h.encoding)
            expected = (b'\xef\xbb\xbf// header\r\nString ( "one" , "' +
                        '  أهلاً  \t'.encode() + b'" , 7 )\r\nString("two","' +
                        'سطر واحد'.encode() + b'")\nString("three","Unchanged")\r\n')
            self.assertEqual(out.read_bytes(), expected)
            _, reloaded=self.load(out)
            self.assertEqual(reloaded[0]['value'],'  أهلاً  \t')
            self.assertEqual(reloaded[1]['value'],'سطر واحد')
            self.assertEqual(src.read_bytes(),srcdata)

    def test_translated_newline_quote_and_backslash(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt'; out=Path(td)/'out.txt'
            src.write_text('String("id","Hello")\n',encoding='utf-8')
            h,es=self.load(src)
            es[0]['translated']='سطر "أ"\\nثاني \\path  '
            h.save(str(out),es,h.encoding)
            _, again=self.load(out)
            self.assertEqual(again[0]['value'],es[0]['translated'])

    def test_no_change_exact_even_when_translated_equals_source(self):
        data=b'\xef\xbb\xbfString ( "x" , "A\\\\B" )\r\nString("y","Hello")\n'
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt'; out=Path(td)/'out.txt'; src.write_bytes(data)
            h,es=self.load(src)
            for e in es:e['translated']=e['value']
            h.save(str(out),es,h.encoding)
            self.assertEqual(out.read_bytes(),data)

    def test_duplicate_values_and_duplicate_keys_edited_independently(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt'; out=Path(td)/'out.txt'
            src.write_text('String("dup","Same")\nString("dup","Same")\nString("other","Same")\n')
            h,es=self.load(src); es[1]['translated']='مختلف'
            h.save(str(out),es,h.encoding)
            _,again=self.load(out)
            self.assertEqual([e['value'] for e in again],['Same','مختلف','Same'])

    def test_wrong_key_raises_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt'; out=Path(td)/'out.txt';src.write_text('String("x","Start")\n')
            h,es=self.load(src);es[0]['key']='bad';es[0]['translated']='ابدأ'
            with self.assertRaises(ValueError): h.save(str(out),es,h.encoding)
            self.assertFalse(out.exists())

    def test_utf16_bom(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt';out=Path(td)/'out.txt';src.write_bytes('String("x","Start")\r\n'.encode('utf-16'))
            h,es=self.load(src);es[0]['translated']='  ابدأ  '
            h.save(str(out),es,h.encoding)
            _,again=self.load(out)
            self.assertEqual(again[0]['value'],'  ابدأ  ')
            self.assertTrue(out.read_bytes().startswith(b'\xff\xfe'))

    def test_function_roundtrip_checks_spaces_exactly(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt';src.write_text('String("x","Start")\n')
            with patch('file_handlers.filter_core.pseudo_translate', return_value='  اختبار  '):
                rep=round_trip_check(TxtHandler,str(src))
            self.assertTrue(rep.ok, rep.problems)
            class BadExpected(TxtHandler):
                def expected_readback(self, entry, text): return text + ' '
            rep=round_trip_check(BadExpected,str(src))
            self.assertFalse(rep.ok)
            self.assertTrue(rep.problems)

    def test_utf8_preserves_bom_even_when_saving_as_utf8(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'in.txt';out=Path(td)/'out.txt';src.write_bytes(b'\xef\xbb\xbfString("x","Start")\r\n')
            h,es=self.load(src);es[0]['translated']='ابدأ'
            h.save(str(out),es,'utf-8')
            self.assertTrue(out.read_bytes().startswith(b'\xef\xbb\xbf'))

if __name__=='__main__': unittest.main(verbosity=2)

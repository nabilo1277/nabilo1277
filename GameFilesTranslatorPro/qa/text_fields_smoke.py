"""Regression tests for the text-role wizard.

python -m qa.text_fields_smoke [--sample /path/to/localization.sui] [--gui]
GUI tests use Qt's offscreen platform; the sample is never modified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from utils.text_fields import (discover_fields, parse_field, fields_pattern,
                               field_is_excluded, encode_field_translation)
from file_handlers.txt_handler import TxtHandler
from file_handlers.filter_core import round_trip_check
from utils.custom_patterns import pick_pattern, save_patterns, load_patterns
from utils.wizard_helpers import generate_text_pattern, text_pattern_problem


def handler(pattern):
    h = TxtHandler()
    h.custom_pattern = pattern
    h.detected_pattern = pattern['name']
    h._pattern_forced = True
    return h


class TextFieldTests(unittest.TestCase):
    def test_discovery_and_spans(self):
        lines = ['Title: "en"', 'Key : "ID"', '\tValue: "Hello \\"friend\\"" #+ note',
                 'Value=Plain text # comment', "Value: 'Other text'", '# Value: "hidden"']
        data = discover_fields(lines)
        self.assertEqual(data['Value']['count'], 3)
        self.assertEqual(list(data), ['Title', 'Key', 'Value'])
        for line in lines[:-1]:
            f = parse_field(line)
            self.assertEqual(line[f.start:f.end], f.value)

    def test_malformed_and_comments_rejected(self):
        for line in ['# Value: "bad"', '; Value=bad', '// Value=bad', '-- Value=bad',
                     'Value: "unterminated', 'Value: "x" other="y"', '{}', 'plain text']:
            self.assertIsNone(parse_field(line), line)

    def test_quoted_names_unicode_and_tabs(self):
        for line, name in [('"Display Name" : "Hello"', 'Display Name'),
                           ("'Value'='Hello'", 'Value'), ('نص: "مرحبا"', 'نص'),
                           ('Value\tHello', 'Value'), ('Value\t : "Hello"', 'Value'),
                           ('val[]: "Hello"', 'val[]'), ('text[1]: "Hello"', 'text[1]')]:
            self.assertEqual(parse_field(line).name, name)
            p = fields_pattern('test', {name: 'translate'})
            self.assertFalse(text_pattern_problem(p))
            import re
            self.assertIsNotNone(re.search(p['detect'], line))

    def test_filters_toggle(self):
        for value in ['"https://example.org"', '"www.example.org"', '"X" # DONTLOCALIZE',
                      '"123"', '"★"', '""', '" "']:
            f = parse_field('Value: ' + value)
            self.assertTrue(field_is_excluded(f, {}))
            self.assertFalse(field_is_excluded(f, dict(links=False, dontlocalize=False, nonlinguistic=False)))
        self.assertFalse(field_is_excluded(parse_field('Value: "Hello" #+ Note'), {}))
        self.assertFalse(field_is_excluded(parse_field('Value: "DONTLOCALIZE is text"'), {}))

    def test_no_selection(self):
        self.assertIsNone(fields_pattern('none', {'Title': 'ignore', 'Key': 'key'}))

    def test_roundtrip_and_ignored_bytes(self):
        source = ('# header\r\nTitle: "en"\r\nKey: "id1"\r\n'
                  ' Value : "Hello \\"friend\\"" #+ comment\r\n'
                  "Value='Other text'\r\nValue=Plain text # inline\r\n"
                  'Value: "https://example.com"\r\nValue: "X" # DONTLOCALIZE\r\n'
                  'Value: "123"\r\nUnknown: "untouched"\r\n')
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'test.cfg'; src.write_bytes(source.encode())
            for name in ['fields', 'plain_text', 'key_value_colon']:
                p = fields_pattern(name, {'Title': 'ignore', 'Key': 'key', 'Value': 'translate'})
                rep = round_trip_check(lambda p=p: handler(p), str(src), '"', max_checked=10000)
                self.assertTrue(rep.ok, rep.summary_ar())
                self.assertEqual(rep.entries, 3)
                h = handler(p); entries = h.load(str(src))
                self.assertTrue(all(e['key'] == 'id1' for e in entries))
                for e in entries:
                    e['translated'] = 'ترجمة "quote" \'single\'\nسطر # not a comment \\'
                dest = Path(tmp) / 'out.cfg'; h.save(str(dest), entries, h.encoding)
                after = dest.read_bytes().splitlines(keepends=True)
                before = src.read_bytes().splitlines(keepends=True)
                self.assertEqual(len(before), len(after))
                chosen = {e['line'] for e in entries}
                for n, (a, b) in enumerate(zip(before, after), 1):
                    if n not in chosen:
                        self.assertEqual(a, b)
                reloaded = handler(p).load(str(dest))
                self.assertEqual(len(reloaded), len(entries))
                self.assertEqual([e['value'] for e in reloaded],
                                 [h.expected_readback(e, e['translated']) for e in entries])

    def test_two_translated_fields_and_unknown_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.txt'
            path.write_text('Title: "en"\nKey: "k"\nValue: "Hello"\nDescription: "More"\nNew: "No"\n')
            p = fields_pattern('two', {'Value': 'translate', 'Description': 'translate'})
            entries = handler(p).load(str(path))
            self.assertEqual([e['value'] for e in entries], ['Hello', 'More'])

    def test_legacy_regex(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.txt'; path.write_text('ID="Hello"\n# comment\n')
            p = dict(generate_text_pattern('ID="Hello"', 'ID', 'Hello'),
                     name='legacy', strict=True, save_mode='inplace')
            self.assertNotIn('text_fields', p)
            self.assertTrue(round_trip_check(lambda: handler(p), str(path), '"').ok)

    def test_persistence_and_main_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.sui'; path.write_text('key[]: "id"\nval[]: "Hello"\n' * 10)
            p = fields_pattern('test', {'key[]': 'ignore', 'val[]': 'translate'})
            p['extensions'] = ['.sui']
            config = Path(tmp) / 'patterns.json'; save_patterns(str(config), [p])
            saved = load_patterns(str(config))
            self.assertEqual(saved[0]['text_fields'], p['text_fields'])
            selected, _ = pick_pattern(saved, str(path))
            self.assertEqual(selected['name'], p['name'])
            self.assertEqual(len(handler(selected).load(str(path))), 10)


def check_sample(path):
    before_hash = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    p = fields_pattern('SUI role test', {'key[]': 'ignore', 'val[]': 'translate'})
    h = handler(p); entries = h.load(path)
    assert len(entries) == 6079, len(entries)
    assert all(e['field'] == 'val[]' for e in entries)
    assert sum('#+' in e['original_line'] for e in entries) == 1899
    rep = round_trip_check(lambda: handler(p), path, '"', max_checked=10000)
    assert rep.ok, rep.summary_ar()
    assert rep.checked == 6079
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / 'out.sui'
        for e in entries:
            e['translated'] = 'اختبار "نص"\nسطر \\'
        h.save(str(dest), entries, h.encoding)
        before = Path(path).read_bytes().splitlines(keepends=True)
        after = dest.read_bytes().splitlines(keepends=True)
        selected = {e['line'] for e in entries}
        assert len(before) == len(after)
        assert all(a == b for n, (a, b) in enumerate(zip(before, after), 1) if n not in selected)
        reload = handler(p).load(str(dest))
        assert len(reload) == len(entries)
        assert [e['value'] for e in reload] == [h.expected_readback(e, e['translated']) for e in entries]
    p['text_filters'] = dict(links=False, dontlocalize=False, nonlinguistic=False)
    assert len(handler(p).load(path)) == 6092
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == before_hash
    print('SUI: 6079 entries, full round trip, ignored bytes, filters OFF=6092: PASS')


def check_gui(sample=None):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import ui.simple_wizard as wizard
    with tempfile.TemporaryDirectory() as tmp:
        if not sample:
            sample = str(Path(tmp) / 'sample.sui')
            Path(sample).write_text('key[]: "id"\nval[]: "Hello"\n' * 10)
        old = wizard.CUSTOM_PATTERNS_PATH
        wizard.CUSTOM_PATTERNS_PATH = str(Path(tmp) / 'patterns.json')
        try:
            w = wizard.SimplePatternWizard(file_path=sample, mode='text')
            assert w.cmb_text_method.currentData() == 'fields'
            assert w.current_pattern() is None
            combo = w._tf_combos['val[]']
            combo.setCurrentIndex(combo.findData('translate'))
            w._tf_refresh()
            assert w.tbl_text.rowCount() > 0
            w.txt_name.setText('GUI role test')
            w._run_check()
            assert w._last_report.ok and w.btn_save.isEnabled()
            w._do_save()
            saved = load_patterns(wizard.CUSTOM_PATTERNS_PATH)[0]
            assert saved['text_fields']['val[]'] == 'translate'
            assert saved['extensions'] == ['.sui']
            clone = wizard.SimplePatternWizard(file_path=sample, initial_pattern=saved)
            assert clone.current_pattern()['text_fields'] == saved['text_fields']
            assert clone.current_pattern()['text_filters'] == saved['text_filters']
            clone.tf_skip_links.setChecked(False)
            assert not clone.btn_save.isEnabled()
            clone._tf_apply_roles({})
            clone._tf_refresh()
            assert clone.current_pattern() is None and clone.tbl_text.rowCount() == 0
            legacy = dict(generate_text_pattern('ID="Hello"', 'ID', 'Hello'), name='legacy')
            clone.load_pattern(legacy)
            assert clone.cmb_text_method.currentData() == 'advanced'
            assert 'text_fields' not in clone.current_pattern()
            w.close(); clone.close()
            app.processEvents()
        finally:
            wizard.CUSTOM_PATTERNS_PATH = old
    print('GUI: role selection, preview, validation, save, reopen, legacy editing: PASS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sample')
    parser.add_argument('--gui', action='store_true')
    args = parser.parse_args()
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TextFieldTests))
    if not result.wasSuccessful():
        raise SystemExit(1)
    if args.sample:
        check_sample(args.sample)
    if args.gui:
        check_gui(args.sample)

"""Regression tests for pattern detection, whitespace and placeholder filtering.
Run: python -m qa.pattern_fixes_test [--gui]
All files are generated in temporary directories; no game data is modified.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from file_handlers.txt_handler import TxtHandler
from file_handlers.filter_core import round_trip_check
from utils.custom_patterns import pick_pattern, read_sample
from utils.text_fields import field_is_excluded, fields_pattern, parse_field


def handler(p):
    h = TxtHandler()
    h.custom_pattern = p
    h.detected_pattern = p['name']
    h._pattern_forced = True
    return h


class PatternFixTests(unittest.TestCase):
    def test_large_file_detection_and_sparse_floor(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'big.sui'
            # More than 4 MiB of genuine data, followed by sparse translatable text.
            path.write_bytes((b'noise=12345\n' * 360000) + b'val[]: "Hello"\nval[]: "World"\n')
            p = fields_pattern('sparse', {'val[]': 'translate'})
            from utils.custom_patterns import full_match_ratio
            ratio = full_match_ratio(p, str(path))
            self.assertGreater(ratio, 0)
            # Real wizard saves half the full-file matching ratio.
            p['min_match'] = ratio / 2
            selected, scores = pick_pattern([p], str(path))
            self.assertIsNotNone(selected, scores)
            self.assertEqual(len(handler(selected).load(str(path))), 2)

    def test_large_comment_header_detection(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'big.sui'
            path.write_bytes(b'#' + b'x' * (4 * 1024 * 1024) + b'\nval[]: "Hello"\nval[]: "World"\n')
            p = fields_pattern('big', {'val[]': 'translate'})
            selected, scores = pick_pattern([p], str(path))
            self.assertIsNotNone(selected, scores)
            self.assertEqual(len(handler(selected).load(str(path))), 2)

    def test_placeholder_filter_and_opt_out(self):
        for value in ('{player}', '{0}', '<color=red>{player}</color>', '%s', '{name} {count:02d}'):
            f = parse_field('val: "' + value + '"')
            self.assertTrue(field_is_excluded(f, {}), value)
            self.assertFalse(field_is_excluded(f, {'nonlinguistic': False}), value)
        for value in ('Hello {player}', 'مرحبا {player}', '{hello world}', '100% safe'):
            self.assertFalse(field_is_excluded(parse_field('val: "' + value + '"'), {}), value)

    def test_placeholder_filter_in_handler(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'test.sui'
            path.write_text('val: "{player}"\nval: "Hello {player}"\n', encoding='utf-8')
            p = fields_pattern('filtered', {'val': 'translate'})
            self.assertEqual([e['value'] for e in handler(p).load(str(path))], ['Hello {player}'])
            p['text_filters']['nonlinguistic'] = False
            self.assertEqual(len(handler(p).load(str(path))), 2)

    def test_whitespace_quoted_and_unquoted(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'test.sui'
            out = Path(td) / 'out.sui'
            source = b'val: Hello # note\r\nval: "World"\r\nval: \'Three\'\r\n'
            path.write_bytes(source)
            p = fields_pattern('whitespace', {'val': 'translate'})
            h = handler(p); entries = h.load(str(path))
            texts = ['  مرحبا  ', ' x ', ' y ']
            for e, t in zip(entries, texts): e['translated'] = t
            h.save(str(out), entries, h.encoding)
            reloaded = handler(p).load(str(out))
            self.assertEqual([e['value'] for e in reloaded], texts)
            self.assertEqual(out.read_bytes(), 'val: "  مرحبا  " # note\r\nval: " x "\r\nval: \' y \'\r\n'.encode())
            self.assertEqual(path.read_bytes(), source)
            with patch('file_handlers.filter_core.pseudo_translate', return_value='  مثال  '):
                report = round_trip_check(lambda: handler(p), str(path))
            self.assertTrue(report.ok, report.problems)

    def test_round_trip_no_longer_hides_whitespace_loss(self):
        class BrokenHandler(TxtHandler):
            def expected_readback(self, entry, text):
                return text + ' '
        p = fields_pattern('x', {'val': 'translate'})
        def make():
            h = BrokenHandler(); h.custom_pattern = p; h.detected_pattern = p['name']; h._pattern_forced = True; return h
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'test.sui'; path.write_text('val: Hello\n', encoding='utf-8')
            rep = round_trip_check(make, str(path))
            self.assertFalse(rep.ok)
            self.assertTrue(rep.problems)


def check_gui():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    import ui.simple_wizard as wizard
    from utils.custom_patterns import load_patterns
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as td:
        src = Path(td)/'big.sui'; config = Path(td)/'patterns.json'
        src.write_bytes(b'#'+b'x'*(4*1024*1024)+b'\nval[]: "Hello"\nval[]: "World"\n')
        old = wizard.CUSTOM_PATTERNS_PATH; wizard.CUSTOM_PATTERNS_PATH = str(config)
        try:
            w = wizard.SimplePatternWizard(file_path=str(src), mode='text')
            with patch('utils.custom_patterns.full_match_ratio', return_value=1e-8):
                assert w._sparse_floor({'multiline': False}) == 5e-9
            combo = w._tf_combos['val[]']; combo.setCurrentIndex(combo.findData('translate'))
            w.txt_name.setText('large'); w._run_check()
            assert w._last_report.ok, w.txt_report.toPlainText()
            w._do_save()
            patterns = load_patterns(str(config))
            selected, scores = pick_pattern(patterns, str(src))
            assert selected and len(handler(selected).load(str(src))) == 2, scores
            w._tf_timer.stop(); w.close(); app.processEvents()
        finally:
            wizard.CUSTOM_PATTERNS_PATH = old
    print('GUI: large-file create, validate, save, auto-select, load: PASS')


if __name__ == '__main__':
    import sys
    gui = '--gui' in sys.argv
    if gui: sys.argv.remove('--gui')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PatternFixTests))
    if not result.wasSuccessful(): raise SystemExit(1)
    if gui: check_gui()

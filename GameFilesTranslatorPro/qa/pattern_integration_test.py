"""Reproducible synthetic integration tests for the delivered pattern wizard.
Run from project root:
QT_QPA_PLATFORM=offscreen python -m qa.pattern_integration_test
"""
import os, sys, json, tempfile, hashlib, unittest
from pathlib import Path
sys.path.insert(0, os.getcwd())
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication
from utils.custom_patterns import load_patterns, pick_pattern
from file_handlers.txt_handler import TxtHandler
from file_handlers.filter_core import round_trip_check
from utils.text_fields import fields_pattern
import ui.simple_wizard as wizard

app = QApplication.instance() or QApplication([])

def make_handler(p):
    h = TxtHandler(); h.custom_pattern = p; h.detected_pattern = p['name']; h._pattern_forced = True
    return h

class WizardIntegration(unittest.TestCase):
    def test_wizard_to_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td); src=folder/'localization.sui'; config=folder/'patterns.json'
            lines=['# Localization test\r\n', 'Title: "en"\r\n']
            for i in range(3000):
                lines.append(f'key[]: "id_{i:04d}"\r\n')
                lines.append(' val[]: "Hello \\"friend\\" {player}" #+ context\r\n' if i % 2 == 0 else " val[]='Start game' ; comment\r\n")
            lines.extend(['key[]: "url"\r\n','val[]: "https://example.com"\r\n', 'key[]: "numeric"\r\n','val[]: "123"\r\n', 'key[]: "no"\r\n','val[]: "Keep" # DONTLOCALIZE\r\n'])
            original=b'\xef\xbb\xbf'+''.join(lines).encode(); src.write_bytes(original)
            old=wizard.CUSTOM_PATTERNS_PATH; wizard.CUSTOM_PATTERNS_PATH=str(config)
            try:
                w=wizard.SimplePatternWizard(file_path=str(src), mode='text')
                for field,role in [('key[]','key'),('val[]','translate')]:
                    combo=w._tf_combos[field]; combo.setCurrentIndex(combo.findData(role))
                w.txt_name.setText('Integration SUI'); w._tf_refresh(); w._run_check()
                self.assertTrue(w._last_report.ok, w.txt_report.toPlainText())
                self.assertEqual((w._last_report.entries,w._last_report.checked),(3000,2000))
                w._do_save(); saved=load_patterns(str(config)); self.assertEqual(len(saved),1)
                p, scores=pick_pattern(saved,str(src)); self.assertIsNotNone(p, scores)
                h=make_handler(p); entries=h.load(str(src)); self.assertEqual(len(entries),3000)
                self.assertEqual(entries[0]['key'],'id_0000'); self.assertEqual(entries[-1]['key'],'id_2999')
                for i,e in enumerate(entries): e['translated']=f'ترجمة {i} "نص" {{player}}'
                out=folder/'translated.sui'; h.save(str(out),entries,h.encoding)
                before=original.splitlines(keepends=True); after=out.read_bytes().splitlines(keepends=True)
                self.assertEqual(len(before),len(after))
                chosen={e['line'] for e in entries}
                self.assertTrue(all(a==b for j,(a,b) in enumerate(zip(before,after),1) if j not in chosen))
                self.assertTrue(out.read_bytes().startswith(b'\xef\xbb\xbf'))
                reloaded=make_handler(p).load(str(out)); self.assertEqual(len(reloaded),len(entries))
                self.assertEqual([e['key'] for e in reloaded],[e['key'] for e in entries])
                self.assertEqual([e['value'] for e in reloaded],[h.expected_readback(e,e['translated']) for e in entries])
                self.assertEqual(src.read_bytes(),original)
                w.close(); app.processEvents()
                print('SUI wizard: 3000 records, validation sample=2000, full translation=3000, ignored bytes + BOM + CRLF preserved, source unchanged', flush=True)
            finally: wizard.CUSTOM_PATTERNS_PATH=old

    def test_text_after_first_four_megabytes_autodetected(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'large.sui'; src.write_bytes(b'#'+b'x'*(4*1024*1024)+b'\nval[]: "Hello"\nval[]: "World"\n')
            w=wizard.SimplePatternWizard(file_path=str(src), mode='text'); c=w._tf_combos['val[]']; c.setCurrentIndex(c.findData('translate')); w.txt_name.setText('large'); w._run_check()
            self.assertTrue(w._last_report.ok, w.txt_report.toPlainText())
            p=w.current_pattern(); self.assertEqual(w._sparse_floor(p),None)
            selected,scores=pick_pattern([p],str(src)); self.assertIsNotNone(selected)
            self.assertEqual(len(make_handler(p).load(str(src))),2)
            print('FIX VERIFIED: wizard validates 2 records and auto-detection finds pattern after 4 MiB',flush=True)
            w._tf_timer.stop(); w.close(); app.processEvents()

    def test_placeholder_only_is_filtered(self):
        from utils.text_fields import parse_field, field_is_excluded
        f = parse_field('val[]: "{player}"')
        self.assertTrue(field_is_excluded(f, {}))
        print('FIX VERIFIED: placeholder-only {player} is filtered by default', flush=True)

if __name__=='__main__': unittest.main(verbosity=2)

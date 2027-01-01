"""Regression tests: undo/redo, row identity and Arabic preparation.

QT_QPA_PLATFORM=offscreen python -m qa.undo_game_arabic_test
Optional real-file test: set GTP_UNDO_SOURCE and GTP_UNDO_PROGRESS to matching
source/progress paths. Inputs are only read; output files use a temporary dir.
"""
import copy
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtWidgets import QApplication
from ui.main_window.controllers.editing import EditingController
from ui.main_window.window import MainWindow
from utils import game_arabic as GA
from utils.config import ConfigManager
from utils.logger import AppLogger
from utils.progress_store import ProgressStore, apply_snapshot, snapshot_mismatch
from utils.safe_save import SafeSaveManager
from file_handlers.txt_handler import TxtHandler

app = QApplication.instance() or QApplication([])

class Fake:
    def __init__(self, entries):
        self.entries=entries; self._undo_stack=[]; self._redo_stack=[]; self._UNDO_LIMIT=20
        self.messages=[]; self.dirty=0
    def _update_undo_actions(self): pass
    def _populate_table(self): pass
    def _refresh_counter(self): pass
    def _mark_dirty(self): self.dirty+=1
    def _set_status(self, msg): self.messages.append(msg)

class UndoTests(unittest.TestCase):
    def test_arabic_prepare_undo_redo_exact_metadata(self):
        e={'key':'x','value':'a','translated':'حروف مُشَكَّلة {x}\\nنص آخر','status':'✅'}
        w=Fake([e]); ed=EditingController(w); original=copy.deepcopy(w.entries)
        ed._push_undo('تجهيز'); self.assertTrue(GA.prepare_entry(e, GA.Options(width=12)))
        prepared=copy.deepcopy(w.entries); self.assertNotEqual(original,prepared)
        ed._undo(); self.assertEqual(w.entries,original)
        ed._redo(); self.assertEqual(w.entries,prepared)
        self.assertTrue(GA.unprepare_entry(e)); self.assertEqual(e['translated'],original[0]['translated'])

    def test_undo_revert_then_redo_then_reprepare(self):
        e={'key':'x','value':'a','translated':'لَعِبْ الآن','status':'✅'}
        GA.prepare_entry(e,GA.Options()); before=copy.deepcopy(e)
        w=Fake([e]); ed=EditingController(w); ed._push_undo('إرجاع')
        GA.unprepare_entry(e); after=copy.deepcopy(e)
        ed._undo(); self.assertEqual(e,before); ed._redo(); self.assertEqual(e,after)
        self.assertTrue(GA.prepare_entry(e,GA.Options())); self.assertEqual(e,before)

    def test_file_switch_rejected_atomically(self):
        w=Fake([{'key':'same','value':'en','translated':'ترجمة قديمة','status':'✅'}]); ed=EditingController(w)
        ed._push_undo('تجهيز'); w.entries=[{'key':'same','value':'en','translated':'ترجمة جديدة','status':'✅'}]
        before=copy.deepcopy(w.entries); ed._undo()
        self.assertEqual(w.entries,before); self.assertFalse(w._undo_stack);self.assertFalse(w._redo_stack)
        self.assertEqual(w.dirty,0); self.assertIn('لم تُعدّل',w.messages[-1])

    def test_reorder_insert_replace_and_source_change_rejected(self):
        mutations=[lambda w:w.entries.reverse(),lambda w:w.entries.append({'key':'3'}),
                   lambda w:w.entries.__setitem__(0,dict(w.entries[0])),lambda w:w.entries[0].update(value='other')]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                w=Fake([{'key':'duplicate','value':'a','translated':'أ'}, {'key':'duplicate','value':'b','translated':'ب'}])
                ed=EditingController(w);ed._push_undo('تجهيز');mutate(w);before=copy.deepcopy(w.entries);ed._undo()
                self.assertEqual(w.entries,before);self.assertFalse(w._undo_stack);self.assertEqual(w.dirty,0)

    def test_redo_different_file_rejected(self):
        w=Fake([{'key':'1','value':'a','translated':'أ'}]);ed=EditingController(w)
        ed._push_undo('edit');w.entries[0]['translated']='ب';ed._undo()
        w.entries=[{'key':'new','value':'x','translated':'ج'}]; before=copy.deepcopy(w.entries);ed._redo()
        self.assertEqual(w.entries,before);self.assertFalse(w._redo_stack)

    def test_restores_change_markers_and_absence(self):
        w=Fake([{'key':'a','value':'X','translated':'نص','status':'🔶 تغيّر الأصل','old_value':'old','old_key':'z','similarity':.8}]);ed=EditingController(w)
        before=copy.deepcopy(w.entries);ed._push_undo('اعتماد')
        for k in ('old_value','old_key','similarity'):w.entries[0].pop(k)
        w.entries[0]['status']='✅'; ed._undo();self.assertEqual(w.entries,before)
        ed._redo();self.assertNotIn('old_value',w.entries[0]);self.assertNotIn('similarity',w.entries[0])

class RealGuiTest(unittest.TestCase):
    def test_actual_open_file_resets_history_but_failed_open_does_not(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); a=root/'a.txt';b=root/'b.txt'
            a.write_text('String("first","First sentence")\nString("second","Second sentence")\n',encoding='utf-8')
            b.write_text('String("other","Different sentence")\nString("last","Last sentence")\n',encoding='utf-8')
            w=MainWindow(ConfigManager(str(root/'config.json')),AppLogger(log_dir=td))
            with patch.object(w._files,'_schedule_pattern_detect'), patch.object(w,'_load_progress'), \
                 patch('ui.main_window.controllers.files.QMessageBox.critical') as alert:
                w._load_file(str(a));self.assertEqual(Path(w.current_file),a);self.assertTrue(w.entries)
                w.entries[0]['translated']='ترجمة أولى';w._push_undo('تجهيز');self.assertTrue(w._undo_stack)
                w._load_file(str(root/'missing.txt'));self.assertTrue(alert.called);self.assertTrue(w._undo_stack)
                w._load_file(str(b));self.assertEqual(Path(w.current_file),b)
                self.assertFalse(w._undo_stack);self.assertFalse(w._redo_stack)
                before=copy.deepcopy(w.entries);w._undo();self.assertEqual(w.entries,before)
            w._shutting_down=True;w.deleteLater();app.processEvents()

    def test_full_file_sort_filter_prepare_undo_redo_save(self):
        sp=os.environ.get('GTP_UNDO_SOURCE');pp=os.environ.get('GTP_UNDO_PROGRESS')
        if not sp or not pp:self.skipTest('Set GTP_UNDO_SOURCE and GTP_UNDO_PROGRESS for real-file test')
        source=Path(sp);progress=Path(pp)
        hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in (source,progress)]
        handler=TxtHandler();entries=handler.load(str(source));data=ProgressStore.read_file(str(progress))
        self.assertFalse(snapshot_mismatch(data,entries)); stats=apply_snapshot(entries,data)
        self.assertFalse(stats['wrong']); self.assertEqual(len(entries),6117)
        with tempfile.TemporaryDirectory() as td:
            w=MainWindow(ConfigManager(str(Path(td)/'config.json')),AppLogger(log_dir=td))
            w.entries=entries;w.current_handler=handler;w.current_file=str(source)
            w.all_rows=w._build_all_rows();w._populate_table()
            selected=[2,123,124,160,2001,2544,3558,5000]
            w.entries_model.set_filter_entry_indices(selected);w.entries_model.set_sort(1,True)
            model=w.entries_model
            vis=[model.entry_idx_at(i) for i in range(model.rowCount())]
            self.assertEqual(set(vis),set(selected));self.assertNotEqual(vis,sorted(selected))
            index=model.index(2,1);w.table.setCurrentIndex(index)
            w.table.selectionModel().select(index,QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            selected_entry=w._get_selected_entry_idx()
            plain=copy.deepcopy(entries);opt=GA.Options(width=30,strip_tashkeel=True)
            n=w._game_arabic_apply('prepare',range(len(entries)),opt)
            self.assertGreater(n,5900);prepared=copy.deepcopy(entries)
            self.assertEqual(model.sort_state(),(1,True));self.assertEqual([model.entry_idx_at(i) for i in range(model.rowCount())],vis)
            w._undo();self.assertEqual(entries,plain)
            self.assertEqual(model.sort_state(),(1,True));self.assertEqual([model.entry_idx_at(i) for i in range(model.rowCount())],vis)
            self.assertEqual(w._get_selected_entry_idx(),selected_entry)
            for row,i in enumerate(vis):
                self.assertEqual(model.data(model.index(row,0),Qt.DisplayRole),str(i+1))
                self.assertEqual(model.data(model.index(row,1),Qt.DisplayRole),entries[i]['key'])
                self.assertEqual(model.data(model.index(row,3),Qt.ToolTipRole),(entries[i].get('translated') or '')[:500])
            w._redo();self.assertEqual(entries,prepared);self.assertEqual(w._get_selected_entry_idx(),selected_entry)
            n2=w._game_arabic_apply('revert',range(len(entries)),opt);self.assertEqual(n2,n)
            self.assertEqual([e.get('translated') for e in entries],[e.get('translated') for e in plain])
            w._undo();self.assertEqual(entries,prepared);w._redo();self.assertEqual(entries,plain)
            output=str(Path(td)/'out.txt');SafeSaveManager().save(output,lambda p:handler.save(p,entries,handler.encoding),encoding=handler.encoding)
            reloaded=w._save._validate_saved_handler_output(output,handler,entries)
            self.assertEqual([e['key'] for e in entries],[e['key'] for e in reloaded])
            self.assertEqual([e.get('translated') or e['value'] for e in entries],[e['value'] for e in reloaded])
            w._shutting_down=True;w.deleteLater();app.processEvents()
            print('REAL GUI PASS:',len(entries),'rows,',n,'prepared; undo/redo/revert, selected row, sorted filtered mapping and save/readback')
        self.assertEqual(hashes,[hashlib.sha256(p.read_bytes()).hexdigest() for p in (source,progress)])

if __name__=='__main__': unittest.main(verbosity=2)

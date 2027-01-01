"""Synthetic real-window SUI folder regression, no user data required.
QT_QPA_PLATFORM=offscreen python -m qa.sui_undo_folder_test
"""
import copy
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from file_handlers import SuiHandler
from ui.main_window.window import MainWindow
from utils.config import ConfigManager
from utils.logger import AppLogger
from utils import game_arabic as GA
from utils.safe_save import SafeSaveManager

app=QApplication.instance() or QApplication([])

class SuiFolderUndo(unittest.TestCase):
 def test_eight_files_preparation_undo_cross_file_and_save(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);folder=root/'games';folder.mkdir();os.environ['GTP_PROGRESS_DIR']=str(root/'progress')
   counts={'academy':1313,'accessories':3416,'loading_screens':139,'localization':6057,'paintjobs':704,'photoalbum':342,'road_trip_map':98,'tutorial_hints':65}
   for name,count in counts.items():
    text=''.join(f'key[]: "{name}_key_{i:05d}"\nval[]: "{name} phrase number {i} $COUNTRY$"\n' for i in range(count))
    (folder/f'{name}.sui').write_text(text,encoding='utf-8',newline='')
   source_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob('*.sui')}
   w=MainWindow(ConfigManager(str(root/'config.json')),AppLogger(log_dir=td))
   with patch.object(w,'_custom_patterns_path',return_value=str(root/'no-patterns.json')), patch.object(w._files,'_schedule_pattern_detect'), patch.object(w,'_notify'):
    project=w._projects._open_folder(str(folder));self.assertIsNotNone(project);self.assertEqual(len(project.files),8)
    academy=folder/'academy.sui';loc=folder/'localization.sui'
    w._projects._on_folder_file_requested(str(academy));self.assertIsInstance(w.current_handler,SuiHandler)
    self.assertEqual(len(w.entries),counts['academy'])
    for i,e in enumerate(w.entries):e['translated']=f'أكاديمية رقم {i} $COUNTRY$';e['status']='✅'
    w._mark_dirty();academy_before=copy.deepcopy(w.entries)
    w._projects._on_folder_file_requested(str(loc));self.assertIsInstance(w.current_handler,SuiHandler)
    self.assertEqual(len(w.entries),counts['localization'])
    for i,e in enumerate(w.entries):e['translated']=f'ترجمة مختلفة رقم {i} $COUNTRY$';e['status']='✅'
    w._mark_dirty();plain=copy.deepcopy(w.entries)
    changed=w._game_arabic_apply('prepare',range(len(w.entries)),GA.Options())
    self.assertEqual(changed,counts['localization']);prepared=copy.deepcopy(w.entries)
    w._undo();self.assertEqual(w.entries,plain)
    w._redo();self.assertEqual(w.entries,prepared)
    w._projects._on_folder_file_requested(str(academy));self.assertEqual(w.entries,academy_before)
    self.assertFalse(w._undo_stack);self.assertFalse(w._redo_stack)
    w._undo();self.assertEqual(w.entries,academy_before)
    out=root/'academy_saved.sui';h=w.current_handler
    SafeSaveManager().save(str(out),lambda p:h.save(p,w.entries,h.encoding),encoding=h.encoding)
    got=w._save._validate_saved_handler_output(str(out),h,w.entries)
    self.assertEqual([e['key'] for e in got],[e['key'] for e in w.entries])
    self.assertEqual([e['value'] for e in got],[h.expected_readback(e,e['translated']) for e in w.entries])
    w._projects._on_folder_file_requested(str(loc));self.assertEqual(w.entries,prepared)
    self.assertFalse(w._undo_stack);self.assertFalse(w._redo_stack)
    changed=w._game_arabic_apply('revert',range(len(w.entries)),GA.Options())
    self.assertEqual(changed,counts['localization']);self.assertEqual(w.entries,plain)
    w._undo();self.assertEqual(w.entries,prepared);w._redo();self.assertEqual(w.entries,plain)
    out=root/'localization_saved.sui';h=w.current_handler
    SafeSaveManager().save(str(out),lambda p:h.save(p,w.entries,h.encoding),encoding=h.encoding)
    got=w._save._validate_saved_handler_output(str(out),h,w.entries)
    self.assertEqual([e['key'] for e in got],[e['key'] for e in w.entries])
    self.assertEqual([e['value'] for e in got],[h.expected_readback(e,e['translated']) for e in w.entries])
   self.assertEqual(source_hashes,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob('*.sui')})
   print('SUI synthetic folder PASS: 8 files,',sum(counts.values()),'rows; 6057 prepared, undo/redo, cross-file protection, cache, safe save/readback')
   w._shutting_down=True;w.deleteLater();app.processEvents()

if __name__=='__main__':unittest.main(verbosity=2)

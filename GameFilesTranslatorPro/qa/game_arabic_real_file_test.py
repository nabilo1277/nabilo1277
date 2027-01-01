"""Exercise a source file and exported progress through the actual controllers.

python -m qa.game_arabic_real_file_test /path/source.txt /path/progress.gtp_progress
The source and progress are never modified. The output exists only in a temp dir.
Uses a stub main window and Qt offscreen, not an actual game or Windows UI.
"""
import argparse
import hashlib
import os
import tempfile
from collections import Counter
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from file_handlers.txt_handler import TxtHandler
from utils.progress_store import ProgressStore, snapshot_mismatch
from utils import game_arabic as GA
from utils.ltr_game_flip import PROTECT_RE
from ui.game_arabic_dialog import GameArabicDialog
from ui.main_window.controllers.tools import ToolsController
from ui.main_window.controllers.progress import ProgressController


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def main(source, progress):
    source,progress=Path(source),Path(progress)
    hashes=(sha(source),sha(progress))
    saved=ProgressStore.read_file(str(progress))
    if saved is None: raise ValueError('Invalid progress file')
    h=TxtHandler(); entries=h.load(str(source))
    assert h.detected_pattern == 'function_call', h.detected_pattern
    assert not snapshot_mismatch(saved,entries), snapshot_mismatch(saved,entries)
    app=QApplication.instance() or QApplication([])
    class Config:
        def __init__(self): self.d={}
        def get(self,k,default=None): return self.d.get(k,default)
        def set(self,k,v): self.d[k]=v
    class Model:
        def notify_rows_changed(self,rows): pass
    class Window:
        def __init__(self):
            self.entries=entries; self.current_file=str(source); self.config=Config()
            self._ui_mode='dark'; self._GA_BUSY_ROWS=30000; self.entries_model=Model()
            self._progress_store=ProgressStore(); self.tools=ToolsController(self)
            self.progress=ProgressController(self); self.notices=[]
        def _notify(self,*args): self.notices.append(args)
        def _ask(self,*args): return 0
        def _push_undo(self,*args): pass
        def _populate_table(self): pass
        def _refresh_counter(self): pass
        def _mark_dirty(self): pass
        def _save_progress(self): return True
        def _get_selected_entry_idx(self): return -1
        def _game_arabic_apply(self, action, rows, opt=None): return self.tools._game_arabic_apply(action,rows,opt)
    w=Window(); w.progress._import_progress(str(progress))
    for k,v in saved['translations'].items():
        assert entries[int(k)].get('translated','')==v.get('translated',''), k
    original_translation=[e.get('translated','') for e in entries]
    dlg=GameArabicDialog(w,entries)
    expected=dlg.report.plain
    changed=dlg._run('prepare')
    assert changed==expected, (changed,expected)
    assert dlg.report.plain==0 and dlg._run('prepare')==0
    for e in entries:
        if e.get('ar_prepared'):
            assert Counter(PROTECT_RE.findall(e['translated']))==Counter(PROTECT_RE.findall(e['ar_logical'])),e['key']
            assert GA.NL_RE.findall(e['translated'])==GA.NL_RE.findall(e['ar_logical']),e['key']
    with tempfile.TemporaryDirectory() as td:
        out=Path(td)/'result.txt'; h.save(str(out),entries,h.encoding)
        h2=TxtHandler(); reloaded=h2.load(str(out))
        assert len(reloaded)==len(entries)
        for e,r in zip(entries,reloaded):
            assert e['key']==r['key'],e['key']
            assert (e.get('translated') or e['value'])==r['value'], e['key']
        def skeleton(p):
            text=p.read_bytes().decode(h.encoding); matches=TxtHandler._FC_PATTERN.finditer(text)
            out=[];pos=0
            for m in matches:out.extend((text[pos:m.start(3)],'<VALUE>'));pos=m.end(3)
            return ''.join(out)+text[pos:]
        assert skeleton(source)==skeleton(out)
        assert out.read_bytes().startswith(b'\xef\xbb\xbf') == source.read_bytes().startswith(b'\xef\xbb\xbf')
    assert dlg._run('revert')==changed
    assert [e.get('translated','') for e in entries]==original_translation
    assert hashes==(sha(source),sha(progress))
    dlg.close();app.processEvents()
    print('PASS: source=%d, progress=%d, prepared=%d; translations and keys reloaded exactly; source files unchanged.' % (len(entries),len(saved['translations']),changed))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('progress');a=p.parse_args();main(a.source,a.progress)

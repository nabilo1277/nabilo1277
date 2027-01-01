import copy, hashlib, json, os, tempfile, traceback
from pathlib import Path
from unittest.mock import patch
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication, QMessageBox
from ui.main_window.window import MainWindow
from utils.config import ConfigManager
from utils.logger import AppLogger
from utils.progress_store import ProgressStore
from utils import game_arabic as GA
from file_handlers import SuiHandler

app=QApplication.instance() or QApplication([])
results=[]
def check(name, fn):
 try:
  detail=fn();results.append((name,'PASS',detail));print('PASS',name,detail,flush=True)
 except Exception as e:
  detail=f'{type(e).__name__}: {e}';results.append((name,'FAIL',detail));print('FAIL',name,detail,flush=True);traceback.print_exc()

class Env:
 def __init__(self, files):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.folder=self.root/'files';self.folder.mkdir();os.environ['GTP_PROGRESS_DIR']=str(self.root/'progress')
  for name,rows in files.items():
   (self.folder/name).write_text(''.join('key[]: "{}"\nval[]: "{}"\n'.format(k,v) for k,v in rows),encoding='utf-8')
  self.hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir()}
  self.w=MainWindow(ConfigManager(str(self.root/'settings.json')),AppLogger(log_dir=str(self.root)))
  self.patches=[patch.object(self.w,'_custom_patterns_path',return_value=str(self.root/'none.json')),patch.object(self.w._files,'_schedule_pattern_detect'),patch.object(self.w,'_notify'),patch.object(self.w,'_ask',return_value=0)]
  for p in self.patches:p.start()
  self.project=self.w._projects._open_folder(str(self.folder));assert self.project is not None
 def open(self,name):
  p=self.folder/name;self.w._projects._on_folder_file_requested(str(p));assert Path(self.w.current_file)==p
 def save(self,translations):
  assert len(translations)==len(self.w.entries)
  for e,t in zip(self.w.entries,translations):e['translated']=t;e['status']='✅'
  self.w._mark_dirty();assert self.w._save_progress();assert ProgressStore.flush_async()
 def cleanup(self):
  assert ProgressStore.flush_async();self.w._shutting_down=True;self.w.deleteLater();app.processEvents()
  for p in reversed(self.patches):p.stop()
  for name,h in self.hashes.items():assert hashlib.sha256((self.folder/name).read_bytes()).hexdigest()==h
  self.tmp.cleanup()

def isolate_distinct_files():
 e=Env({'a.sui':[('a','Apple'),('a2','Pear')],'b.sui':[('b','Banana'),('b2','Orange')]})
 try:
  e.open('a.sui');e.save(['تفاح','كمثرى']);e.open('b.sui');assert not any(x.get('translated') for x in e.w.entries)
  e.save(['موز','برتقال']);e.open('a.sui');assert [x.get('translated') for x in e.w.entries]==['تفاح','كمثرى']
  e.open('b.sui');assert [x.get('translated') for x in e.w.entries]==['موز','برتقال']
  for name,expect in [('a.sui',['تفاح','كمثرى']),('b.sui',['موز','برتقال'])]:
   p=e.folder/name;h=SuiHandler();entries=h.load(str(p));rec=e.w._progress_store.find_exact(p);assert rec
   from utils.progress_store import apply_snapshot
   apply_snapshot(entries,rec.data);assert [x.get('translated') for x in entries]==expect
  return 'Distinct files retain separate translations in session and exact on-disk progress.'
 finally:e.cleanup()

def undo_cross_file():
 e=Env({'a.sui':[('a','Apple'),('a2','Pear')],'b.sui':[('b','Banana'),('b2','Orange')]})
 try:
  e.open('a.sui');e.save(['تفاح','كمثرى']);n=e.w._game_arabic_apply('prepare',range(2),GA.Options());assert n==2
  e.w._undo();assert [x.get('translated') for x in e.w.entries]==['تفاح','كمثرى']
  e.w._redo();e.open('b.sui');e.save(['موز','برتقال']);before=copy.deepcopy(e.w.entries);e.w._undo();assert e.w.entries==before
  return 'Prepare, undo, redo, switch, undo: no cross-file copy.'
 finally:e.cleanup()

def identical_content_isolation():
 rows=[('same_key','Open door'),('same_key2','Start engine')]
 e=Env({'a.sui':rows,'b.sui':rows})
 try:
  e.open('a.sui');e.save(['افتح','شغّل']);e.open('b.sui')
  got=[x.get('translated','') for x in e.w.entries]
  assert not any(got),f'Untranslated B automatically inherited A: {got}'
  return 'Identical files without separate progress did not inherit another file.'
 finally:e.cleanup()

def replace_cached_inactive():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['قديم أ']);e.open('b.sui');e.save(['قديم ب'])
  res=e.project.replace_across_project('قديم','جديد',active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  assert res['files_changed']==2 and res['entries_changed']==2 and not res['failed_files'],res
  p=e.folder/'a.sui';rec=e.w._progress_store.find_exact(p);disk=rec.data['translations']['0']['translated']
  assert disk=='جديد أ',disk
  e.open('a.sui');shown=e.w.entries[0]['translated']
  assert shown==disk,f'Progress contains {disk!r}, reopening cached file shows {shown!r}'
  return 'Bulk replacement retained in inactive file after reopening.'
 finally:e.cleanup()

def search_jump_then_replace():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['قديم أ']);e.open('b.sui');e.save(['قديم ب']);e.open('a.sui')
  from ui.folder_search_dialog import FolderSearchDialog
  steps={}
  def dialog_exec(dlg):
   dlg.txt_find.setText('Banana');dlg.run_search()
   assert len(dlg._matches)==1, len(dlg._matches)
   dlg._jump_to_match_row(0);steps['current_after_jump']=Path(e.w.current_file).name
   steps['dialog_active_after_jump']=Path(dlg.active_file).name
   dlg.txt_find.setText('قديم');dlg.txt_replace.setText('جديد');dlg._on_replace_all_clicked()
   assert ProgressStore.flush_async()
   for name in ('a.sui','b.sui'):
    rec=e.w._progress_store.find_exact(e.folder/name);steps[name]=rec.data['translations']['0']['translated']
   return 0
  with patch.object(FolderSearchDialog,'exec',dialog_exec),patch('ui.folder_search_dialog.QMessageBox.question',return_value=QMessageBox.Yes),patch('ui.folder_search_dialog.run_in_background',side_effect=lambda _p,_m,fn:fn()):
   e.w._projects._show_folder_search()
  assert steps['current_after_jump']==steps['dialog_active_after_jump'],f'Stale dialog target: {steps}'
  assert steps['a.sui']=='جديد أ' and steps['b.sui']=='جديد ب',steps
  return 'Jump in search then bulk replace: active target and both progress files updated.'
 finally:e.cleanup()

def search_and_consistency():
 e=Env({'a.sui':[('a','Apple'),('shared','Shared phrase')],'b.sui':[('b','Banana'),('shared','Shared phrase')]})
 try:
  e.open('a.sui');e.save(['تفاح','صيغة أولى']);e.open('b.sui');e.save(['موز','صيغة ثانية'])
  matches=e.project.search_across_project('Shared phrase',active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  assert len(matches)==2,[(x.rel_path,x.key) for x in matches]
  inc=e.project.find_cross_file_inconsistencies(active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  assert len(inc)==1 and inc[0].variant_count==2,[(x.source,x.variants) for x in inc]
  return 'Search found both files; inconsistency correctly identified two variants.'
 finally:e.cleanup()

def reopen_persisted():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['تفاح']);e.open('b.sui');e.save(['موز']);assert ProgressStore.flush_async()
  w=e.w;w._folder_session_cache.clear();w._load_file(str(e.folder/'a.sui'));assert w.entries[0].get('translated')=='تفاح'
  w._folder_session_cache.clear();w._load_file(str(e.folder/'b.sui'));assert w.entries[0].get('translated')=='موز'
  return 'Forced reload from durable progress preserved each distinct file.'
 finally:e.cleanup()

def failed_bulk_save_report():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['قديم أ']);e.open('b.sui');e.save(['قديم ب'])
  original_save=e.w._progress_store.save
  def fail_a(path,entries,*args,**kwargs):
   if Path(path).name=='a.sui':raise PermissionError('simulated write failure')
   return original_save(path,entries,*args,**kwargs)
  with patch.object(e.w._progress_store,'save',side_effect=fail_a):
   result=e.project.replace_across_project('قديم','جديد',active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  rec=e.w._progress_store.find_exact(e.folder/'a.sui');actual=rec.data['translations']['0']['translated']
  assert result['files_changed']<2 or actual=='جديد أ',f'Success reported for {result}; A on disk still {actual!r} after simulated save failure'
  return 'A file write failure is not reported as success.'
 finally:e.cleanup()

def unify_preserves_skipped():
 e=Env({'a.sui':[('a','Shared phrase')],'b.sui':[('b','Shared phrase')]})
 try:
  e.open('a.sui');e.save(['ترجمة أ']);e.open('b.sui')
  e.w.entries[0]['translated']='Shared phrase';e.w.entries[0]['status']='⏭️';e.w._mark_dirty();assert e.w._save_progress()
  res=e.project.unify_translation_across_project('Shared phrase','ترجمة موحدة',active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  now=e.w.entries[0];assert now['status']=='⏭️' and now['translated']=='Shared phrase',f'Skipped entry changed to {now.get("status")} / {now.get("translated")} after {res}'
  return 'Skipped entry preserved during unify.'
 finally:e.cleanup()

def skipped_count_on_scan():
 from utils.folder_project import FolderProject,compute_entries_counts
 e=Env({'a.sui':[('a','Apple')]})
 try:
  e.open('a.sui');e.w.entries[0]['translated']='Apple';e.w.entries[0]['status']='⏭️';e.w._mark_dirty();assert e.w._save_progress()
  actual=compute_entries_counts(e.w.entries);other=FolderProject.scan_folder(str(e.folder),progress_store=e.w._progress_store,custom_patterns_path=str(e.root/'none.json'))
  saved=(other.files[0].total,other.files[0].done,other.files[0].fuzzy)
  assert saved==actual,f'Live count {actual} but new project scan reports {saved}'
  return 'Skipped count agrees before and after a new scan.'
 finally:e.cleanup()

def gui_partial_save_failure():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['قديم أ']);e.open('b.sui');e.save(['قديم ب']);e.open('a.sui')
  e.w._mark_dirty();before=copy.deepcopy(e.w.entries);orig=e.w._progress_store.save;details={}
  def fail_a(path,entries,*args,**kwargs):
   if Path(path).name=='a.sui':raise PermissionError('simulated write failure')
   return orig(path,entries,*args,**kwargs)
  from ui.folder_search_dialog import FolderSearchDialog
  def dialog_exec(dlg):
   dlg.txt_find.setText('قديم');dlg.txt_replace.setText('جديد');dlg._on_replace_all_clicked()
   details.update(dlg._last_mutation_result);details['label']=dlg.lbl_status.text();return 0
  with patch.object(e.w._progress_store,'save',side_effect=fail_a),patch.object(FolderSearchDialog,'exec',dialog_exec), \
       patch('ui.folder_search_dialog.run_in_background',side_effect=lambda p,m,f:f()), \
       patch('ui.folder_search_dialog.QMessageBox.question',return_value=QMessageBox.Yes), \
       patch('ui.folder_search_dialog.QMessageBox.warning') as warn:
   e.w._projects._show_folder_search();assert warn.call_count==1
  assert e.w.entries==before and e.w._dirty, 'active failed save changed in-memory text or cleared dirty flag'
  assert details['files_changed']==1 and len(details['failed_files'])==1 and Path(details['failed_files'][0]['path']).name=='a.sui',details
  assert 'تعذّر' in details['label']
  assert e.w._progress_store.find_exact(e.folder/'a.sui').data['translations']['0']['translated']=='قديم أ'
  assert e.w._progress_store.find_exact(e.folder/'b.sui').data['translations']['0']['translated']=='جديد ب'
  return 'Active failure leaves entries and dirty flag intact; success and error shown separately.'
 finally:e.cleanup()

def legacy_skip_counter():
 from utils.folder_project import FolderProject
 e=Env({'a.sui':[('a','Apple')]})
 try:
  e.open('a.sui');e.w.entries[0]['status']='⏭️';e.w.entries[0]['translated']='';e.w._mark_dirty();assert e.w._save_progress()
  path=e.w._progress_store.path_for(e.folder/'a.sui');data=json.loads(path.read_text(encoding='utf-8'));data['done']=0;data['pct']=0
  path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
  scanned=FolderProject.scan_folder(str(e.folder),progress_store=e.w._progress_store,custom_patterns_path=str(e.root/'none.json'))
  assert scanned.files[0].done==1 and scanned.files[0].total==1
  return 'Legacy progress with stale done=0 is recounted from skipped status.'
 finally:e.cleanup()

def async_progress_latest():
 e=Env({'a.sui':[('a','Apple')]})
 try:
  e.open('a.sui');p=e.folder/'a.sui'
  for i in range(30):
   e.w.entries[0]['translated']=f'ترجمة {i}';e.w.entries[0]['status']='✅';e.w._progress_store.save_async(p,e.w.entries)
  assert ProgressStore.flush_async();rec=e.w._progress_store.find_exact(p);assert rec.data['translations']['0']['translated']=='ترجمة 29'
  return 'Thirty queued progress writes preserve the latest value.'
 finally:e.cleanup()

def identical_progress_isolation_in_search():
 rows=[('same','Open door')];e=Env({'a.sui':rows,'b.sui':rows})
 try:
  e.open('a.sui');e.save(['افتح الباب']);e.open('b.sui')
  matches=e.project.search_across_project('افتح الباب',in_source=False,in_translated=True,active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  assert len(matches)==1 and Path(matches[0].file_path).name=='a.sui',[(m.rel_path,m.translated) for m in matches]
  return 'Project search does not apply another identical file’s progress.'
 finally:e.cleanup()

def preserved_skipped_after_replace():
 e=Env({'a.sui':[('a','Apple'),('b','Banana')]})
 try:
  e.open('a.sui');e.w.entries[0].update(translated='قديم التفاح',status='⏭️');e.w.entries[1].update(translated='قديم الموز',status='✅');e.w._mark_dirty();assert e.w._save_progress()
  res=e.project.replace_across_project('قديم','جديد',active_file=e.w.current_file,active_entries=e.w.entries,progress_store=e.w._progress_store)
  assert res['entries_changed']==1 and e.w.entries[0]['translated']=='قديم التفاح' and e.w.entries[0]['status']=='⏭️'
  assert e.w.entries[1]['translated']=='جديد الموز'
  return 'Bulk replacement also preserves skipped rows.'
 finally:e.cleanup()

def source_modified_reload():
 e=Env({'a.sui':[('a','Apple')],'b.sui':[('b','Banana')]})
 try:
  e.open('a.sui');e.save(['تفاح']);e.open('b.sui');p=e.folder/'a.sui';p.write_text('key[]: "a"\nval[]: "Green apple"\n',encoding='utf-8');e.hashes[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
  e.open('a.sui');r=e.w.entries[0];assert r['value']=='Green apple' and r.get('translated')=='تفاح' and r.get('old_value')=='Apple',r
  return 'Changing source invalidates cache and retains translation marked for review.'
 finally:e.cleanup()

def cancel_bulk_confirmation():
 e=Env({'a.sui':[('a','Apple')]})
 try:
  e.open('a.sui');e.save(['قديم أ']);before=copy.deepcopy(e.w.entries);path=e.w._progress_store.path_for(e.folder/'a.sui');raw=path.read_bytes()
  from ui.folder_search_dialog import FolderSearchDialog
  def dialog_exec(dlg):
   dlg.txt_find.setText('قديم');dlg.txt_replace.setText('جديد');dlg._on_replace_all_clicked();return 0
  with patch.object(FolderSearchDialog,'exec',dialog_exec),patch('ui.folder_search_dialog.QMessageBox.question',return_value=QMessageBox.No) as confirm:
   e.w._projects._show_folder_search();assert confirm.call_count==1
  assert e.w.entries==before and path.read_bytes()==raw
  return 'Cancel confirmation leaves entries and progress untouched.'
 finally:e.cleanup()

def single_file_move_fingerprint():
 with tempfile.TemporaryDirectory() as td:
  root=Path(td);src=root/'before.txt';moved=root/'renamed.txt';src.write_text('Original data',encoding='utf-8');moved.write_bytes(src.read_bytes())
  store=ProgressStore(root/'progress');store.save(src,[{'key':'k','value':'hello','translated':'ترجمة','status':'✅'}]);rec=store.find(moved,allow_stem=False)
  assert rec and rec.matched_by_fingerprint
  return 'Fingerprint migration remains available outside folder-mode exact lookup.'

if __name__=='__main__':
 tests=[('Separate files and progress',isolate_distinct_files),('Undo and redo across project',undo_cross_file),('Identical source isolation',identical_content_isolation),('Bulk replacement in cached inactive file',replace_cached_inactive),('Search jump followed by replace',search_jump_then_replace),('Search and inconsistency detection',search_and_consistency),('Reload from progress',reopen_persisted),('Bulk write failure reporting',failed_bulk_save_report),('Unify preserves skipped lines',unify_preserves_skipped),('Skipped line statistics after scan',skipped_count_on_scan),('GUI partial save failure',gui_partial_save_failure),('Legacy skipped progress count',legacy_skip_counter),('Async writes latest value',async_progress_latest),('Identical files search isolation',identical_progress_isolation_in_search),('Replacement preserves skipped lines',preserved_skipped_after_replace),('External source change',source_modified_reload),('Cancel bulk confirmation',cancel_bulk_confirmation),('Single-file moved progress',single_file_move_fingerprint)]
 for name,fn in tests:check(name,fn)
 print('SUMMARY',sum(r[1]=='PASS' for r in results),'passed',sum(r[1]=='FAIL' for r in results),'failed',flush=True)
 if any(r[1]=='FAIL' for r in results):raise SystemExit(1)

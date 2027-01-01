#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ProjectController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox, QApplication,
)





# UnityBundleHandler يُستورد عند أول استخدام فعلي: استيراده يسحب UnityPy (≈780ms)
# على مسار الإقلاع. واجهة السجل الكسول في file_handlers تحلّ الاسم عند الطلب.
import sys as _sys

from file_handlers.unreal_pak_handler import (
    UnrealPakHandler, PakEncryptedError,
)


def _is_unity_bundle(handler) -> bool:
    """هل المعالج لحزمة Unity؟ — بلا استيراد UnityPy.

    كان السؤال `isinstance(h, UnityBundleHandler)` يستورد الوحدة (وUnityPy معها، ≈0.8 ث
    وأكثر على ويندوز) في خيط الواجهة عند فتح أول ملف من أي صيغة ⇒ تجمّد. إن لم تُحمَّل
    الوحدة بعدُ فلا يمكن أن يوجد معالج منها أصلاً.
    """
    mod = _sys.modules.get("file_handlers.unity_bundle_handler")
    cls = getattr(mod, "UnityBundleHandler", None) if mod is not None else None
    return cls is not None and isinstance(handler, cls)
from file_handlers.psb_archive_handler import PsbArchiveHandler, PsbKeyError
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class ProjectController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _open_folder(self, folder=None):
        """يفتح مجلداً كاملاً بوصفه «مشروعاً متعدد الملفات» مع شجرة ملفات وتقدم إجمالي وبحث جماعي."""
        mw = self.window
        if not isinstance(folder, str) or not folder:
            folder = QFileDialog.getExistingDirectory(mw, "فتح مجلد كمشروع متعدد الملفات")
        if not folder or not os.path.isdir(folder):
            return None
        from utils.folder_project import FolderProject
        proj = FolderProject.scan_folder(
            folder,
            progress_store=mw._progress_store,
            custom_patterns_path=mw._custom_patterns_path(),
        )
        if not proj.files:
            QMessageBox.information(mw, "فتح مجلد", "لم يُعثر على ملفات بصيغة مدعومة في هذا المجلد.")
            return None

        mw.folder_project = proj
        if hasattr(mw, "_folder_session_cache"):
            mw._folder_session_cache.clear()
        first_path = proj.files[0].path
        if getattr(mw, "folder_panel", None) is not None:
            mw.folder_panel.set_project(proj, active_file=first_path)
            mw.folder_panel.setVisible(True)
            sp = getattr(mw, "_main_splitter", None)
            if sp is not None and sp.count() >= 3:
                sizes = sp.sizes()
                if sizes and sizes[0] < 220:
                    total_w = max(sum(sizes), 1200)
                    sizes[0] = 265
                    sizes[-2] = max(450, total_w - 265 - sizes[-1])
                    sp.setSizes(sizes)

        mw._load_file(first_path)
        if hasattr(mw, "_fit_toolbar"):
            mw._fit_toolbar()
        if hasattr(mw, "_toasts") and hasattr(mw._toasts, "_layout"):
            mw._toasts._layout()

        s = proj.summary()
        mw._notify(
            f"فُتح مشروع المجلد «\u2066{proj.name}\u2069»: {s['total_files']:,} ملف "
            f"({s['completed_files']:,} مكتمل · {s['overall_pct']}%)\u200f",
            "success",
            4500,
        )
        return proj

    def _on_folder_file_requested(self, path: str):
        mw = self.window
        if not path or not os.path.isfile(path):
            return
        if mw.current_file and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(mw.current_file)):
            return
        mw._load_file(path)

    def _next_folder_incomplete_file(self) -> bool:
        """ينتقل إلى الملف التالي غير المكتمل في المجلد المفتوح (Ctrl+Alt+N)."""
        mw = self.window
        proj = getattr(mw, "folder_project", None)
        if proj is None or not proj.files:
            mw._notify("افتح مجلداً أولاً (Ctrl+Shift+O) للتنقل بين ملفاته", "info")
            return False
        if mw.current_file and mw.entries:
            proj.update_from_entries(mw.current_file, mw.entries)
        nxt = proj.next_incomplete_file(mw.current_file or "")
        if nxt is None:
            mw._notify("🎉 كل ملفات المجلد مكتملة الترجمة!", "success")
            return False
        mw._load_file(nxt.path)
        if getattr(mw, "folder_panel", None) is not None:
            mw.folder_panel.set_active_file(nxt.path)
        return True

    def _close_folder_project(self):
        mw = self.window
        mw.folder_project = None
        if hasattr(mw, "_folder_session_cache"):
            mw._folder_session_cache.clear()
        if getattr(mw, "folder_panel", None) is not None:
            mw.folder_panel._bg_scan_timer.stop()
            mw.folder_panel.setVisible(False)
        if hasattr(mw, "_fit_toolbar"):
            mw._fit_toolbar()
        if hasattr(mw, "_toasts") and hasattr(mw._toasts, "_layout"):
            mw._toasts._layout()
        mw._set_status("أُغلقت لوحة المجلد — الملف الحالي ما يزال مفتوحاً")

    def _show_folder_search(self, initial_tab: int = 0):
        """يفتح نافذة البحث والاستبدال وفحص التوحيد عبر جميع ملفات المجلد (Ctrl+Shift+F)."""
        mw = self.window
        if isinstance(initial_tab, bool):
            initial_tab = 0
        proj = getattr(mw, "folder_project", None)
        if proj is None or not proj.files:
            # إن لم يكن هناك مجلد مفتوح وكان هناك ملف مفتوح، نفحص مجلده تلقائياً لتسهيل البحث الجماعي
            if mw.current_file and os.path.isfile(mw.current_file):
                folder = os.path.dirname(mw.current_file)
                from utils.folder_project import FolderProject
                proj = FolderProject.scan_folder(
                    folder,
                    progress_store=mw._progress_store,
                    custom_patterns_path=mw._custom_patterns_path(),
                )
                mw.folder_project = proj
                if getattr(mw, "folder_panel", None) is not None:
                    mw.folder_panel.set_project(proj, active_file=mw.current_file)
                    mw.folder_panel.setVisible(True)
            else:
                mw._notify("افتح مجلداً أو ملفاً أولاً للبحث عبر ملفات المجلد", "warn")
                return None

        sel_query = ""
        for ed in (getattr(mw, "txt_translated", None), getattr(mw, "txt_original", None)):
            try:
                if ed is not None and ed.textCursor().hasSelection():
                    sel_query = ed.textCursor().selectedText().replace("\u2029", " ").strip()
                    if sel_query:
                        break
            except Exception:
                _swallowed()

        from ui.folder_search_dialog import FolderSearchDialog
        dlg = FolderSearchDialog(
            mw,
            proj,
            active_file=mw.current_file or "",
            active_entries=mw.entries,
            progress_store=mw._progress_store,
            initial_tab=int(initial_tab),
            initial_query=sel_query,
        )

        def _on_jump(file_path: str, entry_idx: int):
            if not mw.current_file or os.path.normcase(os.path.abspath(file_path)) != os.path.normcase(os.path.abspath(mw.current_file)):
                mw._load_file(file_path)
            # قد يفشل الفتح؛ لا ننتقل إلى فهرس ملف آخر في الملف الحالي.
            if not mw.current_file or os.path.normcase(os.path.abspath(file_path)) != os.path.normcase(os.path.abspath(mw.current_file)):
                return
            dlg.active_file, dlg.active_entries = mw.current_file, mw.entries
            mw._jump_to_entry_index(entry_idx)

        def _on_modified():
            result = getattr(dlg, "_last_mutation_result", {}) or {}
            if result.get("active_changed"):
                # الإجراء الجماعي حُفظ على مستوى كل ملف بالفعل ولا يملك تراجعاً
                # عابراً للملفات؛ لقطة قديمة لا يجب أن تطمس تعديله بصمت.
                mw._undo_stack.clear()
                mw._redo_stack.clear()
                mw._update_undo_actions()
                mw._populate_table()
                mw._refresh_counter()
                mw._clear_dirty()
            if getattr(mw, "folder_panel", None) is not None:
                mw.folder_panel._refresh_all_row_visuals()

        dlg.jumpToFileLine.connect(_on_jump)
        dlg.projectModified.connect(_on_modified)
        mw._folder_search_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._folder_search_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _load_pak_with_key(self, handler, path):
        """يفتح حزمة pak؛ إن كانت مشفّرة يسأل عن مفتاح AES (ويتذكّر آخر مفتاح ناجح)."""
        mw = self.window
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        remembered = mw.config.get("pak_aes_key", "") or ""
        key_text = remembered
        msg = None
        for attempt in range(6):
            try:
                handler.set_key(key_text)
                entries = mw._run_busy("جارٍ فتح الحزمة…", lambda: handler.load(path))
                if key_text and key_text != remembered:
                    mw.config.set("pak_aes_key", key_text)
                    mw.config.save()
                return entries
            except PakEncryptedError as exc:
                if attempt == 0 and not key_text:
                    msg = "هذه الحزمة مشفّرة.\nأدخل مفتاح AES-256 الخاص باللعبة (hex أو base64):"
                else:
                    msg = f"{exc}\nأعد إدخال مفتاح AES-256 (hex أو base64):"
                text, ok = QInputDialog.getText(
                    mw, "🔒 مفتاح AES", msg, QLineEdit.Normal, key_text)
                if not ok:
                    raise ValueError("تعذّر فتح الحزمة المشفّرة بدون مفتاح AES.") from exc
                key_text = text.strip()
        raise ValueError("تجاوزت عدد المحاولات المسموحة لإدخال المفتاح.")

    def _ask_uasset_columns(self, handler, path):
        """جدول DataTable: يسأل عن عمودي القراءة/الكتابة (ويتذكّرهما). يعدّل المعالج قبل load."""
        mw = self.window
        if not mw.config.get("uasset_ask_columns", True):
            return
        try:
            cols = type(handler).peek_columns(path)
        except Exception:
            _swallowed()
            return                                   # المعالج سيعرض الخطأ الحقيقي عند التحميل
        if len(cols) < 2:
            return
        from ui.uasset_columns_dialog import UassetColumnsDialog
        dlg = UassetColumnsDialog(mw, cols, handler.source_column, handler.target_column,
                                  os.path.basename(path))
        try:
            if not dlg.exec():
                return                                   # إلغاء: تبقى القيم الحالية
            handler.configure(dlg.source_column, dlg.target_column)
            mw.config.set("uasset_source_column", dlg.source_column)
            mw.config.set("uasset_target_column", dlg.target_column)
            if dlg.chk_remember.isChecked():
                mw.config.set("uasset_ask_columns", False)
            mw.config.save()
        finally:
            _dispose_dialog(dlg)

    def _load_psb_archive(self, handler, path):
        """أرشيف M2: يسأل عن مفتاح التشفير (ويتذكّره) ثم عن خانة اللغة المراد ترجمتها."""
        mw = self.window
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        remembered = mw.config.get("psb_key", "") or ""
        key_text, entries = remembered, None
        for attempt in range(6):
            try:
                handler.set_key(key_text)
                entries = mw._run_busy("جارٍ فك تشفير الأرشيف…", lambda: handler.load(path))
                if key_text and key_text != remembered:
                    mw.config.set("psb_key", key_text)
                    mw.config.save()
                break
            except PsbKeyError as exc:
                msg = ("هذا الأرشيف مشفّر.\nأدخل مفتاح التشفير الخاص باللعبة:" if attempt == 0 and not key_text
                       else f"{exc}\nأعد إدخال مفتاح التشفير:")
                text, ok = QInputDialog.getText(mw, "🔒 مفتاح التشفير", msg, QLineEdit.Normal, key_text)
                if not ok:
                    raise ValueError("تعذّر فتح الأرشيف بدون مفتاح التشفير.") from exc
                key_text = text.strip()
        if entries is None:
            raise ValueError("تجاوزت عدد المحاولات المسموحة لإدخال المفتاح.")
        langs = handler.langs
        if len(langs) > 1:
            try:
                counts = mw._run_busy("جارٍ عدّ نصوص خانات اللغة…", handler.slot_counts)
            except Exception:
                _swallowed()
                counts = [None] * len(langs)
            # رقم مجرد بعد التسمية: «5 نص» تنقلب داخل القائمة (لا تحترم علامات الاتجاه)
            items = ["{}  ·  {}".format(lb, "فارغة" if n == 0 else f"{n:,}" if n else "؟")
                     for lb, n in zip(langs, counts)]
            choice, ok = QInputDialog.getItem(
                mw, "🌐 لغة الترجمة",
                "اختر خانة اللغة التي ستُستبدل نصوصها بالترجمة\n(اللعبة تعرضها عند اختيار هذه اللغة)."
                "\nالرقم بجانب كل خانة = عدد نصوصها:",
                items, handler.lang_index or 0, False)
            idx = items.index(choice) if ok and choice in items else handler.lang_index
            if idx != handler.lang_index:
                if counts[idx] == 0:
                    QMessageBox.information(
                        mw, "خانة فارغة",
                        f"خانة «{langs[idx]}» لا تحوي نصوصاً في هذه اللعبة، فلا يوجد ما يُترجم فيها.\n"
                        f"فُتحت خانة «{langs[handler.lang_index]}» بدلاً منها.")
                else:
                    entries = handler.apply_language(idx)
        return entries

    def _on_bundle_assets_selected(self, ids):
        """تصفية جدول الترجمة بكائنات محددة من الحزمة ([] = الكل)."""
        mw = self.window
        if not mw.entries:
            return
        if not ids:
            mw._populate_table()
            return
        wanted = set(ids)
        mw._populate_table_indices(
            [i for i, e in enumerate(mw.entries) if e.get("asset") in wanted])

    def _refresh_bundle_progress(self):
        mw = self.window
        if mw.bundle_panel.isVisible():
            mw.bundle_panel.refresh_progress(mw.entries)

    def _refresh_bundle_fonts(self):
        mw = self.window
        h = mw.current_handler
        fonts = getattr(h, "fonts", None) if (_is_unity_bundle(h) or isinstance(h, UnrealPakHandler)) else None
        n = len(fonts or [])
        rep = sum(1 for f in (fonts or []) if h.font_replacement_for(f["id"]))
        mw.bundle_panel.set_fonts(n, rep)

    def _on_bundle_fonts_requested(self):
        """نافذة خطوط حزمة Unity أو Unreal (.pak): استخراج الأصلية واستبدالها."""
        mw = self.window
        h = mw.current_handler
        if not (_is_unity_bundle(h) or isinstance(h, UnrealPakHandler)) or not getattr(h, "fonts", None):
            return
        try:
            from ui.font_replace_dialog import FontReplaceDialog
            before_rep = dict(h.font_replacements)
            dlg = FontReplaceDialog(h, mw, start_dir=os.path.dirname(mw.current_file or ""))
            try:
                dlg.exec()
            finally:
                _dispose_dialog(dlg)
            if h.font_replacements != before_rep:
                mw._mark_dirty()
                total_rep = sum(1 for f in h.fonts if h.font_replacement_for(f["id"]))
                mw._set_status(f"🔤 خطوط مستبدلة: {total_rep} — تُطبَّق عند الحفظ")
            mw._refresh_bundle_fonts()
        except Exception as exc:
            _swallowed()
            QMessageBox.critical(mw, "خطوط الحزمة", str(exc))

    def _on_bundle_generic_toggled(self, on):
        """تفعيل/تعطيل وضع «كل نصوص MonoBehaviour» دون فقد ترجمات حالية."""
        mw = self.window
        h = mw.current_handler
        if not _is_unity_bundle(h):
            return
        try:
            mw._set_status("جارٍ فحص نصوص MonoBehaviour…")
            QApplication.processEvents()
            if on:
                h.scan_generic()
            else:
                # إزالة الإدخالات العامة غير المترجمة فقط: أعد التحميل مع حفظ الترجمات
                saved = {(e.get("asset"), tuple(e.get("tree_path") or ())): e
                         for e in mw.entries
                         if e.get("unity_kind") == "mono" and e.get("translated")}
                h.generic_mono = False
                h.load(mw.current_file)
                for e in h.entries:
                    old = saved.get((e.get("asset"), tuple(e.get("tree_path") or ())))
                    if old:
                        e.update({k: old[k] for k in ("translated", "status") if k in old})
            mw.entries = h.entries
            mw.all_rows = mw._build_all_rows()
            mw._populate_table()
            mw.bundle_panel.populate(h.assets, h.type_counts, mw.entries)
            if hasattr(mw, "spn_start"):
                mw.spn_start.setValue(1)
            mw.spn_end.setValue(0)
            mw._set_status("حزمة Unity: " + mw._n_lines_ar(len(mw.entries)))
        except Exception as exc:
            QMessageBox.critical(mw, "خطأ في حزمة Unity", str(exc))

    def _sync_folder_panel_active(self):
        mw = self.window
        if getattr(mw, "folder_project", None) is not None and getattr(mw, "folder_panel", None) is not None:
            if mw.current_file:
                mw.folder_panel.update_file_entries(mw.current_file, mw.entries)

    def _update_bundle_panel(self):
        """يُظهر اللوحة اليسارية لحزم Unity ويخفيها لباقي الصيغ."""
        mw = self.window
        h = mw.current_handler
        is_bundle = _is_unity_bundle(h) or isinstance(h, (UnrealPakHandler, PsbArchiveHandler))
        mw.bundle_panel.setVisible(is_bundle)
        if not is_bundle:
            return
        is_unity = _is_unity_bundle(h)
        mw.bundle_panel.chk_generic.setVisible(is_unity)        # الوضع العام خاص بـ Unity
        mw.bundle_panel.lbl_title.setText(
            "📦 محتويات الحزمة" if is_unity else
            "📜 ملفات السيناريو" if isinstance(h, PsbArchiveHandler) else "🎮 ملفات النصوص في الحزمة (locres / DataTable)")
        mw.bundle_panel.chk_generic.blockSignals(True)
        mw.bundle_panel.chk_generic.setChecked(bool(h.generic_mono))
        mw.bundle_panel.chk_generic.blockSignals(False)
        mw.bundle_panel.populate(h.assets, h.type_counts, mw.entries)
        mw._refresh_bundle_fonts()
        sizes = mw._main_splitter.sizes()
        b_idx = mw._main_splitter.indexOf(mw.bundle_panel)
        if b_idx >= 0 and len(sizes) > b_idx and sizes[b_idx] < 150:
            total = sum(sizes) or 1200
            sizes[b_idx] = 260
            sizes[-2] = max(total - sum(sizes[:-2]) - sizes[-1], 300)
            mw._main_splitter.setSizes(sizes)

    def _populate_table(self, data=None):
        """
        يُحدّث الجدول الافتراضي — لا يُنشئ أي widgets، فوري مهما كان الحجم.
        """
        mw = self.window
        mw._table_populated_in_load = True
        mw.entries_model.setup(
            mw.entries,
            mw.all_rows,
            skip_pfx     = mw.config.get("skip_prefixes", []),
            skip_key_pfx = mw.config.get("skip_key_prefixes", []),
            to_display   = mw._to_display,
        )
        # ضبط عرض عمود الأرقام تلقائياً حسب عدد السطور
        total_rows = len(mw.entries)
        if total_rows > 9999:
            col_width = 75
        elif total_rows > 999:
            col_width = 60
        else:
            col_width = 50
        mw.table.setColumnWidth(0, col_width)
        # حدّث مرجع entries في الـ delegate
        if hasattr(mw, "_inline_delegate"):
            mw._inline_delegate._entries = mw.entries
        helper = getattr(mw, "_col_layout_helper", None)
        if helper is not None:
            helper.sync_sort_indicator()
        if hasattr(mw, "_sync_table_search_highlight"):
            mw._sync_table_search_highlight("")
        mw._refresh_counter()

    def _populate_table_indices(self, indices):
        """تصفية الجدول لعرض entry indices محددة فقط."""
        mw = self.window
        mw.entries_model.set_filter_entry_indices(indices)
        mw._refresh_counter()

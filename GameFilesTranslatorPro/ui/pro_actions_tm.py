#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
لوحة ذاكرة الترجمة (TM): البحث والتعلّم والاستبدال — مزيج مستقل.

نقل بنيوي بلا تغيير سلوك من `ui/pro_actions.py`: `ProActionsMixin` يرث `ProTmMixin`.
"""

from utils.errors import swallowed as _swallowed
import os
import weakref
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QVBoxLayout, QLabel, QMessageBox
from ui import pro_theme as T
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog


class ProTmMixin:
    """ذاكرة الترجمة: اللوحة، البحث، التعلّم، الملء التلقائي، التحليل."""

    def _tm_cache(self):
        """فهرس الذاكرة لزوج اللغتين الحالي (يُبنى مرة ويتحدّث تلقائياً)، أو None إن كانت متوقفة."""
        if not getattr(self.engine, "tm_enabled", True):
            return None
        tm = self._get_tm()
        if tm is None:
            return None
        from utils.tm_service import get_cache
        src, tgt = self._analysis_lang_codes()
        return get_cache(tm, src, tgt)

    def _set_tm_panel_visible(self, on):
        on = bool(on)
        act = getattr(self, "act_tm_panel", None)
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
        if getattr(self, "tm_panel", None) is not None:
            self.tm_panel.setVisible(on)
            if on:
                self._tm_lookup_now()
        if self.config.get("tm_panel_visible", True) != on:
            self.config.set("tm_panel_visible", on)
            try:
                self.config.save()
            except Exception:
                _swallowed()

    def _restore_tm_split(self):
        sp = getattr(self, "_edit_split", None)
        if sp is None or self.tm_panel.collapsed:
            return
        total = sum(sp.sizes()) or sp.height()
        if total < 300:                                      # لم تُعرض النافذة بعد
            return
        h = int(self.config.get("tm_panel_height", self.TM_PANEL_DEFAULT_H) or self.TM_PANEL_DEFAULT_H)
        h = max(self.tm_panel.minimumHeight(), min(h, max(total - 260, self.tm_panel.minimumHeight())))
        sp.setSizes([max(total - h, 1), h])

    def _save_tm_split(self):
        sp = getattr(self, "_edit_split", None)
        if sp is None or self.tm_panel.collapsed or self.tm_panel.isHidden():
            return
        h = sp.sizes()[1]
        if h > 0 and self.config.get("tm_panel_height") != h:
            self.config.set("tm_panel_height", h)
            try:
                self.config.save()
            except Exception:
                _swallowed()

    def _on_tm_collapsed(self, collapsed):
        if self.config.get("tm_panel_collapsed", False) != bool(collapsed):
            self.config.set("tm_panel_collapsed", bool(collapsed))
            try:
                self.config.save()
            except Exception:
                _swallowed()
        sp = getattr(self, "_edit_split", None)
        if sp is not None and collapsed:
            # الفاصل لا يعيد التوزيع وحده عند تغيّر الحد الأقصى ⇒ أعطِ المساحة لصندوق الترجمة صراحة
            total = sum(sp.sizes())
            h = self.tm_panel.maximumHeight()
            if total > h:
                sp.setSizes([total - h, h])
        if not collapsed:
            _self_ref = weakref.ref(self)

            def _restore_split():
                w = _self_ref()
                if w is None or getattr(w, "_shutting_down", False):
                    return
                try:
                    w._restore_tm_split()
                except RuntimeError:
                    _swallowed()

            QTimer.singleShot(0, _restore_split)
            self._tm_lookup_now()

    def _set_tm_learn(self, on):
        on = bool(on)
        if self.config.get("tm_learn_edits", True) != on:
            self.config.set("tm_learn_edits", on)
            try:
                self.config.save()
            except Exception:
                _swallowed()
        self._set_status("حفظ التعديلات في ذاكرة الترجمة: " + ("مفعّل" if on else "متوقّف"))

    def _tm_lookup_now(self):
        panel = getattr(self, "tm_panel", None)
        if panel is None or not panel.isVisible() or panel.in_search_mode():
            return
        idx = self._get_selected_entry_idx()
        if idx is None or not (0 <= idx < len(self.entries)):
            panel.show_message("اختر سطراً لعرض تطابقات الذاكرة.")
            return
        source = self.entries[idx].get("value", "") or ""
        cache = self._tm_cache()
        if cache is None:
            matches, size = [], -1
            if not getattr(self.engine, "tm_enabled", True):
                panel.show_message("ذاكرة الترجمة متوقفة.")
                return
        else:
            try:
                matches, size = cache.lookup(source, limit=5), len(cache)
            except Exception:
                _swallowed()
                matches, size = [], -1
        terms = []
        try:
            from translation_engine.glossary import get_glossary
            from utils.tm_service import glossary_hits
            g = get_glossary()
            if getattr(g, "enabled", True):
                terms = glossary_hits(g, source)
        except Exception:
            _swallowed()
            terms = []
        panel.show_matches(source, matches, terms, size)

    def _tm_concordance(self, query, in_target=False):
        cache = self._tm_cache()
        if cache is None:
            self.tm_panel.show_message("ذاكرة الترجمة متوقفة.")
            return
        res, total = cache.concordance(query, in_target=in_target, limit=100)
        self.tm_panel.show_concordance(query, res, total)

    def _tm_search_shortcut(self):
        """Ctrl+Shift+K: ابحث في الذاكرة عن النص المحدد في المحرر (أو اكتب عبارة)."""
        if getattr(self, "tm_panel", None) is None:
            return
        if not self.tm_panel.isVisible():
            self._set_tm_panel_visible(True)
        if self.tm_panel.collapsed:
            self.tm_panel.set_collapsed(False)
        sel = ""
        for ed in (self.txt_translated, self.txt_original):
            t = ed.textCursor().selectedText().replace("\u2029", " ").strip()
            if t:
                sel = t
                break
        self.tm_panel.start_search(sel)

    def _tm_insert_number(self, n):
        panel = getattr(self, "tm_panel", None)
        if panel is None or not panel.isVisible() or self._get_selected_entry_idx() is None:
            return
        if not panel.activate_number(n):
            self._set_status("لا توجد نتيجة رقم {} في لوحة الذاكرة".format(n))

    def _tm_insert_replace(self, text):
        if self._get_selected_entry_idx() is None:
            self._set_status("⚠️ اختر سطراً أولاً")
            return
        self.txt_translated.setPlainText(self._to_edit(text))
        c = self.txt_translated.textCursor()
        c.movePosition(c.MoveOperation.End)
        self.txt_translated.setTextCursor(c)
        self.txt_translated.setFocus()
        self._set_status("أُدرجت ترجمة من الذاكرة — راجعها ثم Ctrl+Enter للتطبيق")

    def _tm_insert_at_cursor(self, text):
        if self._get_selected_entry_idx() is None:
            self._set_status("⚠️ اختر سطراً أولاً")
            return
        self.txt_translated.insertPlainText(text)
        self.txt_translated.setFocus()

    def _tm_learn(self, idx):
        """بعد تطبيق ترجمة: احفظها في ذاكرة الترجمة (مثل تأكيد السطر في memoQ)."""
        if idx is None or not (0 <= idx < len(self.entries)):
            return False
        if not self.config.get("tm_learn_edits", True) or not getattr(self.engine, "tm_enabled", True):
            return False
        e = self.entries[idx]
        src, tr = (e.get("value") or "").strip(), (e.get("translated") or "").strip()
        if e.get("status") != "edited" or not src or not tr or tr == src:
            return False
        tm = self._get_tm()
        if tm is None:
            return False
        s_code, t_code = self._analysis_lang_codes()
        try:
            ok = tm.add(src, tr, s_code, t_code, game=os.path.basename(self.current_file or ""), origin="human")
        except Exception:
            _swallowed()
            ok = False
        if ok and getattr(self, "tm_panel", None) is not None and self.tm_panel.isVisible():
            self._tm_timer.start()
        return ok

    def _tm_edit_entry(self, m):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit
        dlg = QDialog(self)
        dlg.setWindowTitle("تعديل مدخل في ذاكرة الترجمة")
        dlg.setLayoutDirection(Qt.LeftToRight)
        dlg.resize(560, 300)
        lay = QVBoxLayout(dlg)
        src = QLabel(m.source)
        src.setWordWrap(True)
        src.setTextInteractionFlags(Qt.TextSelectableByMouse)
        src.setStyleSheet("padding:8px; border-radius:8px; background:{};".format(T.tok(self._ui_mode)["bg3"]))
        lay.addWidget(self._label("الأصل", "FieldLabel"))
        lay.addWidget(src)
        lay.addWidget(self._label("الترجمة المحفوظة", "FieldLabel"))
        ed = QPlainTextEdit(m.target)
        ed.setFont(T.mono_font(10.5))
        lay.addWidget(ed, 1)
        bb = QDialogButtonBox()
        bb.addButton("حفظ", QDialogButtonBox.AcceptRole)
        bb.addButton("إلغاء", QDialogButtonBox.RejectRole)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        self._tm_edit_dialog = dlg
        try:
            if dlg.exec() != QDialog.Accepted:
                return False
            new = ed.toPlainText().strip()
        finally:
            self._tm_edit_dialog = None
            _dispose_dialog(dlg)
        if not new or new == m.target:
            return False
        s_code, t_code = self._analysis_lang_codes()
        ok = self._get_tm().update_target(m.source, new, s_code, t_code)
        self._tm_refresh_after_change()
        self._set_status("✓ عُدّلت الترجمة في الذاكرة" if ok else "⚠️ تعذّر تعديل المدخل")
        return ok

    def _tm_delete_entry(self, m):
        short = m.source if len(m.source) <= 80 else m.source[:77] + "…"
        if self._ask("حذف من الذاكرة", "حذف هذا المدخل من ذاكرة الترجمة نهائياً؟\n\n" + short,
                     ["حذف", "إلغاء"], default=1, icon=QMessageBox.Warning) != 0:
            return False
        s_code, t_code = self._analysis_lang_codes()
        self._get_tm().delete(m.source, s_code, t_code)
        self._tm_refresh_after_change()
        self._set_status("🗑 حُذف المدخل من ذاكرة الترجمة")
        return True

    def _tm_refresh_after_change(self):
        panel = getattr(self, "tm_panel", None)
        if panel is None:
            return
        if panel.in_search_mode():
            panel._emit_search()
        else:
            self._tm_lookup_now()

    def _analysis_lang_codes(self):
        src = getattr(self.engine, "source_lang", "") or ""
        tgt = getattr(self.engine, "target_lang", "") or ""
        try:
            from translation_engine.translator import TranslationEngine as _TE
            if hasattr(self, "cmb_source"):
                src = _TE.get_language_code(self.cmb_source.currentText()) or src
            if hasattr(self, "cmb_target"):
                tgt = _TE.get_language_code(self.cmb_target.currentText()) or tgt
        except Exception:
            _swallowed()
        return src, tgt

    def _show_analysis(self):
        """«تحليل الملف»: فئات · كلمات · تطابقات الذاكرة · التكرارات — قبل بدء الترجمة."""
        if not self.entries:
            self._set_status("⚠️ افتح ملفاً أولاً لتحليله")
            return
        from utils import analysis as _AN
        from ui.analysis_dialog import AnalysisDialog, run_analysis
        src, tgt = self._analysis_lang_codes()
        tm_rows = []
        if self.config.get("tm_enabled", True) is not False:
            tm_rows = _AN.load_tm_rows(self._get_tm(), src, tgt)
        res = run_analysis(self, self.entries, tm_rows)
        if res is None:
            self._set_status("أُلغي التحليل")
            return
        tm_info = "ذاكرة الترجمة: \u2066{:,}\u2069 مدخل (\u2066{} → {}\u2069)".format(
            res.tm_size, src or "?", tgt or "?")
        dlg = AnalysisDialog(self, res, self.current_file, tm_info, self._auto_propagate_on())
        dlg.auto_propagate_toggled.connect(self._set_auto_propagate)
        dlg.fill_tm_requested.connect(lambda: dlg.mark_filled(self._fill_tm_exact(res)))
        self._analysis_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._analysis_dialog = None
            _dispose_dialog(dlg)

    def _fill_tm_exact(self, res):
        """املأ الأسطر ذات التطابق 100% من الذاكرة (والتكرارات المطابقة لها) — تراجع واحد."""
        from utils.status import Status, get as _st
        todo = [(i, t) for i, t in res.tm_target.items()
                if 0 <= i < len(self.entries) and t
                and _st(self.entries[i]) in (Status.NEW, Status.ERROR, Status.FUZZY, Status.PENDING)]
        if not todo:
            return 0
        self._push_undo("ملء تطابقات الذاكرة 100%")
        changed = []
        for i, t in todo:
            self.entries[i]["translated"] = t
            self.entries[i]["status"] = "✅ TM"
            changed.append(i)
        if len(changed) > 2000:
            self._populate_table()
            self._refresh_counter()
        else:
            for i in changed:
                self.entries_model.notify_row_changed(i)
            self._refresh_counter(changed)
        self._mark_dirty()
        cur = self._get_selected_entry_idx()
        if cur is not None and cur in res.tm_target:
            self.txt_translated.setPlainText(self._to_edit(self.entries[cur].get("translated", "")))
        self._set_status("✅ مُلئ {:,} سطر من ذاكرة الترجمة (تطابق 100%) — Ctrl+Z للتراجع".format(len(changed)))
        return len(changed)

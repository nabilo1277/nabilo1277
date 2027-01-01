#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إجراءات القاموس: التفعيل والبحث والإضافة والتعديل والحذف والتطبيق — منقولة من `ui/glossary_dialog.py`.

فصل بنيوي فقط (لا تغيير سلوك): `GlossaryDialog` يرث `GlossaryActionsMixin`.
"""

from utils.errors import swallowed as _swallowed

import re

from PySide6.QtWidgets import QMessageBox

from utils.glossary_helpers import _AR_RE
from ui.glossary_widgets import COL_TGT, TITLE

_ASYNC_THRESHOLD = 3000


class GlossaryActionsMixin:
    """تفعيل/تعطيل · بحث · إضافة وتعديل وحذف وتراجع · تطبيق على الملف."""

    def _sync_enabled_ui(self):
        on = bool(getattr(self.glossary, "enabled", True))
        self.lbl_switch.setText("مفعّل" if on else "معطّل")
        self.lbl_switch.setStyleSheet("font-weight:600; background:transparent; color:{};".format(
            self._tok("success" if on else "text3")))
        self.banner.setVisible(not on)

    def _update_empty(self):
        if self.model.rowCount() == 0:
            self.lbl_empty.setText("القاموس فارغ.\nأضف مصطلحاً من الأعلى، أو استورد ملفاً، أو استعد القاموس الافتراضي من ⋯")
            self.body.setCurrentIndex(1)
        elif self.proxy.rowCount() == 0:
            if self.proxy.text:
                self.lbl_empty.setText("لا توجد نتائج لـ «{}»".format(self.txt_search.text().strip()))
            elif self.proxy.mode == "pending":
                self.lbl_empty.setText("كل المصطلحات مطبّقة في الملف ✓")
            else:
                self.lbl_empty.setText("لا توجد مصطلحات من القاموس في هذا الملف")
            self.body.setCurrentIndex(1)
        else:
            self.body.setCurrentIndex(0)

    def _update_actions(self, *_):
        sel = self.selected_terms() if self.table.selectionModel() else []
        self.btn_delete.setEnabled(bool(sel))
        on = bool(getattr(self.glossary, "enabled", True))
        pend = getattr(self, "pending_lines", 0)
        self.btn_apply.setEnabled(bool(self.entries) and on and pend > 0)
        if not self.entries:
            self.btn_apply.setToolTip("افتح ملفاً أولاً")
        elif not on:
            self.btn_apply.setToolTip("القاموس معطّل")
        elif pend:
            self.btn_apply.setToolTip("صحّح {:,} سطراً بقي فيها مصطلح بالإنجليزية (Ctrl+Z للتراجع)".format(pend))
        else:
            nd = int(getattr(self, "differ_terms", 0) or 0)
            self.btn_apply.setToolTip(
                "لم يبقَ مصطلح بالإنجليزية ليُستبدل. {:,} مصطلحاً تُرجم بكلمة غير مقابل القاموس "
                "(الحالة «بكلمة أخرى») — هذه تُراجع يدوياً.".format(nd)
                if nd else "كل الأسطر ملتزمة بالقاموس")
        self.btn_apply.setText("تطبيق على الملف  ({:,})".format(pend) if pend and self.entries
                               else "تطبيق على الملف")
        if not self.btn_undo_del.isVisible():
            if sel:
                self.lbl_hint.setText("{:,} محدد · انقر مرتين للتعديل · Delete للحذف".format(len(sel)))
            else:
                shown, total = self.proxy.rowCount(), self.model.rowCount()
                self.lbl_hint.setText("يعرض {:,} من {:,} مصطلح".format(shown, total) if shown != total
                                      else "{:,} مصطلح".format(total))

    def _hint_add(self, text, color_key="text3"):
        self.lbl_add_hint.setText(text)
        self.lbl_add_hint.setStyleSheet("color:{}; background:transparent;".format(self._tok(color_key)))

    def _count_src_hits_fast(self, src: str) -> int:
        cache_key = (len(self.entries), src.lower())
        if cache_key in self._hint_hits_cache:
            return self._hint_hits_cache[cache_key]
        src_low = src.lower()
        pat = re.compile(r"\b" + re.escape(src) + r"\b", re.I)
        n = 0
        for e in self.entries:
            val = str(e.get("value", "") or "")
            if src_low in val.lower() and pat.search(val):
                n += 1
        if len(self._hint_hits_cache) > 512:
            self._hint_hits_cache.clear()
        self._hint_hits_cache[cache_key] = n
        return n

    def _run_deferred_add_hint(self):
        if self._closing:
            return
        src = self.src_entry.text().strip()
        tgt = self.tgt_entry.text().strip()
        if not src or not self.entries:
            return
        if self._find_key(src) or (tgt and src.lower() == tgt.lower()) or (tgt and not _AR_RE.search(tgt)):
            return
        n = self._count_src_hits_fast(src)
        self._hint_add("يظهر في {:,} سطر من الملف المفتوح".format(n) if n
                       else "لا يظهر في الملف المفتوح", "accent" if n else "text3")

    def _update_add_hint(self, *_):
        self._hint_timer.stop()
        src = self.src_entry.text().strip()
        tgt = self.tgt_entry.text().strip()
        key = self._find_key(src) if src else None
        self.btn_add.setText("تحديث" if key else "إضافة")
        if key:
            cur = self.terms().get(key, "")
            self._hint_add("موجود مسبقاً: {} ← {}  — سيُحدَّث بالترجمة الجديدة".format(key, cur), "warning")
        elif src and tgt and src.lower() == tgt.lower():
            self._hint_add("الترجمة مطابقة للأصل — لا فائدة من إضافتها", "danger")
        elif tgt and not _AR_RE.search(tgt):
            self._hint_add("تنبيه: الترجمة لا تحتوي حروفاً عربية", "warning")
        elif src and self.entries:
            cache_key = (len(self.entries), src.lower())
            if cache_key in self._hint_hits_cache or len(self.entries) <= _ASYNC_THRESHOLD:
                n = self._count_src_hits_fast(src)
                self._hint_add("يظهر في {:,} سطر من الملف المفتوح".format(n) if n
                               else "لا يظهر في الملف المفتوح", "accent" if n else "text3")
            else:
                self._hint_add("جارٍ عدّ الظهور في الملف…", "text3")
                self._hint_timer.start()
        else:
            self._hint_add("اضغط Enter للانتقال إلى الترجمة، ثم Enter للإضافة")
        self.btn_add.setEnabled(bool(src and tgt and src.lower() != tgt.lower()))

    def _set_mode(self, mode):
        self.proxy.set_mode(mode)
        self._update_empty()
        self._update_actions()

    def _on_search(self, text):
        self.proxy.set_text(text)
        self._update_empty()
        self._update_actions()

    def _clear_undo(self):
        self._last_deleted = {}
        self.btn_undo_del.hide()

    # ── أفعال ────────────────────────────────────────────────────
    def add_term(self, src: str, tgt: str) -> bool:
        src, tgt = (src or "").strip(), (tgt or "").strip()
        if not src or not tgt or src.lower() == tgt.lower():
            return False
        old = self._find_key(src)
        if old is not None and old != src:
            self.glossary.remove(old)               # نفس المصطلح بحالة أحرف مختلفة → استبدال
        ok = bool(self.glossary.add(src, tgt))
        if ok:
            self._clear_undo()
            self.refresh(keep_src=src)
        return ok

    def add_from_fields(self):
        src, tgt = self.src_entry.text().strip(), self.tgt_entry.text().strip()
        if not src:
            self.src_entry.setFocus()
            return
        if not tgt:
            self.tgt_entry.setFocus()
            return
        existed = self._find_key(src) is not None
        if self.add_term(src, tgt):
            self.src_entry.clear()
            self.tgt_entry.clear()
            self.src_entry.setFocus()
            self._hint_add("{}: {} ← {}".format("حُدِّث" if existed else "أُضيف", src, tgt), "success")

    def _on_edit(self, src: str, col: int, value: str):
        value = (value or "").strip()
        terms = self.terms()
        if src not in terms or not value:
            return
        if col == COL_TGT:
            if value == terms[src] or value.lower() == src.lower():
                return
            self.glossary.add(src, value)
            self.refresh(keep_src=src)
            return
        # إعادة تسمية الأصل
        if value == src:
            return
        other = self._find_key(value)
        if other is not None and other != src:
            QMessageBox.warning(self, TITLE, "المصطلح «{}» موجود مسبقاً.".format(other))
            return
        tgt = terms[src]
        self.glossary.remove(src)
        self.glossary.add(value, tgt)
        self._clear_undo()
        self.refresh(keep_src=value)

    def delete_selected(self) -> int:
        sel = self.selected_terms()
        if not sel:
            return 0
        terms = self.terms()
        self._last_deleted = {k: terms[k] for k in sel if k in terms}
        for k in sel:
            self.glossary.remove(k)
        self.refresh()
        n = len(self._last_deleted)
        self.lbl_hint.setText("حُذف {:,} مصطلح".format(n) if n > 1 else
                              "حُذف «{}»".format(next(iter(self._last_deleted), "")))
        self.btn_undo_del.show()
        return n

    def undo_delete(self):
        if not self._last_deleted:
            return
        first = None
        for k, v in self._last_deleted.items():
            self.glossary.add(k, v)
            first = first or k
        self._clear_undo()
        self.refresh(keep_src=first)

    def _push_undo(self, label):
        w = self.parent()
        while w is not None:
            if hasattr(w, "_push_undo"):
                try:
                    w._push_undo(label)
                except Exception:
                    _swallowed()
                return
            w = w.parent()

    def apply_to_file(self) -> int:
        """يصحّح الأسطر التي بقي فيها مصطلح بالإنجليزية — يُرجع عدد الأسطر المتغيّرة."""
        if not self.entries or not getattr(self.glossary, "enabled", True):
            return 0
        changes = []
        for i, e in enumerate(self.entries):
            t = e.get("translated", "")
            if t:
                new_t = self.glossary.apply(t, e.get("value", ""))
                if new_t != t:
                    changes.append((i, new_t))
        if not changes:
            return 0
        self._push_undo("القاموس — تطبيق على الملف")
        for i, new_t in changes:
            self.entries[i]["translated"] = new_t
        self.entries_changed.emit()
        self.refresh()
        return len(changes)

    def _apply_clicked(self):
        n = self.apply_to_file()
        if n:
            self.lbl_hint.setText("صُحّح {:,} سطراً بالقاموس — Ctrl+Z في النافذة الرئيسية للتراجع".format(n))

    def _on_toggle(self, on):
        self.glossary.enabled = bool(on)
        try:
            self.glossary.save()
        except Exception:
            _swallowed()
        self._sync_enabled_ui()
        self._update_actions()

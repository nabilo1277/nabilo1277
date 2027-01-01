#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NavigationController — extracted from MainWindow without changing behaviour."""


import os
import re

from PySide6.QtWidgets import (
    QMenu, QMessageBox,
)
from PySide6.QtCore import (
    Qt, QTimer,
)





from utils.status import Status

# ── ثيم داكن (QSS) ────────────────────────────────────────────────

from ..model import _st

# من هذا العدد فصاعداً يُحسب عدّ الحالات عند فتح الملف في خيط خلفي
_BG_STATS_MIN = 50_000


class NavigationController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _selected_vis_rows(self) -> list:
        """يُرجع أرقام الصفوف المرئية المحددة بسرعة عبر selectedRows(0) بدلاً من selectedIndexes()."""
        mw = self.window
        try:
            sm = mw.table.selectionModel()
            if sm is None:
                return []
            sel_rows = sm.selectedRows(0)
            if sel_rows:
                return sorted(idx.row() for idx in sel_rows)
            return sorted(set(idx.row() for idx in mw.table.selectedIndexes()))
        except RuntimeError:
            return []

    def _on_select(self, *args):
        mw = self.window
        rows = mw._selected_vis_rows()
        mw._last_selected_vis_rows = rows
        if not rows:
            mw.txt_original.clear()
            mw.txt_translated.clear()
            mw.lbl_nl_hint.setText("")
            return

        vis_row   = rows[0]
        entry_idx = mw.entries_model.entry_idx_at(vis_row)
        if entry_idx is None or entry_idx < 0 or entry_idx >= len(mw.entries):
            return

        e = mw.entries[entry_idx]
        orig_val = e.get("value", "")
        tr_text  = e.get("translated", "")

        mw.txt_original.setPlainText(mw._to_edit(orig_val))
        mw.txt_original.setLayoutDirection(Qt.LeftToRight)
        mw.txt_translated.setPlainText(mw._to_edit(tr_text))
        mw.txt_translated.setLayoutDirection(Qt.LeftToRight)

        hints = []
        nl_count = orig_val.count("\\n")
        if nl_count > 0:
            hints.append(f"⚠️ يحتوي {nl_count} فاصل سطر (\\n) — يُحافَظ عليها تلقائياً")

        st = e.get("status", "")
        if e.get("old_value"):
            hints.append(
                f"⚠️ تغيّر النص الأصلي في تحديث اللعبة:\n"
                f"القديم: \"{e.get('old_value')}\"\n"
                f"راجع الترجمة أو اضغط «تطبيق» لاعتمادها."
            )
        elif st.startswith("🔶"):
            fuzzy_src = e.get("fuzzy_source", "")
            ratio     = e.get("fuzzy_ratio", 0)
            pct       = int(ratio * 100)
            hints.append(
                f"🔶 مطابقة تقريبية {pct}% من ذاكرة الترجمة — تشابه مع:\n\"{fuzzy_src}\"\n"
                f"راجع الترجمة وعدّلها إذا لزم، ثم اضغط Apply ✅"
            )

        mw.lbl_nl_hint.setText("\n".join(hints))

    def _on_double_click(self, index):
        mw = self.window
        if index.column() == 3:
            mw.table.edit(index)
        else:
            mw._on_select()

    def _start_inline_edit(self):
        """F2 — يفتح Inline Editor على السطر المحدد."""
        mw = self.window
        rows = mw._selected_vis_rows()
        if not rows:
            return
        vis_row = rows[0]
        index   = mw.entries_model.index(vis_row, 3)
        mw.table.setCurrentIndex(index)
        mw.table.edit(index)

    def _on_inline_committed(self, entry_idx: int, new_text: str):
        """بعد حفظ التعديل المباشر — حدّث Edit Panel اليمين."""
        mw = self.window
        if 0 <= entry_idx < len(mw.entries):
            mw.entries[entry_idx].pop("old_value", None)
            mw.entries[entry_idx].pop("old_key", None)
            mw.entries[entry_idx].pop("similarity", None)
        mw._inline_delegate._entries = mw.entries
        current_idx = mw._get_selected_entry_idx()
        if current_idx == entry_idx:
            mw.txt_translated.setPlainText(mw._to_edit(new_text))
            if hasattr(mw, "_enforce_ltr_translation"):
                mw._enforce_ltr_translation()
        mw._on_select()

    def _get_selected_entry_idx(self):
        """يُرجع entry_idx للصف الأول المحدد، أو None."""
        mw = self.window
        rows = mw._selected_vis_rows()
        if not rows:
            return None
        entry_idx = mw.entries_model.entry_idx_at(rows[0])
        if entry_idx is None or entry_idx < 0 or entry_idx >= len(mw.entries):
            return None
        return entry_idx

    def _get_selected_entry_indices(self):
        """يُرجع قائمة entry_indices لكل الصفوف المحددة."""
        mw = self.window
        rows = mw._selected_vis_rows()
        result = []
        for r in rows:
            eidx = mw.entries_model.entry_idx_at(r)
            if eidx is not None and 0 <= eidx < len(mw.entries):
                result.append(eidx)
        return result

    def _show_context_menu(self, pos):
        mw = self.window
        indices = mw._get_selected_entry_indices()
        count   = len(indices)
        menu    = QMenu(mw)

        menu.addAction("Copy Selected",     mw._copy_selected)
        menu.addAction("Paste Translation", mw._paste_translation)
        menu.addSeparator()
        menu.addAction("Translate Selected", mw._translate_selected_rows)
        menu.addSeparator()
        menu.addAction("🔎 مراجعة الترجمة…", mw._show_qa_check)
        menu.addAction("👁 معاينة كما في اللعبة…", mw._show_player_preview)
        menu.addSeparator()

        # ── العربية للعبة (للألعاب التي لا تدعم العربية) ───────────
        mw._add_game_arabic_actions(menu, indices)
        menu.addSeparator()

        # ── Skip / Unskip ─────────────────────────────────────────
        skipped   = sum(1 for i in indices
                        if mw.entries[i].get("status") in ("skip", "⏭️"))
        unskipped = count - skipped

        if unskipped > 0:
            lbl_skip = f"⏭ Skip ({unskipped} سطر)" if count > 1 else "⏭ Skip"
            menu.addAction(lbl_skip, mw._skip_selected_rows)

        if skipped > 0:
            lbl_unskip = f"↩ Unskip ({skipped} سطر)" if count > 1 else "↩ Unskip"
            act_unskip = menu.addAction(lbl_unskip, mw._unskip_selected_rows)
            act_unskip.setToolTip("إلغاء التخطي وإعادة السطور لحالة غير مترجمة")

        menu.addSeparator()
        menu.addAction("Clear Selected", mw._clear_selected_translations)
        menu.exec(mw.table.viewport().mapToGlobal(pos))

    def _select_next(self):
        mw = self.window
        rows = list(set(idx.row() for idx in mw.table.selectedIndexes()))
        if not rows:
            return
        next_row = rows[0] + 1
        if next_row < mw.entries_model.rowCount():
            mw.table.clearSelection()
            mw.table.selectRow(next_row)
            mw.table.scrollTo(mw.entries_model.index(next_row, 0))
            mw._on_select()

    def _on_search_changed(self):
        mw = self.window
        mw._search_timer.start()

    def _search_entries(self):
        mw = self.window
        raw_q = mw.txt_search.text().strip()
        q = raw_q.lower()
        if hasattr(mw, "_sync_table_search_highlight"):
            mw._sync_table_search_highlight(raw_q)
        if not q:
            mw.entries_model.show_all()
            return
        visible = mw.entries_model.search_rows(q)
        mw.entries_model.set_filter(visible)

    def _on_filter_changed(self, index):
        """تغيير الفلتر من القائمة المنسدلة"""
        mw = self.window
        # ربط الفهرس بالفلتر
        # يجب أن يطابق ترتيب _FILTERS في _build_search_bar حرفياً
        # (كان «⏭️ Skipped» يعرض «أطول من 50» وتنزاح كل البقية بسطر).
        filter_map = {
            0: "all",
            1: "untranslated",
            2: "translated",
            3: "fuzzy",
            4: "error",
            5: "skipped",
            6: "pending",
            7: "long_50",
            8: "long_100",
            9: "has_tags",
            10: "edited",
            11: "pasted",
            12: "tm_only",
            13: "numbers_only",
        }
        key = filter_map.get(index, "all")
        mw._apply_smart_filter(key)

    def _apply_smart_filter(self, key):
        """تطبيق الفلتر الذكي مع إحصائيات"""
        mw = self.window
        mw._current_filter = key
        if hasattr(mw, "_sync_table_search_highlight"):
            mw._sync_table_search_highlight("")

        if key == "all":
            mw.entries_model.show_all()
            mw._refresh_counter()
            mw._set_status("🔍 عرض الكل")
            return

        # تطبيق الفلاتر المختلفة
        if key == "translated":
            indices = [i for i, e in enumerate(mw.entries)
                       if _st(e) in (Status.DONE, Status.EDITED, Status.PASTED)
                       and e.get("translated","").strip()]
        elif key == "untranslated":
            # غير مترجم = فارغ تماماً (بدون Fuzzy أو Skip أو Error)
            indices = [i for i, e in enumerate(mw.entries)
                       if not e.get("translated","").strip()
                       and _st(e) in (Status.NEW, Status.PENDING)]
        elif key == "fuzzy":
            indices = [i for i, e in enumerate(mw.entries) if _st(e) == Status.FUZZY]
        elif key == "error":
            indices = [i for i, e in enumerate(mw.entries) if _st(e) == Status.ERROR]
        elif key == "long_50":
            indices = [i for i, e in enumerate(mw.entries)
                       if len(e.get("value","")) > 50]
        elif key == "long_100":
            indices = [i for i, e in enumerate(mw.entries)
                       if len(e.get("value","")) > 100]
        elif key == "has_tags":
            tag_pattern = re.compile(r'\{[^}]+\}|<[^>]+>|\[[^\]]+\]|<<[^>]+>>|\[\[[^\]]+\]\]')
            indices = [i for i, e in enumerate(mw.entries)
                       if tag_pattern.search(e.get("value","")) or tag_pattern.search(e.get("translated",""))]
        elif key == "skipped":
            indices = [i for i, e in enumerate(mw.entries) if _st(e) == Status.SKIP]
        elif key == "pending":
            indices = [i for i, e in enumerate(mw.entries)
                       if _st(e) == Status.PENDING and not e.get("translated", "").strip()] \
                if mw.is_translating else []
        elif key == "edited":
            indices = [i for i, e in enumerate(mw.entries) if _st(e) == Status.EDITED]
        elif key == "pasted":
            indices = [i for i, e in enumerate(mw.entries) if _st(e) == Status.PASTED]
        elif key == "tm_only":
            indices = [i for i, e in enumerate(mw.entries)
                       if str(e.get("status","")).startswith("✅ TM")]
        elif key == "numbers_only":
            indices = [i for i, e in enumerate(mw.entries)
                       if re.match(r'^[\d\s\W]+$', e.get("value","")) and not re.search(r'[a-zA-Z\u0600-\u06FF]', e.get("value",""))]
        else:
            indices = list(range(len(mw.entries)))

        mw._populate_table_indices(indices)

        # إحصائيات
        total = len(mw.entries)
        count = len(indices)
        pct = int(count / total * 100) if total > 0 else 0
        mw._set_status(f"🔍 فلتر: {count} سطر ({pct}% من {total})")

    def _set_filter(self, key):
        """
        توافق قديم — يُفوّض إلى `_apply_smart_filter`.
        (كان يدعم 4 مفاتيح فقط: translated/untranslated/fuzzy/error،
         فأي مفتاح آخر مثل "skipped" كان يعرض **كل** الأسطر بصمت.)
        """
        mw = self.window
        mw._apply_smart_filter(key)

    def _select_all_rows(self):
        mw = self.window
        mw.table.selectAll()

    def _apply_table_wrap(self, on: bool, save: bool = True):
        """وضع «مريح»: سطران لكل خلية بدل القصّ عند الحد.

        يُطبَّق على المُفوَّضين (اللذين يرسمان العمودين 2 و3) بارتفاع صف ثابت ⇒
        بلا `resizeRowsToContents` الذي يمرّ على كل الصفوف ويجمّد الملفات الضخمة.
        """
        mw = self.window
        on = bool(on)
        for d in (getattr(mw, "_syntax_delegate", None),
                  getattr(mw, "_inline_delegate", None)):
            if d is not None and hasattr(d, "set_wrap"):
                d.set_wrap(on)
        table = getattr(mw, "table", None)
        if table is not None:
            # سطران فعليان حسب مقاييس الخط (لا نسبة تخمينية): كان 1.85× يترك فراغاً
            h = max(mw.ROW_H, table.fontMetrics().height() * 2 + 12) if on else mw.ROW_H
            table.verticalHeader().setDefaultSectionSize(h)
            table.viewport().update()
        if save:
            mw.config.set("table_wrap", on)
            mw.config.save()
        chk = getattr(mw, "chk_wrap", None)
        if chk is not None and chk.isChecked() != on:
            chk.blockSignals(True)
            chk.setChecked(on)
            chk.blockSignals(False)

    def _toggle_key_column(self):
        mw = self.window
        mw.table.setColumnHidden(1, not mw.chk_show_key.isChecked())
        helper = getattr(mw, "_col_layout_helper", None)
        if helper is not None:
            helper.apply()

    def _toggle_no_key_mode(self):
        """وضع بدون Key — يحفظ الحالة في config ويطبّقها عند فتح الملف."""
        mw = self.window
        enabled = mw.chk_no_key_mode.isChecked()

        # ── احفظ الحالة في config دائماً ─────────────────────────
        mw.config.set("no_key_mode", enabled)
        mw.config.save()

        # ── إذا لا يوجد ملف مفتوح → فقط احفظ الإعداد ────────────
        if not mw.current_file or not mw.current_handler:
            if enabled:
                mw._set_status("وضع بلا مفاتيح: سيُطبَّق عند فتح الملف التالي")
            else:
                mw._set_status("وضع بلا مفاتيح: مُعطَّل")
            return

        # ── إذا يوجد ملف مفتوح → طبّق فوراً ────────────────────
        if enabled:
            if hasattr(mw.current_handler, "detected_pattern"):
                mw.current_handler.detected_pattern = "plain_text"
                mw.current_handler._pattern_forced  = True
                try:
                    mw.entries  = mw.current_handler.load(mw.current_file)
                    mw.all_rows = mw._build_all_rows()
                    mw._populate_table()
                    mw.chk_show_key.setChecked(False)
                    mw._set_status("وضع بلا مفاتيح: كل سطر قيمة كاملة")
                except Exception as e:
                    QMessageBox.critical(mw, "خطأ", str(e))
        else:
            if hasattr(mw.current_handler, "_pattern_forced"):
                mw.current_handler._pattern_forced = False
                try:
                    mw.entries  = mw.current_handler.load(mw.current_file)
                    mw.all_rows = mw._build_all_rows()
                    mw._populate_table()
                    mw.chk_show_key.setChecked(True)
                    detected = getattr(mw.current_handler, "detected_pattern", "plain_text")
                    mw._set_status(f"وضع بلا مفاتيح: مُعطَّل — النمط: {detected}")
                except Exception as e:
                    QMessageBox.critical(mw, "خطأ", str(e))

    def _toggle_protection(self):
        mw = self.window
        mw.engine.protection_enabled = mw.chk_protection.isChecked()
        mw._sync_protection_action()

    def _status_stats_obj(self):
        mw = self.window
        st = getattr(mw, "_status_stats", None)
        if st is None:
            from utils.status_stats import StatusStats
            st = mw._status_stats = StatusStats()
        return st

    def _refresh_counter(self, changed=None):
        """changed: أرقام الأسطر التي تغيّرت إن كانت معروفة ⇒ تحديث جزئي سريع؛ وإلا عدّ كامل."""
        mw = self.window
        if not mw.entries:
            mw.lbl_counter.setText("")
            mw.lbl_sb_counter.setText("")
            return
        total  = len(mw.entries)
        # عدّ واحد مجمَّع (utils/status_stats) بدل مرورين كاملين مع تطبيع كل سطر
        stats  = mw._status_stats_obj()
        if (changed is None and total >= _BG_STATS_MIN and getattr(mw, "_loading_file", False)
                and os.environ.get("QT_QPA_PLATFORM") != "offscreen"):
            # عند فتح ملف كبير: العدّ الكامل في خيط خلفي حتى لا تتجمّد الواجهة
            entries = mw.entries
            mw._run_busy("جارٍ حساب الإحصاءات…", lambda: stats.rebuild(entries), show_after=5)
        else:
            stats.update(mw.entries, changed)
        summ   = stats.summary(getattr(mw, "is_translating", False))
        done   = summ["done"]
        errors = summ["error"]
        pct    = int(done / total * 100) if total else 0
        # رموز نصية بدل emoji: emoji لا تُرسم على كل الخطوط فتظهر مربعات فارغة
        label  = f"✓ {done} / {total}  ({pct}%)"
        if errors:
            label += f"   ✗ {errors}"
        mw.lbl_counter.setText(label)
        mw.lbl_sb_counter.setText(label)
        if getattr(mw, "bundle_panel", None) is not None and mw.bundle_panel.isVisible():
            mw._bundle_timer.start()      # debounce — لا نعيد العدّ مع كل حرف
        if getattr(mw, "folder_project", None) is not None:
            if mw.current_file:
                fitem = mw.folder_project.get_item(mw.current_file)
                if fitem is not None:
                    fitem.total = total
                    fitem.done = done
                    fitem.fuzzy = summ.get("fuzzy", 0)
                    fitem.scanned = True
            if not getattr(mw, "_loading_file", False) and getattr(mw, "folder_panel", None) is not None:
                tmr = getattr(mw, "_folder_panel_timer", None)
                if tmr is None:
                    tmr = mw._folder_panel_timer = QTimer(mw)
                    tmr.setSingleShot(True)
                    tmr.setInterval(80)
                    tmr.timeout.connect(mw._sync_folder_panel_active)
                if not tmr.isActive():
                    tmr.start()

    def _move_selection(self, delta):
        """تنقّل بين الأسطر الظاهرة (أي نتائج البحث عند تفعيله)"""
        mw = self.window
        model = mw.table.model()
        if model is None or model.rowCount() == 0:
            return
        cur = mw.table.currentIndex()
        row = cur.row() if cur.isValid() else -1
        nrow = min(max(row + delta, 0), model.rowCount() - 1)
        if nrow == row:
            return
        from PySide6.QtCore import QItemSelectionModel
        idx = model.index(nrow, 1)
        mw.table.setCurrentIndex(idx)
        mw.table.selectionModel().select(
            idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        mw.table.scrollTo(idx)

    def _f3_step(self, delta):
        """F3: النتيجة التالية في «بحث واستبدال» إن كان بحث نشطاً، وإلا السطر التالي."""
        mw = self.window
        mw._move_selection(delta)

    def _focus_search(self):
        mw = self.window
        mw.txt_search.setFocus()
        mw.txt_search.selectAll()

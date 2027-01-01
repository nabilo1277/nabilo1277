#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مزيج الإحصاءات والتحديد والتحميل لواجهة المحترف."""

from utils.errors import swallowed as _swallowed
import os
from PySide6.QtCore import QTimer, QItemSelectionModel
from PySide6.QtWidgets import QAbstractItemView, QMessageBox
from _version import (
    __version__ as _APP_VERSION,
    __app_name__ as _APP_NAME,
    __author__ as _APP_AUTHOR,
    __contact_email__ as _APP_EMAIL,
    __copyright_notice__ as _APP_COPYRIGHT,
)
from ui.main_window import MainWindow, _st
from ui.modern import CommandPalette
from ui import pro_theme as T
from ui.pro_icons import icon as _icon
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.status import Status
from ui.pro_common import FILTER_LABELS, _LETTER_RE, _NUM_RE, _TAG_RE, _ThemeState


class ProStatsMixin:
    """التحميل والتحديد والإحصاءات والمرشحات الذكية لواجهة المحترف."""

    def _on_select(self, *args):
        # Any selection change invalidates the deferred inspector callback.
        # Otherwise an old row can be shown after clearing or moving selection.
        timer = getattr(self, "_row_inspect_timer", None)
        if timer is not None:
            timer.stop()
        self._pending_inspect_args = None
        super()._on_select(*args)
        hint = self.lbl_nl_hint.text().strip()
        self.lbl_nl_hint.setVisible(bool(hint))
        rows = getattr(self, "_last_selected_vis_rows", None)
        if rows is None:
            rows = self._selected_vis_rows()
        if not rows:
            self._lbl_key.setVisible(False)
            self._lbl_row_pos.setVisible(False)
            if hasattr(self, "_changed_source_bar"):
                self._changed_source_bar.setVisible(False)
            self._update_rep_chip(None)
            if getattr(self, "tm_panel", None) is not None and not self.tm_panel.in_search_mode():
                self.tm_panel.show_message("اختر سطراً لعرض تطابقات الذاكرة.")
            self._set_editor_enabled(False)
            return
        entry_idx = self.entries_model.entry_idx_at(rows[0])
        valid = entry_idx is not None and 0 <= entry_idx < len(self.entries)
        self._set_editor_enabled(valid)

        total = self.entries_model.rowCount()
        if len(rows) > 1:
            self._lbl_row_pos.setText("{} أسطر محددة".format(len(rows)))
        else:
            self._lbl_row_pos.setText("السطر {:,} من {:,}".format(rows[0] + 1, total))
        self._lbl_row_pos.setVisible(True)

        key = self.entries[entry_idx].get("key", "") if valid else ""
        self._lbl_key.setText(key)
        self._lbl_key.setToolTip(key)
        self._lbl_key.setVisible(bool(key) and self.chk_show_key.isChecked())

        # في الملفات الضخمة (> 2,000 سطر)، نؤجل بناء فهرس التكرارات والفروقات لمدة 55ms
        # حتى يستقر المؤشر أثناء التمرير السريع بالأسهم (60 FPS)
        ri = getattr(self, "_rep_index", None)
        rep_warm = ri is not None and ri.valid_for(self.entries)
        if len(self.entries) <= 2000 or rep_warm:
            self._inspect_selected_row_details(entry_idx if valid else None, len(rows))
        else:
            self._pending_inspect_args = (entry_idx if valid else None, len(rows))
            tmr = getattr(self, "_row_inspect_timer", None)
            if tmr is None:
                tmr = self._row_inspect_timer = QTimer(self)
                tmr.setSingleShot(True)
                tmr.setInterval(55)
                tmr.timeout.connect(self._flush_pending_row_inspect)
            tmr.start()

        if getattr(self, "tm_panel", None) is not None and self.tm_panel.isVisible():
            self._tm_timer.start()

    def _flush_pending_row_inspect(self):
        args = getattr(self, "_pending_inspect_args", None)
        self._pending_inspect_args = None
        if args is not None:
            self._inspect_selected_row_details(*args)

    def _inspect_selected_row_details(self, entry_idx, num_selected_rows: int = 1):
        valid = entry_idx is not None and 0 <= entry_idx < len(self.entries)
        if hasattr(self, "_changed_source_bar"):
            old_val = self.entries[entry_idx].get("old_value", "") if valid else ""
            if old_val:
                from utils import game_update as GU
                tk = T.tok(self._ui_mode)
                cur_val = self.entries[entry_idx].get("value", "") or ""
                diff_html = GU.word_diff_html(
                    old_val, cur_val, ins_color=tk["success"], del_color=tk["danger"]
                )
                self._lbl_changed_diff.setText(
                    f"<span style='color:{tk['warning']}; font-weight:700;'>⚠️ تغيّر الأصل في التحديث:</span> "
                    f"<span dir='ltr'>{diff_html}</span>"
                )
                self._changed_source_bar.setVisible(True)
            else:
                self._changed_source_bar.setVisible(False)
        self._update_rep_chip(entry_idx if valid and num_selected_rows == 1 else None)

    def _pause_translation(self):
        super()._pause_translation()
        paused = bool(getattr(self.engine, "_pause_flag", False))
        self.btn_pause.setText("")
        self._swap_icon(self.btn_pause, "play" if paused else "pause")
        self.btn_pause.setToolTip("متابعة الترجمة" if paused else "إيقاف مؤقت")

    def _swap_icon(self, w, name):
        for i, (ww, _n, key, size) in enumerate(self._themed_icons):
            if ww is w:
                self._themed_icons[i] = (ww, name, key, size)
                w.setIcon(_icon(name, _ThemeState.t(key), size, disabled_color=_ThemeState.t("text3")))
                return

    def _buttons_state(self, translating):
        super()._buttons_state(translating)
        self.btn_save_as.setEnabled(not translating and bool(self.current_file))
        if not translating:
            self.btn_pause.setText("")
            self._swap_icon(self.btn_pause, "pause")
        self.btn_translate.setText("جارٍ الترجمة…" if translating else "ابدأ الترجمة")
        self._fit_toolbar()

    def _load_file(self, path):
        super()._load_file(path)
        self._static_counts_key = None
        if hasattr(self, "_nav_items"):
            self.txt_search.blockSignals(True)
            self.txt_search.clear()
            self.txt_search.blockSignals(False)
            self._current_filter = "all"
            self._sync_nav("all")
        self._sync_table_search_highlight("")
        self._refresh_header()
        self._update_welcome()
        if (len(self.entries or ()) >= 50_000
                and os.environ.get("QT_QPA_PLATFORM") != "offscreen"):
            # ملف كبير: أعداد المرشحات تُحسب في خيط خلفي حتى لا تتجمّد الواجهة
            try:
                self._run_busy("جارٍ حساب الإحصاءات…", self._compute_static_counts, show_after=5)
            except Exception:
                _swallowed()
        self._update_sidebar_stats()

    def _refresh_header(self):
        if not self.current_file:
            self._lbl_title.setObjectName("FileTitleEmpty")
            self._lbl_title.setText("لا يوجد ملف مفتوح")
            for c in (self._chip_format, self.lbl_encoding, self._chip_count):
                c.setVisible(False)
            self._chips_host.setVisible(False)
        else:
            self._lbl_title.setObjectName("FileTitle")
            self._lbl_title.setText(os.path.basename(self.current_file))
            self._lbl_title.setToolTip(self.current_file)
            fmt = ""
            try:
                fmt = (self.current_handler.get_file_info() or {}).get("format", "") if self.current_handler else ""
            except Exception:
                _swallowed()
                fmt = ""
            self._chip_format.setText(fmt or os.path.splitext(self.current_file)[1].lstrip(".").upper())
            self._chip_format.setVisible(True)
            self.lbl_encoding.setVisible(bool(self.lbl_encoding.text()))
            self._chip_count.setText("{:,} سطر".format(len(self.entries)))
            self._chip_count.setVisible(True)
            side = self.SIDEBAR_W_COLLAPSED if self._sidebar_collapsed else self.SIDEBAR_W
            self._chips_host.setVisible((self.width() - side) >= 1020)
        self._lbl_title.style().unpolish(self._lbl_title)
        self._lbl_title.style().polish(self._lbl_title)
        self._fit_toolbar()

    def _populate_table(self, data=None):
        super()._populate_table(data)
        self._static_counts_key = None
        if getattr(self, "_current_filter", "all") != "all" or (
                hasattr(self, "txt_search") and self.txt_search.text().strip()):
            self._apply_smart_filter(self._current_filter, quiet=True)
        self._update_visible_label()

    def _refresh_counter(self, changed=None):
        super()._refresh_counter(changed)
        if hasattr(self, "_stats_timer") and not self._stats_timer.isActive():
            # أثناء الترجمة: تحديث الشريط الجانبي مرة في الثانية يكفي
            self._stats_timer.setInterval(1000 if self.is_translating else 250)
            self._stats_timer.start()

    def _set_progress(self, val):
        self.progress_bar.setValue(int(val))

    def _compute_static_counts(self):
        """أعداد المرشحات المعتمدة على النص الأصلي فقط — تُحسب مرة لكل ملف."""
        key = (id(self.entries), len(self.entries))
        if self._static_counts_key == key:
            return self._static_counts
        c = {"long_50": 0, "long_100": 0, "numbers_only": 0, "tags_value": set()}
        for i, e in enumerate(self.entries):
            v = e.get("value", "") or ""
            n = len(v)
            if n > 50:
                c["long_50"] += 1
            if n > 100:
                c["long_100"] += 1
            if _NUM_RE.match(v) and not _LETTER_RE.search(v):
                c["numbers_only"] += 1
            if _TAG_RE.search(v):
                c["tags_value"].add(i)
        self._static_counts = c
        self._static_counts_key = key
        return c

    def _update_sidebar_stats(self):
        if not hasattr(self, "_nav_items"):
            return
        entries = self.entries
        total = len(entries)
        st_cache = self._compute_static_counts() if total else {"long_50": 0, "long_100": 0,
                                                                 "numbers_only": 0, "tags_value": set()}
        # عدّ مجمَّع ومحفوظ (utils/status_stats) — كان مروراً كاملاً بعد كل تعديل
        stats = self._status_stats_obj()
        if not stats.valid_for(entries):
            stats.rebuild(entries)
        counts = stats.summary(self.is_translating)
        done = counts.pop("done")
        tags = counts.pop("has_tags")
        counts["all"] = total
        counts["long_50"] = st_cache["long_50"]
        counts["long_100"] = st_cache["long_100"]
        counts["numbers_only"] = st_cache["numbers_only"]
        counts["has_tags"] = tags
        for k, it in self._nav_items.items():
            it.set_count(counts.get(k, 0) if total else None)
            it.setEnabled(bool(total))

        frac = (done / total) if total else 0.0
        self._ring.set_value(frac)
        if total:
            self._lbl_prog_value.setText("{:,} من {:,} سطراً منتهٍ".format(done, total))
        else:
            self._lbl_prog_value.setText("افتح ملفاً للبدء")
        self._stat_labels["done"].setText("{:,}".format(done))
        self._stat_labels["left"].setText("{:,}".format(max(0, total - done)))
        self._stat_labels["error"].setText("{:,}".format(counts["error"]))
        self._stat_labels["error"].setStyleSheet(
            "font-size:12pt; color:{};".format(T.tok(self._ui_mode)["danger"]) if counts["error"]
            else "font-size:12pt;")
        if not self.is_translating and total:
            self.progress_bar.setValue(int(frac * 100))
        self._update_visible_label()

    def _update_visible_label(self):
        if not hasattr(self, "_lbl_visible"):
            return
        total = len(self.entries)
        vis = self.entries_model.rowCount()
        if total and (vis != len(self.all_rows) or self._current_filter != "all"):
            self._lbl_visible.setText("{:,} نتيجة".format(vis))
        else:
            self._lbl_visible.setText("")

    def _sync_nav(self, key):
        for k, it in self._nav_items.items():
            it.setChecked(k == key)
        if key == "all":
            self._chip_filter.setVisible(False)
        else:
            self._chip_filter.setText(FILTER_LABELS.get(key, key))
            self._chip_filter.setVisible(True)

    def _on_nav_filter(self, key):
        if not self.entries:
            self._sync_nav("all")
            return
        self._apply_smart_filter(key)

    def _on_filter_changed(self, index):
        key = self.cmb_filter.itemData(index) if hasattr(self, "cmb_filter") else "all"
        self._apply_smart_filter(key or "all")

    def _filter_entry_indices(self, key):
        """يعيد قائمة فهارس الأسطر المطابقة للمرشح، أو None = الكل."""
        E = self.entries
        if key == "all":
            return None
        if key == "translated":
            return [i for i, e in enumerate(E)
                    if _st(e) in (Status.DONE, Status.EDITED, Status.PASTED)
                    and e.get("translated", "").strip()]
        if key == "untranslated":
            return [i for i, e in enumerate(E)
                    if not e.get("translated", "").strip() and _st(e) in (Status.NEW, Status.PENDING)]
        if key == "fuzzy":
            return [i for i, e in enumerate(E) if _st(e) == Status.FUZZY]
        if key == "error":
            return [i for i, e in enumerate(E) if _st(e) == Status.ERROR]
        if key == "skipped":
            return [i for i, e in enumerate(E) if _st(e) == Status.SKIP]
        if key == "pending":
            if not self.is_translating:
                return []
            return [i for i, e in enumerate(E)
                    if _st(e) == Status.PENDING and not e.get("translated", "").strip()]
        if key == "edited":
            return [i for i, e in enumerate(E) if _st(e) == Status.EDITED]
        if key == "pasted":
            return [i for i, e in enumerate(E) if _st(e) == Status.PASTED]
        if key == "tm_only":
            return [i for i, e in enumerate(E) if str(e.get("status", "")).startswith("✅ TM")]
        if key == "glossary_only":
            return [i for i, e in enumerate(E) if str(e.get("status", "")).startswith("✅ GL")]
        if key == "long_50":
            return [i for i, e in enumerate(E) if len(e.get("value", "")) > 50]
        if key == "long_100":
            return [i for i, e in enumerate(E) if len(e.get("value", "")) > 100]
        if key == "has_tags":
            return [i for i, e in enumerate(E)
                    if _TAG_RE.search(e.get("value", "")) or _TAG_RE.search(e.get("translated", ""))]
        if key == "ga_plain":
            from utils import game_arabic as GA
            rows = getattr(self, "_ga_show_rows", None)
            pool = rows if rows is not None else range(len(E))
            return [i for i in pool if i < len(E) and GA.entry_state(E[i]) == GA.PLAIN]
        if key == "source_changed":
            from utils.status import is_source_changed
            return [i for i, e in enumerate(E) if is_source_changed(e)]
        if key == "numbers_only":
            return [i for i, e in enumerate(E)
                    if _NUM_RE.match(e.get("value", "")) and not _LETTER_RE.search(e.get("value", ""))]
        return None

    def _show_source_changed_rows(self):
        """يعرض في الجدول الأسطر التي تغيّر نصها الأصلي في التحديث مع شريحة مرشح قابلة للإلغاء."""
        if hasattr(self, "txt_search") and self.txt_search.text():
            self.txt_search.blockSignals(True)
            self.txt_search.clear()
            self.txt_search.blockSignals(False)
        self._apply_smart_filter("source_changed")
        if self.entries_model.rowCount():
            idx = self.entries_model.index(0, 0)
            self.table.setCurrentIndex(idx)
            self.table.selectionModel().select(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            self.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
            self.table.setFocus()

    def _show_game_arabic_rows(self, rows):
        """من «العربية للعبة» ← «اعرضها»: الجدول يعرض هذه الأسطر فقط (شريحة المرشح تلغيه) ويحدد أولها."""
        self._ga_show_rows = sorted(set(int(i) for i in rows))
        if hasattr(self, "txt_search") and self.txt_search.text():
            self.txt_search.blockSignals(True)
            self.txt_search.clear()
            self.txt_search.blockSignals(False)
        self._apply_smart_filter("ga_plain")
        if self.entries_model.rowCount():
            idx = self.entries_model.index(0, 0)
            self.table.setCurrentIndex(idx)
            self.table.selectionModel().select(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            self.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
            self.table.setFocus()

    def _apply_smart_filter(self, key, quiet=False):
        self._current_filter = key or "all"
        if hasattr(self, "_nav_items"):
            self._sync_nav(self._current_filter)
        idx = self._filter_entry_indices(self._current_filter)
        raw_q = self.txt_search.text().strip() if hasattr(self, "txt_search") else ""
        q = raw_q.lower()
        self._sync_table_search_highlight(raw_q)

        if q:
            visible = self.entries_model.search_rows(q, allowed_entry_indices=idx)
            self.entries_model.set_filter(visible)
            MainWindow._refresh_counter(self)
        elif idx is None:
            self.entries_model.show_all()
            MainWindow._refresh_counter(self)
        else:
            self._populate_table_indices(idx)

        self._update_visible_label()
        if quiet:
            return
        total = len(self.entries)
        if self._current_filter == "all" and not q:
            self._set_status("عرض كل الأسطر")
        else:
            count = self.entries_model.rowCount()
            pct = int(count / total * 100) if total else 0
            self._set_status("المرشح: {} — {:,} سطر ({}% من {:,})".format(
                FILTER_LABELS.get(self._current_filter, self._current_filter), count, pct, total))

    def _search_entries(self):
        self._apply_smart_filter(self._current_filter, quiet=True)

    def _show_palette(self):
        dlg = CommandPalette(self, self._ui_mode)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _show_about(self):
        QMessageBox.about(
            self, "حول البرنامج",
            "<h3 style='margin:0'>{}</h3>"
            "<p style='margin:4px 0 10px 0'>الإصدار {} · واجهة Pro</p>"
            "<p>أداة مجانية لمساعدة تعريب ألعاب الفيديو إلى العربية مع دعم كامل لاتجاه النص، "
            "حماية الرموز والمتغيرات، ذاكرة الترجمة، ومراجعة الترجمة.</p>"
            "<p style='margin:10px 0 2px 0'>{}</p>"
            "<p style='margin:0'>للتواصل والإبلاغ عن المشاكل: "
            "<a href='mailto:{email}'>{email}</a></p>"
            "<p style='color:gray;margin-top:8px'>{} · "
            "الخط: IBM Plex Sans Arabic (رخصة OFL)</p>".format(
                _APP_NAME, _APP_VERSION, _APP_COPYRIGHT, _APP_AUTHOR,
                email=_APP_EMAIL))

    def _show_shortcuts(self):
        rows = "".join(
            "<tr><td style='padding:3px 14px 3px 0'><code>{}</code></td><td>{}</td></tr>".format(seq, desc)
            for seq, desc, _slot in self._SHORTCUTS)
        QMessageBox.information(self, "اختصارات لوحة المفاتيح", "<table>{}</table>".format(rows))

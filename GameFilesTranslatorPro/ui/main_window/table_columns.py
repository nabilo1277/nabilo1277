#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Interactive column resize + proportional scaling + config persistence for main entry tables."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer

from utils.errors import swallowed as _swallowed
from utils.table_layout_helpers import (
    DEFAULT_KEY_W,
    DEFAULT_ORIG_RATIO,
    clamp_key_width,
    compute_column_widths,
    parse_table_layout,
    ratio_from_drag,
)
from utils.table_search_sort_helpers import next_sort_state


class TableColumnHelper(QObject):
    """Synchronizes draggable column dividers, clickable header sorting, and config persistence."""

    _SORT_LABELS = {0: "#", 1: "المفتاح", 2: "النص الأصلي", 3: "الترجمة", 4: "الحالة"}

    def __init__(self, table, main_window, default_key_w: int = DEFAULT_KEY_W):
        super().__init__(table)
        self.table = table
        self._mw = main_window
        self._default_key_w = int(default_key_w)
        self._applying = False
        self._last_vp_w = 0

        cfg = getattr(main_window, "config", None)
        raw = cfg.get("table_layout") if cfg is not None else None
        self._key_w, self._orig_ratio = parse_table_layout(raw, default_key_w=self._default_key_w)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(350)
        self._save_timer.timeout.connect(self.save)

        hh = table.horizontalHeader()
        hh.setSectionsClickable(True)
        hh.setSortIndicatorShown(False)
        hh.sectionResized.connect(self._on_section_resized)
        hh.sectionHandleDoubleClicked.connect(self._on_handle_double_clicked)
        hh.sectionClicked.connect(self._on_section_clicked)
        table.viewport().installEventFilter(self)

    def sync_sort_indicator(self):
        model = getattr(self._mw, "entries_model", None)
        hh = self.table.horizontalHeader()
        if model is None or not hasattr(model, "sort_state"):
            hh.setSortIndicatorShown(False)
            return
        col, desc = model.sort_state()
        if col is None:
            hh.setSortIndicatorShown(False)
        else:
            hh.setSortIndicatorShown(True)
            hh.setSortIndicator(col, Qt.DescendingOrder if desc else Qt.AscendingOrder)

    def _on_section_clicked(self, logical_idx: int):
        model = getattr(self._mw, "entries_model", None)
        if model is None or not hasattr(model, "set_sort"):
            return
        cur_col, cur_desc = model.sort_state()
        new_col, new_desc = next_sort_state(cur_col, cur_desc, logical_idx)
        prev_eidx = (
            self._mw._get_selected_entry_idx()
            if hasattr(self._mw, "_get_selected_entry_idx")
            else None
        )
        model.set_sort(new_col, new_desc)
        self.sync_sort_indicator()

        if prev_eidx is not None and hasattr(model, "find_vis_row_for_entry"):
            vis_row = model.find_vis_row_for_entry(prev_eidx)
            if vis_row >= 0:
                self.table.selectRow(vis_row)
                self.table.scrollTo(model.index(vis_row, 0))

        if hasattr(self._mw, "_set_status"):
            if new_col is None:
                self._mw._set_status("الفرز: الترتيب الأصلي للملف")
            else:
                order_lbl = "تنازلي ▼" if new_desc else "تصاعدي ▲"
                col_lbl = self._SORT_LABELS.get(new_col, str(new_col))
                self._mw._set_status(f"الفرز حسب {col_lbl} ({order_lbl})")

    def eventFilter(self, obj, event):
        # أثناء إغلاق البرنامج قد يصل حدث Resize لمساعد قيد التدمير (قاموس اللفّة
        # مُفرَّغ) أو لجدول حُذف كائنه الأصلي — نتجاهل بأمان بدل إسقاط استثناء
        # داخل حلقة أحداث Qt (كان يُسجَّل كانهيار عند الخروج).
        table = getattr(self, "table", None)
        if table is None:
            return super().eventFilter(obj, event)
        try:
            if obj is table.viewport() and event.type() == QEvent.Resize:
                vp_w = table.viewport().width()
                if vp_w != self._last_vp_w and vp_w >= 280:
                    self._last_vp_w = vp_w
                    self.apply()
        except RuntimeError:
            # الكائن الأصلي للجدول حُذف (Internal C++ object already deleted)
            return super().eventFilter(obj, event)
        return super().eventFilter(obj, event)

    def apply(self):
        """Apply stored key width and Original/Translation split ratio to current viewport width."""
        vp_w = self.table.viewport().width()
        if vp_w < 280:
            return
        self._last_vp_w = vp_w
        key_visible = not self.table.isColumnHidden(1)
        kw, ow, _tw = compute_column_widths(
            vp_w,
            self.table.columnWidth(0),
            self.table.columnWidth(4),
            key_visible,
            self._key_w,
            self._orig_ratio,
        )
        self._applying = True
        try:
            if key_visible and self.table.columnWidth(1) != kw:
                self.table.setColumnWidth(1, kw)
            if self.table.columnWidth(2) != ow:
                self.table.setColumnWidth(2, ow)
        finally:
            self._applying = False

    def _flex_width(self, key_w_override: int | None = None) -> int:
        vp_w = self.table.viewport().width()
        col0 = self.table.columnWidth(0)
        col4 = self.table.columnWidth(4)
        if self.table.isColumnHidden(1):
            col1 = 0
        elif key_w_override is not None:
            col1 = int(key_w_override)
        else:
            col1 = self.table.columnWidth(1)
        return max(0, vp_w - col0 - col1 - col4)

    def _on_section_resized(self, logical_idx: int, _old_size: int, new_size: int):
        if self._applying:
            return
        if logical_idx == 0:
            self.apply()
            return
        if logical_idx == 1:
            if not self.table.isColumnHidden(1):
                self._key_w = clamp_key_width(new_size, self._default_key_w)
                flex = self._flex_width(key_w_override=new_size)
                if flex > 0:
                    orig_w = self.table.columnWidth(2)
                    self._orig_ratio = ratio_from_drag(orig_w, max(0, flex - orig_w))
                self._save_timer.start()
            return
        if logical_idx == 2:
            flex = self._flex_width()
            if flex > 0:
                self._orig_ratio = ratio_from_drag(new_size, max(0, flex - new_size))
                self._save_timer.start()

    def _on_handle_double_clicked(self, logical_idx: int):
        if logical_idx == 1:
            self._key_w = self._default_key_w
            self.apply()
            self._save_timer.start()
        elif logical_idx == 2:
            self._orig_ratio = DEFAULT_ORIG_RATIO
            self.apply()
            self._save_timer.start()

    def save(self):
        cfg = getattr(self._mw, "config", None)
        if cfg is None:
            return
        payload = {
            "key_width": int(self._key_w),
            "orig_ratio": round(float(self._orig_ratio), 4),
        }
        if cfg.get("table_layout") == payload:
            return
        cfg.set("table_layout", payload)
        try:
            cfg.save()
        except Exception:
            _swallowed()

    def flush(self):
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.save()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Distraction-free single-entry editing shared by Classic and Pro windows."""

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy


class FocusModeController:
    """Hide workspace panels temporarily and restore their exact UI state on exit."""

    def __init__(self, window):
        self.window = window
        self._saved = None
        window._focus_mode_active = False
        window._focus_bar = None

    def toggle(self):
        return self.set_active(not self.window._focus_mode_active)

    def _sync_action(self, on):
        action = getattr(self.window, "act_focus_mode", None)
        if action is not None:
            action.blockSignals(True)
            action.setChecked(bool(on))
            action.blockSignals(False)

    def set_active(self, on):
        mw = self.window
        on = bool(on)
        if on == mw._focus_mode_active:
            self._sync_action(on)
            return True
        if not on:
            self._restore()
            return True
        if not mw.entries:
            self._sync_action(False)
            mw._set_status("افتح ملفاً أولاً لاستخدام وضع التركيز")
            return False
        if not mw._selected_vis_rows():
            mw.table.selectRow(0)
            mw._on_select()
        if not mw._selected_vis_rows():
            self._sync_action(False)
            mw._set_status("لا يوجد سطر ظاهر ضمن البحث أو التصفية الحالية")
            return False
        self._save_and_hide()
        self._show_focus_bar()
        mw._focus_mode_active = True
        self._sync_action(True)
        self.update_row()
        mw.txt_translated.setFocus()
        mw._set_status("وضع التركيز — F11 أو «إظهار اللوحات» للعودة")
        return True

    def _widgets_to_hide(self):
        mw = self.window
        pro = hasattr(mw, "_table_card")
        names = ["folder_panel", "bundle_panel"]
        if pro:
            names += ["_table_card", "table", "_sidebar", "_topbar", "tm_panel"]
        else:
            names += ["table", "_toolbar", "progress_bar", "lbl_counter"]
        widgets = []
        for name in names:
            widget = getattr(mw, name, None)
            if widget is not None:
                widgets.append(widget)
        if not pro and getattr(mw, "txt_search", None) is not None:
            widgets.append(mw.txt_search.parentWidget())
        unique = []
        seen = set()
        for widget in widgets:
            if widget is not None and id(widget) not in seen:
                unique.append(widget)
                seen.add(id(widget))
        return unique

    def _save_and_hide(self):
        mw = self.window
        editor = mw._editor_panel
        widgets = self._widgets_to_hide()
        self._saved = {
            "widgets": [(widget, not widget.isHidden()) for widget in widgets],
            "splitter_sizes": mw._main_splitter.sizes(),
            "editor_min": editor.minimumWidth(),
            "editor_max": editor.maximumWidth(),
            "editor_h_policy": editor.sizePolicy().horizontalPolicy(),
            "editor_v_policy": editor.sizePolicy().verticalPolicy(),
            "fonts": [],
            "group_title": editor.title() if hasattr(editor, "title") else None,
            "edit_split_sizes": None,
            "edit_handle_width": None,
        }
        for text_edit in (mw.txt_original, mw.txt_translated):
            font = QFont(text_edit.font())
            enlarged = QFont(font)
            size = font.pointSizeF() + 2.0 if font.pointSizeF() > 0 else 13.0
            enlarged.setPointSizeF(size)
            # Both themes also set editor font sizes in QSS; a temporary final
            # rule is therefore needed as well as QWidget.setFont().
            marker = "\n/* GTP Focus Mode */\nQTextEdit {{ font-size:{:.2f}pt; }}\n".format(size)
            self._saved["fonts"].append((text_edit, font, marker))
            text_edit.setStyleSheet(text_edit.styleSheet() + marker)
            text_edit.setFont(enlarged)

        for widget, _visible in self._saved["widgets"]:
            widget.hide()

        editor.setMinimumWidth(0)
        editor.setMaximumWidth(16777215)
        editor.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if self._saved["group_title"] is not None:
            editor.setTitle("وضع التركيز — السطر الحالي")

        splitter = mw._main_splitter
        index = splitter.indexOf(editor)
        if index >= 0:
            sizes = [0] * splitter.count()
            sizes[index] = max(1, sum(self._saved["splitter_sizes"]))
            splitter.setSizes(sizes)

        edit_split = getattr(mw, "_edit_split", None)
        if edit_split is not None:
            self._saved["edit_split_sizes"] = edit_split.sizes()
            self._saved["edit_handle_width"] = edit_split.handleWidth()
            edit_split.setHandleWidth(0)
            edit_split.setSizes([max(1, sum(self._saved["edit_split_sizes"])), 0])

    def _restore(self):
        mw = self.window
        saved = self._saved
        if saved is None:
            mw._focus_mode_active = False
            self._sync_action(False)
            return
        editor = mw._editor_panel
        for text_edit, font, marker in saved["fonts"]:
            if marker in text_edit.styleSheet():
                text_edit.setStyleSheet(text_edit.styleSheet().replace(marker, "", 1))
            text_edit.setFont(font)
        editor.setMinimumWidth(saved["editor_min"])
        editor.setMaximumWidth(saved["editor_max"])
        editor.setSizePolicy(saved["editor_h_policy"], saved["editor_v_policy"])
        if saved["group_title"] is not None:
            editor.setTitle(saved["group_title"])

        for widget, visible in saved["widgets"]:
            widget.setVisible(visible)
        folder_panel = getattr(mw, "folder_panel", None)
        if getattr(mw, "folder_project", None) is None and folder_panel is not None:
            folder_panel.hide()
        mw._main_splitter.setSizes(saved["splitter_sizes"])
        edit_split = getattr(mw, "_edit_split", None)
        if edit_split is not None and saved["edit_split_sizes"] is not None:
            edit_split.setHandleWidth(saved["edit_handle_width"])
            edit_split.setSizes(saved["edit_split_sizes"])
        if mw._focus_bar is not None:
            mw._focus_bar.hide()
        mw._focus_mode_active = False
        self._saved = None
        self._sync_action(False)
        mw._set_status("تم إظهار اللوحات")

    def _show_focus_bar(self):
        mw = self.window
        if mw._focus_bar is None:
            bar = QFrame(mw._editor_panel)
            bar.setObjectName("FocusModeBar")
            layout = QHBoxLayout(bar)
            layout.setContentsMargins(4, 2, 4, 6)
            layout.setSpacing(7)
            title = QLabel("وضع التركيز")
            title.setStyleSheet("font-weight:700;")
            layout.addWidget(title)
            mw._lbl_focus_row = QLabel("")
            layout.addWidget(mw._lbl_focus_row)
            layout.addStretch(1)

            mw.btn_focus_prev = QPushButton("↑ السابق")
            mw.btn_focus_next = QPushButton("التالي ↓")
            mw.btn_focus_apply = QPushButton("تطبيق")
            mw.btn_focus_save = QPushButton("حفظ الملف")
            mw.btn_focus_exit = QPushButton("إظهار اللوحات")
            mw.btn_focus_prev.setToolTip("السطر السابق — Ctrl+↑")
            mw.btn_focus_next.setToolTip("السطر التالي — Ctrl+↓")
            mw.btn_focus_apply.setToolTip("اعتماد الترجمة والانتقال للتالي — Ctrl+Enter")
            mw.btn_focus_save.setToolTip("حفظ الملف المترجم — Ctrl+S")
            mw.btn_focus_exit.setToolTip("إظهار كل اللوحات — F11")
            for button in (mw.btn_focus_prev, mw.btn_focus_next, mw.btn_focus_apply,
                           mw.btn_focus_save, mw.btn_focus_exit):
                button.setMinimumHeight(32)
                layout.addWidget(button)
            mw.btn_focus_prev.clicked.connect(lambda: self.move(-1))
            mw.btn_focus_next.clicked.connect(lambda: self.move(1))
            mw.btn_focus_apply.clicked.connect(mw._apply_edit)
            mw.btn_focus_save.clicked.connect(mw._save_file)
            mw.btn_focus_exit.clicked.connect(lambda: self.set_active(False))
            mw._editor_panel.layout().insertWidget(0, bar)
            mw._focus_bar = bar
            mw.table.selectionModel().selectionChanged.connect(self.update_row)
            mw.entries_model.modelReset.connect(self.update_row)
        mw._focus_bar.show()

    def move(self, delta):
        self.window._move_selection(delta)
        self.update_row()

    def update_row(self, *args):
        mw = self.window
        if not mw._focus_mode_active or not hasattr(mw, "_lbl_focus_row"):
            return
        rows = mw._selected_vis_rows()
        row = rows[0] if rows else -1
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None:
            mw._lbl_focus_row.setText("لا يوجد سطر محدد")
        else:
            mw._lbl_focus_row.setText("السطر {:,} من {:,}".format(entry_idx + 1, len(mw.entries)))
        if hasattr(mw, "btn_focus_prev"):
            mw.btn_focus_prev.setEnabled(row > 0)
            mw.btn_focus_next.setEnabled(row >= 0 and row + 1 < mw.entries_model.rowCount())

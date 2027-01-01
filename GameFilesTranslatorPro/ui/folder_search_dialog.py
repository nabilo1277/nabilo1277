#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui/folder_search_dialog.py
==========================
نافذة «البحث والاستبدال وتوحيد المصطلحات عبر ملفات المجلد»
(Multi-File Folder Search, Replace & Cross-File Consistency Checker).

تضم تبويبين متكاملين لمشاريع المجلدات:
  1. 🔎 بحث واستبدال في المجلد (`Ctrl+Shift+F`):
     • البحث في كل ملفات المجلد دفعةً واحدة (في النص الأصلي أو الترجمة أو المفتاح).
     • النقر المزدوج على أي نتيجة يفتح ملفها وينتقل مباشرةً إلى سطرها في الجدول الرئيسي.
     • استبدال نص في الترجمات عبر جميع ملفات المجلد دفعةً واحدة مع حفظ تلقائي في مخزن التقدم.
  2. ⚖ توحيد المصطلحات وتقرير المشروع:
     • يكتشف الجمل الإنجليزية المتطابقة التي تُرجمت بأكثر من ترجمة عربية بين ملف وآخر داخل المجلد.
     • يتيح توحيد الترجمة المختارة عبر كل ملفات المجلد بنقرة واحدة.
     • يتيح تصدير تقرير حالة المجلد الكامل بصيغة Markdown أو CSV أو JSON.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QLineEdit, QCheckBox, QTabWidget, QWidget, QComboBox, QFileDialog, QMessageBox,
)
from ui.async_task import run_in_background

from ui import pro_theme, pro_icons
from utils.folder_project import (
    FolderProject, FolderSearchMatch, CrossFileInconsistency,
)


class FolderSearchDialog(QDialog):
    """نافذة البحث والاستبدال وفحص الاتساق عبر جميع ملفات المجلد."""

    jumpToFileLine = Signal(str, int)   # (file_path, entry_index)
    projectModified = Signal()          # أُجري استبدال أو توحيد عبر ملفات المجلد

    def __init__(
        self,
        parent,
        project: FolderProject,
        *,
        active_file: str = "",
        active_entries: Optional[List[Dict[str, Any]]] = None,
        progress_store: Any = None,
        custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
        initial_tab: int = 0,
        initial_query: str = "",
    ):
        super().__init__(parent)
        self.project = project
        self.active_file = active_file or ""
        self.active_entries = active_entries
        self.progress_store = progress_store
        self.custom_loader = custom_loader
        self._mode = getattr(parent, "_ui_mode", "dark") if parent is not None else "dark"

        self._matches: List[FolderSearchMatch] = []
        self._inconsistencies: List[CrossFileInconsistency] = []
        self._selected_inc_row: int = -1

        self.setWindowTitle(f"مشروع المجلد: {project.name} — بحث شامل وتوحيد المصطلحات")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1040, 680)
        self.setMinimumSize(780, 520)

        self._apply_style()
        self._build_ui()

        if initial_query:
            self.txt_find.setText(initial_query)
            self.run_search()
        if initial_tab == 1:
            self.tabs.setCurrentIndex(1)
            self.run_consistency_check()

    def _apply_style(self):
        t = pro_theme.tok(self._mode)
        ui_fam = pro_theme.load_app_fonts()
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {t['bg1']};
                color: {t['text']};
                font-family: '{ui_fam}';
            }}
            QTabWidget::pane {{
                border: 1px solid {t['border']};
                border-radius: 8px;
                background-color: {t['bg2']};
            }}
            QTabBar::tab {{
                background-color: {t['bg1']};
                color: {t['text2']};
                border: 1px solid {t['border']};
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 8px 16px;
                font-weight: 700;
                font-size: 12px;
                margin-left: 4px;
            }}
            QTabBar::tab:selected {{
                background-color: {t['bg2']};
                color: {t['accent']};
                border-color: {t['accent']};
            }}
            QTableWidget {{
                background-color: {t['bg1']};
                alternate-background-color: {t['row_alt']};
                color: {t['text']};
                border: 1px solid {t['border']};
                border-radius: 6px;
                gridline-color: {t['border']};
                selection-background-color: {t['sel']};
                selection-color: {t['sel_text']};
                font-size: 12px;
            }}
            QHeaderView::section {{
                background-color: {t['bg2']};
                color: {t['text2']};
                border: none;
                border-bottom: 1px solid {t['border']};
                border-left: 1px solid {t['border']};
                padding: 6px 8px;
                font-weight: 700;
                font-size: 11.5px;
            }}
            QLineEdit, QComboBox {{
                background-color: {t['bg3']};
                color: {t['text']};
                border: 1px solid {t['border2']};
                border-radius: 6px;
                padding: 5px 8px;
                font-size: 12.5px;
            }}
            QLineEdit:focus, QComboBox:focus {{
                border-color: {t['accent']};
            }}
            QPushButton {{
                background-color: {t['bg3']};
                color: {t['text']};
                border: 1px solid {t['border2']};
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {t['bg4']};
                border-color: {t['accent']};
            }}
            QPushButton[variant="primary"] {{
                background-color: {t['accent']};
                color: {t['on_accent']};
                border-color: {t['accent']};
            }}
            QPushButton[variant="primary"]:hover {{
                background-color: {t['accent_h']};
            }}
            QPushButton[variant="success"] {{
                background-color: {t['success_soft']};
                color: {t['success']};
                border-color: {t['success']};
            }}
            QCheckBox {{
                color: {t['text2']};
                font-size: 12px;
                spacing: 6px;
            }}
        """)

    def _build_ui(self):
        t = pro_theme.tok(self._mode)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_search_tab(), pro_icons.icon("search", t["accent"], 15), "بحث واستبدال في كل ملفات المجلد")
        self.tabs.addTab(self._build_consistency_tab(), pro_icons.icon("layers", t["teal"], 15), "توحيد المصطلحات وتقرير المشروع")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.lbl_status = QLabel(f"المجلد: \u2066{self.project.root_dir}\u2069 ({len(self.project.files):,} ملف)\u200f")
        self.lbl_status.setStyleSheet(f"color: {t['text2']}; font-size: 11.5px;")
        footer.addWidget(self.lbl_status, 1)

        btn_export = QPushButton("تصدير تقرير المجلد…\u200f")
        btn_export.setIcon(pro_icons.icon("download", t["text2"], 14))
        btn_export.clicked.connect(self._export_project_report)
        footer.addWidget(btn_export)

        btn_close = QPushButton("إغلاق")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    # ══════════════════════════════════════════════════════════════
    #  التبويب 1: البحث والاستبدال عبر المجلد
    # ══════════════════════════════════════════════════════════════
    def _build_search_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        r1.addWidget(QLabel("ابحث عن:"))
        self.txt_find = QLineEdit()
        self.txt_find.setPlaceholderText("اكتب كلمة أو جملة للبحث عنها في جميع ملفات المجلد…\u200f")
        self.txt_find.returnPressed.connect(self.run_search)
        r1.addWidget(self.txt_find, 1)

        self.btn_search = QPushButton("بحث في المجلد")
        self.btn_search.setProperty("variant", "primary")
        self.btn_search.clicked.connect(self.run_search)
        r1.addWidget(self.btn_search)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        r2.addWidget(QLabel("استبدل في الترجمة بـ:"))
        self.txt_replace = QLineEdit()
        self.txt_replace.setPlaceholderText("النص البديل في حقل الترجمة العربية…\u200f")
        r2.addWidget(self.txt_replace, 1)

        self.btn_replace_all = QPushButton("استبدال الكل في ملفات المجلد")
        self.btn_replace_all.setToolTip("يُحفظ تقدم كل ملف على حدة؛ لا يتوفر تراجع جماعي. احتفظ بنسخة احتياطية.")
        self.btn_replace_all.clicked.connect(self._on_replace_all_clicked)
        r2.addWidget(self.btn_replace_all)
        lay.addLayout(r2)

        opts = QHBoxLayout()
        opts.setSpacing(14)
        self.chk_in_source = QCheckBox("في النص الأصلي")
        self.chk_in_source.setChecked(True)
        self.chk_in_translated = QCheckBox("في الترجمة")
        self.chk_in_translated.setChecked(True)
        self.chk_in_key = QCheckBox("في المفتاح")
        self.chk_case = QCheckBox("مطابقة حالة الأحرف")
        self.chk_word = QCheckBox("كلمة كاملة")
        self.chk_regex = QCheckBox("تعبير نمطي (\u2066Regex\u2069)\u200f")
        for c in (self.chk_in_source, self.chk_in_translated, self.chk_in_key,
                  self.chk_case, self.chk_word, self.chk_regex):
            opts.addWidget(c)
        opts.addStretch(1)

        self.btn_jump_match = QPushButton("افتح الملف وانتقل للسطر")
        self.btn_jump_match.clicked.connect(self._jump_to_selected_match)
        opts.addWidget(self.btn_jump_match)
        lay.addLayout(opts)

        self.tbl_matches = QTableWidget(0, 5)
        self.tbl_matches.setAlternatingRowColors(True)
        self.tbl_matches.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_matches.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_matches.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_matches.verticalHeader().setVisible(False)
        self.tbl_matches.setHorizontalHeaderLabels([
            "الملف", "#", "المفتاح", "النص الأصلي", "الترجمة العربية"
        ])
        hh = self.tbl_matches.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.tbl_matches.setColumnWidth(0, 180)
        self.tbl_matches.setColumnWidth(2, 130)
        self.tbl_matches.cellDoubleClicked.connect(lambda r, _c: self._jump_to_match_row(r))
        lay.addWidget(self.tbl_matches, 1)

        return w

    # ══════════════════════════════════════════════════════════════
    #  التبويب 2: فحص توحيد المصطلحات عبر ملفات المجلد
    # ══════════════════════════════════════════════════════════════
    def _build_consistency_tab(self) -> QWidget:
        t = pro_theme.tok(self._mode)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_cons_info = QLabel(
            "يكتشف هذا الفحص الجمل الإنجليزية المتطابقة التي تُرجمت بأكثر من ترجمة عربية عبر ملفات المجلد لتوحيدها."
        )
        self.lbl_cons_info.setStyleSheet(f"color: {t['text2']}; font-size: 12px;")
        top.addWidget(self.lbl_cons_info, 1)

        self.btn_scan_consistency = QPushButton("افحص التوحيد الآن")
        self.btn_scan_consistency.setProperty("variant", "primary")
        self.btn_scan_consistency.clicked.connect(self.run_consistency_check)
        top.addWidget(self.btn_scan_consistency)
        lay.addLayout(top)

        self.tbl_inconsistencies = QTableWidget(0, 4)
        self.tbl_inconsistencies.setAlternatingRowColors(True)
        self.tbl_inconsistencies.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_inconsistencies.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_inconsistencies.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_inconsistencies.verticalHeader().setVisible(False)
        self.tbl_inconsistencies.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.tbl_inconsistencies.setHorizontalHeaderLabels([
            "النص الأصلي المشترك", "عدد الترجمات المختلفة", "إجمالي المواضع", "الترجمات الموجودة في الملفات"
        ])
        hh = self.tbl_inconsistencies.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tbl_inconsistencies.itemSelectionChanged.connect(self._on_inconsistency_selected)
        lay.addWidget(self.tbl_inconsistencies, 1)

        unify_row = QHBoxLayout()
        unify_row.setSpacing(8)
        unify_row.addWidget(QLabel("الترجمة الموحّدة المعتمدة:"))

        self.cmb_unify_choice = QComboBox()
        self.cmb_unify_choice.setEditable(True)
        unify_row.addWidget(self.cmb_unify_choice, 1)

        self.btn_unify = QPushButton("✓ وحّد الترجمة في كل ملفات المجلد")
        self.btn_unify.setToolTip("الأسطر المتخطاة لا تتغير؛ يُحفظ كل ملف على حدة ولا يتوفر تراجع جماعي.")
        self.btn_unify.setProperty("variant", "success")
        self.btn_unify.setEnabled(False)
        self.btn_unify.clicked.connect(self._on_unify_clicked)
        unify_row.addWidget(self.btn_unify)
        lay.addLayout(unify_row)

        return w

    # ══════════════════════════════════════════════════════════════
    #  تنفيذ البحث والاستبدال
    # ══════════════════════════════════════════════════════════════
    def run_search(self):
        q = self.txt_find.text()
        if not q:
            self._matches = []
            self.tbl_matches.setRowCount(0)
            self.lbl_status.setText("اكتب عبارة للبحث عنها في ملفات المجلد.")
            return

        in_src = self.chk_in_source.isChecked()
        in_tr = self.chk_in_translated.isChecked()
        in_k = self.chk_in_key.isChecked()
        case_s = self.chk_case.isChecked()
        word_w = self.chk_word.isChecked()
        use_rx = self.chk_regex.isChecked()

        self._matches = run_in_background(
            self,
            "جارٍ البحث عبر ملفات المجلد…",
            lambda: self.project.search_across_project(
                q,
                in_source=in_src,
                in_translated=in_tr,
                in_key=in_k,
                case_sensitive=case_s,
                whole_word=word_w,
                use_regex=use_rx,
                active_file=self.active_file,
                active_entries=self.active_entries,
                progress_store=self.progress_store,
                custom_loader=self.custom_loader,
            ),
        )

        self.tbl_matches.setUpdatesEnabled(False)
        try:
            self.tbl_matches.setRowCount(len(self._matches))
            for r, m in enumerate(self._matches):
                c0 = QTableWidgetItem("\u200e" + (m.rel_path or ""))
                c0.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                c1 = QTableWidgetItem(str(m.entry_index + 1))
                c1.setTextAlignment(Qt.AlignCenter)
                c2 = QTableWidgetItem("\u200e" + (m.key or "—"))
                c2.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                c3 = QTableWidgetItem("\u200e" + (m.source or "").replace("\n", " ↵ "))
                c3.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                c4 = QTableWidgetItem((m.translated or "—").replace("\n", " ↵ "))
                for col_i, item in enumerate((c0, c1, c2, c3, c4)):
                    self.tbl_matches.setItem(r, col_i, item)
        finally:
            self.tbl_matches.setUpdatesEnabled(True)

        if self._matches:
            first = self.tbl_matches.item(0, 0)
            if first is not None:
                self.tbl_matches.setCurrentItem(first)
            self.tbl_matches.selectRow(0)

        files_hit = len({m.file_path for m in self._matches})
        self.lbl_status.setText(
            f"عُثر على {len(self._matches):,} نتيجة في {files_hit:,} ملف."
        )

    def _jump_to_selected_match(self):
        row = self.tbl_matches.currentRow()
        if row < 0 and self.tbl_matches.selectionModel():
            sel = self.tbl_matches.selectionModel().selectedRows()
            if sel:
                row = sel[0].row()
        self._jump_to_match_row(row)

    def _jump_to_match_row(self, row: int):
        if 0 <= row < len(self._matches):
            m = self._matches[row]
            self.jumpToFileLine.emit(m.file_path, m.entry_index)

    def _on_replace_all_clicked(self):
        find_txt = self.txt_find.text()
        rep_txt = self.txt_replace.text()
        if not find_txt:
            return
        if QMessageBox.question(
                self, "تأكيد الاستبدال الجماعي",
                "سيُحفظ التعديل في تقدم كل ملف على حدة، ولا يتوفر تراجع جماعي.\n"
                "لن تُعدّل السطور المتخطاة. يُنصح بنسخة احتياطية قبل المتابعة.\n\nمتابعة؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        case_s = self.chk_case.isChecked()
        word_w = self.chk_word.isChecked()
        use_rx = self.chk_regex.isChecked()
        res = run_in_background(
            self,
            "جارٍ الاستبدال الشامل عبر ملفات المجلد…",
            lambda: self.project.replace_across_project(
                find_txt,
                rep_txt,
                case_sensitive=case_s,
                whole_word=word_w,
                use_regex=use_rx,
                active_file=self.active_file,
                active_entries=self.active_entries,
                progress_store=self.progress_store,
                custom_loader=self.custom_loader,
            ),
        )
        self._last_mutation_result = res
        if res.get("files_changed"):
            self.projectModified.emit()
        self.run_search()
        self._show_mutation_result(res, "الاستبدال")

    # ══════════════════════════════════════════════════════════════
    #  تنفيذ فحص التوحيد عبر الملفات
    # ══════════════════════════════════════════════════════════════
    def _on_tab_changed(self, idx: int):
        if idx == 1 and not self._inconsistencies:
            self.run_consistency_check()

    def run_consistency_check(self):
        self._inconsistencies = run_in_background(
            self,
            "جارٍ فحص توحيد المصطلحات عبر ملفات المجلد…",
            lambda: self.project.find_cross_file_inconsistencies(
                active_file=self.active_file,
                active_entries=self.active_entries,
                progress_store=self.progress_store,
                custom_loader=self.custom_loader,
            ),
        )
        t = pro_theme.tok(self._mode)
        self.tbl_inconsistencies.setUpdatesEnabled(False)
        try:
            self.tbl_inconsistencies.setRowCount(len(self._inconsistencies))
            for r, inc in enumerate(self._inconsistencies):
                c0 = QTableWidgetItem(inc.source.replace("\n", " ↵ "))
                c1 = QTableWidgetItem(f"{inc.variant_count} ترجمات")
                c1.setForeground(QBrush(QColor(t["warning"])))
                c1.setTextAlignment(Qt.AlignCenter)
                c2 = QTableWidgetItem(f"{inc.total_occurrences:,}")
                c2.setTextAlignment(Qt.AlignCenter)

                summary_parts = []
                for tr, locs in inc.variants.items():
                    files_str = "، ".join(sorted({rel for _, _, rel in locs})[:2])
                    summary_parts.append(f"«{tr}» ({len(locs)}× في {files_str})")
                c3 = QTableWidgetItem("  |  ".join(summary_parts))

                for col_i, item in enumerate((c0, c1, c2, c3)):
                    self.tbl_inconsistencies.setItem(r, col_i, item)
        finally:
            self.tbl_inconsistencies.setUpdatesEnabled(True)

        if self._inconsistencies:
            first = self.tbl_inconsistencies.item(0, 0)
            if first is not None:
                self.tbl_inconsistencies.setCurrentItem(first)
            self.tbl_inconsistencies.selectRow(0)
            self._on_inconsistency_selected(0)
            self.lbl_status.setText(
                f"⚠️ عُثر على {len(self._inconsistencies):,} جملة مترجمة بأكثر من صيغة عبر ملفات المجلد."
            )
        else:
            self.cmb_unify_choice.clear()
            self.btn_unify.setEnabled(False)
            self.lbl_status.setText("✓ كل الجمل المتكررة عبر ملفات المجلد موحّدة تماماً!")

    def _on_inconsistency_selected(self, fallback_row: int = -1):
        row = self.tbl_inconsistencies.currentRow()
        if row < 0:
            sel = self.tbl_inconsistencies.selectionModel().selectedRows() if self.tbl_inconsistencies.selectionModel() else []
            if sel:
                row = sel[0].row()
            elif fallback_row >= 0:
                row = fallback_row
            elif self._inconsistencies:
                row = 0
        self._selected_inc_row = row
        self.cmb_unify_choice.clear()
        if not (0 <= row < len(self._inconsistencies)):
            self.btn_unify.setEnabled(False)
            return
        inc = self._inconsistencies[row]
        # رتّب الخيارات بالأكثر شيوعاً أولاً
        sorted_vars = sorted(inc.variants.items(), key=lambda kv: len(kv[1]), reverse=True)
        for tr, _locs in sorted_vars:
            self.cmb_unify_choice.addItem(tr)
        self.btn_unify.setEnabled(True)

    def _on_unify_clicked(self):
        row = self.tbl_inconsistencies.currentRow()
        if row < 0 and self.tbl_inconsistencies.selectionModel():
            sel = self.tbl_inconsistencies.selectionModel().selectedRows()
            if sel:
                row = sel[0].row()
        if row < 0:
            row = self._selected_inc_row
        if not (0 <= row < len(self._inconsistencies)):
            return
        inc = self._inconsistencies[row]
        chosen = (self.cmb_unify_choice.currentText() or "").strip()
        if not chosen:
            return
        if QMessageBox.question(
                self, "تأكيد توحيد الترجمات",
                "سيُحفظ التعديل في تقدم كل ملف على حدة، ولا يتوفر تراجع جماعي.\n"
                "لن تُعدّل السطور المتخطاة. يُنصح بنسخة احتياطية قبل المتابعة.\n\nمتابعة؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        res = run_in_background(
            self,
            "جارٍ توحيد الترجمة عبر ملفات المجلد…",
            lambda: self.project.unify_translation_across_project(
                inc.source,
                chosen,
                active_file=self.active_file,
                active_entries=self.active_entries,
                progress_store=self.progress_store,
                custom_loader=self.custom_loader,
            ),
        )
        self._last_mutation_result = res
        if res.get("files_changed"):
            self.projectModified.emit()
        self.run_consistency_check()
        self._show_mutation_result(res, "التوحيد")

    def _show_mutation_result(self, result, label):
        failed = result.get("failed_files", [])
        summary = "{}: حُفظ {:,} سطر في {:,} ملف".format(
            label, result.get("entries_changed", 0), result.get("files_changed", 0))
        if failed:
            self.lbl_status.setText("⚠️ {} — تعذّر {} ملف".format(summary, len(failed)))
            details = "\n".join("• {}: {}".format(
                os.path.basename(f.get("path", "")) or "العملية", f.get("error", "خطأ"))
                for f in failed[:20])
            more = "\n… و{} ملفات أخرى".format(len(failed) - 20) if len(failed) > 20 else ""
            QMessageBox.warning(self, "لم يكتمل " + label,
                summary + "\n\nتعذّر تأكيد القراءة أو الحفظ للملفات التالية؛ راجعها:\n" + details + more)
        else:
            self.lbl_status.setText("✓ " + summary + " — لا يتوفر تراجع جماعي")

    def _export_project_report(self):
        default_name = os.path.join(self.project.root_dir, f"{self.project.name}_project_report.md")
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "تصدير تقرير مشروع المجلد",
            default_name,
            "تقرير Markdown (*.md);;جدول CSV (*.csv);;بيانات JSON (*.json)",
        )
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        if ext == ".csv" or "CSV" in selected_filter:
            content = self.project.to_csv()
        elif ext == ".json" or "JSON" in selected_filter:
            content = self.project.to_json()
        else:
            content = self.project.to_markdown()
        try:
            with open(path, "w", encoding="utf-8-sig" if ext == ".csv" else "utf-8") as fh:
                fh.write(content)
            self.lbl_status.setText(f"✓ صُدّر تقرير المشروع إلى: {os.path.basename(path)}")
        except OSError as exc:
            from utils import errors
            errors.save_failed("تقرير مشروع المجلد", path, exc, self)

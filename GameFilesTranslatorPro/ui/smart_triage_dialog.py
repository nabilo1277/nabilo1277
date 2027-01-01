#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الفرز والتخطي الذكي قبل الترجمة — تحليل ذكي للملف لاكتشاف الأسطر غير القابلة للترجمة
وتخطيها (⏭️) بأمان وبخطوة تراجع واحدة قبل بدء الترجمة.

المنطق والتحليل في utils/smart_triage.py (بلا Qt) — هذا الملف واجهة فقط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from dataclasses import dataclass
import os
from typing import List, Optional, Set

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QProgressDialog, QPushButton, QSizePolicy, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from utils import smart_triage as ST
from ui.glossary_widgets import StatCard, theme_mode_for, theme_token

TITLE = "الفرز والتخطي الذكي قبل الترجمة"
_MAX_PREVIEW = 500
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter


@dataclass
class _CustomRuleItem:
    rule_id: str
    label: str
    pattern: str
    target: str
    mode: str
    indices: List[int]
    checked: bool = True


class _TriageRatioBar(QWidget):
    """شريط أفقي مقسوم لتوضيح نسبة المكتمل / المتخطّى / المرشّح للتخطي / المتبقي."""

    def __init__(self, track_color: str, parent=None):
        super().__init__(parent)
        self._track = track_color
        self._segments: List[tuple[int, str]] = []
        self.setFixedHeight(10)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_segments(self, segments: List[tuple[int, str]], tip: str = ""):
        self._segments = [(max(0, int(n)), c) for n, c in segments]
        if tip:
            self.setToolTip(tip)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self._track))
        p.drawRoundedRect(r, 5, 5)
        total = sum(n for n, _ in self._segments)
        if total <= 0:
            return
        x = r.left()
        w = r.width()
        for idx, (n, col) in enumerate(self._segments):
            if n <= 0:
                continue
            seg_w = (n / total) * w if idx < len(self._segments) - 1 else max(0.0, r.right() - x)
            p.setBrush(QColor(col))
            p.drawRect(QRectF(x, r.top(), seg_w, r.height()))
            x += seg_w


def run_smart_triage_analysis(
    parent,
    entries,
    skip_prefixes=None,
    skip_key_prefixes=None,
    custom_patterns=None,
    inline_tag_patterns=None,
) -> Optional[ST.TriageReport]:
    """يشغّل الفرز الذكي مع نافذة تقدّم للملفات الضخمة؛ يُرجع None عند الإلغاء."""
    dlg = QProgressDialog("جارٍ تحليل الأسطر واكتشاف غير القابل للترجمة…", "إلغاء", 0, 100, parent)
    dlg.setWindowTitle(TITLE)
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(350)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setValue(0)
    cancelled = False

    def _on_prog(cur, total):
        nonlocal cancelled
        dlg.setValue(int(cur * 100 / max(1, total)))
        QApplication.processEvents()
        if dlg.wasCanceled():
            cancelled = True
            return False
        return True

    try:
        report = ST.analyze_entries(
            entries,
            skip_prefixes=skip_prefixes,
            skip_key_prefixes=skip_key_prefixes,
            custom_patterns=custom_patterns,
            inline_tag_patterns=inline_tag_patterns,
            progress_cb=_on_prog,
        )
    finally:
        dlg.close()
        dlg.deleteLater()
    return None if cancelled else report


class SmartTriageDialog(QDialog):
    """واجهة الفرز الذكي: فئات مكتشفة، قواعد مخصصة، معاينة حية، وتخطي جماعي قابل للتراجع."""

    jump_requested = Signal(int)
    apply_requested = Signal(list, list, list, bool)
    # (skip_indices, new_val_prefixes, new_key_prefixes, filter_untranslated)

    def __init__(
        self,
        parent,
        entries: List[dict],
        report: ST.TriageReport,
        file_path: str = "",
        skip_prefixes=None,
        skip_key_prefixes=None,
        custom_patterns=None,
        inline_tag_patterns=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setMinimumSize(1020, 680)
        self.resize(1160, 740)

        self._entries = entries
        self._report = report
        self._file_path = file_path or ""
        self._skip_prefixes = list(skip_prefixes or ())
        self._skip_key_prefixes = list(skip_key_prefixes or ())
        self._custom_patterns = list(custom_patterns or ())
        self._inline_tag_patterns = list(inline_tag_patterns or ())

        self._mode = theme_mode_for(self)
        self._colors = {
            "bg": theme_token(self._mode, "bg0", "#111622"),
            "card": theme_token(self._mode, "bg2", "#182030"),
            "bg3": theme_token(self._mode, "bg3", "#222b3d"),
            "border": theme_token(self._mode, "border", "#2a354b"),
            "text": theme_token(self._mode, "text", "#eef1fb"),
            "muted": theme_token(self._mode, "text3", "#8b95aa"),
            "accent": theme_token(self._mode, "accent", "#4f8cff"),
            "success": theme_token(self._mode, "success", "#3fb68b"),
            "warning": theme_token(self._mode, "warning", "#f5a623"),
            "danger": theme_token(self._mode, "danger", "#ef5f5f"),
        }

        self._selected_cats: Set[str] = {
            b.cat_id for b in report.categories if b.default_checked and b.indices
        }
        self._excluded_indices: Set[int] = set()
        self._custom_rules: List[_CustomRuleItem] = []
        self._active_view_kind: str = "cat"  # "cat" | "rule"
        self._active_view_id: str = next(
            (b.cat_id for b in report.categories if b.indices),
            report.categories[0].cat_id if report.categories else "",
        )
        self._syncing_tables = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self._refresh_preview_table)

        self._build_ui()
        self._apply_local_qss()
        self._populate_categories()
        self._refresh_summary_and_buttons()
        self._refresh_preview_table()

    def _apply_local_qss(self):
        c = self._colors
        self.setStyleSheet(
            f"""
            QDialog {{ background: {c['bg']}; color: {c['text']}; }}
            QFrame#TriageCard, QFrame#StatCardG {{
                background: {c['card']};
                border: 1px solid {c['border']};
                border-radius: 10px;
            }}
            QLabel#StatValueG {{ font-size: 16pt; font-weight: 700; }}
            QLabel#StatCaptionG {{ color: {c['muted']}; font-size: 9pt; }}
            QTableWidget {{
                background: {c['card']};
                border: 1px solid {c['border']};
                border-radius: 8px;
                gridline-color: {c['border']};
            }}
            QPushButton#PrimarySkipBtn {{
                background: {c['accent']};
                color: #ffffff;
                font-weight: 700;
                border-radius: 7px;
                padding: 7px 16px;
            }}
            QPushButton#PrimarySkipBtn:disabled {{
                background: {c['bg3']};
                color: {c['muted']};
            }}
            """
        )

    def _build_ui(self):
        c = self._colors
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        lbl_title = QLabel(TITLE)
        lbl_title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        fname = os.path.basename(self._file_path) if self._file_path else "الملف الحالي"
        self._lbl_sub = QLabel(
            f"ملف: {fname} — تحليل محلي سريع يصنّف الأسطر غير القابلة للترجمة قبل بدء الترجمة الآلية"
        )
        self._lbl_sub.setStyleSheet(f"color: {c['muted']}; font-size: 9pt;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(self._lbl_sub)
        hdr.addLayout(title_box, 1)
        root.addLayout(hdr)

        # KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._card_total = StatCard("إجمالي أسطر الملف", c["text"], self)
        self._card_ready = StatCard("مكتمل / متخطّى مسبقاً", c["success"], self)
        self._card_skip = StatCard("مرشّح للتخطي الآن (⏭️)", c["warning"], self)
        self._card_rem = StatCard("المتبقي للترجمة الفعلية", c["accent"], self)
        for card in (self._card_total, self._card_ready, self._card_skip, self._card_rem):
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        self._ratio_bar = _TriageRatioBar(c["bg3"], self)
        root.addWidget(self._ratio_bar)

        # Main Splitter
        split = QSplitter(Qt.Horizontal, self)
        split.setChildrenCollapsible(False)

        # Right in RTL (First child): Categories + Custom Rule
        left_panel = QFrame(self)
        left_panel.setObjectName("TriageCard")
        lv = QVBoxLayout(left_panel)
        lv.setContentsMargins(10, 10, 10, 10)
        lv.setSpacing(8)

        cat_hdr = QHBoxLayout()
        lbl_cats = QLabel("الفئات المكتشفة للتخطي التلقائي")
        lbl_cats.setStyleSheet("font-weight: 700;")
        cat_hdr.addWidget(lbl_cats, 1)
        btn_def = QPushButton("الافتراضي الذكي")
        btn_all = QPushButton("الكل")
        btn_none = QPushButton("لا شيء")
        btn_def.clicked.connect(self._select_default_cats)
        btn_all.clicked.connect(self._select_all_cats)
        btn_none.clicked.connect(self._select_no_cats)
        for b in (btn_def, btn_all, btn_none):
            b.setFixedHeight(26)
            cat_hdr.addWidget(b)
        lv.addLayout(cat_hdr)

        self._cat_table = QTableWidget(0, 3, self)
        self._cat_table.setHorizontalHeaderLabels(["الفئة", "العدد", "النسبة"])
        self._cat_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._cat_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._cat_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._cat_table.verticalHeader().setVisible(False)
        ch = self._cat_table.horizontalHeader()
        ch.setSectionResizeMode(0, QHeaderView.Stretch)
        ch.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        ch.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._cat_table.itemChanged.connect(self._on_cat_item_changed)
        self._cat_table.currentCellChanged.connect(self._on_cat_row_selected)
        lv.addWidget(self._cat_table, 3)

        # Custom Rule Builder Card
        rule_card = QFrame(self)
        rule_card.setObjectName("TriageCard")
        rv = QVBoxLayout(rule_card)
        rv.setContentsMargins(8, 8, 8, 8)
        rv.setSpacing(6)
        lbl_r = QLabel("إضافة قاعدة تصفية مخصصة")
        lbl_r.setStyleSheet("font-weight: 700;")
        rv.addWidget(lbl_r)

        r_controls = QHBoxLayout()
        r_controls.setSpacing(6)
        self._cmb_rule_target = QComboBox()
        self._cmb_rule_target.addItem("النص الأصلي", "value")
        self._cmb_rule_target.addItem("المفتاح (Key)", "key")
        self._cmb_rule_target.addItem("كلاهما", "both")

        self._cmb_rule_mode = QComboBox()
        self._cmb_rule_mode.addItem("يبدأ بـ", "prefix")
        self._cmb_rule_mode.addItem("يحتوي على", "contains")
        self._cmb_rule_mode.addItem("ينتهي بـ", "suffix")
        self._cmb_rule_mode.addItem("Regex", "regex")

        self._ed_rule = QLineEdit()
        self._ed_rule.setPlaceholderText("مثال: SFX_ أو ^NPC_\\d+ أو .prefab")
        self._ed_rule.returnPressed.connect(self._add_custom_rule)

        btn_add_rule = QPushButton("معاينة وإضافة")
        btn_add_rule.clicked.connect(self._add_custom_rule)
        r_controls.addWidget(self._cmb_rule_target)
        r_controls.addWidget(self._cmb_rule_mode)
        r_controls.addWidget(self._ed_rule, 1)
        r_controls.addWidget(btn_add_rule)
        rv.addLayout(r_controls)

        self._chk_save_rule = QCheckBox("حفظ بادئات القواعد المضافة في إعدادات التخطي التلقائي للمشاريع القادمة")
        rv.addWidget(self._chk_save_rule)

        self._rules_table = QTableWidget(0, 3, self)
        self._rules_table.setHorizontalHeaderLabels(["القاعدة المخصصة", "المطابقات", ""])
        self._rules_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._rules_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._rules_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._rules_table.verticalHeader().setVisible(False)
        self._rules_table.setMaximumHeight(130)
        rh = self._rules_table.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.Stretch)
        rh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        rh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._rules_table.itemChanged.connect(self._on_rule_item_changed)
        self._rules_table.currentCellChanged.connect(self._on_rule_row_selected)
        rv.addWidget(self._rules_table)
        lv.addWidget(rule_card)

        # Left in RTL (Second child): Live Preview Table
        right_panel = QFrame(self)
        right_panel.setObjectName("TriageCard")
        pv = QVBoxLayout(right_panel)
        pv.setContentsMargins(10, 10, 10, 10)
        pv.setSpacing(8)

        prev_hdr = QHBoxLayout()
        self._lbl_prev_title = QLabel("معاينة الأسطر")
        self._lbl_prev_title.setStyleSheet("font-weight: 700;")
        prev_hdr.addWidget(self._lbl_prev_title, 1)

        self._ed_prev_search = QLineEdit()
        self._ed_prev_search.setPlaceholderText("بحث داخل المعاينة…")
        self._ed_prev_search.setClearButtonEnabled(True)
        self._ed_prev_search.setFixedWidth(210)
        self._ed_prev_search.textChanged.connect(lambda *_: self._preview_timer.start())
        prev_hdr.addWidget(self._ed_prev_search)
        pv.addLayout(prev_hdr)

        self._prev_table = QTableWidget(0, 5, self)
        self._prev_table.setHorizontalHeaderLabels(["تخطي", "#", "المفتاح", "النص الأصلي", "التصنيف"])
        self._prev_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._prev_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._prev_table.verticalHeader().setVisible(False)
        ph = self._prev_table.horizontalHeader()
        ph.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(2, QHeaderView.Interactive)
        ph.setSectionResizeMode(3, QHeaderView.Stretch)
        ph.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self._prev_table.setColumnWidth(2, 160)
        self._prev_table.itemChanged.connect(self._on_preview_item_changed)
        self._prev_table.cellDoubleClicked.connect(self._on_preview_double_clicked)
        pv.addWidget(self._prev_table, 1)

        prev_foot = QHBoxLayout()
        self._lbl_prev_hint = QLabel("أزل علامة ✓ عن أي سطر لاستثنائه من التخطي · النقر المزدوج ينقلك للسطر")
        self._lbl_prev_hint.setStyleSheet(f"color: {c['muted']}; font-size: 8.5pt;")
        self._btn_restore_excl = QPushButton("استعادة المستبعد (0)")
        self._btn_restore_excl.setEnabled(False)
        self._btn_restore_excl.clicked.connect(self._restore_excluded)
        prev_foot.addWidget(self._lbl_prev_hint, 1)
        prev_foot.addWidget(self._btn_restore_excl)
        pv.addLayout(prev_foot)

        split.addWidget(left_panel)
        split.addWidget(right_panel)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 6)
        root.addWidget(split, 1)

        # Bottom Actions
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._chk_filter_after = QCheckBox("عرض «غير مترجم» فقط في الجدول بعد التخطي")
        self._chk_filter_after.setChecked(True)
        foot.addWidget(self._chk_filter_after)
        foot.addStretch()

        self._btn_reanalyze = QPushButton("إعادة التحليل")
        self._btn_reanalyze.clicked.connect(self._reanalyze)
        self._btn_export = QPushButton("حفظ التقرير…")
        self._btn_export.clicked.connect(self._export_report)
        self._btn_apply = QPushButton("تخطي المحدّد (⏭️)")
        self._btn_apply.setObjectName("PrimarySkipBtn")
        self._btn_apply.clicked.connect(self._apply_selected_skip)
        self._btn_close = QPushButton("إغلاق")
        self._btn_close.clicked.connect(self.reject)

        for b in (self._btn_reanalyze, self._btn_export, self._btn_apply, self._btn_close):
            foot.addWidget(b)
        root.addLayout(foot)

    def _populate_categories(self):
        self._syncing_tables = True
        try:
            cats = self._report.categories
            self._cat_table.setRowCount(len(cats))
            active_total = self._report.active_candidates or 1
            for row, b in enumerate(cats):
                it_name = QTableWidgetItem(b.title)
                it_name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                it_name.setCheckState(Qt.Checked if b.cat_id in self._selected_cats else Qt.Unchecked)
                it_name.setData(Qt.UserRole, b.cat_id)
                it_name.setToolTip(b.description)

                it_cnt = QTableWidgetItem(f"{len(b.indices):,}")
                it_cnt.setTextAlignment(Qt.AlignCenter)
                pct = (len(b.indices) / active_total) * 100.0 if self._report.active_candidates else 0.0
                it_pct = QTableWidgetItem(f"{pct:.1f}%")
                it_pct.setTextAlignment(Qt.AlignCenter)

                self._cat_table.setItem(row, 0, it_name)
                self._cat_table.setItem(row, 1, it_cnt)
                self._cat_table.setItem(row, 2, it_pct)

            if cats:
                target_row = next(
                    (i for i, b in enumerate(cats) if b.cat_id == self._active_view_id),
                    0,
                )
                self._cat_table.setCurrentCell(target_row, 0)
        finally:
            self._syncing_tables = False

    def _custom_rule_indices(self) -> List[int]:
        out: List[int] = []
        for r in self._custom_rules:
            if r.checked:
                out.extend(r.indices)
        return out

    def _current_skip_indices(self) -> List[int]:
        return self._report.selected_skip_indices(
            self._selected_cats,
            excluded_indices=self._excluded_indices,
            custom_indices=self._custom_rule_indices(),
        )

    def _refresh_summary_and_buttons(self):
        c = self._colors
        s = self._report.summarize(
            self._selected_cats,
            excluded_indices=self._excluded_indices,
            custom_indices=self._custom_rule_indices(),
        )
        self._card_total.set(f"{s.total_entries:,}", "إجمالي أسطر الملف")
        ready = s.already_done + s.already_skipped
        self._card_ready.set(
            f"{ready:,}",
            f"مترجم: {s.already_done:,} · متخطّى: {s.already_skipped:,}",
        )
        self._card_skip.set(
            f"{s.to_skip_count:,}",
            f"تقليل العمل بنسبة {s.reduction_pct:.1f}% قبل البدء",
        )
        self._card_rem.set(
            f"{s.remaining_translatable:,}",
            f"فريد: {s.unique_remaining:,} · مكرر: {s.duplicate_remaining:,}",
        )
        self._ratio_bar.set_segments(
            [
                (s.already_done, c["success"]),
                (s.already_skipped, c["muted"]),
                (s.to_skip_count, c["warning"]),
                (s.remaining_translatable, c["accent"]),
            ],
            tip=(
                f"مترجم: {s.already_done:,}\n"
                f"متخطّى مسبقاً: {s.already_skipped:,}\n"
                f"مرشّح للتخطي الآن: {s.to_skip_count:,}\n"
                f"متبقٍ للترجمة الفعلية: {s.remaining_translatable:,}"
            ),
        )
        self._btn_apply.setText(f"تخطي المحدّد ({s.to_skip_count:,}) ⏭️")
        self._btn_apply.setEnabled(s.to_skip_count > 0)
        excl_n = len(self._excluded_indices)
        self._btn_restore_excl.setText(f"استعادة المستبعد ({excl_n:,})")
        self._btn_restore_excl.setEnabled(excl_n > 0)

    def _active_preview_source(self) -> tuple[str, List[int]]:
        if self._active_view_kind == "rule":
            for r in self._custom_rules:
                if r.rule_id == self._active_view_id:
                    return r.label, r.indices
        b = self._report.category_map().get(self._active_view_id)
        if b is not None:
            return b.title, b.indices
        return "معاينة", []

    def _refresh_preview_table(self):
        title, indices = self._active_preview_source()
        q = self._ed_prev_search.text().strip().lower()
        cat_titles = {b.cat_id: b.title for b in self._report.categories}

        if q:
            filtered = []
            for idx in indices:
                e = self._entries[idx]
                k = str(e.get("key", "") or "").lower()
                v = str(e.get("value", "") or "").lower()
                if q in k or q in v:
                    filtered.append(idx)
        else:
            filtered = list(indices)

        shown = filtered[:_MAX_PREVIEW]
        if len(filtered) > _MAX_PREVIEW:
            self._lbl_prev_title.setText(f"{title} — عرض أول {_MAX_PREVIEW:,} من أصل {len(filtered):,}")
        else:
            self._lbl_prev_title.setText(f"{title} — {len(filtered):,} سطر")

        self._syncing_tables = True
        try:
            self._prev_table.setRowCount(len(shown))
            for r, entry_idx in enumerate(shown):
                e = self._entries[entry_idx]
                it_chk = QTableWidgetItem()
                it_chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                it_chk.setCheckState(Qt.Unchecked if entry_idx in self._excluded_indices else Qt.Checked)
                it_chk.setData(Qt.UserRole, entry_idx)

                it_num = QTableWidgetItem(f"{entry_idx + 1:,}")
                it_num.setTextAlignment(Qt.AlignCenter)
                it_num.setData(Qt.UserRole, entry_idx)

                it_key = QTableWidgetItem(str(e.get("key", "") or ""))
                it_key.setTextAlignment(_LEFT)
                val_flat = str(e.get("value", "") or "").replace("\n", " ↵ ")
                it_val = QTableWidgetItem(val_flat)
                it_val.setTextAlignment(_LEFT)

                cat_id = self._report.category_of_entry.get(entry_idx)
                reason = cat_titles.get(cat_id, "قاعدة مخصصة")
                it_reason = QTableWidgetItem(reason)
                it_reason.setTextAlignment(_LEFT)

                self._prev_table.setItem(r, 0, it_chk)
                self._prev_table.setItem(r, 1, it_num)
                self._prev_table.setItem(r, 2, it_key)
                self._prev_table.setItem(r, 3, it_val)
                self._prev_table.setItem(r, 4, it_reason)
        finally:
            self._syncing_tables = False

    def _on_cat_item_changed(self, item: QTableWidgetItem):
        if self._syncing_tables or item.column() != 0:
            return
        cat_id = item.data(Qt.UserRole)
        if not cat_id:
            return
        if item.checkState() == Qt.Checked:
            self._selected_cats.add(cat_id)
        else:
            self._selected_cats.discard(cat_id)
        self._refresh_summary_and_buttons()

    def _on_cat_row_selected(self, row: int, _col: int, _pr: int, _pc: int):
        if row < 0:
            return
        it = self._cat_table.item(row, 0)
        if it is None:
            return
        cat_id = it.data(Qt.UserRole)
        if cat_id:
            self._active_view_kind = "cat"
            self._active_view_id = cat_id
            self._refresh_preview_table()

    def _on_rule_item_changed(self, item: QTableWidgetItem):
        if self._syncing_tables or item.column() != 0:
            return
        rule_id = item.data(Qt.UserRole)
        for r in self._custom_rules:
            if r.rule_id == rule_id:
                r.checked = item.checkState() == Qt.Checked
                break
        self._refresh_summary_and_buttons()

    def _on_rule_row_selected(self, row: int, _col: int, _pr: int, _pc: int):
        if row < 0:
            return
        it = self._rules_table.item(row, 0)
        if it is None:
            return
        rule_id = it.data(Qt.UserRole)
        if rule_id:
            self._active_view_kind = "rule"
            self._active_view_id = rule_id
            self._refresh_preview_table()

    def _on_preview_item_changed(self, item: QTableWidgetItem):
        if self._syncing_tables or item.column() != 0:
            return
        entry_idx = item.data(Qt.UserRole)
        if entry_idx is None:
            return
        if item.checkState() == Qt.Unchecked:
            self._excluded_indices.add(int(entry_idx))
        else:
            self._excluded_indices.discard(int(entry_idx))
        self._refresh_summary_and_buttons()

    def _on_preview_double_clicked(self, row: int, _col: int):
        it = self._prev_table.item(row, 0)
        if it is None:
            return
        entry_idx = it.data(Qt.UserRole)
        if entry_idx is not None:
            self.jump_requested.emit(int(entry_idx))

    def _select_default_cats(self):
        self._selected_cats = {
            b.cat_id for b in self._report.categories if b.default_checked and b.indices
        }
        self._populate_categories()
        self._refresh_summary_and_buttons()

    def _select_all_cats(self):
        self._selected_cats = {b.cat_id for b in self._report.categories if b.indices}
        self._populate_categories()
        self._refresh_summary_and_buttons()

    def _select_no_cats(self):
        self._selected_cats.clear()
        self._populate_categories()
        self._refresh_summary_and_buttons()

    def _restore_excluded(self):
        self._excluded_indices.clear()
        self._refresh_summary_and_buttons()
        self._refresh_preview_table()

    def _add_custom_rule(self):
        pat = self._ed_rule.text().strip()
        target = self._cmb_rule_target.currentData() or "value"
        mode = self._cmb_rule_mode.currentData() or "prefix"
        matched, err = ST.evaluate_custom_rule(self._entries, pat, target=target, mode=mode)
        if err:
            QMessageBox.warning(self, TITLE, err)
            return
        if not matched:
            QMessageBox.information(self, TITLE, f"لم تطابق القاعدة «{pat}» أي سطر نشط.")
            return

        target_lbl = self._cmb_rule_target.currentText()
        mode_lbl = self._cmb_rule_mode.currentText()
        rule_id = f"rule_{len(self._custom_rules) + 1}_{len(matched)}"
        label = f"{target_lbl} ({mode_lbl}): {pat}"
        self._custom_rules.append(
            _CustomRuleItem(
                rule_id=rule_id,
                label=label,
                pattern=pat,
                target=target,
                mode=mode,
                indices=matched,
                checked=True,
            )
        )
        self._ed_rule.clear()
        self._rebuild_rules_table()
        self._active_view_kind = "rule"
        self._active_view_id = rule_id
        self._rules_table.setCurrentCell(len(self._custom_rules) - 1, 0)
        self._refresh_summary_and_buttons()
        self._refresh_preview_table()

    def _rebuild_rules_table(self):
        self._syncing_tables = True
        try:
            self._rules_table.setRowCount(len(self._custom_rules))
            for row, r in enumerate(self._custom_rules):
                it_lbl = QTableWidgetItem(r.label)
                it_lbl.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                it_lbl.setCheckState(Qt.Checked if r.checked else Qt.Unchecked)
                it_lbl.setData(Qt.UserRole, r.rule_id)

                it_cnt = QTableWidgetItem(f"{len(r.indices):,}")
                it_cnt.setTextAlignment(Qt.AlignCenter)

                btn_del = QPushButton("حذف")
                btn_del.setFixedHeight(22)
                btn_del.clicked.connect(lambda _=False, rid=r.rule_id: self._delete_custom_rule(rid))

                self._rules_table.setItem(row, 0, it_lbl)
                self._rules_table.setItem(row, 1, it_cnt)
                self._rules_table.setCellWidget(row, 2, btn_del)
        finally:
            self._syncing_tables = False

    def _delete_custom_rule(self, rule_id: str):
        self._custom_rules = [r for r in self._custom_rules if r.rule_id != rule_id]
        self._rebuild_rules_table()
        if self._active_view_kind == "rule" and self._active_view_id == rule_id:
            self._active_view_kind = "cat"
            self._active_view_id = self._report.categories[0].cat_id if self._report.categories else ""
        self._refresh_summary_and_buttons()
        self._refresh_preview_table()

    def _reanalyze(self):
        rep = run_smart_triage_analysis(
            self,
            self._entries,
            skip_prefixes=self._skip_prefixes,
            skip_key_prefixes=self._skip_key_prefixes,
            custom_patterns=self._custom_patterns,
            inline_tag_patterns=self._inline_tag_patterns,
        )
        if rep is None:
            return
        self._report = rep
        self._excluded_indices.clear()
        self._selected_cats = {
            b.cat_id for b in rep.categories if b.default_checked and b.indices
        }
        # Re-evaluate existing custom rules against current entries
        refreshed_rules: List[_CustomRuleItem] = []
        for r in self._custom_rules:
            matched, _err = ST.evaluate_custom_rule(
                self._entries, r.pattern, target=r.target, mode=r.mode
            )
            r.indices = matched
            refreshed_rules.append(r)
        self._custom_rules = refreshed_rules
        self._populate_categories()
        self._rebuild_rules_table()
        self._refresh_summary_and_buttons()
        self._refresh_preview_table()

    def _export_report(self):
        base = os.path.splitext(self._file_path or "file")[0] + "_smart_triage.md"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "حفظ تقرير الفرز الذكي",
            base,
            "Markdown (*.md);;Text (*.txt)",
        )
        if not path:
            return
        summary = self._report.summarize(
            self._selected_cats,
            excluded_indices=self._excluded_indices,
            custom_indices=self._custom_rule_indices(),
        )
        custom_info = [(r.label, len(r.indices)) for r in self._custom_rules if r.checked]
        md = ST.build_triage_report_text(
            self._report,
            self._selected_cats,
            summary,
            file_path=self._file_path,
            custom_rules_info=custom_info,
        )
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(md)
        except Exception as exc:
            _swallowed()
            QMessageBox.critical(self, TITLE, f"تعذّر حفظ التقرير:\n{exc}")

    def _apply_selected_skip(self):
        indices = self._current_skip_indices()
        if not indices:
            return
        new_val_prefixes: List[str] = []
        new_key_prefixes: List[str] = []
        if self._chk_save_rule.isChecked():
            for r in self._custom_rules:
                if r.checked and r.mode == "prefix":
                    if r.target in ("value", "both"):
                        new_val_prefixes.append(r.pattern)
                    if r.target in ("key", "both"):
                        new_key_prefixes.append(r.pattern)

        self.apply_requested.emit(
            indices,
            new_val_prefixes,
            new_key_prefixes,
            bool(self._chk_filter_after.isChecked()),
        )
        self.accept()

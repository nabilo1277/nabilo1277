# -*- coding: utf-8 -*-
"""
ui/game_update_dialog.py
========================
نافذة «معالج تحديث اللعبة الذكي» (Game Update / Patch Migrator — 63-01 .. 63-05).

تتيح للمترجم عند صدور تحديث جديد للعبة (v1.1 / Patch / DLC):
  • مقارنة الملف المفتوح تلقائياً بآخر تقدم محفوظ (حتى لو انتقل الملف لمجلد جديد أو تغيّرت بصمته)
    أو اختيار ملف تقدم سابق (`.gtp_progress`) أو ملف اللعبة القديم المترجم.
  • استعراض كل الفروقات مصنّفة في 5 فئات واضحة:
      🟢 كما هو (مطابق 100%)
      🔄 تغيّر موضعه / مفتاحه
      ⚠️ الأصل تغيّر — للمراجعة (مع إبراز الكلمات المضافة والمحذوفة مباشرة)
      🆕 جديد في التحديث
      🗑 حُذف من اللعبة
  • تعديل أو اعتماد أي سطر متغيّر مباشرة من داخل المعالج قبل التطبيق.
  • تصدير تقرير الفروقات بصيغة Markdown أو CSV أو JSON.
  • تطبيق الترحيل بخطوة تراجع واحدة (`Ctrl+Z`).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QLineEdit, QPlainTextEdit, QCheckBox, QFileDialog, QSplitter,
    QSpinBox, QMessageBox,
)

from ui import pro_theme, pro_icons
from ui.async_task import make_debounced_timer, run_in_background
from utils import game_update as GU


class _CategoryCard(QFrame):
    """بطاقة إحصائية قابلة للنقر لترشيح جدول التحديث حسب الفئة."""

    clicked = Signal(str)

    def __init__(self, category: str, title: str, color: str, icon_name: str, mode: str = "dark", parent=None):
        super().__init__(parent)
        self.category = category
        self._color = color
        self._mode = mode
        self._active = False
        self.setObjectName("UpdateCatCard")
        self.setCursor(Qt.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(pro_icons.pixmap(icon_name, color, 15))
        ic.setFixedSize(18, 18)
        top.addWidget(ic)

        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("UpdateCatTitle")
        top.addWidget(self.lbl_title, 1)
        lay.addLayout(top)

        mono_family = pro_theme.MONO_FONT[0]
        self.lbl_value = QLabel("0")
        self.lbl_value.setObjectName("UpdateCatValue")
        self.lbl_value.setStyleSheet(
            f"color: {color}; font-size: 20px; font-weight: 700;"
            f" font-family: '{mono_family}';"
        )
        lay.addWidget(self.lbl_value)

        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("UpdateCatSub")
        lay.addWidget(self.lbl_sub)

        self._update_style()

    def set_count(self, count: int, total: int = 0, subtitle: str = ""):
        self.lbl_value.setText(f"{count:,}")
        if subtitle:
            self.lbl_sub.setText(subtitle)
        elif total > 0:
            pct = int(round(count / total * 100))
            self.lbl_sub.setText(f"{pct}% من الإجمالي")
        else:
            self.lbl_sub.setText("—")

    def set_active(self, active: bool):
        self._active = bool(active)
        self._update_style()

    def _update_style(self):
        t = pro_theme.tok(self._mode)
        border = self._color if self._active else t["border"]
        bg = t["sel"] if self._active else t["bg2"]
        self.setStyleSheet(
            f"QFrame#UpdateCatCard {{"
            f"  background-color: {bg};"
            f"  border: 1px solid {border};"
            f"  border-radius: 8px;"
            f"}}"
            f"QFrame#UpdateCatCard:hover {{"
            f"  border-color: {self._color};"
            f"}}"
            f"QLabel#UpdateCatTitle {{ color: {t['text2']}; font-size: 11.5px; font-weight: 600; }}"
            f"QLabel#UpdateCatSub {{ color: {t['text3']}; font-size: 10.5px; }}"
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.category)
        super().mousePressEvent(event)


class GameUpdateDialog(QDialog):
    """معالج تحديث اللعبة التفاعلي ومراجع فروقات الإصدارات."""

    jumpRequested = Signal(int)  # index in entries

    def __init__(
        self,
        parent,
        entries: List[Dict[str, Any]],
        *,
        current_file: str = "",
        old_data: Any = None,
        old_label: str = "",
        matched_by_stem: bool = False,
        fingerprint_changed: bool = False,
        load_old_file_cb: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
    ):
        super().__init__(parent)
        self.entries = entries
        self.current_file = current_file or ""
        self._old_data = old_data
        self._old_label = old_label or ""
        self._matched_by_stem = matched_by_stem
        self._fingerprint_changed = fingerprint_changed
        self._load_old_file_cb = load_old_file_cb
        self._mode = getattr(parent, "_ui_mode", "dark") if parent is not None else "dark"

        self.approved_indices: set[int] = set()
        self.edited_translations: Dict[int, str] = {}
        self.applied_result: Optional[Dict[str, Any]] = None
        self._active_category: str = "all"
        self._filtered_items: List[GU.DiffItem] = []
        self._current_item: Optional[GU.DiffItem] = None
        self._updating_editor = False

        self.setWindowTitle("معالج تحديث اللعبة — ترحيل الترجمة إلى إصدار جديد")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1120, 760)
        self.setMinimumSize(860, 580)

        self._apply_dialog_style()
        self._build_ui()
        self._rebuild_plan()

    # ══════════════════════════════════════════════════════════════
    #  التصميم والألوان
    # ══════════════════════════════════════════════════════════════
    def _apply_dialog_style(self):
        t = pro_theme.tok(self._mode)
        ui_fam = pro_theme.load_app_fonts()
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {t['bg1']};
                color: {t['text']};
                font-family: '{ui_fam}';
            }}
            QFrame#HeaderBanner {{
                background-color: {t['bg2']};
                border: 1px solid {t['border']};
                border-radius: 8px;
            }}
            QFrame#InspectorFrame {{
                background-color: {t['bg2']};
                border: 1px solid {t['border']};
                border-radius: 8px;
            }}
            QLabel#DlgTitle {{
                color: {t['text']};
                font-size: 16px;
                font-weight: 700;
            }}
            QLabel#DlgSub {{
                color: {t['text2']};
                font-size: 12px;
            }}
            QLabel#DiffHtmlBox {{
                background-color: {t['editor_bg']};
                border: 1px solid {t['border']};
                border-radius: 6px;
                padding: 8px 10px;
                color: {t['text']};
                font-size: 13px;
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
            QLineEdit, QPlainTextEdit, QSpinBox {{
                background-color: {t['bg3']};
                color: {t['text']};
                border: 1px solid {t['border2']};
                border-radius: 6px;
                padding: 5px 8px;
                font-size: 12.5px;
            }}
            QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{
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
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # ── 1) شريط العنوان ومصدر المقارنة ──────────────────────────
        header = QFrame()
        header.setObjectName("HeaderBanner")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(14, 10, 14, 10)
        h_lay.setSpacing(12)

        ic_lbl = QLabel()
        ic_lbl.setPixmap(pro_icons.pixmap("refresh", t["accent"], 22))
        ic_lbl.setFixedSize(28, 28)
        h_lay.addWidget(ic_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_title = QLabel("معالج تحديث اللعبة — ترحيل الترجمة الذكي بين الإصدارات")
        self.lbl_title.setObjectName("DlgTitle")
        title_col.addWidget(self.lbl_title)

        self.lbl_subtitle = QLabel("")
        self.lbl_subtitle.setObjectName("DlgSub")
        self.lbl_subtitle.setWordWrap(True)
        title_col.addWidget(self.lbl_subtitle)
        h_lay.addLayout(title_col, 1)

        btn_col = QHBoxLayout()
        btn_col.setSpacing(6)

        self.btn_pick_progress = QPushButton("اختر ملف تقدم (\u2066.gtp_progress\u2069)…\u200f")
        self.btn_pick_progress.setIcon(pro_icons.icon("folder-open", t["accent"], 14))
        self.btn_pick_progress.setToolTip("اختر ملف تقدم محفوظ من نسخة سابقة للعبة")
        self.btn_pick_progress.clicked.connect(self._on_pick_progress_file)
        btn_col.addWidget(self.btn_pick_progress)

        self.btn_pick_old_file = QPushButton("اختر ملف اللعبة القديم المترجم…\u200f")
        self.btn_pick_old_file.setIcon(pro_icons.icon("file", t["teal"], 14))
        self.btn_pick_old_file.setToolTip(
            "قارن الملف الحالي بملف لعبة قديم مترجم (JSON / XML / CSV / TXT / PO …)"
        )
        self.btn_pick_old_file.clicked.connect(self._on_pick_old_game_file)
        btn_col.addWidget(self.btn_pick_old_file)

        h_lay.addLayout(btn_col)
        root.addWidget(header)

        # ── 2) بطاقات الملخص التفاعلية الخمس ────────────────────────
        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        self._cards: Dict[str, _CategoryCard] = {}

        card_specs = [
            ("all",        "إجمالي السجلات",        t["text"],    "layers"),
            (GU.UNCHANGED, "كما هو (مطابق 100%)",   t["success"], "check-circle"),
            (GU.MOVED,     "تغيّر موضعه / مفتاحه",   t["accent"],  "swap"),
            (GU.CHANGED,   "الأصل تغيّر (للمراجعة)", t["warning"], "alert-triangle"),
            (GU.ADDED,     "جديد في التحديث",       t["violet"],  "plus"),
            (GU.REMOVED,   "حُذف من اللعبة",        t["danger"],  "trash"),
        ]
        for cat_key, title, color, icon_name in card_specs:
            card = _CategoryCard(cat_key, title, color, icon_name, self._mode, self)
            card.clicked.connect(self._set_category_filter)
            self._cards[cat_key] = card
            cards_row.addWidget(card, 1)

        root.addLayout(cards_row)

        # ── 3) شريط البحث وحساسية التشابه ───────────────────────────
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("ابحث في المفاتيح أو النصوص القديمة أو الجديدة أو الترجمة…\u200f")
        self.txt_search.textChanged.connect(self._populate_table)
        filter_row.addWidget(self.txt_search, 1)

        lbl_sim = QLabel("حدّ التشابه للأسطر بلا مفتاح:")
        lbl_sim.setStyleSheet(f"color: {t['text2']}; font-size: 12px;")
        filter_row.addWidget(lbl_sim)

        self.spn_similarity = QSpinBox()
        self.spn_similarity.setRange(40, 95)
        self.spn_similarity.setSuffix("%")
        self.spn_similarity.setValue(62)
        self.spn_similarity.setToolTip(
            "نسبة التشابه الدنيا لربط سطر قديم بسطر جديد عندما لا يوجد مفتاح مشترك (63-04)"
        )
        self._sim_debounce = make_debounced_timer(self, 120, self._rebuild_plan)
        self.spn_similarity.valueChanged.connect(lambda *_: self._sim_debounce.start())
        filter_row.addWidget(self.spn_similarity)

        self.btn_approve_all_changed = QPushButton("✓ اعتمد كل المتغيّر كما هو")
        self.btn_approve_all_changed.setToolTip(
            "اعتماد الترجمة السابقة لكل الأسطر التي تغيّر نصها الأصلي دفعةً واحدة"
        )
        self.btn_approve_all_changed.clicked.connect(self._approve_all_changed)
        filter_row.addWidget(self.btn_approve_all_changed)

        root.addLayout(filter_row)

        self.lbl_notice = QLabel("")
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setTextFormat(Qt.PlainText)
        self.lbl_notice.setVisible(False)
        root.addWidget(self.lbl_notice)

        # ── 4) المقسّم الرئيسي: جدول الفروقات + لوحة الفحص والمقارنة ──
        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(False)

        self.table = QTableWidget(0, 7)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.setHorizontalHeaderLabels([
            "الفئة",
            "#",
            "المفتاح",
            "النص الأصلي القديم",
            "النص الأصلي الجديد",
            "الترجمة المحفوظة",
            "التشابه / الملاحظة",
        ])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        hh.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(2, 150)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        splitter.addWidget(self.table)

        # لوحة الفحص والمراجعة السريعة للسطر المحدد
        inspector = QFrame()
        inspector.setObjectName("InspectorFrame")
        ins_lay = QVBoxLayout(inspector)
        ins_lay.setContentsMargins(12, 10, 12, 10)
        ins_lay.setSpacing(6)

        ins_top = QHBoxLayout()
        ins_top.setSpacing(8)
        self.lbl_inspector_title = QLabel("اختر سطراً من الجدول لمعاينة الفروقات كلمةً بكلمة ومراجعة ترجمته")
        self.lbl_inspector_title.setStyleSheet(f"color: {t['text2']}; font-weight: 700; font-size: 12px;")
        ins_top.addWidget(self.lbl_inspector_title, 1)

        self.btn_approve_item = QPushButton("✓ اعتمد الترجمة لهذا السطر")
        self.btn_approve_item.setProperty("variant", "success")
        self.btn_approve_item.setEnabled(False)
        self.btn_approve_item.clicked.connect(self._toggle_approve_current)
        ins_top.addWidget(self.btn_approve_item)

        self.btn_jump_row = QPushButton("انتقل للسطر في الجدول")
        self.btn_jump_row.setEnabled(False)
        self.btn_jump_row.clicked.connect(self._jump_to_current)
        ins_top.addWidget(self.btn_jump_row)
        ins_lay.addLayout(ins_top)

        diff_split = QHBoxLayout()
        diff_split.setSpacing(10)

        diff_col = QVBoxLayout()
        diff_col.setSpacing(4)
        lbl_d = QLabel("مقارنة النص الأصلي (الأحمر المشطوب = حُذف، الأخضر المسطّر = أُضيف في التحديث):")
        lbl_d.setStyleSheet(f"color: {t['text3']}; font-size: 11px;")
        diff_col.addWidget(lbl_d)

        self.lbl_word_diff = QLabel("—")
        self.lbl_word_diff.setObjectName("DiffHtmlBox")
        self.lbl_word_diff.setTextFormat(Qt.RichText)
        self.lbl_word_diff.setWordWrap(True)
        self.lbl_word_diff.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.lbl_word_diff.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_word_diff.setMinimumHeight(64)
        diff_col.addWidget(self.lbl_word_diff, 1)
        diff_split.addLayout(diff_col, 1)

        tr_col = QVBoxLayout()
        tr_col.setSpacing(4)
        lbl_t = QLabel("الترجمة العربية (يمكنك تعديلها هنا مباشرة قبل التطبيق):")
        lbl_t.setStyleSheet(f"color: {t['text3']}; font-size: 11px;")
        tr_col.addWidget(lbl_t)

        self.txt_review_translation = QPlainTextEdit()
        self.txt_review_translation.setPlaceholderText("لا توجد ترجمة محفوظة لهذا السطر…\u200f")
        self.txt_review_translation.setMaximumHeight(80)
        self.txt_review_translation.textChanged.connect(self._on_review_translation_edited)
        tr_col.addWidget(self.txt_review_translation, 1)
        diff_split.addLayout(tr_col, 1)

        ins_lay.addLayout(diff_split)
        splitter.addWidget(inspector)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        # ── 5) خيارات التطبيق وأزرار التنفيذ ─────────────────────────
        opts_row = QHBoxLayout()
        opts_row.setSpacing(14)

        self.chk_mark_changed = QCheckBox(
            "علّم الأسطر المتغيّر أصلها بشارة «🔶 تغيّر الأصل» مع حفظ الأصل القديم (لا تُترجم آلياً حتى تراجعها)"
        )
        self.chk_mark_changed.setToolTip(
            "عند إلغاء الخيار: تبقى الأسطر المتغيّرة بلا ترجمة لتُترجم من جديد،\n"
            "وتُحفظ ترجمتها القديمة مع أصلها القديم في ذاكرة الترجمة (TM) كي لا تضيع."
        )
        self.chk_mark_changed.setChecked(True)
        opts_row.addWidget(self.chk_mark_changed)

        self.chk_save_removed_tm = QCheckBox(
            "احفظ ترجمات الأسطر المحذوفة في ذاكرة الترجمة (\u2066TM\u2069)\u200f"
        )
        self.chk_save_removed_tm.setChecked(True)
        opts_row.addWidget(self.chk_save_removed_tm)

        self.chk_open_filter = QCheckBox(
            "افتح مرشح «🔶 تغيّر الأصل» بعد التطبيق"
        )
        self.chk_open_filter.setChecked(True)
        opts_row.addWidget(self.chk_open_filter)
        opts_row.addStretch(1)
        root.addLayout(opts_row)

        footer = QHBoxLayout()
        footer.setSpacing(8)

        self.btn_export_report = QPushButton("تصدير تقرير التغييرات…\u200f")
        self.btn_export_report.setIcon(pro_icons.icon("download", t["text2"], 14))
        self.btn_export_report.clicked.connect(self._export_report)
        footer.addWidget(self.btn_export_report)

        footer.addStretch(1)

        self.btn_cancel = QPushButton("إلغاء")
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)

        self.btn_apply = QPushButton("تطبيق الترحيل على الملف")
        self.btn_apply.setProperty("variant", "primary")
        self.btn_apply.setIcon(pro_icons.icon("check", t["on_accent"], 14))
        self.btn_apply.clicked.connect(self._on_apply_clicked)
        footer.addWidget(self.btn_apply)

        root.addLayout(footer)

    # ══════════════════════════════════════════════════════════════
    #  بناء خطة الترحيل وتحديث الجدول
    # ══════════════════════════════════════════════════════════════
    def _rebuild_plan(self):
        threshold = max(0.35, min(0.95, self.spn_similarity.value() / 100.0))
        new_fn = os.path.basename(self.current_file)
        old_fn = self._old_label
        m_stem = self._matched_by_stem
        fp_chg = self._fingerprint_changed
        old_d = self._old_data or {}

        self.plan = run_in_background(
            self,
            "جارٍ مقارنة الإصدارين وبناء خطة الترحيل…",
            lambda: GU.build_update_plan(
                self.entries,
                old_d,
                similarity_threshold=threshold,
                new_file_name=new_fn,
                old_file_name=old_fn,
                matched_by_stem=m_stem,
                fingerprint_changed=fp_chg,
            ),
        )
        self._prune_review_state()
        self._update_header_and_cards()
        self._populate_table()

    def _prune_review_state(self):
        """بعد إعادة بناء الخطة (تغيير عتبة التشابه مثلاً) قد يرتبط السطر الجديد بسطر
        قديم آخر: اعتماد/تعديل أُجري على الربط السابق لا يصحّ أن ينتقل إلى ربط مختلف."""
        pairing = {it.new_index: (it.category, it.old_index)
                   for it in self.plan.items if it.new_index is not None}
        prev = getattr(self, "_pairing", None)
        if prev is not None:
            for idx in list(self.approved_indices):
                if pairing.get(idx) != prev.get(idx) or pairing.get(idx, ("",))[0] != GU.CHANGED:
                    self.approved_indices.discard(idx)
            for idx in list(self.edited_translations):
                if pairing.get(idx) != prev.get(idx):
                    self.edited_translations.pop(idx, None)
        self._pairing = pairing

    def _update_header_and_cards(self):
        p = self.plan
        new_name = p.new_file_name or "الملف الحالي"
        old_name = p.old_file_name or self._old_label or "لا يوجد ملف سابق محدد"

        notes: List[str] = []
        if p.matched_by_stem:
            notes.append("اكتُشف تلقائياً من مجلد إصدار سابق (63-01)")
        elif p.fingerprint_changed:
            notes.append("تغيّرت بصمة الملف عن النسخة السابقة")
        if p.old_saved_at:
            notes.append(f"آخر حفظ: {p.old_saved_at[:16].replace('T', ' ')}")
        extra = f" · ({' — '.join(notes)})" if notes else ""

        if not self._old_data:
            self.lbl_subtitle.setText(
                f"الملف الحالي: \u2066{new_name}\u2069 ({p.new_total:,} سطر) — "
                "لم يُعثر على تقدم تلقائي سابق؛ اختر ملف تقدم (\u2066.gtp_progress\u2069) أو ملف اللعبة القديم المترجم من الأعلى.\u200f"
            )
        else:
            self.lbl_subtitle.setText(
                f"النسخة السابقة: \u2066{old_name}\u2069 ({p.old_total:,} سطر)  ←  "
                f"الإصدار الحالي: \u2066{new_name}\u2069 ({p.new_total:,} سطر){extra}\u200f"
            )

        total_items = max(1, len(p.items))
        self._cards["all"].set_count(len(p.items), subtitle="كل الأسطر المقارنة")
        self._cards[GU.UNCHANGED].set_count(p.unchanged_count, total_items, "تُنقل ترجمتها كما هي")
        self._cards[GU.MOVED].set_count(p.moved_count, total_items, "أُعيدت محاذاتها تلقائياً")
        self._cards[GU.CHANGED].set_count(p.changed_count, total_items, "تُحفظ ترجمتها مع تنبيه مراجعة")
        self._plan_warnings = list(getattr(p, "warnings", None) or [])
        self._cards[GU.ADDED].set_count(p.added_count, total_items, "أسطر جديدة غير مترجمة")
        self._cards[GU.REMOVED].set_count(p.removed_count, total_items, "تُحفظ في ذاكرة الترجمة TM")

        for k, card in self._cards.items():
            card.set_active(k == self._active_category)

        transferable = p.unchanged_count + p.moved_count + p.changed_count
        self.btn_apply.setText(f"تطبيق الترحيل ({transferable:,} سطر)")
        self.btn_apply.setEnabled(bool(self._old_data and (transferable > 0 or p.removed_count > 0)))
        self.btn_approve_all_changed.setEnabled(p.changed_count > 0)
        if p.changed_count == 0:
            self.chk_open_filter.setChecked(False)

    def _set_category_filter(self, category: str):
        self._active_category = category or "all"
        for k, card in self._cards.items():
            card.set_active(k == self._active_category)
        self._populate_table()

    def _populate_table(self):
        t = pro_theme.tok(self._mode)
        q = (self.txt_search.text() or "").strip().lower()
        cat = self._active_category

        cat_colors = {
            GU.UNCHANGED: t["success"],
            GU.MOVED:     t["accent"],
            GU.CHANGED:   t["warning"],
            GU.ADDED:     t["violet"],
            GU.REMOVED:   t["danger"],
        }
        cat_badges = {
            GU.UNCHANGED: "✓ كما هو",
            GU.MOVED:     "⇄ تغيّر موضعه",
            GU.CHANGED:   "⚠ الأصل تغيّر",
            GU.ADDED:     "✦ جديد",
            GU.REMOVED:   "✕ محذوف",
        }
        cat_icons = {
            GU.UNCHANGED: "check-circle",
            GU.MOVED:     "swap",
            GU.CHANGED:   "alert",
            GU.ADDED:     "plus",
            GU.REMOVED:   "trash",
        }

        items: List[GU.DiffItem] = []
        priority = {GU.CHANGED: 0, GU.MOVED: 1, GU.ADDED: 2, GU.REMOVED: 3, GU.UNCHANGED: 4}
        source_items = list(self.plan.items)
        if cat == "all":
            source_items.sort(key=lambda x: (priority.get(x.category, 9), x.new_index if x.new_index is not None else 999999))

        for it in source_items:
            if cat != "all" and it.category != cat:
                continue
            if q:
                tr_txt = self.edited_translations.get(it.new_index, it.old_translation) if it.new_index is not None else it.old_translation
                hay = f"{it.key} {it.old_key} {it.old_source} {it.new_source} {tr_txt} {it.note}".lower()
                if q not in hay:
                    continue
            items.append(it)

        self._filtered_items = items
        MAX_ROWS = 1500
        shown = items[:MAX_ROWS]

        notice = ["⚠ " + w for w in getattr(self, "_plan_warnings", [])]
        if len(items) > MAX_ROWS:
            notice.append(
                f"يُعرض أول {MAX_ROWS:,} سطر من {len(items):,} — استعمل بطاقات الفئات أو البحث "
                "لتضييق القائمة. التطبيق والتقرير يشملان كل الأسطر."
            )
        self.lbl_notice.setText("\n".join(notice))
        self.lbl_notice.setVisible(bool(notice))
        self.lbl_notice.setStyleSheet(
            f"color:{t['warning']}; padding:4px 8px;" if getattr(self, "_plan_warnings", [])
            else f"color:{t['text']}; padding:4px 8px;"
        )

        # أعمدة ResizeToContents تعيد قياس كل الصفوف مع كل setItem في نافذة ظاهرة
        # (1,500 صف ≈ دقائق من التجمّد): ثبّتها أثناء التعبئة ثم أعدها مرة واحدة.
        hh = self.table.horizontalHeader()
        auto_cols = [c for c in range(self.table.columnCount())
                     if hh.sectionResizeMode(c) == QHeaderView.ResizeToContents]
        for c in auto_cols:
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
        hh.setResizeContentsPrecision(60)
        was_blocked = self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        try:
            self.table.clearContents()
            self.table.setRowCount(len(shown))
            for row_idx, it in enumerate(shown):
                fg_hex = cat_colors.get(it.category, t["text"])
                badge_text = cat_badges.get(it.category, it.category)
                ic_name = cat_icons.get(it.category, "circle")
                if it.category == GU.CHANGED and it.new_index in self.approved_indices:
                    badge_text = "✓ اعتُمد"
                    fg_hex = t["success"]
                    ic_name = "check-circle"

                c0 = QTableWidgetItem(badge_text)
                c0.setIcon(pro_icons.icon(ic_name, fg_hex, 13))
                c0.setForeground(QBrush(QColor(fg_hex)))
                c0.setTextAlignment(Qt.AlignCenter)

                if it.new_index is not None and it.old_index is not None and it.new_index != it.old_index:
                    line_str = f"{it.old_index + 1} ← {it.new_index + 1}"
                elif it.new_index is not None:
                    line_str = str(it.new_index + 1)
                elif it.old_index is not None:
                    line_str = f"({it.old_index + 1})"
                else:
                    line_str = "—"
                c1 = QTableWidgetItem(line_str)
                c1.setTextAlignment(Qt.AlignCenter)

                key_str = it.key or it.old_key or "—"
                c2 = QTableWidgetItem("\u200e" + key_str)
                c2.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)

                c3 = QTableWidgetItem("\u200e" + (it.old_source or "—").replace("\n", " ↵ "))
                c3.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                c4 = QTableWidgetItem("\u200e" + (it.new_source or "—").replace("\n", " ↵ "))
                c4.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)

                tr_val = (
                    self.edited_translations.get(it.new_index, it.old_translation)
                    if it.new_index is not None
                    else it.old_translation
                )
                c5 = QTableWidgetItem((tr_val or "—").replace("\n", " ↵ "))

                note_str = it.note or (f"{it.similarity_pct}%" if it.similarity else "—")
                c6 = QTableWidgetItem(note_str)

                for col_i, cell in enumerate((c0, c1, c2, c3, c4, c5, c6)):
                    self.table.setItem(row_idx, col_i, cell)
        finally:
            self.table.blockSignals(was_blocked)
            for c in auto_cols:
                hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
            self.table.setUpdatesEnabled(True)

        if shown:
            # setCurrentCell لا selectRow: الأخيرة تلغي التحديد في الجداول من اليمين لليسار
            # (Qt تحسب العمود من حافة العرض فتحصل على عمود غير صالح).
            self.table.setCurrentCell(0, 0)
            self._on_row_selected(0)
        else:
            self._clear_inspector()

    # ══════════════════════════════════════════════════════════════
    #  لوحة الفحص والمقارنة كلمةً بكلمة
    # ══════════════════════════════════════════════════════════════
    def _clear_inspector(self):
        self._current_item = None
        self.lbl_inspector_title.setText("لا توجد أسطر مطابقة للمرشح الحالي")
        self.lbl_word_diff.setText("—")
        self._updating_editor = True
        self.txt_review_translation.setPlainText("")
        self.txt_review_translation.setEnabled(False)
        self._updating_editor = False
        self.btn_approve_item.setEnabled(False)
        self.btn_jump_row.setEnabled(False)

    def _on_row_selected(self, fallback_row: int = -1):
        row = self.table.currentRow()
        if row < 0:
            sel = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
            if sel:
                row = sel[0].row()
            elif fallback_row >= 0:
                row = fallback_row
        if row < 0 or row >= len(self._filtered_items):
            self._clear_inspector()
            return
        it = self._filtered_items[row]
        self._current_item = it
        t = pro_theme.tok(self._mode)

        loc = f"السطر #{it.new_index + 1}" if it.new_index is not None else f"السطر المحذوف #{(it.old_index or 0) + 1}"
        key_part = f" · المفتاح: \u2066{it.key or it.old_key}\u2069" if (it.key or it.old_key) else ""
        self.lbl_inspector_title.setText(
            f"{loc}{key_part} — {GU.LABELS_AR.get(it.category, it.category)} ({it.note})\u200f"
        )

        if it.old_source and it.new_source:
            diff_html = GU.word_diff_html(
                it.old_source,
                it.new_source,
                ins_color=t["success"],
                del_color=t["danger"],
            )
        elif it.new_source:
            diff_html = GU.word_diff_html("", it.new_source, ins_color=t["success"], del_color=t["danger"])
        else:
            diff_html = GU.word_diff_html(it.old_source, "", ins_color=t["success"], del_color=t["danger"])
        self.lbl_word_diff.setText(diff_html or "—")

        self._updating_editor = True
        try:
            can_edit = it.new_index is not None and it.category in (GU.CHANGED, GU.MOVED, GU.UNCHANGED)
            self.txt_review_translation.setEnabled(can_edit)
            tr_val = (
                self.edited_translations.get(it.new_index, it.old_translation)
                if it.new_index is not None
                else it.old_translation
            )
            self.txt_review_translation.setPlainText(tr_val or "")
        finally:
            self._updating_editor = False

        is_changed = it.category == GU.CHANGED and it.new_index is not None
        self.btn_approve_item.setEnabled(is_changed)
        if is_changed and it.new_index in self.approved_indices:
            self.btn_approve_item.setText("↺ أعده إلى «🔶 تغيّر الأصل»")
        else:
            self.btn_approve_item.setText("✓ اعتمد الترجمة لهذا السطر")

        self.btn_jump_row.setEnabled(it.new_index is not None)

    def _row_of_current_item(self) -> int:
        """صف السطر المعروض في لوحة الفحص — حتى لو لم يكن في الجدول صف «حالي»."""
        it = self._current_item
        row = self.table.currentRow()
        if it is not None and 0 <= row < len(self._filtered_items) and self._filtered_items[row] is it:
            return row
        if it is not None:
            for r, cand in enumerate(self._filtered_items[: self.table.rowCount()]):
                if cand is it:
                    return r
        return -1

    def _on_review_translation_edited(self):
        if self._updating_editor or self._current_item is None:
            return
        idx = self._current_item.new_index
        if idx is None:
            return
        new_tr = self.txt_review_translation.toPlainText()
        self.edited_translations[idx] = new_tr
        row = self._row_of_current_item()
        if 0 <= row < self.table.rowCount():
            cell = self.table.item(row, 5)
            if cell is not None:
                cell.setText((new_tr or "—").replace("\n", " ↵ "))

    def _toggle_approve_current(self):
        if self._current_item is None or self._current_item.new_index is None:
            return
        idx = self._current_item.new_index
        if idx in self.approved_indices:
            self.approved_indices.remove(idx)
        else:
            self.approved_indices.add(idx)
        row = self._row_of_current_item()
        self._on_row_selected(row)
        if 0 <= row < self.table.rowCount():
            t = pro_theme.tok(self._mode)
            cell = self.table.item(row, 0)
            if cell is not None:
                if idx in self.approved_indices:
                    cell.setText("✓ اعتُمد")
                    cell.setForeground(QBrush(QColor(t["success"])))
                    cell.setIcon(pro_icons.icon("check-circle", t["success"], 13))
                else:
                    cell.setText("⚠ الأصل تغيّر")
                    cell.setForeground(QBrush(QColor(t["warning"])))
                    cell.setIcon(pro_icons.icon("alert", t["warning"], 13))

    def _approve_all_changed(self):
        for it in self.plan.items:
            if it.category == GU.CHANGED and it.new_index is not None:
                self.approved_indices.add(it.new_index)
        self._populate_table()

    def _jump_to_current(self):
        if self._current_item and self._current_item.new_index is not None:
            self.jumpRequested.emit(self._current_item.new_index)

    def _on_row_double_clicked(self, row: int, _col: int):
        if 0 <= row < len(self._filtered_items):
            it = self._filtered_items[row]
            if it.new_index is not None:
                self.jumpRequested.emit(it.new_index)

    # ══════════════════════════════════════════════════════════════
    #  اختيار ملف تقدم أو ملف لعبة قديم وتصدير التقرير
    # ══════════════════════════════════════════════════════════════
    def _on_pick_progress_file(self):
        from utils.progress_store import ProgressStore
        start_dir = os.path.dirname(self.current_file) if self.current_file else ""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "اختر ملف تقدم سابق (.gtp_progress)",
            start_dir,
            "ملف تقدم الترجمة (*.gtp_progress *.json);;كل الملفات (*.*)",
        )
        if not path:
            return
        data = ProgressStore.read_file(path)
        if not data:
            QMessageBox.warning(
                self,
                "ملف غير صالح",
                "الملف المختار ليس ملف تقدم صالحاً (.gtp_progress).",
            )
            return
        self._old_data = data
        self._old_label = os.path.basename(data.get("file") or path)
        self._matched_by_stem = False
        self._fingerprint_changed = True
        self.approved_indices.clear()
        self.edited_translations.clear()
        self._rebuild_plan()

    def _on_pick_old_game_file(self):
        start_dir = os.path.dirname(self.current_file) if self.current_file else ""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "اختر ملف اللعبة القديم المترجم",
            start_dir,
            "كل الملفات المدعومة (*.*)",
        )
        if not path:
            return
        old_entries = self._load_entries_from_path(path)
        if old_entries is None and not isinstance(self._old_data, dict):
            QMessageBox.warning(
                self,
                "تعذّر قراءة الملف القديم",
                "لم يتمكّن البرنامج من استخراج نصوص مترجمة من الملف المختار.",
            )
            return
        if old_entries is not None:
            self._old_data = old_entries
        self._old_label = os.path.basename(path)
        self._matched_by_stem = False
        self._fingerprint_changed = True
        self.approved_indices.clear()
        self.edited_translations.clear()
        self._rebuild_plan()

    def _load_entries_from_path(self, path: str) -> Optional[List[Dict[str, Any]]]:
        if self._load_old_file_cb is not None:
            try:
                res = self._load_old_file_cb(path)
                if res:
                    return res
            except Exception:
                _swallowed()
        try:
            from utils.progress_store import ProgressStore
            store = ProgressStore()
            rec = store.find(path)
            if rec is not None and rec.data.get("translations"):
                self._old_data = rec.data
                return None
        except Exception:
            _swallowed()

        try:
            from file_handlers import handler_for_path
            handler = handler_for_path(path)
            if handler is not None:
                loaded = handler.load(path)
                entries = loaded[0] if isinstance(loaded, tuple) else loaded
                if isinstance(entries, list):
                    return entries
        except Exception:
            _swallowed()
        return None

    def _export_report(self):
        base = os.path.splitext(os.path.basename(self.current_file or "game"))[0]
        default_name = f"{base}_update_report.md"
        if self.current_file:
            default_name = os.path.join(os.path.dirname(self.current_file), default_name)
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "تصدير تقرير تحديث اللعبة",
            default_name,
            "تقرير Markdown (*.md);;جدول CSV (*.csv);;بيانات JSON (*.json)",
        )
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        if ext == ".csv" or "CSV" in selected_filter:
            content = self.plan.to_csv()
        elif ext == ".json" or "JSON" in selected_filter:
            content = self.plan.to_json()
        else:
            content = self.plan.to_markdown()
        try:
            with open(path, "w", encoding="utf-8-sig" if ext == ".csv" else "utf-8") as fh:
                fh.write(content)
        except OSError as exc:
            from utils import errors
            errors.save_failed("تقرير تحديث اللعبة", path, exc, self)

    def _on_apply_clicked(self):
        self.applied_result = {
            "plan": self.plan,
            "mark_changed": self.chk_mark_changed.isChecked(),
            "save_removed_to_tm": self.chk_save_removed_tm.isChecked(),
            "open_changed_filter": self.chk_open_filter.isChecked() and self.plan.changed_count > 0,
            "approved_indices": set(self.approved_indices),
            "edited_translations": dict(self.edited_translations),
        }
        self.accept()

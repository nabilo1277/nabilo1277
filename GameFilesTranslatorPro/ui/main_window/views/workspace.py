#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""workspace — extracted from MainWindow without changing behaviour."""



from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton, QTextEdit, QGroupBox, QTableView,
    QAbstractItemView, QHeaderView,
)
from PySide6.QtCore import (
    Qt, QTimer,
)
from PySide6.QtGui import (
    QFont,
)


from ui.modern import (
    AnimatedProgressBar
)



from ui.bundle_panel import BundlePanel
from ui.folder_project_panel import FolderProjectPanel

# ── ثيم داكن (QSS) ────────────────────────────────────────────────

from ..model import EntriesModel, status_column_width
from ..delegates import (
    SyntaxDelegate, GameTextHighlighter, InlineEditDelegate, KeyHighlightDelegate,
)


def _build_main_splitter(window, parent_layout):
    mw = window
    splitter = QSplitter(Qt.Horizontal)

    # ── الجدول الافتراضي (يسار) ──────────────────────────────
    mw.table = QTableView()
    mw.table.setModel(mw.entries_model)
    mw.table.setSelectionBehavior(QAbstractItemView.SelectRows)
    mw.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    mw.table.setAlternatingRowColors(True)
    mw.table.setSortingEnabled(False)
    mw.table.setShowGrid(False)
    mw.table.setWordWrap(False)
    mw.table.verticalHeader().setVisible(False)
    mw.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
    mw.table.verticalHeader().setDefaultSectionSize(24)   # 22px كانت كثيفة جداً
    mw.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    mw.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    hh = mw.table.horizontalHeader()
    hh.setStretchLastSection(False)
    hh.setSectionResizeMode(0, QHeaderView.Fixed)
    hh.setSectionResizeMode(1, QHeaderView.Interactive)
    hh.setSectionResizeMode(2, QHeaderView.Interactive)
    hh.setSectionResizeMode(3, QHeaderView.Stretch)
    hh.setSectionResizeMode(4, QHeaderView.Fixed)
    hh.setMinimumSectionSize(48)
    # عرض عمود الأرقام يتكيف مع عدد السطور
    mw.table.setColumnWidth(0, 60)
    mw.table.setColumnWidth(1, 180)
    mw.table.setColumnWidth(2, 350)
    # عرض عمود الحالة يُحسب من أوسع شارة بدل رقم ثابت (كان 45 ثم 56)
    mw.table.setColumnWidth(4, status_column_width(
        mw.table, (b[0] for b in EntriesModel.BADGES.values()),
        pad=8, minimum=56))
    from ..table_columns import TableColumnHelper
    mw._col_layout_helper = TableColumnHelper(mw.table, mw, default_key_w=180)
    mw._col_layout_helper.apply()
    mw.table.setMouseTracking(True)
    mw.table.setToolTipDuration(8000)
    mw.table.setStyleSheet("""
        QTableView {
            background-color: #171e2b;
            alternate-background-color: #1b2433;
            border: 1px solid #2a3548;
            color: #e0e0e0;
            gridline-color: #2d3139;
            outline: none;
        }
        QTableView::item { padding: 2px 4px; }
        QTableView::item:selected {
            background-color: #24457a;
            color: #fff;
        }
        QTableView::item:hover { background-color: #222c3d; }
        QHeaderView::section {
            background-color: #131a26;
            color: #a2abbd;
            border: none;
            border-right: 1px solid #2a3548;
            border-bottom: 1px solid #2a3548;
            padding: 4px 6px;
            font-weight: bold;
            font-size: 9pt;
        }
    """)
    mw.table.selectionModel().selectionChanged.connect(mw._on_select)
    mw.table.doubleClicked.connect(mw._on_double_click)
    mw.table.setContextMenuPolicy(Qt.CustomContextMenu)
    mw.table.customContextMenuRequested.connect(mw._show_context_menu)

    # ── Highlighting على عمود Key (1) و Original (2) ────────
    mw._key_delegate = KeyHighlightDelegate(mw.table)
    mw.table.setItemDelegateForColumn(1, mw._key_delegate)
    mw._syntax_delegate = SyntaxDelegate(mw.table)
    mw.table.setItemDelegateForColumn(2, mw._syntax_delegate)

    # ── Inline Edit Delegate على عمود Translation (3) ────────
    # يدعم Syntax Highlighting + Inline Editing معاً
    mw._inline_delegate = InlineEditDelegate(mw.table, mw.entries, mw)
    mw._inline_delegate.committed.connect(mw._on_inline_committed)
    mw.table.setItemDelegateForColumn(3, mw._inline_delegate)
    mw._apply_table_wrap(bool(mw.config.get("table_wrap", False)), save=False)
    splitter.addWidget(mw.table)

    # ── Edit Translation (يمين) ───────────────────────────────
    edit_panel = QGroupBox("Edit Translation")
    edit_panel.setMinimumWidth(320)
    edit_panel.setStyleSheet(
        "QGroupBox { border:1px solid #3a3f4b; border-radius:6px; margin-top:8px; padding-top:6px; }"
        "QGroupBox::title { subcontrol-origin:margin; left:10px; color:#89b4fa; padding:0 4px; }")
    ep_layout = QVBoxLayout(edit_panel)
    ep_layout.setSpacing(8)

    lbl_orig = QLabel("Original:")
    lbl_orig.setStyleSheet("color: #89b4fa; font-weight: bold; font-size:9pt;")
    ep_layout.addWidget(lbl_orig)

    mw.txt_original = QTextEdit()
    mw.txt_original.setReadOnly(True)
    mw.txt_original.setMinimumHeight(70)
    mw.txt_original.setLayoutDirection(Qt.LeftToRight)
    mw.txt_original.setStyleSheet(
        "QTextEdit { background:#0d1117; color:#e6edf3; border:1px solid #30363d;"
        " border-radius:6px; padding:8px; selection-background-color:#264f78; font-size:10pt; }")
    mw.txt_original.setFont(QFont("Consolas", 10))
    mw._orig_highlighter = GameTextHighlighter(mw.txt_original.document())
    ep_layout.addWidget(mw.txt_original, 1)

    lbl_trans = QLabel("Translation:")
    lbl_trans.setStyleSheet("color: #89b4fa; font-weight: bold; font-size:9pt;")
    ep_layout.addWidget(lbl_trans)

    mw.txt_translated = QTextEdit()
    mw.txt_translated.setMinimumHeight(80)
    mw.txt_translated.setLayoutDirection(Qt.LeftToRight)
    mw.txt_translated.setStyleSheet(
        "QTextEdit { background:#0d1117; color:#e6edf3; border:1px solid #30363d;"
        " border-radius:6px; padding:8px; selection-background-color:#264f78; font-size:10pt; }")
    mw.txt_translated.setFont(QFont("Consolas", 10))
    mw.txt_translated.setAcceptRichText(False)
    mw._trans_highlighter = GameTextHighlighter(mw.txt_translated.document())
    ep_layout.addWidget(mw.txt_translated, 1)

    mw.lbl_chars = QLabel("")
    mw.lbl_chars.setTextFormat(Qt.RichText)
    mw.lbl_chars.setStyleSheet("font-size:8.5pt; background:transparent;")
    mw.lbl_chars.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    ep_layout.addWidget(mw.lbl_chars)

    mw.lbl_nl_hint = QLabel("")
    mw.lbl_nl_hint.setObjectName("lbl_hint")
    mw.lbl_nl_hint.setStyleSheet("color:#f39c12; font-size:8pt; background:#1a1d24; border-radius:4px; padding:4px;")
    mw.lbl_nl_hint.setWordWrap(True)
    ep_layout.addWidget(mw.lbl_nl_hint)

    # ── Row 1: Apply, Translate This, Restore ─────────────────
    btn_row1 = QHBoxLayout()
    btn_row1.setSpacing(4)

    mw.btn_apply = QPushButton("Apply")
    mw.btn_apply.setObjectName("btn_apply")
    mw.btn_apply.setStyleSheet(
        "background:#1a5c2e; color:#fff; border:1px solid #2ecc71; "
        "border-radius:4px; padding:5px 12px; font-weight:bold;")
    mw.btn_apply.clicked.connect(mw._apply_edit)
    btn_row1.addWidget(mw.btn_apply)

    mw.btn_translate_this = QPushButton("Translate")
    mw.btn_translate_this.setObjectName("btn_translate_this")
    mw.btn_translate_this.setStyleSheet(
        "background:#1a3c5c; color:#fff; border:1px solid #3498db; "
        "border-radius:4px; padding:5px 12px;")
    mw.btn_translate_this.clicked.connect(mw._translate_selected)
    btn_row1.addWidget(mw.btn_translate_this)

    mw.btn_restore = QPushButton("Restore")
    mw.btn_restore.setObjectName("btn_restore")
    mw.btn_restore.setStyleSheet(
        "background:#4a3000; color:#f39c12; border:1px solid #f39c12; "
        "border-radius:4px; padding:5px 12px;")
    mw.btn_restore.clicked.connect(mw._restore_original)
    btn_row1.addWidget(mw.btn_restore)

    ep_layout.addLayout(btn_row1)

    # ── Row 2: Skip ───────────────────────────────────────────
    mw.btn_skip = QPushButton("⏭ Skip Entry")
    mw.btn_skip.setStyleSheet(
        "background:#252b35; color:#ccc; border:1px solid #3a3f4b; "
        "border-radius:4px; padding:5px 12px;")
    mw.btn_skip.clicked.connect(mw._skip_entry)
    ep_layout.addWidget(mw.btn_skip)

    splitter.addWidget(edit_panel)
    mw._editor_panel = edit_panel
    splitter.setStretchFactor(0, 1)
    splitter.setStretchFactor(1, 0)

    # ── لوحة محتويات حزم Unity (يسار، مخفية حتى تُفتح حزمة) ─────
    mw.bundle_panel = BundlePanel()
    mw.bundle_panel.setVisible(False)
    mw.bundle_panel.assetsSelected.connect(mw._on_bundle_assets_selected)
    mw.bundle_panel.genericToggled.connect(mw._on_bundle_generic_toggled)
    mw.bundle_panel.fontsRequested.connect(mw._on_bundle_fonts_requested)
    splitter.insertWidget(0, mw.bundle_panel)
    splitter.setStretchFactor(0, 0)
    splitter.setCollapsible(0, True)

    # ── لوحة المشروع متعدد الملفات (يسار، مخفية حتى يُفتح مجلد) ──
    mw.folder_project = None
    mw.folder_panel = FolderProjectPanel(mw)
    mw.folder_panel.setVisible(False)
    mw.folder_panel.fileRequested.connect(mw._on_folder_file_requested)
    mw.folder_panel.searchRequested.connect(lambda: mw._show_folder_search(0))
    mw.folder_panel.consistencyRequested.connect(lambda: mw._show_folder_search(1))
    mw.folder_panel.closedRequested.connect(mw._close_folder_project)
    splitter.insertWidget(0, mw.folder_panel)
    splitter.setStretchFactor(0, 0)
    splitter.setCollapsible(0, True)

    mw._main_splitter = splitter
    mw._bundle_timer = QTimer(mw)
    mw._bundle_timer.setSingleShot(True)
    mw._bundle_timer.setInterval(400)
    mw._bundle_timer.timeout.connect(mw._refresh_bundle_progress)

    parent_layout.addWidget(splitter, 1)

def _build_progress_bar(window, parent_layout):
    mw = window
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)

    mw.progress_bar = AnimatedProgressBar()
    mw.progress_bar.setRange(0, 100)
    mw.progress_bar.setValue(0)
    mw.progress_bar.setFixedHeight(18)
    row.addWidget(mw.progress_bar)

    mw.lbl_counter = QLabel("")
    mw.lbl_counter.setObjectName("lbl_counter")
    mw.lbl_counter.setStyleSheet("color:#2ecc71; font-size:9pt; font-weight:bold;")
    mw.lbl_counter.setMinimumWidth(150)   # كان fixedWidth(220) فيُقصّ النص
    mw.lbl_counter.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    row.addWidget(mw.lbl_counter)

    parent_layout.addLayout(row)

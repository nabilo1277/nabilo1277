#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""search — extracted from MainWindow without changing behaviour."""



from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QFrame, QSpinBox, QCheckBox, QMenu, QToolButton, QWidgetAction,
)
from PySide6.QtCore import (
    Qt,
)
from PySide6.QtGui import (
    QFont,
)






# ── ثيم داكن (QSS) ────────────────────────────────────────────────



def _build_search_bar(window, parent_layout):
    """
    صفٌّ واحد (46px) بدل صفّين (78px):
      🔍 Search · ✕ · Filter · Lines · Batch · ▶ Translate Selected · ⏭ Skip ▾ · ⚙ View ▾
    الأدوات الثانوية (Skip by value/key، No Key، Key column، Fill Duplicates)
    انتقلت إلى قائمتين منبثقتين بنفس نمط شريط الأدوات، فتوفّرت ~32px طولياً
    لكل ملف، وبقيت كل الودجات الأصلية بنفس الأسماء (فباقي الكود لا يتغيّر).
    """
    mw = window
    bar = QWidget()
    bar.setFixedHeight(46)
    bar.setStyleSheet(
        "QWidget { background: #16191f; border-radius: 6px; border:1px solid #2d3139; }")
    mw._filter_bar = bar
    row = QHBoxLayout(bar)
    row.setContentsMargins(8, 4, 8, 4)
    row.setSpacing(6)

    def vsep():
        s = QFrame()
        s.setFrameShape(QFrame.VLine)
        s.setFixedHeight(24)
        s.setStyleSheet("color:#3a3f4b; margin:0 4px;")
        row.addWidget(s)

    # ── Search ────────────────────────────────────────────────
    lbl_search = QLabel("🔍")
    lbl_search.setStyleSheet("font-size: 12pt; background: transparent; color:#89b4fa;")
    row.addWidget(lbl_search)

    mw.txt_search = QLineEdit()
    mw.txt_search.setPlaceholderText("Search key or text…")
    mw.txt_search.setFixedWidth(210)
    mw.txt_search.setFixedHeight(30)
    mw.txt_search.setStyleSheet(
        "background:#1a1d24; border:1px solid #3a3f4b; "
        "border-radius:4px; color:#e0e0e0; padding:0 6px; font-size:9pt;")
    mw.txt_search.setToolTip("ابحث في المفتاح والنص الأصلي والترجمة / Search key, source and translation")
    mw.txt_search.textChanged.connect(mw._on_search_changed)
    row.addWidget(mw.txt_search)

    btn_clear = QPushButton("✕")
    mw._icon_button(btn_clear, 30, 26,
                      "padding:0; font-size:10pt; background:#252b35; "
                      "border:1px solid #3a3f4b; border-radius:4px; color:#aaa;")
    btn_clear.setToolTip("تفريغ البحث")
    def _clear_search():
        mw.txt_search.clear()
        mw._search_timer.stop()
        mw._search_entries()
    btn_clear.clicked.connect(_clear_search)
    row.addWidget(btn_clear)

    vsep()

    # ── Filter ────────────────────────────────────────────────
    mw.cmb_filter = QComboBox()
    mw.cmb_filter.setFixedHeight(30)
    mw.cmb_filter.setMinimumWidth(150)
    mw.cmb_filter.setFont(QFont("Segoe UI", 9))
    mw.cmb_filter.setStyleSheet("""
        QComboBox {
            background: #1a1d24;
            border: 1px solid #3a3f4b;
            border-radius: 4px;
            color: #e0e0e0;
            padding: 0 6px;
            font-size: 9pt;
        }
        QComboBox:hover { border-color: #3498db; }
        QComboBox::drop-down { border: none; width: 18px; }
        QComboBox QAbstractItemView {
            background: #1e2229;
            color: #e0e0e0;
            border: 1px solid #3a3f4b;
            selection-background-color: #1e4a74;
            outline: none;
            font-size: 9pt;
        }
    """)
    # التسميات إنجليزية والتلميحات عربية — قاعدة اللغة الموحّدة
    # (الأوامر/العناصر = English، الشرح = عربي)
    _FILTERS = [
        ("🔍 All rows",            "عرض كل الأسطر"),
        ("⬜ Untranslated",        "الأسطر غير المترجمة فقط"),
        ("✅ Translated",          "الأسطر المترجمة فقط"),
        ("🔶 Fuzzy",               "مطابقات تقريبية من ذاكرة الترجمة — تحتاج مراجعة"),
        ("❌ Errors",              "الأسطر التي فشلت ترجمتها"),
        ("⏭️ Skipped",             "الأسطر المتخطّاة"),
        ("⏳ In progress",         "الأسطر قيد الترجمة الآن"),
        ("📏 Longer than 50",      "أسطر أطول من 50 حرفاً (قد تُقصّ داخل اللعبة)"),
        ("📏 Longer than 100",     "أسطر أطول من 100 حرف"),
        ("🔇 Tags only",           "أسطر فيها وسوم فقط"),
        ("📝 Needs review",        "أسطر تحتاج مراجعة بشرية"),
        ("📋 Pasted",              "أسطر لُصقت يدوياً"),
        ("🧠 من ذاكرة الترجمة",      "أسطر جاءت من ذاكرة الترجمة"),
        ("🔢 Numbers only",        "أسطر فيها أرقام فقط"),
    ]
    for label, tip in _FILTERS:
        mw.cmb_filter.addItem(label)
        mw.cmb_filter.setItemData(mw.cmb_filter.count() - 1, tip, Qt.ToolTipRole)
    mw.cmb_filter.setToolTip("فلتر الأسطر المعروضة / Row filter")
    mw.cmb_filter.currentIndexChanged.connect(mw._on_filter_changed)
    row.addWidget(mw.cmb_filter)

    vsep()

    # ── Lines ─────────────────────────────────────────────────
    lbl_lines = QLabel("Lines:")
    lbl_lines.setStyleSheet("color:#aaa; font-size:9pt; background:transparent;")
    lbl_lines.setToolTip("نطاق الأسطر المطلوب ترجمته")
    row.addWidget(lbl_lines)

    mw.spn_start = QSpinBox()
    mw.spn_start.setRange(1, 999999); mw.spn_start.setValue(1)
    mw.spn_start.setFixedSize(66, 30)
    mw.spn_start.setStyleSheet(
        "background:#1a1d24; border:1px solid #3a3f4b; "
        "border-radius:4px; color:#e0e0e0; padding:0 4px; font-size:9pt;")
    mw.spn_start.setToolTip("من السطر")
    row.addWidget(mw.spn_start)

    lbl_arrow = QLabel("→")
    lbl_arrow.setStyleSheet("color:#aaa; background:transparent; font-size:10pt;")
    row.addWidget(lbl_arrow)

    mw.spn_end = QSpinBox()
    mw.spn_end.setRange(0, 999999); mw.spn_end.setValue(0)
    mw.spn_end.setFixedSize(66, 30)
    mw.spn_end.setStyleSheet(
        "background:#1a1d24; border:1px solid #3a3f4b; "
        "border-radius:4px; color:#e0e0e0; padding:0 4px; font-size:9pt;")
    mw.spn_end.setToolTip("إلى السطر (0 = الكل)")
    row.addWidget(mw.spn_end)

    vsep()

    # ── Batch ─────────────────────────────────────────────────
    lbl_batch = QLabel("Batch:")
    lbl_batch.setStyleSheet("color:#aaa; font-size:9pt; background:transparent;")
    row.addWidget(lbl_batch)

    mw.spn_batch = QSpinBox()
    mw.spn_batch.setRange(1, 500)
    mw.spn_batch.setValue(50)
    mw.spn_batch.setFixedSize(66, 30)
    mw.spn_batch.setStyleSheet(
        "background:#1a1d24; border:1px solid #3a3f4b; "
        "border-radius:4px; color:#e0e0e0; padding:0 4px; font-size:9pt;")
    mw.spn_batch.setToolTip(
        "عدد السطور في كل دفعة ترجمة\n"
        "صغير (1-10)  = أبطأ لكن أدق — مناسب لـ LM Studio\n"
        "كبير (50-100) = أسرع — مناسب لـ Google/OpenAI")
    mw.spn_batch.valueChanged.connect(mw._on_batch_size_changed)
    row.addWidget(mw.spn_batch)

    vsep()

    # ── الفعل الأساسي لهذا الشريط ─────────────────────────────
    mw.btn_translate_sel = QPushButton("▶ Translate Selected")
    mw.btn_translate_sel.setFixedHeight(30)
    mw.btn_translate_sel.setStyleSheet(
        "background:#1a3c5c; color:#fff; border:1px solid #3498db;"
        "padding:0 12px; font-size:9pt; border-radius:4px;")
    mw.btn_translate_sel.setToolTip("ترجمة الأسطر المحدّدة (Ctrl+Shift+T)")
    mw.btn_translate_sel.clicked.connect(mw._translate_selected_rows)
    row.addWidget(mw.btn_translate_sel)

    row.addStretch()

    # ── ⏭ Skip ▾ — كان صفّاً كاملاً منفصلاً ───────────────────
    mw.btn_skip_menu = QToolButton()
    mw.btn_skip_menu.setText("⏭ Skip")
    mw.btn_skip_menu.setToolButtonStyle(Qt.ToolButtonTextOnly)
    mw.btn_skip_menu.setFixedHeight(30)
    mw.btn_skip_menu.setPopupMode(QToolButton.InstantPopup)
    mw.btn_skip_menu.setStyleSheet(
        "QToolButton { background:#2a1a5c; color:#ccc; border:1px solid #7b68ee;"
        " border-radius:4px; padding:0 10px; font-size:9pt; }"
        "QToolButton::menu-indicator { image:none; width:0; }")
    mw.btn_skip_menu.setToolTip("تخطّي أسطر حسب بادئة القيمة أو المفتاح")
    skip_menu = QMenu(mw.btn_skip_menu)
    mw.btn_skip_menu.setMenu(skip_menu)

    panel = QWidget()
    pl = QVBoxLayout(panel)
    pl.setContentsMargins(10, 8, 10, 10)
    pl.setSpacing(6)

    pl.addWidget(QLabel("Skip rows whose VALUE starts with:"))
    row_v = QHBoxLayout(); row_v.setSpacing(4)
    mw.txt_skip_prefix = QLineEdit()
    mw.txt_skip_prefix.setPlaceholderText("e.g. <, #, /")
    mw.txt_skip_prefix.setFixedHeight(28)
    mw.txt_skip_prefix.setMinimumWidth(150)
    mw.txt_skip_prefix.setFont(QFont("Consolas", 9))
    mw.txt_skip_prefix.setToolTip("تخطّي أي سطر تبدأ قيمته بهذه البادئة (Enter للتطبيق)")
    mw.txt_skip_prefix.returnPressed.connect(mw._skip_by_prefix)
    row_v.addWidget(mw.txt_skip_prefix)
    btn_skip_pfx = QPushButton("Skip")
    btn_skip_pfx.setFixedHeight(28)
    btn_skip_pfx.setStyleSheet(
        "background:#2a1a5c; color:#ccc; border:1px solid #7b68ee;"
        "padding:0 10px; font-size:9pt; border-radius:4px;")
    btn_skip_pfx.setToolTip("تطبيق تخطّي القيمة")
    btn_skip_pfx.clicked.connect(mw._skip_by_prefix)
    row_v.addWidget(btn_skip_pfx)
    pl.addLayout(row_v)
    mw.btn_skip_pfx = btn_skip_pfx

    pl.addWidget(QLabel("Skip rows whose KEY starts with:"))
    row_k = QHBoxLayout(); row_k.setSpacing(4)
    mw.txt_skip_key = QLineEdit()
    mw.txt_skip_key.setPlaceholderText("e.g. ui_, sys.")
    mw.txt_skip_key.setFixedHeight(28)
    mw.txt_skip_key.setMinimumWidth(150)
    mw.txt_skip_key.setFont(QFont("Consolas", 9))
    mw.txt_skip_key.setToolTip("تخطّي أي سطر يبدأ مفتاحه بهذه البادئة (Enter للتطبيق)")
    mw.txt_skip_key.returnPressed.connect(mw._skip_by_key)
    row_k.addWidget(mw.txt_skip_key)
    btn_skip_key = QPushButton("Skip")
    btn_skip_key.setFixedHeight(28)
    btn_skip_key.setStyleSheet(
        "background:#3a1a00; color:#ccc; border:1px solid #e67e22;"
        "padding:0 10px; font-size:9pt; border-radius:4px;")
    btn_skip_key.setToolTip("تطبيق تخطّي المفتاح")
    btn_skip_key.clicked.connect(mw._skip_by_key)
    row_k.addWidget(btn_skip_key)
    pl.addLayout(row_k)
    mw.btn_skip_key = btn_skip_key

    wa = QWidgetAction(skip_menu)
    wa.setText("Skip by value / key")
    wa.setDefaultWidget(panel)
    skip_menu.addAction(wa)
    row.addWidget(mw.btn_skip_menu)

    # ── ⚙ View ▾ — No Key / Key column / Fill Duplicates ──────
    mw.btn_view_menu = QToolButton()
    mw.btn_view_menu.setText("⚙ View")
    mw.btn_view_menu.setToolButtonStyle(Qt.ToolButtonTextOnly)
    mw.btn_view_menu.setFixedHeight(30)
    mw.btn_view_menu.setPopupMode(QToolButton.InstantPopup)
    mw.btn_view_menu.setStyleSheet(
        "QToolButton { background:#252b35; color:#e0e0e0; border:1px solid #3a3f4b;"
        " border-radius:4px; padding:0 10px; font-size:9pt; }"
        "QToolButton::menu-indicator { image:none; width:0; }")
    mw.btn_view_menu.setToolTip("خيارات العرض والأدوات المساعدة")
    view_menu = QMenu(mw.btn_view_menu)
    mw.btn_view_menu.setMenu(view_menu)

    mw.chk_no_key_mode = QCheckBox("No-key mode (plain text files)")
    mw.chk_no_key_mode.setChecked(mw.config.get("no_key_mode", False))
    mw.chk_no_key_mode.setStyleSheet("font-size:9pt; color:#f39c12; font-weight:bold;")
    mw.chk_no_key_mode.setToolTip(
        "وضع بدون Key — لملفات plain text مثل UE4 locres\n"
        "يقرأ كل سطر كقيمة كاملة بدون تقسيم key/value\n"
        "يُطبَّق تلقائياً على كل الملفات التي تفتحها\n"
        "الحالة تُحفظ عند إغلاق البرنامج")
    mw.chk_no_key_mode.stateChanged.connect(mw._toggle_no_key_mode)
    mw._add_widget_to_menu(view_menu, mw.chk_no_key_mode)

    mw.chk_show_key = QCheckBox("Show the Key column")
    mw.chk_show_key.setChecked(True)
    mw.chk_show_key.setStyleSheet("font-size:9pt; color:#89b4fa; font-weight:bold;")
    mw.chk_show_key.setToolTip("عرض/إخفاء عمود المفتاح في الجدول")
    mw.chk_show_key.stateChanged.connect(mw._toggle_key_column)
    mw._add_widget_to_menu(view_menu, mw.chk_show_key)

    mw.chk_wrap = QCheckBox("Wrap long lines (2 rows)")
    mw.chk_wrap.setChecked(bool(mw.config.get("table_wrap", False)))
    mw.chk_wrap.setStyleSheet("font-size:9pt; color:#a6e3a1; font-weight:bold;")
    mw.chk_wrap.setToolTip(
        "يعرض نص السطر على سطرين بدل قطعه عند حد الخلية\n"
        "يزيد ارتفاع الصف ويقلّل عدد الأسطر الظاهرة — الحالة تُحفظ")
    mw.chk_wrap.stateChanged.connect(
        lambda *_: mw._apply_table_wrap(mw.chk_wrap.isChecked()))
    mw._add_widget_to_menu(view_menu, mw.chk_wrap)

    view_menu.addSeparator()
    view_menu.addAction("⚡ Fill Duplicates", mw._fill_duplicates)
    view_menu.addAction("🔍 Find && Replace…", mw._show_find_replace)   # && لعرض «&»

    row.addWidget(mw.btn_view_menu)

    mw._no_clip(mw.btn_translate_sel, mw.btn_skip_menu, mw.btn_view_menu)
    parent_layout.addWidget(bar)

def _add_widget_to_menu(menu, widget, label=None):
    """يضع ودجتاً موجوداً داخل قائمة منبثقة (نفس نمط شريط الأدوات)."""
    widget.setStyleSheet(widget.styleSheet() + " QCheckBox { padding:6px 12px; }")
    widget.setMinimumWidth(240)
    wa = QWidgetAction(menu)
    wa.setText(label or widget.text())
    wa.setDefaultWidget(widget)
    menu.addAction(wa)
    return wa

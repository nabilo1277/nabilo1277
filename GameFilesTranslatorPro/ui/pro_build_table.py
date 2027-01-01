#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مزيج بناء الجدول ولوحة التحرير والقوائم لواجهة المحترف."""

from utils.errors import swallowed as _swallowed

import weakref

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QLabel,
    QPushButton,
    QLineEdit,
    QTextEdit,
    QCheckBox,
    QFrame,
    QMenu,
    QToolButton,
    QWidgetAction,
    QSizePolicy,
    QApplication,
)
from ui.modern import PulseDot
from ui import pro_theme as T
from ui.pro_icons import icon as _icon, pixmap as _pixmap
from ui.pro_common import _ThemeState
from ui.pro_delegates import ProHighlighter
from ui.pro_widgets import ProDropOverlay, ProToastManager, _MenuPolisher, _ThemeController


class ProTableBuildMixin:
    """بناء جدول الأسطر ولوحة التحرير والقائمة الرئيسية."""

    def _build_table_header(self):
        bar = QFrame()
        bar.setObjectName("CardHeader")
        bar.setFixedHeight(56)
        self._filter_bar = bar
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(8)

        # البحث مع أيقونة داخل الحقل
        self.txt_search = QLineEdit()
        self.txt_search.setObjectName("SearchField")
        self.txt_search.setPlaceholderText("\u202bابحث في الجدول… (Ctrl+F)\u202c")
        self.txt_search.setToolTip("ابحث في المفتاح أو النص الأصلي أو الترجمة (Ctrl+F)")
        self.txt_search.setFixedHeight(34)
        self.txt_search.setMinimumWidth(215)
        self.txt_search.setMaximumWidth(380)
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setAlignment(Qt.AlignLeft | Qt.AlignVCenter | Qt.AlignAbsolute)
        self.txt_search.setToolTip("ابحث في المفتاح والنص الأصلي والترجمة")
        self.txt_search.textChanged.connect(self._on_search_changed)
        sic = QLabel(self.txt_search)
        sic.setPixmap(_pixmap("search", _ThemeState.t("text3"), 15))
        sic.setFixedSize(15, 15)
        sic.move(11, 10)
        sic.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._search_icon = sic
        h.addWidget(self.txt_search, 3)

        # شريحة المرشح الحالي
        self._chip_filter = QPushButton("")
        self._chip_filter.setProperty("variant", "chip")
        self._chip_filter.setCursor(Qt.PointingHandCursor)
        self._chip_filter.setToolTip("إلغاء المرشح وعرض كل الأسطر")
        self._ic(self._chip_filter, "x", "accent", 12)
        self._chip_filter.setLayoutDirection(Qt.RightToLeft)
        self._chip_filter.setFixedHeight(28)
        self._chip_filter.setStyleSheet("")
        self._chip_filter.clicked.connect(lambda: self._on_nav_filter("all"))
        self._chip_filter.setVisible(False)
        self._chip_filter.setMinimumWidth(30)
        self._chip_filter.setMaximumWidth(220)
        h.addWidget(self._chip_filter)

        self._lbl_visible = self._label("", "Muted")
        h.addWidget(self._lbl_visible)
        h.addStretch(1)

        self.btn_fill_glossary = self._btn("من القاموس", "book", None,
                                           "املأ الأسطر غير المترجمة التي نصّها كله مصطلح في القاموس — "
                                           "بلا محرك وبلا إنترنت (مثالي لأزرار وقوائم الواجهة)", key="warning")
        self.btn_fill_glossary.clicked.connect(self._fill_from_glossary)
        self.btn_fill_glossary.setMinimumWidth(34)
        h.addWidget(self.btn_fill_glossary)

        self.btn_translate_sel = self._btn("ترجمة المحدد", "sparkles", None,
                                           "ترجمة الأسطر المحدّدة (Ctrl+Shift+T)", key="accent")
        self.btn_translate_sel.clicked.connect(self._translate_selected_rows)
        self.btn_translate_sel.setMinimumWidth(34)
        h.addWidget(self.btn_translate_sel)

        # تخطّي ▾
        self.btn_skip_menu = QToolButton()
        self.btn_skip_menu.setText("تخطّي")
        self._ic(self.btn_skip_menu, "skip", "text2", 14)
        self.btn_skip_menu.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_skip_menu.setFixedHeight(34)
        self.btn_skip_menu.setMinimumWidth(34)
        self.btn_skip_menu.setPopupMode(QToolButton.InstantPopup)
        self.btn_skip_menu.setCursor(Qt.PointingHandCursor)
        self.btn_skip_menu.setToolTip("تخطّي أسطر حسب بادئة القيمة أو المفتاح")
        skip_menu = QMenu(self.btn_skip_menu)
        self.btn_skip_menu.setMenu(skip_menu)

        panel = QWidget()
        panel.setMinimumWidth(320)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)
        pl.addWidget(self._label("تخطّي الأسطر تلقائياً", "PanelTitle"))
        pl.addWidget(self._label("الأسطر التي تبدأ **قيمتها** بـ:".replace("**", ""), "FieldLabel"))
        rv_ = QHBoxLayout()
        rv_.setSpacing(6)
        self.txt_skip_prefix = QLineEdit()
        self.txt_skip_prefix.setPlaceholderText("مثال: <  أو  #  أو  /")
        self.txt_skip_prefix.setFixedHeight(32)
        self.txt_skip_prefix.setFont(T.mono_font(9.5))
        self.txt_skip_prefix.setToolTip("تخطّي أي سطر تبدأ قيمته بهذه البادئة (Enter للتطبيق)")
        self.txt_skip_prefix.returnPressed.connect(self._skip_by_prefix)
        rv_.addWidget(self.txt_skip_prefix, 1)
        self.btn_skip_pfx = self._btn("تطبيق", None, "primary", "تطبيق تخطّي القيمة", h=32)
        self.btn_skip_pfx.clicked.connect(self._skip_by_prefix)
        rv_.addWidget(self.btn_skip_pfx)
        pl.addLayout(rv_)
        pl.addWidget(self._label("الأسطر التي يبدأ مفتاحها بـ:", "FieldLabel"))
        rk = QHBoxLayout()
        rk.setSpacing(6)
        self.txt_skip_key = QLineEdit()
        self.txt_skip_key.setPlaceholderText("مثال: ui_  أو  sys.")
        self.txt_skip_key.setFixedHeight(32)
        self.txt_skip_key.setFont(T.mono_font(9.5))
        self.txt_skip_key.setToolTip("تخطّي أي سطر يبدأ مفتاحه بهذه البادئة (Enter للتطبيق)")
        self.txt_skip_key.returnPressed.connect(self._skip_by_key)
        rk.addWidget(self.txt_skip_key, 1)
        self.btn_skip_key = self._btn("تطبيق", None, "primary", "تطبيق تخطّي المفتاح", h=32)
        self.btn_skip_key.clicked.connect(self._skip_by_key)
        rk.addWidget(self.btn_skip_key)
        pl.addLayout(rk)
        self._menu_panel(skip_menu, panel, "تخطّي حسب القيمة / المفتاح")
        skip_menu.addSeparator()
        a = skip_menu.addAction("تخطّي الأسطر المحددة", self._skip_selected_rows)
        a.setShortcut(QKeySequence("Ctrl+D"))
        a.setShortcutContext(Qt.WidgetShortcut)
        a.setIcon(_icon("skip", _ThemeState.t("text2"), 16))
        a = skip_menu.addAction("إلغاء تخطّي الأسطر المحددة", self._unskip_selected_rows)
        a.setShortcut(QKeySequence("Ctrl+Shift+D"))
        a.setShortcutContext(Qt.WidgetShortcut)
        a.setIcon(_icon("rotate-ccw", _ThemeState.t("text2"), 16))
        h.addWidget(self.btn_skip_menu)

        # عرض ▾
        self.btn_view_menu = QToolButton()
        self.btn_view_menu.setText("عرض")
        self._ic(self.btn_view_menu, "layers", "text2", 14)
        self.btn_view_menu.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_view_menu.setFixedHeight(34)
        self.btn_view_menu.setMinimumWidth(34)
        self.btn_view_menu.setPopupMode(QToolButton.InstantPopup)
        self.btn_view_menu.setCursor(Qt.PointingHandCursor)
        self.btn_view_menu.setToolTip("خيارات العرض والأدوات المساعدة")
        view_menu = QMenu(self.btn_view_menu)
        self.btn_view_menu.setMenu(view_menu)
        vpanel = QWidget()
        vpanel.setMinimumWidth(300)
        vl = QVBoxLayout(vpanel)
        vl.setContentsMargins(14, 12, 14, 10)
        vl.setSpacing(10)
        vl.addWidget(self._label("خيارات العرض", "PanelTitle"))
        self.chk_show_key = QCheckBox("إظهار عمود المفتاح")
        self.chk_show_key.setChecked(True)
        self.chk_show_key.setToolTip("عرض/إخفاء عمود المفتاح في الجدول")
        self.chk_show_key.stateChanged.connect(self._toggle_key_column)
        vl.addWidget(self.chk_show_key)
        self.chk_no_key_mode = QCheckBox("وضع بلا مفاتيح (ملفات نص عادي)")
        self.chk_no_key_mode.setChecked(self.config.get("no_key_mode", False))
        self.chk_no_key_mode.setToolTip(
            "وضع بدون Key — لملفات plain text مثل UE4 locres\n"
            "يقرأ كل سطر كقيمة كاملة بدون تقسيم key/value\n"
            "يُطبَّق تلقائياً على كل الملفات التي تفتحها\n"
            "الحالة تُحفظ عند إغلاق البرنامج")
        self.chk_no_key_mode.stateChanged.connect(self._toggle_no_key_mode)
        vl.addWidget(self.chk_no_key_mode)
        self.chk_wrap = QCheckBox("التفاف النص في الجدول (سطران)")
        self.chk_wrap.setChecked(bool(self.config.get("table_wrap", False)))
        self.chk_wrap.setToolTip(
            "يعرض نص السطر على سطرين بدل قطعه عند حد الخلية\n"
            "يقلّل عدد الأسطر الظاهرة ويُبقي المعنى كاملاً — الحالة تُحفظ")
        self.chk_wrap.stateChanged.connect(
            lambda *_: self._apply_table_wrap(self.chk_wrap.isChecked()))
        vl.addWidget(self.chk_wrap)
        self._menu_panel(view_menu, vpanel, "خيارات العرض")
        view_menu.addSeparator()
        self.act_tm_panel = view_menu.addAction("لوحة الذاكرة والمصطلحات")
        self.act_tm_panel.setCheckable(True)
        self.act_tm_panel.setChecked(bool(self.config.get("tm_panel_visible", True)))
        self.act_tm_panel.toggled.connect(self._set_tm_panel_visible)
        a = view_menu.addAction("ملء المكرّرات تلقائياً", self._fill_duplicates)
        a.setIcon(_icon("copy", _ThemeState.t("text2"), 16))
        a = view_menu.addAction("بحث واستبدال…", self._show_find_replace)
        a.setShortcut(QKeySequence("Ctrl+H"))
        a.setShortcutContext(Qt.WidgetShortcut)
        a.setIcon(_icon("replace", _ThemeState.t("text2"), 16))
        h.addWidget(self.btn_view_menu)
        return bar

    def _build_editor_panel(self):
        panel = QFrame()
        panel.setObjectName("EditorPanel")
        panel.setMinimumWidth(300)
        panel.setMaximumWidth(560)
        self._editor_panel = panel
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        # الترويسة: عنوان + رقم السطر + تنقّل
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        hdr.addWidget(self._label("تحرير السطر", "PanelTitle"))
        self._lbl_row_pos = self._label("", "Chip")
        self._lbl_row_pos.setVisible(False)
        hdr.addWidget(self._lbl_row_pos)
        self._lbl_rep = self._label("", "Chip")
        self._lbl_rep.setVisible(False)
        hdr.addWidget(self._lbl_rep)
        hdr.addStretch()
        self.btn_prev_row = self._icon_btn("chevron-up", "السطر السابق (Ctrl+↑)", size=30, isize=16)
        self.btn_prev_row.clicked.connect(lambda: self._move_selection(-1))
        self.btn_next_row = self._icon_btn("chevron-down", "السطر التالي (Ctrl+↓)", size=30, isize=16)
        self.btn_next_row.clicked.connect(lambda: self._move_selection(1))
        hdr.addWidget(self.btn_prev_row)
        hdr.addWidget(self.btn_next_row)
        v.addLayout(hdr)

        self._lbl_key = self._label("", "KeyLabel")
        self._lbl_key.setVisible(False)
        self._lbl_key.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._lbl_key.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self._lbl_key.setMaximumWidth(500)
        krow = QHBoxLayout()
        krow.setContentsMargins(0, 0, 0, 0)
        krow.addWidget(self._lbl_key)
        krow.addStretch()
        v.addLayout(krow)

        # الجزء العلوي (النص الأصلي + الترجمة + الأزرار) ولوحة الذاكرة في فاصل قابل للسحب
        self._edit_top = QWidget()
        self._edit_top.setObjectName("EditTop")
        self._edit_top.setAttribute(Qt.WA_TranslucentBackground)
        tv = QVBoxLayout(self._edit_top)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(10)
        tv.addWidget(self._label("النص الأصلي", "FieldLabel"))
        self.txt_original = QTextEdit()
        self.txt_original.setObjectName("EditorBox")
        self.txt_original.setReadOnly(True)
        self.txt_original.setMinimumHeight(80)
        self.txt_original.setLayoutDirection(Qt.LeftToRight)
        self.txt_original.setFont(T.mono_font(10.5))
        self._orig_highlighter = ProHighlighter(self.txt_original.document(), self._ui_mode)
        tv.addWidget(self.txt_original, 1)

        # شريط مقارنة «تغيّر الأصل في تحديث اللعبة» (63-02/63-05)
        self._changed_source_bar = QFrame()
        self._changed_source_bar.setObjectName("HintBox")
        cs_lay = QHBoxLayout(self._changed_source_bar)
        cs_lay.setContentsMargins(10, 6, 10, 6)
        cs_lay.setSpacing(8)
        self._lbl_changed_diff = QLabel("")
        self._lbl_changed_diff.setTextFormat(Qt.RichText)
        self._lbl_changed_diff.setWordWrap(True)
        self._lbl_changed_diff.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cs_lay.addWidget(self._lbl_changed_diff, 1)
        self.btn_approve_changed = self._btn(
            "اعتمد الترجمة", "check", "success",
            "اعتماد الترجمة الحالية بعد مراجعة تغيّر النص الأصلي", h=28
        )
        self.btn_approve_changed.clicked.connect(self._approve_changed_current)
        cs_lay.addWidget(self.btn_approve_changed)
        self._changed_source_bar.setVisible(False)
        tv.addWidget(self._changed_source_bar)

        trow = QHBoxLayout()
        trow.addWidget(self._label("الترجمة", "FieldLabel"))
        trow.addStretch()
        self.chk_locked_tags = QCheckBox("رموز مقفلة")
        self.chk_locked_tags.setObjectName("chk_locked_tags")
        self.chk_locked_tags.setToolTip(
            "الرموز مثل {player} و<color=red> و%s تظهر كقطع ملوّنة لا تُكسر:\n"
            "• Backspace / Delete يحذف الرمز كاملاً، ولا يمكن الكتابة داخله\n"
            "• F9 يُدرج الرمز الناقص التالي — Ctrl+F9 يُدرج كل الناقص\n"
            "• نقرة مزدوجة على رمز في النص الأصلي تُدرجه في الترجمة\n"
            "• تنبيه عند «تطبيق» إن نقص رمز أو زاد\n"
            "ألغِ التحديد لإيقاف الميزة.")
        self.chk_locked_tags.setChecked(bool(self.config.get("locked_tags", True)))
        self.chk_locked_tags.toggled.connect(self._set_locked_tags)
        trow.addWidget(self.chk_locked_tags)
        # محاذاة صندوق الترجمة: يمين (افتراضي) / يسار — العربي يبدأ تحت الإنجليزي للمقارنة
        self.btn_trans_align = self._icon_btn("dir-ltr", "", size=26, isize=14)
        self.btn_trans_align.setCheckable(True)
        self.btn_trans_align.toggled.connect(self._set_trans_align_left)
        trow.addWidget(self.btn_trans_align)
        trow.addSpacing(10)
        self.lbl_chars = QLabel("")
        self.lbl_chars.setTextFormat(Qt.RichText)
        self.lbl_chars.setStyleSheet("font-size:8.5pt;")
        trow.addWidget(self.lbl_chars)
        tv.addLayout(trow)
        self.txt_translated = QTextEdit()
        self.txt_translated.setObjectName("EditorBox")
        self.txt_translated.setMinimumHeight(90)
        self.txt_translated.setLayoutDirection(Qt.LeftToRight)
        self.txt_translated.setFont(T.mono_font(10.5))
        self.txt_translated.setAcceptRichText(False)
        self.txt_translated.setPlaceholderText("\u202bاكتب الترجمة هنا… ثم Ctrl+Enter للتطبيق\u202c")
        self._trans_highlighter = ProHighlighter(self.txt_translated.document(), self._ui_mode)
        tv.addWidget(self.txt_translated, 1)
        left = bool(self.config.get("trans_align_left", False)) if getattr(self, "config", None) else False
        self.btn_trans_align.blockSignals(True)
        self.btn_trans_align.setChecked(left)
        self.btn_trans_align.blockSignals(False)
        self._set_trans_align_left(left, save=False)
        self._install_editor_menus()

        # ── الرموز المقفلة ───────────────────────────────────────
        from ui.tag_lock import TagLock
        from translation_engine import inline_tags as _IT
        _IT.load_custom_from_protector()
        self._tag_lock = TagLock(self.txt_translated, self.txt_original,
                                 enabled=self.chk_locked_tags.isChecked(), parent=self)
        self.lbl_tag_hint = QLabel("")
        self.lbl_tag_hint.setObjectName("TagHint")
        self.lbl_tag_hint.setTextFormat(Qt.RichText)
        self.lbl_tag_hint.setWordWrap(True)
        self.lbl_tag_hint.setVisible(False)
        self.lbl_tag_hint.setStyleSheet("font-size:8.5pt;")
        tv.addWidget(self.lbl_tag_hint)
        self.txt_translated.textChanged.connect(self._update_tag_hint)
        self.txt_original.textChanged.connect(self._update_tag_hint)

        self.lbl_nl_hint = QLabel("")
        self.lbl_nl_hint.setObjectName("HintBox")
        self.lbl_nl_hint.setWordWrap(True)
        self.lbl_nl_hint.setVisible(False)
        tv.addWidget(self.lbl_nl_hint)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        self.btn_apply = self._btn("تطبيق", "check", "primary", "حفظ الترجمة في هذا السطر (Ctrl+Enter)", h=36)
        self.btn_apply.setObjectName("btn_apply")
        self.btn_apply.clicked.connect(self._apply_edit)
        r1.addWidget(self.btn_apply, 1)
        self.btn_translate_this = self._btn("ترجم هذا السطر", "sparkles", None,
                                            "ترجمة السطر الحالي آلياً", key="accent", h=36)
        self.btn_translate_this.setObjectName("btn_translate_this")
        self.btn_translate_this.clicked.connect(self._translate_selected)
        r1.addWidget(self.btn_translate_this, 1)
        tv.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        self.btn_restore = self._btn("مسح الترجمة", "rotate-ccw", "ghost",
                                     "إعادة السطر إلى حالته الأصلية (غير مترجم)", h=32)
        self.btn_restore.setObjectName("btn_restore")
        self.btn_restore.clicked.connect(self._restore_original)
        r2.addWidget(self.btn_restore, 1)
        self.btn_skip = self._btn("تخطّي السطر", "skip", "ghost", "وضع علامة «متخطّى» على هذا السطر", h=32)
        self.btn_skip.clicked.connect(self._skip_entry)
        r2.addWidget(self.btn_skip, 1)
        tv.addLayout(r2)

        # ── الذاكرة والمصطلحات (مثل Translation results + Concordance في memoQ) ──
        from ui.tm_panel import TmPanel
        self.tm_panel = TmPanel(self._ui_mode, panel)
        self.tm_panel.insert_replace.connect(self._tm_insert_replace)
        self.tm_panel.insert_at_cursor.connect(self._tm_insert_at_cursor)
        self.tm_panel.search_requested.connect(self._tm_concordance)
        self.tm_panel.search_cleared.connect(self._tm_lookup_now)
        self.tm_panel.edit_requested.connect(self._tm_edit_entry)
        self.tm_panel.delete_requested.connect(self._tm_delete_entry)
        self.tm_panel.open_glossary.connect(self._show_glossary_manager)
        self.tm_panel.collapsed_changed.connect(self._on_tm_collapsed)
        self.tm_panel.setVisible(bool(self.config.get("tm_panel_visible", True)))
        self._edit_split = QSplitter(Qt.Vertical)
        self._edit_split.setObjectName("EditSplit")
        self._edit_split.setChildrenCollapsible(False)
        self._edit_split.setHandleWidth(8)
        self._edit_split.addWidget(self._edit_top)
        self._edit_split.addWidget(self.tm_panel)
        self._edit_split.setStretchFactor(0, 1)
        self._edit_split.setStretchFactor(1, 0)
        self._edit_split.handle(1).setToolTip("اسحب لتكبير صندوق الترجمة أو لوحة الذاكرة")
        self._edit_split.handle(1).setCursor(Qt.SplitVCursor)
        v.addWidget(self._edit_split, 1)
        self._split_save_timer = QTimer(self)
        self._split_save_timer.setSingleShot(True)
        self._split_save_timer.setInterval(500)
        self._split_save_timer.timeout.connect(self._save_tm_split)
        self._edit_split.splitterMoved.connect(lambda *_: self._split_save_timer.start())
        self.tm_panel.set_collapsed(bool(self.config.get("tm_panel_collapsed", False)), emit=False)
        _self_ref = weakref.ref(self)

        def _restore_split():
            w = _self_ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                w._restore_tm_split()
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(0, _restore_split)
        self._tm_timer = QTimer(self)
        self._tm_timer.setSingleShot(True)
        self._tm_timer.setInterval(90)             # لا بحث مع كل ضغطة سهم سريعة
        self._tm_timer.timeout.connect(self._tm_lookup_now)
        for n in range(1, 6):
            sc = QShortcut(QKeySequence("Ctrl+{}".format(n)), self)
            sc.activated.connect(lambda n=n: self._tm_insert_number(n))

        self._set_editor_enabled(False)
        return panel

    def _build_menubar(self):
        mb = self.menuBar()
        mb.clear()
        ic = lambda n: _icon(n, _ThemeState.t("text2"), 16)

        f = mb.addMenu("ملف")
        f.addAction(ic("file"), "فتح ملف…", self._open_file, QKeySequence.Open)
        f.addAction(ic("folder"), "فتح مجلد (مشروع متعدد الملفات)…", self._open_folder, QKeySequence("Ctrl+Shift+O"))
        f.addAction(ic("chevron-right"), "الملف التالي غير المكتمل في المجلد",
                    self._next_folder_incomplete_file, QKeySequence("Ctrl+Alt+N"))
        f.addSeparator()
        f.addAction(ic("save"), "حفظ", self._save_file, QKeySequence.Save)
        f.addAction(ic("save-as"), "حفظ باسم…", self._save_file_as)
        f.addSeparator()
        f.addAction(ic("bookmark"), "حفظ التقدّم الآن", self._save_progress_manual, QKeySequence("Ctrl+Shift+S"))
        f.addAction(ic("upload"), "تصدير التقدّم إلى ملف…", self._export_progress)
        f.addAction(ic("download"), "فتح ملف تقدّم…", self._import_progress)
        f.addAction(ic("refresh"), "معالج تحديث اللعبة (ترحيل من نسخة سابقة)…",
                    self._open_game_update_wizard, QKeySequence("Ctrl+Alt+U"))
        f.addAction(ic("refresh"), "ابدأ هذا الملف من جديد…", self._start_over)
        f.addSeparator()
        f.addAction(ic("upload"), "تصدير غير المترجم…", lambda: self._export_untranslated())
        f.addAction(ic("upload"), "تصدير غير المترجم مرقّماً…", lambda: self._export_untranslated(numbered=True))
        f.addAction(ic("download"), "استيراد ترجمة…", self._import_translation_txt)
        f.addSeparator()
        f.addAction("خروج", self.close, QKeySequence.Quit)

        e = mb.addMenu("تحرير")
        self._act_undo = e.addAction(ic("undo"), "تراجع", self._undo, QKeySequence.Undo)
        self._act_undo.setEnabled(False)
        self._act_redo = e.addAction(ic("redo"), "إعادة", self._redo, QKeySequence.Redo)
        self._act_redo.setEnabled(False)
        e.addSeparator()
        e.addAction("تحديد الكل", self._select_all_rows, QKeySequence.SelectAll)
        e.addAction(ic("copy"), "نسخ المحدد", self._copy_selected, QKeySequence.Copy)
        e.addAction("نسخ الكل", self._copy_all)
        e.addAction(ic("clipboard"), "لصق الترجمة", self._paste_translation, QKeySequence.Paste)
        e.addSeparator()
        e.addAction(ic("check"), "تطبيق التعديل", self._apply_edit)
        self.act_locked_tags = e.addAction("رموز مقفلة في محرر الترجمة")
        self.act_locked_tags.setCheckable(True)
        self.act_locked_tags.setChecked(bool(self.config.get("locked_tags", True)))
        self.act_locked_tags.toggled.connect(self._set_locked_tags)
        e.addAction(ic("pen"), "تعديل مباشر في الجدول", self._start_inline_edit, QKeySequence("F2"))
        e.addAction(ic("rotate-ccw"), "مسح ترجمة السطر", self._restore_original)
        e.addAction(ic("x"), "مسح المحدد", self._clear_selected_translations, QKeySequence.Delete)
        e.addSeparator()
        e.addAction(ic("skip"), "تخطّي المحدد", self._skip_selected_rows, QKeySequence("Ctrl+D"))
        e.addAction("إلغاء تخطّي المحدد", self._unskip_selected_rows, QKeySequence("Ctrl+Shift+D"))
        e.addSeparator()
        e.addAction(ic("search"), "بحث واستبدال في كل ملفات المجلد…",
                    lambda: self._show_folder_search(0), QKeySequence("Ctrl+Shift+F"))
        e.addAction(ic("check"), "توحيد الترجمة عبر ملفات المجلد…",
                    lambda: self._show_folder_search(1))
        e.addSeparator()
        e.addAction(ic("history"), "التراجع عن كل الترجمات", self._undo_translations)
        e.addAction("ملء المكرّرات", self._fill_duplicates)
        self.act_auto_propagate = e.addAction("نشر الترجمة إلى التكرارات تلقائياً")
        self.act_auto_propagate.setCheckable(True)
        self.act_auto_propagate.setChecked(bool(self.config.get("auto_propagate", True)))
        self.act_auto_propagate.setToolTip("عند تطبيق ترجمة سطر تُنسخ إلى الأسطر غير المترجمة ذات الأصل نفسه")
        self.act_auto_propagate.toggled.connect(self._set_auto_propagate)
        e.addSeparator()
        e.addAction(ic("replace"), "بحث واستبدال…", self._show_find_replace, QKeySequence("Ctrl+H"))
        e.addAction("نتيجة البحث التالية\tF3", lambda: self._f3_step(1))
        e.addAction("نتيجة البحث السابقة\tShift+F3", lambda: self._f3_step(-1))

        t = mb.addMenu("الترجمة")
        t.addAction(ic("play"), "بدء الترجمة", self._start_translation, QKeySequence("F5"))
        t.addAction(ic("sparkles"), "ترجمة الأسطر المحددة", self._translate_selected_rows,
                    QKeySequence("Ctrl+Shift+T"))
        t.addAction("ترجمة السطر الحالي", self._translate_selected)
        t.addSeparator()
        t.addAction(ic("pause"), "إيقاف مؤقت / متابعة", self._pause_translation)
        t.addAction(ic("stop"), "إيقاف", self._stop_translation, QKeySequence("Escape"))
        t.addSeparator()
        t.addAction(ic("brain"), "سياق الترجمة والأسلوب…", self._show_ai_context_dialog)
        t.addAction(ic("message"), "مترجم المحادثة بالذكاء الاصطناعي…", self._show_ai_chat_translator)

        tl = mb.addMenu("الأدوات")
        tl.addAction(ic("layers"), "تحليل الملف…", self._show_analysis, QKeySequence("Ctrl+Alt+A"))
        tl.addAction(ic("filter"), "الفرز والتخطي الذكي قبل الترجمة…",
                     self._show_smart_triage, QKeySequence("Ctrl+Alt+F"))
        tl.addSeparator()
        tl.addAction(ic("shield"), "ما لا يُترجم…", self._show_protection_manager)
        tl.addAction(ic("book"), "القاموس…", self._show_glossary_manager)
        tl.addAction(ic("sparkles"), "مستخرج مصطلحات اللعبة تلقائياً…",
                     self._show_glossary_extractor, QKeySequence("Ctrl+Alt+E"))
        tl.addAction(ic("plus"), "إضافة إلى القاموس…", self._add_to_glossary_shortcut, QKeySequence("Ctrl+Alt+G"))
        tl.addAction(ic("book"), "املأ من القاموس (بلا ترجمة)…", self._fill_from_glossary)
        tl.addAction("تصحيح الكل بالقاموس", self._apply_glossary_to_all)
        tl.addAction("مدير الأنماط…", self._show_pattern_manager)
        tl.addAction("كشف النمط (معالج)…", self._manual_detect_pattern)
        tl.addSeparator()
        tm = tl.addMenu(ic("database"), "ذاكرة الترجمة")
        tm.addAction(ic("search"), "بحث في الذاكرة…", self._tm_search_shortcut, QKeySequence("Ctrl+Shift+K"))
        self.act_tm_learn = tm.addAction("حفظ تعديلاتي في الذاكرة تلقائياً")
        self.act_tm_learn.setCheckable(True)
        self.act_tm_learn.setChecked(bool(self.config.get("tm_learn_edits", True)))
        self.act_tm_learn.toggled.connect(self._set_tm_learn)
        tm.addSeparator()
        tm.addAction("إحصائيات", self._show_tm_stats)
        tm.addAction("تصدير TMX…", self._export_tm_tmx)
        tm.addAction("استيراد الترجمات الحالية", self._import_current_to_tm)
        tm.addAction("قبول كل المطابقات التقريبية", self._approve_all_fuzzy)
        tl.addSeparator()
        tl.addAction("تنظيف رموز الاتجاه الخفية (BiDi)", self._manual_clean_bidi)
        tl.addSeparator()
        tl.addAction(ic("scan-check"), "مراجعة الترجمة…", self._show_qa_check, QKeySequence("Ctrl+Alt+Q"))
        tl.addAction(ic("eye"), "معاينة كما في اللعبة…", self._show_player_preview, QKeySequence("Ctrl+Alt+P"))
        tl.addAction(ic("layers"), "مدير النماذج — ترجمة محلية بلا إنترنت…",
                     self._show_model_manager, QKeySequence("Ctrl+Alt+M"))
        tl.addAction(ic("search"), "عدسة اللعبة — ما يفلت من الترجمة…", self._show_game_lens)
        tl.addAction(ic("gamepad"), "تجهيز العربية للعبة…", self._show_game_arabic,
                     QKeySequence("Ctrl+Alt+L"))
        tl.addAction(ic("search"), "مستكشف Pak (UE4/UE5)…", self._show_pak_explorer)
        tl.addAction(ic("layers"), "مستكشف Unity (AssetBundles)…", self._show_unity_explorer)
        tl.addAction(ic("archive"), "مستكشف الأرشيفات (Ren'Py / RPG Maker / Kirikiri / Wolf)…", self._show_archive_explorer)
        tl.addSeparator()
        tl.addAction(ic("moon"), "تبديل الوضع الفاتح/الداكن", self._toggle_theme)
        tl.addAction(ic("key"), "المزوّدون ومفاتيح API…", lambda: self._show_providers(),
                     QKeySequence("Ctrl+Alt+K"))
        tl.addAction(ic("settings"), "الإعدادات…", self._show_settings)

        view = mb.addMenu("عرض")
        self.act_focus_mode = view.addAction(ic("eye"), "وضع التركيز — إخفاء اللوحات")
        self.act_focus_mode.setShortcut(QKeySequence("F11"))
        self.act_focus_mode.setCheckable(True)
        self.act_focus_mode.triggered.connect(self._set_focus_mode)

        hp = mb.addMenu("مساعدة")
        hp.addAction(ic("keyboard"), "اختصارات لوحة المفاتيح", self._show_shortcuts)
        hp.addAction(ic("command"), "لوحة الأوامر", self._show_palette)
        hp.addAction(ic("info"), "حول البرنامج", self._show_about)

        # حجز مراجع بايثون لأفعال القوائم — في PySide6 ≥6.11 تكون أفعال الإضافة
        # المختصرة (addAction بالنص/الدالة) مملوكة لبايثون، فإذا اجتاحها المجمّع
        # (يحدث داخل _dedupe_menu_shortcuts عند الإقلاع) حُذف كائن «تراجع/إعادة»
        # وأفشل تفعيلها بصمت. القوائم تُبنى من جديد عند كل تغيير ثيم فيتجدد الحجز.
        # findChildren فقط: لا نستدعي QAction.menu() — غلافه المؤقت يحذف القائمة
        # لدى shiboken في إصدارات 6.11/6.12 فيموت كل محتواها.
        from PySide6.QtGui import QAction as _QAction
        self._menu_actions_keepalive = mb.findChildren(_QAction)

    def _modernize(self):
        self.setAcceptDrops(True)
        self._theme = _ThemeController(self)
        self._toasts = ProToastManager(self)
        self._drop_overlay = ProDropOverlay(self)
        self._menu_polisher = _MenuPolisher(self)
        QApplication.instance().installEventFilter(self._menu_polisher)
        try:
            from ui.pro_widgets import _unify_inactive_palette
            _unify_inactive_palette(QApplication.instance())
        except Exception:
            pass

        self._pulse = PulseDot()
        self.statusBar().insertWidget(0, self._pulse)

        self.txt_translated.textChanged.connect(self._update_char_counter)
        self.txt_original.textChanged.connect(self._update_char_counter)
        self.txt_translated.textChanged.connect(self._enforce_ltr_translation)
        self.txt_original.textChanged.connect(self._enforce_ltr_translation)

        for sig in (self.entries_model.modelReset, self.entries_model.layoutChanged,
                    self.entries_model.rowsInserted):
            sig.connect(self._update_welcome)
        # إعادة ضبط النموذج (مرشح/بحث) تمسح التحديد دون إشارة selectionChanged
        wself = weakref.ref(self)

        def _deferred_on_select(ref=wself):
            w = ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                w._on_select()
            except RuntimeError:
                _swallowed()

        def _schedule_on_select(*_, fn=_deferred_on_select):
            QTimer.singleShot(0, fn)

        self.entries_model.modelReset.connect(_schedule_on_select)

        self._build_shortcuts()
        self._ltr_align_labels(self)
        self._apply_pro_theme(self._ui_mode)
        self._update_welcome()
        self._update_sidebar_stats()

    @staticmethod
    def _ltr_align_labels(root):
        """
        التخطيط LTR والنصوص عربية: بدون AlignAbsolute يقلب Qt محاذاة «اليسار»
        إلى اليمين لأي نص عربي، فتتبعثر التسميات. نثبّت اليسار المطلق إلا
        للتسميات المتعمَّد توسيطها أو محاذاتها لليمين.
        """
        for lbl in root.findChildren(QLabel):
            a = lbl.alignment()
            if a & (Qt.AlignHCenter | Qt.AlignRight):
                continue
            lbl.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | (a & Qt.AlignVertical_Mask or Qt.AlignVCenter))

    def _menu_icon(self, name, key="text2"):
        return _icon(name, _ThemeState.t(key), 16, disabled_color=_ThemeState.t("text3"))

    def _menu_header(self, menu, text):
        lab = QLabel(text)
        lab.setObjectName("MenuHeader")
        lab.setStyleSheet("QLabel#MenuHeader {{ color:{}; font-size:8.5pt; font-weight:600; "
                          "padding:6px 14px 4px 14px; background:transparent; }}".format(_ThemeState.t("text3")))
        lab.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(lab)
        wa.setEnabled(False)
        menu.addAction(wa)
        return wa

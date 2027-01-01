#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مزيج بناء الهيكل البصري لواجهة المحترف (يُدمج في ProMainWindow)."""

from utils.errors import swallowed as _swallowed
import os
import time
import weakref
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QSplitter,
    QLabel,
    QPushButton,
    QComboBox,
    QSpinBox,
    QCheckBox,
    QFrame,
    QMenu,
    QToolButton,
    QWidgetAction,
    QSizePolicy,
    QTableView,
    QAbstractItemView,
    QHeaderView,
    QStackedWidget,
    QScrollArea,
    QProgressBar,
)
from _version import __version__ as _APP_VERSION
from ui.main_window import status_column_width
from ui.bundle_panel import BundlePanel
from ui.folder_project_panel import FolderProjectPanel
from ui.pro_icons import icon as _icon
from translation_engine.translator import TranslationEngine
from ui.pro_common import FILTERS_SMART, FILTERS_STATUS, NAV_ICON_COLORS, STATUS_LABELS, SUPPORTED_FORMATS, _ThemeState
from ui.pro_delegates import (
    ProEntriesModel, ProInlineEditDelegate, ProKeyHighlightDelegate,
    ProPlainDelegate, ProSyntaxDelegate, StatusPillDelegate,
)
from ui.pro_widgets import DropZone, IconBadge, NavItem, ProgressRing, _EnableMirror, _StartGlow


class ProBuildMixin:
    """بناء الطبقة البصرية للواجهة الاحترافية: الشريط الجانبي والعلوي ومساحة العمل."""

    SIDEBAR_W = 240

    SIDEBAR_W_COLLAPSED = 64

    ROW_H = 34

    def _build_ui(self):
        try:                                   # أزرار Qt الجاهزة بالعربية (مرة واحدة، لا يقلب الاتجاه)
            from ui.arabic_qt import install as _install_arabic_qt
            _install_arabic_qt()
        except Exception:
            _swallowed()
        self._ui_mode = "light" if self.config.get("theme", "dark") == "light" else "dark"
        _ThemeState.mode = self._ui_mode
        self._themed_icons = []          # (widget, icon_name, token_key, size)
        self._nav_items = {}
        self._sidebar_collapsed = bool(self.config.get("pro_sidebar_collapsed", False))
        self._stats_timer = QTimer(self)
        self._stats_timer.setSingleShot(True)
        self._stats_timer.setInterval(250)
        self._stats_timer.timeout.connect(self._update_sidebar_stats)
        self._static_counts_key = None
        self._static_counts = {}

        # نموذج بعناوين عربية (يُستبدل قبل إنشاء الجدول)
        self.entries_model = ProEntriesModel(self)

        root = QWidget()
        root.setObjectName("ProRoot")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self._main_layout = h

        self._sidebar = self._build_sidebar()
        h.addWidget(self._sidebar)

        right = QWidget()
        right.setObjectName("Workspace")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(self._build_topbar())

        # شريط لوني متدرّج أسفل الشريط العلوي — توقيع «أورورا» البصري
        strip = QFrame()
        strip.setObjectName("AccentStrip")
        strip.setFixedHeight(2)
        rv.addWidget(strip)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_empty_state())
        self._stack.addWidget(self._build_workspace())
        rv.addWidget(self._stack, 1)
        h.addWidget(right, 1)

        self._build_compat_widgets()
        self._set_sidebar_collapsed(self._sidebar_collapsed, save=False)
        _self_ref = weakref.ref(self)

        def _init_providers():
            w = _self_ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                w._refresh_provider_items()
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(0, _init_providers)   # بعد استرجاع المزوّد المحفوظ

    def _ic(self, w, name, key="text2", size=16):
        """يضبط أيقونة ملوّنة بالثيم ويسجّلها لإعادة التلوين عند التبديل."""
        self._themed_icons.append((w, name, key, size))
        w.setIcon(_icon(name, _ThemeState.t(key), size, disabled_color=_ThemeState.t("text3")))
        w.setIconSize(QSize(size, size))
        return w

    def _btn(self, text="", icon_name=None, variant=None, tip="", key=None, h=34, size=16):
        b = QPushButton(text)
        if variant:
            b.setProperty("variant", variant)
        if icon_name:
            k = key or {"primary": "on_accent", "success": "on_accent", "danger": "danger",
                        "warn": "warning", "violet": "violet"}.get(variant, "text2")
            self._ic(b, icon_name, k, size)
        if tip:
            b.setToolTip(tip)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        return b

    def _icon_btn(self, icon_name, tip, variant="icon", key="text2", size=34, isize=17):
        b = QPushButton()
        b.setProperty("variant", variant)
        self._ic(b, icon_name, key, isize)
        b.setToolTip(tip)
        b.setFixedSize(size, size)
        b.setCursor(Qt.PointingHandCursor)
        return b

    @staticmethod
    def _vsep(h=22):
        s = QFrame()
        s.setObjectName("VSep")
        s.setFixedHeight(h)
        return s

    @staticmethod
    def _hsep():
        s = QFrame()
        s.setObjectName("HSep")
        return s

    @staticmethod
    def _label(text, obj=None):
        l = QLabel(text)
        if obj:
            l.setObjectName(obj)
        return l

    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(self.SIDEBAR_W)
        v = QVBoxLayout(side)
        v.setContentsMargins(8, 10, 8, 8)
        v.setSpacing(6)

        # العلامة + زر الطي
        brand = QHBoxLayout()
        brand.setSpacing(6)
        self._brand_logo = QLabel()
        logo_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "assets", "app_icon_small.png")
        if os.path.exists(logo_path):
            pm = QPixmap(logo_path)
            if not pm.isNull():
                self._brand_logo.setPixmap(pm.scaled(30, 30, Qt.KeepAspectRatio,
                                                     Qt.SmoothTransformation))
        self._brand_logo.setFixedSize(32, 32)
        self._brand_logo.setAlignment(Qt.AlignCenter)
        brand.addWidget(self._brand_logo)
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        self._brand_title = self._label("مترجم ملفات الألعاب", "BrandTitle")
        self._brand_sub = self._label("الإصدار {} · Pro".format(_APP_VERSION), "BrandSub")
        tbox.addWidget(self._brand_title)
        tbox.addWidget(self._brand_sub)
        self._brand_text = QWidget()
        self._brand_text.setLayout(tbox)
        brand.addWidget(self._brand_text, 1)
        self.btn_collapse = self._icon_btn("panel-left", "طيّ/توسيع الشريط الجانبي", size=30, isize=16)
        self.btn_collapse.clicked.connect(lambda: self._set_sidebar_collapsed(not self._sidebar_collapsed))
        brand.addWidget(self.btn_collapse)
        v.addLayout(brand)
        v.addSpacing(2)

        # بطاقة التقدّم
        self._progress_card = QFrame()
        self._progress_card.setObjectName("Card")
        pc = QVBoxLayout(self._progress_card)
        pc.setContentsMargins(10, 10, 10, 10)
        pc.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self._ring = ProgressRing(54)
        top.addWidget(self._ring)
        tl = QVBoxLayout()
        tl.setSpacing(2)
        self._lbl_prog_title = self._label("تقدّم الترجمة", "FieldLabel")
        self._lbl_prog_value = self._label("لا يوجد ملف", "Muted")
        self._lbl_prog_value.setWordWrap(True)
        tl.addWidget(self._lbl_prog_title)
        tl.addWidget(self._lbl_prog_value)
        tl.addStretch()
        top.addLayout(tl, 1)
        pc.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(0)
        self._stat_labels = {}
        for col, (k, cap) in enumerate((("done", "مترجم"), ("left", "متبقٍ"), ("error", "أخطاء"))):
            val = self._label("0", "StatValue")
            val.setStyleSheet("font-size:12pt;")
            val.setAlignment(Qt.AlignCenter)
            capl = self._label(cap, "StatCaption")
            capl.setAlignment(Qt.AlignCenter)
            grid.addWidget(val, 0, col)
            grid.addWidget(capl, 1, col)
            self._stat_labels[k] = val
        pc.addLayout(grid)
        v.addWidget(self._progress_card)

        # قائمة المرشحات والأدوات داخل منطقة قابلة للتمرير
        scroll = QScrollArea()
        scroll.setObjectName("SidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(0, 4, 0, 4)
        iv.setSpacing(2)
        self._section_labels = []

        def section(text):
            l = self._label(text, "SectionLabel")
            l.setContentsMargins(6, 10, 0, 4)
            iv.addWidget(l)
            self._section_labels.append(l)

        section("الحالة")
        for key, ic, lbl, acc in FILTERS_STATUS:
            it = NavItem(ic, lbl, key, acc, icon_key=NAV_ICON_COLORS.get(key))
            it.setCheckable(True)
            it.setAutoExclusive(False)
            it.clicked.connect(lambda _c=False, k=key: self._on_nav_filter(k))
            iv.addWidget(it)
            self._nav_items[key] = it

        section("مرشحات ذكية")
        for key, ic, lbl in FILTERS_SMART:
            it = NavItem(ic, lbl, key, icon_key=NAV_ICON_COLORS.get(key))
            it.setCheckable(True)
            it.clicked.connect(lambda _c=False, k=key: self._on_nav_filter(k))
            iv.addWidget(it)
            self._nav_items[key] = it

        section("الأدوات")
        self._tool_items = []
        for ic, lbl, slot in (
            ("filter",     "الفرز والتخطي الذكي",      self._show_smart_triage),
            ("refresh",    "معالج تحديث اللعبة",        self._open_game_update_wizard),
            ("search",     "مستكشف Pak",               self._show_pak_explorer),
            ("layers",     "مستكشف Unity",             self._show_unity_explorer),
            ("scan-check", "مراجعة الترجمة",          self._show_qa_check),
            ("eye",        "معاينة كما في اللعبة",     self._show_player_preview),
            ("search",     "عدسة اللعبة",              self._show_game_lens),
            ("layers",     "مدير النماذج (محلي)",       self._show_model_manager),
            ("gamepad",    "تجهيز العربية للعبة",     self._show_game_arabic),
            ("book",       "القاموس",                 self._show_glossary_manager),
            ("sparkles",   "مستخرج المصطلحات",         self._show_glossary_extractor),
            ("brain",      "سياق الترجمة والأسلوب",     self._show_ai_context_dialog),
            ("message",    "مترجم المحادثة (AI)",     self._show_ai_chat_translator),
        ):
            it = NavItem(ic, lbl, icon_key=NAV_ICON_COLORS.get("tool:" + ic))
            it.clicked.connect(slot)
            iv.addWidget(it)
            self._tool_items.append(it)
        iv.addStretch()
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)

        # أسفل الشريط: الإعدادات + الثيم
        self._hsep_bottom = self._hsep()
        v.addWidget(self._hsep_bottom)
        self._nav_keys = NavItem("key", "المزوّدون ومفاتيح API", icon_key=NAV_ICON_COLORS["keys"])
        self._nav_keys.clicked.connect(lambda: self._show_providers())
        v.addWidget(self._nav_keys)
        self._nav_settings = NavItem("settings", "الإعدادات", icon_key=NAV_ICON_COLORS["settings"])
        self._nav_settings.clicked.connect(self._show_settings)
        v.addWidget(self._nav_settings)
        self._nav_theme = NavItem("sun" if self._ui_mode == "dark" else "moon",
                                  "الوضع الفاتح" if self._ui_mode == "dark" else "الوضع الداكن",
                                  icon_key=NAV_ICON_COLORS["theme_dark" if self._ui_mode == "dark" else "theme_light"])
        self._nav_theme.clicked.connect(self._toggle_theme)
        v.addWidget(self._nav_theme)

        self._nav_items["all"].setChecked(True)
        return side

    def _set_sidebar_collapsed(self, on, save=True):
        self._sidebar_collapsed = on
        self._sidebar.setFixedWidth(self.SIDEBAR_W_COLLAPSED if on else self.SIDEBAR_W)
        self._brand_text.setVisible(not on)
        self._brand_logo.setVisible(not on)
        self._progress_card.setVisible(not on)
        for l in self._section_labels:
            l.setVisible(not on)
        items = list(self._nav_items.values()) + self._tool_items + [self._nav_keys, self._nav_settings, self._nav_theme]
        for it in items:
            it.set_collapsed(on)
        self.btn_collapse.setToolTip("توسيع الشريط الجانبي" if on else "طيّ الشريط الجانبي")
        if save:
            self.config.set("pro_sidebar_collapsed", bool(on))
            self.config.save()

    def _build_topbar(self):
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(60)
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(6)

        # ① أوامر الملف
        self.btn_open = self._btn("فتح", "folder-open", tip="فتح ملف (Ctrl+O)")
        self.btn_open.clicked.connect(self._open_file)
        self.btn_open.setMinimumWidth(68)
        h.addWidget(self.btn_open)
        self.btn_save = self._icon_btn("save", "حفظ الملف المترجم (Ctrl+S)", "iconbox")
        self.btn_save.clicked.connect(self._save_file)
        self.btn_save.setEnabled(False)
        h.addWidget(self.btn_save)
        self.btn_save_as = self._icon_btn("save-as", "حفظ نسخة مترجمة باسم جديد…", "iconbox")
        self.btn_save_as.clicked.connect(self._save_file_as)
        self.btn_save_as.setEnabled(False)
        h.addWidget(self.btn_save_as)
        h.addSpacing(2)
        h.addWidget(self._vsep(28))
        h.addSpacing(2)

        # ② عنوان المشروع
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_box.setContentsMargins(0, 0, 0, 0)
        self._lbl_title = self._label("لا يوجد ملف مفتوح", "FileTitleEmpty")
        self._lbl_title.setFixedHeight(22)
        self._lbl_title.setMinimumWidth(115)
        self._lbl_title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        title_box.addWidget(self._lbl_title)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.setContentsMargins(0, 0, 0, 0)
        self._chip_format = self._label("", "Chip")
        self._chip_count = self._label("", "Chip")
        self.lbl_encoding = self._label("", "Chip")
        self.lbl_encoding.setToolTip("ترميز الملف الأصلي — سيُحفظ بنفس الترميز تلقائياً")
        for c in (self._chip_format, self.lbl_encoding, self._chip_count):
            c.setVisible(False)
            c.setFixedHeight(20)
            c.setAlignment(Qt.AlignCenter)
            chips.addWidget(c)
        chips.addStretch()
        self._chips_host = QWidget()
        self._chips_host.setLayout(chips)
        self._chips_host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self._chips_host.setVisible(False)
        title_box.addWidget(self._chips_host)
        tw = QWidget()
        tw.setLayout(title_box)
        tw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        h.addWidget(tw, 1)

        # ③ اللغات
        langs = list(TranslationEngine.SUPPORTED_LANGUAGES.keys())
        self.cmb_source = QComboBox()
        self.cmb_source.setObjectName("LangCombo")
        self.cmb_source.addItems(langs)
        self.cmb_source.setCurrentText("English")
        self.cmb_source.setMinimumWidth(106)
        self.cmb_source.setMaximumWidth(116)
        self.cmb_source.setFixedHeight(34)
        self.cmb_source.setToolTip("لغة المصدر")
        h.addWidget(self.cmb_source)
        self.btn_swap = self._icon_btn("swap", "تبديل لغة المصدر والهدف", size=30, isize=15)
        self.btn_swap.clicked.connect(self._swap_languages)
        h.addWidget(self.btn_swap)
        self.cmb_target = QComboBox()
        self.cmb_target.setObjectName("LangCombo")
        self.cmb_target.addItems(langs)
        self.cmb_target.setCurrentText("العربية")
        self.cmb_target.setMinimumWidth(106)
        self.cmb_target.setMaximumWidth(116)
        self.cmb_target.setFixedHeight(34)
        self.cmb_target.setToolTip("لغة الهدف")
        h.addWidget(self.cmb_target)

        # ④ المزوّد + خيارات الترجمة
        self.cmb_provider = QComboBox()
        self.cmb_provider.setObjectName("ProviderCombo")
        self.cmb_provider.addItems(list(TranslationEngine.PROVIDERS.keys()))
        self.cmb_provider.setMinimumWidth(186)
        self.cmb_provider.setMaximumWidth(205)
        self.cmb_provider.setFixedHeight(34)
        self.cmb_provider.setToolTip("مزوّد الترجمة")
        self.cmb_provider.currentTextChanged.connect(self._on_provider_changed)
        h.addWidget(self.cmb_provider)

        self.btn_keys = self._icon_btn("key", "المزوّدون ومفاتيح API (Ctrl+Alt+K)",
                                       variant="iconbox", size=34, isize=16)
        self.btn_keys.clicked.connect(lambda: self._show_providers())
        h.addWidget(self.btn_keys)

        self.btn_trans_opts = QToolButton()
        self.btn_trans_opts.setProperty("variant", "iconbox")
        self._ic(self.btn_trans_opts, "settings", "text2", 16)
        self.btn_trans_opts.setFixedSize(34, 34)
        self.btn_trans_opts.setToolTip("خيارات الترجمة: نطاق الأسطر · حجم الدفعة · الحماية")
        self.btn_trans_opts.setPopupMode(QToolButton.InstantPopup)
        self.btn_trans_opts.setCursor(Qt.PointingHandCursor)
        self.btn_trans_opts.setMenu(self._build_translation_options_menu())
        h.addWidget(self.btn_trans_opts)
        h.addSpacing(4)

        # ⑤ الترجمة
        self.btn_translate = self._btn("ابدأ الترجمة", "play", "primary", "ابدأ ترجمة الملف (F5)", size=13)
        self.btn_translate.setObjectName("btn_start")
        self.btn_translate.setMinimumWidth(40)
        self.btn_translate.clicked.connect(self._start_translation)
        self.btn_translate.setEnabled(False)
        self._start_glow = _StartGlow(self.btn_translate)
        h.addWidget(self.btn_translate)
        self.btn_pause = self._icon_btn("pause", "إيقاف مؤقت / متابعة", "iconbox", "text2", 34, 14)
        self.btn_pause.clicked.connect(self._pause_translation)
        self.btn_pause.setEnabled(False)
        h.addWidget(self.btn_pause)
        self.btn_stop = self._icon_btn("stop", "إيقاف الترجمة (Esc)", "iconbox", "danger", 34, 13)
        self.btn_stop.setObjectName("btn_stop")
        self.btn_stop.clicked.connect(self._stop_translation)
        self.btn_stop.setEnabled(False)
        h.addWidget(self.btn_stop)
        h.addSpacing(2)

        # ⑥ المزيد
        self.btn_more = QToolButton()
        self.btn_more.setProperty("variant", "icon")
        self._ic(self.btn_more, "more", "text2", 18)
        self.btn_more.setFixedSize(34, 34)
        self.btn_more.setToolTip("أوامر إضافية")
        self.btn_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_more.setCursor(Qt.PointingHandCursor)
        self._more_menu = QMenu(self.btn_more)
        self.btn_more.setMenu(self._more_menu)
        h.addWidget(self.btn_more)
        self._topbar = bar
        return bar

    def _menu_panel(self, menu, widget, label):
        wa = QWidgetAction(menu)
        wa.setText(label)
        wa.setDefaultWidget(widget)
        menu.addAction(wa)
        return wa

    def _build_translation_options_menu(self):
        menu = QMenu(self)
        panel = QWidget()
        panel.setMinimumWidth(300)
        g = QGridLayout(panel)
        g.setContentsMargins(14, 12, 14, 12)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)

        g.addWidget(self._label("خيارات الترجمة", "PanelTitle"), 0, 0, 1, 4)
        g.addWidget(self._label("نطاق الأسطر", "FieldLabel"), 1, 0, 1, 4)
        g.addWidget(self._label("من", "Muted2"), 2, 0)
        self.spn_start = QSpinBox()
        self.spn_start.setRange(1, 999999)
        self.spn_start.setValue(1)
        self.spn_start.setFixedHeight(32)
        self.spn_start.setToolTip("من السطر")
        g.addWidget(self.spn_start, 2, 1)
        g.addWidget(self._label("إلى", "Muted2"), 2, 2)
        self.spn_end = QSpinBox()
        self.spn_end.setRange(0, 999999)
        self.spn_end.setValue(0)
        self.spn_end.setFixedHeight(32)
        self.spn_end.setToolTip("إلى السطر (0 = حتى النهاية)")
        g.addWidget(self.spn_end, 2, 3)
        g.addWidget(self._label("0 في الحقل الثاني = حتى آخر سطر", "Muted"), 3, 0, 1, 4)

        g.addWidget(self._hsep(), 4, 0, 1, 4)
        g.addWidget(self._label("حجم الدفعة", "FieldLabel"), 5, 0, 1, 2)
        self.spn_batch = QSpinBox()
        self.spn_batch.setRange(1, 500)
        self.spn_batch.setValue(50)
        self.spn_batch.setFixedHeight(32)
        self.spn_batch.setToolTip(
            "عدد السطور في كل دفعة ترجمة\n"
            "صغير (1-10) = أبطأ لكن أدق — مناسب لـ LM Studio\n"
            "كبير (50-100) = أسرع — مناسب لـ Google/OpenAI")
        self.spn_batch.valueChanged.connect(self._on_batch_size_changed)
        g.addWidget(self.spn_batch, 5, 2, 1, 2)
        g.addWidget(self._label("صغير = أدق (LM Studio) · كبير = أسرع (Google/OpenAI)", "Muted"),
                    6, 0, 1, 4)

        g.addWidget(self._hsep(), 7, 0, 1, 4)
        self.chk_protection = QCheckBox("حماية الرموز والمتغيرات والوسوم")
        self.chk_protection.setToolTip("تفعيل/إيقاف حماية placeholders والوسوم أثناء الترجمة")
        self.chk_protection.setChecked(True)
        self.chk_protection.stateChanged.connect(self._toggle_protection)
        g.addWidget(self.chk_protection, 8, 0, 1, 4)

        g.addWidget(self._hsep(), 9, 0, 1, 4)
        g.addWidget(self._label("سياق الذكاء الاصطناعي", "FieldLabel"), 10, 0, 1, 4)
        self._lbl_ai_ctx = self._label("", "Muted")
        self._lbl_ai_ctx.setWordWrap(True)
        g.addWidget(self._lbl_ai_ctx, 11, 0, 1, 3)
        self.btn_ai_context = self._btn("تعديل…", "brain", "ghost", "سياق الترجمة والأسلوب", h=30, size=15)

        _self_ref = weakref.ref(self)

        def _open_ctx():
            menu.hide()

            def _run_ctx():
                w = _self_ref()
                if w is None or getattr(w, "_shutting_down", False):
                    return
                try:
                    w._show_ai_context_dialog()
                except RuntimeError:
                    _swallowed()

            QTimer.singleShot(0, _run_ctx)
        self.btn_ai_context.clicked.connect(_open_ctx)
        g.addWidget(self.btn_ai_context, 11, 3)
        menu.aboutToShow.connect(self._refresh_ai_context_indicator)
        self._menu_panel(menu, panel, "خيارات الترجمة")
        return menu

    def _refresh_ai_context_indicator(self):
        """سطر الحالة في «خيارات الترجمة» + تلميح قائمة المزوّد."""
        lbl = getattr(self, "_lbl_ai_ctx", None)
        if lbl is None:
            return
        try:
            from translation_engine.ai_context import AIContextStore, CONTEXT_AWARE_PROVIDERS
            store = AIContextStore.from_config(self.config.get("ai_context", None))
            store.profile_for_file(self.current_file)
            st = store.settings_for_file(self.current_file)
            code = TranslationEngine.PROVIDERS.get(self.cmb_provider.currentText(), "google")
        except Exception:
            _swallowed()
            return
        if not st.enabled:
            text = "معطّل"
        else:
            from translation_engine.ai_context import DIALECTS
            text = "مفعّل · {}".format(dict((d[0], d[1]) for d in DIALECTS).get(st.dialect, "الفصحى"))
            if code not in CONTEXT_AWARE_PROVIDERS:
                text += " — لا يُستخدم مع {}".format(self.cmb_provider.currentText())
        lbl.setText(text)

    def _build_empty_state(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.addStretch(1)

        zone = DropZone()
        zone.setMaximumWidth(720)
        zone.setMinimumHeight(380)
        zv = QVBoxLayout(zone)
        zv.setContentsMargins(40, 40, 40, 36)
        zv.setSpacing(12)
        zv.setAlignment(Qt.AlignHCenter)

        badge = IconBadge("folder-open", 76)
        zv.addWidget(badge, 0, Qt.AlignHCenter)
        zv.addSpacing(6)
        t = self._label("ابدأ مشروع ترجمة جديداً", "EmptyTitle")
        t.setAlignment(Qt.AlignCenter)
        zv.addWidget(t)
        s = self._label("اسحب ملف اللعبة وأفلته هنا، أو اختر ملفاً أو مجلداً من جهازك", "EmptySub")
        s.setAlignment(Qt.AlignCenter)
        s.setWordWrap(True)
        zv.addWidget(s)
        zv.addSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        b1 = self._btn("فتح ملف", "file", "primary", "Ctrl+O", h=40)
        b1.setMinimumWidth(150)
        b1.clicked.connect(self._open_file)
        b2 = self._btn("فتح مجلد", "folder", None, "", h=40)
        b2.setMinimumWidth(150)
        b2.clicked.connect(self._open_folder)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch()
        zv.addLayout(row)
        zv.addSpacing(18)

        cap = self._label("الصيغ المدعومة", "SectionLabel")
        cap.setAlignment(Qt.AlignCenter)
        zv.addWidget(cap)
        chips_wrap = QWidget()
        cg = QGridLayout(chips_wrap)
        cg.setContentsMargins(0, 0, 0, 0)
        cg.setHorizontalSpacing(6)
        cg.setVerticalSpacing(6)
        per_row = 6
        for i, f in enumerate(SUPPORTED_FORMATS):
            l = self._label(f, "FormatChip")
            l.setAlignment(Qt.AlignCenter)
            cg.addWidget(l, i // per_row, i % per_row)
        zv.addWidget(chips_wrap, 0, Qt.AlignHCenter)
        zv.addSpacing(10)
        # اختصارات بشكل مفاتيح لوحة المفاتيح
        hint = QWidget()
        hint.setObjectName("ShortcutHints")
        hl = QHBoxLayout(hint)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        for i, (k, cap_txt) in enumerate((("Ctrl+O", "فتح ملف"), ("Ctrl+K", "لوحة الأوامر"),
                                          ("F5", "بدء الترجمة"))):
            if i:
                dot = self._label("·", "KbdCaption")
                hl.addSpacing(6)
                hl.addWidget(dot)
                hl.addSpacing(6)
            kb = self._label(k, "Kbd")
            hl.addWidget(kb)
            hl.addWidget(self._label(cap_txt, "KbdCaption"))
        zv.addWidget(hint, 0, Qt.AlignHCenter)

        hz = QHBoxLayout()
        hz.addStretch()
        hz.addWidget(zone, 10)
        hz.addStretch()
        outer.addLayout(hz)
        outer.addStretch(1)
        return page

    def _build_workspace(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(0)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        # بطاقة الجدول
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self._build_table_header())

        self.table = QTableView()
        self.table.setModel(self.entries_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setHighlightSections(False)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter | Qt.AlignAbsolute)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setMinimumSectionSize(48)
        self.table.setColumnWidth(0, 54)
        self.table.setColumnWidth(1, 170)
        # عرض عمود الحالة من أوسع كبسولة فعلية («متخطّى» ≈71px) لا رقم ثابت
        self.table.setColumnWidth(4, status_column_width(
            self.table, STATUS_LABELS.values(), pad=10, minimum=92))
        from ui.main_window.table_columns import TableColumnHelper
        self._col_layout_helper = TableColumnHelper(self.table, self, default_key_w=170)
        self._col_layout_helper.apply()
        self.table.setMouseTracking(True)
        self.table.setToolTipDuration(8000)
        self.table.selectionModel().selectionChanged.connect(self._on_select)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)

        self._num_delegate = ProPlainDelegate(self.table)
        self.table.setItemDelegateForColumn(0, self._num_delegate)
        self._key_delegate = ProKeyHighlightDelegate(self.table)
        self.table.setItemDelegateForColumn(1, self._key_delegate)
        self._syntax_delegate = ProSyntaxDelegate(self.table)
        self.table.setItemDelegateForColumn(2, self._syntax_delegate)
        self._inline_delegate = ProInlineEditDelegate(self.table, self.entries, self)
        self._inline_delegate.committed.connect(self._on_inline_committed)
        self.table.setItemDelegateForColumn(3, self._inline_delegate)
        self._status_delegate = StatusPillDelegate(self.table)
        self.table.setItemDelegateForColumn(4, self._status_delegate)
        self._apply_table_wrap(bool(self.config.get("table_wrap", False)), save=False)
        cv.addWidget(self.table, 1)
        splitter.addWidget(card)
        self._table_card = card

        # لوحة التحرير
        splitter.addWidget(self._build_editor_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        # لوحة محتويات الحزم (Unity/Unreal/PSB) — مخفية حتى تُفتح حزمة
        self.bundle_panel = BundlePanel()
        self.bundle_panel.setVisible(False)
        self.bundle_panel.assetsSelected.connect(self._on_bundle_assets_selected)
        self.bundle_panel.genericToggled.connect(self._on_bundle_generic_toggled)
        self.bundle_panel.fontsRequested.connect(self._on_bundle_fonts_requested)
        splitter.insertWidget(0, self.bundle_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setCollapsible(0, True)

        # لوحة المشروع متعدد الملفات (شجرة مجلدات وتقدم إجمالي) — مخفية حتى يُفتح مجلد
        self.folder_project = None
        self.folder_panel = FolderProjectPanel(self)
        self.folder_panel.setVisible(False)
        self.folder_panel.fileRequested.connect(self._on_folder_file_requested)
        self.folder_panel.searchRequested.connect(lambda: self._show_folder_search(0))
        self.folder_panel.consistencyRequested.connect(lambda: self._show_folder_search(1))
        self.folder_panel.closedRequested.connect(self._close_folder_project)
        splitter.insertWidget(0, self.folder_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setCollapsible(0, True)

        splitter.setSizes([0, 0, 820, 380])
        self._main_splitter = splitter
        self._bundle_timer = QTimer(self)
        self._bundle_timer.setSingleShot(True)
        self._bundle_timer.setInterval(400)
        self._bundle_timer.timeout.connect(self._refresh_bundle_progress)

        v.addWidget(splitter, 1)
        return page

    def _set_trans_align_left(self, on, save=True):
        """يقلب محاذاة صندوق الترجمة وحده بين اليمين واليسار. اتجاه القراءة يبقى كما هو (العربي
        RTL فلا تقفز علامات الترقيم) — المحاذاة فقط، ليبدأ العربي تحت الإنجليزي للمقارنة."""
        self._trans_align_left = bool(on)
        b = getattr(self, "btn_trans_align", None)
        if b is not None:
            self._themed_icons[:] = [x for x in self._themed_icons if x[0] is not b]
            self._ic(b, "dir-rtl" if on else "dir-ltr", "accent" if on else "text2", 14)
            b.setToolTip("الترجمة الآن على اليسار — انقر لإعادتها إلى اليمين" if on else
                         "اجعل الترجمة على اليسار تحت النص الإنجليزي — لمقارنتهما بسهولة")
        if getattr(self, "txt_translated", None) is not None:
            self._enforce_ltr_translation()
        if save and getattr(self, "config", None) is not None:
            try:
                self.config.set("trans_align_left", bool(on))
                self.config.save()
            except Exception:
                _swallowed()

    def _set_editor_enabled(self, on):
        for w in (self.btn_apply, self.btn_translate_this, self.btn_restore, self.btn_skip,
                  self.txt_translated, self.btn_prev_row, self.btn_next_row):
            w.setEnabled(on)

    def _build_compat_widgets(self):
        """ودجتس يعتمد عليها المنطق القديم ولا مكان ظاهراً لها في التصميم الجديد."""
        holder = QWidget(self)
        holder.setVisible(False)
        self._compat_holder = holder

        # أوامر ثانوية — تظهر كعناصر في قائمة «المزيد» (حالة التفعيل تُعكس تلقائياً)
        self.btn_save_progress = QPushButton("حفظ التقدّم", holder)
        self.btn_save_progress.clicked.connect(self._save_progress_manual)
        self.btn_save_progress.setEnabled(False)
        self.btn_export_untranslated = QPushButton("تصدير غير المترجم…", holder)
        self.btn_export_untranslated.clicked.connect(self._export_untranslated)
        self.btn_export_untranslated.setEnabled(False)
        self.btn_import_translation = QPushButton("استيراد ترجمة…", holder)
        self.btn_import_translation.clicked.connect(self._import_translation_txt)
        self.btn_import_translation.setEnabled(False)
        self.btn_glossary_fix = QPushButton(holder)
        self.btn_glossary_fix.clicked.connect(self._apply_glossary_to_all)
        self.btn_glossary_fix.setEnabled(False)
        self.btn_detect_pattern = QPushButton(holder)
        self.btn_detect_pattern.clicked.connect(self._manual_detect_pattern)
        self.btn_detect_pattern.setEnabled(False)

        # فلتر قديم (القائمة المنسدلة) — المرشحات الآن في الشريط الجانبي
        self.cmb_filter = QComboBox(holder)
        for k, _i, lbl, _a in FILTERS_STATUS:
            self.cmb_filter.addItem(lbl, k)
        for k, _i, lbl in FILTERS_SMART:
            self.cmb_filter.addItem(lbl, k)
        self.cmb_filter.currentIndexChanged.connect(
            lambda i: self._on_nav_filter(self.cmb_filter.itemData(i) or "all"))

        # تسميات معلومات الملف (يكتبها المنطق القديم؛ نعرضها بتصميم الشرائح)
        self.lbl_file_info = QLabel("", holder)
        self.lbl_stats = QLabel("", holder)

        # قائمة «المزيد»
        m = self._more_menu
        def mirror(btn, text, icon_name, shortcut=None):
            act = m.addAction(_icon(icon_name, _ThemeState.t("text2"), 16), text, btn.click)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
                act.setShortcutContext(Qt.WidgetShortcut)
            _EnableMirror(btn, act)
            return act
        mirror(self.btn_save_progress, "حفظ التقدّم الآن", "bookmark", "Ctrl+Shift+S")
        for _txt, _ic, _fn in (("تصدير التقدّم إلى ملف…", "upload", self._export_progress),
                               ("فتح ملف تقدّم…", "download", self._import_progress),
                               ("معالج تحديث اللعبة (ترحيل من نسخة سابقة)…", "refresh", self._open_game_update_wizard),
                               ("ابدأ هذا الملف من جديد…", "refresh", self._start_over)):
            _a = m.addAction(_icon(_ic, _ThemeState.t("text2"), 16), _txt, _fn)
            _EnableMirror(self.btn_save_progress, _a)
        m.addSeparator()
        mirror(self.btn_export_untranslated, "تصدير الأسطر غير المترجمة…", "upload")
        _act_num = m.addAction(_icon("upload", _ThemeState.t("text2"), 16),
                               "تصدير غير المترجم مرقّماً — للذكاء الاصطناعي…",
                               lambda: self._export_untranslated(numbered=True))
        _act_num.setToolTip("كل سطر يبدأ برقمه، فتعود الترجمة إلى سطرها حتى لو سقط سطر أو تغيّر الترتيب")
        _EnableMirror(self.btn_export_untranslated, _act_num)
        mirror(self.btn_import_translation, "استيراد ترجمة من ملف…", "download")
        m.addSeparator()
        self.act_protection = m.addAction("حماية الرموز أثناء الترجمة")
        self.act_protection.setCheckable(True)
        self.act_protection.setChecked(True)
        self.act_protection.toggled.connect(self._toggle_protection_from_menu)
        m.addSeparator()
        m.addAction(_icon("command", _ThemeState.t("text2"), 16), "لوحة الأوامر…", self._show_palette)
        m.addAction(_icon("key", _ThemeState.t("text2"), 16), "المزوّدون ومفاتيح API…",
                    lambda: self._show_providers())
        m.addAction(_icon("settings", _ThemeState.t("text2"), 16), "الإعدادات…", self._show_settings)

        # مؤشرات/أدوات قديمة لم تعد بحاجة لمكان ظاهر
        self._tb_labels = []
        self._tb_secondary = [self.btn_save_progress, self.btn_export_untranslated,
                              self.btn_import_translation]
        self._act_protection_chk = None
        self._toolbar = None

    def _build_statusbar(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        sb.setFixedHeight(30)

        self.lbl_status = QLabel("جاهز للعمل")
        sb.addWidget(self.lbl_status, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedWidth(170)
        self.progress_bar.setFixedHeight(6)
        sb.addPermanentWidget(self.progress_bar)

        self.lbl_counter = QLabel("")
        self.lbl_counter.setObjectName("lbl_counter")
        self.lbl_counter.setMinimumWidth(110)
        self.lbl_counter.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sb.addPermanentWidget(self.lbl_counter)
        self.lbl_sb_counter = QLabel("")
        self.lbl_sb_counter.setVisible(False)

        # مؤشر الحفظ التلقائي — لا حاجة لزر «حفظ التقدّم»
        self.lbl_autosave = QLabel("")
        self.lbl_autosave.setObjectName("Muted")
        self.lbl_autosave.setVisible(False)
        self.lbl_autosave.setMinimumWidth(1)      # لا يرفع الحد الأدنى لعرض النافذة
        sb.addPermanentWidget(self.lbl_autosave)
        self._autosave_label_timer = QTimer(self)
        self._autosave_label_timer.setInterval(15_000)
        self._autosave_label_timer.timeout.connect(self._refresh_autosave_label)
        self._autosave_label_timer.start()

        self.lbl_fix_indicator = QLabel("")
        self.lbl_fix_indicator.setToolTip("الإصلاح للعبة عند الحفظ مُفعَّل — يمكن تغييره من الإعدادات")
        sb.addPermanentWidget(self.lbl_fix_indicator)

        brand = QLabel("  v{}  ".format(_APP_VERSION))
        brand.setObjectName("Muted")
        sb.addPermanentWidget(brand)

    def _refresh_autosave_label(self):
        lbl = getattr(self, "lbl_autosave", None)
        if lbl is None:
            return
        if not (self.current_file and self.entries):
            lbl.setVisible(False)
            return
        last = getattr(self, "_last_progress_save", None)
        if getattr(self, "is_translating", False):
            text = "يُحفظ تلقائياً أثناء الترجمة"
        elif getattr(self, "_dirty", False):
            text = "تغييرات جديدة · تُحفظ تلقائياً"
        elif last:
            secs = max(0, int(time.time() - last))
            when = "الآن" if secs < 60 else ("قبل {} د".format(secs // 60) if secs < 3600
                                             else "قبل {} س".format(secs // 3600))
            text = "محفوظ تلقائياً · " + when
        else:
            lbl.setVisible(False)
            return
        lbl.setText(text)
        try:
            lbl.setToolTip("التقدم يُحفظ تلقائياً — Ctrl+Shift+S للحفظ الآن\n{}".format(
                self._progress_path() or ""))
        except Exception:
            _swallowed()
        lbl.setVisible(True)

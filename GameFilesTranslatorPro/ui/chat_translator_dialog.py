#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مترجم المحادثة — ترجمة مجانية عبر ChatGPT / Gemini / Claude في المتصفح (بلا مفتاح API).

نافذة غير حاجبة (تبقى مفتوحة وأنت تتصفّح الجدول):
  ① الطلب: يُولَّد تلقائياً لدفعة من الأسطر — المكرر يُرسل مرة واحدة، والأكواد محمية ⟪1⟫،
     ومعه مصطلحات القاموس الموجودة في الدفعة وسياق المشروع («سياق الترجمة والأسلوب»).
  ② الرد: «لصق وتطبيق» — يُفحص كل سطر؛ السليم يُطبَّق فوراً (وينتشر إلى نسخه المكررة
     ويُحفظ في ذاكرة الترجمة ويُسجَّل في التراجع)، والمعطوب يصبح «طلب إصلاح» جاهزاً في الحافظة.
  بعد التطبيق تُجهَّز الدفعة التالية وتُنسخ تلقائياً ⇒ الدورة: لصق ← تطبيق ← لصق.

المنطق في utils/chat_batch.py. النافذة القديمة AIChatDialog باقية للواجهة الكلاسيكية.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import List, Optional

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QKeySequence, QShortcut, QActionGroup
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from utils import chat_batch as C

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None



from ui.chat_translator_session import (  # noqa: F401 — إعادة تصدير للتوافق
    CFG_KEY, DEFAULTS, OPTION_LABELS, PRESETS, TITLE, ChatSessionMixin, _LEFT,
    _fmt, _iso, _lines_ar,
)

class ChatTranslatorDialog(ChatSessionMixin, QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.config = getattr(win, "config", None)
        self._mode = "light" if getattr(win, "_ui_mode", "dark") == "light" else "dark"
        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setModal(False)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(1180, 760)
        self.setMinimumSize(880, 600)

        self.prefs = dict(DEFAULTS)
        self.prefs.update(self._load_prefs())
        self.batch: Optional[C.Batch] = None
        self._entries_ref = None
        self._done: set = set()          # أسطر طُبّقت في هذه الجلسة
        self._skipped: set = set()       # أسطر تخطّاها المستخدم في هذه الجلسة
        self._session_total = 0
        self._batch_no = 0
        self._undo_token = None
        self._last_applied: List[int] = []
        self._kept: List[int] = []
        self._last_batch_no = 0
        self._repair = False

        self._apply_theme()
        self._build()
        self._load_ui_prefs()

    def event(self, ev):
        # العودة إلى النافذة بعد تراجع أو تعديل أو فتح ملف آخر في النافذة الرئيسية ⇒ دفعة محدَّثة
        if ev.type() == QEvent.WindowActivate and getattr(self, "txt_prompt", None) is not None:
            try:
                self.sync_with_file()
            except Exception:
                _swallowed()
        return super().event(ev)

    # ── بيئة ─────────────────────────────────────────────────────
    @property
    def entries(self):
        return getattr(self.win, "entries", None) or []

    def _tok(self, key, default="#8a94a8"):
        try:
            return T.tok(self._mode)[key]
        except Exception:
            _swallowed()
            return default

    def _load_prefs(self) -> dict:
        try:
            v = self.config.get(CFG_KEY, {}) if self.config is not None else {}
            return {k: v[k] for k in DEFAULTS if isinstance(v, dict) and k in v}
        except Exception:
            _swallowed()
            return {}

    def _save_prefs(self):
        if self.config is None:
            return
        p = dict(self.prefs)
        p.update(batch=self.spn_batch.value(), budget=self.budget(),
                 scope=self.cmb_scope.currentIndex(),
                 style=self.cmb_style.currentIndex(), lang=self.cmb_lang.currentText(),
                 auto_next=self.chk_auto.isChecked(), system=self.txt_system.toPlainText(),
                 system_on=self.btn_system.isChecked())
        self.prefs = p
        try:
            self.config.set(CFG_KEY, p)
            self.config.save()
        except Exception:
            _swallowed()

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QLabel#CTitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#CSub { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#CCap { color: %(text2)s; font-size: 9pt; font-weight: 600; background: transparent; padding-left: 6px; padding-right: 2px; }
                QLabel#CNote { color: %(text3)s; font-size: 8.5pt; background: transparent; }
                QLabel#CBatch { color: %(text)s; font-weight: 600; background: transparent; }
                QLabel#CStep { background: %(accent_soft)s; color: %(accent)s; border-radius: 11px;
                               font-weight: 700; font-size: 9pt; }
                QLabel#CStepTitle { font-weight: 700; font-size: 10.5pt; background: transparent; }
                QFrame#CCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QFrame#CBar { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QPlainTextEdit#CText { background: %(editor_bg)s; border: 1px solid %(border)s;
                                       border-radius: 8px; padding: 6px; color: %(text)s; }
                QPlainTextEdit#CSys { background: %(bg3)s; border: 1px solid %(border2)s; border-radius: 8px; }
                QFrame#CRes[kind="ok"] { background: %(success_soft)s; border: 1px solid %(success)s; border-radius: 10px; }
                QFrame#CRes[kind="warn"] { background: %(warning_soft)s; border: 1px solid %(warning)s; border-radius: 10px; }
                QFrame#CRes[kind="err"] { background: %(danger_soft)s; border: 1px solid %(danger)s; border-radius: 10px; }
                QFrame#CRes[kind="info"] { background: %(accent_soft)s; border: 1px solid %(accent_line)s; border-radius: 10px; }
                QLabel#CResText { background: transparent; color: %(text)s; }
                QToolButton#CChip { background: %(bg3)s; border: 1px solid %(border2)s; border-radius: 13px;
                                    padding: 3px 10px; color: %(text2)s; }
                QToolButton#CChip:hover { background: %(bg4)s; }
                QToolButton#CChip:checked { background: %(accent_soft)s; border-color: %(accent_line)s;
                                            color: %(accent)s; font-weight: 600; }
                QProgressBar#CProg { background: %(bg3)s; border: none; border-radius: 3px; max-height: 6px; }
                QProgressBar#CProg::chunk { background: %(success)s; border-radius: 3px; }
            """ % tk)
        except Exception:
            _swallowed()

    # ── عناصر صغيرة ──────────────────────────────────────────────
    def _btn(self, text, icon=None, variant="ghost", h=32, tip=""):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if tip:
            b.setToolTip(tip)
        if icon and _icon is not None:
            try:
                k = {"primary": "on_accent", "success": "on_accent"}.get(variant, "text2")
                b.setIcon(_icon(icon, self._tok(k), 15, disabled_color=self._tok("text3")))
                b.setIconSize(QSize(15, 15))
            except Exception:
                _swallowed()
        return b

    def _label(self, text="", name=None, wrap=False):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setAlignment(_LEFT)
        lab.setWordWrap(wrap)
        return lab

    def _step_head(self, n, title):
        h = QHBoxLayout()
        h.setSpacing(8)
        s = QLabel(str(n))
        s.setObjectName("CStep")
        s.setFixedSize(22, 22)
        s.setAlignment(Qt.AlignCenter)
        h.addWidget(s)
        h.addWidget(self._label(title, "CStepTitle"))
        return h

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)

        # الرأس
        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("message", self._tok("accent"), 20))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        tbox.addWidget(self._label(TITLE, "CTitle"))
        tbox.addWidget(self._label("ترجمة مجانية عبر {} أو {} أو {} في المتصفح — بلا مفتاح {}\u200f".format(
            _iso("ChatGPT"), _iso("Gemini"), _iso("Claude"), _iso("API")), "CSub"))
        head.addLayout(tbox)
        head.addStretch(1)
        self.btn_context = self._btn("سياق المشروع", "brain", tip="اسم اللعبة والنوع والنبرة ودليل الأسلوب")
        self.btn_context.clicked.connect(self._open_context)
        head.addWidget(self.btn_context)
        root.addLayout(head)

        # شريط الإعدادات
        bar = QFrame()
        bar.setObjectName("CBar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(10, 8, 10, 8)
        hb.setSpacing(6)
        hb.addWidget(self._label("اللغة", "CCap"))
        self.cmb_lang = QComboBox()
        self.cmb_lang.setFixedHeight(32)
        self.cmb_lang.setMinimumWidth(165)
        self.cmb_lang.setMaximumWidth(190)
        try:
            from translation_engine.translator import TranslationEngine
            self.cmb_lang.addItems(C.chat_language_names(TranslationEngine.SUPPORTED_LANGUAGES))
        except Exception:
            _swallowed()
            self.cmb_lang.addItems(C.chat_language_names(["العربية", "English"]))
        hb.addWidget(self.cmb_lang)
        hb.addWidget(self._label("أسطر الدفعة", "CCap"))
        self.spn_batch = QSpinBox()
        # السقف من utils.chat_batch (مصدر واحد للواجهتين)
        self.spn_batch.setRange(5, C.MAX_BATCH_LINES)
        self.spn_batch.setSingleStep(5)
        self.spn_batch.setFixedHeight(32)
        self.spn_batch.setFixedWidth(64)
        self.spn_batch.setToolTip(
            "عدد النصوص المختلفة في كل دفعة (حتى {}). 30–60 مناسب لأغلب المواقع، "
            "والقيم الكبيرة أسرع لكن الرد قد يُقسَّم تلقائياً إن تجاوز الحدّ الآمن "
            "لنموذجك.".format(C.MAX_BATCH_LINES))
        hb.addWidget(self.spn_batch)
        hb.addWidget(self._label("حجم الردّ", "CCap"))
        self.cmb_budget = QComboBox()
        self.cmb_budget.addItems(["\u202b" + name + "\u202c" for name, _ in C.BUDGET_PRESETS])
        self.cmb_budget.setFixedHeight(32)
        self.cmb_budget.setMinimumWidth(185)
        self.cmb_budget.setToolTip(
            "كم نصاً يتحمّله ردّ نموذجك. اختيار أكبر من قدرة النموذج يجعل الردّ يُقطع "
            "فتظهر «أسطر ناقصة» — اختر «آمن» عند الشك، أو «كبير» لنماذج 16k خرج.")
        self.cmb_budget.currentIndexChanged.connect(self._on_batch_option)
        hb.addWidget(self.cmb_budget)
        hb.addWidget(self._label("الأسطر", "CCap"))
        self.cmb_scope = QComboBox()
        self.cmb_scope.addItems(list(C.SCOPES_AR))
        self.cmb_scope.setFixedHeight(32)
        self.cmb_scope.setMinimumWidth(130)
        hb.addWidget(self.cmb_scope)
        hb.addWidget(self._label("التعليمات", "CCap"))
        self.cmb_style = QComboBox()
        self.cmb_style.addItems(["\u202b" + s + "\u202c" for s in C.PROMPT_STYLES_AR])
        self.cmb_style.setFixedHeight(32)
        self.cmb_style.setMinimumWidth(175)
        self.cmb_style.setToolTip("مختصرة: نتائج ممتازة مع أغلب النماذج · مفصّلة: نصوص فيها وسوم كثيرة · "
                                  "بالعربية: التعليمات نفسها بالعربية")
        hb.addWidget(self.cmb_style)
        hb.addStretch(1)
        self.btn_system = QToolButton()
        self.btn_system.setObjectName("CChip")
        self.btn_system.setText("تعليمات إضافية")
        self.btn_system.setCheckable(True)
        self.btn_system.setCursor(Qt.PointingHandCursor)
        self.btn_system.setFixedHeight(28)
        hb.addWidget(self.btn_system)
        self.btn_opts = QToolButton()
        self.btn_opts.setProperty("variant", "ghost")
        self.btn_opts.setText("خيارات")
        self.btn_opts.setFixedHeight(32)
        self.btn_opts.setCursor(Qt.PointingHandCursor)
        self.btn_opts.setPopupMode(QToolButton.InstantPopup)
        self.btn_opts.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        if _icon is not None:
            self.btn_opts.setIcon(_icon("settings", self._tok("text2"), 15))
        self.btn_opts.setMenu(self._build_options_menu())
        hb.addWidget(self.btn_opts)
        root.addWidget(bar)

        # تعليمات إضافية (قابلة للطي)
        self.sys_box = QWidget()
        sl = QHBoxLayout(self.sys_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        pv = QVBoxLayout()
        pv.setSpacing(4)
        for name, text in PRESETS:
            b = QToolButton()
            b.setObjectName("CChip")
            b.setText(name)
            b.setToolTip(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _=False, t=text: self._add_preset(t))
            pv.addWidget(b)
        sl.addLayout(pv)
        self.txt_system = QPlainTextEdit()
        self.txt_system.setObjectName("CSys")
        self.txt_system.setPlaceholderText("تعليمات تُضاف في أول الطلب — مثال: أبقِ أسماء الشخصيات بالإنجليزية، "
                                           "وخاطب اللاعب بصيغة المذكر…")
        self.txt_system.setFixedHeight(84)
        sl.addWidget(self.txt_system, 1)
        self.sys_box.setVisible(False)
        root.addWidget(self.sys_box)

        # شريط الدفعة والتقدّم
        st = QHBoxLayout()
        st.setSpacing(10)
        self.lbl_batch = self._label("", "CBatch")
        st.addWidget(self.lbl_batch, 1)
        self.lbl_progress = self._label("", "CNote")
        st.addWidget(self.lbl_progress)
        self.prog = QProgressBar()
        self.prog.setObjectName("CProg")
        self.prog.setTextVisible(False)
        self.prog.setFixedWidth(180)
        self.prog.setFixedHeight(6)
        st.addWidget(self.prog)
        root.addLayout(st)

        # الخطوتان
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)

        c1 = QFrame()
        c1.setObjectName("CCard")
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(12, 10, 12, 12)
        v1.setSpacing(8)
        h1 = self._step_head(1, "الطلب — انسخه إلى المحادثة")
        h1.addStretch(1)
        self.btn_regen = self._btn("", "refresh", tip="توليد الطلب من جديد (بعد تغيير الخيارات)")
        self.btn_regen.setFixedWidth(34)
        self.btn_regen.clicked.connect(self._regen_clicked)
        h1.addWidget(self.btn_regen)
        self.btn_copy = self._btn("نسخ الطلب", "copy", "primary", tip="Ctrl+Shift+C")
        self.btn_copy.clicked.connect(self.copy_prompt)
        h1.addWidget(self.btn_copy)
        v1.addLayout(h1)
        self.txt_prompt = QPlainTextEdit()
        self.txt_prompt.setObjectName("CText")
        self.txt_prompt.setReadOnly(True)
        self.txt_prompt.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.txt_prompt.setFont(QFont("Consolas", 9))
        v1.addWidget(self.txt_prompt, 1)
        split.addWidget(c1)

        c2 = QFrame()
        c2.setObjectName("CCard")
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(12, 10, 12, 12)
        v2.setSpacing(8)
        h2 = self._step_head(2, "الرد — الصقه هنا")
        h2.addStretch(1)
        self.btn_clear = self._btn("", "trash", tip="مسح الرد")
        self.btn_clear.setFixedWidth(34)
        self.btn_clear.clicked.connect(lambda: self.txt_response.clear())
        h2.addWidget(self.btn_clear)
        self.btn_apply = self._btn("تطبيق", "check", tip="تطبيق الرد الملصوق (Ctrl+Enter)")
        self.btn_apply.clicked.connect(self.apply_response)
        h2.addWidget(self.btn_apply)
        self.btn_paste_apply = self._btn("لصق وتطبيق", "clipboard", "primary",
                                         tip="يلصق الرد من الحافظة ويطبّقه (Ctrl+Shift+V)")
        self.btn_paste_apply.clicked.connect(self.paste_and_apply)
        h2.addWidget(self.btn_paste_apply)
        v2.addLayout(h2)
        self.txt_response = QPlainTextEdit()
        self.txt_response.setObjectName("CText")
        self.txt_response.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.txt_response.setFont(QFont("Consolas", 10))
        self.txt_response.setPlaceholderText("الصق رد النموذج هنا — الصيغة: رقم|الترجمة\n"
                                             "مثال:\n12|ابدأ اللعبة\n13|الإعدادات")
        self.txt_response.textChanged.connect(self._update_buttons)
        v2.addWidget(self.txt_response, 1)
        split.addWidget(c2)
        split.setSizes([560, 520])
        root.addWidget(split, 1)

        # النتيجة
        self.res = QFrame()
        self.res.setObjectName("CRes")
        self.res.setProperty("kind", "info")
        rl = QHBoxLayout(self.res)
        rl.setContentsMargins(12, 8, 12, 8)
        rl.setSpacing(10)
        self.res_icon = QLabel()
        self.res_icon.setFixedSize(18, 18)
        self.res_icon.setStyleSheet("background: transparent;")
        rl.addWidget(self.res_icon, 0, Qt.AlignTop)
        self.res_text = self._label("", "CResText", wrap=True)
        self.res_text.setTextFormat(Qt.RichText)
        rl.addWidget(self.res_text, 1)
        root.addWidget(self.res)

        # التذييل
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.chk_auto = QToolButton()
        self.chk_auto.setObjectName("CChip")
        self.chk_auto.setCheckable(True)
        self.chk_auto.setText("بعد التطبيق: جهّز الدفعة التالية وانسخها")
        self.chk_auto.setToolTip("الدورة تصبح: لصق ← تطبيق ← لصق في المحادثة")
        self.chk_auto.setCursor(Qt.PointingHandCursor)
        self.chk_auto.setFixedHeight(28)
        foot.addWidget(self.chk_auto)
        foot.addStretch(1)
        self.btn_skip = self._btn("تخطّي هذه الدفعة", "skip", tip="لا تُترجم هذه الأسطر الآن وانتقل للتالية")
        self.btn_skip.clicked.connect(self.skip_batch)
        foot.addWidget(self.btn_skip)
        self.btn_undo = self._btn("تراجع عن آخر دفعة", "undo")
        self.btn_undo.clicked.connect(self.undo_last)
        self.btn_undo.setEnabled(False)
        foot.addWidget(self.btn_undo)
        self.btn_close = self._btn("إغلاق", None, "ghost")
        self.btn_close.clicked.connect(self.close)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

        for seq, fn in (("Ctrl+Shift+C", self.copy_prompt), ("Ctrl+Shift+V", self.paste_and_apply),
                        ("Ctrl+Return", self.apply_response), ("Ctrl+Enter", self.apply_response)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

        self.btn_system.toggled.connect(self._on_system_toggled)
        self.cmb_lang.currentIndexChanged.connect(self._on_prompt_option)
        self.cmb_style.currentIndexChanged.connect(self._on_prompt_option)
        self.spn_batch.valueChanged.connect(self._on_batch_option)
        self.cmb_scope.currentIndexChanged.connect(self._on_scope_changed)
        self._sys_timer = QTimer(self)
        self._sys_timer.setSingleShot(True)
        self._sys_timer.setInterval(500)
        self._sys_timer.timeout.connect(self.regenerate)
        self.txt_system.textChanged.connect(self._sys_timer.start)
        self.chk_auto.toggled.connect(lambda *_: self._save_prefs())

    def _build_options_menu(self):
        m = QMenu(self)
        self._opt_actions = {}
        for key, text, tip in OPTION_LABELS:
            a = m.addAction(text)
            a.setCheckable(True)
            a.setToolTip(tip)
            a.setStatusTip(tip)
            a.toggled.connect(lambda on, k=key: self._set_opt(k, on))
            self._opt_actions[key] = a
        m.setToolTipsVisible(True)
        m.addSeparator()
        sub = m.addMenu("شكل الرمز المحمي")
        grp = QActionGroup(sub)
        grp.setExclusive(True)
        self._ph_actions = []
        for i, (label, _fmt_) in enumerate(C.PH_STYLES):
            a = sub.addAction(label + ("   (افتراضي)" if i == 0 else ""))
            a.setCheckable(True)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, i=i: self._set_opt("ph", i))
            self._ph_actions.append(a)
        return m

    def _load_ui_prefs(self):
        p = self.prefs
        widgets = (self.cmb_lang, self.spn_batch, self.cmb_scope, self.cmb_style, self.txt_system,
                   self.btn_system, self.chk_auto)
        for w in widgets:
            w.blockSignals(True)
        try:
            lang = p.get("lang") or ""
            if not lang and hasattr(self.win, "cmb_target"):
                lang = self.win.cmb_target.currentText()
            if lang and self.cmb_lang.findText(lang) >= 0:
                self.cmb_lang.setCurrentText(lang)
            self.spn_batch.setValue(int(p.get("batch", 40) or 40))
            want = int(p.get("budget", C.DEFAULT_BUDGET) or C.DEFAULT_BUDGET)
            idx = next((i for i, (_n, v) in enumerate(C.BUDGET_PRESETS) if int(v) == want), 1)
            self.cmb_budget.setCurrentIndex(idx)
            self.cmb_scope.setCurrentIndex(max(0, min(2, int(p.get("scope", 0) or 0))))
            self.cmb_style.setCurrentIndex(max(0, min(2, int(p.get("style", 0) or 0))))
            self.txt_system.setPlainText(str(p.get("system", "") or ""))
            self.btn_system.setChecked(bool(p.get("system_on")))
            self.sys_box.setVisible(bool(p.get("system_on")))
            self.chk_auto.setChecked(bool(p.get("auto_next", True)))
            for k, a in self._opt_actions.items():
                a.blockSignals(True)
                a.setChecked(bool(p.get(k, DEFAULTS[k])))
                a.blockSignals(False)
            ph = int(p.get("ph", 0) or 0)
            if 0 <= ph < len(self._ph_actions):
                self._ph_actions[ph].setChecked(True)
        finally:
            for w in widgets:
                w.blockSignals(False)
        # تحديد في الجدول عند الفتح ⇒ «المحددة» تلقائياً
        try:
            sel = self.win._get_selected_entry_indices()
            if len(sel) > 1:
                self.cmb_scope.blockSignals(True)
                self.cmb_scope.setCurrentIndex(C.SCOPE_SELECTED)
                self.cmb_scope.blockSignals(False)
        except Exception:
            _swallowed()

    # ── تغيير الخيارات ───────────────────────────────────────────
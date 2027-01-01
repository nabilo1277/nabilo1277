#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الإعدادات — نافذة واحدة بالعربية، بأقسام واضحة، ولا شيء فيها بلا أثر.

  الترجمة       السرعة (سريع / متوازن / آمن) · حجم الدفعة (1 = سطراً بسطر) · الذاكرة التقريبية
  التحرير       الرموز المقفلة · حفظ تعديلاتي في الذاكرة · النشر إلى التكرارات · لوحة الذاكرة
  الملف والحفظ  ترميز الحفظ · إصلاح للعبة عند الحفظ
  المزوّدون     ملخّص المفاتيح + «إدارة المزوّدين» · «سياق الترجمة والأسلوب»
  المظهر        داكن / فاتح

ما حُذف من النافذة القديمة: إعدادات LM Studio المكررة (صارت في «المزوّدون ومفاتيح API»)،
مربّع تفعيل LM Studio الذي لم يكن يقرؤه أي جزء، البرومبت المخصص ومدير القوالب
(← «سياق الترجمة والأسلوب» لكل المزوّدين)، ومربّع «الترجمة المجمّعة» (← حجم الدفعة).

خيارات «التحرير» و«المظهر» تُطبَّق عبر دوال النافذة الرئيسية نفسها، فتبقى قوائمها متزامنة.
"""

from __future__ import annotations

import weakref

from utils.errors import swallowed as _swallowed

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QLineEdit, QScrollArea, QSpinBox,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from utils import app_settings as AS
from ui.qt_lifecycle import (
    dispose_dialog as _dispose_dialog,
    install_app_shutdown_hooks as _install_shutdown_hooks,
    safe_disconnect as _safe_disconnect,
)

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"

SEC_TRANSLATION, SEC_EDITING, SEC_FILE, SEC_PROVIDERS, SEC_LOOK = (
    "translation", "editing", "file", "providers", "look")


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


class SettingsDialog(QDialog):
    def __init__(self, parent, engine, config):
        super().__init__(parent)
        self.win = parent
        self.engine = engine
        self.config = config
        self._tearing_down = False
        self._nav_handler = None
        self._mode = "light" if getattr(parent, "_ui_mode", "dark") == "light" else "dark"
        self.setWindowTitle("الإعدادات")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(880, 680)
        self.setMinimumSize(720, 480)
        self.values = AS.snapshot(config)
        self._sections = []          # [(id, title)]
        _install_shutdown_hooks()
        self._apply_theme()
        self._build()
        self._load()

    # ── بيئة ─────────────────────────────────────────────────────
    def _tok(self, key, default="#8a94a8"):
        try:
            return T.tok(self._mode)[key]
        except Exception:
            _swallowed()
            return default

    def _has(self, *names) -> bool:
        return all(callable(getattr(self.win, n, None)) for n in names)

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QLabel#STitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#SSub { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#SPage { font-size: 12pt; font-weight: 700; background: transparent; }
                QLabel#SCardTitle { font-weight: 700; font-size: 10.5pt; background: transparent; color: %(text)s; }
                QLabel#SDesc { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#SHint { color: %(accent)s; font-size: 9pt; background: transparent; }
                QFrame#SCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QFrame#SSep { background: %(border)s; max-height: 1px; min-height: 1px; border: none; }
                QListWidget#SNav { background: transparent; border: none; outline: none; }
                QListWidget#SNav::item { padding: 9px 10px; border-radius: 9px; color: %(text2)s; margin: 1px 0; }
                QListWidget#SNav::item:hover { background: %(bg3)s; }
                QListWidget#SNav::item:selected { background: %(accent_soft)s; color: %(accent)s; font-weight: 600; }
                QToolButton#SSeg { background: %(bg3)s; border: 1px solid %(border2)s; padding: 6px 14px;
                                   color: %(text2)s; border-radius: 9px; }
                QToolButton#SSeg:hover { background: %(bg4)s; }
                QToolButton#SSeg:checked { background: %(accent_soft)s; border-color: %(accent_line)s;
                                           color: %(accent)s; font-weight: 600; }
                QToolButton#SSeg:disabled { color: %(text3)s; background: transparent; border-color: %(border)s; }
                QScrollArea#SScroll { background: transparent; border: none; }
                QWidget#SPageBody { background: transparent; }
            """ % tk)
        except Exception:
            _swallowed()

    # ── عناصر ────────────────────────────────────────────────────
    def _label(self, text="", name=None, wrap=False):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setAlignment(_LEFT)
        lab.setWordWrap(wrap)
        lab.setTextFormat(Qt.PlainText)   # «<b>» في الأوصاف نصّ وليس تنسيقاً
        return lab

    def _btn(self, text, icon=None, variant="ghost", h=34):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                k = {"primary": "on_accent", "success": "on_accent"}.get(variant, "text2")
                b.setIcon(_icon(icon, self._tok(k), 15))
                b.setIconSize(QSize(15, 15))
            except Exception:
                _swallowed()
        return b

    def _card(self, title, desc=""):
        card = QFrame()
        card.setObjectName("SCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(8)
        v.addWidget(self._label(title, "SCardTitle"))
        if desc:
            v.addWidget(self._label(desc, "SDesc", wrap=True))
        return card, v

    def _sep(self):
        f = QFrame()
        f.setObjectName("SSep")
        return f

    def _toggle(self, v, title, desc):
        chk = QCheckBox(title)
        chk.setCursor(Qt.PointingHandCursor)
        v.addWidget(chk)
        d = self._label(desc, "SDesc", wrap=True)
        d.setContentsMargins(28, 0, 0, 2)
        v.addWidget(d)
        return chk

    def _segmented(self, options, on_change=None):
        row = QHBoxLayout()
        row.setSpacing(6)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        btns = {}
        wself = weakref.ref(self)
        cb_name = getattr(on_change, "__name__", "") if on_change is not None else ""
        use_self_method = bool(cb_name and getattr(self, cb_name, None) == on_change)
        wfn = (
            None if (on_change is None or use_self_method)
            else (weakref.WeakMethod(on_change) if hasattr(on_change, "__self__") else None)
        )
        for oid, text in options:
            b = QToolButton(self)
            b.setObjectName("SSeg")
            b.setText(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumWidth(96)
            grp.addButton(b)
            row.addWidget(b)
            btns[oid] = b
            if on_change is not None:
                if use_self_method:
                    def _on_toggled(checked, o=oid, ref=wself, name=cb_name):
                        dlg = ref()
                        if checked and dlg is not None and not dlg._tearing_down:
                            getattr(dlg, name)(o)
                    b.toggled.connect(_on_toggled)
                elif wfn is not None:
                    def _on_toggled_weak(checked, o=oid, ref=wfn):
                        fn = ref()
                        if checked and fn is not None:
                            fn(o)
                    b.toggled.connect(_on_toggled_weak)
                else:
                    def _on_toggled_fn(checked, o=oid, fn=on_change):
                        if checked:
                            fn(o)
                    b.toggled.connect(_on_toggled_fn)
        row.addStretch(1)
        return row, btns

    def _page(self, sid, title, icon):
        scroll = QScrollArea(self.stack)
        scroll.setObjectName("SScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(scroll)
        body.setObjectName("SPageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(4, 0, 10, 8)
        v.setSpacing(12)
        v.addWidget(self._label(title, "SPage"))
        scroll.setWidget(body)
        self.stack.addWidget(scroll)
        it = QListWidgetItem(title)
        if _icon is not None:
            try:
                it.setIcon(_icon(icon, self._tok("text2"), 16))
            except Exception:
                _swallowed()
        it.setData(Qt.UserRole, sid)
        self.nav.addItem(it)
        self._sections.append((sid, title))
        return v

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel(self)
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("settings", self._tok("accent"), 20))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(self._label("الإعدادات", "STitle"))
        tb.addWidget(self._label("كل خيارات البرنامج في مكان واحد — تُطبَّق عند «حفظ»", "SSub"))
        head.addLayout(tb)
        head.addStretch(1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.nav = QListWidget(self)
        self.nav.setObjectName("SNav")
        self.nav.setFixedWidth(180)
        self.nav.setIconSize(QSize(16, 16))
        self.nav.setLayoutDirection(Qt.LeftToRight)
        body.addWidget(self.nav)
        self.stack = QStackedWidget(self)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self._build_translation()
        if self._has("_set_locked_tags", "_set_tm_learn", "_set_auto_propagate", "_set_tm_panel_visible"):
            self._build_editing()
        self._build_file()
        self._build_providers()
        if self._has("_toggle_theme"):
            self._build_look()
        wself = weakref.ref(self)

        def _on_nav_row_changed(row, ref=wself):
            dlg = ref()
            if dlg is None or dlg._tearing_down:
                return
            stack = getattr(dlg, "stack", None)
            if stack is not None and 0 <= row < stack.count():
                stack.setCurrentIndex(row)

        self._nav_handler = _on_nav_row_changed
        self.nav.currentRowChanged.connect(_on_nav_row_changed)
        self.nav.setCurrentRow(0)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.lbl_foot = self._label("", "SDesc")
        foot.addWidget(self.lbl_foot, 1)
        self.btn_cancel = self._btn("إلغاء")
        self.btn_cancel.clicked.connect(self.reject)
        foot.addWidget(self.btn_cancel)
        self.btn_save = self._btn("حفظ", "check", "primary")
        self.btn_save.setMinimumWidth(110)
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        foot.addWidget(self.btn_save)
        root.addLayout(foot)

    def _build_translation(self):
        v = self._page(SEC_TRANSLATION, "الترجمة", "zap")

        card, cv = self._card("السرعة", "الانتظار بين طلبات الترجمة. إن ظهرت رسالة «طلبات كثيرة» أو حظر مؤقت فاختر «آمن».")
        row, self.seg_speed = self._segmented([(p[0], "{}  {}".format(p[1], _iso("{}s".format(p[2]))))
                                               for p in AS.SPEED_PRESETS], self._on_speed)
        cv.addLayout(row)
        self.lbl_speed = self._label("", "SHint", wrap=True)
        cv.addWidget(self.lbl_speed)
        v.addWidget(card)

        card, cv = self._card("حجم الدفعة", "عدد الأسطر في كل طلب. الحجم الأكبر أسرع، والحجم الصغير أدق مع النماذج المحلية.")
        r = QHBoxLayout()
        r.setSpacing(10)
        self.spn_batch = QSpinBox()
        self.spn_batch.setRange(AS.BATCH_MIN, AS.BATCH_MAX)
        self.spn_batch.setFixedHeight(34)
        self.spn_batch.setFixedWidth(96)
        self.spn_batch.valueChanged.connect(self._on_batch)
        r.addWidget(self.spn_batch)
        self.lbl_batch = self._label("", "SHint")
        r.addWidget(self.lbl_batch, 1)
        cv.addLayout(r)
        cv.addWidget(self._label("الحجم {} يعني سطراً بسطر (أبطأ)، و{} مناسب لأغلب المزوّدين. "
                                 "يظهر أيضاً في «خيارات الترجمة» بجانب زر البدء.".format(_iso("1"), _iso("20–50")),
                                 "SDesc", wrap=True))
        v.addWidget(card)

        card, cv = self._card("توازي الطلبات السحابية",
                              "عدد الدفعات أو الأسطر المحمية التي تُرسل معاً في الوقت نفسه للمزوّدات السحابية.")
        r = QHBoxLayout()
        r.setSpacing(10)
        self.spn_concurrency = QSpinBox()
        self.spn_concurrency.setRange(AS.CONCURRENCY_MIN, AS.CONCURRENCY_MAX)
        self.spn_concurrency.setFixedHeight(34)
        self.spn_concurrency.setFixedWidth(96)
        self.spn_concurrency.valueChanged.connect(self._on_concurrency)
        r.addWidget(self.spn_concurrency)
        self.lbl_concurrency = self._label("", "SHint")
        r.addWidget(self.lbl_concurrency, 1)
        cv.addLayout(r)
        cv.addWidget(self._label(
            "يتعطّل تلقائياً ({}) للمزوّدات المحلية ووضع السرعة «آمن»، ويتراجع عند ظهور تقييد الطلبات ({}).".format(
                _iso("1"), _iso("429")),
            "SDesc", wrap=True))
        v.addWidget(card)

        card, cv = self._card("الذاكرة التقريبية", "")
        self.chk_fuzzy = self._toggle(
            cv, "استعمال الجمل المشابهة من ذاكرة الترجمة أثناء الترجمة الآلية",
            "إن وُجدت جملة مشابهة بالنسبة المحددة تُستعمل ترجمتها بدل الإنترنت، ويُعلَّم السطر «تقريبي» لتراجعه.")
        r = QHBoxLayout()
        r.setSpacing(10)
        r.addSpacing(28)
        r.addWidget(self._label("أقل نسبة تشابه", "SDesc"))
        self.spn_fuzzy = QSpinBox()
        self.spn_fuzzy.setRange(AS.FUZZY_MIN, AS.FUZZY_MAX)
        self.spn_fuzzy.setSuffix("%")
        self.spn_fuzzy.setFixedHeight(32)
        self.spn_fuzzy.setFixedWidth(84)
        r.addWidget(self.spn_fuzzy)
        self.lbl_fuzzy = self._label("", "SHint")
        r.addWidget(self.lbl_fuzzy, 1)
        cv.addLayout(r)
        self.chk_fuzzy.toggled.connect(self._on_fuzzy)
        self.spn_fuzzy.valueChanged.connect(self._on_fuzzy)
        v.addWidget(card)

        card, cv = self._card("القاموس في برومبت الذكاء الاصطناعي", "")
        self.chk_glossary_prompt = self._toggle(
            cv, "حقن مصطلحات القاموس تلقائياً في تعليمات مزوّدي الـ API",
            "عند التفعيل تُرسَل المصطلحات المطابقة للأسطر تلقائياً مع تعليمات ChatGPT وClaude وGemini وDeepSeek وبقية مزوّدي الذكاء الاصطناعي.")
        v.addWidget(card)
        v.addStretch(1)

    def _build_editing(self):
        v = self._page(SEC_EDITING, "التحرير", "pen")
        card, cv = self._card("محرر الترجمة")
        self.chk_locked = self._toggle(
            cv, "رموز مقفلة في محرر الترجمة",
            "الوسوم والمتغيرات مثل {} و{} تُحمى من الحذف أو التعديل بالخطأ — {} لإدراج الرمز التالي.".format(
                _iso("{0}"), _iso("<b>"), _iso("F9")))
        cv.addWidget(self._sep())
        self.chk_panel = self._toggle(
            cv, "لوحة «الذاكرة والمصطلحات» تحت المحرر",
            "تطابقات ذاكرة الترجمة ومصطلحات القاموس للسطر الحالي — {} للإدراج.".format(_iso("Ctrl+1…5")))
        v.addWidget(card)
        card, cv = self._card("بعد تطبيق ترجمة سطر")
        self.chk_learn = self._toggle(
            cv, "حفظ تعديلاتي في ذاكرة الترجمة تلقائياً",
            "كل سطر تعدّله وتطبّقه يُضاف إلى الذاكرة فيُقترح لاحقاً في هذا الملف وغيره.")
        cv.addWidget(self._sep())
        self.chk_prop = self._toggle(
            cv, "نشر الترجمة إلى التكرارات",
            "الأسطر غير المترجمة ذات النص الأصلي نفسه تأخذ الترجمة فوراً (ضمن خطوة تراجع واحدة).")
        v.addWidget(card)
        v.addStretch(1)

    def _build_file(self):
        v = self._page(SEC_FILE, "الملف والحفظ", "save")
        card, cv = self._card("ترميز الحفظ", "اتركه «تلقائي» ما لم تكن اللعبة تحتاج ترميزاً معيّناً.")
        self.cmb_enc = QComboBox()
        self.cmb_enc.setFixedHeight(34)
        for code, label in AS.ENCODINGS:
            self.cmb_enc.addItem(label, code)
        self.cmb_enc.currentIndexChanged.connect(self._on_enc)
        cv.addWidget(self.cmb_enc)
        self.lbl_enc = self._label("", "SHint", wrap=True)
        cv.addWidget(self.lbl_enc)
        v.addWidget(card)

        # ── محرك اللعبة: يحدّد رموز الفحص (QA057) والمحارف المحجوزة ──
        card, cv = self._card("محرك اللعبة",
                              "يحدّد رموز المحرك التي لا يجوز أن تتغيّر في الترجمة "
                              "(مثل ^5 في GameMaker و\\C[2] في RPG Maker).")
        self.cmb_engine = QComboBox()
        self.cmb_engine.setFixedHeight(34)
        try:
            from qa.engine_codes import ENGINE_LABELS
            for code, label in ENGINE_LABELS:
                self.cmb_engine.addItem(label, code)
        except Exception:
            _swallowed()
            self.cmb_engine.addItem("عام", "generic")
        cv.addWidget(self.cmb_engine)
        self.txt_reserved = QLineEdit()
        self.txt_reserved.setFixedHeight(34)
        self.txt_reserved.setPlaceholderText("محارف محجوزة في هذه اللعبة — اتركه فارغاً لبلا فحص")
        self.txt_reserved.setToolTip(
            "محارف يحجزها محرك اللعبة أو بنك خطها (مثل | ~ # = ` ^).\n"
            "الفحص يُطلق فقط إذا أضافها المترجم ولم تكن في النص الأصلي.\n"
            "اتركه فارغاً — القائمة تختلف من لعبة لأخرى.")
        cv.addWidget(self.txt_reserved)
        self.lbl_engine = self._label("", "SHint", wrap=True)
        cv.addWidget(self.lbl_engine)
        self.cmb_engine.currentIndexChanged.connect(self._on_engine)
        self.txt_reserved.textChanged.connect(self._on_engine)
        v.addWidget(card)

        # ── مكان بيانات المستخدم (utils/app_paths) ──
        from utils.app_paths import data_dir, is_portable
        card, cv = self._card("مكان بياناتك",
                              "الإعدادات والأنماط والقاموس و«ما لا يُترجم» وذاكرة الترجمة تُحفظ هنا، "
                              "لا بجانب البرنامج — فتبقى عند تحديثه أو نقله."
                              + (" (وضع محمول: portable.txt بجانب البرنامج)" if is_portable() else ""))
        row = QHBoxLayout()
        self.data_dir_path = data_dir()
        self.lbl_data_dir = self._label("\u2066" + self.data_dir_path + "\u2069", "SHint", wrap=True)
        self.lbl_data_dir.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.lbl_data_dir, 1)
        self.btn_open_data = QPushButton("افتح المجلد")
        self.btn_open_data.setFixedHeight(32)
        self.btn_open_data.clicked.connect(self._open_data_dir)
        row.addWidget(self.btn_open_data)
        cv.addLayout(row)
        v.addWidget(card)

        v.addStretch(1)

    def _open_data_dir(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.data_dir_path))

    def _build_providers(self):
        v = self._page(SEC_PROVIDERS, "المزوّدون", "key")
        card, cv = self._card("المزوّدون ومفاتيح API")
        self.lbl_prov = self._label("", "SDesc", wrap=True)
        self.lbl_prov.setTextFormat(Qt.RichText)
        cv.addWidget(self.lbl_prov)
        r = QHBoxLayout()
        self.btn_providers = self._btn("إدارة المزوّدين ومفاتيح API", "key", "primary")
        self.btn_providers.clicked.connect(self._open_providers)
        r.addWidget(self.btn_providers)
        r.addStretch(1)
        cv.addLayout(r)
        v.addWidget(card)
        self._refresh_provider_summary()

        if self._has("_show_ai_context_dialog"):
            card, cv = self._card(
                "سياق الترجمة والأسلوب",
                "لغة الترجمة (الفصحى أو الدارجة المغربية) وملاحظات حرّة (أسماء لا تُترجم…). "
                "يُطبَّق مع كل مزوّدي الذكاء الاصطناعي ومع «مترجم المحادثة».")
            r = QHBoxLayout()
            self.btn_context = self._btn("تعديل السياق", "brain")
            self.btn_context.clicked.connect(self._open_context)
            r.addWidget(self.btn_context)
            r.addStretch(1)
            cv.addLayout(r)
            v.addWidget(card)
        v.addStretch(1)

    def _build_look(self):
        v = self._page(SEC_LOOK, "المظهر", "moon")
        card, cv = self._card("الوضع", "")
        r, self.seg_theme = self._segmented([("dark", "داكن"), ("light", "فاتح")])
        cv.addLayout(r)
        v.addWidget(card)
        v.addStretch(1)

    # ── القيم ────────────────────────────────────────────────────
    def _load(self):
        val = self.values
        self.seg_speed[val["speed"]].setChecked(True)
        self._on_speed(val["speed"])
        # حجم الدفعة: القيمة الحية في النافذة (قد تكون غُيّرت من «خيارات الترجمة»)
        size = val["batch_size"]
        try:
            size = int(self.win.spn_batch.value())
        except Exception:
            _swallowed()
        self.spn_batch.setValue(size)
        self._on_batch(size)
        conc = int(val.get("cloud_concurrency", AS.DEFAULT_CONCURRENCY))
        self.spn_concurrency.setValue(conc)
        self._on_concurrency(conc)
        self.chk_fuzzy.setChecked(val["tm_fuzzy"])
        self.spn_fuzzy.setValue(val["tm_fuzzy_threshold"])
        self._on_fuzzy()
        self.chk_glossary_prompt.setChecked(bool(val.get("glossary_in_prompt", True)))
        i = self.cmb_enc.findData(val["encoding"])
        if i < 0:
            self.cmb_enc.addItem(val["encoding"], val["encoding"])
            i = self.cmb_enc.count() - 1
        self.cmb_enc.setCurrentIndex(i)
        self._on_enc()
        i = self.cmb_engine.findData(val.get("engine_profile", "generic"))
        self.cmb_engine.setCurrentIndex(max(0, i))
        self.txt_reserved.setText(str(val.get("reserved_chars", "") or ""))
        self._on_engine()
        if hasattr(self, "chk_locked"):
            live = getattr(self.win, "_locked_tags_on", None)
            self.chk_locked.setChecked(bool(live()) if callable(live) else val["locked_tags"])
            self.chk_panel.setChecked(val["tm_panel_visible"])
            self.chk_learn.setChecked(val["tm_learn_edits"])
            live = getattr(self.win, "_auto_propagate_on", None)
            self.chk_prop.setChecked(bool(live()) if callable(live) else val["auto_propagate"])
        if hasattr(self, "seg_theme"):
            cur = "light" if getattr(self.win, "_ui_mode", val["theme"]) == "light" else "dark"
            self.seg_theme[cur].setChecked(True)

    def current_values(self) -> dict:
        out = dict(self.values)
        out["speed"] = next((k for k, b in self.seg_speed.items() if b.isChecked()), AS.DEFAULT_SPEED)
        out["batch_size"] = self.spn_batch.value()
        out["cloud_concurrency"] = self.spn_concurrency.value()
        out["tm_fuzzy"] = self.chk_fuzzy.isChecked()
        out["tm_fuzzy_threshold"] = self.spn_fuzzy.value()
        out["glossary_in_prompt"] = self.chk_glossary_prompt.isChecked()
        out["encoding"] = self.cmb_enc.currentData() or ""
        out["engine_profile"] = self.cmb_engine.currentData() or "generic"
        out["reserved_chars"] = self.txt_reserved.text().strip()
        if hasattr(self, "chk_locked"):
            out["locked_tags"] = self.chk_locked.isChecked()
            out["tm_panel_visible"] = self.chk_panel.isChecked()
            out["tm_learn_edits"] = self.chk_learn.isChecked()
            out["auto_propagate"] = self.chk_prop.isChecked()
        if hasattr(self, "seg_theme"):
            out["theme"] = "light" if self.seg_theme["light"].isChecked() else "dark"
        return out

    # ── أوصاف حيّة ───────────────────────────────────────────────
    def _on_speed(self, sid):
        for pid, name, d, desc in AS.SPEED_PRESETS:
            if pid == sid:
                self.lbl_speed.setText(desc)

    def _on_batch(self, n):
        n = int(n)
        if n <= 1:
            self.lbl_batch.setText("سطراً بسطر")
        elif n <= 10:
            self.lbl_batch.setText("دفعات صغيرة — مناسبة لـ {}".format(_iso("LM Studio / Ollama")))
        elif n <= 80:
            self.lbl_batch.setText("مناسب لأغلب المزوّدين")
        else:
            self.lbl_batch.setText("دفعات كبيرة — أسرع، لكن الأخطاء تُعاد سطراً سطراً")

    def _on_concurrency(self, n):
        n = int(n)
        if n <= 1:
            self.lbl_concurrency.setText("تسلسلي — طلب واحد في كل مرة")
        elif n <= 4:
            self.lbl_concurrency.setText("متوازن وسريع لأغلب المزوّدات السحابية")
        else:
            self.lbl_concurrency.setText("توازٍ عالٍ — مناسب للمفاتيح المدفوعة ذات الحصة الكبيرة")

    def _on_fuzzy(self, *_):
        on = self.chk_fuzzy.isChecked()
        self.spn_fuzzy.setEnabled(on)
        p = self.spn_fuzzy.value()
        if not on:
            self.lbl_fuzzy.setText("المطابقة التامة فقط")
        elif p >= 90:
            self.lbl_fuzzy.setText("شبه تامة — نتائج قليلة ودقيقة")
        elif p >= 80:
            self.lbl_fuzzy.setText("موصى به")
        else:
            self.lbl_fuzzy.setText("نتائج أكثر — تحتاج مراجعة دقيقة")

    def _on_enc(self, *_):
        code = self.cmb_enc.currentData() or ""
        if not code:
            self.lbl_enc.setText("يُحفظ الملف بنفس ترميزه الأصلي (ومع BOM إن كان فيه).")
        elif code in ("cp1256", "cp1252", "latin-1", "ascii"):
            self.lbl_enc.setText("ترميز قديم — تأكّد أن اللعبة تحتاجه، فبعضها لا يعرض العربية به.")
        else:
            self.lbl_enc.setText("كل الملفات ستُحفظ بـ {} مهما كان ترميزها الأصلي.".format(_iso(code)))

    def _on_engine(self, *_):
        """وصف حيّ: ما الذي يفحصه ملف المحرك المختار؟"""
        prof = self.cmb_engine.currentData() or "generic"
        res = self.txt_reserved.text().strip()
        try:
            from qa import engine_codes as ec
            n = len(ec.patterns(prof))
            sample = " · ".join(ec.codes("^5 & # \\C[2] {0} %s", prof)[:4])
        except Exception:
            _swallowed()
            n, sample = 0, ""
        if prof == "generic":
            txt = "رموز الصيغة العامة فقط (مثل {0} و%s و<b>). اختر محرك اللعبة لدقة أكبر.".format("{0}")
        else:
            txt = "يفحص الآن {0} نمط رموز، منها: {1}".format(n, sample or "—")
        if res:
            txt += " · محارف محجوزة: " + " ".join(res)
        else:
            txt += " · لا فحص للمحارف المحجوزة."
        self.lbl_engine.setText(txt)

    # ── أزرار ────────────────────────────────────────────────────
    def show_section(self, sid):
        for i, (s, _t) in enumerate(self._sections):
            if s == sid:
                self.nav.setCurrentRow(i)
                return True
        return False

    def _refresh_provider_summary(self):
        try:
            from translation_engine import provider_registry as R
            from translation_engine.translator import TranslationEngine as TE
            have = [R.label_for(p) for p in R.KEY_IDS if TE.get_api_key(p)]
            try:
                from utils.secret_store import get_store
                sec = get_store().describe_ar()
            except Exception:
                _swallowed()
                sec = ""
            txt = "<div dir='rtl'><b>{}</b> مزوّداً متاحاً. ".format(len(R.SPECS))
            txt += ("بمفتاح محفوظ: " + "، ".join(_iso(h) for h in have)) if have else "لا يوجد مفتاح محفوظ بعد."
            if sec:
                txt += "<br>{}".format(sec)
            self.lbl_prov.setText(txt + "</div>")
        except Exception:
            _swallowed()
            self.lbl_prov.setText("")

    def _open_providers(self):
        if self._has("_show_providers"):
            self.win._show_providers()
        else:
            try:
                from ui.providers_dialog import ProvidersDialog
                label = ""
                try:
                    label = self.win.cmb_provider.currentText()
                except Exception:
                    _swallowed()
                dlg = ProvidersDialog(self, self.config, label)
                if hasattr(self.win, "_use_provider_label"):
                    dlg.use_requested.connect(self.win._use_provider_label)
                try:
                    dlg.exec()
                finally:
                    _dispose_dialog(dlg)
            except Exception as exc:
                QMessageBox.warning(self, "المزوّدون", str(exc))
        self._refresh_provider_summary()

    def _open_context(self):
        try:
            self.win._show_ai_context_dialog()
        except Exception:
            _swallowed()

    def teardown(self):
        """تفكيك آمن للإشارات والمراجع المتبادلة قبل الحذف المؤجّل (PySide6 6.12+)."""
        if self._tearing_down:
            return
        self._tearing_down = True
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
            _safe_disconnect(getattr(nav, "currentRowChanged", None), self._nav_handler)
        stack = getattr(self, "stack", None)
        if stack is not None:
            try:
                stack.blockSignals(True)
            except RuntimeError:
                _swallowed()
        for attr, sig_name in (
            ("btn_cancel", "clicked"),
            ("btn_save", "clicked"),
            ("spn_batch", "valueChanged"),
            ("spn_concurrency", "valueChanged"),
            ("chk_fuzzy", "toggled"),
            ("spn_fuzzy", "valueChanged"),
            ("cmb_enc", "currentIndexChanged"),
            ("cmb_engine", "currentIndexChanged"),
            ("txt_reserved", "textChanged"),
            ("btn_open_data", "clicked"),
            ("btn_providers", "clicked"),
            ("btn_context", "clicked"),
        ):
            w = getattr(self, attr, None)
            if w is not None:
                _safe_disconnect(getattr(w, sig_name, None))
        for btns in (getattr(self, "seg_speed", None), getattr(self, "seg_theme", None)):
            if isinstance(btns, dict):
                for b in btns.values():
                    _safe_disconnect(getattr(b, "toggled", None))
        self._nav_handler = None
        self.win = None

    def done(self, result):
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
        try:
            super().done(result)
        finally:
            if nav is not None and not self._tearing_down:
                try:
                    nav.blockSignals(False)
                except RuntimeError:
                    _swallowed()

    def closeEvent(self, event):
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
        try:
            super().closeEvent(event)
        finally:
            if nav is not None and not self._tearing_down:
                try:
                    nav.blockSignals(False)
                except RuntimeError:
                    _swallowed()

    def _save(self):
        vals = self.current_values()
        AS.save(self.config, vals, self.engine)
        w = self.win
        # حجم الدفعة: عبر عنصر «خيارات الترجمة» حتى يبقى الاثنان متطابقين
        spn = getattr(w, "spn_batch", None)
        if spn is not None:
            try:
                if spn.value() != vals["batch_size"]:
                    spn.setValue(vals["batch_size"])          # ← _on_batch_size_changed
                else:
                    w._on_batch_size_changed(vals["batch_size"])
            except Exception:
                _swallowed()
        if hasattr(self, "chk_locked"):
            try:
                w._set_locked_tags(vals["locked_tags"])
                act = getattr(w, "act_tm_panel", None)
                if bool(self.config.get("tm_panel_visible", True)) != vals["tm_panel_visible"] or \
                        (act is not None and act.isChecked() != vals["tm_panel_visible"]):
                    w._set_tm_panel_visible(vals["tm_panel_visible"])
                act = getattr(w, "act_tm_learn", None)
                if act is not None and act.isChecked() != vals["tm_learn_edits"]:
                    act.blockSignals(True)
                    act.setChecked(vals["tm_learn_edits"])
                    act.blockSignals(False)
                if bool(self.config.get("tm_learn_edits", True)) != vals["tm_learn_edits"]:
                    w._set_tm_learn(vals["tm_learn_edits"])
                if w._auto_propagate_on() != vals["auto_propagate"]:
                    w._set_auto_propagate(vals["auto_propagate"])
            except Exception:
                _swallowed()
        try:
            self.config.save()
        except Exception:
            _swallowed()
        if hasattr(self, "seg_theme"):
            cur = "light" if getattr(w, "_ui_mode", "dark") == "light" else "dark"
            if vals["theme"] != cur:
                try:
                    w._toggle_theme()
                except Exception:
                    _swallowed()
        self.accept()

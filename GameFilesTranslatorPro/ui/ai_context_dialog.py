"""نافذة «سياق الترجمة والأسلوب»: لغة الترجمة (الفصحى / العربية البسيطة / الدارجة المغربية)
+ أسلوب اللعبة (النوع · النبرة · مخاطبة اللاعب · عدد الأسطر المجاورة) + ملاحظات.

ما يعمل تلقائياً في الخلفية دون إعداد: مفتاح السطر وترجمات الأسطر المجاورة
(لاختيار المعنى الصحيح واتساق المصطلحات).  يُرسل كل ذلك مع مزوّدي الذكاء
الاصطناعي ومع «مترجم المحادثة».  مزوّدو الترجمة الآلية (Google/DeepL/…) يترجمون
بالفصحى دائماً.
"""
from __future__ import annotations

from utils.errors import swallowed as _swallowed

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QToolButton, QButtonGroup, QVBoxLayout,
                               QWidget)

from translation_engine.ai_context import (CONTEXT_AWARE_PROVIDERS, DEFAULT_PROFILE, DIALECTS, GENRES,
                                           PLAYER_ADDRESS, TONES, AIContextSettings, AIContextStore)

# عدد الأسطر المجاورة المرسلة للنموذج قبل الدفعة وبعدها (للفهم فقط — لا تُترجم)
NEIGHBOR_CHOICES = (
    (0, "بلا أسطر مجاورة"),
    (1, "سطر واحد قبل وبعد"),
    (2, "سطران قبل وبعد"),
    (3, "ثلاثة أسطر قبل وبعد — للحوار"),
)

try:  # الأيقونات والألوان متاحة في الواجهة الاحترافية؛ الكلاسيكية تعمل بدونها
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _RLI, _PDI = "\u2066", "\u2067", "\u2069"

# مثال ثابت يوضّح الفرق
EXAMPLE_SOURCE = "Where are you going? Let's go now!"
EXAMPLES = {
    "msa": "إلى أين أنت ذاهب؟ لنذهب الآن!",
    "simple": "إلى أين تذهب؟ هيا بنا الآن!",
    "darija": "فين غادي؟ يالاه نمشيو دابا!",
}


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


class AIContextDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self._win = window
        self._mode = "light" if getattr(window, "_ui_mode", "dark") == "light" else "dark"
        self.setWindowTitle("سياق الترجمة والأسلوب")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(640, 700)
        self.setMinimumWidth(560)          # الارتفاع الأدنى من المحتوى نفسه (لا ضغط للأزرار والمثال)

        self._store = AIContextStore.from_config(window.config.get("ai_context", None))
        self._file = getattr(window, "current_file", "") or ""
        self._settings = self._store.settings_for_file(self._file)
        self._apply_theme()
        self._build()
        self._load()
        self._refresh_provider_hint()
        # خطوط الثيم (CTgt 12pt…) تُطبَّق عند أول عرض، بعد حساب أحجام التخطيط ⇒ كانت بطاقة
        # «لغة الترجمة» تُضغط فيركب المثال على مربّع الاختيار. نطبّقها الآن ونثبّت الارتفاع.
        for wd in [self] + self.findChildren(QWidget):
            wd.ensurePolished()
        self._lang_card.setMinimumHeight(self._lang_card.sizeHint().height())
        self.lbl_style_note.setVisible(True)                # احسب الارتفاع مع سطر التنبيه ظاهراً
        self._style_card.setMinimumHeight(self._style_card.sizeHint().height())
        self._sync_style_enabled()
        self.setMinimumHeight(self.minimumSizeHint().height())   # لا تصغير يُركّب العناصر
        self._sized = True

    # ── بيئة ─────────────────────────────────────────────────────
    def _tok(self, key, default="#8a94a8"):
        try:
            return T.tok(self._mode)[key]
        except Exception:
            _swallowed()
            return default

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QLabel#CTitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#CSub, QLabel#CDesc { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#CCardTitle { font-weight: 700; font-size: 10.5pt; background: transparent; color: %(text)s; }
                QFrame#CCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QFrame#CExample { background: %(bg3)s; border: 1px solid %(border2)s; border-radius: 9px; }
                QLabel#CSrc { color: %(text3)s; background: transparent; }
                QLabel#CTgt { color: %(text)s; font-size: 12pt; font-weight: 600; background: transparent; }
                QLabel#CWarn { background: rgba(245,166,35,0.12); color: %(warning)s;
                               border: 1px solid rgba(245,166,35,0.35); border-radius: 9px; padding: 8px 12px; }
                QToolButton#CSeg { background: %(bg3)s; border: 1px solid %(border2)s; padding: 7px 18px;
                                   color: %(text2)s; border-radius: 10px; font-size: 11pt; }
                QToolButton#CSeg:hover { background: %(bg4)s; }
                QToolButton#CSeg:checked { background: %(accent_soft)s; border-color: %(accent_line)s;
                                           color: %(accent)s; font-weight: 700; }
            """ % tk)
        except Exception:
            _swallowed()

    def _label(self, text="", name=None, wrap=False):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setAlignment(_LEFT)
        lab.setWordWrap(wrap)
        lab.setTextFormat(Qt.PlainText)
        return lab

    def _btn(self, text, icon=None, variant="ghost"):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(34)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                b.setIcon(_icon(icon, self._tok("on_accent" if variant == "primary" else "text2"), 15))
                b.setIconSize(QSize(15, 15))
            except Exception:
                _swallowed()
        return b

    def _card(self, title):
        card = QFrame()
        card.setObjectName("CCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 10, 16, 10)
        v.setSpacing(7)
        v.addWidget(self._label(title, "CCardTitle"))
        return card, v

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 12, 20, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("brain", self._tok("accent"), 20))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(self._label("سياق الترجمة والأسلوب", "CTitle"))
        tb.addWidget(self._label("يُطبَّق مع مزوّدي الذكاء الاصطناعي ومع «مترجم المحادثة»", "CSub"))
        head.addLayout(tb)
        head.addStretch(1)
        root.addLayout(head)

        self._provider_hint = self._label("", "CWarn", wrap=True)
        # heightForWidth في التخطيط الأعلى يضغط بطاقة «لغة الترجمة» تحت حدّها الأدنى (تراكب).
        # نوقفه ونثبّت الارتفاع من النص عند أضيق عرض (انظر _refresh_provider_hint).
        sp = self._provider_hint.sizePolicy()
        sp.setHeightForWidth(False)
        self._provider_hint.setSizePolicy(sp)
        self._provider_hint.hide()
        root.addWidget(self._provider_hint)

        # لغة الترجمة
        card, v = self._card("لغة الترجمة العربية")
        self._lang_card = card
        row = QHBoxLayout()
        row.setSpacing(8)
        self._grp = QButtonGroup(self)
        self._grp.setExclusive(True)
        self.seg_dialect = {}
        for did, label, _instr in DIALECTS:
            b = QToolButton()
            b.setObjectName("CSeg")
            b.setText(label)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumWidth(150)
            b.toggled.connect(lambda on, d=did: on and self._on_dialect(d))
            self._grp.addButton(b)
            row.addWidget(b)
            self.seg_dialect[did] = b
        row.addStretch(1)
        v.addLayout(row)

        ex = QFrame()
        ex.setObjectName("CExample")
        ev = QVBoxLayout(ex)
        ev.setContentsMargins(12, 8, 12, 10)
        ev.setSpacing(2)
        ev.addWidget(self._label("مثال: " + _iso(EXAMPLE_SOURCE), "CSrc"))
        self.lbl_example = self._label("", "CTgt")
        self.lbl_example.setMinimumHeight(30)      # خط 12pt من الثيم يُطبَّق بعد حساب الحجم
        ev.addWidget(self.lbl_example)
        ex.setMinimumHeight(68)
        v.addWidget(ex)

        self.chk_short = QCheckBox(_RLI + "أزرار وقوائم قصيرة بلا «ال» — «خروج» بدل «الخروج»" + _PDI)
        self.chk_short.setCursor(Qt.PointingHandCursor)
        self.chk_short.setToolTip("ولا تُضاف «ال» في باقي النصوص إلا عند الحاجة")
        v.addWidget(self.chk_short)
        root.addWidget(card)

        # أسلوب اللعبة: كانت هذه القيم ثابتة (عام · فصحى مبسّطة · مذكّر · سطر واحد) ولا تظهر
        card, v = self._card("أسلوب اللعبة")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        def combo(title, tip, choices, row, col):
            lab = self._label(title, "CDesc")
            cb = QComboBox()
            cb.setCursor(Qt.PointingHandCursor)
            cb.setMinimumHeight(30)
            cb.setToolTip(tip)
            for cid, text in choices:
                cb.addItem(text, cid)
            grid.addWidget(lab, row * 2, col)
            grid.addWidget(cb, row * 2 + 1, col)
            return cb, lab

        self.cmb_genre, _ = combo(
            "نوع اللعبة", "يحسم معنى الكلمات الملتبسة: Spirit في لعبة رعب غيرها في لعبة رياضة",
            [(g[0], g[1]) for g in GENRES], 0, 0)
        self.cmb_tone, self.lbl_tone = combo(
            "النبرة", "أسلوب الصياغة العام", [(t[0], t[1]) for t in TONES], 0, 1)
        self.cmb_address, self.lbl_address = combo(
            "مخاطبة اللاعب", "الصيغة التي يُخاطَب بها اللاعب: «هل أنت متأكد؟» / «هل أنتِ متأكدة؟»",
            [(a[0], a[1]) for a in PLAYER_ADDRESS], 1, 0)
        self.cmb_neighbors, _ = combo(
            "الأسطر المجاورة", "تُرسل للنموذج ليفهم من يتكلم وعمّ الحديث — كل سطر إضافي يكبّر الطلب قليلاً",
            NEIGHBOR_CHOICES, 1, 1)
        v.addLayout(grid)
        self.lbl_style_note = self._label("", "CDesc", wrap=True)
        self.lbl_style_note.hide()
        v.addWidget(self.lbl_style_note)
        self._style_card = card
        root.addWidget(card)

        # ملاحظات
        card, v = self._card("ملاحظات (اختياري)")
        v.addWidget(self._label("تعليمات إضافية بأي لغة: أسماء لا تُترجم، مصطلحات ثابتة، أسلوب خاص…",
                                "CDesc"))
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setPlaceholderText(
            "مثال:\n"
            "لا تترجم أسماء الشخصيات: " + _iso("Geralt, Ciri") + "\n"
            "الكلمة " + _iso("HP") + " = الصحة")
        self.txt_notes.setMinimumHeight(58)
        v.addWidget(self.txt_notes, 1)
        root.addWidget(card, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.chk_enabled = QCheckBox("تفعيل السياق")
        self.chk_enabled.setCursor(Qt.PointingHandCursor)
        self.chk_enabled.setToolTip("عند الإيقاف يترجم النموذج كل سطر دون أي تعليمات إضافية")
        foot.addWidget(self.chk_enabled)
        foot.addStretch(1)
        self.btn_cancel = self._btn("إلغاء")
        self.btn_cancel.clicked.connect(self.reject)
        foot.addWidget(self.btn_cancel)
        self.btn_save = self._btn("حفظ", "check", "primary")
        self.btn_save.setMinimumWidth(110)
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        foot.addWidget(self.btn_save)
        root.addLayout(foot)

    # ── القيم ────────────────────────────────────────────────────
    def _load(self):
        s = self._settings
        self.seg_dialect.get(s.dialect, self.seg_dialect["msa"]).setChecked(True)
        self._on_dialect(s.dialect if s.dialect in self.seg_dialect else "msa")
        self.txt_notes.setPlainText(s.notes)
        self.chk_enabled.setChecked(bool(s.enabled))
        self.chk_short.setChecked(bool(s.short_labels))
        self._set_combo(self.cmb_genre, s.genre, "general")
        self._set_combo(self.cmb_tone, s.tone, "msa_clear")
        self._set_combo(self.cmb_address, s.player_address, "masc")
        self._set_combo(self.cmb_neighbors, int(s.neighbors or 0), 1)
        self._sync_style_enabled()

    @staticmethod
    def _set_combo(cb, value, default):
        i = cb.findData(value)
        if i < 0:
            i = cb.findData(default)
        cb.setCurrentIndex(max(0, i))

    def _sync_style_enabled(self):
        """تعليمات الدارجة تحلّ محل النبرة والمخاطبة، والعربية البسيطة محل النبرة — عطّل ما لا أثر له."""
        if not hasattr(self, "cmb_tone"):
            return
        d = self.current_dialect()
        tone_on = d == "msa"
        addr_on = d != "darija"
        for w in (self.cmb_tone, self.lbl_tone):
            w.setEnabled(tone_on)
        for w in (self.cmb_address, self.lbl_address):
            w.setEnabled(addr_on)
        if d == "darija":
            note = "الدارجة المغربية لها نبرتها ومخاطبتها الخاصة (نتا/نتي) — النبرة والمخاطبة هنا لا تُستعملان."
        elif d == "simple":
            note = "العربية البسيطة تحدّد النبرة بنفسها — اختيار النبرة هنا لا يُستعمل."
        else:
            note = ""
        self.lbl_style_note.setText(note)
        self.lbl_style_note.setVisible(bool(note))

    def current_dialect(self) -> str:
        return next((d for d, b in self.seg_dialect.items() if b.isChecked()), "msa")

    def current_settings(self) -> AIContextSettings:
        """القيم المحفوظة + اختيارات النافذة.

        كان الحفظ يبدأ من القيم الافتراضية فيمحو النوع والنبرة والمخاطبة وعدد الأسطر
        المجاورة في كل مرة؛ الآن يبدأ من المحفوظ ويغيّر ما تعرضه النافذة فقط.
        """
        s = AIContextSettings.from_dict(self._settings.to_dict())
        s.genre = str(self.cmb_genre.currentData() or "general")
        s.tone = str(self.cmb_tone.currentData() or "msa_clear")
        s.player_address = str(self.cmb_address.currentData() or "masc")
        s.neighbors = max(0, min(3, int(self.cmb_neighbors.currentData() or 0)))
        s.enabled = self.chk_enabled.isChecked()
        s.dialect = self.current_dialect()
        s.short_labels = self.chk_short.isChecked()
        s.notes = self.txt_notes.toPlainText().strip()
        return s

    def _on_dialect(self, did):
        self.lbl_example.setText(EXAMPLES.get(did, ""))
        self._sync_style_enabled()
        self._refresh_provider_hint()

    def _provider_code(self):
        try:
            from translation_engine.translator import TranslationEngine
            name = self._win.cmb_provider.currentText()
            return name, TranslationEngine.PROVIDERS.get(name, "google")
        except Exception:
            _swallowed()
            return "", "google"

    def _target_is_arabic(self) -> bool:
        try:
            from translation_engine.translator import TranslationEngine
            code = TranslationEngine.get_language_code(self._win.cmb_target.currentText())
            return str(code or "ar").lower().startswith("ar")
        except Exception:
            _swallowed()
            return True

    def _refresh_provider_hint(self):
        if not hasattr(self, "seg_dialect"):
            return
        name, code = self._provider_code()
        msg = ""
        if code not in CONTEXT_AWARE_PROVIDERS:
            msg = ("المزوّد الحالي «{}» ترجمة آلية: يترجم بالفصحى دائماً ولا يفهم هذه الإعدادات. "
                   "اختر مزوّد ذكاء اصطناعي من الشريط العلوي (ChatGPT، Claude، Gemini، DeepSeek…)، "
                   "أو استعمل «مترجم المحادثة».").format(name or "—")
        elif self.current_dialect() != "msa" and not self._target_is_arabic():
            label = dict((d[0], d[1]) for d in DIALECTS).get(self.current_dialect(), "")
            msg = "اللغة الهدف ليست العربية — اختيار «{}» يُطبَّق عند الترجمة إلى العربية فقط.".format(label)
        self._provider_hint.setText(msg)
        if msg:
            self._provider_hint.ensurePolished()
            self._provider_hint.setFixedHeight(self._provider_hint.heightForWidth(560 - 40))
        self._provider_hint.setVisible(bool(msg))
        if getattr(self, "_sized", False):          # التنبيه ظهر/اختفى والنافذة مفتوحة
            self.setMinimumHeight(0)
            self.layout().activate()
            self.setMinimumHeight(self.minimumSizeHint().height())

    def _save(self):
        new = self.current_settings()
        store = self._store
        store.profiles[DEFAULT_PROFILE] = new.to_dict()
        store.active = DEFAULT_PROFILE
        store.files = {}           # ملف أسلوب واحد للبرنامج كله
        self._win.config.set("ai_context", store.to_config())
        try:
            self._win.config.save()
        except Exception:
            _swallowed()
        self.accept()

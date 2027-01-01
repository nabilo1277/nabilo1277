#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""toolbar — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed


from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QPushButton, QComboBox, QFrame, QCheckBox, QMenu, QToolBar, QToolButton, QWidgetAction, QSizePolicy,
)





from translation_engine.translator import TranslationEngine

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



def _build_toolbar(window):
    """
    شريط أدوات مضغوط: الوظائف الحيوية ظاهرة دائماً، والثانوية داخل قائمة «⋯».

    لماذا؟ الشريط القديم كان عرضه المطلوب ≈1600px بينما النافذة 1400px
    والحد الأدنى 1000px، و QToolBar لا يعمل Overflow تلقائياً للأدوات
    المضافة بـ addWidget() — فكان «▶ Translate» و«Provider» يخرجان من
    الشاشة عند تصغير النافذة بلا أي إشعار للمستخدم.
    """
    mw = window
    tb = QToolBar()
    tb.setMovable(False)
    tb.setFloatable(False)
    tb.setFixedHeight(40)
    tb.setStyleSheet("""
        QToolBar {
            spacing: 3px;
            padding: 3px 6px;
            background-color: #13161c;
        }
        QPushButton {
            padding: 5px 10px;
            min-width: 0;
            font-size: 9pt;
            border-radius: 4px;
        }
        QComboBox {
            padding: 4px 8px;
            border-radius: 4px;
        }
        QToolButton {
            padding: 0;
            font-size: 13pt;
            font-weight: bold;
            border-radius: 4px;
        }
    """)
    mw.addToolBar(tb)
    mw._toolbar = tb
    mw._tb_labels = []      # تسميات تُخفى عند العرض الضيق
    mw._tb_secondary = []   # أزرار انتقلت إلى قائمة «⋯»

    def sep():
        s = QFrame()
        s.setFrameShape(QFrame.VLine)
        s.setFixedHeight(26)
        s.setStyleSheet("color: #3a3f4b; margin: 0 4px;")
        tb.addWidget(s)

    # ══ ① الملف: Open · Save · Save As ظاهرة دائماً ══════════════
    file_group = QWidget()
    file_layout = QHBoxLayout(file_group)
    file_layout.setContentsMargins(0, 0, 0, 0)
    file_layout.setSpacing(2)

    mw.btn_open = QPushButton("📂 Open")
    mw.btn_open.clicked.connect(mw._open_file)
    mw.btn_open.setStyleSheet("background:#252b35; border:1px solid #3a3f4b;")
    file_layout.addWidget(mw.btn_open)

    mw.btn_save = QPushButton("💾 Save")
    mw.btn_save.clicked.connect(mw._save_file)
    mw.btn_save.setEnabled(False)
    mw.btn_save.setStyleSheet("background:#1a5c2e; border:1px solid #2ecc71; color:#fff;")
    file_layout.addWidget(mw.btn_save)

    # Save As is a primary file action.  Keep it directly next to Save
    # instead of hiding it inside the overflow menu.
    mw.btn_save_as = QPushButton("📄 Save As…")
    mw.btn_save_as.clicked.connect(mw._save_file_as)
    mw.btn_save_as.setEnabled(False)
    mw.btn_save_as.setToolTip("Save a translated copy to a new path")
    mw.btn_save_as.setStyleSheet("background:#252b35; border:1px solid #3a3f4b;")
    file_layout.addWidget(mw.btn_save_as)

    tb.addWidget(file_group)
    sep()

    # ══ ② اللغات: مهم دائم ══════════════════════════════════════
    lang_group = QWidget()
    lang_layout = QHBoxLayout(lang_group)
    lang_layout.setContentsMargins(0, 0, 0, 0)
    lang_layout.setSpacing(3)

    lbl_from = QLabel("From:")
    lbl_from.setStyleSheet("color:#aaa; font-size:9pt;")
    lang_layout.addWidget(lbl_from)
    mw._tb_labels.append(lbl_from)

    mw.cmb_source = QComboBox()
    mw.cmb_source.addItems(list(TranslationEngine.SUPPORTED_LANGUAGES.keys()))
    mw.cmb_source.setCurrentText("English")
    mw.cmb_source.setFixedWidth(110)
    mw.cmb_source.setToolTip("لغة المصدر / Source language")
    lang_layout.addWidget(mw.cmb_source)

    btn_swap = QPushButton("⇄")
    btn_swap.setToolTip("تبديل لغة المصدر والهدف")
    # 28px كانت تقصّ رسمة ⇄ — والمقاس يُفرض عبر ورقة الأنماط (انظر _icon_button)
    mw._icon_button(btn_swap, 34, 28,
                      "background:#252b35; border:1px solid #3a3f4b; font-size:11pt;")
    btn_swap.setToolTip("تبديل لغة المصدر والهدف")
    btn_swap.clicked.connect(mw._swap_languages)
    lang_layout.addWidget(btn_swap)

    lbl_to = QLabel("To:")
    lbl_to.setStyleSheet("color:#aaa; font-size:9pt;")
    lang_layout.addWidget(lbl_to)
    mw._tb_labels.append(lbl_to)

    mw.cmb_target = QComboBox()
    mw.cmb_target.addItems(list(TranslationEngine.SUPPORTED_LANGUAGES.keys()))
    mw.cmb_target.setCurrentText("العربية")
    mw.cmb_target.setFixedWidth(110)
    mw.cmb_target.setToolTip("لغة الهدف / Target language")
    lang_layout.addWidget(mw.cmb_target)

    tb.addWidget(lang_group)
    sep()

    # ══ ③ المزوّد: مهم دائم ═════════════════════════════════════
    provider_group = QWidget()
    provider_layout = QHBoxLayout(provider_group)
    provider_layout.setContentsMargins(0, 0, 0, 0)
    provider_layout.setSpacing(3)

    lbl_provider = QLabel("Provider:")
    lbl_provider.setStyleSheet("color:#aaa; font-size:9pt;")
    provider_layout.addWidget(lbl_provider)
    mw._tb_labels.append(lbl_provider)

    mw.cmb_provider = QComboBox()
    mw.cmb_provider.addItems(list(TranslationEngine.PROVIDERS.keys()))
    mw.cmb_provider.setFixedWidth(150)
    mw.cmb_provider.setToolTip("مزوّد الترجمة / Translation provider")
    mw.cmb_provider.currentTextChanged.connect(mw._on_provider_changed)
    provider_layout.addWidget(mw.cmb_provider)

    tb.addWidget(provider_group)
    sep()

    # ══ ④ الترجمة: الفعل الأساسي + تحكّم التشغيل ════════════════
    trans_group = QWidget()
    trans_layout = QHBoxLayout(trans_group)
    trans_layout.setContentsMargins(0, 0, 0, 0)
    trans_layout.setSpacing(3)

    mw.btn_translate = QPushButton("▶ Translate")
    mw.btn_translate.setObjectName("btn_start")
    mw.btn_translate.setStyleSheet(
        "background:#1a5c2e; color:#fff; border:1px solid #2ecc71;"
        "padding:6px 16px; font-weight:bold; border-radius:4px; min-width:80px;")
    mw.btn_translate.clicked.connect(mw._start_translation)
    mw.btn_translate.setEnabled(False)
    mw.btn_translate.setToolTip("ابدأ الترجمة (F5)")
    trans_layout.addWidget(mw.btn_translate)

    mw.btn_pause = QPushButton("⏸")
    mw._icon_button(mw.btn_pause, 32, 28,
                      "background:#252b35; border:1px solid #3a3f4b;")
    mw.btn_pause.setToolTip("إيقاف مؤقت / متابعة")
    mw.btn_pause.clicked.connect(mw._pause_translation)
    mw.btn_pause.setEnabled(False)
    trans_layout.addWidget(mw.btn_pause)

    mw.btn_stop = QPushButton("⏹")
    mw.btn_stop.setObjectName("btn_stop")
    mw._icon_button(mw.btn_stop, 32, 28,
                      "background:#5c1a1a; color:#fff; border:1px solid #e74c3c; border-radius:4px;")
    mw.btn_stop.setToolTip("إيقاف الترجمة (Esc)")
    mw.btn_stop.clicked.connect(mw._stop_translation)
    mw.btn_stop.setEnabled(False)
    trans_layout.addWidget(mw.btn_stop)

    tb.addWidget(trans_group)
    sep()

    # ══ ⑤ «⋯» — كل ما ليس ضرورياً في كل لحظة ═══════════════════
    mw.btn_more = QToolButton()
    mw.btn_more.setText("⋯")
    mw.btn_more.setToolTip("أدوات إضافية")
    mw.btn_more.setPopupMode(QToolButton.InstantPopup)
    mw.btn_more.setStyleSheet(
        "QToolButton { background:#252b35; color:#e0e0e0;"
        "border:1px solid #3a3f4b; border-radius:4px; }"
        "QToolButton::menu-indicator { image: none; width: 0; }")
    mw.btn_more.setFixedSize(32, 28)
    mw._icon_button(mw.btn_more, 32, 28)

    more_menu = QMenu(mw.btn_more)
    mw.btn_more.setMenu(more_menu)
    mw._more_menu = more_menu

    # أزرار ثانوية: تبقى نفس الودجات (فيبقى setEnabled يعمل) لكن داخل القائمة.
    # Save As بقي ظاهراً في مجموعة الملف أعلاه.
    mw.btn_save_progress = QPushButton("📌 Save Progress")
    mw.btn_save_progress.clicked.connect(mw._save_progress_manual)
    mw.btn_save_progress.setEnabled(False)

    mw.btn_export_untranslated = QPushButton("📤 Export Untranslated…")
    mw.btn_export_untranslated.clicked.connect(mw._export_untranslated)
    mw.btn_export_untranslated.setEnabled(False)

    mw.btn_import_translation = QPushButton("📥 Import Translation…")
    mw.btn_import_translation.clicked.connect(mw._import_translation_txt)
    mw.btn_import_translation.setEnabled(False)

    _menu_btn_qss = (
        "QPushButton { background: transparent; border: none;"
        " padding: 6px 12px; text-align: left; font-size: 9pt; color: #e0e0e0; }"
        "QPushButton:hover { background: #252b35; border-radius: 4px; }"
        "QPushButton:disabled { color: #777; }")
    for _b in (mw.btn_save_progress, mw.btn_export_untranslated,
               mw.btn_import_translation):
        _b.setStyleSheet(_menu_btn_qss)
        _b.setMinimumWidth(210)
        _wa = QWidgetAction(more_menu)
        _wa.setText(_b.text())          # للوصولية والتنقل بالكيبورد فقط
        _wa.setDefaultWidget(_b)
        more_menu.addAction(_wa)
        mw._tb_secondary.append(_b)
    more_menu.addAction("📄 Save As…", mw._save_file_as)

    more_menu.addSeparator()

    # الحماية: تبقى متاحة دائماً من هنا حتى لو اختفت من الشريط
    mw.act_protection = more_menu.addAction("🛡 حماية النصوص (Protection)")
    mw.act_protection.setCheckable(True)
    mw.act_protection.setChecked(True)
    mw.act_protection.toggled.connect(mw._toggle_protection_from_menu)

    more_menu.addSeparator()
    more_menu.addAction("⚙ Settings…", mw._show_settings)
    more_menu.addAction("🌙 Toggle Theme", mw._toggle_theme)

    tb.addWidget(mw.btn_more)

    # ══ ⑥ الحماية (تختفي عند الضيق، تبقى في «⋯») ═══════════════
    mw.chk_protection = QCheckBox("🛡 Protection")
    mw.chk_protection.setToolTip("تفعيل/إيقاف حماية placeholders والوسوم")
    mw.chk_protection.setChecked(True)
    mw.chk_protection.setStyleSheet("color:#ccc; font-size:9pt;")
    mw.chk_protection.stateChanged.connect(mw._toggle_protection)
    # مهم: QToolBar يعيد setVisible(True) لكل ودجتسها عند كل Layout،
    # فإخفاء الودجت نفسه لا يصمد — نخفي الـQAction الخاص به.
    mw._act_protection_chk = tb.addWidget(mw.chk_protection)

    # ── Spacer + مؤشر «العربية للعبة: عند الحفظ» ──────────────
    spacer = QWidget()
    spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    tb.addWidget(spacer)

    # مؤشر الترميز: يعيش في شريط الحالة (انظر _build_statusbar)
    mw.lbl_encoding = QLabel("")
    mw.lbl_encoding.setStyleSheet(
        "color:#89b4fa; font-size:8pt; font-family:Consolas;"
        "background:#13161c; border:1px solid #2d3139;"
        "border-radius:3px; padding:2px 6px;")
    mw.lbl_encoding.setToolTip("ترميز الملف الأصلي — سيُحفظ بنفس الترميز تلقائياً")

    # مؤشر «العربية للعبة: تلقائي عند الحفظ» (يظهر عند التفعيل فقط)
    mw.lbl_fix_indicator = QLabel("")
    mw.lbl_fix_indicator.setStyleSheet(
        "color:#2fbf71; font-size:9pt; font-weight:bold; margin-right:6px;")
    mw.lbl_fix_indicator.setToolTip(
        "تُجهَّز الترجمات العربية للعبة عند الحفظ — يُغيَّر من «تجهيز العربية للعبة» (Ctrl+Alt+L)")
    tb.addWidget(mw.lbl_fix_indicator)

    # معلومات الملف والعدّاد: مكانها شريط الحالة (انظر _build_statusbar)
    mw.lbl_stats = QLabel("")
    mw.lbl_stats.setStyleSheet("color:#2ecc71; font-weight:bold; font-size:9pt;")

    mw.lbl_file_info = QLabel("لم يتم تحميل أي ملف")
    mw.lbl_file_info.setStyleSheet("color:#777; font-size:9pt;")

    mw._no_clip(mw.btn_open, mw.btn_save, mw.btn_save_as,
                  mw.btn_translate, mw.btn_more)

    # ── أزرار مخفية (لا تظهر في toolbar لكن تبقى وظيفياً) ──
    mw.btn_glossary_fix = QPushButton()
    mw.btn_glossary_fix.setVisible(False)
    mw.btn_glossary_fix.clicked.connect(mw._apply_glossary_to_all)
    mw.btn_glossary_fix.setEnabled(False)

    mw.btn_detect_pattern = QPushButton()
    mw.btn_detect_pattern.setVisible(False)
    mw.btn_detect_pattern.clicked.connect(mw._manual_detect_pattern)
    mw.btn_detect_pattern.setEnabled(False)

def _toggle_protection_from_menu(window, checked: bool):
    """عنصر «⋯» يغيّر نفس الحالة التي يغيّرها checkbox الشريط."""
    mw = window
    if not hasattr(mw, "chk_protection"):
        return
    if mw.chk_protection.isChecked() == checked:
        return
    mw.chk_protection.blockSignals(True)
    mw.chk_protection.setChecked(checked)
    mw.chk_protection.blockSignals(False)
    mw.engine.protection_enabled = checked

def _sync_protection_action(window):
    """يوحّد حالة عنصر القائمة مع checkbox الشريط بعد أي تغيير."""
    mw = window
    if not hasattr(mw, "act_protection"):
        return
    val = mw.chk_protection.isChecked()
    mw.act_protection.blockSignals(True)
    mw.act_protection.setChecked(val)
    mw.act_protection.blockSignals(False)

def _fit_toolbar(window):
    """
    يخفي العناصر الثانوية تدريجياً قبل أن تبدأ العناصر الحيوية بالخروج
    من الشاشة. الأولوية للبقاء: Open · Save · From/To · Provider ·
    ▶ Translate · ⏸⏹ · ⋯   —   وتُخفى أولاً التسميات ثم checkbox الحماية
    (بديلها موجود في قائمة «⋯»).
    """
    mw = window
    if not hasattr(mw, "_toolbar"):
        return
    w = mw.width()
    show_labels = w >= mw._TB_W_LABELS
    for lbl in getattr(mw, "_tb_labels", []):
        lbl.setVisible(show_labels)
    if getattr(mw, "_act_protection_chk", None) is not None:
        mw._act_protection_chk.setVisible(w >= mw._TB_W_PROTECT)

    # ── شريط السياق (بحث/فلترة) ──────────────────────────────
    # عند العرض الضيق: بحث أضيق، و«▶ Translate Selected» يتقلّص إلى أيقونة
    # (نصّه الكامل يبقى في التلميح) حتى لا يُدفع «Skip/View» خارج الشاشة.
    narrow = w < mw._FB_W_NARROW
    if hasattr(mw, "txt_search"):
        mw.txt_search.setFixedWidth(130 if narrow else 210)
    btn = getattr(mw, "btn_translate_sel", None)
    if btn is not None:
        full = "▶ Translate Selected"
        btn.setText("▶ Sel." if narrow else full)
        btn.setMinimumWidth(0 if narrow else btn.fontMetrics().horizontalAdvance(full) + 28)

def _apply_clip_guard(window):
    """
    يعيد حساب الحدود الدنيا لعناصر الشريط بعد أن تُطبَّق الأنماط.
    قبل showEvent تكون الخطوط مقيسة أصغر من الحقيقية (خاصة مع emoji)،
    وبعد تبديل الثيم تتغيّر الخطوط — فيبقى النص مقصوصاً إن لم نُعِد القياس.
    """
    mw = window
    if getattr(mw, "_clip_guard_busy", False):
        return
    mw._clip_guard_busy = True
    mw._enforce_icon_sizes()
    try:
        for w in getattr(mw, "_clip_guard", []):
            try:
                w.ensurePolished()
                need = max(w.sizeHint().width(),
                           w.fontMetrics().horizontalAdvance(w.text()) + 24)
            except Exception:
                _swallowed()
                continue
            if w.minimumWidth() < need + 4:
                w.setMinimumWidth(need + 4)
    finally:
        mw._clip_guard_busy = False

def _no_clip(*widgets):
    """
    يمنع تخطيط الشريط من ضغط الأزرار فتُقَصّ نصوصها.
    كان الصف أطول من النافذة فيضغط التخطيط كل زر قابل للانضغاط
    تحت حدّه الأدنى، فيظهر «▶ Translate Selected» كـ «late ⇅».
    الحل: حد أدنى = العرض الطبيعي + تلميح يحمل النص الكامل.
    """
    # نسجّل العناصر على النافذة الجذر لتُعاد قياساتها في showEvent
    host = widgets[0].parentWidget()
    while host is not None and host.parentWidget() is not None:
        host = host.parentWidget()
    if host is not None:
        host._clip_guard = getattr(host, "_clip_guard", []) + list(widgets)
    for w in widgets:
        if isinstance(w, QPushButton) and not w.toolTip():
            w.setToolTip(w.text())
    # القياس الفعلي يتأجّل إلى ما بعد تطبيق الأنماط (_apply_clip_guard)،
    # لأن الخطوط هنا لم تُحَلّ بعد فيكون القياس أصغر من الحقيقي.
    if host is not None and hasattr(host, "_apply_clip_guard"):
        host._apply_clip_guard()

def _icon_button(window, btn, w, h, qss=""):
    """
    زر أيقوني بمقاس ثابت *فعلياً*.

    لماذا لا يكفي setFixedSize؟ لأن QStyleSheetStyle يعيد ضبط الحدود
    الدنيا من الـpadding عند تطبيق ورقة الأنماط العامة، فينضغط الزر إلى
    بضعة بكسلات ويُقصّ رمزه (كان زر ✕ يصير 13px بدل 30px).
    الحل: نحفظ المقاسات ونعيد فرضها بعد كل تطبيق ثيم (انظر
    _enforce_icon_sizes) — وself.setFixedSize يغلب حدود الـstylesheet.
    """
    mw = window
    if qss:
        btn.setStyleSheet(qss)
    btn.setFixedSize(w, h)
    reg = getattr(mw, "_icon_buttons", None)
    if reg is None:
        reg = mw._icon_buttons = []
    reg.append((btn, w, h))
    return btn

def _enforce_icon_sizes(window):
    """يعيد فرض مقاسات الأزرار الأيقونية بعد أي تغيير في الأنماط."""
    mw = window
    for btn, w, h in getattr(mw, "_icon_buttons", []):
        try:
            btn.setFixedSize(w, h)
        except RuntimeError:
            pass          # وُلد الودجت ومات (نافذة أُغلقت)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج الأنماط الموحّد — «مرشّح قابل للإعداد» على طريقة Okapi / memoQ / Trados
═══════════════════════════════════════════════════════════════════════
وضعان في نافذة واحدة:

  • نصّي (سطر بسطر):  ملفات مثل  KEY = VALUE  /  "KEY" "VALUE"  /  key: value
      ظلّل المفتاح والنص في سطر مثال ← يولّد البرنامج تعبير الكشف.

  • هيكلي (XML):  ملفات شجرية مثل No Man's Sky (MBINCompiler)
      اختر من شجرة الملف: السجل ← المفتاح ← المصدر ← الهدف.

  • هيكلي (JSON):  سيناريوهات وملفات بيانات (MAGES، RPG Maker، Ren'Py JSON…)
      لكل اسم حقل دور: ترجمة / سياق / تجاهل — الحقول المتجاهلة (op_code،
      file_name، target_jump…) لا تظهر للترجمة ولا تُلمس عند الحفظ.

المشترك بينهما:
  - معاينة حية لأول السجلات.
  - «تحقّق»: فتح ← حفظ بلا ترجمة ← مقارنة بايت ببايت، ثم ترجمة تجريبية
    ← إعادة قراءة. لا يُحفظ النمط إلا بعد التحقق.
  - الحفظ في الملف يكون في الموضع فقط (لا إعادة بناء للسطر).

الاسم SimplePatternWizard محفوظ للتوافق مع بقية البرنامج.
"""

from utils.errors import swallowed as _swallowed
import weakref
from utils.wizard_helpers import (  # noqa: F401 — re-exported for callers/tests
    XML_EXTS,
    _XmlModel,
    _el_label,
    _gen_ws,
    _read_text,
    _sniff_encoding,
    generate_text_pattern,
    text_pattern_problem,
    looks_like_json,
    looks_like_tree,
    looks_like_xml,
)

import json
import os
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from file_handlers.filter_core import (
    ESCAPE_BACKSLASH, ESCAPE_DOUBLE, ESCAPE_LABELS, ESCAPE_NONE, ESCAPE_XML,
    round_trip_check,
)
from file_handlers.xml_structural_handler import (
    STRUCTURAL_TYPE, XmlStructuralHandler, describe_step,
)
from file_handlers.json_fields_handler import (
    JSON_FIELDS_TYPE, JsonFieldsHandler,
)
from file_handlers.json_paths_handler import JSON_PATHS_TYPE, JsonIndex, JsonPathsHandler, prefers_paths
from ui.json_paths_page import JsonPathsPageMixin
from ui.binary_page import BinaryPageMixin, is_binary_file
from ui.text_fields_page import TextFieldsPageMixin
from ui.wizard_structural_pages import (  # noqa: F401 — re-exported
    JSON_ROLE_COLORS,
    JSON_ROLES,
    JsonFieldsPageMixin,
    XmlPageMixin,
)
from file_handlers.binary_strings_handler import BINARY_TYPE, BinaryStringsHandler

try:
    from ui import pro_theme as T
    from ui.pro_icons import write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    write_svg_files = None

# ── مسار ملف الأنماط ─────────────────────────────────────────────
from utils.app_paths import user_file as _user_file
CUSTOM_PATTERNS_PATH = _user_file("custom_patterns.json", companions=(".bak",))

STYLE = """
QDialog, QWidget {
    background:#0b0f1c; color:#eef1fb;
    font-family:'Segoe UI',Tahoma,'Noto Sans Arabic',sans-serif; font-size:10pt; /* IBM Plex disabled on win32 (OpenType abort) */
}
QGroupBox {
    border:1px solid #1c2340; border-radius:10px;
    margin-top:12px; padding:12px 8px 8px 8px; font-size:9pt; color:#a8b0d0; font-weight:600;
}
QGroupBox::title { subcontrol-origin:margin; left:12px; padding:0 4px; color:#a8b0d0; }
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background:#171e36; border:1px solid #1c2340;
    border-radius:6px; padding:4px 8px; color:#eef1fb;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color:#6e6df2; }
QPushButton {
    background:#171e36; border:1px solid #2a3252;
    border-radius:7px; padding:5px 12px; color:#eef1fb;
}
QPushButton:hover   { background:#1f2642; border-color:#6e6df2; }
QPushButton:pressed { background:#262c54; }
QPushButton:disabled { color:#6c7494; border-color:#1c2340; }
QPushButton#ModeBtn {
    padding:7px 14px; font-weight:600; border-radius:7px; background:#11162a; border:1px solid #1c2340; color:#a8b0d0;
}
QPushButton#ModeBtn:checked { background:rgba(110,109,242,0.16); border-color:#6e6df2; color:#eef1fb; }
QPushButton#PickBtn { min-width:92px; font-weight:600; }
QPushButton#Primary { background:#6e6df2; border-color:#6e6df2; color:#ffffff; font-weight:700; padding:6px 18px; }
QPushButton#Primary:hover { background:#8a89f8; border-color:#8a89f8; }
QPushButton#Primary:disabled { background:#171e36; color:#6c7494; border-color:#1c2340; }
QPushButton#Check { background:rgba(110,109,242,0.16); border-color:rgba(110,109,242,0.50); color:#22d3ee; font-weight:600; padding:6px 16px; }
QListWidget, QTreeWidget, QTableWidget {
    background:#11162a; border:1px solid #1c2340; border-radius:8px;
    font-family:Consolas,'DejaVu Sans Mono',monospace; font-size:9pt;
    alternate-background-color:#0e1322;
}
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {
    background:#262c54; color:#ffffff;
}
QHeaderView::section { background:#131a26; color:#a8b0d0; border:0; border-bottom:1px solid #2a3252; padding:6px 8px; }
QLabel#WizTitle { color:#6e6df2; font-size:11.5pt; font-weight:700; background:transparent; }
QLabel#Hint  { color:#6c7494; font-size:9pt; background:transparent; }
QLabel#Field { background:#171e36; border:1px solid #1c2340; border-radius:6px;
               padding:4px 8px; font-family:Consolas,monospace; color:#eef1fb; }
"""


def _build_wizard_qss(mode: str) -> str:
    if T is None or write_svg_files is None:
        return STYLE
    try:
        tk = dict(T.tok(mode))
        return T.build_pro_qss(mode, write_svg_files(tk)) + """
            QDialog { background: %(bg1)s; color: %(text)s; }
            QPushButton#ModeBtn {
                padding: 7px 14px; font-weight: 600; border-radius: 7px;
                background: %(bg2)s; border: 1px solid %(border)s; color: %(text2)s;
            }
            QPushButton#ModeBtn:hover { background: %(bg4)s; color: %(text)s; border-color: %(border2)s; }
            QPushButton#ModeBtn:checked {
                background: %(accent_soft)s; border-color: %(accent)s; color: %(text)s;
            }
            QPushButton#PickBtn {
                min-width: 92px; font-weight: 600;
                background: %(bg3)s; border: 1px solid %(border2)s; color: %(text)s;
            }
            QPushButton#PickBtn:hover { background: %(bg4)s; border-color: %(accent)s; }
            QPushButton#Primary {
                background: %(accent)s; border: 1px solid %(accent)s; color: %(on_accent)s;
                font-weight: 700; padding: 6px 18px; border-radius: 7px;
            }
            QPushButton#Primary:hover { background: %(accent_h)s; border-color: %(accent_h)s; }
            QPushButton#Primary:disabled {
                background: %(bg3)s; color: %(text3)s; border-color: %(border)s;
            }
            QPushButton#Check {
                background: %(accent_soft)s; border: 1px solid %(accent_line)s; color: %(accent2)s;
                font-weight: 600; padding: 6px 16px; border-radius: 7px;
            }
            QPushButton#Check:hover { border-color: %(accent)s; color: %(text)s; }
            QTableWidget {
                background: %(table_bg)s; alternate-background-color: %(table_alt)s;
                border: 1px solid %(border)s; border-radius: 8px; gridline-color: %(border)s;
            }
            QListWidget, QTreeWidget {
                background: %(bg2)s; alternate-background-color: %(row_alt)s;
                border: 1px solid %(border)s; border-radius: 8px;
            }
            QLabel#WizTitle { color: %(accent)s; font-size: 11.5pt; font-weight: 700; background: transparent; }
            QLabel#Hint { color: %(text3)s; font-size: 9pt; background: transparent; }
            QLabel#Field {
                background: %(bg3)s; border: 1px solid %(border)s; border-radius: 6px;
                padding: 4px 8px; font-family: Consolas, monospace; color: %(text)s;
            }
        """ % tk
    except Exception:
        _swallowed()
        return STYLE


_LAST_LOAD_NOTE = [""]


def _load_custom():
    """قراءة صارمة: ملف تالف بلا نسخة احتياطية ⇒ PatternFileError (لا نكتب فوقه).
    ملف تالف استُعيض عنه بالنسخة الاحتياطية ⇒ الملاحظة في ‎_LAST_LOAD_NOTE[0]‎."""
    from utils.custom_patterns import read_patterns
    pats, note = read_patterns(CUSTOM_PATTERNS_PATH)
    _LAST_LOAD_NOTE[0] = note or ""
    return pats


def _save_custom(patterns):
    from utils.custom_patterns import save_patterns
    try:
        save_patterns(CUSTOM_PATTERNS_PATH, patterns)
        return True
    except Exception:
        _swallowed()
        return False


class SimplePatternWizard(TextFieldsPageMixin, XmlPageMixin, JsonFieldsPageMixin, JsonPathsPageMixin, BinaryPageMixin, QDialog):
    """معالج الأنماط الموحّد: نصّي + هيكلي (XML / JSON حقول / JSON بالمثال)."""

    def __init__(self, parent=None, file_path="", on_save_callback=None,
                 initial_pattern=None, mode=None):
        super().__init__(parent)
        self.setWindowTitle("معالج الأنماط")
        self.resize(1060, 800)
        self._mode = self._theme_mode()
        self._apply_theme()
        self.file_path = file_path or ""
        self.on_save_callback = on_save_callback
        self._edit_name = (initial_pattern or {}).get("name")
        self._checked_sig = None       # توقيع آخر نمط نجح تحققه
        self._last_report = None

        # حالة النصّي (الملف الثنائي لا يُقرأ أسطراً: قد يكون مئات الميغابايتات من بايتات لا تُقرأ)
        self._is_binary = bool(self.file_path) and is_binary_file(self.file_path)
        self._lines = [] if self._is_binary else self._load_lines(self.file_path)
        self._key_text = ""
        self._value_text = ""
        self._key_pos = self._value_pos = None
        self._text_meta = {}

        # حالة الهيكلي
        self._xml = None
        self._record_el = None
        self._xml_spec = {"record": None, "key": None, "source": None, "target": None}
        self._xml_nodes = {}

        # حالة JSON
        self._json_data = None
        self._json_fields = {}
        self._json_combos = {}

        self._build()
        ptype = (initial_pattern or {}).get("type")
        auto = mode is None and not initial_pattern
        if mode == "binary" or ptype == BINARY_TYPE or (auto and self._is_binary):
            start = 4                      # ملف ثنائي: «ثنائي بالمثال» هو الوضع الوحيد المناسب
        elif mode == "jsonp" or ptype == JSON_PATHS_TYPE:
            start = 3
        elif auto and looks_like_tree(self.file_path):
            start = 3                      # YAML / CSV: «بالمثال» هو الوضع الوحيد الذي يفهم بنيتها
        elif auto and looks_like_json(self.file_path) and self._json_prefers_paths():
            start = 3
        elif mode == "json" or ptype == JSON_FIELDS_TYPE or (auto and looks_like_json(self.file_path)):
            start = 2
        elif mode == "xml" or ptype == STRUCTURAL_TYPE or (auto and looks_like_xml(self.file_path)):
            start = 1
        else:
            start = 0
        self._set_mode(start)
        if initial_pattern:
            self.load_pattern(initial_pattern)
        elif start == 0:
            self._announce_no_lines()

    def _announce_no_lines(self):
        """قائمة فارغة بلا تفسير كانت تترك المستخدم أمام نافذة لا تفعل شيئاً."""
        if self._lines:
            return
        if not self.file_path:
            msg = "لم يُفتح ملف — افتح ملفاً في النافذة الرئيسية ثم شغّل المعالج."
        elif not os.path.isfile(self.file_path):
            msg = "الملف غير موجود: {}".format(os.path.basename(self.file_path) or self.file_path)
        else:
            try:
                empty = os.path.getsize(self.file_path) == 0
            except OSError:
                empty = False
            msg = ("الملف فارغ — لا أسطر يُبنى منها نمط." if empty
                   else "لا أسطر نصية في الملف — لا شيء يُبنى منه نمط.")
        self.lbl_status.setText(msg)

    def _theme_mode(self) -> str:
        w = self.parent()
        while w is not None:
            if hasattr(w, "_ui_mode"):
                return "light" if w._ui_mode == "light" else "dark"
            w = w.parent()
        return "dark"

    def _tok(self, key: str, default: str = "#8a94a8") -> str:
        if T is None:
            return default
        try:
            return T.tok(self._mode).get(key, default)
        except Exception:
            _swallowed()
            return default

    def _apply_theme(self):
        self.setStyleSheet(_build_wizard_qss(self._mode))

    # ══════════════════════════════════════════════════════════════
    #  بناء الواجهة
    # ══════════════════════════════════════════════════════════════
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("عرّف بنية الملف مرة واحدة، ويطبّقها البرنامج على كل ملف مشابه")
        title.setObjectName("WizTitle")
        head.addWidget(title, 1)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for i, (txt, tip) in enumerate((
                ("نصّي — سطر بسطر", "ملفات مثل KEY = VALUE أو \"KEY\" \"VALUE\""),
                ("هيكلي — XML", "ملفات شجرية: المفتاح والنص في عناصر مختلفة داخل سجل واحد"),
                ("هيكلي — JSON", "اختر الحقول التي تُترجم؛ الباقي (أوامر، ملفات، قفزات) يبقى مخفياً ومحمياً"),
                ("بالمثال — JSON · YAML · CSV", "انقر جملة واحدة ويفهم الباقي: JSON المعقّد (مصفوفات بلا أسماء، "
                                                 "لغات موازية، حقول مرتبطة، شروط مثل code = 401) "
                                                 "وملفات YAML وجداول CSV (عمود النص + عمود المتحدث)"),
                ("ثنائي بالمثال", "ملفات ألعاب ثنائية: اكتب جملة تراها في اللعبة، ويكتشف البرنامج "
                                  "طريقة تخزين النصوص (طول قبل النص أو صفر بعده · UTF-8 / UTF-16) "
                                  "ويستخرج الباقي"))):
            b = QPushButton(txt)
            b.setObjectName("ModeBtn")
            b.setCheckable(True)
            b.setToolTip(tip)
            self._mode_group.addButton(b, i)
            head.addWidget(b)
        self._mode_group.idClicked.connect(self._set_mode)
        lay.addLayout(head)

        file_lbl = QLabel(("الملف: " + os.path.basename(self.file_path)) if self.file_path
                          else "لا يوجد ملف مفتوح — يمكنك تعديل النمط، لكن المعاينة والتحقق يحتاجان ملفاً.")
        file_lbl.setObjectName("Hint")
        lay.addWidget(file_lbl)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_text_page())
        self.stack.addWidget(self._build_xml_page())
        self.stack.addWidget(self._build_json_page())
        self.stack.addWidget(self._build_jsonp_page())
        self.stack.addWidget(self._build_binary_page())
        lay.addWidget(self.stack, 1)

        # ── التحقق + الحفظ (مشترك) ─────────────────────────────────
        bottom = QGroupBox("التحقق والحفظ")
        bl = QVBoxLayout(bottom)
        row = QHBoxLayout()
        row.addWidget(QLabel("اسم النمط:"))
        self.txt_name = QLineEdit("نمطي")
        self.txt_name.setFixedWidth(200)
        row.addWidget(self.txt_name)
        # «الأولوية» لم تعد في الواجهة: النمط الأكثر مطابقة للملف هو الذي يُطبَّق.
        # (الحقل محفوظ مخفياً للتوافق ولفضّ التعادل فقط)
        self.lbl_prio = QLabel("الأولوية:")
        self.lbl_prio.setVisible(False)
        row.addWidget(self.lbl_prio)
        self.spn_prio = QSpinBox()
        self.spn_prio.setRange(1, 10)
        self.spn_prio.setValue(1)
        self.spn_prio.setFixedWidth(60)
        self.spn_prio.setVisible(False)
        row.addWidget(self.spn_prio)
        row.addStretch()
        self.btn_check = QPushButton("تحقّق: فتح ← حفظ ← مقارنة")
        self.btn_check.setObjectName("Check")
        self.btn_check.setToolTip("يحفظ نسخة مؤقتة بلا ترجمة ويقارنها بالأصل بايت ببايت، "
                                  "ثم يجرّب ترجمة تجريبية ويعيد قراءتها. لا يلمس ملفك.")
        self.btn_check.clicked.connect(self._run_check)
        row.addWidget(self.btn_check)
        self.btn_save = QPushButton("احفظ النمط")
        self.btn_save.setObjectName("Primary")
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._do_save)
        row.addWidget(self.btn_save)
        btn_cancel = QPushButton("إلغاء")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_cancel)
        bl.addLayout(row)
        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setFixedHeight(58)
        self.txt_report.setPlaceholderText("نتيجة التحقق تظهر هنا. يُفعَّل زر الحفظ بعد التحقق.")
        bl.addWidget(self.txt_report)
        lay.addWidget(bottom)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("Hint")
        lay.addWidget(self.lbl_status)

    # ── الصفحة النصّية ───────────────────────────────────────────
    def _build_text_advanced_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)

        step1 = QGroupBox("١) اختر سطراً من الملف")
        s1 = QVBoxLayout(step1)
        sr = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("ابحث في أسطر الملف…")
        self.txt_search.textChanged.connect(self._filter_lines)
        sr.addWidget(self.txt_search)
        cnt = QLabel(f"{len(self._lines):,} سطر")
        cnt.setObjectName("Hint")
        sr.addWidget(cnt)
        s1.addLayout(sr)
        self.lst_lines = QListWidget()
        self.lst_lines.setFixedHeight(96)
        self._populate_list(self._lines[:300])
        self.lst_lines.itemClicked.connect(self._on_line_click)
        s1.addWidget(self.lst_lines)
        self.txt_line = QTextEdit()
        self.txt_line.setFixedHeight(38)
        self.txt_line.setFont(QFont("Consolas", 10))
        self.txt_line.setPlaceholderText("أو الصق سطراً هنا…")
        self.txt_line.textChanged.connect(self._invalidate)
        s1.addWidget(self.txt_line)
        lay.addWidget(step1)

        step2 = QGroupBox("٢) ظلّل المفتاح في السطر واضغط «المفتاح»، ثم ظلّل النص واضغط «النص»")
        s2 = QHBoxLayout(step2)
        self.btn_key = QPushButton("المفتاح")
        self.btn_key.setObjectName("PickBtn")
        self.btn_key.clicked.connect(self._capture_key)
        s2.addWidget(self.btn_key)
        self.lbl_key = QLabel("—")
        self.lbl_key.setObjectName("Field")
        s2.addWidget(self.lbl_key, 1)
        self.btn_val = QPushButton("النص")
        self.btn_val.setObjectName("PickBtn")
        self.btn_val.clicked.connect(self._capture_value)
        s2.addWidget(self.btn_val)
        self.lbl_val = QLabel("—")
        self.lbl_val.setObjectName("Field")
        s2.addWidget(self.lbl_val, 2)
        lay.addWidget(step2)

        step3 = QGroupBox("٣) النمط الناتج — يمكن تعديله يدوياً")
        s3 = QGridLayout(step3)
        s3.addWidget(QLabel("تعبير الكشف:"), 0, 0)
        self.txt_detect = QLineEdit()
        self.txt_detect.setFont(QFont("Consolas", 9))
        self.txt_detect.setStyleSheet(f"color:{self._tok('warning', '#fbbf24')};")
        # التعبير النمطي يُعرض دائماً من اليسار لليمين (وإلا انقلب ترتيب رموزه)
        self.txt_detect.setLayoutDirection(Qt.LeftToRight)
        self.txt_detect.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        self.txt_detect.textChanged.connect(self._invalidate)
        s3.addWidget(self.txt_detect, 0, 1, 1, 5)
        s3.addWidget(QLabel("مجموعة المفتاح:"), 1, 0)
        self.spn_kg = QSpinBox(); self.spn_kg.setRange(0, 9); self.spn_kg.setValue(1)
        self.spn_kg.setToolTip("0 = بلا مفتاح (يُرقَّم السطر)")
        self.spn_kg.valueChanged.connect(self._invalidate)
        s3.addWidget(self.spn_kg, 1, 1)
        s3.addWidget(QLabel("مجموعة النص:"), 1, 2)
        self.spn_vg = QSpinBox(); self.spn_vg.setRange(1, 9); self.spn_vg.setValue(2)
        self.spn_vg.valueChanged.connect(self._invalidate)
        s3.addWidget(self.spn_vg, 1, 3)
        s3.addWidget(QLabel("الهروب:"), 1, 4)
        self.cmb_escape = QComboBox()
        for mode in (ESCAPE_NONE, ESCAPE_BACKSLASH, ESCAPE_XML, ESCAPE_DOUBLE):
            self.cmb_escape.addItem(ESCAPE_LABELS[mode], mode)
        self.cmb_escape.setToolTip("كيف تُكتب علامة الاقتباس والرموز الخاصة داخل الترجمة")
        self.cmb_escape.currentIndexChanged.connect(self._invalidate)
        s3.addWidget(self.cmb_escape, 1, 5)
        self.chk_multiline = QCheckBox("متعدد الأسطر (النص يمتد على أكثر من سطر)")
        self.chk_multiline.toggled.connect(self._invalidate)
        s3.addWidget(self.chk_multiline, 2, 0, 1, 3)
        self.lbl_coverage = QLabel("التغطية: —")
        self.lbl_coverage.setStyleSheet(f"font-weight:bold; color:{self._tok('text3', '#6c7494')};")
        s3.addWidget(self.lbl_coverage, 2, 3, 1, 2)
        btn_prev = QPushButton("معاينة")
        btn_prev.clicked.connect(self._preview_text)
        s3.addWidget(btn_prev, 2, 5)
        lay.addWidget(step3)

        self.tbl_text = self._make_table(["المفتاح", "النص"])
        self.tbl_text.setMinimumHeight(150)
        lay.addWidget(self.tbl_text, 1)
        return page

    @staticmethod
    def _make_table(headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        h = t.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(True)
        t.setColumnWidth(0, 170)
        if len(headers) > 2:
            t.setColumnWidth(1, 220)
        return t

    @staticmethod
    def _fill_table(table, rows):
        table.setRowCount(len(rows))
        for r, vals in enumerate(rows):
            for c, v in enumerate(vals):
                table.setItem(r, c, QTableWidgetItem(str(v)))

    # ══════════════════════════════════════════════════════════════
    #  تبديل الوضع والحالة
    # ══════════════════════════════════════════════════════════════
    def mode(self):
        return ("text", "xml", "json", "jsonp", "binary")[self.stack.currentIndex()]

    def _set_mode(self, idx):
        self._mode_group.button(idx).setChecked(True)
        self.stack.setCurrentIndex(idx)
        if idx == 1 and self._xml is None and self.file_path:
            self._load_xml_tree()
        if idx == 2 and self._json_data is None and self.file_path:
            self._load_json_fields()
        if idx == 3 and not self._jp_ready:
            self._jp_load()
        if idx == 4 and not self._bin_ready:
            self._bin_load()
        self._invalidate()

    def _json_prefers_paths(self):
        """الجمل داخل مصفوفات بلا أسماء (مثل سيناريو E-mote) ⇒ ابدأ بـ«JSON بالمثال»."""
        try:
            self._jp_index = JsonIndex.from_file(self.file_path)
        except (UnicodeDecodeError, ValueError, OSError):
            return False
        except Exception:
            _swallowed()
            return False
        return prefers_paths(self._jp_index)

    def _invalidate(self, *_):
        """أي تعديل يُلغي نتيجة التحقق السابقة."""
        self._checked_sig = None
        if hasattr(self, "btn_save"):
            self.btn_save.setEnabled(False)

    # ══════════════════════════════════════════════════════════════
    #  الوضع النصّي
    # ══════════════════════════════════════════════════════════════
    def _load_lines(self, path):
        if not path or not os.path.exists(path):
            return []
        try:
            text = _read_text(path)
            every = [l.rstrip() for l in text.splitlines() if l.strip()]
            lines = [l for l in every if not l.strip().startswith(("#", "//", ";", "--"))]
            # ملف كل أسطره تبدأ بـ # أو ; (صيغة لعبة لا تعليقات) ⇒ تُعرض كلها بدل قائمة فارغة
            return lines or every
        except Exception:
            _swallowed()
            return []

    def _populate_list(self, lines):
        self.lst_lines.clear()
        for line in lines:
            item = QListWidgetItem(line[:140])
            item.setData(Qt.UserRole, line)
            self.lst_lines.addItem(item)

    def _filter_lines(self, query):
        q = query.strip().lower()
        if not q:
            self._populate_list(self._lines[:300])
        else:
            self._populate_list([l for l in self._lines if q in l.lower()][:200])

    def _on_line_click(self, item):
        line = item.data(Qt.UserRole) or item.text()
        self.txt_line.setPlainText(line)
        self._key_text = self._value_text = ""
        self._key_pos = self._value_pos = None
        self.lbl_key.setText("—")
        self.lbl_val.setText("—")
        self.lbl_status.setText("ظلّل المفتاح بالماوس ثم اضغط «المفتاح» (أو تجاوزه إن لم يكن للسطر مفتاح).")

    def _selected_line(self):
        return self.txt_line.toPlainText().split("\n")[0]

    def _selection(self):
        return self.txt_line.textCursor().selectedText()

    def _selection_start(self, raw, kept):
        """موضع بداية التظليل داخل السطر (بعد إسقاط المسافات التي قُصّت من أوله)، أو None."""
        cur = self.txt_line.textCursor()
        if not cur.hasSelection() or "\n" in self.txt_line.toPlainText()[:cur.selectionStart()]:
            return None
        return cur.selectionStart() + (raw.find(kept) if kept and kept in raw else 0)

    def _capture_key(self):
        raw = self._selection()
        sel = raw.strip()
        if not sel:
            self.lbl_status.setText("ظلّل المفتاح بالماوس أولاً.")
            return
        self._key_pos = self._selection_start(raw, sel)
        self._key_text = sel
        self.lbl_key.setText(sel[:50])
        self.lbl_status.setText("الآن ظلّل النص المراد ترجمته واضغط «النص».")
        self._try_generate()

    def _capture_value(self):
        sel = self._selection()
        if not sel.strip():
            self.lbl_status.setText("ظلّل النص بالماوس أولاً.")
            return
        self._value_pos = self._selection_start(sel, sel)
        self._value_text = sel
        self.lbl_val.setText(sel[:70])
        self._try_generate()

    def _try_generate(self):
        if not self._value_text:
            return
        g = generate_text_pattern(self._selected_line(), self._key_text, self._value_text,
                                  key_pos=getattr(self, "_key_pos", None),
                                  value_pos=getattr(self, "_value_pos", None),
                                  lines=self._lines)
        if not g:
            self.lbl_status.setText("تعذّر توليد نمط من هذا الاختيار — جرّب تظليلاً مختلفاً.")
            return
        self._text_meta = g
        self.txt_detect.setText(g["detect"])
        self.spn_kg.setValue(int(g["key_group"]))
        self.spn_vg.setValue(int(g["value_group"]))
        i = self.cmb_escape.findData(g["escape"])
        if i >= 0:
            self.cmb_escape.setCurrentIndex(i)
        self._preview_text()
        self.lbl_status.setText((g.get("note") + "  " if g.get("note") else "وُلّد النمط. ")
                                + "راجع المعاينة ثم اضغط «تحقّق».")

    def _text_pattern(self):
        if self.cmb_text_method.currentData() == "fields":
            return self._tf_roles_pattern()
        detect = self.txt_detect.text().strip()
        if not detect:
            return None
        ml = self.chk_multiline.isChecked()
        meta = self._text_meta or {}
        return {
            "name":         self.txt_name.text().strip() or "نمطي",
            "detect":       detect,
            "key_group":    str(self.spn_kg.value()),
            "value_group":  str(self.spn_vg.value()),
            "rebuild":      meta.get("rebuild") or "{translated}",
            "priority":     self.spn_prio.value(),
            "multiline":    ml,
            "line_pattern": detect if ml else "",
            "escape":       self.cmb_escape.currentData(),
            "quote":        meta.get("quote", '"'),
            "strict":       True,       # ما لا يطابق النمط لا يُترجم
            "save_mode":    "inplace",  # استبدال موضع النص فقط
        }

    def _make_text_handler(self, pattern):
        from file_handlers.txt_handler import TxtHandler

        def make():
            h = TxtHandler()
            h.detected_pattern = pattern["name"]
            h.custom_pattern = pattern
            h.separator = pattern.get("separator", "=")
            h._pattern_forced = True
            return h
        return make

    def _preview_text(self):
        p = self._text_pattern()
        if not p:
            self.lbl_status.setText("لا يوجد تعبير كشف بعد.")
            return
        problem = text_pattern_problem(p)
        if problem:
            # لا يُشغَّل تعبير معطوب على الملف: بلا مجموعات يستخرج فراغاً، والمتداخل يجمّد النافذة
            self.lbl_coverage.setText("تعبير غير صالح")
            self.lbl_coverage.setStyleSheet("font-weight:bold; color:%s;" % self._tok("danger", "#fb6a6a"))
            self.lbl_status.setText(problem)
            self._fill_table(self.tbl_text, [])
            return
        if not self.file_path:
            return
        try:
            entries = self._make_text_handler(p)().load(self.file_path)
        except Exception as e:
            _swallowed()
            self.lbl_status.setText(f"تعذّرت المعاينة: {e}")
            return
        total = max(len(self._lines), 1)
        pct = min(len(entries) / total * 100, 100) if not p["multiline"] else 100.0 if entries else 0
        color = (self._tok("success", "#34d399") if pct >= 60
                 else self._tok("warning", "#fbbf24") if pct >= 25
                 else self._tok("danger", "#fb6a6a"))
        self.lbl_coverage.setText(f"التغطية: {pct:.0f}%  ({len(entries):,} سطر)")
        self.lbl_coverage.setStyleSheet(f"font-weight:bold; color:{color};")
        self._fill_table(self.tbl_text, [(e.get("key", ""), e.get("value", "")) for e in entries[:12]])

    # ══════════════════════════════════════════════════════════════
    #  التحقق والحفظ (مشترك)
    # ══════════════════════════════════════════════════════════════
    def current_pattern(self):
        return {"xml": self._xml_pattern, "json": self._json_pattern, "jsonp": self._jsonp_pattern,
                "binary": self._binary_pattern, "text": self._text_pattern}[self.mode()]()

    @staticmethod
    def _sig(p):
        q = dict(p or {})
        q.pop("name", None)
        q.pop("priority", None)
        return json.dumps(q, sort_keys=True, ensure_ascii=False)

    def _sparse_floor(self, p):
        """نمط نصّي سليم يطابق أقل من 15% من أسطر ملفه (نصوص قليلة بين بيانات كثيرة):
        نصف نسبته الفعلية يُحفظ معه حدّاً أدنى، وإلا لم يُطبَّق حتى على الملف الذي بُني منه."""
        if self.mode() != "text" or p.get("multiline") or not self.file_path:
            return None
        try:
            from utils.custom_patterns import full_match_ratio
            ratio = full_match_ratio(p, self.file_path)
        except Exception:
            _swallowed()
            return None
        # Keep full floating-point precision: rounding to six decimals made
        # genuinely sparse patterns disappear for files with millions of lines.
        return ratio / 2 if 0 < ratio < 0.15 else None

    def _auto_apply_note(self, p):
        """هل سيُطبَّق النمط تلقائياً على هذا الملف عند فتحه؟ (نفس منطق الفتح)."""
        try:
            from utils.custom_patterns import score_pattern, read_sample
            probe = dict(p)
            floor = self._sparse_floor(p)
            if floor:
                probe["min_match"] = floor
            if not probe.get("extensions"):
                ext = os.path.splitext(self.file_path)[1].lower()
                probe["extensions"] = [ext] if ext else []
            content, sample = read_sample(self.file_path)
            score, raw = score_pattern(probe, self.file_path, content, sample)
        except Exception:
            _swallowed()
            return ""
        if score > 0:
            if floor:
                return ("ℹ النمط يطابق {:.2g}% فقط من أسطر الملف (نصوص قليلة بين بيانات كثيرة) — "
                        "سيُحفظ معه حدّ أدنى خاص حتى يُطبَّق على هذا الملف وأمثاله.".format(raw * 100))
            return ""
        if self.mode() == "text" and not p.get("multiline"):
            return ("⚠ النمط سليم لكنه يطابق {:.0f}% فقط من أسطر الملف (الحد الأدنى 15%)، فلن يُطبَّق "
                    "تلقائياً عند فتح الملف. وسّع التعبير ليغطي أسطر النصوص، أو استعمل وضعاً آخر."
                    .format(raw * 100))
        return "⚠ النمط سليم لكن البرنامج لن يتعرّف عليه تلقائياً عند فتح هذا الملف."

    def _run_check(self):
        p = self.current_pattern()
        if not p:
            self.txt_report.setPlainText("أكمل تعريف النمط أولاً" + {
                "xml": " (السجل والمصدر على الأقل).", "json": " (حقل واحد على الأقل بدور «ترجمة»).",
                "jsonp": " (انقر جملة واحدة على الأقل ثم «✚ هذا نص للترجمة»).",
                "binary": " (اكتب جملة من اللعبة ثم «ابحث في الملف»).",
                "text": " (اختر حقلًا بدور «ترجمة»، أو عرّف تعبير الكشف في الوضع المتقدم)."}[self.mode()])
            return
        if not self.file_path or not os.path.exists(self.file_path):
            self.txt_report.setPlainText("افتح ملفاً أولاً حتى يمكن التحقق من النمط عليه.")
            return
        if self.mode() == "xml":
            make = (lambda pat=p: XmlStructuralHandler(pat))
            probe = '"'
        elif self.mode() == "json":
            make = (lambda pat=p: JsonFieldsHandler(pat))
            probe = '"'
        elif self.mode() == "jsonp":
            make = (lambda pat=p: JsonPathsHandler(pat))
            probe = '"'
        elif self.mode() == "binary":
            make = (lambda pat=p: BinaryStringsHandler(pat))
            probe = ""                     # لا هروب في الثنائي: النص يُكتب بايتاته كما هي
        else:
            problem = text_pattern_problem(p)
            if problem:
                self._last_report = None
                self.txt_report.setPlainText("✘ " + problem)
                self.txt_report.setStyleSheet("color:%s;" % self._tok("danger", "#fb6a6a"))
                return
            make = self._make_text_handler(p)
            probe = p.get("quote", '"') if p.get("escape") != ESCAPE_NONE else ""
        self.txt_report.setPlainText("جارٍ التحقق…")
        self.repaint()
        rep = round_trip_check(make, self.file_path, probe)
        self._last_report = rep
        apply_note = self._auto_apply_note(p) if rep.entries else ""
        self.txt_report.setPlainText(rep.summary_ar() + ("\n" + apply_note if apply_note else ""))
        self.txt_report.setStyleSheet("color:%s;" % self._tok("success" if rep.ok else "danger",
                                                              "#34d399" if rep.ok else "#fb6a6a"))
        self._checked_sig = self._sig(p)
        self.btn_save.setEnabled(True)
        {"xml": self._preview_xml, "json": self._preview_json, "jsonp": self._preview_jsonp,
         "binary": self._preview_binary, "text": self._preview_text}[self.mode()]()

    def _do_save(self):
        p = self.current_pattern()
        name = self.txt_name.text().strip()
        if not name:
            QMessageBox.warning(self, "معالج الأنماط", "أدخل اسماً للنمط.")
            return
        if not p:
            return
        if self._checked_sig != self._sig(p):
            QMessageBox.information(self, "معالج الأنماط", "عُدّل النمط بعد التحقق — اضغط «تحقّق» مرة أخرى.")
            self.btn_save.setEnabled(False)
            return
        if self._last_report is not None and not self._last_report.ok:
            if QMessageBox.question(
                    self, "معالج الأنماط",
                    "لم ينجح التحقق. حفظ نمط فاشل قد يُفسد الملفات عند الحفظ.\n\nهل تريد حفظه رغم ذلك؟",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        p["name"] = name
        floor = self._sparse_floor(p)
        if floor:
            p["min_match"] = floor
        try:
            patterns = _load_custom()
        except Exception as exc:
            QMessageBox.critical(self, "معالج الأنماط",
                                 "تعذّرت قراءة ملف الأنماط، ولن يُكتب فوقه حتى لا تضيع أنماطك:\n{}".format(exc))
            return
        if _LAST_LOAD_NOTE[0]:
            # الاستعادة من النسخة الاحتياطية كانت صامتة: آخر ما أُضيف قبل التلف ليس فيها
            if QMessageBox.question(
                    self, "معالج الأنماط",
                    "ملف الأنماط تالف، والمتاح هو آخر نسخة احتياطية سليمة ({:,} نمط). "
                    "الأنماط التي أُضيفت بعدها ليست فيها.\n"
                    "الملف التالف يُحفظ جانباً باسم custom_patterns.json.corrupt.\n\n"
                    "هل تتابع الحفظ اعتماداً على النسخة الاحتياطية؟".format(len(patterns)),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
                return
        # النطاق والتفعيل: يُحفظان عند التعديل؛ النمط النصّي الجديد يُربط بامتداد الملف الحالي
        old = next((x for x in patterns if x.get("name") == (self._edit_name or "\0")), None)
        if old is not None:
            if "enabled" in old:
                p["enabled"] = old["enabled"]
            if p.get("type") not in ("xml_structural", "json_fields", "json_paths") and "extensions" in old:
                p["extensions"] = list(old.get("extensions") or [])
        elif p.get("type") not in ("xml_structural", "json_fields", "json_paths") and self.file_path:
            ext = os.path.splitext(self.file_path)[1].lower()
            if ext:
                p["extensions"] = [ext]
        existing = next((i for i, x in enumerate(patterns) if x.get("name") == name), -1)
        if existing >= 0 and name != self._edit_name:
            if QMessageBox.question(self, "معالج الأنماط",
                                    f"يوجد نمط باسم «{name}». هل تستبدله؟") != QMessageBox.Yes:
                return
        if self._edit_name and self._edit_name != name:
            patterns = [x for x in patterns if x.get("name") != self._edit_name]
            existing = next((i for i, x in enumerate(patterns) if x.get("name") == name), -1)
        if existing >= 0:
            patterns[existing] = p
        else:
            patterns.append(p)
        patterns.sort(key=lambda x: x.get("priority", 5))
        if not _save_custom(patterns):
            QMessageBox.critical(self, "معالج الأنماط", "تعذّر حفظ ملف الأنماط.")
            return
        self.saved_pattern = p
        self.lbl_status.setText(f"حُفظ النمط «{name}».")
        if self.on_save_callback:
            self.on_save_callback(p)
        _self_ref = weakref.ref(self)

        def _auto_accept():
            w = _self_ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                w.accept()
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(600, _auto_accept)

    # ══════════════════════════════════════════════════════════════
    #  تحميل نمط موجود للتعديل
    # ══════════════════════════════════════════════════════════════
    def load_pattern(self, p):
        self.txt_name.setText(p.get("name", ""))
        self.spn_prio.setValue(int(p.get("priority", 5) or 5))
        if p.get("type") == BINARY_TYPE:
            self._set_mode(4)
            self._bin_load_pattern(p)
        elif p.get("type") == JSON_PATHS_TYPE:
            self._set_mode(3)
            self._jp_load_pattern(p)
        elif p.get("type") == JSON_FIELDS_TYPE:
            self._set_mode(2)
            if self._json_data is not None:
                roles = {}
                tr, cx = set(p.get("translate") or []), set(p.get("context") or [])
                for n in self._json_combos:
                    roles[n] = ("both" if n in tr and n in cx else "translate" if n in tr
                                else "context" if n in cx else "ignore")
                self._json_apply_roles(roles)
        elif p.get("type") == STRUCTURAL_TYPE:
            self._set_mode(1)
            self.chk_skip_empty.setChecked(p.get("skip_empty_source", True))
            self._xml_spec = {"record": p.get("record"), "key": p.get("key"),
                              "source": p.get("source"), "target": p.get("target")}
            self._role_labels["record"].setText(describe_step(p.get("record")))
            for role in ("key", "source", "target"):
                spec = self._xml_spec[role]
                cmb = self._role_from[role]
                cmb.blockSignals(True)
                cmb.clear()
                if spec:
                    how = spec.get("from", "text")
                    cmb.addItem(("السمة " + how[5:]) if how.startswith("attr:") else "النص داخل العنصر", how)
                cmb.blockSignals(False)
                self._update_role_label(role)
            self._preview_xml()
        else:
            self._set_mode(0)
            if "text_fields" in p:
                self._tf_load_pattern(p)
                self._preview_text()
                self._invalidate()
                return
            self.cmb_text_method.setCurrentIndex(1)
            self._text_meta = {"rebuild": p.get("rebuild", ""), "quote": p.get("quote", '"')}
            self.txt_detect.setText(p.get("line_pattern") if p.get("multiline") and p.get("line_pattern")
                                    else p.get("detect", ""))
            self.spn_kg.setValue(int(p.get("key_group", 1) or 0))
            self.spn_vg.setValue(int(p.get("value_group", 2) or 1))
            i = self.cmb_escape.findData(p.get("escape") or ESCAPE_NONE)
            self.cmb_escape.setCurrentIndex(max(i, 0))
            self.chk_multiline.setChecked(bool(p.get("multiline")))
            self._preview_text()
        self._invalidate()

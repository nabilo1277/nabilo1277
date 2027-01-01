#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة «مستكشف Unity» — عرض واستخراج محتوى حزم AssetBundle.

ماذا تفعل: تفتح `.bundle` / `.unity3d` / `.assets` / `.asset` / `.ab` (بما فيها `.cy` المشفّرة بـ XOR)،
تعرض كائنات الحزمة (الاسم/النوع/المعرف/الحجم) مع تصفية، تستخرج أي كائن أو الكل إلى مجلد
(TextAsset ← `.txt`، Texture2D ← `.png` عند الإمكان، غير ذلك ← `.bin` خام)، تستبدل محتوى
TextAsset من ملف، وتحفظ «نسخة معدّلة» من الحزمة في ملف جديد (الأصل لا يُلمس أبداً).
ماذا لا تفعل (ولماذا):
  • لا تبني حزمة من مجلد — UnityPy لا يدعم ذلك. الحفظ = إعادة كتابة الحزمة المفتوحة.
  • «احفظ نسخة معدّلة» تظهر فقط بعد استبدال TextAsset واحد على الأقل في هذه الجلسة —
    بدون تعديلات كانت ستعيد كتابة الأصل بايت-بايت بلا فائدة.
  • لا تفسّر بنية الأنواع غير النصية (Meshes/Shaders…) — يخرجها خاماً كما هي.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QCheckBox, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QStackedWidget, QWidget,
)
from ui import pro_theme, pro_icons
from ui.explorer_tree import build_tree, selected_entries
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.pak_explorer import format_size
from utils.unity_explorer import (
    BundleError, apply_translated_folder, export_dump_text, export_dumps, extract_objects,
    import_dump_folder, import_dump_text, list_objects, object_preview_text, open_bundle,
    replace_from_file, replace_text_asset, save_bundle, summarize, verify_bundle,
)

#: أكبر Dump يُفتح في المحرّر الداخلي — ما فوقه يُصدَّر ملفاً ويُعدَّل خارج النافذة
EDIT_DUMP_LIMIT = 3 * 1024 * 1024

_VIdRole = Qt.UserRole

#: الأنواع التي تهمّ المترجم — تظهر أزراراً سريعة فوق الجدول بهذا الترتيب
QUICK_TYPES = ("TextAsset", "MonoBehaviour", "Texture2D", "Font", "Sprite")
#: لون شارة كل نوع (مفتاح من ألوان الثيم)
TYPE_COLOR = {
    "TextAsset": "success", "MonoBehaviour": "accent", "Texture2D": "info", "Sprite": "teal",
    "Font": "warning", "AudioClip": "violet", "Material": "pink", "Shader": "orange",
    "MonoScript": "indigo",
}
#: أكبر صورة تُعرض معاينتها تلقائياً (بكسل) — ما فوقها يُفكّ بطلب المستخدم لأنه يستهلك ذاكرة
PREVIEW_AUTO_PIXELS = 2048 * 2048
PREVIEW_TEXT_CHARS = 6000
#: أكبر كائن تُبنى معاينة حقوله تلقائياً عند التحديد (بناء Dump لكائن 1 MB يأخذ نحو ثانية)
PREVIEW_AUTO_BYTES = 256 * 1024


def _fmt_size(n: int) -> str:
    """مثل format_size لكن لا يعرض «0 KB» لكائن صغير (صورة بياناتها في ملف مرافق = 192 بايت)."""
    return f"{n:,} B" if 0 < n < 1024 else format_size(n)


class _ElideLabel(QLabel):
    """سطر حالة يُقصّ بـ«…» بدل أن يدفع الأزرار أو ينقطع وسط كلمة؛ النص الكامل في التلميح."""

    def __init__(self, text=""):
        super().__init__(text)
        self._full = text
        self.setMinimumWidth(40)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._refit()

    def text(self):
        return self._full

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._refit()

    def _refit(self):
        fm = self.fontMetrics()
        QLabel.setText(self, fm.elidedText(self._full, Qt.ElideRight, max(10, self.width() - 6)))


class _NumItem(QTableWidgetItem):
    """خانة تُفرز بقيمتها العددية لا بنصّها («14 KB» كانت تسبق «2 KB»)."""

    def __init__(self, text, value):
        super().__init__(text)
        self._v = value
        self.setTextAlignment(Qt.AlignCenter)

    def __lt__(self, other):
        return self._v < getattr(other, "_v", 0)

_FILTER_EXTS = "حزم Unity (*.bundle *.unity3d *.assets *.asset *.ab *.cy);;كل الملفات (*.*)"


class UnityExplorerDialog(QDialog):
    def __init__(self, parent=None, *, bundle_path: str = "", start_dir: str = "",
                 bundle_factory=None):
        super().__init__(parent)
        self._mode = getattr(parent, "_ui_mode", "dark") if parent else "dark"
        t = pro_theme.tok(self._mode)
        self._session = None
        self._path = ""
        self._rows = []
        self._visible = []
        self._dir = start_dir
        self._factory = bundle_factory or open_bundle
        self.setWindowTitle("مستكشف Unity — عرض · استخراج · استبدال نصوص وحقول وصور وخطوط · حفظ نسخة معدّلة")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(1120, 680)
        self.setMinimumSize(860, 520)
        self.setStyleSheet(pro_theme.build_pro_qss(self._mode) + f"""
            QDialog {{
                background: {t["bg0"]};
                color: {t["text"]};
            }}
            QFrame#UCard {{ background: {t["bg1"]}; border: 1px solid {t["border"]}; border-radius: 12px; }}
            QFrame#UPanel {{ background: {t["bg1"]}; border: 1px solid {t["border"]}; border-radius: 12px; }}
            QLabel#UTitle {{ font-size: 13pt; font-weight: 700; background: transparent; }}
            QLabel#UPath {{ color: {t["text3"]}; font-size: 9pt; background: transparent; }}
            QLabel#UKey {{ color: {t["text3"]}; font-size: 8.5pt; background: transparent; }}
            QLabel#UVal {{ color: {t["text"]}; font-size: 9.5pt; background: transparent; }}
            QLabel#UName {{ color: {t["text"]}; font-size: 11pt; font-weight: 700; background: transparent; }}
            QLabel#UHint {{ color: {t["text3"]}; font-size: 9pt; background: transparent; }}
            QLabel#UEmpty {{ color: {t["text3"]}; font-size: 11pt; background: transparent; }}
            QLabel#UImg {{ background: {t["bg3"]}; border: 1px solid {t["border2"]}; border-radius: 8px; }}
            QToolButton#UChip {{ background: {t["bg2"]}; border: 1px solid {t["border2"]}; border-radius: 13px;
                                 padding: 3px 12px; color: {t["text2"]}; font-size: 9pt; }}
            QToolButton#UChip:hover {{ background: {t["bg4"]}; }}
            QToolButton#UChip:checked {{ background: {t["accent_soft"]}; border-color: {t["accent_line"]};
                                         color: {t["accent"]}; font-weight: 700; }}
            QToolButton#UAct {{ background: {t["bg2"]}; border: 1px solid {t["border2"]}; border-radius: 8px;
                                padding: 6px 12px; color: {t["text"]}; }}
            QToolButton#UAct:hover {{ background: {t["bg4"]}; }}
            QToolButton#UAct:disabled {{ color: {t["text3"]}; }}
            QToolButton#UAct::menu-indicator {{ subcontrol-position: left center; left: 6px; }}
            QPlainTextEdit#UPrev {{ background: {t["editor_bg"]}; border: 1px solid {t["border2"]};
                                    border-radius: 8px; font-family: Consolas, monospace; font-size: 9pt; }}
        """)

        self._type_filter = ""            # "" = كل الأنواع
        self._preview_pid = None
        self._build_ui(t, bundle_path)

        if bundle_path:
            self._load(bundle_path)

    # ──────────────────────────────────────────────────────────
    # ── بناء الواجهة ─────────────────────────────────────────────
    def _act_button(self, text, icon, color, tip=""):
        b = QToolButton()
        b.setObjectName("UAct")
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setIcon(pro_icons.icon(icon, color, 15))
        b.setIconSize(QSize(15, 15))
        b.setCursor(Qt.PointingHandCursor)
        b.setMinimumHeight(32)
        if tip:
            b.setToolTip(tip)
        return b

    def _build_ui(self, t, bundle_path):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        # ── رأس: العنوان + المسار + فتح + تعليمات ──
        head = QFrame()
        head.setObjectName("UCard")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(12)
        badge = QLabel()
        badge.setFixedSize(38, 38)
        badge.setAlignment(Qt.AlignCenter)
        badge.setPixmap(pro_icons.pixmap("layers", t["accent"], 20))
        badge.setStyleSheet(f"background:{t['accent_soft']}; border-radius:10px;")
        hl.addWidget(badge)
        tv = QVBoxLayout()
        tv.setSpacing(1)
        title = QLabel("مستكشف Unity")
        title.setObjectName("UTitle")
        tv.addWidget(title)
        self.path_edit = QLineEdit(bundle_path)
        self.path_edit.setReadOnly(True)
        self.path_edit.setFrame(False)
        self.path_edit.setLayoutDirection(Qt.LeftToRight)
        self.path_edit.setAlignment(Qt.AlignRight | Qt.AlignAbsolute)
        self.path_edit.setPlaceholderText("لم تُفتح حزمة بعد")
        self.path_edit.setStyleSheet(f"background:transparent; border:none; color:{t['text3']}; font-size:9pt; padding:0;")
        tv.addWidget(self.path_edit)
        hl.addLayout(tv, 1)
        self.b_help = QPushButton("تعليمات")
        self.b_help.setProperty("variant", "ghost")
        self.b_help.setCheckable(True)
        self.b_help.setIcon(pro_icons.icon("info", t["text2"], 15))
        self.b_help.setToolTip("إظهار/إخفاء طريقة العمل")
        hl.addWidget(self.b_help)
        b_open = QPushButton(" فتح حزمة…\u200f")
        b_open.setProperty("variant", "primary")
        b_open.setIcon(pro_icons.icon("folder-open", t["on_accent"], 15))
        b_open.setMinimumHeight(34)
        b_open.clicked.connect(self._choose_bundle)
        self.b_open = b_open
        hl.addWidget(b_open)
        lay.addWidget(head)

        self.note = QLabel(
            "• نص (TextAsset): حدّده ← «استبدال بملف…»، أو «استخراج الكل» ← ترجم المجلد ← «استيراد ▸ مجلد مترجم».\n"
            "• حقول أي كائن مثل MonoBehaviour (كما في UABEA): «استخراج ▸ Dump» يكتب ملف \u2066.json\u2069 ← عدّل القيم ← "
            "«استيراد ▸ مجلد Dump»، أو «تحرير الحقول…» للتعديل هنا مباشرة.\n"
            "• صورة (Texture2D): «استبدال بملف…» ← اختر PNG/JPG/TGA.   • خط (Font): «استبدال بملف…» ← اختر TTF/OTF.\n"
            "• خام: «استبدال بملف…» مع ملف \u2066.bin\u2069 يكتب البايتات كما هي.\n"
            "• «احفظ نسخة معدّلة…» يكتب ملفاً جديداً ويتحقق منه — الأصل لا يُمسّ أبداً.\n"
            "• النقر بالزر الأيمن على أي صف يعرض الأوامر نفسها.")
        self.note.setWordWrap(True)
        self.note.setVisible(False)
        self.note.setStyleSheet(
            f"color:{t['text2']}; font-size:9pt; background:{t['bg2']};"
            f"border:1px solid {t['border']}; border-radius:8px; padding:8px 10px;")
        self.b_help.toggled.connect(self.note.setVisible)
        lay.addWidget(self.note)

        # ── شريط التصفية: بحث + نوع + معدّلة فقط + شجرة + عدّاد ──
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("ابحث بالاسم أو المسار أو المعرّف…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMinimumHeight(32)
        self.filter_edit.addAction(pro_icons.icon("search", t["text3"], 15), QLineEdit.LeadingPosition)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.cmb_type = QComboBox()
        self.cmb_type.setMinimumHeight(32)
        self.cmb_type.setMinimumWidth(210)
        self.cmb_type.setToolTip("اعرض نوعاً واحداً من الكائنات")
        self.cmb_type.addItem("كل الأنواع", "")
        self.cmb_type.currentIndexChanged.connect(self._on_type_combo)
        self.chk_dirty = QCheckBox("المعدّلة فقط")
        self.chk_dirty.setToolTip("اعرض الكائنات التي عدّلتها في هذه الجلسة ولم تُحفظ بعد")
        self.chk_dirty.toggled.connect(lambda _on: self._apply_filter(self.filter_edit.text()))
        self.chk_tree = QCheckBox("عرض كشجرة")
        self.chk_tree.setToolTip("مجلدات ← ملفات؛ تحديد مجلد = تحديد ملفاته")
        self.chk_tree.toggled.connect(self._on_tree_toggled)
        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet(f"color:{t['text2']};")
        frow.addWidget(self.filter_edit, 1)
        frow.addWidget(self.cmb_type)
        frow.addWidget(self.chk_dirty)
        frow.addWidget(self.chk_tree)
        frow.addWidget(self.count_lbl)
        lay.addLayout(frow)

        # ── أزرار الأنواع السريعة (تُبنى عند فتح الحزمة) ──
        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(6)
        self._chips = {}
        self.chips_row.addStretch(1)
        lay.addLayout(self.chips_row)

        # ── الجسم: (جدول | لوحة التفاصيل) أو صفحة «لا حزمة» ──
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["الكائن", "النوع", "المُعرّف", "الحجم", "الحالة"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 140), (2, 190), (3, 80), (4, 80)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, w)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.table)      # index 0 — الجدول
        self._tree = None                          # index 1 — الشجرة (تُبنى عند الطلب)

        self.panel = self._build_panel(t)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.view_stack)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([780, 310])

        empty = QWidget()
        ev = QVBoxLayout(empty)
        ev.addStretch(1)
        ic = QLabel()
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(pro_icons.pixmap("layers", t["text3"], 44))
        ev.addWidget(ic)
        el = QLabel("افتح حزمة Unity لعرض محتواها\n\u202a.bundle · .unity3d · .assets · .asset · .ab · .cy\u202c\nملفات level* و sharedassets* و globalgamemanagers عبر «كل الملفات»\u202c")
        el.setObjectName("UEmpty")
        el.setAlignment(Qt.AlignCenter)
        ev.addWidget(el)
        b_open2 = QPushButton(" فتح حزمة…\u200f")
        b_open2.setProperty("variant", "primary")
        b_open2.setMinimumHeight(34)
        b_open2.setFixedWidth(160)
        b_open2.clicked.connect(self._choose_bundle)
        ev.addWidget(b_open2, 0, Qt.AlignCenter)
        ev.addStretch(1)
        self.body = QStackedWidget()
        self.body.addWidget(empty)                 # 0
        self.body.addWidget(self.split)            # 1
        lay.addWidget(self.body, 1)

        # ── شريط الأوامر ──
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.b_extract = self._act_button("استخراج", "upload", t["info"], "استخراج الكائنات إلى مجلد")
        m = QMenu(self.b_extract)
        self.a_extract_sel = m.addAction("المحدد…\u200f", lambda: self._extract(selected_only=True))
        self.a_extract_all = m.addAction("كل المعروض…\u200f", lambda: self._extract(selected_only=False))
        m.addSeparator()
        self.b_dump = m.addAction("Dump للمحدد (\u2066.json\u2069)…\u200f", self._export_dumps)
        self.b_dump.setToolTip("يكتب حقول الكائنات المحددة ملفات ‎.json‎ قابلة للتعديل (Export Dump في UABEA)")
        m.setToolTipsVisible(True)
        self.b_extract.setMenu(m)
        self.b_extract.setPopupMode(QToolButton.InstantPopup)

        self.b_replace = self._act_button(
            "استبدال بملف…\u200f", "swap", t["warning"],
            "حدّد كائناً واحداً ← اختر الملف البديل:\nنص لـ TextAsset · صورة لـ Texture2D · خط لـ Font · "
            "‎.json‎ = Dump · ‎.bin‎ = خام")
        self.b_replace.clicked.connect(self._replace_text_asset)
        self.b_edit = self._act_button("تحرير الحقول…\u200f", "pen", t["accent"],
                                       "يفتح حقول الكائن المحدد للتعديل هنا (Edit Data في UABEA)")
        self.b_edit.clicked.connect(self._edit_fields)

        self.b_import_menu = self._act_button("استيراد", "download", t["success"], "إعادة ملفات معدَّلة إلى الحزمة دفعة واحدة")
        m2 = QMenu(self.b_import_menu)
        self.b_import = m2.addAction("مجلد مترجم (نصوص)…\u200f", self._import_translated)
        self.b_dump_in = m2.addAction("مجلد Dump (\u2066.json\u2069)…\u200f", self._import_dump_folder)
        self.b_import_menu.setMenu(m2)
        self.b_import_menu.setPopupMode(QToolButton.InstantPopup)

        self.b_save = QPushButton("احفظ نسخة معدّلة…\u200f")
        self.b_save.setProperty("variant", "primary")
        self.b_save.setIcon(pro_icons.icon("save", t["on_accent"], 15))
        self.b_save.setMinimumHeight(34)
        self.b_save.setEnabled(False)
        self.b_save.clicked.connect(self._save_modified)

        for w in (self.b_extract, self.b_replace, self.b_edit, self.b_import_menu):
            bar.addWidget(w)
        self.status = _ElideLabel("")
        self.status.setStyleSheet(f"color:{t['text2']};")
        bar.addWidget(self.status, 1)
        bar.addWidget(self.b_save)
        b_close = QPushButton("إغلاق")
        b_close.setProperty("variant", "ghost")
        b_close.setMinimumHeight(34)
        b_close.clicked.connect(self.reject)
        bar.addWidget(b_close)
        lay.addLayout(bar)

        self.stats = QLabel("لم تُفتح حزمة بعد.")
        self.stats.setStyleSheet(f"color:{t['text3']}; font-size:9pt;")
        lay.addWidget(self.stats)
        self._sync_actions()

    def _build_panel(self, t):
        p = QFrame()
        p.setObjectName("UPanel")
        p.setMinimumWidth(270)
        v = QVBoxLayout(p)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        self.p_name = QLabel("—")
        self.p_name.setObjectName("UName")
        self.p_name.setWordWrap(True)
        self.p_name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.p_name)
        self.p_type = QLabel("")
        self.p_type.setTextFormat(Qt.RichText)
        v.addWidget(self.p_type)
        self.p_fields = {}
        for key, label in (("pid", "المعرّف (PathID)"), ("size", "الحجم"), ("path", "المسار في الحزمة"), ("extra", "معلومات")):
            k = QLabel(label)
            k.setObjectName("UKey")
            val = QLabel("—")
            val.setObjectName("UVal")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if key in ("pid", "path"):
                val.setLayoutDirection(Qt.LeftToRight)
                val.setAlignment(Qt.AlignRight | Qt.AlignAbsolute)
            v.addWidget(k)
            v.addWidget(val)
            self.p_fields[key] = (k, val)
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color:{t['border']};")
        v.addWidget(sep)
        pk = QLabel("معاينة")
        pk.setObjectName("UKey")
        v.addWidget(pk)
        self.p_stack = QStackedWidget()
        self.p_hint = QLabel("حدّد كائناً لعرض تفاصيله ومعاينته.")
        self.p_hint.setObjectName("UHint")
        self.p_hint.setWordWrap(True)
        self.p_hint.setAlignment(Qt.AlignTop | Qt.AlignRight | Qt.AlignAbsolute)
        self.p_img = QLabel()
        self.p_img.setObjectName("UImg")
        self.p_img.setAlignment(Qt.AlignCenter)
        self.p_img.setMinimumHeight(80)
        self.p_text = QPlainTextEdit()
        self.p_text.setObjectName("UPrev")
        self.p_text.setReadOnly(True)
        self.p_text.setLayoutDirection(Qt.LeftToRight)
        self.p_text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.p_stack.addWidget(self.p_hint)     # 0
        self.p_stack.addWidget(self.p_img)      # 1
        self.p_stack.addWidget(self.p_text)     # 2
        v.addWidget(self.p_stack, 1)
        self.b_big_preview = QPushButton("عرض المعاينة")
        self.b_big_preview.setProperty("variant", "ghost")
        self.b_big_preview.setVisible(False)
        self.b_big_preview.clicked.connect(lambda: self._show_preview(force=True))
        v.addWidget(self.b_big_preview)
        return p

    # ── التصفية بالنوع ──────────────────────────────────────────
    def _rebuild_type_filters(self):
        counts = summarize(self._rows)
        self.cmb_type.blockSignals(True)
        self.cmb_type.clear()
        self.cmb_type.addItem(f"كل الأنواع  ({len(self._rows):,})", "")
        for typ, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower())):
            self.cmb_type.addItem(f"{typ}  ({n:,})", typ)
        self.cmb_type.blockSignals(False)
        while self.chips_row.count():
            it = self.chips_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._chips = {}
        order = [("", "الكل", len(self._rows))] + [(q, q, counts[q]) for q in QUICK_TYPES if counts.get(q)]
        for typ, label, n in order:
            b = QToolButton()
            b.setObjectName("UChip")
            b.setText(f"{label}  {n:,}")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, tp=typ: self.set_type_filter(tp))
            self.chips_row.addWidget(b)
            self._chips[typ] = b
        self.chips_row.addStretch(1)
        self._type_filter = ""
        self._sync_type_widgets()

    def _sync_type_widgets(self):
        for typ, b in self._chips.items():
            b.setChecked(typ == self._type_filter)
        i = self.cmb_type.findData(self._type_filter)
        self.cmb_type.blockSignals(True)
        self.cmb_type.setCurrentIndex(max(0, i))
        self.cmb_type.blockSignals(False)

    def set_type_filter(self, typ: str):
        """اعرض نوعاً واحداً ("" = الكل)."""
        self._type_filter = typ or ""
        self._sync_type_widgets()
        self._apply_filter(self.filter_edit.text())

    def _on_type_combo(self, _i):
        self.set_type_filter(self.cmb_type.currentData() or "")

    # ── التحديد واللوحة ─────────────────────────────────────────
    def _sync_actions(self):
        has = bool(self._session)
        rows = self._selected_rows() if has else []
        one = len(rows) == 1
        self.b_extract.setEnabled(has)
        self.a_extract_sel.setEnabled(bool(rows))
        self.b_dump.setEnabled(bool(rows))
        self.a_extract_all.setEnabled(has and bool(self._visible))
        self.b_replace.setEnabled(one)
        self.b_edit.setEnabled(one and rows[0].type != "AssetBundle")
        self.b_import_menu.setEnabled(has)
        self.b_save.setEnabled(bool(has and self._session.dirty))

    def _on_selection(self):
        self._sync_actions()
        rows = self._selected_rows()
        self._fill_panel(rows)

    def _show_fields(self, keys):
        for key, (k, val) in self.p_fields.items():
            k.setVisible(key in keys)
            val.setVisible(key in keys)

    def _fill_panel(self, rows):
        t = pro_theme.tok(self._mode)
        if not rows:
            self._preview_pid = None
            self.p_name.setText("لم يُحدَّد كائن")
            self.p_type.setText("")
            self._show_fields(())
            self.p_hint.setText("حدّد كائناً لعرض تفاصيله ومعاينته.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(False)
            return
        if len(rows) > 1:
            self._preview_pid = None
            total = sum(r.size for r in rows)
            self.p_name.setText(f"{len(rows):,} كائناً محدداً")
            self.p_type.setText("")
            self._show_fields(("size", "extra"))
            self.p_fields["size"][1].setText(format_size(total))
            self.p_fields["extra"][1].setText("، ".join(f"{k} ×{n}" for k, n in summarize(rows).most_common(5)))
            self.p_hint.setText("المعاينة لكائن واحد. «استخراج» و«Dump» يعملان على كل المحدد.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(False)
            return
        r = rows[0]
        col = t.get(TYPE_COLOR.get(r.type, ""), t["text2"])
        dirty = r.path_id in self._session.dirty
        self.p_name.setText(r.name or f"{r.type}_{r.path_id}")
        badge = (f"<span style='color:{col}; font-weight:700;'>● {r.type}</span>"
                 + (f"&nbsp;&nbsp;<span style='color:{t['warning']};'>● معدّل — لم يُحفظ</span>" if dirty else ""))
        self.p_type.setText(badge)
        self._show_fields(("pid", "size", "path", "extra"))
        self.p_fields["pid"][1].setText(str(r.path_id))
        self.p_fields["size"][1].setText(_fmt_size(r.size) if r.size < 1024 else f"{format_size(r.size)}  ({r.size:,} بايت)")
        self.p_fields["path"][1].setText(r.container or "—")
        extra = self._extra_info(r)
        self.p_fields["extra"][1].setText(extra)
        # لا تُعرض خانات فارغة: تترك المساحة للمعاينة
        self._show_fields(tuple(k for k, v in (("pid", True), ("size", True), ("path", bool(r.container)),
                                               ("extra", bool(extra and extra != "—"))) if v))
        self._preview_pid = r.path_id
        self._show_preview(force=False)

    def _extra_info(self, r) -> str:
        try:
            if r.type == "Texture2D":
                from utils.unity_explorer import texture_info
                i = texture_info(self._session, r.path_id)
                return f"{i['width']}×{i['height']} · {i['format']}" + (f" · {i['mips']} mips" if i["mips"] > 1 else "")
            if r.type == "Font":
                from utils.unity_explorer import font_bytes
                data, kind = font_bytes(self._session, r.path_id)
                return f"{kind} · {format_size(len(data))}" if data else "خط مخبوز كصورة (بلا ملف خط)"
            if r.type == "TextAsset":
                from utils.unity_explorer import read_text_asset_text
                txt = read_text_asset_text(self._session, r.path_id)
                return f"{len(txt):,} حرفاً · {txt.count(chr(10)) + 1:,} سطراً"
        except Exception:
            return "—"
        return "—"

    def _show_preview(self, force: bool):
        pid = self._preview_pid
        row = next((r for r in self._rows if r.path_id == pid), None)
        self.b_big_preview.setVisible(False)
        if row is None or not self._session:
            return
        try:
            if row.type == "Texture2D":
                self._preview_texture(row, force)
                return
            if row.type == "TextAsset":
                from utils.unity_explorer import read_text_asset_text
                txt = read_text_asset_text(self._session, pid)
            elif row.type == "AssetBundle":
                self.p_hint.setText("كائن فهرس الحزمة نفسها.")
                self.p_stack.setCurrentIndex(0)
                return
            else:
                if row.size > PREVIEW_AUTO_BYTES and not force:
                    self.p_hint.setText(f"كائن كبير ({format_size(row.size)}) — المعاينة عند الطلب.")
                    self.p_stack.setCurrentIndex(0)
                    self.b_big_preview.setVisible(True)
                    return
                txt = export_dump_text(self._session, pid)
        except BundleError as exc:
            self.p_hint.setText(str(exc).split("\n")[0])
            self.p_stack.setCurrentIndex(0)
            return
        except Exception as exc:                      # noqa: BLE001 — المعاينة لا تُسقط النافذة
            self.p_hint.setText(f"تعذّرت المعاينة: {exc}")
            self.p_stack.setCurrentIndex(0)
            return
        more = len(txt) > PREVIEW_TEXT_CHARS
        self.p_text.setPlainText(txt[:PREVIEW_TEXT_CHARS] + ("\n…" if more else ""))
        self.p_stack.setCurrentIndex(2)

    def _preview_texture(self, row, force: bool):
        from utils.unity_explorer import _pending, texture_info
        obj = self._session.objects_by_id.get(row.path_id)
        if obj is not None and _pending(obj) is not None:
            self.p_hint.setText("صورة عُدّلت في هذه الجلسة — تظهر معاينتها بعد حفظ النسخة وفتحها.")
            self.p_stack.setCurrentIndex(0)
            return
        info = texture_info(self._session, row.path_id)
        if info["width"] * info["height"] > PREVIEW_AUTO_PIXELS and not force:
            self.p_hint.setText(f"صورة كبيرة ({info['width']}×{info['height']}) — فكّها يستهلك ذاكرة.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(True)
            return
        self.setCursor(Qt.WaitCursor)
        try:
            img = obj.read().image
            img = img.convert("RGBA")
            img.thumbnail((520, 520))
            qi = QImage(img.tobytes("raw", "RGBA"), img.size[0], img.size[1], img.size[0] * 4,
                        QImage.Format_RGBA8888).copy()
        finally:
            self.setCursor(Qt.ArrowCursor)
        self.p_stack.setCurrentIndex(1)
        w = max(120, self.p_stack.width() - 12)
        h = max(110, self.p_stack.height() - 12)
        self.p_img.setPixmap(QPixmap.fromImage(qi).scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _on_double_click(self, *_a):
        rows = self._selected_rows()
        if len(rows) == 1 and rows[0].type not in ("TextAsset", "Texture2D", "AssetBundle"):
            self._edit_fields()
        else:
            self._preview_selected()

    def _context_menu(self, pos):
        rows = self._selected_rows()
        if not rows:
            return
        m = QMenu(self)
        one = len(rows) == 1
        m.addAction("استخراج المحدد…\u200f", lambda: self._extract(selected_only=True))
        m.addAction("تصدير Dump (\u2066.json\u2069)…\u200f", self._export_dumps)
        m.addSeparator()
        a = m.addAction("استبدال بملف…\u200f", self._replace_text_asset)
        a.setEnabled(one)
        a = m.addAction("تحرير الحقول…\u200f", self._edit_fields)
        a.setEnabled(one and rows[0].type != "AssetBundle")
        m.addSeparator()
        a = m.addAction("نسخ المعرّف", lambda: self._copy(str(rows[0].path_id)))
        a.setEnabled(one)
        a = m.addAction("نسخ الاسم", lambda: self._copy(rows[0].container or rows[0].name))
        a.setEnabled(one)
        m.addAction(f"اعرض هذا النوع فقط ({rows[0].type})", lambda: self.set_type_filter(rows[0].type))
        src = self.sender() if self.sender() in (self.table, self._tree) else self.table
        m.exec(src.viewport().mapToGlobal(pos))

    def _copy(self, text):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text or "")
        self.status.setText("نُسخ.")

    def _choose_bundle(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "افتح حزمة Unity", self._dir or "", _FILTER_EXTS)
        if path and self._confirm_discard():
            self._load(path)

    def _load(self, path: str):
        self.setCursor(Qt.WaitCursor)
        try:
            try:
                session = self._factory(path)
            except BundleError as exc:
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.warning(self, "مستكشف Unity", str(exc))
                return
            except Exception as exc:
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.critical(self, "مستكشف Unity", f"خطأ غير متوقع: {exc}")
                return
            self._session = session
            self._path = path
            self._dir = os.path.dirname(path)
            self.path_edit.setText(path)
            self._rows = list_objects(session)
            self.b_save.setEnabled(False)
            self.chk_dirty.setChecked(False)
            self._rebuild_type_filters()
            self.body.setCurrentIndex(1)
            self._apply_filter(self.filter_edit.text())
            self._update_stats()
            self._fill_panel([])
            self._sync_actions()
        finally:
            self.setCursor(Qt.ArrowCursor)

    def _update_stats(self):
        if not self._session:
            return
        counts = summarize(self._rows)
        total = sum(r.size for r in self._rows)
        top = "، ".join(f"\u2066{typ} ×{n}\u2069" for typ, n in counts.most_common(6))
        nd = len(self._session.dirty)
        suffix = f" · {nd:,} تعديلات غير محفوظة" if nd else ""
        self.stats.setText(
            f"{len(self._rows):,} كائناً · الإجمالي \u2066{format_size(total)}\u2069 · {top}{suffix}")

    def _apply_filter(self, query: str = ""):
        q = (query or "").strip().lower()
        typ = self._type_filter
        only_dirty = self.chk_dirty.isChecked()
        dirty = self._session.dirty if self._session else set()
        keep = {r.path_id for r in self._selected_rows()} if self._session else set()
        self._visible = [
            r for r in self._rows
            if (not typ or r.type == typ)
            and (not only_dirty or r.path_id in dirty)
            and (not q or q in r.name.lower() or q in r.type.lower() or q in r.container.lower()
                 or q in str(r.path_id))
        ]
        t = pro_theme.tok(self._mode)
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setRowCount(len(self._visible))
        for i, r in enumerate(self._visible):
            shown = r.container or r.name or f"{r.type}_{r.path_id}"
            it = QTableWidgetItem(shown)
            it.setToolTip(shown)
            it.setData(_VIdRole, r.path_id)
            self.table.setItem(i, 0, it)
            ty = QTableWidgetItem("● " + r.type)
            ty.setForeground(QColor(t.get(TYPE_COLOR.get(r.type, ""), t["text2"])))
            self.table.setItem(i, 1, ty)
            self.table.setItem(i, 2, _NumItem(str(r.path_id), r.path_id))
            self.table.setItem(i, 3, _NumItem("\u2066" + _fmt_size(r.size) + "\u2069", r.size))
            is_dirty = r.path_id in dirty
            stt = _NumItem("● معدّل" if is_dirty else "", 1 if is_dirty else 0)
            if is_dirty:
                stt.setForeground(QColor(t["warning"]))
                stt.setToolTip("عُدّل في هذه الجلسة — لم يُحفظ بعد")
            self.table.setItem(i, 4, stt)
            if r.path_id in keep:
                for c in range(5):
                    self.table.item(i, c).setSelected(True)
        self.table.setSortingEnabled(True)
        self.table.blockSignals(False)
        shown_n, total_n = len(self._visible), len(self._rows)
        self.count_lbl.setText(f"{shown_n:,} من {total_n:,}" if shown_n != total_n else f"{total_n:,} كائناً")
        if getattr(self, "chk_tree", None) is not None and self.chk_tree.isChecked():
            self._refresh_tree()
        self._on_selection()

    def _on_tree_toggled(self, checked: bool):
        if checked:
            self._refresh_tree()
            if self._tree is not None:
                self.view_stack.setCurrentIndex(1)
        else:
            self.view_stack.setCurrentIndex(0)
        self._on_selection()

    def _refresh_tree(self):
        old = self._tree
        entries = [
            (r.container or r.name or f"{r.type}_{r.path_id}", r.type, r.size, r)
            for r in self._visible
        ]
        self._tree = build_tree(entries, mode=self._mode, parent=self)
        self._tree.itemDoubleClicked.connect(self._preview_selected)
        # الشجرة تُعاد بناؤها مع كل فلترة: اربط التحديد وقائمة الزر الأيمن في كل مرة
        self._tree.itemSelectionChanged.connect(self._on_selection)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._context_menu)
        if old is not None:
            self.view_stack.removeWidget(old)
            old.deleteLater()
        self.view_stack.addWidget(self._tree)
        # إزالة الشجرة القديمة تُرجع المكدّس إلى الجدول؛ أبقِ الشجرة ظاهرة ما دام الخيار مفعّلاً
        if self.chk_tree.isChecked():
            self.view_stack.setCurrentWidget(self._tree)

    def _selected_rows(self):
        if getattr(self, "view_stack", None) is not None and self.view_stack.currentIndex() == 1 and self._tree is not None:
            rows, seen = [], set()
            for r in selected_entries(self._tree):
                if r.path_id not in seen:
                    seen.add(r.path_id)
                    rows.append(r)
            return rows
        ids, seen = [], set()
        for it in self.table.selectedItems():
            if it.column() == 0:
                pid = it.data(_VIdRole)
                if pid is not None and pid not in seen:
                    seen.add(pid)
                    ids.append(pid)
        return [r for r in self._rows if r.path_id in ids]

    def _extract(self, selected_only: bool):
        if not self._session:
            self.status.setText("افتح حزمة أولاً.")
            return
        rows = self._selected_rows() if selected_only else list(self._visible)
        if not rows:
            self.status.setText("حدّد كائناً واحداً على الأقل.")
            return
        dest = QFileDialog.getExistingDirectory(self, "اختر مجلد الاستخراج", self._dir or "")
        if not dest:
            return
        self.setCursor(Qt.WaitCursor)
        try:
            saved, skipped = extract_objects(self._session, rows, dest)
        except Exception as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Unity", f"تعذّر الاستخراج: {exc}")
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        msg = f"استُخرج {len(saved)} ملفاً إلى:\n{dest}"
        if skipped:
            msg += "\n\nالمتخطّى:\n" + "\n".join(f"⚠ {n} — {w}" for n, w in skipped[:10])
            if len(skipped) > 10:
                msg += f"\n… و{len(skipped) - 10} أخرى"
        box = QMessageBox(QMessageBox.Information if not skipped else QMessageBox.Warning,
                          "استخراج", msg, QMessageBox.NoButton, self)
        b_open = box.addButton("فتح المجلد", QMessageBox.ActionRole)
        box.addButton("إغلاق", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(dest))
        self.status.setText(f"استُخرج {len(saved)} / أُغفل {len(skipped)}")

    def _replace_text_asset(self):
        rows = self._selected_rows()
        if len(rows) != 1:
            self.status.setText("حدّد كائن TextAsset واحداً فقط للاستبدال.")
            return
        row = rows[0]
        if row.type != "TextAsset":
            flt = {"Texture2D": "صور (*.png *.jpg *.jpeg *.bmp *.tga *.webp);;",
                   "Font": "خطوط (*.ttf *.otf *.ttc);;"}.get(row.type, "")
            src, _ = QFileDialog.getOpenFileName(
                self, "اختر الملف البديل", self._dir or "",
                flt + "Dump (*.json);;خام (*.bin *.dat *.raw);;كل الملفات (*.*)")
            if src:
                self._replace_with_file(row, src)
            return
        src, _ = QFileDialog.getOpenFileName(
            self, "اختر ملف النص الجديد", self._dir or "", "كل الملفات (*.*)")
        if not src:
            return
        try:
            with open(src, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            QMessageBox.critical(self, "مستكشف Unity", f"تعذّر قراءة الملف: {exc}")
            return
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("utf-16", errors="replace")
        preview = text if len(text) <= 400 else text[:400] + "…"
        ok = QMessageBox.question(
            self, "تأكيد الاستبدال",
            f"استبدال محتوى «{row.name or row.path_id}» بالنص التالي؟\n\n{preview}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ok != QMessageBox.Yes:
            return
        try:
            replace_text_asset(self._session, row.path_id, text)
        except BundleError as exc:
            QMessageBox.warning(self, "مستكشف Unity", str(exc))
            return
        self.b_save.setEnabled(True)
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        self.status.setText(f"أُبدل TextAsset #{row.path_id} — «احفظ نسخة معدّلة» للحفظ في ملف جديد.")

    def _confirm_discard(self) -> bool:
        """تعديلات لم تُحفظ: كانت تضيع بصمت عند الإغلاق أو فتح حزمة أخرى."""
        if not self._session or not self._session.dirty:
            return True
        n = len(self._session.dirty)
        ans = QMessageBox.question(
            self, "تعديلات غير محفوظة",
            f"عدّلتَ {n} كائناً ولم تحفظ نسخة معدّلة بعد.\nتجاهل التعديلات؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return ans == QMessageBox.Yes

    def reject(self):
        if self._confirm_discard():
            super().reject()

    # ── أدوات نمط UABEA ─────────────────────────────────────────
    def _after_change(self, msg: str):
        self._update_stats()
        self._apply_filter(self.filter_edit.text())      # يحدّث عمود «الحالة» واللوحة والأزرار
        self.status.setText(msg)

    def _replace_with_file(self, row, src: str) -> bool:
        """استبدال كائن غير نصي بملف (صورة/خط/Dump/خام). يرجع True عند النجاح."""
        self.setCursor(Qt.WaitCursor)
        try:
            notes = replace_from_file(self._session, row, src)
        except (BundleError, OSError) as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.warning(self, "مستكشف Unity", str(exc))
            return False
        finally:
            self.setCursor(Qt.ArrowCursor)
        self._after_change(f"{notes[0]} #{row.path_id} — «احفظ نسخة معدّلة» للحفظ في ملف جديد.")
        if len(notes) > 1:
            QMessageBox.information(self, "مستكشف Unity", "\n\n".join(notes))
        return True

    def _export_dumps(self):
        if not self._session:
            self.status.setText("افتح حزمة أولاً.")
            return
        rows = [r for r in self._selected_rows()]
        if not rows:
            self.status.setText("حدّد كائناً واحداً على الأقل لتصدير حقوله.")
            return
        dest = QFileDialog.getExistingDirectory(self, "اختر مجلد الـ Dump", self._dir or "")
        if dest:
            self._export_dumps_to(rows, dest)

    def _export_dumps_to(self, rows, dest: str):
        self.setCursor(Qt.WaitCursor)
        try:
            saved, skipped = export_dumps(self._session, rows, dest)
        except OSError as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Unity", f"تعذّر التصدير: {exc}")
            return [], []
        finally:
            self.setCursor(Qt.ArrowCursor)
        self.status.setText(f"صُدِّر Dump لـ {len(saved)} كائناً / أُغفل {len(skipped)}")
        if skipped:
            QMessageBox.warning(
                self, "تصدير Dump",
                f"صُدِّر {len(saved)} ملفاً إلى:\n{dest}\n\nالمتخطّى:\n"
                + "\n".join(f"⚠ {n} — {w}" for n, w in skipped[:8])
                + (f"\n… و{len(skipped) - 8} أخرى" if len(skipped) > 8 else ""))
        return saved, skipped

    def _import_dump_folder(self):
        if not self._session:
            self.status.setText("افتح حزمة أولاً.")
            return
        folder = QFileDialog.getExistingDirectory(self, "اختر مجلد الـ Dump المعدَّل", self._dir or "")
        if folder:
            self._import_dump_folder_from(folder)

    def _import_dump_folder_from(self, folder: str):
        self.setCursor(Qt.WaitCursor)
        try:
            applied, failed, unmatched = import_dump_folder(self._session, folder)
        finally:
            self.setCursor(Qt.ArrowCursor)
        self._after_change(f"Dump: طُبِّق {len(applied)} · فشل {len(failed)} · بلا كائن مطابق {len(unmatched)}")
        if failed or unmatched or not applied:
            lines = [f"طُبِّق: {len(applied)}"]
            if not applied and not failed:
                lines.append("لا ملف معدَّل في المجلد (الملفات المطابقة للأصل تُتجاهل).")
            if failed:
                lines.append("\nفشل:")
                lines += [f"⚠ {n} — {w}" for n, w in failed[:8]]
            if unmatched:
                lines.append("\nبلا كائن مطابق (الاسم يجب أن ينتهي بـ «-المعرّف.json»):")
                lines += [f"• {n}" for n in unmatched[:8]]
            QMessageBox.warning(self, "استيراد مجلد Dump", "\n".join(lines))
        return applied, failed, unmatched

    def _edit_fields(self):
        rows = self._selected_rows()
        if not self._session or len(rows) != 1:
            self.status.setText("حدّد كائناً واحداً لتحرير حقوله.")
            return
        row = rows[0]
        try:
            text = export_dump_text(self._session, row.path_id)
        except BundleError as exc:
            QMessageBox.warning(self, "مستكشف Unity", str(exc))
            return
        if len(text) > EDIT_DUMP_LIMIT:
            QMessageBox.information(
                self, "تحرير الحقول",
                f"حقول هذا الكائن كبيرة ({format_size(len(text))}) — استعمل «تصدير Dump…»، عدّل الملف "
                "بمحرّر نصوص، ثم أعده بـ «استبدال هذا الأصل بملف…».")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"تحرير الحقول — {row.name or row.path_id} ({row.type})")
        dlg.setLayoutDirection(Qt.RightToLeft)
        dlg.resize(820, 600)
        v = QVBoxLayout(dlg)
        t = pro_theme.tok(self._mode)
        hdr = QLabel("عدّل القيم فقط — أسماء الحقول وأنواعها يجب أن تبقى كما هي. "
                     "الحقول الثنائية تظهر \u2066{\"$bytes\": \"…\"}\u2069 (base64).")
        hdr.setWordWrap(True)
        hdr.setStyleSheet(f"color:{t['text2']}; font-size:9pt;")
        v.addWidget(hdr)
        edit = QPlainTextEdit()
        edit.setLayoutDirection(Qt.LeftToRight)
        edit.setFont(QFont("Consolas", 9))
        edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        edit.setPlainText(text)
        v.addWidget(edit, 1)
        err = QLabel("")
        err.setWordWrap(True)
        err.setStyleSheet(f"color:{t['danger']};")
        v.addWidget(err)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("تطبيق")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        v.addWidget(bb)

        def _apply():
            new = edit.toPlainText()
            if new == text:
                dlg.reject()
                return
            if self._apply_fields(row, new, err):
                dlg.accept()

        bb.accepted.connect(_apply)
        bb.rejected.connect(dlg.reject)
        self._edit_dialog = dlg
        self._edit_widget = edit
        try:
            dlg.exec()
        finally:
            self._edit_dialog = self._edit_widget = None
            _dispose_dialog(dlg)

    def _apply_fields(self, row, text: str, err_label=None) -> bool:
        try:
            import_dump_text(self._session, row.path_id, text)
        except BundleError as exc:
            if err_label is not None:
                err_label.setText(str(exc))
            else:
                QMessageBox.warning(self, "مستكشف Unity", str(exc))
            return False
        self._after_change(f"عُدّلت حقول #{row.path_id} — «احفظ نسخة معدّلة» للحفظ في ملف جديد.")
        return True

    def _import_translated(self):
        if not self._session:
            self.status.setText("افتح حزمة أولاً.")
            return
        rows_sel = self._selected_rows()
        if len(rows_sel) == 1 and rows_sel[0].type == "TextAsset":
            row = rows_sel[0]
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("استيراد المترجَم")
            box.setText(f"حدّدت «{row.container or row.name or row.path_id}» واحداً فقط — ماذا تريد استيراده؟")
            b_single = box.addButton("ملف واحد…", QMessageBox.AcceptRole)
            b_folder = box.addButton("شجرة مجلد كاملة…", QMessageBox.AcceptRole)
            box.addButton("إلغاء", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_single:
                self._replace_text_asset()
                return
            if clicked is not b_folder:
                return
        folder = QFileDialog.getExistingDirectory(
            self, "اختر مجلد النسخ المترجمة (نفس شجرة «استخراج الكل»)", self._dir or "")
        if not folder:
            return
        self.setCursor(Qt.WaitCursor)
        try:
            report = apply_translated_folder(self._session, folder)
        except BundleError as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Unity", str(exc))
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        lines = []
        if report.applied:
            lines.append(f"✓ استُبدل {len(report.applied)} نصاً — اضغط «احفظ نسخة معدّلة…» للحفظ.")
        else:
            lines.append("لم يطابق أي ملف TextAsset — تأكد أن المجلد هو شجرة الاستخراج نفسها.")
        if report.failed:
            lines.append(f"\n✗ فشل {len(report.failed)} ملف:\n"
                         + "\n".join(f"• {n} — {w}" for n, w in report.failed[:10]))
        if report.untouched:
            lines.append(f"\n○ {len(report.untouched)} نصاً في الحزمة بلا ملف مقابله (لم يُمسّ):\n"
                         + "\n".join(f"• {n}" for n in report.untouched[:10]))
        if report.unmatched:
            lines.append(f"\n≡ {len(report.unmatched)} ملفاً نصياً في المجلد بلا TextAsset مقابل (يُتجاهل):\n"
                         + "\n".join(f"• {n}" for n in report.unmatched[:10]))
        if report.applied:
            self.b_save.setEnabled(True)
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        self.status.setText(f"استورد: {len(report.applied)} ✓ / {len(report.failed)} ✗")
        box = QMessageBox.information if not report.failed else QMessageBox.warning
        box(self, "استيراد المجلد المترجم", "\n".join(lines))

    def _save_modified(self):
        if not self._session or not self._session.dirty:
            self.status.setText("لا توجد تعديلات لحفظها.")
            return
        base, ext = os.path.splitext(self._path)
        suggested = f"{base}_modified{ext or '.bundle'}"
        dest, _ = QFileDialog.getSaveFileName(
            self, "احفظ نسخة معدّلة", suggested, _FILTER_EXTS)
        if not dest:
            return
        self.setCursor(Qt.WaitCursor)
        try:
            size = save_bundle(self._session, dest)
        except BundleError as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Unity", str(exc))
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        ok, notes = verify_bundle(self._path, dest)
        self.b_save.setEnabled(False)
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        if ok:
            self.status.setText(f"حُفظت نسخة معدّلة ✓ ({format_size(size)})")
            QMessageBox.information(self, "مستكشف Unity", notes[0] + "\n\n" + dest)
        else:
            self.status.setText("⚠ حُفظت النسخة لكن التحقق منها فشل")
            QMessageBox.critical(
                self, "مستكشف Unity — تحذير التحقق",
                "الحزمة حُفظت في ملف جديد لكن التحقق بعد الحفظ وجد فروقاً:\n\n"
                + "\n".join(f"• {n}" for n in notes)
                + "\n\nالأصل لم يُلمس. لا تعتمد على هذه النسخة قبل فهم الفرق.")

    def _preview_selected(self, *_args):
        rows = self._selected_rows()
        if not rows or not self._session:
            return
        row = rows[0]
        sample = object_preview_text(self._session, row.path_id)
        if sample is None:
            QMessageBox.information(
                self, "معاينة",
                "المحتوى ثنائي مهيكل — لا يظهر كنص مقروء.\n"
                "استخرجه خاماً (.bin) افحصه بأدواته المخصصة.")
            return
        text, enc = sample
        dlg = QDialog(self)
        dlg.setWindowTitle(f"معاينة — {row.name or row.path_id} ({enc})")
        dlg.setLayoutDirection(Qt.RightToLeft)
        dlg.resize(760, 520)
        v = QVBoxLayout(dlg)
        t = pro_theme.tok(self._mode)
        hdr = QLabel(f"{row.name or row.path_id}\n({enc} — أول 256 KB — معاينة تقريبية)")
        hdr.setStyleSheet(f"color:{t['text2']}; font-size:9pt;")
        hdr.setWordWrap(True)
        v.addWidget(hdr)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setFont(QFont("Consolas", 9))
        edit.setPlainText(text)
        v.addWidget(edit, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

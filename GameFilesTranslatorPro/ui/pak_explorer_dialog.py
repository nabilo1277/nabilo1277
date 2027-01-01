#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة «مستكشف Pak» — عرض واستخراج واستبدال محتوى أي حزمة Unreal Engine (.pak V1–V13).

ماذا تفعل: تقرأ فهرس الحزمة، تعرض المداخل مع النوع والحجم، تسمح بتصفية
واستخراج أي مدخل أو المعروض، معاينة نصية/صورية، استبدال أي مدخل بملف خارجي،
وحفظ «نسخة معدّلة ‎_P.pak‎» دون لمس الأصل.
ماذا لا تفعل (ولماذا):
  • لا تفسّر الأصول المطبوخة هنا (.uasset/.uexp) — لترجمة جداول DataTable
    افتح الحزمة من النافذة الرئيسية: المعالج «Unreal DataTable» يقرؤها.
  • حاويات IoStore (.utoc/.ucas) غير مدعومة — افتح ملف .pak المرافق أو استعمل repak.
"""
from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QCheckBox, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QStackedWidget, QWidget,
)
from ui import pro_theme, pro_icons
from ui.explorer_tree import build_tree, selected_entries
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.pak_explorer import (
    extract_entries, extract_text_sample, format_size, list_entries,
    open_pak, summarize, suggest_modified_path, write_iostore_side_files,
)
from file_handlers.pak_format import PakEncryptedError, PakError
from file_handlers.unreal_pak_handler import is_iostore_pak

_VNameRole = Qt.UserRole

QUICK_EXTS = (".locres", ".uasset", ".uexp", ".json", ".txt", ".ini", ".csv", ".po")
TYPE_COLOR = {
    ".locres": "success", ".uasset": "accent", ".uexp": "accent",
    ".json": "teal", ".txt": "teal", ".csv": "teal", ".po": "teal",
    ".ini": "warning", ".cfg": "warning",
    ".png": "info", ".jpg": "info", ".jpeg": "info", ".tga": "info", ".psd": "info",
    ".ttf": "violet", ".otf": "violet", ".ufont": "violet",
    ".ogg": "pink", ".wav": "pink", ".mp3": "pink",
}
PREVIEW_TEXT_CHARS = 6000
PREVIEW_AUTO_BYTES = 256 * 1024

def _fmt_size(n: int) -> str:
    return f"{n:,} B" if 0 < n < 1024 else format_size(n)

class _ElideLabel(QLabel):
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
    def __init__(self, text, value):
        super().__init__(text)
        self._v = value
        self.setTextAlignment(Qt.AlignCenter)
    def __lt__(self, other):
        return self._v < getattr(other, "_v", 0)

_FILTER_PAK = "Unreal Pak (*.pak);;كل الملفات (*.*)"

class PakExplorerDialog(QDialog):
    def __init__(self, parent=None, *, pak_path: str = "", aes_key: str = "",
                 oodle_path: str = "", start_dir: str = "",
                 on_remember_key=None, pak_factory=None):
        super().__init__(parent)
        self._mode = getattr(parent, "_ui_mode", "dark") if parent else "dark"
        t = pro_theme.tok(self._mode)
        self._pak = None
        self._path = ""
        self._rows = []
        self._visible = []
        self._dir = start_dir
        self._key = aes_key
        self._oodle = oodle_path
        self._remember = on_remember_key
        self._factory = pak_factory or open_pak
        self._replacements: dict[str, bytes] = {}
        self._dirty: set[str] = set()
        self._type_filter = ""
        self._preview_name = None
        self.setWindowTitle("مستكشف Pak — عرض · استخراج · استبدال · حفظ نسخة معدّلة")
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
        self._build_ui(t, pak_path)
        if pak_path:
            self._load(pak_path)

    # ── مساعدات UI ────────────────────────────────────────────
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

    def _build_ui(self, t, pak_path):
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
        title = QLabel("مستكشف Pak")
        title.setObjectName("UTitle")
        tv.addWidget(title)
        self.path_edit = QLineEdit(pak_path)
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
        b_open.clicked.connect(self._choose_pak)
        self.b_open = b_open
        hl.addWidget(b_open)
        lay.addWidget(head)

        self.note = QLabel(
            "• يعرض أي حزمة Unreal (V1–V13): يفك التشفير/الضغط عند الحاجة ويعرض الفهرس.\n"
            "• حدّد مدخلاً ← «معاينة» للنص أو الصورة، أو «استبدال بملف…» لتبديل محتواه.\n"
            "• «استخراج» يكتب المحدد أو كل المعروض إلى مجلد تختاره (آمن من Zip-Slip).\n"
            "• «احفظ نسخة معدّلة…» يكتب ملفاً جديداً ‎*_P.pak‎ — الأصل لا يُمسّ أبداً. لألعاب IoStore (UE5) ينسخ أيضاً ‎global.utoc/.ucas‎.\n"
            "• النقر بالزر الأيمن على أي صف يعرض الأوامر نفسها. «عرض كشجرة» يبدّل إلى شجرة مجلدات.")
        self.note.setWordWrap(True)
        self.note.setVisible(False)
        self.note.setStyleSheet(
            f"color:{t['text2']}; font-size:9pt; background:{t['bg2']};"
            f"border:1px solid {t['border']}; border-radius:8px; padding:8px 10px;")
        self.b_help.toggled.connect(self.note.setVisible)
        lay.addWidget(self.note)

        # ── مفتاح AES اختياري ──
        self.key_edit = QLineEdit(self._key)
        self.key_edit.setPlaceholderText("مفتاح AES-256 للعبة (hex أو base64) — اختياري للحزم المشفّرة فقط")
        self.key_edit.setStyleSheet(f"color:{t['text2']};")
        # لا نضع تلميحاً طويلاً هنا — الشرح فوق
        lay.addWidget(self.key_edit)

        # ── شريط التصفية: بحث + نوع + مرشحو الترجمة + شجرة + عدّاد ──
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("ابحث بالاسم أو النوع…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMinimumHeight(32)
        self.filter_edit.addAction(pro_icons.icon("search", t["text3"], 15), QLineEdit.LeadingPosition)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.cmb_type = QComboBox()
        self.cmb_type.setMinimumHeight(32)
        self.cmb_type.setMinimumWidth(210)
        self.cmb_type.setToolTip("اعرض نوعاً واحداً من الملفات")
        self.cmb_type.addItem("كل الأنواع", "")
        self.cmb_type.currentIndexChanged.connect(self._on_type_combo)
        self.chk_hints = QCheckBox("مرشحو الترجمة فقط ⭐")
        self.chk_hints.setToolTip("يعرض فقط المداخل التي يشبه اسمها ملفات الترجمة")
        self.chk_hints.toggled.connect(lambda _on: self._apply_filter(self.filter_edit.text()))
        self.chk_tree = QCheckBox("عرض كشجرة")
        self.chk_tree.setToolTip("مجلدات ← ملفات؛ تحديد مجلد = تحديد ملفاته")
        self.chk_tree.toggled.connect(self._on_tree_toggled)
        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet(f"color:{t['text2']};")
        frow.addWidget(self.filter_edit, 1)
        frow.addWidget(self.cmb_type)
        frow.addWidget(self.chk_hints)
        frow.addWidget(self.chk_tree)
        frow.addWidget(self.count_lbl)
        lay.addLayout(frow)

        # ── أزرار الأنواع السريعة ──
        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(6)
        self._chips = {}
        self.chips_row.addStretch(1)
        lay.addLayout(self.chips_row)

        # ── الجسم: (جدول | لوحة التفاصيل) أو صفحة «لا حزمة» ──
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["المدخل", "النوع", "الحجم", "⭐", "الحالة"])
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
        for c, w in ((1, 120), (2, 90), (3, 40), (4, 80)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, w)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.table)
        self._tree = None

        self.panel = self._build_panel(t)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.view_stack)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([760, 320])

        empty = QWidget()
        ev = QVBoxLayout(empty)
        ev.addStretch(1)
        ic = QLabel()
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(pro_icons.pixmap("layers", t["text3"], 44))
        ev.addWidget(ic)
        el = QLabel("افتح حزمة Pak لعرض محتواها\n\u202a.pak  (V1–V13)\u202c")
        el.setObjectName("UEmpty")
        el.setAlignment(Qt.AlignCenter)
        ev.addWidget(el)
        b_open2 = QPushButton(" فتح حزمة…\u200f")
        b_open2.setProperty("variant", "primary")
        b_open2.setMinimumHeight(34)
        b_open2.setFixedWidth(160)
        b_open2.clicked.connect(self._choose_pak)
        ev.addWidget(b_open2, 0, Qt.AlignCenter)
        ev.addStretch(1)
        self.body = QStackedWidget()
        self.body.addWidget(empty)
        self.body.addWidget(self.split)
        lay.addWidget(self.body, 1)

        # ── شريط الأوامر ──
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.b_extract = self._act_button("استخراج", "upload", t["info"], "استخراج المداخل إلى مجلد")
        m = QMenu(self.b_extract)
        self.a_extract_sel = m.addAction("المحدد…\u200f", lambda: self._extract(selected_only=True))
        self.a_extract_all = m.addAction("كل المعروض…\u200f", lambda: self._extract(selected_only=False))
        m.setToolTipsVisible(True)
        self.b_extract.setMenu(m)
        self.b_extract.setPopupMode(QToolButton.InstantPopup)

        self.b_replace = self._act_button(
            "استبدال بملف…\u200f", "swap", t["warning"],
            "حدّد مدخلاً واحداً ← اختر الملف البديل ليحلّ محله عند الحفظ")
        self.b_replace.clicked.connect(self._replace_selected)

        self.b_preview = self._act_button("معاينة", "eye", t["accent"], "معاينة نصية/صورية للمدخل المحدد")
        self.b_preview.clicked.connect(self._preview_selected)

        self.b_save = QPushButton("احفظ نسخة معدّلة…\u200f")
        self.b_save.setProperty("variant", "primary")
        self.b_save.setIcon(pro_icons.icon("save", t["on_accent"], 15))
        self.b_save.setMinimumHeight(34)
        self.b_save.setEnabled(False)
        self.b_save.clicked.connect(self._save_modified)

        for w in (self.b_extract, self.b_replace, self.b_preview):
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
        for key, label in (("ext", "النوع"), ("size", "الحجم"), ("flags", "الخصائص"), ("path", "المسار")):
            k = QLabel(label)
            k.setObjectName("UKey")
            val = QLabel("—")
            val.setObjectName("UVal")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if key == "path":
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
        self.p_hint = QLabel("حدّد مدخلاً لعرض تفاصيله ومعاينته.")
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
        self.p_stack.addWidget(self.p_hint)
        self.p_stack.addWidget(self.p_img)
        self.p_stack.addWidget(self.p_text)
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
        for ext, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower())):
            self.cmb_type.addItem(f"{ext}  ({n:,})", ext)
        self.cmb_type.blockSignals(False)
        while self.chips_row.count():
            it = self.chips_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._chips = {}
        order = [("", "الكل", len(self._rows))] + [(q, q, counts[q]) for q in QUICK_EXTS if counts.get(q)]
        # أكمل بأكثر الأنواع شيوعاً إن لم تكن في السريعة
        if len(order) < 6:
            extra = [kv for kv in sorted(counts.items(), key=lambda kv: -kv[1]) if kv[0] not in [x[0] for x in order]]
            for ext, n in extra[:6 - len(order)]:
                order.append((ext, ext, n))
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
        self._type_filter = typ or ""
        self._sync_type_widgets()
        self._apply_filter(self.filter_edit.text())

    def _on_type_combo(self, _i):
        self.set_type_filter(self.cmb_type.currentData() or "")

    # ── التحديد واللوحة ─────────────────────────────────────────
    def _sync_actions(self):
        has = bool(self._pak)
        rows = self._selected_rows() if has else []
        one = len(rows) == 1
        self.b_extract.setEnabled(has)
        self.a_extract_sel.setEnabled(bool(rows))
        self.a_extract_all.setEnabled(has and bool(self._visible))
        self.b_replace.setEnabled(one)
        self.b_preview.setEnabled(one)
        self.b_save.setEnabled(bool(has and self._dirty))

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
            self._preview_name = None
            self.p_name.setText("لم يُحدَّد مدخل")
            self.p_type.setText("")
            self._show_fields(())
            self.p_hint.setText("حدّد مدخلاً لعرض تفاصيله ومعاينته.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(False)
            return
        if len(rows) > 1:
            self._preview_name = None
            total = sum(r.size for r in rows)
            self.p_name.setText(f"{len(rows):,} مدخلاً محدداً")
            self.p_type.setText("")
            self._show_fields(("size", "flags"))
            self.p_fields["size"][1].setText(format_size(total))
            self.p_fields["flags"][1].setText("، ".join(f"{k} ×{n}" for k, n in summarize(rows).most_common(5)))
            self.p_hint.setText("المعاينة لمدخل واحد. «استخراج» يعمل على كل المحدد.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(False)
            return
        r = rows[0]
        col = t.get(TYPE_COLOR.get(r.ext, ""), t["text2"])
        dirty = r.name in self._dirty
        short = os.path.basename(r.name) or r.name
        self.p_name.setText(short)
        badge = (f"<span style='color:{col}; font-weight:700;'>● {r.ext}</span>"
                 + (f"&nbsp;&nbsp;<span style='color:{t['warning']};'>● معدّل — لم يُحفظ</span>" if dirty else "")
                 + (f"&nbsp;&nbsp;⭐" if r.translation else ""))
        self.p_type.setText(badge)
        self._show_fields(("ext", "size", "flags", "path"))
        self.p_fields["ext"][1].setText("\u2066" + r.ext + "\u2069")
        self.p_fields["size"][1].setText(_fmt_size(r.size) if r.size < 1024 else f"{format_size(r.size)}  ({r.size:,} بايت)")
        flags = []
        if r.compressed:
            flags.append("مضغوط")
        else:
            flags.append("غير مضغوط")
        if r.encrypted:
            flags.append("مشفر")
        if r.translation:
            flags.append("⭐ مرشح ترجمة")
        if dirty:
            flags.append("معدّل")
        self.p_fields["flags"][1].setText(" · ".join(flags))
        self.p_fields["path"][1].setText(r.name)
        self._preview_name = r.name
        self._show_preview(force=False)

    def _show_preview(self, force: bool):
        name = self._preview_name
        row = next((r for r in self._rows if r.name == name), None)
        self.b_big_preview.setVisible(False)
        if row is None or not self._pak:
            return
        # استبدال في الجلسة: لا يمكن فكّه كصورة/نص أصلي
        if row.name in self._dirty:
            self.p_hint.setText("مدخل عُدّل في هذه الجلسة — معاينة المحتوى الجديد بعد الحفظ وإعادة الفتح.")
            self.p_stack.setCurrentIndex(0)
            return
        # كائن كبير: لا تبنِ المعاينة تلقائياً
        if row.size > PREVIEW_AUTO_BYTES and not force:
            self.p_hint.setText(f"ملف كبير ({format_size(row.size)}) — المعاينة عند الطلب.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(True)
            return
        try:
            with open(self._path, "rb") as fh:
                data = self._pak.read_entry(fh, self._pak.entries[row.name])
        except Exception as exc:
            self.p_hint.setText(f"تعذّرت القراءة: {exc}")
            self.p_stack.setCurrentIndex(0)
            return
        # جرب نص أولاً
        sample = extract_text_sample(data)
        if sample is not None:
            text, enc = sample
            more = len(text) > PREVIEW_TEXT_CHARS
            self.p_text.setPlainText(text[:PREVIEW_TEXT_CHARS] + ("\n…" if more else ""))
            self.p_stack.setCurrentIndex(2)
            return
        # جرب صورة إن كان الامتداد صورياً
        if row.ext.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp", ".psd"):
            img = QImage.fromData(data)
            if not img.isNull():
                self.p_stack.setCurrentIndex(1)
                w = max(120, self.p_stack.width() - 12)
                h = max(110, self.p_stack.height() - 12)
                self.p_img.setPixmap(QPixmap.fromImage(img).scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                return
        self.p_hint.setText("محتوى ثنائي مهيكل — لا يظهر كنص مقروء.\nاستخرجه وافحصه بأدواته المخصصة.")
        self.p_stack.setCurrentIndex(0)

    def _on_double_click(self, *_a):
        rows = self._selected_rows()
        if len(rows) == 1:
            self._preview_selected()

    def _context_menu(self, pos):
        rows = self._selected_rows()
        if not rows:
            return
        m = QMenu(self)
        one = len(rows) == 1
        m.addAction("استخراج المحدد…\u200f", lambda: self._extract(selected_only=True))
        m.addSeparator()
        a = m.addAction("استبدال بملف…\u200f", self._replace_selected)
        a.setEnabled(one)
        a = m.addAction("معاينة\u200f", self._preview_selected)
        a.setEnabled(one)
        m.addSeparator()
        a = m.addAction("نسخ المسار", lambda: self._copy(rows[0].name))
        a.setEnabled(one)
        a = m.addAction("نسخ الاسم", lambda: self._copy(os.path.basename(rows[0].name)))
        a.setEnabled(one)
        m.addAction(f"اعرض هذا النوع فقط ({rows[0].ext})", lambda: self.set_type_filter(rows[0].ext))
        src = self.sender() if self.sender() in (self.table, self._tree) else self.table
        m.exec(src.viewport().mapToGlobal(pos))

    def _copy(self, text):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text or "")
        self.status.setText("نُسخ.")

    def _choose_pak(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "افتح حزمة Unreal", self._dir or "",
            _FILTER_PAK)
        if path and self._confirm_discard():
            self._load(path)

    def _open_with_key(self, path, key):
        return self._factory(path, key=key, oodle=self._oodle)

    def _load(self, path: str):
        self.setCursor(Qt.WaitCursor)
        try:
            try:
                key = self.key_edit.text().strip() or self._key
                pak = self._open_with_key(path, key)
            except PakEncryptedError as exc:
                text, ok = QInputDialog.getText(
                    self, "🔒 مفتاح AES",
                    f"{exc}\nأدخل مفتاح AES-256 (hex أو base64):", QLineEdit.Normal, "")
                if not ok:
                    self.setCursor(Qt.ArrowCursor)
                    return
                pak = self._open_with_key(path, text.strip())
                self.key_edit.setText(text.strip())
                if callable(self._remember):
                    try:
                        self._remember(text.strip())
                    except Exception:
                        _swallowed()
            except PakError as exc:
                if is_iostore_pak(path):
                    msg = ("هذه حاوية UE5 بصيغة IoStore (.utoc/.ucas) — غير مدعومة في «مستكشف Pak».\n"
                           "افتح ملف .pak المرافق لهذا الاسم، أو استخدم repak لفك الحاوية ثم افحص الملفات.")
                else:
                    msg = f"تعذّر فتح الحزمة: {exc}"
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.warning(self, "مستكشف Pak", msg)
                return
            except Exception as exc:
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.critical(self, "مستكشف Pak", f"خطأ غير متوقع: {exc}")
                return
            self._pak = pak
            self._path = path
            self._dir = os.path.dirname(path)
            self.path_edit.setText(path)
            self._rows = list_entries(pak)
            self._replacements.clear()
            self._dirty.clear()
            self._rebuild_type_filters()
            self.body.setCurrentIndex(1)
            self._apply_filter(self.filter_edit.text())
            self._update_stats()
            self._fill_panel([])
            self._sync_actions()
            self.b_save.setEnabled(False)
        finally:
            self.setCursor(Qt.ArrowCursor)

    def _update_stats(self):
        if not self._pak:
            return
        counts = summarize(self._rows)
        total = sum(r.size for r in self._rows)
        top = "، ".join(f"\u2066{ext} ×{n}\u2069" for ext, n in counts.most_common(6))
        nd = len(self._dirty)
        suffix = f" · {nd:,} تعديلات غير محفوظة" if nd else ""
        hints = sum(1 for r in self._rows if r.translation)
        ver = getattr(self._pak, "version", "?")
        self.stats.setText(
            f"الإصدار: {ver} · {len(self._rows):,} مدخلاً ({hints} ⭐) · الإجمالي \u2066{format_size(total)}\u2069 · {top}{suffix}")

    def _apply_filter(self, query: str = ""):
        q = (query or "").strip().lower()
        typ = self._type_filter
        hints_only = self.chk_hints.isChecked()
        keep = {r.name for r in self._selected_rows()} if self._pak else set()
        self._visible = [
            r for r in self._rows
            if (not typ or r.ext == typ)
            and (not hints_only or r.translation)
            and (not q or q in r.name.lower() or q in r.ext.lower())
        ]
        t = pro_theme.tok(self._mode)
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setRowCount(len(self._visible))
        for i, r in enumerate(self._visible):
            shown = r.name
            it = QTableWidgetItem("\u2066" + shown + "\u2069")
            it.setToolTip(shown)
            it.setData(_VNameRole, r.name)
            self.table.setItem(i, 0, it)
            ty = QTableWidgetItem("\u2066" + r.ext + "\u2069")
            ty.setForeground(QColor(t.get(TYPE_COLOR.get(r.ext, ""), t["text2"])))
            self.table.setItem(i, 1, ty)
            self.table.setItem(i, 2, _NumItem("\u2066" + _fmt_size(r.size) + "\u2069", r.size))
            star = QTableWidgetItem("⭐" if r.translation else "")
            star.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 3, star)
            is_dirty = r.name in self._dirty
            stt = _NumItem("● معدّل" if is_dirty else "", 1 if is_dirty else 0)
            if is_dirty:
                stt.setForeground(QColor(t["warning"]))
                stt.setToolTip("عُدّل في هذه الجلسة — لم يُحفظ بعد")
            self.table.setItem(i, 4, stt)
            if r.name in keep:
                for c in range(5):
                    self.table.item(i, c).setSelected(True)
        self.table.setSortingEnabled(True)
        self.table.blockSignals(False)
        shown_n, total_n = len(self._visible), len(self._rows)
        self.count_lbl.setText(f"{shown_n:,} من {total_n:,}" if shown_n != total_n else f"{total_n:,} مدخلاً")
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
        entries = [(r.name, "\u2066" + r.ext + "\u2069", r.size, r) for r in self._visible]
        self._tree = build_tree(entries, mode=self._mode, parent=self)
        self._tree.itemDoubleClicked.connect(self._preview_selected)
        self._tree.itemSelectionChanged.connect(self._on_selection)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._context_menu)
        if old is not None:
            self.view_stack.removeWidget(old)
            old.deleteLater()
        self.view_stack.addWidget(self._tree)
        if self.chk_tree.isChecked():
            self.view_stack.setCurrentWidget(self._tree)

    def _selected_rows(self):
        if getattr(self, "view_stack", None) is not None and self.view_stack.currentIndex() == 1 and self._tree is not None:
            rows, seen = [], set()
            for r in selected_entries(self._tree):
                if r.name not in seen:
                    seen.add(r.name)
                    rows.append(r)
            return rows
        names, seen = [], set()
        for it in self.table.selectedItems():
            if it.column() == 0:
                n = it.data(_VNameRole) or it.text()
                if n not in seen:
                    seen.add(n)
                    names.append(n)
        return [r for r in self._rows if r.name in names]

    def _selected_names(self):
        return [r.name for r in self._selected_rows()]

    def _extract(self, selected_only: bool):
        if not self._pak:
            self.status.setText("افتح حزمة أولاً.")
            return
        if selected_only:
            names = self._selected_names()
        else:
            names = [r.name for r in self._visible]
        if not names:
            self.status.setText("حدّد مدخلاً واحداً على الأقل.")
            return
        dest = QFileDialog.getExistingDirectory(self, "اختر مجلد الاستخراج", self._dir or "")
        if not dest:
            return
        self._extract_to(names, dest)

    def _extract_to(self, names, dest: str):
        self.setCursor(Qt.WaitCursor)
        try:
            with open(self._path, "rb") as fh:
                # إن كان المدخل مستبدلاً في الجلسة، استخرج النسخة المعدّلة من الذاكرة
                # وإلا اقرأ من الحزمة الأصلية
                # لكن extract_entries تقرأ من الحزمة فقط؛ لذا نكتب المستبدلة يدوياً
                saved, skipped = [], []
                # افصل المستبدلة
                orig_names = [n for n in names if n not in self._replacements]
                if orig_names:
                    s, sk = extract_entries(self._pak, fh, orig_names, dest)
                    saved += s
                    skipped += sk
                # اكتب المستبدلة
                import os as _os
                from utils.pak_explorer import sanitize_entry_path as _san
                root = _os.path.abspath(dest)
                for n in names:
                    if n not in self._replacements:
                        continue
                    rel = _san(n)
                    if rel is None:
                        skipped.append((n, "مسار غير آمن"))
                        continue
                    out_path = _os.path.join(root, *rel.split("/"))
                    _os.makedirs(_os.path.dirname(out_path), exist_ok=True)
                    with open(out_path, "wb") as out:
                        out.write(self._replacements[n])
                    saved.append(out_path)
        except Exception as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Pak", f"تعذّر الاستخراج: {exc}")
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
        box.addButton("إغلاق", QMessageBox.RejectRole)
        b_open = box.addButton("فتح المجلد", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(dest))
        self.status.setText(f"استُخرج {len(saved)} / أُغفل {len(skipped)}")

    def _replace_selected(self):
        rows = self._selected_rows()
        if len(rows) != 1:
            self.status.setText("حدّد مدخلاً واحداً فقط للاستبدال.")
            return
        row = rows[0]
        flt = "كل الملفات (*.*)"
        # اقترح فلتراً حسب النوع
        if row.ext.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp"):
            flt = "صور (*.png *.jpg *.jpeg *.bmp *.tga *.webp);;كل الملفات (*.*)"
        elif row.ext.lower() in (".locres", ".uasset", ".uexp"):
            flt = "ملفات UE (*.locres *.uasset *.uexp *.ubulk);;كل الملفات (*.*)"
        src, _ = QFileDialog.getOpenFileName(
            self, "اختر الملف البديل", self._dir or "", flt)
        if src:
            self._replace_with_file(row, src)

    def _replace_with_file(self, row, src: str) -> bool:
        try:
            with open(src, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.critical(self, "مستكشف Pak", f"تعذّر قراءة الملف: {exc}")
            return False
        if not data:
            QMessageBox.warning(self, "مستكشف Pak", "الملف البديل فارغ.")
            return False
        # تخزين الاستبدال
        self._replacements[row.name] = data
        self._dirty.add(row.name)
        # حدّث الصف في الذاكرة ليظهر الحجم الجديد
        # نعيد بناء الصفوف مع الحجم الجديد للمعاينة؟
        # نحدّث self._rows في المكان
        for idx, r in enumerate(self._rows):
            if r.name == row.name:
                self._rows[idx] = type(r)(name=r.name, ext=r.ext, size=len(data),
                                          compressed=False, encrypted=False,
                                          translation=r.translation)
                break
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        self.status.setText(f"أُبدل «{os.path.basename(row.name)}» — «احفظ نسخة معدّلة» للحفظ.")
        return True

    def _save_modified(self):
        if not self._pak or not self._dirty:
            self.status.setText("لا توجد تعديلات لحفظها.")
            return
        suggested = suggest_modified_path(self._path)
        dest, _ = QFileDialog.getSaveFileName(
            self, "احفظ نسخة معدّلة", suggested, _FILTER_PAK)
        if not dest:
            return
        if os.path.abspath(dest) == os.path.abspath(self._path):
            QMessageBox.warning(self, "مستكشف Pak", "لا يمكن الكتابة فوق الحزمة الأصلية مباشرة — اختر اسماً آخر.")
            return
        self.setCursor(Qt.WaitCursor)
        try:
            self._pak.rebuild(dest, self._replacements)
        except PakEncryptedError as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.warning(self, "مستكشف Pak", f"فشل الحفظ (تشفير): {exc}")
            return
        except Exception as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف Pak", f"تعذّر الحفظ: {exc}")
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        # ملفات IoStore المرافقة
        note = write_iostore_side_files(self._path, dest)
        self._replacements.clear()
        self._dirty.clear()
        self.b_save.setEnabled(False)
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        size = os.path.getsize(dest) if os.path.isfile(dest) else 0
        self.status.setText(f"حُفظت نسخة معدّلة ✓ ({format_size(size)})")
        msg = f"حُفظت النسخة المعدّلة في:\n{dest}\n\nضعها بجانب الحزمة الأصلية في مجلد اللعبة — لاحقة ‎_P‎ تجعل المحرك يقدّمها."
        if note:
            msg += f"\n\n{note}"
        QMessageBox.information(self, "مستكشف Pak", msg)

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        n = len(self._dirty)
        ans = QMessageBox.question(
            self, "تعديلات غير محفوظة",
            f"عدّلتَ {n} مدخلاً ولم تحفظ نسخة معدّلة بعد.\nتجاهل التعديلات؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return ans == QMessageBox.Yes

    def reject(self):
        if self._confirm_discard():
            super().reject()

    def _preview_selected(self, *_args):
        rows = self._selected_rows()
        if not rows or not self._pak:
            return
        row = rows[0]
        # إن كان مستبدلاً، اعرض المستبدل
        if row.name in self._replacements:
            data = self._replacements[row.name]
            sample = extract_text_sample(data)
            if sample is None:
                QMessageBox.information(self, "معاينة", "المحتوى المستبدل ثنائي — لا يظهر كنص.")
                return
            text, enc = sample
            dlg = QDialog(self)
            dlg.setWindowTitle(f"معاينة — {os.path.basename(row.name)} ({enc}) [معدّل]")
            dlg.setLayoutDirection(Qt.RightToLeft)
            dlg.resize(760, 520)
            v = QVBoxLayout(dlg)
            t = pro_theme.tok(self._mode)
            hdr = QLabel(f"{row.name}\n({enc} — معاينة النسخة المعدّلة)")
            hdr.setStyleSheet(f"color:{t['text2']}; font-size:9pt;")
            hdr.setWordWrap(True)
            v.addWidget(hdr)
            edit = QPlainTextEdit()
            edit.setReadOnly(True)
            edit.setFont(QFont("Consolas", 9))
            edit.setPlainText(text[:PREVIEW_TEXT_CHARS])
            v.addWidget(edit, 1)
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.rejected.connect(dlg.reject)
            v.addWidget(bb)
            try:
                dlg.exec()
            finally:
                _dispose_dialog(dlg)
            return
        # غير مستبدل: اقرأ من الحزمة
        try:
            with open(self._path, "rb") as fh:
                data = self._pak.read_entry(fh, self._pak.entries[row.name])
        except Exception as exc:
            QMessageBox.warning(self, "مستكشف Pak", f"تعذّرت القراءة: {exc}")
            return
        sample = extract_text_sample(data)
        if sample is None:
            # جرب صورة
            if row.ext.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp"):
                img = QImage.fromData(data)
                if not img.isNull():
                    dlg = QDialog(self)
                    dlg.setWindowTitle(f"معاينة — {os.path.basename(row.name)}")
                    dlg.setLayoutDirection(Qt.RightToLeft)
                    dlg.resize(700, 500)
                    v = QVBoxLayout(dlg)
                    lab = QLabel()
                    lab.setAlignment(Qt.AlignCenter)
                    lab.setPixmap(QPixmap.fromImage(img).scaled(680, 440, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    v.addWidget(lab, 1)
                    bb = QDialogButtonBox(QDialogButtonBox.Close)
                    bb.rejected.connect(dlg.reject)
                    v.addWidget(bb)
                    try:
                        dlg.exec()
                    finally:
                        _dispose_dialog(dlg)
                    return
            QMessageBox.information(
                self, "معاينة",
                "المحتوى ثنائي مهيكل — لا يظهر كنص مقروء.\n"
                "للأصول المطبوخة (DataTable) افتح الحزمة من النافذة الرئيسية بدل هذه النافذة.")
            return
        text, enc = sample
        dlg = QDialog(self)
        dlg.setWindowTitle(f"معاينة — {os.path.basename(row.name)} ({enc})")
        dlg.setLayoutDirection(Qt.RightToLeft)
        dlg.resize(760, 520)
        v = QVBoxLayout(dlg)
        t = pro_theme.tok(self._mode)
        hdr = QLabel(f"{row.name}\n({enc} — أول {min(len(data), 256 * 1024) // 1024} KB — معاينة تقريبية)")
        hdr.setStyleSheet(f"color:{t['text2']}; font-size:9pt;")
        hdr.setWordWrap(True)
        v.addWidget(hdr)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        f = QFont("Consolas", 9)
        edit.setFont(f)
        edit.setPlainText(text[:PREVIEW_TEXT_CHARS])
        v.addWidget(edit, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

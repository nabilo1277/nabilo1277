#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة «مستكشف الأرشيفات» — عرض واستخراج واستبدال محتوى أرشيفات:
  • Ren'Py  .rpa (RPA-3.0/2.0)
  • RPG Maker .rgss3a/.rgssad/.rgss2a (RGSSAD v1/v3)
  • Kirikiri .xp3
  • Wolf RPG .wolf/.dxa (DXArchive — NO_KEY كامل، المشفر بمفاتيح شائعة)

ماذا تفعل: تقرأ فهرس الأرشيف أياً كان نوعه، تعرض المداخل مع النوع والحجم، تسمح بتصفية
واستخراج أي مدخل أو المعروض، معاينة نصية/صورية، استبدال أي مدخل بملف خارجي،
وحفظ «نسخة معدّلة ‎_P‎» دون لمس الأصل (كشف النوع تلقائي).

المبدأ: لا نكتب فوق الأصل أبداً — الحفظ = أرشيف جديد + تعديلات فقط.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QCheckBox, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QStackedWidget, QWidget,
)

from ui import pro_theme, pro_icons
from ui.explorer_tree import build_tree, selected_entries
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.archive_explorer import (
    ARCHIVE_FILTER, ARCHIVE_LABEL, ARCHIVE_RPA, ARCHIVE_RGSS, ARCHIVE_WOLF, ARCHIVE_XP3,
    ArchiveError, ArchiveEntryRow,
    detect_archive_type, extract_entries, format_size, list_entries,
    open_archive, read_entry, replace_entry, save_archive, suggest_modified_path, summarize,
)
from utils.pak_explorer import extract_text_sample

_VNameRole = Qt.UserRole

QUICK_EXTS = (".rpy", ".rpyc", ".ks", ".tjs", ".rvdata2", ".json", ".txt", ".csv", ".dat", ".mps", ".png", ".jpg", ".ogg", ".mp3")
TYPE_COLOR = {
    ".rpy": "success", ".rpyc": "success", ".ks": "success", ".tjs": "success",
    ".rvdata2": "accent", ".json": "teal", ".txt": "teal", ".csv": "teal",
    ".ini": "warning", ".cfg": "warning",
    ".png": "info", ".jpg": "info", ".jpeg": "info", ".webp": "info", ".tga": "info",
    ".ogg": "pink", ".wav": "pink", ".mp3": "pink", ".mp4": "pink",
}
PREVIEW_TEXT_CHARS = 6000
PREVIEW_AUTO_BYTES = 256 * 1024

ARCHIVE_COLOR_MAP = {ARCHIVE_RPA: "success", ARCHIVE_RGSS: "warning", ARCHIVE_XP3: "info", ARCHIVE_WOLF: "violet"}
ARCHIVE_ICON_MAP = {ARCHIVE_RPA: "file-text", ARCHIVE_RGSS: "layers", ARCHIVE_XP3: "image", ARCHIVE_WOLF: "layers"}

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

class ArchiveExplorerDialog(QDialog):
    def __init__(self, parent=None, *, archive_path: str = "", start_dir: str = ""):
        super().__init__(parent)
        self._mode = getattr(parent, "_ui_mode", "dark") if parent else "dark"
        t = pro_theme.tok(self._mode)
        self._session = None
        self._path = ""
        self._rows: list[ArchiveEntryRow] = []
        self._visible: list[ArchiveEntryRow] = []
        self._dir = start_dir
        self._type_filter = ""
        self._preview_name = None
        self.setWindowTitle("مستكشف الأرشيفات — Ren'Py · RPG Maker · Kirikiri · Wolf RPG — عرض · استخراج · استبدال")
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
            QLabel#UBadge {{ font-size: 8.5pt; font-weight: 700; padding: 2px 8px; border-radius: 8px; }}
            QLabel#UPath {{ color: {t["text3"]}; font-size: 9pt; background: transparent; }}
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
        self._build_ui(t, archive_path)
        if archive_path:
            self._load(archive_path)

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

    def _build_ui(self, t, archive_path):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        head = QFrame()
        head.setObjectName("UCard")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(12)
        self.badge_icon = QLabel()
        self.badge_icon.setFixedSize(38, 38)
        self.badge_icon.setAlignment(Qt.AlignCenter)
        self.badge_icon.setPixmap(pro_icons.pixmap("archive", t["accent"], 20))
        self.badge_icon.setStyleSheet(f"background:{t['accent_soft']}; border-radius:10px;")
        hl.addWidget(self.badge_icon)
        tv = QVBoxLayout()
        tv.setSpacing(1)
        htitle = QHBoxLayout()
        htitle.setSpacing(8)
        title = QLabel("مستكشف الأرشيفات")
        title.setObjectName("UTitle")
        htitle.addWidget(title)
        self.type_badge = QLabel("")
        self.type_badge.setObjectName("UBadge")
        self.type_badge.setVisible(False)
        htitle.addWidget(self.type_badge)
        htitle.addStretch(1)
        tv.addLayout(htitle)
        self.path_edit = QLineEdit(archive_path)
        self.path_edit.setReadOnly(True)
        self.path_edit.setFrame(False)
        self.path_edit.setLayoutDirection(Qt.LeftToRight)
        self.path_edit.setAlignment(Qt.AlignRight | Qt.AlignAbsolute)
        self.path_edit.setPlaceholderText("لم يُفتح أرشيف بعد")
        self.path_edit.setStyleSheet(f"background:transparent; border:none; color:{t['text3']}; font-size:9pt; padding:0;")
        tv.addWidget(self.path_edit)
        hl.addLayout(tv, 1)
        self.b_help = QPushButton("تعليمات")
        self.b_help.setProperty("variant", "ghost")
        self.b_help.setCheckable(True)
        self.b_help.setIcon(pro_icons.icon("info", t["text2"], 15))
        hl.addWidget(self.b_help)
        b_open = QPushButton(" فتح أرشيف…\u200f")
        b_open.setProperty("variant", "primary")
        b_open.setIcon(pro_icons.icon("folder-open", t["on_accent"], 15))
        b_open.setMinimumHeight(34)
        b_open.clicked.connect(self._choose_archive)
        hl.addWidget(b_open)
        lay.addWidget(head)

        self.note = QLabel(
            "• يكشف النوع تلقائياً: <b>Ren'Py .rpa</b> (RPA-3.0/2.0) · <b>RPG Maker .rgss3a</b> (RGSSAD v3/v1) · <b>Kirikiri .xp3</b> · <b>Wolf RPG .wolf</b><br>"
            "• حدّد مدخلاً ← «معاينة» للنص أو الصورة، أو «استبدال بملف…» لتبديل محتواه.<br>"
            "• «استخراج» يكتب المحدد أو كل المعروض إلى مجلد تختاره (آمن من Zip-Slip).<br>"
            "• «احفظ نسخة معدّلة…» يكتب ملفاً جديداً ‎*_P.*‎ — الأصل لا يُمسّ أبداً.<br>"
            "• النقر بالزر الأيمن على أي صف يعرض الأوامر نفسها. «عرض كشجرة» يبدّل إلى شجرة مجلدات.")
        self.note.setTextFormat(Qt.RichText)
        self.note.setWordWrap(True)
        self.note.setVisible(False)
        self.note.setStyleSheet(
            f"color:{t['text2']}; font-size:9pt; background:{t['bg2']};"
            f"border:1px solid {t['border']}; border-radius:8px; padding:8px 10px;")
        self.b_help.toggled.connect(self.note.setVisible)
        lay.addWidget(self.note)

        # شريط التصفية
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
        self.cmb_type.addItem("كل الأنواع", "")
        self.cmb_type.currentIndexChanged.connect(self._on_type_combo)
        self.chk_hints = QCheckBox("مرشحو الترجمة فقط ⭐")
        self.chk_hints.toggled.connect(lambda _on: self._apply_filter(self.filter_edit.text()))
        self.chk_tree = QCheckBox("عرض كشجرة")
        self.chk_tree.toggled.connect(self._on_tree_toggled)
        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet(f"color:{t['text2']};")
        frow.addWidget(self.filter_edit, 1)
        frow.addWidget(self.cmb_type)
        frow.addWidget(self.chk_hints)
        frow.addWidget(self.chk_tree)
        frow.addWidget(self.count_lbl)
        lay.addLayout(frow)

        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(6)
        self._chips = {}
        self.chips_row.addStretch(1)
        lay.addLayout(self.chips_row)

        # الجسم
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
        ic.setPixmap(pro_icons.pixmap("archive", t["text3"], 44))
        ev.addWidget(ic)
        el = QLabel("افتح أرشيفاً لعرض محتواه\n\u202a.rpa · .rgss3a · .xp3 · .wolf\u202c")
        el.setObjectName("UEmpty")
        el.setAlignment(Qt.AlignCenter)
        ev.addWidget(el)
        b_open2 = QPushButton(" فتح أرشيف…\u200f")
        b_open2.setProperty("variant", "primary")
        b_open2.setMinimumHeight(34)
        b_open2.setFixedWidth(160)
        b_open2.clicked.connect(self._choose_archive)
        ev.addWidget(b_open2, 0, Qt.AlignCenter)
        ev.addStretch(1)
        self.body = QStackedWidget()
        self.body.addWidget(empty)
        self.body.addWidget(self.split)
        lay.addWidget(self.body, 1)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.b_extract = self._act_button("استخراج", "upload", t["info"])
        m = QMenu(self.b_extract)
        self.a_extract_sel = m.addAction("المحدد…\u200f", lambda: self._extract(selected_only=True))
        self.a_extract_all = m.addAction("كل المعروض…\u200f", lambda: self._extract(selected_only=False))
        self.b_extract.setMenu(m)
        self.b_extract.setPopupMode(QToolButton.InstantPopup)
        self.b_replace = self._act_button("استبدال بملف…\u200f", "swap", t["warning"])
        self.b_replace.clicked.connect(self._replace_selected)
        self.b_preview = self._act_button("معاينة", "eye", t["accent"])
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

        self.stats = QLabel("لم يُفتح أرشيف بعد.")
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

    def _sync_actions(self):
        has = bool(self._session)
        rows = self._selected_rows() if has else []
        one = len(rows) == 1
        self.b_extract.setEnabled(has)
        self.a_extract_sel.setEnabled(bool(rows))
        self.a_extract_all.setEnabled(has and bool(self._visible))
        self.b_replace.setEnabled(one)
        self.b_preview.setEnabled(one)
        self.b_save.setEnabled(bool(has and self._session and self._session.is_dirty))

    def _on_selection(self):
        self._sync_actions()
        self._fill_panel(self._selected_rows())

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
        dirty = self._session and r.name in self._session.dirty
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
        flags.append("مضغوط" if r.compressed else "غير مضغوط")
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
        if row is None or not self._session:
            return
        if self._session and name in self._session.dirty:
            self.p_hint.setText("مدخل عُدّل في هذه الجلسة — معاينة المحتوى الجديد بعد الحفظ وإعادة الفتح.")
            self.p_stack.setCurrentIndex(0)
            return
        if row.size > PREVIEW_AUTO_BYTES and not force:
            self.p_hint.setText(f"ملف كبير ({format_size(row.size)}) — المعاينة عند الطلب.")
            self.p_stack.setCurrentIndex(0)
            self.b_big_preview.setVisible(True)
            return
        try:
            data = read_entry(self._session, row.name)
        except Exception as exc:
            self.p_hint.setText(f"تعذّرت القراءة: {exc}")
            self.p_stack.setCurrentIndex(0)
            return
        sample = extract_text_sample(data)
        if sample is not None:
            text, enc = sample
            more = len(text) > PREVIEW_TEXT_CHARS
            self.p_text.setPlainText(text[:PREVIEW_TEXT_CHARS] + ("\n…" if more else ""))
            self.p_stack.setCurrentIndex(2)
            return
        if row.ext.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp", ".psd"):
            img = QImage.fromData(data)
            if not img.isNull():
                self.p_stack.setCurrentIndex(1)
                w = max(120, self.p_stack.width() - 12)
                h = max(110, self.p_stack.height() - 12)
                self.p_img.setPixmap(QPixmap.fromImage(img).scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                return
        self.p_hint.setText("محتوى ثنائي — استخرجه وافحصه بأدواته المخصصة.")
        self.p_stack.setCurrentIndex(0)

    def _on_double_click(self, *_a):
        if len(self._selected_rows()) == 1:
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

    def _choose_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, "افتح أرشيفاً", self._dir or "", ARCHIVE_FILTER)
        if path and self._confirm_discard():
            self._load(path)

    def _load(self, path: str):
        self.setCursor(Qt.WaitCursor)
        try:
            try:
                sess = open_archive(path)
            except ArchiveError as exc:
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.warning(self, "مستكشف الأرشيفات", str(exc))
                return
            except Exception as exc:
                self.setCursor(Qt.ArrowCursor)
                QMessageBox.critical(self, "مستكشف الأرشيفات", f"خطأ غير متوقع: {exc}")
                return
            self._session = sess
            self._path = path
            self._dir = os.path.dirname(path)
            self.path_edit.setText(path)
            self._rows = list_entries(sess)
            self._update_badge()
            self._rebuild_type_filters()
            self.body.setCurrentIndex(1)
            self._apply_filter(self.filter_edit.text())
            self._update_stats()
            self._fill_panel([])
            self._sync_actions()
        finally:
            self.setCursor(Qt.ArrowCursor)

    def _update_badge(self):
        if not self._session:
            self.type_badge.setVisible(False)
            return
        t = pro_theme.tok(self._mode)
        at = self._session.archive_type
        label = ARCHIVE_LABEL.get(at, at)
        ver = self._session.version or ""
        txt = f"{label}  {ver}" if ver else label
        col = t.get(ARCHIVE_COLOR_MAP.get(at, "accent"), t["accent"])
        soft = t.get(ARCHIVE_COLOR_MAP.get(at, "accent") + "_soft", t["accent_soft"])
        line = t.get(ARCHIVE_COLOR_MAP.get(at, "accent") + "_line", t["accent_line"])
        self.type_badge.setText(txt)
        self.type_badge.setStyleSheet(f"background:{soft}; color:{col}; border:1px solid {line};")
        self.type_badge.setVisible(True)
        # icon
        icon_name = ARCHIVE_ICON_MAP.get(at, "archive")
        self.badge_icon.setPixmap(pro_icons.pixmap(icon_name, col, 20))
        self.badge_icon.setStyleSheet(f"background:{soft}; border-radius:10px;")

    def _update_stats(self):
        if not self._session:
            return
        counts = summarize(self._rows)
        total = sum(r.size for r in self._rows)
        top = "، ".join(f"\u2066{ext} ×{n}\u2069" for ext, n in counts.most_common(6))
        nd = len(self._session.dirty) if self._session else 0
        suffix = f" · {nd:,} تعديلات غير محفوظة" if nd else ""
        hints = sum(1 for r in self._rows if r.translation)
        ver = self._session.version or "?"
        at = ARCHIVE_LABEL.get(self._session.archive_type, self._session.archive_type)
        self.stats.setText(
            f"{at} · {ver} · {len(self._rows):,} مدخلاً ({hints} ⭐) · الإجمالي \u2066{format_size(total)}\u2069 · {top}{suffix}")

    def _apply_filter(self, query: str = ""):
        q = (query or "").strip().lower()
        typ = self._type_filter
        hints_only = self.chk_hints.isChecked()
        keep = {r.name for r in self._selected_rows()} if self._session else set()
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
            it = QTableWidgetItem("\u2066" + r.name + "\u2069")
            it.setToolTip(r.name)
            it.setData(_VNameRole, r.name)
            self.table.setItem(i, 0, it)
            ty = QTableWidgetItem("\u2066" + r.ext + "\u2069")
            ty.setForeground(QColor(t.get(TYPE_COLOR.get(r.ext, ""), t["text2"])))
            self.table.setItem(i, 1, ty)
            self.table.setItem(i, 2, _NumItem("\u2066" + _fmt_size(r.size) + "\u2069", r.size))
            star = QTableWidgetItem("⭐" if r.translation else "")
            star.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 3, star)
            is_dirty = self._session and r.name in self._session.dirty
            stt = _NumItem("● معدّل" if is_dirty else "", 1 if is_dirty else 0)
            if is_dirty:
                stt.setForeground(QColor(t["warning"]))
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
                n = it.data(_VNameRole) or it.text().replace("\u2066","").replace("\u2069","")
                # strip isolate already
                n = n.strip()
                if n not in seen:
                    seen.add(n)
                    names.append(n)
        # mapping by name exact
        mp = {r.name: r for r in self._rows}
        return [mp[n] for n in names if n in mp]

    def _selected_names(self):
        return [r.name for r in self._selected_rows()]

    def _extract(self, selected_only: bool):
        if not self._session:
            self.status.setText("افتح أرشيفاً أولاً.")
            return
        names = self._selected_names() if selected_only else [r.name for r in self._visible]
        if not names:
            self.status.setText("حدّد مدخلاً واحداً على الأقل.")
            return
        dest = QFileDialog.getExistingDirectory(self, "اختر مجلد الاستخراج", self._dir or "")
        if not dest:
            return
        self.setCursor(Qt.WaitCursor)
        try:
            saved, skipped = extract_entries(self._session, names, dest)
        except Exception as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف الأرشيفات", f"تعذّر الاستخراج: {exc}")
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        msg = f"استُخرج {len(saved)} ملفاً إلى:\n{dest}"
        if skipped:
            msg += "\n\nالمتخطّى:\n" + "\n".join(f"⚠ {n} — {w}" for n, w in skipped[:10])
            if len(skipped) > 10:
                msg += f"\n… و{len(skipped)-10} أخرى"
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
        if row.ext.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"):
            flt = "صور (*.png *.jpg *.jpeg *.webp *.bmp *.tga);;كل الملفات (*.*)"
        elif row.ext.lower() in (".rpy", ".ks", ".tjs", ".rvdata2", ".json"):
            flt = "نصوص (*.rpy *.ks *.tjs *.rvdata2 *.json *.txt);;كل الملفات (*.*)"
        src, _ = QFileDialog.getOpenFileName(self, "اختر الملف البديل", self._dir or "", flt)
        if src:
            self._replace_with_file(row, src)

    def _replace_with_file(self, row, src: str) -> bool:
        try:
            with open(src, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.critical(self, "مستكشف الأرشيفات", f"تعذّر قراءة الملف: {exc}")
            return False
        if not data:
            QMessageBox.warning(self, "مستكشف الأرشيفات", "الملف البديل فارغ.")
            return False
        try:
            replace_entry(self._session, row.name, data)
        except ArchiveError as exc:
            QMessageBox.warning(self, "مستكشف الأرشيفات", str(exc))
            return False
        for idx, r in enumerate(self._rows):
            if r.name == row.name:
                self._rows[idx] = ArchiveEntryRow(name=r.name, ext=r.ext, size=len(data),
                                                  compressed=False, encrypted=r.encrypted,
                                                  translation=r.translation, archive_type=r.archive_type)
                break
        self._update_stats()
        self._apply_filter(self.filter_edit.text())
        self.status.setText(f"أُبدل «{os.path.basename(row.name)}» — «احفظ نسخة معدّلة» للحفظ.")
        return True

    def _save_modified(self):
        if not self._session or not self._session.is_dirty:
            self.status.setText("لا توجد تعديلات لحفظها.")
            return
        suggested = suggest_modified_path(self._path)
        # filter per type
        at = self._session.archive_type
        flt = ARCHIVE_FILTER
        if at == ARCHIVE_RPA:
            flt = "Ren'Py (*.rpa);;كل الملفات (*.*)"
        elif at == ARCHIVE_RGSS:
            flt = "RPG Maker (*.rgss3a *.rgssad *.rgss2a);;كل الملفات (*.*)"
        elif at == ARCHIVE_XP3:
            flt = "Kirikiri (*.xp3);;كل الملفات (*.*)"
        elif at == ARCHIVE_WOLF:
            flt = "Wolf RPG (*.wolf *.dxa);;كل الملفات (*.*)"
        dest, _ = QFileDialog.getSaveFileName(self, "احفظ نسخة معدّلة", suggested, flt)
        if not dest:
            return
        if os.path.abspath(dest) == os.path.abspath(self._path):
            QMessageBox.warning(self, "مستكشف الأرشيفات", "لا يمكن الكتابة فوق الأصل — اختر اسماً آخر.")
            return
        self.setCursor(Qt.WaitCursor)
        try:
            save_archive(self._session, dest)
        except ArchiveError as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.warning(self, "مستكشف الأرشيفات", str(exc))
            return
        except Exception as exc:
            self.setCursor(Qt.ArrowCursor)
            QMessageBox.critical(self, "مستكشف الأرشيفات", f"تعذّر الحفظ: {exc}")
            return
        finally:
            self.setCursor(Qt.ArrowCursor)
        size = os.path.getsize(dest) if os.path.isfile(dest) else 0
        self.status.setText(f"حُفظت نسخة معدّلة ✓ ({format_size(size)})")
        msg = f"حُفظت النسخة المعدّلة في:\n{dest}\n\nضعها بجانب الأصل في مجلد اللعبة — لاحقة ‎_P‎ تجعلها تُقدَّم على الأصل."
        QMessageBox.information(self, "مستكشف الأرشيفات", msg)
        self._update_stats()
        self._apply_filter(self.filter_edit.text())

    def _confirm_discard(self) -> bool:
        if not self._session or not self._session.is_dirty:
            return True
        n = len(self._session.dirty)
        ans = QMessageBox.question(self, "تعديلات غير محفوظة",
                                   f"عدّلتَ {n} مدخلاً ولم تحفظ نسخة معدّلة بعد.\nتجاهل التعديلات؟",
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return ans == QMessageBox.Yes

    def reject(self):
        if self._confirm_discard():
            super().reject()

    def _preview_selected(self, *_a):
        rows = self._selected_rows()
        if not rows or not self._session:
            return
        row = rows[0]
        if self._session and row.name in self._session.dirty:
            data = self._session.dirty[row.name]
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
            hdr = QLabel(f"{row.name}\n({enc} — معاينة النسخة المعدّلة)")
            hdr.setWordWrap(True)
            v.addWidget(hdr)
            edit = QPlainTextEdit()
            edit.setReadOnly(True)
            edit.setFont(QFont("Consolas", 9))
            edit.setPlainText(text[:PREVIEW_TEXT_CHARS])
            v.addWidget(edit, 1)
            from PySide6.QtWidgets import QDialogButtonBox
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.rejected.connect(dlg.reject)
            v.addWidget(bb)
            try:
                dlg.exec()
            finally:
                _dispose_dialog(dlg)
            return
        try:
            data = read_entry(self._session, row.name)
        except Exception as exc:
            QMessageBox.warning(self, "مستكشف الأرشيفات", f"تعذّرت القراءة: {exc}")
            return
        sample = extract_text_sample(data)
        if sample is None:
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
                    from PySide6.QtWidgets import QDialogButtonBox
                    bb = QDialogButtonBox(QDialogButtonBox.Close)
                    bb.rejected.connect(dlg.reject)
                    v.addWidget(bb)
                    try:
                        dlg.exec()
                    finally:
                        _dispose_dialog(dlg)
                    return
            QMessageBox.information(self, "معاينة", "المحتوى ثنائي — استخرجه وافحصه بأدواته المخصصة.")
            return
        text, enc = sample
        dlg = QDialog(self)
        dlg.setWindowTitle(f"معاينة — {os.path.basename(row.name)} ({enc})")
        dlg.setLayoutDirection(Qt.RightToLeft)
        dlg.resize(760, 520)
        v = QVBoxLayout(dlg)
        hdr = QLabel(f"{row.name}\n({enc} — أول {min(len(data), 256*1024)//1024} KB)")
        hdr.setWordWrap(True)
        v.addWidget(hdr)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setFont(QFont("Consolas", 9))
        edit.setPlainText(text[:PREVIEW_TEXT_CHARS])
        v.addWidget(edit, 1)
        from PySide6.QtWidgets import QDialogButtonBox
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

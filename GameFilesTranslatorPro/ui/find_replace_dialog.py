#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بحث واستبدال — نافذة احترافية غير حاجبة (تبقى مفتوحة وأنت تعمل في الجدول).

ما يراه المستخدم:
  1) «ابحث عن» و«استبدل بـ» (مع سجلّ آخر عمليات البحث) — والنتائج تتحدّث أثناء الكتابة.
  2) خيارات سريعة: Aa مطابقة الحالة · كلمة كاملة · ‎.*‎ تعبير نمطي ·
     تجاهل التشكيل والهمزات · حماية الرموز.
  3) «ابحث في»: الترجمة / الأصل / المفتاح — و«النطاق»: كل الأسطر / المعروضة / المحددة.
  4) جدول النتائج: ☑ · رقم السطر · المفتاح · النص مع إبراز التطابق (وتحته «بعد» الاستبدال).
     نقرة = انتقال إلى السطر وتحديد الكلمة في المحرر.
  5) أزرار: السابق/التالي (F3 / Shift+F3) · استبدال (الحالي) · استبدال المحدد · استبدال الكل · تراجع.

المنطق في utils/find_replace.py (بلا Qt). كل استبدال يُسجَّل في التراجع (Ctrl+Z).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import html
from typing import List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor, QTextDocument, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QRadioButton, QSizePolicy, QStyle, QStyledItemDelegate, QTableView,
    QToolButton, QVBoxLayout,
)

from utils import find_replace as F

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

TITLE = "بحث واستبدال"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
MAX_ROWS = 5000            # حد العرض في الجدول (الاستبدال يشمل الكل)
HISTORY_MAX = 15
ROLE_HTML = Qt.UserRole + 10

SCOPE_ALL, SCOPE_VISIBLE, SCOPE_SELECTED = 0, 1, 2


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


def _fmt(n: int) -> str:
    return "{:,}".format(int(n))


# ══════════════════════════════════════════════════════════════════
#  نموذج النتائج
# ══════════════════════════════════════════════════════════════════

class HitsModel(QAbstractTableModel):
    HEAD = ("", "#", "المفتاح", "النص")

    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg
        self.hits: List[F.Hit] = []
        self.checked: List[bool] = []
        self.preview = False
        self._html_cache = {}

    def set_hits(self, hits, preview):
        self.beginResetModel()
        self.hits = list(hits[:MAX_ROWS])
        self.checked = [True] * len(self.hits)
        self.preview = preview
        self._html_cache = {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.hits)

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEAD[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            return int(_LEFT)
        return None

    _F_ROW = Qt.ItemIsEnabled | Qt.ItemIsSelectable
    _F_CHK = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
    _R_HTML = int(ROLE_HTML)
    _LEFT_INT = int(_LEFT)

    def flags(self, index):
        return self._F_CHK if index.column() == 0 else self._F_ROW

    def data(self, index, role=Qt.DisplayRole):
        # الأدوار تُقارن كأعداد: مقارنة تعدادات Qt في بايثون كانت نصف زمن رسم الجدول
        if role.__class__ is not int:
            role = int(role)
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        if r >= len(self.hits):
            return None
        if role == 7:                                   # TextAlignmentRole
            return self._LEFT_INT
        if role == 0:                                   # DisplayRole
            if c == 1:
                return _fmt(self.hits[r].index + 1)
            if c == 2:
                h = self.hits[r]
                e = self.dlg.entries[h.index] if h.index < len(self.dlg.entries) else {}
                return str(e.get("key", "") or "")
            return None
        if role == 10:                                  # CheckStateRole
            if c == 0:
                return Qt.Checked if self.checked[r] else Qt.Unchecked
            return None
        if role == 9:                                   # ForegroundRole
            if c in (1, 2):
                tok = self.dlg._tok("text3")
                fc = self.__dict__.get("_fg")
                if fc is None or fc[0] != tok:
                    fc = self.__dict__["_fg"] = (tok, QColor(tok))
                return fc[1]
            return None
        if role == self._R_HTML:
            if c == 3:
                k = (r, self.preview)
                v = self._html_cache.get(k)
                if v is None:
                    v = self._html_cache[k] = self.dlg._hit_html(self.hits[r], self.preview)
                return v
            return None
        if role == 3 and c in (2, 3):                   # ToolTipRole
            h = self.hits[r]
            e = self.dlg.entries[h.index] if h.index < len(self.dlg.entries) else {}
            return "الأصل: {}\nالترجمة: {}".format(str(e.get("value", ""))[:300],
                                                  str(e.get("translated", ""))[:300])
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.column() == 0:
            st = getattr(value, "value", value)
            self.checked[index.row()] = (st == 2)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            self.dlg._update_buttons()
            return True
        return False

    def set_all(self, on: bool):
        if not self.hits:
            return
        self.checked = [on] * len(self.hits)
        self.dataChanged.emit(self.index(0, 0), self.index(len(self.hits) - 1, 0), [Qt.CheckStateRole])

    def checked_hits(self):
        return [h for h, c in zip(self.hits, self.checked) if c]


class HtmlDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        html_text = index.data(ROLE_HTML)
        if html_text is None:
            return super().paint(painter, option, index)
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, option, painter, option.widget)
        # بناء مستند HTML لكل خلية في كل رسم كان أثقل ما في هذا الجدول ⇒ يُبنى مرة ويُحفظ
        cache = self.__dict__.setdefault("_docs", {})
        ck = (html_text, option.font.key())
        hit = cache.get(ck)
        if hit is None:
            doc = QTextDocument(self)
            doc.setDocumentMargin(0)
            doc.setDefaultFont(option.font)
            opt = QTextOption()
            opt.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
            opt.setWrapMode(QTextOption.NoWrap)
            doc.setDefaultTextOption(opt)
            doc.setHtml(html_text)
            if len(cache) >= 400:
                for old, _h in cache.values():
                    old.deleteLater()
                cache.clear()
            hit = cache[ck] = (doc, doc.size().height())
        doc, h = hit
        painter.save()
        r = option.rect.adjusted(10, 0, -8, 0)
        painter.translate(r.left(), r.top() + max(0, (r.height() - h) / 2))
        painter.setClipRect(QRectF(0, 0, r.width(), r.height()))
        doc.drawContents(painter, QRectF(0, 0, r.width(), r.height()))
        painter.restore()


# ══════════════════════════════════════════════════════════════════
#  النافذة
# ══════════════════════════════════════════════════════════════════

class FindReplaceProDialog(QDialog):
    replaced = Signal(list)       # فهارس الأسطر المتغيّرة

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.config = getattr(win, "config", None)
        self._mode = self._theme_mode()
        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setModal(False)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(900, 640)
        self.setMinimumSize(720, 480)
        self._hits: List[F.Hit] = []
        self._entries_ref = None
        self._cursor = -1           # النتيجة الحالية (للسابق/التالي/استبدال)
        self._did_replace = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.run_search)
        self._apply_theme()
        self._build()
        self._load_prefs()

    # ── بيئة ─────────────────────────────────────────────────────
    @property
    def entries(self):
        return getattr(self.win, "entries", None) or []

    def _theme_mode(self) -> str:
        m = getattr(self.win, "_ui_mode", "dark")
        return "light" if m == "light" else "dark"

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
                QLabel#FTitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#FCap { color: %(text2)s; font-size: 9pt; font-weight: 600; background: transparent; }
                QLabel#FNote { color: %(text3)s; font-size: 8.5pt; background: transparent; }
                QLabel#FSum { color: %(text)s; font-weight: 600; background: transparent; }
                QLabel#FErr { color: %(danger)s; background: transparent; }
                QToolButton#FChip { background: %(bg3)s; border: 1px solid %(border2)s; border-radius: 15px;
                                    padding: 4px 12px; color: %(text2)s; }
                QToolButton#FChip:hover { background: %(bg4)s; }
                QToolButton#FChip:checked { background: %(accent_soft)s; border-color: %(accent_line)s;
                                            color: %(accent)s; font-weight: 600; }
                QToolButton#FChip:disabled { color: %(text3)s; }
                QTableView#FHits { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px;
                                   gridline-color: transparent; alternate-background-color: %(row_alt)s;
                                   selection-background-color: %(sel)s; selection-color: %(sel_text)s; }
                QTableView#FHits::item { padding: 0 6px; border: none; }
                QHeaderView::section { background: %(bg2)s; color: %(text3)s; border: none;
                                       border-bottom: 1px solid %(border)s; padding: 7px 8px;
                                       font-size: 8.5pt; font-weight: 600; }
                QComboBox#FInput { min-height: 34px; }
            """ % tk)
        except Exception:
            _swallowed()

    def _btn(self, text, icon=None, variant="ghost", h=34):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                k = {"primary": "on_accent", "success": "on_accent"}.get(variant, "text2")
                b.setIcon(_icon(icon, self._tok(k), 16, disabled_color=self._tok("text3")))
                b.setIconSize(QSize(16, 16))
            except Exception:
                _swallowed()
        return b

    def _chip(self, text, tip):
        b = QToolButton()
        b.setObjectName("FChip")
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(30)
        b.toggled.connect(self._schedule)
        return b

    def _label(self, text="", name=None, wrap=False):
        l = QLabel(text)
        if name:
            l.setObjectName(name)
        l.setAlignment(_LEFT)
        l.setWordWrap(wrap)
        return l

    def _input(self, placeholder):
        c = QComboBox()
        c.setObjectName("FInput")
        c.setEditable(True)
        c.setInsertPolicy(QComboBox.NoInsert)
        c.setMaxVisibleItems(HISTORY_MAX)
        c.lineEdit().setPlaceholderText(placeholder)
        c.lineEdit().setClearButtonEnabled(True)
        c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        return c

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(36, 36)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("replace", self._tok("accent"), 19))
            badge.setStyleSheet("background:{}; border-radius:9px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        head.addWidget(self._label(TITLE, "FTitle"))
        head.addStretch(1)
        root.addLayout(head)

        grid = QVBoxLayout()
        grid.setSpacing(8)
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        cap = self._label("ابحث عن", "FCap")
        cap.setFixedWidth(70)
        r1.addWidget(cap)
        self.cmb_find = self._input("النص أو التعبير المطلوب…")
        self.cmb_find.editTextChanged.connect(self._schedule)
        self.cmb_find.lineEdit().returnPressed.connect(self._on_find_enter)
        r1.addWidget(self.cmb_find, 1)
        grid.addLayout(r1)
        r2 = QHBoxLayout()
        r2.setSpacing(8)
        cap2 = self._label("استبدل بـ", "FCap")
        cap2.setFixedWidth(70)
        r2.addWidget(cap2)
        self.cmb_rep = self._input("اتركه فارغاً لحذف التطابق · ‎$1‎ لمجموعة من التعبير النمطي")
        self.cmb_rep.editTextChanged.connect(self._on_rep_changed)
        r2.addWidget(self.cmb_rep, 1)
        grid.addLayout(r2)
        root.addLayout(grid)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.addSpacing(78)
        self.chk_case = self._chip("Aa  مطابقة الحالة", "التمييز بين الأحرف الكبيرة والصغيرة (اللاتينية)")
        self.chk_word = self._chip("كلمة كاملة", "لا تطابق جزءاً من كلمة أطول")
        self.chk_regex = self._chip(".*  تعبير نمطي", "Regex — ‎$1‎ أو ‎\\1‎ في نص الاستبدال")
        self.chk_marks = self._chip("تجاهل التشكيل والهمزات",
                                    "«الأَمر» = «الامر» · «إلى» = «الي» · «مدينة» = «مدينه»")
        self.chk_tags = self._chip("حماية الرموز", "لا تطابق داخل ‎{0}‎ ‎<b>‎ ‎%s‎ … حتى لا تُكسر")
        for b in (self.chk_case, self.chk_word, self.chk_regex, self.chk_marks, self.chk_tags):
            chips.addWidget(b)
        self.chk_regex.toggled.connect(lambda on: self.chk_marks.setEnabled(not on))
        chips.addStretch(1)
        root.addLayout(chips)

        scope = QHBoxLayout()
        scope.setSpacing(8)
        scope.addSpacing(78)
        scope.addWidget(self._label("ابحث في", "FCap"))
        self.grp_field = QButtonGroup(self)
        self.rb_tr = QRadioButton("الترجمة")
        self.rb_src = QRadioButton("الأصل")
        self.rb_key = QRadioButton("المفتاح")
        for i, rb in enumerate((self.rb_tr, self.rb_src, self.rb_key)):
            self.grp_field.addButton(rb, i)
            scope.addWidget(rb)
        self.rb_tr.setChecked(True)
        self.grp_field.idToggled.connect(lambda *_: self._schedule())
        scope.addSpacing(18)
        scope.addWidget(self._label("النطاق", "FCap"))
        self.cmb_scope = QComboBox()
        self.cmb_scope.addItems(["كل الأسطر", "الأسطر المعروضة (حسب الفلتر)", "الأسطر المحددة في الجدول"])
        self.cmb_scope.setFixedHeight(30)
        self.cmb_scope.currentIndexChanged.connect(self._schedule)
        scope.addWidget(self.cmb_scope)
        scope.addStretch(1)
        root.addLayout(scope)

        # الملخص + تحديد الكل
        sr = QHBoxLayout()
        sr.setSpacing(8)
        self.lbl_sum = self._label("", "FSum")
        sr.addWidget(self.lbl_sum)
        self.lbl_err = self._label("", "FErr")
        sr.addWidget(self.lbl_err, 1)
        self.btn_all = self._btn("تحديد الكل", None, "ghost", 28)
        self.btn_all.clicked.connect(lambda: (self.model.set_all(True), self._update_buttons()))
        self.btn_none = self._btn("إلغاء التحديد", None, "ghost", 28)
        self.btn_none.clicked.connect(lambda: (self.model.set_all(False), self._update_buttons()))
        sr.addWidget(self.btn_all)
        sr.addWidget(self.btn_none)
        root.addLayout(sr)

        self.model = HitsModel(self)
        self.tbl = QTableView()
        self.tbl.setObjectName("FHits")
        self.tbl.setModel(self.model)
        self.tbl.setItemDelegateForColumn(3, HtmlDelegate(self.tbl))
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setShowGrid(False)
        self.tbl.setWordWrap(False)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.verticalHeader().setDefaultSectionSize(30)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tbl.setColumnWidth(0, 34)
        self.tbl.setColumnWidth(1, 64)
        self.tbl.setColumnWidth(2, 170)
        self.tbl.clicked.connect(self._on_clicked)
        self.tbl.activated.connect(self._on_clicked)
        root.addWidget(self.tbl, 1)

        self.lbl_note = self._label("", "FNote")
        root.addWidget(self.lbl_note)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_prev = self._btn("السابق", None, "ghost", 34)
        self.btn_prev.setToolTip("Shift+F3")
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next = self._btn("التالي", None, "ghost", 34)
        self.btn_next.setToolTip("F3 / Enter")
        self.btn_next.clicked.connect(lambda: self.step(1))
        foot.addWidget(self.btn_prev)
        foot.addWidget(self.btn_next)
        self.btn_undo = self._btn("تراجع", "undo", "ghost", 34)
        self.btn_undo.setToolTip("تراجع عن آخر استبدال (Ctrl+Z في النافذة الرئيسية)")
        self.btn_undo.clicked.connect(self._undo)
        self.btn_undo.setEnabled(False)
        foot.addWidget(self.btn_undo)
        foot.addStretch(1)
        self.btn_rep_one = self._btn("استبدال", "replace", "ghost", 34)
        self.btn_rep_one.setToolTip("استبدال التطابق الحالي ثم الانتقال إلى التالي")
        self.btn_rep_one.clicked.connect(self.replace_current)
        self.btn_rep_sel = self._btn("استبدال المحدد", None, "ghost", 34)
        self.btn_rep_sel.clicked.connect(self.replace_checked)
        self.btn_rep_all = self._btn("استبدال الكل", "replace", "primary", 34)
        self.btn_rep_all.clicked.connect(self.replace_all)
        self.btn_close = self._btn("إغلاق", None, "ghost", 34)
        self.btn_close.clicked.connect(self.close)
        for b in (self.btn_rep_one, self.btn_rep_sel, self.btn_rep_all, self.btn_close):
            foot.addWidget(b)
        root.addLayout(foot)

        for seq, fn in (("F3", lambda: self.step(1)), ("Shift+F3", lambda: self.step(-1)),
                        ("Ctrl+Alt+Return", self.replace_all)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
        self._update_buttons()

    # ── التفضيلات والسجلّ ────────────────────────────────────────
    def _load_prefs(self):
        cfg = self.config
        if cfg is None:
            self.chk_marks.setChecked(True)
            self.chk_tags.setChecked(True)
            return
        o = cfg.get("find_options", {}) or {}
        for b, k, d in ((self.chk_case, "case", False), (self.chk_word, "word", False),
                        (self.chk_regex, "regex", False), (self.chk_marks, "marks", True),
                        (self.chk_tags, "tags", True)):
            b.blockSignals(True)
            b.setChecked(bool(o.get(k, d)))
            b.blockSignals(False)
        self.chk_marks.setEnabled(not self.chk_regex.isChecked())
        for cmb, key in ((self.cmb_find, "find_history"), (self.cmb_rep, "replace_history")):
            cmb.blockSignals(True)
            cmb.addItems([str(x) for x in (cfg.get(key, []) or [])][:HISTORY_MAX])
            cmb.setEditText("")
            cmb.blockSignals(False)

    def _save_prefs(self):
        cfg = self.config
        if cfg is None:
            return
        cfg.set("find_options", {"case": self.chk_case.isChecked(), "word": self.chk_word.isChecked(),
                                 "regex": self.chk_regex.isChecked(), "marks": self.chk_marks.isChecked(),
                                 "tags": self.chk_tags.isChecked()})
        try:
            cfg.save()
        except Exception:
            _swallowed()

    def _remember(self, cmb: QComboBox, key: str):
        text = cmb.currentText()
        if not text:
            return
        items = [cmb.itemText(i) for i in range(cmb.count()) if cmb.itemText(i) != text]
        items = [text] + items[:HISTORY_MAX - 1]
        cmb.blockSignals(True)
        cmb.clear()
        cmb.addItems(items)
        cmb.setEditText(text)
        cmb.blockSignals(False)
        if self.config is not None:
            self.config.set(key, items)

    # ── التهيئة عند الفتح ────────────────────────────────────────
    def activate(self, prefill: str = ""):
        """فتح/إظهار النافذة — مع تعبئة النص المحدد في المحرر إن وُجد."""
        self._mode = self._theme_mode()
        if prefill and "\n" not in prefill and "\u2029" not in prefill and len(prefill) <= 200:
            self.cmb_find.setEditText(prefill)
        self.show()
        self.raise_()
        self.activateWindow()
        self.cmb_find.setFocus()
        self.cmb_find.lineEdit().selectAll()
        self.run_search()

    def closeEvent(self, ev):
        self._save_prefs()
        super().closeEvent(ev)

    # ── البحث ────────────────────────────────────────────────────
    def options(self) -> F.Options:
        fld = (F.FIELD_TRANSLATION, F.FIELD_SOURCE, F.FIELD_KEY)[max(0, self.grp_field.checkedId())]
        return F.Options(query=self.cmb_find.currentText(), replacement=self.cmb_rep.currentText(),
                         regex=self.chk_regex.isChecked(), case=self.chk_case.isChecked(),
                         whole_word=self.chk_word.isChecked(),
                         ignore_marks=self.chk_marks.isChecked() and not self.chk_regex.isChecked(),
                         protect_tags=self.chk_tags.isChecked(), field=fld)

    def _scope_indices(self) -> Optional[List[int]]:
        sc = self.cmb_scope.currentIndex()
        w = self.win
        if sc == SCOPE_VISIBLE:
            m = getattr(w, "entries_model", None)
            try:
                return [m._all_rows[i]["entry_idx"] for i in m._visible
                        if m._all_rows[i].get("entry_idx") is not None]
            except Exception:
                _swallowed()
                return None
        if sc == SCOPE_SELECTED:
            try:
                rows = sorted(set(ix.row() for ix in w.table.selectedIndexes()))
                return [i for i in (w.entries_model.entry_idx_at(r) for r in rows) if i is not None]
            except Exception:
                _swallowed()
                return []
        return None

    def _schedule(self, *_):
        n = len(self.entries)
        self._timer.start(120 if n < 20000 else 350)

    def _on_rep_changed(self, *_):
        # الاستبدال لا يغيّر التطابقات إلا مع Regex (المجموعات) — نحدّث المعاينة فقط
        self._schedule()

    def _flush_pending(self):
        """بحث معلّق (المستخدم كتب ثم ضغط فوراً) → نفّذه الآن حتى يُستبدل بالنص الأخير."""
        if self._timer.isActive():
            self.run_search()

    def run_search(self):
        self._timer.stop()
        # احفظ موضع التطابق الحالي: تعديل نص الاستبدال يعيد البحث ولا يجب أن يُرجع المؤشر للبداية
        prev = None
        if 0 <= self._cursor < len(self.model.hits):
            prev = self.model.hits[self._cursor].index
        opts = self.options()
        self.lbl_err.setText("")
        self._entries_ref = self.entries
        if not opts.query:
            self._set_hits([], opts)
            self.lbl_sum.setText("")
            self.lbl_note.setText("اكتب نصاً للبحث — تتحدّث النتائج أثناء الكتابة.")
            return
        try:
            hits = F.search(self.entries, opts, self._scope_indices())
        except F.FindError as exc:
            self._set_hits([], opts)
            self.lbl_sum.setText("")
            self.lbl_err.setText(str(exc))
            return
        self._set_hits(hits, opts)
        if prev is not None:
            row = next((r for r, h in enumerate(self.model.hits) if h.index == prev), -1)
            if row >= 0:
                self._cursor = row
                self.tbl.selectRow(row)

    def _set_hits(self, hits, opts):
        self._hits = hits
        self._cursor = -1
        preview = bool(opts.can_replace and opts.query and
                       (opts.replacement or self.cmb_rep.lineEdit().hasFocus()))
        self.model.set_hits(hits, preview)
        self.tbl.verticalHeader().setDefaultSectionSize(48 if preview else 30)
        n_m, n_l = F.summarize(hits)
        if opts.query:
            if n_m:
                self.lbl_sum.setText("{} تطابقاً في {} سطراً".format(_iso(_fmt(n_m)), _iso(_fmt(n_l))))
            else:
                self.lbl_sum.setText("لا توجد نتائج")
        notes = []
        if len(hits) > MAX_ROWS:
            notes.append("يُعرض أول {} سطر — «استبدال الكل» يشمل كل النتائج.".format(_iso(_fmt(MAX_ROWS))))
        if not opts.can_replace and opts.query:
            notes.append("البحث في {} للقراءة فقط — الاستبدال متاح في الترجمة.".format(
                "الأصل" if opts.field == F.FIELD_SOURCE else "المفتاح"))
        if opts.query and hits:
            notes.append("نقرة على نتيجة = انتقال إلى السطر · F3 التالي")
        self.lbl_note.setText("   ·   ".join(notes))
        self._update_buttons()

    def _update_buttons(self):
        opts_ok = bool(self._hits)
        can = opts_ok and self.grp_field.checkedId() == 0
        n_checked = len(self.model.checked_hits()) if self.model.hits else 0
        n_all = len(self._hits)
        self.btn_prev.setEnabled(opts_ok)
        self.btn_next.setEnabled(opts_ok)
        self.btn_rep_one.setEnabled(can)
        self.btn_rep_sel.setEnabled(can and n_checked > 0)
        self.btn_rep_all.setEnabled(can)
        self.btn_rep_sel.setText("استبدال المحدد ({})".format(_iso(_fmt(n_checked))) if can else "استبدال المحدد")
        self.btn_rep_all.setText("استبدال الكل ({})".format(_iso(_fmt(n_all))) if can else "استبدال الكل")
        self.btn_all.setEnabled(bool(self.model.hits))
        self.btn_none.setEnabled(bool(self.model.hits))

    # ── HTML النتيجة ─────────────────────────────────────────────
    def _hit_html(self, h: F.Hit, preview: bool) -> str:
        hl_bg, hl_fg = self._tok("warning_soft", "rgba(242,181,68,0.25)"), self._tok("warning")
        ok_bg, ok_fg = self._tok("success_soft", "rgba(47,191,113,0.2)"), self._tok("success")
        del_fg = self._tok("danger")
        txt, spans, off = F.snippet(h.text, h.matches)
        pre = "…" if off > 0 else ""
        post = "…" if off + len(txt) < len(h.text) else ""

        def mark(text, spans, bg, fg):
            out, last = [], 0
            for s, e in spans:
                out.append(html.escape(text[last:s]))
                out.append('<span style="background:{}; color:{}; font-weight:600">{}</span>'.format(
                    bg, fg, html.escape(text[s:e]) or "&nbsp;"))
                last = e
            out.append(html.escape(text[last:]))
            return "".join(out).replace("\n", "↵")

        before = pre + mark(txt, spans, hl_bg, hl_fg) + post
        if not preview:
            return before
        # «بعد»: نفس المقطع مع البدائل
        out, last, pos = [], 0, []
        for s, e in spans:
            mt = next((m for m in h.matches if m.start - off == s and m.end - off == e), None)
            rep = mt.replacement if mt else ""
            out.append(txt[last:s])
            start = sum(len(x) for x in out)
            out.append(rep)
            pos.append((start, start + len(rep)))
            last = e
        out.append(txt[last:])
        after_txt = "".join(out)
        if all(a == b for a, b in pos):
            after = pre + html.escape(after_txt).replace("\n", "↵") + post + \
                ' <span style="color:{}">(حذف)</span>'.format(del_fg)
        else:
            after = pre + mark(after_txt, [p for p in pos if p[1] > p[0]], ok_bg, ok_fg) + post
        return before + '<br><span style="color:{}">←</span> '.format(self._tok("text3")) + after

    # ── التنقل ───────────────────────────────────────────────────
    def _on_find_enter(self):
        self._remember(self.cmb_find, "find_history")
        if self._timer.isActive():
            self.run_search()
        self.step(1)

    def _on_clicked(self, index):
        if not index.isValid() or index.column() == 0:
            return
        self._goto(index.row())

    def step(self, delta: int):
        if not self._hits:
            return
        n = min(len(self._hits), MAX_ROWS)
        self._cursor = (self._cursor + delta) % n if self._cursor >= 0 else (0 if delta > 0 else n - 1)
        self._goto(self._cursor)

    def _goto(self, row: int):
        if not (0 <= row < len(self.model.hits)):
            return
        self._cursor = row
        self.tbl.selectRow(row)
        self.tbl.scrollTo(self.model.index(row, 0))
        h = self.model.hits[row]
        w = self.win
        try:
            w._goto_entry_index(h.index)
        except Exception:
            _swallowed()
            return
        try:
            w._set_status("بحث → السطر {:,}  ({} من {})".format(h.index + 1, row + 1, len(self._hits)))
        except Exception:
            _swallowed()
        self._select_in_editor(h)

    def _select_in_editor(self, h: F.Hit):
        ed = None
        if h.field == F.FIELD_TRANSLATION:
            ed = getattr(self.win, "txt_translated", None)
        elif h.field == F.FIELD_SOURCE:
            ed = getattr(self.win, "txt_original", None)
        if ed is None or not h.matches:
            return
        m = h.matches[0]
        text = ed.toPlainText()
        s, e = m.start, m.end
        if text != h.text:
            sub = h.text[m.start:m.end]
            k = text.find(sub)
            if k < 0:
                return
            s, e = k, k + len(sub)
        try:
            cur = ed.textCursor()
            cur.setPosition(s)
            cur.setPosition(e, QTextCursor.KeepAnchor)
            ed.setTextCursor(cur)
            ed.ensureCursorVisible()
        except Exception:
            _swallowed()

    # ── الاستبدال ────────────────────────────────────────────────
    def _apply(self, hits: List[F.Hit], label: str) -> List[int]:
        w = self.win
        if self._entries_ref is not self.entries:      # فُتح ملف آخر منذ البحث
            self.run_search()
            return []
        hits = [h for h in hits if h.field == F.FIELD_TRANSLATION]
        if not hits:
            return []
        try:
            w._push_undo(label)
        except Exception:
            _swallowed()
        changed = F.replace(self.entries, hits)
        if changed:
            self._did_replace = True
            self.btn_undo.setEnabled(True)
            try:
                w.entries_model.notify_rows_changed(changed)
            except Exception:
                _swallowed()
            for fn, args in (("_refresh_counter", (changed,)), ("_mark_dirty", ())):
                try:
                    getattr(w, fn)(*args)
                except Exception:
                    _swallowed()
            try:
                w._on_select()        # حدّث المحرر إن كان السطر الحالي ممن تغيّروا
            except Exception:
                _swallowed()
            self._remember(self.cmb_find, "find_history")
            self._remember(self.cmb_rep, "replace_history")
            self.replaced.emit(changed)
        return changed

    def _report(self, changed, n_matches):
        msg = "استُبدل {} تطابقاً في {} سطراً — Ctrl+Z للتراجع".format(_fmt(n_matches), _fmt(len(changed)))
        try:
            self.win._set_status(msg)
        except Exception:
            _swallowed()
        return msg

    def replace_current(self):
        self._flush_pending()
        if not self._hits:
            return
        if self._cursor < 0:
            # أول ضغطة: كانت تنتقل فقط بلا استبدال فيبدو الزر معطّلاً — الآن تستبدل مباشرة،
            # بدءاً من السطر المحدد في الجدول (أو أول تطابق إن لم يوجد بعده)
            start = 0
            try:
                cur = self.win._get_selected_entry_idx()
            except Exception:
                _swallowed()
                cur = None
            if isinstance(cur, int):
                start = next((r for r, h in enumerate(self.model.hits) if h.index >= cur), 0)
            self._goto(start)
            if self._cursor < 0:
                return
        row = self._cursor
        h = self.model.hits[row] if row < len(self.model.hits) else None
        if h is None:
            return
        changed = self._apply([h], "بحث واستبدال (سطر)")
        n = h.count if changed else 0
        self.run_search()
        msg = self._report(changed, n)
        self.lbl_note.setText(msg)
        if self._hits:
            self._cursor = min(row, len(self.model.hits)) - 1
            self.step(1)

    def replace_checked(self):
        self._flush_pending()
        hits = self.model.checked_hits()
        if not hits:
            return
        changed = self._apply(hits, "بحث واستبدال (المحدد)")
        n = sum(h.count for h in hits if h.index in set(changed))
        self.run_search()
        self.lbl_note.setText(self._report(changed, n))

    def replace_all(self):
        self._flush_pending()
        if not self._hits or self.grp_field.checkedId() != 0:
            return
        hits = list(self._hits)
        changed = self._apply(hits, "بحث واستبدال (الكل)")
        ch = set(changed)
        n = sum(h.count for h in hits if h.index in ch)
        self.run_search()
        self.lbl_note.setText(self._report(changed, n))

    def _undo(self):
        try:
            self.win._undo()
        except Exception:
            _swallowed()
            return
        self.btn_undo.setEnabled(False)
        self.run_search()
        self.lbl_note.setText("تم التراجع عن آخر استبدال.")

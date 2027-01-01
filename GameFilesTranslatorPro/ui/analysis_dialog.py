#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تحليل الملف — تقرير ما قبل الترجمة (على غرار Analysis في memoQ / Trados).

ما يراه المستخدم:
  1) رأس: اسم الملف + الإجمالي (أسطر · كلمات) + حجم ذاكرة الترجمة المستخدمة.
  2) ثلاث بطاقات: «للترجمة فعلياً» · «توفّره الذاكرة والتكرارات» · «مترجم مسبقاً».
  3) شريط ملوّن يوضّح توزيع الكلمات على الفئات.
  4) جدول الفئات: الفئة | الأسطر | الكلمات | الأحرف | النسبة.
  5) «أكثر الجمل تكراراً» — تُترجم مرة واحدة وتُنشر تلقائياً.
  6) أزرار: «املأ تطابقات 100% من الذاكرة» · «تصدير التقرير…» · «إغلاق»
     + خيار «نشر الترجمة إلى التكرارات تلقائياً».

منطق التحليل كله في utils/analysis.py (بلا Qt) — هذا الملف واجهة فقط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QProgressDialog, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from utils import analysis as A

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

try:
    from ui.glossary_dialog import StatCard
except Exception:  # pragma: no cover
    _swallowed()
    StatCard = None

TITLE = "تحليل الملف"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_RIGHT = Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"      # عزل الأرقام/الأسماء اللاتينية داخل جملة عربية


def _iso(text: str) -> str:
    return _LRI + text + _PDI


def _label_ar(cat: str) -> str:
    """تسمية الفئة مع عزل النِّسب (حتى لا تظهر «%تقريبي 95–99»)."""
    lab = A.LABELS_AR[cat]
    import re as _re
    return _re.sub(r"(\d[\d–\-]*%)", lambda m: _iso(m.group(1)), lab)

# لون ثابت لكل فئة (مقروء في الوضعين الداكن والفاتح)
CAT_COLORS = {
    A.DONE: "#3fb68b",
    A.SKIP: "#6b7280",
    A.TM100: "#4f8cff",
    A.REP: "#a78bfa",
    A.F95: "#f5c542",
    A.F85: "#f59e42",
    A.F75: "#ef7d54",
    A.NEW: "#c9ced8",
}


def _fmt(n: int) -> str:
    return "{:,}".format(int(n))


def _pct(x: float) -> str:
    return "{:.0f}%".format(x * 100) if x >= 0.01 or x == 0 else "<1%"


def _dot(color: str, d: int = 10) -> QPixmap:
    pm = QPixmap(d, d)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(0, 0, d, d), 3, 3)
    p.end()
    return pm


# ══════════════════════════════════════════════════════════════════
#  التشغيل مع شريط تقدّم قابل للإلغاء
# ══════════════════════════════════════════════════════════════════

def run_analysis(parent, entries, tm_rows=None) -> Optional["A.AnalysisResult"]:
    """يشغّل التحليل مع نافذة تقدّم (تظهر فقط إن طال الوقت). يعيد None عند الإلغاء."""
    dlg = QProgressDialog("جارٍ تحليل الملف ومقارنته بذاكرة الترجمة…", "إلغاء", 0, 100, parent)
    dlg.setWindowTitle(TITLE)
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(400)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setValue(0)

    def progress(i, n):
        dlg.setValue(int(i * 100 / max(1, n)))
        QApplication.processEvents()
        return not dlg.wasCanceled()

    try:
        res = A.analyze(entries, tm_rows=tm_rows, progress=progress)
    finally:
        dlg.close()
        dlg.deleteLater()
    return None if res.cancelled else res


# ══════════════════════════════════════════════════════════════════
#  شريط التوزيع
# ══════════════════════════════════════════════════════════════════

class DistributionBar(QWidget):
    """شريط أفقي مقسوم حسب كلمات كل فئة."""

    def __init__(self, result, track_color="#2a2f3a", parent=None):
        super().__init__(parent)
        self.result = result
        self.track = track_color
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        tips = []
        for cat, label, seg, words, chars, pct in result.rows():
            if words:
                tips.append("{} — {} كلمة ({})".format(label, _fmt(words), _pct(pct)))
        self.setToolTip("\n".join(tips))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.track))
        p.drawRoundedRect(r, 6, 6)
        total = sum(b.words for b in self.result.buckets.values())
        if total <= 0:
            p.end()
            return
        # قصّ بالشكل المستدير ثم ارسم المقاطع
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        x = r.left()
        for cat in A.CATEGORIES:
            w = self.result.buckets[cat].words
            if not w:
                continue
            seg_w = r.width() * w / total
            p.setBrush(QColor(CAT_COLORS[cat]))
            p.drawRect(QRectF(x, r.top(), seg_w + 0.5, r.height()))
            x += seg_w
        p.end()


# ══════════════════════════════════════════════════════════════════
#  الحوار
# ══════════════════════════════════════════════════════════════════

class AnalysisDialog(QDialog):
    """يعرض نتيجة A.analyze — لا يعدّل الملف بنفسه؛ يرسل إشارة والنافذة الرئيسية تنفّذ."""

    fill_tm_requested = Signal()
    auto_propagate_toggled = Signal(bool)

    def __init__(self, parent=None, result=None, file_name: str = "",
                 tm_info: str = "", auto_propagate: bool = True):
        super().__init__(parent)
        self.result = result
        self.file_name = file_name or ""
        self.tm_info = tm_info or ""
        self._mode = self._theme_mode()
        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.resize(940, 820)
        self.setMinimumSize(760, 640)
        self._apply_theme()
        self._build(auto_propagate)

    # ── بيئة ─────────────────────────────────────────────────────
    def _theme_mode(self) -> str:
        w = self.parent()
        while w is not None:
            if hasattr(w, "_ui_mode"):
                return "light" if w._ui_mode == "light" else "dark"
            w = w.parent()
        return "dark"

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
                QFrame#StatCardG { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QLabel#StatValueG { font-size: 17pt; font-weight: 700; background: transparent; }
                QLabel#StatCaptionG { color: %(text2)s; font-size: 8.5pt; background: transparent; }
                QLabel#ATitle { font-size: 15pt; font-weight: 700; background: transparent; }
                QLabel#ASub { color: %(text2)s; background: transparent; }
                QLabel#ASection { color: %(text2)s; font-size: 9pt; font-weight: 600; background: transparent; }
                QLabel#ANote { color: %(text3)s; font-size: 8.5pt; background: transparent; }
                QTableWidget { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px;
                               gridline-color: transparent; alternate-background-color: %(row_alt)s;
                               selection-background-color: %(sel)s; selection-color: %(sel_text)s; }
                QTableWidget::item { padding: 0 10px; border: none; }
                QHeaderView::section { background: %(bg2)s; color: %(text3)s; border: none;
                                       border-bottom: 1px solid %(border)s; padding: 8px 10px;
                                       font-size: 8.5pt; font-weight: 600; }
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

    def _label(self, text, name=None, wrap=False):
        l = QLabel(text)
        if name:
            l.setObjectName(name)
        l.setAlignment(_LEFT)
        l.setWordWrap(wrap)
        return l

    # ── البناء ───────────────────────────────────────────────────
    def _build(self, auto_propagate: bool):
        res = self.result
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(12)

        # الرأس
        head = QHBoxLayout()
        head.setSpacing(12)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(40, 40)
            badge.setAlignment(Qt.AlignCenter)
            try:
                badge.setPixmap(_pixmap("layers", self._tok("accent"), 22))
                badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            except Exception:
                _swallowed()
            head.addWidget(badge, 0, Qt.AlignTop)
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        tbox.addWidget(self._label(TITLE, "ATitle"))
        total_words = sum(b.words for b in res.buckets.values())
        total_segs = sum(b.segments for b in res.buckets.values())
        sub = "{} سطر · {} كلمة".format(_iso(_fmt(total_segs)), _iso(_fmt(total_words)))
        if self.tm_info:
            sub += " · " + self.tm_info
        sub += " · الملف: " + _iso(os.path.basename(self.file_name) or "—")
        self.lbl_sub = self._label(sub, "ASub", wrap=True)
        tbox.addWidget(self.lbl_sub)
        head.addLayout(tbox, 1)
        root.addLayout(head)

        # البطاقات
        cards = QHBoxLayout()
        cards.setSpacing(10)
        todo = res.todo_words
        done_w = res.buckets[A.DONE].words
        if StatCard is not None:
            self.card_todo = StatCard("كلمة للترجمة فعلياً (جديد + تقريبي)", self._tok("accent"))
            self.card_todo.set(_fmt(todo))
            self.card_save = StatCard("توفّره الذاكرة والتكرارات ({} كلمة)".format(_fmt(res.free_words)),
                                      self._tok("success"))
            self.card_save.set(_pct(res.saving_ratio))
            self.card_done = StatCard("مترجم مسبقاً ({} كلمة)".format(_fmt(done_w)), self._tok("text"))
            self.card_done.set(_pct(done_w / total_words) if total_words else "0%")
            for c in (self.card_todo, self.card_save, self.card_done):
                cards.addWidget(c)
            root.addLayout(cards)

        # شريط التوزيع + مفتاح الألوان
        self.bar = DistributionBar(res, self._tok("bg3", "#2a2f3a"))
        root.addWidget(self.bar)

        # جدول الفئات
        root.addWidget(self._label("التوزيع حسب الفئة", "ASection"))
        self.tbl = QTableWidget(0, 5)
        self.tbl.setObjectName("ACats")
        self.tbl.setHorizontalHeaderLabels(["الفئة", "الأسطر", "الكلمات", "الأحرف", "النسبة"])
        self._setup_table(self.tbl)
        rows = res.rows()
        self.tbl.setRowCount(len(rows) + 1)
        for r, (cat, label, seg, words, chars, pct) in enumerate(rows):
            it = QTableWidgetItem(_label_ar(cat))
            it.setIcon(_dot(CAT_COLORS[cat]))
            it.setTextAlignment(_LEFT)
            self.tbl.setItem(r, 0, it)
            for c, val in enumerate((_fmt(seg), _fmt(words), _fmt(chars), _pct(pct)), 1):
                vi = QTableWidgetItem(val)
                vi.setTextAlignment(_RIGHT)
                if not seg:
                    vi.setForeground(QColor(self._tok("text3")))
                self.tbl.setItem(r, c, vi)
            if not seg:
                it.setForeground(QColor(self._tok("text3")))
        last = len(rows)
        tot = [QTableWidgetItem("الإجمالي")] + [
            QTableWidgetItem(v) for v in (_fmt(total_segs), _fmt(total_words),
                                          _fmt(sum(b.chars for b in res.buckets.values())), "100%")]
        for c, it in enumerate(tot):
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            it.setTextAlignment(_LEFT if c == 0 else _RIGHT)
            self.tbl.setItem(last, c, it)
        for r in range(last + 1):
            self.tbl.setRowHeight(r, 30)
        self.tbl.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._fit_cats_table()
        root.addWidget(self.tbl)

        # أكثر الجمل تكراراً
        root.addWidget(self._label("أكثر الجمل تكراراً — تُترجم مرة واحدة", "ASection"))
        reps = res.top_repetitions
        self.tbl_rep = QTableWidget(0, 3)
        self.tbl_rep.setObjectName("AReps")
        self.tbl_rep.setHorizontalHeaderLabels(["الجملة", "المرات", "الكلمات"])
        self._setup_table(self.tbl_rep, stretch_col=0)
        if reps:
            self.tbl_rep.setRowCount(len(reps))
            for r, (text, count, words) in enumerate(reps):
                t = QTableWidgetItem(text.replace("\n", " ⏎ "))
                t.setToolTip(text)
                t.setTextAlignment(_LEFT)
                self.tbl_rep.setItem(r, 0, t)
                for c, val in enumerate((_fmt(count), _fmt(words)), 1):
                    vi = QTableWidgetItem(val)
                    vi.setTextAlignment(_RIGHT)
                    self.tbl_rep.setItem(r, c, vi)
        else:
            self.tbl_rep.setRowCount(1)
            e = QTableWidgetItem("لا توجد جمل مكرّرة في هذا الملف.")
            e.setForeground(QColor(self._tok("text3")))
            self.tbl_rep.setItem(0, 0, e)
        self.tbl_rep.setMinimumHeight(150)
        root.addWidget(self.tbl_rep, 1)

        note = ("الكلمات تُحسب بدون الوسوم والمتغيرات. النسب التقريبية تقدير سريع للتخطيط "
                "(كما في memoQ وTrados)، والتطابق 100% يعني أن الأصل موجود حرفياً في الذاكرة.")
        if res.tm_size == 0:
            note = "ذاكرة الترجمة فارغة لهذا الزوج من اللغات — التحليل يعتمد على التكرارات فقط. " + note
        root.addWidget(self._label(note, "ANote", wrap=True))

        # الأسفل
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.chk_propagate = QCheckBox("نشر الترجمة إلى التكرارات تلقائياً أثناء التحرير")
        self.chk_propagate.setChecked(bool(auto_propagate))
        self.chk_propagate.setToolTip("عند تطبيق ترجمة سطر تُنسخ إلى كل الأسطر ذات الأصل نفسه "
                                      "غير المترجمة بعد (تراجع واحد بـ Ctrl+Z).")
        self.chk_propagate.toggled.connect(self.auto_propagate_toggled.emit)
        bottom.addWidget(self.chk_propagate)
        bottom.addStretch(1)
        self.btn_export = self._btn("تصدير التقرير…", "download")
        self.btn_export.clicked.connect(self._export)
        bottom.addWidget(self.btn_export)
        n_fill = self.fillable_count()
        self.btn_fill = self._btn("املأ تطابقات 100% من الذاكرة ({})".format(_fmt(n_fill)),
                                  "database", "primary")
        self.btn_fill.setEnabled(n_fill > 0)
        if not n_fill:
            self.btn_fill.setToolTip("لا توجد أسطر غير مترجمة لها تطابق كامل في الذاكرة.")
        self.btn_fill.clicked.connect(self.fill_tm_requested.emit)
        bottom.addWidget(self.btn_fill)
        self.btn_close = self._btn("إغلاق")
        self.btn_close.clicked.connect(self.accept)
        bottom.addWidget(self.btn_close)
        root.addLayout(bottom)

    def _fit_cats_table(self):
        """ارتفاع جدول الفئات = الرأس + كل الصفوف (بلا تمرير). الرأس الحقيقي يُعرف بعد الإظهار."""
        t = self.tbl
        hh = max(t.horizontalHeader().height() if t.isVisible() else 0,
                 t.horizontalHeader().sizeHint().height(), 34)
        rows_h = sum(t.rowHeight(r) for r in range(t.rowCount()))
        t.setFixedHeight(hh + rows_h + 2 * t.frameWidth() + 2)

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_cats_table()

    def _setup_table(self, t: QTableWidget, stretch_col: int = 0):
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(32)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setFocusPolicy(Qt.NoFocus)
        t.setIconSize(QSize(10, 10))
        h = t.horizontalHeader()
        h.setHighlightSections(False)
        for c in range(t.columnCount()):
            h.setSectionResizeMode(c, QHeaderView.Stretch if c == stretch_col
                                   else QHeaderView.ResizeToContents)
            it = t.horizontalHeaderItem(c)
            if it is not None:
                it.setTextAlignment(_LEFT if c == stretch_col else _RIGHT)

    # ── أفعال ────────────────────────────────────────────────────
    def fillable_count(self) -> int:
        return sum(1 for _ in self.result.tm_target)

    def mark_filled(self, n: int):
        self.btn_fill.setEnabled(False)
        self.btn_fill.setText("✓ مُلئ {} سطر من الذاكرة".format(_fmt(n)) if n
                              else "لا أسطر للملء")

    def _export(self):
        base = os.path.splitext(os.path.basename(self.file_name))[0] or "analysis"
        start = os.path.join(os.path.dirname(self.file_name) or os.getcwd(), base + "_analysis.csv")
        path, _ = QFileDialog.getSaveFileName(self, "تصدير تقرير التحليل", start, "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(self.result.to_csv())
            self.btn_export.setText("✓ صُدّر التقرير")
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, TITLE, "تعذّر حفظ التقرير:\n{}".format(e))

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
لوحة «الذاكرة والمصطلحات» في محرر السطر (مثل Translation results + Concordance في memoQ).

  • تطابقات السطر الحالي من ذاكرة الترجمة: 100% ثم التقريبي (من 50%) مع إبراز الفرق في الأصل.
  • مصطلحات القاموس الموجودة في النص الأصلي.
  • بحث في الذاكرة (Ctrl+Shift+K): «كيف ترجمتُ هذه الكلمة سابقاً؟» — في الأصل أو في الترجمة.
  • Ctrl+1…5 أو نقرة مزدوجة: إدراج النتيجة · زر يمين: نسخ / تعديل / حذف من الذاكرة.

الواجهة فقط — النتائج تأتي من النافذة (utils/tm_service) والأفعال تخرج كإشارات.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import html
import re
from typing import List, Tuple

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from utils.tm_service import Match, diff_html

try:
    from ui import pro_theme as T
except Exception:  # pragma: no cover
    _swallowed()
    T = None
try:
    from ui.pro_icons import icon as _icon
except Exception:  # pragma: no cover
    _swallowed()
    _icon = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
TERM_COLOR = "#a78bfa"


def _rtl(text_html: str) -> str:
    return "<p dir='rtl' align='right' style='margin:0'>" + text_html + "</p>"


def _esc(t: str) -> str:
    return html.escape(t or "").replace("\n", "<br>").replace("\\n", "<span style='opacity:.6'>⏎</span>")


class ResultItem(QFrame):
    """بطاقة نتيجة واحدة: شارة النسبة + الأصل + الترجمة."""

    activated = Signal(object)            # self
    context = Signal(object, object)      # self, QPoint عالمي

    def __init__(self, kind: str, payload, number: int, colors: dict, parent=None):
        super().__init__(parent)
        self.kind = kind                  # "tm" | "term" | "conc"
        self.payload = payload            # Match أو (مصطلح، ترجمة)
        self.number = number
        self.setObjectName("TmItem")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 7, 10, 8)
        v.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.chip = QLabel()
        self.chip.setObjectName("TmPct")
        top.addWidget(self.chip)
        self.kind_lbl = QLabel()
        self.kind_lbl.setObjectName("TmKind")
        top.addWidget(self.kind_lbl)
        top.addStretch()
        self.key_lbl = QLabel("Ctrl+{}".format(number) if 1 <= number <= 5 else "")
        self.key_lbl.setObjectName("TmKey")
        top.addWidget(self.key_lbl)
        v.addLayout(top)
        self.src = QLabel()
        self.src.setObjectName("TmSrc")
        self.src.setTextFormat(Qt.RichText)
        self.src.setWordWrap(True)
        self.src.setAlignment(_LEFT)
        v.addWidget(self.src)
        self.tgt = QLabel()
        self.tgt.setObjectName("TmTgt")
        self.tgt.setTextFormat(Qt.RichText)
        self.tgt.setWordWrap(True)
        v.addWidget(self.tgt)
        for l in (self.chip, self.kind_lbl, self.key_lbl, self.src, self.tgt):
            l.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.colors = colors

    def set_chip(self, text: str, color: str):
        self.chip.setText(text)
        self.chip.setStyleSheet("color:{0}; border:1px solid {0}; border-radius:6px; padding:0 6px;"
                                "font-weight:700; font-size:8.5pt; background:transparent;".format(color))

    def target_text(self) -> str:
        return self.payload.target if isinstance(self.payload, Match) else self.payload[1]

    def source_text(self) -> str:
        return self.payload.source if isinstance(self.payload, Match) else self.payload[0]

    def mouseDoubleClickEvent(self, e):
        self.activated.emit(self)

    def contextMenuEvent(self, e):
        self.context.emit(self, e.globalPos())


class TmPanel(QFrame):
    insert_replace = Signal(str)          # تطابق ذاكرة ⇒ يستبدل نص الترجمة
    insert_at_cursor = Signal(str)        # مصطلح ⇒ يُدرج عند المؤشر
    search_requested = Signal(str, bool)  # (العبارة، في الترجمة؟)
    search_cleared = Signal()
    edit_requested = Signal(object)       # Match
    delete_requested = Signal(object)     # Match
    open_glossary = Signal()
    collapsed_changed = Signal(bool)

    EXPANDED_MIN_H = 110

    def __init__(self, mode: str = "dark", parent=None):
        super().__init__(parent)
        self.setObjectName("TmPanel")
        self.mode = mode
        self.items: List[ResultItem] = []
        self._current_source = ""
        self.collapsed = False
        self.setMinimumHeight(self.EXPANDED_MIN_H)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.btn_collapse = QToolButton()
        self.btn_collapse.setObjectName("TmCollapse")
        self.btn_collapse.setAutoRaise(True)
        self.btn_collapse.setCursor(Qt.PointingHandCursor)
        self.btn_collapse.setFixedSize(24, 24)
        self.btn_collapse.setIconSize(QSize(14, 14))
        self.btn_collapse.setStyleSheet("QToolButton { padding: 0; margin: 0; border: none; border-radius: 6px;"
                                        " background: transparent; min-width: 0; min-height: 0; }"
                                        "QToolButton:hover { background: rgba(127,127,127,0.18); }")
        self.btn_collapse.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        head.addWidget(self.btn_collapse)
        self.title = QLabel("الذاكرة والمصطلحات")
        self.title.setObjectName("FieldLabel")
        self.title.setCursor(Qt.PointingHandCursor)
        self.title.installEventFilter(self)
        head.addWidget(self.title)
        self.count = QLabel("")
        self.count.setObjectName("TmCount")
        head.addWidget(self.count)
        head.addStretch()
        v.addLayout(head)

        self._srow_host = QWidget()
        self._srow_host.setAttribute(Qt.WA_TranslucentBackground)
        srow = QHBoxLayout(self._srow_host)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.setSpacing(6)
        self.search = QLineEdit()
        self.search.setObjectName("TmSearch")
        self.search.setPlaceholderText("\u202bابحث في الذاكرة… (Ctrl+Shift+K)\u202c")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(28)
        self.search.setMinimumWidth(120)
        self.search.returnPressed.connect(self._emit_search)
        self.search.textChanged.connect(self._on_search_text)
        srow.addWidget(self.search, 1)
        self.scope = QComboBox()
        self.scope.setObjectName("TmScope")
        self.scope.addItems(["في الأصل", "في الترجمة"])
        self.scope.setFixedHeight(28)
        self.scope.setToolTip("ابحث في النصوص الأصلية أو في الترجمات")
        self.scope.currentIndexChanged.connect(lambda _i: self._emit_search() if self.search.text().strip() else None)
        srow.addWidget(self.scope)
        v.addWidget(self._srow_host)

        self.area = QScrollArea()
        self.area.setObjectName("TmArea")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.host = QWidget()
        self.host.setObjectName("TmHost")
        self.list = QVBoxLayout(self.host)
        self.list.setContentsMargins(0, 0, 4, 0)
        self.list.setSpacing(6)
        self.empty = QLabel("")
        self.empty.setObjectName("TmEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.list.addWidget(self.empty)
        self.list.addStretch(1)
        self.area.setWidget(self.host)
        self.area.viewport().installEventFilter(self)
        v.addWidget(self.area, 1)
        self.set_mode(mode)
        self.show_message("اختر سطراً لعرض تطابقات الذاكرة.")

    # ── ارتفاع البطاقات: QScrollArea لا يحسب التفاف النص وحده ─────
    def eventFilter(self, obj, ev):
        try:
            if obj is self.title and ev.type() == QEvent.MouseButtonRelease:
                self.set_collapsed(not self.collapsed)
                return True
            area = getattr(self, "area", None)                 # قد تُستدعى قبل اكتمال البناء
            if area is not None and obj is area.viewport() and ev.type() == QEvent.Resize:
                self._fit_items()
        except RuntimeError:
            pass
        return False

    def _fit_items(self):
        w = self.area.viewport().width() - self.list.contentsMargins().right()
        if w <= 50:
            return
        total = 0
        for it in self.items:
            lay = it.layout()
            h = lay.heightForWidth(w) if lay.hasHeightForWidth() else it.sizeHint().height()
            h = max(h, it.minimumSizeHint().height())
            it.setFixedHeight(h)
            total += h + self.list.spacing()
        if self.empty.isVisible():
            total += self.empty.heightForWidth(w) if self.empty.hasHeightForWidth() else self.empty.sizeHint().height()
        # المنطقة القابلة للتمرير تضغط المحتوى إلى ارتفاعها ما لم نُلزمها بالحد الأدنى صراحة
        self.host.setMinimumHeight(total)

    # ── الطيّ ────────────────────────────────────────────────────
    def set_collapsed(self, collapsed: bool, emit: bool = True):
        """مطويّة: سطر العنوان وعدد النتائج فقط — صندوق الترجمة يأخذ المساحة. Ctrl+1…5 تبقى تعمل."""
        collapsed = bool(collapsed)
        changed = collapsed != self.collapsed
        self.collapsed = collapsed
        self._srow_host.setVisible(not collapsed)
        self.area.setVisible(not collapsed)
        if collapsed:
            h = max(self.layout().itemAt(0).sizeHint().height(), self.btn_collapse.height(), 26)
            self.setMinimumHeight(h)
            self.setMaximumHeight(h)
        else:
            self.setMinimumHeight(self.EXPANDED_MIN_H)
            self.setMaximumHeight(16777215)
        self._paint_collapse_btn()
        if changed and emit:
            self.collapsed_changed.emit(collapsed)

    def _paint_collapse_btn(self):
        tip = "إظهار لوحة الذاكرة" if self.collapsed else "طيّ لوحة الذاكرة (يكبر صندوق الترجمة)"
        self.btn_collapse.setToolTip(tip)
        self.title.setToolTip(tip)
        if _icon is not None:
            try:
                self.btn_collapse.setIcon(_icon("chevron-up" if self.collapsed else "chevron-down",
                                                self.tok("text2"), 14))
                return
            except Exception:
                _swallowed()
        self.btn_collapse.setText("▴" if self.collapsed else "▾")

    # ── ثيم ──────────────────────────────────────────────────────
    def tok(self, k, default="#8a94a8"):
        try:
            return T.tok(self.mode)[k]
        except Exception:
            _swallowed()
            return default

    def set_mode(self, mode: str):
        self.mode = "light" if mode == "light" else "dark"
        if T is None:
            return
        try:
            tk = dict(T.tok(self.mode))
            self.setStyleSheet("""
                QFrame#TmPanel { background: transparent; }
                QWidget#TmHost { background: transparent; }
                QScrollArea#TmArea { background: transparent; border: none; }
                QFrame#TmItem { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 8px; }
                QFrame#TmItem:hover { border-color: %(accent_line)s; background: %(bg3)s; }
                QLabel#TmSrc { color: %(text2)s; font-size: 9pt; background: transparent; }
                QLabel#TmTgt { color: %(text)s; font-size: 10pt; background: transparent; }
                QLabel#TmKind, QLabel#TmKey { color: %(text3)s; font-size: 8pt; background: transparent; }
                QLabel#TmCount { color: %(text3)s; font-size: 8.5pt; background: transparent; }
                QLabel#TmEmpty { color: %(text3)s; font-size: 9pt; padding: 14px 6px; background: transparent; }
                QLineEdit#TmSearch { font-size: 9pt; padding: 0 8px; }
                QComboBox#TmScope { font-size: 8.5pt; padding: 0 6px; min-width: 76px; }
            """ % tk)
        except Exception:
            _swallowed()
        for it in self.items:
            self._paint_item(it)
        self._fit_items()
        if hasattr(self, "btn_collapse"):
            self._paint_collapse_btn()

    # ── حالة ─────────────────────────────────────────────────────
    def in_search_mode(self) -> bool:
        return bool(self.search.text().strip())

    def _clear_items(self):
        for it in self.items:
            it.setParent(None)
            it.deleteLater()
        self.items = []

    def show_message(self, text: str):
        self._clear_items()
        self.empty.setText(text)
        self.empty.setVisible(True)
        self.count.setText("")

    def _add(self, kind, payload) -> ResultItem:
        n = len(self.items) + 1
        it = ResultItem(kind, payload, n, {}, self.host)
        it.activated.connect(self._activate)
        it.context.connect(self._context_menu)
        self.list.insertWidget(self.list.count() - 1, it)
        self.items.append(it)
        return it

    def _pct_color(self, m: Match) -> str:
        if m.exact:
            return self.tok("success")
        if m.ratio >= 0.95:
            return self.tok("accent")
        if m.ratio >= 0.75:
            return self.tok("warning")
        return self.tok("text3")

    def _paint_item(self, it: ResultItem):
        p = it.payload
        if it.kind == "term":
            it.set_chip("مصطلح", TERM_COLOR)
            it.kind_lbl.setText("القاموس")
            it.src.setText(_esc(p[0]))
            it.tgt.setText(_rtl("<b>" + _esc(p[1]) + "</b>"))
        elif it.kind == "tm":
            it.set_chip("{}%".format(p.percent), self._pct_color(p))
            it.kind_lbl.setText("ذاكرة الترجمة")
            if p.exact:
                it.src.setText(_esc(p.source))
            else:
                it.src.setText(diff_html(self._current_source, p.source,
                                         self.tok("success"), self.tok("danger")).replace("\n", "<br>"))
            it.tgt.setText(_rtl(_esc(p.target)))
        else:                                                  # بحث
            it.set_chip("بحث", self.tok("accent"))
            it.kind_lbl.setText("ذاكرة الترجمة")
            q = self.search.text().strip()
            in_t = self.scope.currentIndex() == 1
            it.src.setText(self._hl(p.source, q) if not in_t else _esc(p.source))
            it.tgt.setText(_rtl(self._hl(p.target, q) if in_t else _esc(p.target)))
        it.key_lbl.setText("Ctrl+{}".format(it.number) if 1 <= it.number <= 5 else "")

    def _hl(self, text: str, q: str) -> str:
        if not q:
            return _esc(text)
        out, pos = [], 0
        for m in re.finditer(re.escape(q), text or "", re.IGNORECASE):
            out.append(_esc(text[pos:m.start()]))
            out.append("<span style='background:{}; color:{}; font-weight:600'>{}</span>".format(
                self.tok("accent_soft"), self.tok("accent"), _esc(m.group(0))))
            pos = m.end()
        out.append(_esc(text[pos:]))
        return "".join(out)

    # ── العرض ────────────────────────────────────────────────────
    def show_matches(self, source: str, matches: List[Match], terms: List[Tuple[str, str]],
                     tm_size: int = -1):
        """تطابقات السطر الحالي (لا تمسّ وضع البحث إن كان المستخدم يبحث)."""
        self._current_source = source or ""
        if self.in_search_mode():
            return
        self._clear_items()
        for m in matches:
            self._paint_item(self._add("tm", m))
        for t in terms:
            self._paint_item(self._add("term", t))
        if self.items:
            self.empty.setVisible(False)
            bits = []
            if matches:
                bits.append("{} من الذاكرة".format(len(matches)))
            if terms:
                bits.append("{} مصطلح".format(len(terms)))
            self.count.setText(" · ".join(bits))
        else:
            self.empty.setVisible(True)
            self.empty.setText(
                "ذاكرة الترجمة فارغة لهذا الزوج من اللغات — تمتلئ تلقائياً مع كل سطر تطبّقه."
                if tm_size == 0 else "لا تطابقات في الذاكرة لهذا السطر (من 50%).")
            self.count.setText("")
        self._fit_items()
        self.area.verticalScrollBar().setValue(0)

    def show_concordance(self, query: str, results: List[Match], total: int):
        self._clear_items()
        for m in results:
            self._paint_item(self._add("conc", m))
        if results:
            self.empty.setVisible(False)
            self.count.setText("{:,} نتيجة".format(total) if total <= len(results)
                               else "أول {:,} من {:,}".format(len(results), total))
        else:
            self.empty.setVisible(True)
            self.empty.setText("لا نتائج لـ «{}» في الذاكرة.".format(query))
            self.count.setText("")
        self._fit_items()
        self.area.verticalScrollBar().setValue(0)

    def start_search(self, text: str = ""):
        if text:
            self.search.setText(text.strip())
        self.search.setFocus()
        self.search.selectAll()
        if self.search.text().strip():
            self._emit_search()

    def _emit_search(self):
        q = self.search.text().strip()
        if q:
            self.search_requested.emit(q, self.scope.currentIndex() == 1)

    def _on_search_text(self, t: str):
        if not t.strip():
            self.search_cleared.emit()

    # ── الأفعال ──────────────────────────────────────────────────
    def activate_number(self, n: int) -> bool:
        if 1 <= n <= len(self.items):
            self._activate(self.items[n - 1])
            return True
        return False

    def _activate(self, it: ResultItem):
        if it.kind == "term":
            self.insert_at_cursor.emit(it.target_text())
        else:
            self.insert_replace.emit(it.target_text())

    def _context_menu(self, it: ResultItem, gpos):
        m = QMenu(self)
        if it.kind == "term":
            m.addAction("إدراج المصطلح عند المؤشر", lambda: self.insert_at_cursor.emit(it.target_text()))
        else:
            m.addAction("إدراج في الترجمة" + ("\tCtrl+{}".format(it.number) if it.number <= 5 else ""),
                        lambda: self.insert_replace.emit(it.target_text()))
        m.addAction("نسخ الترجمة", lambda: QApplication.clipboard().setText(it.target_text()))
        m.addAction("نسخ الأصل", lambda: QApplication.clipboard().setText(it.source_text()))
        m.addSeparator()
        if it.kind == "term":
            m.addAction("فتح القاموس…", self.open_glossary.emit)
        else:
            m.addAction("تعديل الترجمة في الذاكرة…", lambda: self.edit_requested.emit(it.payload))
            m.addAction("حذف من الذاكرة", lambda: self.delete_requested.emit(it.payload))
        m.exec(gpos)

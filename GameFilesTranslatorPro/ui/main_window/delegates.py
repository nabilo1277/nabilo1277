#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Syntax highlighting and inline editing delegates for entry tables."""

import re

from PySide6.QtCore import Qt, QEvent, Signal, QPointF
from PySide6.QtGui import (
    QFont, QColor, QTextOption, QPainter, QTextCharFormat, QSyntaxHighlighter,
    QTextLayout, QFontMetrics, QPalette, QBrush,
)
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QApplication, QFrame, QPlainTextEdit, QStyledItemDelegate,
    QStyle, QStyleOptionViewItem,
)

from utils.errors import swallowed as _swallowed
from utils.inline_edit_helpers import (
    calc_inline_editor_rect,
    from_inline_edit_text,
    inline_tag_diff,
    is_rtl_text,
    to_inline_edit_text,
)
from utils.table_search_sort_helpers import elide_around_match, find_search_match_spans
from .model import column_elide_mode


_ALIGN_CACHE = {}        # int ⇒ Qt.AlignmentFlag (تحويله في كل خلية مكلف)


class SyntaxDelegate(QStyledItemDelegate):
    """
    Delegate يرسم النص بألوان مختلفة حسب نوع المحتوى:
      {variables}  → أصفر ذهبي
      [TAGS]       → أزرق سماوي
      <tags>       → أخضر فاتح
      \\n           → رمادي مائل
      أرقام        → برتقالي
      . , ! ? ،   → رمادي فاتح
      نص عادي      → لون الثيم
    """

    # ألوان الـ Syntax
    CLR_VAR    = QColor("#e5c07b")   # {variable}  → أصفر
    CLR_BRACKET= QColor("#61afef")   # [TAG]       → أزرق
    CLR_TAG    = QColor("#98c379")   # <tag>       → أخضر
    CLR_ESCAPE = QColor("#7f848e")   # \\n          → رمادي
    CLR_NUM    = QColor("#d19a66")   # 123         → برتقالي
    CLR_PUNCT  = QColor("#636d83")   # . , ! ?     → رمادي فاتح
    CLR_TEXT   = QColor("#e0e0e0")   # نص عادي
    CLR_KEY_TEXT  = QColor("#d0d6e0")
    CLR_SEARCH_BG = QColor(245, 158, 11, 110)
    CLR_SEARCH_FG = QColor("#ffffff")

    # أنماط الـ Syntax — مرتبة من الأطول للأقصر
    PATTERNS = [
        (re.compile(r'\{[^}]*\}'),             CLR_VAR),
        (re.compile(r'\[[^\[\]]+\]'),          CLR_BRACKET),
        (re.compile(r'<[^<>]+>'),              CLR_TAG),
        (re.compile(r'%(?:\d+\$)?[-+ 0#]*\d*(?:\.\d+)?[sdifxXcuoeg]|%%'), CLR_VAR),
        (re.compile(r'§[0-9a-fklmnorA-FKLMNOR]'), CLR_TAG),
        (re.compile(r'\\n'),                   CLR_ESCAPE),
        (re.compile(r'\b\d+(?:[.,]\d+)*\b'),  CLR_NUM),
        (re.compile(r'[.،,!?:;…\-–—]'),       CLR_PUNCT),
    ]

    # في وضع «مريح»: سطران ثم قصّ. الارتفاع يبقى ثابتاً لكل الصفوف ⇒ لا إعادة حساب
    # ارتفاع لكل صف (كان resizeRowsToContents على 150 ألف سطر يجمّد الواجهة ثواني).
    WRAP_LINES = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.wrap = False
        self._search_query = ""

    def set_wrap(self, on: bool):
        self.wrap = bool(on)
        self.__dict__.pop("_lc", None)        # التخطيطات المحفوظة بُنيت على وضع آخر

    def set_search_query(self, query: str):
        q = (query or "").strip()
        if q != self._search_query:
            self._search_query = q
            self.__dict__.pop("_lc", None)

    def _build_spans(self, text: str) -> list:
        """يُعيد قائمة (start, end, color) لكل النص."""
        n       = len(text)
        colors  = [self.CLR_TEXT] * n
        covered = [False] * n

        for pat, clr in self.PATTERNS:
            for m in pat.finditer(text):
                s, e = m.start(), m.end()
                if not any(covered[s:e]):
                    for i in range(s, e):
                        colors[i]  = clr
                        covered[i] = True

        # اجمع المتجاورين بنفس اللون
        if not text:
            return []
        spans = []
        cs, cc = 0, colors[0]
        for i in range(1, n):
            if colors[i] != cc:
                spans.append((cs, i, cc))
                cs, cc = i, colors[i]
        spans.append((cs, n, cc))
        return spans

    # ── ذاكرة التخطيط ─────────────────────────────────────────────
    # كان كل رسم يبني الألوان حرفاً حرفاً بـPython ثم يستدعي drawText لكل مقطع
    # (قد يصل إلى 30 مقطعاً للسطر بسبب علامات الترقيم والأرقام) ⇒ بطء التمرير
    # في الملفات الضخمة. الآن: QTextLayout واحد بمدى ألوان لكل خلية، يُشكَّل مرّة
    # ويُحفظ؛ الرسم التالي لنفس النص/العرض/الثيم مجرد نسخ للحروف الجاهزة.
    _LAYOUT_MAX = 3000

    def _layout_cache(self):
        lc = self.__dict__.get("_lc")
        if lc is None or lc[0] is not self.PATTERNS:      # تغيّر الثيم ⇒ ذاكرة جديدة
            lc = (self.PATTERNS, {})
            self.__dict__["_lc"] = lc
        return lc[1]

    def _mono_font(self, size):
        fonts = self.__dict__.setdefault("_mono_fonts", {})
        f = fonts.get(size)
        if f is None:
            f = QFont("Consolas", size)
            f.setStyleHint(QFont.Monospace)
            fonts[size] = f
        return f

    def _make_layout(self, text, font, width, arabic, elide=None):
        fm = QFontMetrics(font)
        wrap = bool(getattr(self, "wrap", False))
        sq = getattr(self, "_search_query", "")
        if not wrap and fm.horizontalAdvance(text) > width:
            elided = fm.elidedText(text, elide if elide is not None else Qt.ElideRight, width)
            if sq and not find_search_match_spans(elided, sq):
                full_spans = find_search_match_spans(text, sq)
                if full_spans:
                    elided = elide_around_match(
                        text, full_spans[0][0], full_spans[0][1], fm.horizontalAdvance, width
                    )
            text = elided
        lay = QTextLayout(text, font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere if wrap
                        else QTextOption.NoWrap)
        if wrap:
            opt.setAlignment(Qt.AlignRight if arabic else Qt.AlignLeft)
        # العربي يُرسم من اليمين لليسار كما في مربع التحرير — الرسم القديم مقطعاً مقطعاً
        # كان يقلب ترتيب الكلمات حول المتغيرات والأرقام وعلامات الترقيم.
        opt.setTextDirection(Qt.RightToLeft if arabic else Qt.LeftToRight)
        lay.setTextOption(opt)
        ranges = []
        for st, en, clr in self._build_spans(text):
            if clr is self.CLR_TEXT:
                continue
            fr = QTextLayout.FormatRange()
            fr.start, fr.length = st, en - st
            cf = QTextCharFormat()
            cf.setForeground(clr)
            fr.format = cf
            ranges.append(fr)
        if sq:
            for st, en in find_search_match_spans(text, sq):
                fr = QTextLayout.FormatRange()
                fr.start, fr.length = st, en - st
                cf = QTextCharFormat()
                cf.setBackground(self.CLR_SEARCH_BG)
                cf.setForeground(self.CLR_SEARCH_FG)
                cf.setFontWeight(QFont.DemiBold)
                fr.format = cf
                ranges.append(fr)
        if ranges:
            lay.setFormats(ranges)
        lay.beginLayout()
        w, lines = 0, 0
        for _ in range(self.WRAP_LINES if wrap else 1):
            line = lay.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width if wrap else 1e6)
            if wrap:
                # بلا setPosition تُرسم كل الأسطر فوق بعضها عند (0,0)
                line.setPosition(QPointF(0, lines * fm.height()))
            w = max(w, line.naturalTextWidth())
            lines += 1
        lay.endLayout()
        return lay, w, fm.ascent(), fm.height() * max(1, lines)

    # ── الرسم السريع ─────────────────────────────────────────────
    # الرسم الافتراضي يسأل النموذج عن 7 أدوار لكل خلية (خط، محاذاة، لون، أيقونة…)
    # وكل سؤال رحلة C++ ⇄ بايثون. نموذج الجدول لا يجيب إلا عن النص والمحاذاة واللون،
    # فنسأله عنها مباشرة ونملأ خيار الرسم بأنفسنا ثم نترك الرسم للنمط كما كان.
    @staticmethod
    def _fast_model(index):
        m = index.model()
        return m if getattr(m, "_FAST_PAINT", False) else None

    def _paint_plain(self, painter, option, index, elide=None, model=None):
        """بديل مطابق لـ QStyledItemDelegate.paint لخلايا النص العادية."""
        m = model or self._fast_model(index)
        if m is None:
            opt = QStyleOptionViewItem(option)
            if elide is not None:
                opt.textElideMode = elide
            QStyledItemDelegate.paint(self, painter, opt, index)
            return
        opt = QStyleOptionViewItem(option)
        opt.index = index
        if elide is not None:
            opt.textElideMode = elide
        align = m.data(index, 7)
        if align is not None:
            al = _ALIGN_CACHE.get(align)
            if al is None:
                al = _ALIGN_CACHE[align] = Qt.AlignmentFlag(int(align))
            opt.displayAlignment = al
        fg = m.data(index, 9)
        if fg is not None:
            pal = QPalette(opt.palette)
            pal.setBrush(QPalette.Text, QBrush(fg))
            opt.palette = pal
        text = m.data(index, 0)
        if text is not None:
            opt.features |= QStyleOptionViewItem.HasDisplay
            opt.text = text if isinstance(text, str) else str(text)
        w = opt.widget
        (w.style() if w is not None else QApplication.style()).drawControl(
            QStyle.CE_ItemViewItem, opt, painter, w)

    def paint(self, painter: QPainter, option, index):
        # فقط عمودا Original (2) و Translation (3) يُرسمان هنا بتلوين الوسوم؛
        # العمود 1 (المفتاح) يُقصّ من الوسط بدل النهاية عبر تمرير الخيار.
        col = index.column()
        m = self._fast_model(index)
        if col not in (2, 3):
            self._paint_plain(painter, option, index, column_elide_mode(col), m)
            return

        text = (m.data(index, 0) if m is not None else index.data(Qt.DisplayRole)) or ""
        if not text:
            self._paint_plain(painter, option, index, None, m)
            return

        # ── رسم الخلفية (تحديد/تمرير/تناوب) ───────────────────────
        if m is None:
            self.initStyleOption(option, index)
        else:
            option.index = index
        style = option.widget.style() if option.widget else None
        if style:
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)

        # ── خط برمجي (Mono) للنصوص اللاتينية/الأكواد فقط — العربي بخط الواجهة ──
        arabic = is_rtl_text(text)
        font = option.font if arabic else self._mono_font(max(9, option.font.pointSize()))
        rect = option.rect.adjusted(4, 1, -4, -1)
        width = max(1, rect.width())
        elide = column_elide_mode(index.column(), arabic)
        wrap = bool(getattr(self, "wrap", False))
        cache = self._layout_cache()
        sq_low = getattr(self, "_search_query", "").lower()
        key = (text, width, arabic, font.key(), getattr(elide, "value", elide), wrap, sq_low)
        hit = cache.get(key)
        if hit is None:
            if len(cache) >= self._LAYOUT_MAX:
                cache.clear()
            hit = cache[key] = self._make_layout(text, font, width, arabic, elide)
        lay, w, ascent, height = hit

        if wrap:
            x = rect.left()            # المحاذاة داخل العرض يتولاها QTextOption
        elif arabic:
            x = rect.right() - min(w, width)
        else:
            x = rect.left()
        y = rect.top() + (rect.height() - height) / 2
        painter.save()
        painter.setClipRect(option.rect)
        painter.setPen(self.CLR_TEXT)
        lay.draw(painter, QPointF(x, y))
        painter.restore()


class KeyHighlightDelegate(SyntaxDelegate):
    """رسام عمود المفتاح (col 1): سلوك Qt الافتراضي عادةً، وتظليل مطابقات البحث عند التصفية."""

    def paint(self, painter: QPainter, option, index):
        sq = getattr(self, "_search_query", "")
        if not sq:
            self._paint_plain(painter, option, index, column_elide_mode(index.column()))
            return
        text = index.data(Qt.DisplayRole) or ""
        if not text:
            self._paint_plain(painter, option, index, column_elide_mode(index.column()))
            return

        self.initStyleOption(option, index)
        style = option.widget.style() if option.widget else None
        if style:
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)

        rect = option.rect.adjusted(6, 1, -6, -1)
        width = max(1, rect.width())
        fm = QFontMetrics(option.font)
        disp = fm.elidedText(text, Qt.ElideMiddle, width) if fm.horizontalAdvance(text) > width else text
        spans = find_search_match_spans(disp, sq)
        if not spans:
            full_spans = find_search_match_spans(text, sq)
            if full_spans:
                disp = elide_around_match(
                    text, full_spans[0][0], full_spans[0][1], fm.horizontalAdvance, width
                )
                spans = find_search_match_spans(disp, sq)

        lay = QTextLayout(disp, option.font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.NoWrap)
        opt.setTextDirection(Qt.LeftToRight)
        lay.setTextOption(opt)
        if spans:
            ranges = []
            for st, en in spans:
                fr = QTextLayout.FormatRange()
                fr.start, fr.length = st, en - st
                cf = QTextCharFormat()
                cf.setBackground(self.CLR_SEARCH_BG)
                cf.setForeground(self.CLR_SEARCH_FG)
                cf.setFontWeight(QFont.DemiBold)
                fr.format = cf
                ranges.append(fr)
            lay.setFormats(ranges)
        lay.beginLayout()
        line = lay.createLine()
        if line.isValid():
            line.setLineWidth(1e6)
        lay.endLayout()
        y = rect.top() + (rect.height() - fm.height()) / 2
        painter.save()
        painter.setClipRect(option.rect)
        fg = index.data(Qt.ForegroundRole)
        painter.setPen(fg if isinstance(fg, QColor) else self.CLR_KEY_TEXT)
        lay.draw(painter, QPointF(rect.left(), y))
        painter.restore()


class GameTextHighlighter(QSyntaxHighlighter):
    """
    تلوين برمجي لصندوقي Original/Translation على اليمين —
    نفس ألوان SyntaxDelegate في الجدول.
    """
    RULES = [
        (re.compile(r'\{[^}]*\}'),            QColor("#e5c07b")),
        (re.compile(r'\[[^\[\]]+\]'),          QColor("#61afef")),
        (re.compile(r'<[^<>]+>'),              QColor("#98c379")),
        (re.compile(r'%(?:\d+\$)?[-+ 0#]*\d*(?:\.\d+)?[sdifxXcuoeg]|%%'), QColor("#e5c07b")),
        (re.compile(r'§[0-9a-fklmnorA-FKLMNOR]'), QColor("#98c379")),
        (re.compile(r'\\n'),                   QColor("#7f848e")),
        (re.compile(r'\b\d+(?:[.,]\d+)*\b'),  QColor("#d19a66")),
    ]

    def highlightBlock(self, text: str):
        for pat, clr in self.RULES:
            fmt = QTextCharFormat()
            fmt.setForeground(clr)
            for m in pat.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


class _InlineTextEdit(QPlainTextEdit):
    """محرر خلايا الجدول المرقّى: متعدد الأسطر، واعي بالاتجاه، يتمدد بارتفاع النص،
    مع حماية الرموز المقفلة وتلوينها مباشرة أثناء الكتابة."""

    def __init__(self, parent=None, source_value: str = "", align_left: bool = False):
        super().__init__(parent)
        self._source_value = source_value
        self._align_left = bool(align_left)
        self._cell_rect = None
        self._warn_active = False
        self._lock_active = False
        self._tag_lock = None
        self._highlighter = None
        self.setObjectName("InlineEditor")
        self.setFrameShape(QFrame.NoFrame)
        self.setTabChangesFocus(False)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.document().setDocumentMargin(2)
        self.setLayoutDirection(Qt.LeftToRight)
        self.textChanged.connect(self._on_text_changed)

    def configure_styles(self, qss: str, lock_active: bool):
        self._lock_active = bool(lock_active)
        self._warn_active = False
        self.setProperty("tagWarn", False)
        self.setStyleSheet(qss)
        self._sync_warning_border()

    def set_cell_rect(self, rect):
        if rect is None:
            self._cell_rect = None
            return
        # Copy integer coordinates immediately: PySide6's option.rect is owned by the
        # stack QStyleOptionViewItem and becomes invalid once updateEditorGeometry returns.
        if isinstance(rect, tuple):
            self._cell_rect = rect
        else:
            self._cell_rect = (int(rect.x()), int(rect.y()), int(rect.width()), int(rect.height()))
        self.fit_to_cell()

    def fit_to_cell(self):
        if self._cell_rect is None:
            return
        cx, cy, cw, ch = self._cell_rect
        vp = self.parentWidget()
        vp_h = vp.height() if vp is not None else 0
        lh = max(14, self.fontMetrics().lineSpacing())
        doc_lines = int(round(self.document().size().height()))
        lines = max(1, doc_lines, self.document().blockCount())
        x, y, w, h = calc_inline_editor_rect(cx, cy, cw, ch, vp_h, lines, lh)
        self.setGeometry(x, y, w, h)
        # Re-check wrapped visual line count once geometry width is set
        wrapped_lines = max(lines, int(round(self.document().size().height())))
        if wrapped_lines != lines:
            x, y, w, h = calc_inline_editor_rect(cx, cy, cw, ch, vp_h, wrapped_lines, lh)
            self.setGeometry(x, y, w, h)

    def _sync_directions(self):
        doc = self.document()
        saved = self.textCursor().position()
        block = doc.begin()
        changed = False
        self.blockSignals(True)
        try:
            while block.isValid():
                rtl = is_rtl_text(block.text())
                want_dir = Qt.RightToLeft if rtl else Qt.LeftToRight
                want_align = (
                    (Qt.AlignmentFlag.AlignRight if rtl and not self._align_left
                     else Qt.AlignmentFlag.AlignLeft)
                    | Qt.AlignmentFlag.AlignAbsolute
                )
                bf = block.blockFormat()
                if bf.layoutDirection() != want_dir or bf.alignment() != want_align:
                    bf.setLayoutDirection(want_dir)
                    bf.setAlignment(want_align)
                    c = self.textCursor()
                    c.setPosition(block.position())
                    c.mergeBlockFormat(bf)
                    changed = True
                block = block.next()
            if changed:
                cur = self.textCursor()
                cur.setPosition(min(saved, max(0, doc.characterCount() - 1)))
                self.setTextCursor(cur)
        finally:
            self.blockSignals(False)

    def _sync_warning_border(self):
        if not self._lock_active:
            return
        txt = self.toPlainText()
        warn = False
        if txt.strip():
            try:
                missing, extra = inline_tag_diff(self._source_value, txt)
                warn = bool(missing or extra)
            except Exception:
                _swallowed()
                warn = False
        if warn != self._warn_active:
            self._warn_active = warn
            self.setProperty("tagWarn", warn)
            st = self.style()
            if st is not None:
                st.unpolish(self)
                st.polish(self)

    def _on_text_changed(self):
        self._sync_directions()
        self.fit_to_cell()
        self._sync_warning_border()

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        tl = self._tag_lock
        if tl is not None and tl.enabled:
            miss = tl.missing()
            if miss:
                menu.addSeparator()
                a1 = menu.addAction(f"إدراج الرمز الناقص التالي ({miss[0]}) — F9")
                a1.triggered.connect(tl.insert_next)
                if len(miss) > 1:
                    a2 = menu.addAction(f"إدراج كل الرموز الناقصة ({len(miss)}) — Ctrl+F9")
                    a2.triggered.connect(tl.insert_all_missing)
        menu.exec(event.globalPos())
        menu.deleteLater()


class InlineEditDelegate(SyntaxDelegate):
    """
    Delegate مرقّى للتعديل المباشر في عمود Translation (col 3):
    - ضغطة مزدوجة أو F2 → محرر متعدد الأسطر يتمدّد مع ارتفاع النص
    - تلوين الرموز والمتغيرات + دعم «الرموز المقفلة» (F9 / Ctrl+F9 / حذف ذرّي)
    - Enter / Ctrl+Enter → يحفظ ويبقي الصف محدّداً
    - Shift+Enter / Alt+Enter → يُدرج سطراً جديداً داخل الخلية
    - Tab / Shift+Tab → يحفظ وينتقل مباشرة إلى الخلية التالية/السابقة للتحرير المتواصل
    - Escape → يلغي التعديل
    """
    committed = Signal(int, str)   # entry_idx, new_text

    def __init__(self, parent, entries, main_window):
        super().__init__(parent)
        self._entries     = entries
        self._mw          = main_window   # للوصول لـ _push_undo, _strip_bidi, etc.

    def _entry_for_index(self, index):
        if self._mw is None:
            return None, {}
        entry_idx = self._mw.entries_model.entry_idx_at(index.row())
        if entry_idx is None or entry_idx < 0 or entry_idx >= len(self._entries):
            return None, {}
        return entry_idx, self._entries[entry_idx]

    def _attach_features(self, editor: _InlineTextEdit, source_value: str):
        qss = (
            "QPlainTextEdit#InlineEditor { background:#1a2840; color:#e6edf3; "
            "border:2px solid #3498db; border-radius:4px; padding:2px 6px; }"
            "QPlainTextEdit#InlineEditor[tagWarn=\"true\"] { border-color:#f59e0b; }"
        )
        editor._highlighter = GameTextHighlighter(editor.document())
        lock_on = bool(
            self._mw is not None
            and hasattr(self._mw, "_locked_tags_on")
            and self._mw._locked_tags_on()
        )
        if lock_on:
            from ui.tag_lock import TagLock
            editor._tag_lock = TagLock(
                editor, to_inline_edit_text(source_value), enabled=True, parent=editor
            )
        editor.configure_styles(qss, lock_on)

    def createEditor(self, parent, option, index):
        """يُنشئ محرراً مضمّناً متعدد الأسطر وواعياً بالرموز والاتجاه."""
        if index.column() != 3:
            return None
        _entry_idx, entry = self._entry_for_index(index)
        source_val = entry.get("value", "") or ""
        align_left = bool(getattr(self._mw, "_trans_align_left", False))
        editor = _InlineTextEdit(parent, source_value=source_val, align_left=align_left)
        editor.setFont(option.font)
        self._attach_features(editor, source_val)
        return editor

    def eventFilter(self, editor, event):
        try:
            if isinstance(editor, _InlineTextEdit) and event.type() == QEvent.KeyPress:
                key = event.key()
                mods = event.modifiers()
                if key == Qt.Key_Escape:
                    self.closeEditor.emit(editor, QAbstractItemDelegate.RevertModelCache)
                    return True
                if key == Qt.Key_Backtab or (key == Qt.Key_Tab and (mods & Qt.ShiftModifier)):
                    self.commitData.emit(editor)
                    self.closeEditor.emit(editor, QAbstractItemDelegate.EditPreviousItem)
                    return True
                if key == Qt.Key_Tab and not (mods & (Qt.ControlModifier | Qt.ShiftModifier)):
                    self.commitData.emit(editor)
                    self.closeEditor.emit(editor, QAbstractItemDelegate.EditNextItem)
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    if mods & (Qt.ShiftModifier | Qt.AltModifier):
                        tl = getattr(editor, "_tag_lock", None)
                        if tl is not None and tl.enabled and editor.textCursor().hasSelection():
                            tl._expand_selection()
                        editor.insertPlainText("\n")
                        return True
                    self.commitData.emit(editor)
                    self.closeEditor.emit(editor, QAbstractItemDelegate.SubmitModelCache)
                    return True
        except RuntimeError:
            _swallowed()
            return False
        return super().eventFilter(editor, event)

    def setEditorData(self, editor, index):
        """يضع النص الحالي في المحرر مع تحويل \\n إلى أسطر حقيقية."""
        if index.column() != 3:
            return
        entry_idx, entry = self._entry_for_index(index)
        if entry_idx is None:
            return
        txt = to_inline_edit_text(entry.get("translated", ""))
        if isinstance(editor, _InlineTextEdit):
            editor.setPlainText(txt)
            editor._sync_directions()
            editor._sync_warning_border()
            editor.selectAll()
            editor.fit_to_cell()
        else:
            editor.setText(txt)
            editor.selectAll()

    def setModelData(self, editor, model, index):
        """يحفظ التعديل في entries مع حماية الرموز والمسافات و\\n."""
        if index.column() != 3:
            return
        entry_idx, entry = self._entry_for_index(index)
        if entry_idx is None:
            return

        raw = editor.toPlainText() if hasattr(editor, "toPlainText") else editor.text()
        strip_fn = getattr(self._mw, "_strip_bidi", None)
        txt, status = from_inline_edit_text(raw, entry.get("value", ""), strip_bidi_fn=strip_fn)

        if txt == (entry.get("translated", "") or "") and (
            (status == "edited" and entry.get("status") == "edited")
            or (status == "..." and not entry.get("translated"))
        ):
            return

        self._mw._push_undo("تعديل في الجدول")
        entry["translated"] = txt
        entry["status"]     = status
        self._mw.entries_model.notify_row_changed(entry_idx)
        self._mw._refresh_counter([entry_idx])
        self._mw._mark_dirty()

        # حدّث Edit Panel اليمين إذا نفس السطر محدد
        self.committed.emit(entry_idx, txt)

    def updateEditorGeometry(self, editor, option, index):
        if isinstance(editor, _InlineTextEdit):
            editor.set_cell_rect(option.rect)
        else:
            editor.setGeometry(option.rect)

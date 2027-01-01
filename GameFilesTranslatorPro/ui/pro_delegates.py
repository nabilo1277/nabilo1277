#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نموذج الجدول والرسامون وخافتات الصيغة الخاصة بواجهة المحترف."""

import math
from PySide6.QtCore import Qt, QSize, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QTextCharFormat, QSyntaxHighlighter, QFontMetrics
from PySide6.QtWidgets import QStyledItemDelegate, QStyle, QApplication, QStyleOptionViewItem
from ui.main_window import EntriesModel, SyntaxDelegate, InlineEditDelegate, KeyHighlightDelegate
from ui import pro_theme as T
from ui.pro_common import STATUS_LABELS, _ThemeState, _ThemedSyntaxMixin, _soft, _syntax_patterns
from utils.inline_edit_helpers import to_inline_edit_text




class ProEntriesModel(EntriesModel):
    """نفس النموذج الافتراضي، بعناوين عربية وألوان هادئة (الحالة تُرسم كشارة)."""

    HEADERS = ["#", "المفتاح", "النص الأصلي", "الترجمة", "الحالة"]
    _R_STKEY = 256 + 50                      # Qt.UserRole + 50: مفتاح الحالة لرسّام الشارة
    _PRO_ROLES = frozenset((0, 3, 7, 8, 9, 256, 256 + 50))
    _theme_cols = (None, None, None)        # (mode, text2, text3) — تُحسب مرّة لكل ثيم

    def _tcols(self):
        tc = self._theme_cols
        if tc[0] != _ThemeState.mode:
            tc = (_ThemeState.mode, _ThemeState.c("text2"), _ThemeState.c("text3"))
            ProEntriesModel._theme_cols = tc
        return tc

    def _status_key(self, index):
        try:
            row = self._all_rows[self._visible[index.row()]]
        except IndexError:
            return None
        eidx = row.get("entry_idx")
        if eidx is None or eidx >= len(self._entries):
            return "skip"
        e = self._entries[eidx]
        if e.get("old_value") or str(e.get("status", "") or "").startswith(("🔶 تغيّر", "⚠️")):
            return "source_changed"
        if str(e.get("status", "") or "").startswith("🔶 متغيّر"):
            return "ph_check"          # النموذج أسقط متغيّراً فأُعيد زرعه — موضعه يحتاج نظرة
        info = self._row_info(eidx, row, e)
        k = info[4]
        if k == "pending" and not (e.get("translated", "") or "").strip():
            # "..." هي أيضاً الحالة الافتراضية لسطر لم يُلمس — لا نعرضه «جارٍ» إلا أثناء الترجمة
            if not getattr(self.parent(), "is_translating", False):
                return "new"
        return k

    def data(self, index, role=Qt.DisplayRole):
        if role.__class__ is not int:
            role = int(role)
        if role not in self._PRO_ROLES or not index.isValid():
            return None
        if role == 8:                        # الخلفية يرسمها الثيم
            return None
        col = index.column()
        if role == 9:
            if col == 0:
                return self._tcols()[2]
            base = super().data(index, role)
            if base is not None and base in (self.COLOR_PREFIX, self.COLOR_SKIP):
                return self._tcols()[2]
            if col == 1:
                return self._tcols()[1]
            return None
        if role == self._R_STKEY:
            return self._status_key(index)
        if col == 4 and role == 0:
            return STATUS_LABELS.get(self._status_key(index) or "new", "")
        return super().data(index, role)




class StatusPillDelegate(QStyledItemDelegate):
    """شارة حالة: نقطة ملوّنة + تسمية عربية قصيرة داخل كبسولة ناعمة.
    تُرسم كل شارة مرّة واحدة لكل (حالة، ثيم، خط، دقة شاشة) في صورة، ثم تُنسخ —
    كان الرسم المنعَّم للكبسولة يتكرر لكل صف في كل إطار تمرير."""

    _pix = {}

    def _pill(self, key, font, dpr):
        ck = (key, _ThemeState.mode, font.key(), dpr)
        pm = self._pix.get(ck)
        if pm is not None:
            return pm
        col = QColor(T.STATUS_COLORS[_ThemeState.mode].get(key, "#888"))
        label = STATUS_LABELS.get(key, "")
        fm = QFontMetrics(font)
        w, h = fm.horizontalAdvance(label) + 26, 20
        pm = QPixmap(int(math.ceil(w * dpr)), int(math.ceil(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(font)
        pill = QRectF(0, 0, w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(_soft(col, 38 if key != "new" else 70))
        p.drawRoundedRect(pill, h / 2, h / 2)
        p.setBrush(col if key != "new" else _ThemeState.c("text3"))
        p.drawEllipse(QPointF(pill.left() + 10, pill.center().y()), 3, 3)
        p.setPen(col if key != "new" else _ThemeState.c("text2"))
        p.drawText(pill.adjusted(17, 0, -5, 0), Qt.AlignVCenter | Qt.AlignHCenter, label)
        p.end()
        if len(self._pix) > 200:
            self._pix.clear()
        self._pix[ck] = pm
        return pm

    def paint(self, painter, option, index):
        m = index.model()
        if getattr(m, "_FAST_PAINT", False) and hasattr(m, "_status_key"):
            # بلا initStyleOption: كان يسأل النموذج عن 7 أدوار لا تُستعمل في رسم الشارة
            opt = option
            opt.index = index
            key = m._status_key(index) or "new"
        else:
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            opt.text = ""
            key = index.data(Qt.UserRole + 50) or "new"
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawPrimitive(QStyle.PE_PanelItemViewItem, opt, painter, opt.widget)

        f = self.__dict__.get("_font")
        if f is None or self.__dict__.get("_font_src") != option.font.key():
            f = QFont(option.font)
            f.setPointSizeF(max(7.5, option.font.pointSizeF() - 1))
            f.setWeight(QFont.DemiBold)
            self.__dict__["_font"], self.__dict__["_font_src"] = f, option.font.key()
        dev = painter.device()
        dpr = dev.devicePixelRatioF() if dev is not None else 1.0
        pm = self._pill(key, f, dpr)
        w, h = pm.width() / dpr, pm.height() / dpr
        r = option.rect
        painter.drawPixmap(QPointF(r.left() + (r.width() - w) / 2, r.top() + (r.height() - h) / 2), pm)

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        return QSize(max(s.width(), 90), s.height())




class ProPlainDelegate(SyntaxDelegate):
    """عمود الرقم (#): نفس مظهر الرسم الافتراضي عبر المسار السريع."""

    def paint(self, painter, option, index):
        self._paint_plain(painter, option, index)


class ProSyntaxDelegate(_ThemedSyntaxMixin, SyntaxDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_mode(_ThemeState.mode)


class ProKeyHighlightDelegate(_ThemedSyntaxMixin, KeyHighlightDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_mode(_ThemeState.mode)




class ProInlineEditDelegate(_ThemedSyntaxMixin, InlineEditDelegate):
    def __init__(self, parent, entries, main_window):
        super().__init__(parent, entries, main_window)
        self._mode = _ThemeState.mode
        self.set_mode(_ThemeState.mode)

    def set_mode(self, mode):
        self._mode = mode
        super().set_mode(mode)

    def _attach_features(self, editor, source_value: str):
        mode = getattr(self, "_mode", _ThemeState.mode)
        tk = T.tok(mode)
        qss = (
            "QPlainTextEdit#InlineEditor {{ background:{bg}; color:{fg}; border:2px solid {ac};"
            " border-radius:6px; padding:2px 6px; }}"
            "QPlainTextEdit#InlineEditor[tagWarn=\"true\"] {{ border-color:{wn}; }}".format(
                bg=tk["bg3"], fg=tk["text"], ac=tk["accent"], wn=tk["warning"]))
        lock_on = bool(
            self._mw is not None
            and hasattr(self._mw, "_locked_tags_on")
            and self._mw._locked_tags_on()
        )
        hl = ProHighlighter(editor.document(), mode)
        hl.set_chips(lock_on)
        editor._highlighter = hl
        if lock_on:
            from ui.tag_lock import TagLock
            editor._tag_lock = TagLock(
                editor, to_inline_edit_text(source_value), enabled=True, parent=editor
            )
        editor.configure_styles(qss, lock_on)




class ProHighlighter(QSyntaxHighlighter):
    """تلوين النص + «الرموز المقفلة» كقطع ملوّنة (chips) عند تفعيلها."""

    def __init__(self, doc, mode="dark"):
        self.chips = False          # رموز مقفلة: خلفية ملوّنة لكل رمز
        self.missing = set()        # في مربع الأصل: رموز غير موجودة في الترجمة
        super().__init__(doc)
        self.set_mode(mode)

    def set_mode(self, mode):
        self._rules = _syntax_patterns(mode)[:-1]
        tk = T.tok(mode)
        self._chip_fg = QColor(tk["violet"])
        self._chip_bg = QColor(tk["violet"])
        self._chip_bg.setAlpha(48)
        self._miss_fg = QColor(tk["warning"])
        self._miss_bg = QColor(tk["warning"])
        self._miss_bg.setAlpha(60)
        self.rehighlight()

    def set_chips(self, on, missing=None):
        on = bool(on)
        missing = set(missing or ()) if on else set()
        if on != self.chips or missing != self.missing:
            self.chips, self.missing = on, missing
            self.rehighlight()

    def highlightBlock(self, text):
        for pat, clr in self._rules:
            fmt = QTextCharFormat()
            fmt.setForeground(clr)
            for m in pat.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)
        if self.chips:
            from translation_engine.inline_tags import find_tags
            for s0, e0 in find_tags(text):
                miss = text[s0:e0] in self.missing
                fmt = QTextCharFormat()
                fmt.setForeground(self._miss_fg if miss else self._chip_fg)
                fmt.setBackground(self._miss_bg if miss else self._chip_bg)
                fmt.setFontWeight(QFont.DemiBold)
                self.setFormat(s0, e0 - s0, fmt)

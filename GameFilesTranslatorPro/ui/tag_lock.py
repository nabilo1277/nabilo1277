#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«الرموز المقفلة» في محرر الترجمة — مثل memoQ / Trados.

يُركَّب على QTextEdit موجود (لا يستبدله):
  • لا يمكن الكتابة داخل رمز: المؤشر يقفز إلى حدّه.
  • Backspace / Delete بجانب رمز يحذفه كاملاً (لا يبقى نصف رمز مثل "{play").
  • تحديد يقطع رمزاً جزئياً يتوسّع ليشمله قبل الحذف أو الاستبدال.
  • F9 يُدرج الرمز الناقص التالي من الأصل، Ctrl+F9 يُدرج كل الناقص.
  • نقرة مزدوجة على رمز في مربع الأصل تُدرجه في الترجمة عند المؤشر.

قابل للإيقاف: set_enabled(False) يعيد المحرر عادياً تماماً.
"""

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QTextCursor

from translation_engine import inline_tags as IT


class TagLock(QObject):
    """قفل الرموز لمحرر ترجمة واحد؛ source_editor مصدر الرموز (مربع الأصل)."""

    tags_changed = Signal()

    def __init__(self, editor, source_editor, enabled=True, parent=None):
        super().__init__(parent or editor)
        self.editor = editor
        self._source_text = source_editor if isinstance(source_editor, str) else None
        self.source_editor = None if isinstance(source_editor, str) else source_editor
        self.enabled = bool(enabled)
        self._last_pos = 0
        self._snapping = False
        self._alive = True
        self._src_viewport = (
            self.source_editor.viewport() if self.source_editor is not None else None
        )
        editor.installEventFilter(self)
        if self._src_viewport is not None:
            self._src_viewport.installEventFilter(self)
        editor.cursorPositionChanged.connect(self._snap)
        import weakref
        ref = weakref.ref(self)

        def _gone(*_):
            obj = ref()
            if obj is not None:
                obj._alive = False
        self._gone = _gone                    # دالة عادية (لا slot) — تعمل حتى بعد حذف كائن Qt
        editor.destroyed.connect(_gone)
        if self.source_editor is not None:
            self.source_editor.destroyed.connect(_gone)

    # ── الحالة ──────────────────────────────────────────────────
    def set_enabled(self, on):
        self.enabled = bool(on)
        self.tags_changed.emit()

    def source_text(self):
        if self._source_text is not None:
            return self._source_text
        return self.source_editor.toPlainText() if self.source_editor is not None else ""

    def target_text(self):
        return self.editor.toPlainText()

    def missing(self):
        return IT.diff_tags(self.source_text(), self.target_text())[0]

    # ── الإدراج ─────────────────────────────────────────────────
    def insert_tag(self, tag):
        if not tag:
            return False
        cur = self.editor.textCursor()
        text = self.target_text()
        if not cur.hasSelection():
            t = IT.tag_inside(text, cur.position())
            if t:
                cur.setPosition(t[1])
        cur.insertText(tag)
        self.editor.setTextCursor(cur)
        self.editor.setFocus()
        return True

    def insert_next(self):
        return self.insert_tag(IT.next_missing(self.source_text(), self.target_text()))

    def insert_all_missing(self):
        src, tgt = self.source_text(), self.target_text()
        new = IT.insert_missing(src, tgt)
        if new == tgt:
            return False
        cur = self.editor.textCursor()
        cur.beginEditBlock()
        cur.select(QTextCursor.Document)
        cur.insertText(new)
        cur.endEditBlock()
        self.editor.setTextCursor(cur)
        return True

    # ── منع الدخول داخل رمز ─────────────────────────────────────
    def _snap(self):
        if self._snapping or not self.enabled or not self._alive:
            return
        cur = self.editor.textCursor()
        pos = cur.position()
        if not cur.hasSelection():
            t = IT.tag_inside(self.target_text(), pos)
            if t:
                s, e = t
                if pos > self._last_pos:
                    dest = e
                elif pos < self._last_pos:
                    dest = s
                else:
                    dest = s if pos - s <= e - pos else e
                self._snapping = True
                cur.setPosition(dest)
                self.editor.setTextCursor(cur)
                self._snapping = False
                pos = dest
        self._last_pos = pos

    def _expand_selection(self):
        cur = self.editor.textCursor()
        if not cur.hasSelection():
            return
        a, b = cur.selectionStart(), cur.selectionEnd()
        na, nb = IT.expand_to_tags(self.target_text(), a, b)
        if (na, nb) != (a, b):
            self._snapping = True
            cur.setPosition(na)
            cur.setPosition(nb, QTextCursor.KeepAnchor)
            self.editor.setTextCursor(cur)
            self._snapping = False

    def _delete_range(self, s, e):
        cur = self.editor.textCursor()
        cur.setPosition(s)
        cur.setPosition(e, QTextCursor.KeepAnchor)
        cur.removeSelectedText()
        self.editor.setTextCursor(cur)

    # ── الأحداث ─────────────────────────────────────────────────
    def eventFilter(self, obj, ev):
        if not (self.enabled and self._alive):
            return False
        try:
            return self._filter(obj, ev)
        except RuntimeError:                 # كائن Qt حُذف أثناء الإغلاق
            self._alive = False
            return False

    def _filter(self, obj, ev):
        if self._src_viewport is not None and obj is self._src_viewport:
            if ev.type() == QEvent.MouseButtonDblClick and self.editor.isEnabled():
                c = self.source_editor.cursorForPosition(ev.position().toPoint())
                t = IT.tag_starting_at(self.source_text(), c.position()) or \
                    IT.tag_ending_at(self.source_text(), c.position())
                if t:
                    self.insert_tag(self.source_text()[t[0]:t[1]])
                    return True
            return False
        if obj is not self.editor or ev.type() != QEvent.KeyPress:
            return False

        key, mods = ev.key(), ev.modifiers()
        if key == Qt.Key_F9:
            if mods & Qt.ControlModifier:
                self.insert_all_missing()
            else:
                self.insert_next()
            return True

        cur = self.editor.textCursor()
        editing = (key in (Qt.Key_Backspace, Qt.Key_Delete)
                   or ev.matches(QKeySequence.Cut) or ev.matches(QKeySequence.Paste)
                   or (ev.text() and ev.text().isprintable()
                       and not (mods & (Qt.ControlModifier | Qt.AltModifier))))
        if not editing:
            return False
        if cur.hasSelection():
            self._expand_selection()
            return False

        text, pos = self.target_text(), cur.position()
        if key == Qt.Key_Backspace:
            t = IT.tag_ending_at(text, pos)
            if t and t[1] == pos or (t and IT.tag_inside(text, pos)):
                self._delete_range(*t)
                return True
            return False
        if key == Qt.Key_Delete:
            t = IT.tag_starting_at(text, pos)
            if t and (t[0] == pos or IT.tag_inside(text, pos)):
                self._delete_range(*t)
                return True
            return False
        t = IT.tag_inside(text, pos)                 # كتابة/لصق داخل رمز ← بعده
        if t:
            self._snapping = True
            cur.setPosition(t[1])
            self.editor.setTextCursor(cur)
            self._snapping = False
        return False

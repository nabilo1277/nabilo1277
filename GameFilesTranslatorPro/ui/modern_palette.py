#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
لوحة الأوامر (Ctrl+K) + تأثير الوميض — منقولة من `ui/modern.py` (1180 سطراً).

نقل بنيوي بلا تغيير سلوك: `ui.modern` تعيد تصدير `CommandPalette` و`flash_widget`
كما كانت، فكل الواردات القديمة تعمل.
"""

from utils.errors import swallowed as _swallowed

import weakref

from PySide6.QtCore import QEvent, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QGraphicsDropShadowEffect, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QVBoxLayout,
)

class CommandPalette(QDialog):
    """بحث فوري في كل أوامر القوائم. ↑↓ للتنقل، Enter للتنفيذ، Esc للإغلاق."""

    def __init__(self, window, mode="dark"):
        super().__init__(window, Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self._actions = []
        dark = mode == "dark"
        bg, bd, fg, mut = ("#1a1e28", "#353c4f", "#e8ebf2", "#7b869c") if dark else ("#ffffff", "#c5cad9", "#1f2430", "#7a8296")
        sel = "#25508f" if dark else "#dbe7ff"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        box = QFrame()
        box.setObjectName("palette")
        box.setStyleSheet(f"QFrame#palette {{ background:{bg}; border:1px solid {bd}; border-radius:14px; }}")
        sh = QGraphicsDropShadowEffect(box)
        sh.setBlurRadius(40)
        sh.setOffset(0, 8)
        sh.setColor(QColor(0, 0, 0, 160))
        box.setGraphicsEffect(sh)
        outer.addWidget(box)

        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("🔎  ابحث عن أي أمر…  (مثال: save, glossary, theme)")
        self.edit.setStyleSheet(
            f"background:transparent; border:none; border-bottom:1px solid {bd}; border-radius:0;"
            f" color:{fg}; font-size:13pt; padding:8px 6px;")
        lay.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setStyleSheet(
            f"QListWidget {{ background:transparent; border:none; color:{fg}; font-size:10.5pt; }}"
            f"QListWidget::item {{ padding:8px 10px; border-radius:8px; }}"
            f"QListWidget::item:selected {{ background:{sel}; color:{fg}; }}")
        lay.addWidget(self.list)
        foot = QLabel("↑↓ تنقل   ·   Enter تنفيذ   ·   Esc إغلاق")
        foot.setStyleSheet(f"color:{mut}; font-size:8.5pt; background:transparent; border:none;")
        foot.setAlignment(Qt.AlignCenter)
        lay.addWidget(foot)

        self.resize(560, 440)
        self.edit.textChanged.connect(self._filter)
        self.list.itemActivated.connect(self._run)
        self.list.itemClicked.connect(self._run)
        self.edit.installEventFilter(self)

        self._collect(window.menuBar())
        self._filter("")
        # ظهور متدرّج
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(140)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)

    def _collect(self, menubar):
        from PySide6.QtWidgets import QMenu as _QMenu

        def walk(menu, path):
            subs = menu.findChildren(_QMenu, options=Qt.FindDirectChildrenOnly)
            sub_by_title = {}
            for s in subs:
                sub_by_title.setdefault(s.title(), []).append(s)
            for act in menu.actions():
                if act.isSeparator():
                    continue
                t = act.text()
                if t in sub_by_title and sub_by_title[t]:
                    sub = sub_by_title[t].pop(0)
                    walk(sub, path + [t.replace("&", "")])
                elif t.strip():
                    self._actions.append((" › ".join(path), act))

        for m in menubar.findChildren(_QMenu, options=Qt.FindDirectChildrenOnly):
            walk(m, [m.title().replace("&", "")])

    def _filter(self, text):
        self.list.clear()
        words = text.lower().split()
        for path, act in self._actions:
            label = act.text().replace("&", "").replace("…", "")
            hay = f"{path} {label}".lower()
            if all(w in hay for w in words):
                sc = act.shortcut().toString() if not act.shortcut().isEmpty() else ""
                it = QListWidgetItem(label)
                it.setToolTip(path)
                it.setData(Qt.UserRole, act)
                it.setText(f"{label}        —  {path.rsplit(' › ', 1)[0]}" + (f"     [{sc}]" if sc else ""))
                if not act.isEnabled():
                    it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
                self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _run(self, item):
        act = item.data(Qt.UserRole)
        self.accept()
        if act is not None and act.isEnabled():
            act_ref = weakref.ref(act)

            def _trigger(ref=act_ref):
                a = ref()
                if a is not None:
                    try:
                        if a.isEnabled():
                            a.trigger()
                    except RuntimeError:
                        _swallowed()

            QTimer.singleShot(60, _trigger)

    def eventFilter(self, obj, ev):
        try:
            if obj is self.edit and ev.type() == QEvent.KeyPress:
                k = ev.key()
                if k in (Qt.Key_Down, Qt.Key_Up):
                    n = self.list.count()
                    if n:
                        r = (self.list.currentRow() + (1 if k == Qt.Key_Down else -1)) % n
                        self.list.setCurrentRow(r)
                    return True
                if k in (Qt.Key_Return, Qt.Key_Enter):
                    it = self.list.currentItem()
                    if it:
                        self._run(it)
                    return True
        except RuntimeError:
            _swallowed()
        return super().eventFilter(obj, ev)

    def showEvent(self, e):
        p = self.parent()
        if p:
            g = p.geometry()
            self.move(g.center().x() - self.width() // 2, g.top() + 90)
        self.edit.setFocus()
        self._fade.start()
        super().showEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        # النقر خارج الصندوق يغلق اللوحة
        if not self.childAt(e.position().toPoint()):
            self.reject()


# ══════════════════════════════════════════════════════════════════
#  وميض حدّ مربع النص (تأكيد الحفظ/التطبيق)
# ══════════════════════════════════════════════════════════════════

def flash_widget(widget, color="#34d399", ms=550):
    """يُظهر توهجاً أخضر سريعاً حول الودجت للتأكيد على نجاح العملية."""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setOffset(0, 0)
    eff.setColor(QColor(color))
    eff.setBlurRadius(0)
    widget.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"blurRadius", eff)
    a.setDuration(ms)
    a.setKeyValueAt(0, 0)
    a.setKeyValueAt(0.35, 26)
    a.setKeyValueAt(1, 0)
    a.finished.connect(lambda: widget.setGraphicsEffect(None))
    a.start()
    return a

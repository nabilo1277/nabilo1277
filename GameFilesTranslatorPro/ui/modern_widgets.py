#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عناصر الثيم والإشعارات وشاشة الترحيب — منقولة من `ui/modern.py` (1180 سطراً).

نقل بنيوي بلا تغيير سلوك: `ui.modern` تعيد تصدير كل الأسماء كما كانت،
فكل الواردات القديمة (`from ui.modern import ToastManager` …) تعمل بلا تعديل.
"""

from utils.errors import swallowed as _swallowed

import weakref

from PySide6.QtCore import (
    Qt, QObject, QEvent, QPropertyAnimation, QEasingCurve, QTimer, QPoint, Property,
    QParallelAnimationGroup, QRectF,
)
from PySide6.QtGui import QColor, QPainter, QLinearGradient, QBrush, QPen, QPainterPath
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QProgressBar, QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect, QVBoxLayout, QHBoxLayout, QFrame,
)

# ══════════════════════════════════════════════════════════════════
#  ألوان التمييز (يستوردها `ui.modern` أيضاً)
# ══════════════════════════════════════════════════════════════════
ACCENT = {"dark": "#7aa2ff", "light": "#2f6fe0"}
ACCENT2 = {"dark": "#a78bfa", "light": "#7c3aed"}

class _Themed:
    """مكوّن مساعد: ودجتس تعرف وضع الثيم الحالي."""
    def set_mode(self, mode):
        self._mode = mode
        self.update()


# ══════════════════════════════════════════════════════════════════
#  شريط تقدم متحرك
# ══════════════════════════════════════════════════════════════════

class AnimatedProgressBar(QProgressBar, _Themed):
    """يتحرك بسلاسة نحو القيمة الجديدة، مع تدرج لوني ولمعان متحرك أثناء العمل."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "dark"
        self._shown = 0.0
        self._shimmer = 0.0
        self._busy = False
        self._anim = QPropertyAnimation(self, b"shown", self)
        self._anim.setDuration(380)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self.setTextVisible(False)

    # خاصية متحركة
    def _get_shown(self):
        return self._shown

    def _set_shown(self, v):
        self._shown = v
        self.update()

    shown = Property(float, _get_shown, _set_shown)

    def setValue(self, v):
        super().setValue(v)
        self._anim.stop()
        self._anim.setStartValue(self._shown)
        self._anim.setEndValue(float(v))
        self._anim.start()
        busy = 0 < v < 100
        if busy != self._busy:
            self._busy = busy
            self._timer.start() if busy else self._timer.stop()
            self.update()

    def _tick(self):
        self._shimmer = (self._shimmer + 0.025) % 1.4
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = r.height() / 2
        dark = self._mode == "dark"
        p.setPen(QPen(QColor("#2a3040" if dark else "#d0d5e2"), 1))
        p.setBrush(QColor("#121620" if dark else "#e6e9f2"))
        p.drawRoundedRect(r, radius, radius)

        span = (self.maximum() - self.minimum()) or 1
        frac = max(0.0, min(1.0, (self._shown - self.minimum()) / span))
        if frac > 0:
            w = max(r.height(), r.width() * frac)
            fill = QRectF(r.left(), r.top(), w, r.height())
            g = QLinearGradient(fill.topLeft(), fill.topRight())
            g.setColorAt(0, QColor(ACCENT[self._mode]))
            g.setColorAt(1, QColor("#34d399" if frac >= 0.999 else ACCENT2[self._mode]))
            path = QPainterPath()
            path.addRoundedRect(fill, radius, radius)
            p.setClipPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawRect(fill)
            if self._busy:
                sx = fill.left() + (self._shimmer - 0.2) * fill.width()
                sg = QLinearGradient(sx, 0, sx + 70, 0)
                sg.setColorAt(0, QColor(255, 255, 255, 0))
                sg.setColorAt(0.5, QColor(255, 255, 255, 80))
                sg.setColorAt(1, QColor(255, 255, 255, 0))
                p.setBrush(QBrush(sg))
                p.drawRect(fill)
            p.setClipping(False)
        p.setPen(QColor("#ffffff" if dark else "#1f2430") if frac > 0.5 else QColor("#9aa3b8"))
        f = p.font()
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, f"{int(round(frac * 100))}%")


# ══════════════════════════════════════════════════════════════════
#  توهج الأزرار عند التمرير
# ══════════════════════════════════════════════════════════════════


class _Toast(QFrame):
    ICONS = {"success": "✔", "info": "ℹ", "warn": "⚠", "error": "✖"}
    COLORS = {"success": "#34d399", "info": "#7aa2ff", "warn": "#fbbf24", "error": "#f87171"}

    def __init__(self, parent, text, kind, mode):
        super().__init__(parent)
        self._kind = kind
        c = self.COLORS.get(kind, self.COLORS["info"])
        self.setObjectName("toast")
        self.setAttribute(Qt.WA_StyledBackground, True)   # خلفية معتمة بدل الشفافة الافتراضية
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 14, 9)
        lay.setSpacing(10)
        self._ic = QLabel(self.ICONS.get(kind, "ℹ"))
        self._ic.setStyleSheet(f"color:{c}; font-size:13pt; font-weight:bold; background:transparent; border:none;")
        lay.addWidget(self._ic)
        self._lb = QLabel(text)
        self._lb.setWordWrap(True)
        self._lb.setMaximumWidth(380)
        self._lb.setMinimumWidth(180)     # يمنع الالتفاف على كلمة واحدة في الإشعارات القصيرة
        lay.addWidget(self._lb, 1)
        self.set_mode(mode)
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(24)
        sh.setOffset(0, 4)
        sh.setColor(QColor(0, 0, 0, 120))
        self.setGraphicsEffect(sh)
        self.setMinimumWidth(260)
        self.adjustSize()

    def set_mode(self, mode):
        c = self.COLORS.get(self._kind, self.COLORS["info"])
        bg, fg, bd = ("#1b2030", "#e8ebf2", "#353c4f") if mode == "dark" else ("#ffffff", "#1f2430", "#c5cad9")
        self.setStyleSheet(
            f"QFrame#toast {{ background:{bg}; border:1px solid {bd}; border-left:4px solid {c};"
            f" border-radius:10px; }} QLabel {{ background:transparent; border:none; color:{fg}; }}")
        self._lb.setStyleSheet(f"color:{fg}; font-size:10pt; background:transparent; border:none;")


class ToastManager(QObject):
    """إشعارات في الزاوية السفلية، تنزلق وتتلاشى تلقائياً. النقر عليها يغلقها."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mode = "dark"
        self._toasts = []
        window.installEventFilter(self)

    def set_mode(self, mode):
        self.mode = mode
        for t in list(self._toasts):
            try:
                t.set_mode(mode)
            except RuntimeError:   # توست محذوف على مستوى C++ — يُنظَّف في _layout لاحقاً
                self._toasts[:] = [x for x in self._toasts if x is not t]

    def show(self, text, kind="info", ms=3200):
        t = _Toast(self.window, text, kind, self.mode)
        t.show()
        t.raise_()
        self._toasts.append(t)
        if len(self._toasts) > 4:
            self._dismiss(self._toasts[0], quick=True)
        self._layout(animate_new=t)
        self_ref = weakref.ref(self)
        t_ref = weakref.ref(t)
        t.mousePressEvent = lambda e, sref=self_ref, tref=t_ref: (
            sref()._dismiss(tref()) if sref() is not None and tref() is not None else None
        )

        def _auto_dismiss(sref=self_ref, tref=t_ref):
            mgr = sref()
            toast = tref()
            if mgr is not None and toast is not None:
                mgr._dismiss(toast)

        QTimer.singleShot(ms, _auto_dismiss)

    _MARGIN_X = 18
    _MARGIN_Y = 40        # فوق شريط الحالة

    def _target_pos(self, t, y_off):
        """
        الركن الأيسر السفلي: الركن الأيمن مشغول بأزرار لوحة التحرير
        (Apply / Translate / Restore / Fix for Game)، وكان الإشعار يغطيها.
        """
        w = self.window
        return QPoint(self._MARGIN_X, w.height() - y_off - t.height() - self._MARGIN_Y)

    def _layout(self, animate_new=None):
        # توست حُذف على مستوى C++ (إغلاق النافذة مثلاً) وبقي غلافه في القائمة:
        # أي لمسة له (height/pos) ترفع RuntimeError — ننظّفه هنا بدل أن تُسقط show()
        alive = []
        for t in self._toasts:
            try:
                t.height()
            except RuntimeError:
                continue
            alive.append(t)
        if len(alive) != len(self._toasts):
            self._toasts[:] = alive
        y = 0
        for t in reversed(self._toasts):
            pos = self._target_pos(t, y)
            prev_anim = getattr(t, "_pos_anim", None)
            if prev_anim is not None:
                try:
                    prev_anim.stop()
                except Exception:
                    _swallowed()
            if t is animate_new:
                t.move(pos - QPoint(60, 0))
                op = QGraphicsOpacityEffect(t)
                t.setGraphicsEffect(op)
                a1 = QPropertyAnimation(t, b"pos", t)
                a1.setStartValue(t.pos())
                a1.setEndValue(pos)
                a1.setDuration(280)
                a1.setEasingCurve(QEasingCurve.OutCubic)
                a2 = QPropertyAnimation(op, b"opacity", t)
                a2.setStartValue(0.0)
                a2.setEndValue(1.0)
                a2.setDuration(280)
                grp = QParallelAnimationGroup(t)
                grp.addAnimation(a1)
                grp.addAnimation(a2)
                grp.finished.connect(lambda tt=t: self._restore_shadow(tt))
                t._pos_anim = grp
                grp.start()
            else:
                t.move(pos)
            y += t.height() + 8

    @staticmethod
    def _restore_shadow(t):
        sh = QGraphicsDropShadowEffect(t)
        sh.setBlurRadius(24)
        sh.setOffset(0, 4)
        sh.setColor(QColor(0, 0, 0, 120))
        t.setGraphicsEffect(sh)

    def _dismiss(self, t, quick=False):
        try:
            # بالهوية لا بالمساواة: مقارنة كائن C++ محذوف قد ترفع RuntimeError
            if not any(x is t for x in self._toasts):
                return
            self._toasts[:] = [x for x in self._toasts if x is not t]
            op = QGraphicsOpacityEffect(t)
            t.setGraphicsEffect(op)
            a = QPropertyAnimation(op, b"opacity", t)
            a.setStartValue(1.0)
            a.setEndValue(0.0)
            a.setDuration(120 if quick else 220)
            a.finished.connect(t.deleteLater)
            t._dismiss_anim = a   # مرجع حيّ على التوست (كـ_pos_anim) وإلا جمعه Python فمات التلاشي
            a.start()
            self._layout()
        except RuntimeError:
            _swallowed()

    def eventFilter(self, obj, ev):
        try:
            if obj is self.window and ev.type() == QEvent.Resize:
                y = 0
                for t in reversed(self._toasts):
                    t.move(self._target_pos(t, y))
                    y += t.height() + 8
        except RuntimeError:
            _swallowed()
        return False


# ══════════════════════════════════════════════════════════════════
#  شاشة الترحيب فوق الجدول + طبقة السحب والإفلات
# ══════════════════════════════════════════════════════════════════

class WelcomeOverlay(QWidget, _Themed):
    """تظهر فوق الجدول عندما لا يوجد ملف مفتوح."""

    def __init__(self, table, on_open, on_folder):
        super().__init__(table.viewport())
        self._mode = "dark"
        self._table = table
        self._t = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(10)

        self.icon = QLabel("🎮")
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet("font-size:54pt; background:transparent; border:none;")
        lay.addWidget(self.icon)

        self.title = QLabel("ابدأ بترجمة ملف لعبتك")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet("font-size:18pt; font-weight:bold; background:transparent; border:none;")
        lay.addWidget(self.title)

        self.hint = QLabel("اسحب الملف وأفلته هنا، أو اضغط الزر بالأسفل")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setStyleSheet("font-size:10pt; color:#8b93a5; background:transparent; border:none;")
        lay.addWidget(self.hint)
        fmts = QLabel("TXT · XML · JSON · CSV · PO · YAML · LUA · RESX · STRINGS · CFG")
        fmts.setLayoutDirection(Qt.LeftToRight)
        fmts.setAlignment(Qt.AlignCenter)
        fmts.setStyleSheet("font-size:9pt; color:#7b869c; background:transparent; border:none;")
        lay.addWidget(fmts)

        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        row.setSpacing(10)
        b1 = QPushButton("📂  فتح ملف")
        b1.setMinimumHeight(38)
        b1.setMinimumWidth(150)
        b1.setStyleSheet("background:#3b78d8; color:#fff; border:none; border-radius:9px;"
                         " font-size:10pt; font-weight:bold; padding:6px 18px;")
        b1.clicked.connect(on_open)
        b2 = QPushButton("🗂  فتح مجلد")
        b2.setMinimumHeight(38)
        b2.setMinimumWidth(150)
        b2.setStyleSheet("border-radius:9px; font-size:10pt; padding:6px 18px;")
        b2.clicked.connect(on_folder)
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)

        tips = QLabel("💡 نصيحة: اضغط Ctrl+K لفتح لوحة الأوامر والوصول لأي أداة بسرعة")
        tips.setAlignment(Qt.AlignCenter)
        tips.setStyleSheet("font-size:9pt; color:#7b869c; background:transparent; border:none; margin-top:14px;")
        lay.addWidget(tips)

        self._btns = (b1, b2)
        # حركة عائمة خفيفة للأيقونة
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._bob)
        table.viewport().installEventFilter(self)
        self._fit()

    def _bob(self):
        import math
        self._t += 0.08
        self.icon.setContentsMargins(0, int(6 + 6 * math.sin(self._t)), 0, int(6 - 6 * math.sin(self._t)))

    def _fit(self):
        self.setGeometry(self._table.viewport().rect())

    def eventFilter(self, obj, ev):
        try:
            tbl = getattr(self, "_table", None)
            if tbl is not None and obj is tbl.viewport() and ev.type() == QEvent.Resize:
                self._fit()
        except RuntimeError:
            _swallowed()
        return False

    def set_mode(self, mode):
        super().set_mode(mode)
        bg = "#121620" if mode == "dark" else "#ffffff"
        fg = "#e8ebf2" if mode == "dark" else "#1f2430"
        self.title.setStyleSheet(f"font-size:18pt; font-weight:bold; color:{fg}; background:transparent; border:none;")
        self._btns[1].setStyleSheet(
            ("background:#232938; color:#e8ebf2; border:1px solid #353c4f;" if mode == "dark"
             else "background:#ffffff; color:#1f2430; border:1px solid #c5cad9;")
            + " border-radius:9px; font-size:10pt; padding:6px 18px;")
        self.setStyleSheet(f"WelcomeOverlay {{ background:{bg}; }}")

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#121620" if self._mode == "dark" else "#ffffff"))
        # إطار منقّط يوحي بمنطقة الإفلات
        pen = QPen(QColor("#2f3750" if self._mode == "dark" else "#c5cad9"), 2, Qt.DashLine)
        p.setPen(pen)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(14, 14, -14, -14), 16, 16)

    def showEvent(self, e):
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)



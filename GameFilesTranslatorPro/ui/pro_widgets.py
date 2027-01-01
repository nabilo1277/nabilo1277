#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الودجتس المخصصة المرسومة يدوياً لواجهة المحترف."""

from utils.errors import swallowed as _swallowed
from PySide6.QtCore import Qt, QEvent, QSize, QRectF, QPointF, QObject, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QFontMetrics, QLinearGradient
from PySide6.QtWidgets import (QWidget, QMenu, QSizePolicy, QAbstractButton, QGraphicsDropShadowEffect,
                               QAbstractItemView, QApplication)
from ui.modern import ToastManager
from ui.pro_icons import pixmap as _pixmap
from ui.pro_common import _ThemeState, _soft




# ══════════════════════════════════════════════════════════════════
#  مكوّنات مرسومة
# ══════════════════════════════════════════════════════════════════

class NavItem(QAbstractButton):
    """عنصر تنقّل في الشريط الجانبي: أيقونة · نص · عدّاد، مع شريط تحديد."""

    def __init__(self, icon_name, text, key=None, accent_key="accent", parent=None, icon_key=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.key = key
        self.accent_key = accent_key
        # لون أيقونة العنصر (بلاطة ملوّنة)؛ الافتراضي لون الأكسنت الخاص به
        self.icon_key = icon_key or accent_key
        self._text = text
        self._count = None
        self._collapsed = False
        self._hover = False
        self.setText(text)
        self.setToolTip(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover, True)

    def set_count(self, n):
        if n != self._count:
            self._count = n
            self.update()

    def set_collapsed(self, on):
        self._collapsed = on
        self.update()

    def sizeHint(self):
        return QSize(200, 34)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 1, -2, -1)
        checked = self.isChecked()
        enabled = self.isEnabled()
        accent = _ThemeState.c(self.accent_key)
        icol = _ThemeState.c(self.icon_key)
        dark = _ThemeState.mode != "light"
        if checked:
            p.setPen(Qt.NoPen)
            p.setBrush(_soft(icol, 30 if dark else 24))
            p.drawRoundedRect(r, 8, 8)
            p.setBrush(icol)
            p.drawRoundedRect(QRectF(r.left(), r.top() + 8, 3, r.height() - 16), 1.5, 1.5)
        elif self._hover and enabled:
            p.setPen(Qt.NoPen)
            p.setBrush(_ThemeState.c("bg3"))
            p.drawRoundedRect(r, 8, 8)

        fg = _ThemeState.c("text") if (checked or self._hover) else _ThemeState.c("text2")
        if not enabled:
            fg = _ThemeState.c("text3")

        # بلاطة الأيقونة: خلفية ناعمة بلون العنصر + أيقونة بلونه الكامل
        if enabled:
            tile_a = (78 if dark else 58) if checked else ((56 if dark else 40) if self._hover else (38 if dark else 26))
            tile_col = _soft(icol, tile_a)
            ic_col = icol
        else:
            # معطّل (لا ملف مفتوح): نفس اللون لكن باهت — لا رمادي مسطّح
            tile_col = _soft(icol, 20 if dark else 16)
            ic_col = icol
        ts = 28 if self._collapsed else 24
        if self._collapsed:
            tile = QRectF(r.center().x() - ts / 2, r.center().y() - ts / 2, ts, ts)
        else:
            tile = QRectF(r.left() + 8, r.center().y() - ts / 2, ts, ts)
        p.setPen(Qt.NoPen)
        p.setBrush(tile_col)
        p.drawRoundedRect(tile, 7, 7)
        isz = 16 if self._collapsed else 15
        pm = _pixmap(self.icon_name, ic_col.name(), isz)
        if not enabled:
            p.setOpacity(0.55)
        p.drawPixmap(int(round(tile.center().x() - isz / 2)), int(round(tile.center().y() - isz / 2)), pm)
        p.setOpacity(1.0)
        if self._collapsed:
            if self._count:
                p.setPen(QPen(_ThemeState.c("bg0"), 1.5))
                p.setBrush(icol)
                p.drawEllipse(QPointF(tile.right() - 1, tile.top() + 1), 3.5, 3.5)
            return

        f = QFont(self.font())
        f.setWeight(QFont.DemiBold if checked else QFont.Medium)
        p.setFont(f)
        p.setPen(fg)
        text_rect = r.adjusted(42, 0, -8, 0)

        if self._count is not None:
            cf = QFont(self.font())
            cf.setPointSizeF(max(7.5, self.font().pointSizeF() - 1.2))
            cf.setWeight(QFont.DemiBold)
            fm = QFontMetrics(cf)
            txt = "{:,}".format(self._count)
            cw = fm.horizontalAdvance(txt) + 14
            crect = QRectF(r.right() - cw - 6, r.center().y() - 9, cw, 18)
            p.setPen(Qt.NoPen)
            if checked:
                p.setBrush(icol)
            else:
                p.setBrush(_ThemeState.c("bg3") if not self._hover else _ThemeState.c("bg4"))
            p.drawRoundedRect(crect, 9, 9)
            p.setFont(cf)
            p.setPen(QColor("#ffffff") if checked else
                     (accent if (self.accent_key != "accent" and self._count) else _ThemeState.c("text2")))
            p.drawText(crect, Qt.AlignCenter, txt)
            text_rect.setRight(crect.left() - 6)
            p.setFont(f)
            p.setPen(fg)

        el = QFontMetrics(f).elidedText(self._text, Qt.ElideRight, int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, "\u202b" + el + "\u202c")




class ProgressRing(QWidget):
    """حلقة تقدّم بنسبة مئوية في المنتصف."""

    def __init__(self, size=64, parent=None):
        super().__init__(parent)
        self._val = 0.0
        self.setFixedSize(size, size)

    def set_value(self, v):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._val) > 1e-4:
            self._val = v
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        track_col = _ThemeState.c("border2") if _ThemeState.mode == "light" else _ThemeState.c("bg4")
        pen = QPen(track_col, 6)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawEllipse(r)
        if self._val > 0:
            col = _ThemeState.c("success") if self._val >= 0.999 else _ThemeState.c("accent")
            pen = QPen(col, 6)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(r, 90 * 16, int(-self._val * 360 * 16))
        f = QFont(self.font())
        f.setPointSizeF(10.5)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(_ThemeState.c("text"))
        p.drawText(self.rect(), Qt.AlignCenter, "{}%".format(int(round(self._val * 100))))




class DropZone(QWidget):
    """منطقة إفلات منقّطة لشاشة البداية (حدّ واضح + توهّج خفيف عند المرور)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self.setAttribute(Qt.WA_Hover, True)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        dark = _ThemeState.mode != "light"
        accent = _ThemeState.c("accent")
        # الخلفية: لون البطاقة + لمسة أكسنت من الأعلى
        p.setPen(Qt.NoPen)
        p.setBrush(_ThemeState.c("bg2"))
        p.drawRoundedRect(r, 18, 18)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        top_a = (34 if dark else 22) if self._hover else (22 if dark else 14)
        g.setColorAt(0.0, _soft(accent, top_a))
        g.setColorAt(0.65, _soft(accent, top_a // 3))
        g.setColorAt(1.0, _soft(accent, 0))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, 18, 18)
        # الحدّ المنقّط
        if self._hover:
            pen = QPen(accent, 2, Qt.CustomDashLine)
        else:
            pen = QPen(_ThemeState.c("drop_line"), 1.7, Qt.CustomDashLine)
        pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 18, 18)




class IconBadge(QWidget):
    """دائرة ناعمة بلون الأكسنت تحمل أيقونة كبيرة."""

    def __init__(self, icon_name, size=72, parent=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = _ThemeState.mode != "light"
        accent = _ThemeState.c("accent")
        rr = QRectF(self.rect())
        # هالة خارجية + دائرة داخلية أوضح
        p.setPen(Qt.NoPen)
        p.setBrush(_soft(accent, 26 if dark else 18))
        p.drawEllipse(rr)
        inner = rr.adjusted(rr.width() * 0.1, rr.height() * 0.1, -rr.width() * 0.1, -rr.height() * 0.1)
        p.setBrush(_soft(accent, 62 if dark else 40))
        p.setPen(QPen(_soft(accent, 120 if dark else 90), 1.2))
        p.drawEllipse(inner)
        s = int(self.width() * 0.4)
        pm = _pixmap(self.icon_name, _ThemeState.t("accent_h" if dark else "accent"), s)
        p.drawPixmap((self.width() - s) // 2, (self.height() - s) // 2, pm)




class ProDropOverlay(QWidget):
    """طبقة تظهر أثناء سحب ملف فوق النافذة."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()
        window.installEventFilter(self)

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Resize and obj is self.parent():
                self.setGeometry(obj.rect())
        except RuntimeError:
            _swallowed()
        return False

    def show_over(self, label=None):
        self.setGeometry(self.parent().rect())
        self.raise_()
        self.show()

    def hide_over(self):
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg = _ThemeState.c("bg0")
        bg.setAlpha(215)
        p.fillRect(self.rect(), bg)
        r = QRectF(self.rect()).adjusted(32, 32, -32, -32)
        pen = QPen(_ThemeState.c("accent"), 2, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(_soft(_ThemeState.c("accent"), 20))
        p.drawRoundedRect(r, 20, 20)
        pm = _pixmap("drop", _ThemeState.t("accent"), 56)
        p.drawPixmap(int(r.center().x() - 28), int(r.center().y() - 64), pm)
        f = QFont(self.font())
        f.setPointSize(16)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(_ThemeState.c("text"))
        p.drawText(r.adjusted(0, 40, 0, 0), Qt.AlignCenter, "أفلت الملف هنا لفتحه")




class _StartGlow(QObject):
    """توهّج أخضر ناعم حول زر «ابدأ الترجمة» حين يكون مفعّلاً، مع نبضة قصيرة
    لحظة جاهزية الملف. تجميلي بحت: لا يغيّر سلوك الزر."""

    PULSES = 3

    def __init__(self, button):
        super().__init__(button)
        self._btn = button
        self._fx = QGraphicsDropShadowEffect(button)
        self._fx.setOffset(0, 0)
        self._fx.setBlurRadius(14)
        button.setGraphicsEffect(self._fx)
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(10.0)
        self._anim.setKeyValueAt(0.5, 30.0)
        self._anim.setEndValue(14.0)
        self._anim.setDuration(900)
        self._anim.setLoopCount(self.PULSES)
        self._anim.setEasingCurve(QEasingCurve.InOutSine)
        self._anim.valueChanged.connect(self._on_value)
        button.installEventFilter(self)
        self.refresh(pulse=False)

    def _on_value(self, v):
        try:
            self._fx.setBlurRadius(float(v))
        except RuntimeError:
            pass

    def refresh(self, pulse=True):
        on = self._btn.isEnabled()
        c = _ThemeState.c("go_glow")
        c.setAlpha((170 if _ThemeState.mode != "light" else 120) if on else 0)
        self._fx.setColor(c)
        if on and pulse:
            self._anim.stop()
            self._anim.start()
        elif not on:
            self._anim.stop()
            self._fx.setBlurRadius(14)

    def eventFilter(self, obj, ev):
        try:
            if obj is self._btn and ev.type() == QEvent.EnabledChange:
                self.refresh(pulse=self._btn.isEnabled())
        except RuntimeError:
            _swallowed()
        return False


class _EnableMirror(QObject):
    """يعكس حالة التفعيل من زر مخفي إلى QAction (للأزرار التي يفعّلها المنطق القديم)."""

    def __init__(self, button, action):
        super().__init__(button)
        self._action = action
        action.setEnabled(button.isEnabled())
        button.installEventFilter(self)

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.EnabledChange:
                self._action.setEnabled(obj.isEnabled())
        except RuntimeError:
            _swallowed()
        return False




class ProToastManager(ToastManager):
    """الإشعارات أسفل بطاقة الجدول (لا فوق الشريط الجانبي ولا فوق لوحة المجلد/الحزمة ولا أزرار لوحة التحرير)."""

    def _target_pos(self, t, y_off):
        from PySide6.QtCore import QPoint
        w = self.window
        side = getattr(w, "_sidebar", None)
        x = (side.width() if side is not None and not side.isHidden() else 0) + 26
        for pname in ("folder_panel", "bundle_panel"):
            pnl = getattr(w, pname, None)
            if pnl is not None and not pnl.isHidden():
                x += max(pnl.width(), pnl.minimumWidth(), 265) + 12
        return QPoint(x, w.height() - y_off - t.height() - 46)




def _unify_inactive_palette(app):
    """يجعل ألوان النافذة غير النشطة مطابقة للنشطة.

    Qt يعيد رسم كل عنصر تختلف لوحة ألوانه بين الحالتين عند كل تبديل للنافذة النشطة
    (نمط ويندوز الافتراضي يختلف فيهما)، فيُعاد رسم النافذة الرئيسية والحوار كاملين
    مع كل نقرة بينهما. ألوان الواجهة تأتي من ورقة الأنماط ولا تعتمد على الحالة.
    """
    from PySide6.QtGui import QPalette
    pal = app.palette()
    if pal.isEqual(QPalette.Active, QPalette.Inactive):
        return False
    for role in QPalette.ColorRole:
        if role == QPalette.NColorRoles:
            continue
        pal.setBrush(QPalette.Inactive, role, pal.brush(QPalette.Active, role))
    app.setPalette(pal)
    return True


class _MenuPolisher(QObject):
    """مرشّح أحداث على مستوى التطبيق:

    • زوايا القوائم المستديرة تحتاج خلفية شفافة للنافذة المنبثقة (وإلا ظهرت زوايا سوداء).
    • الجداول تعيد رسم كل خلاياها عند كل تفعيل/تعطيل للنافذة أو انتقال التركيز بسببه (عبر مندوبي الرسم في
      بايثون)، فيتقطّع سحب النوافذ غير النمطية والتبديل بينها وبين البرنامج. مظهر
      الخلايا لا يعتمد على حالة النافذة، فنحجب الحدث عن مساحة العرض فقط.
    """

    _ACT = (QEvent.WindowActivate, QEvent.WindowDeactivate)
    _FOC = (QEvent.FocusIn, QEvent.FocusOut)
    _POLISH = QEvent.Polish
    _PALETTE = QEvent.ApplicationPaletteChange
    # المرشّح يُستدعى لكل حدث في التطبيق؛ الغالبية الساحقة لا تعنيه فتخرج من أول سطر
    _WANTED = frozenset(_ACT + _FOC + (_POLISH, _PALETTE))

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in self._WANTED:
            return False
        try:
            if t in self._ACT:
                par = obj.parent()
                if isinstance(par, QAbstractItemView) and par.viewport() is obj:
                    return True
            elif t in self._FOC:
                # انتقال التركيز بسبب تبديل النافذة فقط: الجدول يعيد رسم نفسه كاملاً بلا داعٍ
                if (isinstance(obj, QAbstractItemView) and ev.reason() == Qt.ActiveWindowFocusReason
                        and obj.currentIndex().isValid()
                        and obj.state() == QAbstractItemView.NoState):
                    return True
            elif t is self._POLISH:
                if isinstance(obj, QMenu) and not obj.property("_pro_polished"):
                    obj.setProperty("_pro_polished", True)
                    obj.setAttribute(Qt.WA_TranslucentBackground, True)
                    obj.setWindowFlags(obj.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            elif isinstance(obj, QApplication):
                _unify_inactive_palette(obj)
        except RuntimeError:
            _swallowed()
        return False




class _ThemeController:
    """بديل خفيف لـ ThemeManager — يكفي ما يحتاجه الكود القديم (mode)."""

    def __init__(self, window):
        self.window = window
        self.mode = "dark"

    def apply(self, mode):
        self.window._apply_pro_theme(mode)

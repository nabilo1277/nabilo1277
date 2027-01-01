#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عين اللاعب — كيف يظهر السطر في لعبة **لا تدعم العربية**.

نافذة بسيطة عمداً: صورة من اللعبة + النص + نتيجة واحدة (مقروء / لن يُقرأ) مع السبب.

* المحرك المُحاكى: لا يوصل الحروف ولا يعكس الاتجاه — يرسم كل محرف وحده من اليسار.
* النص المعروض هو ما سيُكتب في ملف اللعبة فعلاً: إن كان «إصلاح للعبة عند الحفظ» مفعّلاً
  يُطبَّق نفس الإصلاح الذي يستخدمه البرنامج، وإلا يُعرض النص كما هو في الجدول.
* التشخيص من ``qa/player_eye.py`` (نواة بلا Qt).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QFontMetricsF, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from qa.player_eye import ERROR, OK, WARN, diagnose, render_plan
from utils import game_arabic as GA
from qa.simulate import has_arabic

try:
    from ui import pro_theme as T
    from ui.pro_icons import pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter

# رسائل مختصرة لكل مشكلة (العنوان، الحل) — تشير إلى «العربية للعبة» (Ctrl+Alt+L)
_GA = "«تجهيز العربية للعبة»"
SIMPLE_MESSAGES = {
    "reversed": ("الكلمات معكوسة والحروف مقطّعة",
                 "جهّز السطر من {} أو بالنقر اليميني ← «تجهيز للعبة».".format(_GA)),
    "isolated": ("الحروف مقطّعة غير موصولة",
                 "جهّز السطر من {} أو بالنقر اليميني ← «تجهيز للعبة».".format(_GA)),
    "order": ("ترتيب الكلمات مختلط",
              "أرجعه إلى عربي مقروء ثم جهّزه من {}.".format(_GA)),
    "wrap_order": ("السطر طويل فالتفّ — ستظهر نهاية الجملة في الأعلى",
                   "حدّد «طول السطر» في {} ليُلفّ قبل القلب.".format(_GA)),
    "overflow": ("النص أطول من صندوق الحوار",
                 "اختصر الترجمة أو قلّل «طول السطر» في {}.".format(_GA)),
}

# دقة المشهد الافتراضية وحجم الخط فيها (بكسل)
SCENE_W, SCENE_H = 1920, 1080
FONT_PX = 40


# ══════════════════════════════════════════════════════════════════
#  رسم النص كما يرسمه محرك لا يدعم العربية
# ══════════════════════════════════════════════════════════════════

def _measure(fm, text: str) -> float:
    """عرض السطر كما يقيسه محرك يرسم حرفاً حرفاً."""
    return float(sum(fm.horizontalAdvance(ch) for ch in text))


def _wrap(fm, text: str, max_w: float) -> List[str]:
    """التفاف بعرض فعلي — يحترم \\n ويقسّم الكلمة الأطول من السطر."""
    lines: List[str] = []
    for paragraph in (text or "").split("\n"):
        if not paragraph:
            lines.append("")
            continue
        cur = ""
        for word in paragraph.split(" "):
            cand = (cur + " " + word) if cur else word
            if _measure(fm, cand) <= max_w:
                cur = cand
                continue
            if cur:
                lines.append(cur)
                cur = ""
            if _measure(fm, word) <= max_w:
                cur = word
                continue
            piece = ""
            for ch in word:
                if piece and _measure(fm, piece + ch) > max_w:
                    lines.append(piece)
                    piece = ch
                else:
                    piece += ch
            cur = piece
        lines.append(cur)
    return lines


def _draw_engine_text(painter: QPainter, rect: QRectF, text: str,
                      font: QFont, align_right: bool, ltr_chars: bool = True,
                      wrap: bool = True) -> Tuple[int, int]:
    """يستخدمها حوار «العربية للعبة» — التوقيع ثابت."""
    fm = QFontMetrics(font)
    painter.setFont(font)
    painter.setPen(QColor("#f2f5fa"))
    lines = _wrap(fm, text, rect.width()) if wrap else (text or "").split("\n")
    line_h = fm.height() * 1.08
    max_lines = max(1, int(rect.height() // line_h))
    drawn, clipped = 0, 0
    for i, line in enumerate(lines):
        if i >= max_lines:
            clipped = len(lines) - max_lines
            break
        y = rect.top() + line_h * (i + 0.82)
        if ltr_chars:
            w = _measure(fm, line)
            x = (rect.right() - w) if align_right else rect.left()
            for ch in line:
                painter.drawText(QPointF(x, y), ch)
                x += fm.horizontalAdvance(ch)
        else:
            flags = int(Qt.AlignRight if align_right else Qt.AlignLeft) | int(Qt.AlignVCenter)
            painter.drawText(QRectF(rect.left(), y - fm.ascent(), rect.width(), line_h), flags, line)
        drawn += 1
    return drawn, clipped


class EngineText:
    """تخطيط نص داخل صندوق كما يفعله محرك لا يدعم العربية:
    التفاف من اليسار، وكل محرف يُرسم وحده (فتظهر الحروف المنطقية معزولة).

    كل سطر يبدأ من **اليسار** كما في اللعبة نفسها (كانت المعاينة تحاذي يميناً فلا تطابق اللعبة)."""

    LINE_GAP = 1.14

    def __init__(self, text: str, font: QFont, rect: QRectF, align_right: bool = False):
        self.font, self.rect = font, QRectF(rect)
        self.align_right = bool(align_right)
        self.fm = QFontMetricsF(font)
        self.explicit = (text or "").count("\n") + 1
        self.line_h = self.fm.height() * self.LINE_GAP
        self.max_lines = max(1, int((self.rect.height() + 0.5) // self.line_h))
        self.lines = _wrap(self.fm, text or "", self.rect.width())
        self.widths = [_measure(self.fm, l) for l in self.lines]
        self.count = len(self.lines)
        self.clipped = max(0, self.count - self.max_lines)

    def draw(self, p: QPainter, color: QColor):
        p.save()
        p.setFont(self.font)
        p.setPen(color)
        asc = self.fm.ascent() + (self.line_h - self.fm.height()) / 2
        for i, line in enumerate(self.lines[: self.max_lines]):
            x = (self.rect.right() - self.widths[i]) if self.align_right else self.rect.left()
            y = self.rect.top() + i * self.line_h + asc
            for ch in line:
                p.drawText(QPointF(x, y), ch)
                x += self.fm.horizontalAdvance(ch)
        p.restore()


_PANEL_H = 0.245          # ارتفاع صندوق الحوار العادي (نسبة من الشاشة)
_PANEL_MAX_TOP = 0.08     # أعلى ما يصل إليه الصندوق حين يكبر لنص طويل


def panel_rect(vw: float = SCENE_W, vh: float = SCENE_H, height: float = 0.0) -> QRectF:
    """صندوق الحوار: أسفله ثابت، ويكبر للأعلى إن احتاج النص (`height` بالبكسل)."""
    h = max(vh * _PANEL_H, min(height, vh * (0.95 - _PANEL_MAX_TOP)))
    return QRectF(vw * 0.05, vh * 0.95 - h, vw * 0.90, h)


def text_rect(vw: float = SCENE_W, vh: float = SCENE_H, panel: QRectF = None) -> QRectF:
    """مساحة النص داخل صندوق الحوار — نفس الدالة للرسم وللتشخيص."""
    u = vh / 1080.0
    panel = panel or panel_rect(vw, vh)
    left = panel.left() + vh * _PANEL_H * 0.95          # بعد صورة المتحدث
    return QRectF(left, panel.top() + 38 * u, panel.right() - 40 * u - left, panel.height() - 76 * u)


def fit_dialogue(text: str, font: QFont, vw: float = SCENE_W, vh: float = SCENE_H):
    """يكبّر صندوق الحوار حتى يظهر النص كله (حتى حدّ أعلى الشاشة) ⇒ (الصندوق، التخطيط)."""
    panel = panel_rect(vw, vh)
    et = EngineText(text, font, text_rect(vw, vh, panel))
    if et.clipped:
        u = vh / 1080.0
        panel = panel_rect(vw, vh, et.count * et.line_h + 76 * u + 2)
        et = EngineText(text, font, text_rect(vw, vh, panel))
    return panel, et


# ══════════════════════════════════════════════════════════════════
#  المشهد
# ══════════════════════════════════════════════════════════════════

class GameScene(QWidget):
    """مشهد حوار من لعبة، مرسوم بـQPainter بدقة 1920×1080 ومُصغَّر مع الحفاظ على النسبة."""

    TEXT = QColor("#f4f6fb")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vw, self.vh = SCENE_W, SCENE_H
        self.font = QFont()
        self.font.setPixelSize(FONT_PX)
        self.text = ""
        self.chrome: Callable[[str], str] = lambda s: s
        self.result: Optional[EngineText] = None
        self.panel = panel_rect(self.vw, self.vh)
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # ── صورة حقيقية قابلة للسحب ──
        self.bg_pixmap = None
        self._text_rect_override: Optional[QRectF] = None
        self._dragging = False
        self._drag_offset = QPointF(0, 0)
        self.setMouseTracking(True)

    def set_background_image(self, path: str) -> bool:
        try:
            from PySide6.QtGui import QPixmap
            pm = QPixmap(path)
            if pm.isNull():
                return False
            self.bg_pixmap = pm
            # موضع ابتدائي: نفس صندوق الحوار الافتراضي لكن فوق الصورة
            self._text_rect_override = QRectF(text_rect(self.vw, self.vh, self.panel))
            self.update()
            return True
        except Exception:
            return False

    def clear_background_image(self):
        self.bg_pixmap = None
        self._text_rect_override = None
        self._dragging = False
        self.unsetCursor()
        self.update()

    def _current_text_rect(self) -> QRectF:
        if self.bg_pixmap is not None and self._text_rect_override is not None:
            return QRectF(self._text_rect_override)
        return text_rect(self.vw, self.vh, self.panel)

    def _scene_pos(self, ev) -> QPointF:
        try:
            s = min(self.width() / self.vw, self.height() / self.vh)
            ox = (self.width() - self.vw * s) / 2
            oy = (self.height() - self.vh * s) / 2
            return QPointF((ev.position().x() - ox) / s, (ev.position().y() - oy) / s)
        except Exception:
            return QPointF(ev.position().x(), ev.position().y())

    def mousePressEvent(self, ev):
        if self.bg_pixmap is not None and ev.button() == Qt.LeftButton:
            pos = self._scene_pos(ev)
            # مساحة سحب موسعة: النص + الصندوق
            hit = self._current_text_rect().adjusted(-20, -20, 20, 20)
            if hit.contains(pos) or self.panel.contains(pos):
                self._dragging = True
                self._drag_offset = pos - self._current_text_rect().topLeft()
                self.setCursor(Qt.ClosedHandCursor)
                ev.accept()
                return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._dragging and self.bg_pixmap is not None:
            pos = self._scene_pos(ev)
            new_top_left = pos - self._drag_offset
            # حد داخل المشهد
            r = QRectF(self._current_text_rect())
            r.moveTopLeft(new_top_left)
            # تقييد داخل الشاشة
            r.moveLeft(max(0, min(r.left(), self.vw - r.width())))
            r.moveTop(max(0, min(r.top(), self.vh - r.height())))
            self._text_rect_override = r
            # إعادة تخطيط النص بنفس العرض الجديد
            try:
                self.result = EngineText(self.text, self.font, r)
                # لا نكبر الصندوق في وضع الصورة
            except Exception:
                pass
            self.update()
            ev.accept()
            return
        # تغيير المؤشر عند المرور فوق النص
        if self.bg_pixmap is not None:
            pos = self._scene_pos(ev)
            hit = self._current_text_rect().adjusted(-20, -20, 20, 20)
            if hit.contains(pos):
                self.setCursor(Qt.OpenHandCursor)
            else:
                self.unsetCursor()
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._dragging:
            self._dragging = False
            self.unsetCursor()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def set_text(self, text: str, chrome: Callable[[str], str] = None):
        self.text = text
        if chrome is not None:
            self.chrome = chrome
        if self.bg_pixmap is not None and self._text_rect_override is not None:
            # في وضع الصورة: لا تكبير تلقائي للصندوق، فقط أعد التخطيط بنفس المستطيل المسحوب
            r = QRectF(self._text_rect_override)
            self.result = EngineText(text, self.font, r)
            # احتفظ بالـ panel للرسم كخلفية شفافة حول النص
            self.panel = QRectF(r.adjusted(-40, -30, 40, 30))
        else:
            self.panel, self.result = fit_dialogue(text, self.font, self.vw, self.vh)
        self.update()

    def sizeHint(self):
        return QSize(960, 540)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.fillRect(self.rect(), QColor("#05070b"))
        s = min(self.width() / self.vw, self.height() / self.vh)
        p.translate((self.width() - self.vw * s) / 2, (self.height() - self.vh * s) / 2)
        p.scale(s, s)
        p.setClipRect(QRectF(0, 0, self.vw, self.vh))
        if self.bg_pixmap is not None and not self.bg_pixmap.isNull():
            # صورة حقيقية تغطي المشهد كاملاً (مع الحفاظ على النسبة بالقص)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            # cover: املأ المشهد مع قص الزوائد
            pix = self.bg_pixmap
            # حساب مستطيل المصدر ليغطي vw x vh
            scale = max(self.vw / pix.width(), self.vh / pix.height())
            sw, sh = self.vw / scale, self.vh / scale
            sx = (pix.width() - sw) / 2
            sy = (pix.height() - sh) / 2
            p.drawPixmap(QRectF(0, 0, self.vw, self.vh), pix, QRectF(sx, sy, sw, sh))
            # تظليل خفيف لزيادة تباين النص
            p.fillRect(QRectF(0, 0, self.vw, self.vh), QColor(0, 0, 0, 45))
            # في وضع الصورة لا نرسم السماء/HUD، فقط الصندوق والنص
            self._dialogue(p, self.vw, self.vh)
            # إطار سحب منقط عند التمرير
            if self.underMouse():
                pen = QPen(QColor(255, 255, 255, 90), 2, Qt.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(self._current_text_rect().adjusted(-8, -8, 8, 8), 10, 10)
        else:
            self._background(p, self.vw, self.vh)
            self._hud(p)
            self._dialogue(p, self.vw, self.vh)
        p.end()

    def _u(self) -> float:
        return self.vh / 1080.0

    def _small_text(self, p, text, rect, px, color=None, bold=False):
        f = QFont(self.font)
        f.setPixelSize(int(px))
        f.setBold(bold)
        et = EngineText(self.chrome(text), f, rect)
        et.rect = QRectF(rect.left(), rect.center().y() - et.line_h / 2, rect.width(), et.line_h)
        et.draw(p, color or self.TEXT)

    def _background(self, p: QPainter, w: float, h: float):
        import math
        horizon = h * 0.60
        sky = QLinearGradient(0, 0, 0, horizon)
        sky.setColorAt(0.0, QColor("#0a1020"))
        sky.setColorAt(0.6, QColor("#1b2a46"))
        sky.setColorAt(1.0, QColor("#3d4f73"))
        p.fillRect(QRectF(0, 0, w, horizon), sky)
        p.setPen(Qt.NoPen)
        for i in range(70):
            x = ((i * 7919) % 1000) / 1000.0 * w
            y = ((i * 6151) % 1000) / 1000.0 * horizon * 0.7
            r = (0.8 + ((i * 31) % 10) / 8.0) * self._u()
            p.setBrush(QColor(225, 235, 255, 50 + (i * 47) % 140))
            p.drawEllipse(QPointF(x, y), r, r)
        mx, my, mr = w * 0.78, horizon * 0.32, h * 0.05
        halo = QRadialGradient(QPointF(mx, my), mr * 5)
        halo.setColorAt(0, QColor(255, 220, 170, 60))
        halo.setColorAt(1, QColor(255, 220, 170, 0))
        p.setBrush(halo)
        p.drawEllipse(QPointF(mx, my), mr * 5, mr * 5)
        p.setBrush(QColor("#f6e7cf"))
        p.drawEllipse(QPointF(mx, my), mr, mr)

        def ridge(base, amp, color, seed, k):
            path = QPainterPath()
            path.moveTo(0, h)
            for i in range(91):
                x = w * i / 90
                y = base - (math.sin(i / 90 * math.pi * amp + seed) * h * k
                            + math.sin(i / 90 * math.pi * amp * 3.1 + seed * 2) * h * k * 0.35)
                path.lineTo(x, y)
            path.lineTo(w, h)
            path.closeSubpath()
            p.setBrush(QColor(color))
            p.drawPath(path)

        ridge(horizon * 0.98, 1.6, "#24314d", 0.4, 0.07)
        ridge(horizon * 1.03, 2.3, "#18233a", 2.1, 0.05)
        ground = QLinearGradient(0, horizon, 0, h)
        ground.setColorAt(0, QColor("#141d30"))
        ground.setColorAt(1, QColor("#070a12"))
        p.fillRect(QRectF(0, horizon * 1.03, w, h), ground)
        vig = QRadialGradient(QPointF(w / 2, h * 0.45), max(w, h) * 0.75)
        vig.setColorAt(0.55, QColor(0, 0, 0, 0))
        vig.setColorAt(1.0, QColor(0, 0, 0, 170))
        p.fillRect(QRectF(0, 0, w, h), vig)

    def _hud(self, p: QPainter):
        u = self._u()
        x, y, bw, bh = 48 * u, 44 * u, 360 * u, 16 * u
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(QRectF(x - 14 * u, y - 14 * u, bw + 28 * u, 74 * u), 12 * u, 12 * u)
        for i, (bg, fg, frac) in enumerate((("#5b1720", "#ef4444", 0.78), ("#16305e", "#3b82f6", 0.55))):
            r = QRectF(x, y + i * 26 * u, bw, bh)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(r, bh / 2, bh / 2)
            p.setBrush(QColor(fg))
            p.drawRoundedRect(QRectF(r.left(), r.top(), r.width() * frac, bh), bh / 2, bh / 2)

    def _dialogue(self, p: QPainter, w: float, h: float):
        u = self._u()
        panel = self.panel
        p.setPen(QPen(QColor(150, 180, 230, 90), 2 * u))
        p.setBrush(QColor(9, 14, 26, 215))
        p.drawRoundedRect(panel, 18 * u, 18 * u)
        # صورة المتحدث (بحجمها العادي أعلى الصندوق، ولو كبر الصندوق)
        base_h = h * _PANEL_H
        d = base_h * 0.70
        por = QRectF(panel.left() + base_h * 0.15, panel.top() + (base_h - d) / 2, d, d)
        g = QLinearGradient(por.topLeft(), por.bottomRight())
        g.setColorAt(0, QColor("#2a3b5f"))
        g.setColorAt(1, QColor("#16213a"))
        p.setPen(QPen(QColor("#6d8fc4"), 3 * u))
        p.setBrush(g)
        p.drawRoundedRect(por, 16 * u, 16 * u)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4a628f"))
        p.drawEllipse(QRectF(por.center().x() - d * 0.17, por.top() + d * 0.18, d * 0.34, d * 0.34))
        p.drawRoundedRect(QRectF(por.center().x() - d * 0.30, por.top() + d * 0.58, d * 0.60, d * 0.36),
                          d * 0.16, d * 0.16)
        # اسم المتحدث
        nr = QRectF(panel.left() + base_h * 0.15, panel.top() - 30 * u, 260 * u, 56 * u)
        p.setPen(QPen(QColor(150, 180, 230, 120), 2 * u))
        p.setBrush(QColor("#17243f"))
        p.drawRoundedRect(nr, 12 * u, 12 * u)
        self._small_text(p, "الحارس", nr.adjusted(20 * u, 0, -20 * u, 0), 30 * u,
                         QColor("#fcd34d"), bold=True)
        if self.result is not None:
            self.result.draw(p, self.TEXT)


# ══════════════════════════════════════════════════════════════════
#  الحوار
# ══════════════════════════════════════════════════════════════════

class PlayerEyeDialog(QDialog):
    """معاينة اللاعب — صورة من اللعبة + النص + نتيجة واحدة."""

    def __init__(self, parent=None, entries=None, current_index: int = -1,
                 mode: str = "", title_text: str = ""):
        super().__init__(parent)
        self.entries = list(entries or [])
        self.current_index = current_index if 0 <= current_index < len(self.entries) else -1
        self._win = self._find_main_window(parent)
        self._mode = self._theme_mode()
        self.severity = OK
        self.reason = ""

        self.setWindowTitle("معاينة اللاعب")
        self.setLayoutDirection(Qt.LeftToRight)
        self.resize(1000, 760)
        self.setMinimumSize(760, 600)
        self._apply_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        # الرأس
        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            ic = QLabel()
            ic.setPixmap(_pixmap("eye", self._tok("accent", "#4f8cff"), 24))
            head.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        title = QLabel("معاينة اللاعب")
        title.setObjectName("PanelTitle")
        title.setStyleSheet("font-size:14pt;")
        title.setAlignment(_LEFT)
        sub = QLabel("هكذا يظهر السطر في لعبة لا تدعم العربية.")
        sub.setObjectName("Muted")
        sub.setAlignment(_LEFT)
        col.addWidget(title)
        col.addWidget(sub)
        head.addLayout(col)
        head.addStretch()
        root.addLayout(head)

        # المشهد
        frame = QFrame()
        frame.setObjectName("SceneFrame")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(0, 0, 0, 0)
        self.scene = GameScene()
        fl.addWidget(self.scene)
        root.addWidget(frame, 1)

        # النتيجة
        self.result_bar = QFrame()
        self.result_bar.setObjectName("ResultBar")
        rb = QHBoxLayout(self.result_bar)
        rb.setContentsMargins(14, 10, 14, 10)
        rb.setSpacing(12)
        self.ic_result = QLabel()
        self.ic_result.setFixedSize(28, 28)
        rb.addWidget(self.ic_result, 0, Qt.AlignTop)
        rcol = QVBoxLayout()
        rcol.setSpacing(2)
        self.lbl_result = QLabel("—")
        self.lbl_result.setAlignment(_LEFT)
        self.lbl_result.setStyleSheet("font-size:12pt; font-weight:700;")
        self.lbl_reason = QLabel("")
        self.lbl_reason.setObjectName("Muted2")
        self.lbl_reason.setAlignment(_LEFT)
        self.lbl_reason.setWordWrap(True)
        rcol.addWidget(self.lbl_result)
        rcol.addWidget(self.lbl_reason)
        rb.addLayout(rcol, 1)
        root.addWidget(self.result_bar)

        # النص
        lab = QLabel("النص")
        lab.setObjectName("FieldLabel")
        lab.setAlignment(_LEFT)
        root.addWidget(lab)
        self.ed_text = QPlainTextEdit()
        self.ed_text.setFixedHeight(104)
        self.ed_text.setPlaceholderText("اكتب نصاً لتراه كما يراه اللاعب…")
        root.addWidget(self.ed_text)

        # ── شريط الصورة الحقيقية ──
        img_bar = QHBoxLayout()
        img_bar.setSpacing(8)
        self.btn_load_image = QPushButton("📷 رفع صورة من اللعبة")
        self.btn_load_image.setProperty("variant", "ghost")
        self.btn_load_image.setFixedHeight(32)
        self.btn_load_image.setToolTip("اختر لقطة شاشة للحوار من لعبتك — النص سيظهر فوقها قابل للسحب")
        self.btn_load_image.clicked.connect(self._on_load_image)
        self.btn_reset_pos = QPushButton("↺ إعادة الموضع")
        self.btn_reset_pos.setProperty("variant", "ghost")
        self.btn_reset_pos.setFixedHeight(32)
        self.btn_reset_pos.setToolTip("أعد النص إلى مكانه الافتراضي فوق الصورة")
        self.btn_reset_pos.clicked.connect(self._on_reset_pos)
        self.btn_reset_pos.setVisible(False)
        self.btn_clear_image = QPushButton("🗑 مسح الصورة")
        self.btn_clear_image.setProperty("variant", "ghost")
        self.btn_clear_image.setFixedHeight(32)
        self.btn_clear_image.clicked.connect(self._on_clear_image)
        self.btn_clear_image.setVisible(False)
        self.lbl_image_name = QLabel("")
        self.lbl_image_name.setObjectName("Muted")
        self.lbl_image_name.setAlignment(_LEFT)
        img_bar.addWidget(self.btn_load_image)
        img_bar.addWidget(self.btn_reset_pos)
        img_bar.addWidget(self.btn_clear_image)
        img_bar.addWidget(self.lbl_image_name, 1)
        root.addLayout(img_bar)

        foot = QHBoxLayout()
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("Muted")
        self.lbl_note.setAlignment(_LEFT)
        foot.addWidget(self.lbl_note, 1)
        self.btn_close = QPushButton("إغلاق")
        self.btn_close.setProperty("variant", "ghost")
        self.btn_close.setFixedSize(110, 34)
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self.refresh)
        self.ed_text.textChanged.connect(self._timer.start)

        if title_text:
            text = title_text
        elif self.current_index >= 0:
            e = self.entries[self.current_index]
            text = (e.get("translated") or "").strip() or (e.get("value") or "")
        else:
            text = "مرحباً أيها المسافر! القرية تحتاج مساعدتك."
        self.ed_text.setPlainText(text)
        self.refresh()

    # ── بيئة ─────────────────────────────────────────────────────
    @staticmethod
    def _find_main_window(w):
        while w is not None:
            if hasattr(w, "entries_model") and hasattr(w, "config"):
                return w
            w = w.parent() if hasattr(w, "parent") else None
        return None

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
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(T.tok(self._mode))) + """
                QFrame#SceneFrame { background: #05070b; border: 1px solid %s; border-radius: 12px; }
            """ % self._tok("border"))
        except Exception:
            _swallowed()

    def _on_load_image(self):
        try:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getOpenFileName(self, "اختر صورة من اللعبة", "", "صور (*.png *.jpg *.jpeg *.bmp *.webp);;كل الملفات (*.*)")
            if not path:
                return
            if self.scene.set_background_image(path):
                import os
                self.lbl_image_name.setText(os.path.basename(path) + " — اسحب النص بالماوس لوضعه فوق صندوق الحوار")
                self.btn_reset_pos.setVisible(True)
                self.btn_clear_image.setVisible(True)
                self.btn_load_image.setText("📷 تغيير الصورة")
                self.refresh()
        except Exception:
            from utils.errors import swallowed as _swallowed
            _swallowed()

    def _on_reset_pos(self):
        try:
            from PySide6.QtCore import QRectF
            from ui.player_preview import text_rect, panel_rect
            # أعد إلى الموضع الافتراضي
            self.scene._text_rect_override = QRectF(text_rect(self.scene.vw, self.scene.vh, self.scene.panel))
            self.scene.update()
        except Exception:
            pass

    def _on_clear_image(self):
        try:
            self.scene.clear_background_image()
            self.lbl_image_name.setText("")
            self.btn_reset_pos.setVisible(False)
            self.btn_clear_image.setVisible(False)
            self.btn_load_image.setText("📷 رفع صورة من اللعبة")
            self.refresh()
        except Exception:
            pass

    def _auto_on_save(self) -> bool:
        try:
            from ui.game_arabic_dialog import load_settings
            return bool(load_settings(self._win.config).get("auto_on_save"))
        except Exception:
            _swallowed()
            return False

    def _options(self):
        try:
            return self._win._game_arabic_options()
        except Exception:
            _swallowed()
            return GA.Options()

    @staticmethod
    def _prep(text: str) -> str:
        """فواصل الأسطر بكل أشكالها في ملفات الألعاب (\\n المكتوبة، <br>) = سطر جديد."""
        return "\n".join(GA.paragraphs(text or ""))

    def file_text(self, text: str) -> str:
        """النص كما سيُكتب في ملف اللعبة: كما في الجدول، أو بعد التجهيز التلقائي عند الحفظ."""
        if self._auto_on_save() and GA.state(text) == GA.PLAIN:
            text = GA.prepare(text, self._options())
        return self._prep(text)

    @staticmethod
    def intended(text: str) -> str:
        """ما يجب أن يقرأه اللاعب (المجهّز يُرجع إلى عربي مقروء للمقارنة)."""
        return "\n".join(GA.paragraphs(GA.unprepare(text or "")))

    # ── التحديث ───────────────────────────────────────────────
    def refresh(self):
        text = self.ed_text.toPlainText()
        ftext = self.file_text(text)
        self.scene.set_text(ftext, chrome=self.file_text)
        et = self.scene.result
        plan = render_plan(ftext, shaping=False, bidi=False)
        src = ""
        if 0 <= self.current_index < len(self.entries):
            src = str(self.entries[self.current_index].get("value") or "")
        d = diagnose(plan, False, False, lines=et.count, explicit_lines=et.explicit,
                     clipped=et.clipped, source_text=src, intended=self.intended(text))
        problems = [i for i in d.issues if i.severity >= WARN]
        self.severity = d.severity if problems else OK
        arabic = has_arabic(ftext)

        if not arabic:
            title, reason, sev = "لا يوجد نص عربي", "", OK
        elif not problems:
            title, reason, sev = "مقروء", "سيقرأ اللاعب هذا السطر بشكل صحيح.", OK
        else:
            top = max(problems, key=lambda i: i.severity)
            title = "لن يُقرأ" if top.severity >= ERROR else "مقروء مع ملاحظة"
            what, fix = SIMPLE_MESSAGES.get(top.kind, (top.title, top.fix))
            reason = "{}. {}".format(what, fix)
            sev = top.severity
        self.reason = reason
        color = {OK: self._tok("success", "#34d399"), WARN: self._tok("warning", "#fbbf24"),
                 ERROR: self._tok("danger", "#f87171")}.get(sev, self._tok("text2"))
        if _pixmap is not None:
            icon = {OK: "check-circle", WARN: "alert-triangle", ERROR: "x-circle"}.get(sev, "check-circle")
            self.ic_result.setPixmap(_pixmap(icon, color, 26))
        self.lbl_result.setText(title)
        self.lbl_result.setStyleSheet("font-size:12pt; font-weight:700; color:{};".format(color))
        self.lbl_reason.setText(reason)
        self.lbl_reason.setVisible(bool(reason))
        rgb = QColor(color).getRgb()[:3]
        self.result_bar.setStyleSheet(
            "QFrame#ResultBar {{ background: rgba({},{},{},0.10); border: 1px solid rgba({},{},{},0.45);"
            " border-radius: 10px; }}".format(*rgb, *rgb))
        self.lbl_note.setText("يُحفظ بعد التجهيز التلقائي للعبة" if self._auto_on_save()
                              else "يُحفظ كما في الجدول")


# التوافق مع الأسماء القديمة
PlayerPreviewDialog = PlayerEyeDialog
GameSceneView = GameScene


def open_player_preview(parent, entries=None, current_index: int = -1,
                        mode: str = "", title_text: str = ""):
    return PlayerEyeDialog(parent, entries, current_index, mode, title_text)

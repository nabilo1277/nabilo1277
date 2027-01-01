#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«العربية للعبة» — بديل «إصلاح مشاكل العرض (المحركات)» و«Fix for Game» القديمين.

نافذة واحدة بسيطة:
  الحكم        كم سطراً جاهزاً للعبة وكم يحتاج تجهيزاً (وما الذي سيُعالج فيه).
  الضبط        تشغيل/إيقاف لف السطر · طول السطر (تلقائي من النص الأصلي) · حذف التشكيل · ترقيم إنجليزي
               · تلقائي عند الحفظ · فحص خط اللعبة.
  جدول الأسطر  كل الترجمات العربية: النص الحالي · المشاكل · بعد التجهيز · الحالة — فلترة بالكلمة
               وبالحالة، وعمود ✔ لتجهيز/إرجاع أسطر بعينها.
  التطبيق      على الجدول (كل الترجمات أو المحدد) — دفعة تراجع واحدة؛ و«إرجاع إلى عربي مقروء».

المنطق كله في utils/game_arabic.py؛ والكتابة في الجدول عبر win._game_arabic_apply.
"""
from __future__ import annotations

import os
import math
import threading

from utils.errors import swallowed as _swallowed

import unicodedata

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QRawFont
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QRadioButton, QSpinBox, QTableView, QVBoxLayout, QWidget)

from utils import game_arabic as GA

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
CONFIG_KEY = "game_arabic"


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


def _n(n: int) -> str:
    """عدد + «سطر» بصيغة عربية صحيحة."""
    n = int(n)
    if n == 1:
        return "سطر واحد"
    if n == 2:
        return "سطران"
    if 3 <= n <= 10:
        return "{:,} أسطر".format(n)
    return "{:,} سطراً".format(n)


# ══════════════════════════════════════════════════════════════════
#  الإعدادات المحفوظة
# ══════════════════════════════════════════════════════════════════
def load_settings(config) -> dict:
    d = {"width_mode": "manual", "width": 0, "pixel_width": 0, "wrap_enabled": False,
         "font_path": "", "strip_tashkeel": True,
         "latin_punct": False, "keep_extended": False, "auto_on_save": False,
         "wrap_off_safety_migrated_3815": True}
    try:
        saved = config.get(CONFIG_KEY, None)
        if saved:
            saved = dict(saved)
            d.update(saved)
            # فاصل السطر يُكتشف من الملف كله، وقد يخص persistent وحده. أوقف
            # اللف القديم مرة واحدة حتى لا يُحقن \\n في أسطر الحوار الأخرى.
            # يستطيع المستخدم إعادة تفعيل اللف يدوياً من قيمة العرض بعد ذلك.
            if not saved.get("wrap_off_safety_migrated_3815"):
                d.update({"width_mode": "manual", "width": 0, "pixel_width": 0,
                          "wrap_enabled": False, "wrap_off_safety_migrated_3815": True})
                try:
                    config.set(CONFIG_KEY, d)
                except Exception:
                    _swallowed()
        elif config.get("fix_on_save_enabled", False):
            d["auto_on_save"] = True          # من «إصلاح للعبة عند الحفظ» القديم: نحترم اختيار المستخدم
    except Exception:
        _swallowed()
    return d


def save_settings(config, d: dict) -> None:
    try:
        config.set(CONFIG_KEY, dict(d))
    except Exception:
        _swallowed()


def _font_measure(raw, opt: "GA.Options", font_path: str):
    """قياس عرض النص بعد تشكيله وقلبه كما سيكتبه المحرك، بخط اللعبة المختار.

    كل خيط يملك QRawFont مستقلاً؛ تجهيز الملفات الكبيرة قد يعمل في خيط خلفي.
    """
    from utils.arabic_support import EXTENDED_LETTERS
    from utils.ltr_game_flip import PROTECT_RE
    keep = EXTENDED_LETTERS if opt.keep_extended else frozenset()
    local = threading.local()
    local.raw = raw

    def measure(text):
        font = getattr(local, "raw", None)
        if font is None:
            font = QRawFont(font_path, 16)
            local.raw = font
        prepared = GA._flip_keep_edges(GA.clean(str(text or ""), opt), keep)
        drawable = PROTECT_RE.sub("", prepared)
        glyphs = font.glyphIndexesForString(drawable)
        return sum(max(0.0, float(advance.x()))
                   for advance in font.advancesForGlyphIndexes(glyphs))
    return measure


def _control_width(opt: "GA.Options") -> int:
    return int(math.ceil(opt.pixel_width if opt.measure is not None else opt.width))


def options_for(entries, config) -> tuple:
    """(Options, العرض التلقائي, الأساس) — بالبكسل عند اختيار ملف خط صالح، وإلا بالحروف."""
    s = load_settings(config)
    sources = [e.get("value", "") for e in (entries or [])]
    auto_w, basis = GA.suggest_width(sources)
    wrap_enabled = bool(s.get("wrap_enabled", False))
    width = (auto_w if s.get("width_mode") != "manual" else int(s.get("width") or 0)) if wrap_enabled else 0
    opt = GA.Options(width=width, newline=GA.detect_newline(sources),
                     strip_tashkeel=bool(s.get("strip_tashkeel", True)),
                     latin_punct=bool(s.get("latin_punct", False)),
                     keep_extended=bool(s.get("keep_extended", False)))
    font_path = str(s.get("font_path") or "")
    if font_path and os.path.isfile(font_path):
        try:
            raw = QRawFont(font_path, 16)
            if raw.isValid():
                measure = _font_measure(raw, opt, font_path)
                auto_px, basis = GA.suggest_width(sources, measure=measure)
                if not wrap_enabled:
                    selected = 0.0
                elif s.get("width_mode") == "manual" and s.get("pixel_width") is not None:
                    selected = float(s.get("pixel_width") or 0)
                else:
                    selected = auto_px
                opt.pixel_width = max(0.0, selected)
                opt.measure = measure
                return opt, int(math.ceil(auto_px)), basis
        except Exception:
            _swallowed()
    return opt, int(auto_w), basis


# ══════════════════════════════════════════════════════════════════
#  رسم كما يرسمه المحرك
# ══════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════
#  جدول الأسطر
# ══════════════════════════════════════════════════════════════════
STATE_LABEL = {GA.PLAIN: "يحتاج تجهيزاً", GA.PREPARED: "مجهّز", GA.MIXED: "عُدّل بعد التجهيز",
               GA.NONE: "بلا حروف — لا يُجهَّز"}
STATE_FILTERS = (("all", "كل الحالات"), (GA.PLAIN, "يحتاج تجهيزاً"), (GA.MIXED, "عُدّل بعد التجهيز"),
                 (GA.PREPARED, "مجهّز"))


# محركات تُغلق اللعبة (أو تُظهر فراغاً) عند حرف ناقص في الخط — من تجارب تعريب موثّقة:
#   DirectXTK يرمي «Character not in font» ثم abort() · وTMP يرسم مربعاً فارغاً.
_FATAL_NO_FALLBACK = ("DirectXTK", "Chrono Cross", "D3D11")
# حرف بديل يجب أن يملكه أي خط لعبة، وإلا فالحرف الناقص لا يُرسم إطلاقاً.
_FALLBACK_CHARS = "?#"


def _extended_fixable(raw, missing) -> bool:
    """أشكال ڭ ڤ پ… الموصولة ناقصة والحرف الأساسي موجود ⇒ خيار «بلا وصل» يحلّها."""
    from utils.arabic_support import EXTENDED_LETTERS, _FORMS
    miss = set(missing)
    for ch in EXTENDED_LETTERS:
        forms = {f for f in _FORMS.get(ch, ()) if f}
        if forms & miss and raw.supportsCharacter(ord(ch)):
            return True
    return False


def font_report(raw, texts, opt: "GA.Options") -> dict:
    """فحص «المشحون»: كل حرف سيُكتب فعلاً في ملف اللعبة — لا المصدر ولا مبنى قديم.

    يُرجع: {valid, need, missing, fatal_shapes, fallback_missing, verdict, level}
    """
    need = GA.required_chars([t for t in texts if t])
    missing = sorted(c for c in need if not raw.supportsCharacter(ord(c)))
    pres_need = [c for c in need if GA._PRESENTATION.match(c)]
    pres_missing = [c for c in missing if GA._PRESENTATION.match(c)]
    punct = [c for c in missing if c in "،؛؟٬٫"]
    fallback_missing = [c for c in _FALLBACK_CHARS if not raw.supportsCharacter(ord(c))]

    level, verdict = "ok", ""
    if not need:
        level, verdict = "empty", "لا توجد ترجمات عربية لفحصها بعد"
    elif not missing:
        level = "ok"
        verdict = "الخط يملك كل الحروف المطلوبة ({:,} حرفاً)".format(len(need))
    elif pres_need and len(pres_missing) >= 0.8 * len(pres_need):
        level = "bad"
        verdict = ("هذا الخط لا يحتوي الحروف العربية — ستظهر مربعات. "
                   "يلزم استبدال خط اللعبة بخط عربي")
    else:
        level = "warn"
        other = [c for c in missing if c not in punct]
        verdict = "ينقص الخط {:,} حرفاً".format(len(missing))
        if other:
            verdict += ": " + " ".join(other[:14]) + (" …" if len(other) > 14 else "")
        if punct and not opt.latin_punct:
            verdict += " — فعّل «ترقيم إنجليزي» لعلامات الترقيم"
        if not opt.keep_extended and _extended_fixable(raw, missing):
            verdict += " — فعّل «اترك ڭ ڤ پ… بلا وصل»: الخط يملك أشكالها المفردة"
    if fallback_missing and need:
        verdict += " · الخط بلا حرف بديل ({}) — الحرف الناقص قد لا يُرسم أبداً".format(
            " ".join(fallback_missing))
        if level == "ok":
            level = "warn"
    return {"valid": True, "need": len(need), "missing": missing,
            "fatal_shapes": pres_missing, "fallback_missing": fallback_missing,
            "level": level, "verdict": verdict, "texts": len([t for t in texts if t])}


def engine_warning(engine: str) -> str:
    """تحذير خاص بالمحركات التي لا تتحمّل حرفاً ناقصاً."""
    e = (engine or "").strip()
    if e and any(k.lower() in e.lower() for k in _FATAL_NO_FALLBACK):
        return ("محرك «{}» لا يستعمل حرفاً بديلاً: أي حرف ناقص قد يُغلق اللعبة "
                "أو يمنع الرسم. لا تشحن قبل أن يصبح النقص صفراً.".format(e))
    return ""


def row_problems(text: str, opt: "GA.Options") -> str:
    """ما سيعالجه التجهيز في هذا السطر — أو لماذا لا يتغيّر."""
    st = GA.state(text)
    if st == GA.PREPARED:
        return "—"
    if st == GA.MIXED:
        return "جزء مجهّز وجزء عادي"
    if st == GA.NONE:
        # علامات/أرقام عربية فقط (؟! · OK؟ · ١٠٠٪): لا حرف يُوصل ولا كلمة تُقلب ⇒ يبقى كما هو
        return "بلا حروف عربية — يبقى كما هو (لا يُجهَّز)"
    if st != GA.PLAIN:
        return ""
    out = ["وصل وعكس"]
    paras = GA.paragraphs(text)
    if len(paras) > 1:
        out.append("أسطر متعددة")
    if GA.would_wrap(text, opt):
        out.append("سيُلفّ")
    if opt.strip_tashkeel and GA._TASHKEEL_RE.search(text):
        out.append("تشكيل")
    if GA._INVISIBLE.search(text):
        out.append("رموز خفية")
    if opt.latin_punct and any(c in text for c in "،؛؟"):
        out.append("ترقيم عربي")
    return " · ".join(out)


def after_prepare(text: str, opt: "GA.Options") -> str:
    st = GA.state(text)
    if st == GA.PLAIN:
        return GA.prepare(text, opt)
    if st == GA.MIXED:
        return GA.prepare(GA.unprepare(text), opt)
    return text


def _searchable(t: str) -> str:
    """النص المجهّز (أشكال عرض معكوسة) ← حروف عادية بترتيب القراءة، ليجده البحث بكلمة عادية.
    العكس قبل NFKC حتى تتفكّك «ﻻ» إلى «لا» بالترتيب الصحيح."""
    return unicodedata.normalize("NFKC", t[::-1]).lower()


def _one_line(t: str) -> str:
    return GA.NL_RE.sub(" ⏎ ", t or "")


_LRO, _PDF = "\u202D", "\u202C"


def as_in_game(t: str) -> str:
    """النص المجهّز مكتوب بترتيب العرض؛ Qt يقلبه مرة ثانية فيظهر معكوساً. LRO يرسمه حرفاً حرفاً من
    اليسار — كما يرسمه محرك اللعبة — فيُقرأ صحيحاً."""
    return _LRO + _one_line(t) + _PDF if t else ""


class LinesModel(QAbstractTableModel):
    """كل سطر فيه عربية (في النطاق): ✔ · # · المفتاح · النص الحالي · المشاكل · بعد التجهيز · الحالة.
    «المشاكل» و«بعد التجهيز» تُحسبان للصفوف المرسومة فقط وتُخزَّنان (ملف لعبة = عشرات آلاف الأسطر)."""
    HEADERS = ("✔", "#", "المفتاح", "النص الحالي", "المشاكل", "بعد التجهيز", "الحالة")
    C_CHECK, C_NUM, C_KEY, C_TEXT, C_PROB, C_AFTER, C_STATE = range(7)

    def __init__(self, entries, opt, colors, parent=None):
        super().__init__(parent)
        self.entries, self.opt, self.colors = entries, opt, colors
        self.rows, self.checked = [], set()
        self._cache = {}

    # بيانات
    def rebuild(self, scope, state_filter="all", text=""):
        q = (text or "").strip().lower()
        rows = []
        for i in scope:
            e = self.entries[i]
            t = e.get("translated", "") or ""
            st = GA.entry_state(e)
            if st == GA.NONE:
                # ترقيم/أرقام عربية فقط: يظهر في «كل الحالات» ولا يدخل مرشح حالة
                if state_filter != "all" or not GA.has_arabic_chars(t):
                    continue
            elif state_filter != "all" and st != state_filter:
                continue
            if q and q not in t.lower() and q not in str(e.get("key", "")).lower() \
                    and q not in str(e.get("value", "")).lower() \
                    and not (st != GA.PLAIN and q in _searchable(t)):
                continue
            rows.append(i)
        self.beginResetModel()
        self.rows = rows
        self.checked &= set(range(len(self.entries)))
        self.endResetModel()

    def options_changed(self):
        self._cache.clear()
        if self.rows:
            self.dataChanged.emit(self.index(0, self.C_PROB), self.index(len(self.rows) - 1, self.C_STATE))

    def _derived(self, i):
        t = self.entries[i].get("translated", "") or ""
        hit = self._cache.get(i)
        if hit is None or hit[0] != t:
            hit = self._cache[i] = (t, row_problems(t, self.opt), as_in_game(after_prepare(t, self.opt)))
        return hit

    def checked_rows(self):
        return sorted(self.checked)

    def set_checked(self, idxs, on):
        idxs = set(idxs)
        self.checked = (self.checked | idxs) if on else (self.checked - idxs)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])

    # Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal:
            if role == Qt.DisplayRole:
                return self.HEADERS[section]
            if role == Qt.ToolTipRole and section == self.C_CHECK:
                return "انقر لتحديد/إلغاء كل الأسطر الظاهرة"
            if role == Qt.TextAlignmentRole:
                left = section in (self.C_CHECK, self.C_NUM, self.C_KEY)
                return int((Qt.AlignLeft if left else Qt.AlignRight) | Qt.AlignAbsolute | Qt.AlignVCenter)
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == self.C_CHECK:
            f |= Qt.ItemIsUserCheckable
        return f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        i, c = self.rows[index.row()], index.column()
        e = self.entries[i]
        if role == Qt.CheckStateRole and c == self.C_CHECK:
            return Qt.Checked if i in self.checked else Qt.Unchecked
        if role == Qt.UserRole:
            return i
        if role == Qt.DisplayRole:
            if c == self.C_NUM:
                return "{:,}".format(i + 1)
            if c == self.C_KEY:
                return str(e.get("key", ""))
            if c == self.C_TEXT:
                t = e.get("translated", "") or ""
                return _one_line(t) if GA.state(t) == GA.PLAIN else as_in_game(t)
            if c == self.C_STATE:
                return STATE_LABEL.get(GA.entry_state(e), "")
            if c == self.C_PROB:
                return self._derived(i)[1]
            if c == self.C_AFTER:
                return self._derived(i)[2]
            return None
        if role == Qt.ToolTipRole and c in (self.C_TEXT, self.C_AFTER, self.C_PROB):
            if c == self.C_TEXT:
                return (e.get("translated", "") or "").replace("\\n", "\n")
            return self.data(index, Qt.DisplayRole)
        if role == Qt.TextAlignmentRole:
            left = c in (self.C_NUM, self.C_KEY)
            return int((Qt.AlignLeft if left else Qt.AlignRight) | Qt.AlignAbsolute | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if c == self.C_STATE:
                st = GA.entry_state(e)
                return QColor(self.colors["success" if st == GA.PREPARED else "warning"])
            if c in (self.C_NUM, self.C_KEY, self.C_PROB):
                return QColor(self.colors["text3"])
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.column() == self.C_CHECK:
            i = self.rows[index.row()]
            on = (value == Qt.Checked or value == Qt.Checked.value) if not isinstance(value, bool) else value
            (self.checked.add if on else self.checked.discard)(i)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False


# ══════════════════════════════════════════════════════════════════
#  النافذة
# ══════════════════════════════════════════════════════════════════
class GameArabicDialog(QDialog):

    def __init__(self, win, entries=None, selected=None, current_index: int = -1):
        super().__init__(win if isinstance(win, QWidget) else None)
        self.win = win
        self.entries = entries if entries is not None else getattr(win, "entries", []) or []
        self.selected = sorted(set(int(i) for i in (selected or []) if 0 <= int(i) < len(self.entries)))
        self.config = getattr(win, "config", None)
        self._mode = "light" if getattr(win, "_ui_mode", "dark") == "light" else "dark"
        self.settings = load_settings(self.config)
        self.opt, self.auto_w, self.basis = options_for(self.entries, self.config)
        self.report = GA.Report()

        self.setWindowTitle("تجهيز العربية للعبة")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(1080, 780)
        self.setMinimumSize(860, 600)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self.refresh)
        self._apply_theme()
        self._build()
        self.refresh()

    # ── بيئة ─────────────────────────────────────────────────────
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
                QLabel#GTitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#GSub, QLabel#GDim { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#GCardTitle { font-weight: 700; font-size: 10.5pt; background: transparent; }
                QLabel#GVerdict { font-size: 12pt; font-weight: 700; background: transparent; }
                QLabel#GOk { color: %(success)s; font-size: 9pt; background: transparent; }
                QLabel#GWarn { color: %(warning)s; font-size: 9pt; background: transparent; }
                QLabel#GBad { color: %(danger)s; font-size: 9pt; background: transparent; }
                QLabel#GChip { background: %(bg3)s; color: %(text2)s; border-radius: 9px;
                               padding: 3px 9px; font-size: 8.5pt; }
                QFrame#GCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
            """ % tk)
        except Exception:
            _swallowed()

    def _label(self, text="", name=None, wrap=False):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setAlignment(_LEFT)
        lab.setWordWrap(wrap)
        lab.setTextFormat(Qt.PlainText)
        return lab

    def _btn(self, text, icon=None, variant="ghost"):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(32)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                col = self._tok({"primary": "on_accent", "success": "on_accent"}.get(variant, "text2"))
                b.setIcon(_icon(icon, col, 15))
                b.setIconSize(QSize(15, 15))
            except Exception:
                _swallowed()
        return b

    def _card(self, title=None):
        fr = QFrame()
        fr.setObjectName("GCard")
        lay = QVBoxLayout(fr)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        if title:
            lay.addWidget(self._label(title, "GCardTitle"))
        return fr, lay

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("gamepad", self._tok("accent"), 20))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(self._label("العربية للعبة", "GTitle"))
        tb.addWidget(self._label("للألعاب التي لا تدعم العربية: وصل الحروف، الاتجاه، ترتيب الأسطر، "
                                 "الرموز — يُطبّق على الجدول ويُحفظ كما هو", "GSub"))
        head.addLayout(tb, 1)
        root.addLayout(head)

        # الحكم
        card, lay = self._card()
        vrow = QHBoxLayout()
        # «اعرضها»: يغلق النافذة ويعرض في الجدول الأسطر التي تحتاج تجهيزاً فقط
        self.btn_show_plain = self._btn("اعرضها", "search")
        self.btn_show_plain.setToolTip("اعرض في الجدول الأسطر التي تحتاج تجهيزاً — لتعرف ما هي ومكانها")
        self.btn_show_plain.clicked.connect(self._show_plain_rows)
        vrow.addWidget(self.btn_show_plain)
        self.lbl_verdict = self._label("", "GVerdict")
        vrow.addWidget(self.lbl_verdict, 1)
        lay.addLayout(vrow)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self._chip_widgets = []
        self.chips.addStretch(1)
        lay.addLayout(self.chips)
        mix_row = QHBoxLayout()
        self.lbl_mixed = self._label("", "GWarn", wrap=True)
        mix_row.addWidget(self.lbl_mixed, 1)
        self.btn_fix_mixed = self._btn("إعادة تجهيزها", "refresh")
        self.btn_fix_mixed.clicked.connect(lambda: self._run("redo", self.report.mixed_rows))
        mix_row.addWidget(self.btn_fix_mixed)
        lay.addLayout(mix_row)
        root.addWidget(card)

        # الضبط
        card, lay = self._card("الضبط")
        self.chk_wrap = QCheckBox("لفّ الأسطر الطويلة وإضافة فاصل سطر للعبة")
        self.chk_wrap.setChecked(bool(self.settings.get("wrap_enabled", False)))
        self.chk_wrap.setToolTip("عند الإيقاف لا يضيف البرنامج فواصل جديدة؛ اترك اللعبة تلفّ النص بنفسها. "
                                 "عند التشغيل يُقسّم النص وفق العرض ويستخدم فاصل الملف المكتشف.")
        lay.addWidget(self.chk_wrap)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._label("عرض السطر في اللعبة"))
        self.spn_width = QSpinBox()
        self.spn_width.setRange(0, 2000)
        self.spn_width.setFixedHeight(32)
        self.spn_width.setFixedWidth(96)
        self.spn_width.setSpecialValueText("بلا لفّ")
        self.spn_width.setSuffix(" بكسل" if self.opt.measure is not None else " حرف")
        self.spn_width.setValue(_control_width(self.opt))
        self.spn_width.valueChanged.connect(self._on_width)
        row.addWidget(self.spn_width)
        self.btn_auto_width = self._btn("تلقائي", "sparkles")
        self.btn_auto_width.clicked.connect(self._on_auto_width)
        row.addWidget(self.btn_auto_width)
        self.lbl_width = self._label("", "GDim")
        row.addWidget(self.lbl_width, 1)
        lay.addLayout(row)
        self.chk_wrap.toggled.connect(self._on_wrap_toggled)
        self._set_wrap_controls(self.chk_wrap.isChecked())

        self.chk_tashkeel = QCheckBox("حذف التشكيل — خطوط الألعاب لا تضعه فوق الحرف")
        self.chk_tashkeel.setChecked(self.opt.strip_tashkeel)
        self.chk_punct = QCheckBox("ترقيم إنجليزي بدل ، ؛ ؟ — للخطوط التي لا تملكها")
        self.chk_punct.setChecked(self.opt.latin_punct)
        self.chk_keep_ext = QCheckBox("اترك ڭ ڤ پ چ گ ک ی ژ بلا وصل — للخطوط التي لا تحوي أشكالها الموصولة")
        self.chk_keep_ext.setChecked(self.opt.keep_extended)
        self.chk_keep_ext.setToolTip("الافتراضي: تُوصل كبقية الحروف. فعّله فقط إن ظهرت هذه الحروف مربعات في اللعبة\n"
                                     "بينما الحروف العادية سليمة. يسري على ما تجهّزه بعد التفعيل.")
        self.chk_auto_save = QCheckBox("جهّز تلقائياً عند الحفظ ما لم يُجهّز من الترجمات")
        self.chk_auto_save.setChecked(bool(self.settings.get("auto_on_save")))
        for c in (self.chk_tashkeel, self.chk_punct, self.chk_keep_ext, self.chk_auto_save):
            c.toggled.connect(self._on_option)
            lay.addWidget(c)

        frow = QHBoxLayout()
        self.btn_font = self._btn("اختيار خط اللعبة…\u200f", "file-text")
        self.btn_font.setToolTip("يُستخدم لفحص الحروف وقياس التفاف السطر بالبكسل")
        self.btn_font.clicked.connect(self._pick_font)
        frow.addWidget(self.btn_font)
        self.btn_clear_font = self._btn("إزالة الخط")
        self.btn_clear_font.clicked.connect(self._clear_font)
        self.btn_clear_font.setEnabled(bool(self.settings.get("font_path")))
        frow.addWidget(self.btn_clear_font)
        self.lbl_font = self._label("اختياري: اختر ملف خط اللعبة لفحص الحروف وقياس عرض الأسطر بالبكسل", "GDim", wrap=True)
        frow.addWidget(self.lbl_font, 1)
        lay.addLayout(frow)
        root.addWidget(card)

        # جدول الأسطر
        card, lay = self._card()
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self._label("الأسطر", "GCardTitle"))
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("فلترة بالكلمة…\u200f")
        self.txt_filter.setClearButtonEnabled(True)
        self.txt_filter.setFixedHeight(32)
        self.txt_filter.setAlignment(Qt.AlignLeft | Qt.AlignVCenter | Qt.AlignAbsolute)
        bar.addWidget(self.txt_filter, 1)
        self.cmb_state = QComboBox()
        self.cmb_state.setFixedHeight(32)
        for key, lbl in STATE_FILTERS:
            self.cmb_state.addItem(lbl, key)
        bar.addWidget(self.cmb_state)
        self.lbl_rows = self._label("", "GDim")
        bar.addWidget(self.lbl_rows)
        self.btn_prep_checked = self._btn("جهّز المحدد ✔", "check")
        self.btn_prep_checked.clicked.connect(lambda: self._run_checked("prepare"))
        bar.addWidget(self.btn_prep_checked)
        self.btn_rev_checked = self._btn("أرجِع المحدد ✔", "rotate-ccw")
        self.btn_rev_checked.clicked.connect(lambda: self._run_checked("revert"))
        bar.addWidget(self.btn_rev_checked)
        lay.addLayout(bar)

        colors = {k: self._tok(k, d) for k, d in (("success", "#2fbf71"), ("warning", "#f0b429"),
                                                   ("text3", "#8a94a8"))}
        self.model = LinesModel(self.entries, self.opt, colors, self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setLayoutDirection(Qt.LeftToRight)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setToolTip("نقرة مزدوجة: اذهب إلى السطر في جدول الترجمة")
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionsClickable(True)
        hh.setMinimumSectionSize(30)              # الثيم يفرض ~100 بكسل فيضيع عرض ✔ و#
        M = LinesModel
        for col, mode in ((M.C_CHECK, QHeaderView.Fixed), (M.C_NUM, QHeaderView.Interactive),
                          (M.C_KEY, QHeaderView.Interactive), (M.C_TEXT, QHeaderView.Stretch),
                          (M.C_PROB, QHeaderView.Interactive), (M.C_AFTER, QHeaderView.Stretch),
                          (M.C_STATE, QHeaderView.Interactive)):
            hh.setSectionResizeMode(col, mode)
        for col, w in ((M.C_CHECK, 34), (M.C_NUM, 62), (M.C_KEY, 120), (M.C_PROB, 190), (M.C_STATE, 120)):
            self.table.setColumnWidth(col, w)
        hh.sectionClicked.connect(self._on_header_clicked)
        self.table.doubleClicked.connect(self._on_row_double_clicked)
        self.model.dataChanged.connect(lambda *_: self._update_checked_ui())
        self.model.modelReset.connect(self._update_checked_ui)
        lay.addWidget(self.table, 1)
        root.addWidget(card, 1)
        self._ftimer = QTimer(self)
        self._ftimer.setSingleShot(True)
        self._ftimer.setInterval(200)
        self._ftimer.timeout.connect(self._rebuild_table)
        self.txt_filter.textChanged.connect(lambda _=None: self._ftimer.start())
        self.cmb_state.currentIndexChanged.connect(lambda _=None: self._rebuild_table())

        # التطبيق
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.rb_all = QRadioButton("كل الترجمات")
        self.rb_sel = QRadioButton("المحدد ({:,})".format(len(self.selected)))
        grp = QButtonGroup(self)
        grp.addButton(self.rb_all)
        grp.addButton(self.rb_sel)
        self.rb_sel.setEnabled(bool(self.selected))
        (self.rb_sel if len(self.selected) > 1 else self.rb_all).setChecked(True)
        self.rb_all.toggled.connect(lambda _=False: self._timer.start())
        foot.addWidget(self.rb_all)
        foot.addWidget(self.rb_sel)
        self.lbl_done = self._label("", "GOk")
        foot.addWidget(self.lbl_done, 1)
        self.btn_revert = self._btn("إرجاع إلى عربي مقروء", "rotate-ccw")
        self.btn_revert.clicked.connect(lambda: self._run("revert"))
        foot.addWidget(self.btn_revert)
        self.btn_close = self._btn("إغلاق")
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        self.btn_prepare = self._btn("تجهيز", "check", "success")
        self.btn_prepare.setMinimumWidth(150)
        self.btn_prepare.clicked.connect(lambda: self._run("prepare"))
        foot.addWidget(self.btn_prepare)
        root.addLayout(foot)

    # ── أحداث الضبط ──────────────────────────────────────────────
    def _set_wrap_controls(self, enabled):
        enabled = bool(enabled)
        self.spn_width.setEnabled(enabled)
        self.btn_auto_width.setEnabled(enabled and self.auto_w > 0)

    def _on_wrap_toggled(self, enabled):
        enabled = bool(enabled)
        self.settings["wrap_enabled"] = enabled
        if enabled and self.settings.get("width_mode") == "manual":
            stored = self.settings.get("pixel_width", 0) if self.opt.measure is not None else self.settings.get("width", 0)
            if not int(stored or 0):
                # عند التشغيل من حالة «بلا لفّ» ابدأ بالعرض التلقائي؛ يظل
                # بإمكان المستخدم ضبط قيمة يدوية بعد ذلك.
                self.settings["width_mode"] = "auto"
        save_settings(self.config, self.settings)
        self.opt, self.auto_w, self.basis = options_for(self.entries, self.config)
        self.spn_width.blockSignals(True)
        self.spn_width.setValue(_control_width(self.opt))
        self.spn_width.blockSignals(False)
        self._set_wrap_controls(enabled)
        if hasattr(self, "model"):
            self.model.opt = self.opt
        self._timer.start()

    def _on_width(self, v):
        self.settings["wrap_enabled"] = bool(self.chk_wrap.isChecked())
        self.settings["width_mode"] = "auto" if int(v) == int(self.auto_w) else "manual"
        if self.opt.measure is not None:
            self.settings["pixel_width"] = int(v)
            self.opt.pixel_width = float(v)
        else:
            self.settings["width"] = int(v)
            self.opt.width = int(v)
        save_settings(self.config, self.settings)
        self._timer.start()

    def _on_auto_width(self):
        self.settings["wrap_enabled"] = True
        self.settings["width_mode"] = "auto"
        save_settings(self.config, self.settings)
        self.spn_width.setValue(self.auto_w)
        self._timer.start()

    def _on_option(self, *_):
        self.opt.strip_tashkeel = self.chk_tashkeel.isChecked()
        self.opt.latin_punct = self.chk_punct.isChecked()
        self.opt.keep_extended = self.chk_keep_ext.isChecked()
        self.settings.update(strip_tashkeel=self.opt.strip_tashkeel, latin_punct=self.opt.latin_punct,
                             keep_extended=self.opt.keep_extended,
                             auto_on_save=self.chk_auto_save.isChecked())
        save_settings(self.config, self.settings)
        try:
            self.win._update_fix_indicator()
        except Exception:
            _swallowed()
        self._timer.start()

    # ── النطاق والعيّنات ─────────────────────────────────────────
    def scope(self):
        if self.rb_sel.isChecked() and self.selected:
            return list(self.selected)
        return list(range(len(self.entries)))

    # ── الحكم ────────────────────────────────────────────────────
    def _set_chips(self, items):
        for w in self._chip_widgets:
            w.setParent(None)
            w.deleteLater()
        self._chip_widgets = []
        for text in items:
            c = self._label(text, "GChip")
            self.chips.insertWidget(self.chips.count() - 1, c)
            self._chip_widgets.append(c)

    def refresh(self):
        r = self.report = GA.analyze(self.entries, self.opt, self.scope())
        if r.arabic == 0:
            self.lbl_verdict.setText("لا توجد ترجمات عربية في هذا النطاق بعد")
            self.lbl_verdict.setStyleSheet("color:{};".format(self._tok("text3")))
        elif r.ready:
            self.lbl_verdict.setText("جاهز للعبة — {} مجهّز".format(_n(r.prepared)))
            self.lbl_verdict.setStyleSheet("color:{};".format(self._tok("success")))
        else:
            txt = "{} يحتاج تجهيزاً".format(_n(r.plain)) if r.plain else "يوجد ما يحتاج انتباهاً"
            if r.prepared:
                txt += "  ·  {} جاهز".format(_n(r.prepared))
            self.lbl_verdict.setText(txt)
            self.lbl_verdict.setStyleSheet("color:{};".format(self._tok("warning")))
        chips = []
        if r.plain:
            chips.append("وصل الحروف وعكس الاتجاه")
            if r.multiline:
                chips.append("ترتيب الأسطر: {}".format(_n(r.multiline)))
            if r.will_wrap:
                chips.append("لفّ قبل القلب: {}".format(_n(r.will_wrap)))
            if r.tashkeel and self.opt.strip_tashkeel:
                chips.append("تشكيل: {}".format(_n(r.tashkeel)))
            if r.invisible:
                chips.append("رموز اتجاه خفية: {}".format(_n(r.invisible)))
            if r.arabic_punct and self.opt.latin_punct:
                chips.append("ترقيم عربي: {}".format(_n(r.arabic_punct)))
        self._set_chips(chips)
        self.lbl_mixed.setText("{} عُدّل بعد التجهيز (جزء مجهّز وجزء عادي) — سيظهر مكسوراً في اللعبة"
                               .format(_n(r.mixed)) if r.mixed else "")
        self.lbl_mixed.setVisible(bool(r.mixed))
        self.btn_show_plain.setVisible(bool(r.plain))
        self.btn_fix_mixed.setVisible(bool(r.mixed))

        basis = {"broken": "من أسطر النص الأصلي المقسومة",
                 "longest": "من أطول سطر أصلي",
                 "none": "لا نص أصلي للقياس"}.get(self.basis, "")
        unit = "بكسل (قياس الخط بحجم مرجعي 16)" if self.opt.measure is not None else "محرفاً (تقديري)"
        self.lbl_width.setText("تلقائي: {} {} — {}".format(self.auto_w or "بلا لفّ", unit, basis))
        self.btn_auto_width.setEnabled(self.chk_wrap.isChecked() and
                                       self.spn_width.value() != int(self.auto_w))

        if getattr(self, "_table_scope", None) != (self.rb_sel.isChecked(), len(self.entries)):
            self._rebuild_table()
        else:
            self.model.options_changed()
        self._update_checked_ui()

        self.btn_prepare.setText("تجهيز {}".format(_n(r.plain)) if r.plain else "تجهيز")
        self.btn_prepare.setEnabled(r.plain > 0)
        self.btn_revert.setEnabled(r.prepared + r.mixed > 0)

    # ── جدول الأسطر ─────────────────────────────────────────────
    def _rebuild_table(self):
        self.model.rebuild(self.scope(), self.cmb_state.currentData() or "all", self.txt_filter.text())
        self._table_scope = (self.rb_sel.isChecked(), len(self.entries))
        self.lbl_rows.setText("{:,} ظاهر".format(self.model.rowCount()))

    def _update_checked_ui(self):
        rows = self.model.checked_rows()
        states = [GA.entry_state(self.entries[i]) for i in rows]
        n_plain = sum(1 for s_ in states if s_ == GA.PLAIN)
        n_prep = sum(1 for s_ in states if s_ in (GA.PREPARED, GA.MIXED))
        self.btn_prep_checked.setText("جهّز المحدد ✔ ({:,})".format(n_plain) if rows else "جهّز المحدد ✔")
        self.btn_rev_checked.setText("أرجِع المحدد ✔ ({:,})".format(n_prep) if rows else "أرجِع المحدد ✔")
        self.btn_prep_checked.setEnabled(n_plain > 0)
        self.btn_rev_checked.setEnabled(n_prep > 0)

    def _on_header_clicked(self, section):
        if section != LinesModel.C_CHECK or not self.model.rows:
            return
        vis = set(self.model.rows)
        self.model.set_checked(vis, not vis <= self.model.checked)

    def _on_row_double_clicked(self, index):
        i = self.model.data(index, Qt.UserRole)
        if i is None or not hasattr(self.win, "_goto_entry_index"):
            return
        self.win._goto_entry_index(int(i))
        self.accept()

    def _run_checked(self, action):
        rows = self.model.checked_rows()
        if rows:
            self._run(action, rows)

    def plain_rows(self):
        """أرقام الأسطر (في النطاق الحالي) التي تحتاج تجهيزاً."""
        return [i for i in self.scope() if GA.entry_state(self.entries[i]) == GA.PLAIN]

    def _show_plain_rows(self):
        rows = self.plain_rows()
        if not rows:
            return
        show = getattr(self.win, "_show_game_arabic_rows", None)
        if show is not None:
            show(rows)
        elif hasattr(self.win, "_goto_entry_index"):
            self.win._goto_entry_index(rows[0])
        self.accept()

    # ── التطبيق ─────────────────────────────────────────────────
    def _run(self, action, rows=None):
        rows = list(rows) if rows is not None else self.scope()
        try:
            n = self.win._game_arabic_apply(action, rows, self.opt)
        except Exception as exc:                       # noqa: BLE001
            _swallowed()
            self.lbl_done.setObjectName("GBad")
            self.lbl_done.setText("تعذّر التطبيق: {}".format(exc))
            return 0
        word = {"prepare": "جُهّز", "revert": "أُرجع", "redo": "أُعيد تجهيز"}[action]
        self.lbl_done.setObjectName("GOk")
        self.lbl_done.style().unpolish(self.lbl_done)
        self.lbl_done.style().polish(self.lbl_done)
        self.lbl_done.setText("{} {} — Ctrl+Z للتراجع".format(word, _n(n)) if n else "لا تغيير")
        self._table_scope = None                       # الحالات تغيّرت ⇒ أعد بناء الجدول (الإشارات تبقى)
        self.refresh()
        return n

    # ── فحص الخط ────────────────────────────────────────────────
    def _pick_font(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "اختر خط اللعبة للقياس والفحص", "", "ملفات الخطوط (*.ttf *.otf *.ttc)")
        if path:
            self.check_font(path)

    def _activate_font(self, path: str):
        changed = str(self.settings.get("font_path") or "") != path
        self.settings["font_path"] = path
        if changed:
            self.settings["width_mode"] = "auto"
            self.settings["pixel_width"] = 0
        save_settings(self.config, self.settings)
        self.opt, self.auto_w, self.basis = options_for(self.entries, self.config)
        if hasattr(self, "spn_width"):
            self.spn_width.blockSignals(True)
            self.spn_width.setSuffix(" بكسل" if self.opt.measure is not None else " حرف")
            self.spn_width.setValue(_control_width(self.opt))
            self.spn_width.blockSignals(False)
        if hasattr(self, "btn_clear_font"):
            self.btn_clear_font.setEnabled(self.opt.measure is not None)
        if hasattr(self, "model"):
            self.model.opt = self.opt
        self.refresh()

    def _clear_font(self):
        self.settings["font_path"] = ""
        self.settings["pixel_width"] = 0
        self.settings["width_mode"] = "auto"
        save_settings(self.config, self.settings)
        self.opt, self.auto_w, self.basis = options_for(self.entries, self.config)
        self.spn_width.blockSignals(True)
        self.spn_width.setSuffix(" حرف")
        self.spn_width.setValue(_control_width(self.opt))
        self.spn_width.blockSignals(False)
        self.btn_clear_font.setEnabled(False)
        self.lbl_font.setObjectName("GDim")
        self.lbl_font.style().unpolish(self.lbl_font)
        self.lbl_font.style().polish(self.lbl_font)
        self.lbl_font.setText("اختياري: اختيار خط اللعبة يفعّل قياس السطر بالبكسل وفحص الحروف")
        if hasattr(self, "model"):
            self.model.opt = self.opt
        self.refresh()

    def check_font(self, path: str) -> dict:
        """يستخدم خط اللعبة للقياس بالبكسل وفحص الحروف التي ستُكتب فعلاً."""
        raw = QRawFont(path, 16)
        if not raw.isValid():
            self._font_result("GBad", "تعذّرت قراءة الخط — يُقبل ‎.ttf‎ و‎.otf‎ و‎.ttc‎")
            return {"valid": False}
        self._activate_font(path)
        texts = []
        for i in range(len(self.entries)):
            t = self.entries[i].get("translated", "") or ""
            st = GA.entry_state(self.entries[i])
            if st == GA.PLAIN:
                texts.append(GA.prepare(t, self.opt))
            elif st != GA.NONE:
                texts.append(t)
        rep = font_report(raw, texts, self.opt)
        name = {"ok": "GOk", "warn": "GWarn", "bad": "GBad", "empty": "GDim"}[rep["level"]]
        msg = "القياس بالبكسل يستخدم خط: {} (حجم مرجعي 16 بكسل)\n{}".format(os.path.basename(path), rep["verdict"])
        try:
            engine = str(self.config.get("engine_profile", "") or "")
        except Exception:                       # noqa: BLE001
            _swallowed()
            engine = ""
        warn = engine_warning(engine)
        if warn:
            msg += ("\n⚠ " + warn)
            if rep["level"] == "ok" and rep["missing"]:
                name = "GWarn"
        self._font_result(name, msg)
        return rep

    def _font_result(self, name, text):
        self.lbl_font.setObjectName(name)
        self.lbl_font.style().unpolish(self.lbl_font)
        self.lbl_font.style().polish(self.lbl_font)
        self.lbl_font.setText(text)


def open_game_arabic(win, entries=None, selected=None, current_index: int = -1) -> GameArabicDialog:
    return GameArabicDialog(win, entries, selected, current_index)

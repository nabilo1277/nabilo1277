#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«المزوّدون ومفاتيح API» — إدارة كل مزوّدي الترجمة من مكان واحد.

ما يراه المستخدم:
  • يساراً: كل المزوّدين مجمّعين (مجاني · ترجمة آلية · ذكاء اصطناعي سحابي · محلي)
    ولكل واحد نقطة حالة وسطر واضح: «متصل · 0.8 ث» / «بلا مفتاح» / «فشل: المفتاح مرفوض».
  • يميناً: تفاصيل المزوّد المختار —
      المفتاح (مخفي افتراضياً · إظهار · لصق · مسح) + فحص فوري لشكل المفتاح
      + «احصل على مفتاح ↗» و«التوثيق ↗»،
      عنوان الخادم (للمحلي/المخصّص)، النموذج + «جلب النماذج» من المزوّد مباشرة،
      «اختبار الاتصال» في الخلفية (زمن الاستجابة + حصة DeepL المتبقية)،
      «استخدمه للترجمة».
  • أسفل: أين تُحفظ المفاتيح (مشفّرة خارج config.json) + «حفظ» / «إلغاء».

المنطق كله خارج Qt: translation_engine/provider_registry.py · ai_providers.py ·
utils/provider_settings.py · utils/secret_store.py.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import Callable, Dict, Optional

from PySide6.QtCore import QRect, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QStyle, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget,
)

from translation_engine import provider_registry as R
from utils import provider_settings as PS

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

TITLE = "المزوّدون ومفاتيح API"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
ROLE_PID = Qt.UserRole + 1
ROLE_HEADER = Qt.UserRole + 2


def _iso(text: str) -> str:
    return _LRI + str(text) + _PDI


def _secs(ms: int) -> str:
    return "{:.1f} ث".format(ms / 1000.0) if ms >= 1000 else "{} ms".format(int(ms))


# ══════════════════════════════════════════════════════════════════
#  عامل خلفية عام (اختبار · جلب النماذج)
# ══════════════════════════════════════════════════════════════════

_LIVE_WORKERS = set()   # مراجع حتى لا يُحذف الخيط قبل انتهائه حتى لو أُغلقت النافذة


class _Worker(QThread):
    done = Signal(object)
    failed = Signal(object)

    def __init__(self, fn: Callable[[], object]):
        super().__init__(None)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as exc:   # يُعرض بالعربية في الواجهة
            _swallowed()
            self.failed.emit(exc)


def _run_async(fn, on_done, on_fail):
    w = _Worker(fn)
    _LIVE_WORKERS.add(w)
    w.done.connect(on_done)
    w.failed.connect(on_fail)
    w.finished.connect(lambda: _LIVE_WORKERS.discard(w))
    w.start()
    return w


def shutdown_workers(timeout_ms: int = 2000) -> None:
    """فصل إشارات خيوط اختبار الاتصال/النماذج وانتظار إنهائها قبل خروج Qt."""
    for w in list(_LIVE_WORKERS):
        try:
            for sig_name in ("done", "failed"):
                sig = getattr(w, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect()
                    except (RuntimeError, TypeError):
                        _swallowed()
            if hasattr(w, "isRunning") and w.isRunning():
                w.quit()
                w.wait(timeout_ms)
        except RuntimeError:
            _swallowed()
        except Exception:
            _swallowed()
        finally:
            _LIVE_WORKERS.discard(w)


def describe_error(exc) -> tuple:
    """(رسالة عربية, تفاصيل تقنية)."""
    cat = getattr(exc, "category", "")
    detail = str(exc)
    if cat:
        return R.error_ar(cat), detail
    low = detail.lower()
    if "timed out" in low or "timeout" in low:
        return R.error_ar("timeout"), detail
    if "connection" in low or "network" in low or "refused" in low:
        return R.error_ar("network"), detail
    return "فشل الاختبار.", detail


# ══════════════════════════════════════════════════════════════════
#  رسم عناصر القائمة
# ══════════════════════════════════════════════════════════════════

class _ProviderDelegate(QStyledItemDelegate):
    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg

    def sizeHint(self, option, index):
        if index.data(ROLE_HEADER):
            return QSize(200, 30)
        return QSize(200, 50)

    def paint(self, p: QPainter, option, index):
        tk = self.dlg._tk
        p.save()
        r = option.rect
        if index.data(ROLE_HEADER):
            f = QFont(option.font)
            f.setPointSizeF(max(7.5, f.pointSizeF() - 1))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(tk["text3"]))
            p.drawText(r.adjusted(14, 8, -8, 0), _LEFT, index.data(Qt.DisplayRole))
            p.restore()
            return
        pid = index.data(ROLE_PID)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(tk["sel"] if selected else tk["bg4"]))
            p.drawRoundedRect(r.adjusted(6, 2, -6, -2), 8, 8)
        color, line = self.dlg._status_for(pid)
        # نقطة الحالة
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(r.left() + 18, r.top() + 15, 9, 9)
        # الاسم
        spec = R.get(pid)
        f = QFont(option.font)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(tk["sel_text"] if selected else tk["text"]))
        name_rect = QRect(r.left() + 36, r.top() + 6, r.width() - 44, 20)
        name = spec.label if spec else pid
        p.drawText(name_rect, _LEFT, name)
        # شارة «حالي»
        if pid == self.dlg._current_pid:
            fm = QFontMetrics(f)
            x = name_rect.left() + fm.horizontalAdvance(name) + 8
            f2 = QFont(option.font)
            f2.setPointSizeF(max(7.0, f2.pointSizeF() - 1.5))
            p.setFont(f2)
            fm2 = QFontMetrics(f2)
            txt = "قيد الاستخدام"
            w = fm2.horizontalAdvance(txt) + 12
            badge = QRect(x, name_rect.top() + 2, w, 16)
            if badge.right() < r.right() - 6:
                p.setBrush(QColor(tk["accent"]))
                p.drawRoundedRect(badge, 8, 8)
                p.setPen(QColor(tk["on_accent"]))
                p.drawText(badge, Qt.AlignCenter, txt)
        # سطر الحالة
        f3 = QFont(option.font)
        f3.setPointSizeF(max(7.0, f3.pointSizeF() - 1))
        p.setFont(f3)
        p.setPen(QColor(tk["text2"] if selected else tk["text3"]))
        sub = QRect(r.left() + 36, r.top() + 26, r.width() - 44, 18)
        p.drawText(sub, _LEFT, QFontMetrics(f3).elidedText(line, Qt.ElideRight, sub.width()))
        p.restore()


# ══════════════════════════════════════════════════════════════════
#  النافذة
# ══════════════════════════════════════════════════════════════════

from .providers_dialog_tester import ProviderTesterMixin


class ProvidersDialog(ProviderTesterMixin, QDialog):
    """use_requested(label) — المستخدم ضغط «استخدمه للترجمة»."""

    use_requested = Signal(str)
    saved = Signal()

    def __init__(self, parent, config, current_label: str = "", focus_pid: str = "", store=None):
        super().__init__(parent)
        self.config = config
        self._store = store
        self._current_pid = R.id_for_label(current_label, "") if current_label else ""
        self._mode = self._theme_mode()
        self._tk = self._tokens()
        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.resize(1000, 700)
        self.setMinimumSize(860, 600)

        # القيم المحفوظة + المعدّلة (لم تُحفظ بعد)
        self._saved: Dict[str, Dict[str, str]] = {s.id: PS.current_values(s.id) for s in R.SPECS}
        self._pending: Dict[str, Dict[str, str]] = {k: dict(v) for k, v in self._saved.items()}
        self._models_cache: Dict[str, list] = {}
        self._busy: Dict[str, str] = {}        # pid → "test" | "models"
        self._session_tests = set()
        self._pid: Optional[str] = None
        self._loading = False

        self._apply_theme()
        self._build()
        start = focus_pid or self._current_pid or "deepl"
        self._select_pid(start if R.get(start) else "google")
        self._update_dirty()

    # ── بيئة ─────────────────────────────────────────────────────
    def _theme_mode(self) -> str:
        w = self.parent()
        while w is not None:
            if hasattr(w, "_ui_mode"):
                return "light" if w._ui_mode == "light" else "dark"
            w = w.parent()
        return "dark"

    def _tokens(self) -> dict:
        try:
            return dict(T.tok(self._mode))
        except Exception:
            _swallowed()
            return {"text": "#e7eaf0", "text2": "#a2abbd", "text3": "#687186", "bg1": "#0f131b",
                    "bg2": "#141924", "bg3": "#1a2030", "bg4": "#212839", "border": "#1f2636",
                    "border2": "#2a3247", "accent": "#4f8cff", "accent_soft": "rgba(79,140,255,0.14)",
                    "on_accent": "#ffffff", "success": "#2fbf71", "warning": "#f2b544",
                    "danger": "#f05d5e", "sel": "#1d3560", "sel_text": "#ffffff", "teal": "#2dd4bf",
                    "success_soft": "rgba(47,191,113,0.14)", "danger_soft": "rgba(240,93,94,0.14)",
                    "warning_soft": "rgba(242,181,68,0.14)", "muted": "#5b6478"}

    def store(self):
        if self._store is None:
            from utils.secret_store import get_store
            self._store = get_store()
        return self._store

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = self._tk
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QListWidget#PList { background: %(bg2)s; border: 1px solid %(border)s;
                                    border-radius: 12px; padding: 6px 0; outline: none; }
                QFrame#PCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QLabel#PTitle { font-size: 16pt; font-weight: 700; background: transparent; }
                QLabel#PDesc { color: %(text2)s; background: transparent; }
                QLabel#PSection { color: %(text2)s; font-size: 9pt; font-weight: 600; background: transparent; }
                QLabel#PNote { color: %(text3)s; font-size: 8.5pt; background: transparent; }
                QLabel#PBadge { background: %(accent_soft)s; color: %(accent)s; border-radius: 9px;
                                padding: 2px 10px; font-size: 8.5pt; font-weight: 600; }
                QLabel#PHead { font-size: 15pt; font-weight: 700; background: transparent; }
                QLabel#PSub { color: %(text2)s; background: transparent; }
                QFrame#PResult { border-radius: 10px; }
                QLineEdit#PKey { font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono"; }
                QToolButton#PIconBtn { background: %(bg3)s; border: 1px solid %(border2)s; border-radius: 8px;
                                       padding: 0; }
                QToolButton#PIconBtn:hover { background: %(bg4)s; }
                QProgressBar#PUsage { background: %(bg3)s; border: none; border-radius: 4px; max-height: 8px; }
                QProgressBar#PUsage::chunk { background: %(accent)s; border-radius: 4px; }
            """ % tk)
        except Exception:
            _swallowed()

    # ── أدوات بناء ───────────────────────────────────────────────
    def _btn(self, text, icon=None, variant="ghost", h=34):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                k = {"primary": "on_accent", "success": "on_accent"}.get(variant, "text2")
                b.setIcon(_icon(icon, self._tk[k], 16, disabled_color=self._tk["text3"]))
                b.setIconSize(QSize(16, 16))
            except Exception:
                _swallowed()
        return b

    def _icon_btn(self, icon, tip, size=34):
        b = QToolButton()
        b.setObjectName("PIconBtn")
        b.setFixedSize(size, size)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        if _icon is not None:
            b.setIcon(_icon(icon, self._tk["text2"], 16))
            b.setIconSize(QSize(16, 16))
        return b

    def _label(self, text="", name=None, wrap=False):
        l = QLabel(text)
        if name:
            l.setObjectName(name)
        l.setAlignment(_LEFT)
        l.setWordWrap(wrap)
        return l

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(42, 42)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("key", self._tk["accent"], 22))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tk["accent_soft"]))
            head.addWidget(badge)
        tv = QVBoxLayout()
        tv.setSpacing(2)
        tv.addWidget(self._label(TITLE, "PHead"))
        n_keys = sum(1 for pid in R.KEY_IDS if self._saved[pid]["key"])
        self.lbl_sub = self._label("{} مزوّداً — {} بمفتاح محفوظ".format(
            _iso(len(R.SPECS)), _iso(n_keys)), "PSub")
        tv.addWidget(self.lbl_sub)
        head.addLayout(tv, 1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)

        self.lst = QListWidget()
        self.lst.setObjectName("PList")
        self.lst.setFixedWidth(300)
        self.lst.setMouseTracking(True)
        self.lst.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lst.setItemDelegate(_ProviderDelegate(self))
        self.lst.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        group = None
        for spec in R.SPECS:
            if spec.group != group:
                group = spec.group
                h = QListWidgetItem(R.GROUP_LABELS_AR[group])
                h.setData(ROLE_HEADER, True)
                h.setFlags(Qt.NoItemFlags)
                self.lst.addItem(h)
            it = QListWidgetItem(spec.label)
            it.setData(ROLE_PID, spec.id)
            self.lst.addItem(it)
        self.lst.currentItemChanged.connect(self._on_item_changed)
        body.addWidget(self.lst)

        self.card = QFrame()
        self.card.setObjectName("PCard")
        cv = QVBoxLayout(self.card)
        cv.setContentsMargins(22, 18, 22, 18)
        cv.setSpacing(10)

        # العنوان + الشارات
        th = QHBoxLayout()
        th.setSpacing(10)
        self.lbl_title = self._label("", "PTitle")
        th.addWidget(self.lbl_title)
        self.lbl_group = self._label("", "PBadge")
        th.addWidget(self.lbl_group)
        th.addStretch(1)
        cv.addLayout(th)
        self.lbl_desc = self._label("", "PDesc", wrap=True)
        cv.addWidget(self.lbl_desc)

        # المفتاح
        self.sec_key = QWidget()
        kv = QVBoxLayout(self.sec_key)
        kv.setContentsMargins(0, 6, 0, 0)
        kv.setSpacing(6)
        self.lbl_key_title = self._label("مفتاح API", "PSection")
        kv.addWidget(self.lbl_key_title)
        kr = QHBoxLayout()
        kr.setSpacing(6)
        self.ed_key = QLineEdit()
        self.ed_key.setObjectName("PKey")
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_key.setFixedHeight(34)
        self.ed_key.setLayoutDirection(Qt.LeftToRight)
        self.ed_key.textChanged.connect(self._on_key_edited)
        kr.addWidget(self.ed_key, 1)
        self.btn_eye = self._icon_btn("eye", "إظهار/إخفاء المفتاح")
        self.btn_eye.setCheckable(True)
        self.btn_eye.toggled.connect(self._toggle_eye)
        kr.addWidget(self.btn_eye)
        self.btn_paste = self._icon_btn("clipboard", "لصق من الحافظة")
        self.btn_paste.clicked.connect(self._paste_key)
        kr.addWidget(self.btn_paste)
        self.btn_clear = self._icon_btn("trash", "مسح المفتاح")
        self.btn_clear.clicked.connect(lambda: self.ed_key.clear())
        kr.addWidget(self.btn_clear)
        kv.addLayout(kr)
        self.lbl_key_hint = self._label("", "PNote", wrap=True)
        kv.addWidget(self.lbl_key_hint)
        lr = QHBoxLayout()
        lr.setSpacing(8)
        self.btn_get_key = self._btn("احصل على مفتاح", "external", "ghost", 30)
        self.btn_get_key.clicked.connect(lambda: self._open_url("key_url"))
        lr.addWidget(self.btn_get_key)
        self.btn_docs = self._btn("التوثيق والنماذج", "external", "ghost", 30)
        self.btn_docs.clicked.connect(lambda: self._open_url("docs_url"))
        lr.addWidget(self.btn_docs)
        lr.addStretch(1)
        kv.addLayout(lr)
        cv.addWidget(self.sec_key)

        # عنوان الخادم
        self.sec_url = QWidget()
        uv = QVBoxLayout(self.sec_url)
        uv.setContentsMargins(0, 6, 0, 0)
        uv.setSpacing(6)
        uv.addWidget(self._label("عنوان الخادم", "PSection"))
        ur = QHBoxLayout()
        ur.setSpacing(6)
        self.ed_url = QLineEdit()
        self.ed_url.setFixedHeight(34)
        self.ed_url.setLayoutDirection(Qt.LeftToRight)
        self.ed_url.textChanged.connect(self._on_url_edited)
        ur.addWidget(self.ed_url, 1)
        self.btn_url_reset = self._icon_btn("undo", "العنوان الافتراضي")
        self.btn_url_reset.clicked.connect(self._reset_url)
        ur.addWidget(self.btn_url_reset)
        uv.addLayout(ur)
        cv.addWidget(self.sec_url)

        # النموذج
        self.sec_model = QWidget()
        mv = QVBoxLayout(self.sec_model)
        mv.setContentsMargins(0, 6, 0, 0)
        mv.setSpacing(6)
        mv.addWidget(self._label("النموذج", "PSection"))
        mr = QHBoxLayout()
        mr.setSpacing(6)
        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.setFixedHeight(34)
        self.cmb_model.setLayoutDirection(Qt.LeftToRight)
        self.cmb_model.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_model.setMaxVisibleItems(18)
        self.cmb_model.editTextChanged.connect(self._on_model_edited)
        mr.addWidget(self.cmb_model, 1)
        self.btn_models = self._btn("جلب النماذج", "refresh", "ghost", 34)
        self.btn_models.setToolTip("اقرأ قائمة النماذج المتاحة لحسابك من المزوّد مباشرة")
        self.btn_models.clicked.connect(self._fetch_models)
        mr.addWidget(self.btn_models)
        mv.addLayout(mr)
        self.lbl_model_note = self._label("", "PNote", wrap=True)
        mv.addWidget(self.lbl_model_note)
        cv.addWidget(self.sec_model)

        # الاختبار
        tr = QHBoxLayout()
        tr.setSpacing(8)
        tr.setContentsMargins(0, 8, 0, 0)
        self.btn_test = self._btn("اختبار الاتصال", "zap", "primary", 36)
        self.btn_test.clicked.connect(self._test)
        tr.addWidget(self.btn_test)
        self.btn_use = self._btn("استخدمه للترجمة", "check", "ghost", 36)
        self.btn_use.clicked.connect(self._use_current)
        tr.addWidget(self.btn_use)
        tr.addStretch(1)
        cv.addLayout(tr)

        self.res = QFrame()
        self.res.setObjectName("PResult")
        rv = QVBoxLayout(self.res)
        rv.setContentsMargins(14, 10, 14, 10)
        rv.setSpacing(4)
        rh = QHBoxLayout()
        rh.setSpacing(8)
        self.res_icon = QLabel()
        self.res_icon.setFixedSize(18, 18)
        rh.addWidget(self.res_icon)
        self.res_text = self._label("", None, wrap=True)
        self.res_text.setStyleSheet("font-weight:600; background:transparent;")
        rh.addWidget(self.res_text, 1)
        rv.addLayout(rh)
        self.res_detail = self._label("", "PNote", wrap=True)
        self.res_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rv.addWidget(self.res_detail)
        self.usage_bar = QProgressBar()
        self.usage_bar.setObjectName("PUsage")
        self.usage_bar.setTextVisible(False)
        self.usage_bar.setFixedHeight(8)
        rv.addWidget(self.usage_bar)
        self.res.setVisible(False)
        cv.addWidget(self.res)
        cv.addStretch(1)
        body.addWidget(self.card, 1)
        root.addLayout(body, 1)

        # الذيل
        foot = QHBoxLayout()
        foot.setSpacing(8)
        if _pixmap is not None:
            sh = QLabel()
            sh.setPixmap(_pixmap("shield", self._tk["success"], 16))
            foot.addWidget(sh)
        try:
            sec = self.store().describe_ar()
        except Exception:
            _swallowed()
            sec = ""
        self.lbl_security = self._label(sec, "PNote")
        foot.addWidget(self.lbl_security, 1)
        self.lbl_dirty = self._label("", "PNote")
        self.lbl_dirty.setStyleSheet("color:{}; background:transparent;".format(self._tk["warning"]))
        foot.addWidget(self.lbl_dirty)
        self.btn_cancel = self._btn("إلغاء", None, "ghost", 36)
        self.btn_cancel.clicked.connect(self.reject)
        foot.addWidget(self.btn_cancel)
        self.btn_save = self._btn("حفظ", "save", "primary", 36)
        self.btn_save.setMinimumWidth(110)
        self.btn_save.clicked.connect(self._save)
        foot.addWidget(self.btn_save)
        root.addLayout(foot)

    # ── الحالة في القائمة ────────────────────────────────────────
    def _status_for(self, pid: str):
        tk = self._tk
        spec = R.get(pid)
        if spec is None:
            return tk["muted"], ""
        pend = self._pending.get(pid, {})
        saved = self._saved.get(pid, {})
        busy = self._busy.get(pid)
        if busy == "test":
            return tk["accent"], "جارٍ الاختبار…"
        if busy == "models":
            return tk["accent"], "جارٍ جلب النماذج…"
        key = pend.get("key", "")
        masked = R.mask_key(key)
        st = PS.get_status(self.config, pid)
        if (spec.needs_key or spec.key_optional) and key != saved.get("key", ""):
            return tk["accent"], ("مفتاح جديد — غير محفوظ" if key else "سيُحذف المفتاح عند الحفظ")
        if spec.needs_key and not key:
            return tk["muted"], "بلا مفتاح"
        # العربية أولاً (اتجاه السطر يتبع أول حرف) والمفتاح المقنّع في الآخر
        suffix = (" · " + _iso(masked)) if masked else ""
        if st:
            if st.get("ok"):
                return tk["success"], "متصل {} · {}{}".format(
                    PS.ago_ar(st.get("ts", 0)), _iso(_secs(st.get("ms", 0))), suffix)
            return tk["danger"], "فشل: {}{}".format((st.get("msg", "") or "").split(" — ")[0], suffix)
        if spec.group == R.FREE:
            return tk["teal"], "لا يحتاج مفتاحاً"
        if spec.group == R.LOCAL and not spec.needs_key:
            return tk["warning"], "على جهازك — لم يُختبر"
        return tk["warning"], "مفتاح محفوظ — لم يُختبر{}".format(suffix)

    def _repaint_list(self):
        self.lst.viewport().update()

    # ── التنقل ───────────────────────────────────────────────────
    def _select_pid(self, pid: str):
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            if it.data(ROLE_PID) == pid:
                self.lst.setCurrentItem(it)
                return

    def _on_item_changed(self, cur, prev):
        if cur is None or cur.data(ROLE_HEADER):
            return
        self._load(cur.data(ROLE_PID))

    def current_pid(self) -> Optional[str]:
        return self._pid

    def _load(self, pid: str):
        spec = R.get(pid)
        if spec is None:
            return
        self._pid = pid
        self._loading = True
        try:
            pend = self._pending[pid]
            self.lbl_title.setText(spec.label)
            self.lbl_group.setText(R.GROUP_LABELS_AR[spec.group])
            self.lbl_desc.setText(spec.description_ar)

            has_key = spec.needs_key or spec.key_optional
            self.sec_key.setVisible(has_key)
            self.lbl_key_title.setText("مفتاح API" + ("" if spec.needs_key else " (اختياري)"))
            self.ed_key.setText(pend.get("key", ""))
            self.ed_key.setPlaceholderText(spec.key_hint or "الصق المفتاح هنا")
            self.btn_eye.setChecked(False)
            self.btn_get_key.setVisible(bool(spec.key_url))
            self.btn_docs.setVisible(bool(spec.docs_url))

            self.sec_url.setVisible(spec.url_editable)
            self.ed_url.setText(pend.get("url", "") or spec.base_url)
            self.ed_url.setPlaceholderText(spec.base_url)

            show_models = spec.has_models
            self.sec_model.setVisible(show_models)
            if show_models:
                self.cmb_model.blockSignals(True)
                self.cmb_model.clear()
                items = list(self._models_cache.get(pid) or spec.models)
                cur = pend.get("model", "")
                if cur and cur not in items:
                    items.insert(0, cur)
                self.cmb_model.addItems(items)
                self.cmb_model.setEditText(cur)
                self.cmb_model.lineEdit().setPlaceholderText(
                    "أول نموذج محمّل" if pid == "lm_studio" else "اسم النموذج")
                self.cmb_model.blockSignals(False)
                self._update_model_note()
            if not has_key and spec.group == R.FREE:
                self.btn_docs.setVisible(False)
            if not has_key and spec.docs_url and spec.group != R.FREE:
                # المحلي: زر التوثيق داخل قسم المفتاح مخفي ⇒ نضعه في الملاحظة
                pass
            self.btn_use.setEnabled(pid != self._current_pid)
            self.btn_use.setText("قيد الاستخدام" if pid == self._current_pid else "استخدمه للترجمة")
            self._update_key_hint()
            self._show_last_status()
            self._update_busy_ui()
        finally:
            self._loading = False

    # ── تعديل الحقول ─────────────────────────────────────────────
    def _on_key_edited(self, text):
        if self._loading or not self._pid:
            return
        self._pending[self._pid]["key"] = text.strip()
        self._update_key_hint()
        self._update_dirty()
        self._repaint_list()

    def _on_url_edited(self, text):
        if self._loading or not self._pid:
            return
        self._pending[self._pid]["url"] = text.strip()
        self._update_dirty()

    def _on_model_edited(self, text):
        if self._loading or not self._pid:
            return
        self._pending[self._pid]["model"] = text.strip()
        self._update_model_note()
        self._update_dirty()

    def _reset_url(self):
        spec = R.get(self._pid)
        if spec:
            self.ed_url.setText(spec.base_url)

    def _toggle_eye(self, on):
        self.ed_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)
        if _icon is not None:
            self.btn_eye.setIcon(_icon("eye_off" if on else "eye", self._tk["text2"], 16))

    def _paste_key(self):
        try:
            text = (QGuiApplication.clipboard().text() or "").strip()
        except Exception:
            _swallowed()
            text = ""
        if text:
            self.ed_key.setText(text)

    def _open_url(self, attr):
        spec = R.get(self._pid)
        url = getattr(spec, attr, "") if spec else ""
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _update_key_hint(self):
        spec = R.get(self._pid)
        if spec is None:
            return
        state, msg = R.check_key_format(self._pid, self.ed_key.text())
        if state == "empty":
            if spec.needs_key:
                msg = "لا يوجد مفتاح — اضغط «احصل على مفتاح» ثم الصقه هنا."
                color = self._tk["text3"]
            else:
                msg = "اتركه فارغاً إن كان الخادم لا يطلب مفتاحاً."
                color = self._tk["text3"]
        elif state == "warn":
            color = self._tk["warning"]
        else:
            color = self._tk["success"]
        self.lbl_key_hint.setText(msg)
        self.lbl_key_hint.setStyleSheet("color:{}; background:transparent; font-size:8.5pt;".format(color))
        self.lbl_key_hint.setVisible(bool(msg))

    def _update_model_note(self):
        spec = R.get(self._pid)
        if spec is None:
            return
        n = len(self._models_cache.get(self._pid) or [])
        parts = []
        if n:
            parts.append("{} نموذجاً متاحاً لحسابك.".format(_iso(n)))
        model = self.cmb_model.currentText().strip()
        fb = [m for m in spec.fallback_models if m and m != model]
        if fb and self._pid != "openrouter":
            parts.append("إن أُوقف النموذج يُجرَّب تلقائياً: " + "، ".join(_iso(m) for m in fb[:3]))
        if self._pid == "lm_studio":
            parts.append("الحرارة والحد الأقصى والبرومبت المخصّص في «الإعدادات».")
        if not model and self._pid in ("ollama", "custom_openai"):
            parts.append("اختر نموذجاً — أو اضغط «اختبار الاتصال» وسيُختار أول نموذج متاح.")
        self.lbl_model_note.setText("  ".join(parts))
        self.lbl_model_note.setVisible(bool(parts))

    def _update_dirty(self):
        n = len(self._changed())
        self.lbl_dirty.setText("تغييرات غير محفوظة ({})".format(_iso(n)) if n else "")
        self.btn_save.setEnabled(bool(n))

    def _changed(self) -> Dict[str, Dict[str, str]]:
        out = {}
        for pid, pend in self._pending.items():
            saved = self._saved[pid]
            spec = R.get(pid)
            diff = {}
            if (spec.needs_key or spec.key_optional) and pend.get("key", "") != saved.get("key", ""):
                diff["key"] = pend.get("key", "")
            if spec.has_models and pend.get("model", "") != saved.get("model", ""):
                diff["model"] = pend.get("model", "")
            if spec.url_editable and (pend.get("url", "") or spec.base_url).rstrip("/") != \
                    (saved.get("url", "") or spec.base_url).rstrip("/"):
                diff["url"] = pend.get("url", "")
            if diff:
                out[pid] = diff
        return out

    # ── نتيجة الاختبار ───────────────────────────────────────────
    def _save(self, close: bool = True) -> bool:
        changes = self._changed()
        if changes:
            try:
                PS.save_values(self.config, changes, store=self.store())
            except Exception as exc:
                QMessageBox.warning(self, TITLE, "تعذّر حفظ المفاتيح:\n{}".format(exc))
                return False
            for pid, diff in changes.items():
                if "key" in diff and pid not in self._session_tests:
                    PS.set_status(self.config, pid, None, save=False)
                self._saved[pid] = PS.current_values(pid)
                self._pending[pid] = dict(self._saved[pid])
            try:
                self.config.save()
            except Exception:
                _swallowed()
            self.saved.emit()
        n_keys = sum(1 for pid in R.KEY_IDS if self._saved[pid]["key"])
        self.lbl_sub.setText("{} مزوّداً — {} بمفتاح محفوظ".format(_iso(len(R.SPECS)), _iso(n_keys)))
        self._update_dirty()
        self._repaint_list()
        if close:
            self.accept()
        return True

    def reject(self):
        changes = self._changed()
        if changes:
            box = QMessageBox(self)
            box.setWindowTitle(TITLE)
            box.setText("لديك تغييرات غير محفوظة في {} مزوّد. هل تحفظها؟".format(_iso(len(changes))))
            b_save = box.addButton("حفظ", QMessageBox.AcceptRole)
            b_drop = box.addButton("تجاهل التغييرات", QMessageBox.DestructiveRole)
            box.addButton("إلغاء", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is b_save:
                if self._save(close=False):
                    super().reject()
                return
            if box.clickedButton() is not b_drop:
                return
            # تجاهل ⇒ امسح حالات الاختبار التي تخص مفاتيح لم تُحفظ
            for pid, diff in changes.items():
                if "key" in diff and pid in self._session_tests:
                    PS.set_status(self.config, pid, None, save=False)
            try:
                self.config.save()
            except Exception:
                _swallowed()
        super().reject()

    # للاختبارات
    def set_field(self, pid, key=None, model=None, url=None):
        self._select_pid(pid)
        if key is not None:
            self.ed_key.setText(key)
        if model is not None:
            self.cmb_model.setEditText(model)
        if url is not None:
            self.ed_url.setText(url)


def open_providers_dialog(parent, config, current_label="", focus_pid="", on_use=None, on_saved=None):
    dlg = ProvidersDialog(parent, config, current_label, focus_pid)
    if on_use:
        dlg.use_requested.connect(on_use)
    if on_saved:
        dlg.saved.connect(on_saved)
    dlg.exec()
    return dlg

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
القاموس — نافذة احترافية بديلة لـ «Glossary Manager» القديم.

ما يراه المستخدم:
  1) رأس: «القاموس» + مفتاح تفعيل، وتنبيه واضح حين يكون معطّلاً.
  2) ثلاث بطاقات: عدد المصطلحات · المستخدم منها في الملف المفتوح · الأسطر التي تحتاج تطبيقاً.
  3) شريط إضافة سريع: الأصل → الترجمة [إضافة] — يكتشف المكرّر ويحوّل الزر إلى «تحديث».
  4) بحث فوري + فلاتر (الكل / في الملف / يحتاج تطبيق) + استيراد/تصدير.
  5) جدول: المصطلح · الترجمة · مرات الظهور في الملف · الحالة — تعديل مباشر بالنقر المزدوج،
     حذف بـ Delete مع «تراجع» فوري.
  6) «تطبيق على الملف»: يصحّح الأسطر التي بقي فيها المصطلح الإنجليزي (لقطة تراجع واحدة — Ctrl+Z).

منطق القاموس نفسه (translation_engine/glossary.py) لم يتغيّر: نفس الملف glossary.json،
نفس المطابقة (حدود الكلمات، بلا حساسية لحالة الأحرف)، ونفس حماية الوسوم والمتغيرات.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.glossary_helpers import (  # noqa: F401 — re-exported for callers/tests
    _AR_RE,
    _STOP,
    _WORD_RE,
    _clean_text,
    _strip_punct,
    _term_pattern,
    apply_term,
    compute_usage,
    compute_usage_and_pending,
    leftover_count,
    pending_lines_count,
    suggest_terms,
)

import os
import threading
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QFileDialog,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPushButton, QStackedWidget,
                               QTableView, QToolButton, QVBoxLayout)

from ui.glossary_add_dialog import AddTermDialog  # noqa: F401 — re-exported
from ui.glossary_dialog_actions import GlossaryActionsMixin, _ASYNC_THRESHOLD  # noqa: F401 — إعادة تصدير
from ui.glossary_widgets import (  # noqa: F401 — re-exported
    COL_HITS,
    COL_SRC,
    COL_STATE,
    COL_TGT,
    HEADERS,
    TITLE,
    StateDelegate,
    StatCard,
    TermFilter,
    TermModel,
    ToggleSwitch,
    _LEFT,
    theme_mode_for,
    theme_token,
)

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None


# ══════════════════════════════════════════════════════════════════
#  عامل الخلفية + الحوار
# ══════════════════════════════════════════════════════════════════



class _UsageWorker(QObject):
    done = Signal(int, dict, int)  # (gen, usage_dict, pending_lines)

    def __init__(self, gen: int, terms: Dict[str, str], entries, cancel_ev: threading.Event):
        super().__init__()
        self._gen = gen
        self._terms = terms
        self._entries = entries
        self._cancel_ev = cancel_ev

    @Slot()
    def run(self):
        try:
            usage, pend = compute_usage_and_pending(
                self._terms, self._entries, cancel_check=self._cancel_ev.is_set
            )
            if not self._cancel_ev.is_set():
                self.done.emit(self._gen, usage, pend)
        except Exception:
            _swallowed()


class GlossaryDialog(GlossaryActionsMixin, QDialog):
    """القاموس: إضافة · بحث · تعديل مباشر · استخدام المصطلحات في الملف · تطبيق."""

    entries_changed = Signal()

    def __init__(self, parent=None, glossary=None, entries=None):
        super().__init__(parent)
        if glossary is None:
            from translation_engine.glossary import get_glossary
            glossary = get_glossary()
        self.glossary = glossary
        self.entries = entries if entries is not None else []
        self._mode = self._theme_mode()
        self._last_deleted: Dict[str, str] = {}
        self.usage: Dict[str, List[int]] = {}
        self.pending_lines: int = 0
        self._usage_gen: int = 0
        self._usage_thread: Optional[QThread] = None
        self._usage_worker: Optional[_UsageWorker] = None
        self._usage_cancel: Optional[threading.Event] = None
        self._pending_keep_src: Optional[str] = None
        self._hint_hits_cache: Dict[tuple, int] = {}
        self._closing: bool = False

        self._hint_timer = QTimer(self)
        self._hint_timer.setSingleShot(True)
        self._hint_timer.setInterval(220)
        self._hint_timer.timeout.connect(self._run_deferred_add_hint)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(lambda: self._on_search(self.txt_search.text()))

        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.resize(980, 700)
        self.setMinimumSize(760, 520)
        self._apply_theme()
        self._build()
        self.refresh()

    # ── بيئة ─────────────────────────────────────────────────────
    def _theme_mode(self) -> str:
        return theme_mode_for(self)

    def _tok(self, key, default="#8a94a8"):
        return theme_token(self._mode, key, default)

    @property
    def colors(self) -> Dict[str, str]:
        keys = ("text", "text2", "text3", "success", "warning", "danger", "accent", "bg4", "bg3")
        return {k: self._tok(k) for k in keys}

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QFrame#StatCardG { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QLabel#StatValueG { font-size: 17pt; font-weight: 700; background: transparent; }
                QLabel#StatCaptionG { color: %(text2)s; font-size: 8.5pt; background: transparent; }
                QFrame#AddBar { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QFrame#AddBar QLineEdit { min-height: 34px; }
                QLabel#GTitle { font-size: 15pt; font-weight: 700; background: transparent; }
                QLabel#GSub { color: %(text2)s; background: transparent; }
                QLabel#Banner { background: %(warning_soft)s; color: %(warning)s; border-radius: 8px;
                                padding: 8px 12px; font-weight: 600; }
                QLabel#AddHint { font-size: 8.5pt; background: transparent; }
                QPushButton#Seg { background: transparent; border: 1px solid transparent; color: %(text2)s;
                                  border-radius: 8px; padding: 4px 12px; font-weight: 500; }
                QPushButton#Seg:hover { background: %(bg3)s; color: %(text)s; }
                QPushButton#Seg:checked { background: %(accent_soft)s; color: %(accent)s;
                                          border-color: %(accent_line)s; font-weight: 600; }
                QTableView#Terms { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px;
                                   gridline-color: transparent; alternate-background-color: %(row_alt)s;
                                   selection-background-color: %(sel)s; selection-color: %(sel_text)s; }
                QTableView#Terms::item { padding: 0 10px; border: none; }
                QTableView#Terms QLineEdit { border: 1px solid %(accent)s; border-radius: 4px;
                                             padding: 0 6px; background: %(bg3)s; }
                QHeaderView::section { background: %(bg2)s; color: %(text3)s; border: none;
                                       border-bottom: 1px solid %(border)s; padding: 8px 10px;
                                       font-size: 8.5pt; font-weight: 600; }
                QToolButton::menu-indicator { image: none; width: 0; }
                QToolButton[variant="ghost"] { padding: 0 10px; }
                QLabel#EmptyG { color: %(text3)s; font-size: 10.5pt; background: transparent; }
            """ % tk)
        except Exception:
            _swallowed()

    def _btn(self, text, icon=None, variant="ghost", h=34, key=None):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                k = key or {"primary": "on_accent", "success": "on_accent",
                            "danger": "danger"}.get(variant, "text2")
                b.setIcon(_icon(icon, self._tok(k), 16, disabled_color=self._tok("text3")))
                b.setIconSize(QSize(16, 16))
            except Exception:
                _swallowed()
        return b

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(12)

        # الرأس
        head = QHBoxLayout()
        head.setSpacing(12)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(40, 40)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("book", self._tok("warning"), 22))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("warning_soft")))
            head.addWidget(badge)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(TITLE)
        t.setObjectName("GTitle")
        t.setAlignment(_LEFT)
        s = QLabel("مصطلحات ثابتة تُفرض على كل ترجمة وتُحقن تلقائياً في برومبت مزوّدي الـ API — بلا حساسية لحالة الأحرف، ولا تمسّ الوسوم والمتغيرات")
        s.setObjectName("GSub")
        s.setAlignment(_LEFT)
        col.addWidget(t)
        col.addWidget(s)
        head.addLayout(col, 1)
        self.lbl_switch = QLabel()
        self.lbl_switch.setStyleSheet("font-weight:600; background:transparent;")
        self.sw_enabled = ToggleSwitch(self.colors)
        self.sw_enabled.setChecked(bool(getattr(self.glossary, "enabled", True)))
        self.sw_enabled.toggled.connect(self._on_toggle)
        self.sw_enabled.setToolTip("تفعيل/تعطيل فرض القاموس على الترجمة")
        head.addWidget(self.lbl_switch)
        head.addWidget(self.sw_enabled)
        root.addLayout(head)

        self.banner = QLabel("القاموس معطّل — لن تُفرض المصطلحات على الترجمات الجديدة حتى تفعّله.")
        self.banner.setObjectName("Banner")
        self.banner.setAlignment(_LEFT)
        root.addWidget(self.banner)

        # البطاقات
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.card_total = StatCard("مصطلح في القاموس", self._tok("text"))
        self.card_used = StatCard("مستخدم في الملف المفتوح", self._tok("accent"))
        self.card_pending = StatCard("سطر يحتاج تطبيق القاموس", self._tok("warning"))
        for c in (self.card_total, self.card_used, self.card_pending):
            cards.addWidget(c)
        root.addLayout(cards)

        # شريط الإضافة
        bar = QFrame()
        bar.setObjectName("AddBar")
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(14, 12, 14, 10)
        bv.setSpacing(6)
        cap = QLabel("إضافة مصطلح")
        cap.setObjectName("SectionLabel")
        cap.setAlignment(_LEFT)
        bv.addWidget(cap)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.src_entry = QLineEdit()
        self.src_entry.setPlaceholderText("المصطلح الأصلي (كما يظهر في اللعبة)")
        self.src_entry.setLayoutDirection(Qt.LeftToRight)
        self.src_entry.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        self.tgt_entry = QLineEdit()
        self.tgt_entry.setPlaceholderText("الترجمة العربية الثابتة")
        arrow = QLabel()
        if _pixmap is not None:
            arrow.setPixmap(_pixmap("chevron-right", self._tok("text3"), 16))
        arrow.setStyleSheet("background:transparent;")
        self.btn_add = self._btn("إضافة", "plus", "primary", 36)
        self.btn_add.setMinimumWidth(110)
        self.btn_add.clicked.connect(self.add_from_fields)
        row.addWidget(self.src_entry, 1)
        row.addWidget(arrow)
        row.addWidget(self.tgt_entry, 1)
        row.addWidget(self.btn_add)
        bv.addLayout(row)
        self.lbl_add_hint = QLabel("اضغط Enter للانتقال إلى الترجمة، ثم Enter للإضافة")
        self.lbl_add_hint.setObjectName("AddHint")
        self.lbl_add_hint.setAlignment(_LEFT)
        bv.addWidget(self.lbl_add_hint)
        root.addWidget(bar)
        self.src_entry.returnPressed.connect(self.tgt_entry.setFocus)
        self.tgt_entry.returnPressed.connect(self.add_from_fields)
        self.src_entry.textChanged.connect(self._update_add_hint)
        self.tgt_entry.textChanged.connect(self._update_add_hint)

        # شريط الأدوات
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("ابحث في المصطلحات أو الترجمات…")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedHeight(34)
        self.txt_search.setMaximumWidth(320)
        if _icon is not None:
            self.txt_search.addAction(_icon("search", self._tok("text3"), 15), QLineEdit.LeadingPosition)
        tools.addWidget(self.txt_search, 1)
        tools.addSpacing(6)
        self.seg_group = QButtonGroup(self)
        self.seg_group.setExclusive(True)
        self.seg = {}
        for key in ("all", "in_file", "pending"):
            b = QPushButton()
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setFixedHeight(30)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self._set_mode(k))
            self.seg_group.addButton(b)
            self.seg[key] = b
            tools.addWidget(b)
        self.seg["all"].setChecked(True)
        tools.addStretch()

        self.btn_io = QToolButton()
        self.btn_io.setText("استيراد / تصدير")
        self.btn_io.setProperty("variant", "ghost")
        self.btn_io.setPopupMode(QToolButton.InstantPopup)
        self.btn_io.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_io.setFixedHeight(34)
        self.btn_io.setCursor(Qt.PointingHandCursor)
        if _icon is not None:
            self.btn_io.setIcon(_icon("download", self._tok("text2"), 16))
        m = QMenu(self.btn_io)
        m.addAction("استيراد من ملف (JSON / TXT)…", self._import)
        m.addSeparator()
        m.addAction("تصدير JSON…", lambda: self._export("json"))
        m.addAction("تصدير نصّي (English = عربي)…", lambda: self._export("txt"))
        self.btn_io.setMenu(m)
        tools.addWidget(self.btn_io)

        self.btn_reload = QToolButton()
        self.btn_reload.setProperty("variant", "ghost")
        self.btn_reload.setFixedSize(34, 34)
        self.btn_reload.setCursor(Qt.PointingHandCursor)
        self.btn_reload.setToolTip("إعادة تحميل القاموس من الملف (F5)")
        if _icon is not None:
            self.btn_reload.setIcon(_icon("refresh", self._tok("text2"), 16))
        self.btn_reload.clicked.connect(self._reload_from_file)
        tools.addWidget(self.btn_reload)

        self.btn_more = QToolButton()
        self.btn_more.setProperty("variant", "ghost")
        self.btn_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_more.setFixedSize(34, 34)
        self.btn_more.setCursor(Qt.PointingHandCursor)
        self.btn_more.setToolTip("المزيد")
        if _icon is not None:
            self.btn_more.setIcon(_icon("more", self._tok("text2"), 16))
        mm = QMenu(self.btn_more)
        act_open_dir = mm.addAction("فتح مجلد القاموس…", self._open_glossary_folder)
        act_reload = mm.addAction("إعادة تحميل من الملف (F5)", self._reload_from_file)
        act_extract = mm.addAction("استخراج مصطلحات من الملف تلقائياً…", self._open_extractor)
        act_extract.setEnabled(bool(self.entries))
        act_clean_al = mm.addAction("تنظيف «الـ» الزائدة من المصطلحات…", self._strip_redundant_al_from_glossary)
        if _icon is not None:
            act_open_dir.setIcon(_icon("folder-open", self._tok("text2"), 15))
            act_reload.setIcon(_icon("refresh", self._tok("text2"), 15))
            act_extract.setIcon(_icon("sparkles", self._tok("warning"), 15))
            act_clean_al.setIcon(_icon("filter", self._tok("accent"), 15))
        mm.addSeparator()
        mm.addAction("استعادة القاموس الافتراضي للألعاب…", self._reset_defaults)
        mm.addAction("حذف كل المصطلحات…", self._clear_all)
        self.btn_more.setMenu(mm)
        tools.addWidget(self.btn_more)
        root.addLayout(tools)
        self.txt_search.textChanged.connect(lambda _t: self._search_timer.start())

        # الجدول
        self.model = TermModel(self)
        self.model.colors = self.colors
        self.model.edit_requested.connect(self._on_edit)
        self.proxy = TermFilter(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setObjectName("Terms")
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(COL_SRC, Qt.AscendingOrder)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setWordWrap(False)
        self.table.setFocusPolicy(Qt.StrongFocus)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(COL_SRC, QHeaderView.Stretch)
        hh.setSectionResizeMode(COL_TGT, QHeaderView.Stretch)
        hh.setSectionResizeMode(COL_HITS, QHeaderView.Fixed)
        hh.setSectionResizeMode(COL_STATE, QHeaderView.Fixed)
        self.table.setColumnWidth(COL_HITS, 90)
        self.table.setColumnWidth(COL_STATE, 150)
        self.table.setItemDelegateForColumn(COL_STATE, StateDelegate(self.colors, self.table))
        self.table.selectionModel().selectionChanged.connect(self._update_actions)

        self.lbl_empty = QLabel()
        self.lbl_empty.setObjectName("EmptyG")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setWordWrap(True)
        self.body = QStackedWidget()
        self.body.addWidget(self.table)
        self.body.addWidget(self.lbl_empty)
        root.addWidget(self.body, 1)

        # التذييل
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.lbl_hint = QLabel()
        self.lbl_hint.setObjectName("Muted")
        self.lbl_hint.setAlignment(_LEFT)
        foot.addWidget(self.lbl_hint)
        self.btn_undo_del = self._btn("تراجع", "undo", "ghost", 30, key="accent")
        self.btn_undo_del.clicked.connect(self.undo_delete)
        self.btn_undo_del.hide()
        foot.addWidget(self.btn_undo_del)
        foot.addStretch()
        self.btn_delete = self._btn("حذف", "trash", "danger")
        self.btn_delete.setToolTip("حذف المصطلحات المحددة (Delete)")
        self.btn_delete.clicked.connect(self.delete_selected)
        self.btn_apply = self._btn("تطبيق على الملف", "check", "success")
        self.btn_apply.setMinimumWidth(150)
        self.btn_apply.clicked.connect(self._apply_clicked)
        btn_close = self._btn("إغلاق", None, "ghost")
        btn_close.setMinimumWidth(90)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_delete)
        foot.addWidget(self.btn_apply)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        sc = QShortcut(QKeySequence.Delete, self.table)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(self.delete_selected)
        QShortcut(QKeySequence.Find, self, activated=lambda: (self.txt_search.setFocus(),
                                                               self.txt_search.selectAll()))
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.src_entry.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self._reload_from_file)
        self.src_entry.setFocus()

    # ── البيانات ─────────────────────────────────────────────────
    def terms(self) -> Dict[str, str]:
        try:
            return dict(self.glossary.get_all())
        except Exception:
            _swallowed()
            return dict(getattr(self.glossary, "terms", {}) or {})

    def _stop_usage_worker(self):
        self._usage_gen += 1
        if self._usage_cancel is not None:
            self._usage_cancel.set()
        th = self._usage_thread
        if th is not None:
            if th.isRunning():
                th.quit()
                th.wait(2000)
            th.deleteLater()
            self._usage_thread = None
        if self._usage_worker is not None:
            self._usage_worker.deleteLater()
            self._usage_worker = None

    def _apply_usage_results(self, terms: Dict[str, str], usage: Dict[str, List[int]],
                             pending_lines: int, keep_src: Optional[str] = None,
                             still_loading: bool = False):
        has_file = bool(self.entries)
        self.usage = usage
        self.pending_lines = int(pending_lines) if has_file else 0
        rows = [{"src": k, "tgt": v, "hits": self.usage.get(k, [0, 0, 0])[0],
                 "pending": self.usage.get(k, [0, 0, 0])[1],
                 "done": self.usage.get(k, [0, 0, 0])[2],
                 "differ": (list(self.usage.get(k, [0, 0, 0, 0])) + [0])[3]}
                for k, v in terms.items()]
        self.model.set_rows(rows, has_file)
        self.proxy.invalidate()

        n_used = sum(1 for r in rows if r["hits"])
        n_pend_terms = sum(1 for r in rows if r["pending"])
        n_diff_terms = self.differ_terms = sum(1 for r in rows if r.get("differ"))
        self.card_total.set("{:,}".format(len(rows)))
        if has_file:
            if still_loading:
                self.card_used.set("…", "جارٍ تحليل استخدام المصطلحات…")
                self.card_pending.set("…", "جارٍ فحص الملف في الخلفية…", self._tok("text3"))
            else:
                self.card_used.set("{:,}".format(n_used), "مستخدم في الملف المفتوح")
                self.card_pending.set(
                    "{:,}".format(self.pending_lines),
                    "سطر يحتاج تطبيق القاموس" if self.pending_lines else (
                        "لا شيء للتصحيح الآلي — {:,} مصطلحاً تُرجم بكلمة أخرى".format(n_diff_terms)
                        if n_diff_terms else "كل الأسطر ملتزمة بالقاموس"),
                    self._tok("warning" if (self.pending_lines or n_diff_terms) else "success"),
                )
        else:
            self.card_used.set("—", "افتح ملفاً لرؤية الاستخدام")
            self.card_pending.set("—", "لا يوجد ملف مفتوح", self._tok("text3"))
        self.seg["all"].setText("الكل  {:,}".format(len(rows)))
        self.seg["in_file"].setText("في الملف  {:,}".format(n_used))
        self.seg["pending"].setText("يحتاج تطبيق  {:,}".format(n_pend_terms))
        for k in ("in_file", "pending"):
            self.seg[k].setVisible(has_file)
        self.table.setColumnHidden(COL_HITS, not has_file)
        self.table.setColumnHidden(COL_STATE, not has_file)
        if has_file != getattr(self, "_sorted_for_file", None):
            self._sorted_for_file = has_file
            self.table.sortByColumn(COL_STATE if has_file else COL_SRC, Qt.AscendingOrder)
        self._sync_enabled_ui()
        self._update_empty()
        self._update_add_hint()
        self._update_actions()
        if keep_src:
            self.select_term(keep_src)

    @Slot(int, object, int)
    def _on_usage_ready(self, gen: int, usage: dict, pending_lines: int):
        if self._closing or gen != self._usage_gen:
            return
        terms = self.terms()
        keep = self._pending_keep_src
        self._pending_keep_src = None
        self._apply_usage_results(terms, usage, pending_lines, keep_src=keep, still_loading=False)

    def refresh(self, keep_src: Optional[str] = None):
        self._stop_usage_worker()
        terms = self.terms()
        has_file = bool(self.entries)
        if not has_file:
            usage = {k: [0, 0, 0] for k in terms}
            self._apply_usage_results(terms, usage, 0, keep_src=keep_src, still_loading=False)
            return
        if len(self.entries) <= _ASYNC_THRESHOLD:
            usage, pend = compute_usage_and_pending(terms, self.entries)
            self._apply_usage_results(terms, usage, pend, keep_src=keep_src, still_loading=False)
            return

        # ملف ضخم (> 3,000 سطر): اعرض المصطلحات فوراً واحسب الاستخدام في الخلفية بلا تجمّد
        cached_usage = {k: list(self.usage.get(k, [0, 0, 0])) for k in terms}
        self._pending_keep_src = keep_src
        self._apply_usage_results(terms, cached_usage, self.pending_lines, keep_src=keep_src, still_loading=True)

        gen = self._usage_gen
        cancel_ev = threading.Event()
        self._usage_cancel = cancel_ev
        th = QThread(self)
        worker = _UsageWorker(gen, terms, self.entries, cancel_ev)
        worker.moveToThread(th)
        th.started.connect(worker.run)
        worker.done.connect(self._on_usage_ready, Qt.QueuedConnection)
        worker.done.connect(th.quit)
        self._usage_thread = th
        self._usage_worker = worker
        th.start()

    def _pending_lines(self, terms) -> int:
        """عدد الأسطر التي سيغيّرها «تطبيق على الملف» فعلاً."""
        return pending_lines_count(terms, self.entries)

    def _find_key(self, src: str) -> Optional[str]:
        low = src.strip().lower()
        for k in self.terms():
            if k.lower() == low:
                return k
        return None

    def select_term(self, src: str):
        for row in range(self.proxy.rowCount()):
            idx = self.proxy.index(row, COL_SRC)
            if idx.data() == src:
                self.table.selectRow(row)
                self.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                return True
        return False

    def selected_terms(self) -> List[str]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.proxy.index(r, COL_SRC).data() for r in rows]

    # ── واجهة ────────────────────────────────────────────────────
    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استيراد قاموس", "", "قاموس (*.json *.txt);;JSON (*.json);;نصّي (*.txt);;كل الملفات (*.*)")
        if not path:
            return
        n = self.import_file(path)
        err = getattr(self.glossary, "last_error", "")
        self.lbl_hint.setText("استُورد {:,} مصطلح".format(n) if n
                              else err or "لم يُعثر على مصطلحات صالحة في الملف")

    def import_file(self, path) -> int:
        n = (self.glossary.import_from_json(path) if path.lower().endswith(".json")
             else self.glossary.import_from_txt(path))
        self._clear_undo()
        self.refresh()
        return n

    def _export(self, kind):
        flt = "JSON (*.json)" if kind == "json" else "نصّي (*.txt)"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير القاموس", "glossary." + kind, flt)
        if not path:
            return
        ok = (self.glossary.export_to_txt(path) if kind == "txt"
              else self.glossary.export_to_json(path))
        if ok is False:                          # None = نسخة قديمة من القاموس بلا قيمة مُرجعة
            self.lbl_hint.setText("تعذّر التصدير — {}".format(getattr(self.glossary, "last_error", "")))
        else:
            self.lbl_hint.setText("صُدِّر إلى {}".format(os.path.basename(path)))

    def _reset_defaults(self):
        if QMessageBox.question(self, TITLE, "استبدال كل المصطلحات بالقاموس الافتراضي للألعاب؟",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.glossary.reset_to_defaults()
            self._clear_undo()
            self.refresh()

    def reload_from_file(self) -> int:
        """إعادة قراءة القاموس من الملف النشط على القرص وتحديث العرض."""
        if hasattr(self.glossary, "reload"):
            n = int(self.glossary.reload())
        else:
            self.glossary.load()
            n = len(self.terms())
        self._clear_undo()
        self.sw_enabled.blockSignals(True)
        self.sw_enabled.setChecked(bool(getattr(self.glossary, "enabled", True)))
        self.sw_enabled.blockSignals(False)
        self.refresh()
        return n

    def _reload_from_file(self):
        n = self.reload_from_file()
        err = getattr(self.glossary, "last_error", "")
        if err:
            self.lbl_hint.setText(err)
            return
        gpath = getattr(self.glossary, "file_path", "") or getattr(self.glossary, "_path", "")
        fname = os.path.basename(gpath) if gpath else "glossary.json"
        self.lbl_hint.setText("أُعيد تحميل {:,} مصطلح من {}".format(n, fname))
        if gpath:
            self.lbl_hint.setToolTip(gpath)

    def _open_glossary_folder(self):
        gpath = getattr(self.glossary, "file_path", "") or getattr(self.glossary, "_path", "")
        folder = os.path.dirname(os.path.abspath(gpath)) if gpath else ""
        if not folder:
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            _swallowed()
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        if not opened and hasattr(os, "startfile"):
            try:
                os.startfile(folder)
                opened = True
            except OSError:
                _swallowed()
        prefix = "ملف القاموس النشط" if opened else "تعذّر فتح المجلد — المسار النشط"
        self.lbl_hint.setText("{}: {}".format(prefix, gpath))
        self.lbl_hint.setToolTip(gpath)

    def _strip_redundant_al_from_glossary(self):
        from utils.glossary_extractor import strip_redundant_al

        terms = self.terms()
        changes = []
        for src, tgt in terms.items():
            cleaned = strip_redundant_al(src, tgt)
            if cleaned and cleaned != tgt:
                changes.append((src, tgt, cleaned))
        if not changes:
            QMessageBox.information(self, TITLE, "لا توجد مصطلحات فيها «الـ» زائدة قابلة للتنظيف.")
            return
        preview = "\n".join(f"• {s}: {old} ← {new}" for s, old, new in changes[:8])
        if len(changes) > 8:
            preview += f"\n… (+{len(changes) - 8:,} مصطلح آخر)"
        ans = QMessageBox.question(
            self,
            TITLE,
            f"سيتم تنظيف «الـ» الزائدة من {len(changes):,} مصطلحاً:\n\n{preview}\n\nمتابعة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if ans != QMessageBox.Yes:
            return
        if hasattr(self.glossary, "terms") and isinstance(self.glossary.terms, dict):
            for s, _old, new in changes:
                self.glossary.terms[s] = new
            if hasattr(self.glossary, "_rebuild_pattern"):
                self.glossary._rebuild_pattern()
            if hasattr(self.glossary, "save"):
                self.glossary.save()
        else:
            for s, _old, new in changes:
                self.glossary.add(s, new)
        self._clear_undo()
        self.refresh()
        self.lbl_hint.setText(f"تم تنظيف «الـ» الزائدة من {len(changes):,} مصطلحاً.")

    def _open_extractor(self):
        if not self.entries:
            return
        from utils import glossary_extractor as _GE
        from ui.glossary_extractor_dialog import (
            GlossaryExtractorDialog, run_glossary_extraction,
        )
        extracted = run_glossary_extraction(
            self, self.entries, existing_terms=self.terms().keys(), min_count=2, limit=400,
        )
        if extracted is None:
            return
        parent_win = self.parent()
        engine = getattr(parent_win, "engine", None)
        provider_ready = getattr(parent_win, "_provider_ready_or_ask", None)
        dlg = GlossaryExtractorDialog(
            self, self.entries, self.glossary, extracted,
            engine=engine, provider_ready_fn=provider_ready,
        )

        def _on_added(pairs, apply_existing):
            added = _GE.add_extracted_terms_to_glossary(self.glossary, pairs)
            if engine is not None and hasattr(engine, "clear_cache"):
                engine.clear_cache()
            self._clear_undo()
            changed = self.apply_to_file() if apply_existing else 0
            if not changed:
                self.refresh()
            msg = f"أُضيف {added:,} مصطلح للقاموس"
            if changed:
                msg += f" وصُحّح {changed:,} سطر"
            self.lbl_hint.setText(msg)

        dlg.terms_added.connect(_on_added)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _clear_all(self):
        n = len(self.terms())
        if not n:
            return
        if QMessageBox.question(self, TITLE, "حذف كل المصطلحات ({:,})؟ لا يمكن التراجع.".format(n),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.glossary.clear()
            self._clear_undo()
            self.refresh()

    def done(self, result):
        self._closing = True
        self._hint_timer.stop()
        self._search_timer.stop()
        self._stop_usage_worker()
        super().done(result)

    def closeEvent(self, ev):
        self._closing = True
        self._hint_timer.stop()
        self._search_timer.stop()
        self._stop_usage_worker()
        super().closeEvent(ev)


def open_glossary_dialog(parent, glossary=None, entries=None, on_changed=None):
    dlg = GlossaryDialog(parent, glossary, entries)
    if on_changed:
        dlg.entries_changed.connect(on_changed)
    return dlg

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مراجعة الترجمة — بديل بسيط لحوار «فحص الجودة» القديم.

ما يراه المستخدم:
  1) حالة واحدة في الأعلى: «جاهز للحفظ» / «جاهز مع ملاحظات» / «يحتاج إصلاحاً» + نسبة الأسطر السليمة.
  2) يساراً: أنواع المشاكل الموجودة فقط (اسم واضح + عدد الأسطر)، الأخطر أولاً.
  3) يميناً: أسطر النوع المختار (المفتاح · الأصل · الترجمة) + ماذا تفعل.
  4) أزرار قليلة: انتقل إلى السطر · أصلح · تجاهل · حذف الترجمة — و«إصلاح تلقائي» لكل ما يمكن إصلاحه بأمان.
  5) صندوق تعديل تحت الأسطر (حفظ ← السطر التالي) وقائمة نقر أيمن: نسخ الأصل · إعادة ترجمة بالمحرك…

بعد أي إجراء يُعاد فحص الأسطر المتغيّرة فقط (QAChecker.recheck) في عامل مستقل — كان الملف كله يُفحص
من جديد في خيط الواجهة بعد كل نقرة، فتتجمّد النافذة ثوانيَ في الملفات الكبيرة.

المحرّك نفسه (qa/) لم يتغيّر: نفس القواعد ونفس الإصلاحات الآمنة ونفس ملف التجاهل
(qa_waivers.json) — ويبقى متاحاً من سطر الأوامر: python -m qa.cli
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import logging
import os
from typing import Dict, List, Optional

from PySide6.QtCore import (QSize, QTimer, Qt, Signal, Slot)
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from qa import QAChecker, Severity, WaiverStore
try:
    from translation_engine import cancel as _cancel
except ImportError:                                    # المحرك اختياري لنافذة المراجعة
    _swallowed()
    _cancel = None
from qa import report as qa_report

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
TITLE = "مراجعة الترجمة"

from ui.qa_dialog_parts import (  # noqa: F401 — إعادة تصدير للتوافق
    CheckWorker, RecheckWorker, RetranslateWorker, _collect_garbage, Group, group_issues, IssueListModel, IssueDelegate, GroupRow
)



# ══════════════════════════════════════════════════════════════════
#  الفحص في الخلفية
# ══════════════════════════════════════════════════════════════════

class ReviewDialog(QDialog):
    """مراجعة الترجمة: حالة واحدة + أنواع المشاكل + الأسطر + إصلاح."""

    goto_requested = Signal(int)
    entries_changed = Signal()
    rows_changed = Signal(list)          # الأسطر التي تغيّرت (تحديث سريع للجدول بدل إعادة بنائه)

    def __init__(self, parent=None, entries=None, current_file="", engine=None,
                 waivers_path=None, app_version=""):
        super().__init__(parent)
        self.entries = entries if entries is not None else []
        self.current_file = current_file or ""
        self.engine = engine
        self.app_version = app_version or ""
        self.report = None
        self.worker: Optional[CheckWorker] = None
        self.recheck_worker: Optional[RecheckWorker] = None
        self.rt_worker: Optional[RetranslateWorker] = None
        self._recheck_pending_rows: set = set()
        self._recheck_pending_keep = None
        self._recheck_active_keep = None
        self._closing = False
        self._rt_changed: set = set()
        self._rt_failed = 0
        self._edit_idx = -1
        self._edit_loaded = ""           # نص السطر كما حُمّل في صندوق التعديل
        self._asking = False
        self._undo_depth = 0             # خطوات التراجع التي أضافتها هذه النافذة
        self._note = ""                  # رسالة نتيجة تبقى ظاهرة حتى الفعل التالي
        self._review_repaint_suspended = False
        self._move_repaint_timer = QTimer(self)
        self._move_repaint_timer.setSingleShot(True)
        self._move_repaint_timer.setInterval(80)
        self._move_repaint_timer.timeout.connect(self._restore_review_repaints)
        self.groups: List[Group] = []
        if waivers_path is None:
            from utils.app_paths import user_file
            waivers_path = user_file("qa_waivers.json")
        self.waivers = WaiverStore(waivers_path)
        self.checker = self._make_checker()
        self._mode = self._theme_mode()

        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.LeftToRight)
        self.resize(1120, 780)
        self.setMinimumSize(880, 600)
        self._apply_theme()
        self._build()
        self.start_check()

    # ── بيئة ─────────────────────────────────────────────────────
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
                QListWidget#Groups { background: transparent; border: none; outline: 0; }
                QListWidget#Groups::item { border-radius: 8px; margin: 1px 0; }
                QListWidget#Groups::item:hover { background: %(bg3)s; }
                QListWidget#Groups::item:selected { background: %(accent_soft)s; }
                QListView#Lines { background: transparent; border: none; outline: 0; }
                QLabel#CountPill { background: %(bg4)s; color: %(text)s; border-radius: 9px;
                                   padding: 1px 8px; font-weight: 700; font-size: 8.5pt; }
                QLabel#AutoTag { color: %(success)s; font-size: 8pt; font-weight: 600; background: transparent; }
                QLabel#StateTitle { font-size: 13pt; font-weight: 700; }
                QProgressBar#QABar {
                    background: %(bg3)s; border: 1px solid %(border)s; border-radius: 5px;
                    min-height: 10px; max-height: 10px; color: transparent;
                }
                QProgressBar#QABar::chunk {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(accent)s, stop:1 %(accent2)s);
                    border-radius: 4px;
                }
                QProgressBar#QARtBar {
                    background: %(bg3)s; border: 1px solid %(border)s; border-radius: 4px;
                    min-height: 8px; max-height: 8px; color: transparent;
                }
                QProgressBar#QARtBar::chunk { background: %(accent)s; border-radius: 3px; }
            """ % T.tok(self._mode))
        except Exception:
            _swallowed()

    def _sev_color(self, sev) -> str:
        return {Severity.ERROR: self._tok("danger", "#f87171"),
                Severity.WARN: self._tok("warning", "#fbbf24")}.get(sev, self._tok("accent", "#4f8cff"))

    def _btn(self, text, icon=None, variant="ghost", h=34):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(h)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                col = self._tok("on_accent" if variant == "primary" else "text2")
                b.setIcon(_icon(icon, col, 16, disabled_color=self._tok("text3")))
                b.setIconSize(QSize(16, 16))
            except Exception:
                _swallowed()
        return b

    def _make_checker(self) -> QAChecker:
        glossary, g_on = {}, False
        try:
            g = getattr(self.engine, "_glossary", None)
            if g is not None:
                terms = getattr(g, "terms", None) or getattr(g, "_terms", None) or {}
                if terms:
                    glossary, g_on = dict(terms), bool(getattr(g, "enabled", True))
        except Exception:
            _swallowed()
        # الإعدادات عند النافذة الرئيسية (كان يُقرأ من self.win غير المعيَّن ⇒ «عام» دائماً)
        cfg, w = None, self.parent()
        while w is not None and cfg is None:
            cfg = getattr(w, "config", None)
            w = w.parent()
        prof = "generic"
        reserved, slot_enc = "", "utf-8"
        try:
            if cfg is not None:
                prof = cfg.get("engine_profile", "generic") or "generic"
                reserved = cfg.get("reserved_chars", "") or ""
                slot_enc = cfg.get("encoding", "") or "utf-8"
        except Exception:
            _swallowed()
        return QAChecker(glossary=glossary, glossary_enabled=g_on, waiver_store=self.waivers,
                         engine_profile=prof, reserved_chars=reserved, slot_encoding=slot_enc)

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        # الرأس: العنوان يساراً، الحالة يميناً
        head = QHBoxLayout()
        head.setSpacing(12)
        if _pixmap is not None:
            ic = QLabel()
            ic.setPixmap(_pixmap("scan-check", self._tok("accent", "#4f8cff"), 24))
            head.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(TITLE)
        t.setObjectName("PanelTitle")
        t.setStyleSheet("font-size:14pt;")
        t.setAlignment(_LEFT)
        self.lbl_file = QLabel("")
        self.lbl_file.setObjectName("Muted")
        self.lbl_file.setAlignment(_LEFT)
        col.addWidget(t)
        col.addWidget(self.lbl_file)
        head.addLayout(col)
        head.addStretch()

        state = QVBoxLayout()
        state.setSpacing(6)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        srow.addStretch()
        self.ic_state = QLabel()
        self.ic_state.setFixedSize(22, 22)
        srow.addWidget(self.ic_state)
        self.lbl_state = QLabel("جارٍ الفحص…\u200f")
        self.lbl_state.setObjectName("StateTitle")
        srow.addWidget(self.lbl_state)
        state.addLayout(srow)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.lbl_clean = QLabel("")
        self.lbl_clean.setObjectName("Muted")
        prow.addWidget(self.lbl_clean)
        self.bar = QProgressBar()
        self.bar.setObjectName("QABar")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setFixedWidth(240)
        prow.addWidget(self.bar)
        state.addLayout(prow)
        head.addLayout(state)
        root.addLayout(head)

        self.lbl_notice = QLabel("")
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setAlignment(_LEFT)
        self.lbl_notice.setVisible(False)
        root.addWidget(self.lbl_notice)

        # الجسم: صفحة نتائج أو صفحة «لا مشاكل»
        self.body = QStackedWidget()
        root.addWidget(self.body, 1)

        page = QWidget()
        bl = QHBoxLayout(page)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(14)

        left = QFrame()
        left.setObjectName("Card")
        left.setMinimumWidth(220)
        left.setMaximumWidth(420)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 12, 10, 10)
        ll.setSpacing(6)
        cap = QLabel("أنواع المشاكل")
        cap.setObjectName("FieldLabel")
        cap.setAlignment(_LEFT)
        cap.setContentsMargins(4, 0, 0, 0)
        ll.addWidget(cap)
        self.lst_groups = QListWidget()
        self.lst_groups.setObjectName("Groups")
        self.lst_groups.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lst_groups.currentRowChanged.connect(self._on_group)
        ll.addWidget(self.lst_groups, 1)
        right = QFrame()
        right.setObjectName("Card")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(16, 14, 16, 12)
        rl.setSpacing(8)
        self.lbl_group = QLabel("")
        self.lbl_group.setObjectName("PanelTitle")
        self.lbl_group.setAlignment(_LEFT)
        rl.addWidget(self.lbl_group)
        self.lbl_hint = QLabel("")
        self.lbl_hint.setObjectName("Muted2")
        self.lbl_hint.setAlignment(_LEFT)
        self.lbl_hint.setWordWrap(True)
        rl.addWidget(self.lbl_hint)
        self.model = IssueListModel(self)
        self.lst_lines = QListView()
        self.lst_lines.setObjectName("Lines")
        self.lst_lines.setModel(self.model)
        self.lst_lines.setMouseTracking(True)
        self.lst_lines.setUniformItemSizes(True)
        self.lst_lines.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lst_lines.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lst_lines.setItemDelegate(IssueDelegate({k: self._tok(k) for k in (
            "accent", "border", "sel", "bg3", "bg4", "text", "text2", "text3")}, self))
        self.lst_lines.doubleClicked.connect(lambda _i: self._goto())
        self.lst_lines.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())
        self.lst_lines.selectionModel().currentChanged.connect(lambda *_: self._load_editor())
        self.lst_lines.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lst_lines.customContextMenuRequested.connect(self._context_menu)
        rl.addWidget(self.lst_lines, 1)

        # صندوق التعديل: الأصل كاملاً + الترجمة قابلة للتعديل
        ed = QFrame()
        el_ = QVBoxLayout(ed)
        el_.setContentsMargins(0, 4, 0, 0)
        el_.setSpacing(4)
        srow_ = QHBoxLayout()
        srow_.setSpacing(6)
        cap_s = QLabel("الأصل:")
        cap_s.setObjectName("FieldLabel")
        srow_.addWidget(cap_s, 0, Qt.AlignTop)
        self.lbl_src = QLabel("")
        self.lbl_src.setObjectName("Muted2")
        self.lbl_src.setTextFormat(Qt.PlainText)
        self.lbl_src.setWordWrap(True)
        self.lbl_src.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignTop)
        self.lbl_src.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_src.setMinimumHeight(30)
        self.lbl_src.setMaximumHeight(96)
        self.lbl_src.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        srow_.addWidget(self.lbl_src, 1)
        el_.addLayout(srow_)
        self.txt_edit = QPlainTextEdit()
        self.txt_edit.setObjectName("ReviewEdit")
        self.txt_edit.setLayoutDirection(Qt.RightToLeft)
        self.txt_edit.setPlaceholderText("الترجمة — عدّلها هنا ثم «حفظ التعديل»")
        self.txt_edit.setMinimumHeight(78)
        self.txt_edit.setMaximumHeight(160)
        self.txt_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.txt_edit.textChanged.connect(self._update_actions)
        el_.addWidget(self.txt_edit)
        rl.addWidget(ed)

        acts = QHBoxLayout()
        acts.setSpacing(8)
        self.btn_save_edit = self._btn("حفظ التعديل", "check", "primary")
        self.btn_save_edit.setToolTip("يحفظ الترجمة وينتقل إلى السطر التالي (Ctrl+Enter)")
        self.btn_goto = self._btn("انتقل إلى السطر", "chevron-right", "ghost")
        self.btn_fix = self._btn("أصلح", "sparkles", "success")
        self.btn_ignore = self._btn("تجاهل", "x", "ghost")
        self.btn_ignore.setToolTip("لن تظهر هذه المشكلة مرة أخرى ما لم يتغيّر النص")
        self.btn_delete = self._btn("حذف الترجمة", "trash", "danger")
        self.btn_delete.setToolTip("يمسح ترجمة الأسطر المحددة (تعود غير مترجمة) — للتراجع: Ctrl+Z")
        for b in (self.btn_save_edit, self.btn_goto, self.btn_fix, self.btn_ignore, self.btn_delete):
            acts.addWidget(b)
        acts.addStretch()
        rl.addLayout(acts)

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.lbl_sel = QLabel("")
        self.lbl_sel.setObjectName("Muted")
        status_row.addWidget(self.lbl_sel, 1)
        self.rt_bar = QProgressBar()
        self.rt_bar.setObjectName("QARtBar")
        self.rt_bar.setTextVisible(False)
        self.rt_bar.setFixedWidth(140)
        self.rt_bar.setVisible(False)
        status_row.addWidget(self.rt_bar)
        rl.addLayout(status_row)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setObjectName("ReviewSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 760])
        bl.addWidget(splitter, 1)
        self._review_splitter = splitter
        self.body.addWidget(page)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch()
        big = QLabel()
        big.setAlignment(Qt.AlignCenter)
        if _pixmap is not None:
            big.setPixmap(_pixmap("check-circle", self._tok("success", "#34d399"), 64))
        el.addWidget(big)
        et = QLabel("لا توجد مشاكل")
        et.setObjectName("EmptyTitle")
        et.setAlignment(Qt.AlignCenter)
        el.addWidget(et)
        self.lbl_empty = QLabel("الترجمة جاهزة للحفظ.")
        self.lbl_empty.setObjectName("Muted")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        el.addWidget(self.lbl_empty)
        el.addStretch()
        self.body.addWidget(empty)

        # التذييل
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_fix_all = self._btn("إصلاح تلقائي", "sparkles", "primary")
        self.btn_fix_all.setToolTip("محارف التحكّم، الترقيم العربي، المسافات — لا يغيّر المعنى")
        self.btn_recheck = self._btn("إعادة الفحص", "rotate-ccw", "ghost")
        self.btn_export = self._btn("تصدير تقرير…\u200f", "download", "ghost")
        foot.addWidget(self.btn_fix_all)
        foot.addWidget(self.btn_recheck)
        foot.addWidget(self.btn_export)
        self.btn_unignore = self._btn("استعادة المتجاهَل", "rotate-ccw", "ghost")
        self.btn_unignore.setToolTip("يعيد إظهار المشاكل التي ضغطت عليها «تجاهل» في هذا الملف")
        self.btn_unignore.setVisible(False)
        foot.addWidget(self.btn_unignore)
        foot.addStretch()
        self.btn_close = self._btn("إغلاق", None, "ghost")
        self.btn_close.setMinimumWidth(110)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

        self.btn_goto.clicked.connect(self._goto)
        self.btn_fix.clicked.connect(self._fix_selected)
        self.btn_ignore.clicked.connect(self._ignore_selected)
        self.btn_save_edit.clicked.connect(self.save_edit)
        self.btn_delete.clicked.connect(self.delete_selected)
        for seq, fn, w in (("Ctrl+Return", self.save_edit, self.txt_edit),
                           ("Ctrl+Enter", self.save_edit, self.txt_edit),
                           ("Ctrl+Z", self.undo_last, self),
                           ("Delete", self.delete_selected, self.lst_lines)):
            sc = QShortcut(QKeySequence(seq), w)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.btn_fix_all.clicked.connect(self._fix_all)
        self.btn_recheck.clicked.connect(self.start_check)
        self.btn_export.clicked.connect(self._export)
        self.btn_unignore.clicked.connect(self.unignore_all)
        self.btn_close.clicked.connect(self.accept)
        self._update_actions()

    # ── الفحص ────────────────────────────────────────────────────
    def start_check(self):
        if self.busy():
            return
        self.lbl_state.setText("جارٍ الفحص…\u200f")
        self.lbl_state.setStyleSheet("")
        self.ic_state.clear()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setStyleSheet("")
        self.lbl_clean.setText(
            "0%  (0 / {:,})".format(len(self.entries)) if self.entries else ""
        )
        for b in (self.btn_fix_all, self.btn_recheck, self.btn_export):
            b.setEnabled(False)
        _collect_garbage()
        self.worker = CheckWorker(self.checker, list(self.entries),
                                  os.path.basename(self.current_file), self.app_version, self)
        self.worker.progressed.connect(self._on_check_progress, Qt.QueuedConnection)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    @Slot(int, int)
    def _on_check_progress(self, done: int, total: int):
        pct = int(100 * done / max(1, total))
        self.bar.setValue(pct)
        self.lbl_clean.setText("{}%  ({:,} / {:,})".format(pct, done, total))

    def run_check_sync(self):
        """للاختبارات والسكربتات: فحص فوري بلا خيط."""
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(5000)
        rep = self.checker.check(list(self.entries), file_name=os.path.basename(self.current_file),
                                 app_version=self.app_version)
        self._on_done(rep)

    def _on_failed(self, msg):
        self.lbl_state.setText("تعذّر الفحص")
        self.lbl_clean.setText(msg[:80])
        self.btn_recheck.setEnabled(True)

    def _on_done(self, rep, keep_row=None):
        if self._closing:
            return
        self.report = rep
        self.groups = group_issues(rep.issues)
        for b in (self.btn_recheck, self.btn_export):
            b.setEnabled(True)

        name = os.path.basename(self.current_file) or "الملف الحالي"
        self.lbl_file.setText("{} · {:,} سطراً مفحوصاً".format(name, rep.entries_checked))
        clean_pct = int(round(100 * rep.entries_clean / max(1, rep.entries_checked)))
        self.bar.setValue(clean_pct)
        self.lbl_clean.setText("{}% من الأسطر سليمة".format(clean_pct))

        errors = sum(g.lines for g in self.groups if g.severity == Severity.ERROR)
        warns = sum(g.lines for g in self.groups if g.severity == Severity.WARN)
        truncated = bool(getattr(rep, "truncated", False))
        extra = len(getattr(rep, "extra_fixable", None) or ())
        if truncated:
            # العدّ من سجل كل الأسطر لا من القائمة المخزَّنة (المحدودة بسقف)
            n_err = sum(1 for v in rep.penalty.values() if v == 0.0)
            errors = errors or n_err
        else:
            n_err = len({i.entry_index for g in self.groups if g.severity == Severity.ERROR
                         for i in g.issues})
        self.lbl_notice.setVisible(truncated)
        if truncated:
            self.lbl_notice.setStyleSheet("color:{};".format(self._sev_color(Severity.WARN)))
            self.lbl_notice.setText(
                "الملف فيه مشاكل كثيرة: القوائم تعرض أول {:,} مشكلة فقط. العدد في أعلى النافذة "
                "يشمل الملف كله ({:,} سطراً فيه ملاحظات)، و«إصلاح تلقائي» يشمل الملف كله. "
                "أصلح ما يظهر ثم اضغط «إعادة الفحص» لرؤية الباقي.".format(
                    len(rep.issues), len(rep.affected)))
        if errors:
            text, sev, icon = "{:,} سطراً يحتاج إصلاحاً".format(n_err), \
                Severity.ERROR, "x-circle"
        elif warns:
            text, sev, icon = "جاهز مع ملاحظات", Severity.WARN, "alert-triangle"
        else:
            text, sev, icon = "جاهز للحفظ", None, "check-circle"
        color = self._sev_color(sev) if sev is not None else self._tok("success", "#34d399")
        self.lbl_state.setText(text)
        self.lbl_state.setStyleSheet("color:{};".format(color))
        if _pixmap is not None:
            self.ic_state.setPixmap(_pixmap(icon, color, 22))
        self.bar.setStyleSheet("QProgressBar#QABar::chunk {{ background: {}; border-radius: 4px; }}".format(color))

        fixable = sum(g.fixable for g in self.groups) + extra
        n_waived = int(getattr(rep, "waived", 0) or 0)
        self.btn_unignore.setVisible(n_waived > 0)
        self.btn_unignore.setText("استعادة المتجاهَل ({:,})".format(n_waived))
        self.btn_fix_all.setEnabled(fixable > 0)
        self.btn_fix_all.setText("إصلاح تلقائي ({:,})".format(fixable) if fixable else "إصلاح تلقائي")

        prev = self._current_group().rule_id if self._current_group() else None
        self.lst_groups.blockSignals(True)
        self.lst_groups.clear()
        for g in self.groups:
            it = QListWidgetItem()
            it.setSizeHint(QSize(0, 40))
            it.setToolTip(g.desc)
            self.lst_groups.addItem(it)
            self.lst_groups.setItemWidget(it, GroupRow(g, self._sev_color(g.severity)))
        self.lst_groups.blockSignals(False)

        if not self.groups:
            self.lbl_empty.setText("كل الأسطر المترجمة اجتازت الفحص — الترجمة جاهزة للحفظ."
                                   if rep.entries_checked else "لا توجد أسطر للفحص.")
            self.body.setCurrentIndex(1)
            self.model.set_issues([])
            self._update_actions()
            return
        self.body.setCurrentIndex(0)
        row = next((k for k, g in enumerate(self.groups) if g.rule_id == prev), None)
        if row is None:                                    # النوع الحالي انتهى ⇒ الأول، من بدايته
            row, keep_row = 0, None
        self.lst_groups.blockSignals(True)
        self.lst_groups.setCurrentRow(row)
        self.lst_groups.blockSignals(False)
        self._on_group(row, keep_row)

    # ── اختيار ───────────────────────────────────────────────────
    def _current_group(self) -> Optional[Group]:
        r = self.lst_groups.currentRow() if hasattr(self, "lst_groups") else -1
        return self.groups[r] if 0 <= r < len(self.groups) else None

    def _on_group(self, row, keep_row=None):
        g = self.groups[row] if 0 <= row < len(self.groups) else None
        if g is None:
            self.model.set_issues([])
            self._update_actions()
            return
        self.lbl_group.setText("{} — {:,} سطراً".format(g.name, g.lines))
        hint = next((i.hint for i in g.issues if i.hint), "") or g.hint or g.desc
        if g.fixable and "تلقائ" not in hint:
            hint = (hint.rstrip(".") + ". " if hint else "") + "يمكن إصلاحه تلقائياً."
        self.lbl_hint.setText(hint)
        self.model.set_issues(g.issues)
        if g.issues:
            r = 0 if keep_row is None else max(0, min(int(keep_row), len(g.issues) - 1))
            ix = self.model.index(r)
            self.lst_lines.setCurrentIndex(ix)
            self.lst_lines.scrollTo(ix)
        self._load_editor()
        self._update_actions()

    def selected_issues(self) -> List:
        rows = sorted(i.row() for i in self.lst_lines.selectionModel().selectedIndexes())
        return [self.model.issues[r] for r in rows if 0 <= r < len(self.model.issues)]

    def _update_actions(self):
        if not hasattr(self, "btn_delete"):
            return
        sel = self.selected_issues() if hasattr(self, "lst_lines") else []
        busy = self.busy()
        self.btn_goto.setEnabled(len(sel) >= 1)
        self.btn_fix.setVisible(any(i.fixable for i in (self._current_group().issues
                                                         if self._current_group() else [])))
        self.btn_fix.setEnabled(any(i.fixable for i in sel) and not busy)
        self.btn_ignore.setEnabled(bool(sel) and not busy)
        self.btn_delete.setEnabled(not busy and any(self._has_translation(i.entry_index) for i in sel))
        ok_edit = 0 <= self._edit_idx < len(self.entries) and not busy
        self.txt_edit.setEnabled(ok_edit)
        dirty = ok_edit and self.txt_edit.toPlainText() != str(self.entries[self._edit_idx].get("translated") or "")
        self.btn_save_edit.setEnabled(dirty)
        if not busy:
            self.lbl_sel.setText("{:,} محدّد".format(len(sel)) if len(sel) > 1 else self._note)

    # ── أفعال ────────────────────────────────────────────────────
    def _goto(self):
        sel = self.selected_issues()
        if sel and sel[0].entry_index >= 0:
            self.goto_requested.emit(sel[0].entry_index)

    def _push_undo(self, label):
        w = self.parent()
        while w is not None:
            if hasattr(w, "_push_undo"):
                try:
                    w._push_undo(label)
                    self._undo_depth += 1
                    self._note = ""
                except Exception:
                    _swallowed()
                return
            w = w.parent()

    def _apply(self, issues, label) -> int:
        by_entry: Dict[int, list] = {}
        for i in issues:
            if i.fixable:
                by_entry.setdefault(i.entry_index, []).append(i)
        if not by_entry:
            return 0
        self._push_undo(label)
        changed = []
        for idx, group in by_entry.items():
            if 0 <= idx < len(self.entries) and QAChecker.apply_fixes(self.entries[idx], group):
                changed.append(idx)
        if changed:
            self._changed(changed)
        return len(changed)

    def _fix_selected(self):
        self._apply(self.selected_issues(), "مراجعة — إصلاح")

    def fix_all(self) -> int:
        """إصلاح كل ما يمكن إصلاحه بأمان (بلا سؤال) — يُرجع عدد الأسطر المتغيّرة."""
        if not self.report:
            return 0
        extra = list(getattr(self.report, "extra_fixable", None) or ())   # ما فوق سقف العرض
        return self._apply([i for i in self.report.issues if not i.waived] + extra,
                           "مراجعة — إصلاح تلقائي")

    # ── بعد أي تغيير: فحص جزئي + تحديث سريع ─────────────────────
    def _win(self):
        w = self.parent()
        while w is not None and not hasattr(w, "entries_model"):
            w = w.parent()
        return w

    def _start_recheck(self, rows, keep_row=None):
        """يشغّل تحديثاً جزئياً خارج خيط الواجهة، مع تجميع الطلبات المتقاربة."""
        rows = sorted({int(r) for r in rows if 0 <= int(r) < len(self.entries)})
        if not rows or self.report is None:
            return
        if self.recheck_worker is not None and self.recheck_worker.isRunning():
            self._recheck_pending_rows.update(rows)
            if keep_row is not None:
                self._recheck_pending_keep = keep_row
            return

        self._recheck_active_keep = keep_row
        self.recheck_worker = RecheckWorker(
            self.checker, self.report, self.entries, rows, self
        )
        self.recheck_worker.done.connect(self._on_recheck_done, Qt.QueuedConnection)
        self.recheck_worker.failed.connect(self._on_recheck_failed, Qt.QueuedConnection)
        self.recheck_worker.finished.connect(self.recheck_worker.deleteLater)
        self.rt_bar.setRange(0, 0)       # مؤشر انتظار غير متجمّد
        self.rt_bar.setVisible(True)
        self.lbl_sel.setText("تحديث نتائج المراجعة…")
        self.btn_recheck.setEnabled(False)
        self.btn_export.setEnabled(False)
        self._update_actions()
        self.recheck_worker.start()

    @Slot(object, object)
    def _on_recheck_done(self, report, changed):
        if self._closing:
            return
        worker = self.recheck_worker
        if worker is not None and worker.isRunning():
            worker.wait(2000)  # done أُرسل بعد اكتمال recheck مباشرةً
        self.recheck_worker = None
        self.rt_bar.setVisible(False)
        keep_row = self._recheck_active_keep
        self._recheck_active_keep = None
        if callable(keep_row):
            keep_row = keep_row(report)
        self._on_done(report, keep_row=keep_row)
        rows = sorted({int(r) for r in (changed or [])})
        if rows:
            self.rows_changed.emit(rows)
        self.entries_changed.emit()

        pending, pending_keep = sorted(self._recheck_pending_rows), self._recheck_pending_keep
        self._recheck_pending_rows.clear()
        self._recheck_pending_keep = None
        if pending:
            self._start_recheck(pending, pending_keep)

    @Slot(str)
    def _on_recheck_failed(self, msg):
        if self._closing:
            return
        worker = self.recheck_worker
        if worker is not None and worker.isRunning():
            worker.wait(2000)
        self.recheck_worker = None
        self.rt_bar.setVisible(False)
        self.lbl_state.setText("تعذّر تحديث المراجعة")
        self.lbl_clean.setText(str(msg)[:120])
        self.btn_export.setEnabled(False)  # التقرير القديم لا يطابق النص الحالي
        self._recheck_pending_rows.clear()
        self._recheck_pending_keep = None
        self._recheck_active_keep = None
        # لا نترك تقريراً قديماً مع نص جديد: استرداد تلقائي بفحص كامل في الخلفية.
        self.start_check()

    def _changed(self, rows, keep_row=None):
        """الأسطر `rows` تغيّرت: حدّثها في عامل مستقل ثم أبلغ النافذة الرئيسية."""
        rows = sorted({int(r) for r in rows if 0 <= int(r) < len(self.entries)})
        if not rows:
            return
        if keep_row is None:
            cur = self.lst_lines.currentIndex()
            keep_row = cur.row() if cur.isValid() else 0
        if self.report is not None:
            self._start_recheck(rows, keep_row)
            return
        self.rows_changed.emit(rows)
        self.entries_changed.emit()

    def busy(self) -> bool:
        return any(worker is not None and worker.isRunning()
                   for worker in (self.worker, self.recheck_worker, self.rt_worker))

    def _has_translation(self, idx) -> bool:
        return 0 <= idx < len(self.entries) and bool(str(self.entries[idx].get("translated") or "").strip())

    def _selected_rows(self) -> List[int]:
        return sorted({i.entry_index for i in self.selected_issues() if 0 <= i.entry_index < len(self.entries)})

    def current_issue(self):
        ix = self.lst_lines.currentIndex() if hasattr(self, "lst_lines") else None
        if ix is None or not ix.isValid() or ix.row() >= len(self.model.issues):
            return None
        return self.model.issues[ix.row()]

    # ── صندوق التعديل ────────────────────────────────────────────
    def _editor_dirty(self) -> bool:
        return (0 <= self._edit_idx < len(self.entries)
                and self.txt_edit.toPlainText() != self._edit_loaded)

    def _keep_pending_edit(self, closing=False) -> None:
        """نص كُتب في صندوق التعديل ولم يُحفظ: اسأل قبل أن يضيع (تغيير السطر أو الإغلاق)."""
        if self._asking or not self._editor_dirty():
            return
        idx, text = self._edit_idx, self.txt_edit.toPlainText()
        self._asking = True
        try:
            ans = QMessageBox.question(
                self, TITLE,
                "عدّلت ترجمة السطر {:,} ولم تحفظها.\nهل تريد حفظ التعديل؟".format(idx + 1),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        finally:
            self._asking = False
        self._edit_loaded = text                     # لا يُسأل عن النص نفسه مرتين
        if ans != QMessageBox.Yes:
            return
        self._push_undo("مراجعة — تعديل")
        e = self.entries[idx]
        e["translated"] = text
        e["status"] = "edited" if text.strip() else "..."
        if closing or self.busy() or self.report is None:
            self.rows_changed.emit([idx])
            self.entries_changed.emit()
        else:
            self._changed([idx])

    def _load_editor(self):
        it = self.current_issue()
        idx = it.entry_index if it is not None else -1
        new_idx = idx if 0 <= idx < len(self.entries) else -1
        if self._editor_dirty():
            same = (new_idx == self._edit_idx
                    and str(self.entries[new_idx].get("translated") or "") == self._edit_loaded)
            if same:                                 # القائمة أُعيد بناؤها والسطر نفسه: أبقِ ما كُتب
                self._update_actions()
                return
            self._keep_pending_edit()
        self._edit_idx = new_idx
        self.txt_edit.blockSignals(True)
        if self._edit_idx >= 0:
            e = self.entries[self._edit_idx]
            self.lbl_src.setText(str(e.get("value") or e.get("original") or e.get("source") or ""))
            self._edit_loaded = str(e.get("translated") or "")
        else:
            self.lbl_src.setText("")
            self._edit_loaded = ""
        self.txt_edit.setPlainText(self._edit_loaded)
        self.txt_edit.blockSignals(False)
        self._update_actions()

    def save_edit(self) -> bool:
        """يحفظ نص صندوق التعديل في السطر ثم ينتقل إلى التالي (نفس الموضع في القائمة)."""
        idx = self._edit_idx
        if self.busy() or not (0 <= idx < len(self.entries)):
            return False
        text = self.txt_edit.toPlainText()
        e = self.entries[idx]
        if text == str(e.get("translated") or ""):
            return False
        cur = self.lst_lines.currentIndex()
        row = cur.row() if cur.isValid() else 0
        self._push_undo("مراجعة — تعديل")
        e["translated"] = text
        e["status"] = "edited" if text.strip() else "..."
        self._edit_loaded = text
        rows = [idx]
        w = self._win()
        if w is not None and text.strip():
            for hook in ("_propagate_repetitions", "_tm_learn"):     # نفس ما يفعله «تطبيق» في النافذة
                fn = getattr(w, hook, None)
                if fn is None:
                    continue
                try:
                    out = fn(idx)
                    if hook == "_propagate_repetitions" and out:
                        rows += list(out)
                except Exception:
                    _swallowed()
        g = self._current_group()
        gid = g.rule_id if g is not None else None

        def _next_row(report):
            # إن بقي السطر في نفس النوع ننتقل للتالي، وإلا يأخذ التالي مكانه
            still = any(i.entry_index == idx and i.rule_id == gid and not i.waived for i in report.issues)
            return row + 1 if still else row
        self._changed(rows, keep_row=_next_row)
        self.txt_edit.setFocus()
        return True

    # ── حذف · نسخ الأصل · إعادة ترجمة ───────────────────────────
    def delete_selected(self) -> int:
        rows = [r for r in self._selected_rows() if self._has_translation(r)]
        if self.busy() or not rows:
            return 0
        if len(rows) > 1 and not getattr(self, "_quiet", False):
            ans = QMessageBox.question(
                self, "حذف الترجمة",
                "حذف ترجمة {:,} سطراً؟ تعود غير مترجمة.\nيمكن التراجع بـ Ctrl+Z.".format(len(rows)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if ans != QMessageBox.Yes:
                return 0
        self._push_undo("مراجعة — حذف الترجمة")
        for r in rows:
            self.entries[r]["translated"] = ""
            self.entries[r]["status"] = "..."
        self._changed(rows)
        return len(rows)

    def copy_source_selected(self) -> int:
        rows = [r for r in self._selected_rows()
                if str(self.entries[r].get("translated") or "") != str(self.entries[r].get("value") or "")]
        if self.busy() or not rows:
            return 0
        self._push_undo("مراجعة — نسخ الأصل")
        for r in rows:
            self.entries[r]["translated"] = self.entries[r].get("value") or ""
            self.entries[r]["status"] = "edited"
        self._changed(rows)
        return len(rows)

    def retranslate_selected(self, fn=None) -> bool:
        """إعادة ترجمة المحدد بالمحرك الحالي في الخلفية. `fn(entry) -> str` للاختبارات."""
        rows = self._selected_rows()
        if self.busy() or not rows:
            return False
        if fn is None:
            w = self._win()
            get = getattr(w, "_engine_translate_fn", None) if w is not None else None
            fn = get() if get is not None else None
            if fn is None:
                if get is None:
                    QMessageBox.information(self, TITLE, "المحرك غير متاح من هنا.")
                return False
        self._push_undo("مراجعة — إعادة ترجمة")
        self._rt_changed, self._rt_failed = set(), 0
        _collect_garbage()
        self.rt_worker = RetranslateWorker(fn, [(r, dict(self.entries[r])) for r in rows], self)
        self.rt_worker.one.connect(self._on_rt_one)
        self.rt_worker.failed_one.connect(self._on_rt_failed)
        self.rt_worker.progressed.connect(self._on_rt_progress)
        self.rt_worker.finished.connect(self._on_rt_done)
        self.rt_bar.setRange(0, max(1, len(rows)))
        self.rt_bar.setValue(0)
        self.rt_bar.setVisible(True)
        self.lbl_sel.setText("إعادة الترجمة… 0%  (0 / {:,})".format(len(rows)))
        self.rt_worker.start()
        self._update_actions()
        return True

    def _on_rt_failed(self, idx, msg):
        self._rt_failed += 1
        if self._rt_failed <= 3:
            logging.getLogger(__name__).warning("إعادة ترجمة السطر %s فشلت: %s", idx + 1, msg)

    def _on_rt_progress(self, done, total):
        self.rt_bar.setRange(0, max(1, total))
        self.rt_bar.setValue(done)
        pct = int(100 * done / max(1, total))
        self.lbl_sel.setText("إعادة الترجمة… {}%  ({:,} / {:,})".format(pct, done, total))

    def _on_rt_one(self, idx, text):
        if 0 <= idx < len(self.entries):
            self.entries[idx]["translated"] = text
            # لا «✅» لناتج فارغ — كالنافذة الرئيسية
            self.entries[idx]["status"] = "✅" if text.strip() else "❌"
            self._rt_changed.add(idx)

    def _on_rt_done(self):
        changed, failed = sorted(self._rt_changed), self._rt_failed
        self.rt_bar.setVisible(False)
        w, self.rt_worker = self.rt_worker, None
        if w is not None:
            w.wait(2000)
            w.deleteLater()
        msg = "أُعيدت ترجمة {:,} سطراً".format(len(changed))
        if failed:
            msg += " — فشل {:,}".format(failed)
        self._note = msg                             # تبقى ظاهرة بعد انتهاء تحديث النتائج
        if changed:
            self._changed(changed)
        else:
            self._drop_empty_undo("مراجعة — إعادة ترجمة")
        self._update_actions()
        self.lbl_sel.setText(msg)

    def _drop_empty_undo(self, label):
        """لم يتغيّر شيء: لا نترك خطوة تراجع فارغة."""
        win = self._win()
        stack = getattr(win, "_undo_stack", None) if win is not None else None
        if stack and stack[-1].get("label") == label:
            stack.pop()
            self._undo_depth = max(0, self._undo_depth - 1)
            if hasattr(win, "_update_undo_actions"):
                win._update_undo_actions()

    # ── التراجع داخل المراجعة ─────────────────────────────────────
    def undo_last(self) -> bool:
        w = self._win()
        if self.busy() or w is None or not getattr(w, "_undo_stack", None) or not hasattr(w, "_undo"):
            return False
        if self._undo_depth <= 0:
            # لا نتراجع من هنا عن عمل تم قبل فتح المراجعة
            self._note = "لا يوجد في المراجعة ما يُتراجع عنه"
            self._update_actions()
            return False
        self._keep_pending_edit()
        self._undo_depth -= 1
        before = [(e.get("translated"), e.get("status")) for e in self.entries]
        try:
            w._undo()
        except Exception:
            _swallowed()
            return False
        rows = [i for i, e in enumerate(self.entries)
                if i < len(before) and (e.get("translated"), e.get("status")) != before[i]]
        if rows and self.report is not None:
            cur = self.lst_lines.currentIndex()
            self._changed(rows, keep_row=cur.row() if cur.isValid() else 0)
        return True

    # ── قائمة النقر الأيمن ────────────────────────────────────────
    def _context_menu(self, pos):
        ix = self.lst_lines.indexAt(pos)
        if ix.isValid() and not self.lst_lines.selectionModel().isSelected(ix):
            self.lst_lines.setCurrentIndex(ix)
        m = self.build_context_menu()
        m.exec(self.lst_lines.viewport().mapToGlobal(pos))

    def build_context_menu(self) -> QMenu:
        sel = self.selected_issues()
        rows = self._selected_rows()
        n = len(rows)
        suf = " ({:,})".format(n) if n > 1 else ""
        busy = self.busy()
        m = QMenu(self)
        a = m.addAction("انتقل إلى السطر", self._goto)
        a.setEnabled(bool(sel))
        a = m.addAction("تعديل الترجمة", lambda: (self.txt_edit.setFocus(), self.txt_edit.selectAll()))
        a.setEnabled(self._edit_idx >= 0 and not busy)
        m.addSeparator()
        a = m.addAction("حذف الترجمة" + suf, self.delete_selected)
        a.setEnabled(not busy and any(self._has_translation(r) for r in rows))
        a = m.addAction("نسخ الأصل كترجمة" + suf, self.copy_source_selected)
        a.setEnabled(not busy and bool(rows))
        a = m.addAction("إعادة ترجمة بالمحرك" + suf, self.retranslate_selected)
        a.setEnabled(not busy and bool(rows))
        m.addSeparator()
        a = m.addAction("أصلح" + suf, self._fix_selected)
        a.setEnabled(not busy and any(i.fixable for i in sel))
        a = m.addAction("تجاهل" + suf, self._ignore_selected)
        a.setEnabled(not busy and bool(sel))
        m.addSeparator()
        m.addAction("تحديد الكل ({:,})".format(self.model.rowCount()), self.lst_lines.selectAll)
        return m

    def _fix_all(self):
        if not self.report:
            return
        lines = len({i.entry_index for i in self.report.issues if i.fixable and not i.waived})
        ans = QMessageBox.question(
            self, "إصلاح تلقائي",
            "سيُصلَح {:,} سطراً: محارف التحكّم، الترقيم العربي، والمسافات.\n"
            "لا يتغيّر المعنى، ويمكن التراجع بـ Ctrl+Z.".format(lines),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ans == QMessageBox.Yes:
            self.fix_all()

    def _ignore_selected(self):
        sel = self.selected_issues()
        if not sel:
            return
        for i in sel:
            self.waivers.add(i, reason="تجاهل من «مراجعة الترجمة»")
        self._save_waivers()
        rows = sorted({i.entry_index for i in sel})
        if self.report is not None:
            cur = self.lst_lines.currentIndex()
            self._changed(rows, keep_row=cur.row() if cur.isValid() else 0)

    def _save_waivers(self):
        if self.waivers.save() or getattr(self, "_waiver_warned", False):
            return
        self._waiver_warned = True
        QMessageBox.warning(
            self, TITLE,
            "تعذّر حفظ قائمة التجاهل على القرص.\nسيبقى التجاهل سارياً حتى إغلاق البرنامج فقط.")

    def unignore_all(self) -> int:
        """يعيد إظهار كل ما تم تجاهله في أسطر هذا الملف — يُرجع عدد المشاكل المستعادة."""
        if self.busy() or self.report is None:
            return 0
        rows = sorted(r for r in (getattr(self.report, "waived_idx", None) or {})
                      if 0 <= r < len(self.entries))
        if not rows:
            return 0
        if not getattr(self, "_quiet", False):
            ans = QMessageBox.question(
                self, TITLE,
                "إعادة إظهار {:,} مشكلة تم تجاهلها في هذا الملف؟".format(
                    int(getattr(self.report, "waived", 0) or len(rows))),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if ans != QMessageBox.Yes:
                return 0
        ck, store, n = self.checker, self.waivers, 0
        ck.waivers = None                            # فحص بلا تجاهل لمعرفة ما كان مخفياً
        try:
            ctx, impl = ck._context(self.entries), ck._implementations()
            for r in rows:
                _state, found, _w = ck._check_one(ctx, impl, r, self.entries[r])
                for issue in found:
                    if store.is_waived(issue):
                        store.remove(issue)
                        n += 1
        finally:
            ck.waivers = store
        self._save_waivers()
        self._changed(rows)
        return n

    def _export(self):
        if not self.report:
            return
        base = os.path.splitext(os.path.basename(self.current_file or "translation"))[0]
        path, _ = QFileDialog.getSaveFileName(
            self, "تصدير تقرير", "{}_review.html".format(base),
            "صفحة HTML (*.html);;جدول CSV (*.csv);;Markdown (*.md);;JSON (*.json)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".html"                          # اسم بلا امتداد
        try:
            qa_report.export(self.report, path)
        except Exception as exc:                       # noqa: BLE001
            QMessageBox.critical(self, TITLE, "تعذّر التصدير:\n{}".format(exc))

    # ── إعادة الرسم أثناء تحريك النافذة ─────────────────────────
    def moveEvent(self, event):
        """يخفّف رسم بطاقات QA أثناء سحب النافذة على Windows.

        تحريك نافذة Qt يولّد سلسلة كثيفة من أحداث الحركة وإعادة الرسم. قائمة
        المراجعة تستخدم رساماً مخصصاً يحسب قصّ النصوص والخطوط لكل بطاقة؛ تعليق
        تحديث قائمتي النتائج مؤقتاً يمنع هذا العمل من منافسة حركة النافذة.
        لا تُحجب البيانات أو العامل الخلفي، وتعود القائمتان للرسم بعد 80ms من
        آخر حركة (وبحد أقصى تحديث واحد كل 80ms أثناء السحب الطويل).
        """
        self._suspend_review_repaints()
        super().moveEvent(event)

    def _suspend_review_repaints(self):
        if getattr(self, "_closing", False):
            return
        self._review_repaint_suspended = True
        for view in (getattr(self, "lst_lines", None), getattr(self, "lst_groups", None)):
            if view is not None:
                view.setUpdatesEnabled(False)
        timer = getattr(self, "_move_repaint_timer", None)
        if timer is not None:
            timer.start()

    def _restore_review_repaints(self):
        if not getattr(self, "_review_repaint_suspended", False):
            return
        self._review_repaint_suspended = False
        for view in (getattr(self, "lst_lines", None), getattr(self, "lst_groups", None)):
            if view is not None:
                view.setUpdatesEnabled(True)
                view.update()
                viewport = getattr(view, "viewport", None)
                if viewport is not None:
                    viewport().update()

    def _stop_workers(self):
        self._closing = True
        self._move_repaint_timer.stop()
        self._restore_review_repaints()
        self._recheck_pending_rows.clear()
        self._recheck_pending_keep = None
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(5000)
        if self.recheck_worker is not None and self.recheck_worker.isRunning():
            self.recheck_worker.stop()
            self.recheck_worker.wait(5000)
        if self.rt_worker is not None and self.rt_worker.isRunning():
            self.rt_worker.stop()
            self.rt_worker.wait(5000)

    def closeEvent(self, event):
        if not self._closing:
            self._keep_pending_edit(closing=True)
        self._stop_workers()
        event.accept()

    def done(self, r):
        if not self._closing:
            self._keep_pending_edit(closing=True)
        self._stop_workers()
        super().done(r)


# أسماء قديمة للتوافق
QACheckDialog = ReviewDialog


def open_qa_dialog(parent, entries, current_file="", engine=None,
                   on_goto=None, on_changed=None, app_version="",
                   waivers_path=None, on_rows_changed=None):
    """on_rows_changed(rows) — تحديث سريع للأسطر المتغيّرة فقط؛ إن أُعطي لا يُستعمل on_changed."""
    dlg = ReviewDialog(parent, entries, current_file, engine=engine,
                       app_version=app_version, waivers_path=waivers_path)
    if on_goto:
        dlg.goto_requested.connect(on_goto)
    if on_rows_changed:
        dlg.rows_changed.connect(on_rows_changed)
    elif on_changed:
        dlg.entries_changed.connect(on_changed)
    return dlg

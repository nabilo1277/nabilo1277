#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مستخرج مصطلحات اللعبة التلقائي — يفحص الملف لاكتشاف أسماء الشخصيات والأماكن
والمصطلحات المتكررة غير الموجودة في القاموس، مع إمكانية ترجمتها وإضافتها دفعة واحدة.

منطق الاستخراج في utils/glossary_extractor.py (بلا Qt) — هذا الملف واجهة فقط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import threading
import time
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from utils import glossary_extractor as GE
from ui.glossary_widgets import StatCard, theme_mode_for, theme_token

try:
    from ui import pro_theme as T
    from ui.pro_icons import write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    write_svg_files = None

TITLE = "مستخرج مصطلحات اللعبة التلقائي"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter


class _ExtractWorker(QObject):
    progress = Signal(int, int)
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, entries, existing_terms, min_count: int, limit: int, cancel_ev: threading.Event):
        super().__init__()
        self._entries = entries
        self._existing = list(existing_terms or ())
        self._min_count = int(min_count)
        self._limit = int(limit)
        self._cancel_ev = cancel_ev
        self._last_pct = -1

    @Slot()
    def run(self):
        try:
            def _on_prog(cur, total):
                if self._cancel_ev.is_set():
                    return False
                pct = int(cur * 100 / max(1, total))
                if pct >= self._last_pct + 2 or pct == 0 or cur >= total:
                    self._last_pct = pct
                    self.progress.emit(int(cur), int(total))
                    # تسليم الـ GIL لحظةً لتتحدّث الواجهة بسلاسة ولا تبيضّ
                    time.sleep(0.001)
                return True

            terms = GE.extract_game_terms(
                self._entries,
                existing_terms=self._existing,
                min_count=self._min_count,
                limit=self._limit,
                progress_cb=_on_prog,
                cancel_event=self._cancel_ev,
            )
            self.done.emit([] if self._cancel_ev.is_set() else terms)
        except Exception as exc:
            _swallowed()
            self.failed.emit(str(exc))


class _BatchTermTranslateWorker(QObject):
    done = Signal(dict)     # term -> arabic
    failed = Signal(str)

    _GLOSSARY_NOTE = (
        "GLOSSARY TERM MODE: Translate each entry as a concise standalone base dictionary/UI term "
        "WITHOUT leading Arabic definite article (الـ): Harvest → حصاد (NOT الحصاد); "
        "Mining → تعدين (NOT التعدين); Blacksmith → حداد (NOT الحداد); Save → حفظ (NOT الحفظ); "
        "Attack → هجوم (NOT الهجوم); Health → صحة (NOT الصحة). Keep الـ only in fixed Arabic iḍāfa "
        "(e.g. جرعة الصحة، حفظ اللعبة)."
    )

    def __init__(self, engine, terms: List[str], *, strip_al: bool = True):
        super().__init__()
        self._engine = engine
        self._terms = list(terms)
        self._strip_al = bool(strip_al)

    @Slot()
    def run(self):
        prev_tm = getattr(self._engine, "tm_enabled", None)
        prev_ctx = getattr(self._engine, "ai_context", None)
        try:
            items = [
                {"key": f"label_term_{i}", "value": t, "translated": "", "status": ""}
                for i, t in enumerate(self._terms)
            ]
            # تجاوز ذاكرة الترجمة القديمة والكاش حتى لا تُعاد ترجمات سابقة مبدوءة بـ «الـ»
            if prev_tm is not None:
                self._engine.tm_enabled = False
            cache = getattr(self._engine, "_cache", None)
            cache_key_fn = getattr(self._engine, "cache_key", None)
            if isinstance(cache, dict) and callable(cache_key_fn):
                lock = getattr(self._engine, "_lock", None)
                if lock is not None:
                    with lock:
                        for t in self._terms:
                            cache.pop(cache_key_fn(t), None)
                else:
                    for t in self._terms:
                        cache.pop(cache_key_fn(t), None)
            try:
                from translation_engine.ai_context import AIContextSettings
                if isinstance(prev_ctx, AIContextSettings):
                    g_ctx = AIContextSettings.from_dict(prev_ctx.to_dict())
                    g_ctx.enabled = True
                    g_ctx.short_labels = True
                    g_ctx.include_keys = False
                    g_ctx.neighbors = 0
                    g_ctx.notes = (
                        (g_ctx.notes.strip() + "\n" + self._GLOSSARY_NOTE)
                        if g_ctx.notes.strip() else self._GLOSSARY_NOTE
                    )
                else:
                    g_ctx = AIContextSettings(
                        enabled=True,
                        short_labels=True,
                        include_keys=False,
                        neighbors=0,
                        notes=self._GLOSSARY_NOTE,
                    )
                self._engine.ai_context = g_ctx
            except Exception:
                _swallowed()

            self._engine.translate_batch(items)
            out: Dict[str, str] = {}
            for orig, it in zip(self._terms, items):
                tr = str(it.get("translated", "") or "").strip()
                if tr and tr != orig:
                    if self._strip_al:
                        tr = GE.strip_redundant_al(orig, tr)
                    out[orig] = tr
            self.done.emit(out)
        except Exception as exc:
            _swallowed()
            self.failed.emit(str(exc))
        finally:
            if prev_tm is not None:
                self._engine.tm_enabled = prev_tm
            self._engine.ai_context = prev_ctx


class _ExtractProgressDialog(QDialog):
    """نافذة تقدّم خفيفة في خيط الواجهة لضمان أمان إشارات QThread ومنع أي تجمّد."""

    def __init__(self, parent, total_rows: int, cancel_ev: threading.Event, thread: QThread):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setFixedWidth(410)
        self._cancel_ev = cancel_ev
        self._thread = thread
        self._total_rows = max(0, int(total_rows))
        self.result_terms: Optional[List[GE.ExtractedTerm]] = None
        self.cancelled = False
        self.finished_scan = False
        self.error_msg = ""

        mode = theme_mode_for(parent)
        bg = theme_token(mode, "bg1", "#0b0f1c")
        bg3 = theme_token(mode, "bg3", "#171e36")
        bd = theme_token(mode, "border", "#1c2340")
        fg = theme_token(mode, "text", "#eef1fb")
        muted = theme_token(mode, "text3", "#6c7494")
        accent = theme_token(mode, "accent", "#6e6df2")
        accent2 = theme_token(mode, "accent2", "#22d3ee")

        pal = self.palette()
        pal.setColor(QPalette.Window, QColor(bg))
        pal.setColor(QPalette.WindowText, QColor(fg))
        self.setPalette(pal)

        base_qss = ""
        if T is not None and write_svg_files is not None:
            try:
                base_qss = T.build_pro_qss(mode, write_svg_files(T.tok(mode)))
            except Exception:
                _swallowed()
                base_qss = ""
        self.setStyleSheet(
            base_qss
            + f"\nQDialog {{ background: {bg}; color: {fg}; }}\n"
            + f"QProgressBar#ExtractBar {{ background: {bg3}; border: 1px solid {bd}; "
              f"border-radius: 5px; min-height: 10px; max-height: 10px; color: transparent; }}\n"
            + f"QProgressBar#ExtractBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
              f"stop:0 {accent}, stop:1 {accent2}); border-radius: 4px; }}\n"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        self._lbl_msg = QLabel("جارٍ استخراج المصطلحات من الملف…", self)
        self._lbl_msg.setStyleSheet("font-weight: 600; font-size: 10pt; background: transparent;")
        lay.addWidget(self._lbl_msg)

        self._bar = QProgressBar(self)
        self._bar.setObjectName("ExtractBar")
        self._bar.setTextVisible(False)
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        lay.addWidget(self._bar)

        row = QHBoxLayout()
        self._lbl_count = QLabel(f"0%  ·  0 / {self._total_rows:,}", self)
        self._lbl_count.setStyleSheet(f"color: {muted}; font-size: 9pt; background: transparent;")
        row.addWidget(self._lbl_count)
        row.addStretch()
        self._btn_cancel = QPushButton("إلغاء", self)
        self._btn_cancel.setProperty("variant", "ghost")
        self._btn_cancel.clicked.connect(self.cancel_scan)
        row.addWidget(self._btn_cancel)
        lay.addLayout(row)

    @Slot(int, int)
    def on_progress(self, cur: int, total: int):
        if self.finished_scan or self.cancelled:
            return
        pct = int(cur * 100 / max(1, total))
        self._bar.setValue(pct)
        self._lbl_count.setText(f"{pct}%  ·  {cur:,} / {total:,}")

    @Slot(list)
    def on_done(self, res: list):
        self.result_terms = res
        self.finished_scan = True
        self._thread.quit()
        if not self.cancelled:
            self._bar.setValue(100)
            self.accept()

    @Slot(str)
    def on_failed(self, err: str):
        self.error_msg = err
        self.finished_scan = True
        self._thread.quit()
        if not self.cancelled:
            self.reject()

    @Slot()
    def cancel_scan(self):
        if self.cancelled:
            return
        self.cancelled = True
        self._cancel_ev.set()
        self._btn_cancel.setEnabled(False)
        self._btn_cancel.setText("جارٍ الإلغاء…")
        self._thread.quit()
        self.reject()

    def reject(self):
        if not self.finished_scan and not self.cancelled:
            self.cancelled = True
            self._cancel_ev.set()
            self._thread.quit()
        super().reject()


def run_glossary_extraction(
    parent,
    entries,
    existing_terms=(),
    min_count: int = 2,
    limit: int = 400,
) -> Optional[List[GE.ExtractedTerm]]:
    cancel_ev = threading.Event()
    thread = QThread(parent)
    worker = _ExtractWorker(entries, existing_terms, min_count, limit, cancel_ev)
    worker.moveToThread(thread)

    dlg = _ExtractProgressDialog(parent, len(entries or ()), cancel_ev, thread)

    worker.progress.connect(dlg.on_progress, Qt.QueuedConnection)
    worker.done.connect(dlg.on_done, Qt.QueuedConnection)
    worker.failed.connect(dlg.on_failed, Qt.QueuedConnection)
    thread.started.connect(worker.run)

    try:
        # رسم النافذة بالكامل قبل بدء الخيط الخلفي حتى لا تظهر مساحة بيضاء فارغة
        dlg.show()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
        QTimer.singleShot(50, thread.start)
        dlg.exec()
    finally:
        if not dlg.finished_scan:
            dlg.cancelled = True
            cancel_ev.set()
        thread.quit()
        thread.wait(5000)
        worker.deleteLater()
        thread.deleteLater()
        dlg.deleteLater()

    if dlg.error_msg and not dlg.cancelled:
        QMessageBox.warning(parent, TITLE, f"تعذّر استخراج المصطلحات:\n{dlg.error_msg}")
        return None
    return None if dlg.cancelled else dlg.result_terms


class GlossaryExtractorDialog(QDialog):
    """واجهة عرض وتعديل وإضافة مصطلحات اللعبة المستخرجة تلقائياً."""

    terms_added = Signal(list, bool)  # ([(src, tgt), ...], apply_to_existing)

    def __init__(
        self,
        parent,
        entries: List[dict],
        glossary,
        extracted: List[GE.ExtractedTerm],
        engine=None,
        provider_ready_fn=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setMinimumSize(1000, 660)
        self.resize(1120, 720)

        self._entries = entries
        self._glossary = glossary
        self._extracted = list(extracted or [])
        self._engine = engine
        self._provider_ready_fn = provider_ready_fn

        self._mode = theme_mode_for(self)
        self._colors = {
            "bg": theme_token(self._mode, "bg0", "#111622"),
            "card": theme_token(self._mode, "bg2", "#182030"),
            "bg3": theme_token(self._mode, "bg3", "#222b3d"),
            "border": theme_token(self._mode, "border", "#2a354b"),
            "text": theme_token(self._mode, "text", "#eef1fb"),
            "muted": theme_token(self._mode, "text3", "#8b95aa"),
            "accent": theme_token(self._mode, "accent", "#4f8cff"),
            "success": theme_token(self._mode, "success", "#3fb68b"),
            "warning": theme_token(self._mode, "warning", "#f5a623"),
        }

        # State keyed by lowercase term for stable edits across filter/search
        self._checked: Dict[str, bool] = {}
        self._translations: Dict[str, str] = {}
        for item in self._extracted:
            low = item.term.lower()
            sugg = GE.strip_redundant_al(item.term, item.suggested_translation) if item.suggested_translation else ""
            self._translations[low] = sugg
            # Default-check high-signal items or any item with pre-detected translation
            self._checked[low] = bool(sugg) or (
                item.category in ("proper_noun", "multi_cap")
            )

        self._syncing = False
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_BatchTermTranslateWorker] = None
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._populate_table)

        self._build_ui()
        self._apply_local_qss()
        self._populate_table()
        self._update_stats()

    def _apply_local_qss(self):
        c = self._colors
        self.setStyleSheet(
            f"""
            QDialog {{ background: {c['bg']}; color: {c['text']}; }}
            QFrame#ExtractCard, QFrame#StatCardG {{
                background: {c['card']};
                border: 1px solid {c['border']};
                border-radius: 10px;
            }}
            QLabel#StatValueG {{ font-size: 16pt; font-weight: 700; }}
            QLabel#StatCaptionG {{ color: {c['muted']}; font-size: 9pt; }}
            QTableWidget {{
                background: {c['card']};
                border: 1px solid {c['border']};
                border-radius: 8px;
                gridline-color: {c['border']};
            }}
            QPushButton#PrimaryAddBtn {{
                background: {c['accent']};
                color: #ffffff;
                font-weight: 700;
                border-radius: 7px;
                padding: 7px 16px;
            }}
            QPushButton#PrimaryAddBtn:disabled {{
                background: {c['bg3']};
                color: {c['muted']};
            }}
            """
        )

    def _build_ui(self):
        c = self._colors
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        lbl_title = QLabel(TITLE)
        lbl_title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        lbl_sub = QLabel(
            "يكتشف الأسماء والمصطلحات والأماكن المتكررة في الملف لتثبيت ترجمتها في القاموس قبل بدء الترجمة."
        )
        lbl_sub.setStyleSheet(f"color: {c['muted']}; font-size: 9pt;")
        root.addWidget(lbl_title)
        root.addWidget(lbl_sub)

        # Stats Row
        kpi = QHBoxLayout()
        kpi.setSpacing(8)
        self._card_found = StatCard("مصطلحات مكتشفة", c["accent"], self)
        self._card_ready = StatCard("جاهزة للإضافة للقاموس", c["success"], self)
        self._card_hits = StatCard("إجمالي تكراراتها بالملف", c["warning"], self)
        for card in (self._card_found, self._card_ready, self._card_hits):
            kpi.addWidget(card, 1)
        root.addLayout(kpi)

        # Filter & Actions Toolbar
        bar_frame = QFrame(self)
        bar_frame.setObjectName("ExtractCard")
        bar = QHBoxLayout(bar_frame)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(8)

        bar.addWidget(QLabel("الحد الأدنى للتكرار:"))
        self._spn_min = QSpinBox()
        self._spn_min.setRange(1, 500)
        self._spn_min.setValue(2)
        self._spn_min.setFixedWidth(68)
        bar.addWidget(self._spn_min)

        btn_rescan = QPushButton("إعادة الفحص")
        btn_rescan.clicked.connect(self._rescan)
        bar.addWidget(btn_rescan)

        bar.addWidget(QLabel("الفئة:"))
        self._cmb_cat = QComboBox()
        self._cmb_cat.addItem("كل الفئات", "all")
        for cid, clbl in GE.CATEGORY_LABELS_AR.items():
            self._cmb_cat.addItem(clbl, cid)
        self._cmb_cat.currentIndexChanged.connect(lambda *_: self._populate_table())
        bar.addWidget(self._cmb_cat)

        self._ed_search = QLineEdit()
        self._ed_search.setPlaceholderText("بحث في المصطلحات…")
        self._ed_search.setClearButtonEnabled(True)
        self._ed_search.textChanged.connect(lambda *_: self._search_timer.start())
        bar.addWidget(self._ed_search, 1)

        root.addWidget(bar_frame)

        # Quick Selection + Auto-Translate Row
        sel_bar = QHBoxLayout()
        sel_bar.setSpacing(6)
        btn_all = QPushButton("تحديد الظاهر")
        btn_none = QPushButton("إلغاء تحديد الكل")
        btn_translated = QPushButton("تحديد المترجم فقط")
        btn_all.clicked.connect(lambda: self._bulk_check(True))
        btn_none.clicked.connect(lambda: self._bulk_check(False))
        btn_translated.clicked.connect(self._check_only_with_translation)
        for b in (btn_all, btn_none, btn_translated):
            sel_bar.addWidget(b)
        sel_bar.addStretch()
        self._chk_strip_al = QCheckBox("إزالة «الـ» الزائدة تلقائياً")
        self._chk_strip_al.setChecked(True)
        self._chk_strip_al.setToolTip(
            "يحذف «الـ» الزائدة من المصطلحات المفردة (مثل: الحصاد ← حصاد، الحفظ ← حفظ) "
            "مع الحفاظ على التعابير الثابتة والإضافات مثل «جرعة الصحة»."
        )
        sel_bar.addWidget(self._chk_strip_al)
        btn_strip_al = QPushButton("✂️ تنظيف «الـ»")
        btn_strip_al.setToolTip("إزالة «الـ» الزائدة من الترجمات الظاهرة في الجدول")
        btn_strip_al.clicked.connect(self._strip_al_visible)
        sel_bar.addWidget(btn_strip_al)
        self._btn_ai_fill = QPushButton("✨ اقتراح ترجمة للمحدد بالمحرك")
        self._btn_ai_fill.setEnabled(self._engine is not None)
        self._btn_ai_fill.clicked.connect(self._auto_translate_checked)
        sel_bar.addWidget(self._btn_ai_fill)
        root.addLayout(sel_bar)

        # Table (fixed/interactive widths avoid O(rows*cols) ResizeToContents layout lag)
        self._table = QTableWidget(0, 6, self)
        self._table.setHorizontalHeaderLabels([
            "إضافة", "المصطلح الأصلي", "الترجمة العربية (انقر للتعديل)", "الفئة", "التكرار", "مثال من الملف"
        ])
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(30)
        self._table.setWordWrap(False)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 56)
        self._table.setColumnWidth(1, 195)
        self._table.setColumnWidth(2, 220)
        self._table.setColumnWidth(3, 175)
        self._table.setColumnWidth(4, 72)
        self._table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self._table, 1)

        # Footer
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._chk_apply_existing = QCheckBox("تطبيق المصطلحات المضافة على الأسطر المترجمة حالياً")
        self._chk_apply_existing.setChecked(True)
        foot.addWidget(self._chk_apply_existing)
        foot.addStretch()

        btn_export = QPushButton("تصدير قائمة (TXT)…")
        btn_export.clicked.connect(self._export_txt)
        self._btn_add = QPushButton("إضافة المحدد للقاموس (0)")
        self._btn_add.setObjectName("PrimaryAddBtn")
        self._btn_add.clicked.connect(self._commit_to_glossary)
        btn_close = QPushButton("إغلاق")
        btn_close.clicked.connect(self.reject)

        for b in (btn_export, self._btn_add, btn_close):
            foot.addWidget(b)
        root.addLayout(foot)

    def _filtered_items(self) -> List[GE.ExtractedTerm]:
        cat = self._cmb_cat.currentData() or "all"
        q = self._ed_search.text().strip().lower()
        out = []
        for item in self._extracted:
            if cat != "all" and item.category != cat:
                continue
            if q and q not in item.term.lower() and q not in self._translations.get(item.term.lower(), "").lower():
                continue
            out.append(item)
        return out

    def _populate_table(self):
        items = self._filtered_items()
        self._syncing = True
        self._table.setUpdatesEnabled(False)
        try:
            self._table.setRowCount(len(items))
            for r, item in enumerate(items):
                low = item.term.lower()
                it_chk = QTableWidgetItem()
                it_chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                it_chk.setCheckState(Qt.Checked if self._checked.get(low) else Qt.Unchecked)
                it_chk.setData(Qt.UserRole, item.term)

                it_src = QTableWidgetItem(item.term)
                it_src.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                it_src.setTextAlignment(_LEFT)

                it_tgt = QTableWidgetItem(self._translations.get(low, ""))
                it_tgt.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                it_tgt.setData(Qt.UserRole, item.term)

                it_cat = QTableWidgetItem(item.category_label)
                it_cat.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)

                it_cnt = QTableWidgetItem(f"{item.count:,}")
                it_cnt.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                it_cnt.setTextAlignment(Qt.AlignCenter)

                sample = item.samples[0] if item.samples else ""
                it_smp = QTableWidgetItem(sample)
                it_smp.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                it_smp.setTextAlignment(_LEFT)
                if len(item.samples) > 1:
                    it_smp.setToolTip("\n".join(item.samples))

                self._table.setItem(r, 0, it_chk)
                self._table.setItem(r, 1, it_src)
                self._table.setItem(r, 2, it_tgt)
                self._table.setItem(r, 3, it_cat)
                self._table.setItem(r, 4, it_cnt)
                self._table.setItem(r, 5, it_smp)
        finally:
            self._table.setUpdatesEnabled(True)
            self._syncing = False

    def _ready_pairs(self) -> List[Tuple[str, str]]:
        pairs: List[Tuple[str, str]] = []
        for item in self._extracted:
            low = item.term.lower()
            if not self._checked.get(low):
                continue
            tgt = self._translations.get(low, "").strip()
            if tgt:
                pairs.append((item.term, tgt))
        return pairs

    def _update_stats(self):
        ready_pairs = self._ready_pairs()
        checked_terms = [it for it in self._extracted if self._checked.get(it.term.lower())]
        total_hits = sum(it.count for it in checked_terms)
        self._card_found.set(f"{len(self._extracted):,}", "مرشح غير موجود بالقاموس")
        self._card_ready.set(
            f"{len(ready_pairs):,}",
            f"محدد كلياً: {len(checked_terms):,} (أضف ترجمة ليُضاف للقاموس)",
        )
        self._card_hits.set(f"{total_hits:,}", "ظهور في الملف للمصطلحات المحددة")
        self._btn_add.setText(f"إضافة المحدد للقاموس ({len(ready_pairs):,})")
        self._btn_add.setEnabled(len(ready_pairs) > 0)

    def _on_item_changed(self, item: QTableWidgetItem):
        if self._syncing:
            return
        col = item.column()
        term = item.data(Qt.UserRole)
        if not term:
            return
        low = str(term).lower()
        if col == 0:
            self._checked[low] = item.checkState() == Qt.Checked
            self._update_stats()
        elif col == 2:
            txt = item.text().strip()
            self._translations[low] = txt
            if txt:
                self._checked[low] = True
                self._syncing = True
                try:
                    chk_it = self._table.item(item.row(), 0)
                    if chk_it is not None:
                        chk_it.setCheckState(Qt.Checked)
                finally:
                    self._syncing = False
            self._update_stats()

    def _bulk_check(self, on: bool):
        for item in self._filtered_items():
            self._checked[item.term.lower()] = bool(on)
        self._populate_table()
        self._update_stats()

    def _check_only_with_translation(self):
        for item in self._extracted:
            low = item.term.lower()
            self._checked[low] = bool(self._translations.get(low, "").strip())
        self._populate_table()
        self._update_stats()

    def _rescan(self):
        existing = self._glossary.get_all().keys() if self._glossary is not None else ()
        res = run_glossary_extraction(
            self,
            self._entries,
            existing_terms=existing,
            min_count=self._spn_min.value(),
        )
        if res is None:
            return
        self._extracted = res
        strip_on = self._chk_strip_al.isChecked()
        for item in self._extracted:
            low = item.term.lower()
            sugg = (
                GE.strip_redundant_al(item.term, item.suggested_translation)
                if strip_on and item.suggested_translation else item.suggested_translation
            )
            self._translations.setdefault(low, sugg)
            if low not in self._checked:
                self._checked[low] = bool(self._translations[low]) or (
                    item.category in ("proper_noun", "multi_cap")
                )
        self._populate_table()
        self._update_stats()

    def _strip_al_visible(self):
        changed = 0
        for item in self._filtered_items():
            low = item.term.lower()
            cur = self._translations.get(low, "").strip()
            if not cur:
                continue
            cleaned = GE.strip_redundant_al(item.term, cur)
            if cleaned != cur:
                self._translations[low] = cleaned
                changed += 1
        if changed:
            self._populate_table()
            self._update_stats()

    def _auto_translate_checked(self):
        if self._engine is None:
            return
        if self._worker_thread is not None:
            return
        if callable(self._provider_ready_fn) and not self._provider_ready_fn():
            return

        to_translate = [
            item.term for item in self._extracted
            if self._checked.get(item.term.lower())
            and not self._translations.get(item.term.lower(), "").strip()
        ]
        if not to_translate:
            QMessageBox.information(
                self,
                TITLE,
                "حدّد مصطلحات بدون ترجمة أولاً ليتم اقتراح ترجماتها بالمحرك.",
            )
            return
        if len(to_translate) > 250:
            to_translate = to_translate[:250]

        self._btn_ai_fill.setEnabled(False)
        self._btn_ai_fill.setText(f"جارٍ ترجمة {len(to_translate):,} مصطلح…")

        self._worker_thread = QThread(self)
        self._worker = _BatchTermTranslateWorker(
            self._engine,
            to_translate,
            strip_al=self._chk_strip_al.isChecked(),
        )
        self._worker.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_auto_translated, Qt.QueuedConnection)
        self._worker.failed.connect(self._on_auto_translate_failed, Qt.QueuedConnection)
        self._worker.done.connect(self._worker_thread.quit)
        self._worker.failed.connect(self._worker_thread.quit)
        self._worker_thread.finished.connect(self._cleanup_worker)
        self._worker_thread.start()

    @Slot()
    def _cleanup_worker(self):
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        if self._worker_thread is not None:
            self._worker_thread.deleteLater()
            self._worker_thread = None
        self._btn_ai_fill.setEnabled(self._engine is not None)
        self._btn_ai_fill.setText("✨ اقتراح ترجمة للمحدد بالمحرك")

    @Slot(dict)
    def _on_auto_translated(self, mapping: dict):
        for term, tr in (mapping or {}).items():
            low = str(term).lower()
            if tr and not self._translations.get(low, "").strip():
                self._translations[low] = tr
        self._populate_table()
        self._update_stats()

    @Slot(str)
    def _on_auto_translate_failed(self, err: str):
        QMessageBox.warning(self, TITLE, f"تعذّرت ترجمة المصطلحات:\n{err}")

    def _export_txt(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "حفظ المصطلحات المستخرجة",
            "extracted_glossary.txt",
            "Text (*.txt)",
        )
        if not path:
            return
        lines = []
        for item in self._extracted:
            low = item.term.lower()
            if self._checked.get(low):
                tr = self._translations.get(low, "").strip()
                lines.append(f"{item.term} = {tr}" if tr else f"{item.term} = ")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + ("\n" if lines else ""))
        except Exception as exc:
            _swallowed()
            QMessageBox.critical(self, TITLE, f"تعذّر حفظ الملف:\n{exc}")

    def _commit_to_glossary(self):
        pairs = self._ready_pairs()
        if not pairs:
            return
        self.terms_added.emit(pairs, bool(self._chk_apply_existing.isChecked()))
        self.accept()

    def closeEvent(self, ev):
        if self._worker_thread is not None and self._worker_thread.isRunning():
            try:
                if hasattr(self._engine, "stop"):
                    self._engine.stop()
            except Exception:
                _swallowed()
            self._worker_thread.quit()
            self._worker_thread.wait(1500)
        super().closeEvent(ev)

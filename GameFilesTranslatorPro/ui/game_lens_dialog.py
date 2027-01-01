#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عدسة اللعبة — واجهة التقاط الشاشة ومقارنة نصوصها بملفات المشروع.

ما تفعله:
  1) «التقاط الشاشة» يُخفي النافذة، يلتقط ما على الشاشة (أو صورة من ملف)،
     ثم يقرأ نصوصها بمحرّك OCR ويقارنها بسلاسل المشروع.
  2) الصورة على اليسار مع **إطار على كل سطر قُرئ** (أخضر: في الملفات ·
     أصفر: قريب · أحمر: خارج الملفات) — فتعرف بالنظر أي نص يفلت من الترجمة.
  3) جدول على اليمين: النص المقروء · الحالة · أقرب سطر في ملفاتك · نسبة التشابه.
     نقر مزدوج ينقلك إلى السطر في الجدول الرئيسي.
  4) «حفظ التقرير» يكتب تقرير Markdown جاهزاً للمشاركة.

المنطق كله في qa/game_lens.py (بلا Qt) — هذا الملف واجهة فقط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
import weakref
from typing import List, Optional

from PySide6.QtCore import QObject, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from qa import game_lens as L

try:
    from ui import pro_theme as T
except Exception:                                   # pragma: no cover
    _swallowed()
    T = None


class LensWorker(QObject):
    """تشغيل OCR خارج خيط الواجهة (قد يستغرق ثواني على صورة كبيرة)."""

    done = Signal(object)          # LensReport
    failed = Signal(str)

    def __init__(self, image, entries, engine=None, threshold=L.DEFAULT_THRESHOLD):
        super().__init__()
        self._image = image
        self._entries = entries
        self._engine = engine
        self._threshold = threshold

    def run(self):
        try:
            rep = L.lens(self._image, self._entries, engine=self._engine,
                         threshold=self._threshold)
            self.done.emit(rep)
        except L.OcrError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:                       # pragma: no cover
            _swallowed()
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class LensPreview(QLabel):
    """صورة الشاشة مع إطارات الأسطر المقروءة."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(360, 240)
        self.setStyleSheet("background:#0b1220; border:1px solid #22314d; border-radius:8px;")
        self._image: Optional[QImage] = None
        self._hits: List[L.LensHit] = []
        self._scale = 1.0
        self._prep_scale = 1.0      # مربّعات OCR محسوبة على الصورة **المكبَّرة**

    def set_image(self, image: Optional[QImage]):
        self._image = image
        self._render()

    def set_hits(self, hits: List[L.LensHit], prep_scale: float = 1.0):
        self._hits = list(hits or [])
        self._prep_scale = float(prep_scale or 1.0)
        self._render()

    def _render(self):
        if self._image is None or self._image.isNull():
            self.setText("لا صورة بعد — اضغط «التقاط الشاشة» أو «فتح صورة…»")
            return
        avail = self.size() - QSize(8, 8)
        pm = QPixmap.fromImage(self._image).scaled(
            max(80, avail.width()), max(60, avail.height()),
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._scale = pm.width() / max(1, self._image.width())
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        k = self._scale / max(1e-6, self._prep_scale)
        for h in self._hits:
            x, y, w, hh = h.line.box
            col = QColor(L.STATUS_COLORS.get(h.status, "#888"))
            painter.setPen(QPen(col, 2))
            painter.drawRect(QRect(int(x * k), int(y * k),
                                   max(2, int(w * k)), max(2, int(hh * k))))
        painter.end()
        self.setPixmap(pm)


class GameLensDialog(QDialog):
    """نافذة عدسة اللعبة."""

    entryRequested = Signal(int)        # فهرس السطر في قائمة الترجمة

    def __init__(self, parent=None, entries=None, engine=None):
        super().__init__(parent)
        self.setWindowTitle("عدسة اللعبة — ما الذي يفلت من الترجمة؟")
        self.setMinimumSize(980, 620)
        self.entries = entries if entries is not None else []
        cfg = getattr(parent, "config", None)
        self._cfg = cfg if hasattr(cfg, "get") else None
        saved = str(self._cfg.get("ocr_engine_path", "") or "") if self._cfg else ""
        self._engine = engine if engine is not None else L.find_engine(binary=saved)
        self._report: Optional[L.LensReport] = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[LensWorker] = None
        self._busy = False
        self._build()
        self._refresh_engine_line()

    # ── البناء ────────────────────────────────────────────────────
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("عدسة اللعبة")
        title.setStyleSheet("font-size:15pt; font-weight:600;")
        head.addWidget(title)
        head.addStretch(1)
        self.lbl_engine = QLabel("")
        self.lbl_engine.setStyleSheet("color:#8da2c0;")
        head.addWidget(self.lbl_engine)
        v.addLayout(head)

        # ── صف حالة المحرّك: مسار · تحديد · إعادة فحص · حزمة اللغة ──
        eng_row = QHBoxLayout()
        self.lbl_engine_state = QLabel("")
        self.lbl_engine_state.setWordWrap(True)
        eng_row.addWidget(self.lbl_engine_state, 1)
        self.btn_pick = QPushButton("تحديد \u2066tesseract.exe\u2069…\u200f")
        self.btn_pick.setToolTip("إن كان tesseract مثبّتاً في مكان غير معتاد — اختر ملفه التنفيذي")
        self.btn_pick.clicked.connect(self.pick_engine)
        self.btn_rescan = QPushButton("إعادة الفحص")
        self.btn_rescan.setToolTip("بعد التثبيت: أعِد البحث بلا إغلاق البرنامج")
        self.btn_rescan.clicked.connect(self.rescan_engine)
        for b in (self.btn_pick, self.btn_rescan):
            eng_row.addWidget(b)
        v.addLayout(eng_row)

        hint = QLabel(
            "التقط شاشة اللعبة ⇒ يقرأ البرنامج نصوصها ويقارنها بملفاتك: "
            "الأخضر موجود في الملفات · الأصفر قريب (اختلاف بسيط) · "
            "الأحمر نصّ لا وجود له في ملفاتك (صورة/أطلس/مولَّد في اللعبة).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#a8b6cc;")
        v.addWidget(hint)

        tip = QLabel(
            "نصيحة: القراءة أدقّ مع نص الحوار الكبير. النص الصغير جداً (قوائم على خلفية "
            "متدرّجة) قد لا يُقرأ — كبّر نافذة اللعبة أو التقط لقطة مقصورة على منطقة النص.")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#7f8ea6; font-size:9pt;")
        v.addWidget(tip)

        bar = QHBoxLayout()
        self.btn_capture = QPushButton("التقاط الشاشة الآن")
        self.btn_capture.setToolTip("يُخفي هذه النافذة، ينتظر نصف ثانية، ثم يلتقط الشاشة كاملة")
        self.btn_capture.clicked.connect(self.capture_screen)
        self.btn_open = QPushButton("فتح صورة…\u200f")
        self.btn_open.clicked.connect(self.open_image)
        self.btn_save = QPushButton("حفظ التقرير…\u200f")
        self.btn_save.clicked.connect(self.save_report)
        self.btn_save.setEnabled(False)
        self.btn_close = QPushButton("إغلاق")
        # closeEvent stops the OCR worker; accept() would only hide the dialog.
        self.btn_close.clicked.connect(self.close)
        for b in (self.btn_capture, self.btn_open, self.btn_save):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.btn_close)
        v.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.preview = LensPreview()
        split.addWidget(self.preview)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        self.lbl_summary = QLabel("لم يُقرأ شيء بعد.")
        self.lbl_summary.setStyleSheet("font-weight:600;")
        self.lbl_summary.setWordWrap(True)
        rv.addWidget(self.lbl_summary)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["النص المقروء", "الحالة", "أقرب سطر في ملفاتك", "التشابه"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.itemSelectionChanged.connect(self._update_goto)
        self.table.setToolTip("نقر مزدوج على سطر موجود في ملفاتك ينقلك إليه في الجدول الرئيسي")
        rv.addWidget(self.table, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        v.addWidget(split, 1)

        nav = QHBoxLayout()
        self.btn_goto = QPushButton("اذهب إلى السطر")
        self.btn_goto.setToolTip("ينقلك إلى السطر المقروء في الجدول الرئيسي "
                                 "(أو انقر نقراً مزدوجاً على أي صف)")
        self.btn_goto.clicked.connect(self.jump_selected)
        self.btn_goto.setEnabled(False)
        nav.addWidget(self.btn_goto)
        nav.addStretch(1)
        v.addLayout(nav)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#8da2c0;")
        v.addWidget(self.status)

    # ── الحالة ────────────────────────────────────────────────────
    def _refresh_engine_line(self):
        """سطران: المحرّك (أعلى) وحالته القابلة للعلاج (تحته)."""
        if self._engine is None:
            self.lbl_engine.setText("لا محرّك OCR")
            self.lbl_engine.setStyleSheet("color:#f87171;")
            self.lbl_engine_state.setText(
                "ثبّت Tesseract ثم اضغط «إعادة الفحص» — أو «تحديد tesseract.exe…» إن كان مثبّتاً "
                f"في مكان غير معتاد.\nأمر التثبيت:  {L.install_hint()}")
            self.lbl_engine_state.setStyleSheet("color:#fbbf24;")
            self.btn_capture.setEnabled(True)
            self.btn_open.setEnabled(True)
            return
        ver = ""
        try:
            ver = self._engine.version()
        except Exception:
            _swallowed()
        self.lbl_engine.setText(f"المحرّك: {self._engine.name}" + (f" · {ver}" if ver else ""))
        self.lbl_engine.setStyleSheet("color:#8da2c0;")
        binp = getattr(self._engine, "binary", "") or ""
        langs = ""
        try:
            langs = " · لغات: " + ", ".join((self._engine.languages() or [])[:6])
        except Exception:
            _swallowed()
        warn = L.language_warning(self._engine)
        if warn:
            self.lbl_engine_state.setText(warn)
            self.lbl_engine_state.setStyleSheet("color:#fbbf24;")
        else:
            self.lbl_engine_state.setText((binp or "من PATH") + langs)
            self.lbl_engine_state.setStyleSheet("color:#7f8ea6;")

    # ── إدارة المحرّك ─────────────────────────────────────────────
    def rescan_engine(self):
        """إعادة البحث (بعد التثبيت) بلا إغلاق البرنامج."""
        saved = self._saved_path()
        self._engine = L.find_engine(binary=saved)
        self._refresh_engine_line()
        if self._engine is not None:
            self.status.setText("تمّ العثور على المحرّك — ابدأ الالتقاط.")

    def pick_engine(self):
        """اختيار tesseract.exe يدوياً — يُحفظ في الإعدادات."""
        start = os.path.dirname(self._saved_path()) if self._saved_path() else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "ملف tesseract التنفيذي", start,
            "tesseract (tesseract.exe tesseract)" if os.name == "nt"
            else "tesseract (tesseract);;كل الملفات (*)")
        if not path:
            return
        eng = L.TesseractEngine(binary=path)
        if not eng.available():
            QMessageBox.warning(self, "عدسة اللعبة", "هذا الملف لا يعمل كـ tesseract.")
            return
        self._engine = eng
        self._save_path(path)
        self._refresh_engine_line()
        self.status.setText(f"استُخدم المحرّك: {path}")

    def _saved_path(self) -> str:
        if self._cfg is None:
            return ""
        return str(self._cfg.get("ocr_engine_path", "") or "")

    def _save_path(self, path: str):
        if self._cfg is None:
            return
        try:
            self._cfg.set("ocr_engine_path", path)
            self._cfg.save()
        except Exception:
            _swallowed()

    def _set_busy(self, busy: bool, message: str = ""):
        self._busy = busy
        for b in (self.btn_capture, self.btn_open, self.btn_save):
            b.setEnabled(not busy and (b is not self.btn_save or self._report is not None))
        self.status.setText(message)

    # ── الالتقاط ──────────────────────────────────────────────────
    def capture_screen(self):
        """يُخفي النافذة، يلتقط الشاشة، ثم يعرضها ويحلّلها."""
        self.hide()
        _self_ref = weakref.ref(self)

        def _deferred_grab():
            dlg = _self_ref()
            if dlg is None or getattr(dlg, "_shutting_down", False):
                return
            try:
                dlg._grab_now()
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(450, _deferred_grab)

    def _grab_now(self):
        screen = QApplication.primaryScreen()
        image = screen.grabWindow(0).toImage() if screen is not None else QImage()
        self.show()
        self.raise_()
        if image.isNull():
            QMessageBox.information(
                self, "عدسة اللعبة",
                "تعذّر التقاط الشاشة على هذا النظام.\n"
                "استخدم «فتح صورة…» بلقطة شاشة من أداة القصّ.")
            return
        self.analyze(image, name="شاشة")

    def open_image(self, path: str = ""):
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "صورة شاشة اللعبة", "",
                "صور (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "عدسة اللعبة", "تعذّر فتح الصورة.")
            return
        self._image_name = os.path.basename(path)
        self.analyze(img, name=self._image_name)

    # ── التحليل ───────────────────────────────────────────────────
    def analyze(self, image: QImage, name: str = ""):
        self._image_name = name or "صورة"
        self.preview.set_image(image)
        self.preview.set_hits([])
        if self._engine is None:
            # ربما ثُبِّت المحرّك بعد فتح النافذة: نبحث مرّة أخرى قبل الاستسلام
            self.rescan_engine()
        if self._engine is None:
            self._set_busy(False)
            self.lbl_summary.setText("لا محرّك OCR مثبّت على هذا الجهاز.")
            self.status.setText(
                f"ثبّت Tesseract ثم اضغط «إعادة الفحص»:  {L.install_hint()}")
            return
        if not self.entries:
            self.lbl_summary.setText("لا ملف مفتوح — المقارنة تحتاج سلاسل مشروع.")
            return
        self._set_busy(True, "أقرأ الصورة…")
        self._thread = QThread(self)
        self._worker = LensWorker(image, self.entries, engine=self._engine)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._thread.start()

    def _stop_thread(self):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
            self._thread = None
            self._worker = None

    def _on_done(self, report):
        self._report = report
        self._stop_thread()
        self._fill(report)
        self._set_busy(False, f"تمّ في صورة {report.image_size[0]}×{report.image_size[1]}.")

    def _on_failed(self, message: str):
        self._stop_thread()
        self._set_busy(False, "")
        self.lbl_summary.setText("تعذّرت القراءة.")
        QMessageBox.warning(self, "عدسة اللعبة", message)

    def _fill(self, rep: L.LensReport):
        self.preview.set_hits(rep.hits, rep.prep_scale)
        self.btn_save.setEnabled(True)
        self.lbl_summary.setText(rep.summary())
        self.table.setRowCount(0)
        # الأهم أولاً: ما ليس في الملفات، ثم القريب، ثم الموجود
        order = {L.MISSING: 0, L.NEAR: 1, L.IN_FILE: 2, L.SKIPPED: 3}
        hits = sorted(rep.hits, key=lambda h: (order.get(h.status, 9), -h.line.conf))
        for h in hits:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(h.line.text))
            st = QTableWidgetItem(h.label)
            st.setForeground(QColor(L.STATUS_COLORS.get(h.status, "#aaa")))
            self.table.setItem(r, 1, st)
            self.table.setItem(r, 2, QTableWidgetItem(h.best_text or "—"))
            self.table.setItem(r, 3, QTableWidgetItem(
                f"{int(h.score * 100)}%" if h.score else "—"))
            for c in (0, 2, 3):
                it = self.table.item(r, c)
                if it is not None:
                    it.setData(Qt.UserRole, h.entry_idx)
            self.table.item(r, 0).setToolTip(
                f"ثقة القراءة: {int(h.line.conf)}%\n"
                f"الموضع: x={h.line.box[0]} y={h.line.box[1]}")
        self._update_goto()

    # ── أفعال ─────────────────────────────────────────────────────
    def _selected_entry(self):
        """فهرس السطر المحدَّد في ملفات المشروع، أو None."""
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        idx = item.data(Qt.UserRole)
        return None if idx is None else int(idx)

    def _update_goto(self, *args):
        self.btn_goto.setEnabled(self._selected_entry() is not None)

    def jump_selected(self):
        """زر «اذهب إلى السطر»: نفس سلوك النقر المزدوج مع رسالة واضحة."""
        if self.table.currentRow() < 0 and self.table.rowCount():
            self.table.selectRow(0)
        entry_idx = self._selected_entry()
        if entry_idx is None:
            QMessageBox.information(
                self, "عدسة اللعبة",
                "هذا النص لا نظير له في ملفاتك — لا يوجد سطر تنتقل إليه.\n"
                "إن كان داخل صورة فأضفه إلى خط اللعبة أو إلى أطلس مترجم.")
            return
        self.entryRequested.emit(entry_idx)

    def _on_double_click(self, index):
        if index is None:
            return
        self.jump_selected()

    def save_report(self):
        if self._report is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "حفظ تقرير العدسة", "lens_report.md", "Markdown (*.md);;كل الملفات (*)")
        if not path:
            return
        try:
            text = L.report_markdown(self._report, getattr(self, "_image_name", ""))
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            self.status.setText(f"حُفظ التقرير: {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.warning(self, "عدسة اللعبة", f"تعذّر الحفظ: {exc}")

    # ── تنظيف ────────────────────────────────────────────────────
    def closeEvent(self, event):
        self._stop_thread()
        super().closeEvent(event)


def open_game_lens(parent, entries, engine=None) -> GameLensDialog:
    """يفتح العدسة ويعيدها (مستخدمة من النافذتين)."""
    dlg = GameLensDialog(parent, entries=entries, engine=engine)
    if parent is not None:
        def _jump(idx: int):
            for name in ("_goto_entry_index", "goto_entry", "select_entry"):
                fn = getattr(parent, name, None)
                if callable(fn):
                    try:
                        fn(idx)
                        return
                    except Exception:
                        _swallowed()
            try:
                parent._select_entry_index(idx)      # احتياطي
            except Exception:
                _swallowed()
        dlg.entryRequested.connect(_jump)
    dlg.show()
    return dlg

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«حزم Argos» — تنزيل حزم ‎.argosmodel‎ وتثبيتها من ملف، في عملية فرعية.

لماذا نافذة منفصلة عن نماذج NLLB؟
  • الحزمة هنا **زوج لغوي واحد** (en→ar · ar→en) لا نموذج متعدد اللغات.
  • يمكن تثبيت أي حزمة من ملف امتلكها المستخدم، لا من الفهرس فقط.
  • الحجم أصغر (88 ميغا) والسرعة أعلى، فالقرار مختلف ويستحق شاشة مستقلة.

كل عمل طويل يجري في عملية فرعية (QProcess) بلا خيوط ولا إشارات من خيوط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import threading
from typing import List, Optional

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from local_nmt import argos as A
from local_nmt import client as C
from ui.model_manager_dialog import child_env, normalize_command


class ArgosManagerDialog(QDialog):
    """إدارة حزم Argos Translate."""

    def __init__(self, win=None, config=None):
        super().__init__(win if isinstance(win, QWidget) else None)
        self.win = win
        self.config = config
        self._proc: Optional[QProcess] = None
        self._stdout_buffer = bytearray()
        self._job = ""
        self._job_key = ""
        self._log: List[str] = []
        self.setWindowTitle("حزم Argos — ترجمة محلية صغيرة وسريعة")
        self.setMinimumSize(980, 560)
        self.setStyleSheet("""
            QDialog { background:#0f1622; color:#e6edf3; }
            QLabel { color:#dfe7f2; }
            QTableWidget { background:#0d1420; alternate-background-color:#111a29;
                color:#dfe7f2; gridline-color:#22304a; border:1px solid #22304a; }
            QHeaderView::section { background:#131c2b; color:#9fb3d1; border:none;
                border-bottom:1px solid #22304a; padding:4px 6px; }
            QPushButton { background:#1b2740; color:#e6edf3; border:1px solid #2c3c5c;
                border-radius:6px; padding:6px 12px; }
            QPushButton:hover { background:#22314f; }
            QPushButton:disabled { color:#7b869c; background:#161f30; }
            QPushButton#primary { background:#1d4ed8; border-color:#2563eb; font-weight:600; }
            QProgressBar { border:1px solid #22304a; border-radius:6px; text-align:center;
                background:#0d1420; color:#e6edf3; height:18px; }
            QProgressBar::chunk { background:#0d9488; }
        """)
        self._build()
        self.refresh()

    # ── البناء ──────────────────────────────────────────────────
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)

        t = QLabel("حزم Argos Translate")
        t.setStyleSheet("font-size:15pt; font-weight:600;")
        v.addWidget(t)

        sub = QLabel("حزمة صغيرة لكل اتجاه لغوي (~88 ميغا). أسرع وأخف من NLLB بكثير "
                     "(القياس: 63 سطر/ث و182 ميغا رام مقابل 12 سطر/ث و1.2 غيغا)، "
                     "لكن جودتها في مصطلحات الألعاب أضعف — فالقاموس والمصطلحات أهم هنا.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#a8b6cc;")
        v.addWidget(sub)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["الاتجاه", "الحجم", "الحالة", "ملاحظة"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        v.addWidget(self.table, 1)

        self.lbl_lic = QLabel("الترخيص: " + A.LICENSE_NOTE)
        self.lbl_lic.setWordWrap(True)
        self.lbl_lic.setStyleSheet("color:#94a3b8; font-size:9pt;")
        v.addWidget(self.lbl_lic)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setVisible(False)
        v.addWidget(self.bar)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#5eead4;")
        v.addWidget(self.lbl_status)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(90)
        self.log.setVisible(False)
        self.log.setStyleSheet("background:#0a111c; color:#c9d6e8; border:1px solid #22304a;"
                               " font-family:Consolas,'Courier New',monospace; font-size:9pt;")
        v.addWidget(self.log)

        bar = QHBoxLayout()
        self.btn_dl = QPushButton("نزّل الحزمة")
        self.btn_dl.setObjectName("primary")
        self.btn_dl.clicked.connect(self._download)
        bar.addWidget(self.btn_dl)
        self.btn_file = QPushButton("ثبّت من ملف .argosmodel…")
        self.btn_file.clicked.connect(self._install_file)
        bar.addWidget(self.btn_file)
        self.btn_use = QPushButton("استخدمها في الترجمة")
        self.btn_use.clicked.connect(self._use)
        bar.addWidget(self.btn_use)
        self.btn_test = QPushButton("اختبر الترجمة")
        self.btn_test.setToolTip("يترجم سطرين تجريبيين فعلياً ويُظهر الناتج أو سبب الفشل الحقيقي")
        self.btn_test.clicked.connect(self._test)
        bar.addWidget(self.btn_test)
        self.btn_cancel = QPushButton("إلغاء الجاري")
        self.btn_cancel.clicked.connect(self._cancel)
        bar.addWidget(self.btn_cancel)
        self.btn_del = QPushButton("احذف")
        self.btn_del.clicked.connect(self._delete)
        bar.addWidget(self.btn_del)
        bar.addStretch(1)
        self.btn_close = QPushButton("إغلاق")
        # Route the button through closeEvent so it has the same cancellation
        # semantics as the window-manager close button.
        self.btn_close.clicked.connect(self.close)
        bar.addWidget(self.btn_close)
        v.addLayout(bar)

    # ── الحالة ──────────────────────────────────────────────────
    def _rows(self):
        return A.catalog_entries()

    def selected_key(self) -> str:
        rows = self._rows()
        sel = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        r = sel[0].row() if sel else 0
        return rows[r][0].key if 0 <= r < len(rows) else "en_ar"

    def refresh(self):
        rows = self._rows()
        self.table.setRowCount(0)
        for entry, installed, state in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(entry.pair_label))
            self.table.setItem(r, 1, QTableWidgetItem(
                "{} ميغا".format(entry.size_mb) if entry.size else "—"))
            self.table.setItem(r, 2, QTableWidgetItem(state))
            note = "من الفهرس الرسمي" if entry.url else "ثبّتها المستخدم من ملف"
            self.table.setItem(r, 3, QTableWidgetItem(note))
        self.table.resizeRowsToContents()
        if self.table.rowCount() and not self.table.selectionModel().hasSelection():
            self.table.selectRow(0)
        ok, why = C.deps_ready(argos=True)
        self.lbl_lic.setText(("✔ متطلبات Argos جاهزة (ctranslate2 + sentencepiece).  "
                              if ok else "⚠️ {}  ".format(why)) + "الترخيص: " + A.LICENSE_NOTE)
        self._sync_buttons()

    def _busy(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.NotRunning

    def _sync_buttons(self):
        key = self.selected_key()
        rows = {e.key: (inst, state) for e, inst, state in self._rows()}
        installed = rows.get(key, (False, ""))[0]
        known = key in A.ARGOS_CATALOG
        self.btn_dl.setEnabled(not self._busy() and known and not installed)
        self.btn_file.setEnabled(not self._busy())
        self.btn_use.setEnabled(installed and not self._busy())
        self.btn_del.setEnabled(installed and not self._busy())
        self.btn_test.setEnabled(installed and not self._busy())
        self.btn_cancel.setEnabled(self._busy())

    # ── العمليات ────────────────────────────────────────────────
    def _start(self, args: List[str], job: str, key: str = "") -> None:
        if self._busy():
            return
        self._job, self._job_key, self._log = job, key, []
        self._stdout_buffer.clear()
        self._proc = QProcess(self)
        program, argv = normalize_command(args)
        self._proc.setProgram(program)
        self._proc.setArguments(argv)
        self._proc.setProcessEnvironment(child_env())
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_output)
        self._proc.finished.connect(self._on_finished)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.log.setVisible(True)
        self.log.clear()
        self.lbl_status.setText("يبدأ…")
        self._proc.start()
        self._sync_buttons()

    def _download(self):
        key = self.selected_key()
        self._start(["-m", "local_nmt.download_cli", "--argos", key], "download", key)

    def _install_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "اختر حزمة Argos", "", "حزم Argos (*.argosmodel);;كل الملفات (*)")
        if not path:
            return
        self._start(["-m", "local_nmt.download_cli", "--argos-file", path],
                    "install-file", "")

    def _use(self):
        key = self.selected_key()
        fr, _, to = key.partition("_")
        self.lbl_status.setText(
            "الحزمة جاهزة للاتجاه {} → {}. في شاشة الترجمة اختر المزوّد «Argos محلي — بلا إنترنت» "
            "واضبط اللغتين على هذا الاتجاه.".format(A._name(fr), A._name(to)))

    # ── اختبار حقيقي: هل تترجم الحزمة فعلاً على هذا الجهاز؟ ──────
    def _test(self):
        """يشغّل ترجمة حقيقية لسطرين في خيط خلفي بلا إشارات Qt.

        الغرض: إذا فشلت الترجمة في الشاشة الرئيسية، هذا الزر يعطي **السبب
        الحقيقي** بنصّه بدل خانات ❌ صامتة (نقص ctranslate2 · حزمة تالفة · …).
        """
        key = self.selected_key()
        ok, why = A.verify_installed(key)
        if not ok:
            self.lbl_status.setText("⚠️ " + why)
            return
        ok, why = C.deps_ready(argos=True)
        if not ok:
            self.lbl_status.setText("⚠️ " + why)
            return
        fr, _, to = key.partition("_")
        samples = (["لعبة جديدة", "الإعدادات"] if fr == "ar"
                   else ["New Game", "Settings"])
        self._test_result = None
        self.btn_test.setEnabled(False)
        self.lbl_status.setText("أجرّب الترجمة فعلياً… (أول تشغيل يحمّل النموذج، قد يأخذ ثواني)")

        def work():
            try:
                out = C.translate_argos(samples, src=fr, tgt=to)
                self._test_result = (True, out)
            except Exception as exc:                     # noqa: BLE001
                _swallowed()
                self._test_result = (False, str(exc))

        threading.Thread(target=work, daemon=True).start()
        if not hasattr(self, "_test_timer"):
            self._test_timer = QTimer(self)
            self._test_timer.setInterval(200)
            self._test_timer.timeout.connect(self._poll_test)
        self._test_timer.start()

    def _poll_test(self):
        """يقرأ نتيجة الخيط من خيط الواجهة (لا إشارات من خيوط العمل)."""
        res = getattr(self, "_test_result", "pending")
        if res is None:
            return
        self._test_timer.stop()
        self.btn_test.setEnabled(True)
        ok, payload = res
        if ok:
            lines = "  ·  ".join(str(x) for x in list(payload)[:2])
            self.lbl_status.setText("✔ الحزمة تترجم فعلياً: " + lines)
        else:
            self.lbl_status.setText("⚠️ فشل الاختبار — السبب: " + str(payload))

    def _cancel(self):
        if self._proc is not None:
            self._proc.kill()
            self.bar.setVisible(False)
            self.lbl_status.setText("أُوقف الطلب — التنزيل يُستكمل من حيث توقّف.")
            self._sync_buttons()

    def _delete(self):
        key = self.selected_key()
        if QMessageBox.question(
                self, "حذف الحزمة",
                "حذف حزمة {} ({:.0f} ميغا)؟".format(
                    key, A.installed_size(key) / 1e6)) != QMessageBox.Yes:
            return
        freed = A.remove(key)
        self.lbl_status.setText("حُذفت الحزمة — تحرّر {:.0f} ميغا.".format(freed / 1e6))
        self.refresh()

    # ── مخرجات العملية ──────────────────────────────────────────
    def _on_output(self):
        if self._proc is None:
            return
        # QProcess chunks are arbitrary; only complete byte lines may be parsed.
        self._stdout_buffer.extend(bytes(self._proc.readAllStandardOutput()))
        while True:
            try:
                end = self._stdout_buffer.index(10)  # b"\n"
            except ValueError:
                break
            raw = bytes(self._stdout_buffer[:end])
            del self._stdout_buffer[:end + 1]
            self._handle_line(raw.decode("utf-8", "replace").rstrip("\r"))

    def _handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        self._log.append(line)
        if self.log.isVisibleTo(self):
            self.log.appendPlainText(line)
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        if line.startswith("PROGRESS "):
            parts = line.split()
            try:
                self.bar.setValue(max(0, min(100, int(float(parts[1])))))
            except (IndexError, ValueError):
                pass
            name = parts[4] if len(parts) > 4 else ""
            self.lbl_status.setText("{} — {}".format(
                {"download": "يُنزّل", "install": "يثبّت"}.get(name, "يعمل"), parts[1] + "٪"))
        elif line.startswith("OK "):
            self.lbl_status.setText(line[3:])
        elif line.startswith("ERROR "):
            self.lbl_status.setText("⚠️ " + line[6:])
        elif line.startswith("INFO "):
            self.lbl_status.setText(line[5:])
        else:
            self.lbl_status.setText(line)

    def _on_finished(self, code: int, _status=None):
        pending = bytes(self._stdout_buffer)
        self._stdout_buffer.clear()
        if pending.strip():
            self._handle_line(pending.decode("utf-8", "replace").rstrip("\r"))
        self.bar.setVisible(False)
        self._proc = None
        if code == 0 and self._job in ("download", "install-file"):
            self.lbl_status.setText("✔ الحزمة مثبّتة — اختر المزوّد «Argos محلي» في شاشة الترجمة.")
        elif code != 0:
            self.lbl_status.setText("لم يكتمل الطلب — راجع السجل أعلاه.")
        self.refresh()

    def closeEvent(self, ev):                 # noqa: N802
        if self._busy():
            self._proc.kill()
            self._proc.waitForFinished(1500)
        super().closeEvent(ev)

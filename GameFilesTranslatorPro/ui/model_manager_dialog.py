#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«مدير النماذج» — تحميل نماذج الترجمة المحلية من داخل البرنامج.

كل شيء طويل يجري في **عملية فرعية** (تحميل · تحقّق · تثبيت اعتماديات):
  • الواجهة لا تتجمّد ولا تحتاج خيوطاً، وبالتالي لا إشارات Qt من خيوط (درس بناء 50).
  • «إلغاء» = إنهاء العملية فوراً، والملف `.part` يبقى ليُستكمل في المرة القادمة.
  • الجداول والأزرار تتبع الحالة الفعلية على القرص، لا وعوداً.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
import sys
from typing import List, Optional

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from local_nmt import download as D
from local_nmt import specs as S
from local_nmt import client as C
from local_nmt import piphelp as PH


def child_env():
    """بيئة العملية الفرعية: UTF-8 إجباريّاً.

    على ويندوز يكون ترميز الأنابيب cp1252/cp437 افتراضياً، فتتعطّل طباعة أي نص
    عربي من العملية الفرعية:
        UnicodeEncodeError: 'charmap' codec can't encode characters
    PYTHONUTF8=1 و PYTHONIOENCODING=utf-8 يحلّان المشكلة، وإعادة تهيئة الترميز
    داخل العملية نفسها (download_cli/worker) طبقة ثانية للحماية.
    """
    from PySide6.QtCore import QProcessEnvironment
    env = QProcessEnvironment.systemEnvironment()
    env.insert("PYTHONUTF8", "1")
    env.insert("PYTHONIOENCODING", "utf-8")
    env.insert("PYTHONLEGACYWINDOWSSTDIO", "0")
    return env


def normalize_command(cmd: List[str]) -> tuple:
    """يفصل «البرنامج» عن «الوسائط» — يمنع أشهر خطأ: تشغيل بايثون مرتين.

    بعض الدوال تُرجع أمراً كاملاً يبدأ بـ sys.executable، وبعضها وسائط فقط
    (["-m", "..."]). القاعدة هنا واحدة:
      • إن كان العنصر الأول هو sys.executable (أو مسار مفسّر بايثون) ⇒ هو البرنامج.
      • وإلا فالبرنامج هو sys.executable والعنصر الأول وسيطة.
    بلا هذه القاعدة يصير الأمر: `python.exe python.exe -m pip …` فيقرأ بايثون
    ملف `python.exe` كأنه سكربت ويفشل بـ
    `SyntaxError: Non-UTF-8 code starting with '\x90'`.
    """
    items = [str(x) for x in (cmd or [])]
    if not items:
        raise ValueError("أمر فارغ")
    exe = sys.executable
    first = items[0]
    base = os.path.basename(first.replace("\\", "/")).lower()     # يعمل مع مسارات ويندوز أيضاً
    looks_like_python = (
        first == exe or base in ("py", "py.exe")
        or (base.startswith(("python", "pythonw")) and (base.endswith(".exe") or "." not in base)))
    program, args = (first, items[1:]) if looks_like_python else (exe, items)
    _pb = os.path.basename(program.replace("\\", "/")).lower()
    while args and os.path.basename(args[0].replace("\\", "/")).lower() == _pb:
        args = args[1:]                     # حماية إضافية من تكرار المفسّر

    # في PyInstaller يكون sys.executable هو GameTranslatorPro.exe لا python.exe.
    # تمرير -m إليه كان يفتح واجهة ثانية؛ أعد توجيه التنزيل إلى عامل main.py
    # الرأسي، وارفض بقية وحدات Python بدلاً من تشغيل التطبيق بلا قصد.
    program_is_self = os.path.normcase(program) == os.path.normcase(exe)
    if getattr(sys, "frozen", False) and program_is_self and args[:1] == ["-m"]:
        if len(args) >= 2 and args[1] == "local_nmt.download_cli":
            return program, [C.DOWNLOAD_WORKER_FLAG] + args[2:]
        if len(args) >= 2 and args[1] == "pip":
            raise ValueError(C.pip_reason())
        raise ValueError("لا يمكن تشغيل وحدة Python بهذه الطريقة داخل النسخة المجمّعة.")
    return program, args


def _mb(n: int) -> str:
    return "{:,.0f} ميغا".format(n / 1_000_000)


class ModelManagerDialog(QDialog):
    """نافذة إدارة نماذج الترجمة المحلية."""

    def __init__(self, win=None, config=None):
        super().__init__(win if isinstance(win, QWidget) else None)
        self.win = win
        self.config = config if config is not None else getattr(win, "config", None)
        self._proc: Optional[QProcess] = None
        self._stdout_buffer = bytearray()
        self._job = ""                     # "download" | "verify" | "remove" | "pip"
        self._job_model = ""
        self._log: List[str] = []
        self._pip_output: List[str] = []
        self._last_command = ""
        self.setWindowTitle("مدير النماذج — ترجمة محلية بلا إنترنت")
        self.setMinimumSize(980, 620)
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
            QProgressBar::chunk { background:#1d4ed8; }
        """)
        self._build()
        self.refresh()

    # ── البناء ──────────────────────────────────────────────────
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)

        t = QLabel("نماذج الترجمة المحلية")
        t.setStyleSheet("font-size:15pt; font-weight:600;")
        v.addWidget(t)

        sub = QLabel("تحميل مرة واحدة، ثم ترجمة كاملة بلا إنترنت ولا حصص ولا مفاتيح. "
                     "النماذج تُشغَّل في عملية منفصلة: لو نفدت الذاكرة لا يسقط البرنامج.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#a8b6cc;")
        v.addWidget(sub)

        self.table = QTableWidget(2, 6)
        self.table.setHorizontalHeaderLabels(
            ["النموذج", "الحجم", "الرام", "السرعة", "الحالة", "الترخيص"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4, 5):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        v.addWidget(self.table, 1)

        self.lbl_deps = QLabel("")
        self.lbl_deps.setWordWrap(True)
        v.addWidget(self.lbl_deps)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        v.addWidget(self.bar)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#93c5fd;")
        v.addWidget(self.lbl_status)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(96)
        self.log.setVisible(False)
        self.log.setStyleSheet("background:#0a111c; color:#c9d6e8; border:1px solid #22304a;"
                               " font-family:Consolas,'Courier New',monospace; font-size:9pt;")
        self.log.setPlaceholderText("سجل التثبيت…\u200f")
        v.addWidget(self.log)

        self.lbl_fix = QLabel("")
        self.lbl_fix.setWordWrap(True)
        self.lbl_fix.setVisible(False)
        self.lbl_fix.setStyleSheet("color:#fbbf24;")
        v.addWidget(self.lbl_fix)

        bar = QHBoxLayout()
        self.btn_pip = QPushButton("ثبّت الاعتماديات")
        self.btn_pip.clicked.connect(self._install_deps)
        bar.addWidget(self.btn_pip)
        self.btn_dl = QPushButton("نزّل النموذج")
        self.btn_dl.setObjectName("primary")
        self.btn_dl.clicked.connect(self._download)
        bar.addWidget(self.btn_dl)
        self.btn_verify = QPushButton("تحقّق من السلامة")
        self.btn_verify.clicked.connect(self._verify)
        bar.addWidget(self.btn_verify)
        self.btn_use = QPushButton("استخدمه في الترجمة")
        self.btn_use.clicked.connect(self._use)
        bar.addWidget(self.btn_use)
        self.btn_argos = QPushButton("حزم \u2066Argos\u2069…\u200f")
        self.btn_argos.setToolTip("حزم صغيرة لكل اتجاه لغوي (~88 ميغا) — أسرع وأخف من NLLB")
        self.btn_argos.clicked.connect(self._show_argos)
        bar.addWidget(self.btn_argos)
        self.btn_pip_user = QPushButton("أعد المحاولة بـ \u2066--user\u2069\u200f")
        self.btn_pip_user.setVisible(False)
        self.btn_pip_user.clicked.connect(lambda: self._install_deps(user=True))
        bar.addWidget(self.btn_pip_user)
        self.btn_copy_cmd = QPushButton("انسخ أمر التثبيت")
        self.btn_copy_cmd.setVisible(False)
        self.btn_copy_cmd.clicked.connect(self._copy_command)
        bar.addWidget(self.btn_copy_cmd)
        self.btn_cancel = QPushButton("إلغاء الجاري")
        self.btn_cancel.clicked.connect(self._cancel)
        bar.addWidget(self.btn_cancel)
        self.btn_delete = QPushButton("احذف")
        self.btn_delete.clicked.connect(self._delete)
        bar.addWidget(self.btn_delete)
        bar.addStretch(1)
        self.btn_close = QPushButton("إغلاق")
        # accept() hides the dialog without running closeEvent(), which would
        # leave a running download alive when the explicit Close button is used.
        self.btn_close.clicked.connect(self.close)
        bar.addWidget(self.btn_close)
        v.addLayout(bar)

    # ── الحالة ──────────────────────────────────────────────────
    def selected_model(self) -> str:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        ids = list(S.MODEL_SPECS)
        if not rows:
            return S.DEFAULT_MODEL_ID
        r = rows[0].row()
        return ids[r] if 0 <= r < len(ids) else S.DEFAULT_MODEL_ID

    def active_model(self) -> str:
        if self.config is not None:
            try:
                v = self.config.get("nllb_model", "")
                if v in S.MODEL_SPECS:
                    return v
            except Exception:                     # noqa: BLE001
                _swallowed()
        return S.DEFAULT_MODEL_ID

    def refresh(self):
        st = C.deps_status()
        # الحزم اللغوية (Argos) تحتاج sentencepiece لا tokenizers؛ كان الفحص
        # يتجاهلها فيقول «الاعتماديات مثبّتة» بينما Argos لا يعمل، أو ينقص
        # تنزيلها عند الضغط على «ثبّت الاعتماديات».
        missing = [p for p in C.LOCAL_DEPS if not st.get(p)]
        if missing:
            self.lbl_deps.setText("⚠️ ينقص تثبيت: {} — لن يعمل أي نموذج قبل تثبيتها.  ({})".format(
                " · ".join(missing), PH.python_tag()))
            self.lbl_deps.setStyleSheet("color:#fbbf24;")
        else:
            self.lbl_deps.setText("✔ الاعتماديات مثبّتة: ctranslate2 {} · tokenizers {} · sentencepiece {}   ({})".format(
                st.get("ctranslate2", "?"), st.get("tokenizers", "?"),
                st.get("sentencepiece", "?"), PH.python_tag()))
            self.lbl_deps.setStyleSheet("color:#34d399;")
        reason = C.pip_reason()
        self.btn_pip.setEnabled(bool(missing) and not reason)
        self.btn_pip.setToolTip(reason)

        active = self.active_model()
        self.table.setRowCount(0)
        for mid, spec in S.MODEL_SPECS.items():
            r = self.table.rowCount()
            self.table.insertRow(r)
            installed_now = S.is_installed(mid)
            name = spec.label + ("  ★ المستخدم الآن" if (mid == active and installed_now) else "")
            self.table.setItem(r, 0, QTableWidgetItem(name))
            self.table.setItem(r, 1, QTableWidgetItem(str(spec.size_mb) + " ميغا"))
            self.table.setItem(r, 2, QTableWidgetItem("{:.1f} غيغا".format(spec.ram_mb / 1024)))
            self.table.setItem(r, 3, QTableWidgetItem("{:.0f} سطر/ث".format(spec.lines_per_sec)))
            if installed_now:
                state = "✔ محمّل ({})".format(_mb(D.installed_size(mid)))
            elif S.missing_files(mid):
                got = sum(1 for f in spec.files
                          if os.path.exists(os.path.join(S.model_dir(mid), f.name)))
                state = "غير محمّل" if got == 0 else "ناقص ({}/{})".format(got, len(spec.files))
            else:
                state = "غير محمّل"
            self.table.setItem(r, 4, QTableWidgetItem(state))
            self.table.setItem(r, 5, QTableWidgetItem(spec.license))
        self.table.resizeRowsToContents()
        if not self.table.selectionModel().hasSelection() and self.table.rowCount():
            self.table.selectRow(0)
        self._sync_buttons()

    def _sync_buttons(self):
        mid = self.selected_model()
        busy = self._proc is not None and self._proc.state() != QProcess.NotRunning
        installed = S.is_installed(mid)
        self.btn_dl.setEnabled(not busy and not installed)
        self.btn_verify.setEnabled(not busy and bool(os.path.isdir(S.model_dir(mid))))
        self.btn_delete.setEnabled(not busy and bool(os.path.isdir(S.model_dir(mid))))
        self.btn_cancel.setEnabled(busy)
        self.btn_use.setEnabled(installed and mid != self.active_model())
        self.btn_pip.setEnabled(not busy and not C.frozen() and any(not C.deps_status().get(p)
                                                                    for p in C.LOCAL_DEPS))

    # ── الوظائف الطويلة (عملية فرعية) ────────────────────────────
    def _start(self, args: List[str], job: str, model: str = "") -> None:
        if self._proc is not None and self._proc.state() != QProcess.NotRunning:
            return
        self._job, self._job_model, self._log = job, model, []
        self._stdout_buffer.clear()
        self._last_command = ""
        try:
            program, argv = normalize_command(args)
        except ValueError as exc:
            self._proc = None
            self.bar.setVisible(False)
            self.lbl_status.setText(str(exc))
            self._sync_buttons()
            return
        if job == "pip":
            self._last_command = " ".join([program] + argv)
        self._proc = QProcess(self)
        self._proc.setProcessEnvironment(child_env())
        self._proc.setProgram(program)
        self._proc.setArguments(argv)
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_output)
        self._proc.finished.connect(self._on_finished)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.lbl_status.setText("يبدأ…")
        self._proc.start()
        self._sync_buttons()

    def _cwd(self) -> str:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _download(self):
        mid = self.selected_model()
        spec = S.get_spec(mid)
        free = D.free_space(S.models_root())
        if free >= 0 and free < spec.size * 1.1 + (64 << 20):
            QMessageBox.warning(self, "مدير النماذج",
                                "المساحة لا تكفي: تحتاج ~{} والمتاح {}.".format(
                                    _mb(spec.size), _mb(free)))
            return
        self._start(["-m", "local_nmt.download_cli", "--model", mid], "download", mid)

    def _verify(self):
        mid = self.selected_model()
        self._start(["-m", "local_nmt.download_cli", "--verify", "--model", mid], "verify", mid)

    def _delete(self):
        mid = self.selected_model()
        spec = S.get_spec(mid)
        if QMessageBox.question(
                self, "حذف النموذج",
                "حذف {} ({}) من القرص؟ يمكنك تنزيله مرة أخرى لاحقاً.".format(
                    spec.label, _mb(D.installed_size(mid)))) != QMessageBox.Yes:
            return
        freed = D.remove_model(mid)
        self.lbl_status.setText("حُذف النموذج — تحرّر {}.".format(_mb(freed)))
        self.bar.setVisible(False)
        self.refresh()

    def _show_argos(self):
        """يفتح نافذة حزم Argos (زوج لغوي لكل حزمة)."""
        try:
            from ui.argos_manager_dialog import ArgosManagerDialog
        except Exception as exc:                    # noqa: BLE001
            _swallowed()
            self.lbl_status.setText("تعذّر فتح حزم Argos: {}".format(exc))
            return
        dlg = ArgosManagerDialog(self.win or self, self.config)
        self._argos_dialog = dlg
        dlg.show()
        return dlg

    def _install_deps(self, user: bool = False):
        reason = C.pip_reason()
        if reason:
            self.lbl_status.setText(reason)
            self.lbl_fix.setText(reason)
            self.lbl_fix.setVisible(True)
            self.btn_pip_user.setVisible(False)
            return
        self.log.setVisible(True)
        self.log.clear()
        self.lbl_fix.setVisible(False)
        self.btn_pip_user.setVisible(False)
        self.btn_copy_cmd.setVisible(False)
        self._pip_output = []
        if PH.is_32bit():
            self.lbl_fix.setText("⚠️ بايثون عندك 32-بت — لا توجد حزمة ctranslate2 لويندوز "
                                 "32-بت إطلاقاً. ثبّت بايثون 64-بت من python.org.")
            self.lbl_fix.setVisible(True)
        self._start(C.pip_install_command(user=user), "pip")

    def _copy_command(self):
        try:
            QApplication.clipboard().setText(self._last_command or PH.manual_command())
            self.lbl_status.setText("نُسخ الأمر — الصقه في الطرفية (cmd) وشغّله.")
        except Exception:                             # noqa: BLE001
            _swallowed()

    def _cancel(self):
        if self._proc is None:
            return
        self._proc.kill()
        self.lbl_status.setText("أُوقف الطلب — الملفات المنزّلة محفوظة ويُستكمل التحميل لاحقاً.")
        self.bar.setVisible(False)

    def _use(self):
        mid = self.selected_model()
        if self.config is not None:
            try:
                self.config.set("nllb_model", mid)
                self.config.save()
            except Exception:                     # noqa: BLE001
                _swallowed()
        try:
            from translation_engine.translator import TranslationEngine
            TranslationEngine.set_nllb_model(mid)
        except Exception:                         # noqa: BLE001
            _swallowed()
        self.lbl_status.setText("سيُستخدم {} في الترجمة. اختر المزوّد «NLLB محلي — بلا إنترنت».".format(
            S.get_spec(mid).label))
        self.refresh()

    # ── قراءة مخرجات العملية ────────────────────────────────────
    def _on_output(self):
        if self._proc is None:
            return
        # readyReadStandardOutput has no line-boundary guarantee. Buffer bytes
        # so split protocol lines and split UTF-8 characters stay intact.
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
                pct = float(parts[1])
            except (IndexError, ValueError):
                return
            self.bar.setValue(max(0, min(100, int(pct))))
            name = parts[4] if len(parts) > 4 else ""
            if name.startswith("verify:"):
                self.lbl_status.setText("يتحقّق من البصمة: {}".format(name.split(":", 1)[1]))
            elif name and name != "-":
                self.lbl_status.setText("يُنزّل {} — {:.0f}٪".format(name, pct))
        elif line.startswith("OK "):
            self.lbl_status.setText(line[3:])
        elif line.startswith("ERROR "):
            self.lbl_status.setText("⚠️ " + line[6:])
        elif line.startswith("INFO "):
            self.lbl_status.setText(line[5:])
        else:
            self.lbl_status.setText(line)      # مخرجات pip وغيرها

    def _on_finished(self, code: int, _status=None):
        job = self._job
        pending = bytes(self._stdout_buffer)
        self._stdout_buffer.clear()
        if pending.strip():
            self._handle_line(pending.decode("utf-8", "replace").rstrip("\r"))
        self.bar.setVisible(False)
        self._proc = None
        if job == "download" and code == 0:
            self.lbl_status.setText("اكتمل التحميل — اضغط «استخدمه في الترجمة».")
        elif job in ("download", "verify") and code != 0:
            self.lbl_status.setText("لم يكتمل الطلب. راجع الرسالة أعلاه.")
        elif job == "pip":
            out = "\n".join(self._log)
            if code == 0 and not any(not C.deps_status().get(p)
                                     for p in C.LOCAL_DEPS):
                self.lbl_status.setText("✔ ثُبّتت الاعتماديات — نزّل النموذج الآن.")
                self.lbl_fix.setVisible(False)
                self.btn_pip_user.setVisible(False)
                self.btn_copy_cmd.setVisible(False)
            else:
                diag = PH.classify(out)
                self.lbl_status.setText("⚠️ فشل تثبيت الاعتماديات: {}".format(diag.title))
                # السجل أعلاه يعرض نص pip الحقيقي — هنا الحل فقط، بلا تكرار
                self.lbl_fix.setText(diag.hint)
                self.lbl_fix.setVisible(True)
                self.log.setVisible(True)
                self.btn_copy_cmd.setVisible(True)
                self.btn_pip_user.setVisible(diag.is_permission or diag.kind == "pep668")
        self.refresh()

    # ── إغلاق آمن ───────────────────────────────────────────────
    def closeEvent(self, ev):                 # noqa: N802
        if self._proc is not None and self._proc.state() != QProcess.NotRunning:
            self._proc.kill()
            self._proc.waitForFinished(1500)
        super().closeEvent(ev)


def open_model_manager(win, config=None) -> ModelManagerDialog:
    dlg = ModelManagerDialog(win, config)
    dlg.show()
    return dlg

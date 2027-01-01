#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نوافذ الحوار — PySide6
Find & Replace / QA Check / Protection Manager / Glossary Manager / Settings
"""


import re

from ui.dialog_kit import DIALOG_STYLE, btn as _btn   # noqa: F401  (الاسم القديم محفوظ)

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QTreeWidget,
    QTreeWidgetItem, QCheckBox, QRadioButton, QGroupBox,
)
from PySide6.QtGui import QFont


# ─── ثيم مشترك ────────────────────────────────────────────────────
# الثيم انتقل إلى `ui/dialog_kit.DIALOG_STYLE`

# ══════════════════════════════════════════════════════════════════
#  Find & Replace
# ══════════════════════════════════════════════════════════════════
class FindReplaceDialog(QDialog):
    def __init__(self, parent, entries, to_display_fn, refresh_fn, refresh_counter_fn):
        super().__init__(parent)
        self.setWindowTitle("🔍 بحث واستبدال")
        self.resize(620, 460)
        self.setStyleSheet(DIALOG_STYLE)
        self.entries          = entries
        self._to_display      = to_display_fn
        self._refresh_table   = refresh_fn
        self._refresh_counter = refresh_counter_fn
        self._preview_data    = []
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        lay.addWidget(QLabel("🔍 بحث واستبدال في الترجمات",
                             font=QFont("Segoe UI", 13, QFont.Bold)))

        # ── حقول البحث ──────────────────────────────────────────
        grp = QGroupBox("البحث")
        gl  = QVBoxLayout(grp)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("ابحث عن:", fixedWidth=90))
        self.txt_find = QLineEdit()
        self.txt_find.setPlaceholderText("النص المراد البحث عنه...")
        r1.addWidget(self.txt_find)
        gl.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("استبدل بـ:", fixedWidth=90))
        self.txt_replace = QLineEdit()
        self.txt_replace.setPlaceholderText("النص البديل (اتركه فارغاً للحذف)...")
        r2.addWidget(self.txt_replace)
        gl.addLayout(r2)

        opts = QHBoxLayout()
        self.chk_case = QCheckBox("مطابقة حالة الأحرف")
        opts.addWidget(self.chk_case)
        opts.addSpacing(20)
        self.rb_trans = QRadioButton("في الترجمات فقط")
        self.rb_both  = QRadioButton("الأصل والترجمة")
        self.rb_trans.setChecked(True)
        opts.addWidget(self.rb_trans)
        opts.addWidget(self.rb_both)
        opts.addStretch()
        gl.addLayout(opts)
        lay.addWidget(grp)

        # ── نتائج المعاينة ───────────────────────────────────────
        self.lbl_result = QLabel("أدخل نصاً للبحث ثم اضغط 🔍")
        self.lbl_result.setObjectName("lbl_result")
        lay.addWidget(self.lbl_result)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["#", "Key", "قبل", "بعد"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 40)
        self.tree.setColumnWidth(1, 150)
        self.tree.setColumnWidth(2, 190)
        self.tree.setColumnWidth(3, 190)
        lay.addWidget(self.tree)

        # ── أزرار ────────────────────────────────────────────────
        btns = QHBoxLayout()
        btn_find    = _btn("🔍 بحث", "primary", 110)
        btn_replace = _btn("✅ استبدال الكل", "success", 140)
        btn_close   = QPushButton("إغلاق")
        btn_find.clicked.connect(self._do_find)
        btn_replace.clicked.connect(self._do_replace)
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_find)
        btns.addWidget(btn_replace)
        btns.addStretch()
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        self.txt_find.returnPressed.connect(self._do_find)

    def _do_find(self):
        find = self.txt_find.text()
        if not find:
            self.lbl_result.setText("أدخل نصاً للبحث.")
            return
        replace = self.txt_replace.text()
        scope   = "both" if self.rb_both.isChecked() else "translated"
        case    = self.chk_case.isChecked()

        self.tree.clear()
        self._preview_data = []

        for i, e in enumerate(self.entries):
            fields = ["translated"] if scope == "translated" else ["translated", "value"]
            for field in fields:
                text = e.get(field, "")
                if not text:
                    continue
                hay    = text if case else text.lower()
                needle = find if case else find.lower()
                if needle not in hay:
                    continue
                after = (text.replace(find, replace) if case
                         else re.sub(re.escape(find), lambda _m, _r=replace: _r, text, flags=re.IGNORECASE))
                self._preview_data.append((i, field, text, after))
                item = QTreeWidgetItem([
                    str(len(self._preview_data)),
                    e.get("key", "")[:30],
                    self._to_display(text)[:55],
                    self._to_display(after)[:55]
                ])
                self.tree.addTopLevelItem(item)

        if self._preview_data:
            self.lbl_result.setText(
                f"✅ وُجد في {len(self._preview_data)} سطر — اضغط 'استبدال الكل' للتطبيق")
        else:
            self.lbl_result.setText("❌ لم يُعثر على النص.")

    def _do_replace(self):
        if not self._preview_data:
            self.lbl_result.setText("ابحث أولاً.")
            return
        for idx, field, _, after in self._preview_data:
            self.entries[idx][field] = after
            if field == "translated":
                self.entries[idx]["status"] = "edited"
        self._refresh_table()
        self._refresh_counter()
        count = len(self._preview_data)
        self._preview_data = []
        self.tree.clear()
        self.lbl_result.setText(f"✅ تم استبدال {count} سطر.")


# ══════════════════════════════════════════════════════════════════
#  «ما لا يُترجم» (مدير الحماية سابقاً) — نُقل إلى ui/protection_dialog.py
# ══════════════════════════════════════════════════════════════════
from ui.protection_dialog import ProtectionManagerDialog  # noqa: E402,F401  (توافق للاستيراد القديم)


# ══════════════════════════════════════════════════════════════════
#  Settings — نُقلت إلى ui/settings_dialog.py (نافذة عربية بأقسام)
# ══════════════════════════════════════════════════════════════════
from ui.settings_dialog import SettingsDialog  # noqa: E402,F401  (توافق للاستيراد القديم)


# ══════════════════════════════════════════════════════════════════
#  Import Translation
# ══════════════════════════════════════════════════════════════════
# (لا نافذة — منطق مباشر في main_window)


# ══════════════════════════════════════════════════════════════════
#  Pattern Manager
# ══════════════════════════════════════════════════════════════════
# «إدارة الأنماط» القديمة استُبدلت بنافذة «الأنماط» البسيطة — الاسم محفوظ للتوافق.
from ui.pattern_manager import PatternManagerDialog  # noqa: E402,F401


# ══════════════════════════════════════════════════════════════════
#  AI Chat Translator
# ══════════════════════════════════════════════════════════════════

# `AIChatDialog` نُقلت إلى وحدة مستقلة (طول الملف) — تُعاد تصديرها هنا كي تبقى
# كل الواردات القديمة تعمل: from ui.dialogs import AIChatDialog
from ui.ai_chat_dialog import AIChatDialog  # noqa: E402,F401

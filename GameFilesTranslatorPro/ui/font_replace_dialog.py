#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة «خطوط الحزمة» لحزم Unity: تعرض كائنات Font في الحزمة.

• استخراج: تُحفظ الخطوط الأصلية ملفات TTF/OTF/TTC في مجلد تختاره (لمعرفة الخط، أو لتعديله
  وإضافة الحروف العربية إليه ثم إعادته بالاستبدال).
• استبدال: خط (TTF/OTF/TTC) بديل لكل واحد (مثلاً خط عربي) أو لكلها معاً. الاختيار يُخزَّن في
  المعالج (handler.set_font_replacement) ويُطبَّق عند الحفظ مع الترجمات — لا يُكتب شيء هنا.
"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ui import pro_theme, pro_icons

_FILTER = "خطوط (*.ttf *.otf *.ttc);;كل الملفات (*.*)"


def _fmt_size(n: int) -> str:
    if n >= 1 << 20:
        return f"{n / (1 << 20):.1f} MB"
    return f"{n / 1024:.0f} KB" if n else "—"


class FontReplaceDialog(QDialog):
    def __init__(self, handler, parent=None, start_dir: str = ""):
        super().__init__(parent)
        self._h = handler
        self._dir = start_dir
        self._mode = getattr(parent, "_ui_mode", "dark") if parent else "dark"
        t = pro_theme.tok(self._mode)
        self.setWindowTitle("خطوط الحزمة — استخراج واستبدال")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(780, 460)
        self.setStyleSheet(pro_theme.build_pro_qss(self._mode) + f"""
            QDialog {{
                background: {t["bg0"]};
                color: {t["text"]};
            }}
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        note = QLabel(
            "استخرج خطوط اللعبة الأصلية إلى مجلد، أو اختر خطاً بديلاً (\u2066TTF / OTF\u2069) لكل خط — مثلاً "
            "خطاً عربياً. الاستبدال يُطبَّق عند «حفظ» الملف مع الترجمات.\n"
            "ملاحظة: يعمل الاستبدال مع خطوط \u2066Unity\u2069 الديناميكية (\u2066Font\u2069) وخطوط \u2066Unreal\u2069 المضمّنة؛ "
            "أما خطوط \u2066TextMeshPro (TMP_FontAsset)\u2069 والخطوط المخبوزة كصور فلا يدعمها الاستبدال المباشر.\u200f")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{t['text2']}; font-size:9pt;")
        lay.addWidget(note)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["الخط", "النوع", "الحجم", "البديل"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(lambda _it: self._choose(selected_only=True))
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        b_sel = QPushButton("خط للمحدد…\u200f")
        b_sel.setIcon(pro_icons.icon("type", t["accent"], 15))
        b_sel.setMinimumWidth(130)
        b_sel.clicked.connect(lambda: self._choose(selected_only=True))
        b_all = QPushButton("نفس الخط للكل…\u200f")
        b_all.setIcon(pro_icons.icon("type", t["teal"], 15))
        b_all.setMinimumWidth(145)
        b_all.clicked.connect(lambda: self._choose(selected_only=False))
        b_clr = QPushButton("إلغاء الاستبدال للمحدد")
        b_clr.setMinimumWidth(145)
        b_clr.clicked.connect(self._clear_selected)
        for b in (b_sel, b_all, b_clr):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_extract_sel = QPushButton("استخراج المحدد…\u200f")
        self.btn_extract_sel.setIcon(pro_icons.icon("upload", t["info"], 15))
        self.btn_extract_sel.setMinimumWidth(145)
        self.btn_extract_sel.setToolTip("يحفظ الخطوط الأصلية المحددة ملفات TTF/OTF في مجلد تختاره")
        self.btn_extract_sel.clicked.connect(lambda: self._extract(selected_only=True))
        self.btn_extract_all = QPushButton("استخراج الكل…\u200f")
        self.btn_extract_all.setIcon(pro_icons.icon("upload", t["success"], 15))
        self.btn_extract_all.setMinimumWidth(135)
        self.btn_extract_all.setToolTip("يحفظ كل خطوط الحزمة الأصلية ملفات TTF/OTF في مجلد تختاره")
        self.btn_extract_all.clicked.connect(lambda: self._extract(selected_only=False))
        row2.addWidget(self.btn_extract_sel)
        row2.addWidget(self.btn_extract_all)
        row2.addStretch(1)
        lay.addLayout(row2)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("إغلاق")
        bb.button(QDialogButtonBox.Close).setMinimumWidth(80)
        bb.rejected.connect(self.accept)
        lay.addWidget(bb)
        self._fill()

    # ── المحتوى ──────────────────────────────────────────────
    def _fill(self):
        fonts = self._h.fonts
        self.table.setRowCount(len(fonts))
        for r, f in enumerate(fonts):
            rep = self._h.font_replacement_for(f["id"])
            vals = [f["name"] + ("  ⚠ مخبوز" if f.get("baked") else ""),
                    f["kind"], _fmt_size(f["size"]),
                    ("✓ " + os.path.basename(rep)) if rep else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if rep and c == 3:
                    it.setToolTip(rep)
                self.table.setItem(r, c, it)
        if fonts and not self.table.selectedItems():
            self.table.selectRow(0)

    def _selected_ids(self):
        return sorted({i.row() for i in self.table.selectedItems()})

    def _choose(self, selected_only: bool):
        ids = self._selected_ids() if selected_only else list(range(len(self._h.fonts)))
        if not ids:
            QMessageBox.information(self, "استبدال الخطوط", "حدّد خطاً من القائمة أولاً.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "اختر الخط البديل", self._dir, _FILTER)
        if not path:
            return
        self._dir = os.path.dirname(path)
        try:
            for i in ids:
                self._h.set_font_replacement(i, path)
        except ValueError as exc:
            QMessageBox.warning(self, "خط غير صالح", str(exc))
            return
        self._fill()

    # ── الاستخراج ────────────────────────────────────────────
    def _default_extract_dir(self) -> str:
        src = getattr(self._h, "file_path", "") or ""
        stem = os.path.splitext(os.path.basename(src))[0] or "bundle"
        return os.path.join(os.path.dirname(src) or self._dir or "", stem + "_fonts")

    def _ask_folder(self) -> str:
        """للاختبارات: يُستبدل بدالة ترجع مساراً."""
        d = self._default_extract_dir()
        start = d if os.path.isdir(d) else (os.path.dirname(d) or self._dir)
        return QFileDialog.getExistingDirectory(self, "مجلد حفظ الخطوط المستخرجة", start)

    def _extract(self, selected_only: bool):
        ids = self._selected_ids() if selected_only else list(range(len(self._h.fonts)))
        if not ids:
            QMessageBox.information(self, "استخراج الخطوط", "حدّد خطاً من القائمة أولاً.")
            return None
        out = self._ask_folder()
        if not out:
            return None
        try:
            saved, skipped = self._h.extract_fonts(ids, out)
        except Exception as exc:                          # noqa: BLE001 — يُعرض للمستخدم
            QMessageBox.warning(self, "استخراج الخطوط", "تعذّر الاستخراج:\n{}".format(exc))
            return None
        self.last_extract = (out, saved, skipped)
        self._show_extract_result(out, saved, skipped)
        return saved, skipped

    def _show_extract_result(self, out, saved, skipped):
        lines = []
        if saved:
            lines.append("استُخرج {} في:\n{}".format(
                "خط واحد" if len(saved) == 1 else "{} خطوط".format(len(saved)), out))
            lines += ["  • " + os.path.basename(p) for _n, p in saved[:12]]
            if len(saved) > 12:
                lines.append("  … و{} أخرى".format(len(saved) - 12))
        else:
            lines.append("لم يُستخرج أي خط.")
        if skipped:
            lines.append("")
            lines += ["⚠ {} — {}".format(n, why) for n, why in skipped[:8]]
        box = QMessageBox(QMessageBox.Information if saved else QMessageBox.Warning,
                          "استخراج الخطوط", "\n".join(lines), QMessageBox.NoButton, self)
        box.addButton("إغلاق", QMessageBox.RejectRole)
        b_open = box.addButton("فتح المجلد", QMessageBox.ActionRole) if saved else None
        self._result_box = box
        if getattr(self, "_quiet", False):               # الاختبارات
            return
        box.exec()
        if b_open is not None and box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(out))

    def _clear_selected(self):
        for i in self._selected_ids():
            self._h.clear_font_replacement(i)
        self._fill()

    def replaced_count(self) -> int:
        return sum(1 for f in self._h.fonts if self._h.font_replacement_for(f["id"]))

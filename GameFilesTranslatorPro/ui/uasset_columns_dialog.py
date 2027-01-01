#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة اختيار عمودي القراءة والكتابة لجدول DataTable (uasset/uexp)."""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout)

_LRI, _PDI = "\u2066", "\u2069"


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


class UassetColumnsDialog(QDialog):
    """columns: ناتج UassetHandler.peek_columns. النتيجة: source_column / target_column (None = نفس المصدر)."""

    def __init__(self, parent, columns, source=0, target=None, file_name=""):
        super().__init__(parent)
        self.setWindowTitle("🌐 أعمدة اللغات في الجدول")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        info = QLabel(
            "هذا الجدول يحمل نصاً لكل لغة في عمود مستقل. اختر العمود الذي يُقرأ منه النص الأصلي، "
            "والعمود الذي تُكتب فيه الترجمة. بقية الأعمدة لا تُمَسّ.\n"
            "للاستبدال في المكان (مثل جعل الإنجليزية عربية) اجعل الهدف «نفس عمود المصدر».")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.cmb_src, self.cmb_dst = QComboBox(self), QComboBox(self)
        for c in columns:
            s = c["sample"].replace("\n", " ")
            s = (s[:40] + "…") if len(s) > 40 else s
            txt = f"{_iso(c['label'])}  ({c['filled']})  {_iso(s)}" if c["filled"] else f"{_iso(c['label'])}  (فارغ)"
            self.cmb_src.addItem(txt, c["index"])
            self.cmb_dst.addItem(txt, c["index"])
        self.cmb_dst.insertItem(0, "نفس عمود المصدر (استبدال في المكان)", None)
        lay.addWidget(QLabel("عمود المصدر (النص الأصلي):"))
        lay.addWidget(self.cmb_src)
        lay.addWidget(QLabel("عمود الكتابة (الترجمة):"))
        lay.addWidget(self.cmb_dst)
        self.chk_remember = QCheckBox("تذكّر اختياري ولا تسأل مجدداً (يمكن إعادة السؤال من config.json: uasset_ask_columns)")
        lay.addWidget(self.chk_remember)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        i = self.cmb_src.findData(source)
        self.cmb_src.setCurrentIndex(max(i, 0))
        j = 0 if target is None else self.cmb_dst.findData(target)
        self.cmb_dst.setCurrentIndex(max(j, 0))

    @property
    def source_column(self) -> int:
        return int(self.cmb_src.currentData())

    @property
    def target_column(self):
        v = self.cmb_dst.currentData()
        return None if v is None else int(v)

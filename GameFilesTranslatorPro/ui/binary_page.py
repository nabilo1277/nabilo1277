#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
صفحة «ثنائي بالمثال» في معالج الأنماط — لملفات الألعاب الثنائية غير المعروفة.

١) اكتب جملة تراها في اللعبة ← ٢) البرنامج يجدها في الملف ويكتشف طريقة تخزينها
   (طول قبل النص بايت/16/32-بت أو طول متغيّر .NET، أو صفر في آخره · UTF-8 / UTF-16)
← ٣) يستخرج كل النصوص المخزّنة بالطريقة نفسها ويعرضها.

المنطق كله في file_handlers/binary_strings_handler.py (بلا Qt، مُختبَر)؛ هنا العرض فقط.
"""

from utils.errors import swallowed as _swallowed

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from file_handlers.binary_strings_handler import (
    BINARY_TYPE, Fmt, _MAX_SCAN, candidate_formats, scan, signature_of,
)

MAX_ROWS = 400


def is_binary_file(path) -> bool:
    """بايتات NUL في البداية بلا BOM لـ UTF-16 ⇒ ثنائي (نفس قاعدة النافذة الرئيسية)."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except (OSError, TypeError):
        return False
    if not head or head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return False
    if b"\x00" not in head:
        return False
    # UTF-16 بلا BOM نصّ (النافذة الرئيسية تفتحه نصاً) — كان يُعدّ ثنائياً فتظهر القائمة فارغة
    try:
        from file_handlers.base_handler import sniff_utf16_no_bom
        return not sniff_utf16_no_bom(head)
    except Exception:
        return True


def _iso(s):
    return "\u2066" + s + "\u2069"


class BinaryPageMixin:
    """يُخلط مع SimplePatternWizard. يحتاج منه: file_path، _invalidate، _make_table، _fill_table."""

    _bin_ready = False

    def _build_binary_page(self):
        self._bin_data = b""
        self._bin_cands = []           # [(Fmt, items)]
        self._bin_ready = False

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)

        g1 = QGroupBox("١) اكتب جملة تراها في اللعبة")
        l1 = QVBoxLayout(g1)
        hint = QLabel("اكتبها كما تظهر تماماً (أو جزءاً مميّزاً منها، مثل كلمتين). البرنامج يبحث عنها داخل "
                      "الملف ويكتشف طريقة تخزين النصوص، ثم يستخرج كل الجمل المخزّنة بالطريقة نفسها.")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        l1.addWidget(hint)
        r = QHBoxLayout()
        self.txt_bin_example = QLineEdit()
        self.txt_bin_example.setPlaceholderText("مثال: Start Game")
        self.txt_bin_example.returnPressed.connect(self._bin_find)
        r.addWidget(self.txt_bin_example, 1)
        self.btn_bin_find = QPushButton("ابحث في الملف")
        self.btn_bin_find.setObjectName("Primary")
        self.btn_bin_find.clicked.connect(self._bin_find)
        r.addWidget(self.btn_bin_find)
        l1.addLayout(r)
        v.addWidget(g1)

        g2 = QGroupBox("٢) طريقة التخزين")
        l2 = QVBoxLayout(g2)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("الطريقة:"))
        self.cmb_bin_fmt = QComboBox()
        self.cmb_bin_fmt.setMinimumWidth(420)
        self.cmb_bin_fmt.setToolTip("الأولى هي التي تستخرج أكثر النصوص. جرّب غيرها إن بدت المعاينة ناقصة.\n"
                                    "BE للأجهزة القديمة فقط (PS3 · Xbox 360 · Wii) — ألعاب الحاسوب والجوال LE.")
        self.cmb_bin_fmt.currentIndexChanged.connect(self._bin_refresh)
        r2.addWidget(self.cmb_bin_fmt, 1)
        r2.addWidget(QLabel("أقصر نص:"))
        self.spn_bin_min = QSpinBox()
        self.spn_bin_min.setRange(1, 40)
        self.spn_bin_min.setValue(2)
        self.spn_bin_min.setSuffix(" حرف")
        self.spn_bin_min.valueChanged.connect(self._bin_refresh)
        r2.addWidget(self.spn_bin_min)
        l2.addLayout(r2)
        self.chk_bin_cluster = QCheckBox("النصوص المتجاورة فقط — يستبعد كلمات تظهر مصادفةً وسط البيانات")
        self.chk_bin_cluster.setChecked(True)
        self.chk_bin_cluster.toggled.connect(self._bin_refresh)
        l2.addWidget(self.chk_bin_cluster)
        self.chk_bin_keep = QCheckBox("لا تغيّر حجم الملف — الترجمة تُكتب مكان الأصل ولا تتجاوز طوله")
        self.chk_bin_keep.setToolTip(
            "أكثر أماناً للألعاب التي تحفظ مواضع النصوص في جدول منفصل.\n"
            "العيب: الترجمة يجب ألا تتجاوز طول الأصل بالبايت (الحرف العربي بايتان في UTF-8)،\n"
            "والأسطر الأطول تُرفض عند الحفظ مع قائمة بها.")
        self.chk_bin_keep.toggled.connect(self._bin_option_changed)
        l2.addWidget(self.chk_bin_keep)
        self.lbl_bin_warn = QLabel(
            "تنبيه: إن كانت اللعبة تحفظ مواضع النصوص في جدول، فتغيّر طول الجمل قد يعطّلها. "
            "جرّب الملف المترجم في اللعبة؛ إن تعطّلت فعّل «لا تغيّر حجم الملف».")
        self.lbl_bin_warn.setWordWrap(True)
        self.lbl_bin_warn.setStyleSheet(f"color:{self._tok('warning', '#fbbf24')};")
        l2.addWidget(self.lbl_bin_warn)
        v.addWidget(g2)

        g3 = QGroupBox("٣) ما سيظهر في جدول الترجمة")
        l3 = QVBoxLayout(g3)
        self.lbl_bin_info = QLabel("اكتب جملة ثم «ابحث في الملف».")
        self.lbl_bin_info.setObjectName("Hint")
        self.lbl_bin_info.setWordWrap(True)
        l3.addWidget(self.lbl_bin_info)
        self.tbl_bin = self._make_table(["#", "الموضع", "النص"])
        self.tbl_bin.setColumnWidth(0, 60)
        self.tbl_bin.setColumnWidth(1, 160)
        l3.addWidget(self.tbl_bin, 1)
        v.addWidget(g3, 1)
        self._bin_enable(False)
        return w

    # ── الحالة ─────────────────────────────────────────────────
    def _bin_enable(self, on):
        for wdg in (self.cmb_bin_fmt, self.spn_bin_min, self.chk_bin_cluster, self.chk_bin_keep):
            wdg.setEnabled(on)

    def _bin_load(self):
        self._bin_ready = True
        if not self.file_path or not os.path.exists(self.file_path):
            self.lbl_bin_info.setText("افتح ملفاً أولاً.")
            return
        try:
            with open(self.file_path, "rb") as f:
                self._bin_data = f.read(_MAX_SCAN)
            self._bin_cache = {}
        except OSError as exc:
            self.lbl_bin_info.setText("تعذّرت قراءة الملف: {}".format(exc))

    def _bin_find(self):
        if not self._bin_ready:
            self._bin_load()
        ex = self.txt_bin_example.text().strip()
        if len(ex) < 3:
            self.lbl_bin_info.setText("اكتب ثلاثة أحرف على الأقل من جملة تراها في اللعبة.")
            return
        if not self._bin_data:
            return
        self.lbl_bin_info.setText("جارٍ البحث…")
        self.repaint()
        try:
            cands = candidate_formats(self._bin_data, ex)
        except Exception as exc:                      # لا يُسقط المعالج
            _swallowed()
            cands = []
            self.lbl_bin_info.setText("خطأ أثناء البحث: {}".format(exc))
        self._bin_set_candidates(cands)
        legacy = "" if cands else self._bin_legacy_hit(ex)
        if legacy:
            self.lbl_bin_info.setText(
                "وُجدت «{}» في الملف لكنها مخزّنة بترميز {} — هذا الترميز لا يحمل الحروف العربية، "
                "فلا يمكن كتابة الترجمة فيه. الوضع الثنائي يدعم UTF-8 و UTF-16 فقط.".format(ex, legacy))
        elif not cands:
            self.lbl_bin_info.setText(
                "لم تُعثر على «{}» داخل الملف بطريقة تخزين معروفة.\n"
                "• تأكد من كتابتها حرفياً (الحروف الكبيرة والصغيرة والمسافات)، أو جرّب جزءاً أقصر منها.\n"
                "• إن كان الملف مضغوطاً أو مشفّراً فالجمل لا تظهر فيه أصلاً — هذا النوع لا يُترجم بنمط."
                .format(ex))

    def _bin_legacy_hit(self, example):
        """اسم الترميز القديم الذي خُزّن به المثال إن وُجد في الملف، وإلا نص فارغ."""
        if example.isascii():
            return ""
        for enc, label in (("cp932", "Shift-JIS"), ("gb18030", "GBK"), ("big5", "Big5"), ("cp949", "EUC-KR"),
                           ("cp1251", "Windows-1251"), ("cp1252", "Windows-1252")):
            try:
                needle = example.encode(enc)
            except (UnicodeEncodeError, LookupError):
                continue
            if needle in self._bin_data:
                return label
        return ""

    def _bin_set_candidates(self, cands, select_key=None):
        self._bin_cands = list(cands)
        self.cmb_bin_fmt.blockSignals(True)
        self.cmb_bin_fmt.clear()
        sel = 0
        for i, (f, items) in enumerate(self._bin_cands):
            self.cmb_bin_fmt.addItem("\u2067{} — {:,} نص\u2069".format(f.label(), len(items)), f.key())
            if select_key and f.key() == select_key:
                sel = i
        self.cmb_bin_fmt.setCurrentIndex(sel if self._bin_cands else -1)
        self.cmb_bin_fmt.blockSignals(False)
        self._bin_enable(bool(self._bin_cands))
        self._bin_refresh()

    def _bin_fmt(self):
        i = self.cmb_bin_fmt.currentIndex()
        if 0 <= i < len(self._bin_cands):
            return self._bin_cands[i][0]
        return None

    def _bin_option_changed(self, *_):
        self._bin_refresh()

    def _bin_refresh(self, *_):
        """تغيير من المستخدم (طريقة/خيار) ⇒ يُلغي نتيجة التحقق ثم يعيد العرض."""
        self._invalidate()
        self._bin_render()

    def _bin_render(self):
        f = self._bin_fmt()
        if f is None:
            self.tbl_bin.setRowCount(0)
            return
        nul = f.prefix == "nul"
        # بلا طول ⇒ لا مكان لنص أطول أصلاً: الكتابة في المكان إلزامية
        self.chk_bin_keep.blockSignals(True)
        if nul:
            self.chk_bin_keep.setChecked(True)
        self.chk_bin_keep.setEnabled(not nul)
        self.chk_bin_keep.blockSignals(False)
        self.lbl_bin_warn.setVisible(not self.chk_bin_keep.isChecked())
        ck = (f.key(), self.spn_bin_min.value(), self.chk_bin_cluster.isChecked())
        cache = self.__dict__.setdefault("_bin_cache", {})
        if ck not in cache:                  # الملفات الكبيرة: المسح الكامل مرة واحدة لكل إعداد
            self.lbl_bin_info.setText("جارٍ استخراج النصوص من الملف كله…")
            self.lbl_bin_info.repaint()
            hidden = []
            items = scan(self._bin_data, f, ck[1], 64 if ck[2] else 0, hidden)
            cache[ck] = (items, hidden)
        items, hidden = cache[ck]
        rows = [("{:04d}".format(i + 1), "0x{:X}".format(it.s),
                 it.text.replace("\r", "\\r").replace("\n", "\\n")[:200])
                for i, it in enumerate(items[:MAX_ROWS])]
        self._fill_table(self.tbl_bin, rows)
        for r in range(self.tbl_bin.rowCount()):
            it = self.tbl_bin.item(r, 2)
            if it is not None:
                it.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        extra = ("" if len(items) <= MAX_ROWS else " (تُعرض أول {:,})".format(MAX_ROWS))
        how = ("الترجمة تُكتب مكان الأصل — يجب ألا تتجاوز طوله" if self.chk_bin_keep.isChecked()
               else "حجم الملف يتغيّر مع طول الترجمة")
        self.lbl_bin_info.setText("للترجمة: {:,}{} — مخفية ومحمية: {:,} (مفاتيح وأسماء ملفات…) · {}".format(
            len(items), extra, len(hidden), how))

    def _preview_binary(self):
        self._bin_render()                 # بعد التحقق: عرض فقط (لا يُبطل نتيجته)

    # ── النمط ──────────────────────────────────────────────────
    def _binary_pattern(self):
        f = self._bin_fmt()
        if f is None:
            return None
        ext = os.path.splitext(self.file_path or "")[1].lower()
        return {
            "type": BINARY_TYPE,
            "name": self.txt_name.text().strip() or "نمط ثنائي",
            "priority": int(self.spn_prio.value()),
            "extensions": [ext] if ext else [],
            "signature": signature_of(self._bin_data),
            "format": f.to_dict(),
            "min_len": int(self.spn_bin_min.value()),
            "cluster": 64 if self.chk_bin_cluster.isChecked() else 0,
            "keep_size": bool(self.chk_bin_keep.isChecked() or f.prefix == "nul"),
        }

    def _bin_load_pattern(self, p):
        if not self._bin_ready:
            self._bin_load()
        for wdg, val in ((self.spn_bin_min, int(p.get("min_len", 2) or 2)),
                         (self.chk_bin_cluster, bool(p.get("cluster", 64))),
                         (self.chk_bin_keep, bool(p.get("keep_size")))):
            wdg.blockSignals(True)
            (wdg.setValue if isinstance(wdg, QSpinBox) else wdg.setChecked)(val)
            wdg.blockSignals(False)
        f = Fmt.from_dict(p.get("format"))
        items = scan(self._bin_data, f) if self._bin_data else []
        self._bin_set_candidates([(f, items)], f.key())

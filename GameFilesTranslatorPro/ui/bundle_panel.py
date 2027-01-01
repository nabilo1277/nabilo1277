#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
اللوحة اليسارية لحزم Unity: تعرض محتويات الـ bundle (النصوص القابلة للترجمة
وعدّاد باقي الأنواع) وتسمح بتصفية جدول الترجمة بكائن/نوع محدد.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem,
    QCheckBox, QAbstractItemView, QHeaderView, QPushButton,
)
from ui import pro_icons

_ID_ROLE = Qt.UserRole          # لائحة asset ids الخاصة بالعنصر
_GREY = QBrush(QColor("#6e7681"))
_GREEN = QBrush(QColor("#3fb950"))


class BundlePanel(QWidget):
    """لوحة محتويات الحزمة. الإشارات:
        assetsSelected(list[int])  — قائمة فارغة = عرض الكل
        genericToggled(bool)       — تفعيل وضع «كل نصوص MonoBehaviour»
        fontsRequested()           — فتح نافذة خطوط الحزمة (استخراج واستبدال)
    """
    assetsSelected = Signal(list)
    genericToggled = Signal(bool)
    fontsRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(220)
        self._assets = []
        self._items = {}                      # asset id → QTreeWidgetItem
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        self.lbl_title = QLabel("❖ محتويات الحزمة")
        self.lbl_title.setStyleSheet("color:#89b4fa; font-weight:bold; font-size:9.5pt;")
        lay.addWidget(self.lbl_title)

        self.search = QLineEdit()
        self.search.setPlaceholderText("\u202bبحث في الأسماء…\u202c")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_search)
        lay.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["الاسم", "نصوص", "تمّ"])
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._on_selection)
        lay.addWidget(self.tree, 1)

        self.chk_generic = QCheckBox("\u202bكل نصوص MonoBehaviour (وضع عام)\u202c")
        self.chk_generic.setToolTip(
            "يضيف أي نص بشري داخل MonoBehaviour (مثل I2 Localization).\n"
            "الجداول القياسية (m_Localized) تُستخرج دائماً بدونه.")
        self.chk_generic.toggled.connect(self.genericToggled.emit)
        lay.addWidget(self.chk_generic)

        self.btn_fonts = QPushButton("\u202bخطوط الحزمة…\u202c")
        self.btn_fonts.setIcon(pro_icons.icon("type", "#818cf8", 15))
        self.btn_fonts.setToolTip("استخراج خطوط Unity الأصلية (TTF/OTF) أو استبدالها بخط عربي — "
                                  "الاستبدال يُطبَّق عند الحفظ")
        self.btn_fonts.clicked.connect(self.fontsRequested.emit)
        self.btn_fonts.setVisible(False)
        lay.addWidget(self.btn_fonts)

        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet("color:#8b949e; font-size:8pt;")
        lay.addWidget(self.lbl_info)

    def set_fonts(self, count: int, replaced: int = 0):
        """يُظهر زر الخطوط فقط إن وُجدت كائنات Font في الحزمة."""
        self.btn_fonts.setVisible(count > 0)
        self.btn_fonts.setText(
            f"\u202bخطوط الحزمة ({count})…" + (f"  ✓ {replaced}\u202c" if replaced else "\u202c"))

    # ── بناء الشجرة ──────────────────────────────────────────
    def populate(self, assets, type_counts, entries):
        """assets: handler.assets — type_counts: Counter — entries: handler.entries"""
        self._assets = assets
        self._items = {}
        self.tree.blockSignals(True)
        self.tree.clear()

        total = sum(a["count"] for a in assets)
        root = QTreeWidgetItem(["الكل", str(total), ""])
        root.setData(0, _ID_ROLE, [])
        f = root.font(0); f.setBold(True); root.setFont(0, f)
        self.tree.addTopLevelItem(root)

        groups = {}
        for a in assets:
            g = groups.get(a["type"])
            if g is None:
                g = QTreeWidgetItem([a["type"], "0", ""])
                g.setData(0, _ID_ROLE, [])
                groups[a["type"]] = g
                self.tree.addTopLevelItem(g)
            it = QTreeWidgetItem([a["name"], str(a["count"]) if a["count"] else "—", ""])
            it.setData(0, _ID_ROLE, [a["id"]] if a["count"] else [])
            tip = a.get("file") or f'{a["type"]} · path_id {a["path_id"]}'
            if a.get("fmt"):
                tip += f' · {a["fmt"]}'
            if a.get("status"):
                tip += f' · {a["status"]}'
                it.setText(1, "✗")
            it.setToolTip(0, tip)
            if not a["count"]:
                for c in range(3):
                    it.setForeground(c, _GREY)
                it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
            g.addChild(it)
            self._items[a["id"]] = it
        for t, g in groups.items():
            ids = [a["id"] for a in assets if a["type"] == t and a["count"]]
            g.setData(0, _ID_ROLE, ids)
            g.setText(0, f"{t} ({g.childCount()})")
            g.setText(1, str(sum(a["count"] for a in assets if a["type"] == t)))
            g.setExpanded(True)

        # الأنواع الأخرى: عدّاد فقط (لا تُفتح آلاف العناصر)
        translatable = {a["type"] for a in assets}
        other = [(t, n) for t, n in type_counts.most_common() if t not in translatable]
        if other:
            sep = QTreeWidgetItem([f"— كائنات أخرى ({sum(n for _, n in other)}) —", "", ""])
            sep.setFlags(Qt.ItemIsEnabled)
            sep.setForeground(0, _GREY)
            self.tree.addTopLevelItem(sep)
            for t, n in other:
                it = QTreeWidgetItem([t, f"×{n}", ""])
                it.setFlags(Qt.ItemIsEnabled)
                for c in range(3):
                    it.setForeground(c, _GREY)
                it.setToolTip(0, "لا تحتوي نصوصاً قابلة للترجمة — تبقى كما هي بدون تعديل")
                self.tree.addTopLevelItem(it)

        self.tree.blockSignals(False)
        self.tree.setCurrentItem(root)
        self.lbl_info.setText(
            f"{len(assets)} كائن نصي · {total} نص · {sum(type_counts.values())} كائن في الحزمة")
        self._apply_search(self.search.text())
        self.refresh_progress(entries)

    def refresh_progress(self, entries):
        """يحدّث عمود «تمّ» لكل كائن."""
        if not self._items:
            return
        done = {}
        for e in entries:
            if e.get("translated", "").strip() and e.get("translated") != e.get("value"):
                aid = e.get("asset")
                done[aid] = done.get(aid, 0) + 1
        by_type = {}
        for aid, it in self._items.items():
            n = done.get(aid, 0)
            it.setText(2, str(n) if n else "")
            it.setForeground(2, _GREEN)
            t = self._assets[aid]["type"]
            by_type[t] = by_type.get(t, 0) + n
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            name = g.text(0).split(" (")[0]
            if name in by_type:
                g.setText(2, str(by_type[name]) if by_type[name] else "")
                g.setForeground(2, _GREEN)
        root = self.tree.topLevelItem(0)
        if root:
            tot = sum(done.values())
            root.setText(2, str(tot) if tot else "")
            root.setForeground(2, _GREEN)

    # ── تفاعل ────────────────────────────────────────────────
    def _on_selection(self):
        ids, any_all = [], False
        for it in self.tree.selectedItems():
            v = it.data(0, _ID_ROLE) or []
            if it is self.tree.topLevelItem(0):
                any_all = True
            ids.extend(v)
        if any_all:
            self.assetsSelected.emit([])
        else:
            self.assetsSelected.emit(sorted(set(ids)) or [-1])   # [-1] = لا شيء يطابق

    def _apply_search(self, text):
        t = (text or "").strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            if g.childCount() == 0:
                continue
            vis = 0
            for j in range(g.childCount()):
                c = g.child(j)
                hide = bool(t) and t not in c.text(0).lower()
                c.setHidden(hide)
                vis += 0 if hide else 1
            g.setHidden(bool(t) and vis == 0)

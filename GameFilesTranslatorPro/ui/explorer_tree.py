#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ui/explorer_tree.py — «عرض الشجرة» المشترك للمستكشِفات (Pak / Unity).

شجرة جذر/مجلدات/ملفات بأسلوب مستعرضات الحزم المعروفة: أيقونة مجلد، ملفات بأيقونتها،
المجلدات أولاً ثم الملفات أبجدياً في كل مستوى. تحديد مجلد = تحديد كل ملفاته عند العمليات.
لا منطق ملفات هنا — يبني QTreeWidget من مدخلات جاهزة ويجمع التحديدات فقط.
"""
from __future__ import annotations

from typing import List, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem

from ui import pro_icons
from utils.pak_explorer import format_size

# (المسار داخل الحزمة, تسمية النوع, الحجم, الحمولة الأصلية للصف)
Entry = Tuple[str, str, int, object]


def _clean_parts(path: str) -> List[str]:
    return [p for p in (path or "").replace("\\", "/").split("/") if p and p not in (".", "..")]


def build_tree(entries: Sequence[Entry], *, mode: str = "dark", parent=None) -> QTreeWidget:
    from ui import pro_theme
    from PySide6.QtWidgets import QApplication, QProgressDialog
    from PySide6.QtCore import QEventLoop
    t = pro_theme.tok(mode)
    tree = QTreeWidget()
    # تسريع البناء: لا ترسم ولا ترسل إشارات حتى ينتهي
    tree.setUpdatesEnabled(False)
    tree.blockSignals(True)
    tree.setColumnCount(3)
    tree.setHeaderLabels(["الاسم", "النوع", "الحجم"])
    tree.setSelectionBehavior(QTreeWidget.SelectionBehavior.SelectRows)
    tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
    tree.setEditTriggers(QTreeWidget.EditTriggers.NoEditTriggers)
    tree.setRootIsDecorated(True)
    tree.setItemsExpandable(True)
    tree.setAnimated(False)
    tree.setUniformRowHeights(True)
    tree.setSortingEnabled(False)
    hdr = tree.header()
    hdr.setSectionResizeMode(0, QHeaderView.Stretch)
    hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
    hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
    tree.setColumnWidth(2, 80)

    folder_icon = pro_icons.icon("folder", t["accent"], 15)
    file_icon = pro_icons.icon("file", t["text2"], 15)

    # حوار تقدم للأرشيفات الكبيرة (>1500 ملف) — كان التحويل لشجرة يجمد الواجهة ثوانٍ بلا تغذية
    dlg = None
    if parent is not None and len(entries) > 1500:
        try:
            dlg = QProgressDialog("جارٍ بناء الشجرة — قد يستغرق ثوانٍ للأرشيفات الكبيرة…", None, 0, 0, parent)
            dlg.setWindowTitle("شجرة الملفات")
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setMinimumWidth(380)
            dlg.show()
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 20)
        except Exception:
            dlg = None

    # الحمولات تبقى في قائمة بايثون يملكها الـ widget نفسه — عناصر Qt تحمل فهرساً رقمياً فقط.
    tree._payloads = [entry[3] for entry in entries]

    # بناء الشجرة في ذاكرة أولاً (مجلدات أولاً ثم ملفات، أبجدياً لكل مستوى)
    root_node = {"dirs": {}, "files": []}

    def insert(node, parts, entry_index, entry):
        if len(parts) == 1:
            node["files"].append((parts[0], (entry, entry_index)))
            return
        node["dirs"].setdefault(parts[0], {"dirs": {}, "files": []})
        insert(node["dirs"][parts[0]], parts[1:], entry_index, entry)

    for idx, entry in enumerate(entries):
        path = entry[0]
        parts = _clean_parts(path) or ["(بلا اسم)"]
        insert(root_node, parts, idx, entry)

    # بناء مجزأ مع إبقاء الواجهة ترسم نفسها كل 600 عنصر
    _counter = {"n": 0}
    def emit(parent: QTreeWidgetItem, node):
        for dname in sorted(node["dirs"], key=str.lower):
            item = QTreeWidgetItem(parent, [dname, "مجلد", ""])
            item.setIcon(0, folder_icon)
            _counter["n"] += 1
            if _counter["n"] % 600 == 0 and dlg is not None:
                QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 20)
            emit(item, node["dirs"][dname])
        for fname, ((full_path, tlabel, size, _payload), idx) in sorted(
                node["files"], key=lambda f: f[0].lower()):
            item = QTreeWidgetItem(parent, [fname, tlabel, format_size(size)])
            item.setIcon(0, file_icon)
            item.setData(0, Qt.UserRole, idx)
            item.setData(2, Qt.UserRole, int(size))
            item.setTextAlignment(2, Qt.AlignCenter)
            item.setToolTip(0, full_path)
            item.setToolTip(1, tlabel)
            _counter["n"] += 1
            if _counter["n"] % 600 == 0 and dlg is not None:
                QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 20)

    emit(tree.invisibleRootItem(), root_node)
    tree.expandToDepth(0)
    tree.blockSignals(False)
    tree.setUpdatesEnabled(True)
    if dlg is not None:
        try:
            dlg.close()
            dlg.deleteLater()
        except Exception:
            pass
    return tree


def selected_entries(tree: QTreeWidget) -> List[object]:
    """الحمولة المحددة — تحديد مجلد يجمع كل ملفاته.
    إزالة التكرار بالمساواة (القيم/الكائنات المُتجمدة) لا بـ id(): طبقة Qt تعيد
    بناء كائنات بايثون من وإلى كل استعلام فلا يصلح id() للمقارنة."""
    payloads = getattr(tree, "_payloads", [])
    out, seen = [], set()

    def walk(item: QTreeWidgetItem):
        marker = item.data(0, Qt.UserRole)
        if marker is not None:
            idx = int(marker)
            if idx not in seen:
                seen.add(idx)
                if 0 <= idx < len(payloads):
                    out.append(payloads[idx])
            return
        for i in range(item.childCount()):
            walk(item.child(i))

    for item in tree.selectedItems():
        walk(item)
    return out

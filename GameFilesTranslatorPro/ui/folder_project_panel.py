#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui/folder_project_panel.py
==========================
لوحة «المشروع متعدد الملفات» (Multi-File Folder Project Explorer).

تظهر في الجانب الأيسر من مساحة العمل عند فتح مجلد كامل من ملفات اللعبة، وتعرض:
  • اسم المجلد وشريط التقدم الإجمالي عبر كل ملفات المجلد (ملفات مكتملة + أسطر مترجمة).
  • شجرة ملفات هرمية (مرتبة ترتيباً طبيعياً `Map001` ← `Map002` ← `Map010`) مع شارة حالة
    ونسبة إنجاز لكل ملف ومجلد فرعي.
  • تصفية فورية بالاسم أو بالحالة (الكل / غير مكتمل / مكتمل).
  • أزرار الانتقال السريع إلى «الملف التالي غير المكتمل» (`Ctrl+Alt+N`)، و«بحث واستبدال
    في كل ملفات المجلد» (`Ctrl+Shift+F`)، و«توحيد المصطلحات وتقرير المشروع».
"""

from __future__ import annotations

import os
from typing import Dict, Mapping, Optional, Sequence

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QTreeWidget,
    QTreeWidgetItem, QAbstractItemView, QHeaderView, QPushButton,
    QProgressBar, QFrame,
)

from ui import pro_theme, pro_icons
from utils.folder_project import FolderProject, ProjectFileItem

_PATH_ROLE = Qt.UserRole + 1


class FolderProjectPanel(QFrame):
    """لوحة تصفّح وإدارة المشروع متعدد الملفات."""

    fileRequested = Signal(str)        # مسار الملف المراد فتحه
    searchRequested = Signal()         # فتح نافذة البحث والاستبدال عبر المجلد
    consistencyRequested = Signal()    # فتح تبويب توحيد المصطلحات وتقرير المشروع
    closedRequested = Signal()         # إغلاق وضع المجلد

    def __init__(self, parent=None, mode: str = "dark"):
        super().__init__(parent)
        self.setObjectName("FolderProjectPanel")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(210)
        self.setMaximumWidth(285)
        self._mode = mode
        self._project: Optional[FolderProject] = None
        self._active_path: str = ""
        self._state_filter: str = "all"  # "all" | "incomplete" | "complete"
        self._file_nodes: Dict[str, QTreeWidgetItem] = {}
        self._icon_cache: Dict[tuple, object] = {}
        self._suppress_select = False
        self._pending_file_path: str = ""

        self._select_timer = QTimer(self)
        self._select_timer.setSingleShot(True)
        self._select_timer.setInterval(12)
        self._select_timer.timeout.connect(self._emit_pending_file)

        self._bg_scan_timer = QTimer(self)
        self._bg_scan_timer.setInterval(18)
        self._bg_scan_timer.timeout.connect(self._on_bg_scan_tick)

        self._build_ui()
        self.set_mode(mode)

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # ── 1) رأس اللوحة: اسم المجلد + تحديث + إغلاق ──────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(6)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(18, 18)
        hdr.addWidget(self.lbl_icon)

        self.lbl_title = QLabel("مشروع المجلد")
        self.lbl_title.setObjectName("FolderPanelTitle")
        hdr.addWidget(self.lbl_title, 1)

        self.btn_refresh = QPushButton()
        self.btn_refresh.setFixedSize(26, 26)
        self.btn_refresh.setToolTip("إعادة فحص المجلد وتحديث التقدم")
        self.btn_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_refresh.clicked.connect(self._on_refresh_clicked)
        hdr.addWidget(self.btn_refresh)

        self.btn_close = QPushButton()
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setToolTip("إغلاق لوحة المجلد (يبقى الملف الحالي مفتوحاً)")
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self.closedRequested.emit)
        hdr.addWidget(self.btn_close)
        lay.addLayout(hdr)

        # ── 2) بطاقة تقدم المجلد الإجمالي ───────────────────────────
        self.summary_box = QFrame()
        self.summary_box.setObjectName("FolderSummaryBox")
        sb_lay = QVBoxLayout(self.summary_box)
        sb_lay.setContentsMargins(8, 6, 8, 6)
        sb_lay.setSpacing(4)

        self.lbl_summary = QLabel("0 / 0 ملف مكتمل")
        self.lbl_summary.setObjectName("FolderSummaryText")
        sb_lay.addWidget(self.lbl_summary)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        sb_lay.addWidget(self.progress_bar)

        self.lbl_lines_summary = QLabel("0 / 0 سطر (0%)")
        self.lbl_lines_summary.setObjectName("FolderSummarySub")
        sb_lay.addWidget(self.lbl_lines_summary)
        lay.addWidget(self.summary_box)

        # ── 3) البحث وأزرار تصفية الحالة ───────────────────────────
        self.search = QLineEdit()
        self.search.setPlaceholderText("ابحث في أسماء الملفات…\u200f")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        lay.addWidget(self.search)

        f_row = QHBoxLayout()
        f_row.setSpacing(4)
        self._filter_btns: Dict[str, QPushButton] = {}
        for key, title in (("all", "الكل"), ("incomplete", "غير مكتمل"), ("complete", "مكتمل ✓")):
            b = QPushButton(title)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _c=False, k=key: self._set_state_filter(k))
            self._filter_btns[key] = b
            f_row.addWidget(b, 1)
        self._filter_btns["all"].setChecked(True)
        lay.addLayout(f_row)

        # ── 4) شجرة الملفات ─────────────────────────────────────────
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["الملف", "الأسطر", "التقدم"])
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.setIndentation(12)
        th = self.tree.header()
        th.setStretchLastSection(False)
        th.setMinimumSectionSize(40)
        th.setSectionResizeMode(0, QHeaderView.Stretch)
        th.setSectionResizeMode(1, QHeaderView.Fixed)
        th.setSectionResizeMode(2, QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 52)
        self.tree.setColumnWidth(2, 48)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self.tree.itemActivated.connect(self._on_tree_item_activated)
        lay.addWidget(self.tree, 1)

        # ── 5) أزرار إجراءات المجلد السفلية ─────────────────────────
        self.btn_next_incomplete = QPushButton("الملف التالي غير المكتمل")
        self.btn_next_incomplete.setProperty("variant", "primary")
        self.btn_next_incomplete.setToolTip("انتقل فوراً إلى الملف التالي في المجلد الذي لم تكتمل ترجمته (Ctrl+Alt+N)")
        self.btn_next_incomplete.setCursor(Qt.PointingHandCursor)
        self.btn_next_incomplete.clicked.connect(self._on_next_incomplete_clicked)
        lay.addWidget(self.btn_next_incomplete)

        bot_row = QHBoxLayout()
        bot_row.setSpacing(6)

        self.btn_search_folder = QPushButton("بحث في المجلد…\u200f")
        self.btn_search_folder.setToolTip("بحث واستبدال عبر كل ملفات المجلد دفعةً واحدة (Ctrl+Shift+F)")
        self.btn_search_folder.setCursor(Qt.PointingHandCursor)
        self.btn_search_folder.clicked.connect(self.searchRequested.emit)
        bot_row.addWidget(self.btn_search_folder, 1)

        self.btn_consistency = QPushButton("توحيد وتقرير…\u200f")
        self.btn_consistency.setToolTip("فحص توحيد المصطلحات عبر ملفات المجلد وتصدير تقرير المشروع")
        self.btn_consistency.setCursor(Qt.PointingHandCursor)
        self.btn_consistency.clicked.connect(self.consistencyRequested.emit)
        bot_row.addWidget(self.btn_consistency, 1)

        lay.addLayout(bot_row)

    # ══════════════════════════════════════════════════════════════
    #  الثيم والألوان
    # ══════════════════════════════════════════════════════════════
    def set_mode(self, mode: str):
        self._mode = "light" if mode == "light" else "dark"
        t = pro_theme.tok(self._mode)
        self.lbl_icon.setPixmap(pro_icons.pixmap("folder", t["accent"], 16))
        self.btn_refresh.setIcon(pro_icons.icon("refresh", t["text2"], 13))
        self.btn_close.setIcon(pro_icons.icon("x", t["text2"], 13))
        self.btn_next_incomplete.setIcon(pro_icons.icon("skip", "#ffffff", 13))
        self.btn_search_folder.setIcon(pro_icons.icon("search", t["accent"], 13))
        self.btn_consistency.setIcon(pro_icons.icon("layers", t["teal"], 13))

        self.setStyleSheet(f"""
            QFrame#FolderProjectPanel {{
                background-color: {t['bg2']};
                border: 1px solid {t['border']};
                border-radius: 10px;
            }}
            QFrame#FolderSummaryBox {{
                background-color: {t['bg1']};
                border: 1px solid {t['border']};
                border-radius: 7px;
            }}
            QLabel#FolderPanelTitle {{
                color: {t['text']};
                font-weight: 700;
                font-size: 12.5px;
            }}
            QLabel#FolderSummaryText {{
                color: {t['text']};
                font-weight: 600;
                font-size: 11.5px;
            }}
            QLabel#FolderSummarySub {{
                color: {t['text2']};
                font-size: 11px;
            }}
            QTreeWidget {{
                background-color: {t['bg1']};
                alternate-background-color: {t['row_alt']};
                color: {t['text']};
                border: 1px solid {t['border']};
                border-radius: 6px;
                font-size: 11.5px;
            }}
            QPushButton {{
                background-color: {t['bg3']};
                color: {t['text']};
                border: 1px solid {t['border2']};
                border-radius: 6px;
                padding: 4px 8px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {t['bg4']};
                border-color: {t['accent']};
            }}
            QPushButton:checked {{
                background-color: {t['sel']};
                color: {t['sel_text']};
                border-color: {t['accent']};
            }}
            QPushButton[variant="primary"] {{
                background-color: {t['accent']};
                color: {t['on_accent']};
                border-color: {t['accent']};
                padding: 5px 10px;
            }}
            QPushButton[variant="primary"]:hover {{
                background-color: {t['accent_h']};
            }}
        """)
        if self._project is not None:
            self._refresh_all_row_visuals()

    # ══════════════════════════════════════════════════════════════
    #  التحميل والتحديث
    # ══════════════════════════════════════════════════════════════
    @property
    def project(self) -> Optional[FolderProject]:
        return self._project

    def set_project(self, project: FolderProject, active_file: str = ""):
        self._bg_scan_timer.stop()
        self._select_timer.stop()
        self._pending_file_path = ""
        self._project = project
        self._active_path = os.path.normcase(os.path.abspath(active_file)) if active_file else ""
        self.lbl_title.setText(f"{project.name} ({len(project.files):,})")
        self.lbl_title.setToolTip(project.root_dir)
        self._populate_tree()
        self.refresh_summary()
        if project.has_unscanned_files():
            self._bg_scan_timer.start()

    def _on_bg_scan_tick(self):
        if self._project is None or not self.isVisible():
            self._bg_scan_timer.stop()
            return
        if self._select_timer.isActive():
            return
        updated = self._project.scan_next_unscanned(budget_seconds=0.008)
        if updated:
            for fitem in updated:
                norm = os.path.normcase(os.path.abspath(fitem.path))
                node = self._file_nodes.get(norm)
                if node is not None:
                    self._update_node_visual(node, fitem)
            self._update_folder_group_headers()
            self.refresh_summary()
            if self._state_filter != "all":
                self._apply_filter()
        if not self._project.has_unscanned_files():
            self._bg_scan_timer.stop()

    def _populate_tree(self):
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self._file_nodes.clear()
            if self._project is None:
                return

            has_subfolders = any(bool(f.folder) for f in self._project.files)
            folder_nodes: Dict[str, QTreeWidgetItem] = {}

            for fitem in self._project.files:
                parent_node: Optional[QTreeWidgetItem] = None
                if has_subfolders and fitem.folder:
                    parent_node = folder_nodes.get(fitem.folder)
                    if parent_node is None:
                        t_col = pro_theme.tok(self._mode)
                        parent_node = QTreeWidgetItem([f"\u200e{fitem.folder}", "", ""])
                        parent_node.setIcon(0, pro_icons.icon("folder", t_col["accent"], 14))
                        parent_node.setData(0, _PATH_ROLE, "")
                        font = parent_node.font(0)
                        font.setBold(True)
                        parent_node.setFont(0, font)
                        self.tree.addTopLevelItem(parent_node)
                        parent_node.setExpanded(True)
                        folder_nodes[fitem.folder] = parent_node

                node = QTreeWidgetItem(["", "", ""])
                norm = os.path.normcase(os.path.abspath(fitem.path))
                node.setData(0, _PATH_ROLE, fitem.path)
                node._fitem = fitem
                self._update_node_visual(node, fitem)
                if parent_node is not None:
                    parent_node.addChild(node)
                else:
                    self.tree.addTopLevelItem(node)
                self._file_nodes[norm] = node

            self._update_folder_group_headers()
            self._apply_filter()

            if self._active_path and self._active_path in self._file_nodes:
                active_node = self._file_nodes[self._active_path]
                self.tree.setCurrentItem(active_node)
        finally:
            self.tree.blockSignals(False)

    def _update_node_visual(self, node: QTreeWidgetItem, fitem: ProjectFileItem):
        t = pro_theme.tok(self._mode)
        st = fitem.state
        if st == "complete":
            ic_name = "check-circle"
            col = QColor(t["success"])
        elif st == "in_progress":
            ic_name = "alert" if fitem.fuzzy > 0 else "clock"
            col = QColor(t["warning"] if fitem.fuzzy > 0 else t["accent"])
        elif st == "error":
            ic_name = "alert"
            col = QColor(t["danger"])
        elif st == "empty":
            ic_name = "circle"
            col = QColor(t["text3"])
        else:
            ic_name = "circle"
            col = QColor(t["text2"])

        cname = col.name()
        ick = (self._mode, ic_name, cname)
        ic_obj = self._icon_cache.get(ick)
        if ic_obj is None:
            ic_obj = pro_icons.icon(ic_name, cname, 13)
            self._icon_cache[ick] = ic_obj
        node.setIcon(0, ic_obj)
        node.setText(0, f"\u200e{fitem.name}")
        if fitem.scanned or fitem.total > 0:
            node.setText(1, f"{fitem.done:,}/{fitem.total:,}")
            node.setText(2, f"{fitem.pct}%")
        else:
            node.setText(1, "—")
            node.setText(2, "—")
        node.setTextAlignment(1, Qt.AlignCenter)
        node.setTextAlignment(2, Qt.AlignCenter)

        node.setForeground(0, QBrush(QColor(t["text"])))
        node.setForeground(1, QBrush(QColor(t["text2"])))
        node.setForeground(2, QBrush(col))

        tip = f"{fitem.rel_path}\nالحالة: {fitem.state_label_ar}"
        if fitem.error:
            tip += f"\nالسبب: {fitem.error}"
        if fitem.total > 0:
            tip += f"\nالمترجم: {fitem.done:,} من {fitem.total:,} ({fitem.pct}%)"
        if fitem.fuzzy > 0:
            tip += f"\nللمراجعة (تقريبي/تغيّر الأصل): {fitem.fuzzy:,}"
        node.setToolTip(0, tip)

    def _update_folder_group_headers(self):
        if self._project is None:
            return
        t = pro_theme.tok(self._mode)
        acc_brush = QBrush(QColor(t["accent"]))
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top is None or top.data(0, _PATH_ROLE):
                continue
            c_total = c_done = 0
            for j in range(top.childCount()):
                ch = top.child(j)
                if ch is None:
                    continue
                fitem = getattr(ch, "_fitem", None)
                if fitem is None:
                    p = ch.data(0, _PATH_ROLE)
                    fitem = self._project.get_item(p) if p else None
                if fitem is not None:
                    c_total += fitem.total
                    c_done += fitem.done
            pct = int(round(c_done / c_total * 100)) if c_total > 0 else 0
            top.setText(1, f"{c_done:,}/{c_total:,}" if c_total else f"{top.childCount()} ملف")
            top.setText(2, f"{pct}%" if c_total else "")
            top.setForeground(0, acc_brush)

    def _refresh_all_row_visuals(self):
        if self._project is None:
            return
        for fitem in self._project.files:
            norm = os.path.normcase(os.path.abspath(fitem.path))
            node = self._file_nodes.get(norm)
            if node is not None:
                self._update_node_visual(node, fitem)
        self._update_folder_group_headers()
        self.refresh_summary()

    def set_active_file(self, file_path: str):
        if not file_path:
            return
        norm = os.path.normcase(os.path.abspath(file_path))
        self._active_path = norm
        node = self._file_nodes.get(norm)
        if node is not None and self.tree.currentItem() is not node:
            self._suppress_select = True
            try:
                self.tree.setCurrentItem(node)
                self.tree.scrollToItem(node)
            finally:
                self._suppress_select = False

    def update_file_entries(self, file_path: str, entries: Sequence[Mapping[str, object]]):
        """يحدّث عدّاد الملف الحالي وشريط تقدم المجلد في الوقت الفعلي."""
        if self._project is None or not file_path:
            return
        fitem = self._project.update_from_entries(file_path, entries)
        if fitem is None:
            return
        norm = os.path.normcase(os.path.abspath(file_path))
        node = self._file_nodes.get(norm)
        if node is not None:
            self._update_node_visual(node, fitem)
        self._update_folder_group_headers()
        self.refresh_summary()

    def refresh_summary(self):
        if self._project is None:
            return
        s = self._project.summary()
        self.lbl_summary.setText(
            f"الملفات المكتملة: {s['completed_files']:,} من {s['total_files']:,}"
            + (f" · قيد الترجمة: {s['in_progress_files']:,}" if s["in_progress_files"] else "")
        )
        self.progress_bar.setValue(s["overall_pct"])
        self.lbl_lines_summary.setText(
            f"إجمالي الأسطر: {s['done_entries']:,} / {s['total_entries']:,} — {s['overall_pct']}%"
        )

    # ══════════════════════════════════════════════════════════════
    #  التصفية والتفاعل
    # ══════════════════════════════════════════════════════════════
    def _set_state_filter(self, key: str):
        self._state_filter = key or "all"
        for k, b in self._filter_btns.items():
            b.blockSignals(True)
            b.setChecked(k == self._state_filter)
            b.blockSignals(False)
        self._apply_filter()

    def _apply_filter(self):
        if self._project is None:
            return
        q = (self.search.text() or "").strip().lower()
        sf = self._state_filter

        def _matches(fitem: ProjectFileItem) -> bool:
            if q and q not in fitem.rel_path.lower() and q not in fitem.name.lower():
                return False
            if sf == "complete":
                return fitem.state == "complete"
            if sf == "incomplete":
                return fitem.state in ("untranslated", "in_progress")
            return True

        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top is None:
                continue
            path = top.data(0, _PATH_ROLE)
            if path:
                fitem = getattr(top, "_fitem", None) or self._project.get_item(path)
                top.setHidden(not _matches(fitem) if fitem else False)
            else:
                vis_children = 0
                for j in range(top.childCount()):
                    ch = top.child(j)
                    if ch is None:
                        continue
                    fitem = getattr(ch, "_fitem", None)
                    if fitem is None:
                        cp = ch.data(0, _PATH_ROLE)
                        fitem = self._project.get_item(cp) if cp else None
                    ok = _matches(fitem) if fitem else True
                    ch.setHidden(not ok)
                    if ok:
                        vis_children += 1
                top.setHidden(vis_children == 0)

    def _emit_pending_file(self):
        path = self._pending_file_path
        self._pending_file_path = ""
        if path:
            self.fileRequested.emit(path)

    def _on_tree_selection_changed(self):
        if self._suppress_select:
            return
        it = self.tree.currentItem()
        if it is None:
            return
        path = it.data(0, _PATH_ROLE)
        if not path:
            return
        norm = os.path.normcase(os.path.abspath(path))
        if norm != self._active_path:
            self._active_path = norm
            self._pending_file_path = path
            self._select_timer.start()

    def _on_tree_item_activated(self, item: QTreeWidgetItem, _col: int):
        if item is None:
            return
        path = item.data(0, _PATH_ROLE)
        if path:
            norm = os.path.normcase(os.path.abspath(path))
            if self._select_timer.isActive() and self._pending_file_path == path:
                self._select_timer.stop()
                self._emit_pending_file()
            elif norm != self._active_path:
                self._active_path = norm
                self._pending_file_path = path
                self._select_timer.start()

    def _on_next_incomplete_clicked(self):
        if self._project is None:
            return
        nxt = self._project.next_incomplete_file(self._active_path)
        if nxt is not None:
            self.set_active_file(nxt.path)
            self.fileRequested.emit(nxt.path)

    def _on_refresh_clicked(self):
        if self._project is not None:
            self._refresh_all_row_visuals()
            self._apply_filter()

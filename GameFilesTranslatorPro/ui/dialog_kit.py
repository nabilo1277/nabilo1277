#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عدّة نوافذ الحوار المشتركة: الثيم الموحّد + مصنع الأزرار المنسّقة.

كانت مدفونة داخل `ui/dialogs.py` (1279 سطراً) وتُكرَّر في كل نافذة تُفصل عنه.
"""

from PySide6.QtWidgets import QPushButton

DIALOG_STYLE = """
QDialog, QWidget {
    background-color: #1e2229;
    color: #e0e0e0;
    font-family: 'Segoe UI', Tahoma, sans-serif;
    font-size: 10pt;
}
QGroupBox {
    border: 1px solid #3a3f4b;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 6px;
    color: #89b4fa;
    font-weight: bold;
}
QGroupBox::title { subcontrol-origin: margin; left: 8px; }
QTabWidget::pane { border: 1px solid #3a3f4b; }
QTabBar::tab {
    background: #16191f; color: #aaa;
    padding: 6px 18px; border: 1px solid #3a3f4b;
    border-bottom: none; border-radius: 3px 3px 0 0;
}
QTabBar::tab:selected { background: #1e2229; color: #89b4fa; }
QTreeWidget {
    background-color: #181b21;
    alternate-background-color: #1e2229;
    border: 1px solid #3a3f4b;
    color: #e0e0e0;
}
QTreeWidget::item:selected { background-color: #2d6a9f; }
QHeaderView::section {
    background-color: #16191f; color: #89b4fa;
    border: 1px solid #2d3139; padding: 4px 6px; font-weight: bold;
}
QLineEdit, QComboBox, QTextEdit {
    background-color: #252930; border: 1px solid #3a3f4b;
    border-radius: 4px; color: #e0e0e0; padding: 4px;
}
QLineEdit:focus, QComboBox:focus { border-color: #2d6a9f; }
QPushButton {
    background-color: #2d3139; border: 1px solid #3a3f4b;
    border-radius: 4px; color: #e0e0e0;
    padding: 5px 14px; min-width: 70px;
}
QPushButton:hover { background-color: #3a3f4b; }
QPushButton:disabled { color: #555; }
QPushButton.success { background-color: #1a5c2e; color:#fff; border-color:#2ecc71; }
QPushButton.primary { background-color: #1a3c5c; color:#fff; border-color:#3498db; }
QPushButton.danger  { background-color: #5c1a1a; color:#fff; border-color:#e74c3c; }
QPushButton.warning { background-color: #4a3000; color:#f39c12; border-color:#f39c12; }
QCheckBox { color: #e0e0e0; spacing: 6px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid #3a3f4b; border-radius: 3px; background: #252930;
}
QCheckBox::indicator:checked { background-color: #2ecc71; border-color: #2ecc71; }
QRadioButton { color: #e0e0e0; spacing: 6px; }
QRadioButton::indicator {
    width: 14px; height: 14px;
    border: 1px solid #3a3f4b; border-radius: 7px; background: #252930;
}
QRadioButton::indicator:checked { background-color: #3498db; border-color: #3498db; }
QLabel#lbl_result { color: #3498db; font-size: 9pt; }
QLabel#lbl_summary { color: #f39c12; font-weight: bold; }
"""

def btn(text, color=None, width=None):
    """مساعد لإنشاء زر مُنسَّق"""
    b = QPushButton(text)
    if color == "success": b.setStyleSheet("background:#1a5c2e;color:#fff;border-color:#2ecc71;")
    elif color == "primary": b.setStyleSheet("background:#1a3c5c;color:#fff;border-color:#3498db;")
    elif color == "danger":  b.setStyleSheet("background:#5c1a1a;color:#fff;border-color:#e74c3c;")
    elif color == "warning": b.setStyleSheet("background:#4a3000;color:#f39c12;border-color:#f39c12;")
    if width: b.setFixedWidth(width)
    return b


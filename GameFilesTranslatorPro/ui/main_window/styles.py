#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Classic main-window Qt stylesheet."""

DARK_STYLE = """
QMainWindow, QWidget {
    background-color: #1e2229;
    color: #e0e0e0;
    font-family: 'Segoe UI', Tahoma, sans-serif;
    font-size: 10pt;
}
QMenuBar {
    background-color: #13161c;
    color: #e0e0e0;
    border-bottom: 1px solid #2d3139;
    padding: 1px 0;
}
QMenuBar::item { padding: 3px 10px; }
QMenuBar::item:selected { background-color: #2d3139; }
QMenu {
    background-color: #1e2229;
    border: 1px solid #3a3f4b;
    padding: 2px;
}
QMenu::item { padding: 4px 20px; }
QMenu::item:selected { background-color: #2d6a9f; }
QMenu::separator { height: 1px; background: #3a3f4b; margin: 3px 6px; }
QToolBar {
    background-color: #13161c;
    border-bottom: 1px solid #2d3139;
    spacing: 2px;
    padding: 2px 4px;
}
QStatusBar {
    background-color: #13161c;
    border-top: 1px solid #2d3139;
    color: #aaa;
    font-size: 9pt;
}
QGroupBox {
    border: 1px solid #3a3f4b;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 6px;
    font-weight: bold;
    color: #ccc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    color: #89b4fa;
}
QTreeWidget {
    background-color: #181b21;
    alternate-background-color: #1c1f26;
    border: 1px solid #2d3139;
    color: #e0e0e0;
    gridline-color: #2d3139;
    outline: none;
}
QTreeWidget::item { padding: 2px 4px; }
QTreeWidget::item:selected {
    background-color: #1e4a74;
    color: #fff;
}
QTreeWidget::item:hover { background-color: #252930; }
QHeaderView::section {
    background-color: #13161c;
    color: #89b4fa;
    border: none;
    border-right: 1px solid #2d3139;
    border-bottom: 1px solid #2d3139;
    padding: 4px 6px;
    font-weight: bold;
    font-size: 9pt;
}
QTextEdit, QLineEdit {
    background-color: #252930;
    border: 1px solid #3a3f4b;
    border-radius: 3px;
    color: #e0e0e0;
    padding: 3px 5px;
    font-size: 10pt;
}
QTextEdit:focus, QLineEdit:focus { border-color: #3498db; }
QTextEdit[readOnly="true"] {
    background-color: #1c1f26;
    color: #aaa;
    border-color: #2d3139;
}
QPushButton {
    background-color: #252b35;
    border: 1px solid #3a3f4b;
    border-radius: 3px;
    color: #ddd;
    padding: 4px 10px;
    min-width: 0;
    font-size: 9pt;
}
QPushButton:hover { background-color: #2e3440; border-color: #555; color: #fff; }
QPushButton:pressed { background-color: #1e2229; }
QPushButton:disabled { color: #4a4f5a; background-color: #1c1f26; border-color: #2d3139; }
QPushButton#btn_apply   { background:#1a5c2e; color:#fff; border-color:#2ecc71; }
QPushButton#btn_apply:hover { background:#1e7a3a; }
QPushButton#btn_translate_this { background:#1a3c5c; color:#fff; border-color:#3498db; }
QPushButton#btn_translate_this:hover { background:#1e4a74; }
QPushButton#btn_restore { background:#4a3000; color:#f39c12; border-color:#f39c12; }
QPushButton#btn_restore:hover { background:#5c3d00; }
QPushButton#btn_start { background:#1a5c2e; color:#fff; border-color:#2ecc71; font-weight:bold; font-size:10pt; }
QPushButton#btn_start:hover { background:#1e7a3a; }
QPushButton#btn_stop  { background:#5c1a1a; color:#fff; border-color:#e74c3c; }
QPushButton#btn_stop:hover { background:#7a1e1e; }
QComboBox {
    background-color: #252930;
    border: 1px solid #3a3f4b;
    border-radius: 3px;
    color: #e0e0e0;
    padding: 3px 6px;
    font-size: 9pt;
}
QComboBox::drop-down { border: none; width: 16px; }
QComboBox QAbstractItemView {
    background-color: #252930;
    color: #e0e0e0;
    selection-background-color: #2d6a9f;
    border: 1px solid #3a3f4b;
}
QProgressBar {
    background-color: #1c1f26;
    border: 1px solid #2d3139;
    border-radius: 3px;
    text-align: center;
    color: #aaa;
    font-size: 8pt;
}
QProgressBar::chunk { background-color: #2d6a9f; border-radius: 2px; }
QSpinBox {
    background-color: #252930;
    border: 1px solid #3a3f4b;
    border-radius: 3px;
    color: #e0e0e0;
    padding: 2px 4px;
    font-size: 9pt;
}
QCheckBox { color: #ccc; spacing: 5px; font-size: 9pt; }
QCheckBox::indicator {
    width: 14px; height: 14px;
    border: 1px solid #3a3f4b;
    border-radius: 3px;
    background: #252930;
}
QCheckBox::indicator:checked { background-color: #2ecc71; border-color: #2ecc71; }
QSplitter::handle { background-color: #2d3139; width: 2px; height: 2px; }
QScrollBar:vertical {
    background: #1c1f26; width: 10px; border: none;
}
QScrollBar::handle:vertical {
    background: #3a3f4b; border-radius: 5px; min-height: 20px;
}
QScrollBar::handle:vertical:hover { background: #555; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal {
    background: #1c1f26; height: 10px; border: none;
}
QScrollBar::handle:horizontal {
    background: #3a3f4b; border-radius: 5px; min-width: 20px;
}
QScrollBar::handle:horizontal:hover { background: #555; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QLabel#lbl_hint { color: #f39c12; font-size: 8pt; }
QLabel#lbl_counter { color: #2ecc71; font-weight: bold; font-size: 9pt; }
QTabWidget::pane { border: 1px solid #3a3f4b; background: #1e2229; }
QTabBar::tab {
    background: #16191f; color: #aaa;
    padding: 5px 12px; border: 1px solid #2d3139;
    border-bottom: none; border-radius: 3px 3px 0 0;
}
QTabBar::tab:selected { background: #1e2229; color: #fff; border-color: #3a3f4b; }
QTabBar::tab:hover { background: #252930; color: #ddd; }
"""

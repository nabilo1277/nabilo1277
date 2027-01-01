#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ثيم الواجهة الاحترافية (Pro) — مصدر واحد لكل الألوان والخطوط
═══════════════════════════════════════════════════════════════

- ألوان الواجهة كلها تأتي من جدول «رموز تصميم» (Design Tokens) واحد لكل ثيم،
  فلا يوجد لون مكتوب يدوياً داخل الودجتس (عكس الواجهة الكلاسيكية).
- ورقة الأنماط تعتمد على objectName/خصائص الودجت (مثل [variant="primary"])
  بدل setStyleSheet المتفرّق، فيكفي تبديل الثيم بإعادة توليد ورقة واحدة.
- خط IBM Plex Sans Arabic مُضمَّن (رخصة OFL) لعرض موحَّد للعربية على كل الأنظمة.
"""

import os

from PySide6.QtGui import QFontDatabase, QFont, QColor

_HERE = os.path.dirname(os.path.abspath(__file__))
_FONTS_DIR = os.path.normpath(os.path.join(_HERE, "..", "assets", "fonts"))

UI_FONT_FALLBACK = ["Segoe UI", "Tahoma", "Noto Sans Arabic", "DejaVu Sans"]
MONO_FONT = ["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"]

_loaded_family = None


def load_app_fonts() -> str:
    """يحمّل الخطوط المضمّنة مرة واحدة ويعيد اسم عائلة خط الواجهة.

    ملاحظة ويندوز: نسخ Qt على ويندوز بدون HarfBuzz/OpenType للـ script 11
    (العربية) تُسقط البرنامج عند تشكيل "IBM Plex Sans Arabic" (qt.text.font.db:
    OpenType support missing) — انهيار C++ صامت بلا crash_log. لذلك على
    win32 نستخدم خط النظام مباشرة (Segoe UI) ونترك الـ TTF للـ Linux/macOS فقط.
    """
    global _loaded_family
    if _loaded_family is not None:
        return _loaded_family
    import sys as _sys
    if _sys.platform == "win32":
        # لا تحمّل IBM Plex على ويندوز — السبب المباشر للإغلاق الصامت بعد الحفظ
        _loaded_family = UI_FONT_FALLBACK[0]
        return _loaded_family
    family = ""
    if os.path.isdir(_FONTS_DIR):
        for name in sorted(os.listdir(_FONTS_DIR)):
            if not name.lower().endswith((".ttf", ".otf")):
                continue
            fid = QFontDatabase.addApplicationFont(os.path.join(_FONTS_DIR, name))
            if fid >= 0 and not family:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    family = fams[0]
    _loaded_family = family or UI_FONT_FALLBACK[0]
    return _loaded_family


def ui_font_family() -> str:
    """يعيد اسم عائلة خط الواجهة المحمّل."""
    return load_app_fonts()


def ui_font(size_pt: float = 9.5, weight=QFont.Normal) -> QFont:
    import sys as _sys2
    fam = load_app_fonts()
    # ويندوز: لا تضع IBM Plex أولاً مهما كان محمّلاً سابقاً
    if _sys2.platform == "win32" and fam not in UI_FONT_FALLBACK:
        fam = UI_FONT_FALLBACK[0]
    f = QFont(fam)
    # على ويندوز اجعل fallback هو الأساس
    families = [fam] + UI_FONT_FALLBACK if fam in UI_FONT_FALLBACK else [fam] + UI_FONT_FALLBACK
    # إزالة التكرار مع الحفاظ على الترتيب
    seen = set()
    uniq = []
    for x in families:
        if x not in seen:
            uniq.append(x)
            seen.add(x)
    f.setFamilies(uniq)
    f.setPointSizeF(size_pt)
    f.setWeight(weight)
    return f


def mono_font(size_pt: float = 10) -> QFont:
    f = QFont(MONO_FONT[0])
    f.setFamilies(MONO_FONT + [load_app_fonts()])
    f.setPointSizeF(size_pt)
    f.setStyleHint(QFont.Monospace)
    return f


# ══════════════════════════════════════════════════════════════════
#  رموز التصميم
# ══════════════════════════════════════════════════════════════════

TOKENS = {
    # ثيم «أورورا» الداكن: قاع كحلي عميق بمسحة بنفسجية + نطق نيلي/سماوي
    "dark": {
        "bg0":       "#070a12",   # إطار النافذة + الشريط الجانبي
        "bg1":       "#0b0f1c",   # مساحة العمل
        "bg2":       "#11162a",   # البطاقات/اللوحات
        "bg3":       "#171e36",   # الحقول
        "bg4":       "#1f2642",   # hover
        "row_alt":   "#0e1322",
        "table_bg":  "#171e2b",
        "table_alt": "#1b2433",
        "table_header": "#131a26",
        "table_sel": "#24457a",
        "border":    "#1c2340",
        "border2":   "#2a3252",
        "text":      "#eef1fb",
        "text2":     "#a8b0d0",
        "text3":     "#6c7494",
        "accent":    "#6e6df2",
        "accent_h":  "#8a89f8",
        "accent_p":  "#5a59d8",
        "accent2":   "#22d3ee",
        "accent_soft": "rgba(110,109,242,0.16)",
        "accent_line": "rgba(110,109,242,0.50)",
        "on_accent": "#ffffff",
        "success":   "#34d399",
        "success_soft": "rgba(52,211,153,0.14)",
        "warning":   "#fbbf24",
        "warning_soft": "rgba(251,191,36,0.14)",
        "danger":    "#fb6a6a",
        "danger_soft": "rgba(251,106,106,0.14)",
        "violet":    "#a78bfa",
        "violet_soft": "rgba(167,139,250,0.14)",
        "info":      "#38bdf8",
        "muted":     "#5b6484",
        "sel":       "#262c54",
        "sel_text":  "#ffffff",
        "row_sel":   "#262c54",
        "row_hover": "#1f2642",
        "scroll":    "#2a3252",
        "scroll_h":  "#3a4470",
        "shadow":    "#000000",
        "editor_bg": "#090d18",
        # ألوان إضافية لأيقونات الشريط الجانبي
        "teal":      "#2dd4bf",
        "orange":    "#fb923c",
        "pink":      "#f472b6",
        "indigo":    "#818cf8",
        # زر «ابدأ الترجمة»
        "go_top":    "#34d98a",
        "go_bot":    "#14a35a",
        "go_h_top":  "#4ce39b",
        "go_h_bot":  "#1bb568",
        "go_glow":   "#34d399",
        "drop_line": "#4a5f96",
    },
    "light": {
        "bg0":       "#e9edf6",
        "bg1":       "#f4f6fb",
        "bg2":       "#ffffff",
        "bg3":       "#ffffff",
        "bg4":       "#edf1fa",
        "row_alt":   "#f7f9fd",
        "table_bg":  "#ffffff",
        "table_alt": "#f3f6fb",
        "table_header": "#f4f6fa",
        "table_sel": "#d4e2fc",
        "border":    "#dfe4f0",
        "border2":   "#ccd3e6",
        "text":      "#161c2e",
        "text2":     "#4b5470",
        "text3":     "#8790aa",
        "accent":    "#4f46e5",
        "accent_h":  "#6366f1",
        "accent_p":  "#4338ca",
        "accent2":   "#0891b2",
        "accent_soft": "rgba(79,70,229,0.10)",
        "accent_line": "rgba(79,70,229,0.45)",
        "on_accent": "#ffffff",
        "success":   "#059669",
        "success_soft": "rgba(5,150,105,0.10)",
        "warning":   "#b45309",
        "warning_soft": "rgba(180,83,9,0.10)",
        "danger":    "#dc2626",
        "danger_soft": "rgba(220,38,38,0.10)",
        "violet":    "#7c3aed",
        "violet_soft": "rgba(124,58,237,0.10)",
        "info":      "#0284c7",
        "muted":     "#9aa2b8",
        "sel":       "#e0e6ff",
        "sel_text":  "#1e1b4b",
        "row_sel":   "#e0e6ff",
        "row_hover": "#edf1fa",
        "scroll":    "#ccd3e6",
        "scroll_h":  "#aeb7d0",
        "shadow":    "#000000",
        "editor_bg": "#fafbfe",
        "teal":      "#0d9488",
        "orange":    "#ea580c",
        "pink":      "#db2777",
        "indigo":    "#4f46e5",
        "go_top":    "#1fae5c",
        "go_bot":    "#14793f",
        "go_h_top":  "#26c268",
        "go_h_bot":  "#178a48",
        "go_glow":   "#059669",
        "drop_line": "#93a5e8",
    },
}

# ألوان تلوين الصياغة داخل الجدول/المحرر لكل ثيم
SYNTAX = {
    "dark":  {"text": "#dde2f5", "var": "#fbbf24", "bracket": "#a78bfa", "tag": "#38bdf8",
              "escape": "#fb6a6a", "num": "#6ee7b7", "punct": "#6c7494"},
    "light": {"text": "#161c2e", "var": "#b45309", "bracket": "#7c3aed", "tag": "#0369a1",
              "escape": "#dc2626", "num": "#047857", "punct": "#8790aa"},
}

# ألوان شارات الحالة (نقطة + نص) لكل ثيم
STATUS_COLORS = {
    "dark": {
        "done": "#34d399", "edited": "#38bdf8", "pasted": "#a78bfa", "fuzzy": "#fbbf24",
        "source_changed": "#fb923c", "ph_check": "#f472b6",
        "error": "#fb6a6a", "skip": "#6c7494", "pending": "#6e6df2", "new": "#39415f",
    },
    "light": {
        "done": "#059669", "edited": "#0284c7", "pasted": "#7c3aed", "fuzzy": "#b45309",
        "source_changed": "#ea580c", "ph_check": "#be185d",
        "error": "#dc2626", "skip": "#8790aa", "pending": "#4f46e5", "new": "#c3c9dc",
    },
}


def tok(mode: str = "dark") -> dict:
    return TOKENS["light" if mode == "light" else "dark"]


def qcolor(mode: str, key: str) -> QColor:
    return QColor(tok(mode)[key])


# ══════════════════════════════════════════════════════════════════
#  ورقة الأنماط
# ══════════════════════════════════════════════════════════════════

_QSS = """
* {{ outline: 0; }}
QMainWindow, QDialog {{ background: {bg1}; }}
QWidget {{
    color: {text};
    font-family: "{font}", "Segoe UI", Tahoma, sans-serif;
    font-size: 9.5pt;
}}
QToolTip {{
    background: {bg3}; color: {text}; border: 1px solid {border2};
    border-radius: 6px; padding: 6px 9px;
}}

/* ── شريط القوائم ─────────────────────────────────────────── */
QMenuBar {{ background: {bg0}; color: {text2}; border: none; padding: 2px 6px; }}
QMenuBar::item {{ background: transparent; padding: 5px 11px; border-radius: 6px; }}
QMenuBar::item:selected {{ background: {bg3}; color: {text}; }}
QMenu {{
    background: {bg2}; border: 1px solid {border2}; border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; margin: 1px 0; color: {text}; }}
QMenu::item:selected {{ background: {accent_soft}; color: {text}; }}
QMenu::item:disabled {{ color: {text3}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; }}

/* ── الإطارات الرئيسية ──────────────────────────────────── */
#ProRoot {{ background: {bg0}; }}
#Sidebar {{ background: {bg0}; border-right: 1px solid {border}; }}
#SidebarScroll, #SidebarScroll > QWidget > QWidget {{ background: transparent; border: none; }}
#TopBar {{ background: {bg0}; border-bottom: 1px solid {border}; }}
#AccentStrip {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {accent}, stop:0.5 {accent2}, stop:1 transparent);
    border: none;
}}
#Workspace {{ background: {bg1}; }}
#Card {{ background: {bg2}; border: 1px solid {border}; border-radius: 14px; }}
#CardHeader {{ background: transparent; border: none; border-bottom: 1px solid {border}; }}
#EditorPanel {{ background: {bg2}; border: 1px solid {border}; border-radius: 14px; }}
QStatusBar {{ background: {bg0}; border-top: 1px solid {border}; color: {text2}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {text2}; font-size: 8.5pt; }}

/* ── نصوص ───────────────────────────────────────────────── */
QLabel {{ background: transparent; }}
QLabel#BrandTitle {{ font-size: 11pt; font-weight: 700; color: {text}; letter-spacing: 0.3px; }}
QLabel#BrandSub {{ font-size: 8pt; color: {text3}; }}
QLabel#SectionLabel {{
    color: {text3}; font-size: 8pt; font-weight: 600; letter-spacing: 0.6px;
    padding: 0 4px;
}}
QLabel#FileTitle {{ font-size: 11.5pt; font-weight: 700; color: {text}; }}
QLabel#FileTitleEmpty {{ font-size: 11.5pt; font-weight: 600; color: {text3}; }}
QLabel#Muted {{ color: {text3}; }}
QLabel#Muted2 {{ color: {text2}; }}
QLabel#FieldLabel {{ color: {text2}; font-size: 8.5pt; font-weight: 600; }}
QLabel#PanelTitle {{ color: {text}; font-size: 10.5pt; font-weight: 700; }}
QLabel#KeyLabel {{
    color: {accent}; background: {accent_soft}; border-radius: 6px;
    padding: 3px 8px; font-size: 8.5pt;
}}
QLabel#Chip {{
    color: {text2}; background: {bg3}; border: 1px solid {border};
    border-radius: 9px; padding: 0 8px; font-size: 8pt;
}}
QLabel#ChipAccent {{
    color: {accent}; background: {accent_soft}; border: 1px solid {accent_line};
    border-radius: 9px; padding: 2px 9px; font-size: 8pt; font-weight: 600;
}}
QLabel#ChipWarn {{
    color: {warning}; background: {warning_soft}; border-radius: 9px;
    padding: 2px 9px; font-size: 8pt; font-weight: 600;
}}
QLabel#HintBox {{
    color: {warning}; background: {warning_soft}; border-radius: 8px;
    padding: 8px 10px; font-size: 8.5pt;
}}
QLabel#StatValue {{ font-size: 18pt; font-weight: 700; color: {text}; }}
QLabel#StatCaption {{ font-size: 8pt; color: {text3}; }}
QLabel#EmptyTitle {{ font-size: 18pt; font-weight: 700; color: {text}; }}
QLabel#EmptySub {{ font-size: 10pt; color: {text2}; }}
QLabel#FormatChip {{
    color: {text}; background: {bg3}; border: 1px solid {border2};
    border-radius: 8px; padding: 4px 10px; font-size: 8.5pt; font-weight: 500;
}}
QLabel#Kbd {{
    color: {text}; background: {bg3}; border: 1px solid {border2}; border-bottom-width: 2px;
    border-radius: 5px; padding: 1px 6px; font-size: 8pt; font-weight: 600;
}}
QLabel#KbdCaption {{ color: {text2}; font-size: 8.5pt; }}

/* ── أزرار ──────────────────────────────────────────────── */
QPushButton, QToolButton {{
    background: {bg3}; color: {text}; border: 1px solid {border2};
    border-radius: 8px; padding: 6px 12px; font-weight: 500;
}}
QPushButton:hover, QToolButton:hover {{ background: {bg4}; border-color: {border2}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {bg2}; }}
QPushButton:disabled, QToolButton:disabled {{
    color: {text3}; background: {bg2}; border-color: {border};
}}
QPushButton:focus, QToolButton:focus {{ border-color: {accent_line}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QPushButton[variant="primary"], QToolButton[variant="primary"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_h}, stop:1 {accent});
    color: {on_accent}; border: 1px solid {accent}; font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent}, stop:1 {accent_p});
    border-color: {accent_h};
}}
QPushButton[variant="primary"]:pressed {{ background: {accent_p}; }}
QPushButton[variant="primary"]:disabled {{
    background: {bg3}; color: {text3}; border-color: {border};
}}
/* زر «ابدأ الترجمة»: أخضر بارز حين يكون الملف جاهزاً */
QPushButton#btn_start {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {go_top}, stop:1 {go_bot});
    color: #ffffff; border: 1px solid {go_bot}; font-weight: 700; padding: 6px 16px;
}}
QPushButton#btn_start:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {go_h_top}, stop:1 {go_h_bot});
    border-color: {go_h_top};
}}
QPushButton#btn_start:pressed {{ background: {go_bot}; }}
QPushButton#btn_start:disabled {{ background: {bg3}; color: {text3}; border-color: {border}; font-weight: 600; }}
QPushButton[variant="success"] {{
    background: {success}; color: #ffffff; border: 1px solid {success}; font-weight: 600;
}}
QPushButton[variant="success"]:hover {{ border-color: {text}; }}
QPushButton[variant="success"]:disabled {{ background: {bg3}; color: {text3}; border-color: {border}; }}
QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{
    background: transparent; border: 1px solid transparent; color: {text2};
}}
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{
    background: {bg3}; color: {text}; border-color: {border};
}}
QPushButton[variant="ghost"]:disabled, QToolButton[variant="ghost"]:disabled {{
    background: transparent; border-color: transparent; color: {text3};
}}
QPushButton[variant="danger"] {{
    background: {danger_soft}; color: {danger}; border: 1px solid transparent;
}}
QPushButton[variant="danger"]:hover {{ border-color: {danger}; }}
QPushButton[variant="danger"]:disabled {{ background: transparent; color: {text3}; }}
QPushButton[variant="warn"] {{
    background: {warning_soft}; color: {warning}; border: 1px solid transparent;
}}
QPushButton[variant="warn"]:hover {{ border-color: {warning}; }}
QPushButton[variant="violet"] {{
    background: {violet_soft}; color: {violet}; border: 1px solid transparent; font-weight: 600;
}}
QPushButton[variant="violet"]:hover {{ border-color: {violet}; }}
QPushButton[variant="icon"], QToolButton[variant="icon"] {{
    background: transparent; border: 1px solid transparent; padding: 0; border-radius: 8px;
}}
QPushButton[variant="icon"]:hover, QToolButton[variant="icon"]:hover {{
    background: {bg3}; border-color: {border};
}}
QPushButton[variant="icon"]:disabled {{ background: transparent; border-color: transparent; }}
QPushButton[variant="iconbox"], QToolButton[variant="iconbox"] {{
    background: {bg3}; border: 1px solid {border2}; padding: 0; border-radius: 8px;
}}
QPushButton[variant="iconbox"]:hover, QToolButton[variant="iconbox"]:hover {{ background: {bg4}; }}
QPushButton[variant="iconbox"]:disabled {{ background: {bg2}; border-color: {border}; }}

QPushButton[variant="chip"] {{
    background: {accent_soft}; color: {accent}; border: 1px solid {accent_line};
    border-radius: 14px; padding: 0 10px; font-size: 8.5pt; font-weight: 600;
}}
QPushButton[variant="chip"]:hover {{ border-color: {accent}; }}

/* عناصر الشريط الجانبي */
QPushButton[nav="true"] {{
    background: transparent; border: none; border-left: 2px solid transparent;
    border-radius: 8px;
    text-align: left; padding: 0 10px; color: {text2}; font-weight: 500;
}}
QPushButton[nav="true"]:hover {{ background: {bg3}; color: {text}; }}
QPushButton[nav="true"]:checked {{
    background: {accent_soft}; color: {text}; font-weight: 600;
    border-left: 2px solid {accent};
}}
QPushButton[nav="true"]:disabled {{ color: {text3}; background: transparent; }}

/* ── حقول ───────────────────────────────────────────────── */
QLineEdit, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background: {bg3}; color: {text}; border: 1px solid {border2};
    border-radius: 8px; padding: 5px 9px;
    selection-background-color: {accent}; selection-color: {on_accent};
}}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color: {scroll_h}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {accent};
}}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {text3}; background: {bg2}; }}
QLineEdit#SearchField {{ padding-left: 32px; border-radius: 9px; }}
QTextEdit#EditorBox {{
    background: {editor_bg}; border: 1px solid {border}; border-radius: 10px; padding: 10px;
}}
QTextEdit#EditorBox:focus {{ border-color: {accent}; }}
QTextEdit#EditorBox[readOnly="true"] {{ color: {text}; }}
QSpinBox {{ padding-right: 4px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 22px; border: none;
}}
QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {bg2}; color: {text}; border: 1px solid {border2}; border-radius: 8px;
    padding: 4px; selection-background-color: {accent_soft}; selection-color: {text}; outline: 0;
}}
QComboBox#LangCombo, QComboBox#ProviderCombo {{ border-radius: 9px; }}
QCheckBox {{ spacing: 8px; color: {text2}; background: transparent; }}
QCheckBox:hover {{ color: {text}; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid {border2}; background: {bg3};
}}
QCheckBox::indicator:hover {{ border-color: {accent}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; image: url({check}); }}

/* ── الجدول ─────────────────────────────────────────────── */
QTableView {{
    background: {table_bg}; alternate-background-color: {table_alt};
    border: none; border-radius: 0; gridline-color: {border};
    selection-background-color: {table_sel}; selection-color: {sel_text};
}}
QTableView::item {{ padding: 0 8px; border: none; }}
QTableView::item:selected {{ background: {table_sel}; color: {sel_text}; }}
QTableView::item:hover {{ background: {bg4}; }}
QHeaderView {{ background: {table_header}; border: none; }}
QHeaderView::section {{
    background: {table_header}; color: {text2}; border: none;
    border-right: 1px solid {border};
    border-bottom: 1px solid {border2}; padding: 8px 10px;
    font-size: 8.5pt; font-weight: 600; letter-spacing: 0.4px;
}}
QHeaderView::section:last {{ border-right: none; }}
QHeaderView::section:hover {{ color: {text}; background: {bg3}; }}
QTableCornerButton::section {{ background: {table_header}; border: none; }}
QTreeWidget, QListWidget, QTreeView, QListView {{
    background: {bg2}; alternate-background-color: {row_alt};
    border: 1px solid {border}; border-radius: 8px;
    selection-background-color: {sel}; selection-color: {sel_text};
}}

/* ── تبويب / مجموعات ───────────────────────────────────── */
QTabWidget::pane {{ border: 1px solid {border}; border-radius: 10px; background: {bg2}; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {text2}; padding: 7px 14px;
    border: none; border-bottom: 2px solid transparent; margin-right: 2px;
}}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; }}
QTabBar::tab:hover {{ color: {text}; }}
QGroupBox {{
    border: 1px solid {border}; border-radius: 10px; margin-top: 12px; padding: 12px 8px 8px 8px;
    font-weight: 600; color: {text2};
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {text2}; }}

/* ── تقدّم ─────────────────────────────────────────────── */
QProgressBar {{
    background: {bg3}; border: none; border-radius: 3px; text-align: center;
    color: transparent; max-height: 6px; min-height: 6px;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent}, stop:1 {accent2});
    border-radius: 3px;
}}

/* ── مقسّمات وأشرطة تمرير ──────────────────────────────── */
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 8px; }}
QSplitter::handle:vertical {{ height: 8px; }}
QSplitter::handle:hover {{ background: {accent_soft}; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {scroll}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {scroll_h}; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {scroll}; border-radius: 4px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: {scroll_h}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QFrame#VSep {{ background: {border}; max-width: 1px; min-width: 1px; }}
QFrame#HSep {{ background: {border}; max-height: 1px; min-height: 1px; }}
"""


def build_pro_qss(mode: str, icon_dir: str = "") -> str:
    t = dict(tok(mode))
    t["font"] = load_app_fonts()
    t["chevron"] = (icon_dir + "/chevron-down.svg").replace("\\", "/") if icon_dir else ""
    t["check"] = (icon_dir + "/check-white.svg").replace("\\", "/") if icon_dir else ""
    return _QSS.format(**t)

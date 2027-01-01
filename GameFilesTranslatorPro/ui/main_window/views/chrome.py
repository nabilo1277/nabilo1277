#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chrome — extracted from MainWindow without changing behaviour."""



from _version import __version__ as _APP_VERSION, __app_name__ as _APP_NAME
from PySide6.QtWidgets import (
    QLabel,
)
from PySide6.QtGui import (
    QKeySequence,
)






# ── ثيم داكن (QSS) ────────────────────────────────────────────────



def _build_statusbar(window):
    mw = window
    sb = mw.statusBar()
    sb.setStyleSheet("QStatusBar { font-size: 9pt; }")

    mw.lbl_status = QLabel("جاهز للعمل")
    mw.lbl_status.setStyleSheet("color: #ccc;")
    sb.addWidget(mw.lbl_status, 1)

    # شارات المعلومات مكانها شريط الحالة الواسع لا الشريط العلوي المضغوط
    if getattr(mw, "lbl_file_info", None) is not None:
        mw.lbl_file_info.setStyleSheet("color:#777; font-size:9pt; padding-right:10px;")
        sb.addPermanentWidget(mw.lbl_file_info)
    if getattr(mw, "lbl_encoding", None) is not None:
        sb.addPermanentWidget(mw.lbl_encoding)
    if getattr(mw, "lbl_stats", None) is not None:
        sb.addPermanentWidget(mw.lbl_stats)

    # العدّاد موجود فوق شريط التقدّم — لا نكرّره في شريط الحالة
    # (كان يظهر مرتين بنفس النص). نُبقيه ككائن للتوافق مع باقي الكود.
    mw.lbl_sb_counter = QLabel("")
    mw.lbl_sb_counter.setObjectName("lbl_counter")
    mw.lbl_sb_counter.setStyleSheet("color:#2ecc71; font-weight:bold;")
    mw.lbl_sb_counter.setVisible(False)

    lbl_brand = QLabel(f"  {_APP_NAME} {_APP_VERSION}  ")
    lbl_brand.setStyleSheet("color:#555;")
    sb.addPermanentWidget(lbl_brand)

def _build_menubar(window):
    mw = window
    mb = mw.menuBar()

    # File
    file_m = mb.addMenu("File")
    file_m.addAction("Open File…",    mw._open_file,       QKeySequence.Open)
    file_m.addAction("Open Folder…",  mw._open_folder)
    file_m.addSeparator()
    file_m.addAction("Save",          mw._save_file,       QKeySequence.Save)
    file_m.addAction("Save As…",      mw._save_file_as)
    file_m.addSeparator()
    file_m.addAction("💾 Save Progress",      mw._save_progress_manual, QKeySequence("Ctrl+Shift+S"))
    file_m.addAction("تصدير التقدم إلى ملف…", mw._export_progress)
    file_m.addAction("فتح ملف تقدم…",        mw._import_progress)
    file_m.addAction("ابدأ هذا الملف من جديد…", mw._start_over)
    file_m.addSeparator()
    file_m.addAction("Export Untranslated…",  mw._export_untranslated)
    file_m.addAction("📥 Import Translation…", mw._import_translation_txt)
    file_m.addSeparator()
    file_m.addAction("Exit", mw.close, QKeySequence.Quit)

    # Edit
    edit_m = mb.addMenu("Edit")

    # ── Undo / Redo ───────────────────────────────────────────
    mw._act_undo = edit_m.addAction("↩ Undo", mw._undo, QKeySequence.Undo)
    mw._act_undo.setEnabled(False)
    mw._act_redo = edit_m.addAction("↪ Redo", mw._redo, QKeySequence.Redo)
    mw._act_redo.setEnabled(False)
    edit_m.addSeparator()

    edit_m.addAction("Select All",       mw._select_all_rows,              QKeySequence.SelectAll)
    edit_m.addAction("Copy Selected",    mw._copy_selected,                QKeySequence.Copy)
    edit_m.addAction("Copy All",         mw._copy_all)
    edit_m.addAction("Paste Translation",mw._paste_translation,            QKeySequence.Paste)
    edit_m.addSeparator()
    edit_m.addAction("Apply Edit",       mw._apply_edit)
    edit_m.addAction("✏️ تعديل مباشر (Inline)", mw._start_inline_edit, QKeySequence("F2"))
    edit_m.addAction("Restore Original", mw._restore_original)
    edit_m.addAction("Clear Selected",   mw._clear_selected_translations,  QKeySequence.Delete)
    edit_m.addSeparator()
    edit_m.addAction("⏭ Skip Selected",   mw._skip_selected_rows,          QKeySequence("Ctrl+D"))
    edit_m.addAction("↩ Unskip Selected", mw._unskip_selected_rows,        QKeySequence("Ctrl+Shift+D"))
    edit_m.addSeparator()
    edit_m.addAction("Undo All",         mw._undo_translations)
    edit_m.addAction("⚡ Fill Duplicates", mw._fill_duplicates)
    edit_m.addSeparator()
    edit_m.addAction("🔍 Find && Replace…", mw._show_find_replace,         QKeySequence("Ctrl+H"))

    # Translation
    trans_m = mb.addMenu("Translation")
    trans_m.addAction("Start Translation",         mw._start_translation,       QKeySequence("F5"))
    trans_m.addAction("Translate Selected Rows",   mw._translate_selected_rows, QKeySequence("Ctrl+Shift+T"))
    trans_m.addAction("Translate This Entry",      mw._translate_selected)
    trans_m.addSeparator()
    trans_m.addAction("Pause / Resume",            mw._pause_translation)
    trans_m.addAction("Stop",                      mw._stop_translation,        QKeySequence("Escape"))
    trans_m.addSeparator()
    trans_m.addAction("🤖 AI Chat Translator…",   mw._show_ai_chat_translator)
    trans_m.addAction("🧠 سياق الترجمة والأسلوب…", mw._show_ai_context_dialog)

    # Tools
    tools_m = mb.addMenu("Tools")
    tools_m.addAction("🧹 الفرز والتخطي الذكي قبل الترجمة…", mw._show_smart_triage,
                      QKeySequence("Ctrl+Alt+F"))
    tools_m.addAction("ما لا يُترجم…",    mw._show_protection_manager)
    tools_m.addAction("📖 Glossary Manager…",        mw._show_glossary_manager)
    tools_m.addAction("✨ مستخرج مصطلحات اللعبة تلقائياً…", mw._show_glossary_extractor,
                      QKeySequence("Ctrl+Alt+E"))
    tools_m.addAction("📖 تصحيح بالقاموس (الكل)",   mw._apply_glossary_to_all)
    tools_m.addAction("املأ من القاموس (بلا ترجمة)…", mw._fill_from_glossary)
    tools_m.addAction("🧩 Pattern Manager…",          mw._show_pattern_manager)
    tools_m.addAction("🧩 معالج الأنماط…",  mw._manual_detect_pattern)
    tools_m.addSeparator()
    tools_m.addAction("🧠 Translation Memory — إحصائيات", mw._show_tm_stats)
    tools_m.addAction("🧠 ذاكرة الترجمة — تصدير TMX…",              mw._export_tm_tmx)
    tools_m.addAction("🧠 ذاكرة الترجمة — استيراد الترجمات الحالية",  mw._import_current_to_tm)
    tools_m.addAction("🔶 ذاكرة الترجمة — قبول كل المطابقات التقريبية",           mw._approve_all_fuzzy)
    tools_m.addSeparator()
    tools_m.addAction("🧹 Clean BiDi Chars",          mw._manual_clean_bidi)
    tools_m.addSeparator()
    tools_m.addSeparator()
    tools_m.addAction("🔎 مراجعة الترجمة…", mw._show_qa_check,
                      QKeySequence("Ctrl+Alt+Q"))
    tools_m.addAction("👁 معاينة كما في اللعبة…", mw._show_player_preview,
                      QKeySequence("Ctrl+Alt+P"))
    tools_m.addAction("🧠 مدير النماذج — ترجمة محلية بلا إنترنت…",
                      mw._show_model_manager)
    tools_m.addAction("🔍 عدسة اللعبة — ما يفلت من الترجمة…", mw._show_game_lens)
    tools_m.addAction("🎮 تجهيز العربية للعبة…", mw._show_game_arabic,
                      QKeySequence("Ctrl+Alt+L"))
    tools_m.addAction("🧭 مستكشف Pak (UE4/UE5)…", mw._show_pak_explorer)
    tools_m.addAction("📦 مستكشف Unity (AssetBundles)…", mw._show_unity_explorer)
    tools_m.addAction("🗄️ مستكشف الأرشيفات (Ren'Py / RPG Maker / Kirikiri / Wolf)…", mw._show_archive_explorer)

    tools_m.addSeparator()
    tools_m.addAction("🌙 Toggle Theme",        mw._toggle_theme)
    tools_m.addAction("Settings…",              mw._show_settings)

    # View
    view_m = mb.addMenu("View")
    mw.act_focus_mode = view_m.addAction("وضع التركيز — إخفاء اللوحات")
    mw.act_focus_mode.setShortcut(QKeySequence("F11"))
    mw.act_focus_mode.setCheckable(True)
    mw.act_focus_mode.triggered.connect(mw._set_focus_mode)

    # Help
    help_m = mb.addMenu("Help")
    help_m.addAction("Keyboard Shortcuts", mw._show_shortcuts)
    help_m.addAction("About",              mw._show_about)

    # حجز مراجع بايثون لأفعال القوائم — في PySide6 ≥6.11 تكون أفعال الإضافة
    # المختصرة (addAction بالنص/الدالة) مملوكة لبايثون، فإذا اجتاحها المجمّع
    # حُذف كائنها الأصلي وتعطّل تفعيل/تعطيل «تراجع/إعادة» (RuntimeError صامت).
    # findChildren فقط: لا نستدعي QAction.menu() — غلافه المؤقت يحذف القائمة
    # لدى shiboken في إصدارات 6.11/6.12 فيموت كل محتواها.
    from PySide6.QtGui import QAction as _QAction
    mw._menu_actions_keepalive = mb.findChildren(_QAction)

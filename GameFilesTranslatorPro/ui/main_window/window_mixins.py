#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
شرائح `MainWindow` المستخرجة — **نقل بنيوي بلا أي تغيير سلوك**.

`ui/main_window/window.py` كان 1187 سطراً و`MainWindow` وحدها فيها ~200 دالة،
فصعُب تتبّعها وصار الملف فوق حدّ المشروع (1000). هنا ثلاث مجموعات متجانسة:

  • `ShortcutsMixin`        — اختصارات لوحة المفاتيح وتنقّل التركيز.
  • `DialogLaunchersMixin`  — كل `_show_*` التي تفتح نوافذ الحوار.
  • `EntryActionsMixin`     — إجراءات على الأسطر: تراجع/إعادة، تجهيز العربية،
                              استيراد/تصدير التقدّم، الجرد (glossary) وQA.

الشيفرة منقولة حرفياً (نفس الأجسام والتعليقات)، والوراثة في `MainWindow`
تجعل كل `self.<method>` يعمل كما كان.
"""

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
النافذة الرئيسية — PySide6
BiDi حقيقي، بدون رموز خفية.

هذه الوحدة هي نقطة التركيب والتوافق فقط. تنفيذ الملفات والحفظ والترجمة
والتحرير والتنقل موجود في controllers/، وبناء الواجهة الكلاسيكية في views/.
تبقى دوال MainWindow القديمة بتواقيعها لتدعم ProMainWindow وsuper().
"""




from PySide6.QtWidgets import (
    QMessageBox,
)
from PySide6.QtCore import (
    Qt,
)






# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class ShortcutsMixin:
    """ShortcutsMixin — راجع توثيق الوحدة."""

    def _build_shortcuts(self):
        from PySide6.QtGui import QShortcut, QKeySequence
        self._SHORTCUTS = (
            ("Ctrl+O",       "Open File",                 self._open_file),
            ("Ctrl+S",       "Save",                      self._save_file),
            ("F5",           "Start Translation",         self._start_translation),
            ("Esc",          "Stop Translation",          self._stop_translation),
            ("Ctrl+Shift+T", "Translate Selected",        self._translate_selected_rows),
            ("Ctrl+Return",  "Apply Edit to Entry",       self._apply_edit),
            ("F11",          "Focus Mode — Hide Panels",  self._toggle_focus_mode),
            ("Ctrl+Down",    "Next Entry",                lambda: self._move_selection(1)),
            ("Ctrl+Up",      "Previous Entry",            lambda: self._move_selection(-1)),
            ("F3",           "Next Match / Entry",        lambda: self._f3_step(1)),
            ("Shift+F3",     "Previous Match / Entry",    lambda: self._f3_step(-1)),
            ("Ctrl+F",       "Focus Search",              self._focus_search),
            ("Ctrl+A",       "Select All Rows",           self._select_all_rows),
            ("Ctrl+C",       "Copy Selected",             self._copy_selected),
            ("Ctrl+V",       "Paste into Translation",    self._paste_translation),
            ("Delete",       "Clear Selected",            self._clear_selected_translations),
            ("Ctrl+D",       "Skip Selected",             self._skip_selected_rows),
            ("Ctrl+Shift+D", "Unskip Selected",           self._unskip_selected_rows),
            ("Ctrl+H",       "Find & Replace",            self._show_find_replace),
            ("Ctrl+K",       "Command Palette",           self._show_palette),
            ("Ctrl+Alt+Q",   "مراجعة الترجمة",     self._show_qa_check),
            ("Ctrl+Alt+F",   "الفرز والتخطي الذكي قبل الترجمة", self._show_smart_triage),
            ("Ctrl+Alt+E",   "مستخرج مصطلحات اللعبة تلقائياً",   self._show_glossary_extractor),
            ("Ctrl+Alt+P",   "معاينة كما في اللعبة",       self._show_player_preview),
            ("Ctrl+Alt+L",   "تجهيز العربية للعبة",        self._show_game_arabic),
            ("Ctrl+Alt+M",   "مدير النماذج (محلي)",          self._show_model_manager),
            ("Ctrl+Alt+U",   "معالج تحديث اللعبة",         self._open_game_update_wizard),
            ("Ctrl+Shift+O", "فتح مجلد (مشروع متعدد الملفات)", self._open_folder),
            ("Ctrl+Shift+F", "بحث واستبدال في كل ملفات المجلد", self._show_folder_search),
            ("Ctrl+Alt+N",   "الملف التالي غير المكتمل في المجلد", self._next_folder_incomplete_file),
        )
        for seq, _desc, slot in self._SHORTCUTS:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(slot)
        self._dedupe_menu_shortcuts()

    def _dedupe_menu_shortcuts(self):
        """
        نفس الاختصار مسجّل كـQShortcut وكاختصار عنصر قائمة ⇒ Qt يعتبره
        «Ambiguous shortcut overload» ولا ينفّذ أياً منهما (كان Ctrl+D وDelete
        وCtrl+H… لا تعمل إطلاقاً). نُبقي QShortcut ونعرض الاختصار في القائمة
        كنص فقط (العمود بعد \t) حتى لا يضيع التلميح.
        """
        if not getattr(self, "_SHORTCUTS", None):
            return
        from PySide6.QtGui import QKeySequence as _KS
        from PySide6.QtWidgets import QMenu as _QMenu
        taken = {_KS(seq).toString(_KS.PortableText) for seq, _d, _s in self._SHORTCUTS}

        def walk(menu):
            sub_titles = {s.title() for s in menu.findChildren(_QMenu, options=Qt.FindDirectChildrenOnly)}
            for act in menu.actions():
                if act.text() in sub_titles:
                    continue
                ks = act.shortcut()
                if ks.isEmpty():
                    continue
                key = ks.toString(_KS.PortableText)
                if key in taken and act.shortcutContext() != Qt.WidgetShortcut:
                    native = ks.toString(_KS.NativeText)
                    act.setShortcut(_KS())
                    if "\t" not in act.text():
                        act.setText(act.text() + "\t" + native)
        mb = self.menuBar()
        for menu in mb.findChildren(_QMenu):
            walk(menu)

    def _f3_step(self, delta):
        return self._navigation._f3_step(delta)

    def _move_selection(self, delta):
        return self._navigation._move_selection(delta)

    def _focus_search(self):
        return self._navigation._focus_search()

    def _show_shortcuts(self):
        # يُبنى النص من السجل نفسه ⇒ لا انزياح بين الوعد والسلوك أبداً
        lines = ["{}  —  {}".format(seq.ljust(14), desc)
                 for seq, desc, _slot in self._SHORTCUTS]
        QMessageBox.information(self, "اختصارات لوحة المفاتيح", "\n".join(lines))


class DialogLaunchersMixin:
    """DialogLaunchersMixin — راجع توثيق الوحدة."""

    def _show_find_replace(self):
        return self._tools._show_find_replace()

    def _show_protection_manager(self):
        return self._tools._show_protection_manager()

    def _show_smart_triage(self):
        return self._tools._show_smart_triage()

    def _show_tm_stats(self):
        return self._tools._show_tm_stats()

    def _export_tm_tmx(self):
        return self._tools._export_tm_tmx()

    def _show_glossary_manager(self):
        return self._tools._show_glossary_manager()

    def _show_glossary_extractor(self):
        return self._tools._show_glossary_extractor()

    def _show_settings(self, section=None):
        return self._tools._show_settings(section)

    # ── اختصارات لوحة المفاتيح ───────────────────────────────────
    # سجل واحد مصدره الحقيقة: الربط ونافذة العرض يُبنيان منه معاً،
    # فلا تعود النافذة تعد باختصارات غير مربوطة (كانت تعد بـ13 ولا يوجد إلا واحد).
    def _show_about(self):
        return self._tools._show_about()

    # ══════════════════════════════════════════════════════════════
    #  QA — فحص الجودة العربي
    # ══════════════════════════════════════════════════════════════

    def _show_qa_check(self):
        return self._tools._show_qa_check()

    def _show_game_arabic(self):
        return self._tools._show_game_arabic()

    def _show_player_preview(self):
        return self._tools._show_player_preview()

    def _show_model_manager(self):
        return self._tools._show_model_manager()

    def _show_game_lens(self):
        return self._tools._show_game_lens()

    def _show_ai_context_dialog(self):
        return self._translation._show_ai_context_dialog()

    def _show_ai_chat_translator(self):
        return self._translation._show_ai_chat_translator()

    def _show_pattern_manager(self):
        return self._transfer._show_pattern_manager()

    def _open_pattern_wizard(self, path: str, suggestions: list = None):
        return self._transfer._open_pattern_wizard(path, suggestions)

    def _manual_detect_pattern(self):
        return self._transfer._manual_detect_pattern()

    def _auto_detect_pattern(self, path, handler):
        # ── حماية من «عاصفة الحوارات» ────────────────────────────
        return self._transfer._auto_detect_pattern(path, handler)


class EntryActionsMixin:
    """EntryActionsMixin — راجع توثيق الوحدة."""

    def _game_arabic_options(self):
        return self._tools._game_arabic_options()

    def _game_arabic_apply(self, action, indices, opt=None) -> int:
        return self._tools._game_arabic_apply(action, indices, opt)

    def _game_arabic_selected(self, action):
        return self._tools._game_arabic_selected(action)

    def _add_game_arabic_actions(self, menu, indices):
        return self._tools._add_game_arabic_actions(menu, indices)

    def _game_arabic_on_save(self) -> int:
        return self._tools._game_arabic_on_save()

    def _export_progress(self):
        return self._progress._export_progress()

    def _import_progress(self, path=None):
        return self._progress._import_progress(path)

    def _jump_to_entry_index(self, entry_idx: int):
        return self._progress._jump_to_entry_index(entry_idx)

    def _show_source_changed_rows(self):
        return self._progress._show_source_changed_rows()

    # ══════════════════════════════════════════════════════════════
    #  PROVIDER
    # ══════════════════════════════════════════════════════════════

    def _push_undo(self, label=""):
        return self._editing._push_undo(label)

    def _undo(self):
        return self._editing._undo()

    def _redo(self):
        return self._editing._redo()

    def _update_undo_actions(self):
        return self._editing._update_undo_actions()

    def _undo_translations(self):
        return self._editing._undo_translations()

    ROW_H = 24                  # ارتفاع الصف الافتراضي (الاحترافية تتجاوزه)

    def _apply_table_wrap(self, on: bool, save: bool = True):
        return self._navigation._apply_table_wrap(on, save)

    def _toggle_key_column(self):
        return self._navigation._toggle_key_column()

    def _toggle_no_key_mode(self):
        return self._navigation._toggle_no_key_mode()

    def _toggle_protection(self):
        return self._navigation._toggle_protection()

    def _approve_all_fuzzy(self):
        return self._tools._approve_all_fuzzy()

    def _import_current_to_tm(self):
        return self._tools._import_current_to_tm()

    def _after_glossary_changed(self):
        return self._tools._after_glossary_changed()

    def _after_qa_rows_changed(self, rows):
        return self._tools._after_qa_rows_changed(rows)

    def _goto_entry_index(self, entry_idx):
        return self._tools._goto_entry_index(entry_idx)

    def _after_qa_changed(self):
        return self._tools._after_qa_changed()

    def _toggle_theme(self):
        """تبديل بين الوضع الداكن والفاتح (مع تحويل كل الألوان تلقائياً)"""
        self._light_theme_active = not getattr(self, "_light_theme_active", False)
        mode = "light" if self._light_theme_active else "dark"
        self._theme.apply(mode)
        self._toasts.mode = mode
        # بعد تحويل الألوان تتغيّر الخطوط/الحدود: أعِد القياس وإلا بقي النص مقصوصاً
        self._apply_clip_guard()
        self._fit_toolbar()
        self.config.set("theme", mode)
        self.config.save()
        self._update_char_counter()
        self._set_status("الوضع: " + ("فاتح" if self._light_theme_active else "داكن"))

    def _import_translation_txt(self):
        return self._transfer._import_translation_txt()

    def _import_translation_text(self, text, path=""):
        return self._transfer._import_translation_text(text, path)

    # ── سياق الترجمة لمزوّدي الذكاء الاصطناعي ───────────────────
    def _apply_ai_context(self):
        return self._translation._apply_ai_context()

    def _fill_from_glossary(self):
        return self._transfer._fill_from_glossary()

    def _apply_glossary_to_all(self):
        return self._transfer._apply_glossary_to_all()

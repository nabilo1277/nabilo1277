#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مزيج الإجراءات وذاكرة الترجمة لواجهة المحترف."""

from utils.errors import swallowed as _swallowed
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget, QMenu, QMessageBox
from utils import game_arabic as GA
from ui import pro_theme as T
from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
from translation_engine.translator import TranslationEngine
from ui.pro_common import NAV_ICON_COLORS, _ThemeState
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from ui.pro_actions_tm import ProTmMixin

class ProActionsMixin(ProTmMixin):
    """إجراءات الواجهة الاحترافية: قوائم السياق، المسارد، المزودون، ذاكرة الترجمة."""

    TM_PANEL_DEFAULT_H = 150

    def _save_progress(self, async_write: bool = False):
        ok = super()._save_progress(async_write=async_write)
        self._refresh_autosave_label()
        return ok

    def _mark_dirty(self):
        super()._mark_dirty()
        self._refresh_autosave_label()

    def _clear_dirty(self):
        super()._clear_dirty()
        self._refresh_autosave_label()

    def _update_fix_indicator(self):
        """شريحة «العربية للعبة: عند الحفظ» — تظهر فقط إن كان التجهيز التلقائي مفعّلاً."""
        try:
            from ui.game_arabic_dialog import load_settings
            on = bool(load_settings(self.config).get("auto_on_save"))
        except Exception:
            _swallowed()
            on = False
        self.lbl_fix_indicator.setObjectName("ChipAccent")
        self.lbl_fix_indicator.setStyleSheet("")
        self.lbl_fix_indicator.setText("تجهيز العربية: عند الحفظ" if on else "")
        self.lbl_fix_indicator.setToolTip("تُجهَّز الترجمات العربية للعبة عند الحفظ — Ctrl+Alt+L للضبط")
        self.lbl_fix_indicator.setVisible(on)
        self.lbl_fix_indicator.style().unpolish(self.lbl_fix_indicator)
        self.lbl_fix_indicator.style().polish(self.lbl_fix_indicator)

    @staticmethod
    def _n_lines(n, obj=False):
        """صيغة عربية صحيحة لعدد الأسطر (obj=True للمفعول به: «سطرين»)."""
        if n == 1:
            return "سطراً واحداً" if obj else "سطر واحد"
        if n == 2:
            return "سطرين" if obj else "سطران"
        if 3 <= n <= 10:
            return "{} أسطر".format(n)
        return "{:,} سطراً".format(n)

    @staticmethod
    def _ltr(text):
        """نقطة واحدة لتجهيز نص عناصر القائمة (Qt يحاذيها يساراً بجانب الأيقونة تلقائياً)."""
        return text

    def _glossary_obj(self):
        return getattr(getattr(self, "engine", None), "_glossary", None)

    def _build_table_context_menu(self, indices):
        """يبني قائمة الجدول (منفصلة عن العرض لتسهيل الاختبار)."""
        from ui.glossary_dialog import suggest_terms
        ic = self._menu_icon
        count = len(indices)
        ents = [self.entries[i] for i in indices if 0 <= i < len(self.entries)]
        menu = QMenu(self)
        menu.setObjectName("TableContextMenu")
        if count == 1:
            key = str(ents[0].get("key", "") or "")
            self._menu_header(menu, key if len(key) <= 42 else key[:40] + "…")
        elif count:
            self._menu_header(menu, "{} محددة".format(self._n_lines(count)))
        else:
            self._menu_header(menu, "لا يوجد سطر محدد")

        def add(icon, text, slot, shortcut="", key="text2", enabled=True, tip=""):
            a = menu.addAction(ic(icon, key) if icon else QIcon(),
                               self._ltr(text) + ("\t" + shortcut if shortcut else ""), slot)
            a.setEnabled(bool(enabled))
            if tip:
                a.setToolTip(tip)
            return a

        has_sel = count > 0
        multi = count > 1
        # ── الترجمة ──
        add("sparkles", "ترجمة " + self._n_lines(count, True) if multi else "ترجمة السطر", self._translate_selected_rows, "Ctrl+Shift+T",
            key="accent", enabled=has_sel)
        add("copy", "نسخ الأصل والترجمة", self._copy_selected, "Ctrl+C", enabled=has_sel)
        add("clipboard", "لصق في الترجمة", self._paste_translation, "Ctrl+V", enabled=count == 1,
            tip="يلصق محتوى الحافظة كترجمة للسطر المحدد")
        menu.addSeparator()

        # ── القاموس ──
        g = self._glossary_obj()
        if g is not None:
            existing = list(g.get_all().keys())
            cands = suggest_terms([e.get("value", "") for e in ents[:20]], existing, limit=6) if ents else []
            if cands:
                sub = menu.addMenu(ic("book", "warning"), self._ltr("إضافة إلى القاموس"))
                sub.setObjectName("GlossaryMenu")
                for c in cands:
                    sub.addAction(self._ltr("«{}»".format(c)), lambda _=False, w=c: self._add_to_glossary(w, indices=indices))
                sub.addSeparator()
                sub.addAction(ic("plus"), self._ltr("مصطلح آخر") + "\tCtrl+Alt+G", lambda: self._add_to_glossary("", indices=indices))
            else:
                add("book", "إضافة إلى القاموس", lambda: self._add_to_glossary("", indices=indices),
                    "Ctrl+Alt+G", key="warning")
        menu.addSeparator()

        # ── الأدوات ──
        add("scan-check", "مراجعة الترجمة", self._show_qa_check, "Ctrl+Alt+Q")
        add("eye", "معاينة كما في اللعبة", self._show_player_preview, "Ctrl+Alt+P")
        menu.addSeparator()

        # ── العربية للعبة (للألعاب التي لا تدعم العربية) ──
        states = [GA.entry_state(e) for e in ents]
        n_plain = states.count(GA.PLAIN)
        n_prep = states.count(GA.PREPARED) + states.count(GA.MIXED)
        add("gamepad", "تجهيز للعبة" + (" ({:,})".format(n_plain) if n_plain > 1 else ""),
            lambda: self._game_arabic_selected("prepare"), key="orange", enabled=n_plain > 0,
            tip="وصل الحروف وقلب الاتجاه وترتيب الأسطر للألعاب التي لا تدعم العربية")
        add("rotate-ccw", "إرجاع إلى عربي مقروء" + (" ({:,})".format(n_prep) if n_prep > 1 else ""),
            lambda: self._game_arabic_selected("revert"), enabled=n_prep > 0)
        add("", "تجهيز العربية للعبة…", self._show_game_arabic, "Ctrl+Alt+L")

        menu.addSeparator()

        # ── الحالة ──
        skipped = sum(1 for e in ents if e.get("status") in ("skip", "⏭️"))
        unskipped = count - skipped
        if unskipped > 0 or not has_sel:
            add("skip", "تخطّي " + self._n_lines(unskipped, True) if multi else "تخطّي السطر",
                self._skip_selected_rows, "Ctrl+D", enabled=has_sel,
                tip="لا يُترجم هذا السطر ويبقى كما هو في الملف")
        if skipped > 0:
            add("rotate-ccw", "إلغاء تخطّي " + self._n_lines(skipped, True) if multi else "إلغاء التخطّي",
                self._unskip_selected_rows, "Ctrl+Shift+D", tip="إعادة السطر إلى «غير مترجم»")
        has_tr = any((e.get("translated") or "").strip() for e in ents)
        add("trash", "مسح ترجمة " + self._n_lines(count, True) if multi else "مسح الترجمة", self._clear_selected_translations, "Delete",
            key="danger", enabled=has_tr)
        return menu

    def _show_context_menu(self, pos):
        indices = self._get_selected_entry_indices()
        menu = self._build_table_context_menu(indices)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _add_to_glossary(self, src="", tgt="", indices=None):
        """يفتح «إضافة إلى القاموس» — من الجدول أو من مربعي التحرير أو Ctrl+Alt+G."""
        from ui.glossary_dialog import AddTermDialog, suggest_terms
        g = self._glossary_obj()
        if g is None:
            QMessageBox.information(self, "القاموس", "نظام القاموس غير مهيّأ.")
            return None
        if indices is None:
            indices = self._get_selected_entry_indices() if self.entries else []
        ents = [self.entries[i] for i in indices if 0 <= i < len(self.entries)]
        cands = suggest_terms([e.get("value", "") for e in ents[:20]], list(g.get_all().keys()), limit=8)
        if src and src not in cands:
            cands = [src] + cands[:7]
        dlg = AddTermDialog(self, g, self.entries, src=src, tgt=tgt, candidates=cands,
                            row_pairs=[(e.get("value", ""), e.get("translated", "")) for e in ents])
        self._last_add_term_dialog = dlg
        try:
            if dlg.exec() and dlg.added:
                s, t, updated = dlg.added
                eng = getattr(self, "engine", None)
                if eng is not None and hasattr(eng, "clear_cache"):
                    eng.clear_cache()
                if dlg.applied:
                    for i in dlg.applied:
                        try:
                            self.entries_model.notify_row_changed(i)
                        except Exception:
                            _swallowed()
                    self._refresh_counter()
                    self._mark_dirty()
                    try:
                        self._update_undo_actions()
                    except Exception:
                        _swallowed()
                    try:
                        cur = self._get_selected_entry_idx()
                        if cur in dlg.applied:
                            self.txt_translated.setPlainText(self._to_edit(self.entries[cur]["translated"]))
                    except Exception:
                        _swallowed()
                msg = "{} «{}» ← {}".format("حُدِّث في القاموس:" if updated else "أُضيف إلى القاموس:", s, t)
                if dlg.applied:
                    msg += " — وصُحّح {}".format(self._n_lines(len(dlg.applied)))
                self._set_status(msg)
                self.toast(msg, "success")
        finally:
            self._last_add_term_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _editor_context_menu(self, editor, pos):
        """قائمة عربية لمربعي النص الأصلي/الترجمة + «إضافة التحديد إلى القاموس»."""
        ic = self._menu_icon
        menu = QMenu(editor)
        ro = editor.isReadOnly()
        cur = editor.textCursor()
        sel = cur.selectedText().replace("\u2029", " ").strip()
        doc = editor.document()

        def add(icon, text, slot, shortcut="", enabled=True, key="text2"):
            a = menu.addAction(ic(icon, key) if icon else QIcon(),
                               self._ltr(text) + ("\t" + shortcut if shortcut else ""), slot)
            a.setEnabled(bool(enabled))
            return a

        if not ro:
            add("undo", "تراجع", editor.undo, "Ctrl+Z", doc.isUndoAvailable())
            add("redo", "إعادة", editor.redo, "Ctrl+Y", doc.isRedoAvailable())
            menu.addSeparator()
            add(None, "قص", editor.cut, "Ctrl+X", bool(sel))
        add("copy", "نسخ", editor.copy, "Ctrl+C", bool(sel))
        if not ro:
            add("clipboard", "لصق", editor.paste, "Ctrl+V", editor.canPaste())
            add("trash", "حذف", lambda: editor.textCursor().removeSelectedText(), "", bool(sel))
        menu.addSeparator()
        add(None, "تحديد الكل", editor.selectAll, "Ctrl+A", not doc.isEmpty())
        if editor is self.txt_translated and self._locked_tags_on():
            from translation_engine import inline_tags as _IT
            miss = _IT.diff_tags(self.txt_original.toPlainText(), editor.toPlainText())[0]
            if _IT.find_tags(self.txt_original.toPlainText()):
                menu.addSeparator()
                nxt = miss[0] if miss else ""
                add("plus", "أدرج الرمز التالي " + nxt if nxt else "لا رموز ناقصة",
                    self._tag_lock.insert_next, "F9", bool(miss), key="violet")
                add(None, "أدرج كل الرموز الناقصة ({})".format(len(miss)),
                    self._tag_lock.insert_all_missing, "Ctrl+F9", bool(miss))
        if self._glossary_obj() is not None:
            menu.addSeparator()
            short = sel if len(sel) <= 28 else sel[:26] + "…"
            if editor is self.txt_original:
                label = "إضافة «{}» إلى القاموس".format(short) if sel else "إضافة إلى القاموس"
                add("book", label, lambda: self._add_to_glossary(sel), "Ctrl+Alt+G", key="warning")
            else:
                label = "إضافة «{}» كترجمة في القاموس".format(short) if sel else "إضافة إلى القاموس"
                add("book", label, lambda: self._add_to_glossary("", sel), "Ctrl+Alt+G", key="warning")
        return menu

    def _install_editor_menus(self):
        for ed in (self.txt_original, self.txt_translated):
            ed.setContextMenuPolicy(Qt.CustomContextMenu)
            ed.customContextMenuRequested.connect(
                lambda pos, e=ed: self._editor_context_menu(e, pos).exec(e.viewport().mapToGlobal(pos)))

    def _add_to_glossary_shortcut(self):
        """Ctrl+Alt+G: من تحديد في مربع الأصل إن وُجد، وإلا من الأسطر المحددة."""
        sel = ""
        try:
            if self.txt_original.hasFocus() or self.txt_original.textCursor().hasSelection():
                sel = self.txt_original.textCursor().selectedText().replace("\u2029", " ").strip()
        except Exception:
            _swallowed()
        self._add_to_glossary(sel)

    def _apply_pro_theme(self, mode):
        mode = "light" if mode == "light" else "dark"
        self._ui_mode = mode
        _ThemeState.mode = mode
        if hasattr(self, "_theme"):
            self._theme.mode = mode
        self._light_theme_active = (mode == "light")
        icon_dir = write_svg_files(T.tok(mode))
        self.setStyleSheet(T.build_pro_qss(mode, icon_dir))
        for w, name, key, size in list(self._themed_icons):
            try:
                w.setIcon(_icon(name, T.tok(mode)[key], size, disabled_color=T.tok(mode)["text3"]))
            except RuntimeError:
                pass
        if hasattr(self, "_search_icon"):
            self._search_icon.setPixmap(_pixmap("search", T.tok(mode)["text3"], 15))
        for d in (getattr(self, "_key_delegate", None),
                  getattr(self, "_syntax_delegate", None),
                  getattr(self, "_inline_delegate", None)):
            if d is not None and hasattr(d, "set_mode"):
                d.set_mode(mode)
        for hl in (getattr(self, "_orig_highlighter", None), getattr(self, "_trans_highlighter", None)):
            if hl is not None and hasattr(hl, "set_mode"):
                hl.set_mode(mode)
        if hasattr(self, "_nav_theme"):
            self._nav_theme.icon_name = "sun" if mode == "dark" else "moon"
            self._nav_theme.icon_key = NAV_ICON_COLORS["theme_dark" if mode == "dark" else "theme_light"]
            self._nav_theme._text = "الوضع الفاتح" if mode == "dark" else "الوضع الداكن"
            self._nav_theme.setToolTip(self._nav_theme._text)
        if hasattr(self, "_toasts"):
            if hasattr(self._toasts, "set_mode"):
                self._toasts.set_mode(mode)
            else:
                self._toasts.mode = mode
        if getattr(self, "tm_panel", None) is not None:
            self.tm_panel.set_mode(mode)
        if getattr(self, "folder_panel", None) is not None:
            self.folder_panel.set_mode(mode)
        if hasattr(self, "_start_glow"):
            self._start_glow.refresh(pulse=False)
        self._build_menubar()          # أيقونات القوائم بلون الثيم الجديد
        self._dedupe_menu_shortcuts()
        try:
            self._update_undo_actions()
        except Exception:
            _swallowed()
        for w in self.findChildren(QWidget):
            QWidget.update(w)          # عروض العناصر تحجب update() بلا وسائط في بعض إصدارات PySide6
        self._update_char_counter()

    def _show_find_replace(self):
        if not self.entries:
            self._toast_or_status("افتح ملفاً أولاً.")
            return
        from ui.find_replace_dialog import FindReplaceProDialog
        dlg = getattr(self, "_find_dialog", None)
        if dlg is None:
            dlg = FindReplaceProDialog(self)
            self._find_dialog = dlg
        prefill = ""
        for ed in (getattr(self, "txt_translated", None), getattr(self, "txt_original", None)):
            try:
                if ed is not None and ed.textCursor().hasSelection():
                    prefill = ed.textCursor().selectedText()
                    break
            except Exception:
                _swallowed()
        dlg.activate(prefill)

    def _show_ai_chat_translator(self):
        if not self.entries:
            self._toast_or_status("افتح ملفاً أولاً.")
            return
        from ui.chat_translator_dialog import ChatTranslatorDialog
        dlg = getattr(self, "_chat_dialog", None)
        try:
            if dlg is not None:
                dlg.isVisible()
        except RuntimeError:
            dlg = None
        if dlg is None:
            dlg = ChatTranslatorDialog(self)
            self._chat_dialog = dlg
        dlg.activate()
        return dlg

    def _f3_step(self, delta):
        dlg = getattr(self, "_find_dialog", None)
        try:
            active = dlg is not None and bool(dlg.cmb_find.currentText())
        except RuntimeError:
            active = False
        if not active:
            super()._f3_step(delta)
            return
        if dlg._entries_ref is not self.entries:
            dlg.run_search()
        dlg.step(delta)

    def _toast_or_status(self, msg):
        try:
            self._set_status(msg)
        except Exception:
            _swallowed()

    def _current_provider_id(self) -> str:
        try:
            return TranslationEngine.PROVIDERS.get(self.cmb_provider.currentText(), "google")
        except Exception:
            _swallowed()
            return "google"

    def _refresh_provider_items(self):
        """أيقونة وحالة لكل مزوّد في القائمة: مفتاح محفوظ ✓ / بلا مفتاح / محلي / مجاني."""
        cmb = getattr(self, "cmb_provider", None)
        if cmb is None:
            return
        try:
            from translation_engine import provider_registry as R
            from utils.provider_settings import readiness
        except Exception:
            _swallowed()
            return
        for i in range(cmb.count()):
            spec = R.BY_LABEL.get(cmb.itemText(i))
            if spec is None:
                continue
            ok, why = readiness(spec.id)
            if spec.group == R.FREE:
                ic, key, tip = "globe", "text3", "مجاني — لا يحتاج مفتاحاً"
            elif spec.group == R.LOCAL:
                ic, key = "server", ("text3" if ok else "warning")
                tip = "يعمل على جهازك" if ok else why
            else:
                ic, key = "key", ("success" if ok else "text3")
                tip = "مفتاح محفوظ — جاهز" if ok else why
            try:
                cmb.setItemIcon(i, _icon(ic, _ThemeState.t(key), 14))
                cmb.setItemData(i, tip, Qt.ToolTipRole)
            except Exception:
                _swallowed()
        pid = self._current_provider_id()
        ok, why = readiness(pid)
        cmb.setToolTip("مزوّد الترجمة" + ("" if ok else " — ⚠ " + why))

    def _use_provider_label(self, label: str):
        if self.cmb_provider.findText(label) >= 0:
            self.cmb_provider.setCurrentText(label)
            self._set_status("المزوّد: " + label)

    def _show_providers(self, focus_pid: str = ""):
        from ui.providers_dialog import ProvidersDialog
        dlg = ProvidersDialog(self, self.config, self.cmb_provider.currentText(),
                              focus_pid or self._current_provider_id())
        dlg.use_requested.connect(self._use_provider_label)
        dlg.saved.connect(self._refresh_provider_items)
        self._providers_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._providers_dialog = None
            _dispose_dialog(dlg)
        self._refresh_provider_items()

    def _on_provider_changed(self, name):
        super()._on_provider_changed(name)
        self._refresh_provider_items()

    def _provider_ready_or_ask(self) -> bool:
        """فحص محلي قبل الترجمة: المزوّد المختار يحتاج مفتاحاً/نموذجاً ناقصاً؟

        المحلي (NLLB / Argos) يُفحص أيضاً — وإلا صارت الترجمة خانات ❌ صامتة
        بلا سبب مفهوم. لكل حالة زرّ إجراء ينقل المستخدم إلى المكان الصحيح.
        """
        try:
            from utils.provider_settings import readiness
        except Exception:
            _swallowed()
            return True
        pid = self._current_provider_id()
        try:
            src = TranslationEngine.get_language_code(self.cmb_source.currentText())
            tgt = TranslationEngine.get_language_code(self.cmb_target.currentText())
        except Exception:
            _swallowed()
            src, tgt = None, None
        ok, why = readiness(pid, src, tgt)
        if ok:
            return True
        if pid in ("argos_local", "nllb_local"):
            title = "حزم Argos" if pid == "argos_local" else "النموذج المحلي"
            first = "افتح حزم Argos" if pid == "argos_local" else "افتح مدير النماذج"
            r = self._ask(title, why + "\n\nتريد فتح النافذة الآن؟", [first, "إلغاء"], 0)
            if r == 0:
                if pid == "argos_local":
                    self._show_argos_manager()
                else:
                    self._show_model_manager()
            return False
        r = self._ask("المزوّد غير جاهز",
                      why + "\n\nأضِف المفتاح من «المزوّدون ومفاتيح API» ثم أعد المحاولة.",
                      ["افتح المزوّدين ومفاتيح API", "إلغاء"], 0)
        if r == 0:
            self._show_providers(pid)
        return False

    def _show_argos_manager(self):
        """مدير النماذج ← «حزم Argos» مباشرةً (زر الإجراء في فحص ما قبل الترجمة)."""
        try:
            from ui.model_manager_dialog import ModelManagerDialog
        except Exception as exc:                          # noqa: BLE001
            QMessageBox.critical(self, "حزم Argos", "تعذّر فتح النافذة:\n{}".format(exc))
            return None
        dlg = ModelManagerDialog(self, self.config)
        self._model_manager_dialog = dlg
        dlg.show()
        try:
            return dlg._show_argos()
        except Exception:                                  # noqa: BLE001
            _swallowed()
            return dlg

    def _start_translation(self):
        if self.entries and not self.is_translating and not self._provider_ready_or_ask():
            return
        super()._start_translation()

    def _toggle_theme(self):
        mode = "dark" if self._ui_mode == "light" else "light"
        self._apply_pro_theme(mode)
        self._refresh_provider_items()
        self.config.set("theme", mode)
        self.config.save()
        self._set_status("الوضع: " + ("فاتح" if mode == "light" else "داكن"))

    def _update_welcome(self, *_):
        if not hasattr(self, "_stack"):
            return
        has_work = bool(self.entries) or bool(self.current_file) or self.entries_model.rowCount() > 0
        self._stack.setCurrentIndex(1 if has_work else 0)

    def _fit_toolbar(self):
        """تكيّف مع عرض النافذة: نطوي الشريط الجانبي ونخفي الثانوي قبل أن يزدحم الشريط."""
        if not hasattr(self, "_topbar"):
            return
        w = self.width()
        auto = w < 1180
        if auto and not self._sidebar_collapsed:
            self._set_sidebar_collapsed(True, save=False)
            self._auto_collapsed = True
        elif not auto and getattr(self, "_auto_collapsed", False):
            self._auto_collapsed = False
            self._set_sidebar_collapsed(bool(self.config.get("pro_sidebar_collapsed", False)), save=False)
        side = self.SIDEBAR_W_COLLAPSED if self._sidebar_collapsed else self.SIDEBAR_W
        avail = w - side                      # عرض مساحة العمل الفعلي
        self._chips_host.setVisible(bool(self.current_file) and avail >= 1020)
        self.btn_open.setText("فتح" if avail >= 980 else "")
        self.btn_open.setMinimumWidth(68 if avail >= 980 else 36)
        self.btn_translate.setText(
            "" if avail < 860 else ("جارٍ الترجمة…" if self.is_translating else "ابدأ الترجمة"))
        self.btn_translate.setMinimumWidth(40 if avail < 860 else 124)
        extra_w = 0
        if getattr(self, "folder_panel", None) is not None and not self.folder_panel.isHidden():
            extra_w += max(210, self.folder_panel.width())
        if getattr(self, "bundle_panel", None) is not None and not self.bundle_panel.isHidden():
            extra_w += max(200, self.bundle_panel.width())
        narrow = (avail - extra_w) < 1100
        self.btn_translate_sel.setText("" if narrow else "ترجمة المحدد")
        self.btn_fill_glossary.setText("" if narrow else "من القاموس")
        self.btn_skip_menu.setToolButtonStyle(Qt.ToolButtonIconOnly if narrow else Qt.ToolButtonTextBesideIcon)
        self.btn_view_menu.setToolButtonStyle(Qt.ToolButtonIconOnly if narrow else Qt.ToolButtonTextBesideIcon)
        self.btn_skip_menu.setMinimumWidth(34 if narrow else 74)
        self.btn_view_menu.setMinimumWidth(34 if narrow else 68)

    def _update_char_counter(self):
        if not hasattr(self, "lbl_chars"):
            return
        o = len(self.txt_original.toPlainText())
        t = len(self.txt_translated.toPlainText())
        if not o and not t:
            self.lbl_chars.setText("")
            return
        tk = T.tok(self._ui_mode)
        ratio = (t / o) if o else 0
        color = tk["success"] if 0 < ratio <= 1.3 else (tk["warning"] if ratio <= 1.8 else tk["danger"])
        if not t:
            color = tk["text3"]
        self.lbl_chars.setText(
            f"<span style='color:{tk['text3']}'>الأصل {o}</span> &nbsp;·&nbsp; "
            f"<span style='color:{color}'><b>الترجمة {t}</b></span>"
            + (f" &nbsp;<span style='color:{color}'>({ratio:.0%})</span>" if o and t else ""))

    def _locked_tags_on(self):
        lock = getattr(self, "_tag_lock", None)
        return bool(lock is not None and lock.enabled)

    def _set_locked_tags(self, on):
        on = bool(on)
        for w in (getattr(self, "chk_locked_tags", None), getattr(self, "act_locked_tags", None)):
            if w is not None and w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        if getattr(self, "_tag_lock", None) is not None:
            self._tag_lock.set_enabled(on)
        if self.config.get("locked_tags", True) != on:
            self.config.set("locked_tags", on)
            try:
                self.config.save()
            except Exception:
                _swallowed()
        self._update_tag_hint()

    def _update_tag_hint(self):
        lbl = getattr(self, "lbl_tag_hint", None)
        if lbl is None:
            return
        on = self._locked_tags_on()
        src, tgt = self.txt_original.toPlainText(), self.txt_translated.toPlainText()
        from translation_engine import inline_tags as _IT
        missing, extra = _IT.diff_tags(src, tgt) if on else ([], [])
        self._orig_highlighter.set_chips(on, missing if tgt.strip() else ())
        self._trans_highlighter.set_chips(on)
        n_src = len(_IT.find_tags(src)) if on else 0
        if not on or (not n_src and not extra):
            lbl.setVisible(False)
            return
        tk = T.tok(self._ui_mode)
        # كل رمز معزول اتجاهياً (LRI…PDI) حتى لا يتبعثر ترتيبه وسط الجملة العربية
        esc = lambda xs: "&nbsp;&nbsp;".join(
            "\u2066" + x.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") + "\u2069"
            for x in xs)
        if not tgt.strip():
            nr = ("رمز واحد" if n_src == 1 else "رمزان" if n_src == 2
                  else f"{n_src} رموز" if n_src <= 10 else f"{n_src} رمزاً")
            html = (f"<span style='color:{tk['text3']}'>في الأصل {nr} — "
                    f"F9 يُدرج التالي، أو انقر مرتين على الرمز في النص الأصلي</span>")
        elif not missing and not extra:
            html = f"<span style='color:{tk['success']}'>✓ الرموز سليمة ({n_src})</span>"
        else:
            parts = []
            if missing:
                parts.append(f"<b>ينقص {len(missing)}:</b>&nbsp; {esc(missing)}")
            if extra:
                parts.append(f"<b>زائد {len(extra)}:</b>&nbsp; {esc(extra)}")
            tail = " &nbsp;—&nbsp; اضغط \u2066F9\u2069 لإدراج التالي" if missing else ""
            html = f"<span style='color:{tk['warning']}'>" + " &nbsp;·&nbsp; ".join(parts) + tail + "</span>"
        lbl.setText("<p dir='rtl' align='right' style='margin:0'>" + html + "</p>")
        lbl.setVisible(True)

    def _apply_edit(self):
        """قبل التطبيق: إن نقص رمز أو زاد — نبّه واعرض الإدراج التلقائي."""
        if self._locked_tags_on() and self._get_selected_entry_idx() is not None:
            from translation_engine import inline_tags as _IT
            src, tgt = self.txt_original.toPlainText(), self.txt_translated.toPlainText()
            if tgt.strip():
                missing, extra = _IT.diff_tags(src, tgt)
                if missing or extra:
                    lines = []
                    if missing:
                        lines.append("رموز ناقصة: " + "  ".join(missing))
                    if extra:
                        lines.append("رموز زائدة (ليست في الأصل): " + "  ".join(extra))
                    text = ("هذه الترجمة لا تطابق رموز النص الأصلي:\n\n" + "\n".join(lines)
                            + "\n\nرمز ناقص أو زائد قد يُظهر النص خطأً في اللعبة أو يعطّلها.")
                    buttons = (["أدرج الناقص وطبّق", "طبّق كما هي", "رجوع"] if missing
                               else ["طبّق كما هي", "رجوع"])
                    choice = self._ask("رموز مقفلة", text, buttons, default=0,
                                       icon=QMessageBox.Warning)
                    if missing and choice == 0:
                        self._tag_lock.insert_all_missing()
                    elif buttons[choice if choice >= 0 else -1] != "طبّق كما هي":
                        self.txt_translated.setFocus()
                        return
        idx = self._get_selected_entry_idx()          # قبل super: الأصل ينتقل للسطر التالي
        super()._apply_edit()
        self._propagate_repetitions(idx)
        self._tm_learn(idx)

    def _on_inline_committed(self, entry_idx, new_text):
        super()._on_inline_committed(entry_idx, new_text)
        has_text = bool((new_text or "").strip())
        if has_text:
            self._propagate_repetitions(entry_idx)
            self._tm_learn(entry_idx)
        if not self._locked_tags_on() or not has_text:
            return
        try:
            from translation_engine import inline_tags as _IT
            src = self.entries[entry_idx].get("value", "")
            missing, extra = _IT.diff_tags(src, new_text)
        except Exception:
            _swallowed()
            return
        if missing or extra:
            bits = (["ينقص " + " ".join(missing)] if missing else []) + \
                   (["زائد " + " ".join(extra)] if extra else [])
            self._set_status("⚠️ السطر {:,}: الرموز لا تطابق الأصل — {}".format(
                entry_idx + 1, " · ".join(bits)))

    def _auto_propagate_on(self):
        return bool(self.config.get("auto_propagate", True))

    def _set_auto_propagate(self, on):
        on = bool(on)
        act = getattr(self, "act_auto_propagate", None)
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
        if self.config.get("auto_propagate", True) != on:
            self.config.set("auto_propagate", on)
            try:
                self.config.save()
            except Exception:
                _swallowed()
        self._set_status("↻ نشر الترجمة إلى التكرارات: " + ("مفعّل" if on else "متوقّف"))

    def _repetition_index(self):
        from utils import analysis as _AN
        ri = getattr(self, "_rep_index", None)
        if ri is None or not ri.valid_for(self.entries):
            ri = _AN.RepetitionIndex(self.entries)
            self._rep_index = ri
        return ri

    def _propagate_repetitions(self, idx):
        """بعد تطبيق ترجمة سطر: انسخها إلى تكراراته غير المترجمة — ضمن نفس خطوة التراجع."""
        if not self._auto_propagate_on() or idx is None or not (0 <= idx < len(self.entries)):
            return []
        if self.entries[idx].get("status") != "edited":
            return []
        from utils import analysis as _AN
        try:
            changed = _AN.propagate(self.entries, idx, index=self._repetition_index())
        except Exception:
            _swallowed()
            return []
        if not changed:
            return []
        for j in changed:
            self.entries_model.notify_row_changed(j)
        self._refresh_counter(changed)
        self._mark_dirty()
        n = len(changed)
        what = "تكرار واحد" if n == 1 else "تكرارين" if n == 2 else "{:,} تكرارات".format(n) \
            if n <= 10 else "{:,} تكراراً".format(n)
        self._set_status("↻ نُشرت الترجمة إلى {} — Ctrl+Z للتراجع".format(what))
        return changed

    def _update_rep_chip(self, idx):
        lbl = getattr(self, "_lbl_rep", None)
        if lbl is None:
            return
        n = 0
        if idx is not None and 0 <= idx < len(self.entries):
            try:
                n = self._repetition_index().count(idx)
            except Exception:
                _swallowed()
                n = 0
        if n > 1:
            lbl.setText("يتكرر ×{:,}".format(n))
            lbl.setToolTip("هذا النص الأصلي موجود في {:,} أسطر. {}".format(
                n, "عند التطبيق تُنشر الترجمة إلى التكرارات غير المترجمة."
                if self._auto_propagate_on() else "النشر التلقائي متوقّف (قائمة تحرير)."))
        lbl.setVisible(n > 1)

    def _show_protection_manager(self):
        super()._show_protection_manager()
        from translation_engine import inline_tags as _IT
        _IT.load_custom_from_protector()            # أنماط المستخدم الجديدة تصبح رموزاً مقفلة
        self._orig_highlighter.rehighlight()
        self._trans_highlighter.rehighlight()
        self._update_tag_hint()

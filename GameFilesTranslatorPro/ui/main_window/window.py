#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
النافذة الرئيسية — PySide6
BiDi حقيقي، بدون رموز خفية.

هذه الوحدة هي نقطة التركيب والتوافق فقط. تنفيذ الملفات والحفظ والترجمة
والتحرير والتنقل موجود في controllers/، وبناء الواجهة الكلاسيكية في views/.
تبقى دوال MainWindow القديمة بتواقيعها لتدعم ProMainWindow وsuper().
"""

from utils.errors import swallowed as _swallowed

import weakref


from _version import __version__ as _APP_VERSION, __app_name__ as _APP_NAME
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QPushButton, QToolBar, QMessageBox,
)
from PySide6.QtCore import (
    Qt, QTimer,
)


from ui.modern import (
    ThemeManager, ToastManager, HoverGlow, WelcomeOverlay,
    DropOverlay, PulseDot, CommandPalette
)
from ui.qt_lifecycle import (
    dispose_dialog as _dispose_dialog,
    dispose_window_dialogs as _dispose_window_dialogs,
    install_app_shutdown_hooks as _install_shutdown_hooks,
    remove_window_app_filters as _remove_window_app_filters,
    stop_window_worker_thread as _stop_window_worker_thread,
)



from translation_engine.translator import TranslationEngine
from utils.config import ConfigManager
from utils.logger import AppLogger
from utils.safe_save import SafeSaveManager
from utils.progress_store import ProgressStore

# ── ثيم داكن (QSS) ────────────────────────────────────────────────

from .styles import DARK_STYLE
from .model import EntriesModel
from .controllers.transfer import TransferController
from .controllers.tools import ToolsController
from .controllers.navigation import NavigationController
from .controllers.editing import EditingController
from .controllers.progress import ProgressController
from .controllers.translation import TranslationController
from .controllers.projects import ProjectController
from .controllers.files import FileController
from .controllers.save import SaveController
from .controllers.focus import FocusModeController
from .views import chrome as _chrome_views
from .views import workspace as _workspace_views
from .views import search as _search_views
from .views import toolbar as _toolbar_views


from .window_mixins import DialogLaunchersMixin, EntryActionsMixin, ShortcutsMixin


class MainWindow(ShortcutsMixin, DialogLaunchersMixin, EntryActionsMixin, QMainWindow):

    _BIDI_CHARS = (
        '\u200F', '\u200E', '\u202B', '\u202A', '\u202C',
        '\u202D', '\u202E', '\u2066', '\u2067', '\u2068',
        '\u2069', '\u200B', '\uFEFF', '\u061C', '\u200C',
        '\u200D', '\u2028', '\u2029',
    )

    # regex أسرع من حلقة replace × 18
    _BIDI_RE = __import__('re').compile(
        r'[\u200F\u200E\u202B\u202A\u202C\u202D\u202E'
        r'\u2066\u2067\u2068\u2069\u200B\uFEFF\u061C'
        r'\u200C\u200D\u2028\u2029]'
    )

    def __init__(self, config: ConfigManager, logger: AppLogger):
        super().__init__()
        _install_shutdown_hooks()
        self._shutting_down = False
        self._transfer = TransferController(self)
        self._tools = ToolsController(self)
        self._navigation = NavigationController(self)
        self._editing = EditingController(self)
        self._progress = ProgressController(self)
        self._translation = TranslationController(self)
        self._projects = ProjectController(self)
        self._files = FileController(self)
        self._save = SaveController(self)
        self._focus = FocusModeController(self)
        self.config  = config
        self.logger  = logger
        self.safe_save = SafeSaveManager(backup=True, keep_backup_count=5)
        self.engine  = TranslationEngine()

        # مفاتيح API (مخزن مشفّر خارج config.json) + نماذج وعناوين كل المزوّدين.
        # يرحّل chatgpt_key/gemini_key القديمة من config.json تلقائياً.
        try:
            from utils.provider_settings import load_into_engine
            load_into_engine(self.config)
        except Exception as _exc:
            try:
                self.logger.warning("تعذّر تحميل مفاتيح المزوّدين: {}".format(_exc))
            except Exception:
                _swallowed()
            saved_cg = self.config.get("chatgpt_key", "")
            saved_gm = self.config.get("gemini_key",  "")
            if saved_cg: TranslationEngine.set_api_key("chatgpt", saved_cg)
            if saved_gm: TranslationEngine.set_api_key("gemini",  saved_gm)
        saved_lm_url   = self.config.get("lm_studio_url",   "")
        saved_lm_model = self.config.get("lm_studio_model", "")
        if saved_lm_url:   TranslationEngine.set_lm_studio_url(saved_lm_url)
        if saved_lm_model: TranslationEngine.set_lm_studio_model(saved_lm_model)
        saved_nllb = self.config.get("nllb_model", "")
        if saved_nllb: TranslationEngine.set_nllb_model(saved_nllb)
        # السرعة · حجم الدفعة · الذاكرة التقريبية (+ ترحيل إعدادات الإصدارات القديمة)
        from utils import app_settings as _AS
        try:
            if _AS.migrate(self.config):
                self.config.save()
        except Exception:
            _swallowed()
        _AS.apply_to_engine(self.config, self.engine)

        self.current_file    = ""
        self.current_handler = None
        self.entries         = []
        self.all_rows        = []
        self.is_translating  = False
        self._translation_range = (0, 0)
        self._worker_thread  = None
        self._current_filter = "all"
        self._progress_store = ProgressStore()
        self._progress_identity = None
        self._loaded_progress_path = None
        self._pending_translation_rows = set()
        self._translation_ui_timer = QTimer(self)
        self._translation_ui_timer.setSingleShot(True)
        self._translation_ui_timer.setInterval(80)
        self._translation_ui_timer.timeout.connect(self._flush_translation_ui)

        # ── Undo / Redo Stack ─────────────────────────────────────
        self._undo_stack = []   # قائمة snapshots السابقة
        self._redo_stack = []   # قائمة snapshots للإعادة
        self._UNDO_LIMIT = 50   # أقصى عدد خطوات

        # ── Virtual Table Model ───────────────────────────────────
        self.entries_model = EntriesModel(self)

        # ── Debounce timer للبحث (300ms) ──
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._search_entries)

        # ── Auto-Save كل 30 ثانية ─────────────────────────────────
        self._dirty        = False   # هل يوجد تغييرات غير محفوظة؟
        self._last_progress_save = None   # time.time() لآخر حفظ تلقائي ناجح (لمؤشر شريط الحالة)
        self._auto_save_timer = QTimer(self)
        self._auto_save_timer.setInterval(30_000)   # 30 ثانية
        self._auto_save_timer.timeout.connect(self._auto_save)
        self._auto_save_timer.start()

        self._base_title = "{} {}".format(_APP_NAME, _APP_VERSION)
        self.setWindowTitle(self._base_title)
        self._apply_app_icon()
        self._offer_crash_recovery()
        self.setStyleSheet(DARK_STYLE)

        self._build_ui()
        # ← حمّل batch_size المحفوظ في spn_batch
        saved_batch = self.config.get("batch_size", 50)
        if hasattr(self, "spn_batch"):
            self.spn_batch.blockSignals(True)
            self.spn_batch.setValue(saved_batch)
            self.spn_batch.blockSignals(False)
        self._build_menubar()
        self._build_statusbar()
        self._update_fix_indicator()
        # ← تطبيق provider المحفوظ على محرك الترجمة
        saved_provider = self.config.get("provider", "Google Translate")
        if saved_provider in TranslationEngine.PROVIDERS:
            self.cmb_provider.setCurrentText(saved_provider)
        self._on_provider_changed(self.cmb_provider.currentText())
        self._modernize()
        self._install_error_notifier()

    def _install_error_notifier(self):
        """فشل حفظ بيانات المستخدم / ملف تالف (utils/errors) ⇒ إشعار أحمر في هذه النافذة.
        يعمل من أي خيط: الإشارة تُسلَّم في خيط الواجهة (QueuedConnection)."""
        from PySide6.QtCore import QObject, Signal

        class _Bridge(QObject):
            message = Signal(str)

        bridge = _Bridge(self)
        bridge.message.connect(lambda text: self.toast(text, "error", 9000), Qt.QueuedConnection)
        self._error_bridge = bridge

        def notify(text, _b=bridge):
            try:
                _b.message.emit(text)
            except RuntimeError:                 # النافذة أُغلقت وحُذفت
                from utils import errors as _e
                _e.set_notifier(None)

        from utils import errors
        errors.set_notifier(notify)

    # ══════════════════════════════════════════════════════════════
    #  MODERN UI LAYER (ثيم + حركة + إشعارات)
    # ══════════════════════════════════════════════════════════════

    def _modernize(self):
        """يفعّل كل التحسينات التفاعلية فوق الواجهة الأصلية."""
        self.setAcceptDrops(True)
        self._theme = ThemeManager(self, DARK_STYLE)
        self._toasts = ToastManager(self)
        self._glow = HoverGlow(self)
        self._glow.attach_all(self)
        # لا تدع نصوص أزرار الشريط تُقصّ عند ضيق المساحة
        for b in self.findChildren(QToolBar)[0].findChildren(QPushButton):
            if len(b.text()) > 1 and b.maximumWidth() > 100:
                b.setMinimumWidth(b.sizeHint().width() + 12)
        self._drop_overlay = DropOverlay(self)

        # شاشة الترحيب فوق الجدول
        self._welcome = WelcomeOverlay(self.table, self._open_file, self._open_folder)
        for sig in (self.entries_model.modelReset, self.entries_model.layoutChanged,
                    self.entries_model.rowsInserted):
            sig.connect(self._update_welcome)

        # مؤشر النبض في شريط الحالة
        self._pulse = PulseDot()
        self.statusBar().insertWidget(0, self._pulse)

        # عدّاد أحرف الترجمة مقابل الأصل
        self.txt_translated.textChanged.connect(self._update_char_counter)
        self.txt_original.textChanged.connect(self._update_char_counter)
        self.txt_translated.textChanged.connect(self._enforce_ltr_translation)
        self.txt_original.textChanged.connect(self._enforce_ltr_translation)

        # لوحة الأوامر
        self._build_shortcuts()

        # تطبيق الثيم المحفوظ
        mode = "light" if self.config.get("theme", "dark") == "light" else "dark"
        self._light_theme_active = (mode == "light")
        self._theme.apply(mode)
        self._toasts.mode = mode
        self._update_welcome()

        # ظهور تدريجي للنافذة عند التشغيل
        from PySide6.QtCore import QPropertyAnimation
        self.setWindowOpacity(0.0)
        self._fade_in = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_in.setDuration(350)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        _self_ref = weakref.ref(self)

        def _start_fade():
            w = _self_ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                anim = getattr(w, "_fade_in", None)
                if anim is not None:
                    anim.start()
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(0, _start_fade)

    def _update_welcome(self, *_):
        if hasattr(self, "_welcome"):
            empty = not self.entries and self.entries_model.rowCount() == 0
            self._welcome.setVisible(empty)
            if empty:
                self._welcome.raise_()

    def _update_char_counter(self):
        if not hasattr(self, "lbl_chars"):
            return
        o = len(self.txt_original.toPlainText())
        t = len(self.txt_translated.toPlainText())
        if not o and not t:
            self.lbl_chars.setText("")
            return
        ratio = (t / o) if o else 0
        color = "#34d399" if 0 < ratio <= 1.3 else ("#fbbf24" if ratio <= 1.8 else "#f87171")
        if not t:
            color = "#7b869c"
        self.lbl_chars.setText(
            f"<span style='color:#7b869c'>الأصل {o}</span> &nbsp;·&nbsp; "
            f"<span style='color:{color}'><b>الترجمة {t}</b></span>"
            + (f" &nbsp;<span style='color:{color}'>({ratio:.0%})</span>" if o and t else ""))

    def _show_palette(self):
        dlg = CommandPalette(self, self._theme.mode)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def toast(self, text, kind="info", ms=3200):
        if hasattr(self, "_toasts"):
            self._toasts.show(text, kind, ms)

    # ── سحب وإفلات الملفات ──
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and not self.is_translating:
            event.acceptProposedAction()
            self._drop_overlay.show_over()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._drop_overlay.hide_over()

    def dropEvent(self, event):
        self._drop_overlay.hide_over()
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not urls:
            return
        import os as _os
        path = urls[0]
        event.acceptProposedAction()
        if _os.path.isdir(path):
            self._open_folder(path)
            return
        self._load_file(path)
        if len(urls) > 1:
            # كان الباقي يُهمل بصمت فيظن المستخدم أن كل ما أفلته فُتح
            self.toast("أُفلت {} ملفات — فُتح الأول فقط «{}». لترجمة عدة ملفات معاً أفلت "
                       "المجلد الذي يحويها.".format(len(urls), _os.path.basename(path)),
                       "warn", 7000)

    # ══════════════════════════════════════════════════════════════
    #  BUILD UI
    # ══════════════════════════════════════════════════════════════

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        # Layout رئيسي مباشر بدون wrapper
        self._main_layout = QVBoxLayout(central)
        self._main_layout.setContentsMargins(6, 4, 6, 4)
        self._main_layout.setSpacing(4)

        self._build_toolbar()
        self._build_search_bar(self._main_layout)
        self._build_main_splitter(self._main_layout)
        self._build_progress_bar(self._main_layout)

    # عتبات الاستجابة: تحت هذا العرض تُخفى العناصر الثانوية بدل أن تُزاحم الأساسية
    _TB_W_LABELS  = 1180   # أقل من هذا: إخفاء تسميات From/To/Provider
    _TB_W_PROTECT = 1060   # أقل من هذا: إخفاء checkbox الحماية (تبقى في قائمة «⋯»)
    _FB_W_NARROW  = 1120   # أقل من هذا: شريط السياق يتقلّص (بحث أضيق + زر مختصر)

    def _build_toolbar(self):
        return _toolbar_views._build_toolbar(self)

    # ──────────────────────────────────────────────────────────────
    #  الحماية: تزامن بين checkbox الشريط وعنصر القائمة
    # ──────────────────────────────────────────────────────────────

    def _toggle_protection_from_menu(self, checked: bool):
        return _toolbar_views._toggle_protection_from_menu(self, checked)

    def _sync_protection_action(self):
        return _toolbar_views._sync_protection_action(self)

    # ──────────────────────────────────────────────────────────────
    #  الاستجابة لعرض النافذة
    # ──────────────────────────────────────────────────────────────

    def _fit_toolbar(self):
        return _toolbar_views._fit_toolbar(self)

    def _apply_clip_guard(self):
        return _toolbar_views._apply_clip_guard(self)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_toolbar()

    @staticmethod
    def _no_clip(*widgets):
        return _toolbar_views._no_clip(*widgets)


    def _icon_button(self, btn, w, h, qss=""):
        return _toolbar_views._icon_button(self, btn, w, h, qss)

    def _enforce_icon_sizes(self):
        return _toolbar_views._enforce_icon_sizes(self)

    # ══════════════════════════════════════════════════════════════
    #  شريط السياق (البحث/الفلترة) — صف واحد بدل صفّين
    # ══════════════════════════════════════════════════════════════
    def _build_search_bar(self, parent_layout):
        return _search_views._build_search_bar(self, parent_layout)

    @staticmethod
    def _add_widget_to_menu(menu, widget, label=None):
        return _search_views._add_widget_to_menu(menu, widget, label)

    def _build_main_splitter(self, parent_layout):
        return _workspace_views._build_main_splitter(self, parent_layout)

    def _build_progress_bar(self, parent_layout):
        return _workspace_views._build_progress_bar(self, parent_layout)

    def showEvent(self, ev):
        """
        إعادة فرض الحدود الدنيا للعرض بعد الظهور، وضبط الشريط على العرض الحالي.
        عند البناء تكون ورقة الأنماط العامة غير مطبَّقة بعد، فتُقاس الخطوط
        أصغر من الحقيقية (خاصة رموز emoji) ويُقصّ النص لاحقاً.
        """
        super().showEvent(ev)
        self._fit_toolbar()
        self._apply_clip_guard()

    def _build_statusbar(self):
        return _chrome_views._build_statusbar(self)

    def _build_menubar(self):
        return _chrome_views._build_menubar(self)

    # ══════════════════════════════════════════════════════════════
    #  HELPERS
    # ══════════════════════════════════════════════════════════════

    _TOAST_OK   = ("Saved", "Loaded", "Imported", "Exported", "✅", "📌", "Completed", "📖 تم", "🧹", "🎮 Fix", "Settings saved",
                   "فُتح الملف", "اكتملت الترجمة", "إصلاح للعبة", "حُفظت الإعدادات")
    _TOAST_WARN = ("⚠️", "🔴", "Paused", "متوقفة مؤقتاً")

    def _set_status(self, msg):
        self.lbl_status.setText(msg)
        m = str(msg)
        if m.startswith(self._TOAST_WARN):
            self.toast(m, "warn")
        elif m.startswith(self._TOAST_OK):
            self.toast(m, "success")

    def _set_progress(self, val):
        self.progress_bar.setValue(int(val))

    def _enforce_ltr_translation(self):
        return self._editing._enforce_ltr_translation()

    @staticmethod
    def _is_rtl(text):
        return EditingController._is_rtl(text)

    @staticmethod
    def _to_storage(text: str) -> str:
        return EditingController._to_storage(text)

    @staticmethod
    def _to_display(text: str) -> str:
        return EditingController._to_display(text)

    @staticmethod
    def _to_edit(text: str) -> str:
        return EditingController._to_edit(text)

    def _from_edit(self, text: str) -> str:
        return self._editing._from_edit(text)

    @classmethod
    def _strip_bidi(cls, text: str) -> str:
        return cls._BIDI_RE.sub("", text)

    def _clean_bidi_from_entries(self):
        return self._editing._clean_bidi_from_entries()

    def _status_stats_obj(self):
        return self._navigation._status_stats_obj()

    def _refresh_counter(self, changed=None):
        return self._navigation._refresh_counter(changed)

    # ══════════════════════════════════════════════════════════════
    #  TABLE
    # ══════════════════════════════════════════════════════════════

    def _sync_folder_panel_active(self):
        return self._projects._sync_folder_panel_active()

    def _populate_table(self, data=None):
        return self._projects._populate_table(data)

    # ── لوحة حزم Unity ───────────────────────────────────────────
    def _update_bundle_panel(self):
        return self._projects._update_bundle_panel()

    def _load_pak_with_key(self, handler, path):
        return self._projects._load_pak_with_key(handler, path)

    def _ask_uasset_columns(self, handler, path):
        return self._projects._ask_uasset_columns(handler, path)

    def _load_psb_archive(self, handler, path):
        return self._projects._load_psb_archive(handler, path)

    def _on_bundle_assets_selected(self, ids):
        return self._projects._on_bundle_assets_selected(ids)

    def _refresh_bundle_progress(self):
        return self._projects._refresh_bundle_progress()

    def _refresh_bundle_fonts(self):
        return self._projects._refresh_bundle_fonts()

    def _on_bundle_fonts_requested(self):
        return self._projects._on_bundle_fonts_requested()

    def _show_pak_explorer(self):
        return self._tools._show_pak_explorer()

    def _show_unity_explorer(self):
        return self._tools._show_unity_explorer()

    def _show_archive_explorer(self):
        return self._tools._show_archive_explorer()

    def _on_bundle_generic_toggled(self, on):
        return self._projects._on_bundle_generic_toggled(on)

    def _populate_table_indices(self, indices):
        return self._projects._populate_table_indices(indices)

    def _update_row_widget(self, idx, entry):
        return self._translation._update_row_widget(idx, entry)

    def _queue_translation_rows(self, indices):
        return self._translation._queue_translation_rows(indices)

    def _flush_translation_ui(self):
        return self._translation._flush_translation_ui()

    # ══════════════════════════════════════════════════════════════
    #  EVENTS
    # ══════════════════════════════════════════════════════════════

    def _selected_vis_rows(self) -> list:
        return self._navigation._selected_vis_rows()

    def _on_select(self, *args):
        return self._navigation._on_select(*args)

    def _on_double_click(self, index):
        return self._navigation._on_double_click(index)

    def _start_inline_edit(self):
        return self._navigation._start_inline_edit()

    def _on_inline_committed(self, entry_idx: int, new_text: str):
        return self._navigation._on_inline_committed(entry_idx, new_text)

    def _sync_table_search_highlight(self, query: str = ""):
        q = (query or "").strip()
        for d in (getattr(self, "_key_delegate", None),
                  getattr(self, "_syntax_delegate", None),
                  getattr(self, "_inline_delegate", None)):
            if d is not None and hasattr(d, "set_search_query"):
                d.set_search_query(q)
        tbl = getattr(self, "table", None)
        if tbl is not None and tbl.viewport() is not None:
            tbl.viewport().update()

    def _get_selected_entry_idx(self):
        return self._navigation._get_selected_entry_idx()

    def _get_selected_entry_indices(self):
        return self._navigation._get_selected_entry_indices()

    def _show_context_menu(self, pos):
        return self._navigation._show_context_menu(pos)

    # ══════════════════════════════════════════════════════════════
    #  EDIT PANEL ACTIONS
    # ══════════════════════════════════════════════════════════════

    def _apply_edit(self):
        return self._editing._apply_edit()

    def _approve_changed_current(self) -> bool:
        return self._editing._approve_changed_current()

    def _translate_selected(self):
        return self._translation._translate_selected()

    def _restore_original(self):
        return self._editing._restore_original()

    # ══════════════════════════════════════════════════════════════
    #  FOCUS MODE
    # ══════════════════════════════════════════════════════════════

    def _toggle_focus_mode(self):
        return self._focus.toggle()

    def _set_focus_mode(self, on):
        return self._focus.set_active(on)

    # ══════════════════════════════════════════════════════════════
    #  العربية للعبة — utils/game_arabic.py + ui/game_arabic_dialog.py
    # ══════════════════════════════════════════════════════════════
    _GA_BUSY_ROWS = 1500

    def _skip_entry(self):
        return self._editing._skip_entry()

    def _skip_selected_rows(self):
        return self._editing._skip_selected_rows()

    def _unskip_selected_rows(self):
        return self._editing._unskip_selected_rows()

    def _select_next(self):
        return self._navigation._select_next()

    # ══════════════════════════════════════════════════════════════
    #  FILE OPERATIONS
    # ══════════════════════════════════════════════════════════════

    def _open_file(self):
        return self._files._open_file()

    def _open_folder(self, folder=None):
        return self._projects._open_folder(folder)

    def _on_folder_file_requested(self, path: str):
        return self._projects._on_folder_file_requested(path)

    def _next_folder_incomplete_file(self) -> bool:
        return self._projects._next_folder_incomplete_file()

    def _close_folder_project(self):
        return self._projects._close_folder_project()

    def _show_folder_search(self, initial_tab: int = 0):
        return self._projects._show_folder_search(initial_tab)

    def _custom_patterns_path(self):
        return self._files._custom_patterns_path()

    @staticmethod
    def _looks_like_text(path) -> bool:
        return FileController._looks_like_text(path)

    def _unsupported_format(self, path, ext):
        return self._files._unsupported_format(path, ext)

    def _try_custom_pattern_handler(self, path):
        return self._files._try_custom_pattern_handler(path)

    def _load_file(self, path):
        # لا تضيع آخر التعديلات (قبل الحفظ التلقائي القادم) عند فتح ملف آخر
        # نستخدم الحفظ الخلفي غير الحاجب (async_write=True) ليبقى التنقل بين الملفات فورياً 0ms
        return self._files._load_file(path)

    def _build_all_rows(self):
        return self._files._build_all_rows()

    def _run_busy(self, text, fn, show_after=0.35):
        return self._save._run_busy(text, fn, show_after)

    def _validate_saved_handler_output(self, path, handler, entries):
        return self._save._validate_saved_handler_output(path, handler, entries)

    def _resolve_save_encoding(self) -> str:
        return self._save._resolve_save_encoding()

    def _arabic_safe_encoding(self, enc: str) -> str:
        return self._save._arabic_safe_encoding(enc)

    def _save_file(self):
        return self._save._save_file()

    def _save_file_as(self):
        return self._save._save_file_as()

    def _show_save_error(self, exc, unexpected=False):
        return self._save._show_save_error(exc, unexpected)

    def _announce_successful_save(self, path, encoding, log_label="Saved", note=""):
        return self._save._announce_successful_save(path, encoding, log_label, note)

    def _handler_accepts_encoding(self, handler=None):
        return self._save._handler_accepts_encoding(handler)

    def _get_handler_for_ext(self, ext):
        return self._files._get_handler_for_ext(ext)

    # ── تصدير/استيراد غير المترجم (utils/untranslated_io) ─────────────
    def _untranslated_manifests(self):
        return self._transfer._untranslated_manifests()

    def _ask(self, title, text, buttons, default=0, icon=None):
        return self._transfer._ask(title, text, buttons, default, icon)

    def _export_untranslated(self, *_signal_args, numbered=None):
        # numbered: None = حسب اختيار الصيغة في حوار الحفظ؛ (*_signal_args تبتلع checked من الإشارات)
        return self._transfer._export_untranslated(*_signal_args, numbered=numbered)

    @staticmethod
    def _n_lines_ar(n):
        return TransferController._n_lines_ar(n)

    def _progress_path(self, file_path=None):
        return self._progress._progress_path(file_path)

    def _auto_save(self):
        return self._progress._auto_save()

    def _apply_app_icon(self):
        """أيقونة هوية للتطبيق (نافذة/شريط مهام) بدل النافذة العارية"""
        from pathlib import Path
        from PySide6.QtGui import QIcon
        # window.py is now ui/main_window/window.py: project root is three
        # parents up, not two. Keep the taskbar icon working after the package split.
        p = Path(__file__).resolve().parents[2] / "assets" / "app_icon.png"
        if p.exists():
            ic = QIcon(str(p))
            if not ic.isNull():
                self.setWindowIcon(ic)

    def _offer_crash_recovery(self):
        return self._progress._offer_crash_recovery()

    def _mark_dirty(self):
        return self._progress._mark_dirty()

    def _clear_dirty(self):
        return self._progress._clear_dirty()

    def _save_progress(self, async_write: bool = False):
        return self._progress._save_progress(async_write)

    def closeEvent(self, event):
        """الإغلاق يحفظ التقدم بصمت — بلا سؤال، وبلا حذف أبداً."""
        shutting_down = getattr(self, "_shutting_down", False)
        if not shutting_down:
            if self.is_translating:
                QMessageBox.information(self, "الترجمة جارية",
                    "أوقف الترجمة وانتظر اكتمالها قبل إغلاق البرنامج.\n"
                    "سيُحفظ التقدم تلقائياً في الخلفية.")
                event.ignore()
                return
            if self._dirty and self.entries:
                if not self._save_progress():
                    r = self._ask("تعذّر حفظ التقدم",
                                  "لم يتمكن البرنامج من حفظ آخر التعديلات.\n"
                                  "إذا أغلقت الآن فقد تضيع التعديلات منذ آخر حفظ تلقائي.",
                                  ["إغلاق على أي حال", "إلغاء"], 1, QMessageBox.Warning)
                    if r != 0:
                        event.ignore()
                        return
            if hasattr(self._progress_store, "flush_async"):
                try:
                    flushed = self._progress_store.flush_async()
                except Exception:
                    _swallowed()
                    flushed = False
                if not flushed:
                    # An earlier async save clears the dirty flag after snapshotting;
                    # its final retry must still be able to veto a data-losing close.
                    r = self._ask("تعذّر حفظ التقدم",
                                  "بقيت تعديلات لم تُحفظ بعد فشل الحفظ الخلفي وإعادة المحاولة.\n"
                                  "إذا أغلقت الآن فقد تضيع هذه التعديلات.",
                                  ["إغلاق على أي حال", "إلغاء"], 1, QMessageBox.Warning)
                    if r != 0:
                        event.ignore()
                        return
        # أوقف الـ timers قبل الإغلاق واحفظ أبعاد الأعمدة إن تغيّرت
        helper = getattr(self, "_col_layout_helper", None)
        if helper is not None:
            helper.flush()
        self._auto_save_timer.stop()
        # أنهِ عمليات الترجمة المحلية (عملية فرعية لكل نموذج) — لا نتركها معلّقة
        try:
            from local_nmt import client as _LNC
            _LNC.shutdown()
        except Exception:
            _swallowed()
        # فكّ فلاتر التطبيق وحوارات الأبناء/العاملين أولاً؛ قد تستخدم بعض
        # الحوارات المحرك أثناء مسار الإغلاق. بعد ذلك نغلق SQLite صراحةً.
        _stop_window_worker_thread(self, timeout_ms=2500)
        _remove_window_app_filters(self)
        _dispose_window_dialogs(self)
        try:
            from PySide6.QtCore import QCoreApplication, QEvent
            if QCoreApplication.instance() is not None:
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        except Exception:
            _swallowed()
        # أغلق ذاكرة الترجمة قبل أن تختفي النافذة؛ وإلا يبقى اتصال SQLite
        # حتى يجمعه GC ويظهر ResourceWarning عند إغلاق التطبيق/الاختبارات.
        try:
            close_engine = getattr(getattr(self, "engine", None), "close", None)
            if callable(close_engine):
                close_engine()
        except Exception:
            _swallowed()
        event.accept()

    def _save_progress_manual(self):
        return self._progress._save_progress_manual()

    def _notify(self, text, kind="info", ms=4200):
        return self._progress._notify(text, kind, ms)

    def _load_progress(self, file_path):
        return self._progress._load_progress(file_path)

    def _delete_progress(self):
        return self._progress._delete_progress()

    def _start_over(self):
        return self._progress._start_over()

    def _open_game_update_wizard(
        self,
        old_data=None,
        old_label: str = "",
        matched_by_stem: bool = False,
        fingerprint_changed: bool = False,
    ):
        return self._progress._open_game_update_wizard(old_data, old_label, matched_by_stem, fingerprint_changed)

    def _on_provider_changed(self, name):
        return self._translation._on_provider_changed(name)

    def _provider_ready_or_ask(self) -> bool:
        return self._translation._provider_ready_or_ask()

    def _start_translation(self):
        return self._translation._start_translation()

    def _launch_translation_worker(self, start=0, end=None, entry_indices=None,
                                   dedupe_duplicates=False):
        return self._translation._launch_translation_worker(
            start, end, entry_indices, dedupe_duplicates=dedupe_duplicates
        )

    def _on_progress(self, cur, total, offset):
        return self._translation._on_progress(cur, total, offset)

    def _on_done(self, elapsed, checkpoint_ok=True):
        return self._translation._on_done(elapsed, checkpoint_ok)

    def _on_error(self, err):
        return self._translation._on_error(err)

    def _pause_translation(self):
        return self._translation._pause_translation()

    def _stop_translation(self):
        return self._translation._stop_translation()

    def _buttons_state(self, translating):
        return self._translation._buttons_state(translating)

    def _translate_selected_rows(self):
        return self._translation._translate_selected_rows()

    # ══════════════════════════════════════════════════════════════
    #  EDIT OPERATIONS
    # ══════════════════════════════════════════════════════════════

    def _copy_selected(self):
        return self._editing._copy_selected()

    def _copy_all(self):
        return self._editing._copy_all()

    def _paste_translation(self):
        return self._editing._paste_translation()

    def _on_search_changed(self):
        return self._navigation._on_search_changed()

    def _search_entries(self):
        return self._navigation._search_entries()

    def _on_filter_changed(self, index):
        return self._navigation._on_filter_changed(index)

    def _apply_smart_filter(self, key):
        return self._navigation._apply_smart_filter(key)

    def _set_filter(self, key):
        return self._navigation._set_filter(key)

    def _select_all_rows(self):
        return self._navigation._select_all_rows()

    def _clear_selected_translations(self):
        return self._editing._clear_selected_translations()

    def _swap_languages(self):
        return self._translation._swap_languages()

    def _fill_duplicates(self):
        return self._editing._fill_duplicates()

    def _skip_by_prefix(self):
        return self._editing._skip_by_prefix()

    def _skip_by_key(self):
        return self._editing._skip_by_key()

    def _on_batch_size_changed(self, value: int):
        return self._translation._on_batch_size_changed(value)

    def _manual_clean_bidi(self):
        return self._editing._manual_clean_bidi()

    # ══════════════════════════════════════════════════════════════
    #  DIALOGS — Stubs (تُنقل لاحقاً)
    # ══════════════════════════════════════════════════════════════
    #  DIALOGS — Stubs (تُنقل لاحقاً)
    # ══════════════════════════════════════════════════════════════

    def _get_tm(self):
        return self._tools._get_tm()

    def _update_fix_indicator(self):
        return self._tools._update_fix_indicator()

    def _engine_translate_fn(self):
        return self._translation._engine_translate_fn()

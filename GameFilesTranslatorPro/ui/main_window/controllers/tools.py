#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToolsController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os
import weakref

from _version import (
    __version__ as _APP_VERSION,
    __app_name__ as _APP_NAME,
    __author__ as _APP_AUTHOR,
    __contact_email__ as _APP_EMAIL,
    __copyright_notice__ as _APP_COPYRIGHT,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox, QAbstractItemView,
)


try:
    from ui.qa_dialog import open_qa_dialog
except ImportError:                     # ميزة اختيارية: لا تُعطّل التطبيق
    open_qa_dialog = None

try:
    from ui.player_preview import open_player_preview
except ImportError:                     # ميزة اختيارية
    open_player_preview = None

try:
    from ui.game_arabic_dialog import open_game_arabic, options_for as _ga_options, \
        load_settings as _ga_settings
except ImportError:                     # ميزة اختيارية
    open_game_arabic = None

from ui.dialogs import (
    FindReplaceDialog,
    ProtectionManagerDialog, SettingsDialog
)
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils import game_arabic as GA

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class ToolsController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _show_pak_explorer(self):
        """يفتح «مستكشف Pak» — عرض واستخراج أي ملف .pak دون تعديله."""
        mw = self.window
        from ui.pak_explorer_dialog import PakExplorerDialog
        remembered = mw.config.get("pak_aes_key", "") or ""

        def _remember(key: str):
            mw.config.set("pak_aes_key", key)
            mw.config.save()

        dlg = PakExplorerDialog(mw, aes_key=remembered, on_remember_key=_remember)
        mw._pak_explorer_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._pak_explorer_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _show_unity_explorer(self):
        """يفتح «مستكشف Unity» — عرض/استخراج محتوى حزم AssetBundle + حفظ نسخة معدّلة."""
        mw = self.window
        from ui.unity_explorer_dialog import UnityExplorerDialog
        dlg = UnityExplorerDialog(mw, start_dir=mw.config.get("last_unity_bundle_dir", "") or "")
        mw._unity_explorer_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._unity_explorer_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _show_archive_explorer(self):
        """يفتح «مستكشف الأرشيفات» — Ren'Py / RPG Maker / Kirikiri (كشف تلقائي)."""
        mw = self.window
        from ui.archive_explorer_dialog import ArchiveExplorerDialog
        dlg = ArchiveExplorerDialog(mw, start_dir=mw.config.get("last_archive_dir", "") or "")
        mw._archive_explorer_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._archive_explorer_dialog = None
            _dispose_dialog(dlg)
            try:
                if getattr(dlg, "_dir", None):
                    mw.config.set("last_archive_dir", dlg._dir)
                    mw.config.save()
            except Exception:
                _swallowed()
        return dlg

    def _game_arabic_options(self):
        mw = self.window
        if open_game_arabic is None:
            return GA.Options()
        return _ga_options(mw.entries, mw.config)[0]

    def _game_arabic_apply(self, action, indices, opt=None) -> int:
        """prepare | revert | redo على السطور المعطاة — دفعة تراجع واحدة. يُرجع عدد المتغيّر."""
        mw = self.window
        opt = opt or mw._game_arabic_options()
        rows = [i for i in indices if 0 <= i < len(mw.entries)]
        want = {"prepare": (GA.PLAIN,), "revert": (GA.PREPARED, GA.MIXED), "redo": (GA.MIXED,)}[action]
        rows = [i for i in rows if GA.entry_state(mw.entries[i]) in want]
        if not rows:
            return 0
        mw._push_undo({"prepare": "تجهيز العربية للعبة", "revert": "إرجاع إلى عربي مقروء",
                         "redo": "إعادة تجهيز العربية"}[action])
        def _work():                                   # قواميس فقط — بلا Qt (آمن في خيط خلفي)
            done = []
            for i in rows:
                e = mw.entries[i]
                if action == "prepare":
                    ok = GA.prepare_entry(e, opt)
                elif action == "revert":
                    ok = GA.unprepare_entry(e)
                else:
                    GA.unprepare_entry(e)
                    ok = GA.prepare_entry(e, opt) or True
                if ok:
                    done.append(i)
            return done

        # الملفات الكبيرة: في الخلفية حتى لا تتجمّد الواجهة (30 ألف سطر ≈ 4 ثوانٍ)
        changed = (mw._run_busy("جارٍ تجهيز العربية للعبة…", _work)
                   if len(rows) > mw._GA_BUSY_ROWS else _work())
        try:
            mw.entries_model.notify_rows_changed(changed)   # دفعة واحدة لا سطراً سطراً
        except Exception:                              # noqa: BLE001
            _swallowed()
        if changed:
            try:
                mw._refresh_counter()
                mw._mark_dirty()
            except Exception:                          # noqa: BLE001
                _swallowed()
            try:
                cur = mw._get_selected_entry_idx()
                if cur in changed:
                    mw._on_select()
            except Exception:                          # noqa: BLE001
                _swallowed()
        return len(changed)

    def _game_arabic_selected(self, action):
        mw = self.window
        n = mw._game_arabic_apply(action, mw._get_selected_entry_indices())
        word = "جُهّز للعبة" if action == "prepare" else "أُرجع إلى عربي مقروء"
        mw._set_status("{}: {} — Ctrl+Z للتراجع".format(word, mw._n_lines_ar(n)) if n else "لا تغيير")

    def _add_game_arabic_actions(self, menu, indices):
        mw = self.window
        states = [GA.entry_state(mw.entries[i]) for i in indices]
        n_plain = states.count(GA.PLAIN)
        n_prep = states.count(GA.PREPARED) + states.count(GA.MIXED)
        a = menu.addAction("تجهيز للعبة" + (" ({:,})".format(n_plain) if n_plain > 1 else ""),
                           lambda: mw._game_arabic_selected("prepare"))
        a.setEnabled(n_plain > 0)
        a.setToolTip("وصل الحروف وقلب الاتجاه وترتيب الأسطر للألعاب التي لا تدعم العربية")
        b = menu.addAction("إرجاع إلى عربي مقروء" + (" ({:,})".format(n_prep) if n_prep > 1 else ""),
                           lambda: mw._game_arabic_selected("revert"))
        b.setEnabled(n_prep > 0)
        menu.addAction("تجهيز العربية للعبة…", mw._show_game_arabic)
        return a, b

    def _game_arabic_on_save(self) -> int:
        """«جهّز تلقائياً عند الحفظ»: يجهّز ما لم يُجهّز (في الجدول، دفعة تراجع واحدة)."""
        mw = self.window
        if open_game_arabic is None or not mw.entries:
            return 0
        if not _ga_settings(mw.config).get("auto_on_save"):
            return 0
        n = mw._game_arabic_apply("prepare", range(len(mw.entries)))
        if n:
            mw._set_status("تجهيز العربية للعبة: جُهّز " + mw._n_lines_ar(n) + " عند الحفظ")
        return n

    def _show_find_replace(self):
        mw = self.window
        if not mw.entries:
            QMessageBox.warning(mw, "تنبيه", "افتح ملفاً أولاً.")
            return
        dlg = FindReplaceDialog(
            mw, mw.entries,
            mw._to_display,
            mw._populate_table,
            mw._refresh_counter
        )
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _show_protection_manager(self):
        mw = self.window
        try:
            protector = mw.engine._protector.protector
        except AttributeError:
            # المحرك بلا نظام حماية ⇒ نعدّل الملف مباشرة (يُقرأ عند الترجمة القادمة)
            from translation_engine.text_protector import TextProtector
            protector = TextProtector()
        dlg = ProtectionManagerDialog(mw, protector, config=mw.config)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _get_tm(self):
        """يُرجع TM من الـ engine أو ينشئ واحداً جديداً."""
        mw = self.window
        tm = getattr(mw.engine, '_tm', None)
        if tm is None:
            try:
                from utils.translation_memory import TranslationMemory
                tm = TranslationMemory()
                mw.engine._tm = tm
            except Exception:
                _swallowed()
        return tm

    def _show_tm_stats(self):
        mw = self.window
        tm = mw._get_tm()
        if not tm:
            QMessageBox.warning(mw, "ذاكرة الترجمة", "ذاكرة الترجمة غير مهيّأة.")
            return
        s = tm.stats()
        langs = "\n".join(
            f"  {r['src']} → {r['tgt']}: {r['count']:,} جملة"
            for r in s['langs']
        ) or "  (فارغة)"
        games = "\n".join(
            f"  {r['game']}: {r['count']:,}"
            for r in s['top_games']
        ) or "  (لا يوجد)"
        QMessageBox.information(mw, "ذاكرة الترجمة — إحصائيات",
            f"إجمالي الجمل المحفوظة: {s['total']:,}\n"
            f"إجمالي مرات الاستخدام: {s['hits']:,}\n\n"
            f"اللغات:\n{langs}\n\n"
            f"أكثر الألعاب:\n{games}"
        )

    def _export_tm_tmx(self):
        mw = self.window
        tm = mw._get_tm()
        if not tm:
            return
        path, _ = QFileDialog.getSaveFileName(
            mw, "تصدير TMX", "translation_memory.tmx",
            "TMX Files (*.tmx)"
        )
        if not path:
            return
        from translation_engine.translator import TranslationEngine
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        count = tm.export_tmx(path, src, tgt)
        QMessageBox.information(mw, "تصدير ذاكرة الترجمة", f"تم تصدير {count:,} جملة إلى:\n{path}")

    def _approve_all_fuzzy(self):
        """يُحوّل كل السطور الـ fuzzy (🔶) إلى مترجمة (✅) دفعةً واحدة."""
        mw = self.window
        if not mw.entries:
            return
        fuzzy_list = [(i, e) for i, e in enumerate(mw.entries)
                      if e.get("status", "").startswith("🔶")]
        if not fuzzy_list:
            QMessageBox.information(mw, "الأسطر التقريبية", "لا توجد أسطر تقريبية للقبول.")
            return
        reply = QMessageBox.question(
            mw, "قبول الأسطر التقريبية",
            f"عدد الأسطر التقريبية: {len(fuzzy_list):,}\n\n"
            f"هل تريد قبولها كلها وتحويلها إلى «مترجم»؟\n"
            f"(يُنصح بمراجعتها أولاً من فلتر «تقريبي»)",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return
        approved = 0
        for idx, e in fuzzy_list:
            e["status"] = "✅"
            # احذف metadata الـ fuzzy
            e.pop("fuzzy_ratio",  None)
            e.pop("fuzzy_source", None)
            mw.entries_model.notify_row_changed(idx)
            approved += 1
        mw._refresh_counter()
        mw._set_status(f"✅ تم قبول {approved:,} ترجمة تقريبية")

    def _import_current_to_tm(self):
        """يستورد الترجمات الحالية (المكتملة) إلى TM."""
        mw = self.window
        if not mw.entries:
            return
        tm = mw._get_tm()
        if not tm:
            return
        from translation_engine.translator import TranslationEngine
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        game = os.path.basename(mw.current_file or "")

        from utils.progress_store import _readable
        data = [
            {"source": e.get("value",""),
             "target": _readable(e, e.get("translated","")) or e.get("translated","")}
            for e in mw.entries
            if e.get("status") == "✅"
            and e.get("value","").strip()
            and e.get("translated","").strip()
        ]
        if not data:
            QMessageBox.information(mw, "TM", "لا توجد ترجمات مكتملة للاستيراد")
            return
        count = tm.batch_add(data, src, tgt, game)
        QMessageBox.information(mw, "ذاكرة الترجمة",
            f"تم استيراد {count:,} جملة إلى ذاكرة الترجمة.")

    def _show_glossary_manager(self):
        mw = self.window
        try:
            glossary = mw.engine._glossary
        except AttributeError:
            QMessageBox.information(mw, "القاموس", "نظام القاموس غير مهيّأ.")
            return
        before = (bool(getattr(glossary, "enabled", True)), dict(getattr(glossary, "terms", {}) or {}))
        from ui.glossary_dialog import open_glossary_dialog
        dlg = open_glossary_dialog(mw, glossary, mw.entries,
                                   on_changed=mw._after_glossary_changed)
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)
        after = (bool(getattr(glossary, "enabled", True)), dict(getattr(glossary, "terms", {}) or {}))
        if after != before and hasattr(mw.engine, "clear_cache"):
            mw.engine.clear_cache()

    def _after_glossary_changed(self):
        """بعد «تطبيق على الملف» من نافذة القاموس: حدّث الجدول والعدّاد والتراجع."""
        mw = self.window
        mw._populate_table()
        mw._refresh_counter()
        mw._mark_dirty()                 # كان الملف يبقى «غير معدَّل» فيُغلق بلا سؤال عن الحفظ
        try:
            mw._update_undo_actions()
        except Exception:
            _swallowed()
        mw._set_status("القاموس: طُبِّق على الملف — Ctrl+Z للتراجع")

    def _update_fix_indicator(self):
        """مؤشر «العربية للعبة: تلقائي عند الحفظ» في شريط الأدوات."""
        mw = self.window
        on = open_game_arabic is not None and bool(_ga_settings(mw.config).get("auto_on_save"))
        mw.lbl_fix_indicator.setText("🎮 تجهيز العربية: عند الحفظ" if on else "")

    def _show_settings(self, section=None):
        mw = self.window
        dlg = SettingsDialog(mw, mw.engine, mw.config)
        if section is not None:
            try:
                dlg.show_section(section)
            except Exception:
                _swallowed()
        try:
            if dlg.exec():
                from utils import app_settings as _AS
                name = dict((p[0], p[1]) for p in _AS.SPEED_PRESETS).get(mw.config.get("speed"), "")
                size = int(getattr(mw.engine, "batch_size", 50) or 50)
                batch = "سطراً بسطر" if size <= 1 else "دفعات من {}".format(size)
                conc = int(getattr(mw.engine, "cloud_concurrency", _AS.DEFAULT_CONCURRENCY) or 1)
                par = "توازٍ: {}".format(conc) if conc > 1 else ""
                mw._set_status(" — ".join(x for x in ("حُفظت الإعدادات", "السرعة: " + name if name else "", batch, par) if x))
                mw._update_fix_indicator()
        finally:
            _dispose_dialog(dlg)

    def _show_qa_check(self):
        """
        يفتح «مراجعة الترجمة» (ui/qa_dialog.py) على الأسطر المحمّلة.
        الحوار يقرأ self.entries مباشرة ويستطيع:
          • القفز إلى أي سطر فيه مشكلة (goto_requested)
          • تطبيق إصلاحات آمنة تُبلَّغ بها النافذة (entries_changed)
        """
        mw = self.window
        if open_qa_dialog is None:
            QMessageBox.critical(mw, "مراجعة الترجمة", "وحدة مراجعة الترجمة غير متوفرة (qa/).")
            return
        if not mw.entries:
            QMessageBox.information(mw, "مراجعة الترجمة", "افتح ملفاً أولاً لمراجعته.")
            return

        # ملاحظة: لا نأخذ لقطة تراجع هنا — الحوار نفسه يأخذها قبل أي إصلاح
        # فعلي (وإلا امتلأ مكدّس التراجع بلقطات لم يتغيّر فيها شيء).
        dlg = open_qa_dialog(
            mw, mw.entries, mw.current_file, engine=mw.engine,
            on_goto=mw._goto_entry_index,
            on_changed=mw._after_qa_changed,
            app_version=_APP_VERSION,
            on_rows_changed=mw._after_qa_rows_changed,
        )
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _after_qa_rows_changed(self, rows):
        """بعد تعديل/حذف/إصلاح من «مراجعة الترجمة»: حدّث الأسطر المتغيّرة فقط (سريع في الملفات الكبيرة)."""
        mw = self.window
        try:
            mw.entries_model.notify_rows_changed(list(rows))
        except Exception:
            _swallowed()
            mw._populate_table()
        mw._refresh_counter()
        if hasattr(mw, "_update_undo_actions"):
            mw._update_undo_actions()
        mw._mark_dirty()
        try:
            mw._on_select()
        except Exception:
            _swallowed()

    def _show_game_arabic(self):
        """«العربية للعبة»: تجهيز الترجمات للألعاب التي لا تدعم العربية (في الجدول)."""
        mw = self.window
        if open_game_arabic is None:
            QMessageBox.critical(mw, "تجهيز العربية للعبة", "وحدة «تجهيز العربية للعبة» غير متوفرة.")
            return
        try:
            selected = mw._get_selected_entry_indices()
        except Exception:                              # noqa: BLE001
            _swallowed()
            selected = []
        try:
            cur = mw._get_selected_entry_idx()
        except Exception:                              # noqa: BLE001
            _swallowed()
            cur = None
        dlg = None
        try:
            dlg = open_game_arabic(mw, mw.entries, selected,
                                   current_index=cur if isinstance(cur, int) else -1)
            dlg.exec()
        except Exception as exc:                       # noqa: BLE001
            QMessageBox.critical(mw, "تجهيز العربية للعبة", f"تعذّر فتح النافذة:\n{exc}")
        finally:
            _dispose_dialog(dlg)
        mw._update_fix_indicator()

    def _show_player_preview(self):
        """
        عين اللاعب: كيف سيظهر السطر داخل اللعبة فعلاً — حسب قدرات المحرك (وصل/اتجاه)
        وطريقة الحفظ وخط اللعبة — مع تشخيص وحلول وفحص للملف كله (ui/player_preview.py).
        """
        mw = self.window
        if open_player_preview is None:
            QMessageBox.critical(mw, "معاينة", "وحدة «معاينة اللاعب» غير متوفرة.")
            return
        idx = -1
        try:
            idx = mw.entries_model.entry_idx_at(mw.table.currentIndex().row())
        except Exception:
            _swallowed()
            idx = -1
        dlg = None
        try:
            dlg = open_player_preview(
                mw, mw.entries,
                current_index=(idx if isinstance(idx, int) else -1))
            dlg.exec()
        except Exception as exc:                       # noqa: BLE001
            QMessageBox.critical(mw, "معاينة", f"تعذّر فتح المعاينة:\n{exc}")
        finally:
            _dispose_dialog(dlg)

    def _show_model_manager(self):
        """مدير النماذج: تحميل نموذج ترجمة محلي وتشغيله بلا إنترنت."""
        mw = self.window
        try:
            from ui.model_manager_dialog import ModelManagerDialog
        except Exception as exc:                      # pragma: no cover
            QMessageBox.critical(mw, "مدير النماذج", f"تعذّر فتح النافذة:\n{exc}")
            return
        dlg = ModelManagerDialog(mw, mw.config)
        mw._model_manager_dialog = dlg
        mw_ref = weakref.ref(mw)

        def _clear_mm(*_, ref=mw_ref):
            w = ref()
            if w is not None:
                w._model_manager_dialog = None

        dlg.finished.connect(_clear_mm)
        dlg.show()
        return dlg

    def _show_game_lens(self):
        """عدسة اللعبة: OCR لشاشة اللعبة ثم مقارنة النصوص بملفات المشروع."""
        mw = self.window
        try:
            from ui.game_lens_dialog import GameLensDialog
        except Exception as exc:                      # pragma: no cover
            QMessageBox.critical(mw, "عدسة اللعبة", f"تعذّر فتح العدسة:\n{exc}")
            return
        if not mw.entries:
            QMessageBox.information(
                mw, "عدسة اللعبة",
                "افتح ملفاً أولاً — العدسة تقارن نصوص الشاشة بسلاسل مشروعك.")
            return
        dlg = GameLensDialog(mw, entries=mw.entries)
        dlg.entryRequested.connect(mw._goto_entry_index)
        mw._lens_dialog = dlg          # مرجع: يمنع جمعَ garbage أثناء العرض
        mw_ref = weakref.ref(mw)

        def _clear_lens(*_, ref=mw_ref):
            w = ref()
            if w is not None:
                w._lens_dialog = None

        dlg.finished.connect(_clear_lens)
        dlg.show()
        return dlg

    def _goto_entry_index(self, entry_idx):
        """يُبرز سطراً في الجدول (يُستخدم من حوار QA وغيره)."""
        mw = self.window
        if not isinstance(entry_idx, int) or not (0 <= entry_idx < len(mw.entries)):
            return
        vis_row = mw.entries_model.find_vis_row_for_entry(entry_idx)
        if vis_row < 0:                 # مخفي بفلتر حالي ⇒ أظهِر الكل
            try:
                mw.entries_model.show_all()
                vis_row = mw.entries_model.find_vis_row_for_entry(entry_idx)
            except Exception:
                _swallowed()
                vis_row = -1
        if vis_row < 0:
            return
        from PySide6.QtCore import QItemSelectionModel
        idx = mw.entries_model.index(vis_row, 0)
        mw.table.setCurrentIndex(idx)
        mw.table.selectionModel().select(
            idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        mw.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
        mw.table.setFocus()
        mw._set_status(f"QA → السطر {entry_idx + 1}")

    def _after_qa_changed(self):
        """يُستدعى بعد إصلاحات QA: حدّث الجدول والعدّاد ومكدّس التراجع."""
        mw = self.window
        try:
            mw.entries_model.setup(mw.entries) if hasattr(mw.entries_model, "setup") else None
        except Exception:
            _swallowed()
        mw._populate_table()
        mw._refresh_counter()
        mw._update_undo_actions()
        mw._set_status("QA: طُبِّقت إصلاحات آمنة — Ctrl+Z للتراجع")

    def _show_smart_triage(self):
        """يفتح «الفرز والتخطي الذكي قبل الترجمة» لتحليل غير القابل للترجمة وتخطيه (⏭️)."""
        mw = self.window
        if not mw.entries:
            mw._set_status("⚠️ افتح ملفاً أولاً لتشغيل الفرز الذكي")
            return None
        from utils import smart_triage as _ST
        from ui.smart_triage_dialog import SmartTriageDialog, run_smart_triage_analysis

        val_prefixes = [p for p in (mw.config.get("skip_prefixes", []) or ()) if isinstance(p, str)]
        key_prefixes = [p for p in (mw.config.get("skip_key_prefixes", []) or ()) if isinstance(p, str)]
        inline_patterns = []
        try:
            eng = getattr(mw, "engine", None)
            prot = getattr(eng, "_protector", None)
            if prot is not None and getattr(prot, "protector", None) is not None:
                raw_pats = getattr(prot.protector, "custom_patterns", ()) or ()
                inline_patterns = [
                    p.get("pattern", "") if isinstance(p, dict) else p
                    for p in raw_pats
                    if (isinstance(p, dict) and isinstance(p.get("pattern"), str))
                    or isinstance(p, str)
                ]
        except Exception:
            _swallowed()

        report = run_smart_triage_analysis(
            mw,
            mw.entries,
            skip_prefixes=val_prefixes,
            skip_key_prefixes=key_prefixes,
            inline_tag_patterns=inline_patterns,
        )
        if report is None:
            mw._set_status("أُلغي الفرز الذكي")
            return None

        dlg = SmartTriageDialog(
            mw,
            mw.entries,
            report,
            file_path=getattr(mw, "current_file", "") or "",
            skip_prefixes=val_prefixes,
            skip_key_prefixes=key_prefixes,
            inline_tag_patterns=inline_patterns,
        )
        dlg.jump_requested.connect(self._goto_entry_index)

        def _on_apply(indices, new_vp, new_kp, filter_untranslated):
            if not indices:
                return
            mw._push_undo("فرز وتخطي ذكي")
            changed = _ST.apply_triage_skip(mw.entries, indices)

            cfg_changed = False
            if new_vp:
                cur_vp = list(mw.config.get("skip_prefixes", []) or ())
                for p in new_vp:
                    if p not in cur_vp:
                        cur_vp.append(p)
                        cfg_changed = True
                if cfg_changed:
                    mw.config.set("skip_prefixes", cur_vp)
                    if getattr(mw, "engine", None) is not None:
                        mw.engine.skip_prefixes = list(cur_vp)
            if new_kp:
                cur_kp = list(mw.config.get("skip_key_prefixes", []) or ())
                kp_changed = False
                for p in new_kp:
                    if p not in cur_kp:
                        cur_kp.append(p)
                        kp_changed = True
                if kp_changed:
                    cfg_changed = True
                    mw.config.set("skip_key_prefixes", cur_kp)
                    if getattr(mw, "engine", None) is not None:
                        mw.engine.skip_key_prefixes = list(cur_kp)
            if cfg_changed:
                try:
                    mw.config.save()
                except Exception:
                    _swallowed()

            if changed:
                mw._refresh_counter(changed)
                if filter_untranslated and hasattr(mw, "_apply_smart_filter"):
                    mw._apply_smart_filter("untranslated")
                elif len(changed) > 2000:
                    mw._populate_table()
                else:
                    mw.entries_model.notify_rows_changed(changed)
                mw._mark_dirty()
                mw._set_status(f"⏭ تم تخطي {len(changed):,} سطر بالفرز الذكي — Ctrl+Z للتراجع")
                if hasattr(mw, "toast"):
                    mw.toast(f"تم تخطي {len(changed):,} سطر غير قابل للترجمة", "success", 4500)

        dlg.apply_requested.connect(_on_apply)
        mw._smart_triage_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._smart_triage_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _show_glossary_extractor(self):
        """يفتح «مستخرج مصطلحات اللعبة التلقائي» لاكتشاف الأسماء والمصطلحات وإضافتها للقاموس."""
        mw = self.window
        glossary = getattr(getattr(mw, "engine", None), "_glossary", None)
        if glossary is None:
            QMessageBox.information(mw, "مستخرج المصطلحات", "نظام القاموس غير مهيّأ.")
            return None
        if not mw.entries:
            mw._set_status("⚠️ افتح ملفاً أولاً لاستخراج مصطلحات اللعبة منه")
            return None

        from utils import glossary_extractor as _GE
        from ui.glossary_extractor_dialog import (
            GlossaryExtractorDialog, run_glossary_extraction,
        )

        existing_terms = glossary.get_all().keys() if hasattr(glossary, "get_all") else ()
        extracted = run_glossary_extraction(
            mw, mw.entries, existing_terms=existing_terms, min_count=2, limit=400,
        )
        if extracted is None:
            mw._set_status("أُلغي استخراج المصطلحات")
            return None

        dlg = GlossaryExtractorDialog(
            mw,
            mw.entries,
            glossary,
            extracted,
            engine=getattr(mw, "engine", None),
            provider_ready_fn=getattr(mw, "_provider_ready_or_ask", None),
        )

        def _on_terms_added(pairs, apply_existing):
            added = _GE.add_extracted_terms_to_glossary(glossary, pairs)
            if hasattr(getattr(mw, "engine", None), "clear_cache"):
                mw.engine.clear_cache()

            changed_indices = []
            if apply_existing and getattr(glossary, "enabled", True):
                updates = []
                for idx, entry in enumerate(mw.entries):
                    tr = entry.get("translated", "")
                    if not tr:
                        continue
                    new_tr = glossary.apply(tr, entry.get("value", ""))
                    if new_tr != tr:
                        updates.append((idx, new_tr))
                if updates:
                    mw._push_undo("إضافة وتطبيق مصطلحات مستخرجة")
                    for idx, new_tr in updates:
                        mw.entries[idx]["translated"] = new_tr
                        changed_indices.append(idx)
                    mw._refresh_counter(changed_indices)
                    if len(changed_indices) > 2000:
                        mw._populate_table()
                    else:
                        mw.entries_model.notify_rows_changed(changed_indices)
                    mw._mark_dirty()
                    try:
                        mw._update_undo_actions()
                    except Exception:
                        _swallowed()

            msg = f"📚 أُضيف {added:,} مصطلح للقاموس"
            if changed_indices:
                msg += f" وصُحّح {len(changed_indices):,} سطر"
            mw._set_status(msg)
            if hasattr(mw, "toast"):
                mw.toast(msg, "success", 4500)

        dlg.terms_added.connect(_on_terms_added)
        mw._glossary_extractor_dialog = dlg
        try:
            dlg.exec()
        finally:
            mw._glossary_extractor_dialog = None
            _dispose_dialog(dlg)
        return dlg

    def _show_about(self):
        mw = self.window
        QMessageBox.about(mw, "حول البرنامج",
            "<h3 style='margin:0'>{}</h3>"
            "<p style='margin:4px 0 10px 0'>الإصدار {}</p>"
            "<p>أداة مجانية لمساعدة تعريب ألعاب الفيديو إلى العربية، "
            "بدعم كامل لاتجاه النص وحماية الرموز والمتغيرات، "
            "وذاكرة ترجمة وقائمة مصطلحات وقواعد فحص جودة.</p>"
            "<p style='margin:10px 0 2px 0'>{}</p>"
            "<p style='margin:0'>للتواصل والإبلاغ عن المشاكل: "
            "<a href='mailto:{email}'>{email}</a></p>"
            "<p style='color:gray;margin-top:8px'>{author} · "
            "الخط: IBM Plex Sans Arabic (رخصة OFL)</p>".format(
                _APP_NAME, _APP_VERSION, _APP_COPYRIGHT,
                email=_APP_EMAIL, author=_APP_AUTHOR))

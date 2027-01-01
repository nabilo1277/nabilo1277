#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TranslationController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import weakref


from PySide6.QtWidgets import (
    QMessageBox,
)
from PySide6.QtCore import (
    Qt, QThread,
)





from ui.dialogs import (
    AIChatDialog
)
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from translation_engine.translator import TranslationEngine

# ── ثيم داكن (QSS) ────────────────────────────────────────────────

from ..worker import TranslationWorker


class TranslationController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _update_row_widget(self, idx, entry):
        """Refresh one row for edits made directly in the GUI thread."""
        mw = self.window
        mw.entries_model.notify_row_changed(idx)
        if not mw.is_translating:
            mw._refresh_counter([idx])
            mw._mark_dirty()

    def _queue_translation_rows(self, indices):
        """Collect worker updates; repaint at most once per short UI interval."""
        mw = self.window
        mw._pending_translation_rows.update(indices or [])
        if not mw._translation_ui_timer.isActive():
            mw._translation_ui_timer.start()

    def _flush_translation_ui(self):
        mw = self.window
        if not mw._pending_translation_rows:
            return
        indices = list(mw._pending_translation_rows)
        mw._pending_translation_rows.clear()
        mw.entries_model.notify_rows_changed(indices)
        mw._refresh_counter(indices)
        mw._mark_dirty()

    def _translate_selected(self):
        mw = self.window
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None:
            QMessageBox.warning(mw, "تنبيه", "اختر سطراً أولاً.")
            return
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        mw.engine.set_languages(src, tgt)
        mw.engine.set_provider(mw.cmb_provider.currentText())
        mw._apply_ai_context()
        original = mw.entries[entry_idx].get("value", "")
        try:
            with mw.engine.context_for([mw.entries[entry_idx]]):
                translated = mw.engine.translate_text(original, bypass_cache=True)
            mw.entries[entry_idx]["translated"] = translated
            # لا «✅» لناتج فارغ — كان السطر يبدو مترجماً وهو ليس كذلك
            mw.entries[entry_idx]["status"]     = (mw.engine.done_status(original)
                                                   if str(translated or "").strip() else "❌")
            if mw.entries[entry_idx]["status"] != "✅" and str(translated or "").strip():
                mw._notify("النموذج أسقط متغيّراً من هذا السطر فأُعيد إدراجه — راجع موضعه", "warn", 6000)
            mw.txt_translated.setPlainText(mw._to_edit(translated))
            mw.txt_translated.setLayoutDirection(Qt.LeftToRight)
            mw._update_row_widget(entry_idx, mw.entries[entry_idx])
        except Exception as ex:
            QMessageBox.critical(mw, "خطأ", str(ex))

    def _on_provider_changed(self, name):
        """حفظ المزود المختار وتطبيقه على المحرك"""
        mw = self.window
        mw.config.set("provider", name)
        mw.config.save()
        # تطبيق الفورمات على المحرك فوراً
        mw.engine.set_provider(name)

    def _provider_ready_or_ask(self) -> bool:
        """فحص مبكر للمزوّد المختار (تُوسّعه نافذة Pro بأزرار إجراء)."""
        mw = self.window
        try:
            from utils.provider_settings import readiness
        except Exception:
            _swallowed()
            return True
        try:
            label = mw.cmb_provider.currentText()
            # اسم مزوّد غير معروف كان يسقط صامتاً إلى Google — وهو «لا يترجم»
            # عند انقطاع الشبكة بلا سبب مفهوم. نرفض البدء ونشرح السبب.
            if label not in TranslationEngine.PROVIDERS:
                QMessageBox.warning(mw, "مزوّد غير معروف",
                                    "المزوّد المختار «{}» غير معروف لهذا الإصدار.\n"
                                    "اختر مزوّداً من القائمة ثم أعد المحاولة.".format(label))
                return False
            pid = TranslationEngine.PROVIDERS.get(label, "google")
            src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
            tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        except Exception:
            _swallowed()
            return True
        ok, why = readiness(pid, src, tgt)
        if ok:
            return True
        QMessageBox.warning(mw, "المزوّد غير جاهز", why)
        return False

    def _start_translation(self):
        mw = self.window
        if not mw.entries or mw.is_translating:
            return
        if not mw._provider_ready_or_ask():
            return
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        if src == tgt:
            QMessageBox.warning(mw, "تنبيه", "لغة المصدر ولغة الهدف متطابقتان — اختر لغة هدف مختلفة.")
            return
        mw.engine.set_languages(src, tgt)
        mw.engine.set_provider(mw.cmb_provider.currentText())
        mw._apply_ai_context()
        mw.engine.skip_prefixes     = mw.config.get("skip_prefixes", [])
        mw.engine.skip_key_prefixes = mw.config.get("skip_key_prefixes", [])

        # ── تطبيق skip_key_prefixes على الـ entries مباشرةً ───────
        # حتى تظهر رمادية في الجدول فوراً بدون انتظار الترجمة
        skip_kpx = mw.engine.skip_key_prefixes
        skip_vpx = mw.engine.skip_prefixes
        if skip_kpx or skip_vpx:
            # نقطة تراجع فقط إن كان هناك ما يُعلَّم — كانت تُدفع حتى مع
            # لا شيء للتعليم فيُستهلك Ctrl+Z على لا شيء ويمسح سجل الإعادة
            _would_mark = [
                e for e in mw.entries
                if e.get("status") not in ("✅", "⏭️", "skip") and (
                    (skip_kpx and e.get("key", "") and any(e["key"].startswith(p) for p in skip_kpx))
                    or (skip_vpx and e.get("value", "") and any(e.get("value", "").lstrip().startswith(p) for p in skip_vpx)))
            ]
            if _would_mark:
                mw._push_undo("تخطّي البادئات تلقائياً")
            for e in mw.entries:
                key = e.get("key", "")
                val = e.get("value", "")
                already_done = e.get("status") in ("✅", "⏭️", "skip")
                if not already_done:
                    if skip_kpx and key and any(key.startswith(p) for p in skip_kpx):
                        e["translated"] = val
                        e["status"]     = "⏭️"
                    elif skip_vpx and val and any(val.lstrip().startswith(p) for p in skip_vpx):
                        e["translated"] = val
                        e["status"]     = "⏭️"
            mw._populate_table()

        manual_start = mw.spn_start.value()
        manual_end   = mw.spn_end.value()

        from utils.translation_range import (
            collect_pending_entry_indices,
            resolve_entry_range,
        )

        range_start, end = resolve_entry_range(
            len(mw.entries),
            manual_start,
            manual_end,
            mw.spn_end.maximum(),
        )
        todo = collect_pending_entry_indices(mw.entries, range_start, end)
        if not todo:
            mw._set_status("كل الأسطر مترجمة — لا شيء للترجمة")
            return

        # نقطة التراجع تُدفع هنا فقط: بعد كل مسارات «لا شيء للعمل» أعلاه —
        # كانت تُدفع قبلها فيبقى Ctrl+Z بلا أثر ويُمسح سجل الإعادة سداً.
        mw._push_undo("ترجمة تلقائية")

        start = todo[0]
        if start > range_start or len(todo) < (end - range_start):
            mw._set_status(f"استئناف من السطر {start + 1:,} (المتبقي {len(todo):,})…")
        else:
            mw._set_status(f"جارٍ ترجمة الأسطر {start + 1:,}–{end:,}…")

        mw._translation_range = (start, end)
        mw.is_translating = True
        mw._stop_requested = False
        mw._buttons_state(True)
        mw._set_progress(0)

        mw._launch_translation_worker(
            entry_indices=todo,
            dedupe_duplicates=bool(mw.config.get("auto_propagate", True)),
        )

    def _launch_translation_worker(self, start=0, end=None, entry_indices=None,
                                   dedupe_duplicates=False):
        """Run any translation scope in a worker and coalesce its GUI updates."""
        mw = self.window
        mw._pending_translation_rows.clear()
        mw._worker_obj = TranslationWorker(
            mw.engine,
            mw.entries,
            start=start,
            end=end,
            entry_indices=entry_indices,
            source_file=mw.current_file,
            source_identity=mw._progress_identity,
            dedupe_duplicates=dedupe_duplicates,
        )
        wt = QThread()
        wo = mw._worker_obj
        mw._worker_thread = wt
        wo.moveToThread(wt)
        wt.started.connect(wo.run)
        # Explicit queued connections guarantee that all widget work remains on
        # the main Qt thread even when a provider returns immediately from cache.
        wo.progress.connect(mw._on_progress, Qt.QueuedConnection)
        wo.status.connect(mw._set_status, Qt.QueuedConnection)
        wo.rows_done.connect(mw._queue_translation_rows, Qt.QueuedConnection)
        wo.finished.connect(mw._on_done, Qt.QueuedConnection)
        wo.error.connect(mw._on_error, Qt.QueuedConnection)
        wo.finished.connect(wt.quit)
        wo.error.connect(wt.quit)
        mw_ref = weakref.ref(mw)
        wt_ref = weakref.ref(wt)
        wo_ref = weakref.ref(wo)

        def _clear_worker_refs(*_, ref=mw_ref, tref=wt_ref, wref=wo_ref):
            w = ref()
            if w is None:
                return
            t_obj = tref()
            o_obj = wref()
            if t_obj is None or getattr(w, "_worker_thread", None) is t_obj:
                w._worker_thread = None
            if o_obj is None or getattr(w, "_worker_obj", None) is o_obj:
                w._worker_obj = None

        wt.finished.connect(_clear_worker_refs)
        wt.finished.connect(wo.deleteLater)
        wt.finished.connect(wt.deleteLater)
        wt.start()

    def _on_progress(self, cur, total, offset):
        mw = self.window
        pct = cur / total * 100 if total else 0
        mw._set_progress(pct)

    def _on_done(self, elapsed, checkpoint_ok=True):
        mw = self.window
        if mw._translation_ui_timer.isActive():
            mw._translation_ui_timer.stop()
        mw._flush_translation_ui()
        mw.is_translating = False
        mw._buttons_state(False)
        if checkpoint_ok:
            mw._clear_dirty()  # final checkpoint was written by TranslationWorker
        else:
            mw._mark_dirty()
        ok   = sum(1 for e in mw.entries if e.get("status") == "✅")
        # أسطر ذاكرة الترجمة نجاح أيضاً — كان ملف كله من الذاكرة يُعلن «نجاح: 0»
        from_tm = sum(1 for e in mw.entries if str(e.get("status") or "").startswith("✅ "))
        fail = sum(1 for e in mw.entries if e.get("status") == "❌")
        m, s = int(elapsed // 60), int(elapsed % 60)
        if getattr(mw, "_stop_requested", False):
            # أوقفها المستخدم: لا «اكتملت» ولا 100% ولا رسالة فشل
            mw._stop_requested = False
            mw._set_status(f"أُوقفت الترجمة بعد {m}:{s:02d} — «ابدأ الترجمة» يكمل من حيث توقفت")
            mw._refresh_counter()
            mw.toast(f"أُوقفت الترجمة — مترجم: {ok:,} · فشل: {fail:,}", "info", 4000)
            mw._pulse.set_active(False)
            return
        status = f"اكتملت الترجمة في {m}:{s:02d}"
        if not checkpoint_ok:
            status += " — تعذّر حفظ نقطة الاستئناف"
        # فشل كل شيء بلا سبب ظاهر = أسوأ تجربة («ضغطت ترجمة فلم يترجم»).
        # إن كان المحرك يعرف السبب (حزمة ناقصة · نموذج غير محمّل · مفتاح…) نعرضه.
        reason = str(getattr(mw.engine, "last_error", "") or "").strip()
        rejected = int(getattr(mw.engine, "rejected", 0) or 0)
        # خطأ دائم أوقف الإرسال (مفتاح مرفوض · رصيد منتهٍ · لا اتصال)
        fatal = str(getattr(mw.engine, "fatal_error", "") or "").strip()
        untranslated = int(getattr(mw.engine, "untranslated", 0) or 0)
        short = (fatal or reason).split("\n")[0]
        if len(short) > 220:
            short = short[:220] + "…"
        if fatal:
            status = f"توقفت الترجمة — {short}"
        elif fail and not ok and reason:
            status = f"فشلت الترجمة — {reason}"
        elif fail and reason:
            # فشل جزئي: كان يُعلن «اكتملت» دون أي سبب للأسطر الفاشلة
            status = f"اكتملت الترجمة — فشل {fail:,} سطراً: {short}"
        elif rejected:
            status = f"اكتملت الترجمة — رُفض {rejected:,} سطراً لاحتمال تلف الناتج"
        elif untranslated:
            status = f"اكتملت الترجمة — {untranslated:,} سطراً أعادها المزوّد كما هي دون ترجمة"
        repaired = sum(1 for e in mw.entries if str(e.get("status") or "") == "🔶 متغيّر")
        if repaired and not fatal and int(getattr(mw.engine, "placeholder_repairs", 0) or 0):
            status += f" · {repaired:,} سطراً أسقط النموذج منها متغيّراً فأُعيد إدراجه (🔶 متغيّر) — راجع موضعه"
        mw._set_status(status)
        mw._set_progress(100)
        mw._refresh_counter()
        mw.toast(("توقفت الترجمة" if fatal else "اكتملت الترجمة")
                   + f" — نجاح: {ok} · فشل: {fail} · الوقت: {m}:{s:02d}"
                   + (f" · من الذاكرة: {from_tm}" if from_tm else "")
                   + (f" · مرفوض: {rejected}" if rejected else "")
                   + (f" · بلا ترجمة: {untranslated}" if untranslated else "")
                   + (f" · متغيّر للمراجعة: {repaired}" if repaired else ""),
                   "success" if not fail else "warn", 6000)
        mw._pulse.set_active(False)
        if fatal:
            QMessageBox.warning(
                mw, "توقفت الترجمة",
                "{}\n\nتُرجم {:,} سطراً وبقي {:,} بلا ترجمة.\n"
                "أصلح السبب ثم اضغط «ابدأ الترجمة» ليكمل الباقي.".format(fatal, ok, fail))
        elif fail and not ok and reason:
            QMessageBox.warning(mw, "لم تُترجم أي سطر", reason)

    def _on_error(self, err):
        mw = self.window
        mw._stop_requested = False
        if mw._translation_ui_timer.isActive():
            mw._translation_ui_timer.stop()
        mw._flush_translation_ui()
        mw.is_translating = False
        mw._buttons_state(False)
        mw._mark_dirty()
        QMessageBox.critical(mw, "خطأ", err)

    def _pause_translation(self):
        mw = self.window
        if not mw.is_translating:
            return
        active = mw.engine
        if getattr(active, "_pause_flag", False):
            active.resume()
            mw.btn_pause.setText("⏸")
            mw._pulse.set_active(True, False)
            mw._set_status("استُؤنفت الترجمة…")
        else:
            active.pause()
            mw.btn_pause.setText("▶")
            mw._pulse.set_active(True, True)
            mw._set_status("متوقفة مؤقتاً")

    def _stop_translation(self):
        mw = self.window
        if not mw.is_translating:
            return
        mw.engine.stop()          # يقطع الانتظار والطلب الجاري فوراً (translation_engine/cancel.py)
        mw._stop_requested = True
        if hasattr(mw, "btn_stop"):
            mw.btn_stop.setEnabled(False)
        if hasattr(mw, "btn_pause"):
            mw.btn_pause.setEnabled(False)
        mw._set_status("جارٍ إيقاف الترجمة…")

    def _buttons_state(self, translating):
        mw = self.window
        if hasattr(mw, "_pulse"):
            mw._pulse.set_active(translating)
        mw.btn_translate.setEnabled(not translating)
        mw.btn_pause.setEnabled(translating)
        mw.btn_stop.setEnabled(translating)
        mw.btn_open.setEnabled(not translating)
        mw.btn_save.setEnabled(not translating)

    def _translate_selected_rows(self):
        """Translate selected rows through the same non-blocking worker path."""
        mw = self.window
        if mw.is_translating:
            return
        indices = mw._get_selected_entry_indices()
        if not indices:
            QMessageBox.warning(mw, "تنبيه", "اختر سطراً أو أكثر أولاً.")
            return
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        if src == tgt:
            QMessageBox.warning(mw, "تنبيه", "لغة المصدر ولغة الهدف متطابقتان — اختر لغة هدف مختلفة.")
            return
        # «ترجمة المحدد» كانت تتجاوز فحص جهوزية المزوّد، فتعطي ❌ صامتة
        # بالعيب نفسه الذي أُصلح في «ابدأ الترجمة» (الإصدار 61).
        if not mw._provider_ready_or_ask():
            return

        mw._push_undo("ترجمة المحدد")
        mw.engine.set_languages(src, tgt)
        mw.engine.set_provider(mw.cmb_provider.currentText())
        mw._apply_ai_context()
        mw.engine.skip_prefixes = mw.config.get("skip_prefixes", [])
        mw.engine.skip_key_prefixes = mw.config.get("skip_key_prefixes", [])
        mw._translation_range = (min(indices), max(indices) + 1)
        mw.is_translating = True
        mw._stop_requested = False
        mw._buttons_state(True)
        mw._set_progress(0)
        mw._set_status("جارٍ ترجمة الأسطر المحددة ({:,})…".format(len(indices)))
        mw._launch_translation_worker(entry_indices=indices)

    def _engine_translate_fn(self):
        """دالة `fn(entry) -> str` تترجم سطراً بالمحرك والإعدادات الحالية (لـ«إعادة ترجمة» في المراجعة).
        تُرجع None إن لم يكن ممكناً الآن (ترجمة جارية · لغتان متطابقتان · مزوّد غير جاهز)."""
        mw = self.window
        if getattr(mw, "is_translating", False):
            QMessageBox.information(mw, "إعادة الترجمة", "الترجمة جارية — انتظر حتى تنتهي.")
            return None
        src = TranslationEngine.get_language_code(mw.cmb_source.currentText())
        tgt = TranslationEngine.get_language_code(mw.cmb_target.currentText())
        if src == tgt:
            QMessageBox.warning(mw, "تنبيه", "لغة المصدر ولغة الهدف متطابقتان — اختر لغة هدف مختلفة.")
            return None
        if not mw._provider_ready_or_ask():
            return None
        mw.engine.set_languages(src, tgt)
        mw.engine.set_provider(mw.cmb_provider.currentText())
        mw._apply_ai_context()
        engine = mw.engine

        def fn(entry):
            with engine.context_for([entry]):
                return engine.translate_text(entry.get("value", ""), bypass_cache=True)
        return fn

    def _apply_ai_context(self):
        """يمرّر ملف الأسلوب المناسب للملف المفتوح + كل الأسطر (للجيران) + خيار القاموس في البرومبت."""
        mw = self.window
        try:
            from translation_engine.ai_context import AIContextStore
            store = AIContextStore.from_config(mw.config.get("ai_context", None))
            mw.engine.ai_context = store.settings_for_file(mw.current_file)
        except Exception:
            _swallowed()
            mw.engine.ai_context = None
        mw.engine.context_entries = mw.entries
        try:
            mw.engine.glossary_in_prompt = bool(mw.config.get("glossary_in_prompt", True))
        except Exception:
            _swallowed()

    def _show_ai_context_dialog(self):
        mw = self.window
        from ui.ai_context_dialog import AIContextDialog
        dlg = AIContextDialog(mw)
        def _style_sig(s):
            try:      # كل ما يغيّر الناتج — لا اللهجة وحدها
                return tuple(sorted((k, str(v)) for k, v in s.to_dict().items()))
            except Exception:
                return None
        before = _style_sig(mw.engine.ai_context)
        accepted = False
        try:
            accepted = bool(dlg.exec())
        finally:
            _dispose_dialog(dlg)
        if accepted:
            mw._apply_ai_context()
            s = mw.engine.ai_context
            if _style_sig(s) != before:
                try:   # لا تُعاد ترجمات محفوظة بالأسلوب السابق في هذه الجلسة
                    with mw.engine._lock:
                        mw.engine._cache.clear()
                except Exception:
                    _swallowed()
            if s is not None and s.enabled:
                from translation_engine.ai_context import DIALECTS
                label = dict((d[0], d[1]) for d in DIALECTS).get(getattr(s, "dialect", "msa"), "")
                msg = "أسلوب الترجمة: " + label
            else:
                msg = "سياق الترجمة معطّل"
            mw._set_status(msg)
            toasts = getattr(mw, "_toasts", None)
            if toasts is not None:
                try:
                    toasts.show(msg, "success")
                except Exception:
                    _swallowed()
            if hasattr(mw, "_refresh_ai_context_indicator"):
                mw._refresh_ai_context_indicator()

    def _show_ai_chat_translator(self):
        mw = self.window
        if not mw.entries:
            QMessageBox.warning(mw, "تنبيه", "افتح ملفاً أولاً.")
            return
        dlg = AIChatDialog(
            parent=mw,
            entries=mw.entries,
            tree_widget=mw.table,
            engine=mw.engine,
            supported_languages=TranslationEngine.SUPPORTED_LANGUAGES,
            target_lang=mw.cmb_target.currentText(),
            to_display_fn=mw._to_display,
            refresh_counter_fn=mw._refresh_counter,
            save_progress_fn=mw._save_progress,
            set_status_fn=mw._set_status,
            skip_prefixes=mw.config.get("skip_prefixes", []),
        )
        try:
            dlg.exec()
        finally:
            _dispose_dialog(dlg)

    def _swap_languages(self):
        mw = self.window
        src = mw.cmb_source.currentText()
        tgt = mw.cmb_target.currentText()
        mw.cmb_source.setCurrentText(tgt)
        mw.cmb_target.setCurrentText(src)

    def _on_batch_size_changed(self, value: int):
        """يحدّث batch_size في الـ engine ويحفظه في config (1 = سطراً بسطر)."""
        mw = self.window
        mw.engine.batch_size = value
        mw.engine.batch_enabled = value > 1
        mw.config.set("batch_size", value)
        mw.config.save()

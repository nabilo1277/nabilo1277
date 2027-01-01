#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ProgressController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os
import time

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)





from translation_engine.translator import TranslationEngine
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from utils.progress_store import apply_snapshot, snapshot_mismatch

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class ProgressController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _progress_path(self, file_path=None):
        """Return the stable per-user ProgressStore checkpoint path for a source file."""
        mw = self.window
        file_path = file_path or mw.current_file
        return str(mw._progress_store.path_for(file_path)) if file_path else None

    def _auto_save(self):
        """Auto-Save صامت كل 30 ثانية — يحفظ في خيط خلفي (0ms على خيط الواجهة)."""
        mw = self.window
        if mw.is_translating:
            return  # TranslationWorker writes atomic recovery checkpoints off-thread.
        if mw._dirty and mw.current_file and mw.entries:
            mw._save_progress(async_write=True)

    def _offer_crash_recovery(self):
        """
        عرض استعادة مرة واحدة لكل انهيار مسجّل.
        يكمل ملتقط الانهيار (utils/crash_handler) والحفظ التلقائي الموجود.
        """
        mw = self.window
        from utils.crash_handler import last_crash_info
        info = last_crash_info()
        if not info:
            return
        if mw.config.get("last_crash_seen", "") == info["stamp"]:
            return
        ret = QMessageBox.warning(
            mw, "استعادة بعد توقف غير متوقع",
            "توقف البرنامج بشكل غير متوقع في آخر تشغيل ({when}).\n"
            "سجل الأعطال: {path}\n\n"
            "الحفظ التلقائي سليم ويمكن متابعة العمل من حيث توقفت.\n"
            "هل تريد عرض تفاصيل الانهيار؟".format(**info),
            QMessageBox.Open | QMessageBox.Ok, QMessageBox.Ok)
        mw.config.set("last_crash_seen", info["stamp"])
        mw.config.save()
        if ret == QMessageBox.Open:
            QMessageBox.information(mw, "سجل الأعطال", info["tail"])

    def _mark_dirty(self):
        """يُعلّم البرنامج أن يوجد تغييرات غير محفوظة."""
        mw = self.window
        mw._dirty = True
        # تحديث العنوان بنجمة
        title = mw.windowTitle()
        if not title.startswith("*"):
            mw.setWindowTitle("* " + title)

    def _clear_dirty(self):
        """يُزيل علامة التغييرات غير المحفوظة."""
        mw = self.window
        mw._dirty = False
        title = mw.windowTitle().lstrip("* ")
        mw.setWindowTitle(title)

    def _save_progress(self, async_write: bool = False):
        """Persist a recovery checkpoint using the shared durable store."""
        mw = self.window
        if not mw.current_file or not mw.entries:
            return False
        try:
            if async_write and hasattr(mw._progress_store, "save_async"):
                saved_path = mw._progress_store.save_async(
                    mw.current_file,
                    mw.entries,
                    identity=mw._progress_identity,
                )
            else:
                saved_path = mw._progress_store.save(
                    mw.current_file,
                    mw.entries,
                    identity=mw._progress_identity,
                )
            if saved_path:
                mw._loaded_progress_path = str(saved_path)
                mw._last_progress_save = time.time()
                mw._clear_dirty()
                if (
                    getattr(mw, "folder_project", None) is not None
                    and getattr(mw, "folder_panel", None) is not None
                    and not getattr(mw, "_loading_file", False)
                ):
                    mw.folder_panel.update_file_entries(mw.current_file, mw.entries)
                return True
            return False
        except Exception as exc:
            from utils import errors
            errors.save_failed("التقدم (نقطة الاستئناف)", str(mw._progress_path()), exc)
            try:
                mw._set_status("⚠️ تعذّر تحديث نقطة الاستئناف")
            except Exception:
                errors.swallowed()
            return False

    def _save_progress_manual(self):
        mw = self.window
        if not mw.entries:
            return
        if not mw._save_progress():
            return
        done  = sum(1 for e in mw.entries
                    if e.get("status","") in ("✅","edited","pasted","✅ TM","✅ GL")
                    and e.get("translated","").strip())
        total = len(mw.entries)
        pct   = int(done / total * 100) if total else 0
        mw._notify(f"حُفظ التقدم — {done:,} من {total:,} ({pct}%)", "success", 2600)

    def _notify(self, text, kind="info", ms=4200):
        mw = self.window
        mw._set_status(text)
        try:
            mw.toast(text, kind, ms)
        except Exception:
            _swallowed()

    def _load_progress(self, file_path):
        """استكمال تلقائي بلا أسئلة؛ يُسأل المستخدم فقط إذا تغيّر الملف أو انتقل لإصدار جديد (63-01..05)."""
        mw = self.window
        if getattr(mw, "folder_project", None) is not None and hasattr(mw._progress_store, "find_exact"):
            # ملفات المشروع مستقلة ولو تطابقت بايتاتها؛ الاستعادة بالبصمة هنا
            # قد تنسخ تقدّم ملف جارٍ بلا موافقة. ترحيل التقدم يبقى صريحاً بالاستيراد.
            record = mw._progress_store.find_exact(file_path, mw._progress_identity)
        else:
            record = mw._progress_store.find_for_update(
                file_path, mw._progress_identity, entries=mw.entries
            )
        if record is None:
            return False
        path = record.path
        data = record.data
        mw._loaded_progress_path = str(path)
        try:
            translations = data.get("translations", {})
            if not translations:
                return False
            total = data.get("total", 0)
            pct = data.get("pct", 0)
            done = data.get("done", 0)

            why = snapshot_mismatch(data, mw.entries)
            if record.matched_by_stem and not why:
                why = "عُثر على تقدم محفوظ من نسخة سابقة بنفس الاسم ({}) في مجلد آخر.".format(
                    os.path.basename(str(data.get("file", "") or file_path))
                )
            if why:
                saved_at = str(data.get("saved_at", ""))[:16].replace("T", " ")
                r = mw._ask(
                    "الملف تغيّر منذ آخر عمل",
                    "يوجد تقدم محفوظ لهذا الملف ({}/{} · {}%) من {}.\n{}\n\n"
                    "عند الاستكمال تُطابَق الترجمات بالنص والمفتاح، وتُحفظ الأسطر المتغيّر أصلها "
                    "بشارة «⚠️ الأصل تغيّر» دون محوها، أو يمكنك فتح «معالج التحديث…» لمراجعة الفروقات بالتفصيل.".format(
                        done, total, pct, saved_at, why),
                    ["استكمال", "ابدأ من جديد", "ليس الآن", "معالج التحديث…"], 0)
                if r == 1:
                    mw._delete_progress()
                    mw._notify("بدأت من جديد — نُقل التقدم السابق إلى نسخة احتياطية")
                    return False
                if r == 3:
                    mw._open_game_update_wizard(
                        old_data=data,
                        old_label=os.path.basename(str(data.get("file", "") or file_path)),
                        matched_by_stem=record.matched_by_stem,
                        fingerprint_changed=record.fingerprint_changed,
                    )
                    return True
                if r != 0:
                    return False

            snap_kw = {}
            if why:
                # الملف تغيّر: ترجمات الأسطر المحذوفة تُحفظ في الذاكرة قبل أن يُستبدل ملف التقدم
                s_lang, t_lang = "en", "ar"
                try:
                    s_lang = TranslationEngine.get_language_code(mw.cmb_source.currentText()) or "en"
                    t_lang = TranslationEngine.get_language_code(mw.cmb_target.currentText()) or "ar"
                except Exception:
                    _swallowed()
                snap_kw = dict(tm=self._update_tm(), game_name=os.path.basename(file_path or ""),
                               source_lang=s_lang, target_lang=t_lang)
            res = apply_snapshot(mw.entries, data, mark_changed=bool(why), **snap_kw)
            mw._populate_table()
            mw._refresh_counter()

            # Accepting an old app-folder or moved-file record migrates it to
            # the current stable source identity for future launches.
            try:
                primary = str(mw._progress_store.path_for(file_path))
                if str(path) != primary:
                    migrated = mw._progress_store.save(
                        file_path, mw.entries, identity=mw._progress_identity)
                    if migrated:
                        mw._loaded_progress_path = str(migrated)
            except Exception as exc:
                mw.logger.error("Progress migration failed: {}".format(exc))
            mw._last_progress_save = time.time()

            msg = "استُعيد تقدمك: {:,} من {:,} ({}%)".format(done, total, pct)
            if record.matched_by_fingerprint:
                msg += " — الملف نُقل أو تغيّر اسمه"
            elif record.matched_by_stem:
                msg += " — رُحّل من إصدار سابق"
            if record.restored_from_backup:
                msg += " — من النسخة الاحتياطية"
            if res["realigned"]:
                msg += " · {:,} أُعيدت مطابقتها بالنص".format(res["realigned"])
            if res.get("changed"):
                msg += " · ⚠️ {:,} تغيّر أصلها (للمراجعة)".format(res["changed"])
            if res.get("removed"):
                msg += " · {:,} حُذف من الملف".format(res["removed"])
                if res.get("tm_saved"):
                    msg += " (حُفظت ترجمتها في الذاكرة)"
            mw._notify(msg, "success")
            if res.get("changed"):
                mw._notify(
                    "⚠️ {:,} سطر تغيّر نصها الأصلي في التحديث — احتُفظ بترجمتك السابقة للمراجعة".format(
                        res["changed"]
                    ),
                    "warn",
                    6500,
                )
            elif res["wrong"]:
                mw._notify("{:,} سطر لم تُطبَّق ترجمته لأن نصه تغيّر — راجعه يدوياً".format(res["wrong"]),
                             "warn", 6500)
            return True
        except Exception as exc:
            # ملف التقدم غير مقروء: احتفظ بنسخة منه ونبّه المستخدم بدل الفشل الصامت.
            try:
                import shutil
                shutil.copy2(path, str(path) + ".unreadable")
            except Exception:
                _swallowed()
            try:
                mw.logger.error(f"Progress load failed ({path}): {exc}")
            except Exception:
                _swallowed()
            QMessageBox.warning(mw, "تعذّر قراءة التقدم",
                f"ملف التقدم موجود لكن تعذّرت قراءته:\n{exc}\n\n"
                f"حُفظت نسخة منه بجانبه باسم .unreadable — لا تحذفها.")
            return False

    def _delete_progress(self):
        """«ابدأ من جديد»: يُنقل التقدم إلى ‎.discarded‎ (لا حذف نهائي)."""
        mw = self.window
        if not mw.current_file:
            return
        mw._progress_store.discard(mw.current_file, extra_path=mw._loaded_progress_path)
        mw._loaded_progress_path = None
        mw._last_progress_save = None

    def _start_over(self):
        """يمسح ترجمات الملف الحالي بعد تأكيد — قابل للتراجع (Ctrl+Z)."""
        mw = self.window
        if not mw.entries or mw.is_translating:
            return
        n = sum(1 for e in mw.entries if str(e.get("translated", "") or "").strip()
                or e.get("status") in ("⏭️", "skip"))
        if not n:
            mw._notify("لا توجد ترجمات في هذا الملف بعد")
            return
        r = mw._ask("البدء من جديد",
                      "ستُمسح ترجمات هذا الملف ({:,} سطر).\n"
                      "يمكنك التراجع فوراً بـ Ctrl+Z، ويُحفظ التقدم السابق في نسخة احتياطية.".format(n),
                      ["ابدأ من جديد", "إلغاء"], 1, QMessageBox.Warning)
        if r != 0:
            return
        mw._push_undo("البدء من جديد")
        for e in mw.entries:
            e["translated"] = ""
            e["status"] = ""
        mw._delete_progress()
        mw._populate_table()
        mw._refresh_counter()
        mw._clear_dirty()
        mw._notify("بدأت من جديد — Ctrl+Z للتراجع")

    def _export_progress(self):
        """تصدير التقدم إلى ملف — للنقل إلى جهاز آخر أو نسخة احتياطية."""
        mw = self.window
        if not mw.entries or not mw.current_file:
            return
        base = os.path.splitext(os.path.basename(mw.current_file))[0]
        default = os.path.join(os.path.dirname(mw.current_file), base + ".gtp_progress")
        path, _ = QFileDialog.getSaveFileName(mw, "تصدير التقدم", default,
                                              "ملف تقدم (*.gtp_progress)")
        if not path:
            return
        try:
            mw._progress_store.export_to(path, mw.current_file, mw.entries,
                                           identity=mw._progress_identity)
        except Exception as exc:
            _swallowed()
            mw._notify("تعذّر تصدير التقدم: {}".format(exc), "error", 6000)
            return
        mw._notify("صُدّر التقدم إلى: {}".format(os.path.basename(path)), "success")

    def _import_progress(self, path=None):
        """فتح ملف تقدم مُصدَّر وتطبيقه على الملف المفتوح (قابل للتراجع)."""
        mw = self.window
        if not mw.entries or not mw.current_file:
            mw._notify("افتح ملف اللعبة أولاً، ثم افتح ملف التقدم الخاص به")
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(mw, "فتح ملف تقدم", os.path.dirname(mw.current_file),
                                                  "ملف تقدم (*.gtp_progress *.json);;الكل (*.*)")
        if not path:
            return
        data = mw._progress_store.read_file(path)
        if data is None:
            mw._notify("هذا ليس ملف تقدم صالحاً", "error", 6000)
            return
        src_name = os.path.basename(str(data.get("file", "") or ""))
        cur_name = os.path.basename(mw.current_file)
        if src_name and src_name != cur_name:
            r = mw._ask("ملف مختلف",
                          "هذا التقدم لملف «{}» والملف المفتوح «{}».\nتطبيقه رغم ذلك؟".format(src_name, cur_name),
                          ["تطبيق", "إلغاء"], 1)
            if r != 0:
                return
        mw._push_undo("فتح ملف تقدم")
        has_diff = bool(snapshot_mismatch(data, mw.entries))
        res = apply_snapshot(mw.entries, data, mark_changed=has_diff)
        mw._populate_table()
        mw._refresh_counter()
        mw._mark_dirty()
        mw._save_progress()
        msg = "طُبّق التقدم: {:,} سطر".format(res["applied"])
        if res.get("changed"):
            msg += " · ⚠️ {:,} تغيّر أصلها".format(res["changed"])
        elif res["wrong"]:
            msg += " · {:,} لم يُطابَق".format(res["wrong"])
        mw._notify(msg + " — Ctrl+Z للتراجع", "success")

    def _open_game_update_wizard(
        self,
        old_data=None,
        old_label: str = "",
        matched_by_stem: bool = False,
        fingerprint_changed: bool = False,
    ):
        """يفتح نافذة «معالج تحديث اللعبة» لمقارنة وترحيل الترجمة من إصدار سابق (63-01..05)."""
        mw = self.window
        if not mw.entries:
            mw._notify("افتح ملف اللعبة المحدّث أولاً، ثم شغّل معالج تحديث اللعبة", "warn")
            return None
        if old_data is None and mw.current_file:
            rec = mw._progress_store.find_for_update(
                mw.current_file, mw._progress_identity, entries=mw.entries
            )
            if rec is not None and rec.data.get("translations"):
                old_data = rec.data
                old_label = os.path.basename(str(rec.data.get("file", "") or mw.current_file))
                matched_by_stem = rec.matched_by_stem
                fingerprint_changed = rec.fingerprint_changed

        from ui.game_update_dialog import GameUpdateDialog
        from utils import game_update as GU

        dlg = GameUpdateDialog(
            mw,
            mw.entries,
            current_file=mw.current_file or "",
            old_data=old_data,
            old_label=old_label,
            matched_by_stem=matched_by_stem,
            fingerprint_changed=fingerprint_changed,
            load_old_file_cb=self._load_old_game_entries,
        )
        dlg.jumpRequested.connect(mw._jump_to_entry_index)
        mw._game_update_dialog = dlg
        try:
            if dlg.exec() != GameUpdateDialog.Accepted or not dlg.applied_result:
                return None
            out = dlg.applied_result
        finally:
            mw._game_update_dialog = None
            _dispose_dialog(dlg)

        mw._push_undo("ترحيل تحديث اللعبة")
        src_lang, tgt_lang = "en", "ar"
        try:
            src_lang = TranslationEngine.get_language_code(mw.cmb_source.currentText()) or "en"
            tgt_lang = TranslationEngine.get_language_code(mw.cmb_target.currentText()) or "ar"
        except Exception:
            _swallowed()

        stats = GU.apply_update_plan(
            mw.entries,
            out["plan"],
            mark_changed=out.get("mark_changed", True),
            approve_changed_indices=out.get("approved_indices"),
            edited_translations=out.get("edited_translations"),
            tm=self._update_tm(),
            save_removed_to_tm=out.get("save_removed_to_tm", True),
            game_name=os.path.basename(mw.current_file or ""),
            source_lang=src_lang,
            target_lang=tgt_lang,
        )
        mw._populate_table()
        mw._refresh_counter()
        mw._mark_dirty()
        mw._save_progress()

        if out.get("open_changed_filter") and stats["changed_marked"] > 0:
            mw._show_source_changed_rows()

        parts = [f"رُحّلت {stats['applied']:,} ترجمة"]
        if stats["realigned"]:
            parts.append(f"{stats['realigned']:,} تغيّر موضعها")
        if stats["changed_marked"]:
            parts.append(f"⚠️ {stats['changed_marked']:,} تغيّر أصلها للمراجعة")
        if stats["changed_approved"]:
            parts.append(f"✓ {stats['changed_approved']:,} اعتُمدت")
        if stats["tm_saved"]:
            parts.append(f"{stats['tm_saved']:,} حُفظت في الذاكرة")
        if stats.get("kept_current"):
            parts.append(f"{stats['kept_current']:,} أُبقيت ترجمتها الحالية")
        mw._notify(" · ".join(parts) + " — Ctrl+Z للتراجع", "success", 5500)
        return stats

    def _update_tm(self):
        """ذاكرة الترجمة التي تُحفظ فيها ترجمات الأسطر المحذوفة (المحرّك يسمّيها `_tm`)."""
        mw = self.window
        if not getattr(mw.engine, "tm_enabled", True):
            return None
        try:
            return mw._get_tm()
        except Exception:
            _swallowed()
            return getattr(mw.engine, "_tm", None)

    def _load_old_game_entries(self, path: str):
        """يقرأ ملف اللعبة القديم بنفس نوع معالج الملف المفتوح (يشمل الأنماط المخصّصة)،
        وإلا بالمعالج المناسب للمسار. لا يمسّ المعالج الحالي."""
        mw = self.window
        cur = getattr(mw, "current_handler", None)
        same_ext = (os.path.splitext(path)[1].lower()
                    == os.path.splitext(mw.current_file or "")[1].lower())
        handlers = []
        if cur is not None and same_ext:
            try:
                handlers.append(type(cur)())      # نسخة جديدة: لا مشاركة حالة مع المعالج المفتوح
            except Exception:
                _swallowed()
        try:
            from file_handlers import handler_for_path
            handlers.append(handler_for_path(path))
        except Exception:
            _swallowed()
        for h in handlers:
            if h is None:
                continue
            try:
                loaded = h.load(path)
                entries = loaded[0] if isinstance(loaded, tuple) else loaded
                if isinstance(entries, list) and entries:
                    return [dict(e) for e in entries if isinstance(e, dict)]
            except Exception:
                _swallowed()
        return None

    def _jump_to_entry_index(self, entry_idx: int):
        """ينتقل إلى السطر ذي الفهرس `entry_idx` في الجدول ويحدّده."""
        mw = self.window
        if entry_idx is None or not (0 <= entry_idx < len(mw.entries)):
            return
        vis_row = mw.entries_model.find_vis_row_for_entry(entry_idx)
        if vis_row is None or vis_row < 0:
            mw.entries_model.show_all()
            vis_row = mw.entries_model.find_vis_row_for_entry(entry_idx)
        if vis_row is not None and vis_row >= 0:
            idx = mw.entries_model.index(vis_row, 0)
            mw.table.setCurrentIndex(idx)
            mw.table.selectRow(vis_row)
            mw.table.scrollTo(idx)
            mw._on_select()

    def _show_source_changed_rows(self):
        """يعرض في الجدول فقط الأسطر التي تغيّر نصها الأصلي في تحديث اللعبة (63-02)."""
        mw = self.window
        from utils.status import is_source_changed
        indices = [i for i, e in enumerate(mw.entries) if is_source_changed(e)]
        mw._populate_table_indices(indices)
        mw._set_status(f"الأصل تغيّر في التحديث: {len(indices):,} سطر للمراجعة")

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TransferController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os
import weakref

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox, QApplication,
)





from ui.dialogs import (
    PatternManagerDialog
)
from ui.qt_lifecycle import dispose_dialog as _dispose_dialog
from file_handlers.pattern_analyzer import PatternAnalyzer
from utils.status import Status, normalize as normalize_status

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class TransferController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _untranslated_manifests(self):
        mw = self.window
        from utils.untranslated_io import ManifestStore
        if getattr(mw, "_manifest_store", None) is None:
            mw._manifest_store = ManifestStore()
        return mw._manifest_store

    def _ask(self, title, text, buttons, default=0, icon=None):
        """رسالة بأزرار عربية مخصّصة — يُرجع رقم الزر المختار أو -1 عند الإلغاء/الإغلاق."""
        mw = self.window
        box = QMessageBox(mw)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(icon if icon is not None else QMessageBox.Question)
        btns = []
        for i, label in enumerate(buttons):
            role = QMessageBox.RejectRole if label in ("إلغاء", "تراجع") else QMessageBox.AcceptRole
            btns.append(box.addButton(label, role))
        if btns:
            box.setDefaultButton(btns[max(0, min(default, len(btns) - 1))])
        box.exec()
        clicked = box.clickedButton()
        return btns.index(clicked) if clicked in btns else -1

    def _export_untranslated(self, *_signal_args, numbered=None):
        # numbered: None = حسب اختيار الصيغة في حوار الحفظ؛ (*_signal_args تبتلع checked من الإشارات)
        mw = self.window
        from utils.untranslated_io import select_untranslated, export_lines, export_table_rows, build_manifest
        if not mw.entries:
            return
        indices = select_untranslated(mw.entries)
        if not indices:
            QMessageBox.information(mw, "تصدير غير المترجم", "كل الأسطر مترجمة — لا يوجد ما يُصدَّر.")
            return
        default = ""
        if mw.current_file:
            base = os.path.splitext(os.path.basename(mw.current_file))[0]
            default = os.path.join(os.path.dirname(mw.current_file), base + "_untranslated.txt")
        f_plain = "نص فقط — سطر لكل نص (*.txt)"
        f_num = "مرقّم — [1] نص، أدق مع الذكاء الاصطناعي (*.txt)"
        f_tsv = "TSV للمنصات — ID / Source_EN / Target_AR (*.tsv)"
        f_csv = "CSV — Excel (فاصلة) مع عمود السياق (*.csv)"
        f_csv_semi = "CSV — Excel عربي/أوروبي (فاصلة منقوطة) (*.csv)"
        # if called with numbered=True keep txt, else show all
        path, flt = QFileDialog.getSaveFileName(
            mw, "تصدير غير المترجم", default, ";;".join((f_plain, f_num, f_tsv, f_csv, f_csv_semi)),
            f_num if numbered else (f_tsv if str(mw.current_file or "").lower().endswith(".tsv") else f_plain))
        if not path:
            return
        is_tsv = (str(path).lower().endswith((".tsv", ".csv"))
                  or str(flt or "").startswith(("TSV", "CSV")))
        if numbered is None:
            numbered = str(flt or "").startswith("مرقّم") and not is_tsv
        try:
            if is_tsv:
                import csv
                # UTF-8-SIG لـ Excel. الفاصل: Tab لـ Crowdin/Smartcat، «,» أو «;» لـ CSV حسب الفلتر
                # (Excel بإعدادات عربية/أوروبية يفتح CSV بفاصلة منقوطة، وإلا يظهر كل شيء في عمود واحد).
                flt_s = str(flt or "")
                is_csv = flt_s.startswith("CSV") or (str(path).lower().endswith(".csv") and not flt_s.startswith("TSV"))
                if str(path).lower().endswith(".tsv"):
                    is_csv = False
                delim = ";" if (is_csv and flt_s == f_csv_semi) else ("," if is_csv else "\t")
                # عمود السياق لـ CSV فقط (TSV المنصات يبقى ثلاثياً كما تتوقعه Crowdin/Smartcat)
                with_ctx = is_csv and any(str(mw.entries[i].get("context", "") or "").strip() for i in indices)
                header, rows = export_table_rows(mw.entries, indices, with_context=with_ctx)
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f, delimiter=delim, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
                    w.writerow(header)
                    w.writerows(rows)
                manifest = build_manifest(mw.entries, indices, mw.current_file or path, path, False)
                # keep TSV manifest as well
                try:
                    mw._untranslated_manifests().add(mw.current_file or path, manifest)
                    note = "حُفظت «خريطة» TSV تعيد كل ترجمة إلى سطرها الأصلي (بالمفتاح ID) حتى لو تغيّر الترتيب."
                except Exception as exc:
                    _swallowed()
                    note = "تعذّر حفظ خريطة التصدير ({}) — سيعتمد الاستيراد على عمود ID.".format(exc)
                QMessageBox.information(
                    mw, "تم التصدير",
                    "صُدِّر {} إلى:\n{}\n\n• الأعمدة: {}\n• املأ عمود Target_AR خارجاً (Excel/Crowdin/Smartcat) ثم استورد الملف نفسه — عمود Context للقراءة فقط\n• {}\n• يمكن حفظه باسم آخر.".format(
                        mw._n_lines_ar(len(indices)), path, " / ".join(header), note))
                mw._set_status("صُدِّر {} {} ← {}".format(mw._n_lines_ar(len(indices)), "CSV" if delim != "\t" else "TSV", os.path.basename(path)))
                return
            # TXT legacy
            lines = export_lines(mw.entries, indices, numbered=numbered)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines) + "\n")
            manifest = build_manifest(mw.entries, indices, mw.current_file or path, path, numbered)
            try:
                mw._untranslated_manifests().add(mw.current_file or path, manifest)
                note = "حُفظت «خريطة» تعيد كل ترجمة إلى سطرها الأصلي عند الاستيراد، حتى لو ترجمت أسطراً أخرى قبل ذلك."
            except Exception as exc:                       # noqa: BLE001
                _swallowed()
                note = "تعذّر حفظ خريطة التصدير ({}) — سيعتمد الاستيراد على الترتيب.".format(exc)
            n_fuzzy = sum(1 for i in indices if normalize_status(mw.entries[i].get("status")) == Status.FUZZY)
            if n_fuzzy:
                note += "\n• منها {} «تقريبي» — ستحلّ ترجمته الجديدة محلّ الترجمة التقريبية.".format(
                    mw._n_lines_ar(n_fuzzy))
            rule = ("احتفظ بالأرقام [1] [2]… في بداية كل سطر؛ لا يهمّ إن سقط سطر أو تغيّر الترتيب."
                    if numbered else "احتفظ بنفس عدد الأسطر: سطر مترجم مقابل كل سطر.")
            QMessageBox.information(
                mw, "تم التصدير",
                "صُدِّر {} إلى:\n{}\n\n• {}\n• {}\n• يمكن حفظ الملف المترجم باسم آخر.".format(
                    mw._n_lines_ar(len(indices)), path, rule, note))
            mw._set_status("صُدِّر {} ← {}".format(mw._n_lines_ar(len(indices)), os.path.basename(path)))
        except Exception as e:
            QMessageBox.critical(mw, "خطأ في التصدير", str(e))

    @staticmethod
    def _n_lines_ar(n):
        if n == 1:
            return "سطر واحد"
        if n == 2:
            return "سطران"
        if 3 <= n <= 10:
            return "{} أسطر".format(n)
        return "{:,} سطراً".format(n)

    def _import_translation_txt(self):
        mw = self.window
        from utils import untranslated_io as U
        if not mw.entries:
            QMessageBox.warning(mw, "استيراد ترجمة", "افتح ملف اللعبة أولاً.")
            return
        path, _ = QFileDialog.getOpenFileName(
            mw, "استيراد ترجمة", os.path.dirname(mw.current_file or ""),
            "ملفات نصية/جداول (*.txt *.tsv *.csv);;TSV للمنصات (*.tsv);;CSV (*.csv);;نص (*.txt);;كل الملفات (*.*)")
        if not path:
            return
        try:
            text = U.read_text(path)
        except Exception as e:
            QMessageBox.critical(mw, "خطأ في الاستيراد", "تعذّرت قراءة الملف:\n{}".format(e))
            return
        try:
            mw._import_translation_text(text, path)
        except Exception as e:                              # noqa: BLE001
            QMessageBox.critical(mw, "خطأ في الاستيراد", str(e))

    def _import_translation_text(self, text, path=""):
        """قلب الاستيراد (منفصل عن حوار الملف لتسهيل الاختبار). يُرجع عدد الأسطر المطبَّقة."""
        mw = self.window
        from utils import untranslated_io as U
        title = "استيراد ترجمة"
        targets, method, notes = None, "", []

        # ⓪ TSV/CSV ثنائي اللغة (Crowdin/Smartcat/Excel): ID / Source_EN / Target_AR
        if path and str(path).lower().endswith((".tsv", ".csv")):
            try:
                kv = U.parse_tsv_text(text)
                if kv:
                    keys_here = {str(e.get("key","") or ""): i for i, e in enumerate(mw.entries)}
                    targets = [(keys_here[k], v) for k, v in kv.items() if k in keys_here]
                    unknown = len(kv) - len(targets)
                    method = "TSV بالمفتاح ID"
                    if unknown:
                        notes.append("{} في TSV لا يوجد في ملف اللعبة — تُجاهل.".format(mw._n_lines_ar(unknown)))
                    if not targets:
                        # fallback: order by Target column
                        ordered = U.parse_tsv_ordered(text)
                        if ordered is not None:
                            cur = U.select_untranslated(mw.entries)
                            # ordered includes header skip already, filter empty?
                            # map in order to untranslated slots
                            filtered = [t for t in ordered if t.strip()]
                            targets = list(zip(cur[:len(filtered)], filtered))
                            method = "TSV بالترتيب (لا تطابق ID)"
            except Exception:
                _swallowed()
                targets = None
            if targets is not None:
                # let common plan/build handle it
                pass
            else:
                # try ordered fallback even if kv empty
                try:
                    ordered = U.parse_tsv_ordered(text)
                    if ordered is not None and any(t.strip() for t in ordered):
                        cur = U.select_untranslated(mw.entries)
                        filtered = [t for t in ordered if t.strip()]
                        if len(filtered) == len(cur) or len(filtered) > 0:
                            targets = list(zip(cur[:len(filtered)], filtered))
                            method = "TSV بالترتيب"
                except Exception:
                    _swallowed()
        if targets is None:
            # ① ملف بصيغة String("key", "value") ⇒ مطابقة بالمفتاح
            # (كل الكتلة داخل «targets is None»: كان key_map يُعرَّف هنا فقط ثم يُقرأ خارجها
            #  فينهار الاستيراد بـ UnboundLocalError كلما نجحت مطابقة TSV بالمفتاح.)
            key_map = {}
            if path and not str(path).lower().endswith((".tsv", ".csv")):
                try:
                    from file_handlers.txt_handler import TxtHandler as _TH
                    _h = _TH()
                    _entries = _h.load(path)
                    if _entries and getattr(_h, "detected_pattern", "") == "function_call":
                        key_map = {e["key"]: e["value"] for e in _entries if str(e.get("value", "")).strip()}
                except Exception:
                    _swallowed()
                    key_map = {}
            if key_map:
                keys_here = {e.get("key", "") for e in mw.entries}
                targets = [(i, key_map[e.get("key", "")]) for i, e in enumerate(mw.entries)
                           if e.get("key", "") in key_map]
                unknown = sum(1 for k in key_map if k not in keys_here)
                method = "بالمفتاح"
                if unknown:
                    notes.append("{} في الملف لا يوجد في ملف اللعبة.".format(mw._n_lines_ar(unknown)))

        # ② ملف صادر من «تصدير غير المترجم»
        if targets is None:
            numbered = U.parse_numbered(text)
            manifests = mw._untranslated_manifests().load_all(mw.current_file) if mw.current_file else []
            man = U.pick_manifest(manifests, numbered, text)
            if man is not None:
                resolved = U.resolve_items(mw.entries, man)
                if numbered is not None:
                    targets = [(resolved[n - 1] if 1 <= n <= len(resolved) else None, t)
                               for n, t in sorted(numbered.items())]
                    method = "بالأرقام وخريطة التصدير"
                    lost = man["count"] - len([n for n in numbered if 1 <= n <= man["count"]])
                    if lost > 0:
                        notes.append("{} غير موجود في الملف المترجم — بقي «غير مترجم».".format(mw._n_lines_ar(lost)))
                else:
                    lines, _how = U.parse_plain(text, man["count"])
                    targets = list(zip(resolved, lines or []))
                    method = "بخريطة التصدير"
                gone = sum(1 for r in resolved if r is None)
                if gone:
                    notes.append("{} تغيّر نصه الأصلي أو حُذف منذ التصدير — لم يُلمس.".format(mw._n_lines_ar(gone)))
            else:
                cur = U.select_untranslated(mw.entries)
                if numbered is not None:
                    targets = [(cur[n - 1] if 1 <= n <= len(cur) else None, t) for n, t in sorted(numbered.items())]
                    method = "بالأرقام (بلا خريطة تصدير)"
                    notes.append("لم تُعثر على خريطة تصدير لهذا الملف — رُبطت الأرقام بالأسطر غير المترجمة الحالية.")
                else:
                    lines, _how = U.parse_plain(text, len(cur))
                    if lines is None:
                        n_lines, n_blocks = U.count_plain(text)
                        why = ("الملف المترجم فيه {} والأسطر غير المترجمة الآن {}.\n\n"
                               "لا يمكن معرفة أي ترجمة تخصّ أي سطر بأمان — الاستيراد بالترتيب قد يضع "
                               "الترجمات في أسطر خاطئة.\n\nالحل الأضمن: صدّر من جديد واختر الصيغة «مرقّم».").format(
                                   mw._n_lines_ar(n_lines), mw._n_lines_ar(len(cur)))
                        if manifests:
                            why = ("لا توجد خريطة تصدير بنفس عدد الأسطر (آخر تصدير: {}).\n\n".format(
                                mw._n_lines_ar(manifests[0].get("count", 0)))) + why
                        if mw._ask("عدد الأسطر غير متطابق", why,
                                     ["إلغاء", "استيراد بالترتيب على أي حال"], 0, QMessageBox.Warning) != 1:
                            return 0
                        raw = [l for l in text.splitlines()]
                        while raw and not raw[-1].strip():
                            raw.pop()
                        targets = list(zip(cur, raw))
                        method = "بالترتيب (غير مضمون)"
                    else:
                        targets = list(zip(cur, lines))
                        method = "بالترتيب (ملف قديم بلا خريطة تصدير)"

        plan = U.build_plan(mw.entries, targets)
        n_apply, n_conf = len(plan["apply"]), len(plan["conflict"])
        if not n_apply and not n_conf:
            QMessageBox.information(mw, title, "لا توجد ترجمات جديدة لتطبيقها.\n\n" + "\n".join(
                ["• طريقة المطابقة: " + method] + ["• " + n for n in notes]))
            return 0

        # معاينة + قرار التعارض
        info = ["طريقة المطابقة: " + method, "",
                "• سيُترجم: {}".format(mw._n_lines_ar(n_apply))]
        n_fz = sum(1 for i, _t in plan["apply"]
                   if normalize_status(mw.entries[i].get("status")) == Status.FUZZY)
        if n_fz:
            info.append("• منها ترجمة «تقريبية» ستُستبدل: {}".format(mw._n_lines_ar(n_fz)))
        if n_conf:
            info.append("• تُرجم منذ التصدير وترجمته مختلفة: {}".format(mw._n_lines_ar(n_conf)))
        if plan["empty"]:
            info.append("• فارغ في الملف المترجم (يبقى غير مترجم): {}".format(mw._n_lines_ar(plan["empty"])))
        if plan["skipped"]:
            info.append("• متخطّى (لن يُلمس): {}".format(mw._n_lines_ar(len(plan["skipped"]))))
        info += ["• " + n for n in notes]
        info.append("\nيمكن التراجع عن الاستيراد كله بخطوة تراجع واحدة.")
        if n_conf:
            choice = mw._ask(title, "\n".join(info),
                               ["استيراد مع الاحتفاظ بترجماتي", "استيراد واستبدالها", "إلغاء"], 0)
            if choice not in (0, 1):
                return 0
            replace = choice == 1
        else:
            if mw._ask(title, "\n".join(info), ["استيراد", "إلغاء"], 0) != 0:
                return 0
            replace = False

        todo = plan["apply"] + (plan["conflict"] if replace else [])
        mw._push_undo("استيراد ترجمة")
        g = getattr(mw.engine, "_glossary", None)
        pp = getattr(mw.engine, "_post_processor", None)
        review = 0
        for idx, t in todo:
            e = mw.entries[idx]
            orig = e.get("value", "")
            t = mw._to_storage(t)
            try:
                # نفس ترتيب المحرّك: المعالجة اللاحقة ثم القاموس
                if pp:
                    t = pp.process(t, orig)
                if g:
                    t = g.apply(t, orig)
            except Exception:
                _swallowed()
            t = U.keep_edges(orig, t)
            miss = U.missing_placeholders(orig, t)
            e["translated"] = t
            e.pop("fuzzy_ratio", None)          # كانت ترجمة تقريبية من الذاكرة — استُبدلت
            e.pop("fuzzy_source", None)
            if miss:
                e["status"] = Status.FUZZY.value
                review += 1
            else:
                e["status"] = Status.DONE.value
        mw._populate_table()
        mw._refresh_counter()
        try:
            mw._update_undo_actions()
        except Exception:
            _swallowed()
        mw._save_progress()
        done = len(todo)
        msg = ["تُرجم {} في أسطرها الأصلية.".format(mw._n_lines_ar(done))]
        if review:
            msg.append("{} فقد متغيراً أو وسماً — عُلِّم «تقريبي — للمراجعة».".format(mw._n_lines_ar(review)))
        if n_conf and not replace:
            msg.append("احتُفظ بترجمتك في {}.".format(mw._n_lines_ar(n_conf)))
        msg.append("\nلا تنسَ حفظ ملف اللعبة.")
        mw._set_status("استيراد: تُرجم {} ({})".format(mw._n_lines_ar(done), method))
        QMessageBox.information(mw, "تم الاستيراد", "\n".join(msg))
        return done

    def _show_pattern_manager(self):
        mw = self.window
        custom_path = mw._custom_patterns_path()
        dlg = PatternManagerDialog(mw, custom_path, mw._set_status)
        changed = False
        try:
            dlg.exec()
            changed = bool(dlg.changed)
        finally:
            _dispose_dialog(dlg)
        # أي تغيير (تعطيل/نطاق/حذف/نمط جديد) يظهر أثره فوراً على الملف المفتوح
        if changed and mw.current_file and not mw.is_translating:
            mw._load_file(mw.current_file)

    def _open_pattern_wizard(self, path: str, suggestions: list = None):
        mw = self.window
        mw_ref = weakref.ref(mw)

        def on_saved(pattern):
            w = mw_ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            w._set_status(f"✅ تم حفظ النمط «{pattern['name']}» — إعادة تحميل الملف...")
            from PySide6.QtCore import QTimer

            def _reload(ref=mw_ref, p=path):
                win = ref()
                if win is None or getattr(win, "_shutting_down", False):
                    return
                try:
                    win._load_file(p)
                except RuntimeError:
                    _swallowed()

            QTimer.singleShot(300, _reload)

        # افتح الـ Wizard البسيط مباشرة
        wizard = None
        try:
            from ui.simple_wizard import SimplePatternWizard
            wizard = SimplePatternWizard(
                parent=mw,
                file_path=path,
                on_save_callback=on_saved,
            )
            wizard.exec()
        except Exception as e:
            QMessageBox.critical(mw, "معالج الأنماط", f"خطأ:\n{e}")
        finally:
            _dispose_dialog(wizard)

    def _manual_detect_pattern(self):
        """تُفعَّل بالضغط على زر Detect Pattern في شريط الأدوات"""
        mw = self.window
        if not mw.current_file:
            QMessageBox.warning(mw, "تنبيه", "لم يتم تحميل أي ملف.")
            return
        mw._open_pattern_wizard(mw.current_file, [])

    def _auto_detect_pattern(self, path, handler):
        # ── حماية من «عاصفة الحوارات» ────────────────────────────
        mw = self.window
        if getattr(mw, "_pattern_prompt_open", False):
            return
        if QApplication.activeModalWidget() is not None:
            return
        if mw.current_file and os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(mw.current_file)):
            return

        detected = getattr(handler, "detected_pattern", "plain_text")
        custom   = getattr(handler, "custom_pattern", None)

        # ── أظهر النمط المكتشف دائماً في شريط الحالة ─────────────
        handler_name = type(handler).__name__
        if handler_name == "UnityLocTableHandler":
            mw._set_status(f"🔍 نمط: Unity Localization Table — {len(mw.entries)} إدخال")
            return
        if handler_name == "BethesdaStringsHandler":                                       # ثنائي
            mw._set_status(f"🔍 Bethesda Strings — {len(mw.entries)} إدخال")
            return
        if handler_name in ("LocresHandler", "UnityBundleHandler", "UnrealPakHandler", "UassetHandler"):   # ثنائي: لا تحليل أنماط نصية
            mw._set_status(f"🔍 Unreal {'DataTable' if handler_name == 'UassetHandler' else 'locres'} — {len(mw.entries)} إدخال")
            return
        if handler_name == "RpgMakerHandler":
            skipped = getattr(handler, "auto_skipped", 0)
            mw._set_status(
                f"⚔️ {getattr(handler, 'detected_pattern', 'RPG Maker MV/MZ')} — "
                f"{len(mw.entries):,} نص قابل للترجمة"
                + (f" · 🛡️ حُميت {skipped:,} أوامر برمجية/إضافات" if skipped else "")
            )
            return
        if handler_name == "GodotHandler":
            mw._set_status(
                f"🤖 {getattr(handler, 'detected_pattern', 'Godot Resource/Scene')} — "
                f"{len(mw.entries):,} نص واجهة/حوار (مع حماية المسارات res:// وسكربتات GDScript)"
            )
            return
        if handler_name == "MsbtHandler":
            mw._set_status(
                f"🍄 {getattr(handler, 'detected_pattern', 'Nintendo MSBT')} — "
                f"{len(mw.entries):,} نص مع الحفاظ على وسوم التحكم الثنائية <msbt:G:T:HEX>"
            )
            return
        if handler_name == "SqliteHandler":
            mw._set_status(
                f"🗄️ {getattr(handler, 'detected_pattern', 'SQLite Game DB')} — "
                f"{len(mw.entries):,} نص قابل للترجمة"
            )
            return
        if handler_name == "XliffHandler":
            mw._set_status(
                f"🌐 {getattr(handler, 'detected_pattern', 'XLIFF')} — "
                f"{len(mw.entries):,} وحدة ترجمة"
            )
            return
        if custom is not None and custom.get("type") == "json_paths":
            linked = getattr(handler, "linked_count", 0)
            mw._set_status(
                f"🔍 نمط «{custom.get('name', detected)}» ({ {'yaml': 'YAML', 'csv': 'CSV'}.get(custom.get('syntax'), 'JSON') } بالمثال): "
                f"{len(mw.entries):,} نص للترجمة — "
                f"أُخفيت {getattr(handler, 'hidden_count', 0):,} قيمة محمية"
                + (f" · {linked} حقل مرتبط يُحدَّث عند الحفظ" if linked else ""))
            return
        if custom is not None and custom.get("type") == "json_fields":
            hidden = getattr(handler, "hidden_count", 0)
            mw._set_status(
                f"🔍 نمط حقول JSON «{custom.get('name', detected)}»: "
                f"{len(mw.entries):,} نص للترجمة — أُخفيت {hidden:,} قيمة محمية (أكواد وحقول غير مختارة)")
            return
        if custom is not None:
            mw._set_status(f"🔍 نمط مخصص: {custom.get('name', detected)}")
            return
        n_auto = getattr(handler, "auto_skipped", 0)
        if n_auto:
            mw._set_status(
                f"⏭ تُخطّيت تلقائياً {n_auto:,} قيمة تبدو أكواداً (أوامر، ملفات، قفزات) فلن تُترجم — "
                "لتحديد الحقول بدقة: «معالج الأنماط» ← هيكلي JSON")
        if detected and detected != "plain_text":
            mw._set_status(f"🔍 نمط: {detected}")

        # المعالجات الهيكلية (JSON / XML / CSV / PO / YAML / RPY / SRT / Strings / RESX / Lua / CFG)
        # تفهم صيغتها أصلاً ولا تحتاج محلل الأنماط النصية ولا رسائل «نمط غير معروف»
        if handler_name not in ("TxtHandler", "DatHandler"):
            return

        # في وضع المشروع متعدد الملفات لا نُظهر نوافذ حوارية منبثقة تعطّل التنقل السلس بين الملفات
        if getattr(mw, "folder_project", None) is not None:
            return

        try:
            analyzer    = PatternAnalyzer()
            suggestions = analyzer.analyze(path)
        except Exception:
            _swallowed()
            suggestions = []

        # الأنماط التي يتعامل معها txt_handler تلقائياً بدون wizard
        HANDLED_BUILTIN = {"key_value_equal","key_value_colon","key_value_tab",
                           "quoted_pairs","key_quoted_value","function_call"}

        # اقتراحات جديدة = أنماط لا يعرفها الـ handler الحالي
        new_suggestions = [s for s in suggestions
                           if s.name not in HANDLED_BUILTIN]

        # أيضاً: إذا الـ analyzer اكتشف نمطاً مدمجاً لكن الـ handler أرجع plain_text
        if not new_suggestions and detected == "plain_text":
            new_suggestions = [s for s in suggestions
                               if s.coverage >= 0.5]

        mw._pattern_prompt_open = True
        try:
            if new_suggestions:
                best = new_suggestions[0]
                msg = (f"🔍 اكتشف البرنامج نمطاً جديداً محتملاً:\n\n"
                       f"النمط: {best.hint}\n"
                       f"التغطية: {best.coverage:.0%}\n\n"
                       f"هل تريد فتح «معالج الأنماط» لمراجعته وحفظه؟")
                if QMessageBox.question(mw, "نمط جديد 🧩", msg) == QMessageBox.Yes:
                    mw._open_pattern_wizard(path, new_suggestions)

            elif detected == "plain_text":
                msg = ("⚠️ لم يتمكن البرنامج من التعرف على بنية الملف.\n\n"
                       "هل تريد فتح «معالج الأنماط» لتعريف النمط يدوياً؟")
                if QMessageBox.question(mw, "نمط غير معروف", msg) == QMessageBox.Yes:
                    mw._open_pattern_wizard(path, [])
        finally:
            mw._pattern_prompt_open = False

    def _fill_from_glossary(self):
        """«املأ من القاموس»: الأسطر غير المترجمة التي نصها كله مصطلح في القاموس — بلا محرك."""
        mw = self.window
        if not mw.entries:
            mw._notify("افتح ملفاً أولاً")
            return
        if mw.is_translating:
            mw._notify("انتظر انتهاء الترجمة الجارية")
            return
        from utils.glossary_fill import plan_fill, GLOSSARY_STATUS
        glossary = getattr(mw.engine, "_glossary", None)
        terms = dict(getattr(glossary, "terms", {}) or {})
        if not terms:
            mw._notify("القاموس فارغ — أضف مصطلحات من «القاموس…»", "warn")
            return
        plan = plan_fill(mw.entries, terms)
        if not plan:
            mw._notify("لا يوجد سطر غير مترجم يطابق مصطلحاً كاملاً في القاموس")
            return
        examples = "\n".join("•  {}   (\u2066{}\u2069)".format(t.strip(), mw.entries[i].get("value", "").strip()[:40])
                             for i, t in plan[:5])
        more = "\n…و{:,} غيرها".format(len(plan) - 5) if len(plan) > 5 else ""
        r = mw._ask("املأ من القاموس",
                      "سيُملأ {:,} سطراً نصّها كله مصطلح في القاموس:\n\n{}{}\n\n"
                      "لن تُرسَل للمحرك، ويمكنك التراجع بـ Ctrl+Z.".format(len(plan), examples, more),
                      ["املأ", "إلغاء"], 0)
        if r != 0:
            return
        mw._push_undo("ملء من القاموس")
        changed = []
        for i, t in plan:
            mw.entries[i]["translated"] = t
            mw.entries[i]["status"] = GLOSSARY_STATUS
            changed.append(i)
        model = getattr(mw, "entries_model", None)
        if model is not None and len(changed) <= 2000 and hasattr(model, "notify_row_changed"):
            for i in changed:
                model.notify_row_changed(i)
            try:
                mw._refresh_counter(changed)
            except TypeError:
                mw._refresh_counter()
        else:
            mw._populate_table()
            mw._refresh_counter()
        mw._mark_dirty()
        try:
            cur = mw._get_selected_entry_idx()
            if cur is not None and cur in set(changed) and hasattr(mw, "_to_edit"):
                mw.txt_translated.setPlainText(mw._to_edit(mw.entries[cur].get("translated", "")))
        except Exception:
            _swallowed()
        mw._notify("مُلئ {:,} سطر من القاموس — Ctrl+Z للتراجع · راجعها من مرشّح «من القاموس»".format(
            len(changed)), "success", 5000)

    def _apply_glossary_to_all(self):
        mw = self.window
        if not mw.entries:
            return
        try:
            glossary = mw.engine._glossary
        except AttributeError:
            return
        if getattr(mw, "is_translating", False):
            mw._notify("انتظر انتهاء الترجمة الجارية")
            return
        changes = []
        for i, e in enumerate(mw.entries):
            t = e.get("translated", "")
            if t:
                new_t = glossary.apply(t)
                if new_t != t:
                    changes.append((i, new_t))
        fixed = len(changes)
        if fixed:
            mw._push_undo("تصحيح بالقاموس")
            for i, new_t in changes:
                mw.entries[i]["translated"] = new_t
            mw._populate_table()
            mw._refresh_counter()
            mw._mark_dirty()
            mw._set_status(f"📖 تم تصحيح {fixed:,} سطر بالقاموس — Ctrl+Z للتراجع")
        else:
            mw._set_status("📖 القاموس: لا توجد تعديلات")

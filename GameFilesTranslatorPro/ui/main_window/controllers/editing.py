#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EditingController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed


from PySide6.QtWidgets import (
    QMessageBox, QApplication,
)
from PySide6.QtCore import (
    Qt,
)


from ui.modern import (
    flash_widget
)



from utils.status import Status

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class EditingController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _apply_edit(self):
        mw = self.window
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None:
            QMessageBox.warning(mw, "تنبيه", "اختر سطراً أولاً.")
            return
        mw._push_undo("تعديل")
        txt = mw._from_edit(mw.txt_translated.toPlainText().strip())
        # ── تنظيف BiDi ────────────────────────────────────────────
        txt = mw._strip_bidi(txt)
        # ── حماية المسافات — يحافظ على مسافات الأصل ──────────────
        original = mw.entries[entry_idx].get("value", "")
        lead  = len(original) - len(original.lstrip())
        trail = len(original) - len(original.rstrip())
        if lead  > 0: txt = original[:lead]  + txt
        if trail > 0: txt = txt + original[-trail:]
        mw.entries[entry_idx]["translated"] = txt
        mw.entries[entry_idx]["status"]     = "edited"
        mw.entries[entry_idx].pop("old_value", None)
        mw.entries[entry_idx].pop("old_key", None)
        mw.entries[entry_idx].pop("similarity", None)
        mw.entries_model.notify_row_changed(entry_idx)
        mw._refresh_counter()
        mw._mark_dirty()
        mw._flash_anim = flash_widget(mw.txt_translated)
        mw._select_next()

    def _approve_changed_current(self) -> bool:
        """يعتمد ترجمة السطر الحالي المعلَّم بـ «🔶 تغيّر الأصل» بنقرة واحدة (63-02)."""
        mw = self.window
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None or not (0 <= entry_idx < len(mw.entries)):
            return False
        from utils import game_update as GU
        e = mw.entries[entry_idx]
        if not GU.has_changed_marker(e):
            return False
        mw._push_undo("اعتماد سطر متغيّر الأصل")
        txt = mw._from_edit(mw.txt_translated.toPlainText().strip())
        txt = mw._strip_bidi(txt)
        if not GU.approve_changed_entry(e, txt if txt else None):
            return False
        mw.entries_model.notify_row_changed(entry_idx)
        mw._refresh_counter([entry_idx])
        mw._mark_dirty()
        if hasattr(mw, "_tm_learn"):
            try:
                mw._tm_learn(entry_idx)
            except Exception:
                _swallowed()
        mw._on_select()
        mw._set_status(f"✓ اعتُمدت ترجمة السطر #{entry_idx + 1:,} بعد مراجعة تحديث اللعبة")
        return True

    def _restore_original(self):
        mw = self.window
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None:
            return
        mw.entries[entry_idx]["translated"] = ""
        mw.entries[entry_idx]["status"]     = "..."
        mw.txt_translated.clear()
        mw.entries_model.notify_row_changed(entry_idx)
        mw._refresh_counter()

    def _skip_entry(self):
        mw = self.window
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None:
            return
        mw.entries[entry_idx]["status"] = "⏭️"
        mw.entries[entry_idx]["translated"] = mw.entries[entry_idx].get("value", "")
        mw.entries_model.notify_row_changed(entry_idx)
        mw._refresh_counter()
        mw._select_next()

    def _skip_selected_rows(self):
        """يتخطى كل السطور المحددة دفعة واحدة ويلوّنها رمادياً."""
        mw = self.window
        indices = mw._get_selected_entry_indices()
        if not indices:
            return
        mw._push_undo("تخطّي")
        count = 0
        for entry_idx in indices:
            e = mw.entries[entry_idx]
            if e.get("status") not in ("⏭️", "skip"):
                e["translated"] = e.get("value", "")
                e["status"]     = "⏭️"
                mw.entries_model.notify_row_changed(entry_idx)
                count += 1
        if count:
            mw._refresh_counter()
            mw._set_status(f"⏭ تم تخطي {count} سطر")

    def _unskip_selected_rows(self):
        """يُلغي التخطي ويُعيد السطور لحالة غير مترجمة."""
        mw = self.window
        indices = mw._get_selected_entry_indices()
        if not indices:
            return
        mw._push_undo("إلغاء التخطّي")
        count = 0
        for entry_idx in indices:
            e = mw.entries[entry_idx]
            if e.get("status") in ("⏭️", "skip"):
                e["translated"] = ""
                e["status"]     = "..."
                mw.entries_model.notify_row_changed(entry_idx)
                count += 1
        if count:
            mw._refresh_counter()
            mw._set_status(f"↩ تم إلغاء تخطي {count} سطر")

    def _copy_selected(self):
        mw = self.window
        indices = mw._get_selected_entry_indices()
        if not indices:
            return
        lines = []
        for idx in indices:
            e = mw.entries[idx]
            lines.append(f"{e.get('value','')} \t{e.get('translated','')}")
        QApplication.clipboard().setText("\n".join(lines))

    def _copy_all(self):
        mw = self.window
        lines = []
        for e in mw.entries:
            lines.append(f"{e.get('value','')}\t{e.get('translated','')}")
        QApplication.clipboard().setText("\n".join(lines))

    def _paste_translation(self):
        """
        Ctrl+V = «الصق في السطر المحدّد».
        إن لم يوجد سطر محدّد (أو الحافظة فارغة) ⇒ لصق عادي داخل مربع الترجمة
        حتى لا يُفقد سلوك اللصق المعتاد أثناء التحرير الكتابي.
        """
        mw = self.window
        txt = QApplication.clipboard().text()
        entry_idx = mw._get_selected_entry_idx()
        if entry_idx is None or not txt.strip():
            if txt:
                mw.txt_translated.insertPlainText(txt)
                mw.txt_translated.setFocus()
            return
        mw._push_undo("لصق")
        # ── تنظيف BiDi من النص الملصوق (ChatGPT يضيفها تلقائياً) ──
        txt = mw._strip_bidi(txt.strip())
        mw.entries[entry_idx]["translated"] = txt
        mw.entries[entry_idx]["status"]     = Status.PASTED.value
        mw.entries_model.notify_row_changed(entry_idx)
        mw.txt_translated.setPlainText(mw._to_edit(txt))
        mw._refresh_counter()
        mw._mark_dirty()

    def _clear_selected_translations(self):
        mw = self.window
        indices = mw._get_selected_entry_indices()
        if not indices:
            return
        mw._push_undo("مسح الترجمة")
        for entry_idx in indices:
            mw.entries[entry_idx]["translated"] = ""
            mw.entries[entry_idx]["status"]     = "..."
            mw.entries_model.notify_row_changed(entry_idx)
        mw._refresh_counter()

    def _fill_duplicates(self):
        mw = self.window
        if not mw.entries:
            return

        STATUS_PRIORITY = {
            "edited":  5,
            "pasted":  4,
            "\u2705 TM":   3,
            "\u2705":      2,
            "\U0001f536":  1,
        }

        def _priority(e):
            st = e.get("status","")
            for k, v in STATUS_PRIORITY.items():
                if st.startswith(k):
                    return v
            return 0

        def _normalize(text):
            # 100% مطابقة — نفس النص حرفاً بحرف
            return text

        val_to_best      = {}
        val_to_conflicts = {}

        for e in mw.entries:
            val = e.get("value","")          # ← بدون strip للمطابقة الحرفية 100%
            tr  = e.get("translated","").strip()
            st  = e.get("status","")
            if not val or not tr:
                continue
            if st in ("\u274c", "\u23ed\ufe0f", "skip", "...",""):
                continue
            if tr == val:
                continue
            norm_val = _normalize(val)
            pri      = _priority(e)
            if norm_val not in val_to_conflicts:
                val_to_conflicts[norm_val] = set()
            val_to_conflicts[norm_val].add(tr)
            existing = val_to_best.get(norm_val)
            if existing is None or pri > existing["priority"]:
                val_to_best[norm_val] = {
                    "translated": tr,
                    "status":     st,
                    "priority":   pri,
                }

        if not val_to_best:
            mw._set_status("ملء المكرر \u2014 \u0644\u0627 \u062a\u0648\u062c\u062f \u062a\u0631\u062c\u0645\u0627\u062a \u0645\u0643\u062a\u0645\u0644\u0629")
            return

        conflicts_found = {
            v: trans for v, trans in val_to_conflicts.items()
            if len(trans) > 1
        }

        mw._push_undo("ملء المكرر")
        filled = skipped = upgraded = 0
        changed_indices = []

        for idx, e in enumerate(mw.entries):
            st  = e.get("status","")
            tr  = e.get("translated","").strip()
            val = e.get("value","")           # ← بدون strip
            if not val:
                continue
            if st in ("\u23ed\ufe0f", "skip"):
                continue
            norm_val = _normalize(val)
            best = val_to_best.get(norm_val)
            if not best:
                skipped += 1
                continue
            if tr == best["translated"] and st == best["status"]:
                continue
            cur_pri  = _priority(e)
            best_pri = best["priority"]
            if not tr or st in ("...", ""):
                e["translated"] = best["translated"]
                e["status"]     = best["status"]
                filled += 1
                changed_indices.append(idx)
            elif cur_pri < best_pri:
                e["translated"] = best["translated"]
                e["status"]     = best["status"]
                upgraded += 1
                changed_indices.append(idx)

        if changed_indices:
            mw.entries_model.notify_rows_changed(changed_indices)
            mw._refresh_counter(changed_indices)
            mw._mark_dirty()

        parts = []
        if filled:   parts.append(f"\u2705 \u0645\u0644\u0623 {filled} \u0633\u0637\u0631")
        if upgraded: parts.append(f"\u2b06 \u0631\u0642\u0651\u0649 {upgraded} \u0633\u0637\u0631")
        if skipped:  parts.append(f"\u23ed \u0644\u0627 \u062a\u0643\u0631\u0627\u0631: {skipped}")
        mw._set_status(f"ملء المكرر: {'  |  '.join(parts) if parts else chr(0x644)+chr(0x627)+' '+chr(0x62a)+chr(0x63a)+chr(0x64a)+chr(0x64a)+chr(0x631)+chr(0x627)+chr(0x62a)}")

        if conflicts_found:
            details = ""
            for i, (val, trans_set) in enumerate(list(conflicts_found.items())[:5]):
                details += f"\n\u2022 {val[:40]}:\n"
                for t in list(trans_set)[:3]:
                    details += f"    \u2192 {t[:40]}\n"
            from PySide6.QtWidgets import QMessageBox as _QMB
            _QMB.warning(mw, "\u26a0\ufe0f \u062a\u0639\u0627\u0631\u0636\u0627\u062a",
                f"\u0648\u062c\u062f {len(conflicts_found)} \u0642\u064a\u0645\u0629 \u0644\u0647\u0627 \u062a\u0631\u062c\u0645\u0627\u062a \u0645\u062a\u0639\u0627\u0631\u0636\u0629.{details}")

    def _skip_by_prefix(self):
        """يبحث عن كل السطور التي تبدأ بالبادئة المحددة ويضع لها status ⏭️ + ينسخ القيمة"""
        mw = self.window
        prefix = mw.txt_skip_prefix.text().strip()
        if not prefix:
            QMessageBox.warning(mw, "تنبيه", "أدخل بادئة أولاً\nمثال: DEBUG")
            return
        if not mw.entries:
            return

        count = 0
        for e in mw.entries:
            val = e.get("value", "")
            if val.lstrip().startswith(prefix):
                e["translated"] = val      # نسخ كما هو
                e["status"]     = "⏭️"
                count += 1

        # حفظ في config إذا لم تكن موجودة
        prefixes = mw.config.get("skip_prefixes", [])
        if prefix not in prefixes:
            prefixes.append(prefix)
            mw.config.set("skip_prefixes", prefixes)
            mw.config.save()

        mw._populate_table()
        mw._refresh_counter()
        mw._set_status(
            f"⏭ تم تخطي {count} سطر تبدأ بـ \"{prefix}\"  —  أضيفت للقائمة تلقائياً"
        )

    def _skip_by_key(self):
        """يتخطى كل السطور التي مفتاحها يبدأ بالنص المحدد."""
        mw = self.window
        prefix = mw.txt_skip_key.text().strip()
        if not prefix:
            QMessageBox.warning(mw, "تنبيه", "أدخل بادئة مفتاح أولاً\nمثال: UI/ أو HINT_")
            return
        if not mw.entries:
            return

        count = 0
        for e in mw.entries:
            key = e.get("key", "")
            if key.startswith(prefix):
                e["translated"] = e.get("value", "")
                e["status"]     = "⏭️"
                count += 1

        # حفظ في config
        key_prefixes = mw.config.get("skip_key_prefixes", [])
        if prefix not in key_prefixes:
            key_prefixes.append(prefix)
            mw.config.set("skip_key_prefixes", key_prefixes)
            mw.config.save()

        mw._populate_table()
        mw._refresh_counter()
        mw._set_status(
            f"⏭ تم تخطي {count} سطر مفتاحه يبدأ بـ \"{prefix}\""
        )

    # كل بيانات الترجمة القابلة للتعديل، بما فيها النسخة المنطقية قبل تجهيز العربية.
    # غياب المفتاح يختلف عن وجوده فارغاً؛ لذلك نحتفظ فقط بالمفاتيح الموجودة.
    _UNDO_FIELDS = ("translated", "status", "ar_logical", "ar_prepared",
                    "old_value", "old_key", "similarity")

    def _undo_snapshot(self, label):
        entries = self.window.entries
        return {
            "label": label,
            # الهويات الفعلية تمنع تطبيق لقطة ملف على ملف آخر أو على ترتيب مختلف،
            # حتى مع تكرار المفاتيح أو تساوي عدد الأسطر.
            "rows": tuple(entries),
            "sources": tuple((e.get("key"), e.get("value")) for e in entries),
            "data": [{k: e[k] for k in self._UNDO_FIELDS if k in e} for e in entries],
        }

    def _undo_compatible(self, snapshot):
        entries = self.window.entries
        rows = snapshot.get("rows", ())
        sources = snapshot.get("sources", ())
        data = snapshot.get("data", ())
        return (len(entries) == len(rows) == len(sources) == len(data)
                and all(e is old and (e.get("key"), e.get("value")) == source
                        for e, old, source in zip(entries, rows, sources)))

    def _undo_restore(self, snapshot):
        for entry, saved in zip(self.window.entries, snapshot["data"]):
            for key in self._UNDO_FIELDS:
                if key in saved:
                    entry[key] = saved[key]
                else:
                    entry.pop(key, None)

    def _reject_stale_undo(self):
        mw = self.window
        mw._undo_stack.clear()
        mw._redo_stack.clear()
        mw._update_undo_actions()
        mw._set_status("⚠️ أُلغي التراجع: تغيّر الملف أو ترتيب الأسطر، ولم تُعدّل أي ترجمة")

    def _refresh_after_undo(self):
        mw = self.window
        # إعادة setup للنموذج تُسقط الفرز والمرشح والتحديد، فيبدو أن الأسطر انتقلت.
        # نحدّث الخلايا نفسها فقط، ونحافظ على مواضع العرض والتحديد.
        model = getattr(mw, "entries_model", None)
        if model is None:
            mw._populate_table()
        else:
            model.notify_rows_changed(range(len(mw.entries)))
            if hasattr(mw, "_on_select"):
                mw._on_select()
        mw._refresh_counter()
        mw._mark_dirty()

    def _push_undo(self, label=""):
        """احفظ snapshot قبل أي تعديل."""
        mw = self.window
        if not mw.entries:
            return
        # لا نُبقي لقطات قديمة تحت لقطة الملف الحالي.
        if mw._undo_stack and not self._undo_compatible(mw._undo_stack[-1]):
            mw._undo_stack.clear()
        mw._undo_stack.append(self._undo_snapshot(label))
        if len(mw._undo_stack) > mw._UNDO_LIMIT:
            mw._undo_stack.pop(0)
        mw._redo_stack.clear()
        mw._update_undo_actions()

    def _undo(self):
        mw = self.window
        if not mw._undo_stack:
            mw._set_status("⚠️ لا يوجد شيء للتراجع عنه")
            return
        snapshot = mw._undo_stack[-1]
        if not self._undo_compatible(snapshot):
            self._reject_stale_undo()
            return
        mw._redo_stack.append(self._undo_snapshot(snapshot.get("label", "")))
        mw._undo_stack.pop()
        self._undo_restore(snapshot)
        self._refresh_after_undo()
        lbl = snapshot.get("label", "")
        mw._set_status(f"↩ تراجع: {lbl}  |  متبقي: {len(mw._undo_stack)}")
        mw._update_undo_actions()

    def _redo(self):
        mw = self.window
        if not mw._redo_stack:
            mw._set_status("⚠️ لا يوجد شيء للإعادة")
            return
        snapshot = mw._redo_stack[-1]
        if not self._undo_compatible(snapshot):
            self._reject_stale_undo()
            return
        mw._undo_stack.append(self._undo_snapshot(snapshot.get("label", "")))
        if len(mw._undo_stack) > mw._UNDO_LIMIT:
            mw._undo_stack.pop(0)
        mw._redo_stack.pop()
        self._undo_restore(snapshot)
        self._refresh_after_undo()
        mw._set_status(f"↪ إعادة  |  متبقي: {len(mw._redo_stack)}")
        mw._update_undo_actions()

    def _update_undo_actions(self):
        mw = self.window
        if hasattr(mw, "_act_undo"):
            can_undo = bool(mw._undo_stack)
            can_redo = bool(mw._redo_stack)
            mw._act_undo.setEnabled(can_undo)
            mw._act_redo.setEnabled(can_redo)
            lbl = mw._undo_stack[-1].get("label","") if can_undo else ""
            mw._act_undo.setText(f"تراجع: {lbl}" if lbl else "تراجع")

    def _undo_translations(self):
        mw = self.window
        if QMessageBox.question(mw, "مسح كل الترجمات",
                                "هل تريد مسح كل الترجمات في هذا الملف؟\nيمكن التراجع عن ذلك بخطوة تراجع واحدة.") == QMessageBox.Yes:
            mw._push_undo("مسح كل الترجمات")
            for e in mw.entries:
                e["translated"] = ""
                e["status"]     = "..."
            mw._populate_table()
            mw._refresh_counter()

    def _manual_clean_bidi(self):
        mw = self.window
        if not mw.entries:
            QMessageBox.warning(mw, "تنبيه", "لا يوجد ملف محمّل.")
            return

        # ابحث عن الرموز الموجودة فعلاً وعدّها
        _NAMES = {
            '\u200F': 'RLM', '\u200E': 'LRM', '\u202B': 'RLE',
            '\u202A': 'LRE', '\u202C': 'PDF', '\u202D': 'LRO',
            '\u202E': 'RLO', '\u2066': 'LRI', '\u2067': 'RLI',
            '\u2068': 'FSI', '\u2069': 'PDI', '\u200B': 'ZWSP',
            '\uFEFF': 'BOM', '\u061C': 'ALM', '\u200C': 'ZWNJ',
            '\u200D': 'ZWJ', '\u2028': 'LS',  '\u2029': 'PS',
        }
        found_chars = {}
        affected_lines = 0
        for e in mw.entries:
            t = e.get("translated", "")
            line_has = False
            for ch in mw._BIDI_CHARS:
                if ch in t:
                    found_chars[ch] = found_chars.get(ch, 0) + t.count(ch)
                    line_has = True
            if line_has:
                affected_lines += 1

        if not found_chars:
            # فحص النص الأصلي أيضاً
            orig_count = sum(1 for e in mw.entries
                            if any(ch in e.get("value","") for ch in mw._BIDI_CHARS))
            msg = "لا توجد رموز اتجاه خفية في الترجمات."
            if orig_count > 0:
                msg += f"\n\nتنبيه: {orig_count} سطر في النص الأصلي يحتوي رموز اتجاه خفية\n(قد يكون ذلك مقصوداً من اللعبة)"
            QMessageBox.information(mw, "رموز الاتجاه الخفية", msg)
            return

        # عرض تفاصيل الرموز الموجودة
        details = "\n".join(
            f"  U+{ord(ch):04X} ({_NAMES.get(ch,'?')}): {cnt} مرة"
            for ch, cnt in sorted(found_chars.items(), key=lambda x: -x[1])
        )
        if QMessageBox.question(
            mw, "حذف رموز الاتجاه الخفية",
            f"يوجد {affected_lines:,} سطر فيه رموز اتجاه خفية:\n\n"
            f"{details}\n\n"
            f"هذه الرموز لا تُرى، لكنها تظهر في المحررات النصية وقد تكسر أكواد الألعاب.\n"
            f"هل تريد حذفها؟"
        ) == QMessageBox.Yes:
            removed = mw._clean_bidi_from_entries()
            mw._populate_table()
            mw._set_status(f"🧹 تم حذف رموز الاتجاه الخفية من {removed:,} سطر")

    def _enforce_ltr_translation(self):
        """
        مزامنة اتجاه ومحاذاة كل فقرة مع محتواها.

        كانت النسخة السابقة تفرض LTR ومحاذاة يسارية على كل الفقرات لمنع
        Qt من قلب الاتجاه أثناء الكتابة — فكانت العربية تُقرأ بترتيب
        علامات ترقيم خاطئ والنقطة تقفز لنهايتها البعيدة.

        الآن: الصندوق نفسه يبقى LTR ثابتاً (لا تنقلب الواجهة)، لكن اتجاه
        ومحاذاة كل فقرة تُشتق من محتواها — العربية RTL والبقية LTR.
        """
        mw = self.window
        for w in (mw.txt_original, mw.txt_translated):
            w.blockSignals(True)
            doc = w.document()
            saved = w.textCursor().position()
            block = doc.begin()
            changed = False
            # زر «الترجمة على اليسار» (النافذة الاحترافية): المحاذاة فقط، والاتجاه يبقى من المحتوى
            left = w is mw.txt_translated and bool(getattr(mw, "_trans_align_left", False))
            while block.isValid():
                rtl = mw._is_rtl(block.text())
                want_dir = Qt.RightToLeft if rtl else Qt.LeftToRight
                want_align = (Qt.AlignmentFlag.AlignRight if rtl and not left
                              else Qt.AlignmentFlag.AlignLeft) \
                    | Qt.AlignmentFlag.AlignAbsolute
                bc = block.blockFormat()
                if bc.layoutDirection() != want_dir or bc.alignment() != want_align:
                    bc.setLayoutDirection(want_dir)
                    bc.setAlignment(want_align)
                    blk_cur = w.textCursor()
                    blk_cur.setPosition(block.position())
                    blk_cur.mergeBlockFormat(bc)
                    changed = True
                block = block.next()
            if changed:
                cur = w.textCursor()
                cur.setPosition(min(saved, max(0, doc.characterCount() - 1)))
                w.setTextCursor(cur)
            w.blockSignals(False)

    @staticmethod
    def _is_rtl(text):
        if not text:
            return False
        rtl = sum(1 for c in text
                  if '\u0600' <= c <= '\u06FF'
                  or '\u0590' <= c <= '\u05FF'
                  or '\u0750' <= c <= '\u077F')
        return rtl > 0

    @staticmethod
    def _to_storage(text: str) -> str:
        return text

    @staticmethod
    def _to_display(text: str) -> str:
        return text.replace('\\n', '↵ ') if text else ""

    @staticmethod
    def _to_edit(text: str) -> str:
        return text.replace('\\n', '\n') if text else ""

    def _from_edit(self, text: str) -> str:
        mw = self.window
        if not text:
            return text
        text = mw._strip_bidi(text)
        text = text.replace('\r\n', '\\n')
        text = text.replace('\r',   '\\n')
        text = text.replace('\n',   '\\n')
        return text

    def _clean_bidi_from_entries(self):
        mw = self.window
        count = 0
        for e in mw.entries:
            t = e.get("translated", "")
            cleaned = mw._strip_bidi(t)
            if cleaned != t:
                e["translated"] = cleaned
                count += 1
        return count

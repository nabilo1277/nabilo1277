#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مترجم المحادثة — الأساس والدفعات: الثوابت + الخيارات + تجهيز الدفعات وتطبيق الرد.

نقل بنيوي بلا تغيير سلوك من `ui/chat_translator_dialog.py`؛ الأصل يعيد التصدير
ويرث `ChatSessionMixin`، فلا يتغيّر أي سلوك ظاهر.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import html
import os
from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from utils import chat_batch as C

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"

TITLE = "مترجم المحادثة"
CFG_KEY = "chat_translator"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"

DEFAULTS = {
    "batch": 40, "scope": C.SCOPE_UNTRANSLATED, "style": C.PROMPT_SHORT, "ph": 0,
    "clean": True, "format": True, "codeblock": True, "dedupe": True, "terms": True,
    "context": True, "idkey": False, "tm": True, "partial": True, "auto_next": True,
    "system": "", "system_on": False, "lang": "", "budget": 24000,
}

PRESETS = (
    ("لعب أدوار", "لعبة تقمّص أدوار (RPG). أبقِ أسماء الشخصيات والأماكن بالإنجليزية، ولغة الحوار فصحى أدبية."),
    ("إطلاق نار", "لعبة إطلاق نار. الأوامر العسكرية قصيرة وحادة، وأبقِ أسماء الأسلحة كما هي."),
    ("فصحى", "استعمل العربية الفصحى الواضحة في كل الترجمات."),
    ("مبسّطة", "استعمل لغة عربية بسيطة يفهمها كل العرب، بلا تكلّف."),
)

OPTION_LABELS = (
    ("clean", "حماية الأكواد ⟪1⟫", "تُخفى المتغيرات والوسوم عن النموذج وتُعاد كما هي بعد الترجمة (موصى به)."),
    ("dedupe", "دمج الأسطر المكررة", "النص المكرر يُرسل مرة واحدة وتُطبَّق ترجمته على كل نسخه."),
    ("terms", "إرسال مصطلحات القاموس", "المصطلحات الموجودة في الدفعة تُرسل داخل الطلب ليلتزم بها النموذج."),
    ("context", "إرسال سياق المشروع", "اسم اللعبة والنوع والنبرة ودليل الأسلوب من «سياق الترجمة والأسلوب»."),
    ("idkey", "صيغة المفتاح بدل الرقم", "الطلب والرد بصيغة «المفتاح|الترجمة» (مثل hint_engine_text|…): أوضح للنموذج وأوثق ربطاً. "
              "تعود الدفعة للأرقام تلقائياً إن كانت المفاتيح فارغة أو مكررة أو فيها مسافات."),
    ("format", "الحفاظ على التنسيق", "علامات الترقيم والمسافات ونهاية الجملة."),
    ("codeblock", "الرد داخل صندوق برمجي", "يمنع المواقع من تنسيق الرد ويسهّل نسخه."),
    ("tm", "الحفظ في ذاكرة الترجمة", "الترجمات المطبّقة تُضاف إلى الذاكرة فتظهر في لوحة الذاكرة لاحقاً."),
    ("partial", "قبول جزئي", "يُطبَّق السليم فوراً ويُعاد المعطوب فقط. عند إيقافه لا يُكتب شيء حتى تكتمل الدفعة كلها."),
)


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


def _fmt(n) -> str:
    return "{:,}".format(int(n))


def _lines_ar(n: int) -> str:
    n = int(n)
    if n == 1:
        return "سطر واحد"
    if n == 2:
        return "سطران"
    if 3 <= n <= 10:
        return "{} أسطر".format(_iso(_fmt(n)))
    return "{} سطراً".format(_iso(_fmt(n)))


class ChatSessionMixin:
    """الخيارات والدفعات واللصق والتطبيق والالتزام بذاكرة الترجمة."""

    def budget(self) -> int:
        """أقصى مجموع أحرف للدفعة حسب «حجم الردّ» المختار."""
        try:
            return int(C.BUDGET_PRESETS[self.cmb_budget.currentIndex()][1])
        except Exception:                                  # noqa: BLE001
            _swallowed()
            return int(C.SAFE_BATCH_CHARS)

    def opt(self, key):
        return self.prefs.get(key, DEFAULTS.get(key))

    def _set_opt(self, key, value):
        self.prefs[key] = value
        self._save_prefs()
        if key in ("tm", "partial"):
            return
        if key == "idkey" and self.batch is not None:
            C.set_key_mode(self.batch, bool(value))      # يعمل حتى بعد قبول جزء من الدفعة
            self.regenerate()
            if value and not self.batch.use_keys:
                self._show_result("info", "تعذّرت صيغة المفتاح لهذه الدفعة ({}) — بقيت الأرقام.".format(
                    self.batch.keys_note))
            return
        if key in ("clean", "dedupe", "ph") and self.batch is not None and not self.batch.accepted:
            self.new_batch(keep_number=True)
        elif key in ("clean", "ph") and self.batch is not None:
            # قُبل جزء من الدفعة: كان الطلب يُعاد كما هو فتبقى ⟪1⟫ رغم إيقاف الحماية
            n = C.reencode_pending(self.batch, C.Codec(int(self.opt("ph") or 0)), bool(self.opt("clean")))
            self.regenerate()
            if n and key == "clean":
                self._show_result("info", ("حماية الأكواد مفعّلة" if value else "أُوقفت حماية الأكواد") +
                                  " — طُبّق ذلك على الأسطر المتبقية ({}).".format(_iso(n)))
        else:
            self.regenerate()

    def set_option(self, key, value):
        """للاختبارات والأوامر: تغيير خيار من القائمة."""
        if key == "ph":
            self._ph_actions[int(value)].setChecked(True)
            self._set_opt("ph", int(value))
        else:
            self._opt_actions[key].setChecked(bool(value))

    def _on_system_toggled(self, on):
        self.sys_box.setVisible(on)
        self._save_prefs()
        self.regenerate()

    def _add_preset(self, text):
        cur = self.txt_system.toPlainText().strip()
        if text in cur:
            return
        self.txt_system.setPlainText((cur + "\n" + text).strip())

    def _on_prompt_option(self, *_):
        self._save_prefs()
        self.regenerate()

    def _on_batch_option(self, *_):
        self._save_prefs()
        if self.batch is not None and not self.batch.accepted:
            self.new_batch(keep_number=True)

    def _on_scope_changed(self, *_):
        self._save_prefs()
        self._reset_session()
        self.new_batch()

    def _open_context(self):
        try:
            self.win._show_ai_context_dialog()
        except Exception:
            _swallowed()
            return
        self.regenerate()

    # ── الجلسة ───────────────────────────────────────────────────
    def _reset_session(self):
        self._done = set()
        self._skipped = set()
        self._session_total = 0
        self._batch_no = 0
        self._entries_ref = self.entries

    def _selected(self):
        try:
            return self.win._get_selected_entry_indices()
        except Exception:
            _swallowed()
            return []

    def _candidates(self):
        try:
            prefixes = self.config.get("skip_prefixes", []) if self.config is not None else []
        except Exception:
            _swallowed()
            prefixes = []
        scope = self.cmb_scope.currentIndex()
        exclude = set(self._skipped)
        if scope != C.SCOPE_UNTRANSLATED:
            exclude |= self._done
        return C.candidates(self.entries, scope, self._selected() if scope == C.SCOPE_SELECTED else None,
                            prefixes or (), exclude)

    def _glossary(self):
        if not self.opt("terms"):
            return None
        try:
            from translation_engine.glossary import get_glossary
            return get_glossary()
        except Exception:
            _swallowed()
            return None

    def _context_lines(self):
        if not self.opt("context"):
            return []
        try:
            from translation_engine.ai_context import AIContextStore
            store = AIContextStore.from_config(self.config.get("ai_context", None))
            s = store.settings_for_file(getattr(self.win, "current_file", "") or "")
            if not s.enabled:
                return []
            return s.style_lines(self._lang_code())
        except Exception:
            _swallowed()
            return []

    def _lang_code(self):
        try:
            chat_code = C.chat_language_code(self.cmb_lang.currentText())
            if chat_code:
                return chat_code
            from translation_engine.translator import TranslationEngine
            return TranslationEngine.get_language_code(self.cmb_lang.currentText()) or "ar"
        except Exception:
            _swallowed()
            return "ar"

    def _same_language(self) -> bool:
        """هل اختار المستخدم لغة الهدف = لغة المصدر؟ (ينتج «from English to English»)"""
        try:
            from translation_engine.translator import TranslationEngine
            src = TranslationEngine.get_language_code(self.win.cmb_source.currentText())
            return bool(src) and src != "auto" and src == self._lang_code()
        except Exception:
            _swallowed()
            return False

    def _stale(self) -> bool:
        """هل تغيّر الملف من خارج النافذة (تراجع، تعديل يدوي) فصارت الدفعة المعروضة قديمة؟"""
        b = self.batch
        if b is None or b.accepted or self._repair:
            return False
        ents = self.entries
        untr = self.cmb_scope.currentIndex() == C.SCOPE_UNTRANSLATED
        for it in b.items:
            for i in it.members:
                if not 0 <= i < len(ents):
                    return True
                e = ents[i]
                if (e.get("translated") or "") != b.snapshot.get(i, ""):
                    return True
                if untr and e.get("status", "") in C.DONE_STATES:
                    return True
        return False

    def sync_with_file(self) -> bool:
        """تُستدعى عند عودة التركيز إلى النافذة: حدّث الدفعة إن تغيّر الملف من خارجها."""
        if self._entries_ref is not self.entries:
            self._reset_session()
            self.txt_response.clear()
            self.new_batch()
            return True
        ents = self.entries
        gone = {i for i in self._done
                if not (0 <= i < len(ents)) or ents[i].get("status", "") not in C.DONE_STATES}
        if gone or self._stale() or (self.batch is None and not self.txt_response.toPlainText().strip()
                                     and self._candidates()):
            self._done -= gone
            self.new_batch(keep_number=True)
            return True
        return False

    def _prompt_options(self) -> C.PromptOptions:
        src = ""
        try:
            src = self.win.cmb_source.currentText()
            from translation_engine.translator import TranslationEngine
            code = TranslationEngine.get_language_code(src)
            src = C.prompt_lang_name(src, code)
        except Exception:
            _swallowed()
        return C.PromptOptions(
            lang=self.cmb_lang.currentText(), lang_code=self._lang_code(), source_lang=src,
            style=self.cmb_style.currentIndex(),
            system=self.txt_system.toPlainText() if self.btn_system.isChecked() else "",
            context_lines=self._context_lines(), use_terms=bool(self.opt("terms")),
            format_mode=bool(self.opt("format")), codeblock=bool(self.opt("codeblock")))

    def new_batch(self, keep_number=False):
        """جهّز الدفعة التالية (أو أعد بناء الحالية إن لم يُقبل منها شيء)."""
        if self._entries_ref is not self.entries:
            self._reset_session()
        cand = self._candidates()
        if not keep_number or self._batch_no == 0:
            self._batch_no += 1
        self._session_total = len(cand) + len(self._done) + len(self._skipped - self._done)
        self._repair = False
        if not cand:
            self.batch = None
            self.txt_prompt.setPlainText("")
            self._update_header()
            if self._done:
                self._show_result("ok", "اكتملت الترجمة — لا توجد أسطر أخرى في النطاق المختار.")
            elif self.cmb_scope.currentIndex() == C.SCOPE_SELECTED:
                self._show_result("info", "حدّد أسطراً في الجدول ثم اضغط زر التوليد، أو اختر «غير المترجمة».")
            else:
                self._show_result("info", "لا توجد أسطر تحتاج ترجمة في النطاق المختار.")
            self._update_buttons()
            return None
        self.batch = C.build_batch(self.entries, cand, self.spn_batch.value(), C.Codec(int(self.opt("ph") or 0)),
                                   clean=bool(self.opt("clean")), dedupe=bool(self.opt("dedupe")),
                                   number=self._batch_no, glossary=self._glossary(),
                                   max_chars=self.budget(), use_keys=bool(self.opt("idkey")))
        # هل قلّص حدّ «حجم الردّ» الدفعة؟ (العدد من build_batch نفسها — المكررات المدموجة لا تُحسب)
        self._budget_trimmed = int(getattr(self.batch, "trimmed", 0) or 0)
        self.regenerate()
        if not self._done:
            self._show_result("info", "انسخ الطلب ({}) والصقه في محادثة جديدة، ثم انسخ الرد كاملاً "
                                      "واضغط «لصق وتطبيق» ({}).".format(_iso("Ctrl+Shift+C"), _iso("Ctrl+Shift+V"))
                              + ("\nتعذّرت صيغة المفتاح لهذه الدفعة ({}) — استُعملت الأرقام.".format(self.batch.keys_note)
                                 if self.opt("idkey") and not self.batch.use_keys else ""))
        return self.batch

    def _regen_clicked(self):
        """يعيد اختيار الأسطر (تحديد جديد في الجدول مثلاً) ما لم يُقبل شيء من الدفعة الحالية."""
        if self.batch is None or not self.batch.accepted:
            self.new_batch(keep_number=self.batch is not None)
        else:
            self.regenerate()

    def regenerate(self):
        if self.batch is None:
            if self._entries_ref is not self.entries or not self._done:
                return self.new_batch()
            return
        if self.opt("terms") and not self.batch.terms:
            self.batch.terms = C.glossary_terms(self._glossary(), [it.source for it in self.batch.items])
        elif not self.opt("terms"):
            self.batch.terms = []
        self.txt_prompt.setPlainText(C.build_prompt(self.batch, self._prompt_options(), repair=self._repair))
        self._update_header()
        self._update_buttons()

    def _update_header(self):
        b = self.batch
        if b is None:
            self.lbl_batch.setText("لا توجد دفعة")
        else:
            items = b.pending_items() if self._repair else b.items
            n_lines = sum(len(it.members) for it in items)
            parts = []
            if self._repair:
                parts.append("طلب إصلاح للدفعة {} — {}".format(_iso(b.number), _lines_ar(len(items))))
            else:
                parts.append("الدفعة {} — {}".format(_iso(b.number), _lines_ar(len(items))))
                dup = n_lines - len(items)
                if dup:
                    parts.append("التكرارات: {} (تُترجم مرة واحدة)".format(_iso(_fmt(dup))))
                trimmed = int(getattr(self, "_budget_trimmed", 0) or 0)
                if trimmed:
                    parts.append("قُصّرت لتناسب حجم الردّ ({}) — أُجّل {} إلى الدفعات التالية".format(
                        _iso(_fmt(self.budget())), _lines_ar(trimmed)))
            if self._same_language():
                parts.append("⚠ لغة الهدف هي لغة المصدر نفسها")
            if b.terms and self.opt("terms"):
                parts.append("{} من القاموس".format(
                    "مصطلح واحد" if len(b.terms) == 1 else "{} مصطلحات".format(_iso(len(b.terms)))))
            if self._context_lines():
                parts.append("مع سياق المشروع")
            if not b.clean:
                parts.append("بلا حماية أكواد")
            self.lbl_batch.setText(" · ".join(parts))
        total = max(self._session_total, len(self._done))
        done = len(self._done)
        self.prog.setRange(0, max(1, total))
        self.prog.setValue(done)
        self.lbl_progress.setText("تُرجم {} من {}".format(_iso(_fmt(done)), _iso(_fmt(total))) if total else "")

    def _update_buttons(self, *_):
        has_batch = self.batch is not None
        has_resp = bool(self.txt_response.toPlainText().strip())
        self.btn_copy.setEnabled(has_batch)
        self.btn_apply.setEnabled(has_batch and has_resp)
        self.btn_paste_apply.setEnabled(has_batch)
        self.btn_skip.setEnabled(has_batch)
        self.btn_regen.setEnabled(bool(self.entries))
        self.btn_undo.setEnabled(self._undo_available())

    # ── النتيجة ──────────────────────────────────────────────────
    def _show_result(self, kind, html_text):
        self.res.setProperty("kind", kind)
        self.res.style().unpolish(self.res)
        self.res.style().polish(self.res)
        ic = {"ok": ("check", "success"), "warn": ("info", "warning"),
              "err": ("x", "danger"), "info": ("info", "accent")}[kind]
        if _pixmap is not None:
            try:
                self.res_icon.setPixmap(_pixmap(ic[0], self._tok(ic[1]), 16))
            except Exception:
                _swallowed()
        self.res_text.setText('<div dir="rtl">{}</div>'.format(html_text))
        self.res.setVisible(True)

    def _status(self, msg):
        try:
            self.win._toast_or_status(msg)
        except Exception:
            _swallowed()
            try:
                self.win._set_status(msg)
            except Exception:
                _swallowed()

    # ── الإجراءات ────────────────────────────────────────────────
    def copy_prompt(self):
        txt = self.txt_prompt.toPlainText().strip()
        if not txt:
            return False
        QApplication.clipboard().setText(txt)
        self._show_result("info", "نُسخ الطلب — الصقه في {} أو {} أو {}، ثم انسخ الرد واضغط «لصق وتطبيق».".format(
            _iso("ChatGPT"), _iso("Gemini"), _iso("Claude")))
        self.txt_response.setFocus()
        return True

    def paste_and_apply(self):
        if self.batch is None:
            return None
        clip = QApplication.clipboard().text()
        if not clip.strip():
            self._show_result("warn", "الحافظة فارغة — انسخ رد النموذج أولاً.")
            return None
        if clip.strip() == self.txt_prompt.toPlainText().strip():
            self._show_result("warn", "الحافظة فيها الطلب نفسه — الصقه في المحادثة أولاً ثم انسخ الرد.")
            return None
        self.txt_response.setPlainText(clip)
        return self.apply_response()

    def apply_response(self):
        b = self.batch
        raw = self.txt_response.toPlainText()
        if b is None or not raw.strip():
            return None
        if self._entries_ref is not self.entries:
            self._show_result("err", "تغيّر الملف المفتوح — جُهّزت دفعة جديدة.")
            self._reset_session()
            self.new_batch()
            return None
        head = self.txt_prompt.toPlainText().strip()[:160]
        if head and head in raw:
            self._show_result("warn", "هذا هو الطلب نفسه وليس رد النموذج — الصق الطلب في المحادثة ثم انسخ الرد. "
                                      "لم يُكتب شيء.")
            return None
        res = C.parse_response(b, raw)
        if res.mismatch:
            self._show_result("err", ("أرقام الأسطر في الرد لا تطابق أرقام الدفعة (أرقام غريبة: {}، وأخرى ناقصة) — "
                                      "يبدو أن النموذج أعاد ترقيم الأسطر. لم يُكتب شيء؛ أعد إرسال الطلب.").format(
                _iso(", ".join(map(str, sorted(set(res.unexpected))[:8])))))
            return res
        if res.untranslated:
            self._show_result("err", ("أغلب الرد مطابق للنص الأصلي ({}) — يبدو أن النموذج لم يترجم. "
                                      "لم يُكتب شيء؛ أعد إرسال الطلب.").format(_lines_ar(res.same)))
            return res
        if res.format_failed:
            if res.unexpected:
                msg = ("الرد لا يخص هذه الدفعة (أرقام أسطر غير متوقعة: {}). "
                       "تأكّد أنك نسخت رد الطلب الأخير.").format(_iso(", ".join(map(str, sorted(set(res.unexpected))[:8]))))
            else:
                msg = "لم أجد أي سطر بالصيغة «{}|الترجمة» في الرد. انسخ الرد كاملاً (أو صندوق الكود)."
                msg = msg.format("المفتاح" if b.use_keys else "رقم")
            self._show_result("err", msg)
            return res
        C.absorb(b, res)
        applied = []
        self._kept = []
        strict_wait = False
        if self.opt("partial") or not b.pending:
            applied = self._commit(b.ready_to_commit())
        else:
            strict_wait = True
        self.txt_response.clear()

        if b.pending:
            # المعطوب ⇒ طلب إصلاح جاهز
            b.repair_round += 1
            self._repair = True
            self.regenerate()
            bad = C.problems_summary(b.problems, escape=html.escape)
            head = ("طُبّق {}. ".format(_lines_ar(len(applied))) if applied else
                    ("قُبل {} وينتظر اكتمال الدفعة (القبول الجزئي متوقف). ".format(_lines_ar(len(res.ok)))
                     if strict_wait and res.ok else ""))
            n_bad = len(b.pending)
            verb = "يحتاج" if n_bad == 1 else "يحتاجان" if n_bad == 2 else "تحتاج"
            msg = head + "{} {} إصلاحاً: {}".format(_lines_ar(n_bad), verb, bad)
            if self._kept:
                msg += " · تُركت الترجمة اليدوية في {}".format(_lines_ar(len(self._kept)))
            if self.chk_auto.isChecked():
                QApplication.clipboard().setText(self.txt_prompt.toPlainText())
                msg += " — <b>طلب الإصلاح في الحافظة</b>، الصقه في نفس المحادثة."
            else:
                msg += " — انسخ طلب الإصلاح."
            self._show_result("warn", msg)
        else:
            extra = []
            if res.unexpected:
                extra.append("تُجوهلت أرقام غير متوقعة: {}".format(_iso(", ".join(map(str, sorted(set(res.unexpected))[:6])))))
            if res.malformed:
                extra.append("تُجوهل {} بلا صيغة".format(_lines_ar(res.malformed)))
            if self._kept:
                extra.append("تُركت الترجمة اليدوية في {} (عُدّلت بعد نسخ الطلب)".format(_lines_ar(len(self._kept))))
            if res.same:
                extra.append("مطابق للأصل: {} — راجعه".format(_lines_ar(res.same)))
            msg = "طُبّق {} من الدفعة {} — {} للتراجع.".format(_lines_ar(len(applied)), _iso(b.number), _iso("Ctrl+Z"))
            if extra:
                msg += " (" + "، ".join(extra) + ")"
            nxt = self.new_batch()
            if nxt is not None:
                if self.chk_auto.isChecked():
                    QApplication.clipboard().setText(self.txt_prompt.toPlainText())
                    msg += " <b>الدفعة التالية في الحافظة</b> — الصقها في المحادثة."
                else:
                    msg += " جُهّزت الدفعة التالية."
                self._show_result("ok", msg)
            else:
                self._show_result("ok", msg + " اكتملت كل الأسطر في النطاق المختار.")
        self._update_header()
        self._update_buttons()
        return res

    def _post_fn(self):
        pp = getattr(getattr(self.win, "engine", None), "_post_processor", None)
        if pp is None:
            return None
        return lambda t, o: pp.process(t, o)

    def _commit(self, ids) -> List[int]:
        """اكتب الترجمات السليمة في الملف — خطوة تراجع واحدة لكل تطبيق."""
        b = self.batch
        if not ids or b is None:
            return []
        w = self.win
        entries = self.entries
        try:
            w._push_undo("مترجم المحادثة — الدفعة {}".format(b.number))
            stack = getattr(w, "_undo_stack", None)
            self._undo_token = stack[-1] if stack else None
        except Exception:
            _swallowed()
            self._undo_token = None
        post = self._post_fn()
        changed: List[int] = []
        reps = []
        kept: List[int] = []
        self._last_batch_no = b.number
        for num in ids:
            it = b.by_id[num]
            ch = C.apply_translation(entries, it, b.accepted[num], post, snapshot=b.snapshot, kept=kept)
            changed += ch
            if ch:
                reps.append(it.rep)
            b.committed.add(num)
        # نشر إلى التكرارات خارج النطاق (إن كان النشر التلقائي مفعّلاً)
        try:
            if getattr(w, "_auto_propagate_on", lambda: False)():
                from utils import analysis as AN
                idx = w._repetition_index()
                for r in reps:
                    changed += AN.propagate(entries, r, status=C.TRANSLATED_STATUS, index=idx)
        except Exception:
            _swallowed()
        changed = sorted(set(changed))
        self._kept = sorted(set(getattr(self, "_kept", []) or []) | set(kept))
        self._done |= set(changed)
        self._last_applied = changed
        if self.opt("tm"):
            self._tm_learn(reps)
        for fn, args in (("_refresh_counter", (changed,)), ("_mark_dirty", ()), ("_save_progress", ())):
            try:
                getattr(w, fn)(*args)
            except Exception:
                _swallowed()
        try:
            w.entries_model.notify_rows_changed(changed)
        except Exception:
            _swallowed()
        try:
            w._on_select()
        except Exception:
            _swallowed()
        self._status("مترجم المحادثة: طُبّقت {} ترجمة — Ctrl+Z للتراجع".format(len(changed)))
        return changed

    def _tm_learn(self, reps):
        w = self.win
        if not getattr(getattr(w, "engine", None), "tm_enabled", True):
            return 0
        try:
            tm = w._get_tm()
        except Exception:
            _swallowed()
            tm = None
        if tm is None:
            return 0
        src = "en"
        try:
            src = w._analysis_lang_codes()[0] or "en"
        except Exception:
            _swallowed()
        pairs = []
        for r in reps:
            e = self.entries[r]
            s, t = (e.get("value") or "").strip(), (e.get("translated") or "").strip()
            if s and t and s != t:
                pairs.append({"source": s, "target": t})
        if not pairs:
            return 0
        try:
            return tm.batch_add(pairs, src, self._lang_code(),
                                game=os.path.basename(getattr(w, "current_file", "") or ""))
        except Exception:
            _swallowed()
            return 0

    def skip_batch(self):
        b = self.batch
        if b is None:
            return
        for it in (b.pending_items() if self._repair else b.items):
            if it.id not in b.committed:
                self._skipped.update(it.members)
        n = len(b.pending if self._repair else b.items)
        self.txt_response.clear()
        self.new_batch()
        self._show_result("info", "تُخطّي {} — يمكنك ترجمتها لاحقاً (تعود عند فتح النافذة من جديد).".format(_lines_ar(n)))

    def _undo_available(self) -> bool:
        stack = getattr(self.win, "_undo_stack", None)
        return bool(stack) and self._undo_token is not None and stack[-1] is self._undo_token

    def undo_last(self):
        if not self._undo_available():
            self._show_result("warn", "عُدّل الملف بعد آخر دفعة — استعمل {} من النافذة الرئيسية.".format(_iso("Ctrl+Z")))
            self._update_buttons()
            return False
        try:
            self.win._undo()
        except Exception:
            _swallowed()
            return False
        self._undo_token = None
        n = len(self._last_applied)
        self._done -= set(self._last_applied)
        self._last_applied = []
        self.txt_response.clear()
        # الدفعة المُعادة تحمل رقمها الأول (كان الرقم يقفز بعد كل تراجع)
        self._batch_no = max(0, int(getattr(self, "_last_batch_no", self._batch_no) or 0) - 1)
        self.new_batch()
        self._show_result("info", "تم التراجع عن آخر دفعة ({}) — جُهّزت من جديد.".format(_lines_ar(n)))
        self._update_buttons()
        return True

    # ── دورة الحياة ──────────────────────────────────────────────
    def activate(self):
        if self._entries_ref is not self.entries:
            self._reset_session()
            self.new_batch()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, ev):
        self._save_prefs()
        super().closeEvent(ev)


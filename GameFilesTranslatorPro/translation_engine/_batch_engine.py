#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""محرك الترجمة الدفعية — كان جزءاً من TranslationEngine."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import re as _re
import time

from utils.errors import swallowed as _swallowed
from translation_engine import output_guard as _guard
from translation_engine import cancel as _cancel
from translation_engine import _cloud_pool
from translation_engine._translation_error import TranslationError

_NON_LETTER_RE = _re.compile(r'[\d\s\W]+$')
_ANY_LETTER_RE = _re.compile(r'[a-zA-Z\u0600-\u06FF]')


class _BatchEngineMixin:
    """محرك الترجمة الدفعية: التقطيع، المُهلة، الاستئناف، المعالجة المتوازية."""

    _BATCH_SEP = "\n||||\n"

    def _batch_concurrency(self) -> int:
        if _cloud_pool.in_cloud_worker():
            return 1
        fn = getattr(self, "effective_concurrency", None)
        return fn() if callable(fn) else 1

    def translate_batch(self, texts, progress_callback=None, status_callback=None, row_callback=None):
        """
        ترجمة دفعة بنظام الطلبات المجمّعة (Batch) مع توازي الطلبات السحابية.
        يدمج BATCH_SIZE سطر في طلب واحد بدل طلب لكل سطر.
        النتيجة: سرعة تصل 50x مقارنة بالطريقة الفردية.
        إذا كان batch_enabled=False يرجع للطريقة الفردية سطر بسطر.
        """
        # سبب الفشل يخصّ هذه العملية وحدها — يُصفَّر مع كل تشغيل جديد
        self.last_error = ""
        self.rejected = 0        # أسطر رُفض ناتجها كتالف محتمل (تُعلَّم ❌)
        self.untranslated = 0    # أسطر أعادها المزوّد كما هي دون ترجمة (تُعلَّم ❌)
        self.placeholder_repairs = 0   # أسطر أسقط النموذج فيها متغيّراً فأُعيد زرعه (🔶 متغيّر)
        self._breaker_reset()    # قاطع الأخطاء الدائمة يبدأ نظيفاً مع كل تشغيل

        # رمز إيقاف لهذا التشغيل: «إيقاف» يقطع الانتظار والطلب الجاري فوراً
        tok = _cancel.CancelToken()
        self._run_token = tok
        out = []
        with _cancel.scope(tok):
            try:
                if not self.batch_enabled:          # ── وضع فردي ──
                    return self._translate_batch_single(texts, progress_callback, status_callback,
                                                        row_callback, out=out)
                return self._translate_batch_run(texts, progress_callback, status_callback,
                                                 row_callback, out)
            except _cancel.TranslationStopped:
                # الأسطر التي لم تكتمل تبقى كما كانت (لا ❌) — تُستأنف لاحقاً
                if status_callback:
                    status_callback("توقفت الترجمة")
                return out
            finally:
                self._run_rate_gate = None
                if self._run_token is tok:
                    self._run_token = None

    def _prepare_batch(self, texts, start_i, batch_size, max_chars):
        """تجميع دفعة واحدة وحلّ التخطي وذاكرة الترجمة (TM) على خيط التنسيق."""
        total = len(texts)
        all_batch_items = []
        batch_items = []
        batch_texts = []
        immediate_rows = []
        char_count = 0
        next_i = start_i

        for j in range(start_i, min(start_i + batch_size, total)):
            item = texts[j]
            val = item.get("value", "")

            if item.get("status") == "skip":
                all_batch_items.append(item)
                next_i = j + 1
                continue

            if self.skip_prefixes and val:
                if any(val.lstrip().startswith(p) for p in self.skip_prefixes):
                    item["translated"] = val
                    item["status"] = "⏭️"
                    all_batch_items.append(item)
                    immediate_rows.append((j, item))
                    next_i = j + 1
                    continue

            if self.skip_key_prefixes:
                key = item.get("key", "")
                if any(key.startswith(p) for p in self.skip_key_prefixes):
                    item["translated"] = val
                    item["status"] = "⏭️"
                    all_batch_items.append(item)
                    immediate_rows.append((j, item))
                    next_i = j + 1
                    continue

            if not val or not val.strip():
                item["translated"] = val
                item["status"] = "⏭️"
                all_batch_items.append(item)
                next_i = j + 1
                continue

            if _NON_LETTER_RE.match(val) and not _ANY_LETTER_RE.search(val):
                item["translated"] = val
                item["status"] = "⏭️"
                all_batch_items.append(item)
                immediate_rows.append((j, item))
                next_i = j + 1
                continue

            if batch_texts and char_count + len(val) + 10 > max_chars:
                break

            force_retranslate = bool(str(item.get("translated") or "").strip())

            if not force_retranslate and self.tm_enabled and self._tm:
                tm_hit = self._tm.exact_match(
                    val, self.source_lang, self.target_lang)
                if tm_hit:
                    item["translated"] = tm_hit
                    item["status"] = "✅ TM"
                    all_batch_items.append(item)
                    immediate_rows.append((j, item))
                    next_i = j + 1
                    continue

            if not force_retranslate and self.tm_enabled and self.tm_fuzzy and self._tm:
                fuzzy_hits = self._tm.fuzzy_match(
                    val, self.source_lang, self.target_lang,
                    threshold=self.tm_fuzzy_threshold)
                if fuzzy_hits:
                    best = fuzzy_hits[0]
                    pct = int(best["ratio"] * 100)
                    item["translated"] = best["target"]
                    item["status"] = f"🔶 {pct}%"
                    item["fuzzy_ratio"] = best["ratio"]
                    item["fuzzy_source"] = best["source"]
                    all_batch_items.append(item)
                    immediate_rows.append((j, item))
                    next_i = j + 1
                    continue

            batch_items.append(item)
            batch_texts.append(val)
            all_batch_items.append(item)
            char_count += len(val) + len(self._BATCH_SEP)
            next_i = j + 1

        return next_i, all_batch_items, batch_items, batch_texts, immediate_rows

    def _split_protection_items(self, batch_texts):
        """فصل النصوص إلى: تخطي / عادي مجمّع / يحتاج حماية فردية."""
        needs_protection = []
        plain_texts = []
        plain_indices = []
        skip_indices = []

        if self.protection_enabled and self._protector:
            for k, txt in enumerate(batch_texts):
                p = self._protector.protector
                if p.should_skip(txt):
                    skip_indices.append(k)
                elif not p.needs_protection(txt):
                    plain_texts.append(txt)
                    plain_indices.append(k)
                else:
                    needs_protection.append((k, txt))
        else:
            plain_texts = list(batch_texts)
            plain_indices = list(range(len(batch_texts)))

        return skip_indices, plain_indices, plain_texts, needs_protection

    def done_status(self, source_text) -> str:
        """حالة سطر تُرجم للتوّ: ✅، أو «🔶 متغيّر» إن أسقط النموذج متغيّراً فأُعيد زرعه
        (موضعه تخمين ⇒ يراجعه المترجم، ولا يُحفظ في ذاكرة الترجمة)."""
        p = getattr(self, "_protector", None)
        try:
            if p is not None and p.was_repaired(source_text):
                self.placeholder_repairs = int(getattr(self, "placeholder_repairs", 0) or 0) + 1
                return p.REPAIRED_STATUS
        except Exception:
            _swallowed()
        return "✅"

    def _finalize_text(self, res, orig):
        if self._post_processor and res is not None:
            res = self._post_processor.process(res, original=orig)
        if self._glossary and res is not None:
            res = self._glossary.apply(res, original=orig)
        return res

    def _commit_batch(self, batch, translated, total, progress_callback, status_callback,
                      row_callback, partial_stop=False):
        """حفظ نتائج دفعة مكتملة (أو جزءاً منها عند الإيقاف) بالترتيب الدقيق."""
        all_batch_items = batch["all_items"]
        batch_items = batch["batch_items"]
        results = batch["results"]
        failed = batch["failed"]
        err_before = batch["err_before"]

        if not batch["batch_texts"]:
            if row_callback:
                for idx_r, item_r in batch["immediate_rows"]:
                    row_callback(idx_r, item_r)
            translated.extend(all_batch_items)
            done = len(translated)
            if progress_callback:
                progress_callback(done, total)
            return

        for k, (item, result) in enumerate(zip(batch_items, results, strict=True)):
            if k in failed:
                item["translated"] = ""
                item["status"] = "❌"
                continue
            if k in batch.get("skipped", ()):
                item["translated"] = item.get("value", "")
                item["status"] = "⏭️"
                continue
            if result is None and partial_stop:
                continue
            if result is None:
                # لا نكتب None أبداً في translated
                result = item.get("value", "")
                item["status"] = "❌"
            elif _guard.looks_untranslated(item.get("value", ""), result, self.target_lang):
                # جملة عادت كما هي: ليست ترجمة — لا ✅ ولا تُحفظ في الذاكرة
                self.untranslated = int(getattr(self, "untranslated", 0) or 0) + 1
                item["translated"] = ""
                item["status"] = "❌"
                continue
            else:
                item["status"] = self.done_status(item.get("value", ""))
            item["translated"] = result
            if result != item.get("value", ""):
                with self._lock:
                    self._cache[self.cache_key(item.get("value", ""))] = result

        if self.tm_enabled and self._tm:
            tm_data = [
                {"source": it.get("value", ""), "target": it.get("translated", "")}
                for it in all_batch_items
                if it.get("status") == "✅"
                and it.get("value", "").strip()
                and it.get("translated", "").strip()
            ]
            if tm_data:
                self._tm.batch_add(tm_data, self.source_lang, self.target_lang)

        translated.extend(all_batch_items)

        if row_callback:
            offset = len(translated) - len(all_batch_items)
            for k, item in enumerate(all_batch_items):
                if partial_stop and item.get("status") not in ("✅", "⏭️", "✅ TM") and not str(item.get("translated") or "").strip():
                    continue
                row_callback(offset + k, item)

        done = len(translated)
        if progress_callback:
            progress_callback(done, total)
        if status_callback and self.last_error == err_before and not partial_stop:
            last_key = batch_items[-1].get("key", "") if batch_items else ""
            status_callback(f"جارٍ الترجمة {done:,}/{total:,} — {last_key}")

    def _translate_batch_run(self, texts, progress_callback, status_callback, row_callback, out):
        self._stop_flag = False
        self._pause_flag = False
        total = len(texts)
        translated = out
        BATCH_SIZE = self.batch_size
        MAX_CHARS = 4000

        limit = self._batch_concurrency()
        if limit <= 1:
            return self._translate_batch_run_seq(
                texts, total, BATCH_SIZE, MAX_CHARS,
                progress_callback, status_callback, row_callback, translated,
            )
        return self._translate_batch_run_parallel(
            texts, total, BATCH_SIZE, MAX_CHARS, limit,
            progress_callback, status_callback, row_callback, translated,
        )

    def _translate_batch_run_seq(self, texts, total, batch_size, max_chars,
                                 progress_callback, status_callback, row_callback, translated):
        i = 0
        while i < total:
            if self._stop_flag:
                if status_callback:
                    status_callback("توقفت الترجمة")
                break

            while self._pause_flag:
                time.sleep(0.1)
                if self._stop_flag:
                    break

            next_i, all_batch_items, batch_items, batch_texts, immediate_rows = self._prepare_batch(
                texts, i, batch_size, max_chars
            )
            i = next_i

            if not batch_texts:
                batch = {
                    "all_items": all_batch_items,
                    "batch_items": batch_items,
                    "batch_texts": batch_texts,
                    "immediate_rows": immediate_rows,
                    "results": [],
                    "failed": set(),
                    "err_before": self.last_error,
                }
                self._commit_batch(batch, translated, total, progress_callback, status_callback, row_callback)
                continue

            if row_callback:
                for idx_r, item_r in immediate_rows:
                    row_callback(idx_r, item_r)

            err_before = self.last_error
            stopped = False
            results = [None] * len(batch_texts)
            failed = set()
            skipped = set()

            try:
                try:
                    skip_indices, plain_indices, plain_texts, needs_protection = (
                        self._split_protection_items(batch_texts)
                    )
                    skipped.update(skip_indices)
                    for k in skip_indices:
                        results[k] = batch_texts[k]

                    if plain_texts:
                        plain_items = [batch_items[k] for k in plain_indices]
                        with self.context_for(plain_items):
                            plain_results = self._translate_multi(plain_texts, plain_items)
                        for idx, res in zip(plain_indices, plain_results, strict=True):
                            results[idx] = self._finalize_text(res, batch_texts[idx])

                    try:
                        for k, txt in needs_protection:
                            with self.context_for([batch_items[k]]):
                                res = self._protector.translate_with_protection(
                                    txt, self._do_translate)
                            results[k] = self._finalize_text(res, txt)
                    except _cancel.TranslationStopped:
                        stopped = True

                except TranslationError as e:
                    if status_callback:
                        status_callback(f"فشلت الدفعة — إعادة المحاولة سطراً سطراً… ({e})")
                    self.last_error = str(e)
                    still_failing = 0
                    for k, item in enumerate(batch_items):
                        _cancel.check()
                        try:
                            val = item.get("value", "")
                            with self.context_for([item]):
                                results[k] = self.translate_text(
                                    val, bypass_cache=bool(str(item.get("translated") or "").strip())) if val.strip() else val
                            failed.discard(k)
                        except Exception:
                            _swallowed()
                            results[k] = ""
                            failed.add(k)
                            still_failing += 1
                    if batch_items and still_failing == len(batch_items) and status_callback:
                        status_callback("تعذّرت الترجمة: {}".format(self.last_error or e))

                except Exception as e:
                    _swallowed()
                    for k in range(len(batch_items)):
                        results[k] = ""
                        failed.add(k)
                    self.last_error = str(e)
                    if status_callback:
                        status_callback("تعذّرت الترجمة: {}".format(e))
                    _cancel.sleep(2)
            except _cancel.TranslationStopped:
                stopped = True

            batch = {
                "all_items": all_batch_items,
                "batch_items": batch_items,
                "batch_texts": batch_texts,
                "immediate_rows": immediate_rows,
                "results": results,
                "failed": failed,
                "skipped": skipped,
                "err_before": err_before,
            }
            self._commit_batch(
                batch, translated, total, progress_callback, status_callback, row_callback,
                partial_stop=stopped,
            )
            if stopped:
                raise _cancel.TranslationStopped()

            _cancel.sleep(self.delay_between_batches)

        return translated

    def _build_google_slices(self, plain_indices, plain_texts, plain_items):
        """تقسيم النصوص العادية لـ Google إلى شرائح متوازية ضمن نفس الحد."""
        max_lines = getattr(self, "_GOOGLE_BATCH_MAX_LINES", 40)
        max_chars = getattr(self, "_GOOGLE_BATCH_MAX_CHARS", 3500)
        eligible_fn = getattr(self, "_google_batch_eligible", None)

        slices = []
        c_idx, c_txt, c_itm, char_cnt = [], [], [], 0
        for idx, txt, itm in zip(plain_indices, plain_texts, plain_items):
            if eligible_fn is not None and not eligible_fn(txt):
                slices.append(([idx], [txt], [itm]))
                continue
            item_chars = len(txt) + 1
            if c_txt and (len(c_txt) >= max_lines or char_cnt + item_chars > max_chars):
                slices.append((c_idx, c_txt, c_itm))
                c_idx, c_txt, c_itm, char_cnt = [], [], [], 0
            c_idx.append(idx)
            c_txt.append(txt)
            c_itm.append(itm)
            char_cnt += item_chars
        if c_txt:
            slices.append((c_idx, c_txt, c_itm))
        return slices

    def _translate_batch_run_parallel(self, texts, total, batch_size, max_chars, limit,
                                      progress_callback, status_callback, row_callback, translated):
        tok = _cancel.current()
        gate = _cloud_pool.CloudRateGate(
            limit, min_gap=_cloud_pool.dispatch_gap_for(self.delay_between_batches, limit)
        )
        self._run_rate_gate = gate
        can_slice_google = (
            self.provider == "google"
            and "_translate_multi" not in self.__dict__
            and "_translate_multi_google" not in self.__dict__
        )

        next_idx = 0
        next_batch_id = 0
        commit_batch_id = 0
        batches = {}
        queued_units = []
        in_flight = {}
        max_in_flight = max(limit * 2, 2)
        max_buffered_batches = max(limit * 2, 4)

        def _make_batch(b_id, all_items, batch_items, batch_texts, immediate_rows):
            err_before = self.last_error
            results = [None] * len(batch_texts)
            units = []
            skipped = set()
            if batch_texts:
                skip_indices, plain_indices, plain_texts, needs_protection = (
                    self._split_protection_items(batch_texts)
                )
                skipped.update(skip_indices)
                for k in skip_indices:
                    results[k] = batch_texts[k]
                if plain_texts:
                    plain_items = [batch_items[k] for k in plain_indices]
                    if can_slice_google and len(plain_texts) > 1:
                        slices = self._build_google_slices(plain_indices, plain_texts, plain_items)
                    else:
                        slices = [(plain_indices, plain_texts, plain_items)]
                    for s_idx, s_txt, s_itm in slices:
                        units.append(("multi_slice", b_id, (s_idx, s_txt, s_itm)))
                for k, txt in needs_protection:
                    units.append(("prot_one", b_id, (k, txt, batch_items[k])))

            return {
                "id": b_id,
                "all_items": all_items,
                "batch_items": batch_items,
                "batch_texts": batch_texts,
                "immediate_rows": immediate_rows,
                "results": results,
                "failed": set(),
                "skipped": skipped,
                "pending": len(units),
                "fallback_indices": [],
                "fallback_announced": False,
                "fallback_failures": 0,
                "fallback_total": 0,
                "last_err": None,
                "err_before": err_before,
            }, units

        def _exec_unit(unit):
            kind, _b_id, payload = unit
            with _cloud_pool.worker_context(tok, gate):
                # خطأ دائم أوقف الإرسال: لا ننتظر دور بوابة المعدّل لكل سطر باقٍ
                self._breaker_check()
                with gate.slot():
                    if kind == "multi_slice":
                        s_idx, s_txt, s_itm = payload
                        with self.context_for(s_itm):
                            raw_list = self._translate_multi(s_txt, s_itm)
                        out_pairs = []
                        for idx_k, orig_t, res_t in zip(s_idx, s_txt, raw_list, strict=True):
                            out_pairs.append((idx_k, self._finalize_text(res_t, orig_t)))
                        gate.on_success()
                        return out_pairs
                    if kind == "prot_one":
                        k, txt, item = payload
                        with self.context_for([item]):
                            res_t = self._protector.translate_with_protection(
                                txt, self._do_translate)
                        final = self._finalize_text(res_t, txt)
                        gate.on_success()
                        return (k, final)
                    # fallback_one
                    k, item = payload
                    val = item.get("value", "")
                    if not val.strip():
                        gate.on_success()
                        return (k, val)
                    with self.context_for([item]):
                        res_t = self.translate_text(
                            val, bypass_cache=bool(str(item.get("translated") or "").strip()))
                    gate.on_success()
                    return (k, res_t)

        def _drain_ready_commits():
            nonlocal commit_batch_id
            for b_id in sorted(batches):
                b_any = batches[b_id]
                if b_any["pending"] == 0 and b_any["fallback_indices"]:
                    fb_idxs = b_any["fallback_indices"]
                    b_any["fallback_indices"] = []
                    b_any["fallback_total"] += len(fb_idxs)
                    b_any["pending"] += len(fb_idxs)
                    for k in fb_idxs:
                        queued_units.append(("fallback_one", b_any["id"], (k, b_any["batch_items"][k])))
            while commit_batch_id in batches and batches[commit_batch_id]["pending"] == 0:
                b = batches.pop(commit_batch_id)
                self._commit_batch(
                    b, translated, total, progress_callback, status_callback, row_callback
                )
                commit_batch_id += 1

        pool = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="cloud-tr")
        aborted_reason = None
        try:
            while True:
                _drain_ready_commits()

                if tok is not None and tok.cancelled:
                    aborted_reason = "cancelled"
                    break
                if self._stop_flag:
                    aborted_reason = "stopped"
                    break

                while self._pause_flag:
                    _cancel.sleep(0.1)
                    if self._stop_flag:
                        aborted_reason = "stopped"
                        break
                if aborted_reason:
                    break

                while (not queued_units and next_idx < total and len(batches) < max_buffered_batches):
                    nxt, all_items, b_items, b_texts, imm_rows = self._prepare_batch(
                        texts, next_idx, batch_size, max_chars
                    )
                    next_idx = nxt
                    b_id = next_batch_id
                    next_batch_id += 1
                    b_state, units = _make_batch(b_id, all_items, b_items, b_texts, imm_rows)
                    batches[b_id] = b_state
                    if units:
                        queued_units.extend(units)
                    else:
                        _drain_ready_commits()

                while queued_units and len(in_flight) < max_in_flight:
                    unit = queued_units.pop(0)
                    fut = pool.submit(_exec_unit, unit)
                    in_flight[fut] = unit
                    # تحضير مسبق لإبقاء جميع العمال مشغولين عندما تكون الدفعة وحدةً واحدة فقط
                    if (not queued_units and len(in_flight) < limit
                            and next_idx < total and len(batches) < max_buffered_batches):
                        nxt, all_items, b_items, b_texts, imm_rows = self._prepare_batch(
                            texts, next_idx, batch_size, max_chars
                        )
                        next_idx = nxt
                        b_id = next_batch_id
                        next_batch_id += 1
                        b_state, units = _make_batch(b_id, all_items, b_items, b_texts, imm_rows)
                        batches[b_id] = b_state
                        if units:
                            queued_units.extend(units)

                _drain_ready_commits()

                if not in_flight and not queued_units and next_idx >= total and commit_batch_id == next_batch_id:
                    break

                if not in_flight:
                    continue

                done, _ = wait(in_flight.keys(), timeout=0.05, return_when=FIRST_COMPLETED)
                for fut in done:
                    kind, b_id, payload = in_flight.pop(fut)
                    b = batches[b_id]
                    b["pending"] -= 1
                    try:
                        res_val = fut.result()
                    except _cancel.TranslationStopped:
                        aborted_reason = "cancelled"
                        continue
                    except TranslationError as e:
                        self.last_error = str(e)
                        b["last_err"] = e
                        if kind == "multi_slice":
                            s_idx, _s_txt, _s_itm = payload
                            if not b["fallback_announced"] and status_callback:
                                b["fallback_announced"] = True
                                status_callback(f"فشلت الدفعة — إعادة المحاولة سطراً سطراً… ({e})")
                            b["fallback_indices"].extend(s_idx)
                        elif kind == "prot_one":
                            k, _txt, _itm = payload
                            if not b["fallback_announced"] and status_callback:
                                b["fallback_announced"] = True
                                status_callback(f"فشلت الدفعة — إعادة المحاولة سطراً سطراً… ({e})")
                            b["fallback_indices"].append(k)
                        else:
                            k, _itm = payload
                            b["results"][k] = ""
                            b["failed"].add(k)
                            b["fallback_failures"] += 1
                            if b["pending"] == 0 and b["fallback_total"] and b["fallback_failures"] == b["fallback_total"]:
                                if status_callback:
                                    status_callback("تعذّرت الترجمة: {}".format(self.last_error or e))
                    except Exception as e:
                        _swallowed()
                        self.last_error = str(e)
                        b["last_err"] = e
                        if kind == "multi_slice":
                            s_idx, _s_txt, _s_itm = payload
                            for idx_k in s_idx:
                                b["results"][idx_k] = ""
                                b["failed"].add(idx_k)
                        elif kind == "prot_one":
                            k, _txt, _itm = payload
                            b["results"][k] = ""
                            b["failed"].add(k)
                        else:
                            k, _itm = payload
                            b["results"][k] = ""
                            b["failed"].add(k)
                            b["fallback_failures"] += 1
                        if status_callback:
                            status_callback("تعذّرت الترجمة: {}".format(e))
                    else:
                        if kind == "multi_slice":
                            for idx_k, final_t in res_val:
                                b["results"][idx_k] = final_t
                        else:
                            k, final_t = res_val
                            b["results"][k] = final_t

                if aborted_reason:
                    break
        except _cancel.TranslationStopped:
            aborted_reason = "cancelled"
        finally:
            if aborted_reason:
                for fut in list(in_flight):
                    fut.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                self._run_rate_gate = None
            else:
                pool.shutdown(wait=True)
                self._run_rate_gate = None

        if aborted_reason:
            # التزم بتثبيت الدفعات المكتملة ثم أي نتائج جزئية من رأس الطابور
            while commit_batch_id in batches and batches[commit_batch_id]["pending"] == 0:
                b = batches.pop(commit_batch_id)
                self._commit_batch(
                    b, translated, total, progress_callback, status_callback, row_callback,
                    partial_stop=True,
                )
                commit_batch_id += 1
            if commit_batch_id in batches:
                b = batches.pop(commit_batch_id)
                if any(r is not None for r in b["results"]) or not b["batch_texts"]:
                    self._commit_batch(
                        b, translated, total, progress_callback, status_callback, row_callback,
                        partial_stop=True,
                    )
            if aborted_reason == "cancelled":
                raise _cancel.TranslationStopped()
            if status_callback:
                status_callback("توقفت الترجمة")
            return translated

        return translated

    def _translate_batch_single(self, texts, progress_callback=None, status_callback=None, row_callback=None,
                                out=None):
        """الطريقة الفردية — سطر بسطر (متوازية للسحابة عند cloud_concurrency > 1)."""
        self._stop_flag = False
        self._pause_flag = False
        total = len(texts)
        translated = out if out is not None else []
        limit = self._batch_concurrency()
        if limit <= 1:
            return self._translate_batch_single_seq(
                texts, total, progress_callback, status_callback, row_callback, translated
            )
        return self._translate_batch_single_parallel(
            texts, total, limit, progress_callback, status_callback, row_callback, translated
        )

    def _resolve_single_local(self, item):
        """تطبيق قواعد التخطي وTM لسطر واحد على خيط التنسيق.
        يُرجع (handled: bool, force_retranslate: bool)."""
        if item.get("status") == "skip":
            return True, False

        original = item.get("value", "")
        if self.skip_prefixes and original:
            if any(original.lstrip().startswith(p) for p in self.skip_prefixes):
                item["translated"] = original
                item["status"] = "⏭️"
                return True, False

        if self.skip_key_prefixes:
            key = item.get("key", "")
            if any(key.startswith(p) for p in self.skip_key_prefixes):
                item["translated"] = original
                item["status"] = "⏭️"
                return True, False

        if not original or not original.strip():
            item["translated"] = original
            item["status"] = "⏭️"
            return True, False

        force_retranslate = bool(str(item.get("translated") or "").strip())
        if not force_retranslate and self.tm_enabled and self._tm:
            tm_hit = self._tm.exact_match(
                original, self.source_lang, self.target_lang)
            if tm_hit:
                item["translated"] = tm_hit
                item["status"] = "✅ TM"
                return True, False

        if not force_retranslate and self.tm_enabled and self.tm_fuzzy and self._tm:
            fuzzy_hits = self._tm.fuzzy_match(
                original, self.source_lang, self.target_lang,
                threshold=self.tm_fuzzy_threshold)
            if fuzzy_hits:
                best = fuzzy_hits[0]
                pct = int(best["ratio"] * 100)
                item["translated"] = best["target"]
                item["status"] = f"🔶 {pct}%"
                item["fuzzy_ratio"] = best["ratio"]
                item["fuzzy_source"] = best["source"]
                return True, False

        return False, force_retranslate

    def _translate_batch_single_seq(self, texts, total, progress_callback, status_callback,
                                    row_callback, translated):
        for i, item in enumerate(texts):
            if self._stop_flag:
                if status_callback:
                    status_callback("توقفت الترجمة")
                break

            while self._pause_flag:
                time.sleep(0.1)
                if self._stop_flag:
                    break

            handled, force_retranslate = self._resolve_single_local(item)
            if not handled:
                original = item.get("value", "")
                try:
                    with self.context_for([item]):
                        item["translated"] = self.translate_text(original, bypass_cache=force_retranslate)
                    item["status"] = self.done_status(original)
                except TranslationError as e:
                    item["translated"] = ""
                    item["status"] = "❌"
                    self.last_error = str(e)
                    if status_callback:
                        status_callback("تعذّرت الترجمة: {}".format(e))
                except Exception as e:
                    _swallowed()
                    item["translated"] = ""
                    item["status"] = "❌"
                    self.last_error = str(e)
                    if status_callback:
                        status_callback("تعذّرت الترجمة: {}".format(e))
                    _cancel.sleep(2)

            translated.append(item)
            if row_callback:
                row_callback(i, item)
            if progress_callback:
                progress_callback(i + 1, total)
            if status_callback:
                status_callback("جارٍ الترجمة {:,}/{:,} — {}".format(
                    i + 1, total, item.get("key", "")))

            if item.get("status") not in ("skip", "⏭️", "✅ TM"):
                if (i + 1) % self.batch_size == 0:
                    _cancel.sleep(self.delay_between_batches)
                else:
                    _cancel.sleep(0.1)

        return translated

    def _translate_batch_single_parallel(self, texts, total, limit, progress_callback,
                                         status_callback, row_callback, translated):
        tok = _cancel.current()
        gate = _cloud_pool.CloudRateGate(
            limit, min_gap=_cloud_pool.dispatch_gap_for(self.delay_between_batches, limit)
        )
        self._run_rate_gate = gate
        max_in_flight = max(limit * 2, 2)
        slots = {}
        in_flight = {}
        next_i = 0
        commit_i = 0

        def _run_one(item, force_retranslate):
            original = item.get("value", "")
            with _cloud_pool.worker_context(tok, gate):
                self._breaker_check()
                with gate.slot():
                    with self.context_for([item]):
                        res = self.translate_text(original, bypass_cache=force_retranslate)
                gate.on_success()
                return res

        def _drain():
            nonlocal commit_i
            while commit_i in slots and slots[commit_i]["ready"]:
                slot = slots.pop(commit_i)
                item = slot["item"]
                translated.append(item)
                if row_callback:
                    row_callback(commit_i, item)
                if progress_callback:
                    progress_callback(commit_i + 1, total)
                if status_callback and not slot["had_error"]:
                    status_callback("جارٍ الترجمة {:,}/{:,} — {}".format(
                        commit_i + 1, total, item.get("key", "")))
                commit_i += 1

        pool = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="cloud-tr")
        aborted_reason = None
        try:
            while True:
                _drain()
                if tok is not None and tok.cancelled:
                    aborted_reason = "cancelled"
                    break
                if self._stop_flag:
                    aborted_reason = "stopped"
                    break

                while self._pause_flag:
                    _cancel.sleep(0.1)
                    if self._stop_flag:
                        aborted_reason = "stopped"
                        break
                if aborted_reason:
                    break

                while next_i < total and len(in_flight) < max_in_flight and (next_i - commit_i) < max_in_flight * 2:
                    item = texts[next_i]
                    handled, force_retranslate = self._resolve_single_local(item)
                    if handled:
                        slots[next_i] = {"item": item, "ready": True, "had_error": False}
                        next_i += 1
                        _drain()
                    else:
                        slots[next_i] = {"item": item, "ready": False, "had_error": False}
                        fut = pool.submit(_run_one, item, force_retranslate)
                        in_flight[fut] = next_i
                        next_i += 1

                _drain()
                if commit_i >= total and not in_flight:
                    break
                if not in_flight:
                    continue

                done, _ = wait(in_flight.keys(), timeout=0.05, return_when=FIRST_COMPLETED)
                for fut in done:
                    idx_i = in_flight.pop(fut)
                    slot = slots[idx_i]
                    item = slot["item"]
                    try:
                        item["translated"] = fut.result()
                        item["status"] = self.done_status(item.get("value", ""))
                    except _cancel.TranslationStopped:
                        aborted_reason = "cancelled"
                        continue
                    except TranslationError as e:
                        item["translated"] = ""
                        item["status"] = "❌"
                        slot["had_error"] = True
                        self.last_error = str(e)
                        if status_callback:
                            status_callback("تعذّرت الترجمة: {}".format(e))
                    except Exception as e:
                        _swallowed()
                        item["translated"] = ""
                        item["status"] = "❌"
                        slot["had_error"] = True
                        self.last_error = str(e)
                        if status_callback:
                            status_callback("تعذّرت الترجمة: {}".format(e))
                    slot["ready"] = True

                if aborted_reason:
                    break
        except _cancel.TranslationStopped:
            aborted_reason = "cancelled"
        finally:
            if aborted_reason:
                for fut in list(in_flight):
                    fut.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                self._run_rate_gate = None
            else:
                pool.shutdown(wait=True)
                self._run_rate_gate = None

        if aborted_reason:
            _drain()
            if aborted_reason == "cancelled":
                raise _cancel.TranslationStopped()
            if status_callback:
                status_callback("توقفت الترجمة")
            return translated

        return translated

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الواجهة الخلفية لـ Google Translate — كانت جزءاً من TranslationEngine."""

import requests
import threading
from translation_engine import cancel as _cancel
from translation_engine import _cloud_pool
from translation_engine._translation_error import TranslationError


class _GoogleBackendMixin:
    """مزيج الواجهة الخلفية لـ Google Translate (جلسة مشتركة، محاولات، دفعات)."""

    _GOOGLE_TIMEOUT = (8, 25)

    _GOOGLE_RETRIES = 2

    @staticmethod
    def _google_extract_result(data):
        """استخراج النص من أكثر من صيغة رد تستخدمها نقاط Google."""
        # صيغة dj=1: {"sentences": [{"trans": "..."}, ...]}
        if isinstance(data, dict):
            sentences = data.get("sentences")
            if isinstance(sentences, list):
                parts = []
                for item in sentences:
                    if isinstance(item, dict) and item.get("trans") is not None:
                        parts.append(str(item["trans"]))
                result = "".join(parts)
                if result:
                    return result

            # بعض الخدمات الوسيطة تعيد data.translations
            try:
                translations = data["data"]["translations"]
                parts = [str(x.get("translatedText", "")) for x in translations
                         if isinstance(x, dict)]
                result = "".join(parts)
                if result:
                    return result
            except (KeyError, TypeError):
                pass

        # الصيغة القديمة: [[ [translated, original, ...], ... ], ...]
        if isinstance(data, list) and data and isinstance(data[0], list):
            parts = []
            for segment in data[0]:
                if isinstance(segment, list) and segment and segment[0] is not None:
                    parts.append(str(segment[0]))
            result = "".join(parts)
            if result:
                return result

        raise TranslationError("Google: unexpected response format")

    _google_session = None

    _google_owned_session = None

    _google_session_tls = threading.local()

    _google_session_lock = threading.Lock()

    @staticmethod
    def _new_google_session():
        s = requests.Session()
        s.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/140.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json,text/plain,*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
        })
        return s

    @classmethod
    def _get_google_session(cls):
        # إذا حقن اختبارٌ جلسةً مخصّصة على cls._google_session نُرجعها كما هي
        with cls._google_session_lock:
            if cls._google_session is not None and cls._google_session is not cls._google_owned_session:
                return cls._google_session
        sess = getattr(cls._google_session_tls, "session", None)
        if sess is None:
            sess = cls._new_google_session()
            cls._google_session_tls.session = sess
            with cls._google_session_lock:
                if cls._google_session is None:
                    cls._google_owned_session = sess
                    cls._google_session = sess
        return sess

    def _google_http(self, text):
        """
        طلب Google خام (نص واحد) مع fallback بين ثلاث نقاط نهاية.

        يعيد النص المترجم كما هو من Google. لا يُطبَّق هنا أي حماية/معالجة.
        """
        src = self.source_lang or "auto"
        tgt = self.target_lang or "ar"

        # Google يستخدم zh-CN/zh-TW، بينما بقية اللغات في قائمتنا ISO-639-1 غالبًا.
        lang_map = {"zh": "zh-CN", "zh-cn": "zh-CN", "zh-tw": "zh-TW"}
        src = lang_map.get(str(src).lower(), src)
        tgt = lang_map.get(str(tgt).lower(), tgt)

        endpoints = [
            "https://translate.googleapis.com/translate_a/single",
            "https://translate.google.com/translate_a/single",
            "https://clients5.google.com/translate_a/t",
        ]

        session = self._get_google_session()
        errors = []
        net_fail = False

        for endpoint in endpoints:
            for attempt in range(self._GOOGLE_RETRIES + 1):
                try:
                    params = {
                        "client": "gtx",
                        "sl": src,
                        "tl": tgt,
                        "dt": "t",
                    }
                    if endpoint.endswith("/t"):
                        params["client"] = "dict-chrome-ex"
                    params["q"] = text

                    # GET مناسب للنصوص القصيرة. للنصوص الطويلة نستخدم POST
                    # لتجنب تجاوز حد طول URL.
                    if len(text) <= 1500:
                        response = session.get(
                            endpoint, params=params,
                            timeout=self._GOOGLE_TIMEOUT,
                        )
                    else:
                        post_params = dict(params)
                        post_params.pop("q", None)
                        response = session.post(
                            endpoint, params=post_params, data={"q": text},
                            timeout=self._GOOGLE_TIMEOUT,
                        )

                    if response.status_code == 200:
                        try:
                            data = response.json()
                        except ValueError as exc:
                            raise TranslationError(
                                "Google: invalid JSON response ({})".format(exc)
                            )
                        result = self._google_extract_result(data).strip()
                        if result:
                            return result
                        raise TranslationError("Google: empty translation response")

                    # 429 = تجاوز الحد. نحترم Retry-After إن وُجد ونبلّغ بوابة التوازي.
                    if response.status_code == 429:
                        errors.append("{} HTTP 429 (rate limit)".format(endpoint))
                        wait = 0.8 * (2 ** attempt)
                        try:
                            headers = getattr(response, "headers", None) or {}
                            wait = max(wait, float(headers.get("Retry-After", 0)))
                        except (TypeError, ValueError):
                            pass
                        _cloud_pool.notify_rate_limit(wait)
                        if attempt < self._GOOGLE_RETRIES:
                            _cancel.sleep(min(wait, 30))
                            continue
                        break

                    if response.status_code in (500, 502, 503, 504):
                        errors.append("{} HTTP {}".format(endpoint, response.status_code))
                        if attempt < self._GOOGLE_RETRIES:
                            _cancel.sleep(0.8 * (2 ** attempt))
                            continue
                        break

                    # 401/403 أو أي رمز آخر: انتقل لنقطة النهاية التالية
                    errors.append("{} HTTP {}".format(endpoint, response.status_code))
                    break

                except requests.exceptions.ProxyError as exc:
                    raise TranslationError(
                        "Google: فشل الاتصال عبر البروكسي (تحقق من إعدادات "
                        "HTTP_PROXY / HTTPS_PROXY): {}".format(exc)
                    )
                except requests.exceptions.SSLError as exc:
                    raise TranslationError(
                        "Google: خطأ شهادة SSL — قد يكون البروكسي/برنامج الحماية "
                        "يعترض الاتصال. التفاصيل: {}".format(exc)
                    )
                except requests.exceptions.ConnectionError:
                    # لا اتصال: الانتقال للعنوان التالي هو إعادة المحاولة. كان يُنتظر
                    # ويُعاد 3 مرات لكل عنوان (≈10 ث لكل سطر بلا إنترنت).
                    errors.append("{}: connection error".format(endpoint))
                    net_fail = True
                    break
                except requests.exceptions.Timeout:
                    errors.append("{}: timeout".format(endpoint))
                    if attempt < self._GOOGLE_RETRIES:
                        _cancel.sleep(0.8 * (2 ** attempt))
                        continue
                    break
                except requests.RequestException as exc:
                    errors.append("{}: {}".format(endpoint, exc))
                    break
                except TranslationError as exc:
                    errors.append(str(exc))
                    break

        detail = "; ".join(errors[-6:])
        if any("429" in e for e in errors):
            head, cat = ("Google Translate: Google يرفض الطلبات مؤقتاً (طلبات كثيرة من عنوانك) — "
                         "انتظر دقائق، أو قلّل «الطلبات المتزامنة»، أو اختر مزوّداً آخر."), "quota"
        elif net_fail or any("timeout" in e for e in errors):
            head, cat = "Google Translate: تعذّر الاتصال — تحقّق من الإنترنت.", "network"
        else:
            head, cat = "Google Translate: فشل الطلب — تحقّق من الاتصال أو أن Google لم يحظر الطلبات.", "provider"
        raise TranslationError("{} (تفاصيل: {})".format(head, detail), category=cat)

    def _translate_google(self, text):
        """
        ترجمة Google لنص واحد — واجهة متوافقة مع بقية المزوّدين.
        """
        return self._google_http(text)

    _GOOGLE_BATCH_MAX_LINES = 40

    _GOOGLE_BATCH_MAX_CHARS = 3500

    @staticmethod
    def _google_batch_eligible(text):
        """سطر يمكن تجميعه: نص غير فارغ بلا أسطر حقيقية داخله."""
        if not isinstance(text, str) or not text.strip():
            return False
        return "\n" not in text and "\r" not in text

    def _translate_multi_google(self, texts):
        """
        ترجمة قائمة نصوص عبر Google في طلبات مجمّعة (مع توازي المقاطع عند التفعيل).
        - الأسطر العادية تُرسل مجموعة مفصولة بـ ‎\n‎.
        - إن اختلف عدد المقاطع راجعةً (دمج/حذف سطر) نعيد ترجمة تلك الدفعة فردياً.
        - النصوص التي تحتوي أسطراً حقيقية تُترجم فردياً.
        """
        results = [None] * len(texts)
        tasks = []  # [("single", idx, text) | ("chunk", [idx...], [text...])]

        chunk, chunk_idx, char_count = [], [], 0

        def flush_to_tasks():
            nonlocal char_count
            if not chunk:
                return
            if len(chunk) == 1:
                tasks.append(("single", chunk_idx[0], chunk[0]))
            else:
                tasks.append(("chunk", list(chunk_idx), list(chunk)))
            chunk.clear()
            chunk_idx.clear()
            char_count = 0

        for i, t in enumerate(texts):
            if not self._google_batch_eligible(t):
                tasks.append(("single", i, t))
                continue
            item_chars = len(t) + 1
            if chunk and (len(chunk) >= self._GOOGLE_BATCH_MAX_LINES or
                          char_count + item_chars > self._GOOGLE_BATCH_MAX_CHARS):
                flush_to_tasks()
            chunk.append(t)
            chunk_idx.append(i)
            char_count += item_chars
        flush_to_tasks()

        limit = self.effective_concurrency() if hasattr(self, "effective_concurrency") else 1
        gate = self._active_rate_gate() if hasattr(self, "_active_rate_gate") else None
        delay = float(getattr(self, "delay_between_batches", 0.5) or 0.0)
        can_parallel = limit > 1 and len(tasks) > 1 and not _cloud_pool.in_cloud_worker()

        def _exec_task(task):
            kind = task[0]
            if kind == "single":
                _, idx, raw_txt = task
                return [(idx, self._do_translate_raw(raw_txt))]
            _, idxs, grp = task
            safe = [
                self._protect_newlines(c)
                if any(lit in c for lit in self._ESCAPE_MAP) else c
                for c in grp
            ]
            joined = "\n".join(safe)
            try:
                translated = self._guarded_call(self._google_http, joined)
            except TranslationError:
                translated = None
            parts = translated.split("\n") if translated is not None else []
            if len(parts) == len(grp) and all(
                    p.strip() or not c.strip()
                    for p, c in zip(parts, grp)):
                return [(idx, self._restore_newlines(p)) for idx, p in zip(idxs, parts)]
            # تراجع آمن: عند التشغيل من خيط التنسيق يمكننا التوازي في التراجع،
            # وداخل العامل يُنفَّذ فردياً بسلام.
            if limit > 1 and len(grp) > 1 and not _cloud_pool.in_cloud_worker():
                return _cloud_pool.parallel_map(
                    list(zip(idxs, grp)),
                    lambda pair: (pair[0], self._do_translate_raw(pair[1])),
                    limit=limit,
                    gate=gate,
                    is_stopped=lambda: bool(getattr(self, "_stop_flag", False)),
                )
            return [(idx, self._do_translate_raw(c)) for idx, c in zip(idxs, grp)]

        if can_parallel:
            if gate is None:
                gate = _cloud_pool.CloudRateGate(
                    limit, min_gap=_cloud_pool.dispatch_gap_for(delay, limit)
                )
            pairs_list = _cloud_pool.parallel_map(
                tasks,
                _exec_task,
                limit=limit,
                gate=gate,
                is_stopped=lambda: bool(getattr(self, "_stop_flag", False)),
            )
            for pairs in pairs_list:
                for idx, val in pairs:
                    results[idx] = val
        else:
            for ti, task in enumerate(tasks):
                for idx, val in _exec_task(task):
                    results[idx] = val
                if task[0] == "chunk" and ti < len(tasks) - 1:
                    _cancel.sleep(max(0.0, min(delay, 0.35)))

        # أي خانة بقيت فارغة (نص فارغ أصلاً) → كما هي
        for i, t in enumerate(texts):
            if results[i] is None:
                results[i] = t
            elif isinstance(results[i], str):
                # مسار «سطراً سطراً» كان يُسقط المسافات الطرفية للأصل
                results[i] = self._restore_edge_ws(t, results[i])
        return results

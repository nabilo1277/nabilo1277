
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«المزوّدون ومفاتيح API» — إدارة كل مزوّدي الترجمة من مكان واحد.

ما يراه المستخدم:
  • يساراً: كل المزوّدين مجمّعين (مجاني · ترجمة آلية · ذكاء اصطناعي سحابي · محلي)
    ولكل واحد نقطة حالة وسطر واضح: «متصل · 0.8 ث» / «بلا مفتاح» / «فشل: المفتاح مرفوض».
  • يميناً: تفاصيل المزوّد المختار —
      المفتاح (مخفي افتراضياً · إظهار · لصق · مسح) + فحص فوري لشكل المفتاح
      + «احصل على مفتاح ↗» و«التوثيق ↗»،
      عنوان الخادم (للمحلي/المخصّص)، النموذج + «جلب النماذج» من المزوّد مباشرة،
      «اختبار الاتصال» في الخلفية (زمن الاستجابة + حصة DeepL المتبقية)،
      «استخدمه للترجمة».
  • أسفل: أين تُحفظ المفاتيح (مشفّرة خارج config.json) + «حفظ» / «إلغاء».

المنطق كله خارج Qt: translation_engine/provider_registry.py · ai_providers.py ·
utils/provider_settings.py · utils/secret_store.py.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import Callable

from PySide6.QtCore import QRect, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QStyle, QStyledItemDelegate,
)

from translation_engine import provider_registry as R
from utils import provider_settings as PS

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

TITLE = "المزوّدون ومفاتيح API"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
ROLE_PID = Qt.UserRole + 1
ROLE_HEADER = Qt.UserRole + 2


def _iso(text: str) -> str:
    return _LRI + str(text) + _PDI


def _secs(ms: int) -> str:
    return "{:.1f} ث".format(ms / 1000.0) if ms >= 1000 else "{} ms".format(int(ms))


# ══════════════════════════════════════════════════════════════════
#  عامل خلفية عام (اختبار · جلب النماذج)
# ══════════════════════════════════════════════════════════════════

_LIVE_WORKERS = set()   # مراجع حتى لا يُحذف الخيط قبل انتهائه حتى لو أُغلقت النافذة


class _Worker(QThread):
    done = Signal(object)
    failed = Signal(object)

    def __init__(self, fn: Callable[[], object]):
        super().__init__(None)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as exc:   # يُعرض بالعربية في الواجهة
            _swallowed()
            self.failed.emit(exc)


def _run_async(fn, on_done, on_fail):
    w = _Worker(fn)
    _LIVE_WORKERS.add(w)
    w.done.connect(on_done)
    w.failed.connect(on_fail)
    w.finished.connect(lambda: _LIVE_WORKERS.discard(w))
    w.start()
    return w


def shutdown_workers(timeout_ms: int = 2000) -> None:
    """فصل إشارات خيوط اختبار الاتصال/النماذج وانتظار إنهائها قبل خروج Qt."""
    for w in list(_LIVE_WORKERS):
        try:
            for sig_name in ("done", "failed"):
                sig = getattr(w, sig_name, None)
                if sig is not None:
                    try:
                        sig.disconnect()
                    except (RuntimeError, TypeError):
                        _swallowed()
            if hasattr(w, "isRunning") and w.isRunning():
                w.quit()
                w.wait(timeout_ms)
        except RuntimeError:
            _swallowed()
        except Exception:
            _swallowed()
        finally:
            _LIVE_WORKERS.discard(w)


def describe_error(exc) -> tuple:
    """(رسالة عربية, تفاصيل تقنية)."""
    cat = getattr(exc, "category", "")
    detail = str(exc)
    if cat:
        return R.error_ar(cat), detail
    low = detail.lower()
    if "timed out" in low or "timeout" in low:
        return R.error_ar("timeout"), detail
    if "connection" in low or "network" in low or "refused" in low:
        return R.error_ar("network"), detail
    return "فشل الاختبار.", detail


# ══════════════════════════════════════════════════════════════════
#  رسم عناصر القائمة
# ══════════════════════════════════════════════════════════════════

class _ProviderDelegate(QStyledItemDelegate):
    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg

    def sizeHint(self, option, index):
        if index.data(ROLE_HEADER):
            return QSize(200, 30)
        return QSize(200, 50)

    def paint(self, p: QPainter, option, index):
        tk = self.dlg._tk
        p.save()
        r = option.rect
        if index.data(ROLE_HEADER):
            f = QFont(option.font)
            f.setPointSizeF(max(7.5, f.pointSizeF() - 1))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(tk["text3"]))
            p.drawText(r.adjusted(14, 8, -8, 0), _LEFT, index.data(Qt.DisplayRole))
            p.restore()
            return
        pid = index.data(ROLE_PID)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(tk["sel"] if selected else tk["bg4"]))
            p.drawRoundedRect(r.adjusted(6, 2, -6, -2), 8, 8)
        color, line = self.dlg._status_for(pid)
        # نقطة الحالة
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(r.left() + 18, r.top() + 15, 9, 9)
        # الاسم
        spec = R.get(pid)
        f = QFont(option.font)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(tk["sel_text"] if selected else tk["text"]))
        name_rect = QRect(r.left() + 36, r.top() + 6, r.width() - 44, 20)
        name = spec.label if spec else pid
        p.drawText(name_rect, _LEFT, name)
        # شارة «حالي»
        if pid == self.dlg._current_pid:
            fm = QFontMetrics(f)
            x = name_rect.left() + fm.horizontalAdvance(name) + 8
            f2 = QFont(option.font)
            f2.setPointSizeF(max(7.0, f2.pointSizeF() - 1.5))
            p.setFont(f2)
            fm2 = QFontMetrics(f2)
            txt = "قيد الاستخدام"
            w = fm2.horizontalAdvance(txt) + 12
            badge = QRect(x, name_rect.top() + 2, w, 16)
            if badge.right() < r.right() - 6:
                p.setBrush(QColor(tk["accent"]))
                p.drawRoundedRect(badge, 8, 8)
                p.setPen(QColor(tk["on_accent"]))
                p.drawText(badge, Qt.AlignCenter, txt)
        # سطر الحالة
        f3 = QFont(option.font)
        f3.setPointSizeF(max(7.0, f3.pointSizeF() - 1))
        p.setFont(f3)
        p.setPen(QColor(tk["text2"] if selected else tk["text3"]))
        sub = QRect(r.left() + 36, r.top() + 26, r.width() - 44, 18)
        p.drawText(sub, _LEFT, QFontMetrics(f3).elidedText(line, Qt.ElideRight, sub.width()))
        p.restore()


# ══════════════════════════════════════════════════════════════════
#  النافذة
# ══════════════════════════════════════════════════════════════════


class ProviderTesterMixin:
    """اختبار الاتصال + جلب النماذج — تُدمج في `ProvidersDialog`."""

    def _show_result(self, kind: str, text: str, detail: str = "", usage=None):
        tk = self._tk
        # نوع غير معروف (خطأ مطبعي في مستدعٍ) لا يجب أن يُسقط النافذة: يسقط إلى "info".
        color, soft, ic = {
            "ok": (tk["success"], tk.get("success_soft", tk["bg3"]), "check"),
            "fail": (tk["danger"], tk.get("danger_soft", tk["bg3"]), "x"),
            "busy": (tk["accent"], tk.get("accent_soft", tk["bg3"]), "loader"),
            "info": (tk["text2"], tk["bg3"], "info"),
        }.get(kind, (tk["text2"], tk["bg3"], "info"))
        self.res.setStyleSheet("QFrame#PResult {{ background:{}; border:1px solid {}; border-radius:10px; }}"
                               .format(soft, color))
        if _pixmap is not None:
            self.res_icon.setPixmap(_pixmap(ic, color, 18))
        self.res_text.setText(text)
        self.res_text.setStyleSheet("font-weight:600; background:transparent; color:{};".format(
            tk["text"]))
        self.res_detail.setText(detail)
        self.res_detail.setVisible(bool(detail))
        if usage and usage.get("character_limit"):
            used, lim = usage["character_count"], usage["character_limit"]
            self.usage_bar.setRange(0, lim)
            self.usage_bar.setValue(min(used, lim))
            self.usage_bar.setVisible(True)
        else:
            self.usage_bar.setVisible(False)
        self.res.setVisible(True)

    def _show_last_status(self):
        st = PS.get_status(self.config, self._pid)
        pend, saved = self._pending[self._pid], self._saved[self._pid]
        if not st or pend.get("key", "") != saved.get("key", "") and self._pid not in self._session_tests:
            self.res.setVisible(False)
            return
        if st.get("ok"):
            self._show_result("ok", "آخر اختبار ناجح — {}".format(PS.ago_ar(st.get("ts", 0))),
                              "زمن الاستجابة: {}".format(_iso(_secs(st.get("ms", 0)))))
        else:
            self._show_result("fail", "آخر اختبار فشل — {}".format(PS.ago_ar(st.get("ts", 0))),
                              st.get("msg", ""))

    def _update_busy_ui(self):
        busy = self._busy.get(self._pid)
        self.btn_test.setEnabled(busy is None)
        self.btn_models.setEnabled(busy is None)
        self.btn_test.setText("جارٍ الاختبار…" if busy == "test" else "اختبار الاتصال")
        self.btn_models.setText("جارٍ الجلب…" if busy == "models" else "جلب النماذج")

    # ── الاختبار ─────────────────────────────────────────────────
    def _test_callable(self, pid: str):
        """دالة بلا Qt تُنفَّذ في الخلفية — تُعيد dict النتيجة."""
        spec = R.get(pid)
        vals = dict(self._pending[pid])
        key, model = vals.get("key", ""), vals.get("model", "")
        url = vals.get("url", "") or spec.base_url

        if spec.group == R.FREE:
            def run_free():
                import time
                from translation_engine.translator import TranslationEngine
                t0 = time.perf_counter()
                eng = TranslationEngine()
                try:
                    eng.set_provider(spec.label)
                    eng.set_languages("en", "ar")
                    out = eng._do_translate_raw("Ready")
                    return {"sample": out, "latency_ms": int((time.perf_counter() - t0) * 1000),
                            "usage": None}
                finally:
                    close = getattr(eng, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            _swallowed()
            return run_free

        def run():
            from translation_engine import ai_providers as A
            m = model
            picked = ""
            if spec.has_models and not m and spec.url_editable:
                models = A.list_models(pid, api_key=key, base_url=url)
                if not models:
                    raise A.AIProviderError(spec.label, "No models are loaded on the server.",
                                            category="model")
                m = picked = models[0]
            if pid == "lm_studio":
                base = url.rstrip("/")
                base = base if base.endswith("/v1") else base + "/v1"
                import time
                t0 = time.perf_counter()
                client = A.ChatCompletionsClient("LM Studio", base, "", key_required=False)
                if not m:
                    ms = client.list_models()
                    m = picked = ms[0] if ms else ""
                sample = client.translate("Ready", source_lang="en", target_lang="ar", model=m,
                                          for_test=True)
                res = {"sample": sample, "latency_ms": int((time.perf_counter() - t0) * 1000),
                       "usage": None}
            else:
                res = A.check_provider(pid, api_key=key, model=m, base_url=url)
            res["picked_model"] = picked
            return res
        return run

    def _test(self):
        pid = self._pid
        if not pid or self._busy.get(pid):
            return
        spec = R.get(pid)
        if spec.needs_key and not self._pending[pid].get("key"):
            self._show_result("fail", "أدخل المفتاح أولاً.", "اضغط «احصل على مفتاح» لفتح صفحة المزوّد.")
            return
        self._busy[pid] = "test"
        self._update_busy_ui()
        self._repaint_list()
        self._show_result("busy", "جارٍ الاتصال بـ {}…".format(spec.label),
                          "طلب صغير لترجمة كلمة واحدة — لا يستهلك تقريباً شيئاً من الرصيد.")
        _run_async(self._test_callable(pid),
                   lambda res, p=pid: self._on_test_ok(p, res),
                   lambda exc, p=pid: self._on_test_fail(p, exc))

    def _alive(self) -> bool:
        try:
            self.objectName()
            return True
        except RuntimeError:
            return False

    def _on_test_ok(self, pid, res):
        if not self._alive():
            return
        self._busy.pop(pid, None)
        self._session_tests.add(pid)
        ms = int(res.get("latency_ms") or 0)
        PS.set_status(self.config, pid, True, "", ms)
        picked = res.get("picked_model") or ""
        if picked:
            self._pending[pid]["model"] = picked
        if pid == self._pid:
            if picked:
                self._loading = True
                self.cmb_model.setEditText(picked)
                self._loading = False
                self._update_dirty()
            sample = (res.get("sample") or "").strip()
            detail = "الرد: «{}» · زمن الاستجابة {}".format(sample[:60], _iso(_secs(ms)))
            if picked:
                detail += " · النموذج: {}".format(_iso(picked))
            usage = res.get("usage")
            if usage and usage.get("character_limit"):
                used, lim = usage["character_count"], usage["character_limit"]
                detail += "\nاستُخدم {} من {} حرف هذا الشهر — المتبقي {}.".format(
                    _iso("{:,}".format(used)), _iso("{:,}".format(lim)), _iso("{:,}".format(max(0, lim - used))))
            self._show_result("ok", "متصل — {} يعمل.".format(R.label_for(pid)), detail, usage)
            self._update_busy_ui()
        self._repaint_list()

    def _on_test_fail(self, pid, exc):
        if not self._alive():
            return
        self._busy.pop(pid, None)
        self._session_tests.add(pid)
        msg, detail = describe_error(exc)
        PS.set_status(self.config, pid, False, msg, 0)
        if pid == self._pid:
            self._show_result("fail", msg, detail)
            self._update_busy_ui()
        self._repaint_list()

    # ── جلب النماذج ──────────────────────────────────────────────
    def _fetch_models(self):
        pid = self._pid
        if not pid or self._busy.get(pid):
            return
        spec = R.get(pid)
        vals = dict(self._pending[pid])
        if spec.needs_key and not vals.get("key"):
            self._show_result("fail", "أدخل المفتاح أولاً لجلب النماذج المتاحة لحسابك.")
            return
        self._busy[pid] = "models"
        self._update_busy_ui()
        self._repaint_list()
        url = vals.get("url", "") or spec.base_url

        def run():
            from translation_engine import ai_providers as A
            return A.list_models(pid, api_key=vals.get("key", ""), base_url=url)

        _run_async(run, lambda res, p=pid: self._on_models(p, res),
                   lambda exc, p=pid: self._on_models_fail(p, exc))

    def _on_models(self, pid, models):
        if not self._alive():
            return
        self._busy.pop(pid, None)
        models = list(models or [])
        self._models_cache[pid] = models
        if pid == self._pid:
            cur = self._pending[pid].get("model", "")
            self._loading = True
            self.cmb_model.clear()
            items = list(models)
            if cur and cur not in items:
                items.insert(0, cur)
            self.cmb_model.addItems(items)
            if not cur and models:
                cur = models[0]
                self._pending[pid]["model"] = cur
            self.cmb_model.setEditText(cur)
            self._loading = False
            self._update_model_note()
            self._update_dirty()
            self._update_busy_ui()
            if models:
                self._show_result("info", "جُلب {} نموذجاً — اختر من القائمة.".format(_iso(len(models))))
                self.cmb_model.showPopup()
            else:
                self._show_result("info", "لم يُرجع المزوّد أي نموذج.",
                                  "للخوادم المحلية: تأكّد أن نموذجاً محمّلاً في LM Studio/Ollama.")
        self._repaint_list()

    def _on_models_fail(self, pid, exc):
        if not self._alive():
            return
        self._busy.pop(pid, None)
        if pid == self._pid:
            msg, detail = describe_error(exc)
            self._show_result("fail", "تعذّر جلب النماذج — " + msg, detail)
            self._update_busy_ui()
        self._repaint_list()

    # ── استخدام/حفظ ──────────────────────────────────────────────
    def _use_current(self):
        pid = self._pid
        if not pid:
            return
        ok_now = True
        spec = R.get(pid)
        if spec.needs_key and not self._pending[pid].get("key"):
            ok_now = False
        if not ok_now:
            self._show_result("fail", "أدخل المفتاح واحفظه أولاً.")
            return
        if self._changed():
            if not self._save(close=False):
                return
        self._current_pid = pid
        self.use_requested.emit(spec.label)
        self.btn_use.setEnabled(False)
        self.btn_use.setText("قيد الاستخدام")
        self._repaint_list()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عميل الترجمة المحلية — يكلّم العامل (worker.py) في عملية فرعية منفصلة.

القواعد التي تحمي البرنامج:
  • **لا استيراد لـ ctranslate2 هنا**: العميل يعرف فقط كيف يُشغّل عملية ويتكلّم معها.
    لو الحزمة غير مثبّتة يظل البرنامج يعمل ويشرح النقص بالعربية.
  • **العامل يموت وحده**: نفاد الذاكرة يقتل العملية الفرعية لا الواجهة. العميل يكتشف
    الموت، يعيد التشغيل مرة واحدة، ثم يرفع `LocalNMTError` بالعربية.
  • **مهلة صريحة**: لا انتظار أبدي. سطر واحد قصير على جهاز بطيء أبطأ من 3 دقائق؟
    شيء خطأ — نُبلّغ بدل أن نتجمّد.
  • بلا خيوط ولا إشارات Qt: استدعاء متزامن، والواجهة تستدعيه من مسارها المعتاد.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os
import subprocess
import sys
import threading
from typing import Dict, List, Optional, Sequence, Tuple

from .specs import (DEFAULT_MODEL_ID, ModelError, get_spec,
                    missing_files, model_dir)

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
# وسام يعالجه main.py قبل Qt لتشغيل download_cli بلا فتح نسخة واجهة جديدة في EXE.
DOWNLOAD_WORKER_FLAG = "--local-nmt-download"
DEFAULT_TIMEOUT = 180.0          # ثانية للدفعة الواحدة
START_TIMEOUT = 120.0            # ثانية لأول ردّ (يشمل تحميل النموذج في الذاكرة)


class LocalNMTError(Exception):
    """خطأ ترجمة محلية — رسالته عربية وجاهزة للعرض."""


# ══════════════════════════════════════════════════════════════════
#  فحص الاعتماديات
# ══════════════════════════════════════════════════════════════════

def deps_status() -> Dict[str, str]:
    """{اسم الحزمة: الإصدار أو "" إن كانت مفقودة} — لا يرفع استثناء أبداً."""
    out: Dict[str, str] = {}
    for mod, pkg in (("ctranslate2", "ctranslate2"), ("tokenizers", "tokenizers"),
                     ("sentencepiece", "sentencepiece")):
        try:
            m = __import__(mod)
            out[pkg] = getattr(m, "__version__", "?")
        except Exception:
            _swallowed()
            out[pkg] = ""
    return out


def deps_ready(argos: bool = False) -> Tuple[bool, str]:
    """(جاهز؟, سبب عربي). حزم Argos تحتاج sentencepiece بدل tokenizers."""
    st = deps_status()
    need = ("ctranslate2", "sentencepiece") if argos else ("ctranslate2", "tokenizers")
    missing = [p for p in need if not st.get(p)]
    if missing:
        return False, ("ينقص تثبيت: {}. من «مدير النماذج» اضغط «ثبّت الاعتماديات» "
                       "أو نفّذ: pip install {}".format(" · ".join(missing), " ".join(missing)))
    return True, ""


def frozen() -> bool:
    """هل نعمل داخل نسخة مجمّعة (EXE)؟"""
    return bool(getattr(sys, "frozen", False))


#: كل اعتماديات الترجمة المحلية (NLLB يحتاج tokenizers · Argos يحتاج sentencepiece).
LOCAL_DEPS = ("ctranslate2", "tokenizers", "sentencepiece")


def pip_install_command(user: bool = False, argos: bool = False) -> List[str]:
    """أمر التثبيت الجاهز (يُشغَّل في عملية فرعية من الواجهة).

    كان يثبّت `ctranslate2` و`tokenizers` فقط، فمن نزّل حزمة Argos وضغط
    «ثبّت الاعتماديات» يبقى عالقاً: الحزمة تحتاج `sentencepiece` ولا أحد يثبّتها.
    الآن يُثبّت الثلاثة (sentencepiece صغير ~1 ميغا) ما لم يُطلب NLLB وحده.
    """
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade",
           "--disable-pip-version-check", "--no-input"]
    if user:
        cmd.append("--user")
    pkgs = ["ctranslate2>=3.22", "sentencepiece>=0.1.99", "tokenizers"] if argos \
        else ["ctranslate2>=3.22", "tokenizers", "sentencepiece>=0.1.99"]
    return cmd + pkgs


def pip_reason() -> str:
    """سبب تعذّر التثبيت التلقائي، أو "" إن كان ممكناً."""
    if frozen():
        return ("هذه نسخة مجمّعة (EXE) ولا تحتوي مفسّر بايثون، فلا يمكن تثبيت الحزم "
                "من داخل البرنامج. ثبّتها من نسخة بايثون على جهازك ثم شغّل البرنامج "
                "منها، أو استخدم النسخة المحمولة التي تشمل الاعتماديات.")
    return ""


# ══════════════════════════════════════════════════════════════════
#  العميل
# ══════════════════════════════════════════════════════════════════

class LocalNMTClient:
    """جلسة واحدة مع عامل ترجمة محلي."""

    def __init__(self, model_id: str = DEFAULT_MODEL_ID, root: Optional[str] = None,
                 python_exe: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT,
                 flavor: str = "nllb"):
        self.model_id = (model_id or DEFAULT_MODEL_ID).strip().lower()
        self.flavor = (flavor or "nllb").strip().lower()
        self.root = root
        self.python_exe = python_exe or sys.executable
        self.timeout = float(timeout)
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._requests = 0
        self._restarts = 0

    # ── الحالة ───────────────────────────────────────────────────
    @property
    def model_path(self) -> str:
        if self.flavor == "argos":
            from . import argos as A
            return A.package_dir(self.model_id, self.root)
        return model_dir(self.model_id, self.root)

    def available(self) -> Tuple[bool, str]:
        """(جاهز للعمل؟, سبب عربي)."""
        if self.flavor == "argos":
            from . import argos as A
            ok, why = A.verify_installed(self.model_id, self.root)
            if not ok:
                return False, ("حزمة Argos غير مثبّتة ({}). افتح «حزم Argos» في مدير "
                               "النماذج ونزّلها.".format(why))
            ok2, why2 = deps_ready(argos=True)
            if not ok2:
                return False, why2
            return True, ""
        try:
            get_spec(self.model_id)
        except ModelError as exc:
            return False, str(exc)
        ok, why = deps_ready()
        if not ok:
            return False, why
        left = missing_files(self.model_id, self.root)
        if left:
            return False, ("النموذج غير محمّل ({} ملف ناقص). افتح «مدير النماذج» "
                           "ونزّل {}.".format(len(left), get_spec(self.model_id).label))
        return True, ""

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def stats(self) -> Dict[str, int]:
        return {"requests": self._requests, "restarts": self._restarts}

    # ── العملية ─────────────────────────────────────────────────
    def worker_command(self) -> List[str]:
        """أمر تشغيل العامل — يختلف بين التشغيل العادي والنسخة المجمّعة (EXE).

        في EXE لا يوجد مفسّر بايثون مستقل، فالبرنامج نفسه يعيد تشغيل ذاته بالوسم
        `--nllb-worker` (يعالجه main.py قبل تحميل Qt).
        """
        args = ["--model-path", self.model_path, "--model-id", self.model_id,
                "--flavor", self.flavor]
        if getattr(sys, "frozen", False):
            return [sys.executable, "--nllb-worker"] + args
        return [self.python_exe, WORKER] + args

    def _start(self) -> None:
        ok, why = self.available()
        if not ok:
            raise LocalNMTError(why)
        cmd = self.worker_command()
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"          # ويندوز: لولاها يفشل العربية على الأنبوب
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                bufsize=1, env=env)
        except OSError as exc:
            raise LocalNMTError("تعذّر تشغيل عامل الترجمة المحلية: {}".format(exc)) from exc

        hello = self._send({"t": "ping"}, timeout=START_TIMEOUT)
        if hello.get("t") != "pong":
            self.close()
            raise LocalNMTError("عامل الترجمة لم يستجب للفحص الأولي.")

    def _send(self, payload: Dict, timeout: Optional[float] = None) -> Dict:
        """يكتب طلباً ويقرأ رداً واحداً. أي خلل ⇒ LocalNMTError عربية."""
        if self._proc is None or self._proc.poll() is not None:
            raise LocalNMTError("عامل الترجمة المحلية غير مشغّل.")
        try:
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise LocalNMTError("انقطع الاتصال بعامل الترجمة ({}).".format(exc)) from exc

        result: List[str] = []
        error: List[str] = []

        def _read():
            try:
                line = self._proc.stdout.readline()
                if not line:
                    error.append("انتهى عامل الترجمة بلا ردّ.")
                else:
                    result.append(line)
            except Exception as exc:                     # noqa: BLE001
                _swallowed()
                error.append(str(exc))

        t = threading.Thread(target=_read, daemon=True)
        t.start()
        t.join(timeout or self.timeout)
        if t.is_alive():
            self.close()                                 # لا نترك عملية معلّقة
            raise LocalNMTError("تجاوزت الترجمة المحلية المهلة ({:.0f} ثانية) — أُوقف "
                                "العامل. جرّب نموذجاً أصغر أو دفعة أقل.".format(timeout or self.timeout))
        if error:
            raise LocalNMTError(error[0])
        try:
            return json.loads(result[0])
        except (ValueError, IndexError) as exc:
            raise LocalNMTError("ردّ غير مفهوم من عامل الترجمة.") from exc

    # ── الترجمة ─────────────────────────────────────────────────
    def translate(self, texts: Sequence[str], src: str = "en", tgt: str = "ar",
                  beam: int = 1, max_batch: int = 32) -> List[str]:
        """يترجم قائمة نصوص (دفعة واحدة حقيقية) ويُرجع نفس الطول والترتيب."""
        lines = list(texts)
        if not lines:
            return []
        with self._lock:
            if not self.alive:
                self._start()
            self._requests += 1
            try:
                reply = self._send({"t": "translate", "src": src, "tgt": tgt,
                                    "lines": lines, "beam": beam,
                                    "max_batch": max_batch})
            except LocalNMTError:
                # محاولة واحدة بعد إعادة التشغيل (العامل قد يكون مات بنفاد الذاكرة)
                if self._restarts < 1:
                    self._restarts += 1
                    self.close()
                    self._start()
                    reply = self._send({"t": "translate", "src": src, "tgt": tgt,
                                        "lines": lines, "beam": beam,
                                        "max_batch": max_batch})
                else:
                    raise
        if reply.get("t") == "error":
            raise LocalNMTError(reply.get("error") or "خطأ غير معروف في الترجمة المحلية.")
        out = reply.get("lines")
        if not isinstance(out, list) or len(out) != len(lines):
            raise LocalNMTError("عدد النتائج لا يطابق عدد الأسطر — أُلغيت الدفعة.")
        return [str(x) for x in out]

    def close(self) -> None:
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            if p.poll() is None:
                try:
                    p.stdin.write('{"t":"quit"}\n')
                    p.stdin.flush()
                except Exception:                        # noqa: BLE001
                    _swallowed()
                p.wait(timeout=3)
        except Exception:                                # noqa: BLE001
            _swallowed()
        if p.poll() is None:
            try:
                p.kill()
            except Exception:                            # noqa: BLE001
                _swallowed()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def __del__(self):                                   # pragma: no cover
        try:
            self.close()
        except Exception:
            _swallowed()


# ══════════════════════════════════════════════════════════════════
#  جلسة مشتركة (يستعملها المحرك)
# ══════════════════════════════════════════════════════════════════

_shared: Dict[Tuple[str, Optional[str], str], LocalNMTClient] = {}
_shared_lock = threading.Lock()


def get_client(model_id: str = DEFAULT_MODEL_ID, root: Optional[str] = None,
               flavor: str = "nllb") -> LocalNMTClient:
    """عميل مشترك لكل (نموذج, مجلد, نوع) — تحميل النموذج يحدث مرة واحدة."""
    key = ((model_id or DEFAULT_MODEL_ID).strip().lower(), root, (flavor or "nllb").lower())
    with _shared_lock:
        c = _shared.get(key)
        if c is None:
            c = LocalNMTClient(model_id, root, flavor=flavor)
            _shared[key] = c
        return c


def translate_argos(texts: Sequence[str], src: str = "en", tgt: str = "ar",
                    root: Optional[str] = None) -> List[str]:
    """ترجمة عبر حزمة Argos المثبّتة لهذا الاتجاه (أو خطأ عربي يشرح النقص)."""
    from . import argos as A
    key = A.find_pair(src, tgt, root)
    if not key:
        have = ", ".join(A.available_pairs(root)) or "لا شيء"
        raise LocalNMTError("لا توجد حزمة Argos لهذا الاتجاه ({}→{}). المثبّت: {}. "
                            "افتح «حزم Argos» في مدير النماذج.".format(
                                A.norm_code(src), A.norm_code(tgt), have))
    return get_client(key, root, flavor="argos").translate(texts, src=src, tgt=tgt)


def argos_readiness(src: str = "en", tgt: str = "ar",
                    root: Optional[str] = None) -> Tuple[bool, str]:
    """(جاهز للترجمة؟, سبب عربي واضح) — فحص قبل بدء الترجمة بلا تشغيل أي عملية.

    الفرق عن `translate_argos` أنه لا يرفع استثناءً: يُرجع سبباً جاهزاً للعرض،
    حتى لا يقف المستخدم أمام خانات ❌ بلا تفسير.
    """
    from . import argos as A
    ok, why = deps_ready(argos=True)
    if not ok:
        return False, why
    a, b = A.norm_code(src), A.norm_code(tgt)
    key = A.find_pair(a, b, root)
    if key:
        ok2, why2 = A.verify_installed(key, root)
        if not ok2:
            return False, ("حزمة Argos ({}) موجودة لكنها ناقصة: {}. احذفها من «حزم Argos» "
                           "ثم نزّلها من جديد.".format("{}→{}".format(a, b), why2))
        return True, ""
    have = A.available_pairs(root)
    if have:
        return False, ("لا توجد حزمة Argos للاتجاه {}→{}. المثبّت عندك: {}. "
                       "افتح «حزم Argos» في مدير النماذج ونزّل الحزمة المطلوبة "
                       "(أو اعكس اتجاه الترجمة).").format(a, b, " · ".join(have))
    return False, ("لم تُثبّت أي حزمة Argos بعد — ولا حزمة للاتجاه {}→{}. "
                   "افتح «حزم Argos» في مدير النماذج ونزّل الحزمة (نحو 88 ميغا) "
                   "أو ثبّت ملف ‎.argosmodel‎ تملكه.").format(a, b)


def nllb_readiness(model_id: str = DEFAULT_MODEL_ID,
                   root: Optional[str] = None) -> Tuple[bool, str]:
    """(جاهز؟, سبب عربي) للنموذج المحلي NLLB — بلا تشغيل العملية."""
    try:
        return LocalNMTClient(model_id, root).available()
    except Exception as exc:                             # noqa: BLE001
        _swallowed()
        return False, "تعذّر فحص النموذج المحلي: {}".format(exc)


def translate_batch(texts: Sequence[str], model_id: str = DEFAULT_MODEL_ID,
                    src: str = "en", tgt: str = "ar", root: Optional[str] = None) -> List[str]:
    """اختصار: ترجمة دفعة بالنموذج المحلي."""
    return get_client(model_id, root).translate(texts, src=src, tgt=tgt)


def shutdown() -> None:
    """يُغلق كل العمّال — يُنادى عند إغلاق البرنامج."""
    with _shared_lock:
        clients = list(_shared.values())
        _shared.clear()
    for c in clients:
        try:
            c.close()
        except Exception:                                # noqa: BLE001
            _swallowed()

# -*- coding: utf-8 -*-
"""
قراءة/كتابة ملفات JSON التي يعدّلها المستخدم (القاموس، «ما لا يُترجم»، التجاوزات) — 3.8.2.

المشكلة القديمة: ملف تالف (انقطاع كهرباء أثناء الحفظ مثلاً) كان يُقرأ «فارغاً» بصمت،
ثم أول حفظ يكتب فوقه ⇒ ضاعت كل مصطلحات المستخدم بلا أي رسالة.

  write_json(path, data)   كتابة ذرّية (ملف مؤقت ← fsync ← os.replace) مع ‎.bak‎ من آخر ملف سليم.
                           يرمي الاستثناء — المستدعي يقرّر (عادةً errors.save_failed).
  read_json(path, expect)  ← (data, problem, writable):
                             • الملف غير موجود ⇒ (None, "", True)
                             • سليم ⇒ (data, "", True)
                             • تالف (JSON مكسور) ⇒ نسخة منه باسم ‎.corrupt-<وقت>‎ (لا يُحذف شيء)، ثم
                               ‎.bak‎ إن سلم ⇒ (data_from_bak, رسالة, True) وإلا (None, رسالة, True)
                             • **تعذّرت قراءته** (مقفل/بلا صلاحية — ليس تالفاً) ⇒ (None, رسالة, False):
                               لا يجوز الكتابة فوقه، فقد يكون سليماً.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time


def _load(path, expect):
    with open(path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if expect is not None and not isinstance(data, expect):
        raise ValueError("بنية غير متوقعة ({} بدل {})".format(type(data).__name__, expect.__name__))
    return data


def is_valid(path: str, expect=None) -> bool:
    try:
        _load(path, expect)
        return True
    except Exception:            # noqa: BLE001 — هذا هو السؤال نفسه: هل الملف سليم؟, S110
        return False


def read_json(path: str, expect=dict, what: str = "الملف"):
    if not path or not os.path.exists(path):
        return None, "", True
    try:
        return _load(path, expect), "", True
    except OSError as exc:       # مقفل/بلا صلاحية — ليس دليلاً على التلف
        return None, "تعذّرت قراءة ملف {} ({}) — لن يُكتب فوقه في هذه الجلسة. أعد تشغيل البرنامج.".format(
            what, _brief(exc)), False
    except Exception as exc:     # noqa: BLE001 — JSON مكسور: يُبلَّغ في الرسالة المُرجعة, S110
        kept = _keep_aside(path)
        bak = path + ".bak"
        if os.path.exists(bak):
            try:
                data = _load(bak, expect)
                return data, "ملف {} تالف ({}) — استُعيدت آخر نسخة سليمة. {}.".format(
                    what, _brief(exc), kept), True
            except Exception:    # noqa: BLE001, S110 — الرسالة البديلة أدناه تشرح الحالتين, S110
                pass             # noqa: S110 — الرسالة البديلة أدناه تشرح الحالتين
        return None, "ملف {} تالف ({}) ولا نسخة سليمة منه — بدأ البرنامج بالافتراضي. {}.".format(
            what, _brief(exc), kept), True


def _keep_aside(path: str) -> str:
    """نسخة من الملف التالف — مرة واحدة لكل محتوى (لا نسخ متكرّرة لنفس الملف)."""
    import glob
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        for old in glob.glob(glob.escape(path) + ".corrupt-*"):
            try:
                if os.path.getsize(old) == len(raw):
                    with open(old, "rb") as fh:
                        if fh.read() == raw:
                            return "نسخة من الملف التالف محفوظة باسم {}".format(os.path.basename(old))
            except OSError:
                continue
        aside_base = "{}.corrupt-{}".format(path, time.strftime("%Y%m%d-%H%M%S"))
        aside = aside_base
        suffix = 1
        while os.path.exists(aside):
            # لا تدهس نسخة تالفة سابقة إذا حدث تلفان خلال الثانية نفسها.
            aside = "{}-{}".format(aside_base, suffix)
            suffix += 1
        shutil.copy2(path, aside)
        return "نسخة من الملف التالف محفوظة باسم {}".format(os.path.basename(aside))
    except OSError:
        return "تعذّر حفظ نسخة من الملف التالف"


def _brief(exc) -> str:
    s = str(exc)
    return s if len(s) <= 80 else s[:77] + "…"


def write_json(path: str, data, indent: int = 2, backup: bool = True, expect=None) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=indent)
            fh.flush()
            os.fsync(fh.fileno())
        if backup and os.path.exists(path) and is_valid(path, expect):
            try:
                shutil.copy2(path, path + ".bak")
            except OSError:
                pass            # النسخة الاحتياطية تحسين — لا تمنع الحفظ نفسه
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

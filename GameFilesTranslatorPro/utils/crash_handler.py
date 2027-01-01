#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ملتقط الانهيارات العام (Phase 0 — الموثوقية).

قبل هذا الملف كان أي استثناء غير ملتقط يُطفئ البرنامج بلا أثر:
لا سجلّ، لا رسالة، لا سبيل لمعرفة ما جرى عند المستخدم.

الآن: يُكتب الانهيار في logs/crash_log.txt مع طابع زمني وأثر المكدس،
وعند الإقلاع التالي تعرض النافذة الرئيسية «استعادة بعد توقف غير متوقع»
(الحفظ التلقائي موجود أصلاً فيضيف طبقة الاسترداد).

محدودية موثّقة: انهيارات مستوى C++/Qt نفسها (segfault) لا تمر عبر
sys.excepthook؛ تغطي هذه الطبقة أخطاء بايثون غير الملتقطة وهي الغالبة.
"""
import os
import sys
import traceback
from datetime import datetime

import faulthandler as _fh

_LOG_NAME = "crash_log.txt"
_MAX_BYTES = 500_000
# تفعيل تفريغ المكدس عند انهيار C++/abort بلا استثناء بايثون
# ملاحظة (ويندوز): faulthandler يطبع مكدساً لأي استثناء نظام رمزه يبدأ بـ 0x8…
# ومنها 0x8001010D (RPC_E_CANTCALLOUT_ININPUTSYNCCALL): استدعاء COM خارجي أثناء معالجة
# استدعاء متزامن مع الإدخال. ظهر والبرنامج يكمل عمله، فيبدو غير قاتل، لكن مصدره الدقيق
# لم يُحدَّد (ليس مرتبطاً بالتكبير التلقائي — بقي بعد إزالته).
# إيقاف faulthandler هنا يخفي الرسالة التشخيصية فقط، ولا يعالج استثناء COM نفسه،
# ويفقدنا مكدسات بعض انهيارات Qt الأصلية. للتشخيص: set GTP_FAULTHANDLER=1
# (استثناءات بايثون العادية تبقى مسجّلة عبر sys.excepthook).
_fh_on = (sys.platform != "win32") or os.environ.get("GTP_FAULTHANDLER", "") == "1"
if _fh_on:
    try:
        _fh.enable(all_threads=True)
    except Exception:
        pass


def _base_dir():
    """مكان ملف السجل. يتجاوزه GTP_CRASH_LOG_DIR (للاختبارات والنسخ المحمولة)."""
    override = os.environ.get("GTP_CRASH_LOG_DIR", "").strip()
    if override:
        return override
    from utils.app_paths import data_dir
    return data_dir(local=True)


def crash_log_path(log_dir=None):
    if log_dir is None:
        log_dir = os.path.join(_base_dir(), "logs")
    return os.path.join(log_dir, _LOG_NAME)


def install_crash_hook(log_dir=None):
    """تركيب الخطاف؛ يعيد مسار السجل للاختبارات"""
    path = crash_log_path(log_dir)

    def hook(etype, val, tb):
        if issubclass(etype, KeyboardInterrupt):
            sys.__excepthook__(etype, val, tb)
            return
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        text = "".join(traceback.format_exception(etype, val, tb))
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) > _MAX_BYTES:
                os.replace(path, path + ".old")
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n=== {} ===\n{}".format(stamp, text))
        except OSError:
            pass                      # لا مكان للسجل ⇒ لا نُسقِط الخطاف الأصلي
        sys.__excepthook__(etype, val, tb)

    sys.excepthook = hook
    # Qt رسائل قاتلة (qFatal) لا تمر عبر excepthook — نسجلها أيضاً
    try:
        from PySide6.QtCore import qInstallMessageHandler as _qimh
        import traceback as _tb2
        _orig = None
        def _qt_handler(msg_type, ctx, msg):
            # سجل فقط التحذيرات/الأخطاء القاتلة كي لا نغرق السجل
            try:
                if msg_type in (2, 3):  # QtWarningMsg, QtCriticalMsg, QtFatalMsg
                    s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(f"\n=== {s} Qt:{msg_type} ===\n{msg}\n")
                        if msg_type == 3:
                            f.write("".join(_tb2.format_stack()))
            except Exception:
                pass
        _qimh(_qt_handler)
    except Exception:
        pass
    return path


def last_crash_info(log_dir=None):
    """
    معلومات آخر انهيار مسجّل، أو None.
    يُستخدم عند الإقلاع لعرض عرض الاستعادة مرة واحدة لكل انهيار.
    """
    path = crash_log_path(log_dir)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return None
    blocks = content.split("=== ")
    if len(blocks) < 2:
        return None
    last = blocks[-1]
    stamp = last.split(" ===")[0].strip()
    return {
        "stamp": stamp,
        "when": stamp,
        "path": path,
        "tail": ("\n=== " + last)[-2000:],
    }

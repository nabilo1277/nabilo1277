# -*- coding: utf-8 -*-
"""مسجّل التجمّدات (أداة تشخيص اختيارية).

يعمل فقط إذا وُجد ملف باسم ‎freeze_probe.on‎ بجوار البرنامج أو ضُبط المتغيّر
‎GFT_FREEZE_PROBE=1‎. يكتب في ‎freeze_trace.log‎ كل توقف للواجهة يتجاوز 80 م.ث:
مدّته، وآخر الأحداث التي عالجتها الواجهة، وموضع كود بايثون لحظة التوقف.
لا يسجّل نصوص الملفات ولا المفاتيح. لإيقافه: احذف ‎freeze_probe.on‎.
"""
import collections
import os
import sys
import threading
import time
import traceback

_THRESHOLD = 0.08
_MAX_RECORDS = 400
_state = None


def _app_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def enabled():
    if os.environ.get("GFT_FREEZE_PROBE") == "1":
        return True
    try:
        return os.path.exists(os.path.join(_app_dir(), "freeze_probe.on"))
    except OSError:
        return False


def _open_log():
    for d in (_app_dir(), os.path.expanduser("~")):
        try:
            p = os.path.join(d, "freeze_trace.log")
            if os.path.exists(p) and os.path.getsize(p) > 400_000:
                os.remove(p)
            return open(p, "a", encoding="utf-8", buffering=1), p
        except OSError:
            continue
    return None, None


def install(app):
    """يُستدعى مرة واحدة بعد إنشاء QApplication. يعيد مسار السجل أو None."""
    global _state
    if _state is not None or not enabled():
        return None
    from PySide6.QtCore import QObject, QTimer, QEvent

    fh, path = _open_log()
    if fh is None:
        return None
    skip = {int(QEvent.Timer.value), int(QEvent.MetaCall.value)}
    names = {}
    events = collections.deque(maxlen=10)
    st = {"last": time.perf_counter(), "stack": None, "n": 0, "stop": False, "t0": time.perf_counter()}
    main_id = threading.main_thread().ident

    def _name(t):
        v = int(t.value)
        n = names.get(v)
        if n is None:
            n = names[v] = getattr(t, "name", str(v))
        return n

    class _Tap(QObject):
        def eventFilter(self, obj, ev):
            try:
                t = ev.type()
                if int(t.value) not in skip:
                    events.append((time.perf_counter(), t, type(obj).__name__))
            except Exception:
                pass
            return False

    def _beat():
        now = time.perf_counter()
        gap = now - st["last"]
        st["last"] = now
        if gap < _THRESHOLD or st["n"] >= _MAX_RECORDS:
            st["stack"] = None
            return
        st["n"] += 1
        stack, st["stack"] = st["stack"], None
        try:
            aw = app.activeWindow()
            evs = ["%s>%s@-%dms" % (_name(t), cls, int((now - ts) * 1000)) for ts, t, cls in list(events)]
            fh.write("\n[%s +%.1fs] STALL %d ms | active=%s\n  events: %s\n  python: %s\n" % (
                time.strftime("%H:%M:%S"), now - st["t0"], int(gap * 1000),
                type(aw).__name__ if aw is not None else "-", "  ".join(evs), stack or "(not captured)"))
        except Exception:
            pass

    def _watch():
        while not st["stop"]:
            time.sleep(0.02)
            if st["stack"] is None and time.perf_counter() - st["last"] > _THRESHOLD * 0.75:
                try:
                    fr = sys._current_frames().get(main_id)
                    rows = traceback.extract_stack(fr)[-7:]
                    st["stack"] = " < ".join("%s:%d:%s" % (os.path.basename(r.filename), r.lineno, r.name)
                                             for r in reversed(rows))
                except Exception:
                    st["stack"] = "?"

    try:
        scr = app.primaryScreen()
        geo = scr.size() if scr is not None else None
        import PySide6
        fh.write("\n===== session %s | %s | py %s | PySide6 %s | style=%s | screen=%s dpr=%s =====\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), sys.platform, sys.version.split()[0], PySide6.__version__,
            app.style().objectName(), "%dx%d" % (geo.width(), geo.height()) if geo else "?",
            scr.devicePixelRatio() if scr is not None else "?"))
    except Exception:
        pass

    tap = _Tap(app)
    app.installEventFilter(tap)
    timer = QTimer(app)
    timer.setInterval(20)
    timer.timeout.connect(_beat)
    timer.start()
    th = threading.Thread(target=_watch, name="freeze-probe", daemon=True)
    th.start()
    try:
        app.aboutToQuit.connect(lambda: st.__setitem__("stop", True))
    except Exception:
        pass
    _state = (tap, timer, th, st, fh)
    return path

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إدارة دورة حياة نوافذ وحوارات Qt قبل خروج QApplication.

في PySide6 6.12.0 تغيّر تفكيك C++ أثناء ``PySide::destroyQCoreApplication()``:
إذا بقيت نوافذ أو حوارات (خصوصاً ذات ``QScrollArea``/``QListWidget``
والدوال المجهولة المتداخلة) أو كاش ``QPixmap`` على مستوى الوحدة حتى انتهاء
المفسّر، قد تتداعى مؤشّراتها أثناء ``destructionVisitor`` (``SIGSEGV`` /
``malloc_consolidate``).

تضمن هذه الوحدة:
  1. تفكيك إشارات الحوارات وجدولة ``deleteLater()`` فور إغلاقها من المتحكّم.
  2. إزالة فلاتر الأحداث المثبّتة على ``QApplication`` قبل إغلاق النوافذ.
  3. إغلاق وتدمير كل النوافذ والحوارات العليا، وتفريغ كاش الأيقونات و``QPixmapCache``،
     وتشغيل ``gc.collect()`` و``DeferredDelete`` ما دام ``QApplication`` حيّاً.
"""

from __future__ import annotations

import atexit
import gc
import sys
import warnings
import weakref

from utils.errors import swallowed as _swallowed

_SHUTDOWN_ACTIVE = False
_ATEXIT_REGISTERED = False
_HOOKED_APPS = weakref.WeakSet()


def _is_qt_valid(obj) -> bool:
    """يتحقّق من أن كائن Qt في C++ ما زال حيّاً قبل لمس دواله (مثل QThread المنتهي)."""
    if obj is None:
        return False
    try:
        import shiboken6
        is_valid = getattr(shiboken6, "isValid", None)
        return bool(is_valid(obj)) if callable(is_valid) else True
    except (ImportError, TypeError, AttributeError):
        return True


def stop_window_worker_thread(window, timeout_ms: int = 2500) -> None:
    """إيقاف خيط الترجمة للنافذة وانتظار إنهائه بأمان قبل الإغلاق."""
    if window is None:
        return
    wt = getattr(window, "_worker_thread", None)
    if wt is None:
        return
    try:
        if _is_qt_valid(wt) and hasattr(wt, "isRunning") and wt.isRunning():
            eng = getattr(window, "engine", None)
            stop_fn = getattr(eng, "stop", None)
            if callable(stop_fn):
                try:
                    stop_fn()
                except Exception:
                    _swallowed()
            wt.quit()
            wt.wait(timeout_ms)
    except RuntimeError:
        pass  # الخيط انتهى وحُذف كائن C++ الخاص به مسبقاً
    except Exception:
        _swallowed()
    finally:
        try:
            window._worker_thread = None
        except Exception:
            _swallowed()
        try:
            if hasattr(window, "_worker_obj"):
                window._worker_obj = None
        except Exception:
            _swallowed()


def clear_module_qt_caches() -> None:
    """تفريغ كاشات QPixmap/QIcon المخزّنة على مستوى الوحدات قبل هدم QGuiApplication."""
    try:
        from ui import pro_icons
        clear_fn = getattr(pro_icons, "clear_cache", None)
        if callable(clear_fn):
            clear_fn()
        else:
            cache = getattr(pro_icons, "_cache", None)
            if isinstance(cache, dict):
                cache.clear()
    except Exception:
        _swallowed()

    try:
        from PySide6.QtGui import QPixmapCache
        QPixmapCache.clear()
    except Exception:
        _swallowed()


def safe_disconnect(signal, slot=None) -> None:
    """فصل إشارة Qt بأمان دون إثارة خطأ إن لم تكن متصلة أو كان الكائن قد حُذف.

    ملاحظة: PySide6 لا يرفع استثناءً عند فصل إشارة **بلا اتصالات** بل يُطلق
    ``RuntimeWarning: libpyside: Failed to disconnect (None) from signal …``
    على stderr. كان ذلك يزحم مخرَج الاختبارات ومخرَج البرنامج بتحذير مخيف لا
    يعني شيئاً — نُخمِده هنا لأن الفصل نفسه نجح فعلاً (لا شيء ليُفصَل).
    """
    if signal is None:
        return
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")          # تحذير PySide بلا اتصالات فقط
            if slot is None:
                signal.disconnect()
            else:
                signal.disconnect(slot)
    except (RuntimeError, TypeError):
        _swallowed()


def dispose_dialog(dlg) -> None:
    """تفكيك حوار وإرساله إلى deleteLater بأمان بعد انتهاء exec() أو close()."""
    if dlg is None:
        return
    try:
        teardown = getattr(dlg, "teardown", None)
        if callable(teardown):
            teardown()
    except RuntimeError:
        _swallowed()
    except Exception:
        _swallowed()
    try:
        dlg.deleteLater()
    except RuntimeError:
        _swallowed()
    except Exception:
        _swallowed()


def dispose_window_dialogs(window) -> None:
    """إغلاق وتفكيك كل حوارات QDialog الأبناء التابعة لنافذة رئيسية."""
    if window is None:
        return
    try:
        from PySide6.QtWidgets import QDialog
        children = list(window.findChildren(QDialog))
    except RuntimeError:
        _swallowed()
        return
    except Exception:
        _swallowed()
        return

    for dlg in children:
        try:
            dlg.blockSignals(True)
        except Exception:
            _swallowed()
        try:
            dlg.hide()
        except Exception:
            _swallowed()
        try:
            dlg.close()
        except Exception:
            _swallowed()
        dispose_dialog(dlg)


def remove_window_app_filters(window, app=None) -> None:
    """إزالة فلاتر الأحداث التي ثبّتتها النافذة على QApplication (مثل _MenuPolisher)."""
    if window is None:
        return
    if app is None:
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
        except Exception:
            _swallowed()
            app = None
    if app is None:
        return

    polisher = getattr(window, "_menu_polisher", None)
    if polisher is not None:
        try:
            app.removeEventFilter(polisher)
        except Exception:
            _swallowed()


def _flush_qt_events(app, rounds: int = 2) -> None:
    try:
        from PySide6.QtCore import QEvent
        deferred = QEvent.DeferredDelete
    except Exception:
        _swallowed()
        deferred = None

    for _ in range(max(1, int(rounds))):
        try:
            if deferred is not None:
                app.sendPostedEvents(None, deferred)
        except Exception:
            _swallowed()
        try:
            app.processEvents()
        except Exception:
            _swallowed()


def shutdown_qt_app(app=None) -> None:
    """تنظيف كل النوافذ والحوارات وكاشات Qt قبل PySide::destroyQCoreApplication()."""
    global _SHUTDOWN_ACTIVE
    if _SHUTDOWN_ACTIVE:
        return
    _SHUTDOWN_ACTIVE = True
    try:
        if app is None:
            try:
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
            except Exception:
                _swallowed()
                app = None

        if app is None:
            clear_module_qt_caches()
            gc.collect()
            return

        try:
            top_widgets = list(app.topLevelWidgets())
        except Exception:
            _swallowed()
            top_widgets = []

        for w in top_widgets:
            try:
                w._shutting_down = True
            except Exception:
                _swallowed()
            stop_window_worker_thread(w, timeout_ms=1500)
            remove_window_app_filters(w, app)
            dispose_window_dialogs(w)
            try:
                if hasattr(w, "_menu_actions_keepalive"):
                    w._menu_actions_keepalive = []
            except Exception:
                _swallowed()
            try:
                teardown = getattr(w, "teardown", None)
                if callable(teardown):
                    teardown()
            except Exception:
                _swallowed()
            try:
                w.hide()
            except Exception:
                _swallowed()
            try:
                w.close()
            except Exception:
                _swallowed()
            try:
                w.deleteLater()
            except Exception:
                _swallowed()

        prov_mod = sys.modules.get("ui.providers_dialog")
        if prov_mod is not None:
            fn = getattr(prov_mod, "shutdown_workers", None)
            if callable(fn):
                try:
                    fn(1500)
                except Exception:
                    _swallowed()

        _flush_qt_events(app, rounds=3)
        clear_module_qt_caches()
        gc.collect()
        _flush_qt_events(app, rounds=2)
    finally:
        _SHUTDOWN_ACTIVE = False


def _atexit_cleanup() -> None:
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
    except Exception:
        _swallowed()
        app = None
    if app is not None:
        shutdown_qt_app(app)
    else:
        clear_module_qt_caches()


def install_app_shutdown_hooks(app=None) -> None:
    """ربط aboutToQuit وatexit بالتنظيف الآمن مرة واحدة لكل QApplication."""
    global _ATEXIT_REGISTERED
    if app is None:
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
        except Exception:
            _swallowed()
            app = None

    if app is not None and app not in _HOOKED_APPS:
        try:
            _HOOKED_APPS.add(app)
        except Exception:
            _swallowed()
        try:
            app_ref = weakref.ref(app)

            def _on_about_to_quit():
                shutdown_qt_app(app_ref())

            app.aboutToQuit.connect(_on_about_to_quit)
        except Exception:
            _swallowed()

    if not _ATEXIT_REGISTERED:
        _ATEXIT_REGISTERED = True
        try:
            atexit.register(_atexit_cleanup)
        except Exception:
            _swallowed()

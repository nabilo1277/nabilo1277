#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
التطبيق الرئيسي — PySide6

الواجهة الافتراضية هي الواجهة الاحترافية (ui/pro_window.py).
للعودة إلى الواجهة الكلاسيكية: ضع "ui_layout": "classic" في config.json
أو شغّل البرنامج مع الخيار  --classic
"""

from utils.errors import swallowed as _swallowed

import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from utils.config import ConfigManager
from utils.logger import AppLogger
from ui.qt_lifecycle import (
    install_app_shutdown_hooks as _install_shutdown_hooks,
    shutdown_qt_app as _shutdown_qt_app,
)


class GameTranslatorApp:
    """التطبيق الرئيسي لترجمة ملفات الألعاب"""

    def __init__(self):
        self.qt_app = QApplication.instance() or QApplication(sys.argv)
        _install_shutdown_hooks(self.qt_app)
        self.qt_app.setApplicationName("Game Files Translator Pro")
        try:
            self.qt_app.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        except Exception:
            _swallowed()  # Qt 6: مفعّل افتراضياً

        # تعريب أزرار Qt الجاهزة (نعم/لا/موافق/إلغاء…) وقوائم مربعات الكتابة — بلا قلب الاتجاه
        try:
            from ui.arabic_qt import install as _install_arabic_qt
            _install_arabic_qt(self.qt_app)
        except Exception:
            _swallowed()

        self.logger = AppLogger()
        self.config = ConfigManager()

        classic = ("--classic" in sys.argv
                   or str(self.config.get("ui_layout", "pro")).lower() == "classic")
        if classic:
            from ui.main_window import MainWindow as Window
        else:
            from ui.pro_theme import ui_font
            from ui.pro_window import ProMainWindow as Window
            self.qt_app.setFont(ui_font(9.5))
            self.qt_app.setLayoutDirection(Qt.LeftToRight)

        self.window = Window(self.config, self.logger)
        self.window.resize(1440, 880)
        self.window.setMinimumSize(1000, 620)
        # استغلال الشاشة المتاحة عند الفتح؛ الحجم العادي أعلاه يبقى لاستعادة النافذة.
        self.window.showMaximized()
        try:        # أداة تشخيص اختيارية: تعمل فقط بوجود ملف freeze_probe.on
            from utils.freeze_probe import install as _install_freeze_probe
            _install_freeze_probe(self.qt_app)
        except Exception:
            _swallowed()

    def run(self):
        self.logger.info("تم تشغيل البرنامج بنجاح")
        code = self.qt_app.exec()
        _shutdown_qt_app(self.qt_app)
        self.window = None
        sys.exit(code)

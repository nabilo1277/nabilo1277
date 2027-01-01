#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""استثناء الترجمة — مشترك بين كل وحدات المحرك."""

class TranslationError(Exception):
    """خطأ ترجمة؛ يحمل رمز حالة HTTP إن وُجد لتشخيص أخطاء المفاتيح والنماذج"""

    def __init__(self, msg, http_code=None, category="", fatal=False):
        super().__init__(msg)
        self.http_code = http_code
        # فئة الخطأ (authentication · quota · network · response …) و«fatal»:
        # خطأ لن يزول بإعادة المحاولة (مفتاح مرفوض · رصيد منتهٍ) ⇒ يوقف التشغيل كله.
        self.category = category or ""
        self.fatal = bool(fatal)

# -*- coding: utf-8 -*-
"""
تعريب نصوص Qt الجاهزة: أزرار الرسائل (Yes/No/OK/Cancel/Save…)، قائمة الزر الأيمن
في مربعات الكتابة، قائمة شريط التمرير، «Show Details…».

لماذا مترجم خاص بدل ملف qtbase_ar.qm؟ ملف Qt العربي الكامل يقلب اتجاه الواجهة كلها
إلى اليمين-لليسار تلقائياً (QT_LAYOUT_DIRECTION=RTL)، والواجهة مطلوبة عربية النص
يسارية الاتجاه. هذا المترجم يعرّب النصوص فقط ولا يمسّ الاتجاه.
"""

from utils.errors import swallowed as _swallowed

from PySide6.QtCore import QTranslator, QCoreApplication, Qt

_BUTTONS = {
    "OK": "موافق", "&OK": "موافق",
    "Cancel": "إلغاء", "&Cancel": "إلغاء",
    "&Yes": "نعم", "Yes": "نعم",
    "&No": "لا", "No": "لا",
    "Yes to &All": "نعم للكل", "N&o to All": "لا للكل",
    "Save": "حفظ", "&Save": "حفظ", "Save All": "حفظ الكل",
    "Don't Save": "لا تحفظ", "Close without Saving": "إغلاق دون حفظ",
    "Discard": "تجاهل التغييرات",
    "Open": "فتح", "&Open": "فتح",
    "Close": "إغلاق", "&Close": "إغلاق",
    "Apply": "تطبيق", "Reset": "إعادة تعيين", "Restore Defaults": "استعادة الافتراضي",
    "Help": "مساعدة", "Abort": "إيقاف", "Retry": "إعادة المحاولة", "Ignore": "تجاهل",
}

_TABLE = {
    "QPlatformTheme": _BUTTONS,
    "QDialogButtonBox": _BUTTONS,
    "QMessageBox": dict(_BUTTONS, **{
        "Show Details...": "عرض التفاصيل…", "Hide Details...": "إخفاء التفاصيل…",
        "Show Details…": "عرض التفاصيل…", "Hide Details…": "إخفاء التفاصيل…",
    }),
    "QLineEdit": {
        "&Undo": "تراجع", "&Redo": "إعادة", "Cu&t": "قص", "&Copy": "نسخ",
        "&Paste": "لصق", "Delete": "حذف", "Select All": "تحديد الكل",
    },
    "QWidgetTextControl": {
        "&Undo": "تراجع", "&Redo": "إعادة", "Cu&t": "قص", "&Copy": "نسخ",
        "&Paste": "لصق", "Delete": "حذف", "Select All": "تحديد الكل",
        "Copy &Link Location": "نسخ عنوان الرابط",
    },
    "QAbstractSpinBox": {"&Select All": "تحديد الكل", "&Step up": "زيادة", "Step &down": "إنقاص"},
    "QScrollBar": {
        "Scroll here": "مرّر إلى هنا", "Top": "الأعلى", "Bottom": "الأسفل",
        "Left edge": "الطرف الأيسر", "Right edge": "الطرف الأيمن",
        "Page up": "صفحة لأعلى", "Page down": "صفحة لأسفل",
        "Page left": "صفحة لليسار", "Page right": "صفحة لليمين",
        "Scroll up": "مرّر لأعلى", "Scroll down": "مرّر لأسفل",
        "Scroll left": "مرّر لليسار", "Scroll right": "مرّر لليمين",
    },
}


class ArabicQtTranslator(QTranslator):
    def translate(self, context, source_text, disambiguation=None, n=-1):
        # None ⇒ نص Qt «فارغ» (null) فيُستعمل الأصل؛ "" يُعدّ ترجمة فارغة فتختفي «Ctrl+» مثلاً
        return _TABLE.get(context, {}).get(source_text)

    def isEmpty(self):
        return False


_installed = None


def install(app=None):
    """يثبّت المترجم مرة واحدة ويُبقي اتجاه الواجهة يسارياً."""
    global _installed
    app = app or QCoreApplication.instance()
    if app is None or _installed is not None:
        return _installed
    tr = ArabicQtTranslator(app)
    app.installTranslator(tr)
    try:
        app.setLayoutDirection(Qt.LeftToRight)
    except Exception:
        _swallowed()
    _installed = tr
    return tr

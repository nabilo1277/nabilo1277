#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
طبقة التحسين البصري والتفاعلي للواجهة
────────────────────────────────────────
- ثيم داكن/فاتح حديث (تحويل الألوان تلقائياً دون المساس بالكود الأصلي)
- إشعارات منبثقة (Toasts) بحركة انزلاق + تلاشي
- شريط تقدم متحرك بتدرج لوني
- توهج الأزرار عند تمرير الماوس
- شاشة ترحيب عند عدم وجود ملف + سحب وإفلات الملفات
- لوحة أوامر (Ctrl+K) للوصول السريع لأي أمر
- مؤشر نبض أثناء الترجمة + عدّاد أحرف + وميض عند الحفظ
"""

from utils.errors import swallowed as _swallowed

import re

from PySide6.QtCore import (
    Qt, QObject, QEvent, QPropertyAnimation, QEasingCurve, QTimer, QRectF,
)
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (
    QWidget, QPushButton, QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect, QCheckBox,
)

from ui.modern_widgets import (  # noqa: F401,E402
    ACCENT, ACCENT2, _Themed, AnimatedProgressBar, _Toast, ToastManager, WelcomeOverlay,
)

# ══════════════════════════════════════════════════════════════════
#  الثيمات — خريطة تحويل الألوان القديمة إلى لوحة جديدة
# ══════════════════════════════════════════════════════════════════

# الألوان الأصلية في الكود (مفاتيح) ← الألوان الجديدة لكل ثيم
_PALETTE = {
    #  old         dark       light
    "#13161c": ("#0f1218", "#e9ecf3"),   # شريط الأدوات/القوائم
    "#16191f": ("#141821", "#eef0f6"),   # شريط البحث
    "#181b21": ("#121620", "#ffffff"),   # خلفية الجدول
    "#1a1d24": ("#161a23", "#ffffff"),   # حقول النص
    "#1c1f26": ("#181c26", "#f3f4f9"),   # صفوف بديلة
    "#1e2229": ("#1a1e28", "#f6f7fb"),   # الخلفية العامة
    "#252930": ("#212633", "#ffffff"),   # حقول
    "#252b35": ("#232938", "#ffffff"),   # أزرار
    "#2e3440": ("#2c3345", "#e8ebf5"),   # hover
    "#2d3139": ("#2a3040", "#d9dde8"),   # حدود خفيفة
    "#3a3f4b": ("#353c4f", "#c5cad9"),   # حدود
    "#e0e0e0": ("#e8ebf2", "#1f2430"),   # نص
    "#ddd":    ("#dde1ea", "#2a3040"),
    "#ccc":    ("#c8cedb", "#39414f"),
    "#aaa":    ("#9aa3b8", "#5a6478"),
    "#777":    ("#7b869c", "#7a8296"),
    "#555":    ("#566078", "#9aa2b4"),
    "#89b4fa": ("#7aa2ff", "#2f5fd0"),   # لون العناوين/الأكسنت
    "#3498db": ("#5b9dff", "#2f6fe0"),
    "#2d6a9f": ("#3b78d8", "#3b78d8"),
    "#1e4a74": ("#25508f", "#3b78d8"),   # تحديد
    "#1a3c5c": ("#1c3f73", "#2f6fe0"),
    "#1a5c2e": ("#14613f", "#16a34a"),   # أخضر
    "#1e7a3a": ("#1a7a50", "#15803d"),
    "#2ecc71": ("#34d399", "#16a34a"),
    "#5c1a1a": ("#6b2024", "#dc2626"),
    "#7a1e1e": ("#8a262b", "#b91c1c"),
    "#e74c3c": ("#f87171", "#dc2626"),
    "#4a3000": ("#4a3510", "#fff3d6"),
    "#5c3d00": ("#5c4413", "#ffe7ad"),
    "#f39c12": ("#fbbf24", "#b45309"),
    "#5c1a5c": ("#4a2370", "#7c3aed"),
    "#e67e22": ("#f59e0b", "#d97706"),
    "#1a2840": ("#1a2a4a", "#e3edff"),
    "#2a1a5c": ("#2e2266", "#6d4fe0"),
    "#3a1a00": ("#43280d", "#d97706"),
    "#7b68ee": ("#8b7bff", "#5b48d6"),
    "#4a4f5a": ("#4d556a", "#a3abbd"),
    "#fff":    ("#ffffff", "#ffffff"),
}

# ──────────────────────────────────────────────────────────────────
#  ألوان كانت مكتوبة مباشرة في الودجتس ولم تكن في _PALETTE
#  ⇒ كانت تبقى داكنة في الثيم الفاتح (صناديق التحرير،
#    حوارات QA/Extract/Pattern...). كل مفتاح هنا يستعمل نفس صيغة
#    _PALETTE: (داكن، فاتح) — والقيمة الفاتحة مختارة لتُبقي التباين
#    فوق 4.5:1 على الخلفية الفاتحة.
# ──────────────────────────────────────────────────────────────────
_PALETTE.update({
    # صناديق التحرير ولوحات الكود (GitHub-dark style المستخدمة في main_window/dialogs)
    "#0d1117": ("#0d1117", "#ffffff"),   # خلفية صندوق التحرير
    "#e6edf3": ("#e6edf3", "#1f2430"),   # نص صندوق التحرير
    "#30363d": ("#30363d", "#d9dde8"),   # حدوده
    "#264f78": ("#264f78", "#bcd6f7"),   # لون التحديد
    "#e5c07b": ("#e5c07b", "#a16207"),   # متغيّر في الإبراز اللوني
    "#61afef": ("#61afef", "#1d4ed8"),   # أقواس
    "#98c379": ("#98c379", "#15803d"),   # وسوم
    "#7f848e": ("#7f848e", "#6b7280"),   # escapes
    "#d19a66": ("#d19a66", "#c2410c"),   # أرقام
    "#7b869c": ("#7b869c", "#5a6478"),
    # ألوان دلالية متكرّرة
    "#58a6ff": ("#58a6ff", "#2f6fe0"),
    "#3fb950": ("#3fb950", "#15803d"),
    "#4caf50": ("#4caf50", "#15803d"),
    "#27ae60": ("#27ae60", "#15803d"),
    "#2980b9": ("#2980b9", "#1d4ed8"),
    "#9b59b6": ("#9b59b6", "#7c3aed"),
    "#8b5cf6": ("#8b5cf6", "#7c3aed"),
    "#ff6b6b": ("#ff6b6b", "#b91c1c"),
    "#f87171": ("#f87171", "#b91c1c"),
    "#f44336": ("#f44336", "#b91c1c"),
    "#ff9800": ("#ff9800", "#b45309"),
    "#ffd93d": ("#ffd93d", "#b45309"),
    "#fbbf24": ("#fbbf24", "#b45309"),
    "#34d399": ("#34d399", "#15803d"),
    "#6fdc8c": ("#6fdc8c", "#15803d"),
    "#607d8b": ("#607d8b", "#475569"),
    "#555e6b": ("#555e6b", "#64748b"),
    "#636d83": ("#636d83", "#64748b"),
    # رمادي/حدود عامة
    "#888":    ("#888888", "#5a6478"),
    "#666":    ("#666666", "#6b7280"),
    "#444":    ("#444444", "#c5cad9"),
    "#333":    ("#333333", "#d9dde8"),
    # ألوان داكنة إضافية
    "#0f1117": ("#0f1117", "#ffffff"),
    "#0d0f14": ("#0d0f14", "#f6f7fb"),
    "#1a1f27": ("#1a1f27", "#eef0f6"),
    "#1a472a": ("#1a472a", "#dcfce7"),
    "#1a6b35": ("#1a6b35", "#15803d"),
    "#8b1a1a": ("#8b1a1a", "#b91c1c"),
    "#a9d9ab": ("#a9d9ab", "#166534"),
    "#f4a0a0": ("#f4a0a0", "#b91c1c"),
    "#1a2e5c": ("#1a2e5c", "#e3edff"),
    "#1a3a6b": ("#1a3a6b", "#2f6fe0"),
    "#90caf9": ("#90caf9", "#1d4ed8"),
    "#444466": ("#444466", "#7c3aed"),
    "#4a3800": ("#4a3800", "#fff3d6"),
    "#7a5c00": ("#7a5c00", "#b45309"),
    "#ffe08a": ("#ffe08a", "#92400e"),
    "#2a2a3a": ("#2a2a3a", "#e8ebf5"),
    "#374151": ("#374151", "#c5cad9"),
    "#4b5563": ("#4b5563", "#94a3b8"),
    "#9ca3af": ("#9ca3af", "#5a6478"),
    # Pattern / Simple wizard
    "#1a3050": ("#1a3050", "#e3edff"),
    "#30476a": ("#30476a", "#bcd6f7"),
    "#1a3a1a": ("#1a3a1a", "#dcfce7"),
    "#238636": ("#238636", "#15803d"),
    "#1a2a3a": ("#1a2a3a", "#e3edff"),
    "#1f6feb": ("#1f6feb", "#2f6fe0"),
    "#2a2f3a": ("#2a2f3a", "#e8ebf5"),
    "#323849": ("#323849", "#c5cad9"),
    "#2a3f5c": ("#2a3f5c", "#e3edff"),
    "#0d2137": ("#0d2137", "#eff6ff"),
    "#1a4c2e": ("#1a4c2e", "#dcfce7"),
    "#0d2a1a": ("#0d2a1a", "#f0fdf4"),
    "#1a1e26": ("#1a1e26", "#f6f7fb"),
    "#2a3f00": ("#2a3f00", "#f7fee7"),
    "#7db800": ("#7db800", "#4d7c0f"),
    "#a8e063": ("#a8e063", "#3f6212"),
    # شارات الحالة في الجدول (ui/main_window.py — EntriesModel)
    "#5ac8ff": ("#5ac8ff", "#0e7490"),   # قيد التنفيذ
    "#6b7590": ("#6b7590", "#7a8296"),   # غير مترجم
    "#14251c": ("#14251c", "#dcfce7"),   # خلفية «مترجم»
    "#2a2210": ("#2a2210", "#fef3c7"),   # خلفية «fuzzy»
    "#2a1214": ("#2a1214", "#fee2e2"),   # خلفية «خطأ»
    "#1b2130": ("#1b2130", "#f1f5f9"),   # خلفية «متجاوَز»
    "#1a2030": ("#1a2030", "#e0f2fe"),   # خلفية «قيد التنفيذ»
    "#6e7681": ("#6e7681", "#64748b"),
    "#8b949e": ("#8b949e", "#5a6478"),
    "#b45309": ("#b45309", "#b45309"),
    "#f59e0b": ("#f59e0b", "#b45309"),
    "#ff0000": ("#ff0000", "#dc2626"),
    "#0d6efd": ("#0d6efd", "#1d4ed8"),
    "#198754": ("#198754", "#15803d"),
    "#dc3545": ("#dc3545", "#b91c1c"),
    "#ffc107": ("#ffc107", "#b45309"),
    "#0dcaf0": ("#0dcaf0", "#0e7490"),
    "#212529": ("#212529", "#eef0f6"),
    "#f8f9fa": ("#f8f9fa", "#1f2430"),
})

# ألوان مكتوبة بصيغة مختصرة (#8fd, #f88) — يلتقطها _HEX_RE كما هي.
_PALETTE.update({
    "#8fd": ("#88ffdd", "#15803d"),
    "#f88": ("#ff8888", "#b91c1c"),
})

# ──────────────────────────────────────────────────────────────────
#  حوار فحص الجودة (ui/qa_dialog.py)
#  نفس المشكلة التي حُلّت للحوارات السابقة: ألوان مكتوبة في stylesheet
#  الحوار لا يعرفها convert() فتبقى داكنة في الثيم الفاتح.
#  القيم الفاتحة مختارة لتحافظ على تباين ≥ 4.5:1.
# ──────────────────────────────────────────────────────────────────
_PALETTE.update({
    "#171b23": ("#171b23", "#ffffff"),   # خلفية البطاقات
    "#1c212b": ("#1c212b", "#f4f6fb"),   # أزرار/حقول
    "#262d3a": ("#262d3a", "#dfe4ee"),   # حدود خفيفة
    "#333c4d": ("#333c4d", "#c3cad9"),   # حدود بارزة
    "#e6e9ef": ("#e6e9ef", "#1f2430"),   # نص أساسي
    "#8b93a7": ("#8b93a7", "#5a6478"),   # نص ثانوي
    "#6b7488": ("#6b7488", "#6b7280"),   # نص خافت
    "#10131a": ("#10131a", "#ffffff"),   # خلفية الجدول/صناديق النص
    "#131822": ("#131822", "#f7f9fc"),   # صفوف بديلة
    "#171d28": ("#171d28", "#eef1f7"),   # فاصل الصفوف
    "#151a23": ("#151a23", "#eef1f7"),   # رأس الجدول
    "#9fb0cc": ("#9fb0cc", "#3f4a5f"),   # نص رأس الجدول
    "#1b202a": ("#1b202a", "#e4e8f0"),   # مسار شريط النسبة
    "#1a212c": ("#1a212c", "#f0f3f9"),   # hover شجرة القواعد
    "#222834": ("#222834", "#eef1f7"),   # hover زر شفاف
    "#232a36": ("#232a36", "#e8ecf4"),   # hover زر
    "#1a2029": ("#1a2029", "#e6eaf3"),   # ضغط زر
    "#45506a": ("#45506a", "#a8b2c6"),   # حد hover
    "#3b82f6": ("#3b82f6", "#1d4ed8"),   # الأكسنت
    "#4b8ff7": ("#4b8ff7", "#2563eb"),   # الأكسنت (hover)
    "#8b5cf6": ("#8b5cf6", "#6d28d9"),   # أكسنت ثانٍ
    "#1d3a5c": ("#1d3a5c", "#dbeafe"),   # زر مفحوص
    "#dbeafe": ("#dbeafe", "#1e3a8a"),   # نص الزر المفحوص
    "#8ab4f8": ("#8ab4f8", "#1d4ed8"),   # ألوان المفاتيح
    "#a3e635": ("#a3e635", "#4d7c0f"),   # درجة جيدة
    "#0f1a16": ("#0f1a16", "#ecfdf5"),   # خلفية «بعد الإصلاح»
    "#d7f5e7": ("#d7f5e7", "#065f46"),   # نص «بعد الإصلاح»
    "#e4e8f0": ("#e4e8f0", "#e4e8f0"),   # مسار حلقة الدرجة في الثيم الفاتح
})

# ──────────────────────────────────────────────────────────────────
#  مشهد «معاينة عين اللاعب» (ui/player_preview.py)
#  ألوان فنّية مقصودة (سماء/قمر/أرض/شريط صحة) — **لا تتبع الثيم**:
#  اللعبة نفسها لا تتغيّر ألوانها حين يبدّل المحرّر ثيم الأداة.
#  لذلك القيمة الداكنة = الفاتحة، فيتركها convert() كما هي.
# ──────────────────────────────────────────────────────────────────
_PALETTE.update({
    "#080d18": ("#080d18", "#080d18"),   # أعلى السماء
    "#132238": ("#132238", "#132238"),   # وسط السماء
    "#26405f": ("#26405f", "#26405f"),   # أفق السماء
    "#dbe7f7": ("#dbe7f7", "#dbe7f7"),   # القمر
    "#14243a": ("#14243a", "#14243a"),   # جبال بعيدة
    "#0f1b2c": ("#0f1b2c", "#0f1b2c"),   # جبال قريبة
    "#101b2b": ("#101b2b", "#101b2b"),   # أرضية
    "#070b12": ("#070b12", "#070b12"),   # أسفل الأرضية
    "#24374f": ("#24374f", "#24374f"),   # خط الأفق
    "#152036": ("#152036", "#152036"),   # بطاقة اسم المتحدث
    "#1b2740": ("#1b2740", "#1b2740"),   # صورة المتحدث
    "#2c3e5e": ("#2c3e5e", "#2c3e5e"),   # ظل الشخصية
    "#4b6a92": ("#4b6a92", "#4b6a92"),   # إطار الصورة
    "#16233a": ("#16233a", "#16233a"),   # شريط عنوان القائمة
    "#0b0f16": ("#0b0f16", "#0b0f16"),   # نص على شارة ملوّنة
    "#cfe3ff": ("#cfe3ff", "#cfe3ff"),   # نص الاسم
    "#f2f5fa": ("#f2f5fa", "#f2f5fa"),   # نص الحوار
    "#7f8aa3": ("#7f8aa3", "#7f8aa3"),   # تسميات ثانوية في المشهد
    "#5b6b86": ("#5b6b86", "#5b6b86"),   # التسمية الإنجليزية
    "#fde68a": ("#fde68a", "#fde68a"),   # الذخيرة
    "#ef4444": ("#ef4444", "#ef4444"),   # شريط الصحة
    "#7f1d1d": ("#7f1d1d", "#7f1d1d"),   # خلفية الصحة
    "#1e3a8a": ("#1e3a8a", "#1e3a8a"),   # خلفية المانا
    "#15803d": ("#15803d", "#15803d"),   # حكم أخضر
    "#b91c1c": ("#b91c1c", "#b91c1c"),   # حكم أحمر
})

# ──────────────────────────────────────────────────────────────────
#  معالج الأنماط الموحّد (ui/simple_wizard.py) + تنبيه «إدارة الأنماط»
# ──────────────────────────────────────────────────────────────────
_PALETTE.update({
    "#20242b": ("#20242b", "#ffffff"),   # خلفية الشجرة/الجداول
    "#242932": ("#242932", "#f4f6fb"),   # صفوف بديلة
    "#23272f": ("#23272f", "#eef1f7"),   # زر الوضع / زر معطّل
    "#2e323b": ("#2e323b", "#d9dde8"),   # حد معطّل
    "#1d5c3a": ("#1d5c3a", "#15803d"),   # زر «احفظ النمط»
    "#8b93a1": ("#8b93a1", "#5a6478"),   # نص تلميح
    "#aab":    ("#aaaabb", "#4a5470"),   # عناوين المجموعات
    "#cfe6ff": ("#cfe6ff", "#1e3a8a"),   # قيم الأدوار
    "#f3b24a": ("#f3b24a", "#a16207"),   # تعبير الكشف
    "#9be7b4": ("#9be7b4", "#166534"),   # تحقق ناجح
    "#ffb4a8": ("#ffb4a8", "#b91c1c"),   # تحقق فاشل
    "#8fb8e8": ("#8fb8e8", "#1d4ed8"),   # تنبيه «إدارة الأنماط»
    # حوارات إضافية (ModelManager / Argos / GameLens / Providers / FontGen / PlayerPreview / Analysis)
    "#05070b": ("#05070b", "#05070b"),
    "#070a12": ("#070a12", "#070a12"),
    "#0a1020": ("#0a1020", "#0a1020"),
    "#0a111c": ("#0a111c", "#ffffff"),
    "#0b1220": ("#0b1220", "#f4f6fb"),
    "#0d1420": ("#0d1420", "#ffffff"),
    "#0d9488": ("#0d9488", "#0d9488"),
    "#0f131b": ("#0f131b", "#f4f6fb"),
    "#0f141e": ("#0f141e", "#0f141e"),
    "#0f1622": ("#0f1622", "#f6f7fb"),
    "#111a29": ("#111a29", "#f3f4f9"),
    "#131c2b": ("#131c2b", "#eef1f7"),
    "#141924": ("#141924", "#ffffff"),
    "#141a26": ("#141a26", "#141a26"),
    "#141d30": ("#141d30", "#141d30"),
    "#161f30": ("#161f30", "#eef1f7"),
    "#16213a": ("#16213a", "#16213a"),
    "#16305e": ("#16305e", "#16305e"),
    "#17243f": ("#17243f", "#17243f"),
    "#18233a": ("#18233a", "#18233a"),
    "#1b2a46": ("#1b2a46", "#1b2a46"),
    "#1d3560": ("#1d3560", "#dbeafe"),
    "#1d4ed8": ("#1d4ed8", "#1d4ed8"),
    "#1f2636": ("#1f2636", "#dfe4ee"),
    "#212839": ("#212839", "#e8ecf4"),
    "#22304a": ("#22304a", "#d9dde8"),
    "#22314d": ("#22314d", "#d9dde8"),
    "#22314f": ("#22314f", "#e8ebf5"),
    "#24314d": ("#24314d", "#24314d"),
    "#2563eb": ("#2563eb", "#2563eb"),
    "#2a3247": ("#2a3247", "#c5cad9"),
    "#2a3448": ("#2a3448", "#c5cad9"),
    "#2a3b5f": ("#2a3b5f", "#2a3b5f"),
    "#2c3c5c": ("#2c3c5c", "#c5cad9"),
    "#2dd4bf": ("#2dd4bf", "#0d9488"),
    "#2fbf71": ("#2fbf71", "#15803d"),
    "#3d4f73": ("#3d4f73", "#3d4f73"),
    "#3fb68b": ("#3fb68b", "#15803d"),
    "#4a628f": ("#4a628f", "#4a628f"),
    "#4f8cff": ("#4f8cff", "#2563eb"),
    "#5b1720": ("#5b1720", "#5b1720"),
    "#5b6478": ("#5b6478", "#6b7280"),
    "#5eead4": ("#5eead4", "#0d9488"),
    "#687186": ("#687186", "#64748b"),
    "#6b7280": ("#6b7280", "#6b7280"),
    "#6d8fc4": ("#6d8fc4", "#6d8fc4"),
    "#7f8ea6": ("#7f8ea6", "#64748b"),
    "#818cf8": ("#818cf8", "#4f46e5"),
    "#8a94a8": ("#8a94a8", "#5a6478"),
    "#8da2c0": ("#8da2c0", "#475569"),
    "#93c5fd": ("#93c5fd", "#1d4ed8"),
    "#94a3b8": ("#94a3b8", "#64748b"),
    "#9fb3d1": ("#9fb3d1", "#3f4a5f"),
    "#a2abbd": ("#a2abbd", "#4b5563"),
    "#a6e3a1": ("#a6e3a1", "#15803d"),
    "#a78bfa": ("#a78bfa", "#7c3aed"),
    "#a8b6cc": ("#a8b6cc", "#4b5563"),
    "#c9ced8": ("#c9ced8", "#374151"),
    "#c9d6e8": ("#c9d6e8", "#1f2430"),
    "#dfe7f2": ("#dfe7f2", "#1f2430"),
    "#e3b341": ("#e3b341", "#b45309"),
    "#e7eaf0": ("#e7eaf0", "#1f2430"),
    "#ef7d54": ("#ef7d54", "#c2410c"),
    "#f05d5e": ("#f05d5e", "#dc2626"),
    "#f0b429": ("#f0b429", "#b45309"),
    "#f2b544": ("#f2b544", "#b45309"),
    "#f4f6fb": ("#f4f6fb", "#f4f6fb"),
    "#f59e42": ("#f59e42", "#d97706"),
    "#f5c542": ("#f5c542", "#b45309"),
    "#f6e7cf": ("#f6e7cf", "#f6e7cf"),
    "#fcd34d": ("#fcd34d", "#fcd34d"),
    "#ffffff": ("#ffffff", "#ffffff"),
})

_HEX_RE = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\b")

# ألوان إضافية تُستخدم في الأجزاء المرسومة يدوياً
SYNTAX = {
    "dark": {
        "text": "#e8ebf2", "var": "#e5c07b", "bracket": "#61afef",
        "tag": "#98c379", "escape": "#7f848e", "num": "#d19a66", "punct": "#6b7590",
    },
    "light": {
        "text": "#1f2430", "var": "#a16207", "bracket": "#1d4ed8",
        "tag": "#15803d", "escape": "#6b7280", "num": "#c2410c", "punct": "#8a93a6",
    },
}



def convert(qss: str, mode: str) -> str:
    """يحوّل كل ألوان hex المعروفة في نص QSS إلى لوحة الثيم المطلوب."""
    idx = 0 if mode == "dark" else 1

    def repl(m):
        key = m.group(0).lower()
        pair = _PALETTE.get(key)
        return pair[idx] if pair else m.group(0)

    return _HEX_RE.sub(repl, qss)


_EXTRA_QSS = """
* { outline: 0; }
QToolTip {
    background-color: #212633; color: #e8ebf2;
    border: 1px solid #353c4f; border-radius: 6px; padding: 5px 8px;
}
QPushButton { border-radius: 6px; padding: 5px 12px; }
QPushButton:focus { border: 1px solid #7aa2ff; }
QLineEdit, QTextEdit, QComboBox, QSpinBox { border-radius: 6px; selection-background-color: #3b78d8; selection-color: #ffffff; }
QLineEdit:hover, QTextEdit:hover, QComboBox:hover, QSpinBox:hover { border-color: #4a5470; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid #7aa2ff; }
QComboBox::drop-down { width: 20px; }
QMenu { border-radius: 8px; padding: 4px; }
QMenu::item { border-radius: 5px; padding: 6px 22px; margin: 1px 2px; }
QMenuBar::item { border-radius: 5px; margin: 2px 2px; padding: 4px 11px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; }
QCheckBox::indicator:hover { border-color: #7aa2ff; }
QGroupBox { border-radius: 10px; }
QTableView { border-radius: 8px; selection-background-color: #25508f; }
QHeaderView::section { padding: 6px 8px; }
QScrollBar:vertical { width: 12px; margin: 2px; }
QScrollBar::handle:vertical { border-radius: 4px; min-height: 28px; background: #353c4f; }
QScrollBar::handle:vertical:hover { background: #4d5873; }
QScrollBar:horizontal { height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { border-radius: 4px; min-width: 28px; background: #353c4f; }
QScrollBar::handle:horizontal:hover { background: #4d5873; }
QSplitter::handle:hover { background-color: #7aa2ff; }
QStatusBar::item { border: none; }
"""


def build_qss(base_qss: str, mode: str) -> str:
    return convert(base_qss + _EXTRA_QSS, mode)


class ThemeManager:
    """يطبّق الثيم على النافذة كلها، بما فيها الأنماط المكتوبة داخل الودجتس."""

    _ORIG = "_orig_qss"

    def __init__(self, window, base_qss):
        self.window = window
        self.base_qss = base_qss
        self.mode = "dark"

    def apply(self, mode: str):
        self.mode = mode
        w = self.window
        w.setStyleSheet(build_qss(self.base_qss, mode))
        widgets = [w] + w.findChildren(QWidget)
        for wd in widgets:
            orig = wd.property(self._ORIG)
            if orig is None:
                orig = wd.styleSheet()
                if wd is w:
                    orig = ""
                wd.setProperty(self._ORIG, orig)
            if orig:
                wd.setStyleSheet(convert(orig, mode))
        # الأجزاء المرسومة يدوياً (تلوين الصياغة)
        try:
            from ui.main_window import SyntaxDelegate
            s = SYNTAX[mode]
            SyntaxDelegate.CLR_TEXT = QColor(s["text"])
            SyntaxDelegate.CLR_VAR = QColor(s["var"])
            SyntaxDelegate.CLR_BRACKET = QColor(s["bracket"])
            SyntaxDelegate.CLR_TAG = QColor(s["tag"])
            SyntaxDelegate.CLR_ESCAPE = QColor(s["escape"])
            SyntaxDelegate.CLR_NUM = QColor(s["num"])
            SyntaxDelegate.CLR_PUNCT = QColor(s["punct"])
            if hasattr(w, "table"):
                w.table.viewport().update()
        except Exception:
            _swallowed()
        for ov in w.findChildren(_Themed):
            ov.set_mode(mode)

    def restyle_new(self, widget):
        """للودجتس التي تُنشأ بعد تطبيق الثيم."""
        for wd in [widget] + widget.findChildren(QWidget):
            if wd.property(self._ORIG) is None:
                orig = wd.styleSheet()
                wd.setProperty(self._ORIG, orig)
                if orig:
                    wd.setStyleSheet(convert(orig, self.mode))


class HoverGlow(QObject):
    """يضيف توهجاً ناعماً للأزرار والحقول عند دخول الماوس."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._effects = {}

    def attach(self, widget, color="#7aa2ff"):
        widget.installEventFilter(self)
        widget.setProperty("_glow", color)
        widget.setCursor(Qt.PointingHandCursor) if isinstance(widget, (QPushButton, QCheckBox)) else None

    def attach_all(self, root, kinds=(QPushButton,)):
        for kind in kinds:
            for w in root.findChildren(kind):
                self.attach(w)

    def _effect(self, w):
        eff = self._effects.get(w)
        if eff is None:
            eff = QGraphicsDropShadowEffect(w)
            eff.setOffset(0, 0)
            eff.setBlurRadius(0)
            eff.setColor(QColor(w.property("_glow") or "#7aa2ff"))
            anim = QPropertyAnimation(eff, b"blurRadius", eff)
            anim.setDuration(160)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            self._effects[w] = (eff, anim)
            w.destroyed.connect(lambda *_, k=w: self._effects.pop(k, None))
            return self._effects[w]
        return eff

    def eventFilter(self, obj, ev):
        try:
            t = ev.type()
            if t in (QEvent.Enter, QEvent.Leave) and obj.isEnabled():
                if t == QEvent.Enter and obj.graphicsEffect() is None:
                    eff, anim = self._effect(obj)
                    obj.setGraphicsEffect(eff)
                pair = self._effects.get(obj)
                if pair and isinstance(pair, tuple):
                    eff, anim = pair
                    if obj.graphicsEffect() is eff:
                        anim.stop()
                        anim.setStartValue(eff.blurRadius())
                        anim.setEndValue(18 if t == QEvent.Enter else 0)
                        anim.start()
            elif t == QEvent.EnabledChange:
                pair = self._effects.get(obj)
                if pair and isinstance(pair, tuple) and not obj.isEnabled():
                    pair[0].setBlurRadius(0)
        except RuntimeError:
            _swallowed()
        return False


# ══════════════════════════════════════════════════════════════════
#  إشعارات منبثقة
# ══════════════════════════════════════════════════════════════════

class DropOverlay(QWidget):
    """طبقة شفافة تظهر أثناء سحب ملف فوق النافذة."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._op = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._op)
        self._anim = QPropertyAnimation(self._op, b"opacity", self)
        self._anim.setDuration(160)
        self._label = "أفلت الملف هنا لفتحه"
        self.hide()
        window.installEventFilter(self)

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Resize and obj is self.parent():
                self.setGeometry(obj.rect())
        except RuntimeError:
            _swallowed()
        return False

    def show_over(self, label=None):
        if label:
            self._label = label
        self.setGeometry(self.parent().rect())
        self.raise_()
        self.show()
        self._anim.stop()
        self._anim.setStartValue(self._op.opacity())
        self._anim.setEndValue(1.0)
        self._anim.start()

    def hide_over(self):
        self._anim.stop()
        self._anim.setStartValue(self._op.opacity())
        self._anim.setEndValue(0.0)
        try:
            self._anim.finished.disconnect()
        except Exception:
            _swallowed()
        self._anim.finished.connect(self.hide)
        self._anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(10, 14, 24, 190))
        r = QRectF(self.rect()).adjusted(28, 28, -28, -28)
        p.setPen(QPen(QColor("#7aa2ff"), 3, Qt.DashLine))
        p.setBrush(QColor(122, 162, 255, 28))
        p.drawRoundedRect(r, 22, 22)
        p.setPen(QColor("#ffffff"))
        f = QFont(p.font())
        f.setPointSize(20)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect().adjusted(0, -30, 0, 0), Qt.AlignCenter, "📥")
        f.setPointSize(16)
        p.setFont(f)
        p.drawText(self.rect().adjusted(0, 60, 0, 0), Qt.AlignCenter, self._label)


# ══════════════════════════════════════════════════════════════════
#  مؤشر النبض أثناء الترجمة
# ══════════════════════════════════════════════════════════════════

class PulseDot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._phase = 0.0
        self._active = False
        self._paused = False
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def set_active(self, on, paused=False):
        self._active, self._paused = on, paused
        self._timer.start() if on and not paused else self._timer.stop()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 0.06) % 1.0
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor("#566078")
        if self._active:
            c = QColor("#fbbf24" if self._paused else "#34d399")
        center = QRectF(self.rect()).center()
        if self._active and not self._paused:
            ring = QColor(c)
            ring.setAlphaF(1.0 - self._phase)
            p.setPen(Qt.NoPen)
            p.setBrush(ring)
            rad = 4 + 4 * self._phase
            p.drawEllipse(center, rad, rad)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawEllipse(center, 4, 4)


# ══════════════════════════════════════════════════════════════════
#  لوحة الأوامر (Ctrl+K)
# ══════════════════════════════════════════════════════════════════

# لوحة الأوامر والوميض نُقلتا إلى `ui/modern_palette` (طول الملف) وتُعاد تصديرهما هنا
from ui.modern_palette import CommandPalette, flash_widget  # noqa: E402,F401

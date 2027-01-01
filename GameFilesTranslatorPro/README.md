# Game Files Translator Pro — Windows Clean Final

الإصدار: **3.8.50**

هذه نسخة مصدر تشغيلية كاملة. أُضيف فيها فحصان آليان (توافق ويندوز وصيغ الملفات)
يعملان قبل البناء، وإصلاحان: رفض ملفات `DAT` الثنائية بدل عرض صفوف مشوّهة، ومنع
قراءة OCR الصامتة بلا حزمة اللغة العربية. التفاصيل في `CHANGELOG.md`.

## التشغيل

فك الضغط في مجلد قابل للكتابة (سطح المكتب أو Documents)، ثم من سطر الأوامر:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

الخطوتان الأولى والثانية مرة واحدة فقط. يتطلب Python 3.11 أو 3.12 أو 3.13 واتصالاً
بالإنترنت لتنزيل المكتبات. فتح الملفات وتحريرها لا يحتاج مفاتيح API؛ مفاتيح الترجمة
السحابية اختيارية.

أو شغّل `GameTranslatorPro.exe` من `dist\GameTranslatorPro` بعد البناء — بلا Python.

## بناء نسخة EXE بلا Python

بعد تثبيت المتطلبات شغّل:

```
.venv\Scripts\python.exe build_exe.py --zip --no-installer
```

يشغّل الفحصين قبل PyInstaller ويتوقف عند أي فشل. سيُنشأ:

`dist\GameTranslatorPro\GameTranslatorPro.exe`

ثم ZIP محمولاً داخل `dist_zip`.

> البناء يجب أن يُنفَّذ على Windows نفسه — PyInstaller لا يُنتج EXE متقاطعاً.

## البيانات

ملف `portable.txt` يجعل الإعدادات والقاموس والسجلات تُحفظ بجانب الحزمة. لا تضعها في
`C:\Program Files`؛ استخدم مجلداً قابلاً للكتابة.

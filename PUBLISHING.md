# نشر البرنامج بلا شيفرة مصدرية

الهدف: يرى المستخدم **برنامجاً جاهزاً للتشغيل فقط** (EXE داخل ZIP محمول)، ولا تُتاح الشيفرة المصدرية للعموم.

## لماذا الترتيب هكذا؟

- أي **Release** على مستودع يحتوي `.py` يُرفق به GitHub تلقائياً أرشيفَي `Source code (zip)` و`Source code (tar.gz)` — لا يمكن تعطيلهما. لذلك لا يُنشأ أي Release في مستودع المصدر.
- البناء الحالي `onedir`: ملف `GameTranslatorPro.exe` وحده **لا يعمل** لأنه يحتاج مجلد `_internal` بجواره. الملف الصالح للتوزيع هو `*-portable.zip` الكامل، ولهذا أُزيل رفع الـ EXE المنفرد من سير العمل.
- فصل المستودعات: **مستودع خاص للمصدر + مستودع عام للـ ZIP فقط**.

> تنبيه مهم قبل البدء: المستودع كان عاماً حتى الآن (بلا Releases وبلا Forks، لكن كل التاريخ كان ظاهراً). تحويله إلى **خاص** يمنع الوصول العام من الآن فصاعداً، لكن أي نسخة نُزّلت أو استُنسخت سابقاً تبقى لدى من يملكها. كذلك ملف الـ EXE المبني بـ PyInstaller يحوي بايتكود `.pyc` قابلاً للتفكيك، فهو يمنع قراءة المصدر المريحة لا السرية المطلقة.

---

## الإعداد لمرة واحدة

### 1) اجعل مستودع المصدر خاصاً

افتح `https://github.com/nabilo1277/nabilo1277` ← **Settings** ← أسفل الصفحة **Danger Zone** ← **Change repository visibility** ← **Make private**.

### 2) أنشئ مستودع التحميل العام

أنشئ مستودعاً عاماً باسم:

```
nabilo1277/GameFilesTranslatorPro-Download
```

لا ترفع إليه أي ملف `.py`؛ يكفي ملف `README.md` يشرح التنزيل:

```markdown
# Game Files Translator Pro — التحميل

نسخة Windows جاهزة للتشغيل (EXE داخل ZIP محمول)، بلا حاجة إلى Python وبلا شيفرة مصدرية.

1. افتح [Releases](https://github.com/nabilo1277/GameFilesTranslatorPro-Download/releases).
2. حمّل آخر إصدار `GameTranslatorPro-<الإصدار>-portable.zip`.
3. فك الضغط في مجلد قابل للكتابة، ثم شغّل `GameTranslatorPro.exe`.

> لا تضع الحزمة في `C:\Program Files`.
```

### 3) أنشئ مفتاح نشر محدود الصلاحية

1. GitHub → صورة الحساب ← **Settings** ← **Developer settings** ← **Personal access tokens** ← **Fine-grained tokens** ← **Generate new token**.
2. **Repository access**: اختر **Only select repositories** وحدِّد `GameFilesTranslatorPro-Download` فقط.
3. **Permissions** ← **Repository permissions** ← **Contents**: `Read and write`.
4. انسخ المفتاح (يظهر مرة واحدة).

### 4) أضف المفتاح إلى مستودع المصدر الخاص

`nabilo1277/nabilo1277` ← **Settings** ← **Secrets and variables** ← **Actions** ← **New repository secret**:

- **Name**: `RELEASES_TOKEN`
- **Secret**: المفتاح من الخطوة 3

---

## كيف تنشر إصداراً جديداً

```bat
git tag v3.8.51
git push origin v3.8.51
```

أو من **Actions** ← «بناء EXE ونشر الحزمة المحمولة فقط» ← **Run workflow** ← أدخل الوسمة.

سير العمل (`build-release.yml`):
1. يشغّل فحصي `qa.win_compat_check` و`qa.formats_smoke` قبل البناء.
2. يبني `GameTranslatorPro.exe` والحزمة المحمولة على Windows.
3. يرفع الـ ZIP كأرتفاع خاص في Actions.
4. ينشر **الـ ZIP فقط** في Release على `GameFilesTranslatorPro-Download`.

إذا لم يُضبط `RELEASES_TOKEN`، لا يُنشر شيء تلقائياً؛ حمّل الـ ZIP من أرتفاع Actions وارفعه يدوياً (مثلاً إلى Google Drive بمشاركة «أي شخص لديه الرابط»).

---

## ملاحظة عن هذا الاتصال

أثناء إعداد هذا التعديل، كان اتصال GitHub في هذه الجلسة مقيّداً بصلاحيات المستودع نفسه (`Resource not accessible by integration`)، فلم أستطع تغيير ظهور المستودع ولا إنشاء مستودع التحميل العام تلقائياً. خطوات 1 و2 أعلاه تحتاج أن تُنفَّذ من حسابك أو بعد إعادة ربط GitHub بصلاحيات الحساب الكاملة؛ أمّا ملفات سير العمل والتوثيق فقد عُدِّلت وجاهزة.

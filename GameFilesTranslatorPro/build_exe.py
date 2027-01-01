#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نقطة بناء قديمة — صارت تُمرِّر إلى `packaging/build_package.py`.

لماذا التمرير لا الإصلاح؟ كان في هذا الملف طريق بناء ثانٍ كامل (onefile بلا
مثبّت، وقائمة وحدات يدوية، و`--collect-all PySide6`). طريقان للبناء يعني عيباً
يُصلح في أحدهما ويبقى في الآخر — وقد حدث فعلاً:

    ERROR: Hidden import 'beautifulsoup4' not found

اسم وحدة BeautifulSoup هو `bs4`، و`beautifulsoup4` اسم الحزمة على PyPI.
المسار الجديد يستخدم `bs4`، ويعدّ وحدات المشروع من الملفات، ويتحقّق أن كل
وحدة دخلت الحزمة قبل تسليمها.

الاستخدام:
    python build_exe.py                 # مجلّد + مثبّت
    python build_exe.py --no-installer  # مجلّد التطبيق فقط
    python build_exe.py --zip           # مع ZIP محمول
    python build_exe.py --skip-checks   # بلا فحوص ما قبل البناء (لا يُنصح)

قبل التمرير تُشغَّل فحوص سريعة (توافق ويندوز + صيغ الملفات) وتوقف البناء عند
فشلها — بناء نسخة معطوبة ثم اكتشافها بعد التوزيع أغلى من نصف دقيقة هنا.
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "packaging", "build_package.py")

#: وحدات الفحص — كل واحدة تخرج بالرمز 1 عند الفشل.
CHECKS = ("qa.win_compat_check", "qa.formats_smoke")


def run_checks() -> int:
    """يشغّل فحوص ما قبل البناء. يُرجع 0 إن نجحت، ورمز الفشل وإلا."""
    for module in CHECKS:
        print("  $ python -m {}".format(module), flush=True)
        code = subprocess.call([sys.executable, "-m", module], cwd=HERE)
        if code != 0:
            print(flush=True)
            print("  فشل الفحص: {} (رمز {}) — أوقفت البناء.".format(module, code), flush=True)
            print("  للبناء متجاوزاً الفحوص: python build_exe.py --skip-checks", flush=True)
            return code or 1
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    skip = "--skip-checks" in argv
    argv = [a for a in argv if a != "--skip-checks"]      # لا تُمرَّر إلى build_package

    print("=" * 64, flush=True)
    print("  هذا الملف صار يُمرِّر البناء إلى packaging/build_package.py", flush=True)
    print("  (مثبّت ويندوز + مجلّد تطبيق يعمل بلا بايثون)", flush=True)
    print("=" * 64, flush=True)
    print(flush=True)

    if not os.path.exists(TARGET):
        print("لم أجد: {}".format(TARGET), flush=True)
        print("تأكّد أن مجلّد packaging/ موجود بجوار هذا الملف.", flush=True)
        return 2

    if skip:
        print("  تخطّي فحوص ما قبل البناء (--skip-checks).", flush=True)
        print(flush=True)
    else:
        print("  فحوص ما قبل البناء", flush=True)
        print("-" * 64, flush=True)
        code = run_checks()
        if code:
            return code
        print("-" * 64, flush=True)
        print(flush=True)

    command = [sys.executable, TARGET] + argv
    print("$ " + " ".join(command), flush=True)
    print(flush=True)
    return subprocess.call(command, cwd=HERE)


if __name__ == "__main__":
    sys.exit(main())

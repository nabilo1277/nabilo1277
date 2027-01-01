#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Game Files Translator Pro
"""

import sys
import os

# دعم التشغيل كـ EXE
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

# إنشاء المجلدات المطلوبة
# السجلات في مجلد بيانات المستخدم (utils/app_paths). مجلد البرنامج قد يكون للقراءة فقط
# (Program Files) — كان os.makedirs('logs') هنا يُسقط البرنامج عند التشغيل.
try:
    os.makedirs('resources', exist_ok=True)
except OSError:
    pass

# ── عامل الترجمة المحلية (NLLB) ──────────────────────────────────
# في النسخة المجمّعة (EXE) لا يوجد مفسّر بايثون منفصل: البرنامج نفسه هو المُشغِّل،
# فيُستدعى العامل بالوسم --nllb-worker قبل تحميل أي شيء من Qt.
if "--nllb-worker" in sys.argv:
    _argv = [a for a in sys.argv[1:] if a != "--nllb-worker"]
    try:
        from local_nmt.worker import main as _worker_main
    except Exception as _exc:                     # noqa: BLE001
        sys.stderr.write("worker import failed: %s\n" % _exc)
        raise SystemExit(2)
    raise SystemExit(_worker_main(_argv))

# عامل تنزيل النماذج في النسخة المجمّعة: بلا Qt ولا نافذة تطبيق ثانية.
if "--local-nmt-download" in sys.argv:
    _argv = [a for a in sys.argv[1:] if a != "--local-nmt-download"]
    try:
        from local_nmt.download_cli import main as _download_main
    except Exception as _exc:                     # noqa: BLE001
        sys.stderr.write("download worker import failed: %s\n" % _exc)
        raise SystemExit(2)
    raise SystemExit(_download_main(_argv))

from utils.crash_handler import install_crash_hook

# ملتقط الانهيارات قبل أي شيء آخر ليسجل أعطاء الإقلاع نفسها
install_crash_hook()          # مجلد بيانات المستخدم (utils/app_paths) — لا بجانب البرنامج

from translator_app import GameTranslatorApp


def main():
    app = GameTranslatorApp()
    app.run()


if __name__ == "__main__":
    main()

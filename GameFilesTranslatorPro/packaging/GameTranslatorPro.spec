# -*- mode: python ; coding: utf-8 -*-
"""
ملف تجميع PyInstaller — نسخة onedir قابلة للتثبيت.

لماذا onedir لا onefile؟ نسخة onefile تفكّ 400+ ميغابايت في مجلّد مؤقّت عند كل
تشغيل (بطء إقلاع + حجب مكافح الفيروسات)، ولا تسمح بتركيب الملفات في برنامج
تثبيت. onedir يعطي مجلّداً واحداً (GameTranslatorPro/) يوزّعه Inno Setup.

التشغيل المباشر:
    python packaging/build_package.py
أو يدوياً:
    pyinstaller --noconfirm packaging/GameTranslatorPro.spec
"""

import os

from PyInstaller.utils.hooks import collect_all

try:                                    # يوفّره PyInstaller عند التجميع
    HERE = SPECPATH                     # noqa: F821
except NameError:                       # عند فحص الملف أو تشغيله بلا PyInstaller
    HERE = os.path.dirname(os.path.abspath(__file__))

PROJECT_DIR = os.path.abspath(os.path.join(HERE, ".."))
APP_NAME = "GameTranslatorPro"
ICON = os.path.join(HERE, "app.ico")
VERSION_FILE = os.path.join(HERE, "version_info.txt")
RUNTIME_HOOK = os.path.join(HERE, "rthook_bootstrap.py")

# ── وحدات المشروع: تُعدّ من الملفات على القرص، لا بالاستيراد ──
# لماذا لا collect_submodules؟ لأنها **تستورد** الحزمة لتعدّ وحداتها، وأي خطأ
# استيراد (مكتبة نظام ناقصة، تعارض إصدار) يجعلها تُسقط الوحدات بصمت:
#   WARNING: Failed to collect submodules for 'ui' because importing 'ui' raised…
# فتُبنى نسخة ناقصة تعمل حتى تنادي شاشة معيّنة ثم تفشل. العدّ من الملفات
# لا يستورد شيئاً، ثم نتحقّق في النهاية أن كل ملف دخل فعلاً في الحزمة.
OWN_PACKAGES = ("ui", "utils", "file_handlers", "translation_engine", "qa", "local_nmt")


def project_modules(package):
    """أسماء كل وحدات حزمة داخل المشروع (من الملفات، بلا استيراد)."""
    names = []
    base = os.path.join(PROJECT_DIR, package)
    for root, _dirs, files in os.walk(base):
        rel = os.path.relpath(root, PROJECT_DIR).replace(os.sep, ".")
        if "__pycache__" in rel:
            continue
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            leaf = name[:-3]
            names.append(rel if leaf == "__init__" else "{}.{}".format(rel, leaf))
    return names


PROJECT_MODULES = []
for _package in OWN_PACKAGES:
    PROJECT_MODULES += project_modules(_package)

hiddenimports = ["_version"] + PROJECT_MODULES

# ── مكتبات خارجية تُحمَّل كسولاً (داخل دوال) فلا يراها المحلّل ──
hiddenimports += [
    # الترجمات عبر الإنترنت
    "translators", "translators.server",
    "deep_translator", "deep_translator.google", "deep_translator.mymemory",
    # Qt
    "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg",
    "shiboken6",
    # الشبكة والتحقّق
    "requests", "certifi", "urllib3", "charset_normalizer", "idna",
    "bs4",
    # قراءة الملفات وحزم الألعاب
    "chardet", "langdetect",
    "lxml", "lxml.etree", "lxml.html",
    "UnityPy", "Crypto.Cipher.AES", "lz4.block", "zstandard",
    # الصور
    "PIL", "PIL.Image",
]

# ── بيانات تُجمع كاملة مع مكتباتها ──
datas, binaries = [], []
for _package in ("translators", "deep_translator", "langdetect", "chardet", "UnityPy"):
    _d, _b, _h = collect_all(_package)
    datas += _d
    binaries += _b
    hiddenimports += _h

# ── ملفات بيانات البرنامج (تُقرأ من جوار الـEXE؛ الخطّاف يستشفي الناقص) ──
for _name in ("glossary.json", "custom_protection.json", "json_patterns.json"):
    _path = os.path.join(PROJECT_DIR, _name)
    if os.path.exists(_path):
        datas.append((_path, "."))

for _name in ("assets", "resources"):
    _path = os.path.join(PROJECT_DIR, _name)
    if os.path.isdir(_path):
        datas.append((_path, _name))

# ── استبعادات: توفير حجم ومنع تعارضات ──
# ملاحظة مقصودة: ctranslate2 / tokenizers / sentencepiece **غير** مجمّعة.
# الترجمة المحلية اختيارية، وحجمها مئات الميغابايتات، وتُثبَّت من نسخة
# بايثون عند المستخدم (البرنامج يعمل بلاها وتُعطَّل الميزة فقط).
excludes = [
    "matplotlib", "scipy", "pandas", "numpy",
    "notebook", "jupyter", "IPython", "pytest", "_pytest",
    "PySide6.QtTest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtQuick", "PySide6.QtQml", "PySide6.Qt3DCore",
    "tkinter", "test", "unittest",
]

a = Analysis(                                    # noqa: F821
    [os.path.join(PROJECT_DIR, "main.py")],
    pathex=[PROJECT_DIR],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[RUNTIME_HOOK],
    excludes=excludes,
    noarchive=False,
)

# ── حارس الاكتمال: لا نسخة ناقصة بصمت ──
_bundled = {entry[0] for entry in a.pure}        # noqa: F821
_missing = [name for name in PROJECT_MODULES if name not in _bundled]
if _missing:
    raise SystemExit("وحدات مشروع لم تدخل الحزمة ({}) — البناء متوقّف: {}".format(
        len(_missing), ", ".join(sorted(_missing)[:10])))

pyz = PYZ(a.pure)                                # noqa: F821

exe = EXE(                                       # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                                   # UPX يفسد مكتبات Qt — ممنوع
    console=False,
    disable_windowed_traceback=False,
    icon=ICON if os.path.exists(ICON) else None,
    version=VERSION_FILE if os.path.exists(VERSION_FILE) else None,
)

coll = COLLECT(                                  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

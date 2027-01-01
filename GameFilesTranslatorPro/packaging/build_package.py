#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بناء حزمة قابلة للتثبيت بخطوة واحدة.

    python packaging/build_package.py                 # EXE + مثبّت
    python packaging/build_package.py --no-installer  # EXE مجلّد فقط
    python packaging/build_package.py --zip            # EXE مضغوط (نسخة محمولة)

المراحل:
  1) أيقونة .ico من assets/app_icon.png
  2) ملف معلومات الإصدار من _version.py (رقم الإصدار لا يُكرَّر يدوياً)
  3) PyInstaller (onedir) ⇒ dist/GameTranslatorPro/
  4) تجهيز مجلّد التشغيل: نسخ ملفات البيانات بجوار الـEXE وإنشاء مجلّدات العمل
  5) Inno Setup (إن وُجد) ⇒ dist_installer/GameFilesTranslatorPro-Setup-<ver>.exe

ملاحظة صريحة: هذا السكربت يُنتج الحزمة، ولا يثبّتها ولا يشغّلها. التجربة
الحقيقية على جهاز ويندوز — انظر دليل_التثبيت.md.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(HERE)
DIST_DIR = os.path.join(PROJECT_DIR, "dist", "GameTranslatorPro")

#: اسم الملف التنفيذي على ويندوز (وهو ما يتوقّعه سكربت المثبّت والاختصارات).
EXE_NAME_WINDOWS = "GameTranslatorPro.exe"

#: اسمه على غير ويندوز بلا لاحقة — كان الفحص يطلبه دائماً بـ`.exe` فيفشل
#: بناء لينكس/ماك في مرحلة التحقّق بعد نجاح PyInstaller تماماً.
EXE_NAME = EXE_NAME_WINDOWS if os.name == "nt" else "GameTranslatorPro"
ISS = os.path.join(HERE, "GameTranslatorPro.iss")
SPEC = os.path.join(HERE, "GameTranslatorPro.spec")

#: ملفات/مجلّدات تُنسخ بجوار الـEXE (البرنامج يقرأها من مجلّد العمل).
SIDE_FILES = ("glossary.json", "custom_protection.json", "json_patterns.json")
SIDE_DIRS = ("assets", "resources")
WORK_DIRS = ()   # منذ 3.8.1: logs/models/progress في مجلد بيانات المستخدم

#: مواضع Inno Setup على ويندوز (ثابت 64/32 بت) ثم PATH.
ISCC_CANDIDATES = (
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
)


def log(message: str = "") -> None:
    print(message, flush=True)


def title(message: str) -> None:
    log()
    log("=" * 64)
    log("  " + message)
    log("=" * 64)


# ── 1) الأيقونة ومعلومات الإصدار ────────────────────────────────
def prepare_assets() -> str:
    from make_icon import make_ico
    from make_version_info import read_version, write_version_info

    ico = make_ico(PROJECT_DIR)
    version_file = write_version_info(PROJECT_DIR)
    info = read_version(PROJECT_DIR)
    log("   الأيقونة     : {} ({} بايت)".format(ico, os.path.getsize(ico)))
    log("   معلومات الإصدار: {}".format(os.path.basename(version_file)))
    log("   الإصدار       : {}  (كود {})".format(info["version"], info["code"]))
    return info["version"]


# ── 2) PyInstaller ──────────────────────────────────────────────
def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
        return
    except ImportError:
        log("   PyInstaller غير مثبّت — أثبّته الآن…")
        result = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade",
                                 "--disable-pip-version-check", "pyinstaller"])
        if result.returncode != 0:
            raise SystemExit("تعذّر تثبيت PyInstaller. نفّذ يدوياً: "
                             "{} -m pip install pyinstaller".format(sys.executable))


def run_pyinstaller() -> None:
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", SPEC]
    log("   $ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=PROJECT_DIR)
    if result.returncode != 0:
        raise SystemExit("فشل PyInstaller (رمز {}).".format(result.returncode))


def verify_dist() -> str:
    exe = os.path.join(DIST_DIR, EXE_NAME)
    if not os.path.exists(exe):
        raise SystemExit("لم أجد {} — راجع مخرجات PyInstaller أعلاه.".format(exe))
    size_mb = os.path.getsize(exe) / (1024 * 1024)
    log("   EXE: {} ({:.1f} ميغابايت)".format(exe, size_mb))
    return exe


# ── 3) تجهيز مجلّد التشغيل ─────────────────────────────────────
def stage_runtime_folder() -> None:
    """ينسخ البيانات بجوار الـEXE ويُنشئ مجلّدات العمل (لا يستبدل موجوداً)."""
    for name in SIDE_FILES:
        source = os.path.join(PROJECT_DIR, name)
        target = os.path.join(DIST_DIR, name)
        if os.path.exists(source) and not os.path.exists(target):
            shutil.copy2(source, target)
            log("   + " + name)
    for name in SIDE_DIRS:
        source = os.path.join(PROJECT_DIR, name)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(DIST_DIR, name), dirs_exist_ok=True)
            log("   + {}/".format(name))
    for name in WORK_DIRS:
        os.makedirs(os.path.join(DIST_DIR, name), exist_ok=True)
    if WORK_DIRS:
        log("   مجلّدات العمل: {}".format(" · ".join(WORK_DIRS)))


def folder_size(path: str) -> float:
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total / (1024 * 1024)


# ── 4) Inno Setup ──────────────────────────────────────────────
def find_iscc() -> str | None:
    for candidate in ISCC_CANDIDATES:
        if os.path.exists(candidate):
            return candidate
    return shutil.which("ISCC") or shutil.which("iscc")


def build_installer(version: str) -> str | None:
    iscc = find_iscc()
    if not iscc:
        log("   لم أجد Inno Setup (ISCC.exe) — تخطّيت المثبّت.")
        log("   ثبّته من: https://jrsoftware.org/isdl.php  ثم أعد التشغيل.")
        return None
    cmd = [iscc, "/DMyAppVersion={}".format(version), ISS]
    log("   $ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=HERE)
    if result.returncode != 0:
        log("   فشل بناء المثبّت (رمز {}) — مجلّد dist جاهز على أي حال."
            .format(result.returncode))
        return None
    out_dir = os.path.join(PROJECT_DIR, "dist_installer")
    setups = [os.path.join(out_dir, n) for n in os.listdir(out_dir)
              if n.lower().endswith(".exe")] if os.path.isdir(out_dir) else []
    if not setups:
        return None
    latest = max(setups, key=os.path.getmtime)
    log("   المثبّت: {} ({:.1f} ميغابايت)".format(
        latest, os.path.getsize(latest) / (1024 * 1024)))
    return latest


PORTABLE_NOTE = (
    "هذا الملف يجعل البرنامج «محمولاً»: الإعدادات والقاموس والأنماط وذاكرة الترجمة\n"
    "تُحفظ بجانب البرنامج (للفلاشة) بدل مجلد المستخدم. احذفه ليعود للوضع العادي.\n"
    "This file makes the app portable: data is kept next to the exe.\n")


def add_portable_marker(zip_path: str) -> None:
    """النسخة المضغوطة وحدها محمولة — لا يوضع portable.txt في dist لأن المثبّت يأخذ منه."""
    import zipfile
    root = os.path.basename(DIST_DIR)
    with zipfile.ZipFile(zip_path, "a", zipfile.ZIP_DEFLATED) as zf:
        if root + "/portable.txt" not in zf.namelist():
            zf.writestr(root + "/portable.txt", PORTABLE_NOTE.encode("utf-8"))


def build_zip(version: str) -> str:
    archive = os.path.join(PROJECT_DIR, "dist_zip", "GameTranslatorPro-{}-portable".format(version))
    path = shutil.make_archive(archive, "zip", os.path.join(PROJECT_DIR, "dist"))
    add_portable_marker(path)
    log("   ZIP: {} ({:.1f} ميغابايت)".format(path, os.path.getsize(path) / (1024 * 1024)))
    return path


# ── التشغيل ────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="بناء حزمة Game Files Translator Pro")
    parser.add_argument("--no-installer", action="store_true", help="تخطّي Inno Setup")
    parser.add_argument("--zip", action="store_true", help="أنشئ ZIP محمولاً أيضاً")
    args = parser.parse_args(argv)

    title("بناء حزمة التثبيت")
    log("   المشروع : {}".format(PROJECT_DIR))
    log("   بايثون  : {} ({})".format(sys.executable, sys.version.split()[0]))

    title("[1/4] الأيقونة ومعلومات الإصدار")
    version = prepare_assets()

    title("[2/4] PyInstaller (onedir)")
    ensure_pyinstaller()
    run_pyinstaller()
    verify_dist()

    title("[3/4] تجهيز مجلّد التشغيل")
    stage_runtime_folder()
    log("   حجم المجلّد: {:.0f} ميغابايت".format(folder_size(DIST_DIR)))

    title("[4/4] المثبّت")
    installer = None if args.no_installer else build_installer(version)
    archive = build_zip(version) if args.zip else None

    title("انتهى")
    log("   مجلّد التطبيق : {}".format(DIST_DIR))
    log("   المثبّت       : {}".format(installer or "— (غير مبني)"))
    if archive:
        log("   ZIP محمول    : {}".format(archive))
    log()
    log("   لم يُشغَّل البرنامج هنا. التجربة الحقيقية على ويندوز: انظر دليل_التثبيت.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
فحص توافق ويندوز — أمر واحد يجيب: «هل يعمل البرنامج على ويندوز؟»

    python -m qa.win_compat_check              # فحص كامل بلا فتح نافذة
    python -m qa.win_compat_check --gui        # يضيف بناء النافذة الرئيسية (Qt offscreen)
    python -m qa.win_compat_check --quiet      # الملخّص فقط

ماذا يفحص؟
  1. إصدار بايثون والنظام.
  2. وجود الاعتماديات في requirements.txt.
  3. صحة صياغة كل ملفات .py (compileall).
  4. استيراد كل وحدة في المشروع — يكشف استيراداً خاصاً بلينكس (fcntl/termios/pwd…)
     أو مكتبة ناقصة عند الإقلاع.
  5. كتابة مجلد بيانات المستخدم (%APPDATA%) — أكثر ما ينكسر بعد نقل الكود.
  6. دورة كاملة (تحميل ← ترجمة ← حفظ ← إعادة تحميل) على ثمانية معالجات ملفات،
     داخل مجلد اسمه عربي وفيه مسافة، مع التحقق من بقاء CRLF وصلاحية JSON/XML.
  7. (اختياري) بناء النافذة الرئيسية بلا عرض، ثم إغلاقها.

الرمز العائد 1 يعني وجود فشل — صالح للـ CI قبل بناء الـ EXE.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import pkgutil
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_PASS, _FAIL, _WARN = "PASS", "FAIL", "WARN"
_results: list[tuple[str, str, str]] = []


def _record(status: str, name: str, detail: str = "") -> None:
    _results.append((status, name, detail))


def _ok(cond: bool, name: str, detail: str = "") -> bool:
    _record(_PASS if cond else _FAIL, name, detail)
    return cond


# ── 1) البيئة ────────────────────────────────────────────────────
def check_env() -> None:
    v = sys.version_info
    _record(_PASS if v >= (3, 9) else _FAIL, "python",
            "%d.%d.%d على %s" % (v.major, v.minor, v.micro, sys.platform))
    _record(_PASS if os.name == "nt" else _WARN, "platform", os.name)


# ── 2) الاعتماديات ───────────────────────────────────────────────
REQUIRED = ["PySide6", "requests", "chardet", "lxml", "langdetect", "bs4",
            "deep_translator", "UnityPy", "Crypto", "lz4",
            "zstandard", "translators"]


def check_deps() -> None:
    missing = []
    for mod in REQUIRED:
        try:
            importlib.import_module(mod)
        except Exception:
            missing.append(mod)
    _ok(not missing, "dependencies",
        "كلها موجودة" if not missing else "ناقصة: " + ", ".join(missing))


# ── 3) صياغة الملفات ─────────────────────────────────────────────
#: مجلدات لا تُفحص: البيئة الافتراضية والمخرجات — فحصها يضيف آلاف الملفات
#: ودقائقَ إلى كل بناء، ولا يقول شيئاً عن كود المشروع.
_SKIP_DIRS = {".venv", "venv", "env", "dist", "dist_zip", "build",
              "__pycache__", ".git", ".workbuddy-ai", "node_modules"}


def check_syntax() -> None:
    import py_compile
    bad, count = [], 0
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            count += 1
            try:
                py_compile.compile(path, doraise=True)
            except py_compile.PyCompileError as exc:
                bad.append(os.path.relpath(path, ROOT))
    _ok(not bad, "syntax",
        "%d ملفاً" % count if not bad else " | ".join(bad[:5]))


# ── 4) استيراد كل الوحدات ────────────────────────────────────────
PACKAGES = ["ui", "utils", "qa", "file_handlers", "translation_engine", "local_nmt"]


def check_imports() -> None:
    bad, count = [], 0
    for pkg in PACKAGES:
        try:
            mod = importlib.import_module(pkg)
        except Exception as exc:
            bad.append("%s (%s)" % (pkg, exc))
            continue
        for info in pkgutil.walk_packages(mod.__path__, pkg + "."):
            try:
                importlib.import_module(info.name)
                count += 1
            except Exception as exc:
                bad.append("%s (%s: %s)" % (info.name, type(exc).__name__, str(exc)[:90]))
    _ok(not bad, "imports", "%d وحدة" % count if not bad else " | ".join(bad[:5]))


# ── 5) مجلد بيانات المستخدم ─────────────────────────────────────
def check_user_dir() -> None:
    from utils import app_paths
    try:
        d = app_paths.data_dir()
        probe = os.path.join(d, ".write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        _ok(True, "user_data_dir", d)
    except Exception as exc:
        _ok(False, "user_data_dir", "%s: %s" % (type(exc).__name__, exc))


# ── 6) دورة معالجات الملفات على مسار عربي ──────────────────────
SAMPLES = {
    "game.json": ('{\r\n  "menu": {"start": "Start Game", "quit": "Quit"}\r\n}\r\n', "utf-8"),
    "strings.csv": ("id,text\r\n1,Start Game\r\n2,Quit\r\n", "utf-8-sig"),
    "config.ini": ("[Menu]\r\nstart=Start Game\r\nquit=Quit\r\n", "utf-8"),
    "sub.srt": ("1\r\n00:00:01,000 --> 00:00:02,000\r\nHello there\r\n\r\n"
                "2\r\n00:00:03,000 --> 00:00:04,000\r\nGoodbye\r\n", "utf-8"),
    "messages.po": ('msgid ""\r\nmsgstr ""\r\n"Content-Type: text/plain; charset=UTF-8\\n"\r\n\r\n'
                    'msgid "Start Game"\r\nmsgstr ""\r\n\r\nmsgid "Quit"\r\nmsgstr ""\r\n', "utf-8"),
    "app.properties": ("menu.start=Start Game\r\nmenu.quit=Quit\r\n", "utf-8"),
    "ui.xml": ('<?xml version="1.0" encoding="utf-8"?>\r\n<root>\r\n'
               '  <s id="1">Start Game</s>\r\n</root>\r\n', "utf-8"),
    "readme.txt": ("Start Game\r\nQuit\r\n", "utf-8"),
}


def check_handlers() -> None:
    from file_handlers import handler_for_path
    base = os.path.join(tempfile.gettempdir(), "gtp فحص ويندوز", "لعبة تجريبية")
    shutil.rmtree(os.path.dirname(base), ignore_errors=True)
    os.makedirs(base, exist_ok=True)
    failed = []
    for name, (content, enc) in SAMPLES.items():
        path = os.path.join(base, name)
        try:
            with open(path, "w", encoding=enc, newline="") as f:
                f.write(content)
            h = handler_for_path(path)
            if h is None:
                failed.append(name + ":no_handler")
                continue
            entries = h.load(path)
            if not entries:
                failed.append(name + ":load_empty")
                continue
            entries[0]["translated"] = "ابدأ اللعبة"
            entries[0]["is_modified"] = True
            h.save(path, entries, getattr(h, "encoding", enc) or enc)
            raw = open(path, "rb").read()
            back = raw.decode(getattr(h, "encoding", "utf-8") or "utf-8", errors="replace")
            if "ابدأ اللعبة" not in back:
                failed.append(name + ":not_saved")
                continue
            if name.endswith(".json"):
                json.loads(back.lstrip("\ufeff"))
            if name.endswith(".xml"):
                import xml.etree.ElementTree as ET
                ET.fromstring(back.lstrip("\ufeff"))
            if b"\r\n" in content.encode(enc) and b"\r\n" not in raw:
                failed.append(name + ":crlf_lost")
        except Exception as exc:
            failed.append("%s:%s" % (name, type(exc).__name__))
    _ok(not failed, "handlers",
        "%d معالجاً" % len(SAMPLES) if not failed else " | ".join(failed[:5]))


# ── 7) بناء النافذة (اختياري) ────────────────────────────────────
def check_gui() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QApplication
        from utils.config import ConfigManager
        from utils.logger import AppLogger
        app = QApplication.instance() or QApplication([])
        from ui.pro_window import ProMainWindow
        w = ProMainWindow(ConfigManager(), AppLogger())
        app.processEvents()
        w.close()
        _ok(True, "main_window", type(w).__name__)
    except Exception as exc:
        _ok(False, "main_window", "%s: %s" % (type(exc).__name__, str(exc)[:160]))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="win_compat_check")
    p.add_argument("--gui", action="store_true", help="ابنِ النافذة الرئيسية بلا عرض")
    p.add_argument("--quiet", "-q", action="store_true", help="الملخّص فقط")
    args = p.parse_args(argv)

    check_env()
    check_deps()
    check_syntax()
    check_imports()
    check_user_dir()
    check_handlers()
    if args.gui:
        check_gui()

    if not args.quiet:
        print("\n  فحص توافق ويندوز\n  " + "─" * 58)
        for status, name, detail in _results:
            mark = {"PASS": "✔", "FAIL": "✘", "WARN": "!"}[status]
            print("  %s %-16s %s" % (mark, name, detail))

    failed = [r for r in _results if r[0] == _FAIL]
    print("\n  %s — %d/%d ناجح%s\n" % (
        "متوافق مع ويندوز" if not failed else "توجد مشاكل",
        len(_results) - len(failed), len(_results),
        "" if not failed else "، الفاشل: " + ", ".join(r[1] for r in failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

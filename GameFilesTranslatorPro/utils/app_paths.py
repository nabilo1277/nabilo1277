#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
أين يحفظ البرنامج بيانات المستخدم — مصدر واحد لكل المسارات.

قبل 3.8.1 كانت الإعدادات والسجلات والأنماط والقاموس وذاكرة الترجمة تُكتب **بجانب البرنامج**.
إن ثُبّت في ‎Program Files‎ (أو أي مجلد للقراءة فقط) يفشل الحفظ بصمت، بل كان إنشاء مجلد
‎logs‎ عند التشغيل يُسقط البرنامج. الآن:

    ويندوز   %APPDATA%\\GameFilesTranslatorPro           (الإعدادات، الأنماط، القاموس، الذاكرة)
             %LOCALAPPDATA%\\GameFilesTranslatorPro      (السجلات والنماذج الكبيرة — لا تتنقّل مع الحساب)
    ماك      ~/Library/Application Support/GameFilesTranslatorPro
    لينكس    $XDG_DATA_HOME (أو ~/.local/share)/GameFilesTranslatorPro

• **الترحيل تلقائي وآمن:** أول مرة يُطلب فيها ملف، إن لم يوجد في المجلد الجديد ووُجد بجانب
  البرنامج (نسخة سابقة) أو داخل حزمة exe (القيم الافتراضية) ⇒ يُنسخ. **لا يُحذف ولا يُنقل أي أصل.**
• **وضع محمول:** ملف ‎portable.txt‎ بجانب البرنامج ⇒ كل شيء يبقى بجانبه كما كان (للفلاشة).
• ‎GTP_DATA_DIR‎ يتجاوز كل ذلك (الاختبارات)، ومتغيّرات ‎GTP_*‎ الخاصة بكل ملف تبقى لها الأولوية.
• إن تعذّر إنشاء مجلد المستخدم (حالة نادرة) يُرجع مجلد البرنامج — كالسلوك القديم، لا أسوأ.
"""

from __future__ import annotations

import os
import shutil
import sys
from typing import Iterable

APP_DIR_NAME = "GameFilesTranslatorPro"     # نفس اسم مجلد مفاتيح API (secret_store)
PORTABLE_MARKER = "portable.txt"


def program_dir() -> str:
    """مجلد البرنامج: بجانب exe في النسخة المجمّعة، وجذر المشروع عند التشغيل من المصدر."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bundle_dir() -> str:
    """القيم الافتراضية المرفقة داخل exe (PyInstaller)."""
    return getattr(sys, "_MEIPASS", "") or ""


def is_portable() -> bool:
    if os.environ.get("GTP_PORTABLE", "").strip() in ("1", "true", "yes"):
        return True
    return os.path.exists(os.path.join(program_dir(), PORTABLE_MARKER))


def _os_base(local: bool) -> str:
    home = os.path.expanduser("~")
    if os.name == "nt":
        if local:
            return os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or home
        return os.environ.get("APPDATA") or home
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support")
    if local:
        return os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")


def _ensure(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        return os.access(path, os.W_OK)
    except OSError:
        return False


def data_dir(local: bool = False) -> str:
    """مجلد بيانات المستخدم (يُنشأ عند الحاجة). local=True للسجلات والنماذج الكبيرة."""
    override = os.environ.get("GTP_DATA_DIR", "").strip()
    if override:
        path = os.path.join(override, "local") if local else override
        _ensure(path)
        return path
    if is_portable():
        return program_dir()
    path = os.path.join(_os_base(local), APP_DIR_NAME)
    if _ensure(path):
        return path
    return program_dir()                         # لا مجلد مستخدم قابل للكتابة: السلوك القديم


def _copy_if_missing(src: str, dst: str) -> bool:
    if os.path.exists(dst) or not src or not os.path.isfile(src):
        return False
    if os.path.abspath(src) == os.path.abspath(dst):
        return False
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".migrating"
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)                     # لا نصف ملف إن انقطع النسخ
        return True
    except OSError:
        return False


def user_file(name: str, companions: Iterable[str] = ()) -> str:
    """مسار ملف بيانات المستخدم، مع ترحيله مرة واحدة من جوار البرنامج أو من حزمة exe.

    companions: لواحق ملفات مرافقة تُنسخ معه (‎-wal‎ و‎-shm‎ لقاعدة SQLite: بدونها تضيع
    آخر الكتابات التي لم تُدمج بعد في الملف الرئيسي)."""
    base = data_dir()
    dst = os.path.join(base, name)
    if not os.path.exists(dst):
        for src_dir in (program_dir(), _bundle_dir()):
            src = os.path.join(src_dir, name) if src_dir else ""
            if _copy_if_missing(src, dst):
                for suf in companions:
                    _copy_if_missing(src + suf, dst + suf)
                break
    return dst


def user_dir(name: str, local: bool = False, keep_legacy: bool = False) -> str:
    """مجلد داخل بيانات المستخدم (يُنشأ). keep_legacy: مجلد قديم غير فارغ بجانب البرنامج
    يبقى مستعملاً — للنماذج (جيجابايتات لا تُنسخ، وكان المجلد قابلاً للكتابة أصلاً)."""
    if keep_legacy and not is_portable() and not os.environ.get("GTP_DATA_DIR", "").strip():
        old = os.path.join(program_dir(), name)
        try:
            # «غير فارغ» = فيه مجلدات (نماذج محمّلة)؛ README المرفق مع البرنامج لا يُحسب
            if os.path.isdir(old) and any(e.is_dir() for e in os.scandir(old)):
                return old
        except OSError:
            pass
    path = os.path.join(data_dir(local), name)
    _ensure(path)
    return path


def describe() -> str:
    """سطر للمستخدم: أين بياناته."""
    return data_dir()

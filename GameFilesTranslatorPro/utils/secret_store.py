#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مخزن مفاتيح API — خارج config.json.

لماذا؟ كانت المفاتيح تُحفظ نصاً صريحاً داخل config.json بجانب البرنامج، فتنتقل
مع أي نسخة أو ضغط للمجلّد أو لقطة شاشة للإعدادات أو مشاركة لملف السجلّ.

الآن:
  • Windows: تُشفَّر بـ DPAPI ‏(CryptProtectData) المربوط بحساب Windows الحالي —
    لا يفكّها مستخدم آخر ولا جهاز آخر. بلا أي مكتبة إضافية (ctypes فقط).
  • أنظمة أخرى: تُحفظ مُرمَّزة (غير صريحة) في ملف صلاحياته 600.
  • الملف في مجلّد بيانات المستخدم (%APPDATA%\\GameFilesTranslatorPro\\api_keys.dat)
    لا في مجلّد البرنامج.

يمكن تغيير المسار بمتغيّر البيئة GTP_KEYS_FILE (للاختبارات/النسخ المحمولة).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import base64
import json
import os
import sys
import threading
from typing import Dict, Optional

APP_DIR_NAME = "GameFilesTranslatorPro"
_ENTROPY = b"GTP-api-keys-v1"


def default_path() -> str:
    env = os.environ.get("GTP_KEYS_FILE", "").strip()
    if env:
        return env
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, APP_DIR_NAME, "api_keys.dat")


# ══════════════════════════════════════════════════════════════════
#  DPAPI (Windows)
# ══════════════════════════════════════════════════════════════════

def _dpapi_available() -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes  # noqa: F401
        ctypes.windll.crypt32  # type: ignore[attr-defined]
        return True
    except Exception:
        _swallowed()
        return False


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return DATA_BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.windll.crypt32      # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32    # type: ignore[attr-defined]
    inp, _b1 = blob(data)
    ent, _b2 = blob(_ENTROPY)
    out = DATA_BLOB()
    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(inp), "GTP API key", ctypes.byref(ent), None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
    else:
        ok = fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI failed ({})".format(ctypes.GetLastError()))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


# ══════════════════════════════════════════════════════════════════
#  الترميز البديل (غير Windows)
# ══════════════════════════════════════════════════════════════════

def _xor(data: bytes) -> bytes:
    key = _ENTROPY
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


class SecretStore:
    """مخزن بسيط: معرّف المزوّد ← المفتاح. آمن للخيوط."""

    def __init__(self, path: Optional[str] = None, *, use_dpapi: Optional[bool] = None) -> None:
        self.path = path or default_path()
        self.use_dpapi = _dpapi_available() if use_dpapi is None else bool(use_dpapi)
        self._lock = threading.Lock()
        self._cache: Optional[Dict[str, str]] = None
        self.last_error = ""

    # ── وصف للواجهة ──────────────────────────────────────────────
    @property
    def scheme(self) -> str:
        return "dpapi" if self.use_dpapi else "local"

    def describe_ar(self) -> str:
        if self.use_dpapi:
            return "المفاتيح مشفّرة بحساب Windows الحالي (DPAPI) ومحفوظة خارج config.json."
        return "المفاتيح محفوظة مُرمَّزة في ملف خاص بالمستخدم خارج config.json."

    # ── الترميز ──────────────────────────────────────────────────
    def _encode(self, value: str) -> str:
        raw = value.encode("utf-8")
        if self.use_dpapi:
            return "d:" + base64.b64encode(_dpapi(raw, True)).decode("ascii")
        return "x:" + base64.b64encode(_xor(raw)).decode("ascii")

    def _decode(self, blob: str) -> str:
        if not isinstance(blob, str) or len(blob) < 2:
            return ""
        tag, body = blob[:2], blob[2:]
        data = base64.b64decode(body.encode("ascii"))
        if tag == "d:":
            return _dpapi(data, False).decode("utf-8")
        if tag == "x:":
            return _xor(data).decode("utf-8")
        return ""

    # ── قراءة/كتابة ──────────────────────────────────────────────
    def _load(self) -> Dict[str, str]:
        if self._cache is not None:
            return self._cache
        result: Dict[str, str] = {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            for pid, blob in (doc.get("keys") or {}).items():
                try:
                    val = self._decode(blob)
                except Exception as exc:   # مفتاح من حساب/جهاز آخر
                    _swallowed()
                    self.last_error = "تعذّر فك مفتاح {}: {}".format(pid, exc)
                    continue
                if val:
                    result[str(pid)] = val
        except FileNotFoundError:
            pass
        except Exception as exc:
            _swallowed()
            self.last_error = "ملف المفاتيح تالف: {}".format(exc)
        self._cache = result
        return result

    def _write(self, keys: Dict[str, str]) -> None:
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        doc = {"version": 1, "scheme": self.scheme,
               "keys": {pid: self._encode(v) for pid, v in sorted(keys.items()) if v}}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            _swallowed()
        os.replace(tmp, self.path)

    def get(self, pid: str) -> str:
        with self._lock:
            return self._load().get(pid, "")

    def all(self) -> Dict[str, str]:
        with self._lock:
            return dict(self._load())

    def set(self, pid: str, value: str) -> None:
        self.set_many({pid: value})

    def set_many(self, values: Dict[str, str]) -> None:
        with self._lock:
            keys = dict(self._load())
            changed = False
            for pid, value in values.items():
                value = (value or "").strip()
                if value:
                    if keys.get(pid) != value:
                        keys[pid] = value
                        changed = True
                elif pid in keys:
                    del keys[pid]
                    changed = True
            if changed:
                self._write(keys)
            self._cache = keys


_STORE: Optional[SecretStore] = None


def get_store() -> SecretStore:
    global _STORE
    if _STORE is None or _STORE.path != default_path():
        _STORE = SecretStore()
    return _STORE


def reset_store_cache() -> None:
    global _STORE
    _STORE = None

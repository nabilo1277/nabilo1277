#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إنشاء أيقونة البرنامج بصيغة .ico من assets/app_icon.png.

لماذا: PyInstaller و Inno Setup يطلبان صيغة .ico لأيقونة الملف واختصار سطح
المكتب. المستودع فيه PNG فقط، فنتحوّل هنا ولا نضيف ملفاً ثنائياً غامضاً.
"""

from __future__ import annotations

import os
import sys

#: المقاسات التي تُخزَّن داخل الـICO (16 للسطر في مستكشف الملفات، 256 للعرض الكبير).
SIZES = (16, 24, 32, 48, 64, 128, 256)


def source_png(project_dir: str) -> str:
    for name in ("app_icon.png", "app_icon_small.png"):
        path = os.path.join(project_dir, "assets", name)
        if os.path.exists(path):
            return path
    raise SystemExit("لم أجد assets/app_icon.png")


def make_ico(project_dir: str, out_path: str | None = None) -> str:
    """يحوّل PNG إلى ICO متعدّد المقاسات ويُرجع المسار."""
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - بيئة بلا Pillow
        raise SystemExit("Pillow غير مثبّت: pip install pillow")

    src = source_png(project_dir)
    out_path = out_path or os.path.join(project_dir, "packaging", "app.ico")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    img = Image.open(src).convert("RGBA")
    if img.width < 256 or img.height < 256:
        img = img.resize((256, 256), Image.LANCZOS)
    img.save(out_path, format="ICO", sizes=[(s, s) for s in SIZES])
    return out_path


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = make_ico(root)
    print("ICO:", path, os.path.getsize(path), "bytes")
    sys.exit(0)

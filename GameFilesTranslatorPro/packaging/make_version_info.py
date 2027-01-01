#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
يولّد ملف معلومات الإصدار الذي يقرأه PyInstaller لوضع خصائص الـEXE
(Version / Product name) — مصدرها الوحيد `_version.py`.
"""

from __future__ import annotations

import importlib.util
import os

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={filevers},
    prodvers={prodvers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', '{company}'),
        StringStruct('FileDescription', '{description}'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', '{internal}'),
        StringStruct('LegalCopyright', '{copyright}'),
        StringStruct('OriginalFilename', '{filename}'),
        StringStruct('ProductName', '{product}'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def read_version(project_dir: str) -> dict:
    """يقرأ `_version.py` بلا استيراد الحزمة (مسار مباشر)."""
    path = os.path.join(project_dir, "_version.py")
    spec = importlib.util.spec_from_file_location("_version_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        "name": getattr(module, "__app_name__", "Game Files Translator Pro"),
        "version": getattr(module, "__version__", "0.0.0"),
        "code": int(getattr(module, "__version_code__", 0)),
        "author": getattr(module, "__author__", "Xmaghrabi"),
        "copyright": "Copyright (c) 2026 {}. All rights reserved.".format(
            getattr(module, "__author__", "Xmaghrabi")),
    }


def tuple_of_four(version: str) -> tuple:
    parts = [p for p in str(version).replace("-", ".").split(".") if p.isdigit()]
    nums = [int(p) for p in parts][:4]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)


def write_version_info(project_dir: str, out_path: str | None = None) -> str:
    info = read_version(project_dir)
    out_path = out_path or os.path.join(project_dir, "packaging", "version_info.txt")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    body = TEMPLATE.format(
        filevers=tuple_of_four(info["version"]),
        prodvers=tuple_of_four(info["version"]),
        company=info["author"],
        description=info["name"],
        version=info["version"],
        internal=info["name"],
        copyright=info["copyright"],
        filename="GameTranslatorPro.exe",
        product=info["name"],
    )
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return out_path


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    print(write_version_info(root))

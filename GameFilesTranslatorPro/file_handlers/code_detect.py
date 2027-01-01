#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
كشف «الأكواد» التي لا يجب أن تُترجم — أسماء أوامر، ملفات، قفزات، معرّفات.

ترجمة قيمة مثل  "op_code": "Mes"  أو  "target_jump": "LBN_01_002A"  تكسر اللعبة
(المحرك لا يجد الأمر/المشهد/ملف الصوت). القاعدة:
  • جملة فيها مسافة وكلمات  ← نص للترجمة دائماً (حتى لو كان اسم الحقل مريباً).
  • كلمة واحدة بلا مسافات:
      - في حقل اسمه يدلّ على كود (op_code, file_name, target_jump, *_id…) ← كود.
      - أو شكلها شكل كود (snake_case، أرقام، امتداد ملف، مسار، CamelCase) ← كود.
"""

import re

# أجزاء أسماء الحقول التي تحمل أكواداً (تُقارن بعد تقسيم الاسم على _ - . والحروف الكبيرة)
CODE_KEY_PARTS = {
    "id", "ids", "uid", "guid", "uuid", "hash", "ref", "key",
    "op", "opcode", "cmd", "command", "func", "function", "method", "action",
    "type", "kind", "class", "category", "enum", "state", "mode", "flag", "flags", "var",
    "file", "filename", "path", "dir", "folder", "url", "uri", "ext",
    "jump", "goto", "target", "next", "label",
    "cue", "sheet", "voice", "vo", "sound", "se", "sfx", "bgm", "music", "audio",
    "image", "img", "sprite", "texture", "anim", "animation", "bg", "cg", "movie", "video",
    "script", "engine", "block", "scene", "event", "layer", "font", "color", "colour",
    "tag", "icon", "prefab", "asset", "resource", "res", "shader", "material", "version",
}
# أجزاء تدلّ على نص حتى لو وُجد جزء «كودي» معها (label_text، display_name…)
TEXT_KEY_PARTS = {
    "text", "txt", "message", "msg", "line", "lines", "dialog", "dialogue", "speech",
    "title", "caption", "desc", "description", "summary", "tooltip", "hint", "help",
    "name", "label_text", "display", "content", "body", "subtitle", "choice", "option",
    "question", "answer", "prompt", "string", "str", "translation", "value",
}
CONTEXT_KEY_PARTS = {"speaker", "character", "chara", "actor", "talker", "who", "narrator"}

_FILE_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_TOKEN = re.compile(r"^[A-Za-z0-9_\-./\\:#@$%+]+$")


def key_parts(key: str) -> list:
    k = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key or ""))
    return [p for p in re.split(r"[_\-.\s\[\]0-9]+", k.lower()) if p]


def is_code_key(key: str) -> bool:
    parts = key_parts(key)
    if not parts:
        return False
    if any(p in TEXT_KEY_PARTS for p in parts):
        return False
    return any(p in CODE_KEY_PARTS for p in parts)


def is_context_key(key: str) -> bool:
    return any(p in CONTEXT_KEY_PARTS for p in key_parts(key))


def is_sentence(value: str) -> bool:
    """نص طبيعي: فيه مسافة وكلمتان على الأقل فيهما حروف."""
    v = str(value or "").strip()
    return bool(re.search(r"\s", v)) and len(re.findall(r"[^\W\d_]{2,}", v)) >= 2


def looks_like_code(value: str) -> bool:
    """قيمة بشكل كود بغض النظر عن اسم الحقل."""
    v = str(value or "").strip()
    if not v or is_sentence(v):
        return False
    if not re.search(r"[^\W\d_]", v):                 # أرقام ورموز فقط
        return True
    if not _TOKEN.match(v):                           # فيه أحرف غير لاتينية/رموز نص → نص
        return False
    if "_" in v or "/" in v or "\\" in v or "::" in v:
        return True
    if _FILE_EXT.search(v) and not v.endswith((".", "...")):
        return True
    if re.search(r"[A-Za-z]\d|\d[A-Za-z]", v):       # ch1, 002A, vo1
        return True
    if re.search(r"[a-z][A-Z]", v):                   # CamelCase: VoicePlay
        return True
    if v.startswith(("#", "$", "@", "%")):
        return True
    return False


def should_skip(key: str, value: str) -> bool:
    """هل هذه القيمة كود لا يُترجم؟"""
    v = str(value or "").strip()
    if not v or is_sentence(v):
        return False
    return is_code_key(key) or looks_like_code(v)

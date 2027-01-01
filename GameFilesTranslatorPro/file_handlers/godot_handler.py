#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_handlers/godot_handler.py
==============================
معالج مخصّص لملفات محرك Godot Engine 3 & 4 (`.tscn` المشاهد و `.tres` الموارد).

يستخرج النصوص القابلة للترجمة من عقد الواجهة (`[node ...]`) والموارد (`[resource]` / `[sub_resource]`)،
مثل:
  • `text`, `bbcode_text`, `title`, `dialog_text`, `tooltip_text`, `placeholder_text`
  • عناصر القوائم والتبويبات (`popup/item_0/text`, `item_0/text`, `tab_0/title`)
  • حقول الحوارات والمهام والعناصر في موارد `.tres` (`description`, `dialogue`, `message`,
    `speaker`, `character`, `prompt`, `subtitle`, `hint`, `quest_name`, `item_name`)
  • قواميس الحوارات المضمّنة في Godot Dialogue Manager (`"text": "..."`, `"character": "..."`)

ويحمي المسارات (`res://`, `uid://`, `user://`)، ومراجع الموارد (`ExtResource`, `SubResource`, `NodePath`)،
وأسماء الإشارات والدوال البرمجية، ويحفظ الترجمة في موضعها الدقيق دون المساس ببنية المشهد.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Tuple

from .base_handler import FileHandler


# خصائص Godot القياسية القابلة للترجمة داخل [node] و [resource]
_TRANSLATABLE_PROP_RE = re.compile(
    r"^(?:"
    r"text|bbcode_text|title|dialog_text|tooltip_text|placeholder_text|hint_tooltip|"
    r"description|dialogue|message|speaker|character|character_name|prompt|subtitle|"
    r"hint|summary|bio|label|caption|header|footer|"
    r"[a-z0-9_]*_?(?:name|title|text|desc|description|dialogue|message|label|prompt|tooltip)|"
    r"(?:popup/)?item_\d+/text|tab_\d+/title|column_\d+/title"
    r")$",
    re.IGNORECASE,
)

# خصائص تقنية لا تُترجم أبداً حتى لو طابقت لاحقة مثل _name
_EXCLUDED_PROPS = {
    "resource_name",
    "script_name",
    "animation_name",
    "bone_name",
    "layer_name",
    "group_name",
    "bus_name",
    "action_name",
    "signal_name",
    "method_name",
    "class_name",
    "file_name",
    "filename",
    "node_name",
    "scene_name",
    "font_name",
    "shader_name",
    "texture_name",
    "audio_name",
    "id",
    "uid",
    "next_id",
    "parent_id",
    "type",
    "path",
    "resource_path",
}

_SECTION_RE = re.compile(r"^\[([a-zA-Z_]+)(?:\s+([^\]]*))?\]\s*$")
_ATTR_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*"((?:[^"\\]|\\.)*)"')
_PROP_STR_RE = re.compile(
    r'^([ \t]*([a-zA-Z0-9_/]+)[ \t]*=[ \t]*)"((?:[^"\\]|\\.)*)"([ \t]*)$'
)
# دعم نصوص JSON/Dictionary المضمّنة داخل ملفات حوار Godot (مثل Dialogue Manager)
_DICT_STR_RE = re.compile(
    r'("(?P<k>text|dialogue|message|title|description|speaker|character|prompt|label)"\s*:\s*)"(?P<v>(?:[^"\\]|\\.)*)"'
)
_HAS_LETTERS_RE = re.compile(r"[^\W\d_]", re.UNICODE)


def _unescape_gd_string(raw: str) -> str:
    """يحوّل تسلسلات الهروب في نص Godot إلى نص جدول موحّد (مع إبقاء \\n ظاهرة)."""
    return raw.replace('\\"', '"').replace("\\t", "\t").replace("\\\\", "\\")


def _escape_gd_string(text: str) -> str:
    """يعيد تهريب النص لكتابته بأمان داخل علامات اقتباس Godot `"..."`."""
    # نطبع السلاسل بحيث يبقى \n النصي كما هو ولا تنكسر علامات الاقتباس
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in ("n", "t", "r", '"', "\\"):
            out.append(text[i : i + 2])
            i += 2
            continue
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\r":
            pass
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _is_translatable_value(val: str) -> bool:
    s = val.strip()
    if not s:
        return False
    if s.startswith(("res://", "uid://", "user://", "NodePath(", "ExtResource(", "SubResource(")):
        return False
    return bool(_HAS_LETTERS_RE.search(s))


_MESSAGES_RE = re.compile(r'^\s*messages\s*=\s*(?:Packed|Pool)StringArray\s*\(')
_GD_STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')


class GodotHandler(FileHandler):
    """معالج ملفات المشاهد والموارد في محرك Godot (`.tscn`, `.tres`)."""

    SUPPORTED_EXTENSIONS = [".tscn", ".tres"]

    def __init__(self):
        super().__init__()
        self.line_ending: str = "\n"
        self._spans: List[Tuple[int, int]] = []  # (start_offset, end_offset) داخل original_content

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(str(file_path or ""))[1].lower()
        if ext not in (".tscn", ".tres"):
            return False
        try:
            with open(file_path, "rb") as fh:
                head = fh.read(1024).decode("utf-8-sig", errors="replace").lstrip()
            return head.startswith(("[gd_scene", "[gd_resource", "[node", "[resource"))
        except OSError:
            return False

    def load(self, file_path: str) -> List[Dict[str, Any]]:
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")

        self.entries = []
        self._spans = []

        sec_type = ""
        sec_label = ""
        in_gdscript = False

        pos = 0
        for line_num, line in enumerate(self.original_content.splitlines(keepends=True), start=1):
            stripped = line.strip()
            line_no_eol = line.rstrip("\r\n")

            m_sec = _SECTION_RE.match(stripped)
            if m_sec:
                sec_type = m_sec.group(1)
                attrs_raw = m_sec.group(2) or ""
                attrs = {k: v for k, v in _ATTR_RE.findall(attrs_raw)}
                in_gdscript = (
                    sec_type == "sub_resource"
                    and attrs.get("type", "") in ("GDScript", "Shader", "VisualShader")
                )
                if sec_type == "node":
                    parent = attrs.get("parent", "")
                    name = attrs.get("name", "Node")
                    sec_label = f"{parent}/{name}".strip("/") if parent and parent != "." else name
                elif sec_type == "sub_resource":
                    sec_label = f"sub:{attrs.get('id', attrs.get('type', 'res'))}"
                else:
                    sec_label = sec_type
                pos += len(line)
                continue

            if sec_type in ("ext_resource", "connection", "editable") or in_gdscript:
                pos += len(line)
                continue

            # 1) سطر خاصية مباشر: prop = "value"
            m_prop = _PROP_STR_RE.match(line_no_eol)
            if m_prop:
                prop_name = m_prop.group(2)
                prop_leaf = prop_name.rsplit("/", 1)[-1].lower()
                raw_val = m_prop.group(3)
                if (
                    prop_name.lower() not in _EXCLUDED_PROPS
                    and prop_leaf not in _EXCLUDED_PROPS
                    and _TRANSLATABLE_PROP_RE.match(prop_name)
                ):
                    val = _unescape_gd_string(raw_val)
                    if _is_translatable_value(val):
                        v_start = pos + m_prop.start(3)
                        v_end = pos + m_prop.end(3)
                        key = f"{sec_label}.{prop_name}" if sec_label else prop_name
                        self.entries.append({
                            "key": key,
                            "value": val,
                            "translated": "",
                            "status": "",
                            "line_num": line_num,
                            "entry_span_idx": len(self._spans),
                        })
                        self._spans.append((v_start, v_end))
                pos += len(line)
                continue

            # 1b) مورد ترجمة Godot: messages = PackedStringArray("ID", "نص", "ID2", "نص2", …)
            #     (Godot 3: PoolStringArray). الأزواج: معرّف ثم نصّه — المعرّف لا يُمسّ.
            m_msgs = _MESSAGES_RE.match(line_no_eol)
            if m_msgs:
                items = list(_GD_STR_RE.finditer(line_no_eol, m_msgs.end()))
                for n in range(1, len(items), 2):
                    val = _unescape_gd_string(items[n].group(1))
                    if not val.strip():
                        continue
                    msgid = _unescape_gd_string(items[n - 1].group(1))
                    self.entries.append({
                        "key": msgid or f"messages[{n}]",
                        "value": val,
                        "translated": "",
                        "status": "",
                        "line_num": line_num,
                        "entry_span_idx": len(self._spans),
                    })
                    self._spans.append((pos + items[n].start(1), pos + items[n].end(1)))
                pos += len(line)
                continue

            # 2) قواميس حوارات مضمّنة في سطر (مثل Dialogue Manager في .tres)
            for m_dict in _DICT_STR_RE.finditer(line_no_eol):
                dk = m_dict.group("k")
                raw_val = m_dict.group("v")
                val = _unescape_gd_string(raw_val)
                if _is_translatable_value(val):
                    v_start = pos + m_dict.start("v")
                    v_end = pos + m_dict.end("v")
                    key = f"{sec_label}:L{line_num}.{dk}" if sec_label else f"L{line_num}.{dk}"
                    self.entries.append({
                        "key": key,
                        "value": val,
                        "translated": "",
                        "status": "",
                        "line_num": line_num,
                        "entry_span_idx": len(self._spans),
                    })
                    self._spans.append((v_start, v_end))

            pos += len(line)

        return self.entries

    def save(self, file_path: str, entries: List[Dict[str, Any]], encoding: str = "utf-8"):
        text = self.original_content
        replacements: List[Tuple[int, int, str]] = []

        for position, entry in enumerate(entries):
            idx = entry.get("entry_span_idx", position)
            if not isinstance(idx, int) or not (0 <= idx < len(self._spans)):
                continue
            if entry.get("status") in ("⏭️", "skip"):
                continue
            tr = str(entry.get("translated", "") or "").strip()
            if not tr:
                continue
            start, end = self._spans[idx]
            replacements.append((start, end, _escape_gd_string(tr)))

        replacements.sort(key=lambda r: r[0])
        parts: List[str] = []
        cur = 0
        for start, end, new_raw in replacements:
            if start < cur:
                continue
            parts.append(text[cur:start])
            parts.append(new_raw)
            cur = end
        parts.append(text[cur:])
        result = "".join(parts)

        if self.line_ending == "\r\n":
            result = result.replace("\r\n", "\n").replace("\n", "\r\n")

        save_enc = encoding or self.encoding or "utf-8"
        with open(file_path, "w", encoding=save_enc, errors="replace", newline="") as fh:
            fh.write(result)

    def get_file_info(self) -> Dict[str, Any]:
        ext = os.path.splitext(self.file_path or "")[1].lower()
        fmt = "Godot Scene (.tscn)" if ext == ".tscn" else "Godot Resource (.tres)"
        return {
            "format": fmt,
            "total_entries": len(self.entries),
            "encoding": self.encoding,
        }

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_handlers/sqlite_handler.py
===============================
معالج قواعد بيانات SQLite الخاصة بالألعاب (`.db`, `.sqlite`, `.sqlite3`).

يُستخدم في العديد من الألعاب الحديثة (مثل Hogwarts Legacy وألعاب Unity وUnreal وRPG المستقلة
وألعاب الهواتف) التي تخزّن جداول الترجمة والحوارات والمهمات داخل قاعدة بيانات SQLite.

المزايا:
  • يتحقق من ترويسة ملف SQLite القياسية (`SQLite format 3\\x00`).
  • يفحص جداول القاعدة تلقائياً، ويتعرف على أعمدة النصوص والحوارات والترجمة (`text`, `value`,
    `en`, `english`, `message`, `dialogue`, `title`, `name`, `description`, `subtitle`...)
    ويربط كل سطر بمفتاحه الدلالي (`key` / `string_id` / `id`) ورقم السطر (`rowid` أو المفتاح الأساسي).
  • يستبعد تلقائياً أعمدة المعرّفات البرمجية والمسارات والأصول (`*_id`, `*_key`, `*_path`, `*_hash`).
  • عند الحفظ، ينسخ القاعدة الأصلية ذرياً (إن كان الحفظ في ملف جديد) ثم ينفّذ تحديثاً
    مباشراً (`UPDATE`) داخل معاملة (`Transaction`) واحدة للحفاظ الكامل على الفهارس (`Indexes`)،
    والمشغلات (`Triggers`)، والجداول الأخرى والبيانات الثنائية (`BLOBs`).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
import re
import shutil
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from .base_handler import FileHandler
from .code_detect import should_skip

SQLITE_MAGIC = b"SQLite format 3\x00"

# أسماء الأعمدة التي تُمثّل معرّف السطر الدلالي (لا تُترجم بل تُعرض كمفتاح)
_KEY_COL_NAMES = {
    "key", "id", "string_id", "str_id", "text_id", "loc_id", "token",
    "tag", "code", "slug", "entry_id", "label_id", "msg_id", "line_id",
}

# أسماء الأعمدة المفضّلة للنصوص القابلة للترجمة
_PREFERRED_TEXT_COLS = {
    "text", "value", "source", "source_text", "translation", "translated",
    "en", "en_us", "en_gb", "english", "eng", "content", "message", "msg",
    "dialogue", "dialog", "line", "title", "name", "display_name", "label",
    "description", "desc", "subtitle", "sub", "caption", "prompt", "tooltip",
    "hint", "bio", "summary", "story", "note_text",
}

_PREFERRED_TEXT_SUFFIXES = (
    "_text", "_name", "_title", "_desc", "_description", "_dialogue",
    "_dialog", "_message", "_msg", "_label", "_caption", "_prompt", "_tooltip",
    "_en", "_eng",
)

# أسماء الأعمدة التقنية المستثناة دائماً من الترجمة
_EXCLUDED_COL_NAMES = {
    "id", "rowid", "key", "string_id", "str_id", "text_id", "loc_id",
    "token", "tag", "code", "slug", "entry_id", "label_id", "msg_id", "line_id",
    "guid", "uuid", "hash", "md5", "sha1", "sha256",
    "path", "file", "filename", "file_name", "asset", "asset_path", "resource",
    "icon", "image", "img", "sprite", "texture", "model", "mesh", "prefab",
    "audio", "sound", "sfx", "bgm", "voice", "vo", "clip", "animation", "anim",
    "script", "func", "function", "callback", "event", "command", "cmd",
    "type", "kind", "category", "group", "class", "state", "status", "flags",
    "version", "sort", "order", "index", "priority", "weight", "level",
    "created_at", "updated_at", "timestamp", "date", "author",
}

_EXCLUDED_COL_SUFFIXES = (
    "_id", "_ids", "_key", "_keys", "_code", "_guid", "_uuid", "_hash",
    "_path", "_file", "_icon", "_img", "_image", "_sprite", "_sound",
    "_audio", "_voice", "_sfx", "_anim", "_prefab", "_script", "_type",
    "_flag", "_flags", "_idx", "_index", "_count", "_num", "_at",
)

_HAS_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)


def _quote_ident(ident: str) -> str:
    return '"' + str(ident).replace('"', '""') + '"'


def _is_excluded_col(col_name: str) -> bool:
    low = (col_name or "").strip().lower()
    if not low or low in _EXCLUDED_COL_NAMES:
        return True
    return low.endswith(_EXCLUDED_COL_SUFFIXES)


def _is_preferred_text_col(col_name: str) -> bool:
    low = (col_name or "").strip().lower()
    if low in _PREFERRED_TEXT_COLS:
        return True
    return low.endswith(_PREFERRED_TEXT_SUFFIXES) and not _is_excluded_col(low)


class SqliteHandler(FileHandler):
    """معالج قواعد بيانات SQLite لتعريب الألعاب (`.db`, `.sqlite`, `.sqlite3`)."""

    SUPPORTED_EXTENSIONS = [".db", ".sqlite", ".sqlite3"]

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"
        self.tables_count: int = 0
        self._targets: List[Tuple[str, str, Any, str]] = []  # (table, pk_col, pk_val, text_col)

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if not file_path:
            return False
        try:
            with open(file_path, "rb") as fh:
                head = fh.read(16)
            return head == SQLITE_MAGIC
        except OSError:
            return False

    @staticmethod
    def _flatten(text: str) -> str:
        return text.replace("\r\n", "\\r\\n").replace("\r", "\\r").replace("\n", "\\n")

    @staticmethod
    def _unflatten(text: str) -> str:
        return text.replace("\\r\\n", "\r\n").replace("\\r", "\r").replace("\\n", "\n")

    def load(self, file_path: str) -> List[Dict[str, Any]]:
        self.file_path = file_path
        self.encoding = "utf-8"
        self.load_raw(file_path)
        if not self.original_bytes.startswith(SQLITE_MAGIC):
            raise ValueError("الملف ليس قاعدة بيانات SQLite 3 صالحة.")

        self.entries = []
        self._targets = []
        self.tables_count = 0

        conn = sqlite3.connect(file_path)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            tables = [r[0] for r in cur.fetchall() if r and r[0]]
            self.tables_count = len(tables)

            for tbl in tables:
                self._extract_table(cur, tbl)
        finally:
            conn.close()

        return self.entries

    def _extract_table(self, cur: sqlite3.Cursor, table_name: str):
        q_tbl = _quote_ident(table_name)
        try:
            cur.execute(f"PRAGMA table_info({q_tbl})")
            col_info = cur.fetchall()
        except sqlite3.Error:
            _swallowed()
            return

        if not col_info:
            return

        # col_info: (cid, name, type, notnull, dflt_value, pk)
        col_names = [str(c[1]) for c in col_info]
        pk_cols = [str(c[1]) for c in col_info if c[5]]

        # اختيار عمود المفتاح الدلالي (للعرض في عمود المفتاح بالجدول)
        display_key_col: Optional[str] = None
        for cname in col_names:
            if cname.lower() in _KEY_COL_NAMES:
                display_key_col = cname
                break
        if display_key_col is None and pk_cols:
            display_key_col = pk_cols[0]

        # تحديد الأعمدة النصية القابلة للترجمة
        preferred_cols = [c[1] for c in col_info if _is_preferred_text_col(str(c[1]))]
        if preferred_cols:
            text_cols = preferred_cols
        else:
            text_cols = []
            for _cid, cname, ctype, _nn, _dflt, is_pk in col_info:
                cname_s = str(cname)
                if is_pk or _is_excluded_col(cname_s):
                    continue
                ctype_u = str(ctype or "").upper()
                if not ctype_u or any(t in ctype_u for t in ("TEXT", "CHAR", "CLOB", "STRING")):
                    text_cols.append(cname_s)

        if not text_cols:
            return

        # جلب السطور باستخدام rowid إن وُجد، وإلا باستخدام المفتاح الأساسي
        use_rowid = True
        pk_col_for_update = "rowid"
        select_cols = list(dict.fromkeys(([display_key_col] if display_key_col else []) + text_cols))
        q_select_cols = ", ".join(_quote_ident(c) for c in select_cols)

        try:
            cur.execute(f"SELECT rowid, {q_select_cols} FROM {q_tbl}")
            rows = cur.fetchall()
        except sqlite3.Error:
            use_rowid = False
            if not pk_cols:
                return
            pk_col_for_update = pk_cols[0]
            select_cols = list(dict.fromkeys([pk_col_for_update] + select_cols))
            q_select_cols = ", ".join(_quote_ident(c) for c in select_cols)
            try:
                cur.execute(f"SELECT {q_select_cols} FROM {q_tbl}")
                rows = cur.fetchall()
            except sqlite3.Error:
                _swallowed()
                return

        col_idx_map = {
            cname: (i + 1 if use_rowid else i)
            for i, cname in enumerate(select_cols)
        }

        for row in rows:
            pk_val = row[0]
            disp_key = str(row[col_idx_map[display_key_col]]) if (display_key_col and display_key_col in col_idx_map and row[col_idx_map[display_key_col]] is not None) else str(pk_val)

            for tcol in text_cols:
                val = row[col_idx_map[tcol]]
                if not isinstance(val, str):
                    continue
                s_val = val.strip()
                if not s_val or not _HAS_LETTER_RE.search(s_val):
                    continue
                if should_skip(tcol, val):
                    continue

                entry_key = (
                    f"{table_name}.{disp_key}"
                    if len(text_cols) == 1
                    else f"{table_name}.{disp_key}.{tcol}"
                )
                self.entries.append({
                    "key": entry_key,
                    "value": self._flatten(val),
                    "translated": "",
                    "status": "",
                    "table": table_name,
                    "column": tcol,
                    "target_idx": len(self._targets),
                })
                self._targets.append((table_name, pk_col_for_update, pk_val, tcol))

    def save(self, file_path: str, entries: List[Dict[str, Any]], encoding: str = "utf-8"):
        src_abs = os.path.abspath(self.file_path) if self.file_path else ""
        dst_abs = os.path.abspath(file_path)

        # إذا كان الحفظ إلى مسار جديد أو كانت لدينا البايتات الأصلية، نضمن سلامة القاعدة كاملة
        if src_abs and os.path.isfile(src_abs) and src_abs != dst_abs:
            shutil.copy2(src_abs, dst_abs)
        elif not os.path.isfile(dst_abs) and self.original_bytes:
            with open(dst_abs, "wb") as fh:
                fh.write(self.original_bytes)

        updates_by_stmt: Dict[Tuple[str, str, str], List[Tuple[str, Any]]] = {}
        for position, entry in enumerate(entries):
            idx = entry.get("target_idx", position)
            if not isinstance(idx, int) or not (0 <= idx < len(self._targets)):
                continue
            if entry.get("status") in ("⏭️", "skip"):
                continue
            tr_raw = str(entry.get("translated", "") or "").strip()
            if not tr_raw:
                continue
            new_val = self._unflatten(tr_raw)
            tbl, pk_col, pk_val, tcol = self._targets[idx]
            updates_by_stmt.setdefault((tbl, pk_col, tcol), []).append((new_val, pk_val))

        if not updates_by_stmt:
            return

        conn = sqlite3.connect(dst_abs)
        try:
            with conn:
                cur = conn.cursor()
                for (tbl, pk_col, tcol), params in updates_by_stmt.items():
                    sql = f"UPDATE {_quote_ident(tbl)} SET {_quote_ident(tcol)} = ? WHERE {_quote_ident(pk_col)} = ?"
                    cur.executemany(sql, params)
        finally:
            conn.close()

    def get_file_info(self) -> Dict[str, Any]:
        return {
            "format": "SQLite Database",
            "total_entries": len(self.entries),
            "encoding": "UTF-8",
            "tables": self.tables_count,
        }

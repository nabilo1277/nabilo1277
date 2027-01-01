#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_handlers/rpgmaker_handler.py
=================================
معالج مخصّص لملفات محرك RPG Maker MV / MZ (`data/*.json` و `www/data/*.json`).

لماذا معالج مخصّص بدل JsonHandler العام؟
  • في ملفات الخرائط (`Map001.json`...) والأحداث المشتركة (`CommonEvents.json`) والمعارك (`Troops.json`)،
    تُخزَّن أوامر اللعبة داخل مصفوفات `list` بأكواد رقمية (`code`):
      - `401`: سطر حوار (Show Text)
      - `101`: رأس صندوق الحوار (في RPG Maker MZ يحمل `parameters[4]` اسم المتحدث Speaker Name)
      - `102`: قائمة الخيارات (Show Choices: `parameters[0]` قائمة نصوص)
      - `402`: فرع الخيار (`When [Choice]`: `parameters[1]` يُزامَن تلقائياً مع ترجمة الخيار المقابل في `102`!)
      - `405`: نص متدحرج (Show Scrolling Text)
      - `320` / `324` / `325`: تغيير اسم/لقب/وصف الشخصية
    بينما الأكواد `355`/`655` (أكواد JavaScript برمجية)، و`356`/`656` (أوامر الإضافات Plugins)،
    و`108`/`408` (التعليقات والملاحظات البرمجية) يجب حمايتها وعدم ترجمتها أبداً وإلا تعطّلت اللعبة.
  • في ملفات قواعد البيانات (`Actors.json`, `Items.json`, `Skills.json`, `Weapons.json`,
    `Armors.json`, `Enemies.json`, `States.json`, `Classes.json`)، يستخرج فقط الحقول النصية
    الظاهرة للاعب (`name`, `description`, `profile`, `nickname`, `message1..4`) ويحمي حقل
    `note` وملفات الصور والصوت ومعادلات الضرر.
  • في ملف النظام (`System.json`)، يستخرج فقط عنوان اللعبة، العملة، أنواع المعدات/المهارات/العناصر،
    ومصطلحات القوائم والرسائل (`terms`)، ويحمي أسماء المتغيرات (`variables`) والمفاتيح (`switches`).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from .base_handler import FileHandler


# الحقول القابلة للترجمة في ملفات قواعد بيانات RPG Maker MV/MZ
_DB_TRANSLATABLE_FIELDS = (
    "name",
    "nickname",
    "description",
    "profile",
    "message1",
    "message2",
    "message3",
    "message4",
)

# القوائم النصية القابلة للترجمة في System.json
_SYSTEM_ARRAY_FIELDS = (
    "armorTypes",
    "elements",
    "equipTypes",
    "skillTypes",
    "weaponTypes",
)


class RpgMakerHandler(FileHandler):
    """معالج ذكي لملفات RPG Maker MV / MZ JSON."""

    SUPPORTED_EXTENSIONS = [".json"]

    def __init__(self):
        super().__init__()
        self.json_data: Any = None
        self.kind: str = ""  # "map" | "system" | "common_events" | "troops" | "database"
        self.indent: Any = None
        self.line_ending: str = "\n"
        self.auto_skipped: int = 0
        self._targets: List[Dict[str, Any]] = []

    # ══════════════════════════════════════════════════════════════
    #  الكشف التلقائي عن ملفات RPG Maker MV / MZ
    # ══════════════════════════════════════════════════════════════
    @classmethod
    def detect_kind(cls, data: Any) -> Optional[str]:
        """يحدّد نوع ملف RPG Maker MV/MZ من بنيته، أو يرجع None إن لم يكن ملف RPG Maker."""
        if isinstance(data, dict):
            # 1) Map*.json
            if (
                isinstance(data.get("events"), list)
                and isinstance(data.get("data"), list)
                and "width" in data
                and "height" in data
            ):
                return "map"
            # 2) System.json
            if (
                "gameTitle" in data
                and isinstance(data.get("terms"), dict)
                and ("switches" in data or "variables" in data or "currencyUnit" in data)
            ):
                return "system"
            return None

        if isinstance(data, list) and len(data) >= 2 and data[0] is None:
            sample = [x for x in data[1:12] if isinstance(x, dict)]
            if not sample:
                return None
            first = sample[0]
            if "id" not in first:
                return None
            # CommonEvents.json: عناصرها تحوي "list" (قائمة أوامر الحدث) و "trigger"
            if isinstance(first.get("list"), list) and "pages" not in first:
                return "common_events"
            # Troops.json: عناصرها تحوي "pages" و "members"
            if isinstance(first.get("pages"), list) and "members" in first:
                return "troops"
            # ملفات قواعد البيانات (Actors, Items, Skills, Weapons, Armors, Enemies, States, Classes)
            if "name" in first and "note" in first:
                return "database"
        return None

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if not file_path or not str(file_path).lower().endswith(".json"):
            return False
        try:
            if os.path.getsize(file_path) > 100 * 1024 * 1024:
                return False
            with open(file_path, "rb") as fh:
                head = fh.read(512)
                if (
                    b"null" not in head
                    and b'"events"' not in head
                    and b'"gameTitle"' not in head
                    and b'"displayName"' not in head
                    and b'"autoplayBgm"' not in head
                ):
                    return False
                raw = head + fh.read()
            data = json.loads(raw.decode("utf-8-sig", errors="replace"))
            return cls.detect_kind(data) is not None
        except Exception:
            _swallowed()
            return False

    # ══════════════════════════════════════════════════════════════
    #  التحميل والاستخراج
    # ══════════════════════════════════════════════════════════════
    @staticmethod
    def _flatten(text: str) -> str:
        return text.replace("\r\n", "\\r\\n").replace("\r", "\\r").replace("\n", "\\n")

    @staticmethod
    def _unflatten(text: str) -> str:
        return text.replace("\\r\\n", "\r\n").replace("\\r", "\r").replace("\\n", "\n")

    @staticmethod
    def _detect_indent(content: str):
        for line in content.split("\n")[1:8]:
            s = line.lstrip()
            if s:
                leading = line[: len(line) - len(s)]
                if leading:
                    return len(leading) if leading == " " * len(leading) else leading
        return None

    def load(self, file_path: str) -> List[Dict[str, Any]]:
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.indent = self._detect_indent(self.original_content)

        self.json_data = json.loads(self.original_content)
        self.kind = self.detect_kind(self.json_data) or "database"
        self.entries = []
        self._targets = []
        self.auto_skipped = 0

        if self.kind == "map":
            self._extract_map(self.json_data)
        elif self.kind == "common_events":
            self._extract_common_events(self.json_data)
        elif self.kind == "troops":
            self._extract_troops(self.json_data)
        elif self.kind == "system":
            self._extract_system(self.json_data)
        else:
            self._extract_database(self.json_data)

        return self.entries

    def _add_entry(self, key: str, value: str, target_spec: Dict[str, Any], context: str = ""):
        if not isinstance(value, str) or not value.strip():
            return
        idx = len(self.entries)
        entry: Dict[str, Any] = {
            "key": key,
            "value": self._flatten(value),
            "translated": "",
            "status": "",
            "path": key,
        }
        if context:
            entry["context"] = context
        self.entries.append(entry)
        self._targets.append({"entry_idx": idx, **target_spec})

    def _extract_event_list(self, cmd_list: List[Any], prefix: str, event_label: str = ""):
        """يستخرج أوامر الحوار والخيارات القابلة للترجمة فقط من قائمة أوامر حدث RPG Maker."""
        if not isinstance(cmd_list, list):
            return

        # (أُزيل تتبّع active_choices: كان يُبنى ولا يُقرأ — تتبّع فروع الخيارات
        #  يتم في _collect_choices عبر السياق المباشر.)

        for cmd_idx, cmd in enumerate(cmd_list):
            if not isinstance(cmd, dict):
                continue
            code = cmd.get("code")
            indent = int(cmd.get("indent", 0) or 0)
            params = cmd.get("parameters")
            if not isinstance(params, list):
                continue

            # 101: Show Text Header (في MZ: params[4] هو اسم المتحدث Speaker Name)
            if code == 101:
                if len(params) >= 5 and isinstance(params[4], str) and params[4].strip():
                    self._add_entry(
                        f"{prefix}.cmd[{cmd_idx}].speaker",
                        params[4],
                        {"kind": "cmd_param", "list": cmd_list, "cmd_idx": cmd_idx, "param_idx": 4},
                        context=f"{event_label} (اسم المتحدث)" if event_label else "اسم المتحدث",
                    )

            # 401: Show Text Line · 405: Show Scrolling Text Line
            elif code in (401, 405):
                if len(params) >= 1 and isinstance(params[0], str) and params[0].strip():
                    kind_lbl = "حوار" if code == 401 else "نص متدحرج"
                    self._add_entry(
                        f"{prefix}.cmd[{cmd_idx}].text",
                        params[0],
                        {"kind": "cmd_param", "list": cmd_list, "cmd_idx": cmd_idx, "param_idx": 0},
                        context=f"{event_label} ({kind_lbl})" if event_label else kind_lbl,
                    )

            # 102: Show Choices (params[0] مصفوفة الخيارات)
            elif code == 102:
                choices = params[0] if len(params) >= 1 and isinstance(params[0], list) else []
                branch_Sync_list: List[List[Tuple[Dict[str, Any], int]]] = [[] for _ in choices]
                # ابحث للأمام عن أوامر 402 التابعة لنفس الـ indent لمزامنتها عند الحفظ
                for look_idx in range(cmd_idx + 1, len(cmd_list)):
                    nxt = cmd_list[look_idx]
                    if not isinstance(nxt, dict):
                        continue
                    nxt_indent = int(nxt.get("indent", 0) or 0)
                    nxt_code = nxt.get("code")
                    if nxt_indent < indent or (nxt_indent == indent and nxt_code == 404):
                        break
                    if nxt_indent == indent and nxt_code == 402:
                        np = nxt.get("parameters")
                        if isinstance(np, list) and len(np) >= 2 and isinstance(np[0], int):
                            ch_i = np[0]
                            if 0 <= ch_i < len(branch_Sync_list):
                                branch_Sync_list[ch_i].append((nxt, 1))

                for ch_i, ch_text in enumerate(choices):
                    if isinstance(ch_text, str) and ch_text.strip():
                        self._add_entry(
                            f"{prefix}.cmd[{cmd_idx}].choice[{ch_i}]",
                            ch_text,
                            {
                                "kind": "choice",
                                "choices_list": choices,
                                "choice_idx": ch_i,
                                "branches": branch_Sync_list[ch_i],
                            },
                            context=f"{event_label} (خيار {ch_i + 1})" if event_label else f"خيار {ch_i + 1}",
                        )

            # 320: Change Name · 324: Change Nickname · 325: Change Profile
            elif code in (320, 324, 325):
                if len(params) >= 2 and isinstance(params[1], str) and params[1].strip():
                    self._add_entry(
                        f"{prefix}.cmd[{cmd_idx}].actor_text",
                        params[1],
                        {"kind": "cmd_param", "list": cmd_list, "cmd_idx": cmd_idx, "param_idx": 1},
                        context=event_label,
                    )

            # الأكواد البرمجية والتعليقات تُحصى ضمن المتخطّى تلقائياً لحمايتها
            elif code in (108, 408, 355, 655, 356, 656):
                if params and any(isinstance(p, str) and p.strip() for p in params):
                    self.auto_skipped += 1

    def _extract_map(self, data: Dict[str, Any]):
        if isinstance(data.get("displayName"), str) and data["displayName"].strip():
            self._add_entry(
                "displayName",
                data["displayName"],
                {"kind": "dict_field", "obj": data, "field": "displayName"},
                context="اسم الخريطة المعروض",
            )
        events = data.get("events") or []
        for ev_idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            ev_id = ev.get("id", ev_idx)
            ev_name = str(ev.get("name", "") or "")
            pages = ev.get("pages") or []
            for pg_idx, page in enumerate(pages):
                if not isinstance(page, dict):
                    continue
                self._extract_event_list(
                    page.get("list") or [],
                    prefix=f"events[{ev_idx}].pages[{pg_idx}]",
                    event_label=f"حدث {ev_id} ({ev_name}) ص{pg_idx + 1}",
                )

    def _extract_common_events(self, data: List[Any]):
        for ev_idx, ev in enumerate(data):
            if not isinstance(ev, dict):
                continue
            ev_id = ev.get("id", ev_idx)
            ev_name = str(ev.get("name", "") or "")
            self._extract_event_list(
                ev.get("list") or [],
                prefix=f"commonEvents[{ev_idx}]",
                event_label=f"حدث مشترك {ev_id} ({ev_name})",
            )

    def _extract_troops(self, data: List[Any]):
        for tr_idx, tr in enumerate(data):
            if not isinstance(tr, dict):
                continue
            tr_id = tr.get("id", tr_idx)
            tr_name = str(tr.get("name", "") or "")
            if tr_name.strip():
                self._add_entry(
                    f"troops[{tr_idx}].name",
                    tr_name,
                    {"kind": "dict_field", "obj": tr, "field": "name"},
                    context=f"مجموعة أعداء {tr_id}",
                )
            for pg_idx, page in enumerate(tr.get("pages") or []):
                if not isinstance(page, dict):
                    continue
                self._extract_event_list(
                    page.get("list") or [],
                    prefix=f"troops[{tr_idx}].pages[{pg_idx}]",
                    event_label=f"معركة {tr_id} ({tr_name}) ص{pg_idx + 1}",
                )

    def _extract_database(self, data: List[Any]):
        for item_idx, item in enumerate(data):
            if not isinstance(item, dict):
                continue
            item_id = item.get("id", item_idx)
            if isinstance(item.get("note"), str) and item["note"].strip():
                self.auto_skipped += 1
            for field in _DB_TRANSLATABLE_FIELDS:
                val = item.get(field)
                if isinstance(val, str) and val.strip():
                    self._add_entry(
                        f"[{item_idx}].{field}",
                        val,
                        {"kind": "dict_field", "obj": item, "field": field},
                        context=f"عنصر #{item_id} ({field})",
                    )

    def _extract_system(self, data: Dict[str, Any]):
        for top_field in ("gameTitle", "currencyUnit"):
            val = data.get(top_field)
            if isinstance(val, str) and val.strip():
                self._add_entry(
                    top_field,
                    val,
                    {"kind": "dict_field", "obj": data, "field": top_field},
                    context="إعدادات النظام",
                )

        for arr_field in _SYSTEM_ARRAY_FIELDS:
            arr = data.get(arr_field)
            if isinstance(arr, list):
                for i, val in enumerate(arr):
                    if isinstance(val, str) and val.strip():
                        self._add_entry(
                            f"{arr_field}[{i}]",
                            val,
                            {"kind": "list_item", "list": arr, "index": i},
                            context=arr_field,
                        )

        terms = data.get("terms")
        if isinstance(terms, dict):
            for t_arr_name in ("basic", "commands", "params"):
                t_arr = terms.get(t_arr_name)
                if isinstance(t_arr, list):
                    for i, val in enumerate(t_arr):
                        if isinstance(val, str) and val.strip():
                            self._add_entry(
                                f"terms.{t_arr_name}[{i}]",
                                val,
                                {"kind": "list_item", "list": t_arr, "index": i},
                                context=f"مصطلحات ({t_arr_name})",
                            )
            msgs = terms.get("messages")
            if isinstance(msgs, dict):
                for mk, mv in msgs.items():
                    if isinstance(mv, str) and mv.strip():
                        self._add_entry(
                            f"terms.messages.{mk}",
                            mv,
                            {"kind": "dict_field", "obj": msgs, "field": mk},
                            context=f"رسالة نظام ({mk})",
                        )

    # ══════════════════════════════════════════════════════════════
    #  الحفظ الآمن مع مزامنة الفروع والحفاظ على البنية
    # ══════════════════════════════════════════════════════════════
    def save(self, file_path: str, entries: List[Dict[str, Any]], encoding: str = "utf-8"):
        # لا ترجمة جديدة ⇒ الملف كما هو بايتاً ببايت (كان يُعاد تنسيقه كله حتى بلا أي تغيير)
        raw = getattr(self, "original_bytes", b"")
        if raw and not any(
                str(e.get("translated", "") or "").strip()
                and str(e.get("translated", "")).strip() != str(e.get("value", ""))
                and e.get("status") not in ("⏭️", "skip") for e in entries):
            try:
                same = raw.decode(self.encoding or "utf-8") == raw.decode(encoding or "utf-8")
            except (UnicodeError, LookupError):
                same = False
            if same:
                with open(file_path, "wb") as fh:
                    fh.write(raw)
                return
        for tgt in self._targets:
            e_idx = tgt["entry_idx"]
            if e_idx >= len(entries):
                continue
            entry = entries[e_idx]
            if entry.get("status") in ("⏭️", "skip"):
                continue
            tr_raw = str(entry.get("translated", "") or "").strip()
            if not tr_raw:
                continue
            new_val = self._unflatten(tr_raw)
            kind = tgt["kind"]
            if kind == "dict_field":
                tgt["obj"][tgt["field"]] = new_val
            elif kind == "list_item":
                tgt["list"][tgt["index"]] = new_val
            elif kind == "cmd_param":
                cmd = tgt["list"][tgt["cmd_idx"]]
                cmd["parameters"][tgt["param_idx"]] = new_val
            elif kind == "choice":
                tgt["choices_list"][tgt["choice_idx"]] = new_val
                # مزامنة تلقائية مع فروع When [Choice] (402) المقابلة
                for br_cmd, br_param_idx in tgt.get("branches", ()):
                    if isinstance(br_cmd.get("parameters"), list) and len(br_cmd["parameters"]) > br_param_idx:
                        br_cmd["parameters"][br_param_idx] = new_val

        out_text = json.dumps(
            self.json_data,
            ensure_ascii=False,
            indent=self.indent,
            separators=(",", ": ") if self.indent is not None else (",", ":"),
        )
        if self.line_ending == "\r\n":
            out_text = out_text.replace("\r\n", "\n").replace("\n", "\r\n")

        save_enc = encoding or self.encoding or "utf-8"
        with open(file_path, "w", encoding=save_enc, errors="replace", newline="") as fh:
            fh.write(out_text)

    def get_file_info(self) -> Dict[str, Any]:
        kind_labels = {
            "map": "RPG Maker Map JSON",
            "common_events": "RPG Maker CommonEvents",
            "troops": "RPG Maker Troops",
            "system": "RPG Maker System",
            "database": "RPG Maker Database",
        }
        return {
            "format": kind_labels.get(self.kind, "RPG Maker JSON"),
            "total_entries": len(self.entries),
            "encoding": self.encoding,
        }

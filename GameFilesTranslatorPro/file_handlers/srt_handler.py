#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات الترجمة السينمائية للألعاب والفيديو:
  • SubRip (`.srt`)
  • WebVTT (`.vtt`)
  • Advanced SubStation Alpha (`.ass`, `.ssa`)

يحافظ الحفظ على كافة التوقيتات، الترويسات (`WEBVTT`, `[Script Info]`, `[V4+ Styles]`)،
ووسوم التنسيق والموضع (`{\\pos(...)}`, `\\N`) دون أي تغيير.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
import re
from typing import List, Tuple

from .base_handler import FileHandler, encoding_family


class SrtHandler(FileHandler):
    """معالج ملفات الترجمة السينمائية (.srt, .vtt, .ass, .ssa)."""

    NORMALIZE_CR_ONLY = True      # ملفات بنهايات CR وحدها تُحلَّل كـ LF ثم تُعاد

    SUPPORTED_EXTENSIONS = [".srt", ".vtt", ".ass", ".ssa"]

    TIMING_RE = re.compile(
        r"^(?:\d{2}:)?\d{2}:\d{2}[,.]\d{3}\s*-->\s*(?:\d{2}:)?\d{2}:\d{2}[,.]\d{3}(?:\s+.*)?$"
    )

    def __init__(self):
        super().__init__()
        self.sub_kind: str = "srt"  # "srt" | "vtt" | "ass"
        self._blocks: List[Tuple[str, str]] = []
        self._spans: List[Tuple[int, int]] = []

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        try:
            ext = os.path.splitext(file_path)[1].lower()
            if ext in (".srt", ".vtt", ".ass", ".ssa"):
                return True
            with open(file_path, "rb") as f:
                sample = f.read(2000).decode("utf-8-sig", errors="replace")
            if sample.lstrip().startswith("WEBVTT"):
                return True
            if "[Script Info]" in sample or "\nDialogue:" in sample:
                return True
            return bool(
                re.search(r"\d+\s*\r?\n\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->", sample)
            )
        except Exception:
            _swallowed()
            return False

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes[:4096] else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.entries = []
        self._blocks = []
        self._spans = []

        ext = os.path.splitext(file_path)[1].lower()
        stripped_head = self.original_content.lstrip("\ufeff").lstrip()
        if ext in (".ass", ".ssa") or stripped_head.startswith("[Script Info]"):
            self.sub_kind = "ass"
            return self._load_ass()
        if ext == ".vtt" or stripped_head.startswith("WEBVTT"):
            self.sub_kind = "vtt"
            return self._load_vtt()

        self.sub_kind = "srt"
        return self._load_srt()

    _SRT_CUE_RE = re.compile(
        r"(?m)^[ \t]*(?P<num>\d+)[ \t]*\r?\n"
        r"[ \t]*(?P<timing>(?:\d{1,2}:)?\d{1,2}:\d{2}[,.]\d{1,3}[ \t]*-->[ \t]*(?:\d{1,2}:)?\d{1,2}:\d{2}[,.]\d{1,3}[^\r\n]*)\r?\n"
        r"(?P<text>(?:[^\r\n]*[^\s][^\r\n]*(?:\r?\n|\Z))+)")

    def _load_srt(self) -> list:
        """كل ترجمة بموضع نصها في الملف: الحفظ يستبدل النص وحده.

        كان الحفظ يعيد بناء الملف من القائمة، فيُحذف كل مقطع لم يُقرأ (بلا نص، أو
        مشوَّه) وتتغير الأسطر الفارغة حتى دون أي ترجمة."""
        text = self.original_content
        for m in self._SRT_CUE_RE.finditer(text):
            start, end = m.span("text")
            while end > start and text[end - 1] in "\r\n":
                end -= 1                              # نهاية السطر الأخير ليست من النص
            cue_text = text[start:end].replace("\r\n", "\n")
            if not cue_text.strip():
                continue
            self._spans.append((start, end))
            self._blocks.append((m.group("num"), m.group("timing").strip()))
            self.entries.append({
                "key": m.group("num"),
                "value": cue_text,
                "translated": "",
                "timing": m.group("timing").strip(),
                "type": "srt_subtitle",
                "block_idx": len(self._blocks) - 1,
                "entry_span_idx": len(self._spans) - 1,
            })
        return self.entries

    def _load_vtt(self) -> list:
        text = self.original_content
        # نقسم حسب الفقرات مع تتبع الإزاحات الدقيقة داخل النص الأصلي
        cue_num = 0
        for m in re.finditer(r"(?:^|\r?\n\r?\n)([^\r\n]+(?:\r?\n[^\r\n]+)*)", text):
            block = m.group(1)
            b_start = m.start(1)
            lines = block.splitlines(keepends=True)
            if not lines:
                continue
            first_clean = lines[0].strip().lstrip("\ufeff")
            if first_clean.startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
                continue

            timing_line_idx = -1
            for li, ltext in enumerate(lines[:2]):
                if self.TIMING_RE.match(ltext.strip()):
                    timing_line_idx = li
                    break
            if timing_line_idx < 0 or timing_line_idx + 1 >= len(lines):
                continue

            cue_num += 1
            cue_id = lines[0].strip() if timing_line_idx == 1 else str(cue_num)
            timing_str = lines[timing_line_idx].strip()
            prefix_len = sum(len(l) for l in lines[: timing_line_idx + 1])
            val_start = b_start + prefix_len
            val_end = b_start + len(block)
            cue_text = text[val_start:val_end].replace("\r\n", "\n")
            if not cue_text.strip():
                continue

            self._spans.append((val_start, val_end))
            self.entries.append({
                "key": cue_id,
                "value": cue_text,
                "translated": "",
                "timing": timing_str,
                "type": "vtt_subtitle",
                "entry_span_idx": len(self._spans) - 1,
            })
        return self.entries

    def _load_ass(self) -> list:
        text = self.original_content
        pos = 0
        dlg_idx = 0
        for line in text.splitlines(keepends=True):
            line_no_eol = line.rstrip("\r\n")
            if line_no_eol.startswith("Dialogue:"):
                # Dialogue: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
                parts = line_no_eol.split(",", 9)
                if len(parts) == 10:
                    dlg_text = parts[9]
                    if dlg_text.strip():
                        dlg_idx += 1
                        prefix_len = len(line_no_eol) - len(dlg_text)
                        v_start = pos + prefix_len
                        v_end = pos + len(line_no_eol)
                        speaker = parts[4].strip()
                        timing = f"{parts[1].strip()} --> {parts[2].strip()}"
                        key = f"{dlg_idx}:{speaker}" if speaker else str(dlg_idx)
                        self._spans.append((v_start, v_end))
                        self.entries.append({
                            "key": key,
                            "value": dlg_text,
                            "translated": "",
                            "timing": timing,
                            "type": "ass_subtitle",
                            "entry_span_idx": len(self._spans) - 1,
                        })
            pos += len(line)
        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        enc = encoding or self.encoding or "utf-8"
        if not entries or (self.sub_kind in ("vtt", "ass", "srt") and not self._spans):
            # لا نصوص: يُكتب الأصل كما هو (كان الحفظ لا يُنتج ملفاً إطلاقاً)
            with open(file_path, "wb") as f:
                f.write(self.original_bytes if encoding_family(enc) == encoding_family(self.encoding)
                        else self.original_content.encode(enc, errors="replace"))
            return
        le = self.line_ending if self.line_ending in ("\n", "\r\n") else "\n"

        if self.sub_kind in ("vtt", "ass", "srt") and self._spans:
            text = self.original_content
            replacements: List[Tuple[int, int, str]] = []
            for position, e in enumerate(entries):
                idx = e.get("entry_span_idx", e.get("block_idx", position))
                if not isinstance(idx, int) or not (0 <= idx < len(self._spans)):
                    continue
                if e.get("status") in ("⏭️", "skip"):
                    continue
                tr = str(e.get("translated", "") or "").strip()
                if not tr or tr == e.get("value", ""):
                    continue
                if self.sub_kind != "ass":
                    # سطر فارغ داخل النص ينهي المقطع في SRT/VTT ويُسقط ما بعده
                    tr = re.sub(r"(?:\r?\n[ \t]*)+\r?\n", "\n", tr.replace("\r\n", "\n"))
                if self.sub_kind == "ass":
                    # في ASS فواصل الأسطر هي \N
                    new_val = tr.replace("\r\n", "\\N").replace("\n", "\\N")
                else:
                    new_val = tr.replace("\r\n", "\n").replace("\r", "\n")
                    if le != "\n":
                        new_val = new_val.replace("\n", le)
                start, end = self._spans[idx]
                replacements.append((start, end, new_val))

            replacements.sort(key=lambda r: r[0])
            parts: List[str] = []
            cur = 0
            for start, end, new_val in replacements:
                if start < cur:
                    continue
                parts.append(text[cur:start])
                parts.append(new_val)
                cur = end
            parts.append(text[cur:])
            content = "".join(parts)
            with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
                f.write(content)
            return

        out = []
        ordered_entries = sorted(
            enumerate(entries),
            key=lambda item: item[1].get("block_idx", item[0])
            if isinstance(item[1].get("block_idx", item[0]), int) else item[0],
        )
        for i, (_original_position, e) in enumerate(ordered_entries):
            block_idx = e.get("block_idx", i)
            idx, timing = (
                self._blocks[block_idx]
                if isinstance(block_idx, int) and 0 <= block_idx < len(self._blocks)
                else (e.get("key", ""), e.get("timing", ""))
            )
            tr = e.get("translated", "")
            text = tr if tr.strip() else e.get("value", "")
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            if le != "\n":
                text = text.replace("\n", le)
            out.append(idx + le + timing + le + text)
        content = (le * 2).join(out) + le
        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(content)

    def get_file_info(self) -> dict:
        translated = sum(1 for e in self.entries if e.get("translated", "").strip())
        fmt_map = {
            "srt": "SubRip Subtitle (.srt)",
            "vtt": "WebVTT Subtitle (.vtt)",
            "ass": "SubStation Alpha (.ass/.ssa)",
        }
        return {
            "format": fmt_map.get(self.sub_kind, "SubRip Subtitle (.srt)"),
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "translated": translated,
            "untranslated": len(self.entries) - translated,
            "file_size": os.path.getsize(self.file_path) if self.file_path and os.path.exists(self.file_path) else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return SrtHandler.SUPPORTED_EXTENSIONS

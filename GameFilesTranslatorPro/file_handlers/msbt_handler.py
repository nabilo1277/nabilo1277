#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_handlers/msbt_handler.py
=============================
معالج صيغة Nintendo `MsgStdBn` الثنائية (`.msbt`) المستخدمة في ألعاب Nintendo Switch / 3DS / Wii U
(مثل Zelda: Breath of the Wild / Tears of the Kingdom، Super Mario، Animal Crossing، Fire Emblem،
Xenoblade، Kirby، Splatoon، Pokémon).

المزايا:
  • يدعم الترتيبين Little-Endian (`0xFFFE`) و Big-Endian (`0xFEFF`).
  • يدعم الترميزات UTF-8 (`0x00`) و UTF-16 (`0x01`) و UTF-32 (`0x02`).
  • يقرأ جدول التسميات `LBL1` ويربط كل نص باسمه الدلالي (مثل `Npc_Zelda_001`) مع الحفاظ على
    ترتيب الفهارس الأصلي في `TXT2`.
  • يحوّل وسوم التحكم الثنائية الخاصة بـ Nintendo (`0x0E` مع `group/type/payload` و `0x0F`)
    إلى وسوم نصية محمية `<msbt:G:T:HEX>` و `</msbt:G:T>` تُقفل تلقائياً أثناء الترجمة وتُعاد
    إلى بايتاتها الأصلية بدقة عند الحفظ.
  • يحافظ على جميع الأقسام الإضافية (`LBL1`, `ATR1`, `ATO1`, `TSY1`, `NLI1`) بايتاً ببايت،
    ويُعيد بناء `TXT2` ومحاذاة الحشو (`0xAB` على حدود 16 بايت) وحجم الملف الكلي في الرأس.
"""

from __future__ import annotations

import re
import struct
from typing import Any, Dict, List, Tuple

from .base_handler import FileHandler

MSBT_MAGIC = b"MsgStdBn"
_MSBT_TAG_RE = re.compile(
    r"<msbt:(\d+):(\d+):([0-9a-fA-F]*)>|</msbt:(\d+):(\d+)>"
)


def _align16(n: int) -> int:
    rem = n % 16
    return n if rem == 0 else n + (16 - rem)


class MsbtHandler(FileHandler):
    """معالج ملفات Nintendo MSBT (`.msbt`)."""

    SUPPORTED_EXTENSIONS = [".msbt"]

    def __init__(self):
        super().__init__()
        self.endian: str = "<"          # "<" (LE) أو ">" (BE)
        self.enc_byte: int = 1          # 0=UTF-8, 1=UTF-16, 2=UTF-32
        self.version: int = 3
        self._header_raw: bytes = b""
        self._sections: List[Tuple[bytes, bytes]] = []  # [(tag_4b, raw_body_bytes), ...]
        self._labels_by_idx: Dict[int, str] = {}

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if not file_path:
            return False
        try:
            with open(file_path, "rb") as fh:
                head = fh.read(16)
            return len(head) >= 16 and head[:8] == MSBT_MAGIC and head[8:10] in (b"\xff\xfe", b"\xfe\xff")
        except OSError:
            return False

    def _str_codec(self) -> str:
        if self.enc_byte == 0:
            return "utf-8"
        if self.enc_byte == 2:
            return "utf-32-le" if self.endian == "<" else "utf-32-be"
        return "utf-16-le" if self.endian == "<" else "utf-16-be"

    def _unit_size(self) -> int:
        if self.enc_byte == 0:
            return 1
        if self.enc_byte == 2:
            return 4
        return 2

    # ══════════════════════════════════════════════════════════════
    #  قراءة جدول التسميات LBL1 وفك نصوص TXT2 مع وسوم التحكم
    # ══════════════════════════════════════════════════════════════
    def _parse_lbl1(self, data: bytes) -> Dict[int, str]:
        labels: Dict[int, str] = {}
        if len(data) < 4:
            return labels
        e = self.endian
        (bucket_count,) = struct.unpack_from(f"{e}I", data, 0)
        pos = 4
        buckets: List[Tuple[int, int]] = []
        for _ in range(bucket_count):
            if pos + 8 > len(data):
                break
            cnt, off = struct.unpack_from(f"{e}II", data, pos)
            buckets.append((cnt, off))
            pos += 8

        for cnt, off in buckets:
            cur = off
            for _ in range(cnt):
                if cur >= len(data):
                    break
                name_len = data[cur]
                cur += 1
                if cur + name_len + 4 > len(data):
                    break
                name = data[cur : cur + name_len].decode("utf-8", errors="replace")
                cur += name_len
                (msg_idx,) = struct.unpack_from(f"{e}I", data, cur)
                cur += 4
                labels[msg_idx] = name
        return labels

    def _decode_message_bytes(self, raw: bytes) -> str:
        """يفك بايتات رسالة واحدة من TXT2 ويحوّل أكواد التحكم 0x0E / 0x0F إلى وسوم <msbt:...>."""
        e = self.endian
        unit = self._unit_size()
        codec = self._str_codec()

        if unit == 2:
            out: List[str] = []
            text_buf = bytearray()
            i = 0
            n = len(raw) - (len(raw) % 2)
            while i < n:
                (cu,) = struct.unpack_from(f"{e}H", raw, i)
                if cu == 0x0000:
                    # نهاية النص
                    break
                if cu == 0x000E and i + 8 <= n:
                    if text_buf:
                        out.append(text_buf.decode(codec, errors="replace"))
                        text_buf.clear()
                    grp, typ, plen = struct.unpack_from(f"{e}HHH", raw, i + 2)
                    p_start = i + 8
                    p_end = min(n, p_start + plen)
                    payload_hex = raw[p_start:p_end].hex()
                    out.append(f"<msbt:{grp}:{typ}:{payload_hex}>")
                    i = p_end
                    continue
                if cu == 0x000F and i + 6 <= n:
                    if text_buf:
                        out.append(text_buf.decode(codec, errors="replace"))
                        text_buf.clear()
                    grp, typ = struct.unpack_from(f"{e}HH", raw, i + 2)
                    out.append(f"</msbt:{grp}:{typ}>")
                    i += 6
                    continue
                text_buf.extend(raw[i : i + 2])
                i += 2
            if text_buf:
                out.append(text_buf.decode(codec, errors="replace"))
            return "".join(out).replace("\r\n", "\\r\\n").replace("\n", "\\n")

        # UTF-8 أو UTF-32
        out_u8: List[str] = []
        text_buf_u8 = bytearray()
        i = 0
        n = len(raw)
        while i < n:
            b = raw[i]
            if b == 0x00 and unit == 1:
                break
            if b == 0x0E and unit == 1 and i + 7 <= n:
                if text_buf_u8:
                    out_u8.append(text_buf_u8.decode(codec, errors="replace"))
                    text_buf_u8.clear()
                grp, typ, plen = struct.unpack_from(f"{e}HHH", raw, i + 1)
                p_start = i + 7
                p_end = min(n, p_start + plen)
                out_u8.append(f"<msbt:{grp}:{typ}:{raw[p_start:p_end].hex()}>")
                i = p_end
                continue
            if b == 0x0F and unit == 1 and i + 5 <= n:
                if text_buf_u8:
                    out_u8.append(text_buf_u8.decode(codec, errors="replace"))
                    text_buf_u8.clear()
                grp, typ = struct.unpack_from(f"{e}HH", raw, i + 1)
                out_u8.append(f"</msbt:{grp}:{typ}>")
                i += 5
                continue
            text_buf_u8.append(b)
            i += 1
        if text_buf_u8:
            dec = text_buf_u8.decode(codec, errors="replace").rstrip("\x00")
            out_u8.append(dec)
        return "".join(out_u8).replace("\r\n", "\\r\\n").replace("\n", "\\n")

    def _encode_message_bytes(self, text: str) -> bytes:
        """يعيد تحويل النص (مع وسوم <msbt:...>) إلى بايتات رسالة TXT2 مختومة بـ NUL."""
        unflat = text.replace("\\r\\n", "\r\n").replace("\\n", "\n")
        e = self.endian
        unit = self._unit_size()
        codec = self._str_codec()
        buf = bytearray()

        last = 0
        for m in _MSBT_TAG_RE.finditer(unflat):
            if m.start() > last:
                chunk = unflat[last : m.start()]
                buf.extend(chunk.encode(codec))
            if m.group(1) is not None:
                grp = int(m.group(1))
                typ = int(m.group(2))
                payload = bytes.fromhex(m.group(3) or "")
                if unit == 2:
                    buf.extend(struct.pack(f"{e}HHHH", 0x000E, grp, typ, len(payload)))
                else:
                    buf.append(0x0E)
                    buf.extend(struct.pack(f"{e}HHH", grp, typ, len(payload)))
                buf.extend(payload)
            else:
                grp = int(m.group(4))
                typ = int(m.group(5))
                if unit == 2:
                    buf.extend(struct.pack(f"{e}HHH", 0x000F, grp, typ))
                else:
                    buf.append(0x0F)
                    buf.extend(struct.pack(f"{e}HH", grp, typ))
            last = m.end()

        if last < len(unflat):
            buf.extend(unflat[last:].encode(codec))

        buf.extend(b"\x00" * unit)
        return bytes(buf)

    def _parse_txt2(self, data: bytes) -> List[str]:
        if len(data) < 4:
            return []
        e = self.endian
        (count,) = struct.unpack_from(f"{e}I", data, 0)
        offsets: List[int] = []
        pos = 4
        for _ in range(count):
            if pos + 4 > len(data):
                break
            (off,) = struct.unpack_from(f"{e}I", data, pos)
            offsets.append(off)
            pos += 4

        messages: List[str] = []
        for idx, off in enumerate(offsets):
            end = offsets[idx + 1] if idx + 1 < len(offsets) else len(data)
            raw_msg = data[off:end] if 0 <= off <= end <= len(data) else b""
            messages.append(self._decode_message_bytes(raw_msg))
        return messages

    def _build_txt2(self, messages: List[str]) -> bytes:
        e = self.endian
        count = len(messages)
        encoded_blobs = [self._encode_message_bytes(m) for m in messages]
        header_size = 4 + 4 * count
        offsets: List[int] = []
        cur_off = header_size
        for blob in encoded_blobs:
            offsets.append(cur_off)
            cur_off += len(blob)

        out = bytearray()
        out.extend(struct.pack(f"{e}I", count))
        for off in offsets:
            out.extend(struct.pack(f"{e}I", off))
        for blob in encoded_blobs:
            out.extend(blob)
        return bytes(out)

    # ══════════════════════════════════════════════════════════════
    #  التحميل والحفظ الكامل
    # ══════════════════════════════════════════════════════════════
    def load(self, file_path: str) -> List[Dict[str, Any]]:
        self.file_path = file_path
        raw = self.load_raw(file_path)
        if len(raw) < 32 or raw[:8] != MSBT_MAGIC:
            raise ValueError("الملف ليس ملف Nintendo MSBT صالحاً (MsgStdBn).")

        bom = raw[8:10]
        self.endian = "<" if bom == b"\xff\xfe" else ">"
        self.enc_byte = raw[12]
        self.version = raw[13]
        self.encoding = self._str_codec()
        self._header_raw = raw[:32]

        self._sections = []
        self._labels_by_idx = {}
        txt2_messages: List[str] = []

        pos = 32
        n = len(raw)
        while pos + 16 <= n:
            tag = raw[pos : pos + 4]
            (sec_size,) = struct.unpack_from(f"{self.endian}I", raw, pos + 4)
            body_start = pos + 16
            body_end = min(n, body_start + sec_size)
            body = raw[body_start:body_end]
            self._sections.append((tag, body))

            if tag == b"LBL1":
                self._labels_by_idx = self._parse_lbl1(body)
            elif tag == b"TXT2":
                txt2_messages = self._parse_txt2(body)

            pos = _align16(body_end)

        self.entries = []
        for idx, msg in enumerate(txt2_messages):
            key = self._labels_by_idx.get(idx, f"MSG_{idx:04d}")
            self.entries.append({
                "key": key,
                "value": msg,
                "translated": "",
                "status": "",
                "msbt_index": idx,
            })

        return self.entries

    def save(self, file_path: str, entries: List[Dict[str, Any]], encoding: str = None):
        final_messages: List[str] = []
        for entry in entries:
            orig = str(entry.get("value", "") or "")
            if entry.get("status") in ("⏭️", "skip"):
                final_messages.append(orig)
                continue
            tr = str(entry.get("translated", "") or "").strip()
            final_messages.append(tr if tr else orig)

        new_txt2 = self._build_txt2(final_messages)

        body_out = bytearray()
        e = self.endian
        for tag, sec_body in self._sections:
            payload = new_txt2 if tag == b"TXT2" else sec_body
            sec_hdr = struct.pack(f"{e}4sI8s", tag, len(payload), b"\x00" * 8)
            body_out.extend(sec_hdr)
            body_out.extend(payload)
            pad_len = _align16(len(payload)) - len(payload)
            if pad_len > 0:
                body_out.extend(b"\xab" * pad_len)

        total_size = 32 + len(body_out)
        hdr = bytearray(self._header_raw if len(self._header_raw) == 32 else b"\x00" * 32)
        hdr[:8] = MSBT_MAGIC
        hdr[8:10] = b"\xff\xfe" if self.endian == "<" else b"\xfe\xff"
        hdr[12] = self.enc_byte
        hdr[13] = self.version
        struct.pack_into(f"{e}H", hdr, 14, len(self._sections))
        struct.pack_into(f"{e}I", hdr, 18, total_size)

        with open(file_path, "wb") as fh:
            fh.write(hdr)
            fh.write(body_out)

    def get_file_info(self) -> Dict[str, Any]:
        endian_lbl = "LE" if self.endian == "<" else "BE"
        return {
            "format": f"Nintendo MSBT ({endian_lbl})",
            "total_entries": len(self.entries),
            "encoding": self.encoding,
        }

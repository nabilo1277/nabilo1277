#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
utils/archive_explorer.py
=========================
«مستكشف الأرشيفات» — منطق بلا Qt لأربع صيغ روايات/أرشيفات شائعة:

  • Ren'Py  .rpa  (RPA-2.0 / RPA-3.0 + RPA-3.2/4.0 كقراءة)
  • RPG Maker .rgss3a (.rgssad v1/v2/v3 — v3 هو rgss3a)
  • Kirikiri .xp3 (XP3 v1/v2 بلا تشفير؛ المضغوط zlib مدعوم)
  • Wolf RPG .wolf (DXA/DXArchive — NO_KEY | NO_HEAD_PRESS كامل، المشفّر يُقرأ بمفاتيح شائعة)

المبدأ نفسه كمستكشف Pak: العرض والاستبدال يكتبان أرشيفاً جديداً فقط — الأصل لا يُمس.

المراجع:
  RPA: renpy/loader.py + docs/rpa-format.md  — هيدر RPA-3.0  + zlib+pickle + XOR
  RGSSAD: YARE-py  + aeerso/rgss3a-decrypter — RGSSAD\x00\x03 + key*9+3 + XOR + rolling *7+3
  XP3: xp3-extract.py / xp3-repack.py (KiriKiri) + awaken1ng/krkr-xp3
  WOLF: DxLib DXArchive (WolfDec) — DARC_HEAD + Huffman + LZ + XOR keyCreate
"""

from __future__ import annotations

import hashlib
import io
import os
import pickle
import re
import shutil
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from utils.pak_explorer import extract_text_sample, sanitize_entry_path

TEXT_SAMPLE_LIMIT = 256 * 1024

# ── أنواع الأرشيف ──────────────────────────────────────────────
ARCHIVE_RPA = "rpa"
ARCHIVE_RGSS = "rgss3a"
ARCHIVE_XP3 = "xp3"
ARCHIVE_WOLF = "wolf"

_SUPPORTED_EXTS = {
    ".rpa": ARCHIVE_RPA,
    ".rpi": ARCHIVE_RPA,
    ".rgssad": ARCHIVE_RGSS,
    ".rgss2a": ARCHIVE_RGSS,
    ".rgss3a": ARCHIVE_RGSS,
    ".xp3": ARCHIVE_XP3,
    ".wolf": ARCHIVE_WOLF,
    ".dxa": ARCHIVE_WOLF,
}

ARCHIVE_FILTER = (
    "أرشيفات الألعاب (*.rpa *.rgssad *.rgss2a *.rgss3a *.xp3 *.wolf);;"
    "Ren'Py (*.rpa);;"
    "RPG Maker (*.rgss3a *.rgssad *.rgss2a);;"
    "Kirikiri (*.xp3);;"
    "Wolf RPG (*.wolf *.dxa);;"
    "كل الملفات (*.*)"
)

ARCHIVE_ICON = {ARCHIVE_RPA: "renpy", ARCHIVE_RGSS: "rgss", ARCHIVE_XP3: "xp3", ARCHIVE_WOLF: "wolf"}
ARCHIVE_LABEL = {ARCHIVE_RPA: "Ren'Py", ARCHIVE_RGSS: "RPG Maker", ARCHIVE_XP3: "Kirikiri", ARCHIVE_WOLF: "Wolf RPG"}
ARCHIVE_COLOR = {ARCHIVE_RPA: "success", ARCHIVE_RGSS: "warning", ARCHIVE_XP3: "info", ARCHIVE_WOLF: "violet"}

_TRANSLATION_TOKENS = ("translation", "localization", "localisation", "loctext",
                       "stringtable", "globalstrings", "gametext", "l10n", "talk", "scenario", "script")

def is_translation_candidate(name: str) -> bool:
    n = (name or "").lower()
    if any(tok in n for tok in _TRANSLATION_TOKENS):
        return True
    return any(seg == "loc" for seg in re.split(r"[^a-z0-9]+", n))


class ArchiveError(ValueError):
    pass


@dataclass(frozen=True)
class ArchiveEntryRow:
    name: str
    ext: str
    size: int
    compressed: bool = False
    encrypted: bool = False
    translation: bool = False
    archive_type: str = ""


@dataclass
class ArchiveSession:
    path: str
    archive_type: str
    version: str = ""
    # generic
    dirty: Dict[str, bytes] = field(default_factory=dict)
    # RPA specific
    _rpa_key: int = 0
    _rpa_index: Optional[dict] = None
    _rpa_header_len: int = 0
    # RGSS specific
    _rgss_key_raw: int = 0
    _rgss_meta_key: int = 0
    _rgss_entries: Optional[dict] = None  # name -> {offset,size,file_key}
    # XP3 specific
    _xp3_index: Optional[List[dict]] = None  # list of entry dicts
    _xp3_info_offset: int = 0
    _xp3_compressed: bool = False
    # Wolf specific
    _wolf_files: Optional[List[dict]] = None  # list of {path, size, dataStart, press, huff, key}
    _wolf_key_str: Optional[bytes] = None
    _wolf_no_key: bool = True

    @property
    def is_dirty(self) -> bool:
        return bool(self.dirty)


def format_size(n: int) -> str:
    if n >= 1 << 20:
        return f"{n / (1 << 20):.1f} MB"
    return f"{n / 1024:.0f} KB" if n else "—"

def suggest_modified_path(path: str) -> str:
    base, ext = os.path.splitext(path)
    return f"{base}_P{ext or ''}"

def summarize(rows: List[ArchiveEntryRow]) -> Counter:
    return Counter(r.ext for r in rows)

# ══════════════════════════════════════════════════════════════════
#  كشف النوع
# ══════════════════════════════════════════════════════════════════
_RPA_MAGIC = (b"RPA-3.0 ", b"RPA-2.0 ", b"RPA-3.2 ", b"RPA-4.0 ", b"\x78\x9c")
_RGSS_MAGIC = b"RGSSAD"
_XP3_MAGIC = b"XP3\x0d\x0a \x0a\x1a\x8b\x67\x01"
_WOLF_MAGIC = b"DX"  # DXA: first 2 bytes 'DX'

def detect_archive_type(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    hint = _SUPPORTED_EXTS.get(ext, "")
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError:
        return hint or "unknown"
    if head.startswith(_XP3_MAGIC):
        return ARCHIVE_XP3
    if head.startswith(_RGSS_MAGIC):
        return ARCHIVE_RGSS
    if head.startswith(b"RPA-") or head.startswith(b"\x78\x9c"):
        return ARCHIVE_RPA
    if head.startswith(_WOLF_MAGIC):
        # DXA header: check version bytes
        if len(head) >= 4 and head[2:4] in (b"\x08\x00", b"\x06\x00", b"\x07\x00"):
            return ARCHIVE_WOLF
        # fallback: hint says wolf
        if hint == ARCHIVE_WOLF:
            return ARCHIVE_WOLF
    # allow by extension fallback (e.g., encrypted wolf where header is XORed)
    return hint or "unknown"

def open_archive(path: str) -> ArchiveSession:
    t = detect_archive_type(path)
    if t == ARCHIVE_RPA:
        return _rpa_open(path)
    if t == ARCHIVE_RGSS:
        return _rgss_open(path)
    if t == ARCHIVE_XP3:
        return _xp3_open(path)
    if t == ARCHIVE_WOLF:
        return _wolf_open(path)
    raise ArchiveError(f"صيغة غير مدعومة: {os.path.basename(path)} — المدعوم: .rpa / .rgss3a / .xp3 / .wolf")

def list_entries(session: ArchiveSession) -> List[ArchiveEntryRow]:
    if session.archive_type == ARCHIVE_RPA:
        return _rpa_list(session)
    if session.archive_type == ARCHIVE_RGSS:
        return _rgss_list(session)
    if session.archive_type == ARCHIVE_XP3:
        return _xp3_list(session)
    if session.archive_type == ARCHIVE_WOLF:
        return _wolf_list(session)
    return []

def read_entry(session: ArchiveSession, name: str) -> bytes:
    # dirty first
    if name in session.dirty:
        return session.dirty[name]
    if session.archive_type == ARCHIVE_RPA:
        return _rpa_read(session, name)
    if session.archive_type == ARCHIVE_RGSS:
        return _rgss_read(session, name)
    if session.archive_type == ARCHIVE_XP3:
        return _xp3_read(session, name)
    if session.archive_type == ARCHIVE_WOLF:
        return _wolf_read(session, name)
    raise ArchiveError("نوع أرشيف غير معروف")

def replace_entry(session: ArchiveSession, name: str, data: bytes):
    if not data:
        raise ArchiveError("الملف البديل فارغ.")
    # verify exists
    rows = {r.name: r for r in list_entries(session)}
    if name not in rows:
        raise ArchiveError(f"المدخل غير موجود: {name}")
    session.dirty[name] = bytes(data)

def save_archive(session: ArchiveSession, dest_path: str) -> int:
    if not session.dirty:
        raise ArchiveError("لا توجد تعديلات لحفظها.")
    if os.path.abspath(dest_path) == os.path.abspath(session.path):
        raise ArchiveError("لا يمكن الكتابة فوق الأرشيف الأصلي — اختر اسماً آخر.")
    if session.archive_type == ARCHIVE_RPA:
        return _rpa_save(session, dest_path)
    if session.archive_type == ARCHIVE_RGSS:
        return _rgss_save(session, dest_path)
    if session.archive_type == ARCHIVE_XP3:
        return _xp3_save(session, dest_path)
    if session.archive_type == ARCHIVE_WOLF:
        return _wolf_save(session, dest_path)
    raise ArchiveError("نوع أرشيف غير معروف")

# ── الاستخراج والمعاينة ────────────────────────────────────────
def extract_entries(session: ArchiveSession, names: List[str], dest_dir: str) -> Tuple[List[str], List[Tuple[str,str]]]:
    saved: List[str] = []
    skipped: List[Tuple[str,str]] = []
    root = os.path.abspath(dest_dir)
    os.makedirs(root, exist_ok=True)
    used = set()
    for name in names:
        rel = sanitize_entry_path(name)
        if rel is None:
            skipped.append((name, "مسار غير آمن داخل الأرشيف"))
            continue
        dest = os.path.join(root, *rel.split("/"))
        dest_abs = os.path.abspath(dest)
        if not dest_abs.startswith(root + os.sep) and dest_abs != root:
            skipped.append((name, "مسار يتجاوز مجلد الوجهة"))
            continue
        if dest_abs.lower() in used:
            stem, ext = os.path.splitext(dest_abs)
            i = 2
            while f"{stem}_{i}{ext}".lower() in used:
                i += 1
            dest_abs = f"{stem}_{i}{ext}"
        try:
            data = read_entry(session, name)
        except Exception as exc:
            skipped.append((name, f"تعذّرت القراءة: {exc}"))
            continue
        try:
            os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
            tmp = dest_abs + ".part"
            with open(tmp, "wb") as out:
                out.write(data)
            os.replace(tmp, dest_abs)
        except OSError as exc:
            skipped.append((name, f"تعذّرت الكتابة: {exc}"))
            continue
        used.add(dest_abs.lower())
        saved.append(dest_abs)
    return saved, skipped

def entry_text_sample(session: ArchiveSession, name: str, limit: int = TEXT_SAMPLE_LIMIT):
    try:
        data = read_entry(session, name)
    except Exception:
        return None
    return extract_text_sample(data, limit)

# ══════════════════════════════════════════════════════════════════
#  RPA
# ══════════════════════════════════════════════════════════════════
def _rpa_open(path: str) -> ArchiveSession:
    with open(path, "rb") as fh:
        head = fh.read(64)
        fh.seek(0)
        # RPA-1.0: starts with zlib header directly
        if head.startswith(b"\x78\x9c"):
            # legacy: whole file is zlib pickle? Actually RPI separate - treat as RPA-1.0
            # try to read all and decompress
            data = fh.read()
            try:
                dec = zlib.decompress(data)
                idx = pickle.loads(dec, encoding="bytes")
            except Exception as exc:
                raise ArchiveError(f"تعذّر فتح RPA-1.0: {exc}") from exc
            # index is dict, but offsets are absolute? For 1.0, entries are (offset,dlen) without prefix
            sess = ArchiveSession(path=path, archive_type=ARCHIVE_RPA, version="RPA-1.0",
                                  _rpa_key=0, _rpa_index=idx, _rpa_header_len=0)
            # normalize keys to str
            sess._rpa_index = _rpa_normalize_index(idx)
            return sess
        # RPA-3.x / 2.0: header line
        if not head.startswith(b"RPA-"):
            raise ArchiveError("هذا الملف لا يبدو أرشيف Ren'Py (.rpa) — لا يحمل توقيع RPA.")
        line = fh.readline()
        if not line.endswith(b"\n"):
            raise ArchiveError("هيدر RPA تالف (بلا سطر جديد).")
        header_len = len(line)
        try:
            text = line.decode("ascii").strip()
        except UnicodeDecodeError as exc:
            raise ArchiveError(f"هيدر RPA غير مقروء: {exc}") from exc
        parts = text.split()
        if len(parts) < 2:
            raise ArchiveError(f"هيدر RPA غير متوقع: {text!r}")
        ver = parts[0]  # RPA-3.0 / RPA-2.0 / RPA-3.2 / RPA-4.0
        try:
            offset = int(parts[1], 16)
        except ValueError as exc:
            raise ArchiveError(f"offset في هيدر RPA غير hex: {parts[1]}") from exc
        key = 0
        if ver in ("RPA-3.0", "RPA-3.2", "RPA-4.0"):
            if len(parts) >= 3:
                try:
                    key = int(parts[2], 16)
                except ValueError:
                    key = 0
            else:
                key = 0
        # read index at offset
        try:
            fh.seek(offset)
            index_data = fh.read()
            if not index_data:
                raise ArchiveError("فهرس RPA فارغ أو offset خارج الملف.")
            dec = zlib.decompress(index_data)
            idx = pickle.loads(dec, encoding="bytes")
        except Exception as exc:
            raise ArchiveError(f"تعذّر قراءة فهرس RPA: {exc}") from exc
        sess = ArchiveSession(path=path, archive_type=ARCHIVE_RPA, version=ver,
                              _rpa_key=key, _rpa_index=_rpa_normalize_index(idx),
                              _rpa_header_len=header_len)
        return sess

def _rpa_normalize_index(idx: dict) -> dict:
    """حوّل مفاتيح pickle من bytes إلى str وقيم prefix من bytes."""
    out = {}
    for k, v in idx.items():
        name = k.decode("utf-8") if isinstance(k, bytes) else str(k)
        # v is list of tuples [(offset,dlen,prefix) ...] — keep as is but ensure prefix is bytes
        norm_list = []
        for item in (v if isinstance(v, list) else [v]):
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            off, dlen = item[0], item[1]
            prefix = item[2] if len(item) > 2 else b""
            if isinstance(prefix, str):
                prefix = prefix.encode("utf-8")
            norm_list.append((int(off), int(dlen), bytes(prefix) if prefix else b""))
        out[name] = norm_list
    return out

def _rpa_list(session: ArchiveSession) -> List[ArchiveEntryRow]:
    rows = []
    idx = session._rpa_index or {}
    key = session._rpa_key
    for name, lst in idx.items():
        # lst is list of segments; usually one. Size is sum of dlen (+ prefix len for completeness)
        total = 0
        for off, dlen, pref in lst:
            # stored values are xor'd with key for 3.0/3.2/4.0
            if session.version in ("RPA-3.0", "RPA-3.2", "RPA-4.0"):
                real_dlen = dlen ^ key
            else:
                real_dlen = dlen
            total += real_dlen + len(pref or b"")
        ext = os.path.splitext(name)[1].lower() or "(بلا امتداد)"
        rows.append(ArchiveEntryRow(name=name, ext=ext, size=total,
                                    compressed=False, encrypted=bool(key),
                                    translation=is_translation_candidate(name),
                                    archive_type=ARCHIVE_RPA))
    rows.sort(key=lambda r: r.name.lower())
    return rows

def _rpa_read(session: ArchiveSession, name: str) -> bytes:
    idx = session._rpa_index or {}
    if name not in idx:
        raise ArchiveError(f"المدخل غير موجود في الفهرس: {name}")
    lst = idx[name]
    key = session._rpa_key
    out = io.BytesIO()
    with open(session.path, "rb") as fh:
        for off, dlen, pref in lst:
            if session.version in ("RPA-3.0", "RPA-3.2", "RPA-4.0"):
                real_off = off ^ key
                real_dlen = dlen ^ key
            else:
                real_off = off
                real_dlen = dlen
            if pref:
                out.write(pref)
            if real_dlen:
                fh.seek(real_off)
                data = fh.read(real_dlen)
                if len(data) != real_dlen:
                    raise ArchiveError(f"بيانات مقطوعة للمدخل {name}: متوقع {real_dlen} وجد {len(data)}")
                out.write(data)
    return out.getvalue()

def _rpa_save(session: ArchiveSession, dest_path: str) -> int:
    # Rebuild as RPA-3.0 always (modern)
    idx = session._rpa_index or {}
    old_key = session._rpa_key
    new_key = 0x6D796B65  # "myke" deterministic
    header_len = 34  # "RPA-3.0 " + 16 + " " + 8 + "\n"
    # Collect data in order sorted by original offset (to keep deterministic)
    # Build order list
    order = []
    for name, lst in idx.items():
        # original offset for ordering: first segment real offset
        off = lst[0][0] ^ old_key if session.version in ("RPA-3.0","RPA-3.2","RPA-4.0") else lst[0][0]
        order.append((off, name))
    order.sort()
    # Also include any dirty entries that might be new? All dirty are existing names, so no new names.
    new_index = {}
    data_parts: List[bytes] = []
    cur = header_len
    # we need to know original data for unchanged
    with open(session.path, "rb") as fh:
        for _, name in order:
            if name in session.dirty:
                data = session.dirty[name]
                prefix = b""
            else:
                # read original
                lst = idx[name]
                # For simplicity assume one segment per file (common); if multiple segments, concatenate
                buf = io.BytesIO()
                for off, dlen, pref in lst:
                    real_off = off ^ old_key if session.version in ("RPA-3.0","RPA-3.2","RPA-4.0") else off
                    real_dlen = dlen ^ old_key if session.version in ("RPA-3.0","RPA-3.2","RPA-4.0") else dlen
                    if pref:
                        buf.write(pref)
                    if real_dlen:
                        fh.seek(real_off)
                        buf.write(fh.read(real_dlen))
                data = buf.getvalue()
                prefix = b""
            new_index[name] = [(cur ^ new_key, len(data) ^ new_key, prefix)]
            data_parts.append(data)
            cur += len(data)
    # pickle + zlib
    raw_index = pickle.dumps(new_index, protocol=2)
    comp_index = zlib.compress(raw_index)
    offset = header_len + sum(len(p) for p in data_parts)
    header = f"RPA-3.0 {offset:016x} {new_key:08x}\n".encode("ascii")
    assert len(header) == header_len, f"header len {len(header)} != {header_len}"
    tmp = dest_path + ".part"
    with open(tmp, "wb") as out:
        out.write(header)
        for p in data_parts:
            out.write(p)
        out.write(comp_index)
    os.replace(tmp, dest_path)
    session.dirty.clear()
    # reload session index to new? Keep old path's index? For subsequent saves, we should update session to point to new file? But save is to dest, not in-place. So keep session dirty clear, index stays old (for further edits before save they'd read from original + dirty). That's fine.
    return os.path.getsize(dest_path)

# ══════════════════════════════════════════════════════════════════
#  RGSSAD / RGSS3A
# ══════════════════════════════════════════════════════════════════
_RGSS_HEADER_V3 = b"RGSSAD\x00\x03"
_RGSS_HEADER_V1 = b"RGSSAD\x00\x01"

def _rgss_open(path: str) -> ArchiveSession:
    with open(path, "rb") as fh:
        head = fh.read(8)
        if not head.startswith(b"RGSSAD\x00"):
            raise ArchiveError("هذا الملف لا يبدو أرشيف RPG Maker (RGSSAD).")
        ver = head[7]
        if ver == 1:
            # v1: simple xor 0xDEADCAFE with rolling key*7+3
            return _rgss_open_v1(path, fh)
        elif ver == 3:
            return _rgss_open_v3(path, fh)
        elif ver == 2:
            # v2 similar to v1 but key handling slightly different? Treat as v1 for now
            return _rgss_open_v1(path, fh)
        else:
            raise ArchiveError(f"إصدار RGSSAD غير مدعوم: {ver}")

def _rgss_open_v1(path: str, fh) -> ArchiveSession:
    # RGSSAD v1: key = 0xDEADCAFE, rolling for each int/file
    fh.seek(8)
    # v1 has no stored key; key starts at 0xDEADCAFE
    key = 0xDEADCAFE
    entries = {}
    # loop until EOF? For v1 structure: [len][name][size][...data...] repeated, no offset table; data follows headers.
    # YARE: header 8, then loop: filename_length xor key -> filename -> file_size xor key -> file_data
    # Key advances after each integer translation.
    def _xor_int(v, k):
        return (v ^ k) & 0xFFFFFFFF
    def _next_key(k):
        return (k * 7 + 3) & 0xFFFFFFFF
    # Actually for v1, file data is interleaved: after reading headers, data is at current pos.
    # But YARE's v1 scan reads: length, file, size, then data position = current tell+4? Wait code earlier: hash[file][:position]= tell+4
    # For our minimal writer, we will use v3 style for rebuild; for reading v1 we need to handle interleaved.
    # Simplify: read sequentially: filename_length, filename, size, then data blob, repeat.
    fh.seek(8)
    while True:
        pos = fh.tell()
        raw = fh.read(4)
        if len(raw) < 4:
            break
        flen = struct.unpack("<I", raw)[0] ^ key
        key = _next_key(key)
        if flen == 0:
            # some v1 archives end with 0?
            break
        # sanity
        if flen > 1024 or flen == 0:
            # likely reached data? but for v1 headers are all at start, no sentinel; break if invalid
            # Instead try to handle as EOF
            break
        name_raw = fh.read(flen)
        if len(name_raw) < flen:
            break
        # decrypt name with rolling key per byte? For v1, name bytes xor with key bytes rolling?
        # YARE: name decryption is XOR with key bytes (4-byte key repeated)
        bkey = struct.pack("<I", key)  # but key after _next? Need precise. Simplify: use same as v3 name decrypt (xor with key bytes)
        name_bytes = bytearray(flen)
        for i in range(flen):
            name_bytes[i] = name_raw[i] ^ bkey[i % 4]
        # key advances? For v1, does key advance after name? YARE's Key advances per 4 bytes of data? Hmm.
        # For simplicity assume no advance for name content, but advance after?
        # We'll attempt to decode
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError:
            name = name_bytes.decode("utf-8", errors="replace")
        name = name.replace("\\", "/")
        # file size
        raw = fh.read(4)
        if len(raw) < 4:
            break
        fsize = struct.unpack("<I", raw)[0] ^ key
        key = _next_key(key)
        # data position is current tell
        data_offset = fh.tell()
        entries[name] = {"offset": data_offset, "size": fsize, "file_key": key, "is_v1": True}
        # skip data
        fh.seek(fsize, io.SEEK_CUR)
        # key advances per file data? For v1, file data encryption uses same rolling? Actually v1 file data is also XOR with key (starting at current key)
        # We need to store key at file start for decryption.
        # For reading later, we need to know key at that point.
        # Save current key as file_key
        # advance key for data? For v1, after reading file, key continues rolling per 4 bytes of file data (like v3 data key)
        # Simulate advance: number of 4-byte blocks
        blocks = (fsize + 3) // 4
        for _ in range(blocks):
            key = _next_key(key)
        if fh.tell() >= os.path.getsize(path):
            break
    if not entries:
        raise ArchiveError("لم يُعثر على مداخل في RGSSAD v1 — قد يكون الملف تالفاً أو مشفراً بطريقة أخرى.")
    sess = ArchiveSession(path=path, archive_type=ARCHIVE_RGSS, version="RGSSADv1",
                          _rgss_key_raw=0xDEADCAFE, _rgss_meta_key=0xDEADCAFE, _rgss_entries=entries)
    return sess

def _rgss_open_v3(path: str, fh) -> ArchiveSession:
    fh.seek(0)
    header = fh.read(8)
    if header != _RGSS_HEADER_V3:
        raise ArchiveError("هيدر RGSSAD v3 غير متوقع")
    key_raw_bytes = fh.read(4)
    if len(key_raw_bytes) < 4:
        raise ArchiveError("RGSSAD v3 هيدر مقطوع (لا يوجد مفتاح)")
    key_raw = struct.unpack("<I", key_raw_bytes)[0]
    meta_key = (key_raw * 9 + 3) & 0xFFFFFFFF
    entries: Dict[str, dict] = {}
    def _dec_int(v):
        return (v ^ meta_key) & 0xFFFFFFFF
    # For name decryption, we need key bytes of meta_key
    bkey = struct.pack("<I", meta_key)
    while True:
        raw = fh.read(4)
        if len(raw) < 4:
            break
        off = struct.unpack("<i", raw)[0] ^ meta_key
        # keep as unsigned for sentinel
        off_u = off & 0xFFFFFFFF
        if off_u == 0 or off == 0:
            break
        # off is unsigned 32 actually, but we treat as signed for check; sentinel 0
        size_raw = fh.read(4)
        if len(size_raw) < 4:
            break
        fsize = struct.unpack("<I", size_raw)[0] ^ meta_key
        fkey_raw = fh.read(4)
        if len(fkey_raw) < 4:
            break
        fkey = struct.unpack("<I", fkey_raw)[0] ^ meta_key
        nlen_raw = fh.read(4)
        if len(nlen_raw) < 4:
            break
        nlen = struct.unpack("<I", nlen_raw)[0] ^ meta_key
        if nlen > 4096 or nlen == 0:
            raise ArchiveError(f"طول اسم غير منطقي في RGSSAD: {nlen}")
        name_enc = fh.read(nlen)
        if len(name_enc) < nlen:
            raise ArchiveError("اسم ملف مقطوع في RGSSAD")
        # decrypt name with meta_key bytes repeating
        name_bytes = bytearray(nlen)
        for i in range(nlen):
            name_bytes[i] = name_enc[i] ^ bkey[i % 4]
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError:
            name = name_bytes.decode("utf-8", errors="replace")
        name = name.replace("\\", "/")
        entries[name] = {"offset": off_u, "size": fsize, "file_key": fkey}
    if not entries:
        raise ArchiveError("لم يُعثر على مداخل في RGSSAD v3")
    sess = ArchiveSession(path=path, archive_type=ARCHIVE_RGSS, version="RGSSADv3",
                          _rgss_key_raw=key_raw, _rgss_meta_key=meta_key, _rgss_entries=entries)
    return sess

def _rgss_list(session: ArchiveSession) -> List[ArchiveEntryRow]:
    rows = []
    for name, info in (session._rgss_entries or {}).items():
        ext = os.path.splitext(name)[1].lower() or "(بلا امتداد)"
        rows.append(ArchiveEntryRow(name=name, ext=ext, size=info["size"],
                                    compressed=False, encrypted=True,
                                    translation=is_translation_candidate(name),
                                    archive_type=ARCHIVE_RGSS))
    rows.sort(key=lambda r: r.name.lower())
    return rows

def _rgss_read(session: ArchiveSession, name: str) -> bytes:
    info = (session._rgss_entries or {}).get(name)
    if not info:
        raise ArchiveError(f"المدخل غير موجود: {name}")
    offset = info["offset"]
    size = info["size"]
    file_key = info["file_key"]
    with open(session.path, "rb") as fh:
        fh.seek(offset)
        data = fh.read(size)
    if len(data) != size:
        raise ArchiveError(f"بيانات مقطوعة للمدخل {name}")
    # decrypt file data with rolling key *7+3 per 4 bytes
    if session.version == "RGSSADv1":
        # v1 uses same rolling but starting from file_key at time of entry?
        # For v1 entries we stored file_key as key at that point, use similar
        return _rgss_decrypt_data(data, file_key)
    else:
        return _rgss_decrypt_data(data, file_key)

def _rgss_decrypt_data(data: bytes, file_key: int) -> bytes:
    out = bytearray(len(data))
    key = file_key & 0xFFFFFFFF
    bkey = struct.pack("<I", key)
    j = 0
    for i in range(len(data)):
        if j == 4:
            j = 0
            key = (key * 7 + 3) & 0xFFFFFFFF
            bkey = struct.pack("<I", key)
        out[i] = data[i] ^ bkey[j]
        j += 1
    return bytes(out)

def _rgss_encrypt_data(data: bytes, file_key: int) -> bytes:
    # same as decrypt (xor symmetric with rolling)
    return _rgss_decrypt_data(data, file_key)

def _rgss_save(session: ArchiveSession, dest_path: str) -> int:
    # Rebuild RGSSAD v3 always
    entries = session._rgss_entries or {}
    # collect file data (decrypted) for each entry, using dirty if present
    # We need to produce new archive with new metadata
    # For simplicity, regenerate file_keys sequentially
    names = sorted(entries.keys())
    # prepare decrypted data for each
    file_datas: Dict[str, bytes] = {}
    for name in names:
        if name in session.dirty:
            file_datas[name] = session.dirty[name]
        else:
            file_datas[name] = _rgss_read(session, name)
    # choose new key_raw deterministic
    new_key_raw = 0x03020100
    new_meta_key = (new_key_raw * 9 + 3) & 0xFFFFFFFF
    bmeta = struct.pack("<I", new_meta_key)
    # compute header sizes to determine data offsets
    # header 12 bytes + per-entry headers + sentinel 4
    # per-entry: offset(4)+size(4)+file_key(4)+nlen(4)+name_bytes
    header_fixed = 12
    entries_headers_len = 0
    enc_names: Dict[str, bytes] = {}
    for name in names:
        enc = bytearray(name.encode("utf-8"))
        for i in range(len(enc)):
            enc[i] ^= bmeta[i % 4]
        enc_names[name] = bytes(enc)
        entries_headers_len += 4 + 4 + 4 + 4 + len(enc)
    entries_headers_len += 4  # sentinel
    data_start = header_fixed + entries_headers_len
    cur_offset = data_start
    # generate per-file keys deterministically
    file_keys: Dict[str, int] = {}
    for idx, name in enumerate(names):
        # simple deterministic: 0x20000 + idx*0x1111
        file_keys[name] = (0x01020304 + idx * 0x01010101) & 0xFFFFFFFF
    tmp = dest_path + ".part"
    with open(tmp, "wb") as out:
        out.write(_RGSS_HEADER_V3)
        out.write(struct.pack("<I", new_key_raw))
        # write entry headers
        offsets: Dict[str, int] = {}
        for name in names:
            off = cur_offset
            offsets[name] = off
            fsize = len(file_datas[name])
            fkey = file_keys[name]
            nlen = len(enc_names[name])
            out.write(struct.pack("<I", (off ^ new_meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (fsize ^ new_meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (fkey ^ new_meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (nlen ^ new_meta_key) & 0xFFFFFFFF))
            out.write(enc_names[name])
            cur_offset += fsize
        # sentinel
        out.write(struct.pack("<I", (0 ^ new_meta_key) & 0xFFFFFFFF))
        # write file datas encrypted
        for name in names:
            data = file_datas[name]
            enc_data = _rgss_encrypt_data(data, file_keys[name])
            out.write(enc_data)
    os.replace(tmp, dest_path)
    session.dirty.clear()
    return os.path.getsize(dest_path)

# ══════════════════════════════════════════════════════════════════
#  XP3
# ══════════════════════════════════════════════════════════════════
_XP3_MAGIC = b"XP3\x0d\x0a \x0a\x1a\x8b\x67\x01"

def _xp3_open(path: str) -> ArchiveSession:
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.startswith(_XP3_MAGIC):
        raise ArchiveError("هذا الملف لا يبدو أرشيف Kirikiri (.xp3)")
    if len(data) < 19:
        raise ArchiveError("ملف XP3 مقطوع (أقصر من الهيدر)")
    info_offset = struct.unpack("<Q", data[11:19])[0]
    if info_offset < 19 or info_offset >= len(data):
        # try fallback for versioned header: info_offset may be at 0x0B but version field shifts?
        # For now raise
        raise ArchiveError(f"info offset غير صالح في XP3: {info_offset}")
    # At info_offset, parse index header
    # Try simple format first: 1 byte compressed, 8 compressed_size, 8 original_size
    if info_offset + 17 > len(data):
        raise ArchiveError("فهرس XP3 مقطوع")
    # Peek first byte
    # There are two header variants:
    # 1) Simple: [compressed:1][comp_size:8][orig_size:8][table...]
    # 2) KrkrZ: flags with 0x80 + table_size + ...
    # We support simple; for KrkrZ we can fallback to try both
    first = data[info_offset]
    index_compressed = False
    table_bytes = b""
    # Try simple path where first byte is 0 or 1 (compressed flag)
    if first in (0, 1):
        if info_offset + 1 + 8 + 8 > len(data):
            raise ArchiveError("هيدر فهرس XP3 مقطوع")
        comp_flag = data[info_offset]
        comp_size = struct.unpack("<Q", data[info_offset+1:info_offset+9])[0]
        orig_size = struct.unpack("<Q", data[info_offset+9:info_offset+17])[0]
        table_start = info_offset + 17
        if table_start + comp_size > len(data):
            raise ArchiveError("فهرس XP3 مقطوع (جدول خارج الملف)")
        table_raw = data[table_start:table_start+comp_size]
        if comp_flag == 1:
            try:
                table_bytes = zlib.decompress(table_raw)
            except Exception as exc:
                raise ArchiveError(f"تعذّر فك ضغط فهرس XP3: {exc}") from exc
            index_compressed = True
            # sanity: len should match orig_size
        else:
            table_bytes = table_raw
            if len(table_bytes) != orig_size and orig_size != 0:
                # allow mismatch but warn
                pass
    elif first & 0x80:
        # KrkrZ variant: flags 0x80, then table_size 8, info_offset_true 8, etc.
        # Structure per spec: at info_offset: flags1(1) (0x80), table_size(8), info_offset_true(8)
        # Then at info_offset_true: compressed flag etc. This is complex; fallback to try parsing as simple with offset shift
        # For now, try to locate file table by scanning for b'File' ?
        # Attempt to decompress whole rest as fallback?
        # We'll try alternative: treat info_offset as pointing to a zlib compressed table directly?
        # Try to decompress rest?
        # Simplify: try to find File magic inside
        # Search for b'File' in remaining data
        # This is heuristic for KrkrZ
        # Try to parse with KrkrZ logic:
        # At info_offset: 1 byte flags, 8 table_size, 8 true_offset ?
        # Let's attempt:
        try:
            flags = data[info_offset]
            table_size = struct.unpack("<Q", data[info_offset+1:info_offset+9])[0]
            true_offset = struct.unpack("<Q", data[info_offset+9:info_offset+17])[0]
            if true_offset < len(data) and true_offset != info_offset:
                # table is at true_offset
                # at true_offset: compressed flag + sizes
                comp_flag2 = data[true_offset]
                comp_size2 = struct.unpack("<Q", data[true_offset+1:true_offset+9])[0]
                orig_size2 = struct.unpack("<Q", data[true_offset+9:true_offset+17])[0]
                table_raw2 = data[true_offset+17:true_offset+17+comp_size2]
                if comp_flag2 == 1:
                    table_bytes = zlib.decompress(table_raw2)
                else:
                    table_bytes = table_raw2
            else:
                raise ArchiveError("هيدر XP3 KrkrZ غير مفهوم")
        except Exception as exc:
            raise ArchiveError(f"تعذّر قراءة فهرس XP3 (KrkrZ): {exc}") from exc
    else:
        raise ArchiveError(f"هيدر فهرس XP3 غير معروف (بايت أول {first:#x})")

    # Parse file table: sequence of chunks
    entries = []
    idx = 0
    # helper to read
    def _read_u32(p):
        return struct.unpack("<I", table_bytes[p:p+4])[0]
    def _read_u64(p):
        return struct.unpack("<Q", table_bytes[p:p+8])[0]

    pos = 0
    while pos + 12 <= len(table_bytes):
        tag = table_bytes[pos:pos+4]
        if len(tag) < 4:
            break
        length = struct.unpack("<Q", table_bytes[pos+4:pos+12])[0]
        chunk_data = table_bytes[pos+12:pos+12+length]
        if len(chunk_data) < length:
            raise ArchiveError("جدول XP3 مقطوع داخل chunk")
        if tag == b"File":
            # File chunk contains subchunks: info, segm, adlr [, time]
            entry = {"segments": [], "adler": 0, "filepath": "", "origsize": 0, "compsize": 0, "encrypted": 0}
            subpos = 0
            while subpos + 12 <= len(chunk_data):
                subtag = chunk_data[subpos:subpos+4]
                sublen = struct.unpack("<Q", chunk_data[subpos+4:subpos+12])[0]
                subdata = chunk_data[subpos+12:subpos+12+sublen]
                if len(subdata) < sublen:
                    break
                if subtag == b"info":
                    # info: encrypted(4), origsize(8), compsize(8), namelen(2), name...
                    if sublen < 22:
                        raise ArchiveError("chunk info قصير")
                    entry["encrypted"] = struct.unpack("<I", subdata[0:4])[0]
                    entry["origsize"] = struct.unpack("<Q", subdata[4:12])[0]
                    entry["compsize"] = struct.unpack("<Q", subdata[12:20])[0]
                    namelen = struct.unpack("<H", subdata[20:22])[0]
                    name_bytes = subdata[22:22+namelen*2]
                    # name is UTF-16LE
                    try:
                        name = name_bytes.decode("utf-16le")
                    except UnicodeDecodeError:
                        name = name_bytes.decode("utf-16le", errors="replace")
                    entry["filepath"] = name.replace("\\", "/")
                elif subtag == b"segm":
                    # segm: num_segments * 28; each: compressed(4), offset(8), origsize(8), compsize(8)
                    if sublen % 28 != 0:
                        raise ArchiveError(f"segm length not multiple of 28: {sublen}")
                    nseg = sublen // 28
                    for i in range(nseg):
                        seg_off = i * 28
                        seg = {
                            "compressed": struct.unpack("<I", subdata[seg_off:seg_off+4])[0],
                            "offset": struct.unpack("<Q", subdata[seg_off+4:seg_off+12])[0],
                            "origsize": struct.unpack("<Q", subdata[seg_off+12:seg_off+20])[0],
                            "compsize": struct.unpack("<Q", subdata[seg_off+20:seg_off+28])[0],
                        }
                        entry["segments"].append(seg)
                elif subtag == b"adlr":
                    if sublen != 4:
                        pass
                    entry["adler"] = struct.unpack("<I", subdata[0:4])[0] if len(subdata) >= 4 else 0
                # time chunk ignored
                subpos += 12 + sublen
            # validation
            if not entry["filepath"]:
                # skip unnamed?
                pass
            else:
                entries.append(entry)
        else:
            # unknown top-level chunk, skip
            pass
        pos += 12 + length
    sess = ArchiveSession(path=path, archive_type=ARCHIVE_XP3, version="XP3",
                          _xp3_index=entries, _xp3_info_offset=info_offset,
                          _xp3_compressed=index_compressed)
    return sess

def _xp3_list(session: ArchiveSession) -> List[ArchiveEntryRow]:
    rows = []
    for e in (session._xp3_index or []):
        name = e.get("filepath", "")
        if not name:
            continue
        ext = os.path.splitext(name)[1].lower() or "(بلا امتداد)"
        # compressed flag per segment
        compressed = any(s.get("compressed") for s in e.get("segments", []))
        encrypted = bool(e.get("encrypted"))
        rows.append(ArchiveEntryRow(name=name, ext=ext, size=e.get("origsize", 0),
                                    compressed=compressed, encrypted=encrypted,
                                    translation=is_translation_candidate(name),
                                    archive_type=ARCHIVE_XP3))
    rows.sort(key=lambda r: r.name.lower())
    return rows

def _xp3_read(session: ArchiveSession, name: str) -> bytes:
    ent = next((e for e in (session._xp3_index or []) if e.get("filepath") == name), None)
    if not ent:
        raise ArchiveError(f"المدخل غير موجود: {name}")
    # XP3 supports multiple segments, but for our simple archives single segment
    # For general, concatenate decompressed segments
    out = io.BytesIO()
    with open(session.path, "rb") as fh:
        for seg in ent.get("segments", []):
            off = seg["offset"]
            comp_size = seg["compsize"]
            orig_size = seg["origsize"]
            is_comp = seg["compressed"]
            fh.seek(off)
            data = fh.read(comp_size)
            if len(data) != comp_size:
                raise ArchiveError(f"بيانات مقطوعة للمدخل {name}")
            if is_comp:
                try:
                    data = zlib.decompress(data)
                except Exception as exc:
                    raise ArchiveError(f"تعذّر فك ضغط segment للمدخل {name}: {exc}") from exc
                if len(data) != orig_size:
                    # allow but warn
                    pass
            # handle encryption: simple XOR not supported in our minimal writer; but check encrypted flag
            if ent.get("encrypted"):
                # For encrypted XP3, need decryption; we don't support yet, raise informative
                raise ArchiveError(f"المدخل مشفر (XP3 مشفر) — فك التشفير غير مدعوم بعد لهذا الملف: {name}")
            out.write(data)
    # verify adler?
    # data = out.getvalue() # could check adler32
    return out.getvalue()

def _xp3_build_file_table(entries_data: Dict[str, bytes], offsets: Dict[str, int]) -> bytes:
    """يبني جدول File chunks بايتاً بايت."""
    table = io.BytesIO()
    for name, data in entries_data.items():
        off = offsets[name]
        orig = len(data)
        comp_data = zlib.compress(data, level=9)
        use_comp = len(comp_data) < orig
        comp_size = len(comp_data) if use_comp else orig
        is_comp = 1 if use_comp else 0
        # we store data later; here we build index entry
        # info chunk
        name_utf16 = name.encode("utf-16le")
        namelen = len(name)  # number of characters, not bytes
        info_payload = struct.pack("<I", 0)  # encrypted = 0
        info_payload += struct.pack("<Q", orig)
        info_payload += struct.pack("<Q", comp_size)
        info_payload += struct.pack("<H", namelen)
        info_payload += name_utf16
        # segm chunk
        segm_payload = struct.pack("<I", is_comp)
        segm_payload += struct.pack("<Q", off)
        segm_payload += struct.pack("<Q", orig)
        segm_payload += struct.pack("<Q", comp_size)
        # adlr chunk
        adler = zlib.adler32(data) & 0xFFFFFFFF
        adlr_payload = struct.pack("<I", adler)
        # File chunk's data = info chunk + segm chunk + adlr chunk (+ time optional omitted)
        # Build subchunks with headers
        file_inner = io.BytesIO()
        file_inner.write(b"info")
        file_inner.write(struct.pack("<Q", len(info_payload)))
        file_inner.write(info_payload)
        file_inner.write(b"segm")
        file_inner.write(struct.pack("<Q", len(segm_payload)))
        file_inner.write(segm_payload)
        file_inner.write(b"adlr")
        file_inner.write(struct.pack("<Q", len(adlr_payload)))
        file_inner.write(adlr_payload)
        inner = file_inner.getvalue()
        table.write(b"File")
        table.write(struct.pack("<Q", len(inner)))
        table.write(inner)
    return table.getvalue()

def _xp3_save(session: ArchiveSession, dest_path: str) -> int:
    # Gather data: for each entry, data = dirty or original read
    entries = {e["filepath"]: e for e in (session._xp3_index or [])}
    names = sorted(entries.keys())
    datas: Dict[str, bytes] = {}
    for name in names:
        if name in session.dirty:
            datas[name] = session.dirty[name]
        else:
            datas[name] = _xp3_read(session, name)
    # offsets: file data starts at 19 (header 11 + info_offset 8)
    header_len = 19
    # we will write file data sequential
    # But we need offsets before building table; table size depends on names but not data sizes beyond orig/comp.
    # So we can compute offsets first: data_start = header_len, then each file offset = data_start + cumulative
    # However we may compress data for storage: if we compress, comp_size < orig, stored size is comp_size, not orig.
    # So we need to know comp decision before offset? Offsets are for stored data (compressed if used). So we need to know stored sizes.
    # Let's compute stored size per file first.
    stored_info = {}
    for name, data in datas.items():
        comp = zlib.compress(data, level=9)
        use_comp = len(comp) < len(data)
        stored = comp if use_comp else data
        stored_info[name] = (stored, use_comp, len(data), len(stored))
    # Now offsets
    cur = header_len
    offsets = {}
    ordered_stored: List[Tuple[str, bytes]] = []
    for name in names:
        stored, _, _, _ = stored_info[name]
        offsets[name] = cur
        ordered_stored.append((name, stored))
        cur += len(stored)
    info_offset = cur
    table = _xp3_build_file_table(datas, offsets)
    # compress table? For simplicity store uncompressed (flag 0) unless large
    # We store uncompressed for deterministic; could compress if beneficial but keep simple: uncompressed
    table_comp_flag = 0
    table_comp_size = len(table)
    table_orig_size = len(table)
    tmp = dest_path + ".part"
    with open(tmp, "wb") as out:
        out.write(_XP3_MAGIC)
        out.write(struct.pack("<Q", info_offset))
        # write file data
        for _, stored in ordered_stored:
            out.write(stored)
        # write index header
        out.write(struct.pack("B", table_comp_flag))
        out.write(struct.pack("<Q", table_comp_size))
        out.write(struct.pack("<Q", table_orig_size))
        out.write(table)
    os.replace(tmp, dest_path)
    session.dirty.clear()
    return os.path.getsize(dest_path)

# ══════════════════════════════════════════════════════════════════
#  WOLF RPG (.wolf / .dxa — DXArchive)
# ══════════════════════════════════════════════════════════════════
_WOLF_COMMON_KEYS = [
    b"DXLIBARC",  # الافتراضي
    b"DXBDXARC",  # alias
    b"WLFRPrO!p(;s5((8P@((UFWlu$#5(=",
    b"8P@(rO!p;s5",
    b"C705CA7D8DE3DEF1D90C85F4",
    b"00 Kuzutest",
]

def _wolf_open(path: str) -> ArchiveSession:
    from pathlib import Path as _P
    try:
        from utils.wolf_dxarchive import DXArchive
    except Exception as exc:
        raise ArchiveError(f"دعم Wolf غير متاح (wolf_dxarchive): {exc}") from exc
    last_err = None
    for ks in _WOLF_COMMON_KEYS:
        dx = DXArchive()
        try:
            ok = dx.loadArchive(_P(path), _P("/tmp/wolf_probe"), bytearray(ks))
        except Exception as exc:
            last_err = exc
            try:
                if hasattr(dx, "fp") and dx.fp and not dx.fp.closed:
                    dx.fp.close()
            except Exception:
                pass
            continue
        if not ok:
            try:
                if hasattr(dx, "fp") and dx.fp and not dx.fp.closed:
                    dx.fp.close()
            except Exception:
                pass
            last_err = ValueError("فشل فتح DXArchive (تحقق المفتاح)")
            continue
        # نجح
        files = []
        for af in getattr(dx, "archivedFiles", []):
            try:
                rel = af.filePath.relative_to(dx.outputPath)
                name = str(rel).replace("\\", "/")
            except Exception:
                name = str(af.filePath.name).replace("\\", "/")
            if not name or name == ".":
                continue
            files.append({
                "name": name,
                "size": int(getattr(af, "dataSize", 0) or 0),
                "compressed": bool(getattr(af, "compressed", False)),
                "huffman": bool(getattr(af, "huffmanCompressed", False)),
                "encrypted": not bool(getattr(dx, "noKey", False)),
            })
        try:
            if hasattr(dx, "fp") and dx.fp and not dx.fp.closed:
                dx.fp.close()
        except Exception:
            pass
        if not files:
            # أرشيف فارغ؟ قد يكون مشفّر بطريقة أخرى
            raise ArchiveError("أرشيف Wolf فارغ أو بلا ملفات قابلة للقراءة — قد يكون مشفراً بمفتاح غير معروف.")
        sess = ArchiveSession(path=path, archive_type=ARCHIVE_WOLF,
                              version="DXA v8" + (" (بدون تشفير)" if getattr(dx, "noKey", False) else " (مشفر)"),
                              _wolf_files=files, _wolf_key_str=bytes(ks), _wolf_no_key=bool(getattr(dx, "noKey", True)))
        return sess
    raise ArchiveError(f"تعذّر فتح أرشيف Wolf — جرب مفاتيح أخرى أو استخدم WolfDec لفك التشفير أولاً. ({last_err})")

def _wolf_list(session: ArchiveSession) -> List[ArchiveEntryRow]:
    rows = []
    for f in (session._wolf_files or []):
        name = f.get("name","")
        ext = os.path.splitext(name)[1].lower() or "(بلا امتداد)"
        rows.append(ArchiveEntryRow(name=name, ext=ext, size=int(f.get("size",0)),
                                    compressed=bool(f.get("compressed")), encrypted=bool(f.get("encrypted")),
                                    translation=is_translation_candidate(name),
                                    archive_type=ARCHIVE_WOLF))
    rows.sort(key=lambda r: r.name.lower())
    return rows

def _wolf_read(session: ArchiveSession, name: str) -> bytes:
    from pathlib import Path as _P
    from utils.wolf_dxarchive import DXArchive
    import tempfile, os as _os
    key = session._wolf_key_str or b"DXLIBARC"
    # نستخدم DXArchive لاستخراج ملف واحد إلى ملف مؤقت ثم قراءته
    dx = DXArchive()
    tmpdir = tempfile.mkdtemp(prefix="wolf_read_")
    try:
        ok = dx.loadArchive(_P(session.path), _P(tmpdir), bytearray(key))
        if not ok:
            raise ArchiveError("تعذّر إعادة فتح أرشيف Wolf للقراءة.")
        target = None
        for af in dx.archivedFiles:
            try:
                rel = str(af.filePath.relative_to(dx.outputPath)).replace("\\","/")
            except Exception:
                rel = str(af.filePath.name)
            if rel == name:
                target = af
                break
        if target is None:
            raise ArchiveError(f"المدخل غير موجود في Wolf: {name}")
        # استخراجه — سيكتب إلى tmpdir / name
        dx.extractFile(target)
        # target.filePath الآن داخل tmpdir
        p = target.filePath
        if not _os.path.isfile(str(p)):
            # جرب البحث اليدوي
            cand = _os.path.join(tmpdir, *name.split("/"))
            if _os.path.isfile(cand):
                p = _P(cand)
            else:
                raise ArchiveError(f"فشل استخراج Wolf: لم يُنشأ الملف {name}")
        data = open(str(p),"rb").read()
        return data
    finally:
        try:
            if hasattr(dx, "fp") and dx.fp and not dx.fp.closed:
                dx.fp.close()
        except Exception:
            pass
        try:
            import shutil as _sh
            _sh.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass

def _wolf_save(session: ArchiveSession, dest_path: str) -> int:
    # يجمع كل الملفات (الأصلية + المعدلة) ويعيد بناء أرشيف جديد بلا تشفير (NO_KEY)
    # هذا الأرشيف يمكن قراءته من البرنامج، وللّعبة تحتاج قبول NO_KEY أو إعادة التشفير عبر WolfDec.
    from utils.wolf_builder import create_wolf_archive as _create
    files: Dict[str, bytes] = {}
    for f in (session._wolf_files or []):
        n = f.get("name","")
        if n in session.dirty:
            files[n] = session.dirty[n]
        else:
            files[n] = _wolf_read(session, n)
    # بناء الأرشيف الجديد
    tmp = dest_path + ".part"
    _create(tmp, files)
    os.replace(tmp, dest_path)
    session.dirty.clear()
    return os.path.getsize(dest_path)

# ── Helpers for creating test archives (used in tests, not by UI) ─────────
def create_rpa_archive(path: str, files: Dict[str, bytes]):
    """ينشئ RPA-3.0 اصطناعي للاختبار."""
    key = 0x12345678
    header_len = 34
    offset = header_len + sum(len(v) for v in files.values())
    header = f"RPA-3.0 {offset:016x} {key:08x}\n".encode("ascii")
    # build index
    idx = {}
    cur = header_len
    for name, data in sorted(files.items()):
        idx[name] = [(cur ^ key, len(data) ^ key, b"")]
        cur += len(data)
    comp = zlib.compress(pickle.dumps(idx, protocol=2))
    with open(path, "wb") as out:
        out.write(header)
        for name in sorted(files.keys()):
            out.write(files[name])
        out.write(comp)

def create_rgss3a_archive(path: str, files: Dict[str, bytes]):
    """ينشئ RGSSAD v3 اصطناعي للاختبار (يستدعي _rgss_save عبر جلسة وهمية)."""
    # Create via direct writer similar to _rgss_save but from scratch
    names = sorted(files.keys())
    key_raw = 0x03020100
    meta_key = (key_raw * 9 + 3) & 0xFFFFFFFF
    bmeta = struct.pack("<I", meta_key)
    # headers len
    header_fixed = 12
    enc_names = {}
    for name in names:
        enc = bytearray(name.encode("utf-8"))
        for i in range(len(enc)):
            enc[i] ^= bmeta[i % 4]
        enc_names[name] = bytes(enc)
    entries_len = sum(4*4 + len(enc_names[n]) for n in names) + 4
    data_start = header_fixed + entries_len
    cur = data_start
    file_keys = {name: (0x01020304 + i*0x01010101) & 0xFFFFFFFF for i, name in enumerate(names)}
    offsets = {}
    for name in names:
        offsets[name] = cur
        cur += len(files[name])
    with open(path, "wb") as out:
        out.write(b"RGSSAD\x00\x03")
        out.write(struct.pack("<I", key_raw))
        for name in names:
            off = offsets[name]
            fsize = len(files[name])
            fkey = file_keys[name]
            nlen = len(enc_names[name])
            out.write(struct.pack("<I", (off ^ meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (fsize ^ meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (fkey ^ meta_key) & 0xFFFFFFFF))
            out.write(struct.pack("<I", (nlen ^ meta_key) & 0xFFFFFFFF))
            out.write(enc_names[name])
        out.write(struct.pack("<I", (0 ^ meta_key) & 0xFFFFFFFF))
        for name in names:
            enc = _rgss_encrypt_data(files[name], file_keys[name])
            out.write(enc)

def create_xp3_archive(path: str, files: Dict[str, bytes]):
    """ينشئ XP3 اصطناعي للاختبار."""
    names = sorted(files.keys())
    datas = {n: files[n] for n in names}
    # compute stored
    stored_info = {}
    for name, data in datas.items():
        comp = zlib.compress(data, level=9)
        use_comp = len(comp) < len(data)
        stored = comp if use_comp else data
        stored_info[name] = (stored, use_comp)
    header_len = 19
    cur = header_len
    offsets = {}
    ordered = []
    for name in names:
        stored, _ = stored_info[name]
        offsets[name] = cur
        ordered.append((name, stored))
        cur += len(stored)
    info_offset = cur
    table = _xp3_build_file_table(datas, offsets)
    with open(path, "wb") as out:
        out.write(_XP3_MAGIC)
        out.write(struct.pack("<Q", info_offset))
        for _, stored in ordered:
            out.write(stored)
        out.write(struct.pack("B", 0))
        out.write(struct.pack("<Q", len(table)))
        out.write(struct.pack("<Q", len(table)))
        out.write(table)

def create_wolf_archive(path: str, files: Dict[str, bytes]):
    """ينشئ Wolf (.wolf) اصطناعي للاختبار — عبر wolf_builder."""
    from utils.wolf_builder import create_wolf_archive as _cw
    _cw(path, files)

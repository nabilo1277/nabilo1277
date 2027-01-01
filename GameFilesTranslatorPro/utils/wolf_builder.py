#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wolf DXA builder (minimal, NO_KEY | NO_HEAD_PRESS, no Huffman, no LZ)
يُنشئ أرشيف .wolf بسيط يمكن لـ wolf_dxarchive قراءته واللعبة التي تقبل NO_KEY قراءته.
مقارنة بـ DXArchive.cpp الأصلي: هذا الباني يتجاهل التشفير والضغط تماماً،
لكن تركيبته تُطابق ما يقرؤه DXArchive عندما يكون Flags = NO_KEY|NO_HEAD_PRESS.
"""
import struct

DXA_HEAD = 0x4448  # 'DX' little endian 0x5844? Actually struct 'H' with b"DX" => 0x5844 on LE? Compute: b'D'=0x44, b'X'=0x58 => 0x5844.
# But DXArchive uses struct.unpack("H", b"DX")[0] which on LE = 0x5844.
DXA_HEAD = struct.unpack("H", b"DX")[0]
DXA_VER = 0x0008
DXA_FLAG_NO_KEY = 0x01
DXA_FLAG_NO_HEAD_PRESS = 0x02

def _pack_head(headSize, dataStart, fileNameTableStart, fileTableStart, directoryTableStart, flags, charCodeFormat=65001, huffmanKB=0xFF):
    # HH I QQQQ I I B 14s B = 64
    return struct.pack("HHIQQQQIIB14sB",
        DXA_HEAD,
        DXA_VER,
        headSize,
        dataStart,
        fileNameTableStart,
        fileTableStart,
        directoryTableStart,
        charCodeFormat,
        flags,
        huffmanKB,
        b"\x00"*14,
        0)

def create_wolf_archive(path: str, files: dict):
    """
    files: dict name->bytes, name مثل "Game.dat" أو "Data/BasicData.dat"
    يُنشئ .wolf بسيط.
    """
    # Normalize names to use / and ensure not empty
    norm = {}
    for k,v in files.items():
        nk = k.replace("\\","/").lstrip("/")
        norm[nk]=v
    names = sorted(norm.keys())
    # Build name table: null-terminated bytes (utf-8)
    name_table = bytearray()
    name_offsets = {}
    for n in names:
        off = len(name_table)
        name_offsets[n]=off
        name_table.extend(n.encode("utf-8")+b"\x00")
    name_table_size = len(name_table)
    # File table: 72 bytes per file
    file_table = bytearray()
    # data section
    data_start = 64
    cur_data = 0
    data_bytes = bytearray()
    for n in names:
        d = norm[n]
        data_bytes.extend(d)
    total_data = len(data_bytes)
    fileNameTableStart = data_start + total_data
    # Build file table entries
    # For each file: nameAddress, attributes, time(3 Q), dataAddress, dataSize, pressDataSize, huffPressDataSize
    # attributes: 0 for file (not directory), 0x20 = FILE_ATTRIBUTE_ARCHIVE maybe? But for file, use 0
    # For root directory handling, fileHeadAddress =0, fileHeadNum = count
    for n in names:
        d = norm[n]
        nameAddr = name_offsets[n]
        dataAddr = cur_data  # relative to dataStartAddress
        cur_data += len(d)
        entry = struct.pack("QQQQQQQQQ",
            nameAddr,  # nameAddress (relative to fileNameTableStart)
            0,  # attributes
            0,0,0,  # time
            dataAddr,
            len(d),
            0xFFFFFFFFFFFFFFFF,  # pressDataSize = not compressed
            0xFFFFFFFFFFFFFFFF,  # huffPressDataSize = not compressed
        )
        file_table.extend(entry)
    file_table_size = len(file_table)
    # Directory table: single root directory
    # DARC_DIRECTORY: directoryAddress, parentDirectoryAddress, fileHeadNum, fileHeadAddress
    # for root: directoryAddress = 0xFFFFFFFFFFFFFFFF, parent = 0xFFFFFFFFFFFFFFFF, fileHeadNum = count, fileHeadAddress =0
    dir_table = struct.pack("QQQQ",
        0xFFFFFFFFFFFFFFFF,
        0xFFFFFFFFFFFFFFFF,
        len(names),
        0
    )
    dir_table_size = len(dir_table)
    headSize = name_table_size + file_table_size + dir_table_size
    fileTableStart = name_table_size
    directoryTableStart = name_table_size + file_table_size
    head = _pack_head(headSize, data_start, fileNameTableStart, fileTableStart, directoryTableStart,
                      DXA_FLAG_NO_KEY | DXA_FLAG_NO_HEAD_PRESS, charCodeFormat=65001, huffmanKB=0xFF)
    with open(path,"wb") as out:
        out.write(head)
        out.write(data_bytes)
        out.write(name_table)
        out.write(file_table)
        out.write(dir_table)

if __name__=="__main__":
    create_wolf_archive("/tmp/test.wolf", {"hello.txt": b"hello world", "Data/Game.dat": b"game data"})
    print("created /tmp/test.wolf",__import__("os").path.getsize("/tmp/test.wolf"))

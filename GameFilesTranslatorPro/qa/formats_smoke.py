#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
فحص صيغ الملفات — دورة كاملة على كل امتداد يدعمه البرنامج.

    python -m qa.formats_smoke            # الجدول الكامل
    python -m qa.formats_smoke --quiet    # الملخّص فقط
    python -m qa.formats_smoke --ext .srt # امتداد واحد

لكل امتداد يُنشأ ملف عيّنة صالح في مجلد اسمه عربي، ثم:
    تحميل ← وضع ترجمة عربية ← حفظ ← إعادة تحميل ← التحقّق من بقاء النص
وللصيغ الثنائية (pak/locres/uasset/msbt/bundle…) لا يمكن تصنيع عيّنة صالحة،
فيُفحص بدلاً من ذلك أن **الملف التالف يُرفض برسالة عربية واضحة** لا بانهيار —
وهذا ما يراه المستخدم فعلاً عند فتح ملف تالف أو مشفّر.

الرمز العائد 1 عند أي فشل — صالح للـ CI قبل بناء الـ EXE.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GTP_PORTABLE", "1")

AR = "ابدأ اللعبة"

#: امتداد ← (اسم الملف، المحتوى، الترميز). العيّنات نصية صالحة للصيغة نفسها.
SAMPLES = {
    ".txt": ("a.txt", "Start Game\r\nQuit\r\n", "utf-8"),
    ".csv": ("a.csv", "id,text\r\n1,Start Game\r\n", "utf-8"),
    ".tsv": ("a.tsv", "id\ttext\r\n1\tStart Game\r\n", "utf-8"),
    ".json": ("a.json", '{"menu":{"start":"Start Game"}}', "utf-8"),
    ".jsonl": ("a.jsonl", '{"text":"Start Game"}\n', "utf-8"),
    ".ndjson": ("a.ndjson", '{"text":"Start Game"}\n', "utf-8"),
    ".ini": ("a.ini", "[Menu]\r\nstart=Start Game\r\n", "utf-8"),
    ".cfg": ("a.cfg", "[Menu]\r\nstart=Start Game\r\n", "utf-8"),
    ".properties": ("a.properties", "menu.start=Start Game\r\n", "utf-8"),
    ".lang": ("a.lang", "start=Start Game\r\n", "utf-8"),
    ".srt": ("a.srt", "1\r\n00:00:01,000 --> 00:00:02,000\r\nStart Game\r\n", "utf-8"),
    ".vtt": ("a.vtt", "WEBVTT\r\n\r\n00:00:01.000 --> 00:00:02.000\r\nStart Game\r\n", "utf-8"),
    ".ass": ("a.ass", "[Script Info]\r\nTitle: t\r\n\r\n[Events]\r\n"
                       "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\r\n"
                       "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Start Game\r\n", "utf-8"),
    ".ssa": ("a.ssa", "[Script Info]\r\nTitle: t\r\n\r\n[Events]\r\n"
                      "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\r\n"
                      "Dialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Start Game\r\n", "utf-8"),
    ".po": ("a.po", 'msgid ""\r\nmsgstr ""\r\n"Content-Type: text/plain; charset=UTF-8\\n"\r\n\r\n'
                    'msgid "Start Game"\r\nmsgstr ""\r\n', "utf-8"),
    ".pot": ("a.pot", 'msgid ""\r\nmsgstr ""\r\n"Content-Type: text/plain; charset=UTF-8\\n"\r\n\r\n'
                      'msgid "Start Game"\r\nmsgstr ""\r\n', "utf-8"),
    ".xml": ("a.xml", '<?xml version="1.0" encoding="utf-8"?>\r\n<r><s id="1">Start Game</s></r>\r\n', "utf-8"),
    ".resx": ("a.resx", '<?xml version="1.0" encoding="utf-8"?>\r\n<root>\r\n'
                        '<data name="k1" xml:space="preserve"><value>Start Game</value></data>\r\n</root>\r\n', "utf-8"),
    ".resw": ("a.resw", '<?xml version="1.0" encoding="utf-8"?>\r\n<root>\r\n'
                        '<data name="k1" xml:space="preserve"><value>Start Game</value></data>\r\n</root>\r\n', "utf-8"),
    ".xlf": ("a.xlf", '<?xml version="1.0" encoding="utf-8"?>\r\n<xliff version="1.2"><file source-language="en">'
                      '<body><trans-unit id="1"><source>Start Game</source><target/></trans-unit></body>'
                      '</file></xliff>\r\n', "utf-8"),
    ".xliff": ("a.xliff", '<?xml version="1.0" encoding="utf-8"?>\r\n<xliff version="1.2"><file source-language="en">'
                          '<body><trans-unit id="1"><source>Start Game</source><target/></trans-unit></body>'
                          '</file></xliff>\r\n', "utf-8"),
    ".yaml": ("a.yaml", "menu:\n  start: Start Game\n", "utf-8"),
    ".yml": ("a.yml", "menu:\n  start: Start Game\n", "utf-8"),
    ".lua": ("a.lua", 'return { menu = { start = "Start Game" } }\n', "utf-8"),
    ".rpy": ("a.rpy", 'translate en start_1:\n    "Start Game"\n', "utf-8"),
    ".sui": ("a.sui", '#+ note\r\n\r\n\tkey[]: "engine_t"\r\n\tval[]: "Start Game" #+ hint\r\n\r\n'
                      '\tkey[]: "usa.mbd"\r\n\tval[]: "California" # DONTLOCALIZE\r\n', "utf-8"),
    ".strings": ("a.strings", '"start" = "Start Game";\r\n', "utf-8"),
    ".vdf": ("a.vdf", '"lang"\r\n{\r\n\t"Language" "English"\r\n\t"Tokens"\r\n\t{\r\n'
                      '\t\t"start" "Start Game"\r\n\t}\r\n}\r\n', "utf-8"),
    ".fxml": ("a.fxml", '<?xml version="1.0" encoding="utf-8"?>\r\n<r><s>Start Game</s></r>\r\n', "utf-8"),
    ".mxml": ("a.mxml", '<?xml version="1.0" encoding="utf-8"?>\r\n<r><s>Start Game</s></r>\r\n', "utf-8"),
    ".exml": ("a.exml", '<?xml version="1.0" encoding="utf-8"?>\r\n<Data>\r\n'
                        '  <Property name="Table" value="TkLocalisationEntry" _id="KEY1">\r\n'
                        '    <Property name="Id" value="KEY1" />\r\n'
                        '    <Property name="English" value="Start Game" />\r\n'
                        '    <Property name="French" value="" />\r\n'
                        '  </Property>\r\n</Data>\r\n', "utf-8"),
    ".tscn": ("a.tscn", '[gd_scene format=3]\r\n\r\n[node name="A" type="Node"]\r\ntext = "Start Game"\r\n', "utf-8"),
    ".tres": ("a.tres", '[gd_resource type="Resource"]\r\n\r\n[resource]\r\ntext = "Start Game"\r\n', "utf-8"),
}

_XML_EXTS = (".xml", ".resx", ".resw", ".xlf", ".xliff", ".fxml", ".mxml", ".exml")


def _roundtrip(ext: str, base: str):
    from file_handlers import handler_for_ext
    name, content, enc = SAMPLES[ext]
    path = os.path.join(base, name)
    with open(path, "w", encoding=enc, newline="") as f:
        f.write(content)
    h = handler_for_ext(ext)
    entries = h.load(path)
    if not entries:
        return "LOAD_0"
    entries[0]["translated"] = AR
    entries[0]["is_modified"] = True
    h.save(path, entries, getattr(h, "encoding", enc) or enc)
    raw = open(path, "rb").read()
    back = raw.decode(getattr(h, "encoding", "utf-8") or "utf-8", errors="replace")
    if AR not in back:
        return "NOT_SAVED"
    if not handler_for_ext(ext).load(path):
        return "RELOAD_FAIL"
    if ext.endswith(".json"):
        json.loads(back.lstrip("\ufeff"))
    if ext in _XML_EXTS:
        import xml.etree.ElementTree as ET
        ET.fromstring(back.lstrip("\ufeff"))
    if b"\r\n" in content.encode(enc) and b"\r\n" not in raw:
        return "CRLF_LOST"
    return "OK"


def _rejects_garbage(ext: str, base: str):
    """ملف تالف: يجب أن يُرفض برسالة مفهومة. الرسالة نفسها دليل النجاح."""
    from file_handlers import handler_for_ext
    path = os.path.join(base, "junk" + ext)
    with open(path, "wb") as f:
        f.write(b"\x00\xff\xde\xad not a real file \x00" * 6)
    try:
        entries = handler_for_ext(ext).load(path) or []
    except Exception as exc:
        msg = str(exc).strip()
        # رسالة عربية واضحة = نجاح؛ تتبّع مكدّس أو رسالة إنجليزية خام = فشل
        if len(msg) < 3 or any(ch in msg for ch in "أإآبتثجحخدذرزسشصضطظعغفقكلمنهوي"):
            return "REJECTED"
        return "BAD_MSG: " + msg[:60]
    # قُبل الملف بلا استثناء: مقبول إن لم يُنتج صفوفاً (الواجهة تشرح «لا نصوص»)،
    # ومشكلة إن أنتج صفوفاً من بايتات عشوائية تُعرض للمستخدم وتُرسل للترجمة.
    if entries:
        return "GARBAGE_ROWS: %d" % len(entries)
    return "REJECTED_EMPTY"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="formats_smoke")
    p.add_argument("--quiet", "-q", action="store_true")
    p.add_argument("--ext", help="امتداد واحد فقط")
    args = p.parse_args(argv)

    from file_handlers import supported_extensions
    exts = sorted(supported_extensions())
    if args.ext:
        exts = [args.ext if args.ext.startswith(".") else "." + args.ext]

    base = os.path.join(tempfile.gettempdir(), "gtp فحص الصيغ")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base, exist_ok=True)

    rows, bad = [], []
    for ext in exts:
        if ext in SAMPLES:
            try:
                res = _roundtrip(ext, base)
            except Exception as exc:
                res = "ERR %s: %s" % (type(exc).__name__, str(exc)[:60])
            kind = "round-trip"
        else:
            res = _rejects_garbage(ext, base)
            kind = "rejects-bad"
        rows.append((ext, kind, res))
        ok = res in ("OK", "REJECTED", "REJECTED_EMPTY")
        if not ok:
            bad.append((ext, res))

    if not args.quiet:
        print("\n  فحص الصيغ\n  " + "─" * 62)
        print("  %-12s %-13s %s" % ("EXT", "TYPE", "RESULT"))
        for ext, kind, res in rows:
            mark = "✔" if res in ("OK", "REJECTED", "REJECTED_EMPTY") else "✘"
            print("  %s %-10s %-13s %s" % (mark, ext, kind, res))

    rt = sum(1 for r in rows if r[1] == "round-trip")
    print("\n  %d امتداداً — %d دورة كاملة، %d رفض تالف — فشل: %d%s\n" % (
        len(rows), rt, len(rows) - rt, len(bad),
        "" if not bad else " (" + ", ".join(b[0] for b in bad) + ")"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

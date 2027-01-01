#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عامل الترجمة المحلية — عملية فرعية تُكلّم البرنامج بـ JSON على stdin/stdout.

البروتوكول (سطر JSON لكل طلب، سطر JSON لكل رد):
    → {"t":"ping"}
    ← {"t":"pong","model":"nllb-600m","device":"cpu","compute":"int8"}
    → {"t":"translate","src":"eng_Latn","tgt":"arb_Arab","lines":["...",...]}
    ← {"t":"ok","lines":["...",...],"secs":0.42,"n":12}
    ← {"t":"error","error":"رسالة عربية"}

قواعد صارمة:
  • **لا شيء يُكتب على stdout** غير أسطر JSON (أي طباعة بريئة تُفسد القناة).
    كل التشخيص إلى stderr.
  • لا يُستورد ctranslate2 إلا عند أول طلب ترجمة، فحين لا يكون مثبّتاً يظل
    العامل قادراً على الردّ برسالة عربية مفهومة بدل الانهيار.
  • الإيقاف بطلب {"t":"quit"} أو بإغلاق stdin (الأب مات ⇒ العامل يموت).
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from typing import List, Optional

#: رموز NLLB لبعض اللغات الشائعة (FLORES-200). غير المذكور يُرسَل كما هو.
NLLB_CODES = {
    "en": "eng_Latn", "eng": "eng_Latn", "english": "eng_Latn",
    "ar": "arb_Arab", "ara": "arb_Arab", "arabic": "arb_Arab",
    "fr": "fra_Latn", "french": "fra_Latn",
    "de": "deu_Latn", "german": "deu_Latn",
    "es": "spa_Latn", "spanish": "spa_Latn",
    "it": "ita_Latn", "pt": "por_Latn", "ru": "rus_Cyrl", "tr": "tur_Latn",
    "ja": "jpn_Jpan", "ko": "kor_Hang", "zh": "zho_Hans", "hi": "hin_Deva",
    "fa": "pes_Arab", "ur": "urd_Arab", "id": "ind_Latn", "pl": "pol_Latn",
    "nl": "nld_Latn", "uk": "ukr_Cyrl", "sv": "swe_Latn", "he": "heb_Hebr",
}


def flores(code: str, default: str = "") -> str:
    c = (code or "").strip()
    if not c:
        return default
    low = c.lower().replace("-", "_")
    if low in NLLB_CODES:
        return NLLB_CODES[low]
    if "_" in c and c[0].islower():          # يبدو رمز FLORES أصلاً
        return c
    return default or c


def _force_utf8() -> None:
    """ترميز الأنبوب على ويندوز ليس UTF-8 ⇒ العربية تفشل. نُجبره مبكراً."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                            # noqa: BLE001, S110 — أفضل مجهود: ترميز الأنبوب
            pass


def _log(msg: str) -> None:
    try:
        sys.stderr.write(str(msg) + "\n")
        sys.stderr.flush()
    except Exception:                                # noqa: S110 — سجل العامل لا يُسقط العملية إن كان الأنبوب مغلقاً
        pass


class Engine:
    """يحمل النموذج في الذاكرة ويعيد استعماله بين الطلبات.

    يدعم نوعين من الحزم بمنطق واحد:
      • "nllb"  — tokenizer.json + بادئة اللغة الهدف (‏arb_Arab‎).
      • "argos" — SentencePiece + مجلد model/ وبلا بادئة لغة.
    """

    def __init__(self, model_path: str, flavor: str = "nllb"):
        self.model_path = model_path
        self.flavor = (flavor or "nllb").strip().lower()
        self._sp = None
        self._tr = None
        self._tok = None
        self._id2t = None
        self._t2id = None
        self._loaded_at = 0.0

    def load(self):
        import ctranslate2
        if self.flavor == "argos":
            self._load_argos(ctranslate2)
            return
        from tokenizers import Tokenizer

        path = self.model_path
        tok_file = os.path.join(path, "tokenizer.json")
        if not os.path.isfile(tok_file):
            raise RuntimeError("ملف المُرمِّز (tokenizer.json) غير موجود في " + path)
        if not os.path.isfile(os.path.join(path, "model.bin")):
            raise RuntimeError("ملف النموذج (model.bin) غير موجود في " + path)

        threads = max(1, min(8, (os.cpu_count() or 2)))
        self._tr = ctranslate2.Translator(path, device="cpu", compute_type="int8",
                                          inter_threads=1, intra_threads=threads)
        self._tok = Tokenizer.from_file(tok_file)
        self._t2id = self._tok.get_vocab()
        self._id2t = {i: t for t, i in self._t2id.items()}
        self._loaded_at = time.time()
        _log("model loaded (%s threads)" % threads)

    def _load_argos(self, ctranslate2) -> None:
        """حزمة Argos: sentencepiece.model + model/model.bin (بلا بادئة لغة)."""
        import sentencepiece
        base = self.model_path
        spm_file = os.path.join(base, "sentencepiece.model")
        model_bin = os.path.join(base, "model", "model.bin")
        if not os.path.isfile(spm_file):
            raise RuntimeError("ملف المُرمِّز (sentencepiece.model) غير موجود في " + base)
        if not os.path.isfile(model_bin):
            raise RuntimeError("ملف النموذج (model/model.bin) غير موجود في " + base)
        threads = max(1, min(8, (os.cpu_count() or 2)))
        self._tr = ctranslate2.Translator(os.path.join(base, "model"), device="cpu",
                                          compute_type="int8", inter_threads=1,
                                          intra_threads=threads)
        self._sp = sentencepiece.SentencePieceProcessor(model_file=spm_file)
        self._loaded_at = time.time()
        _log("argos model loaded (%s threads)" % threads)

    def _translate_argos(self, lines: List[str], beam: int, max_batch: int) -> List[str]:
        toks = [self._sp.encode(line, out_type=str) for line in lines]
        empty = [not t for t in toks]
        real = [t for t, e in zip(toks, empty) if not e]
        if not real:
            return list(lines)
        res = self._tr.translate_batch(real, beam_size=int(beam or 1),
                                       max_batch_size=int(max_batch or 32))
        it = iter(res)
        out: List[str] = []
        for line, is_empty in zip(lines, empty):
            if is_empty:
                out.append(line)
                continue
            r = next(it)
            out.append(self._sp.decode(r.hypotheses[0]).strip() or line)
        return out

    def translate(self, lines: List[str], src: str, tgt: str,
                  beam: int = 1, max_batch: int = 32) -> List[str]:
        if self._tr is None:
            self.load()
        if self.flavor == "argos":
            return self._translate_argos(lines, beam, max_batch)
        if not lines:
            return []
        src_code = flores(src, "eng_Latn")
        tgt_code = flores(tgt, "arb_Arab")

        toks = []
        for line in lines:
            self._tok.src_lang = src_code
            ids = self._tok.encode(line).ids
            toks.append([self._id2t[i] for i in ids if i in self._id2t])

        # سطر فارغ لا معنى لتمريره (ويُربك المحاذاة) — نمرّره ثم نعيده كما هو
        empty_flags = [not t for t in toks]
        real = [t for t, e in zip(toks, empty_flags) if not e]
        if not real:
            return list(lines)

        results = self._tr.translate_batch(
            real, target_prefix=[[tgt_code]] * len(real),
            beam_size=int(beam or 1), max_batch_size=int(max_batch or 32))

        out_iter = iter(results)
        out: List[str] = []
        for line, is_empty in zip(lines, empty_flags):
            if is_empty:
                out.append(line)
                continue
            r = next(out_iter)
            seq = r.hypotheses[0]
            # حذف رمز اللغة الهدف الذي فرضناه كبادئة
            if seq and seq[0] == tgt_code:
                seq = seq[1:]
            ids = [self._t2id[t] for t in seq if t in self._t2id]
            out.append(self._tok.decode(ids).strip() or line)
        return out


def main(argv: Optional[List[str]] = None) -> int:
    _force_utf8()
    argv = list(sys.argv[1:] if argv is None else argv)
    model_path = ""
    model_id = ""
    flavor = "nllb"
    for i, a in enumerate(argv):
        if a == "--model-path" and i + 1 < len(argv):
            model_path = argv[i + 1]
        elif a == "--model-id" and i + 1 < len(argv):
            model_id = argv[i + 1]
        elif a == "--flavor" and i + 1 < len(argv):
            flavor = argv[i + 1]
    if not model_path:
        print(json.dumps({"t": "error", "error": "لم يُحدَّد مسار النموذج (--model-path)."},
                         ensure_ascii=False), flush=True)
        return 2

    engine = Engine(model_path, flavor)
    out = sys.stdout
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            out.write(json.dumps({"t": "error", "error": "طلب غير مفهوم (JSON تالف)."},
                                 ensure_ascii=False) + "\n")
            out.flush()
            continue

        kind = msg.get("t")
        if kind == "quit":
            break
        if kind == "ping":
            out.write(json.dumps({"t": "pong", "model": model_id or model_path,
                                  "flavor": engine.flavor,
                                  "device": "cpu", "compute": "int8"}, ensure_ascii=False) + "\n")
            out.flush()
            continue
        if kind != "translate":
            out.write(json.dumps({"t": "error", "error": "نوع طلب غير مدعوم: {}".format(kind)},
                                 ensure_ascii=False) + "\n")
            out.flush()
            continue

        lines = msg.get("lines") or []
        if not isinstance(lines, list):
            out.write(json.dumps({"t": "error", "error": "الحقل lines يجب أن يكون قائمة."},
                                 ensure_ascii=False) + "\n")
            out.flush()
            continue
        t0 = time.time()
        try:
            res = engine.translate([str(x) for x in lines],
                                   msg.get("src", "eng_Latn"), msg.get("tgt", "arb_Arab"),
                                   beam=msg.get("beam", 1), max_batch=msg.get("max_batch", 32))
            out.write(json.dumps({"t": "ok", "lines": res, "n": len(res),
                                  "secs": round(time.time() - t0, 3)}, ensure_ascii=False) + "\n")
        except MemoryError:
            out.write(json.dumps({"t": "error",
                                  "error": "نفدت الذاكرة أثناء الترجمة. جرّب نموذج 600M أو أغلق برامج أخرى."},
                                 ensure_ascii=False) + "\n")
        except Exception as exc:                       # noqa: BLE001
            _log(traceback.format_exc())
            out.write(json.dumps({"t": "error", "error": "فشل الترجمة المحلية: {}".format(exc)},
                                 ensure_ascii=False) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":                             # pragma: no cover
    raise SystemExit(main())

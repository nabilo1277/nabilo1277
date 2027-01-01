#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عدسة اللعبة — OCR لالتقاط النصوص التي **ليست في ملفاتك**.

المشكلة التي يحلّها
===================
نصف شكاوى «بقيت إنجليزية داخل اللعبة» سببها نصوص **لا وجود لها في الملفات**:
مرسومة في صور/أطالس، أو مولَّدة في وقت التشغيل، أو في ملف لم يُفتح.
العدسة تلتقط صورة الشاشة، تقرأ نصوصها، ثم تُقارنها بسلاسل مشروعك وتقول:
«هذه الـ7 نصوص موجودة في ملفاتك» · «هذه الـ3 ليست فيه».

الطبقات
=======
  prepare_image()   تحضير الصورة (رمادي + تكبير) لأن OCR يعمل أفضل على نص أكبر.
  TesseractEngine   محرّك Tesseract عبر سطر الأوامر (بلا اعتماد على حزمة بايثون).
  parse_tsv()       تحويل مخرَج tesseract --format tsv إلى أسطر مع مربّعات وثقة.
  normalize_text()  تطبيع للمقارنة (تشكيل، همزات، علامات، مسافات).
  match_texts()     مطابقة دقيقة ثم تقريبية بفهرس كلمات (لا O(n×m) على 150 ألف سطر).
  lens()            خط الأنبوب كاملاً: صورة → أسطر → تصنيف.

لا يعتمد على Qt إلا في دوال الصور (استيراد مؤجّل) — فيمكن استخدامه من سطر الأوامر.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple

# ── ثوابت التصنيف ────────────────────────────────────────────────────
IN_FILE = "in_file"        # مطابق تماماً لسطر في الملفات (أصل أو ترجمة)
NEAR = "near"              # قريب من سطر في الملفات (تشابه ≥ العتبة) ⇒ غالباً نفس النص
MISSING = "missing"        # لا نظير له ⇒ نصّ خارج ملفاتك (صورة/أطلس/مولَّد)
SKIPPED = "skipped"        # سطر قصير جداً أو أرقام/رموز فقط — لا يُحكم عليه

STATUS_LABELS = {
    IN_FILE: "في الملفات",
    NEAR: "قريب من سطر",
    MISSING: "خارج الملفات",
    SKIPPED: "متجاهَل",
}

STATUS_COLORS = {
    IN_FILE: "#34d399",
    NEAR: "#fbbf24",
    MISSING: "#f87171",
    SKIPPED: "#7b869c",
}

DEFAULT_THRESHOLD = 0.86
MIN_CHARS = 3                   # أقل من 3 محارف: لا حكم (أزرار «OK» وأرقام)


# ══════════════════════════════════════════════════════════════════
#  نموذج البيانات
# ══════════════════════════════════════════════════════════════════

@dataclass
class OcrLine:
    text: str
    conf: float = 0.0
    box: Tuple[int, int, int, int] = (0, 0, 0, 0)      # x, y, w, h

    @property
    def cx(self) -> float:
        return self.box[0] + self.box[2] / 2

    @property
    def cy(self) -> float:
        return self.box[1] + self.box[3] / 2


@dataclass
class LensHit:
    line: OcrLine
    status: str
    score: float = 0.0
    entry_idx: Optional[int] = None
    best_text: str = ""            # نص السطر المطابق في الملفات
    best_kind: str = ""            # "source" | "target"

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)


@dataclass
class LensReport:
    hits: List[LensHit] = field(default_factory=list)
    engine: str = ""
    image_size: Tuple[int, int] = (0, 0)
    entries_compared: int = 0
    threshold: float = DEFAULT_THRESHOLD
    prep_scale: float = 1.0        # التكبير المطبَّق قبل OCR: مربّعات الأسطر مقاييسه

    def count(self, status: str) -> int:
        return sum(1 for h in self.hits if h.status == status)

    @property
    def missing(self) -> List[LensHit]:
        return [h for h in self.hits if h.status == MISSING]

    @property
    def found(self) -> List[LensHit]:
        return [h for h in self.hits if h.status == IN_FILE]

    @property
    def near(self) -> List[LensHit]:
        return [h for h in self.hits if h.status == NEAR]

    def summary(self) -> str:
        return (
            f"قرأت {len(self.hits)} سطراً: {len(self.found)} في الملفات · "
            f"{len(self.near)} قريب · {len(self.missing)} خارج الملفات"
        )


# ══════════════════════════════════════════════════════════════════
#  محرّكات OCR
# ══════════════════════════════════════════════════════════════════

class OcrError(RuntimeError):
    """تعذّر تشغيل محرّك OCR — رسالة صريحة للمستخدم، لا انهيار."""


# ── مسارات التثبيت الشائعة (ويندوز لا يضيف tesseract إلى PATH) ──────
_WIN_DIRS = (
    r"C:\Program Files\Tesseract-OCR",
    r"C:\Program Files (x86)\Tesseract-OCR",
    r"C:\Tesseract-OCR",
)
_WIN_SUBDIRS = (
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Tesseract-OCR"),
    os.path.join(os.environ.get("PROGRAMFILES", ""), "Tesseract-OCR"),
)
_WIN_GLOBS = (
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                 "UB-Mannheim.TesseractOCR*", "**", "tesseract.exe"),
)


def candidate_paths() -> List[str]:
    """كل مكان محتمل لـ tesseract.exe — للبحث التلقائي على ويندوز."""
    out: List[str] = []
    env = os.environ.get("TESSERACT_CMD") or os.environ.get("TESSERACT_PATH")
    if env:
        out.append(env)
    for d in _WIN_DIRS + tuple(_WIN_SUBDIRS):
        if d:
            out.append(os.path.join(d, "tesseract.exe"))
    import glob
    for pat in _WIN_GLOBS:
        try:
            out.extend(glob.glob(pat, recursive=True))
        except Exception:
            _swallowed()
    # لينكس/ماك: PATH يكفي، ونضيف المسار المعتاد احتياطاً
    out += ["/usr/bin/tesseract", "/usr/local/bin/tesseract", "/opt/homebrew/bin/tesseract"]
    return out


def find_tesseract(explicit: str = "") -> str:
    """مسار tesseract التنفيذي: الصريح أولاً ثم PATH ثم مسارات التثبيت الشائعة."""
    if explicit and (os.path.isfile(explicit)):
        return explicit
    onpath = shutil.which("tesseract")
    if onpath:
        return onpath
    for c in candidate_paths():
        if c and os.path.isfile(c):
            return c
    return ""


def install_hint() -> str:
    """أمر التثبيت المناسب لنظام المستخدم."""
    if sys.platform.startswith("win"):
        return "winget install UB-Mannheim.TesseractOCR"
    if sys.platform == "darwin":
        return "brew install tesseract tesseract-lang"
    return "sudo apt install tesseract-ocr tesseract-ocr-ara"


class TesseractEngine:
    """Tesseract عبر سطر الأوامر — لا يحتاج حزمة بايثون إضافية.

    نبني المخرَج بصيغة TSV لأنها الوحيدة التي تعطي مربّع كل كلمة وثقتها،
    فنستطيع رسم الإطار على الصورة وترتيب الأسطر من أعلى إلى أسفل.
    """

    name = "Tesseract"

    def __init__(self, binary: str = "", langs: str = "eng+ara", psm: int = 3,
                 min_conf: float = 40.0, timeout: int = 90):
        # psm=3 (تلقائي) لا 6 (كتلة موحّدة): على لقطات الألعاب كان 6 يقرأ ضجيجاً
        # ويتجاهل نص الحوار، وزمنه 4× أطول (قياس على لقطة لعبة حقيقية).
        self.binary = binary or find_tesseract() or ""
        self.langs = langs
        self.psm = psm
        self.min_conf = min_conf
        self.timeout = timeout

    # ── التوفّر ──
    def available(self) -> bool:
        b = self.binary or "tesseract"
        if os.path.sep in b:
            return os.path.isfile(b) and os.access(b, os.X_OK)
        return bool(shutil.which(b))

    def version(self) -> str:
        if not self.available():
            return ""
        try:
            out = subprocess.run([self.binary, "--version"], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=20)
            return (out.stdout or out.stderr).splitlines()[0].strip()
        except Exception:
            _swallowed()
            return ""

    def languages(self) -> List[str]:
        if not self.available():
            return []
        try:
            out = subprocess.run([self.binary, "--list-langs"], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=20)
            txt = (out.stdout or "") + (out.stderr or "")
            return [l.strip() for l in txt.splitlines()[1:] if l.strip()]
        except Exception:
            _swallowed()
            return []

    def _engine_langs(self) -> List[str]:
        # كاش: كل استدعاء = عملية فرعية
        if hasattr(self, "_langs_cache"):
            return self._langs_cache
        langs = self.languages()
        self._langs_cache = [l.lower() for l in (langs or [])]
        return self._langs_cache

    def usable_langs(self) -> tuple[str, List[str]]:
        have = self._engine_langs()
        asked = [l.strip() for l in str(self.langs).split("+") if l.strip()]
        usable = [l for l in asked if l.lower() in have]
        missing = [l for l in asked if l.lower() not in have]
        return "+".join(usable), missing

    # ── التشغيل ──
    def recognize(self, image) -> List[OcrLine]:
        """image: QImage (أو مسار ملف)."""
        if not self.available():
            raise OcrError("محرّك Tesseract غير مثبّت على هذا الجهاز.")
        # usable_langs مع كاش وتحذير مرة واحدة — يصلح العدسة الحية كل إطار
        langs, missing = self.usable_langs()
        if missing:
            # تحذير مرة واحدة لكل محرّك (لا يغرق السجل)
            if not getattr(self, "_warned_missing", False):
                import sys as _sys
                print(f"[OCR] تحذير: لغات غير مثبّتة تُجاهلت: {', '.join(missing)}", file=_sys.stderr)
                self._warned_missing = True
        if not langs:
            raise OcrError(f"لا توجد حزمة لغة صالحة — المطلوب: {self.langs} والمتاح: {', '.join(self.languages() or [])}")
        path, cleanup = _image_to_temp_png(image)
        try:
            cmd = [self.binary, path, "stdout", "-l", langs,
                   "--psm", str(self.psm), "tsv"]
            proc = subprocess.run(
                cmd, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout,
            )
            if proc.returncode != 0:
                raise OcrError(f"فشل Tesseract: {(proc.stderr or '').strip()[:200]}")
            return parse_tsv(proc.stdout, min_conf=self.min_conf)
        finally:
            if cleanup:
                try:
                    os.unlink(path)
                except OSError:
                    pass


def _image_to_temp_png(image) -> Tuple[str, bool]:
    """QImage/QPixmap → ملف PNG مؤقت. يُعيد (المسار، هل نحذفه)."""
    if isinstance(image, str):
        return image, False
    from PySide6.QtCore import QBuffer, QByteArray          # استيراد مؤجّل

    fmt = "PNG"
    if hasattr(image, "toImage"):
        image = image.toImage()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QBuffer.WriteOnly)
    ok = image.save(buf, fmt)
    buf.close()
    if not ok:
        raise OcrError("تعذّر تحويل الصورة إلى PNG.")
    fd, path = tempfile.mkstemp(suffix=".png", prefix="lens_")
    with os.fdopen(fd, "wb") as f:
        f.write(bytes(ba.data()))
    return path, True


# ── محرّك بديل إن توفّرت pytesseract ────────────────────────────────
class PyTesseractEngine(TesseractEngine):
    name = "pytesseract"

    def available(self) -> bool:
        try:
            import pytesseract  # noqa: F401
            return True
        except Exception:
            _swallowed()
            return False

    def recognize(self, image) -> List[OcrLine]:
        try:
            import pytesseract
        except Exception as exc:                             # pragma: no cover
            raise OcrError(f"pytesseract غير متاح: {exc}")
        path, cleanup = _image_to_temp_png(image)
        try:
            try:
                tsv = pytesseract.image_to_data(path, lang=self.langs,
                                                config=f"--psm {self.psm}", output_type="tsv")
            except Exception as exc:
                raise OcrError(f"فشل pytesseract: {exc}")
            return parse_tsv(tsv if isinstance(tsv, str) else str(tsv), min_conf=self.min_conf)
        finally:
            if cleanup:
                try:
                    os.unlink(path)
                except OSError:
                    pass


AR_LANGS = ("ara", "ar")
EN_LANGS = ("eng", "en")


def language_warning(engine: "TesseractEngine", need_ar: bool = True) -> str:
    """تحذير إن كانت حزمة اللغة العربية غير مثبّتة (Tesseract يقرأ العربية بلا حزمة)."""
    if engine is None or not getattr(engine, "available", lambda: False)():
        return ""
    try:
        have = [l.lower() for l in (engine.languages() or [])]
    except Exception:
        _swallowed()
        return ""                      # محرّك لا يصرّح بلغاته (pytesseract/بديل) ⇒ لا تحذير
    asked = [l.lower() for l in str(getattr(engine, "langs", "")).split("+") if l]
    missing = [l for l in asked if l not in have]
    if not missing:
        return ""
    if need_ar and any(l in AR_LANGS for l in missing):
        return ("حزمة اللغة العربية (ara) غير مثبّتة: سيُقرأ النص العربي ضعيفاً. "
                "ثبّتها مع المحرّك: tesseract-ocr-ara (لينكس) أو أعد التثبيت مع Arabic.")
    return f"لغات ناقصة في المحرّك: {', '.join(missing)}"


def find_engine(prefer: str = "", binary: str = "") -> Optional[TesseractEngine]:
    """أفضل محرّك متاح على الجهاز، أو None. `binary` مسار محفوظ في الإعدادات."""
    engines = [TesseractEngine(binary=binary), PyTesseractEngine()]
    if prefer:
        engines.sort(key=lambda e: 0 if e.name.lower() == prefer.lower() else 1)
    for e in engines:
        if e.available():
            return e
    return None


# ══════════════════════════════════════════════════════════════════
#  تحليل مخرَج TSV
# ══════════════════════════════════════════════════════════════════

_TSV_COLS = ("level", "page_num", "block_num", "par_num", "line_num", "word_num",
             "left", "top", "width", "height", "conf", "text")


def parse_tsv(tsv: str, min_conf: float = 40.0) -> List[OcrLine]:
    """يجمع كلمات Tesseract في أسطر (block/par/line) ويحسب مربّع السطر.

    الصفوف التي مستوى 5 (كلمة) فقط تُقرأ؛ ما دون ذلك (صفحة/كتلة/سطر) بلا نص.
    """
    if not tsv:
        return []
    lines = [l for l in tsv.splitlines() if l.strip()]
    if not lines:
        return []
    header = [h.strip() for h in lines[0].split("\t")]
    # الأعمدة القياسية معروفة الترتيب عند Tesseract؛ نستعمل الاسم إن وُجد وإلا الموضع
    idx = {name: (header.index(name) if name in header else i)
           for i, name in enumerate(_TSV_COLS)}
    if idx["text"] < 0 or idx["level"] < 0:
        return []

    groups: dict = {}
    for row in lines[1:]:
        cells = row.split("\t")
        if len(cells) <= idx["text"]:
            continue
        try:
            level = int(cells[idx["level"]])
        except ValueError:
            continue
        if level != 5:
            continue
        text = cells[idx["text"]].strip()
        if not text:
            continue
        try:
            conf = float(cells[idx["conf"]])
        except (ValueError, IndexError):
            conf = 0.0
        if conf < min_conf:
            continue
        key = tuple(cells[idx[k]] if idx[k] >= 0 else "" for k in
                    ("page_num", "block_num", "par_num", "line_num"))
        l, t = int(float(cells[idx["left"]])), int(float(cells[idx["top"]]))
        w, h = int(float(cells[idx["width"]])), int(float(cells[idx["height"]]))
        if key in groups:
            g = groups[key]
            g["words"].append(text)
            g["confs"].append(conf)
            x0, y0 = min(g["box"][0], l), min(g["box"][1], t)
            x1 = max(g["box"][0] + g["box"][2], l + w)
            y1 = max(g["box"][1] + g["box"][3], t + h)
            g["box"] = (x0, y0, x1 - x0, y1 - y0)
        else:
            groups[key] = {"words": [text], "confs": [conf], "box": (l, t, w, h)}

    out: List[OcrLine] = []
    for key in sorted(groups, key=lambda k: (groups[k]["box"][1], groups[k]["box"][0])):
        g = groups[key]
        out.append(OcrLine(text=" ".join(g["words"]),
                           conf=sum(g["confs"]) / len(g["confs"]),
                           box=g["box"]))
    return out


# ══════════════════════════════════════════════════════════════════
#  التطبيع والمقارنة
# ══════════════════════════════════════════════════════════════════

_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_ZW = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
_PUNCT = re.compile(r"[^\w\s\u0600-\u06FF]+", re.UNICODE)
# ترقيم عربي داخل نطاق U+0600 لا يمسّه _PUNCT، وهو أول ما يختلف بين OCR والملف
_AR_PUNCT = str.maketrans({c: " " for c in "،؛؟٪٫٬۔ـ"})
_SPACES = re.compile(r"\s+")
_HAMZA = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه",
                        "ؤ": "و", "ئ": "ي"})


def normalize_text(text: str) -> str:
    """تطبيع للمقارنة فقط (لا يُكتب في الملفات).

    التشكيل والهمزات والألف المقصورة والتاء المربوطة وعلامات الترقيم والمسافات
    كلها تختلف بين ما يراه OCR وما في الملف — فتُوحَّد قبل المقارنة.
    """
    s = str(text or "")
    s = _ZW.sub("", s)
    s = _TASHKEEL.sub("", s)
    s = s.translate(_HAMZA)
    s = s.replace("ـ", "")                     # تطويل
    s = s.translate(_AR_PUNCT)
    s = _PUNCT.sub(" ", s)
    s = _SPACES.sub(" ", s).strip().lower()
    return s


def _tokens(s: str) -> List[str]:
    return [t for t in normalize_text(s).split() if len(t) > 1]


MIN_CONF_JUDGE = 50.0     # تحت هذه الثقة: قراءة غير موثوقة ⇒ لا حكم


def _judgeable(line: OcrLine) -> bool:
    """هل يستحق السطر حكماً؟

    ثلاثة أسباب لعدم الحكم:
      • السطر قصير (أقل من 3 محارف مطبَّعة) أو بلا حروف.
      • «سلطة حروف»: كلمات من حرف واحد متناثرة (نتيجة OCR على خلفية/رسم) —
        مثل 'J x a'، وهي أكثر ما يُلوّث التقرير على لقطات الألعاب.
      • ثقة قراءة منخفضة: لا نبني حكماً على تخمين.
    """
    if line.conf and line.conf < MIN_CONF_JUDGE:
        return False
    norm = normalize_text(line.text)
    if len(norm) < MIN_CHARS:
        return False
    toks = [t for t in norm.split() if len(t) >= 2]
    if not toks:
        return False
    letters = len(re.findall(r"[a-zA-Z\u0600-\u06FF]", norm))
    if letters / max(1, len(norm)) < 0.6:
        return False
    if len(toks) >= 2:
        return True
    # كلمة واحدة: قصيرة جداً (NEN، jay) أو بلا حرف علة (اختصار ضجيج) ⇒ لا حكم
    only = toks[0]
    if re.search(r"[\u0600-\u06FF]", only):        # عربي: «نعم» و«لا» كلمات كاملة
        return len(only) >= 3
    # لاتيني: كلمة واحدة قصيرة أو بلا حرف علة ⇒ ضجيج OCR غالباً
    if len(only) < 4 or not re.search(r"[aeiouy]", only):
        return False
    return True


def similarity(a: str, b: str) -> float:
    na, nb = normalize_text(a), normalize_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio()


class EntryIndex:
    """فهرس للبحث السريع في آلاف السطور.

    المطابقة الدقيقة عبر قاموس (تطبيع → فهارس)، والتقريبية عبر فهرس كلمات:
    لا نحسب التشابه إلا لمرشّحين يشتركون في كلمة — بدل n×m على 150 ألف سطر.
    """

    def __init__(self, entries: Sequence[dict], max_candidates: int = 400,
                 min_token_len: int = 3):
        self.max_candidates = max_candidates
        self.min_token_len = min_token_len
        self._exact: dict = {}
        self._post: dict = {}
        self._texts: List[Tuple[str, int, str]] = []      # (normalized, idx, kind)
        for i, e in enumerate(entries or ()):
            for kind in ("value", "translated"):
                raw = e.get(kind, "") if isinstance(e, dict) else ""
                if not raw:
                    continue
                norm = normalize_text(raw)
                if not norm:
                    continue
                self._exact.setdefault(norm, (i, kind, str(raw)[:300]))
                self._texts.append((norm, i, kind))
                for tok in set(_tokens(norm)):
                    if len(tok) >= min_token_len:
                        self._post.setdefault(tok, set()).add(len(self._texts) - 1)

    def __len__(self) -> int:
        return len(self._texts)

    def exact(self, text: str):
        return self._exact.get(normalize_text(text))

    def candidates(self, text: str) -> List[int]:
        idxs: set = set()
        for tok in set(_tokens(text)):
            if len(tok) < self.min_token_len:
                continue
            post = self._post.get(tok)
            if post:
                idxs |= post
        if not idxs:                       # لا كلمة مشتركة ⇒ جرّب أول كلمة ولو قصيرة
            for tok in _tokens(text):
                post = self._post.get(tok)
                if post:
                    idxs |= post
        if len(idxs) > self.max_candidates:
            norm = normalize_text(text)
            idxs = set(sorted(idxs, key=lambda i: abs(len(self._texts[i][0]) - len(norm))
                              )[: self.max_candidates])
        return list(idxs)

    def best(self, text: str, threshold: float = DEFAULT_THRESHOLD):
        hit = self.exact(text)
        if hit is not None:
            idx, kind, raw = hit
            return idx, kind, raw, 1.0
        best_score, best = 0.0, None
        for i in self.candidates(text):
            norm, idx, kind = self._texts[i]
            score = similarity(text, norm)
            if score > best_score:
                best_score, best = score, (idx, kind, norm)
        if best is None or best_score < threshold:
            return None
        return best[0], best[1], best[2], best_score


def match_texts(lines: Iterable[OcrLine], entries: Sequence[dict],
                threshold: float = DEFAULT_THRESHOLD,
                index: Optional[EntryIndex] = None) -> List[LensHit]:
    """يصنّف كل سطر مقروء: في الملفات / قريب / خارج الملفات."""
    idx = index if index is not None else EntryIndex(entries)
    hits: List[LensHit] = []
    for line in lines:
        if not _judgeable(line):
            hits.append(LensHit(line=line, status=SKIPPED))
            continue
        exact = idx.exact(line.text)
        if exact is not None:
            i, kind, raw = exact
            hits.append(LensHit(line=line, status=IN_FILE, score=1.0,
                                entry_idx=i, best_text=raw, best_kind=kind))
            continue
        best = idx.best(line.text, threshold)
        if best is None:
            hits.append(LensHit(line=line, status=MISSING))
        else:
            i, kind, raw, score = best
            hits.append(LensHit(line=line, status=NEAR, score=score,
                                entry_idx=i, best_text=raw, best_kind=kind))
    return hits


# ══════════════════════════════════════════════════════════════════
#  الصورة
# ══════════════════════════════════════════════════════════════════

def prepare_image(image, scale: float = 2.0, grayscale: bool = True):
    """تحضير للـ OCR: تكبير ثم رمادي (النص الصغير هو أكثر سبب لفشل القراءة)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    if isinstance(image, str):
        image = QImage(image)
    if hasattr(image, "toImage"):
        image = image.toImage()
    if image.isNull():
        raise OcrError("الصورة فارغة أو غير قابلة للقراءة.")
    out = image
    if grayscale:
        out = out.convertToFormat(QImage.Format_Grayscale8)
    if scale and scale != 1.0:
        out = out.scaled(max(1, int(out.width() * scale)),
                         max(1, int(out.height() * scale)),
                         Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return out


def lens(image, entries: Sequence[dict], engine: Optional[TesseractEngine] = None,
         threshold: float = DEFAULT_THRESHOLD, scale: float = 2.0,
         prepare: bool = True) -> LensReport:
    """خط الأنبوب: صورة → أسطر مقروءة → تصنيف مقابل سلاسل المشروع."""
    eng = engine if engine is not None else find_engine()
    if eng is None:
        raise OcrError(
            "لا يوجد محرّك OCR على هذا الجهاز. ثبّت Tesseract (tesseract-ocr) "
            "أو حزمة pytesseract ثم أعد المحاولة.")
    if not eng.available():
        raise OcrError(f"المحرّك «{eng.name}» غير متاح أو غير مثبّت.")

    if not eng.available():          # قبل أي عمل على الصورة: رسالة مفهومة بدل انهيار
        raise OcrError(f"المحرّك «{eng.name}» غير متاح أو غير مثبّت.")
    img = prepare_image(image, scale=scale) if prepare else image
    size = (img.width(), img.height()) if hasattr(img, "width") else (0, 0)
    lines = eng.recognize(img)
    index = EntryIndex(entries)
    hits = match_texts(lines, entries, threshold=threshold, index=index)
    used_scale = float(scale) if prepare else 1.0
    return LensReport(hits=hits, engine=eng.name, image_size=size,
                      entries_compared=len(entries or ()), threshold=threshold,
                      prep_scale=used_scale)


# ══════════════════════════════════════════════════════════════════
#  التقرير
# ══════════════════════════════════════════════════════════════════

def report_markdown(rep: LensReport, image_name: str = "") -> str:
    """تقرير Markdown جاهز للحفظ أو المشاركة."""
    out = ["# تقرير عدسة اللعبة", ""]
    if image_name:
        out.append(f"- **الصورة:** `{image_name}`")
    out += [f"- **المحرّك:** {rep.engine or '—'}",
            f"- **أسطر المشروع المقارَنة:** {rep.entries_compared}",
            f"- **عتبة التشابه:** {int(rep.threshold * 100)}%",
            f"- **الخلاصة:** {rep.summary()}", ""]
    for status in (MISSING, NEAR, IN_FILE, SKIPPED):
        rows = [h for h in rep.hits if h.status == status]
        if not rows:
            continue
        out += [f"## {STATUS_LABELS[status]} ({len(rows)})", ""]
        out += ["| النص المقروء | الثقة | أقرب سطر في الملفات | التشابه |",
                "|---|---|---|---|"]
        for h in rows:
            best = (h.best_text or "—").replace("|", "\\|")
            score = f"{int(h.score * 100)}%" if h.score else "—"
            text = h.line.text.replace("|", "\\|")
            out.append(f"| {text} | {int(h.line.conf)}% | {best} | {score} |")
        out.append("")
    return "\n".join(out)

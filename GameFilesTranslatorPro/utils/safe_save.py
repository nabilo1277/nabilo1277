"""Atomic, validated and recoverable file saving for the translator app.

The handler is allowed to write to a staging file only.  The destination is
replaced only after the handler completes successfully and the staged file
passes lightweight format validation.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Optional



# قيمة encoding خاصة: الناتج ثنائي (معالج «ثنائي بالمثال») — لا يُفك كنص في الفحص العام
BINARY_OUTPUT = "binary"

class SaveError(RuntimeError):
    """Raised when a translated file cannot be committed safely."""


class SafeSaveManager:
    """Centralized crash-safe save pipeline.

    Pipeline: handler -> same-directory temporary file -> fsync -> validate ->
    backup existing destination -> atomic os.replace().
    """

    def __init__(self, backup=True, keep_backup_count=5):
        self.backup = bool(backup)
        self.keep_backup_count = max(1, int(keep_backup_count))
        self.pak_key = None          # مفتاح AES لفحص حزم pak المشفّرة بعد الحفظ

    @staticmethod
    def _fsync_file(path: Path) -> None:
        with path.open("r+b") as f:
            f.flush()
            os.fsync(f.fileno())

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        # Directory fsync is available on POSIX. Windows does not expose a
        # normal directory handle through Python's open(), so skip it there.
        if os.name == "nt":
            return
        flags = getattr(os, "O_DIRECTORY", 0)
        try:
            fd = os.open(str(path), os.O_RDONLY | flags)
        except OSError:
            return
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def _validate(path: Path, encoding: Optional[str] = None, ext: Optional[str] = None,
                  pak_key: Optional[bytes] = None, validate_pak: bool = True,
                  allow_raw_bytes: bool = False) -> None:
        if not path.exists() or not path.is_file():
            raise SaveError("لم يتم إنشاء ملف الحفظ.")

        if encoding == BINARY_OUTPUT:
            # معالج ثنائي يتحقّق بنفسه (يعيد قراءة كل نص من موضعه الجديد قبل الكتابة)،
            # ثم تعيد النافذة الرئيسية تحميل الناتج — فك ترميزه كنص هنا خطأ دائماً.
            if path.stat().st_size == 0:
                raise SaveError("الملف الناتج فارغ.")
            return

        low = (ext or "").lower()
        # ملفات ثنائية ضخمة (GB): لا تُقرأ كاملة في الذاكرة.
        if low == ".pak" and validate_pak:
            try:
                from file_handlers.pak_format import PakFile
                pf = PakFile.open(str(path), key=pak_key)
                if not pf.entries:
                    raise SaveError("حزمة pak الناتجة بلا ملفات.")
            except SaveError:
                raise
            except Exception as exc:
                raise SaveError(f"فشل التحقق من حزمة pak: {exc}") from exc
            return
        if low in {".bundle", ".assets", ".asset", ".unity3d", ".ab", ".cy"}:
            # حزمة Unity: يكفي أنها ليست فارغة؛ إعادة القراءة الكاملة تتم لاحقاً
            # في _validate_saved_handler_output.
            if path.stat().st_size < 20:
                raise SaveError("ملف Unity الناتج فارغ أو مقطوع.")
            return
        # Readability check catches truncated/unreadable output early.
        raw = path.read_bytes()
        enc = encoding or "utf-8"
        if raw[:4] == b"mdf\0":                       # غلاف MDF (أرشيف M2): ثنائي، يُفحص لاحقاً بإعادة القراءة
            if len(raw) < 12:
                raise SaveError("ملف MDF الناتج مقطوع.")
            return
        if low in {".uasset", ".umap"}:
            if raw[:4] != b"\xc1\x83\x2a\x9e":
                raise SaveError("ملف uasset الناتج بلا توقيع Unreal صالح.")
            return
        if low in {".strings", ".dlstrings", ".ilstrings"}:
            from file_handlers.bethesda_strings_handler import is_bethesda_strings_bytes, parse as _bparse
            if low != ".strings" or is_bethesda_strings_bytes(raw):      # Apple .strings النصي يكمل الفحص العادي
                try:
                    _bparse(raw, {".dlstrings": "DLSTRINGS", ".ilstrings": "ILSTRINGS"}.get(low, "STRINGS"))
                except Exception as exc:
                    raise SaveError(f"فشل التحقق من ملف نصوص Bethesda: {exc}") from exc
                return
        if (ext or "").lower() == ".locres":
            try:
                from file_handlers.locres_handler import LocresFile
                LocresFile.parse(raw)
            except Exception as exc:
                raise SaveError(f"فشل التحقق من ملف locres: {exc}") from exc
            return
        # بايتات تالفة جاءت من الملف الأصلي وأُعيدت كما هي ليست فساداً في الناتج
        errs = "surrogateescape" if allow_raw_bytes else "strict"
        try:
            raw.decode(enc, errors=errs)
        except UnicodeError as exc:
            raise SaveError(f"فشل التحقق من الترميز: {exc}") from exc

        # استخدم امتداد الهدف الممرّر من save(). ملف التدريج ينتهي بـ .tmp،
        # واعتماد امتداده كان يتخطى فحص JSON/XML/YAML تماماً قبل الاستبدال الذري.
        ext = low or path.suffix.lower()
        try:
            if ext in {".xml", ".resx", ".resw", ".mxml", ".fxml"}:
                ET.parse(str(path))
            elif ext in {".json", ".jsonl", ".ndjson"}:
                # نفس القارئ الذي فتح الملف: يقبل التعليقات و JSON Lines، وإلا رُفض حفظ
                # ملف فُتح بنجاح لأن json.loads الصارم لا يفهم ما فهمه المعالج.
                from file_handlers import json_lenient
                json_lenient.loads(raw.decode(enc, errors=errs))
            elif ext in {".yaml", ".yml"}:
                # PyYAML is already a dependency in this project. If it is
                # unavailable, encoding/file-integrity validation still applies.
                try:
                    import yaml
                except ImportError:
                    yaml = None
                if yaml is not None:
                    import re as _re
                    ytext = raw.decode(enc, errors="strict")
                    # فحص «بنية» فقط ولكل الوثائق: safe_load كان يرفض كل ملف Unity YAML
                    # (وسوم !u!114 غير معروفة له، وعدة وثائق ---، ولاحقة stripped) فيتعذّر
                    # حفظ ملف فُتح وتُرجم بنجاح.
                    ytext = _re.sub(r"(?m)^(---[^\r\n]*?)[ \t]+stripped[ \t]*$", r"\1", ytext)
                    # %TAG يسري على الوثيقة الأولى فقط في YAML القياسي؛ Unity يستعمله للكل
                    ytext = _re.sub(r"(?m)^(---[ \t]+)!u!(\d+)", r"\1!u\2", ytext)
                    for _doc in yaml.compose_all(ytext, Loader=yaml.BaseLoader):
                        pass
        except Exception as exc:
            raise SaveError(f"فشل التحقق من ملف {ext}: {exc}") from exc

    def _make_backup(self, target: Path) -> Optional[Path]:
        if not self.backup or not target.exists():
            return None

        backup_dir = target.parent / ".translator_backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup = backup_dir / f"{target.name}.{stamp}.bak"
        shutil.copy2(target, backup)
        self._fsync_file(backup)

        # Keep only the newest N backups for this exact target.
        prefix = f"{target.name}."
        candidates = sorted(
            (p for p in backup_dir.iterdir() if p.name.startswith(prefix) and p.name.endswith(".bak")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in candidates[self.keep_backup_count:]:
            try:
                old.unlink()
            except OSError:
                pass
        return backup

    @staticmethod
    def validate_entries_encoding(entries, encoding: str) -> None:
        """Fail before writing if translated text cannot be represented."""
        if not entries or not encoding:
            return
        for idx, entry in enumerate(entries):
            text = entry.get("translated", "")
            if not text:
                continue
            try:
                text.encode(encoding, errors="strict")
            except UnicodeEncodeError as exc:
                raise SaveError(
                    f"الترميز {encoding} لا يستطيع حفظ العربية/النص المترجم في السطر {idx + 1}. "
                    "اختر UTF-8 من إعدادات الترميز قبل الحفظ."
                ) from exc

    _TOKEN_RE = re.compile(r"(?:\{[^{}]+\}|%\d*[%sdif]|\$\d+|<[^>]*>|\\[nrt])")
    _INVISIBLE_RE = re.compile(
        "[\u200F\u200E\u202A-\u202E\u2066-\u2069\u200B\u200C\u200D\uFEFF\u061C]")

    @classmethod
    def placeholder_diff(cls, original: str, translated: str):
        """(missing, extra) tokens, ignoring invisible BiDi characters."""
        from collections import Counter
        o = Counter(cls._TOKEN_RE.findall(cls._INVISIBLE_RE.sub("", original)))
        t = Counter(cls._TOKEN_RE.findall(cls._INVISIBLE_RE.sub("", translated)))
        missing = list((o - t).elements())
        extra = list((t - o).elements())
        return missing, extra

    @staticmethod
    def validate_placeholders(entries) -> list[int]:
        """Return entry indexes where common placeholders were lost/changed."""
        bad = []
        for idx, entry in enumerate(entries or []):
            original = str(entry.get("value", ""))
            translated = str(entry.get("translated", ""))
            if not translated:
                continue
            missing, extra = SafeSaveManager.placeholder_diff(original, translated)
            if missing or extra:
                bad.append(idx)
        return bad

    # صيغ سطر-واحد-لكل-نص: السطر الحقيقي داخل الترجمة يكسر بنية الملف
    _LINE_BASED = {"TxtHandler", "DatHandler", "UnityLocTableHandler"}

    @classmethod
    def validate_line_structure(cls, handler, entries) -> None:
        """يرفض الحفظ قبل الكتابة إذا كان في ترجمة أسطر حقيقية زائدة لصيغة سطر-لكل-نص."""
        name = type(handler).__name__
        if name not in cls._LINE_BASED:
            return
        # TxtHandler يحوّل \\n تلقائياً إلى \\n حرفي في _build_line_preserved
        # ومع expected_readback، فلا داعي لرفض السطر الجديد هنا — التحقق الدائري يكفي.
        # نفس الأمر لـ DatHandler عندما يفوّض إلى TxtHandler (text:plain_text …).
        if name == "TxtHandler":
            return
        if name == "DatHandler" and getattr(handler, "dat_format", "").startswith("text:"):
            return
        bad = []
        for idx, e in enumerate(entries or []):
            tr = str(e.get("translated", ""))
            if not tr:
                continue
            orig = str(e.get("value", ""))
            extra_nl = tr.count("\n") - orig.count("\n")
            bad_quote = name == "UnityLocTableHandler" and '"' in tr and '"' not in orig
            if extra_nl > 0 or bad_quote:
                bad.append(idx)
        if bad:
            rows = ", ".join(str(i + 1) for i in bad[:10]) + ("..." if len(bad) > 10 else "")
            raise SaveError(
                "هذه الصيغة تخزّن كل نص في سطر واحد، والترجمة في الأسطر: "
                f"{rows} تحتوي سطراً جديداً (أو علامة \" في ملف Unity) ستكسر بنية الملف. "
                "استبدل السطر الجديد بـ \\n أو احذف العلامة ثم احفظ.")

    @staticmethod
    def describe_placeholder_errors(entries, indexes, limit=3) -> str:
        lines = []
        for idx in indexes[:limit]:
            e = entries[idx]
            missing, extra = SafeSaveManager.placeholder_diff(
                str(e.get("value", "")), str(e.get("translated", "")))
            lines.append(f"السطر {idx + 1}: ناقص {missing or '—'} | زائد {extra or '—'}")
        return "\n".join(lines)

    def save(self, target, writer: Callable[[str], object], *, encoding=None, validate_pak: bool = True,
             allow_raw_bytes: bool = False) -> Path:
        target = Path(target).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)

        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
        os.close(fd)
        tmp = Path(tmp_name)

        try:
            # The existing handler code expects to own the output path. Giving
            # it a same-directory temporary path prevents partial final files.
            result = writer(str(tmp))
            if result is False:
                raise SaveError("معالج الملف أبلغ عن فشل الحفظ.")
            if not tmp.exists():
                raise SaveError("معالج الملف لم ينشئ ملف الناتج.")

            self._fsync_file(tmp)
            self._validate(
                tmp, encoding, ext=target.suffix, pak_key=self.pak_key,
                validate_pak=validate_pak, allow_raw_bytes=allow_raw_bytes,
            )

            self._make_backup(target)          # أثر جانبي مقصود: نسخة احتياطية قبل الاستبدال
            os.replace(str(tmp), str(target))
            self._fsync_dir(target.parent)

            return target
        except Exception as exc:
            if isinstance(exc, SaveError):
                raise
            raise SaveError(f"فشل الحفظ الآمن: {exc}") from exc
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

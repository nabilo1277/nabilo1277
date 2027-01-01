#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Durable, versioned recovery storage for unfinished translations.

Progress is user data, not application data: it must survive program updates,
new executable folders, and a source file being moved without content changes.
This module has no Qt dependency, so a translation worker can checkpoint safely
without touching the GUI thread.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from typing import Any, Mapping, Optional


FORMAT_VERSION = 4
_SAMPLE_BYTES = 64 * 1024
_DONE_STATES = {"✅", "edited", "pasted", "✅ TM", "✅ GL"}


@dataclass(frozen=True)
class ProgressRecord:
    path: Path
    data: dict[str, Any]
    restored_from_backup: bool = False
    matched_by_fingerprint: bool = False
    matched_by_stem: bool = False
    fingerprint_changed: bool = False


class ProgressStore:
    """Atomic per-user progress storage with legacy lookup and file matching."""

    def __init__(self, root: str | os.PathLike[str] | None = None) -> None:
        self.root = Path(root) if root is not None else self.default_root()

    @staticmethod
    def default_root() -> Path:
        """Choose a stable OS user-data directory rather than the app folder."""
        override = os.environ.get("GTP_PROGRESS_DIR", "").strip()
        if override:                     # للاختبارات والنسخ المحمولة
            return Path(override)
        home = Path.home()
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or home)
        elif sys.platform == "darwin":
            base = home / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_STATE_HOME") or (home / ".local" / "state"))
        return base / "GameTranslator" / "progress"

    @staticmethod
    def canonical_path(file_path: str | os.PathLike[str]) -> str:
        return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(str(file_path)))))

    @classmethod
    def identity_for(cls, file_path: str | os.PathLike[str]) -> dict[str, Any]:
        """Build a fast, stable source identity without hashing huge game files fully."""
        canonical = cls.canonical_path(file_path)
        digest = hashlib.sha256()
        digest.update(canonical.encode("utf-8", "surrogatepass"))
        identity: dict[str, Any] = {"canonical_path": canonical}
        try:
            stat = os.stat(canonical)
            size = int(stat.st_size)
            identity["size"] = size
            identity["mtime_ns"] = int(getattr(stat, "st_mtime_ns", stat.st_mtime * 1_000_000_000))
            # Content fingerprint deliberately excludes the absolute path.  It
            # lets a progress snapshot be found after the source file is moved.
            content_digest = hashlib.sha256()
            content_digest.update(str(size).encode("ascii"))
            with open(canonical, "rb") as source:
                first = source.read(_SAMPLE_BYTES)
                content_digest.update(first)
                if size > _SAMPLE_BYTES:
                    source.seek(max(0, size - _SAMPLE_BYTES))
                    content_digest.update(source.read(_SAMPLE_BYTES))
            identity["fingerprint"] = content_digest.hexdigest()
        except OSError:
            # The canonical path remains useful for a best-effort recovery error.
            identity["fingerprint"] = digest.hexdigest()
        return identity

    def path_for(self, file_path: str | os.PathLike[str]) -> Path:
        canonical = self.canonical_path(file_path)
        stem = Path(canonical).name
        safe_name = "".join(c if c.isalnum() or c in "._- " else "_" for c in stem)
        path_hash = hashlib.sha256(canonical.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        return self.root / "{}_{}.gtp_progress".format(safe_name or "source", path_hash)

    @staticmethod
    def _legacy_paths(file_path: str | os.PathLike[str]) -> list[Path]:
        """Find v1-v3 files written next to the executable/source tree."""
        raw_path = str(file_path)
        name = os.path.basename(raw_path)
        safe_name = "".join(c if c.isalnum() or c in "._- " else "_" for c in name)
        old_hash = hashlib.md5(raw_path.encode("utf-8")).hexdigest()[:8]
        filename = "{}_{}.gtp_progress".format(safe_name, old_hash)
        if getattr(sys, "frozen", False):
            root = Path(sys.executable).resolve().parent / "progress"
        else:
            root = Path(__file__).resolve().parent.parent / "progress"
        return [root / filename]

    _json_cache: dict[str, tuple[int, int, dict[str, Any], bool]] = {}
    _pending_payloads: dict[str, dict[str, Any]] = {}
    _async_threads: list[Any] = []
    _async_state_lock = threading.Lock()
    # عدد ثابت من الأقفال يمنع نمواً غير محدود مع عدد الملفات، ويضمن في الوقت
    # نفسه أن كتابتين لنفس الوجهة لا تتسابقان على النسخة الاحتياطية/النهائية.
    _async_write_locks = tuple(threading.Lock() for _ in range(32))
    # _atomic_write is also used directly by export/tests, outside save/save_async.
    # A second lock layer serializes the final replace (and .bak copy) on Windows,
    # where two simultaneous MoveFileEx/copy operations on one destination can
    # return PermissionError even though each staging file has a unique name.
    _atomic_file_locks = tuple(threading.Lock() for _ in range(32))

    @classmethod
    def _read_json(cls, path: Path) -> tuple[Optional[dict[str, Any]], bool]:
        """Read primary JSON, then its last known-good backup if needed (with stat + pending cache)."""
        with cls._async_state_lock:
            pending = cls._pending_payloads.get(str(path))
        if isinstance(pending, dict):
            return pending, False
        for candidate, backup in ((path, False), (Path(str(path) + ".bak"), True)):
            try:
                st = candidate.stat()
                ckey = str(candidate)
                mtime_ns = int(getattr(st, "st_mtime_ns", st.st_mtime * 1_000_000_000))
                size = int(st.st_size)
                cached = cls._json_cache.get(ckey)
                if cached is not None and cached[0] == mtime_ns and cached[1] == size:
                    return cached[2], cached[3]
                with candidate.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                if isinstance(payload, dict):
                    if len(cls._json_cache) > 512:
                        cls._json_cache.clear()
                    cls._json_cache[ckey] = (mtime_ns, size, payload, backup)
                    return payload, backup
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
        return None, False

    def find_exact(
        self,
        file_path: str | os.PathLike[str],
        identity: Mapping[str, Any] | None = None,
    ) -> Optional[ProgressRecord]:
        """Fast O(1) lookup checking only exact and legacy checkpoint paths on disk."""
        exact = self.path_for(file_path)
        for candidate in [exact, *self._legacy_paths(file_path)]:
            data, from_backup = self._read_json(candidate)
            if data is not None:
                source = data.get("source")
                saved_fp = source.get("fingerprint") if isinstance(source, Mapping) else None
                wanted = identity.get("fingerprint") if isinstance(identity, Mapping) else None
                fp_changed = bool(wanted and saved_fp and saved_fp != wanted)
                return ProgressRecord(
                    candidate,
                    data,
                    restored_from_backup=from_backup,
                    fingerprint_changed=fp_changed,
                )
        return None

    def find(
        self,
        file_path: str | os.PathLike[str],
        identity: Mapping[str, Any] | None = None,
        *,
        allow_stem: bool = False,
        entries: list[dict[str, Any]] | None = None,
    ) -> Optional[ProgressRecord]:
        """Locate an exact, legacy, moved-file, or updated-version progress record.

        Exact path lookup wins. If a source was renamed or moved, a version-4
        snapshot with the same sampled content fingerprint is selected by latest
        save time. When `allow_stem=True` (63-01), if the file was moved to a new
        version folder AND its content changed (different fingerprint), a snapshot
        with the same filename and overlapping keys/values is returned with
        `matched_by_stem=True` and `fingerprint_changed=True`.
        """
        identity = dict(identity or self.identity_for(file_path))
        wanted = identity.get("fingerprint")
        exact = self.path_for(file_path)
        for candidate in [exact, *self._legacy_paths(file_path)]:
            data, from_backup = self._read_json(candidate)
            if data is not None:
                source = data.get("source")
                saved_fp = source.get("fingerprint") if isinstance(source, Mapping) else None
                fp_changed = bool(wanted and saved_fp and saved_fp != wanted)
                return ProgressRecord(
                    candidate,
                    data,
                    restored_from_backup=from_backup,
                    fingerprint_changed=fp_changed,
                )

        if not self.root.exists():
            return None
        matches: list[ProgressRecord] = []
        stem_candidates: list[ProgressRecord] = []
        target_name = Path(str(file_path)).name.lower()

        for candidate in self.root.glob("*.gtp_progress"):
            data, from_backup = self._read_json(candidate)
            if data is None:
                continue
            source = data.get("source")
            if wanted and isinstance(source, Mapping) and source.get("fingerprint") == wanted:
                matches.append(ProgressRecord(
                    candidate,
                    data,
                    restored_from_backup=from_backup,
                    matched_by_fingerprint=True,
                ))
                continue
            if allow_stem:
                saved_file = str(data.get("file", "") or "")
                if saved_file and Path(saved_file).name.lower() == target_name:
                    stem_candidates.append(ProgressRecord(
                        candidate,
                        data,
                        restored_from_backup=from_backup,
                        matched_by_stem=True,
                        fingerprint_changed=True,
                    ))

        if matches:
            return max(matches, key=lambda record: record.data.get("saved_at", ""))
        if allow_stem and stem_candidates:
            if entries:
                entry_keys = {str(e.get("key", "") or "") for e in entries if e.get("key")}
                entry_vals = {str(e.get("value", "") or "") for e in entries if e.get("value")}
                valid_stems = []
                for rec in stem_candidates:
                    trs = rec.data.get("translations") or {}
                    if not isinstance(trs, Mapping) or not trs:
                        continue
                    overlap = sum(
                        1 for v in trs.values()
                        if isinstance(v, Mapping) and (
                            (v.get("key") and v.get("key") in entry_keys)
                            or (v.get("value") and v.get("value") in entry_vals)
                        )
                    )
                    if overlap > 0:
                        valid_stems.append((overlap, rec.data.get("saved_at", ""), rec))
                if valid_stems:
                    valid_stems.sort(key=lambda x: (x[0], x[1]), reverse=True)
                    return valid_stems[0][2]
                return None
            return max(stem_candidates, key=lambda record: record.data.get("saved_at", ""))
        return None

    def find_for_update(
        self,
        file_path: str | os.PathLike[str],
        identity: Mapping[str, Any] | None = None,
        entries: list[dict[str, Any]] | None = None,
    ) -> Optional[ProgressRecord]:
        """يبحث عن تقدم الملف حتى لو تغيّر مجلده وبصمته معاً (63-01)."""
        return self.find(file_path, identity, allow_stem=True, entries=entries)

    @staticmethod
    def _snapshot(entries: list[dict[str, Any]], source_file: str, identity: Mapping[str, Any]) -> dict[str, Any]:
        from utils.status import get as _status_get, Status as _Status
        translations: dict[str, dict[str, Any]] = {}
        done = 0
        for index, entry in enumerate(entries):
            translated = entry.get("translated", "")
            status = entry.get("status", "")
            # يطابق عداد المشروع: المتخطّى مكتمل حتى إن كان حقل الترجمة فارغاً.
            normalized = _status_get(entry)
            if normalized == _Status.SKIP or (normalized.is_final and str(translated).strip()):
                done += 1
            if translated or status in ("⏭️", "skip"):
                rec_item: dict[str, Any] = {
                    "key": entry.get("key", ""),
                    "value": entry.get("value", ""),
                    "translated": translated,
                    "status": status,
                }
                if entry.get("old_value"):
                    rec_item["old_value"] = entry["old_value"]
                translations[str(index)] = rec_item
                # «العربية للعبة» لا تُطبّق على التقدم: يُحفظ العربي المقروء لا المجهّز للعبة
                readable = _readable(entry, translated)
                if readable is not None:
                    translations[str(index)]["translated"] = readable
        total = len(entries)
        return {
            "version": FORMAT_VERSION,
            "source": dict(identity),
            "file": source_file,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "total": total,
            "done": done,
            "pct": int(done / total * 100) if total else 0,
            "entry_count": total,
            "translations": translations,
        }

    def save(self, file_path: str | os.PathLike[str], entries: list[dict[str, Any]],
             identity: Mapping[str, Any] | None = None) -> Optional[Path]:
        """Write a crash-safe checkpoint. Returns None for an empty new snapshot."""
        if not file_path:
            return None
        identity = dict(identity or self.identity_for(file_path))
        destination = self.path_for(file_path)
        payload = self._snapshot(entries, str(file_path), identity)
        # لقطة فارغة جديدة لا تستحق ملفاً، لكن إذا وُجدت لقطة سابقة فيجب
        # استبدالها بها؛ وإلا أعاد الاستئناف ترجمات محاها المستخدم عمداً.
        if not payload["translations"] and not destination.exists():
            return None

        dest_key = str(destination)
        with ProgressStore._async_state_lock:
            self._pending_payloads[dest_key] = payload
        write_lock = ProgressStore._async_write_locks[
            hash(dest_key) % len(ProgressStore._async_write_locks)
        ]
        with write_lock:
            try:
                with ProgressStore._async_state_lock:
                    if self._pending_payloads.get(dest_key) is not payload:
                        return destination
                return self._atomic_write(destination, payload, keep_backup=True)
            finally:
                with ProgressStore._async_state_lock:
                    if self._pending_payloads.get(dest_key) is payload:
                        self._pending_payloads.pop(dest_key, None)

    def save_async(
        self,
        file_path: str | os.PathLike[str],
        entries: list[dict[str, Any]],
        identity: Mapping[str, Any] | None = None,
    ) -> Optional[Path]:
        """
        حفظ خلفي غير حاجب (0ms على خيط الواجهة) على غرار VS Code:
        يلتقط نسخة التقدم في الذاكرة فوراً ويكتبها ذرياً مع fsync في خيط خلفي.
        """
        if not file_path:
            return None
        identity_dict = dict(identity or self.identity_for(file_path))
        destination = self.path_for(file_path)
        payload = self._snapshot(entries, str(file_path), identity_dict)
        if not payload["translations"] and not destination.exists():
            return None

        dest_key = str(destination)
        with ProgressStore._async_state_lock:
            self._pending_payloads[dest_key] = payload
        write_lock = ProgressStore._async_write_locks[
            hash(dest_key) % len(ProgressStore._async_write_locks)
        ]

        def _bg_write() -> None:
            # القفل يمنع تداخل backup/replace. والتحقق من هوية اللقطة يمنع
            # خيطاً قديماً تأخر في الجدولة من الكتابة بعد لقطة أحدث.
            with write_lock:
                completed = False
                try:
                    with ProgressStore._async_state_lock:
                        if self._pending_payloads.get(dest_key) is not payload:
                            return
                    self._atomic_write(destination, payload, keep_backup=True)
                    completed = True
                except Exception:
                    _swallowed()
                finally:
                    # الفشل يبقي اللقطة في الذاكرة ليحاول flush_async كتابتها
                    # عند الإغلاق بدلاً من إسقاط آخر تعديلات المستخدم بصمت.
                    if completed:
                        with ProgressStore._async_state_lock:
                            if self._pending_payloads.get(dest_key) is payload:
                                self._pending_payloads.pop(dest_key, None)

        ProgressStore._async_threads = [t for t in ProgressStore._async_threads if t.is_alive()]
        th = threading.Thread(target=_bg_write, name="gtp-progress-async", daemon=True)
        ProgressStore._async_threads.append(th)
        th.start()
        return destination

    @classmethod
    def flush_async(cls, timeout: float = 5.0) -> bool:
        """انتظر الخيوط ثم أعد محاولة اللقطات التي فشلت كتابتها؛ False إن بقي فشل."""
        for th in list(cls._async_threads):
            if th.is_alive():
                th.join(timeout=timeout)
        cls._async_threads = [t for t in cls._async_threads if t.is_alive()]
        if cls._async_threads:
            return False

        with cls._async_state_lock:
            pending = list(cls._pending_payloads.items())
        all_saved = True
        for dest_key, payload in pending:
            write_lock = cls._async_write_locks[hash(dest_key) % len(cls._async_write_locks)]
            with write_lock:
                with cls._async_state_lock:
                    if cls._pending_payloads.get(dest_key) is not payload:
                        continue
                try:
                    cls._atomic_write(Path(dest_key), payload, keep_backup=True)
                except Exception:
                    _swallowed()
                    all_saved = False
                    continue
                with cls._async_state_lock:
                    if cls._pending_payloads.get(dest_key) is payload:
                        cls._pending_payloads.pop(dest_key, None)
        return all_saved

    @staticmethod
    def _atomic_write(destination: Path, payload: Mapping[str, Any], keep_backup: bool = True) -> Path:
        """tmp + fsync + os.replace (مع نسخة .bak من السابق)."""
        destination = Path(destination)
        destination_key = str(destination)
        file_lock = ProgressStore._atomic_file_locks[
            hash(destination_key) % len(ProgressStore._atomic_file_locks)
        ]
        # ليس كل مستدعٍ يمرّ عبر save/save_async: export_to والاختبارات
        # يستدعيان هذه الدالة مباشرة. لذلك يقفل القفل هنا مرحلة النسخة
        # الاحتياطية والاستبدال فقط؛ أما إنشاء وكتابة staging file فتبقيان خارج
        # القفل حتى لا يمنع اختبار/خيط آخر من فتح ملفه المؤقت المستقل.
        destination.parent.mkdir(parents=True, exist_ok=True)
        # اسم مؤقت ثابت كان يجعل عمليتي حفظ خلفيتين تكتبان في الملف نفسه؛
        # إحداهما قد تستبدله بينما الأخرى ما زالت تكتب فتضيع اللقطة أو تتلف.
        fd, temporary_name = tempfile.mkstemp(
            prefix="." + destination.name + ".", suffix=".tmp", dir=str(destination.parent)
        )
        temporary = Path(temporary_name)
        backup = Path(str(destination) + ".bak")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            # على Windows قد يفشل os.replace أو copy2 إذا تزامنت عمليتا
            # MoveFileEx على الوجهة نفسها؛ staging files بقيت مستقلة أعلاه.
            with file_lock:
                if keep_backup and destination.exists():
                    try:
                        shutil.copy2(destination, backup)
                    except OSError:
                        pass
                os.replace(temporary, destination)
            return destination
        finally:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass

    def delete(self, file_path: str | os.PathLike[str], extra_path: str | os.PathLike[str] | None = None) -> None:
        """Remove the active source's checkpoint after an explicit discard."""
        paths = [self.path_for(file_path), *self._legacy_paths(file_path)]
        if extra_path:
            paths.append(Path(extra_path))
        for path in paths:
            dest_key = str(path)
            with ProgressStore._async_state_lock:
                self._pending_payloads.pop(dest_key, None)
                self._json_cache.pop(dest_key, None)
            write_lock = ProgressStore._async_write_locks[
                hash(dest_key) % len(ProgressStore._async_write_locks)
            ]
            with write_lock:
                for candidate in (path, Path(str(path) + ".bak")):
                    try:
                        candidate.unlink()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        pass

    # ── نقل التقدم بين الأجهزة / نسخة احتياطية يدوية ──────────────────
    def export_to(self, destination: str | os.PathLike[str], file_path: str | os.PathLike[str],
                  entries: list[dict[str, Any]], identity: Mapping[str, Any] | None = None) -> Path:
        """يكتب لقطة التقدم الحالية في ملف يختاره المستخدم (نفس صيغة .gtp_progress)."""
        identity = dict(identity or self.identity_for(file_path))
        payload = self._snapshot(entries, str(file_path), identity)
        return self._atomic_write(Path(destination), payload, keep_backup=False)

    @staticmethod
    def read_file(path: str | os.PathLike[str]) -> Optional[dict[str, Any]]:
        """يقرأ ملف تقدم مُصدَّراً؛ None إن لم يكن ملف تقدم صالحاً."""
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("translations"), Mapping):
            return None
        return data

    def discard(self, file_path: str | os.PathLike[str], extra_path: str | os.PathLike[str] | None = None) -> Optional[Path]:
        """«ابدأ من جديد»: لا حذف نهائي — يُنقل التقدم إلى ‎.discarded‎ (آخر نسخة فقط) لاستعادته يدوياً."""
        primary = self.path_for(file_path)
        archived: Optional[Path] = None
        candidates = [primary, *self._legacy_paths(file_path)]
        if extra_path:
            candidates.append(Path(extra_path))
        for path in candidates:
            dest_key = str(path)
            # ألغِ أولاً اللقطة المعلّقة حتى لا يعيد خيط قديم إنشاء الملف بعد
            # نقله إلى .discarded، ثم انتظر أي كتابة بدأت فعلاً قبل الحذف.
            with ProgressStore._async_state_lock:
                self._pending_payloads.pop(dest_key, None)
                self._json_cache.pop(dest_key, None)
            write_lock = ProgressStore._async_write_locks[
                hash(dest_key) % len(ProgressStore._async_write_locks)
            ]
            with write_lock:
                moved = False
                if archived is None and path.exists():
                    target = Path(str(primary) + ".discarded")
                    try:
                        os.replace(path, target)
                        archived = target
                        moved = True
                    except OSError:
                        pass
                if not moved:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                try:
                    Path(str(path) + ".bak").unlink()
                except OSError:
                    pass
        return archived


def snapshot_mismatch(data: Mapping[str, Any], entries: list[dict[str, Any]]) -> str:
    """سبب يستدعي سؤال المستخدم قبل الاستكمال (تغيّر عدد الأسطر أو نصوص الأصل)، أو "" للاستكمال الصامت."""
    saved = int(data.get("entry_count") or 0)
    reasons: list[str] = []
    if saved and saved != len(entries):
        reasons.append("عدد الأسطر تغيّر: المحفوظ {:,} والحالي {:,}.".format(saved, len(entries)))

    translations = data.get("translations") or {}
    version = int(data.get("version") or 1)
    if version >= 3 and isinstance(translations, Mapping):
        changed_n = 0
        for sidx, item in translations.items():
            if not isinstance(item, Mapping):
                continue
            try:
                i = int(sidx)
            except (TypeError, ValueError):
                continue
            sval = item.get("value", "")
            if sval and 0 <= i < len(entries):
                cval = entries[i].get("value", "")
                if sval != cval:
                    changed_n += 1
        if changed_n and not reasons:
            reasons.append("تغيّر النص الأصلي أو ترتيب الأسطر في {:,} موضع.".format(changed_n))
    return " ".join(reasons)


def _readable(entry: Mapping[str, Any], translated: Any) -> str | None:
    """النص المقروء لسطر مجهّز للعبة (أشكال عرض مقلوبة)، أو None إن لم يكن مجهّزاً."""
    if not isinstance(translated, str) or not translated:
        return None
    try:
        from utils import game_arabic as GA
    except Exception:                                  # noqa: BLE001
        _swallowed()
        return None
    if GA.state(translated) != GA.PREPARED:
        return None
    if entry.get(GA.PREPARED_KEY) == translated and entry.get(GA.LOGICAL_KEY):
        return entry[GA.LOGICAL_KEY]
    return GA.unprepare(translated)


def apply_snapshot(
    entries: list[dict[str, Any]],
    data: Mapping[str, Any],
    *,
    mark_changed: bool = False,
    tm: Any = None,
    game_name: str = "",
    source_lang: str = "en",
    target_lang: str = "ar",
) -> dict[str, int]:
    """يطبّق لقطة تقدم على الأسطر الحالية.

    `tm` (اختياري، مع `mark_changed`): ترجمات الأسطر التي حُذفت من الملف الجديد تُحفظ
    فيها بدل أن تضيع عند أول حفظ للتقدم.

    التمريرة 1: بالفهرس مع التحقق من نص السطر (الإصدار 3+).
    التمريرة 2: الفهرس تغيّر ⇒ نفس (المفتاح، النص) أو نفس النص.
    التمريرة 3 (عند `mark_changed=True` — 63-02/63-04): الأسطر التي تغيّر نصها الأصلي
    تحتفظ بترجمتها السابقة مع حالة «🔶 تغيّر الأصل» وحقل `old_value` بدلاً من محوها بصمت.
    يُرجع {applied, realigned, wrong, changed}.
    """
    if mark_changed:
        try:
            from utils import game_update as GU
            plan = GU.build_update_plan(entries, data)
            res = GU.apply_update_plan(entries, plan, mark_changed=True,
                                       tm=tm, save_removed_to_tm=tm is not None,
                                       game_name=game_name, source_lang=source_lang,
                                       target_lang=target_lang)
            return {
                "removed": res["removed"],
                "tm_saved": res["tm_saved"],
                "applied": res["applied"],
                "realigned": res["realigned"],
                "wrong": res["changed_marked"] + res["removed"],
                "changed": res["changed_marked"],
            }
        except Exception:
            _swallowed()

    translations = data.get("translations") or {}
    version = int(data.get("version") or 1)
    applied = realigned = wrong = 0
    used: set[int] = set()
    pending = []

    def _apply(target: int, saved: Mapping[str, Any]) -> bool:
        tr = saved.get("translated", "")
        st = saved.get("status", "")
        if tr or st in ("⏭️", "skip"):
            entries[target]["translated"] = tr
            entries[target]["status"] = st
            if saved.get("old_value"):
                entries[target]["old_value"] = saved["old_value"]
            return True
        return False

    for sidx, saved in translations.items():
        if not isinstance(saved, Mapping):
            continue
        try:
            i = int(sidx)
        except (TypeError, ValueError):
            continue
        saved_val = saved.get("value", "")
        if 0 <= i < len(entries):
            current_val = entries[i].get("value", "")
            if not (version >= 3 and saved_val and saved_val != current_val):
                used.add(i)
                if _apply(i, saved):
                    applied += 1
                continue
        pending.append(saved)

    if pending:
        by_kv: dict[tuple, list[int]] = {}
        by_val: dict[str, list[int]] = {}
        for j, ent in enumerate(entries):
            by_kv.setdefault((ent.get("key", ""), ent.get("value", "")), []).append(j)
            by_val.setdefault(ent.get("value", ""), []).append(j)
        for saved in pending:
            saved_val = saved.get("value", "")
            target = None
            if version >= 3 and saved_val:
                for j in by_kv.get((saved.get("key", ""), saved_val), []):
                    if j not in used:
                        target = j
                        break
                if target is None:
                    for j in by_val.get(saved_val, []):
                        if j not in used:
                            target = j
                            break
            if target is None:
                wrong += 1
                continue
            used.add(target)
            if _apply(target, saved):
                applied += 1
                realigned += 1
    return {"applied": applied, "realigned": realigned, "wrong": wrong, "changed": 0}

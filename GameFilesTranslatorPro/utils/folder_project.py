#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
وضع «المشروع متعدد الملفات» (Multi-File Folder Project) — نواة خالصة بلا اعتماد على Qt.

يتيح التعامل مع مجلد كامل من ملفات اللعبة (مثل RPG Maker `data/Map*.json`،
أو Ren'Py `game/tl/arabic/*.rpy`، أو مجلدات JSON/CSV/XML/PO/Strings) بوصفه
مشروعاً واحداً مترابطاً:
  • اكتشاف وترتيب طبيعي ذكي لملفات المجلد (`Map001` ثم `Map002` ... ثم `Map010`).
  • قراءة تقدّم كل ملف فوراً من `ProgressStore` أو بحساب سريع لعدد الأسطر.
  • البحث والاستبدال عبر جميع ملفات المجلد دفعةً واحدة (`search_across_project` / `replace_across_project`).
  • فحص اتساق وتوحيد الترجمة عبر ملفات المجلد (`find_cross_file_inconsistencies`)
    لاكتشاف الجمل المتطابقة المترجمة بطرق مختلفة بين ملف وآخر وتوحيدها بنقرة واحدة.
  • تصدير تقرير حالة المشروع متعدد الملفات (Markdown / CSV / JSON).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import csv
import io
import json
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from utils.status import Status, get as status_get, is_source_changed
from file_handlers import (
    ARCHIVE_EXTS,
    HANDLER_FACTORIES,
    handler_for_path as _registry_handler_for_path,
)

# الامتدادات المدعومة افتراضياً في مشاريع المجلدات
# مصدر واحد: قائمة الامتدادات المفتوحة في السجل هي نفسها المتاحة لفحص المجلد
DEFAULT_SUPPORTED_EXTS: Set[str] = set(HANDLER_FACTORIES)

# المجلدات واللواحق المستثناة عند فحص مجلد لعبة
IGNORED_DIRS: Set[str] = {
    ".git", ".svn", ".hg", "__pycache__", ".pytest_cache", "node_modules",
    ".venv", "venv", ".idea", ".vscode",
}

IGNORED_SUFFIXES: Tuple[str, ...] = (
    ".bak", ".gtp_progress", ".discarded", ".unreadable", ".tmp",
)

# الصيغ الثنائية الثقيلة التي لا نفكّها تلقائياً أثناء الفحص الأولي السريع إلا عند فتحها
HEAVY_BINARY_EXTS: Set[str] = set(ARCHIVE_EXTS)

_NATURAL_SPLIT_RE = re.compile(r"(\d+)")


def natural_sort_key(text: str) -> List[Any]:
    """مفتاح ترتيب طبيعي يجعل `Map2.json` قبل `Map10.json`."""
    parts = _NATURAL_SPLIT_RE.split((text or "").replace("\\", "/").lower())
    return [int(p) if p.isdigit() else p for p in parts]


def supported_extensions(custom_patterns_path: Optional[str] = None) -> Set[str]:
    """يرجع مجموعة الامتدادات المدعومة شاملةً أنماط المستخدم المفعّلة."""
    exts = set(DEFAULT_SUPPORTED_EXTS)
    if custom_patterns_path:
        try:
            from utils.custom_patterns import load_patterns, is_enabled, extensions_of
            exts |= {
                e.lower()
                for p in load_patterns(custom_patterns_path)
                if is_enabled(p)
                for e in extensions_of(p)
            }
        except Exception:
            _swallowed()
    return exts


def compute_entries_counts(entries: Sequence[Mapping[str, Any]]) -> Tuple[int, int, int]:
    """يحسب `(total, done, fuzzy)` لقائمة أسطر."""
    total = len(entries)
    done = 0
    fuzzy = 0
    for e in entries:
        st = status_get(e)
        tr = str(e.get("translated", "") or "").strip()
        if st == Status.SKIP or (st.is_final and tr):
            done += 1
        elif st == Status.FUZZY or is_source_changed(e):
            fuzzy += 1
    return total, done, fuzzy


def get_handler_for_path(path: str):
    """يُرجع المعالج المناسب لامتداد/محتوى الملف عبر السجل الموحّد `file_handlers`."""
    try:
        return _registry_handler_for_path(path)
    except ValueError:
        return None
    except Exception:
        _swallowed()
        return None


_RAW_ENTRIES_CACHE: Dict[str, Tuple[int, int, List[Dict[str, Any]]]] = {}


def load_entries_for_path(
    path: str,
    *,
    progress_store: Any = None,
    custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
) -> Optional[List[Dict[str, Any]]]:
    """يحمل أسطر ملف مع ذاكرة مؤقتة سريعة وتطبيق تقدمه المحفوظ في `ProgressStore` إن وُجد."""
    entries: Optional[List[Dict[str, Any]]] = None
    norm_p = os.path.normcase(os.path.abspath(path)) if path else ""
    stat_key: Optional[Tuple[int, int]] = None
    if norm_p:
        try:
            st = os.stat(path)
            stat_key = (
                int(getattr(st, "st_mtime_ns", st.st_mtime * 1_000_000_000)),
                int(st.st_size),
            )
            cached = _RAW_ENTRIES_CACHE.get(norm_p)
            if cached is not None and cached[0] == stat_key[0] and cached[1] == stat_key[1]:
                entries = [dict(e) for e in cached[2]]
        except OSError:
            stat_key = None

    if entries is None and custom_loader is not None:
        try:
            entries = custom_loader(path)
        except Exception:
            _swallowed()
            entries = None
    if entries is None:
        try:
            handler = get_handler_for_path(path)
            if handler is not None:
                loaded = handler.load(path)
                entries = loaded[0] if isinstance(loaded, tuple) else loaded
        except Exception:
            _swallowed()
            entries = None
    if not isinstance(entries, list):
        return None

    if stat_key is not None:
        # حدّث أيضاً قيمة قديمة بعد تغيّر الملف؛ شرط «المفتاح غير موجود» كان
        # يترك النسخة القديمة إلى الأبد ويجبر كل قراءة لاحقة على إعادة التحميل.
        if norm_p not in _RAW_ENTRIES_CACHE and len(_RAW_ENTRIES_CACHE) >= 192:
            _RAW_ENTRIES_CACHE.pop(next(iter(_RAW_ENTRIES_CACHE)), None)
        _RAW_ENTRIES_CACHE[norm_p] = (stat_key[0], stat_key[1], [dict(e) for e in entries])

    if progress_store is not None:
        try:
            from utils.progress_store import apply_snapshot, snapshot_mismatch
            rec = (
                progress_store.find_exact(path)
                if hasattr(progress_store, "find_exact")
                else progress_store.find_for_update(path, entries=entries)
            )
            # لا نستخدم مطابقة البصمة بين ملفات المشروع: قد يتطابق ملفان
            # مستقلان ويحتاجان تقدمين مختلفين.
            if rec is not None and rec.data.get("translations"):
                has_diff = bool(snapshot_mismatch(rec.data, entries))
                apply_snapshot(entries, rec.data, mark_changed=has_diff)
        except Exception:
            _swallowed()
    return entries


# ══════════════════════════════════════════════════════════════════
#  تمثيل ملف داخل المشروع متعدد الملفات
# ══════════════════════════════════════════════════════════════════

@dataclass
class ProjectFileItem:
    path: str
    rel_path: str
    folder: str
    name: str
    ext: str
    size: int = 0
    total: int = 0
    done: int = 0
    fuzzy: int = 0
    scanned: bool = False
    modified: bool = False
    cache_revision: int = 0  # يُزاد بعد تعديل جماعي محفوظ لإبطال نسخة الجلسة القديمة
    error: str = ""          # سبب تعذّر قراءة الملف (تالف/مقطوع) — يظهر في لوحة المجلد

    @property
    def pct(self) -> int:
        if self.total <= 0:
            return 0
        return int(round(min(1.0, max(0.0, self.done / self.total)) * 100))

    @property
    def remaining(self) -> int:
        return max(0, self.total - self.done)

    @property
    def subfolder(self) -> str:
        return self.folder

    @property
    def status(self) -> str:
        return self.state

    @property
    def state(self) -> str:
        """حالة الملف: `complete` | `in_progress` | `empty` | `error` | `untranslated`."""
        if self.error and self.total == 0:
            return "error"       # ملف تالف ليس «بلا نصوص»: المستخدم يجب أن يعرف أنه لم يُقرأ
        if self.scanned and self.total == 0:
            return "empty"
        if self.total > 0 and self.done >= self.total:
            return "complete"
        if self.done > 0 or self.fuzzy > 0:
            return "in_progress"
        return "untranslated"

    @property
    def state_label_ar(self) -> str:
        st = self.state
        if st == "complete":
            return "مكتمل"
        if st == "in_progress":
            return f"قيد الترجمة ({self.pct}%)"
        if st == "error":
            return "تعذّرت قراءته"
        if st == "empty":
            return "بلا نصوص"
        return "غير مترجم"


@dataclass
class FolderSearchMatch:
    """نتيجة مطابقة بحث عبر ملفات المجلد."""
    file_path: str
    rel_path: str
    entry_index: int
    key: str
    source: str
    translated: str
    status: str = ""


@dataclass
class CrossFileInconsistency:
    """جملة إنجليزية واحدة تُرجمت بأكثر من ترجمة عربية عبر ملفات المجلد."""
    source: str
    variants: Dict[str, List[Tuple[str, int, str]]] = field(default_factory=dict)
    # variants: {arabic_translation: [(file_path, entry_index, rel_path), ...]}

    @property
    def original(self) -> str:
        return self.source

    @property
    def preferred_translation(self) -> str:
        if not self.variants:
            return ""
        return max(self.variants.items(), key=lambda kv: len(kv[1]))[0]

    @property
    def variant_count(self) -> int:
        return len(self.variants)

    @property
    def total_occurrences(self) -> int:
        return sum(len(v) for v in self.variants.values())


# ══════════════════════════════════════════════════════════════════
#  كائن المشروع متعدد الملفات (FolderProject)
# ══════════════════════════════════════════════════════════════════

class FolderProject:
    """يدير مجلداً كاملاً من ملفات الترجمة ويتتبّع تقدم كل ملف والبحث الجماعي."""

    def __init__(self, root_dir: str, files: Optional[List[ProjectFileItem]] = None):
        self.root_dir: str = os.path.abspath(root_dir) if root_dir else ""
        self.name: str = os.path.basename(self.root_dir.rstrip("\\/")) or self.root_dir
        self.files: List[ProjectFileItem] = list(files or [])
        self.by_path: Dict[str, ProjectFileItem] = {
            os.path.normcase(os.path.abspath(f.path)): f for f in self.files
        }

    @classmethod
    def scan_folder(
        cls,
        root_dir: str,
        *,
        progress_store: Any = None,
        custom_patterns_path: Optional[str] = None,
        inspect_counts: bool = True,
        max_eager_files: int = 40,
        max_eager_bytes: int = 512 * 1024,
        max_eager_seconds: float = 0.045,
    ) -> "FolderProject":
        """يفحص مجلداً ويبني شجرة الملفات المدعومة مع إحصائيات التقدم لكل ملف."""
        root_abs = os.path.abspath(root_dir)
        exts = supported_extensions(custom_patterns_path)
        discovered: List[str] = []

        for dirpath, dirnames, filenames in os.walk(root_abs):
            # استثناء المجلدات المخفية ومجلدات النظام
            dirnames[:] = sorted(
                [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")],
                key=natural_sort_key,
            )
            for fn in filenames:
                low = fn.lower()
                if low.startswith(".") or low.endswith(IGNORED_SUFFIXES):
                    continue
                ext = os.path.splitext(low)[1]
                if ext == ".uexp" and os.path.isfile(os.path.join(dirpath, fn[:-5] + ".uasset")):
                    continue                      # زوج DataTable يُعرض مرة واحدة (باسم .uasset)
                if ext in exts:
                    discovered.append(os.path.join(dirpath, fn))

        discovered.sort(key=lambda p: natural_sort_key(os.path.relpath(p, root_abs)))

        items: List[ProjectFileItem] = []
        eager_loaded = 0
        t_start = time.perf_counter()
        find_fn = (
            getattr(progress_store, "find_exact", None)
            or getattr(progress_store, "find", None)
        ) if progress_store is not None else None

        for path in discovered:
            rel = os.path.relpath(path, root_abs).replace("\\", "/")
            folder = os.path.dirname(rel)
            if folder == ".":
                folder = ""
            name = os.path.basename(path)
            ext = os.path.splitext(name)[1].lower()
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0

            total = done = fuzzy = 0
            scanned = False
            scan_error = ""

            # 1) قراءة فورية سريعة من ProgressStore إن وُجد تقدم محفوظ للملف
            if find_fn is not None:
                try:
                    rec = find_fn(path)
                    if rec is not None and isinstance(rec.data, Mapping):
                        total = int(rec.data.get("entry_count") or rec.data.get("total") or 0)
                        done = int(rec.data.get("done") or 0)
                        trs = rec.data.get("translations") or {}
                        if isinstance(trs, Mapping):
                            # يستوعب نقاط التقدم القديمة التي لم تحتسب المتخطّى مكتملًا.
                            records = [v for v in trs.values() if isinstance(v, Mapping)]
                            _, done, fuzzy = compute_entries_counts(records)
                        scanned = total > 0
                except Exception:
                    _swallowed()

            # 2) للملفات الخفيفة غير المحفوظ لها تقدم بعد، نحسب عدد أسطرها ضمن ميزانية زمنية قصيرة
            if (
                not scanned
                and inspect_counts
                and eager_loaded < max_eager_files
                and ext not in HEAVY_BINARY_EXTS
                and 0 < size <= max_eager_bytes
                and (eager_loaded == 0 or (time.perf_counter() - t_start) < max_eager_seconds)
            ):
                eager_loaded += 1
                try:
                    h = get_handler_for_path(path)
                    if h is not None:
                        loaded = h.load(path)
                        ents = loaded[0] if isinstance(loaded, tuple) else loaded
                        if isinstance(ents, list):
                            total, done, fuzzy = compute_entries_counts(ents)
                            scanned = True
                except Exception as exc:
                    _swallowed()
                    scan_error = str(exc).strip().splitlines()[0][:300] if str(exc).strip() \
                        else type(exc).__name__
                    scanned = True

            items.append(ProjectFileItem(
                path=path,
                rel_path=rel,
                folder=folder,
                name=name,
                ext=ext,
                size=size,
                total=total,
                done=done,
                fuzzy=fuzzy,
                scanned=scanned,
                error=scan_error,
            ))

        return cls(root_abs, items)

    def has_unscanned_files(self) -> bool:
        """هل توجد ملفات نصية لم يُحسب عدد أسطرها بعد؟"""
        return any(
            not f.scanned and f.ext not in HEAVY_BINARY_EXTS and 0 < f.size <= 5 * 1024 * 1024
            for f in self.files
        )

    def scan_next_unscanned(
        self,
        *,
        budget_seconds: float = 0.010,
        max_bytes: int = 5 * 1024 * 1024,
    ) -> List[ProjectFileItem]:
        """يفحص دفعة صغيرة من الملفات غير المفحوصة ضمن ميزانية زمنية قصيرة (بدون تجميد الواجهة)."""
        updated: List[ProjectFileItem] = []
        t0 = time.perf_counter()
        for fitem in self.files:
            if fitem.scanned or fitem.ext in HEAVY_BINARY_EXTS or not (0 < fitem.size <= max_bytes):
                continue
            fitem.scanned = True
            try:
                h = get_handler_for_path(fitem.path)
                if h is not None:
                    loaded = h.load(fitem.path)
                    ents = loaded[0] if isinstance(loaded, tuple) else loaded
                    if isinstance(ents, list):
                        fitem.total, fitem.done, fitem.fuzzy = compute_entries_counts(ents)
                        fitem.error = ""
            except Exception as exc:
                _swallowed()
                fitem.error = (str(exc).strip().splitlines()[0][:300] if str(exc).strip()
                               else type(exc).__name__)
            updated.append(fitem)
            if (time.perf_counter() - t0) >= budget_seconds:
                break
        return updated

    def get_item(self, file_path: str) -> Optional[ProjectFileItem]:
        if not file_path:
            return None
        key = os.path.normcase(os.path.abspath(file_path))
        return self.by_path.get(key)

    def update_from_entries(
        self,
        file_path: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        modified: Optional[bool] = None,
    ) -> Optional[ProjectFileItem]:
        """يحدّث إحصائيات ملف داخل المشروع فوراً من قائمة الأسطر النشطة."""
        item = self.get_item(file_path)
        if item is None:
            return None
        total, done, fuzzy = compute_entries_counts(entries)
        item.total = total
        item.done = done
        item.fuzzy = fuzzy
        item.scanned = True
        item.error = ""
        if modified is not None:
            item.modified = bool(modified)
            if modified:
                item.cache_revision += 1
        return item

    def next_incomplete_file(self, current_file: str = "") -> Optional[ProjectFileItem]:
        """يرجع الملف التالي في المجلد الذي لم تكتمل ترجمته بعد (مع الالتفاف للبداية)."""
        if not self.files:
            return None
        cur_idx = -1
        if current_file:
            cur_item = self.get_item(current_file)
            if cur_item is not None and cur_item in self.files:
                cur_idx = self.files.index(cur_item)

        n = len(self.files)
        for step in range(1, n + 1):
            cand = self.files[(cur_idx + step) % n]
            if cand.state in ("untranslated", "in_progress"):
                return cand
        return None

    def summary(self) -> Dict[str, int]:
        """ملخص إحصائي شامل للمجلد بأكمله."""
        total_files = len(self.files)
        completed_files = sum(1 for f in self.files if f.state == "complete")
        in_progress_files = sum(1 for f in self.files if f.state == "in_progress")
        untranslated_files = sum(1 for f in self.files if f.state == "untranslated")
        total_entries = sum(f.total for f in self.files)
        done_entries = sum(f.done for f in self.files)
        fuzzy_entries = sum(f.fuzzy for f in self.files)
        overall_pct = int(round(done_entries / total_entries * 100)) if total_entries > 0 else 0
        return {
            "total_files": total_files,
            "completed_files": completed_files,
            "in_progress_files": in_progress_files,
            "untranslated_files": untranslated_files,
            "total_entries": total_entries,
            "done_entries": done_entries,
            "fuzzy_entries": fuzzy_entries,
            "remaining_entries": max(0, total_entries - done_entries),
            "overall_pct": overall_pct,
        }

    # ══════════════════════════════════════════════════════════════
    #  البحث والاستبدال عبر جميع ملفات المجلد
    # ══════════════════════════════════════════════════════════════
    def search_across_project(
        self,
        query: str,
        *,
        in_source: bool = True,
        in_translated: bool = True,
        in_key: bool = False,
        case_sensitive: bool = False,
        whole_word: bool = False,
        use_regex: bool = False,
        active_file: str = "",
        active_entries: Optional[Sequence[Mapping[str, Any]]] = None,
        progress_store: Any = None,
        custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
        max_results: int = 2000,
    ) -> List[FolderSearchMatch]:
        """يبحث عن عبارة أو تعبير نمطي عبر جميع ملفات المجلد."""
        q = query or ""
        if not q:
            return []

        flags = 0 if case_sensitive else re.IGNORECASE
        if use_regex:
            try:
                pattern = re.compile(q, flags)
            except re.error:
                return []
        elif whole_word:
            pattern = re.compile(r"\b" + re.escape(q) + r"\b", flags)
        else:
            pattern = re.compile(re.escape(q), flags)

        active_norm = os.path.normcase(os.path.abspath(active_file)) if active_file else ""
        results: List[FolderSearchMatch] = []

        for fitem in self.files:
            fnorm = os.path.normcase(os.path.abspath(fitem.path))
            if active_norm and fnorm == active_norm and active_entries is not None:
                ents = active_entries
            else:
                if fitem.ext in HEAVY_BINARY_EXTS:
                    continue
                ents = load_entries_for_path(
                    fitem.path, progress_store=progress_store, custom_loader=custom_loader
                )
            if not ents:
                continue
            self.update_from_entries(fitem.path, ents)
            for idx, e in enumerate(ents):
                src = str(e.get("value", "") or "")
                tr = str(e.get("translated", "") or "")
                key = str(e.get("key", "") or "")
                matched = (
                    (in_source and bool(pattern.search(src)))
                    or (in_translated and bool(pattern.search(tr)))
                    or (in_key and bool(pattern.search(key)))
                )
                if matched:
                    results.append(FolderSearchMatch(
                        file_path=fitem.path,
                        rel_path=fitem.rel_path,
                        entry_index=idx,
                        key=key,
                        source=src,
                        translated=tr,
                        status=str(e.get("status", "") or ""),
                    ))
                    if len(results) >= max_results:
                        return results
        return results

    def _edit_across_project(self, transform, *, active_file="", active_entries=None,
                             progress_store=None, custom_loader=None, only_files=None):
        """كل ملف يُحضّر على نسخة؛ لا يُحسب نجاحاً ولا يغيّر الحيّ حتى يُحفظ.

        لا توجد معاملة ذرّية عابرة للملفات: يُعاد تفصيل الملفات الفاشلة للمستخدم.
        """
        active_norm = os.path.normcase(os.path.abspath(active_file)) if active_file else ""
        allowed = ({os.path.normcase(os.path.abspath(p)) for p in only_files}
                   if only_files is not None else None)
        result = {"files_changed": 0, "entries_changed": 0, "changed_paths": [],
                  "failed_files": [], "active_changed": False}
        for item in self.files:
            norm = os.path.normcase(os.path.abspath(item.path))
            if allowed is not None and norm not in allowed:
                continue
            active = bool(active_norm and norm == active_norm and active_entries is not None)
            if not active and item.ext in HEAVY_BINARY_EXTS:
                result["failed_files"].append({"path": item.path, "error": "حاوية لا يدعمها التعديل الجماعي"})
                continue
            try:
                entries = active_entries if active else load_entries_for_path(
                    item.path, progress_store=progress_store, custom_loader=custom_loader)
                if entries is None:
                    raise RuntimeError("تعذّرت قراءة الملف")
                if not entries:
                    continue
                working = [dict(e) for e in entries]
                hits = sum(1 for e in working if transform(e))
                if not hits:
                    continue
                if progress_store is None:
                    if not active:
                        raise RuntimeError("لا توجد وسيلة لحفظ تقدم الملف")
                elif not progress_store.save(item.path, working):
                    raise RuntimeError("لم تُكتب نقطة تقدم لهذا الملف")
                if active:
                    # لا نبدّل قاموس السطر: الواجهة والتراجع يمسكان هويته.
                    for current, saved in zip(entries, working):
                        for key in ("translated", "status", "old_value"):
                            if key in saved:
                                current[key] = saved[key]
                            else:
                                current.pop(key, None)
                    result["active_changed"] = True
                self.update_from_entries(item.path, working, modified=True)
                result["files_changed"] += 1
                result["entries_changed"] += hits
                result["changed_paths"].append(item.path)
            except Exception as exc:
                result["failed_files"].append({"path": item.path, "error": str(exc) or type(exc).__name__})
        return result

    def replace_across_project(
        self, find_text: str, replace_text: str, *, case_sensitive: bool = False,
        whole_word: bool = False, use_regex: bool = False,
        only_files: Optional[Iterable[str]] = None, active_file: str = "",
        active_entries: Optional[List[Dict[str, Any]]] = None, progress_store: Any = None,
        custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
    ) -> Dict[str, Any]:
        """استبدال مع تسجيل النجاح والفشل لكل ملف، دون ادعاء حفظ ما فشل."""
        empty = {"files_changed": 0, "entries_changed": 0, "changed_paths": [],
                 "failed_files": [], "active_changed": False}
        if not find_text:
            return empty
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(find_text if use_regex else
                                 (r"\b" + re.escape(find_text) + r"\b" if whole_word else re.escape(find_text)), flags)
        except re.error as exc:
            empty["failed_files"].append({"path": "", "error": "تعبير نمطي غير صالح: " + str(exc)})
            return empty

        def transform(e):
            # سطر متخطّى يعبّر عن قرار صريح بعدم تعديله.
            if status_get(e) == Status.SKIP:
                return False
            tr = str(e.get("translated", "") or "")
            if not tr:
                return False
            new_tr, count = pattern.subn(replace_text, tr)
            if not count or new_tr == tr:
                return False
            e["translated"], e["status"] = new_tr, "edited"
            e.pop("old_value", None)
            return True
        return self._edit_across_project(transform, active_file=active_file, active_entries=active_entries,
                                         progress_store=progress_store, custom_loader=custom_loader, only_files=only_files)

    # ══════════════════════════════════════════════════════════════
    #  فحص توحيد المصطلحات والجمل عبر ملفات المجلد
    # ══════════════════════════════════════════════════════════════
    def find_cross_file_inconsistencies(
        self,
        *,
        active_file: str = "",
        active_entries: Optional[Sequence[Mapping[str, Any]]] = None,
        progress_store: Any = None,
        custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
    ) -> List[CrossFileInconsistency]:
        """يكتشف الجمل الإنجليزية المتطابقة التي تُرجمت بأكثر من ترجمة عربية عبر ملفات المجلد."""
        active_norm = os.path.normcase(os.path.abspath(active_file)) if active_file else ""
        by_source: Dict[str, Dict[str, List[Tuple[str, int, str]]]] = defaultdict(lambda: defaultdict(list))

        for fitem in self.files:
            fnorm = os.path.normcase(os.path.abspath(fitem.path))
            if active_norm and fnorm == active_norm and active_entries is not None:
                ents = active_entries
            else:
                if fitem.ext in HEAVY_BINARY_EXTS:
                    continue
                ents = load_entries_for_path(
                    fitem.path, progress_store=progress_store, custom_loader=custom_loader
                )
            if not ents:
                continue
            self.update_from_entries(fitem.path, ents)
            for idx, e in enumerate(ents):
                src = str(e.get("value", "") or "").strip()
                tr = str(e.get("translated", "") or "").strip()
                st = str(e.get("status", "") or "")
                if not src or not tr or st in ("⏭️", "skip") or src == tr:
                    continue
                by_source[src][tr].append((fitem.path, idx, fitem.rel_path))

        out: List[CrossFileInconsistency] = []
        for src, variants in by_source.items():
            if len(variants) > 1:
                out.append(CrossFileInconsistency(source=src, variants=dict(variants)))
        out.sort(key=lambda item: (item.variant_count, item.total_occurrences), reverse=True)
        return out

    def unify_translation_across_project(
        self, source_text: str, chosen_translation: str, *, active_file: str = "",
        active_entries: Optional[List[Dict[str, Any]]] = None, progress_store: Any = None,
        custom_loader: Optional[Callable[[str], Optional[List[Dict[str, Any]]]]] = None,
    ) -> Dict[str, Any]:
        """توحيد الترجمات دون المساس بالأسطر المتخطاة مع إظهار إخفاقات الحفظ."""
        wanted_src, chosen = (source_text or "").strip(), (chosen_translation or "").strip()
        if not wanted_src or not chosen:
            return {"files_changed": 0, "entries_changed": 0, "changed_paths": [],
                    "failed_files": [], "active_changed": False}
        def transform(e):
            if status_get(e) == Status.SKIP:
                return False
            src = str(e.get("value", "") or "").strip()
            tr = str(e.get("translated", "") or "").strip()
            if src != wanted_src or tr == chosen:
                return False
            e["translated"], e["status"] = chosen, "edited"
            e.pop("old_value", None)
            return True
        return self._edit_across_project(transform, active_file=active_file, active_entries=active_entries,
                                         progress_store=progress_store, custom_loader=custom_loader)

    # ══════════════════════════════════════════════════════════════
    #  تصدير تقارير المشروع متعدد الملفات
    # ══════════════════════════════════════════════════════════════
    def to_markdown(self) -> str:
        s = self.summary()
        lines = [
            f"# تقرير مشروع المجلد: `{self.name}`",
            "",
            f"- **المسار:** `{self.root_dir}`",
            f"- **إجمالي الملفات:** {s['total_files']:,} (مكتمل: {s['completed_files']:,} · قيد الترجمة: {s['in_progress_files']:,} · غير مترجم: {s['untranslated_files']:,})",
            f"- **إجمالي الأسطر:** {s['done_entries']:,} / {s['total_entries']:,} ({s['overall_pct']}%)",
            "",
            "| الملف | الحالة | المترجم | الإجمالي | النسبة |",
            "|---|---|---:|---:|---:|",
        ]
        for f in self.files:
            lines.append(
                f"| `{f.rel_path}` | {f.state_label_ar} | {f.done:,} | {f.total:,} | {f.pct}% |"
            )
        return "\n".join(lines)

    def to_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["rel_path", "state", "done", "total", "fuzzy", "pct", "size_bytes"])
        for f in self.files:
            w.writerow([f.rel_path, f.state, f.done, f.total, f.fuzzy, f.pct, f.size])
        return buf.getvalue()

    def to_json(self) -> str:
        payload = {
            "project_name": self.name,
            "root_dir": self.root_dir,
            "summary": self.summary(),
            "files": [
                {
                    "rel_path": f.rel_path,
                    "state": f.state,
                    "done": f.done,
                    "total": f.total,
                    "fuzzy": f.fuzzy,
                    "pct": f.pct,
                    "size": f.size,
                }
                for f in self.files
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

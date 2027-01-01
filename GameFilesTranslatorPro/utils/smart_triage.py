#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Smart Pre-Translation File Triage & Non-Translatable Analyzer (pure Python, no Qt)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import re
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from utils.status import Status, get as get_status, is_source_changed

_ANY_LETTER_RE = re.compile(r"[A-Za-z\u0600-\u06FF\u0400-\u04FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")

# Placeholders / markup stripped before checking if any human words remain
_STRIP_TOKENS_RE = re.compile(
    r"<[^>]+>"                                  # <color=#fff>, </color>, <br>, <sprite=0>
    r"|⟪\d+⟫"                                    # internal protector lock tokens
    r"|\[\[[^\]]+\]\]"                           # [[var]]
    r"|\{\{[^}]+\}\}"                            # {{var}}
    r"|\{\d+(?:[:!,][^}]*)?\}"                   # {0}, {0:N2}, {0:00}
    r"|\{[A-Za-z_][A-Za-z0-9_.\-]*\}"            # {player_name}, {item.id}
    r"|\[/?(?:b|i|u|s|sub|sup|color(?:=[^\]]+)?|size(?:=[^\]]+)?|font(?:=[^\]]+)?|sprite[^\]]*|url[^\]]*|img[^\]]*|\d+)\]"
    r"|%(?:\([^)]+\))?[+\-#0 ]*(?:\d+|\*)?(?:\.\d+)?[hlL]?[sdifuxXoOgGc%]"
    r"|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"
    r"|\\[nrt0\"'\\]"
)

_URL_OR_EMAIL_RE = re.compile(
    r"^(?:(?:https?|ftp)://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)$",
    re.IGNORECASE,
)
_ASSET_EXT_RE = re.compile(
    r"^[^\s]+\.(?:png|jpe?g|webp|dds|tga|bmp|gif|svg|ico|wav|ogg|mp3|flac|aac|"
    r"mp4|webm|avi|mov|prefab|asset|mat|shader|fbx|obj|anim|controller|ttf|otf|"
    r"woff2?|json|xml|ya?ml|ini|cfg|lua|cs|py|jsx?|tsx?|cpp|h|hpp|dll|exe|so|"
    r"bin|dat|uasset|umap|locres|ab|pak)$",
    re.IGNORECASE,
)
_DEEP_PATH_RE = re.compile(
    r"^(?:\.\.?[/\\]|(?:Assets|Resources|StreamingAssets|Prefabs|Audio|SFX|BGM|"
    r"Textures|Materials|Shaders|Animations|UI|Fonts|Data|Scripts)[/\\][^\s]+|"
    r"[^\s/\\]+(?:[/\\][^\s/\\]+){2,})$",
    re.IGNORECASE,
)

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_RE = re.compile(r"^(?:#[0-9a-fA-F]{3,8}|0x[0-9a-fA-F]{2,16})$")
_VERSION_RE = re.compile(r"^[vV]\d+\.\d+(?:\.\d+)*(?:-[A-Za-z0-9.]+)?$")
_DOTTED_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+$")
_SNAKE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+$")
_CAMEL_ID_RE = re.compile(r"^(?:[a-z]{2,}[A-Z][A-Za-z0-9]*|[A-Za-z]{3,}\d{2,}[A-Za-z0-9]*)$")

_DEFAULT_TECH_KEY_PREFIXES = (
    "Shader/", "Shaders/", "Material/", "Materials/",
    "Texture/", "Textures/", "Prefab/", "Prefabs/",
    "Audio/", "SFX/", "BGM/", "Animation/", "Animations/",
    "Font/", "Fonts/", "Mesh/", "Meshes/", "MonoScript/",
    "ScriptableObject/", "__internal_",
    "DEBUG_", "TEST_", "TEMP_", "DEV_", "PROC_",
)

_DEFAULT_TECH_VAL_PREFIXES = (
    "DEBUG", "//", "# ", "##", "[DEV]", "FIXME", "TODO", "debug_", "test_", "TEMP",
)


@dataclass(frozen=True)
class TriageCategorySpec:
    cat_id: str
    title: str
    description: str
    default_checked: bool = True


TRIAGE_CATEGORIES: Tuple[TriageCategorySpec, ...] = (
    TriageCategorySpec(
        "empty_ws",
        "أسطر فارغة أو مسافات فقط",
        "أسطر لا تحتوي أي نص ظاهر (فراغات أو سطور جديدة فقط).",
        True,
    ),
    TriageCategorySpec(
        "numbers_symbols",
        "أرقام ورموز وعلامات ترقيم فقط",
        "قيم تحتوي أرقاماً أو نسباً أو رموزاً دون أي حروف لغوية (مثل 100% أو --- أو +25).",
        True,
    ),
    TriageCategorySpec(
        "tags_vars_only",
        "وسوم ومتغيرات برمجية فقط (بلا كلمات)",
        "أسطر مكوّنة بالكامل من متغيرات أو وسوم تنسيق مثل {0} / {1} أو %s أو <color>.",
        True,
    ),
    TriageCategorySpec(
        "paths_urls",
        "مسارات ملفات وروابط وبريد إلكتروني",
        "روابط إنترنت أو مسارات أصول اللعبة وملفات الصوت/الصور (مثل Assets/... أو .png).",
        True,
    ),
    TriageCategorySpec(
        "code_identifiers",
        "معرّفات برمجية وأسماء داخلية",
        "أسماء متغيرات ومفاتيح داخلية مثل snake_case أو camelCase أو UUID أو أكواد الألوان #HEX.",
        True,
    ),
    TriageCategorySpec(
        "technical_keys_rules",
        "مفاتيح تقنية وأصول أو قواعد تخطي",
        "أسطر تطابق بادئات المفاتيح/النصوص التقنية (مثل DEBUG_ أو Shader/ أو قواعدك المحفوظة).",
        True,
    ),
    TriageCategorySpec(
        "low_alpha_code",
        "سلاسل تقنية قليلة الحروف (<25% حروف)",
        "سلاسل طويلة يغلب عليها الأرقام والرموز البرمجية أكثر من الكلمات الطبيعية.",
        True,
    ),
    TriageCategorySpec(
        "short_single_ascii",
        "حرف إنجليزي مفرد (اختياري)",
        "حرف واحد فقط مثل x أو n — غير محدد تلقائياً لتراجعه بنفسك قبل التخطي.",
        False,
    ),
)

_CAT_SPECS: Dict[str, TriageCategorySpec] = {c.cat_id: c for c in TRIAGE_CATEGORIES}


@dataclass
class CategoryBucket:
    cat_id: str
    title: str
    description: str
    default_checked: bool
    indices: List[int] = field(default_factory=list)


@dataclass
class TriageSummary:
    total_entries: int
    already_done: int
    already_skipped: int
    active_candidates: int
    to_skip_count: int
    remaining_translatable: int
    unique_remaining: int
    duplicate_remaining: int
    reduction_pct: float


@dataclass
class TriageReport:
    total_entries: int
    already_done: int
    already_skipped: int
    active_candidates: int
    categories: List[CategoryBucket]
    category_of_entry: Dict[int, str]
    active_values: Dict[int, str]

    def category_map(self) -> Dict[str, CategoryBucket]:
        return {b.cat_id: b for b in self.categories}

    def selected_skip_indices(
        self,
        selected_cat_ids: Iterable[str],
        excluded_indices: Optional[Set[int]] = None,
        custom_indices: Optional[Iterable[int]] = None,
    ) -> List[int]:
        wanted = set(selected_cat_ids)
        excluded = excluded_indices or set()
        picked: Set[int] = set()
        for b in self.categories:
            if b.cat_id in wanted:
                for idx in b.indices:
                    if idx not in excluded:
                        picked.add(idx)
        if custom_indices:
            for idx in custom_indices:
                if idx not in excluded:
                    picked.add(idx)
        return sorted(picked)

    def summarize(
        self,
        selected_cat_ids: Iterable[str],
        excluded_indices: Optional[Set[int]] = None,
        custom_indices: Optional[Iterable[int]] = None,
    ) -> TriageSummary:
        skip_set = set(self.selected_skip_indices(selected_cat_ids, excluded_indices, custom_indices))
        rem_values: List[str] = []
        for idx, val in self.active_values.items():
            if idx not in skip_set:
                rem_values.append(val)
        remaining = len(rem_values)
        unique_rem = len(set(rem_values))
        dup_rem = max(0, remaining - unique_rem)
        to_skip = len(skip_set)
        base = self.active_candidates or 1
        reduction_pct = (to_skip / base) * 100.0 if self.active_candidates else 0.0
        return TriageSummary(
            total_entries=self.total_entries,
            already_done=self.already_done,
            already_skipped=self.already_skipped,
            active_candidates=self.active_candidates,
            to_skip_count=to_skip,
            remaining_translatable=remaining,
            unique_remaining=unique_rem,
            duplicate_remaining=dup_rem,
            reduction_pct=reduction_pct,
        )


def _is_entry_active(entry: dict, include_already_skipped: bool = False) -> Tuple[bool, str]:
    """Return `(is_active, kind)` where kind is 'done' | 'skip' | 'active'."""
    if entry.get("skip_translate"):
        return (include_already_skipped, "skip")
    st = get_status(entry)
    if st == Status.SKIP:
        return (include_already_skipped, "skip")
    tr = str(entry.get("translated", "") or "").strip()
    if st.is_final and tr:
        return (False, "done")
    if is_source_changed(entry) and tr:
        return (False, "done")
    if st == Status.NEW and tr:
        return (False, "done")
    return (True, "active")


def _extract_pattern_strings(items: Optional[Iterable[object]]) -> List[str]:
    out: List[str] = []
    for item in (items or ()):
        if isinstance(item, dict):
            pat = item.get("pattern", "")
        elif isinstance(item, str):
            pat = item
        else:
            continue
        if isinstance(pat, str) and pat.strip():
            out.append(pat)
    return out


def _compile_patterns(items: Optional[Iterable[object]]) -> Tuple[re.Pattern, ...]:
    compiled: List[re.Pattern] = []
    for pat in _extract_pattern_strings(items):
        try:
            compiled.append(re.compile(pat))
        except re.error:
            continue
    return tuple(compiled)


def classify_entry(
    entry: dict,
    *,
    val_prefixes: Tuple[str, ...] = _DEFAULT_TECH_VAL_PREFIXES,
    key_prefixes: Tuple[str, ...] = _DEFAULT_TECH_KEY_PREFIXES,
    custom_regexes: Tuple[re.Pattern, ...] = (),
    inline_regexes: Tuple[re.Pattern, ...] = (),
) -> Optional[str]:
    """Return primary non-translatable category ID for `entry`, or `None` if translatable."""
    val = str(entry.get("value", "") or "")
    stripped = val.strip()
    if not stripped:
        return "empty_ws"

    key = str(entry.get("key", "") or "").strip()
    asset = str(entry.get("asset", "") or "").strip()

    # Check explicit hex color/code literals before comment-prefix matching
    if _HEX_RE.match(stripped):
        return "code_identifiers"

    # Check explicit technical key/asset prefixes & configured skip prefixes first
    if key_prefixes:
        if any(key.startswith(p) for p in key_prefixes if p):
            return "technical_keys_rules"
        if asset and any(asset.startswith(p) for p in key_prefixes if p):
            return "technical_keys_rules"
    if val_prefixes and any(stripped.startswith(p) for p in val_prefixes if p):
        return "technical_keys_rules"
    if custom_regexes and any(rx.match(stripped) for rx in custom_regexes):
        return "technical_keys_rules"

    without_tags = _STRIP_TOKENS_RE.sub(" ", stripped)
    has_inline_match = without_tags != stripped
    if inline_regexes:
        for rx in inline_regexes:
            replaced = rx.sub(" ", without_tags)
            if replaced != without_tags:
                has_inline_match = True
                without_tags = replaced
    if has_inline_match and not _ANY_LETTER_RE.search(without_tags.strip()):
        return "tags_vars_only"

    if not _ANY_LETTER_RE.search(stripped):
        return "numbers_symbols"

    has_ws = any(ch.isspace() for ch in stripped)
    if not has_ws:
        if _URL_OR_EMAIL_RE.match(stripped) or _ASSET_EXT_RE.match(stripped) or _DEEP_PATH_RE.match(stripped):
            return "paths_urls"
        if (
            _UUID_RE.match(stripped)
            or _HEX_RE.match(stripped)
            or _VERSION_RE.match(stripped)
            or _DOTTED_ID_RE.match(stripped)
            or _SNAKE_ID_RE.match(stripped)
            or _CAMEL_ID_RE.match(stripped)
        ):
            return "code_identifiers"

    if len(stripped) > 5:
        alpha = sum(1 for ch in stripped if ch.isalpha())
        if alpha / len(stripped) < 0.25:
            return "low_alpha_code"

    if len(stripped) == 1 and stripped.isascii() and _ASCII_LETTER_RE.match(stripped):
        return "short_single_ascii"

    return None


def analyze_entries(
    entries: Sequence[dict],
    *,
    skip_prefixes: Optional[Sequence[str]] = None,
    skip_key_prefixes: Optional[Sequence[str]] = None,
    custom_patterns: Optional[Sequence[object]] = None,
    inline_tag_patterns: Optional[Sequence[object]] = None,
    include_already_skipped: bool = False,
    progress_cb: Optional[Callable[[int, int], bool]] = None,
) -> TriageReport:
    """Scan `entries` in a single fast pass and classify non-translatable candidates."""
    clean_vp = [p for p in (skip_prefixes or ()) if isinstance(p, str) and p]
    clean_kp = [p for p in (skip_key_prefixes or ()) if isinstance(p, str) and p]
    val_prefixes = tuple(dict.fromkeys([*_DEFAULT_TECH_VAL_PREFIXES, *clean_vp]))
    key_prefixes = tuple(dict.fromkeys([*_DEFAULT_TECH_KEY_PREFIXES, *clean_kp]))
    custom_tuple = _compile_patterns(custom_patterns)
    inline_tuple = _compile_patterns(inline_tag_patterns)

    buckets: Dict[str, List[int]] = {spec.cat_id: [] for spec in TRIAGE_CATEGORIES}
    category_of_entry: Dict[int, str] = {}
    active_values: Dict[int, str] = {}

    done_count = 0
    skip_count = 0
    active_count = 0
    total = len(entries)

    for idx, entry in enumerate(entries):
        if progress_cb is not None and idx % 4096 == 0:
            if progress_cb(idx, total) is False:
                break
        active, kind = _is_entry_active(entry, include_already_skipped=include_already_skipped)
        if kind == "done":
            done_count += 1
            continue
        if kind == "skip":
            skip_count += 1
            if not active:
                continue
        active_count += 1
        active_values[idx] = str(entry.get("value", "") or "").strip()

        cat = classify_entry(
            entry,
            val_prefixes=val_prefixes,
            key_prefixes=key_prefixes,
            custom_regexes=custom_tuple,
            inline_regexes=inline_tuple,
        )
        if cat is not None:
            buckets[cat].append(idx)
            category_of_entry[idx] = cat

    if progress_cb is not None:
        progress_cb(total, total)

    cat_list = [
        CategoryBucket(
            cat_id=spec.cat_id,
            title=spec.title,
            description=spec.description,
            default_checked=spec.default_checked,
            indices=buckets[spec.cat_id],
        )
        for spec in TRIAGE_CATEGORIES
    ]
    return TriageReport(
        total_entries=total,
        already_done=done_count,
        already_skipped=skip_count,
        active_candidates=active_count,
        categories=cat_list,
        category_of_entry=category_of_entry,
        active_values=active_values,
    )


def evaluate_custom_rule(
    entries: Sequence[dict],
    pattern_text: str,
    *,
    target: str = "value",
    mode: str = "prefix",
    case_sensitive: bool = False,
    active_only: bool = True,
) -> Tuple[List[int], str]:
    """Evaluate a user custom rule on `entries`. Returns `(matched_indices, error_message)`."""
    pat = (pattern_text or "").strip()
    if not pat:
        return [], "أدخل نص القاعدة أو التعبير النمطي أولاً."

    rx: Optional[re.Pattern] = None
    if mode == "regex":
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            rx = re.compile(pat, flags)
        except re.error as exc:
            return [], f"تعبير نمطي غير صالح: {exc}"

    needle = pat if case_sensitive else pat.lower()

    def _hit(text: str) -> bool:
        if not text:
            return False
        if rx is not None:
            return bool(rx.search(text))
        hay = text if case_sensitive else text.lower()
        if mode == "prefix":
            return hay.lstrip().startswith(needle)
        if mode == "suffix":
            return hay.rstrip().endswith(needle)
        return needle in hay

    matched: List[int] = []
    for i, entry in enumerate(entries):
        if active_only:
            active, _kind = _is_entry_active(entry, include_already_skipped=False)
            if not active:
                continue
        val = str(entry.get("value", "") or "")
        key = str(entry.get("key", "") or "")
        if target == "value":
            ok = _hit(val)
        elif target == "key":
            ok = _hit(key)
        else:
            ok = _hit(val) or _hit(key)
        if ok:
            matched.append(i)
    return matched, ""


def apply_triage_skip(entries: Sequence[dict], indices: Iterable[int]) -> List[int]:
    """Mark `indices` as skipped (`⏭️`) while copying `value` into `translated`. Returns changed indices."""
    changed: List[int] = []
    n = len(entries)
    for idx in sorted(set(indices)):
        if not (0 <= idx < n):
            continue
        e = entries[idx]
        val = e.get("value", "")
        if e.get("status") == Status.SKIP.value and e.get("translated") == val:
            continue
        e["translated"] = val
        e["status"] = Status.SKIP.value
        changed.append(idx)
    return changed


def build_triage_report_text(
    report: TriageReport,
    selected_cat_ids: Iterable[str],
    summary: TriageSummary,
    file_path: str = "",
    custom_rules_info: Sequence[Tuple[str, int]] = (),
) -> str:
    """Format a Markdown summary report of the pre-translation file analysis."""
    lines = ["# تقرير الفرز الذكي قبل الترجمة"]
    if file_path:
        lines.append(f"- **الملف:** `{file_path}`")
    lines.extend([
        f"- **إجمالي الأسطر:** {report.total_entries:,}",
        f"- **مترجم مسبقاً:** {report.already_done:,}",
        f"- **متخطّى مسبقاً:** {report.already_skipped:,}",
        f"- **الأسطر النشطة المفحوصة:** {report.active_candidates:,}",
        f"- **المرشّح للتخطي (⏭️):** {summary.to_skip_count:,} ({summary.reduction_pct:.1f}%)",
        f"- **المتبقي للترجمة الفعلية:** {summary.remaining_translatable:,} (فريد: {summary.unique_remaining:,} · مكرر: {summary.duplicate_remaining:,})",
        "",
        "## تفاصيل الفئات",
        "| الفئة | العدد | مختارة للتخطي |",
        "|---|---:|:---:|",
    ])
    selected = set(selected_cat_ids)
    for b in report.categories:
        mark = "✓" if b.cat_id in selected else "—"
        lines.append(f"| {b.title} | {len(b.indices):,} | {mark} |")
    if custom_rules_info:
        lines.extend(["", "## قواعد مخصصة"])
        for label, count in custom_rules_info:
            lines.append(f"- **{label}**: {count:,} سطر")

    # Top repeated untranslated phrases preview (helpful on 100k files)
    if report.active_values:
        counts = Counter(v for v in report.active_values.values() if v)
        top = [(txt, cnt) for txt, cnt in counts.most_common(15) if cnt > 1]
        if top:
            lines.extend(["", "## أكثر النصوص تكراراً داخل المتبقي"])
            for txt, cnt in top:
                short = txt.replace("\n", " ")[:60]
                lines.append(f"- `{short}` — **{cnt:,}** مرة")
    return "\n".join(lines) + "\n"

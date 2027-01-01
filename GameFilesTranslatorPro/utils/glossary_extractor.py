#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Automatic Game Glossary Extractor from loaded project entries (pure Python, no Qt)."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from utils.status import Status

_SKIP_STATUS_RAW = frozenset({Status.SKIP.value, "⏭", "skip", "skipped"})

_STRIP_TAGS_RE = re.compile(
    r"<[^>]+>|⟪\d+⟫|\[\[[^\]]+\]\]|\{\{[^}]+\}\}|\{\d+(?:[:!,][^}]*)?\}"
    r"|\{[A-Za-z_][A-Za-z0-9_.\-]*\}|\[/?[A-Za-z0-9_=#/:\- ]+\]"
    r"|%(?:\([^)]+\))?[+\-#0 ]*(?:\d+|\*)?(?:\.\d+)?[hlL]?[sdifuxXoOgGc%]"
    r"|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\\[nrt]"
)

_MULTI_CAP_RE = re.compile(
    r"\b([A-Z][a-zA-Z'’\-]{1,}(?:\s+(?:of|the|and|for|in|to)\s+|\s+)[A-Z][a-zA-Z'’\-]{1,}"
    r"(?:\s+(?:of|the|and)\s+[A-Z][a-zA-Z'’\-]{1,}|\s+[A-Z][a-zA-Z'’\-]{1,}){0,2})\b"
)
_CAP_WORD_RE = re.compile(r"\b([A-Z][a-zA-Z'’\-]{2,})\b")
_ACRONYM_RE = re.compile(r"\b([A-Z]{2,6})\b")
_HAS_UPPER_RE = re.compile(r"[A-Z]")
_HAS_ALPHA_RE = re.compile(r"[A-Za-z]")
_TWO_UPPER_RE = re.compile(r"[A-Z].*[A-Z]")
_ADJ_UPPER_RE = re.compile(r"[A-Z]{2}")
_STANDALONE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9'’\- ]{1,30}$")
_CODE_SNAKE_OR_CAMEL_RE = re.compile(r"^(?:.*_.*|[a-z]{2,}[A-Z].*|[A-Za-z]+\d{2,}.*)$")
_TAG_HINT_CHARS = ("<", "{", "[", "%", "$", "\\", "⟪")
_BOUNDARY_CHARS = frozenset(".!?:\n\r\t\"“([")
_ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064A]")

# Arabic words starting with bare ا+ل where ال is NOT a removable definite article
# (fixed pronouns/demonstratives, Allah, ordinals, and Form-I/VIII imperative verbs)
_KEEP_AL_WORDS = frozenset({
    "الله", "اللهم", "الآن", "الذي", "التي", "الذين", "اللواتي", "اللائي",
    "اللتان", "اللذان", "الكل", "الجميع", "التالي", "التالية", "السابق", "السابقة",
    "الأول", "الأولى", "الأخير", "الأخيرة", "الآخر", "الأخرى",
    "العب", "العبوا", "التقط", "التقطوا", "التزم", "التزموا", "التحق",
    "التف", "التفّ", "التقى", "التمس", "التهم", "التوى", "التجأ", "الحق",
})
_KEEP_AL_ENGLISH = frozenset({
    "next", "previous", "main menu", "main quest", "please wait",
    "return to main menu", "inventory full", "save game", "quit game",
})


def strip_redundant_al(source: str, arabic: str) -> str:
    """Remove redundant Arabic definite article (الـ) from standalone extracted terms.

    Safe rules:
    - Never alters translations when English source starts with 'the ' or is a fixed definite expression.
    - Never alters non-article words starting with أ/إ/آ + ل (ألماس، ألوان، إلغاء، آلة) or protected words.
    - For 1-word Arabic translations ('الحصاد' -> 'حصاد', 'التعدين' -> 'تعدين'), strips leading 'ال'.
    - For 2-word definite noun+adjective pairs where BOTH words start with 'ال' ('السيف الحديدي' -> 'سيف حديدي'),
      strips 'ال' from both, while leaving iḍāfa phrases ('جرعة الصحة', 'ملك الظلال') untouched.
    """
    ar = " ".join(str(arabic or "").split())
    if not ar or not _ARABIC_LETTER_RE.search(ar):
        return ar
    src_low = " ".join(str(source or "").split()).lower()
    if src_low.startswith("the ") or src_low in _KEEP_AL_ENGLISH:
        return ar
    if any(prep in src_low for prep in (" of the ", " in the ", " to the ", " from the ")):
        return ar

    words = ar.split()
    if len(words) == 1:
        w = words[0]
        if w.startswith("ال") and w not in _KEEP_AL_WORDS:
            bare = w[2:]
            if len(bare) >= 2 and _ARABIC_LETTER_RE.search(bare):
                return bare
        return ar

    if len(words) == 2 and all(
        w.startswith("ال") and w not in _KEEP_AL_WORDS and len(w[2:]) >= 2 and _ARABIC_LETTER_RE.search(w[2:])
        for w in words
    ):
        return f"{words[0][2:]} {words[1][2:]}"

    return ar

# Common English words that appear capitalized at starts of lines/titles or mid-dialogue
_COMMON_NON_TERMS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "for", "with", "from",
    "into", "onto", "over", "under", "about", "after", "before", "when", "where", "while",
    "what", "which", "who", "whom", "whose", "why", "how", "all", "any", "both", "each",
    "few", "more", "most", "other", "some", "such", "no", "nor", "not", "only", "own",
    "same", "so", "than", "too", "very", "can", "will", "just", "should", "could", "would",
    "may", "might", "must", "shall", "have", "has", "had", "having", "do", "does", "did",
    "are", "was", "were", "been", "being", "is", "am", "be", "you", "your", "yours",
    "they", "them", "their", "theirs", "he", "him", "his", "she", "her", "hers", "we",
    "us", "our", "ours", "it", "its", "this", "that", "these", "those", "there", "here",
    "yes", "ok", "okay", "please", "thank", "thanks", "sorry", "hello", "hey", "hi",
    "good", "bad", "great", "best", "new", "old", "first", "last", "next", "back",
    "open", "close", "save", "load", "exit", "quit", "play", "start", "stop", "pause",
    "resume", "cancel", "confirm", "continue", "skip", "reset", "delete", "remove",
    "add", "edit", "select", "none", "true", "false", "null", "undefined", "error",
    "warning", "info", "note", "help", "settings", "options", "menu", "home", "page",
    "press", "click", "hold", "wait", "loading", "ready", "done", "complete", "failed",
    "never", "always", "often", "sometimes", "maybe", "perhaps", "now", "today",
    "tomorrow", "yesterday", "morning", "night", "day", "week", "month", "year",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "june", "july", "august", "september",
    "october", "november", "december", "god", "lord", "sir", "mr", "mrs", "ms", "dr",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "chapter", "part", "act", "scene", "level", "stage", "mode", "type", "name", "id",
}

CATEGORY_LABELS_AR = {
    "proper_noun": "اسم علم / شخصية / مكان",
    "multi_cap":   "مصطلح مركّب / لقب / أداة",
    "short_label": "عنصر واجهة / مهارة متكرر",
    "acronym":     "اختصار لعبة",
}

_CAT_PRIORITY = {
    "proper_noun": 4,
    "multi_cap":   3,
    "acronym":     2,
    "short_label": 1,
}


@dataclass
class ExtractedTerm:
    term: str
    category: str
    count: int
    mid_sentence_count: int = 0
    standalone_count: int = 0
    suggested_translation: str = ""
    samples: List[str] = field(default_factory=list)
    sample_keys: List[str] = field(default_factory=list)

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS_AR.get(self.category, self.category)


def _clean_source(text: str) -> str:
    if not text:
        return ""
    if any(ch in text for ch in _TAG_HINT_CHARS):
        text = _STRIP_TAGS_RE.sub(" ", text)
    if "  " in text or "\n" in text or "\r" in text or "\t" in text:
        return " ".join(text.split())
    return text.strip()


def _is_mid_sentence(text: str, pos: int) -> bool:
    if pos <= 0:
        return False
    j = pos - 1
    while j >= 0 and text[j] == " ":
        j -= 1
    if j < 0:
        return False
    return text[j] not in _BOUNDARY_CHARS


def _looks_like_non_term(cand: str, cache: Optional[Dict[str, bool]] = None) -> bool:
    if cache is not None and cand in cache:
        return cache[cand]
    low = cand.lower().strip()
    res = False
    if len(low) < 2 or low in _COMMON_NON_TERMS:
        res = True
    elif _CODE_SNAKE_OR_CAMEL_RE.match(cand.replace(" ", "")):
        res = True
    elif any(ch.isdigit() for ch in cand) and not _ACRONYM_RE.fullmatch(cand):
        if " " not in cand:
            res = True
    else:
        words = [w.strip(".,!?:;\"'()[]").lower() for w in low.split() if w.strip()]
        if not words or all(w in _COMMON_NON_TERMS for w in words):
            res = True
    if cache is not None:
        cache[cand] = res
    return res


def extract_game_terms(
    entries: Sequence[dict],
    *,
    existing_terms: Optional[Iterable[str]] = None,
    min_count: int = 2,
    limit: int = 400,
    include_acronyms: bool = True,
    include_short_labels: bool = True,
    progress_cb: Optional[Callable[[int, int], bool]] = None,
    cancel_event=None,
) -> List[ExtractedTerm]:
    """Scan `entries` and return ranked game-term candidates missing from `existing_terms`."""
    have = {str(t).strip().lower() for t in (existing_terms or ()) if str(t).strip()}
    min_freq = max(1, int(min_count))
    max_items = max(1, int(limit))

    counts: Counter = Counter()
    casing_votes: Dict[str, Counter] = defaultdict(Counter)
    cat_votes: Dict[str, Counter] = defaultdict(Counter)
    mid_counts: Counter = Counter()
    standalone_counts: Counter = Counter()
    samples_map: Dict[str, List[str]] = defaultdict(list)
    keys_map: Dict[str, List[str]] = defaultdict(list)
    tr_votes: Dict[str, Counter] = defaultdict(Counter)
    non_term_cache: Dict[str, bool] = {}
    row_hits_cache: Dict[str, List[Tuple[str, str, bool, bool]]] = {}

    total = len(entries)

    def _record(raw_term: str, cat: str, full_src: str, key: str, *, mid: bool = False, standalone: bool = False):
        cand = raw_term.strip(" .,:;!?\"'()[]-")
        if not cand:
            return
        low = cand.lower()
        if low in have or low in _COMMON_NON_TERMS:
            return
        if _looks_like_non_term(cand, non_term_cache):
            return
        counts[low] += 1
        casing_votes[low][cand] += 1
        cat_votes[low][cat] += 1
        if mid:
            mid_counts[low] += 1
        if standalone:
            standalone_counts[low] += 1
        if len(samples_map[low]) < 2 and full_src:
            short = full_src[:110]
            if short not in samples_map[low]:
                samples_map[low].append(short)
        if len(keys_map[low]) < 2 and key:
            if key not in keys_map[low]:
                keys_map[low].append(key)

    for idx, entry in enumerate(entries):
        if (idx & 1023) == 0:
            if cancel_event is not None and cancel_event.is_set():
                break
            if progress_cb is not None:
                if progress_cb(idx, total) is False:
                    break
        st_raw = entry.get("status")
        if entry.get("skip_translate") or (
            st_raw and str(st_raw).strip().lower() in _SKIP_STATUS_RAW
        ):
            continue
        raw_val = str(entry.get("value", "") or "")
        if not raw_val.strip():
            continue
        if len(raw_val) > 4000:
            raw_val = raw_val[:4000]
        key = str(entry.get("key", "") or "")
        cleaned = _clean_source(raw_val)
        if not cleaned:
            continue

        cached_hits = row_hits_cache.get(cleaned)
        if cached_hits is not None:
            for cand_raw, cat, is_mid, is_st in cached_hits:
                _record(cand_raw, cat, cleaned, key, mid=is_mid, standalone=is_st)
                if is_st:
                    tr = str(entry.get("translated", "") or "").strip()
                    low_c = cand_raw.lower()
                    if tr and tr.lower() != low_c:
                        tr_votes[low_c][tr] += 1
            continue

        has_upper = bool(_HAS_UPPER_RE.search(cleaned))
        if not has_upper:
            if not (include_short_labels and len(cleaned) <= 32 and _HAS_ALPHA_RE.search(cleaned)):
                continue

        seen_in_row = set()
        hits_for_cache: List[Tuple[str, str, bool, bool]] = []

        # 1) Standalone short UI / item labels
        if include_short_labels and len(cleaned) <= 32 and _STANDALONE_RE.match(cleaned):
            low = cleaned.lower()
            if low not in have and not _looks_like_non_term(cleaned, non_term_cache):
                _record(cleaned, "short_label", cleaned, key, standalone=True)
                hits_for_cache.append((cleaned, "short_label", False, True))
                seen_in_row.add(low)
                tr = str(entry.get("translated", "") or "").strip()
                if tr and tr.lower() != low:
                    tr_votes[low][tr] += 1

        if has_upper:
            # 2) Multi-word capitalized phrases (character titles, skills, regions, items)
            if _TWO_UPPER_RE.search(cleaned):
                for m in _MULTI_CAP_RE.finditer(cleaned):
                    phrase = m.group(1).strip()
                    low = phrase.lower()
                    if low not in seen_in_row and len(phrase) <= 44:
                        is_mid = _is_mid_sentence(cleaned, m.start())
                        _record(phrase, "multi_cap", cleaned, key, mid=is_mid)
                        hits_for_cache.append((phrase, "multi_cap", is_mid, False))
                        seen_in_row.add(low)

            # 3) Mid-sentence single Capitalized proper nouns (names, cities, factions)
            for m in _CAP_WORD_RE.finditer(cleaned):
                word = m.group(1)
                if word.isupper():
                    continue
                low = word.lower()
                if low in seen_in_row or low in _COMMON_NON_TERMS:
                    continue
                if _is_mid_sentence(cleaned, m.start()):
                    _record(word, "proper_noun", cleaned, key, mid=True)
                    hits_for_cache.append((word, "proper_noun", True, False))
                    seen_in_row.add(low)

            # 4) Game acronyms (HP, MP, NPC, AOE, ...)
            if include_acronyms and _ADJ_UPPER_RE.search(cleaned):
                for m in _ACRONYM_RE.finditer(cleaned):
                    acr = m.group(1)
                    low = acr.lower()
                    if low not in seen_in_row:
                        _record(acr, "acronym", cleaned, key)
                        hits_for_cache.append((acr, "acronym", False, False))
                        seen_in_row.add(low)

        if len(cleaned) <= 240 and len(row_hits_cache) < 25000:
            row_hits_cache[cleaned] = hits_for_cache

    if progress_cb is not None:
        progress_cb(total, total)

    results: List[ExtractedTerm] = []
    for low, cnt in counts.items():
        if cnt < min_freq:
            continue
        # Pick primary category cleanly
        cats = cat_votes[low]
        if mid_counts[low] > 0 and "proper_noun" in cats:
            primary_cat = "proper_noun"
        elif "multi_cap" in cats:
            primary_cat = "multi_cap"
        elif "acronym" in cats and cats["acronym"] >= cats.get("short_label", 0):
            primary_cat = "acronym"
        else:
            primary_cat = cats.most_common(1)[0][0]

        # Skip short lowercase-only single generic labels unless capitalized/repeated enough
        best_term = casing_votes[low].most_common(1)[0][0]
        if primary_cat == "short_label" and " " not in best_term and best_term.islower() and cnt < max(min_freq, 3):
            continue

        suggested = tr_votes[low].most_common(1)[0][0] if tr_votes.get(low) else ""
        results.append(
            ExtractedTerm(
                term=best_term,
                category=primary_cat,
                count=cnt,
                mid_sentence_count=mid_counts[low],
                standalone_count=standalone_counts[low],
                suggested_translation=suggested,
                samples=samples_map[low],
                sample_keys=keys_map[low],
            )
        )

    results.sort(
        key=lambda r: (
            1 if r.mid_sentence_count > 0 else 0,
            _CAT_PRIORITY.get(r.category, 0),
            r.count,
            len(r.term),
        ),
        reverse=True,
    )
    return results[:max_items]


def add_extracted_terms_to_glossary(
    glossary,
    term_pairs: Sequence[Tuple[str, str]],
) -> int:
    """Batch-add `(source, target)` pairs into `glossary` with a single regex rebuild + save."""
    added = 0
    clean_pairs: List[Tuple[str, str]] = []
    for src, tgt in term_pairs:
        s = str(src or "").strip()
        t = str(tgt or "").strip()
        if s and t:
            clean_pairs.append((s, t))
    if not clean_pairs or glossary is None:
        return 0

    if hasattr(glossary, "terms") and isinstance(glossary.terms, dict):
        for s, t in clean_pairs:
            glossary.terms[s] = t
            if hasattr(glossary, "removed") and isinstance(glossary.removed, set):
                glossary.removed.discard(s)
            added += 1
        if hasattr(glossary, "_rebuild_pattern"):
            glossary._rebuild_pattern()
        if hasattr(glossary, "save"):
            glossary.save()
        return added

    for s, t in clean_pairs:
        if glossary.add(s, t):
            added += 1
    return added

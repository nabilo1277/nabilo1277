#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
محرّك فحص الجودة — ينسّق القواعد ويُنتج QAReport.
مستقلّ تماماً عن الواجهة: يعمل في خيط خلفي أو من سطر الأوامر.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import time
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from .models import Issue, QAReport, Severity, WaiverStore
from .rules import IMPLEMENTATIONS, RULES, RULES_BY_ID, Rule, RuleContext
from . import fixes


# ── حالات تُستثنى من الفحص ───────────────────────────────────────
SKIP_STATUSES = {"⏭️", "⏭", "skip", "skipped"}


def _src_of(entry: dict) -> str:
    return str(entry.get("value") or entry.get("original") or entry.get("source") or "")


def _status_of(entry: dict) -> str:
    raw = entry.get("status")
    try:
        from utils.status import normalize          # مصدر الحقيقة إن توفّر
        return str(normalize(raw))
    except Exception:
        _swallowed()
        return str(raw or "").strip()


class QAChecker:
    """
    واجهة الاستخدام:
        checker = QAChecker(glossary=..., length_ratio_max=1.6)
        report  = checker.check(entries, file_name="game.json")
    """

    def __init__(self,
                 enabled_rules: Optional[Iterable[str]] = None,
                 glossary: Optional[Dict[str, str]] = None,
                 glossary_enabled: bool = False,
                 length_ratio_max: float = 1.6,
                 length_ratio_min: float = 0.35,
                 keep_identical: Optional[Iterable[str]] = None,
                 waiver_store: Optional[WaiverStore] = None,
                 engine_profile: str = "generic",
                 reserved_chars: str = "",
                 slot_encoding: str = "utf-8",
                 max_issues: int = 20000):
        defaults = [r.id for r in RULES if r.default_enabled]
        self.enabled_rules = set(enabled_rules if enabled_rules is not None else defaults)
        self.glossary = dict(glossary or {})
        self.glossary_enabled = glossary_enabled
        self.length_ratio_max = length_ratio_max
        self.length_ratio_min = length_ratio_min
        self.keep_identical = set(keep_identical or ())
        self.engine_profile = str(engine_profile or "generic").strip().lower()
        self.reserved_chars = str(reserved_chars or "")   # فارغ = لا فحص محارف محجوزة
        self.slot_encoding = str(slot_encoding or "utf-8")
        self.waivers = waiver_store
        self.max_issues = max_issues
        self._glossary_index = None      # يُبنى مرة ويُعاد استعماله في الفحوص الجزئية

    # ── تحكم بالقواعد ────────────────────────────────────────────
    @staticmethod
    def all_rule_ids() -> List[str]:
        return [r.id for r in RULES]

    def is_enabled(self, rule_id: str) -> bool:
        return rule_id in self.enabled_rules

    def set_enabled(self, rule_id: str, on: bool) -> None:
        if on:
            self.enabled_rules.add(rule_id)
        else:
            self.enabled_rules.discard(rule_id)

    # ── الفحص ────────────────────────────────────────────────────
    def check(self,
              entries: Sequence[dict],
              file_name: str = "",
              progress: Optional[Callable[[int, int], None]] = None,
              should_stop: Optional[Callable[[], bool]] = None,
              app_version: str = "") -> QAReport:
        t0 = time.time()
        entries = list(entries or [])
        report = QAReport(entries_total=len(entries), file_name=file_name,
                          app_version=app_version)
        report.disabled_rules = [r.id for r in RULES if r.id not in self.enabled_rules]

        ctx = self._context(entries)
        implementations = self._implementations()
        report.rules_run = len(implementations)

        issues: List[Issue] = []
        checked = skipped = 0
        penalty: Dict[int, float] = {}   # سلامة كل سطر — مستقلة عن سقف التخزين
        affected: set = set()
        skipped_idx: set = set()
        waived_idx: Dict[int, int] = {}
        waived = 0
        capped = False
        extra_fixable: List[Issue] = []  # ما فوق السقف لكنه قابل للإصلاح التلقائي

        total = len(entries)
        step = max(1, total // 100)

        for idx, entry in enumerate(entries):
            if should_stop and should_stop():
                break
            if progress and (idx % step == 0):
                progress(idx, total)

            state, found, n_waived = self._check_one(ctx, implementations, idx, entry)
            if state == "skip":
                skipped += 1
                skipped_idx.add(idx)
                continue
            checked += 1
            if n_waived:
                waived += n_waived
                waived_idx[idx] = n_waived
            for issue in found:
                # العقوبة والعدادات تُحدَّث دائماً ⇒ الدرجة دقيقة
                affected.add(idx)
                if issue.severity == Severity.ERROR:
                    penalty[idx] = 0.0
                elif issue.severity == Severity.WARN and idx not in penalty:
                    penalty[idx] = 0.6
                if len(issues) < self.max_issues:
                    issues.append(issue)
                else:
                    capped = True        # نوقف التخزين فقط، لا التحليل
                    if issue.fixable:    # ليشمل «إصلاح تلقائي» الملف كله لا المخزَّن فقط
                        issue.source = issue.source[:80]
                        issue.target = ""
                        extra_fixable.append(issue)

        if progress:
            progress(total, total)

        report.issues = issues
        report.penalty = penalty
        report.affected = affected
        report.truncated = capped
        report.extra_fixable = extra_fixable
        report.entries_checked = checked
        report.entries_skipped = skipped
        report.entries_clean = max(0, checked - len(affected))
        report.waived = waived
        report.skipped_idx = skipped_idx
        report.waived_idx = waived_idx
        report.duration_ms = int((time.time() - t0) * 1000)
        return report

    # ── أجزاء الفحص (تُستعمل في check وrecheck) ─────────────────
    def _context(self, entries) -> RuleContext:
        ctx = RuleContext(
            length_ratio_max=self.length_ratio_max,
            length_ratio_min=self.length_ratio_min,
            glossary=self.glossary,
            glossary_enabled=self.glossary_enabled,
            keep_identical=self.keep_identical,
            engine_profile=self.engine_profile,
            reserved_chars=self.reserved_chars,
            slot_encoding=self.slot_encoding,
            glossary_index=self._glossary_index,
        )
        if self.glossary_enabled and self.glossary and ctx.glossary_index is None:
            from .rules import _glossary_index
            self._glossary_index = _glossary_index(ctx)
        # تمريرة أولى: خريطة «نفس الأصل ← صيغ الترجمة» (لقاعدة الاتساق)
        if "QA040" in self.enabled_rules:
            for pos, e in enumerate(entries):
                src = _src_of(e).strip()
                tgt = str(e.get("translated") or "").strip()
                if len(src) >= 4 and tgt:
                    ctx.source_variants[src][tgt] += 1
                # QAChecker runs in a QThread, but this indexing loop is Python
                # code and can otherwise hold the GIL during a window move.
                if pos and pos % 256 == 0:
                    time.sleep(0)
        return ctx

    def _implementations(self):
        active: List[Rule] = [RULES_BY_ID[rid] for rid in sorted(self.enabled_rules)
                              if rid in IMPLEMENTATIONS]
        return [(r, IMPLEMENTATIONS[r.id]) for r in active]

    def _check_one(self, ctx, implementations, idx, entry):
        """سطر واحد ← ("skip"|"checked"، المشاكل غير المتجاهلة، عدد المتجاهلة)."""
        if _status_of(entry) in SKIP_STATUSES:
            return "skip", [], 0
        src = _src_of(entry)
        tgt = str(entry.get("translated") or "")
        if not str(src).strip() and not str(tgt).strip():
            return "skip", [], 0
        key = str(entry.get("key") or entry.get("path") or "")
        out: List[Issue] = []
        waived = 0
        for rule, fn in implementations:
            try:
                found = list(fn(ctx, entry, idx) or [])
            except Exception:
                # قاعدة معطوبة لا تُفشل الفحص كله
                _swallowed()
                continue
            for raw in found:
                issue = Issue(
                    rule_id=rule.id,
                    severity=rule.severity,
                    message=raw.get("message", rule.name_ar),
                    entry_index=idx,
                    key=key,
                    source=str(src)[:400],
                    target=str(tgt)[:400],
                    detail=raw.get("detail", rule.name_en),
                    hint=raw.get("hint", rule.hint_ar),
                    category=rule.category,
                    fixable=bool(raw.get("fixed_text") is not None or rule.fixable),
                    fixed_text=raw.get("fixed_text"),
                    rule_name=rule.name_ar,
                )
                if issue.fixed_text is None and rule.fixable:
                    issue.fixed_text = fixes.apply_rule(rule.id, str(tgt))
                if self.waivers and self.waivers.is_waived(issue):
                    issue.waived = True
                    waived += 1
                    continue
                out.append(issue)
        return "checked", out, waived

    def recheck(self, report: QAReport, entries: Sequence[dict], indices: Iterable[int],
                should_stop: Optional[Callable[[], bool]] = None) -> set:
        """يعيد فحص أسطر محددة فقط ويحدّث التقرير في مكانه — بعد تعديل/حذف/إصلاح/تجاهل.

        يُستدعى من عامل خلفي في نافذة المراجعة حتى لا تتجمّد الواجهة في الملفات الكبيرة.
        قاعدة «اختلاف الترجمة» (QA040) تربط الأسطر ذات الأصل نفسه، فتُعاد معها.
        إذا طلب العامل التوقف، لا يُكتب أي جزء من التحديث إلى التقرير.
        """
        def _stopped() -> bool:
            return bool(should_stop and should_stop())

        entries = list(entries or [])
        n = len(entries)
        todo = {i for i in indices if 0 <= i < n}
        if not todo or _stopped():
            return set()
        ctx = self._context(())              # بلا تمريرة على الملف كله
        new_cache = None
        if "QA040" in self.enabled_rules:
            # فهرس «الأصل ← أسطره» يُحفظ في التقرير: الأصل لا يتغيّر أثناء المراجعة، الترجمات فقط
            cache = getattr(report, "_src_index", None)
            if not cache or cache[0] != n:
                index: Dict[str, List[int]] = {}
                for j, e in enumerate(entries):
                    if _stopped():
                        return set()
                    s = _src_of(e).strip()
                    if len(s) >= 4:
                        index.setdefault(s, []).append(j)
                cache = (n, index)
                new_cache = cache
            index = cache[1]
            srcs = {_src_of(entries[i]).strip() for i in todo}
            for s in srcs:
                if _stopped():
                    return set()
                for j in index.get(s, ()):
                    if _stopped():
                        return set()
                    if _src_of(entries[j]).strip() != s:      # تغيّر الأصل؟ أعِد البناء في المرة القادمة
                        new_cache = None
                        continue
                    todo.add(j)
                    tgt = str(entries[j].get("translated") or "").strip()
                    if tgt:
                        ctx.source_variants[s][tgt] += 1
        if _stopped():
            return set()

        impl = self._implementations()
        old_skipped = set(getattr(report, "skipped_idx", set()))
        old_waived_idx = dict(getattr(report, "waived_idx", {}))
        new_issues = [i for i in report.issues if i.entry_index not in todo]
        new_penalty = dict(report.penalty)
        new_affected = set(report.affected)
        new_skipped = set(old_skipped)
        new_waived_idx = dict(old_waived_idx)
        for idx in todo:
            new_penalty.pop(idx, None)
            new_affected.discard(idx)
            new_skipped.discard(idx)
            new_waived_idx.pop(idx, None)

        new_checked = report.entries_checked
        new_skipped_count = report.entries_skipped
        new_waived = report.waived - sum(old_waived_idx.get(idx, 0) for idx in todo)
        for idx in todo:
            if _stopped():
                return set()
            was_checked = idx not in old_skipped
            state, found, n_waived = self._check_one(ctx, impl, idx, entries[idx])
            now_checked = state == "checked"
            if was_checked != now_checked:
                new_checked += 1 if now_checked else -1
                new_skipped_count += -1 if now_checked else 1
            if not now_checked:
                new_skipped.add(idx)
            if n_waived:
                new_waived_idx[idx] = n_waived
                new_waived += n_waived
            for issue in found:
                new_affected.add(idx)
                if issue.severity == Severity.ERROR:
                    new_penalty[idx] = 0.0
                elif issue.severity == Severity.WARN and idx not in new_penalty:
                    new_penalty[idx] = 0.6
                new_issues.append(issue)

        if _stopped():
            return set()
        new_issues.sort(key=lambda i: (i.entry_index, i.rule_id))
        report.issues = new_issues
        extra = getattr(report, "extra_fixable", None)
        if extra:
            report.extra_fixable = [i for i in extra if i.entry_index not in todo]
        report.penalty = new_penalty
        report.affected = new_affected
        report.entries_checked = new_checked
        report.entries_skipped = new_skipped_count
        report.waived = new_waived
        report.skipped_idx = new_skipped
        report.waived_idx = new_waived_idx
        report.entries_clean = max(0, report.entries_checked - len(report.affected))
        if new_cache is not None:
            report._src_index = new_cache
        return todo

    # ── تطبيق إصلاح على سطر ─────────────────────────────────────
    @staticmethod
    def apply_fixes(entry: dict, issues: Iterable[Issue]) -> bool:
        """
        يطبّق إصلاحات المشاكل القابلة للإصلاح على سطر واحد.
        يُرجع True إذا تغيّر النص فعلاً.
        """
        targets = [i for i in issues if i.fixable]
        if not targets:
            return False
        before = str(entry.get("translated") or "")
        after = fixes.apply_rules([i.rule_id for i in targets if fixes.is_fixable(i.rule_id)], before)
        # قواعد تُرجع نصها المُصلح بنفسها ولا مُصلح عام لها (مثل QA050 مسافات الأطراف):
        # كانت تُعلَن «قابلة للإصلاح» ثم لا يتغيّر شيء. نطبّق أثرها على النص بعد الإصلاحات العامة.
        for i in targets:
            if fixes.is_fixable(i.rule_id) or i.fixed_text is None:
                continue
            if i.rule_id == "QA050":
                ft = i.fixed_text
                after = (" " if ft.startswith(" ") else "") + after.strip(" ") + (" " if ft.endswith(" ") else "")
            elif after == before:
                after = i.fixed_text
        if after == before:
            return False
        entry["translated"] = after
        entry["status"] = "edited"
        return True


# ══════════════════════════════════════════════════════════════════
#  مساعد: بناء إدخالات من ملفات (للواجهة وللـCI)
# ══════════════════════════════════════════════════════════════════

def entries_from_file(path: str) -> List[dict]:
    """
    يقرأ ملف لعبة عبر معالجات المشروع ويُرجع الإدخالات.
    يرفع استثناءً إن لم توجد صيغة مناسبة.
    """
    from file_handlers import handler_for_path        # سجل موحّد داخل file_handlers
    handler = handler_for_path(path)
    handler.load(path)
    return list(handler.entries or [])


def entries_from_files(source_path: str, target_path: Optional[str] = None) -> List[dict]:
    """
    يبني إدخالات جاهزة للفحص من ملفَي «الأصل» و«الترجمة» بنفس الصيغة.
    المطابقة بالمفتاح (key) — وهو ما ينتجه كل معالجات المشروع.

    إن لم يُعطَ ملف ترجمة، تُفحص النصوص كمصدر فقط (تكشف الأسطر الفارغة/الوسوم).
    """
    source = entries_from_file(source_path)
    if not target_path:
        return source

    target = entries_from_file(target_path)
    by_key = {str(e.get("key") or e.get("path") or ""): e for e in target}

    # مطابقة بالمفتاح، وإن اختلفت المفاتيح نقع على المطابقة بالترتيب
    aligned = 0
    for pos, entry in enumerate(source):
        key = str(entry.get("key") or entry.get("path") or "")
        match = by_key.get(key)
        if match is None and pos < len(target):
            match = target[pos]
        if match is not None and str(match.get("key") or match.get("path") or "") == key:
            aligned += 1
        if match is not None:
            entry["translated"] = match.get("value") or match.get("translated") or ""

    if aligned < max(1, int(len(source) * 0.5)):
        raise ValueError(
            "تعذّرت مطابقة الملفين: المفاتيح مختلفة. "
            "تأكد أن ملف الترجمة ناتج عن نفس الأصل."
        )
    return source

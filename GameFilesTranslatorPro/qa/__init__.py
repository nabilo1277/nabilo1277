#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
وحدة فحص الجودة العربي (QA) — نواة مستقلّة عن الواجهة.

الاستخدام البرمجي:
    from qa import QAChecker
    report = QAChecker().check(entries, file_name="game.json")
    print(report.score, report.errors, report.warnings)

من سطر الأوامر:
    python -m qa.cli game.json
    python -m qa.cli game.json --format html --out report.html
    python -m qa.cli game.json --fail-under 85
"""

from .models import Issue, QAReport, Severity, WaiverStore, CATEGORIES, category_ar
from .checker import QAChecker
from .rules import RULES, Rule, RULES_BY_ID, IMPLEMENTATIONS
from . import fixes, report as reports, textscan

__all__ = [
    "Issue", "QAReport", "Severity", "WaiverStore", "CATEGORIES", "category_ar",
    "QAChecker", "RULES", "Rule", "RULES_BY_ID", "IMPLEMENTATIONS",
    "fixes", "reports", "textscan",
]

__version__ = "1.0.0"

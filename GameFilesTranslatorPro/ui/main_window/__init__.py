#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Main window package with a backward-compatible public API."""

from .window import MainWindow
from .model import EntriesModel, _st, column_elide_mode, status_column_width
from .worker import TranslationWorker
from .delegates import (
    SyntaxDelegate, GameTextHighlighter, InlineEditDelegate, KeyHighlightDelegate,
)
from .styles import DARK_STYLE

__all__ = [
    "MainWindow", "EntriesModel", "TranslationWorker", "SyntaxDelegate",
    "GameTextHighlighter", "InlineEditDelegate", "KeyHighlightDelegate",
    "DARK_STYLE", "_st", "column_elide_mode", "status_column_width",
]

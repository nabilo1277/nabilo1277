"""Qt-free field discovery for the text wizard; spans always refer to original lines.

Supported: one named field per line, colon/equal/tab separator, optional quoted
field names, single/double backslash-escaped value quotes, trailing comments.
This is intentionally not a parser for CSV, JSON objects or multiline values.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from file_handlers.filter_core import decode_value, encode_value, ESCAPE_BACKSLASH, ESCAPE_NONE

_PREFIX = re.compile(
    r'''^\s*(?:"(?P<double>[^"\r\n]+)"|'(?P<single>[^'\r\n]+)'|(?P<bare>[^\W\d][\w.\-/]*(?:\[\d*\])*))[ \t]*(?P<sep>[:=]|\t)[ \t]*'''
)
_COMMENT = re.compile(r'\s+(?:#|;|//)')
# Ignore conventional placeholders and markup when deciding whether there is
# actual prose. Deliberately leave brace-enclosed phrases with spaces alone.
_PLACEHOLDER = re.compile(r'\{[\w.\-\[\]:!]+\}|<[^<>\r\n]+>|%(?:\d+\$)?[sdif]')


@dataclass(frozen=True)
class TextField:
    name: str
    value: str
    start: int
    end: int
    quote: str
    suffix: str

    @property
    def escape(self):
        return ESCAPE_BACKSLASH if self.quote else ESCAPE_NONE

    @property
    def decoded(self):
        return decode_value(self.value, self.escape, self.quote)


def parse_field(line: str) -> TextField | None:
    """No guessing fallback: unrecognized or unterminated lines stay untouched."""
    if line.lstrip().startswith(('#', ';', '//', '--')):
        return None
    m = _PREFIX.match(line)
    if not m:
        return None
    name = m['double'] or m['single'] or m['bare']
    start = m.end()
    quote = line[start:start + 1]
    if quote in ('"', "'"):
        start += 1
        end = start
        while end < len(line):
            if line[end] == '\\':
                end += 2
            elif line[end] == quote:
                suffix = line[end + 1:]
                if suffix.strip() and not suffix.lstrip().startswith(('#', ';', '//')):
                    return None
                return TextField(name, line[start:end], start, end, quote, suffix)
            else:
                end += 1
        return None
    match = _COMMENT.search(line, start)
    end = match.start() if match else len(line)
    while end > start and line[end - 1].isspace():
        end -= 1
    return TextField(name, line[start:end], start, end, '', line[end:])


def discover_fields(lines):
    fields = {}
    for line in lines:
        field = parse_field(line)
        if field is None:
            continue
        row = fields.setdefault(field.name, {'count': 0, 'example': field.decoded})
        row['count'] += 1
        if not row['example'] and field.value:
            row['example'] = field.decoded
    return fields


def field_is_excluded(field: TextField, filters: dict) -> bool:
    value = field.decoded.strip()
    if filters.get('dontlocalize', True) and re.search(r'\bDONTLOCALIZE\b', field.suffix, re.I):
        return True
    if filters.get('links', True) and re.match(r'(?:https?://|www\.)', value, re.I):
        return True
    visible = _PLACEHOLDER.sub('', value)
    if filters.get('nonlinguistic', True) and not any(c.isalpha() for c in visible):
        return True
    return False


def fields_pattern(name, roles, filters=None):
    """A normal strict text pattern with extra role metadata (old regex mode unchanged)."""
    selected = [key for key, role in roles.items() if role == 'translate']
    if not selected:
        return None
    # Capture is retained for existing validation/detection APIs. Extraction uses
    # parse_field() so mixed quote styles, comments and exact spans remain safe.
    names = '|'.join(re.escape(k) for k in sorted(selected, key=len, reverse=True))
    rx = r'''^\s*(?:"(?:%s)"|'(?:%s)'|(?:%s))[ \t]*(?:[:=]|\t)[ \t]*(.*)$''' % (names, names, names)
    return {
        'name': name or 'حقول نصية', 'type': 'text', 'detect': rx,
        'key_group': '0', 'value_group': '1', 'escape': 'backslash', 'quote': '"',
        'strict': True, 'save_mode': 'inplace', 'multiline': False, 'line_pattern': '',
        'text_fields': dict(roles), 'text_filters': dict(filters or {}),
    }


def encode_field_translation(text, quote):
    """Return (replacement, readback) while keeping every translation on one line.

    Values in this app retain literal backslash escapes on read. An unquoted
    source is quoted when needed to preserve boundary whitespace, or to avoid
    introducing comment syntax. This assumes the target format accepts quotes.
    """
    text = text.replace('\r\n', r'\n').replace('\n', r'\n').replace('\r', r'\r')
    wrap = not quote and (text.startswith(('"', "'")) or _COMMENT.search(text) is not None
                          or (bool(text) and (text[0].isspace() or text[-1].isspace())))
    target_quote = quote or ('"' if wrap else '')
    payload = encode_value(text, ESCAPE_BACKSLASH, target_quote) if target_quote else text
    if target_quote:
        # An odd trailing backslash would escape the source closing quote.
        slashes = len(payload) - len(payload.rstrip('\\'))
        if slashes % 2:
            payload += '\\'
    return (target_quote + payload + target_quote if wrap else payload), payload

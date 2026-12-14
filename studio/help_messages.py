"""Searchable, offline explanations of Lens Studio messages.

The shipped catalog is data, not an inspection of installed Python source. Rebuild it
with ``python scripts/update_help_messages.py`` after changing a user-facing message.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata


@dataclass(frozen=True)
class Message:
    key: str
    text: str
    category: str
    kind: str
    meaning: str
    steps: tuple[str, ...]
    topic: str
    keywords: str = ''
    sources: tuple[str, ...] = ()


def _load():
    path = Path(__file__).parent / 'assets' / 'help' / 'messages.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    return tuple(Message(**{**row, 'steps': tuple(row['steps']), 'sources': tuple(row['sources'])})
                 for row in data['messages'])


MESSAGES: tuple[Message, ...] = _load()

_TOKEN = re.compile(r'\w+', re.UNICODE)
_TIMESTAMP = re.compile(r'^\s*(?:\[?\d{4}-\d\d-\d\d[ T])?\[?\d\d:\d\d:\d\d(?:[.,]\d+)?\]?\s*[·|\u2014-]?\s*')
_PREFIX = re.compile(r'^\s*(?:(?:error|warning|info|status|exception|[A-Za-z_]*Error)\s*:\s*)+', re.I)


def _plain(text):
    return ' '.join(_TOKEN.findall(unicodedata.normalize('NFKC', text).casefold()))


def _query(text):
    text = _TIMESTAMP.sub('', text.strip())
    text = _PREFIX.sub('', text)
    # Older activity logs used the CPU fallback label for GPU startup failures.
    text = re.sub(r'^CPU backend:\s*', 'GPU unavailable: ', text, flags=re.I)
    return re.sub(r'\s+\(\d+x\)\s*$', '', text).strip()


def _pattern(text):
    normalized = _plain(text.replace('{value}', 'helpparametervalue'))
    parts = normalized.split('helpparametervalue')
    return re.compile('^' + '.*?'.join(re.escape(part) for part in parts) + '$')


# Build the small search index once. No file traversal or Qt work occurs as users type.
_INDEX = tuple((message, _plain(message.text), _plain(message.text + ' ' + message.meaning + ' '
               + message.keywords + ' ' + message.category + ' ' + ' '.join(message.steps)), _pattern(message.text),
               len(_plain(message.text.replace('{value}', ''))), _plain(message.keywords)) for message in MESSAGES)


def _match_score(query, normalized, row):
    message, literal, _haystack, pattern, specificity, _keywords = row
    if normalized == literal:
        return 100_000 + specificity
    # A short or all-variable template must never swallow an unrelated error.
    if '{value}' in message.text and specificity >= 9 and pattern.fullmatch(normalized):
        return 80_000 + specificity
    # A log can include a known error below a wrapper such as 'Jitter failed:'.
    if '{value}' not in message.text and len(literal) >= 18 and normalized.endswith(' ' + literal):
        return 95_000 + specificity
    return 0


def search_messages(query: str, limit: int | None = None) -> list[Message]:
    if limit is not None and limit <= 0:
        return []
    normalized = _plain(_query(query))
    if not normalized:
        result = list(MESSAGES)
    else:
        words = normalized.split()
        ranked = []
        for row in _INDEX:
            message, literal, haystack, _pattern_value, _specificity, keywords = row
            score = _match_score(query, normalized, row)
            if not score and all(word in haystack for word in words):
                score = 1_000 + (500 if normalized in literal else 0)
                score += sum(20 for word in words if word in literal)
                score += sum(5 for word in words if word in keywords)
            if score:
                ranked.append((-score, message.text.casefold(), message.key, message))
        result = [row[-1] for row in sorted(ranked)]
    return result if limit is None else result[:limit]


def find_message(text: str) -> Message | None:
    normalized = _plain(_query(text))
    if not normalized:
        return None
    candidates = [(score, row[4], row[0]) for row in _INDEX
                  if (score := _match_score(text, normalized, row))]
    return max(candidates, key=lambda value: (value[0], value[1]))[-1] if candidates else None

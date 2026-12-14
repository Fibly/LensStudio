"""Tick completed task ids in the 0.12 polish plan: python scripts/plan_tick.py 1.1 1.2 ..."""
import re
import sys
from pathlib import Path

PLAN = Path(__file__).resolve().parents[1] / 'docs' / 'plans' / '2026-10-08-polish12.md'
text = PLAN.read_text(encoding='utf-8')
for task in sys.argv[1:]:
    pattern = re.compile(r'- \[ \] \*\*' + re.escape(task) + r'(?=[ *])')
    text, count = pattern.subn('- [x] **' + task, text)
    if not count:
        print('not found or already ticked:', task)
PLAN.write_text(text, encoding='utf-8')

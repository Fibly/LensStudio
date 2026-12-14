"""Design tokens: colours come from the theme, contrast meets the targets, every icon exists."""
import re
from pathlib import Path

import pytest

from studio.ui import theme

UI = Path(__file__).resolve().parents[1] / 'studio' / 'ui'
ICONS = Path(__file__).resolve().parents[1] / 'studio' / 'assets' / 'icons'


def test_no_colour_literals_outside_the_theme():
    pattern = re.compile(r'#[0-9a-fA-F]{6}\b')
    offenders = []
    for path in UI.rglob('*.py'):
        if path.name == 'theme.py':
            continue
        for number, line in enumerate(path.read_text(encoding='utf8').splitlines(), 1):
            if pattern.search(line) and not line.lstrip().startswith('#'):
                offenders.append(f'{path.relative_to(UI)}:{number}')
    assert offenders == []


@pytest.mark.parametrize('contrast', [False, True])
def test_text_contrast_targets(contrast):
    theme.set_contrast(contrast)
    try:
        t = theme.TOKENS
        for surface in ('surface.area', 'surface.header', 'surface.window'):
            assert theme.contrast_ratio(t['text.primary'], t[surface]) >= 12
            assert theme.contrast_ratio(t['text.secondary'], t[surface]) >= 6
            assert theme.contrast_ratio(t['text.muted'], t[surface]) >= 3.5
        assert theme.contrast_ratio(t['accent'], t['surface.area']) >= 4.5
    finally:
        theme.set_contrast(False)


def test_stylesheet_follows_scale_and_contrast():
    small = theme.build_style(80)
    large = theme.build_style(160)
    assert 'font-size:10px' in small and 'font-size:21px' in large
    assert theme.TOKENS['border.default'] in theme.build_style(100, False)
    assert theme._CONTRAST_TOKENS['border.default'] in theme.build_style(100, True)
    # Building a stylesheet never changes the current interface state.
    assert theme.UI_SCALE == 1.0 and theme.HIGH_CONTRAST is False


def test_every_referenced_icon_exists():
    names = set()
    for path in UI.rglob('*.py'):
        text = path.read_text(encoding='utf8')
        names.update(re.findall(r"\bicon\('([a-z_]+)'\)", text))
        names.update(re.findall(r"EditorType\('[a-z_]+', '[^']+', '([a-z_]+)'", text))
    from studio.ui.properties import TABS
    names.update(glyph for _, _, glyph in TABS)
    missing = sorted(name for name in names if not (ICONS / f'{name}.svg').exists())
    assert missing == []

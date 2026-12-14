"""Interface preferences and document-aware first-run guidance."""

from ..runtime import app_settings
import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication


def readability(settings):
    """Invalid persisted preferences must not prevent either startup backend."""
    try:scale=max(80,min(160,int(settings.value('font_scale',100))))
    except (TypeError,ValueError,OverflowError):scale=100
    value=settings.value('high_contrast',False)
    contrast=value is True or isinstance(value,(int,float)) and value==1 or isinstance(value,str) and value.casefold() in ('true','1','yes')
    return scale,contrast


def density(settings=None):
    settings = settings or app_settings('Readability')
    value = settings.value('density', 'comfortable')
    return 'compact' if value == 'compact' else 'comfortable'


def apply_preferences(app, scale=100, contrast=False, layout_density=None):
    from .theme import set_contrast, set_scale, set_density, apply_style, apply_palette
    set_contrast(contrast)
    set_scale(max(80, min(160, int(scale))))
    set_density(layout_density or density())
    apply_palette(app)
    apply_style(app)
    for widget in QApplication.topLevelWidgets() if QApplication.instance() else ():
        if hasattr(widget, 'apply_interface_scale') and hasattr(widget, 'workspaces'):
            widget.apply_interface_scale()
        widget.update()


def preferences(window):
    """Preferences open in their global window."""
    from .global_windows import open_window
    return open_window(window, 'preferences')


def guide_folder():
    """The docs folder holding user-guide.md: beside a finalized package, inside
    the frozen bundle, or in the source tree."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "docs")
        if getattr(sys, "_MEIPASS", None):
            candidates.append(Path(sys._MEIPASS) / "docs")
    candidates.append(Path(__file__).resolve().parents[2] / "docs")
    return next((folder for folder in candidates if (folder / "user-guide.md").is_file()), None)


def guide(window):
    """The user guide opens in the shared Help window."""
    from .help import show_help
    dialog = show_help(window, 'doc:user-guide.md')
    window.guide_dialog = dialog
    return dialog

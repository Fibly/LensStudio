"""Design tokens and the application stylesheet generated from them.

Every colour, size and font in the interface comes from TOKENS. The Qt
stylesheet is built from the tokens by build_style(); widgets and canvases
read colours through COLORS (the canvas palette and the token names) or
token(). Sizes are logical pixels at 100% interface scale.
"""
from ..runtime import app_settings
from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtGui import QColor, QFont, QPalette, QIcon, QFontDatabase
from pathlib import Path

# Interface tokens (design specification 1.1 to 1.3).
TOKENS = {
    'surface.canvas': '#101216', 'surface.window': '#14161a', 'surface.area': '#1d2025',
    'surface.header': '#282c32', 'surface.panel': '#22262c', 'surface.raised': '#343941',
    'surface.raised.hover': '#424954', 'surface.overlay': '#262a30', 'surface.field': '#15181c',
    'surface.field.hover': '#191d23', 'surface.rail': '#202329',
    'border.subtle': '#30343c', 'border.default': '#3c424b', 'border.strong': '#535c67',
    'text.primary': '#eef1f5', 'text.secondary': '#c4cad3', 'text.muted': '#a5afbd',
    'border.field': '#7b8696', 'border.field.hover': '#9facbc',
    'accent': '#8bbef5', 'accent.bg': '#29435e', 'accent.hover': '#bddcff', 'accent.strong': '#629bd8',
    'accent.selected': '#335475',
    'selection': '#f0bf7a', 'selection.bg': '#372f22',
    'state.stale': '#ddb563', 'state.stale.bg': '#352d1d',
    'state.error': '#ff9b9f', 'state.error.bg': '#412329',
    'state.success': '#82c8a7', 'state.info': '#8db2e6', 'state.info.bg': '#1c2938',
    'icon': '#c3c8d0',
}
_CONTRAST_TOKENS = {
    'surface.canvas': '#060709', 'surface.window': '#0b0c0e',
    'border.subtle': '#4a5563', 'border.default': '#687281', 'border.strong': '#8b929e',
    'text.secondary': '#c7cbd2', 'text.muted': '#a0a7b3', 'icon': '#e6e8ed',
    'border.field': '#98a5b6', 'border.field.hover': '#c7cbd2',
}
_BASE_TOKENS = dict(TOKENS)

TYPE = {  # size, line height, weight
    'caption': (12, 16, 400), 'data': (13, 18, 400), 'body': (13, 18, 400),
    'label.strong': (13, 18, 600), 'section': (13, 18, 600), 'title': (16, 22, 600),
    'readout': (13, 16, 500),
}
SPACE = (4, 8, 12, 16, 24, 32)
SIZES = {
    'control.height': 28, 'control.height.compact': 24, 'control.height.small': 22,
    'area.header.height': 36, 'area.header.height.compact': 32,
    'lens.strip.height': 50, 'lens.strip.height.compact': 44,
    'top.bar.height': 34, 'top.bar.height.compact': 30, 'status.height': 26, 'area.gap': 3,
    'area.min.width': 160, 'area.properties.min.width': 280, 'area.min.height': 96, 'area.overflow.width': 240,
    'radius.control': 3, 'radius.window': 4, 'radius.badge': 3, 'radius.area': 0,
    'icon.small': 16, 'icon.medium': 20, 'row.height': 25, 'row.height.compact': 21,
}

# Canvas palette. Lens surface types share a family of distinct blue shades.
_CANVAS = {
    'canvas_text': '#b9c5cf', 'canvas_axis': '#35414b', 'grid': '#2b3038',
    'barrel_fill': '#424b58', 'barrel_line': '#8b929e', 'barrel_line_dim': '#606977',
    'glass_fill': '#234d9eab', 'glass_link': '#447c89', 'ray': '#6ee1af6a',
    'group_frame': '#40505c', 'group_label': '#91a8b6', 'sensor': '#aab9df',
    'focus': '#83d2b4', 'focus_segment': '#968763', 'handle_outline': '#10151b',
    'marker': '#80ddbc', 'path': '#f0bd79', 'scale_bar': '#7d929f',
    'wire': '#65c8c3', 'cylinder_axis': '#d9a077', 'mesh': '#4ba3b0', 'mesh_selected': '#e2a158',
    'mesh_line': '#5b7181', 'overlay_fill': '#dc11181e', 'compass_fill': '#e6111b22', 'badge': '#e4c384',
    'flare_outline': '#74b0aa', 'gizmo_x': '#ef8888', 'gizmo_y': '#89d0aa', 'gizmo_z': '#83b7f0',
    'axis_1': '#70e4ef', 'axis_2': '#f4a1de', 'plane_fill': '#237391b4', 'plane_line': '#839bb6',
    'empty_cell': '#34414d', 'highlight': '#ffffff',
    'lens_sphere': '#7eb9f0', 'lens_plane': '#c3e1ff', 'lens_asphere': '#6385db',
    'lens_cylinder': '#3599ce', 'lens_stop': '#9ebbd8',
}
_CANVAS_CONTRAST = {
    'canvas_text': '#e6e8ed', 'canvas_axis': '#6b7a86', 'grid': '#4a5563', 'barrel_line': '#b8bfca',
    'barrel_line_dim': '#8b929e', 'group_frame': '#7a8c99', 'group_label': '#c9d6df', 'scale_bar': '#b0c0cb',
    'mesh_line': '#8ea3b2', 'empty_cell': '#4a5866',
}
def _colors():
    """Canvas colours: the canvas palette plus the interface tokens, by token name."""
    colors = dict(TOKENS)
    colors.update(_CANVAS)
    return colors


COLORS = _colors()
SERIES = ['#69c5d6', '#efbd78', '#aa9ae6', '#83caa9', '#e590af', '#9ab7eb']

UI_SCALE = 1.0
HIGH_CONTRAST = False
DENSITY = 'comfortable'


def token(name):
    return TOKENS[name]


def lens_color(*kinds):
    """Blue surface tint; a glass body takes its defining curved face's tint."""
    kind = next((kind for kind in ('cylinder', 'asphere', 'sphere', 'plane', 'stop') if kind in kinds), 'sphere')
    return COLORS['lens_' + kind]


def scaled(pixels):
    """Logical pixels at the current interface scale (80-160%); Qt applies the display scale."""
    return max(1, round(pixels * UI_SCALE)) if pixels else 0


def size(name):
    """A size token at the current scale and density."""
    if DENSITY == 'compact' and name + '.compact' in SIZES:
        return scaled(SIZES[name + '.compact'])
    return scaled(SIZES[name])


def set_scale(percent):
    global UI_SCALE
    UI_SCALE = max(.8, min(1.6, percent / 100))


def set_density(value):
    global DENSITY
    DENSITY = 'compact' if value == 'compact' else 'comfortable'


def set_contrast(enabled):
    """Canvases read COLORS at paint time, so this applies on their next repaint."""
    global HIGH_CONTRAST
    HIGH_CONTRAST = bool(enabled)
    TOKENS.clear()
    TOKENS.update(_BASE_TOKENS)
    if enabled:
        TOKENS.update(_CONTRAST_TOKENS)
    COLORS.clear()
    COLORS.update(_colors())
    if enabled:
        COLORS.update(_CANVAS_CONTRAST)
    from .icons import refresh
    refresh()


def contrast_ratio(foreground, background):
    """WCAG relative-luminance contrast ratio of two #rrggbb colours."""
    def luminance(color):
        c = QColor(color)
        values = []
        for channel in (c.redF(), c.greenF(), c.blueF()):
            values.append(channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4)
        return .2126 * values[0] + .7152 * values[1] + .0722 * values[2]
    a, b = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (a + .05) / (b + .05)


def _ui_family():
    # One resolved family: a family fallback list makes Qt match every
    # installed font on first text layout (about 1.2 s at startup).
    import os
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    return 'Segoe UI Variable' if (fonts / 'SegUIVar.ttf').exists() else 'Segoe UI'


UI_FAMILY = _ui_family()
_ICONS = (Path(__file__).resolve().parents[1] / 'assets' / 'icons').as_posix()


def build_style(scale=None, contrast=None, density=None):
    """The application stylesheet from the tokens at a scale (percent) and contrast."""
    global UI_SCALE, DENSITY
    previous = (UI_SCALE, HIGH_CONTRAST, DENSITY)
    if scale is not None:
        set_scale(scale)
    if contrast is not None and contrast != HIGH_CONTRAST:
        set_contrast(contrast)
    if density is not None:
        set_density(density)
    try:
        t = TOKENS
        px = lambda value: f'{scaled(value)}px'
        f = lambda name: px(TYPE[name][0])
        r = lambda name: px(SIZES[name])
        control = size('control.height')
        row = size('row.height')
        focus = 2 if HIGH_CONTRAST else 1
        style = f"""
QWidget {{ color:{t['text.primary']}; font-family:"{UI_FAMILY}"; font-size:{f('body')}; }}
QMainWindow,QDialog {{ background:{t['surface.window']}; }}
QWidget#shell_root,QWidget#area_view {{ background:{t['surface.window']}; }}

/* Areas share straight edges with the canvas and splitter handles */
QWidget#area {{ background:{t['surface.area']}; border-radius:{r('radius.area')}; }}
QWidget#area_header {{ background:{t['surface.header']}; border:0; border-bottom:1px solid {t['border.subtle']};
    border-top-left-radius:{r('radius.area')}; border-top-right-radius:{r('radius.area')}; }}
QWidget#area_header[focused="true"] {{ background:{t['surface.header']}; border-bottom:1px solid {t['accent.strong']}; }}
QWidget#area_content,QWidget#panel,QWidget#inspector,QWidget#browser_panel,QWidget#properties_page,QWidget#properties {{ background:transparent; }}
QWidget#area_content {{ border-bottom-left-radius:{r('radius.area')}; border-bottom-right-radius:{r('radius.area')}; }}
QWidget#panel_header {{ background:{t['surface.header']}; border-bottom:1px solid {t['border.subtle']}; }}
QFrame#pick_target {{ border:2px solid {t['accent']}; border-radius:{r('radius.area')}; background:transparent; }}
QWidget#area_gap {{ background:{t['surface.window']}; }}
QTreeView#lens_browser::item {{ padding:0 {px(2)}; }}

/* Top bar and lens strip */
QWidget#top_bar {{ background:{t['surface.window']}; }}
QWidget#lens_strip {{ background:{t['surface.rail']}; border-top:1px solid {t['border.subtle']}; border-bottom:1px solid {t['surface.canvas']}; }}
QPushButton#link[resolution="true"] {{ text-align:right; color:{t['text.secondary']}; font-size:{f('caption')}; }}
QLabel#preview_canvas {{ background:{t['surface.canvas']}; color:{t['text.secondary']}; }}
QWidget#study_footer {{ background:{t['surface.area']}; border-top:1px solid {t['border.default']}; }}
QLineEdit QToolButton {{ min-height:0; max-height:{px(18)}; padding:0; border:0; }}
QLineEdit QToolButton:hover {{ background:transparent; }}
QFrame#strip_divider {{ color:{t['border.default']}; background:{t['border.default']}; border:0; margin:{px(10)} {px(4)}; }}
QLabel#readout_caption {{ font-size:{f('caption')}; color:{t['text.muted']}; padding:0 {px(5)}; }}
QWidget#lens_strip QDoubleSpinBox,QWidget#lens_strip QToolButton#summary_value,QWidget#lens_strip QToolButton#format_value,
QWidget#lens_strip QToolButton#metric_value,QWidget#lens_strip QToolButton#static_value {{
    background:transparent; border:1px solid transparent; border-radius:{r('radius.control')};
    font-size:{f('readout')}; font-weight:500; padding:0 {px(4)}; min-height:{max(1, control - 4)}px;  max-height:{px(200)};}}
QWidget#lens_strip QDoubleSpinBox:hover,QWidget#lens_strip QToolButton#summary_value:hover,QWidget#lens_strip QToolButton#format_value:hover,
QWidget#lens_strip QToolButton#metric_value:hover {{
    background:{t['surface.field']}; border-color:{t['border.default']}; }}
QAbstractSpinBox[mixed="true"] {{ color:{t['text.muted']}; }}
QAbstractSpinBox[error="true"],QWidget#lens_strip QDoubleSpinBox[error="true"] {{ border-color:{t['state.error']}; }}
QWidget#lens_strip QDoubleSpinBox:enabled {{ background:{t['surface.field']}; border-bottom-color:{t['border.field']}; }}
QWidget#lens_strip QDoubleSpinBox:focus {{ background:{t['surface.field']}; border-color:{t['accent']}; }}
QWidget#lens_strip QDoubleSpinBox[error="true"]:focus {{ border-color:{t['state.error']}; background:{t['state.error.bg']}; }}
QWidget#lens_strip QToolButton#format_value {{ padding-right:{px(16)}; }}
/* Key metrics read like the lens summary: caption over value on the same two lines; the value is the click target. */
QWidget#metric {{ background:transparent; border:0; }}
QWidget#metric[state="stale"] QToolButton#metric_value {{ color:{t['state.stale']}; }}
QWidget#metric[state="failed"] QToolButton#metric_value {{ color:{t['state.error']}; }}
QToolButton#document_switcher {{ font-size:{f('readout')}; font-weight:600; padding:0 {px(18)} 0 {px(6)}; min-height:{control + scaled(4)}px; max-height:{control + scaled(4)}px; }}

/* Workspace tabs */
QToolButton#workspace_tab {{ border:1px solid transparent; border-bottom:2px solid transparent; border-radius:0; padding:0 {px(8)}; margin:0; color:{t['text.secondary']}; background:transparent; min-height:0; max-height:{size('top.bar.height') - scaled(4)}px; }}
QToolButton#workspace_tab:hover {{ color:{t['text.primary']}; background:{t['surface.header']}; }}
QToolButton#workspace_tab:checked {{ color:{t['text.primary']}; background:{t['surface.rail']}; border-bottom:2px solid {t['accent']}; }}
QToolButton#workspace_tab:focus,QToolButton#properties_tab:focus {{ border-color:{t['accent.hover']}; }}
QToolButton#workspace_tab[popupMode="2"] {{ padding-right:{px(19)}; color:{t['accent.hover']}; }}
QToolButton#workspace_tab:checked:hover {{ background:{t['surface.raised']}; }}
QToolButton#workspace_tab:checked:focus {{ border-bottom-color:{t['accent']}; }}
QLabel#workspace_hint {{ color:{t['text.muted']}; font-size:{f('caption')}; padding:0 {px(10)}; }}
QToolButton#start_menu {{ color:{t['text.secondary']}; }}
QToolButton#window_shortcut {{ color:{t['text.secondary']}; font-size:{f('caption')}; padding:0 {px(3)}; max-height:{size('lens.strip.height') - scaled(4)}px; }}
QToolButton#workspace_add {{ color:{t['text.secondary']}; font-size:{f('title')}; padding:0 {px(8)}; }}

/* Typography roles */
QLabel#panel_title,QLabel#area_title {{ font-size:{f('label.strong')}; font-weight:600; color:{t['text.primary']}; }}
QLabel#breadcrumb {{ font-size:{f('caption')}; color:{t['text.secondary']}; }}
QLabel#section_heading {{ font-size:{f('section')}; font-weight:600; color:{t['text.primary']}; padding-top:{px(6)}; padding-bottom:{px(2)}; }}
QLabel#dialog_title,QLabel#empty_title {{ font-size:{f('title')}; font-weight:600; padding-bottom:{px(2)}; }}
QLabel#details,QLabel#caption,QLabel#section_note {{ font-size:{f('caption')}; color:{t['text.muted']}; }}
QLabel#muted,QLabel#summary {{ color:{t['text.secondary']}; }}
QLabel#hint {{ color:{t['text.muted']}; font-size:{f('caption')}; }}
QLabel#property_label {{ color:{t['text.secondary']}; }}
QLabel#warning,QLabel#stale {{ color:{t['state.stale']}; }}
QLabel#error,QLabel#details[invalid="true"] {{ color:{t['state.error']}; }}
QLabel#success {{ color:{t['state.success']}; }}
QLabel#document_name {{ font-size:{f('label.strong')}; font-weight:600; }}

/* Result badges and banners */
QLabel#panel_state,QLabel#badge_stale {{ font-size:{f('caption')}; color:{t['state.stale']}; background:{t['state.stale.bg']}; border-radius:{r('radius.badge')}; padding:0 {px(6)}; }}
QLabel#badge_updating {{ font-size:{f('caption')}; color:{t['text.secondary']}; padding:0 {px(6)}; }}
QLabel#badge_failed {{ font-size:{f('caption')}; color:{t['state.error']}; background:{t['state.error.bg']}; border-radius:{r('radius.badge')}; padding:0 {px(6)}; }}
QWidget#banner {{ background:{t['state.info.bg']}; border-radius:{r('radius.control')}; }}
QWidget#banner[kind="stale"] {{ background:{t['state.stale.bg']}; }}
QWidget#banner[kind="error"] {{ background:{t['state.error.bg']}; }}
QFrame#inline_editor {{ border:1px solid {t['accent.strong']}; border-radius:{r('radius.window')}; background:{t['surface.panel']}; margin-bottom:{px(6)}; }}

/* Panels: Properties sections and grouped settings */
QFrame#section {{ background:{t['surface.area']}; border-radius:{r('radius.control')}; }}
QWidget#properties_page QFrame#section {{ background:transparent; border-radius:0; border-top:1px solid {t['border.default']}; }}
QToolButton#section_toggle,QToolButton#section_toggle:checked {{ border:0; background:transparent; color:{t['text.primary']};
    font-weight:600; font-size:{f('label.strong')}; padding:0 {px(3)}; text-align:left; }}
QToolButton#section_toggle:hover {{ color:{t['accent.hover']}; background:{t['surface.header']}; }}
QToolButton#section_toggle:focus {{ color:{t['accent.hover']}; background:{t['accent.bg']}; }}
QGroupBox {{ background:{t['surface.panel']}; border:0; border-radius:{r('radius.window')}; margin-top:{px(6)};
    padding:{px(30)} {px(10)} {px(8)} {px(10)}; font-weight:600; font-size:{f('label.strong')}; }}
QGroupBox::title {{ subcontrol-origin:padding; subcontrol-position:top left; left:{px(10)}; top:{px(7)}; color:{t['text.primary']}; }}

/* Buttons */
QPushButton#link {{ background:transparent; border:0; color:{t['accent']}; text-align:left; padding:{px(2)} 0; min-height:{max(1, row - scaled(6))}px; }}
QPushButton#link:hover {{ color:{t['accent.hover']}; text-decoration:underline; }}
QPushButton#link:disabled {{ color:{t['text.muted']}; }}
QPushButton {{ background:{t['surface.raised']}; border:1px solid {t['border.default']}; border-radius:{r('radius.control')};
    padding:0 {px(10)}; min-height:{control - 2}px; max-height:{control - 2}px; }}
QPushButton:hover {{ background:{t['surface.raised.hover']}; border-color:{t['border.strong']}; }}
QPushButton:pressed {{ background:{t['surface.header']}; }}
QPushButton#primary {{ background:{t['accent']}; border-color:{t['accent']}; color:{t['surface.window']}; font-weight:600; }}
QPushButton#primary:hover {{ background:{t['accent.hover']}; border-color:{t['accent.hover']}; }}
QPushButton#primary:focus {{ border:2px solid {t['surface.canvas']}; }}
QPushButton#primary:disabled {{ background:{t['surface.header']}; border-color:{t['border.subtle']}; color:{t['text.muted']}; }}
QPushButton:disabled {{ background:{t['surface.header']}; border-color:{t['border.subtle']}; color:{t['text.muted']}; }}
QPushButton:focus {{ border:{focus}px solid {t['accent']}; }}
QToolButton {{ background:transparent; border:1px solid transparent; border-radius:{r('radius.control')}; padding:0 {px(6)}; min-height:{control - 2}px; max-height:{control - 2}px; }}
QToolButton:hover {{ background:{t['surface.raised']}; }}
QToolButton:pressed,QToolButton:checked {{ background:{t['accent.bg']}; color:{t['accent.hover']}; }}
QToolButton:checked:hover {{ background:{t['accent.selected']}; color:{t['text.primary']}; }}
QToolButton:checked:focus {{ border-color:{t['accent.hover']}; }}
QToolButton:disabled {{ color:{t['text.muted']}; }}
QToolButton:focus {{ border-color:{t['accent']}; }}
QToolButton::menu-indicator {{ image:url("{_ICONS}/chevron_down.svg"); subcontrol-origin:padding; subcontrol-position:right center; width:{px(10)}; height:{px(10)}; right:{px(3)}; }}
QToolButton[popupMode="2"] {{ padding-right:{px(16)}; }}
QToolButton#editor_menu::menu-indicator,QToolButton#workspace_add::menu-indicator,QToolButton#icon_menu::menu-indicator {{ image:none; width:0; }}
QToolButton#icon_menu {{ padding-right:{px(5)}; }}
QToolButton#editor_menu {{ font-weight:600; padding:0 {px(6)}; }}
QToolButton#status_button {{ padding:0; min-height:0; max-height:{px(200)}; }}
QToolButton#properties_tab {{ border:1px solid transparent; border-radius:{r('radius.control')}; padding:0; margin:0; font-size:{f('caption')}; color:{t['text.secondary']}; max-height:{px(80)}; }}
/* Icon-only tool buttons are square at the control height. */
QToolButton[icon_only="true"],QToolButton#editor_menu[icon_only="true"],QToolButton#icon_menu[icon_only="true"] {{
    padding:0; min-width:{control - 2}px; max-width:{control - 2}px; min-height:{control - 2}px; max-height:{control - 2}px; }}
QToolButton#window_shortcut[icon_only="true"] {{ padding:0; }}
QToolButton#properties_tab:hover {{ background:{t['surface.raised']}; }}
QToolButton#properties_tab:checked {{ background:{t['accent.bg']}; color:{t['accent.hover']}; border-left:2px solid {t['accent']}; }}

/* Segmented controls: one inset track, the active choice raised */
QWidget#segmented {{ background:{t['surface.field']}; max-height:{control}px; border-radius:{r('radius.control')}; }}
#segmented QToolButton {{ border:1px solid transparent; border-radius:{r('radius.control')}; padding:0 {px(7)}; margin:0; background:transparent; color:{t['text.secondary']}; }}
#segmented QToolButton:hover {{ color:{t['text.primary']}; background:{t['surface.header']}; }}
#segmented QToolButton:checked {{ background:{t['accent.bg']}; color:{t['accent.hover']}; }}
#segmented QToolButton:checked:hover {{ background:{t['accent.selected']}; color:{t['text.primary']}; }}
#segmented QToolButton:focus {{ border:1px solid {t['accent.hover']}; }}

/* Fields: inset, no spin arrows; values are scrubbed or typed */
QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox,QKeySequenceEdit {{ background:{t['surface.field']}; border:1px solid {t['border.default']}; border-bottom-color:{t['border.field']}; border-radius:{r('radius.control')};
    padding:0 {px(6)}; min-height:{control - 2}px; max-height:{control - 2}px; selection-background-color:{t['accent.bg']}; font-size:{f('data')}; }}
QLineEdit:hover,QDoubleSpinBox:hover,QSpinBox:hover,QComboBox:hover {{ background:{t['surface.field.hover']}; border-color:{t['border.field.hover']}; }}
QLineEdit:focus,QDoubleSpinBox:focus,QSpinBox:focus,QComboBox:focus {{ border:{focus}px solid {t['accent']}; }}
QLineEdit[error="true"],QDoubleSpinBox[error="true"],QDoubleSpinBox[error="true"]:focus {{ border:1px solid {t['state.error']}; background:{t['state.error.bg']}; }}
QLineEdit:disabled,QDoubleSpinBox:disabled,QSpinBox:disabled,QComboBox:disabled {{ color:{t['text.muted']}; border-color:{t['border.subtle']}; background:transparent; }}
QDoubleSpinBox::up-button,QDoubleSpinBox::down-button,QSpinBox::up-button,QSpinBox::down-button {{ width:0; border:0; }}
QComboBox {{ background:{t['surface.field']}; padding-right:{px(20)}; }}
QComboBox:hover {{ background:{t['surface.raised.hover']}; }}
QComboBox:editable {{ background:{t['surface.field']}; }}
QComboBox::drop-down {{ border:0; width:{px(18)}; }}
QComboBox::down-arrow {{ image:url("{_ICONS}/chevron_down.svg"); width:{px(10)}; height:{px(10)}; }}
QComboBox QAbstractItemView {{ background:{t['surface.overlay']}; selection-background-color:{t['accent.bg']}; padding:{px(4)}; border:1px solid {t['border.strong']}; outline:0; }}
QPlainTextEdit,QTextEdit,QTextBrowser {{ background:{t['surface.field']}; border:1px solid {t['border.subtle']}; border-radius:{r('radius.control')}; selection-background-color:{t['accent.bg']}; }}
QCheckBox,QRadioButton {{ spacing:{px(7)}; }}
QCheckBox::indicator {{ width:{px(14)}; height:{px(14)}; border:1px solid {t['border.field']}; border-radius:{px(3)}; background:{t['surface.field']}; }}
QCheckBox::indicator:hover {{ border-color:{t['accent']}; }}
QCheckBox::indicator:checked {{ background:{t['accent.bg']}; border-color:{t['accent']}; image:url("{_ICONS}/check.svg"); }}
QCheckBox::indicator:focus {{ border-color:{t['accent.hover']}; }}
QCheckBox::indicator:disabled {{ background:transparent; border-color:{t['border.subtle']}; }}

/* Lists, trees and tables */
QTreeWidget,QTreeView,QListWidget,QListView {{ background:transparent; border:0; outline:0; alternate-background-color:{t['surface.header']}; }}
QTreeWidget::item,QTreeView::item,QListWidget::item,QListView::item {{ padding:{px(1)} {px(4)}; min-height:{row - scaled(2)}px; border-radius:{px(3)}; }}
QTreeWidget::item:selected,QTreeView::item:selected,QListWidget::item:selected,QListView::item:selected {{ background:{t['accent.bg']}; color:{t['text.primary']}; }}
QTreeWidget::item:hover,QTreeView::item:hover,QListWidget::item:hover,QListView::item:hover {{ background:{t['surface.raised']}; }}
QTreeView::branch {{ background:transparent; }}
QTreeView::branch:has-children:closed {{ image:url("{_ICONS}/chevron.svg"); }}
QTreeView::branch:has-children:open {{ image:url("{_ICONS}/chevron_down.svg"); }}
QTreeView::item:selected:hover,QListView::item:selected:hover {{ background:{t['accent.selected']}; color:{t['text.primary']}; }}
QTreeView::item:selected:focus,QListView::item:selected:focus {{ border-left:2px solid {t['accent']}; }}
QTableWidget,QTableView {{ background:{t['surface.area']}; alternate-background-color:{t['surface.header']}; gridline-color:{t['border.subtle']}; border:0;
    selection-background-color:{t['accent.bg']}; selection-color:{t['text.primary']}; outline:0; font-size:{f('data')}; }}
QTableWidget::item,QTableView::item {{ padding:0 {px(6)}; }}
QHeaderView {{ background:{t['surface.header']}; }}
QHeaderView::section {{ background:{t['surface.header']}; border:0; border-right:1px solid {t['border.subtle']}; border-bottom:1px solid {t['border.default']};
    padding:{px(3)} {px(6)}; color:{t['text.secondary']}; font-size:{f('caption')}; font-weight:600; }}
QTableCornerButton::section {{ background:{t['surface.header']}; border:0; }}
QListWidget#page_list,QListWidget#tool_strip {{ background:{t['surface.rail']}; border-right:1px solid {t['border.subtle']}; padding:{px(4)}; }}
QListWidget#tool_strip::item {{ padding:0; font-size:{f('caption')}; }}
QListWidget#command_list::item {{ padding:{px(4)} {px(8)}; }}
QListWidget#page_list::item {{ padding:{px(5)} {px(10)}; margin:{px(1)} 0; }}
QWidget#properties_tabs {{ background:{t['surface.rail']}; border-right:1px solid {t['border.subtle']}; border-bottom-left-radius:{r('radius.area')}; }}

/* Tabs */
QTabWidget::pane {{ border:0; border-top:1px solid {t['border.subtle']}; background:transparent; }}
QTabBar::tab {{ background:transparent; color:{t['text.secondary']}; border:0; border-bottom:2px solid transparent; padding:{px(5)} {px(12)}; }}
QTabBar::tab:selected {{ color:{t['text.primary']}; border-bottom:2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color:{t['text.primary']}; }}
QTabBar::close-button {{ image:url("{_ICONS}/cancel.svg"); subcontrol-position:right; margin:{px(2)}; padding:1px; border-radius:2px; }}
QTabBar::close-button:hover {{ background:{t['border.strong']}; }}

/* Menus and tooltips */
QMenuBar {{ background:transparent; padding:{px(2)} {px(4)}; }}
QMenuBar::item {{ padding:{px(3)} {px(6)}; background:transparent; border-radius:{r('radius.control')}; color:{t['text.secondary']}; }}
QMenuBar::item:selected {{ background:{t['surface.raised']}; color:{t['text.primary']}; }}
QMenu {{ background:{t['surface.overlay']}; border:1px solid {t['border.strong']}; border-radius:{r('radius.window')}; padding:{px(4)}; }}
QMenu::item {{ padding:{px(5)} {px(24)} {px(5)} {px(24)}; border-radius:{r('radius.control')}; }}
QMenu::item:selected {{ background:{t['accent.selected']}; }}
QMenu::item:disabled {{ color:{t['text.muted']}; }}
QMenu::separator {{ height:1px; background:{t['border.default']}; margin:{px(4)} {px(6)}; }}
QMenu::section {{ color:{t['text.muted']}; font-size:{f('caption')}; padding:{px(6)} {px(8)} {px(2)} {px(8)}; }}
QMenu::indicator {{ width:{px(12)}; height:{px(12)}; left:{px(4)}; }}
QMenu::indicator:checked {{ image:url("{_ICONS}/check.svg"); }}
QToolTip,QLabel#gallery_tooltip {{ background:{t['surface.overlay']}; color:{t['text.primary']}; border:1px solid {t['border.strong']}; border-radius:{r('radius.control')}; padding:{px(5)} {px(7)}; }}

/* Scrollbars, splitters, sliders and progress */
QScrollArea {{ border:0; background:transparent; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}
QScrollBar:vertical {{ background:transparent; width:{px(10)}; margin:{px(2)}; }}
QScrollBar:horizontal {{ background:transparent; height:{px(10)}; margin:{px(2)}; }}
QScrollBar::handle {{ background:{t['border.field']}; border-radius:{px(3)}; min-height:{px(24)}; min-width:{px(24)}; }}
QScrollBar::handle:hover {{ background:{t['border.field.hover']}; }}
QScrollBar::add-line,QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page,QScrollBar::sub-page {{ background:transparent; }}
QSplitter {{ background:{t['surface.window']}; }}
QSplitter::handle {{ background:{t['surface.window']}; }}
QSplitter::handle:hover,QWidget#area_gap:hover {{ background:{t['accent.strong']}; }}
QSlider::groove:horizontal {{ height:{px(4)}; background:{t['surface.field']}; border-radius:2px; }}
QSlider::sub-page:horizontal {{ background:{t['accent.strong']}; border-radius:2px; }}
QSlider::handle:horizontal {{ background:{t['text.primary']}; border:0; width:{px(12)}; height:{px(12)}; margin:-{px(4)} 0; border-radius:{px(6)}; }}
QProgressBar {{ border:0; background:{t['surface.raised']}; border-radius:2px; text-align:center; }}
QProgressBar[textVisible="false"] {{ max-height:{px(4)}; }}
QProgressBar::chunk {{ background:{t['accent.bg']}; border-radius:2px; }}
QProgressBar[textVisible="false"]::chunk {{ background:{t['accent']}; }}
QStatusBar {{ background:{t['surface.window']}; color:{t['text.secondary']}; font-size:{f('caption')}; min-height:{size('status.height')}px; }}
QStatusBar::item {{ border:0; }}
QDockWidget {{ titlebar-close-icon:url(); titlebar-normal-icon:url(); }}
"""
        return style
    finally:
        UI_SCALE, DENSITY = previous[0], previous[2]
        if HIGH_CONTRAST != previous[1]:
            set_contrast(previous[1])


STYLE = build_style(100, False)


def apply_style(app):
    """Restyle the application at the current scale, contrast and density."""
    app.setStyleSheet(build_style())


def mark_icon_only(button):
    """Icon-only tool buttons are square; called again when a button's style changes."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit
    # Qt positions the clear action inside the field using its own icon metrics.
    value = (button.toolButtonStyle() == Qt.ToolButtonIconOnly and not button.icon().isNull()
             and button.objectName() not in ('properties_tab', 'status_button')
             and not isinstance(button.parentWidget(), QLineEdit))
    if button.property('icon_only') != value:
        button.setProperty('icon_only', value)
        button.style().unpolish(button)
        button.style().polish(button)


class _ComboElide(QObject):
    """A combo box narrower than its choice shows the text shortened with an ellipsis; painted as
    QComboBox paints itself, with the shortened text."""
    def eventFilter(self, combo, event):
        if event.type() != QEvent.Paint or combo.isEditable():
            return False
        from PySide6.QtWidgets import QStyle, QStyleOptionComboBox, QStylePainter
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        style = combo.style()
        field = style.subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, combo)
        room = field.width() - (option.iconSize.width() + 4 if not option.currentIcon.isNull() else 0)
        text = combo.fontMetrics().elidedText(option.currentText, Qt.ElideRight, max(0, room))
        if text == option.currentText:
            return False
        option.currentText = text
        painter = QStylePainter(combo)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        painter.end()
        return True


_COMBO_ELIDE = None


def apply_theme(app):
    global _COMBO_ELIDE
    if _COMBO_ELIDE is None:
        _COMBO_ELIDE = _ComboElide()
    # Qt's offscreen Windows plugin has no registry font database. Load the
    # installed Windows face for the same readable UI in automated captures.
    if app.platformName() in ('offscreen', 'minimal'):
        import os
        fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
        for name in ('segoeui.ttf', 'segoeuib.ttf', 'segoeuii.ttf'):
            if (fonts / name).exists():
                QFontDatabase.addApplicationFont(str(fonts / name))
    from PySide6.QtWidgets import QProxyStyle, QStyle

    class StudioStyle(QProxyStyle):
        """Fusion without permanently underlined mnemonics; Alt still reaches menus."""
        def styleHint(self, hint, option=None, widget=None, data=None):
            if hint == QStyle.SH_UnderlineShortcut:
                return 0
            return super().styleHint(hint, option, widget, data)

        def pixelMetric(self, metric, option=None, widget=None):
            # Icons follow the interface scale with the text.
            if metric in (QStyle.PM_SmallIconSize, QStyle.PM_ToolBarIconSize, QStyle.PM_ButtonIconSize,
                          QStyle.PM_ListViewIconSize, QStyle.PM_TabBarIconSize):
                return max(16, round(16 * UI_SCALE))
            return super().pixelMetric(metric, option, widget)

        def polish(self, target):
            # Number fields read like table cells: right aligned, typed or scrubbed, no spin arrows.
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QAbstractSpinBox, QAbstractButton
            # polish() also receives the palette and the application; only widgets are named here.
            from PySide6.QtWidgets import QToolButton
            if isinstance(target, QToolButton):
                mark_icon_only(target)
            if isinstance(target, QAbstractButton) and target.objectName() == 'qt_tableview_cornerbutton' and not target.accessibleName():
                target.setAccessibleName('Select all cells')
            from PySide6.QtWidgets import QComboBox
            if isinstance(target, QComboBox) and not target.property('lens_elide'):
                target.setProperty('lens_elide', True)
                target.installEventFilter(_COMBO_ELIDE)
            if isinstance(target, QAbstractSpinBox) and not target.property('keep_alignment'):
                target.setButtonSymbols(QAbstractSpinBox.NoButtons)
                if target.alignment() & Qt.AlignLeft:
                    target.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return super().polish(target)

    app.setStyle(StudioStyle('Fusion'))
    app.setApplicationName('Lens Studio')
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / 'assets' / 'application.svg')))
    apply_palette(app)
    font = QFont(UI_FAMILY, 10)
    try:
        # Tabular figures: digits share one width, so values in fields and tables line up.
        font.setFeature(QFont.Tag('tnum'), 1)
    except (AttributeError, TypeError, ValueError):
        pass
    app.setFont(font)
    app.setStyleSheet(STYLE)
    from .accessibility import install_accessibility
    install_accessibility(app)
    from .preferences import apply_preferences, readability
    settings = app_settings('Readability')
    apply_preferences(app, *readability(settings))
    from .dialogs import install_dialog_polish
    install_dialog_polish(app)


def apply_palette(app):
    palette = QPalette()
    for role, name in [(QPalette.Window, 'surface.window'), (QPalette.WindowText, 'text.primary'),
                       (QPalette.Base, 'surface.field'), (QPalette.AlternateBase, 'surface.header'),
                       (QPalette.Text, 'text.primary'), (QPalette.Button, 'surface.raised'),
                       (QPalette.ButtonText, 'text.primary'), (QPalette.Highlight, 'accent.bg'),
                       (QPalette.HighlightedText, 'text.primary'), (QPalette.ToolTipBase, 'surface.overlay'),
                       (QPalette.ToolTipText, 'text.primary'), (QPalette.Link, 'accent'),
                       (QPalette.Mid, 'border.default'), (QPalette.Light, 'border.strong'),
                       (QPalette.PlaceholderText, 'text.muted')]:
        palette.setColor(role, QColor(TOKENS[name]))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(TOKENS['text.muted']))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(TOKENS['text.muted']))
    palette.setColor(QPalette.Disabled, QPalette.WindowText, QColor(TOKENS['text.muted']))
    app.setPalette(palette)

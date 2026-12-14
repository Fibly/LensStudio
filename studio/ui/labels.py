"""Readable column and setting names for result keys shown in tables."""

COLUMNS = {
    'field_deg': 'Field (°)',
    'field_x_deg': 'Field X (°)',
    'field_y_deg': 'Field Y (°)',
    'wavelength_um': 'Wavelength (µm)',
    'rms_mm': 'RMS radius (mm)',
    'rms_x_mm': 'RMS X (mm)',
    'rms_y_mm': 'RMS Y (mm)',
    'centroid_x_mm': 'Centroid X (mm)',
    'centroid_y_mm': 'Centroid Y (mm)',
    'throughput_fraction': 'Transmission',
    'valid_rays': 'Valid rays',
    'clipped': 'Clipped rays',
    'numerical': 'Numerical failures',
    'distance_mm': 'Distance (mm)',
    'efl_mm': 'Focal length (mm)',
}


def column_label(key):
    """Known keys get their label; others become sentence case with units in parentheses."""
    if key in COLUMNS:
        return COLUMNS[key]
    words = str(key).split('_')
    units = {'mm': '(mm)', 'um': '(µm)', 'deg': '(°)', 'nm': '(nm)', 'fraction': '(fraction)', 'ms': '(ms)', 'percent': '(%)'}
    unit = units.get(words[-1]) if len(words) > 1 else None
    if unit:
        words = words[:-1]
    text = ' '.join(words).strip()
    text = text[:1].upper() + text[1:]
    return text + (' ' + unit if unit else '')


RENDER_SETTINGS = {
    'render_samples': 'Final samples', 'flare_passes': 'Flare passes', 'flare_rays': 'Flare rays per pass',
    'reflection_order': 'Reflection order', 'path_budget': 'Reflection path budget', 'sampler': 'Final sampler',
    'exposure': 'Display exposure (EV)', 'bokeh_backend': 'Bokeh backend', 'flare_backend': 'Flare backend',
    'flare_grid': 'Flare pupil grid', 'flare_refinement': 'Flare refinement levels', 'flare_width': 'Flare width (px)',
    'flare_height': 'Flare height (px)', 'subject_scale': 'Subject scale', 'subject_x': 'Subject X (mm)',
    'subject_y': 'Subject Y (mm)', 'subject_rotation_y': 'Subject rotation Y (°)', 'environment_strength': 'Environment light',
    'light_intensity': 'Key light intensity', 'light_x': 'Light angle X', 'light_y': 'Light angle Y',
}
RENDER_SETTING_KEYS = {label: key for key, label in RENDER_SETTINGS.items()}
VALUES = {'direct_solid_angle': 'Direct solid angle', 'legacy_stop': 'Legacy stop sampling', 'cuda': 'CUDA', 'optix': 'OptiX', 'cpu': 'CPU'}
VALUE_KEYS = {label: key for key, label in VALUES.items()}


def setting_key(text):
    return RENDER_SETTING_KEYS.get(text, text)


def value_key(text):
    return VALUE_KEYS.get(text, text)

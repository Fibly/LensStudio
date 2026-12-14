"""Project-owned render dimensions and wavelength-balanced sample budgets."""
import math

DEFAULT_REFERENCE_SAMPLES = 1024
DEFAULT_OUTPUT_LONG_EDGE = 1280
DEFAULT_PREVIEW_SCALE = 50
MIN_DIMENSION = 16
MAX_DIMENSION = 8192
MAX_OUTPUT_PIXELS = 32_000_000
MAX_REFERENCE_SAMPLES = 100_000


def whole_number(value, label, minimum, maximum):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or int(value) != value):
        raise ValueError(label + ' must be a whole number')
    if not minimum <= value <= maximum:
        raise ValueError(f'{label} must be between {minimum:,} and {maximum:,}')
    return int(value)


def reference_samples(project):
    return whole_number(project.preview.get('render_samples', DEFAULT_REFERENCE_SAMPLES),
                        'Final samples', 1, MAX_REFERENCE_SAMPLES)


def output_long_edge(project):
    legacy = max(project.preview.get('flare_width', DEFAULT_OUTPUT_LONG_EDGE),
                 project.preview.get('flare_height', 720))
    return whole_number(project.preview.get('output_long_edge', legacy),
                        'Output longest side', MIN_DIMENSION, MAX_DIMENSION)


def preview_scale(project):
    return whole_number(project.preview.get('preview_scale', DEFAULT_PREVIEW_SCALE),
                        'Preview scale', 1, 100)


def sensor_dimensions(project, longest_side):
    scale = longest_side / max(project.sensor_width, project.sensor_height)
    return (max(1, math.floor(project.sensor_width * scale + .5)),
            max(1, math.floor(project.sensor_height * scale + .5)))


def validate_dimensions(width, height):
    width = whole_number(width, 'Image width', MIN_DIMENSION, MAX_DIMENSION)
    height = whole_number(height, 'Image height', MIN_DIMENSION, MAX_DIMENSION)
    if width * height > MAX_OUTPUT_PIXELS:
        raise ValueError('Output resolution must not exceed 32 million pixels')
    return width, height


def output_dimensions(project):
    return validate_dimensions(*sensor_dimensions(project, output_long_edge(project)))


def preview_dimensions(project):
    # Derive both axes from the physical sensor, rather than rounding an
    # already rounded output height for a second time.
    edge = output_long_edge(project) * preview_scale(project) / 100
    return sensor_dimensions(project, edge)


def validate_settings(project):
    reference_samples(project)
    preview_scale(project)
    output_dimensions(project)


def complete_frame_scene(project):
    """Subjects integrated as one frame; imported scenes retain sampled rendering."""
    from .frame import supports
    return supports(project)


def export_preset(project, *, desqueezed=False):
    width, height = output_dimensions(project)
    factor = project.preview.get('desqueeze', 1.) if desqueezed else 1.
    validate_dimensions(max(1, round(width * factor)), height)
    if complete_frame_scene(project):
        return {'mode': 'reference', 'backend': 'cuda',
                'width': width, 'height': height, 'work': 'complete_frame', 'frames': 1,
                'require_resolved': True, 'desqueeze': factor}
    requested = reference_samples(project)
    return {'mode': 'reference', 'backend': 'cuda',
            'width': width, 'height': height, 'samples': requested,
            'balance_wavelengths': True, 'desqueeze': factor,
            'require_qualified': True, 'minimum_samples': requested}

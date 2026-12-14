"""Generate editable SVG diagrams and offline PNGs for the native Help browser.

These are explanatory diagrams, not simulated measurements or edited screenshots.
Regenerate with: .venv/Scripts/python.exe scripts/generate_help_visuals.py
"""
import argparse
import hashlib
from html import escape
import json
import shutil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# The diagrams use the application's own colour tokens.
from studio.ui.theme import TOKENS

BG = TOKENS['surface.window']
PANEL = TOKENS['surface.panel']
BORDER = TOKENS['border.strong']
INK = TOKENS['text.primary']
MUTED = TOKENS['text.secondary']
CYAN = TOKENS['accent']
CYAN_FILL = TOKENS['accent.bg']
CYAN_LIGHT = TOKENS['accent.hover']
SOLID = TOKENS['surface.raised.hover']
GOLD = TOKENS['selection']
GREEN = TOKENS['state.success']


def text(x, y, value, size=18, color=INK, anchor='start'):
    return f'<text x="{x}" y="{y}" font-family="Segoe UI" font-size="{size}" fill="{color}" text-anchor="{anchor}">{escape(value)}</text>'


def wrapped(value, width, size):
    from PySide6.QtGui import QFont, QFontMetricsF
    font = QFont('Segoe UI')
    font.setPixelSize(size)
    metrics = QFontMetricsF(font)
    lines = []
    line = ''
    for word in value.split():
        trial = (line + ' ' + word).strip()
        if line and metrics.horizontalAdvance(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def rect(x, y, width, height, fill=PANEL, stroke=BORDER, radius=12):
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" fill="{fill}" stroke="{stroke}"/>'


def path(d, color=CYAN, width=3, fill='none', extra=''):
    return f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{width}" {extra}/>'


def arrow(x1, y1, x2, y2, color=CYAN):
    return path(f'M{x1},{y1} L{x2},{y2}', color, extra='marker-end="url(#arrow)"')


def circle(x, y, radius, color=CYAN, fill='none'):
    return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{fill}" stroke="{color}" stroke-width="2"/>'


def card(x, y, width, title, lines, color=CYAN, height=150):
    return rect(x, y, width, height) + text(x + 16, y + 31, title, 20, color) + ''.join(
        text(x + 16, y + 65 + i * 25, value, 17) for i, value in enumerate(lines))


def diagram(title, subtitle, drawing, footer=''):
    lines = wrapped(footer, 672, 16)
    assert len(lines) <= 2, title
    foot = ''.join(text(24, 337 - (len(lines) - 1) * 18 + i * 18, line, 16, MUTED) for i, line in enumerate(lines))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="360" viewBox="0 0 720 360">
<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L6,3 L0,6" fill="none" stroke="{CYAN}" stroke-width="1.4"/></marker></defs>
<rect width="720" height="360" rx="16" fill="{BG}"/>
<g font-family="Segoe UI">{text(24, 39, title, 26)}{text(24, 69, subtitle, 17, MUTED)}
{drawing}{foot}</g></svg>'''


def drawings():
    result = {}
    draw = ''.join(card(24 + (i % 3) * 228, 96 + (i // 3) * 110, 216, title, lines, height=100) for i, (title, lines) in enumerate([
        ('1  Layout', ['Lens, image and', 'Properties together']),
        ('2  Design', ['Edit the prescription', 'in the Table']),
        ('3  Look', ['Chart and bokeh', 'images side by side']),
        ('4  Analyze', ['Spot, MTF, distortion', 'and field curvature']),
        ('5  Optimize', ['Goals and allowed', 'changes, then Run']),
        ('6  Tolerance', ['Tolerances, trials', 'and yield'])]))
    result['workspace-map'] = diagram('Workspaces', 'Six workspaces arrange areas over one design.', draw, 'Ctrl+1 to Ctrl+6 switch workspaces. Each area header chooses its editor.')

    draw = ''
    for i, (title, lines) in enumerate([
        ('Orbit', ['Middle-drag', 'Turn around the lens']),
        ('Pan', ['Shift + middle-drag', 'Translate the view']),
        ('Zoom', ['Mouse wheel', 'Zoom at the pointer'])]):
        x = 24 + i * 232
        draw += card(x, 100, 216, title, lines, height=190)
        # The mouse sits in the card's empty lower corner, clear of the text.
        draw += rect(x + 148, 215, 40, 58, BG, CYAN, 18)
        draw += path(f'M{x + 168},216 V237 M{x + 149},238 H{x + 187}', MUTED, 2)
        draw += rect(x + 164, 222, 8, 18, CYAN, CYAN, 4)
    result['navigation'] = diagram('3D navigation', 'Orbit, pan and zoom affect only the 3D view.', draw, 'F: frame selection · Home: frame all · Escape: restore the view from before the drag')

    draw = rect(24, 100, 672, 207)
    draw += path('M287,138 Q245,203 287,268 L315,268 Q357,203 315,138 Z', CYAN, 2, CYAN_FILL)
    draw += arrow(366, 203, 625, 203) + text(628, 210, 'Z', 23, CYAN)
    draw += path('M97,203 H246 M366,203 H625', CYAN, 2)
    draw += arrow(301, 127, 301, 108, MUTED) + text(272, 123, 'Y', 19, MUTED)
    draw += arrow(235, 265, 212, 280, MUTED) + text(180, 288, 'X', 19, MUTED)
    draw += text(395, 173, 'optical-axis movement', 18, CYAN)
    draw += text(48, 289, 'Z lock on', 18, GOLD)
    result['z-movement'] = diagram('Lens movement along optical Z', 'Z lock is on by default. Disable it to move the lens freely.', draw, 'G starts a move.   X / Y / Z choose an explicit axis.   Exact pose fields remain available.')

    draw = card(24, 100, 330, 'Scene navigation', ['Middle-drag: rotate camera / grid', 'Shift + middle-drag: translate', 'Wheel: change physical depth'], CYAN, 205)
    draw += card(370, 100, 326, 'Image inspection', ['Pan and zoom the displayed pixels.', 'The captured image stays the same.', 'Lens focus is unchanged.'], GOLD, 205)
    draw += rect(51, 246, 35, 26, CYAN_FILL, CYAN, 3) + path('M86,251 L105,242 V276 L86,267 Z', CYAN, 2)
    for x in [208, 233, 258]:
        for y in [250, 271]:
            draw += circle(x, y, 4, GOLD, GOLD)
    draw += arrow(117, 260, 185, 260)
    draw += rect(503, 238, 76, 43, BG, GOLD, 3) + circle(541, 259, 12, GOLD)
    result['scene-navigation'] = diagram('Scene navigation and image inspection', 'The Bokeh lights view supports scene navigation and image inspection.', draw, 'Scene movement can change defocus.   Image inspection changes only the view.')

    draw = ''
    for i, (label, fill, stroke) in enumerate([('Solid', SOLID, CYAN), ('Wire', 'none', CYAN), ('Fake glass', CYAN_FILL, CYAN_LIGHT)]):
        x = 24 + i * 232
        draw += card(x, 100, 216, label, [], CYAN, 200)
        draw += path(f'M{x + 77},162 Q{x + 43},213 {x + 77},264 L{x + 135},264 Q{x + 166},213 {x + 135},162 Z', stroke, 2, fill)
        draw += path(f'M{x + 106},162 V264', stroke, 1, extra='stroke-dasharray="4 5"')
    result['glass-display'] = diagram('Lens display modes', 'Solid, Wire and Fake glass are display choices for inspecting the lens.', draw, 'Fake glass opacity defaults to 25%.   Shading changes only the display.')

    draw = card(24, 99, 330, 'Exact input', ['Type a value, an expression such', 'as 2*25.4, or units such as 1 in.'], height=192)
    draw += card(370, 99, 326, 'Dragging', ['Drag horizontally across the number.', 'Shift: 10× finer. Ctrl: 10× coarser.'], height=192)
    draw += rect(51, 221, 275, 46, BG) + text(310, 252, '48.125  mm', 22, CYAN, 'end')
    draw += arrow(407, 246, 657, 246) + text(532, 229, 'less  ↔  more', 18, CYAN, 'middle')
    result['precision'] = diagram('Numeric fields', 'A completed value change creates one Undo step.', draw, 'Escape cancels a drag.   Ctrl+Z undoes it.   Display formatting keeps the exact value.')

    draw = arrow(43, 197, 672, 197, MUTED)
    draw += path('M267,122 Q215,197 267,272 L305,272 Q350,197 305,122 Z', CYAN, 2, CYAN_FILL)
    draw += path('M397,110 V166 M397,228 V284', GOLD, 8)
    draw += path('M590,117 V277', GREEN, 5)
    draw += arrow(75, 156, 248, 156) + arrow(75, 237, 247, 237)
    draw += text(76, 129, 'Incident light', 18, CYAN)
    draw += text(176, 101, 'Curved surfaces', 18) + text(354, 101, 'Stop', 18, GOLD)
    draw += text(537, 101, 'Sensor', 18, GREEN)
    draw += text(186, 301, 'glass / spacing', 17) + text(370, 301, 'clear aperture', 17, GOLD)
    draw += text(525, 301, 'image plane', 17, GREEN)
    result['optical-train'] = diagram('Optical train', 'The diagram shows refraction, aperture clipping and image capture.', draw, 'Sizes and spacing are illustrative.   Coatings and absorption affect transported light.')

    draw = rect(24, 100, 672, 206)
    draw += path('M137,151 L525,151 M137,263 L525,263', MUTED, 1)
    draw += text(48, 159, 'Wide', 18) + text(48, 271, 'Tele', 18)
    for y, positions in [(151, (188, 313, 460)), (263, (230, 380, 460))]:
        for x in positions:
            draw += path(f'M{x - 9},{y - 29} Q{x - 22},{y} {x - 9},{y + 29} L{x + 9},{y + 29} Q{x + 22},{y} {x + 9},{y - 29} Z', CYAN, 2, CYAN_FILL)
        draw += path(f'M552,{y - 33} V{y + 33}', GREEN, 4)
    draw += arrow(188, 200, 230, 200) + arrow(313, 200, 380, 200)
    draw += text(570, 154, 'sensor', 17, GREEN) + text(569, 269, 'sensor', 17, GREEN)
    result['zoom-configurations'] = diagram('Zoom configurations', 'Lens groups interpolate between the saved optical configurations.', draw, 'Illustrative motion.   A prescription without zoom dependencies disables Zoom position.')

    draw = rect(24, 98, 672, 211)
    draw += path('M141,127 L490,203 L141,279 M141,127 L584,225 M141,279 L584,181', CYAN, 2)
    draw += path('M491,112 V292', GREEN, 4) + path('M585,112 V292', GOLD, 4)
    draw += text(370, 129, 'best focus', 18, GREEN) + text(592, 284, 'sensor', 18, GOLD)
    draw += circle(651, 178, 4, GREEN, GREEN) + circle(651, 235, 20, GOLD)
    draw += text(46, 288, 'ray cone', 18, CYAN)
    result['focus-planes'] = diagram('Defocus', 'Moving the sensor or scene changes the point-source footprint.', draw, 'Illustrative cone.   Best-focus criteria can differ; field curvature varies across the image.')

    draw = ''.join(card(24 + i * 232, 100, 216, title, lines, color, 194) for i, (title, lines, color) in enumerate([
        ('Fast', ['Optical footprints', 'for interaction.', 'Refines after a drag.'], CYAN),
        ('Final', ['Progressive transport', 'for image inspection.', 'Check convergence.'], GREEN),
        ('Flare', ['Complete reflection paths', 'and physical outlines.', 'Set order and budget.'], GOLD)]))
    result['preview-modes'] = diagram('Image quality and flare', 'Sampling changes responsiveness and precision; enabled models remain active.', draw, 'Fast and Final are in each Image area header; Chart, Depth or Lights leaves Flare.')

    draw = rect(24, 99, 672, 210)
    for x in [272, 380, 477]:
        draw += path(f'M{x},128 Q{x - 30},203 {x},277', CYAN, 3)
    draw += path('M617,119 V286', GREEN, 5)
    draw += arrow(71, 156, 604, 190)
    draw += path('M73,250 L477,214 L272,198 L617,227', GOLD, 3)
    draw += circle(477, 214, 6, GOLD, GOLD) + circle(272, 198, 6, GOLD, GOLD)
    draw += text(46, 131, 'source', 18) + text(453, 144, 'direct path', 18, CYAN)
    draw += text(319, 268, 'two reflections → order 2 path', 18, GOLD)
    result['flare-paths'] = diagram('Flare reflection paths', 'Angle X and Angle Y set the incoming light direction.', draw, 'Path geometry is illustrative.   Higher even orders add paths; all enabled paths are traced.')

    draw = ''
    steps = [('1  Goals', 'What should improve?'), ('2  Allowed changes', 'Which inputs may move?'), ('3  Conditions', 'Where must it work?'),
             ('4  Constraints', 'What must stay feasible?'), ('5  Run', 'Measure within the budget.'), ('6  Verify / Apply', 'Fresh CPU checks first.')]
    for i, (title, line) in enumerate(steps):
        x = 24 + (i % 3) * 232
        y = 98 + (i // 3) * 107
        draw += card(x, y, 216, title, [line], GREEN if i == 5 else CYAN, 92)
    result['jitter-workflow'] = diagram('Jitter workflow', 'Search can use predictions. Apply requires physical measurements.', draw, 'Apply creates one Undo step.   Cancel keeps the document and saves a compatible checkpoint.')

    draw = text(269, 116, 'Zoom 0', 20, CYAN) + text(497, 116, 'Zoom 1', 20, CYAN)
    for i, label in enumerate(['Near distance', 'Far distance']):
        y = 137 + i * 82
        draw += text(37, y + 43, label, 18)
        for j in range(2):
            x = 226 + j * 233
            draw += rect(x, y, 215, 67) + text(x + 16, y + 28, 'Fields × wavelengths', 17, GREEN) + text(x + 16, y + 51, 'measure every selection', 16)
    result['jitter-conditions'] = diagram('Jitter conditions', 'Example: two distances × two zooms create four operating combinations.', draw, 'Conditions include selected controls and source slopes.   Degrees, mm and µm are different units.')

    draw = card(24, 103, 207, 'Search candidate', ['Sampled merit', 'Feasibility checks', 'Budget accounted'], CYAN, 187)
    draw += card(259, 103, 207, 'Independent CPU', ['Fresh transport', 'Two pupil densities', 'Selected conditions'], GOLD, 187)
    draw += card(494, 103, 202, 'Verified candidate', ['Converged metrics', 'Feasible constraints', 'One Undo step'], GREEN, 187)
    draw += arrow(235, 193, 254, 193) + arrow(470, 193, 489, 193)
    result['jitter-validation'] = diagram('Jitter verification', 'Stale, incomplete or unconverged results cannot replace the design.', draw, 'No ML families are admitted.   Conventional and local search remain available.')

    draw = card(24, 101, 210, 'Raw sensor values', ['Linear RGB', 'Original coordinates', 'Original exposure data'], CYAN, 194)
    draw += card(260, 101, 202, 'Display inspection', ['Exposure / desqueeze', 'Optional cleanup', 'Raw data stays intact'], GOLD, 194)
    draw += card(488, 101, 208, 'Image exports', ['EXR: linear values', 'PNG: display image', 'Desqueeze is opt-in'], GREEN, 194)
    draw += arrow(237, 198, 253, 198) + arrow(465, 198, 481, 198)
    result['linear-exports'] = diagram('Display controls and exported pixels', 'Display controls adjust the image view while retaining raw sensor data.', draw, 'Default exports use sensor coordinates.   Cleanup can remove real unresolved highlights.')

    draw = card(24, 103, 208, 'Analysis conditions', ['Design snapshot', 'Fields / wavelengths', 'Distance / zoom'], CYAN, 190)
    draw += card(258, 103, 208, 'Report contents', ['Units and sampling', 'Backend / warnings', 'Convergence evidence'], GREEN, 190)
    draw += card(492, 103, 204, 'After an optical edit', ['Ray analysis updates', 'Wave optics repeats', 'Export current data'], GOLD, 190)
    result['analysis-results'] = diagram('Analysis results', 'Sampling convergence requires additional checks.', draw, 'F5 recalculates immediately.   The report retains qualification alongside its numerical values.')

    draw = card(24, 105, 307, 'Connected Blender: Rendered', ['Automatic local preview pauses.', 'Last image stays visible.', 'Lens editing remains available.'], GOLD, 188)
    draw += card(365, 105, 331, 'Local previews', ['Solid / Material Preview or disconnect.', 'Expired status also releases the pause.', 'Explicit analyses remain available.'], GREEN, 188)
    draw += arrow(336, 203, 358, 203)
    result['blender-pause'] = diagram('Blender preview pause', 'The authenticated receiving camera reports its viewport state.', draw, 'Editing remains available with the last image visible.   Return to Solid to refresh the local preview.')

    draw = card(24, 101, 207, 'Launch probes', ['Graphics and compute', 'Isolated helpers', 'Bounded timeouts'], CYAN, 194)
    draw += card(259, 101, 207, 'If a launch fails', ['One CPU recovery', 'Keep the startup logs', 'Check installation'], GOLD, 194)
    draw += card(494, 101, 202, 'Retry GPU', ['Use the Help command.', 'Probes rerun on the', 'next application launch.'], GREEN, 194)
    draw += arrow(235, 198, 253, 198) + arrow(470, 198, 488, 198)
    result['startup-recovery'] = diagram('Startup recovery', 'Retry GPU takes effect at the next launch.', draw, 'When reporting a failure, retain the executable and its matching startup directory.')

    draw = card(24, 101, 210, 'Pupil', ['Amplitude + optical path', 'Aperture and wavelength'], CYAN, 190)
    for i in range(6):
        draw += path(f'M{58 + i * 25},228 Q{70 + i * 25},204 {82 + i * 25},228', CYAN, 2)
    draw += card(260, 101, 202, 'PSF', ['Point-source intensity', 'Resolve pupil / window'], GOLD, 190)
    for radius in [7, 16, 27]:
        draw += circle(361, 239, radius, GOLD)
    draw += card(488, 101, 208, 'MTF', ['Contrast vs frequency', 'Units: cycles / mm'], GREEN, 190)
    draw += path('M521,272 V216 M521,272 H662', MUTED, 2)
    draw += path('M522,217 Q573,220 603,247 T660,272', GREEN, 3)
    draw += arrow(238, 201, 253, 201) + arrow(466, 201, 481, 201)
    result['wave-optics'] = diagram('Wave optics', 'Pupil phase and amplitude determine PSF and MTF.', draw, 'The symbols are illustrative.   Increase pupil and image sampling to check convergence.')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'studio/assets/help')
    parser.add_argument('--guide-output', type=Path, default=ROOT / 'docs/images/help')
    args = parser.parse_args()
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    args.output.mkdir(parents=True, exist_ok=True)
    args.guide_output.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, svg in drawings().items():
        source = args.output / (name + '.svg')
        source.write_text(svg, encoding='utf8')
        renderer = QSvgRenderer(str(source))
        assert renderer.isValid(), name
        image = QImage(1440, 720, QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
        painter.end()
        output = args.output / (name + '.png')
        assert image.save(str(output)), output
        shutil.copy2(output, args.guide_output / output.name)
        files[name] = {ext: hashlib.sha256((args.output / f'{name}.{ext}').read_bytes()).hexdigest() for ext in ('svg', 'png')}
    (args.output / 'manifest.json').write_text(json.dumps({'kind': 'explanatory diagrams; not simulated measurements', 'generator_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'files': files}, indent=2), encoding='utf8')
    print('Generated', len(files), 'offline Help diagrams (editable SVG + PNG).')
    app.processEvents()


if __name__ == '__main__':
    main()

"""Build/check the offline message reference from shipped first-party source.

Run from any directory: python scripts/update_help_messages.py [--check]. No native
engine or Qt imports are needed. Third-party/OS/driver exception prose is not finite
and is intentionally handled by Help's unknown-message guidance.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'studio' / 'assets' / 'help' / 'messages.json'
EXCLUDED = {'help_messages.py', 'help_topics.py', 'help.py', 'help_content.py', 'validation_help15.py'}
PLACEHOLDER = '{value}'
_HUMAN = re.compile(r'[A-Za-z]{2,}')
_STATUS_RECEIVER = re.compile(r'status|message|note|warning|error|hint|reason|summary|result|progress|feedback|explain|state|notice', re.I)
_COLLECTION = re.compile(r'errors?|warnings?|issues?|problems?|failures?|reasons?', re.I)
_SEMANTIC = re.compile(r'\b(?:failed|unavailable|unsupported|invalid|cancelled|canceled|missing|mismatch|out of|exceeds|requires?|must|cannot|could not|not supported|not found|not available|not converged|no valid|not finite|nonfinite|non-finite|budget|fallback|stale|design changed|document changed|reopen|recalculate)\b', re.I)


def _product(parts):
    return [''.join(values) for values in itertools.islice(itertools.product(*parts), 32)]


def templates(node, bindings=None, seen=frozenset()):
    """Keep literal prose and condition alternatives, replacing runtime values.

    Message matching does not evaluate Python, execute source, or import modules.
    """
    bindings = bindings or {}
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else [PLACEHOLDER]
    if isinstance(node, ast.JoinedStr):
        return _product([templates(part, bindings, seen) if isinstance(part, ast.Constant)
                         else [PLACEHOLDER] for part in node.values])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _product([templates(node.left, bindings, seen), templates(node.right, bindings, seen)])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return [re.sub(r'%(?:\([^)]*\))?[-+#0 \d.*]*[a-zA-Z]', PLACEHOLDER, text)
                for text in templates(node.left, bindings, seen)]
    if isinstance(node, ast.IfExp):
        return templates(node.body, bindings, seen) + templates(node.orelse, bindings, seen)
    if isinstance(node, ast.BoolOp):
        return list(dict.fromkeys(text for value in node.values for text in templates(value, bindings, seen)))[:32]
    if isinstance(node, ast.Name) and node.id in bindings and node.id not in seen:
        return list(dict.fromkeys(text for value in bindings[node.id]
                                  for text in templates(value, bindings, seen | {node.id})))[:32]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == 'get' and isinstance(node.func.value, ast.Dict):
            values = [text for value in node.func.value.values for text in templates(value, bindings, seen)]
            if len(node.args) >= 2:
                values.extend(templates(node.args[1], bindings, seen))
            return list(dict.fromkeys(values))[:32]
        if node.func.attr == 'format':
            return [re.sub(r'\{[^{}]*\}', PLACEHOLDER, text)
                    for text in templates(node.func.value, bindings, seen)]
        if node.func.attr in ('strip', 'lstrip', 'rstrip', 'capitalize', 'title', 'lower', 'upper'):
            return templates(node.func.value, bindings, seen)
    return [PLACEHOLDER]


def _clean(text):
    text = re.sub(r'(?:\{value\}){2,}', PLACEHOLDER, text)
    return re.sub(r'\s+', ' ', text).strip()


def _useful(text):
    literal = text.replace(PLACEHOLDER, '').strip(' :.,;·-_/()[]')
    return bool(_HUMAN.search(literal)) and len(literal) >= 3


class Collector(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.records = []
        self.bindings = {}
        self.function = ''

    def emit(self, node, kind, expression=None):
        expression = node if expression is None else expression
        for text in templates(expression, self.bindings):
            text = _clean(text)
            if _useful(text):
                self.records.append((text, kind, f'{self.path}:{node.lineno}'))

    def visit_FunctionDef(self, node):
        previous, previous_function = self.bindings, self.function
        self.bindings = {name: list(values) for name, values in previous.items()}
        self.function = node.name
        for item in ast.walk(node):
            if isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None:
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        self.bindings.setdefault(target.id, []).append(item.value)
        self.generic_visit(node)
        self.bindings, self.function = previous, previous_function

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Raise(self, node):
        if isinstance(node.exc, ast.Call):
            args = node.exc.args
            name = ast.unparse(node.exc.func)
            if name.endswith(('ValidationError', 'IncompatibleRecord')) and len(args) >= 2:
                # The first value is a document field path, the second the useful reason.
                for left in templates(args[0], self.bindings):
                    for right in templates(args[1], self.bindings):
                        text = _clean(left + ': ' + right)
                        if _useful(text):
                            self.records.append((text, 'Error', f'{self.path}:{node.lineno}'))
            elif args:
                self.emit(node, 'Status' if 'InterruptedError' in name else 'Error', args[0])
        self.generic_visit(node)

    def visit_Return(self, node):
        value = node.value
        if value is not None and self.path.endswith(('studio/errors.py', 'studio/ui/messages.py')):
            self.emit(node, 'Status' if self.function == 'describe_result' else 'Error', value)
        elif isinstance(value, ast.Tuple) and len(value.elts) >= 2:
            if isinstance(value.elts[0], ast.Constant) and value.elts[0].value is False:
                kind = 'Warning' if self.path.endswith(('jitter_model.py', 'jitter_guidance2.py')) else 'Error'
                self.emit(node, kind, value.elts[1])
            elif isinstance(value.elts[0], ast.Constant) and isinstance(value.elts[0].value, str):
                state = value.elts[0].value
                if state.lower() in ('stale', 'failed', 'updating', 'current', 'ready'):
                    if state[0].isupper():
                        self.emit(node, 'Error' if state == 'Failed' else 'Status', value.elts[0])
                    elif isinstance(value.elts[1], (ast.Constant, ast.JoinedStr, ast.BinOp)):
                        self.emit(node, 'Warning' if state == 'stale' else 'Status', value.elts[1])
        elif value is not None and re.search(r'error|warning|reason|reject|failure|validate', self.function, re.I):
            if isinstance(value, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.IfExp)):
                for text in templates(value, self.bindings):
                    if _SEMANTIC.search(text):
                        self.emit(node, 'Error', value)
        self.generic_visit(node)

    def visit_Assign(self, node):
        if isinstance(node.value, ast.Call) and node.value.args:
            name = ast.unparse(node.value.func)
            target = ' '.join(ast.unparse(value) for value in node.targets)
            if name.endswith('QLabel') and _STATUS_RECEIVER.search(target):
                self.emit(node, 'Status', node.value.args[0])
        target = ' '.join(ast.unparse(value) for value in node.targets)
        if _STATUS_RECEIVER.search(target) or self.path.endswith('studio/doctor.py'):
            for text in templates(node.value, self.bindings):
                if _SEMANTIC.search(text) and len(text.replace(PLACEHOLDER, '')) >= 12:
                    self.emit(node, 'Warning', node.value)
                    break
        self.generic_visit(node)

    def visit_Call(self, node):
        name = ast.unparse(node.func)
        tail = name.rsplit('.', 1)[-1]
        receiver = name.rsplit('.', 1)[0] if '.' in name else ''
        args = node.args
        if tail.endswith(('Error', 'Exception')) and tail not in ('ValidationError', 'IncompatibleRecord') and args:
            self.emit(node, 'Status' if tail == 'InterruptedError' else 'Error', args[0])
        elif tail == 'report_error' and args:
            for expression in args[:2]:
                self.emit(node, 'Error', expression)
        elif tail == 'QMessageBox' and len(args) >= 3:
            self.emit(node, 'Warning', args[1])
            self.emit(node, 'Warning', args[2])
        elif tail in ('critical', 'warning', 'information') and 'QMessageBox' in name and len(args) >= 3:
            self.emit(node, {'critical': 'Error', 'warning': 'Warning', 'information': 'Status'}[tail], args[2])
        elif tail == 'set_run_state' and len(args) >= 4:
            for expression in args[1:4]:
                self.emit(node, 'Status', expression)
        elif tail == 'set_state' and len(args) >= 3 and not re.search(r'badge', receiver):
            self.emit(node, 'Status', args[2])
        elif tail in ('showMessage', 'show_message', 'set_error', 'set_state', 'set_progress', 'set_preview_status', 'set_status', 'message', 'log') and args:
            if tail not in ('log', 'message') or re.search(r'activity|status|self', receiver):
                kind = 'Error' if tail == 'set_error' else 'Status'
                if any(key.arg == 'level' and isinstance(key.value, ast.Constant) and key.value.value == 'error' for key in node.keywords):
                    kind = 'Error'
                self.emit(node, kind, args[0])
        elif tail in ('setText', 'setPlainText', 'setMarkdown', 'setHtml') and args and _STATUS_RECEIVER.search(receiver):
            self.emit(node, 'Status', args[0])
        elif tail in ('QLabel', 'setText', 'setPlainText') and args:
            # Error labels need not be named status/error (e.g. focal.setText).
            for text in templates(args[0], self.bindings):
                if _SEMANTIC.search(text):
                    self.emit(node, 'Status', args[0])
                    break
        elif tail == 'setToolTip' and args:
            for text in templates(args[0], self.bindings):
                if _SEMANTIC.search(text):
                    self.emit(node, 'Warning', args[0])
                    break
        elif tail == 'rejected' and args:
            self.emit(node, 'Error', args[-1])
        elif tail in ('append', 'extend', 'add') and args and _COLLECTION.search(receiver):
            kind = 'Warning' if re.search(r'warning', receiver, re.I) else 'Error'
            value = args[0]
            for part in (value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]):
                self.emit(node, kind, part)
        elif tail in ('notify_finished', 'notify') and len(args) >= 2:
            self.emit(node, 'Status', args[1])
        elif tail in ('progress', 'report', 'report_progress', 'callback') and args:
            for expression in args:
                if isinstance(expression, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.IfExp)):
                    self.emit(node, 'Status', expression)
        elif tail == 'emit' and re.search(r'progress|message|warning|error|status', receiver, re.I):
            for expression in args:
                if isinstance(expression, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.IfExp)):
                    self.emit(node, 'Status', expression)
        elif tail in ('require', 'need', 'check', 'ensure', 'reject') and len(args) >= 2:
            self.emit(node, 'Error', args[1])
        for keyword in node.keywords:
            if keyword.arg in ('reason', 'error', 'warning', 'message', 'note'):
                self.emit(node, 'Warning' if keyword.arg in ('warning', 'note') else 'Error', keyword.value)
        # Diagnostic names/reasons in first-party result dictionaries reach reports and Jobs.
        self.generic_visit(node)

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and key.value in ('reason', 'error', 'warning', 'message', 'note'):
                self.emit(node, 'Warning' if key.value in ('warning', 'note') else 'Error', value)
        self.generic_visit(node)


def collect_python(source, path='<source>'):
    collector = Collector(path)
    collector.visit(ast.parse(source, filename=path))
    return collector.records


def collect_native(source, path='<native>'):
    # Native exported checks throw C++/pybind exceptions. Scan balanced statements
    # rather than all string literals, so shader names and binding labels stay out.
    records = []
    pattern = re.compile(r'\bthrow\s+(?:[\w:]+)\s*\(([^;]*?)\)\s*;', re.S)
    strings = re.compile(r'"(?:\\.|[^"\\])*"')
    for match in pattern.finditer(source):
        expression = match.group(1)
        values = list(strings.finditer(expression))
        if not values:
            continue
        pieces = []
        end = 0
        for item in values:
            between = expression[end:item.start()].strip(' +\n\r\t(')
            if between:
                pieces.append(PLACEHOLDER)
            try:
                pieces.append(ast.literal_eval(item.group()))
            except (ValueError, SyntaxError):
                pieces.append(item.group()[1:-1])
            end = item.end()
        if expression[end:].strip(' +\n\r\t)'):
            pieces.append(PLACEHOLDER)
        text = _clean(''.join(pieces))
        if _useful(text):
            line = source.count('\n', 0, match.start()) + 1
            records.append((text, 'Error', f'{path}:{line}'))
    # The C interface also returns diagnostics via scene_error(), without throwing.
    for match in re.finditer(r'\b(?:error|last_error|error_message)\s*=\s*("(?:\\.|[^"\\])*")', source):
        text = _clean(ast.literal_eval(match.group(1)))
        if _useful(text):
            line = source.count('\n', 0, match.start()) + 1
            records.append((text, 'Error', f'{path}:{line}'))
    return records


def source_records(root=ROOT):
    records = []
    paths = []
    for path in sorted((root / 'studio').rglob('*.py')):
        if (path.name in EXCLUDED or path.name.startswith('validation_') or '__pycache__' in path.parts
                or path.relative_to(root).as_posix() == 'studio/ui/kit/gallery.py'):
            continue
        relative = path.relative_to(root).as_posix()
        records.extend(collect_python(path.read_text(encoding='utf-8-sig'), relative))
        paths.append(relative)
    for path in sorted((root / 'native').rglob('*')):
        if path.suffix.lower() not in ('.cpp', '.cu', '.h', '.hpp', '.cuh'):
            continue
        relative = path.relative_to(root).as_posix()
        records.extend(collect_native(path.read_text(encoding='utf-8-sig'), relative))
        paths.append(relative)
    return records, paths


def category_for(text, sources):
    source = ' '.join(sources).lower()
    lower = text.lower()
    if lower.startswith(('place the sensor behind', 'update the cuda renderer')):
        return 'Images and calculation device', 'render_settings'
    if lower.startswith(('cpu backend:', 'gpu unavailable', 'gpu rendering is disabled', 'rendering requires an nvidia gpu')):
        return 'Images and calculation device', 'render_settings'
    if 'jitter' in source:
        return 'Jitter optimizer', 'jitter'
    if 'reference_library' in source or 'dashboard' in source:
        return 'Analysis and results', 'analysis'
    if any(word in source for word in ('exchange', 'window_files', 'persistence', 'storage', 'runtime', 'startup', 'library', 'documents', 'presets', 'importing', 'project_bundle', 'project_index')):
        return 'Files and installation', 'startup'
    if any(word in source for word in ('coating', 'physical', 'engineering', 'radiometry', 'polarization', 'spectrum', 'spectral_data')):
        return 'Physical models', 'coating'
    if any(word in source for word in ('scene', 'bridge', 'blender', 'subject')):
        return 'Scenes and Blender', 'bokeh_scene' if 'blender' not in lower else 'blender'
    if any(word in source for word in ('optimize', 'merit', 'parameter', 'constraint', 'tolerance')):
        return 'Optimization and tolerances', 'jitter_variables'
    if any(word in source for word in ('native/', 'gpu', 'render', 'preview', 'imaging', 'flare', 'pupil', 'optics', 'path_solver', 'bokeh', 'trace_cache', 'fast_', 'ui/graphics')):
        return 'Images and calculation device', 'render_settings'
    if any(word in source for word in ('analysis', 'wave', 'reference', 'scientific', 'evaluation', 'sampling')):
        return 'Analysis and results', 'analysis'
    if any(word in source for word in ('model.py', 'design', 'mechanism', 'focus', 'surface', 'lens', 'geometry', 'element', 'motion', 'construction', 'editor_interaction', 'schematic')):
        return 'Lens design', 'radius'
    if 'validation' in source:
        return 'Input and document validation', 'precision'
    return 'Workspace and controls', 'welcome'


def explanation(text, kind, category, sources):
    """Editorial rules: source context selects the task; prose selects recovery.

    Specific cases are intentionally above broad families. Catalog prose always
    describes what is known from the message, not an invented diagnosis.
    """
    lower = text.lower()
    source = ' '.join(sources).lower()
    if lower.startswith('place the sensor behind'):
        return ('The renderer needs clearance between the last lens surface and the sensor.',
                ('Check the sensor position in Layout and increase Sensor gap until the sensor clears the rear surface.',
                 'Check focus again after changing the spacing.'),
                'sensor gap clearance rear surface vertex focus')
    if lower.startswith('update the cuda renderer'):
        return ('The installed renderer cannot preview a lens whose rear surface has no specified diameter.',
                ('Extract the complete updated tester ZIP into a new folder and launch LensStudio.exe there.',
                 'If you run from source, rebuild the CUDA libraries with build-gpu.ps1 and restart the editor.'),
                'cuda renderer update rear diameter aperture unbounded')
    if text == 'The referenced surface was removed.':
        return ('An allowed optimization input still points to a lens surface that is absent from the current design. A saved preset or an earlier edit can leave this reference behind.',
                ('Open Jitter > Allowed changes and choose Refresh list to show the current lens inputs.',
                 'Remove the outdated input rows, then add the intended current lens surfaces again.',
                 'Check the bounds and run again. If you did not remove or replace a surface, include this message and the design in a bug report.'),
                'missing surface deleted removed stale reference id allowed changes preset lens')
    if lower == 'stale' or 'design changed after this result' in lower or 'design changed since this result' in lower:
        return ('This analysis was calculated for an earlier lens design. Its displayed values may no longer describe the current lens.',
                ('Choose Update in the Analysis editor to calculate the current design.',
                 'Wait for the calculation to finish before comparing or exporting current results.'),
                'stale outdated analysis result dimmed update recalculate')
    if lower == 'updating':
        return ('The analysis is being recalculated for the current design. The displayed result may still be the previous calculation.',
                ('Wait for the update to finish before reading the new result.',
                 'Use Cancel calculations if you need to stop it.'),
                'updating analysis working calculating previous result')
    if lower == 'failed':
        return ('The analysis did not finish successfully. This badge marks the state; the accompanying message gives the reason.',
                ('Read the error beside the analysis or in Activity, then use Explain message for its recovery steps.',
                 'Correct the named condition and choose Update to try again.'),
                'failed analysis error badge activity update retry')
    if 'design changed' in lower and 'editor opened' in lower:
        return ('The editor was opened for an earlier design. Applying its old values could overwrite your more recent edits, so nothing was applied.',
                ('Choose Reopen in the editor to load the current design.',
                 'Make the intended changes again, then choose Apply.'),
                'editor stale apply disabled reopen latest design changes')
    if kind == 'Warning' and category == 'Jitter optimizer' and any(word in source for word in ('jitter_model.py', 'jitter_guidance2.py')):
        return ('The optional pretrained guidance model cannot make a qualified prediction for this lens, goal, or condition. This is a guidance limitation; measured search can still continue.',
                ('Keep the lens settings you need and continue with measured local search and conventional exploration.',
                 'Review guidance details if you expected a model to apply. Do not remove needed physical features or relax validation just to enable guidance.'),
                'guidance abstained pretrained head coverage model measured local search continue')
    if lower in ('save failed', 'export failed', 'startup file could not be saved') or 'destination is busy' in lower or 'read-only' in lower or 'permission' in lower:
        return ('The output could not be written. The design can still be edited; the accompanying detail may identify a locked file, a read-only folder, or an unavailable destination.',
                ('Keep the document open and use Save as or choose a different writable output folder.',
                 'Close any program using the destination file and check available disk space before retrying. Confirm the saved file exists before closing the document.'),
                'save export failed writable read only locked permission file disk destination')
    if lower in ('open failed', 'file operation failed') or 'file is empty' in lower or 'file is not a lens studio project' in lower or 'file or folder no longer exists' in lower:
        return ('The selected file could not be read as the requested input. The detailed message may identify a moved file, an empty or damaged file, or the wrong format.',
                ('Check that the file still exists and select the intended project or supported import format.',
                 'Try the original file or a known good saved copy. Keep your current unsaved document open while checking it.'),
                'open load failed damaged empty project wrong format missing file')
    if 'startup' in lower and any(word in lower for word in ('could not', 'missing', 'changed', 'invalid')):
        return ('The saved startup design or its supporting files could not be used. This affects the defaults loaded at launch or for a new design.',
                ('Open a known good native project and check its referenced assets.',
                 'Use File > Defaults to review or replace the startup file only after the intended design and workspace are ready.'),
                'startup defaults launch template missing assets')
    if 'focal length unavailable' in lower or 'best focus unavailable' in lower:
        return ('Lens Studio could not calculate this focus or focal-length value for the current lens and analysis conditions. An unavailable value is not a measured zero.',
                ('Check the selected field, wavelength, subject distance, and the lens stop.',
                 'Update the analysis and inspect diagnostics for blocked rays, failed aiming, or invalid geometry before using the result.'),
                'focus focal length unavailable efl best focus analysis diagnostics')
    if 'json' in lower and any(word in lower for word in ('valid', 'line', 'column', 'parse', 'decode')):
        return ('The text could not be read as JSON. The line and column, when shown, identify where parsing stopped.',
                ('Check the named line for a missing comma, bracket, or quoted value if you are editing a JSON settings field.',
                 'For a project or imported file, use a known good original or export it again with the matching tool. Keep the original file before attempting a repair.'),
                'json parse syntax line column damaged settings text')
    if 'fill in every' in lower or 'every cell' in lower or 'required value is missing' in lower:
        return ('A required table cell or named value is empty. The tool needs a complete row before it can apply these settings.',
                ('Fill in the named value and the remaining required cells in that row.',
                 'If you do not need the row, remove it. Then choose Apply again.'),
                'table row empty missing required value cells apply')
    if lower == 'no history available' or 'no layout change to undo' in lower or 'no layout change to redo' in lower:
        return ('There is no earlier or later change available in this history. Opening a document or making a new change can start or replace part of the history.',
                ('Continue editing; Undo becomes available after a reversible change.',
                 'To return to an earlier saved state, choose Restore snapshot… in the Edit menu.'),
                'undo redo unavailable disabled empty history')
    if any(word in lower for word in ('aiming failed', 'chief aiming', 'chief ray aiming', 'no transmitted', 'no valid rays', 'blocked', 'unresolved intersection', 'independent root', 'independent tangent', 'independent tir')):
        return ('The calculation did not obtain the valid optical path or ray set required for this condition. A failed aiming solve is separate from confirmed physical clipping; inspect the recorded reason before interpreting the result.',
                ('Check the analysis field, subject distance, wavelength, aperture stop, and current lens geometry.',
                 'Update the analysis and inspect its ray or pupil diagnostics. If a valid condition still fails, keep the design and full diagnostics when reporting it.'),
                'blocked rays aiming unresolved solver intersection tir clipping pupil stop convergence')
    if 'stop' in lower and any(word in lower for word in ('missing', 'valid stop', 'stop uid', 'stop index', 'designated', 'unknown')):
        return ('The calculation needs an aperture stop that refers to a surface still present in this lens.',
                ('Select the intended stop surface in Layout, right-click the canvas and choose Set aperture stop. Check its clear aperture in Properties > Surface.',
                 'After deleting or replacing surfaces, reselect dependent inputs and update the analysis.'),
                'missing stop aperture surface reference deleted invalid')
    if any(word in lower for word in ('already exists', 'duplicate', 'needs a name', 'nonempty name', 'empty name', 'name is empty')):
        return ('This item needs a nonempty name or identifier that is unique in its list. Reusing one would make references ambiguous.',
                ('Choose a short name that is not already used in the same list.',
                 'If a duplicate input or linked target was added, remove the duplicate row and keep the intended entry.'),
                'duplicate name unique empty identifier linked target')
    if 'workspace' in lower or 'area' in lower and any(word in source for word in ('areas/', 'ui/shell')):
        return ('The requested workspace layout operation cannot be represented with the current areas or saved layout. The message identifies the violated layout rule.',
                ('For Join, choose an adjacent area sharing a full edge; keep at least one area in the main window.',
                 'For damaged saved layouts, save the lens first. Right-click a default workspace tab and choose Reset to default, or create a new workspace.'),
                'workspace area layout split join tree reset default adjacent')
    if 'assembly' in lower or 'focus group' in lower or 'focusing group' in lower or 'focus section' in lower or 'mechanism' in lower or 'motion law' in lower:
        return ('The selected assembly, focus group, or motion rule does not form a valid set of linked lens parts. Group members and anchors must still exist and satisfy the stated travel or ordering rules.',
                ('Review the selected group, its member surfaces, and its motion or focus limits.',
                 'Keep cemented elements together. After structural edits, reselect missing anchors or members and validate motion before applying it.'),
                'assembly group focusing mechanism motion travel anchor members dependency')
    if 'native/' in source and any(word in lower for word in ('array', 'index', 'data', 'handle', 'ray', 'input', 'target', 'source', 'direction')):
        return ('The calculation engine received an unsupported data layout, invalid value, or expired calculation reference. This diagnostic does not identify a user-editable array.',
                ('Save the lens and run the calculation again from the current document.',
                 'If it repeats, run the installation check. Include the message, the operation, and a saved example design in a bug report.'),
                'engine array index handle internal data cpu retry installation')
    if any(word in lower for word in ('checkpoint', 'immutable request')) and any(word in lower for word in ('different', 'changed', 'incompatible', 'mismatch', 'belongs')):
        return ('This saved run belongs to a different design, set of settings, asset, or calculation engine. Resuming it would mix results from different inputs.',
                ('Open the original design and use its matching checkpoint and input files to resume.',
                 'To use the current design or changed files, choose Start new run.'),
                'resume checkpoint mismatch old stale saved run')
    if 'changed after this run' in lower or 'changed after the run' in lower or 'rerun before comparing' in lower or 'recalculate the current document' in lower:
        return ('The candidate was measured for an earlier design or earlier optimizer settings. It needs a fresh run before it can be applied or compared.',
                ('Keep the design, goals, inputs, and bounds you want to use.',
                 'Choose Start new run, then select the verified candidate before applying it.'),
                'apply disabled stale candidate changed goals bounds rerun compare')
    if 'workbench' in lower and 'document' in lower and 'activate' in lower:
        return ('This optimizer window belongs to another open document.',
                ('Use the document switcher to activate the document that opened this workbench.',
                 'To optimize a different document, open Jitter from that document and choose its inputs.'),
                'wrong document tab inactive optimizer workbench')
    if 'starting design does not meet' in lower:
        return ('The current lens already violates a search constraint, so Jitter cannot establish a valid starting point. The rest of the message names the failed check.',
                ('Read the reason following this message.',
                 'Open Jitter > Constraints and set a suitable limit, or edit the lens so it meets the existing limit.',
                 'Run again after the starting lens satisfies the checks.'),
                'starting design rejected constraints slope limit infeasible geometry')
    if 'select independent variables' in lower:
        return ('Jitter has no lens inputs it is allowed to change.',
                ('Open Allowed changes and use Add input or Add selected surfaces.',
                 'Give each input a useful lower and upper bound. Enable structural operations only if you intend to change the lens structure.'),
                'no movement empty inputs allowed changes')
    if 'select at least one measured goal' in lower or 'at least one goal must have positive' in lower:
        return ('Jitter needs a measured goal with a positive weight before it can score proposed changes.',
                ('Open Goals, choose what you want to improve, and click Add goal.',
                 'Set its target, tolerance, and a weight greater than zero, then run again.'),
                'empty goals weights nothing to optimize')
    if ('bounds must be finite and ordered' in lower or 'finite ordered bounds' in lower) and category == 'Jitter optimizer':
        return ('An allowed input has invalid search limits. Both limits must be real numbers and the lower limit must be smaller than the upper limit.',
                ('Open Allowed changes and check both bounds for every numeric input.',
                 'Enter the lower value first and a larger upper value in the displayed units. Reapply Search range if you want bounds around the current lens.'),
                'bounds limits lower upper invalid range nan infinity')
    if 'radius alias' in lower or 'curvature/radius' in lower:
        return ('Radius and curvature describe the same surface shape, so they cannot be varied independently in one run.',
                ('Open Allowed changes and keep either radius or curvature for each surface.',
                 'Remove the duplicate input, check the remaining bounds, and run again.'),
                'duplicate inputs radius curvature aliases')
    if 'derived by a parameter relationship' in lower or 'locked by a fixed parameter rule' in lower:
        return ('This value is controlled by a relationship or a fixed rule and cannot be changed independently.',
                ('Choose the independent input that drives this value.',
                 'Review parameter relationships and fixed rules before changing them; remove a lock only if the design should allow that input to vary.'),
                'locked input derived fixed independent relationship disabled')
    if 'sensor' in lower and ('locked' in lower or 'permit sensor compensation' in lower):
        return ('The selected focus policy keeps the sensor fixed, but a chosen input would move it.',
                ('Open Allowed changes and remove the sensor input if the sensor should stay fixed.',
                 'If sensor movement is intended, choose Permit sensor compensation before adding that input.'),
                'focus policy fixed sensor compensation locked')
    if any(word in lower for word in ('requires an asphere', 'only to cylindrical', 'plane or stop has no')):
        return ('This input does not apply to the current type of optical surface.',
                ('Check the selected surface type and choose an input it supports.',
                 'For structural search, permit the intended surface-type change before varying its shape inputs.'),
                'asphere cylinder plane stop wrong type input')
    if 'no feasible changed proposal' in lower or 'selected inputs did not change' in lower:
        return ('The chosen inputs and limits did not produce a valid lens change in this attempt.',
                ('Check that Allowed changes contains independent inputs with useful search ranges.',
                 'Review Constraints for rejected geometry. Change one limit or widen one appropriate bound, then try again.'),
                'no movement unchanged stuck no improvement rejected bounds constraints')
    if 'verification did not converge' in lower or 'unverified' in lower or 'comparison only' in lower:
        return ('This result has not passed the independent checks required for applying a candidate. It can be inspected, but it should not be treated as a verified improvement.',
                ('Read Run results for the failed check and compare the result with the starting lens.',
                 'Use sufficient validation sampling and run again with a suitable budget. Apply only the verified candidate.'),
                'apply disabled verification convergence comparison only unverified')
    if 'validation sampling must be at least' in lower or 'requires a pupil grid of at least' in lower:
        return ('The selected metric or verification step needs a denser pupil sample grid than the current settings provide.',
                ('Increase the relevant search or validation grid to at least the minimum named in the message.',
                 'Keep the validation grid at least as large as the search grid and run again.'),
                'grid samples sampling validation minimum')
    if 'condition product exceeds' in lower or 'selector matches no requested condition' in lower:
        return ('The selected fields, wavelengths, distances, zoom positions, or goal filters do not form a supported set of test conditions.',
                ('Open Conditions and reduce the number of combinations, or include the condition required by the goal.',
                 'Open the goal’s Conditions dialog and check that its filter matches at least one run condition.'),
                'conditions selector filters 8192 combinations empty')
    if re.search(r'\bcancelled\b|\bcanceled\b|^stopped\b|\binterrupted\b', lower):
        return ('The operation was stopped before it finished. A cancellation message is expected after using Cancel or Stop.',
                (('To continue Jitter, use Resume run with the matching design and remaining budget.' if category == 'Jitter optimizer' else 'Start the operation again when you are ready.'),
                 'Check the result or output folder before using an export from an interrupted operation.'),
                'cancelled stopped interrupted resume')
    if lower.startswith(('gpu unavailable', 'gpu rendering is disabled', 'rendering requires an nvidia gpu')):
        return ('Image rendering needs an NVIDIA GPU with a compatible driver. Editing and CPU analysis remain available.',
                ('Run the installation check from Help > Troubleshooting tools > Check installation. If you launched with --cpu, restart without it.',
                 'If startup disabled the GPU, use Preferences > Performance > Retry GPU on next launch and restart.'),
                'cpu cuda optix gpu driver device retry startup installation')
    if lower.startswith('cpu backend:'):
        return ('Lens Studio is calculating on the CPU. The text after the colon gives the reason the GPU path was not selected or could not be used.',
                ('You can keep working with CPU calculation; inspect the stated reason if you expected CUDA.',
                 'Run the installation check (Help > Troubleshooting tools > Check installation) to review GPU availability. After correcting a device or package issue, choose Retry GPU on next launch and restart Lens Studio.'),
                'cpu fallback cuda gpu backend device slower retry probes installation')
    if text == 'Graphics backend failed; CPU presentation remains available':
        return ('The accelerated image-display path failed. Lens Studio can still present the image with its CPU display path; this message does not by itself establish that optical GPU calculation failed.',
                ('Keep working with CPU presentation and inspect the image.',
                 'If the display keeps failing, save the design and run the installation check. Include the graphics-backend details when reporting it.'),
                'graphics display presentation cpu fallback image backend')
    if text == 'GPU information unavailable':
        return ('The installation check could not read the optional GPU hardware summary. A missing summary is separate from the CPU/CUDA capability checks.',
                ('Read the device capability results in the same installation report.',
                 'If CUDA calculation also fails, review the full device error.'),
                'gpu information hardware summary nvidia installation diagnostics')
    if lower == 'ready':
        return ('The current image update has finished and Lens Studio is waiting for your next action. This is a normal status.',
                ('Continue editing, inspect the result, or start another calculation.',),
                'ready done idle finished complete waiting status')
    if any(word in lower for word in ('abi mismatch', 'native engine', 'missing optix shader', 'rebuild native', 'incompatible native', 'shader abi')):
        return ('The calculation components do not match, or a required component is missing. A partial package update can cause this.',
                ('Save the design and run the installation check from Help > Troubleshooting tools > Check installation.',
                 'Use one complete matching Lens Studio package. Restart and retry.'),
                'installation package mismatch abi engine dll ptx shader cpu fallback')
    if any(word in lower for word in ('gpu memory', 'gpu budget', 'out of memory', 'memory budget', 'bounded batch memory')):
        return ('The requested calculation would use more memory than the device or this operation allows.',
                ('Reduce image resolution or simplify the imported scene and retry.',
                 'Close other GPU-heavy applications. Try again.'),
                'memory vram cuda device allocation resolution cpu fallback')
    if 'cuda' in lower or 'optix error' in lower or 'gpu' in lower and 'fail' in lower:
        return ('The GPU calculation or its device context could not complete. The error text may include a driver-supplied detail.',
                ('Save the design, restart Lens Studio and retry the same operation.',
                 'Run the installation check and include the full message if the GPU path keeps failing.'),
                'cuda optix gpu driver device cpu fallback')
    if kind == 'Status' and re.match(r'^(?:final\b|flare reference\b|fast ·|live draft\b|updating image\b|running revision\b|evaluation\b)', lower):
        return ('This is calculation progress. Draft images update while you edit. Final renders the committed design. Ready means the current update is finished.',
                ('Wait for Ready or the job to finish before comparing final image quality.',
                 'Use Stop or Cancel if you need to interrupt the current operation.'),
                'progress status busy waiting rendering ready samples passes draft final')
    if kind == 'Status' and any(word in lower for word in ('applied', 'saved', 'exported', 'imported', 'loaded', 'opened', 'added', 'complete', 'finished', 'copied', 'updated')) and not _SEMANTIC.search(lower):
        return ('The named action completed. The message identifies what changed or where an output was written.',
                ('Check the named result, saved file, or updated inputs.',
                 'If this changed the design and you want to reverse it, use Undo.'),
                'done success completed saved applied exported undo')
    if any(word in lower for word in ('missing', 'not found', 'does not exist', 'is unavailable', 'not available', 'unresolved')) and any(word in lower for word in ('file', 'path', 'reference', 'scene', 'image', 'asset', 'catalog', 'glass', 'material', 'dependency')):
        return ('A file, catalog item, or referenced input needed by this operation cannot be found in the current design or installation.',
                ('Check the input named in the message and choose its current file or catalog entry again.',
                 'If an optimizer preset came from another lens, replace its inputs with entries from this design. Keep related scene files together when moving a project.'),
                'missing file path relink reference glass material catalog dependency')
    if any(word in lower for word in ('surface', 'sag', 'aperture', 'spacing', 'thickness', 'radius', 'intersect', 'geometry')) and _SEMANTIC.search(lower):
        return ('The lens geometry or the selected optical-surface input does not meet the requirement stated in this message.',
                ('Select the named surface in the Layout or Table and check its type, radius, aperture, and following gap.',
                 'Undo the last geometry edit if useful. For Jitter, check Allowed changes and Constraints before rerunning.'),
                'geometry surface lens gap spacing thickness sag aperture radius constraints')
    if any(word in lower for word in ('finite', 'positive', 'negative', 'integer', 'ordered', 'range', 'at least', 'must be', 'expected a number', 'expected an integer', 'enter a number', 'numerical value', 'whole number', 'divide by zero', 'too large to evaluate')):
        return ('A numeric input is outside the supported range or does not have the expected number format. The message names the required range or type.',
                ('Return to the field named in the message and enter a value in its displayed units.',
                 'Use a finite number within the stated limits; use whole numbers for counts. Check lower and upper limits where a range is requested.'),
                'number invalid value units range finite nan infinity minimum maximum')
    if 'native/' in source and ('array' in lower or 'index' in lower or 'data' in lower or 'handle' in lower):
        return ('The calculation engine received data with an unsupported layout or a reference that is no longer valid. The message alone does not identify which user edit caused it.',
                ('Save the design and recalculate from the current document.',
                 'If it repeats, run the installation check and include this message, the operation, and a saved example design in a bug report.'),
                'engine array index handle internal invalid data package')
    if 'unsupported' in lower or 'cannot represent' in lower or 'not retained' in lower or 'not included' in lower or 'not supported' in lower:
        return ('This operation or file format does not support one of the selected features. The message identifies the limitation.',
                ('Keep a native Lens Studio project copy so its full design and settings are preserved.',
                 'Choose a supported feature or output format, or export a simpler static configuration. Review any conversion warnings before using the output.'),
                'unsupported feature format conversion export limitation preserved native')
    if kind == 'Warning':
        return ('The operation has a limitation or a condition that needs review. Read the full text before relying on the affected result.',
                ('Check the named feature or setting and review the related guide below.',
                 'Keep the original design and input files if you need to repeat or compare the operation.'),
                'warning limitation review settings result')
    if kind == 'Status':
        if category == 'Jitter optimizer':
            return ('Jitter is reporting its setup or search state. The message tells you which input it needs or what the last search action changed.',
                    ('Use the named tab in Goals, Allowed changes, Conditions, or Constraints to complete the setup.',
                     'For a finished run, open Run results and check verification before applying a candidate.'),
                    'jitter setup progress run results inputs verification')
        if category == 'Files and installation':
            return ('This message describes a file operation or a saved/default design state. Read the named location or requested selection before continuing.',
                    ('Choose the intended file or destination if the message asks for one.',
                     'If a file was written, check its named location. Save the current document before replacing a startup design or other saved settings.'),
                    'file operation save open export defaults location')
        if category == 'Analysis and results':
            return ('This is a state or reading from the selected analysis. Its values apply to the design and conditions used for that calculation.',
                    ('Select the intended analysis and check its field, wavelength, and units.',
                     'Choose Update if the design changed. Wait for the current calculation before interpreting or exporting its results.'),
                    'analysis reading status update field wavelength units')
        if category == 'Images and calculation device':
            return ('The image or optical calculation is reporting its current state, output size, or sampling. The message names the relevant image mode or measurement.',
                    ('Check the Image editor and Properties > Render for the current output and preview settings.',
                     'If work is still running, wait for it to finish before assessing final quality. Use Activity to inspect any accompanying error.'),
                    'image preview output render samples device progress')
        if category == 'Lens design':
            return ('The lens editor is reporting the active selection, editing mode, or a geometry action. Its instruction applies to the current selection.',
                    ('Check the highlighted surfaces in Layout or Table and follow the stated selection or confirmation step.',
                     'Use Escape to cancel an active transform, or Undo to reverse a completed design edit.'),
                    'selection transform geometry layout table edit undo')
        if category == 'Physical models':
            return ('This is setup or result information for a physical model. Published material data, enabled models, and their validity ranges affect the result.',
                    ('Open Properties > Physics and review the named model or material inputs.',
                     'Use measured or published values in the stated units; keep unspecified values visible until you have their source data.'),
                    'physics coatings model data published validity setup')
        if category == 'Scenes and Blender':
            return ('This message describes the current imported subject, scene calculation, or Blender connection state.',
                    ('Check the selected subject or Blender connection and follow the stated action.',
                     'Keep the scene and its supporting textures together. For connection issues, confirm that the companion is enabled and connected to this Lens Studio session.'),
                    'scene subject blender connection companion import')
        return ('The tool is reporting its selection, editing state, or next required action. This message alone does not indicate that the lens calculation failed.',
                ('Follow the named selection or editing instruction. Disabled commands usually need an appropriate selection or a current calculation first.',
                 'Use the related guide to find the tool’s controls and review its normal workflow.'),
                'status instruction selection disabled control next action')
    if category == 'Jitter optimizer':
        tab = 'Goals' if any(word in lower for word in ('goal', 'metric', 'target', 'weight')) else 'Conditions' if any(word in lower for word in ('field', 'wavelength', 'distance', 'condition', 'zoom')) else 'Allowed changes'
        return ('Jitter rejected this setup, measured condition, or proposed change for the reason shown. A rejected proposal is not a verified improvement.',
                (f'Open {tab} and check the named input, target, or condition against the message.',
                 'Review Run results and Constraints for failed checks. Keep the physical requirements you need, then run again with valid inputs and sufficient evaluation time.'),
                'jitter rejected setup proposal conditions goals inputs constraints')
    if category == 'Files and installation':
        return ('The file, saved state, or conversion did not meet the requirement stated in this message. Keep the original input while checking the affected format or destination.',
                ('Use a native project copy as your editable source and choose the intended supported import or export format.',
                 'Check the named input, conversion settings, or output location. For package or startup issues, run the installation check before replacing working files.'),
                'file format import export conversion saved state installation')
    if category == 'Lens design':
        return ('The lens definition does not meet the stated optical or structural rule. The selected shape, grouping, or measured limit needs review before this operation can continue.',
                ('Select the named surface or group in Layout or Table and review its settings in Properties.',
                 'Check ordering, material, following gaps, focus travel, and any named constraint. Undo the last edit if you want to return to the previous valid design.'),
                'lens design invalid geometry material focus grouping constraint')
    if category == 'Physical models':
        return ('The physical model cannot be evaluated with the current data or conditions. Lens Studio keeps missing data and values outside published validity visible and does not fill them with assumed values.',
                ('Open Properties > Physics and review the named material, coating, source, or environment inputs.',
                 'Supply the required published values and validity ranges, or keep the optional model disabled until suitable data is available. Recalculate after correcting the input.'),
                'physics model missing published data coating validity thermal radiometry')
    if category == 'Scenes and Blender':
        return ('The scene input or Blender connection did not meet the stated requirement. Geometry, textures, companion identity, or an expired scene handle may need to be refreshed.',
                ('Reopen the intended subject with its supporting files, or reconnect the matching Blender companion to this session.',
                 'For scene calculation errors, include the scene, full message, and installation check when reporting a repeatable failure.'),
                'scene import geometry textures blender connection companion')
    if category == 'Images and calculation device':
        return ('The optical image calculation could not produce an accepted result for these inputs. The message names the failed geometry, sampling, device, or numerical check.',
                ('Check the current image mode, selected field or source, and Properties > Render settings; update the analysis for lens diagnostics.',
                 'If valid inputs still fail, save the design and full error details for the installation check or a bug report.'),
                'render image device numerical calculation sampling cpu diagnostics')
    if category == 'Optimization and tolerances':
        return ('The optimizer or tolerance tool cannot use the selected expression, target, or parameter definition. Independent inputs and consistent bounds are required.',
                ('Review the named input, relationship, or merit row and remove duplicate or fixed targets.',
                 'Check units, bounds, and selected field/wavelength conditions. Define the required tolerance inputs before rerunning the study.'),
                'optimization tolerance merit expression parameter relationships bounds')
    if category == 'Input and document validation':
        return ('A saved record or batch request has the wrong structure, missing required data, or an incompatible identifier. The path before the colon identifies the affected field.',
                ('Load the intended native document or re-export the record with a matching Lens Studio version.',
                 'For a batch request, check the named job, project path, condition list, and settings object. Keep the original file and do not invent missing hashes or result data.'),
                'validation record schema field structure batch jobs project integrity')
    if category == 'Analysis and results':
        return ('The requested analysis or comparison could not use the current result or selected conditions.',
                ('Update the analysis for the current design and choose matching analysis types, conditions, and units for comparisons.',
                 'Read any failed optical-path diagnostic before interpreting missing values. Keep unresolved or unqualified results separate from accepted measurements.'),
                'analysis comparison results types units conditions qualification')
    return ('The editing tool cannot perform this action with the current selection or saved control state.',
            ('Check the selected rows or objects and complete the fields requested by the message.',
             'If the control state remains unusable, save the lens, reopen the affected editor, and repeat the action. Include the full message if the failure is reproducible.'),
            'editor selection control state input apply reopen')


def build_catalog(root=ROOT):
    records, paths = source_records(root)
    grouped = {}
    kind_order = {'Status': 0, 'Warning': 1, 'Error': 2}
    for text, kind, source in records:
        entry = grouped.setdefault(text, {'kind': kind, 'sources': set()})
        if kind_order[kind] > kind_order[entry['kind']]:
            entry['kind'] = kind
        entry['sources'].add(source)
    messages = []
    for text, item in sorted(grouped.items(), key=lambda row: row[0].casefold()):
        sources = sorted(item['sources'])
        category, topic = category_for(text, sources)
        kind = item['kind']
        # Display sinks sometimes carry a diagnostic string; preserve that distinction.
        if kind == 'Status' and re.search(r'\b(failed|error|invalid|cannot|not found|unavailable)\b', text, re.I):
            kind = 'Error'
        meaning, steps, keywords = explanation(text, kind, category, sources)
        messages.append(dict(key=hashlib.sha256(text.encode('utf-8')).hexdigest()[:16],
                             text=text, category=category, kind=kind, meaning=meaning,
                             steps=list(steps), topic=topic, keywords=keywords, sources=sources))
    return {'schema': 1, 'scope': 'Shipped first-party Python errors, validation reasons, warnings, status/progress sinks and native throw messages. Runtime values use {value}. OS, driver and third-party prose is open-ended and uses unknown-message guidance.',
            'source_files': paths, 'messages': messages}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='fail if the shipped catalog differs from current source')
    args = parser.parse_args()
    catalog = build_catalog()
    encoded = json.dumps(catalog, ensure_ascii=False, indent=2) + '\n'
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_text(encoding='utf-8') != encoded:
            print('Message reference is out of date. Run python scripts/update_help_messages.py.')
            return 1
    else:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(encoded, encoding='utf-8')
    counts = Counter(row['kind'] for row in catalog['messages'])
    print(f"Message reference: {len(catalog['messages'])} entries from {len(catalog['source_files'])} source files; "
          + ', '.join(f'{count} {kind.lower()}' for kind, count in sorted(counts.items())))
    return 0


if __name__ == '__main__':
    sys.exit(main())

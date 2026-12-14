"""Inventory visible writing for contextual editorial review; never rewrite it."""
import argparse
import ast
import json
from collections import Counter
from pathlib import Path


CURRENT_GUIDES = (
    'README.md', 'docs/user-guide.md', 'docs/TESTER-QUICKSTART.md', 'docs/previews-and-focus.md',
    'docs/responsive-designer.md', 'docs/jitter-optimizer.md', 'docs/reference-training.md',
    'docs/native-format.md', 'docs/capabilities.md', 'docs/interface-design.md', 'docs/development.md',
    'docs/roadmap-workflows.md', 'docs/help-visuals.md', 'docs/jitter-model-provenance.md',
)


def inventory(root):
    entries = []
    paths = sorted((root / 'studio').rglob('*.py')) + sorted((root / 'blender_addon').rglob('*.py'))
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf8'))
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(first.value)
        for node in ast.walk(tree):
            if node in docstrings:
                continue
            ancestor = parents.get(node)
            inside_format = False
            while ancestor is not None:
                if isinstance(ancestor, ast.FormattedValue):
                    inside_format = True
                    break
                ancestor = parents.get(ancestor)
            if inside_format:
                continue
            if isinstance(node, ast.JoinedStr):
                value = ''.join(part.value if isinstance(part, ast.Constant) else '{' + ast.unparse(part.value) + '}'
                                for part in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if isinstance(parents.get(node), ast.JoinedStr):
                    continue
                value = node.value
            else:
                continue
            if not value.strip() or not any(c.isalpha() for c in value):
                continue
            parent = parents.get(node)
            call = parent
            while call is not None and not isinstance(call, (ast.Call, ast.Assign, ast.FunctionDef, ast.Module)):
                call = parents.get(call)
            context = ast.unparse(call.func) if isinstance(call, ast.Call) else ''
            # Single labels in UI calls matter; protocol keys and file paths do not.
            ui_context = any(part in context for part in ('QLabel', 'QPushButton', 'setText', 'setWindowTitle',
                'setToolTip', 'setStatusTip', 'setAccessible', 'setPlaceholder', 'addRow', 'addItem',
                'Topic', 'Panel', 'raise', 'ValueError', 'RuntimeError', 'DESCRIPTIONS'))
            if not ui_context and (not any(c.isspace() for c in value) or '/' in value and ' ' not in value):
                continue
            entries.append({'path': path.relative_to(root).as_posix(), 'line': node.lineno,
                            'context': context, 'text': value})
    guides = [name for name in CURRENT_GUIDES if (root / name).is_file()]
    return {'entries': entries, 'module_counts': dict(sorted(Counter(e['path'] for e in entries).items())),
            'current_guides': guides, 'historical_evidence_edited': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = inventory(Path(__file__).resolve().parents[1])
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(f"Inventoried {len(report['entries'])} text entries in {len(report['module_counts'])} modules and {len(report['current_guides'])} current guides.")


if __name__ == '__main__':
    main()

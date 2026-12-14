# Interface writing audit

The audit covers application labels, tooltips, accessibility descriptions,
dialogs, notifications, progress, validation errors, scientific-report prose,
offline Help, current guides and the Blender bridge. The inventory includes all
Python modules under `studio/` and `blender_addon/`, plus the current guides listed
by `scripts/audit_ui_writing.py`. Entries are reviewed in their UI or calculation
context; the inventory also contains internal strings that need no editorial change.

Edits replace vague or awkward wording with specific actions and results.
For example, "Running immutable revision" becomes "Running revision", "Select
exactly two healthy runs" becomes "Select two readable runs", and "Wipe after
over before" becomes "Comparison wipe". Commands use consistent sentence case.
Long Help entries now use short paragraphs, with related topics for detailed
controls. Render and startup instructions match the implemented workflows.

Technical terms remain where they carry meaning. Units, mathematical definitions,
physical-model restrictions, numerical failures and sampling limits are retained.
Completed calculations and high sample counts are still distinguished from
scientific qualification. The missing pretrained-model admission and performance
gates remain explicit.

Protocol keys, enums, file formats, equations, imported source material,
user-authored text and internal identifiers are preserved. Historical result
reports, release evidence and implementation notes are outside the editorial
scope. Earlier Help validation remains labeled as earlier evidence.

For future edits, name the action or result first, use familiar words and short
sentences, explain errors with the next useful step, and keep implementation
details out of ordinary workflows. Avoid promotional claims and vague promises.
Review wording in context instead of applying automatic keyword replacements.

Regenerate the inventory with:

```powershell
.venv/Scripts/python.exe scripts/audit_ui_writing.py --output validation/defaults16/writing-inventory.json
```

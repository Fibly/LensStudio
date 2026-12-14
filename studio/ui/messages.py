"""Plain-language error and result text for the interface.

Validation errors raised by the optical model are already written for people
and pass through unchanged. Low-level Python errors (number parsing, JSON,
missing keys) are rephrased so raw exception text never reaches a dialog.
"""
import json
import re


def describe_error(error, field=None):
    """One sentence that says what failed and, where possible, what to do."""
    prefix = f'{field}: ' if field else ''
    if isinstance(error, json.JSONDecodeError):
        return f'{prefix}The text is not valid JSON (line {error.lineno}, column {error.colno}).'
    if isinstance(error, KeyError):
        name = str(error).strip("'\"")
        return f'{prefix}A required value is missing: {name}.' if name else f'{prefix}A required value is missing.'
    if isinstance(error, (IndexError, AttributeError)):
        return f'{prefix}Fill in every row of the table before applying.'
    if isinstance(error, ZeroDivisionError):
        return f'{prefix}This value would divide by zero.'
    if isinstance(error, OverflowError):
        return f'{prefix}This value is too large to evaluate.'
    text = str(error).strip()
    match = re.match(r"could not convert string to float: '(.*)'", text)
    if match:
        value = match.group(1)
        return f'{prefix}Enter a number' + (f' instead of "{value}".' if value else '.')
    match = re.match(r"invalid literal for int\(\) with base 10: '(.*)'", text)
    if match:
        return f'{prefix}Enter a whole number' + (f' instead of "{match.group(1)}".' if match.group(1) else '.')
    if not text:
        return f'{prefix}The change could not be applied.'
    return prefix + text[0].upper() + text[1:] + ('' if text.endswith(('.', '?', ')')) else '.')


def describe_result(result):
    """Short text for a finished background task in a tool window."""
    if isinstance(result, (str, int, float)):
        return f'Finished: {result}'
    if isinstance(result, (list, tuple)):
        return f'Finished: {len(result)} items'
    if isinstance(result, dict):
        for key in ('path', 'output', 'message', 'status'):
            if key in result:
                return f'Finished: {result[key]}'
        return 'Finished'
    return 'Finished'

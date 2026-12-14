"""Explicit-unit spectral import and passive-data validation."""

import csv
import math
import hashlib
import io
from pathlib import Path


def validate(rows, columns=2, *, minimum=0.0, maximum=None, allow_empty=True):
    if not rows and allow_empty:
        return []
    if len(rows) < 2:
        raise ValueError("Spectral data requires at least two wavelength samples")
    values = []
    for index, row in enumerate(rows):
        if len(row) != columns:
            raise ValueError(f"Row {index + 1}: expected {columns} columns")
        try:
            numbers = [float(value) for value in row]
        except (ValueError, TypeError) as error:
            raise ValueError(f"Row {index + 1}: expected numerical values") from error
        if not all(math.isfinite(value) for value in numbers) or numbers[0] <= 0:
            raise ValueError(f"Row {index + 1}: wavelengths must be positive and values finite")
        if any(value < minimum or maximum is not None and value > maximum for value in numbers[1:]):
            raise ValueError(f"Row {index + 1}: spectral value outside permitted range")
        if values and numbers[0] <= values[-1][0]:
            raise ValueError("Wavelengths must be strictly increasing")
        values.append(numbers)
    return values


def import_csv(path, headers, *, unit="um", minimum=0.0, maximum=None, cancel=None):
    if unit not in ("um", "nm"):
        raise ValueError("Select wavelength unit µm or nm")
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Spectral import cancelled")
    with Path(path).open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Spectral authoring CSV exceeds 4 MiB")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    if not rows:
        raise ValueError("CSV is empty")
    if len(rows) > 10001:
        raise ValueError("Spectral authoring supports at most 10000 samples")
    wanted = ["wavelength_" + unit, *headers[1:]]
    if [value.strip() for value in rows[0]] != wanted:
        raise ValueError("CSV headers and selected wavelength unit must match: " + ",".join(wanted))
    values = validate(
        [row for row in rows[1:] if any(value.strip() for value in row)],
        len(headers),
        minimum=minimum,
        maximum=maximum,
        allow_empty=False,
    )
    if unit == "nm":
        for row in values:
            row[0] /= 1000.0
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Spectral import cancelled")
    return values, {
        "path": str(Path(path).resolve()),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "input_wavelength_unit": unit,
        "stored_wavelength_unit": "um",
        "headers": wanted,
        "sample_count": len(values),
    }


def read_csv(path, headers, *, unit="um", minimum=0.0, maximum=None):
    return import_csv(path, headers, unit=unit, minimum=minimum, maximum=maximum)[0]

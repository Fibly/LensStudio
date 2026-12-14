"""Structured boundary errors, saved-record readers and batch validation."""

from datetime import datetime
import math
import hashlib
import json
from typing import Any


class ValidationError(ValueError):
    def __init__(self, field: str, reason: str):
        self.field, self.reason = field, reason
        super().__init__(f"{field}: {reason}")


class IncompatibleRecord(ValidationError):
    pass


ANALYSIS_KINDS = ("system", "constraints", "spots", "wave", "sensitivity", "tolerances", "radiometry")


def validate_analysis_settings(settings: Any, prefix: str = "settings") -> dict:
    if not isinstance(settings, dict):
        raise ValidationError(prefix, "expected an object")
    if settings.get("backend", "auto") not in ("auto", "cpu", "cuda"):
        raise ValidationError(prefix + ".backend", "select auto, cpu or cuda")
    for name, maximum in (("grid", 513), ("pixels", 1025)):
        if name in settings and (type(settings[name]) is not int or not 3 <= settings[name] <= maximum):
            raise ValidationError(prefix + "." + name, f"expected an integer from 3 to {maximum}")
    return settings


def validate_run(record: Any) -> dict:
    if not isinstance(record, dict):
        raise ValidationError("record", "expected an object")
    version = record.get("schema")
    if version not in (1, 2):
        if version is not None:
            raise IncompatibleRecord("schema", f"unsupported analysis-record version {version}")
        raise ValidationError("schema", "missing analysis-record version")
    for field in ("id", "created_utc", "kind", "prescription_sha256"):
        if not isinstance(record.get(field), str) or not record[field]:
            raise ValidationError(field, "expected a nonempty string")
    try:
        datetime.fromisoformat(record["created_utc"])
    except ValueError as error:
        raise ValidationError("created_utc", "invalid ISO date") from error
    for field in ("prescription", "settings", "units", "engine"):
        if not isinstance(record.get(field), dict):
            raise ValidationError(field, "expected an object")
    for key in ("length", "wavelength", "angle"):
        if not isinstance(record["units"].get(key), str):
            raise ValidationError("units." + key, "missing unit")
    if "result" not in record or not isinstance(record["result"], (dict, list)):
        raise ValidationError("result", "expected result data")
    if not isinstance(record["prescription"].get("surfaces"), list):
        raise ValidationError("prescription.surfaces", "missing surface list")
    digest = record["prescription_sha256"]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValidationError("prescription_sha256", "invalid SHA-256 digest")
    try:
        actual = hashlib.sha256(
            json.dumps(record["prescription"], sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        if actual != digest:
            raise ValidationError(
                "prescription_sha256", "prescription contents do not match their recorded digest"
            )
        from .model import Project

        Project.from_dict(record["prescription"]).validate()
    except ValidationError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValidationError("prescription", str(error)) from error
    if version == 2:
        if record.get("completion") not in ("done", "failed", "cancelled"):
            raise ValidationError("completion", "expected done, failed or cancelled")
        if record.get("qualified") is not None and type(record["qualified"]) is not bool:
            raise ValidationError("qualified", "expected true, false or unknown")
    return record


def result_qualification(value: Any) -> bool | None:
    """Completion and optical qualification are independent; absence is unknown."""
    flags: list[bool] = []

    def visit(item):
        if isinstance(item, dict):
            for key, child in item.items():
                if key in ("qualified", "sampling_sufficient") and isinstance(child, bool):
                    flags.append(child)
                elif key in ("estimate", "numerical_failure", "incomplete_reference") and child is True:
                    flags.append(False)
                else:
                    visit(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                visit(child)

    visit(value)
    return all(flags) if flags else None


def validate_batch(value: Any) -> dict:
    if not isinstance(value, dict) or not isinstance(value.get("jobs"), list) or not value["jobs"]:
        raise ValidationError("jobs", "provide a nonempty list of jobs")
    for index, job in enumerate(value["jobs"]):
        prefix = f"jobs[{index}]"
        if not isinstance(job, dict):
            raise ValidationError(prefix, "expected an object")
        if not isinstance(job.get("project"), str) or not job["project"]:
            raise ValidationError(prefix + ".project", "provide a project path")
        if job.get("kind") not in ANALYSIS_KINDS:
            raise ValidationError(prefix + ".kind", "select one of " + ", ".join(ANALYSIS_KINDS))
        settings = validate_analysis_settings(job.get("settings", {}), prefix + ".settings")
        if not isinstance(settings, dict):
            raise ValidationError(prefix + ".settings", "expected an object")
        if settings.get("backend", "auto") not in ("auto", "cpu", "cuda"):
            raise ValidationError(prefix + ".settings.backend", "select auto, cpu or cuda")
        for name, minimum in (("grid", 3), ("pixels", 3)):
            if name in settings and (type(settings[name]) is not int or settings[name] < minimum):
                raise ValidationError(prefix + ".settings." + name, f"expected an integer >= {minimum}")
        conditions = job.get("conditions", {})
        if not isinstance(conditions, dict):
            raise ValidationError(prefix + ".conditions", "expected an object")
        controls = conditions.get("controls", {})
        if not isinstance(controls, dict):
            raise ValidationError(prefix + ".conditions.controls", "expected named factor lists")
        factors = {k: conditions[k] for k in ("zooms", "distances") if k in conditions}
        factors.update({"controls." + k: v for k, v in controls.items()})
        for name, samples in factors.items():
            field = prefix + ".conditions." + name
            if not isinstance(samples, list) or not samples:
                raise ValidationError(field, "provide a nonempty list")
            for sample in samples:
                try:
                    number = float(sample)
                except (TypeError, ValueError) as error:
                    raise ValidationError(field, "expected numeric factors") from error
                valid = (
                    number > 0 and not math.isnan(number)
                    if name == "distances"
                    else math.isfinite(number) and 0 <= number <= 1
                )
                if not valid:
                    raise ValidationError(
                        field, "distance must be positive; normalized factors must be in [0,1]"
                    )
    return value

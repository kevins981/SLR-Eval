"""Prediction CSV validation."""

from __future__ import annotations

from collections import Counter
import csv

def _read_dict_rows(path: str) -> tuple[list[dict], list[str]]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"{path} is empty")
        rows = list(reader)
    for line_number, row in enumerate(rows, start=2):
        if None in row:
            raise ValueError(
                f"{path} row {line_number} has extra CSV columns. "
                "Fields containing commas, quotes, or newlines must be quoted."
            )
    return rows, list(reader.fieldnames)


def _require_columns(path: str, fieldnames: list[str], required: set[str]) -> None:
    missing = sorted(required - set(fieldnames))
    if missing:
        raise ValueError(f"{path} missing columns: {missing}")


def _parse_int(value: str, path: str, column: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"Invalid {column} in {path}: {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{column} must be positive in {path}: {parsed}")
    return parsed


def validate_e2e_predictions(gaps_path: str, revisions_path: str) -> None:
    gap_rows, gap_fields = _read_dict_rows(gaps_path)
    rev_rows, rev_fields = _read_dict_rows(revisions_path)

    _require_columns(gaps_path, gap_fields, {"id", "deficiency"})
    _require_columns(revisions_path, rev_fields, {"gap_id", "revision", "evidence"})

    gap_ids = []
    for row in gap_rows:
        if not any((value or "").strip() for value in row.values()):
            continue
        gap_id = _parse_int(row["id"], gaps_path, "id")
        if not row["deficiency"].strip():
            raise ValueError(f"Gap {gap_id} has an empty deficiency in {gaps_path}")
        gap_ids.append(gap_id)

    duplicate_gap_ids = sorted(
        gap_id for gap_id, count in Counter(gap_ids).items() if count > 1
    )
    if duplicate_gap_ids:
        raise ValueError(f"Duplicate id values in {gaps_path}: {duplicate_gap_ids}")
    if not gap_ids:
        raise ValueError(f"{gaps_path} has no predicted gaps")

    revision_gap_ids = []
    for row in rev_rows:
        if not any((value or "").strip() for value in row.values()):
            continue
        gap_id = _parse_int(row["gap_id"], revisions_path, "gap_id")
        if not row["revision"].strip():
            raise ValueError(f"Gap {gap_id} has an empty revision in {revisions_path}")
        revision_gap_ids.append(gap_id)

    duplicate_revision_ids = sorted(
        gap_id for gap_id, count in Counter(revision_gap_ids).items() if count > 1
    )
    if duplicate_revision_ids:
        raise ValueError(
            f"Duplicate gap_id values in {revisions_path}: {duplicate_revision_ids}"
        )

    gap_id_set = set(gap_ids)
    revision_id_set = set(revision_gap_ids)
    missing_revisions = sorted(gap_id_set - revision_id_set)
    extra_revisions = sorted(revision_id_set - gap_id_set)
    if missing_revisions or extra_revisions:
        raise ValueError(
            f"Predicted gap/revision ID mismatch; "
            f"missing_revisions={missing_revisions}, extra_revisions={extra_revisions}"
        )


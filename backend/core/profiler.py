"""X-Ray diagnostic profiler for Polars DataFrames (Phase 1 + Phase 2 validation states)."""

from __future__ import annotations

import math
import re
from typing import Any, Iterable

import polars as pl

from core.ingestor import ROW_ID_COL

_BOOLEAN_TOKENS: frozenset[str] = frozenset(
    {
        "true",
        "false",
        "yes",
        "no",
        "si",
        "sí",
        "verdadero",
        "falso",
        "t",
        "f",
        "y",
        "n",
    }
)

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")

# ISO dates (YYYY-MM-DD / YYYY/MM/DD) and DMY/MDY dates (DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY)
_DATE_RE = re.compile(
    r"^(?:"
    r"(?:19|20|21)\d{2}[-/](?:0?[1-9]|1[0-2])[-/](?:0?[1-9]|[12]\d|3[01])"
    r"|"
    r"(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.](?:19|20|21)\d{2}"
    r")"
    r"(?:[T\s](?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)

# Leading/trailing currency or unit markers frequently present in ERP exports
_CURRENCY_PREFIX_RE = re.compile(
    r"^(?:US\$|CLP|USD|EUR|ARS|MXN|UF|S/|[$€£¥])\s*",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\s*(?:CLP|USD|EUR|ARS|MXN|UF|%|[$€£¥])$",
    re.IGNORECASE,
)

# Plain integer, LATAM dot-thousands integer (1.250.500), or US comma-thousands integer (1,250,500)
_PLAIN_INT_RE = re.compile(r"^[+-]?\d+$")
_DOT_THOUSANDS_INT_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})+$")
_COMMA_THOUSANDS_INT_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+$")

# Floats: plain decimal (dot or comma), formatted thousands + decimals, or scientific notation
_PLAIN_FLOAT_RE = re.compile(r"^[+-]?\d+[.,]\d+$")
_DOT_THOUSANDS_FLOAT_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})+,\d+$")
_COMMA_THOUSANDS_FLOAT_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+\.\d+$")
_SCI_FLOAT_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?[eE][+-]?\d+$")


def _strip_numeric_wrappers(value: str) -> str:
    """Remove surrounding sign/currency symbols to probe ERP-formatted numeric strings."""
    text = value.strip()
    sign = ""
    if text.startswith(("+", "-")):
        sign = text[0]
        text = text[1:].strip()

    text = _CURRENCY_PREFIX_RE.sub("", text).strip()
    if not sign and text.startswith(("+", "-")):
        sign = text[0]
        text = text[1:].strip()

    text = _CURRENCY_SUFFIX_RE.sub("", text).strip()
    return f"{sign}{text}"


def _is_boolean(value: str) -> bool:
    return value.lower() in _BOOLEAN_TOKENS


def _is_email(value: str) -> bool:
    return bool(_EMAIL_RE.match(value))


def _is_date(value: str) -> bool:
    return bool(_DATE_RE.match(value))


def _is_integer(value: str) -> bool:
    cleaned = _strip_numeric_wrappers(value)
    if not cleaned:
        return False
    return bool(
        _PLAIN_INT_RE.match(cleaned)
        or _DOT_THOUSANDS_INT_RE.match(cleaned)
        or _COMMA_THOUSANDS_INT_RE.match(cleaned)
    )


def _is_float(value: str) -> bool:
    if _is_integer(value):
        return True
    cleaned = _strip_numeric_wrappers(value)
    if not cleaned:
        return False
    return bool(
        _PLAIN_FLOAT_RE.match(cleaned)
        or _DOT_THOUSANDS_FLOAT_RE.match(cleaned)
        or _COMMA_THOUSANDS_FLOAT_RE.match(cleaned)
        or _SCI_FLOAT_RE.match(cleaned)
    )


def _infer_semantic_type(non_null_values: list[str]) -> tuple[str, float]:
    """Infer semantic type over non-null stripped values.

    Returns ``(inferred_type, fail_pct)`` where ``fail_pct`` is in ``[0.0, 100.0]``.
    """
    total = len(non_null_values)
    if total == 0:
        return "Empty", 0.0

    for type_name, probe in (
        ("Boolean", _is_boolean),
        ("Email", _is_email),
        ("Date", _is_date),
    ):
        matches = sum(1 for v in non_null_values if probe(v))
        fail_pct = ((total - matches) / total) * 100.0
        if fail_pct < 20.0:
            return type_name, fail_pct

    int_matches = sum(1 for v in non_null_values if _is_integer(v))
    float_matches = sum(1 for v in non_null_values if _is_float(v))

    float_fail_pct = ((total - float_matches) / total) * 100.0
    if float_fail_pct < 20.0:
        if int_matches == float_matches:
            int_fail_pct = ((total - int_matches) / total) * 100.0
            return "Integer", int_fail_pct
        return "Float", float_fail_pct

    return "String", 0.0


def profile_dataframe(
    df: pl.DataFrame,
    unnamed_cols: Iterable[str] | None = None,
    cell_states: dict[str, dict[str, list[int]]] | None = None,
) -> dict[str, Any]:
    """Run X-Ray diagnostic profiling over every column of a Polars DataFrame."""
    unnamed_set = set(unnamed_cols or ())
    states_map = cell_states or {}
    total_rows = df.height
    columns_profile: list[dict[str, Any]] = []

    for col_name in df.columns:
        if col_name == ROW_ID_COL:
            continue
        raw_values = df[col_name].to_list()

        non_null_stripped: list[str] = []
        sample_values: list[str] = []
        sample_seen: set[str] = set()
        null_count = 0

        for val in raw_values:
            if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
                null_count += 1
                continue
            text = str(val)
            stripped = text.strip()
            if stripped == "":
                null_count += 1
                continue
            non_null_stripped.append(stripped)
            if len(sample_values) < 3 and text not in sample_seen:
                sample_seen.add(text)
                sample_values.append(text)

        if total_rows > 0:
            null_pct = round((null_count / total_rows) * 100.0, 2)
        else:
            null_pct = 100.0

        unique_count = len(set(non_null_stripped))
        if total_rows > 0:
            cardinality_pct = round((unique_count / total_rows) * 100.0, 2)
        else:
            cardinality_pct = 0.0

        inferred_type, fail_pct = _infer_semantic_type(non_null_stripped)

        col_state = states_map.get(col_name) or {}
        invalid_count = len(set(col_state.get("error") or ()))

        alerts: list[str] = []
        if null_pct == 100.0:
            alerts.append("EMPTY_COLUMN")
        if unique_count == 1 and total_rows > 1:
            alerts.append("CONSTANT_COLUMN")
        if 20.0 <= null_pct < 100.0:
            alerts.append("HIGH_NULLS")
        if col_name in unnamed_set:
            alerts.append("UNNAMED_COLUMN")
        if inferred_type not in ("String", "Empty") and 0.0 < fail_pct < 20.0:
            alerts.append("MIXED_TYPES")
        if invalid_count > 0:
            alerts.append("VALIDATION_ERRORS")

        score = 100.0
        score -= null_pct * 0.6
        if "EMPTY_COLUMN" in alerts:
            score -= 30.0
        if "CONSTANT_COLUMN" in alerts:
            score -= 15.0
        if "MIXED_TYPES" in alerts:
            score -= 15.0
        if "UNNAMED_COLUMN" in alerts:
            score -= 10.0
        if invalid_count > 0 and total_rows > 0:
            score -= min(30.0, (invalid_count / total_rows) * 100.0)

        health_score = round(max(0.0, min(100.0, score)), 1)

        columns_profile.append(
            {
                "name": col_name,
                "null_count": null_count,
                "null_pct": null_pct,
                "unique_count": unique_count,
                "cardinality_pct": cardinality_pct,
                "inferred_type": inferred_type,
                "sample_values": sample_values,
                "alerts": alerts,
                "invalid_count": invalid_count,
                "health_score": health_score,
            }
        )

    if columns_profile:
        overall_health_score = round(
            sum(c["health_score"] for c in columns_profile) / len(columns_profile),
            1,
        )
    else:
        overall_health_score = 0.0

    return {
        "overall_health_score": overall_health_score,
        "total_rows": total_rows,
        "total_columns": len(columns_profile),
        "columns": columns_profile,
    }

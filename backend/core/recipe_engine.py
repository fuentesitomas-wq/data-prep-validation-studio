"""Recipe JSON serialization, schema-tolerant replay engine, and injection-free Python codegen."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
from typing import Any

import polars as pl

from core.cleaner import (
    clean_whitespace,
    parse_numeric_currency,
    remove_diacritics,
    standardize_case,
    strip_hidden_chars,
)
from core.ingestor import ROW_ID_COL
from core.integrity import (
    detect_anomalies,
    drop_column,
    drop_duplicates,
    impute_nulls,
    normalize_fake_nulls,
)
from core.validator import (
    InvalidRegexError,
    apply_fuzzy_mapping,
    unify_dates_iso,
    validate_column_rule,
)

# ---------------------------------------------------------------------------
# Strict Operation & Parameter Allowlists
# ---------------------------------------------------------------------------

ALLOWED_OPERATIONS: frozenset[str] = frozenset(
    {
        "clean_whitespace",
        "strip_hidden_chars",
        "standardize_case",
        "remove_diacritics",
        "parse_numeric_currency",
        "unify_dates_iso",
        "apply_fuzzy_mapping",
        "validate_column_rule",
        "normalize_fake_nulls",
        "impute_nulls",
        "detect_anomalies",
        "drop_duplicates",
        "drop_column",
    }
)
ALLOWED_CASE_MODES: frozenset[str] = frozenset({"upper", "lower", "title"})
ALLOWED_TARGET_TYPES: frozenset[str] = frozenset({"float", "int"})
ALLOWED_STRATEGIES: frozenset[str] = frozenset({"fixed", "mean", "median", "mode", "ffill"})
ALLOWED_KEEP_MODES: frozenset[str] = frozenset({"first", "last", "most_complete"})
ALLOWED_RULES: frozenset[str] = frozenset(
    {"email", "rut_cl", "phone", "postal_code", "custom_regex"}
)
ALLOWED_ANOMALY_RULES: frozenset[str] = frozenset(
    {"iqr", "negative", "future_date", "range"}
)


def validate_operation_and_params(
    operation: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate an operation name and its parameters against strict allowlists.

    Raises ``ValueError`` if the operation or any enum parameter falls outside allowlists.
    """
    if not isinstance(operation, str) or operation not in ALLOWED_OPERATIONS:
        raise ValueError(f"Operación no permitida o no soportada: '{operation}'.")

    if params is None:
        opts: dict[str, Any] = {}
    elif isinstance(params, dict):
        opts = params
    else:
        raise ValueError("El campo 'params' debe ser un objeto JSON (dict).")

    if operation == "standardize_case":
        mode = opts.get("mode", "upper")
        if not isinstance(mode, str) or mode not in ALLOWED_CASE_MODES:
            raise ValueError(
                f"Modo de capitalización fuera de allowlist: '{mode}'. "
                f"Permitidos: {sorted(ALLOWED_CASE_MODES)}."
            )
    elif operation == "parse_numeric_currency":
        target_type = opts.get("target_type", "float")
        if not isinstance(target_type, str) or target_type not in ALLOWED_TARGET_TYPES:
            raise ValueError(
                f"Tipo numérico fuera de allowlist: '{target_type}'. "
                f"Permitidos: {sorted(ALLOWED_TARGET_TYPES)}."
            )
    elif operation == "impute_nulls":
        strategy = opts.get("strategy", "fixed")
        if not isinstance(strategy, str) or strategy not in ALLOWED_STRATEGIES:
            raise ValueError(
                f"Estrategia de imputación fuera de allowlist: '{strategy}'. "
                f"Permitidas: {sorted(ALLOWED_STRATEGIES)}."
            )
        if strategy == "fixed":
            fill_val = opts.get("fill_value")
            if fill_val is None or str(fill_val) == "":
                raise ValueError("Debe ingresar un valor fijo para imputar los nulos.")
    elif operation == "drop_duplicates":
        keep = opts.get("keep", "first")
        if not isinstance(keep, str) or keep not in ALLOWED_KEEP_MODES:
            raise ValueError(
                f"Estrategia keep fuera de allowlist: '{keep}'. "
                f"Permitidas: {sorted(ALLOWED_KEEP_MODES)}."
            )
        subset = opts.get("subset")
        if subset is not None:
            if not isinstance(subset, list) or not all(isinstance(c, str) for c in subset):
                raise ValueError("El parámetro 'subset' debe ser una lista de nombres de columna (str).")
    elif operation == "validate_column_rule":
        rule = opts.get("rule", "")
        if not isinstance(rule, str) or rule not in ALLOWED_RULES:
            raise ValueError(
                f"Regla de validación fuera de allowlist: '{rule}'. "
                f"Permitidas: {sorted(ALLOWED_RULES)}."
            )
    elif operation == "detect_anomalies":
        rule = opts.get("rule", "iqr")
        if not isinstance(rule, str) or rule not in ALLOWED_ANOMALY_RULES:
            raise ValueError(
                f"Regla de anomalías fuera de allowlist: '{rule}'. "
                f"Permitidas: {sorted(ALLOWED_ANOMALY_RULES)}."
            )
    elif operation == "apply_fuzzy_mapping":
        mappings = opts.get("mappings")
        if not isinstance(mappings, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in mappings.items()
        ):
            raise ValueError(
                "El parámetro 'mappings' debe ser un diccionario {str: str}."
            )
    elif operation == "normalize_fake_nulls":
        for key in ("tokens", "extra_tokens"):
            val = opts.get(key)
            if val is not None and not isinstance(val, list):
                raise ValueError(f"El parámetro '{key}' debe ser una lista.")

    return opts


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_portable_steps(
    raw_steps: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Extract validated portable steps excluding non-portable ``manual_edit`` operations."""
    portable_steps: list[dict[str, Any]] = []
    excluded_manual_edits = 0

    for step in raw_steps or []:
        if not isinstance(step, dict):
            continue
        op = step.get("operation")
        if op == "manual_edit":
            excluded_manual_edits += 1
            continue
        params = copy.deepcopy(step.get("params") or {})
        validate_operation_and_params(str(op or ""), params)
        col = step.get("column")
        if col is not None and not isinstance(col, str):
            raise ValueError("El nombre de columna en la receta debe ser una cadena de texto.")
        portable_steps.append(
            {
                "operation": op,
                "column": col,
                "params": params,
            }
        )

    return portable_steps, excluded_manual_edits


def build_recipe_json(session: dict[str, Any]) -> dict[str, Any]:
    """Export the session's portable applied steps as a JSON recipe (excluding manual_edit)."""
    raw_steps = session.get("applied_steps") or []
    portable_steps, excluded_manual_edits = _extract_portable_steps(raw_steps)
    return {
        "schema_version": "1.1",
        "generator": "Data Prep & Validation Studio",
        "created_at": _utc_now_iso(),
        "source_filename": str(session.get("filename", "dataset")),
        "excluded_manual_edits": excluded_manual_edits,
        "steps": portable_steps,
    }


def prune_cell_states(
    cell_states: dict[str, dict[str, list[int]]],
    surviving_row_ids: set[int],
) -> dict[str, dict[str, list[int]]]:
    """Remove deleted ``__row_id`` entries from ``cell_states`` without shifting surviving IDs."""
    pruned: dict[str, dict[str, list[int]]] = {}
    for col_name, state in (cell_states or {}).items():
        new_san = sorted(
            rid for rid in state.get("sanitized", []) if rid in surviving_row_ids
        )
        new_err = sorted(
            rid for rid in state.get("error", []) if rid in surviving_row_ids
        )
        if new_san or new_err:
            pruned[col_name] = {"sanitized": new_san, "error": new_err}
    return pruned


def _merge_states(
    cell_states: dict[str, dict[str, list[int]]],
    column: str,
    operation: str,
    sanitized: list[int],
    errors: list[int],
) -> None:
    prev = cell_states.get(column) or {"sanitized": [], "error": []}
    sanitized_set = set(prev.get("sanitized", []))
    error_set = set(prev.get("error", []))

    new_san = set(sanitized)
    new_err = set(errors)

    if operation == "validate_column_rule":
        error_set = new_err
        sanitized_set -= error_set
    elif operation == "detect_anomalies":
        error_set |= new_err
        sanitized_set -= new_err
    elif operation in ("parse_numeric_currency", "unify_dates_iso"):
        sanitized_set |= new_san
        error_set = new_err
        sanitized_set -= error_set
    else:
        sanitized_set |= new_san
        error_set -= new_san
        error_set |= new_err
        sanitized_set -= new_err

    cell_states[column] = {
        "sanitized": sorted(sanitized_set),
        "error": sorted(error_set),
    }


def apply_recipe_steps(
    df: pl.DataFrame,
    cell_states: dict[str, dict[str, list[int]]],
    steps: list[dict[str, Any]],
    strict: bool = False,
) -> tuple[pl.DataFrame, dict[str, dict[str, list[int]]], list[dict[str, Any]], list[str]]:
    """Replay portable recipe steps sequentially with allowlist checks and optional strict mode.

    - ``manual_edit`` steps are always rejected/skipped because point edits are not portable.
    - When ``strict=False`` (default), missing columns or incompatible steps emit warnings.
    - When ``strict=True``, the first invalid or failing step raises ``ValueError``.
    """
    current_df = df.clone()
    current_states = copy.deepcopy(cell_states or {})
    applied: list[dict[str, Any]] = []
    warnings: list[str] = []

    def _fail_or_warn(msg: str) -> None:
        if strict:
            raise ValueError(msg)
        warnings.append(msg)

    for step_idx, raw_step in enumerate(steps, start=1):
        if not isinstance(raw_step, dict):
            _fail_or_warn(f"Paso #{step_idx} omitido: estructura inválida.")
            continue

        op = raw_step.get("operation")
        col = raw_step.get("column")
        params = copy.deepcopy(raw_step.get("params") or {})

        if not op or not isinstance(op, str):
            _fail_or_warn(f"Paso #{step_idx} omitido: falta el campo 'operation'.")
            continue

        if op == "manual_edit":
            _fail_or_warn(
                "Paso manual_edit omitido: las ediciones manuales no son portables entre archivos."
            )
            continue

        try:
            validate_operation_and_params(op, params)
        except ValueError as exc:
            _fail_or_warn(f"Paso #{step_idx} ({op}) omitido: {exc}")
            continue

        # 1. Dataset-level deduplication
        if op == "drop_duplicates":
            subset = params.get("subset")
            keep = str(params.get("keep", "first"))
            if subset:
                missing = [c for c in subset if c not in current_df.columns]
                if missing:
                    _fail_or_warn(
                        f"Paso #{step_idx} (drop_duplicates) omitido: columna(s) "
                        f"no encontrada(s) en el esquema actual ({', '.join(missing)})."
                    )
                    continue
            try:
                prev_height = current_df.height
                current_df = drop_duplicates(
                    current_df,
                    subset=subset,
                    keep=keep,
                )
            except ValueError as exc:
                _fail_or_warn(f"Paso #{step_idx} (drop_duplicates) omitido: {exc}")
                continue

            surviving_ids = (
                set(int(x) for x in current_df[ROW_ID_COL].to_list())
                if ROW_ID_COL in current_df.columns
                else set(range(current_df.height))
            )
            current_states = prune_cell_states(current_states, surviving_ids)
            dropped = prev_height - current_df.height
            applied.append(
                {
                    "operation": op,
                    "column": None,
                    "params": params,
                    "affected_count": dropped,
                    "sanitized_count": 0,
                    "error_count": 0,
                    "dropped_rows": dropped,
                    "timestamp": _utc_now_iso(),
                }
            )
            continue

        # 2. Drop single column
        if op == "drop_column":
            if not col or col == ROW_ID_COL or col not in current_df.columns:
                _fail_or_warn(
                    f"Paso #{step_idx} (drop_column) omitido: la columna '{col}' no existe en el esquema actual."
                )
                continue
            current_df = drop_column(current_df, col)
            current_states.pop(col, None)
            applied.append(
                {
                    "operation": op,
                    "column": col,
                    "params": params,
                    "affected_count": current_df.height,
                    "sanitized_count": 0,
                    "error_count": 0,
                    "dropped_rows": 0,
                    "timestamp": _utc_now_iso(),
                }
            )
            continue

        # 3. Column-level operations
        if not col or col == ROW_ID_COL or col not in current_df.columns:
            _fail_or_warn(
                f"Paso #{step_idx} ({op}) omitido: la columna '{col}' no existe en el esquema actual."
            )
            continue

        try:
            if op == "clean_whitespace":
                updated_df, sanitized, errors = clean_whitespace(current_df, col)
            elif op == "strip_hidden_chars":
                updated_df, sanitized, errors = strip_hidden_chars(current_df, col)
            elif op == "standardize_case":
                updated_df, sanitized, errors = standardize_case(
                    current_df,
                    col,
                    mode=str(params.get("mode", "upper")),
                )
            elif op == "remove_diacritics":
                updated_df, sanitized, errors = remove_diacritics(
                    current_df,
                    col,
                    preserve_ñ=bool(params.get("preserve_ñ", False)),
                )
            elif op == "parse_numeric_currency":
                updated_df, sanitized, errors = parse_numeric_currency(
                    current_df,
                    col,
                    target_type=str(params.get("target_type", "float")),
                )
            elif op == "unify_dates_iso":
                updated_df, sanitized, errors = unify_dates_iso(
                    current_df,
                    col,
                    dayfirst=bool(params.get("dayfirst", True)),
                )
            elif op == "apply_fuzzy_mapping":
                updated_df, sanitized, errors = apply_fuzzy_mapping(
                    current_df,
                    col,
                    params["mappings"],
                )
            elif op == "validate_column_rule":
                updated_df, sanitized, errors = validate_column_rule(
                    current_df,
                    col,
                    rule=str(params.get("rule", "")),
                    custom_pattern=params.get("custom_pattern"),
                    fullmatch=bool(params.get("fullmatch", False)),
                )
            elif op == "normalize_fake_nulls":
                updated_df, sanitized, errors = normalize_fake_nulls(
                    current_df,
                    col,
                    extra_tokens=params.get("extra_tokens"),
                    tokens=params.get("tokens"),
                )
            elif op == "impute_nulls":
                updated_df, sanitized, errors = impute_nulls(
                    current_df,
                    col,
                    strategy=str(params.get("strategy", "fixed")),
                    fill_value=params.get("fill_value"),
                )
            elif op == "detect_anomalies":
                updated_df, sanitized, errors = detect_anomalies(
                    current_df,
                    col,
                    rule=str(params.get("rule", "iqr")),
                    params=params,
                )
            else:
                _fail_or_warn(
                    f"Paso #{step_idx} omitido: operación no reconocida '{op}'."
                )
                continue
        except (ValueError, InvalidRegexError) as exc:
            _fail_or_warn(
                f"Paso #{step_idx} ({op}) sobre '{col}' omitido: {exc}"
            )
            continue

        current_df = updated_df
        _merge_states(current_states, col, op, sanitized, errors)
        applied.append(
            {
                "operation": op,
                "column": col,
                "params": params,
                "affected_count": len(sanitized) + len(errors),
                "sanitized_count": len(sanitized),
                "error_count": len(errors),
                "dropped_rows": 0,
                "timestamp": _utc_now_iso(),
            }
        )

    return current_df, current_states, applied, warnings


# ---------------------------------------------------------------------------
# Injection-Free Standalone Python Codegen (Fixed Interpreter + JSON Config)
# ---------------------------------------------------------------------------

_STANDALONE_HEADER = '''#!/usr/bin/env python3
"""Pipeline autonomo de limpieza y transformacion generado por Data Prep & Validation Studio.

Uso:
    python pipeline_limpieza.py <archivo_entrada.csv|xlsx> [archivo_salida.csv|xlsx|parquet]
"""

from __future__ import annotations

from collections import Counter
import csv
from datetime import date, datetime, timedelta
import io
import json
import math
from pathlib import Path
import re
import statistics
import sys
import unicodedata
from typing import Any

from dateutil import parser as dateutil_parser
import polars as pl

'''

_STANDALONE_INTERPRETER = '''

RECIPE: dict[str, Any] = json.loads(RECIPE_JSON)

ROW_ID_COL = "__row_id"
_RESERVED_INTERNAL_COLS = frozenset({"__orig_idx", "__non_nulls", "__row_id"})
_SUPPORTED_CSV_DELIMITERS = (";", ",", "\\t", "|")
_DECIMAL_COMMA_RE = re.compile(r"[0-9],[0-9]{1,2}(?![0-9])", re.ASCII)
_MAX_CONSECUTIVE_EMPTY_ROWS = 500

_INT64_MIN = -(2**63)
_INT64_MAX = (2**63) - 1
_INT_DTYPES = (
    pl.Int8, pl.Int16, pl.Int32, pl.Int64,
    pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
)
_FLOAT_DTYPES = (pl.Float32, pl.Float64)

_MULTISPACE_RE = re.compile(r"\\s+")
_LINE_BREAK_TAB_RE = re.compile(r"[\\r\\n\\t\\u2028\\u2029]+")
_HIDDEN_CHARS_RE = re.compile(
    r"[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\u200b-\\u200f\\u2028\\u2029\\ufeff\\xad]"
)
_SPANISH_CONNECTORS = frozenset({"de", "del", "la", "las", "los", "y", "e", "en"})
_TITLE_TOKEN_RE = re.compile(r"[^\\W_]+(?:['\\u2019][^\\W_]+)*", re.UNICODE)
_ORDINAL_RE = re.compile(
    r"^[0-9]+(?:ra|ro|do|da|er|to|ta|vo|va|mo|ma|st|nd|rd|th)$",
    re.IGNORECASE | re.ASCII,
)

_CURRENCY_PREFIX_RE = re.compile(
    r"^(?:US\\$|CLP|USD|EUR|ARS|MXN|UF|S/|[$€£¥])\\s*", re.IGNORECASE
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\\s*(?:CLP|USD|EUR|ARS|MXN|UF|[$€£¥])$", re.IGNORECASE
)
_US_CURRENCY_RE = re.compile(r"^(?:US\\$|USD\\b)", re.IGNORECASE)
_DOT_THOUSANDS_ONLY_RE = re.compile(r"^[0-9]{1,3}(?:\\.[0-9]{3})+$", re.ASCII)
_COMMA_THOUSANDS_ONLY_RE = re.compile(r"^[0-9]{1,3}(?:,[0-9]{3})+$", re.ASCII)
_DOT_THOUSANDS_COMMA_DEC_RE = re.compile(
    r"^[0-9]{1,3}(?:\\.[0-9]{3})+,[0-9]+$", re.ASCII
)
_COMMA_THOUSANDS_DOT_DEC_RE = re.compile(
    r"^[0-9]{1,3}(?:,[0-9]{3})+\\.[0-9]+$", re.ASCII
)
_PLAIN_NUM_RE = re.compile(r"^[0-9]+(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$", re.ASCII)

_EXCEL_EPOCH = date(1899, 12, 30)
_EXCEL_SERIAL_MIN = 18_000
_EXCEL_SERIAL_MAX = 60_000
_DEFAULT_DT_A = datetime(2001, 1, 1)
_DEFAULT_DT_B = datetime(2002, 2, 2)
_NUMERIC_SERIAL_RE = re.compile(r"^[0-9]+(?:\\.[0-9]+)?$", re.ASCII)
_DATE_SEPARATOR_OR_ALPHA_RE = re.compile(r"[/\\-.\\s]|[a-zA-Z]")
_COMPACT_ISO_DATE_RE = re.compile(
    r"^(?:19|20|21)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])$",
    re.ASCII,
)

_BASE_FAKE_NULLS = frozenset(
    {
        "n/a", "na", "null", "none", "-", "--",
        "sin informacion", "sin información", "s/i", "#n/a", "nan", "",
    }
)

_EXCEL_MAX_ROWS = 1_048_576
_EXCEL_MAX_CELL_CHARS = 32_767
_XML_ILLEGAL_RE = re.compile(r"[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f]")
_FORMULA_TRIGGER_PATTERN = r"^[=@+\\t\\r-]"
_SAFE_NEGATIVE_NUM_PATTERN = (
    r"^-(?:[0-9]+(?:[.,][0-9]+)?|"
    r"[0-9]{1,3}(?:\\.[0-9]{3})+(?:,[0-9]+)?|"
    r"[0-9]{1,3}(?:,[0-9]{3})+(?:\\.[0-9]+)?)$"
)

ALLOWED_OPERATIONS = frozenset(
    {
        "clean_whitespace", "strip_hidden_chars", "standardize_case",
        "remove_diacritics", "parse_numeric_currency", "unify_dates_iso",
        "apply_fuzzy_mapping", "validate_column_rule", "normalize_fake_nulls",
        "impute_nulls", "detect_anomalies", "drop_duplicates", "drop_column",
    }
)


def _configure_csv_field_size_limit() -> None:
    target = min(10 * 1024 * 1024, sys.maxsize)
    try:
        csv.field_size_limit(target)
    except OverflowError:
        csv.field_size_limit(2**31 - 1)


def _detect_encoding(raw_bytes: bytes, preferred: str | None) -> str:
    if preferred:
        try:
            return raw_bytes.decode(preferred)
        except (LookupError, UnicodeDecodeError):
            pass
    if raw_bytes.startswith(b"\\xef\\xbb\\xbf"):
        try:
            return raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    if raw_bytes.startswith(b"\\xff\\xfe\\x00\\x00") or raw_bytes.startswith(b"\\x00\\x00\\xfe\\xff"):
        try:
            return raw_bytes.decode("utf-32")
        except UnicodeDecodeError:
            pass
    if raw_bytes.startswith(b"\\xff\\xfe") or raw_bytes.startswith(b"\\xfe\\xff"):
        try:
            return raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def _strip_quoted(line: str) -> str:
    out: list[str] = []
    in_quotes = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_quotes and i + 1 < len(line) and line[i + 1] == '"':
                i += 2
                continue
            in_quotes = not in_quotes
            out.append(" ")
        elif not in_quotes:
            out.append(ch)
        i += 1
    return "".join(out)


def _detect_delimiter(text: str) -> str:
    all_lines = text.splitlines()
    window = [ln for ln in all_lines[5:26] if ln.strip()]
    if len(window) < 2:
        window = [ln for ln in all_lines[:26] if ln.strip()]
    if not window:
        return ","
    scored: list[tuple[tuple[float, float, float, int], str]] = []
    for delim in _SUPPORTED_CSV_DELIMITERS:
        try:
            rows = list(csv.reader(io.StringIO("\\n".join(window), newline=""), delimiter=delim))
        except csv.Error:
            continue
        widths = [len(r) for r in rows]
        multi = [w for w in widths if w > 1]
        if not multi:
            continue
        modal_w, modal_hits = max(Counter(multi).items(), key=lambda kv: (kv[1], kv[0]))
        total = len(widths)
        modal_cons = modal_hits / total
        raw_d = [max(0, w - 1) for w in widths]
        if delim == ",":
            dec_c = [len(_DECIMAL_COMMA_RE.findall(_strip_quoted(ln))) for ln in window]
            tot_raw = sum(raw_d)
            tot_eff = max(0, tot_raw - sum(dec_c))
            ratio = tot_eff / tot_raw if tot_raw > 0 else 0.0
            eff_d = [max(0, r - d) for r, d in zip(raw_d, dec_c)] if len(rows) == len(window) else [r * ratio for r in raw_d]
            eff_multi = sum(1 for e in eff_d if e > 0) / total
            score = (round(modal_cons * ratio, 6), round(eff_multi, 6), round(float(statistics.median(eff_d)), 6), modal_w)
        else:
            score = (round(modal_cons, 6), round(len(multi) / total, 6), round(float(statistics.median(raw_d)), 6), modal_w)
        scored.append((score, delim))
    if not scored:
        return ","
    best = max(s for s, _ in scored)
    tied = [d for s, d in scored if s == best]
    return tied[0]


def _sanitize_headers(raw_headers: list[Any], target_width: int) -> list[str]:
    padded = list(raw_headers) + [None] * max(0, target_width - len(raw_headers))
    headers: list[str] = []
    seen: set[str] = set()
    counts: dict[str, int] = {}
    for idx, cell in enumerate(padded):
        raw = "" if cell is None else str(cell).strip()
        base = f"col_{idx + 1}" if raw == "" else raw
        if base in _RESERVED_INTERNAL_COLS:
            base = f"{base}_src"
        if base not in seen:
            final_name = base
            counts[base] = 1
        else:
            suffix = counts.get(base, 1) + 1
            while f"{base}_{suffix}" in seen:
                suffix += 1
            final_name = f"{base}_{suffix}"
            counts[base] = suffix
        seen.add(final_name)
        headers.append(final_name)
    return headers


def _is_empty_row(row: list[Any]) -> bool:
    return all(c is None or str(c).strip() == "" for c in row)


def load_dataset(input_path: Path, ingest_cfg: dict[str, Any]) -> pl.DataFrame:
    _configure_csv_field_size_limit()
    ext = input_path.suffix.lower()
    header_row = max(0, int(ingest_cfg.get("header_row") or 0))
    if ext == ".csv":
        raw_bytes = input_path.read_bytes()
        text = _detect_encoding(raw_bytes, ingest_cfg.get("encoding"))
        delimiter = ingest_cfg.get("delimiter") or _detect_delimiter(text)
        all_rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    elif ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(input_path, read_only=True, data_only=True)
        try:
            sheet_name = ingest_cfg.get("sheet_name")
            if sheet_name is not None:
                if sheet_name not in wb.sheetnames:
                    raise ValueError(f"Hoja '{sheet_name}' no encontrada en {input_path.name}.")
                ws = wb[sheet_name]
            else:
                ws = wb[wb.sheetnames[0]]
            ws.reset_dimensions()
            all_rows = []
            empty_streak = 0
            for row_tuple in ws.iter_rows(values_only=True):
                row_list = list(row_tuple)
                if _is_empty_row(row_list):
                    empty_streak += 1
                    if empty_streak > _MAX_CONSECUTIVE_EMPTY_ROWS:
                        break
                else:
                    empty_streak = 0
                all_rows.append(row_list)
        finally:
            wb.close()
    elif ext == ".parquet":
        df = pl.read_parquet(input_path)
        if ROW_ID_COL not in df.columns:
            df = df.with_columns(
                pl.arange(0, df.height, dtype=pl.Int64).alias(ROW_ID_COL)
            ).select([ROW_ID_COL, *df.columns])
        return df
    else:
        raise ValueError(f"Formato no soportado: {ext}")

    if not all_rows or header_row >= len(all_rows):
        return pl.DataFrame()

    raw_header = list(all_rows[header_row])
    data_rows = all_rows[header_row + 1 :]
    while data_rows and _is_empty_row(data_rows[-1]):
        data_rows.pop()

    max_width = max([len(raw_header)] + [len(r) for r in data_rows])
    if max_width == 0:
        return pl.DataFrame()

    headers = _sanitize_headers(raw_header, max_width)
    cols_data: dict[str, list[str | None]] = {h: [] for h in headers}
    for row in data_rows:
        for i, h in enumerate(headers):
            v = row[i] if i < len(row) else None
            if v is None:
                cols_data[h].append(None)
            else:
                s = str(v)
                cols_data[h].append(None if s == "" else s)

    df = pl.DataFrame(cols_data, schema={h: pl.Utf8 for h in headers})
    return df.with_columns(
        pl.arange(0, df.height, dtype=pl.Int64).alias(ROW_ID_COL)
    ).select([ROW_ID_COL, *headers])


def _smart_title_case(text: str) -> str:
    word_idx = 0

    def _rep(m: re.Match[str]) -> str:
        nonlocal word_idx
        lower = m.group(0).lower()
        is_first = word_idx == 0
        word_idx += 1
        if _ORDINAL_RE.match(lower) or lower[0].isdigit():
            return lower
        if not is_first and lower in _SPANISH_CONNECTORS:
            return lower
        return lower[0].upper() + lower[1:]

    return _TITLE_TOKEN_RE.sub(_rep, text)


def parse_single_numeric_value(raw_val: Any) -> tuple[float | None, str | None]:
    if raw_val is None:
        return None, "empty"
    if isinstance(raw_val, bool):
        return None, "boolean_not_numeric"
    if isinstance(raw_val, (int, float)):
        num = float(raw_val)
        return (num, None) if math.isfinite(num) else (None, "non_finite")

    text = str(raw_val).strip()
    if not text:
        return None, "empty"
    if "%" in text:
        return None, "percentage_not_allowed"
    if "_" in text:
        return None, "underscore_not_allowed"

    has_parens = False
    if text.startswith("(") and text.endswith(")"):
        has_parens = True
        text = text[1:-1].strip()

    has_minus = False
    has_plus = False
    if text.startswith("-"):
        if has_parens:
            return None, "ambiguous_double_sign"
        has_minus = True
        text = text[1:].strip()
        if (text.startswith("(") and text.endswith(")")) or text.startswith(("-", "+")):
            return None, "ambiguous_double_sign"
    elif text.startswith("+"):
        if has_parens:
            return None, "ambiguous_double_sign"
        has_plus = True
        text = text[1:].strip()
        if (text.startswith("(") and text.endswith(")")) or text.startswith(("-", "+")):
            return None, "ambiguous_double_sign"

    had_us = bool(_US_CURRENCY_RE.match(text))
    text = _CURRENCY_PREFIX_RE.sub("", text).strip()

    if text.startswith("-"):
        if has_parens or has_minus or has_plus:
            return None, "ambiguous_double_sign"
        has_minus = True
        text = text[1:].strip()
        if (text.startswith("(") and text.endswith(")")) or text.startswith(("-", "+")):
            return None, "ambiguous_double_sign"
    elif text.startswith("+"):
        if has_parens or has_minus or has_plus:
            return None, "ambiguous_double_sign"
        has_plus = True
        text = text[1:].strip()
        if (text.startswith("(") and text.endswith(")")) or text.startswith(("-", "+")):
            return None, "ambiguous_double_sign"

    text = _CURRENCY_SUFFIX_RE.sub("", text).strip()
    if text.endswith("-") and (has_parens or has_minus or has_plus):
        return None, "ambiguous_double_sign"

    text = text.replace("\\u00a0", "").replace("\\u202f", "").replace(" ", "")
    if not text:
        return None, "invalid_format"

    negative = has_parens or has_minus
    has_dot, has_comma = "." in text, "," in text
    normalized: str | None = None

    if has_dot and has_comma:
        if text.rfind(",") > text.rfind("."):
            normalized = text.replace(".", "").replace(",", ".") if _DOT_THOUSANDS_COMMA_DEC_RE.match(text) else None
        else:
            normalized = text.replace(",", "") if _COMMA_THOUSANDS_DOT_DEC_RE.match(text) else None
    elif has_comma:
        if text.count(",") > 1:
            normalized = text.replace(",", "") if _COMMA_THOUSANDS_ONLY_RE.match(text) else None
        else:
            left, right = text.split(",", 1)
            if left.isascii() and right.isascii() and left.isdigit() and right.isdigit():
                normalized = (left + right) if (len(right) == 3 and 1 <= len(left) <= 3 and left != "0") else f"{left}.{right}"
    elif has_dot:
        if text.count(".") > 1:
            normalized = text.replace(".", "") if _DOT_THOUSANDS_ONLY_RE.match(text) else None
        else:
            left, right = text.split(".", 1)
            if not (left.isascii() and right.isascii() and left.isdigit() and right.isdigit()):
                normalized = text if _PLAIN_NUM_RE.match(text) else None
            elif not had_us and len(right) == 3 and 1 <= len(left) <= 3 and left != "0":
                normalized = left + right
            else:
                normalized = text
    elif _PLAIN_NUM_RE.match(text):
        normalized = text

    if normalized is None:
        return None, "invalid_format"
    try:
        val = float(normalized)
    except (ValueError, OverflowError):
        return None, "invalid_format"
    if not math.isfinite(val):
        return None, "non_finite"
    res = -val if negative and val != 0.0 else val
    return (res, None) if math.isfinite(res) else (None, "non_finite")


def _is_plausible_excel_serial(raw_val: Any) -> bool:
    if raw_val is None or isinstance(raw_val, (bool, date, datetime)):
        return False
    if isinstance(raw_val, (int, float)):
        num = float(raw_val)
        return math.isfinite(num) and (_EXCEL_SERIAL_MIN <= num <= _EXCEL_SERIAL_MAX)
    text = str(raw_val).strip()
    if not text or not _NUMERIC_SERIAL_RE.match(text):
        return False
    try:
        num = float(text)
    except (ValueError, OverflowError):
        return False
    return math.isfinite(num) and (_EXCEL_SERIAL_MIN <= num <= _EXCEL_SERIAL_MAX)


def _parse_single_date(raw_val: Any, dayfirst: bool, allow_excel_serial: bool) -> str | None:
    if raw_val is None or isinstance(raw_val, bool):
        return None
    if isinstance(raw_val, datetime):
        return raw_val.date().strftime("%Y-%m-%d") if 1900 <= raw_val.year <= 2175 else None
    if isinstance(raw_val, date):
        return raw_val.strftime("%Y-%m-%d") if 1900 <= raw_val.year <= 2175 else None
    if isinstance(raw_val, float) and not math.isfinite(raw_val):
        return None
    text = str(raw_val).strip()
    if not text:
        return None
    if _NUMERIC_SERIAL_RE.match(text):
        try:
            num = float(text)
        except (ValueError, OverflowError):
            return None
        if not math.isfinite(num):
            return None
        if allow_excel_serial and _EXCEL_SERIAL_MIN <= num <= _EXCEL_SERIAL_MAX:
            return (_EXCEL_EPOCH + timedelta(days=int(num))).strftime("%Y-%m-%d")
        if _COMPACT_ISO_DATE_RE.match(text):
            try:
                return dateutil_parser.parse(text, dayfirst=False, fuzzy=False, default=_DEFAULT_DT_A).strftime("%Y-%m-%d")
            except (ValueError, OverflowError):
                return None
        return None
    if not _DATE_SEPARATOR_OR_ALPHA_RE.search(text):
        return None
    if len(re.findall(r"[0-9]+", text)) < 2:
        return None
    starts_year = bool(re.match(r"^(?:19|20|21)[0-9]{2}[-/.]", text))
    try:
        dt1 = dateutil_parser.parse(text, dayfirst=False if starts_year else dayfirst, yearfirst=starts_year, fuzzy=False, default=_DEFAULT_DT_A)
        dt2 = dateutil_parser.parse(text, dayfirst=False if starts_year else dayfirst, yearfirst=starts_year, fuzzy=False, default=_DEFAULT_DT_B)
    except (ValueError, OverflowError, TypeError):
        return None
    if (dt1.year, dt1.month, dt1.day) != (dt2.year, dt2.month, dt2.day):
        return None
    if not (1900 <= dt1.year <= 2175):
        return None
    return dt1.strftime("%Y-%m-%d")


def _should_allow_excel_serials(values: list[Any], dayfirst: bool) -> bool:
    non_null = 0
    serials = 0
    has_text_date = False
    for val in values:
        if val is None or (isinstance(val, str) and val.strip() == ""):
            continue
        if isinstance(val, float) and not math.isfinite(val):
            continue
        non_null += 1
        if _is_plausible_excel_serial(val):
            serials += 1
        elif not has_text_date:
            if _parse_single_date(val, dayfirst=dayfirst, allow_excel_serial=False) is not None:
                has_text_date = True
    if non_null == 0:
        return False
    return has_text_date or (serials / non_null) >= 0.50


def execute_step(df: pl.DataFrame, step: dict[str, Any]) -> pl.DataFrame:
    op = step.get("operation")
    col = step.get("column")
    params = step.get("params") or {}

    if op not in ALLOWED_OPERATIONS:
        raise ValueError(f"Operacion fuera de allowlist: {op!r}")

    if op == "drop_duplicates":
        subset = params.get("subset")
        keep = str(params.get("keep", "first"))
        if keep not in ("first", "last", "most_complete"):
            raise ValueError(f"keep invalido: {keep!r}")
        target_cols = list(subset) if subset else [c for c in df.columns if c != ROW_ID_COL]
        if df.height == 0 or not target_cols or any(c not in df.columns for c in target_cols):
            return df
        order_col = ROW_ID_COL if ROW_ID_COL in df.columns else "__orig_idx"
        working = df if order_col == ROW_ID_COL else df.with_columns(pl.arange(0, df.height, dtype=pl.Int64).alias(order_col))
        data_cols = [c for c in df.columns if c != ROW_ID_COL]
        has_null_key = pl.any_horizontal([pl.col(c).is_null() for c in target_cols])
        null_rows = working.filter(has_null_key)
        valid_rows = working.filter(~has_null_key)
        if valid_rows.height == 0:
            deduped = valid_rows
        elif keep in ("first", "last"):
            deduped = valid_rows.unique(subset=target_cols, keep=keep, maintain_order=True)
        else:
            exprs = [
                (pl.col(c).is_not_null() & (pl.col(c).cast(pl.Utf8).str.strip_chars() != "")).cast(pl.Int32)
                for c in data_cols
            ]
            deduped = (
                valid_rows.with_columns(pl.sum_horizontal(exprs).alias("__non_nulls"))
                .sort(["__non_nulls", order_col], descending=[True, False])
                .unique(subset=target_cols, keep="first", maintain_order=True)
                .drop("__non_nulls")
            )
        combined = pl.concat([deduped, null_rows], how="vertical").sort(order_col) if null_rows.height > 0 else deduped.sort(order_col)
        return combined if ROW_ID_COL in df.columns else combined.drop(order_col)

    if not col or col == ROW_ID_COL or col not in df.columns:
        return df

    if op == "drop_column":
        return df.drop(col)

    if op in ("clean_whitespace", "strip_hidden_chars", "standardize_case", "remove_diacritics"):
        if df[col].dtype not in (pl.Utf8, pl.String):
            return df
        values = df[col].to_list()
        new_vals: list[str | None] = []
        if op == "clean_whitespace":
            for v in values:
                if v is None:
                    new_vals.append(None)
                else:
                    c = _MULTISPACE_RE.sub(" ", str(v).strip())
                    new_vals.append(c if c != "" else None)
        elif op == "strip_hidden_chars":
            for v in values:
                if v is None:
                    new_vals.append(None)
                else:
                    c = _HIDDEN_CHARS_RE.sub("", _LINE_BREAK_TAB_RE.sub(" ", str(v))).strip()
                    new_vals.append(c if c != "" else None)
        elif op == "standardize_case":
            mode = str(params.get("mode", "upper"))
            for v in values:
                if v is None:
                    new_vals.append(None)
                else:
                    s = str(v)
                    new_vals.append(s.upper() if mode == "upper" else s.lower() if mode == "lower" else _smart_title_case(s))
        else:
            preserve_n = bool(params.get("preserve_\\u00f1", False))
            for v in values:
                if v is None:
                    new_vals.append(None)
                else:
                    nfc = unicodedata.normalize("NFC", str(v))
                    if preserve_n:
                        parts = [
                            ch if ch in ("\\u00f1", "\\u00d1") else "".join(c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn")
                            for ch in nfc
                        ]
                        new_vals.append(unicodedata.normalize("NFC", "".join(parts)))
                    else:
                        nfd = unicodedata.normalize("NFD", nfc)
                        new_vals.append(unicodedata.normalize("NFC", "".join(c for c in nfd if unicodedata.category(c) != "Mn")))
        return df.with_columns(pl.Series(name=col, values=new_vals, dtype=pl.Utf8))

    if op == "parse_numeric_currency":
        target_type = str(params.get("target_type", "float"))
        parsed_num: list[float | int | None] = []
        fallback_str: list[str | None] = []
        has_errors = False
        for v in df[col].to_list():
            if v is None or (isinstance(v, str) and v.strip() == ""):
                parsed_num.append(None)
                fallback_str.append(None)
                continue
            num, _err = parse_single_numeric_value(v)
            if num is None or not math.isfinite(num):
                has_errors = True
                parsed_num.append(None)
                fallback_str.append(str(v))
                continue
            if target_type == "int":
                try:
                    iv = int(round(num))
                except (OverflowError, ValueError):
                    has_errors = True
                    parsed_num.append(None)
                    fallback_str.append(str(v))
                    continue
                if not (_INT64_MIN <= iv <= _INT64_MAX):
                    has_errors = True
                    parsed_num.append(None)
                    fallback_str.append(str(v))
                    continue
                parsed_num.append(iv)
                fallback_str.append(str(iv))
            else:
                fv = float(num)
                parsed_num.append(fv)
                fallback_str.append(str(fv))
        if not has_errors:
            dtype = pl.Int64 if target_type == "int" else pl.Float64
            return df.with_columns(pl.Series(name=col, values=parsed_num, dtype=dtype))
        return df.with_columns(pl.Series(name=col, values=fallback_str, dtype=pl.Utf8))

    if op == "unify_dates_iso":
        dayfirst = bool(params.get("dayfirst", True))
        values = df[col].to_list()
        allow_serial = _should_allow_excel_serials(values, dayfirst=dayfirst)
        out_vals: list[str | None] = []
        for v in values:
            if v is None or (isinstance(v, str) and v.strip() == ""):
                out_vals.append(None)
                continue
            iso = _parse_single_date(v, dayfirst=dayfirst, allow_excel_serial=allow_serial)
            out_vals.append(iso if iso is not None else str(v))
        return df.with_columns(pl.Series(name=col, values=out_vals, dtype=pl.Utf8))

    if op == "apply_fuzzy_mapping":
        mappings = params.get("mappings") or {}
        if not isinstance(mappings, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in mappings.items()):
            raise ValueError("mappings debe ser dict[str, str]")
        out_vals = [None if v is None else mappings.get(str(v), str(v)) for v in df[col].to_list()]
        return df.with_columns(pl.Series(name=col, values=out_vals, dtype=pl.Utf8))

    if op == "normalize_fake_nulls":
        tokens = params.get("tokens")
        extra_tokens = params.get("extra_tokens")
        token_set = {str(t).strip().lower() for t in tokens} if tokens is not None else set(_BASE_FAKE_NULLS)
        for tok in extra_tokens or []:
            t = str(tok).strip().lower()
            if t:
                token_set.add(t)
        dtype = df[col].dtype
        out_any: list[Any] = []
        for v in df[col].to_list():
            if v is None or (isinstance(v, float) and math.isnan(v)):
                out_any.append(None)
            elif str(v).strip().lower() in token_set:
                out_any.append(None)
            else:
                out_any.append(v)
        return df.with_columns(pl.Series(name=col, values=out_any, dtype=dtype))

    if op == "impute_nulls":
        strategy = str(params.get("strategy", "fixed"))
        fill_value = params.get("fill_value")
        dtype = df[col].dtype
        values = df[col].to_list()
        if not any(v is None or (isinstance(v, float) and math.isnan(v)) for v in values):
            return df
        if strategy == "ffill":
            return df.with_columns(pl.col(col).fill_null(strategy="forward"))
        if strategy == "fixed":
            if fill_value is None or str(fill_value) == "":
                raise ValueError("fill_value es obligatorio para strategy='fixed'")
            raw_fill = str(fill_value).strip()
            if dtype in _INT_DTYPES:
                rep: Any = int(raw_fill)
            elif dtype in _FLOAT_DTYPES:
                rep = float(raw_fill)
                if not math.isfinite(rep):
                    raise ValueError("Valor flotante no finito")
            else:
                rep = str(fill_value)
        elif strategy in ("mean", "median"):
            nums = []
            for v in values:
                if v is None or isinstance(v, bool):
                    continue
                parsed, _err = parse_single_numeric_value(v)
                if parsed is not None and math.isfinite(parsed):
                    nums.append(float(parsed))
            if not nums:
                return df
            s = pl.Series(values=nums, dtype=pl.Float64)
            stat = round(float(s.mean() if strategy == "mean" else s.median()), 2)
            rep = int(round(stat)) if dtype in _INT_DTYPES else float(stat) if dtype in _FLOAT_DTYPES else str(stat)
        elif strategy == "mode":
            non_nulls = [
                v for v in values
                if v is not None and not (isinstance(v, float) and math.isnan(v)) and not (isinstance(v, str) and v.strip() == "")
            ]
            if not non_nulls:
                return df
            rep = Counter(non_nulls).most_common(1)[0][0]
        else:
            raise ValueError(f"Estrategia invalida: {strategy!r}")
        out_any = [rep if (v is None or (isinstance(v, float) and math.isnan(v))) else v for v in values]
        return df.with_columns(pl.Series(name=col, values=out_any, dtype=dtype))

    # validate_column_rule / detect_anomalies: non-destructive checks
    return df


def _sanitize_csv_formulas(df: pl.DataFrame) -> pl.DataFrame:
    exprs: list[pl.Expr] = []
    for col_name, dtype in df.schema.items():
        if dtype in (pl.Utf8, pl.String):
            c = pl.col(col_name)
            needs_escape = (
                c.str.contains(_FORMULA_TRIGGER_PATTERN)
                & ~c.str.contains(_SAFE_NEGATIVE_NUM_PATTERN)
            ).fill_null(False)
            exprs.append(
                pl.when(needs_escape).then(pl.concat_str([pl.lit("'"), c])).otherwise(c).alias(col_name)
            )
    return df.with_columns(exprs) if exprs else df


def export_dataset(df: pl.DataFrame, output_path: Path) -> None:
    clean_df = df.drop(ROW_ID_COL) if ROW_ID_COL in df.columns else df
    ext = output_path.suffix.lower()
    if ext == ".parquet":
        clean_df.write_parquet(output_path)
    elif ext == ".xlsx":
        import openpyxl

        if clean_df.height + 1 > _EXCEL_MAX_ROWS:
            raise ValueError("Dataset excede el limite maximo de Excel (1,048,576 filas).")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        for c_idx, h in enumerate(clean_df.columns, start=1):
            sh = _XML_ILLEGAL_RE.sub("", str(h))[:_EXCEL_MAX_CELL_CHARS]
            cell = ws.cell(row=1, column=c_idx)
            cell.value = sh
            if sh.startswith("="):
                cell.data_type = "s"
                cell.number_format = "@"
        for r_idx, row in enumerate(clean_df.iter_rows(), start=2):
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                if isinstance(val, float) and not math.isfinite(val):
                    cell.value = None
                elif isinstance(val, str):
                    sv = _XML_ILLEGAL_RE.sub("", val)[:_EXCEL_MAX_CELL_CHARS]
                    cell.value = sv
                    if sv.startswith("="):
                        cell.data_type = "s"
                        cell.number_format = "@"
                else:
                    cell.value = val
        wb.save(output_path)
    else:
        safe_df = _sanitize_csv_formulas(clean_df)
        buf = io.BytesIO()
        buf.write(b"\\xef\\xbb\\xbf")
        safe_df.write_csv(buf, separator=",")
        output_path.write_bytes(buf.getvalue())


def run_pipeline(input_path: Path, output_path: Path) -> pl.DataFrame:
    df = load_dataset(input_path, RECIPE.get("ingest") or {})
    for step in RECIPE.get("steps") or []:
        df = execute_step(df, step)
    export_dataset(df, output_path)
    return df.drop(ROW_ID_COL) if ROW_ID_COL in df.columns else df


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python pipeline_limpieza.py <entrada.csv|xlsx> [salida.csv|xlsx|parquet]")
        sys.exit(1)
    in_path = Path(sys.argv[1])
    if not in_path.is_file():
        print(f"Error: archivo no encontrado: {in_path}")
        sys.exit(1)
    out_path = Path(sys.argv[2]) if len(sys.argv) >= 3 else in_path.with_name(f"{in_path.stem}_clean.csv")
    df = run_pipeline(in_path, out_path)
    print(f"OK: {df.height} filas x {df.width} columnas exportadas a {out_path}")


if __name__ == "__main__":
    main()
'''


def _serialize_safe_recipe_literal(recipe_payload: dict[str, Any]) -> str:
    """Serialize ``recipe_payload`` as a JSON string that can NEVER break a ``r'''...'''`` literal.

    Replaces every single quote ``'`` with valid RFC 8259 JSON unicode escape ``\\u0027`` so the
    embedded payload contains zero single quotes (making ``'''`` breakout syntactically impossible)
    while ``json.loads`` decodes back to the exact original values.
    """
    raw_json = json.dumps(recipe_payload, ensure_ascii=False, indent=2)
    safe_json = raw_json.replace("'", "\\u0027")
    return f"RECIPE_JSON = r'''\n{safe_json}\n'''"


def generate_standalone_python(session: dict[str, Any]) -> str:
    """Generate a self-contained, injection-free CLI Python cleaning script from JSON config."""
    raw_steps: list[dict[str, Any]] = session.get("applied_steps") or []
    portable_steps, excluded_manual_edits = _extract_portable_steps(raw_steps)

    recipe_payload: dict[str, Any] = {
        "schema_version": "1.1",
        "source_filename": str(session.get("filename", "dataset")),
        "excluded_manual_edits": excluded_manual_edits,
        "ingest": {
            "encoding": session.get("encoding"),
            "delimiter": session.get("delimiter"),
            "sheet_name": session.get("sheet_name"),
            "header_row": int(session.get("header_row") or 0),
        },
        "steps": portable_steps,
    }

    recipe_literal = _serialize_safe_recipe_literal(recipe_payload)
    return f"{_STANDALONE_HEADER}{recipe_literal}{_STANDALONE_INTERPRETER}"

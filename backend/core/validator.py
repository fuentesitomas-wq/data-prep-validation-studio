"""Module 3 — Date unification, fuzzy category grouping, and Pandera/RegEx validation."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import math
import re
import unicodedata
from typing import Any

from dateutil import parser as dateutil_parser
import pandas as pd
import pandera as pa
import polars as pl
from rapidfuzz import fuzz

from core.ingestor import ROW_ID_COL

TransformResult = tuple[pl.DataFrame, list[int], list[int]]

MAX_REGEX_PATTERN_LENGTH = 500
MAX_FUZZY_UNIQUES = 2000

_EXCEL_EPOCH = date(1899, 12, 30)
_EXCEL_SERIAL_MIN = 18_000
_EXCEL_SERIAL_MAX = 60_000
_DEFAULT_DT_A = datetime(2001, 1, 1)
_DEFAULT_DT_B = datetime(2002, 2, 2)

_NUMERIC_SERIAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$", re.ASCII)
_DATE_SEPARATOR_OR_ALPHA_RE = re.compile(r"[/\-.\s]|[a-zA-Z]")
_COMPACT_ISO_DATE_RE = re.compile(
    r"^(?:19|20|21)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])$",
    re.ASCII,
)
_NUMERIC_TOKENS_RE = re.compile(r"[0-9]+", re.ASCII)

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$", re.ASCII)
_RUT_FORMAT_RE = re.compile(
    r"^(?:[0-9]{1,3}(?:\.[0-9]{3}){2}|[0-9]{7,8})-[0-9kK]$",
    re.ASCII,
)
_PHONE_RE = re.compile(r"^\+?[0-9\s\-\(\)]{7,18}$", re.ASCII)
_POSTAL_CODE_RE = re.compile(r"^[A-Za-z0-9\s\-]{3,10}$", re.ASCII)

# Common LATAM/Chile abbreviations expanded during fuzzy comparison
_FUZZY_ABBREVIATIONS: dict[str, str] = {
    "stgo": "santiago",
    "sgo": "santiago",
    "valpo": "valparaiso",
    "conce": "concepcion",
    "antofa": "antofagasta",
    "vina": "vina del mar",
    "rm": "region metropolitana",
    "ltda": "limitada",
    "av": "avenida",
    "avda": "avenida",
    "dept": "departamento",
    "depto": "departamento",
}


class InvalidRegexError(ValueError):
    """Raised when a user-supplied custom regex pattern cannot be compiled or is rejected."""


def _validate_column(df: pl.DataFrame, col: str) -> None:
    if col == ROW_ID_COL:
        raise ValueError(f"La columna interna '{ROW_ID_COL}' no puede ser modificada.")
    if col not in df.columns:
        raise ValueError(f"La columna '{col}' no existe en el dataset.")


def _get_row_ids(df: pl.DataFrame) -> list[int]:
    if ROW_ID_COL in df.columns:
        return [int(rid) for rid in df[ROW_ID_COL].to_list()]
    return list(range(df.height))


def _is_plausible_excel_serial(raw_val: Any) -> bool:
    """Return True if ``raw_val`` is a numeric value inside the plausible Excel serial window."""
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


def _parse_single_date(
    raw_val: Any,
    dayfirst: bool = True,
    allow_excel_serial: bool = True,
) -> str | None:
    """Parse mixed date text or plausible Excel serial number into ISO YYYY-MM-DD."""
    if raw_val is None or isinstance(raw_val, bool):
        return None
    if isinstance(raw_val, datetime):
        if 1900 <= raw_val.year <= 2175:
            return raw_val.date().strftime("%Y-%m-%d")
        return None
    if isinstance(raw_val, date):
        if 1900 <= raw_val.year <= 2175:
            return raw_val.strftime("%Y-%m-%d")
        return None

    if isinstance(raw_val, float) and not math.isfinite(raw_val):
        return None

    text = str(raw_val).strip()
    if not text:
        return None

    # 1. Pure numeric value: plausible Excel serial (18000..60000, optional decimal fraction)
    #    or strict 8-digit compact ISO YYYYMMDD.
    if _NUMERIC_SERIAL_RE.match(text):
        try:
            num = float(text)
        except (ValueError, OverflowError):
            return None
        if not math.isfinite(num):
            return None

        if allow_excel_serial and _EXCEL_SERIAL_MIN <= num <= _EXCEL_SERIAL_MAX:
            serial = int(num)
            converted = _EXCEL_EPOCH + timedelta(days=serial)
            return converted.strftime("%Y-%m-%d")

        if _COMPACT_ISO_DATE_RE.match(text):
            try:
                dt = dateutil_parser.parse(
                    text,
                    dayfirst=False,
                    fuzzy=False,
                    default=_DEFAULT_DT_A,
                )
                return dt.strftime("%Y-%m-%d")
            except (ValueError, OverflowError):
                return None
        return None

    # Reject pure numbers/punctuation with no date structure
    if not _DATE_SEPARATOR_OR_ALPHA_RE.search(text):
        return None

    # Prevent dateutil from guessing bare tokens
    digit_groups = re.findall(r"[0-9]+", text)
    if len(digit_groups) < 2:
        return None

    # Use explicit yearfirst when text starts with a 4-digit year (e.g. 2026/11/24 or 2026-11-24)
    starts_with_year = bool(re.match(r"^(?:19|20|21)[0-9]{2}[-/.]", text))

    # Deterministic partial-date guard: parse with two distinct default dates
    try:
        dt1 = dateutil_parser.parse(
            text,
            dayfirst=False if starts_with_year else dayfirst,
            yearfirst=starts_with_year,
            fuzzy=False,
            default=_DEFAULT_DT_A,
        )
        dt2 = dateutil_parser.parse(
            text,
            dayfirst=False if starts_with_year else dayfirst,
            yearfirst=starts_with_year,
            fuzzy=False,
            default=_DEFAULT_DT_B,
        )
    except (ValueError, OverflowError, TypeError):
        return None

    if (dt1.year, dt1.month, dt1.day) != (dt2.year, dt2.month, dt2.day):
        return None

    if not (1900 <= dt1.year <= 2175):
        return None

    return dt1.strftime("%Y-%m-%d")


def should_allow_excel_serials(values: list[Any], dayfirst: bool = True) -> bool:
    """Column-level guard determining whether numeric values may be interpreted as Excel serials.

    Allows Excel serial interpretation only if the column also contains at least one valid
    textual date OR at least 50% of non-null values fall inside ``[18000, 60000]``.
    """
    non_null_count = 0
    serial_candidates = 0
    has_textual_date = False

    for val in values:
        if val is None or (isinstance(val, str) and val.strip() == ""):
            continue
        if isinstance(val, float) and not math.isfinite(val):
            continue
        non_null_count += 1
        if _is_plausible_excel_serial(val):
            serial_candidates += 1
        elif not has_textual_date:
            if _parse_single_date(val, dayfirst=dayfirst, allow_excel_serial=False) is not None:
                has_textual_date = True

    if non_null_count == 0:
        return False
    if has_textual_date:
        return True
    return (serial_candidates / non_null_count) >= 0.50


def unify_dates_iso(
    df: pl.DataFrame,
    col: str,
    dayfirst: bool = True,
) -> TransformResult:
    """Normalize mixed text dates and guarded Excel numeric serials into ISO YYYY-MM-DD."""
    _validate_column(df, col)
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    allow_excel_serial = should_allow_excel_serials(values, dayfirst=dayfirst)

    new_values: list[str | None] = []
    sanitized: list[int] = []
    errors: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None or (isinstance(val, str) and val.strip() == ""):
            new_values.append(None)
            continue

        orig_str = str(val)
        iso_date = _parse_single_date(
            val,
            dayfirst=dayfirst,
            allow_excel_serial=allow_excel_serial,
        )
        if iso_date is None:
            errors.append(row_id)
            new_values.append(orig_str)
            continue

        new_values.append(iso_date)
        if iso_date != orig_str:
            sanitized.append(row_id)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, errors


def _normalize_for_fuzzy(text: str) -> str:
    """Strip accents, lowercase, remove minor punctuation, and expand common abbreviations."""
    nfd = unicodedata.normalize("NFD", text)
    ascii_like = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", ascii_like.lower())
    tokens = [t for t in cleaned.split() if t]
    expanded = [_FUZZY_ABBREVIATIONS.get(tok, tok) for tok in tokens]
    return " ".join(expanded)


def _differ_only_by_single_letter_suffix(norm_a: str, norm_b: str) -> bool:
    """Return True if two normalized strings share the same prefix and differ only in a 1-letter final token."""
    tokens_a = norm_a.split()
    tokens_b = norm_b.split()
    if len(tokens_a) < 2 or len(tokens_a) != len(tokens_b):
        return False
    if tokens_a[:-1] != tokens_b[:-1]:
        return False
    last_a, last_b = tokens_a[-1], tokens_b[-1]
    return (
        len(last_a) == 1
        and len(last_b) == 1
        and last_a.isalpha()
        and last_b.isalpha()
        and last_a != last_b
    )


def detect_fuzzy_groups(
    df: pl.DataFrame,
    col: str,
    threshold: int = 82,
) -> list[dict[str, Any]]:
    """Cluster typographic/orthographic variants safely with token_sort_ratio and ID guards."""
    _validate_column(df, col)

    raw_values = df[col].to_list()
    counts: Counter[str] = Counter()
    for val in raw_values:
        if val is None:
            continue
        text = str(val)
        if text.strip() == "":
            continue
        counts[text] += 1

    if len(counts) > MAX_FUZZY_UNIQUES:
        raise ValueError(
            f"La columna '{col}' tiene {len(counts)} valores únicos no nulos "
            f"(máximo permitido: {MAX_FUZZY_UNIQUES}). Cardinalidad demasiado alta "
            "para agrupación difusa."
        )

    if len(counts) < 2:
        return []

    # Sort descending by frequency, then alphabetically for determinism
    sorted_items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    normalized_keys = {val: _normalize_for_fuzzy(val) for val, _ in sorted_items}
    numeric_tokens = {
        val: _NUMERIC_TOKENS_RE.findall(norm)
        for val, norm in normalized_keys.items()
    }

    # Each cluster holds [representative_value, [(value, count), ...]]
    clusters: list[tuple[str, list[tuple[str, int]]]] = []

    for val, cnt in sorted_items:
        norm_val = normalized_keys[val]
        if not norm_val:
            continue
        val_nums = numeric_tokens[val]

        matched_cluster_idx: int | None = None
        best_score = -1.0

        for c_idx, (rep_val, _) in enumerate(clusters):
            rep_norm = normalized_keys[rep_val]
            if norm_val == rep_norm:
                matched_cluster_idx = c_idx
                best_score = 100.0
                break

            # Guard 1: Never merge values with different numeric token sequences
            if val_nums != numeric_tokens[rep_val]:
                continue

            # Guard 2: Never merge values differing only in a single-letter trailing identifier
            if _differ_only_by_single_letter_suffix(norm_val, rep_norm):
                continue

            score = float(fuzz.token_sort_ratio(norm_val, rep_norm))
            if score >= threshold and score > best_score:
                best_score = score
                matched_cluster_idx = c_idx

        if matched_cluster_idx is not None:
            clusters[matched_cluster_idx][1].append((val, cnt))
        else:
            clusters.append((val, [(val, cnt)]))

    groups: list[dict[str, Any]] = []
    for _, members in clusters:
        if len(members) < 2:
            continue
        members_sorted = sorted(members, key=lambda kv: (-kv[1], kv[0]))
        canonical = members_sorted[0][0]
        variants = [{"value": v, "count": c} for v, c in members_sorted]
        total_affected = sum(c for _, c in members_sorted[1:])
        groups.append(
            {
                "canonical": canonical,
                "variants": variants,
                "total_affected": total_affected,
            }
        )

    groups.sort(key=lambda g: (-g["total_affected"], g["canonical"]))
    return groups


def apply_fuzzy_mapping(
    df: pl.DataFrame,
    col: str,
    mappings: dict[str, str],
) -> TransformResult:
    """Replace variant strings in ``col`` using an explicit ``{variant: canonical}`` mapping."""
    _validate_column(df, col)
    if not isinstance(mappings, dict):
        raise ValueError("El parámetro 'mappings' debe ser un diccionario {variante: canonico}.")

    for key, val in mappings.items():
        if not isinstance(key, str) or not isinstance(val, str):
            raise ValueError(
                "Todas las claves y valores de 'mappings' deben ser cadenas de texto (str)."
            )

    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    new_values: list[str | None] = []
    sanitized: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None:
            new_values.append(None)
            continue
        original = str(val)
        replacement = mappings.get(original, original)
        if replacement != original:
            sanitized.append(row_id)
        new_values.append(replacement)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, []


def _is_valid_rut_cl(value: str) -> bool:
    """Validate Chilean RUT format (strict ASCII digits) and exact Modulo 11 verification digit."""
    text = value.strip()
    if not text.isascii() or not _RUT_FORMAT_RE.match(text):
        return False

    body_str, dv_given = text.split("-", 1)
    digits = body_str.replace(".", "")
    if not (digits.isascii() and digits.isdigit()):
        return False

    dv_given = dv_given.upper()
    total = 0
    factor = 2
    for ch in reversed(digits):
        total += int(ch) * factor
        factor = 2 if factor == 7 else factor + 1

    remainder = 11 - (total % 11)
    if remainder == 11:
        dv_expected = "0"
    elif remainder == 10:
        dv_expected = "K"
    else:
        dv_expected = str(remainder)

    return dv_given == dv_expected


def _is_valid_phone(value: str) -> bool:
    text = value.strip()
    if not text.isascii() or not _PHONE_RE.match(text):
        return False
    digit_count = sum(1 for ch in text if ch.isascii() and ch.isdigit())
    return 7 <= digit_count <= 15


def _build_effective_custom_pattern(
    custom_pattern: str | None,
    fullmatch: bool = False,
) -> str:
    if custom_pattern is None or not str(custom_pattern).strip():
        raise InvalidRegexError("Debe proporcionar un patrón RegEx personalizado.")
    pattern_str = str(custom_pattern)
    if len(pattern_str) > MAX_REGEX_PATTERN_LENGTH:
        raise InvalidRegexError(
            f"El patrón RegEx excede el máximo permitido de {MAX_REGEX_PATTERN_LENGTH} caracteres."
        )
    return f"^(?:{pattern_str})$" if fullmatch else pattern_str


def validate_single_value(
    value: Any,
    rule: str,
    custom_pattern: str | None = None,
    fullmatch: bool = False,
) -> bool:
    """Validate a single non-null value against a supported validation rule."""
    if value is None:
        return True
    text = str(value).strip()
    if text == "":
        return True

    if rule == "email":
        return bool(_EMAIL_RE.match(text))
    if rule == "rut_cl":
        return _is_valid_rut_cl(text)
    if rule == "phone":
        return _is_valid_phone(text)
    if rule == "postal_code":
        return bool(_POSTAL_CODE_RE.match(text))
    if rule == "custom_regex":
        effective_pattern = _build_effective_custom_pattern(
            custom_pattern,
            fullmatch=fullmatch,
        )
        try:
            res = (
                pl.DataFrame({"_v": [str(value)]})
                .select(pl.col("_v").cast(pl.Utf8).str.contains(effective_pattern))
                .item()
            )
        except pl.exceptions.ComputeError as exc:
            raise InvalidRegexError(
                "Patrón RegEx inválido o no soportado por el motor de tiempo lineal."
            ) from exc
        return bool(res)

    raise ValueError(
        f"Regla de validación no soportada: '{rule}'. "
        "Use 'email', 'rut_cl', 'phone', 'postal_code' o 'custom_regex'."
    )


def validate_column_rule(
    df: pl.DataFrame,
    col: str,
    rule: str,
    custom_pattern: str | None = None,
    fullmatch: bool = False,
) -> TransformResult:
    """Validate non-null values in ``col`` and return failing row indices.

    Uses Polars' linear-time Rust regex engine for ``custom_regex`` to prevent ReDoS.
    """
    _validate_column(df, col)
    row_ids = _get_row_ids(df)

    if rule == "custom_regex":
        effective_pattern = _build_effective_custom_pattern(
            custom_pattern,
            fullmatch=fullmatch,
        )
        try:
            matches_df = df.select(
                pl.col(col).cast(pl.Utf8).str.contains(effective_pattern)
            )
        except pl.exceptions.ComputeError as exc:
            raise InvalidRegexError(
                "Patrón RegEx inválido o no soportado por el motor de tiempo lineal."
            ) from exc

        raw_values = df[col].to_list()
        match_flags = matches_df.to_series(0).to_list()
        error_indices: list[int] = []
        for row_id, val, matched in zip(row_ids, raw_values, match_flags):
            if val is None or (isinstance(val, str) and val.strip() == ""):
                continue
            if matched is not True:
                error_indices.append(row_id)
        return df, [], error_indices

    if rule == "email":
        check = pa.Check(
            lambda s: s.map(lambda v: bool(_EMAIL_RE.match(v))),
            name="valid_email",
        )
    elif rule == "rut_cl":
        check = pa.Check(
            lambda s: s.map(_is_valid_rut_cl),
            name="valid_rut_cl_mod11",
        )
    elif rule == "phone":
        check = pa.Check(
            lambda s: s.map(_is_valid_phone),
            name="valid_phone",
        )
    elif rule == "postal_code":
        check = pa.Check(
            lambda s: s.map(lambda v: bool(_POSTAL_CODE_RE.match(v))),
            name="valid_postal_code",
        )
    else:
        raise ValueError(
            f"Regla de validación no soportada: '{rule}'. "
            "Use 'email', 'rut_cl', 'phone', 'postal_code' o 'custom_regex'."
        )

    # Extract non-null / non-empty rows preserving stable __row_id identifiers
    raw_values = df[col].to_list()
    indices: list[int] = []
    non_null_texts: list[str] = []
    for row_id, val in zip(row_ids, raw_values):
        if val is None:
            continue
        text = str(val).strip()
        if text == "":
            continue
        indices.append(row_id)
        non_null_texts.append(text)

    if not non_null_texts:
        return df, [], []

    series = pd.Series(non_null_texts, index=indices, name=col, dtype="object")
    schema = pa.SeriesSchema(
        dtype=object,
        checks=[check],
        nullable=False,
        coerce=False,
    )

    error_indices = []
    try:
        schema.validate(series, lazy=True)
    except pa.errors.SchemaErrors as exc:
        if exc.failure_cases is not None and "index" in exc.failure_cases.columns:
            raw_failed = exc.failure_cases["index"].dropna().tolist()
            error_indices = sorted({int(i) for i in raw_failed})
    except pa.errors.SchemaError as exc:
        if exc.failure_cases is not None and "index" in exc.failure_cases.columns:
            raw_failed = exc.failure_cases["index"].dropna().tolist()
            error_indices = sorted({int(i) for i in raw_failed})

    return df, [], error_indices

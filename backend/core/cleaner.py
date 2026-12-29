"""Module 2 — Structural cleaning and sanitization engine (pure Polars functions)."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import polars as pl

from core.ingestor import ROW_ID_COL

TransformResult = tuple[pl.DataFrame, list[int], list[int]]

_INT64_MIN = -(2**63)
_INT64_MAX = (2**63) - 1

_MULTISPACE_RE = re.compile(r"\s+")
_LINE_BREAK_TAB_RE = re.compile(r"[\r\n\t\u2028\u2029]+")
_HIDDEN_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028\u2029\ufeff\xad]"
)

_SPANISH_CONNECTORS: frozenset[str] = frozenset(
    {"de", "del", "la", "las", "los", "y", "e", "en"}
)
_TITLE_TOKEN_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_ORDINAL_RE = re.compile(
    r"^[0-9]+(?:ra|ro|do|da|er|to|ta|vo|va|mo|ma|st|nd|rd|th)$",
    re.IGNORECASE | re.ASCII,
)

_CURRENCY_PREFIX_RE = re.compile(
    r"^(?:US\$|CLP|USD|EUR|ARS|MXN|UF|S/|[$€£¥])\s*",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\s*(?:CLP|USD|EUR|ARS|MXN|UF|[$€£¥])$",
    re.IGNORECASE,
)
_US_CURRENCY_RE = re.compile(r"^(?:US\$|USD\b)", re.IGNORECASE)

_DOT_THOUSANDS_ONLY_RE = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{3})+$", re.ASCII)
_COMMA_THOUSANDS_ONLY_RE = re.compile(r"^[0-9]{1,3}(?:,[0-9]{3})+$", re.ASCII)
_DOT_THOUSANDS_COMMA_DEC_RE = re.compile(
    r"^[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+$",
    re.ASCII,
)
_COMMA_THOUSANDS_DOT_DEC_RE = re.compile(
    r"^[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+$",
    re.ASCII,
)
_PLAIN_NUM_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$", re.ASCII)
_STRICT_PLAIN_EQUIV_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$", re.ASCII)


def _validate_column(df: pl.DataFrame, col: str) -> None:
    if col == ROW_ID_COL:
        raise ValueError(f"La columna interna '{ROW_ID_COL}' no puede ser modificada.")
    if col not in df.columns:
        raise ValueError(f"La columna '{col}' no existe en el dataset.")


def _get_row_ids(df: pl.DataFrame) -> list[int]:
    if ROW_ID_COL in df.columns:
        return [int(rid) for rid in df[ROW_ID_COL].to_list()]
    return list(range(df.height))


def _validate_string_column(df: pl.DataFrame, col: str) -> None:
    _validate_column(df, col)
    if df[col].dtype not in (pl.Utf8, pl.String):
        raise ValueError(
            "Esta operación de texto solo aplica a columnas de tipo texto (String)."
        )


def _smart_title_case(text: str) -> str:
    """Title-case text while preserving apostrophes, ordinals, and Spanish connectors."""
    word_idx = 0

    def _replace_word(match: re.Match[str]) -> str:
        nonlocal word_idx
        token = match.group(0)
        lower = token.lower()
        is_first = word_idx == 0
        word_idx += 1

        if _ORDINAL_RE.match(lower) or lower[0].isdigit():
            return lower
        if not is_first and lower in _SPANISH_CONNECTORS:
            return lower
        return lower[0].upper() + lower[1:]

    return _TITLE_TOKEN_RE.sub(_replace_word, text)


def clean_whitespace(df: pl.DataFrame, col: str) -> TransformResult:
    """Trim leading/trailing spaces and collapse internal whitespace runs to a single space."""
    _validate_string_column(df, col)
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    new_values: list[str | None] = []
    sanitized: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None:
            new_values.append(None)
            continue
        original = str(val)
        cleaned = _MULTISPACE_RE.sub(" ", original.strip())
        if cleaned != original:
            sanitized.append(row_id)
        new_values.append(cleaned if cleaned != "" else None)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, []


def strip_hidden_chars(df: pl.DataFrame, col: str) -> TransformResult:
    """Remove control/invisible Unicode characters and normalize line breaks/tabs to spaces."""
    _validate_string_column(df, col)
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    new_values: list[str | None] = []
    sanitized: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None:
            new_values.append(None)
            continue
        original = str(val)
        cleaned = _LINE_BREAK_TAB_RE.sub(" ", original)
        cleaned = _HIDDEN_CHARS_RE.sub("", cleaned).strip()
        if cleaned != original:
            sanitized.append(row_id)
        new_values.append(cleaned if cleaned != "" else None)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, []


def standardize_case(df: pl.DataFrame, col: str, mode: str) -> TransformResult:
    """Standardize string casing using mode in {'upper', 'lower', 'title'}."""
    _validate_string_column(df, col)
    if mode not in ("upper", "lower", "title"):
        raise ValueError(
            f"Modo de capitalización inválido '{mode}'. Use 'upper', 'lower' o 'title'."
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
        if mode == "upper":
            cleaned = original.upper()
        elif mode == "lower":
            cleaned = original.lower()
        else:
            cleaned = _smart_title_case(original)

        if cleaned != original:
            sanitized.append(row_id)
        new_values.append(cleaned)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, []


def remove_diacritics(
    df: pl.DataFrame,
    col: str,
    preserve_ñ: bool = False,
) -> TransformResult:
    """Remove combining diacritical marks (NFD + Mn filter + NFC) without deforming symbols."""
    _validate_string_column(df, col)
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    new_values: list[str | None] = []
    sanitized: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None:
            new_values.append(None)
            continue
        original = str(val)
        nfc = unicodedata.normalize("NFC", original)
        if preserve_ñ:
            parts: list[str] = []
            for ch in nfc:
                if ch in ("ñ", "Ñ"):
                    parts.append(ch)
                else:
                    decomposed = unicodedata.normalize("NFD", ch)
                    parts.append(
                        "".join(
                            c for c in decomposed if unicodedata.category(c) != "Mn"
                        )
                    )
            cleaned = unicodedata.normalize("NFC", "".join(parts))
        else:
            decomposed = unicodedata.normalize("NFD", nfc)
            stripped = "".join(
                ch for ch in decomposed if unicodedata.category(ch) != "Mn"
            )
            cleaned = unicodedata.normalize("NFC", stripped)

        if cleaned != original:
            sanitized.append(row_id)
        new_values.append(cleaned)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=pl.Utf8))
    return updated_df, sanitized, []


def parse_single_numeric_value(raw_val: Any) -> tuple[float | None, str | None]:
    """Parse a single numeric/currency value into ``(float_value, error_code)``.

    Rejects ambiguous double signs (e.g. ``"(-1.250)"``), non-finite floats
    (``"1e400"``, ``NaN``, ``inf``), Python numeric underscores (``"1_000"``),
    and percentages (``"15%"``) to prevent silent semantic corruption.
    """
    if raw_val is None:
        return None, "empty"
    if isinstance(raw_val, bool):
        return None, "boolean_not_numeric"
    if isinstance(raw_val, (int, float)):
        num = float(raw_val)
        if not math.isfinite(num):
            return None, "non_finite"
        return num, None

    text = str(raw_val).strip()
    if not text:
        return None, "empty"

    if "%" in text:
        return None, "percentage_not_allowed"
    if "_" in text:
        return None, "underscore_not_allowed"

    # Handle accounting negative parentheses e.g. "($ 1.250)" -> negative 1250.0
    has_parens = False
    if text.startswith("(") and text.endswith(")"):
        has_parens = True
        text = text[1:-1].strip()

    # Extract optional sign before currency symbol, rejecting double/conflicting signs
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

    # Strip currency prefix
    had_us_currency = bool(_US_CURRENCY_RE.match(text))
    text = _CURRENCY_PREFIX_RE.sub("", text).strip()

    # Extract optional sign after currency symbol (e.g. "$ -1.250"), rejecting double signs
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

    if text.endswith("-"):
        if has_parens or has_minus or has_plus:
            return None, "ambiguous_double_sign"

    # Remove thin spaces / non-breaking spaces / standard spaces used as thousands separators
    text = text.replace("\u00a0", "").replace("\u202f", "").replace(" ", "")

    if not text:
        return None, "invalid_format"

    negative = has_parens or has_minus
    has_dot = "." in text
    has_comma = "," in text

    normalized: str | None = None

    if has_dot and has_comma:
        last_dot = text.rfind(".")
        last_comma = text.rfind(",")
        if last_comma > last_dot:
            # LATAM / European: 1.250.500,00
            if _DOT_THOUSANDS_COMMA_DEC_RE.match(text):
                normalized = text.replace(".", "").replace(",", ".")
            else:
                return None, "invalid_format"
        else:
            # US / International: 1,250,500.75
            if _COMMA_THOUSANDS_DOT_DEC_RE.match(text):
                normalized = text.replace(",", "")
            else:
                return None, "invalid_format"
    elif has_comma:
        comma_count = text.count(",")
        if comma_count > 1:
            if _COMMA_THOUSANDS_ONLY_RE.match(text):
                normalized = text.replace(",", "")
            else:
                return None, "invalid_format"
        else:
            left, right = text.split(",", 1)
            if not (left.isascii() and right.isascii() and left.isdigit() and right.isdigit()):
                return None, "invalid_format"
            # Single comma: e.g. "1,250" (thousands) vs "1200,50" or "0,125" (decimal)
            if len(right) == 3 and 1 <= len(left) <= 3 and left != "0":
                normalized = left + right
            else:
                normalized = f"{left}.{right}"
    elif has_dot:
        dot_count = text.count(".")
        if dot_count > 1:
            # Multiple dots: LATAM thousands e.g. "1.250.500"
            if _DOT_THOUSANDS_ONLY_RE.match(text):
                normalized = text.replace(".", "")
            else:
                return None, "invalid_format"
        else:
            left, right = text.split(".", 1)
            if not (left.isascii() and right.isascii() and left.isdigit() and right.isdigit()):
                if _PLAIN_NUM_RE.match(text):
                    normalized = text
                else:
                    return None, "invalid_format"
            else:
                # Single dot: "15.990" or "890.000" (LATAM thousands) vs "45.20" / "0.125" (decimal)
                if (
                    not had_us_currency
                    and len(right) == 3
                    and 1 <= len(left) <= 3
                    and left != "0"
                ):
                    normalized = left + right
                else:
                    normalized = text
    else:
        if _PLAIN_NUM_RE.match(text):
            normalized = text
        else:
            return None, "invalid_format"

    if normalized is None:
        return None, "invalid_format"

    try:
        value = float(normalized)
    except (ValueError, OverflowError):
        return None, "invalid_format"

    if not math.isfinite(value):
        return None, "non_finite"

    result = -value if negative and value != 0.0 else value
    if not math.isfinite(result):
        return None, "non_finite"

    return result, None


def _parse_single_currency(raw_val: Any) -> float | None:
    """Backwards-compatible wrapper around ``parse_single_numeric_value``."""
    value, _ = parse_single_numeric_value(raw_val)
    return value


def _is_already_plain_equivalent(raw_val: Any, final_val: int | float) -> bool:
    """Return True if ``raw_val`` is already a clean plain number equivalent to ``final_val``."""
    if isinstance(raw_val, bool):
        return False
    if isinstance(raw_val, (int, float)):
        return math.isfinite(raw_val) and float(raw_val) == float(final_val)
    if isinstance(raw_val, str):
        if not _STRICT_PLAIN_EQUIV_RE.match(raw_val):
            return False
        try:
            raw_num = float(raw_val)
        except (ValueError, OverflowError):
            return False
        return math.isfinite(raw_num) and raw_num == float(final_val)
    return False


def parse_numeric_currency(
    df: pl.DataFrame,
    col: str,
    target_type: str = "float",
) -> TransformResult:
    """Parse dirty currency/numeric strings into Float64 or Int64 without losing unparseable cells.

    If any non-null cell cannot be parsed (e.g. 'PENDIENTE'), the column is preserved as text
    with successfully parsed cells cleaned and failing row indices reported in ``error_row_indices``.
    """
    _validate_column(df, col)
    if target_type not in ("float", "int"):
        raise ValueError(
            f"Tipo numérico objetivo inválido '{target_type}'. Use 'float' o 'int'."
        )

    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    parsed_numeric: list[float | int | None] = []
    fallback_strings: list[str | None] = []
    sanitized: list[int] = []
    errors: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None or (isinstance(val, str) and val.strip() == ""):
            parsed_numeric.append(None)
            fallback_strings.append(None)
            continue

        orig_str = str(val)
        num, _err = parse_single_numeric_value(val)
        if num is None or not math.isfinite(num):
            errors.append(row_id)
            parsed_numeric.append(None)
            fallback_strings.append(orig_str)
            continue

        if target_type == "int":
            try:
                int_val = int(round(num))
            except (OverflowError, ValueError):
                errors.append(row_id)
                parsed_numeric.append(None)
                fallback_strings.append(orig_str)
                continue
            if not (_INT64_MIN <= int_val <= _INT64_MAX):
                errors.append(row_id)
                parsed_numeric.append(None)
                fallback_strings.append(orig_str)
                continue
            final_val: int | float = int_val
            clean_str = str(final_val)
        else:
            final_val = float(num)
            clean_str = str(final_val)

        parsed_numeric.append(final_val)
        fallback_strings.append(clean_str)

        if not _is_already_plain_equivalent(val, final_val):
            sanitized.append(row_id)

    # Anti-data-loss rule: cast to native numeric dtype only when zero errors occurred;
    # otherwise preserve unparseable values as text and flag their row indices.
    if not errors:
        dtype = pl.Int64 if target_type == "int" else pl.Float64
        updated_df = df.with_columns(
            pl.Series(name=col, values=parsed_numeric, dtype=dtype)
        )
    else:
        updated_df = df.with_columns(
            pl.Series(name=col, values=fallback_strings, dtype=pl.Utf8)
        )

    return updated_df, sanitized, errors

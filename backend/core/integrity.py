"""Module 4 — Data integrity, deduplication, fake nulls, imputation, anomalies & manual cell edits."""

from __future__ import annotations

from collections import Counter
from datetime import date
import math
from typing import Any

import polars as pl

from core.cleaner import parse_single_numeric_value
from core.ingestor import ROW_ID_COL
from core.validator import (
    _parse_single_date,
    should_allow_excel_serials,
    validate_single_value,
)

TransformResult = tuple[pl.DataFrame, list[int], list[int]]

BASE_FAKE_NULL_TOKENS: frozenset[str] = frozenset(
    {
        "n/a",
        "na",
        "null",
        "none",
        "-",
        "--",
        "sin informacion",
        "sin información",
        "s/i",
        "#n/a",
        "nan",
        "",
    }
)

_INT_DTYPES = (
    pl.Int8,
    pl.Int16,
    pl.Int32,
    pl.Int64,
    pl.UInt8,
    pl.UInt16,
    pl.UInt32,
    pl.UInt64,
)
_FLOAT_DTYPES = (pl.Float32, pl.Float64)


def _validate_column(df: pl.DataFrame, col: str) -> None:
    if col == ROW_ID_COL:
        raise ValueError(f"La columna interna '{ROW_ID_COL}' no puede ser modificada.")
    if col not in df.columns:
        raise ValueError(f"La columna '{col}' no existe en el dataset.")


def _get_row_ids(df: pl.DataFrame) -> list[int]:
    if ROW_ID_COL in df.columns:
        return [int(rid) for rid in df[ROW_ID_COL].to_list()]
    return list(range(df.height))


def _visible_columns(df: pl.DataFrame) -> list[str]:
    return [c for c in df.columns if c != ROW_ID_COL]


def drop_column(df: pl.DataFrame, col: str) -> pl.DataFrame:
    """Drop a single column from the DataFrame after validating existence."""
    _validate_column(df, col)
    return df.drop(col)


def _validate_subset(df: pl.DataFrame, subset: list[str] | None) -> list[str]:
    if not subset:
        return _visible_columns(df)
    if ROW_ID_COL in subset:
        raise ValueError(
            f"La columna interna '{ROW_ID_COL}' no puede utilizarse en subset."
        )
    missing = [c for c in subset if c not in df.columns]
    if missing:
        raise ValueError(f"Columnas inexistentes en subset: {', '.join(missing)}")
    return list(subset)


def _safe_temp_col(existing_cols: list[str], base: str) -> str:
    """Generate a temporary column name guaranteed not to collide with existing columns."""
    candidate = base
    suffix = 1
    col_set = set(existing_cols)
    while candidate in col_set:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _to_json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def inspect_duplicates(
    df: pl.DataFrame,
    subset: list[str] | None = None,
) -> dict[str, Any]:
    """Inspect exact or composite-key duplicates without collapsing rows with null keys."""
    target_cols = _validate_subset(df, subset)
    total_rows = df.height

    if total_rows == 0 or not target_cols:
        return {
            "total_rows": total_rows,
            "duplicate_rows": 0,
            "unique_groups_with_dups": 0,
            "null_key_rows": 0,
            "sample_duplicates": [],
        }

    has_null_key = pl.any_horizontal([pl.col(c).is_null() for c in target_cols])
    null_key_rows = df.filter(has_null_key).height
    valid_df = df.filter(~has_null_key)

    if valid_df.height == 0:
        return {
            "total_rows": total_rows,
            "duplicate_rows": 0,
            "unique_groups_with_dups": 0,
            "null_key_rows": null_key_rows,
            "sample_duplicates": [],
        }

    unique_rows = valid_df.unique(subset=target_cols).height
    duplicate_rows = valid_df.height - unique_rows

    grp_count_col = _safe_temp_col(list(valid_df.columns), "__grp_count")
    dup_groups = (
        valid_df.group_by(target_cols)
        .agg(pl.len().alias(grp_count_col))
        .filter(pl.col(grp_count_col) > 1)
    )
    unique_groups_with_dups = dup_groups.height

    dup_mask = valid_df.select(target_cols).is_duplicated()
    sample_df = valid_df.filter(dup_mask).head(10)
    sample_duplicates = [
        {k: _to_json_safe(v) for k, v in row.items() if k != ROW_ID_COL}
        for row in sample_df.to_dicts()
    ]

    return {
        "total_rows": total_rows,
        "duplicate_rows": duplicate_rows,
        "unique_groups_with_dups": unique_groups_with_dups,
        "null_key_rows": null_key_rows,
        "sample_duplicates": sample_duplicates,
    }


def drop_duplicates(
    df: pl.DataFrame,
    subset: list[str] | None = None,
    keep: str = "first",
) -> pl.DataFrame:
    """Drop duplicate rows keeping 'first', 'last', or 'most_complete' without collapsing null keys.

    Preserves original row order via ``ROW_ID_COL`` (or a temporary index when absent).
    """
    if keep not in ("first", "last", "most_complete"):
        raise ValueError(
            f"Estrategia keep inválida '{keep}'. Use 'first', 'last' o 'most_complete'."
        )

    target_cols = _validate_subset(df, subset)
    if df.height == 0 or not target_cols:
        return df.clone()

    has_row_id = ROW_ID_COL in df.columns
    data_cols = _visible_columns(df)

    if has_row_id:
        order_col = ROW_ID_COL
        indexed = df
    else:
        order_col = _safe_temp_col(list(df.columns), "__orig_idx")
        indexed = df.with_columns(
            pl.arange(0, df.height, dtype=pl.Int64).alias(order_col)
        )

    has_null_key = pl.any_horizontal([pl.col(c).is_null() for c in target_cols])
    null_rows = indexed.filter(has_null_key)
    non_null_rows = indexed.filter(~has_null_key)

    if non_null_rows.height == 0:
        deduped_valid = non_null_rows
    elif keep in ("first", "last"):
        deduped_valid = non_null_rows.unique(
            subset=target_cols,
            keep=keep,
            maintain_order=True,
        )
    else:
        non_nulls_col = _safe_temp_col(list(indexed.columns), "__non_nulls")
        non_null_exprs = [
            (
                pl.col(c).is_not_null()
                & (pl.col(c).cast(pl.Utf8).str.strip_chars() != "")
            ).cast(pl.Int32)
            for c in data_cols
        ]
        scored = non_null_rows.with_columns(
            pl.sum_horizontal(non_null_exprs).alias(non_nulls_col)
        )
        deduped_valid = (
            scored.sort([non_nulls_col, order_col], descending=[True, False])
            .unique(subset=target_cols, keep="first", maintain_order=True)
            .drop(non_nulls_col)
        )

    if null_rows.height > 0:
        combined = pl.concat([deduped_valid, null_rows], how="vertical").sort(
            order_col
        )
    else:
        combined = deduped_valid.sort(order_col)

    return combined if has_row_id else combined.drop(order_col)


def normalize_fake_nulls(
    df: pl.DataFrame,
    col: str,
    extra_tokens: list[str] | None = None,
    tokens: list[str] | None = None,
) -> TransformResult:
    """Replace fake-null placeholder strings in ``col`` with real Polars ``None`` values."""
    _validate_column(df, col)

    if tokens is not None:
        token_set = {str(t).strip().lower() for t in tokens}
    else:
        token_set = set(BASE_FAKE_NULL_TOKENS)

    if extra_tokens:
        for tok in extra_tokens:
            cleaned_tok = str(tok).strip().lower()
            if cleaned_tok:
                token_set.add(cleaned_tok)

    dtype = df[col].dtype
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    new_values: list[Any] = []
    sanitized: list[int] = []

    for row_id, val in zip(row_ids, values):
        if val is None:
            new_values.append(None)
            continue
        if isinstance(val, float) and math.isnan(val):
            new_values.append(None)
            sanitized.append(row_id)
            continue

        normalized = str(val).strip().lower()
        if normalized in token_set:
            new_values.append(None)
            sanitized.append(row_id)
        else:
            new_values.append(val)

    updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=dtype))
    return updated_df, sanitized, []


def _extract_numeric_pairs(
    values: list[Any],
    row_ids: list[int] | None = None,
) -> list[tuple[int, float]]:
    """Extract (row_id, float_value) pairs using the unified numeric/currency parser."""
    ids = row_ids if row_ids is not None else list(range(len(values)))
    pairs: list[tuple[int, float]] = []
    for row_id, val in zip(ids, values):
        if val is None or isinstance(val, bool):
            continue
        parsed, _err = parse_single_numeric_value(val)
        if parsed is not None and math.isfinite(parsed):
            pairs.append((row_id, float(parsed)))
    return pairs


def impute_nulls(
    df: pl.DataFrame,
    col: str,
    strategy: str,
    fill_value: str | None = None,
) -> TransformResult:
    """Impute null cells in ``col`` using fixed, mean, median, mode, or forward-fill."""
    _validate_column(df, col)
    if strategy not in ("fixed", "mean", "median", "mode", "ffill"):
        raise ValueError(
            f"Estrategia de imputación inválida '{strategy}'. "
            "Use 'fixed', 'mean', 'median', 'mode' o 'ffill'."
        )

    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    null_positions = [
        pos
        for pos, v in enumerate(values)
        if v is None or (isinstance(v, float) and math.isnan(v))
    ]
    null_row_ids = [row_ids[pos] for pos in null_positions]
    if not null_positions:
        return df.clone(), [], []

    dtype = df[col].dtype

    if strategy == "fixed":
        if fill_value is None or str(fill_value) == "":
            raise ValueError("Debe ingresar un valor fijo para imputar los nulos.")
        raw_fill = str(fill_value).strip()
        if dtype in _INT_DTYPES:
            try:
                cast_val: Any = int(raw_fill)
            except ValueError as exc:
                raise ValueError(
                    f"El valor '{fill_value}' no es un entero válido para la columna numérica '{col}'."
                ) from exc
        elif dtype in _FLOAT_DTYPES:
            try:
                cast_val = float(raw_fill)
                if not math.isfinite(cast_val):
                    raise ValueError("Valor flotante no finito.")
            except ValueError as exc:
                raise ValueError(
                    f"El valor '{fill_value}' no es un número decimal válido para la columna '{col}'."
                ) from exc
        else:
            cast_val = str(fill_value)

        new_values = [
            cast_val if (v is None or (isinstance(v, float) and math.isnan(v))) else v
            for v in values
        ]
        updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=dtype))
        return updated_df, null_row_ids, []

    if strategy in ("mean", "median"):
        pairs = _extract_numeric_pairs(values, row_ids)
        if not pairs:
            raise ValueError(
                f"La columna '{col}' no contiene valores numéricos válidos para calcular {strategy}."
            )
        num_series = pl.Series(values=[v for _, v in pairs], dtype=pl.Float64)
        stat_val = num_series.mean() if strategy == "mean" else num_series.median()
        if stat_val is None or not math.isfinite(float(stat_val)):
            raise ValueError(f"No se pudo calcular {strategy} para la columna '{col}'.")

        rounded = round(float(stat_val), 2)
        if dtype in _INT_DTYPES:
            fill_stat: Any = int(round(rounded))
        elif dtype in _FLOAT_DTYPES:
            fill_stat = float(rounded)
        else:
            fill_stat = str(rounded)

        new_values = [
            fill_stat if (v is None or (isinstance(v, float) and math.isnan(v))) else v
            for v in values
        ]
        updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=dtype))
        return updated_df, null_row_ids, []

    if strategy == "mode":
        non_nulls = [
            v
            for v in values
            if v is not None
            and not (isinstance(v, float) and math.isnan(v))
            and not (isinstance(v, str) and v.strip() == "")
        ]
        if not non_nulls:
            raise ValueError(
                f"La columna '{col}' no tiene valores no nulos para calcular la moda."
            )
        mode_val = Counter(non_nulls).most_common(1)[0][0]
        new_values = [
            mode_val if (v is None or (isinstance(v, float) and math.isnan(v))) else v
            for v in values
        ]
        updated_df = df.with_columns(pl.Series(name=col, values=new_values, dtype=dtype))
        return updated_df, null_row_ids, []

    # strategy == "ffill"
    updated_df = df.with_columns(pl.col(col).fill_null(strategy="forward"))
    after_values = updated_df[col].to_list()
    imputed_ids = [
        row_ids[pos]
        for pos in null_positions
        if after_values[pos] is not None
        and not (isinstance(after_values[pos], float) and math.isnan(after_values[pos]))
    ]
    return updated_df, imputed_ids, []


def detect_anomalies(
    df: pl.DataFrame,
    col: str,
    rule: str,
    params: dict[str, Any] | None = None,
) -> TransformResult:
    """Detect statistical/domain anomalies non-destructively and return their stable row IDs."""
    _validate_column(df, col)
    if rule not in ("iqr", "negative", "future_date", "range"):
        raise ValueError(
            f"Regla de anomalías inválida '{rule}'. Use 'iqr', 'negative', 'future_date' o 'range'."
        )

    opts = params or {}
    row_ids = _get_row_ids(df)
    values = df[col].to_list()
    anomalies: list[int] = []

    if rule == "iqr":
        pairs = _extract_numeric_pairs(values, row_ids)
        if len(pairs) < 2:
            raise ValueError(
                f"La columna '{col}' necesita al menos 2 valores numéricos válidos para detectar outliers IQR."
            )
        try:
            multiplier = float(opts.get("multiplier", 1.5))
        except (TypeError, ValueError) as exc:
            raise ValueError("El multiplicador IQR debe ser un número válido.") from exc

        series = pl.Series(values=[v for _, v in pairs], dtype=pl.Float64)
        q1 = float(series.quantile(0.25, interpolation="linear"))
        q3 = float(series.quantile(0.75, interpolation="linear"))
        iqr = q3 - q1
        lower = q1 - multiplier * iqr
        upper = q3 + multiplier * iqr

        anomalies = [rid for rid, val in pairs if val < lower or val > upper]
        return df, [], anomalies

    if rule == "negative":
        pairs = _extract_numeric_pairs(values, row_ids)
        if not pairs:
            raise ValueError(
                f"La columna '{col}' no contiene valores numéricos válidos para detectar negativos."
            )
        anomalies = [rid for rid, val in pairs if val < 0]
        return df, [], anomalies

    if rule == "future_date":
        dayfirst = bool(opts.get("dayfirst", True))
        raw_ref = opts.get("reference_date")
        if raw_ref is not None and str(raw_ref).strip() != "":
            try:
                ref_date_obj = date.fromisoformat(str(raw_ref).strip())
                reference_iso = ref_date_obj.strftime("%Y-%m-%d")
            except ValueError as exc:
                raise ValueError(
                    f"Fecha de referencia inválida '{raw_ref}'. Use formato ISO YYYY-MM-DD."
                ) from exc
        else:
            reference_iso = date.today().strftime("%Y-%m-%d")

        allow_excel_serial = should_allow_excel_serials(values, dayfirst=dayfirst)
        parsed_any = False
        for row_id, val in zip(row_ids, values):
            if val is None or (isinstance(val, str) and val.strip() == ""):
                continue
            iso = _parse_single_date(
                val,
                dayfirst=dayfirst,
                allow_excel_serial=allow_excel_serial,
            )
            if iso is not None:
                parsed_any = True
                if iso > reference_iso:
                    anomalies.append(row_id)
        if not parsed_any:
            raise ValueError(
                f"La columna '{col}' no contiene fechas válidas para evaluar fechas futuras."
            )
        return df, [], anomalies

    # rule == "range"
    raw_min = opts.get("min")
    raw_max = opts.get("max")
    min_val: float | None = None
    max_val: float | None = None

    if raw_min is not None and str(raw_min).strip() != "":
        try:
            min_val = float(raw_min)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Límite mínimo inválido: '{raw_min}'.") from exc

    if raw_max is not None and str(raw_max).strip() != "":
        try:
            max_val = float(raw_max)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Límite máximo inválido: '{raw_max}'.") from exc

    if min_val is None and max_val is None:
        raise ValueError("Debe especificar al menos un límite 'min' o 'max' para detectar rango.")
    if min_val is not None and max_val is not None and min_val > max_val:
        raise ValueError("El límite mínimo no puede ser mayor que el límite máximo.")

    pairs = _extract_numeric_pairs(values, row_ids)
    if not pairs:
        raise ValueError(
            f"La columna '{col}' no contiene valores numéricos válidos para evaluar el rango."
        )

    for row_id, val in pairs:
        if (min_val is not None and val < min_val) or (
            max_val is not None and val > max_val
        ):
            anomalies.append(row_id)

    return df, [], anomalies


def _revalidate_active_rule(
    value: Any,
    active_rule: dict[str, Any] | None,
) -> bool:
    """Re-validate an edited non-null value against the column's active validation rule."""
    if not active_rule or not active_rule.get("rule"):
        return True
    return validate_single_value(
        value=value,
        rule=str(active_rule["rule"]),
        custom_pattern=active_rule.get("custom_pattern"),
        fullmatch=bool(active_rule.get("fullmatch", False)),
    )


def edit_single_cell(
    df: pl.DataFrame,
    row_id: int,
    col: str,
    new_value: str | None,
    active_rule: dict[str, Any] | None = None,
) -> tuple[pl.DataFrame, bool]:
    """Edit a single cell located by stable ``__row_id`` (with positional fallback)."""
    _validate_column(df, col)

    if ROW_ID_COL in df.columns:
        row_ids = [int(rid) for rid in df[ROW_ID_COL].to_list()]
        try:
            pos = row_ids.index(int(row_id))
        except ValueError as exc:
            raise ValueError(
                f"Fila con {ROW_ID_COL}={row_id} no encontrada en el dataset."
            ) from exc
    else:
        if row_id < 0 or row_id >= df.height:
            raise ValueError(
                f"Índice de fila fuera de rango: {row_id} (total: {df.height})."
            )
        pos = int(row_id)

    dtype = df[col].dtype
    values = df[col].to_list()

    if new_value is None or str(new_value).strip().upper() in ("", "NULL"):
        values[pos] = None
        updated_df = df.with_columns(pl.Series(name=col, values=values, dtype=dtype))
        return updated_df, True

    text_val = str(new_value)

    if dtype in _INT_DTYPES:
        try:
            parsed_int = int(text_val.strip())
            values[pos] = parsed_int
            updated_df = df.with_columns(pl.Series(name=col, values=values, dtype=dtype))
            return updated_df, _revalidate_active_rule(parsed_int, active_rule)
        except ValueError:
            str_values = [None if v is None else str(v) for v in values]
            str_values[pos] = text_val
            updated_df = df.with_columns(
                pl.Series(name=col, values=str_values, dtype=pl.Utf8)
            )
            return updated_df, False

    if dtype in _FLOAT_DTYPES:
        try:
            parsed_float = float(text_val.strip())
            if not math.isfinite(parsed_float):
                raise ValueError("Non-finite float")
            values[pos] = parsed_float
            updated_df = df.with_columns(pl.Series(name=col, values=values, dtype=dtype))
            return updated_df, _revalidate_active_rule(parsed_float, active_rule)
        except ValueError:
            str_values = [None if v is None else str(v) for v in values]
            str_values[pos] = text_val
            updated_df = df.with_columns(
                pl.Series(name=col, values=str_values, dtype=pl.Utf8)
            )
            return updated_df, False

    str_values = [None if v is None else str(v) for v in values]
    str_values[pos] = text_val
    updated_df = df.with_columns(pl.Series(name=col, values=str_values, dtype=pl.Utf8))
    return updated_df, _revalidate_active_rule(text_val, active_rule)

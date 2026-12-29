"""Contextual cleaning & validation recommendation engine for Data Prep Studio."""

from __future__ import annotations

import re
from typing import Any

import polars as pl

from core.ingestor import ROW_ID_COL
from core.integrity import BASE_FAKE_NULL_TOKENS, inspect_duplicates
from core.profiler import profile_dataframe

_CURRENCY_NAME_KEYWORDS = (
    "monto",
    "precio",
    "total",
    "valor",
    "venta",
    "costo",
    "importe",
    "saldo",
    "clp",
    "usd",
)
_CURRENCY_SAMPLE_RE = re.compile(r"(?:\$|€|£|CLP|USD|EUR|UF)\b|\$", re.IGNORECASE)
_RUT_COL_RE = re.compile(r"(?:^|[^a-z0-9])rut(?:[^a-z0-9]|$)", re.IGNORECASE)
_DATE_NAME_KEYWORDS = ("fecha", "date", "emision", "emisión")
_FAKE_NULL_PROBE_TOKENS = frozenset(t for t in BASE_FAKE_NULL_TOKENS if t != "")


def _detect_erp_header_row(raw_preview: list[list[str]]) -> int | None:
    """Return candidate header row index in 1..6 when row 0 looks like an ERP title banner."""
    if len(raw_preview) < 2:
        return None

    max_cols = max((len(r) for r in raw_preview), default=0)
    if max_cols < 2:
        return None

    row0 = raw_preview[0]
    row0_non_empty = sum(1 for c in row0 if c is not None and str(c).strip() != "")
    row0_empty_ratio = (max_cols - row0_non_empty) / max_cols
    if row0_empty_ratio <= 0.40:
        return None

    best_row: int | None = None
    best_count = 0
    upper_bound = min(7, len(raw_preview))
    for r in range(1, upper_bound):
        row = raw_preview[r]
        non_empty = [str(c).strip() for c in row if c is not None and str(c).strip() != ""]
        if len(non_empty) < 2:
            continue
        # Candidate header row must have unique non-empty cells and cover >= 50% of columns
        if len(set(non_empty)) != len(non_empty):
            continue
        if (len(non_empty) / max_cols) < 0.50:
            continue
        # Prefer first strong header candidate (avoid selecting data rows below it)
        if best_row is None or len(non_empty) > best_count:
            best_row = r
            best_count = len(non_empty)
            if len(non_empty) >= max_cols - 1:
                break

    return best_row


def generate_recommendations(
    session: dict[str, Any],
    profile: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Analyze the active session and return prioritized, 1-click contextual recommendations."""
    df: pl.DataFrame = session["df"]
    raw_preview: list[list[str]] = session.get("raw_preview") or []
    header_row = int(session.get("header_row") or 0)
    cell_states: dict[str, dict[str, list[int]]] = session.get("cell_states") or {}
    applied_steps: list[dict[str, Any]] = session.get("applied_steps") or []
    unnamed_cols = session.get("unnamed_cols") or []

    if profile is None:
        profile = profile_dataframe(
            df,
            unnamed_cols=unnamed_cols,
            cell_states=cell_states,
        )

    recommendations: list[dict[str, Any]] = []

    # Track already-executed operations per column to avoid redundant suggestions
    validated_rut_cols = {
        step.get("column")
        for step in applied_steps
        if step.get("operation") == "validate_column_rule"
        and (step.get("params") or {}).get("rule") == "rut_cl"
    }
    unified_date_cols = {
        step.get("column")
        for step in applied_steps
        if step.get("operation") == "unify_dates_iso"
    }

    # 1. ERP / misaligned header row detection
    if header_row == 0:
        candidate_row = _detect_erp_header_row(raw_preview)
        if candidate_row is not None:
            recommendations.append(
                {
                    "id": "fix_header",
                    "priority": "high",
                    "title": f"Encabezados detectados en fila {candidate_row}",
                    "description": "Las primeras filas parecen títulos de reporte ERP.",
                    "action_type": "reparse",
                    "column": None,
                    "operation": None,
                    "params": {
                        "header_row": candidate_row,
                        "sheet_name": session.get("sheet_name"),
                    },
                }
            )

    columns_profile: list[dict[str, Any]] = profile.get("columns") or []

    # 2. Empty columns -> drop_column
    for col_prof in columns_profile:
        col_name = col_prof["name"]
        alerts = col_prof.get("alerts") or []
        if "EMPTY_COLUMN" in alerts:
            recommendations.append(
                {
                    "id": f"drop_empty_{col_name}",
                    "priority": "high",
                    "title": f"Eliminar columna vacía '{col_name}'",
                    "description": "Esta columna es 100% nula y reduce el Health Score global.",
                    "action_type": "transform",
                    "column": col_name,
                    "operation": "drop_column",
                    "params": {},
                }
            )

    # 3. Duplicate rows -> drop_duplicates (keep="most_complete")
    visible_cols = [c for c in df.columns if c != ROW_ID_COL]
    if df.height > 1 and len(visible_cols) > 0:
        dup_info = inspect_duplicates(df, subset=None)
        dup_count = int(dup_info.get("duplicate_rows") or 0)
        if dup_count > 0:
            recommendations.append(
                {
                    "id": "drop_duplicates",
                    "priority": "high",
                    "title": f"Eliminar {dup_count} fila(s) duplicada(s)",
                    "description": "Conserva automáticamente el registro más completo por cada grupo duplicado.",
                    "action_type": "transform",
                    "column": None,
                    "operation": "drop_duplicates",
                    "params": {"subset": None, "keep": "most_complete"},
                }
            )

    # 4–7. Column-level semantic, currency, RUT, fake-null & date recommendations
    for col_prof in columns_profile:
        col_name = col_prof["name"]
        if col_name not in df.columns:
            continue
        alerts = col_prof.get("alerts") or []
        if "EMPTY_COLUMN" in alerts:
            continue

        col_lower = col_name.lower()
        inferred_type = col_prof.get("inferred_type", "String")
        samples = col_prof.get("sample_values") or []

        # 4. Mixed-type currency / numeric column -> parse_numeric_currency(float)
        if "MIXED_TYPES" in alerts:
            name_suggests_currency = any(kw in col_lower for kw in _CURRENCY_NAME_KEYWORDS)
            sample_suggests_currency = any(
                _CURRENCY_SAMPLE_RE.search(str(s)) for s in samples
            )
            if name_suggests_currency or sample_suggests_currency:
                recommendations.append(
                    {
                        "id": f"parse_currency_{col_name}",
                        "priority": "medium",
                        "title": f"Convertir moneda a número en '{col_name}'",
                        "description": "Detectados tipos mezclados con símbolos de moneda o separadores numéricos.",
                        "action_type": "transform",
                        "column": col_name,
                        "operation": "parse_numeric_currency",
                        "params": {"target_type": "float"},
                    }
                )

        # 5. RUT column without rut_cl validation executed yet
        if _RUT_COL_RE.search(col_lower) and col_name not in validated_rut_cols:
            recommendations.append(
                {
                    "id": f"validate_rut_{col_name}",
                    "priority": "medium",
                    "title": f"Validar RUT chileno (Mód. 11) en '{col_name}'",
                    "description": "Verifica dígito verificador y marca en rojo los RUT inválidos.",
                    "action_type": "transform",
                    "column": col_name,
                    "operation": "validate_column_rule",
                    "params": {"rule": "rut_cl"},
                }
            )

        # 6. Fake null placeholders present in column values
        raw_vals = df[col_name].to_list()
        fake_null_hits = 0
        for v in raw_vals:
            if v is None:
                continue
            token = str(v).strip().lower()
            if token in _FAKE_NULL_PROBE_TOKENS:
                fake_null_hits += 1
        if fake_null_hits > 0:
            recommendations.append(
                {
                    "id": f"fake_nulls_{col_name}",
                    "priority": "medium",
                    "title": f"Homologar {fake_null_hits} falso(s) nulo(s) en '{col_name}'",
                    "description": "Convierte marcadores como 'N/A', '-', 'Sin información' o 'null' en NULL real.",
                    "action_type": "transform",
                    "column": col_name,
                    "operation": "normalize_fake_nulls",
                    "params": {},
                }
            )

        # 7. Date-named column currently typed as String -> unify_dates_iso
        if (
            inferred_type == "String"
            and col_name not in unified_date_cols
            and any(kw in col_lower for kw in _DATE_NAME_KEYWORDS)
        ):
            recommendations.append(
                {
                    "id": f"unify_dates_{col_name}",
                    "priority": "medium",
                    "title": f"Normalizar fechas a ISO (YYYY-MM-DD) en '{col_name}'",
                    "description": "La columna parece contener fechas en texto mixto; unifícalas al estándar ISO.",
                    "action_type": "transform",
                    "column": col_name,
                    "operation": "unify_dates_iso",
                    "params": {"dayfirst": True},
                }
            )

    return recommendations

"""Export engine generating Windows-Excel-compatible CSV (UTF-8 BOM), styled XLSX, and Parquet."""

from __future__ import annotations

import io
import math
import re
from typing import Any, Literal

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
import polars as pl

from core.ingestor import ROW_ID_COL

EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_CELL_CHARS = 32_767

_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_FORMULA_TRIGGER_PATTERN = r"^[=@+\t\r-]"
_SAFE_NEGATIVE_NUM_PATTERN = (
    r"^-(?:[0-9]+(?:[.,][0-9]+)?|"
    r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]+)?|"
    r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?)$"
)


def _sanitize_csv_formulas(df: pl.DataFrame) -> pl.DataFrame:
    """Prefix dangerous spreadsheet formula starters with ``'`` on text columns.

    Preserves legitimate negative numeric strings (e.g. ``"-1250"``, ``"-1.250,50"``)
    without adding a leading apostrophe.
    """
    exprs: list[pl.Expr] = []
    for col_name, dtype in df.schema.items():
        if dtype in (pl.Utf8, pl.String):
            col_expr = pl.col(col_name)
            needs_escape = (
                col_expr.str.contains(_FORMULA_TRIGGER_PATTERN)
                & ~col_expr.str.contains(_SAFE_NEGATIVE_NUM_PATTERN)
            ).fill_null(False)
            exprs.append(
                pl.when(needs_escape)
                .then(pl.concat_str([pl.lit("'"), col_expr]))
                .otherwise(col_expr)
                .alias(col_name)
            )

    if not exprs:
        return df
    return df.with_columns(exprs)


def _sanitize_xlsx_value(value: Any) -> Any:
    """Clean illegal XML control chars, non-finite floats, and over-length strings for openpyxl."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    if isinstance(value, str):
        cleaned = _XML_ILLEGAL_RE.sub("", value)
        if len(cleaned) > EXCEL_MAX_CELL_CHARS:
            cleaned = cleaned[:EXCEL_MAX_CELL_CHARS]
        return cleaned
    return value


def _write_xlsx_cell(ws: Any, row_idx: int, col_idx: int, value: Any) -> Any:
    """Write a sanitized cell forcing literal text format on strings beginning with ``=``."""
    cleaned = _sanitize_xlsx_value(value)
    cell = ws.cell(row=row_idx, column=col_idx)
    if isinstance(cleaned, str) and cleaned.startswith("="):
        cell.value = cleaned
        cell.data_type = "s"
        cell.number_format = "@"
    else:
        cell.value = cleaned
    return cell


def export_dataframe(
    df: pl.DataFrame,
    fmt: Literal["csv", "xlsx", "parquet"],
    safe_formulas: bool = True,
    delimiter: str = ",",
) -> tuple[io.BytesIO, str, str]:
    """Serialize a Polars DataFrame into an in-memory ``BytesIO`` buffer.

    Returns ``(buffer, media_type, file_extension)``.
    """
    df = df.drop(ROW_ID_COL) if ROW_ID_COL in df.columns else df
    if fmt == "csv":
        export_df = _sanitize_csv_formulas(df) if safe_formulas else df
        buffer = io.BytesIO()
        # UTF-8 with BOM (utf-8-sig) written directly without giant string copies
        buffer.write(b"\xef\xbb\xbf")
        export_df.write_csv(buffer, separator=delimiter)
        buffer.seek(0)
        return buffer, "text/csv; charset=utf-8", "csv"

    if fmt == "xlsx":
        if df.height + 1 > EXCEL_MAX_ROWS:
            raise ValueError(
                f"El dataset tiene {df.height} filas (+1 encabezado), lo cual excede el límite "
                f"máximo de Excel ({EXCEL_MAX_ROWS:,} filas). Exporte a CSV o Parquet."
            )

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"

        headers = list(df.columns)
        bold_font = Font(bold=True)
        max_lengths: list[int] = []

        for col_idx, header in enumerate(headers, start=1):
            clean_header = _sanitize_xlsx_value(str(header))
            cell = _write_xlsx_cell(ws, 1, col_idx, clean_header)
            cell.font = bold_font
            max_lengths.append(len(str(clean_header or "")))

        for excel_row_idx, row in enumerate(df.iter_rows(), start=2):
            for col_offset, val in enumerate(row):
                cell = _write_xlsx_cell(ws, excel_row_idx, col_offset + 1, val)
                if cell.value is not None:
                    length = len(str(cell.value))
                    if length > max_lengths[col_offset]:
                        max_lengths[col_offset] = length

        for col_idx, max_len in enumerate(max_lengths, start=1):
            col_letter = get_column_letter(col_idx)
            adjusted_width = max(10, min(55, max_len + 3))
            ws.column_dimensions[col_letter].width = adjusted_width

        ws.freeze_panes = "A2"

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return (
            buffer,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xlsx",
        )

    if fmt == "parquet":
        buffer = io.BytesIO()
        df.write_parquet(buffer)
        buffer.seek(0)
        return buffer, "application/octet-stream", "parquet"

    raise ValueError(
        f"Formato de exportación no soportado: '{fmt}'. Use 'csv', 'xlsx' o 'parquet'."
    )

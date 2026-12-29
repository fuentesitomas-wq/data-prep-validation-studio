"""Smart ingestion engine for CSV and XLSX files with dirty-data tolerance."""

from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass, field
import io
from pathlib import Path
import re
import statistics
import sys
from typing import Any

import openpyxl
import polars as pl
from charset_normalizer import from_bytes

ROW_ID_COL = "__row_id"
SUPPORTED_CSV_DELIMITERS: tuple[str, ...] = (";", ",", "\t", "|")
PREFERRED_ENCODINGS: tuple[str, ...] = (
    "utf-8-sig",
    "utf-8",
    "utf-16-le",
    "utf-16-be",
    "utf-32-le",
    "utf-32-be",
    "cp1252",
    "latin-1",
)
RAW_PREVIEW_LIMIT = 15
MAX_CONSECUTIVE_EMPTY_ROWS = 500
_RESERVED_INTERNAL_COLS: frozenset[str] = frozenset(
    {"__orig_idx", "__non_nulls", "__row_id"}
)
_DECIMAL_COMMA_RE = re.compile(r"[0-9],[0-9]{1,2}(?![0-9])", re.ASCII)

_ENCODING_ALIASES: dict[str, str] = {
    "utf_8_sig": "utf-8-sig",
    "utf-8-sig": "utf-8-sig",
    "utf_8": "utf-8",
    "utf-8": "utf-8",
    "utf_16": "utf-16",
    "utf-16": "utf-16",
    "utf_16_le": "utf-16-le",
    "utf-16-le": "utf-16-le",
    "utf_16_be": "utf-16-be",
    "utf-16-be": "utf-16-be",
    "utf_32": "utf-32",
    "utf-32": "utf-32",
    "utf_32_le": "utf-32-le",
    "utf-32-le": "utf-32-le",
    "utf_32_be": "utf-32-be",
    "utf-32-be": "utf-32-be",
    "ascii": "utf-8",
    "cp1252": "cp1252",
    "windows-1252": "cp1252",
    "windows_1252": "cp1252",
    "latin_1": "latin-1",
    "latin-1": "latin-1",
    "latin1": "latin-1",
    "iso8859_1": "latin-1",
    "iso-8859-1": "latin-1",
    "iso8859-1": "latin-1",
}


def _configure_csv_field_size_limit() -> None:
    """Raise Python's csv.field_size_limit safely on Windows and POSIX."""
    target = min(10 * 1024 * 1024, sys.maxsize)
    try:
        csv.field_size_limit(target)
    except OverflowError:
        csv.field_size_limit(2**31 - 1)


_configure_csv_field_size_limit()


@dataclass
class IngestResult:
    """Structured result of ingesting a raw CSV or XLSX byte payload."""

    df: pl.DataFrame
    file_type: str
    encoding: str | None
    delimiter: str | None
    sheet_names: list[str]
    sheet_name: str | None
    header_row: int
    raw_preview: list[list[str]]
    unnamed_cols: list[str] = field(default_factory=list)


def detect_encoding(raw_bytes: bytes) -> tuple[str, str]:
    """Detect CSV encoding with explicit BOM checks (UTF-8/16/32) and fallback chain.

    Returns a tuple of ``(encoding_name, decoded_text)``.
    """
    if not raw_bytes:
        return "utf-8", ""

    # 1. Explicit BOM checks (UTF-32 must be checked before UTF-16 because
    #    UTF-32-LE BOM \xff\xfe\x00\x00 starts with UTF-16-LE BOM \xff\xfe)
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            return "utf-8-sig", raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass

    if raw_bytes.startswith(b"\xff\xfe\x00\x00"):
        try:
            return "utf-32-le", raw_bytes.decode("utf-32")
        except UnicodeDecodeError:
            pass

    if raw_bytes.startswith(b"\x00\x00\xfe\xff"):
        try:
            return "utf-32-be", raw_bytes.decode("utf-32")
        except UnicodeDecodeError:
            pass

    if raw_bytes.startswith(b"\xff\xfe"):
        try:
            return "utf-16-le", raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            pass

    if raw_bytes.startswith(b"\xfe\xff"):
        try:
            return "utf-16-be", raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            pass

    # 2. Strict UTF-8 check (avoids misclassifying valid UTF-8 or ASCII as cp1252/latin-1)
    try:
        return "utf-8", raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        pass

    # 3. Use charset_normalizer to discriminate non-UTF-8 encodings (e.g. cp1252 vs latin-1)
    best = from_bytes(raw_bytes).best()
    if best is not None and best.encoding:
        normalized = _ENCODING_ALIASES.get(best.encoding.lower())
        if normalized in PREFERRED_ENCODINGS:
            try:
                return normalized, raw_bytes.decode(normalized)
            except UnicodeDecodeError:
                pass

    # 4. Explicit fallback chain
    for candidate in ("cp1252", "latin-1"):
        try:
            return candidate, raw_bytes.decode(candidate)
        except UnicodeDecodeError:
            continue

    return "latin-1", raw_bytes.decode("latin-1", errors="replace")


def _strip_quoted_segments(line: str) -> str:
    """Replace double-quoted CSV segments with spaces so decimal-comma scans ignore quoted text."""
    out: list[str] = []
    in_quotes = False
    i = 0
    length = len(line)
    while i < length:
        ch = line[i]
        if ch == '"':
            if in_quotes and i + 1 < length and line[i + 1] == '"':
                i += 2
                continue
            in_quotes = not in_quotes
            out.append(" ")
        elif not in_quotes:
            out.append(ch)
        i += 1
    return "".join(out)


def _count_decimal_commas_outside_quotes(line: str) -> int:
    """Count commas that appear inside LATAM decimal patterns (e.g. ``1250,5``) outside quotes."""
    unquoted = _strip_quoted_segments(line)
    return len(_DECIMAL_COMMA_RE.findall(unquoted))


def _parse_sample_rows(lines: list[str], delimiter: str) -> list[list[str]]:
    """Parse sample lines with ``csv.reader`` resiliently."""
    sample_text = "\n".join(lines)
    try:
        return list(csv.reader(io.StringIO(sample_text, newline=""), delimiter=delimiter))
    except csv.Error:
        rows: list[list[str]] = []
        for line in lines:
            try:
                parsed = next(csv.reader(io.StringIO(line, newline=""), delimiter=delimiter), [])
                rows.append(parsed)
            except csv.Error:
                rows.append([line])
        return rows


def detect_delimiter(text: str) -> str:
    """Detect CSV delimiter robustly for LATAM/ERP files using csv.reader modal consistency.

    Penalizes decimal commas (``\\d,\\d{1,2}(?!\\d)``) when evaluating ``","``, prioritizes
    modal column-width consistency over raw character counts, and falls back to
    ``csv.Sniffer`` on ties.
    """
    all_lines = text.splitlines()
    if not all_lines:
        return ","

    # Slice lines 5..25 (0-indexed) to skip ERP metadata banners above headers
    window = [line for line in all_lines[5:26] if line.strip()]
    if len(window) < 2:
        window = [line for line in all_lines[:26] if line.strip()]
    if not window:
        return ","

    scored_candidates: list[tuple[tuple[float, float, float, int], str]] = []

    for delim in SUPPORTED_CSV_DELIMITERS:
        parsed_rows = _parse_sample_rows(window, delim)
        if not parsed_rows:
            continue

        widths = [len(row) for row in parsed_rows]
        multi_widths = [w for w in widths if w > 1]
        if not multi_widths:
            continue

        width_counts = Counter(multi_widths)
        modal_width, modal_hits = max(
            width_counts.items(),
            key=lambda kv: (kv[1], kv[0]),
        )
        total_rows = len(widths)
        multi_ratio = len(multi_widths) / total_rows
        modal_consistency = modal_hits / total_rows

        raw_delims_per_row = [max(0, w - 1) for w in widths]
        total_raw_delims = sum(raw_delims_per_row)

        if delim == ",":
            dec_counts = [_count_decimal_commas_outside_quotes(line) for line in window]
            total_dec_commas = sum(dec_counts)
            total_eff_delims = max(0, total_raw_delims - total_dec_commas)
            non_dec_ratio = (
                total_eff_delims / total_raw_delims if total_raw_delims > 0 else 0.0
            )
            if len(parsed_rows) == len(window):
                eff_delims_per_row = [
                    max(0, raw_d - dec_d)
                    for raw_d, dec_d in zip(raw_delims_per_row, dec_counts)
                ]
            else:
                eff_delims_per_row = [raw_d * non_dec_ratio for raw_d in raw_delims_per_row]
            eff_multi_ratio = (
                sum(1 for e in eff_delims_per_row if e > 0) / total_rows
            )
            eff_consistency = modal_consistency * non_dec_ratio
            eff_median = float(statistics.median(eff_delims_per_row))
        else:
            eff_multi_ratio = multi_ratio
            eff_consistency = modal_consistency
            eff_median = float(statistics.median(raw_delims_per_row))

        score = (
            round(eff_consistency, 6),
            round(eff_multi_ratio, 6),
            round(eff_median, 6),
            modal_width,
        )
        scored_candidates.append((score, delim))

    if not scored_candidates:
        try:
            dialect = csv.Sniffer().sniff(
                "\n".join(window),
                delimiters="".join(SUPPORTED_CSV_DELIMITERS),
            )
            if dialect.delimiter in SUPPORTED_CSV_DELIMITERS:
                return dialect.delimiter
        except csv.Error:
            pass
        return ","

    best_score = max(score for score, _ in scored_candidates)
    tied = [delim for score, delim in scored_candidates if score == best_score]

    if len(tied) > 1:
        try:
            dialect = csv.Sniffer().sniff(
                "\n".join(window),
                delimiters="".join(tied),
            )
            if dialect.delimiter in tied:
                return dialect.delimiter
        except csv.Error:
            pass

    return tied[0]


def _sanitize_headers(raw_headers: list[Any], target_width: int) -> tuple[list[str], list[str]]:
    """Trim header whitespace, protect internal column names, name blanks col_{idx+1}, and deduplicate.

    Returns ``(clean_headers, unnamed_cols)``.
    """
    padded = list(raw_headers) + [None] * max(0, target_width - len(raw_headers))
    clean_headers: list[str] = []
    unnamed_cols: list[str] = []
    seen: set[str] = set()
    base_counts: dict[str, int] = {}

    for idx, cell in enumerate(padded):
        raw_text = "" if cell is None else str(cell).strip()
        is_unnamed = raw_text == ""
        base_name = f"col_{idx + 1}" if is_unnamed else raw_text

        if base_name in _RESERVED_INTERNAL_COLS:
            base_name = f"{base_name}_src"

        if base_name not in seen:
            final_name = base_name
            base_counts[base_name] = 1
        else:
            suffix = base_counts.get(base_name, 1) + 1
            while f"{base_name}_{suffix}" in seen:
                suffix += 1
            final_name = f"{base_name}_{suffix}"
            base_counts[base_name] = suffix

        seen.add(final_name)
        clean_headers.append(final_name)
        if is_unnamed:
            unnamed_cols.append(final_name)

    return clean_headers, unnamed_cols


def _is_row_completely_empty(row: list[Any]) -> bool:
    """Return True if every cell in the row is None or whitespace-only."""
    return all(cell is None or str(cell).strip() == "" for cell in row)


def _trim_trailing_empty_rows(rows: list[list[Any]]) -> list[list[Any]]:
    """Remove completely empty rows at the end of a dataset."""
    end = len(rows)
    while end > 0 and _is_row_completely_empty(rows[end - 1]):
        end -= 1
    return rows[:end]


def _cell_to_raw_preview_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _cell_to_polars_str(value: Any) -> str | None:
    """Convert cell to string without stripping data whitespace; empty cells become None."""
    if value is None:
        return None
    text = str(value)
    if text == "":
        return None
    return text


def _build_dataframe(
    all_rows: list[list[Any]],
    header_row: int,
) -> tuple[pl.DataFrame, list[str]]:
    """Construct a Polars all-string DataFrame starting from ``header_row``."""
    if header_row < 0:
        header_row = 0

    if not all_rows or header_row >= len(all_rows):
        return pl.DataFrame(), []

    raw_header = list(all_rows[header_row])
    data_rows = _trim_trailing_empty_rows(all_rows[header_row + 1 :])

    max_width = len(raw_header)
    for row in data_rows:
        if len(row) > max_width:
            max_width = len(row)

    if max_width == 0:
        return pl.DataFrame(), []

    headers, unnamed_cols = _sanitize_headers(raw_header, max_width)

    columns_data: dict[str, list[str | None]] = {h: [] for h in headers}
    for row in data_rows:
        row_len = len(row)
        for col_idx, col_name in enumerate(headers):
            val = row[col_idx] if col_idx < row_len else None
            columns_data[col_name].append(_cell_to_polars_str(val))

    schema = {h: pl.Utf8 for h in headers}
    df = pl.DataFrame(columns_data, schema=schema)
    df = df.with_columns(
        pl.arange(0, df.height, dtype=pl.Int64).alias(ROW_ID_COL)
    ).select([ROW_ID_COL, *headers])
    return df, unnamed_cols


def _ingest_csv(
    raw_bytes: bytes,
    header_row: int,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> IngestResult:
    _configure_csv_field_size_limit()

    if encoding is not None and str(encoding).strip():
        chosen_encoding = str(encoding).strip()
        try:
            text = raw_bytes.decode(chosen_encoding)
        except (LookupError, UnicodeDecodeError) as exc:
            raise ValueError(
                f"No se pudo decodificar el archivo con encoding '{chosen_encoding}': {exc}"
            ) from exc
    else:
        chosen_encoding, text = detect_encoding(raw_bytes)

    if delimiter is not None and delimiter != "":
        if not isinstance(delimiter, str) or len(delimiter) != 1:
            raise ValueError(
                f"El delimitador explícito debe ser un único carácter, recibido: {delimiter!r}."
            )
        chosen_delimiter = delimiter
    else:
        chosen_delimiter = detect_delimiter(text)

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=chosen_delimiter)
    all_rows: list[list[str]] = [row for row in reader]

    raw_preview: list[list[str]] = [
        [_cell_to_raw_preview_str(cell) for cell in row]
        for row in all_rows[:RAW_PREVIEW_LIMIT]
    ]

    df, unnamed_cols = _build_dataframe(all_rows, header_row)

    return IngestResult(
        df=df,
        file_type="csv",
        encoding=chosen_encoding,
        delimiter=chosen_delimiter,
        sheet_names=[],
        sheet_name=None,
        header_row=header_row,
        raw_preview=raw_preview,
        unnamed_cols=unnamed_cols,
    )


def _ingest_xlsx(
    raw_bytes: bytes,
    sheet_name: str | None,
    header_row: int,
) -> IngestResult:
    wb = openpyxl.load_workbook(
        io.BytesIO(raw_bytes),
        read_only=True,
        data_only=True,
    )
    try:
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            return IngestResult(
                df=pl.DataFrame(),
                file_type="xlsx",
                encoding=None,
                delimiter=None,
                sheet_names=[],
                sheet_name=None,
                header_row=header_row,
                raw_preview=[],
                unnamed_cols=[],
            )

        if sheet_name is not None:
            if sheet_name not in sheet_names:
                raise ValueError(
                    f"La hoja '{sheet_name}' no existe en el archivo Excel. "
                    f"Hojas disponibles: {', '.join(sheet_names)}."
                )
            selected_sheet = sheet_name
        else:
            selected_sheet = sheet_names[0]

        ws = wb[selected_sheet]
        ws.reset_dimensions()

        all_rows: list[list[Any]] = []
        raw_preview: list[list[str]] = []
        consecutive_empty = 0

        for row_idx, row_tuple in enumerate(ws.iter_rows(values_only=True)):
            row_list = list(row_tuple)
            if _is_row_completely_empty(row_list):
                consecutive_empty += 1
                if consecutive_empty > MAX_CONSECUTIVE_EMPTY_ROWS:
                    break
            else:
                consecutive_empty = 0

            all_rows.append(row_list)
            if row_idx < RAW_PREVIEW_LIMIT:
                raw_preview.append([_cell_to_raw_preview_str(cell) for cell in row_list])
    finally:
        wb.close()

    df, unnamed_cols = _build_dataframe(all_rows, header_row)

    return IngestResult(
        df=df,
        file_type="xlsx",
        encoding=None,
        delimiter=None,
        sheet_names=sheet_names,
        sheet_name=selected_sheet,
        header_row=header_row,
        raw_preview=raw_preview,
        unnamed_cols=unnamed_cols,
    )


def ingest_file(
    raw_bytes: bytes,
    filename: str,
    sheet_name: str | None = None,
    header_row: int = 0,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> IngestResult:
    """Ingest a CSV or XLSX file from raw bytes and return an ``IngestResult``."""
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        return _ingest_csv(
            raw_bytes=raw_bytes,
            header_row=header_row,
            encoding=encoding,
            delimiter=delimiter,
        )
    if ext == ".xlsx":
        return _ingest_xlsx(
            raw_bytes=raw_bytes,
            sheet_name=sheet_name,
            header_row=header_row,
        )
    raise ValueError(f"Formato no soportado '{ext}'. Solo se permiten archivos .csv y .xlsx.")

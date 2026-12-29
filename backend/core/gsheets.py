"""Google Sheets connector supporting public XLSX export links and in-memory Service Accounts."""

from __future__ import annotations

import io
import math
import re
from typing import Any
import urllib.error
import urllib.request

from google.oauth2.service_account import Credentials
import gspread
import openpyxl
from openpyxl.utils import get_column_letter
import polars as pl

from core.ingestor import ROW_ID_COL

MAX_GSHEET_DOWNLOAD_BYTES = 30 * 1024 * 1024  # 30 MB
_DOWNLOAD_CHUNK_SIZE = 64 * 1024  # 64 KB
_EXCEL_MAX_CELL_CHARS = 32_767

_SHEET_URL_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9\-_]+)")
_SHEET_ID_RE = re.compile(r"^[a-zA-Z0-9\-_]{15,}$")
_EXCEL_FORBIDDEN_SHEET_RE = re.compile(r"[/\\:*?\[\]]")
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_READONLY_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
_READWRITE_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def extract_spreadsheet_id(url_or_id: str) -> str:
    """Extract the spreadsheet ID from a Google Sheets URL or validate a direct ID."""
    if not url_or_id or not str(url_or_id).strip():
        raise ValueError("Debe ingresar una URL o ID de Google Sheets.")

    cleaned = str(url_or_id).strip()
    match = _SHEET_URL_RE.search(cleaned)
    if match:
        return match.group(1)

    if _SHEET_ID_RE.match(cleaned):
        return cleaned

    raise ValueError(
        "URL o ID de Google Sheets inválido. Use un enlace del tipo "
        "'https://docs.google.com/spreadsheets/d/<ID>/edit' o el ID directo."
    )


def _safe_filename_stem(text: str, fallback: str) -> str:
    stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in text)
    stem = stem.strip("_")
    return stem or fallback


def _unique_excel_sheet_title(raw_title: str | None, used_lower: set[str]) -> str:
    """Sanitize a worksheet title for Excel (forbidden chars + <=31 chars + case-insensitive dedup)."""
    cleaned = _XML_ILLEGAL_RE.sub("", str(raw_title or ""))
    cleaned = _EXCEL_FORBIDDEN_SHEET_RE.sub("_", cleaned).strip().strip("'")
    base = (cleaned or "Hoja")[:31]

    candidate = base
    counter = 2
    while candidate.lower() in used_lower:
        suffix = f"_{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1

    used_lower.add(candidate.lower())
    return candidate


def _sanitize_sa_cell(value: Any) -> str:
    """Clean illegal XML control chars and enforce Excel's per-cell length limit."""
    text = _XML_ILLEGAL_RE.sub("", "" if value is None else str(value))
    if len(text) > _EXCEL_MAX_CELL_CHARS:
        text = text[:_EXCEL_MAX_CELL_CHARS]
    return text


def fetch_google_sheet_bytes(
    url_or_id: str,
    credentials_json: dict[str, Any] | None = None,
) -> tuple[bytes, str]:
    """Download a Google Sheet as in-memory XLSX bytes ready for ``ingestor.py``.

    - Without ``credentials_json``: fetches the public XLSX export URL (15s timeout, 30 MB cap).
    - With ``credentials_json``: authenticates in memory via Service Account + gspread
      and builds an XLSX workbook containing all worksheets safely.
    """
    spreadsheet_id = extract_spreadsheet_id(url_or_id)

    if credentials_json is None:
        export_url = (
            f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=xlsx"
        )
        req = urllib.request.Request(
            export_url,
            headers={"User-Agent": "DataPrepStudio/4.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                content_type = (response.headers.get("Content-Type") or "").lower()
                raw_cl = response.headers.get("Content-Length")
                if raw_cl:
                    try:
                        if int(raw_cl) > MAX_GSHEET_DOWNLOAD_BYTES:
                            raise ValueError(
                                "El archivo de Google Sheets excede el límite máximo permitido de 30 MB."
                            )
                    except ValueError as exc:
                        if "30 MB" in str(exc):
                            raise

                chunks: list[bytes] = []
                total_read = 0
                while True:
                    chunk = response.read(_DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_read += len(chunk)
                    if total_read > MAX_GSHEET_DOWNLOAD_BYTES:
                        raise ValueError(
                            "El archivo de Google Sheets excede el límite máximo permitido de 30 MB."
                        )
                    chunks.append(chunk)
                raw_bytes = b"".join(chunks)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise PermissionError(
                    f"Acceso denegado a Google Sheets (HTTP {exc.code}). "
                    "Comparte la hoja como 'Cualquier persona con el enlace' (Lector) "
                    "o adjunta credenciales JSON de Service Account."
                ) from exc
            if exc.code == 404:
                raise FileNotFoundError(
                    "No se encontró el archivo de Google Sheets (HTTP 404). "
                    "Verifica que la URL o ID sea correcto."
                ) from exc
            raise RuntimeError(
                f"Error al descargar Google Sheets (HTTP {exc.code})."
            ) from exc
        except (TimeoutError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", None) or str(exc) or "tiempo de espera agotado"
            raise ConnectionError(
                f"No se pudo conectar con Google Sheets: {reason}"
            ) from exc

        # Google redirects private sheets to an HTML sign-in page with HTTP 200
        if "text/html" in content_type or not raw_bytes.startswith(b"PK"):
            raise PermissionError(
                "La hoja de Google Sheets es privada o requiere autenticación. "
                "Compártela como 'Cualquier persona con el enlace' (Lector) "
                "o proporciona credenciales JSON de Service Account."
            )

        filename = f"gsheet_{spreadsheet_id[:10]}.xlsx"
        return raw_bytes, filename

    if not isinstance(credentials_json, dict) or not credentials_json:
        raise ValueError("Las credenciales de Service Account deben ser un objeto JSON válido.")

    try:
        creds = Credentials.from_service_account_info(
            credentials_json,
            scopes=_READONLY_SCOPES,
        )
        client = gspread.authorize(creds)
        spreadsheet = client.open_by_key(spreadsheet_id)
        worksheets = spreadsheet.worksheets()
    except gspread.exceptions.APIError as exc:
        raise PermissionError(
            "Error de permisos en Google Sheets API. Verifica que el correo de la "
            f"Service Account tenga acceso a la hoja: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"No se pudo autenticar o leer el Google Sheet con Service Account: {exc}"
        ) from exc

    wb = openpyxl.Workbook()
    default_ws = wb.active
    wb.remove(default_ws)
    used_titles_lower: set[str] = set()

    for gws in worksheets:
        safe_title = _unique_excel_sheet_title(gws.title, used_titles_lower)
        ws = wb.create_sheet(title=safe_title)
        rows = gws.get_all_values()
        for r_idx, row in enumerate(rows, start=1):
            for c_idx, raw_cell in enumerate(row, start=1):
                cleaned = _sanitize_sa_cell(raw_cell)
                cell = ws.cell(row=r_idx, column=c_idx)
                if cleaned.startswith("="):
                    cell.value = cleaned
                    cell.data_type = "s"
                    cell.number_format = "@"
                else:
                    cell.value = cleaned

    if not wb.sheetnames:
        wb.create_sheet(title="Sheet1")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    safe_name = _safe_filename_stem(
        spreadsheet.title or "",
        fallback=f"gsheet_{spreadsheet_id[:10]}",
    )
    return buf.getvalue(), f"{safe_name}.xlsx"


def _cell_for_gsheet(value: Any) -> Any:
    """Convert Polars cell value into a JSON-safe scalar for gspread."""
    if value is None:
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return value
    if isinstance(value, (int, bool, str)):
        return value
    return str(value)


def export_df_to_gsheet(
    df: pl.DataFrame,
    url_or_id: str,
    worksheet_name: str,
    credentials_json: dict[str, Any],
) -> dict[str, Any]:
    """Authenticate in memory with gspread and safely write ``df`` to the target tab.

    Writes new data with ``value_input_option="RAW"`` before clearing any leftover old
    rows/columns so network or API errors never wipe existing sheet data prematurely.
    """
    spreadsheet_id = extract_spreadsheet_id(url_or_id)
    target_tab = (worksheet_name or "Datos_Limpios").strip() or "Datos_Limpios"

    if not isinstance(credentials_json, dict) or not credentials_json:
        raise ValueError(
            "Se requieren credenciales JSON de Service Account válidas para escribir en Google Sheets."
        )

    try:
        creds = Credentials.from_service_account_info(
            credentials_json,
            scopes=_READWRITE_SCOPES,
        )
        client = gspread.authorize(creds)
        spreadsheet = client.open_by_key(spreadsheet_id)
    except gspread.exceptions.APIError as exc:
        raise PermissionError(
            "Sin permisos de escritura en Google Sheets. Comparte la hoja con rol 'Editor' "
            f"al correo de tu Service Account: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"Error al autenticar con Google Sheets Service Account: {exc}"
        ) from exc

    export_df = df.drop(ROW_ID_COL) if ROW_ID_COL in df.columns else df
    headers = list(export_df.columns)
    total_rows = export_df.height
    payload: list[list[Any]] = [headers]
    for row in export_df.iter_rows():
        payload.append([_cell_for_gsheet(cell) for cell in row])

    n_rows = len(payload)
    n_cols = max(1, len(headers))

    prev_row_count = 0
    prev_col_count = 0
    try:
        worksheet = spreadsheet.worksheet(target_tab)
        prev_row_count = int(worksheet.row_count)
        prev_col_count = int(worksheet.col_count)
        if prev_row_count < n_rows or prev_col_count < n_cols:
            worksheet.resize(
                rows=max(prev_row_count, n_rows),
                cols=max(prev_col_count, n_cols),
            )
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=target_tab,
            rows=max(100, n_rows),
            cols=max(26, n_cols),
        )

    worksheet.update(
        range_name="A1",
        values=payload,
        value_input_option="RAW",
    )

    # Clear leftover stale cells ONLY after the write succeeds
    ranges_to_clear: list[str] = []
    if prev_row_count > n_rows:
        last_col_letter = get_column_letter(max(prev_col_count, n_cols))
        ranges_to_clear.append(f"A{n_rows + 1}:{last_col_letter}{prev_row_count}")
    if prev_col_count > n_cols:
        start_col_letter = get_column_letter(n_cols + 1)
        end_col_letter = get_column_letter(prev_col_count)
        ranges_to_clear.append(f"{start_col_letter}1:{end_col_letter}{n_rows}")

    if ranges_to_clear:
        worksheet.batch_clear(ranges_to_clear)

    return {
        "spreadsheet_title": spreadsheet.title,
        "worksheet_name": target_tab,
        "rows_written": total_rows,
    }

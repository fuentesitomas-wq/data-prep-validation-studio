"""FastAPI backend for Data Prep Studio (Hardened Parquet+JSON sessions, __row_id, locks & security)."""

from __future__ import annotations

from collections import OrderedDict
from contextlib import asynccontextmanager
import copy
from datetime import datetime, timezone
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Literal
import urllib.parse
import uuid

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import polars as pl
from pydantic import BaseModel, Field

from core.auditor import generate_audit_markdown
from core.cleaner import (
    clean_whitespace,
    parse_numeric_currency,
    remove_diacritics,
    standardize_case,
    strip_hidden_chars,
)
from core.exporter import export_dataframe
from core.gsheets import export_df_to_gsheet, fetch_google_sheet_bytes
from core.ingestor import ROW_ID_COL, IngestResult, ingest_file
from core.integrity import (
    detect_anomalies,
    drop_column,
    drop_duplicates,
    edit_single_cell,
    impute_nulls,
    inspect_duplicates,
    normalize_fake_nulls,
)
from core.profiler import profile_dataframe
from core.recommender import generate_recommendations
from core.recipe_engine import (
    apply_recipe_steps,
    build_recipe_json,
    generate_standalone_python,
    prune_cell_states,
    validate_operation_and_params,
)
from core.validator import (
    InvalidRegexError,
    apply_fuzzy_mapping,
    detect_fuzzy_groups,
    unify_dates_iso,
    validate_column_rule,
)

# ---------------------------------------------------------------------------
# Logging & Global Configuration
# ---------------------------------------------------------------------------

logger = logging.getLogger("dpvs")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    logger.addHandler(_handler)
logger.setLevel(logging.INFO)

MAX_PREVIEW_ROWS = 10_000
MAX_DIFF_SAMPLES = 50
MAX_HISTORY = 25
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
_UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MB
MAX_RAM_SESSIONS = 12
SESSIONS_DIR = Path(__file__).resolve().parent / ".sessions"
SESSION_TTL_SECONDS = 24 * 60 * 60  # 24 horas
_CLEANUP_INTERVAL_SECONDS = 30 * 60  # 30 minutos

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z"
)

# LRU in-memory session cache backed by Parquet + JSON folders on disk
SESSIONS: OrderedDict[str, dict[str, Any]] = OrderedDict()
SESSION_LOCKS: dict[str, threading.RLock] = {}
_STORE_LOCK = threading.RLock()
_LAST_CLEANUP_TS = 0.0


def _is_valid_session_id(session_id: str) -> bool:
    """Strictly validate UUIDv4-formatted session IDs (blocks path traversal & newline bypass)."""
    if not isinstance(session_id, str) or not _UUID_RE.fullmatch(session_id):
        return False
    try:
        parsed = uuid.UUID(session_id)
        return str(parsed) == session_id.lower()
    except ValueError:
        return False


def _session_dir_path(session_id: str) -> Path | None:
    if not _is_valid_session_id(session_id):
        return None
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    return SESSIONS_DIR / session_id


def _get_session_lock(session_id: str) -> threading.RLock:
    with _STORE_LOCK:
        lock = SESSION_LOCKS.get(session_id)
        if lock is None:
            lock = threading.RLock()
            SESSION_LOCKS[session_id] = lock
        return lock


def _cleanup_expired_sessions(force: bool = False) -> None:
    """Remove expired session folders (>24h) and legacy pickle artifacts from disk."""
    global _LAST_CLEANUP_TS
    now = time.time()
    if not force and (now - _LAST_CLEANUP_TS) < _CLEANUP_INTERVAL_SECONDS:
        return
    _LAST_CLEANUP_TS = now

    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    cutoff = now - SESSION_TTL_SECONDS

    for entry in SESSIONS_DIR.iterdir():
        try:
            # Remove any legacy .pkl / .pkl.tmp files left from earlier versions
            if entry.is_file() and (
                entry.name.endswith(".pkl") or entry.name.endswith(".pkl.tmp")
            ):
                entry.unlink(missing_ok=True)
                continue

            if not entry.is_dir():
                continue

            meta_path = entry / "meta.json"
            mtime = meta_path.stat().st_mtime if meta_path.is_file() else entry.stat().st_mtime
            if mtime < cutoff:
                sid = entry.name
                with _STORE_LOCK:
                    SESSIONS.pop(sid, None)
                    SESSION_LOCKS.pop(sid, None)
                shutil.rmtree(entry, ignore_errors=True)
                logger.info("Cleaned up expired session directory: %s", sid)
        except OSError as exc:
            logger.warning("Failed inspecting/cleaning session entry %s: %s", entry, exc)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _cleanup_expired_sessions(force=True)
    yield


app = FastAPI(
    title="Data Prep Studio API",
    version="4.2.0",
    description=(
        "Ingesta inteligente, Rayos X, limpieza, validación, integridad, historial, "
        "recetas portables, Google Sheets y auditoría con persistencia Parquet+JSON."
    ),
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def sanitized_validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Return HTTP 422 stripping raw 'input' payloads so secrets (e.g. private_key) never leak."""
    sanitized_errors = [
        {
            "loc": err.get("loc"),
            "msg": err.get("msg"),
            "type": err.get("type"),
        }
        for err in exc.errors()
    ]
    logger.warning("Request validation error (%d issue(s))", len(sanitized_errors))
    return JSONResponse(
        status_code=422,
        content={"detail": sanitized_errors},
    )


@app.exception_handler(pl.exceptions.PolarsError)
async def polars_exception_handler(
    _request: Request,
    exc: pl.exceptions.PolarsError,
) -> JSONResponse:
    """Catch unexpected Polars errors and return clean JSON without leaking raw stack traces."""
    logger.exception("Unhandled PolarsError during request: %s", exc)
    return JSONResponse(
        status_code=400,
        content={"detail": "Error al procesar los datos de la tabla."},
    )


# ---------------------------------------------------------------------------
# Serialization & Disk Persistence Helpers (Parquet + JSON, zero pickle)
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _to_json_safe_value(value: Any) -> Any:
    """Guarantee JSON-safe primitives with no NaN or Infinity."""
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively sanitize structures so json.dumps(..., allow_nan=False) always succeeds."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    return str(obj)


def _content_disposition_attachment(filename: str) -> str:
    """Build strict ASCII + RFC 5987 Content-Disposition header for safe downloads."""
    clean_name = Path(filename).name.replace("\r", "").replace("\n", "")
    ascii_fallback = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in ("-", "_", ".")) else "_"
        for ch in clean_name
    ).strip("_") or "download"
    utf8_quoted = urllib.parse.quote(clean_name, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_quoted}'


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    tmp_path = target_path.with_name(f"{target_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp_path.open("wb") as f:
            f.write(data)
        os.replace(tmp_path, target_path)
    except OSError:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_parquet(target_path: Path, df: pl.DataFrame) -> None:
    tmp_path = target_path.with_name(f"{target_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        df.write_parquet(tmp_path)
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _put_ram_session(session_id: str, session: dict[str, Any]) -> None:
    """Insert or refresh a session in the LRU RAM cache, evicting oldest entries to disk."""
    with _STORE_LOCK:
        SESSIONS[session_id] = session
        SESSIONS.move_to_end(session_id)
        while len(SESSIONS) > MAX_RAM_SESSIONS:
            evicted_id, _ = SESSIONS.popitem(last=False)
            logger.info("Evicted LRU session %s from RAM (retained on disk).", evicted_id)


def _save_session(
    session_id: str,
    session: dict[str, Any] | None = None,
    *,
    raw_bytes: bytes | None = None,
    write_base: bool = False,
) -> None:
    """Persist session data atomically as Parquet + JSON inside backend/.sessions/{session_id}/."""
    target_session = session
    if target_session is None:
        with _STORE_LOCK:
            target_session = SESSIONS.get(session_id)
    if target_session is None:
        return

    session_dir = _session_dir_path(session_id)
    if session_dir is None:
        return

    try:
        session_dir.mkdir(parents=True, exist_ok=True)

        if raw_bytes is not None:
            raw_path = session_dir / "raw_source.bin"
            if not raw_path.exists():
                _atomic_write_bytes(raw_path, raw_bytes)

        if write_base:
            _atomic_write_parquet(session_dir / "base.parquet", target_session["base_df"])

        _atomic_write_parquet(session_dir / "current.parquet", target_session["df"])

        meta_payload = _sanitize_for_json(
            {
                "filename": target_session["filename"],
                "file_type": target_session["file_type"],
                "sheet_name": target_session["sheet_name"],
                "sheet_names": target_session["sheet_names"],
                "header_row": target_session["header_row"],
                "encoding": target_session["encoding"],
                "delimiter": target_session["delimiter"],
                "raw_preview": target_session["raw_preview"],
                "unnamed_cols": target_session["unnamed_cols"],
                "base_unnamed_cols": target_session.get(
                    "base_unnamed_cols", target_session["unnamed_cols"]
                ),
                "column_rules": target_session.get("column_rules") or {},
                "cell_states": target_session["cell_states"],
                "applied_steps": target_session["applied_steps"],
                "initial_profile": target_session["initial_profile"],
                "updated_at": _utc_now_iso(),
            }
        )
        meta_bytes = json.dumps(meta_payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _atomic_write_bytes(session_dir / "meta.json", meta_bytes)
    except Exception as exc:
        logger.exception("Failed persisting session %s to disk: %s", session_id, exc)


def _get_session(session_id: str) -> dict[str, Any] | None:
    """Retrieve session from LRU RAM cache or reload from Parquet+JSON directory on disk."""
    if not _is_valid_session_id(session_id):
        return None

    with _STORE_LOCK:
        cached = SESSIONS.get(session_id)
        if cached is not None:
            SESSIONS.move_to_end(session_id)
            return cached

    session_dir = _session_dir_path(session_id)
    if session_dir is None or not session_dir.is_dir():
        return None

    meta_path = session_dir / "meta.json"
    current_path = session_dir / "current.parquet"
    base_path = session_dir / "base.parquet"
    if not (meta_path.is_file() and current_path.is_file() and base_path.is_file()):
        logger.warning("Incomplete session directory on disk for %s", session_id)
        return None

    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            logger.error("Corrupted meta.json for session %s: expected dict", session_id)
            return None
        current_df = pl.read_parquet(current_path)
        base_df = pl.read_parquet(base_path)
    except Exception as exc:
        logger.exception("Failed loading persisted session %s from disk: %s", session_id, exc)
        return None

    loaded: dict[str, Any] = {
        "filename": meta.get("filename", "dataset"),
        "file_type": meta.get("file_type", "csv"),
        "df": current_df,
        "base_df": base_df,
        "sheet_name": meta.get("sheet_name"),
        "sheet_names": list(meta.get("sheet_names") or []),
        "header_row": int(meta.get("header_row") or 0),
        "encoding": meta.get("encoding"),
        "delimiter": meta.get("delimiter"),
        "raw_preview": list(meta.get("raw_preview") or []),
        "unnamed_cols": list(meta.get("unnamed_cols") or []),
        "base_unnamed_cols": list(
            meta.get("base_unnamed_cols", meta.get("unnamed_cols") or [])
        ),
        "initial_profile": meta.get("initial_profile") or {},
        "cell_states": meta.get("cell_states") or {},
        "column_rules": meta.get("column_rules") or {},
        "applied_steps": list(meta.get("applied_steps") or []),
        "undo_stack": [],
        "redo_stack": [],
    }
    _put_ram_session(session_id, loaded)
    return loaded


def _load_raw_source_bytes(session_id: str) -> bytes | None:
    session_dir = _session_dir_path(session_id)
    if session_dir is None:
        return None
    raw_path = session_dir / "raw_source.bin"
    if not raw_path.is_file():
        return None
    try:
        return raw_path.read_bytes()
    except OSError as exc:
        logger.exception("Failed reading raw_source.bin for session %s: %s", session_id, exc)
        return None


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------

class ReparseRequest(BaseModel):
    session_id: str
    sheet_name: str | None = None
    header_row: int = Field(default=0, ge=0)


class TransformRequest(BaseModel):
    session_id: str
    column: str | None = None
    operation: str
    params: dict[str, Any] = Field(default_factory=dict)


class PreviewDiffRequest(BaseModel):
    session_id: str
    column: str | None = None
    operation: str
    params: dict[str, Any] = Field(default_factory=dict)


class FuzzyGroupsRequest(BaseModel):
    session_id: str
    column: str
    threshold: int = Field(default=82, ge=50, le=100)


class DuplicatesInspectRequest(BaseModel):
    session_id: str
    subset: list[str] | None = None


class PatchCellRequest(BaseModel):
    session_id: str
    row_id: int | None = Field(default=None, ge=0)
    row_index: int | None = Field(default=None, ge=0)
    column: str
    value: str | None = None


class ApplyRecipeRequest(BaseModel):
    session_id: str
    recipe: dict[str, Any]
    strict: bool = False


class GSheetsImportRequest(BaseModel):
    url: str
    credentials_json: dict[str, Any] | None = None


class GSheetsExportRequest(BaseModel):
    session_id: str
    url: str
    worksheet_name: str = "Datos_Limpios"
    credentials_json: dict[str, Any]


# ---------------------------------------------------------------------------
# Session State & Execution Helpers
# ---------------------------------------------------------------------------

def _visible_columns(df: pl.DataFrame) -> list[str]:
    return [c for c in df.columns if c != ROW_ID_COL]


def _serialize_preview_rows(df: pl.DataFrame) -> tuple[list[dict[str, Any]], int, int]:
    """Serialize up to MAX_PREVIEW_ROWS rows as JSON-safe dicts including internal __row_id."""
    total_rows = df.height
    preview_df = df.head(MAX_PREVIEW_ROWS)
    raw_dicts = preview_df.to_dicts()
    rows = [
        {k: _to_json_safe_value(v) for k, v in row.items()}
        for row in raw_dicts
    ]
    return rows, total_rows, len(rows)


def _snapshot_state(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "df": session["df"].clone(),
        "cell_states": copy.deepcopy(session["cell_states"]),
        "applied_steps": copy.deepcopy(session["applied_steps"]),
        "unnamed_cols": list(session.get("unnamed_cols") or []),
        "column_rules": copy.deepcopy(session.get("column_rules") or {}),
    }


def _push_undo_snapshot(session: dict[str, Any]) -> None:
    """Push current session state onto in-memory undo_stack (bounded to MAX_HISTORY) and clear redo_stack."""
    session["undo_stack"].append(_snapshot_state(session))
    if len(session["undo_stack"]) > MAX_HISTORY:
        session["undo_stack"] = session["undo_stack"][-MAX_HISTORY:]
    session["redo_stack"].clear()


def _build_session_payload(
    session_id: str,
    session: dict[str, Any],
    profile: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    df: pl.DataFrame = session["df"]
    rows, total_rows, preview_rows = _serialize_preview_rows(df)
    payload: dict[str, Any] = {
        "session_id": session_id,
        "filename": session["filename"],
        "file_type": session["file_type"],
        "encoding": session["encoding"],
        "delimiter": session["delimiter"],
        "sheet_names": session["sheet_names"],
        "sheet_name": session["sheet_name"],
        "header_row": session["header_row"],
        "raw_preview": session["raw_preview"],
        "profile": profile,
        "columns": _visible_columns(df),
        "total_rows": total_rows,
        "preview_rows": preview_rows,
        "rows": rows,
        "cell_states": session["cell_states"],
        "applied_steps": session["applied_steps"],
        "applied_steps_count": len(session["applied_steps"]),
        "can_undo": len(session.get("undo_stack") or []) > 0,
        "can_redo": len(session.get("redo_stack") or []) > 0,
    }
    if extra:
        payload.update(extra)
    return payload


def _store_ingest_in_session(
    session_id: str,
    raw_bytes: bytes | None,
    filename: str,
    result: IngestResult,
    *,
    write_raw: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    initial_profile = profile_dataframe(
        result.df,
        unnamed_cols=result.unnamed_cols,
        cell_states={},
    )
    session: dict[str, Any] = {
        "filename": filename,
        "file_type": result.file_type,
        "df": result.df,
        "base_df": result.df.clone(),
        "sheet_name": result.sheet_name,
        "sheet_names": result.sheet_names,
        "header_row": result.header_row,
        "encoding": result.encoding,
        "delimiter": result.delimiter,
        "raw_preview": result.raw_preview,
        "unnamed_cols": list(result.unnamed_cols),
        "base_unnamed_cols": list(result.unnamed_cols),
        "initial_profile": copy.deepcopy(initial_profile),
        "cell_states": {},
        "column_rules": {},
        "applied_steps": [],
        "undo_stack": [],
        "redo_stack": [],
    }
    _put_ram_session(session_id, session)
    _save_session(
        session_id,
        session=session,
        raw_bytes=raw_bytes if write_raw else None,
        write_base=True,
    )
    return session, initial_profile


def _merge_cell_states(
    session: dict[str, Any],
    column: str,
    operation: str,
    sanitized: list[int],
    errors: list[int],
) -> None:
    """Merge newly sanitized and error __row_id lists into session['cell_states'][column]."""
    prev = session["cell_states"].get(column) or {"sanitized": [], "error": []}
    sanitized_set = set(prev.get("sanitized", []))
    error_set = set(prev.get("error", []))

    new_sanitized = set(sanitized)
    new_errors = set(errors)

    if operation == "validate_column_rule":
        error_set = new_errors
        sanitized_set -= error_set
    elif operation == "detect_anomalies":
        error_set |= new_errors
        sanitized_set -= new_errors
    elif operation in ("parse_numeric_currency", "unify_dates_iso"):
        sanitized_set |= new_sanitized
        error_set = new_errors
        sanitized_set -= error_set
    else:
        sanitized_set |= new_sanitized
        error_set -= new_sanitized
        error_set |= new_errors
        sanitized_set -= new_errors

    session["cell_states"][column] = {
        "sanitized": sorted(sanitized_set),
        "error": sorted(error_set),
    }


def _execute_operation(
    df: pl.DataFrame,
    column: str | None,
    operation: str,
    params: dict[str, Any],
) -> tuple[pl.DataFrame, list[int], list[int]]:
    """Unified dispatcher for all Phase 2 & Phase 3 operations with strict allowlist validation."""
    validated_params = validate_operation_and_params(operation, params)

    if operation == "drop_duplicates":
        subset = validated_params.get("subset")
        keep = str(validated_params.get("keep", "first"))
        clean_df = drop_duplicates(df, subset=subset, keep=keep)
        return clean_df, [], []

    if not column or column == ROW_ID_COL or column not in df.columns:
        raise ValueError(
            f"La columna '{column}' no existe en la sesión actual."
        )

    if operation == "drop_column":
        updated_df = drop_column(df, column)
        return updated_df, [], []

    if operation == "clean_whitespace":
        updated_df, sanitized, errors = clean_whitespace(df, column)
    elif operation == "strip_hidden_chars":
        updated_df, sanitized, errors = strip_hidden_chars(df, column)
    elif operation == "standardize_case":
        updated_df, sanitized, errors = standardize_case(
            df,
            column,
            mode=str(validated_params.get("mode", "upper")),
        )
    elif operation == "remove_diacritics":
        updated_df, sanitized, errors = remove_diacritics(
            df,
            column,
            preserve_ñ=bool(validated_params.get("preserve_ñ", False)),
        )
    elif operation == "parse_numeric_currency":
        updated_df, sanitized, errors = parse_numeric_currency(
            df,
            column,
            target_type=str(validated_params.get("target_type", "float")),
        )
    elif operation == "unify_dates_iso":
        updated_df, sanitized, errors = unify_dates_iso(
            df,
            column,
            dayfirst=bool(validated_params.get("dayfirst", True)),
        )
    elif operation == "apply_fuzzy_mapping":
        updated_df, sanitized, errors = apply_fuzzy_mapping(
            df,
            column,
            validated_params["mappings"],
        )
    elif operation == "validate_column_rule":
        updated_df, sanitized, errors = validate_column_rule(
            df,
            column,
            rule=str(validated_params.get("rule", "")),
            custom_pattern=validated_params.get("custom_pattern"),
            fullmatch=bool(validated_params.get("fullmatch", False)),
        )
    elif operation == "normalize_fake_nulls":
        updated_df, sanitized, errors = normalize_fake_nulls(
            df,
            column,
            extra_tokens=validated_params.get("extra_tokens"),
            tokens=validated_params.get("tokens"),
        )
    elif operation == "impute_nulls":
        updated_df, sanitized, errors = impute_nulls(
            df,
            column,
            strategy=str(validated_params.get("strategy", "fixed")),
            fill_value=validated_params.get("fill_value"),
        )
    elif operation == "detect_anomalies":
        updated_df, sanitized, errors = detect_anomalies(
            df,
            column,
            rule=str(validated_params.get("rule", "iqr")),
            params=validated_params,
        )
    else:
        raise ValueError(f"Operación no soportada: '{operation}'.")

    return updated_df, sanitized, errors


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/session/{session_id}")
def get_session_state(session_id: str) -> dict[str, Any]:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    profile = profile_dataframe(
        session["df"],
        unnamed_cols=session.get("unnamed_cols") or [],
        cell_states=session.get("cell_states") or {},
    )

    return _build_session_payload(
        session_id=session_id,
        session=session,
        profile=profile,
    )


@app.delete("/api/session/{session_id}")
def delete_session(session_id: str) -> dict[str, str]:
    """Delete an active or persisted session from RAM and disk."""
    if not _is_valid_session_id(session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada.",
        )

    lock = _get_session_lock(session_id)
    with lock:
        session_dir = _session_dir_path(session_id)
        existed_in_ram = False
        with _STORE_LOCK:
            if session_id in SESSIONS:
                SESSIONS.pop(session_id, None)
                existed_in_ram = True

        existed_on_disk = bool(session_dir and session_dir.is_dir())
        if existed_on_disk and session_dir is not None:
            shutil.rmtree(session_dir, ignore_errors=True)

        if not existed_in_ram and not existed_on_disk:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada.",
            )

    with _STORE_LOCK:
        SESSION_LOCKS.pop(session_id, None)

    return {"status": "deleted", "session_id": session_id}


@app.post("/api/upload")
def upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Synchronous upload handler (runs in FastAPI threadpool) with strict 50 MB cap."""
    _cleanup_expired_sessions()

    if not file.filename:
        raise HTTPException(status_code=400, detail="El archivo no tiene nombre válido.")

    ext = Path(file.filename).suffix.lower()
    if ext not in (".csv", ".xlsx"):
        raise HTTPException(
            status_code=400,
            detail=f"Formato no soportado ({ext}). Sube un archivo .csv o .xlsx.",
        )

    chunks: list[bytes] = []
    total_size = 0
    while True:
        chunk = file.file.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail="El archivo excede el límite máximo permitido de 50 MB.",
            )
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")

    try:
        result = ingest_file(
            raw_bytes=raw_bytes,
            filename=file.filename,
            sheet_name=None,
            header_row=0,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error ingesting uploaded file '%s': %s", file.filename, exc)
        raise HTTPException(
            status_code=422,
            detail="No se pudo procesar el archivo subido. Verifica su formato e integridad.",
        ) from exc

    session_id = str(uuid.uuid4())
    session, profile = _store_ingest_in_session(
        session_id=session_id,
        raw_bytes=raw_bytes,
        filename=file.filename,
        result=result,
        write_raw=True,
    )

    return _build_session_payload(
        session_id=session_id,
        session=session,
        profile=profile,
    )


@app.post("/api/reparse")
def reparse_session(payload: ReparseRequest) -> dict[str, Any]:
    if not _is_valid_session_id(payload.session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    with _get_session_lock(payload.session_id):
        existing = _get_session(payload.session_id)
        if existing is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        raw_bytes = _load_raw_source_bytes(payload.session_id)
        if raw_bytes is None:
            raise HTTPException(
                status_code=422,
                detail="No se encontró el archivo fuente original de la sesión para re-parsear.",
            )

        try:
            result = ingest_file(
                raw_bytes=raw_bytes,
                filename=existing["filename"],
                sheet_name=payload.sheet_name,
                header_row=payload.header_row,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Error reparsing session %s: %s", payload.session_id, exc)
            raise HTTPException(
                status_code=422,
                detail="No se pudo re-parsear el archivo con los parámetros seleccionados.",
            ) from exc

        session, profile = _store_ingest_in_session(
            session_id=payload.session_id,
            raw_bytes=None,
            filename=existing["filename"],
            result=result,
            write_raw=False,
        )

        return _build_session_payload(
            session_id=payload.session_id,
            session=session,
            profile=profile,
        )


@app.post("/api/transform")
def transform_column(payload: TransformRequest) -> dict[str, Any]:
    if not _is_valid_session_id(payload.session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    with _get_session_lock(payload.session_id):
        session = _get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        df: pl.DataFrame = session["df"]
        op = payload.operation
        params = payload.params or {}

        try:
            updated_df, sanitized, errors = _execute_operation(
                df=df,
                column=payload.column,
                operation=op,
                params=params,
            )
        except (InvalidRegexError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except pl.exceptions.PolarsError as exc:
            logger.exception("PolarsError on /api/transform (%s): %s", op, exc)
            raise HTTPException(
                status_code=400,
                detail="Error de motor tabular al ejecutar la transformación.",
            ) from exc

        # Save undo snapshot only after operation succeeds
        _push_undo_snapshot(session)

        dropped_count = df.height - updated_df.height
        session["df"] = updated_df

        if op == "drop_duplicates":
            surviving_ids = (
                set(int(x) for x in updated_df[ROW_ID_COL].to_list())
                if ROW_ID_COL in updated_df.columns
                else set(range(updated_df.height))
            )
            session["cell_states"] = prune_cell_states(
                session["cell_states"],
                surviving_ids,
            )
        elif op == "drop_column" and payload.column:
            session["cell_states"].pop(payload.column, None)
            session.setdefault("column_rules", {}).pop(payload.column, None)
            if isinstance(session.get("unnamed_cols"), list):
                session["unnamed_cols"] = [
                    c for c in session["unnamed_cols"] if c != payload.column
                ]
        elif payload.column:
            _merge_cell_states(
                session=session,
                column=payload.column,
                operation=op,
                sanitized=sanitized,
                errors=errors,
            )
            if op == "validate_column_rule":
                session.setdefault("column_rules", {})[payload.column] = {
                    "rule": str(params.get("rule", "")),
                    "custom_pattern": params.get("custom_pattern"),
                    "fullmatch": bool(params.get("fullmatch", False)),
                }

        affected_count = (
            dropped_count
            if op == "drop_duplicates"
            else df.height
            if op == "drop_column"
            else len(sanitized) + len(errors)
        )

        session["applied_steps"].append(
            {
                "operation": op,
                "column": payload.column,
                "params": copy.deepcopy(params),
                "affected_count": affected_count,
                "sanitized_count": len(sanitized),
                "error_count": len(errors),
                "dropped_rows": dropped_count,
                "timestamp": _utc_now_iso(),
            }
        )

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(payload.session_id, session=session)

        return _build_session_payload(
            session_id=payload.session_id,
            session=session,
            profile=profile,
            extra={
                "last_operation": {
                    "column": payload.column,
                    "operation": op,
                    "affected_count": affected_count,
                    "sanitized_count": len(sanitized),
                    "error_count": len(errors),
                    "dropped_rows": dropped_count,
                }
            },
        )


@app.post("/api/preview-diff")
def preview_diff(payload: PreviewDiffRequest) -> dict[str, Any]:
    """Dry-run any operation on a cloned DataFrame and return before/after samples by __row_id."""
    session = _get_session(payload.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    orig_df: pl.DataFrame = session["df"]
    temp_df = orig_df.clone()
    op = payload.operation
    params = payload.params or {}

    try:
        result_df, _sanitized, errors = _execute_operation(
            df=temp_df,
            column=payload.column,
            operation=op,
            params=params,
        )
    except (InvalidRegexError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except pl.exceptions.PolarsError as exc:
        logger.exception("PolarsError on /api/preview-diff (%s): %s", op, exc)
        raise HTTPException(
            status_code=400,
            detail="Error de motor tabular al simular la vista previa.",
        ) from exc

    orig_ids = (
        [int(x) for x in orig_df[ROW_ID_COL].to_list()]
        if ROW_ID_COL in orig_df.columns
        else list(range(orig_df.height))
    )
    samples: list[dict[str, Any]] = []

    if op == "drop_duplicates":
        kept_ids = (
            set(int(x) for x in result_df[ROW_ID_COL].to_list())
            if ROW_ID_COL in result_df.columns
            else set()
        )
        dropped_positions = [
            (pos, rid) for pos, rid in enumerate(orig_ids) if rid not in kept_ids
        ]
        subset = params.get("subset") or _visible_columns(orig_df)
        col_label = (
            ", ".join(subset[:3]) + ("..." if len(subset) > 3 else "")
            if subset
            else "Todas"
        )
        for pos, rid in dropped_positions[:MAX_DIFF_SAMPLES]:
            row_dict = orig_df.row(pos, named=True)
            preview_parts = [
                f"{k}={row_dict[k]}" for k in subset[:4] if k in row_dict
            ]
            samples.append(
                {
                    "row_id": rid,
                    "row_index": rid,
                    "column": col_label,
                    "before": " | ".join(preview_parts),
                    "after": None,
                    "status": "dropped",
                }
            )
        return {
            "summary": {
                "modified_cells": 0,
                "dropped_rows": len(dropped_positions),
                "anomalies_flagged": 0,
            },
            "samples": samples,
        }

    col = payload.column or ""
    if op == "drop_column":
        orig_vals = orig_df[col].to_list()
        for rid, before_v in list(zip(orig_ids, orig_vals))[:MAX_DIFF_SAMPLES]:
            b_safe = _to_json_safe_value(before_v)
            samples.append(
                {
                    "row_id": rid,
                    "row_index": rid,
                    "column": col,
                    "before": None if b_safe is None else str(b_safe),
                    "after": None,
                    "status": "dropped",
                }
            )
        return {
            "summary": {
                "modified_cells": orig_df.height,
                "dropped_rows": 0,
                "anomalies_flagged": 0,
            },
            "samples": samples,
        }

    new_ids = (
        [int(x) for x in result_df[ROW_ID_COL].to_list()]
        if ROW_ID_COL in result_df.columns
        else list(range(result_df.height))
    )
    orig_map = dict(zip(orig_ids, orig_df[col].to_list()))
    new_map = dict(zip(new_ids, result_df[col].to_list()))

    modified_row_ids: list[int] = []
    for rid in orig_ids:
        b_safe = _to_json_safe_value(orig_map.get(rid))
        a_safe = _to_json_safe_value(new_map.get(rid))
        if b_safe != a_safe:
            modified_row_ids.append(rid)

    error_set = set(errors)
    anomalies_flagged = len(error_set)

    for rid in sorted(error_set):
        if len(samples) >= MAX_DIFF_SAMPLES:
            break
        val_safe = _to_json_safe_value(orig_map.get(rid))
        samples.append(
            {
                "row_id": rid,
                "row_index": rid,
                "column": col,
                "before": None if val_safe is None else str(val_safe),
                "after": None if val_safe is None else str(val_safe),
                "status": "anomaly",
            }
        )

    for rid in modified_row_ids:
        if len(samples) >= MAX_DIFF_SAMPLES:
            break
        if rid in error_set:
            continue
        b_safe = _to_json_safe_value(orig_map.get(rid))
        a_safe = _to_json_safe_value(new_map.get(rid))
        samples.append(
            {
                "row_id": rid,
                "row_index": rid,
                "column": col,
                "before": None if b_safe is None else str(b_safe),
                "after": None if a_safe is None else str(a_safe),
                "status": "modified",
            }
        )

    samples.sort(key=lambda item: item["row_id"])

    return {
        "summary": {
            "modified_cells": len(modified_row_ids),
            "dropped_rows": 0,
            "anomalies_flagged": anomalies_flagged,
        },
        "samples": samples,
    }


@app.post("/api/duplicates/inspect")
def api_inspect_duplicates(payload: DuplicatesInspectRequest) -> dict[str, Any]:
    session = _get_session(payload.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    try:
        return inspect_duplicates(session["df"], subset=payload.subset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/cell")
def patch_single_cell(payload: PatchCellRequest) -> dict[str, Any]:
    """Human-in-the-Loop single-cell manual edit endpoint keyed by stable __row_id."""
    if not _is_valid_session_id(payload.session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    target_row_id = payload.row_id if payload.row_id is not None else payload.row_index
    if target_row_id is None:
        raise HTTPException(
            status_code=400,
            detail="Debe especificar 'row_id' (o 'row_index') para editar una celda.",
        )

    with _get_session_lock(payload.session_id):
        session = _get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        active_rule = (session.get("column_rules") or {}).get(payload.column)
        try:
            updated_df, is_valid = edit_single_cell(
                df=session["df"],
                row_id=target_row_id,
                col=payload.column,
                new_value=payload.value,
                active_rule=active_rule,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        _push_undo_snapshot(session)

        session["df"] = updated_df
        prev = session["cell_states"].get(payload.column) or {
            "sanitized": [],
            "error": [],
        }
        sanitized_set = set(prev.get("sanitized", []))
        error_set = set(prev.get("error", []))

        if is_valid:
            error_set.discard(target_row_id)
            sanitized_set.add(target_row_id)
        else:
            sanitized_set.discard(target_row_id)
            error_set.add(target_row_id)

        session["cell_states"][payload.column] = {
            "sanitized": sorted(sanitized_set),
            "error": sorted(error_set),
        }

        session["applied_steps"].append(
            {
                "operation": "manual_edit",
                "column": payload.column,
                "params": {
                    "row_id": target_row_id,
                    "row_index": target_row_id,
                    "value": payload.value,
                },
                "affected_count": 1,
                "sanitized_count": 1 if is_valid else 0,
                "error_count": 0 if is_valid else 1,
                "dropped_rows": 0,
                "timestamp": _utc_now_iso(),
            }
        )

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(payload.session_id, session=session)

        return _build_session_payload(
            session_id=payload.session_id,
            session=session,
            profile=profile,
            extra={
                "last_operation": {
                    "column": payload.column,
                    "operation": "manual_edit",
                    "affected_count": 1,
                    "sanitized_count": 1 if is_valid else 0,
                    "error_count": 0 if is_valid else 1,
                }
            },
        )


@app.post("/api/fuzzy-groups")
def get_fuzzy_groups(payload: FuzzyGroupsRequest) -> dict[str, Any]:
    session = _get_session(payload.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    df: pl.DataFrame = session["df"]
    if payload.column == ROW_ID_COL or payload.column not in df.columns:
        raise HTTPException(
            status_code=400,
            detail=f"La columna '{payload.column}' no existe en la sesión actual.",
        )

    try:
        groups = detect_fuzzy_groups(
            df=df,
            col=payload.column,
            threshold=payload.threshold,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "column": payload.column,
        "threshold": payload.threshold,
        "groups": groups,
    }


@app.post("/api/undo/{session_id}")
def undo_session(session_id: str) -> dict[str, Any]:
    if not _is_valid_session_id(session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    with _get_session_lock(session_id):
        session = _get_session(session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        if not session["undo_stack"]:
            raise HTTPException(
                status_code=400,
                detail="No hay acciones previas para deshacer.",
            )

        session["redo_stack"].append(_snapshot_state(session))
        if len(session["redo_stack"]) > MAX_HISTORY:
            session["redo_stack"] = session["redo_stack"][-MAX_HISTORY:]

        prev_snapshot = session["undo_stack"].pop()
        session["df"] = prev_snapshot["df"]
        session["cell_states"] = prev_snapshot["cell_states"]
        session["applied_steps"] = prev_snapshot["applied_steps"]
        session["unnamed_cols"] = list(prev_snapshot.get("unnamed_cols") or [])
        session["column_rules"] = copy.deepcopy(prev_snapshot.get("column_rules") or {})

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(session_id, session=session)

        return _build_session_payload(
            session_id=session_id,
            session=session,
            profile=profile,
        )


@app.post("/api/redo/{session_id}")
def redo_session(session_id: str) -> dict[str, Any]:
    if not _is_valid_session_id(session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    with _get_session_lock(session_id):
        session = _get_session(session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        if not session["redo_stack"]:
            raise HTTPException(
                status_code=400,
                detail="No hay acciones para rehacer.",
            )

        session["undo_stack"].append(_snapshot_state(session))
        if len(session["undo_stack"]) > MAX_HISTORY:
            session["undo_stack"] = session["undo_stack"][-MAX_HISTORY:]

        next_snapshot = session["redo_stack"].pop()
        session["df"] = next_snapshot["df"]
        session["cell_states"] = next_snapshot["cell_states"]
        session["applied_steps"] = next_snapshot["applied_steps"]
        session["unnamed_cols"] = list(next_snapshot.get("unnamed_cols") or [])
        session["column_rules"] = copy.deepcopy(next_snapshot.get("column_rules") or {})

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(session_id, session=session)

        return _build_session_payload(
            session_id=session_id,
            session=session,
            profile=profile,
        )


@app.post("/api/reset/{session_id}")
def reset_session(session_id: str) -> dict[str, Any]:
    if not _is_valid_session_id(session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    with _get_session_lock(session_id):
        session = _get_session(session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        _push_undo_snapshot(session)

        session["df"] = session["base_df"].clone()
        session["cell_states"] = {}
        session["column_rules"] = {}
        session["unnamed_cols"] = list(session.get("base_unnamed_cols") or [])
        session["applied_steps"] = []

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(session_id, session=session)

        return _build_session_payload(
            session_id=session_id,
            session=session,
            profile=profile,
        )


@app.get("/api/recipe/export-json/{session_id}")
def export_recipe_json(session_id: str) -> StreamingResponse:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    try:
        recipe = build_recipe_json(session)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    content = json.dumps(recipe, ensure_ascii=False, indent=2).encode("utf-8")
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": _content_disposition_attachment("cleaning_recipe.json"),
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@app.get("/api/recipe/export-py/{session_id}")
def export_recipe_python(session_id: str) -> StreamingResponse:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    try:
        script = generate_standalone_python(session)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return StreamingResponse(
        io.BytesIO(script.encode("utf-8")),
        media_type="text/x-python; charset=utf-8",
        headers={
            "Content-Disposition": _content_disposition_attachment("pipeline_limpieza.py"),
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@app.post("/api/recipe/apply")
def apply_recipe(payload: ApplyRecipeRequest) -> dict[str, Any]:
    if not _is_valid_session_id(payload.session_id):
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    steps = payload.recipe.get("steps")
    if not isinstance(steps, list):
        raise HTTPException(
            status_code=400,
            detail="El archivo de receta JSON debe contener una lista en el campo 'steps'.",
        )

    with _get_session_lock(payload.session_id):
        session = _get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
            )

        # Atomic replay: run on cloned df/states first; only commit snapshot & mutations on success
        try:
            updated_df, updated_states, newly_applied, warnings = apply_recipe_steps(
                df=session["df"].clone(),
                cell_states=copy.deepcopy(session["cell_states"]),
                steps=steps,
                strict=payload.strict,
            )
        except (ValueError, InvalidRegexError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except pl.exceptions.PolarsError as exc:
            logger.exception("PolarsError applying recipe on session %s: %s", payload.session_id, exc)
            raise HTTPException(
                status_code=400,
                detail="Error de motor tabular al aplicar la receta.",
            ) from exc

        _push_undo_snapshot(session)

        session["df"] = updated_df
        session["cell_states"] = updated_states
        session["applied_steps"].extend(newly_applied)
        col_rules = session.setdefault("column_rules", {})
        for applied_step in newly_applied:
            s_op = applied_step.get("operation")
            s_col = applied_step.get("column")
            if s_op == "drop_column" and s_col:
                col_rules.pop(s_col, None)
                if isinstance(session.get("unnamed_cols"), list):
                    session["unnamed_cols"] = [
                        c for c in session["unnamed_cols"] if c != s_col
                    ]
            elif s_op == "validate_column_rule" and s_col:
                s_params = applied_step.get("params") or {}
                col_rules[s_col] = {
                    "rule": str(s_params.get("rule", "")),
                    "custom_pattern": s_params.get("custom_pattern"),
                    "fullmatch": bool(s_params.get("fullmatch", False)),
                }

        profile = profile_dataframe(
            session["df"],
            unnamed_cols=session["unnamed_cols"],
            cell_states=session["cell_states"],
        )
        _save_session(payload.session_id, session=session)

        return _build_session_payload(
            session_id=payload.session_id,
            session=session,
            profile=profile,
            extra={
                "warnings": warnings,
                "recipe_applied_count": len(newly_applied),
            },
        )


@app.get("/api/audit/{session_id}")
def export_audit_report(session_id: str) -> StreamingResponse:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    markdown = generate_audit_markdown(session)
    return StreamingResponse(
        io.BytesIO(markdown.encode("utf-8")),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": _content_disposition_attachment("cleaning_audit.md"),
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@app.post("/api/gsheets/import")
def import_gsheet(payload: GSheetsImportRequest) -> dict[str, Any]:
    _cleanup_expired_sessions()

    try:
        raw_bytes, filename = fetch_google_sheet_bytes(
            url_or_id=payload.url,
            credentials_json=payload.credentials_json,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ConnectionError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        result = ingest_file(
            raw_bytes=raw_bytes,
            filename=filename,
            sheet_name=None,
            header_row=0,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Error ingesting downloaded Google Sheet: %s", exc)
        raise HTTPException(
            status_code=422,
            detail="Error al procesar el Google Sheet descargado.",
        ) from exc

    session_id = str(uuid.uuid4())
    session, profile = _store_ingest_in_session(
        session_id=session_id,
        raw_bytes=raw_bytes,
        filename=filename,
        result=result,
        write_raw=True,
    )

    return _build_session_payload(
        session_id=session_id,
        session=session,
        profile=profile,
    )


@app.post("/api/gsheets/export")
def export_gsheet(payload: GSheetsExportRequest) -> dict[str, Any]:
    session = _get_session(payload.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    try:
        return export_df_to_gsheet(
            df=session["df"],
            url_or_id=payload.url,
            worksheet_name=payload.worksheet_name,
            credentials_json=payload.credentials_json,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/recommendations/{session_id}")
def get_recommendations(session_id: str) -> dict[str, Any]:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    recommendations = generate_recommendations(session)
    return {
        "session_id": session_id,
        "count": len(recommendations),
        "recommendations": recommendations,
    }


def _filter_clean_rows(
    df: pl.DataFrame,
    cell_states: dict[str, dict[str, list[int]]] | None,
) -> pl.DataFrame:
    """Keep only rows with 0 error cells (by __row_id) and 0 null/blank values across visible columns."""
    visible_cols = _visible_columns(df)
    if df.height == 0 or not visible_cols:
        return df.clone()

    states = cell_states or {}
    error_row_ids: set[int] = set()
    for col in visible_cols:
        col_state = states.get(col)
        if col_state:
            error_row_ids.update(col_state.get("error") or ())

    row_ids = (
        [int(x) for x in df[ROW_ID_COL].to_list()]
        if ROW_ID_COL in df.columns
        else list(range(df.height))
    )
    col_lists = [df[col].to_list() for col in visible_cols]
    keep_mask: list[bool] = []
    for pos, rid in enumerate(row_ids):
        if rid in error_row_ids:
            keep_mask.append(False)
            continue
        is_clean = True
        for values in col_lists:
            val = values[pos]
            if (
                val is None
                or (isinstance(val, float) and not math.isfinite(val))
                or (isinstance(val, str) and val.strip() == "")
            ):
                is_clean = False
                break
        keep_mask.append(is_clean)

    return df.filter(pl.Series(values=keep_mask, dtype=pl.Boolean))


@app.get("/api/export/{session_id}")
def export_session(
    session_id: str,
    format: Literal["csv", "xlsx", "parquet"] = Query(default="csv"),
    only_clean: bool = Query(default=False),
) -> StreamingResponse:
    session = _get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesión no encontrada o expirada. Vuelve a subir el archivo.",
        )

    df: pl.DataFrame = session["df"]
    if only_clean:
        df = _filter_clean_rows(df, session.get("cell_states"))
    if ROW_ID_COL in df.columns:
        df = df.drop(ROW_ID_COL)

    stem = Path(session["filename"]).stem
    safe_stem = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in ("-", "_")) else "_"
        for ch in stem
    )
    safe_stem = safe_stem.strip("_") or "dataset"

    try:
        buffer, media_type, ext = export_dataframe(df=df, fmt=format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    suffix = "sanas" if only_clean else "clean"
    download_name = f"{safe_stem}_{suffix}.{ext}"

    return StreamingResponse(
        buffer,
        media_type=media_type,
        headers={
            "Content-Disposition": _content_disposition_attachment(download_name),
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


# ---------------------------------------------------------------------------
# Static Frontend Serving (Native Desktop WebView2 & Single-Origin Mode)
# ---------------------------------------------------------------------------
DIST_DIR = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()

if DIST_DIR.is_dir():
    _assets_dir = DIST_DIR / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(
                status_code=404,
                detail="Endpoint de API no encontrado.",
            )

        if full_path:
            candidate = (DIST_DIR / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(DIST_DIR):
                return FileResponse(candidate)

        index_file = DIST_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)

        raise HTTPException(
            status_code=404,
            detail="Frontend compilado no encontrado. Ejecuta 'npm run build' en frontend/.",
        )

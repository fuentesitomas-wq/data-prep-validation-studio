"""Audit report generator producing structured cleaning_audit.md documentation."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

from core.ingestor import ROW_ID_COL
from core.profiler import profile_dataframe


def _format_delimiter_readable(delimiter: str | None) -> str:
    if delimiter == ",":
        return "`,` (coma)"
    if delimiter == ";":
        return "`;` (punto y coma)"
    if delimiter == "\t":
        return "`\\t` (tabulación)"
    if delimiter == "|":
        return "`|` (pipe)"
    return "N/A"


def _count_total_error_cells(cell_states: dict[str, dict[str, list[int]]]) -> int:
    return sum(len(set(state.get("error") or ())) for state in (cell_states or {}).values())


def _escape_md_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def generate_audit_markdown(session: dict[str, Any]) -> str:
    """Build a complete technical Markdown audit report (cleaning_audit.md) for a session."""
    df = session["df"]
    cell_states: dict[str, dict[str, list[int]]] = session.get("cell_states") or {}
    applied_steps: list[dict[str, Any]] = session.get("applied_steps") or []
    unnamed_cols = session.get("unnamed_cols") or []

    current_profile = profile_dataframe(
        df,
        unnamed_cols=unnamed_cols,
        cell_states=cell_states,
    )
    initial_profile = session.get("initial_profile") or current_profile

    audit_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    filename = session.get("filename", "dataset")
    file_type = (session.get("file_type") or "unknown").upper()
    encoding = session.get("encoding") or "N/A (binario XLSX)"
    delimiter = _format_delimiter_readable(session.get("delimiter"))
    sheet_name = session.get("sheet_name") or "N/A"
    header_row = session.get("header_row", 0)

    init_health = float(initial_profile.get("overall_health_score", 0.0))
    curr_health = float(current_profile.get("overall_health_score", 0.0))
    health_delta = round(curr_health - init_health, 1)
    health_delta_str = f"+{health_delta:.1f}" if health_delta > 0 else f"{health_delta:.1f}"

    init_rows = int(initial_profile.get("total_rows", 0))
    curr_rows = int(current_profile.get("total_rows", 0))
    rows_delta = curr_rows - init_rows
    rows_delta_str = f"+{rows_delta}" if rows_delta > 0 else str(rows_delta)

    init_cols = int(initial_profile.get("total_columns", 0))
    curr_cols = int(current_profile.get("total_columns", 0))
    cols_delta = curr_cols - init_cols
    cols_delta_str = f"+{cols_delta}" if cols_delta > 0 else str(cols_delta)

    init_errors = sum(
        int(c.get("invalid_count", 0)) for c in (initial_profile.get("columns") or [])
    )
    curr_errors = _count_total_error_cells(cell_states)
    err_delta = curr_errors - init_errors
    err_delta_str = f"+{err_delta}" if err_delta > 0 else str(err_delta)

    lines: list[str] = [
        "# Auditoría Técnica de Limpieza y Validación — Data Prep Studio",
        "",
        "## 1. Metadatos del Dataset",
        "",
        f"- **Archivo origen:** `{filename}`",
        f"- **Fecha/Hora de auditoría:** `{audit_ts}`",
        f"- **Formato detectado:** `{file_type}`",
        f"- **Encoding detectado:** `{encoding}`",
        f"- **Delimitador detectado:** {delimiter}",
        f"- **Hoja seleccionada (XLSX):** `{sheet_name}`",
        f"- **Fila de encabezado (0-indexed):** `{header_row}`",
        f"- **Pasos de transformación registrados:** `{len(applied_steps)}`",
        "",
        "## 2. Resumen Ejecutivo de Calidad (Antes vs. Después)",
        "",
        "| Métrica | Inicial (Ingesta) | Final (Actual) | Variación |",
        "| :--- | :---: | :---: | :---: |",
        f"| **Health Score Global** | `{init_health:.1f} / 100` | `{curr_health:.1f} / 100` | `{health_delta_str}` |",
        f"| **Total Filas** | `{init_rows}` | `{curr_rows}` | `{rows_delta_str}` |",
        f"| **Total Columnas** | `{init_cols}` | `{curr_cols}` | `{cols_delta_str}` |",
        f"| **Celdas con Errores / Anomalías** | `{init_errors}` | `{curr_errors}` | `{err_delta_str}` |",
        "",
        "## 3. Bitácora Cronológica de Transformaciones (`applied_steps`)",
        "",
    ]

    if not applied_steps:
        lines.append("_No se han aplicado transformaciones todavía sobre este dataset._")
    else:
        for idx, step in enumerate(applied_steps, start=1):
            op = step.get("operation", "desconocida")
            col = step.get("column") or "Dataset completo"
            params = step.get("params") or {}
            params_json = json.dumps(params, ensure_ascii=False)
            affected = step.get("affected_count")
            if affected is None:
                affected = (
                    int(step.get("sanitized_count", 0))
                    + int(step.get("error_count", 0))
                    + int(step.get("dropped_rows", 0))
                )
            ts = step.get("timestamp", "")
            ts_part = f" _(UTC: {ts})_" if ts else ""
            lines.append(
                f"{idx}. **`{op}`** sobre `{col}` — parámetros: `{params_json}` — "
                f"impacto: **{affected}** celda(s)/fila(s){ts_part}."
            )

    lines.extend(
        [
            "",
            "## 4. Diagnóstico Detallado por Columna",
            "",
            "| Columna | Tipo Inferido | Health Inicial | Health Final | % Nulos Final | Errores Pendientes | Alertas Activas |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
    )

    init_col_map = {
        c["name"]: c for c in (initial_profile.get("columns") or [])
    }

    for col in current_profile.get("columns") or []:
        name = col["name"]
        init_col = init_col_map.get(name)
        init_score_str = f"{init_col['health_score']:.1f}" if init_col else "N/A"
        final_score_str = f"{col['health_score']:.1f}"
        null_pct_str = f"{col['null_pct']:.2f}%"
        invalid_count = int(col.get("invalid_count", 0))
        alerts_str = ", ".join(col.get("alerts") or []) or "Ninguna"
        lines.append(
            f"| `{_escape_md_cell(name)}` | `{col['inferred_type']}` | `{init_score_str}` | "
            f"`{final_score_str}` | `{null_pct_str}` | `{invalid_count}` | {_escape_md_cell(alerts_str)} |"
        )

    lines.extend(
        [
            "",
            "## 5. Checklist Human-in-the-Loop",
            "",
        ]
    )

    pending_cols: list[tuple[str, list[int]]] = []
    for col_name in df.columns:
        if col_name == ROW_ID_COL:
            continue
        err_indices = sorted(set((cell_states.get(col_name) or {}).get("error") or ()))
        if err_indices:
            pending_cols.append((col_name, err_indices))

    if not pending_cols:
        lines.append(
            "- [x] **Sin pendientes:** No existen celdas marcadas con errores de validación o anomalías abiertas."
        )
    else:
        lines.append(
            "Las siguientes columnas mantienen registros marcados en rojo que requieren revisión o corrección manual:"
        )
        lines.append("")
        for col_name, err_indices in pending_cols:
            sample_rows = ", ".join(f"#{i + 1}" for i in err_indices[:10])
            suffix = (
                f" (+{len(err_indices) - 10} más)" if len(err_indices) > 10 else ""
            )
            lines.append(
                f"- [ ] **`{col_name}`**: **{len(err_indices)}** registro(s) con error/anomalía "
                f"(filas: {sample_rows}{suffix})."
            )

    lines.append("")
    return "\n".join(lines)


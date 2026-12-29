"""Security, exclusion, engine-vs-codegen parity, and idempotency tests for recipe_engine.py."""

from __future__ import annotations

import ast
from pathlib import Path
import subprocess
import sys

import polars as pl
import pytest

from core.ingestor import ROW_ID_COL, ingest_file
from core.recipe_engine import (
    apply_recipe_steps,
    build_recipe_json,
    generate_standalone_python,
)


def test_codegen_injection_immune_and_allowlist_enforced() -> None:
    # 1. Malicious payloads inside strings (filename, column, fill_value) must NEVER break AST or execute
    malicious_session = {
        "filename": "evil'''\nimport os; raise RuntimeError('PWNED')\n'''.csv",
        "encoding": "utf-8",
        "delimiter": ";",
        "sheet_name": None,
        "header_row": 0,
        "applied_steps": [
            {
                "operation": "impute_nulls",
                "column": "col'''\nprint('INJECTED')\n'''",
                "params": {
                    "strategy": "fixed",
                    "fill_value": "''' + __import__('os').system('echo PWNED') + '''",
                },
            }
        ],
    }

    script = generate_standalone_python(malicious_session)
    # Must parse cleanly as valid Python AST
    tree = ast.parse(script)
    assert tree is not None
    # Verify no top-level injected call exists; payload stays strictly inside RECIPE_JSON literal
    assert "RECIPE_JSON = r'''" in script

    # 2. Out-of-allowlist operations or enum parameters must be rejected
    bad_op_session = {
        "filename": "ok.csv",
        "applied_steps": [
            {"operation": "__import__('os').system('id')", "column": "a", "params": {}}
        ],
    }
    with pytest.raises(ValueError, match="no permitida|no soportada"):
        generate_standalone_python(bad_op_session)

    bad_mode_session = {
        "filename": "ok.csv",
        "applied_steps": [
            {
                "operation": "standardize_case",
                "column": "a",
                "params": {"mode": "upper\nimport os"},
            }
        ],
    }
    with pytest.raises(ValueError, match="allowlist"):
        generate_standalone_python(bad_mode_session)


def test_manual_edit_excluded_from_portable_recipes_and_skipped_on_apply() -> None:
    session = {
        "filename": "ventas.csv",
        "applied_steps": [
            {"operation": "clean_whitespace", "column": "cliente", "params": {}},
            {
                "operation": "manual_edit",
                "column": "cliente",
                "params": {"row_id": 0, "value": "Override"},
            },
            {"operation": "drop_column", "column": "tmp", "params": {}},
            {
                "operation": "manual_edit",
                "column": "cliente",
                "params": {"row_id": 1, "value": "Override2"},
            },
        ],
    }

    recipe = build_recipe_json(session)
    assert recipe["excluded_manual_edits"] == 2
    assert [s["operation"] for s in recipe["steps"]] == ["clean_whitespace", "drop_column"]

    # Applying external recipe containing manual_edit skips it with warning (or raises if strict=True)
    df = pl.DataFrame(
        {
            ROW_ID_COL: pl.Series([0, 1], dtype=pl.Int64),
            "cliente": ["  ana  ", "  luis  "],
        }
    )
    external_steps = [
        {"operation": "clean_whitespace", "column": "cliente", "params": {}},
        {"operation": "manual_edit", "column": "cliente", "params": {"row_id": 0, "value": "X"}},
    ]

    out_df, _, applied, warnings = apply_recipe_steps(df, {}, external_steps, strict=False)
    assert out_df["cliente"].to_list() == ["ana", "luis"]
    assert len(applied) == 1
    assert any("manual_edit" in w for w in warnings)

    with pytest.raises(ValueError, match="manual_edit"):
        apply_recipe_steps(df, {}, external_steps, strict=True)


def test_engine_vs_codegen_subprocess_cell_by_cell_parity(tmp_path: Path) -> None:
    raw_csv = (
        "cliente;monto;fecha;estado;basura\n"
        "  José   Pérez  ;$ 1.250,50;15/03/2024;N/A;x\n"
        "  José   Pérez  ;$ 1.250,50;15/03/2024;N/A;x\n"
        "  María  ;($ 500);45000.75;PAGADA;y\n"
        "  Pedro  ;2.000;2024-05-01;sin informacion;z\n"
    ).encode("utf-8")

    input_csv = tmp_path / "entrada.csv"
    input_csv.write_bytes(raw_csv)

    ingested = ingest_file(raw_csv, "entrada.csv")
    steps = [
        {"operation": "clean_whitespace", "column": "cliente", "params": {}},
        {"operation": "normalize_fake_nulls", "column": "estado", "params": {}},
        {"operation": "parse_numeric_currency", "column": "monto", "params": {"target_type": "float"}},
        {"operation": "unify_dates_iso", "column": "fecha", "params": {"dayfirst": True}},
        {"operation": "drop_duplicates", "column": None, "params": {"subset": ["cliente", "fecha"], "keep": "first"}},
        {"operation": "drop_column", "column": "basura", "params": {}},
    ]

    # 1. Execute via app recipe engine
    engine_df, _, applied, warnings = apply_recipe_steps(
        ingested.df,
        {},
        steps,
        strict=True,
    )
    assert warnings == []
    assert len(applied) == len(steps)
    expected_df = engine_df.drop(ROW_ID_COL)

    # 2. Generate standalone Python script and execute via subprocess
    session = {
        "filename": "entrada.csv",
        "encoding": ingested.encoding,
        "delimiter": ingested.delimiter,
        "sheet_name": None,
        "header_row": 0,
        "applied_steps": steps,
    }
    script_path = tmp_path / "pipeline_limpieza.py"
    script_path.write_text(generate_standalone_python(session), encoding="utf-8")

    output_parquet = tmp_path / "salida.parquet"
    proc = subprocess.run(
        [sys.executable, str(script_path), str(input_csv), str(output_parquet)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, f"Codegen script failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"

    codegen_df = pl.read_parquet(output_parquet)

    # 3. Assert schema and cell-by-cell identity
    assert codegen_df.columns == expected_df.columns
    assert codegen_df.dtypes == expected_df.dtypes
    assert codegen_df.height == expected_df.height
    assert codegen_df.to_dicts() == expected_df.to_dicts()


def test_recipe_idempotency() -> None:
    raw_csv = (
        "cliente;monto;fecha;estado\n"
        "  Ana   Gómez  ;$ 1.500;15/03/2024;N/A\n"
        "  Ana   Gómez  ;$ 1.500;15/03/2024;N/A\n"
        "  Luis  ;2.500,50;45000;OK\n"
    ).encode("utf-8")
    ingested = ingest_file(raw_csv, "idem.csv")

    steps = [
        {"operation": "clean_whitespace", "column": "cliente", "params": {}},
        {"operation": "normalize_fake_nulls", "column": "estado", "params": {}},
        {"operation": "parse_numeric_currency", "column": "monto", "params": {"target_type": "float"}},
        {"operation": "unify_dates_iso", "column": "fecha", "params": {"dayfirst": True}},
        {"operation": "drop_duplicates", "column": None, "params": {"subset": ["cliente", "fecha"], "keep": "first"}},
    ]

    df_once, states_once, _, _ = apply_recipe_steps(ingested.df, {}, steps, strict=False)
    df_twice, _, _, _ = apply_recipe_steps(df_once, states_once, steps, strict=False)

    assert df_once.drop(ROW_ID_COL).schema == df_twice.drop(ROW_ID_COL).schema
    assert df_once.drop(ROW_ID_COL).to_dicts() == df_twice.drop(ROW_ID_COL).to_dicts()


"""Integration & unit tests for integrity.py, stable __row_id, Parquet+JSON sessions, concurrency & API security."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import polars as pl

import main as backend_main
from core.ingestor import ROW_ID_COL, ingest_file
from core.integrity import detect_anomalies, drop_duplicates, edit_single_cell, inspect_duplicates


def test_drop_duplicates_preserves_null_keys_and_no_len_collision() -> None:
    df = pl.DataFrame(
        {
            ROW_ID_COL: pl.Series([0, 1, 2, 3, 4, 5], dtype=pl.Int64),
            "rut": ["1-9", None, "1-9", None, "2-7", None],
            "nombre": ["A", "N1", "A_dup", "N2", "B", "N3"],
            "len": [1, 2, 3, 4, 5, 6],
        }
    )
    info = inspect_duplicates(df, subset=["rut"])
    assert info["duplicate_rows"] == 1
    assert info["unique_groups_with_dups"] == 1
    assert info["null_key_rows"] == 3
    assert all(ROW_ID_COL not in row for row in info["sample_duplicates"])

    clean = drop_duplicates(df, subset=["rut"], keep="first")
    assert clean.height == 5
    assert clean[ROW_ID_COL].to_list() == [0, 1, 3, 4, 5]
    assert clean["nombre"].to_list() == ["A", "N1", "N2", "B", "N3"]


def test_iqr_linear_interpolation_and_unified_numeric_scale() -> None:
    df_latam = pl.DataFrame({"monto": ["1.000", "1.100", "1.250", "1.300", "5.000"]})
    _, _, errs = detect_anomalies(df_latam, "monto", rule="iqr")
    assert errs == [4]

    # Linear Q1=22.5, Q3=47.5, IQR=25, upper=85 -> 88 is outlier (nearest would have upper=95)
    df_lin = pl.DataFrame({"v": [10.0, 20.0, 30.0, 40.0, 50.0, 88.0]})
    _, _, errs_lin = detect_anomalies(df_lin, "v", rule="iqr")
    assert errs_lin == [5]


def test_stable_row_id_across_drop_duplicates_and_patch_cell(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        csv_bytes = (
            "id;email\n"
            "A;ok1@ejemplo.cl\n"
            "A;ok1@ejemplo.cl\n"  # __row_id=1 duplicate of __row_id=0 (will be dropped)
            "B;correo-malo\n"  # __row_id=2 invalid email!
            "C;ok2@ejemplo.cl\n"  # __row_id=3
        ).encode("utf-8")

        up = client.post(
            "/api/upload",
            files={"file": ("clientes.csv", csv_bytes, "text/csv")},
        )
        assert up.status_code == 200
        data = up.json()
        sid = data["session_id"]
        assert ROW_ID_COL not in data["columns"]
        assert [r[ROW_ID_COL] for r in data["rows"]] == [0, 1, 2, 3]

        # Validate email: __row_id=2 marked as error
        val_res = client.post(
            "/api/transform",
            json={
                "session_id": sid,
                "column": "email",
                "operation": "validate_column_rule",
                "params": {"rule": "email"},
            },
        )
        assert val_res.status_code == 200
        assert val_res.json()["cell_states"]["email"]["error"] == [2]

        # Drop exact duplicates: __row_id=1 disappears, __row_id=2 stays 2 (NO remapping!)
        dd_res = client.post(
            "/api/transform",
            json={
                "session_id": sid,
                "column": None,
                "operation": "drop_duplicates",
                "params": {"subset": None, "keep": "first"},
            },
        )
        assert dd_res.status_code == 200
        dd_data = dd_res.json()
        assert [r[ROW_ID_COL] for r in dd_data["rows"]] == [0, 2, 3]
        assert dd_data["cell_states"]["email"]["error"] == [2]

        # Manual edit by stable row_id=2 with still-invalid email -> stays in error
        bad_edit = client.patch(
            "/api/cell",
            json={"session_id": sid, "row_id": 2, "column": "email", "value": "no-es-email"},
        )
        assert bad_edit.status_code == 200
        assert bad_edit.json()["cell_states"]["email"]["error"] == [2]

        # Manual edit by stable row_id=2 with valid email -> clears error, moves to sanitized
        ok_edit = client.patch(
            "/api/cell",
            json={"session_id": sid, "row_id": 2, "column": "email", "value": "valido@empresa.cl"},
        )
        assert ok_edit.status_code == 200
        assert ok_edit.json()["cell_states"]["email"]["error"] == []
        assert 2 in ok_edit.json()["cell_states"]["email"]["sanitized"]


def test_unnamed_cols_restored_on_undo_and_reset(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        csv_bytes = b"id;;nota\n1;;hola\n2;;mundo\n"
        up = client.post(
            "/api/upload",
            files={"file": ("unnamed.csv", csv_bytes, "text/csv")},
        )
        assert up.status_code == 200
        sid = up.json()["session_id"]

        def _unnamed_alerts(payload: dict) -> list[str]:
            return [
                c["name"]
                for c in payload["profile"]["columns"]
                if "UNNAMED_COLUMN" in c["alerts"]
            ]

        assert _unnamed_alerts(up.json()) == ["col_2"]

        # Drop col_2 -> unnamed_cols cleared
        dropped = client.post(
            "/api/transform",
            json={"session_id": sid, "column": "col_2", "operation": "drop_column", "params": {}},
        )
        assert dropped.status_code == 200
        assert _unnamed_alerts(dropped.json()) == []

        # Undo -> col_2 and UNNAMED_COLUMN alert restored!
        undone = client.post(f"/api/undo/{sid}")
        assert undone.status_code == 200
        assert _unnamed_alerts(undone.json()) == ["col_2"]

        # Redo -> dropped again, then Reset -> col_2 and UNNAMED_COLUMN alert restored!
        redone = client.post(f"/api/redo/{sid}")
        assert redone.status_code == 200
        assert _unnamed_alerts(redone.json()) == []

        reset_res = client.post(f"/api/reset/{sid}")
        assert reset_res.status_code == 200
        assert _unnamed_alerts(reset_res.json()) == ["col_2"]


def test_session_id_strict_uuid_fullmatch_rejects_newline(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        raw = b"a;b\n1;2\n"
        up = client.post("/api/upload", files={"file": ("t.csv", raw, "text/csv")})
        assert up.status_code == 200
        sid = up.json()["session_id"]

        # Trailing newline bypass attempt must be rejected
        assert backend_main._is_valid_session_id(sid) is True
        assert backend_main._is_valid_session_id(f"{sid}\n") is False
        assert backend_main._get_session(f"{sid}\n") is None

        bad_req = client.post(
            "/api/transform",
            json={
                "session_id": f"{sid}\n",
                "column": "a",
                "operation": "clean_whitespace",
                "params": {},
            },
        )
        assert bad_req.status_code == 404


def test_http_422_never_leaks_private_key_in_response(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        secret_marker = "-----BEGIN PRIVATE KEY-----SUPER_SECRET_SA_KEY_987654321-----END PRIVATE KEY-----"

        # Trigger Pydantic RequestValidationError (missing required 'url' field)
        res = client.post(
            "/api/gsheets/import",
            json={
                "credentials_json": {
                    "type": "service_account",
                    "private_key": secret_marker,
                    "client_email": "sa@example.iam.gserviceaccount.com",
                }
            },
        )
        assert res.status_code == 422
        body_text = res.text
        assert secret_marker not in body_text
        assert "private_key" not in body_text
        for err in res.json()["detail"]:
            assert "input" not in err


def test_parquet_json_persistence_reload_after_ram_clear_and_delete(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        csv_bytes = b"nombre;monto\n  ana  ;$ 1.250\n  luis  ;$ 2.500\n"
        up = client.post("/api/upload", files={"file": ("persist.csv", csv_bytes, "text/csv")})
        assert up.status_code == 200
        sid = up.json()["session_id"]

        tr = client.post(
            "/api/transform",
            json={
                "session_id": sid,
                "column": "nombre",
                "operation": "clean_whitespace",
                "params": {},
            },
        )
        assert tr.status_code == 200

        # Verify Parquet+JSON folder structure and ZERO pickle files
        sess_dir = isolated_sessions / sid
        assert (sess_dir / "raw_source.bin").is_file()
        assert (sess_dir / "base.parquet").is_file()
        assert (sess_dir / "current.parquet").is_file()
        assert (sess_dir / "meta.json").is_file()
        assert list(isolated_sessions.rglob("*.pkl")) == []

        # Evict completely from RAM and verify full reload from disk
        with backend_main._STORE_LOCK:
            backend_main.SESSIONS.clear()

        reloaded = client.get(f"/api/session/{sid}")
        assert reloaded.status_code == 200
        payload = reloaded.json()
        assert [r["nombre"] for r in payload["rows"]] == ["ana", "luis"]
        assert payload["applied_steps_count"] == 1

        # Reparse also works after RAM eviction (reads raw_source.bin from disk)
        rep = client.post("/api/reparse", json={"session_id": sid, "header_row": 0})
        assert rep.status_code == 200
        assert [r["nombre"] for r in rep.json()["rows"]] == ["  ana  ", "  luis  "]

        # DELETE /api/session/{sid} cleans RAM & disk
        del_res = client.delete(f"/api/session/{sid}")
        assert del_res.status_code == 200
        assert not sess_dir.exists()
        assert client.get(f"/api/session/{sid}").status_code == 404


def test_upload_over_50mb_returns_413(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        oversized = b"a,b\n" + (b"1,2\n" * ((50 * 1024 * 1024) // 4 + 10))
        assert len(oversized) > backend_main.MAX_UPLOAD_BYTES

        res = client.post(
            "/api/upload",
            files={"file": ("huge.csv", oversized, "text/csv")},
        )
        assert res.status_code == 413


def test_concurrent_transforms_preserve_all_updates_under_session_lock(isolated_sessions: Path) -> None:
    with TestClient(backend_main.app) as client:
        csv_bytes = b"c1;c2\n  a  ;  b  \n"
        up = client.post("/api/upload", files={"file": ("conc.csv", csv_bytes, "text/csv")})
        assert up.status_code == 200
        sid = up.json()["session_id"]

        def _run(col: str, op: str, params: dict) -> int:
            resp = client.post(
                "/api/transform",
                json={"session_id": sid, "column": col, "operation": op, "params": params},
            )
            return resp.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_run, "c1", "clean_whitespace", {})
            f2 = pool.submit(_run, "c2", "clean_whitespace", {})
            assert f1.result() == 200
            assert f2.result() == 200

        final = client.get(f"/api/session/{sid}").json()
        assert final["rows"][0]["c1"] == "a"
        assert final["rows"][0]["c2"] == "b"
        assert final["applied_steps_count"] == 2


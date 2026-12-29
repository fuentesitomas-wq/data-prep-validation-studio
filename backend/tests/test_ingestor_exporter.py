"""Unit tests for ingestor.py, profiler.py, and exporter.py (LATAM CSV, UTF-16, XLSX & CSV formula safety)."""

from __future__ import annotations

import csv
import io
import zipfile

import openpyxl
import openpyxl.xml
import polars as pl
import pytest

from core.exporter import EXCEL_MAX_CELL_CHARS, export_dataframe
from core.ingestor import ROW_ID_COL, detect_delimiter, detect_encoding, ingest_file
from core.profiler import profile_dataframe


def test_defusedxml_enabled_in_openpyxl() -> None:
    assert openpyxl.xml.DEFUSEDXML is True


def test_latam_semicolon_delimiter_with_decimal_commas() -> None:
    assert detect_delimiter("Juan;1250,5;3,2;7,1") == ";"
    assert detect_delimiter("1,5;2,5;3,5;4,5\n2,5;3,5;4,5;5,5") == ";"

    raw = "Nombre;Monto;Peso;Tasa\nJuan;1250,5;3,2;7,1\nMaria;950,25;4,1;2,5\n".encode("utf-8")
    res = ingest_file(raw, "ventas_latam.csv")
    assert res.delimiter == ";"
    assert ROW_ID_COL in res.df.columns
    assert res.df.columns == [ROW_ID_COL, "Nombre", "Monto", "Peso", "Tasa"]
    assert res.df["Monto"].to_list() == ["1250,5", "950,25"]

    prof = profile_dataframe(res.df)
    assert prof["total_columns"] == 4
    assert all(c["name"] != ROW_ID_COL for c in prof["columns"])


def test_utf16_and_utf32_bom_ingestion_without_nuls() -> None:
    text = "Nombre;Comuna\nJosé;Ñuñoa\n"
    for expected_enc, payload in [
        ("utf-16-le", b"\xff\xfe" + text.encode("utf-16-le")),
        ("utf-16-be", b"\xfe\xff" + text.encode("utf-16-be")),
        ("utf-32-le", b"\xff\xfe\x00\x00" + text.encode("utf-32-le")),
    ]:
        enc, decoded = detect_encoding(payload)
        assert enc == expected_enc
        assert "\x00" not in decoded
        assert "\ufeff" not in decoded

        res = ingest_file(payload, f"data_{expected_enc}.csv")
        assert res.df.columns == [ROW_ID_COL, "Nombre", "Comuna"]
        assert res.df["Nombre"].to_list() == ["José"]
        assert res.df["Comuna"].to_list() == ["Ñuñoa"]


def test_reserved_columns_renamed_and_overrides_respected() -> None:
    raw = b"__orig_idx|__non_nulls|__row_id\n1|2|3\n"
    res = ingest_file(raw, "reserved.csv", encoding="utf-8", delimiter="|")
    assert res.delimiter == "|"
    assert res.df.columns == [ROW_ID_COL, "__orig_idx_src", "__non_nulls_src", "__row_id_src"]


def test_xlsx_corrupted_dimension_a1_reads_all_rows_and_unknown_sheet_raises() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resumen"
    ws.append(["ID", "Valor"])
    ws.append([1, 100])
    ws.append([2, 200])
    ws.append([3, 300])
    raw_buf = io.BytesIO()
    wb.save(raw_buf)

    tampered = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw_buf.getvalue()), "r") as zin, zipfile.ZipFile(
        tampered, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            content = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml_text = content.decode("utf-8").replace(
                    'dimension ref="A1:B4"', 'dimension ref="A1"'
                )
                content = xml_text.encode("utf-8")
            zout.writestr(item, content)

    res = ingest_file(tampered.getvalue(), "corrupt_dim.xlsx")
    assert res.df.height == 3
    assert res.df["Valor"].to_list() == ["100", "200", "300"]

    with pytest.raises(ValueError, match="no existe"):
        ingest_file(tampered.getvalue(), "corrupt_dim.xlsx", sheet_name="Inexistente")


def test_exporter_csv_and_xlsx_security_and_row_id_exclusion() -> None:
    df = pl.DataFrame(
        {
            ROW_ID_COL: pl.Series([0, 1, 2, 3, 4, 5], dtype=pl.Int64),
            "texto": [
                "=1+1",
                "@cmd",
                "-1250",
                "-1.250,50",
                "\x0bhola",
                "a" * (EXCEL_MAX_CELL_CHARS + 100),
            ],
            "num": [1.0, float("nan"), float("inf"), -2.5, 5.0, None],
        }
    )

    # CSV: BOM + formula escaping preserving negative numbers + no __row_id
    csv_buf, _, _ = export_dataframe(df, fmt="csv", safe_formulas=True, delimiter=",")
    raw_csv = csv_buf.getvalue()
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw_csv.decode("utf-8-sig"), newline="")))
    assert rows[0] == ["texto", "num"]
    assert rows[1][0] == "'=1+1"
    assert rows[2][0] == "'@cmd"
    assert rows[3][0] == "-1250"
    assert rows[4][0] == "-1.250,50"

    # XLSX: '=1+1' forced to string data_type, \x0b stripped, NaN/inf -> None, >32767 truncated, no __row_id
    xlsx_buf, _, _ = export_dataframe(df, fmt="xlsx")
    wb = openpyxl.load_workbook(xlsx_buf, data_only=False)
    ws = wb.active
    assert [ws.cell(1, c).value for c in range(1, ws.max_column + 1)] == ["texto", "num"]
    assert ws["A2"].value == "=1+1"
    assert ws["A2"].data_type == "s"
    assert ws["A2"].number_format == "@"
    assert ws["A6"].value == "hola"
    assert len(ws["A7"].value) == EXCEL_MAX_CELL_CHARS
    assert ws["B3"].value is None
    assert ws["B4"].value is None
    wb.close()

    # Parquet: no __row_id
    pq_buf, _, _ = export_dataframe(df, fmt="parquet")
    pq_df = pl.read_parquet(pq_buf)
    assert ROW_ID_COL not in pq_df.columns
    assert pq_df.columns == ["texto", "num"]


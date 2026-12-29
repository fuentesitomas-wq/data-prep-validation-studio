"""Unit tests for cleaner.py and validator.py covering Hardening Sprint 1 & 2 golden cases."""

from __future__ import annotations

import time

import polars as pl
import pytest

from core.cleaner import (
    clean_whitespace,
    parse_numeric_currency,
    parse_single_numeric_value,
    remove_diacritics,
    standardize_case,
    strip_hidden_chars,
)
from core.validator import (
    MAX_FUZZY_UNIQUES,
    apply_fuzzy_mapping,
    detect_fuzzy_groups,
    unify_dates_iso,
    validate_column_rule,
)


def test_parse_single_numeric_rejects_double_sign_non_finite_percent_and_underscore() -> None:
    assert parse_single_numeric_value("(-1.250)") == (None, "ambiguous_double_sign")
    assert parse_single_numeric_value("(-$ 1.250)") == (None, "ambiguous_double_sign")
    assert parse_single_numeric_value("($ -1.250)") == (None, "ambiguous_double_sign")
    assert parse_single_numeric_value("-(1.250)") == (None, "ambiguous_double_sign")
    assert parse_single_numeric_value("($ 1.250)") == (-1250.0, None)
    assert parse_single_numeric_value("1e400") == (None, "non_finite")
    assert parse_single_numeric_value("15%") == (None, "percentage_not_allowed")
    assert parse_single_numeric_value("1_000") == (None, "underscore_not_allowed")


def test_parse_numeric_currency_errors_and_sanitized_precision() -> None:
    df = pl.DataFrame(
        {
            "monto": [
                "(-1.250)",
                "1e400",
                "15%",
                "1_000",
                "1250",
                "$ 1.250",
                "1.250",
            ]
        }
    )
    out_f, san_f, err_f = parse_numeric_currency(df, "monto", target_type="float")
    assert err_f == [0, 1, 2, 3]
    assert 4 not in san_f  # "1250" is already plain equivalent
    assert san_f == [5, 6]
    assert out_f["monto"][5] == "1250.0"
    assert out_f["monto"][6] == "1250.0"

    # Integer target must never crash on inf or Int64 overflow
    df_int = pl.DataFrame({"m": ["1e400", "1e25", "1250", "$ 2.000"]})
    _, san_i, err_i = parse_numeric_currency(df_int, "m", target_type="int")
    assert err_i == [0, 1]
    assert san_i == [3]


def test_text_operations_reject_non_string_columns() -> None:
    df = pl.DataFrame({"cantidad": pl.Series([10, 20, 30], dtype=pl.Int64)})
    with pytest.raises(ValueError, match="solo aplica a columnas de tipo texto"):
        clean_whitespace(df, "cantidad")
    with pytest.raises(ValueError, match="solo aplica a columnas de tipo texto"):
        strip_hidden_chars(df, "cantidad")
    with pytest.raises(ValueError, match="solo aplica a columnas de tipo texto"):
        standardize_case(df, "cantidad", mode="upper")
    with pytest.raises(ValueError, match="solo aplica a columnas de tipo texto"):
        remove_diacritics(df, "cantidad")


def test_strip_hidden_chars_diacritics_and_smart_title_case() -> None:
    df_hid = pl.DataFrame({"t": ["ho\u200bla", "\x0bhola", "\ufefftexto\xad", "a\r\nb\tc"]})
    out_h, san_h, _ = strip_hidden_chars(df_hid, "t")
    assert out_h["t"].to_list() == ["hola", "hola", "texto", "a b c"]
    assert san_h == [0, 1, 2, 3]

    df_dia = pl.DataFrame({"t": ["m²", "Nº 5", "Ñuñoa", "Café Ñuñoa"]})
    out_d1, _, _ = remove_diacritics(df_dia, "t")
    assert out_d1["t"].to_list() == ["m²", "Nº 5", "Nunoa", "Cafe Nunoa"]

    out_d2, _, _ = remove_diacritics(df_dia, "t", preserve_ñ=True)
    assert out_d2["t"].to_list() == ["m²", "Nº 5", "Ñuñoa", "Cafe Ñuñoa"]

    df_title = pl.DataFrame(
        {"t": ["don't o'higgins 1ra", "VIÑA DEL MAR", "de la cruz y 2do piso"]}
    )
    out_t, _, _ = standardize_case(df_title, "t", mode="title")
    assert out_t["t"][0] != "Don'T O'Higgins 1Ra"
    assert out_t["t"][0] == "Don't O'higgins 1ra"
    assert out_t["t"][1] == "Viña del Mar"
    assert out_t["t"][2] == "De la Cruz y 2do Piso"


def test_unify_dates_iso_serial_guards_and_deterministic_partial_rejection() -> None:
    df_bad = pl.DataFrame({"f": ["2024", "12345", "1"]})
    _, _, err_bad = unify_dates_iso(df_bad, "f", dayfirst=True)
    assert err_bad == [0, 1, 2]

    df_ids = pl.DataFrame({"f": ["100", "200", "300", "25000"]})
    _, _, err_ids = unify_dates_iso(df_ids, "f", dayfirst=True)
    assert err_ids == [0, 1, 2, 3]

    df_mix = pl.DataFrame(
        {"f": ["15/03/2024", "45000.75", "15/03", "3 2024", "2024", "12345", "1"]}
    )
    out_m, _, err_m = unify_dates_iso(df_mix, "f", dayfirst=True)
    assert out_m["f"][0] == "2024-03-15"
    assert out_m["f"][1] == "2023-03-15"
    assert err_m == [2, 3, 4, 5, 6]


def test_custom_regex_linear_time_no_redos_and_bounds() -> None:
    evil = "a" * 30 + "b"
    df = pl.DataFrame({"s": [evil, "aaaa"]})

    start = time.perf_counter()
    _, _, errs = validate_column_rule(
        df,
        "s",
        rule="custom_regex",
        custom_pattern=r"(a+)+$",
    )
    elapsed = time.perf_counter() - start
    assert elapsed < 0.5, f"ReDoS regression: took {elapsed:.3f}s"
    assert errs == [0]

    with pytest.raises(ValueError):
        validate_column_rule(df, "s", rule="custom_regex", custom_pattern="a" * 501)

    with pytest.raises(ValueError):
        validate_column_rule(df, "s", rule="custom_regex", custom_pattern="[invalid")


def test_rut_strict_ascii_mod11() -> None:
    df = pl.DataFrame(
        {
            "rut": [
                "12.345.678-5",
                "12345678-5",
                "１２３４５６７８-5",  # fullwidth unicode digits
                "12.345.678-9",  # invalid mod 11 digit
            ]
        }
    )
    _, _, errs = validate_column_rule(df, "rut", rule="rut_cl")
    assert errs == [2, 3]


def test_fuzzy_groups_numeric_and_suffix_guards_plus_cardinality() -> None:
    df = pl.DataFrame(
        {
            "cat": [
                "Sucursal 1",
                "Sucursal 2",
                "SKU-001",
                "SKU-002",
                "Zona A",
                "Zona B",
                "Santiago",
                "Santiago Centro",
                "Stgo",
                "SANTIAGO",
            ]
        }
    )
    groups = detect_fuzzy_groups(df, "cat", threshold=82)
    merged_sets = [set(v["value"] for v in g["variants"]) for g in groups]

    for grp in merged_sets:
        assert not ({"Sucursal 1", "Sucursal 2"} <= grp)
        assert not ({"SKU-001", "SKU-002"} <= grp)
        assert not ({"Zona A", "Zona B"} <= grp)
        assert not ({"Santiago", "Santiago Centro"} <= grp)

    assert any({"Santiago", "Stgo", "SANTIAGO"} == grp for grp in merged_sets)

    df_big = pl.DataFrame({"c": [f"item_{i}" for i in range(MAX_FUZZY_UNIQUES + 1)]})
    with pytest.raises(ValueError, match="cardinalidad|únicos"):
        detect_fuzzy_groups(df_big, "c")

    with pytest.raises(ValueError):
        apply_fuzzy_mapping(df, "cat", {"Stgo": 999})  # type: ignore[dict-item]


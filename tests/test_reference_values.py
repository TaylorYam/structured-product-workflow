"""參考條件表的值 ⇄ 資料庫的欄（#498）：代碼表的反查與 UF 換算只在 `reference_values`。資料全部虛構。"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from order_synth import A
from sp_workflow.backup_mail import result_rows
from sp_workflow.generic_backfill import result_sheet
from sp_workflow.product_record import KI_CODES, KO_CODES, invert_upfront
from sp_workflow.reference_values import NO_KI, barrier_type, ko_type, sheet_columns, upfront_field
from test_backup_mail import result_line
from test_generic_backfill import FMT
from test_generic_backfill_result import write_result

EMPTY = "-"


@pytest.mark.parametrize("name", list(KO_CODES))
def test_ko_type_reverses_the_code_table(name):
    assert ko_type(*KO_CODES[name]) == name


def test_ko_type_unknown_codes_are_none():
    assert ko_type("X", "Y") is None
    assert ko_type(None, None) is None


@pytest.mark.parametrize("name", list(KI_CODES))
def test_barrier_type_reverses_the_code_table(name):
    assert barrier_type(KI_CODES[name], EMPTY) == name


def test_blank_ki_is_no_ki_and_unsupported_codes_are_none():
    assert barrier_type(None, EMPTY) == NO_KI  # 空白與空值寫法「-」都是沒有 KI
    assert barrier_type("", EMPTY) == NO_KI
    assert barrier_type("P", EMPTY) is None  # 每期觀察 MKI 目前不支援


def test_upfront_field_inverts_numbers_and_keeps_the_rest():
    assert upfront_field(Decimal("1.5"), EMPTY) == invert_upfront(Decimal("1.5"))
    assert upfront_field(None, EMPTY) is None
    assert upfront_field(EMPTY, EMPTY) is None
    assert upfront_field("abc", EMPTY) == "abc"  # 不是數字照原樣，由檢查標出來


# ---------- 表 → 資料庫（`sheet_columns`，備援的寄信草稿 #617） ----------


def result_record(tmp_path: Path, **cells):
    """核對結果檔「回填後」的一列（`test_backup_mail.result_line`，`cells` 換掉某幾格）讀成 `OrderRecord`。"""
    path = write_result(tmp_path / "核對結果.xlsx", [result_line(A, **cells)])
    [record] = result_sheet(path, FMT).rows
    return record


@pytest.mark.parametrize("name", list(KO_CODES))
def test_sheet_ko_freq_and_memo_become_the_ko_type_and_codes(tmp_path, name):
    freq, memo = KO_CODES[name]
    columns = sheet_columns(result_record(tmp_path, **{"KO(Freq)": freq, "KO(memo)": memo}), FMT, None)

    assert (columns["ko_type"], columns["ko_freq"], columns["ko_memory"]) == (name, freq, memo)


def test_sheet_ki_freq_dash_is_no_ki(tmp_path):
    columns = sheet_columns(result_record(tmp_path, **{"KI(Freq)": EMPTY}), FMT, None)

    assert columns["barrier_type"] == NO_KI and columns["ki_freq"] == KI_CODES[NO_KI]


def test_sheet_tenor_is_whole_months_or_kept_as_written(tmp_path):
    whole = sheet_columns(result_record(tmp_path), FMT, None)
    (tmp_path / "第二份").mkdir()
    half = sheet_columns(result_record(tmp_path / "第二份", **{"天期(月)": 6.5}), FMT, None)

    assert whole["tenor_months"] == 6 and isinstance(whole["tenor_months"], int)
    assert whole["non_call_months"] == 1 and isinstance(whole["non_call_months"], int)
    assert half["tenor_months"] == Decimal("6.5"), "不是整數照原樣，由必填與型別檢查標出來"


def test_sheet_columns_only_for_columns_the_sheet_has_and_blank_uf_is_none(tmp_path):
    record = result_record(tmp_path)
    columns = sheet_columns(record, FMT, None)

    assert columns["upfront_pct"] is None and sheet_columns(record, FMT, EMPTY)["upfront_pct"] is None
    assert sheet_columns(record, FMT, Decimal("1.5"))["upfront_pct"] == Decimal("1.5")
    assert "coupon_barrier_pct" not in columns, "「回填後」沒有配息門檻欄：不給鍵，由起單建檔補"
    assert columns["product"] == "FCN" and columns["issue_date"] == dt.date(2026, 10, 22)


def test_result_file_without_a_uf_column_has_no_upfront(tmp_path):
    """核對結果檔沒有 UF 欄（UF 不是標準欄位）：UF 是 None，其他欄照讀。"""
    path = write_result(tmp_path / "核對結果.xlsx", [result_line(A)])
    book = openpyxl.load_workbook(path)
    sheet = book["回填後"]
    header_row = FMT.import_format.header_row
    [uf] = [c.column for c in sheet[header_row] if c.value == "UF"]
    sheet.delete_cols(uf)
    book.save(path)

    [row] = result_rows(path, FMT)[A]

    assert row.columns["upfront_pct"] is None and row.columns["ko_pct"] == Decimal("100")
    assert row.branches == ("北區", "南區")

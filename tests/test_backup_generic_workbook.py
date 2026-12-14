"""備援視窗的回填通用直接寫回 ELN 通用工作簿（#690，`backup_source.fill_generic_workbook`）：核心同正式視窗
（#691，`generic_workbook.backfill_workbook`），不連資料庫。

- 這批：批次資料夾準備清單上的 TDCC；每檔的交易日讀同一個批次資料夾存下來的貼上內容（交易明細、起單建檔，#683），
  兩邊要相同（`pasted_trade_dates`）：有一檔不同時整份不寫、原檔 bytes 不變；缺一邊的檔不回填、列在說明。
- 回填值讀核對結果檔「回填後」；明日開盤價的 Strike date 由存下來的起單建檔算（填四個價格）。
- 規則測試（備援路徑）：欄位順序打亂、表頭列往下移、同一個 TDCC 在不同交易日期只填這批那天、同日期＋TDCC 重複不填並
  寫原因；公式格被覆蓋、檔案被鎖住、跨月、找不到分頁。
工作簿、貼上內容、準備清單與核對結果檔都是測試裡組出來的合成資料（`generic_workbook_synth`、`backup_synth`）。
"""

from __future__ import annotations

import datetime as dt
import os
import random
import stat
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from backup_synth import ORDER_LINES, TRADES, write_pasted
from db_synth import trade
from generic_workbook_synth import HEADERS, VBA, F, Sheet, build, members, row, row_xml, sheet_part
from order_synth import A, B, sheet_line
from sp_workflow.backup_paste import ORDER_FILE, TRADE_FILE, read_pasted
from sp_workflow.backup_source import fill_generic_workbook, pasted_trade_dates
from sp_workflow.generic_backfill import RESULT_NOT_FOUND, GenericBackfillError
from sp_workflow.generic_workbook import WorkbookLockedError
from sp_workflow.import_config import load_import_config
from sp_workflow.preparation import LIST_NAME
from test_generic_backfill_result import result_row, write_result
from test_generic_workbook import CALC_CHAIN, PATHS, no_calc_chain, preparation_list, table

C, D = "029199990003", "037199990004"
DAY, EARLIER = dt.date(2026, 10, 15), dt.date(2026, 10, 14)  # 合成交易明細、起單建檔的交易日是 2026-10-15
OCT, NOV = "ELN待建檔_202610", "ELN待建檔_202611"
ISIN = "XS0000000001"
PRICES = ("進場價", "執行價", "下限價", "KO價")
JP_PRICES = {"UL_1_進場價": 1234.5, "UL_1_執行價": 987.6, "UL_1_下限價": 802.425, "UL_1_KO價": 1234.5}
NO_UL_2 = {f"UL_2{s}": "-" for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")}


def jp_row(tdcc: str, day: dt.date | str, **cells) -> dict:
    """通用工作簿裡明日開盤價（日股）的一列：期初定價寫開盤價，四個價格還是空白。"""
    blank = dict.fromkeys(JP_PRICES)
    return row(tdcc, day, 期初定價="開盤價", UL_1="1111 JT", **blank, **NO_UL_2) | cells


def batch_folder(tmp_path: Path, prepared=(A, B), *, trades=TRADES, order_lines=ORDER_LINES, skipped=()) -> Path:
    """批次資料夾：準備清單，加上準備時存下來的交易明細、起單建檔（預設 A 收盤價、B 日股明日開盤價，
    兩檔的交易日都是 2026-10-15）。"""
    batch = preparation_list(tmp_path / "待核對_1", list(prepared), list(skipped))
    write_pasted(batch, trades=trades, order_lines=order_lines)
    return batch


def result_file(tmp_path: Path, *rows: dict) -> Path:
    """核對結果檔「回填後」：預設 A（收盤價）與 B（明日開盤價，1111 JT 的四個價格）。"""
    default = [result_row(A), result_row(B, 期初定價="開盤價", UL_1="1111 JT", **JP_PRICES, **NO_UL_2)]
    return write_result(tmp_path / "參考條件表_備援_核對結果.xlsx", list(rows) or default)


def run(tmp_path: Path, workbook: Path, batch: Path | None = None, result: Path | None = None):
    return fill_generic_workbook(workbook, batch or batch_folder(tmp_path), result or result_file(tmp_path), PATHS)


def test_only_the_batch_rows_are_filled_from_the_result_file_with_the_pasted_dates(tmp_path: Path) -> None:
    """同一個 TDCC 在不同交易日期的列：只填這批那天；明日開盤價看存下來的起單建檔填四個價格；其他列逐字不變。"""
    workbook = build(
        tmp_path / "通用.xlsm",
        {OCT: Sheet([row(A, EARLIER), row(A, DAY), jp_row(B, DAY), row(C, DAY), jp_row(B, EARLIER)])},
    )
    before, rows_before = members(workbook), row_xml(workbook, OCT)

    receipt = run(tmp_path, workbook)

    assert [(line.tdcc, line.filled, line.reasons) for line in receipt.lines] == [(A, 13, ()), (B, 13 + 4, ())]
    assert receipt.sheets == (OCT,) and receipt.trade_dates == (DAY,) and receipt.path == workbook
    assert receipt.notes == (f"有 1 列沒回填：交易日期是這批的交易日，但 TDCC 不是這批那天的（「{OCT}」第 6 列）",)
    out = table(workbook, OCT)
    assert out[1]["ISIN Code"] == ISIN and out[1]["比價日_1"] == dt.datetime(2026, 11, 23)
    assert [out[2][f"UL_1_{p}"] for p in PRICES] == [1234.5, 987.6, 802.425, 1234.5], "明日開盤價：填四個價格"
    assert [out[1][f"UL_1_{p}"] for p in PRICES] == [100, 80, 65, 100], "收盤價：價格欄不動"
    rows_after = row_xml(workbook, OCT)
    assert {r: x for r, x in rows_after.items() if r not in (4, 5)} == {
        r: x for r, x in rows_before.items() if r not in (4, 5)
    }, "其他日期、不是這批的列與表頭逐字不變"
    after = members(workbook)
    assert list(after) == list(before)
    assert {name for name in before if after[name] != before[name]} == {sheet_part(workbook, OCT), "xl/workbook.xml"}
    assert after["xl/vbaProject.bin"] == VBA


def test_a_moved_header_and_shuffled_columns_give_the_same_result(tmp_path: Path) -> None:
    rows = [row(A, EARLIER), row(A, DAY), jp_row(B, DAY)]
    standard = build(tmp_path / "標準.xlsm", {OCT: Sheet(rows)})
    shuffled = list(HEADERS)
    random.Random(690).shuffle(shuffled)
    moved = build(tmp_path / "打亂.xlsm", {OCT: Sheet(rows, headers=shuffled, header_row=5)})
    batch, result = batch_folder(tmp_path), result_file(tmp_path)

    first = run(tmp_path, standard, batch, result)
    second = run(tmp_path, moved, batch, result)

    assert second.lines == first.lines and [line.filled for line in first.lines] == [13, 17]
    assert table(moved, OCT) == table(standard, OCT)


def test_a_repeated_date_and_tdcc_is_not_filled_and_says_why(tmp_path: Path) -> None:
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY), row(A, DAY), jp_row(B, DAY)])})
    rows_before = row_xml(workbook, OCT)

    receipt = run(tmp_path, workbook)

    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 0), (B, 17)]
    assert receipt.lines[0].reasons == (
        f"交易日期 2026-10-15、TDCC {A} 有 2 列（「{OCT}」第 3 列、「{OCT}」第 4 列），不回填",
    )
    rows_after = row_xml(workbook, OCT)
    assert rows_after[3] == rows_before[3] and rows_after[4] == rows_before[4]


def test_formula_cells_are_overwritten_and_the_calc_chain_is_dropped(tmp_path: Path) -> None:
    jp = jp_row(B, DAY, UL_1_執行價=F("1000*0.8", 800), **{"ISIN Code": F('IF(1,"")')})
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY), jp])})
    before = members(workbook)

    receipt = run(tmp_path, workbook)

    line = receipt.lines[1]
    assert line.filled == 13 + 4 and line.reasons == ()
    assert line.overwritten == (
        f"ISIN Code 原本是公式，改成核對結果檔的 {ISIN}",
        "UL_1_執行價 原本是公式，改成核對結果檔的 987.6",
    )
    assert table(workbook, OCT)[1]["UL_1_執行價"] == 987.6
    assert "<f>1000*0.8</f>" not in members(workbook)[sheet_part(workbook, OCT)].decode()
    no_calc_chain(before, members(workbook))
    assert CALC_CHAIN not in members(workbook)


def test_a_locked_workbook_is_not_written(tmp_path: Path) -> None:
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY)])})
    before = workbook.read_bytes()
    os.chmod(workbook, stat.S_IREAD)
    try:
        with pytest.raises(WorkbookLockedError, match="通用.xlsm 現在無法寫入") as error:
            run(tmp_path, workbook)
    finally:
        os.chmod(workbook, stat.S_IREAD | stat.S_IWRITE)

    assert str(tmp_path) not in str(error.value)
    assert workbook.read_bytes() == before


def test_trade_dates_that_differ_between_the_pastes_stop_everything(tmp_path: Path) -> None:
    """B 的交易明細是 10/14、起單建檔是 10/15；A 的交易明細有兩天：整份不寫，列出兩檔與兩邊的日期。"""
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY), jp_row(B, DAY), jp_row(B, EARLIER)])})
    before = workbook.read_bytes()
    trades = [
        trade(A, "Amy", "北區", 1),
        trade(A, "Amy", "北區", 2, number=2) | {"交易日期": dt.datetime(2026, 10, 14)},
        trade(B, "Bob", "南區", 3) | {"交易日期": dt.datetime(2026, 10, 14)},
    ]

    with pytest.raises(GenericBackfillError) as error:
        run(tmp_path, workbook, batch_folder(tmp_path, trades=trades))

    assert str(error.value) == (
        f"這批有 2 檔交易明細的交易日和起單建檔的 Trade date 不同：{A}（交易明細 2026-10-14、2026-10-15，起單建檔 "
        f"2026-10-15）、{B}（交易明細 2026-10-14，起單建檔 2026-10-15）。整份不寫，請先更正後再按一次"
    )
    assert workbook.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["參考條件表_備援_核對結果.xlsx", "通用.xlsm"]


def test_products_missing_one_side_are_listed_and_the_rest_are_filled(tmp_path: Path) -> None:
    """C 只在交易明細、D 只在起單建檔、A 的交易明細只有一列取消的：這三檔不回填、列在說明；B 照做。"""
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY), jp_row(B, DAY), row(C, DAY), row(D, DAY)])})
    trades = [trade(A, "Amy", "北區", 1) | {"備註": "Cancel"}, TRADES[1], trade(C, "Amy", "北區", 1)]
    batch = batch_folder(tmp_path, (A, B, C, D), trades=trades, order_lines=[*ORDER_LINES, sheet_line(D)])

    receipt = run(tmp_path, workbook, batch)

    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(B, 17)]
    assert receipt.notes[0] == (
        "這批有 3 檔無法確認交易日（交易明細和起單建檔要都有、而且相同），沒有回填："
        f"{A}（貼上的「交易明細」這檔的列都已取消）、{C}（貼上的「起單建檔」沒有這檔）、{D}（貼上的「交易明細」沒有這檔）"
    )
    assert receipt.unconfirmed == (
        (A, "貼上的「交易明細」這檔的列都已取消"),
        (C, "貼上的「起單建檔」沒有這檔"),
        (D, "貼上的「交易明細」沒有這檔"),
    ), "結果表另列這三檔、標成問題（#694）"
    assert [r["ISIN Code"] for r in table(workbook, OCT)] == [None, ISIN, None, None]


def test_every_product_missing_a_side_writes_nothing(tmp_path: Path) -> None:
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(C, DAY)])})
    before = workbook.read_bytes()

    with pytest.raises(GenericBackfillError, match=f"這批 1 檔都無法確認交易日.*{C}（貼上的「起單建檔」沒有這檔；"):
        run(tmp_path, workbook, batch_folder(tmp_path, (C,)))

    assert workbook.read_bytes() == before


def test_a_batch_across_two_months_fills_both_sheets_and_a_missing_sheet_writes_nothing(tmp_path: Path) -> None:
    oct30, nov2 = dt.date(2026, 10, 30), dt.date(2026, 11, 2)
    trades = [
        trade(A, "Amy", "北區", 1) | {"交易日期": dt.datetime(2026, 10, 30)},
        trade(B, "Bob", "南區", 2) | {"交易日期": dt.datetime(2026, 11, 2)},
    ]
    orders = [sheet_line(A, {"Trade date": oct30}), sheet_line(B, {"Trade date": nov2})]
    batch = batch_folder(tmp_path, trades=trades, order_lines=orders)
    result = result_file(tmp_path, result_row(A), result_row(B))
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, oct30)]), NOV: Sheet([row(B, nov2)])})

    receipt = run(tmp_path, workbook, batch, result)

    assert receipt.sheets == (OCT, NOV) and receipt.trade_dates == (oct30, nov2)
    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 13), (B, 13)]
    assert table(workbook, OCT)[0]["ISIN Code"] == ISIN and table(workbook, NOV)[0]["ISIN Code"] == ISIN

    october_only = build(tmp_path / "只有十月.xlsm", {OCT: Sheet([row(A, oct30)])})
    before = october_only.read_bytes()
    with pytest.raises(GenericBackfillError, match=f"沒有「{NOV}」分頁"):
        run(tmp_path, october_only, batch, result)
    assert october_only.read_bytes() == before


def test_a_product_missing_from_the_result_file_stays_blank(tmp_path: Path) -> None:
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY), jp_row(B, DAY)])})

    receipt = run(tmp_path, workbook, result=result_file(tmp_path, result_row(A)))

    assert [(line.tdcc, line.filled, line.reasons) for line in receipt.lines] == [
        (A, 13, ()),
        (B, 0, (RESULT_NOT_FOUND,)),
    ]
    assert receipt.not_found == 1


def test_missing_inputs_in_the_batch_folder_write_nothing(tmp_path: Path) -> None:
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY)])})
    before = workbook.read_bytes()
    batch = batch_folder(tmp_path)
    (batch / ORDER_FILE).unlink()

    with pytest.raises(GenericBackfillError, match=f"批次資料夾「待核對_1」裡沒有存下來的{ORDER_FILE}") as error:
        run(tmp_path, workbook, batch)
    assert str(tmp_path) not in str(error.value)

    (batch / TRADE_FILE).write_text("不是表頭\n", encoding="utf-8")
    write_pasted(tmp_path / "另一批")
    (batch / ORDER_FILE).write_bytes((tmp_path / "另一批" / ORDER_FILE).read_bytes())
    with pytest.raises(GenericBackfillError, match=f"(?s){TRADE_FILE}：.*整份不寫"):
        run(tmp_path, workbook, batch)

    empty = tmp_path / "沒有準備清單"
    write_pasted(empty)
    with pytest.raises(
        GenericBackfillError, match="找不到準備清單：準備清單.xlsx；這批的 TDCC 從批次資料夾的準備清單找"
    ) as error:
        run(tmp_path, workbook, empty)
    assert str(tmp_path) not in str(error.value), "只寫檔名"
    assert workbook.read_bytes() == before


def broken_list(batch: Path, rows: list[list] | None) -> None:
    """把批次資料夾的準備清單換成 `rows`（第一列是表頭）；None 時換成不是 Excel 的內容。"""
    path = batch / LIST_NAME
    if rows is None:
        path.write_bytes(b"not an Excel workbook")
        return
    book = openpyxl.Workbook()
    for line in rows:
        book.active.append(line)
    book.save(path)


LIST_HEADER = ["TDCC", "種類", "商品資料夾", "輸出檔名", "SHA-256", "狀態"]
EXCEPTION_NAMES = ("BadZipFile", "InvalidFileException", "Error", "Exception")  # 不該出現在作業人員看的訊息（#697）


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([], f"準備清單是空的：{LIST_NAME}"),
        ([["TDCC", "狀態"]], f"準備清單少了欄：種類、商品資料夾、輸出檔名、SHA-256（{LIST_NAME}）"),
        ([LIST_HEADER, [A, "PPT", "商品", "x.pdf", "0", "已準備"]], f"準備清單第 2 列的種類看不懂：PPT（{LIST_NAME}）"),
        (
            [LIST_HEADER, [A, "TS", "商品", None, "0", "已準備"]],
            f"準備清單第 2 列缺少商品資料夾、輸出檔名或 SHA-256（{LIST_NAME}）",
        ),
        (None, f"讀不到準備清單：{LIST_NAME}（不是 Excel 檔或檔案已損壞）"),
    ],
    ids=["empty", "missing-columns", "unknown-kind", "missing-fields", "not-excel"],
)
def test_every_preparation_list_error_names_only_the_file(tmp_path: Path, rows, message) -> None:
    """準備清單讀不了的每一種情況（#694）：訊息只寫檔名，不出現完整路徑（批次資料夾用不同寫法傳入也一樣）；什麼都不寫。"""
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY)])})
    before = workbook.read_bytes()
    batch = batch_folder(tmp_path)
    broken_list(batch, rows)
    spelled = Path(f"{tmp_path}{os.sep}.{os.sep}{batch.name}")  # 同一個資料夾，路徑寫法不同

    for folder in (batch, spelled):
        with pytest.raises(GenericBackfillError) as error:
            run(tmp_path, workbook, folder)
        text = str(error.value)
        assert message in text and text.endswith("；這批的 TDCC 從批次資料夾的準備清單找，整份不寫")
        assert str(tmp_path) not in text and str(folder) not in text and str(batch.resolve()) not in text
        assert not any(name in text for name in EXCEPTION_NAMES), "不寫 Python 例外名稱（#697）"
    assert workbook.read_bytes() == before


def test_an_unreadable_preparation_list_gives_the_reason_without_the_path(tmp_path: Path, monkeypatch) -> None:
    """讀準備清單時的 OSError（原文帶完整路徑）：只寫檔名與原因（#694）。"""
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY)])})
    batch = batch_folder(tmp_path)

    def denied(path, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(openpyxl, "load_workbook", denied)
    with pytest.raises(GenericBackfillError) as error:
        run(tmp_path, workbook, batch)

    assert str(error.value).startswith(f"讀不到準備清單：{LIST_NAME}（Permission denied）；")
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize(
    "error",
    [OSError("磁碟出錯"), PermissionError(13, "", "x")],
    ids=["no-strerror", "empty-strerror"],
)
def test_an_os_error_without_a_reason_says_the_file_cannot_be_opened(tmp_path: Path, monkeypatch, error) -> None:
    """OSError 沒有系統原因時：寫「檔案打不開」，不寫例外名稱（#697）。"""
    workbook = build(tmp_path / "通用.xlsm", {OCT: Sheet([row(A, DAY)])})
    batch = batch_folder(tmp_path)

    def fails(path, **kwargs):
        raise error

    monkeypatch.setattr(openpyxl, "load_workbook", fails)
    with pytest.raises(GenericBackfillError) as raised:
        run(tmp_path, workbook, batch)

    assert str(raised.value).startswith(f"讀不到準備清單：{LIST_NAME}（檔案打不開）；")
    assert "OSError" not in str(raised.value) and "PermissionError" not in str(raised.value)


def test_pasted_trade_dates_ignore_cancelled_rows_and_need_both_sides(tmp_path: Path) -> None:
    trades = [
        trade(A, "Amy", "北區", 1),
        trade(A, "Amy", "北區", 2, number=2) | {"交易日期": dt.datetime(2026, 10, 14), "備註": "Cancel"},
        TRADES[1],
    ]
    folder = tmp_path / "貼上"
    orders = [ORDER_LINES[0], sheet_line(B, {"Trade date": None})]
    pasted = read_pasted(*write_pasted(folder, trades=trades, order_lines=orders))

    dates, notes = pasted_trade_dates([A, B, A], pasted, load_import_config(PATHS))

    assert dates == {A: DAY}, "取消的列不算"
    assert notes == (
        "這批有 1 檔無法確認交易日（交易明細和起單建檔要都有、而且相同），沒有回填："
        f"{B}（貼上的「起單建檔」這檔的 Trade date 空白或看不懂）",
    )


def test_the_backup_generic_backfill_does_not_load_psycopg() -> None:
    """備援視窗不連資料庫（ADR 0035）：import 備援視窗與回填通用不會載入 psycopg。"""
    probe = "import sys, sp_workflow.backup_app, sp_workflow.backup_source; print('psycopg' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False"

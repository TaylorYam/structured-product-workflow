"""回填通用直接寫回 ELN 通用工作簿（#691，`sp_workflow.generic_workbook`）：找月份分頁、搜尋表頭、依欄名對欄、
以交易日期＋TDCC 選列、安全寫回 `.xlsm`、檔案被鎖住時不寫。

工作簿是測試裡組出來的合成 `.xlsm`（`generic_workbook_synth`）；回填值用假的來源，不連資料庫；最後兩個測試是正式視窗的端到端（真的 PostgreSQL）。
"""

from __future__ import annotations

import datetime as dt
import os
import random
import stat
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

import sp_workflow.generic_workbook
from db_synth import check_terms, inventory, seed_products
from fcn_checker.check_config import ConfigPaths
from fcn_checker.config import load_reference_format
from generic_workbook_synth import HEADERS, VBA, F, Sheet, build, members, row, row_xml, sheet_part
from sp_workflow.generic_backfill import DATABASE, NOT_FOUND, FillValues, GenericBackfillError
from sp_workflow.generic_workbook import (
    WorkbookLockedError,
    backfill_workbook,
    has_month_sheets,
    month_sheet,
)
from sp_workflow.product_record import UnderlyingPrice
from sp_workflow.window_actions import fill_generic_workbook

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
FMT = load_reference_format(CONFIG_DIR / "reference_sheet.toml")
PATHS = ConfigPaths.with_fallback(CONFIG_DIR / "review_standard.toml")
A, B, C, D = (f"14719999000{i}" for i in range(1, 5))
DAY, EARLIER, NOVEMBER = dt.date(2026, 12, 11), dt.date(2026, 12, 10), dt.date(2026, 11, 30)
DEC, NOV = "ELN待建檔_202612", "ELN待建檔_202611"
DAY_1, DAY_6 = dt.date(2027, 1, 11), dt.date(2027, 6, 11)
ISIN = "XS0000000001"


def values(*, isin: str | None = ISIN, later: dt.date | None = None) -> FillValues:
    prices = (
        UnderlyingPrice(1, "AAA UW", Decimal("101.25"), Decimal("81"), Decimal("65.8125"), Decimal("101.25")),
        UnderlyingPrice(2, "BBB UN", Decimal("52"), Decimal("41.6"), None, Decimal("52")),
    )
    return FillValues(isin, {n: {1: DAY_1, 6: DAY_6}.get(n) for n in range(1, 13)}, prices, later)


class Source:
    """假的回填值來源（同資料庫的原因寫法）。"""

    name, missing = DATABASE, NOT_FOUND

    def __init__(self, found: dict[str, FillValues]) -> None:
        self.found = found
        self.asked: list[list[str]] = []

    def read(self, tdccs):
        self.asked.append(list(tdccs))
        return {t: self.found[t] for t in tdccs if t in self.found}


def table(path: Path, name: str) -> list[dict]:
    """用 openpyxl 讀回一張分頁（找表頭列、依欄名），每一列一個 dict；和寫法無關的獨立讀法。"""
    sheet = openpyxl.load_workbook(path, data_only=True)[name]
    header = next(
        r for r in range(1, 11) if {"TDCC Code", "交易日期"} <= {c.value for c in sheet[r] if c.value is not None}
    )
    names = [c.value for c in sheet[header]]
    out = []
    for cells in sheet.iter_rows(min_row=header + 1):
        values = {n: c.value for n, c in zip(names, cells, strict=False) if n is not None}
        if values.get("TDCC Code") is not None:
            out.append(values)
    return out


def run(path: Path, tdccs, dates, found=None) -> tuple:
    source = Source(found if found is not None else {A: values(), B: values(), C: values()})
    return backfill_workbook(source, path, tdccs, dates, FMT), source


def test_only_the_batch_date_and_tdcc_rows_are_filled_and_everything_else_is_kept(tmp_path: Path) -> None:
    path = build(
        tmp_path / "通用.xlsm",
        {
            NOV: Sheet([row(A, NOVEMBER)]),
            DEC: Sheet([row(A, EARLIER), row(A, DAY), row(B, DAY), row(D, DAY)]),
        },
    )
    before, rows_before = members(path), row_xml(path, DEC)

    receipt, source = run(path, [A, D], [DAY], {A: values()})

    assert source.asked == [[A, D]], "只問這批、交易日期是這批交易日的列的 TDCC"
    assert [(line.tdcc, line.filled, line.reasons) for line in receipt.lines] == [(A, 13, ()), (D, 0, (NOT_FOUND,))]
    assert receipt.sheets == (DEC,) and receipt.trade_dates == (DAY,) and receipt.path == path
    assert receipt.notes == ()
    out = table(path, DEC)
    assert out[1]["ISIN Code"] == ISIN and out[1]["比價日_1"] == dt.datetime(2027, 1, 11)
    assert {out[1][f"比價日_{n}"] for n in (2, 3, 4, 5, *range(7, 13))} == {"-"}
    assert out[0]["ISIN Code"] is None and out[0]["比價日_1"] is None, "同一個 TDCC、其他日期的列不動"
    assert out[2]["ISIN Code"] is None, "不是這批的 TDCC 不動"
    rows_after = row_xml(path, DEC)
    assert {r: x for r, x in rows_after.items() if r != 4} == {r: x for r, x in rows_before.items() if r != 4}, (
        "沒回填的列（含表頭以上、其他日期、不是這批的）逐字不變"
    )
    after = members(path)
    assert list(after) == list(before), "zip 成員與順序不變"
    changed = {name for name in before if after[name] != before[name]}
    assert changed == {sheet_part(path, DEC), "xl/workbook.xml"}
    assert after["xl/vbaProject.bin"] == VBA
    workbook = after["xl/workbook.xml"].decode()
    assert workbook == before["xl/workbook.xml"].decode().replace("<calcPr ", '<calcPr fullCalcOnLoad="1" ')
    assert '<f>IF(E3="","待檢核","V")</f>' in rows_after[4], "回填那一列的公式格不動"
    assert '<legacyDrawing r:id="rId2"/>' in after[sheet_part(path, NOV)].decode(), "圖形、表單控制項的掛勾還在"
    assert openpyxl.load_workbook(path, keep_vba=True).sheetnames == ["說明", NOV, DEC], "存完 openpyxl 還讀得了"


def test_a_moved_header_and_shuffled_columns_give_the_same_result(tmp_path: Path) -> None:
    rows = [row(A, EARLIER), row(A, DAY), row(B, DAY)]
    standard = build(tmp_path / "標準.xlsm", {DEC: Sheet(rows)})
    shuffled = list(HEADERS)
    random.Random(691).shuffle(shuffled)
    moved = build(tmp_path / "打亂.xlsm", {DEC: Sheet(rows, headers=shuffled, header_row=4)})
    above = {r: x for r, x in row_xml(moved, DEC).items() if r <= 4}

    first, _ = run(standard, [A, B], [DAY])
    second, _ = run(moved, [A, B], [DAY])

    assert second.lines == first.lines
    assert table(moved, DEC) == table(standard, DEC)
    assert {r: x for r, x in row_xml(moved, DEC).items() if r <= 4} == above, "表頭與表頭以上的列不動"


def test_the_trade_date_may_be_text(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, "2026/12/11"), row(B, "20261211"), row(C, "2026-12-10")])})

    receipt, _ = run(path, [A, B, C], [DAY])

    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 13), (B, 13)]
    assert table(path, DEC)[2]["ISIN Code"] is None


def test_a_repeated_date_and_tdcc_is_not_filled(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY), row(A, DAY), row(B, DAY)])})
    rows_before = row_xml(path, DEC)

    receipt, source = run(path, [A, B], [DAY])

    assert source.asked == [[B]]
    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 0), (B, 13)]
    assert receipt.lines[0].reasons == (
        f"交易日期 2026-12-11、TDCC {A} 有 2 列（「{DEC}」第 3 列、「{DEC}」第 4 列），不回填",
    )
    rows_after = row_xml(path, DEC)
    assert rows_after[3] == rows_before[3] and rows_after[4] == rows_before[4]


def test_a_batch_across_two_months_fills_both_sheets(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {NOV: Sheet([row(A, NOVEMBER)]), DEC: Sheet([row(B, DAY), row(A, DAY)])})

    receipt, _ = run(path, [A, B], [DAY, NOVEMBER])

    assert receipt.sheets == (NOV, DEC) and receipt.trade_dates == (NOVEMBER, DAY)
    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 13), (B, 13), (A, 13)]
    assert table(path, NOV)[0]["ISIN Code"] == ISIN and table(path, DEC)[0]["ISIN Code"] == ISIN


def test_a_missing_month_sheet_writes_nothing(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    with pytest.raises(GenericBackfillError, match="沒有「ELN待建檔_202701」分頁"):
        run(path, [A], [DAY, dt.date(2027, 1, 5)])

    assert path.read_bytes() == before
    assert month_sheet(dt.date(2027, 1, 5)) == "ELN待建檔_202701"


def test_a_missing_column_or_header_writes_nothing(tmp_path: Path) -> None:
    path = build(tmp_path / "缺欄.xlsm", {DEC: Sheet([row(A, DAY)], headers=[h for h in HEADERS if h != "ISIN Code"])})
    before = path.read_bytes()
    with pytest.raises(GenericBackfillError, match="缺少回填要用的欄：ISIN Code"):
        run(path, [A], [DAY])
    assert path.read_bytes() == before

    deep = build(tmp_path / "表頭太下面.xlsm", {DEC: Sheet([row(A, DAY)], header_row=12)})
    with pytest.raises(GenericBackfillError, match="前 10 列找不到同時有「TDCC Code」與「交易日期」欄名的表頭列"):
        run(deep, [A], [DAY])


def test_vwap_prices_are_overwritten_but_formulas_are_kept(tmp_path: Path) -> None:
    vwap = row(A, DAY, 期初定價="VWAP", UL_1_進場價=None, UL_1_執行價=F("1+1", 2))
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([vwap])})

    receipt, _ = run(path, [A], [DAY])

    (line,) = receipt.lines
    assert line.reasons == ("UL_1_執行價 表上是公式（目前是 2）、資料庫是 81，保留公式",)
    assert line.filled == 13 + 7, "ISIN、比價日 13 格＋價格 7 格（公式那格不算）"
    out = table(path, DEC)[0]
    assert out["UL_1_進場價"] == 101.25 and out["UL_1_KO價"] == 101.25 and out["UL_2_下限價"] == "-"
    assert "<f>1+1</f>" in members(path)[sheet_part(path, DEC)].decode(), "公式還在"


def test_dates_reuse_a_date_style_and_merged_cells_are_split(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)], merges=["D3:E3"])})

    receipt, _ = run(path, [A], [DAY])

    assert receipt.lines[0].filled == 13
    sheet = openpyxl.load_workbook(path)[DEC]
    assert sheet["E3"].value == ISIN and sheet["D3"].value == A
    assert not sheet.merged_cells.ranges, "回填的格子在合併儲存格裡時先拆開"
    first = sheet.cell(row=3, column=HEADERS.index("比價日_1") + 1)
    assert first.value == dt.datetime(2027, 1, 11) and first.number_format == "yyyy/m/d", "沿用表上既有日期格的格式"
    assert "<mergeCells" not in members(path)[sheet_part(path, DEC)].decode()


def test_a_sheet_without_any_date_cell_gets_a_short_date_style(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, "2026/12/11")])})
    before = members(path)

    run(path, [A], [DAY])

    after = members(path)
    assert after["xl/styles.xml"] != before["xl/styles.xml"]
    assert '<cellXfs count="4">' in after["xl/styles.xml"].decode()
    value = openpyxl.load_workbook(path)[DEC].cell(row=3, column=HEADERS.index("比價日_1") + 1)
    assert value.value == dt.datetime(2027, 1, 11) and value.is_date


def test_nothing_to_write_leaves_the_file_alone(tmp_path: Path) -> None:
    done = row(A, DAY, **{"ISIN Code": ISIN}, **{f"比價日_{n}": {1: DAY_1, 6: DAY_6}.get(n, "-") for n in range(1, 13)})
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([done])})
    before, stamp = path.read_bytes(), path.stat().st_mtime_ns

    receipt, _ = run(path, [A, B], [DAY])

    assert receipt.cells == 0 and path.read_bytes() == before and path.stat().st_mtime_ns == stamp
    assert receipt.notes == (
        f"這批有 1 檔在通用工作簿找不到交易日期是這批交易日的列：{B}",
        "沒有要寫的格子，通用工作簿沒有改",
    )


def test_an_open_workbook_is_not_written(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()
    lock = tmp_path / "~$通用.xlsm"
    lock.write_bytes(b"owner")

    with pytest.raises(WorkbookLockedError) as error:
        run(path, [A], [DAY])

    assert str(error.value).startswith("通用.xlsm 有人用 Excel 開著（同資料夾有鎖定檔 ~$通用.xlsm）")
    assert str(tmp_path) not in str(error.value), "只寫檔名"
    assert path.read_bytes() == before
    lock.unlink()

    os.chmod(path, stat.S_IREAD)
    try:
        with pytest.raises(WorkbookLockedError, match="通用.xlsm 現在無法寫入"):
            run(path, [A], [DAY])
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    assert path.read_bytes() == before


def test_a_failed_replace_keeps_the_original_and_removes_the_temporary_file(tmp_path: Path, monkeypatch) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    def locked(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(sp_workflow.generic_workbook.os, "replace", locked)

    with pytest.raises(WorkbookLockedError, match="通用.xlsm 無法取代"):
        run(path, [A], [DAY])

    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["通用.xlsm"], "暫存檔刪掉"


def test_a_workbook_changed_while_filling_is_not_replaced(tmp_path: Path, monkeypatch) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    write = sp_workflow.generic_workbook._write_package

    def meanwhile(target, package):
        write(target, package)
        path.write_bytes(path.read_bytes() + b" ")  # 有人在這段期間存了檔

    monkeypatch.setattr(sp_workflow.generic_workbook, "_write_package", meanwhile)

    with pytest.raises(WorkbookLockedError, match="在回填期間被開啟或改過"):
        run(path, [A], [DAY])
    assert [p.name for p in tmp_path.iterdir()] == ["通用.xlsm"]


def test_month_sheets_decide_between_direct_write_and_the_old_format(tmp_path: Path) -> None:
    assert has_month_sheets(build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])}))
    old = tmp_path / "回補格式.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["TDCC Code"])
    book.save(old)
    assert not has_month_sheets(old)
    (tmp_path / "壞.xlsx").write_bytes(b"not a zip")
    assert not has_month_sheets(tmp_path / "壞.xlsx")


# ---------- 正式視窗（資料庫） ----------


def preparation_list(batch: Path, prepared: list[str], skipped: list[str]) -> Path:
    """批次資料夾與最小的準備清單（已準備的每檔兩份文件，跳過的一列）。"""
    batch.mkdir()
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["TDCC", "種類", "商品資料夾", "輸出檔名", "SHA-256", "狀態"])
    for tdcc in prepared:
        for kind in ("TS", "IIS"):
            sheet.append([tdcc, kind, str(batch / "商品"), f"{tdcc}_{kind}.pdf", "0" * 64, "已準備"])
    for tdcc in skipped:
        sheet.append([tdcc, "TS", None, None, None, "跳過"])
    book.save(batch / "準備清單.xlsx")
    return batch


def stored(pg, tdcc: str, trade: dt.date) -> None:
    """資料庫一檔核對寫回過的商品：交易日 `trade`、ISIN、比價日 1 與 6。"""
    seed_products(pg, [inventory(tdcc, [("台北", 10000)], **{"交易日": trade})])
    for slot in range(1, 13):
        value = {1: DAY_1, 6: DAY_6}.get(slot)
        pg.execute("INSERT INTO workflow.autocall_date (tdcc, slot, value) VALUES (%s, %s, %s)", (tdcc, slot, value))
    check_terms(pg, tdcc)


@pytest.mark.db
def test_the_main_window_takes_the_batch_from_the_folder_and_its_dates_from_the_database(
    pg, pg_settings, tmp_path: Path
) -> None:
    stored(pg, A, DAY)
    stored(pg, B, DAY)
    batch = preparation_list(tmp_path / "待核對_1", [A, B], [C])
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, EARLIER), row(A, DAY), row(B, DAY)])})

    receipt = fill_generic_workbook(pg_settings, path, batch, PATHS)

    assert [(line.tdcc, line.filled, line.reasons) for line in receipt.lines] == [(A, 13, ()), (B, 13, ())]
    assert receipt.sheets == (DEC,) and receipt.trade_dates == (DAY,)
    assert receipt.notes == (
        f"這批有 1 檔資料庫沒有這檔或沒有交易日，不算進這批的交易日：{C}",
        f"這批有 1 檔在通用工作簿找不到交易日期是這批交易日的列：{C}",
    )
    out = table(path, DEC)
    assert [r["ISIN Code"] for r in out] == [None, ISIN, ISIN], "其他日期那列不動"
    assert members(path)["xl/vbaProject.bin"] == VBA


@pytest.mark.db
def test_the_main_window_needs_a_batch_with_trade_dates(pg, pg_settings, tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    with pytest.raises(GenericBackfillError, match="準備清單"):
        fill_generic_workbook(pg_settings, path, tmp_path, PATHS)
    batch = preparation_list(tmp_path / "待核對_1", [A], [])
    with pytest.raises(GenericBackfillError, match="這批 1 檔在資料庫都找不到交易日"):
        fill_generic_workbook(pg_settings, path, batch, PATHS)

    assert path.read_bytes() == before

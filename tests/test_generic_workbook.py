"""回填通用直接寫回 ELN 通用工作簿（#691，`sp_workflow.generic_workbook`）：找月份分頁、搜尋表頭、依欄名對欄、
以交易日期＋TDCC 選列（每檔自己的交易日）、公式格直接覆蓋（共用公式、calcChain）、VWAP 與明日開盤價的價格、
安全寫回 `.xlsm`、檔案被鎖住時不寫、交易明細和起單建檔的交易日要一致。

工作簿是測試裡組出來的合成 `.xlsm`（`generic_workbook_synth`）；回填值用假的來源，不連資料庫；最後幾個測試是正式視窗的
端到端（真的 PostgreSQL）。
"""

from __future__ import annotations

import datetime as dt
import os
import random
import stat
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

import sp_workflow.generic_workbook
from db_synth import check_terms, inventory, seed_products, trade_row
from fcn_checker.check_config import ConfigPaths
from fcn_checker.config import load_reference_format
from generic_workbook_synth import (
    HEADERS,
    VBA,
    Array,
    F,
    Shared,
    Sheet,
    build,
    column,
    members,
    row,
    row_xml,
    sheet_part,
)
from order_synth import CONFIG
from sp_workflow.check_terms import DONE, ProductTerms, Quote, TradeRow, calculate
from sp_workflow.generic_backfill import DATABASE, NOT_FOUND, FillValues, GenericBackfillError
from sp_workflow.generic_workbook import (
    WorkbookLockedError,
    agreed_trade_dates,
    backfill_workbook,
    has_month_sheets,
    month_sheet,
)
from sp_workflow.product_record import UnderlyingPrice, derived_prices
from sp_workflow.window_actions import fill_generic_workbook
from store_synth import stored as stored_product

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


def run(path: Path, batch: dict[str, dt.date], found=None) -> tuple:
    source = Source(found if found is not None else {A: values(), B: values(), C: values()})
    return backfill_workbook(source, path, batch, FMT), source


@contextmanager
def read_only(path: Path) -> Iterator[None]:
    """檔案暫時設成唯讀，模擬有人開著、無法以寫入方式開啟。"""
    os.chmod(path, stat.S_IREAD)
    try:
        yield
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def test_only_the_batch_date_and_tdcc_rows_are_filled_and_everything_else_is_kept(tmp_path: Path) -> None:
    path = build(
        tmp_path / "通用.xlsm",
        {
            NOV: Sheet([row(A, NOVEMBER)]),
            DEC: Sheet([row(A, EARLIER), row(A, DAY), row(B, DAY), row(D, DAY)]),
        },
    )
    before, rows_before = members(path), row_xml(path, DEC)

    receipt, source = run(path, {A: DAY, D: DAY}, {A: values()})

    assert source.asked == [[A, D]], "只問這批、交易日期是那一檔交易日的列的 TDCC"
    assert [(line.tdcc, line.filled, line.reasons) for line in receipt.lines] == [(A, 13, ()), (D, 0, (NOT_FOUND,))]
    assert receipt.sheets == (DEC,) and receipt.trade_dates == (DAY,) and receipt.path == path
    assert receipt.notes == (f"有 1 列沒回填：交易日期是這批的交易日，但 TDCC 不是這批那天的（「{DEC}」第 5 列）",)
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
    assert changed == {sheet_part(path, DEC), "xl/workbook.xml"}, "沒有公式被覆寫：calcChain 不動"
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

    first, _ = run(standard, {A: DAY, B: DAY})
    second, _ = run(moved, {A: DAY, B: DAY})

    assert second.lines == first.lines
    assert table(moved, DEC) == table(standard, DEC)
    assert {r: x for r, x in row_xml(moved, DEC).items() if r <= 4} == above, "表頭與表頭以上的列不動"


def test_the_trade_date_may_be_text_or_a_number(tmp_path: Path) -> None:
    rows = [row(A, "2026/12/11"), row(B, "20261211"), row(C, "2026-12-10"), row(D, 20261211)]
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet(rows)})

    receipt, _ = run(path, {A: DAY, B: DAY, C: DAY, D: DAY}, {t: values() for t in (A, B, C, D)})

    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 13), (B, 13), (D, 13)], (
        "數字格 20261211 也對得到"
    )
    assert table(path, DEC)[2]["ISIN Code"] is None
    assert receipt.notes == (f"這批有 1 檔在通用工作簿找不到交易日期＋TDCC 相符的列：{C}（2026-12-11）",)


def test_each_tdcc_is_matched_with_its_own_trade_date(tmp_path: Path) -> None:
    """同一個 TDCC 在兩個這批的交易日都有列：只填它自己交易日那一列，另一列列在說明裡。"""
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, EARLIER), row(A, DAY), row(B, EARLIER), row(B, DAY)])})

    receipt, _ = run(path, {A: DAY, B: EARLIER})

    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 13), (B, 13)]
    assert [r["ISIN Code"] for r in table(path, DEC)] == [None, ISIN, ISIN, None]
    assert receipt.trade_dates == (EARLIER, DAY)
    assert receipt.notes == (
        f"有 2 列沒回填：交易日期是這批的交易日，但 TDCC 不是這批那天的（「{DEC}」第 3 列、「{DEC}」第 6 列）",
    )


def test_a_repeated_date_and_tdcc_is_not_filled(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY), row(A, DAY), row(B, DAY)])})
    rows_before = row_xml(path, DEC)

    receipt, source = run(path, {A: DAY, B: DAY})

    assert source.asked == [[B]]
    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(A, 0), (B, 13)]
    assert receipt.lines[0].reasons == (
        f"交易日期 2026-12-11、TDCC {A} 有 2 列（「{DEC}」第 3 列、「{DEC}」第 4 列），不回填",
    )
    rows_after = row_xml(path, DEC)
    assert rows_after[3] == rows_before[3] and rows_after[4] == rows_before[4]


def test_a_batch_across_two_months_fills_both_sheets(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {NOV: Sheet([row(C, NOVEMBER)]), DEC: Sheet([row(B, DAY), row(A, DAY)])})

    receipt, _ = run(path, {A: DAY, B: DAY, C: NOVEMBER})

    assert receipt.sheets == (NOV, DEC) and receipt.trade_dates == (NOVEMBER, DAY)
    assert [(line.tdcc, line.filled) for line in receipt.lines] == [(C, 13), (B, 13), (A, 13)]
    assert table(path, NOV)[0]["ISIN Code"] == ISIN and table(path, DEC)[0]["ISIN Code"] == ISIN


def test_a_missing_month_sheet_writes_nothing(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    with pytest.raises(GenericBackfillError, match="沒有「ELN待建檔_202701」分頁"):
        run(path, {A: DAY, B: dt.date(2027, 1, 5)})

    assert path.read_bytes() == before
    assert month_sheet(dt.date(2027, 1, 5)) == "ELN待建檔_202701"


def test_a_missing_column_or_header_writes_nothing(tmp_path: Path) -> None:
    path = build(tmp_path / "缺欄.xlsm", {DEC: Sheet([row(A, DAY)], headers=[h for h in HEADERS if h != "ISIN Code"])})
    before = path.read_bytes()
    with pytest.raises(GenericBackfillError, match="缺少回填要用的欄：ISIN Code"):
        run(path, {A: DAY})
    assert path.read_bytes() == before

    deep = build(tmp_path / "表頭太下面.xlsm", {DEC: Sheet([row(A, DAY)], header_row=12)})
    with pytest.raises(GenericBackfillError, match="前 10 列找不到同時有「TDCC Code」與「交易日期」欄名的表頭列"):
        run(deep, {A: DAY})


CALC_CHAIN = "xl/calcChain.xml"
IN, STRIKE = column("UL_1_進場價"), column("UL_1_執行價")  # 標準欄序時的欄位字母（只給共用公式組公式文字用）


def no_calc_chain(before: dict[str, bytes], after: dict[str, bytes]) -> None:
    """有公式被覆寫：calcChain 連同 workbook 關聯檔、[Content_Types].xml 的登記拿掉，其他成員順序不變。"""
    assert CALC_CHAIN in before and list(after) == [name for name in before if name != CALC_CHAIN]
    assert "calcChain" not in after["xl/_rels/workbook.xml.rels"].decode()
    assert "calcChain" not in after["[Content_Types].xml"].decode()
    assert after["xl/vbaProject.bin"] == VBA
    assert after["xl/externalLinks/externalLink1.xml"] == before["xl/externalLinks/externalLink1.xml"]


def test_formula_cells_are_overwritten_with_values_and_the_calc_chain_is_dropped(tmp_path: Path) -> None:
    """公式格直接覆蓋（使用者決定）：快取值空白的 ISIN 公式、VWAP 的執行價公式都寫成值，覆寫另外列出，原因不寫「None」。"""
    vwap = row(A, DAY, 期初定價="VWAP", UL_1_進場價=None, UL_1_執行價=F("1+1", 2), **{"ISIN Code": F('IF(1,"")')})
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([vwap])})
    before = members(path)

    receipt, _ = run(path, {A: DAY})

    (line,) = receipt.lines
    assert line.reasons == () and line.filled == 13 + 8, "ISIN、比價日 13 格＋價格 8 格"
    assert line.overwritten == (
        f"ISIN Code 原本是公式，改成資料庫的 {ISIN}",
        "UL_1_執行價 原本是公式，改成資料庫的 81",
    )
    assert "None" not in "".join((*line.reasons, *line.overwritten))
    out = table(path, DEC)[0]
    assert out["ISIN Code"] == ISIN and out["UL_1_進場價"] == 101.25 and out["UL_1_執行價"] == 81
    sheet = openpyxl.load_workbook(path)[DEC]
    assert sheet["A3"].value == '=IF(E3="","待檢核","V")', "這一列沒回填的公式格還在"
    xml = members(path)[sheet_part(path, DEC)].decode()
    assert "<f>1+1</f>" not in xml and 'IF(1,"")' not in xml
    no_calc_chain(before, members(path))
    changed = {name for name, data in members(path).items() if before[name] != data}
    assert changed == {sheet_part(path, DEC), "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "[Content_Types].xml"}


def shared_rows(batch_at: int) -> list[dict]:
    """三列的 UL_1_執行價 是同一組共用公式（主格在第 3 列）；第 `batch_at` 列是這批的 VWAP（要覆寫執行價）。"""
    formula = f"ROUND({IN}3*0.8,4)+$J$1*0"  # 絕對參照平移後不變
    out = []
    for n, (tdcc, day) in enumerate(((C, EARLIER), (B, DAY), (D, EARLIER)), start=3):
        cell = Shared(0, 80, formula, f"{STRIKE}3:{STRIKE}5") if n == 3 else Shared(0, 80)
        out.append(row(tdcc, day, UL_1_執行價=cell))
    out[batch_at - 3] = row(A, DAY, 期初定價="VWAP", UL_1_執行價=out[batch_at - 3]["UL_1_執行價"])
    return out


@pytest.mark.parametrize(
    ("batch_at", "others"),
    [(3, (4, 5)), (4, (3, 5)), (5, (3, 4))],
    ids=["master", "child", "last-child"],
)
def test_overwriting_a_shared_formula_keeps_every_other_row_formula(tmp_path: Path, batch_at: int, others) -> None:
    """共用公式的主格或子格被覆寫：同一組其他格展開成各自的公式（平移參照），其他列的公式結果不變、Excel 讀得了。"""
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet(shared_rows(batch_at))})
    before, rows_before = members(path), row_xml(path, DEC)

    receipt, _ = run(path, {A: DAY})

    (line,) = receipt.lines
    assert "UL_1_執行價 原本是公式，改成資料庫的 81" in line.overwritten
    rows_after = row_xml(path, DEC)
    assert (
        f'<c r="{STRIKE}{batch_at}"><v>81</v></c>' in rows_after[batch_at]
        and "<f" not in rows_after[batch_at].split(f'r="{STRIKE}{batch_at}"')[1].split("</c>")[0]
    )
    for n in others:
        expanded = f"<f>ROUND({IN}{n}*0.8,4)+$J$1*0</f><v>80</v>"
        assert f'<c r="{STRIKE}{n}">{expanded}</c>' in rows_after[n], f"第 {n} 列展開成自己的公式"
        cell = rows_before[n].split(f'<c r="{STRIKE}{n}">')[1].split("</c>")[0]
        assert rows_after[n] == rows_before[n].replace(cell, expanded), f"第 {n} 列只有公式的寫法變了"
    formulas = openpyxl.load_workbook(path)[DEC]
    for n in others:
        assert formulas[f"{STRIKE}{n}"].value == f"=ROUND({IN}{n}*0.8,4)+$J$1*0"
    assert 't="shared"' not in members(path)[sheet_part(path, DEC)].decode()
    no_calc_chain(before, members(path))


def test_a_cell_inside_an_array_formula_is_not_written(tmp_path: Path) -> None:
    vwap = row(A, DAY, 期初定價="VWAP", UL_1_執行價=Array(f"{IN}3:{IN}4*0.8", f"{STRIKE}3:{STRIKE}4", 80))
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([vwap, row(B, DAY)])})
    before = path.read_bytes()

    with pytest.raises(GenericBackfillError, match=rf"「{DEC}」{STRIKE}3 在陣列公式的範圍（{STRIKE}3:{STRIKE}4）裡"):
        run(path, {A: DAY})

    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["通用.xlsm"]


# ---------- VWAP 與明日開盤價的價格 ----------


def test_vwap_prices_typed_by_hand_are_the_initial_price_and_its_percentages(tmp_path: Path) -> None:
    """VWAP（人工核對輸入進場價，`manual_check._vwap_prices`）：執行價／下限價／KO 價 = 進場價 × 執行價(%)／KI(%)／KO(%)，
    各自 half-up 到小數第 4 位（`product_record.derived_prices`）；回填照資料庫的四個價格寫進表上，原本的公式也蓋掉。"""
    initial = Decimal("123.4567")
    strike, ki, ko = derived_prices(initial, Decimal(80), Decimal(65), Decimal(100), "EKI")
    assert (strike, ki, ko) == (Decimal("98.7654"), Decimal("80.2469"), Decimal("123.4567")), "98.76536、80.246855"
    prices = (UnderlyingPrice(1, "AAA UW", initial, strike, ki, ko),)
    found = FillValues(ISIN, {n: {1: DAY_1, 6: DAY_6}.get(n) for n in range(1, 13)}, prices, None)
    vwap = row(A, DAY, 期初定價="VWAP", UL_1_進場價=F("100+1", 101), UL_1_執行價=F(f"{IN}3*0.8", 80.8), UL_2="-")
    vwap.update({f"UL_2{s}": "-" for s in ("_進場價", "_執行價", "_下限價", "_KO價")})
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([vwap])})

    receipt, _ = run(path, {A: DAY}, {A: found})

    assert receipt.lines[0].reasons == ()
    out = table(path, DEC)[0]
    assert [out[f"UL_1_{p}"] for p in ("進場價", "執行價", "下限價", "KO價")] == [123.4567, 98.7654, 80.2469, 123.4567]


def test_next_day_open_prices_are_the_open_after_the_strike_date_and_its_percentages(tmp_path: Path) -> None:
    """明日開盤價（日股，ADR 0011、#598）：起單建檔算出 Strike date = 交易日之後標的市場的下一個營業日；核對條件取
    Strike date 之後第一份股價檔的「最新開盤價」當進場價，執行價／下限價／KO 價 = 股價檔原值 × 比例，各自 half-up 到
    小數第 4 位（`check_terms.calculate`）。回填看 Strike date ≠ Trade date，表上期初定價寫開盤價也照寫四個價格。
    開盤價用 5 位小數（#694），分得出「原值 × 比例」（目前的規則）和「四捨五入後的進場價 × 比例」。"""
    thu, fri, mon = dt.date(2026, 10, 15), dt.date(2026, 10, 16), dt.date(2026, 10, 19)
    terms = ProductTerms(
        tdcc=A,
        currency="JPY",
        trade_date=thu,
        strike_date=fri,
        initial_pricing="開盤價",
        underlyings=("DDD JT", None, None, None, None),
        strike_pct=Decimal(80),
        ko_pct=Decimal(100),
        barrier_type="EKI",
        ki_pct=Decimal(65),
        upfront_pct=Decimal("1.99"),
    )
    trades = [TradeRow(thu, "JPY", Decimal(100000), "台北", Decimal("0.0199"))]
    quotes = {
        (fri, "DDD JT"): Quote(Decimal(1), Decimal(1)),  # 週五的檔是週四的價格：不用
        (mon, "DDD JT"): Quote(Decimal("3500"), Decimal("3456.78915")),  # 週一的檔：週五（Strike date）的開盤價
    }
    calculation = calculate(terms, trades, [fri, mon], quotes, set(), CONFIG.calendar)
    assert calculation.status == DONE and calculation.price_date == mon
    assert calculation.prices == (
        UnderlyingPrice(
            1, "DDD JT", Decimal("3456.7892"), Decimal("2765.4313"), Decimal("2246.9129"), Decimal("3456.7892")
        ),
    ), "進場價 3456.78915 → 3456.7892；原值 × 80% = 2765.43132 → 2765.4313；× 65% = 2246.9129475 → 2246.9129"
    rounded = derived_prices(Decimal("3456.7892"), Decimal(80), Decimal(65), Decimal(100), "EKI")
    assert rounded == (Decimal("2765.4314"), Decimal("2246.9130"), Decimal("3456.7892")), (
        "若用四捨五入後的進場價 × 比例，執行價與下限價都會多 0.0001：這個測試分得出兩種算法"
    )
    found = FillValues(ISIN, {n: {1: DAY_1, 6: DAY_6}.get(n) for n in range(1, 13)}, calculation.prices, fri)
    month = "ELN待建檔_202610"
    jp = row(
        A, thu, 期初定價="開盤價", UL_1="DDD JT", UL_1_進場價=None, UL_1_執行價=None, UL_1_下限價=None, UL_1_KO價=None
    )
    jp.update({"UL_2": "-", **{f"UL_2{s}": "-" for s in ("_進場價", "_執行價", "_下限價", "_KO價")}})
    path = build(tmp_path / "通用.xlsm", {month: Sheet([jp])})

    receipt, _ = run(path, {A: thu}, {A: found})

    assert receipt.lines[0].reasons == () and receipt.lines[0].filled == 13 + 4
    out = table(path, month)[0]
    assert [out[f"UL_1_{p}"] for p in ("進場價", "執行價", "下限價", "KO價")] == [
        3456.7892,
        2765.4313,
        2246.9129,
        3456.7892,
    ], "回填照核對條件算的值寫（股價檔原值 × 比例），不是四捨五入後的進場價 × 比例"


def test_dates_reuse_a_date_style_and_merged_cells_are_split(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)], merges=["D3:E3"])})

    receipt, _ = run(path, {A: DAY})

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

    run(path, {A: DAY})

    after = members(path)
    assert after["xl/styles.xml"] != before["xl/styles.xml"]
    assert '<cellXfs count="4">' in after["xl/styles.xml"].decode()
    value = openpyxl.load_workbook(path)[DEC].cell(row=3, column=HEADERS.index("比價日_1") + 1)
    assert value.value == dt.datetime(2027, 1, 11) and value.is_date


def test_nothing_to_write_leaves_the_file_alone(tmp_path: Path) -> None:
    done = row(A, DAY, **{"ISIN Code": ISIN}, **{f"比價日_{n}": {1: DAY_1, 6: DAY_6}.get(n, "-") for n in range(1, 13)})
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([done])})
    before, stamp = path.read_bytes(), path.stat().st_mtime_ns

    receipt, _ = run(path, {A: DAY, B: DAY})

    assert receipt.cells == 0 and path.read_bytes() == before and path.stat().st_mtime_ns == stamp
    assert receipt.notes == (
        f"這批有 1 檔在通用工作簿找不到交易日期＋TDCC 相符的列：{B}（2026-12-11）",
        "沒有要寫的格子，通用工作簿沒有改",
    )


def test_an_unwritable_workbook_is_not_written(tmp_path: Path) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    with read_only(path), pytest.raises(WorkbookLockedError, match="通用.xlsm 現在無法寫入") as error:
        run(path, {A: DAY})
    assert str(tmp_path) not in str(error.value), "只寫檔名"
    assert path.read_bytes() == before


def test_a_leftover_lock_file_does_not_block_writing(tmp_path: Path) -> None:
    """公槽上常留著舊的 `~$` 鎖定檔，沒人開時照樣寫（#713）。"""
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()
    (tmp_path / "~$通用.xlsm").write_bytes(b"owner")

    receipt, _ = run(path, {A: DAY})

    assert receipt.cells > 0 and path.read_bytes() != before


def test_a_failed_replace_keeps_the_original_and_removes_the_temporary_file(tmp_path: Path, monkeypatch) -> None:
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()

    def locked(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(sp_workflow.generic_workbook.os, "replace", locked)

    with pytest.raises(WorkbookLockedError, match="通用.xlsm 無法取代"):
        run(path, {A: DAY})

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
        run(path, {A: DAY})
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


def stored(pg, tdcc: str, trade: dt.date, trades: dt.date | None = None) -> None:
    """資料庫一檔核對寫回過的商品：起單建檔的 Trade date `trade`、交易明細的交易日 `trades`（預設同 `trade`）、
    ISIN、比價日 1 與 6。"""
    seed_products(pg, [inventory(tdcc, [("台北", 10000)], **{"交易日": trade})])
    trade_row(pg, tdcc, trade if trades is None else trades)
    for slot in range(1, 13):
        value = {1: DAY_1, 6: DAY_6}.get(slot)
        pg.execute("INSERT INTO workflow.autocall_date (tdcc, slot, value) VALUES (%s, %s, %s)", (tdcc, slot, value))
    check_terms(pg, tdcc)


# ---------- 交易明細和起單建檔的交易日 ----------


def test_trade_dates_must_agree_between_the_trades_and_the_order_sheet() -> None:
    def on(tdcc, day):  # 資料庫裡的這檔只看 Trade date
        return stored_product(tdcc, trade_date=day)

    def trades(*days):
        return [TradeRow(day, "USD", Decimal(10000), "台北", None) for day in days]

    batch, notes = agreed_trade_dates(
        [A, B, C, D], {A: on(A, DAY), B: on(B, EARLIER), C: on(C, None)}, {A: trades(DAY, DAY), B: trades(EARLIER)}
    )
    assert batch == {A: DAY, B: EARLIER}
    assert notes == (
        f"這批有 2 檔無法確認交易日（交易明細和起單建檔要都有、而且相同），沒有回填：{C}（沒有起單建檔的 Trade date、交易明細）、"
        f"{D}（資料庫沒有這檔）",
    )
    with pytest.raises(GenericBackfillError) as differ:
        agreed_trade_dates([A, B], {A: on(A, DAY), B: on(B, DAY)}, {A: trades(EARLIER), B: trades(DAY, EARLIER)})
    assert str(differ.value) == (
        f"這批有 2 檔交易明細的交易日和起單建檔的 Trade date 不同：{A}（交易明細 2026-12-10，起單建檔 2026-12-11）、"
        f"{B}（交易明細 2026-12-10、2026-12-11，起單建檔 2026-12-11）。整份不寫，請先更正後再按一次"
    )
    with pytest.raises(GenericBackfillError, match="這批 1 檔都無法確認交易日"):
        agreed_trade_dates([A], {A: on(A, DAY)}, {})


# ---------- 正式視窗（資料庫） ----------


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
        f"這批有 1 檔無法確認交易日（交易明細和起單建檔要都有、而且相同），沒有回填：{C}（資料庫沒有這檔）",
    )
    assert receipt.unconfirmed == ((C, "資料庫沒有這檔"),), "結果表另列一列（#694）"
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
    with pytest.raises(GenericBackfillError, match="這批 1 檔都無法確認交易日"):
        fill_generic_workbook(pg_settings, path, batch, PATHS)

    assert path.read_bytes() == before


def not_excel(path: Path, content: str) -> None:
    """把 `path` 換成讀不了的 Excel 檔：`bytes` 不是 zip、`zip` 是 zip 但不是 Excel。"""
    if content == "bytes":
        path.write_bytes(b"not an Excel workbook")
    else:
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("readme.txt", "not an Excel workbook")


@pytest.mark.parametrize("content", ["bytes", "zip"])
def test_the_main_window_explains_a_preparation_list_that_is_not_an_excel_file(tmp_path: Path, content) -> None:
    """準備清單不是可讀的 Excel 檔（#697）：中文說明、只寫檔名，不寫例外名稱與完整路徑；什麼都不寫。
    讀準備清單在連資料庫之前，所以不需要資料庫。"""
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY)])})
    before = path.read_bytes()
    batch = preparation_list(tmp_path / "待核對_1", [A], [])
    not_excel(batch / "準備清單.xlsx", content)

    with pytest.raises(GenericBackfillError) as error:
        fill_generic_workbook(None, path, batch, PATHS)

    text = str(error.value)
    assert text.startswith("讀不到準備清單：準備清單.xlsx（不是 Excel 檔或檔案已損壞）；")
    assert str(tmp_path) not in text
    assert not any(name in text for name in ("BadZipFile", "InvalidFileException", "KeyError", "Error", "Exception"))
    assert path.read_bytes() == before


@pytest.mark.db
def test_the_main_window_stops_when_the_trades_and_the_order_sheet_disagree(pg, pg_settings, tmp_path: Path) -> None:
    stored(pg, A, DAY)
    stored(pg, B, DAY, trades=EARLIER)
    batch = preparation_list(tmp_path / "待核對_1", [A, B], [])
    path = build(tmp_path / "通用.xlsm", {DEC: Sheet([row(A, DAY), row(B, DAY), row(B, EARLIER)])})
    before = path.read_bytes()

    with pytest.raises(GenericBackfillError) as error:
        fill_generic_workbook(pg_settings, path, batch, PATHS)

    assert str(error.value) == (
        f"這批有 1 檔交易明細的交易日和起單建檔的 Trade date 不同：{B}（交易明細 2026-12-10，起單建檔 2026-12-11）。"
        "整份不寫，請先更正後再按一次"
    )
    assert path.read_bytes() == before

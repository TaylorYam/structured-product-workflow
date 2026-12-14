"""商品總表（#291；`workflow.product` 整張匯出 #122 已拿掉，#558）。資料庫測試對真的 PostgreSQL，只留讀資料庫與存檔的
行為（讀哪些表、交易列的 SQL、空的資料庫、寫不進去）；總表的格子與格式用不連資料庫的 `Stored`（`store_synth`）排成
活頁簿來看（`summary_book`，#721）。資料全部虛構。"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from order_synth import CONFIG, PREFIXES, VALUES, A, B, order_row
from sp_workflow.file_tools import FileWriteError
from sp_workflow.lifecycle import KO, AutoEvent, replace_auto_events
from sp_workflow.product_export import (
    PRODUCT_FIELDS,
    SUMMARY_COLUMNS,
    export_summary,
    summary_book,
    summary_name,
    trade_columns,
)
from sp_workflow.product_store import Lifecycle, Stored
from sp_workflow.product_terms import drafts_from, write_batch
from sp_workflow.status import Lifecycle as LifecycleState
from store_synth import stored

UF_215 = {"Upfront / NotePrice (%)": Decimal("97.85")}


def import_order(pg, tdcc: str) -> None:
    receipt = write_batch(pg, drafts_from([order_row(tdcc, UF_215)], CONFIG, pg), CONFIG, user="tester")
    assert receipt.lines[0].imported, receipt.lines[0].detail


def product_columns(pg) -> list[str]:
    rows = pg.execute(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_schema = 'workflow' AND table_name = 'product' ORDER BY ordinal_position"
    ).fetchall()
    return [name for (name,) in rows]


def read_back(path: Path) -> list[list[object]]:
    sheet = openpyxl.load_workbook(path).active
    return [list(row) for row in sheet.iter_rows(values_only=True)]


# ---------------------------------------------------------------- 商品總表（#291）


def add_trades(pg, tdcc: str, rows: list[tuple]) -> None:
    """交易列：(分公司, FC1, 金額) 或再加 (FC2, 新加坡)（#420）。"""
    (run_id,) = pg.execute(
        "INSERT INTO workflow.import_run (daily_file_name, daily_sha256, summary) VALUES ('每日更新.xlsx', 'x', '{}')"
        " RETURNING run_id"
    ).fetchone()
    for seq, (branch, fc, amount, *more) in enumerate(rows, start=1):
        fc2, singapore = (*more, None, None)[:2]
        pg.execute(
            "INSERT INTO workflow.trade_row (tdcc, row_seq, trade_date, product, currency, amount, fc_name, fc2_name,"
            " singapore, branch, first_run_id) VALUES (%s, %s, '2026-10-15', 'FCN', 'USD', %s, %s, %s, %s, %s, %s)",
            (tdcc, seq, amount, fc, fc2, singapore, branch, run_id),
        )


def as_dicts(path: Path) -> list[dict[str, object]]:
    header, *rows = read_back(path)
    return [dict(zip(header, row, strict=True)) for row in rows]


Trades = dict[str, list[tuple[str, str, Decimal]]]


def product(tdcc: str, changes: dict[str, object] | None = None, **columns: object) -> Stored:
    """起單資料匯入後、在庫的這檔（不連資料庫）：同 `import_order` 寫進去的欄位，`changes` 改畫面的值，
    `columns` 蓋過資料庫欄。"""
    return stored(
        tdcc,
        fields={**VALUES, **UF_215, **(changes or {})},
        issuer=CONFIG.issuer_names[PREFIXES[tdcc[:3]]],
        lifecycle=Lifecycle(LifecycleState.IN_STOCK),
        **columns,
    )


def summary_file(tmp_path: Path, *products: Stored, trades: Trades | None = None) -> Path:
    """`products` 照順序排成總表（不連資料庫），存到暫存資料夾。"""
    path = tmp_path / "商品總表.xlsx"
    summary_book(products, trades or {}, {}).save(path)
    return path


def summary(tmp_path: Path, *products: Stored) -> list[dict[str, object]]:
    return as_dicts(summary_file(tmp_path, *products))


def test_summary_name_has_the_date_and_time() -> None:
    assert summary_name(dt.datetime(2026, 10, 27, 9, 8, 7)) == "商品總表_20261027_090807.xlsx"


def test_every_product_field_is_a_summary_column() -> None:
    assert set(PRODUCT_FIELDS) <= set(SUMMARY_COLUMNS), "照欄名取值：欄名打錯會整欄變 -"


@pytest.mark.db
def test_an_empty_summary_still_writes_the_header_with_two_trade_groups(pg, tmp_path: Path) -> None:
    receipt = export_summary(pg, tmp_path / "x.xlsx")

    assert receipt.count == 0
    assert read_back(tmp_path / "x.xlsx") == [[*SUMMARY_COLUMNS, *trade_columns(2)]]
    assert "總表[[分公司_1]:[金額_2]]" in openpyxl.load_workbook(tmp_path / "x.xlsx")["分公司x幣別"]["A1"].value.text, (
        "分析分頁照總表的交易組數（#293）"
    )


@pytest.mark.db
def test_summary_rows_follow_the_new_summary_columns(pg, tmp_path: Path) -> None:
    import_order(pg, B)
    import_order(pg, A)
    pg.execute("INSERT INTO workflow.check_terms (tdcc, status) VALUES (%s, '完成')", (A,))
    pg.execute(
        "INSERT INTO workflow.underlying_price (tdcc, seq, code, initial_price, strike_price, ki_price, ko_price)"
        " VALUES (%s, 1, 'AAA UW', 100, 80, 65, 100)",
        (A,),
    )
    pg.execute(
        "INSERT INTO workflow.autocall_date (tdcc, slot, value) VALUES (%s, 1, '2026-11-16'), (%s, 2, NULL)", (A, A)
    )
    add_trades(pg, A, [("台北", "Amy", 100000), ("台中", "PB", 50000), ("新竹", "Ben", 30000)])
    replace_auto_events(pg, A, [AutoEvent(KO, dt.date(2026, 11, 16))], user="tester")
    pg.execute("UPDATE workflow.product SET strike_date = NULL WHERE tdcc = %s", (B,))
    path = tmp_path / "商品總表.xlsx"

    receipt = export_summary(pg, path)

    a, b = as_dicts(path)
    assert receipt.count == 2 and (a["TDCC Code"], b["TDCC Code"]) == (A, B), "依 TDCC 排序，前導零保留"
    assert list(a) == [*SUMMARY_COLUMNS, *trade_columns(3)], "交易組數是最多那一檔的筆數"
    assert (a["存續狀態"], a["事件發生日"], a["事件標的"]) == ("KO", dt.datetime(2026, 11, 16), "-")
    assert (b["存續狀態"], b["事件發生日"]) == ("在庫", "-")
    assert (a["發行機構"], a["承作幣別"], a["K(%)"], a["KI(Freq)"]) == ("Barclays", "USD", 80, "AM")
    assert (a["承作總額"], b["承作總額"]) == (180000, "-")
    assert [a[f"{n}_3"] for n in ("分公司", "FC", "金額")] == ["新竹", "Ben", 30000], "照交易明細順序"
    assert {b[c] for c in trade_columns(3)} == {"-"}
    last = openpyxl.load_workbook(path).active.cell(1, len(a))
    assert (last.value, last.fill.fgColor.rgb[-6:]) == ("金額_3", "F8CBAD"), "多出來的組也是承作的底色"
    assert (a["比價日_1"], a["比價日_2"], b["比價日_1"]) == (dt.datetime(2026, 11, 16), "-", "-")
    assert SUMMARY_COLUMNS.index("期初定價日") == SUMMARY_COLUMNS.index("交易日") + 1, (
        "期初定價日接在交易日後面（#297）"
    )
    assert (a["期初定價日"], b["期初定價日"]) == (dt.datetime(2026, 10, 15), "-")
    assert [a[c] for c in ("UL_1", "UL_1_進場價", "UL_1_執行價", "UL_1_下限價", "UL_1_KO價")] == [
        "AAA UW",
        100,
        80,
        65,
        100,
    ]
    assert (a["UL_2"], a["UL_2_進場價"], a["UL_3"]) == ("BBB UN", "-", "-"), "有代碼沒價格寫 -"
    assert {a[c] for c in ("私銀註記", "新加坡註記", "參與率(%)", "Lookback 期間")} == {"-"}, "FCN 沒有參與率、回顧期間"
    assert all(value is not None for row in (a, b) for value in row.values()), "沒有空白格"


@pytest.mark.db
def test_the_summary_shows_fc2_and_the_singapore_mark(pg, tmp_path: Path) -> None:
    """#420：有 FC2 的交易組寫「FC1／FC2」、金額不拆；新加坡註記有一列 Y 就是 Y，都不是 Y 是 N，沒有值（舊資料）是 -。"""
    import_order(pg, A)
    import_order(pg, B)
    add_trades(pg, A, [("台北", "Amy", 100000, "Ben", "N"), ("台中", "Pat", 50000, None, " y ")])
    add_trades(pg, B, [("台北", "Amy", 100000, None, "N"), ("台中", "Pat", 50000)])
    path = tmp_path / "商品總表.xlsx"

    export_summary(pg, path)

    a, b = as_dicts(path)
    assert [a[c] for c in ("FC_1", "金額_1", "FC_2", "承作總額")] == ["Amy／Ben", 100000, "Pat", 150000]
    assert (a["新加坡註記"], b["新加坡註記"]) == ("Y", "N")
    pg.execute("UPDATE workflow.trade_row SET singapore = NULL WHERE tdcc = %s", (B,))
    export_summary(pg, path)
    assert as_dicts(path)[1]["新加坡註記"] == "-", "舊資料沒有新加坡欄"


def test_express_is_in_the_summary_like_fcn(tmp_path: Path) -> None:
    """FCN_Express 和 FCN 在同一張總表（#302）：Product 寫商品種類，Non-Call 寫 0。"""
    express = product(A, {"Product": "FCN_Express", "Guaranteed Periods (m)": 0})

    a, b = summary(tmp_path, express, product(B))

    assert (a["Product"], a["Non-Call(月)"]) == ("FCN_Express", 0)
    assert b["Product"] == "FCN"


BEN = {
    **UF_215,
    "Product": "BEN",
    "Guaranteed Periods (m)": 6,
    "KO Type": "Period End",
    "Barrier Type": "NONE",
    "KI Barrier (%)": None,
    "KO Barrier (%)": None,
    "Coupon Barrier (%)": Decimal(90),
}


def import_ben(pg, tdcc: str, changes: dict[str, object] | None = None) -> None:
    """起單資料匯入一檔 BEN（test_summary_analysis 的資料庫測試用）。"""
    receipt = write_batch(
        pg, drafts_from([order_row(tdcc, {**BEN, **(changes or {})})], CONFIG, pg), CONFIG, user="tester"
    )
    assert receipt.lines[0].imported, receipt.lines[0].detail


def ben(tdcc: str, changes: dict[str, object] | None = None, **columns: object) -> Stored:
    """匯入後的 BEN：參與率是起單資料確認帶的預設 100（#373）。"""
    return product(tdcc, {**BEN, "Participation (%)": Decimal(100), **(changes or {})}, **columns)


def test_ben_is_in_the_summary_with_the_participation(tmp_path: Path) -> None:
    """BEN 和 FCN 在同一張總表（#373、ADR 0029）：Product 寫 BEN；沒有 KO 的 KO(%) 寫 -，
    配息門檻（紅利門檻）接在 Coupon 後面（#406），參與率接在配息門檻後面（#463）；其他商品的參與率寫 -。"""
    a, b = summary(tmp_path, ben(A), product(B))

    assert (a["Product"], a["Non-Call(月)"]) == ("BEN", 6)
    assert (a["KO(%)"], a["配息門檻(%)"]) == ("-", 90)
    assert SUMMARY_COLUMNS.index("參與率(%)") == SUMMARY_COLUMNS.index("配息門檻(%)") + 1
    assert (a["參與率(%)"], b["參與率(%)"]) == (100, "-"), "BEN 預設 100；FCN 沒有"
    assert (a["Lookback 期間"], b["Lookback 期間"]) == ("-", "-"), "不是 lookback"


def test_the_summary_shows_the_lookback_period(tmp_path: Path) -> None:
    """Lookback 的 BEN（#374、#463）：Lookback 期間寫「交易日~回顧結束日」，起點和比價一樣是交易日（ADR 0029），
    不是期初定價日。"""
    lookback = {"Participation (%)": Decimal(0), "Lookback end date": dt.date(2026, 11, 5)}

    (a,) = summary(tmp_path, ben(A, lookback, strike_date=dt.date(2026, 10, 16)))

    assert (a["交易日"], a["期初定價日"]) == (dt.datetime(2026, 10, 15), dt.datetime(2026, 10, 16))
    assert a["Lookback 期間"] == "2026/10/15~2026/11/5", "從交易日起，月日不補零（同日期欄 yyyy/m/d）"
    assert a["參與率(%)"] == 0, "Digital 的參與率 0 照寫，不是 -"


def test_the_lookback_period_without_a_trade_date_is_a_dash(tmp_path: Path) -> None:
    """沒有交易日（未填齊的商品條件）時比價算不出回顧期間（待確認），總表也不另找起點，寫 -（#463）。"""
    no_trade_date = ben(A, {"Lookback end date": dt.date(2026, 11, 5)}, trade_date=None)

    assert summary(tmp_path, no_trade_date)[0]["Lookback 期間"] == "-"


def test_the_analysis_sheets_only_name_summary_columns(tmp_path: Path) -> None:
    """分析分頁的公式用欄名參照總表（#293），加欄（#463）不會讓參照錯位：參照到的欄名都在總表裡，
    分公司／FC／金額連在一起、照組排在最後（分公司那塊的第 3n-2 欄是第 n 組的分公司）。"""
    trades = [("台北", "Amy", Decimal(100000)), ("台中", "Ben", Decimal(50000)), ("新竹", "Cat", Decimal(30000))]
    path = summary_file(tmp_path, ben(A, {"Lookback end date": dt.date(2026, 11, 5)}), trades={A: trades})

    book = openpyxl.load_workbook(path)
    header = [cell.value for cell in book["商品總表"][1]]
    formulas = "".join(book[title]["A1"].value.text for title in ("發行機構x幣別", "分公司x幣別"))
    names = set(re.findall(r"總表\[\[?([^\[\]:]+)\]", formulas)) | set(re.findall(r":\[([^\[\]]+)\]\]", formulas))
    assert names and names <= set(header), names - set(header)
    assert header[-9:] == list(trade_columns(3)), "交易組在最後、連在一起"
    assert "總表[[分公司_1]:[金額_3]]" in formulas


def test_the_summary_shows_the_coupon_barrier_of_dacn(tmp_path: Path) -> None:
    """DACN 的配息門檻（#367）：起單資料匯入存進資料庫，總表接在 Coupon 後面；其他商品寫 -。"""
    dacn = product(A, {"Product": "DACN", "Coupon Barrier (%)": Decimal(75)})

    a, b = summary(tmp_path, dacn, product(B))

    assert SUMMARY_COLUMNS.index("配息門檻(%)") == SUMMARY_COLUMNS.index("Coupon p.a. (%)") + 1
    assert (a["Product"], a["配息門檻(%)"], b["配息門檻(%)"]) == ("DACN", 75, "-")


def test_the_summary_shows_the_ko_step_of_stepdown(tmp_path: Path) -> None:
    """Stepdown 的 KO 降幅（#537）：起單資料匯入時填、存進資料庫，總表接在 Lookback 期間後面；其他商品寫 -。"""
    stepdown = product(A, {"Product": "FCN_Stepdown", "KO Step Down (%)": Decimal(3)})

    a, b = summary(tmp_path, stepdown, product(B))

    assert SUMMARY_COLUMNS.index("KO降幅(%)") == SUMMARY_COLUMNS.index("Lookback 期間") + 1
    assert (a["Product"], a["KO降幅(%)"], b["KO降幅(%)"]) == ("FCN_Stepdown", 3, "-")


def test_summary_cells_are_centred_with_fonts_by_content(tmp_path: Path) -> None:
    path = summary_file(tmp_path, product(A), trades={A: [("台北", "Amy", Decimal(100000))]})

    sheet = openpyxl.load_workbook(path).active
    header = {cell.value: cell.column for cell in sheet[1]}
    cell = {name: sheet.cell(2, column) for name, column in header.items()}
    assert sheet.title == "商品總表" and sheet.freeze_panes == "G2" and sheet.tables["總表"].ref == sheet.dimensions
    assert (sheet["A1"].font.name, sheet["A1"].font.b) == ("微軟正黑體", True)
    assert (sheet.cell(1, header["TDCC Code"]).font.name, sheet.cell(1, header["TDCC Code"]).font.b) == (
        "Calibri",
        True,
    )
    assert cell["分公司_1"].font.name == "微軟正黑體" and cell["FC_1"].font.name == "Calibri"
    assert cell["存續狀態"].font.name == "微軟正黑體" and cell["私銀註記"].font.name == "Calibri", "在庫是中文、- 不是"
    assert cell["TDCC Code"].number_format == "@" and cell["交易日"].number_format == "yyyy/m/d"
    fills = {name: sheet.cell(1, column).fill.fgColor.rgb[-6:] for name, column in header.items()}
    assert [fills[n] for n in ("存續狀態", "事件標的", "Product", "新加坡註記", "交易日", "期初定價日", "到期日")] == [
        "F8CBAD", "F8CBAD", "C5E0B4", "C5E0B4", "FFE699", "FFE699", "FFE699"
    ]  # fmt: skip
    assert [fills[n] for n in ("期初定價", "參與率(%)", "Lookback 期間", "UL_1", "UL_5_KO價", "分公司_1", "金額_2")] == [
        "BDD7EE", "BDD7EE", "BDD7EE", "DBDBDB", "DBDBDB", "F8CBAD", "F8CBAD"
    ]  # fmt: skip
    assert sheet["A1"].font.sz == 10 and cell["存續狀態"].fill.fill_type is None, "表頭 10 號字；資料列不上底色"
    assert {(c.alignment.horizontal, c.alignment.vertical) for row in sheet.iter_rows() for c in row} == {
        ("center", "center")
    }


@pytest.mark.db
def test_a_failed_summary_write_keeps_the_old_file(pg, tmp_path: Path, monkeypatch) -> None:
    import_order(pg, A)
    path = tmp_path / "商品總表.xlsx"
    path.write_bytes(b"old")

    def locked(_source, _target):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "replace", locked)

    with pytest.raises(FileWriteError, match="同名檔開在 Excel 時請先關掉"):
        export_summary(pg, path)

    assert path.read_bytes() == b"old" and list(tmp_path.iterdir()) == [path], "不留暫存檔"

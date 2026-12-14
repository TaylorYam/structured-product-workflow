"""備援視窗貼上的交易明細與起單建檔（#683、ADR 0035）：`backup_paste` 讀出來的值和直接讀 Excel 格子相同。

- 剪貼簿的 XML Spreadsheet（格子存的值）轉成的文字，讀出來和直接讀格子完全一樣，小數不四捨五入（督導 2026-12-12 定案）。
- 純文字（畫面顯示的字：`2026/10/15`、`1,000,000`、`2.15%`、會計格式的空白）照 Excel 的解讀換回格子的值；
  顯示的位數比格子少時讀到的是顯示的值（文件寫明的限制）。
- 交易明細（新舊版面）、起單建檔讀出來的值和讀單獨的每日更新、起單建檔相同（同一個讀取端）。
- 空白、只有表頭、少了表頭、貼錯區、表頭不對時整份不讀，訊息說清楚。
- 存進批次資料夾的兩份是原樣的文字；sha256 取自讀進來的內容。
資料全部虛構（tests/backup_synth.py）。
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import os
import re
from pathlib import Path

import pytest

from backup_synth import (
    ORDER_LINES,
    TRADES,
    grid_orders_text,
    grid_trades_text,
    order_rows,
    orders_text,
    paste_text,
    trade_rows,
    trades_text,
    write_pasted,
    xml_spreadsheet,
)
from db_synth import legacy_trade, write_daily
from order_synth import CONFIG, PREFIXES, A, B, sheet_line, write_sheet
from sp_workflow import backup_paste
from sp_workflow.backup_paste import (
    ORDER_FILE,
    TRADE_FILE,
    PasteError,
    excel_value,
    read_orders,
    read_pasted,
    read_trades,
    table,
    xml_text,
)
from sp_workflow.daily_import import LEGACY_TRADE_HEADERS, read_daily
from sp_workflow.database import OperatorError
from sp_workflow.order_terms import collect_orders, read_sheet

# ---------------------------------------------------------------- 一格的字 → 格子的值


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("2026/12/10", dt.datetime(2026, 12, 10)),
        (" 2026-1-5 ", dt.datetime(2026, 1, 5)),
        ("2026/12/10 9:30", dt.datetime(2026, 12, 10, 9, 30)),
        ("2026/13/45", "2026/13/45"),
        ("3,000,000", 3000000),
        (" 1,234.50 ", 1234.5),
        ("97.1234", 97.1234),
        ("(1,000.00)", -1000),
        ("-2.5", -2.5),
        ("85%", 0.85),
        ("1.59%", 0.0159),
        ("0", 0),
        ("0.5", 0.5),
        ("029199990001", "029199990001"),  # TDCC：只能是文字格子
        ("123456789012", "123456789012"),  # 12 位數字一般格式會顯示成科學記號
        ("007", "007"),
        ("'85%", "85%"),  # 文字格子（XML Spreadsheet 轉的）
        ("-", "-"),
        ("收盤價", "收盤價"),
        ("  ", None),
        ("", None),
    ],
)
def test_excel_value_reads_what_the_cell_holds(text: str, value: object) -> None:
    got = excel_value(text)

    assert got == value and type(got) is type(value)


def test_tab_separated_text_with_quoted_cells() -> None:
    text = '表頭\t備註\r\n1\t"第一行\n第二行"\r\n2\t"說 ""是"""\r\n'

    assert table(text) == [("表頭", "備註"), (1, "第一行\n第二行"), (2, '說 "是"')]


# ---------------------------------------------------------------- 剪貼簿的 XML Spreadsheet


def test_xml_spreadsheet_keeps_every_decimal_and_reads_like_the_cells() -> None:
    rows = [
        ["TDCC", "Strike (%)", "UF", "Trade date", "金額", "Note", None, "最後"],
        ["029199990001", 72.3456, 0.012345, dt.datetime(2026, 12, 10), 3000000, "85%", None, "x"],
        ["037199990002", 1e-05, -0.5, dt.datetime(2026, 12, 10, 9, 30, 15), 12, "'引號", True, None],
    ]

    text = xml_text(xml_spreadsheet(rows))
    got = table(text)

    assert "72.3456" in text and "2026/12/10" in text and "\t'85%" in text  # 不四捨五入；看起來是數字的文字加 '
    want = [
        tuple(rows[0]),
        ("029199990001", 72.3456, 0.012345, dt.datetime(2026, 12, 10), 3000000, "85%", None, "x"),
        ("037199990002", 1e-05, -0.5, dt.datetime(2026, 12, 10, 9, 30, 15), 12, "'引號", "TRUE"),
    ]
    assert got == want
    assert [[type(v) for v in row] for row in got] == [[type(v) for v in row] for row in want], "整數讀成整數"
    assert "\t3000000\t" in text and "\t12\t" in text


def test_xml_spreadsheet_skipped_rows_merged_cells_and_rich_text() -> None:
    data = (
        '<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"'
        ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="x"><Table>'
        '<Row><Cell ss:MergeAcross="1"><Data ss:Type="String">合併</Data></Cell><Cell><Data ss:Type="Number">1</Data>'
        '</Cell></Row><Row ss:Index="3"><Cell ss:Index="2"><ss:Data ss:Type="String"'
        ' xmlns="http://www.w3.org/TR/REC-html40"><B>粗</B>體</ss:Data></Cell></Row>'
        "</Table></Worksheet></Workbook>"
    ).encode()

    assert table(xml_text(data)) == [("合併", None, 1), (), (None, "粗體")]


@pytest.mark.parametrize("data", [b"not xml", b"<Workbook/>"])
def test_something_else_is_not_an_xml_spreadsheet(data: bytes) -> None:
    with pytest.raises(ValueError):
        xml_text(data)


_HEAD = (
    '<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"'
    ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="x"><Table>'
)
_TAIL = "</Table></Worksheet></Workbook>"


def malformed(rows: str) -> bytes:
    """合成的壞掉的 XML Spreadsheet：表頭表尾正常，`rows` 是 Table 裡的內容。"""
    return (_HEAD + rows + _TAIL).encode("utf-8") + b"\0"


MALFORMED = {  # 剪貼簿的完整值壞掉的各種樣子（全部虛構）
    "truncated": xml_spreadsheet([["TDCC", "Strike (%)"], ["029199990001", 72.3456]])[:-60],
    "unknown-encoding": b'<?xml version="1.0" encoding="no-such-encoding"?><Workbook/>',
    "number-text": malformed('<Row><Cell><Data ss:Type="Number">七十二</Data></Cell></Row>'),
    "number-infinite": malformed('<Row><Cell><Data ss:Type="Number">Infinity</Data></Cell></Row>'),
    "number-nan": malformed('<Row><Cell><Data ss:Type="Number">NaN</Data></Cell></Row>'),
    "datetime": malformed('<Row><Cell><Data ss:Type="DateTime">2026-13-45T00:00:00.000</Data></Cell></Row>'),
    "index-text": malformed('<Row><Cell ss:Index="B"><Data ss:Type="String">x</Data></Cell></Row>'),
    "index-backwards": malformed(
        '<Row><Cell><Data ss:Type="String">a</Data></Cell><Cell><Data ss:Type="String">b</Data></Cell>'
        '<Cell ss:Index="1"><Data ss:Type="String">c</Data></Cell></Row>'
    ),
    "index-huge": malformed('<Row ss:Index="999999999"><Cell><Data ss:Type="String">x</Data></Cell></Row>'),
    "merge-negative": malformed('<Row><Cell ss:MergeAcross="-1"><Data ss:Type="String">x</Data></Cell></Row>'),
    "merge-huge": malformed('<Row><Cell ss:MergeAcross="99999999"><Data ss:Type="String">x</Data></Cell></Row>'),
}


@pytest.mark.parametrize("data", MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_clipboard_values_are_a_value_error(data: bytes) -> None:
    """剪貼簿的完整值壞掉、讀不懂時一律是 `ValueError`（不是其他例外、也不會配置超大的表）：視窗收到就改貼純文字並提示。"""
    with pytest.raises(ValueError):
        xml_text(data)


def test_display_text_rounds_where_the_clipboard_values_do_not() -> None:
    """畫面只顯示兩位小數時，純文字讀到的是四捨五入的值；XML Spreadsheet 讀到格子存的值（視窗會提示前者）。"""
    line = sheet_line(A, {"Strike (%)": 72.3456})
    rows = order_rows([line])
    shown = [rows[0], [f"{v:.2f}" if isinstance(v, float) else ("" if v is None else str(v)) for v in rows[1]]]

    exact = read_orders(xml_text(xml_spreadsheet(rows)))[A][0][1]["Strike (%)"]
    rounded = read_orders(paste_text(shown))[A][0][1]["Strike (%)"]

    assert (exact, rounded) == (72.3456, 72.35)


# ---------------------------------------------------------------- 和現有讀取端相同


def daily_fields(daily) -> dict:
    return {f.name: getattr(daily, f.name) for f in dataclasses.fields(daily) if f.name != "prices"}


@pytest.mark.parametrize("source", ["text", "xml"])
@pytest.mark.parametrize("legacy", [False, True], ids=["new", "legacy"])
def test_trades_read_like_the_daily_update(tmp_path: Path, source: str, legacy: bool) -> None:
    trades = [*TRADES, {**TRADES[0], "TDCC": "12345", "金額": "很多"}, {**TRADES[1], "備註": "Cancel"}]
    headers = LEGACY_TRADE_HEADERS if legacy else None
    if legacy:
        trades = [legacy_trade(t, "主管") for t in trades]
    kw = {"headers": headers} if headers else {}
    text = trades_text(trades, **kw) if source == "text" else xml_text(xml_spreadsheet(trade_rows(trades, **kw)))
    alone = read_daily(write_daily(tmp_path / "d.xlsx", trades, trade_headers=headers or trade_rows()[0]), prices=False)

    daily = read_trades(text)

    assert daily_fields(daily) == daily_fields(alone)
    assert daily.prices is None and daily.layout == alone.layout
    assert set(daily.trades) == {A, B} and len(daily.blocked) == 1 and daily.cancelled_trade_rows == 1


def test_trade_display_text_is_the_cell_value(tmp_path: Path) -> None:
    """交易明細的日期、千分位金額、百分比 UF 讀成和格子一樣的值。"""
    row = {**TRADES[0], "金額": 3000000}
    text = trades_text([row])
    assert "2026/10/15" in text and " 3,000,000 " in text and "2.15%" in text

    (got,) = read_trades(text).trades[A]

    (want,) = read_daily(write_daily(tmp_path / "d.xlsx", [row]), prices=False).trades[A]
    assert got == want and got["trade_date"] == dt.date(2026, 10, 15)


@pytest.mark.parametrize("source", ["text", "xml"])
def test_order_sheet_reads_like_the_daily_order_sheet(tmp_path: Path, source: str) -> None:
    lines = [*ORDER_LINES, {**ORDER_LINES[0], "TDCC": "037199990009", "Strike (%)": "八十", "KO Type": "weekly"}]
    alone = write_sheet(tmp_path / "o.xlsx", lines)
    text = orders_text(lines) if source == "text" else xml_text(xml_spreadsheet(order_rows(lines)))
    trade_file, order_file = backup_paste.save(tmp_path, trades_text(), text)

    pasted = read_pasted(trade_file, order_file)

    rows = pasted.order_rows(PREFIXES, CONFIG.calendar)
    expected = collect_orders(" ".join(pasted.orders), alone, PREFIXES, CONFIG.calendar)
    assert [row.tdcc for row in rows] == [A, B, "037199990009"]
    for got, want in zip(rows, expected, strict=True):
        for name in (f.name for f in dataclasses.fields(want)):
            if name not in ("source", "lines"):
                assert getattr(got, name) == getattr(want, name), (got.tdcc, name)
        assert got.source == order_file
    assert [row.lines for row in rows] == [(2,), (3,), (4,)]  # 列號是貼上內容的第幾列
    assert rows[1].values["期初價格"] == "開盤價" and rows[1].values["Strike date"] == dt.date(2026, 10, 16)
    assert set(rows[2].notes) == {"Strike (%)", "KO Type"}  # 格子讀不懂記在那一檔，其他檔照讀
    assert set(read_sheet(alone)) == set(pasted.orders)


# ---------------------------------------------------------------- 貼錯時


@pytest.mark.parametrize(
    ("read", "text", "message"),
    [
        (read_trades, "", "還沒貼「交易明細」"),
        (read_orders, " \r\n\t\r\n", "還沒貼「起單建檔」"),
        (read_trades, paste_text([trade_rows()[0]]), "「交易明細」那一格只有表頭，沒有任何一列資料"),
        (read_orders, paste_text([order_rows()[0]]), "「起單建檔」那一格只有表頭，沒有任何一列資料"),
        (read_trades, "".join(trades_text().splitlines(True)[1:]), "「交易明細」少了表頭：第一列看起來是資料"),
        (read_orders, "".join(orders_text().splitlines(True)[1:]), "「起單建檔」少了表頭：第一列看起來是資料"),
        (
            read_trades,
            orders_text(),
            "「交易明細」那一格貼的是起單建檔（表頭是起單建檔的欄），請改貼到「起單建檔」那一格",
        ),
        (
            read_orders,
            trades_text(),
            "「起單建檔」那一格貼的是交易明細（表頭是交易明細的欄），請改貼到「交易明細」那一格",
        ),
        (
            read_trades,
            trades_text(headers=[h if h != "FC2" else "FC3" for h in trade_rows()[0]]),
            "貼上的交易明細不能用：「交易明細」的欄名和來源表不同",
        ),
        (
            read_orders,
            orders_text(headers=[h for h in order_rows()[0] if h != "KO Type"]),
            "貼上的起單建檔的表頭少了：KO Type",
        ),
    ],
)
def test_wrong_pastes_stop_with_a_clear_message(read, text: str, message: str) -> None:
    with pytest.raises(PasteError, match=re.escape(message)) as caught:
        read(text)
    assert isinstance(caught.value, OperatorError)


def test_check_lists_both_areas_at_once() -> None:
    with pytest.raises(PasteError) as caught:
        backup_paste.check("", trades_text())

    assert str(caught.value).splitlines() == [
        "還沒貼「交易明細」：在 Excel 選要核對的列，複製後貼在「1 準備」的「交易明細」表格",
        "「起單建檔」那一格貼的是交易明細（表頭是交易明細的欄），請改貼到「交易明細」那一格",
    ]
    backup_paste.check(trades_text(), orders_text())  # 兩格都對時不丟


# ---------------------------------------------------------------- 存進批次資料夾


def test_saved_files_hold_the_paste_as_is_and_come_back(tmp_path: Path) -> None:
    trades, orders = trades_text(), orders_text().replace("\r\n", "\n")

    files = backup_paste.save(tmp_path, trades, orders)

    assert files == (tmp_path / TRADE_FILE, tmp_path / ORDER_FILE)
    assert files[0].read_bytes() == trades.encode("utf-8") and files[1].read_bytes() == orders.encode("utf-8")
    assert set(tmp_path.iterdir()) == set(files)  # 沒有留下暫存檔


def test_unchanged_content_is_not_rewritten(tmp_path: Path) -> None:
    trade_file, _ = write_pasted(tmp_path)
    before = trade_file.stat().st_mtime_ns
    os.utime(trade_file, ns=(before - 10**9, before - 10**9))

    write_pasted(tmp_path)

    assert trade_file.stat().st_mtime_ns == before - 10**9


def test_read_pasted_hashes_what_it_read_and_names_the_file(tmp_path: Path) -> None:
    trade_file, order_file = write_pasted(tmp_path)

    pasted = read_pasted(trade_file, order_file)

    assert pasted.digests == tuple((p, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (trade_file, order_file))
    order_file.write_text("", encoding="utf-8")
    with pytest.raises(PasteError, match=re.escape(f"{ORDER_FILE}：還沒貼「起單建檔」")):
        read_pasted(trade_file, order_file)
    order_file.write_bytes("不是 UTF-8".encode("big5"))
    with pytest.raises(PasteError, match="不是備援視窗存的文字檔"):
        read_pasted(trade_file, order_file)


# ---------------------------------------------------------------- 剪貼簿數字的位數（#704）


@pytest.mark.parametrize(
    ("stored", "text"),
    [
        ("3.7000000000000002E-3", "0.0037"),  # Excel 存 0.37% 的樣子：二進位誤差
        ("2.379999999999995", "2.38"),
        ("57.35599999999999", "57.356"),
        ("72.3456", "72.3456"),
        ("1E-05", "0.00001"),
        ("3000000", "3000000"),
        ("1.5E+2", "150"),
    ],
)
def test_clipboard_numbers_keep_fifteen_significant_digits(stored: str, text: str) -> None:
    """剪貼簿的數字取 Excel 的 15 位有效數字：多出來的是二進位誤差，不再顯示一長串小數（#704）。"""
    data = malformed(f'<Row><Cell><Data ss:Type="Number">{stored}</Data></Cell></Row>')

    assert xml_text(data) == f"{text}\n"


# ---------------------------------------------------------------- 準備頁固定表頭的表格（#704）


def test_pasted_rows_drop_blank_and_header_rows_and_fill_every_column() -> None:
    text = paste_text([[" TDCC\n" if c == "TDCC" else c for c in trade_rows()[0]]])  # 表頭格子有換行、空白
    text += "\r\n" + grid_trades_text() + "\t\t\r\n" + "1\t2026/10/15\tFCN\t'037199990009\r\n"

    rows = backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, text)

    width = len(backup_paste.TRADE_LAYOUT.columns)
    assert len(rows) == 3 and {len(row) for row in rows} == {width}, "表頭列、空白列拿掉；每列補滿欄數"
    assert rows[2][:4] == ("1", "2026/10/15", "FCN", "'037199990009") and rows[2][4:] == ("",) * (width - 4)


@pytest.mark.parametrize(
    ("layout", "text", "message"),
    [
        (backup_paste.TRADE_LAYOUT, " \r\n\t\r\n", "剪貼簿沒有交易明細的資料列"),
        (backup_paste.TRADE_LAYOUT, "x\t" * 18 + "y", "貼上的資料有 19 欄，比「交易明細」的表頭（17 欄）多"),
        (backup_paste.ORDER_LAYOUT, "trades", "「起單建檔」的 TDCC 欄（第 2 欄）沒有任何一格是 TDCC"),
        (
            backup_paste.TRADE_LAYOUT,
            "2026/10/15\tFCN\t037199990009",
            "「交易明細」的 TDCC 欄（第 4 欄）沒有任何一格是 TDCC",
        ),
    ],
)
def test_pasting_the_wrong_rows_adds_nothing(layout, text: str, message: str) -> None:
    text = grid_trades_text() if text == "trades" else text

    with pytest.raises(PasteError, match=re.escape(message)):
        backup_paste.pasted_rows(layout, text)


@pytest.mark.parametrize("source", ["text", "xml"])
def test_grid_rows_saved_with_the_header_read_like_the_whole_copy(source: str) -> None:
    """只貼資料列、存檔時補上表頭：讀出來和以前連表頭一起貼的一樣（交易明細、起單建檔）。"""
    order_lines = [{k: v for k, v in line.items() if k in backup_paste.ORDER_COLUMNS} for line in ORDER_LINES]
    if source == "text":
        trades, orders = grid_trades_text(), grid_orders_text()
    else:
        trades = xml_text(xml_spreadsheet(trade_rows()[1:]))
        orders = xml_text(xml_spreadsheet(order_rows(order_lines, backup_paste.ORDER_COLUMNS)[1:]))

    saved_trades = backup_paste.layout_text(
        backup_paste.TRADE_LAYOUT, backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, trades)
    )
    saved_orders = backup_paste.layout_text(
        backup_paste.ORDER_LAYOUT, backup_paste.pasted_rows(backup_paste.ORDER_LAYOUT, orders)
    )

    assert saved_trades.startswith("編號\t交易日期\tProduct\tTDCC\t") and saved_orders.startswith("No.\tTDCC\t")
    assert daily_fields(read_trades(saved_trades)) == daily_fields(read_trades(trades_text()))
    assert read_orders(saved_orders) == read_orders(orders_text(order_lines))
    assert backup_paste.layout_text(backup_paste.ORDER_LAYOUT, []) == ""


@pytest.mark.parametrize(
    ("column", "cell", "text"),
    [
        ("UF", "0.0037", "0.37%"),
        ("UF", "2.15%", "2.15%"),
        ("UF", "", ""),
        ("TDCC", "'037199990001", "037199990001"),
        ("金額", "500000", "500000"),
    ],
)
def test_the_grid_shows_uf_as_a_percentage_like_excel(column: str, cell: str, text: str) -> None:
    at = backup_paste.TRADE_LAYOUT.columns.index(column)

    assert backup_paste.shown(backup_paste.TRADE_LAYOUT, at, cell) == text


# ---------------------------------------------------------------- 準備：交叉比對出 TDCC（#704）


C = "037199990003"
D = "037199990004"


def test_prepare_list_keeps_trades_that_are_live_and_ordered() -> None:
    """交易明細沒取消、起單建檔也有的才準備（重複只留一個）；都已取消的、起單建檔沒有的、不支援的商品列出原因；
    起單建檔多出來的列不管。"""
    trades = [
        TRADES[0],
        {**TRADES[0], "金額": 500000},  # 同一檔兩列
        {**TRADES[1], "備註": "Cancel"},  # B 都已取消
        {**TRADES[0], "TDCC": C},  # 起單建檔沒有
        {**TRADES[0], "TDCC": D, "Product": "RA"},  # 不支援的商品
    ]
    orders = [*ORDER_LINES, sheet_line("037199990005")]  # B 在起單建檔、多一檔其他交易日的

    listed = backup_paste.prepare_list(trades_text(trades), orders_text(orders))

    assert listed.tdccs == (A,)
    assert listed.skipped == (
        (B, backup_paste.ALL_CANCELLED),
        (C, backup_paste.NOT_ORDERED),
        (D, "商品種類「RA」不在備援核對的範圍，不準備"),
    )


def test_prepare_list_stops_when_nothing_can_be_prepared() -> None:
    with pytest.raises(PasteError) as caught:
        backup_paste.prepare_list(trades_text([{**TRADES[0], "備註": "Cancel"}]), orders_text())

    assert str(caught.value).splitlines() == [
        "交易明細和起單建檔對不出任何一檔可以準備：",
        f"{A}：{backup_paste.ALL_CANCELLED}",
    ]
    with pytest.raises(PasteError, match=re.escape("還沒貼「起單建檔」")):
        backup_paste.prepare_list(trades_text(), "")


def test_copying_only_visible_cells_fills_the_hidden_order_columns() -> None:
    """起單建檔的 Observation Frequency (m)、OTC、Funding Spread (bps) 是隱藏欄：只複製看得到的格子時剪貼簿少這三欄，
    貼上時補空白，讀出來和連隱藏欄一起複製的一樣（真實起單建檔 2026-10 起都是 28 欄、這三欄隱藏）。"""
    rows = order_rows(ORDER_LINES, backup_paste.ORDER_COLUMNS)[1:]
    hidden = [backup_paste.ORDER_COLUMNS.index(c) for c in ("Observation Frequency (m)", "OTC", "Funding Spread (bps)")]
    visible = [[v for i, v in enumerate(row) if i not in hidden] for row in rows]

    full = backup_paste.pasted_rows(backup_paste.ORDER_LAYOUT, xml_text(xml_spreadsheet(rows)))
    short = backup_paste.pasted_rows(backup_paste.ORDER_LAYOUT, xml_text(xml_spreadsheet(visible)))

    assert len(visible[0]) == 25 and [row[:18] for row in short] == [row[:18] for row in full]
    assert all(row[18:21] == ("", "", "") for row in short) and [row[21:] for row in short] == [
        row[21:] for row in full
    ]
    read = [read_orders(backup_paste.layout_text(backup_paste.ORDER_LAYOUT, r)) for r in (full, short)]
    assert read[0] == read[1], "讀取端不讀隱藏的三欄"


def test_columns_out_of_line_are_caught_by_the_date_columns() -> None:
    """欄位沒對齊（例：中間少選一欄）時 TDCC 還在原位，日期欄的檢查擋下，什麼都不貼。"""
    rows = order_rows(ORDER_LINES, backup_paste.ORDER_COLUMNS)[1:]
    at = backup_paste.ORDER_COLUMNS.index("Effective Date Offset(Calendar Days)")
    shifted = [[*row[:at], *row[at + 1 :]] for row in rows]  # 少了一欄：日期都往左一格，Maturity date 那格變成期初價格

    with pytest.raises(PasteError, match=re.escape("貼上的第 1 列「Maturity date」（第 26 欄）是「")) as caught:
        backup_paste.pasted_rows(backup_paste.ORDER_LAYOUT, xml_text(xml_spreadsheet(shifted)))
    assert "不是日期，欄位沒有對齊" in str(caught.value)
    with pytest.raises(PasteError, match=re.escape("「交易明細」的「交易日期」欄（第 2 欄）沒有日期")):
        backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, "1\t-\tFCN\t037199990001")


def test_legacy_trade_rows_are_not_taken() -> None:
    """舊版面（FC/PB、前台主管/投專，16 欄）的交易明細：TDCC、交易日期同位置，但 UF 那一格是期初價格的文字，
    整批擋下；不然備註會錯位到期初價格，取消的列被當成沒取消而準備（code review）。"""
    legacy = [{**TRADES[0], "FC/PB": "王小明", "前台主管/投專": None}, {**TRADES[1], "備註": "Cancel"}]
    rows = trade_rows(legacy, LEGACY_TRADE_HEADERS)[1:]

    with pytest.raises(
        PasteError, match=re.escape("貼上的第 1 列「UF」（第 11 欄）是「收盤價」，不是數字，欄位沒有對齊")
    ):
        backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, xml_text(xml_spreadsheet(rows)))


def test_whole_rows_copied_with_the_blank_column_a_line_up() -> None:
    """點列號選整列：前面多出表格左邊的空白 A 欄，拿掉後照樣對齊（續列的編號空白也一樣）。"""
    rows = [[None, *row] for row in trade_rows([TRADES[0], {**TRADES[1], "編號": None}])[1:]]

    got = backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, xml_text(xml_spreadsheet(rows)))

    assert got == backup_paste.pasted_rows(backup_paste.TRADE_LAYOUT, xml_text(xml_spreadsheet([r[1:] for r in rows])))
    assert got[0][3] == A and got[1][0] == ""

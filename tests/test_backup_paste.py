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
        (read_trades, "".join(trades_text().splitlines(True)[1:]), "「交易明細」那一格少了表頭：第一列看起來是資料"),
        (read_orders, "".join(orders_text().splitlines(True)[1:]), "「起單建檔」那一格少了表頭：第一列看起來是資料"),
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
        "還沒貼「交易明細」：在 Excel 選表頭那一列和要核對的列，複製後貼在「交易明細」那一格",
        "「起單建檔」那一格貼的是交易明細（表頭是交易明細的欄），請改貼到「交易明細」那一格",
    ]
    backup_paste.check(trades_text(), orders_text())  # 兩格都對時不丟


# ---------------------------------------------------------------- 存進批次資料夾


def test_saved_files_hold_the_paste_as_is_and_come_back(tmp_path: Path) -> None:
    trades, orders = trades_text(), orders_text().replace("\r\n", "\n")

    files = backup_paste.save(tmp_path, trades, orders)

    assert files == (tmp_path / TRADE_FILE, tmp_path / ORDER_FILE)
    assert files[0].read_bytes() == trades.encode("utf-8") and files[1].read_bytes() == orders.encode("utf-8")
    assert backup_paste.saved(tmp_path) == (trades, orders)
    assert set(tmp_path.iterdir()) == set(files)  # 沒有留下暫存檔


def test_unchanged_content_is_not_rewritten(tmp_path: Path) -> None:
    trade_file, _ = write_pasted(tmp_path)
    before = trade_file.stat().st_mtime_ns
    os.utime(trade_file, ns=(before - 10**9, before - 10**9))

    write_pasted(tmp_path)

    assert trade_file.stat().st_mtime_ns == before - 10**9


def test_nothing_saved_yet_gives_nothing_back(tmp_path: Path) -> None:
    assert backup_paste.saved(tmp_path) is None
    (tmp_path / TRADE_FILE).write_text(trades_text(), encoding="utf-8")
    assert backup_paste.saved(tmp_path) is None  # 少一份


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

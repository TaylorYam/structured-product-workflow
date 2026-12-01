"""備援檔的讀取（#613、ADR 0035）：程式現建的虛構備援檔用 `read_backup` 讀成型別化的資料，不連資料庫。

交易明細、BBG_DATA、起單建檔讀出來的值要和現有讀取端讀單獨的檔案時相同；日股開盤、信箱、評等是新分頁。
資料全部虛構。
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from backup_synth import (
    OPEN_DATE,
    ORDER_LINES,
    PRICES,
    TRADES,
    open_line,
    person,
    rating,
    write_backup,
)
from db_synth import write_daily
from order_synth import CONFIG, HEADERS, PREFIXES, A, B, write_sheet
from sp_workflow.backup_book import (
    HIDDEN_SHEETS,
    INITIAL_LABEL,
    MAILBOX_HEADERS,
    MAILBOX_SHEET,
    OPEN_HEADERS,
    OPEN_SHEET,
    ORDER_SHEET,
    PRICE_SHEET,
    RATING_HEADERS,
    RATING_SHEET,
    SHEET_NAMES,
    TRADE_SHEET,
    BackupBookError,
    read_backup,
    write_template,
)
from sp_workflow.credit_ratings import INITIAL
from sp_workflow.daily_import import BLOCKED, PRICE_HEADERS, TRADE_HEADERS, read_daily
from sp_workflow.database import OperatorError
from sp_workflow.mailbox import Person
from sp_workflow.order_terms import SHEET_HEADERS as ORDER_SHEET_HEADERS
from sp_workflow.order_terms import collect_orders, read_sheet


def details(book, sheet: str) -> list[tuple[int, str]]:
    return [(p.row, p.detail) for p in book.problems if p.sheet == sheet]


# ---------------------------------------------------------------- 和現有讀取端相同


def test_trades_and_prices_read_like_the_daily_update(tmp_path: Path) -> None:
    trades = [*TRADES, {**TRADES[0], "TDCC": "12345", "金額": "很多"}, {**TRADES[1], "備註": "Cancel"}]
    prices = [*PRICES, ("CCC UN", "虛構公司", "n/a", 1.0, 2.0, 3.0, 4.0)]
    # 分頁名稱同每日更新（BBG_Data）：股價不是數字的訊息寫的是分頁名稱，兩邊才會一字不差
    names = {PRICE_SHEET: "BBG_Data"}
    book = read_backup(write_backup(tmp_path / "b.xlsx", trades=trades, prices=prices, names=names))
    alone = read_daily(write_daily(tmp_path / "d.xlsx", trades, prices), prices=True)

    for name in (f.name for f in dataclasses.fields(alone)):
        assert getattr(book.daily, name) == getattr(alone, name), name
    assert book.prices == alone.prices
    assert set(book.daily.trades) == {A, B} and [line.kind for line in book.daily.blocked] == [BLOCKED]
    assert book.prices.rows["BBB UN"].last_close == Decimal("50.0")


def test_order_sheet_reads_like_the_daily_order_sheet(tmp_path: Path) -> None:
    lines = [*ORDER_LINES, {**ORDER_LINES[0], "TDCC": "037199990009", "Strike (%)": "八十", "KO Type": "weekly"}]
    book = read_backup(write_backup(tmp_path / "b.xlsx", order_lines=lines))
    alone = write_sheet(tmp_path / "o.xlsx", lines)

    assert book.orders == read_sheet(alone)
    rows = book.order_rows(PREFIXES, CONFIG.calendar)
    expected = collect_orders(" ".join(book.orders), alone, PREFIXES, CONFIG.calendar)
    assert [row.tdcc for row in rows] == [A, B, "037199990009"]
    for got, want in zip(rows, expected, strict=True):
        for name in (f.name for f in dataclasses.fields(want)):
            if name != "source":
                assert getattr(got, name) == getattr(want, name), (got.tdcc, name)
        assert got.source == book.path
    assert rows[1].values["期初價格"] == "開盤價" and rows[1].values["Strike date"] == dt.date(2026, 10, 16)
    assert set(rows[2].notes) == {"Strike (%)", "KO Type"}  # 格子讀不懂記在那一檔，其他檔照讀


def test_every_sheet_returns_typed_values(tmp_path: Path) -> None:
    book = read_backup(write_backup(tmp_path / "b.xlsx"))

    assert book.sheets == {sheet: sheet for sheet in SHEET_NAMES}
    assert book.prices.price_date == dt.date(2026, 10, 16)
    assert (book.opens.price_date, book.opens.opens) == (
        OPEN_DATE.date(),
        {"1111 JT": Decimal("1234.5"), "2222 JT": Decimal(987)},
    )
    assert book.mailbox.people == (
        Person("Amy", "amy@example.com", "北區", False),
        Person("Bob", "bob@example.com", None, True),
    )
    assert book.mailbox.match("bobby") == book.mailbox.match("B. Lin") == book.mailbox.people[1]
    assert [(e.issuer, e.role, e.name) for e in book.ratings.entities] == [
        ("XBANK", "發行機構", "虛構銀行"),
        ("XBANK", "保證機構", "虛構控股"),
    ]
    issuer = book.ratings.on("XBANK", "發行機構", dt.date(2026, 10, 15))
    assert issuer is not None and (issuer.effective_date, issuer.by_agency()) == (
        INITIAL,
        {"標準普爾": "A+", "穆迪": "A1", "惠譽": "A"},
    )
    assert book.problems == ()


def test_loading_does_not_pull_in_psycopg() -> None:
    """備援檔只讀檔（ADR 0035）：新的 Python 只 import `backup_book`，不會載入 psycopg。"""
    probe = "import sys, sp_workflow.backup_book; print('psycopg' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)

    assert result.stdout.strip() == "False"


# ---------------------------------------------------------------- 日股開盤


def test_opening_price_problems_skip_only_that_row(tmp_path: Path) -> None:
    opens = [
        open_line("1111 JT", 100),
        open_line("1111 JT", 100.0),  # 同一個值的重複列算一筆
        open_line("2222 JT", 200),
        open_line("2222 JT", 201),  # 值不同：衝突，不能用
        open_line("3333 JT", "暫停"),
        open_line("4444 JT", None),
        open_line("5555 JT", day="昨天"),
        open_line(None, 1),  # 代碼空白的列略過
        open_line("6666 JT", "1,500"),
    ]
    book = read_backup(write_backup(tmp_path / "b.xlsx", opens=opens))

    assert book.opens.opens == {"1111 JT": Decimal(100), "6666 JT": Decimal(1500)}
    assert book.opens.conflicts == ("2222 JT",)
    assert details(book, OPEN_SHEET) == [
        (5, "2222 JT：和第 4 列的開盤價不同，這個代碼的開盤價不能用"),
        (6, "3333 JT：開盤價「暫停」不是數字，這列不讀"),
        (7, "4444 JT：開盤價空白，這列不讀"),
        (8, "5555 JT：取價日「昨天」不是日期，這列不讀"),
    ]
    assert str(book.problems[0]) == f"「{OPEN_SHEET}」第 5 列：2222 JT：和第 4 列的開盤價不同，這個代碼的開盤價不能用"


def test_an_empty_opening_sheet_has_no_date(tmp_path: Path) -> None:
    book = read_backup(write_backup(tmp_path / "b.xlsx", opens=[]))

    assert (book.opens.price_date, book.opens.opens, book.problems) == (None, {}, ())


def test_opening_prices_from_two_days_stop_the_book(tmp_path: Path) -> None:
    opens = [open_line("1111 JT"), open_line("2222 JT", day=dt.datetime(2026, 10, 15))]

    with pytest.raises(
        BackupBookError, match=re.escape("「日股開盤(需要再貼)」的取價日不只一天：2026-10-15（第 3 列起）")
    ):
        read_backup(write_backup(tmp_path / "b.xlsx", opens=opens))


# ---------------------------------------------------------------- 信箱


def test_mailbox_row_problems_skip_only_that_row(tmp_path: Path) -> None:
    people = [
        person("Amy", aliases="amy chen\nA.C."),
        person("", "x@example.com"),
        person("Cara", ""),
        person("Dan", "dan@example"),
        person("Eve", "eve@example.com", cc="maybe"),
        person("amy", "amy2@example.com"),
        person("Fay", "fay@example.com", cc="Y", aliases="AMY CHEN, Fay L"),
        person("Gus", "gus@example.com", cc=True),
    ]
    book = read_backup(write_backup(tmp_path / "b.xlsx", people=people))

    assert [(p.name, p.fixed_cc) for p in book.mailbox.people] == [("Amy", False), ("Fay", True), ("Gus", True)]
    assert dict(book.mailbox.aliases) == {"amy chen": "Amy", "a.c.": "Amy", "fay l": "Fay"}
    assert details(book, MAILBOX_SHEET) == [
        (3, "請填名字。這列不讀"),
        (4, "請填信箱。這列不讀"),
        (5, "信箱「dan@example」格式不對（要像 name@example.com），這列不讀"),
        (6, "固定副本「maybe」看不懂（填「是」或空白），這列不讀"),
        (7, "名字「amy」在第 2 列已經有了（不分大小寫），這列不讀"),
        (8, "別名「AMY CHEN」在第 2 列（Amy）已經用過（不分大小寫），這個別名不讀"),
    ]


# ---------------------------------------------------------------- 評等


def test_rating_rows_are_normalized_with_history(tmp_path: Path) -> None:
    ratings = [
        rating(sp=" a－ ", moodys="baa1", fitch="-", day=INITIAL_LABEL),
        rating(sp="A", moodys=None, fitch="—", day=dt.datetime(2026, 9, 1)),
        rating(issuer="ABANK", name="甲銀行", sp=None, moodys="Aa2", fitch=None, day="2026/10/01"),
    ]
    book = read_backup(write_backup(tmp_path / "b.xlsx", ratings=ratings))

    assert [(r.issuer, r.effective_date, r.sp, r.moodys, r.fitch) for r in book.ratings.ratings] == [
        ("ABANK", dt.date(2026, 10, 1), None, "Aa2", None),
        ("XBANK", INITIAL, "A-", "Baa1", None),
        ("XBANK", dt.date(2026, 9, 1), "A", None, None),
    ]
    assert book.ratings.on("XBANK", "發行機構", dt.date(2026, 8, 31)).sp == "A-"
    assert book.ratings.on("XBANK", "發行機構", dt.date(2026, 9, 1)).sp == "A"
    assert book.problems == ()


def test_rating_row_problems_skip_only_that_row(tmp_path: Path) -> None:
    ratings = [
        rating(),
        rating(issuer="x1"),
        rating(role="受託機構"),
        rating(name=""),
        rating(sp="A++"),
        rating(sp=None, moodys=None, fitch=None),
        rating(day="上個月"),
        rating(sp="AA"),  # 同一個機構、同一個生效日
        rating(name="別的名字", day=dt.datetime(2026, 9, 1)),
        rating(day="-"),  # 「-」不是空白，不當最初
    ]
    book = read_backup(write_backup(tmp_path / "b.xlsx", ratings=ratings))

    assert [(r.effective_date, r.sp) for r in book.ratings.ratings] == [(INITIAL, "A+"), (dt.date(2026, 9, 1), "A+")]
    assert [e.name for e in book.ratings.entities] == ["虛構銀行"]
    assert details(book, RATING_SHEET) == [
        (3, "上手代碼請填英文字母（例：BARC、CITI）。這列不讀"),
        (4, "請選發行機構或保證機構。這列不讀"),
        (5, "請填機構名稱。這列不讀"),
        (6, "標準普爾評等「A++」格式不對（要像 AA-、A+、BBB+）。這列不讀"),
        (7, "三家評等機構至少要填一家。這列不讀"),
        (8, "生效日「上個月」不是日期（空白或「最初」是第一批評等）。這列不讀"),
        (9, "XBANK 發行機構生效日 最初 在第 2 列已經有了，這列不讀"),
        (10, "XBANK 發行機構的名稱和第 2 列不同，用第 2 列的「虛構銀行」"),
        (11, "生效日「-」不是日期（空白或「最初」是第一批評等）。這列不讀"),
    ]


# ---------------------------------------------------------------- 整份不讀


@pytest.mark.parametrize("sheet", list(SHEET_NAMES))
def test_a_missing_sheet_stops_the_book(tmp_path: Path, sheet: str) -> None:
    with pytest.raises(BackupBookError, match=re.escape(f"備援檔缺少分頁：{sheet}")):
        read_backup(write_backup(tmp_path / "b.xlsx", drop=[sheet]))


def test_every_missing_sheet_is_listed_at_once(tmp_path: Path) -> None:
    path = write_backup(tmp_path / "b.xlsx", drop=[MAILBOX_SHEET, RATING_SHEET, PRICE_SHEET])

    with pytest.raises(BackupBookError, match=re.escape("缺少分頁：BBG_DATA（或 BBG_Data）、信箱、評等，整份不讀")):
        read_backup(path)


@pytest.mark.parametrize(
    ("sheet", "headers", "message"),
    [
        (TRADE_SHEET, [h for h in TRADE_HEADERS if h != "FC2"], "「交易明細」的欄名和來源表不同"),
        (
            PRICE_SHEET,
            [*PRICE_HEADERS[:2], "收盤價", *PRICE_HEADERS[3:]],
            "「BBG_DATA」的欄名和範本不同，整份不匯入：D2",
        ),
        (ORDER_SHEET, [h for h in HEADERS if h != "KO Type"], "備援檔「起單建檔」的表頭少了：KO Type，整份不讀"),
        (ORDER_SHEET, [h for h in HEADERS if h != "TDCC"], "備援檔「起單建檔」前 5 列找不到表頭（TDCC），整份不讀"),
        (OPEN_SHEET, OPEN_HEADERS[1:], "「日股開盤(需要再貼)」的表頭不對，整份不讀：A1 應為「取價日」"),
        (MAILBOX_SHEET, ["名字", "Email"], "「信箱」的表頭不對，整份不讀：B1 應為「信箱」，實際是「Email」"),
        (RATING_SHEET, RATING_HEADERS[:-1], "「評等」的表頭不對，整份不讀：G1 應為「生效日」，實際是「空白」"),
    ],
)
def test_wrong_headers_stop_the_book_naming_the_sheet(tmp_path: Path, sheet: str, headers, message: str) -> None:
    path = write_backup(tmp_path / "b.xlsx", headers={sheet: headers})

    with pytest.raises(BackupBookError, match=re.escape(message)) as caught:
        read_backup(path)
    assert isinstance(caught.value, OperatorError)
    assert "請選每天的起單建檔" not in str(caught.value)  # 每天的起單建檔才有的提示，備援檔不印


def test_a_price_date_that_is_not_a_date_stops_the_book(tmp_path: Path) -> None:
    path = write_backup(tmp_path / "b.xlsx", price_date="今天", names={PRICE_SHEET: "BBG_Data"})

    with pytest.raises(BackupBookError, match=re.escape("「BBG_Data」的 C1 應為取價日（日期），實際是「今天」")):
        read_backup(path)


def test_a_file_that_is_not_excel_stops(tmp_path: Path) -> None:
    path = tmp_path / "b.xlsx"
    path.write_bytes(b"not excel")

    with pytest.raises(BackupBookError, match="打不開備援檔"):
        read_backup(path)


# ---------------------------------------------------------------- 分頁名稱與範本


def test_the_old_sheet_names_are_still_accepted(tmp_path: Path) -> None:
    """正式名稱是範本上的（BBG_DATA、日股開盤(需要再貼)）；#611 原本的名稱照樣讀，名稱前後空白不管。"""
    names = {PRICE_SHEET: "BBG_Data", OPEN_SHEET: "今日日股開盤", MAILBOX_SHEET: " 信箱 "}
    book = read_backup(write_backup(tmp_path / "b.xlsx", names=names))

    assert (PRICE_SHEET, OPEN_SHEET) == ("BBG_DATA", "日股開盤(需要再貼)")
    assert book.sheets[PRICE_SHEET] == "BBG_Data"
    assert book.sheets[OPEN_SHEET] == "今日日股開盤"
    assert book.sheets[MAILBOX_SHEET] == " 信箱 "
    assert book.opens.opens["1111 JT"] == Decimal("1234.5")


def test_two_names_for_one_sheet_stop_the_book(tmp_path: Path) -> None:
    path = write_backup(tmp_path / "b.xlsx")
    wb = openpyxl.load_workbook(path)
    wb.create_sheet("日股開盤（需要再貼）")
    wb.save(path)

    with pytest.raises(
        BackupBookError,
        match=re.escape("有 2 個分頁都是日股開盤(需要再貼)：「日股開盤(需要再貼)」、「日股開盤（需要再貼）」"),
    ):
        read_backup(path)


def test_the_template_has_every_sheet_and_reads_once_filled(tmp_path: Path) -> None:
    path = write_template(tmp_path / "t.xlsx")
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["交易明細", "起單建檔", "BBG_DATA", "日股開盤(需要再貼)", "信箱", "評等"]
    assert {ws.title: ws.sheet_state for ws in wb.worksheets} == {
        name: "hidden" if name in HIDDEN_SHEETS else "visible" for name in wb.sheetnames
    }
    assert [c.value for c in wb[MAILBOX_SHEET][1]] == list(MAILBOX_HEADERS)
    order_header = [c.value for c in wb[ORDER_SHEET][2]][1:]  # 第 2 列、從 B 欄開始
    assert order_header == list(ORDER_SHEET_HEADERS) and "UF (%)" in order_header
    assert wb[PRICE_SHEET].max_row == 2  # 只有表頭，沒有任何資料
    wb[PRICE_SHEET]["C1"] = dt.datetime(2026, 10, 16)
    for column, value in enumerate(["AAA UW", "虛構公司", 1, 2, 3, 4, 5], 2):
        wb[PRICE_SHEET].cell(4, column, value)  # 第 4 列起每列一檔
    wb.save(path)

    book = read_backup(path)

    assert (book.daily.trades, book.orders, book.opens.price_date, book.mailbox.people, book.ratings.ratings) == (
        {},
        {},
        None,
        (),
        (),
    )
    assert list(book.prices.rows) == ["AAA UW"]


@pytest.mark.parametrize("hidden", [HIDDEN_SHEETS, ()], ids=["hidden", "visible"])
def test_hidden_mailbox_and_rating_sheets_are_read(tmp_path: Path, hidden) -> None:
    """信箱、評等在範本裡隱藏（使用者 2026-12-01 定案）；隱藏或不隱藏讀出來都一樣。"""
    path = write_backup(tmp_path / "b.xlsx", hidden=hidden)
    states = {ws.title: ws.sheet_state for ws in openpyxl.load_workbook(path).worksheets}
    assert [states[name] for name in HIDDEN_SHEETS] == ["hidden" if hidden else "visible"] * 2

    book = read_backup(path)

    assert [p.name for p in book.mailbox.people] == ["Amy", "Bob"]
    assert [(r.issuer, r.role) for r in book.ratings.ratings] == [("XBANK", "發行機構"), ("XBANK", "保證機構")]
    assert book.problems == ()

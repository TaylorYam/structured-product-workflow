"""每日價格檔（#682、ADR 0035）：依日期找檔、讀欄、不能用時的原因。只用程式現建的合成價格檔，資料全部虛構。"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from price_synth import HEADERS, SECTIONS, line, write_prices
from sp_workflow.file_tools import sha256_file
from sp_workflow.price_files import (
    LAST_CLOSE,
    LAST_OPEN,
    TODAY_OPEN,
    VOLATILITY,
    PriceFolder,
    Unusable,
    file_name,
    read_price_file,
)

STRIKE = dt.date(2026, 12, 10)  # 星期四
NEXT = dt.date(2026, 12, 11)
MONDAY = dt.date(2026, 12, 14)


def reason(value: object) -> str:
    assert isinstance(value, Unusable), value
    return str(value)


# ---------- 找哪一份 ----------


def test_the_close_file_is_the_first_one_after_the_strike_date(tmp_path: Path) -> None:
    write_prices(tmp_path, STRIKE, [line("AAPL UW", 1, last=dt.date(2026, 12, 9))])
    write_prices(tmp_path, NEXT, [line("AAPL UW", 2, last=STRIKE)])
    write_prices(tmp_path, MONDAY, [line("AAPL UW", 3, last=NEXT)])

    found = PriceFolder(tmp_path).file_after(STRIKE)

    assert found.name == "20261211.xlsx"
    assert found.value("AAPL UW", LAST_CLOSE, on=STRIKE) == Decimal(2)


def test_a_missing_next_file_looks_further(tmp_path: Path) -> None:
    """12/11 的檔不存在、12/14 存在：取 12/14 那份（那一列的昨日價格日期還是要等於 Strike date）。"""
    write_prices(tmp_path, MONDAY, [line("AAPL UW", 3, last=STRIKE), line("MSFT UW", 4, last=NEXT)])

    found = PriceFolder(tmp_path).file_after(STRIKE)

    assert found.name == "20261214.xlsx"
    assert found.value("AAPL UW", LAST_CLOSE, on=STRIKE) == Decimal(3)
    assert reason(found.value("MSFT UW", LAST_CLOSE, on=STRIKE)) == "昨日價格日期是 2026-12-11，不是 2026-12-10"


def test_a_missing_file_names_the_file_and_folder(tmp_path: Path) -> None:
    write_prices(tmp_path, STRIKE, [line("AAPL UW", last=dt.date(2026, 12, 9))])
    folder = PriceFolder(tmp_path)

    assert folder.file_after(STRIKE) == f"找不到 20261211.xlsx，也沒有更晚的價格檔（價格檔資料夾：{tmp_path}）"
    assert folder.file_on(NEXT) == f"找不到 20261211.xlsx（價格檔資料夾：{tmp_path}）"
    assert folder.file_on(STRIKE).name == "20261210.xlsx"


def test_an_unreachable_folder_says_so(tmp_path: Path) -> None:
    gone = tmp_path / "沒有這個資料夾"

    found = PriceFolder(gone).file_on(STRIKE)

    assert found.startswith("找不到 20261210.xlsx（價格檔資料夾找不到或打不開，可能是公槽沒連上：")
    assert PriceFolder(None).file_after(STRIKE) == "找不到 20261211.xlsx（還沒選價格檔資料夾）"


def test_only_dated_xlsx_names_count(tmp_path: Path) -> None:
    write_prices(tmp_path, MONDAY, [line("AAPL UW", last=STRIKE)])
    (tmp_path / "~$20261211.xlsx").write_bytes(b"lock")  # Excel 開著時的暫存檔
    (tmp_path / "20261311.xlsx").write_bytes(b"bad date")
    (tmp_path / "20261211.csv").write_text("x", encoding="utf-8")
    (tmp_path / "20261212.xlsx").mkdir()  # 資料夾不算

    assert PriceFolder(tmp_path).file_after(STRIKE).name == "20261214.xlsx"


def test_each_file_is_read_once_and_used_files_are_recorded(tmp_path: Path) -> None:
    on = write_prices(tmp_path, STRIKE, [line("AAPL UW", last=dt.date(2026, 12, 9))])
    after = write_prices(tmp_path, NEXT, [line("AAPL UW", last=STRIKE)])
    folder = PriceFolder(tmp_path)

    assert folder.file_on(STRIKE) is folder.file_on(STRIKE)
    folder.file_after(STRIKE)

    assert folder.used == ((on, sha256_file(on)), (after, sha256_file(after)))
    assert file_name(STRIKE) == on.name


# ---------- 讀欄 ----------


def test_columns_are_found_by_header_and_section_rows_are_skipped(tmp_path: Path) -> None:
    shuffled = (HEADERS[-1], *HEADERS[:-1])  # 欄的位置不拘
    lines = [line("7203 JT", 2500, last=dt.date(2026, 12, 9), today=STRIKE, today_open=2510, vol="28.5")]
    path = write_prices(tmp_path, STRIKE, [(row[-1], *row[:-1]) for row in lines], headers=shuffled)

    found = read_price_file(path)

    assert found.value("7203 JT", TODAY_OPEN, on=STRIKE) == Decimal(2510)
    assert found.value("7203 JT", VOLATILITY) == Decimal("28.5")
    assert found.value("7203 JT", LAST_OPEN, on=dt.date(2026, 12, 9)) == Decimal("99.25")
    assert set(found.lines) == {"7203 JT"}


def test_section_title_rows_are_not_codes(tmp_path: Path) -> None:
    """區段標題列只有第一格（BBG Code 欄）有字：略過，不是一檔。"""
    found = read_price_file(write_prices(tmp_path, NEXT, [line("A UN", last=STRIKE), line("B UN", last=STRIKE)]))

    assert set(found.lines) == {"A UN", "B UN"}
    for title in SECTIONS:
        assert reason(found.value(title, LAST_CLOSE)) == "那一列只有代碼、其他欄都空白"


@pytest.mark.parametrize(
    ("lines", "column", "expected"),
    [
        ([line("AAPL UW", last=STRIKE)], LAST_CLOSE, Decimal("100.5")),
        ([], LAST_CLOSE, "沒有這個代碼"),
        ([line("AAPL UW", last=dt.date(2022, 3, 1))], LAST_CLOSE, "昨日價格日期是 2022-03-01，不是 2026-12-10"),
        ([line("AAPL UW", last=None)], LAST_CLOSE, "昨日價格日期空白"),
        ([line("AAPL UW", last="上週")], LAST_CLOSE, "昨日價格日期「上週」不是日期"),
        ([line("AAPL UW", None, last=STRIKE)], LAST_CLOSE, "昨日收盤價空白"),
        ([line("AAPL UW", "#N/A N/A", last=STRIKE)], LAST_CLOSE, "昨日收盤價「#N/A N/A」不是數字"),
        ([line("AAPL UW", 7, last=STRIKE), line("AAPL UW", 7.0, last=STRIKE)], LAST_CLOSE, Decimal(7)),
        (
            [line("AAPL UW", 7, last=STRIKE), line("AAPL UW", 8, last=STRIKE)],
            LAST_CLOSE,
            "有 2 列、昨日價格日期或昨日收盤價不同",
        ),
        ([line("0700 HK", last=STRIKE)], TODAY_OPEN, "今日價格日期空白"),  # 港股沒有今日開盤價
    ],
)
def test_value_or_a_reason(tmp_path: Path, lines, column: str, expected) -> None:
    found = read_price_file(write_prices(tmp_path, NEXT, lines))
    code = lines[0][0] if lines else "AAPL UW"

    got = found.value(code, column, on=STRIKE)

    assert (got if isinstance(got, Decimal) else str(got)) == expected


def test_a_conflict_is_marked(tmp_path: Path) -> None:
    found = read_price_file(
        write_prices(tmp_path, NEXT, [line("A UN", last=STRIKE, vol=1), line("A UN", last=STRIKE, vol=2)])
    )

    got = found.value("A UN", VOLATILITY)

    assert isinstance(got, Unusable) and got.conflict and str(got) == "有 2 列、200日波動率不同"
    assert found.value("A UN", LAST_CLOSE, on=STRIKE) == Decimal("100.5")  # 其他欄相同就照用


def test_a_file_with_missing_headers_is_unusable(tmp_path: Path) -> None:
    path = write_prices(tmp_path, NEXT, [line("A UN", last=STRIKE)], headers=[h for h in HEADERS if h != "昨日收盤價"])

    found = PriceFolder(tmp_path).file_on(NEXT)

    assert found == "20261211.xlsx 第 1 列的表頭缺「昨日收盤價」，這份價格檔不能用"
    with pytest.raises(ValueError, match="表頭缺"):
        read_price_file(path)


def test_a_broken_file_is_unusable_naming_only_the_file(tmp_path: Path) -> None:
    (tmp_path / "20261211.xlsx").write_bytes(b"not excel")

    found = PriceFolder(tmp_path).file_on(NEXT)

    assert found.startswith("打不開 20261211.xlsx（") and str(tmp_path) not in found


def test_the_first_sheet_is_read_whatever_its_name(tmp_path: Path) -> None:
    path = write_prices(tmp_path, NEXT, [line("A UN", last=STRIKE)])
    wb = openpyxl.load_workbook(path)
    wb.active.title = "Sheet1"
    wb.create_sheet("別的分頁").append(["BBG Code"])
    wb.save(path)

    assert read_price_file(path).value("A UN", LAST_CLOSE, on=STRIKE) == Decimal("100.5")


def test_loading_does_not_pull_in_psycopg() -> None:
    probe = "import sys, sp_workflow.price_files; print('psycopg' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)

    assert result.stdout.strip() == "False"

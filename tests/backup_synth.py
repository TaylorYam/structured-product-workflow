"""備援檔（#613）的虛構資料：用程式現建的小型備援檔，版面同 `backup_book` 認的位置。資料全部虛構。

交易明細、BBG_DATA 照 `db_synth.write_daily` 的版面，起單建檔照 `order_synth.write_sheet` 的版面，
同一份資料也能寫成單獨的每日更新與起單建檔，比對兩邊讀出來的值。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path

import openpyxl

from db_synth import PRICE_DATE, price, trade
from order_synth import HEADERS as ORDER_HEADERS
from order_synth import A, B, sheet_line
from sp_workflow.backup_book import (
    HIDDEN_SHEETS,
    MAILBOX_HEADERS,
    MAILBOX_SHEET,
    OPEN_HEADERS,
    OPEN_SHEET,
    ORDER_SHEET,
    PRICE_SHEET,
    RATING_HEADERS,
    RATING_SHEET,
    TRADE_SHEET,
)
from sp_workflow.daily_import import PRICE_HEADERS, TRADE_HEADERS

OPEN_DATE = dt.datetime(2026, 10, 16)  # 虛構的開盤那一天


def open_line(code: str, open_: object = 1234.5, *, day: object = OPEN_DATE) -> tuple:
    """日股開盤的一列（同範例：收盤價、波動率、市值空白，幣別 JPY）。"""
    return (day, code, "虛構公司", None, open_, None, None, "JPY", None)


def person(name: str = "Amy", email: str = "amy@example.com", unit: str | None = "北區", cc=None, aliases=None):
    return (name, email, unit, cc, aliases)


def rating(issuer="XBANK", role="發行機構", name="虛構銀行", sp="A+", moodys="A1", fitch="A", day=None):
    return (issuer, role, name, sp, moodys, fitch, day)


TRADES = [trade(A, "Amy", "北區", 1), trade(B, "Bob", "南區", 2, fc2="Amy")]
PRICES = [price("AAA UW"), price("BBB UN", 50.0)]
ORDER_LINES = [
    sheet_line(A),
    sheet_line(B, {"Currency": "JPY", "BBG Code 1": "1111 JT", "BBG Code 2": None, "期初價格": "明日開盤價"}),
]
OPENS = [open_line("1111 JT"), open_line("2222 JT", 987)]
PEOPLE = [person(), person("Bob", "bob@example.com", None, "是", "Bobby、B. Lin")]
RATINGS = [rating(), rating(role="保證機構", name="虛構控股", sp="A", moodys=None, fitch=None)]


def write_backup(
    path: Path,
    *,
    trades: Sequence[Mapping] = TRADES,
    prices: Sequence[tuple] = PRICES,
    price_date: object = PRICE_DATE,
    order_lines: Sequence[Mapping[str, object]] = ORDER_LINES,
    opens: Sequence[tuple] = OPENS,
    people: Sequence[tuple] = PEOPLE,
    ratings: Sequence[tuple] = RATINGS,
    names: Mapping[str, str] | None = None,
    drop: Sequence[str] = (),
    headers: Mapping[str, Sequence[str]] | None = None,
    hidden: Sequence[str] = HIDDEN_SHEETS,
) -> Path:
    """寫一份虛構的備援檔，分頁用正式名稱、`hidden` 的分頁隱藏（預設同範本：信箱、評等）。
    `names` 換分頁名稱、`drop` 拿掉分頁、`headers` 換某一頁的表頭（鍵都是分頁）。"""
    names = dict(names or {})
    headers = dict(headers or {})
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def sheet(key: str):
        return None if key in drop else wb.create_sheet(names.get(key, key))

    if (ws := sheet(TRADE_SHEET)) is not None:
        trade_headers = headers.get(TRADE_SHEET, TRADE_HEADERS)
        ws.append(list(trade_headers))
        for row in trades:
            ws.append([row.get(h) for h in trade_headers])
    if (ws := sheet(ORDER_SHEET)) is not None:
        order_headers = headers.get(ORDER_SHEET, ORDER_HEADERS)
        keys = [h.strip() for h in order_headers]
        for i, header in enumerate(order_headers, 2):
            ws.cell(2, i, header)
        for r, line in enumerate(order_lines, 3):
            ws.cell(r, 2, f'=IF(ISBLANK(C{r}),"",ROW()-2)')
            for key, value in line.items():
                if key in keys:
                    ws.cell(r, 2 + keys.index(key), value)
    if (ws := sheet(PRICE_SHEET)) is not None:
        ws.append([None, "=TODAY()", price_date])
        ws.append([None, *headers.get(PRICE_SHEET, PRICE_HEADERS)])
        ws.append([])
        for row in prices:
            ws.append([None, *row])
    for key, default, rows in (
        (OPEN_SHEET, OPEN_HEADERS, opens),
        (MAILBOX_SHEET, MAILBOX_HEADERS, people),
        (RATING_SHEET, RATING_HEADERS, ratings),
    ):
        if (ws := sheet(key)) is not None:
            ws.append(list(headers.get(key, default)))
            for row in rows:
                ws.append(list(row))
    for key in hidden:
        if key not in drop:
            wb[names.get(key, key)].sheet_state = "hidden"
    wb.save(path)
    return path

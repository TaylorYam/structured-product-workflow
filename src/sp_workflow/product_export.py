"""匯出商品總表（#291，`export_summary`）：資料庫所有商品照新商品總表的欄位寫成一份給人看的 Excel，見該函式說明；
後面接在庫部位的分析分頁（#293，`summary_analysis`）。原本把 `workflow.product` 整張匯出的「匯出商品條件…」（#122）已拿掉（#558）。
讀資料庫在 `export_summary`；讀到的 `product_store.Stored` 與交易列排成活頁簿在 `summary_book`，不連資料庫（#721）。

只讀資料庫，不改任何資料。先寫到同一個資料夾的暫存檔，寫好才換成選的檔名，寫不進去時丟 `file_tools.FileWriteError`、
不留半個檔、原本的同名檔不動。傳入的 `conn` 由 `database.connect` 建立，資料表版本已確認（#200），這裡不再檢查。
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from fcn_checker.fields import PRICE_COLUMNS
from sp_workflow.daily_import import FC_LABEL_SQL
from sp_workflow.file_tools import MAX_WIDTH, excel_value, save_export, table_book, text_cell
from sp_workflow.product_store import Stored, read_many
from sp_workflow.summary_analysis import add_analysis_sheets, enable_spill, summary_table

if TYPE_CHECKING:
    import psycopg


@dataclass(frozen=True)
class ExportReceipt:
    path: Path
    count: int  # 匯出幾檔


@contextmanager
def _snapshot(conn: psycopg.Connection) -> Iterator[None]:
    """一個 REPEATABLE READ 的 transaction：裡面每個 SELECT 看同一個時間點（預設的 READ COMMITTED 每句各看各的）。"""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield


# ---------- 商品總表（#291） ----------

SUMMARY_TITLE = "商品總表"
DASH = "-"  # 資料庫沒有的值，照舊庫存總表寫 -
MIN_TRADE_GROUPS = 2  # 範本的分公司／FC／金額組數
CJK_FONT = "微軟正黑體"
LATIN_FONT = "Calibri"
HEADER_SIZE = 10  # 範本表頭的字級
HEADER_FILLS = (
    ("存續狀態", "F8CBAD"),  # 存續：橙
    ("Product", "C5E0B4"),  # 基本：綠
    ("交易日", "FFE699"),  # 日期：金
    ("期初定價", "BDD7EE"),  # 條件：藍
    ("UL_1", "DBDBDB"),  # 標的：灰
    ("分公司_1", "F8CBAD"),  # 承作（含多出來的組）：橙
)  # 表頭區塊的第一欄 → 底色：範本用 Office 佈景主題色「較淺 40%」，這裡寫成顏色值，不靠檔案的佈景主題
_CJK = re.compile(r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")
_CENTER = Alignment(horizontal="center", vertical="center")
PRODUCT_FIELDS = {
    "Product": "product", "發行機構": "issuer", "TDCC Code": "tdcc", "ISIN Code": "isin",
    "單位面額": "denomination", "承作幣別": "currency", "交易日": "trade_date", "期初定價日": "strike_date", "發行日": "issue_date",
    "最終比價日": "final_valuation_date", "到期日": "maturity_date", "期初定價": "initial_pricing",
    "KO(%)": "ko_pct", "KO(Freq)": "ko_freq", "KO(memo)": "ko_memory", "K(%)": "strike_pct", "KI(%)": "ki_pct",
    "KI(Freq)": "ki_freq", "UF": "upfront_pct", "Coupon p.a. (%)": "coupon_pct", "配息門檻(%)": "coupon_barrier_pct",
    "參與率(%)": "participation_pct", "天期(月)": "tenor_months", "KO降幅(%)": "ko_step_pct",
    "Non-Call(月)": "non_call_months",
}  # fmt: skip  # 總表欄名 → workflow.product 的欄，照欄名取值
# 價格的鍵（`fcn_checker.fields`）→ 總表欄名 UL_n_<名稱> 的後半；表頭文字是總表自己的版面（#360），不跟參考條件表
UL_FIELDS = {"initial": "進場價", "strike": "執行價", "ki": "下限價", "ko": "KO價"}
_UNDERLYINGS = tuple(f"underlying_{n}" for n in range(1, 6))
SUMMARY_COLUMNS = (
    "存續狀態", "事件發生日", "事件標的",
    "Product", "發行機構", "TDCC Code", "ISIN Code", "單位面額", "承作幣別", "承作總額", "私銀註記", "新加坡註記",
    "交易日", "期初定價日", "發行日", *(f"比價日_{i}" for i in range(1, 13)), "最終比價日", "到期日",
    "期初定價", "KO(%)", "KO(Freq)", "KO(memo)", "K(%)", "KI(%)", "KI(Freq)", "UF", "Coupon p.a. (%)", "配息門檻(%)",
    "參與率(%)", "天期(月)", "Non-Call(月)", "Lookback 期間", "KO降幅(%)",
    *(name for n in range(1, 6) for name in (f"UL_{n}", *(f"UL_{n}_{field}" for field in UL_FIELDS.values()))),
)  # fmt: skip
FROZEN = f"{get_column_letter(SUMMARY_COLUMNS.index('TDCC Code') + 2)}2"  # 凍結表頭與 TDCC 以左的欄


def summary_name(now: dt.datetime | None = None) -> str:
    """商品總表存檔視窗預設的檔名。"""
    return f"商品總表_{now or dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"


def trade_columns(groups: int) -> tuple[str, ...]:
    """交易明細的欄：一筆交易列一組分公司、FC、金額。"""
    return tuple(name for n in range(1, groups + 1) for name in (f"分公司_{n}", f"FC_{n}", f"金額_{n}"))


def export_summary(conn: psycopg.Connection, path: Path) -> ExportReceipt:
    """商品總表（#291）：所有商品一檔一列、依 TDCC 排序，欄位照新商品總表；只讀資料庫。

    存續是最新一筆還有效的事件（沒有是在庫）；承作總額是交易明細加總，交易列照順序往右排成分公司／FC／金額
    （有 FC2 時 FC 寫「FC1／FC2」、金額不拆，#420），組數是交易最多那一檔的筆數（至少 `MIN_TRADE_GROUPS`）。
    新加坡註記照交易明細的新加坡欄（#420）：有一列 Y 就是 Y、有值但都不是 Y 是 N。
    參與率（#463）只有 BEN 有；Lookback 期間（#463）是 lookback 商品的回顧期間「交易日~回顧結束日」
    （`_lookback_period`；沒有交易日寫 -，比價這時也待確認、算不出回顧期間）。
    資料庫沒有的值（含私銀註記、沒有新加坡欄的舊資料、BEN 以外商品的參與率、沒有回顧結束日的 Lookback 期間，
    DACN、BEN 以外商品的配息門檻，#367、#406；BEN 預設沒有 KO 的 KO(%)、KO價；KO% 固定的商品的 KO降幅，#537）寫 `-`。
    KO降幅（#537、ADR 0033）接在 Lookback 期間後面：Stepdown、Snowball 的 KO% 每期降幾個百分點，KO(%)、KO價是第 1 期。
    總表是 Excel 表格，後面接用公式從總表即時計算的在庫部位分析分頁（#293）。
    """
    with _snapshot(conn):  # 商品（含比價日、價格，`product_store.read_many`，#438）、事件、交易列讀同一個時間點
        found = read_many(conn, state=True)
        trades: dict[str, list[tuple[str, str, Decimal]]] = {}
        singapore: dict[str, str] = {}  # 新加坡註記（#420）：有一列 Y 就是 Y，有值但都不是 Y 是 N；沒有值的不放（寫 -）
        for tdcc, branch, fc, amount, mark in conn.execute(
            f"SELECT tdcc, branch, {FC_LABEL_SQL}, amount, upper(trim(singapore)) FROM workflow.trade_row"
            " ORDER BY tdcc, row_seq"
        ):
            trades.setdefault(tdcc, []).append((branch, fc, amount))
            if mark:
                singapore[tdcc] = "Y" if "Y" in (mark, singapore.get(tdcc)) else "N"
    book = summary_book(list(found.values()), trades, singapore)
    save_export(book, path, finish=enable_spill)
    return ExportReceipt(path, len(found))


def summary_book(
    products: Sequence[Stored],
    trades: Mapping[str, Sequence[tuple[str, str, Decimal]]],
    singapore: Mapping[str, str],
) -> openpyxl.Workbook:
    """商品總表的活頁簿（不連資料庫，`export_summary` 讀好再交給這裡）：`products` 照順序一檔一列（要 `state=True`
    讀的存續狀態），`trades` 是 TDCC → 交易列（分公司, FC, 金額），`singapore` 是 TDCC → 新加坡註記（沒有的寫 -）。"""
    groups = max([MIN_TRADE_GROUPS, *(len(trades.get(s.tdcc, ())) for s in products)])
    columns = (*SUMMARY_COLUMNS, *trade_columns(groups))
    rows = [
        _summary_cells(s, trades.get(s.tdcc, ())) | ({"新加坡註記": singapore[s.tdcc]} if s.tdcc in singapore else {})
        for s in products
    ]
    book = _styled_table(columns, [[cells.get(column) for column in columns] for cells in rows])
    add_analysis_sheets(book, groups)
    return book


def _summary_cells(stored: Stored, trades: Sequence[tuple[str, str, Decimal]]) -> dict[str, object]:
    """一檔的總表格子（總表欄名 → 值）；沒放的欄寫 `-`。"""
    product = {**stored.columns, "tdcc": stored.tdcc, "isin": stored.isin}
    lifecycle = stored.current_lifecycle()
    event = lifecycle.latest
    cells: dict[str, object] = {name: product[field] for name, field in PRODUCT_FIELDS.items()}
    cells.update(
        {"存續狀態": lifecycle.status, "事件發生日": event and event.event_date, "事件標的": event and event.underlying}
    )
    # 回顧期間從交易日起（ADR 0029，比價也這樣算，`observation`）
    cells["Lookback 期間"] = _lookback_period(product["trade_date"], product["lookback_end_date"])
    cells.update({f"比價日_{slot}": value for slot, value in (stored.autocall or {}).items()})
    for seq, field in enumerate(_UNDERLYINGS, start=1):
        if product[field]:
            cells[f"UL_{seq}"] = product[field]
            price = stored.price(seq)
            if price is not None:
                cells.update({f"UL_{seq}_{UL_FIELDS[key]}": getattr(price, key) for key in PRICE_COLUMNS})
    if trades:
        cells["承作總額"] = sum(amount for _, _, amount in trades)
    for n, (branch, fc, amount) in enumerate(trades, start=1):
        cells.update({f"分公司_{n}": branch, f"FC_{n}": fc, f"金額_{n}": amount})
    return cells


def _lookback_period(start: dt.date | None, end: dt.date | None) -> str | None:
    """回顧期間的文字「yyyy/m/d~yyyy/m/d」（同總表日期欄的寫法；用半形 ~，不和代表沒有值的 - 混淆）；
    沒有回顧結束日（不是 lookback）或沒有交易日時 None（寫 -）。"""
    if start is None or end is None:
        return None
    return f"{_slash_date(start)}~{_slash_date(end)}"


def _slash_date(day: dt.date) -> str:
    return f"{day.year}/{day.month}/{day.day}"


def _styled_table(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> openpyxl.Workbook:
    """總表一張工作表：寫值、欄寬、表頭底色與字型、凍結窗格與 Excel 表格（分析分頁由 `summary_book` 再加）。"""
    values = [[DASH if value is None else excel_value(value) for value in row] for row in rows]
    widths = [_width(name) for name in columns]
    for row in values:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], _width(value))
    book = table_book(
        SUMMARY_TITLE,
        columns,
        values,
        widths=[min(width + 2, MAX_WIDTH) for width in widths],
        style=_summary_cell,
    )
    sheet = book.active
    starts = dict(HEADER_FILLS)
    fill = PatternFill()
    for cell in sheet[1]:  # 表頭照範本：依區塊上底色、10 號字
        if cell.value in starts:
            fill = PatternFill(fill_type="solid", fgColor=starts[cell.value])
        cell.fill = fill
        _font_and_alignment(cell, size=HEADER_SIZE)
    sheet.freeze_panes = FROZEN
    summary_table(sheet, len(columns), len(values))  # 表格自帶篩選按鈕，分析分頁的公式也參照它（#293）
    return book


def _summary_cell(cell: Cell) -> None:
    text_cell(cell)
    if isinstance(cell.value, dt.date):
        cell.number_format = "yyyy/m/d"
    _font_and_alignment(cell)


def _font_and_alignment(cell: Cell, size: float | None = None) -> None:
    """全部置中；有中文字的格子用微軟正黑體，其他（英文、數字、日期、-）用 Calibri。表頭的粗體保留。"""
    cjk = isinstance(cell.value, str) and _CJK.search(cell.value)
    cell.font = Font(name=CJK_FONT if cjk else LATIN_FONT, bold=cell.font.b, size=size)
    cell.alignment = _CENTER


def _width(value: object) -> int:
    """欄寬：中文字算兩格，日期照 yyyy/mm/dd 的長度。"""
    if isinstance(value, dt.date):
        return 10
    text = str(value)
    return len(text) + len(_CJK.findall(text))

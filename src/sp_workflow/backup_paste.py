"""備援核對貼上的交易明細與起單建檔（#683、#704、ADR 0035、路線圖 #611）：不連資料庫、不 import `psycopg`。

作業人員在備援視窗準備頁的兩個固定表頭表格（`TRADE_LAYOUT`、`ORDER_LAYOUT`），從交易清單、起單建檔的 Excel 複製
資料列（不含表頭）貼上（`pasted_rows`）；按「開始準備」時交叉比對出這批的 TDCC（`prepare_list`）、照現行準備，兩份
補上表頭（`layout_text`）存成新批次資料夾裡的兩份文字檔（`prepare_pasted`；`TRADE_FILE`、`ORDER_FILE`，UTF-8），
核對、寄信草稿、回填通用與 `fcn-batch --backup` 都讀這兩份。

- 貼上時優先讀 Excel 放在剪貼簿的「XML Spreadsheet」格式（`clipboard_xml`，只在 Windows）：裡面是格子實際存的值，
  `xml_text` 把它轉成同樣 tab 分隔的文字（數字取 Excel 的 15 位有效數字、不四捨五入成畫面顯示的位數，#704；
  日期寫成 `2026/12/10`；會被看成數字或日期的
  文字格子前面加 `'`，同 Excel 的寫法）。剪貼簿沒有這個格式時（例如從記事本貼）才用純文字，那是畫面顯示的樣子，
  顯示的位數比格子少時（例：格子 97.1234 顯示 97.12）讀到的是四捨五入後的值；視窗會提示（督導 2026-12-12 定案）。
- 貼上的文字是 tab 分隔（含引號的格子照 Excel 的寫法：`"…"`、`""` 是一個引號）。`excel_value` 把每一格的字換回
  Excel 格子的值，讀出來才和直接讀 Excel 格子一樣（#571 的教訓）：`2026/12/10`（也收 `2026-12-10`，可帶時間）是
  日期時間；`3,000,000`、`97.1234`、會計格式的 `(1,000.00)` 是數字（整數是 int、有小數是 float，同 openpyxl 讀格子）；
  `85%`、`1.59%` 是除以 100 的數字；空白是 None；`'` 開頭的是後面那段文字。只有數字、開頭是 0 或 12 位以上的
  （TDCC 這類代號）照字留著：Excel 的數字不會那樣顯示，只能是文字格子。其他字照原樣（讀取端自己去頭尾空白、
  把 `-` 當空白）。
- 讀法和以前備援檔那兩頁、單獨的每日更新與起單建檔是同一個讀取端，規則一字不改：交易明細用
  `daily_import.read_daily_sheets`（新舊版面、取消列、FC1／FC2；表頭在前 2 列），起單建檔用 `order_terms.sheet_rows`
  （表頭在前 5 列、欄名不分大小寫不看位置）。列號是存下來那份的第幾列（第 1 列是表頭）。
- 整份不能用時丟 `PasteError`（`OperatorError`），訊息寫出是哪一份、怎麼改：空白、只有表頭、少了表頭（第一列看起來
  是資料）、貼錯（交易明細給成起單建檔或反過來）、表頭不對或少欄。個別列的問題同每日匯入、起單資料，記在讀出來的值。
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import hashlib
import io
import itertools
import os
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from sp_workflow import daily_import, order_terms, preparation
from sp_workflow.daily_import import DailyFile, DailyImportError
from sp_workflow.database import OperatorError
from sp_workflow.file_tools import system_reason
from sp_workflow.order_terms import OrderHeaderError, OrderRow

if TYPE_CHECKING:
    from fcn_checker.trading_calendar import TradingCalendar
    from sp_workflow.conversion import Converter

TRADES = "交易明細"  # 貼上表格的名稱
ORDERS = "起單建檔"
TRADE_FILE = "交易明細_貼上.txt"  # 存在批次資料夾的檔名
ORDER_FILE = "起單建檔_貼上.txt"
ENCODING = "utf-8"

_DATE = re.compile(r"([0-9]{4})[/-]([0-9]{1,2})[/-]([0-9]{1,2})(?:\s+([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?)?")
_NUMBER = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
_CODE_DIGITS = 12  # 12 位以上的數字 Excel 一般格式會顯示成科學記號：照字留著的代號（TDCC）
_FULL_TDCC = re.compile(r"[0-9]{12}")


class PasteError(OperatorError):
    """貼上的交易明細或起單建檔整份不能用；訊息是給作業人員看的中文，寫出是哪一格、怎麼改。"""


# ---------- 顯示的字 → 格子的值 ----------


def excel_value(text: str) -> object:
    """Excel 複製出來的一格（畫面顯示的字）→ 直接讀那個格子會讀到的值（見 module 說明）。"""
    if text.startswith("'"):  # 文字格子（`xml_text` 加的，同 Excel 的寫法）
        return text[1:]
    found = text.strip()
    if not found:
        return None
    day = _date(found)
    if day is not None:
        return day
    number = _number(found)
    return text if number is None else number


def _date(text: str) -> dt.datetime | None:
    m = _DATE.fullmatch(text)
    if m is None:
        return None
    try:
        return dt.datetime(*(int(g) for g in m.groups() if g is not None))
    except ValueError:  # 2026/13/45 不是日期：照字留著
        return None


def _number(text: str) -> int | float | None:
    body, sign = text, 1
    if body.startswith("(") and body.endswith(")"):  # 會計格式的負數
        body, sign = body[1:-1].strip(), -1
    elif body[:1] in "+-":
        body, sign = body[1:].strip(), -1 if body[0] == "-" else 1
    percent = body.endswith("%")
    if percent:
        body = body[:-1].strip()
    if not _NUMBER.fullmatch(body):
        return None
    if not percent and body.isdigit() and (len(body) >= _CODE_DIGITS or (len(body) > 1 and body[0] == "0")):
        return None  # 代號（TDCC、前面補 0 的編號）：只能是文字格子
    try:
        value = Decimal(body.replace(",", "")) * sign
    except InvalidOperation:  # _NUMBER 已擋下，保險
        return None
    if percent:
        value /= 100
    return int(value) if value == value.to_integral_value() else float(value)


def table(text: str) -> list[tuple[object, ...]]:
    """貼上的文字 → 每一列格子的值（第 1 列在最前面），同 openpyxl 的 `iter_rows(values_only=True)`。"""
    reader = csv.reader(io.StringIO(text.replace("\r\n", "\n").replace("\r", "\n")), dialect="excel-tab")
    return [tuple(excel_value(cell) for cell in row) for row in reader]


# ---------- 剪貼簿的 XML Spreadsheet → tab 分隔的文字 ----------

_SS = "urn:schemas-microsoft-com:office:spreadsheet"
_XML_FORMAT = "XML Spreadsheet"  # Excel 複製時放進剪貼簿的格式名稱
_MAX_ROWS, _MAX_COLUMNS = 1_048_576, 16_384  # Excel 工作表的上限：ss:Index、ss:MergeAcross 超過就是壞的資料
_EXCEL_DIGITS = 15  # Excel 的數字精度（有效位數）：剪貼簿多出來的位數是二進位誤差（#704）


def xml_text(data: bytes) -> str:
    """Excel 剪貼簿的 XML Spreadsheet（第一張工作表）→ tab 分隔的文字，每一格是格子存的值（見 module 說明）；
    `excel_value` 讀回來和直接讀格子一樣。不是這個格式，或內容壞掉讀不懂（XML 不完整、數字或日期讀不懂、
    ss:Index 往回跳或超過工作表的範圍…）時一律丟 `ValueError`：視窗收到就改貼純文字並提示（督導 2026-12-12）。"""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(data.rstrip(b"\0"))
    except (ET.ParseError, LookupError) as exc:  # LookupError：宣告了不認得的編碼
        raise ValueError(f"不是 XML Spreadsheet：{exc}") from exc
    table_ = root.find(f"{{{_SS}}}Worksheet/{{{_SS}}}Table")
    if table_ is None:
        raise ValueError("XML Spreadsheet 裡沒有工作表")
    try:
        rows = _xml_rows(table_)
    except (ArithmeticError, TypeError, ValueError) as exc:  # Decimal、日期、ss:Index 讀不懂
        raise ValueError(f"XML Spreadsheet 讀不懂：{exc}") from exc
    out = io.StringIO()
    csv.writer(out, dialect="excel-tab", lineterminator="\n").writerows(rows)
    return out.getvalue()


def _xml_rows(table_: object) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table_.iter(f"{{{_SS}}}Row"):  # type: ignore[attr-defined]
        at = _index(row, len(rows) + 1, _MAX_ROWS)
        rows.extend([] for _ in range(at - 1 - len(rows)))  # 跳過的空白列
        cells: list[str] = []
        for cell in row.iter(f"{{{_SS}}}Cell"):
            column = _index(cell, len(cells) + 1, _MAX_COLUMNS)
            cells.extend("" for _ in range(column - 1 - len(cells)))
            data_ = cell.find(f"{{{_SS}}}Data")
            cells.append("" if data_ is None else _cell_text(data_))
            merged = int(cell.get(f"{{{_SS}}}MergeAcross", "0"))
            if not 0 <= merged <= _MAX_COLUMNS - len(cells):
                raise ValueError(f"ss:MergeAcross 不對：{merged}")
            cells.extend("" for _ in range(merged))
        rows.append(cells)
    return rows


def _index(element: object, default: int, limit: int) -> int:
    """ss:Index（從 1 算）；沒寫時是下一格。Excel 只在跳過空白時寫，所以不會往回跳，也不會超過工作表的範圍。"""
    found = element.get(f"{{{_SS}}}Index")  # type: ignore[attr-defined]
    at = int(found) if found else default
    if not default <= at <= limit:
        raise ValueError(f"ss:Index 不對：{found}")
    return at


def _cell_text(data: object) -> str:
    kind = data.get(f"{{{_SS}}}Type")  # type: ignore[attr-defined]
    raw = "".join(data.itertext())  # type: ignore[attr-defined]  # 有格式的文字（粗體等）只取字
    if kind == "Number":
        number = Decimal(raw.strip())
        if not number.is_finite():
            raise ValueError(f"數字讀不懂：{raw.strip()}")
        number = Decimal(format(number, f".{_EXCEL_DIGITS}g"))  # 0.0037000000000000002 → 0.0037（#704）
        return str(int(number)) if number == number.to_integral_value() else format(number.normalize(), "f")
    if kind == "DateTime":
        when = dt.datetime.fromisoformat(raw.strip()[:19])
        day = f"{when.year}/{when.month}/{when.day}"
        return day if when.time() == dt.time() else f"{day} {when.hour}:{when.minute:02d}:{when.second:02d}"
    if kind == "Boolean":
        return "TRUE" if raw.strip() == "1" else "FALSE"
    if raw.strip() and (raw.startswith("'") or excel_value(raw) != raw):
        return f"'{raw}"  # 會被看成數字、日期的文字格子：照 Excel 的寫法加 `'`
    return raw


def clipboard_xml() -> bytes | None:
    """剪貼簿上 Excel 的 XML Spreadsheet（只在 Windows）；沒有或讀不了時 None。很薄的一層，轉換在 `xml_text`。"""
    import sys

    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
    user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = (wintypes.UINT,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
    kind = user32.RegisterClipboardFormatW(_XML_FORMAT)
    if not kind or not user32.IsClipboardFormatAvailable(kind) or not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(kind)
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


# ---------- 準備頁固定表頭的表格（#704） ----------

# 起單建檔的表頭：照現行起單建檔的欄位順序（使用者 2026-12-14 提供；本機真實樣本 2026-10 起都是這 28 欄）。
# Observation Frequency (m)、OTC、Funding Spread (bps) 在起單建檔上是隱藏欄：Ctrl+C 會一起複製，只複製看得到的格子時
# 不在剪貼簿裡（`Layout.hidden`）。No.、隱藏的三欄、Effective Date Offset、起單FC 照貼但不讀。
ORDER_COLUMNS = (
    "No.", "TDCC", "Product", "Currency", "Guaranteed Periods (m)", "BBG Code 1", "BBG Code 2", "BBG Code 3",
    "BBG Code 4", "BBG Code 5", "Strike (%)", "KO Type", "KO Barrier (%)", "Coupon p.a. (%)", "UF (%)", "Tenor (m)",
    "Barrier Type", "KI Barrier (%)", "Observation Frequency (m)", "OTC", "Funding Spread (bps)",
    "Effective Date Offset(Calendar Days)", "Trade date", "Issue date", "Final valuation date", "Maturity date",
    "期初價格", "起單FC",
)  # fmt: skip
_HIDDEN_ORDER_COLUMNS = ("Observation Frequency (m)", "OTC", "Funding Spread (bps)")
_CODE_LIKE = re.compile(r"[0-9]{9,12}")  # TDCC 欄看起來是代號（Excel 存成數字時前面的 0 會掉）


@dataclass(frozen=True)
class Layout:
    """準備頁一個表格的固定表頭：作業人員只貼資料列，存檔時補上表頭（讀取端照舊找表頭）。

    `date_columns` 是該是日期的欄（空白或 `-` 也可以；第一欄至少要有一格是日期）、`number_columns` 是該是數字的欄，
    用來看貼上的欄有沒有對齊；
    `percent` 是畫面照 Excel 顯示成百分比的欄（存的值不變）；`hidden` 是 Excel 上隱藏的欄，只複製看得到的格子時不在
    剪貼簿裡，貼上時補空白。"""

    label: str
    columns: tuple[str, ...]
    date_columns: tuple[str, ...]
    number_columns: tuple[str, ...] = ()
    percent: frozenset[str] = frozenset()
    hidden: tuple[str, ...] = ()

    @property
    def tdcc_at(self) -> int:
        return self.columns.index("TDCC")

    @property
    def visible(self) -> tuple[str, ...]:
        return tuple(c for c in self.columns if c not in self.hidden)


# 新版面（#420）；舊版面（FC/PB、前台主管/投專，16 欄）TDCC、交易日期同位置，UF 那一格會是期初價格的文字而擋下
TRADE_LAYOUT = Layout(TRADES, daily_import.TRADE_HEADERS, ("交易日期",), ("UF",), frozenset({"UF"}))
ORDER_LAYOUT = Layout(
    ORDERS,
    ORDER_COLUMNS,
    ("Trade date", "Issue date", "Final valuation date", "Maturity date"),
    hidden=_HIDDEN_ORDER_COLUMNS,
)


def pasted_rows(layout: Layout, text: str) -> list[tuple[str, ...]]:
    """剪貼簿的 tab 分隔文字（`xml_text` 轉好的或純文字）→ 表格的資料列，每列補滿表頭的欄數。略過空白列與表頭列
    （TDCC 那一格是「TDCC」：不小心連表頭一起複製）；點列號選整列時前面多出的空白欄拿掉（`_without_leading_blanks`）；
    只複製了看得到的格子（少了隱藏欄）時補上隱藏欄的空白。欄數比表頭多、TDCC 欄沒有任何一格像 TDCC（貼錯表格、
    沒從第一欄開始複製）或日期欄不是日期（欄沒對齊）時丟 `PasteError`，什麼都不貼。"""
    reader = csv.reader(io.StringIO(text.replace("\r\n", "\n").replace("\r", "\n")), dialect="excel-tab")
    found: list[list[str]] = []
    for row in reader:
        while row and not row[-1].strip():
            row.pop()
        if row:
            found.append(row)
    width, label = len(layout.columns), layout.label
    where = f"請確認貼的是{label}，並從「{layout.columns[0]}」那一欄複製到「{layout.columns[-1]}」那一欄"
    found = [
        row
        for row in _without_leading_blanks(layout, found)
        if not (len(row) > layout.tdcc_at and _squeeze(row[layout.tdcc_at]) == "tdcc")
    ]
    if not found:
        raise PasteError(f"剪貼簿沒有{label}的資料列：在 Excel 選要核對的列，複製後再貼")
    rows: list[tuple[str, ...]] = []
    for row in _with_hidden(layout, found):
        if len(row) > width:
            raise PasteError(f"貼上的資料有 {len(row)} 欄，比「{label}」的表頭（{width} 欄）多：{where}")
        rows.append((*row, *("" for _ in range(width - len(row)))))
    if not any(_is_code(row, layout.tdcc_at) for row in rows):
        raise PasteError(f"「{label}」的 TDCC 欄（第 {layout.tdcc_at + 1} 欄）沒有任何一格是 TDCC：{where}")
    _check_columns(layout, rows, where)
    return rows


def _without_leading_blanks(layout: Layout, rows: list[list[str]]) -> list[list[str]]:
    """點列號選整列時，資料前面多出表格左邊的空白欄（例：起單建檔、交易清單從 B 欄開始）：TDCC 不在 TDCC 欄、
    往右幾格才是，而且每一列前面那幾格都是空白時，拿掉那幾格。"""
    if not rows or any(_is_code(row, layout.tdcc_at) for row in rows):
        return rows
    lead = min(len(row) - len(list(itertools.dropwhile(lambda cell: not cell.strip(), row))) for row in rows)
    for shift in range(1, lead + 1):
        if any(_is_code(row, layout.tdcc_at + shift) for row in rows):
            return [row[shift:] for row in rows]
    return rows


def _with_hidden(layout: Layout, rows: list[list[str]]) -> list[list[str]]:
    """只複製了看得到的格子（少了 `layout.hidden` 那幾欄：每一列都不超過看得到的欄數）時，在隱藏欄的位置補空白。
    完整的列一定比較長（起單建檔隱藏欄後面的日期、期初價格是必填）；補錯時日期欄的檢查會擋下。"""
    if not layout.hidden or any(len(row) > len(layout.visible) for row in rows):
        return rows
    filled = []
    for row in rows:
        cells = iter(row)
        filled.append(["" if column in layout.hidden else next(cells, "") for column in layout.columns])
    return filled


def _check_columns(layout: Layout, rows: Sequence[Sequence[str]], where: str) -> None:
    """日期欄要是日期、數字欄要是數字（空白、`-` 都可以），第一個日期欄至少要有一格是日期；不是時欄位沒有對齊
    （或貼的是舊版面），丟 `PasteError`。"""
    first = layout.columns.index(layout.date_columns[0])
    if not any(_is_date(row, first) for row in rows):
        raise PasteError(
            f"「{layout.label}」的「{layout.date_columns[0]}」欄（第 {first + 1} 欄）沒有日期，欄位沒有對齊：{where}"
        )
    checks = [(name, "日期", _is_date) for name in layout.date_columns]
    checks += [(name, "數字", _is_number) for name in layout.number_columns]
    for number, row in enumerate(rows, 1):
        for name, kind, ok in checks:
            at = layout.columns.index(name)
            cell = row[at].strip()
            if cell and cell != "-" and not ok(row, at):
                raise PasteError(
                    f"貼上的第 {number} 列「{name}」（第 {at + 1} 欄）是「{cell}」，不是{kind}，欄位沒有對齊：{where}"
                )


def _is_number(row: Sequence[str], at: int) -> bool:
    value = excel_value(row[at])
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def _is_code(row: Sequence[str], at: int) -> bool:
    """那一格看起來是 TDCC（9～12 碼數字；Excel 存成數字時前面的 0 會掉）。"""
    return at < len(row) and _CODE_LIKE.fullmatch(str(excel_value(row[at])).strip()) is not None


def _is_date(row: Sequence[str], at: int) -> bool:
    return at < len(row) and isinstance(excel_value(row[at]), dt.datetime)


def layout_text(layout: Layout, rows: Sequence[Sequence[str]]) -> str:
    """表格的資料列 → 存進批次資料夾的文字：第 1 列補上表頭，tab 分隔（同 Excel 複製出來的樣子）；沒有列時空字串。"""
    if not rows:
        return ""
    out = io.StringIO()
    csv.writer(out, dialect="excel-tab", lineterminator="\r\n").writerows([layout.columns, *rows])
    return out.getvalue()


def shown(layout: Layout, column: int, cell: str) -> str:
    """表格上顯示的字：百分比欄的數字照 Excel 顯示（0.0037 → `0.37%`），文字格子去掉開頭的 `'`，其他照原樣。"""
    value = excel_value(cell)
    if layout.columns[column] in layout.percent and isinstance(value, int | float):
        return f"{format((Decimal(repr(value)) * 100).normalize(), 'f')}%"
    return cell[1:] if cell.startswith("'") else cell


def _squeeze(text: str) -> str:
    """比對表頭用：去掉所有空白（表頭格子裡的換行、多的空白）、不分大小寫。"""
    return "".join(text.split()).casefold()


# ---------- 準備：交易明細和起單建檔交叉比對出這批的 TDCC（#704） ----------

ALL_CANCELLED = "交易明細的列都已取消（備註 Cancel），不準備"
NOT_ORDERED = "起單建檔沒有這檔，不準備"


@dataclass(frozen=True)
class PrepareList:
    """這批要準備的 TDCC 與不準備的 (TDCC, 原因)，依交易明細上第一次出現的順序（不支援的商品排在不準備的最後）。"""

    tdccs: tuple[str, ...]
    skipped: tuple[tuple[str, str], ...]


def prepare_list(trades: str, orders: str) -> PrepareList:
    """交易明細和起單建檔交叉比對（使用者 2026-12-14 定案）：交易明細裡支援的商品、有沒取消的列的 TDCC（重複只留
    一個），起單建檔也有的才準備；都已取消的、起單建檔沒有的不準備並寫原因；不支援的商品同樣列出。起單建檔多出來的
    列（其他交易日的）不管。兩份讀不了時丟 `PasteError`（兩份的問題一次寫出）；一檔都不能準備時也丟。"""
    check(trades, orders)
    daily, cells = read_trades(trades), read_orders(orders)
    ready: list[str] = []
    skipped: list[tuple[str, str]] = []
    for tdcc, live in daily.fcn_tdccs.items():
        if not live:
            skipped.append((tdcc, ALL_CANCELLED))
        elif tdcc not in cells:
            skipped.append((tdcc, NOT_ORDERED))
        else:
            ready.append(tdcc)
    skipped += [(tdcc, f"商品種類「{kind}」不在備援核對的範圍，不準備") for tdcc, kind in daily.other_products.items()]
    if not ready:
        why = "\n".join(f"{tdcc}：{reason}" for tdcc, reason in skipped) or "交易明細沒有任何一列是支援的商品"
        raise PasteError(f"交易明細和起單建檔對不出任何一檔可以準備：\n{why}")
    return PrepareList(tuple(ready), tuple(skipped))


def prepare_pasted(
    trades: str,
    orders: str,
    root: Path,
    out_parent: Path,
    *,
    now: dt.datetime | None = None,
    converter: Converter | None = None,
) -> preparation.PrepareReceipt:
    """備援視窗的「開始準備」（#704）：交叉比對出 TDCC（`prepare_list`）→ 照現行準備（`preparation.prepare_batch`，
    `now`、`converter` 照傳）→ 兩份貼上內容存進新的批次資料夾（`save`）。回傳的結果另外列出交叉比對不準備的那幾檔（跳過），
    準備清單只有交給準備的那幾檔。"""
    listed = prepare_list(trades, orders)
    receipt = preparation.prepare_batch("\n".join(listed.tdccs), root, out_parent, now=now, converter=converter)
    try:
        save(receipt.batch_dir, trades, orders)
    except OSError as exc:
        why = system_reason(exc, "寫不進去")
        raise PasteError(
            f"貼上的交易明細、起單建檔存不進批次資料夾 {receipt.batch_dir.name}（{why}）；請重新準備"
        ) from exc
    skipped = tuple(preparation.ProductOutcome(t, preparation.SKIPPED, reason) for t, reason in listed.skipped)
    return dataclasses.replace(receipt, outcomes=(*receipt.outcomes, *skipped))


@dataclass(frozen=True)
class _Sheet:
    """`daily_import.read_daily_sheets` 要的工作表：名稱與 `iter_rows(values_only=True)`。"""

    title: str
    rows: Sequence[tuple[object, ...]]

    def iter_rows(self, *, values_only: bool = True) -> Iterator[tuple[object, ...]]:
        return iter(self.rows)


# ---------- 讀兩份貼上的內容 ----------


def read_trades(text: str) -> DailyFile:
    """貼上的交易明細 → `DailyFile`（只有交易明細，沒有股價）；整份不能用時丟 `PasteError`。"""
    rows = _rows(text, TRADES)
    if _is_orders(rows):
        raise PasteError(_wrong_area(TRADES, ORDERS))
    try:
        daily = daily_import.read_daily_sheets(_Sheet(TRADES, rows), None)
    except DailyImportError as exc:
        if _starts_with_data(rows):
            raise PasteError(_no_header(TRADES)) from exc
        raise PasteError(f"貼上的{TRADES}不能用：{exc}") from exc
    if not daily.fcn_trade_rows and not daily.skipped_trade_rows:
        raise PasteError(_only_header(TRADES))
    return daily


def read_orders(text: str) -> dict[str, list[tuple[int, dict[str, object]]]]:
    """貼上的起單建檔 → 每列的原始格子（同 `order_terms.read_sheet`）；整份不能用時丟 `PasteError`。"""
    rows = _rows(text, ORDERS)
    if _is_trades(rows):
        raise PasteError(_wrong_area(ORDERS, TRADES))
    try:
        orders = order_terms.sheet_rows(rows, ORDERS)
    except OrderHeaderError as exc:
        if _starts_with_data(rows):
            raise PasteError(_no_header(ORDERS)) from exc
        raise PasteError(f"貼上的{ORDERS}{exc.detail}") from exc
    if not orders:
        raise PasteError(_only_header(ORDERS))
    return orders


def check(trades: str, orders: str) -> None:
    """兩份貼上的內容都讀得了才回來；不能用時丟 `PasteError`，兩份的問題一次寫出（一份一行）。"""
    problems = []
    for read, text in ((read_trades, trades), (read_orders, orders)):
        try:
            read(text)
        except PasteError as exc:
            problems.append(str(exc))
    if problems:
        raise PasteError("\n".join(problems))


def _rows(text: str, label: str) -> list[tuple[object, ...]]:
    rows = table(text)
    if not any(v is not None for row in rows for v in row):
        raise PasteError(f"還沒貼「{label}」：在 Excel 選要核對的列，複製後貼在「1 準備」的「{label}」表格")
    return rows


def _is_orders(rows: Sequence[tuple[object, ...]]) -> bool:
    try:
        order_terms.sheet_rows(rows, ORDERS)
    except OrderHeaderError:
        return False
    return True


def _is_trades(rows: Sequence[tuple[object, ...]]) -> bool:
    try:
        daily_import.read_daily_sheets(_Sheet(TRADES, rows), None)
    except DailyImportError:
        return False
    return True


def _starts_with_data(rows: Sequence[tuple[object, ...]]) -> bool:
    """第一個有值的列看起來是資料（有 12 碼的 TDCC 或日期），表示複製時沒選到表頭。"""
    first = next((row for row in rows if any(v is not None for v in row)), ())
    return any(isinstance(v, dt.datetime) or (isinstance(v, str) and _FULL_TDCC.fullmatch(v.strip())) for v in first)


def _wrong_area(label: str, other: str) -> str:
    return f"「{label}」那一格貼的是{other}（表頭是{other}的欄），請改貼到「{other}」那一格"


def _no_header(label: str) -> str:
    return f"「{label}」少了表頭：第一列看起來是資料；請在備援視窗「1 準備」貼上{label}後重新準備"


def _only_header(label: str) -> str:
    return f"「{label}」那一格只有表頭，沒有任何一列資料；請連要核對的列一起複製"


# ---------- 批次資料夾裡存的兩份 ----------


def save(folder: Path, trades: str, orders: str) -> tuple[Path, Path]:
    """把兩份貼上的內容原樣（UTF-8）存進批次資料夾，回傳 (交易明細檔, 起單建檔檔)。內容沒變的不重寫；
    先寫暫存檔再換掉，寫到一半不會留下半份。"""
    written = []
    for name, text in ((TRADE_FILE, trades), (ORDER_FILE, orders)):
        path = folder / name
        data = text.encode(ENCODING)
        if not (path.is_file() and path.read_bytes() == data):
            temp = folder / f".{name}.tmp"
            temp.write_bytes(data)
            os.replace(temp, path)
        written.append(path)
    return written[0], written[1]


def files_in(folder: Path) -> tuple[Path, Path]:
    """批次資料夾裡 (交易明細檔, 起單建檔檔) 的路徑（不管在不在）。"""
    return folder / TRADE_FILE, folder / ORDER_FILE


@dataclass(frozen=True)
class Pasted:
    """`read_pasted` 讀出的兩份貼上內容。`digests` 是兩份檔的 (路徑, sha256)，取自讀進來的那份內容。"""

    trade_file: Path
    order_file: Path
    daily: DailyFile  # 交易明細（沒有股價：`daily.prices` 是 None；股價讀價格檔，#682）
    orders: Mapping[str, list[tuple[int, dict[str, object]]]]  # 起單建檔的原始格子，同 `order_terms.read_sheet`
    digests: tuple[tuple[Path, str], ...] = ()

    def order_rows(self, issuer_prefixes: Mapping[str, str], calendar: TradingCalendar) -> tuple[OrderRow, ...]:
        """起單建檔每一檔的解讀結果（同 `order_terms.collect_orders`），依貼上的順序。"""
        return order_terms.orders_from(tuple(self.orders), self.orders, self.order_file, issuer_prefixes, calendar)


def read_pasted(trade_file: Path, order_file: Path) -> Pasted:
    """讀存下來的交易明細檔與起單建檔檔（`fcn-batch --backup` 指定的、或批次資料夾裡的）。每份只讀一次，sha256 取自
    讀進來的內容。內容不能用時丟 `PasteError`（訊息帶檔名）；檔案讀不了時丟 `OSError`。"""
    trades, trade_hash = _load(Path(trade_file))
    orders, order_hash = _load(Path(order_file))
    try:
        daily = read_trades(trades)
    except PasteError as exc:
        raise PasteError(f"{Path(trade_file).name}：{exc}") from exc
    try:
        cells = read_orders(orders)
    except PasteError as exc:
        raise PasteError(f"{Path(order_file).name}：{exc}") from exc
    return Pasted(
        Path(trade_file),
        Path(order_file),
        daily,
        cells,
        ((Path(trade_file), trade_hash), (Path(order_file), order_hash)),
    )


def read_orders_file(order_file: Path) -> tuple[Mapping[str, list[tuple[int, dict[str, object]]]], str]:
    """只讀存下來的起單建檔檔（回填通用用）：(原始格子, sha256)；不能用時同 `read_pasted`。"""
    text, digest = _load(Path(order_file))
    try:
        return read_orders(text), digest
    except PasteError as exc:
        raise PasteError(f"{Path(order_file).name}：{exc}") from exc


def _load(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    return _decode(data, path.name), hashlib.sha256(data).hexdigest()


def _decode(data: bytes, name: str) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PasteError(f"{name} 不是備援視窗存的文字檔（要是 UTF-8 文字）") from exc

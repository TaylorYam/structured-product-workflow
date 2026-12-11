"""備援核對貼上的交易明細與起單建檔（#683、ADR 0035、路線圖 #611）：不連資料庫、不 import `psycopg`。

作業人員在備援視窗的兩個貼上區，從交易清單、起單建檔的 Excel 複製（含表頭列）貼上；按「載入預覽」時原樣存成批次
資料夾裡的兩份文字檔（`TRADE_FILE`、`ORDER_FILE`，UTF-8），核對、寄信草稿、回填通用與 `fcn-batch --backup` 都讀這兩份。

- 貼上時優先讀 Excel 放在剪貼簿的「XML Spreadsheet」格式（`clipboard_xml`，只在 Windows）：裡面是格子實際存的值，
  `xml_text` 把它轉成同樣 tab 分隔的文字放進貼上區（數字不四捨五入、日期寫成 `2026/12/10`；會被看成數字或日期的
  文字格子前面加 `'`，同 Excel 的寫法）。剪貼簿沒有這個格式時（例如從記事本貼）才用純文字，那是畫面顯示的樣子，
  顯示的位數比格子少時（例：格子 97.1234 顯示 97.12）讀到的是四捨五入後的值；視窗會提示（督導 2026-12-12 定案）。
- 貼上區的文字是 tab 分隔（含引號的格子照 Excel 的寫法：`"…"`、`""` 是一個引號）。`excel_value` 把每一格的字換回
  Excel 格子的值，讀出來才和直接讀 Excel 格子一樣（#571 的教訓）：`2026/12/10`（也收 `2026-12-10`，可帶時間）是
  日期時間；`3,000,000`、`97.1234`、會計格式的 `(1,000.00)` 是數字（整數是 int、有小數是 float，同 openpyxl 讀格子）；
  `85%`、`1.59%` 是除以 100 的數字；空白是 None；`'` 開頭的是後面那段文字。只有數字、開頭是 0 或 12 位以上的
  （TDCC 這類代號）照字留著：Excel 的數字不會那樣顯示，只能是文字格子。其他字照原樣（讀取端自己去頭尾空白、
  把 `-` 當空白）。
- 讀法和以前備援檔那兩頁、單獨的每日更新與起單建檔是同一個讀取端，規則一字不改：交易明細用
  `daily_import.read_daily_sheets`（新舊版面、取消列、FC1／FC2；表頭在前 2 列），起單建檔用 `order_terms.sheet_rows`
  （表頭在前 5 列、欄名不分大小寫不看位置）。列號是貼上內容的第幾列（第 1 列通常是表頭）。
- 整份不能用時丟 `PasteError`（`OperatorError`），訊息寫出是哪一格、怎麼改：空白、只有表頭、少了表頭（第一列看起來
  是資料）、貼錯區（交易明細貼到起單建檔或反過來）、表頭不對或少欄。個別列的問題同每日匯入、起單資料，記在讀出來的值。
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import os
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from sp_workflow import daily_import, order_terms
from sp_workflow.daily_import import DailyFile, DailyImportError
from sp_workflow.database import OperatorError
from sp_workflow.order_terms import OrderHeaderError, OrderRow

if TYPE_CHECKING:
    from fcn_checker.trading_calendar import TradingCalendar

TRADES = "交易明細"  # 貼上區的名稱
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


# ---------- 剪貼簿的 XML Spreadsheet → 貼上區的文字 ----------

_SS = "urn:schemas-microsoft-com:office:spreadsheet"
_XML_FORMAT = "XML Spreadsheet"  # Excel 複製時放進剪貼簿的格式名稱
_MAX_ROWS, _MAX_COLUMNS = 1_048_576, 16_384  # Excel 工作表的上限：ss:Index、ss:MergeAcross 超過就是壞的資料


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
        return str(int(number)) if number == number.to_integral_value() else format(number, "f")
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


@dataclass(frozen=True)
class _Sheet:
    """`daily_import.read_daily_sheets` 要的工作表：名稱與 `iter_rows(values_only=True)`。"""

    title: str
    rows: Sequence[tuple[object, ...]]

    def iter_rows(self, *, values_only: bool = True) -> Iterator[tuple[object, ...]]:
        return iter(self.rows)


# ---------- 讀兩個貼上區 ----------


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
    """兩個貼上區都讀得了才回來；不能用時丟 `PasteError`，兩格的問題一次寫出（一格一行）。"""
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
        raise PasteError(f"還沒貼「{label}」：在 Excel 選表頭那一列和要核對的列，複製後貼在「{label}」那一格")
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
    return f"「{label}」那一格少了表頭：第一列看起來是資料；在 Excel 複製時請連表頭那一列一起選"


def _only_header(label: str) -> str:
    return f"「{label}」那一格只有表頭，沒有任何一列資料；請連要核對的列一起複製"


# ---------- 批次資料夾裡存的兩份 ----------


def save(folder: Path, trades: str, orders: str) -> tuple[Path, Path]:
    """把兩個貼上區的內容原樣（UTF-8）存進批次資料夾，回傳 (交易明細檔, 起單建檔檔)。內容沒變的不重寫；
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


def saved(folder: Path) -> tuple[str, str] | None:
    """批次資料夾裡上次存的兩份（交易明細, 起單建檔）；有一份不在或讀不了時 None。"""
    try:
        return tuple(_decode((folder / name).read_bytes(), name) for name in (TRADE_FILE, ORDER_FILE))  # type: ignore[return-value]
    except (OSError, PasteError):
        return None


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

"""回填通用（#364）：ELN 通用回補格式的 Excel 以 TDCC 回填 ISIN、比價日；期初定價 VWAP 或 Strike date 不是交易日
（明日開盤價，#598）的列另回填各標的價格。

回填值從哪裡來是一個小接口（`ValueSource`，#616）：每格怎麼決定只在這裡寫一份，來源有兩個實作。
- `DatabaseValues`（正式視窗，`backfill_generic`）：以 TDCC 讀資料庫（`product_store.read_many`）。
- `ResultFileValues`（備援核對，不連資料庫，ADR 0035）：讀核對結果檔「回填後」那一列（表 → 資料庫欄的對映用
  `reference_values` 的 `cell_value`、`sheet_underlying`、`sheet_dates`）。核對結果檔沒有 Strike date：明日開盤價的
  Strike date 由呼叫端從備援檔的起單建檔算好傳進來（`backup_source.later_strikes`）。

每格要填什麼是純函式 `decide_row`（#724：吃一列的值、回傳結果與要寫的格子，不碰工作簿）；回補格式另存（`fill_row`，
openpyxl）與直接寫回 ELN 通用工作簿（#691，選分頁、選列與安全寫回在 `generic_workbook`）共用它與 `find_columns`。

ELN 通用回補格式的版面同核對結果檔「回填後」（沒有分公司欄）。表頭依參考條件表格式找（只看第一張工作表、`TDCC Code`
那一列，`fcn_checker.orders.reference.locate`），欄位依欄名對、不看欄位字母；缺回填要用的欄時整份不處理。
- 每列以 TDCC 向來源要這檔的回填值（`FillValues`）：`ISIN Code` ← ISIN；`比價日_1`～`比價日_12` ← 比價日（不需要填的
  期別寫空值寫法）；`期初定價` 是 VWAP 的列，以及來源的 Strike date 和 Trade date 不同的列（明日開盤價，ADR 0011、
  #598：交易日當天還拿不到價格；不看表上的期初定價），`UL_n` 四個價格欄 ← 來源同代號標的的價格（依代號配對、不看順序；
  來源空白的價格，例如 KI 型態 NONE 的下限價，寫空值寫法）。
- 每格沿用核對回填的決策（`fcn_checker.backfill`）：表上空白（含 `#VALUE!` 這類錯誤值）→ 回填；已有相同值 → 不動；
  已有不同值 → 保留原值、原因寫出來；要回填的價格欄（VWAP、明日開盤價）已有不同值時以來源覆寫。日期沿用表上既有日期格的顯示格式。
- 例外（#418）：`比價日_n` 表上是空值寫法（`-`）、來源有日期時以來源覆寫（回補表常照每日觀察的填法在每期觀察商品的
  中間期別先寫 `-`），覆寫的格子另外列出（`GenericLine.overwritten`），不算不一致。
- 來源找不到這檔（例如 FCN_Stepdown 這類還不支援的商品、核對結果檔沒有這檔）、還沒有那一項（還沒核對寫回）或標的代號
  對不到 → 那幾格維持空白，原因寫出來（原因裡寫「資料庫」或「核對結果檔」，`ValueSource.name`）。
- 回填的格子在合併儲存格裡時先拆開那一塊。
- 寫到呼叫端選的檔（預設另存新檔，也可以選原檔覆蓋；`file_tools.save_export`，寫不進去時丟 `FileWriteError`）。
  只讀來源，不改資料。
傳入的 `conn` 由 `database.connect` 建立，資料表版本已確認（#200），這裡不再檢查。這個 module 不 import `psycopg`
（備援核對也用）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from fcn_checker.backfill_values import SLOTS
from fcn_checker.fields import PRICE_COLUMNS
from fcn_checker.ingestion import IngestionError
from fcn_checker.orders.reference import (
    UNDERLYING_SLOTS,
    autocall_date_key,
    header_columns,
    header_names,
    locate,
    normalize_cell,
    price_key,
    reference_sheet,
    underlying_key,
)
from fcn_checker.result_file import FILLED_SHEET, date_format
from fcn_checker.rules.reference import VWAP
from sp_workflow.database import OperatorError
from sp_workflow.file_tools import FileReadError, open_workbook, save_export
from sp_workflow.product_record import UnderlyingPrice
from sp_workflow.product_store import Stored, read_many
from sp_workflow.reference_values import cell_value, sheet_dates, sheet_underlying

if TYPE_CHECKING:
    import psycopg

    from fcn_checker.config import ReferenceFormat
    from fcn_checker.orders.reference import OrderRecord, ReferenceSheet

DATABASE, RESULT_FILE = "資料庫", "核對結果檔"  # 回填值的來源（原因裡的寫法）
NOT_FOUND = f"{DATABASE}沒有這檔，維持空白"
RESULT_NOT_FOUND = f"{RESULT_FILE}沒有這檔，維持空白"
RESULT_REPEATED = f"{RESULT_FILE}這檔有好幾列、值不同，維持空白"
_MISSING = frozenset((NOT_FOUND, RESULT_NOT_FOUND, RESULT_REPEATED))  # 整列沒填的原因（`GenericLine.found`）
UNKNOWN_STRIKE = "貼上的「起單建檔」沒有這檔或算不出 Strike date，看不出是不是明日開盤價，價格欄不動"
_OPEN = "open"  # 參考條件表格式 [values.initial_pricing] 的開盤價
_FILLED_FIELDS = ("isin", *(autocall_date_key(n) for n in range(1, SLOTS + 1)))
_VWAP_FIELDS = tuple(
    key
    for i in range(1, UNDERLYING_SLOTS + 1)
    for key in (underlying_key(i), *(price_key(i, c) for c in PRICE_COLUMNS))
)
REQUIRED_FIELDS = ("product_code", *_FILLED_FIELDS, "initial_pricing", *_VWAP_FIELDS)  # 缺任何一欄整份不處理
_NOT_PROCESSED = "，整份不處理"  # 讀核對結果檔的錯誤接的後果（`GenericBackfillError.brief` 不含，#731）


class GenericBackfillError(OperatorError):
    """整份不處理（檔案讀不了、找不到表頭、缺欄）；訊息是給作業人員看的中文。

    `brief` 只說問題、不接後果（「，整份不處理」），給接住後改接自己後果的流程用（備援的寄信草稿，#731）；
    讀核對結果檔（`result_book`）的錯誤另外給，其他同訊息。"""

    def __init__(self, message: str, brief: str | None = None) -> None:
        super().__init__(message)
        self.brief = message if brief is None else brief


@dataclass(frozen=True)
class GenericLine:
    """表上一列的結果：回填（含覆寫）幾格，維持空白或不一致的原因，以及比價日「-」改成來源日期的格子（#418）。"""

    tdcc: str
    product: str
    filled: int
    reasons: tuple[str, ...]
    overwritten: tuple[str, ...] = ()

    @property
    def found(self) -> bool:
        return not _MISSING.intersection(self.reasons)


@dataclass(frozen=True)
class GenericReceipt:
    """回填結果。直接寫回通用工作簿（#691，`generic_workbook`）時另外記用了哪幾張分頁、哪幾個交易日、給作業人員看的補充說明，
    以及缺其中一邊、無法確認交易日而沒有回填的檔（`unconfirmed`：(TDCC, 原因)，結果表另列、標成問題，#694）；
    回補格式另存（#364）時這四個是空的。"""

    path: Path
    lines: tuple[GenericLine, ...]
    sheets: tuple[str, ...] = ()
    trade_dates: tuple[dt.date, ...] = ()
    notes: tuple[str, ...] = ()
    unconfirmed: tuple[tuple[str, str], ...] = ()

    @property
    def cells(self) -> int:
        return sum(line.filled for line in self.lines)

    @property
    def not_found(self) -> int:
        return sum(not line.found for line in self.lines)

    @property
    def with_reasons(self) -> int:
        """找得到、但有格子沒填或不一致的列。"""
        return sum(line.found and bool(line.reasons) for line in self.lines)

    @property
    def with_overwrites(self) -> int:
        """有覆寫格子的列：比價日「-」改成來源日期（#418），或表上的公式改成來源的值（#691）。"""
        return sum(bool(line.overwritten) for line in self.lines)


@dataclass(frozen=True)
class FillValues:
    """來源裡一檔的回填值。"""

    isin: str | None  # None：還沒有 ISIN
    autocall: Mapping[int, dt.date | None] | None  # 比價日 1～12（None 的期別不需要填，寫空值寫法）；None：還沒有比價日
    prices: tuple[UnderlyingPrice, ...]  # 各標的的四個價格（依代號配對）；還沒有進場價的 `initial` 是 None
    later_strike: dt.date | None  # Strike date 和 Trade date 不同時（明日開盤價，#598）的 Strike date；其他 None
    notes: tuple[str, ...] = ()  # 來源另外要寫的原因（例：看不出是不是明日開盤價）


class ValueSource(Protocol):
    """回填值從哪裡來（#616）：`read` 回傳 TDCC → 回填值，或那一檔整列不填的原因（`missing` 以外的寫法）；
    來源沒有的 TDCC 不在結果裡（原因是 `missing`）。`name` 是原因裡的來源寫法。"""

    name: str
    missing: str

    def read(self, tdccs: Sequence[str]) -> Mapping[str, FillValues | str]: ...


class DatabaseValues:
    """回填值取資料庫（正式視窗，#364）。"""

    name, missing = DATABASE, NOT_FOUND

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def read(self, tdccs: Sequence[str]) -> dict[str, FillValues | str]:
        return {
            tdcc: FillValues(stored.isin, stored.autocall, tuple(stored.prices), _later_strike(stored))
            for tdcc, stored in read_many(self.conn, tdccs).items()
        }


class ResultFileValues:
    """回填值取核對結果檔「回填後」那一列（備援核對，#616、ADR 0035）。

    `strikes` 是備援檔起單建檔裡每一檔（TDCC）的明日開盤價 Strike date（不是明日開盤價時 None，
    `backup_source.later_strikes`）；不在裡面、表上期初定價是開盤價的列不填價格欄並寫原因（`UNKNOWN_STRIKE`）。"""

    name, missing = RESULT_FILE, RESULT_NOT_FOUND

    def __init__(self, path: Path, fmt: ReferenceFormat, strikes: Mapping[str, dt.date | None]) -> None:
        self.path = Path(path)
        self.fmt = fmt
        self.strikes = strikes

    def read(self, tdccs: Sequence[str]) -> dict[str, FillValues | str]:
        sheet = result_sheet(self.path, self.fmt)
        out: dict[str, FillValues | str] = {}
        for tdcc in tdccs:
            found = [self._values(record) for record in sheet.find(tdcc)]
            if found:
                out[tdcc] = found[0] if all(v == found[0] for v in found) else RESULT_REPEATED
        return out

    def _values(self, record: OrderRecord) -> FillValues:
        fmt = self.fmt
        isin = cell_value(record, "isin", fmt)
        raw_dates = [record.get(autocall_date_key(n)) for n in range(1, SLOTS + 1)]
        blank_date = any(found is None or found.value is None for found in raw_dates)  # 空值寫法以外的空白：還沒回填
        prices = tuple(
            sheet_underlying(record, i, str(code), fmt)
            for i in range(1, UNDERLYING_SLOTS + 1)
            if (code := cell_value(record, underlying_key(i), fmt)) is not None
        )
        tdcc = record.product_code.value or ""
        notes: tuple[str, ...] = ()
        if (
            tdcc not in self.strikes
            and fmt.initial_pricing_values.get(cell_value(record, "initial_pricing", fmt)) == _OPEN
        ):
            notes = (UNKNOWN_STRIKE,)
        return FillValues(
            None if isin is None else str(isin),
            None if blank_date else sheet_dates(record, fmt),
            prices,
            self.strikes.get(tdcc),
            notes,
        )


def result_sheet(path: Path, fmt: ReferenceFormat) -> ReferenceSheet:
    """核對結果檔的「回填後」（回填通用用）；不是核對結果檔或讀不了時丟 `GenericBackfillError`（訊息只寫檔名）。"""
    return result_book(path, fmt)[1]


def result_book(path: Path, fmt: ReferenceFormat) -> tuple[Workbook, ReferenceSheet]:
    """核對結果檔（讀值開啟）與它的「回填後」（`result_sheet`；備援的寄信草稿 `backup_mail` 另外直接讀格子）；
    不是核對結果檔或讀不了時丟 `GenericBackfillError`（訊息只寫檔名）。"""
    name = path.name
    if not path.is_file():
        raise _unprocessable(f"找不到核對結果檔 {name}")
    try:
        book = open_workbook(path, RESULT_FILE, data_only=True)
    except FileReadError as exc:
        raise _unprocessable(str(exc)) from exc
    try:
        sheet = reference_sheet(book, fmt)
    except IngestionError as exc:
        raise _unprocessable(f"核對結果檔 {name} 讀不了：{exc.brief}") from exc  # 不接「整批不核對」
    if sheet.sheet != FILLED_SHEET:
        raise _unprocessable(f"{name} 的第一張工作表是「{sheet.sheet}」不是「{FILLED_SHEET}」，不像核對結果檔")
    return book, sheet


def _unprocessable(problem: str) -> GenericBackfillError:
    """讀核對結果檔的錯誤：`problem` 接「，整份不處理」，`brief` 只有 `problem`（#731）。"""
    return GenericBackfillError(f"{problem}{_NOT_PROCESSED}", problem)


def backfill_generic(conn: psycopg.Connection, source: Path, target: Path, fmt: ReferenceFormat) -> GenericReceipt:
    """讀 `source`、以資料庫回填，寫到 `target`；回傳每列的結果（依表上順序）。"""
    return backfill(DatabaseValues(conn), source, target, fmt)


def backfill(values: ValueSource, source: Path, target: Path, fmt: ReferenceFormat) -> GenericReceipt:
    """讀 `source`、以 `values` 的回填值回填，寫到 `target`；回傳每列的結果（依表上順序）。"""
    try:
        book = open_workbook(source, "回補檔")
    except FileReadError as exc:
        raise GenericBackfillError(f"{exc}，整份不處理") from exc
    try:
        layout = locate(book, fmt)
    except IngestionError as exc:
        where = f"{source.name} 第一張工作表「{book.worksheets[0].title}」"
        problem = (
            f"前 {fmt.header_search_rows} 列找不到「{fmt.key_column}」欄名"
            if exc.reason_code == "reference_header_missing"
            else f"不只一列有「{fmt.key_column}」欄名"
        )
        raise GenericBackfillError(f"{where}{problem}，無法確定表頭在哪一列，整份不處理") from exc
    sheet = book[layout.sheet]
    by_header = header_columns(sheet, layout)
    columns = find_columns(sheet.title, by_header, fmt)
    headers = {cols[0]: name for name, cols in by_header.items()}
    key = columns["product_code"]
    rows = [
        (r, tdcc)
        for r in range(layout.first_data_row, sheet.max_row + 1)
        if (tdcc := cell_text(sheet.cell(row=r, column=key).value))
    ]
    found = values.read(sorted({tdcc for _, tdcc in rows}))
    dates = date_format(sheet, layout.first_data_row)
    lines = tuple(
        fill_row(sheet, r, tdcc, columns, headers, found.get(tdcc, values.missing), values.name, fmt, dates)
        for r, tdcc in rows
    )
    save_export(book, target)
    return GenericReceipt(target, lines)


def find_columns(title: str, by_header: Mapping[str, list[int]], fmt: ReferenceFormat) -> dict[str, int]:
    """標準欄位 → 欄號（同一標準欄位的欄名取表上先出現的）；缺回填要用的欄時丟 `GenericBackfillError`。"""
    found = {
        std: by_header[name][0]
        for std, names in header_names(fmt).items()
        for name in reversed(names)  # 先宣告的欄名蓋掉後宣告的
        if name in by_header
    }
    missing = [header_names(fmt)[std][0] for std in REQUIRED_FIELDS if std not in found]
    if missing:
        raise GenericBackfillError(f"工作表「{title}」缺少回填要用的欄：{'、'.join(missing)}，整份不處理")
    return found


@dataclass(frozen=True)
class _Fill:
    """一列裡要回填的一格。"""

    column: int
    expected: Any  # ISIN、日期、價格或空值寫法
    overwrite: bool  # 價格欄（VWAP、明日開盤價）：已有不同值時以來源覆寫
    overwrite_dash: bool = False  # 比價日：表上是空值寫法（`-`）、來源有日期時覆寫並列出（#418）


@dataclass(frozen=True)
class CellWrite:
    """要寫的一格：欄號與值（文字、日期、Decimal 價格或空值寫法）。"""

    column: int
    value: Any


@dataclass(frozen=True)
class RowFill:
    """一列的決定（`decide_row`）：給作業人員看的結果，以及要寫的格子（依決定的順序；`line.filled` 就是格數）。"""

    line: GenericLine
    writes: tuple[CellWrite, ...]


def decide_row(
    cells: Mapping[int, Any],
    tdcc: str,
    columns: Mapping[str, int],
    headers: Mapping[int, str],
    found: FillValues | str,
    where: str,
    fmt: ReferenceFormat,
    errors: Collection[int] = (),
) -> RowFill:
    """一列每格要填什麼（#724：純函式，不碰工作簿）。`cells` 是這一列表上的值（欄號 → 值，沒有的欄算空白），
    `errors` 是值是 Excel 錯誤值（`#VALUE!` 這類）的欄，要回填時算空白；`found` 是來源這檔的回填值，或整列不填的原因。
    舊格式另存（`fill_row`）與直接寫回通用工作簿（`generic_workbook`）共用這一份決策。"""

    def value(std: str) -> Any:
        return normalize_cell(cells.get(columns[std])) if std in columns else None

    product = cell_text(value("product"))
    if isinstance(found, str):
        return RowFill(GenericLine(tdcc, product, 0, (found,)), ())
    empty = fmt.empty_value
    fills: list[_Fill] = []
    reasons: list[str] = []
    if found.isin:
        fills.append(_Fill(columns["isin"], found.isin, overwrite=False))
    else:
        reasons.append(f"{where}還沒有 ISIN")
    if found.autocall is None:
        reasons.append(f"{where}還沒有比價日")
    else:
        for n in range(1, SLOTS + 1):
            day = found.autocall.get(n)
            column = columns[autocall_date_key(n)]
            fills.append(_Fill(column, empty if day is None else day, overwrite=False, overwrite_dash=day is not None))
    if fmt.initial_pricing_values.get(value("initial_pricing")) == VWAP:
        fills += _price_fills(value, columns, found, empty, reasons, where, "VWAP 價格")
    elif (later := found.later_strike) is not None:
        fills += _price_fills(value, columns, found, empty, reasons, where, f"Strike date {later.isoformat()} 的價格")
    else:
        reasons += found.notes
    writes: list[CellWrite] = []
    overwritten: list[str] = []
    for f in fills:
        current = None if f.column in errors else normalize_cell(cells.get(f.column))  # 錯誤值（#VALUE!）算空白
        if current is not None and current == f.expected:
            continue
        if f.overwrite_dash and current == empty:  # 覆寫：往下寫入
            overwritten.append(f"{headers[f.column]} 表上是 {empty}，改成{where}的 {shown_value(f.expected)}")
        elif current is not None and not f.overwrite:
            reasons.append(
                f"{headers[f.column]} 表上是 {shown_value(current)}、{where}是 {shown_value(f.expected)}，保留原值"
            )
            continue
        writes.append(CellWrite(f.column, f.expected))
    line = GenericLine(tdcc, product, len(writes), tuple(reasons), tuple(overwritten))
    return RowFill(line, tuple(writes))


def fill_row(
    sheet: Worksheet,
    row: int,
    tdcc: str,
    columns: Mapping[str, int],
    headers: Mapping[int, str],
    found: FillValues | str,
    where: str,
    fmt: ReferenceFormat,
    dates: str,
) -> GenericLine:
    """回補格式另存（openpyxl 工作表）：以 `decide_row` 決定這一列，寫進 `sheet`；日期格用表上既有日期格的顯示格式
    `dates`，要寫的格子在合併儲存格裡時先拆開那一塊。"""
    present = [sheet.cell(row=row, column=column) for column in sorted(set(columns.values()))]
    decided = decide_row(
        {cell.column: cell.value for cell in present},
        tdcc,
        columns,
        headers,
        found,
        where,
        fmt,
        errors={cell.column for cell in present if cell.data_type == "e"},
    )
    for write in decided.writes:
        cell = _writable(sheet, row, write.column)
        cell.value = write.value
        if isinstance(write.value, dt.date):
            cell.number_format = dates
    return decided.line


def _later_strike(stored: Stored) -> dt.date | None:
    """資料庫的 Strike date 和 Trade date 都有值而且不同時（明日開盤價，#598）回傳 Strike date，否則 None。"""
    strike, trade = stored.columns.get("strike_date"), stored.columns.get("trade_date")
    return strike if isinstance(strike, dt.date) and trade is not None and strike != trade else None


def _price_fills(
    value: Callable[[str], Any],
    columns: Mapping[str, int],
    found: FillValues,
    empty: str,
    reasons: list[str],
    where: str,
    pending: str,
) -> list[_Fill]:
    """要回填價格的列：表上每檔標的依代號對到來源的價格；對不到或來源還沒有進場價（原因寫「還沒有 `pending`」）的
    那一檔不填。"""
    prices = {price.code.strip().upper(): price for price in found.prices}
    fills = []
    for i in range(1, UNDERLYING_SLOTS + 1):
        code = value(underlying_key(i))
        if code is None or code == empty:
            continue
        price = prices.get(str(code).strip().upper())
        if price is None:
            reasons.append(f"UL_{i} {code} {where}這檔沒有這個標的")
        elif price.initial is None:
            reasons.append(f"UL_{i} {code} {where}還沒有 {pending}")
        else:
            for col in PRICE_COLUMNS:
                amount = getattr(price, col)
                fills.append(_Fill(columns[price_key(i, col)], empty if amount is None else amount, overwrite=True))
    return fills


def _writable(sheet: Worksheet, row: int, column: int) -> Cell:
    """要寫的格子；在合併儲存格裡（左上角以外的格子不能寫）時先拆開那一塊。"""
    cell = sheet.cell(row=row, column=column)
    if isinstance(cell, MergedCell):
        merged = next(r for r in sheet.merged_cells.ranges if cell.coordinate in r)
        sheet.unmerge_cells(str(merged))
        cell = sheet.cell(row=row, column=column)
    return cell


def cell_text(value: Any) -> str:
    """格子 → 文字（TDCC、商品種類）；整數的浮點數不帶小數，空白是空字串。"""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def shown_value(value: Any) -> str:
    """原因裡的值：空值寫「空白」，日期寫 YYYY-MM-DD，數字不帶多餘的 0。"""
    if value is None:
        return "空白"
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)

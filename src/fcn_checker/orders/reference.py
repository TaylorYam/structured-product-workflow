"""參考條件表 adapter：多列表格，每列一檔商品（docs/checker/order-formats/reference-sheet.md）。

依格式設定把各列轉成標準欄位（`OrderRecord`），同時記下每個欄位的 Excel 欄名與儲存格位置，供核對結果與回填使用。
標準欄位名怎麼組（`underlying_{i}`、`underlying_{i}_{價格}`、`autocall_date_{n}`）只在這裡定義，規則用型別化的讀法。
只讀第一張工作表，表頭列依配對欄（TDCC Code）找；只檢查必要欄（缺少或重複 → 整批錯誤），其他欄一律略過（Issue #199）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from ..config import ReferenceFormat
from ..fields import PRICE_COLUMNS
from ..ingestion import IngestionError
from ..schema import OrderValue

SOURCE = "參考條件表"
OFFLINE_SHEET = "樣本清單"  # 離線建的列（`OrderRecord.offline`）儲存格位置用的工作表名稱
UNDERLYING_SLOTS = 5  # UL_1～UL_5
TABLE_FIRST_ROW = 2  # 程式排的表（`Table`）：第 1 列表頭、第 2 列起資料


def underlying_key(i: int) -> str:
    """第 i 檔標的代號的標準欄位（UL_i）。"""
    return f"underlying_{i}"


def price_key(i: int, col: str) -> str:
    """第 i 檔標的某價格的標準欄位；`col` 為 initial／strike／ki／ko（UL_i_進場價 等）。"""
    return f"underlying_{i}_{PRICE_COLUMNS[col]}"


def autocall_date_key(n: int) -> str:
    """第 n 期比價日的標準欄位（比價日_n）。"""
    return f"autocall_date_{n}"


def normalize_cell(v: Any) -> Any:
    """Excel 值標準化：數字轉 Decimal 並四捨五入到 9 位清除浮點尾數；日期轉 date；空字串轉 None。"""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(round(v, 9)))
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, str):
        s = v.strip()
        return s or None
    return v


def as_read(v: Any) -> Any:
    """值寫進 Excel 再讀回來的樣子（openpyxl：數字以 `%.16g` 寫、讀回 int 或 float；日期讀回 datetime；空字串讀回空白）。
    資料庫來源不經檔案建列時用（#445），讀到的值和 Excel 參考條件表一樣。"""
    if v is None or isinstance(v, bool):
        return v
    if v == "":
        return None  # openpyxl 不寫空字串，讀回來是空白格
    if isinstance(v, int | float | Decimal):
        text = format(float(v), ".16g")  # 同 openpyxl 的 "%.16g" % v（先轉成 float）
        return float(text) if any(c in text for c in ".Ee") else int(text)
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        return dt.datetime.combine(v, dt.time())
    return v


@dataclass(frozen=True)
class Table:
    """程式排好的參考條件表（資料庫來源，#445）：欄名與每列的值（照欄名順序），沒有檔案。"""

    headers: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]

    @classmethod
    def of(cls, fmt: ReferenceFormat, rows: Iterable[Mapping[str, Any]]) -> Table:
        """每列以標準欄位為鍵（沒有標準欄位的欄，例：UF、交易日期、分公司，以欄名為鍵）；欄照 `table_layout` 排，
        表上沒有值的欄空白。欄名翻譯只在這裡，資料庫來源只管標準欄位的值。"""
        headers = table_layout(fmt)

        def cell(row: Mapping[str, Any], header: str) -> Any:
            std = fmt.columns.get(header)
            return row.get(std) if std is not None else row.get(header)

        return cls(headers, tuple(tuple(cell(r, h) for h in headers) for r in rows))

    def workbook(self, title: str, date_format: str) -> Workbook:
        """記憶體中的活頁簿：第 1 列表頭、第 2 列起資料，值照寫進 Excel 再讀回來的樣子，日期用 `date_format`。
        核對結果檔與回報包照 Excel 參考條件表的方式排版（不存檔）。"""
        wb = Workbook()
        ws = wb.active
        ws.title = title
        ws.append(list(self.headers))
        for row in self.rows:
            ws.append([as_read(v) for v in row])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, dt.date):
                    cell.number_format = date_format
        return wb


def table_layout(fmt: ReferenceFormat) -> tuple[str, ...]:
    """程式排的表的欄（資料庫來源，#445）：TS、IIS、發行機構，匯入格式的欄（「TS/IIS完成檢核」除外），再來是格式設定
    其餘標準欄位的欄（依設定檔順序；同一標準欄位已經有欄的不重複）。設定檔加了新欄就自動排進來。"""
    names = headers_of(fmt)
    imp = fmt.import_format
    out = [names["checked_term_sheet"], names["checked_iis"], fmt.issuer_column]
    out.extend(c for c in imp.columns if c != imp.checked_column)
    covered = {fmt.columns[h] for h in out if h in fmt.columns}
    for header, std in fmt.columns.items():
        if std not in covered:
            out.append(header)
            covered.add(std)
    return tuple(out)


def header_names(fmt: ReferenceFormat) -> dict[str, list[str]]:
    """標準欄位 → 格式設定的全部 Excel 欄名，依宣告順序（例：currency → 承作幣別、計價幣別）。"""
    out: dict[str, list[str]] = {}
    for header, std in fmt.columns.items():
        out.setdefault(std, []).append(header)
    return out


def headers_of(fmt: ReferenceFormat) -> dict[str, str]:
    """標準欄位 → 格式設定的 Excel 欄名（同一標準欄位對到多個欄名時取先宣告的）。"""
    return {std: names[0] for std, names in header_names(fmt).items()}


@dataclass
class OrderRecord:
    """參考條件表的一列（核對規則的條件來源）：標準欄位 → 值、Excel 欄名與儲存格，一處完成。

    `fields` 只有這張表有的欄；`headers` 是格式設定宣告的全部欄名（表上缺的欄也查得到欄名，回填規則據此判斷）。
    必要欄缺少或重複時讀檔就整批錯誤，所以表上缺的只會是不是必要欄的欄（TS、IIS）。
    """

    row: int  # Excel 列號
    product_code: OrderValue
    issuer: OrderValue | None  # 表上沒有發行機構欄時為 None（不是必要欄）
    fields: dict[str, OrderValue]  # 標準欄位 → 值與來源儲存格（`OrderValue.column` 為 Excel 欄名）
    cells: dict[str, str]  # 標準欄位 → 儲存格位置（例：F4）
    headers: Mapping[str, str] = field(default_factory=dict)  # 標準欄位 → 格式設定的 Excel 欄名
    source: str = SOURCE  # 條件來源名稱，用在核對訊息

    def get(self, key: str) -> OrderValue | None:
        """標準欄位的值與來源；表上沒有這欄時為 None（值空白時是 value 為 None 的 OrderValue）。"""
        return self.fields.get(key)

    def has(self, key: str) -> bool:
        """表上有這一欄。"""
        return key in self.cells

    def cell(self, key: str) -> str | None:
        """儲存格位置（例：F4）；表上沒有這欄時為 None。"""
        return self.cells.get(key)

    def header(self, key: str) -> str | None:
        """格式設定給這個標準欄位的 Excel 欄名；格式設定沒有宣告時為 None。"""
        return self.headers.get(key)

    def underlying(self, i: int) -> OrderValue | None:
        """第 i 檔標的代號（UL_i）。"""
        return self.get(underlying_key(i))

    def price(self, i: int, col: str) -> OrderValue | None:
        """第 i 檔標的某價格；`col` 為 initial／strike／ki／ko。"""
        return self.get(price_key(i, col))

    def autocall_date(self, n: int) -> OrderValue | None:
        """第 n 期比價日（比價日_n）。"""
        return self.get(autocall_date_key(n))

    @property
    def underlying_slots(self) -> int:
        """格式設定有幾檔標的的價格欄（UL_1～UL_n）。"""
        suffix = f"_{PRICE_COLUMNS['initial']}"
        return sum(1 for key in self.headers if key.startswith("underlying_") and key.endswith(suffix))

    @classmethod
    def offline(
        cls,
        fmt: ReferenceFormat,
        values: Mapping[str, Any],
        *,
        row: int = 4,
        issuer: Any = None,
        sheet: str = OFFLINE_SHEET,
    ) -> OrderRecord:
        """不經 Excel 直接以標準欄位值建一列（測試與離線用）：有格式設定的每個標準欄位（取先宣告的欄名），
        沒給值的欄是空白格；儲存格依宣告順序從 A 欄起編號。選填欄也一定在：沒給 `risk_level` 時是空白的風險等級欄，
        RR 核對轉人工覆核（`order_missing`），不會退回審查標準的 RR4（#239）。"""
        fields: dict[str, OrderValue] = {}
        cells: dict[str, str] = {}
        code = OrderValue(None, f"{sheet}!?{row}", fmt.key_column)
        for col, (std, header) in enumerate(headers_of(fmt).items(), start=1):
            cell = f"{get_column_letter(col)}{row}"
            value = _code(values.get(std)) if header == fmt.key_column else values.get(std)
            fields[std] = OrderValue(value, f"{sheet}!{cell}", header)
            cells[std] = cell
            if header == fmt.key_column:
                code = OrderValue(value, f"{sheet}!{cell}", fmt.key_column)
        return cls(
            row,
            code,
            OrderValue(issuer, f"{sheet}!?{row}", fmt.issuer_column),
            fields,
            cells,
            headers_of(fmt),
        )


@dataclass
class ReferenceSheet:
    sheet: str  # 讀的工作表名稱（第一張工作表）
    rows: list[OrderRecord]
    # 表上沒有這個商品代號的原因（資料庫來源：資料庫沒有這檔、核對條件還沒完成，#68）；沒有原因時照一般的「找不到」
    absent: Mapping[str, str] = field(default_factory=dict)

    def find(self, product_code: str) -> list[OrderRecord]:
        return [r for r in self.rows if r.product_code.value == product_code]


def _code(v: object) -> str | None:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip() if v is not None else ""
    return s or None


@dataclass(frozen=True)
class SheetLayout:
    """參考條件表在活頁簿裡的位置：第一張工作表；表頭是前幾列裡有配對欄（TDCC Code）欄名的那一列，下一列起是資料。"""

    sheet: str
    header_row: int

    @property
    def first_data_row(self) -> int:
        return self.header_row + 1


def locate(wb: Workbook, fmt: ReferenceFormat) -> SheetLayout:
    """找出參考條件表的工作表與表頭列；找不到或不只一列像表頭時丟出 IngestionError（整批不核對）。"""
    ws = wb.worksheets[0]
    rows = [
        r
        for r, values in enumerate(ws.iter_rows(max_row=fmt.header_search_rows, values_only=True), start=1)
        if any(normalize_cell(v) == fmt.key_column for v in values)
    ]
    where = f"參考條件表第一張工作表「{ws.title}」"
    if not rows:
        raise IngestionError(
            "reference_header_missing",
            f"{where}的前 {fmt.header_search_rows} 列找不到「{fmt.key_column}」欄名，無法確定表頭在哪一列",
        )
    if len(rows) > 1:
        listed = "、".join(f"第 {r} 列" for r in rows)
        raise IngestionError(
            "reference_header_ambiguous", f"{where}的{listed}都有「{fmt.key_column}」欄名，無法確定哪一列是表頭"
        )
    return SheetLayout(ws.title, rows[0])


def header_columns(ws: Worksheet, layout: SheetLayout) -> dict[str, list[int]]:
    """表頭的欄名 → 欄號（由左到右；同名欄有多個欄號，無表頭的欄略過）。讀檔、核對結果檔與回報包共用。"""
    out: dict[str, list[int]] = {}
    for col in range(1, ws.max_column + 1):
        header = normalize_cell(ws.cell(row=layout.header_row, column=col).value)
        if header is not None:
            out.setdefault(str(header), []).append(col)
    return out


def load_reference_sheet(path: Path, fmt: ReferenceFormat) -> ReferenceSheet:
    if not path.is_file():
        raise IngestionError("reference_not_found", f"找不到參考條件表檔案：{path.name}")
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:
        raise IngestionError("reference_unreadable", f"參考條件表無法開啟（可能已損毀或不是 Excel）：{e}") from e
    return reference_sheet(wb, fmt)


def reference_sheet(wb: Workbook, fmt: ReferenceFormat) -> ReferenceSheet:
    """已開好的參考條件表（`data_only` 讀值）→ 每一列，同 `load_reference_sheet`；找不到表頭時丟 `IngestionError`。
    流程端自己開檔（`sp_workflow.file_tools.open_workbook`，讀不了時的用語在那裡，#719）再交給這裡。"""
    layout = locate(wb, fmt)
    ws = wb[layout.sheet]
    by_header = header_columns(ws, layout)
    rows = range(layout.first_data_row, ws.max_row + 1)
    return ReferenceSheet(layout.sheet, _records(fmt, layout.sheet, by_header, rows, lambda r, c: ws.cell(r, c).value))


def table_sheet(
    fmt: ReferenceFormat, title: str, table: Table, absent: Mapping[str, str] | None = None
) -> ReferenceSheet:
    """不經檔案，把排好的表（`Table`：第 1 列表頭、第 2 列起資料）讀成和 Excel 參考條件表一樣的列（資料庫來源，#445）。

    每格先換成寫進 Excel 再讀回來的樣子（`as_read`），所以讀到的值、欄名與儲存格位置都和以前「產生參考條件表檔案再讀」
    相同。`absent` 是表上沒有某個商品代號的原因。"""
    by_header: dict[str, list[int]] = {}
    for col, header in enumerate(table.headers, start=1):
        by_header.setdefault(header, []).append(col)

    def value(r: int, c: int) -> Any:
        return as_read(table.rows[r - TABLE_FIRST_ROW][c - 1])

    rows = range(TABLE_FIRST_ROW, TABLE_FIRST_ROW + len(table.rows))
    return ReferenceSheet(title, _records(fmt, title, by_header, rows, value), dict(absent or {}))


def _records(
    fmt: ReferenceFormat,
    sheet: str,
    by_header: Mapping[str, Sequence[int]],
    rows: Iterable[int],
    value: Callable[[int, int], Any],
) -> list[OrderRecord]:
    """表頭（欄名 → 欄號）與每格的值（`value(列, 欄)`）→ 每列一個 `OrderRecord`；必要欄有問題時整批錯誤。"""

    def ref(cell: str) -> str:
        return f"{sheet}!{cell}"

    problems = _column_problems(fmt, by_header)
    if problems:
        problem = f"參考條件表「{sheet}」{'；'.join(problems)}"
        raise IngestionError("reference_columns_invalid", f"{problem}，整批不核對", problem)
    std_cols = {fmt.columns[h]: cols[0] for h, cols in by_header.items() if h in fmt.columns}
    headers = {cols[0]: h for h, cols in by_header.items()}
    key_col = by_header[fmt.key_column][0]
    issuer_col = by_header[fmt.issuer_column][0] if fmt.issuer_column in by_header else None

    declared = headers_of(fmt)
    records: list[OrderRecord] = []
    for r in rows:
        code = _code(value(r, key_col))
        if code is None:
            continue  # 空白列
        issuer = None
        if issuer_col:
            issuer_v = normalize_cell(value(r, issuer_col))
            issuer = OrderValue(issuer_v, ref(f"{get_column_letter(issuer_col)}{r}"), fmt.issuer_column)
        fields: dict[str, OrderValue] = {}
        cells: dict[str, str] = {}
        for std, col in std_cols.items():
            cell = f"{get_column_letter(col)}{r}"
            raw = value(r, col)
            v = _code(raw) if col == key_col else normalize_cell(raw)
            fields[std] = OrderValue(v, ref(cell), headers[col])
            cells[std] = cell
        records.append(
            OrderRecord(
                r,
                OrderValue(code, ref(f"{get_column_letter(key_col)}{r}"), fmt.key_column),
                issuer,
                fields,
                cells,
                declared,
            )
        )
    return records


def _column_problems(fmt: ReferenceFormat, by_header: Mapping[str, Sequence[int]]) -> list[str]:
    """表頭（欄名 → 欄號）的必要欄問題：缺少必要欄、會讀到的欄（[columns] 的欄與發行機構）重複；沒有問題時為空。

    同一標準欄位的欄名（例：承作幣別、計價幣別）合起來算一欄：有一個就不缺，出現兩次以上就算重複。
    不在格式設定的欄一律不管。依匯入格式的欄位順序列出（不在匯入格式的 TS、IIS、發行機構排最後）。"""
    groups = [*header_names(fmt).values(), [fmt.issuer_column]]  # 每組是同一欄的各種欄名
    rank = {h: i for i, h in enumerate(fmt.import_format.columns)}
    ordered = sorted(groups, key=lambda hs: min(rank.get(h, len(rank)) for h in hs))
    optional = {*fmt.optional_columns, fmt.issuer_column}
    missing = [
        hs[0] + (f"（或 {'、'.join(hs[1:])}）" if len(hs) > 1 else "")
        for hs in ordered
        if not set(hs) <= optional and not any(h in by_header for h in hs)
    ]
    repeated = [
        "／".join(h for h in hs if h in by_header) for hs in ordered if sum(len(by_header.get(h, ())) for h in hs) > 1
    ]
    return [
        *([f"缺少必要欄：{'、'.join(missing)}"] if missing else []),
        *([f"欄名重複：{'、'.join(repeated)}"] if repeated else []),
    ]

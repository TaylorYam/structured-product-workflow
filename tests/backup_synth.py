"""備援核對（#613、#683）的虛構資料：用程式現建的小型備援檔（信箱、評等）與貼上的交易明細、起單建檔。資料全部虛構。

- `write_backup`：備援檔，信箱、評等兩頁。`legacy=True` 另寫以前的交易明細、起單建檔、BBG_DATA、日股開盤(需要再貼)
  四頁（內容故意寫壞：舊備援檔照樣讀、不讀這幾頁）。
- `trades_text`、`orders_text`：從 Excel 複製出來的樣子（tab 分隔、畫面顯示的字：日期 `2026/10/15`、金額千分位、
  UF 百分比、會計格式前後的空白）。交易明細照 `db_synth.trade` 的欄，起單建檔照 `order_synth.sheet_line` 的欄，
  同一份資料也能寫成單獨的每日更新與起單建檔，比對兩邊讀出來的值。
- `xml_spreadsheet`：Excel 放在剪貼簿的 XML Spreadsheet（格子存的值），測 `backup_paste.xml_text`。
- `grid_trades_text`、`grid_orders_text`：準備頁固定表頭的表格要貼的資料列（不含表頭，#704）。
- `write_pasted`：把兩份貼上內容存進資料夾（同備援視窗按「開始準備」時，`backup_batch.save`）。
股價不在備援檔（#682，見 `price_synth`）。
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import openpyxl

from db_synth import PRICE_DATE, price, trade
from order_synth import HEADERS as ORDER_HEADERS
from order_synth import A, B, sheet_line
from sp_workflow import backup_batch, backup_paste
from sp_workflow.backup_book import MAILBOX_HEADERS, MAILBOX_SHEET, RATING_HEADERS, RATING_SHEET
from sp_workflow.daily_import import PRICE_CSV_HEADERS, PRICE_HEADERS, TRADE_HEADERS

LEGACY_TRADE_SHEET = "交易明細"  # #683 以前的備援檔才有的分頁
LEGACY_ORDER_SHEET = "起單建檔"
LEGACY_PRICE_SHEET = "BBG_DATA"  # #682 以前的股價分頁
LEGACY_OPEN_SHEET = "日股開盤(需要再貼)"
AMOUNT_HEADERS = frozenset(("金額",))  # 交易清單用會計格式（千分位）顯示的欄
PERCENT_HEADERS = frozenset(("UF",))  # 交易清單用百分比顯示的欄


def person(name: str = "Amy", email: str = "amy@example.com", unit: str | None = "北區", cc=None, aliases=None):
    return (name, email, unit, cc, aliases)


def rating(issuer="XBANK", role="發行機構", name="虛構銀行", sp="A+", moodys="A1", fitch="A", day=None):
    return (issuer, role, name, sp, moodys, fitch, day)


TRADES = [trade(A, "Amy", "北區", 1), trade(B, "Bob", "南區", 2, fc2="Amy")]
ORDER_LINES = [
    sheet_line(A),
    sheet_line(B, {"Currency": "JPY", "BBG Code 1": "1111 JT", "BBG Code 2": None, "期初價格": "明日開盤價"}),
]
PEOPLE = [person(), person("Bob", "bob@example.com", None, "是", "Bobby、B. Lin")]
RATINGS = [rating(), rating(role="保證機構", name="虛構控股", sp="A", moodys=None, fitch=None)]


def write_backup(
    path: Path,
    *,
    people: Sequence[tuple] = PEOPLE,
    ratings: Sequence[tuple] = RATINGS,
    names: Mapping[str, str] | None = None,
    drop: Sequence[str] = (),
    headers: Mapping[str, Sequence[str]] | None = None,
    hidden: Sequence[str] = (),
    legacy: bool = False,
) -> Path:
    """寫一份虛構的備援檔（信箱、評等），分頁用正式名稱、`hidden` 的分頁隱藏。`names` 換分頁名稱、`drop` 拿掉分頁、
    `headers` 換某一頁的表頭（鍵都是分頁）；`legacy` 另寫以前的四頁（內容故意寫壞：讀了就會整份不讀）。"""
    names = dict(names or {})
    headers = dict(headers or {})
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    if legacy:  # 舊備援檔的四頁：表頭不對、C1 不是日期，以前的讀法會整份不讀
        wb.create_sheet(LEGACY_TRADE_SHEET).append(["不是交易明細的表頭"])
        wb.create_sheet(LEGACY_ORDER_SHEET).append(["不是起單建檔的表頭"])
        bbg = wb.create_sheet(LEGACY_PRICE_SHEET)
        bbg.append([None, "=TODAY()", "不是日期"])
        bbg.append([None, *PRICE_HEADERS])
        bbg.append([])
        bbg.append([None, *price("AAA UW")])
        opening = wb.create_sheet(LEGACY_OPEN_SHEET)
        opening.append(list(PRICE_CSV_HEADERS))
        opening.append([PRICE_DATE, "1111 JT", "虛構公司", None, 1234.5, None, None, "JPY", None])
    for key, default, rows in ((MAILBOX_SHEET, MAILBOX_HEADERS, people), (RATING_SHEET, RATING_HEADERS, ratings)):
        if key in drop:
            continue
        ws = wb.create_sheet(names.get(key, key))
        ws.append(list(headers.get(key, default)))
        for row in rows:
            ws.append(list(row))
    for key in hidden:
        if key not in drop:
            wb[names.get(key, key)].sheet_state = "hidden"
    wb.save(path)
    return path


# ---------- 從 Excel 複製出來的字 ----------


def shown(value: object, header: str = "") -> str:
    """Excel 畫面顯示的字（複製出來的樣子）：日期 `2026/10/15`；交易清單的金額千分位、UF 百分比；數字照存的位數
    （合成資料不靠四捨五入）；會計格式的數字前後有空白。"""
    if value is None:
        return ""
    if isinstance(value, dt.datetime | dt.date):
        return f"{value.year}/{value.month}/{value.day}"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float | Decimal):
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        if header in PERCENT_HEADERS:
            return f"{format((number * 100).normalize(), 'f')}%"
        if header in AMOUNT_HEADERS:
            return f" {number:,} "
        return f" {format(number, 'f')} " if isinstance(value, float) else str(value)
    return str(value)


def paste_text(rows: Sequence[Sequence[str]]) -> str:
    """一列一列的字 → Excel 複製出來的 tab 分隔文字（換行 `\\r\\n`，含 tab、換行、引號的格子加引號）。"""
    out = io.StringIO()
    csv.writer(out, dialect="excel-tab", lineterminator="\r\n").writerows(rows)
    return out.getvalue()


def trade_rows(trades: Sequence[Mapping] = TRADES, headers: Sequence[str] = TRADE_HEADERS) -> list[list[object]]:
    """交易明細的格子（第 1 列表頭）。"""
    return [list(headers), *([row.get(h) for h in headers] for row in trades)]


def order_rows(
    order_lines: Sequence[Mapping[str, object]] = ORDER_LINES, headers: Sequence[str] = ORDER_HEADERS
) -> list[list[object]]:
    """起單建檔的格子（第 1 列表頭；同從真的起單建檔 B2 起往右下選）。"""
    keys = [h.strip() for h in headers]
    return [list(headers), *([line.get(key) for key in keys] for line in order_lines)]


def trades_text(trades: Sequence[Mapping] = TRADES, headers: Sequence[str] = TRADE_HEADERS) -> str:
    rows = trade_rows(trades, headers)
    return paste_text([rows[0], *([shown(v, h) for v, h in zip(row, headers, strict=True)] for row in rows[1:])])


def orders_text(
    order_lines: Sequence[Mapping[str, object]] = ORDER_LINES, headers: Sequence[str] = ORDER_HEADERS
) -> str:
    rows = order_rows(order_lines, headers)
    return paste_text([rows[0], *([shown(v) for v in row] for row in rows[1:])])


def grid_trades_text(trades: Sequence[Mapping] = TRADES) -> str:
    """準備頁「交易明細」表格要貼的：只有資料列（不含表頭），欄照新版面（#704）。"""
    rows = trade_rows(trades)
    return paste_text([[shown(v, h) for v, h in zip(row, rows[0], strict=True)] for row in rows[1:]])


def grid_orders_text(order_lines: Sequence[Mapping[str, object]] = ORDER_LINES) -> str:
    """準備頁「起單建檔」表格要貼的：只有資料列，欄照現行起單建檔的 28 欄（`backup_paste.ORDER_COLUMNS`，#704）。"""
    rows = order_rows(order_lines, backup_paste.ORDER_COLUMNS)
    return paste_text([[shown(v) for v in row] for row in rows[1:]])


def write_pasted(
    folder: Path,
    *,
    trades: Sequence[Mapping] = TRADES,
    order_lines: Sequence[Mapping[str, object]] = ORDER_LINES,
    trade_headers: Sequence[str] = TRADE_HEADERS,
    order_headers: Sequence[str] = ORDER_HEADERS,
) -> tuple[Path, Path]:
    """兩份貼上內容存進 `folder`（同備援視窗按「開始準備」），回傳 (交易明細檔, 起單建檔檔)。"""
    folder.mkdir(parents=True, exist_ok=True)
    return backup_batch.save(folder, trades_text(trades, trade_headers), orders_text(order_lines, order_headers))


# ---------- 剪貼簿的 XML Spreadsheet ----------

_XML_HEAD = (
    '<?xml version="1.0"?>\r\n<?mso-application progid="Excel.Sheet"?>\r\n'
    '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:o="urn:schemas-microsoft-com:office:office"'
    ' xmlns:x="urn:schemas-microsoft-com:office:excel" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"'
    ' xmlns:html="http://www.w3.org/TR/REC-html40">\r\n <Styles><Style ss:ID="Default"/></Styles>\r\n'
    ' <Worksheet ss:Name="工作表1">\r\n  <Table>\r\n'
)
_XML_TAIL = "  </Table>\r\n </Worksheet>\r\n</Workbook>\r\n"


def _xml_cell(value: object, index: int | None) -> str:
    at = f' ss:Index="{index}"' if index is not None else ""
    if isinstance(value, bool):
        data = f'<Data ss:Type="Boolean">{int(value)}</Data>'
    elif isinstance(value, int | float | Decimal):
        data = (
            f'<Data ss:Type="Number">{value!r}</Data>'
            if isinstance(value, float)
            else f'<Data ss:Type="Number">{value}</Data>'
        )
    elif isinstance(value, dt.datetime | dt.date):
        when = value if isinstance(value, dt.datetime) else dt.datetime.combine(value, dt.time())
        data = f'<Data ss:Type="DateTime">{when.isoformat()}.000</Data>'
    else:
        data = f'<Data ss:Type="String">{escape(str(value))}</Data>'
    return f"<Cell{at}>{data}</Cell>"


def xml_spreadsheet(rows: Sequence[Sequence[object]]) -> bytes:
    """Excel 複製 `rows` 時放進剪貼簿的 XML Spreadsheet（格子存的值；空白格省略、下一格寫 ss:Index，同 Excel），
    結尾有 NUL（同剪貼簿的資料）。"""
    lines = []
    for row in rows:
        cells, skipped = [], False
        for column, value in enumerate(row, 1):
            if value is None:
                skipped = True
                continue
            cells.append(_xml_cell(value, column if skipped else None))
            skipped = False
        lines.append(f"   <Row>{''.join(cells)}</Row>\r\n")
    return (_XML_HEAD + "".join(lines) + _XML_TAIL).encode("utf-8") + b"\0"

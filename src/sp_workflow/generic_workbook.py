"""回填通用直接寫回 ELN 通用工作簿（#691）：依這批每檔的交易日找當月 `ELN待建檔_yyyymm` 分頁，以「交易日期＋TDCC Code」
交叉比對找出這批的列，用 `generic_backfill` 的每格決策回填，安全寫回原檔（`.xlsm`／`.xlsx`）。

正式視窗（`window_actions.fill_generic_workbook`）與備援視窗（#690，`backup_source.fill_generic_workbook`）都是一次呼叫
`write_back`（#724）：這批的 TDCC（`batch_products`，批次資料夾的準備清單）、交易日兩邊的來源（`TradeDateSource`）與
回填值的來源（`ValueSource`）由呼叫端傳入，「取兩邊 → 判斷一致 → 寫回 → 合併說明與無法確認的檔」都在這裡，
不問作業人員日期。

- 交易日：每檔要交易明細的交易日（每一列）和起單建檔的 Trade date 一致，才用這個日期。有任何一檔兩邊不同：整份不寫、
  列出是哪幾檔與兩邊各是哪天。缺其中一邊的檔：這檔不回填，列在完成訊息（`notes`，排在最前面）與結果表
  （`GenericReceipt.unconfirmed`，標成問題），其他檔照做；這批每一檔都缺時才報錯、整份不寫。交易日來源有兩個實作：
  正式視窗取資料庫（`DatabaseTradeDates`：`workflow.trade_row`、`workflow.product.trade_date`），備援視窗取批次資料夾
  存下來的貼上內容（`backup_source.PastedTradeDates`）。
- 找分頁：這批交易日的年月 → `ELN待建檔_yyyymm`；跨月時每張都處理，缺任何一張整份不寫。其他分頁不讀也不動。
- 表頭：分頁前 `header_search_rows` 列裡同時有 `TDCC Code`（參考條件表格式的 `key_column`）與 `交易日期` 的那一列，
  不假設在第幾列；表頭以上的列不動。欄位只依欄名對（參考條件表格式的欄名，`generic_backfill.find_columns`），
  不看欄位字母或位置；缺回填要用的欄整份不寫。
- 選列：`TDCC Code` 是這批的一檔、`交易日期`（日期格、文字或數字，例：2026/12/11、2026-12-11、20261211）是那一檔
  自己的交易日。同一個交易日期＋TDCC 有好幾列（同一張或不同分頁）時都不填，原因寫出來；這批的 TDCC 找不到列、
  交易日期是這批交易日但 TDCC 不是這批那天的列，都列在 `notes`。
- 每格：`generic_backfill.decide_row`（純函式，同舊格式另存的 `fill_row`），規則不另訂；合併儲存格與錯誤值的讀法同
  openpyxl。表上是公式的格子照樣寫成值（使用者決定，#691），覆寫的格子另外列出。
  共用公式（shared formula）的格子被覆寫時，同一組其他格展開成各自的公式（依位置平移參照），其他列的公式不變；
  有公式被覆寫時拿掉 calcChain（Excel 開檔時自己重建），Excel 才不會要求修復。陣列公式的範圍內不寫，整份不寫。

安全寫回（不用 openpyxl 存整份、不用 Excel COM）：
- 只讀 zip 裡的 workbook、關聯檔、sharedStrings、styles 與要處理的分頁 XML；回填值直接改進分頁 XML 裡那幾個 `<c>`
  （文字寫成 inline string，不動 sharedStrings；數字、日期寫 `<v>`；樣式沿用格子原本的 `s`，日期格不是日期格式時沿用
  同一欄、再來是這張表其他日期格的樣式，都沒有才在 styles 加一個「原樣式＋短日期」的格式）。拆開的合併儲存格同時
  從 `<mergeCells>` 拿掉。workbook.xml 的 `calcPr` 加 `fullCalcOnLoad="1"`，Excel 開檔時重算引用回填格的公式。
- 其他 zip 成員（VBA、其他分頁、外部連結、圖形、表單控制項、註解、定義名稱…）內容逐位元組保留，順序與壓縮方式不變；
  只有公式被覆寫時，calcChain 連同它在 workbook 關聯檔與 `[Content_Types].xml` 的登記一起拿掉。
- 先寫到同資料夾的暫存檔，重開檢查（zip 完整、成員與順序相同、沒改的成員內容相同、改過的 XML 讀得了、寫的格子讀回來
  是要寫的值），再確認原檔在這段期間沒被改過，才用 `os.replace` 取代原檔；任何一步失敗原檔不動、暫存檔刪掉。
  不另留備份：只填空白格（價格欄覆寫照原規則），結果表逐檔列出回填格數與原因。
- 開工前與取代時都檢查檔案有沒有被鎖住（無法以寫入方式開啟、取代失敗）：
  丟 `WorkbookLockedError`（訊息只寫檔名），什麼都不寫。不看 Excel 的 `~$` 鎖定檔（原因見 `_ensure_writable`）。
- 沒有要寫的格子時不重寫檔案。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import os
import posixpath
import re
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, unescape

from openpyxl.cell.cell import ERROR_CODES
from openpyxl.formula.translate import Translator
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, from_excel, to_excel
from openpyxl.worksheet.cell_range import CellRange

from fcn_checker.orders.reference import normalize_cell
from sp_workflow.check_terms import TradeRow, stored_trades
from sp_workflow.generic_backfill import (
    GenericBackfillError,
    GenericLine,
    GenericReceipt,
    ValueSource,
    cell_text,
    decide_row,
    find_columns,
    shown_value,
)
from sp_workflow.preparation import LIST_NAME
from sp_workflow.product_store import Stored, read_many
from sp_workflow.returning import ReturnError, batch_tdccs

if TYPE_CHECKING:
    import psycopg

    from fcn_checker.config import ReferenceFormat

SHEET_PREFIX = "ELN待建檔_"
TRADE_DATE = "交易日期"  # 選列用的欄（程式不寫它）

# 這批每檔（依順序）→ (起單建檔的 Trade date, 交易明細每一列的交易日)，或缺其中一邊時無法確認的原因
TradeDateSides = Mapping[str, tuple[dt.date, Iterable[dt.date]] | str]

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_EAST_ASIAN_DATES = frozenset((*range(27, 37), *range(50, 59)))  # 中日韓語系 Excel 內建的日期格式編號
_SHORT_DATE = 14  # 內建短日期格式（styles 沒有可沿用的日期格式時用）
_TEXT_DATE = re.compile(r"(\d{4})\s*[/\-.年]\s*(\d{1,2})\s*[/\-.月]\s*(\d{1,2})\s*日?(?:\s.*)?")
_PACKED_DATE = re.compile(r"(\d{4})(\d{2})(\d{2})")
_MAX_SERIAL = 2958466  # Excel 日期序號上限（9999-12-31 的下一天）


class WorkbookLockedError(GenericBackfillError):
    """通用工作簿開著或被鎖住：什麼都沒寫（訊息只寫檔名）。"""


def month_sheet(day: dt.date) -> str:
    """交易日所在月份的分頁名稱（例：2026-12-11 → ELN待建檔_202612）。"""
    return f"{SHEET_PREFIX}{day:%Y%m}"


def has_month_sheets(path: Path) -> bool:
    """這份 Excel 有沒有 `ELN待建檔_` 開頭的分頁（有：直接寫回通用工作簿；沒有：舊的回補格式另存流程）。讀不了時 False。"""
    try:
        with zipfile.ZipFile(path) as z:
            workbook = _workbook_part(z.read)
            names = _sheet_targets(z.read, workbook)
    except Exception:
        return False
    return any(name.startswith(SHEET_PREFIX) for name in names)


def batch_products(folder: Path, *, full_path: bool) -> list[str]:
    """這批：批次資料夾 `folder` 準備清單上的 TDCC（`returning.batch_tdccs`，兩個視窗相同）。讀不了或沒有 TDCC 時丟
    `GenericBackfillError`，整份不寫。`full_path` 是準備清單的錯誤訊息怎麼寫：正式視窗照原訊息（`str(exc)`），
    備援視窗只寫檔名（`ReturnError.brief`，#694）；兩個視窗刻意不同。"""
    try:
        tdccs = batch_tdccs(folder)
    except ReturnError as exc:
        why = str(exc) if full_path else exc.brief or f"讀不了準備清單 {LIST_NAME}"
        raise GenericBackfillError(f"{why}；這批的 TDCC 從批次資料夾的準備清單找，整份不寫") from exc
    if not tdccs:
        raise GenericBackfillError("批次資料夾的準備清單沒有 TDCC，不知道這批是哪幾檔，整份不寫")
    return tdccs


class TradeDateSource(Protocol):
    """這批每檔的交易日兩邊從哪裡來（#724）：`sides` 回傳這批每檔（依順序）→ (起單建檔的 Trade date,
    交易明細每一列的交易日)，或缺其中一邊時無法確認的原因。正式視窗取資料庫（`DatabaseTradeDates`），
    備援視窗取批次資料夾存下來的貼上內容（`backup_source.PastedTradeDates`，#690）。"""

    def sides(self, tdccs: Sequence[str]) -> TradeDateSides: ...


class DatabaseTradeDates:
    """交易日取資料庫（正式視窗，#691）：交易明細的交易日（`workflow.trade_row`）與起單建檔的 Trade date
    （`workflow.product.trade_date`）。"""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def sides(self, tdccs: Sequence[str]) -> TradeDateSides:
        return database_sides(tdccs, read_many(self.conn, tdccs), stored_trades(self.conn, tdccs))


def database_sides(
    tdccs: Sequence[str], stored: Mapping[str, Stored], trades: Mapping[str, Sequence[TradeRow]]
) -> TradeDateSides:
    """這批每檔（依順序）→ (資料庫起單建檔的 Trade date, 交易明細每一列的交易日)，或缺其中一邊（資料庫沒有這檔、
    Trade date 空白、還沒有交易明細）時的原因。"""
    found: dict[str, tuple[dt.date, Iterable[dt.date]] | str] = {}
    for tdcc in dict.fromkeys(tdccs):
        product = stored.get(tdcc)
        order_day = None if product is None else product.columns.get("trade_date")
        trade_days = [t.trade_date for t in trades.get(tdcc, ())]
        if product is None:
            found[tdcc] = "資料庫沒有這檔"
        elif not isinstance(order_day, dt.date) or not trade_days:
            lacks = "、".join(
                what
                for what, ok in (
                    ("起單建檔的 Trade date", isinstance(order_day, dt.date)),
                    ("交易明細", bool(trade_days)),
                )
                if not ok
            )
            found[tdcc] = f"沒有{lacks}"
        else:
            found[tdcc] = (order_day, trade_days)
    return found


def write_back(
    path: Path, tdccs: Sequence[str], dates: TradeDateSource, values: ValueSource, fmt: ReferenceFormat
) -> GenericReceipt:
    """回填通用直接寫回 ELN 通用工作簿 `path`（原檔）一次做完（#724，正式與備援視窗共用）：這批 `tdccs` 每檔的交易日
    向 `dates` 要兩邊、判斷一致（`_agree_trade_dates`），以一致的日期選列、回填值取 `values`（`_backfill_workbook`），
    交易日的說明排在完成訊息最前面，缺其中一邊的檔放進 `GenericReceipt.unconfirmed`（#694）。

    有任何一檔兩邊不同、每一檔都缺其中一邊、找不到分頁、表頭、缺欄、檔案被鎖住時丟 `GenericBackfillError`，什麼都不寫。"""
    sides = dates.sides(tdccs)
    batch, notes = _agree_trade_dates(sides)
    receipt = _backfill_workbook(values, path, batch, fmt)
    return replace(receipt, notes=(*notes, *receipt.notes), unconfirmed=_unconfirmed(sides))


def _agree_trade_dates(found: TradeDateSides) -> tuple[dict[str, dt.date], tuple[str, ...]]:
    """這批每一檔 → 兩邊相同的那個日期，以及給作業人員看的說明。

    - 有任何一檔兩邊不同（或交易明細的列之間不同）：丟 `GenericBackfillError`，整份不寫，列出是哪幾檔、兩邊各是哪天。
    - 缺其中一邊：這檔不回填，列在說明；每一檔都缺時丟錯。"""
    agreed: dict[str, dt.date] = {}
    differ: list[str] = []
    missing: list[str] = []
    for tdcc, sides in found.items():
        if isinstance(sides, str):
            missing.append(f"{tdcc}（{sides}）")
            continue
        order_day = sides[0]
        trade_days = sorted(set(sides[1]))
        if trade_days != [order_day]:
            shown = "、".join(day.isoformat() for day in trade_days)
            differ.append(f"{tdcc}（交易明細 {shown}，起單建檔 {order_day.isoformat()}）")
        else:
            agreed[tdcc] = order_day
    if differ:
        raise GenericBackfillError(
            f"這批有 {len(differ)} 檔交易明細的交易日和起單建檔的 Trade date 不同：{'、'.join(differ)}。"
            "整份不寫，請先更正後再按一次"
        )
    if not agreed:
        raise GenericBackfillError(
            f"這批 {len(missing)} 檔都無法確認交易日（交易明細和起單建檔要都有、而且相同）：{'、'.join(missing)}。整份不寫"
        )
    notes = (
        (
            f"這批有 {len(missing)} 檔無法確認交易日（交易明細和起單建檔要都有、而且相同），沒有回填：{'、'.join(missing)}",
        )
        if missing
        else ()
    )
    return agreed, notes


def _unconfirmed(found: TradeDateSides) -> tuple[tuple[str, str], ...]:
    """缺其中一邊、無法確認交易日而沒有回填的檔：(TDCC, 原因)，依順序；結果表各列一列、標成問題（#694）。
    只是列出來，哪幾檔回填不變（`_agree_trade_dates`）。"""
    return tuple((tdcc, why) for tdcc, why in found.items() if isinstance(why, str))


def _backfill_workbook(
    values: ValueSource,
    path: Path,
    batch: Mapping[str, dt.date],
    fmt: ReferenceFormat,
) -> GenericReceipt:
    """回填 ELN 通用工作簿 `path`（原檔）裡 `TDCC Code` 是 `batch` 的一檔、`交易日期` 是那一檔的交易日（`batch` 的值）的列，
    回填值取 `values`；回傳每列的結果（依分頁、列的順序）。找不到分頁、表頭、缺欄、檔案被鎖住時丟
    `GenericBackfillError`，什麼都不寫。"""
    path = Path(path)
    batch = {tdcc.strip(): day for tdcc, day in batch.items() if tdcc and tdcc.strip()}
    if not batch:
        raise GenericBackfillError("沒有這批的 TDCC 與交易日，不知道要回填哪幾列，整份不寫")
    days = sorted(set(batch.values()))
    _ensure_writable(path)
    raw = _read_bytes(path)
    package = _Package.load(path.name, raw)
    sheets = [_SheetPart.load(package, name, fmt) for name in _month_sheets(package, days)]

    groups: dict[tuple[dt.date, str], list[tuple[_SheetPart, int]]] = defaultdict(list)
    others: list[tuple[_SheetPart, int]] = []  # 交易日期是這批的交易日、但 TDCC 不是這批那天的列
    for sheet in sheets:
        for row, day, tdcc in sheet.dated_rows(set(days)):
            if batch.get(tdcc) == day:
                groups[(day, tdcc)].append((sheet, row))
            elif tdcc:
                others.append((sheet, row))
    found = values.read(sorted({tdcc for (_, tdcc), hits in groups.items() if len(hits) == 1}))

    placed: list[tuple[int, int, GenericLine]] = []  # （分頁順序, 列號, 結果）
    order = {id(sheet): n for n, sheet in enumerate(sheets)}
    for (day, tdcc), hits in groups.items():
        sheet, row = hits[0]
        if len(hits) > 1:
            line = GenericLine(
                tdcc,
                sheet.product(row),
                0,
                (f"交易日期 {day.isoformat()}、TDCC {tdcc} 有 {len(hits)} 列（{_places(hits)}），不回填",),
            )
        else:
            line = sheet.fill(row, tdcc, found.get(tdcc, values.missing), values.name, fmt)
        placed.append((order[id(sheet)], row, line))
    lines = tuple(line for _, _, line in sorted(placed, key=lambda p: (p[0], p[1])))

    notes = []
    absent = [tdcc for tdcc in sorted(batch) if (batch[tdcc], tdcc) not in groups]
    if absent:
        listed = "、".join(f"{tdcc}（{batch[tdcc].isoformat()}）" for tdcc in absent)
        notes.append(f"這批有 {len(absent)} 檔在通用工作簿找不到交易日期＋TDCC 相符的列：{listed}")
    if others:
        notes.append(f"有 {len(others)} 列沒回填：交易日期是這批的交易日，但 TDCC 不是這批那天的（{_places(others)}）")
    if any(sheet.writes or sheet.unmerged for sheet in sheets):
        _save(path, raw, package, sheets)
    else:
        notes.append("沒有要寫的格子，通用工作簿沒有改")
    return GenericReceipt(path, lines, tuple(s.name for s in sheets), tuple(days), tuple(notes))


def _places(hits: Sequence[tuple[_SheetPart, int]], shown: int = 10) -> str:
    """「分頁」第 n 列、…（最多列 `shown` 個，其他寫「等」）。"""
    listed = "、".join(f"「{sheet.name}」第 {row} 列" for sheet, row in hits[:shown])
    return listed + ("等" if len(hits) > shown else "")


# ---------- 檔案鎖定與讀檔 ----------


def _ensure_writable(path: Path) -> None:
    """開工前檢查：檔案在、能以寫入方式開啟；不行時丟錯，什麼都不寫。

    不看 `~$` 鎖定檔：公槽上 Excel 當掉或斷線後常留著，沒人開也會擋住（#713）；Excel 開著時以寫入方式開啟本來就會失敗。
    """
    name = path.name
    if not path.is_file():
        raise GenericBackfillError(f"找不到 {name}，整份不寫")
    try:
        with open(path, "r+b"):
            pass
    except OSError:
        raise WorkbookLockedError(
            f"{name} 現在無法寫入（可能有人用 Excel 開著，或檔案是唯讀），沒有寫入；請確認沒有人開著這份檔後再按一次"
        ) from None


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise WorkbookLockedError(f"{path.name} 讀不了（可能有人開著），沒有寫入") from None


def _workbook_part(read: Any) -> str:
    """zip 裡 workbook.xml 的路徑（套件關聯檔的 officeDocument）。"""
    root = ET.fromstring(read("_rels/.rels"))
    for rel in root.iter(f"{_PKG}Relationship"):
        if rel.get("Type", "").endswith("/officeDocument"):
            return _resolve("", rel.get("Target", ""))
    raise KeyError("officeDocument")


def _rels_of(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _resolve(base: str, target: str) -> str:
    """關聯檔的 Target → zip 裡的路徑（`/` 開頭是套件根目錄，否則相對於來源那一層）。"""
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(base, target))


def _targets(read: Any, part: str) -> dict[str, tuple[str, str]]:
    """一個部件的關聯：Id → (Type, zip 路徑)（外部連結的 Target 不解析）。"""
    root = ET.fromstring(read(_rels_of(part)))
    base = posixpath.dirname(part)
    return {
        rel.get("Id", ""): (rel.get("Type", ""), _resolve(base, rel.get("Target", "")))
        for rel in root.iter(f"{_PKG}Relationship")
        if rel.get("TargetMode") != "External"
    }


def _sheet_targets(read: Any, workbook: str) -> dict[str, str]:
    """分頁名稱 → 分頁 XML 的 zip 路徑（依活頁簿裡的順序）。"""
    rels = _targets(read, workbook)
    root = ET.fromstring(read(workbook))
    out = {}
    for sheet in root.iter(f"{_MAIN}sheet"):
        rel = rels.get(sheet.get(f"{_REL}id", ""))
        if rel is not None:
            out[sheet.get("name", "")] = rel[1]
    return out


@dataclass
class _Package:
    """讀進記憶體的 zip：成員原樣（順序、內容）與回填要用的活頁簿資訊。"""

    name: str  # 檔名（錯誤訊息用）
    infos: list[zipfile.ZipInfo]
    parts: dict[str, bytes]
    workbook: str
    sheets: dict[str, str]
    epoch: dt.datetime
    strings: list[str]
    styles: str | None
    date_styles: frozenset[int]
    changed: dict[str, bytes] = field(default_factory=dict)  # 要寫回的成員
    removed: set[str] = field(default_factory=set)  # 拿掉的成員（公式被覆寫時的 calcChain）
    _date_xf: dict[int, int] = field(default_factory=dict)  # 原樣式 → 加上的日期樣式（styles 沒有可沿用的日期格式時）

    @classmethod
    def load(cls, name: str, raw: bytes) -> _Package:
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                infos = z.infolist()
                parts = {info.filename: z.read(info) for info in infos}
        except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
            raise GenericBackfillError(f"{name} 打不開（可能已損毀、加密或不是 Excel 活頁簿），整份不寫") from None
        read = parts.__getitem__
        try:
            workbook = _workbook_part(read)
            sheets = _sheet_targets(read, workbook)
            root = ET.fromstring(read(workbook))
            rels = _targets(read, workbook).values()
        except (KeyError, ET.ParseError):
            raise GenericBackfillError(f"{name} 不像 Excel 活頁簿（讀不到活頁簿或分頁清單），整份不寫") from None
        props = root.find(f"{_MAIN}workbookPr")
        epoch = (
            CALENDAR_MAC_1904
            if props is not None and props.get("date1904", "").lower() in ("1", "true")
            else CALENDAR_WINDOWS_1900
        )
        strings_part = next((p for t, p in rels if t.endswith("/sharedStrings")), None)
        styles = next((p for t, p in rels if t.endswith("/styles")), None)
        strings = _shared_strings(parts[strings_part]) if strings_part in parts else []
        dates = _date_styles(parts[styles]) if styles in parts else frozenset()
        return cls(name, infos, parts, workbook, sheets, epoch, strings, styles if styles in parts else None, dates)

    def date_xf(self, base: int) -> int:
        """styles 沒有可沿用的日期格式時：加一個「樣式 `base`＋短日期」的格式（同一個 base 只加一次），回傳它的索引。"""
        if base in self._date_xf:
            return self._date_xf[base]
        broken = GenericBackfillError(f"{self.name} 的樣式表看不懂，寫不了日期格，整份不寫")
        if self.styles is None:
            raise broken
        xml = self.changed.get(self.styles, self.parts[self.styles]).decode("utf-8")
        block = re.search(r"(<cellXfs\b[^>]*>)(.*?)</cellXfs>", xml, re.S)
        if block is None:
            raise broken
        xfs = [m.group(0) for m in re.finditer(r"<xf\b[^>]*?(?:/>|>.*?</xf>)", block.group(2), re.S)]
        template = xfs[base] if base < len(xfs) else '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
        opening = re.match(r"<xf\b[^>]*?(?=/?>)", template)
        assert opening is not None
        attrs = re.sub(r'\s(?:numFmtId|applyNumberFormat)="[^"]*"', "", opening.group(0))
        clone = f'{attrs} numFmtId="{_SHORT_DATE}" applyNumberFormat="1"{template[opening.end() :]}'
        head = re.sub(r'count="\d+"', f'count="{len(xfs) + 1}"', block.group(1))
        xml = f"{xml[: block.start()]}{head}{block.group(2)}{clone}</cellXfs>{xml[block.end() :]}"
        self.changed[self.styles] = xml.encode("utf-8")
        self._date_xf[base] = len(xfs)
        self.date_styles = self.date_styles | {len(xfs)}
        return len(xfs)


def _shared_strings(data: bytes) -> list[str]:
    root = ET.fromstring(data)
    return [_inline_text(si) for si in root.iter(f"{_MAIN}si")]


def _inline_text(element: ET.Element) -> str:
    """`<si>`／`<is>` 的文字：`<t>` 與 rich text `<r><t>`，不含注音（`<rPh>`）。"""
    parts = []
    for child in element:
        if child.tag == f"{_MAIN}t":
            parts.append(child.text or "")
        elif child.tag == f"{_MAIN}r":
            parts.extend(t.text or "" for t in child.iter(f"{_MAIN}t"))
    return "".join(parts)


def _date_styles(data: bytes) -> frozenset[int]:
    """cellXfs 裡數字格式是日期的索引。"""
    root = ET.fromstring(data)
    custom = {int(n.get("numFmtId", "0")): n.get("formatCode", "") for n in root.iter(f"{_MAIN}numFmt")}
    xfs = root.find(f"{_MAIN}cellXfs")
    if xfs is None:
        return frozenset()

    def is_date(number: int) -> bool:
        if number in custom:
            return is_date_format(custom[number])
        if number in BUILTIN_FORMATS:
            return is_date_format(BUILTIN_FORMATS[number])
        return number in _EAST_ASIAN_DATES

    return frozenset(i for i, xf in enumerate(xfs.findall(f"{_MAIN}xf")) if is_date(int(xf.get("numFmtId", "0"))))


def _month_sheets(package: _Package, days: Sequence[dt.date]) -> list[str]:
    """這批交易日用到的分頁（依月份）；缺任何一張丟錯。"""
    wanted = list(dict.fromkeys(month_sheet(day) for day in days))
    missing = [name for name in wanted if name not in package.sheets]
    if missing:
        listed = "".join(f"「{name}」" for name in missing)
        shown = "、".join(day.isoformat() for day in days)
        raise GenericBackfillError(f"{package.name} 沒有{listed}分頁（這批的交易日：{shown}），整份不寫")
    return wanted


# ---------- 分頁 ----------


@dataclass(frozen=True)
class _Cell:
    value: Any  # 讀到的值（公式格是上次算出來的值）
    style: int
    formula: bool


@dataclass(frozen=True)
class _Write:
    row: int
    column: int
    value: Any  # 文字、數字（Decimal／int／float）或日期


@dataclass(frozen=True)
class _Grid:
    """分頁 XML 讀到的格子與版面。"""

    cells: dict[tuple[int, int], _Cell]
    merges: list[str]
    row_styles: dict[int, int]  # 有自訂格式的列 → 樣式
    column_styles: list[tuple[int, int, int]]  # (起欄, 迄欄, 樣式)


def _read_grid(package: _Package, name: str, part: str) -> _Grid:
    try:
        root = ET.fromstring(package.changed.get(part, package.parts[part]))
    except (KeyError, ET.ParseError):
        raise GenericBackfillError(f"{package.name} 的「{name}」分頁讀不了，整份不寫") from None
    cells: dict[tuple[int, int], _Cell] = {}
    row_styles: dict[int, int] = {}
    data = root.find(f"{_MAIN}sheetData")
    row_no = 0
    for row in data.iter(f"{_MAIN}row") if data is not None else ():
        row_no = int(row.get("r", row_no + 1))
        if row.get("customFormat") in ("1", "true") and row.get("s"):
            row_styles[row_no] = int(row.get("s", "0"))
        col_no = 0
        for c in row.iter(f"{_MAIN}c"):
            ref = re.match(r"[A-Z]+", c.get("r", ""))
            col_no = column_index_from_string(ref.group(0)) if ref else col_no + 1
            style = int(c.get("s", "0"))
            cells[(row_no, col_no)] = _Cell(_value(c, style, package), style, c.find(f"{_MAIN}f") is not None)
    merges = [m.get("ref", "") for m in root.iter(f"{_MAIN}mergeCell")]
    column_styles = [
        (int(c.get("min", "0")), int(c.get("max", "0")), int(c.get("style", "0"))) for c in root.iter(f"{_MAIN}col")
    ]
    return _Grid(cells, merges, row_styles, column_styles)


@dataclass
class _SheetPart:
    """一張要處理的月份分頁：讀到的格子、表頭、要寫的格子。"""

    package: _Package
    name: str
    part: str
    grid: _Grid
    header_row: int
    by_header: dict[str, list[int]]
    columns: dict[str, int]
    writes: list[_Write] = field(default_factory=list)
    unmerged: set[str] = field(default_factory=set)
    cleared_formulas: bool = False  # 寫回時有公式格被覆寫（`_patch_sheet` 設）

    @classmethod
    def load(cls, package: _Package, name: str, fmt: ReferenceFormat) -> _SheetPart:
        part = package.sheets[name]
        grid = _read_grid(package, name, part)
        header_row = _header_row(grid.cells, name, fmt)
        by_header: dict[str, list[int]] = {}
        for (r, c), cell in sorted(grid.cells.items(), key=lambda item: item[0][1]):
            header = normalize_cell(cell.value) if r == header_row else None
            if header is not None:
                by_header.setdefault(str(header), []).append(c)
        columns = find_columns(name, by_header, fmt)
        return cls(package, name, part, grid, header_row, by_header, columns)

    def dated_rows(self, days: set[dt.date]) -> Iterable[tuple[int, dt.date, str]]:
        """表頭以下 `交易日期` 是 `days` 之一的列：(列號, 交易日, TDCC)，依列號（TDCC 空白時是空字串）。"""
        date_column, key = self.by_header[TRADE_DATE][0], self.columns["product_code"]
        rows = sorted({r for r, _ in self.grid.cells if r > self.header_row})
        for r in rows:
            day = _as_date(self._value(r, date_column), self.package.epoch)
            if day in days:
                yield r, day, cell_text(self._value(r, key))

    def product(self, row: int) -> str:
        column = self.columns.get("product")
        return "" if column is None else cell_text(self._value(row, column))

    def fill(self, row: int, tdcc: str, found: Any, where: str, fmt: ReferenceFormat) -> GenericLine:
        """以 `decide_row` 決定一列，把要改的格子記成要寫的。表上是公式的格子也寫成值（#691 使用者決定），
        另外列在 `overwritten`。

        合併儲存格同舊格式另存（openpyxl）的讀法：蓋到這一列的合併範圍裡、不是左上角的格子算空白，
        要寫進這種格子時那一塊拆開（`unmerged`）。Excel 錯誤值的文字（`#VALUE!` 這類）算空白。"""
        covering = [CellRange(ref) for ref in self.grid.merges]
        covering = [m for m in covering if m.min_row <= row <= m.max_row]

        def merged_into(column: int) -> CellRange | None:
            """這一格在哪一塊合併範圍裡、而且不是左上角（openpyxl 的 MergedCell）。"""
            return next(
                (m for m in covering if m.min_col <= column <= m.max_col and (row, column) != (m.min_row, m.min_col)),
                None,
            )

        cells = {
            column: None if merged_into(column) else self._value(row, column) for column in set(self.columns.values())
        }
        errors = {column for column, value in cells.items() if isinstance(value, str) and value in ERROR_CODES}
        headers = {cols[0]: header for header, cols in self.by_header.items()}
        decided = decide_row(cells, tdcc, self.columns, headers, found, where, fmt, errors)
        formulas = []
        for write in sorted(decided.writes, key=lambda w: w.column):  # 依欄的順序（覆寫公式的說明也照這個順序）
            hidden = merged_into(write.column)
            if hidden is not None:
                self.unmerged.add(hidden.coord)
            before = cells[write.column]
            if type(write.value) is type(before) and write.value == before:  # 同舊寫法：表上原值和要寫的完全相同
                continue  # （例：前後有空白的文字，標準化後和來源不同而要寫）時不寫，格數照 `decide_row`
            cell = self.grid.cells.get((row, write.column))
            if cell is not None and cell.formula:
                formulas.append(f"{headers[write.column]} 原本是公式，改成{where}的 {shown_value(write.value)}")
            self.writes.append(_Write(row, write.column, write.value))
        if not formulas:
            return decided.line
        return replace(decided.line, overwritten=(*decided.line.overwritten, *formulas))

    def _value(self, row: int, column: int) -> Any:
        cell = self.grid.cells.get((row, column))
        return None if cell is None else cell.value

    def base_style(self, row: int, column: int) -> int:
        """格子的樣式：格子本身、列的格式、欄的格式，都沒有是 0。"""
        cell = self.grid.cells.get((row, column))
        if cell is not None:
            return cell.style
        if row in self.grid.row_styles:
            return self.grid.row_styles[row]
        return next((style for low, high, style in self.grid.column_styles if low <= column <= high), 0)

    def date_style(self, row: int, column: int) -> int:
        """日期格的樣式：原本就是日期格式就沿用；否則沿用同一欄、再來是表頭以下任何日期格的樣式；都沒有才加一個。"""
        base = self.base_style(row, column)
        dates = self.package.date_styles
        if base in dates:
            return base
        candidates = sorted(
            ((c != column, r, c), cell.style)
            for (r, c), cell in self.grid.cells.items()
            if r > self.header_row and cell.style in dates and isinstance(cell.value, dt.datetime)
        )
        return candidates[0][1] if candidates else self.package.date_xf(base)


def _header_row(cells: Mapping[tuple[int, int], _Cell], name: str, fmt: ReferenceFormat) -> int:
    """前 `header_search_rows` 列裡同時有 key_column（TDCC Code）與交易日期欄名的那一列。"""
    seen: dict[int, set[Any]] = defaultdict(set)
    for (r, _), cell in cells.items():
        if r <= fmt.header_search_rows:
            seen[r].add(normalize_cell(cell.value))
    rows = sorted(r for r, values in seen.items() if fmt.key_column in values and TRADE_DATE in values)
    wanted = f"「{fmt.key_column}」與「{TRADE_DATE}」"
    if not rows:
        raise GenericBackfillError(
            f"「{name}」分頁前 {fmt.header_search_rows} 列找不到同時有{wanted}欄名的表頭列，整份不寫"
        )
    if len(rows) > 1:
        listed = "、".join(f"第 {r} 列" for r in rows)
        raise GenericBackfillError(f"「{name}」分頁的{listed}都有{wanted}欄名，無法確定哪一列是表頭，整份不寫")
    return rows[0]


def _value(c: ET.Element, style: int, package: _Package) -> Any:
    kind = c.get("t", "n")
    if kind == "inlineStr":
        inline = c.find(f"{_MAIN}is")
        return None if inline is None else _inline_text(inline)
    v = c.find(f"{_MAIN}v")
    text = None if v is None else v.text
    if text is None:
        return None
    if kind == "s":
        index = int(text)
        return package.strings[index] if index < len(package.strings) else None
    if kind in ("str", "e"):
        return text
    if kind == "b":
        return text.strip() in ("1", "true")
    if kind == "d":
        return dt.datetime.fromisoformat(text)
    number = float(text)
    if style in package.date_styles and 0 <= number < _MAX_SERIAL:  # 日期格式但數字超出日期範圍（例：20261211）照數字讀
        return from_excel(number, package.epoch)
    return int(number) if number.is_integer() and re.fullmatch(r"-?\d+", text.strip()) else number


def _as_date(value: Any, epoch: dt.datetime) -> dt.date | None:
    """`交易日期` 格 → 日期：日期格、日期序號、數字 20261211 或文字（2026/12/11、2026-12-11、2026年12月11日、20261211）；
    看不懂時 None。"""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and 1 <= value < _MAX_SERIAL:
        found = from_excel(value, epoch)
        return found.date() if isinstance(found, dt.datetime) else None
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        value = str(int(value))  # 數字格的 20261211
    if isinstance(value, str):
        text = value.strip()
        match = _TEXT_DATE.fullmatch(text) or _PACKED_DATE.fullmatch(text)
        if match:
            try:
                return dt.date(*(int(g) for g in match.groups()))
            except ValueError:
                return None
    return None


# ---------- 寫回 ----------


def _save(path: Path, raw: bytes, package: _Package, sheets: Sequence[_SheetPart]) -> None:
    """改分頁 XML 與 workbook.xml，寫到同資料夾的暫存檔、檢查後取代原檔。"""
    for sheet in sheets:
        if sheet.writes or sheet.unmerged:
            package.changed[sheet.part] = _patch_sheet(sheet).encode("utf-8")
    if any(sheet.cleared_formulas for sheet in sheets):
        _drop_calc_chain(package)
    workbook = package.parts[package.workbook].decode("utf-8")
    package.changed[package.workbook] = _full_calc_on_load(workbook).encode("utf-8")
    try:
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
        os.close(fd)
    except OSError:
        raise GenericBackfillError(f"{path.name} 所在的資料夾寫不了暫存檔，沒有寫入") from None
    temp = Path(temp_name)
    try:
        try:
            _write_package(temp, package)
        except OSError:
            raise GenericBackfillError(f"{path.name} 所在的資料夾寫不了暫存檔，沒有寫入") from None
        _verify(temp, package, sheets)
        _ensure_writable(path)  # 回填期間有人開了檔
        try:
            unchanged = hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(raw).digest()
        except OSError:
            unchanged = False
        if not unchanged:
            raise WorkbookLockedError(f"{path.name} 在回填期間被開啟或改過，沒有寫入；請確認沒有人開著這份檔後再按一次")
        try:
            os.replace(temp, path)
        except OSError:
            raise WorkbookLockedError(
                f"{path.name} 無法取代（可能有人用 Excel 開著，或檔案是唯讀），沒有寫入；請確認沒有人開著這份檔後再按一次"
            ) from None
    finally:
        temp.unlink(missing_ok=True)


def _write_package(target: Path, package: _Package) -> None:
    """成員依原順序寫出：沒改的內容原樣，改過的換新內容；壓縮方式、時間與屬性沿用原本的。"""
    with zipfile.ZipFile(target, "w") as out:
        for info in package.infos:
            if info.filename in package.removed:
                continue
            copy = zipfile.ZipInfo(info.filename, info.date_time)
            copy.compress_type = info.compress_type
            copy.external_attr = info.external_attr
            copy.create_system = info.create_system
            out.writestr(copy, package.changed.get(info.filename, package.parts[info.filename]))


def _verify(temp: Path, package: _Package, sheets: Sequence[_SheetPart]) -> None:
    """暫存檔重開檢查；不對時丟錯（原檔不動）。"""

    def fail(why: str) -> GenericBackfillError:
        return GenericBackfillError(f"{package.name} 寫出來的暫存檔檢查不過（{why}），原檔沒有改")

    try:
        with zipfile.ZipFile(temp) as z:
            if z.testzip() is not None:
                raise fail("zip 內容損毀")
            kept = [i for i in package.infos if i.filename not in package.removed]
            if [i.filename for i in z.infolist()] != [i.filename for i in kept]:
                raise fail("成員和原檔不同")
            for info in kept:
                if z.read(info.filename) != package.changed.get(info.filename, package.parts[info.filename]):
                    raise fail(f"{info.filename} 內容不對")
    except (zipfile.BadZipFile, OSError):
        raise fail("打不開") from None
    for part, data in package.changed.items():
        try:
            ET.fromstring(data)
        except ET.ParseError:
            raise fail(f"{part} 不是合法的 XML") from None
    for sheet in sheets:
        cells = _read_grid(package, sheet.name, sheet.part).cells if sheet.writes else {}
        for w in sheet.writes:
            got = cells.get((w.row, w.column))
            if got is None or normalize_cell(got.value) != normalize_cell(_as_read(w.value)) or got.formula:
                raise fail(f"「{sheet.name}」{get_column_letter(w.column)}{w.row} 讀回來不是要寫的值")
        written = {(w.row, w.column) for w in sheet.writes}
        for position, cell in sheet.grid.cells.items() if sheet.writes else ():
            if cell.formula and position not in written and not cells[position].formula:
                raise fail(f"「{sheet.name}」{get_column_letter(position[1])}{position[0]} 的公式不見了")


def _as_read(value: Any) -> Any:
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return dt.datetime.combine(value, dt.time())
    return value


def _patch_sheet(sheet: _SheetPart) -> str:
    """只改分頁 XML 裡要寫的 `<c>`（沒有就照欄的順序插進那一列）與拆開的合併儲存格，其他文字原樣。"""
    xml = _release_formulas(sheet, sheet.package.parts[sheet.part].decode("utf-8"))
    by_row: dict[int, list[_Write]] = defaultdict(list)
    for w in sheet.writes:
        by_row[w.row].append(w)
    spans: dict[int, tuple[int, int, bool]] = {}  # 列號 → (開始, 結束, 自我結束的 <row/>)
    for match in re.finditer(r"<row\b([^>]*?)(/?)>", xml):
        number = re.search(r'\br="(\d+)"', match.group(1))
        if number is None or int(number.group(1)) not in by_row:
            continue
        end = match.end() if match.group(2) else xml.index("</row>", match.end()) + len("</row>")
        spans[int(number.group(1))] = (match.start(), end, bool(match.group(2)))
    missing = sorted(set(by_row) - set(spans))
    if missing:
        raise GenericBackfillError(
            f"{sheet.package.name} 的「{sheet.name}」分頁版面看不懂（找不到第 {missing[0]} 列），整份不寫"
        )
    for row in sorted(spans, reverse=True):
        start, end, closed = spans[row]
        xml = xml[:start] + _patch_row(sheet, xml[start:end], closed, by_row[row]) + xml[end:]
    for ref in sheet.unmerged:
        xml = re.sub(rf'<mergeCell\s+ref="{re.escape(ref)}"\s*/>', "", xml, count=1)
    if sheet.unmerged:
        left = len(re.findall(r"<mergeCell\b", xml))
        if left:
            xml = re.sub(r'(<mergeCells\b[^>]*?\bcount=")\d+(")', rf"\g<1>{left}\g<2>", xml, count=1)
        else:
            xml = re.sub(r"<mergeCells\b[^>]*>\s*</mergeCells>", "", xml, count=1)
    return xml


@dataclass(frozen=True)
class _Formula:
    """分頁 XML 裡一個 `<f>`：所在格子、屬性、公式文字（XML 跳脫還原後）、在 XML 裡的位置。"""

    cell: str
    attrs: dict[str, str]
    text: str
    start: int
    end: int


def _formulas(xml: str) -> list[_Formula]:
    found = []
    for c in re.finditer(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", xml, re.S):
        if c.group(2) is None:
            continue
        f = re.search(r"<f\b([^>]*?)(?:/>|>(.*?)</f>)", c.group(2), re.S)
        ref = re.search(r'\br="([A-Z]+\d+)"', c.group(1))
        if f is None or ref is None:
            continue
        attrs = dict(re.findall(r'([\w:]+)="([^"]*)"', f.group(1)))
        text = unescape(f.group(2) or "", {"&quot;": '"', "&apos;": "'"})
        found.append(_Formula(ref.group(1), attrs, text, c.start(2) + f.start(), c.start(2) + f.end()))
    return found


def _release_formulas(sheet: _SheetPart, xml: str) -> str:
    """要寫的格子是公式時（#691：直接覆蓋）先整理公式，`_patch_row` 換掉格子時公式跟著拿掉：
    - 共用公式（shared formula）：同一組（`si`）有格子要被覆寫時，這一組其他格展開成各自的一般公式（主格的公式依位置平移
      參照），不管被覆寫的是主格還是子格，其他列的公式都不變。
    - 陣列公式：要寫的格子在多格陣列公式的範圍裡時丟錯，整份不寫。
    有公式被覆寫時設 `sheet.cleared_formulas`（拿掉 calcChain）。"""
    written = {f"{get_column_letter(w.column)}{w.row}" for w in sheet.writes}
    formulas = _formulas(xml)
    for f in formulas:
        kind = f.attrs.get("t")
        if kind in ("array", "dataTable") and ":" in f.attrs.get("ref", ""):
            bounds = CellRange(f.attrs["ref"])
            inside = sorted(
                ref
                for ref in written
                if ref in bounds and (bounds.min_row, bounds.min_col) != (bounds.max_row, bounds.max_col)
            )
            if inside:
                raise GenericBackfillError(
                    f"{sheet.package.name} 的「{sheet.name}」{inside[0]} 在陣列公式的範圍（{f.attrs['ref']}）裡，不能寫成值，整份不寫"
                )
    sheet.cleared_formulas = any(f.cell in written for f in formulas)
    groups: dict[str, list[_Formula]] = defaultdict(list)
    for f in formulas:
        if f.attrs.get("t") == "shared" and "si" in f.attrs:
            groups[f.attrs["si"]].append(f)
    edits: list[tuple[int, int, str]] = []
    for members in groups.values():
        if not any(f.cell in written for f in members):
            continue
        master = next((f for f in members if "ref" in f.attrs and f.text), None)
        if master is None:
            raise GenericBackfillError(f"{sheet.package.name} 的「{sheet.name}」共用公式看不懂（找不到主格），整份不寫")
        for f in members:
            if f.cell in written:
                continue
            text = (
                f.text
                if f is master
                else Translator(f"={master.text}", origin=master.cell).translate_formula(f.cell)[1:]
            )
            kept = "".join(f' {k}="{v}"' for k, v in f.attrs.items() if k not in ("t", "ref", "si"))
            edits.append((f.start, f.end, f"<f{kept}>{escape(text)}</f>"))
    for start, end, new in sorted(edits, reverse=True):
        xml = xml[:start] + new + xml[end:]
    return xml


def _drop_calc_chain(package: _Package) -> None:
    """拿掉 calcChain（連同 workbook 關聯檔與 `[Content_Types].xml` 的登記）；Excel 開檔時自己重建。沒有 calcChain 時不動。"""
    rels_part = _rels_of(package.workbook)
    rels = package.changed.get(rels_part, package.parts[rels_part]).decode("utf-8")
    base = posixpath.dirname(package.workbook)
    for rel in re.finditer(r"<Relationship\b[^>]*?/>", rels):
        attrs = dict(re.findall(r'([\w:]+)="([^"]*)"', rel.group(0)))
        if not attrs.get("Type", "").endswith("/calcChain"):
            continue
        target = _resolve(base, attrs.get("Target", ""))
        package.changed[rels_part] = (rels[: rel.start()] + rels[rel.end() :]).encode("utf-8")
        if target in package.parts:
            package.removed.add(target)
        types = package.changed.get("[Content_Types].xml", package.parts.get("[Content_Types].xml"))
        if types is not None:
            text = types.decode("utf-8")
            text = re.sub(rf'<Override\b[^>]*?PartName="/{re.escape(target)}"[^>]*?/>', "", text)
            package.changed["[Content_Types].xml"] = text.encode("utf-8")
        return


def _patch_row(sheet: _SheetPart, text: str, closed: bool, writes: Sequence[_Write]) -> str:
    if closed:
        text = text[: -len("/>")] + "></row>"
    head_end = text.index(">") + 1
    body = text[head_end : -len("</row>")]
    cells: list[tuple[int, int, int, dict[str, str]]] = []  # (欄號, 開始, 結束, 屬性)
    for match in re.finditer(r"<c\b([^>]*?)(/?)>", body):
        attrs = dict(re.findall(r'([\w:]+)="([^"]*)"', match.group(1)))
        ref = attrs.get("r")
        if ref is None:
            raise GenericBackfillError(
                f"{sheet.package.name} 的「{sheet.name}」分頁版面看不懂（格子沒有位置），整份不寫"
            )
        end = match.end() if match.group(2) else body.index("</c>", match.end()) + len("</c>")
        cells.append((column_index_from_string(re.match(r"[A-Z]+", ref).group(0)), match.start(), end, attrs))
    for w in sorted(writes, key=lambda w: w.column, reverse=True):
        existing = next((c for c in cells if c[0] == w.column), None)
        attrs = existing[3] if existing else {}
        style = sheet.date_style(w.row, w.column) if isinstance(w.value, dt.date) else sheet.base_style(w.row, w.column)
        new = _cell_xml(f"{get_column_letter(w.column)}{w.row}", attrs, style, w.value, sheet.package.epoch)
        if existing:
            body = body[: existing[1]] + new + body[existing[2] :]
        else:
            after = next((c for c in cells if c[0] > w.column), None)
            at = after[1] if after else len(body)
            body = body[:at] + new + body[at:]
    return text[:head_end] + body + "</row>"


def _cell_xml(ref: str, attrs: Mapping[str, str], style: int, value: Any, epoch: dt.datetime) -> str:
    """一格的 XML：文字寫 inline string（不動 sharedStrings），數字、日期寫 `<v>`；保留原本格子的其他屬性（例：ph）。"""
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items() if k not in ("r", "s", "t", "cm", "vm"))
    head = f'<c r="{ref}"' + (f' s="{style}"' if style else "") + extra
    if isinstance(value, str):
        return f'{head} t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    if isinstance(value, bool):
        return f'{head} t="b"><v>{int(value)}</v></c>'
    if isinstance(value, dt.date):
        value = to_excel(value, epoch)
    if isinstance(value, Decimal):
        number = format(value, "f")
    elif isinstance(value, float):
        number = repr(value)
    else:
        number = str(value)
    return f"{head}><v>{number}</v></c>"


def _full_calc_on_load(xml: str) -> str:
    """workbook.xml 的 `calcPr` 加 `fullCalcOnLoad="1"`：Excel 開檔時重算公式（引用回填格的公式才會更新）。"""
    found = re.search(r"<calcPr\b[^>]*?/?>", xml)
    if found:
        tag = found.group(0)
        if "fullCalcOnLoad=" in tag:
            tag = re.sub(r'fullCalcOnLoad="[^"]*"', 'fullCalcOnLoad="1"', tag)
        else:
            tag = tag.replace("<calcPr", '<calcPr fullCalcOnLoad="1"', 1)
        return xml[: found.start()] + tag + xml[found.end() :]
    for closing in (
        "</definedNames>",
        "</externalReferences>",
        "</functionGroups>",
        "</sheets>",
    ):  # schema 順序的前一個
        at = xml.find(closing)
        if at >= 0:
            at += len(closing)
            return xml[:at] + '<calcPr fullCalcOnLoad="1"/>' + xml[at:]
    return xml

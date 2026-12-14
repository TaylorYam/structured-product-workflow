"""每日價格檔（#682、ADR 0035）：備援核對的股價來源，不連資料庫、不 import `psycopg`。

價格檔在一個資料夾裡（公槽上每天早上更新的那個；備援視窗還沒選過時帶入預設路徑，#706），一天一份、檔名 `YYYYMMDD.xlsx`。
作業人員只選資料夾，不選檔：程式依每檔的 Strike date／交易日找對應日期的那一份（使用者 2026-12-11 定案，
不用「今天」或「最新一份」）。

格式：第一張工作表，第 1 列表頭（依欄名找欄，位置不拘；`HEADERS` 是要讀的欄）；之後每列一檔。中間的區段標題列
（`US_Index_Component` 等）只有第一格有字，略過。代碼寫法同起單建檔（`AAPL UW`、`7203 JT`），只去頭尾空白。
每一列有自己的日期：昨日價格日期配昨日收盤價、昨日開盤價；今日價格日期配今日開盤價（只有日股有）。

取哪一份（`PriceFolder`）：
- `file_after(day)`：檔名日期比 `day` 晚的第一份存在的檔（收盤價、開盤價進場：Strike date 的下一天往後找，通常是
  隔一個營業日；風險等級的波動率：交易日的下一天往後找，和進場價同一份，#708）；
- `file_on(day)`：檔名等於 `day` 的那一份（明日開盤價：Strike date）。
找不到時回傳原因（寫出「找不到 YYYYMMDD.xlsx」與資料夾），不丟例外；同一份只讀一次。讀過的每一份記在 `used`
（路徑與讀取前取的 sha256），核對紀錄與來源快照用它（讀取之後價格檔有變，核對、存檔、回報包前擋下）。

取哪一欄（`PriceFile.value`）：回傳數字，或不能用的原因（`Unusable`，給作業人員看，不含 UL_n、代碼，呼叫端補）——沒有這個代碼、
那一列只有代碼（其他欄都空白）、同一個代碼好幾列而且這一欄（與它的日期）不同、日期空白或不等於要的那天、
價格空白或不是數字。

這個 module 只讀檔；平常的每日匯入（資料庫、`BBG_Data`）不用它。
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sp_workflow import sheet_cells
from sp_workflow.file_tools import FileReadError, open_workbook, read_error, sha256_file

LABEL = "價格檔"  # 讀不了時訊息怎麼稱呼這份檔（`file_tools.read_error`）
CODE = "BBG Code"
LAST_DATE = "昨日價格日期"
LAST_CLOSE = "昨日收盤價"
LAST_OPEN = "昨日開盤價"
TODAY_DATE = "今日價格日期"
TODAY_OPEN = "今日開盤價"
VOLATILITY = "200日波動率"
HEADERS = (CODE, LAST_DATE, LAST_CLOSE, LAST_OPEN, TODAY_DATE, TODAY_OPEN, VOLATILITY)  # 要讀的欄（第 1 列）
DATE_OF = {LAST_CLOSE: LAST_DATE, LAST_OPEN: LAST_DATE, TODAY_OPEN: TODAY_DATE}  # 價格欄 → 那一列要符合的日期欄

_NAME = re.compile(r"(\d{8})\.xlsx", re.IGNORECASE)


def file_name(day: dt.date) -> str:
    """那一天的價格檔檔名：`YYYYMMDD.xlsx`。"""
    return f"{day:%Y%m%d}.xlsx"


@dataclass(frozen=True)
class Unusable:
    """一個代碼的一欄不能用的原因（不含 UL_n、代碼）；`conflict` 是同一個代碼好幾列、值不同。"""

    reason: str
    conflict: bool = False

    def __str__(self) -> str:
        return self.reason


@dataclass(frozen=True)
class PriceFile:
    """讀好的一份價格檔：代碼 → 那個代碼的每一列（要讀的欄 → 格子原值）。"""

    path: Path
    day: dt.date  # 檔名的日期
    sha256: str  # 讀取前取的
    lines: Mapping[str, tuple[Mapping[str, object], ...]] = field(default_factory=dict)
    bare: frozenset[str] = frozenset()  # 只有第一格有字的列（區段標題；也可能是其他欄都空白的代碼）

    @property
    def name(self) -> str:
        return self.path.name

    def value(self, code: str, column: str, *, on: dt.date | None = None) -> Decimal | Unusable:
        """`code` 那一列 `column` 的數字；`on` 給了時，那一列的日期欄（`DATE_OF`）要等於它。不能用時回傳原因。"""
        rows = self.lines.get(code)
        if not rows:
            return Unusable("那一列只有代碼、其他欄都空白" if code in self.bare else "沒有這個代碼")
        date_column = DATE_OF.get(column) if on is not None else None
        found: list[tuple[dt.date | None, Decimal | None]] = []
        for row in rows:
            day = None
            if date_column is not None:
                try:
                    day = sheet_cells.date(row[date_column])
                except ValueError:
                    return Unusable(f"{date_column}「{_shown(row[date_column])}」不是日期")
            try:
                number = sheet_cells.decimal(row[column])
            except ValueError:
                return Unusable(f"{column}「{_shown(row[column])}」不是數字")
            found.append((day, number))
        if len(set(found)) > 1:
            what = f"{date_column}或{column}" if date_column is not None else column
            return Unusable(f"有 {len(rows)} 列、{what}不同", conflict=True)
        day, number = found[0]
        if date_column is not None:
            if day is None:
                return Unusable(f"{date_column}空白")
            if day != on:
                return Unusable(f"{date_column}是 {day}，不是 {on}")
        if number is None:
            return Unusable(f"{column}空白")
        return number


class PriceFolder:
    """價格檔資料夾：依日期找檔、每份只讀一次，記下讀過的（`used`）。`folder` 是 None 表示還沒選。"""

    def __init__(self, folder: Path | None) -> None:
        self.folder = None if folder is None else Path(folder)
        self._index: dict[dt.date, Path] | str | None = None
        self._files: dict[dt.date, PriceFile | str] = {}

    @property
    def used(self) -> tuple[tuple[Path, str], ...]:
        """讀過的每一份價格檔（路徑, 讀取前取的 sha256），依日期排序。"""
        return tuple((f.path, f.sha256) for _, f in sorted(self._files.items()) if isinstance(f, PriceFile))

    def file_on(self, day: dt.date) -> PriceFile | str:
        """檔名等於 `day` 的那一份；沒有或讀不了時回傳原因。"""
        index = self._listing()
        if isinstance(index, str):
            return f"找不到 {file_name(day)}（{index}）"
        if day not in index:
            return f"找不到 {file_name(day)}（價格檔資料夾：{self.folder}）"
        return self._load(day, index[day])

    def file_after(self, day: dt.date) -> PriceFile | str:
        """檔名日期比 `day` 晚的第一份存在的檔；沒有或讀不了時回傳原因。"""
        first = file_name(day + dt.timedelta(days=1))
        index = self._listing()
        if isinstance(index, str):
            return f"找不到 {first}（{index}）"
        later = sorted(d for d in index if d > day)
        if not later:
            return f"找不到 {first}，也沒有更晚的價格檔（價格檔資料夾：{self.folder}）"
        return self._load(later[0], index[later[0]])

    def _listing(self) -> dict[dt.date, Path] | str:
        """資料夾裡的價格檔（日期 → 路徑）；資料夾沒選、找不到或打不開時回傳說明。"""
        if self._index is None:
            self._index = self._list()
        return self._index

    def _list(self) -> dict[dt.date, Path] | str:
        if self.folder is None:
            return "還沒選價格檔資料夾"
        try:
            names = [p for p in self.folder.iterdir() if p.is_file()]
        except OSError:
            return f"價格檔資料夾找不到或打不開，可能是公槽沒連上：{self.folder}"
        index: dict[dt.date, Path] = {}
        for path in names:
            matched = _NAME.fullmatch(path.name)
            if matched is None:
                continue
            try:
                index[dt.datetime.strptime(matched.group(1), "%Y%m%d").date()] = path
            except ValueError:
                continue  # 八位數字但不是日期
        return index

    def _load(self, day: dt.date, path: Path) -> PriceFile | str:
        if day not in self._files:
            self._files[day] = _read(day, path)
        return self._files[day]


def read_price_file(path: Path) -> PriceFile:
    """讀一份價格檔（檔名要是 `YYYYMMDD.xlsx`）；不能用時丟 `ValueError`（訊息給作業人員看）。測試與單獨讀檔用。"""
    matched = _NAME.fullmatch(Path(path).name)
    if matched is None:
        raise ValueError(f"{Path(path).name} 的檔名不是 YYYYMMDD.xlsx")
    found = _read(dt.datetime.strptime(matched.group(1), "%Y%m%d").date(), Path(path))
    if isinstance(found, str):
        raise ValueError(found)
    return found


def _read(day: dt.date, path: Path) -> PriceFile | str:
    """讀一份價格檔；讀前讀後各取一次 sha256，不同（讀的時候被改過）也算讀不了。只寫檔名，不印完整路徑。"""
    try:
        before = sha256_file(path)
        rows = _rows(path)
        after = sha256_file(path)
    except FileReadError as exc:
        return str(exc)
    except Exception as exc:  # 取 sha256、逐列讀的時候：被鎖住或壞檔（openpyxl 對壞檔會丟各種錯誤）
        return str(read_error(path, LABEL, exc))
    if before != after:
        return f"讀取期間 {path.name} 已變更，請重新載入"
    header = rows[0] if rows else ()
    columns: dict[str, int] = {}
    for i, cell in enumerate(header):
        name = sheet_cells.text(cell, dash_is_none=False)
        if name in HEADERS and name not in columns:
            columns[name] = i
    missing = [h for h in HEADERS if h not in columns]
    if missing:
        return f"{path.name} 第 1 列的表頭缺「{'」「'.join(missing)}」，這份價格檔不能用"
    lines: dict[str, list[dict[str, object]]] = {}
    bare: set[str] = set()
    for row in rows[1:]:
        code = sheet_cells.text(_cell(row, columns[CODE]), dash_is_none=False)
        if code is None:
            continue
        if all(sheet_cells.text(v, dash_is_none=False) is None for i, v in enumerate(row) if i != columns[CODE]):
            bare.add(code)  # 區段標題列（只有第一格有字）
            continue
        lines.setdefault(code, []).append({h: _cell(row, i) for h, i in columns.items()})
    return PriceFile(path, day, before, {c: tuple(r) for c, r in lines.items()}, frozenset(bare - set(lines)))


def _rows(path: Path) -> list[tuple[object, ...]]:
    wb = open_workbook(path, LABEL, read_only=True, data_only=True)
    try:
        return [tuple(row) for row in wb.worksheets[0].iter_rows(values_only=True)]
    finally:
        wb.close()


def _cell(row: tuple[object, ...], i: int) -> Any:
    return row[i] if i < len(row) else None


def _shown(value: object) -> str:
    return sheet_cells.text(value, dash_is_none=False) or "空白"

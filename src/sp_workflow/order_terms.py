"""起單資料讀取：從作業人員每天填的「起單建檔」讀出條件（#97，取代 #40 讀 Order 原信）。

對外是 `collect_orders`（讀選的那份起單建檔，依貼上的 TDCC 回傳逐檔結果）；`parse_field`／`format_field`
給畫面輸入與顯示用，和讀起單建檔是同一套解讀；`describe` 把 {欄位: 問題} 寫成一行（畫面與匯入檢查共用）。起單建檔只讀、不修改。
畫面的欄、型別、必填欄與資料庫的欄的對照在 `product_record`（#126）。

起單建檔（`起單建檔_<日期>.xlsm`）只有一張工作表：表頭在前幾列（目前是第 2 列、從 B 欄開始），一檔一列。
欄位依表頭文字對（不分大小寫、不看位置）；畫面上可以改的欄是 `KINDS`，起單建檔其他的欄
（No.、Observation Frequency、OTC、Funding Spread、Effective Date Offset、起單FC）沒有對應的資料庫欄位，不讀。

規則式、不猜值：
- 格子的型別不對、選項不認得時那一格留空，`OrderRow.notes` 寫出讀到的值。
- 選項不分大小寫（`DAILY MEMORY` 就是 Daily Memory，Barrier Type 的 `None` 就是 NONE）。
- `UF (%)` 欄放的是價格（例：97.14；舊表頭叫 `Upfront / NotePrice (%)`），畫面上叫 Upfront / NotePrice (%)，
  寫進資料庫時才換成 UF = 100 − 價格（`product_record`）。
- 同一檔 TDCC 有好幾列：內容一樣就用；不一樣的欄留空並寫出各列的值（`OrderRow.conflicts`），由作業人員填好才能匯入。
- 上手依 TDCC 前三碼（上手編號對照 `config/issuer_prefixes.toml`）。
- Strike date（期初定價日，#101）起單建檔沒有這欄，由期初價格推：期初價格寫「明日開盤價」時，期初價格記成開盤價、
  Strike date = 交易日之後標的市場的下一個營業日（交易所假日表）；其他情況 Strike date = Trade date。
  假日表確定不了（標的交易所不在表上、日期超出範圍）時留空，由作業人員填。
- 商品規則（`fcn_checker.products.ProductRule`，#434）指定的欄不管起單建檔填什麼都照規則：先把要搬的欄搬走
  （`moved_fields`：BEN 的 KO Barrier (%) 填的是紅利門檻，改放配息門檻、KO% 空白，#406），再套固定值
  （`order_overrides`：BEN 的 Guaranteed Periods (m) = Tenor (m)、KO Type = Period End、Barrier Type = NONE、
  KI Barrier (%) 空白，#373、ADR 0029）。
  參與率（%）起單建檔沒有這欄，預設值在 `product_terms.draft_from` 帶（資料庫已有的值優先）；
  Product 寫成 `Regular BEN`／`Digital BEN` 時 Product 存 BEN、參與率照型態填 100／0（#678，以起單建檔為準）。
- 配息門檻（DACN，#367）起單建檔也沒有這欄，預設值在 `product_terms.draft_from` 帶（資料庫已有、不是預設值的值優先）；
  BEN 的 KO 欄空白時同樣帶預設值（執行價）。
- KO 降幅（Stepdown，#537、ADR 0033）起單建檔也沒有這欄、沒有預設值：Stepdown 在確認視窗填（必填），
  資料庫已有的值由 `product_terms.draft_from` 帶。
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import openpyxl

from fcn_checker.products import ProductRule, payoff_product
from sp_workflow.database import OperatorError
from sp_workflow.preparation import is_tdcc, parse_tdccs
from sp_workflow.product_record import (
    CHOICES,
    COUPON_BARRIER_FIELD,
    FIELDS,
    KINDS,
    KO_STEP_FIELD,
    LOOKBACK_FIELD,
    OPEN,
    PARTICIPATION_FIELD,
    PRICING_FIELD,
    STRIKE_FIELD,
    TRADE_FIELD,
    UNDERLYINGS,
    UPFRONT_FIELD,
    FieldKind,
    plain,
    product_rule,
)
from sp_workflow.status import OrderReview

if TYPE_CHECKING:
    from fcn_checker.trading_calendar import TradingCalendar

READ = OrderReview.READ
PENDING = OrderReview.PENDING
NOT_FOUND = OrderReview.NOT_FOUND

TDCC_FIELD = "TDCC"
NEXT_OPEN = "明日開盤價"  # 交易日隔一個營業日的開盤價（#101）

_OFF_SHEET = (
    STRIKE_FIELD,
    PARTICIPATION_FIELD,
    LOOKBACK_FIELD,
    COUPON_BARRIER_FIELD,
    KO_STEP_FIELD,
)  # 起單建檔沒有的欄
SHEET_FIELDS = tuple(name for name in FIELDS if name not in _OFF_SHEET)  # 起單建檔上有的欄
_UF_HEADER = "UF (%)"  # 2026 年起起單建檔上 Upfront / NotePrice (%) 的表頭
# 起單建檔現在的表頭寫法（讀的欄，備援檔範本用，#613）
SHEET_HEADERS = tuple(_UF_HEADER if name == UPFRONT_FIELD else name for name in (TDCC_FIELD, *SHEET_FIELDS))
# 起單建檔的表頭（不分大小寫）→ 欄位；舊的 Upfront / NotePrice (%) 也收
_HEADERS = {name.casefold(): name for name in (TDCC_FIELD, *SHEET_FIELDS)} | {_UF_HEADER.casefold(): UPFRONT_FIELD}
_HEADER_ROWS = 5  # 表頭在前幾列找
_EMPTY = frozenset({"", "-"})
_MONTHS = {
    m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)
}


class OrderTermsError(OperatorError):
    """整批無法開始（沒有 TDCC、起單建檔打不開或格式不對）；訊息是給作業人員看的中文。"""


class OrderHeaderError(OrderTermsError):
    """起單建檔的表頭不對。`detail` 是接在工作表名稱後面的說明（不含「請選每天的起單建檔」），
    備援檔（#613）用它換成自己的說法。"""

    def __init__(self, label: str, detail: str, hint: str = "") -> None:
        super().__init__(f"{label} {detail}{hint}")
        self.detail = detail


@dataclass(frozen=True)
class OrderRow:
    """一檔 TDCC 的讀取結果。`notes` 的整檔問題放在 TDCC；`lines` 是在起單建檔的第幾列（Excel 列號）。"""

    tdcc: str
    status: OrderReview  # 讀起單建檔：已讀取／待確認／找不到；人工維護打開時：已鎖住／未鎖住／只有交易明細
    issuer: str = ""
    values: dict[str, object] = field(default_factory=dict)  # 欄位 → 值；空白或讀不到的是 None
    notes: dict[str, str] = field(default_factory=dict)  # 欄位 → 讀檔時的問題
    conflicts: frozenset[str] = frozenset()  # 好幾列不同、留空要由作業人員填的欄
    source: Path | None = None
    lines: tuple[int, ...] = ()
    unresolved: frozenset[str] = frozenset()  # 起單建檔算不出來、留空要由作業人員填的欄（例：Strike date）

    @property
    def found(self) -> bool:
        return bool(self.lines)

    @property
    def must_fill(self) -> frozenset[str]:
        """一定要作業人員填、不用資料庫的值補的欄。"""
        return self.conflicts | self.unresolved


def collect_orders(
    text: str, path: Path, issuer_prefixes: Mapping[str, str], calendar: TradingCalendar
) -> tuple[OrderRow, ...]:
    """讀起單建檔，依貼上的順序回傳每檔的結果（重複的 TDCC 只算一次）。

    issuer_prefixes 是上手編號對照（三碼 → 上手代號）；calendar 是交易所假日表（算明日開盤價的 Strike date）。
    """
    tokens = parse_tdccs(text)
    if not tokens:
        raise OrderTermsError("沒有輸入 TDCC")
    return orders_from(tokens, read_sheet(path), path, issuer_prefixes, calendar)


def orders_from(
    tdccs: Sequence[str],
    found: Mapping[str, list[tuple[int, dict[str, object]]]],
    path: Path,
    issuer_prefixes: Mapping[str, str],
    calendar: TradingCalendar,
) -> tuple[OrderRow, ...]:
    """已讀出的起單建檔格子（`read_sheet`／`sheet_rows`）→ 每檔 TDCC 的結果，依 `tdccs` 的順序；
    `path` 是讀的那個檔（備援檔是整份備援檔，#613），記在 `OrderRow.source`。"""
    return tuple(_row_for(tdcc, found.get(tdcc, []), path, issuer_prefixes, calendar) for tdcc in tdccs)


def read_sheet(path: Path) -> dict[str, list[tuple[int, dict[str, object]]]]:
    """起單建檔每列的原始格子：TDCC → [(Excel 列號, {欄位: 格子的值})]。格式不對時丟 `OrderTermsError`。

    每天的起單建檔只有一張工作表；備援檔（#613）的起單建檔分頁用 `sheet_rows` 讀，規則相同。"""
    if not path.is_file():
        raise OrderTermsError(f"起單建檔不存在：{path}")
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl 對壞檔會丟各種錯誤
        raise OrderTermsError(f"起單建檔打不開：{path.name}（{exc}）") from exc
    try:
        if len(workbook.worksheets) != 1:
            raise OrderTermsError(
                f"{path.name} 有 {len(workbook.worksheets)} 張工作表；請選每天的起單建檔（只有一張工作表）"
            )
        rows = list(workbook.worksheets[0].iter_rows(values_only=True))
    finally:
        workbook.close()
    return sheet_rows(rows, path.name)


def sheet_rows(rows: Sequence[tuple[object, ...]], label: str) -> dict[str, list[tuple[int, dict[str, object]]]]:
    """一張起單建檔工作表的列（`iter_rows(values_only=True)`，從第 1 列起）→ 同 `read_sheet`；
    `label` 是錯誤訊息裡怎麼稱呼這張表。表頭找不到、少欄或重複時丟 `OrderHeaderError`。"""
    header_at, columns = _find_header(rows, label)
    found: dict[str, list[tuple[int, dict[str, object]]]] = {}
    for number, row in enumerate(rows[header_at + 1 :], header_at + 2):
        cells = {name: row[i] if i < len(row) else None for name, i in columns.items()}
        tdcc = cells.pop(TDCC_FIELD)
        if tdcc is None or str(tdcc).strip() == "":
            continue
        found.setdefault(str(tdcc).strip(), []).append((number, cells))
    return found


def _find_header(rows: Sequence[tuple[object, ...]], label: str) -> tuple[int, dict[str, int]]:
    """前幾列裡有 TDCC 的那列是表頭；回傳 (列的位置, {欄位: 欄的位置})。少欄或同一欄出現兩次時丟錯。"""
    for at, row in enumerate(rows[:_HEADER_ROWS]):
        headers = [str(cell).strip().casefold() if cell is not None else "" for cell in row]
        if TDCC_FIELD.casefold() not in headers:
            continue
        columns: dict[str, int] = {}
        for i, header in enumerate(headers):
            name = _HEADERS.get(header)
            if name is None:
                continue
            if name in columns:
                raise OrderHeaderError(label, f"的表頭有兩欄都是「{name}」")
            columns[name] = i
        missing = [name for name in (TDCC_FIELD, *SHEET_FIELDS) if name not in columns]
        if missing:
            raise OrderHeaderError(label, f"的表頭少了：{'、'.join(missing)}")
        return at, columns
    raise OrderHeaderError(label, f"前 {_HEADER_ROWS} 列找不到表頭（TDCC）", "；請選每天的起單建檔")


def _row_for(
    tdcc: str,
    lines: list[tuple[int, dict[str, object]]],
    path: Path,
    issuer_prefixes: Mapping[str, str],
    calendar: TradingCalendar,
) -> OrderRow:
    if not is_tdcc(tdcc):
        return OrderRow(tdcc, PENDING, notes={TDCC_FIELD: "TDCC 要剛好 12 碼數字"})
    issuer = issuer_prefixes.get(tdcc[:3], "")
    if not lines:
        return OrderRow(tdcc, NOT_FOUND, issuer, notes={TDCC_FIELD: f"{path.name} 裡沒有這檔"}, source=path)
    numbers = tuple(number for number, _ in lines)
    parsed = [_parse_line(cells) for _, cells in lines]
    values: dict[str, object] = {}
    notes: dict[str, str] = {}
    conflicts: set[str] = set()
    for name in SHEET_FIELDS:
        keys = {_compare_key(name, line[name], cells.get(name)) for line, (_, cells) in zip(parsed, lines, strict=True)}
        if len(keys) > 1:
            conflicts.add(name)
            values[name] = None
            shown = [_shown(cells.get(name)) for _, cells in lines]
            listed = "、".join(f"第 {n} 列「{s or '空白'}」" for n, s in zip(numbers, shown, strict=True))
            notes[name] = f"這檔有 {len(lines)} 列，這欄不同：{listed}；請填正確的值"
            continue
        values[name], note = parsed[0][name]
        if note:
            notes[name] = note
    unresolved: set[str] = set()
    next_open = is_next_open(lines[0][1].get(PRICING_FIELD))
    if conflicts & {TRADE_FIELD, PRICING_FIELD}:
        conflicts.add(STRIKE_FIELD)
        values[STRIKE_FIELD] = None
        notes[STRIKE_FIELD] = "Trade date 或期初價格好幾列不同，算不出來；請填正確的值"
    elif next_open and conflicts & set(UNDERLYINGS):
        unresolved.add(STRIKE_FIELD)
        values[STRIKE_FIELD] = None
        notes[STRIKE_FIELD] = f"期初價格是{NEXT_OPEN}，BBG Code 好幾列不同，算不出來；請填下一個營業日"
    else:
        values[STRIKE_FIELD], note = _strike_date(values, next_open, calendar)
        if note:
            unresolved.add(STRIKE_FIELD)
            notes[STRIKE_FIELD] = note
    values[PARTICIPATION_FIELD] = (
        None  # 起單建檔沒有這欄（Product 寫了型態時下面照型態填）；BEN 的預設值在 `draft_from` 帶
    )
    values[LOOKBACK_FIELD] = None  # 起單建檔沒有這欄；資料庫已有的值由 `product_terms.draft_from` 帶
    values[COUPON_BARRIER_FIELD] = None  # 起單建檔沒有這欄；DACN 的預設值在 `product_terms.draft_from` 帶
    values[KO_STEP_FIELD] = None  # 起單建檔沒有這欄；Stepdown 在確認視窗填（#537），資料庫已有的值由 `draft_from` 帶
    payoff = payoff_product(values.get("Product"))
    if payoff is not None:  # 「Regular BEN」「Digital BEN」：Product 存 BEN、參與率照型態（#678）
        values["Product"], values[PARTICIPATION_FIELD] = payoff
    rule = product_rule(values.get("Product"))
    if rule is not None:
        _apply_rule(rule, values, notes, conflicts)
    if not issuer:
        notes[TDCC_FIELD] = unknown_issuer(tdcc)
    status = PENDING if notes else READ
    return OrderRow(tdcc, status, issuer, values, notes, frozenset(conflicts), path, numbers, frozenset(unresolved))


def _apply_rule(rule: ProductRule, values: dict[str, object], notes: dict[str, str], conflicts: set[str]) -> None:
    """商品規則指定的欄一律照規則填，起單建檔的值與問題都不算：要搬的欄（BEN 的 KO Barrier (%) 是紅利門檻）連同讀不懂、
    好幾列不同的問題搬過去（#406），再套固定值（BEN 不會提前出場、沒有 KI，#373）。"""
    for source, target in rule.moved_fields().items():
        _move(source, target, values, notes, conflicts)
    # 天期好幾列不同時是空白，Non-Call 跟著空白，天期填好前要作業人員填
    for name, value in rule.order_overrides(values.get("Tenor (m)")).items():
        values[name] = value
        notes.pop(name, None)
        conflicts.discard(name)


def _move(source: str, target: str, values: dict[str, object], notes: dict[str, str], conflicts: set[str]) -> None:
    """把一欄的值與問題搬到另一欄，原本那欄空白、沒有問題。"""
    values[target], values[source] = values.get(source), None
    if source in notes:
        notes[target] = notes.pop(source)
    if source in conflicts:
        conflicts.discard(source)
        conflicts.add(target)


def unknown_issuer(tdcc: str) -> str:
    """TDCC 前三碼不在上手編號對照時的說明（讀取與匯入檢查共用）。"""
    return f"TDCC 前三碼 {tdcc[:3]} 不在上手編號對照"


def describe(problems: Mapping[str, str]) -> str:
    """{欄位: 問題} → 一行說明（讀取時的問題 `OrderRow.notes` 與 `product_terms.problems` 共用）。"""
    return "；".join(f"{name}：{text}" for name, text in problems.items())


def _compare_key(name: str, parsed: tuple[object, str], raw: object) -> object:
    """重複列比較用：比解讀後的值（`DAILY MEMORY` 和 `Daily Memory` 一樣）；讀不到的比原本的字；
    期初價格的明日開盤價和開盤價不同。"""
    value, note = parsed
    if note:
        return ("", _shown(raw))
    if name == PRICING_FIELD:
        return (value, is_next_open(raw))
    return value


def _strike_date(values: Mapping[str, object], next_open: bool, calendar: TradingCalendar) -> tuple[object, str]:
    """(Strike date, 算不出來時的說明)：明日開盤價是交易日之後標的市場的下一個營業日，其他等於 Trade date。"""
    trade = values.get(TRADE_FIELD)
    if not next_open:
        return trade, ""
    if not isinstance(trade, dt.date):
        return None, f"期初價格是{NEXT_OPEN}，Trade date 空白，算不出來"
    tickers = [str(v) for name in UNDERLYINGS if (v := values.get(name))]
    found = calendar.next_trading_day(trade, tickers)
    if found.uncertain:
        return None, f"期初價格是{NEXT_OPEN}，{found.uncertain}；請填下一個營業日"
    return found.day, ""


def is_next_open(raw: object) -> bool:
    """起單建檔期初價格的格子寫「明日開盤價」（#101）；備援核對（#614）也用它決定進場價取「日股開盤」。"""
    return isinstance(raw, str) and raw.strip() == NEXT_OPEN


def _parse_line(cells: Mapping[str, object]) -> dict[str, tuple[object, str]]:
    """一列起單建檔上每一欄 → (值, 讀不到時的說明)；明日開盤價的期初價格是開盤價。"""
    parsed: dict[str, tuple[object, str]] = {}
    for name in SHEET_FIELDS:
        raw = cells.get(name)
        if name == PRICING_FIELD and is_next_open(raw):
            parsed[name] = (OPEN, "")
            continue
        try:
            parsed[name] = (parse_field(name, raw), "")
        except ValueError as exc:
            parsed[name] = (None, f"讀到「{_shown(raw)}」，{exc}")
    return parsed


def _shown(raw: object) -> str:
    """格子的值寫成說明裡的字（日期不帶時間）。"""
    if raw is None:
        return ""
    if isinstance(raw, dt.datetime) and raw.time() == dt.time():
        return raw.date().isoformat()
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return str(raw).strip()


# ---------- 欄位的值 ----------


def parse_field(name: str, raw: object) -> object:
    """起單建檔的格子或畫面打的字 → 欄位的值；空白（含 `-`）回傳 None，不認得時丟 ValueError（中文說明）。

    和 `sheet_cells` 不同（#207）：百分比可以帶 `%`、不取位數，日期多收 `15-Oct-26` 這類寫法、不收有時間的，
    選項不分大小寫。
    """
    kind = KINDS[name]
    if raw is None or isinstance(raw, str) and raw.strip() in _EMPTY:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"要填{kind.value}")
    if kind is FieldKind.DATE:
        if isinstance(raw, dt.datetime):
            if raw.time() != dt.time():
                raise ValueError("日期不能有時間")
            return raw.date()
        if isinstance(raw, dt.date):
            return raw
        if isinstance(raw, str):
            try:
                return parse_date(raw.strip())
            except ValueError:
                pass
        raise ValueError("日期要寫成 2026-10-21")
    if kind is FieldKind.PERCENT:
        if isinstance(raw, int | float | Decimal):
            return plain(Decimal(str(raw)))
        cleaned = str(raw).replace(",", "").strip().removesuffix("%").strip()
        if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", cleaned):
            raise ValueError("不是數字")
        return plain(Decimal(cleaned))
    if kind is FieldKind.INT:
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float) and raw.is_integer():
            return int(raw)
        text = str(raw).strip()
        if not re.fullmatch(r"[0-9]+", text):
            raise ValueError("不是整數")
        return int(text)
    text = _shown(raw)
    if kind is FieldKind.CHOICE:
        for choice in CHOICES[name]:
            if choice.casefold() == text.casefold():
                return choice
        raise ValueError(f"要選 {'／'.join(CHOICES[name])}")
    return text


def format_field(value: object) -> str:
    """欄位的值 → 畫面顯示的文字。"""
    if value is None:
        return ""
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(plain(value), "f")
    return str(value)


def parse_date(text: str) -> dt.date:
    """`2026-10-13`、`2026/10/13`、`15-Oct-26`、`20-Oct-2026`、`20Oct26`。"""
    m = re.fullmatch(r"([0-9]{4})[-/]([0-9]{1,2})[-/]([0-9]{1,2})", text)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"([0-9]{1,2})[- ]?([A-Za-z]{3})[- ]?([0-9]{2}|[0-9]{4})", text)
    if m and m.group(2).lower() in _MONTHS:
        year = int(m.group(3))
        return dt.date(year + 2000 if year < 100 else year, _MONTHS[m.group(2).lower()], int(m.group(1)))
    raise ValueError(text)

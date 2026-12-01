"""備援檔（#613、ADR 0035、路線圖 #611）：一天一份的 Excel，讀成型別化的資料，不連資料庫、不 import `psycopg`。

對外是 `read_backup`（讀一份備援檔）與 `write_template`（寫一份空白範本，只有表頭）。六個分頁：

| 分頁 | 讀法 |
| --- | --- |
| 交易明細 | 同每日更新的交易明細（`daily_import.read_daily_sheets`：新舊版面、取消列、FC1／FC2） |
| BBG_DATA | 同每日更新的 BBG_Data（C1 取價日、`PRICE_HEADERS`），同一個讀取端 |
| 日股開盤(需要再貼) | 第 1 列表頭同回補股價 CSV（`PRICE_CSV_HEADERS`）；只讀取價日、代碼、開盤價 → `OpeningPrices` |
| 起單建檔 | 同每天的起單建檔（`order_terms.sheet_rows`）；`BackupBook.order_rows` 解讀成 `OrderRow` |
| 信箱（範本隱藏） | 第 1 列表頭 `MAILBOX_HEADERS`，一人一列 → `mailbox.Mailbox`；檢查同 `person_from`／`alias_from` |
| 評等（範本隱藏） | 第 1 列表頭 `RATING_HEADERS`，一個機構一個生效日一列 → `credit_ratings.RatingRows`；檢查同 `entity_from`／`rating_from` |

規則：
- 整份不能用時丟 `BackupBookError`（`OperatorError`），訊息寫出哪一頁、缺什麼：打不開、缺分頁（一次列出全部）、
  同一個分頁有兩種寫法、表頭不對、交易明細與 BBG_DATA 照每日匯入整份不匯入的情況（含 C1 不是日期、沒有任何股價）、
  起單建檔找不到表頭或少欄、日股開盤的取價日不只一天（使用者 2026-12-01 定案：不改成只略過那些列）。
- 個別列的問題不讓整份失敗：交易明細與 BBG_DATA 的照每日匯入記在 `DailyFile`（擋下、取消、股價不是數字、代碼衝突）；
  起單建檔的格子讀不懂記在 `OrderRow.notes`；日股開盤、信箱、評等的記在 `BackupBook.problems`，那一列（或那個別名）不讀。
- 正式分頁名稱是範本上的名稱（使用者 2026-12-01 定案）：交易明細、起單建檔、BBG_DATA、日股開盤(需要再貼)、信箱、評等。
  比對時前後空白、全半形與大小寫都不管，也接受 #611 原本的名稱（BBG_Data、今日日股開盤）。
  信箱、評等在範本裡隱藏（`HIDDEN_SHEETS`）；讀取時隱藏的分頁照讀。表頭後面多出的欄不讀、不算錯。
- 日股開盤只放當天的開盤價（ADR 0035）：取價日要是同一天；整頁都沒有代碼時 `price_date` 是 None（那天沒有
  明日開盤價的商品就不用貼），缺價格由算核對條件的地方（#614）處理。
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

import openpyxl
from openpyxl.utils import get_column_letter

from fcn_checker.rating_formats import GUARANTOR
from sp_workflow import credit_ratings, daily_import, order_terms, sheet_cells
from sp_workflow.credit_ratings import INITIAL, CreditRatingError, Entity, Rating, RatingRows
from sp_workflow.daily_import import PRICE_CSV_HEADERS, PRICE_HEADERS, TRADE_HEADERS, DailyFile, DailyImportError
from sp_workflow.database import OperatorError
from sp_workflow.mailbox import Mailbox, MailboxError, Person, alias_from, name_key, person_from
from sp_workflow.order_terms import OrderRow, OrderTermsError

if TYPE_CHECKING:
    from fcn_checker.trading_calendar import TradingCalendar

TRADE_SHEET = daily_import.TRADE_SHEET  # 交易明細
ORDER_SHEET = "起單建檔"
PRICE_SHEET = "BBG_DATA"
OPEN_SHEET = "日股開盤(需要再貼)"
MAILBOX_SHEET = "信箱"
RATING_SHEET = "評等"
# 分頁 → 接受的名稱：第一個是正式名稱、範本印的（使用者 2026-12-01 定案）；後面是 #611 原本的名稱
SHEET_NAMES: Mapping[str, tuple[str, ...]] = {
    TRADE_SHEET: (TRADE_SHEET,),
    ORDER_SHEET: (ORDER_SHEET,),
    PRICE_SHEET: (PRICE_SHEET, daily_import.PRICE_SHEET),
    OPEN_SHEET: (OPEN_SHEET, "今日日股開盤"),
    MAILBOX_SHEET: (MAILBOX_SHEET,),
    RATING_SHEET: (RATING_SHEET,),
}
HIDDEN_SHEETS = (MAILBOX_SHEET, RATING_SHEET)  # 人維護的兩頁，範本裡隱藏（使用者 2026-12-01 定案）

# 日股開盤：第 1 列表頭同回補股價 CSV（使用者的範例兩者完全相同），只讀取價日、代碼、開盤價
OPEN_HEADERS = PRICE_CSV_HEADERS
_OPEN_DATE, _OPEN_CODE, _OPEN_PRICE = 0, 1, 4
# 信箱：一人一列，同信箱維護畫面的欄；別名用「、」「,」「;」或換行分開
MAILBOX_HEADERS = ("名字", "信箱", "單位", "固定副本", "別名")
# 評等：一個機構一個生效日一列，同評等維護畫面的欄；生效日空白或「最初」是第一批評等（不設起始日）
RATING_HEADERS = ("上手", "角色", "名稱", "標準普爾", "穆迪", "惠譽", "生效日")
INITIAL_LABEL = "最初"

_HEADER_ROW = 1  # 日股開盤、信箱、評等的表頭列
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")  # 同資料庫 mailbox.person_email_format（0002）
_ALIAS_SPLIT = re.compile(r"[、,，;；\n]")
_YES = frozenset(("是", "y", "yes", "v", "true", "1"))
_NO = frozenset(("", "否", "n", "no", "false", "0"))
_NO_RATING = frozenset(("", "-", "—", "－"))

# 範本的起單建檔表頭：同每天的起單建檔（No. 之後），讀的時候不看位置、不分大小寫
_ORDER_TEMPLATE_HEADERS = (
    "TDCC", "Product", "Currency", "Guaranteed Periods (m)", "BBG Code 1", "BBG Code 2", "BBG Code 3", "BBG Code 4",
    "BBG Code 5", "Strike (%)", "KO Type", "KO Barrier (%)", "Coupon p.a. (%)", "UF (%)", "Tenor (m)", "Barrier Type",
    "KI Barrier (%)", "Observation Frequency (m)", "OTC", "Funding Spread (bps)",
    "Effective Date Offset(Calendar Days)", "Trade date", "Issue date", "Final valuation date", "Maturity date",
    "期初價格", "起單FC",
)  # fmt: skip


class BackupBookError(OperatorError):
    """整份備援檔不能用；訊息是給作業人員看的中文，寫出哪一頁、缺什麼。"""


@dataclass(frozen=True)
class BookProblem:
    """日股開盤、信箱、評等某一列的問題；那一列（或那個別名）不讀，其他列照讀。"""

    sheet: str  # 檔案裡的分頁名稱
    row: int  # Excel 列號
    detail: str

    def __str__(self) -> str:
        return f"「{self.sheet}」第 {self.row} 列：{self.detail}"


@dataclass(frozen=True)
class OpeningPrices:
    """日股開盤：開盤那一天與各代碼當天的開盤價。"""

    price_date: dt.date | None  # 取價日（開盤那一天）；整頁沒有代碼時是 None
    opens: Mapping[str, Decimal] = field(default_factory=dict)  # 代碼（只去頭尾空白）→ 開盤價
    conflicts: tuple[str, ...] = ()  # 同一個代碼好幾列、開盤價不同，不在 `opens`


@dataclass(frozen=True)
class BackupBook:
    """`read_backup` 讀出的一份備援檔。"""

    path: Path
    sheets: Mapping[str, str]  # 分頁（`SHEET_NAMES` 的鍵）→ 檔案裡實際的名稱
    daily: DailyFile  # 交易明細＋BBG_DATA（`daily.prices` 一定有）
    orders: Mapping[str, list[tuple[int, dict[str, object]]]]  # 起單建檔的原始格子，同 `order_terms.read_sheet`
    opens: OpeningPrices
    mailbox: Mailbox
    ratings: RatingRows
    problems: tuple[BookProblem, ...] = ()  # 日股開盤、信箱、評等的個別列問題

    @property
    def prices(self) -> daily_import.DailyPrices:
        assert self.daily.prices is not None  # read_backup 一定讀 BBG_DATA
        return self.daily.prices

    def order_rows(self, issuer_prefixes: Mapping[str, str], calendar: TradingCalendar) -> tuple[OrderRow, ...]:
        """起單建檔每一檔的解讀結果（同 `order_terms.collect_orders`），依起單建檔上第一次出現的順序。"""
        return order_terms.orders_from(tuple(self.orders), self.orders, self.path, issuer_prefixes, calendar)


def read_backup(path: Path) -> BackupBook:
    """讀一份備援檔，不連資料庫。整份不能用時丟 `BackupBookError`；個別列的問題記在回傳值（見 module 說明）。"""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl 對壞檔會丟各種錯誤
        raise BackupBookError(f"打不開備援檔：{path}（{exc}）") from exc
    try:
        sheets = _find_sheets(wb.sheetnames)
        try:
            daily = daily_import.read_daily_sheets(wb[sheets[TRADE_SHEET]], wb[sheets[PRICE_SHEET]])
        except DailyImportError as exc:
            raise BackupBookError(f"備援檔不能用：{exc}") from exc
        try:
            orders = order_terms.sheet_rows(_rows(wb[sheets[ORDER_SHEET]]), f"備援檔「{sheets[ORDER_SHEET]}」")
        except OrderTermsError as exc:
            raise BackupBookError(f"備援檔不能用：{exc}") from exc
        problems: list[BookProblem] = []
        opens = _read_opens(sheets[OPEN_SHEET], _rows(wb[sheets[OPEN_SHEET]]), problems)
        mailbox = _read_mailbox(sheets[MAILBOX_SHEET], _rows(wb[sheets[MAILBOX_SHEET]]), problems)
        ratings = _read_ratings(sheets[RATING_SHEET], _rows(wb[sheets[RATING_SHEET]]), problems)
    finally:
        wb.close()
    return BackupBook(path, sheets, daily, orders, opens, mailbox, ratings, tuple(problems))


def write_template(path: Path) -> Path:
    """寫一份空白的備援檔範本：六個分頁用正式名稱、只有表頭（同 `read_backup` 認的位置），沒有任何資料；
    信箱、評等兩頁隱藏（`HIDDEN_SHEETS`）。"""
    wb = openpyxl.Workbook()
    trades = wb.active
    trades.title = TRADE_SHEET
    trades.append(list(TRADE_HEADERS))
    orders = wb.create_sheet(ORDER_SHEET)  # 同每天的起單建檔：第 2 列表頭、從 B 欄開始
    orders.append([])
    orders.append([None, "No.", *_ORDER_TEMPLATE_HEADERS])
    prices = wb.create_sheet(PRICE_SHEET)  # 同每日更新：C1 取價日、第 2 列從 B 欄起是欄名、第 4 列起每列一檔
    prices.append([None, None, None])
    prices.append([None, *PRICE_HEADERS])
    for name, headers in ((OPEN_SHEET, OPEN_HEADERS), (MAILBOX_SHEET, MAILBOX_HEADERS), (RATING_SHEET, RATING_HEADERS)):
        wb.create_sheet(name).append(list(headers))
    for name in HIDDEN_SHEETS:
        wb[name].sheet_state = "hidden"
    wb.save(path)
    return path


# ---------- 分頁 ----------


def _sheet_key(name: str) -> str:
    """比對分頁名稱用：全半形統一、去頭尾空白、不分大小寫。"""
    return unicodedata.normalize("NFKC", name).strip().casefold()


def _find_sheets(names: Sequence[str]) -> dict[str, str]:
    """分頁 → 檔案裡的名稱。缺分頁時一次列出全部；同一個分頁有兩種寫法時不知道讀哪一個，整份不讀。"""
    found: dict[str, str] = {}
    missing: list[str] = []
    for sheet, accepted in SHEET_NAMES.items():
        keys = {_sheet_key(a) for a in accepted}
        matches = [name for name in names if _sheet_key(name) in keys]
        if len(matches) > 1:
            listed = "、".join(f"「{m}」" for m in matches)
            raise BackupBookError(f"備援檔有 {len(matches)} 個分頁都是{sheet}：{listed}，不知道讀哪一個；請只留一個")
        if matches:
            found[sheet] = matches[0]
        else:
            missing.append(sheet if len(accepted) == 1 else f"{sheet}（或 {'、'.join(accepted[1:])}）")
    if missing:
        raise BackupBookError(f"備援檔缺少分頁：{'、'.join(missing)}，整份不讀")
    return found


def _rows(sheet: Any) -> list[tuple[object, ...]]:
    return [tuple(row) for row in sheet.iter_rows(values_only=True)]


def _check_headers(title: str, rows: Sequence[tuple[object, ...]], expected: Sequence[str]) -> None:
    """第 1 列從 A 欄起要依序是 `expected`（後面多的欄不看）；不同時整份不讀，指出第一個不同的欄。"""
    header = rows[_HEADER_ROW - 1] if rows else ()
    for i, want in enumerate(expected):
        got = sheet_cells.text(header[i] if i < len(header) else None, dash_is_none=False)
        if got != want:
            where = f"{get_column_letter(i + 1)}{_HEADER_ROW}"
            raise BackupBookError(
                f"備援檔「{title}」的表頭不對，整份不讀：{where} 應為「{want}」，實際是「{got or '空白'}」"
            )


def _data_rows(rows: Sequence[tuple[object, ...]], width: int) -> list[tuple[int, tuple[object, ...]]]:
    """表頭之後的列：(Excel 列號, 補齊到 `width` 格的值)；整列空白的略過。"""
    found = []
    for number, row in enumerate(rows[_HEADER_ROW:], _HEADER_ROW + 1):
        cells = (row + (None,) * width)[:width]
        if any(sheet_cells.text(v, dash_is_none=False) is not None for v in cells):
            found.append((number, cells))
    return found


def _shown(value: object) -> str:
    return sheet_cells.text(value, dash_is_none=False) or "空白"


# ---------- 日股開盤 ----------


def _read_opens(title: str, rows: Sequence[tuple[object, ...]], problems: list[BookProblem]) -> OpeningPrices:
    _check_headers(title, rows, OPEN_HEADERS)
    opens: dict[str, Decimal] = {}
    conflicts: list[str] = []
    first_row: dict[str, int] = {}  # 代碼 → 第一次出現的列號
    dates: dict[dt.date, int] = {}  # 取價日 → 第一次出現的列號
    for number, row in _data_rows(rows, len(OPEN_HEADERS)):
        code = sheet_cells.text(row[_OPEN_CODE], dash_is_none=False)
        if code is None:
            continue  # 代碼空白的列略過（同 BBG_Data）
        problem = _open_problem(row)
        if problem:
            problems.append(BookProblem(title, number, f"{code}：{problem}，這列不讀"))
            continue
        day = sheet_cells.date(row[_OPEN_DATE])
        price = sheet_cells.decimal(row[_OPEN_PRICE])
        assert day is not None and price is not None  # _open_problem 已擋下空白與格式不對
        dates.setdefault(day, number)
        if code in conflicts:
            continue
        if code not in opens:
            opens[code], first_row[code] = price, number
        elif opens[code] != price:
            del opens[code]
            conflicts.append(code)
            problems.append(
                BookProblem(title, number, f"{code}：和第 {first_row[code]} 列的開盤價不同，這個代碼的開盤價不能用")
            )
    if len(dates) > 1:
        shown = "、".join(f"{d:%Y-%m-%d}（第 {n} 列起）" for d, n in sorted(dates.items()))
        raise BackupBookError(f"備援檔「{title}」的取價日不只一天：{shown}，整份不讀；這一頁只放當天的開盤價")
    return OpeningPrices(next(iter(dates), None), opens, tuple(conflicts))


def _open_problem(row: Sequence[object]) -> str:
    """一列開盤價的取價日、開盤價讀不懂或空白時的說明；沒問題是空字串。"""
    try:
        if sheet_cells.date(row[_OPEN_DATE]) is None:
            return f"{OPEN_HEADERS[_OPEN_DATE]}空白"
    except ValueError:
        return f"{OPEN_HEADERS[_OPEN_DATE]}「{_shown(row[_OPEN_DATE])}」不是日期"
    try:
        if sheet_cells.decimal(row[_OPEN_PRICE]) is None:
            return f"{OPEN_HEADERS[_OPEN_PRICE]}空白"
    except ValueError:
        return f"{OPEN_HEADERS[_OPEN_PRICE]}「{_shown(row[_OPEN_PRICE])}」不是數字"
    return ""


# ---------- 信箱 ----------


def _read_mailbox(title: str, rows: Sequence[tuple[object, ...]], problems: list[BookProblem]) -> Mailbox:
    _check_headers(title, rows, MAILBOX_HEADERS)
    people: dict[str, tuple[int, Person]] = {}  # 名字（比對用）→ (列號, 人員)
    aliases: dict[str, tuple[int, str]] = {}  # 別名（比對用）→ (列號, 人員名字)
    for number, row in _data_rows(rows, len(MAILBOX_HEADERS)):
        name, email, unit, cc, alias_text = (sheet_cells.text(v, dash_is_none=False) or "" for v in row)

        def problem(detail: str, number: int = number) -> None:
            problems.append(BookProblem(title, number, detail))

        fixed_cc = _fixed_cc(cc)
        if fixed_cc is None:
            problem(f"固定副本「{cc}」看不懂（填「是」或空白），這列不讀")
            continue
        try:
            person = person_from(name, email, unit, fixed_cc)
        except MailboxError as exc:
            problem(f"{exc}這列不讀")
            continue
        if not _EMAIL.fullmatch(person.email):
            problem(f"信箱「{person.email}」格式不對（要像 name@example.com），這列不讀")
            continue
        key = name_key(person.name)
        if key in people:
            problem(f"名字「{person.name}」在第 {people[key][0]} 列已經有了（不分大小寫），這列不讀")
            continue
        people[key] = (number, person)
        for text in _ALIAS_SPLIT.split(alias_text):
            if not text.strip():
                continue
            alias = alias_from(text, person.name)
            alias_key = name_key(alias.alias)
            if alias_key in aliases:
                first, owner = aliases[alias_key]
                problem(f"別名「{alias.alias}」在第 {first} 列（{owner}）已經用過（不分大小寫），這個別名不讀")
                continue
            aliases[alias_key] = (number, alias.person_name)
    ordered = sorted((person for _, person in people.values()), key=lambda p: (name_key(p.name), p.name))
    return Mailbox(tuple(ordered), {key: owner for key, (_, owner) in aliases.items()})


def _fixed_cc(text: str) -> bool | None:
    key = text.strip().casefold()
    if key in _YES:
        return True
    if key in _NO:
        return False
    return None


# ---------- 評等 ----------


def _read_ratings(title: str, rows: Sequence[tuple[object, ...]], problems: list[BookProblem]) -> RatingRows:
    _check_headers(title, rows, RATING_HEADERS)
    entities: dict[tuple[str, str], tuple[int, Entity]] = {}
    ratings: dict[tuple[str, str, dt.date], tuple[int, Rating]] = {}
    for number, row in _data_rows(rows, len(RATING_HEADERS)):
        issuer, role, name, sp, moodys, fitch = (sheet_cells.text(v, dash_is_none=False) or "" for v in row[:6])
        raw_day = row[6]

        def problem(detail: str, number: int = number) -> None:
            problems.append(BookProblem(title, number, detail))

        rated = _rating_line(issuer, role, name, raw_day, (sp, moodys, fitch))
        if isinstance(rated, str):
            problem(f"{rated}這列不讀")
            continue
        entity, rating = rated
        if entity.key in entities:
            first, known = entities[entity.key]
            if known.name != entity.name:
                problem(f"{entity.issuer} {entity.role}的名稱和第 {first} 列不同，用第 {first} 列的「{known.name}」")
        else:
            entities[entity.key] = (number, entity)
        key = (*entity.key, rating.effective_date)
        if key in ratings:
            day = credit_ratings.effective_label(rating.effective_date)
            problem(f"{entity.issuer} {entity.role}生效日 {day} 在第 {ratings[key][0]} 列已經有了，這列不讀")
            continue
        ratings[key] = (number, rating)
    return RatingRows(
        tuple(sorted((entity for _, entity in entities.values()), key=lambda e: _entity_order(e.key))),
        tuple(
            sorted((rating for _, rating in ratings.values()), key=lambda r: (*_entity_order(r.key), r.effective_date))
        ),
    )


def _entity_order(key: tuple[str, str]) -> tuple[str, bool, str]:
    """排序同資料庫（`credit_ratings.load_rows`）：上手代碼，再來發行機構在前。"""
    issuer, role = key
    return issuer, role == GUARANTOR, role


def _rating_line(
    issuer: str, role: str, name: str, raw_day: object, values: tuple[str, str, str]
) -> tuple[Entity, Rating] | str:
    """評等的一列 → (機構, 評等)；有問題時回傳說明（以「。」結尾）。"""
    try:
        entity = credit_ratings.entity_from(issuer, role, name)
    except CreditRatingError as exc:
        return str(exc)
    day = _effective_date(raw_day)
    if day is None:
        return f"生效日「{_shown(raw_day)}」不是日期（空白或「{INITIAL_LABEL}」是第一批評等）。"
    sp, moodys, fitch = ("" if v.strip() in _NO_RATING else v for v in values)
    try:
        rating = credit_ratings.rating_from(entity.issuer, entity.role, day, sp, moodys, fitch)
    except CreditRatingError as exc:
        return str(exc)
    return entity, rating


def _effective_date(raw: object) -> dt.date | None:
    """生效日：空白或「最初」是 `INITIAL`；不是日期時回傳 None。"""
    text = sheet_cells.text(raw)
    if text is None or text == INITIAL_LABEL:
        return INITIAL
    try:
        return sheet_cells.date(raw)
    except ValueError:
        return None

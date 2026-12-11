"""備援核對的條件來源（#614、ADR 0035、路線圖 #611）：從備援檔在記憶體裡算出核對條件，不連資料庫、不 import `psycopg`。

`BackupSource` 是 `fcn_checker.panel_workflow.DatabaseSource` 的另一個實作，`fcn-batch --backup` 用它：
- `conditions`：依 PDF 檔名的 TDCC，從備援檔（`backup_book.read_backup`，#613）排出 `ConditionSource`，
  列與欄同資料庫來源（`check_source.conditions`）；來源名稱「備援檔」，核對結果檔檔名開頭 `參考條件表_備援`，
  核對紀錄的來源記備援檔的檔名與 sha256。
- `write_back`：什麼都不寫（`NO_WRITE_BACK`）；資料庫仍是唯一的正式紀錄，使用者回來後照平常流程重跑。

每一檔走和資料庫一樣的路，規則與公式都呼叫現有的，不複製：
1. 商品條件：起單建檔那一列照起單資料匯入的規則（`product_terms.import_columns`：商品規則、必填欄、Strike date、
   單位面額預設、UF 換算），排成資料庫商品條件的欄。
2. 核對條件：`check_terms.calculate`（進場價、執行價、下限價、KO 價、分公司配置、交叉比對），交易明細取備援檔的
   交易明細（取消的列不算，同每日匯入），沒有放行過的差異（備援核對不做放行）。股價：
   - 起單建檔的期初價格是「明日開盤價」（`order_terms.is_next_open`）：進場價取「日股開盤」那一頁的開盤價，
     那一頁的日期要等於 Strike date；不等於（例：交易日隔天日本休市）、沒有那個代碼或開盤價衝突時不算、寫出原因。
     資料庫是等下一份 BBG_Data 的「最新開盤價」：所以把那一頁當成「開盤那天的下一天」的股價檔交給 `calculate`，
     假日表檢查照舊（Strike date 要是那個市場的交易日）。
   - 其他商品取 BBG_DATA（取價日要比 Strike date 晚，假日表檢查照舊）；VWAP 留空由 TS 回填。
3. 風險等級：`risk_level.assess`，波動率取備援檔的 BBG_DATA（正式算法取取價日等於交易日那一份，備援檔只有當天的；
   BBG_DATA 的取價日比交易日晚時當成交易日那一份交給 `assess`，ADR 0035 已知差一天），評等取備援檔的評等分頁，
   ETF 清單只看設定檔（`risk_level.config_etfs`：備用清單＋補充 ETF）。
4. 排列：同一個 `check_source.condition_row`（評等欄同一個 `RatingColumns`）、同一個 `Table.of`。
   風險等級待算的那幾檔，原因寫進條件來源的補充說明（`ConditionSource.notes`，#615），核對頁與 `fcn-batch` 照原樣顯示：
   備援核對沒有進度、人工維護畫面可以查原因。

表上沒有列的原因（`absent`；那一份不核對、需人工覆核、不能人工放行，同資料庫來源）：備援檔的起單建檔沒有這檔、
起單建檔有問題（缺必填欄、同一檔好幾列…）、交易明細沒有這檔或這檔的交易列有問題、明日開盤價取不到開盤價、
BBG_DATA 的取價日沒有晚於 Strike date（貼成交易當天取價的；提示在這份備援檔貼交易日隔天取價的 BBG_DATA）、
核對條件不是「完成」（交叉比對有差異、缺股價…）。

回填通用（#616）：`fill_generic` 以 TDCC 從核對結果檔「回填後」回填 ELN 通用回補格式（`generic_backfill`，
`ResultFileValues`），每格的決策和正式視窗同一份。核對結果檔沒有 Strike date，明日開盤價的 Strike date 照起單資料匯入的
規則從備援檔的起單建檔算（`later_strikes`，同 `order_terms.orders_from`）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from fcn_checker.condition_source import ConditionSource
from fcn_checker.orders.reference import Table
from sp_workflow.backup_book import OPEN_SHEET, PRICE_SHEET, BackupBook, BackupBookError, read_backup
from sp_workflow.check_source import IssuerCodes, RatingColumns, condition_row
from sp_workflow.check_terms import CHECK_TRADE_COLUMNS, DONE, WAIT_PRICES, Quote, TradeRow, calculate, terms_of
from sp_workflow.file_tools import sha256_file
from sp_workflow.generic_backfill import GenericBackfillError, GenericReceipt, ResultFileValues, backfill
from sp_workflow.import_config import ImportConfig, ImportConfigError, load_import_config
from sp_workflow.order_terms import NOT_FOUND, OrderRow, describe, is_next_open, orders_from
from sp_workflow.product_record import PRICING_FIELD, STRIKE_FIELD, TRADE_FIELD
from sp_workflow.product_store import Stored, issuer_code
from sp_workflow.product_terms import import_columns
from sp_workflow.risk_level import PENDING, RiskLevel, RiskTerms, Volatility, assess, config_etfs
from sp_workflow.status import ProductSource

if TYPE_CHECKING:
    from fcn_checker.batch import BatchOutcome
    from fcn_checker.check_config import ConfigPaths
    from fcn_checker.config import ReferenceFormat
    from fcn_checker.saving import SaveReceipt

NO_WRITE_BACK = "備援核對不寫回資料庫"
_NEXT_DAY = dt.timedelta(days=1)  # 日股開盤那一頁 = 開盤那天的下一天的股價檔（同資料庫的 BBG_Data「最新開盤價」）


def conditions(
    book: BackupBook, tdccs: Sequence[str], fmt: ReferenceFormat, config: ImportConfig, *, digest: str
) -> ConditionSource:
    """依 TDCC 從備援檔排出核對條件（每檔一列，欄位照匯入格式；不寫檔），連同沒有列的 TDCC → 原因。

    `digest` 是讀備援檔之前取的 sha256（核對紀錄的憑證）。"""
    codes = list(dict.fromkeys(tdccs))
    orders = orders_from(codes, book.orders, book.path, config.issuer_prefixes, config.calendar)
    ratings = RatingColumns(book.ratings, IssuerCodes.of(config.issuer_prefixes, fmt))
    rows, absent, notes = [], {}, []
    for row in orders:
        found = _stored(row, book, config)
        if isinstance(found, str):
            absent[row.tdcc] = found
            continue
        risk = _risk(found, book, config)
        rows.append(condition_row(found, fmt, ratings, risk))
        if risk.status == PENDING:
            notes.append(pending_note(row.tdcc, risk.reason))
    return ConditionSource.from_backup(fmt, Table.of(fmt, rows), absent, book.path, digest, notes)


def pending_note(tdcc: str, reason: str) -> str:
    """風險等級待算的一句（#615）：備援核對沒有進度、人工維護畫面，原因要在核對頁看得到。"""
    return f"{tdcc} 風險等級待算（RR 轉人工覆核）：{reason}；備援檔補齊後重新載入預覽"


def _stored(row: OrderRow, book: BackupBook, config: ImportConfig) -> Stored | str:
    """一檔 → 排列用的商品（同資料庫讀到的 `Stored`：沒有鎖住、沒有 ISIN、比價日）；不能核對時回傳原因。"""
    tdcc = row.tdcc
    if row.status is NOT_FOUND:
        return "備援檔的「起單建檔」沒有這檔，不核對"
    if not row.found:  # 同一檔好幾列（#680）
        return f"備援檔的「起單建檔」這檔有問題：{describe(row.notes)}；改好備援檔再核對"
    columns, problems = import_columns(row, config)
    if columns is None:
        return f"備援檔的「起單建檔」這檔有問題：{describe(problems)}；改好備援檔再核對"
    trades = _trades(tdcc, book)
    if isinstance(trades, str):
        return trades
    product = terms_of(tdcc, columns)
    if is_next_open(book.orders[tdcc][0][1].get(PRICING_FIELD)):  # 讀得到的這檔只有一列（#680）
        prices = _opening_prices(product.strike_date, product.underlyings, book)
    else:
        prices = _bbg_prices(product.underlyings, book)
    if isinstance(prices, str):
        return prices
    price_dates, quotes = prices
    calc = calculate(product, trades, price_dates, quotes, (), config.calendar)
    if calc.status == WAIT_PRICES:  # BBG_DATA 貼成交易當天取價的（前一天收盤）：要換成交易日隔天取價的那份
        return (
            f"備援檔「{book.sheets[PRICE_SHEET]}」的取價日 {book.prices.price_date} 沒有晚於 Strike date"
            f" {product.strike_date}，還算不出進場價；請在這份備援檔貼交易日隔天取價的"
            f"「{book.sheets[PRICE_SHEET]}」，再重新載入"
        )
    if calc.status != DONE:
        why = f"（{calc.reason}）" if calc.reason else ""
        return f"從備援檔算的核對條件不是「{DONE}」：{calc.status}{why}；改好備援檔再核對"
    return Stored(
        tdcc=tdcc,
        columns=columns,
        source=ProductSource.ORDER,
        isin=None,
        locked_at=None,
        locked_reason="",
        check=None,  # 不排進表；狀態已確認是完成
        prices=calc.prices,
        autocall=None,
        branches=calc.allocation or (),
    )


def _trades(tdcc: str, book: BackupBook) -> list[TradeRow] | str:
    """備援檔交易明細裡這檔的交易列（取消的不算，同每日匯入）；沒有或有問題時回傳原因。"""
    daily = book.daily
    blocked = [line.detail for line in daily.blocked if line.tdcc == tdcc]
    if blocked:
        return f"備援檔的「交易明細」這檔有問題：{'；'.join(blocked)}；改好備援檔再核對"
    found = daily.trades.get(tdcc)
    if not found:
        why = "這檔的列都已取消" if daily.fcn_tdccs.get(tdcc) is False else "沒有這檔"
        return f"備援檔的「交易明細」{why}，不核對"
    return [TradeRow(*(trade[column] for column in CHECK_TRADE_COLUMNS)) for trade in found]


_Prices = tuple[list[dt.date], dict[tuple[dt.date, str], Quote]]


def _bbg_prices(underlyings: Sequence[str | None], book: BackupBook) -> _Prices:
    """BBG_DATA：一份股價檔（取價日是 C1），同資料庫的 `workflow.daily_price`（衝突的代碼沒有價格）。"""
    prices = book.prices
    day = prices.price_date
    quotes: dict[tuple[dt.date, str], Quote] = {}
    for code in filter(None, underlyings):
        if code in prices.conflicts:
            quotes[(day, code)] = Quote(None, None, conflict=True)
        elif (found := prices.rows.get(code)) is not None:
            quotes[(day, code)] = Quote(found.last_close, found.last_open)
    return [day], quotes


def _opening_prices(strike_date: dt.date | None, underlyings: Sequence[str | None], book: BackupBook) -> _Prices | str:
    """明日開盤價：日股開盤那一頁當成開盤那天的下一天的股價檔（只有最新開盤價）；那一頁的日期要等於 Strike date，
    每個標的都要有開盤價。不能用時回傳原因。"""
    opens = book.opens
    page = book.sheets[OPEN_SHEET]
    if opens.price_date is None:
        return f"期初價格是明日開盤價，備援檔的「{page}」沒有開盤價；日股開盤後貼上再核對"
    if strike_date is None:  # import_columns 已擋下（必填）；保險起見
        return "期初價格是明日開盤價，沒有 Strike date，不核對"
    if opens.price_date != strike_date:
        return (
            f"期初價格是明日開盤價，備援檔「{page}」的日期 {opens.price_date} 不等於 Strike date {strike_date}"
            f"（例如交易日隔天休市），算不出進場價；請在 Strike date 日股開盤後，在這份備援檔重貼「{page}」再重新載入"
        )
    missing = []
    for n, code in enumerate(underlyings, 1):
        if not code:
            continue
        if code in opens.conflicts:
            missing.append(f"UL_{n} {code} 有好幾列、開盤價不同")
        elif code not in opens.opens:
            missing.append(f"UL_{n} {code} 沒有開盤價")
    if missing:
        return f"期初價格是明日開盤價，備援檔「{page}」{'；'.join(missing)}，算不出進場價；補好再核對"
    day = opens.price_date + _NEXT_DAY
    quotes = {(day, code): Quote(None, opens.opens[code]) for code in filter(None, underlyings)}
    return [day], quotes


def _risk(found: Stored, book: BackupBook, config: ImportConfig) -> RiskLevel:
    """風險等級：同一個 `assess`；波動率取備援檔的 BBG_DATA、評等取評等分頁、ETF 只看設定檔（模組說明）。"""
    trade_date = found.columns["trade_date"]
    assert isinstance(trade_date, dt.date)  # import_columns 已擋下空白（必填）
    return risk_of(found.tdcc, found.columns, trade_date, book, config)


def risk_of(
    tdcc: str, columns: Mapping[str, object], trade_date: dt.date, book: BackupBook, config: ImportConfig
) -> RiskLevel:
    """一檔商品條件的欄（交易日、發行機構、天期、標的）在這份備援檔算的風險等級（核對與備援的寄信草稿，#617，用同一個）。
    上手代號先看 TDCC 前三碼（`issuer_code`），所以沒有發行機構欄時照樣算得出來。"""
    underlyings = tuple(columns.get(f"underlying_{n}") for n in range(1, 6))
    issuer = issuer_code(tdcc, str(columns.get("issuer") or ""), config)
    terms = RiskTerms(tdcc, issuer, trade_date, columns.get("tenor_months"), underlyings)
    actual = book.prices.price_date
    day = min(actual, trade_date)  # 比交易日晚的 BBG_DATA 當成交易日那一份（ADR 0035 已知差一天）
    volatilities = {(day, code): Volatility(price.volatility_200d) for code, price in book.prices.rows.items()}
    volatilities |= {(day, code): Volatility(None, conflict=True) for code in book.prices.conflicts}
    risk = assess(terms, [day], volatilities, book.ratings, config.index_underlyings, config_etfs(config))
    return replace(risk, price_date=actual if risk.price_date is not None else None)


class BackupSource:
    """`fcn_checker.panel_workflow.DatabaseSource` 的備援實作（#614）：條件從備援檔算，不連資料庫、不寫回。

    `book` 是備援檔；`paths` 是設定檔位置（審查標準、參考條件表格式、上手編號對照、交易所假日表、風險等級設定）。"""

    def __init__(self, book: Path, paths: ConfigPaths) -> None:
        self.book = Path(book)
        self.paths = paths

    def conditions(self, term_sheets: Sequence[Path], fmt: ReferenceFormat) -> ConditionSource:
        from fcn_checker.identification import file_code
        from fcn_checker.ingestion import IngestionError

        tdccs = [code for code in (file_code(Path(p)) for p in term_sheets) if code]
        try:
            config = load_import_config(self.paths)
            digest = sha256_file(self.book)
            book = read_backup(self.book)
            if sha256_file(self.book) != digest:
                raise IngestionError("source_changed", "讀取期間備援檔已變更，請重新載入預覽。")
        except (BackupBookError, ImportConfigError) as exc:
            raise IngestionError("backup_unavailable", f"從備援檔讀核對條件失敗：{exc}") from exc
        except OSError as exc:
            why = exc.strerror or type(exc).__name__  # 只寫檔名與原因，不印完整路徑
            raise IngestionError(
                "backup_unavailable", f"從備援檔讀核對條件失敗：讀不到 {self.book.name}（{why}）"
            ) from exc
        return conditions(book, tdccs, fmt, config, digest=digest)

    def write_back(self, batch: BatchOutcome, receipt: SaveReceipt) -> str:
        """備援核對不寫資料庫（ADR 0035）：什麼都不做，回一句給作業人員看的話。"""
        return NO_WRITE_BACK


# ---------- 回填通用（#616） ----------


def later_strikes(book: BackupBook, config: ImportConfig) -> dict[str, dt.date | None]:
    """備援檔起單建檔裡每一檔 → Strike date 和 Trade date 不同時（明日開盤價，#598）的 Strike date，其他 None；
    同資料庫的判斷（`generic_backfill._later_strike`）。Strike date 照起單資料匯入的規則算（`order_terms.orders_from`：
    交易所假日表）；算不出來（Trade date 空白、同一檔好幾列、假日表沒涵蓋）的那一檔不在結果裡（看不出是不是明日開盤價）。"""
    out: dict[str, dt.date | None] = {}
    for row in book.order_rows(config.issuer_prefixes, config.calendar):
        strike, trade = row.values.get(STRIKE_FIELD), row.values.get(TRADE_FIELD)
        if isinstance(strike, dt.date) and isinstance(trade, dt.date):
            out[row.tdcc] = strike if strike != trade else None
    return out


def fill_generic(source: Path, result: Path, backup: Path, target: Path, paths: ConfigPaths) -> GenericReceipt:
    """回填通用，不連資料庫（#616、ADR 0035）：ELN 通用回補格式 `source` 以 TDCC 從核對結果檔 `result` 的「回填後」
    回填，寫到 `target`；明日開盤價看備援檔 `backup` 的起單建檔。設定檔、備援檔或核對結果檔讀不了時整份不處理
    （`GenericBackfillError`）。"""
    from fcn_checker.config import load_reference_format
    from fcn_checker.ingestion import IngestionError

    try:
        fmt = load_reference_format(paths.reference_format)
        config = load_import_config(paths)
        book = read_backup(backup)
    except IngestionError as exc:
        raise GenericBackfillError(f"{str(exc).splitlines()[0]}，整份不處理") from exc
    except BackupBookError as exc:
        raise GenericBackfillError(f"{book_problem(exc, backup)}，整份不處理") from exc
    except ImportConfigError as exc:
        raise GenericBackfillError(f"{exc}，整份不處理") from exc
    except OSError as exc:
        why = exc.strerror or type(exc).__name__  # 只寫檔名與原因，不印完整路徑
        raise GenericBackfillError(f"讀不到備援檔 {backup.name}（{why}），整份不處理") from exc
    return backfill(ResultFileValues(result, fmt, later_strikes(book, config)), source, target, fmt)


def book_problem(exc: BackupBookError, backup: Path) -> str:
    """`read_backup` 的訊息給作業人員看：完整路徑只留檔名，去掉結尾的「整份不讀」（呼叫端接「整份不處理」）。"""
    text = str(exc)
    for full in {str(backup), str(backup.resolve())}:
        text = text.replace(full, backup.name)
    return text.removesuffix("，整份不讀")

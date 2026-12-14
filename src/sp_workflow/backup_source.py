"""備援核對的條件來源（#614、ADR 0035、路線圖 #611）：從備援檔、貼上的交易明細與起單建檔、價格檔在記憶體裡算出
核對條件，不連資料庫、不 import `psycopg`。

`BackupSource` 是 `fcn_checker.panel_workflow.DatabaseSource` 的另一個實作，`fcn-batch --backup` 用它：
- `conditions`：依 PDF 檔名的 TDCC，從備援檔（信箱、評等：`backup_book.read_backup`，#613）、貼上存下來的交易明細檔與
  起單建檔檔（`backup_paste.read_pasted`，#683）與價格檔資料夾（`price_files`，#682）排出 `ConditionSource`，列與欄同
  資料庫來源（`check_source.conditions`）；來源名稱「備援檔」，核對結果檔檔名開頭 `參考條件表_備援`，核對紀錄的來源記
  備援檔、兩份貼上檔與用到的每一份價格檔的檔名與 sha256。
- `write_back`：什麼都不寫（`NO_WRITE_BACK`）；資料庫仍是唯一的正式紀錄，使用者回來後照平常流程重跑。

每一檔走和資料庫一樣的路，規則與公式都呼叫現有的，不複製：
1. 商品條件：起單建檔那一列照起單資料匯入的規則（`product_terms.import_columns`：商品規則、必填欄、Strike date、
   單位面額預設、UF 換算），排成資料庫商品條件的欄。
2. 核對條件：`check_terms.calculate`（進場價、執行價、下限價、KO 價、分公司配置、交叉比對），交易明細取貼上的
   交易明細（取消的列不算，同每日匯入），沒有放行過的差異（備援核對不做放行）。股價讀價格檔（#682，使用者 2026-12-11
   定案的取價規則）：
   - 期初價格是收盤價、開盤價：從 Strike date 的下一天往後找第一份存在的價格檔（通常是隔一個營業日），取昨日收盤價
     （開盤價取昨日開盤價），那一列的昨日價格日期要等於 Strike date。
   - 期初價格是「明日開盤價」（`order_terms.is_next_open`）：檔名等於 Strike date 的那一份，取今日開盤價，那一列的
     今日價格日期要等於 Strike date（交易日隔天日本休市時，Strike date 那份一出來就能核對，不用重貼）。
   - VWAP 不讀價格檔，留空由 TS 回填。
   每一列都核對過日期，所以價格當成「Strike date 的下一天」那份股價檔交給 `calculate`：假日表檢查照舊（Strike date
   要是那個市場的交易日），中間的營業日不用再推。找不到檔、日期不符、缺代碼、值衝突、價格空白時不算、寫出原因
   （點名 UL_n、代碼、哪一份檔）。
3. 風險等級：`risk_level.assess`，波動率和進場價用同一份價格檔（#708，使用者 2026-12-14 定案）：交易日之後第一份
   存在的價格檔的 200日波動率（裡面是交易日的收盤價與波動率；收盤價、開盤價進場時就是取進場價那一份，明日開盤價
   就是 Strike date 那一份）。和資料庫的正式算法（取價日＝交易日那一份）差一天，以使用者回來重跑的結果為準。
   評等取備援檔的評等分頁，ETF 清單只看設定檔（`risk_level.config_etfs`：備用清單＋補充 ETF）。
4. 排列：同一個 `check_source.condition_row`（評等欄同一個 `RatingColumns`）、同一個 `Table.of`。
   風險等級待算的那幾檔，原因寫進條件來源的補充說明（`ConditionSource.notes`，#615），核對頁與 `fcn-batch` 照原樣顯示：
   備援核對沒有進度、人工維護畫面可以查原因。

表上沒有列的原因（`absent`；那一份不核對、需人工覆核、不能人工放行，同資料庫來源）：貼上的起單建檔沒有這檔、
起單建檔有問題（缺必填欄、同一檔好幾列…）、交易明細沒有這檔或這檔的交易列有問題、價格檔取不到價格（找不到檔、
日期不符、缺代碼、值衝突、價格空白）、核對條件不是「完成」（交叉比對有差異、假日表…）。

回填通用（#616、#690）：回填值都讀核對結果檔「回填後」（`generic_backfill.ResultFileValues`），每格的決策和正式視窗
同一份。核對結果檔沒有 Strike date，明日開盤價的 Strike date 照起單資料匯入的規則從貼上存下來的起單建檔算
（`later_strikes`，同 `order_terms.orders_from`；#683）。
- `fill_generic_workbook`（#690）：直接寫回 ELN 通用工作簿，核心同正式視窗（#691，`generic_workbook.backfill_workbook`）。
  這批是批次資料夾準備清單上的 TDCC，每檔的交易日讀同一個批次資料夾存下來的交易明細與起單建檔（`pasted_trade_dates`：
  兩邊要相同，判斷同正式視窗的 `generic_workbook.agree_trade_dates`）。
- `fill_generic`（#616）：ELN 通用回補格式以 TDCC 回填、另存新檔（`generic_backfill.backfill`）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from fcn_checker.condition_source import ConditionSource
from fcn_checker.orders.reference import Table
from sp_workflow.backup_book import BackupBook, BackupBookError, read_backup
from sp_workflow.backup_paste import ORDERS, TRADES, Pasted, PasteError, files_in, read_orders_file, read_pasted
from sp_workflow.check_source import IssuerCodes, RatingColumns, condition_row
from sp_workflow.check_terms import (
    CHECK_TRADE_COLUMNS,
    CLOSE,
    DONE,
    OPEN,
    ProductTerms,
    Quote,
    TradeRow,
    calculate,
    terms_of,
)
from sp_workflow.credit_ratings import RatingRows
from sp_workflow.file_tools import sha256_file
from sp_workflow.generic_backfill import GenericBackfillError, GenericReceipt, ResultFileValues, backfill
from sp_workflow.generic_workbook import TradeDateSides, agree_trade_dates, backfill_workbook, unconfirmed_trade_dates
from sp_workflow.import_config import ImportConfig, ImportConfigError, load_import_config
from sp_workflow.order_terms import NEXT_OPEN, NOT_FOUND, OrderRow, describe, is_next_open, orders_from
from sp_workflow.preparation import LIST_NAME
from sp_workflow.price_files import LAST_CLOSE, LAST_OPEN, TODAY_OPEN, VOLATILITY, PriceFolder, Unusable
from sp_workflow.product_record import PRICING_FIELD, STRIKE_FIELD, TRADE_FIELD
from sp_workflow.product_store import Stored, issuer_code
from sp_workflow.product_terms import import_columns
from sp_workflow.returning import ReturnError, batch_tdccs
from sp_workflow.risk_level import PENDING, RiskLevel, RiskTerms, Volatility, assess, config_etfs
from sp_workflow.status import ProductSource

if TYPE_CHECKING:
    from fcn_checker.batch import BatchOutcome
    from fcn_checker.check_config import ConfigPaths
    from fcn_checker.config import ReferenceFormat
    from fcn_checker.saving import SaveReceipt

NO_WRITE_BACK = "備援核對不寫回資料庫"
FIX_PASTE = "改好後重新貼上、重新載入預覽"  # 貼上的資料有問題時怎麼辦
_NEXT_DAY = dt.timedelta(days=1)  # 價格當成 Strike date 下一天的股價檔交給 `calculate`（每一列的日期已核對過）


def conditions(
    book: BackupBook,
    pasted: Pasted,
    prices: PriceFolder,
    tdccs: Sequence[str],
    fmt: ReferenceFormat,
    config: ImportConfig,
    *,
    digest: str,
) -> ConditionSource:
    """依 TDCC 從備援檔、貼上的交易明細與起單建檔、價格檔排出核對條件（每檔一列，欄位照匯入格式；不寫檔），
    連同沒有列的 TDCC → 原因。

    `digest` 是讀備援檔之前取的 sha256（核對紀錄的憑證）；貼上的兩份檔的 sha256 在 `pasted.digests`；用到的價格檔記在
    `prices.used`。"""
    codes = list(dict.fromkeys(tdccs))
    orders = orders_from(codes, pasted.orders, pasted.order_file, config.issuer_prefixes, config.calendar)
    ratings = RatingColumns(book.ratings, IssuerCodes.of(config.issuer_prefixes, fmt))
    rows, absent, notes = [], {}, []
    for row in orders:
        found = _stored(row, pasted, prices, config)
        if isinstance(found, str):
            absent[row.tdcc] = found
            continue
        risk = _risk(found, book, prices, config)
        rows.append(condition_row(found, fmt, ratings, risk))
        if risk.status == PENDING:
            notes.append(pending_note(row.tdcc, risk.reason))
    table = Table.of(fmt, rows)
    return ConditionSource.from_backup(
        fmt, table, absent, book.path, digest, notes, price_files=prices.used, pasted_files=pasted.digests
    )


def pending_note(tdcc: str, reason: str) -> str:
    """風險等級待算的一句（#615）：備援核對沒有進度、人工維護畫面，原因要在核對頁看得到。"""
    return f"{tdcc} 風險等級待算（RR 轉人工覆核）：{reason}；備援檔或價格檔補齊後重新載入預覽"


def _stored(row: OrderRow, pasted: Pasted, prices: PriceFolder, config: ImportConfig) -> Stored | str:
    """一檔 → 排列用的商品（同資料庫讀到的 `Stored`：沒有鎖住、沒有 ISIN、比價日）；不能核對時回傳原因。"""
    tdcc = row.tdcc
    if row.status is NOT_FOUND:
        return f"貼上的「{ORDERS}」沒有這檔，不核對"
    if not row.found:  # 同一檔好幾列（#680）
        return f"貼上的「{ORDERS}」這檔有問題：{describe(row.notes)}；{FIX_PASTE}"
    columns, problems = import_columns(row, config)
    if columns is None:
        return f"貼上的「{ORDERS}」這檔有問題：{describe(problems)}；{FIX_PASTE}"
    trades = _trades(tdcc, pasted)
    if isinstance(trades, str):
        return trades
    product = terms_of(tdcc, columns)
    next_open = is_next_open(pasted.orders[tdcc][0][1].get(PRICING_FIELD))  # 讀得到的這檔只有一列（#680）
    found = _prices(product, next_open, prices)
    if isinstance(found, str):
        return found
    price_dates, quotes = found
    calc = calculate(product, trades, price_dates, quotes, (), config.calendar)
    if calc.status != DONE:
        why = f"（{calc.reason}）" if calc.reason else ""
        return f"備援算出的核對條件不是「{DONE}」：{calc.status}{why}；改好貼上的資料或價格檔再核對"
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


def _trades(tdcc: str, pasted: Pasted) -> list[TradeRow] | str:
    """貼上的交易明細裡這檔的交易列（取消的不算，同每日匯入）；沒有或有問題時回傳原因。"""
    found = _pasted_trades(tdcc, pasted)
    if isinstance(found, _NoTrades):
        return f"{found.why}；{FIX_PASTE}" if found.blocked else f"{found.why}，不核對"
    return [TradeRow(*(trade[column] for column in CHECK_TRADE_COLUMNS)) for trade in found]


class _NoTrades(NamedTuple):
    """貼上的交易明細沒有這檔能用的列：原因，以及是不是這檔的列有問題（`blocked`；否則是沒有這檔或都已取消）。"""

    why: str
    blocked: bool


def _pasted_trades(tdcc: str, pasted: Pasted) -> list[dict[str, Any]] | _NoTrades:
    """貼上的交易明細裡這檔的列（取消的不算，同每日匯入）；核對（`_trades`）與回填通用的交易日（`_pasted_trade_days`）
    共用，兩邊各自在原因後面接自己的說法。"""
    daily = pasted.daily
    blocked = [line.detail for line in daily.blocked if line.tdcc == tdcc]
    if blocked:
        return _NoTrades(f"貼上的「{TRADES}」這檔有問題：{'；'.join(blocked)}", blocked=True)
    found = daily.trades.get(tdcc)
    if not found:
        why = "這檔的列都已取消" if daily.fcn_tdccs.get(tdcc) is False else "沒有這檔"
        return _NoTrades(f"貼上的「{TRADES}」{why}", blocked=False)
    return found


_Prices = tuple[list[dt.date], dict[tuple[dt.date, str], Quote]]
FILE_AFTER = "波動率要用交易日之後第一份價格檔（同進場價）"  # 找不到那一份時的原因開頭（#708）


def _prices(product: ProductTerms, next_open: bool, folder: PriceFolder) -> _Prices | str:
    """一檔的進場價從價格檔取（模組說明的取價規則）；VWAP 與看不懂的期初定價不讀檔（`calculate` 自己處理）。
    回傳 ([Strike date 的下一天], {(那一天, 代碼): Quote})，不能用時回傳原因（點名 UL_n、代碼、哪一份檔）。"""
    strike = product.strike_date
    pricing = (product.initial_pricing or "").strip()
    if strike is None or (not next_open and pricing not in (CLOSE, OPEN)):
        return [], {}  # 沒有 Strike date（import_columns 已擋下）、VWAP 或看不懂的期初定價：交給 calculate
    if next_open:
        label, column, found = NEXT_OPEN, TODAY_OPEN, folder.file_on(strike)
    else:
        label, column, found = pricing, (LAST_CLOSE if pricing == CLOSE else LAST_OPEN), folder.file_after(strike)
    head = f"期初價格是{label}（Strike date {strike}）"
    if isinstance(found, str):
        return f"{head}：{found}，算不出進場價；價格檔更新後再重新載入"
    day = strike + _NEXT_DAY
    quotes: dict[tuple[dt.date, str], Quote] = {}
    problems = []
    for n, code in enumerate(product.underlyings, 1):
        if not code:
            continue
        value = found.value(code, column, on=strike)
        if isinstance(value, Unusable):
            problems.append(f"UL_{n} {code}：{value}")
        else:
            quotes[(day, code)] = Quote(value, None) if column == LAST_CLOSE else Quote(None, value)
    if problems:
        return f"{head}，價格檔 {found.name}：{'；'.join(problems)}，算不出進場價"
    return [day], quotes


def _risk(found: Stored, book: BackupBook, prices: PriceFolder, config: ImportConfig) -> RiskLevel:
    """風險等級：同一個 `assess`；波動率取交易日之後第一份價格檔、評等取評等分頁、ETF 只看設定檔（模組說明）。"""
    trade_date = found.columns["trade_date"]
    assert isinstance(trade_date, dt.date)  # import_columns 已擋下空白（必填）
    return risk_of(found.tdcc, found.columns, trade_date, prices, book.ratings, config)


def risk_of(
    tdcc: str,
    columns: Mapping[str, object],
    trade_date: dt.date,
    prices: PriceFolder,
    ratings: RatingRows,
    config: ImportConfig,
) -> RiskLevel:
    """一檔商品條件的欄（交易日、發行機構、天期、標的）的風險等級（核對與備援的寄信草稿，#617，用同一個）：
    波動率取交易日之後第一份價格檔（#708：和進場價同一份），評等取 `ratings`（備援檔的評等分頁）。
    `assess` 把那一份的波動率當成交易日的（取價日只在 `RiskTerms.price_date` 決定，#496）。
    上手代號先看 TDCC 前三碼（`issuer_code`），所以沒有發行機構欄時照樣算得出來。"""
    underlyings = tuple(columns.get(f"underlying_{n}") for n in range(1, 6))
    issuer = issuer_code(tdcc, str(columns.get("issuer") or ""), config)
    terms = RiskTerms(tdcc, issuer, trade_date, columns.get("tenor_months"), underlyings)
    etfs = config_etfs(config)
    found = prices.file_after(trade_date)
    if isinstance(found, str):  # 交易日之後還沒有或讀不了：其他缺的照 assess 寫，股價檔那一句換成找不到哪一份
        risk = assess(terms, [], {}, ratings, config.index_underlyings, etfs)
        none_before = f"沒有取價日在交易日 {trade_date} 以前（含）的股價檔"
        return replace(risk, reason=risk.reason.replace(none_before, f"{FILE_AFTER}，{found}"))
    volatilities: dict[tuple[dt.date, str], Volatility] = {}
    for code in terms.codes:
        if not found.lines.get(code):
            continue  # 沒有這個代碼（assess 寫「沒有這個代碼」）
        value = found.value(code, VOLATILITY)
        if isinstance(value, Unusable):  # 好幾列不同記成衝突；空白、不是數字都是沒有波動率
            volatilities[(trade_date, code)] = Volatility(None, conflict=value.conflict)
        else:
            volatilities[(trade_date, code)] = Volatility(value)
    risk = assess(terms, [trade_date], volatilities, ratings, config.index_underlyings, etfs)
    return replace(risk, reason=_in_file(risk.reason, trade_date, found.name))


def _in_file(reason: str, day: dt.date, name: str) -> str:
    """`assess` 的原因把「股價檔（取價日 交易日）」換成讀的那一份價格檔的檔名；備援只看那一份，不再往後找。"""
    reason = reason.replace("，交易日之後也還沒有一份所有標的都有的股價檔", "")
    return reason.replace(f"股價檔（取價日 {day}）", f"價格檔 {name} ")


class BackupSource:
    """`fcn_checker.panel_workflow.DatabaseSource` 的備援實作（#614）：條件從備援檔、貼上的兩份檔與價格檔算，
    不連資料庫、不寫回。

    `book` 是備援檔（信箱、評等）；`trades`、`orders` 是貼上存下來的交易明細檔與起單建檔檔（#683）；`prices` 是
    價格檔資料夾（#682）；`paths` 是設定檔位置（審查標準、參考條件表格式、上手編號對照、交易所假日表、風險等級設定）。"""

    def __init__(self, book: Path, trades: Path, orders: Path, prices: Path, paths: ConfigPaths) -> None:
        self.book = Path(book)
        self.trades = Path(trades)
        self.orders = Path(orders)
        self.prices = Path(prices)
        self.paths = paths

    def conditions(self, term_sheets: Sequence[Path], fmt: ReferenceFormat) -> ConditionSource:
        from fcn_checker.identification import file_code
        from fcn_checker.ingestion import IngestionError

        tdccs = [code for code in (file_code(Path(p)) for p in term_sheets) if code]
        reading = self.book
        try:
            config = load_import_config(self.paths)
            digest = sha256_file(self.book)
            book = read_backup(self.book)
            if sha256_file(self.book) != digest:
                raise IngestionError("source_changed", "讀取期間備援檔已變更，請重新載入預覽。")
            reading = self.trades
            pasted = read_pasted(self.trades, self.orders)
        except (BackupBookError, ImportConfigError) as exc:
            raise IngestionError("backup_unavailable", f"從備援檔讀核對條件失敗：{exc}") from exc
        except PasteError as exc:
            raise IngestionError("backup_unavailable", f"讀貼上的交易明細、起單建檔失敗：{exc}") from exc
        except OSError as exc:
            why = exc.strerror or type(exc).__name__  # 只寫檔名與原因，不印完整路徑
            name = Path(exc.filename).name if exc.filename else reading.name
            raise IngestionError("backup_unavailable", f"從備援檔讀核對條件失敗：讀不到 {name}（{why}）") from exc
        return conditions(book, pasted, PriceFolder(self.prices), tdccs, fmt, config, digest=digest)

    def write_back(self, batch: BatchOutcome, receipt: SaveReceipt) -> str:
        """備援核對不寫資料庫（ADR 0035）：什麼都不做，回一句給作業人員看的話。"""
        return NO_WRITE_BACK


# ---------- 回填通用（#616） ----------


def later_strikes(
    orders: Mapping[str, list[tuple[int, dict[str, object]]]], order_file: Path, config: ImportConfig
) -> dict[str, dt.date | None]:
    """貼上的起單建檔（原始格子，#683）裡每一檔 → Strike date 和 Trade date 不同時（明日開盤價，#598）的 Strike date，
    其他 None；同資料庫的判斷（`generic_backfill._later_strike`）。Strike date 照起單資料匯入的規則算
    （`order_terms.orders_from`：交易所假日表）；算不出來（Trade date 空白、同一檔好幾列、假日表沒涵蓋）的那一檔
    不在結果裡（看不出是不是明日開盤價）。"""
    out: dict[str, dt.date | None] = {}
    for row in orders_from(tuple(orders), orders, order_file, config.issuer_prefixes, config.calendar):
        strike, trade = row.values.get(STRIKE_FIELD), row.values.get(TRADE_FIELD)
        if isinstance(strike, dt.date) and isinstance(trade, dt.date):
            out[row.tdcc] = strike if strike != trade else None
    return out


def fill_generic(source: Path, result: Path, orders: Path, target: Path, paths: ConfigPaths) -> GenericReceipt:
    """回填通用，不連資料庫（#616、ADR 0035）：ELN 通用回補格式 `source` 以 TDCC 從核對結果檔 `result` 的「回填後」
    回填，寫到 `target`（另存新檔）；明日開盤價看貼上存下來的起單建檔檔 `orders`（#683）。設定檔、起單建檔檔或核對結果檔
    讀不了時整份不處理（`GenericBackfillError`）。備援視窗放回頁選到沒有 `ELN待建檔_` 分頁的檔時走這裡（#690）；
    有那種分頁的 ELN 通用工作簿直接寫回，見 `fill_generic_workbook`。"""
    fmt, config = _generic_settings(paths)
    try:
        cells, _digest = read_orders_file(orders)
    except PasteError as exc:
        raise GenericBackfillError(f"{exc}，整份不處理") from exc
    except OSError as exc:
        why = exc.strerror or type(exc).__name__  # 只寫檔名與原因，不印完整路徑
        raise GenericBackfillError(f"讀不到起單建檔檔 {orders.name}（{why}），整份不處理") from exc
    return backfill(ResultFileValues(result, fmt, later_strikes(cells, orders, config)), source, target, fmt)


def fill_generic_workbook(workbook: Path, batch: Path, result: Path, paths: ConfigPaths) -> GenericReceipt:
    """備援視窗的回填通用直接寫回 ELN 通用工作簿（#690，核心同正式視窗 #691 的 `generic_workbook.backfill_workbook`），
    不連資料庫：
    - 這批：批次資料夾 `batch` 準備清單上的 TDCC（同正式視窗）。
    - 每檔的交易日：`batch` 裡存下來的貼上內容（#683），交易明細的交易日和起單建檔的 Trade date 要相同
      （`pasted_trade_dates`）；有任何一檔不同時整份不寫，缺其中一邊的檔不回填、列在完成訊息。
    - 回填值：核對結果檔 `result` 的「回填後」（`ResultFileValues`）；明日開盤價的 Strike date 由存下來的起單建檔算
      （`later_strikes`）。
    讀不到設定檔、準備清單或存下來的貼上內容時整份不寫（`GenericBackfillError`，訊息只寫檔名）。"""
    fmt, config = _generic_settings(paths)
    try:
        tdccs = batch_tdccs(batch)
    except ReturnError as exc:
        why = exc.brief or f"讀不了準備清單 {LIST_NAME}"  # 只寫檔名，不印完整路徑（`ReturnError.brief`）
        raise GenericBackfillError(f"{why}；這批的 TDCC 從批次資料夾的準備清單找，整份不寫") from exc
    if not tdccs:
        raise GenericBackfillError("批次資料夾的準備清單沒有 TDCC，不知道這批是哪幾檔，整份不寫")
    trade_file, order_file = files_in(batch)
    missing = [path.name for path in (trade_file, order_file) if not path.is_file()]
    if missing:
        raise GenericBackfillError(
            f"批次資料夾「{batch.name}」裡沒有存下來的{'、'.join(missing)}（備援視窗準備時存的），"
            "不知道這批每檔的交易日，整份不寫"
        )
    try:
        pasted = read_pasted(trade_file, order_file)
    except PasteError as exc:
        raise GenericBackfillError(f"{exc}，整份不寫") from exc
    except OSError as exc:
        why = exc.strerror or type(exc).__name__
        name = Path(exc.filename).name if exc.filename else trade_file.name
        raise GenericBackfillError(f"讀不到 {name}（{why}），整份不寫") from exc
    sides = _pasted_sides(tdccs, pasted, config)
    dates, notes = agree_trade_dates(sides)
    values = ResultFileValues(result, fmt, later_strikes(pasted.orders, order_file, config))
    receipt = backfill_workbook(values, workbook, dates, fmt)
    return replace(receipt, notes=(*notes, *receipt.notes), unconfirmed=unconfirmed_trade_dates(sides))


def pasted_trade_dates(
    tdccs: Sequence[str], pasted: Pasted, config: ImportConfig
) -> tuple[dict[str, dt.date], tuple[str, ...]]:
    """這批每檔 → 貼上的交易明細每一列的交易日和起單建檔的 Trade date 都相同的那個日期，以及給作業人員看的說明
    （#690；判斷同正式視窗，`generic_workbook.agree_trade_dates`）。交易明細取消的列不算（同每日匯入、備援核對），
    起單建檔照起單資料匯入的規則讀（`order_terms.orders_from`）。

    - 有任何一檔兩邊不同：丟 `GenericBackfillError`，整份不寫。
    - 缺其中一邊（貼上的內容沒有這檔、這檔的列都已取消、Trade date 空白、這檔的列有問題）：這檔不回填，列在說明；
      每一檔都缺時丟錯。"""
    return agree_trade_dates(_pasted_sides(tdccs, pasted, config))


def _pasted_sides(tdccs: Sequence[str], pasted: Pasted, config: ImportConfig) -> TradeDateSides:
    """這批每檔（依順序）→ (起單建檔的 Trade date, 交易明細每一列的交易日)，或缺其中一邊時的原因
    （`generic_workbook.agree_trade_dates` 的輸入）。"""
    codes = tuple(dict.fromkeys(tdccs))
    orders = orders_from(codes, pasted.orders, pasted.order_file, config.issuer_prefixes, config.calendar)
    found: dict[str, tuple[dt.date, list[dt.date]] | str] = {}
    for row in orders:
        lacks = []
        order_day = _day(row.values.get(TRADE_FIELD))
        if row.status is NOT_FOUND:
            lacks.append(f"貼上的「{ORDERS}」沒有這檔")
        elif not row.found:  # 同一檔好幾列（#680）、TDCC 不是 12 碼
            lacks.append(f"貼上的「{ORDERS}」這檔有問題：{describe(row.notes)}")
        elif order_day is None:
            lacks.append(f"貼上的「{ORDERS}」這檔的 Trade date 空白或看不懂")
        trade_days = _pasted_trade_days(row.tdcc, pasted)
        if isinstance(trade_days, str):
            lacks.append(trade_days)
        if lacks or order_day is None or isinstance(trade_days, str):
            found[row.tdcc] = "；".join(lacks)
        else:
            found[row.tdcc] = (order_day, trade_days)
    return found


def _pasted_trade_days(tdcc: str, pasted: Pasted) -> list[dt.date] | str:
    """貼上的交易明細裡這檔每一列（取消的不算）的交易日；沒有或有問題時回傳原因。"""
    rows = _pasted_trades(tdcc, pasted)
    if isinstance(rows, _NoTrades):
        return rows.why
    days = [day for row in rows if (day := _day(row.get("trade_date"))) is not None]
    if len(days) != len(rows):
        return f"貼上的「{TRADES}」這檔有交易日期空白或看不懂的列"
    return days


def _day(value: object) -> dt.date | None:
    """日期格 → 日期（日期時間只取日期）；不是日期時 None。"""
    if isinstance(value, dt.datetime):
        return value.date()
    return value if isinstance(value, dt.date) else None


def _generic_settings(paths: ConfigPaths) -> tuple[ReferenceFormat, ImportConfig]:
    """回填通用要用的參考條件表格式（欄名對照）與匯入設定（上手編號、交易所假日表）；讀不了時整份不處理。"""
    from fcn_checker.config import load_reference_format
    from fcn_checker.ingestion import IngestionError

    try:
        return load_reference_format(paths.reference_format), load_import_config(paths)
    except IngestionError as exc:
        raise GenericBackfillError(f"{str(exc).splitlines()[0]}，整份不處理") from exc
    except ImportConfigError as exc:
        raise GenericBackfillError(f"{exc}，整份不處理") from exc


def book_problem(exc: BackupBookError, backup: Path) -> str:
    """`read_backup` 的訊息給作業人員看：完整路徑只留檔名，去掉結尾的「整份不讀」（呼叫端接「整份不處理」）。"""
    text = str(exc)
    for full in {str(backup), str(backup.resolve())}:
        text = text.replace(full, backup.name)
    return text.removesuffix("，整份不讀")

"""寫入資料庫之後接著做的事（#723）：重算核對條件（#88）與風險等級（#238）、比價（#155）、留步驟紀錄（#151）。

`window_actions` 的動作先寫入，再從這裡挑要接的後續動作，結果放進同一種形狀 `AfterWrite`；分頁照它顯示。
政策只寫在這裡：

- 每個後續動作自己一個 transaction（重算、比價、步驟紀錄各自開），寫入已經 commit；後續失敗時寫入照樣保留
  （ADR 0012），錯誤不丟出，一行原因放在結果裡。
- 比價讀不到交易所假日表時不比價（`calendar_or_none` 讀不到給 None，`observe` 寫「讀不到交易所假日表」）；
  比價程式出了非預期的錯，完整 traceback 用 `fcn_checker.error_log.report` 記在本機（#720）。
- 步驟紀錄沒有連線設定（只用 Excel 跑）時不寫；沒有要寫的不連資料庫。

哪個動作接哪些後續動作由 `window_actions` 的動作本體決定，這裡不改。人工維護「存檔」（`window_actions.save_product`）
刻意不比價：存檔後比價狀態等下一次每日匯入才更新（使用者 2026-12-14 決定，#723），和「人工核對完成」「更正比價日」不同。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, TypeVar

from fcn_checker import error_log
from sp_workflow.check_terms import CalcReceipt, CheckTermsError, load_calendar, recalculate
from sp_workflow.database import ConnectionSettings, DatabaseError, SchemaOutdatedError, connect
from sp_workflow.import_config import ImportConfig, ImportConfigError, load_import_config
from sp_workflow.lifecycle import LifecycleError
from sp_workflow.observation import EventChange, ObservationReceipt, observe_all
from sp_workflow.step_records import Recorded, StepRecord, write_records

if TYPE_CHECKING:
    import psycopg

    from fcn_checker.check_config import ConfigPaths
    from fcn_checker.trading_calendar import TradingCalendar
    from sp_workflow.product_store import PricingState

R = TypeVar("R")  # 寫入那一步的結果（各 module 的 receipt）

NO_CALENDAR = "讀不到交易所假日表，這次沒有比價"


@dataclass(frozen=True)
class Recalc:
    """重算核對條件（#88）與風險等級（#238）的結果；重算失敗時只有 error（寫入已經在資料庫）。空的是這次沒有重算。"""

    receipt: CalcReceipt | None = None
    config: ImportConfig | None = None  # 放行後重算要用
    error: str = ""


@dataclass(frozen=True)
class Outcome:
    """一檔在這次比價裡的結果（`Observation.of`）：比價沒跑完時 `observed` 是 False、其他都空。"""

    observed: bool = False
    state: PricingState | None = None  # 這檔的比價狀態；不在比價範圍時 None
    change: EventChange | None = None  # 這檔的自動事件這次有變時
    write_error: str | None = None  # 這檔的自動事件寫不進去時的原因


@dataclass(frozen=True)
class Observation:
    """比價（#155）的結果；比價失敗時只有 error（寫入已經在資料庫）。空的是這次沒有比價。"""

    receipt: ObservationReceipt | None = None
    error: str = ""

    @property
    def changes(self) -> tuple[EventChange, ...]:
        """這次有變的存續事件；比價沒跑完時沒有。"""
        return () if self.receipt is None else self.receipt.changes

    def of(self, tdcc: str) -> Outcome:
        """這檔這次的結果：比價狀態、事件怎麼變、事件寫不進去的原因。"""
        receipt = self.receipt
        if receipt is None:
            return Outcome()
        return Outcome(
            True,
            next((r for r in receipt.results if r.tdcc == tdcc), None),
            next((c for c in receipt.changes if c.tdcc == tdcc), None),
            next((reason for found, reason in receipt.errors if found == tdcc), None),
        )


@dataclass(frozen=True)
class AfterWrite(Generic[R]):
    """一個寫入動作的結果：寫入那一步的 `receipt`，加上接著做的後續動作；這次沒有做的那一項是空的。"""

    receipt: R
    recalc: Recalc = Recalc()
    observation: Observation = Observation()
    recorded: Recorded = Recorded()


def calendar_or_none(paths: ConfigPaths) -> TradingCalendar | None:
    """交易所假日表；讀不到時 None：寫入照做，之後的 `observe` 不比價、寫原因。"""
    try:
        return load_calendar(paths.exchange_holidays)
    except CheckTermsError:
        return None


def recalc_from(conn: psycopg.Connection, paths: ConfigPaths) -> Recalc:
    """寫入之後重算；讀不到設定檔（假日表、上手編號對照、風險等級設定等）或重算失敗時不丟錯誤，說明放在結果裡。"""
    try:
        config = load_import_config(paths)
    except ImportConfigError as exc:
        return Recalc(error=first_line(exc))
    return recalc_with(conn, config)


def recalc_with(conn: psycopg.Connection, config: ImportConfig) -> Recalc:
    """用已經讀好的設定重算（起單資料匯入）；重算失敗時不丟錯誤，說明放在結果裡。"""
    import psycopg

    try:
        return Recalc(recalculate(conn, config), config)
    except (CheckTermsError, psycopg.Error) as exc:
        return Recalc(error=first_line(exc))


def observe(conn: psycopg.Connection, calendar: TradingCalendar | None, revisit: Collection[str] = ()) -> Observation:
    """寫入之後比價全部（`revisit` 的已出場商品重新比）；讀不到假日表或比價失敗時不丟錯誤，說明放在結果裡。"""
    import psycopg

    if calendar is None:
        return Observation(error=NO_CALENDAR)
    try:
        return Observation(observe_all(conn, calendar, revisit=revisit))
    except (LifecycleError, psycopg.Error) as exc:
        return Observation(error=first_line(exc))
    except Exception as exc:  # 程式錯誤也不能讓已經寫好的資料跟著失敗；traceback 記在本機（#720）
        error_log.report("比價", exc)
        return Observation(error=f"比價程式出錯（{type(exc).__name__}：{first_line(exc)}）")


def record_steps(settings: ConnectionSettings | None, records: Sequence[StepRecord]) -> Recorded:
    """清單產出之後自己開連線寫步驟紀錄；沒有連線設定（只用 Excel 跑）時不寫，連不上或寫入失敗時原因放在結果裡。

    沒有要寫的（例如整批跳過）不連資料庫。
    """
    if settings is None:
        return Recorded(skipped=True)
    if not records:
        return Recorded()
    try:
        conn = connect(settings)
    except SchemaOutdatedError as exc:  # 不是登入問題，不用重問密碼
        return Recorded(error=first_line(exc))
    except DatabaseError as exc:
        return Recorded(error=first_line(exc), database_error=exc)
    with conn:
        return record_with(conn, records)


def record_with(conn: psycopg.Connection, records: Sequence[StepRecord]) -> Recorded:
    """用已經開好的連線寫步驟紀錄（寄信草稿）；寫入失敗時原因放在結果裡。"""
    import psycopg

    try:
        return Recorded(write_records(conn, records))
    except psycopg.Error as exc:
        return Recorded(error=first_line(exc))


def first_line(exc: Exception) -> str:
    """錯誤的第一行（畫面只放一行）；沒有訊息時是錯誤的種類。"""
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__

"""商品條件（#124、#203）：起單資料匯入、已鎖住更正、人工維護的「草稿 → 檢查 → 寫入」都在這裡。

除了這裡，`workflow.product` 沒有別的地方寫入；核對寫回（`check_source.write_back`，ADR 0013）也呼叫這裡的
`backfill`／`lock_checked`。讀商品條件（`Stored`、`read_many`、`read`、`locked`）與上手代號 `issuer_code` 在
`product_store`（#437）。對外：
- `draft_from`：起單建檔讀到的一列（#86、#97、ADR 0009、0010），或人工維護打開的 TDCC（#115、ADR 0017）→
  可以編輯的 `Draft`。`Draft.mode`（`Mode`）由草稿的確認狀態（`Draft.review`，`status.OrderReview`）推出，決定
  檢查與寫入走哪一套規則：起單資料匯入、已鎖住更正（#55、ADR 0014）、人工維護未鎖住、人工維護新建。
- `problems`：畫面標紅的問題 {欄位: 問題}；擋寫入的是同一套（人工維護空著的必填欄只標紅、不擋）。
- `write_batch`：起單資料整批匯入（`BatchReceipt`），整次一個 transaction，每次與每檔都在 `workflow.order_import`
  留紀錄；重算核對條件、重讀資料庫的值由呼叫端另外做（ADR 0012）。
- `open_stored`／`Opened`：人工維護打開的一檔，也是存檔、人工核對完成、更正比價日三種寫入共用的憑證（#727）：
  帶著打開時資料庫的這檔，「打開之後改過了」只在 `Opened.stale` 判斷；這檔可以做什麼、表單預填也問它。
- `write`：更正與人工維護存打開的一檔（`Opened` → `Receipt`），自己一個 transaction；這檔的交易明細（`trade_rows`，
  #116、ADR 0018）一起存，商品條件、交易明細各在 `workflow.term_correction`、`workflow.trade_row_correction` 留紀錄。
- `backfill`／`lock_checked`：核對寫回寫一格並記 `workflow.backfill_log`（`log_backfill`）、核對通過鎖住這檔。
- `create_backfilled`：回補既有的 FCN 以外商品（#303，`product_backfill`）建立一檔鎖住的商品條件，來源「歷史回補」。
- `missing_products`：人工維護「檢查」列出的商品。設定 `ImportConfig`／`load_import_config` 在 `import_config`（#493）。
不能存檔時丟 `TermsError`（訊息是給作業人員看的中文）。

寫入每一檔照同樣的順序：鎖住這檔的商品條件列（與交易明細列）、確認打開之後沒變、依 `Mode` 檢查、組資料庫欄位
（上手不改、幣別沒改面額不動）、INSERT 或 UPDATE 改了的欄、重算核對條件、留紀錄、畫面換成資料庫存的值。
已鎖住的商品不能匯入，要改走更正；migration 0006 之後、清單更新停用（#87）之前由清單更新建立的商品沒有鎖，
起單資料匯入可以接手（條件以起單資料為準，ISIN 與分公司配置保留）。承作金額以交易明細為準，匯入不寫 `order_amount`（#97）。
規則式、不猜值：單位面額依幣別預設值（審查標準 `[denomination]`），發行機構寫法依參考條件表 `[issuer_values]`。
畫面的欄 ↔ 資料庫的欄的轉換（KO／KI 代碼、UF 反轉、面額預設）在 `product_record`（#126）。
傳入的 `conn` 由 `database.connect` 建立，資料表版本已確認（#200），這裡不再檢查。
"""

from __future__ import annotations

import datetime as dt
import getpass
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any

from fcn_checker.backfill_values import (
    DENOMINATION,
    ISIN,
    ISSUE_DATE,
    LOOKBACK_END_DATE,
    AutocallSlot,
    ProductTerm,
    Target,
    UnderlyingPrice,
)
from fcn_checker.fields import NON_CALL_FIELD
from fcn_checker.products import PRODUCT_RULES, SUPPORTED_PRODUCTS, product_name
from sp_workflow import import_run
from sp_workflow.check_terms import CalcLine, is_vwap, recalculate, recalculate_corrected
from sp_workflow.database import OperatorError, require_in_transaction
from sp_workflow.import_config import ImportConfig
from sp_workflow.order_terms import TDCC_FIELD, OrderRow, describe, unknown_issuer
from sp_workflow.product_record import (
    CHOICES,
    COLUMN_FIELDS,
    COUPON_BARRIER_FIELD,
    DERIVED_COLUMNS,
    FIELDS,
    KINDS,
    KO_STEP_FIELD,
    LISTED,
    LOOKBACK_FIELD,
    NO_BARRIER,
    PARTICIPATION_FIELD,
    PRICING_FIELD,
    PRODUCT_COLUMNS,
    REQUIRED,
    STRIKE_FIELD,
    TRADE_FIELD,
    UNDERLYINGS,
    FieldKind,
    columns_of,
    default_coupon_barrier,
    fields_of,
    missing_fields,
    product_rule,
    required_fields,
    same_value,
    to_json,
)
from sp_workflow.product_store import Stored, issuer_code, lifecycle_status, locked, read, unlocked_columns
from sp_workflow.status import ImportResult, OrderReview, ProductSource
from sp_workflow.trade_rows import (
    CHECK_TERM_FIELDS,
    TradeEdit,
    TradeRowsDraft,
    read_rows,
    trade_problems,
    unmatched_names,
    write_trade_rows,
)
from sp_workflow.underlying_prices import backfill_price

if TYPE_CHECKING:
    import psycopg


_IMPORTED = frozenset((ImportResult.NEW, ImportResult.OVERWRITTEN, ImportResult.SAME))
_FIXED_IN_CORRECTION = frozenset(("Issue date",))  # TS 回填的欄，不在更正範圍

_TYPES: dict[FieldKind, tuple[type, ...]] = {
    FieldKind.TEXT: (str,),
    FieldKind.CHOICE: (str,),
    FieldKind.PERCENT: (Decimal, int),
    FieldKind.INT: (int,),
    FieldKind.DATE: (dt.date,),
}

# 人工維護可以空白的必填欄（#115）：任一商品種類的必填欄（含配息門檻、KO 降幅，#367、#537）；資料庫的商品種類不可空白（ADR 0016）
_BLANK_ALLOWED = frozenset(LISTED) - {"Product"}
REOPEN = "請再按一次「打開」重讀這一檔"  # 人工維護存檔被擋時；人工核對（`manual_check`）共用（#558）
_ALREADY_CREATED = f"打開之後資料庫已經有這檔的商品條件，{REOPEN}"
_MISSING_NOTE = "缺，可以先存、之後再補"  # 還沒鎖住的商品空著的必填欄：畫面標紅但不擋存檔


class Mode(Enum):
    """這次寫入走哪一種規則（由 `Draft.mode` 推出）。"""

    IMPORT = "起單資料匯入"  # 還沒鎖住的商品條件以起單資料為準；已鎖住的不寫
    CORRECT = "已鎖住更正"  # 維持鎖住；上手、發行日不改
    MAINTAIN = "人工維護未鎖住"  # 必填欄可以空白；上手不改
    CREATE = "人工維護新建"  # 只有交易明細的 TDCC 新建商品條件；必填欄可以空白

    @property
    def allow_blank(self) -> bool:
        return self in (Mode.MAINTAIN, Mode.CREATE)


# 人工維護打開時這檔的狀態 → 存檔的規則；其他（起單建檔讀到的列）是起單資料匯入
_MAINTENANCE_MODES = {
    OrderReview.LOCKED: Mode.CORRECT,  # 已鎖住的存檔照更正（ADR 0014）
    OrderReview.UNLOCKED: Mode.MAINTAIN,
    OrderReview.TRADES_ONLY: Mode.CREATE,
}


class TermsError(OperatorError):
    """這檔不能更正或存檔（不在資料庫、鎖住狀態不對、檢查沒過、打開後被改過）；訊息是給作業人員看的中文。
    讀不到設定是 `import_config.ImportConfigError`（#493）。"""


# ---------- 資料庫裡的這檔 ----------


def _has_trade_rows(conn: psycopg.Connection, tdcc: str) -> bool:
    return conn.execute("SELECT 1 FROM workflow.trade_row WHERE tdcc = %s LIMIT 1", (tdcc,)).fetchone() is not None


# ---------- 草稿 ----------


@dataclass
class Draft:
    """一檔商品的確認資料。`values` 是畫面上目前的值（畫面直接改這份）；`original` 是讀到的值（起單建檔，或打開時資料庫的值）。"""

    row: OrderRow
    original: Mapping[str, object]
    values: dict[str, object]
    stored: Mapping[str, object] | None = None  # 打開時資料庫的值（同一套欄名）；資料庫沒有這檔時 None
    locked_reason: str = ""  # 起單資料：已鎖住的原因；空字串＝可以改
    database_checked: bool = False  # 打開時有沒有連資料庫看過（沒看過就不能覆蓋資料庫裡的這檔）
    input_errors: dict[str, str] = field(default_factory=dict)  # 畫面上寫錯、還沒解讀成值的欄 → 說明

    @property
    def tdcc(self) -> str:
        return self.row.tdcc

    @property
    def issuer(self) -> str:
        return self.row.issuer

    @property
    def notes(self) -> Mapping[str, str]:
        """讀起單建檔時有問題、要標紅的欄 → 說明；整檔的問題在 TDCC。"""
        return self.row.notes

    @property
    def review(self) -> OrderReview:
        """這檔的確認狀態：起單建檔讀到的（已讀取、待確認），或人工維護打開時的（已鎖住、未鎖住、只有交易明細）。"""
        return self.row.status

    @property
    def mode(self) -> Mode:
        """檢查與寫入走哪一種規則（依 `review`）。"""
        return _MAINTENANCE_MODES.get(self.review, Mode.IMPORT)

    @property
    def correcting(self) -> bool:
        """更正與人工維護（#55）：空白會寫進資料庫，所以清空、補上的欄也算不同。"""
        return self.mode is not Mode.IMPORT

    @property
    def fixed(self) -> frozenset[str]:
        """不能改的欄：更正時 TS 回填的欄。"""
        return _FIXED_IN_CORRECTION if self.mode is Mode.CORRECT else frozenset()

    def differences(self) -> dict[str, object]:
        """兩邊都有值但不同的欄 → 資料庫的值（畫面標黃）；更正時清空、補上的欄也算。"""
        if self.stored is None or self.locked_reason:
            return {}
        return {
            name: stored
            for name, stored in self.stored.items()
            if (self.correcting or (stored is not None and self.values.get(name) is not None))
            and not same_value(self.values.get(name), stored)
        }

    def set_value(self, name: str, value: object, *, follow: bool = True) -> list[str]:
        """畫面改了一欄，回傳跟著改的其他欄。

        改 Trade date 時，Strike date 原本等於舊的 Trade date（一般情況），或因為 Trade date 空白才空著，
        就跟著改；明日開盤價算出的、或作業人員自己填的 Strike date 不動。`follow` 是 False（畫面上 Strike date
        還有沒解讀的輸入）時也不動。
        改 Strike (%) 或 Product 時，配息門檻原本空白或等於舊的執行價（預設值），就換成新的預設值
        （`default_coupon_barrier`：要配息門檻的商品是執行價，其他空白，#367）；作業人員填了別的值不動。
        """
        followed = []
        if name == TRADE_FIELD and follow:
            strike = self.values.get(STRIKE_FIELD)
            same = strike is not None and same_value(strike, self.values.get(TRADE_FIELD))
            if same or (strike is None and STRIKE_FIELD not in self.row.unresolved):
                self.values[STRIKE_FIELD] = value
                followed.append(STRIKE_FIELD)
        barrier = self.values.get(COUPON_BARRIER_FIELD)
        is_default = barrier is None or same_value(barrier, self.values.get("Strike (%)"))
        self.values[name] = value
        if name in ("Strike (%)", "Product") and is_default:
            new = default_coupon_barrier(self.values)
            if not same_value(new, barrier):
                self.values[COUPON_BARRIER_FIELD] = new
                followed.append(COUPON_BARRIER_FIELD)
        return followed

    def edits(self) -> list[tuple[str, object, object]]:
        """人工修改：(欄位, 起單建檔的值, 改成)。資料庫帶入的值也算（確認後的值和起單建檔不同的都列）。"""
        return _field_edits(self.original, self.values)

    def import_review(self, config: ImportConfig) -> tuple[OrderReview, str, bool]:
        """匯入前這檔的 (狀態, 原因, 是否要處理)：待確認、請確認、可匯入、已鎖住。"""
        if self.locked_reason:
            return OrderReview.LOCKED, self.locked_reason, False
        found = problems(self, config)
        if found:
            return OrderReview.BLOCKED, describe(found), True
        if self.row.notes:
            return OrderReview.TO_CHECK, describe(self.row.notes), False
        return OrderReview.READY, "", False

    def reload(self, stored: Stored | None) -> None:
        """換成重讀的資料庫值與鎖住狀態（例如匯入後）；`values` 不動。"""
        self.stored = None if stored is None else stored.fields
        self.locked_reason = stored.locked_reason if stored is not None else ""
        self.database_checked = True


def draft_from(
    row: OrderRow | str,
    stored: Stored | None,
    config: ImportConfig,
    *,
    checked: bool = True,
    trade_product: str | None = None,
) -> Draft:
    """讀到的一檔 → 可以編輯的確認資料。`stored` 是 `read` 讀到的資料庫這檔（沒有時 None）。

    `row` 是起單建檔讀到的列（找到的才有草稿，呼叫端先看 `OrderRow.found`）：資料庫已有、還沒鎖住的商品，
    起單建檔空白的欄帶入資料庫的值；起單建檔算不出來的欄（`OrderRow.unresolved`）不帶入，一定要
    作業人員填。`checked` 是 False 時表示沒連資料庫看過（`stored` 是 None），匯入時不覆蓋資料庫裡的這檔。

    `row` 是 TDCC 時是人工維護打開這檔：資料庫有商品條件的帶出目前的值（已鎖住的照更正的規則）；沒有的是
    只有交易明細的 TDCC，從空白開始（商品種類是交易明細的 Product `trade_product`，#302；上手依上手編號對照）。
    """
    if isinstance(row, str):
        return _maintenance_draft(row, stored, config, trade_product)
    original = {name: row.values.get(name) for name in FIELDS}
    fields = None if stored is None else stored.fields
    reason = "" if stored is None else stored.locked_reason
    values = dict(original)
    if fields is not None and not reason:
        for name, value in fields.items():
            if values.get(name) is None and value is not None and name not in row.unresolved:
                values[name] = value
    _default_participation(values)
    if original.get(COUPON_BARRIER_FIELD) is None:
        _default_coupon_barrier(values, None if reason else fields)
    return Draft(row, original, values, fields, reason, database_checked=checked)


def drafts_from(rows: Sequence[OrderRow], config: ImportConfig, conn: psycopg.Connection | None = None) -> list[Draft]:
    """起單建檔找到的每一檔轉成確認資料（`draft_from`）；有連線時帶入資料庫的值與鎖住狀態，沒有時當作沒連資料庫看過。
    找不到的列沒有確認資料，畫面直接顯示讀取的問題。「2 Order 條件」讀起單建檔與測試共用（#497）。"""
    return [
        draft_from(row, None if conn is None else read(conn, row.tdcc), config, checked=conn is not None)
        for row in rows
        if row.found
    ]


def open_stored(
    tdcc: str,
    stored: Stored | None,
    config: ImportConfig,
    *,
    trades: TradeRowsDraft | None = None,
    trade_product: str | None = None,
) -> Opened:
    """人工維護打開一檔（`draft_from(tdcc, …)`）：`stored` 是 `read` 讀到的這檔（沒有商品條件時 None），`trades` 是
    `trade_rows.load_trade_rows` 讀到的交易明細（不改交易明細時 None）。兩邊都沒有這檔時擋下是呼叫端的事
    （`window_actions.open_product`）。"""
    return Opened(draft_from(tdcc, stored, config, trade_product=trade_product), config, trades, stored)


def _maintenance_draft(tdcc: str, stored: Stored | None, config: ImportConfig, trade_product: str | None) -> Draft:
    if stored is not None:
        fields = stored.fields
        review = OrderReview.LOCKED if locked(stored) else OrderReview.UNLOCKED
        row = OrderRow(tdcc, review, issuer_code(tdcc, stored.columns["issuer"], config), dict(fields))
        return Draft(row, dict(fields), _default_participation(dict(fields)), dict(fields), database_checked=True)
    values: dict[str, object] = {**dict.fromkeys(FIELDS), "Product": trade_product}
    row = OrderRow(tdcc, OrderReview.TRADES_ONLY, config.issuer_prefixes.get(tdcc[:3], ""), dict(values))
    return Draft(row, dict(values), _default_participation(dict(values)), dict(values), database_checked=True)


# ---------- 人工維護打開的一檔（#727） ----------


@dataclass
class Opened:
    """人工維護打開的一檔（#115），也是三種寫入共用的憑證：存檔（`write`）、人工核對完成（`manual_check.confirm`，#527）、
    更正比價日（`manual_check.correct_autocall`，#650）都收它。

    帶著打開時資料庫的這檔（`stored`：商品條件、比價日；交易明細打開時的值在 `trades` 每一列的 `stored`）：
    - 「打開之後資料庫改過了」只在 `stale` 判斷，三種寫入鎖住這檔之後都問它（訊息照舊，ADR 0014、0017、0018、0032）。
    - 這檔現在可以做什麼：`can_check`（人工核對完成）、`can_correct_autocall`（更正比價日）。
    - 表單預填：`isin`、`autocall`（照期別）、`vwap`（要輸入進場價的標的，同人工核對的檢查）。
    存檔後 `write` 把它換成資料庫存的值（`reopen`），同一檔可以接著改、再存；人工核對、更正比價日寫入後由畫面重新打開。
    """

    draft: Draft
    config: ImportConfig  # 打開時讀的設定；之後按「檢查」換成新讀的，寫入和畫面標紅用同一份
    trades: TradeRowsDraft | None = None
    stored: Stored | None = None  # 打開時（存檔後是存檔後）資料庫的這檔；還沒有商品條件時 None

    @property
    def tdcc(self) -> str:
        return self.draft.tdcc

    @property
    def review(self) -> OrderReview:
        """打開時這檔的狀態：已鎖住、未鎖住、只有交易明細（`Draft.review`）。"""
        return self.draft.review

    @property
    def can_check(self) -> bool:
        """可以人工核對完成（#527）：還沒鎖住的商品；只有交易明細的要先存成商品條件。"""
        return self.review == OrderReview.UNLOCKED

    @property
    def can_correct_autocall(self) -> bool:
        """可以更正比價日（#650）：已鎖住的商品；還沒鎖住的比價日由核對或人工核對完成寫入。"""
        return self.review == OrderReview.LOCKED

    @property
    def isin(self) -> str:
        """打開時資料庫的 ISIN（人工核對完成帶出）；沒有時空字串。"""
        return (None if self.stored is None else self.stored.isin) or ""

    @property
    def autocall(self) -> tuple[dt.date | None, ...]:
        """打開時資料庫的比價日，照期別（`by_period`）；沒有時空的。"""
        return () if self.stored is None else tuple(by_period(self.stored.autocall or {}))

    @property
    def vwap(self) -> tuple[tuple[int, str], ...]:
        """人工核對要輸入進場價的標的（序號, 代碼）：同人工核對的檢查（`needs_initial`）。"""
        return () if self.stored is None else needs_initial(self.stored)

    def stale(
        self,
        now: Stored | None,
        *,
        dates: bool = False,
        rows: Mapping[int, Mapping[str, object]] | None = None,
        again: str = "",
    ) -> str:
        """打開之後資料庫裡這檔改過了：給作業人員看的原因（請再按一次「打開」重讀）；沒改過時空字串。

        `now` 是寫入時鎖住讀到的這檔，比商品條件（改過時原因接 `again`，更正是「後再更正」）；None 是還沒有商品條件
        （只有交易明細的新建），不比。`dates` 時再比比價日（更正比價日）。`rows` 是存檔時鎖住讀到的交易明細列
        （`trade_rows.read_rows`），和打開時的列比：多了、少了列或值改過。
        """
        if now is not None:
            seen = {} if self.stored is None else self.stored.fields
            if any(not same_value(now.fields[name], seen.get(name)) for name in now.fields):
                return _changed_after_opening("條件") + again
            if dates and tuple(by_period(now.autocall or {})) != self.autocall:
                return _changed_after_opening("比價日")
        if rows is not None and self.trades is not None:
            if rows != {row.seq: row.stored for row in self.trades.rows}:
                return _changed_after_opening("交易明細")
        return ""

    def reopen(self, saved: Stored | None, rows: Mapping[int, Mapping[str, object]] | None) -> None:
        """存檔後當成重新打開：畫面與打開時的值都換成資料庫存的值（百分比存成小數 6 位），同一檔接著改、再存時才不會
        誤判成打開之後有別人改過。`saved` 是 None 時（只改了交易明細、還沒有商品條件）商品條件不動；只有交易明細的
        新建了商品條件後是未鎖住。"""
        if saved is not None:
            draft = self.draft
            draft.values, draft.original, draft.stored = dict(saved.fields), dict(saved.fields), dict(saved.fields)
            if draft.mode is not Mode.CORRECT:
                draft.row = replace(draft.row, status=OrderReview.UNLOCKED)
            self.stored = saved
        if self.trades is not None and rows is not None:
            self.trades.reopen(rows)


def _changed_after_opening(what: str) -> str:
    return f"資料庫裡這檔的{what}在打開之後改過了，{REOPEN}"


def by_period(autocall: Mapping[int, dt.date | None]) -> list[dt.date | None]:
    """資料庫的比價日（格 → 日期）→ 照期別的輸入（第 n 個是比價日_n，空白的期別 None），到最後一個有填的格為止。"""
    last = max((slot for slot, day in autocall.items() if day is not None), default=0)
    return [autocall.get(slot) for slot in range(1, last + 1)]


def needs_initial(stored: Stored) -> tuple[tuple[int, str], ...]:
    """期初定價是 VWAP 時人工核對要輸入進場價的標的（序號, 代碼）；不是 VWAP 時空的（價格由核對條件算好了）。"""
    if not is_vwap(stored.columns["initial_pricing"]):
        return ()
    return tuple((p.seq, p.code) for p in stored.prices)


def _default_participation(values: dict[str, object]) -> dict[str, object]:
    """參與率空白時帶商品規則的預設值（BEN 100，#373、ADR 0029；起單建檔沒有這欄，資料庫已有的值優先）；回傳 `values`。"""
    rule = product_rule(values.get("Product"))
    default = None if rule is None else rule.default_participation()
    if values.get(PARTICIPATION_FIELD) is None and default is not None:
        values[PARTICIPATION_FIELD] = default
    return values


def _default_coupon_barrier(values: dict[str, object], fields: Mapping[str, object] | None) -> None:
    """起單建檔沒有配息門檻（#367）：資料庫沒有值、或還是預設值（等於資料庫的執行價）時，換成依讀到的值算的預設值
    （`default_coupon_barrier`）；作業人員改過的值不動。"""
    barrier = values.get(COUPON_BARRIER_FIELD)
    if barrier is None or (fields is not None and same_value(barrier, fields.get("Strike (%)"))):
        values[COUPON_BARRIER_FIELD] = default_coupon_barrier(values)


# ---------- 檢查 ----------


def problems(draft: Draft, config: ImportConfig) -> dict[str, str]:
    """畫面標紅的問題 {欄位: 問題}（整檔的問題放在 TDCC）；畫面上寫錯的欄也算。

    起單資料：空的就可以匯入；已鎖住的只有鎖住的原因。更正：同匯入的規則，空白也擋。人工維護未鎖住、新建：
    擋存檔的問題，加上空著的必填欄（只標紅、不擋存檔）。資料庫已有的商品上手不改，上手的問題不擋。
    """
    mode = draft.mode
    if mode is Mode.IMPORT and draft.locked_reason:
        return {TDCC_FIELD: draft.locked_reason}
    found = _blocking(draft, config, mode)
    if not mode.allow_blank:
        return found
    required = required_fields(draft.values.get("Product"))
    blank = [name for name in required if draft.values.get(name) is None and name not in found]
    return {**found, **dict.fromkeys(blank, _MISSING_NOTE)}


def _blocking(
    draft: Draft, config: ImportConfig, mode: Mode, values: Mapping[str, object] | None = None
) -> dict[str, str]:
    """擋寫入的問題 {欄位: 問題}；`values` 預設是畫面上的值。

    人工維護的必填欄可以空白；資料庫已有的商品上手不改，上手的問題不擋。
    """
    found = _value_problems(draft.values if values is None else values, draft, config, allow_blank=mode.allow_blank)
    found.update(draft.input_errors)
    if mode in (Mode.CORRECT, Mode.MAINTAIN):
        found.pop(TDCC_FIELD, None)  # 只有上手的問題放在 TDCC
    return found


def _value_problems(
    values: Mapping[str, object], draft: Draft, config: ImportConfig, *, allow_blank: bool = False
) -> dict[str, str]:
    """`allow_blank`（人工維護，#115）：必填欄（商品種類除外）與有 KI 時的 KI(%) 可以空白，只檢查有填的欄。"""
    problems: dict[str, str] = {}
    if not draft.issuer:
        problems[TDCC_FIELD] = unknown_issuer(draft.tdcc)
    elif draft.issuer not in config.issuer_names:
        problems[TDCC_FIELD] = f"上手 {draft.issuer} 在參考條件表設定沒有發行機構寫法"
    required = required_fields(values.get("Product"))  # 依商品種類：DACN 多配息門檻（#367）
    for name in FIELDS:
        value = values.get(name)
        if value is None:
            if name in draft.row.unresolved:
                problems[name] = "起單建檔算不出來，要填"
            elif name in required and not (allow_blank and name in _BLANK_ALLOWED):
                problems[name] = "必填"
            continue
        if not isinstance(value, _TYPES[KINDS[name]]) or isinstance(value, bool):
            problems[name] = f"要填{KINDS[name].value}"
        elif KINDS[name] is FieldKind.CHOICE and value not in CHOICES[name]:
            problems[name] = f"要選 {'／'.join(CHOICES[name])}"

    def filled(name: str) -> bool:
        return name not in problems and values.get(name) is not None

    product = product_name(values.get("Product")) if filled("Product") else None
    if filled("Product") and product is None:
        problems["Product"] = f"目前只做 {SUPPORTED_PRODUCTS}"
    if filled("Currency") and values["Currency"] not in config.denominations:
        problems["Currency"] = "這個幣別沒有單位面額預設值"
    rule = None if product is None else PRODUCT_RULES[product]  # 商品種類不支援時下面依商品種類的檢查都不看
    if rule is not None and filled(NON_CALL_FIELD):  # Non-Call 依商品種類（#302）
        tenor = values["Tenor (m)"] if filled("Tenor (m)") else None
        if problem := rule.non_call_problem(values[NON_CALL_FIELD], tenor):
            problems[NON_CALL_FIELD] = problem
    if rule is not None:  # 固定的選項（BEN，#373）、參與率（BEN 必填，其他要空白）、配息門檻（沒有的商品要空白）
        for name in rule.fixed_choices():
            if filled(name) and (problem := rule.fixed_choice_problem(name, values[name])):
                problems[name] = problem
        if PARTICIPATION_FIELD not in problems and (
            problem := rule.participation_problem(values.get(PARTICIPATION_FIELD))  # type: ignore[arg-type]
        ):
            problems[PARTICIPATION_FIELD] = problem
        if filled(COUPON_BARRIER_FIELD) and (problem := rule.blank_problem(COUPON_BARRIER_FIELD)):
            problems[COUPON_BARRIER_FIELD] = problem
        if filled(KO_STEP_FIELD) and (problem := rule.ko_step_problem(values[KO_STEP_FIELD])):  # type: ignore[arg-type]
            problems[KO_STEP_FIELD] = problem  # KO 降幅（#537）：Stepdown、Snowball 以外要空白，不能是負數
    if filled("Tenor (m)") and values["Tenor (m)"] < 1:
        problems["Tenor (m)"] = "至少 1"
    if filled(TRADE_FIELD) and filled(STRIKE_FIELD) and values[STRIKE_FIELD] < values[TRADE_FIELD]:
        problems[STRIKE_FIELD] = "不能早於 Trade date"
    if filled(LOOKBACK_FIELD):  # 回顧結束日（#374）：只有 BEN，回顧期間在交易日之後、最終比價日之前結束
        if rule is not None and (problem := rule.blank_problem(LOOKBACK_FIELD)):
            problems[LOOKBACK_FIELD] = problem
        elif filled(TRADE_FIELD) and values[LOOKBACK_FIELD] <= values[TRADE_FIELD]:
            problems[LOOKBACK_FIELD] = "要晚於 Trade date"
        elif filled("Final valuation date") and values[LOOKBACK_FIELD] >= values["Final valuation date"]:
            problems[LOOKBACK_FIELD] = "要早於 Final valuation date"
    underlyings = [values.get(name) is not None for name in UNDERLYINGS]
    if any(later and not earlier for earlier, later in zip(underlyings, underlyings[1:], strict=False)):
        gap = UNDERLYINGS[underlyings.index(False)]
        problems.setdefault(gap, "標的要從 BBG Code 1 依序填，中間不能空")
    if filled("Barrier Type") and "KI Barrier (%)" not in problems:
        ki = values.get("KI Barrier (%)")
        if values["Barrier Type"] == NO_BARRIER and ki is not None:
            problems["KI Barrier (%)"] = "Barrier Type 是 NONE 時要空白"
        elif values["Barrier Type"] != NO_BARRIER and ki is None:
            # 人工維護也擋：KI(%) 不在必填欄，空著存進去「檢查」找不到、寄信會寫成「-」
            hint = "；還不確定就把 Barrier Type 也先空著" if allow_blank else ""
            problems["KI Barrier (%)"] = f"有 KI 時必填{hint}"
    return problems


def _lookback_fixed(values: Mapping[str, object], stored: Stored | None) -> dict[str, str]:
    """比價已經算出回顧期初價格（#374）的商品，回顧結束日不能再改或清掉：執行價已經照它重算、留了紀錄，
    改了之後價格要怎麼回復還沒決定（保守做法，ADR 0029）。"""
    if stored is None or all(p.lookback is None for p in stored.prices):
        return {}
    if same_value(values.get(LOOKBACK_FIELD), stored.fields.get(LOOKBACK_FIELD)):
        return {}
    return {LOOKBACK_FIELD: "已經算出回顧期初價格、重算了執行價，不能再改；要改請找開發者"}


def _raise_problems(prefix: str, problems: Mapping[str, str], trades: TradeRowsDraft | None) -> None:
    """商品條件或交易明細有擋存檔的問題時，兩邊一起寫出來、整次不寫入。"""
    found = [describe(problems)] if problems else []
    if trades is not None:
        found += [f"交易明細第 {seq} 列 {name}：{text}" for (seq, name), text in trade_problems(trades).items()]
    if found:
        raise TermsError(f"{prefix}：{'；'.join(found)}")


# ---------- 寫入的結果 ----------


@dataclass(frozen=True)
class ImportLine:
    tdcc: str
    result: ImportResult
    detail: str = ""

    @property
    def imported(self) -> bool:
        return self.result in _IMPORTED


@dataclass(frozen=True)
class BatchReceipt:
    """起單資料整批匯入的結果：`workflow.order_import` 的那一筆與每檔的結果。"""

    import_id: int
    lines: tuple[ImportLine, ...]

    def count(self, result: ImportResult) -> int:
        return sum(line.result == result for line in self.lines)

    def result_of(self, tdcc: str) -> ImportResult | None:
        return next((line.result for line in self.lines if line.tdcc == tdcc), None)


@dataclass(frozen=True)
class _Outcome:
    """起單資料匯入一檔的結果，和 `workflow.order_import_line` 那一列要記的值。"""

    line: ImportLine
    confirmed: Mapping[str, object] | None = None  # 確認後的值（畫面的欄）
    previous: Mapping[str, object] | None = None  # 覆蓋前資料庫的欄位
    edits: Sequence[tuple[str, object, object]] = ()


@dataclass(frozen=True)
class Receipt:
    """更正或人工維護存檔的結果；`correction_id` 是 `workflow.term_correction` 的那一筆，
    `trade_correction_id` 是 `workflow.trade_row_correction` 的那一筆（#116）。"""

    tdcc: str
    correction_id: int | None  # 沒有改商品條件時 None（沒有寫入）
    changes: tuple[tuple[str, object, object], ...] = ()  # (欄位或 UL_n_價格, 更正前, 更正後)
    calc: CalcLine | None = None  # 重算後的核對條件；沒有重算（沒有核對條件、沒改到影響核對條件的欄）是 None
    locked: bool = True  # 存檔時已鎖住（更正）；False 是還沒鎖住的商品（人工維護，#115）
    created: bool = False  # 只有交易明細的 TDCC 新建了商品條件
    missing: tuple[str, ...] = ()  # 存檔後還空著的必填欄（只有還沒鎖住的商品會有）
    trade_correction_id: int | None = None  # 沒有改交易明細時 None
    trade_changes: tuple[TradeEdit, ...] = ()  # (row_seq, 欄, 存檔前, 存檔後)
    unmatched: tuple[str, ...] = ()  # 改了的 FC 名字裡對不到信箱的
    exited: str = ""  # 改了商品條件、這檔已出場時的存續事件（#169）：比價不會重算，事件不會跟著改

    @property
    def saved(self) -> bool:
        """有寫入（商品條件或交易明細）。"""
        return self.correction_id is not None or self.trade_correction_id is not None


# ---------- 起單資料匯入 ----------


def write_batch(
    conn: psycopg.Connection, drafts: Sequence[Draft], config: ImportConfig, *, user: str | None = None
) -> BatchReceipt:
    """把通過檢查的商品寫進資料庫；沒通過的不匯入並寫原因。整次在同一個 transaction 裡，出錯就全部不寫。

    匯入成功的檔，`values` 會補上匯入時保留的資料庫值（畫面跟資料庫一致）。
    `order_import_line.source_mail`（#40 時是 Order 原信檔名）寫起單建檔的檔名與列號。
    """
    with conn.transaction():
        import_id = import_run.open_run(conn, "order_import", {"imported_by": user or getpass.getuser()})
        lines = []
        seen: set[str] = set()
        for seq, draft in enumerate(drafts, 1):
            if draft.tdcc in seen:
                outcome = _Outcome(ImportLine(draft.tdcc, ImportResult.SKIPPED, "同一批出現兩次"))
            else:
                outcome = _import_one(conn, draft, config, import_id)
            seen.add(draft.tdcc)
            lines.append(outcome.line)
            conn.execute(
                "INSERT INTO workflow.order_import_line"
                " (import_id, seq, tdcc, result, detail, source_mail, confirmed, previous, edits)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)",
                (
                    import_id,
                    seq,
                    draft.tdcc,
                    outcome.line.result,
                    outcome.line.detail or None,
                    _source_of(draft.row),
                    to_json(outcome.confirmed),
                    to_json(outcome.previous),
                    to_json([list(edit) for edit in outcome.edits] or None),
                ),
            )
        receipt = BatchReceipt(import_id, tuple(lines))
        counts = {result: receipt.count(result) for result in ImportResult}
        import_run.finish_run(conn, "order_import", import_id, {"counts": counts})
    return receipt


def _source_of(row: OrderRow) -> str | None:
    if row.source is None:
        return None
    return f"{row.source.name} 第 {'、'.join(map(str, row.lines))} 列"


def _import_one(conn: psycopg.Connection, draft: Draft, config: ImportConfig, import_id: int) -> _Outcome:
    """起單資料匯入一檔：通過檢查、還沒鎖住的寫進資料庫（條件以起單資料為準，ISIN 與分公司配置保留）。

    在 `write_batch` 整批的 transaction 裡執行；`workflow.order_import_line` 由 `write_batch` 寫。匯入成功時
    `draft.values` 補上匯入時保留的資料庫值（畫面跟資料庫一致）。承作金額以交易明細為準，不寫 `order_amount`（#97）。
    """
    tdcc = draft.tdcc
    stored = read(conn, tdcc, lock=True)  # 匯入當下重新看一次，不用畫面打開時的狀態
    reason = _import_refused(draft, stored)
    previous = None if stored is None else stored.columns
    if reason:
        result = ImportResult.LOCKED if locked(stored) else ImportResult.SKIPPED
        return _Outcome(ImportLine(tdcc, result, reason), previous=previous)
    values = _keep_database_values(draft, stored)
    edits = _field_edits(draft.original, values)
    found = _blocking(draft, config, Mode.IMPORT, values)
    found.update(_lookback_fixed(values, stored))
    if found:
        return _Outcome(ImportLine(tdcc, ImportResult.SKIPPED, describe(found)), values, previous, edits)
    product = _product_for(values, draft, stored, config, Mode.IMPORT)
    changed = _changed(draft, values, stored, product, Mode.IMPORT)
    if stored is not None and not changed and stored.source == ProductSource.ORDER:
        line = ImportLine(tdcc, ImportResult.SAME)
    elif not _write(
        conn, tdcc, product, changed, stored, {"source": ProductSource.ORDER, "order_import_id": import_id}
    ):
        line = ImportLine(tdcc, ImportResult.SKIPPED, "讀取之後資料庫已經有這檔的商品條件，請重新讀取後再確認")
        return _Outcome(line, values, previous, edits)
    elif stored is None:
        line = ImportLine(tdcc, ImportResult.NEW)
    else:
        names = list(dict.fromkeys(COLUMN_FIELDS.get(c) or DERIVED_COLUMNS[c] for c in changed))
        detail = "改了：" + "、".join(names) if names else ""
        if stored.source != ProductSource.ORDER:
            detail = "；".join(filter(None, (f"{stored.source}建立的商品改由起單資料匯入接手", detail)))
        line = ImportLine(tdcc, ImportResult.OVERWRITTEN, detail)
    draft.values.update(values)
    return _Outcome(line, values, previous, edits)


def import_columns(row: OrderRow, config: ImportConfig) -> tuple[dict[str, object] | None, dict[str, str]]:
    """起單建檔讀到的一檔（`OrderRow.found`）匯入一個還沒有這檔的資料庫時會寫的商品條件欄（`PRODUCT_COLUMNS` → 值），
    不連資料庫；有擋匯入的問題時回傳 (None, {欄位: 問題})。

    和 `_import_one` 對資料庫沒有的商品同一套：`draft_from` 帶預設值（參與率、配息門檻），`problems` 檢查
    （必填欄、算不出來的 Strike date、商品規則、上手），`_product_for` 組欄（UF 換算、KO／KI 代碼、
    單位面額預設、發行機構寫法）。備援核對（`backup_source`，#614）用。"""
    draft = draft_from(row, None, config, checked=False)
    found = problems(draft, config)
    if found:
        return None, found
    return _product_for(draft.values, draft, None, config, Mode.IMPORT), {}


def _keep_database_values(draft: Draft, stored: Stored | None) -> dict[str, object]:
    """起單資料匯入：空白的欄不蓋掉資料庫的值，除非作業人員在畫面上看過那個值、刻意清空（打開時資料庫就有）。

    起單建檔算不出來的欄（`OrderRow.unresolved`）一定要作業人員填，不用資料庫的值補。
    """
    values = dict(draft.values)
    if stored is None:
        return values
    seen = draft.stored or {}
    for name, value in stored.fields.items():
        if (
            values.get(name) is None
            and value is not None
            and seen.get(name) is None
            and name not in draft.row.unresolved
        ):
            values[name] = value
    return values


# ---------- 更正與人工維護 ----------


def write(conn: psycopg.Connection, opened: Opened, *, reason: str = "", user: str | None = None) -> Receipt:
    """更正（已鎖住，`Mode.CORRECT`）或人工維護（`Mode.MAINTAIN`／`Mode.CREATE`）存打開的一檔（`Opened`）；
    整次在同一個 transaction 裡。設定用 `Opened.config`（和畫面標紅同一份）。

    更正：維持鎖住、核對結果不動，有核對條件的重算價格；照起單資料匯入的規則檢查，上手、發行日不改。人工維護：
    必填欄可以空白（格式錯的擋），寫入後重算核對條件；只有交易明細的新建商品條件（來源「人工維護」）。單位面額只有
    幣別改了時換成新幣別的預設值。`Opened.trades` 是這檔的交易明細（#116）：改了的格子一起寫入，在
    `workflow.trade_row_correction` 另外留一筆；更正時改到核對條件會用到的欄（分公司配置、交叉比對）條件沒改也重算。
    商品條件改了在 `workflow.term_correction` 留一筆，這檔已出場時結果另外寫出存續事件（`Receipt.exited`，#169）。
    沒改任何欄時不寫入；打開之後這檔被改過（`Opened.stale`）、鎖住狀態不對、
    建立了商品條件或交易明細沒了，丟 `TermsError`、不寫入。寫入後 `opened` 換成資料庫存的值（`Opened.reopen`，同重新打開）。
    起單資料的草稿整批匯入，用 `write_batch`。
    """
    draft, trades, config = opened.draft, opened.trades, opened.config
    mode = draft.mode
    if mode is Mode.IMPORT:
        raise ValueError("起單資料的草稿用 write_batch 整批匯入")
    tdcc, values = draft.tdcc, draft.values
    locked_product = mode is Mode.CORRECT  # 已鎖住的商品：存檔照更正（ADR 0014）
    with conn.transaction():
        stored, refused = _guard(conn, opened, mode)
        if refused:
            raise TermsError(f"{tdcc}：{refused}")
        found = _blocking(draft, config, mode)
        found.update(_lookback_fixed(values, stored))
        if locked_product:
            assert stored is not None
            for name in _FIXED_IN_CORRECTION:
                if not same_value(values.get(name), stored.fields.get(name)):
                    found[name] = "TS 回填的欄位，不能更正"
        _raise_problems(f"{tdcc} {'沒有更正' if locked_product else '沒有存檔'}", found, trades)
        product = _product_for(values, draft, stored, config, mode)
        changed = _changed(draft, values, stored, product, mode)
        trade_changes = [] if trades is None else write_trade_rows(conn, trades)
        if not changed and not trade_changes:
            return Receipt(tdcc, None, locked=locked_product)
        source = {"source": ProductSource.MANUAL} if mode is Mode.CREATE else {}
        if changed and not _write(conn, tdcc, product, changed, stored, source):
            raise TermsError(f"{tdcc}：{_ALREADY_CREATED}")  # 別人同時新增了這檔：還不存在的列鎖不到
        exists = stored is not None or bool(changed)  # 只改了交易明細、還沒有商品條件的不重算
        calc, price_changes = None, ()
        if locked_product:
            assert stored is not None
            affected = any(name in CHECK_TERM_FIELDS for _, name, _, _ in trade_changes)
            recalc = recalculate_corrected(conn, config, tdcc, stored.columns, trades_changed=affected)
            calc, price_changes = (None, ()) if recalc is None else recalc
        elif exists:
            calc = recalculate(conn, config, tdccs=[tdcc]).lines[0]
        changes = (_changes(values, stored, product, changed) if changed else []) + list(price_changes)
        user = user or getpass.getuser()
        correction_id = None
        if changed:
            previous = None if stored is None else stored.columns
            correction_id = record_terms(conn, tdcc, changes, previous, locked=locked_product, reason=reason, user=user)
        trade_id = None
        if trades is not None and trade_changes:
            prices = () if changed else price_changes  # 商品條件也改了時，價格記在商品條件的紀錄
            trade_id = _record_trades(
                conn, trades, trade_changes, prices, locked=locked_product, reason=reason, user=user
            )
        saved = read(conn, tdcc) if exists else None
        saved_trades = None if trades is None else read_rows(conn, tdcc)
    opened.reopen(saved, saved_trades)  # 存檔後當成重新打開
    return Receipt(
        tdcc,
        correction_id,
        tuple(changes),
        calc,
        locked=locked_product,
        created=stored is None and bool(changed),
        missing=()
        if locked_product
        else tuple(missing_fields(product))
        if exists
        else required_fields(draft.values.get("Product")),
        exited="" if correction_id is None else exited_event(conn, tdcc),
        **_trade_receipt(trades, trade_changes, trade_id),
    )


def exited_event(conn: psycopg.Connection, tdcc: str) -> str:
    """已出場的商品改了條件（#169）：最新的存續事件「事件 標的 事件日」；還沒出場時空字串。已出場的不再比價，
    事件不會跟著改。"""
    latest = lifecycle_status(conn, [tdcc])[tdcc].latest
    if latest is None:
        return ""
    when = latest.event_date or "沒有事件日"
    return " ".join(str(p) for p in (latest.event, latest.underlying, when) if p)


def _guard(conn: psycopg.Connection, opened: Opened, mode: Mode) -> tuple[Stored | None, str]:
    """更正與人工維護：鎖住這檔的商品條件與交易明細列，回傳 (現況, 不能寫入的原因)；原因是空字串就可以寫。

    鎖住狀態和打開時不同、只有交易明細的已經建了商品條件或交易明細沒了、打開之後商品條件或交易明細被改過
    （`Opened.stale`），都不寫。
    """
    stored = read(conn, opened.tdcc, lock=True)
    reason = _state_problem(conn, opened.tdcc, stored, mode)
    if reason:
        return stored, reason
    trades = opened.trades
    rows = None if trades is None else read_rows(conn, trades.tdcc, lock=True)
    return stored, opened.stale(stored, rows=rows, again="後再更正" if mode is Mode.CORRECT else "")


def _state_problem(conn: psycopg.Connection, tdcc: str, stored: Stored | None, mode: Mode) -> str:
    """更正與人工維護：資料庫裡這檔現在的狀態不能照打開時的規則寫入的原因；可以時空字串。"""
    if mode is Mode.CREATE:
        if stored is not None:
            return _ALREADY_CREATED
        return "" if _has_trade_rows(conn, tdcc) else "交易明細已經沒有這檔，不能新增商品條件"
    if stored is None:
        return f"資料庫已經沒有這檔商品，{REOPEN}" if mode is Mode.MAINTAIN else "資料庫沒有這檔商品"
    if mode is Mode.CORRECT and not locked(stored):
        return f"還沒鎖住（還沒核對通過），不用更正；{REOPEN}"
    if mode is Mode.MAINTAIN and locked(stored):
        return f"打開之後已經鎖住了（核對通過），{REOPEN}"
    return ""


def _import_refused(draft: Draft, stored: Stored | None) -> str:
    """起單資料匯入不寫這檔的原因：已鎖住的不寫；讀取時沒連資料庫的不覆蓋。可以寫時空字串。"""
    if locked(stored):
        assert stored is not None
        return stored.locked_reason
    if stored is not None and not draft.database_checked:
        return "讀取時沒有連上資料庫，看不到資料庫裡這檔的值；請重新讀取後再確認"
    return ""


# ---------- 組欄位、寫入 ----------


def _product_for(
    values: Mapping[str, Any], draft: Draft, stored: Stored | None, config: ImportConfig, mode: Mode
) -> dict[str, object]:
    """畫面的值 → 要寫的資料庫商品欄位。資料庫已有的商品，更正與人工維護時上手不改、幣別沒改時面額不動
    （可能是放行的 TS 值）；更正時發行日不改。起單資料匯入以起單資料為準，上手與面額都照設定換算。"""
    product = columns_of(values, config.issuer_names.get(draft.issuer), config.denominations)
    if stored is None or mode is Mode.IMPORT:
        return product
    product["issuer"] = stored.columns["issuer"]
    if same_value(values.get("Currency"), stored.fields["Currency"]):
        product["denomination"] = stored.columns["denomination"]
    if mode is Mode.CORRECT:
        product["issue_date"] = stored.columns["issue_date"]
    return product


def _changed(
    draft: Draft,
    values: Mapping[str, object],
    stored: Stored | None,
    product: Mapping[str, object],
    mode: Mode,
) -> list[str]:
    """和資料庫不同、要寫的欄（資料庫沒有這檔時和全空白比）。"""
    before = dict.fromkeys(PRODUCT_COLUMNS) if stored is None else stored.columns
    changed = [c for c in PRODUCT_COLUMNS if not same_value(before[c], product[c])]
    if mode is Mode.CREATE and not _field_edits(draft.stored or {}, values):
        return []  # 新建時商品種類、上手一定有值，要看畫面有沒有改
    return changed


def _write(
    conn: psycopg.Connection,
    tdcc: str,
    product: Mapping[str, object],
    changed: Sequence[str],
    stored: Stored | None,
    extra: Mapping[str, object],
) -> bool:
    """資料庫沒有這檔時新增（全部欄位與 `extra`），有的只更新改了的欄與 `extra`；回傳有沒有寫入。

    新增時別人同時新增了這檔（還不存在的列 `FOR UPDATE` 鎖不到）不寫入、回傳 False。
    """
    if stored is None:
        columns = ("tdcc", *PRODUCT_COLUMNS, *extra)  # 存續狀態看存續事件（ADR 0019）
        inserted = conn.execute(
            f"INSERT INTO workflow.product ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})"
            " ON CONFLICT (tdcc) DO NOTHING RETURNING tdcc",
            (tdcc, *(product[c] for c in PRODUCT_COLUMNS), *extra.values()),
        ).fetchone()
        return inserted is not None
    updates = {**{c: product[c] for c in changed}, **extra}
    if updates:
        assignments = ", ".join(f"{c} = %s" for c in updates)
        conn.execute(f"UPDATE workflow.product SET {assignments} WHERE tdcc = %s", (*updates.values(), tdcc))
    return True


# ---------- 紀錄 ----------


def _changes(
    values: Mapping[str, object],
    stored: Stored | None,
    product: Mapping[str, object],
    changed: Sequence[str],
) -> list[tuple[str, object, object]]:
    """存檔紀錄的 [(欄位, 存檔前, 存檔後)]：畫面的欄，加上換算的代碼欄、上手與單位面額
    （畫面上對應的欄沒改時另外記，例：舊資料的代碼和現在的換算不同、幣別換了面額跟著換）。"""
    before_fields = dict.fromkeys(FIELDS) if stored is None else stored.fields
    before_columns = dict.fromkeys(PRODUCT_COLUMNS) if stored is None else stored.columns
    changes = _field_edits(before_fields, values)
    edited = {name for name, _, _ in changes}
    for column in changed:
        source = DERIVED_COLUMNS.get(column)
        if source is not None and source not in edited:
            item = source if source not in FIELDS else column
            changes.append((item, before_columns.get(column), product[column]))
    return changes


def record_terms(
    conn: psycopg.Connection,
    tdcc: str,
    changes: Sequence[tuple[str, object, object]],
    previous: Mapping[str, object] | None,
    *,
    locked: bool,
    reason: str,
    user: str,
) -> int:
    """商品條件的紀錄（`workflow.term_correction`）：改了的欄與價格、存檔前的商品欄位（新建時空白）。"""
    return conn.execute(
        "INSERT INTO workflow.term_correction (tdcc, corrected_by, reason, changes, previous, locked)"
        " VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s) RETURNING correction_id",
        (tdcc, user, reason.strip() or None, to_json([list(change) for change in changes]), to_json(previous), locked),
    ).fetchone()[0]


def _record_trades(
    conn: psycopg.Connection,
    trades: TradeRowsDraft,
    changes: Sequence[TradeEdit],
    price_changes: Sequence[tuple[str, object, object]],
    *,
    locked: bool,
    reason: str,
    user: str,
) -> int:
    """交易明細的紀錄（`workflow.trade_row_correction`，#116）：改了的格子、存檔前的列；只改交易明細時重算後
    改變的價格也記在這裡。"""
    return conn.execute(
        "INSERT INTO workflow.trade_row_correction (tdcc, corrected_by, reason, changes, previous, price_changes, locked)"
        " VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s) RETURNING correction_id",
        (
            trades.tdcc,
            user,
            reason.strip() or None,
            to_json([list(change) for change in changes]),
            to_json(trades.previous()),
            to_json([list(change) for change in price_changes] or None),
            locked,
        ),
    ).fetchone()[0]


def _trade_receipt(trades: TradeRowsDraft | None, changes: Sequence[TradeEdit], trade_id: int | None) -> dict[str, Any]:
    """收據裡交易明細的部分：紀錄、改了的格子、改了的 FC 名字裡對不到信箱的；沒改交易明細時都是空的。"""
    if trades is None or trade_id is None:
        return {}
    return {
        "trade_correction_id": trade_id,
        "trade_changes": tuple(changes),
        "unmatched": unmatched_names(trades.mailbox, changes),
    }


def _field_edits(original: Mapping[str, object], values: Mapping[str, object]) -> list[tuple[str, object, object]]:
    """不同的畫面欄：[(欄位, 原本, 現在)]，依 `FIELDS` 的順序。"""
    return [
        (name, original.get(name), values.get(name))
        for name in FIELDS
        if not same_value(original.get(name), values.get(name))
    ]


# ---------- 核對寫回（ADR 0013） ----------


_BACKFILL_PRODUCT_TERMS = (ISIN, ISSUE_DATE, DENOMINATION)  # 核對寫回會改的 workflow.product 欄（回顧結束日另外處理）


def backfill(
    conn: psycopg.Connection, tdcc: str, target: Target, value: object, *, item: str, result_file: str, user: str
) -> bool:
    """核對寫回一個回填值（`fcn_checker.backfill_values`，#444）：照目標的型別寫 `workflow.product` 的
    ISIN、發行日、單位面額、回顧結束日，`workflow.autocall_date` 的比價日，或 `workflow.underlying_price` 的價格。
    已算出回顧期初價格的商品不改回顧結束日（同 `_lookback_fixed`，#374）。值有改變時在 `workflow.backfill_log`
    記原值（`item` 是參考條件表的欄名），回傳有沒有改；沒有這個標的、TS／IIS 打勾不寫。在呼叫端的 transaction 裡執行，
    這檔先用 `read(…, lock=True)` 鎖住。
    """
    require_in_transaction(conn)
    match target:
        case _ if target == LOOKBACK_END_DATE:
            (old,) = conn.execute("SELECT lookback_end_date FROM workflow.product WHERE tdcc = %s", (tdcc,)).fetchone()
            stored = read(conn, tdcc)
            fixed = stored is not None and any(p.lookback is not None for p in stored.prices)
            if fixed and not same_value(old, value):
                return False
            conn.execute("UPDATE workflow.product SET lookback_end_date = %s WHERE tdcc = %s", (value, tdcc))
        case ProductTerm(column=column) if target in _BACKFILL_PRODUCT_TERMS:  # 欄名放進 SQL 前只接受這幾個
            (old,) = conn.execute(f"SELECT {column} FROM workflow.product WHERE tdcc = %s", (tdcc,)).fetchone()
            conn.execute(f"UPDATE workflow.product SET {column} = %s WHERE tdcc = %s", (value, tdcc))
        case AutocallSlot(slot=slot):
            found = conn.execute(
                "SELECT value FROM workflow.autocall_date WHERE tdcc = %s AND slot = %s", (tdcc, slot)
            ).fetchone()
            old = None if found is None else found[0]
            conn.execute(
                "INSERT INTO workflow.autocall_date (tdcc, slot, value) VALUES (%s, %s, %s)"
                " ON CONFLICT (tdcc, slot) DO UPDATE SET value = EXCLUDED.value",
                (tdcc, slot, value),
            )
            if found is None and value is None:
                return False  # 不需要填的期別：記下來就好，不算改值
        case UnderlyingPrice(seq=seq, column=price):  # `column` 只會是 fields.PRICE_COLUMNS 的四個欄
            found, old = backfill_price(conn, tdcc, seq, price, value)
            if not found:
                return False  # 沒有這個標的（空值寫法的格子）
        case _:
            return False
    if same_value(old, value):
        return False
    log_backfill(conn, tdcc, [(item, _text(old), _text(value))], result_file=result_file, user=user)
    return True


def log_backfill(
    conn: psycopg.Connection,
    tdcc: str,
    changes: Iterable[tuple[str, str | None, str | None]],
    *,
    result_file: str,
    user: str,
) -> None:
    """`workflow.backfill_log` 記這檔的幾筆（項目, 原值, 新值）；值由呼叫端轉成文字。核對寫回（`backfill`）、
    人工核對（`manual_check`）與比價寫回顧期初價格（`observation`）共用（#529）。"""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO workflow.backfill_log (tdcc, item, old_value, new_value, result_file, written_by)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            [(tdcc, item, old, new, result_file, user) for item, old, new in changes],
        )


def create_backfilled(
    conn: psycopg.Connection,
    tdcc: str,
    values: Mapping[str, object],
    config: ImportConfig,
    *,
    isin: str | None,
    denomination: Decimal | None,
) -> dict[str, str]:
    """回補既有的 FCN 以外商品（#303）：資料庫還沒有的一檔，照起單資料匯入的檢查建立商品條件並鎖住，來源「歷史回補」。

    `values` 是畫面的欄 → 值；期初價格可以空白（舊表有空白的，之後在人工維護補）。ISIN 與單位面額用表上的值
    （面額空白時照幣別預設值）。回傳擋下的問題 {欄位: 問題}，空的表示寫好了。在呼叫端的 transaction 裡執行。
    """
    require_in_transaction(conn)
    row = OrderRow(tdcc, OrderReview.READ, config.issuer_prefixes.get(tdcc[:3], ""), dict(values))
    draft = draft_from(row, None, config)
    found = _blocking(draft, config, Mode.IMPORT)
    if values.get(PRICING_FIELD) is None:
        found.pop(PRICING_FIELD, None)
    if found:
        return found
    product = _product_for(draft.values, draft, None, config, Mode.IMPORT)
    if denomination is not None:
        product["denomination"] = denomination
    if not _write(conn, tdcc, product, PRODUCT_COLUMNS, None, {"source": ProductSource.BACKFILL, "isin": isin}):
        return {TDCC_FIELD: "資料庫已經有這檔的商品條件"}
    lock_checked(conn, tdcc)
    return {}


def lock_checked(conn: psycopg.Connection, tdcc: str) -> None:
    """核對通過，鎖住這檔的商品條件（`locked_at`）；在呼叫端的 transaction 裡執行。"""
    require_in_transaction(conn)
    conn.execute("UPDATE workflow.product SET locked_at = now() WHERE tdcc = %s", (tdcc,))


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


# ---------- 人工維護「檢查」（#115） ----------


@dataclass(frozen=True)
class MissingProduct:
    """「檢查」列出的一檔：還沒鎖住而且缺必填欄的商品，或只有交易明細的 TDCC。"""

    tdcc: str
    issuer: str  # 上手代號
    status: OrderReview  # 未鎖住／只有交易明細
    values: Mapping[str, object]  # 畫面的欄 → 資料庫的值（只有交易明細時都是空白）
    missing: tuple[str, ...]  # 缺的必填欄，依 `REQUIRED` 的順序


def missing_products(conn: psycopg.Connection, config: ImportConfig) -> tuple[MissingProduct, ...]:
    """還沒鎖住、缺必填欄的商品，和只有交易明細（還沒有商品條件）的 TDCC，依 TDCC 排。

    缺資料以起單資料的必填欄（`product_record.REQUIRED`）為準，ISIN、發行日這類由 TS 回填的不算；
    只有交易明細的，必填欄全部算缺。
    """
    found = []
    with conn.transaction():
        for tdcc, columns in unlocked_columns(conn).items():
            missing = tuple(missing_fields(columns))
            if missing:
                issuer = issuer_code(tdcc, columns["issuer"], config)
                found.append(MissingProduct(tdcc, issuer, OrderReview.UNLOCKED, fields_of(columns), missing))
        for (tdcc,) in conn.execute(  # 只問有沒有商品條件、不讀條件（`product_store` 開頭列的例外）
            "SELECT DISTINCT tdcc FROM workflow.trade_row t"
            " WHERE NOT EXISTS (SELECT 1 FROM workflow.product p WHERE p.tdcc = t.tdcc)"
        ):
            issuer = config.issuer_prefixes.get(tdcc[:3], "")
            found.append(MissingProduct(tdcc, issuer, OrderReview.TRADES_ONLY, dict.fromkeys(FIELDS), REQUIRED))
    return tuple(sorted(found, key=lambda product: product.tdcc))

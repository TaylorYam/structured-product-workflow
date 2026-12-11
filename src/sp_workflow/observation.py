"""比價（#155、ADR 0020）：每檔商品逐日比到收盤價表最新的一天，判定 KO、KI 觸及、到期接股或到期還本。

- 範圍：核對條件「完成」的商品（各標的進場價、執行價、下限價、KO 價已算出或由 TS 回填），已鎖住與未鎖住都比，
  比價狀態記下比價時是否鎖住（畫面標「未鎖住」）。已出場的不比（#169、ADR 0021）：已有存續事件
  （比價算出的 KO、接股、到期還本，人工登記的顧客贖回，舊清單）的商品比價狀態是已出場，事件不再重算；
  先假設收盤價不會事後更正。
- KO：收盤價 ≥ KO 價。非記憶式要同一個觀察日所有標的都達標；記憶式每檔標的在任一觀察日達標就記住，全部記過即 KO。
  D 型的觀察日是第一個比價日（資料庫最早的比價日；沒有 Non-Call 的 FCN_Express 是比價日_1，#302）起到最終比價日止、所有標的市場都開市的日子；P 型只看各期比價日。
  Non-Call 等於天期的商品不會提前出場，不觀察 KO（`ProductRule.no_early_exit`）。最終比價日不算 KO 的商品種類（Super Bull、BEN、FCN_Star、FCN_OneStar，
  `ProductRule.final_date_can_ko`，#310、#538、ADR 0028）即使比價日裡有最終比價日，那天也只做到期判定。BEN 預設沒有 KO（KO% 空白）；填了 KO% 的 BEN 有 KO 機制，
  待確認、由人判斷會不會提前出場（`ProductRule.ko_needs_review`，#406、ADR 0029）。比價政策都問商品規則，不支援的商品種類照 FCN（#435）。
- KO 降幅（Stepdown、Snowball，#537、ADR 0033）：KO% 每期固定往下降，第 n 期 KO% = KO% − 降幅 ×（n − 1），第 n 期涵蓋
  比價日_{n-1} 之後到比價日_n（含）。P 型在比價日_n、D 型在第 n 期的每一天用第 n 期的 KO 價（進場價 × 當期 KO%，
  half-up 到小數第 4 位；第 1 期用資料庫的 KO 價）；記憶式照舊，標的收盤 ≥ 當天的 KO 價就記住。在庫的原因寫下一次觀察
  是第幾期、KO 多少；最後一期的 KO% 不大於 0 時待確認。D 型少填期別或最後一個比價日不在天期那一格（比價日_天期）時
  待確認，不照錯的期數算（#648）。
- KI：EKI 只在最終比價日，收盤價 < 下限價；AKI 自 Strike date 之後、該標的市場的每個交易日；
  MKI（每期觀察）不比，KI 欄寫「MKI (manual)」，KO 照比、比價狀態照 KO 算；最終比價日沒有 KO 時待確認（#196）。
- 比價狀態、已比到、原因只講 KO（#196、ADR 0022）：已比到第一個比價日之前、不觀察 KO 的都空白；KI 另寫一欄
  （沒有 KI 寫 `-`，其他是英文代碼 EKI、AKI、MKI (manual)，觸及時 `<KI 種類> hit 日期 標的`，#198），每日觀察 KI 照樣每天比，
  缺它要的價格照樣等股價。
- 到期（最終比價日，沒有 KO）：沒有 KI，或 KI 曾觸及，且最差表現的標的（最終收盤價 ÷ 進場價最低）收盤價 < 執行價
  → 接股（記最差標的）；否則到期還本。事件日一律是觸價或判定的那個觀察日。
  有上限價的商品（FCN_Star、FCN_OneStar，`ProductRule.delivery_needs_review`，#538、ADR 0034）要接股時改成待確認：
  任一標的 ≥ 上限價就還本，系統不存上限價，由人判斷後登記存續事件。
- 還在 Non-call 期間（第一個比價日之前）的在庫商品，原因寫「Non-call period（第一個比價日 …）」，每日觀察 KI 已開始比的
  也一樣；Non-Call 等於天期的還沒到最終比價日時寫「還沒到最終比價日（…）」（#194）。
- 缺價格就停住：某標的在它市場的交易日要用到價格、收盤價表沒有，這檔停在那一天（已比到的日期是前一天），
  比價狀態「等股價」寫出標的與日期。交易所不在假日表、日期超出假日表涵蓋範圍、要比價了收盤價表卻完全沒有這個代碼
  → 待確認並寫原因。
- 拆股（#270、ADR 0024）：登記的拆股生效日在 Strike date 之後、不晚於觀察日的，收盤價乘上「拆股後 ÷ 拆股前」股數
  換回交易時的基準再比；商品的四個價格不動。價格已經是上手依拆股調整過的標的，換到它的價格基準日
  （`Underlying.basis`，#275、ADR 0025），比價全部時先依拆股登記重算。有拆股的標的，進場價跟 Strike date 的收盤價
  換到基準後對不起來時待確認。還沒登記的價格斷層（`stock_splits.SplitBook.jumps`）落在 Strike date 之後、
  比價範圍以內時，比到斷層前一天就停下來、待確認並寫出標的、日期與倍數；在那之前算出的出場照樣算。
- 回顧期間（lookback BEN，#374、ADR 0029）：有回顧結束日的商品，交易日（含）到回顧結束日（含）之間、所有標的市場都開市的
  日子是回顧觀察期間。比到回顧結束日以前在庫、原因「回顧期間（至 …）」；之後各標的的回顧期初價格 = min(進場價, 期間內
  收盤價（照拆股換到價格基準）)，執行價改成回顧期初價格 × 執行價(%)（half-up 到小數第 4 位），到期的最差表現改用回顧期初價格。
  期間內缺收盤價照樣等股價。寫入：回顧期初價格與執行價和資料庫不同時更新，原值與新值記在 `workflow.backfill_log`。
  已鎖住、由舊總表回補（來源「歷史回補」）的商品不覆寫執行價：算出的和資料庫的不同時待確認並寫出兩個值。
- 寫入：第一次算出出場事件時經 `lifecycle.replace_auto_events` 寫入（留紀錄）；每檔一筆
  `workflow.pricing_status`，和上一次不同才寫。拆股登記改了或更正了比價日（#660）之後，受影響、事件全部來自比價的
  已出場商品（`revisit`）忽略原本的事件重新比，結果不同就取代（不再出場就清掉事件，變回在庫）。

`observe` 只算一檔、不碰資料庫；`observe_all` 讀資料庫、算全部、寫回。
傳入的 `conn` 由 `database.connect` 建立，資料表版本已確認（#200），這裡不再檢查。
"""

from __future__ import annotations

import bisect
import datetime as dt
import getpass
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING

from fcn_checker.products import rule_or_fcn
from sp_workflow.close_prices import CloseSeries, latest_close_date, load_closes
from sp_workflow.lifecycle import (
    DELIVERY,
    KO,
    LEGACY,
    MANUAL,
    MATURITY,
    OBSERVATION,
    AutoEvent,
    LifecycleError,
    current_events_of,
    replace_auto_events,
)
from sp_workflow.product_record import (
    AKI,
    DAILY_KO_TYPES,
    EKI,
    KO_TYPES,
    MEMORY_KO_TYPES,
    MKI,
    plain,
    price_at,
    round_price,
)
from sp_workflow.product_record import NO_BARRIER as NO_KI
from sp_workflow.product_store import PricingState, Stored, StoredEvent, read_many
from sp_workflow.product_store import locked as is_locked
from sp_workflow.product_terms import log_backfill
from sp_workflow.status import CheckTerms, OrderReview, Pricing, ProductSource
from sp_workflow.stock_splits import STRIKE_CLOSE_DAYS, Jump, SplitBook, in_range, load_splits, refresh_basis
from sp_workflow.underlying_prices import write_lookback
from sp_workflow.underlying_pricing import KiTouch, Leg, converted, worst

if TYPE_CHECKING:
    import psycopg

    from fcn_checker.trading_calendar import Market, TradingCalendar

ON_BOOK = Pricing.ON_BOOK
WAIT_PRICES = Pricing.WAIT_PRICES
TO_CONFIRM = Pricing.TO_CONFIRM
EXITED = Pricing.EXITED
STATUSES = tuple(Pricing)
UNLOCKED = OrderReview.UNLOCKED

NO_KI_TEXT = "-"  # 沒有 KI 寫一槓，和有 KI 的代碼一眼分開
MKI_KI = "MKI (manual)"  # MKI 不比（比價日 1～12 不是每一期，ADR 0020），KI 欄提醒人工追蹤
MISSING_CLOSE = re.compile(
    r"^UL_\d+ (?P<code>.+?)：(?P<day>\d{4}-\d{2}-\d{2}) 沒有收盤價"
)  # 等股價的原因，`observe` 寫的


@dataclass(frozen=True)
class Underlying:
    """一個標的的代碼與核對條件算出的四個價格。"""

    seq: int
    code: str
    initial: Decimal | None  # 進場價
    strike: Decimal | None  # 執行價
    ki: Decimal | None  # 下限價
    ko: Decimal | None  # KO 價
    basis: dt.date | None = (
        None  # 價格基準日：四個價格含到這天生效的拆股（#275）；`from_stored` 帶 `Stored.price_basis`，None 是 Strike date
    )
    lookback: Decimal | None = None  # 回顧期初價格（#374）；有值時到期的表現用它算

    @property
    def name(self) -> str:
        return f"UL_{self.seq} {self.code}"


@dataclass(frozen=True)
class Terms:
    """比價用的商品條件。"""

    tdcc: str
    ko_type: str | None
    barrier_type: str | None
    strike_date: dt.date | None
    final_date: dt.date | None  # 最終比價日
    autocall: tuple[dt.date, ...]  # 資料庫的比價日（空白的不算），由早到晚
    underlyings: tuple[Underlying, ...]
    no_autocall: bool = False  # Non-Call 等於天期：不會提前出場
    final_date_callable: bool = True  # False：最終比價日不算 KO（Super Bull、BEN，#310、#373）
    trade_date: dt.date | None = None  # 回顧觀察期間的第一天（#374）
    lookback_end: dt.date | None = None  # 回顧結束日：有值是 lookback 商品（#374）
    strike_pct: Decimal | None = None  # 執行價(%)：回顧執行價 = 回顧期初價格 × 它
    keep_strike: bool = False  # 已鎖住的歷史回補商品：回顧執行價和資料庫的不同時待確認、不覆寫（#374）
    manual_ko: bool = False  # 只在到期判定的商品（BEN）填了 KO%：真的有 KO，會不會提前出場由人判斷（#406）
    ko_pct: Decimal | None = None  # KO%（有降幅時是第 1 期）
    ko_step: Decimal | None = None  # KO 降幅（#537）：每期降幾個百分點；空白或 0 是 KO 價固定
    # 各比價日是第幾期（同 `autocall` 的順序，#537）：比價日欄位第幾格減第一格 + 1，中間空白的期別（例如 BNP 不適用的期別）
    # 照樣算一期；空的時候依順序 1、2、3…
    autocall_periods: tuple[int, ...] = ()
    # 最後一個比價日在比價日欄位第幾格與天期（#648）：每日觀察＋KO 降幅的最後一格要是天期那一期，否則期數不對
    last_slot: int | None = None
    tenor_months: int | None = None
    manual_delivery: bool = False  # 到期跌破執行價時待確認、不自動接股：有上限價的商品（FCN_Star、FCN_OneStar，#538）

    @classmethod
    def from_stored(cls, found: Stored) -> Terms:
        """資料庫裡的這檔（`product_store.Stored`）→ 比價條件。標的的價格基準日用 `Stored.price_basis`。"""
        p = found.columns
        product, non_call, tenor = p["product"], p["non_call_months"], p["tenor_months"]
        rule = rule_or_fcn(product)  # 比價政策問商品規則；不支援的商品種類照 FCN（#435）
        filled = sorted(((slot, d) for slot, d in (found.autocall or {}).items() if d is not None), key=lambda x: x[1])
        first_slot = min((slot for slot, _ in filled), default=1)
        return cls(
            tdcc=found.tdcc,
            ko_type=p["ko_type"],
            barrier_type=p["barrier_type"],
            strike_date=p["strike_date"],
            final_date=p["final_valuation_date"],
            autocall=tuple(d for _, d in filled),
            underlyings=tuple(
                Underlying(
                    seq=u.seq,
                    code=u.code,
                    initial=u.initial,
                    strike=u.strike,
                    ki=u.ki,
                    ko=u.ko,
                    basis=found.price_basis(u.seq),
                    lookback=u.lookback,
                )
                for u in found.prices
            ),
            no_autocall=rule.no_early_exit(non_call, tenor),
            final_date_callable=rule.final_date_can_ko(),
            trade_date=p["trade_date"],
            lookback_end=p["lookback_end_date"],
            strike_pct=p["strike_pct"],
            keep_strike=is_locked(found) and found.source == ProductSource.BACKFILL,
            manual_ko=rule.ko_needs_review(p["ko_pct"]),
            ko_pct=p["ko_pct"],
            ko_step=p["ko_step_pct"],
            autocall_periods=tuple(slot - first_slot + 1 for slot, _ in filled),
            last_slot=filled[-1][0] if filled else None,
            tenor_months=tenor,
            manual_delivery=rule.delivery_needs_review(),
        )


@dataclass(frozen=True)
class Outcome:
    """一檔的比價結果：比價狀態、原因、已比到的日期（含，只算 KO 觀察）、算出的自動事件與 KI 欄的字。"""

    status: str
    reason: str = ""
    observed_through: dt.date | None = None
    events: tuple[AutoEvent, ...] = ()
    ki: str = ""
    lookback: tuple[Underlying, ...] = ()  # 回顧期間結束後算出回顧期初價格與執行價的標的（#374），`observe_all` 寫入
    # KI 第一次觸及（#442）：`ki` 的字由它產生，所以不另外比
    ki_touch: KiTouch | None = field(default=None, compare=False)


def observe(
    terms: Terms,
    closes: Mapping[str, Mapping[dt.date, Decimal]],
    calendar: TradingCalendar,
    through: dt.date | None,
    splits: SplitBook | None = None,
    jumps: Mapping[str, Sequence[Jump]] | None = None,
) -> Outcome:
    """把一檔商品逐日比到 `through`（收盤價表最新的一天）。`closes` 是代碼 → {收盤日: 收盤價}（原始值）。

    `splits` 是拆股登記；`jumps` 是各代碼的價格斷層（`observe_all` 先用 `price_jumps` 算好一次），沒給時這裡算。"""
    problem = _terms_problem(terms, calendar)
    if problem:
        return Outcome(TO_CONFIRM, problem)
    markets = {u.code: calendar.market_of(u.code) for u in terms.underlyings}
    final = terms.final_date
    assert final is not None and markets  # 由 _terms_problem 確認
    daily = terms.ko_type in DAILY_KO_TYPES
    memory = terms.ko_type in MEMORY_KO_TYPES
    callable_ = tuple(d for d in terms.autocall if terms.final_date_callable or d != final)  # 可以 KO 的比價日
    no_autocall = terms.no_autocall or not callable_
    ko_days = frozenset() if no_autocall or daily else frozenset(callable_)
    ko_start = callable_[0] if daily and not no_autocall else None
    aki = terms.barrier_type == AKI
    ko_first = None if no_autocall else callable_[0]  # 第一個比價日；之前是 Non-call 期間
    touch: KiTouch | None = None  # KI 第一次觸及的日期與標的
    fixed: tuple[Underlying, ...] = ()  # 回顧期間結束後的標的（回顧期初價格、回顧執行價，#374）

    def result(status: str, reason: str, day: dt.date | None = None) -> Outcome:
        """還沒出場的結果：已比到只算 KO 觀察（第一個比價日之前、不觀察 KO 的都空白，#196）。"""
        shown = day if day is not None and ko_first is not None and day >= ko_first else None
        return Outcome(status, reason, shown, ki=_ki_text(terms, touch), lookback=fixed, ki_touch=touch)

    lookback = terms.lookback_end
    if lookback is None and any(u.lookback is not None for u in terms.underlyings):
        return result(
            TO_CONFIRM, "沒有回顧結束日，但資料庫有回顧期初價格（回顧結束日被清掉了？），執行價可能還是回顧執行價"
        )
    if lookback is not None:
        problem = _lookback_problem(terms)
        if problem:
            return result(TO_CONFIRM, problem)
        if through is None or through < lookback:
            return result(ON_BOOK, f"回顧期間（至 {lookback}）")

    first = min(
        day
        for day in (
            terms.strike_date + dt.timedelta(days=1) if aki and terms.strike_date else None,
            ko_start,
            min(ko_days) if ko_days else None,
            final,
        )
        if day is not None
    )
    if through is None:
        return result(ON_BOOK, "收盤價表還沒有資料")
    if through < first and lookback is None:  # 回顧期間結束後先算回顧期初價格，再等最終比價日
        return result(ON_BOOK, _waiting(ko_first, final))
    unknown = [u.name for u in terms.underlyings if u.code not in closes]
    if unknown:
        return result(TO_CONFIRM, "；".join(f"{name}：收盤價表沒有這個代碼" for name in unknown))
    last = min(final, through)
    span = (first, last)
    if lookback is not None and terms.trade_date is not None:  # 回顧觀察期間也要在假日表範圍內（last 已過回顧結束日）
        span = (min(first, terms.trade_date), last)
    for code, market in markets.items():
        assert market is not None
        if not market.covers(*span):
            return result(
                TO_CONFIRM,
                f"{_name(terms, code)}：{span[0]}～{span[1]} 超出{market.name}假日表的涵蓋範圍"
                f"（{market.covered_from}～{market.covered_through}）",
            )

    book = splits or SplitBook()
    base = terms.strike_date or first - dt.timedelta(days=1)  # 進場價的基準日
    if jumps is None:
        jumps = price_jumps(book, calendar, {u.code: closes[u.code] for u in terms.underlyings})
    mismatch = _basis_problem(terms, closes, book)
    if mismatch:
        return result(TO_CONFIRM, mismatch)
    since = min(base, terms.trade_date) if lookback is not None and terms.trade_date else base  # 回顧期間從交易日起
    jump = _first_jump(terms, jumps, since, last)
    if lookback is not None:
        if jump is not None and jump.day <= lookback:
            return result(TO_CONFIRM, _jump_reason(terms, jump))
        found, status, reason = _lookback_prices(terms, closes, markets, book, base)
        if status:
            return result(status, reason)
        fixed = found
        terms = replace(terms, underlyings=fixed)  # 之後的比價與到期判定用回顧期初價格與回顧執行價
    end = last if jump is None else min(last, jump.day - dt.timedelta(days=1))

    remembered: set[str] = set()
    day = first
    while day <= end:
        open_ = {code for code, market in markets.items() if _open(market, day)}
        is_final = day == final
        ko_day = (ko_start is not None and day >= ko_start and len(open_) == len(markets)) or day in ko_days
        ko_day = ko_day and (terms.final_date_callable or not is_final)
        needed = set(markets) if ko_day or is_final else set()
        if aki and terms.strike_date is not None and day > terms.strike_date:
            needed |= open_
        closed = sorted(needed - open_)
        if closed:
            what = "最終比價日" if is_final else "比價日"
            return result(
                TO_CONFIRM,
                f"{what} {day} 是 {'、'.join(_name(terms, c) for c in closed)} 市場的休市日",
                _before(day, first),
            )
        prices: dict[str, Decimal] = {}
        for u in terms.underlyings:
            if u.code not in needed:
                continue
            price = closes.get(u.code, {}).get(day)
            if price is None:
                for_ki = "" if ko_day or is_final else "（每日觀察 KI）"
                return result(WAIT_PRICES, f"{u.name}：{day} 沒有收盤價{for_ki}", _before(day, first))
            prices[u.code] = converted(book, u.code, price, u.basis or base, day)
        if aki and touch is None:
            hit_ki = [u for u in terms.underlyings if u.code in prices and u.ki is not None and prices[u.code] < u.ki]
            if hit_ki:
                touch = KiTouch(day, hit_ki[0].code)
        if ko_day:
            period = _period(terms, day)
            hit = {
                u.code
                for u in terms.underlyings
                if (ko := _ko_price(terms, u, period)) is not None and prices[u.code] >= ko
            }
            remembered |= hit
            if (memory and remembered == set(markets)) or (not memory and hit == set(markets)):
                ki = _ki_text(terms, touch)
                return Outcome(EXITED, f"KO {day}", day, (AutoEvent(KO, day),), ki, fixed, touch)
        if is_final:
            return replace(_maturity(terms, prices, touch, day), lookback=fixed)
        day += dt.timedelta(days=1)
    if jump is not None:
        return result(TO_CONFIRM, _jump_reason(terms, jump), _before(jump.day, first))
    reason = _waiting(ko_first, final) if ko_first is None or last < ko_first else _step_text(terms, last)
    if fixed:
        shown = "、".join(f"{u.name} {_text(u.lookback)}" for u in fixed)
        reason = "；".join(filter(None, (reason, f"回顧期初價格 {shown}")))
    return result(ON_BOOK, reason, last)


def _lookback_problem(terms: Terms) -> str:
    """回顧期間要有交易日與執行價(%)，回顧結束日在交易日之後、最終比價日之前（人工維護已擋，資料庫直接改的再看一次）。"""
    end, trade, final = terms.lookback_end, terms.trade_date, terms.final_date
    if trade is None or terms.strike_pct is None:
        return "回顧期間要有 Trade date 和 Strike (%)"
    assert end is not None and final is not None
    if not trade < end < final:
        return f"回顧結束日 {end} 要在 Trade date {trade} 之後、最終比價日 {final} 之前"
    return ""


def _lookback_prices(
    terms: Terms,
    closes: Mapping[str, Mapping[dt.date, Decimal]],
    markets: Mapping[str, Market | None],
    book: SplitBook,
    base: dt.date,
) -> tuple[tuple[Underlying, ...], str, str]:
    """回顧期初價格與回顧執行價（#374）：回傳 (標的, 狀態, 原因)；狀態空字串表示算好了。

    回顧觀察期間是交易日（含）到回顧結束日（含）之間所有標的市場都開市的日子；收盤價照拆股換到價格基準。
    歷史回補的已鎖住商品（`keep_strike`）算出的執行價和資料庫的不同時待確認、寫出兩個值。"""
    assert terms.trade_date is not None and terms.lookback_end is not None and terms.strike_pct is not None
    days = []
    day = terms.trade_date
    while day <= terms.lookback_end:
        if all(market is not None and _open(market, day) for market in markets.values()):
            days.append(day)
        day += dt.timedelta(days=1)
    fixed, different = [], []
    for u in terms.underlyings:
        assert u.initial is not None
        lows = [u.initial]
        for day in days:
            price = closes.get(u.code, {}).get(day)
            if price is None:
                return (), WAIT_PRICES, f"{u.name}：{day} 沒有收盤價（回顧期間）"
            lows.append(converted(book, u.code, price, u.basis or base, day))
        if min(lows) >= u.initial:  # 期間內沒有比進場價低：回顧期初價格就是進場價，執行價照舊（不因進位改動）
            low, strike = u.initial, u.strike
        else:
            low = round_price(min(lows))
            strike = price_at(low, terms.strike_pct)
        if terms.keep_strike and strike != u.strike:
            different.append(f"{u.name} 算出 {_text(strike)}、資料庫 {_text(u.strike)}")
        fixed.append(replace(u, strike=strike, lookback=low))
    if different:
        return (
            (),
            TO_CONFIRM,
            f"回顧執行價和資料庫的執行價不同，沒有覆寫：{'；'.join(different)}"
            "（資料庫的執行價才對時，清掉回顧結束日就照它比價）",
        )
    return tuple(fixed), "", ""


def price_jumps(
    book: SplitBook, calendar: TradingCalendar, closes: Mapping[str, Mapping[dt.date, Decimal]]
) -> dict[str, tuple[Jump, ...]]:
    """各代碼的價格斷層，只看該市場的交易日（休市日的收盤價不算）；交易所不在假日表的代碼全部看。"""
    found = {}
    for code, series in closes.items():
        market = calendar.market_of(code)
        days = series if market is None else {d: p for d, p in series.items() if _open(market, d)}
        found[code] = book.jumps(code, days)
    return found


def _basis_problem(terms: Terms, closes: Mapping[str, Mapping[dt.date, Decimal]], book: SplitBook) -> str:
    """Strike date 之後有拆股的標的：進場價跟 Strike date 的收盤價換到價格基準後要對得起來（#275），否則寫原因。"""
    strike = terms.strike_date
    if strike is None:
        return ""
    problems = []
    for u in terms.underlyings:
        if u.initial is None or not book.splits_after(u.code, strike):
            continue
        close = book.strike_close(u.code, strike, closes.get(u.code, {}))
        if close is None:
            problems.append(f"{u.name}：收盤價表沒有 {strike} 前後的收盤價，推不出價格是不是已經含拆股")
            continue
        based = converted(book, u.code, close, u.basis or strike, strike)
        if not in_range(u.initial / based):
            problems.append(
                f"{u.name}：進場價 {u.initial} 跟 {strike} 的收盤價（換到價格基準後 {based:.6g}）對不起來，"
                "拆股登記的比例或商品的價格可能有誤"
            )
    return "；".join(problems)


def _first_jump(terms: Terms, jumps: Mapping[str, Sequence[Jump]], base: dt.date, last: dt.date) -> Jump | None:
    """基準日之後、比到的最後一天以前，各標的最早的價格斷層。"""
    found = [j for u in terms.underlyings for j in jumps.get(u.code, ()) if base < j.day <= last]
    return min(found, key=lambda j: (j.day, _seq(terms, j.code)), default=None)


def _jump_reason(terms: Terms, jump: Jump) -> str:
    return (
        f"{_name(terms, jump.code)}：{jump.day} 收盤價是 {jump.before} 的 {jump.ratio:.3g} 倍，疑似拆股或收盤價有誤"
        "（拆股請到「維護 → 拆股登記…」登記，價格錯了請重匯）"
    )


def _waiting(ko_first: dt.date | None, final: dt.date) -> str:
    """還沒到第一個比價日的在庫原因：Non-call 期間；Non-Call 等於天期的沒有比價日可等，等的是最終比價日。"""
    if ko_first is None:
        return f"還沒到最終比價日（{final}）"
    return f"Non-call period（第一個比價日 {ko_first}）"


def _stepping(terms: Terms) -> bool:
    """KO% 每期往下降（有 KO 降幅、大於 0，#537）。"""
    return bool(terms.ko_step)


def _period(terms: Terms, day: dt.date) -> int:
    """這天是第幾期（KO 降幅用，#537）：第一個比價日是第 1 期（說明書的降幅表從第一個可以出場的觀察日開始列），
    期別依比價日欄位的格數算（`Terms.autocall_periods`）。這天在前一個比價日之後、這個比價日（含）以前就是這個比價日的期別：
    每期觀察只在比價日比；每日觀察在這段期間的每一天都用這一期的 KO%。超過最後一個比價日時算最後一期。"""
    if not terms.autocall:
        return 1
    i = min(bisect.bisect_left(terms.autocall, day), len(terms.autocall) - 1)
    return terms.autocall_periods[i] if terms.autocall_periods else i + 1


def _last_period(terms: Terms) -> int:
    """最後一個比價日是第幾期（#537）。"""
    return _period(terms, terms.autocall[-1]) if terms.autocall else 1


def _period_pct(terms: Terms, period: int) -> Decimal | None:
    """第 `period` 期的 KO% = 第 1 期 KO% − 降幅 ×（期數 − 1）（#537）；沒有 KO% 時 None。"""
    if terms.ko_pct is None:
        return None
    return terms.ko_pct - (terms.ko_step or 0) * (period - 1)


def _ko_price(terms: Terms, u: Underlying, period: int) -> Decimal | None:
    """這一期這個標的的 KO 價：KO% 固定（沒有降幅）或第 1 期用資料庫的 KO 價；之後各期 = 進場價 × 當期 KO%（#537）。"""
    if not _stepping(terms) or period <= 1 or u.ko is None or u.initial is None:
        return u.ko
    pct = _period_pct(terms, period)
    assert pct is not None  # 由 _step_problem 確認
    return price_at(u.initial, pct)


def _step_problem(terms: Terms) -> str:
    """有 KO 降幅的商品比價前先確認：要有 KO%，最後一期的 KO% 要大於 0（#537）；每日觀察要填每一期的結束日、最後一個
    比價日在天期那一格（比價日_天期），不默默照錯的期數算（#648）。沒有問題時空字串。"""
    if not _stepping(terms) or terms.no_autocall:
        return ""
    if terms.ko_pct is None:
        return "有 KO 降幅，但沒有 KO%"
    periods = _last_period(terms)
    if terms.ko_type in DAILY_KO_TYPES and len(terms.autocall) < periods:  # 每日觀察要知道每一期從哪天到哪天
        return f"每日觀察的 KO 每期往下降：比價日要填每一期的結束日（應有 {periods} 個，只有 {len(terms.autocall)} 個）"
    slot, tenor = terms.last_slot, terms.tenor_months
    if terms.ko_type in DAILY_KO_TYPES and slot is not None and tenor is not None and slot < tenor:  # #648
        return (
            f"每日觀察的 KO 每期往下降：最後一個比價日在比價日_{slot}，天期 {tenor} 個月，應在比價日_{tenor}；"
            "比價日要照期別填每一期的結束日"
        )
    last_pct = _period_pct(terms, periods)
    assert last_pct is not None
    if last_pct <= 0:
        return (
            f"KO% {_text(terms.ko_pct)} 每期降 {_text(terms.ko_step)}，第 {periods} 期變成 {_text(last_pct)}%，請確認"
        )
    return ""


def _step_text(terms: Terms, last: dt.date) -> str:
    """在庫的原因（#537）：KO% 會往下降的商品寫下一次觀察是第幾期、那一期的 KO%，讓作業人員對得上 TS；其他空字串。"""
    if not _stepping(terms):
        return ""
    period = _period(terms, last + dt.timedelta(days=1))
    pct = _period_pct(terms, period)
    return "" if pct is None else f"第 {period} 期 KO {_text(pct)}%"


def _ki_text(terms: Terms, touch: KiTouch | None = None) -> str:
    """進度頁 KI 欄（#196）：KI 種類的英文代碼（#198），觸及時加第一次觸及的日期與標的；由觸及的結構產生（#442），
    曝險讀結構、不解析這段字。"""
    if terms.barrier_type == NO_KI:
        return NO_KI_TEXT
    if terms.barrier_type == MKI:
        return MKI_KI
    if touch is not None:
        return f"{terms.barrier_type} hit {touch.day} {_name(terms, touch.code)}"
    return terms.barrier_type or ""  # Barrier Type 是必填欄，完成的商品不會空白；空白時同沒有 KI 文字


def _maturity(terms: Terms, prices: Mapping[str, Decimal], touch: KiTouch | None, day: dt.date) -> Outcome:
    """最終比價日沒有 KO：依 KI 與最差表現判定接股或到期還本（表現、跌破、最差一檔由 `underlying_pricing` 算）。"""
    if terms.barrier_type == MKI:
        return Outcome(TO_CONFIRM, f"每期觀察 KI，最終比價日 {day} 沒有 KO，要人工判定接股或到期還本", day, ki=MKI_KI)
    # 最差表現：最終收盤價 ÷ 進場價（lookback 用回顧期初價格，#374；2026-11-02 使用者決定，#404）
    legs = [
        Leg(u.seq, u.code, u.lookback or u.initial, u.strike, u.ki, prices[u.code], u.ko) for u in terms.underlyings
    ]
    if terms.barrier_type == EKI:
        hit_ki = [leg for leg in legs if leg.below_ki]
        touch = KiTouch(day, hit_ki[0].code) if hit_ki else None
    ki = _ki_text(terms, touch)
    lowest = worst(legs)
    knocked = terms.barrier_type == NO_KI or touch is not None
    assert lowest is not None and lowest.strike is not None
    if knocked and lowest.below_strike:
        if terms.manual_delivery:
            return Outcome(
                TO_CONFIRM,
                f"最差標的 {lowest.code} 低於執行價：要確認最終比價日 {day} 有沒有標的 ≥ 上限價（有就到期還本，沒有就接股）",
                day,
                ki=ki,
                ki_touch=touch,
            )
        event = AutoEvent(DELIVERY, day, lowest.code)
        return Outcome(EXITED, f"接股 {lowest.code} {day}", day, (event,), ki, ki_touch=touch)
    return Outcome(EXITED, f"到期還本 {day}", day, (AutoEvent(MATURITY, day),), ki, ki_touch=touch)


def autocall_problem(autocall: Sequence[dt.date], final: dt.date | None) -> str:
    """比價日對不對得上最終比價日：要有最終比價日、有比價日、最後一期等於最終比價日；沒有問題時空字串。
    比價前（`_terms_problem`）與人工核對寫入前（`manual_check`）共用（#529）。"""
    if final is None:
        return "沒有最終比價日"
    if not autocall:
        return "沒有比價日"
    if autocall[-1] != final:
        return f"最後一個比價日 {autocall[-1]} 和最終比價日 {final} 不同"
    return ""


def _terms_problem(terms: Terms, calendar: TradingCalendar) -> str:
    """比價前先確認條件齊全；有問題時回傳待確認的原因。"""
    if terms.manual_ko:
        return "BEN 有填 KO%（有 KO 機制），會不會提前出場要人工判斷"
    if not terms.underlyings:
        return "核對條件沒有標的價格"
    if terms.ko_type not in KO_TYPES:
        return f"KO Type「{terms.ko_type or ''}」不認得"
    if terms.barrier_type not in (NO_KI, EKI, AKI, MKI):
        return f"Barrier Type「{terms.barrier_type or ''}」不認得"
    problem = autocall_problem(terms.autocall, terms.final_date)
    if problem:
        return problem
    problem = _step_problem(terms)
    if problem:
        return problem
    if terms.barrier_type == AKI and terms.strike_date is None:
        return "每日觀察 KI 要有 Strike date"
    problems = []
    for u in terms.underlyings:
        wanted = {"進場價": u.initial, "執行價": u.strike}
        if not terms.no_autocall:
            wanted["KO 價"] = u.ko
        if terms.barrier_type in (EKI, AKI):
            wanted["下限價"] = u.ki
        missing = [name for name, value in wanted.items() if value is None or (name == "進場價" and value <= 0)]
        if missing:
            problems.append(f"{u.name} 缺{'、'.join(missing)}")
        elif calendar.market_of(u.code) is None:
            problems.append(f"{u.name}：交易所不在假日表")
    return "；".join(problems)


def missing_close(reason: str) -> tuple[str, dt.date] | None:
    """等股價的原因（「UL_1 代碼：日期 沒有收盤價…」）裡缺收盤價的代碼與那一天；不是這種原因時是 None（出場清單用，#282）。"""
    found = MISSING_CLOSE.match(reason)
    return (found["code"], dt.date.fromisoformat(found["day"])) if found else None


def _open(market: Market, day: dt.date) -> bool:
    return day.weekday() < 5 and day not in market.holidays


def _before(day: dt.date, first: dt.date) -> dt.date | None:
    return None if day <= first else day - dt.timedelta(days=1)


def _name(terms: Terms, code: str) -> str:
    return next(u.name for u in terms.underlyings if u.code == code)


def _seq(terms: Terms, code: str) -> int:
    return next(u.seq for u in terms.underlyings if u.code == code)


# ---------- 資料庫 ----------


@dataclass(frozen=True)
class EventChange:
    """這次比價改了的自動事件：[事件, 事件日, 標的]，依事件日排序。"""

    tdcc: str
    previous: tuple[tuple[str, str, str | None], ...]
    current: tuple[tuple[str, str, str | None], ...]


@dataclass(frozen=True)
class ObservationReceipt:
    """一次比價的結果：比到哪一天、每檔的比價狀態、這次改了的自動事件。"""

    through: dt.date | None  # 收盤價表最新的一天
    results: tuple[PricingState, ...] = ()
    changes: tuple[EventChange, ...] = ()
    written: int = 0  # 比價狀態有變、寫了的檔數
    errors: tuple[tuple[str, str], ...] = ()  # (TDCC, 原因)：自動事件寫不進去的

    def count(self, status: str) -> int:
        return sum(r.status == status for r in self.results)

    def unfinished(self) -> tuple[PricingState, ...]:
        """還沒完成的比價狀態：等股價、待確認。"""
        return tuple(r for r in self.results if r.status in (WAIT_PRICES, TO_CONFIRM))


def observe_all(
    conn: psycopg.Connection, calendar: TradingCalendar, *, user: str | None = None, revisit: Collection[str] = ()
) -> ObservationReceipt:
    """比價全部：核對條件完成、還沒出場的商品逐日比到收盤價表最新的一天，寫出場事件與比價狀態（有變才寫）。

    已出場的不比，比價狀態是已出場；例外是 `revisit`（拆股登記改了、受影響的商品，`stock_splits.affected_exits`；
    更正了比價日的商品，#660）裡事件全部來自比價的，忽略原本的事件重新比。核對條件不再是完成、但以前比過的商品不比，
    還沒出場的比價狀態改成待確認（事件不動）。
    """
    with conn.transaction():
        through = latest_close_date(conn)
        book = SplitBook(load_splits(conn))
        refresh_basis(conn, book)  # 價格基準日依目前的拆股登記（#275）
        terms, locked, not_done, last_pricing = _load_terms(conn)
        closes = _load_closes(conn, terms)
        jumps = price_jumps(book, calendar, closes)
        existing = current_events_of(conn, [t.tdcc for t in terms])
        results: list[PricingState] = []
        changes: list[EventChange] = []
        errors: list[tuple[str, str]] = []
        for t in terms:
            events = existing.get(t.tdcc, [])
            again = t.tdcc in revisit and all(e.source == OBSERVATION for e in events)
            # 已出場：不再比價（ADR 0020），已比到的日期與 KI 沿用上一次；沒存過 KI 的寫 KI 種類（#198）
            if events and not again:
                results.append(
                    _carried(
                        last_pricing.get(t.tdcc), t.tdcc, EXITED, _exit_reason(events), locked[t.tdcc], _ki_text(t)
                    )
                )
                continue
            outcome = observe(t, closes, calendar, through, book, jumps)
            _write_lookback(conn, t, outcome.lookback, user)
            if outcome.status == EXITED or events:  # 重新比的已出場商品不再出場時清掉事件
                new = outcome.events if outcome.status == EXITED else ()
                previous = tuple(AutoEvent(e.event, e.event_date, e.underlying) for e in events if e.event_date)
                try:
                    if replace_auto_events(conn, t.tdcc, new, user=user):
                        changes.append(
                            EventChange(
                                t.tdcc,
                                tuple(e.key() for e in _sorted(previous)),
                                tuple(e.key() for e in _sorted(new)),
                            )
                        )
                except LifecycleError as exc:  # 例如比價中有人登記了顧客贖回
                    errors.append((t.tdcc, str(exc)))
                    outcome = Outcome(
                        TO_CONFIRM,
                        f"自動事件寫不進去：{exc}",
                        outcome.observed_through,
                        ki=outcome.ki,
                        ki_touch=outcome.ki_touch,
                    )
            results.append(
                PricingState(
                    t.tdcc,
                    outcome.status,
                    outcome.reason,
                    outcome.observed_through,
                    locked[t.tdcc],
                    outcome.ki,
                    outcome.ki_touch,
                )
            )
        exited = current_events_of(conn, [tdcc for tdcc in not_done if tdcc in last_pricing])
        for tdcc, (status, reason) in not_done.items():
            if exited.get(tdcc):  # 已出場的商品，核對條件後來不是完成也不影響
                results.append(_carried(last_pricing[tdcc], tdcc, EXITED, _exit_reason(exited[tdcc]), locked[tdcc]))
            elif tdcc in last_pricing:
                text = f"核對條件{status}，這次沒有比價" + (f"：{reason}" if reason else "")
                results.append(_carried(last_pricing[tdcc], tdcc, TO_CONFIRM, text, locked[tdcc]))
        written = 0
        for r in results:
            if last_pricing.get(r.tdcc) != r:
                _write_status(conn, r)
                written += 1
    return ObservationReceipt(through, tuple(results), tuple(changes), written, tuple(errors))


def _carried(
    before: PricingState | None, tdcc: str, status: str, reason: str, locked: bool, ki_kind: str | None = None
) -> PricingState:
    """這次沒比價的商品（已出場、核對條件不是完成）：已比到的日期與 KI 沿用上一次的比價狀態 `before`。

    `ki_kind`：已出場、這次照條件沒比的商品給 KI 種類（`_ki_text`）；上一次沒存 KI 時寫它、KI 觸及不沿用（#198）。
    None：照存的沿用（核對條件不是完成的商品）。
    """
    if before is None:
        return PricingState(
            tdcc=tdcc, status=status, reason=reason, observed_through=None, locked=locked, ki=ki_kind or ""
        )
    if ki_kind is not None and not before.ki:
        return PricingState(
            tdcc=tdcc, status=status, reason=reason, observed_through=before.observed_through, locked=locked, ki=ki_kind
        )
    return replace(before, status=status, reason=reason, locked=locked)


def _exit_reason(events: Sequence[StoredEvent]) -> str:
    """已出場的比價原因：顧客贖回、舊清單寫出來源；比價事件和當初算出時一樣（例：KO 2026-11-18）。"""
    manual = [e for e in events if e.source == MANUAL]
    if manual:
        e = manual[-1]
        return f"{e.event} {e.event_date or ''}".strip()
    legacy = [e for e in events if e.source == LEGACY]
    if legacy:
        return f"舊清單：{_events_text(legacy)}"
    return _events_text(events)


def _sorted(events: Sequence[AutoEvent]) -> list[AutoEvent]:
    return sorted(events, key=lambda e: (e.event_date, e.event, e.underlying or ""))


def _events_text(events: Sequence[StoredEvent]) -> str:
    return "、".join(
        " ".join(str(part) for part in (e.event, e.underlying, e.event_date or "沒有事件日") if part) for e in events
    )


def _load_terms(
    conn: psycopg.Connection,
) -> tuple[list[Terms], dict[str, bool], dict[str, tuple[str, str | None]], dict[str, PricingState]]:
    """核對條件完成的商品的比價條件、每檔是否鎖住、核對條件不是完成的 {TDCC: (狀態, 原因)}（算過核對條件的商品），
    以及各檔上一次的比價狀態（和這次算出的同一個型別，相等就不重寫）。

    商品條件與比價狀態經 `product_store.read_many`（#438、#495）。
    """
    products = read_many(conn, state=True)
    last_pricing = {tdcc: s.pricing for tdcc, s in products.items() if s.pricing is not None}
    found = [s for s in products.values() if s.check is not None]
    locked = {s.tdcc: is_locked(s) for s in found}
    not_done = {s.tdcc: (s.check.status, s.check.reason or None) for s in found if s.check.status != CheckTerms.DONE}
    terms = [Terms.from_stored(s) for s in found if s.check.status == CheckTerms.DONE]
    return terms, locked, not_done, last_pricing


def _load_closes(conn: psycopg.Connection, terms: Collection[Terms]) -> CloseSeries:
    """比價會用到的代碼的收盤價（從最早的 Strike date 前 10 天起：核對價格基準用 Strike date 前後的收盤價）。"""
    codes = sorted({u.code for t in terms for u in t.underlyings})
    starts = [d for t in terms for d in (t.strike_date, *t.autocall[:1]) if d is not None]
    starts += [t.trade_date for t in terms if t.lookback_end is not None and t.trade_date is not None]  # 回顧期間
    if not codes or not starts:
        return CloseSeries({})
    return load_closes(conn, codes, since=min(starts) - dt.timedelta(days=STRIKE_CLOSE_DAYS))


def _write_lookback(conn: psycopg.Connection, terms: Terms, fixed: Sequence[Underlying], user: str | None) -> None:
    """回顧期初價格與回顧執行價（#374）和資料庫不同的標的寫進 `workflow.underlying_price`，原值與新值記在
    `workflow.backfill_log`（同核對寫回的紀錄；`result_file` 沒有核對結果檔，寫「比價：回顧期間至 …」）。
    在 `observe_all` 的 transaction 裡執行。"""
    stored = {u.seq: u for u in terms.underlyings}
    note = f"比價：回顧期間至 {terms.lookback_end}"
    who = user or getpass.getuser()
    for u in fixed:
        was = stored[u.seq]
        if (was.lookback, was.strike) == (u.lookback, u.strike):
            continue
        write_lookback(conn, terms.tdcc, u.seq, u.lookback, u.strike)
        log_backfill(
            conn,
            terms.tdcc,
            [
                (f"UL_{u.seq}_{item}", _text(old), _text(new))
                for item, old, new in (("回顧期初價格", was.lookback, u.lookback), ("執行價", was.strike, u.strike))
                if old != new
            ],
            result_file=note,
            user=who,
        )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(plain(value), "f")


def _write_status(conn: psycopg.Connection, r: PricingState) -> None:
    touch = r.ki_touch
    conn.execute(
        "INSERT INTO workflow.pricing_status"
        " (tdcc, status, reason, observed_through, locked, ki, ki_touch_date, ki_touch_code)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (tdcc) DO UPDATE SET status = EXCLUDED.status, reason = EXCLUDED.reason,"
        " observed_through = EXCLUDED.observed_through, locked = EXCLUDED.locked, ki = EXCLUDED.ki,"
        " ki_touch_date = EXCLUDED.ki_touch_date, ki_touch_code = EXCLUDED.ki_touch_code, calculated_at = now()",
        (
            r.tdcc,
            r.status,
            r.reason or None,
            r.observed_through,
            r.locked,
            r.ki or None,
            None if touch is None else touch.day,
            None if touch is None else touch.code,
        ),
    )

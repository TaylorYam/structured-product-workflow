"""自算風險等級（#238、ADR 0023）：照承辦的 Generator 試算表（「境外結構型商品承作檢核表」工作表）的公式算 FCN 的 RR（FCN_Express、Super Bull、BEN、DACN 照同一套，#310、#373、#367）。

算核對條件時一起算（`check_terms.recalculate`）：還沒鎖住的商品每次都算，和上一次不同才寫入 `workflow.risk_level`；
已鎖住的商品只在還沒有風險等級（本功能上線前就鎖住的）或還是待算時（#525）算，有了等級之後凍結、不再重算
（更正已鎖住的商品也不重算），留下承作當時的判斷。對外：
- `assess`：一檔的計算本身（不碰資料庫），波動率向「價格來源」（`VolatilitySource`，#722）要：資料庫是
  `StoredVolatilities`（股價表），備援是 `backup_source.FileVolatilities`（價格檔資料夾）。
- `recalculate_risk`：在核對條件重算的 transaction 裡算這幾檔，寫入有變的；`fill_missing_locked`：替還沒有風險等級或還是待算的已鎖住商品算。
- `risk_levels`／`risk_level_of`：讀存好的結果（起單資料頁顯示；說明書／投資人須知的 RR 核對與寄信草稿用，#239）。
指數清單與補充、備用 ETF 由 `import_config.load_import_config` 讀設定檔 `config/risk_level.toml`；
ETF 清單以資料庫的可連結標的白名單為主（`etf_list`、`eln_whitelist`，#273）。

公式：總分 = 0.4×保本率分 + 0.2×年期分 + 0.3×結構複雜度分 + 0.1×流動性分，十進位計算。
- 保本率分：FCN 一律不保本（資料庫沒有保本率欄），固定 5。
- 年期分（`tenor_months`）：<=12 → 1、<=36 → 2、<=60 → 3、<=120 → 4、更長 5。
- 結構複雜度分 = 平均（標的種類分, 標的數量分, 波動度分）+ 提前贖回 1（FCN 一律可提前出場）。
  - 標的種類：照試算表只看 UL_1（空白算缺資料），在指數清單上是指數 3 分；在 ETF 清單上是 ETF，和指數一樣 3 分（#252）；
    否則是個股 4 分。清單與 UL_1 都用 `underlying_key` 比對：去掉彭博最後的類別字（`sheet_cells.bbg_code`，
    例：`SPX Index` → `SPX`，同存進資料庫的代碼）、美國的交易所代碼都當 `US`（白名單寫 `QQQ US Equity`、
    資料庫存 `QQQ UQ`）、不分大小寫。
  - 標的數量（非空的 UL_1～UL_5）：1～4 檔各 1～4 分、5 檔 4 分、6 檔以上 5 分。
  - 波動度：各標的 200 日波動率的平均，<=15 → 1、<=30 → 2、<=45 → 3、<60 → 4、>=60 → 5。
- 流動性分 = 0.8×評等分 + 0.2×1（可贖回頻率一律 Daily）。評等取保證機構（評等表沒有這家上手的保證機構時取發行機構）
  在交易日的評等，三家評等機構中最好（分數最小）的一家：AAA／Aaa → 1；AA+、AA、Aa1、Aa2 → 2；AA-、A+、Aa3、A1 → 3；
  A、A-、A2、A3 → 4；BBB+、Baa1 以下 → 5。
- 轉等級（下限含）：<1.8 → RR1、<2.6 → RR2、<3.4 → RR3、<4.2 → RR4、其餘 RR5。總分剛好 3.4 是 RR4（試算表的浮點誤差不重現）。
資料時間點：股價檔取取價日＝交易日那一份（內容是交易日前一個交易日收盤的彭博 VOLATILITY_200D，和試算表一致），
沒有就取交易日以前最近的一份；那一份缺任一檔標的的代碼時（新連結的標的，彭博清單隔一個交易日才有，#525），
改用交易日之後第一份標的代碼都有的。所有標的都從同一份取（選哪一份、原因怎麼寫在價格來源 `StoredVolatilities`）。評等用交易日查（`credit_ratings.RatingRows.on`）。標的代碼和股價檔逐字比對（同核對條件）。
算不出來（缺交易日、天期、標的、UL_1 或股價檔，標的不在股價檔、股價衝突或沒有 200 日波動率，上手認不出來或評等表查不到）：
交易日在 2026-10-30 以前填 RR4、狀態「回填」；之後（或沒有交易日）狀態「待算」，資料補齊後下一次重算時算出。原因都寫出缺什麼。
傳入的 `conn` 由 `database.connect` 建立，資料表版本已確認（#200），這裡不再檢查。
"""

from __future__ import annotations

import bisect
import datetime as dt
import functools
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, Protocol

from sp_workflow.credit_ratings import GUARANTOR, ISSUER, MOODYS, RatingRows, load_rows
from sp_workflow.database import require_in_transaction
from sp_workflow.import_config import ImportConfig
from sp_workflow.product_record import plain
from sp_workflow.product_store import Stored, issuer_code, locked_tdccs, read_many
from sp_workflow.sheet_cells import bbg_code
from sp_workflow.status import Risk

if TYPE_CHECKING:
    import psycopg

# 狀態
DONE = Risk.DONE
BACKFILLED = Risk.BACKFILLED
PENDING = Risk.PENDING

BACKFILL_BEFORE = dt.date(2026, 10, 30)  # 交易日在這天以前、算不出來的填 RR4（回填）
BACKFILL_LEVEL = "RR4"
RISK_LEVELS = ("RR1", "RR2", "RR3", "RR4", "RR5")

PRINCIPAL_SCORE = 5  # 保本率分：FCN 不保本
EARLY_REDEMPTION_SCORE = 1  # 提前贖回：FCN 一律有
REDEMPTION_FREQUENCY_SCORE = 1  # 可贖回頻率：一律 Daily
INDEX_SCORE, STOCK_SCORE = 3, 4  # 標的種類：指數（ETF 同分）、個股
INDEX, ETF, STOCK = "指數", "ETF", "個股"
# 彭博的美國交易所代碼（UN 紐約、UW／UQ／UR 那斯達克、UP NYSE Arca、UF Cboe…）：比對時都當美國綜合代碼 US
_US_EXCHANGES = frozenset({"US", "UA", "UB", "UC", "UD", "UF", "UM", "UN", "UP", "UQ", "UR", "UT", "UV", "UW"})

_TENOR = ((12, 1), (36, 2), (60, 3), (120, 4))  # 天期 <= 月數 → 分數；更長 5
_COUNT = {1: 1, 2: 2, 3: 3, 4: 4, 5: 4}  # 標的數量 → 分數；6 檔以上 5
_VOLATILITY = ((Decimal(15), 1), (Decimal(30), 2), (Decimal(45), 3))  # 平均 <= → 分數；<60 → 4；>=60 → 5
_VOLATILITY_TOP = Decimal(60)
_LEVELS = ((Decimal("1.8"), "RR1"), (Decimal("2.6"), "RR2"), (Decimal("3.4"), "RR3"), (Decimal("4.2"), "RR4"))
_LETTER_SCORES = {"AAA": 1, "AA+": 2, "AA": 2, "AA-": 3, "A+": 3, "A": 4, "A-": 4}  # 標準普爾、惠譽；其餘 5
_MOODYS_SCORES = {"Aaa": 1, "Aa1": 2, "Aa2": 2, "Aa3": 3, "A1": 3, "A2": 4, "A3": 4}  # 穆迪；其餘 5
_WORST = 5
_AVERAGE_QUANTUM = Decimal("0.000001")  # 存的平均波動度四捨五入到小數第 6 位（分數用沒有四捨五入的平均）


def underlying_key(code: str) -> str:
    """指數、ETF 清單比對用的代碼：去掉彭博最後的類別字（`SPX Index` → `SPX`）、轉大寫，
    美國的交易所代碼換成 US（`QQQ UQ`、`QQQ US Equity` → `QQQ US`）。"""
    parts = bbg_code(code).upper().split()
    if len(parts) == 2 and parts[1] in _US_EXCHANGES:
        parts[1] = "US"
    return " ".join(parts)


# ---------- 計算（不碰資料庫） ----------


@dataclass(frozen=True)
class RiskTerms:
    """`workflow.product` 裡算風險等級要用的欄位；`issuer` 是上手代碼（認不出來時空字串）。"""

    tdcc: str
    issuer: str
    trade_date: dt.date | None
    tenor_months: int | None
    underlyings: tuple[str | None, ...]  # UL_1～UL_5

    @property
    def codes(self) -> tuple[str, ...]:
        """非空的標的代碼。"""
        return tuple(code for code in self.underlyings if code)

    def price_date(
        self, price_dates: Sequence[dt.date], volatilities: Mapping[tuple[dt.date, str], Volatility] | None = None
    ) -> dt.date | None:
        """這檔用哪一份股價檔：交易日那份，沒有就交易日以前最近的一份（`price_file_on`）；那一份缺任一檔標的的代碼時，
        改用交易日之後第一份標的代碼都有的（新連結的標的，#525），都沒有時還是交易日那份。沒有交易日或交易日以前（含）
        沒有股價檔時 None。`volatilities` 是 None 時不看代碼、只回交易日那份（`_volatilities` 先讀那一份）。
        資料庫的價格來源 `StoredVolatilities` 與讀波動率的 `_volatilities` 都問這裡，取價日只在一處決定（#496）。"""
        if self.trade_date is None:
            return None
        base = price_file_on(self.trade_date, price_dates)
        if base is None or volatilities is None or self._all_in(base, volatilities):
            return base
        return next((d for d in self.later_dates(price_dates) if self._all_in(d, volatilities)), base)

    def later_dates(self, price_dates: Sequence[dt.date]) -> Sequence[dt.date]:
        """交易日之後的股價檔取價日（由小到大）。"""
        return () if self.trade_date is None else price_dates[bisect.bisect_right(price_dates, self.trade_date) :]

    def _all_in(self, price_date: dt.date, volatilities: Mapping[tuple[dt.date, str], Volatility]) -> bool:
        return all((price_date, code) in volatilities for code in self.codes)


@dataclass(frozen=True)
class Volatility:
    """股價檔裡一個代碼的 200 日波動率（百分點，例 31.5）；`conflict` 是同一個代碼有好幾列、值不同（沒有存值）。"""

    value: Decimal | None
    conflict: bool = False


@dataclass(frozen=True)
class Volatilities:
    """價格來源回答的一檔 200 日波動率：用哪一份、每個代碼的值或不能用的原因（不含 `UL_n 代碼：`，`assess` 補）。"""

    price_date: dt.date | None  # 存進 `RiskLevel.price_date`；None：沒有那一份
    missing: str = ""  # 沒有那一份時的原因
    values: Mapping[str, Decimal | str] = field(default_factory=dict)  # 每個標的代碼 → 200 日波動率，或原因


class VolatilitySource(Protocol):
    """風險等級的波動率來源（#722）：有交易日的這檔用哪一份、每個標的代碼的 200 日波動率或原因。
    資料庫是 `StoredVolatilities`，備援是 `backup_source.FileVolatilities`。"""

    def volatilities(self, terms: RiskTerms) -> Volatilities: ...


@dataclass(frozen=True)
class StoredVolatilities:
    """資料庫的股價表（`VolatilitySource`）：`price_dates` 是已匯入的股價檔取價日（由小到大），`found` 以
    (取價日, 代碼) 查（`_volatilities` 只讀每檔用到的那一份）。哪一份由 `RiskTerms.price_date` 決定（#525）。"""

    price_dates: Sequence[dt.date]
    found: Mapping[tuple[dt.date, str], Volatility]

    def volatilities(self, terms: RiskTerms) -> Volatilities:
        price_date = terms.price_date(self.price_dates, self.found)
        if price_date is None:
            return Volatilities(None, missing=f"沒有取價日在交易日 {terms.trade_date} 以前（含）的股價檔")
        where = f"股價檔（取價日 {price_date}）"
        values: dict[str, Decimal | str] = {}
        for code in terms.codes:
            volatility = self.found.get((price_date, code))
            if volatility is None:
                values[code] = f"{where}沒有這個代碼，交易日之後也還沒有一份所有標的都有的股價檔"
            elif volatility.conflict:
                values[code] = f"{where}這個代碼有好幾列、值不同"
            elif volatility.value is None:
                values[code] = f"{where}沒有 200 日波動率"
            else:
                values[code] = volatility.value
        return Volatilities(price_date, values=values)


@dataclass(frozen=True)
class RiskDetail:
    """算出來（完成）時的明細：各項分數與用到的資料。保本率、提前贖回、可贖回頻率是固定值，不存。"""

    tenor_months: int
    tenor_score: int
    underlying_type_score: int  # 3 指數或 ETF、4 個股（看 UL_1）
    underlying_count: int
    underlying_count_score: int
    volatilities: tuple[tuple[str, Decimal], ...]  # (代碼, 200 日波動率)，依 UL_1～UL_5
    average_volatility: Decimal  # 平均，存到小數第 6 位
    volatility_score: int
    rating_role: str  # 用的是發行機構或保證機構的評等
    ratings: tuple[tuple[str, str], ...]  # (評等機構, 評等)，交易日當時的
    rating_score: int  # 三家中最好的一家
    underlying_type: str = ""  # 指數、ETF、個股；#252 以前存的明細沒有，照分數看（`kind`）

    @property
    def kind(self) -> str:
        return self.underlying_type or (INDEX if self.underlying_type_score == INDEX_SCORE else STOCK)

    @property
    def structure_score(self) -> Decimal:
        """結構複雜度分（畫面顯示用；總分用 `total` 的精確算法）。"""
        return Decimal(self._structure_sum) / 3 + EARLY_REDEMPTION_SCORE

    @property
    def liquidity_score(self) -> Decimal:
        return Decimal("0.8") * self.rating_score + Decimal("0.2") * REDEMPTION_FREQUENCY_SCORE

    @property
    def total(self) -> Decimal:
        """總分。0.3 × 結構複雜度分 = 0.3 ×（三項和 ÷ 3 + 提前贖回）=（三項和 + 3 × 提前贖回）÷ 10：先約掉 3，才是精確的十進位。"""
        return (
            Decimal("0.4") * PRINCIPAL_SCORE
            + Decimal("0.2") * self.tenor_score
            + Decimal(self._structure_sum + 3 * EARLY_REDEMPTION_SCORE) / 10
            + Decimal("0.1") * self.liquidity_score
        )

    @property
    def _structure_sum(self) -> int:
        return self.underlying_type_score + self.underlying_count_score + self.volatility_score


@dataclass(frozen=True)
class RiskLevel:
    """一檔的風險等級。完成時有總分與明細；回填是 RR4、沒有明細；待算沒有等級。"""

    status: str  # 完成／回填／待算
    level: str | None  # RR1～RR5；待算時 None
    reason: str = ""  # 回填、待算時缺什麼
    price_date: dt.date | None = None  # 用的股價檔（取價日）
    total: Decimal | None = None
    detail: RiskDetail | None = None

    @property
    def label(self) -> str:
        """結果表的一格：RR4、RR4（回填）、待算。"""
        if self.status == DONE:
            return self.level or ""
        return f"{self.level}（{self.status}）" if self.level else self.status

    def describe(self) -> str:
        """計算明細（給作業人員跟承辦對帳）。"""
        head = f"風險等級：{self.level or '—'}（{self.status}）"
        source = f"股價檔（取價日）：{self.price_date or '沒有'}"
        detail = self.detail
        if detail is None:
            return "\n".join((head, f"原因：{self.reason}", source))
        structure, liquidity = detail.structure_score, detail.liquidity_score
        vols = "、".join(f"{code} {_number(value)}" for code, value in detail.volatilities)
        ratings = "、".join(f"{agency} {rating}" for agency, rating in detail.ratings)
        return "\n".join(
            (
                head,
                f"總分 {_number(detail.total)} = 0.4×保本率 {PRINCIPAL_SCORE} + 0.2×年期 {detail.tenor_score}"
                f" + 0.3×結構複雜度 {_number(structure)} + 0.1×流動性 {_number(liquidity)}",
                f"・保本率：不保本，{PRINCIPAL_SCORE} 分",
                f"・年期：{detail.tenor_months} 個月，{detail.tenor_score} 分",
                f"・結構複雜度：平均（標的種類 {detail.underlying_type_score}、標的數量 {detail.underlying_count_score}、"
                f"波動度 {detail.volatility_score}）+ 提前贖回 {EARLY_REDEMPTION_SCORE} = {_number(structure)}",
                f"　- 標的種類：UL_1 是{' ETF' if detail.kind == ETF else detail.kind}，{detail.underlying_type_score} 分",
                f"　- 標的數量：{detail.underlying_count} 檔，{detail.underlying_count_score} 分",
                f"　- 波動度：平均 {_number(detail.average_volatility)}（{vols}），{detail.volatility_score} 分",
                f"　- 提前贖回：有，{EARLY_REDEMPTION_SCORE} 分",
                f"・流動性：0.8×評等 {detail.rating_score} + 0.2×可贖回頻率 {REDEMPTION_FREQUENCY_SCORE}"
                f" = {_number(liquidity)}",
                f"　- 評等：{detail.rating_role} {ratings}，取最好的一家 {detail.rating_score} 分",
                source,
            )
        )


def assess(
    terms: RiskTerms,
    source: VolatilitySource,
    ratings: RatingRows,
    indices: Collection[str],
    etfs: Collection[str],
) -> RiskLevel:
    """一檔的風險等級。200 日波動率向 `source`（價格來源）要（有交易日時才問），`ratings` 是評等表，
    `indices`、`etfs` 是指數、ETF 清單（彭博代碼）。"""
    problems: list[str] = []
    trade_date = terms.trade_date
    underlyings = [(n, code) for n, code in enumerate(terms.underlyings, 1) if code]
    if trade_date is None:
        problems.append("缺交易日")
    if terms.tenor_months is None:
        problems.append("缺天期（Tenor (m)）")
    first = terms.underlyings[0] if terms.underlyings else None
    if not underlyings:
        problems.append("缺標的")
    elif not first:
        problems.append("缺 UL_1（標的種類看第一檔標的）")
    answer = None if trade_date is None else source.volatilities(terms)
    price_date = None if answer is None else answer.price_date
    if answer is not None and price_date is None:
        problems.append(answer.missing)
    found: list[tuple[str, Decimal]] = []
    for n, code in underlyings if answer is not None and price_date is not None else ():
        value = answer.values[code]
        if isinstance(value, str):
            problems.append(f"UL_{n} {code}：{value}")
        else:
            found.append((code, value))
    role, rating, problem = _rating(terms, ratings)
    if problem:
        problems.append(problem)

    if problems:
        reason = "；".join(problems)
        if trade_date is not None and trade_date < BACKFILL_BEFORE:
            return RiskLevel(BACKFILLED, BACKFILL_LEVEL, reason, price_date)
        return RiskLevel(PENDING, None, reason, price_date)
    assert terms.tenor_months is not None and rating is not None and first
    average = sum(value for _, value in found) / len(found)
    by_agency = tuple(rating.items())
    kind = _kind(first, indices, etfs)
    detail = RiskDetail(
        tenor_months=terms.tenor_months,
        tenor_score=tenor_score(terms.tenor_months),
        underlying_type_score=STOCK_SCORE if kind == STOCK else INDEX_SCORE,
        underlying_count=len(underlyings),
        underlying_count_score=count_score(len(underlyings)),
        volatilities=tuple(found),
        average_volatility=average.quantize(_AVERAGE_QUANTUM, rounding=ROUND_HALF_UP),
        volatility_score=volatility_score(average),
        rating_role=role,
        ratings=by_agency,
        rating_score=min(rating_score(agency, value) for agency, value in by_agency),
        underlying_type=kind,
    )
    total = detail.total
    return RiskLevel(DONE, level_of(total), "", price_date, total, detail)


def price_file_on(trade_date: dt.date, price_dates: Sequence[dt.date]) -> dt.date | None:
    """取價日＝交易日的股價檔；沒有就取交易日以前最近的一份；都沒有時 None。"""
    i = bisect.bisect_right(price_dates, trade_date)
    return price_dates[i - 1] if i else None


def tenor_score(months: int) -> int:
    return next((score for limit, score in _TENOR if months <= limit), _WORST)


def count_score(count: int) -> int:
    return _COUNT.get(count, _WORST)


def volatility_score(average: Decimal) -> int:
    found = next((score for limit, score in _VOLATILITY if average <= limit), None)
    if found is not None:
        return found
    return 4 if average < _VOLATILITY_TOP else _WORST


def rating_score(agency: str, rating: str) -> int:
    """一家評等機構的評等 → 評等分（BBB+、Baa1 以下都是 5）。"""
    return (_MOODYS_SCORES if agency == MOODYS else _LETTER_SCORES).get(rating, _WORST)


def level_of(total: Decimal) -> str:
    """總分 → RR1～RR5（下限含：剛好 3.4 是 RR4）。"""
    return next((level for limit, level in _LEVELS if total < limit), "RR5")


def _kind(code: str, indices: Collection[str], etfs: Collection[str]) -> str:
    """UL_1 是指數、ETF 或個股。"""
    key = underlying_key(code)
    if key in _keys(frozenset(indices)):
        return INDEX
    return ETF if key in _keys(frozenset(etfs)) else STOCK


@functools.lru_cache(maxsize=8)
def _keys(codes: frozenset[str]) -> frozenset[str]:
    """清單的比對代碼；ETF 清單上千檔，重算一批商品時只換算一次。"""
    return frozenset(underlying_key(c) for c in codes)


def _rating(terms: RiskTerms, ratings: RatingRows) -> tuple[str, dict[str, str] | None, str]:
    """(用的角色, 交易日的評等 {評等機構: 評等}, 問題)；評等表有這家上手的保證機構就用保證機構。"""
    issuer = terms.issuer
    if not issuer:
        return "", None, "認不出上手，查不到評等"
    keys = {entity.key for entity in ratings.entities}
    role = GUARANTOR if (issuer, GUARANTOR) in keys else ISSUER
    if (issuer, role) not in keys:
        return role, None, f"評等表沒有 {issuer} 的發行機構或保證機構"
    if terms.trade_date is None:
        return role, None, ""  # 缺交易日另外寫
    found = ratings.on(issuer, role, terms.trade_date)
    if found is None:
        return role, None, f"評等表沒有 {issuer} 的{role}在交易日 {terms.trade_date} 的評等"
    return role, found.by_agency(), ""


def _number(value: Decimal) -> str:
    """畫面上的數字：最多小數 4 位、去掉多餘的 0。"""
    return format(plain(value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)), "f")


# ---------- 資料庫 ----------


def recalculate_risk(conn: psycopg.Connection, found: Sequence[Stored], config: ImportConfig) -> dict[str, RiskLevel]:
    """算這幾檔（還沒鎖住的，核對條件重算鎖住商品條件列時讀好的 `Stored`），和上一次不同的寫入；在呼叫端的
    transaction 裡。

    上手代碼用 `product_store.issuer_code`（TDCC 前三碼，查不到時用發行機構的寫法反查），
    指數清單用 `config.index_underlyings`，ETF 清單見 `etf_list`。
    """
    require_in_transaction(conn)
    stored = risk_levels(conn, [s.tdcc for s in found])
    assessed = _assess_all(conn, found, config)
    for tdcc, risk in assessed.items():
        if stored.get(tdcc) != risk:
            write_risk_level(conn, tdcc, risk)
    return assessed


def fill_missing_locked(conn: psycopg.Connection, config: ImportConfig, tdccs: Sequence[str] | None = None) -> int:
    """替還沒有風險等級或還是待算的已鎖住商品（`tdccs` 有值時只看這幾檔）算一次，回傳寫了幾檔（結果和存的待算一樣的不寫）；在呼叫端的 transaction 裡。

    本功能上線前就鎖住的商品、鎖住時資料還不齊的商品（#525）用這個補；有了等級（完成或回填）之後凍結，不再重算。
    不鎖商品條件列（已鎖住的條件只有更正會改，更正不重算風險等級），寫入只蓋掉待算的（`pending_only`）：
    別的連線同時補了同一檔時以先寫的為準。
    """
    require_in_transaction(conn)
    candidates = locked_tdccs(conn, tdccs)
    have = {  # 已經有等級（完成、回填）的凍結
        t
        for (t,) in conn.execute(
            "SELECT tdcc FROM workflow.risk_level WHERE tdcc = ANY(%s) AND status <> %s", (candidates, PENDING)
        )
    }
    missing = [tdcc for tdcc in candidates if tdcc not in have]
    pending = risk_levels(conn, missing)
    written = 0
    for tdcc, risk in _assess_all(conn, list(read_many(conn, missing).values()), config).items():
        if pending.get(tdcc) != risk:
            write_risk_level(conn, tdcc, risk, pending_only=True)
            written += 1
    return written


def _assess_all(conn: psycopg.Connection, found: Sequence[Stored], config: ImportConfig) -> dict[str, RiskLevel]:
    """這幾檔（依 TDCC 排好的 `Stored`）的風險等級，不寫入。"""
    if not found:
        return {}
    terms = [_terms(s, config) for s in found]
    price_dates = [d for (d,) in conn.execute("SELECT DISTINCT price_date FROM workflow.price_import ORDER BY 1")]
    source = StoredVolatilities(price_dates, _volatilities(conn, terms, price_dates))
    ratings = load_rows(conn)
    etfs = etf_list(conn, config)
    return {t.tdcc: assess(t, source, ratings, config.index_underlyings, etfs) for t in terms}


def _terms(found: Stored, config: ImportConfig) -> RiskTerms:
    """資料庫裡的這檔 → 算風險等級要用的欄位。"""
    p = found.columns
    issuer = issuer_code(found.tdcc, p["issuer"], config)
    return RiskTerms(found.tdcc, issuer, p["trade_date"], p["tenor_months"], found.underlyings)


def etf_list(conn: psycopg.Connection, config: ImportConfig) -> frozenset[str]:
    """標的種類分用的 ETF：資料庫白名單上的 ETF（還沒匯入過時用設定檔的備用清單），加上設定檔的補充 ETF（#273）。"""
    from sp_workflow.eln_whitelist import stored_etfs

    listed = stored_etfs(conn)
    return config_etfs(config) if listed is None else listed | config.etf_underlyings


def config_etfs(config: ImportConfig) -> frozenset[str]:
    """只看設定檔的 ETF 清單：備用清單加上補充 ETF（資料庫還沒匯入白名單時的 `etf_list`；備援核對不連資料庫，#614）。"""
    return config.fallback_etf_underlyings | config.etf_underlyings


def risk_levels(conn: psycopg.Connection, tdccs: Sequence[str] | None = None) -> dict[str, RiskLevel]:
    """存好的風險等級（`tdccs` 是 None 時全部）；還沒算過的檔不在結果裡。"""
    where, params = ("", ()) if tdccs is None else (" WHERE tdcc = ANY(%s)", (list(tdccs),))
    return {
        tdcc: RiskLevel(status, level, reason or "", price_date, total, None if detail is None else _detail(detail))
        for tdcc, status, level, reason, price_date, total, detail in conn.execute(
            "SELECT tdcc, status, risk_level, reason, price_date, total_score, detail FROM workflow.risk_level" + where,
            params,
        )
    }


def risk_level_of(conn: psycopg.Connection, tdcc: str) -> RiskLevel | None:
    """一檔存好的風險等級；還沒算過時 None。"""
    return risk_levels(conn, [tdcc]).get(tdcc)


def _volatilities(
    conn: psycopg.Connection, terms: Sequence[RiskTerms], price_dates: Sequence[dt.date]
) -> dict[tuple[dt.date, str], Volatility]:
    """每檔用到的那一份股價檔裡、它的標的的 200 日波動率：先讀交易日那份，缺代碼的檔再讀交易日之後第一份標的代碼都有的
    （#525；只讀那一份，不讀之後全部，#529）。"""
    found = _read_volatilities(
        conn, {(d, code) for t in terms if (d := t.price_date(price_dates)) is not None for code in t.codes}
    )
    first: dict[tuple[tuple[str, ...], tuple[dt.date, ...]], dt.date | None] = {}  # 同樣標的、同樣日期只查一次
    later = set()
    for t in terms:
        base = t.price_date(price_dates)
        if base is None or all((base, code) in found for code in t.codes):
            continue
        key = (tuple(sorted(set(t.codes))), tuple(t.later_dates(price_dates)))
        if key not in first:
            first[key] = _first_with_all(conn, *key)
        if (day := first[key]) is not None:
            later |= {(day, code) for code in t.codes}
    return {**found, **_read_volatilities(conn, later)}


def _first_with_all(conn: psycopg.Connection, codes: Sequence[str], dates: Sequence[dt.date]) -> dt.date | None:
    """這幾份股價檔（取價日由小到大）裡第一份這幾個代碼都有的取價日；只看有沒有這一列（同 `RiskTerms._all_in`），
    都沒有時 None。"""
    if not dates or not codes:
        return None
    row = conn.execute(
        "SELECT price_date FROM workflow.daily_price WHERE price_date = ANY(%s) AND code = ANY(%s)"
        " GROUP BY price_date HAVING count(DISTINCT code) = %s ORDER BY price_date LIMIT 1",
        (list(dates), list(codes), len(codes)),
    ).fetchone()
    return None if row is None else row[0]


def _read_volatilities(
    conn: psycopg.Connection, wanted: Collection[tuple[dt.date, str]]
) -> dict[tuple[dt.date, str], Volatility]:
    """股價檔裡這些 (取價日, 代碼) 的 200 日波動率（多讀到的組合也帶回來，不影響結果）。"""
    if not wanted:
        return {}
    return {
        (price_date, code): Volatility(value, conflict)
        for price_date, code, value, conflict in conn.execute(
            "SELECT price_date, code, volatility_200d, conflict_rows IS NOT NULL FROM workflow.daily_price"
            " WHERE price_date = ANY(%s) AND code = ANY(%s)",
            (sorted({d for d, _ in wanted}), sorted({c for _, c in wanted})),
        )
    }


def write_risk_level(conn: psycopg.Connection, tdcc: str, risk: RiskLevel, *, pending_only: bool = False) -> None:
    """寫一檔的風險等級；`pending_only` 時已經有等級的（完成、回填）不動，只蓋掉待算的（補已鎖住的商品）。"""
    detail = None if risk.detail is None else json.dumps(_detail_json(risk.detail), ensure_ascii=False)
    conflict = (
        " ON CONFLICT (tdcc) DO UPDATE SET status = EXCLUDED.status, risk_level = EXCLUDED.risk_level,"
        " total_score = EXCLUDED.total_score, reason = EXCLUDED.reason, price_date = EXCLUDED.price_date,"
        " detail = EXCLUDED.detail, calculated_at = now()"
    )
    if pending_only:
        conflict += " WHERE workflow.risk_level.status = %s"
    conn.execute(
        "INSERT INTO workflow.risk_level (tdcc, status, risk_level, total_score, reason, price_date, detail)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)" + conflict,
        (tdcc, risk.status, risk.level, risk.total, risk.reason or None, risk.price_date, detail)
        + ((PENDING,) if pending_only else ()),
    )


def _detail_json(detail: RiskDetail) -> dict[str, Any]:
    """明細 → jsonb（數字存成字串，讀回來是同一個 Decimal）。"""
    return {
        "tenor_months": detail.tenor_months,
        "tenor_score": detail.tenor_score,
        "underlying_type_score": detail.underlying_type_score,
        "underlying_type": detail.underlying_type,
        "underlying_count": detail.underlying_count,
        "underlying_count_score": detail.underlying_count_score,
        "volatilities": [[code, str(value)] for code, value in detail.volatilities],
        "average_volatility": str(detail.average_volatility),
        "volatility_score": detail.volatility_score,
        "rating_role": detail.rating_role,
        "ratings": [list(pair) for pair in detail.ratings],
        "rating_score": detail.rating_score,
    }


def _detail(data: Mapping[str, Any]) -> RiskDetail:
    return RiskDetail(
        **{
            **data,
            "volatilities": tuple((code, Decimal(value)) for code, value in data["volatilities"]),
            "average_volatility": Decimal(data["average_volatility"]),
            "ratings": tuple((agency, rating) for agency, rating in data["ratings"]),
        }
    )

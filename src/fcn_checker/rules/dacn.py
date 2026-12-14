"""DACN（區間計息）各上手共用的說明書內部規則（各家核對規則 §3.4、§3.5）：配息公式的保證期數 = Non-Call、價格表一列的
配息門檻價格 = 期初價格 × 配息門檻 %；另有情境試算共用的 n/M 配息算法（路線圖 #575）：區間計息的每期配息、累積配息 = 各段
已進位的每期配息 × 期數的加總。

期數規則也只寫在這裡（workflow #726）：區間計息的期別 = 第 g + 1 期到天期（`accrual_span`，各家的期別檢查都用它）、配息公式
區間計息期別的檢查（`accrual_range`，JPM、HSBC）、情境寫出的保證期數的結果身分（`scenario_guaranteed`，GS、JPM、HSBC、MS）
與「固定配息只有開頭一行、第 1～g 期」（`leading_fixed`），以及情境配息列共用的讀不到（`unreadable`）、期別寫法
（`row_spans`、`covered_span`）與驗算結果（`verdict`）。真的不同的留在各家：GS、JPM 的年利率 ÷ 12、HSBC 的「× c」、
各家的用語與錯訊。

沒有樣本的型態（核對規則 §3.1）各家以 `kit.Sampled` 宣告（要看哪幾項、各支援哪些值、依序；錯訊由宣告組出，workflow #725），
保證期數那一項是 `guaranteed`；保證期數寫在第幾條由各家傳入。保證期數的欄位名（說明書 `GUARANTEED`、投資人須知
`IIS_GUARANTEED`）、情境配息列的型別 `CouponRow` 與配息門檻 % 的兩種來源（執行價 %、價格表欄頭 %）在說明書讀取端
（parsers/dacn.py）。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal

from ..parsers.dacn import GUARANTEED, IIS_GUARANTEED, CouponRow
from ..schema import CheckResult, Evidence, Line, ParsedField
from ..schema import CheckStatus as S
from ..standard_fields import PriceRow
from . import kit
from .iis import IisIssuerContext, vs_term_sheet
from .kit import Q4, Aspect, Check, IssuerContext

PERIODS_RID = "doc.coupon_periods"
# SG、Nomura、Natixis 的 `doc.guaranteed_periods` 結果沿用的欄位名（見 `guaranteed_periods`）
OLD_RESULT_FIELD = "guaranteed_periods"
SCENARIO_GUARANTEED_RID = "doc.scenario_guaranteed_periods"


def guaranteed(supported: tuple[int, ...]) -> Aspect:
    """沒有樣本的型態（`kit.Sampled` 的一項）：說明書的保證期數 g（`GUARANTEED`）不在 `supported` 裡。"""

    def check(ctx: IssuerContext) -> list[str]:
        g = ctx.ts.f(GUARANTEED)
        return [f"保證 {g.value} 期"] if g.ok and g.value not in supported else []

    return check


def guaranteed_periods(
    ctx: IssuerContext,
    article: int | str,
    *,
    source: str = "配息公式保證全額配息",
    name: str = "配息公式保證期數",
    call: str = "提前出場",
    result_field: str = GUARANTEED,
) -> CheckResult:
    """保證期數 = 日期表或 KO 起日推得的 Non-Call（核對規則 §3.5）：保證期數寫在第 `article` 項（條號；文件用其他寫法時
    直接給位置，例 UBS「商品基本資料八」）的 `source`（配息公式或日期表），`call` 是這家對提前出場的稱呼。

    讀的一律是 `GUARANTEED`；`result_field` 只是核對結果的欄位名：SG、Nomura、Natixis 的結果沿用欄位名統一前的
    `OLD_RESULT_FIELD`（核對紀錄裡的結果不變，workflow #726）。"""
    f = ctx.ts.f
    g, k = f(GUARANTEED), f("first_callable_period")
    return kit.doc_check(ctx, "doc.guaranteed_periods", result_field, name, k, g).compare(
        k.value,
        g.value,
        evidence=list(g.evidence),
        fail_message=f"{_where(article)}{source}的期數須等於第一個可{call}期（Non-Call）",
    )


def _where(article: int | str) -> str:
    return f"第 {article} 項" if isinstance(article, int) else article


def iis_guaranteed_periods(ctx: IisIssuerContext) -> CheckResult:
    """投資人須知（`IIS_GUARANTEED`）推得的保證期數 = 同商品說明書配息公式的保證期數（`GUARANTEED`；BNP、UBS、MS、CA、GS、
    JPM、HSBC DACN 投資人須知共用）。"""
    return vs_term_sheet(
        ctx,
        "iis.guaranteed_periods",
        IIS_GUARANTEED,
        "配息公式保證期數",
        source=GUARANTEED,
        message="須等於同商品說明書配息公式的保證期數",
    )


# ---------------------------------------------------------------- 期數規則（workflow #726）


def accrual_span(g: int, last: int) -> tuple[int, int]:
    """區間計息的期別 = 第 g + 1 期到 `last`（天期；情境在中途出場時是出場期）：保證期數 g 之後每一期都區間計息。"""
    return g + 1, last


def accrual_range(ctx: IssuerContext, name: str, fail_message: str) -> CheckResult:
    """配息公式區間計息的期別（讀出欄位 `accrual_range`，(a, T)）= 第 g + 1 期到天期（JPM、HSBC DACN 核對規則 §3.3）；
    `name` 是項目名稱（含位置），`fail_message` 是這家的用語。"""
    f = ctx.ts.f
    g, tenor, rng = f(GUARANTEED), f("tenor_months"), f("accrual_range")
    check = kit.doc_check(ctx, PERIODS_RID, "accrual_range", name, g, tenor, rng)
    if (problem := check.blocked) is not None:
        return problem
    first, last = accrual_span(g.value, tenor.value)
    a, b = rng.value
    return check.compare(f"{first}～{last}", f"{a}～{b}", evidence=list(rng.evidence), fail_message=fail_message)


def scenario_guaranteed(ctx: IssuerContext, key: str, name: str, *deps: ParsedField) -> Check:
    """情境寫出的保證期數（固定配息的期別）那一筆的結果身分：`doc.scenario_guaranteed_periods`、欄位 `{key}_guaranteed_periods`
    （`key` 例「情境2」）、項目名稱 `name`；要和說明書的保證期數比（GS、JPM、HSBC、MS 每個情境一筆，核對規則 §3.5）。"""
    return kit.doc_check(ctx, SCENARIO_GUARANTEED_RID, f"{key}_guaranteed_periods", name, *deps)


def leading_fixed(rows: Sequence[CouponRow]) -> CouponRow | None:
    """情境配息列的固定配息只有一行、是第一行、從第 1 期起時，那一行；否則 None（要再比它的最後一期 = 保證期數 g）。"""
    fixed = [r for r in rows if r.fixed]
    return fixed[0] if len(fixed) == 1 and rows[0].fixed and fixed[0].first == 1 else None


def unreadable(ctx: IssuerContext, rid: str, field: str, name: str, lines: Sequence[Line], problem: str) -> CheckResult:
    """情境讀不到（`problem` 是說明）時的人工覆核結果：有原文行 → 寫法不合法，沒有 → 缺漏。"""
    pf = ParsedField.invalid(field, list(lines), problem) if lines else ParsedField.missing(field, problem)
    blocked = kit.doc_check(ctx, rid, field, name, pf).blocked
    assert blocked is not None  # 讀不到或無效的欄位一定擋下
    return blocked


def row_spans(rows: Iterable[CouponRow]) -> str | None:
    """每一行配息算式的期別（`a～b`，單期 `a`），依序以頓號相接；沒有列時 None。"""
    return "、".join(f"{r.first}～{r.last}" if r.last > r.first else str(r.first) for r in rows) or None


def covered_span(rows: Sequence[CouponRow]) -> str | None:
    """幾行配息列合起來的期別：第一行的第一期～最後一行的最後一期（中間連不連續另判）；沒有列時 None。"""
    return f"{rows[0].first}～{rows[-1].last}" if rows else None


def row_evidence(rows: Iterable[CouponRow]) -> list[Evidence]:
    """各行配息算式的原文行（依序）。"""
    return kit.evidence(x for r in rows for x in r.lines)


def verdict(
    check: Check, issues: list[str], evidence: list[Evidence], tolerance: str, *, incalculable: bool = False
) -> CheckResult:
    """情境配息驗算的結果：`issues` 是算不對的說明；`incalculable`（例：文件寫的 M 是 0）時不判對錯，轉人工覆核。"""
    if incalculable:
        return check.result(
            S.REVIEW_REQUIRED, reason="document_inconsistent", message="；".join(issues), evidence=evidence
        )
    return check.compare(
        None, None, ok=not issues, evidence=evidence, tolerance=tolerance, fail_message="；".join(issues)
    )


# ---------------------------------------------------------------- 配息門檻價格


def barrier_price(
    check: Check, row: PriceRow, pct: ParsedField, missing: str, initial: str = "期初價格"
) -> CheckResult:
    """價格表一列的配息門檻價格（`barrier` 欄）= `initial` × 配息門檻 %，四捨五入（half-up）到 4 位（核對規則 §3.4）；
    該列讀不到配息門檻價格時轉人工覆核（錯訊 `missing`）。說明書與投資人須知共用，各家給比對項目（`check`）與用語。"""
    actual = row.prices.get("barrier")
    if actual is None:
        return check.result(S.REVIEW_REQUIRED, reason="document_missing", message=missing, evidence=list(row.evidence))
    base = row.prices["initial"]
    return check.compare(
        (base * pct.value / 100).quantize(Q4, ROUND_HALF_UP),
        actual,
        evidence=[*row.evidence, *pct.evidence],
        tolerance="四捨五入（half-up）到 4 位",
        message=f"{initial} {base} × {pct.value}%",
    )


@dataclass(frozen=True, kw_only=True)
class BarrierColumn:
    """說明書價格表的配息門檻欄（`barrier`）用字：`rid`、表的位置（例「第 15 條價格表」）、欄名（例「配息門檻」）、
    欄頭 % 須等於的定義（錯訊用）、期初價格的稱呼與價格表的讀出欄位名（BARC `price_table`、GS `underlying_table`）。"""

    rid: str
    table: str
    column: str
    definition: str
    initial: str
    table_field: str = "price_table"

    @property
    def price(self) -> str:
        """每列價格的稱呼（欄名已是「…價格」時不再加，例 GS「應計執行價格」）。"""
        return self.column if self.column.endswith("價格") else f"{self.column}價格"


def barrier_column(ctx: IssuerContext, spec: BarrierColumn) -> list[CheckResult]:
    """說明書價格表配息門檻欄：欄頭 % = 配息門檻定義的 %；每列價格 = 期初價格 × %，四捨五入（half-up）到 4 位（BARC、GS
    DACN 核對規則 §3.4）。"""
    f = ctx.ts.f
    pct, table, rows, uls = f("coupon_barrier_pct"), f(spec.table_field), f("underlying_prices"), f("underlyings")
    rid, where = spec.rid, f"{spec.table}{spec.column}"
    head = kit.doc_check(ctx, rid, "coupon_barrier_head", f"{where}欄頭 %", pct, table)
    if (problem := head.blocked) is not None:
        return [problem]
    lines = table.value.head_lines.get("barrier", ())
    shown = table.value.pcts.get("barrier")
    out = [
        head.compare(
            pct.value,
            shown,
            fail=S.MISMATCH if shown is not None else S.REVIEW_REQUIRED,
            reason="document_inconsistent" if shown is not None else "document_missing",
            evidence=[*pct.evidence, *map(Evidence.of, lines)],
            fail_message=f"須等於{spec.definition}的 %" if shown is not None else "欄頭讀不到 %",
        )
    ]
    whole = kit.doc_check(ctx, rid, "coupon_barrier_prices", f"{spec.table}{spec.price}", pct, rows)
    if (problem := whole.blocked) is not None:
        return [*out, problem]
    for i, row in enumerate(rows.value, start=1):
        label = uls.value[i - 1] if uls.ok and i <= len(uls.value) else f"第 {i} 檔標的"
        check = kit.doc_check(ctx, rid, f"{label} {spec.price}", f"UL_{i} {spec.price}", pct)
        out.append(barrier_price(check, row, pct, f"{spec.table}第 {i} 列讀不到{spec.price}", spec.initial))
    return out


# ---------------------------------------------------------------- 情境試算的 n/M 配息（路線圖 #575）

# 文件寫的進位方式 → decimal 進位常數；各家情境的讀取端把文件用字換成常數，錯訊再換回用字
ROUNDING_ZH = {ROUND_HALF_UP: "四捨五入", ROUND_DOWN: "無條件捨去", ROUND_UP: "無條件進位"}


def _places(step: Decimal) -> str:
    exp = step.as_tuple().exponent
    return "整數" if exp == 0 else f"小數點以下 {-exp} 位"


def accrual_coupon(
    denomination: Decimal,
    rate: Decimal,
    days: int,
    total_days: int,
    step: Decimal,
    rounding: str = ROUND_HALF_UP,
    per_year: int = 1,
) -> Decimal | None:
    """區間計息的每期配息 = 面額 × 配息率 `rate`% ÷ `per_year` × (n ÷ M)，依文件寫的位數（`step`，例 0.01）與進位方式
    （`rounding`，只收 `ROUNDING_ZH` 列的常數）。`rate` 多數上手是月配息率（`per_year` = 1）；GS 寫年利率 ÷ 12
    （`per_year` = 12，和 M 一起只除一次，x.xx5 剛好在進位點時不會因先除 12 失準）。n、M 是文件自己寫的假設天數，本身
    不核對；M 是 0 時算不出（None）：呼叫端要先把 M = 0 轉人工覆核（各家一致，路線圖 #575），`accrual_coupon_issues`
    收到 M = 0 只回一則說明以防漏接。"""
    if rounding not in ROUNDING_ZH:
        raise ValueError(f"不支援的進位方式 {rounding}（只收 {'、'.join(ROUNDING_ZH)}）")
    if total_days == 0:
        return None
    return (denomination * rate / 100 * days / (total_days * per_year)).quantize(step, rounding)


def accrual_coupon_issues(
    label: str,
    actual: Decimal,
    denomination: Decimal,
    rate: Decimal,
    days: int,
    total_days: int,
    step: Decimal,
    rounding: str = ROUND_HALF_UP,
    per_year: int = 1,
) -> list[str]:
    """文件寫的區間計息每期配息 `actual` 和 `accrual_coupon` 不同時的錯訊（相同時空清單）。"""
    expected = accrual_coupon(denomination, rate, days, total_days, step, rounding, per_year)
    if expected == actual:
        return []
    per = f" ÷ {per_year}" if per_year != 1 else ""
    formula = f"{denomination} × {rate}%{per} × ({days} ÷ {total_days})"
    if expected is None:
        return [f"{label} {actual} 的算式 {formula} 的 M 是 0，算不出"]
    return [f"{label} {actual} 應為 {formula} = {expected}（{ROUNDING_ZH[rounding]}到{_places(step)}）"]


@dataclass(frozen=True)
class CouponLeg:
    """累積配息的一段：文件寫的（已進位的）每期配息 × 期數，例：第 1～g 期、第 g+1 期到天期。"""

    amount: Decimal
    periods: int


def coupon_total(legs: Sequence[CouponLeg]) -> Decimal:
    """累積（總）配息 = 各段已進位的每期配息 × 期數的加總（同各家 FCN 的累積配息算法）。"""
    return sum((leg.amount * leg.periods for leg in legs), Decimal(0))


def coupon_total_issues(label: str, actual: Decimal, legs: Sequence[CouponLeg]) -> list[str]:
    """文件寫的累積配息 `actual` 和 `coupon_total` 不同時的錯訊（相同時空清單）。"""
    expected = coupon_total(legs)
    if expected == actual:
        return []
    parts = " + ".join(f"{leg.amount} × {leg.periods} 期" for leg in legs)
    return [f"{label} {actual} 應為 {parts} = {expected}"]

"""CA DACN 說明書內部規則（docs/checker/rules/ca-dacn-check-rules.md，workflow #600）。

沿用 CA FCN 的說明書內部規則（rules/ca.py：配息率其他出處、名稱與幣別一致、天期、第 15 項 (4) 與情境一月數、記憶式、贖回 %），
另加：沒有樣本的型態轉人工（§3.1）、月配息率 = 參考條件表年利率 ÷ 12（說明書沒有年利率，§3.3）、保證期數 = Non-Call 與
區間累積期別 a = g + 1、N = 天期（§3.5，第 9 項 (a) 與第 16 項各處）、情境二、三用文件寫的 n/M 驗算固定配息、區間累積配息
與累積配息（§3.7）。配息門檻 %（`field.coupon_barrier_pct`）、情境重複寫出的配息率與面額、情境一平均年化報酬率
（`scenario.params`，說明書沒有年利率時改比參考條件表）、審查標準（名稱樣板 `product_names.DACN`）是各上手共用的規則。
抓不到、歧義或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from ..parsers.ca_dacn import ScenarioCalc
from ..parsers.common import Mention
from ..schema import CheckResult
from ..schema import CheckStatus as S
from . import ca, dacn, kit
from .kit import Q4, IssuerContext

ISSUER = ca.ISSUER
# 本上手規則可讀的參考條件表欄位（ADR 0009）：說明書沒有年利率，月配息率依表上年利率核對（同 MS；CA FCN 規則不讀）
REFERENCE_FIELDS = ("coupon_pa_pct",)
Q2 = Decimal("0.01")
NOT_COVERED = [
    *(x for x in ca.NOT_COVERED if x["rule_id"] not in ("doc.scenario_calculations", "doc.template_variants")),
    {
        "rule_id": "doc.accrual_calculations",
        "description": "區間計息的 n、N、區間累積配息觀察期間與觀察日、各期實際配息金額不核對（只核對第 9 項 (a) 的固定寫法、"
        "保證期數與區間累積期別、月配息率與配息門檻；ADR 0030）",
    },
    {
        "rule_id": "doc.scenario_calculations",
        "description": "第 16 項情境二、三寫的 n、M 本身不核對（固定配息、區間累積配息與累積配息用文件寫的 n/M 驗算）；情境二、三的"
        "平均年化報酬率（依天期換算，不是年利率）、總報酬率、股數、剩餘金額、情境三的執行價與收盤價不核對",
    },
    {
        "rule_id": "doc.template_variants",
        "description": "依規則推得、待樣本驗證（轉人工覆核）：美元以外的幣別、單一標的、KO 每期觀察或非記憶式、KI 每日觀察、"
        "保證期數或 Non-Call 不是 1；KI 每期觀察（MKI）是 CA 的不支援樣態；寫法和現行版不同的範本不支援（不看交易日早晚）",
    },
]
SAMPLED = dacn.Sampled(
    "CA DACN 樣本只有美元計價、多標的、KO 每日觀察＋記憶式、KI 無或到期觀察、保證 1 期、Non-Call 1",
    (
        dacn.currency(("USD",)),
        dacn.baskets,
        dacn.ko("ko_observation"),
        dacn.ki(("none", "AM")),
        dacn.guaranteed((1,), field="coupon_guaranteed_periods"),
        dacn.non_call((1,)),
    ),
)
CALC_RID = "doc.scenario_calculations"


def monthly_coupon(ctx: IssuerContext) -> list[CheckResult]:
    """第 9 項配息表配息率 = 參考條件表年利率 ÷ 12，四捨五入（half-up）到 4 位（核對規則 §3.3；CA FCN 比第 16 項年化配息率）。"""
    monthly = ctx.ts.f("monthly_coupon_pct")
    where = Mention("第 9 項配息表", monthly.value if monthly.ok else None, tuple(monthly.evidence))
    return kit.rate_mentions(
        ctx,
        "derive.monthly_coupon",
        "monthly_coupon_pct",
        "月配息率",
        [where],
        lambda annual, value: (kit.monthly_of_annual(annual) == value, kit.monthly_of_annual(annual)),
        "四捨五入（half-up）到 4 位",
        lambda annual: f"推算：年利率 {annual}% ÷ 12",
    )


def span(value: tuple[int, int] | None) -> str | None:
    """區間累積期別 (a, N) → `a~N`（投資人須知規則共用）。"""
    return f"{value[0]}~{value[1]}" if value else None


def coupon_periods(ctx: IssuerContext) -> list[CheckResult]:
    """區間累積期別 a~N：a = 保證期數 + 1、N = 天期；第 9 項 (a)、第 16 項基本假設、情境二、三各一筆（核對規則 §3.5）。"""
    f = ctx.ts.f
    g, tenor = f("coupon_guaranteed_periods"), f("tenor_months")
    expected = span((g.value + 1, tenor.value)) if g.ok and tenor.ok else None
    rid, message = "doc.coupon_periods", "區間累積配息期別須從保證期數 + 1 到天期"
    art9 = f("accrual_periods")
    places = [("第 9 項 (a)「區間累積配息金額：於配息期(a~N)」", art9), *f("scenario_accrual_places").value]
    return [
        kit.doc_check(ctx, rid, pf.name, f"{where}的期別", g, tenor, pf).compare(
            expected, span(pf.value) if pf.ok else None, fail_message=message
        )
        for where, pf in places
    ]


def scenario_guaranteed_periods(ctx: IssuerContext) -> list[CheckResult]:
    """第 16 項基本假設「第1 個配息期：固定配息」、情境二、三「第 1 個月固定配息金額」的期數 = 第 9 項 (a) 保證期數（§3.5）。"""
    g = ctx.ts.f("coupon_guaranteed_periods")
    return [
        kit.doc_check(
            ctx, "doc.scenario_guaranteed_periods", place.value.name, f"{place.where}的 g", g, place.value
        ).compare(g.value, place.value.value, fail_message="須等於第 9 項 (a)「固定配息金額：於配息期(g)」的保證期數")
        for place in ctx.ts.f("scenario_guaranteed_places").value
    ]


def _key(c: ScenarioCalc) -> str:
    return f"情境{c.where[-1]}"


def _fixed(ctx: IssuerContext, c: ScenarioCalc, denom: Decimal, monthly: Decimal) -> CheckResult:
    """固定配息 A = 第 6 項面額 × 配息表配息率，四捨五入（half-up）到 2 位（§3.7 ①）。"""
    pf = c.fixed
    check = kit.doc_check(ctx, CALC_RID, f"{_key(c)}_fixed", f"{c.where}固定配息金額", pf)
    expected = (denom * monthly / 100).quantize(Q2, ROUND_HALF_UP)
    return check.compare(
        expected,
        pf.value.amount if pf.ok else None,
        tolerance="四捨五入（half-up）到小數點以下 2 位",
        fail_message=f"固定配息金額須為第 6 項面額 {denom} × 配息表配息率 {monthly}%",
    )


def _accrual(ctx: IssuerContext, c: ScenarioCalc, denom: Decimal, monthly: Decimal) -> CheckResult:
    """區間累積配息：Y = X × n ÷ M（half-up 4 位）、B = 面額 × X% × n ÷ M（half-up 2 位，`dacn.accrual_coupon`）且 = 面額 × Y%
    （half-up 2 位）；M 是 0 算不出，轉人工覆核（§3.7 ②）。X 是配息表配息率（算式寫的 X 由 `scenario.params` 核對）。"""
    pf = c.accrual
    name = f"{c.where}區間累積配息金額"
    check = kit.doc_check(ctx, CALC_RID, f"{_key(c)}_accrual", name, pf)
    if (problem := check.blocked) is not None:
        return problem
    a = pf.value
    if a.total_days == 0:
        return check.result(
            S.REVIEW_REQUIRED,
            actual=a.amount,
            evidence=pf.evidence,
            reason="scenario_unknown_wording",
            message=f"{name}的算式 ×({a.days}/{a.total_days}) 的 M 是 0，算不出，請人工確認",
        )
    y = (monthly * a.days / a.total_days).quantize(Q4, ROUND_HALF_UP)
    issues = (
        [] if a.pct == y else [f"Y {a.pct}% 應為 {monthly}% × ({a.days} ÷ {a.total_days}) = {y}%（half-up 到 4 位）"]
    )
    issues += dacn.accrual_coupon_issues("區間累積配息金額", a.amount, denom, monthly, a.days, a.total_days, Q2)
    by_y = (denom * a.pct / 100).quantize(Q2, ROUND_HALF_UP)
    if a.amount != by_y:
        issues.append(f"區間累積配息金額 {a.amount} 不等於第 6 項面額 {denom} × {a.pct}% = {by_y}")
    expected = dacn.accrual_coupon(denom, monthly, a.days, a.total_days, Q2)
    return check.compare(
        expected,
        a.amount,
        ok=not issues,
        tolerance="四捨五入（half-up）：Y 到 4 位、金額到 2 位",
        fail_message="；".join(issues),
    )


def _total(ctx: IssuerContext, c: ScenarioCalc, g: int, tenor: int) -> CheckResult:
    """累積配息 C = A × g + B × (天期 − g)（A、B 是文件寫的已進位金額，§3.7 ③）。"""
    pf = c.total
    check = kit.doc_check(ctx, CALC_RID, f"{_key(c)}_total", f"{c.where}累積配息金額", pf, c.fixed, c.accrual)
    if (problem := check.blocked) is not None:
        return problem
    legs = (dacn.CouponLeg(c.fixed.value.amount, g), dacn.CouponLeg(c.accrual.value.amount, tenor - g))
    issues = dacn.coupon_total_issues("累積配息金額", pf.value, legs)
    return check.compare(dacn.coupon_total(legs), pf.value, ok=not issues, fail_message="；".join(issues))


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境二、三用文件寫的 n/M 驗算固定配息、區間累積配息與累積配息（核對規則 §3.7）；n、M 本身、平均年化報酬率不核對。"""
    f = ctx.ts.f
    calcs, denom, monthly = f("scenario_calcs"), f("denomination"), f("monthly_coupon_pct")
    g, tenor = f("coupon_guaranteed_periods"), f("tenor_months")
    head = kit.doc_check(ctx, CALC_RID, "scenario_calcs", "第 16 項情境二、三算式", calcs, denom, monthly, g, tenor)
    if (problem := head.blocked) is not None:
        return [problem]
    d = Decimal(denom.value)
    out: list[CheckResult] = []
    for c in calcs.value:
        out += [
            _fixed(ctx, c, d, monthly.value),
            _accrual(ctx, c, d, monthly.value),
            _total(ctx, c, g.value, tenor.value),
        ]
    return out


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    return [
        dacn.template_variant(ctx, SAMPLED),
        dacn.guaranteed_periods(
            ctx,
            9,
            source="(a)「固定配息金額：於配息期(g)」",
            name="配息公式保證期數",
            field="coupon_guaranteed_periods",
        ),
        *coupon_periods(ctx),
        *scenario_guaranteed_periods(ctx),
        *monthly_coupon(ctx),
        *ca.coupon_mentions(ctx),
        *ca.document_info(ctx),
        *ca.periods(ctx),
        *ca.autocall_terms(ctx),
        *ca.memory(ctx),
        *ca.repeated_terms(ctx),
        *scenario_calculations(ctx),
    ]

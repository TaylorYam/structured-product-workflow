"""HSBC DACN 專屬規則（docs/checker/rules/hsbc-dacn-check-rules.md，workflow #644）：沒有樣本的型態、保證期數 g = Non-Call、
區間配息期別 = 第 g + 1 期到天期、變動配息率的年利率 = 固定配息率、第 12 條(1) 區間下限價 = 期初股價 × 配息門檻 %、表後的
殘留註記、第 18 條情境的期別與驗算（用文件寫的 n/Nt，同 #575 的決定）；其他說明書內部規則照 HSBC FCN（rules/hsbc.py 的價格表
欄頭 %、日期表與 Nt、名稱與幣別一致；FCN 的情境重算 `hsbc_scenario` 不跑，改由本模組依 DACN 寫法核對）。

配息門檻 %（`field.coupon_barrier_pct`，區間下限價欄頭 %）、情境價格表逐格（含區間下限價欄，`scenario.reprint`）、情境假設與
配息算式的面額、月配息率（`scenario.params`；情境不交平均年化報酬率）、情境三寫出的執行價（`scenario.strike`）、審查標準（名稱樣板
`product_names.DACN`）與回填是各上手共用的規則。抓不到、歧義或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from ..parsers.hsbc_dacn import Row, Scenario, Scenarios
from ..schema import CheckResult, Evidence, Item, Line, ParsedField
from ..schema import CheckStatus as S
from . import dacn, hsbc, kit
from .hsbc_ben import flagged_result
from .hsbc_scenario import PROFIT_TOLERANCE
from .kit import Q2, Check, IssuerContext

ISSUER = hsbc.ISSUER
NOT_COVERED = [
    *(x for x in hsbc.NOT_COVERED if x["rule_id"] not in ("doc.scenario_complex", "doc.scenario_other_annualized")),
    {
        "rule_id": "doc.accrual_calculations",
        "description": "區間配息的 nt、Nt 與各期實際配息金額不核對（只核對第 11 條(1) 的固定寫法、年利率、配息門檻 = 區間下限價"
        "欄頭 %、保證期數與區間配息期別；ADR 0030）",
    },
    {
        "rule_id": "doc.scenario_calculations",
        "description": "第 18 條情境核對假設價格表 = 第 12 條(1)、假設天期、面額、月配息率、配息期數、發行價格與期初投資金額、"
        "配息算式的面額與月配息率、固定與區間配息列的期別，並用文件寫的 n/Nt 驗算各配息算式（年利率 ÷ 12 不先進位，"
        "同 #575）、提前到期給付金額與情境一、二的損益；情境假設的天數 n/Nt 本身、平均年化報酬率、假設股價、期末匯率、"
        "情境三的交割股數、零股與損益不核對",
    },
    {
        "rule_id": "doc.template_variants",
        "description": "依規則推得、待樣本驗證（轉人工覆核）：美元以外的計價幣別、KO 每期觀察、有 KI、4 檔以外的標的數、"
        "保證期數或 Non-Call 不是 1；KI 每期觀察（MKI）維持人工（#386）；寫法和現行版不同的範本不支援（不看交易日早晚）",
    },
]
GUARANTEED = "coupon_guaranteed_periods"
PERIODS_RID = "doc.coupon_periods"
CALC_RID = "doc.scenario_calculations"
WHERE = "第一章第 18 條"
RESIDUE_STATUS = S.MISMATCH  # 表後除了範本固定的 `註3：[…]` 以外的方括號：判不一致（同 HSBC BEN）


def _count(ctx: IssuerContext) -> list[str]:
    """標的檔數：2 份樣本都是 4 檔（多標的寫法同 HSBC FCN，但沒有樣本的檔數保守轉人工，待 Yam 確認）。"""
    uls = ctx.ts.f("underlyings")
    return [f"{len(uls.value)} 檔標的"] if uls.ok and len(uls.value) != 4 else []


SAMPLED = dacn.Sampled(
    "HSBC DACN 樣本只有美元計價、KO 每日觀察（記憶式與非記憶式）、4 檔標的、無 KI、保證 1 期 = Non-Call 1",
    (
        dacn.currency(("USD",)),
        dacn.ko("ko_observation", memory_only=False),
        _count,
        # 每期觀察（MKI）另由 dacn.monthly_ki 維持人工（#386），不寫「待樣本驗證」
        dacn.ki(("none", "P")),
        dacn.guaranteed((1,), field=GUARANTEED),
        dacn.non_call((1,)),
    ),
    manual=(dacn.monthly_ki,),
)


def _ev(lines: Iterable[Line]) -> list[Evidence]:
    return [Evidence.of(x) for x in lines]


def accrual_range(ctx: IssuerContext) -> CheckResult:
    """第 11 條(1)「第a至T個計息期間：每單位面額 x 變動配息率」的期別 = 第 g + 1 期到天期（核對規則 §3.3）。"""
    f = ctx.ts.f
    g, tenor, rng = f(GUARANTEED), f("tenor_months"), f("accrual_range")
    check = kit.doc_check(ctx, PERIODS_RID, "accrual_range", "第一章第 11 條(1) 區間配息期別", g, tenor, rng)
    if (problem := check.blocked) is not None:
        return problem
    a, b = rng.value
    return check.compare(
        f"{g.value + 1}～{tenor.value}",
        f"{a}～{b}",
        evidence=list(rng.evidence),
        fail_message="「第a至T個計息期間：每單位面額 x 變動配息率」須從保證期數 g + 1 起到天期（第 15 條(1)）",
    )


def accrual_rate(ctx: IssuerContext) -> CheckResult:
    """第 11 條(1) 變動配息率 `x% × 1/12 × (nt/Nt)` 的年利率 = 固定配息率的年利率（核對規則 §3.3）。"""
    f = ctx.ts.f
    main, other = f("coupon_pa_pct"), f("accrual_rate_pct")
    return kit.doc_check(
        ctx, "doc.coupon_mentions", "accrual_rate_pct", "第一章第 11 條(1) 變動配息率的年利率", main, other
    ).compare(main.value, other.value, evidence=list(other.evidence), fail_message="須等於固定配息率的年利率")


def coupon_barrier(ctx: IssuerContext) -> list[CheckResult]:
    """第 12 條(1) 每列區間下限價 = 期初股價 × 配息門檻 %，四捨五入（half-up）到 4 位（核對規則 §3.4；情境價格表的區間下限價
    欄由共用 `scenario.reprint` 逐格和第 12 條(1) 比）。"""
    f = ctx.ts.f
    pct, rows, uls = f("coupon_barrier_pct"), f("underlying_prices"), f("underlyings")
    rid = "doc.coupon_barrier"
    whole = kit.doc_check(ctx, rid, "coupon_barrier_prices", "第一章第 12 條(1) 區間下限價", pct, rows)
    if (problem := whole.blocked) is not None:
        return [problem]
    out = []
    for i, row in enumerate(rows.value, start=1):
        label = uls.value[i - 1] if uls.ok and i <= len(uls.value) else (row.ticker or f"第 {i} 檔標的")
        check = kit.doc_check(ctx, rid, f"{label} 區間下限價", f"UL_{i} 區間下限價（配息門檻價）", pct)
        out.append(
            dacn.barrier_price(check, row, pct, f"第一章第 12 條(1) 第 {i} 列讀不到區間下限價", initial="期初股價")
        )
    return out


def template_residue(ctx: IssuerContext) -> CheckResult:
    """第 12 條(1) 表後的註記：範本固定的 `註3：[…]` 通過；其他方括號殘留判不一致（核對規則 §3.4）。"""
    check = Check("doc.template_residue", "template_residue", Item.expected("第 12 條(1) 標的表後的註記"), ctx.document)
    return flagged_result(check, ctx.ts.f("template_residue"), RESIDUE_STATUS)


# ---------------------------------------------------------------- 第 18 條情境（核對規則 §3.5、§3.6）


def _scenarios(ctx: IssuerContext) -> ParsedField:
    return ctx.ts.f("scenario_coupons")


def _span(rows: list[Row]) -> str | None:
    return "、".join(f"{r.first}～{r.last}" if r.last > r.first else str(r.first) for r in rows) or None


def _times_ok(row: Row) -> bool:
    """`× c` 的 c（沒寫時視為 1）= 這一列的期數。"""
    return (row.times or 1) == row.last - row.first + 1


def _unreadable(ctx: IssuerContext, rid: str, field: str, name: str, sc: Scenario) -> CheckResult:
    pf = ParsedField.invalid(field, list(sc.lines), sc.problem) if sc.lines else ParsedField.missing(field, sc.problem)
    blocked = kit.doc_check(ctx, rid, field, name, pf).blocked
    assert blocked is not None  # 讀不到或無效的欄位一定擋下
    return blocked


def scenario_periods(ctx: IssuerContext) -> list[CheckResult]:
    """情境的期別（核對規則 §3.5）：每個情境的「本商品於第1個至第g個計息期間發放固定配息」與固定配息列 `第1個至第g個` 的 g =
    保證期數（`doc.scenario_guaranteed_periods`）；區間配息列（`doc.coupon_periods`）情境一只有第 g + 1 期（在下一期提前到期）、
    情境二是第 g + 1 至 T 期（T = 天期）、情境三沒有區間配息列且寫「第g+1個至第T個計息期間皆無累積配息」；`× c` 的 c = 列的期數。"""
    f = ctx.ts.f
    g, tenor, scs = f(GUARANTEED), f("tenor_months"), _scenarios(ctx)
    if not scs.ok:
        return [
            kit.doc_check(ctx, "doc.scenario_guaranteed_periods", "scenario_coupons", f"{WHERE}情境", scs).review(scs)
        ]
    out = []
    for sc in scs.value.cases:
        key = f"情境{sc.number}"
        fixed_field, fixed_name = f"{key}_guaranteed_periods", f"{WHERE}{sc.case}固定配息的期別"
        if sc.problem:
            out.append(_unreadable(ctx, "doc.scenario_guaranteed_periods", fixed_field, fixed_name, sc))
            continue
        fixed = [r for r in sc.rows if r.fixed]
        accrual = [r for r in sc.rows if not r.fixed]
        check = kit.doc_check(ctx, "doc.scenario_guaranteed_periods", fixed_field, fixed_name, g)
        if (problem := check.blocked) is None:
            spans = "、".join(f"1～{s.last}" for s in sc.fixed_spans) or None
            ok = (
                len(fixed) == 1
                and sc.rows[0] is fixed[0]
                and (fixed[0].first, fixed[0].last) == (1, g.value)
                and _times_ok(fixed[0])
                and bool(sc.fixed_spans)
                and all(s.last == g.value for s in sc.fixed_spans)
            )
            out.append(
                check.compare(
                    f"1～{g.value}",
                    f"算式 {_span(fixed)}；發放固定配息 {spans}",
                    ok=ok,
                    evidence=_ev(x for r in fixed or sc.rows for x in r.lines)
                    + _ev(x for s in sc.fixed_spans for x in s.lines),
                    fail_message="第一行須是固定配息「第1個至第g個計息期間 … 固定配息率」（× 期數），且「本商品於第1個至第g個"
                    "計息期間發放固定配息」，g = 第 11 條(1) 的保證期數",
                )
            )
        else:
            out.append(problem)
        out.append(_accrual_periods(ctx, sc, accrual, g, tenor))
    return out


def _accrual_periods(
    ctx: IssuerContext, sc: Scenario, accrual: list[Row], g: ParsedField, tenor: ParsedField
) -> CheckResult:
    name = f"{WHERE}{sc.case}區間配息的期別"
    check = kit.doc_check(ctx, PERIODS_RID, f"情境{sc.number}_accrual_periods", name, g, tenor)
    if (problem := check.blocked) is not None:
        return problem
    first, last = g.value + 1, tenor.value
    ev = _ev(x for r in sc.rows for x in r.lines) + _ev(x for s in sc.no_accrual for x in s.lines)
    if sc.number == 1:
        expected, ok = str(first), len(accrual) == 1 and (accrual[0].first, accrual[0].last) == (first, first)
        message = "情境分析一在第 g + 1 期提前到期：區間配息列只有「第g+1個計息期間」"
    elif sc.number == 2:
        expected, ok = f"{first}～{last}", len(accrual) == 1 and (accrual[0].first, accrual[0].last) == (first, last)
        message = "固定配息列之後須是一行區間配息「第g+1個至第T個計息期間 … × (T−g)」，T = 天期"
    else:
        none = "、".join(f"{s.first}～{s.last}" for s in sc.no_accrual) or None
        return check.compare(
            f"{first}～{last} 皆無累積配息",
            f"{none} 皆無累積配息" if not accrual else f"區間配息列 {_span(accrual)}",
            ok=not accrual
            and len(sc.no_accrual) == 1
            and (sc.no_accrual[0].first, sc.no_accrual[0].last) == (first, last),
            evidence=ev,
            fail_message="情境分析三沒有區間配息列，須寫「第g+1個至第T個計息期間皆無累積配息」，T = 天期",
        )
    return check.compare(
        expected,
        _span(accrual),
        ok=ok and all(_times_ok(r) for r in accrual) and sc.rows[-1] is accrual[-1],
        evidence=ev,
        fail_message=message + "；「× c」的 c 須等於期數",
    )


def _row_issues(row: Row, annual: Decimal) -> list[str]:
    """配息算式驗算：A = D × 年利率 ÷ 12（× n/Nt）（× c），四捨五入（half-up）到小數點以下 2 位；年利率 ÷ 12 不先進位（2 份
    樣本都是這樣算：月配息率寫到 4 位，用寫出的月配息率會差 0.01）。"""
    times = row.times or 1
    if row.fixed:
        expected = (row.denomination * annual / 1200 * times).quantize(Q2, ROUND_HALF_UP)
        if expected == row.amount:
            return []
        shown = f" × {times}" if row.times else ""
        return [
            f"固定配息 {row.amount} 應為 {row.denomination} × {annual}% ÷ 12{shown} = {expected}（四捨五入到小數點以下 2 位）"
        ]
    assert row.n is not None and row.total_days is not None
    if row.total_days == 0:
        return [f"區間配息 {row.amount} 的算式 n/Nt 的 Nt 是 0，算不出"]
    expected = (row.denomination * annual / 1200 * row.n / row.total_days * times).quantize(Q2, ROUND_HALF_UP)
    if expected == row.amount:
        return []
    shown = f" × {times}" if row.times else ""
    return [
        f"區間配息 {row.amount} 應為 {row.denomination} × {annual}% ÷ 12 × ({row.n} ÷ {row.total_days}){shown} = {expected}"
        "（四捨五入到小數點以下 2 位）"
    ]


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境驗算（核對規則 §3.6）：期初投資金額 = 面額 × 發行價格；每個情境的配息算式（`_row_issues`）；情境一的提前到期給付
    金額 = 面額；情境一、二的損益各項 = 面額、各配息算式的金額、−期初投資金額，結果 = 各項加總（差 ≤ 0.01，同 HSBC FCN）。
    情境三（實物交割）的損益不重算。面額與月配息率由共用情境規則核對。"""
    f = ctx.ts.f
    scs, annual, denom, issue = f("scenario_coupons"), f("coupon_pa_pct"), f("denomination"), f("issue_price_pct")
    whole = kit.doc_check(ctx, CALC_RID, "scenario_coupons", f"{WHERE}情境試算", scs, annual, denom, issue)
    if (problem := whole.blocked) is not None:
        return [problem]
    value: Scenarios = scs.value
    notional = (denom.value * issue.value / 100).quantize(Q2, ROUND_HALF_UP)
    out = [_initial(ctx, value, notional, denom.value, issue.value)]
    for sc in value.cases:
        field, name = f"情境{sc.number}_coupons", f"{WHERE}{sc.case}配息算式"
        if sc.problem:
            out.append(_unreadable(ctx, CALC_RID, field, name, sc))
            continue
        check = kit.doc_check(ctx, CALC_RID, field, name)
        ev = _ev(x for r in sc.rows for x in r.lines)
        issues = [x for r in sc.rows for x in _row_issues(r, annual.value)]
        if any(not r.fixed and r.total_days == 0 for r in sc.rows):
            out.append(
                check.result(S.REVIEW_REQUIRED, reason="document_inconsistent", message="；".join(issues), evidence=ev)
            )
        else:
            out.append(
                check.compare(
                    None,
                    None,
                    ok=not issues,
                    evidence=ev,
                    tolerance="依文件寫的 n、Nt 驗算；年利率 ÷ 12 不先進位，四捨五入（half-up）到小數點以下 2 位",
                    fail_message="；".join(issues),
                )
            )
        if sc.number == 1:
            out.append(_principal(ctx, sc, denom.value))
        if not sc.worst:
            out.append(_profit(ctx, sc, denom.value, notional))
    return out


def _initial(ctx: IssuerContext, value: Scenarios, notional: Decimal, denom: Decimal, issue: Decimal) -> CheckResult:
    check = kit.doc_check(ctx, CALC_RID, "initial_investment", f"{WHERE}情境假設期初投資金額")
    if not value.initial:
        return check.result(
            S.REVIEW_REQUIRED,
            reason="scenario_formula_unknown",
            message="找不到「每單位期初投資金額 = 金額 (= 面額 × 發行價格)」",
            evidence=_ev(value.assumption_lines[:2]),
        )
    bad = [x for x in value.initial if (x[0], x[1], x[2]) != (notional, denom, issue)]
    return check.compare(
        notional,
        ", ".join(str(x[0]) for x in value.initial),
        ok=not bad,
        evidence=_ev(x for item in value.initial for x in item[3]),
        message=f"面額 {denom} × 發行價格 {issue}%",
    )


def _principal(ctx: IssuerContext, sc: Scenario, denom: Decimal) -> CheckResult:
    check = kit.doc_check(ctx, CALC_RID, "情境1_principal", f"{WHERE}{sc.case}自動提前到期給付金額")
    if not sc.principals:
        return check.result(
            S.REVIEW_REQUIRED,
            reason="scenario_formula_unknown",
            message="找不到「自動提前到期給付金額為每單位面額 × 100% = 面額 × 100% = 金額」",
            evidence=_ev(sc.lines[:2]),
        )
    return check.compare(
        denom,
        ", ".join(str(a) for _, a, _ in sc.principals),
        ok=all(d == denom and a == denom for d, a, _ in sc.principals),
        evidence=_ev(x for *_, lines in sc.principals for x in lines),
        message="每單位面額 × 100%",
    )


def _profit(ctx: IssuerContext, sc: Scenario, denom: Decimal, notional: Decimal) -> CheckResult:
    check = kit.doc_check(ctx, CALC_RID, f"情境{sc.number}_profit", f"{WHERE}{sc.case}損益金額")
    if len(sc.profits) != 1:
        return check.result(
            S.REVIEW_REQUIRED,
            reason="scenario_formula_unknown",
            message="找不到或有多處損益算式（面額 + 各期配息 − 期初投資金額 = 損益）",
            evidence=_ev(sc.lines[:2]),
        )
    p = sc.profits[0]
    expected_terms = (denom, *(r.amount for r in sc.rows), -notional)
    expected = sum(expected_terms, Decimal(0))
    return check.compare(
        expected,
        p.total,
        ok=p.terms == expected_terms and abs(p.total - expected) <= PROFIT_TOLERANCE,
        evidence=_ev(p.lines),
        tolerance=f"損益總額與各項加總相差 ≤ {PROFIT_TOLERANCE}；各項金額須完全相等",
        message="面額 + " + " + ".join(str(r.amount) for r in sc.rows) + f" − {notional}",
        fail_message="（各項須依序為面額、各配息算式的金額、期初投資金額）",
    )


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """HSBC FCN 的說明書內部規則（不含 FCN 情境重算），加上 DACN 專屬規則。"""
    return [
        *hsbc.price_headers(ctx),
        *hsbc.schedules(ctx),
        *hsbc.document_info(ctx),
        dacn.template_variant(ctx, SAMPLED),
        dacn.guaranteed_periods(
            ctx, "第一章第 11 條(1)", source="配息公式「第1個（第1至g個）計息期間」固定配息率", field=GUARANTEED
        ),
        accrual_range(ctx),
        accrual_rate(ctx),
        *coupon_barrier(ctx),
        template_residue(ctx),
        *scenario_periods(ctx),
        *scenario_calculations(ctx),
    ]

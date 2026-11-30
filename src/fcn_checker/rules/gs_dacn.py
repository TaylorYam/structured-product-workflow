"""GS DACN 專屬規則（docs/checker/rules/gs-dacn-check-rules.md，workflow #601）：沒有樣本的型態、第 15 項應計執行價格欄（表頭 %
與每檔價格）、保證期數 = Non-Call、四處 g 相同、第 17 項情境配息表的期別與驗算（用文件寫的 n/N，同 #575 的決定）；其他說明書
內部規則照 GS FCN（rules/gs.py）。

配息門檻 %（`field.coupon_barrier_pct`）、情境假設與配息表的年利率（`scenario.params`；情境 3 的平均年化報酬率不交）、審查
標準（名稱樣板 `product_names.DACN`）與回填是各上手共用的規則。抓不到、歧義或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from decimal import ROUND_HALF_UP, Decimal

from ..parsers.gs_dacn import Row, ScenarioTable
from ..schema import CheckResult, Evidence, Line, ParsedField
from ..schema import CheckStatus as S
from . import dacn, gs, kit
from .kit import Check, IssuerContext

ISSUER = gs.ISSUER
REFERENCE_FIELDS = gs.REFERENCE_FIELDS
NOT_COVERED = [
    *(x for x in gs.NOT_COVERED if x["rule_id"] not in ("doc.scenario_calculations", "doc.template_variants")),
    {
        "rule_id": "doc.accrual_calculations",
        "description": "區間累計配息的 n、N、應計日與各期實際配息金額不核對（只核對第 9 項 (1)、第 14 項的固定寫法、配息率、"
        "應計執行價格與保證期數；ADR 0030）",
    },
    {
        "rule_id": "doc.scenario_calculations",
        "description": "第 17 項情境假設的天數 n、N 本身不核對（只拿來驗算配息表的固定列、區間累計列與配息總額，同 #575）；"
        "情境 3、4 的平均年化報酬率、總報酬率、股數與畸零金額不核對；其他照 GS FCN",
    },
    {
        "rule_id": "doc.template_variants",
        "description": "依規則推得、待樣本驗證（轉人工覆核）：美元以外的幣別、單一標的、KO 非記憶式、KI 每日觀察；KO 每期觀察、"
        "KI 每期觀察（MKI）、Non-Call = 天期在 GS 的不支援樣態清單；寫法和現行版不同的範本不支援（不看交易日早晚）",
    },
]
SAMPLED = dacn.Sampled(
    "GS DACN 樣本只有美元計價、多標的、KO 每日觀察＋記憶式、KI 無或到期觀察",
    (
        dacn.currency(("USD",)),
        dacn.baskets,
        dacn.ko("ko_observation"),
        dacn.ki(("none", "AM")),
    ),
)
BARRIER = dacn.BarrierColumn(
    "doc.accrual_strike",
    "第 15 項價格表",
    "應計執行價格",
    "第 14 項「應計執行價格」定義",
    "初始參考價格",
    "underlying_table",
)
GUARANTEED = "coupon_guaranteed_periods"
PERIODS_RID = "doc.coupon_periods"
CALC_RID = "doc.scenario_calculations"
CENT = Decimal("0.01")


def _ev(lines: Iterable[Line]) -> list[Evidence]:
    return [Evidence.of(x) for x in lines]


def _row_lines(rows: Iterable[Row]) -> list[Line]:
    return [x for r in rows for x in r.lines]


def guaranteed_places(ctx: IssuerContext) -> list[CheckResult]:
    """第 9 項 (1)(b)、第 14 項 (a)、(b) 的 g = 第 9 項 (1)(a)（核對規則 §3.5，每處一筆）。"""
    g = ctx.ts.f(GUARANTEED)
    out = []
    for place in ctx.ts.f("guaranteed_places").value:
        check = kit.doc_check(ctx, PERIODS_RID, f"{place.where} g", f"{place.where}的保證期數 g", g, place.value)
        if (problem := check.blocked) is not None:
            out.append(problem)
            continue
        out.append(check.compare(g.value, place.value.value, fail_message="須等於第一章第 9 項 (1)(a)「就t <= g」的 g"))
    return out


def _tables(ctx: IssuerContext) -> list[ScenarioTable]:
    return list(ctx.ts.f("scenario_tables").value)


def _unreadable(ctx: IssuerContext, rid: str, field: str, name: str, table: ScenarioTable) -> CheckResult:
    pf = (
        ParsedField.invalid(field, list(table.lines), table.problem)
        if table.lines
        else ParsedField.missing(field, table.problem)
    )
    return kit.doc_check(ctx, rid, field, name, pf).blocked


def scenario_periods(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息表的期別（核對規則 §3.5）：固定列 = 1～g（`doc.scenario_guaranteed_periods`）；區間累計列接著固定列、連續，
    情境 2 最後一列 = 文字寫的出場期 m，情境 3、4 最後一列 = 天期（`doc.coupon_periods`）。情境 1 只有固定列。"""
    f = ctx.ts.f
    g, tenor = f(GUARANTEED), f("tenor_months")
    out = []
    for t in _tables(ctx):
        sc = f"情境{t.scenario}"
        fixed_field, fixed_name = f"{sc}_guaranteed_periods", f"第一章第 17 項{sc}配息表固定列的期數"
        if t.problem:
            out.append(_unreadable(ctx, "doc.scenario_guaranteed_periods", fixed_field, fixed_name, t))
            continue
        ev = _ev(_row_lines(t.rows))
        fixed = [r for r in t.rows if r.fixed]
        check = kit.doc_check(ctx, "doc.scenario_guaranteed_periods", fixed_field, fixed_name, g)
        if (problem := check.blocked) is None:
            shape = len(fixed) == 1 and t.rows[0].fixed and fixed[0].first == 1
            out.append(
                check.compare(
                    g.value,
                    fixed[0].last if shape else None,
                    ok=shape and fixed[0].last == g.value,
                    evidence=_ev(fixed[0].lines) if fixed else ev,
                    fail_message="第一列須是 N/A 的固定列「1 - g」，g = 第一章第 9 項 (1)(a) 的保證期數",
                )
            )
        else:
            out.append(problem)
        accrual = [r for r in t.rows if not r.fixed]
        if t.scenario == 1:  # 情境 1 在第 g 期出場，只有固定列
            check = kit.doc_check(ctx, PERIODS_RID, "情境1_accrual_periods", "第一章第 17 項情境1區間累計列")
            out.append(
                check.compare(None, _span(accrual), ok=not accrual, evidence=ev, fail_message="情境 1 只有固定列")
            )
            continue
        end_name, end = ("情境 2 文字寫的出場期", _exit(t)) if t.scenario == 2 else ("天期", tenor)
        check = kit.doc_check(ctx, PERIODS_RID, f"{sc}_accrual_periods", f"第一章第 17 項{sc}區間累計列的期別", g, end)
        if (problem := check.blocked) is not None:
            out.append(problem)
            continue
        expected = f"{g.value + 1}～{end.value}"
        actual = _span(accrual)
        out.append(
            check.compare(
                expected,
                actual,
                ok=actual == expected and _contiguous(t.rows),
                evidence=ev,
                fail_message=f"區間累計列須從 g + 1 連續到{end_name}",
            )
        )
    return out


def _exit(t: ScenarioTable) -> ParsedField:
    """情境 2 文字寫的出場期 m（`自動提前出場事件已於觀察期間(m)內`）。"""
    if t.exit_period is None:
        return ParsedField.missing("exit", "情境 2 找不到「自動提前出場事件已於觀察期間(m)內」")
    return ParsedField.present("exit", t.exit_period, [])


def _span(rows: list[Row]) -> str | None:
    return f"{rows[0].first}～{rows[-1].last}" if rows else None


def _contiguous(rows: tuple[Row, ...]) -> bool:
    return all(b.first == a.last + 1 for a, b in zip(rows, rows[1:], strict=False))


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息表驗算（核對規則 §3.7）：固定列 A = D × C% ÷ 12、區間累計列 B = D × C% ÷ 12 × n ÷ N（half-up 到 2 位）、
    總報酬率算式的配息總額 S = 各列 × 期數的加總；每個情境三筆（`情境N_fixed`／`_accrual`／`_total`；情境 1 沒有區間
    累計列）。N 是 0 或讀不到 → 轉人工覆核。"""
    out = []
    for t in _tables(ctx):
        sc = f"情境{t.scenario}"
        if t.problem:
            out.append(_unreadable(ctx, CALC_RID, f"{sc}_fixed", f"第一章第 17 項{sc}配息表", t))
            continue
        legs = [dacn.CouponLeg(r.amount, r.periods) for r in t.rows]
        fixed = [r for r in t.rows if r.fixed]
        accrual = [r for r in t.rows if not r.fixed]
        out.append(_calc(ctx, f"{sc}_fixed", f"{sc}固定列配息", fixed, _fixed_issues))
        if t.scenario != 1:
            out.append(_calc(ctx, f"{sc}_accrual", f"{sc}區間累計列配息", accrual, _accrual_issues))
        check = kit.doc_check(ctx, CALC_RID, f"{sc}_total", f"第一章第 17 項{sc}總配息金額")
        issues = dacn.coupon_total_issues(f"{sc}總配息金額", t.total, legs)
        out.append(_verdict(check, issues, _ev(t.lines)))
    return out


def _fixed_issues(r: Row) -> list[str]:
    expected = (r.denomination * r.rate / 100 / 12).quantize(CENT, ROUND_HALF_UP)
    if expected == r.amount:
        return []
    return [f"固定列 {r.amount} 應為 {r.denomination} × {r.rate}% ÷ 12 = {expected}（四捨五入到小數點以下 2 位）"]


def _accrual_issues(r: Row) -> list[str]:
    # 天數比的分母乘 12（= 年利率 ÷ 12）：只除一次，x.xx5 剛好在進位點時不會因先除 12 而失準
    expected = dacn.accrual_coupon(r.denomination, r.rate, r.n, r.total_days * 12, CENT)
    if expected is None:
        return [f"第 {r.first}～{r.last} 期的 N 是 0，算不出"]
    if expected == r.amount:
        return []
    formula = f"{r.denomination} × {r.rate}% ÷ 12 × ({r.n} ÷ {r.total_days})"
    return [f"區間累計列 {r.amount} 應為 {formula} = {expected}（四捨五入到小數點以下 2 位）"]


def _calc(
    ctx: IssuerContext, field: str, name: str, rows: list[Row], issues: Callable[[Row], list[str]]
) -> CheckResult:
    check = kit.doc_check(ctx, CALC_RID, field, f"第一章第 17 項{name}")
    ev = _ev(_row_lines(rows))
    if not rows:
        return check.result(S.REVIEW_REQUIRED, reason="document_missing", message="配息表沒有這種列", evidence=ev)
    zero = any(r.total_days == 0 for r in rows)
    found = [x for r in rows for x in issues(r)]
    if zero:
        return check.result(S.REVIEW_REQUIRED, reason="document_inconsistent", message="；".join(found), evidence=ev)
    return _verdict(check, found, ev)


def _verdict(check: Check, issues: list[str], evidence: list[Evidence]) -> CheckResult:
    return check.compare(
        None,
        None,
        ok=not issues,
        evidence=evidence,
        tolerance="依文件寫的 n、N 驗算，四捨五入（half-up）到小數點以下 2 位",
        fail_message="；".join(issues),
    )


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """GS FCN 的說明書內部規則，加上 DACN 專屬規則。"""
    return [
        *gs.run_all(ctx),
        dacn.template_variant(ctx, SAMPLED),
        *dacn.barrier_column(ctx, BARRIER),
        dacn.guaranteed_periods(ctx, "第一章第 9 項 (1)(a)", source="「就t <= g」", field=GUARANTEED),
        *guaranteed_places(ctx),
        *scenario_periods(ctx),
        *scenario_calculations(ctx),
    ]

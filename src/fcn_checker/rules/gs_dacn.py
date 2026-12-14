"""GS DACN 專屬規則（docs/checker/rules/gs-dacn-check-rules.md，workflow #601）：沒有樣本的型態、第 15 項應計執行價格欄（表頭 %
與每檔價格）、保證期數 = Non-Call、四處 g 相同、第 17 項情境配息表的期別與驗算（用文件寫的 n/N，同 #575 的決定）；其他說明書
內部規則照 GS FCN（rules/gs.py）。

配息門檻 %（`field.coupon_barrier_pct`）、情境假設與配息表的年利率（`scenario.params`；情境 3 的平均年化報酬率不交）、審查
標準（名稱樣板 `product_names.DACN`）與回填是各上手共用的規則。抓不到、歧義或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import ROUND_HALF_UP

from ..parsers.dacn import CouponRow
from ..parsers.gs_dacn import ScenarioTable
from ..schema import CheckResult, ParsedField
from ..schema import CheckStatus as S
from . import dacn, gs, kit
from .kit import IssuerContext

ISSUER = gs.ISSUER
REFERENCE_FIELDS = gs.REFERENCE_FIELDS
SAMPLED = kit.Sampled(
    item="DACN 型態",
    summary="GS DACN 樣本只有美元計價、多標的、KO 每日觀察＋記憶式、KI 無或到期觀察",
    checks=(
        kit.currency(("USD",)),
        kit.baskets,
        kit.ko("ko_observation"),
        kit.ki(("none", "AM")),
    ),
    not_covered="依規則推得、待樣本驗證（轉人工覆核）：美元以外的幣別、單一標的、KO 非記憶式、KI 每日觀察；KO 每期觀察、"
    "KI 每期觀察（MKI）、Non-Call = 天期在 GS 的不支援樣態清單；寫法和現行版不同的範本不支援（不看交易日早晚）",
)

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
    SAMPLED.entry,
]
BARRIER = dacn.BarrierColumn(
    rid="doc.accrual_strike",
    table="第 15 項價格表",
    column="應計執行價格",
    definition="第 14 項「應計執行價格」定義",
    initial="初始參考價格",
    table_field="underlying_table",
)
PERIODS_RID = dacn.PERIODS_RID
CALC_RID = "doc.scenario_calculations"
TOLERANCE = "依文件寫的 n、N 驗算，四捨五入（half-up）到小數點以下 2 位"


def guaranteed_places(ctx: IssuerContext) -> list[CheckResult]:
    """第 9 項 (1)(b)、第 14 項 (a)、(b) 的 g = 第 9 項 (1)(a)（核對規則 §3.5，每處一筆）。"""
    g = ctx.ts.f(dacn.GUARANTEED)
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


def scenario_periods(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息表的期別（核對規則 §3.5）：固定列 = 1～g（`doc.scenario_guaranteed_periods`）；區間累計列接著固定列、連續，
    情境 2 最後一列 = 文字寫的出場期 m，情境 3、4 最後一列 = 天期（`doc.coupon_periods`）。情境 1 只有固定列。"""
    f = ctx.ts.f
    g, tenor = f(dacn.GUARANTEED), f("tenor_months")
    out = []
    for t in _tables(ctx):
        sc = f"情境{t.scenario}"
        fixed_name = f"第一章第 17 項{sc}配息表固定列的期數"
        if t.problem:
            out.append(
                dacn.unreadable(
                    ctx, dacn.SCENARIO_GUARANTEED_RID, f"{sc}_guaranteed_periods", fixed_name, t.lines, t.problem
                )
            )
            continue
        ev = dacn.row_evidence(t.rows)
        fixed = [r for r in t.rows if r.fixed]
        check = dacn.scenario_guaranteed(ctx, sc, fixed_name, g)
        if (problem := check.blocked) is None:
            lead = dacn.leading_fixed(t.rows)
            out.append(
                check.compare(
                    g.value,
                    lead.last if lead is not None else None,
                    ok=lead is not None and lead.last == g.value,
                    evidence=kit.evidence(fixed[0].lines) if fixed else ev,
                    fail_message="第一列須是 N/A 的固定列「1 - g」，g = 第一章第 9 項 (1)(a) 的保證期數",
                )
            )
        else:
            out.append(problem)
        accrual = [r for r in t.rows if not r.fixed]
        if t.scenario == 1:  # 情境 1 在第 g 期出場，只有固定列
            check = kit.doc_check(ctx, PERIODS_RID, "情境1_accrual_periods", "第一章第 17 項情境1區間累計列")
            out.append(
                check.compare(
                    None, dacn.covered_span(accrual), ok=not accrual, evidence=ev, fail_message="情境 1 只有固定列"
                )
            )
            continue
        end_name, end = ("情境 2 文字寫的出場期", _exit(t)) if t.scenario == 2 else ("天期", tenor)
        check = kit.doc_check(ctx, PERIODS_RID, f"{sc}_accrual_periods", f"第一章第 17 項{sc}區間累計列的期別", g, end)
        if (problem := check.blocked) is not None:
            out.append(problem)
            continue
        first, last = dacn.accrual_span(g.value, end.value)
        expected = f"{first}～{last}"
        actual = dacn.covered_span(accrual)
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


def _contiguous(rows: tuple[CouponRow, ...]) -> bool:
    return all(b.first == a.last + 1 for a, b in zip(rows, rows[1:], strict=False))


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息表驗算（核對規則 §3.7）：固定列 A = D × C% ÷ 12、區間累計列 B = D × C% ÷ 12 × n ÷ N（half-up 到 2 位）、
    總報酬率算式的配息總額 S = 各列 × 期數的加總；每個情境三筆（`情境N_fixed`／`_accrual`／`_total`；情境 1 沒有區間
    累計列）。N 是 0 或讀不到 → 轉人工覆核。"""
    out = []
    for t in _tables(ctx):
        sc = f"情境{t.scenario}"
        if t.problem:
            out.append(dacn.unreadable(ctx, CALC_RID, f"{sc}_fixed", f"第一章第 17 項{sc}配息表", t.lines, t.problem))
            continue
        legs = [dacn.CouponLeg(r.amount, r.periods) for r in t.rows]
        fixed = [r for r in t.rows if r.fixed]
        accrual = [r for r in t.rows if not r.fixed]
        out.append(_calc(ctx, f"{sc}_fixed", f"{sc}固定列配息", fixed, _fixed_issues))
        if t.scenario != 1:
            out.append(_calc(ctx, f"{sc}_accrual", f"{sc}區間累計列配息", accrual, _accrual_issues))
        check = kit.doc_check(ctx, CALC_RID, f"{sc}_total", f"第一章第 17 項{sc}總配息金額")
        issues = dacn.coupon_total_issues(f"{sc}總配息金額", t.total, legs)
        out.append(dacn.verdict(check, issues, kit.evidence(t.lines), TOLERANCE))
    return out


def _fixed_issues(r: CouponRow) -> list[str]:
    expected = (r.denomination * r.rate / 1200).quantize(kit.Q2, ROUND_HALF_UP)
    if expected == r.amount:
        return []
    return [f"固定列 {r.amount} 應為 {r.denomination} × {r.rate}% ÷ 12 = {expected}（四捨五入到小數點以下 2 位）"]


def _accrual_issues(r: CouponRow) -> list[str]:
    assert r.days is not None and r.total_days is not None
    return dacn.accrual_coupon_issues(
        "區間累計列", r.amount, r.denomination, r.rate, r.days, r.total_days, kit.Q2, per_year=12
    )


def _calc(
    ctx: IssuerContext, field: str, name: str, rows: list[CouponRow], issues: Callable[[CouponRow], list[str]]
) -> CheckResult:
    check = kit.doc_check(ctx, CALC_RID, field, f"第一章第 17 項{name}")
    ev = dacn.row_evidence(rows)
    if not rows:
        return check.result(S.REVIEW_REQUIRED, reason="document_missing", message="配息表沒有這種列", evidence=ev)
    found = [x for r in rows for x in issues(r)]
    return dacn.verdict(check, found, ev, TOLERANCE, incalculable=any(r.total_days == 0 for r in rows))


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """GS FCN 的說明書內部規則，加上 DACN 專屬規則。"""
    return [
        *gs.run_all(ctx),
        kit.template_variant(ctx, SAMPLED),
        *dacn.barrier_column(ctx, BARRIER),
        dacn.guaranteed_periods(ctx, "第一章第 9 項 (1)(a)", source="「就t <= g」"),
        *guaranteed_places(ctx),
        *scenario_periods(ctx),
        *scenario_calculations(ctx),
    ]

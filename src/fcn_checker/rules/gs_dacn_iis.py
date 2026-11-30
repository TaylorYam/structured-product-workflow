"""GS DACN 投資人須知專屬規則（docs/checker/rules/gs-dacn-check-rules.md §3.8，workflow #601）：GS FCN 投資人須知規則
（rules/gs_iis.py），加上二. 2. `(a)就t <= g` 的 g = 說明書保證期數（`dacn.iis_guaranteed_periods`）、`(b)就t > g` 的 g 和 (a)
相同、價格表應計執行價格欄（表頭 % = 說明書配息門檻 %、每檔價格 = 說明書同一檔，依代號配對）。
"""

from __future__ import annotations

from ..parsers.dacn import FIELD as BARRIER_FIELD
from ..schema import CheckResult, Item
from ..schema import CheckStatus as S
from . import dacn, gs_iis
from .iis import NO_TERM_SHEET, IisIssuerContext, ts_unavailable
from .kit import Check

STRIKE_RID = "iis.accrual_strike"


def coupon_periods(ctx: IisIssuerContext) -> CheckResult:
    """二. 2. `(b)就t > g` 的 g = `(a)就t <= g` 的 g。"""
    a, b = ctx.sheet.f("guaranteed_periods"), ctx.sheet.f("accrual_from_periods")
    check = Check("iis.coupon_periods", "accrual_from_periods", Item.expected("二. 2. (b) 的 g"), ctx.document).needs(
        a, b
    )
    if (problem := check.blocked) is not None:
        return problem
    return check.compare(a.value, b.value, message="須等於二. 2. (a)「就t <= g」的 g")


def accrual_strike(ctx: IisIssuerContext) -> list[CheckResult]:
    """價格表應計執行價格欄：表頭 % = 說明書配息門檻 %；每檔價格 = 說明書價格表同一代號的應計執行價格。"""
    name = "價格表應計執行價格 %"
    pct, rows = ctx.sheet.f(BARRIER_FIELD), ctx.sheet.f("underlying_prices")
    ts = ctx.term_sheet
    head = Check(STRIKE_RID, "accrual_strike_head", Item.term_sheet(name), ctx.document).needs(pct)
    if (problem := head.blocked) is not None:
        return [problem]
    ts_pct = ts.f(BARRIER_FIELD) if ts is not None else None
    if ts_pct is None or not ts_pct.ok:
        why = NO_TERM_SHEET if ts_pct is None else "同商品說明書讀不到配息門檻，無法比對"
        return [ts_unavailable(STRIKE_RID, "accrual_strike_head", name, why, pct.value, document=ctx.document)]
    out = [head.compare(ts_pct.value, pct.value, message="須等於說明書第 14 項應計執行價格 %")]
    whole = Check(STRIKE_RID, "accrual_strike_prices", Item.term_sheet("價格表應計執行價格"), ctx.document).needs(rows)
    if (problem := whole.blocked) is not None:
        return [*out, problem]
    ts_rows = ts.f("underlying_prices")
    if not ts_rows.ok:
        why = "同商品說明書讀不到價格表，無法比對"
        return [
            *out,
            ts_unavailable(STRIKE_RID, "accrual_strike_prices", "價格表應計執行價格", why, None, document=ctx.document),
        ]
    by_code = {r.ticker: r for r in ts_rows.value}
    for i, row in enumerate(rows.value, start=1):
        label = row.ticker or f"第 {i} 檔標的"
        cell = Check(STRIKE_RID, f"{label} 應計執行價格", Item.term_sheet(f"UL_{i} 應計執行價格"), ctx.document)
        mine, theirs = row.prices.get("barrier"), by_code.get(row.ticker)
        if mine is None or theirs is None or "barrier" not in theirs.prices:
            missing = "價格表這一列讀不到應計執行價格" if mine is None else "說明書價格表找不到同一代號的應計執行價格"
            out.append(
                cell.result(S.REVIEW_REQUIRED, reason="document_missing", message=missing, evidence=list(row.evidence))
            )
            continue
        out.append(
            cell.compare(
                theirs.prices["barrier"],
                mine,
                evidence=[*row.evidence, *theirs.evidence],
                message="須等於說明書價格表同一代號的應計執行價格",
            )
        )
    return out


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [*gs_iis.run_all(ctx), dacn.iis_guaranteed_periods(ctx), coupon_periods(ctx), *accrual_strike(ctx)]

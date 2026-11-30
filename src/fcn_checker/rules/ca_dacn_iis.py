"""CA DACN 投資人須知專屬規則（docs/checker/rules/ca-dacn-check-rules.md §3.8）：有無 KI、贖回 % 同 CA FCN 投資人須知
（rules/ca_iis.py）；收益分配事項 (a)「固定配息金額：於配息期(g)」的保證期數 = 同商品說明書（`dacn.iis_guaranteed_periods`）、
「區間累積配息金額：於配息期(a~N)」的期別 = 同商品說明書第 9 項 (a)（`iis.coupon_periods`）。名稱（= 說明書）、月配息率、
換算年利率（= 參考條件表年利率）、幣別、標的、日期、機構、費率等是各上手共用的投資人須知規則；投資人須知沒有價格與 %，
配息門檻只核說明書。
"""

from __future__ import annotations

from ..investor_sheet import read_iis
from ..schema import CheckResult, Item
from . import ca_iis, dacn
from .iis import NO_TERM_SHEET, IisIssuerContext, ts_unavailable
from .kit import Check


def _span(value: tuple[int, int]) -> str:
    return f"{value[0]}~{value[1]}"


def coupon_periods(ctx: IisIssuerContext) -> CheckResult:
    """收益分配事項 (a) 的區間累積期別 a~N = 同商品說明書第 9 項 (a)（`~`、`-` 都接受）。"""
    rid, field, name = "iis.coupon_periods", "accrual_periods", "區間累積配息期別"
    pf = read_iis(ctx.sheet, field)
    check = Check(rid, field, Item.term_sheet(name), ctx.document).needs(pf)
    if (problem := check.blocked) is not None:
        return problem
    ts = ctx.term_sheet.f(field) if ctx.term_sheet is not None else None
    if ts is None or not ts.ok:
        why = NO_TERM_SHEET if ts is None else f"同商品說明書讀不到「{name}」，無法比對"
        return ts_unavailable(rid, field, name, why, _span(pf.value), document=ctx.document)
    return check.compare(
        _span(ts.value),
        _span(pf.value),
        message="須等於同商品說明書第 9 項 (a)「區間累積配息金額：於配息期(a~N)」的期別",
    )


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [*ca_iis.run_all(ctx), dacn.iis_guaranteed_periods(ctx), coupon_periods(ctx)]

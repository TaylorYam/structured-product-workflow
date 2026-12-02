"""JPM DACN 投資人須知專屬規則（docs/checker/rules/jpm-dacn-check-rules.md §3.7，workflow #643）：JPM FCN 投資人須知規則
（rules/jpm_iis.py），加上收益分配事項 `第1個（第1~g個）配息金額` 的 g = 說明書保證期數（`dacn.iis_guaranteed_periods`）、
`第a~T個配息金額` 的期別 = 說明書第 8 項的期別。配息門檻 % 由共用規則和參考條件表比。
"""

from __future__ import annotations

from ..investor_sheet import read_iis
from ..schema import CheckResult, Item
from . import dacn, jpm_iis
from .iis import NO_TERM_SHEET, IisIssuerContext, ts_unavailable
from .kit import Check


def accrual_range(ctx: IisIssuerContext) -> CheckResult:
    """收益分配事項區間配息的期別 = 同商品說明書第 8 項。"""
    rid, field, name = "iis.coupon_periods", "accrual_periods", "收益分配事項區間配息期別"
    pf = read_iis(ctx.sheet, field)
    check = Check(rid, field, Item.term_sheet(name), ctx.document).needs(pf)
    if (problem := check.blocked) is not None:
        return problem
    ts = ctx.term_sheet.f("accrual_range") if ctx.term_sheet is not None else None
    shown = "{}～{}".format(*pf.value)
    if ts is None or not ts.ok:
        why = NO_TERM_SHEET if ts is None else f"同商品說明書讀不到「{name}」，無法比對"
        return ts_unavailable(rid, field, name, why, shown, document=ctx.document)
    return check.compare("{}～{}".format(*ts.value), shown, message="須等於同商品說明書第 8 項的區間配息期別")


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [*jpm_iis.run_all(ctx), dacn.iis_guaranteed_periods(ctx), accrual_range(ctx)]

"""JPM DACN 投資人須知專屬規則（docs/checker/rules/jpm-dacn-check-rules.md §3.7，workflow #643）：JPM FCN 投資人須知規則
（rules/jpm_iis.py），加上收益分配事項 `第1個（第1~g個）配息金額` 的 g = 說明書保證期數（`dacn.iis_guaranteed_periods`）、
`第a~T個配息金額` 的期別 = 說明書第 8 項的期別。配息門檻 % 由共用規則和參考條件表比。
"""

from __future__ import annotations

from ..schema import CheckResult
from . import dacn, jpm_iis
from .iis import IisIssuerContext, vs_term_sheet


def accrual_range(ctx: IisIssuerContext) -> CheckResult:
    """收益分配事項區間配息的期別 = 同商品說明書第 8 項。"""
    return vs_term_sheet(
        ctx,
        "iis.coupon_periods",
        "accrual_periods",
        "收益分配事項區間配息期別",
        source="accrual_range",
        show=lambda v: "{}～{}".format(*v),
        message="須等於同商品說明書第 8 項的區間配息期別",
    )


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [*jpm_iis.run_all(ctx), dacn.iis_guaranteed_periods(ctx), accrual_range(ctx)]

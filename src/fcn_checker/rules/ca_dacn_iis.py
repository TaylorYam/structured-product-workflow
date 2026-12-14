"""CA DACN 投資人須知專屬規則（docs/checker/rules/ca-dacn-check-rules.md §3.8）：有無 KI、贖回 % 同 CA FCN 投資人須知
（rules/ca_iis.py）；收益分配事項 (a)「固定配息金額：於配息期(g)」的保證期數 = 同商品說明書（`dacn.iis_guaranteed_periods`）、
「區間累積配息金額：於配息期(a~N)」的期別 = 同商品說明書第 9 項 (a)（`iis.coupon_periods`）。名稱（= 說明書）、月配息率、
換算年利率（= 參考條件表年利率）、幣別、標的、日期、機構、費率等是各上手共用的投資人須知規則；投資人須知沒有價格與 %，
配息門檻只核說明書。
"""

from __future__ import annotations

from ..schema import CheckResult
from . import ca_iis, dacn
from .ca_dacn import span
from .iis import IisIssuerContext, vs_term_sheet


def coupon_periods(ctx: IisIssuerContext) -> CheckResult:
    """收益分配事項 (a) 的區間累積期別 a~N = 同商品說明書第 9 項 (a)（`~`、`-` 都接受）。"""
    return vs_term_sheet(
        ctx,
        "iis.coupon_periods",
        "accrual_periods",
        "區間累積配息期別",
        show=span,
        message="須等於同商品說明書第 9 項 (a)「區間累積配息金額：於配息期(a~N)」的期別",
    )


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [*ca_iis.run_all(ctx), dacn.iis_guaranteed_periods(ctx), coupon_periods(ctx)]

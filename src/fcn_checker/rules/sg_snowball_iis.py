"""SG Snowball 投資人須知專屬規則（docs/checker/rules/sg-snowball-check-rules.md §3.8）：自動提前出場配息率（紅利）、到期贖回 %
= 同商品說明書第 8 項；有無自動提前出場照 SG FCN（rules/sg_iis.py）。紅利 = 參考條件表 `Coupon p.a. (%)`
（`field.coupon_pa_pct`）與其他檢查點是各上手共用的投資人須知規則（workflow #667）。
"""

from __future__ import annotations

from ..schema import CheckResult
from . import sg_iis
from .iis import IisIssuerContext
from .sg_dacn_iis import vs_term_sheet


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [
        vs_term_sheet(ctx, "doc.bonus", "coupon_pa_pct", "收益分配事項自動提前出場配息率 %"),
        vs_term_sheet(ctx, "doc.redemption_pct", "maturity_redemption_pct", "收益分配事項到期贖回 %"),
        sg_iis.has_autocall(ctx),
    ]

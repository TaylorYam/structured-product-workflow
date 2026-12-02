"""CA Snowball 投資人須知專屬規則（docs/checker/rules/ca-snowball-check-rules.md §3.6）：有無 KI（同 CA FCN）、到期紅利、
沒有配息、出場公式。只用投資人須知與同商品 Snowball 說明書的讀出結果，不碰參考條件表；其他檢查點是各上手共用的投資人
須知規則。
"""

from __future__ import annotations

from ..schema import CheckResult, Item
from . import super_bull
from .ca_iis import has_ki
from .iis import IisIssuerContext
from .kit import Check


def maturity_bonus(ctx: IisIssuerContext) -> CheckResult:
    """二、2.(b)(i)「面額x (100%+x%)」的 x = 同商品說明書第 9 項 (b)(i) 的到期紅利（比數值）。"""
    return super_bull.iis_exit_bonus(
        ctx,
        "須等於說明書第 9 項 (b)(i) 的到期紅利",
        rid="iis.maturity_bonus",
        name="到期紅利",
        field="maturity_bonus_pct",
        ts_field="maturity_bonus_pct",
    )


def no_coupon(ctx: IisIssuerContext) -> list[CheckResult]:
    """二、1.(15)「配息日：本商品持有期間無配息金額。」與二、2. 開頭的主要給付項目（沒有配息）：找不到 → 轉人工覆核。"""
    return [
        Check("iis.no_coupon", field, Item.expected(name), ctx.document)
        .needs(ctx.sheet.f(field))
        .compare(None, None, ok=True, message="本商品持有期間無配息金額")
        for field, name in (("no_coupon_summary", "二、1.(15) 配息日"), ("no_coupon_payments", "二、2. 收益分配事項"))
    ]


def ko_redemption(ctx: IisIssuerContext) -> CheckResult:
    """二、2.(a) 自動提前出場贖回金額：固定寫法（同說明書第 9 項），找不到 → 不一致。"""
    return super_bull.fixed(
        "iis.redemption_formula",
        "ko_redemption_formula",
        "二、2.(a) 自動提前出場贖回金額",
        ctx.sheet.f("ko_redemption_formula"),
        ctx.document,
    )


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [has_ki(ctx), maturity_bonus(ctx), *no_coupon(ctx), ko_redemption(ctx)]

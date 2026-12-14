"""MS 投資人須知專屬規則（docs/checker/rules/iis-check-rules.md §3 D36、D37）：開始受理贖回日期 = 說明書、商品種類依標的數。

只用投資人須知讀出結果與同商品 MS 說明書的讀出結果（可讀 MS parser 的專屬欄位），不碰參考條件表；
其他檢查點都是各上手共用的投資人須知規則（rules/iis.py、review_standard.iis_review_standard_rules）。
"""

from __future__ import annotations

from ..investor_sheet import read_iis
from ..schema import CheckResult, Item
from ..text import squash
from .iis import IisIssuerContext, vs_term_sheet
from .kit import Check
from .ms import product_type_for


def redemption_start(ctx: IisIssuerContext) -> CheckResult:
    """開始受理贖回日期 = 同商品說明書第四章開始受理贖回日期（說明書另由共用規則核對 = 發行日的次一臺北營業日，
    rules/redemption.py）。"""
    return vs_term_sheet(ctx, "iis.redemption_start", "redemption_start", "開始受理贖回日期")


def product_type(ctx: IisIssuerContext) -> CheckResult:
    """商品種類依投資人須知的標的數：寫法與 MS 說明書封面 6 同一套（rules/ms.py `product_type_for`）。"""
    pf, names = read_iis(ctx.sheet, "product_type"), read_iis(ctx.sheet, "underlying_names")
    return (
        Check("iis.product_type", "product_type", Item.expected("商品種類"), ctx.document)
        .needs(pf, names)
        .compare(
            product_type_for(len(names.value)) if names.ok else None,
            squash(pf.value) if pf.ok else None,
            fail_message="商品種類依連結標的資產的檔數：1 檔與 2 檔以上寫法不同",
        )
    )


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [redemption_start(ctx), product_type(ctx)]

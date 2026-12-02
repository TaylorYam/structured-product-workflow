"""HSBC DACN 投資人須知專屬規則（docs/checker/rules/hsbc-dacn-check-rules.md §3.8，workflow #644）：收益分配事項
`第1個（第1至g個）計息期間支付固定配息` 的 g = 說明書保證期數（`dacn.iis_guaranteed_periods`）。其他檢查點同 HSBC FCN 投資人
須知（各上手共用的投資人須知規則）；配息門檻 % 由共用規則和參考條件表比。
"""

from __future__ import annotations

from ..schema import CheckResult
from . import dacn
from .iis import IisIssuerContext


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [dacn.iis_guaranteed_periods(ctx)]

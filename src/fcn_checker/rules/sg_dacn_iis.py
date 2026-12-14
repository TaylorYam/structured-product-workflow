"""SG DACN 投資人須知專屬規則（docs/checker/rules/sg-dacn-check-rules.md §3.9）：年配息率、保證期數與計息範圍 = 同商品說明書
第 8 項；有無自動提前出場與 D 型觀察起日照 SG FCN（rules/sg_iis.py）。年配息率 = 參考條件表年利率（`field.coupon_pa_pct`）、
配息率 = 年利率 ÷ 12（`iis.monthly_coupon`）是共用規則。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..schema import CheckResult
from . import dacn, iis, sg_iis
from .iis import IisIssuerContext


def vs_article8(
    ctx: IisIssuerContext,
    rid: str,
    field: str,
    name: str,
    show: Callable[[Any], Any] = lambda v: v,
    *,
    source: str | None = None,
) -> CheckResult:
    """投資人須知欄位 `field` = 同商品說明書第 8 項的欄位 `source`（預設同名；`show` 轉成顯示值；SG BEN、Snowball 投資人須知
    也用）。"""
    return iis.vs_term_sheet(ctx, rid, field, name, source=source, show=show, message="須等於說明書第 8 項")


def _ranges(value: Any) -> str:
    """計息範圍（配息公式第二行、n(i)、N(i)）的顯示值；出處名稱不比。"""
    return "、".join(f"{a}-{b}" for _, a, b in value)


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [
        vs_article8(ctx, "iis.coupon_pa_term_sheet", "coupon_pa_pct", "年配息率 %"),
        vs_article8(ctx, "iis.guaranteed_periods", dacn.IIS_GUARANTEED, "配息公式保證期數", source=dacn.GUARANTEED),
        vs_article8(ctx, "iis.guaranteed_periods", "accrual_ranges", "區間累積配息期別範圍", _ranges),
        *sg_iis.run_all(ctx),
    ]

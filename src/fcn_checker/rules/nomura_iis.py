"""Nomura 投資人須知專屬規則（docs/checker/rules/iis-check-rules.md §3 B12、B16、D34、D36 的 Nomura 欄）：每期配息率、D 型 KO 起日、
標的英文名稱、開始／後續受理贖回日期文字都要等於同商品說明書。

只用投資人須知讀出結果與同商品 Nomura 說明書的讀出結果，不碰參考條件表（每期配息率 = 年利率 ÷ 12 是共用規則
`rules/iis.py`）；其他檢查點都是各上手共用的投資人須知規則。
"""

from __future__ import annotations

from typing import Any

from ..investor_sheet import read_iis
from ..schema import CheckResult
from ..text import squash
from .iis import IisIssuerContext, vs_term_sheet


def as_is(value: Any) -> Any:
    """說明書讀出的值照用（`vs_term_sheet` 的 `expect`）：讀到但值是 None 也算讀不到，轉人工覆核。"""
    return value


def coupon(ctx: IisIssuerContext) -> CheckResult:
    """收益分配事項每期配息率 = 說明書第 7 項（B16；= 年利率 ÷ 12 另由共用規則核對）。"""
    return vs_term_sheet(
        ctx,
        "iis.coupon_per_period",
        "coupon_per_period_pct",
        "每期配息率 %",
        source="coupon_period_pct",
        expect=as_is,
    )


def ko_start(ctx: IisIssuerContext) -> list[CheckResult]:
    """D 型「自動提前出場決定日」：自…起（含）的起日 = 說明書第 7 項 KO 起日（D34）；P 型只寫參照，不核對。"""
    obs = read_iis(ctx.sheet, "ko_observation")
    if not (obs.ok and obs.value == "D"):
        return []
    return [
        vs_term_sheet(
            ctx,
            "iis.ko_observation_dates",
            "ko_observation_start",
            "KO 觀察起日",
            source="ko_wording",
            expect=lambda v: v[1] if v[0] == "D" else None,
            message="須等於說明書第 7 項自動提前出場決定日的起日",
        )
    ]


def underlying_names(ctx: IisIssuerContext) -> CheckResult:
    """商品簡介標的英文名稱（依順序、檔數相同）= 說明書第一章第 8 項（B12；名稱本身是否正確不核對）。"""
    return vs_term_sheet(
        ctx,
        "iis.underlying_names",
        "underlying_names_en",
        "標的英文名稱",
        source="art8_names",
        expect=lambda v: list(v[1]),
        same=lambda v: [squash(x) for x in v],
        tolerance="忽略空白，依標的順序",
    )


def redemption_dates(ctx: IisIssuerContext) -> list[CheckResult]:
    """開始、後續受理贖回日期的文字 = 說明書第四章 1.(3)、(4)（D36；忽略空白）。"""
    return [
        vs_term_sheet(
            ctx,
            "iis.redemption_start",
            field,
            name,
            expect=as_is,
            same=lambda v: squash(v) if isinstance(v, str) else v,
            tolerance="忽略空白後逐字相等",
        )
        for field, name in (
            ("redemption_start_text", "開始受理投資人贖回日期"),
            ("redemption_later_text", "後續受理投資人贖回日期"),
        )
    ]


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [coupon(ctx), *ko_start(ctx), underlying_names(ctx), *redemption_dates(ctx)]

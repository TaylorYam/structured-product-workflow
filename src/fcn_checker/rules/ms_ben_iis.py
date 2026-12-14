"""MS BEN 投資人須知專屬規則（docs/checker/rules/ms-ben-check-rules.md §3.7）：沒有定期配息、紅利與參與率 = 說明書、到期公式
= 說明書（型態與 lookback 與否），另照 MS FCN 核對開始受理贖回日期與商品種類。只用投資人須知與同商品說明書的讀出結果，不碰
參考條件表；其他檢查點是各上手共用的投資人須知規則。
"""

from __future__ import annotations

from ..parsers import ms_ben, ms_ben_iis
from ..schema import CheckResult
from . import super_bull
from .iis import IisIssuerContext, vs_term_sheet
from .ms_iis import product_type, redemption_start


def _formula(value: tuple[str, bool]) -> str:
    kind, lookback = value
    return ms_ben.KIND_LABEL.get(kind, str(kind)) + ("（lookback）" if lookback else "")


def run_all(ctx: IisIssuerContext) -> list[CheckResult]:
    return [
        redemption_start(ctx),
        product_type(ctx),
        super_bull.fixed("iis.no_coupon", "no_coupon", "收益分配事項開頭", ctx.sheet.f("no_coupon"), ctx.document),
        vs_term_sheet(ctx, "doc.bonus", "bonus", "收益分配事項紅利配息率", source="coupon_pa_pct"),
        vs_term_sheet(ctx, "doc.participation", "participation", "收益分配事項參與率", source="participation_pct"),
        # 到期公式：投資人須知 (a)(b) 的型態與 lookback 與否 = 說明書（說明書的 `ben_kind`、`lookback`）
        vs_term_sheet(
            ctx,
            "doc.redemption_formula",
            "maturity_formula",
            "贖回價金之計算 1) 到期公式",
            source=("ben_kind", "lookback"),
            show=_formula,
            fail_message="投資人須知的到期公式須和說明書 §15(1) 同一型態、同樣有沒有 lookback",
        ),
        # (b) 實物交割：逐字 = 說明書該型態的寫法，只容許股數一句的句號／逗號（BEN-376-09，`ms_ben_iis.DELIVERY_PUNCTUATION`）
        vs_term_sheet(
            ctx,
            "doc.redemption_formula",
            "delivery_clause",
            "贖回價金之計算 1) (b) 實物交割",
            source=("ben_kind", "lookback"),
            expect=lambda v: ms_ben.delivery_clause(*v),
            show=ms_ben_iis.delivery_as_term_sheet,
            fail_message="投資人須知 (b) 須和說明書 §15(1)(b) 逐字相同（只容許股數一句「後之數。非整數」的句號）",
        ),
    ]

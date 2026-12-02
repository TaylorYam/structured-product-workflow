"""CA Snowball／Snowball_Stepdown 中文投資人須知（docs/checker/templates/ca-zh-snowball-iis.md，workflow #666）：版面、警語、
相關機構、商品簡介、標的表、費用表同 CA FCN 投資人須知（parsers/ca_iis.py），先照它讀出，再改讀二、1.(15)、二、2. 不同的
段落（沒有配息、出場公式、到期紅利；記憶式與有無 KI 照 CA FCN 讀）。

只支援現行版範本；認得出是 CA Snowball、但現行版特徵不齊時辨識交出「不支援的範本版本」（範本規格 §1、§4）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

from ..schema import DetectionResult, Evidence, Line
from ..text import squash
from . import ca, ca_iis, ca_snowball, iis
from .common import exactly_one
from .layout import TextIndex

TEMPLATE_ID = "ca-zh-snowball-iis"
PARSER_VERSION = "1"
OLD_VERSION = "CA Snowball 舊版投資人須知（範本文字和現行版不同）"
NO_COUPON_DATE = "(15)配息日：" + ca_snowball.NO_COUPON
PAYMENTS = "2.收益分配事項：本商品主要給付項目為「自動提前出場贖回金額」或「到期贖回金額」。"
# 二、2.(a)：樣本有「面額x(」，句末「其後無任何給付」的句號有寫和沒寫兩種
KO_REDEMPTION = (
    rf"「自動提前出場贖回金額」：自動提前出場觀察日時持有之商品單位{ca_snowball.UNIT}數x每單位{ca_snowball.UNIT}"
    r"商品面額[x×]\(100%\+自動提前出場紅利\)。其後無任何給付。?"
)
MATURITY = ca_snowball.MATURITY
FCN_ONLY = ("coupon_pa_pct", "monthly_coupons", "redemption_pcts")


def name_problems(zh: str, en: str) -> list[str]:
    """Snowball 投資人須知的名稱條件（範本規格 §4 條件 2）：同說明書。"""
    issuer = squash(ca.ISSUER)
    return [
        message
        for ok, message in (
            (
                zh.startswith(issuer)
                and re.search(r"\d+個月" + ca.ZH_CCY + re.escape(ca_snowball.NAME_ZH_MARK), zh) is not None,
                f"中文名稱不是「{ca.ISSUER} N 個月X計價{ca_snowball.NAME_ZH_MARK.removeprefix('計價')}」",
            ),
            (
                en.startswith(issuer) and squash(ca_snowball.NAME_EN_MARK) in en,
                f"英文名稱不是以「{ca.ISSUER}」開頭或沒有「{ca_snowball.NAME_EN_MARK}」",
            ),
        )
        if not ok
    ]


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §4）：CA 投資人須知版面與 Snowball 名稱（條件 1～3）都成立後，現行版特徵（條件 4）全部成立才是
    現行版；缺任一項 → Snowball 舊版（不支援，錯訊列出缺的特徵）。"""
    base = ca_iis.detect(lines, name_problems)
    if not base.matched:
        return base
    text = TextIndex(ca_iis.body(lines)).text
    current = (
        (NO_COUPON_DATE in text, f"二、1. 沒有「{NO_COUPON_DATE}」"),
        (PAYMENTS in text, f"二、2. 沒有「{PAYMENTS}」"),
        (
            re.search(KO_REDEMPTION, text) is not None,
            "二、2.(a) 自動提前出場贖回金額不是「面額 x (100%+自動提前出場紅利)」",
        ),
        (re.search(MATURITY, text) is not None, "二、2.(b)(i) 不是「若未發生界限事件，則到期贖回金額為：…(100%+x%)」"),
    )
    missing = [message for ok, message in current if not ok]
    evidence = [Evidence.of(x) for x in ca_iis.body(lines)[:2]]
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=OLD_VERSION)
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    base = ca_iis.read(lines)
    ti, fields = base.full_text, dict(base.fields)
    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["maturity_bonus_pct"] = exactly_one(
        "maturity_bonus_pct",
        ti,
        MATURITY,
        "二、2.(b)(i) 找不到「若未發生界限事件，則到期贖回金額為：…(100%+x%)」",
        lambda m: Decimal(m[1]),
    )
    for name, pattern, missing in (
        ("no_coupon_summary", re.escape(NO_COUPON_DATE), f"二、1. 沒有「{NO_COUPON_DATE}」"),
        ("no_coupon_payments", re.escape(PAYMENTS), f"二、2. 沒有「{PAYMENTS}」"),
        (
            "ko_redemption_formula",
            KO_REDEMPTION,
            "二、2.(a) 自動提前出場贖回金額不是「面額 x (100%+自動提前出場紅利)」",
        ),
    ):
        fields[name] = exactly_one(name, ti, pattern, missing)
    return iis.IisSheet(fields, ti, frozenset(set(base.provided) - set(FCN_ONLY)))

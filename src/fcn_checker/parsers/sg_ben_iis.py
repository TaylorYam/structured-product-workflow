"""SG BEN 中文投資人須知（docs/checker/templates/sg-zh-ben-iis.md）：版面、警語、相關機構、費用表同 SG FCN 投資人須知
（parsers/sg_iis.py），先照它讀出，再改讀封面英文名稱、商品簡介（風險程度、受理申購日、價格表多門檻價欄）與「收益分配事項」
（沒有配息、沒有自動提前出場、到期公式與紅利、無 KI；workflow #637）。

依收益分配事項的到期公式「到期贖回金額＝每單位面額×(100%+紅利)」辨識商品家族；只支援現行版範本：認得出是 SG BEN、但現行版
特徵不成立時辨識交出「不支援的範本版本」（範本規格 §3）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from .. import standard_fields
from ..schema import DetectionResult, FieldStatus, Line, ParsedField
from ..standard_fields import Occurrence
from ..text import squash
from . import iis, price_table, sg, sg_ben, sg_iis
from .common import exactly_one
from .layout import TextIndex, parse_date

TEMPLATE_ID = "sg-zh-ben-iis"
PARSER_VERSION = "1"
OLD_VERSION = "SG BEN 投資人須知的寫法和現行版不同"
NAME_EN_TAIL = squash(sg_ben.NAME_EN_TAIL)
# 收益分配事項有它就是本家族的標記（不符本範本時仍認領文件、同一家不退回 FCN 範本，#436）
MARK = "紅利="
# 範本規格 §1：收益分配事項的固定寫法（去空白後依序出現）
PAYMENTS = (
    r"主要給付項目為到期贖回金額：■於到期日，發行機構將依下列計算公式以"
    + sg.CCY
    + r"為計價單位給付：■到期贖回金額：若不曾發生任何自動提前出場事件，到期日將依下列\(1\)、\(2\)方式贖回："
)
DELIVERY = re.escape(
    "(2)若於最終評價日最差表現之連結標的收盤價小於執行價，到期將實體交付該連結標的之應實際交付數並支付剩餘金額："
)
WORDINGS = (
    ("收益分配事項主要給付項目與到期贖回開頭", PAYMENTS),
    ("收益分配事項 (1) 到期公式", sg_ben.MATURITY),
    ("收益分配事項紅利", sg_ben.BONUS),
    ("收益分配事項 (2) 交股句", DELIVERY),
)
NAMES = r"中文投資人須知(" + sg_ben.NAME_ZH + r")(" + sg_ben.NAME_EN + r")商品種類："
# 商品簡介的寫法和 FCN 不同（範本規格 §2）：風險程度只寫等級、受理申購日沒有「起」
RISK_LEVEL = r"本商品風險程度：(RR\d)"
SUBSCRIPTION = r"商品開始受理申購日期：" + iis.DATE + r"(?!起)"
# 商品簡介價格表：期初價格、門檻價、執行價（表頭都沒寫 %）
IIS_TABLE = replace(
    sg_iis.IIS_TABLE,
    columns=(
        price_table.Column("barrier", "門檻價", pct_optional=True),
        price_table.Column("strike", "執行價", pct_optional=True),
    ),
)
# FCN 才有的讀出欄位：月配息率；收益分配事項沒有「於配息日…給付」，配息日的給付幣別不在投資人須知
FCN_ONLY = ("monthly_coupons",)
NO_COUPON_CURRENCY = "payment_currency_coupon"


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：SG 投資人須知骨架（`sg_iis.skeleton`）與 BEN 到期公式都成立後，現行版特徵全部成立才是本範本。"""
    ti, failed, evidence = sg_iis.skeleton(lines)
    payout = sg_iis.payout_text(ti)
    if sg_ben.FAMILY not in payout:
        failed.append(f"收益分配事項沒有 BEN 的到期公式「{sg_ben.FAMILY}」")
    if failed:
        return DetectionResult(False, failed, evidence, claimed=MARK in payout or sg_ben.FAMILY in payout)
    missing, at = [], 0
    for where, pattern in WORDINGS:
        m = re.compile(pattern).search(payout, at)
        if m is None:
            missing.append(f"{where}和現行版不同")
        else:
            at = m.end()
    if len(re.findall(sg_ben.BONUS, payout)) != 1:
        missing.append("收益分配事項「紅利=X%」不是剛好一處")
    if "下限價" in payout:
        missing.append("收益分配事項有「下限價」")
    if re.match(NAMES, ti.text) is None:
        missing.append(
            "封面名稱不是「SG ISSUER {幣別}計價{n}個月股權連結結構型商品（不保本及無擔保）」與"
            f"「SG ISSUER {{幣別}} {{n}}-month {sg_ben.NAME_EN_TAIL}」"
        )
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    """先照 SG FCN 投資人須知讀出，再改讀英文名稱、商品簡介與收益分配事項。"""
    base = sg_iis.read(lines)
    ti = base.full_text
    fields = dict(base.fields)
    provided = set(base.provided) - set(FCN_ONLY)
    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["name_en"] = iis.capture(
        "name_en", ti, re.escape(sg_iis.NAME_ZH_TAIL) + r"(SGISSUER.+?" + re.escape(NAME_EN_TAIL) + ")商品種類："
    )
    fields["risk_level_summary"] = iis.capture("risk_level_summary", ti, RISK_LEVEL)
    fields["subscription_start"] = iis.capture("subscription_start", ti, SUBSCRIPTION, parse_date)
    fields["subscription_dates"] = standard_fields.occurrences(
        "subscription_dates",
        [
            Occurrence(
                "subscription_start", "subscription_start", "商品簡介商品開始受理申購日期", fields["subscription_start"]
            )
        ],
    )
    # 價格表：表頭沒寫 %，不交 KO／KI／執行價 %
    for name in ("strike_pct", "ki_pct", "ko_pct"):
        fields.pop(name, None)
        provided.discard(name)
    sg_iis._table(list(ti.lines), fields, IIS_TABLE)
    provided |= {n for n in ("strike_pct", "ki_pct", "ko_pct") if n in fields}

    sec = iis.section(ti, sg_iis.PAYOUT_SECTION)
    _payout(fields, sec)
    for name in ("ko_observation", "first_callable_period"):  # 沒有自動提前出場（FCN 讀法交的是寫法不符）
        fields[name] = standard_fields.absent(name, "KO 觀察方式（BEN 不會提前出場）")
    currency = fields["currency_others"]
    if currency.ok:
        kept = [o for o in currency.value if o.field != NO_COUPON_CURRENCY]
        fields["currency_others"] = standard_fields.occurrences("currency_others", kept)
    return iis.IisSheet(fields, ti, frozenset(provided))


def _payout(fields: dict[str, ParsedField], sec: list[Line] | None) -> None:
    """收益分配事項（範本規格 §1、§4）：紅利（`coupon_pa_pct`）、沒有自動提前出場、非記憶式、無 KI。"""
    names = ("coupon_pa_pct", "has_autocall", "ko_memory", "ki_type")
    if sec is None:
        fields.update({n: ParsedField.missing(n, "找不到「收益分配事項，舉例如下：」段落") for n in names})
        return
    st = TextIndex(sec)
    fields["coupon_pa_pct"] = exactly_one(
        "coupon_pa_pct", st, sg_ben.BONUS, "收益分配事項找不到「紅利=X%」", lambda m: Decimal(m[1])
    )
    opening = exactly_one("has_autocall", st, PAYMENTS, "收益分配事項開頭不是「主要給付項目為到期贖回金額」的寫法")
    if opening.ok and "自動提前出場事件：" not in st.text:
        fields["has_autocall"] = ParsedField("has_autocall", FieldStatus.PRESENT, False, list(opening.evidence))
        fields["ko_memory"] = ParsedField("ko_memory", FieldStatus.PRESENT, False, list(opening.evidence))
    else:
        note = opening.note if not opening.ok else "收益分配事項有「自動提前出場事件：」"
        for name in ("has_autocall", "ko_memory"):
            fields[name] = ParsedField.invalid(name, sec[:3], f"無法判定沒有自動提前出場：{note}")
    delivery = exactly_one("ki_type", st, DELIVERY, "收益分配事項 (2) 不是小於執行價交股")
    if delivery.ok and "下限價" not in st.text:
        fields["ki_type"] = ParsedField("ki_type", FieldStatus.PRESENT, "none", list(delivery.evidence))
    else:
        note = delivery.note if not delivery.ok else "收益分配事項有下限價"
        fields["ki_type"] = ParsedField.invalid("ki_type", sec[:3], f"無法判定無 KI：{note}")

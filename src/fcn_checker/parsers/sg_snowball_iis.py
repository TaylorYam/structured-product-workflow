"""SG Snowball 中文投資人須知（docs/checker/templates/sg-zh-snowball-iis.md）：版面、警語、相關機構、商品簡介價格表、費用表同
SG FCN 投資人須知（parsers/sg_iis.py），先照它讀出，再改讀封面英文名稱與「收益分配事項」（沒有固定配息、自動提前出場配息率
（紅利）、記憶事件只寫在自動提前出場事件句、到期公式；workflow #667）。

第一列是「本商品之投資風險警語 中文投資人須知刊印日期：…」（SG FCN 第一列只有「中文投資人須知」），其他骨架條件同 SG FCN。
依收益分配事項「自動提前出場贖回金額＝每單位面額×(100%+自動提前出場配息率)」辨識商品家族；只支援現行版範本：認得出是
SG Snowball、但現行版特徵不成立時辨識交出「不支援的範本版本」（範本規格 §3）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from .. import standard_fields
from ..schema import DetectionResult, FieldStatus, Line, ParsedField
from ..text import squash
from . import iis, sg_iis, sg_snowball
from .common import exactly_one
from .layout import TextIndex

TEMPLATE_ID = "sg-zh-snowball-iis"
PARSER_VERSION = "1"
OLD_VERSION = "SG Snowball 投資人須知的寫法和現行版不同"
NAME_EN_TAIL = squash(sg_snowball.NAME_EN_TAIL)
# 第一列（去空白）：「本商品之投資風險警語」接「中文投資人須知刊印日期：」（SG FCN 第一列只有「中文投資人須知」）
FIRST_LINE = r"本商品之投資風險警語中文投資人須知刊印日期：.*"
FIRST_LINE_FAILURE = "第一列不是「中文投資人須知」"
# 範本規格 §1：收益分配事項的固定寫法（去空白、等號半形後依序出現）；幣別字由共用的金額旁幣別規則核對，這裡不限
UNIT = r"[^：，]{1,6}?"
PAYMENTS = (
    r"主要給付項目為自動提前出場贖回金額或到期贖回金額：[▪■]?於自動提前出場日，發行機構將依下列計算公式以"
    + UNIT
    + r"為計價單位給付："
)
MATURITY_OPEN = (
    r"[▪■]?於到期日，發行機構將依下列計算公式以"
    + UNIT
    + r"為計價單位給付：到期贖回金額：若不曾發生任何自動提前出場事件，到期日將依下列\(1\)、\(2\)方式贖回："
)
WORDINGS = (
    ("收益分配事項主要給付項目與自動提前出場開頭", PAYMENTS),
    ("收益分配事項自動提前出場贖回公式", re.escape(sg_snowball.FAMILY)),
    ("收益分配事項自動提前出場配息率", sg_snowball.BONUS),
    ("收益分配事項自動提前出場事件", sg_snowball.EVENT),
    ("收益分配事項到期贖回開頭", MATURITY_OPEN),
    ("收益分配事項 (1) 到期公式", sg_snowball.MATURITY),
    ("收益分配事項 (2) 交股句", sg_snowball.DELIVERY),
)
NAMES = r"中文投資人須知(" + sg_snowball.NAME_ZH + r")(" + sg_snowball.NAME_EN + r")商品種類："
# FCN 才有的讀出欄位：月配息率；收益分配事項沒有「於配息日…給付」，配息日的給付幣別不在投資人須知
FCN_ONLY = ("monthly_coupons",)
NO_COUPON_CURRENCY = "payment_currency_coupon"
# 商品簡介「本商品風險程度」沒有寫 RR 等級（寫產品類別、複雜度與「產品風險等級為高」）：不交（風險等級在警語一由審查標準核對）
NOT_PROVIDED = ("risk_level_summary",)
# 相關機構第 4 點：受託或銷售機構名稱後面直接接「(地址：」（SG FCN 接「（下稱「…」）」）
DISTRIBUTOR_ORG = r"4\.受託或銷售機構：(.+?)[(（]地址："


def payout(ti: TextIndex) -> str:
    """收益分配事項段落（去空白、全形等號換成半形）；找不到時為空字串。"""
    return sg_iis.payout_text(ti).replace("＝", "=")


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：SG 投資人須知骨架（第一列改為本範本的寫法）與 Snowball 自動提前出場贖回公式都成立後，現行版
    特徵全部成立才是本範本。"""
    ti, failed, evidence = sg_iis.skeleton(lines)
    first = squash(lines[0].text) if lines else ""
    if FIRST_LINE_FAILURE in failed and re.fullmatch(FIRST_LINE, first):
        failed.remove(FIRST_LINE_FAILURE)
    text = payout(ti)
    if sg_snowball.FAMILY not in text:
        failed.append(f"收益分配事項沒有 Snowball 的自動提前出場贖回公式「{sg_snowball.FAMILY}」")
    if failed:
        return DetectionResult(False, failed, evidence, claimed=sg_snowball.MARK in text)
    missing, at = [], 0
    for where, pattern in WORDINGS:
        m = re.compile(pattern).search(text, at)
        if m is None:
            missing.append(f"{where}和現行版不同")
        else:
            at = m.end()
    for where, pattern in (("自動提前出場配息率", sg_snowball.BONUS), ("到期公式", sg_snowball.MATURITY)):
        if len(re.findall(pattern, text)) != 1:
            missing.append(f"收益分配事項{where}不是剛好一處")
    if re.search(NAMES, ti.text) is None:
        missing.append(
            "封面名稱不是「SG ISSUER {幣別}計價{n}個月（記憶式自動提前出場）股權連結結構型商品（不保本及無擔保）」與"
            f"「SG ISSUER {{幣別}} {{n}}-month {sg_snowball.NAME_EN_TAIL}」"
        )
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    """先照 SG FCN 投資人須知讀出，再改讀英文名稱與收益分配事項。"""
    base = sg_iis.read(lines)
    ti = base.full_text
    fields = dict(base.fields)
    provided = set(base.provided) - set(FCN_ONLY) - set(NOT_PROVIDED)
    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["name_en"] = iis.capture(
        "name_en", ti, re.escape(sg_iis.NAME_ZH_TAIL) + r"(SGISSUER.+?" + re.escape(NAME_EN_TAIL) + ")商品種類："
    )
    _payout(fields, iis.section(ti, sg_iis.PAYOUT_SECTION))
    _distributor_org(fields, ti)
    currency = fields["currency_others"]
    if currency.ok:
        kept = [o for o in currency.value if o.field != NO_COUPON_CURRENCY]
        fields["currency_others"] = standard_fields.occurrences("currency_others", kept)
    return iis.IisSheet(fields, ti, frozenset(provided))


def _distributor_org(fields: dict[str, ParsedField], ti: TextIndex) -> None:
    """受託或銷售機構名稱的相關機構第 4 點出處改用本範本寫法（`DISTRIBUTOR_ORG`）；其他出處同 SG FCN。"""
    names = fields.get("distributor_names")
    if names is None or not names.ok:
        return
    org = iis.capture("distributor_name_org", ti, DISTRIBUTOR_ORG)
    items = [replace(o, value=org) if o.field == "distributor_name_org" else o for o in names.value]
    fields["distributor_names"] = standard_fields.occurrences("distributor_names", items)


def _payout(fields: dict[str, ParsedField], sec: list[Line] | None) -> None:
    """收益分配事項（範本規格 §1、§4）：紅利（`coupon_pa_pct`）、到期贖回 %（`maturity_redemption_pct`）、記憶式。
    有無自動提前出場、KO 觀察方式、第一個可提前出場期、KI 型態照 SG FCN 讀法。"""
    names = ("coupon_pa_pct", "maturity_redemption_pct", "ko_memory")
    if sec is None:
        fields.update({n: ParsedField.missing(n, "找不到「收益分配事項，舉例如下：」段落") for n in names})
        return
    st = sg_snowball.eq_index(sec)
    fields["coupon_pa_pct"] = exactly_one(
        "coupon_pa_pct",
        st,
        sg_snowball.BONUS,
        "收益分配事項找不到「自動提前出場配息率＝X%×(i/n) (i=k~N)」",
        lambda m: Decimal(m[1]),
    )
    fields["maturity_redemption_pct"] = exactly_one(
        "maturity_redemption_pct",
        st,
        sg_snowball.MATURITY,
        "收益分配事項 (1) 大於或等於下限價的到期公式不是現行版寫法",
        lambda m: Decimal(m[1]),
    )
    # 記憶式：投資人須知沒有「記憶事件：」定義段，自動提前出場事件句寫「所有連結標的發生記憶事件成為自動提前出場標的」
    event = exactly_one("ko_memory", st, sg_snowball.EVENT, "收益分配事項自動提前出場事件不是現行版寫法")
    if event.ok and sg_snowball.MEMORY_WORDING in st.text:
        fields["ko_memory"] = ParsedField("ko_memory", FieldStatus.PRESENT, True, list(event.evidence))
    else:
        fields["ko_memory"] = ParsedField.invalid(
            "ko_memory", sec[:3], event.note or "收益分配事項沒有「所有連結標的發生記憶事件成為自動提前出場標的」"
        )

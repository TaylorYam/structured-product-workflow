"""SG BEN 中文產品說明書（docs/checker/templates/sg-zh-ben.md）：版面、封面、第 9 項標的、第二章以後同 SG FCN 說明書
（parsers/sg.py），先照它讀出，再改讀 BEN 不同的段落：第 8 項到期公式與紅利、門檻價與價格表、第 12 項日期（沒有日期表）、
第 14 項參與率、第 15 項情境（workflow #637）。

依第 8 項到期公式「到期贖回金額＝每單位面額×(100%+紅利)」辨識商品家族；只支援現行版範本（樣本都是 Digital：最差標的
≥ 門檻價領面額 ×(100% + 紅利)、< 執行價交股，沒有參與率）：認得出是 SG BEN、但現行版的固定寫法任一段不同時，辨識交出
「不支援的範本版本」（範本規格 §1、§6）。版本只看寫法、不看訂價日（同其他上手的 BEN、DACN）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from .. import standard_fields
from ..schema import DetectionResult, FieldStatus, Line, ParsedField
from . import ben, price_table, sg, sg_scenario, sg_tables
from .common import NUM, Mention, derived, exactly_one, hits, one
from .layout import TextIndex, parse_date

TEMPLATE_ID = "sg-zh-ben-pd"
PARSER_VERSION = "1"
OLD_VERSION = "SG BEN 說明書的寫法和現行版不同"
NAME_EN_TAIL = "Equity Linked Notes (Non Principal Guaranteed and Unsecured)"
# 商品名稱（去空白）：中文「SG ISSUER {幣別}計價{n}個月股權連結結構型商品（不保本及無擔保）」，沒有 FCN 的「固定配息」、DACN 的
# 「區間累積配息」；英文「SG ISSUER {ISO} {n}-month Equity Linked Notes (…)」（範本規格 §2）
NAME_ZH = r"SGISSUER[^（）]+?計價\d+個月股權連結結構型商品（不保本及無擔保）(?:（下稱「本商品」）)?"
NAME_EN = r"SGISSUER[A-Z]{3}\d+-monthEquityLinkedNotes\(NonPrincipalGuaranteedandUnsecured\)"
# 商品家族：第 8 項到期公式（範本規格 §6 條件 5）；第 8 項有 `MARK` 就是本家族的標記（不符本範本時仍認領文件、同一家不退回
# FCN 範本，#436）
FAMILY = "到期贖回金額＝每單位面額×(100%+紅利)"
MARK = "門檻價："
# 第 8 項現行版固定寫法（去空白後依序出現，範本規格 §3.1）
PAYMENTS = (
    r"主要給付項目為到期贖回金額：■?於到期日，發行機構將依下列計算公式以"
    + sg.CCY
    + r"為計價單位給付：到期贖回金額：到期日將依下列\(1\)、\(2\)方式贖回："
)
MATURITY = re.escape("(1)若於最終評價日最差表現之連結標的收盤價大於或等於門檻價，到期贖回金額＝每單位面額×(100%+紅利)")
BONUS = r"紅利=(\d+(?:\.\d+)?)%"
DELIVERY = re.escape(
    "(2)若於最終評價日最差表現之連結標的收盤價小於執行價，於到期日將實體交付該連結標的之應實際交付數並支付剩餘金額。"
)
BARRIER = r"門檻價：連結標的期初價格的(\d+(?:\.\d+)?)%"
STRIKE = r"執行價：連結標的期初價格的\d+(?:\.\d+)?%"
WORDINGS = (
    ("第 8 項主要給付項目與到期贖回開頭", PAYMENTS),
    ("第 8 項 (1) 到期公式", MATURITY),
    ("第 8 項紅利", BONUS),
    ("第 8 項 (2) 交股句", DELIVERY),
    ("第 8 項門檻價定義", BARRIER),
    ("第 8 項執行價定義", STRIKE),
)
NOT_IN_ART8 = ("自動提前出場", "下限價")
# 第 14 項 (3)：樣本寫簡體「参」，兩種都收
PARTICIPATION_NA = r"\(3\)[參参]與率：本商品不適用。"
FINAL = r"最終評價日：" + sg.D
# Digital：最差標的 ≥ 門檻價領面額 ×(100% + 紅利)，沒有參與率（同 HSBC Digital，參與率 0）
DIGITAL_PARTICIPATION = Decimal(0)
# 價格表：期初價格、門檻價、執行價（沒有自動提前出場價、下限價欄）；第 15 項重印表表頭帶 %
PRICE_TABLE = replace(
    sg_tables.PRICE_TABLE,
    columns=(price_table.Column("barrier", "門檻價"), price_table.Column("strike", "執行價")),
)
REPRINT_TABLE = replace(sg_tables.REPRINT_TABLE, columns=PRICE_TABLE.columns)
# 第 15 項情境一的紅利「…單位面額×面額×(100%+X%)」（第 1 組是面額、第 2 組是紅利）
SCENARIO_BONUS = rf"單位面額[xX×]{NUM}{sg.CCY}[xX×]\(100%\+(\d+(?:\.\d+)?)%\)"
# FCN 才有的讀出欄位（BEN 沒有配息、KO、日期表）
FCN_ONLY = ("prorate_range", "ko_wording", "autocall_day", "date_table", "valuation_date", "maturity_redemption_pct")
SCENARIO_CODES = (
    "scenario_investment",
    "scenario_tenor",
)  # 情境假設交給共用規則的出處；配息率是紅利，另由 `doc.bonus` 核對


# ---------------------------------------------------------------- 辨識


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §6）：SG 骨架（條件 1～4）與 BEN 到期公式（條件 5）都成立後，現行版特徵全部成立才是本範本；
    缺任一項 → 不支援的範本版本。"""
    sk = sg.skeleton(lines)
    art8 = TextIndex(sk.article(8)).text
    failed = list(sk.failed)
    if FAMILY not in art8:
        failed.append(f"第 8 項沒有 BEN 的到期公式「{FAMILY}」")
    if failed:
        return DetectionResult(False, failed, sk.evidence, claimed=MARK in art8 or FAMILY in art8)
    missing = version_problems(sk, art8)
    if missing:
        return DetectionResult(False, missing, sk.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], sk.evidence)


def version_problems(sk: sg.Skeleton, art8: str) -> list[str]:
    """現行版特徵（範本規格 §6）中不成立的項目。"""
    out, at = [], 0
    for where, pattern in WORDINGS:
        m = re.compile(pattern).search(art8, at)
        if m is None:
            out.append(f"{where}和現行版不同")
        else:
            at = m.end()
    if len(re.findall(BONUS, art8)) != 1:
        out.append("第 8 項「紅利=X%」不是剛好一處")
    out += [f"第 8 項有「{word}」" for word in NOT_IN_ART8 if word in art8]
    if re.fullmatch(NAME_EN, sk.en) is None:
        out.append(f"商品英文名稱不是 SG ISSUER {{幣別}} {{n}}-month {NAME_EN_TAIL}")
    if re.fullmatch(NAME_ZH, sk.zh) is None:
        out.append("商品中文名稱不是 SG ISSUER {幣別}計價{n}個月股權連結結構型商品（不保本及無擔保）")
    if len(re.findall(PARTICIPATION_NA, TextIndex(sk.article(14)).text)) != 1:
        out.append("第 14 項 (3) 參與率不是「本商品不適用。」")
    if re.search(FINAL, TextIndex(sk.article(12)).text) is None:
        out.append("第 12 項沒有「最終評價日：日期」")
    return out


# ---------------------------------------------------------------- 讀出


@dataclass
class SgBenTermSheet(sg.SgTermSheet):
    # 紅利的其他出處（第 15 項假設「配息率 = X%」、情境一「(100%+X%)」；正式值是第 8 項的 `coupon_pa_pct`）
    bonus_mentions: list[Mention]


def read(lines: Sequence[Line]) -> SgBenTermSheet:
    """先照 SG FCN 讀出，再改讀 BEN 不同的段落（範本規格 §3、§5）。"""
    base = sg.read(lines)
    doc = base.document
    fields = dict(base.fields)
    arts = doc.articles(1)

    def article(n: int) -> list[Line]:
        return doc.span_lines(arts.get(n))

    art8, art12 = article(8), article(12)
    t8, t12 = TextIndex(art8), TextIndex(art12)
    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["monthly_coupon_pct"] = standard_fields.absent("monthly_coupon_pct", "月配息率（BEN 沒有定期配息）")

    # 第 8 項：紅利、到期公式、交股句、參與率（由公式推得）、門檻價（= 紅利門檻）
    fields["coupon_pa_pct"] = exactly_one(
        "coupon_pa_pct", t8, BONUS, "第 8 項找不到「紅利=X%」", lambda m: Decimal(m[1])
    )
    fields["maturity_formula"] = exactly_one(
        "maturity_formula", t8, MATURITY, "第 8 項 (1) 大於或等於門檻價的到期公式不是現行版寫法"
    )
    fields["delivery_formula"] = exactly_one(
        "delivery_formula", t8, DELIVERY, "第 8 項 (2) 小於執行價交股句不是現行版寫法"
    )
    fields["participation_pct"] = derived("participation_pct", fields["maturity_formula"], DIGITAL_PARTICIPATION)
    fields["participation_rate"] = exactly_one(
        "participation_rate", TextIndex(article(14)), PARTICIPATION_NA, "第 14 項 (3) 參與率不是「本商品不適用。」"
    )
    fields["coupon_barrier_pct"] = exactly_one(
        "coupon_barrier_pct", t8, BARRIER, "第 8 項找不到「門檻價：連結標的期初價格的X%」", lambda m: Decimal(m[1])
    )
    _no_ki(fields, t8, art8)

    # 第 12 項：最終評價日（沒有日期表）；沒有 KO
    final = exactly_one(
        "final_valuation_date", t12, FINAL, "第 12 項找不到「最終評價日：日期」", lambda m: parse_date(m[1])
    )
    if final.ok and final.value is None:
        final = ParsedField.invalid("final_valuation_date", art12, "第 12 項最終評價日不是日期")
    fields["final_valuation_date"] = final
    _no_autocall(fields, t8, art8, t12)
    ben.maturity_only(fields, fields["no_autocall"])

    # 第 8 項價格表（多門檻價欄、沒有自動提前出場價欄）
    tickers = fields["underlyings"]
    n = len(tickers.value) if tickers.ok else None
    table = sg_tables.price_table("underlying_table", sg._table_region(art8), PRICE_TABLE, n)
    fields["underlying_table"] = table
    # 借用 `has_autocall=True` 的路徑只為了「不補 KO 價 = 期初價格」：BEN 沒有 KO，參考條件表 KO 價不核對（ADR 0029），
    # 不是說本商品有自動提前出場（沒有 KO 由 `_no_autocall` 判定）
    sg._prices(fields, table, tickers, has_autocall=True)

    # 第 15 項情境：重印表多門檻價欄；配息率與年化不交給共用規則（BEN 的「配息率」是紅利，情境一年化不是年利率）
    sec = sg_scenario.section(doc.span_lines(doc.subitems(arts.get(15)).get(3)), n, REPRINT_TABLE)
    sg._scenario_standard(fields, sec)
    if fields["scenario_params"].ok:
        kept = [p for p in fields["scenario_params"].value if p.code in SCENARIO_CODES]
        fields["scenario_params"] = standard_fields.occurrences("scenario_params", kept)
    mentions = [Mention.of_optional_hit("第 15 項假設「配息率 = X%」", sec.rate, lambda v: v, sec.assumptions[-1:])]
    for s in sec.scenarios:
        if s.kind == "best":
            found = one(hits(TextIndex(s.lines), SCENARIO_BONUS, lambda m: Decimal(m[2])))
            mentions.append(
                Mention.of_optional_hit(f"第 15 項情境{s.number}「(100%+X%)」", found, lambda v: v, s.lines[:1])
            )
    return SgBenTermSheet(fields, base.full_text, doc, sec, [], mentions)


def _no_ki(fields: dict[str, ParsedField], t8: TextIndex, art8: list[Line]) -> None:
    """無 KI（範本規格 §5）：第 8 項沒有「下限價」、(2) 交股句直接比執行價、價格表沒有下限價欄（表的欄位由 `PRICE_TABLE`
    決定）。"""
    problems = []
    if "下限價" in t8.text:  # 辨識已由 `NOT_IN_ART8` 擋下（不支援的範本版本），這裡只是防線
        problems.append("第 8 項有下限價")
    if not fields["delivery_formula"].ok:
        problems.append("第 8 項 (2) 不是小於執行價交股")
    if problems:
        note = "無法判定無 KI：" + "；".join(problems)
        fields["ki_type"] = ParsedField.invalid("ki_type", art8[:3], note)
        fields["ki_pct"] = ParsedField.invalid("ki_pct", art8[:3], note)
        return
    evidence = fields["delivery_formula"].evidence
    fields["ki_type"] = ParsedField("ki_type", FieldStatus.PRESENT, "none", list(evidence))
    fields["ki_pct"] = ParsedField(
        "ki_pct", FieldStatus.NOT_APPLICABLE, evidence=list(evidence), note="說明書無 KI（第 8 項沒有下限價）"
    )


def _no_autocall(fields: dict[str, ParsedField], t8: TextIndex, art8: list[Line], t12: TextIndex) -> None:
    """沒有 KO（範本規格 §5）：第 8 項是「主要給付項目為到期贖回金額」的寫法、第 8 項與第 12 項沒有自動提前出場，三者都
    成立才判定；判定後 KO 每期觀察、非記憶式、Non-Call = 天期，比價日只有最終評價日（`ben.maturity_only`）。"""
    problems = []
    opening = exactly_one("no_autocall", t8, PAYMENTS, "第 8 項開頭不是「主要給付項目為到期贖回金額」的寫法")
    if not opening.ok:
        problems.append(opening.note)
    if "自動提前出場" in t8.text:
        problems.append("第 8 項有自動提前出場")
    if "自動提前出場" in t12.text:
        problems.append("第 12 項有自動提前出場")
    if problems:
        fields["no_autocall"] = ParsedField.invalid("no_autocall", art8[:3], "無法判定沒有 KO：" + "；".join(problems))
    else:
        fields["no_autocall"] = ParsedField("no_autocall", FieldStatus.PRESENT, True, list(opening.evidence))

"""CA Snowball／Snowball_Stepdown 中文產品說明書（docs/checker/templates/ca-zh-snowball.md，workflow #666）：版面、封面、
標的表與第二章以後同 CA FCN（parsers/ca.py），先照 FCN 讀出，再改讀 Snowball 不同的條目：第 9 項沒有配息、(a) 出場
公式與五欄 KO 表（每期 KO% 固定往下降、每列一個累積紅利）、(b)(i) 到期紅利、價格表沒有 KO 欄；13.(6)、15.(4)(5) 沒有
配息；16.(3) 年化紅利與情境一～三。

兩種商品的說明書寫法相同、分不出來，核對也不分（KO 降幅只和參考條件表的數字比，workflow #670）。KO 表的觀察日（每月一個，
從 Non-Call 那個月到期末訂價日前一個月）就是比價日，期末訂價日不在表上；每期 KO% 交給共用讀法（parsers/stepdown.py），
各標的第 1 期 KO 價 = 期初訂價 × 第 1 期 KO%。第 16 項基本假設、情境價格表與情境三交股算式和 CA Super Bull、BEN 共用
parsers/ca_variants.py。

只支援現行版範本；認得出是 CA Snowball、但現行版特徵不齊時辨識交出「不支援的範本版本」（範本規格 §1、§4）。
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from .. import standard_fields
from ..schema import DetectionResult, Evidence, Line, ParsedField
from ..text import squash
from . import ca, ca_variants, price_table, stepdown
from .ca_super_bull import MONTH_TOLERANCE, UNIT, WORDS
from .ca_variants import EQ, MUL, NUM, SPCT, U
from .common import Hit, dec, derived, exactly_one
from .layout import Document, TextIndex, parse_date
from .super_bull import ProfitReturn, fill_schedule

TEMPLATE_ID = "ca-zh-snowball-pd"
PARSER_VERSION = "2"  # 2：KO 觀察月依 Non-Call（workflow #670）
OLD_VERSION = "CA Snowball 舊版說明書（範本文字和現行版不同）"
NAME_ZH_MARK = "計價自動提前出場結構型商品(無擔保)(不保本)"
NAME_EN_MARK = "Classic Autocall Note"
NO_COUPON = "本商品持有期間無配息金額。"
# 第 9 項 (1) 主要給付項目（沒有「配息金額」）後接「計算方式：」
PAYMENTS = "(1)本商品主要給付項目為「自動提前出場贖回金額」或「到期贖回金額」。計算方式："
# 第 9 項 (a) 自動提前出場贖回金額：面額 ×（100% + 自動提前出場紅利）；樣本有「面額x×(」和「面額×(」兩種
KO_REDEMPTION = (
    rf"「自動提前出場贖回金額」：自動提前出場觀察日時持有之商品單位{UNIT}數x每單位{UNIT}商品面額x?×"
    r"\(100%\+自動提前出場紅利\)。其後無任何給付。"
)
# 五欄 KO 表表頭（第一欄樣本有「N」和「i」兩種）與表後註記
TABLE_HEAD = r"[Ni]自動提前出場觀察日自動提前出場價自動提前出場日自動提前出場紅利"
TABLE_NOTE = r"(?:註[:：]以期初訂價的百分比表示。?)?"  # 樣本有寫和沒寫兩種
TABLE_ROW = re.compile(ca.ROW + ca.D + ca.PCT + ca.D + ca.PCT)
KO_WHERE = "第 9 項 KO 表"
# (b)(i) 未發生界限事件的到期贖回：面額 x (100% + 到期紅利)
MATURITY = rf"\(i\)若未發生界限事件，則到期贖回金額為：每單位{UNIT}商品面額x\(100%\+{ca.PCT}\)。"
NO_COUPON_DATE = "(6)配息日：" + NO_COUPON
MIN_RATE = "(4)最低保證配息率：不適用，" + NO_COUPON
PARTICIPATION = "(5)參與率：不適用。"
BONUS_LABEL = "自動提前出場紅利："
ANNUAL_BONUS = BONUS_LABEL + ca.PCT + r"\(年化\)"  # 16.(3) 基本假設的年化紅利（紅利的正式值）
# 第 9 項與第 16 項情境價格表沒有 KO 欄（期初訂價｜執行價｜下限價）
PRICE_TABLE = replace(ca.PRICE_TABLE, columns=tuple(c for c in ca.PRICE_TABLE.columns if c.key != "ko"))
SCENARIO_TABLE = replace(PRICE_TABLE, where="第 16 項情境價格表")
# CA FCN 才有的欄位（配息表、配息率、FCN 贖回 %、情境配息月數等）：Snowball 讀不到，也不交給規則
FCN_ONLY = (
    "coupon_table",
    "coupon_note_pct",
    "first_period_full_coupon",
    "ko_redemption_pct",
    "maturity_redemption_pct",
    "guaranteed_coupon_months",
    "guaranteed_coupon_pct",
    "ko_wording",
    "scenario_first_months",
    "scenario_ko_redemption_mentions",
    "scenario_maturity_redemption_mentions",
    "scenario_monthly_coupon_mentions",
)


# ---------------------------------------------------------------- 辨識


def _article(doc: Document, n: int) -> list[Line]:
    return doc.span_lines(doc.articles(1).get(n)) if 1 in doc.chapters else []


def family_problems(doc: Document) -> list[str]:
    """CA 骨架與 Snowball 名稱（範本規格 §4 條件 1～3）不成立的項目。"""
    cover = doc.before_chapter1()
    ti = TextIndex(cover)
    head = [squash(x.text) for x in cover[:2]]
    zh = re.search(r"●商品中文名稱：(.+?)\(ISIN：", ti.text)
    en = re.search(r"●商品英文名稱：(.+?)\(ISIN：", ti.text)
    issuer = squash(ca.ISSUER)
    arts = doc.articles(1) if 1 in doc.chapters else {}
    rest = TextIndex(doc.lines[doc.chapters[6].start :]).text if 6 in doc.chapters else ""
    checks = (
        (
            len(head) == 2 and head[0] == "中文產品說明書" and head[1].startswith("●TDCC商品代號："),
            "前兩行不是「中文產品說明書」「● TDCC 商品代號：…」",
        ),
        (
            zh is not None
            and zh[1].startswith(issuer)
            and re.search(r"\d+個月" + ca.ZH_CCY + re.escape(NAME_ZH_MARK), zh[1]) is not None,
            f"封面商品中文名稱不是「{ca.ISSUER} N 個月X計價{NAME_ZH_MARK.removeprefix('計價')}」",
        ),
        (
            en is not None and en[1].startswith(issuer) and squash(NAME_EN_MARK) in en[1],
            f"封面商品英文名稱不是以「{ca.ISSUER}」開頭或沒有「{NAME_EN_MARK}」",
        ),
        (
            all(n in doc.chapters for n in ca.CHAPTER_NAMES) and ca.CHAPTER7 in rest,
            "章名不是「第一章、商品基本資料」…「第七章、股權連結商品的額外條款及條件」或七章不完整",
        ),
        (set(range(1, ca.ARTICLES + 1)) <= set(arts), f"第一章條號 1–{ca.ARTICLES} 不連續"),
    )
    return [message for ok, message in checks if not ok]


def version_problems(doc: Document) -> list[str]:
    """現行版特徵（範本規格 §4 條件 4）不成立的項目，全部列出。"""
    art9 = TextIndex(_article(doc, 9)).text
    out = [
        message
        for ok, message in (
            (PAYMENTS in art9, f"第 9 項 (1) 沒有「{PAYMENTS}」"),
            (
                re.search(KO_REDEMPTION, art9) is not None,
                "第 9 項 (a) 自動提前出場贖回金額不是「面額 × (100%+自動提前出場紅利)。其後無任何給付。」",
            ),
            (re.search(TABLE_HEAD, art9) is not None, "第 9 項 KO 表不是「觀察日／出場價／出場日／紅利」五欄"),
            (
                re.search(MATURITY, art9) is not None,
                "第 9 項 (b)(i) 不是「若未發生界限事件，則到期贖回金額為：…(100%+x%)」",
            ),
            (NO_COUPON_DATE in TextIndex(_article(doc, 13)).text, f"第 13 項沒有「{NO_COUPON_DATE}」"),
            (PARTICIPATION in TextIndex(_article(doc, 15)).text, f"第 15 項沒有「{PARTICIPATION}」"),
            (
                re.search(ANNUAL_BONUS, TextIndex(_article(doc, 16)).text) is not None,
                "第 16 項基本假設沒有「自動提前出場紅利：x%(年化)」",
            ),
        )
        if not ok
    ]
    if out:
        return out
    fields: dict[str, ParsedField] = {}
    _article9(fields, _article(doc, 9))
    memory, ki, table = fields["ko_memory"], fields["ki_type"], fields["ko_table"]
    if memory.ok and memory.value is False:
        out.append("第 9 項 (a) 自動提前出場事件是非記憶式（非記憶式沒有樣本）")
    if ki.ok and ki.value != "AM":
        out.append("第 9 項界限事件不是期末觀察（沒有樣本）")
    if not table.ok:
        out.append(f"讀不到{KO_WHERE}（{table.note or table.status.value}）")
    elif problem := stepdown.step_problem(_ko_terms(table)):
        out.append(problem)
    return out


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §4）：CA 版面與 Snowball 名稱（條件 1～3）都成立後，現行版特徵（條件 4）全部成立才是現行版；
    缺任一項 → Snowball 舊版或沒有樣本的型態（不支援，錯訊列出缺的特徵）。"""
    doc = ca.document(lines)
    evidence = [Evidence.of(x) for x in doc.before_chapter1()[:2]]
    failed = family_problems(doc)
    if failed:
        return DetectionResult(False, failed, evidence)
    missing = version_problems(doc)
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=OLD_VERSION)
    return DetectionResult(True, [], evidence)


# ---------------------------------------------------------------- 第 9 項


@dataclass(frozen=True)
class KoRow:
    """KO 表的一列：列號、觀察日、KO%、出場日、累積紅利（含 100%，不核對）。"""

    n: int
    observation: dt.date
    ko: Decimal
    exit: dt.date
    bonus: Decimal
    lines: tuple[Line, ...]


def _ko_table(ti: TextIndex, a: int, b: int) -> ParsedField:
    """(a) 五欄 KO 表（範本規格 §2.1）：表頭之後每列「列號、觀察日、KO%、出場日、紅利 %」，列號從 1 起連續；表後只能接
    「註:以期初訂價的百分比表示」。"""
    name = "ko_table"
    text = ti.text[a:b]
    h = re.search(TABLE_HEAD, text)
    if h is None:
        return ParsedField.missing(name, f"第 9 項 (a) 找不到{KO_WHERE}")
    rows: list[KoRow] = []
    pos = h.end()
    while (m := TABLE_ROW.match(text, pos)) is not None:
        if int(m[1]) != len(rows) + 1:
            break
        observation, exit_day = parse_date(m[2]), parse_date(m[4])
        lns = tuple(ti.lines_for(a + m.start(), a + m.end()))
        if observation is None or exit_day is None:
            return ParsedField.invalid(name, list(lns), f"{KO_WHERE}第 {m[1]} 列的日期讀不到")
        rows.append(KoRow(int(m[1]), observation, Decimal(m[3]), exit_day, Decimal(m[5]), lns))
        pos = m.end()
    lns = ti.lines_for(a + h.start(), a + pos)
    if not rows:
        return ParsedField.invalid(name, lns, f"{KO_WHERE}的列讀不到")
    if not re.fullmatch(TABLE_NOTE, text[pos:]):
        return ParsedField.invalid(name, ti.lines_for(a + h.start(), b), f"{KO_WHERE}後有表格以外的文字或讀不到的列")
    return ParsedField.present(name, tuple(rows), lns)


def _ko_terms(table: ParsedField) -> dict[str, ParsedField]:
    if not table.ok:
        return {key: derived(key, table) for key in stepdown.KEYS}
    return stepdown.ko_terms([(r.ko, list(r.lines)) for r in table.value], KO_WHERE)


def _article9(fields: dict[str, ParsedField], art9: list[Line]) -> None:
    """(a) 出場公式、記憶式與 KO 表；(b)(i) 到期紅利；(2) 價格表與界限事件（KI 寫法同 CA FCN）。"""
    ti = TextIndex(art9, separate_digits=True)
    text = ti.text
    a = text.find("(a)「自動提前出場贖回金額」")
    b = text.find("(b)「到期贖回金額」", a)
    e = text.find("(2)連結標的：", b)
    names = ("ko_table", "ko_memory", "ki_type", "underlying_table", "main_price_table", "maturity_bonus_pct")
    if min(a, b, e) < 0:
        note = "第 9 項找不到 (a) 自動提前出場贖回金額、(b) 到期贖回金額或 (2) 連結標的"
        fields.update({name: ParsedField.missing(name, note) for name in names})
        return
    events = list(re.finditer(ca.KO_EVENT, text[a:b]))
    if len(events) != 1:
        note = "第 9 項 (a) 自動提前出場事件的句型缺漏或重複"
        fields["ko_memory"] = ParsedField.invalid("ko_memory", ti.lines_for(a, b), note)
        fields["ko_table"] = ParsedField.missing("ko_table", note)
    else:
        m = events[0]
        tail = text[a + m.end() : a + m.end() + 40]
        wording = ca.memory_wording(m[1], tail)
        lns = ti.lines_for(a + m.start(), a + m.end() + (len(tail) if wording.same else 0))
        fields["ko_memory_wording"] = ParsedField.present("ko_memory_wording", wording, lns)
        fields["ko_memory"] = ca.memory_of(fields["ko_memory_wording"])
        fields["ko_table"] = _ko_table(ti, a + m.end(), b)
    table = price_table.read(
        "underlying_table", ca.table_region(art9, "(2)連結標的：", "投資人請注意：本商品之收益"), PRICE_TABLE
    )
    fields["underlying_table"] = table
    fields["main_price_table"] = price_table.at("main_price_table", table, PRICE_TABLE)
    fields["ki_type"] = ca.ki_type(ti, b, e, table)
    plain = TextIndex(art9)
    fields["ko_redemption_formula"] = exactly_one(
        "ko_redemption_formula",
        plain,
        KO_REDEMPTION,
        "第 9 項 (a) 自動提前出場贖回金額不是「面額 × (100%+自動提前出場紅利)。其後無任何給付。」",
    )
    fields["maturity_bonus_pct"] = exactly_one(
        "maturity_bonus_pct",
        plain,
        MATURITY,
        "第 9 項 (b)(i) 找不到「若未發生界限事件，則到期贖回金額為：…(100%+x%)」",
        lambda m: Decimal(m[1]),
    )
    fields["no_coupon_art9"] = exactly_one("no_coupon_art9", plain, re.escape(PAYMENTS), f"第 9 項沒有「{PAYMENTS}」")


def _schedule(fields: dict[str, ParsedField]) -> None:
    """KO 表只列觀察日（範本規格 §2.2）：觀察日和「發行日 + m 個月」前後差 7 個日曆天內，比價日_m = 觀察日、比價日_{天期} =
    期末訂價日。每期 KO% 的第 n 期 = KO 表第 n 列（ADR 0033）：觀察月要從 Non-Call 那個月（第 1 列的月數）起每個月連續到
    天期前一個月（例：12 個月、Non-Call 3 = 第 3～11 個月；Yam 2026-12-03 決定，workflow #670），否則每期 KO% 對不到比價日
    （三個 KO 欄位都不合法，轉人工覆核）。沒有樣本的 Non-Call 由規則另外轉人工（`rules/ca_snowball.SAMPLED`）。"""
    table = fields["ko_table"]
    fill_schedule(
        fields,
        table,
        lambda: [(r.n, r.observation) for r in table.value],
        table_name=KO_WHERE,
        words=WORDS,
        early=MONTH_TOLERANCE,
        late=MONTH_TOLERANCE,
    )
    fields["schedule_table"] = standard_fields.absent(
        "schedule_table", "每期一列的日期表（Snowball 只列觀察日，由 CA Snowball 規則核對）"
    )
    terms = _ko_terms(table)
    months, tenor = fields["observation_months"], fields["tenor_months"]
    if (
        terms["ko_levels"].ok
        and months.ok
        and tenor.ok
        and list(months.value) != list(range(months.value[0], tenor.value))
    ):
        shown = "、".join(map(str, months.value))
        note = (
            f"{KO_WHERE}的觀察月（{shown}）不是從 Non-Call（第 {months.value[0]} 個月）起每個月連續到天期前一個月"
            f"（第 {tenor.value - 1} 個月），第 n 期 KO% 對不到比價日"
        )
        lines = [ln for row in table.value for ln in row.lines]
        terms = {key: ParsedField.invalid(key, lines, note) for key in stepdown.KEYS}
    fields.update(terms)
    fields["underlying_prices"] = stepdown.with_ko_prices(fields["underlying_prices"], fields["ko_pct"])


# ---------------------------------------------------------------- 第 16 項情境（範本規格 §3）


S1_ASSUMED = r"假設於第(\d+)個自動提前出場觀察日發生自動提前出場事件。"
# 情境一的金額名稱與「(100%+b%)」或合併的「T%」兩種寫法
S1_AMOUNT = (
    rf"(?:自動提前出場給付|自動提前出場贖回金額){EQ}每單位面額{MUL}\(100%\+自動提前出場紅利\){EQ}{NUM}{MUL}"
    rf"(?:\(100%\+{ca.PCT}\)|{ca.PCT}){EQ}{NUM}{U}"
)
S2_ASSUMED = "假設不曾發生任何自動提前出場事件，界限事件未發生，於到期日以現金結算收益。"
S2_AMOUNT = rf"到期贖回金額{EQ}每單位面額{MUL}\(100%\+{ca.PCT}\){EQ}{NUM}{MUL}{ca.PCT}{EQ}{NUM}{U}"
# 情境一、二的總報酬率：「(A 名稱 / 總投資金額) -1」或「[(A 名稱) / 總投資金額] - 100%」兩種標籤
RETURN = (
    r"總報酬率" + EQ + r"\[?\((?:自動提前出場給付|自動提前出場贖回金額|到期給付|到期贖回金額)\)?/總投資金額[\])]"
    rf"-(?:1|100%){EQ}\({NUM}/{NUM}\)-100%{EQ}{SPCT}{ca_variants.L}平均年化報酬率[:：]{SPCT}{ca_variants.R}"
)
# 第 16 項基本假設與情境三（算式在 parsers/ca_variants.py）：紅利標籤「自動提前出場紅利：」；情境三假設句「表現最差的連結
# 標的為X，收盤價為P，低於其執行價。」、股數「每單位面額/表現最差連結標的的執行價*」、報酬率「-100%」、半形括號
VARIANT = ca_variants.Variant(
    bonus_label=BONUS_LABEL,
    scenario_table=SCENARIO_TABLE,
    worst="表現最差的連結標的為(.+?)，",
    below_strike="，低於其執行價",
    strike_of="表現最差連結標的的",
    minus="-100%",
    annualized_parens=(ca_variants.L, ca_variants.R),
)


class Payout(NamedTuple):
    """情境一、二的贖回金額算式「＝N × (100% + b%)＝A」或「＝N × T%＝A」：`bonus` 是 b（只寫 T 時為 None）、`total` 是
    100% + b（只寫 b 時為 None）。"""

    denomination: Decimal
    bonus: Decimal | None
    total: Decimal | None
    amount: Decimal
    currency: str


@dataclass
class SnowballScenarios:
    """情境一～三的算式；找不到、或在情境裡有多處時為 None（由規則轉人工覆核）。`titles` 為三個情境標題的原文行
    （找不到標題時三個情境都空）。"""

    titles: tuple[list[Line], list[Line], list[Line]]
    first: Hit[int] | None = None
    autocall: Hit[Payout] | None = None
    autocall_return: Hit[ProfitReturn] | None = None
    maturity_assumed: Hit[str] | None = None
    maturity: Hit[Payout] | None = None
    maturity_return: Hit[ProfitReturn] | None = None
    worse_assumed: Hit[ca_variants.Assumed] | None = None
    shares: Hit[ca_variants.SharesCalc] | None = None
    remainder: Hit[ca_variants.RemainderCalc] | None = None
    worse_return: Hit[ca_variants.WorseProfitReturn] | None = None

    @property
    def found(self) -> bool:
        return all(self.titles)


def _return(m: re.Match[str]) -> ProfitReturn:
    return ProfitReturn(dec(m[1]), dec(m[2]), Decimal(m[3]), Decimal(m[4]))


def _scenarios(ti: TextIndex) -> SnowballScenarios:
    """以標題切出情境一～三（`ca_variants.sections`），在各自範圍內找算式。"""
    sec = ca_variants.sections(ti)
    if sec is None:
        return SnowballScenarios(([], [], []))
    out = SnowballScenarios(sec.titles)
    out.first = sec.find(1, S1_ASSUMED, lambda m: int(m[1]))
    out.autocall = sec.find(
        1,
        S1_AMOUNT,
        lambda m: Payout(dec(m[1]), Decimal(m[2]) if m[2] else None, Decimal(m[3]) if m[3] else None, dec(m[4]), m[5]),
    )
    out.autocall_return = sec.find(1, RETURN, _return)
    out.maturity_assumed = sec.find(2, re.escape(S2_ASSUMED), lambda m: m[0])
    out.maturity = sec.find(2, S2_AMOUNT, lambda m: Payout(dec(m[2]), Decimal(m[1]), Decimal(m[3]), dec(m[4]), m[5]))
    out.maturity_return = sec.find(2, RETURN, _return)
    out.worse_assumed, out.shares, out.remainder, out.worse_return = sec.worse(VARIANT)
    return out


def _article16(fields: dict[str, ParsedField], art16: list[Line]) -> SnowballScenarios:
    """基本假設（天期、面額、初始投資金額、年化紅利）與情境價格表（`ca_variants.basics`）、情境一～三的算式（範本規格 §3）。"""
    ti = ca_variants.basics(fields, art16, VARIANT)
    fields["coupon_pa_pct"] = exactly_one(
        "coupon_pa_pct",
        ti,
        ANNUAL_BONUS,
        "第 16 項基本假設找不到「自動提前出場紅利：x%(年化)」",
        lambda m: Decimal(m[1]),
    )
    sc = _scenarios(ti)
    worse = ca_variants.Worse(sc.worse_assumed, sc.shares, sc.remainder, sc.worse_return)
    fields["scenario_prices"] = standard_fields.occurrences(
        "scenario_prices", [ca_variants.worse_price(worse, sc.titles[2], fields["underlying_prices"])]
    )
    return sc


def _payout_currency(name: str, hit: Hit[Payout] | None, where: str) -> ParsedField:
    """情境一、二贖回金額旁的幣別字。"""
    if hit is None:
        return ParsedField.missing(name, f"第 16 項{where}找不到贖回金額算式")
    return ParsedField.present(name, hit.value.currency, list(hit.lines))


# ---------------------------------------------------------------- 讀出


@dataclass
class CaSnowballTermSheet(ca.CaTermSheet):
    scenarios: SnowballScenarios


def read(lines: Sequence[Line]) -> CaSnowballTermSheet:
    """先照 CA FCN 讀出，再改讀 Snowball 不同的條目（範本辨識另由 `detect` 負責）。"""
    base = ca.read(lines)
    doc, fields = base.document, dict(base.fields)
    arts = doc.articles(1)

    def article(n: int) -> list[Line]:
        return doc.span_lines(arts.get(n))

    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["monthly_coupon_pct"] = standard_fields.absent("monthly_coupon_pct", "月配息率（Snowball 沒有固定配息）")

    # 第 9 項：KO 表、價格表與標的、KO% 與第 1 期 KO 價、比價日
    _article9(fields, article(9))
    ca.table_fields(fields)
    _schedule(fields)

    # 13.(6)、15.(4)(5)：沒有配息、參與率
    fields["no_coupon_art13"] = exactly_one(
        "no_coupon_art13", TextIndex(article(13)), re.escape(NO_COUPON_DATE), f"第 13 項沒有「{NO_COUPON_DATE}」"
    )
    art15 = TextIndex(article(15))
    fields["no_coupon_art15"] = exactly_one(
        "no_coupon_art15", art15, re.escape(MIN_RATE), f"第 15 項沒有「{MIN_RATE}」"
    )
    fields["participation_rate"] = exactly_one(
        "participation_rate", art15, re.escape(PARTICIPATION), f"第 15 項沒有「{PARTICIPATION}」"
    )

    # 第 16 項情境
    scenarios = _article16(fields, article(16))

    # 幣別出處：基本假設初始投資金額後接年化紅利（CA FCN 的寫法讀不到）；情境一、二取贖回金額旁的幣別字，情境三只取
    # 剩餘金額（股價是標的報價幣別，workflow #424）
    replaced = {
        "scenario_investment_currency": fields["scenario_investment_currency"],
        "scenario1_currency": _payout_currency("scenario1_currency", scenarios.autocall, "情境分析一"),
        "scenario2_currency": _payout_currency("scenario2_currency", scenarios.maturity, "情境分析二"),
        "scenario3_currency": ca_variants.worse_currency(scenarios.remainder),
    }
    others = [
        replace(occ, value=replaced[occ.field]) if occ.field in replaced else occ
        for occ in fields["currency_others"].value
    ]
    fields["currency_others"] = standard_fields.occurrences("currency_others", others)
    return CaSnowballTermSheet(fields, base.full_text, doc, scenarios)

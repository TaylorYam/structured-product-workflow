"""SG Snowball 中文產品說明書（docs/checker/templates/sg-zh-snowball.md）：版面、封面、第 9 項標的、第二章以後同 SG FCN 說明書
（parsers/sg.py），先照它讀出，再改讀 Snowball 不同的段落：封面代號句、第 8 項自動提前出場配息率（紅利）、每期 KO% 表與到期
公式、第 12 項 (8) 評價日與自動提前出場日表、第 15 項情境（workflow #667）。

Snowball 沒有固定配息：自動提前出場時領面額 ×(100% + 紅利 × i/12)，不曾出場、最差標的 ≥ 下限價時領面額 × 到期贖回 %，
< 下限價時交股（依執行價算股數）。依第 8 項「自動提前出場贖回金額＝每單位面額×(100%+自動提前出場配息率)」辨識商品家族；
只支援現行版範本（樣本 2 份都是記憶式、每期觀察、KO% 每期固定往下降、KI 到期觀察）：認得出是 SG Snowball、但現行版的
固定寫法任一段不同，或 KO% 不是每期固定往下降時，辨識交出「不支援的範本版本」（範本規格 §1、§6）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import NamedTuple

from .. import standard_fields
from ..schema import DetectionResult, Evidence, FieldStatus, Line, ParsedField
from ..standard_fields import ScenarioParam, ScenarioPrice
from ..text import squash
from . import money, price_table, sg, sg_scenario, sg_tables, stepdown
from .common import NUM, SCENARIO_HEAD, Hit, Mention, dec, exactly_one, hits, one
from .layout import DATE_RE, TextIndex, parse_date

TEMPLATE_ID = "sg-zh-snowball-pd"
PARSER_VERSION = "1"
OLD_VERSION = "SG Snowball 說明書的寫法和現行版不同"
NAME_EN_TAIL = "Memory Autocallable Basket of Equity Linked Notes (Non Principal Guaranteed and Unsecured)"
# 商品名稱（去空白，範本規格 §2）：中文「SG ISSUER {幣別}計價{n}個月（記憶式自動提前出場）股權連結結構型商品（不保本及無擔保）」，
# 沒有 FCN 的「固定配息」；英文「SG ISSUER {ISO} {n}-month Memory Autocallable Basket of Equity Linked Notes (…)」
NAME_ZH = (
    r"SGISSUER[^（）]+?計價\d+個月（記憶式自動提前出場）股權連結結構型商品（不保本及無擔保）(?:（下稱「本商品」）)?"
)
NAME_EN = r"SGISSUER[A-Z]{3}\d+-month" + re.escape(squash(NAME_EN_TAIL))
# 商品家族：第 8 項自動提前出場贖回公式（範本規格 §6 條件 5）；第 8 項有 `MARK` 就是本家族的標記（不符本範本時仍認領文件、
# 同一家不退回 FCN 範本，#436）。比對前全形等號換成半形（`eq_index`）
FAMILY = "自動提前出場贖回金額=每單位面額×(100%+自動提前出場配息率)"
MARK = "自動提前出場配息率"
P = r"(\d+(?:\.\d+)?)%"
# 第 8 項現行版固定寫法（去空白、等號半形後依序出現，範本規格 §3.1）
PAYMENTS = (
    r"主要給付項目為自動提前出場贖回金額或到期贖回金額：[▪■]?若發生提前出場事件，於自動提前出場日，發行機構將依下列計算公式以"
    + sg.CCY
    + r"為計價單位給付："
)
BONUS = r"自動提前出場配息率=" + P + r"×\(i/(\d+)\)\(i=(\d+)~(\d+)\)"
EVENT = (
    r"自動提前出場事件：若於任一評價日i\(i=(\d+)-(\d+)\)，所有連結標的發生記憶事件成為自動提前出場標的，"
    r"則視為於該日發生自動提前出場事件。"
)
MEMORY = re.escape(
    "記憶事件：任何連結標的於記憶事件觀察期間任一預定交易日之收盤價大於或等於自動提前出場價，則該連結標的發生記憶事件，"
    "並成為自動提前出場標的。"
)
KO_HEAD = "自動提前出場價："
MEMORY_WORDING = sg.MEMORY_WORDING  # 投資人須知沒有「記憶事件：」定義段，只看自動提前出場事件句
MATURITY_OPEN = (
    r"[▪■]?於到期日，發行機構將依下列計算公式以"
    + sg.CCY
    + r"為計價單位給付：到期贖回金額：若不曾發生任何自動提前出場事件，到期日將依下列\(1\)、\(2\)方式贖回："
)
MATURITY = r"\(1\)若於最終評價日最差表現之連結標的收盤價大於或等於下限價，到期贖回金額=每單位面額×" + P
DELIVERY = re.escape(
    "(2)若於最終評價日最差表現之連結標的收盤價小於下限價，於到期日將實體交付該連結標的之應實際交付數並支付剩餘金額。"
)
KI = r"下限價：連結標的期初價格的\d+(?:\.\d+)?%"
STRIKE = r"執行價：連結標的期初價格的\d+(?:\.\d+)?%"
WORDINGS = (
    ("第 8 項主要給付項目與自動提前出場開頭", PAYMENTS),
    ("第 8 項自動提前出場贖回公式", re.escape(FAMILY)),
    ("第 8 項自動提前出場配息率", BONUS),
    ("第 8 項自動提前出場事件", EVENT),
    ("第 8 項記憶事件", MEMORY),
    ("第 8 項自動提前出場價", re.escape(KO_HEAD)),
    ("第 8 項到期贖回開頭", MATURITY_OPEN),
    ("第 8 項 (1) 到期公式", MATURITY),
    ("第 8 項 (2) 交股句", DELIVERY),
    ("第 8 項下限價定義", KI),
    ("第 8 項執行價定義", STRIKE),
)
DATE_TABLE_INTRO = "(8)評價日與自動提前出場日：受限於自動提前出場事件，目前預定的評價日與自動提前出場日如下："
PARTICIPATION_NA = r"\(3\)[參参]與率：本商品不適用。"
KO_WHERE = "第 8 項自動提前出場價表"
DATE_WHERE = "第 12 項 (8) 評價日與自動提前出場日表"
KO_CELL = re.compile(r"連結標的之期初價格的" + P)
FINAL_LABEL = sg_tables.FINAL_LABEL
# 價格表：期初價格、下限價、執行價（沒有自動提前出場價欄，每期 KO% 在自動提前出場價表）
PRICE_TABLE = replace(
    sg_tables.PRICE_TABLE,
    columns=(price_table.Column("ki", "下限價"), price_table.Column("strike", "執行價")),
)
REPRINT_TABLE = replace(sg_tables.REPRINT_TABLE, columns=PRICE_TABLE.columns)
# FCN 才有的讀出欄位（Snowball 沒有固定配息、配息按比例條款，第 8 項沒有「連結標的(k)(k=…)表現最差者」）
FCN_ONLY = ("prorate_range", "worst_k")
SCENARIO_CODES = ("scenario_investment", "scenario_tenor")  # 情境假設交給共用規則的出處；紅利另由 `doc.bonus` 核對
CODES = r"TDCC商品代號(\d{12})，受託(?:或銷售)?機構商品代號(\d{12}|)，ISIN為([A-Z]{2}[A-Z0-9]{10})"


def eq_index(lines: Sequence[Line]) -> TextIndex:
    """去空白的全文索引，全形等號「＝」換成半形（一對一換字，位置不變；Snowball 範本兩種都用）。"""
    ti = TextIndex(lines)
    ti.text = ti.text.replace("＝", "=")
    return ti


# ---------------------------------------------------------------- 辨識


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §6）：SG 骨架（條件 1～4）與 Snowball 自動提前出場贖回公式（條件 5）都成立後，現行版特徵全部成立
    才是本範本；缺任一項 → 不支援的範本版本。"""
    sk = sg.skeleton(lines)
    art8 = eq_index(sk.article(8)).text
    failed = list(sk.failed)
    if FAMILY not in art8:
        failed.append(f"第 8 項沒有 Snowball 的自動提前出場贖回公式「{FAMILY}」")
    if failed:
        return DetectionResult(False, failed, sk.evidence, claimed=MARK in art8)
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
    for where, pattern in (("自動提前出場配息率", BONUS), ("到期公式", MATURITY)):
        if len(re.findall(pattern, art8)) != 1:
            out.append(f"第 8 項{where}不是剛好一處")
    if re.fullmatch(NAME_EN, sk.en) is None:
        out.append(f"商品英文名稱不是 SG ISSUER {{幣別}} {{n}}-month {NAME_EN_TAIL}")
    if re.fullmatch(NAME_ZH, sk.zh) is None:
        out.append(
            "商品中文名稱不是 SG ISSUER {幣別}計價{n}個月（記憶式自動提前出場）股權連結結構型商品（不保本及無擔保）"
        )
    if len(re.findall(PARTICIPATION_NA, TextIndex(sk.article(14)).text)) != 1:
        out.append("第 14 項 (3) 參與率不是「本商品不適用。」")
    if DATE_TABLE_INTRO not in TextIndex(sk.article(12)).text:
        out.append("第 12 項沒有「(8) 評價日與自動提前出場日：…如下：」日期表")
    if problem := stepdown.step_problem(ko_terms(ko_table(sk.article(8)))):
        out.append(problem)
    return out


# ---------------------------------------------------------------- 表格（第 8 項自動提前出場價表、第 12 項 (8) 日期表）


def _rows(lines: Sequence[Line], head: tuple[str, str], where: str) -> ParsedField:
    """表頭兩格（`head`，各占一行）之後的資料列：「i=n」起一列，之後的格是日期、「（最終評價日）」或每期 KO%
    （「連結標的之期初價格的X%」）；遇到其他行結束。值：{"rows": [{"period", "cells", "final"}], "row_lines": [...]}。"""
    name = "table"
    texts = [squash(ln.text) for ln in lines]
    at = next((i for i in range(len(texts) - 1) if (texts[i], texts[i + 1]) == head), None)
    if at is None:
        return ParsedField.missing(name, f"找不到{where}表頭「{head[0]}」「{head[1]}」")
    rows: list[dict] = []
    row_lines: list[list[Line]] = []
    for ln, t in zip(lines[at + 2 :], texts[at + 2 :], strict=True):
        if re.fullmatch(r"i=\d{1,2}", t):
            rows.append({"period": int(t[2:]), "cells": [], "final": False})
            row_lines.append([ln])
            continue
        if not rows:
            break
        if t == FINAL_LABEL:
            rows[-1]["final"] = True
        elif DATE_RE.fullmatch(t):
            value = parse_date(t)
            if value is None:
                return ParsedField.invalid(name, [ln], f"{where}日期不合法")
            rows[-1]["cells"].append(value)
        elif m := KO_CELL.fullmatch(t):
            rows[-1]["cells"].append(Decimal(m[1]))
        else:
            break
        row_lines[-1].append(ln)
    if not rows:
        return ParsedField.invalid(name, lines[at : at + 2], f"{where}沒有資料列")
    if [r["period"] for r in rows] != list(range(1, len(rows) + 1)):
        return ParsedField.invalid(name, [x for lns in row_lines for x in lns], f"{where}期數不是從 1 起連續")
    for row, lns in zip(rows, row_lines, strict=True):
        if len(row["cells"]) != 2:
            return ParsedField.invalid(name, lns, f"{where}第 {row['period']} 列欄位數不符範本")
    return ParsedField.present(name, {"rows": rows, "row_lines": row_lines}, [x for lns in row_lines for x in lns])


def ko_table(art8: Sequence[Line]) -> ParsedField:
    """第 8 項自動提前出場價表：每列（評價日 i、評價日、每期 KO%）。"""
    table = _rows(art8, ("評價日", "自動提前出場價"), KO_WHERE)
    if not table.ok:
        return table
    for row, lns in zip(table.value["rows"], table.value["row_lines"], strict=True):
        date, pct = row["cells"]
        if not (hasattr(date, "year") and isinstance(pct, Decimal)):
            return ParsedField.invalid("table", lns, f"{KO_WHERE}第 {row['period']} 列不是「評價日、KO%」")
    return table


def ko_terms(table: ParsedField) -> dict[str, ParsedField]:
    """自動提前出場價表 → `ko_levels`、`ko_pct`、`ko_step_pct`（共用讀法 `parsers/stepdown.py`）。"""
    if not table.ok:
        return {
            key: ParsedField(key, table.status, None, list(table.evidence), note=table.note) for key in stepdown.KEYS
        }
    rows = table.value["rows"]
    return stepdown.ko_terms(
        [(r["cells"][1], lns) for r, lns in zip(rows, table.value["row_lines"], strict=True)], KO_WHERE
    )


def date_table(art12: Sequence[Line]) -> ParsedField:
    """第 12 項 (8) 評價日與自動提前出場日表 → SG 日期表的 P 型（period／pricing／payment，`parsers/sg_tables.date_table`
    的值格式；自動提前出場日當成 payment，末列只標「（最終評價日）」）。"""
    table = _rows(art12, ("評價日", "自動提前出場日"), DATE_WHERE)
    if not table.ok:
        return ParsedField(
            "date_table", table.status, None, list(table.evidence), note=table.note or f"找不到{DATE_WHERE}"
        )
    rows = []
    for row, lns in zip(table.value["rows"], table.value["row_lines"], strict=True):
        pricing, payment = row["cells"]
        if not (hasattr(pricing, "year") and hasattr(payment, "year")):
            return ParsedField.invalid("date_table", lns, f"{DATE_WHERE}第 {row['period']} 列不是兩個日期")
        rows.append({"period": row["period"], "pricing": pricing, "payment": payment})
    value = {
        "type": "P",
        "rows": rows,
        "row_lines": table.value["row_lines"],
        "final_label_rows": [r["period"] for r in table.value["rows"] if r["final"]],
        "maturity_label_rows": [],
    }
    return ParsedField("date_table", FieldStatus.PRESENT, value, list(table.evidence))


# ---------------------------------------------------------------- 第 15 項情境


class Redemption(NamedTuple):
    """「…贖回金額＝U單位×每單位面額 D×{比例} ＝ 總投資金額×p% ＝ 金額」（情境一的比例是 [100%+紅利×(i/n)]）。"""

    units: int
    denomination: Decimal
    bonus: Decimal | None  # 情境一算式的紅利（情境二為 None）
    i: int | None
    n: int | None
    total: Decimal | None  # 情境一「＝總投資金額×p%」；情境二沒有這一步
    pct: Decimal
    amount: Decimal


class ProfitReturn(NamedTuple):
    """「總報酬率＝[贖回金額 / 總投資金額]-1＝[A / T]-1＝r%（平均年化報酬率：y%）」。"""

    amount: Decimal
    total: Decimal
    pct: Decimal
    annualized: Decimal


class Worse(NamedTuple):
    """較差／最差情境的各算式（讀不到的為 None）。"""

    k: int | None
    close: Decimal | None
    denomination: Decimal | None
    strike: Decimal | None
    quantity: Decimal | None
    whole: int | None
    cash_close: Decimal | None
    fraction: Decimal | None
    cash: Decimal | None
    units: int | None
    total_units: int | None
    total_cash: Decimal | None
    total: Decimal | None
    close2: Decimal | None
    strike2: Decimal | None
    divisor: Decimal | None
    pct: Decimal | None
    annualized: Decimal | None


@dataclass
class Scenario:
    number: str
    title: str
    lines: list[Line]
    assumed: Hit[int] | None = None  # 情境一「假設於第 i 個評價日，發生自動提前出場事件」
    redemption: Hit[Redemption] | None = None
    profit: Hit[ProfitReturn] | None = None
    worse: Worse | None = None
    shares_lines: tuple[Line, ...] = ()  # 數額算式的原文行（執行價的證據）


@dataclass
class ScenarioSection:
    lines: list[Line]
    total: Hit[sg_scenario.Total] | None
    tenor: Hit[int] | None
    bonus: Hit[Decimal] | None  # 假設「自動提前出場配息率＝X% p.a.」
    table: ParsedField
    scenarios: list[Scenario]
    assumptions: list[Line] = field(default_factory=list)


U = money.CURRENCY
PCT = r"(-?\d+(?:\.\d+)?)%"
X = r"[xX×]"


def _first(ti: TextIndex, pattern: str, convert):
    """`pattern` 剛好一處時的值與原文行；沒有或多處為 None（由規則轉人工覆核）。"""
    return one(hits(ti, pattern, convert))


def _scenario(number: str, title: str, lines: list[Line]) -> Scenario:
    s = Scenario(number, title, lines)
    ti = eq_index(lines)
    s.assumed = _first(ti, r"假設於第(\d+)個評價日，發生自動提前出場事件", lambda m: int(m[1]))
    s.redemption = _first(
        ti,
        rf"自動提前出場贖回金額=(\d+)單位{X}每單位面額{NUM}{U}{X}\[100%\+{P}{X}\((\d+)/(\d+)\)\]={NUM}{U}{X}{P}={NUM}{U}",
        lambda m: Redemption(
            int(m[1]), dec(m[2]), Decimal(m[3]), int(m[4]), int(m[5]), dec(m[6]), Decimal(m[7]), dec(m[8])
        ),
    ) or _first(
        ti,
        rf"到期贖回金額=(\d+)單位{X}每單位面額{NUM}{U}{X}{P}={NUM}{U}",
        lambda m: Redemption(int(m[1]), dec(m[2]), None, None, None, None, Decimal(m[3]), dec(m[4])),
    )
    s.profit = _first(
        ti,
        rf"總報酬率=\[(?:自動提前出場|到期)贖回金額/總投資金額\]-1=\[{NUM}{U}/{NUM}{U}\]-1={PCT}[（(]平均年化報酬率：{PCT}[）)]",
        lambda m: ProfitReturn(dec(m[1]), dec(m[2]), Decimal(m[3]), Decimal(m[4])),
    )
    close = _first(
        ti,
        rf"最差表現之連結標的\(k=(\d+)\)收盤價={NUM}{U}小於",
        lambda m: (int(m[1]), dec(m[2])),
    )
    if close is None and not re.search("小於下限價|小於執行價", ti.text):
        return s
    shares = _first(
        ti,
        rf"數額計算=每單位面額/於最終評價日最差表現之連結標的執行價={NUM}{U}/{NUM}{U}=([\d,]+\.\d{{4}})",
        lambda m: (dec(m[1]), dec(m[2]), dec(m[3])),
    )
    whole = _first(ti, r"應實際交付數=數額向下調整至最接近的整數位=([\d,]+)單位", lambda m: int(dec(m[1])))
    cash = _first(ti, rf"加上現金交割={NUM}{U}{X}(\d+\.\d+)={NUM}{U}", lambda m: (dec(m[1]), Decimal(m[2]), dec(m[3])))
    holdings = _first(
        ti,
        rf"總投資金額=(\d+)單位面額，因此，到期日將獲得應實際交付數([\d,]+)單位加上現金{NUM}{U}",
        lambda m: (int(m[1]), int(dec(m[2])), dec(m[3])),
    )
    ret = _first(
        ti,
        rf"總報酬率=\[到期贖回金額/總投資金額\]-1=\{{\[{NUM}{U}{X}\({NUM}{U}/{NUM}{U}\)/{NUM}{U}\}}-1={PCT}"
        rf"[（(]平均年化報酬率：{PCT}[）)]",
        lambda m: (dec(m[1]), dec(m[2]), dec(m[3]), dec(m[4]), Decimal(m[5]), Decimal(m[6])),
    )

    s.shares_lines = shares.lines if shares is not None else ()

    def get(hit, i):
        return hit.value[i] if hit is not None else None

    s.worse = Worse(
        get(close, 0),
        get(close, 1),
        get(shares, 0),
        get(shares, 1),
        get(shares, 2),
        whole.value if whole else None,
        get(cash, 0),
        get(cash, 1),
        get(cash, 2),
        get(holdings, 0),
        get(holdings, 1),
        get(holdings, 2),
        get(ret, 0),
        get(ret, 1),
        get(ret, 2),
        get(ret, 3),
        get(ret, 4),
        get(ret, 5),
    )
    return s


def scenario_section(lines: list[Line], count: int | None) -> ScenarioSection:
    """§15(3)：假設（到「自動提前出場配息率＝X% p.a.」為止）、重印價格表（那一行之後到情境一之前）、各情境（依「情境X：」切開）。"""
    heads = [i for i, ln in enumerate(lines) if SCENARIO_HEAD.match(squash(ln.text))]
    head_end = heads[0] if heads else len(lines)
    rate_at = next(
        (i for i, ln in enumerate(lines[:head_end]) if squash(ln.text).replace("＝", "=").startswith(MARK + "=")), None
    )
    assumptions = lines[: rate_at + 1] if rate_at is not None else lines[:head_end]
    ti = eq_index(assumptions)
    if rate_at is not None and heads:
        table = sg_tables.price_table("scenario_table", lines[rate_at + 1 : head_end], REPRINT_TABLE, count)
    else:
        table = ParsedField.missing(
            "scenario_table", "找不到第 15 項重印標的表（「自動提前出場配息率＝X% p.a.」到情境一之前）"
        )
    scenarios = []
    for k, i in enumerate(heads):
        m = SCENARIO_HEAD.match(squash(lines[i].text))
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        scenarios.append(_scenario(m[1], m[2], lines[i:end]))
    return ScenarioSection(
        lines=lines,
        total=one(
            hits(
                ti,
                rf"總投資金額=(\d+)單位面額={NUM}({U})",
                lambda m: sg_scenario.Total(int(m[1]), dec(m[2]), m[3]),
            )
        ),
        tenor=one(hits(ti, r"天期：(\d+)個月", lambda m: int(m[1]))),
        bonus=one(hits(ti, MARK + r"=(\d+(?:\.\d+)?)%p\.a\.", lambda m: Decimal(m[1]))),
        table=table,
        scenarios=scenarios,
        assumptions=assumptions,
    )


# ---------------------------------------------------------------- 讀出


@dataclass
class SgSnowballTermSheet(sg.SgTermSheet):
    snowball: ScenarioSection  # 第 15 項(3)（Snowball 的算式；`scenarios` 是 SG FCN 讀法，只用來找情境的幣別字）
    bonus_mentions: list[Mention]  # 紅利的其他出處（第 15 項假設、情境一算式；正式值是第 8 項的 `coupon_pa_pct`）
    ko_dates: ParsedField  # 第 8 項自動提前出場價表每列的評價日（和第 12 項日期表比）


def read(lines: Sequence[Line]) -> SgSnowballTermSheet:
    """先照 SG FCN 讀出，再改讀 Snowball 不同的段落（範本規格 §3、§5）。"""
    base = sg.read(lines)
    doc = base.document
    fields = dict(base.fields)
    arts = doc.articles(1)

    def article(n: int) -> list[Line]:
        return doc.span_lines(arts.get(n))

    for name in FCN_ONLY:
        fields.pop(name, None)
    _codes(fields, doc.before_chapter1())
    art8, art12 = article(8), article(12)
    t8 = eq_index(art8)
    fields["monthly_coupon_pct"] = standard_fields.absent("monthly_coupon_pct", "月配息率（Snowball 沒有固定配息）")

    # 第 8 項：紅利（自動提前出場配息率）、自動提前出場贖回公式、到期公式、交股句、參與率
    bonus = exactly_one(
        "bonus_formula",
        t8,
        BONUS,
        "第 8 項找不到「自動提前出場配息率＝X%×(i/n) (i=k~N)」",
        lambda m: (Decimal(m[1]), int(m[2]), int(m[3]), int(m[4])),
    )
    fields["bonus_formula"] = bonus
    fields["coupon_pa_pct"] = (
        ParsedField("coupon_pa_pct", FieldStatus.PRESENT, bonus.value[0], list(bonus.evidence))
        if bonus.ok
        else ParsedField("coupon_pa_pct", bonus.status, None, list(bonus.evidence), note=bonus.note)
    )
    fields["autocall_formula"] = exactly_one(
        "autocall_formula", t8, re.escape(FAMILY), "第 8 項自動提前出場贖回公式不是現行版寫法"
    )
    fields["maturity_redemption_pct"] = exactly_one(
        "maturity_redemption_pct",
        t8,
        MATURITY,
        "第 8 項 (1) 大於或等於下限價的到期公式不是現行版寫法",
        lambda m: Decimal(m[1]),
    )
    fields["delivery_formula"] = exactly_one(
        "delivery_formula", t8, DELIVERY, "第 8 項 (2) 小於下限價交股句不是現行版寫法"
    )
    fields["participation_rate"] = exactly_one(
        "participation_rate", TextIndex(article(14)), PARTICIPATION_NA, "第 14 項 (3) 參與率不是「本商品不適用。」"
    )
    fields["autocall_redemption_pct"] = standard_fields.absent(
        "autocall_redemption_pct",
        "自動提前出場贖回金額 = 面額 ×(100% + 自動提前出場配息率)（Snowball，另由 doc.bonus_formula 核對）",
    )

    # 第 8 項價格表（沒有自動提前出場價欄）；各標的第 1 期 KO 價由共用讀法推得
    tickers = fields["underlyings"]
    n = len(tickers.value) if tickers.ok else None
    table = sg_tables.price_table("underlying_table", sg._table_region(art8), PRICE_TABLE, n)
    fields["underlying_table"] = table
    sg._prices(fields, table, tickers, has_autocall=True)

    # 第 12 項 (8) 日期表 → 提前出場排程；第 8 項每期 KO%
    fields["date_table"] = date_table(art12)
    sg._schedule(fields)
    kotable = ko_table(art8)
    terms = ko_terms(kotable)
    stepdown.apply_ko_terms(fields, terms)
    ko_dates = (
        ParsedField(
            "ko_dates",
            FieldStatus.PRESENT,
            {
                "dates": [r["cells"][0] for r in kotable.value["rows"]],
                "final": [r["period"] for r in kotable.value["rows"] if r["final"]],
            },
            list(kotable.evidence),
        )
        if kotable.ok
        else ParsedField("ko_dates", kotable.status, None, list(kotable.evidence), note=kotable.note)
    )

    # 第 15 項情境：重印表沒有自動提前出場價欄；假設的紅利不交給共用規則（另由 `doc.bonus` 核對）
    sec = scenario_section(doc.span_lines(doc.subitems(arts.get(15)).get(3)), n)
    _scenario_standard(fields, sec)
    _drop_worse_currency(fields, sec)
    mentions = [
        Mention.of_optional_hit(
            "第 15 項假設「自動提前出場配息率＝X% p.a.」", sec.bonus, lambda v: v, sec.assumptions[-1:]
        )
    ]
    for s in sec.scenarios:
        if s.redemption is not None and s.redemption.value.bonus is not None:
            hit = Hit(s.redemption.value.bonus, s.redemption.lines)
            mentions.append(
                Mention.of_optional_hit(f"第 15 項情境{s.number}「[100%+X%×(i/n)]」", hit, lambda v: v, s.lines[:1])
            )
    return SgSnowballTermSheet(
        fields, base.full_text, doc, base.scenarios, base.coupon_mentions[:0], sec, mentions, ko_dates
    )


def _codes(fields: dict[str, ParsedField], cover: list[Line]) -> None:
    """封面代號句：Snowball 寫「受託機構商品代號」（SG FCN 寫「受託或銷售機構商品代號」），兩種都收。"""
    ti = TextIndex(cover)
    m = re.search(CODES, ti.text)
    code_lines = [ln for ln in cover if "TDCC" in ln.text]
    for key, group in (("product_code", 1), ("trustee_product_code", 2), ("isin", 3)):
        if m:
            fields[key] = ParsedField.present(key, m[group], ti.lines_for(m.start(), m.end()))
        elif code_lines:
            fields[key] = ParsedField.invalid(
                key, code_lines, "封面代號句的寫法未知（TDCC商品代號…，受託機構商品代號…，ISIN為…）"
            )
        else:
            fields[key] = ParsedField.missing(key, "找不到封面代號句")


def _drop_worse_currency(fields: dict[str, ParsedField], sec: ScenarioSection) -> None:
    """情境三、四（交股）的金額都是數額、現金交割、持有現金與現金結算總報酬率算式；SG FCN 讀法本來就不把這些算式的金額算成
    商品幣別的出處（`sg_scenario.SKIP_WORDS`），Snowball 又沒有配息金額，所以這兩個情境沒有金額旁幣別可核對：讀不到時不交出
    （不轉人工；算式本身由 `doc.scenario_calculations` 驗算）。"""
    currency = fields.get("currency_others")
    if currency is None or not currency.ok:
        return
    worse = {f"情境{s.number}_currency" for s in sec.scenarios if s.worse is not None}
    kept = [o for o in currency.value if not (o.field in worse and not o.value.ok)]
    fields["currency_others"] = standard_fields.occurrences("currency_others", kept)


def _scenario_standard(fields: dict[str, ParsedField], sec: ScenarioSection) -> None:
    """第 15 項(3) 交給共用情境規則的標準欄位：主價格表、重印價格表、假設的總投資金額與天期（`scenario_params`）、較差／最差
    情境數額算式的執行價（`scenario_prices`）。紅利、平均年化報酬率不交（Snowball 的意義不同，由本範本規則核對）。"""
    fields["main_price_table"] = sg._main_table(fields)
    fields["scenario_reprint_table"] = price_table.at("scenario_reprint_table", sec.table, REPRINT_TABLE)
    hit, where, head = Mention.of_optional_hit, "第 15 項假設", sec.assumptions[-1:]
    total = sec.total
    units = ParsedField.present("scenario_units", total.value.units, total.lines) if total else None
    params = [
        ScenarioParam(
            "scenario_investment",
            where,
            hit(f"{where}「總投資金額 = U單位面額 = N」", total, lambda v: v.amount, head).parsed(
                "scenario_investment"
            ),
            times=units,
        ),
        ScenarioParam(
            "scenario_tenor",
            where,
            hit(f"{where}「天期：N個月」", sec.tenor, lambda v: v, head).parsed("scenario_tenor"),
        ),
    ]
    prices = []
    for s in sec.scenarios:
        if s.worse is None:
            continue
        where = f"第 15 項情境{s.number}"
        w = s.worse
        if w.close is None:
            pf = Mention.missing(f"{where}「最差表現之連結標的(k=n)收盤價=…小於…」假設句", s.lines[:1])
            prices.append(ScenarioPrice(f"{where}數額算式的", None, "strike", pf.parsed("scenario_strike")))
            continue
        strike = (
            ParsedField("scenario_strike", FieldStatus.PRESENT, w.strike, [Evidence.of(x) for x in s.shares_lines])
            if w.strike is not None
            else ParsedField.missing("scenario_strike", f"找不到{where}數額算式")
        )
        prices.append(ScenarioPrice(f"{where}數額算式的", w.k or 1, "strike", strike))
    fields["scenario_params"] = standard_fields.occurrences("scenario_params", params)
    fields["scenario_prices"] = standard_fields.occurrences("scenario_prices", prices)

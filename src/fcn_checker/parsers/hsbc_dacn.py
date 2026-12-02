"""HSBC DACN 中文產品說明書（docs/checker/templates/hsbc-zh-dacn.md，workflow #644）：版面、封面、第一章 1～31 條、提前到期
（每日觀察）、到期贖回、日期表與第二章以後同 HSBC FCN 每日觀察型（parsers/hsbc.py），先照它讀出（`hsbc.Variant`：價格表多一欄
區間下限價、第 18 條情境照 DACN 的寫法讀），再讀 DACN 的欄位：第 11 條(1) 配息公式的保證期數 g 與區間配息期別、變動配息率的
年利率、配息門檻（nt 定義比的是區間下限價 → 第 12 條(1)「區間下限價(即期初股價的X%)」的 X）、第 18 條情境一～三的配息算式。

名稱（`自動提前到期區間累計配息股權連結`／`Autocallable Floored Accrual Notes`）或第 11 條 nt 定義的 `區間下限價` 成立就停在本
範本（#436）；只支援現行版：認得出是 HSBC DACN、但現行版特徵任一項不成立時，辨識交出「不支援的範本版本」（範本規格 §8）。版本
只看寫法、不看交易日（workflow #409）。HSBC FCN_Express 也有 `變動配息率 × (nt/Nt)`，但 nt 不比區間下限價、名稱是 Fixed Coupon，
不會辨識成本範本。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from .. import standard_fields
from ..schema import DetectionResult, Evidence, Line, ParsedField
from ..standard_fields import ScenarioParam
from ..text import squash
from . import dacn, hsbc, hsbc_ben, money, price_table
from .common import dec
from .fields_builder import FieldsBuilder
from .hsbc import ScenarioIndex
from .layout import TextIndex

TEMPLATE_ID = "hsbc-zh-dacn-pd"
PARSER_VERSION = "1"
OLD_VERSION = "HSBC DACN 說明書的寫法和現行版不同"
ISSUER_ZH = "香港上海滙豐銀行"
NAME_ZH_MARK = "自動提前到期區間累計配息股權連結"
NAME_EN_MARK = "AutocallableFlooredAccrualNotes"  # 去空白
BARRIER = "區間下限價"
FAMILY_MARK = "高於或等於區間下限價"  # 第 11 條(1) nt 定義（有它就停在本範本，#436）
MUL = r"[×xX]"
N = r"([\d,]+(?:\.\d+)?)"
CCY = money.CURRENCY

# 第 12 條(1) 價格表與第 18 條情境價格表：HSBC FCN 的欄位，執行價和自動提前到期價格之間多一欄區間下限價（配息門檻價）
PRICE_TABLE = replace(
    hsbc.PRICE_TABLE,
    columns=(
        price_table.Column("strike", "執行價"),
        price_table.Column("barrier", BARRIER),
        price_table.Column("ko", "自動提前到期價格"),
        price_table.Column("ki", "觸及不保本價格", required=False),
    ),
)
SCENARIO_TABLE = replace(PRICE_TABLE, where="第一章第 18 條情境價格表")

# 第 11 條(1) 配息公式（範本規格 §2.1；去空白）：第 1 組 g（只寫 `第1個` 時沒有）、第 2、3 組區間配息的第一期與最後一期
FORMULA = (
    rf"第1(?:至(\d+))?個計息期間[:：]每單位面額{MUL}固定配息率"
    rf"第(\d+)(?:至(\d+))?個計息期間[:：]每單位面額{MUL}變動配息率"
)
# 固定配息率與變動配息率的年利率（第 1 組固定 = `coupon_pa_pct`，第 2 組變動）
RATES = rf"固定配息率={N}%{MUL}1/12變動配息率={N}%{MUL}1/12{MUL}\(nt/Nt\)"
SMALL_N_DEF = (
    r"nt係指在該計息期間起始日至\(a\)終止日，或\(b\)自動提前到期決定日\(參下述\(2\)定義\)\(以孰先者為準\)，"
    r"所有連結標的收盤價皆高於或等於區間下限價的預定交易日數。"
)
BIG_N_DEF = (
    r"Nt係指由計算代理機構在交易日全權決定之在該計息期間之預定交易日數，如下表所列。為避免疑慮，Nt不受任何調整。"
)
# 第 11 條(1) 依序出現的寫法（範本規格 §2.1）
WORDINGS = (
    ("第 11 條(1) 配息公式（第1個計息期間固定配息率、第a至T個計息期間變動配息率）", FORMULA),
    ("第 11 條(1) 固定配息率與變動配息率（x% × 1/12 × (nt/Nt)）", RATES),
    ("第 11 條(1) nt 定義（所有連結標的收盤價皆高於或等於區間下限價）", SMALL_N_DEF),
    ("第 11 條(1) Nt 定義", BIG_N_DEF),
)

# 第 18 條情境（範本規格 §5；去空白、相鄰數字行之間有 `|`）
# 配息算式：`第a個（至第b個）計息期間每單位面額配息金額（各為）= 每單位面額 × 固定／變動配息率 = D × r%（× n/N）（× c）= A`
ROW = re.compile(
    r"第(?P<first>\d+)個(?:至第(?P<last>\d+)個)?計息期間每單位面額配息金額(?:各為)?="
    rf"每單位面額{MUL}(?P<kind>固定|變動)配息率="
    rf"(?P<c1>{CCY})(?P<d>{money.NUMBER}){MUL}(?P<r>\d+(?:\.\d+)?)%"
    rf"(?:{MUL}(?P<n>\d+)/(?P<N>\d+))?(?:{MUL}(?P<times>\d+))?="
    rf"(?P<c2>{CCY})(?P<a>{money.NUMBER})"
)
FIXED_SPAN = r"本商品於第1個至第(\d+)個計息期間發放固定配息"  # 各情境的固定配息期別（第 1 至 g 期）
NO_ACCRUAL = r"第(\d+)個至第(\d+)個計息期間皆無累積配息"  # 情境三：區間配息期別都沒有累積配息
PRINCIPAL = rf"自動提前到期給付金額為每單位面額{MUL}100%={CCY}({money.NUMBER}){MUL}100%={CCY}({money.NUMBER})"
INITIAL = rf"每單位期初投資金額={CCY}({money.NUMBER})\(=({money.NUMBER}){MUL}({money.NUMBER})%\)"
_TERM = rf"{CCY}{money.NUMBER}"
PROFIT = re.compile(rf"={_TERM}(?:[+-]{_TERM}){{2,4}}={CCY}(-?{money.NUMBER})")
PERIODS_IN = r"在(\d+)個計息期間中"  # 情境二、三的配息期數


@dataclass(frozen=True)
class Row:
    """情境的一行配息算式：第 first～last 期；`kind` 固定／變動；`n`、`total_days` 是文件寫的 n/N（固定列沒有），`times`
    是乘的期數（`× c`，沒寫時 None）。"""

    first: int
    last: int
    kind: str
    denomination: Decimal
    currency: str
    rate: Decimal  # 文件寫的月配息率
    n: int | None
    total_days: int | None
    times: int | None
    amount: Decimal
    lines: tuple[Line, ...]

    @property
    def fixed(self) -> bool:
        return self.kind == "固定"


@dataclass(frozen=True)
class Span:
    """情境裡寫出的期別範圍（第 first 至 last 個計息期間），附原文行。"""

    first: int
    last: int
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Profit:
    """情境的損益算式：各項（帶正負號，依序）與文件寫的結果。"""

    terms: tuple[Decimal, ...]
    total: Decimal
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Scenario:
    """第 18 條情境一～三之一（依標題順序）；讀不到時 `problem` 是說明。"""

    number: int  # 1～3
    case: str  # 錯訊用：情境分析一)
    rows: tuple[Row, ...]
    fixed_spans: tuple[Span, ...]  # 「本商品於第1個至第g個計息期間發放固定配息」
    no_accrual: tuple[Span, ...]  # 「第a個至第b個計息期間皆無累積配息」（情境三）
    principals: tuple[tuple[Decimal, Decimal, tuple[Line, ...]], ...]  # 提前到期給付金額算式的（面額, 金額, 原文）
    profits: tuple[Profit, ...]
    worst: bool  # 較差情境（實物交割）：損益不重算
    lines: tuple[Line, ...]
    problem: str = ""


@dataclass(frozen=True)
class Scenarios:
    """第 18 條：情境假設的期初投資金額算式（面額 × 發行價格 = 金額，每處一筆）與情境一～三。"""

    initial: tuple[tuple[Decimal, Decimal, Decimal, tuple[Line, ...]], ...]  # （金額, 面額, 發行價格 %, 原文）
    cases: tuple[Scenario, ...]
    assumption_lines: tuple[Line, ...]
    problem: str = ""


# ---------------------------------------------------------------- 辨識


def _names(doc) -> tuple[str, str]:
    cover = TextIndex(doc.before_chapter1()).text
    zh = re.search(r"商品代號/商品中文名稱[:：]\d{12}/(.+?)商品英文名稱[:：]", cover)
    en = re.search(r"商品英文名稱[:：](.+?)商品種類[:：]", cover)
    return (zh[1] if zh else ""), (en[1] if en else "")


def has_mark(zh: str, en: str) -> bool:
    return NAME_ZH_MARK in zh or NAME_EN_MARK in en


def name_problems(zh: str, en: str) -> list[str]:
    """名稱條件（範本規格 §8 條件 2、3）：中文以 `香港上海滙豐銀行` 開頭、有 `自動提前到期區間累計配息股權連結`；英文有
    `Autocallable Floored Accrual Notes`（忽略空白）。"""
    out = []
    if not (zh.startswith(ISSUER_ZH) and NAME_ZH_MARK in zh):
        out.append(f"商品中文名稱不是以「{ISSUER_ZH}」開頭或沒有「{NAME_ZH_MARK}」")
    if NAME_EN_MARK not in en:
        out.append("商品英文名稱沒有「Autocallable Floored Accrual Notes」")
    return out


def _sub(doc, n: int, k: int) -> list[Line]:
    return doc.span_lines(doc.subitems(doc.articles(1).get(n)).get(k))


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §8）：HSBC 說明書版面、DACN 名稱、第 11 條(1) nt 比區間下限價（條件 1～4）都成立後，現行版特徵
    （條件 5）全部成立才是本範本；名稱或 nt 定義成立的文件停在本範本（不退回 FCN 範本）。"""
    doc = hsbc.document(lines)
    cover = TextIndex(doc.before_chapter1()).text
    arts = doc.articles(1)
    evidence = [Evidence.of(x) for x in doc.before_chapter1()[:2]]
    failed = [
        message
        for ok, message in (
            (
                "中文產品說明書" in cover and "發行機構：香港商香港上海滙豐銀行股份有限公司" in cover,
                "封面缺少中文產品說明書或發行機構不是HSBC",
            ),
            (len(doc.chapters) == 5 and set(range(1, 32)) <= set(arts), "章節不完整或第一章條號 1–31 不連續"),
        )
        if not ok
    ]
    zh, en = _names(doc)
    failed += name_problems(zh, en)
    art11 = TextIndex(_sub(doc, 11, 1)).text
    if FAMILY_MARK not in art11:
        failed.append(f"第 11 條(1) 沒有比「{BARRIER}」的 nt 定義")
    if failed:
        claimed = has_mark(zh, en) or FAMILY_MARK in art11
        return DetectionResult(False, failed, evidence, claimed=claimed)
    missing = dacn.missing_wordings(art11, WORDINGS, "")
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], evidence)


# ---------------------------------------------------------------- 讀出


def read(lines: Sequence[Line]) -> hsbc.HsbcTermSheet:
    """照 HSBC FCN 讀出（`VARIANT`）後，加讀 DACN 的欄位（範本規格 §3）。"""
    base = hsbc.read(lines, VARIANT)
    doc = base.document
    f = dict(base.fields)
    t11 = TextIndex(_sub(doc, 11, 1))
    f["coupon_guaranteed_periods"], f["accrual_range"] = formula(t11)
    f["accrual_rate_pct"] = _accrual_rate(t11)
    f["template_residue"] = residue(_sub(doc, 12, 1))
    found = list(t11.finditer(SMALL_N_DEF))
    f[dacn.FIELD] = (
        dacn.barrier_from_head(
            f["price_table"],
            "barrier",
            f"第一章第 12 條(1)「{BARRIER}」欄頭讀不到 (即期初股價的X%)",
            t11.lines_for(found[0].start(), found[0].end()),
        )
        if len(found) == 1
        else ParsedField.missing(dacn.FIELD, f"第一章第 11 條(1) 找不到或有多處比「{BARRIER}」的 nt 定義")
    )
    return replace(base, fields=f)


def formula(ti: TextIndex) -> tuple[ParsedField, ParsedField]:
    """第 11 條(1) 配息公式：保證期數 g（`第1個` → 1、`第1至g個` → g）與區間配息的期別（`第a至T個` → (a, T)；只寫 `第a個`
    時 T = a）。找不到或有多處時兩個都讀不到。"""
    name = "coupon_guaranteed_periods"
    found = list(ti.finditer(FORMULA))
    if len(found) != 1:
        note = "第一章第 11 條(1) 配息公式（第1個計息期間固定配息率、第a至T個計息期間變動配息率）缺漏、重複或不在範本規格內"
        return ParsedField.missing(name, note), ParsedField.missing("accrual_range", note)
    m = found[0]
    lns = ti.lines_for(m.start(), m.end())
    first = int(m[2])
    return (
        ParsedField.present(name, int(m[1]) if m[1] else 1, lns),
        ParsedField.present("accrual_range", (first, int(m[3]) if m[3] else first), lns),
    )


def _accrual_rate(ti: TextIndex) -> ParsedField:
    """變動配息率 `x% × 1/12 × (nt/Nt)` 的年利率 x（須 = 固定配息率的年利率，HSBC DACN 規則比）。"""
    name = "accrual_rate_pct"
    found = list(ti.finditer(RATES))
    if len(found) != 1:
        return ParsedField.missing(name, "第一章第 11 條(1) 找不到或有多處「變動配息率= x% × 1/12 × (nt/Nt)」")
    m = found[0]
    return ParsedField.present(name, dec(m[2]), ti.lines_for(m.start(), m.end()))


def _scenarios(fields: FieldsBuilder, ti: ScenarioIndex) -> None:
    """第 18 條（`hsbc.Variant.scenarios`）：交給共用情境規則的標準欄位（情境假設的天期、面額、固定與變動配息率、配息期數、
    發行價格，情境二、三的配息期數，各配息算式的面額與月配息率；較差情境寫出的執行價），以及 DACN 規則讀的
    `scenario_coupons`（各情境的配息算式、期別、本金與損益）。平均年化報酬率不交（不核對，同各家 DACN）。"""
    hsbc.monthly_coupon(fields)
    first = fields["first_callable_period"]
    text = hsbc.scenario_text(ti, fields["ki_type"], first)
    if text is None:
        note = "第 18 條情境數量或順序不符已知範本"
        fields["scenario_params"] = ParsedField.missing("scenario_params", note)
        fields["scenario_prices"] = ParsedField.missing("scenario_prices", note)
        fields["scenario_coupons"] = ParsedField.missing("scenario_coupons", note)
        return
    mention = hsbc.Mentions()
    a = text.assumptions
    mention(a, r"商品天期為(\d+)個月期", "scenario_tenor", "情境假設", int)
    mention(a, rf"每單位面額為{CCY}{N}元", "scenario_denomination", "情境假設")
    mention(a, rf"固定配息率為[:：]?{N}%", "scenario_monthly_coupon", "情境假設固定")
    mention(a, rf"變動配息率為[:：]?{N}%{MUL}\(nt/Nt\)", "scenario_monthly_coupon", "情境假設變動")
    mention(a, r"配息期數=(\d+)，且假設", "scenario_coupon_periods", "情境假設", int)
    mention(a, rf"發行價格為{N}%", "scenario_issue_price", "情境假設")
    initial = tuple(
        (dec(m[1]), dec(m[2]), dec(m[3]), tuple(a.lines_for(m.start(), m.end()))) for m in a.finditer(INITIAL)
    )
    cases = []
    for i, segment in enumerate(text.segments):
        where = f"情境 {i + 1} "
        mention(segment, PERIODS_IN, "scenario_coupon_periods", where, int, required=i > 0)
        rows = [_row(segment, m) for m in ROW.finditer(segment.text)]
        for row in rows:
            for code, value, label in (
                ("scenario_denomination", row.denomination, f"{where}配息計算的"),
                ("scenario_monthly_coupon", row.rate, where),
            ):
                pf = ParsedField.present(code, value, list(row.lines))
                mention.params.append(ScenarioParam(code, label, pf))
        cases.append(_case(i + 1, segment, rows))
    fields["scenario_params"] = standard_fields.occurrences("scenario_params", mention.params)
    fields["scenario_prices"] = hsbc.scenario_prices(fields["price_table"], text, hsbc.ko_scenarios(first))
    fields["scenario_coupons"] = ParsedField.present(
        "scenario_coupons", Scenarios(initial, tuple(cases), tuple(a.lines)), list(a.lines[:1])
    )


CASES = ("情境分析一)", "情境分析二)", "情境分析三)")


def _case(number: int, segment: ScenarioIndex, rows: list[Row]) -> Scenario:
    def spans(pattern: str, one: bool) -> tuple[Span, ...]:
        return tuple(
            Span(1 if one else int(m[1]), int(m[1] if one else m[2]), tuple(segment.lines_for(m.start(), m.end())))
            for m in segment.finditer(pattern)
        )

    principals = tuple(
        (dec(m[1]), dec(m[2]), tuple(segment.lines_for(m.start(), m.end()))) for m in segment.finditer(PRINCIPAL)
    )
    profits = []
    for m in PROFIT.finditer(segment.text):
        expression = m[0][1:].rsplit("=", 1)[0]
        terms = tuple(
            (-1 if sign == "-" else 1) * dec(v) for sign, v in re.findall(rf"([+-]?){CCY}({money.NUMBER})", expression)
        )
        profits.append(Profit(terms, dec(m[1]), tuple(segment.lines_for(m.start(), m.end()))))
    case = CASES[number - 1] if number <= len(CASES) else f"情境分析{number})"
    return Scenario(
        number,
        case,
        tuple(rows),
        spans(FIXED_SPAN, True),
        spans(NO_ACCRUAL, False),
        principals,
        tuple(profits),
        hsbc.scenario_worst(segment),
        tuple(segment.lines),
        "" if rows else f"第 18 條{case}找不到「第a個計息期間每單位面額配息金額 = …」算式",
    )


def _row(ti: ScenarioIndex, m: re.Match[str]) -> Row:
    first = int(m["first"])
    return Row(
        first,
        int(m["last"]) if m["last"] else first,
        m["kind"],
        dec(m["d"]),
        m["c1"],
        Decimal(m["r"]),
        int(m["n"]) if m["n"] is not None else None,
        int(m["N"]) if m["N"] is not None else None,
        int(m["times"]) if m["times"] is not None else None,
        dec(m["a"]),
        tuple(ti.lines_for(m.start(), m.end())),
    )


def residue(lines: list[Line]) -> ParsedField:
    """第 12 條(1) 表後的方括號殘留註記（核對規則 §3.4）：`hsbc_ben.DIGITAL_NOTE`（2 份樣本都有，同 HSBC BEN Digital 當範本
    固定寫法）讀到；其他方括號 → 不合法（規則判不一致）。"""
    ti = TextIndex(lines)
    note = squash(hsbc_ben.DIGITAL_NOTE)
    text = ti.text.replace(note, " " * len(note))  # 長度不變，證據行的位置照舊
    m = re.search(r"\[[^\]]*\]", text)
    if m is not None:
        return ParsedField.invalid(
            "template_residue", ti.lines_for(m.start(), m.end()), "第 12 條(1) 標的表有方括號殘留註記（範本殘留）"
        )
    return ParsedField.present("template_residue", None, lines[:1])


VARIANT = hsbc.Variant(
    table=PRICE_TABLE, reprint=SCENARIO_TABLE, table_lines=hsbc_ben.table_lines, scenarios=_scenarios
)

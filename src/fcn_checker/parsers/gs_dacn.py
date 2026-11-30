"""GS DACN 中文產品說明書（docs/checker/templates/gs-zh-dacn.md，workflow #601）：版面、第 1～2 頁、第一章 36／37 條、
日期表、KO／KI 寫法、價格表與第二章以後同 GS FCN 說明書（parsers/gs.py），先照它讀出（`gs.Variant`：價格表多一欄應計
執行價格、情境固定列沒有 `× n / N`、期初定價那一句在第 14 項、情境 3 的平均年化報酬率不核），再讀 DACN 的欄位：配息門檻
（第 14 項應計執行價格 %）、第 9 項 (1) 與第 14 項 (a)、(b) 的四處保證期數 g、第 17 項情境 1～4 的配息表。

名稱（`區間累計配息`／`Autocallable Range Accrual Equity Linked Notes`）成立就停在本範本（#436）；商品家族看第 14 項 n
定義比 `應計執行價格`（GS FCN 的 n 不比價格）；只支援現行版：認得出是 GS DACN、但現行版特徵任一項不成立時，辨識交出
「不支援的範本版本」（範本規格 §2、§8）。版本只看寫法、不看交易日（workflow #409）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from ..schema import DetectionResult, Line, ParsedField
from ..text import squash
from . import dacn, gs, ms_dacn, price_table
from .common import dec, hits, one
from .layout import Document, TextIndex

TEMPLATE_ID = "gs-zh-dacn-pd"
PARSER_VERSION = "1"
OLD_VERSION = "GS DACN 說明書的寫法和現行版不同"
NAME_ZH_MARK = "區間累計配息"
NAME_EN_MARK = "Autocallable Range Accrual Equity Linked Notes by Goldman Sachs International"
OPT_I = gs.OPT_I
CCY = gs.CCY
AMOUNT = gs.AMOUNT
RATE = r"\d+(?:\.\d+)?"
# 第 9 項 (1)、第 14 項的 (a)、(b) 兩款（範本規格 §1.1；去空白）：第 1 組 (a) 的 g、第 2 組 (b) 的 g
FIXED = r"\(a\)就t<=(\d+)之觀察期間\(t\)[:：]每單位面額（" + AMOUNT + CCY + r"）×配息率"
ACCRUAL = r"\(b\)就t>(\d+)之觀察期間\(t\)[:：]每單位面額（" + AMOUNT + CCY + r"）×配息率×應計基準"
FORMULA = FIXED + ACCRUAL
N_DEF = (
    r"「n」就一觀察期間\(t\)而言，指於該觀察期間\(t\)內，直至自動提前出場事件發生日（含）或相關觀察期間結束日（含）"
    rf"（以較早發生者為準）為止，各連結標的{OPT_I}之參考價格{OPT_I}等於或高於其個別之應計執行價格{OPT_I}之共同預定交易日"
    r"（須扣除任何連結標的之任何中斷日）之日數。"
)
BIG_N_DEF = (
    r"「N」就一觀察期間\(t\)而言，指於該觀察期間\(t\)內共同預定交易日（須扣除任何連結標的之任何中斷日）（各為「應計日」）"
    r"之日數"
)
BARRIER_DEF = (
    rf"「應計執行價格{OPT_I}」[:：](?:就各連結標的{OPT_I}而言，)?該連結標的初始參考價格{OPT_I}之({RATE})%，"
    r"詳見本章第15項連結標的價格表。"
)
# 第 14 項依序出現的寫法（範本規格 §1.1）
WORDINGS = (
    ("第 14 項 (a)、(b) 兩款", FORMULA),
    ("第 14 項配息率", gs.COUPON),
    ("第 14 項應計基準", re.escape("「應計基準」就觀察期間(t)而言，指n/N。")),
    ("第 14 項 n 定義", N_DEF),
    ("第 14 項 N 定義", BIG_N_DEF),
    ("第 14 項應計執行價格定義", BARRIER_DEF),
)
BARRIER_HEAD = "應計執行價格"


def with_barrier(spec: price_table.TableSpec) -> price_table.TableSpec:
    """GS FCN 價格表加應計執行價格欄；該欄表頭含 `執行價格`，執行價格欄要排除它（`Column.exclude`）。"""
    columns = tuple(replace(c, exclude=BARRIER_HEAD) if c.key == "strike" else c for c in spec.columns)
    return replace(spec, columns=(*columns, price_table.Column("barrier", BARRIER_HEAD)))


PRICE_TABLE = with_barrier(gs.PRICE_TABLE)
# 情境配息表（範本規格 §4.3）：固定列沒有 `× n / N`，區間累計列有
SCENARIO_COUPON = rf"=({AMOUNT})({CCY})×{gs.PCT}/12(?:×\d+/\d+)?="
VARIANT = gs.Variant(PRICE_TABLE, scenario_coupon=SCENARIO_COUPON, pricing_articles=(14, 15), skip_annualized=(3,))
SCENARIOS = (1, 2, 3, 4)
# 配息表每一列（TextIndex separate_digits：相鄰兩行都是數字時中間補 `|`）：觀察期間 `a-b` 或 `a`，接固定列或區間累計列
ROW = re.compile(
    r"(?P<first>\d+)(?:-(?P<last>\d+))?(?:"
    rf"N/AN/A每單位面額×配息率=(?P<fd>{AMOUNT})(?P<fc>{CCY})×(?P<fr>{RATE})%/12=(?P<fa>{AMOUNT})(?P=fc)"
    rf"|\|\d+\|\d+每單位面額×配息率×應計基準=(?P<ad>{AMOUNT})(?P<ac>{CCY})×(?P<ar>{RATE})%/12"
    rf"×(?P<n>\d+)/(?P<N>\d+)=(?P<aa>{AMOUNT})(?P=ac))"
)
TABLE_HEAD = "觀察期間nN每單位各觀察期間之配息金額"  # 配息表表頭（去空白）
TABLE_ENDS = ("綜上所述", "表現最差之連結標的")  # 配息表之後的段落（情境 4 先接表現最差標的的價格）
TOTAL = re.compile(rf"\+({AMOUNT}){CCY}\)×\d+/")  # 總報酬率算式裡的配息總額（最後一個加數）
EXIT = re.compile(r"自動提前出場事件已於觀察期間\((\d+)\)內")


class Place(NamedTuple):
    """保證期數 g 的一個出處：位置與讀出的 g。"""

    where: str
    value: ParsedField


@dataclass(frozen=True)
class Row:
    """情境配息表的一列：觀察期間 first～last；固定列 `n`、`N` 是 None。"""

    first: int
    last: int
    denomination: Decimal
    rate: Decimal  # 年利率
    n: int | None
    total_days: int | None
    amount: Decimal
    lines: tuple[Line, ...]

    @property
    def fixed(self) -> bool:
        return self.n is None

    @property
    def periods(self) -> int:
        return self.last - self.first + 1


@dataclass(frozen=True)
class ScenarioTable:
    """一個情境的配息表、總報酬率算式的配息總額與情境 2 文字寫的出場期；讀不到時 `problem` 是說明。"""

    scenario: int
    rows: tuple[Row, ...]
    total: Decimal | None
    exit_period: int | None
    lines: tuple[Line, ...]
    problem: str = ""


# ---------------------------------------------------------------- 辨識


def name_problems(zh: str, en: str) -> list[str]:
    """名稱條件（範本規格 §8 條件 2）：中文名稱有 `區間累計配息` 或英文名稱有 DACN 名稱（去空白）。"""
    if has_mark(zh, en):
        return []
    return [f"第 1、2 項商品名稱沒有「{NAME_ZH_MARK}」或「{NAME_EN_MARK}」"]


def has_mark(zh: str, en: str) -> bool:
    return NAME_ZH_MARK in zh or squash(NAME_EN_MARK) in en


def is_accrual(art14: str) -> bool:
    """商品家族（範本規格 §8 條件 3）：第 14 項的 n 比應計執行價格。"""
    return re.search(N_DEF, art14) is not None


def _article(doc: Document, n: int) -> TextIndex:
    return TextIndex(doc.span_lines(doc.articles(1).get(n)))


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §8）：GS 說明書骨架與名稱成立、商品家族成立後，現行版特徵全部成立才是本範本；名稱成立的文件
    停在本範本（不退回 FCN 範本）。"""
    base = gs.detect(lines, name_problems)
    doc = gs.document(lines)
    failed = list(base.failed)
    art14 = _article(doc, 14)
    if not is_accrual(art14.text):
        failed.append("第 14 項沒有比應計執行價格的「n」定義")
    if failed:
        return DetectionResult(False, failed, base.evidence, claimed=has_mark(*gs.names(lines)))
    missing = version_problems(doc, art14)
    if missing:
        return DetectionResult(False, missing, base.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], base.evidence)


def version_problems(doc: Document, art14: TextIndex) -> list[str]:
    """現行版特徵（範本規格 §8 條件 4）中不成立的項目。"""
    out = []
    if not re.search(FORMULA, _article(doc, 9).text):
        out.append("第 9 項 (1) 的 (a)、(b) 兩款寫法和現行版不同")
    out += ms_dacn.missing_wordings(art14.text, WORDINGS, "")
    if not has_barrier_column(gs.price_region(doc.span_lines(doc.articles(1).get(15)))):
        out.append(f"第 15 項價格表沒有「{BARRIER_HEAD}(i)(初始參考價格(i)之X%)」欄")
    if "N/AN/A每單位面額×配息率=" not in _article(doc, 17).text:
        out.append("第 17 項情境配息表沒有 `N/A` 固定列")
    return out


def has_barrier_column(region: Sequence[Line]) -> bool:
    """價格表範圍裡有應計執行價格欄的欄頭（表頭一格拆成多行，只看開頭「應計執行」）。表讀不出或欄頭沒有 % 不在這裡判，
    由規則 `doc.accrual_strike`／`iis.accrual_strike` 轉人工覆核（核對規則 §3.4）。"""
    return BARRIER_HEAD[:4] in TextIndex(region).text


# ---------------------------------------------------------------- 讀出


def read(lines: Sequence[Line]) -> gs.GsTermSheet:
    """照 GS FCN 讀出（`VARIANT`）後，加讀 DACN 的欄位（範本規格 §3）。"""
    base = gs.read(lines, VARIANT)
    doc = base.document
    f = dict(base.fields)
    art9, art14 = _article(doc, 9), _article(doc, 14)
    places = [*_guaranteed(art9, "第一章第 9 項 (1)"), *_guaranteed(art14, "第一章第 14 項")]
    f["coupon_guaranteed_periods"] = places[0].value
    f["guaranteed_places"] = ParsedField.present("guaranteed_places", tuple(places[1:]), [])
    f["coupon_barrier_pct"] = barrier(art14)
    f["scenario_tables"] = ParsedField.present(
        "scenario_tables", scenario_tables(doc.span_lines(doc.articles(1).get(17))), []
    )
    return replace(base, fields=f)


def g_pair(ti: TextIndex, pattern: str, name: str, note: str) -> tuple[ParsedField, ParsedField]:
    """`(a)就t <= g`、`(b)就t > g` 兩款的 g（`pattern` 第 1、2 組；說明書與投資人須知共用）；找不到或有多處時兩個都
    讀不到（說明 `note`）。"""
    hit = one(hits(ti, pattern, lambda m: m))
    if hit is None:
        missing = ParsedField.missing(name, note)
        return missing, missing
    m = hit.value
    a, b = (ParsedField.present(name, int(m[k]), ti.lines_for(m.start(k), m.end(k))) for k in (1, 2))
    return a, b


def _guaranteed(ti: TextIndex, where: str) -> list[Place]:
    note = f"{where}找不到或有多處「(a)就t <= g之觀察期間(t)…(b)就t > g之觀察期間(t)…」"
    a, b = g_pair(ti, FORMULA, "coupon_guaranteed_periods", note)
    return [Place(f"{where} (a)", a), Place(f"{where} (b)", b)]


def barrier(art14: TextIndex) -> ParsedField:
    """配息門檻 % = 第 14 項應計執行價格定義的 %（範本規格 §4.1）；證據附 n 定義。"""
    hit = one(hits(art14, BARRIER_DEF, lambda m: Decimal(m[1])))
    if hit is None:
        return ParsedField.missing(
            dacn.FIELD, "第一章第 14 項找不到或有多處「「應計執行價格(i)」:…初始參考價格(i)之X%」"
        )
    definition = [ln for x in hits(art14, N_DEF, lambda m: m) for ln in x.lines]
    return ParsedField.present(dacn.FIELD, hit.value, [*definition, *hit.lines])


def scenario_tables(art17: list[Line]) -> tuple[ScenarioTable, ...]:
    """情境 1～4 的配息表（範本規格 §4.3、§5）。"""
    ti = TextIndex(art17, separate_digits=True)
    starts = [ti.text.find(f"情境{k}:") for k in (*SCENARIOS, 5)]
    out = []
    for i, k in enumerate(SCENARIOS):
        a, b = starts[i], starts[i + 1]
        if a < 0 or b < a:
            out.append(ScenarioTable(k, (), None, None, (), f"第一章第 17 項找不到情境 {k}"))
            continue
        out.append(_table(ti, k, a, b))
    return tuple(out)


def _table(ti: TextIndex, k: int, a: int, b: int) -> ScenarioTable:
    text = ti.text[a:b]
    lines = tuple(ti.lines_for(a, b))
    exit_m = EXIT.search(text)
    exit_period = int(exit_m[1]) if exit_m else None
    head = text.find(TABLE_HEAD)
    ends = [i for i in (text.find(w, head) for w in TABLE_ENDS) if i >= 0] if head >= 0 else []
    close = min(ends, default=-1)
    if head < 0 or close < 0:
        return ScenarioTable(k, (), None, exit_period, lines, f"第一章第 17 項情境 {k} 找不到配息表")
    body_at = head + len(TABLE_HEAD)
    body = text[body_at:close]
    rows, at = [], 0
    for m in ROW.finditer(body):
        if m.start() != at:
            break
        rows.append(_row(ti, a + body_at, m))
        at = m.end()
    total = TOTAL.search(text, close)
    problem = ""
    if not rows or at != len(body):
        problem = f"第一章第 17 項情境 {k} 配息表有讀不出的列"
    elif total is None:
        problem = f"第一章第 17 項情境 {k} 總報酬率算式讀不到配息總額"
    return ScenarioTable(k, tuple(rows), dec(total[1]) if total else None, exit_period, lines, problem)


def _row(ti: TextIndex, offset: int, m: re.Match[str]) -> Row:
    first = int(m["first"])
    last = int(m["last"]) if m["last"] else first
    lines = tuple(ti.lines_for(offset + m.start(), offset + m.end()))
    if m["fd"] is not None:
        return Row(first, last, dec(m["fd"]), Decimal(m["fr"]), None, None, dec(m["fa"]), lines)
    return Row(first, last, dec(m["ad"]), Decimal(m["ar"]), int(m["n"]), int(m["N"]), dec(m["aa"]), lines)

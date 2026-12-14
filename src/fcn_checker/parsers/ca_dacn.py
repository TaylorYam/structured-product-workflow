"""CA DACN 中文產品說明書（docs/checker/templates/ca-zh-dacn.md，workflow #600）。

版面、封面、第一章條號、配息表、KO、KI、價格表、第二～四章同 CA FCN 說明書（parsers/ca.py），照它讀出後再加讀：配息門檻
（第 9 項價格表 `執行價/配息觸發價` 表頭 %，n 比配息觸發價）、第 9 項 (a) 的保證期數 g 與區間累積期別 a~N、第 16 項基本
假設的固定／區間累積配息率、情境二、三的固定配息行、區間累積配息行與累積配息。說明書沒有年利率（`coupon_pa_pct` 交
absent，月配息率與情境一平均年化報酬率改比參考條件表）。

依第 9 項 (a) `區間累積配息金額…x(n/N)` 與比配息觸發價的 n 定義辨識商品家族（CA FCN KO 每日型也有 n/N，但沒有這兩段），
名稱另當條件（`區間計息`／`Range Accrual Autocall Note`）；只支援現行版：認得出是 CA DACN、但現行版特徵任一項不成立時，
辨識交出「不支援的範本版本」（範本規格 §2、§8）。版本只看寫法、不看交易日。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, NamedTuple

from .. import standard_fields
from ..schema import DetectionResult, Line, ParsedField
from ..standard_fields import ScenarioParam
from ..text import squash
from . import ca, dacn
from .common import dec
from .layout import Document, TextIndex

TEMPLATE_ID = "ca-zh-dacn-pd"
PARSER_VERSION = "1"
OLD_VERSION = "CA DACN 說明書的寫法和現行版不同"
NAME_ZH_MARK = "計價區間計息自動提前出場結構型商品(無擔保)(不保本)"
NAME_EN_MARK = "RangeAccrualAutocallNote"
# 本家族的標記（封面名稱）：有標記的文件停在本範本、不退回其他 CA 範本（#436）
MARKS = ("區間計息", "RangeAccrual")
PCT = ca.PCT
EQ = ca.EQ
AMOUNT = r"([\d,]+(?:\.\d+)?)"
RANGE = r"(\d+)[~\-－～](\d+)"
# 第 9 項 (a)（範本規格 §1.1，去空白）：第 2 段的期別、第 3 段的區間累積期別
GUARANTEED = r"固定配息金額：於配息期\(([^)]{1,8})\)，每單位（張）商品面額x「配息率」；"
GUARANTEED_PERIODS = {"1": 1}  # `於配息期(1)` → g = 1；其他寫法沒有樣本（範本規格 §3）
ACCRUAL = r"區間累積配息金額：於配息期\(" + RANGE + r"\)，每單位（張）商品面額x「配息率」x\(n/N\)"
N_DEF = (
    "n：於配息期(i)的區間累積配息觀察期間，所有連結標的之收盤價等於或高於其配息觸發價且未發生「中斷日」之預定交易日總數"
)
AFTER_KO = "若發生自動提前出場事件，則該配息金額僅計算至該自動提前出場觀察日，其後無任何配息金額給付。"
BIG_N_DEF = "N：於配息期(i)，配息期(i-1)結束日期（不含）至配息期(i)結束日(含)，未發生「中斷日」之預定交易日總數"
# 商品家族（範本規格 §8 條件 3）：區間累積配息 x(n/N)，且 n 數的是收盤價等於或高於配息觸發價的預定交易日
FAMILY = (
    r"區間累積配息金額：於配息期\([^)]{1,8}\).{0,40}?x\(n/N\)",
    r"n：.{0,40}?所有連結標的之收盤價等於或高於其配息觸發價.{0,30}?之預定交易日總數",
)
WORDINGS = (  # 現行版第 9 項 (a) 的六段（範本規格 §1.1，依序）
    ("(a) 開頭", r"\(a\)「配息金額」：於各配息期\(i\)[:：]"),
    ("固定配息金額", GUARANTEED),
    ("區間累積配息金額", ACCRUAL),
    ("n 定義", re.escape(N_DEF)),
    ("提前出場後不計息", re.escape(AFTER_KO)),
    ("N 定義", re.escape(BIG_N_DEF)),
)
STRIKE_HEAD = "執行價/配息觸發價"  # 第 9 項 (2) 價格表執行價欄表頭（範本規格 §4.1）
# 第 16 項基本假設配息率（範本規格 §3）：g、固定配息 X、a~N、區間累積配息 X
ASSUMED = r"配息率：第(\d+)個配息期：固定配息" + PCT + r"；第" + RANGE + r"個配息期：區間累積配息" + PCT + r"x\(n/N\)"
# 情境價格表在基本假設 N 定義（最後一段）所在的行之後
TABLE_START = "結束日(含)，未發生「中斷日」之預定交易日總數"
# 情境二、三（範本規格 §4.3，去空白）：固定配息行（各組同 `ca.SCENARIO_COUPON`：期數、X、面額、X）、區間累積配息行、累積配息
FIXED = rf"第(\d+)個月固定配息金額{EQ}每單位面額×{PCT}{EQ}([\d,]+)×{PCT}{EQ}"
FIXED_LINE = FIXED + AMOUNT + ca.CCY
ACCRUAL_LINE = (
    rf"第{RANGE}個月區間累積配息金額{EQ}每單位面額×{PCT}×\((\d+)/(\d+)\){EQ}([\d,]+)×{PCT}{EQ}" + AMOUNT + ca.CCY
)
TOTAL_LINE = rf"(?<!區間)累積配息金額{EQ}" + AMOUNT + ca.CCY
CALC_SCENARIOS = ("二", "三")  # 有區間累積配息行的情境

PRICE_TABLE = ca.PRICE_TABLE
VARIANT = ca.Variant(
    PRICE_TABLE,
    scenarios=ca.ScenarioWording(
        table_start=TABLE_START, annual=False, later_coupon=FIXED, later_months=False, annualized=(1,)
    ),
)


@dataclass(frozen=True)
class ScenarioCalc:
    """情境二或三的算式（各行讀不到時該行的欄位不 ok）。"""

    where: str
    # 值是 `dacn.CouponRow`：固定配息行「第 g 個月固定配息金額 ＝每單位面額 × X%＝面額 × X%＝A」（第 1～g 期，`pct` 是第二個 X）、
    # 區間累積配息行「第 a~N 個月區間累積配息金額 ＝每單位面額 × X%×(n/M)＝面額 × Y%＝ B」（`pct` 是 Y）
    fixed: ParsedField
    accrual: ParsedField
    total: ParsedField
    lines: tuple[Line, ...]


class Place(NamedTuple):
    """重複寫出的期別（保證期數 g 或區間累積期別 (a, N)）的一處。"""

    where: str
    value: ParsedField


# ---------------------------------------------------------------- 辨識


def _article(doc: Document, n: int) -> list[Line]:
    return doc.span_lines(doc.articles(1).get(n)) if 1 in doc.chapters else []


def name_problems(zh: str | None, en: str | None) -> list[str]:
    """DACN 的名稱條件（範本規格 §8 條件 2）。"""
    issuer = squash(ca.ISSUER)
    return [
        message
        for ok, message in (
            (
                zh is not None and zh.startswith(issuer) and NAME_ZH_MARK in zh,
                f"封面商品中文名稱不是以「{ca.ISSUER}」開頭或沒有「{NAME_ZH_MARK}」",
            ),
            (
                en is not None and en.startswith(issuer) and NAME_EN_MARK in en,
                f"封面商品英文名稱不是以「{ca.ISSUER}」開頭或沒有「Range Accrual Autocall Note」",
            ),
        )
        if not ok
    ]


def is_accrual(text: str) -> bool:
    """商品家族（區間計息，範本規格 §8 條件 3）：`text` 是去空白的第 9 項 (a)（或投資人須知收益分配事項）。"""
    return all(re.search(p, text) for p in FAMILY)


def has_mark(zh: str | None, en: str | None) -> bool:
    return any(m in (zh or "") or m in (en or "") for m in MARKS)


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §8）：CA 骨架與 DACN 名稱（條件 1、2）、區間計息家族（條件 3）都成立後，現行版特徵全部成立才是
    本範本，缺任一項 → 不支援的範本版本。封面名稱有 `區間計息`／`Range Accrual` 的文件停在本範本。"""
    base = ca.detect(lines, name_problems)
    doc = ca.document(lines)
    zh, en = ca.cover_names(TextIndex(doc.before_chapter1()).text)
    claimed = has_mark(zh, en)
    if not base.matched:
        return DetectionResult(False, base.failed, base.evidence, claimed=claimed)
    art9 = TextIndex(_article(doc, 9)).text
    if not is_accrual(art9):
        why = "第 9 項 (a) 沒有「區間累積配息金額：於配息期(…)…x (n/N)」與比「配息觸發價」的 n 定義"
        return DetectionResult(False, [why], base.evidence, claimed=claimed)
    missing = dacn.missing_wordings(art9, WORDINGS, "第 9 項 (a) ")
    if STRIKE_HEAD not in art9:
        missing.append(f"第 9 項 (2) 價格表的執行價欄表頭不是「{STRIKE_HEAD}」")
    if re.search(ASSUMED, TextIndex(_article(doc, 16)).text) is None:
        missing.append(
            "第 16 項基本假設的配息率不是「第1 個配息期：固定配息X%；第a~N 個配息期：區間累積配息X% x (n/N)」"
        )
    if missing:
        return DetectionResult(False, missing, base.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], base.evidence)


# ---------------------------------------------------------------- 讀出


class Miss(NamedTuple):
    """`_unique` 沒有恰好一處：說明與多處時各處的行（找不到時是空的）。"""

    note: str
    lines: list[Line]

    def field(self, name: str) -> ParsedField:
        """找不到為缺漏、多處為不合法（同 `ca._one_match`）。"""
        return ParsedField.invalid(name, self.lines, self.note) if self.lines else ParsedField.missing(name, self.note)


def _unique(ti: TextIndex, pattern: str, what: str, lo: int = 0, hi: int | None = None) -> re.Match[str] | Miss:
    """`ti.text[lo:hi]` 裡 `pattern` 恰好一處時回傳比對結果，否則回傳 `Miss`。"""
    end = len(ti.text) if hi is None else hi
    hits = [m for m in ti.finditer(pattern) if lo <= m.start() < end]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        return Miss(f"{what}找不到已知寫法", [])
    return Miss(f"{what}有 {len(hits)} 處", [ln for m in hits for ln in ti.lines_for(m.start(), m.end())])


def _field(ti: TextIndex, name: str, hit: re.Match[str] | Miss, build: Callable[[re.Match[str]], Any]) -> ParsedField:
    """`_unique` 的結果 → 欄位：找不到為缺漏、多處為不合法。"""
    if isinstance(hit, Miss):
        return hit.field(name)
    return ParsedField.present(name, build(hit), ti.lines_for(hit.start(), hit.end()))


def guaranteed(ti: TextIndex, name: str, where: str) -> ParsedField:
    """`固定配息金額：於配息期(1)` → 保證期數 g = 1；其他期別寫法沒有樣本 → 讀不到（範本規格 §3；投資人須知共用）。"""
    hit = _unique(ti, GUARANTEED, f"{where}「固定配息金額：於配息期(…)」")
    if isinstance(hit, Miss):
        return hit.field(name)
    lines = ti.lines_for(hit.start(), hit.end())
    g = GUARANTEED_PERIODS.get(hit[1])
    if g is None:
        return ParsedField.invalid(name, lines, f"{where}「於配息期({hit[1]})」的保證期數寫法沒有樣本")
    return ParsedField.present(name, g, lines)


def accrual_periods(ti: TextIndex, name: str, where: str) -> ParsedField:
    """`區間累積配息金額：於配息期(a~N)` → (a, N)（`~`、`-` 都接受；投資人須知共用）。"""
    hit = _unique(ti, ACCRUAL, f"{where}「區間累積配息金額：於配息期(a~N)…x (n/N)」")
    return _field(ti, name, hit, lambda m: (int(m[1]), int(m[2])))


def barrier(art9: list[Line], strike: ParsedField) -> ParsedField:
    """配息門檻 % = 價格表 `執行價/配息觸發價` 表頭 %（n 比配息觸發價，範本規格 §4.1）；證據附 n 定義。"""
    ti = TextIndex(art9)
    p = ti.text.find(N_DEF)
    definition = ti.lines_for(p, p + len(N_DEF)) if p >= 0 else []
    return dacn.barrier_from_strike(definition, strike)


def _fixed(m: re.Match[str]) -> dacn.CouponRow:
    """「第 g 個月固定配息金額」→ 第 1～g 期（`periods` = g）。"""
    return dacn.CouponRow(
        first=1,
        last=int(m[1]),
        fixed=True,
        rate=Decimal(m[2]),
        denomination=dec(m[3]),
        pct=Decimal(m[4]),
        amount=dec(m[5]),
    )


def _accrual(m: re.Match[str]) -> dacn.CouponRow:
    return dacn.CouponRow(
        first=int(m[1]),
        last=int(m[2]),
        fixed=False,
        rate=Decimal(m[3]),
        days=int(m[4]),
        total_days=int(m[5]),
        denomination=dec(m[6]),
        pct=Decimal(m[7]),
        amount=dec(m[8]),
    )


def _scenario_bounds(ti: TextIndex) -> list[tuple[str, int, int]] | None:
    """情境二、三的範圍（情境分析二～三、※請注意）；找不到或順序不對時 None。"""
    marks = [ti.text.find(f"情境分析{k}：") for k in ("一", *CALC_SCENARIOS)]
    end = ti.text.find(ca.SCENARIO_END, max(marks)) if min(marks) >= 0 else -1
    bounds = [*marks, end]
    if min(bounds) < 0 or bounds != sorted(bounds):
        return None
    return [(k, bounds[i + 1], bounds[i + 2]) for i, k in enumerate(CALC_SCENARIOS)]


def _article16(fields: dict[str, ParsedField], art16: list[Line]) -> None:
    """第 16 項：基本假設配息率（兩個 X、g、a~N）、情境二、三的固定配息行、區間累積配息行、累積配息（範本規格 §4.3）。
    重複寫出的 X 與面額併入共用情境規則的 `scenario_params`；g、a~N 交 `scenario_guaranteed_periods`、
    `scenario_accrual_periods`，算式交 `scenario_calcs`。"""
    ti = TextIndex(art16)
    where = "第 16 項基本假設"
    assumed = _unique(ti, ASSUMED, f"{where}配息率")
    params: list[ScenarioParam] = []
    g_places: list[Place] = []
    range_places: list[Place] = []

    def group(name: str, n: int, convert: Callable[[str], Any]) -> ParsedField:
        return _field(ti, name, assumed, lambda m: convert(m[n]))

    params += [
        ScenarioParam("scenario_monthly_coupon", f"{where}固定配息的", group("assumed_fixed_pct", 2, Decimal)),
        ScenarioParam("scenario_monthly_coupon", f"{where}區間累積配息的", group("assumed_accrual_pct", 5, Decimal)),
    ]
    g_places.append(Place(f"{where}「第g 個配息期：固定配息」", group("assumed_guaranteed", 1, int)))
    range_places.append(
        Place(
            f"{where}「第a~N 個配息期：區間累積配息」",
            _field(ti, "assumed_accrual_periods", assumed, lambda m: (int(m[3]), int(m[4]))),
        )
    )
    calcs: list[ScenarioCalc] = []
    bounds = _scenario_bounds(ti)
    for k, lo, hi in bounds or ():
        place = f"第一章第 16 項情境分析{k}"
        fixed = _field(ti, f"scenario_fixed_{k}", _unique(ti, FIXED_LINE, f"{place}固定配息金額行", lo, hi), _fixed)
        accrual = _field(
            ti, f"scenario_accrual_{k}", _unique(ti, ACCRUAL_LINE, f"{place}區間累積配息金額行", lo, hi), _accrual
        )
        total = _field(
            ti, f"scenario_total_{k}", _unique(ti, TOTAL_LINE, f"{place}累積配息金額", lo, hi), lambda m: dec(m[1])
        )
        calcs.append(ScenarioCalc(place, fixed, accrual, total, tuple(ti.lines_for(lo, lo + 1))))
        g_places.append(
            Place(f"{place}「第 g 個月固定配息金額」", replace(fixed, value=fixed.value.periods) if fixed.ok else fixed)
        )
        range_places.append(
            Place(
                f"{place}「第 a~N 個月區間累積配息金額」",
                replace(accrual, value=(accrual.value.first, accrual.value.last)) if accrual.ok else accrual,
            )
        )
        line = f"{place}區間累積配息金額"
        params += [
            ScenarioParam(
                "scenario_monthly_coupon",
                f"{line}「每單位面額 × X%×(n/M)」的",
                replace(accrual, value=accrual.value.rate) if accrual.ok else accrual,
            ),
            ScenarioParam(
                "scenario_denomination",
                f"{line}算式的",
                replace(accrual, value=_whole(accrual.value.denomination)) if accrual.ok else accrual,
            ),
        ]
    if bounds is None:
        fields["scenario_calcs"] = ParsedField.missing("scenario_calcs", "第 16 項找不到情境分析一～三或順序不對")
    else:
        fields["scenario_calcs"] = ParsedField.present(
            "scenario_calcs", tuple(calcs), [ln for c in calcs for ln in c.lines]
        )
    fields["scenario_guaranteed_places"] = ParsedField.present("scenario_guaranteed_places", tuple(g_places), [])
    fields["scenario_accrual_places"] = ParsedField.present("scenario_accrual_places", tuple(range_places), [])
    base = fields["scenario_params"]
    fields["scenario_params"] = standard_fields.occurrences("scenario_params", [*base.value, *params])


def _whole(x: Decimal) -> int | Decimal:
    """面額：整數值交 int（同 `common.number`，共用情境規則和第 6 項面額比）。"""
    return int(x) if x == x.to_integral_value() else x


def read(lines: Sequence[Line]) -> ca.CaTermSheet:
    """照 CA FCN 讀出（情境寫法換成 DACN 的，`VARIANT`），再加讀配息門檻、保證期數、區間累積期別與第 16 項的 DACN 寫法。"""
    ts = ca.read(lines, VARIANT)
    doc = ts.document
    fields = dict(ts.fields)
    art9 = _article(doc, 9)
    ti9 = TextIndex(art9)
    fields[dacn.FIELD] = barrier(art9, fields["strike_pct"])
    fields[dacn.GUARANTEED] = guaranteed(ti9, dacn.GUARANTEED, "第 9 項 (a) ")
    fields["accrual_periods"] = accrual_periods(ti9, "accrual_periods", "第 9 項 (a) ")
    _article16(fields, _article(doc, 16))
    return replace(ts, fields=fields)

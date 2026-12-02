"""JPM DACN 中文產品說明書（docs/checker/templates/jpm-zh-dacn.md，workflow #643）：封面、第 I 部分 26 條、標的表、日期表、
KO／KI 寫法與第 II 部分以後同 JPM FCN 說明書（parsers/jpm.py），先照它讀出（`jpm.Variant`：情境配息算式寫
`第a~b個配息金額`、可多 `x n/N`，情境不交平均年化報酬率），再讀 DACN 的欄位：第 8 項配息公式的保證期數 g 與區間配息期別、
配息門檻（N1 定義比的是執行價 → 執行價 %）、第 15 項情境 (i)～(iii) 的配息算式。

名稱（`連結股權區間配息`／`Callable Range Accrual Coupon Note`）或第 8 項 `N1/N2` 成立就停在本範本（#436）；商品家族看第 8 項
N1 定義比 `執行價`；只支援現行版：認得出是 JPM DACN、但現行版特徵任一項不成立時，辨識交出「不支援的範本版本」（範本規格
§8）。版本只看寫法、不看交易日（workflow #409）。JPM 另有連結利率的 Range Accrual（RA，不是 ELN、不做）：名稱沒有
`Link to Equity Securities`、第 8 項沒有比執行價的 N1 定義，不會辨識成本範本。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from ..schema import DetectionResult, Line, ParsedField
from ..text import squash
from . import dacn, jpm, money
from .common import dec
from .layout import TextIndex

TEMPLATE_ID = "jpm-zh-dacn-pd"
PARSER_VERSION = "1"
OLD_VERSION = "JPM DACN 說明書的寫法和現行版不同"
NAME_ZH_MARK = "連結股權區間配息"
NAME_EN_BODY = "Link to Equity Securities Callable Range Accrual Coupon Note"
FAMILY_MARK = "xN1/N2"  # 第 8 項區間配息公式（有它就停在本範本，#436）
RATE = r"(\d+(?:\.\d+)?)%"
CCY = money.CURRENCY


def loose(text: str) -> str:
    """固定寫法 → 樣式：括號全半形都可以（樣本混用 `(t)（含）`）。"""
    return "".join("[(（]" if c in "(（" else "[)）]" if c in ")）" else re.escape(c) for c in text)


# 第 8 項配息公式（範本規格 §2.1；去空白）：第 1 組 g（只寫 `第1個` 時沒有）、第 2 組年利率、第 3、4 組區間配息的第一期與最後一期
FORMULA = (
    rf"第1(?:~(\d+))?個配息金額：每單位面額x{RATE}x1/12"
    rf"第(\d+)(?:~(\d+))?個配息金額：每單位面額x\d+(?:\.\d+)?%x1/12xN1/N2"
)
# 多標的與單一標的的兩種寫法（範本規格 §2.1 第 3、4、6、8 段）
_ALL = "(?:" + loose("所有連結標的(i)之股票收盤價均") + "|" + loose("連結標的之股票收盤價") + ")"
_STRIKE = loose("大於或等於執行價") + "(?:" + loose("(i)") + ")?" + loose("之觀察日天數。")
N1_DEF = loose("N1：觀察期間(t)中，") + _ALL + _STRIKE
N2_DEF = loose("N2：觀察期間(t)中，") + "(?:所有)?" + loose("連結標的之觀察日天數。")
KO_COUPON = r"自動提前出場配息金額：每單位面額x\d+(?:\.\d+)?%x1/12xn/N2"
SMALL_N_DEF = loose("n：觀察期間(t)中，自觀察期間起始日(t)（含）始，至自動提前出場日（含）止，") + _ALL + _STRIKE
PERIOD_DEF = loose(
    "觀察期間：就任一配息支付日(t)而言，自其對應之觀察期間起始日(t)(含)起，至觀察期間終止日(t)(含)之期間。"
)
DAY_DEF = loose("觀察日：對") + "(?:所有)?" + loose("連結標的而言") + "均?" + loose("為預訂交易日且非為中斷日之日。")
NO_DOUBLE = loose("為免疑義，若自動提前出場事件發生於觀察期間(t)相對應之配息支付日，將不再給付上述配息金額。")
# 第 8 項依序出現的寫法（範本規格 §2.1）
WORDINGS = (
    ("第 8 項配息公式（第1個、第a~T個配息金額）", FORMULA),
    ("第 8 項 N1 定義", N1_DEF),
    ("第 8 項 N2 定義", N2_DEF),
    ("第 8 項自動提前出場配息金額", KO_COUPON),
    ("第 8 項 n 定義", SMALL_N_DEF),
    ("第 8 項觀察期間定義", PERIOD_DEF),
    ("第 8 項觀察日定義", DAY_DEF),
    ("第 8 項「為免疑義」句（出場當期不另付配息）", NO_DOUBLE),
)
# 第 15 項情境配息算式（範本規格 §2.2；去空白）：固定列 `第1個配息金額 = D x Y% x 1/12 = A`、區間配息列另乘 `x n/N`
SCENARIO_COUPON = rf"第\d+(?:~\d+)?個配息金額={money.NUMBER}{CCY}x{RATE}x1/12(?:x\d+/\d+)?="
ROW = re.compile(
    r"第(?P<first>\d+)(?:~(?P<last>\d+))?個配息金額="
    rf"(?P<d>{money.NUMBER})(?P<c>{CCY})x(?P<r>\d+(?:\.\d+)?)%x1/12(?:x(?P<n>\d+)/(?P<N>\d+))?="
    rf"(?P<a>{money.NUMBER})(?P=c)"
)
VARIANT = jpm.Variant(
    scenario_coupon=SCENARIO_COUPON,
    principal={
        **jpm.SCENARIO_PRINCIPAL,
        "每次配息金額的本金": (
            "scenario_principal",
            "配息金額算式的",
            rf"第\d+(?:~\d+)?個配息金額=({money.NUMBER}){CCY}",
        ),
    },
    annualized=(),
)


@dataclass(frozen=True)
class Row:
    """情境的一行配息算式：第 first～last 期；固定列 `n`、`total_days` 是 None。"""

    first: int
    last: int
    denomination: Decimal
    currency: str
    rate: Decimal  # 年利率
    n: int | None
    total_days: int | None
    amount: Decimal
    lines: tuple[Line, ...]

    @property
    def fixed(self) -> bool:
        return self.n is None


@dataclass(frozen=True)
class Scenario:
    """情境 (i)～(iii) 之一的配息算式（依出現順序）；讀不到時 `problem` 是說明。"""

    number: int  # 1～3
    case: str  # 錯訊用：情境 (i)
    rows: tuple[Row, ...]
    lines: tuple[Line, ...]
    problem: str = ""


# ---------------------------------------------------------------- 辨識


def has_mark(zh: str, en: str) -> bool:
    return NAME_ZH_MARK in zh or squash(NAME_EN_BODY) in en


def name_problems(zh: str, en: str) -> list[str]:
    """名稱條件（範本規格 §8 條件 2）：`摩根大通` 開頭且有 `連結股權區間配息`；英文 `JPMorgan` 開頭、有 DACN 名稱。"""
    out = jpm.name_problems(zh, en, NAME_EN_BODY)
    if NAME_ZH_MARK not in zh:
        out.append(f"商品中文名稱沒有「{NAME_ZH_MARK}」")
    return out


def is_accrual(art8: str) -> bool:
    """商品家族（範本規格 §8 條件 3）：第 8 項有比執行價的 N1 定義與 `x N1/N2` 配息公式。"""
    return FAMILY_MARK in art8 and re.search(N1_DEF, art8) is not None


def _article(doc, n: int) -> TextIndex:
    return TextIndex(doc.span_lines(doc.articles(1).get(n)))


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §8）：JPM 說明書骨架與名稱成立、商品家族成立後，現行版特徵全部成立才是本範本；名稱或第 8 項
    `x N1/N2` 成立的文件停在本範本（不退回 FCN 範本）。"""
    base = jpm.detect(lines, name_problems)
    doc = jpm.document(lines)
    art8 = _article(doc, 8).text
    failed = list(base.failed)
    if not is_accrual(art8):
        failed.append("第 8 項沒有比執行價的「N1」定義與「x N1/N2」配息公式")
    if failed:
        claimed = has_mark(*jpm.cover_names(lines)) or FAMILY_MARK in art8
        return DetectionResult(False, failed, base.evidence, claimed=claimed)
    missing = version_problems(doc, art8)
    if missing:
        return DetectionResult(False, missing, base.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], base.evidence)


def version_problems(doc, art8: str) -> list[str]:
    """現行版特徵（範本規格 §8 條件 5）中不成立的項目。"""
    out = dacn.missing_wordings(art8, WORDINGS, "")
    if not re.search(r"第1(?:~\d+)?個配息金額=", _article(doc, 15).text):
        out.append("第 15 項情境沒有「第1個配息金額 = …」算式")
    return out


# ---------------------------------------------------------------- 讀出


def read(lines: Sequence[Line]) -> jpm.JpmTermSheet:
    """照 JPM FCN 讀出（`VARIANT`）後，加讀 DACN 的欄位（範本規格 §3）。"""
    base = jpm.read(lines, VARIANT)
    doc = base.document
    f = dict(base.fields)
    t8 = _article(doc, 8)
    f["coupon_guaranteed_periods"], f["accrual_range"] = formula(t8, "第 I 部分第 8 項", "coupon_guaranteed_periods")
    f[dacn.FIELD] = barrier(t8, f["strike_pct"], "第 I 部分第 8 項")
    f["scenario_coupons"] = ParsedField.present(
        "scenario_coupons", scenarios(doc.span_lines(doc.articles(1).get(15))), []
    )
    return replace(base, fields=f)


def formula(ti: TextIndex, where: str, name: str) -> tuple[ParsedField, ParsedField]:
    """配息公式（說明書第 8 項、投資人須知收益分配事項共用）：保證期數 g（`第1個` → 1、`第1~g個` → g）與區間配息的期別
    （`第a~T個` → (a, T)；只寫 `第a個` 時 T = a）。找不到或有多處時兩個都讀不到。"""
    found = list(ti.finditer(FORMULA))
    if len(found) != 1:
        note = f"{where}配息公式（第1個配息金額、第a~T個配息金額 x N1/N2）缺漏、重複或不在範本規格內"
        return ParsedField.missing(name, note), ParsedField.missing("accrual_range", note)
    m = found[0]
    lns = ti.lines_for(m.start(), m.end())
    g = ParsedField.present(name, int(m[1]) if m[1] else 1, lns)
    first = int(m[3])
    return g, ParsedField.present("accrual_range", (first, int(m[4]) if m[4] else first), lns)


def barrier(ti: TextIndex, strike: ParsedField, where: str) -> ParsedField:
    """配息門檻 % = 執行價 %（N1 定義比的是執行價，範本規格 §4.1）；證據掛 N1 定義與執行價的出處。"""
    found = list(ti.finditer(N1_DEF))
    if len(found) != 1:
        return ParsedField.missing(dacn.FIELD, f"{where}找不到或有多處比執行價的 N1 定義")
    m = found[0]
    return dacn.barrier_from_strike(ti.lines_for(m.start(), m.end()), strike)


def scenarios(art15: list[Line]) -> tuple[Scenario, ...]:
    """第 15 項情境 (i)～(iii) 的配息算式（範本規格 §2.2）：情境內依序出現的 `第a~b個配息金額 = …` 每一行。"""
    ti = TextIndex(art15)
    spans = jpm._scenario_spans(ti)
    if not spans:
        note = "第 15 項找不到情境 (i)～(iii)（到「請注意：情境分析結果不保證」為止）"
        return tuple(Scenario(k, case, (), (), note) for k, (_, case) in enumerate(jpm.SCENARIOS, start=1))
    out = []
    for k, (case, a, b) in enumerate(spans, start=1):
        rows = tuple(_row(ti, m) for m in ROW.finditer(ti.text, a, b))
        problem = "" if rows else f"第 15 項{case}找不到「第a~b個配息金額 = …」算式"
        out.append(Scenario(k, case, rows, tuple(ti.lines_for(a, b)), problem))
    return tuple(out)


def _row(ti: TextIndex, m: re.Match[str]) -> Row:
    first = int(m["first"])
    return Row(
        first,
        int(m["last"]) if m["last"] else first,
        dec(m["d"]),
        m["c"],
        Decimal(m["r"]),
        int(m["n"]) if m["n"] is not None else None,
        int(m["N"]) if m["N"] is not None else None,
        dec(m["a"]),
        tuple(ti.lines_for(m.start(), m.end())),
    )

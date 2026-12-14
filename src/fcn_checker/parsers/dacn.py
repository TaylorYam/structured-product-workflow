"""DACN（區間計息）說明書各上手共用的讀法與資料型別。

配息門檻 % 的兩種來源（各家範本規格 §4.1）：

- 計息比的是執行價（Nomura、SG）：配息門檻 = 執行價 %，`barrier_from_strike`。
- 計息比的是價格表的一欄（DBS 區間下限價格、Natixis 配息界限價格）：配息門檻 = 該欄欄頭 %，`barrier_from_head`。
  Barclays 說明書的配息門檻 % 取 §14 定義句（價格表欄頭由專屬規則比），投資人須知取價格表欄頭（`barrier_from_head`）。
- BNP 標的表的定界價格列（說明書 §11、投資人須知）：配息門檻 = 該列各檔的 %（須相同），`parsers/bnp_dacn.barrier_pct`。

家族欄位名（`GUARANTEED`、`IIS_GUARANTEED`）與情境試算的配息列型別（`CouponRow`）也只在這裡定義（workflow #726）。

各家只負責找到計息定義句（證據）與指出哪一欄；說明書內部規則共用的部分在 rules/dacn.py。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ..schema import Evidence, FieldStatus, Line, ParsedField
from .common import derived

FIELD = "coupon_barrier_pct"
GUARANTEED = "coupon_guaranteed_periods"
"""說明書的保證期數 g：配息公式（Natixis 是日期表）保證全額配息的期數，第 g + 1 期起區間計息；須等於 Non-Call（rules/dacn.py）。
12 家說明書都讀成這個欄位（BARC FCN 由提前出場表推得的保證配息期 G 是另一件事，叫 `ko_guaranteed_periods`）。"""
IIS_GUARANTEED = "guaranteed_periods"
"""投資人須知讀出的同一個 g（投資人須知標準欄位，見 investor_sheet.py；須等於同商品說明書的 `GUARANTEED`）。"""


@dataclass(frozen=True, kw_only=True)
class CouponRow:
    """情境試算的一行配息算式（GS 配息表的一列、JPM、HSBC、CA 的配息算式、BARC §16 的配息算式）：第 `first`～`last` 期，
    每期配息 = 面額 × 配息率（區間計息另乘文件寫的 n/M）= `amount`。各家的用語與版面留在各自的 parser。

    固定配息（第 1～g 期）與區間計息由各家判定後填 `fixed`（多數看有沒有 n/M；HSBC 看「固定／變動配息率」）。只有部分上手
    寫的部分是選填欄。"""

    first: int
    last: int
    fixed: bool
    denomination: Decimal
    rate: Decimal  # 文件寫的配息率：GS、JPM 是年利率（÷ 12）；HSBC、CA、BARC 是月配息率
    amount: Decimal
    days: int | None = None  # 文件寫的 n（固定配息沒有）
    total_days: int | None = None  # 文件寫的 M（N、Nt；固定配息沒有）
    lines: tuple[Line, ...] = ()  # 原文行（BARC 由外層的 `Hit` 帶）
    currency: str = ""  # 金額旁的幣別（JPM、HSBC）
    times: int | None = None  # HSBC「× c」乘的期數（沒寫時 None）
    decimals: int | None = None  # BARC「四捨五入至小數點後第k位」的 k
    pct: Decimal | None = None  # CA 算式第二步「面額 × P%」的 %（固定配息 = 配息率、區間累積配息 = 配息率 × n/M）

    @property
    def periods(self) -> int:
        return self.last - self.first + 1


def barrier_from_strike(definition: Sequence[Line], strike: ParsedField) -> ParsedField:
    """計息定義句比的是「執行價」→ 配息門檻 = 執行價 %；證據掛定義句與執行價的出處。"""
    pf = derived(FIELD, strike, strike.value)
    return ParsedField(FIELD, pf.status, pf.value, [*map(Evidence.of, definition), *pf.evidence], note=pf.note)


def barrier_from_head(
    table: ParsedField,
    column: str,
    no_pct: str,
    definition: Sequence[Line] = (),
    *,
    head_mark: str = "",
    no_mark: str = "",
) -> ParsedField:
    """配息門檻 = 價格表 `column` 欄的欄頭 %；證據掛定義句（有的話）與欄頭。價格表讀不到時沿用它的狀態；欄頭沒有 % 時
    讀不到（說明 `no_pct`）。`head_mark` 不空時，欄頭要有這段字（否則讀不到，說明 `no_mark`）。"""
    if not table.ok:
        return derived(FIELD, table)
    value = table.value
    lines = list(value.head_lines.get(column, ()))
    if head_mark and head_mark not in value.heads.get(column, ""):
        return ParsedField.invalid(FIELD, lines, no_mark)
    pct = value.pcts.get(column)
    if pct is None:
        return ParsedField.invalid(FIELD, lines, no_pct)
    return ParsedField(FIELD, FieldStatus.PRESENT, pct, [*map(Evidence.of, definition), *map(Evidence.of, lines)])


def missing_wordings(text: str, specs: Sequence[tuple[str, str]], where: str) -> list[str]:
    """`specs`（（說明, pattern），依序）在 `text` 裡依序找不到的固定寫法（錯訊；MS、CA DACN 的現行版特徵）。"""
    out, at = [], 0
    for label, pattern in specs:
        m = re.compile(pattern).search(text, at)
        if m is None:
            out.append(f"{where}{label}的寫法和現行版不同")
        else:
            at = m.end()
    return out

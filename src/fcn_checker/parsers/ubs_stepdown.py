"""UBS FCN_Stepdown 中文產品說明書（docs/checker/templates/ubs-zh-stepdown.md，workflow #641）。

名稱、骨架和 UBS FCN（`parsers/ubs.py`）相同，差別在 KO：商品基本資料八提前出場給付後多一張每期一列的 KO 表（表頭
`提前出場觀察日｜提前出場價`，每列 `第n 個配息觀察期間｜期初價格之N.NN%`，每期固定往下降）；八的價格表與十五的情境價格表
沒有 `提前出場價` 欄。讀出沿用 `ubs.read`（價格表宣告拿掉 KO 欄），再換掉 KO%、各標的 KO 價與每日型的比價日（共用讀法
`parsers/stepdown.py`）。每期 KO 表的期別要從 1 起連續、列數 = 配息表列數（對不上是範本不支援）。
沒有樣本的型態（非記憶式、KO 每期觀察、Non-Call ≥ 2、KI 不是期末觀察、單一標的、美元以外、`目標價格之N%` 的寫法）判範本不支援。
投資人須知沒有 Stepdown 寫法，用 UBS FCN 的投資人須知範本（`parsers/ubs_iis.py`）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from ..schema import DetectionResult, Line, ParsedField
from . import price_table, stepdown, ubs
from .common import derived
from .layout import TextIndex

TEMPLATE_ID = "ubs-zh-stepdown-pd"
# 2：商品基本資料八價格表前的「其中」冒號可有可無（ubs.py，workflow #712）
PARSER_VERSION = "2"
UNSUPPORTED = "UBS FCN_Stepdown 的寫法和範本不同"

KO_WHERE = "商品基本資料八每期 KO 表"
# 商品家族標記（範本規格 §4 條件 2，去空白比對）：八有「…價格之N%」；UBS FCN、DACN 的 KO% 寫在價格表表頭「（即期初價格的X%）」
FAMILY = re.compile(r"價格之\d+(?:\.\d+)?%")
HEAD = "提前出場觀察日提前出場價"  # 每期 KO 表表頭（去空白）
BASE = "期初價格"  # KO 格的基準價（範本規格 §1）；樣本另有沒有定義的「目標價格」（範本不支援，§3）
CELL = "價格之"
ROW = re.compile(r"第(\d{1,2})個配息觀察期間(?:結束日)?(期初價格|目標價格)之(\d+\.\d{2})%")
NO_HEAD = f"{KO_WHERE}的表頭讀不到（要有「提前出場觀察日｜提前出場價」）"

# 八的價格表與十五的情境價格表沒有 KO 欄（範本規格 §1）
PRICE_TABLE = replace(ubs.PRICE_TABLE, columns=tuple(c for c in ubs.PRICE_TABLE.columns if c.key != "ko"))
VARIANT = replace(ubs.FCN, table=PRICE_TABLE)


@dataclass(frozen=True)
class KoRow:
    """每期 KO 表的一列：期別 `period`（第幾個配息觀察期間）、KO 格的基準價寫法 `base`、KO%。"""

    period: int
    base: str
    pct: Decimal
    lines: tuple[Line, ...]


def article8(doc: ubs.UbsDocument) -> list[Line]:
    return doc.items(doc.section("商品基本資料")).get(8, [])


def has_family_mark(art8: Sequence[Line]) -> bool:
    return FAMILY.search(TextIndex(list(art8)).text) is not None


def ko_table(art8: Sequence[Line]) -> ParsedField:
    """每期 KO 表：表頭（`HEAD`）之後到下一個「•」之前，每列「第n 個配息觀察期間（結束日）＋期初（目標）價格之N.NN%」；期別須從 1
    起連續；這段還有讀不到的 KO 格 → 不合法。"""
    ti = TextIndex(list(art8), separate_digits=True)
    a = ti.text.find(HEAD)
    if a < 0:
        return ParsedField.missing("ko_table", NO_HEAD)
    start = a + len(HEAD)
    b = ti.text.find("•", start)
    end = b if b >= 0 else len(ti.text)
    region = ti.text[start:end]
    ev = ti.lines_for(a, end)
    matches = list(ROW.finditer(region))
    if not matches:
        return ParsedField.invalid("ko_table", ev, f"{KO_WHERE}讀不到任何一列")
    if region.count(CELL) != len(matches):
        note = f"{KO_WHERE}有讀不到的列（每列要有「第n 個配息觀察期間」與「期初價格之N.NN%」）"
        return ParsedField.invalid("ko_table", ev, note)
    rows: list[KoRow] = []
    for m in matches:
        if int(m[1]) != len(rows) + 1:
            note = f"{KO_WHERE}的期別不是從 1 起連續：第 {len(rows) + 1} 列寫第 {m[1]} 個配息觀察期間"
            return ParsedField.invalid("ko_table", ev, note)
        lines = ti.lines_for(start + m.start(), start + m.end())
        rows.append(KoRow(int(m[1]), m[2], Decimal(m[3]), tuple(lines)))
    return ParsedField.present("ko_table", tuple(rows), ev)


def _ko_terms(table: ParsedField) -> dict[str, ParsedField]:
    if not table.ok:
        return {key: derived(key, table) for key in stepdown.KEYS}
    return stepdown.ko_terms([(r.pct, list(r.lines)) for r in table.value], KO_WHERE)


def _table_problems(table: ParsedField, coupon: ParsedField) -> list[str]:
    """每期 KO 表本身（範本規格 §2.1）：基準價寫法、列數 = 配息表列數、每期固定往下降。"""
    if not table.ok:
        return [f"讀不到{KO_WHERE}（{table.note or table.status.value}）"]
    out = []
    other = sorted({r.period for r in table.value if r.base != BASE})
    if other:
        out.append(
            f"{KO_WHERE}第 " + "、".join(map(str, other)) + " 期寫「目標價格之N.NN%」，說明書沒有定義「目標價格」"
            f"（只支援「{BASE}之N.NN%」）"
        )
    if not coupon.ok:
        out.append(f"商品基本資料八配息表讀不到（{coupon.note or coupon.status.value}），無法對齊{KO_WHERE}")
    elif len(table.value) != len(coupon.value["rows"]):
        out.append(f"{KO_WHERE}有 {len(table.value)} 期，配息表有 {len(coupon.value['rows'])} 期，期別對不上")
    if problem := stepdown.step_problem(_ko_terms(table)):
        out.append(problem)
    return out


def version_problems(ts: ubs.UbsTermSheet) -> list[str]:
    """商品家族標記成立後，現行寫法（範本規格 §4）中不成立的項目，全部列出。讀得到、但不是樣本型態的值（非記憶式、KO 每期、
    Non-Call ≥ 2、KI 不是期末觀察、單一標的、美元以外）在這裡判範本不支援；讀不到的（含提前出場觀察日句）照 UBS FCN 由共用規則
    轉人工覆核。"""
    f = ts.fields
    art8 = article8(ts.document)
    out = _table_problems(ko_table(art8), f["coupon_table"])
    wording = f["ko_wording_art8"]
    if wording.ok and wording.value != ("D", 1):
        out.append(
            "商品基本資料八提前出場觀察日不是「每日觀察，為自第1 個配息觀察期間結束日…至期末訂價日（含）的任一預定交易日」"
            "（KO 每期觀察、Non-Call ≥ 2 沒有樣本）"
        )
    memory, ki, currency, art9 = f["ko_memory"], f["ki_type"], f["currency_zh"], f["art9_table"]
    if memory.ok and memory.value is False:
        out.append("商品基本資料八提前出場事件是非記憶式（非記憶式沒有樣本）")
    if ki.ok and ki.value != "AM":
        out.append("觸及下限事件不是期末訂價日觀察（KI 每日、每期觀察與無 KI 沒有樣本）")
    if currency.ok and currency.value != "美元":
        out.append(f"計價幣別是{currency.value}（美元以外的幣別沒有樣本）")
    if art9.ok and len(art9.value) < 2:
        out.append("單一標的（單一標的沒有樣本）")
    region = ubs.table_region(art8, ubs.PRICE_TABLE_START, ubs.PRICE_TABLE_END)
    if price_table.read("ko_column", region, ubs.PRICE_TABLE).ok:  # 照 FCN 的表頭（有 KO 欄）讀得出來
        out.append("商品基本資料八價格表有提前出場價欄")
    return out


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §4）：UBS 新版說明書骨架（`ubs.skeleton`，名稱同 FCN）與 Stepdown 標記都成立，現行寫法全部成立才是
    本範本；缺任一項 → 不支援的範本版本。有 Stepdown 標記、但骨架不成立的文件也停在本範本（不退回 FCN 範本）。"""
    doc, failed, evidence = ubs.skeleton(lines, ubs.NAME_ZH_MARK, ubs.NAME_EN_MARK)
    if not has_family_mark(article8(doc)):
        mark = "商品基本資料八沒有「價格之N%」（不是 Stepdown）"
        return DetectionResult(False, [*failed, mark], evidence)
    if failed:
        return DetectionResult(False, failed, evidence, claimed=True)
    if problems := version_problems(ubs.read(lines, VARIANT)):
        return DetectionResult(False, problems, evidence, unsupported=f"{UNSUPPORTED}：{'；'.join(problems)}")
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> ubs.UbsTermSheet:
    """照 UBS FCN 讀出（價格表沒有 KO 欄），再換掉 KO%、各標的 KO 價（第 1 期）與每日型的比價日。"""
    ts = ubs.read(lines, VARIANT)
    fields = dict(ts.fields)
    fields["ko_table"] = ko_table(article8(ts.document))
    stepdown.apply_ko_terms(fields, _ko_terms(fields["ko_table"]))
    return replace(ts, fields=fields)

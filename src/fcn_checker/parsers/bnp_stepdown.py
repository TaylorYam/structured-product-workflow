"""BNP FCN_Stepdown 中文產品說明書（docs/checker/templates/bnp-zh-stepdown.md，workflow #642）。

名稱、骨架和 BNP FCN（`parsers/bnp.py`）相同，差別在 KO：第一章第 14 項 P 型日期表多一欄「自動提前贖回價格(Automatic Early
Redemption Price)」，每期一格「即期初價格之N.NN%」、每期固定往下降；第 11 項標的表與第 18 項重印表沒有自動提前贖回價格列。
讀出沿用 `bnp.read`（標的表宣告拿掉 KO 列），再換掉 KO% 與各標的 KO 價（共用讀法 `parsers/stepdown.py`）。
沒有樣本的型態（KO 每日觀察、非記憶式、Non-Call ≥ 2、KI 不是期末觀察、單一標的、南非幣以外）判範本不支援。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..schema import DetectionResult, Line, ParsedField
from ..text import squash
from . import bnp, bnp_tables, stepdown
from .common import derived

TEMPLATE_ID = "bnp-zh-stepdown-pd"
PARSER_VERSION = "1"
UNSUPPORTED = "BNP FCN_Stepdown 的寫法和範本不同"
SAMPLED_CURRENCY = "南非幣"  # 只有南非幣樣本（Issue #642：其他幣別轉人工）
KO_LABEL = dict(bnp_tables.PRICE_LABELS)["ko"]


def has_family_mark(lines: Sequence[Line]) -> bool:
    """商品家族標記（範本規格 §4 條件 2）：第一章第 14 項日期表表頭（「j」之後的各格）有「自動提前贖回價格(Automatic Early
    Redemption Price)」欄。只看表頭，其他段落出現同一串字不算；不限 P 型，KO 每日觀察加 KO 欄的寫法也停在本範本、判不支援。
    找不到第 14 項（骨架不成立）時看全文的日期表表頭，讓有標記的文件仍停在本範本。"""
    doc = bnp.document(lines)
    span = bnp.chapter1(doc).spans.get("dates")
    scope = doc.span_lines(span) if span else doc.lines
    return any(bnp_tables.KO_COLUMN in header for header in bnp_tables.date_headers(scope))


def ko_where(ts: bnp.BnpTermSheet) -> str:
    return f"{ts.chapter1.label('dates')}日期表自動提前贖回價格欄"


def _ko_terms(table: ParsedField, where: str) -> dict[str, ParsedField]:
    """日期表 KO 欄（每列一格，None 為不適用）→ `ko_levels`、`ko_pct`、`ko_step_pct`。日期表讀不到或沒有 KO 欄時沿用它的狀態。"""
    if not table.ok:
        return {key: derived(key, table) for key in stepdown.KEYS}
    rows = table.value["rows"]
    if not rows or "ko" not in rows[0]:
        return {key: ParsedField.missing(key, f"找不到{where}") for key in stepdown.KEYS}
    return stepdown.ko_terms([(r["ko"], lns) for r, lns in zip(rows, table.value["row_lines"], strict=True)], where)


def version_problems(ts: bnp.BnpTermSheet) -> list[str]:
    """商品家族標記成立後，現行寫法（範本規格 §4）中不成立的項目，全部列出。讀得到、但不是樣本型態的值（KO 每日觀察、
    非記憶式、Non-Call ≥ 2、KI 不是期末觀察、單一標的、南非幣以外）在這裡判範本不支援；讀不到的照 BNP FCN 由共用規則轉人工覆核。"""
    f, where = ts.fields, ko_where(ts)
    dates = ts.chapter1.label("dates")
    out = []
    table = f["date_table"]
    if not table.ok:
        out.append(f"讀不到{dates}日期表（{table.note or table.status.value}）")
    elif table.value["type"] != "P" or "ko" not in table.value["rows"][0]:
        out.append(f"{dates}日期表不是「自動提前贖回評價日｜配息日｜自動提前贖回價格」三欄")
    else:
        rows = table.value["rows"]
        no_date = [r["period"] for r in rows if r["pricing"] is None]
        no_ko = [r["period"] for r in rows if r["ko"] is None]
        if no_date:
            periods = "、".join(map(str, no_date))
            out.append(f"{dates}日期表第 {periods} 期的自動提前贖回評價日是「不適用」（Non-Call ≥ 2 沒有樣本）")
        if no_ko:
            periods = "、".join(map(str, no_ko))
            out.append(f"{dates}日期表第 {periods} 期的自動提前贖回價格（KO 格）是「不適用」（沒有樣本）")
        if not no_date and not no_ko and (problem := stepdown.step_problem(_ko_terms(table, where))):
            out.append(problem)
    wording = f["ko_wording"]
    if wording.ok and wording.value["type"] != "P":
        out.append(f"{dates}自動提前贖回評價日不是「如下表所列之日期」（KO 每日觀察沒有樣本）")
    memory, ki, currency, uls = f["ko_memory"], f["ki_type"], f["currency_zh"], f["underlyings"]
    if memory.ok and memory.value is False:
        out.append(f"{ts.chapter1.label('autocall')}自動提前贖回事件是非記憶式（非記憶式沒有樣本）")
    if ki.ok and ki.value != "AM":
        out.append("觸及生效事件觀察日不是期末評價日（KI 每日、每期觀察與無 KI 沒有樣本）")
    if currency.ok and currency.value != SAMPLED_CURRENCY:
        out.append(f"計價幣別是{currency.value}（{SAMPLED_CURRENCY}以外的幣別沒有樣本）")
    if uls.ok and len(uls.value) < 2:
        out.append("單一標的（單一標的沒有樣本）")
    art11 = ts.document.span_lines(ts.chapter1.spans.get("underlying"))
    if re.search(KO_LABEL, squash("".join(ln.text for ln in art11))):
        out.append(f"{ts.chapter1.label('underlying')}標的表有自動提前贖回價格列")
    return out


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §4）：BNP 說明書骨架（`bnp.detect`，名稱同 FCN）與 Stepdown 標記都成立，現行寫法全部成立才是
    本範本；缺任一項 → 不支援的範本版本。有 Stepdown 標記、但骨架不成立的文件也停在本範本（不退回 FCN 範本）。"""
    base = bnp.detect(lines)
    if not has_family_mark(lines):
        mark = "日期表沒有「自動提前贖回價格(Automatic Early Redemption Price)」欄（不是 Stepdown）"
        return DetectionResult(False, [*base.failed, mark], base.evidence)
    if not base.matched:
        return DetectionResult(False, base.failed, base.evidence, claimed=True)
    if problems := version_problems(bnp.read(lines, bnp_tables.STEPDOWN_PRICE_LABELS)):
        return DetectionResult(False, problems, base.evidence, unsupported=f"{UNSUPPORTED}：{'；'.join(problems)}")
    return DetectionResult(True, [], base.evidence)


def read(lines: Sequence[Line]) -> bnp.BnpTermSheet:
    """照 BNP FCN 讀出（標的表沒有 KO 列），再換掉 KO% 與各標的 KO 價（第 1 期）。P 型的提前出場排程本來就是每一期。"""
    ts = bnp.read(lines, bnp_tables.STEPDOWN_PRICE_LABELS)
    fields = dict(ts.fields)
    stepdown.apply_ko_terms(fields, _ko_terms(fields["date_table"], ko_where(ts)))
    return replace(ts, fields=fields)

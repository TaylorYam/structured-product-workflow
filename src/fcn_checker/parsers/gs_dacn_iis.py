"""GS DACN 中文投資人須知（docs/checker/templates/gs-zh-dacn-iis.md，workflow #601）：照 GS FCN 投資人須知（parsers/gs_iis.py）
讀出，價格表多一欄應計執行價格；另讀二. 2. 收益分配事項 `(a)就t <= g`、`(b)就t > g` 兩處 g 與價格表應計執行價格欄頭 %。

名稱（`區間累計配息`／`Autocallable Range Accrual Equity Linked Notes`）成立就停在本範本；商品家族看二. 2. 的 n 定義比
`應計執行價格`；寫法和現行版不同 → 不支援的範本版本（範本規格 §3）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..investor_sheet import IisSheet
from ..schema import DetectionResult, Line, ParsedField
from . import dacn, gs_dacn, gs_iis, ms_dacn, price_table
from .layout import TextIndex

TEMPLATE_ID = "gs-zh-dacn-iis"
PARSER_VERSION = "1"
OLD_VERSION = "GS DACN 投資人須知的寫法和現行版不同"
PRICE_TABLE = replace(
    gs_iis.PRICE_TABLE, columns=(*gs_iis.PRICE_TABLE.columns, price_table.Column("barrier", gs_dacn.BARRIER_HEAD))
)
FIXED = r"\(a\)就t<=(\d+)之觀察期間\(t\)[:：]每單位面額×配息率"
ACCRUAL = r"\(b\)就t>(\d+)之觀察期間\(t\)[:：]每單位面額×配息率×應計基準"
N_DEF = (
    r"「n」就一觀察期間\(t\)而言，指於該觀察期間\(t\)內，直至自動提前出場事件發生之日（含）或相關觀察期間結束日（含）"
    r"（以較早發生者為準）為止，各連結標的之參考價格等於或高於其個別之應計執行價格之共同預定交易日"
    r"（須扣除任何連結標的之任何中斷日）之日數。"
)
# 二. 2. 依序出現的寫法（範本規格 §1.1；去空白）
WORDINGS = (
    ("二. 2. 第 1 段", re.escape("於任一付息日應付之配息金額，應依相關觀察期間(t)按以下公式計算:")),
    ("二. 2. (a)、(b) 兩款", FIXED + ACCRUAL),
    ("二. 2. 配息率", r"其中" + gs_dacn.gs.COUPON),
    ("二. 2. 應計基準", re.escape("。「應計基準」指n/N。")),
    ("二. 2. n 定義", N_DEF),
    ("二. 2. N 定義", gs_dacn.BIG_N_DEF),
)
WHERE = "二. 2. 收益分配事項"


def name_problems(zh: str, text: str) -> list[str]:
    """名稱條件（範本規格 §3 條件 2）：中文名稱有 `區間累計配息` 或全文有 DACN 英文名稱（去空白）。"""
    if gs_dacn.has_mark(zh, text):
        return []
    return [f"封面名稱沒有「{gs_dacn.NAME_ZH_MARK}」或「{gs_dacn.NAME_EN_MARK}」"]


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：GS 投資人須知骨架與名稱成立、商品家族成立後，現行版特徵全部成立才是本範本；名稱成立的
    文件停在本範本（不退回 FCN 範本）。"""
    base = gs_iis.detect(lines, name_problems)
    zh, text = gs_iis.cover_names(lines)
    failed = list(base.failed)
    if re.search(N_DEF, text) is None:
        failed.append(f"{WHERE}沒有比應計執行價格的「n」定義")
    if failed:
        return DetectionResult(False, failed, base.evidence, claimed=gs_dacn.has_mark(zh, text))
    missing = ms_dacn.missing_wordings(text, WORDINGS, "")
    if not gs_dacn.has_barrier_column(gs_iis.price_region(gs_iis.body(lines)), PRICE_TABLE):
        missing.append(f"價格表沒有「{gs_dacn.BARRIER_HEAD}(i)(初始參考價格(i)之X%)」欄")
    if missing:
        return DetectionResult(False, missing, base.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], base.evidence)


def read(lines: Sequence[Line]) -> IisSheet:
    """照 GS FCN 投資人須知讀出後，加讀兩處 g 與應計執行價格欄頭 %（範本規格 §2）。"""
    base = gs_iis.read(lines, PRICE_TABLE)
    ti = TextIndex(gs_iis.body(lines))
    fields = dict(base.fields)
    hits = list(ti.finditer(FIXED + ACCRUAL))
    if len(hits) == 1:
        m = hits[0]
        g = ParsedField.present("guaranteed_periods", int(m[1]), ti.lines_for(m.start(1), m.end(1)))
        g2 = ParsedField.present("guaranteed_periods", int(m[2]), ti.lines_for(m.start(2), m.end(2)))
    else:
        note = f"{WHERE}找不到或有多處「(a)就t <= g…(b)就t > g…」"
        g = g2 = ParsedField.missing("guaranteed_periods", note)
    fields["guaranteed_periods"], fields["accrual_from_periods"] = g, g2
    table = price_table.read("underlying_table", gs_iis.price_region(ti.lines), PRICE_TABLE)
    fields[dacn.FIELD] = dacn.barrier_from_head(table, "barrier", "價格表應計執行價格欄頭讀不到 %")
    return replace(base, fields=fields, provided=base.provided | {dacn.FIELD})

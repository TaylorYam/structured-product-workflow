"""HSBC DACN 中文投資人須知（docs/checker/templates/hsbc-zh-dacn-iis.md，workflow #644）：版面、警語、相關機構、商品簡介與
費用表同 HSBC FCN 投資人須知（parsers/hsbc_iis.py），先照它讀出，再讀「第二 收益分配事項」的 DACN 寫法：第 1（至 g）個計息期間
支付固定配息、之後每個付息日支付變動配息（比區間下限價）→ 保證期數 g。

名稱（`自動提前到期區間累計配息股權連結`／`Autocallable Floored Accrual Notes`）成立就停在本範本；收益分配事項的寫法和現行版
不同 → 不支援的範本版本（範本規格 §3）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..schema import DetectionResult, Evidence, Line, ParsedField
from . import hsbc_dacn, hsbc_iis, iis
from .layout import TextIndex

TEMPLATE_ID = "hsbc-zh-dacn-iis"
PARSER_VERSION = "1"
OLD_VERSION = "HSBC DACN 投資人須知的寫法和現行版不同"
# 第二 收益分配事項（去空白）：第 1 組 g（只寫 `第1個` 時沒有）
INCOME = (
    r"第二收益分配事項[:：]本商品於第1(?:至(\d+))?個計息期間支付固定配息，之後每個付息日支付變動配息"
    r"\(視連結標的收盤價是否高於或等於區間下限價而定\)，有關配息及提前出場計算，請見產品說明書第一章第11項之說明。"
)


def _names(text: str) -> tuple[str, str]:
    return hsbc_iis.names(text)


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：HSBC 投資人須知版面與 DACN 名稱成立後，收益分配事項是現行版寫法才是本範本；名稱成立的文件停在
    本範本（不退回 FCN 範本）。"""
    body = hsbc_iis.body(lines)
    text = TextIndex(body).text
    zh, en = _names(text)
    evidence = [Evidence.of(x) for x in body[:2]]
    failed = [*hsbc_iis.layout_problems(text), *hsbc_dacn.name_problems(zh, en)]
    if failed:
        return DetectionResult(False, failed, evidence, claimed=hsbc_dacn.has_mark(zh, en))
    if re.search(INCOME, text) is None:
        return DetectionResult(False, ["第二 收益分配事項不是現行版的 DACN 寫法"], evidence, unsupported=OLD_VERSION)
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    """照 HSBC FCN 投資人須知讀出後，加讀收益分配事項的保證期數 g（範本規格 §2）。"""
    base = hsbc_iis.read(lines)
    ti = base.full_text
    found = list(ti.finditer(INCOME))
    fields = dict(base.fields)
    fields["guaranteed_periods"] = (
        ParsedField.present(
            "guaranteed_periods", int(found[0][1]) if found[0][1] else 1, ti.lines_for(*found[0].span())
        )
        if len(found) == 1
        else ParsedField.missing(
            "guaranteed_periods", "第二 收益分配事項找不到或有多處「本商品於第1個計息期間支付固定配息…」"
        )
    )
    return replace(base, fields=fields)

"""BNP FCN_Stepdown 中文投資人須知（docs/checker/templates/bnp-zh-stepdown-iis.md，workflow #642）。

版面、封面、警語、相關機構、商品簡介、KO／KI 句型、費用表同 BNP FCN 投資人須知（parsers/bnp_iis.py），先照它讀出（標的表沒有
自動提前贖回價格列），不交出 KO %：Stepdown 每期 KO% 不同，投資人須知只參照說明書第一章第 14 項。

依收益分配事項的「「自動提前贖回評價日」及「自動提前贖回價格」：詳細資訊請參閱中文產品說明書第一章第14項之說明」辨識商品家族
（範本規格 §2）；有這個標記、但 BNP 投資人須知骨架不成立時停在本範本、判範本不符，不退回 FCN 範本；標的表仍有自動提前贖回價格列
時判不支援的範本版本。
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..schema import DetectionResult, Line
from . import bnp_iis, bnp_tables, iis
from .layout import TextIndex

TEMPLATE_ID = "bnp-zh-stepdown-iis"
PARSER_VERSION = "1"
UNSUPPORTED = "BNP FCN_Stepdown 投資人須知的寫法和範本不同"
# 商品家族標記（去空白、冒號統一為全形）：KO 價格只參照說明書第 14 項（FCN 的 KO% 在標的表）
FAMILY = "「自動提前贖回評價日」及「自動提前贖回價格」：詳細資訊請參閱中文產品說明書第一章第14項之說明"
KO_LABEL = dict(bnp_tables.PRICE_LABELS)["ko"]


def _text(lines: Sequence[Line]) -> str:
    return TextIndex(bnp_iis.body(lines)).text.replace(":", "：")


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §2）：BNP 投資人須知骨架（`bnp_iis.detect`）與 Stepdown 標記都成立、標的表沒有自動提前贖回價格列
    才是本範本。"""
    base = bnp_iis.detect(lines)
    text = _text(lines)
    if FAMILY not in text:
        mark = (
            "收益分配事項沒有「「自動提前贖回評價日」及「自動提前贖回價格」：詳細資訊請參閱…第14項」（不是 Stepdown）"
        )
        return DetectionResult(False, [*base.failed, mark], base.evidence)
    if not base.matched:
        return DetectionResult(False, base.failed, base.evidence, claimed=True)
    if re.search(KO_LABEL.replace("[:：]", "："), text):
        problem = "商品簡介標的表有自動提前贖回價格列"
        return DetectionResult(False, [problem], base.evidence, unsupported=f"{UNSUPPORTED}：{problem}")
    return DetectionResult(True, [], base.evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    """先照 BNP FCN 投資人須知讀出（標的表沒有 KO 列），再拿掉 KO %（每期不同，說明書第 14 項才有）。"""
    base = bnp_iis.read(lines, labels=bnp_tables.STEPDOWN_PRICE_LABELS)
    fields = {k: v for k, v in base.fields.items() if k != "ko_pct"}
    return iis.IisSheet(fields, base.full_text, base.provided - {"ko_pct"})

"""BARC BEN 中文投資人須知（docs/checker/templates/barc-zh-ben-iis.md，workflow #645）：只做範本辨識。

BARC 投資人須知骨架（同 BARC FCN，`parsers/barc_iis.py`）＋收益分配事項的「紅利票息」都成立時，一律交「不支援的範本版本」
（轉人工、不能人工放行）。沒有本範本時，這份投資人須知會被 BARC FCN_Stepdown 與 BARC FCN 投資人須知範本認走（價格表只有
最初價格、執行價格兩欄），所以排在它們前面。
"""

from __future__ import annotations

from collections.abc import Sequence

from ..schema import DetectionResult, Line
from . import barc_ben, barc_iis

TEMPLATE_ID = "barc-zh-ben-iis"
PARSER_VERSION = "1"


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §2）：BARC 投資人須知骨架（條件 1）與「紅利票息」（條件 2）都成立 → 不支援的範本版本；有標記、
    骨架不齊 → `claimed`；沒有標記 → 不是本範本。本範本不會交出 `matched`。"""
    base = barc_iis.detect(lines)
    if not barc_ben.has_mark(lines):
        return DetectionResult(False, [*base.failed, f"沒有「{barc_ben.MARK}」（不是 BEN）"], base.evidence)
    if not base.matched:
        return DetectionResult(False, base.failed, base.evidence, claimed=True)
    return DetectionResult(
        False,
        [barc_ben.DETECT_ONLY],
        base.evidence,
        unsupported=f"{barc_ben.DETECT_ONLY}（投資人須知有「{barc_ben.MARK}」）",
    )

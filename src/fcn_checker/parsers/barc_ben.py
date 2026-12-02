"""BARC BEN 中文產品說明書（docs/checker/templates/barc-zh-ben.md，workflow #645）：只做範本辨識。

樣本只有 1 份（Digital、單一標的、美元），Yam 2026-12-02 決定 #645 只做辨識、不做核對規則：認得出是 Barclays BEN 時一律交
「不支援的範本版本」（轉人工、不能人工放行），不讀欄位、不跑規則，也不退回 BARC FCN／DACN／Stepdown 範本。

辨識（範本規格 §3）：BARC 說明書骨架（第 1 頁「中文產品說明書」、封面發行機構 Barclays Bank PLC、第一章）＋商品家族標記
「紅利票息」（Digital 到期公式 `每單位商品面額 × (100% + 紅利票息)`；本機 172 份 BARC FCN／FCN_Express／DACN／Stepdown 與
114 份其他上手 BEN 都沒有這個詞）。有標記、骨架不齊時停在本範本（`claimed`），不退回 BARC FCN 範本。
"""

from __future__ import annotations

from collections.abc import Sequence

from ..schema import DetectionResult, Evidence, Line
from ..text import squash
from . import barc

TEMPLATE_ID = "barc-zh-ben-pd"
PARSER_VERSION = "1"

MARK = "紅利票息"  # 商品家族標記（範本規格 §3 條件 2）
ISSUER = "Barclays Bank PLC"
# 認得出是 Barclays BEN：一律轉人工（Yam 2026-12-02：#645 只做辨識；BEN-645-01）
DETECT_ONLY = "Barclays BEN 目前只做範本辨識（樣本只有 1 份），還沒有核對規則"


def has_mark(lines: Sequence[Line]) -> bool:
    """全文（去空白）有商品家族標記「紅利票息」。"""
    return MARK in squash("".join(ln.text for ln in lines))


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：BARC 骨架（條件 1）與「紅利票息」（條件 2）都成立 → 不支援的範本版本（只做辨識）；
    有標記、骨架不齊 → `claimed`；沒有標記 → 不是本範本。本範本不會交出 `matched`。"""
    doc = barc.document(lines)
    title = [ln for ln in lines if ln.page == 1 and "中文產品說明書" in ln.text]
    issuer = barc._cover_value(list(lines), "發行機構")
    evidence = [Evidence.of(title[0])] if title else []
    if issuer:
        evidence += [Evidence.of(ln) for ln in issuer[0][1]]
    failed = [
        message
        for ok, message in (
            (bool(title), "p1 沒有「中文產品說明書」"),
            (bool(issuer) and ISSUER in issuer[0][0], f"p1「發行機構」不含 {ISSUER}"),
            (1 in doc.chapters, "找不到「第一章 商品基本資料」"),
        )
        if not ok
    ]
    mark = has_mark(lines)
    if not mark:
        return DetectionResult(False, [*failed, f"沒有「{MARK}」（不是 BEN）"], evidence)
    if failed:
        return DetectionResult(False, failed, evidence, claimed=True)
    return DetectionResult(False, [DETECT_ONLY], evidence, unsupported=f"{DETECT_ONLY}（說明書有「{MARK}」）")

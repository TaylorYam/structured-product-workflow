"""CA DACN 中文投資人須知（docs/checker/templates/ca-zh-dacn-iis.md，workflow #600）：版面、警語、相關機構、商品簡介、贖回、
費用同 CA FCN 投資人須知（parsers/ca_iis.py），照它讀出，再加讀收益分配事項 (a) 的保證期數 g 與區間累積期別 a~N（由專屬
規則和說明書比）。

名稱條件：中英文名稱都以發行機構開頭、中文名稱有 `結構型商品(無擔保)(不保本)`、英文名稱有 `Range Accrual Autocall Note`；
中文名稱不要求 `區間計息`（真實樣本有寫成 `固定配息` 的，交給名稱一致規則判不一致，範本規格 §3）。收益分配事項 (a) 有區間
累積配息 x(n/N) 與比配息觸發價的 n 定義才是本家族；只支援現行版：寫法不同時辨識交出「不支援的範本版本」。投資人須知沒有
價格與 %，配息門檻只核說明書。
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..schema import DetectionResult, Line
from ..text import squash
from . import ca, ca_dacn, ca_iis, dacn, iis
from .layout import TextIndex

TEMPLATE_ID = "ca-zh-dacn-iis"
PARSER_VERSION = "1"
OLD_VERSION = "CA DACN 投資人須知的寫法和現行版不同"
NAME_ZH_MARK = "結構型商品(無擔保)(不保本)"
# 收益分配事項 (a)（範本規格 §1.1）：說明書第 9 項 (a) 的六段，再接配息率與換算年利率
WORDINGS = (*ca_dacn.WORDINGS, ("配息率與換算年利率", ca_iis.COUPON))
INCOME = ("(a)「配息金額」", "(b)「自動提前出場贖回金額」")  # 收益分配事項 (a) 的範圍


def name_problems(zh: str, en: str) -> list[str]:
    """DACN 投資人須知的名稱條件（範本規格 §3 條件 2）。"""
    issuer = squash(ca.ISSUER)
    return [
        message
        for ok, message in (
            (
                zh.startswith(issuer) and NAME_ZH_MARK in zh,
                f"中文名稱不是以「{ca.ISSUER}」開頭或沒有「{NAME_ZH_MARK}」",
            ),
            (
                en.startswith(issuer) and ca_dacn.NAME_EN_MARK in en,
                f"英文名稱不是以「{ca.ISSUER}」開頭或沒有「Range Accrual Autocall Note」",
            ),
        )
        if not ok
    ]


def _income(lines: Sequence[Line]) -> TextIndex:
    """收益分配事項 (a)（到 (b) 自動提前出場贖回金額為止）；找不到時為空。"""
    ti = TextIndex(ca_iis.body(lines))
    m = re.search(re.escape(INCOME[0]) + ".*?" + re.escape(INCOME[1]), ti.text)
    return TextIndex(ti.lines_for(m.start(), m.end())) if m else TextIndex([])


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：CA 投資人須知版面與 DACN 名稱（條件 1、2）、區間計息家族（條件 3）都成立後，收益分配事項
    (a) 的固定寫法依序成立才是本範本；不成立 → 不支援的範本版本。名稱有 `區間計息`／`Range Accrual` 的文件停在本範本。"""
    base = ca_iis.detect(lines, name_problems)
    zh, en = ca_iis.names(TextIndex(ca_iis.body(lines)).text)
    claimed = ca_dacn.has_mark(zh, en)
    evidence = base.evidence
    if not base.matched:
        return DetectionResult(False, base.failed, evidence, claimed=claimed)
    income = _income(lines).text
    if not ca_dacn.is_accrual(income):
        why = "收益分配事項 (a) 沒有「區間累積配息金額：於配息期(…)…x (n/N)」與比「配息觸發價」的 n 定義"
        return DetectionResult(False, [why], evidence, claimed=claimed)
    missing = dacn.missing_wordings(income, WORDINGS, "收益分配事項 (a) ")
    if missing:
        return DetectionResult(False, missing, evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    """照 CA FCN 投資人須知讀出後，加讀保證期數與區間累積期別。"""
    base = ca_iis.read(lines)
    fields = dict(base.fields)
    income = _income(lines)
    fields["guaranteed_periods"] = ca_dacn.guaranteed(income, "guaranteed_periods", "收益分配事項 (a) ")
    fields["accrual_periods"] = ca_dacn.accrual_periods(income, "accrual_periods", "收益分配事項 (a) ")
    return iis.IisSheet(fields, base.full_text, base.provided | {"guaranteed_periods", "accrual_periods"})

"""HSBC Super Bull 中文投資人須知（docs/checker/templates/hsbc-zh-super-bull-iis.md）：版面、警語、相關機構、商品簡介與費用表同
HSBC FCN 投資人須知（parsers/hsbc_iis.py），先照它讀出，再讀第二 收益分配事項（依版本的固定句）。

支援舊版（自動提前贖回）與新版（自動提前到期，workflow #606）：版本由中文名稱決定（`hsbc_super_bull.version_of`），第二要是
那一版的固定句；認得出是 HSBC Super Bull、但第二不是名稱那一版的句子時辨識交出「不支援的範本版本」（範本規格 §1、§4）。
說明書過渡版（#640）的投資人須知和新版相同（名稱自動提前到期、第二是新版句），照新版讀。
"""

from __future__ import annotations

from collections.abc import Sequence

from ..schema import DetectionResult, Evidence, Line
from . import hsbc_iis, hsbc_super_bull, iis
from .common import exactly_one
from .layout import TextIndex

TEMPLATE_ID = "hsbc-zh-sb-iis"
PARSER_VERSION = "2"  # 2：支援新版（workflow #606）
OLD_VERSION = "HSBC Super Bull 投資人須知的寫法和舊版、新版都不同"
# 第二 收益分配事項（去空白）：舊版沒有配息的固定句（BEN 投資人須知也用這句）；新版和 HSBC FCN 同一句（2026-11-30 使用者
# 決定當成新版固定寫法）
NO_COUPON = "第二收益分配事項：請見產品說明書第一章第11項之說明。"
NO_COUPON_BY_VERSION = {
    hsbc_super_bull.OLD.label: NO_COUPON,
    hsbc_super_bull.NEW.label: "第二收益分配事項：本商品支付固定配息，有關配息及提前出場計算，請見產品說明書第一章第11項之說明。",
}


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §4）：HSBC 投資人須知版面與 Super Bull 名稱（條件 1～3）都成立後，第二是名稱那一版的固定句
    （條件 4）才支援；不是 → 不支援的範本版本。"""
    body = hsbc_iis.body(lines)
    text = TextIndex(body).text
    zh, en = hsbc_iis.names(text)
    evidence = [Evidence.of(x) for x in body[:2]]
    failed = [
        *hsbc_iis.layout_problems(text),
        *hsbc_super_bull.name_problems(zh, en),
    ]
    if failed:
        return DetectionResult(False, failed, evidence)
    v = hsbc_super_bull.version_of(zh)
    assert v is not None  # name_problems 已確認名稱是某一版
    if NO_COUPON_BY_VERSION[v.label] not in text:
        return DetectionResult(
            False,
            [f"名稱是{v.label}（{v.term}），但沒有「{NO_COUPON_BY_VERSION[v.label]}」"],
            evidence,
            unsupported=OLD_VERSION,
        )
    return DetectionResult(True, [], evidence)


def read(lines: Sequence[Line]) -> iis.IisSheet:
    base = hsbc_iis.read(lines)
    fields = dict(base.fields)
    zh, _ = hsbc_iis.names(TextIndex(hsbc_iis.body(lines)).text)
    sentence = NO_COUPON_BY_VERSION[(hsbc_super_bull.version_of(zh) or hsbc_super_bull.OLD).label]
    fields["no_coupon"] = exactly_one("no_coupon", base.full_text, sentence, f"找不到「{sentence}」")
    return iis.IisSheet(fields, base.full_text, base.provided)

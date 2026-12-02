"""JPM DACN 中文投資人須知（docs/checker/templates/jpm-zh-dacn-iis.md，workflow #643）：骨架、段落與欄位同 JPM FCN 投資人須知
（parsers/jpm_iis.py），先照它讀出；再讀「2.收益分配事項」配息公式的保證期數 g 與區間配息期別、配息門檻（N1 定義比的是
執行價 → 執行價 %）。

收益分配事項與贖回價金之計算的 DACN 寫法和說明書第 8 項相同（`jpm_dacn.WORDINGS`）。名稱（`連結股權區間配息`／
`Callable Range Accrual Coupon Note`）或 `x N1/N2` 成立就停在本範本；寫法和現行版不同 → 不支援的範本版本（範本規格 §3）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..investor_sheet import IisSheet
from ..schema import DetectionResult, Line
from . import dacn, jpm_dacn, jpm_iis
from .layout import TextIndex

TEMPLATE_ID = "jpm-zh-dacn-iis"
PARSER_VERSION = "1"
OLD_VERSION = "JPM DACN 投資人須知的寫法和現行版不同"
WHERE = "2.收益分配事項"


def _names(text: str) -> tuple[str, str]:
    """封面中文名稱、英文名稱（去空白；讀不到時空字串）。"""
    m = re.match(r"中文投資人須知(摩根大通.+?\(無擔保\)\(不保本\))(JPMorgan.+?\(Non-PrincipalProtected\))", text)
    return (m[1], m[2]) if m else ("", "")


def _terms(lines: Sequence[Line]) -> str:
    """二、境外結構型商品事項（收益分配事項與贖回價金之計算所在）去空白的全文；找不到時空字串。"""
    sec = jpm_iis._section(TextIndex(jpm_iis.body(lines)), jpm_iis.PRODUCT)
    return sec[0].text if sec else ""


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §3）：JPM 投資人須知骨架（英文名稱為 DACN 名稱）與中文名稱成立、商品家族成立後，現行版特徵全部
    成立才是本範本；名稱或 `x N1/N2` 成立的文件停在本範本（不退回 FCN 範本）。"""
    base = jpm_iis.detect(lines, jpm_dacn.NAME_EN_BODY)
    zh, en = _names(TextIndex(jpm_iis.body(lines)).text)
    terms = _terms(lines)
    failed = list(base.failed)
    if jpm_dacn.NAME_ZH_MARK not in zh:
        failed.append(f"封面中文名稱沒有「{jpm_dacn.NAME_ZH_MARK}」")
    if not jpm_dacn.is_accrual(terms):
        failed.append(f"{WHERE}沒有比執行價的「N1」定義與「x N1/N2」配息公式")
    if failed:
        claimed = jpm_dacn.has_mark(zh, en) or jpm_dacn.FAMILY_MARK in terms
        return DetectionResult(False, failed, base.evidence, claimed=claimed)
    missing = dacn.missing_wordings(terms, jpm_dacn.WORDINGS, "")
    if missing:
        return DetectionResult(False, missing, base.evidence, unsupported=f"{OLD_VERSION}：{'；'.join(missing)}")
    return DetectionResult(True, [], base.evidence)


def read(lines: Sequence[Line]) -> IisSheet:
    """照 JPM FCN 投資人須知讀出後，加讀保證期數、區間配息期別與配息門檻（範本規格 §2）。"""
    base = jpm_iis.read(lines)
    found = jpm_iis._section(TextIndex(jpm_iis.body(lines)), jpm_iis.PRODUCT)
    ti = found[0] if found else TextIndex([])
    fields = dict(base.fields)
    fields["guaranteed_periods"], accrual = jpm_dacn.formula(ti, WHERE, "guaranteed_periods")
    fields["accrual_periods"] = replace(accrual, name="accrual_periods")
    fields[dacn.FIELD] = jpm_dacn.barrier(ti, fields["strike_pct"], WHERE)
    return replace(base, fields=fields, provided=base.provided | {dacn.FIELD})

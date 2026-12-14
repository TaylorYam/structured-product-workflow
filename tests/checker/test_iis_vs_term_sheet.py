"""投資人須知欄位 = 同商品說明書欄位的共用操作 `rules/iis.vs_term_sheet`（workflow #717）。

直接打規則函式：投資人須知與說明書的讀出結果都以 dict 給（`rule_fixtures.term_sheet`），值皆虛構。
三種錯誤情形（投資人須知讀不到、沒有成對的說明書、說明書那一欄讀不到）與順序在這裡測一次；各家規則只宣告欄位對與訊息。
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from fcn_checker.investor_sheet import IisSheet
from fcn_checker.parsers.layout import TextIndex
from fcn_checker.rules import iis
from fcn_checker.rules.iis import NO_TERM_SHEET, IisIssuerContext, vs_term_sheet
from fcn_checker.schema import CheckStatus, DocKind, ParsedField
from rule_fixtures import term_sheet

PASS, MISMATCH, REVIEW = CheckStatus.PASS, CheckStatus.MISMATCH, CheckStatus.REVIEW_REQUIRED
RULES = Path(iis.__file__).parent


def ctx(ts=None, **iis_values) -> IisIssuerContext:
    """投資人須知交出 `iis_values`（值是 `ParsedField` 就照用），同商品說明書是 `ts`（None：沒有成對的說明書）。"""
    fields = {
        name: v if isinstance(v, ParsedField) else ParsedField.present(name, v, []) for name, v in iis_values.items()
    }
    return IisIssuerContext(IisSheet(fields, TextIndex([]), frozenset(fields)), ts)


def test_equal_values_pass_and_the_item_is_the_term_sheet():
    r = vs_term_sheet(ctx(term_sheet(day_count="1/1"), day_count="1/1"), "iis.x", "day_count", "計息天數慣例")

    assert (r.status, r.expected, r.actual, r.rule_id, r.field) == (PASS, "1/1", "1/1", "iis.x", "day_count")
    assert r.item.name == "計息天數慣例"
    assert r.document == DocKind.IIS


def test_different_values_are_a_mismatch_with_the_messages():
    r = vs_term_sheet(
        ctx(term_sheet(day_count="1/1"), day_count="30/360"),
        "iis.x",
        "day_count",
        "計息天數慣例",
        message="須等於說明書",
        fail_message="；請上手更正",
    )

    assert (r.status, r.reason_code, r.expected, r.actual) == (MISMATCH, "value_mismatch", "1/1", "30/360")
    assert r.message == "須等於說明書；請上手更正"


# ---------------------------------------------------------------- 三種錯誤情形與順序


def test_unreadable_iis_field_requires_review_before_looking_at_the_term_sheet():
    """投資人須知那一欄讀不到：轉人工，說明以投資人須知開頭；就算也沒有說明書，原因仍是投資人須知讀不到。"""
    missing = ParsedField.missing("day_count", "找不到計息天數")

    r = vs_term_sheet(ctx(None, day_count=missing), "iis.x", "day_count", "計息天數慣例")

    assert (r.status, r.reason_code) == (REVIEW, "document_missing")
    assert r.message.startswith("投資人須知")
    assert "找不到計息天數" in r.message


def test_no_paired_term_sheet_requires_review():
    r = vs_term_sheet(
        ctx(None, has_autocall=True), "iis.x", "has_autocall", "有無", show=lambda v: "有" if v else "沒有"
    )

    assert (r.status, r.reason_code, r.message) == (REVIEW, "term_sheet_unavailable", NO_TERM_SHEET)
    assert r.actual == "有"  # 轉人工時的投資人須知值也用顯示寫法


def test_unreadable_term_sheet_field_requires_review_naming_the_item():
    r = vs_term_sheet(ctx(term_sheet(), redemption_start="X"), "iis.x", "redemption_start", "開始受理贖回日期")

    assert (r.status, r.reason_code) == (REVIEW, "term_sheet_unavailable")
    assert r.message == "同商品說明書讀不到「開始受理贖回日期」，無法比對"
    assert r.actual == "X"


def test_unreadable_term_sheet_message_can_be_given():
    r = vs_term_sheet(
        ctx(term_sheet(), has_ki=True), "iis.x", "has_ki", "有無 KI", source="ki_type", unreadable="讀不到 KI"
    )

    assert (r.status, r.message) == (REVIEW, "讀不到 KI")


# ---------------------------------------------------------------- 各家宣告的轉換


def test_source_and_expect_derive_the_expected_value():
    """說明書欄位名不同、要推得預期值（KI 型態 → 有無 KI）。"""
    c = ctx(term_sheet(ki_type="AM"), has_ki=False)

    r = vs_term_sheet(c, "iis.x", "has_ki", "有無 KI", source="ki_type", expect=lambda ki: ki != "none")

    assert (r.status, r.expected, r.actual) == (MISMATCH, True, False)


def test_expect_returning_none_counts_as_unreadable():
    c = ctx(term_sheet(ko_wording=("P", None)), ko_observation_start="X")

    r = vs_term_sheet(c, "iis.x", "ko_observation_start", "KO 觀察起日", source="ko_wording", expect=lambda v: v[1])

    assert (r.status, r.message) == (REVIEW, "同商品說明書讀不到「KO 觀察起日」，無法比對")


def test_several_term_sheet_fields_are_combined_and_any_unreadable_one_blocks():
    show = lambda v: f"{v[0]}{'（lookback）' if v[1] else ''}"  # noqa: E731
    both = ctx(term_sheet(kind="maxi", lookback=True), formula=("maxi", True))
    one = ctx(term_sheet(kind="maxi"), formula=("maxi", True))

    ok = vs_term_sheet(both, "iis.x", "formula", "到期公式", source=("kind", "lookback"), show=show)
    blocked = vs_term_sheet(one, "iis.x", "formula", "到期公式", source=("kind", "lookback"), show=show)

    assert (ok.status, ok.expected) == (PASS, "maxi（lookback）")
    assert (blocked.status, blocked.reason_code, blocked.actual) == (
        REVIEW,
        "term_sheet_unavailable",
        "maxi（lookback）",
    )


def test_same_decides_equality_while_results_show_the_display_form():
    """`same` 決定是否相等（例：比數值），結果上仍是 `show` 的寫法。"""
    c = ctx(term_sheet(pct=Decimal("100")), pct=Decimal("100.00"))

    r = vs_term_sheet(c, "iis.x", "pct", "贖回 %", show=lambda v: f"{v}%", same=lambda v: v)

    assert (r.status, r.expected, r.actual) == (PASS, "100%", "100.00%")


def test_without_same_the_display_forms_are_compared():
    c = ctx(term_sheet(pct=Decimal("100")), pct=Decimal("100.00"))

    r = vs_term_sheet(c, "iis.x", "pct", "贖回 %", show=lambda v: f"{v}%")

    assert r.status == MISMATCH


def test_a_lookup_function_gives_its_own_reason():
    c = ctx(term_sheet(), names=["甲"])

    r = vs_term_sheet(c, "iis.x", "names", "標的中文名稱", source=lambda ts: (None, "說明書價格表有標的沒有名稱"))

    assert (r.status, r.message) == (REVIEW, "說明書價格表有標的沒有名稱")


def test_an_already_read_value_replaces_reading_the_field():
    """出處清單的一處：投資人須知值由呼叫端給（`pf`），說明書仍讀同名欄位。"""
    c = ctx(term_sheet(redemption_b_pct=Decimal("100")))
    occ = ParsedField.present("redemption_b_pct", Decimal("100"), [])

    r = vs_term_sheet(c, "iis.x", "redemption_b_pct", "(b) 贖回 %", pf=occ)

    assert r.status == PASS


# ---------------------------------------------------------------- 守護


def test_the_iis_vs_term_sheet_flow_is_defined_only_in_iis_py():
    """「投資人須知欄位 = 同商品說明書欄位」的流程只在 `rules/iis.py`；各家規則宣告欄位對與訊息後呼叫它。"""
    pattern = re.compile(r"^def _?vs_term_sheet\b", re.MULTILINE)
    defined = sorted(p.name for p in RULES.glob("*.py") if pattern.search(p.read_text(encoding="utf-8")))

    assert defined == ["iis.py"]

"""CA DACN 黑箱回歸（workflow #600）：合成說明書與投資人須知（ca_synth.DacnSpec）經批量入口核對。

反例依 docs/checker/rules/ca-dacn-check-rules.md §7：正式條款正確、但其他出處錯時只判那一處。
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import fitz
import pytest

from ca_synth import CHECKS, DACN_CHECKS, DacnSpec, Spec, StepdownSpec, build_pdf
from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import CA, CA_BEN, CA_DACN, CA_STEPDOWN, CA_SUPER_BULL, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged, iis_path
from harness import results as rule
from pdf_writer import Edit
from reference_synth import DACN_PRODUCT, REFERENCE_HEADERS

# 3 檔美股、6 個月、KO 每日＋記憶式、無 KI、保證 1 期 = Non-Call 1、年利率 9%（月配息率 0.7500%、固定配息 75.00 美元）、
# 執行價 = 配息觸發價 70%；情境二 ×(10/20)：Y = 0.3750%、B = 37.50、累積 75.00 + 37.50 × 5 = 262.50；情境三 ×(0/20)：累積 75.00
D0 = DacnSpec()
WITH_BARRIER = [*REFERENCE_HEADERS, "配息門檻(%)"]
check_pair, check = DACN_CHECKS.check_pair, DACN_CHECKS.check
ACCRUAL_2 = "×(10/20)＝10,000 × 0.3750%＝ 37.50 美元"


def lines_of(path: Path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


def only(report, rule_id: str, status: S = S.MISMATCH) -> None:
    """只有 `rule_id` 判錯（狀態 `status`）。"""
    assert flagged(report, rule_id, status), problems(report)
    assert {r for r, _, _ in problems(report)} == {rule_id}, problems(report)


def calc_problems(report) -> dict[str, S]:
    """`doc.scenario_calculations` 不是 PASS 的欄位與狀態（其他規則要全部通過）。"""
    assert {r for r, _, _ in problems(report)} <= {"doc.scenario_calculations"}, problems(report)
    return {x.field: x.status for x in rule(report, "doc.scenario_calculations") if x.status != S.PASS}


# ---------------------------------------------------------------- 支援的型態


@pytest.mark.parametrize(
    ("spec", "headers"),
    [
        (D0, None),
        (D0, WITH_BARRIER),
        (DacnSpec(annual=Decimal("10.20"), count=2, tenor=12, ki="AM", strike=Decimal("65.00")), WITH_BARRIER),
        (DacnSpec(count=4, tenor=9, strike=Decimal("73.00"), annual=Decimal("15.60")), None),
    ],
    ids=["no-column", "with-column", "2ul-12m-ki-am", "4ul-9m"],
)
def test_supported_dacn_pairs_pass_and_fill(tmp_path, spec, headers):
    ts, iis = check_pair(tmp_path, spec, headers=headers)
    assert ts.report.template == CA_DACN.template_id
    assert iis.report.template == CA_DACN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    barrier = rule(ts.report, "field.coupon_barrier_pct")[0]
    assert barrier.status == S.PASS and barrier.actual == spec.strike
    assert ("沒有配息門檻欄" in barrier.message) == (headers is None)
    for rid in (
        "doc.guaranteed_periods",
        "doc.coupon_periods",
        "doc.scenario_guaranteed_periods",
        "doc.template_variant",
        "doc.scenario_calculations",
        "derive.monthly_coupon",
        "scenario.params",
        "scenario.reprint",
        "standard.product_name",
    ):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    for rid in ("iis.guaranteed_periods", "iis.coupon_periods", "iis.monthly_coupon"):
        assert [x.status for x in rule(iis.report, rid)] == [S.PASS], rid
    # 年利率不讀說明書（範本沒有），月配息率改比參考條件表
    assert rule(ts.report, "field.coupon_pa_pct")[0].status == S.NOT_APPLICABLE
    # 期別：第 9 項 (a)、基本假設、情境二、三；g：基本假設、情境二、三；算式：情境二、三各三項
    ranges = [x for x in rule(ts.report, "doc.coupon_periods") if not x.field.startswith("name_months")]
    assert len(ranges) == 4
    assert len(rule(ts.report, "doc.scenario_guaranteed_periods")) == 3
    calcs = {x.field: x for x in rule(ts.report, "doc.scenario_calculations")}
    assert set(calcs) == {f"情境{n}_{k}" for n in "二三" for k in ("fixed", "accrual", "total")}
    assert calcs["情境二_accrual"].expected == spec.accrued
    assert calcs["情境三_accrual"].expected == 0
    # 平均年化報酬率只核情境一
    annualized = [x for x in ts.report.results if x.field.startswith("scenario_annualized_return")]
    assert len(annualized) == 1 and "情境分析一" in annualized[0].item.name


def test_ca_templates_are_never_confused(tmp_path):
    """同一家由專到泛（DACN → Stepdown → BEN → Super Bull → FCN）：CA FCN（KO 每日也有 n/N）、Stepdown 與 DACN 各自辨識成
    自己的範本；投資人須知同理（Stepdown 的投資人須知用 FCN 範本）。"""
    cases = ((Spec(), CA, CA), (StepdownSpec(), CA_STEPDOWN, CA), (D0, CA_DACN, CA_DACN))
    for spec, ts_template, iis_template in cases:
        pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
        assert detect(lines_of(pdf))[0] is ts_template, spec
        found, _ = detect_iis(lines_of(iis_path(pdf)))
        assert found is iis_template, spec


def test_term_sheet_and_investor_sheet_are_not_taken_for_each_other(tmp_path):
    pdf = build_pdf(tmp_path / f"{D0.product_code}_TS.pdf", D0)
    ts_lines, iis_lines = (lines_of(x) for x in (pdf, iis_path(pdf)))
    assert CA_DACN.detect(ts_lines).matched
    assert CA_DACN.iis.detect(iis_lines).matched
    for template in (CA, CA_STEPDOWN, CA_BEN, CA_SUPER_BULL):
        assert not template.detect(ts_lines).matched
        assert not (template.iis and template.iis.detect(iis_lines).matched)
    assert not CA_DACN.iis.detect(ts_lines).matched
    assert not CA_DACN.detect(iis_lines).matched


@pytest.mark.parametrize(
    "spec", [Spec(), Spec(ko_obs="P"), StepdownSpec()], ids=["fcn-daily", "fcn-periodic", "stepdown"]
)
def test_fcn_documents_are_not_claimed_by_dacn(tmp_path, spec):
    """CA FCN（KO 每日型第 9 項 (a) 也有 n/N）與 Stepdown 名稱沒有「區間計息」：DACN 範本不收、也不攔下（範本規格 §8）。"""
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    for detect_doc, lines in ((CA_DACN.detect, lines_of(pdf)), (CA_DACN.iis.detect, lines_of(iis_path(pdf)))):
        result = detect_doc(lines)
        assert not result.matched and not result.claimed and not result.unsupported


# ---------------------------------------------------------------- 範本版本


def unsupported(item) -> None:
    detect_result = rule(item.report, "template.detect")[0]
    assert (detect_result.status, detect_result.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), (
        detect_result.message
    )
    assert "不能人工放行" in detect_result.message
    assert item.status_label == "不支援的範本版本" and item.release_problem


@pytest.mark.parametrize(
    "edit",
    [
        Edit("於各配息期(i):", "於各配息期:", "ts.art9"),
        Edit("且未發生「中斷日」之預定交易日總數", "且未發生「市場中斷事件」之預定交易日總數", "ts.art9"),
        Edit("其後無任何配息金額給付。", "其後仍按比例給付配息金額。", "ts.art9"),
        Edit("結束日期（不含）", "結束日期（含）", "ts.art9"),
        Edit("執行價/配息觸發價", "執行價", "ts.art9"),
        Edit("個配息期：區間累積配息", "個配息期：浮動配息", "ts.art16"),
    ],
    ids=["opening", "n-definition", "after-ko", "N-definition", "strike-head", "art16-rate"],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edit):
    ts, _ = check_pair(tmp_path, edits=[edit])
    unsupported(ts)


def test_other_investor_sheet_wording_is_not_supported(tmp_path):
    ts, iis = check_pair(tmp_path, edits=[Edit("結束日期（不含）", "結束日期（含）", "iis.coupon")])
    assert ts.report.status == S.PASS, problems(ts.report)
    unsupported(iis)


def test_accrual_definition_against_another_price_is_not_dacn(tmp_path):
    """n 定義改成比執行價：商品家族條件不成立；名稱仍有「區間計息」→ 停在 DACN 範本、範本未知（不退回 FCN 範本）。"""
    ts, _ = check_pair(tmp_path, edits=[Edit("等於或高於其配息觸發價", "等於或高於其執行價", "ts.art9")])
    detect_result = rule(ts.report, "template.detect")[0]
    assert (detect_result.status, detect_result.reason_code) == (S.REVIEW_REQUIRED, "template_unknown")
    assert "配息觸發價" in detect_result.message


def test_fixed_coupon_name_on_the_cover_is_not_fcn(tmp_path):
    """封面與第一章中文名稱寫「固定配息」、英文仍是 Range Accrual：DACN 名稱條件不成立、FCN 英文條件也不成立 → 範本未知。"""
    edits = [Edit("計價區間計息", "計價固定配息", where) for where in ("ts.cover", "ts.art1")]
    ts, _ = check_pair(tmp_path, edits=edits)
    detect_result = rule(ts.report, "template.detect")[0]
    assert (detect_result.status, detect_result.reason_code) == (S.REVIEW_REQUIRED, "template_unknown")


def test_trade_date_before_june_2026_with_current_wording_is_checked(tmp_path):
    """交易日早於 2026-06-01、寫法和現行版相同 → 照現行版範本核對（版本只看寫法，workflow #409）。"""
    spec = D0.with_(trade_date=dt.date(2026, 3, 2), issue_date=dt.date(2026, 3, 9))
    ts, iis = check_pair(tmp_path, spec)
    assert (ts.report.template, iis.report.template) == (CA_DACN.template_id, CA_DACN.iis.template_id)
    assert not flagged(ts.report, "template.detect") and not flagged(iis.report, "template.detect")


@pytest.mark.parametrize(
    ("spec", "product"),
    [(D0, "FCN"), (D0, None), (Spec(), DACN_PRODUCT)],
    ids=["dacn-booked-as-fcn", "dacn-blank-product", "fcn-as-dacn"],
)
def test_product_must_match_the_template_family(tmp_path, spec, product):
    ts, iis = CHECKS.check_pair(tmp_path, spec, Product=product)
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED)
        assert item.unsupported_variant and item.release_problem


@pytest.mark.parametrize(
    ("spec", "aspect"),
    [
        (DacnSpec(count=1), "單一標的"),
        (DacnSpec(memory=False), "非記憶式"),
        (DacnSpec(ki="D"), "KI 每日觀察"),
        (DacnSpec(ko_obs="P"), "KO 每期觀察"),
    ],
    ids=["single", "non-memory", "ki-daily", "ko-periodic"],
)
def test_unsampled_variants_need_review(tmp_path, spec, aspect):
    r = check(tmp_path, spec)
    variant = rule(r, "doc.template_variant")[0]
    assert variant.status == S.REVIEW_REQUIRED and aspect in variant.message, variant.message


# ---------------------------------------------------------------- 配息門檻（= 執行價）


def test_coupon_barrier_column_differs(tmp_path):
    r = check(tmp_path, headers=WITH_BARRIER, **{"配息門檻(%)": 71.0})
    only(r, "field.coupon_barrier_pct")


@pytest.mark.parametrize("value", [None, "-"], ids=["blank", "dash"])
def test_a_blank_barrier_cell_is_compared_with_the_strike(tmp_path, value):
    r = check(tmp_path, headers=WITH_BARRIER, **{"配息門檻(%)": value})
    assert r.status == S.PASS, problems(r)
    assert "該列配息門檻空白，和 K(%) 比" in rule(r, "field.coupon_barrier_pct")[0].message


def test_without_the_column_the_barrier_is_compared_with_the_strike(tmp_path):
    r = check(tmp_path, **{"K(%)": 71.0})
    assert flagged(r, "field.coupon_barrier_pct", S.MISMATCH), problems(r)
    assert flagged(r, "field.strike_pct", S.MISMATCH)


def test_barrier_evidence_cites_the_accrual_definition(tmp_path):
    r = check(tmp_path, headers=WITH_BARRIER)
    texts = "".join(e.text for e in rule(r, "field.coupon_barrier_pct")[0].document_evidence).replace(" ", "")
    assert "等於或高於其配息觸發價" in texts and "執行價/配息觸發價" in texts


# ---------------------------------------------------------------- 配息率（說明書沒有年利率）


def test_monthly_coupon_is_compared_with_the_reference_annual_rate(tmp_path):
    """參考條件表年利率和說明書配息表 ÷ 12 不符：月配息率、情境一平均年化報酬率、投資人須知換算年利率都判錯。"""
    ts, iis = check_pair(tmp_path, **{"Coupon p.a. (%)": 9.6})
    assert flagged(ts.report, "derive.monthly_coupon", S.MISMATCH), problems(ts.report)
    assert flagged(ts.report, "scenario.params", S.MISMATCH)
    assert flagged(iis.report, "field.coupon_pa_pct", S.MISMATCH), problems(iis.report)


@pytest.mark.parametrize(
    "edit",
    [
        Edit("固定配息0.7500%", "固定配息0.7600%", "ts.art16"),
        Edit("區間累積配息0.7500% x", "區間累積配息0.7600% x", "ts.art16"),
        Edit("× 0.7500%×(10/20)", "× 0.7600%×(10/20)", "ts.art16.二"),
        Edit("× 0.7500%×(0/20)", "× 0.7600%×(0/20)", "ts.art16.三"),
        Edit("＝10,000 × 0.3750%", "＝1,000 × 0.3750%", "ts.art16.二"),
        Edit("（平均年化報酬率：9.00%）", "（平均年化報酬率：9.10%）", "ts.art16"),
    ],
    ids=[
        "assumed-fixed",
        "assumed-accrual",
        "scenario2-accrual-rate",
        "scenario3-accrual-rate",
        "accrual-denom",
        "scenario1-annualized",
    ],
)
def test_repeated_values_must_match_the_formal_terms(tmp_path, edit):
    """配息表配息率、面額、年利率正確，其他出處錯：只有共用情境規則那一處判錯（算式驗算用正式條款，不受影響）。"""
    ts, iis = check_pair(tmp_path, edits=[edit])
    only(ts.report, "scenario.params")
    assert iis.report.status == S.PASS, problems(iis.report)


# ---------------------------------------------------------------- 保證期數與區間累積期別


def test_guaranteed_periods_must_equal_non_call(tmp_path):
    """Non-Call 2，但第 9 項 (a) 只保證 1 期：保證期數 ≠ Non-Call（沒有樣本的型態另轉人工）。"""
    r = check(tmp_path, DacnSpec(first_callable=2))
    assert flagged(r, "doc.guaranteed_periods", S.MISMATCH), problems(r)
    assert flagged(r, "doc.template_variant", S.REVIEW_REQUIRED)


def test_other_guaranteed_period_wordings_are_not_read(tmp_path):
    """第 9 項 (a) 與投資人須知寫「於配息期(1~2)」：沒有樣本的寫法，讀不到、轉人工（不判成某個值，也不是範本版本不支援）。"""
    ts, iis = check_pair(tmp_path, DacnSpec(guaranteed="1~2"))
    assert ts.report.template == CA_DACN.template_id and iis.report.template == CA_DACN.iis.template_id
    assert flagged(ts.report, "doc.guaranteed_periods", S.REVIEW_REQUIRED), problems(ts.report)
    assert not [p for p in problems(ts.report) if p[2] == S.MISMATCH], problems(ts.report)
    only(iis.report, "iis.guaranteed_periods", S.REVIEW_REQUIRED)


def test_article9_accrual_range_must_follow_guaranteed_periods_and_tenor(tmp_path):
    """第 9 項 (a) 區間累積期別終點 ≠ 天期（第 16 項與投資人須知正確）：說明書只有第 9 項那一筆判錯，投資人須知和說明書不同。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("於配息期(2~6)，", "於配息期(2~5)，", "ts.art9")])
    only(ts.report, "doc.coupon_periods")
    assert [x.field for x in rule(ts.report, "doc.coupon_periods") if x.status == S.MISMATCH] == ["accrual_periods"]
    only(iis.report, "iis.coupon_periods")


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (Edit("第2~6 個配息期", "第3~6 個配息期", "ts.art16"), "assumed_accrual_periods"),
        (Edit("第 2~6 個月區間累積", "第 2~5 個月區間累積", "ts.art16.三"), "scenario_accrual_三"),
    ],
    ids=["assumed", "scenario3"],
)
def test_article16_accrual_ranges_must_match(tmp_path, edit, field):
    r = check(tmp_path, edits=[edit])
    only(r, "doc.coupon_periods")
    assert [x.field for x in rule(r, "doc.coupon_periods") if x.status == S.MISMATCH] == [field]


def test_investor_sheet_accrual_range_must_match(tmp_path):
    """投資人須知寫 `(2-5)`（說明書 2~6，天期 6）：只有投資人須知的期別判錯（`-` 也接受）。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("於配息期(2~6)", "於配息期(2-5)", "iis.coupon")])
    assert ts.report.status == S.PASS, problems(ts.report)
    only(iis.report, "iis.coupon_periods")
    assert rule(iis.report, "iis.coupon_periods")[0].actual == "2~5"


def test_assumed_guaranteed_period_must_match(tmp_path):
    r = check(tmp_path, edits=[Edit("第1 個配息期：固定配息", "第2 個配息期：固定配息", "ts.art16")])
    only(r, "doc.scenario_guaranteed_periods")


def test_scenario_fixed_line_with_a_range_needs_review(tmp_path):
    """情境二寫「第 1~2 個月固定配息金額」：沒有樣本的寫法，讀不到 → 轉人工（不判錯）。"""
    r = check(tmp_path, edits=[Edit("第 1 個月固定配息金額", "第 1~2 個月固定配息金額", "ts.art16.二")])
    assert flagged(r, "doc.scenario_guaranteed_periods", S.REVIEW_REQUIRED), problems(r)
    assert all(status == S.REVIEW_REQUIRED for _, _, status in problems(r)), problems(r)


# ---------------------------------------------------------------- 名稱


def test_investor_sheet_name_with_fixed_coupon_is_a_name_mismatch(tmp_path):
    """投資人須知中文名稱寫「固定配息」（英文仍是 Range Accrual）：仍辨識成 DACN 投資人須知，由名稱規則判不一致（範本規格 §3）。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("計價區間計息", "計價固定配息", "iis")])
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.template == CA_DACN.iis.template_id
    assert {r for r, _, s in problems(iis.report) if s == S.MISMATCH} == {"iis.name_zh"}, problems(iis.report)


# ---------------------------------------------------------------- 情境二、三驗算（核對規則 §3.7）


@pytest.mark.parametrize(
    ("edits", "expected"),
    [
        (
            [Edit("＝10,000 × 0.7500%＝75.00 美元", "＝10,000 × 0.7500%＝75.01 美元", "ts.art16.二")],
            {"情境二_fixed": S.MISMATCH, "情境二_total": S.MISMATCH},
        ),
        ([Edit("10,000 × 0.3750%", "10,000 × 0.3751%", "ts.art16.二")], {"情境二_accrual": S.MISMATCH}),
        (
            [
                Edit("＝ 37.50 美元", "＝ 37.51 美元", "ts.art16.二"),
                Edit("＝262.50 美元", "＝262.55 美元", "ts.art16.二"),
            ],
            {"情境二_accrual": S.MISMATCH},
        ),
        ([Edit("×(10/20)", "×(10/0)", "ts.art16.二")], {"情境二_accrual": S.REVIEW_REQUIRED}),
        ([Edit("＝262.50 美元", "＝262.51 美元", "ts.art16.二")], {"情境二_total": S.MISMATCH}),
        (
            [Edit("＝75.00 美元", "＝75.10 美元", "ts.art16.三")],
            {"情境三_fixed": S.MISMATCH},
        ),
    ],
    ids=["fixed", "y", "b", "zero-total-days", "total", "scenario3-fixed-and-total-rewritten"],
)
def test_accrual_scenario_counterexamples(tmp_path, edits, expected):
    """核對規則 §7：只有那一個情境的那一項判錯或轉人工，其他規則照樣通過。"""
    assert calc_problems(check(tmp_path, edits=edits)) == expected


def test_unreadable_accrual_line_needs_review(tmp_path):
    r = check(tmp_path, edits=[Edit("個月區間累積配息金額 ＝每單位面額", "個月區間累積配息金額 ＝面額", "ts.art16.二")])
    assert all(status == S.REVIEW_REQUIRED for _, _, status in problems(r)), problems(r)
    statuses = {x.field: x.status for x in rule(r, "doc.scenario_calculations")}
    assert statuses["情境二_accrual"] == statuses["情境二_total"] == S.REVIEW_REQUIRED


def test_assumed_days_and_later_annualized_returns_are_not_checked(tmp_path):
    """情境二改成 ×(5/10)（算出的 Y、B 相同）、平均年化報酬率改寫：不判錯（n/M 本身與情境二、三年化報酬率不核）。"""
    edits = [Edit("×(10/20)", "×(5/10)", "ts.art16.二"), Edit("5.25%", "1.23%", "ts.art16.二")]
    r = check(tmp_path, edits=edits)
    assert r.status == S.PASS, problems(r)


@pytest.mark.parametrize(("written", "expected"), [("9.38", {}), ("9.37", {"情境二_accrual": S.MISMATCH})])
def test_accrual_coupon_rounds_half_up(tmp_path, written, expected):
    """×(1/8)：10,000 × 0.7500% × 1/8 = 9.375，四捨五入（half-up）→ 9.38；寫 9.37（捨去）判錯。累積照寫的金額加總。"""
    spec = DacnSpec(days=(1, 8))
    total = Decimal("75.00") + Decimal(written) * 5
    edits = [
        Edit("＝ 9.38 美元", f"＝ {written} 美元", "ts.art16.二"),
        Edit("＝121.90 美元", f"＝{total} 美元", "ts.art16.二"),
    ]
    assert calc_problems(check(tmp_path, spec, edits=edits)) == expected


def test_a_repeated_guaranteed_line_is_ambiguous_not_missing(tmp_path):
    """第 9 項 (a) 的固定配息行出現兩處：讀不出唯一的保證期數 → 不合法（附兩處證據）、轉人工，不當成沒寫。"""
    line = "固定配息金額：於配息期(1)，每單位（張）商品面額x「配息率」；"
    r = check(tmp_path, edits=[Edit("其中，首次配息期自發行日(含)開始", line, "ts.art9")])
    result = rule(r, "doc.guaranteed_periods")[0]
    assert result.status == S.REVIEW_REQUIRED and "有 2 處" in result.message, result.message


# ---------------------------------------------------------------- 審查補的反例（§7）


@pytest.mark.parametrize(
    "edit",
    [
        Edit(
            "於配息期(1)，每單位（張）商品面額x「配息率」；",
            "於配息期(1)，每單位（張）商品面額x「固定配息率」；",
            "ts.art9",
        ),
        Edit("每單位（張）商品面額x「配息率」x (n/N)", "每單位（張）商品面額x「區間配息率」x (n/N)", "ts.art9"),
        Edit(
            "配息率：第1 個配息期：固定配息0.7500%；第2~6 個配息期：區間累積配息0.7500% x (n/N)",
            "配息率：0.7500%(年化配息率為9.00%)",
            "ts.art16",
        ),
    ],
    ids=["fixed-segment", "accrual-segment", "art16-fcn-rate"],
)
def test_more_term_sheet_wordings_are_not_supported(tmp_path, edit):
    ts, _ = check_pair(tmp_path, edits=[edit])
    unsupported(ts)


def test_article9_accrual_range_start_must_follow_guaranteed_periods(tmp_path):
    """第 9 項 (a) 區間累積期別起點 ≠ g + 1：說明書只有第 9 項那一筆判錯，投資人須知和說明書不同。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("於配息期(2~6)，", "於配息期(3~6)，", "ts.art9")])
    only(ts.report, "doc.coupon_periods")
    assert [x.field for x in rule(ts.report, "doc.coupon_periods") if x.status == S.MISMATCH] == ["accrual_periods"]
    only(iis.report, "iis.coupon_periods")


def test_coupon_table_rate_must_be_reference_annual_over_twelve(tmp_path):
    """參考條件表年利率正確、說明書配息表配息率寫錯：月配息率判錯（其他出處仍是原來的配息率，所以也和配息表不一致）。"""
    r = check(tmp_path, edits=[Edit("0.7500%", "0.7600%", "ts.art9.coupon")])
    assert [x.status for x in rule(r, "derive.monthly_coupon")] == [S.MISMATCH], problems(r)


@pytest.mark.parametrize(
    ("spec", "aspect"),
    [(DacnSpec(market="JT", currency_zh="日圓", strike=Decimal("68.00")), "日圓")],
    ids=["jpy"],
)
def test_non_usd_needs_review(tmp_path, spec, aspect):
    r = check(tmp_path, spec)
    variant = rule(r, "doc.template_variant")[0]
    assert variant.status == S.REVIEW_REQUIRED and aspect in variant.message, variant.message


def test_monthly_ki_is_an_unsupported_variant(tmp_path):
    """KI 每期觀察（MKI）：CA 的不支援樣態清單（`ki_periodic`），在型態檢查前就轉人工、不能人工放行（#386）。"""
    item = DACN_CHECKS.check_item(tmp_path, DacnSpec(ki="AM"), **{"KI(Freq)": "P"})
    result = rule(item.report, "batch.variant")[0]
    assert result.status == S.REVIEW_REQUIRED and "KI 每期觀察" in result.message, result.message
    assert item.unsupported_variant and item.release_problem

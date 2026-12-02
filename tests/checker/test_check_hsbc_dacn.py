"""HSBC DACN 黑箱回歸（workflow #644）：合成說明書與投資人須知（hsbc_synth.DacnSpec）經批量入口核對。

反例依 docs/checker/rules/hsbc-dacn-check-rules.md §7：正式條款正確、但其他出處錯時只判那一處。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from fcn_checker.issuers import HSBC, HSBC_DACN
from fcn_checker.parsers import hsbc_ben
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from hsbc_synth import CHECKS, DACN_CHECKS, DacnSpec, Spec
from pdf_writer import Edit
from reference_synth import DACN_PRODUCT, REFERENCE_HEADERS

# 美元、4 檔記憶式、6 個月、無 KI、g = Non-Call = 1、年利率 13.7%（月 1.1417%）、K% 70、區間下限價 65%、KO% 100、情境 nt = 7/20
D0 = DacnSpec()
WITH_BARRIER = [*REFERENCE_HEADERS, "配息門檻(%)"]
FAMILY = DACN_CHECKS.family(D0, headers=WITH_BARRIER)
check_pair = FAMILY.check_pair
NEW_RULES = (
    "doc.guaranteed_periods",
    "doc.coupon_periods",
    "doc.coupon_mentions",
    "doc.coupon_barrier",
    "doc.template_residue",
    "doc.scenario_guaranteed_periods",
    "doc.scenario_calculations",
    "doc.template_variant",
)
FIXED = "=美元 10,000 × 1.1417% × 1 =美元 114.17"  # 情境一、二的固定配息算式（情境三沒有 × 1）
ACCRUAL_2 = "=美元 10,000 × 1.1417% × 7/ 20 × 5 =美元 199.79"  # 情境二的區間配息（年利率 ÷ 12 不先進位）


def only(report, rule_id: str, status: S = S.MISMATCH) -> None:
    """只有 `rule_id` 判錯（狀態 `status`）。"""
    assert flagged(report, rule_id, status), problems(report)
    assert {r for r, _, _ in problems(report)} == {rule_id}, problems(report)


def fields(report, rule_id: str) -> set[str]:
    return {r.field for r in rule(report, rule_id) if r.status != S.PASS}


def variant_message(report) -> str:
    variant = rule(report, "doc.template_variant")[0]
    assert variant.status == S.REVIEW_REQUIRED, variant
    return variant.message


@pytest.mark.parametrize(
    ("spec", "headers"),
    [
        (D0, WITH_BARRIER),
        (DacnSpec(memory=False, tenor=8, annual=Decimal("18.25"), nt=11), WITH_BARRIER),
        (DacnSpec(barrier=Decimal("70.0000"), ko=Decimal("95.0000")), WITH_BARRIER),
    ],
    ids=["default", "no-memory-8m", "barrier-equals-strike"],
)
def test_supported_dacn_pairs_pass(tmp_path, spec, headers):
    ts, iis = check_pair(tmp_path, spec, headers=headers)
    assert ts.report.template == HSBC_DACN.template_id
    assert iis.report.template == HSBC_DACN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert ts.fills_sheet
    assert iis.report.status == S.PASS, problems(iis.report)
    for rid in (*NEW_RULES, "scenario.params", "scenario.reprint", "scenario.strike", "standard.product_name"):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    assert rule(iis.report, "iis.guaranteed_periods")[0].status == S.PASS
    assert {r.field for r in rule(ts.report, "doc.scenario_calculations")} == {
        "initial_investment",
        *(f"情境{k}_coupons" for k in (1, 2, 3)),
        "情境1_principal",
        "情境1_profit",
        "情境2_profit",
    }
    assert len(rule(ts.report, "doc.coupon_barrier")) == len(spec.underlyings)
    # 情境不交平均年化報酬率（DACN 的不是年利率，不核對）
    assert not [r for r in rule(ts.report, "scenario.params") if "annualized" in r.field]


def test_reference_without_barrier_column(tmp_path):
    """參考條件表沒有配息門檻欄：配息門檻空白和 K(%) 比；區間下限價 65% ≠ K% 70% → 不會自動通過。"""
    ts, _ = check_pair(tmp_path, D0, headers=REFERENCE_HEADERS)
    assert ts.report.status != S.PASS
    assert {r for r, _, _ in problems(ts.report)} == {"field.coupon_barrier_pct"}, problems(ts.report)


def test_hsbc_fcn_is_not_claimed_by_the_dacn_template(tmp_path):
    ts, iis = CHECKS.check_pair(tmp_path, Spec())
    assert (ts.report.template, iis.report.template) == (HSBC.template_id, HSBC.iis.template_id)
    assert ts.report.status == S.PASS, problems(ts.report)


# ---------------------------------------------------------------- 辨識與分流


@pytest.mark.parametrize(
    "edit",
    [
        Edit("為避免疑慮，Nt 不受任何調整。", "", "ts.art11"),
        Edit("第2 至6 個計息期間：每單位面額 x 變動配息率", "第2 至6 個計息期間：每單位面額 x 固定配息率", "ts.art11"),
        Edit("變動配息率= 13.7% × 1/12 × (nt/Nt)", "變動配息率= 13.7% × (nt/Nt)", "ts.art11"),
    ],
    ids=["Nt-definition", "formula", "rate"],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edit):
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


def test_other_investor_sheet_wording_is_not_supported(tmp_path):
    edit = Edit("之後每個付息日支付變動配息", "之後每個付息日支付配息", "iis.p2")
    _, iis = check_pair(tmp_path, edits=[edit])
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect


def test_accrual_definition_against_another_price_is_not_dacn(tmp_path):
    """nt 定義改成比執行價：家族條件不成立；名稱仍是 DACN → 停在 DACN 範本、範本不符（不是不支援的版本）。"""
    edit = Edit("高於或等於區間下限價的預定交易日數", "高於或等於執行價的預定交易日數", "ts.art11")
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert detect.status == S.REVIEW_REQUIRED and detect.reason_code != "template_unsupported"
    assert ts.report.template not in (HSBC_DACN.template_id, HSBC.template_id)


@pytest.mark.parametrize(
    ("spec", "product", "checks"),
    [(D0, "FCN", FAMILY), (Spec(), DACN_PRODUCT, CHECKS)],
    ids=["dacn-booked-as-fcn", "fcn-booked-as-dacn"],
)
def test_product_must_match_the_template_family(tmp_path, spec, product, checks):
    ts, iis = checks.check_pair(tmp_path, spec, Product=product)
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED)


@pytest.mark.parametrize(
    ("spec", "words"),
    [
        (DacnSpec(count=3), "3 檔標的"),
        (DacnSpec(count=5), "5 檔標的"),
        (DacnSpec(currency_zh="日圓"), "日圓計價"),
        (DacnSpec(ki="AM"), "KI 到期觀察"),
        (DacnSpec(ko_obs="P"), "KO 每期觀察"),
        (DacnSpec(first_callable=2), "保證 2 期、Non-Call 2"),
    ],
    ids=["three", "five", "JPY", "KI-AM", "KO-periodic", "g2"],
)
def test_unsampled_variants_need_review(tmp_path, spec, words):
    ts, _ = check_pair(tmp_path, spec)
    message = variant_message(ts.report)
    assert words in message and "待樣本驗證" in message, message


def test_monthly_ki_stays_manual(tmp_path):
    """KI 每期觀察（MKI）：HSBC 的不支援樣態清單擋下（停止條件核對、不能人工放行，#386），不進 DACN 範本規則。"""
    ts, _ = check_pair(tmp_path, DacnSpec(ki="P"))
    assert ts.status_label == "不支援樣態" and ts.release_problem
    assert {r for r, _, _ in problems(ts.report)} == {"batch.variant"}, problems(ts.report)


# ---------------------------------------------------------------- 配息門檻（區間下限價）


def test_reference_barrier_differs(tmp_path):
    ts, _ = check_pair(tmp_path, D0, **{"配息門檻(%)": 60.0})
    only(ts.report, "field.coupon_barrier_pct")


def test_barrier_head_differs_from_reference_and_prices(tmp_path):
    """第 12 條(1) 區間下限價欄頭寫 66%：和參考條件表不同、每列價格也不是期初 × 66%。"""
    ts, _ = check_pair(tmp_path, edits=[Edit("(即期初股價的65%)", "(即期初股價的66%)", "ts.art12.table")])
    assert flagged(ts.report, "field.coupon_barrier_pct", S.MISMATCH), problems(ts.report)
    assert len(fields(ts.report, "doc.coupon_barrier")) == len(D0.underlyings)


def test_barrier_price_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("65.0000", "65.1000", "ts.art12.table")])
    assert len(fields(ts.report, "doc.coupon_barrier")) == len(D0.underlyings), problems(ts.report)
    assert "field.coupon_barrier_pct" not in {r for r, _, _ in problems(ts.report)}


def test_barrier_head_without_pct_needs_review(tmp_path):
    """第 12 條(1) 區間下限價欄頭讀不到 %：配息門檻讀不到 → 轉人工覆核，不跳過後宣稱通過。"""
    ts, _ = check_pair(tmp_path, edits=[Edit("(即期初股價的65%)", "", "ts.art12.table")])
    assert flagged(ts.report, "doc.coupon_barrier", S.REVIEW_REQUIRED), problems(ts.report)
    assert flagged(ts.report, "field.coupon_barrier_pct", S.REVIEW_REQUIRED), problems(ts.report)


def test_barrier_price_missing_needs_review(tmp_path):
    """第 12 條(1) 區間下限價格子讀不到（寫 `-`）：價格表列數字數 ≠ 欄數、整張表無效 → 區間下限價轉人工覆核，不宣稱通過。"""
    ts, _ = check_pair(tmp_path, edits=[Edit("65.0000", "-", "ts.art12.table")])
    barrier = rule(ts.report, "doc.coupon_barrier")
    assert [(r.status, r.reason_code) for r in barrier] == [(S.REVIEW_REQUIRED, "document_invalid")], problems(
        ts.report
    )


def test_other_residue_after_the_table(tmp_path):
    edit = Edit(hsbc_ben.DIGITAL_NOTE, hsbc_ben.DIGITAL_NOTE + "[範本殘留]", "ts.art12")
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "doc.template_residue")


# ---------------------------------------------------------------- 第 11 條(1) 保證期數、期別與變動配息率


def test_guaranteed_periods_must_equal_non_call(tmp_path):
    """第 11 條(1) 寫保證 2 期（區間配息從第 3 期起）、Non-Call 是 1。"""
    edits = [
        Edit("第1 個計息期間：每單位面額 x 固定配息率", "第1 至2 個計息期間：每單位面額 x 固定配息率", "ts.art11"),
        Edit("第2 至6 個計息期間：", "第3 至6 個計息期間：", "ts.art11"),
    ]
    ts, _ = check_pair(tmp_path, edits=edits)
    assert flagged(ts.report, "doc.guaranteed_periods", S.MISMATCH), problems(ts.report)
    assert "accrual_range" not in fields(ts.report, "doc.coupon_periods")  # 區間配息接著 g，期別本身一致


def test_accrual_range_must_end_at_tenor(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("第2 至6 個計息期間：", "第2 至5 個計息期間：", "ts.art11")])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"accrual_range"}


def test_accrual_rate_differs_from_fixed(tmp_path):
    edit = Edit("變動配息率= 13.7% × 1/12 × (nt/Nt)", "變動配息率= 12.5% × 1/12 × (nt/Nt)", "ts.art11")
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "doc.coupon_mentions")
    assert fields(ts.report, "doc.coupon_mentions") == {"accrual_rate_pct"}


def test_investor_sheet_g_differs_from_term_sheet(tmp_path):
    edit = Edit("本商品於第1 個計息期間支付固定配息", "本商品於第1至2 個計息期間支付固定配息", "iis.p2")
    _, iis = check_pair(tmp_path, edits=[edit])
    assert flagged(iis.report, "iis.guaranteed_periods", S.MISMATCH), problems(iis.report)


# ---------------------------------------------------------------- 第 18 條情境的期別


def test_scenario_fixed_row_must_end_at_g(tmp_path):
    edit = Edit("第1 個至第1 個計息期間每單位面額配息金額", "第1 個至第2 個計息期間每單位面額配息金額", "ts.art18")
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert fields(ts.report, "doc.scenario_guaranteed_periods") == {f"情境{k}_guaranteed_periods" for k in (1, 2, 3)}


def test_scenario_accrual_rows_must_end_at_tenor(tmp_path):
    edit = Edit(
        "第2 個至第6 個計息期間每單位面額配息金額各為", "第2 個至第5 個計息期間每單位面額配息金額各為", "ts.art18.s2"
    )
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境2_accrual_periods"}


def test_scenario_3_no_accrual_span(tmp_path):
    edit = Edit("故在第2 個至第6 個計息期間皆無累積配息", "故在第2 個至第5 個計息期間皆無累積配息", "ts.art18.s3")
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境3_accrual_periods"}


# ---------------------------------------------------------------- 第 18 條情境驗算


def test_fixed_coupon_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("× 1.1417% =美元 114.17", "× 1.1417% =美元 114.18", "ts.art18.s3")])
    only(ts.report, "doc.scenario_calculations")
    assert fields(ts.report, "doc.scenario_calculations") == {"情境3_coupons"}


def test_accrual_coupon_from_rounded_monthly_rate(tmp_path):
    """用寫出的月利率 1.1417% 算區間配息（199.80）：要照年利率 ÷ 12 不先進位（199.79）→ 判錯。"""
    edit = Edit(ACCRUAL_2, ACCRUAL_2.replace("199.79", "199.80"), "ts.art18.s2")
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert "情境2_coupons" in fields(ts.report, "doc.scenario_calculations")
    message = next(r.message for r in rule(ts.report, "doc.scenario_calculations") if r.field == "情境2_coupons")
    assert "199.79" in message, message


def test_zero_total_days_needs_review(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("× 7/ 20 × 5", "× 7/ 0 × 5", "ts.art18.s2")])
    calc = [r for r in rule(ts.report, "doc.scenario_calculations") if r.field == "情境2_coupons"]
    assert calc and calc[0].status == S.REVIEW_REQUIRED


def test_principal_wrong(tmp_path):
    edit = Edit("× 100% =美元 10,000 × 100% =美元 10,000", "× 100% =美元 10,000 × 100% =美元 10,100", "ts.art18.s1")
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert "情境1_principal" in fields(ts.report, "doc.scenario_calculations"), problems(ts.report)


def test_profit_total_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("=美元 313.96", "=美元 314.96", "ts.art18.s2")])
    only(ts.report, "doc.scenario_calculations")
    assert fields(ts.report, "doc.scenario_calculations") == {"情境2_profit"}


def test_initial_investment_wrong(tmp_path):
    edit = Edit("每單位期初投資金額 =美元 10,000 (", "每單位期初投資金額 =美元 9,900 (", "ts.art18")
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert "initial_investment" in fields(ts.report, "doc.scenario_calculations"), problems(ts.report)


def test_scenario_without_coupon_formula_needs_review(tmp_path):
    """情境三找不到配息算式：該情境的期別與驗算都轉人工覆核，其他情境照常。"""
    ts, _ = check_pair(tmp_path, edits=[Edit("=美元 10,000 × 1.1417% =美元 114.17", "(略)", "ts.art18.s3")])
    for rid in ("doc.scenario_guaranteed_periods", "doc.scenario_calculations"):
        bad = {r.field: r.status for r in rule(ts.report, rid) if r.status != S.PASS}
        assert bad == {
            (
                "情境3_guaranteed_periods" if rid == "doc.scenario_guaranteed_periods" else "情境3_coupons"
            ): S.REVIEW_REQUIRED
        }, problems(ts.report)


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (
            Edit("× 100% =美元 10,000 × 100% =美元 10,000", "× 100%", "ts.art18.s1"),
            "情境1_principal",
        ),
        (Edit("=美元 154.13", "", "ts.art18.s1"), "情境1_profit"),
    ],
    ids=["principal", "profit"],
)
def test_missing_scenario_1_formula_needs_review(tmp_path, edit, field):
    ts, _ = check_pair(tmp_path, edits=[edit])
    calc = {r.field: r for r in rule(ts.report, "doc.scenario_calculations")}
    assert (calc[field].status, calc[field].reason_code) == (S.REVIEW_REQUIRED, "scenario_formula_unknown"), problems(
        ts.report
    )


@pytest.mark.parametrize(
    "edit",
    [
        Edit("× 1.1417% × 7/ 20 × 5", "× 1.2417% × 7/ 20 × 5", "ts.art18.s2"),
        Edit("變動配息率為：1.1417% × (nt/Nt)", "變動配息率為：1.2000% × (nt/Nt)", "ts.art18"),
    ],
    ids=["formula", "assumption"],
)
def test_scenario_monthly_rate_wrong(tmp_path, edit):
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert flagged(ts.report, "scenario.params", S.MISMATCH), problems(ts.report)


def test_assumed_days_and_annualized_returns_are_not_checked(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(nt=13), edits=[Edit("為9.99%", "為1.23%", "ts.art18.s2")])
    assert ts.report.status == S.PASS, problems(ts.report)

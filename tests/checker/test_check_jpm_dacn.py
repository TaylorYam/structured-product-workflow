"""JPM DACN 黑箱回歸（workflow #643）：合成說明書與投資人須知（jpm_synth.DacnSpec）經批量入口核對。

反例依 docs/checker/rules/jpm-dacn-check-rules.md §7：正式條款正確、但其他出處錯時只判那一處。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from fcn_checker.issuers import JPM, JPM_DACN
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from jpm_synth import CHECKS, DACN_CHECKS, DacnSpec, Spec
from pdf_writer import Edit
from reference_synth import DACN_PRODUCT, REFERENCE_HEADERS

# 美元、3 檔記憶式、6 個月、無 KI、g = Non-Call = 1、年利率 13.56%、執行價 = 配息門檻 70%、情境每期 N = 21
D0 = DacnSpec()
WITH_BARRIER = [*REFERENCE_HEADERS, "配息門檻(%)"]
FAMILY = DACN_CHECKS.family(D0, headers=WITH_BARRIER)
check_pair = FAMILY.check_pair
NEW_RULES = (
    "doc.guaranteed_periods",
    "doc.coupon_periods",
    "doc.scenario_guaranteed_periods",
    "doc.scenario_calculations",
    "doc.template_variant",
)
IIS_RULES = ("iis.guaranteed_periods", "iis.coupon_periods")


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
        (D0, REFERENCE_HEADERS),
        (DacnSpec(count=1, strike=Decimal("85.00"), ko=Decimal("102.00")), WITH_BARRIER),
        (DacnSpec(currency_zh="日圓", ki="AM", tenor=9, strike=Decimal("72.00")), WITH_BARRIER),
        (DacnSpec(count=4, tenor=12, annual=Decimal("21.30"), accrual_days=5), WITH_BARRIER),
    ],
    ids=["default-column", "default-no-column", "single", "JPY-KI-AM-9m", "four-12m"],
)
def test_supported_dacn_pairs_pass(tmp_path, spec, headers):
    ts, iis = check_pair(tmp_path, spec, headers=headers)
    assert ts.report.template == JPM_DACN.template_id
    assert iis.report.template == JPM_DACN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    for rid in (*NEW_RULES, "field.coupon_barrier_pct", "scenario.params", "standard.product_name"):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    for rid in IIS_RULES:
        assert rule(iis.report, rid) and all(x.status == S.PASS for x in rule(iis.report, rid)), rid
    barrier = rule(ts.report, "field.coupon_barrier_pct")[0]
    assert ("沒有配息門檻欄" in barrier.message) == (headers is REFERENCE_HEADERS)
    assert {r.field for r in rule(ts.report, "doc.scenario_calculations")} == {f"情境{k}_coupons" for k in (1, 2, 3)}
    # 情境不交平均年化報酬率（DACN 的不是年利率，不核對）
    assert not [r for r in rule(ts.report, "scenario.params") if "annualized" in r.field]


def test_jpm_fcn_is_not_claimed_by_the_dacn_template(tmp_path):
    ts, iis = CHECKS.check_pair(tmp_path, Spec())
    assert (ts.report.template, iis.report.template) == (JPM.template_id, JPM.iis.template_id)
    assert ts.report.status == S.PASS, problems(ts.report)


# ---------------------------------------------------------------- 辨識與分流


@pytest.mark.parametrize(
    "edits",
    [
        [Edit("N2：觀察期間(t)中，所有連結標的之觀察日天數。", "N2：觀察期間(t)中之觀察日天數。", "ts.art8")],
        [
            Edit(
                "自動提前出場配息金額：每單位面額 x 13.56% x 1/12 x n/N2",
                "自動提前出場配息金額：每單位面額 x 100%",
                "ts.art8",
            )
        ],
        [Edit("為預訂交易日且非為中斷日之日。", "為交易所營業日之日。", "ts.art8")],
        [
            Edit(
                "為免疑義，若自動提前出場事件發生於觀察期間(t)相對應之配息支付日，將不再給付上述配息金額。",
                "",
                "ts.art8",
            )
        ],
        [Edit("第1個配息金額 =", "每次配息金額 =", "ts.art15")],
    ],
    ids=["N2-definition", "ko-coupon", "observation-day", "for-avoidance", "scenario-coupon"],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edits):
    ts, _ = check_pair(tmp_path, edits=edits)
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


def test_other_investor_sheet_wording_is_not_supported(tmp_path):
    edit = Edit("N2：觀察期間(t)中，所有連結標的之觀察日天數。", "N2：觀察期間(t)中之觀察日天數。", "iis.coupon")
    _, iis = check_pair(tmp_path, edits=[edit])
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect


def test_accrual_definition_against_another_price_is_not_dacn(tmp_path):
    """N1、n 定義改成比自動提前出場價：商品家族條件不成立；名稱仍是 DACN → 停在 DACN 範本、範本不符（不是不支援的版本）。"""
    edit = Edit("大於或等於執行價(i)之觀察日天數", "大於或等於自動提前出場價(i)之觀察日天數", "ts.art8")
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert detect.status == S.REVIEW_REQUIRED and detect.reason_code != "template_unsupported"
    assert "N1" in detect.message


def test_name_without_equity_link_is_not_dacn(tmp_path):
    """英文名稱沒有 `Link to Equity Securities`（JPM 連結利率的 Range Accrual 寫法）：名稱條件不成立 → 不辨識成 DACN。"""
    edit = Edit("Link to Equity Securities Callable Range Accrual", "Callable Range Accrual", "ts.cover")
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert detect.status == S.REVIEW_REQUIRED and detect.reason_code != "template_unsupported"
    assert ts.report.template != JPM_DACN.template_id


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
        (DacnSpec(quanto=True), "Quanto"),
        (DacnSpec(count=5), "5 檔標的"),
        (DacnSpec(memory=False), "多標的非記憶式"),
        (DacnSpec(ki="D"), "KI 每日"),
        (DacnSpec(first_callable=2), "保證 2 期、Non-Call 2"),
        (DacnSpec(d4=False), "日期表 D-3 排法"),
    ],
    ids=["quanto", "five", "basket-no-memory", "KI-daily", "g2", "D-3"],
)
def test_unsampled_variants_need_review(tmp_path, spec, words):
    ts, _ = check_pair(tmp_path, spec)
    message = variant_message(ts.report)
    assert words in message and "待樣本驗證" in message, message


def test_single_underlying_without_memory_is_sampled(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(count=1))
    assert rule(ts.report, "doc.template_variant")[0].status == S.PASS


def test_monthly_ki_is_an_unsupported_variant(tmp_path):
    ts, _ = check_pair(tmp_path, D0, **{"KI(Freq)": "P"})
    assert flagged(ts.report, "batch.variant"), problems(ts.report)


# ---------------------------------------------------------------- 配息門檻（= 執行價）


def test_reference_barrier_differs(tmp_path):
    ts, _ = check_pair(tmp_path, D0, **{"配息門檻(%)": 75.0})
    only(ts.report, "field.coupon_barrier_pct")


def test_reference_ko_differs(tmp_path):
    """DACN 範本交出的 KO % 有被共用規則用到：參考條件表 `KO(%)` 和說明書不同 → KO % 判錯（KO 每日、沒有降幅）。"""
    ts, _ = check_pair(tmp_path, D0, **{"KO(%)": float(D0.ko) + 3})
    only(ts.report, "field.ko_pct")


def test_reference_barrier_blank_compares_with_strike(tmp_path):
    ts, _ = check_pair(tmp_path, D0, **{"配息門檻(%)": "-"})
    barrier = rule(ts.report, "field.coupon_barrier_pct")[0]
    assert barrier.status == S.PASS and "K(%)" in barrier.message


# ---------------------------------------------------------------- 保證期數與期別


def test_guaranteed_periods_must_equal_non_call(tmp_path):
    """第 8 項寫保證 2 期（區間配息從第 3 期起）、Non-Call 是 1。"""
    edits = [
        Edit("第1個配息金額：", "第1~2個配息金額：", "ts.art8"),
        Edit("第2~6個配息金額：", "第3~6個配息金額：", "ts.art8"),
    ]
    ts, _ = check_pair(tmp_path, edits=edits)
    assert flagged(ts.report, "doc.guaranteed_periods", S.MISMATCH), problems(ts.report)
    assert "accrual_range" not in fields(ts.report, "doc.coupon_periods")  # 區間配息接著 g，期別本身一致


def test_accrual_range_must_end_at_tenor(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("第2~6個配息金額：", "第2~5個配息金額：", "ts.art8")])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"accrual_range"}


def test_scenario_fixed_row_must_end_at_g(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("第1個配息金額 =", "第1~2個配息金額 =", "ts.art15")])
    assert fields(ts.report, "doc.scenario_guaranteed_periods") == {f"情境{k}_guaranteed_periods" for k in (1, 2, 3)}


def test_scenario_1_has_only_the_fixed_row(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(scenario1_accrual=True))
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境1_accrual_periods"}


def test_scenario_accrual_rows_must_end_at_tenor(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("第2~6個配息金額 =", "第2~5個配息金額 =", "ts.art15")])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境2_accrual_periods", "情境3_accrual_periods"}


def test_investor_sheet_g_differs_from_term_sheet(tmp_path):
    edits = [
        Edit("第1個配息金額：", "第1~2個配息金額：", "iis.coupon"),
        Edit("第2~6個配息金額：", "第3~6個配息金額：", "iis.coupon"),
    ]
    _, iis = check_pair(tmp_path, edits=edits)
    assert flagged(iis.report, "iis.guaranteed_periods", S.MISMATCH), problems(iis.report)


def test_investor_sheet_accrual_range_differs(tmp_path):
    _, iis = check_pair(tmp_path, edits=[Edit("第2~6個配息金額：", "第2~5個配息金額：", "iis.coupon")])
    only(iis.report, "iis.coupon_periods")


# ---------------------------------------------------------------- 情境驗算


def test_fixed_coupon_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("= 113.00美元", "= 114.00美元", "ts.art15")])
    assert fields(ts.report, "doc.scenario_calculations") == {f"情境{k}_coupons" for k in (1, 2, 3)}
    assert not flagged(ts.report, "doc.coupon_periods")


def test_accrual_coupon_rounding_only(tmp_path):
    """面額 × 年利率 ÷ 12 × n ÷ N 剛好在 5：文件寫捨去的值 → 判錯（half-up）。"""
    spec = DacnSpec(days=8, accrual_days=5)  # 10,000 × 13.56% ÷ 12 × 5 ÷ 8 = 70.625
    assert spec.coupon(5) == Decimal("70.63")
    ts, _ = check_pair(tmp_path, spec, edits=[Edit("= 70.63美元", "= 70.62美元", "ts.art15")])
    only(ts.report, "doc.scenario_calculations")
    assert fields(ts.report, "doc.scenario_calculations") == {"情境2_coupons"}
    assert "70.63" in next(r.message for r in rule(ts.report, "doc.scenario_calculations") if r.status != S.PASS)


def test_yen_amounts_round_to_integers(tmp_path):
    spec = DacnSpec(currency_zh="日圓", days=8, accrual_days=1)  # 1,000,000 × 13.56% ÷ 12 ÷ 8 = 1,412.5
    assert spec.coupon(1) == Decimal("1413")
    ts, _ = check_pair(tmp_path, spec)
    assert ts.report.status == S.PASS, problems(ts.report)
    for i, wrong in enumerate(("1,412", "1,412.50")):  # 捨去、沒有進位到整數
        ts, _ = check_pair(tmp_path / str(i), spec, edits=[Edit("= 1,413日圓", f"= {wrong}日圓", "ts.art15")])
        only(ts.report, "doc.scenario_calculations")


def test_zero_total_days_needs_review(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit(f"/{D0.days} =", "/0 =", "ts.art15")])
    calc = [r for r in rule(ts.report, "doc.scenario_calculations") if r.field in ("情境2_coupons", "情境3_coupons")]
    assert calc and all(r.status == S.REVIEW_REQUIRED for r in calc)


def test_scenario_rate_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit(f"x {D0.annual}% x 1/12 x ", "x 12.50% x 1/12 x ", "ts.art15")])
    assert flagged(ts.report, "scenario.params", S.MISMATCH), problems(ts.report)


def test_ko_coupon_rate_wrong(tmp_path):
    edit = Edit(f"x {D0.annual}% x 1/12 x n/N2", "x 12.50% x 1/12 x n/N2", "ts.art8")
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "derive.coupon_pa_mentions")


def test_accrual_formula_rate_differs_from_fixed(tmp_path):
    """第 8 項區間配息那行的年利率和固定配息不同：年利率有兩個值 → 轉人工覆核，不判通過。"""
    edit = Edit(f"x {D0.annual}% x 1/12 x N1/N2", "x 12.50% x 1/12 x N1/N2", "ts.art8")
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert ts.report.status != S.PASS
    assert flagged(ts.report, "field.coupon_pa_pct", S.REVIEW_REQUIRED), problems(ts.report)


def test_assumed_days_and_annualized_returns_are_not_checked(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(accrual_days=17), edits=[Edit("= 7.89%", "= 1.23%", "ts.art15")])
    assert ts.report.status == S.PASS, problems(ts.report)

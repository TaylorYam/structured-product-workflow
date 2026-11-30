"""GS DACN 黑箱回歸（workflow #601）：合成說明書與投資人須知（gs_synth.DacnSpec）經批量入口核對。

反例依 docs/checker/rules/gs-dacn-check-rules.md §7：正式條款正確、但其他出處錯時只判那一處。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from fcn_checker.issuers import GS, GS_DACN
from fcn_checker.schema import CheckStatus as S
from gs_synth import CHECKS, DACN_CHECKS, DacnSpec, Spec
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from pdf_writer import Edit
from reference_synth import DACN_PRODUCT, REFERENCE_HEADERS, price

# 3 檔記憶式、6 個月、KI 到期觀察、g = Non-Call = 2、年利率 12%、執行價 = 應計執行價格 65%、情境每期 N = 21
D0 = DacnSpec()
B70 = DacnSpec(barrier=Decimal("70.00"))  # 應計執行價格 ≠ 執行價：價格和執行價格欄不同，改字才分得開
WITH_BARRIER = [*REFERENCE_HEADERS, "配息門檻(%)"]
FAMILY = DACN_CHECKS.family(D0)
check_pair = FAMILY.check_pair
NEW_RULES = (
    "doc.accrual_strike",
    "doc.guaranteed_periods",
    "doc.coupon_periods",
    "doc.scenario_guaranteed_periods",
    "doc.scenario_calculations",
    "doc.template_variant",
)
IIS_RULES = ("iis.guaranteed_periods", "iis.coupon_periods", "iis.accrual_strike")


def only(report, rule_id: str, status: S = S.MISMATCH) -> None:
    """只有 `rule_id` 判錯（狀態 `status`）。"""
    assert flagged(report, rule_id, status), problems(report)
    assert {r for r, _, _ in problems(report)} == {rule_id}, problems(report)


def fields(report, rule_id: str) -> set[str]:
    return {r.field for r in rule(report, rule_id) if r.status != S.PASS}


@pytest.mark.parametrize(
    ("spec", "headers"),
    [
        (D0, WITH_BARRIER),
        (D0, None),
        (B70, WITH_BARRIER),
        (DacnSpec(ki="none", first_callable=1, tenor=9, count=2, annual=Decimal("9.60")), None),
        (DacnSpec(first_callable=3, tenor=12, strike=Decimal("75.00"), days=22, accrual_days=7), WITH_BARRIER),
    ],
    ids=["default-column", "default-no-column", "barrier-70", "no-KI-g1-9m", "g3-12m"],
)
def test_supported_dacn_pairs_pass(tmp_path, spec, headers):
    ts, iis = check_pair(tmp_path, spec, headers=headers)
    assert ts.report.template == GS_DACN.template_id
    assert iis.report.template == GS_DACN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    for rid in (*NEW_RULES, "field.coupon_barrier_pct", "scenario.params", "standard.product_name"):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    for rid in IIS_RULES:
        assert rule(iis.report, rid) and all(x.status == S.PASS for x in rule(iis.report, rid)), rid
    barrier = rule(ts.report, "field.coupon_barrier_pct")[0]
    assert ("沒有配息門檻欄" in barrier.message) == (headers is None)
    # 每個情境的固定列、區間累計列（情境 1 沒有）、配息總額各一筆
    calc = {r.field for r in rule(ts.report, "doc.scenario_calculations")}
    assert calc == {f"情境{k}_{x}" for k in (1, 2, 3, 4) for x in ("fixed", "accrual", "total")} - {"情境1_accrual"}
    # 每檔一筆應計執行價格（說明書與投資人須知）
    assert len([x for x in rule(ts.report, "doc.accrual_strike") if x.field.endswith(" 應計執行價格")]) == spec.count
    assert len([x for x in rule(iis.report, "iis.accrual_strike") if x.field.endswith("應計執行價格")]) == spec.count


def test_gs_fcn_is_not_claimed_by_the_dacn_template(tmp_path):
    ts, iis = CHECKS.check_pair(tmp_path, Spec())
    assert (ts.report.template, iis.report.template) == (GS.template_id, GS.iis.template_id)


# ---------------------------------------------------------------- 辨識與分流


@pytest.mark.parametrize(
    "edits",
    [
        [Edit("「應計基準」就觀察期間(t)而言，指n/N。", "「應計基準」指n/N。", "ts.art14")],
        [Edit("（各為「應計日」）", "", "ts.art14")],
        [Edit("詳見本章第15項連結標的價格表。", "詳見下表。", "ts.art14")],
        [Edit("應計執行", "應計參考", "ts.art15.table")],
        [Edit("N/A", "-", "ts.art17")],
        [Edit("× 配息率 × 應計基準", "× 配息率 × n / N", "ts.art9")],
    ],
    ids=["accrual-basis", "N-definition", "barrier-definition", "price-table-head", "scenario-NA", "article-9"],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edits):
    ts, _ = check_pair(tmp_path, edits=edits)
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


@pytest.mark.parametrize(
    "edits",
    [
        [Edit("指n/N。「n」", "指n÷N。「n」", "iis.coupon")],
        [Edit("應計執行", "應計參考", "iis.table")],
    ],
    ids=["wording", "price-table-head"],
)
def test_other_investor_sheet_wording_is_not_supported(tmp_path, edits):
    _, iis = check_pair(tmp_path, edits=edits)
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect


def test_accrual_definition_against_another_price_is_not_dacn(tmp_path):
    """n 定義改成不比應計執行價格：商品家族條件不成立；名稱仍是 DACN → 停在 DACN 範本、範本不符（不是不支援的版本）。"""
    edit = Edit("其個別之應計執行價格(i)之共同", "其個別之執行價格(i)之共同", "ts.art14")
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert detect.status == S.REVIEW_REQUIRED and detect.reason_code != "template_unsupported"
    assert "應計執行價格" in detect.message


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
        (DacnSpec(currency_zh="日圓", market="JT"), "日圓計價"),
        (DacnSpec(count=1), "單一標的、非記憶式"),  # GS 單一標的範本只有非記憶式句型
        (DacnSpec(ki="D"), "KI 每日"),
    ],
    ids=["JPY", "single", "KI-daily"],
)
def test_unsampled_variants_need_review(tmp_path, spec, words):
    ts, _ = check_pair(tmp_path, spec)
    variant = rule(ts.report, "doc.template_variant")[0]
    assert variant.status == S.REVIEW_REQUIRED and words in variant.message, variant
    assert "待樣本驗證" in variant.message


def test_monthly_ki_is_an_unsupported_variant(tmp_path):
    ts, _ = check_pair(tmp_path, D0, **{"KI(Freq)": "P"})
    assert flagged(ts.report, "batch.variant"), problems(ts.report)


# ---------------------------------------------------------------- 配息門檻（應計執行價格）


def test_reference_barrier_differs(tmp_path):
    ts, _ = check_pair(tmp_path, D0, headers=WITH_BARRIER, **{"配息門檻(%)": 70.0})
    only(ts.report, "field.coupon_barrier_pct")


def test_reference_barrier_blank_compares_with_strike(tmp_path):
    ts, _ = check_pair(tmp_path, B70, headers=WITH_BARRIER, **{"配息門檻(%)": "-"})
    assert flagged(ts.report, "field.coupon_barrier_pct", S.MISMATCH)  # 70% ≠ K 65%
    assert "K(%)" in rule(ts.report, "field.coupon_barrier_pct")[0].message


def test_price_table_head_differs_from_definition(tmp_path):
    ts, _ = check_pair(
        tmp_path, B70, headers=WITH_BARRIER, edits=[Edit("價格(i)之70.00%)", "價格(i)之75.00%)", "ts.art15.table")]
    )
    only(ts.report, "doc.accrual_strike")
    assert fields(ts.report, "doc.accrual_strike") == {"coupon_barrier_head"}


def test_one_accrual_strike_price_is_wrong(tmp_path):
    good = f"{price(B70.underlyings[0].initial, B70.barrier):,.4f}"
    bad = f"{Decimal(good.replace(',', '')) + Decimal('0.001'):,.4f}"
    ts, iis = check_pair(tmp_path, B70, headers=WITH_BARRIER, edits=[Edit(good, bad, "ts.art15.table")])
    only(ts.report, "doc.accrual_strike")
    assert len(fields(ts.report, "doc.accrual_strike")) == 1
    only(iis.report, "iis.accrual_strike")  # 投資人須知和說明書同一代號比


def test_investor_sheet_accrual_strike_head_differs(tmp_path):
    _, iis = check_pair(
        tmp_path, B70, headers=WITH_BARRIER, edits=[Edit("價格(i)之70.00%)", "價格(i)之75.00%)", "iis.table")]
    )
    only(iis.report, "iis.accrual_strike")
    assert fields(iis.report, "iis.accrual_strike") == {"accrual_strike_head"}


# ---------------------------------------------------------------- 保證期數與期別


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (Edit("就t > 2之", "就t > 3之", "ts.art9"), "第一章第 9 項 (1) (b) g"),
        (Edit("就t <= 2之", "就t <= 3之", "ts.art14"), "第一章第 14 項 (a) g"),
        (Edit("就t > 2之", "就t > 1之", "ts.art14"), "第一章第 14 項 (b) g"),
    ],
    ids=["9b", "14a", "14b"],
)
def test_guaranteed_period_places_must_agree(tmp_path, edit, field):
    ts, _ = check_pair(tmp_path, edits=[edit])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {field}


def test_guaranteed_periods_must_equal_non_call(tmp_path):
    """四處 g 都寫 1、Non-Call 是 2：保證期數 ≠ Non-Call。"""
    edits = [Edit("就t <= 2之", "就t <= 1之", "ts"), Edit("就t > 2之", "就t > 1之", "ts")]
    ts, _ = check_pair(tmp_path, edits=edits)
    assert flagged(ts.report, "doc.guaranteed_periods", S.MISMATCH), problems(ts.report)
    # 四處互相一致；情境固定列（1 - 2）與區間累計列（從 3 起）也跟著和 g 不合
    assert not fields(ts.report, "doc.coupon_periods") & {"第一章第 9 項 (1) (b) g", "第一章第 14 項 (a) g"}


def test_scenario_fixed_row_must_end_at_g(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("1 - 2", "1 - 3", "ts.art17")])
    assert fields(ts.report, "doc.scenario_guaranteed_periods") == {f"情境{k}_guaranteed_periods" for k in (1, 2, 3, 4)}


def test_scenario_1_has_only_the_fixed_row(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(scenario1_accrual=True))
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境1_accrual_periods"}


def test_scenario_accrual_rows_must_end_at_tenor(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("3 - 6", "3 - 5", "ts.art17")])
    assert fields(ts.report, "doc.coupon_periods") == {"情境3_accrual_periods", "情境4_accrual_periods"}


def test_scenario_2_last_row_must_be_the_exit_period(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit("觀察期間(3)內", "觀察期間(4)內", "ts.art17")])
    only(ts.report, "doc.coupon_periods")
    assert fields(ts.report, "doc.coupon_periods") == {"情境2_accrual_periods"}


def test_investor_sheet_g_differs_from_term_sheet(tmp_path):
    edits = [Edit("就t <= 2之", "就t <= 3之", "iis.coupon"), Edit("就t > 2之", "就t > 3之", "iis.coupon")]
    _, iis = check_pair(tmp_path, edits=edits)
    only(iis.report, "iis.guaranteed_periods")


def test_investor_sheet_two_g_differ(tmp_path):
    _, iis = check_pair(tmp_path, edits=[Edit("就t > 2之", "就t > 3之", "iis.coupon")])
    only(iis.report, "iis.coupon_periods")


# ---------------------------------------------------------------- 情境驗算


def test_fixed_coupon_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit(f"= {D0.fixed_coupon} 美元", f"= {D0.fixed_coupon + 1} 美元", "ts.art17")])
    bad = fields(ts.report, "doc.scenario_calculations")
    assert {f"情境{k}_fixed" for k in (1, 2, 3, 4)} <= bad
    assert not flagged(ts.report, "doc.coupon_periods")


def test_accrual_coupon_rounding_only(tmp_path):
    """面額 × 年利率 ÷ 12 × n ÷ N 剛好在 5：文件寫捨去的值 → 判錯（half-up）。"""
    spec = DacnSpec(days=32, accrual_days=3)  # 面額 10,000 × 12% ÷ 12 × 3 ÷ 32 = 9.375
    assert spec.accrual_coupon(3) == Decimal("9.38")
    ts, _ = check_pair(tmp_path, spec, edits=[Edit("= 9.38 美元", "= 9.37 美元", "ts.art17")])
    bad = fields(ts.report, "doc.scenario_calculations")
    assert {"情境2_accrual", "情境3_accrual"} <= bad
    msg = next(r.message for r in rule(ts.report, "doc.scenario_calculations") if r.field == "情境2_accrual")
    assert "9.38" in msg


def test_total_coupon_wrong(tmp_path):
    total = D0.total(3)
    ts, _ = check_pair(tmp_path, edits=[Edit(f"+ {total} 美元)", f"+ {total + 1} 美元)", "ts.art17")])
    assert "情境3_total" in fields(ts.report, "doc.scenario_calculations")
    assert not {f for f in fields(ts.report, "doc.scenario_calculations") if not f.endswith("_total")}


def test_zero_total_days_needs_review(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit(f"/ {D0.days}", "/ 0", "ts.art17")])
    accrual = [r for r in rule(ts.report, "doc.scenario_calculations") if r.field.endswith("_accrual")]
    assert accrual and all(r.status == S.REVIEW_REQUIRED for r in accrual)


def test_fixed_row_with_accrual_ratio_needs_review(tmp_path):
    """固定列算式多了 `× n / N`：讀不出配息表 → 轉人工（不判通過）。"""
    edit = Edit(f"{D0.annual}% / 12", f"{D0.annual}% / 12 × {D0.days} / {D0.days}", "ts.art17")
    ts, _ = check_pair(tmp_path, edits=[edit])
    calc = rule(ts.report, "doc.scenario_calculations")
    assert calc and all(r.status == S.REVIEW_REQUIRED for r in calc)


def test_scenario_rate_wrong(tmp_path):
    ts, _ = check_pair(tmp_path, edits=[Edit(f"× {D0.annual}% / 12 × ", "× 12.50% / 12 × ", "ts.art17")])
    assert flagged(ts.report, "scenario.params", S.MISMATCH), problems(ts.report)


def test_assumed_days_and_scenario_3_annualized_are_not_checked(tmp_path):
    ts, _ = check_pair(tmp_path, DacnSpec(accrual_days=17), edits=[Edit("7.65432", "1.23456", "ts.art17")])
    assert ts.report.status == S.PASS, problems(ts.report)


def test_accrual_strike_head_without_pct_needs_review(tmp_path):
    """欄還在、只是欄頭讀不到 %：不是另一個範本版本，由 `doc.accrual_strike` 轉人工覆核（核對規則 §3.4）。"""
    ts, _ = check_pair(
        tmp_path, B70, headers=WITH_BARRIER, edits=[Edit("價格(i)之70.00%)", "價格(i))", "ts.art15.table")]
    )
    assert rule(ts.report, "template.detect")[0].status == S.PASS
    assert flagged(ts.report, "doc.accrual_strike", S.REVIEW_REQUIRED), problems(ts.report)


def test_basket_without_memory_needs_review(tmp_path):
    """多標的但 KO 非記憶式（第 16 項改成單一標的的出場句、拿掉記憶提前出場事件定義）→ 沒有樣本的型態只列「非記憶式」。"""
    spec = DacnSpec()
    spec.memory = False  # 名稱也不寫記憶式
    memory = "如於任一提前出場觀察日，各連結標的(i)至少發生過一次記憶提前出場事件(i)，則視為已發生「自動提前出場事件」"
    single = "如於一提前出場觀察日之參考價格等於或高於提前出場價格，則視為已發生「自動提前出場事件」"
    definition = "「記憶提前出場事件(i)」:就連結標的(i)而言，如該連結標的(i)於任一提前出場觀察日或評價日之參考價格(i)等於或高於其提前出場價格(i)，則該連結標的(i)應視為已發生記憶提前出場事件(i)。"  # noqa: E501
    edits = [Edit(memory, single, "ts.art16"), Edit(definition, "", "ts.art16")]
    ts, _ = check_pair(tmp_path, spec, edits=edits)
    variant = rule(ts.report, "doc.template_variant")[0]
    assert variant.status == S.REVIEW_REQUIRED and "非記憶式" in variant.message, variant
    assert "單一標的" not in variant.message


def test_reference_without_barrier_column_compares_with_strike(tmp_path):
    """參考條件表沒有配息門檻欄 → 和 K(%) 比；應計執行價格 70% ≠ K 65% → 不一致。"""
    ts, _ = check_pair(tmp_path, B70)
    assert flagged(ts.report, "field.coupon_barrier_pct", S.MISMATCH), problems(ts.report)
    assert "K(%)" in rule(ts.report, "field.coupon_barrier_pct")[0].message


def test_scenario_fixed_row_rate_wrong(tmp_path):
    """只改固定列的年利率：先全部改成 12.50%，再把區間累計列（後面接 `× n / N`）改回來。"""
    edits = [
        Edit(f"× {D0.annual}% / 12", "× 12.50% / 12", "ts.art17"),
        Edit("× 12.50% / 12 × ", f"× {D0.annual}% / 12 × ", "ts.art17"),
    ]
    ts, _ = check_pair(tmp_path, edits=edits)
    assert flagged(ts.report, "scenario.params", S.MISMATCH), problems(ts.report)

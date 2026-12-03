"""CA Snowball／Snowball_Stepdown 黑箱回歸（workflow #666）：合成說明書與投資人須知（ca_synth.SnowSpec）經批量入口核對。

合成的條件組合（K%、KI%、年化紅利、KO 降幅）和真實樣本不同；每條新規則都有反例。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

import pytest

from ca_synth import (
    SNOW_CHECKS,
    SNOWBALL_PRODUCT,
    SNOWBALL_STEPDOWN_PRODUCT,
    BenSpec,
    DacnSpec,
    SbSpec,
    SnowSpec,
    Spec,
    StepdownSpec,
    build_pdf,
    row,
)
from fcn_checker import standard_fields
from fcn_checker.issuers import CA, CA_BEN, CA_DACN, CA_SNOWBALL, CA_STEPDOWN, CA_SUPER_BULL
from fcn_checker.rules import reference
from fcn_checker.schema import CheckStatus as S
from harness import check_all, flagged, iis_path
from harness import field_problems as problems
from harness import results as rule
from pdf_writer import Edit
from reference_synth import STEPDOWN_HEADERS, build_reference_sheet, price
from rule_fixtures import context, term_sheet

S0 = SnowSpec()  # Snowball_Stepdown：3 檔美元、12 個月、K 70%、KI 期末 60%、KO 100% 每期降 2、年化紅利 9.60%
SNOWBALL = SnowSpec(product=SNOWBALL_PRODUCT, step_cell=2.0)  # Snowball 表上有降幅
check, check_pair = SNOW_CHECKS.check, SNOW_CHECKS.check_pair


def compare_dates(report) -> dict:
    return {d.column: d.expected for d in report.backfill if d.column.startswith("比價日_") and d.expected != "-"}


def statuses(report, rid: str, prefix: str = "") -> set:
    return {x.status for x in rule(report, rid) if x.field.startswith(prefix)}


@pytest.mark.parametrize(
    "spec",
    [
        S0,
        SNOWBALL,
        SnowSpec(s1_total=False, note=False, annual=Decimal("7.20"), step=Decimal("0.50"), ko=Decimal("102.00")),
        SnowSpec(strike=Decimal("65.00"), ki_pct=Decimal("55.00"), annual=Decimal("10.80")),
    ],
    ids=["stepdown", "snowball", "plus-wording", "low-strike"],
)
def test_supported_snowball_pairs_pass_and_fill_compare_dates(tmp_path, spec):
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == CA_SNOWBALL.template_id
    assert iis.report.template == CA_SNOWBALL.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    # 年化紅利和 Coupon p.a. (%) 比數值；KO 降幅與每期 KO% 和表上比；Non-Call = 1
    for rid in ("field.coupon_pa_pct", "field.ko_step_pct", "field.ko_levels", "field.ko_pct"):
        assert statuses(ts.report, rid) == {S.PASS}, rid
    assert rule(ts.report, "field.first_callable_period")[0].actual == 1
    for rid in ("doc.scenario_calculations", "doc.maturity_bonus", "doc.no_coupon", "schedule.observation_order"):
        assert statuses(ts.report, rid) == {S.PASS}, rid
    assert statuses(iis.report, "iis.maturity_bonus") == {S.PASS}
    # 比價日：`比價日_m` = 第 m 個月的觀察日、`比價日_{天期}` = 期末訂價日
    expected = dict(zip((f"比價日_{m}" for m in range(1, spec.tenor + 1)), spec.ends, strict=True))
    assert compare_dates(ts.report) == expected


# ---------------------------------------------------------------- 參考條件表：紅利、KO 降幅（Snowball 空白是不降）


def test_annual_bonus_must_equal_coupon_on_the_sheet(tmp_path):
    r = check(tmp_path, S0, **{"Coupon p.a. (%)": 9.5})
    assert statuses(r, "field.coupon_pa_pct") == {S.MISMATCH}, problems(r)


def test_stepdown_step_different_from_the_sheet_is_a_mismatch(tmp_path):
    r = check(tmp_path, S0, **{"KO降幅(%)": 1.0})
    assert statuses(r, "field.ko_step_pct") == {S.MISMATCH}
    assert statuses(r, "field.ko_levels") == {S.MISMATCH}


PRODUCTS = pytest.mark.parametrize("product", [SNOWBALL_PRODUCT, SNOWBALL_STEPDOWN_PRODUCT])


@PRODUCTS
@pytest.mark.parametrize("cell", [None, "-", 0.0], ids=["blank", "dash", "zero"])
def test_blank_or_zero_step_means_no_step_down_for_both_products(tmp_path, product, cell):
    """CA 不分 Snowball 與 Snowball_Stepdown（Yam 2026-12-03 決定，#670）：表上 KO 降幅空白、`-` 或 0 都是不降（降幅 0），
    說明書每期降 → 降幅與每期 KO% 都不一致（不看 Product、不轉人工）。"""
    r = check(tmp_path, SnowSpec(product=product), **{"KO降幅(%)": cell})
    step = rule(r, "field.ko_step_pct")[0]
    assert (step.status, step.expected) == (S.MISMATCH, Decimal("0.0000")), problems(r)
    assert ("視為不降" in step.message) == (cell != 0.0)
    assert statuses(r, "field.ko_levels") == {S.MISMATCH}


@PRODUCTS
def test_step_on_the_sheet_is_compared_for_both_products(tmp_path, product):
    """表上有降幅時兩種 Product 都照數字比：= 說明書通過、不同判不一致。"""
    spec = SnowSpec(product=product, step_cell=2.0)
    assert statuses(check(tmp_path, spec), "field.ko_step_pct") == {S.PASS}
    r = check(tmp_path, spec, **{"KO降幅(%)": 1.5})
    assert statuses(r, "field.ko_step_pct") == statuses(r, "field.ko_levels") == {S.MISMATCH}


@PRODUCTS
@pytest.mark.parametrize("cell", [-1.0, "abc"], ids=["negative", "text"])
def test_invalid_snowball_step_needs_review(tmp_path, product, cell):
    r = check(tmp_path, SnowSpec(product=product), **{"KO降幅(%)": cell})
    assert rule(r, "field.ko_step_pct")[0].reason_code == "order_invalid"
    assert statuses(r, "field.ko_step_pct") == statuses(r, "field.ko_levels") == {S.REVIEW_REQUIRED}


@pytest.mark.parametrize("spec", [S0, SNOWBALL], ids=["stepdown", "snowball"])
def test_sheet_without_ko_step_column_needs_review(tmp_path, spec):
    r = check(tmp_path, spec, headers=[h for h in STEPDOWN_HEADERS if h != "KO降幅(%)"])
    assert rule(r, "field.ko_step_pct")[0].reason_code == "order_missing"
    assert statuses(r, "field.ko_step_pct") == statuses(r, "field.ko_levels") == {S.REVIEW_REQUIRED}


@pytest.mark.parametrize("product", [SNOWBALL_PRODUCT, "FCN"])
def test_ko_step_is_silent_when_the_template_has_no_step(product):
    """共用 `reference.ko_step`：說明書範本本身沒有降幅（`ko_step_pct` 不適用）的 Snowball 不產生結果；FCN 也不產生結果。
    Snowball_Stepdown 的範本沒有降幅時維持轉人工（#670 只改表上降幅的比法）。"""
    ts = term_sheet(ko_step_pct=standard_fields.absent("ko_step_pct", "KO 降幅"), ko_levels=())
    assert reference.ko_step(context(ts, "CA", product=product, ko_step_pct="-")) == []
    results = reference.ko_step(context(ts, "CA", product="Snowball_Stepdown", ko_step_pct="-"))
    assert {r.status for r in results} == {S.REVIEW_REQUIRED}


@pytest.mark.parametrize("product", ["FCN", "FCN_Stepdown", "Super Bull"])
def test_product_must_match_the_template_family(tmp_path, product):
    ts, iis = check_pair(tmp_path, S0, Product=product)
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED)
        assert item.unsupported_variant and item.release_problem


# ---------------------------------------------------------------- 說明書內部規則的反例


@pytest.mark.parametrize(
    ("edit", "rid", "field"),
    [
        # 第 9 項 (b)(i) 到期紅利 ≠ 年化紅利 × 天期 ÷ 12
        (Edit("(100%+9.60%)。", "(100%+9.70%)。", "ts.art9"), "doc.maturity_bonus", "maturity_bonus_pct"),
        # 第 15 項 (4) 沒有「無配息金額」
        (
            Edit("(4)最低保證配息率：不適用，本商品持有期間無配息金額。", "(4)最低保證配息率：不適用。", "ts.art15"),
            "doc.no_coupon",
            "no_coupon_art15",
        ),
        # 情境一贖回金額只寫紅利部分（重算 ≠ 文件）
        (Edit("＝10,080.00 美元", "＝80.00 美元", "ts.art16.s1"), "doc.scenario_calculations", "情境一_redemption"),
        (Edit("＝0.80%（", "＝0.90%（", "ts.art16.s1"), "doc.scenario_calculations", "情境一_return"),
        (Edit("報酬率：9.60%）", "報酬率：9.70%）", "ts.art16.s1"), "doc.scenario_calculations", "情境一_annualized"),
        # 情境二的紅利 ≠ 第 9 項 (b)(i)
        (
            Edit(
                "(100%+9.60%) ＝10,000 × 109.60% ＝10,960.00",
                "(100%+9.70%) ＝10,000 × 109.70% ＝10,970.00",
                "ts.art16.s2",
            ),
            "doc.scenario_calculations",
            "情境二_redemption",
        ),
        (
            Edit("(100%+9.60%) ＝10,000 × 109.60%", "(100%+9.60%) ＝10,000 × 109.70%", "ts.art16.s2"),
            "doc.scenario_calculations",
            "情境二_redemption",
        ),
        (Edit("＝9.60%（", "＝9.70%（", "ts.art16.s2"), "doc.scenario_calculations", "情境二_return"),
        (Edit("報酬率：9.60%）", "報酬率：8.60%）", "ts.art16.s2"), "doc.scenario_calculations", "情境二_annualized"),
    ],
    ids=[
        "maturity-bonus",
        "min-rate",
        "s1-amount",
        "s1-return",
        "s1-annualized",
        "s2-bonus",
        "s2-total",
        "s2-return",
        "s2-annualized",
    ],
)
def test_internal_rule_counterexamples_are_mismatches(tmp_path, edit, rid, field):
    r = check(tmp_path, S0, edits=[edit])
    assert rule(r, rid, field)[0].status == S.MISMATCH, problems(r)


def test_scenario_three_shares_are_recomputed(tmp_path):
    k = price(S0.underlyings[0].initial, S0.strike)
    shares = (Decimal(S0.denom) / k).quantize(Decimal("0.001"), ROUND_DOWN)
    r = check(tmp_path, S0, edits=[Edit(f"= {shares} 股", f"= {shares + 1} 股", "ts.art16.s3")])
    assert rule(r, "doc.scenario_calculations", "情境三_shares")[0].status == S.MISMATCH, problems(r)


def test_observation_day_far_from_the_month_needs_review(tmp_path):
    day = S0.ends[2]
    edit = Edit(S0.date(day), S0.date(day + dt.timedelta(days=20)), "ts.art9.ko")
    r = check(tmp_path, S0, edits=[edit])
    assert flagged(r, "schedule.observation_months", S.REVIEW_REQUIRED), problems(r)


@pytest.mark.parametrize("non_call", [2, 3])
def test_ko_periods_follow_non_call(tmp_path, non_call):
    """KO 月份從 Non-Call 那個月到天期前一個月（12 個月、Non-Call 3 = 第 3～11 個月；Yam 2026-12-03 決定，#670）：KO 表第 n
    列 = KO 第 n 期，KO 欄位與比價日照讀照比；Non-Call ≠ 1 沒有樣本，另由型態檢查轉人工，不會整份通過。"""
    spec = SnowSpec(first_callable=non_call)
    ts, _ = check_pair(tmp_path, spec)
    for rid in ("field.ko_step_pct", "field.ko_levels", "field.ko_pct", "doc.scenario_calculations"):
        assert statuses(ts.report, rid) == {S.PASS}, (rid, problems(ts.report))
    assert rule(ts.report, "field.first_callable_period")[0].actual == non_call
    expected = dict(zip((f"比價日_{m}" for m in (*spec.months, spec.tenor)), spec.ends, strict=True))
    assert compare_dates(ts.report) == expected
    assert flagged(ts.report, "doc.template_variant", S.REVIEW_REQUIRED)
    assert f"Non-Call {non_call}" in rule(ts.report, "doc.template_variant")[0].message
    assert ts.report.status == S.REVIEW_REQUIRED


@dataclass
class GapSpec(SnowSpec):
    """KO 表少了第 6 個月那一列（觀察月 1～5、7～11）：不是從 Non-Call 起每個月連續到天期前一個月。"""

    @property
    def months(self) -> list[int]:
        return [m for m in range(self.first_callable, self.tenor) if m != 6]


@dataclass
class ShortSpec(SnowSpec):
    """KO 表在第 10 個月就結束（觀察月 1～10）：沒有排到天期前一個月。"""

    @property
    def months(self) -> list[int]:
        return list(range(self.first_callable, self.tenor - 1))


@pytest.mark.parametrize("spec", [GapSpec(), ShortSpec()], ids=["gap", "ends-early"])
def test_ko_months_with_a_gap_need_review(tmp_path, spec):
    r = check(tmp_path, spec)
    for rid in ("field.ko_step_pct", "field.ko_levels", "field.ko_pct"):
        assert statuses(r, rid) == {S.REVIEW_REQUIRED}, rid
    assert any("不是從 Non-Call（第 1 個月）起每個月連續" in x.message for x in rule(r, "field.ko_levels"))


def test_scenario_one_bonus_must_equal_the_ko_table_row(tmp_path):
    """情境一假設第 k 個觀察日出場：贖回比例要 = KO 表第 k 列的紅利（Yam 2026-12-03 決定，SNOW-04）；對不上轉人工、不判不一致。
    改成第 2 個觀察日出場（算式照舊）：算式本身仍通過，只有紅利轉人工。"""
    edit = Edit("假設於第1 個自動提前出場觀察日", "假設於第2 個自動提前出場觀察日", "ts.art16.s1")
    r = check(tmp_path, S0, edits=[edit])
    bad = [x for x in rule(r, "doc.scenario_calculations") if x.status != S.PASS]
    assert [(x.field, x.status, x.reason_code) for x in bad] == [
        ("情境一_bonus", S.REVIEW_REQUIRED, "document_inconsistent")
    ], problems(r)
    assert f"第 2 列的自動提前出場紅利 {S0.bonus_at(2)}%" in bad[0].message


def test_scenario_one_after_the_last_ko_row_needs_review(tmp_path):
    edit = Edit("假設於第1 個自動提前出場觀察日", "假設於第12 個自動提前出場觀察日", "ts.art16.s1")
    r = check(tmp_path, S0, edits=[edit])
    s1 = rule(r, "doc.scenario_calculations", "情境一_bonus")[0]
    assert s1.status == S.REVIEW_REQUIRED and "沒有第 12 列" in s1.message


def test_exit_day_before_its_observation_day_is_a_mismatch(tmp_path):
    edit = Edit(S0.date(S0.payments[0]), S0.date(S0.ends[0] - dt.timedelta(days=1)), "ts.art9.ko")
    r = check(tmp_path, S0, edits=[edit])
    assert flagged(r, "schedule.observation_order", S.MISMATCH), problems(r)


@pytest.mark.parametrize(
    "spec",
    [SnowSpec(count=2), SnowSpec(tenor=6), SnowSpec(market="JT", currency_zh="日圓"), SnowSpec(currency_zh="人民幣")],
    ids=["2UL", "6m", "jpy", "cnh"],
)
def test_unsampled_variants_need_review(tmp_path, spec):
    r = check(tmp_path, spec)
    assert flagged(r, "doc.template_variant", S.REVIEW_REQUIRED), problems(r)


def test_investor_sheet_maturity_bonus_must_equal_the_term_sheet(tmp_path):
    _, iis = check_pair(tmp_path, S0, edits=[Edit("(100%+9.60%)。", "(100%+9.70%)。", "iis.coupon")])
    assert statuses(iis.report, "iis.maturity_bonus") == {S.MISMATCH}, problems(iis.report)


# ---------------------------------------------------------------- 範本不支援與範本互認


@pytest.mark.parametrize(
    ("spec", "edits"),
    [
        # 舊版 (b)(i)：「若未發生界限事件：投資人將會收到…」
        (S0, [Edit("(i) 若未發生界限事件，則到期贖回金額為：", "(i) 若未發生界限事件：投資人將會收到：", "ts.art9")]),
        # 舊版 (a)：x100% 沒有紅利
        (S0, [Edit("商品面額× (100% +自動提前出場紅利) 。", "商品面額x100%。", "ts.art9")]),
        # 舊版基本假設：紅利沒寫「(年化)」
        (S0, [Edit("%(年化)", "%", "ts.art16")]),
        (SnowSpec(memory=False), []),  # 非記憶式沒有樣本
        (SnowSpec(step=None), []),  # KO% 不降：Snowball 範本沒有樣本
        (SnowSpec(ko_pcts=tuple(Decimal(100 - (m % 3)) for m in range(1, 12))), []),  # 不是固定降幅
    ],
    ids=["old-maturity", "old-x100", "old-annual-label", "non-memory", "flat-ko", "uneven-step"],
)
def test_unsupported_term_sheets_stay_on_the_snowball_template(tmp_path, spec, edits):
    ts, _ = check_pair(tmp_path, spec, edits=edits)
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported")
    assert "CA Snowball" in detect.message and "不能人工放行" in detect.message
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


def test_old_investor_sheet_version_is_not_supported(tmp_path):
    edit = Edit("(i) 若未發生界限事件，則到期贖回金額為：", "(i) 若未發生界限事件：投資人將會收到：", "iis.coupon")
    _, iis = check_pair(tmp_path, S0, edits=[edit])
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported")
    assert iis.status_label == "不支援的範本版本" and iis.release_problem


def test_other_ca_templates_and_snowball_are_never_confused(tmp_path):
    specs = [
        Spec(product_code="086199990011"),
        StepdownSpec(product_code="086199990012"),
        SbSpec(product_code="086199990013"),
        BenSpec(product_code="086199990014"),
        DacnSpec(product_code="086199990015"),
        SnowSpec(product_code="086199990016"),
    ]
    templates = [CA, CA_STEPDOWN, CA_SUPER_BULL, CA_BEN, CA_DACN, CA_SNOWBALL]
    pdfs = [build_pdf(tmp_path / f"{s.product_code}_TS.pdf", s) for s in specs]
    sheet = build_reference_sheet(tmp_path / "FCN參考條件.xlsx", [row(s) for s in specs], STEPDOWN_HEADERS)
    outcome = check_all(sheet, [*pdfs, *map(iis_path, pdfs)])
    detected = {i.term_sheet.name: rule(i.report, "template.detect")[0].actual for i in outcome.items}
    expected = {p.name: t.template_id for p, t in zip(pdfs, templates, strict=True)}
    # CA FCN_Stepdown 的投資人須知由 CA FCN 投資人須知範本認（workflow #546）
    iis_templates = [CA.iis, CA.iis, CA_SUPER_BULL.iis, CA_BEN.iis, CA_DACN.iis, CA_SNOWBALL.iis]
    expected |= {iis_path(p).name: t.template_id for p, t in zip(pdfs, iis_templates, strict=True)}
    assert detected == expected

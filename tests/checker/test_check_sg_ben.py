"""SG BEN 黑箱回歸（workflow #637）：合成說明書與投資人須知（sg_synth.BenSpec）經批量入口核對。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from fcn_checker.issuers import SG_BEN
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from pdf_writer import Edit
from reference_synth import REFERENCE_HEADERS
from sg_synth import BEN_PRODUCT, CHECKS, BenSpec, Spec

B0 = BenSpec()  # 1 檔、美元、3 個月、紅利 7.25%、門檻價 = 執行價 92%（數值虛構）
HEADERS = [*REFERENCE_HEADERS, "參與率(%)"]
WITH_BARRIER = [*HEADERS, "配息門檻(%)"]

FAMILY = CHECKS.family(B0, headers=HEADERS)  # 單份核對殼（harness.SynthChecks）：預設 B0、參考條件表多參與率欄
check_pair, check = FAMILY.check_pair, FAMILY.check


def only(report, rule_id: str, status: S = S.MISMATCH) -> None:
    """只有 `rule_id` 判錯（狀態 `status`）。"""
    assert flagged(report, rule_id, status), problems(report)
    assert {r for r, _, _ in problems(report)} == {rule_id}, problems(report)


@pytest.mark.parametrize(
    ("spec", "headers"),
    [
        (B0, HEADERS),
        (B0, WITH_BARRIER),
        (BenSpec(currency_zh="境外人民幣", tenor=2, annual=Decimal("9.40"), strike=Decimal("97.50")), WITH_BARRIER),
        (BenSpec(tenor=6, annual=Decimal("12.80"), strike=Decimal("85.00")), HEADERS),
    ],
    ids=["usd-no-barrier-column", "usd-barrier-column", "cnh-2m", "usd-6m"],
)
def test_supported_ben_pairs_pass_and_fill(tmp_path, spec, headers):
    ts, iis = check_pair(tmp_path, spec, headers=headers)
    assert ts.report.template == SG_BEN.template_id
    assert iis.report.template == SG_BEN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    for rid in (
        "doc.template_variant",
        "doc.no_autocall",
        "doc.redemption_formula",
        "doc.bonus",
        "doc.barrier_prices",
        "doc.scenario_terms",
        "field.coupon_pa_pct",
        "field.participation_pct",
        "field.coupon_barrier_pct",
        "scenario.reprint",
        "scenario.params",
        "scenario.strike",
        "standard.product_name",
    ):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    for rid in ("doc.bonus", "iis.has_autocall", "field.coupon_pa_pct", "field.ki_type"):
        assert rule(iis.report, rid) and all(x.status == S.PASS for x in rule(iis.report, rid)), rid
    barrier = rule(ts.report, "field.coupon_barrier_pct")[0]
    assert ("沒有配息門檻欄" in barrier.message) == (headers is HEADERS), barrier.message


def test_term_sheet_reads_the_ben_terms(tmp_path):
    """沒有 KO（每期觀察、非記憶式、Non-Call = 天期、比價日只有最終評價日）、無 KI；紅利、參與率 0、紅利門檻 = 門檻價 %。"""
    from sg_synth import build_pdf
    from test_check_sg_dacn import lines_of

    pdf = build_pdf(tmp_path / f"{B0.product_code}_TS.pdf", B0)
    ts = SG_BEN.read(lines_of(pdf))
    f = ts.f
    assert (f("ko_observation").value, f("ko_memory").value, f("ki_type").value) == ("P", False, "none")
    assert f("first_callable_period").value == f("tenor_months").value == B0.tenor
    assert f("autocall_schedule").value.dates == {B0.tenor: B0.final_date}
    assert (f("coupon_pa_pct").value, f("participation_pct").value) == (B0.annual, 0)
    assert f("coupon_barrier_pct").value == B0.strike
    assert {m.parsed("x").value for m in ts.bonus_mentions} == {B0.annual}
    assert len(ts.bonus_mentions) == 2


@pytest.mark.parametrize(
    ("overrides", "rule_id"),
    [
        ({"Coupon p.a. (%)": 7.52}, "field.coupon_pa_pct"),
        ({"參與率(%)": 100}, "field.participation_pct"),
    ],
    ids=["bonus", "participation"],
)
def test_reference_sheet_values_are_compared(tmp_path, overrides, rule_id):
    ts, iis = check_pair(tmp_path, **overrides)
    only(ts.report, rule_id)
    if rule_id == "field.coupon_pa_pct":  # 投資人須知的紅利也和表上比
        only(iis.report, rule_id)


def test_coupon_barrier_column(tmp_path):
    """表上有配息門檻欄：說明書紅利門檻（= 第 8 項門檻價 %）和它比；不同時判不一致。"""
    r = check(tmp_path, headers=WITH_BARRIER, **{"配息門檻(%)": 88.5})
    only(r, "field.coupon_barrier_pct")


@pytest.mark.parametrize(
    "edit",
    [
        Edit("配息率 = 7.25%", "配息率 = 7.52%", "ts.art15"),
        Edit("(100%+7.25%)", "(100%+7.52%)", "ts.scen.一"),
    ],
    ids=["assumption", "scenario-1"],
)
def test_other_bonus_mentions_must_equal_article_8(tmp_path, edit):
    only(check(tmp_path, edits=[edit]), "doc.bonus")


def test_investor_sheet_bonus_must_equal_the_term_sheet(tmp_path):
    _, iis = check_pair(tmp_path, edits=[Edit("紅利= 7.25%", "紅利= 7.52%", "iis.coupon")])
    assert flagged(iis.report, "doc.bonus", S.MISMATCH), problems(iis.report)
    assert {r for r, _, _ in problems(iis.report)} == {"doc.bonus", "field.coupon_pa_pct"}, problems(iis.report)


def test_barrier_prices_are_initial_times_the_barrier(tmp_path):
    """第 8 項價格表門檻價 = 期初價格 × 門檻價 %；改錯時判不一致（重印表和第 8 項不同也一起判）。門檻價 ≠ 執行價沒有樣本，
    轉人工覆核。"""
    spec = BenSpec(barrier=Decimal("95.00"))
    r = check(tmp_path, spec, headers=WITH_BARRIER, edits=[Edit("95.0000美元", "95.1000美元", "ts.art8.table")])
    assert flagged(r, "doc.barrier_prices", S.MISMATCH), problems(r)
    assert flagged(r, "doc.template_variant", S.REVIEW_REQUIRED), problems(r)
    assert {x for x, _, _ in problems(r)} == {"doc.barrier_prices", "doc.template_variant", "scenario.reprint"}


@pytest.mark.parametrize(
    ("spec", "word"),
    [
        (BenSpec(count=2), "有 2 檔標的"),
        (BenSpec(currency_zh="日圓"), "計價幣別是日圓"),
        (BenSpec(barrier=Decimal("95.00")), "門檻價 95.00% 不等於執行價 92.00%"),
    ],
    ids=["2UL", "jpy", "barrier-not-strike"],
)
def test_unsampled_variants_go_to_manual_review(tmp_path, spec, word):
    r = check(tmp_path, spec, headers=WITH_BARRIER)
    only(r, "doc.template_variant", S.REVIEW_REQUIRED)
    assert word in rule(r, "doc.template_variant")[0].message


@pytest.mark.parametrize(
    "edits",
    [
        [Edit("大於或等於門檻價，", "大於門檻價，", "ts.art8")],
        [Edit("於到期日將實體交付", "於到期日以現金支付或實體交付", "ts.art8")],
        [Edit("参與率：本商品不適用。", "参與率：100%。", "ts.art14")],
        [Edit("股權連結結構型商品", "固定配息股權連結結構型商品", "ts.cover")],
        [Edit("Equity Linked Notes", "Bonus Equity Linked Notes", "ts.cover")],
        [Edit("期初價格：連結標的於訂價日之價格", "期初價格：連結標的於訂價日之價格；下限價：不適用", "ts.art8")],
        [Edit("紅利= 7.25%", "紅利= 7.25%；紅利= 7.25%", "ts.art8")],
    ],
    ids=["maturity-formula", "delivery", "participation", "zh-name", "en-name", "ki-price", "two-bonuses"],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edits):
    ts, _ = check_pair(tmp_path, edits=edits)
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect.message
    assert "不能人工放行" in detect.message
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


@pytest.mark.parametrize(
    "edit",
    [
        Edit("小於執行價，到期將實體交付", "小於門檻價，到期將實體交付", "iis.coupon"),
        Edit("收盤價：請參閱中文產品說明書。", "下限價：不適用。收盤價：請參閱中文產品說明書。", "iis.coupon"),
    ],
    ids=["delivery", "ki-price"],
)
def test_other_investor_sheet_wording_is_not_supported(tmp_path, edit):
    _, iis = check_pair(tmp_path, edits=[edit])
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect.message


def test_investor_sheet_autocall_paragraph_goes_to_manual_review(tmp_path):
    """收益分配事項出現「自動提前出場事件：」段：判定不出沒有自動提前出場，轉人工覆核。"""
    edit = Edit(
        "收盤價：請參閱中文產品說明書。", "自動提前出場事件：不適用。收盤價：請參閱中文產品說明書。", "iis.coupon"
    )
    _, iis = check_pair(tmp_path, edits=[edit])
    assert flagged(iis.report, "iis.has_autocall", S.REVIEW_REQUIRED), problems(iis.report)


def test_autocall_wording_in_article_12_goes_to_manual_review(tmp_path):
    """第 12 項出現自動提前出場：判定不出沒有 KO，轉人工覆核（不當成 BEN 照常比價）。"""
    r = check(tmp_path, edits=[Edit("營業日：紐約", "自動提前出場日：不適用。營業日：紐約", "ts.art12")])
    assert flagged(r, "doc.no_autocall", S.REVIEW_REQUIRED), problems(r)
    assert r.status != S.PASS


def test_scenario_titles_must_follow_the_template(tmp_path):
    r = check(tmp_path, edits=[Edit("情境二：較差情況", "情境二：一般情況", "ts.scen.二")])
    assert flagged(r, "doc.scenario_terms", S.REVIEW_REQUIRED), problems(r)


@pytest.mark.parametrize(
    ("spec", "product"),
    [(B0, "FCN"), (B0, None), (Spec(), BEN_PRODUCT)],
    ids=["ben-booked-as-fcn", "ben-blank-product", "fcn-booked-as-ben"],
)
def test_product_must_match_the_template_family(tmp_path, spec, product):
    ts, iis = check_pair(tmp_path, spec, Product=product)
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED)
        assert item.unsupported_variant and item.release_problem

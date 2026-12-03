"""SG Snowball 黑箱回歸（workflow #667）：合成說明書與投資人須知（sg_synth.SnowballSpec）經批量入口核對。

合成值刻意和真實樣本不同（紅利 9.60%／13.80%、降幅 2.5／1.5、下限價 65%／58%、執行價 72.5%／66.25%）。
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from fcn_checker.issuers import SG, SG_BEN, SG_DACN, SG_SNOWBALL
from fcn_checker.rules import review_standard, sg_snowball
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from pdf_writer import Edit
from reference_synth import REFERENCE_HEADERS, STEPDOWN_HEADERS
from sg_synth import CHECKS, SNOWBALL_PRODUCT, BenSpec, DacnSpec, SnowballSpec, Spec

S0 = SnowballSpec()  # 美元、12 個月、3 檔、Non-Call 1、KO 100% 每期降 2.5、紅利 9.60%、下限價 65%、執行價 72.5%（虛構）
S1 = SnowballSpec(annual=Decimal("13.80"), step=Decimal("1.5"), ki_pct=Decimal("58.00"), strike=Decimal("66.25"))

FAMILY = CHECKS.family(S0, headers=STEPDOWN_HEADERS)  # 單份核對殼：預設 S0、參考條件表多 KO 降幅欄
check_pair, check = FAMILY.check_pair, FAMILY.check
TS_RULES = (
    "doc.template_variant",
    "doc.redemption_formula",
    "doc.bonus_formula",
    "doc.redemption_pct",
    "doc.bonus",
    "doc.ko_memory",
    "doc.scenario_terms",
    "doc.scenario_calculations",
    "schedule.row_labels",
    "schedule.ko_table_dates",
    "field.coupon_pa_pct",
    "field.ko_step_pct",
    "field.ko_levels",
    "field.ko_pct",
    "field.ko_memory",
    "field.ki_type",
    "scenario.reprint",
    "scenario.params",
    "scenario.strike",
    "standard.product_name",
)


def only(report, *rule_ids: str, status: S = S.MISMATCH) -> None:
    """只有 `rule_ids` 判錯，且第一個的狀態是 `status`。"""
    assert flagged(report, rule_ids[0], status), problems(report)
    assert {r for r, _, _ in problems(report)} == set(rule_ids), problems(report)


def detect_unsupported(report) -> None:
    detect = rule(report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), detect.message
    assert "不能人工放行" in detect.message


# ---------------------------------------------------------------- 支援的型態


@pytest.mark.parametrize("spec", [S0, S1], ids=["step-2.5", "step-1.5"])
def test_supported_snowball_pairs_pass_and_fill(tmp_path, spec):
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == SG_SNOWBALL.template_id
    assert iis.report.template == SG_SNOWBALL.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    for rid in TS_RULES:
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    for rid in ("doc.bonus", "doc.redemption_pct", "iis.has_autocall", "field.coupon_pa_pct", "field.ki_type"):
        assert rule(iis.report, rid) and all(x.status == S.PASS for x in rule(iis.report, rid)), rid


def test_term_sheet_reads_the_snowball_terms(tmp_path):
    """紅利、每期 KO%（第 1 期 100%、每期降 2.5）、到期贖回 %、每期觀察記憶式、KI 到期觀察；紅利的其他出處有兩處。"""
    from sg_synth import build_pdf
    from test_check_sg_dacn import lines_of

    pdf = build_pdf(tmp_path / f"{S0.product_code}_TS.pdf", S0)
    ts = SG_SNOWBALL.read(lines_of(pdf))
    f = ts.f
    assert f("coupon_pa_pct").value == S0.annual
    assert (f("ko_pct").value, f("ko_step_pct").value) == (Decimal(100), Decimal("2.5"))
    assert [x.pct for x in f("ko_levels").value] == S0.ko_levels
    assert f("maturity_redemption_pct").value == S0.maturity_pct
    assert (f("ko_observation").value, f("ko_memory").value, f("ki_type").value) == ("P", True, "AM")
    assert f("first_callable_period").value == 1
    assert {m.parsed("x").value for m in ts.bonus_mentions} == {S0.annual}
    assert len(ts.bonus_mentions) == 2
    assert f("monthly_coupon_pct").status.name == "NOT_APPLICABLE"


# ---------------------------------------------------------------- 參考條件表（共用規則）


def test_bonus_is_compared_with_coupon_pa(tmp_path):
    """紅利只比文字（BEN 寫法）：表上 `Coupon p.a. (%)` 不同 → 說明書與投資人須知都判不一致。"""
    ts, iis = check_pair(tmp_path, **{"Coupon p.a. (%)": 9.65})
    only(ts.report, "field.coupon_pa_pct")
    only(iis.report, "field.coupon_pa_pct")


@pytest.mark.parametrize(
    ("value", "rule_ids", "status", "word"),
    [
        (2.0, ("field.ko_step_pct", "field.ko_levels"), S.MISMATCH, ""),
        (None, ("field.ko_step_pct", "field.ko_levels"), S.MISMATCH, "視為不降"),
        ("-", ("field.ko_step_pct", "field.ko_levels"), S.MISMATCH, "視為不降"),
        (-2.5, ("field.ko_step_pct", "field.ko_levels"), S.REVIEW_REQUIRED, "0 以上的數字"),
        ("abc", ("field.ko_step_pct", "field.ko_levels"), S.REVIEW_REQUIRED, "0 以上的數字"),
    ],
    ids=["other-step", "blank", "dash", "negative", "text"],
)
def test_ko_step_column(tmp_path, value, rule_ids, status, word):
    """Snowball 的 KO 降幅可以空白：空白或空值寫法 = 不降（說明書有降幅 → 不一致）；大於 0 照 Stepdown 比；負數或不是數字
    → 轉人工覆核（workflow #667、#666）。"""
    r = check(tmp_path, **{"KO降幅(%)": value})
    only(r, *rule_ids, status=status)
    assert word in rule(r, "field.ko_step_pct")[0].message


def test_ko_step_column_missing_goes_to_manual_review(tmp_path):
    r = check(tmp_path, headers=REFERENCE_HEADERS)
    only(r, "field.ko_step_pct", "field.ko_levels", status=S.REVIEW_REQUIRED)
    assert "沒有「KO降幅(%)」欄" in rule(r, "field.ko_step_pct")[0].message


# ---------------------------------------------------------------- 紅利、到期公式、每期 KO% 表


@pytest.mark.parametrize(
    ("edit", "rule_ids"),
    [
        (Edit("自動提前出場配息率＝9.6000% p.a.", "自動提前出場配息率＝9.6500% p.a.", "ts.art15"), ("doc.bonus",)),
        (Edit("[100%+9.60%×(1/12)]", "[100%+9.65%×(1/12)]", "ts.scen.一"), ("doc.bonus", "doc.scenario_calculations")),
    ],
    ids=["assumption", "scenario-1"],
)
def test_other_bonus_mentions_must_equal_article_8(tmp_path, edit, rule_ids):
    only(check(tmp_path, edits=[edit]), *rule_ids)


def test_bonus_period_range_must_follow_non_call_and_periods(tmp_path):
    r = check(tmp_path, edits=[Edit("×(i/12) (i=1~12)", "×(i/12) (i=2~12)", "ts.art8")])
    only(r, "doc.bonus_formula")


def test_bonus_denominator_other_than_12_goes_to_manual_review(tmp_path):
    r = check(tmp_path, edits=[Edit("×(i/12) (i=1~12)", "×(i/6) (i=1~12)", "ts.art8")])
    only(r, "doc.bonus_formula", status=S.REVIEW_REQUIRED)


def test_maturity_redemption_must_be_100_plus_bonus(tmp_path):
    """到期贖回 % = 100% + 紅利 × 期數 ÷ 12（由樣本推得，SNOW-667-13）：說明書對不上時轉人工覆核、不判不一致（情境二照
    說明書寫的比例算，情境寫的金額和第 8 項不同 → 不一致）；投資人須知的到期贖回 % 和說明書比。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("每單位面額×109.6000%", "每單位面額×109.5000%", "ts.art8")])
    only(ts.report, "doc.redemption_pct", "doc.scenario_calculations", status=S.REVIEW_REQUIRED)
    message = rule(ts.report, "doc.redemption_pct")[0].message
    assert "請人工核對" in message and "待 Yam 確認" not in message  # SNOW-667-13 已決定維持（#670）
    only(iis.report, "doc.redemption_pct")


def test_ko_table_dates_must_equal_the_date_table(tmp_path):
    first = S0.date(S0.ends[0])
    r = check(tmp_path, edits=[Edit(first, S0.date(S0.ends[0].replace(day=8)), "ts.art8.ko")])
    only(r, "schedule.ko_table_dates")


def test_final_label_must_be_on_the_last_row_only(tmp_path):
    r = check(tmp_path, SnowballSpec(label_row=11))
    assert flagged(r, "schedule.row_labels", S.MISMATCH), problems(r)


@pytest.mark.parametrize(
    "spec",
    [SnowballSpec(step=Decimal(0)), SnowballSpec(step=Decimal("-2.5"))],
    ids=["constant-ko", "step-up"],
)
def test_ko_that_does_not_step_down_is_not_supported(tmp_path, spec):
    """KO% 每期相同（降幅空白的型態）或往上升沒有樣本：辨識交出不支援的範本版本。"""
    ts, _ = check_pair(tmp_path, spec)
    detect_unsupported(ts.report)


def test_uneven_ko_step_is_not_supported(tmp_path):
    r = check(tmp_path, edits=[Edit("期初價格的92.5%", "期初價格的92%", "ts.art8.ko")])
    detect_unsupported(r)


# ---------------------------------------------------------------- 情境


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (Edit("＝100,800.00美元", "＝100,900.00美元", "ts.scen.一"), ("情境一_redemption", "情境一_return")),
        (Edit("＝0.80%", "＝0.90%", "ts.scen.一"), "情境一_return"),
        (Edit("平均年化報酬率：9.6000%", "平均年化報酬率：9.8000%", "ts.scen.一"), "情境一_annualized"),
        (Edit("＝109,600美元", "＝109,500美元", "ts.scen.二"), ("情境二_redemption", "情境二_return")),
        (Edit("＝9.60%（平均", "＝9.50%（平均", "ts.scen.二"), "情境二_return"),
        (Edit("＝137.9311", "＝137.9310", "ts.scen.三"), ("情境三_shares", "情境三_cash")),  # 畸零數跟著不對
        (Edit("= 137 單位", "= 138 單位", "ts.scen.三"), "情境三_shares"),
        (Edit("應實際交付數1,370單位", "應實際交付數1,380單位", "ts.scen.三"), "情境三_shares"),
        (Edit("×0.9311", "×0.9411", "ts.scen.三"), "情境三_cash"),
        (Edit("＝54.47美元", "＝54.37美元", "ts.scen.三"), "情境三_cash"),
        (Edit("現金544.70美元", "現金545.70美元", "ts.scen.三"), "情境三_cash"),
        (Edit("＝-19.31%", "＝-19.41%", "ts.scen.三"), "情境三_return"),
        (Edit("平均年化報酬率：-100.00%", "平均年化報酬率：-99.00%", "ts.scen.四"), "情境四_annualized"),
    ],
    ids=[
        "s1-amount",
        "s1-return",
        "s1-annualized",
        "s2-amount",
        "s2-return",
        "s3-quantity",
        "s3-whole",
        "s3-total-units",
        "s3-fraction",
        "s3-cash",
        "s3-held-cash",
        "s3-return",
        "s4-annualized",
    ],
)
def test_scenarios_are_recomputed_with_the_document_formulas(tmp_path, edit, field):
    """改一處算式的值：只有那一步判錯（贖回金額改錯時，總報酬率算式引用的金額和它不同；數額改錯時，畸零數和它不同，也一起
    判錯）。"""
    r = check(tmp_path, edits=[edit])
    only(r, "doc.scenario_calculations")
    bad = [x for x in rule(r, "doc.scenario_calculations") if x.status != S.PASS]
    expected = {field} if isinstance(field, str) else set(field)
    assert {x.field for x in bad} == expected, [(x.field, x.message) for x in bad]


@pytest.mark.parametrize("digits", [3, 4])
def test_cash_written_with_the_product_digits_passes(tmp_path, digits):
    """剩餘金額照實際乘積寫（小數超過 2 位、沒有無條件進入至 2 位；樣本寫法）也通過（Yam 2026-12-03 決定，SNOW-667-05）。"""
    r = check(tmp_path, SnowballSpec(cash_digits=digits))
    assert {x.status for x in rule(r, "doc.scenario_calculations")} == {S.PASS}, problems(r)
    assert r.status == S.PASS, problems(r)


def test_cash_with_the_product_digits_but_a_wrong_value_is_a_mismatch(tmp_path):
    r = check(tmp_path, SnowballSpec(cash_digits=4), edits=[Edit("＝54.4694美元", "＝54.4794美元", "ts.scen.三")])
    only(r, "doc.scenario_calculations")
    bad = [x for x in rule(r, "doc.scenario_calculations") if x.status != S.PASS]
    assert {x.field for x in bad} == {"情境三_cash"}


@pytest.mark.parametrize(
    ("close", "cash", "total", "issues", "review"),
    [
        ("10.00", "1.24", "12.40", [], False),  # 第 8 項：1.234 無條件進入至 2 位
        ("10.00", "1.2340", "12.34", [], False),  # 實際乘積、4 位
        ("10.00", "1.234", "12.340", [], False),  # 實際乘積、3 位
        ("10.01", "1.2352", "12.35", [], False),  # 實際乘積 1.235234 四捨五入到 4 位
        ("10.01", "1.2353", "12.35", [], False),  # 實際乘積無條件進入到 4 位（樣本有這種寫法）
        ("10.00", "1.23", "12.30", [], True),  # 2 位四捨五入、不是無條件進入：沒有決定 → 轉人工
        ("10.00", "1.2350", "12.35", ["剩餘金額"], False),  # 4 位但值不對
        ("10.01", "1.2354", "12.35", ["剩餘金額"], False),
        ("10.00", "1.25", "12.50", ["剩餘金額"], False),
        ("10.00", "1.24", "12.41", ["持有現金"], False),
    ],
    ids=[
        "ceiling",
        "product-4",
        "product-3",
        "product-half-up",
        "product-ceiling",
        "half-up-2",
        "wrong-4",
        "wrong-product",
        "wrong-2",
        "held-cash",
    ],
)
def test_cash_rule(close, cash, total, issues, review):
    """剩餘金額：第 8 項的算法（無條件進入至 2 位）或照實際乘積寫（小數超過 2 位、到文件位數四捨五入或無條件進入）都通過。"""
    w = SimpleNamespace(
        cash_close=Decimal(close), fraction=Decimal("0.1234"), cash=Decimal(cash), total_cash=Decimal(total)
    )
    got, needs_review = sg_snowball._cash(w, 10)
    assert [x[:4] for x in got] == issues and needs_review == review, got


def test_scenario_titles_must_follow_the_template(tmp_path):
    r = check(tmp_path, edits=[Edit("情境二：中間情況", "情境二：一般情況", "ts.scen.二")])
    only(r, "doc.scenario_terms", status=S.REVIEW_REQUIRED)


def test_scenario_autocall_before_non_call_is_wrong(tmp_path):
    r = check(
        tmp_path, SnowballSpec(first_callable=2), edits=[Edit("假設於第2個評價日", "假設於第1個評價日", "ts.scen.一")]
    )
    assert any(x.field == "情境一_assumed" and x.status == S.MISMATCH for x in rule(r, "doc.scenario_calculations")), (
        problems(r)
    )


# ---------------------------------------------------------------- 沒有樣本的型態


@pytest.mark.parametrize(
    ("spec", "word"),
    [
        (SnowballSpec(count=2), "有 2 檔標的"),
        (SnowballSpec(currency_zh="日圓"), "計價幣別是日圓"),
        (SnowballSpec(tenor=6), "天期 6 個月"),
        (SnowballSpec(first_callable=2), "期別對不上"),
        (SnowballSpec(ko=Decimal("105.00")), "第 1 期 KO% 是 105"),
    ],
    ids=["2UL", "jpy", "6m", "non-call-2", "ko-105"],
)
def test_unsampled_variants_go_to_manual_review(tmp_path, spec, word):
    """沒有樣本的型態：`doc.template_variant` 轉人工覆核；其他項目不會判不一致（Non-Call 2 的每期 KO% 表從第 1 期列起，
    和提前出場期數對不上，KO 也一起轉人工覆核）。"""
    r = check(tmp_path, spec)
    assert flagged(r, "doc.template_variant", S.REVIEW_REQUIRED), problems(r)
    assert word in rule(r, "doc.template_variant")[0].message
    assert {status for _, _, status in problems(r)} == {S.REVIEW_REQUIRED}, problems(r)


# ---------------------------------------------------------------- 範本辨識


@pytest.mark.parametrize(
    "edit",
    [
        Edit("所有連結標的發生記憶事件成為", "當日最差表現之連結標的收盤價大於或等於自動提前出場價成為", "ts.art8"),
        Edit("記憶事件：任何連結標的", "觀察事件：任何連結標的", "ts.art8"),
        Edit("大於或等於下限價，", "大於下限價，", "ts.art8"),
        Edit("於到期日將實體交付", "於到期日以現金支付或實體交付", "ts.art8"),
        Edit("参與率：本商品不適用。", "参與率：100%。", "ts.art14"),
        Edit("（記憶式自動提前出場）", "可自動提前出場", "ts.cover"),
        Edit("Basket of Equity Linked Notes", "Fixed Coupon Equity Linked Notes", "ts.cover"),
        Edit("目前預定的評價日與自動提前出場日如下", "目前預定之日期如下", "ts.art12"),
        Edit("主要給付項目為自動提前出場贖回金額", "主要給付項目為固定配息金額、自動提前出場贖回金額", "ts.art8"),
        Edit("個月（記憶式自動提前出場）", "個月固定配息（記憶式自動提前出場）", "ts.cover"),
    ],
    ids=[
        "event",
        "memory",
        "maturity",
        "delivery",
        "participation",
        "zh-name",
        "en-name",
        "dates",
        "fixed-coupon",
        "fixed-coupon-name",
    ],
)
def test_other_term_sheet_wording_is_not_supported(tmp_path, edit):
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect_unsupported(ts.report)
    assert ts.status_label == "不支援的範本版本" and ts.release_problem


def test_snowball_mark_without_the_family_formula_is_claimed_not_read_as_fcn(tmp_path):
    """第 8 項有「自動提前出場配息率」但自動提前出場贖回公式不同：認領文件、範本無法辨識（轉人工），不退回 SG FCN 範本。"""
    edit = Edit("×(100%+自動提前出場配息率)", "×(100%+自動提前出場配息率×2)", "ts.art8")
    ts, _ = check_pair(tmp_path, edits=[edit])
    detect = rule(ts.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unknown"), detect.message
    assert ts.report.template != SG.template_id


@pytest.mark.parametrize(
    "edit",
    [
        Edit("小於下限價，於到期日將實體交付", "小於執行價，於到期日將實體交付", "iis.coupon"),
        Edit("自動提前出場配息率＝9.60%×(i/12)", "自動提前出場配息率＝9.60%", "iis.coupon"),
        Edit("Basket of Equity Linked Notes", "Equity Linked Notes", "iis.cover"),
    ],
    ids=["delivery", "bonus", "en-name"],
)
def test_other_investor_sheet_wording_is_not_supported(tmp_path, edit):
    _, iis = check_pair(tmp_path, edits=[edit])
    detect_unsupported(iis.report)


def test_investor_sheet_bonus_must_equal_the_term_sheet(tmp_path):
    _, iis = check_pair(tmp_path, edits=[Edit("配息率＝9.60%×(i/12)", "配息率＝9.65%×(i/12)", "iis.coupon")])
    only(iis.report, "doc.bonus", "field.coupon_pa_pct")


def test_investor_sheet_currency_word_us_dollar_alias_passes(tmp_path):
    """收益分配事項的幣別寫「美金」（樣本寫法）：審查標準 [currency] 的美元別名（Yam 2026-12-03 決定，SNOW-667-09）→ 通過。"""
    _, iis = check_pair(tmp_path, edits=[Edit("計算公式以美元為計價單位", "計算公式以美金為計價單位", "iis.coupon")])
    assert iis.report.status == S.PASS, problems(iis.report)
    assert {x.status for x in rule(iis.report, "field.currency")} == {S.PASS}


def test_investor_sheet_other_currency_word_is_a_mismatch(tmp_path):
    _, iis = check_pair(tmp_path, edits=[Edit("計算公式以美元為計價單位", "計算公式以日圓為計價單位", "iis.coupon")])
    only(iis.report, "field.currency")


@pytest.mark.parametrize("where", ["ts", "iis"])
def test_guarantor_english_name_with_accents_passes(tmp_path, where):
    """保證機構英文名稱的重音字母視為無重音（Yam 2026-12-03 決定，SNOW-667-11）：各處寫 Société Générale 都通過。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("Societe Generale", "Société Générale", where)])
    report = ts.report if where == "ts" else iis.report
    assert report.status == S.PASS, problems(report)
    assert {x.status for x in rule(report, "standard.guarantor_name")} == {S.PASS}


@pytest.mark.parametrize("where", ["ts", "iis"])
def test_guarantor_english_name_with_other_letters_is_a_mismatch(tmp_path, where):
    ts, iis = check_pair(tmp_path, edits=[Edit("Societe Generale", "Societe Generali", where)])
    only((ts if where == "ts" else iis).report, "standard.guarantor_name")


def test_guarantor_name_comparison_ignores_precomposed_and_combining_accents():
    """保證機構名稱比對前的正規化：預先組好的 é 和分解式 e + U+0301 都視為無重音（workflow #670）。合成 PDF 會在組合用
    符號處斷行，分解式只做單元測試。"""
    norm = review_standard._guarantor_text
    expected = norm("法商法國興業銀行股份有限公司(Societe Generale)")
    assert norm("法商法國興業銀行股份有限公司(Société Générale)") == expected
    assert norm("法商法國興業銀行股份有限公司(Société Générale)") == expected
    assert norm("法商法國興業銀行股份有限公司(Societe Generali)") != expected


@pytest.mark.parametrize(
    ("edit", "rule_id"),
    [
        (Edit("惠譽AA", "惠譽AA-", "ts"), "standard.credit_rating"),
        (Edit("股份有限公司台北分行", "股份有限公司台北分公司", "ts.cover"), "standard.agent_name"),
        (Edit("2026年06月11日", "2025年12月18日", "ts.cover"), "standard.approval_date"),
    ],
    ids=["fitch", "agent-branch", "approval-date"],
)
def test_items_kept_as_mismatch_by_the_decisions(tmp_path, edit, rule_id):
    """Yam 2026-12-03 決定仍判不一致的項目（SNOW-667-11 惠譽評等不同、SNOW-667-07 總代理人分公司／分行與審查通過日期）。"""
    ts, _ = check_pair(tmp_path, edits=[edit])
    assert flagged(ts.report, rule_id, S.MISMATCH), problems(ts.report)


@pytest.mark.parametrize("where", ["ts", "iis"])
def test_fixed_warning_missing_one_asterisk_passes(tmp_path, where):
    """固定警語少一個「*」算通過（Yam 2026-12-03 決定，SNOW-667-07）。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("。*投資人請注意", "。投資人請注意", where)])
    report = ts.report if where == "ts" else iis.report
    assert report.status == S.PASS, problems(report)
    assert {x.status for x in rule(report, "standard.fixed_warning")} == {S.PASS}


@pytest.mark.parametrize("where", ["ts", "iis"])
def test_fixed_warning_with_a_changed_asterisk_is_a_mismatch(tmp_path, where):
    """「*」改成別的字（不是少一個）仍判不一致。"""
    ts, iis = check_pair(tmp_path, edits=[Edit("。*投資人請注意", "。＊投資人請注意", where)])
    only((ts if where == "ts" else iis).report, "standard.fixed_warning")


@pytest.mark.parametrize(
    ("spec", "template"), [(Spec(), SG), (BenSpec(), SG_BEN), (DacnSpec(), SG_DACN)], ids=["fcn", "ben", "dacn"]
)
def test_other_sg_families_are_not_claimed(tmp_path, spec, template):
    """SG FCN、BEN、DACN 的說明書與投資人須知不會被認成 Snowball（第 8 項沒有自動提前出場配息率）。"""
    ts, iis = CHECKS.check_pair(tmp_path, spec)
    assert ts.report.template == template.template_id
    assert iis.report.template == template.iis.template_id


@pytest.mark.parametrize(
    ("spec", "product"),
    [(S0, "FCN"), (S0, None), (Spec(), SNOWBALL_PRODUCT), (S0, "Snowball_Stepdown")],
    ids=["snowball-booked-as-fcn", "snowball-blank-product", "fcn-booked-as-snowball", "booked-as-snowball-stepdown"],
)
def test_product_must_match_the_template_family(tmp_path, spec, product):
    ts, iis = check_pair(tmp_path, spec, Product=product)
    for item in (ts, iis):
        assert item.unsupported_variant and item.release_problem, problems(item.report)

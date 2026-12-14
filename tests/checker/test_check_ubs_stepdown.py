"""UBS FCN_Stepdown 黑箱回歸（workflow #641）：合成說明書與投資人須知（ubs_synth.StepdownSpec）經批量入口核對。

反例依 docs/checker/rules/ubs-stepdown-check-rules.md §7、§8。投資人須知用 UBS FCN 的 `ubs-zh-iis`（商品種類由說明書把關）。
合成規格的天期、起始 KO% 與降幅都是樣本沒有的組合。
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import UBS, UBS_DACN, UBS_STEPDOWN
from fcn_checker.schema import CheckStatus as S
from harness import check_all, flagged, iis_path
from harness import field_problems as problems
from harness import results as rule
from pdf_writer import Edit
from reference_synth import STEPDOWN_HEADERS, STEPDOWN_PRODUCT, build_reference_sheet
from ubs_synth import CHECKS, STEPDOWN_CHECKS, DacnSpec, Spec, StepdownSpec, build_pdf, row

S0 = (
    STEPDOWN_CHECKS.default()
)  # D 型、記憶式、6 個月、Non-Call 1、KI 期末觀察、3 檔美股、起始 KO 104%、每期降 1.5 個百分點
STEP_RULES = ("field.ko_step_pct", "field.ko_levels")
check, check_pair = STEPDOWN_CHECKS.check, STEPDOWN_CHECKS.check_pair


def lines_of(path: Path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


def only(report, rule_ids: tuple[str, ...] | str, status: S = S.MISMATCH) -> None:
    """只有 `rule_ids` 判錯（狀態 `status`）。"""
    ids = (rule_ids,) if isinstance(rule_ids, str) else rule_ids
    for rid in ids:
        assert flagged(report, rid, status), (rid, problems(report))
    assert {r for r, _, _ in problems(report)} == set(ids), problems(report)


def unsupported(report) -> str:
    """說明書判成不支援的 Stepdown 範本版本，回傳錯訊。"""
    detect = rule(report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), problems(report)
    return detect.message


def compare_slots(report) -> dict[str, object]:
    return {d.column: d.expected for d in report.backfill if d.column.startswith("比價日_")}


@pytest.mark.parametrize(
    "spec",
    [
        S0,
        StepdownSpec(product_code="092199990004", count=2, tenor=4, ko=Decimal("101.00"), step=Decimal("2.50")),
        StepdownSpec(
            product_code="092199990005",
            count=4,
            tenor=9,
            ko=Decimal("102.00"),
            step=Decimal("1.00"),
            issue_price_amount=False,
            long_name=True,
        ),
        StepdownSpec(product_code="092199990010", table_lead="其中"),  # 八價格表前「其中」沒有冒號（workflow #712）
    ],
    ids=[
        "three-underlyings-6m",
        "two-underlyings-4m-step2.5",
        "four-underlyings-9m-long-name",
        "table-lead-no-colon",
    ],
)
def test_supported_stepdown_pairs_pass_and_fill(tmp_path, spec):
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == UBS_STEPDOWN.template_id
    assert iis.report.template == UBS.iis.template_id  # 投資人須知用 UBS FCN 的範本
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    for report in (ts.report, iis.report):
        assert all(r.rule_id != "template.product_family" for r in report.results)
    for rid in (*STEP_RULES, "field.ko_pct", "field.ko_memory", "field.underlying_prices"):
        statuses = {x.status for x in rule(ts.report, rid)}
        assert S.PASS in statuses and statuses <= {S.PASS, S.NOT_APPLICABLE}, rid  # 沒有標的的格子不適用
    levels = rule(ts.report, "field.ko_levels")[0]
    assert f"共 {spec.tenor} 期" in levels.message
    # KO 條款沒有寫出 KO %：不產生 doc.ko_pct_mentions
    assert all(r.rule_id != "doc.ko_pct_mentions" for r in ts.report.results)
    # 比價日：第 1 期到最後一期每一格都填（D 型也是，ADR 0033），最後一格 = 期末訂價日
    assert ts.fills_sheet
    slots = compare_slots(ts.report)
    filled = [slots[f"比價日_{p}"] for p in range(1, spec.tenor + 1)]
    assert filled == spec.ends and filled[-1] == spec.final_date, slots


def test_fcn_daily_still_fills_two_compare_dates(tmp_path):
    """回歸：UBS FCN D 型（KO 不降）比價日仍只填第一個可提前出場期與最後一期，中間 `-`。"""
    spec = Spec()
    report = CHECKS.check(tmp_path, spec)
    assert report.template == UBS.template_id and report.status == S.PASS, problems(report)
    slots = compare_slots(report)
    first, last = f"比價日_{spec.first_callable}", f"比價日_{spec.tenor}"
    assert slots[last] == spec.final_date and slots[first] not in ("-", None)
    assert {v for c, v in slots.items() if c not in (first, last)} == {"-"}


def test_daily_compare_dates_fill_the_blank_middle_slots(tmp_path):
    """D 型 Stepdown 表上只填開始與最後（FCN 的填法）：開始、最後照常比對，中間空白的格子回填每一期期末日。"""
    n = S0.tenor
    ends = {"比價日_1": S0.ends[0], f"比價日_{n}": S0.ends[-1]}
    report = check(tmp_path, **ends)
    assert report.status == S.PASS, problems(report)
    slots = compare_slots(report)
    assert [slots[f"比價日_{p}"] for p in range(2, n)] == S0.ends[1:-1]


def test_compare_dates_on_sheet_are_checked_not_overwritten(tmp_path):
    """D 型 Stepdown 表上已填的中間比價日照常比對：和說明書不同 → 不一致、保留原值。"""
    report = check(tmp_path, **{"比價日_3": "2026/01/02"})
    assert flagged(report, "backfill.compare_dates", S.MISMATCH), problems(report)


def test_ko_step_differs_from_sheet(tmp_path):
    report = check(tmp_path, **{"KO降幅(%)": 2.0})
    only(report, STEP_RULES)
    assert "第 2 期" in rule(report, "field.ko_levels")[0].message


@pytest.mark.parametrize("blank", [None, "-"], ids=["empty", "dash"])
def test_blank_ko_step_goes_to_review(tmp_path, blank):
    only(check(tmp_path, **{"KO降幅(%)": blank}), STEP_RULES, S.REVIEW_REQUIRED)


@pytest.mark.parametrize("value", [0.0, -1.5, "一點五"], ids=["zero", "negative", "text"])
def test_ko_step_that_is_not_a_positive_number_goes_to_review(tmp_path, value):
    report = check(tmp_path, **{"KO降幅(%)": value})
    only(report, STEP_RULES, S.REVIEW_REQUIRED)
    assert {r.reason_code for r in report.results if r.rule_id in STEP_RULES} == {"order_invalid"}


def test_sheet_without_ko_step_column_goes_to_review(tmp_path):
    report = check(tmp_path, headers=[h for h in STEPDOWN_HEADERS if h != "KO降幅(%)"])
    only(report, STEP_RULES, S.REVIEW_REQUIRED)


def test_first_period_ko_differs_from_sheet(tmp_path):
    """表上 KO(%) 不是第 1 期：KO(%) 與每期 KO% 都不一致，降幅本身沒錯。"""
    report = check(tmp_path, **{"KO(%)": 102.5})
    assert flagged(report, "field.ko_pct", S.MISMATCH) and flagged(report, "field.ko_levels", S.MISMATCH)
    assert not flagged(report, "field.ko_step_pct", S.MISMATCH)


def test_ko_price_is_initial_times_first_period_ko(tmp_path):
    wrong = float(S0.underlyings[0].initial)  # 用 100% 的價格（不是第 1 期 104%）
    only(check(tmp_path, **{"UL_1_KO價": wrong}), "field.underlying_prices")


def test_one_period_ko_in_the_table_differs(tmp_path):
    """每期 KO 表某一期寫錯（不再是固定降幅）→ 範本不支援，錯訊寫出每期 KO%。"""
    edit = Edit("期初價格之101.00%", "期初價格之100.50%", "ts.art8.kotable")
    assert "不是每期固定往下降" in unsupported(check(tmp_path, edits=[edit]))


@pytest.mark.parametrize(
    ("spec", "edit", "reason"),
    [
        (StepdownSpec(product_code="092199990006", step=Decimal("0.00")), None, "不是每期固定往下降"),
        (StepdownSpec(product_code="092199990007", step=Decimal("-1.00")), None, "不是每期固定往下降"),
        (StepdownSpec(product_code="092199990008", base="目標價格"), None, "說明書沒有定義「目標價格」"),
        (StepdownSpec(product_code="092199990009", memory=False), None, "是非記憶式"),
        (StepdownSpec(product_code="092199990010", first_callable=2), None, "Non-Call ≥ 2"),
        (StepdownSpec(product_code="092199990011", ko_obs="P"), None, "KO 每期觀察"),
        (StepdownSpec(product_code="092199990012", ki="none"), None, "觸及下限事件不是期末訂價日觀察"),
        (StepdownSpec(product_code="092199990013", ki="D"), None, "觸及下限事件不是期末訂價日觀察"),
        (StepdownSpec(product_code="092199990014", count=1), None, "單一標的"),
        (
            StepdownSpec(product_code="092199990015", market="JT", currency_zh="日圓"),
            None,
            "美元以外的幣別沒有樣本",
        ),
        (StepdownSpec(product_code="092199990016", art8_ko_column=True), None, "價格表有提前出場價欄"),
        (StepdownSpec(product_code="092199990017", ko_rows=5), None, "有 5 期，配息表有 6 期"),
        (StepdownSpec(product_code="092199990018", ko_numbers=(1, 2, 4, 5, 6, 7)), None, "期別不是從 1 起連續"),
        (StepdownSpec(product_code="092199990019", ko_head=False), None, "表頭讀不到"),
        (S0, Edit("期初價格之102.50%", "期初價格之102.5%", "ts.art8.kotable"), "有讀不到的列"),
    ],
    ids=[
        "flat",
        "rising",
        "target-price-wording",
        "no-memory",
        "non-call-2",
        "ko-periodic",
        "no-ki",
        "ki-daily",
        "single-underlying",
        "jpy",
        "ko-column-in-price-table",
        "fewer-rows-than-coupon-table",
        "period-skips-a-number",
        "no-table-head",
        "unreadable-cell",
    ],
)
def test_stepdown_variants_outside_the_template_are_unsupported(tmp_path, spec, edit, reason):
    report = check(tmp_path, spec, edits=[edit] if edit else [])
    assert reason in unsupported(report)


def test_unsupported_message_lists_every_failed_condition(tmp_path):
    """範本不支援的錯訊列出所有不成立的條件（核對規則 §3.1），不是只列第一個。"""
    spec = StepdownSpec(product_code="092199990020", base="目標價格", memory=False, ki="none")
    message = unsupported(check(tmp_path, spec))
    for reason in ("目標價格", "是非記憶式", "觸及下限事件不是期末訂價日觀察"):
        assert reason in message, message


def test_unreadable_ko_observation_sentence_goes_to_review_not_unsupported(tmp_path):
    """八的提前出場觀察日句讀不出來 → 照 UBS FCN 由共用規則轉人工覆核（可人工放行），不判範本不支援（審查建議 1）。"""
    edit = Edit("每日觀察，為自第1 個配息觀察期間結束日", "每日觀察，為自第一個配息觀察期間結束日", "ts.art8")
    report = check(tmp_path, edits=[edit])
    detect = rule(report, "template.detect")[0]
    assert detect.status == S.PASS, problems(report)
    assert report.status == S.REVIEW_REQUIRED and problems(report), problems(report)


def test_fcn_document_with_the_stepdown_mark_stays_in_the_stepdown_template(tmp_path):
    """UBS FCN 說明書八多一個「期初價格之N%」：停在 Stepdown 範本、判不支援的範本版本，不退回 FCN 範本。"""
    edit = Edit("• 提前出場給付：", "• 提前出場給付：提前出場價為期初價格之100.00%。", "ts.art8")
    report = CHECKS.check(tmp_path, Spec(product_code="092199990021", ki="AM"), edits=[edit])
    assert "表頭讀不到" in unsupported(report)


def test_product_fcn_with_stepdown_document_goes_to_review(tmp_path):
    ts, iis = check_pair(tmp_path, Product="FCN")
    assert ts.report.template == UBS_STEPDOWN.template_id
    assert flagged(ts.report, "template.product_family", S.REVIEW_REQUIRED), problems(ts.report)
    assert all(r.rule_id != "template.product_family" for r in iis.report.results)  # 投資人須知涵蓋 FCN


def test_product_stepdown_with_fcn_document_goes_to_review(tmp_path):
    """Product 是 FCN_Stepdown、說明書是 UBS FCN：說明書轉人工；投資人須知（`ubs-zh-iis` 涵蓋 FCN_Stepdown）不另外擋。"""
    overrides = {"Product": STEPDOWN_PRODUCT, "KO降幅(%)": 1.5}
    ts, iis = CHECKS.check_pair(tmp_path, Spec(ki="AM"), headers=STEPDOWN_HEADERS, **overrides)
    assert ts.report.template == UBS.template_id
    assert flagged(ts.report, "template.product_family", S.REVIEW_REQUIRED), problems(ts.report)
    assert all(r.rule_id != "template.product_family" for r in iis.report.results)


@pytest.mark.parametrize(
    ("product", "family_review"),
    [("FCN", False), (STEPDOWN_PRODUCT, False), ("DACN", True)],
    ids=["fcn", "stepdown", "dacn"],
)
def test_ubs_investor_sheet_product_family(tmp_path, product, family_review):
    """`ubs-zh-iis` 宣告涵蓋 FCN、FCN_Express、FCN_Stepdown（`IisTemplate.products`）：其他商品種類（UBS 有開放的 DACN）仍轉人工。"""
    item = CHECKS.check_iis(
        tmp_path, Spec(product_code="092199990022"), headers=STEPDOWN_HEADERS, Product=product, **{"KO降幅(%)": 1.5}
    )
    assert item.report.template == UBS.iis.template_id
    assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED) == family_review, problems(item.report)


def test_ubs_templates_are_never_confused(tmp_path):
    fcn, dacn = Spec(product_code="092199990023"), DacnSpec(product_code="092199990024")
    specs = (fcn, dacn, S0)
    pdfs = [build_pdf(tmp_path / f"{s.product_code}_TS.pdf", s) for s in specs]
    headers = [*STEPDOWN_HEADERS, "配息門檻(%)"]  # DACN 多配息門檻欄
    sheet = build_reference_sheet(tmp_path / "FCN參考條件.xlsx", [row(s) for s in specs], headers)
    outcome = check_all(sheet, [*pdfs, *map(iis_path, pdfs)])
    detected = {i.term_sheet.name: rule(i.report, "template.detect")[0].actual for i in outcome.items}
    expected = {}
    for pdf, template, iis in zip(pdfs, (UBS, UBS_DACN, UBS_STEPDOWN), (UBS.iis, UBS_DACN.iis, UBS.iis), strict=True):
        expected[pdf.name] = template.template_id
        expected[iis_path(pdf).name] = iis.template_id
    assert detected == expected
    assert all(i.report.status == S.PASS for i in outcome.items), [problems(i.report) for i in outcome.items]


@pytest.mark.parametrize(
    "spec",
    [
        Spec(product_code="092199990025"),
        Spec(product_code="092199990026", ki="AM"),
        Spec(product_code="092199990027", ko_obs="P", memory=False),
        Spec(product_code="092199990028", memory=False, ko_pct_in_clause=True),
        DacnSpec(product_code="092199990029"),
    ],
    ids=["fcn-daily", "fcn-daily-ki-am", "fcn-periodic-no-memory", "fcn-ko-pct-in-clause", "dacn"],
)
def test_other_ubs_documents_are_not_stepdown(tmp_path, spec):
    """UBS FCN（每日、每期、KO 條款寫出 KO %）、DACN 說明書不被 Stepdown 範本認走，也不停在 Stepdown。"""
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    result = UBS_STEPDOWN.detect(lines_of(pdf))
    assert not result.matched and not result.claimed and not result.unsupported


def test_stepdown_document_is_not_taken_by_the_fcn_or_dacn_template(tmp_path):
    pdf = build_pdf(tmp_path / f"{S0.product_code}_TS.pdf", S0)
    ts_lines, iis_lines = lines_of(pdf), lines_of(iis_path(pdf))
    assert UBS_STEPDOWN.detect(ts_lines).matched
    assert not UBS_DACN.detect(ts_lines).matched
    assert not UBS_STEPDOWN.detect(iis_lines).matched
    assert UBS.iis.detect(iis_lines).matched and not UBS.iis.detect(ts_lines).matched

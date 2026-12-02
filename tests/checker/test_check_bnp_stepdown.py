"""BNP FCN_Stepdown 黑箱回歸（workflow #642）：合成說明書與投資人須知（bnp_synth.StepdownSpec）經批量入口核對。

反例依 docs/checker/rules/bnp-stepdown-check-rules.md §7、§8。合成規格的天期、起始 KO%、降幅、執行價 % 與下限價 % 都是樣本
沒有的組合。
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import fitz
import pytest

from bnp_synth import CHECKS, STEPDOWN_CHECKS, DacnSpec, SbSpec, Spec, StepdownSpec, build_pdf
from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import BNP, BNP_DACN, BNP_STEPDOWN, BNP_SUPER_BULL, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from harness import check_all, flagged, iis_path
from harness import field_problems as problems
from harness import results as rule
from pdf_writer import Edit
from reference_synth import STEPDOWN_HEADERS, STEPDOWN_PRODUCT, build_reference_sheet

S0 = (
    STEPDOWN_CHECKS.default()
)  # P 型、記憶式、6 個月、Non-Call 1、KI 期末觀察、3 檔美股、南非幣、起始 KO 102%、每期降 1.5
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
    """判成不支援的 Stepdown 範本版本，回傳錯訊。"""
    detected = rule(report, "template.detect")[0]
    assert (detected.status, detected.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), problems(report)
    return detected.message


def compare_slots(report) -> dict[str, object]:
    return {d.column: d.expected for d in report.backfill if d.column.startswith("比價日_")}


@pytest.mark.parametrize(
    "spec",
    [
        S0,
        StepdownSpec(product_code="082199990011", count=2, tenor=4, ko=Decimal("101.00"), step=Decimal("2.50")),
        StepdownSpec(product_code="082199990012", count=4, tenor=8, ko=Decimal("103.00"), step=Decimal("2.00")),
    ],
    ids=["three-underlyings-6m", "two-underlyings-4m-step2.5", "four-underlyings-8m-step2"],
)
def test_supported_stepdown_pairs_pass_and_fill(tmp_path, spec):
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == BNP_STEPDOWN.template_id
    assert iis.report.template == BNP_STEPDOWN.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    for report in (ts.report, iis.report):
        assert all(r.rule_id != "template.product_family" for r in report.results)
    for rid in (*STEP_RULES, "field.ko_pct", "field.ko_memory", "field.underlying_prices"):
        statuses = {x.status for x in rule(ts.report, rid)}
        assert S.PASS in statuses and statuses <= {S.PASS, S.NOT_APPLICABLE}, rid  # 沒有標的的格子不適用
    levels = rule(ts.report, "field.ko_levels")[0]
    assert f"共 {spec.tenor} 期" in levels.message
    # 投資人須知沒有 KO%：不交出、不核對
    assert all(r.field != "ko_pct" for r in iis.report.results), problems(iis.report)
    # 比價日：P 型每一期都填，最後一格 = 期末評價日
    assert ts.fills_sheet
    slots = compare_slots(ts.report)
    filled = [slots[f"比價日_{p}"] for p in range(1, spec.tenor + 1)]
    assert filled == spec.ends and filled[-1] == spec.final_date, slots


@pytest.mark.parametrize(
    ("spec", "iso"),
    [
        (StepdownSpec(product_code="082199990021", currency_zh="美元", fx=None), "USD"),
        (StepdownSpec(product_code="082199990038", currency_zh="日圓", fx=None, annual=Decimal("8")), "JPY"),
        (StepdownSpec(product_code="082199990039", currency_zh="境外人民幣", fx=None, count=2, tenor=5), "CNH"),
        (StepdownSpec(product_code="082199990040", currency_zh="英鎊", fx=Decimal("1.36335"), tenor=7), "GBP"),
    ],
    ids=["usd", "jpy", "cnh", "gbp-fx"],
)
def test_currencies_other_than_zar_pass_like_bnp_fcn(tmp_path, spec, iso):
    """計價幣別照 BNP FCN（workflow #659）：南非幣以外的幣別照常認成 Stepdown 範本、說明書與投資人須知都通過。"""
    ts, iis = check_pair(tmp_path, spec)
    assert (ts.report.template, iis.report.template) == (BNP_STEPDOWN.template_id, BNP_STEPDOWN.iis.template_id)
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    for report in (ts.report, iis.report):
        assert {x.expected for x in rule(report, "field.currency")} == {iso}
    assert f"共 {spec.tenor} 期" in rule(ts.report, "field.ko_levels")[0].message


USD = StepdownSpec(product_code="082199990041", currency_zh="美元", fx=None)


@pytest.mark.parametrize(
    ("overrides", "edit", "rule_id"),
    [
        ({"承作幣別": "JPY"}, None, "field.currency"),
        ({}, Edit("計價幣別：美元", "計價幣別：日圓", "ts.art5"), "doc.currency_consistency"),
    ],
    ids=["sheet-currency", "art5-currency"],
)
def test_currency_differences_are_reported_for_non_zar_stepdown(tmp_path, overrides, edit, rule_id):
    """非南非幣的 Stepdown 也照 BNP FCN 核對幣別（workflow #659）：表上承作幣別和說明書不同、說明書第 5 項計價幣別和其他
    出處不同 → 不一致，仍由 Stepdown 範本認（不判範本不支援）。"""
    report = check(tmp_path, USD, edits=[edit] if edit else [], **overrides)
    assert rule(report, "template.detect")[0].status == S.PASS, problems(report)
    assert report.template == BNP_STEPDOWN.template_id
    assert flagged(report, rule_id, S.MISMATCH), problems(report)


def test_ko_step_differs_from_sheet(tmp_path):
    report = check(tmp_path, **{"KO降幅(%)": 2.0})
    only(report, STEP_RULES)
    assert "第 2 期" in rule(report, "field.ko_levels")[0].message


@pytest.mark.parametrize("blank", [None, "-"], ids=["empty", "dash"])
def test_blank_ko_step_goes_to_review(tmp_path, blank):
    only(check(tmp_path, **{"KO降幅(%)": blank}), STEP_RULES, S.REVIEW_REQUIRED)


def test_sheet_without_ko_step_column_goes_to_review(tmp_path):
    report = check(tmp_path, headers=[h for h in STEPDOWN_HEADERS if h != "KO降幅(%)"])
    only(report, STEP_RULES, S.REVIEW_REQUIRED)


def test_first_period_ko_differs_from_sheet(tmp_path):
    """表上 KO(%) 不是第 1 期：KO(%) 與每期 KO% 都不一致，降幅本身沒錯。"""
    report = check(tmp_path, **{"KO(%)": 100.5})
    assert flagged(report, "field.ko_pct", S.MISMATCH) and flagged(report, "field.ko_levels", S.MISMATCH)
    assert not flagged(report, "field.ko_step_pct", S.MISMATCH)


def test_ko_price_is_initial_times_first_period_ko(tmp_path):
    wrong = float(S0.underlyings[0].initial)  # 用 100% 的價格（不是第 1 期 102%）
    only(check(tmp_path, **{"UL_1_KO價": wrong}), "field.underlying_prices")


@pytest.mark.parametrize(
    "pcts",
    [
        ("102.00", "100.50", "99.50", "97.50", "96.00", "94.50"),  # 第 3 期寫錯
        ("102.00", "100.50", "99.00", "97.50", "96.00", "95.00"),  # 末期寫錯
        ("102.00", "101.00", "99.50", "98.00", "96.00", "94.00"),  # 降幅不等距
    ],
    ids=["one-period", "last-period", "uneven"],
)
def test_ko_levels_not_stepping_down_by_a_fixed_step_are_unsupported(tmp_path, pcts):
    """日期表 KO 欄不是每期固定往下降（`StepdownSpec.ko_pcts` 逐期指定）→ 範本不支援，錯訊寫出每期 KO%。"""
    spec = S0.with_(product_code="082199990034", ko_pcts=tuple(map(Decimal, pcts)))
    assert "不是每期固定往下降" in unsupported(check(tmp_path, spec))


def test_ko_cell_not_applicable_names_the_ko_column(tmp_path):
    """評價日有值、只有 KO 格寫「不適用」：錯訊寫 KO 格，不寫評價日或 Non-Call。"""
    edit = Edit("即期初價格之102.00%", "不適用", "ts.art14.table")
    message = unsupported(check(tmp_path, edits=[edit]))
    assert "第 1 期的自動提前贖回價格（KO 格）是「不適用」" in message
    assert "評價日是「不適用」" not in message and "Non-Call" not in message


def test_non_call_2_names_the_valuation_date(tmp_path):
    message = unsupported(check(tmp_path, StepdownSpec(product_code="082199990035", first_callable=2)))
    assert "第 1 期的自動提前贖回評價日是「不適用」（Non-Call ≥ 2 沒有樣本）" in message


@pytest.mark.parametrize("after", [2, 6, 9])
def test_date_table_split_across_pages_passes(tmp_path, after):
    """日期表在第 `after` 列之後換頁（跨頁重複表頭）：範本照認、每期 KO% 與比價日照讀（issuer-onboarding §6.3）。"""
    spec = StepdownSpec(
        product_code="082199990036", tenor=12, ko=Decimal("103.00"), step=Decimal("1.00"), breaks={"date": after}
    )
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == BNP_STEPDOWN.template_id
    assert ts.report.status == S.PASS and iis.report.status == S.PASS, (problems(ts.report), problems(iis.report))
    assert f"共 {spec.tenor} 期" in rule(ts.report, "field.ko_levels")[0].message
    slots = compare_slots(ts.report)
    assert [slots[f"比價日_{p}"] for p in range(1, spec.tenor + 1)] == spec.ends


def test_ko_column_words_outside_the_date_table_header_are_not_a_stepdown_mark(tmp_path):
    """BNP FCN 說明書其他段落出現「自動提前贖回價格(Automatic Early Redemption Price)」且後面不接冒號：不是 Stepdown 標記
    （只看第 14 項日期表表頭），照常由 FCN 範本認。"""
    spec = Spec(product_code="082199990037", ko_obs="P", currency_zh="南非幣", fx=Decimal("0.057500"), ki="AM")
    words = "「自動提前贖回價格(Automatic Early Redemption Price)」"
    edit = Edit("則視為發生自動提前贖回事件。", f"則視為發生自動提前贖回事件。{words}", "ts.art16")
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec, edits=[edit], iis=False)
    lines = lines_of(pdf)
    result = BNP_STEPDOWN.detect(lines)
    assert not result.matched and not result.claimed and not result.unsupported
    assert detect(lines)[0] is BNP


@pytest.mark.parametrize(
    ("spec", "edit", "reason"),
    [
        (StepdownSpec(product_code="082199990013", step=Decimal("0.00")), None, "不是每期固定往下降"),
        (StepdownSpec(product_code="082199990014", step=Decimal("-1.00")), None, "不是每期固定往下降"),
        (StepdownSpec(product_code="082199990015", memory=False), None, "是非記憶式"),
        (StepdownSpec(product_code="082199990016", first_callable=2), None, "Non-Call ≥ 2"),
        (StepdownSpec(product_code="082199990017", ko_obs="D"), None, "KO 每日觀察沒有樣本"),
        (StepdownSpec(product_code="082199990018", ki="none"), None, "觸及生效事件觀察日不是期末評價日"),
        (StepdownSpec(product_code="082199990019", ki="D"), None, "觸及生效事件觀察日不是期末評價日"),
        (StepdownSpec(product_code="082199990020", count=1), None, "單一標的"),
        (StepdownSpec(product_code="082199990022", ko_row=True), None, "標的表有自動提前贖回價格列"),
        (S0, Edit("即期初價格之100.50%", "即期初價格之100.5%", "ts.art14.table"), "讀不到第 14 項日期表"),
    ],
    ids=[
        "flat",
        "rising",
        "no-memory",
        "non-call-2",
        "ko-daily",
        "no-ki",
        "ki-daily",
        "single-underlying",
        "ko-row-in-underlying-table",
        "unreadable-ko-cell",
    ],
)
def test_stepdown_variants_outside_the_template_are_unsupported(tmp_path, spec, edit, reason):
    report = check(tmp_path, spec, edits=[edit] if edit else [])
    assert reason in unsupported(report)


def test_unsupported_message_lists_every_failed_condition(tmp_path):
    """範本不支援的錯訊列出所有不成立的條件（核對規則 §3.1），不是只列第一個。"""
    spec = StepdownSpec(product_code="082199990023", memory=False, ki="none", count=1)
    message = unsupported(check(tmp_path, spec))
    for reason in ("是非記憶式", "觸及生效事件觀察日不是期末評價日", "單一標的"):
        assert reason in message, message


def test_investor_sheet_with_ko_row_is_unsupported(tmp_path):
    item = STEPDOWN_CHECKS.check_iis(tmp_path, StepdownSpec(product_code="082199990024", ko_row=True))
    assert "商品簡介標的表有自動提前贖回價格列" in unsupported(item.report)


def test_investor_sheet_without_the_stepdown_sentence_is_not_stepdown(tmp_path):
    """投資人須知沒有參照說明書第 14 項那一句：不是 Stepdown 投資人須知，由 BNP FCN 範本認，標的表沒有 KO 列 → 轉人工。"""
    item = STEPDOWN_CHECKS.check_iis(tmp_path, StepdownSpec(product_code="082199990025", iis_mark=False))
    assert item.report.template == BNP.iis.template_id
    assert item.report.status == S.REVIEW_REQUIRED, problems(item.report)


def test_unreadable_ko_wording_goes_to_review_not_unsupported(tmp_path):
    """第 14 項自動提前贖回評價日的寫法讀不出來 → 照 BNP FCN 由共用規則轉人工覆核（可人工放行），不判範本不支援。"""
    edit = Edit("自動提前贖回評價日：如下表所列之日期", "自動提前贖回評價日：如下列之日期", "ts.art14")
    report = check(tmp_path, edits=[edit])
    assert rule(report, "template.detect")[0].status == S.PASS, problems(report)
    assert report.status == S.REVIEW_REQUIRED and problems(report), problems(report)


def test_stepdown_mark_with_a_broken_skeleton_stays_in_the_stepdown_template(tmp_path):
    """有 Stepdown 標記、但 BNP 說明書骨架不成立（封面標題不同）：停在 Stepdown 範本（不退回 FCN 範本），整份不是已支援的範本。"""
    edit = Edit("中文產品說明書(適用於專業投資人及OSU 客戶)", "中文產品說明書(適用於專業投資人)", "ts")
    pdf = build_pdf(tmp_path / f"{S0.product_code}_TS.pdf", S0, edits=[edit], iis=False)
    lines = lines_of(pdf)
    assert BNP_STEPDOWN.detect(lines).claimed
    assert BNP.detect(lines).matched is False
    template, result = detect(lines)
    assert template is None and result.reason_code == "template_unknown", result.message


def test_product_fcn_with_stepdown_document_goes_to_review(tmp_path):
    ts, iis = check_pair(tmp_path, Product="FCN")
    assert ts.report.template == BNP_STEPDOWN.template_id
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED), problems(item.report)


def test_product_stepdown_with_fcn_document_goes_to_review(tmp_path):
    overrides = {"Product": STEPDOWN_PRODUCT, "KO降幅(%)": 1.5}
    ts, iis = CHECKS.check_pair(tmp_path, Spec(), headers=STEPDOWN_HEADERS, **overrides)
    assert ts.report.template == BNP.template_id
    for item in (ts, iis):
        assert flagged(item.report, "template.product_family", S.REVIEW_REQUIRED), problems(item.report)


def test_bnp_templates_are_never_confused(tmp_path):
    """同一批：BNP FCN、FCN_Stepdown、Super Bull、DACN 各自辨識成自己的範本（由專到泛：DACN → Super Bull → Stepdown → FCN）。"""
    specs = (
        Spec(product_code="082199990026"),
        S0.with_(product_code="082199990027"),
        SbSpec(product_code="082199990028"),
        DacnSpec(product_code="082199990029"),
    )
    templates = (BNP, BNP_STEPDOWN, BNP_SUPER_BULL, BNP_DACN)
    pdfs = [build_pdf(tmp_path / f"{s.product_code}_TS.pdf", s) for s in specs]
    headers = [*STEPDOWN_HEADERS, "配息門檻(%)"]  # DACN 多配息門檻欄
    sheet = build_reference_sheet(tmp_path / "FCN參考條件.xlsx", [CHECKS.row(s) for s in specs], headers)
    outcome = check_all(sheet, [*pdfs, *map(iis_path, pdfs)])
    detected = {i.term_sheet.name: rule(i.report, "template.detect")[0].actual for i in outcome.items}
    expected = {}
    for pdf, template in zip(pdfs, templates, strict=True):
        expected[pdf.name] = template.template_id
        expected[iis_path(pdf).name] = template.iis.template_id
    assert detected == expected
    assert all(i.report.status == S.PASS for i in outcome.items), [problems(i.report) for i in outcome.items]


@pytest.mark.parametrize(
    "spec",
    [
        Spec(product_code="082199990030"),
        Spec(product_code="082199990031", ko_obs="P", currency_zh="南非幣", fx=Decimal("0.057500"), ki="AM"),
        SbSpec(product_code="082199990032"),
        DacnSpec(product_code="082199990033"),
    ],
    ids=["fcn-daily", "fcn-periodic-zar", "super-bull", "dacn"],
)
def test_other_bnp_documents_are_not_stepdown(tmp_path, spec):
    """BNP FCN（每日、每期）、Super Bull、DACN 的說明書與投資人須知不被 Stepdown 範本認走，也不停在 Stepdown。"""
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    for result in (BNP_STEPDOWN.detect(lines_of(pdf)), BNP_STEPDOWN.iis.detect(lines_of(iis_path(pdf)))):
        assert not result.matched and not result.claimed and not result.unsupported


def test_stepdown_documents_are_taken_by_the_stepdown_templates_only(tmp_path):
    """BNP FCN 範本的辨識本身認得 Stepdown 文件（骨架相同、不寫反向條件），由範本順序擋住；DACN、Super Bull 範本不認。"""
    pdf = build_pdf(tmp_path / f"{S0.product_code}_TS.pdf", S0)
    ts_lines, iis_lines = lines_of(pdf), lines_of(iis_path(pdf))
    assert detect(ts_lines)[0] is BNP_STEPDOWN and detect_iis(iis_lines)[0] is BNP_STEPDOWN
    for template in (BNP_DACN, BNP_SUPER_BULL):
        assert not template.detect(ts_lines).matched and not template.iis.detect(iis_lines).matched
    assert not BNP_STEPDOWN.detect(iis_lines).matched and not BNP_STEPDOWN.iis.detect(ts_lines).matched

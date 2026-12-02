"""HSBC Super Bull 新版（自動提前到期，workflow #606）黑箱回歸：合成說明書與投資人須知（hsbc_synth.SbSpec(version="new")）經
批量入口核對；舊版回歸見 test_check_hsbc_super_bull.py。數值都是虛構的，不等於真實樣本。"""

from __future__ import annotations

from decimal import Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import HSBC_SUPER_BULL
from fcn_checker.parsers import hsbc_super_bull, hsbc_super_bull_iis
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from hsbc_synth import CHECKS, SbSpec, build_pdf
from pdf_writer import Edit

N0 = SbSpec(version="new", count=3, annual=Decimal("7.5000"))  # 3 檔、6 個月、第 3 個月決定一次、KO% = K% = 85

FAMILY = CHECKS.family(N0)
check_pair, check = FAMILY.check_pair, FAMILY.check


@pytest.mark.parametrize(
    "spec",
    [
        N0,
        SbSpec(
            version="new",
            count=2,
            tenor=4,
            months=(2,),
            annual=Decimal("22.0000"),
            ko=Decimal("90.0000"),
            strike=Decimal("90.0000"),
        ),
    ],
    ids=["3UL", "4m-2UL"],
)
def test_new_version_pairs_pass(tmp_path, spec):
    ts, iis = check_pair(tmp_path, spec)
    assert ts.report.template == HSBC_SUPER_BULL.template_id
    assert iis.report.template == HSBC_SUPER_BULL.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    for rid in (
        "doc.scenario_calculations",
        "doc.exit_bonus",
        "doc.ko_definition",
        "doc.price_header_pct",
        "schedule.observation_order",
        "standard.product_name",
    ):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    assert rule(iis.report, "iis.no_coupon")[0].status == S.PASS


def test_old_version_has_no_ko_definition_result(tmp_path):
    ts, _ = check_pair(tmp_path, SbSpec())
    assert ts.report.status == S.PASS, problems(ts.report)
    assert not [x for x in ts.report.results if x.rule_id == "doc.ko_definition"]


@pytest.mark.parametrize(
    ("where", "old", "new", "rule_id"),
    [
        # 出場紅利其他出處（核對規則 §3.3、§11.2）
        ("ts.art11.ko", "107.5000%", "108.0000%", "doc.exit_bonus"),
        ("ts.art18", "自動提前到期配息：7.5000%", "自動提前到期配息：8.0000%", "doc.exit_bonus"),
        ("ts.art18", "(100% + 7.5000%)", "(100% + 8.0000%)", "doc.exit_bonus"),
        # KO% 定義句和提前到期表不同（核對規則 §11.3）
        ("ts.art11", "自動提前到期價格為期初股價 × 85%", "自動提前到期價格為期初股價 × 86%", "doc.ko_definition"),
        # 情境重算
        ("ts.art18", "= 美元10,750.00", "= 美元10,850.00", "doc.scenario_calculations"),
        ("ts.art18", "=美元15,294.12", "=美元15,394.12", "doc.scenario_calculations"),
    ],
)
def test_new_version_difference_is_reported(tmp_path, where, old, new, rule_id):
    r = check(tmp_path, N0, edits=[Edit(old, new, where)])
    assert flagged(r, rule_id, S.MISMATCH), problems(r)


def test_new_version_header_pcts_are_read_by_column_name(tmp_path):
    """新版 §12(1) 執行價欄在前、自動提前到期價格欄在後：KO 欄表頭寫成執行價 % → 不一致。"""
    spec = SbSpec(version="new", ko=Decimal("90.0000"))
    r = check(tmp_path, spec, edits=[Edit("(即期初股價的90%)", "(即期初股價的85%)", "ts.art12.table")])
    assert flagged(r, "doc.price_header_pct", S.MISMATCH), problems(r)


def test_new_version_swapped_ko_and_strike_header_pcts_are_reported(tmp_path):
    """新版 §12(1) KO 欄與執行價欄的表頭 % 對調（核對規則 §11.7）：兩欄都不一致。"""
    spec = SbSpec(version="new", ko=Decimal("90.0000"))
    swap = [
        Edit("(即期初股價的90%)", "(即期初股價的X%)", "ts.art12.table"),
        Edit("(即期初股價的85%)", "(即期初股價的90%)", "ts.art12.table"),
        Edit("(即期初股價的X%)", "(即期初股價的85%)", "ts.art12.table"),
    ]
    r = check(tmp_path, spec, edits=swap)
    bad = [x for x in rule(r, "doc.price_header_pct") if x.status == S.MISMATCH]
    assert len(bad) == 2, problems(r)


def _unsupported(item, said: str = hsbc_super_bull.OLD_VERSION) -> None:
    """不支援的範本版本；錯訊是說明書（預設）或投資人須知的 `OLD_VERSION` 整句。"""
    detect = rule(item.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), problems(item.report)
    assert said in detect.message and "不能人工放行" in detect.message
    assert item.status_label == "不支援的範本版本" and item.release_problem


@pytest.mark.parametrize(
    "edits",
    [
        [Edit("自動提前到期給付率(%)", "自動提前到期贖回價(%)", "ts.art11.ko")],  # 表頭不是新版四欄
        [Edit("〔小於〕", "小於", "ts.art11")],  # 到期公式不是新版寫法
        [
            Edit(
                "本商品主要給付項目為商品到期贖回金額(或自動提前到期給付金額)",
                "本商品主要給付項目為到期贖回金額",
                "ts.art11",
            )
        ],
    ],
    ids=["table-head", "formula", "opening"],
)
def test_other_new_version_wording_is_not_supported(tmp_path, edits):
    ts, _ = check_pair(tmp_path, N0, edits=edits)
    _unsupported(ts)


@pytest.mark.parametrize(
    ("spec", "edit", "said"),
    [
        (
            N0,
            Edit("自動提前到期股權連結", "自動提前贖回股權連結", "ts.cover"),
            "名稱是舊版（自動提前贖回），條文卻是新版",
        ),
        (
            SbSpec(),
            Edit("自動提前贖回股權連結", "自動提前到期股權連結", "ts.cover"),
            "名稱是新版（自動提前到期），條文卻是舊版",
        ),
        (
            SbSpec(),
            Edit("自動提前贖回配息為6.0000%", "自動提前贖回配息為6.0000% 自動提前到期價格為期初股價 × 85%", "ts.art11"),
            "第 11 條卻有新版（自動提前到期）寫法",
        ),
    ],
    ids=["old-name-new-articles", "new-name-old-articles", "old-with-new-ko-definition"],
)
def test_name_and_articles_of_different_versions_are_not_supported(tmp_path, spec, edit, said):
    """名稱和條文不同版、或舊版第 11 條混進新版寫法（範本規格 §8）→ 不支援的範本版本；辨識結果指出兩版混用。"""
    ts, _ = check_pair(tmp_path, spec, edits=[edit])
    _unsupported(ts)
    with fitz.open(build_pdf(tmp_path / "again.pdf", spec, edits=[edit], iis=False)) as doc:
        failed = HSBC_SUPER_BULL.detect(extract_lines(doc)).failed
    assert any(said in x for x in failed), failed


@pytest.mark.parametrize(
    "sentence",
    ["收益分配事項：請見產品說明書第一章第11 項之說明。", "收益分配事項：本商品支付固定配息。"],
    ids=["old-sentence", "other-sentence"],
)
def test_new_investor_sheet_with_another_second_item_is_not_supported(tmp_path, sentence):
    """新版投資人須知第二寫成舊版句或其他句 → 不支援的範本版本（投資人須知範本規格 §4 條件 4）。"""
    new = "收益分配事項：本商品支付固定配息，有關配息及提前出場計算，請見產品說明書第一章第11 項之說明。"
    _, iis = check_pair(tmp_path, N0, edits=[Edit(new, sentence, "iis.p2")])
    _unsupported(iis, hsbc_super_bull_iis.OLD_VERSION)


def test_memory_event_wording_needs_review(tmp_path):
    """事件句不是非記憶式原文（例如改成記憶式說法）→ ko_memory 不合法，轉人工覆核。"""
    edit = Edit("之評價等於或大於其", "之評價曾經等於或大於其", "ts.art11")
    r = check(tmp_path, N0, edits=[edit])
    assert r.status != S.PASS
    assert any("非記憶式" in (x.message or "") for x in r.results if x.status != S.PASS), problems(r)

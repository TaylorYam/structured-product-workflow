"""HSBC Super Bull 過渡版（名稱與用字是自動提前到期、條文結構同舊版，#640）黑箱回歸：合成說明書與投資人須知
（hsbc_synth.SbSpec(version="transition")）經批量入口核對；舊版見 test_check_hsbc_super_bull.py、新版見
test_check_hsbc_super_bull_v2.py。數值都是虛構的，不等於真實樣本。"""

from __future__ import annotations

from decimal import Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import HSBC_SUPER_BULL
from fcn_checker.parsers import hsbc_super_bull
from fcn_checker.schema import CheckStatus as S
from harness import field_problems as problems
from harness import flagged
from harness import results as rule
from hsbc_synth import CHECKS, SbSpec, build_pdf
from pdf_writer import Edit

# 3 檔、6 個月、第 3 個月決定一次、KO% = K% = 87、出場紅利 4.25%
T0 = SbSpec(version="transition", count=3, annual=Decimal("4.2500"), ko=Decimal("87.0000"), strike=Decimal("87.0000"))

FAMILY = CHECKS.family(T0)
check_pair, check = FAMILY.check_pair, FAMILY.check


def _version(spec: SbSpec, tmp_path, edits=()) -> str:
    with fitz.open(build_pdf(tmp_path / "v.pdf", spec, edits=edits, iis=False)) as doc:
        return hsbc_super_bull.read(extract_lines(doc)).version.label


@pytest.mark.parametrize(
    ("spec", "pricing"),
    [
        (T0, "VWAP"),
        (T0, "收盤價"),
        (
            SbSpec(
                version="transition",
                count=2,
                tenor=4,
                months=(2,),
                annual=Decimal("19.0000"),
                ko=Decimal("92.0000"),
                strike=Decimal("92.0000"),
            ),
            "開盤價",
        ),
    ],
    ids=["3UL-vwap", "3UL-close", "4m-2UL-open"],
)
def test_transition_pairs_pass(tmp_path, spec, pricing):
    ts, iis = check_pair(tmp_path, spec, 期初定價=pricing)
    assert ts.report.template == HSBC_SUPER_BULL.template_id
    assert iis.report.template == HSBC_SUPER_BULL.iis.template_id
    assert ts.report.status == S.PASS, problems(ts.report)
    assert iis.report.status == S.PASS, problems(iis.report)
    assert ts.fills_sheet
    assert _version(spec, tmp_path) == "過渡版"
    for rid in (
        "doc.scenario_calculations",
        "doc.exit_bonus",
        "doc.price_header_pct",
        "schedule.observation_order",
        "standard.product_name",
    ):
        assert rule(ts.report, rid) and all(x.status == S.PASS for x in rule(ts.report, rid)), rid
    assert not any(x.rule_id == "doc.ko_definition" for x in ts.report.results)  # 過渡版沒有 KO% 定義句
    assert rule(iis.report, "iis.no_coupon")[0].status == S.PASS


@pytest.mark.parametrize(
    ("where", "old", "new", "rule_id"),
    [
        # 出場紅利其他出處（核對規則 §3.3）：§11(1) 正確、其他出處錯
        ("ts.art11.ko", "104.2500%", "104.7500%", "doc.exit_bonus"),
        ("ts.art18", "自動提前到期配息率為4.2500%", "自動提前到期配息率為4.7500%", "doc.exit_bonus"),
        ("ts.art18", "(100% + 4.2500%)", "(100% + 4.7500%)", "doc.exit_bonus"),
        # 情境重算（核對規則 §3.7）：交割股數四捨五入（不是捨去）
        ("ts.art18", "在此例中為114 股", "在此例中為115 股", "doc.scenario_calculations"),
    ],
)
def test_transition_difference_is_reported(tmp_path, where, old, new, rule_id):
    r = check(tmp_path, T0, edits=[Edit(old, new, where)])
    assert flagged(r, rule_id, S.MISMATCH), problems(r)


def test_transition_payment_date_must_be_after_the_decision_date(tmp_path):
    decision, payment = (f"{d.year}/{d.month}/{d.day}" for d in (T0.ends[0], T0.payments[0]))
    r = check(tmp_path, T0, edits=[Edit(payment, decision, "ts.art11.ko")])
    assert flagged(r, "schedule.observation_order"), problems(r)


def test_transition_swapped_ko_and_strike_header_pcts_are_reported(tmp_path):
    """§12(1) KO 欄（在前）與執行價欄的表頭 % 對調：依欄名對。"""
    spec = SbSpec(version="transition", count=3, ko=Decimal("91.0000"), strike=Decimal("87.0000"))
    swap = [
        Edit("(即期初股價的91%)", "(即期初股價的X%)", "ts.art12.table"),
        Edit("(即期初股價的87%)", "(即期初股價的91%)", "ts.art12.table"),
        Edit("(即期初股價的X%)", "(即期初股價的87%)", "ts.art12.table"),
    ]
    r = check(tmp_path, spec, edits=swap)
    assert len([x for x in rule(r, "doc.price_header_pct") if x.status == S.MISMATCH]) == 2, problems(r)


def test_transition_memory_event_wording_needs_review(tmp_path):
    edit = Edit("所有連結標的之收盤價皆大於或等於", "所有連結標的之收盤價曾經大於或等於", "ts.art11")
    r = check(tmp_path, T0, edits=[edit])
    assert r.status != S.PASS
    assert any("非記憶式" in (x.message or "") for x in r.results if x.status != S.PASS), problems(r)


def _unsupported(item) -> None:
    detect = rule(item.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported"), problems(item.report)
    assert hsbc_super_bull.OLD_VERSION in detect.message and "不能人工放行" in detect.message
    assert item.status_label == "不支援的範本版本" and item.release_problem


@pytest.mark.parametrize(
    ("edits", "said"),
    [
        # 名稱是舊版、條文是過渡版
        (
            [Edit("自動提前到期股權連結", "自動提前贖回股權連結", "ts.cover")],
            "名稱是舊版（自動提前贖回），條文卻是過渡版",
        ),
        # 過渡版第 11 條混進新版 KO% 定義句
        (
            [
                Edit(
                    "自動提前到期配息為4.2500%",
                    "自動提前到期配息為4.2500% 自動提前到期價格為期初股價 × 87%",
                    "ts.art11",
                )
            ],
            "第 11 條卻有新版（自動提前到期）寫法",
        ),
        # 開頭句不是過渡版（也不是新版）
        (
            [Edit("「自動提前到期金額」或「到期贖回金額」", "「到期贖回金額」", "ts.art11")],
            "第 11 條開頭不是「本商品主要給付項目為「自動提前到期金額」或「到期贖回金額」」",
        ),
        # 給付金額句寫成舊版
        (
            [
                Edit(
                    "支付自動提前到期給付金額= 每單位面額 × (100% + 自動提前到期配息)",
                    "支付贖回金額 = 每單位面額 × (100% + 自動提前到期配息)",
                    "ts.art11",
                )
            ],
            "自動提前到期給付金額不是",
        ),
        # 表頭少一欄
        ([Edit("到期給付", "", "ts.art11.ko"), Edit("金額", "", "ts.art11.ko")], "提前到期表不是過渡版的四欄表頭"),
    ],
    ids=["old-name", "new-ko-definition", "opening", "ko-redemption", "three-columns"],
)
def test_other_transition_wording_is_not_supported(tmp_path, edits, said):
    """過渡版的特徵不齊或混用（範本規格 §8、§12）→ 不支援的範本版本；錯訊指出差在哪裡。"""
    ts, _ = check_pair(tmp_path, T0, edits=edits)
    _unsupported(ts)
    with fitz.open(build_pdf(tmp_path / "again.pdf", T0, edits=edits, iis=False)) as doc:
        failed = HSBC_SUPER_BULL.detect(extract_lines(doc)).failed
    assert any(said in x for x in failed), failed


def test_transition_investor_sheet_uses_the_new_second_item(tmp_path):
    """過渡版的投資人須知同新版（第二是新版句）；寫成舊版句 → 不支援的範本版本。"""
    new = "收益分配事項：本商品支付固定配息，有關配息及提前出場計算，請見產品說明書第一章第11 項之說明。"
    old = "收益分配事項：請見產品說明書第一章第11 項之說明。"
    _, iis = check_pair(tmp_path, T0, edits=[Edit(new, old, "iis.p2")])
    detect = rule(iis.report, "template.detect")[0]
    assert (detect.status, detect.reason_code) == (S.REVIEW_REQUIRED, "template_unsupported")

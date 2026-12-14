"""DACN 期數規則與家族欄位名只定義一次（rules/dacn.py、parsers/dacn.py，workflow #726）：直接打共用函式，另有守護測試
擋住各家又各寫一份配息列型別、「第 g + 1 期到天期」或保證期數的欄位名。

數值都是虛構的；各家經 PDF 的回歸在各自的 test_check_*_dacn.py。
"""

from __future__ import annotations

import ast
from decimal import Decimal as D
from pathlib import Path

import pytest

import fcn_checker
from fcn_checker.parsers.dacn import GUARANTEED, IIS_GUARANTEED, CouponRow
from fcn_checker.rules import dacn, kit
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import Line
from rule_fixtures import issuer_context, term_sheet

SRC = Path(fcn_checker.__file__).parent


def ctx_of(**fields):
    return issuer_context(term_sheet(**fields))


def row(first: int, last: int, *, fixed: bool, days: int | None = None, total: int | None = None) -> CouponRow:
    line = Line(1, 0, 0, 100, 10, f"第{first}~{last}個")
    return CouponRow(
        first=first,
        last=last,
        fixed=fixed,
        denomination=D("10000"),
        rate=D("12"),
        amount=D("100"),
        days=days,
        total_days=total,
        lines=(line,),
    )


FIXED = row(1, 2, fixed=True)
ACCRUAL = row(3, 6, fixed=False, days=10, total=20)


# ---------------------------------------------------------------- 第 g + 1 期到天期


@pytest.mark.parametrize(("g", "last", "expected"), [(1, 6, (2, 6)), (2, 12, (3, 12)), (3, 4, (4, 4))])
def test_accrual_span_starts_after_the_guaranteed_periods(g, last, expected):
    assert dacn.accrual_span(g, last) == expected


def test_accrual_range_passes_when_it_runs_from_g_plus_one_to_the_tenor():
    ctx = ctx_of(coupon_guaranteed_periods=2, tenor_months=6, accrual_range=(3, 6))
    r = dacn.accrual_range(ctx, "第 8 項區間配息期別", "須從 g + 1 到天期")
    assert (r.rule_id, r.field, r.status) == ("doc.coupon_periods", "accrual_range", S.PASS)
    assert (r.expected, r.actual) == ("3～6", "3～6")


@pytest.mark.parametrize("written", [(2, 6), (3, 5), (4, 6)])
def test_accrual_range_mismatch_names_both_spans(written):
    ctx = ctx_of(coupon_guaranteed_periods=2, tenor_months=6, accrual_range=written)
    r = dacn.accrual_range(ctx, "第 8 項區間配息期別", "須從 g + 1 到天期")
    assert r.status == S.MISMATCH
    assert (r.expected, r.actual) == ("3～6", f"{written[0]}～{written[1]}")
    assert "須從 g + 1 到天期" in r.message


def test_accrual_range_reads_the_family_field_only():
    """說明書的保證期數一律是 `GUARANTEED`；只有舊名或投資人須知的名字時讀不到，轉人工。"""
    ctx = ctx_of(guaranteed_periods=2, tenor_months=6, accrual_range=(3, 6))
    assert dacn.accrual_range(ctx, "x", "y").status == S.REVIEW_REQUIRED


# ---------------------------------------------------------------- 保證期數 = Non-Call


def test_guaranteed_periods_reads_the_family_field():
    r = dacn.guaranteed_periods(ctx_of(coupon_guaranteed_periods=1, first_callable_period=1), 8)
    assert (r.rule_id, r.field, r.status) == ("doc.guaranteed_periods", GUARANTEED, S.PASS)


def test_guaranteed_periods_result_field_is_only_the_name_on_the_result():
    """SG、Nomura、Natixis 的結果沿用舊欄位名，讀的仍是 `GUARANTEED`。"""
    ctx = ctx_of(coupon_guaranteed_periods=2, first_callable_period=1)
    r = dacn.guaranteed_periods(ctx, 8, result_field=dacn.OLD_RESULT_FIELD)
    assert (r.field, r.status, r.expected, r.actual) == ("guaranteed_periods", S.MISMATCH, 1, 2)
    assert "第 8 項配息公式保證全額配息的期數須等於第一個可提前出場期（Non-Call）" in r.message


def test_family_field_names_are_distinct():
    assert (GUARANTEED, IIS_GUARANTEED) == ("coupon_guaranteed_periods", "guaranteed_periods")


# ---------------------------------------------------------------- 情境配息列


@pytest.mark.parametrize(
    ("rows", "lead"),
    [
        ((FIXED, ACCRUAL), FIXED),
        ((FIXED,), FIXED),
        ((ACCRUAL, FIXED), None),  # 固定配息不在第一行
        ((FIXED, row(3, 3, fixed=True), ACCRUAL), None),  # 固定配息不只一行
        ((row(2, 2, fixed=True), ACCRUAL), None),  # 沒有從第 1 期起
        ((ACCRUAL,), None),
    ],
)
def test_leading_fixed(rows, lead):
    assert dacn.leading_fixed(rows) is lead


def test_spans():
    rows = [row(1, 1, fixed=True), ACCRUAL]
    assert dacn.row_spans(rows) == "1、3～6"
    assert dacn.covered_span(rows) == "1～6"
    assert dacn.row_spans([]) is None
    assert dacn.covered_span([]) is None


def test_scenario_guaranteed_identity():
    check = dacn.scenario_guaranteed(ctx_of(), "情境2", "第 15 項情境 (ii) 固定配息列的期別")
    assert (check.rule_id, check.field) == ("doc.scenario_guaranteed_periods", "情境2_guaranteed_periods")


@pytest.mark.parametrize("lines", [(), (Line(3, 0, 0, 100, 10, "情境"),)])
def test_unreadable_goes_to_review(lines):
    r = dacn.unreadable(ctx_of(), "doc.scenario_calculations", "情境1_coupons", "情境 1", lines, "讀不到")
    assert (r.status, r.field) == (S.REVIEW_REQUIRED, "情境1_coupons")
    assert "讀不到" in r.message


def test_verdict():
    check = kit.doc_check(ctx_of(), "doc.scenario_calculations", "情境1_coupons", "情境 1")
    ok = dacn.verdict(check, [], [], "容差")
    bad = dacn.verdict(check, ["算錯"], [], "容差")
    zero = dacn.verdict(check, ["M 是 0"], [], "容差", incalculable=True)
    assert (ok.status, ok.tolerance) == (S.PASS, "容差")
    assert bad.status == S.MISMATCH
    assert "算錯" in bad.message
    assert (zero.status, zero.reason_code, zero.message) == (S.REVIEW_REQUIRED, "document_inconsistent", "M 是 0")


def test_coupon_row_periods():
    assert (FIXED.periods, ACCRUAL.periods) == (2, 4)


# ---------------------------------------------------------------- 守護：只定義一次


def _modules(folder: str, pattern: str) -> list[Path]:
    return sorted((SRC / folder).glob(pattern))


def test_parsers_do_not_define_their_own_coupon_rows():
    """配息列型別（有第一期、最後一期與金額的類別）只在 parsers/dacn.py。"""
    found = []
    for path in _modules("parsers", "*_dacn*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                names = {
                    s.target.id for s in node.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
                }
                if {"first", "last", "amount"} <= names:
                    found.append(f"{path.name}:{node.name}")
    assert not found


def _plus_one_of_g(node: ast.AST) -> bool:
    """`g + 1`、`g.value + 1`、`c.g + 1`。"""
    if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)):
        return False
    left, right = node.left, node.right
    one = isinstance(right, ast.Constant) and right.value == 1
    named_g = (isinstance(left, ast.Name) and left.id == "g") or (isinstance(left, ast.Attribute) and left.attr == "g")
    g_value = isinstance(left, ast.Attribute) and left.attr == "value" and isinstance(left.value, ast.Name)
    return one and (named_g or (g_value and left.value.id == "g"))


def test_accrual_span_is_written_once():
    """「區間計息 = 第 g + 1 期到天期」在 DACN 規則只寫在 `dacn.accrual_span`。"""
    paths = [*_modules("rules", "*_dacn*.py"), SRC / "rules" / "bnp_scenario.py", SRC / "rules" / "ms_scenario.py"]
    found = [
        f"{path.name}:{node.lineno}"
        for path in paths
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if _plus_one_of_g(node)
    ]
    assert not found
    assert any(_plus_one_of_g(n) for n in ast.walk(ast.parse((SRC / "rules" / "dacn.py").read_text(encoding="utf-8"))))


def test_guaranteed_field_names_are_declared_once():
    """保證期數的欄位名字串只在 parsers/dacn.py（另有投資人須知欄位說明表與舊結果欄位名）。"""
    allowed = {"parsers/dacn.py", "rules/dacn.py", "investor_sheet.py"}
    found = []
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value in (GUARANTEED, IIS_GUARANTEED) and rel not in allowed:
                found.append(f"{rel}:{node.lineno}")
    assert not found

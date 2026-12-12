"""期初定價 VWAP 的價格回填（#698）：執行價／下限價／KO 價由進場價 × 參考條件表的比例算出，和說明書價格表比對。

直接打回填規則 `backfill.underlying_prices`（rule_fixtures 建說明書讀出結果與參考條件表列）；只用合成資料。
容差：說明書值最後一位的半個單位（2 位 → 0.005、4 位 → 0.00005），剛好等於算相符。
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from fcn_checker import backfill
from fcn_checker.backfill import VWAP_PRICE_MISMATCH, VWAP_RATIO_UNREADABLE, BackfillAction, vwap_tolerance
from fcn_checker.schema import CheckStatus as S
from fcn_checker.standard_fields import PriceRow
from rule_fixtures import context, term_sheet

EMPTY = "-"


def ts(*rows: dict[str, D]):
    return term_sheet(
        underlying_prices=tuple(PriceRow(f"T{i} UN", prices, ()) for i, prices in enumerate(rows, 1)),
        underlyings=tuple(f"T{i} UN" for i in range(1, len(rows) + 1)),
    )


def run(rows: list[dict[str, D]], **sheet):
    """VWAP 商品：比例預設 K 70%、KI 60%、KO 100%；表上價格空白。"""
    values = {"initial_pricing": "VWAP", "strike_pct": D(70), "ki_pct": D(60), "ko_pct": D(100)}
    values |= {f"underlying_{i}": f"T{i} UN" for i in range(1, len(rows) + 1)}
    values |= sheet
    return backfill.underlying_prices(context(ts(*rows), **values))


def written(decisions) -> dict[str, object]:
    return {d.column: d.expected for d in decisions if d.action in backfill.WRITE_ACTIONS}


# ---------------------------------------------------------------- 相符


def test_matching_prices_are_written_with_the_computed_values():
    r, decisions = run([{"initial": D("123.45"), "strike": D("86.415"), "ki": D("74.07"), "ko": D("123.45")}])
    assert r.status == S.PASS, r.message
    out = written(decisions)
    assert out["UL_1_進場價"] == D("123.45"), "進場價照說明書"
    assert (out["UL_1_執行價"], out["UL_1_下限價"], out["UL_1_KO價"]) == (D("86.4150"), D("74.0700"), D("123.4500"))
    assert str(out["UL_1_執行價"]) == "86.4150", "寫算出值（4 位）"
    assert [out[f"UL_2_{p}"] for p in ("進場價", "執行價", "下限價", "KO價")] == [EMPTY] * 4, "沒有的標的寫空值寫法"


def test_no_ki_and_no_ko_cells_are_empty_and_need_no_ratio():
    r, decisions = run([{"initial": D("50"), "strike": D("35")}], ki_pct=EMPTY, ko_pct=None)
    assert r.status == S.PASS, r.message
    out = written(decisions)
    assert (out["UL_1_執行價"], out["UL_1_下限價"], out["UL_1_KO價"]) == (D("35.0000"), EMPTY, EMPTY)


def test_existing_sheet_value_equal_to_the_computed_value_is_the_same():
    r, decisions = run(
        [{"initial": D("123.45"), "strike": D("86.42"), "ki": D("74.07"), "ko": D("123.45")}],
        underlying_1_strike_price=D("86.415"),
    )
    [strike] = [d for d in decisions if d.column == "UL_1_執行價"]
    assert (strike.action, strike.expected) == (BackfillAction.MATCH, D("86.4150"))


# ---------------------------------------------------------------- 容差邊界


@pytest.mark.parametrize(
    ("doc", "tolerance"),
    [(D("1.23"), D("0.005")), (D("1.2345"), D("0.00005")), (D("12"), D("0.5")), (D("1.234567"), D("0.00005"))],
)
def test_tolerance_is_half_a_unit_of_the_documents_last_place_up_to_four_places(doc, tolerance):
    assert vwap_tolerance(doc) == tolerance


@pytest.mark.parametrize(
    ("initial", "doc_strike", "ok"),
    [
        # 2 位：100.007 × 70% = 70.0049 → 和 70.00 差 0.0049（容差內）；100.00714286 × 70% → 70.0050 剛好等於容差
        (D("100.007"), D("70.00"), True),
        (D("100.00714286"), D("70.00"), True),
        (D("100.00728572"), D("70.00"), False),  # 70.0051：超過 0.005 一點點
        (D("99.99285714"), D("70.00"), True),  # 69.9950：低邊界剛好等於容差
        (D("99.99271429"), D("70.00"), False),  # 69.9949
        # 4 位：100.00007143 × 70% = 70.00005 → 70.0001（half-up），和 70.0000 差 0.0001 > 0.00005
        (D("100.00007143"), D("70.0000"), False),
        (D("100.00007143"), D("70.0001"), True),
        (D("100.00014286"), D("70.0001"), True),  # 70.0001
    ],
)
def test_rounding_boundary(initial, doc_strike, ok):
    r, decisions = run([{"initial": initial, "strike": doc_strike}], ki_pct=EMPTY, ko_pct=None)
    assert (r.status == S.PASS) is ok, r.message
    assert bool(decisions) is ok


def test_two_place_document_value_exactly_half_a_unit_away_matches():
    """算出 70.0050，說明書 2 位 70.01 或 70.00：都剛好差 0.005，算相符（不論說明書是先四捨五入到 4 位還是直接到 2 位）。"""
    for doc in (D("70.00"), D("70.01")):
        r, decisions = run([{"initial": D("100.00714286"), "strike": doc}], ki_pct=EMPTY, ko_pct=None)
        assert r.status == S.PASS, (doc, r.message)
        assert written(decisions)["UL_1_執行價"] == D("70.0050")


def test_four_place_document_value_exactly_half_a_unit_away_matches():
    """說明書 6 位、算出 4 位：容差以第 4 位計（0.00005）。"""
    r, _ = run([{"initial": D("100"), "strike": D("70.000050")}], ki_pct=EMPTY, ko_pct=None)
    assert r.status == S.PASS, r.message
    r, _ = run([{"initial": D("100"), "strike": D("70.000051")}], ki_pct=EMPTY, ko_pct=None)
    assert r.status == S.REVIEW_REQUIRED


# ---------------------------------------------------------------- 不符 → 轉人工


def test_price_off_by_more_than_the_tolerance_requires_review_and_writes_nothing():
    r, decisions = run(
        [
            {"initial": D("123.45"), "strike": D("86.42"), "ki": D("74.07"), "ko": D("123.45")},
            {"initial": D("87.2"), "strike": D("61.04"), "ki": D("52.40"), "ko": D("87.2")},
        ]
    )
    assert (r.status, r.reason_code) == (S.REVIEW_REQUIRED, VWAP_PRICE_MISMATCH)
    assert decisions == [], "價格欄都不寫（含相符的格子與進場價）"
    assert "UL_2（T2 UN）下限價 算出 52.3200、說明書 52.40、容差 ±0.005" in r.message, r.message
    assert "UL_1" not in r.message, "只列超過容差的格子"
    assert r.expected["UL_2（T2 UN）下限價"] == D("52.3200")
    assert r.actual["UL_2（T2 UN）下限價"] == D("52.40")


def test_wrong_sheet_ratio_shows_up_as_prices_off_the_document():
    r, decisions = run([{"initial": D("100"), "strike": D("70")}], strike_pct=D(71), ki_pct=EMPTY, ko_pct=None)
    assert (r.status, decisions) == (S.REVIEW_REQUIRED, [])
    assert "執行價 算出 71.0000、說明書 70、容差 ±0.5" in r.message, r.message


# ---------------------------------------------------------------- 比例缺漏 → 轉人工


@pytest.mark.parametrize(
    ("sheet", "named"),
    [
        ({"strike_pct": None}, "「K(%)」空白"),
        ({"ki_pct": EMPTY}, "「KI(%)」的值 - 看不懂"),
        ({"ko_pct": "百分百"}, "「KO(%)」的值 百分百 看不懂"),
        ({"strike_pct": D(0)}, "「K(%)」的值 0 看不懂"),
    ],
)
def test_missing_or_unreadable_ratio_requires_review(sheet, named):
    r, decisions = run([{"initial": D("123.45"), "strike": D("86.415"), "ki": D("74.07"), "ko": D("123.45")}], **sheet)
    assert (r.status, r.reason_code, decisions) == (S.REVIEW_REQUIRED, VWAP_RATIO_UNREADABLE, [])
    assert named in r.message, r.message


def test_missing_initial_price_in_the_document_requires_review():
    r, decisions = run([{"strike": D("70")}], ki_pct=EMPTY, ko_pct=None)
    assert (r.status, r.reason_code, decisions) == (S.REVIEW_REQUIRED, VWAP_RATIO_UNREADABLE, [])
    assert "說明書價格表 UL_1 沒有進場價" in r.message


# ---------------------------------------------------------------- 不是 VWAP


@pytest.mark.parametrize("pricing", ["開盤價", "收盤價", None])
def test_non_vwap_products_have_no_backfill_price_result(pricing):
    r, decisions = run(
        [{"initial": D("123.45"), "strike": D("99"), "ki": D("74.07"), "ko": D("123.45")}], initial_pricing=pricing
    )
    assert (r, decisions) == (None, [])

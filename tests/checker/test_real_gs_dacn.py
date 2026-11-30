"""本機 GS DACN 真實樣本（workflow #601）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.DACN`）。斷言與探勘結論一致（docs/checker/templates/gs-zh-dacn.md §4、
docs/checker/rules/gs-dacn-check-rules.md §5）：2 份說明書與 2 份投資人須知都是現行版、辨識成 GS DACN；沒有一份被認成
GS FCN。四處保證期數 g 相同、= Non-Call；配息門檻 = 價格表應計執行價格欄頭 %；每個情境的配息表都讀得出來；投資人須知
兩處 g、應計執行價格欄頭 % 都 = 同商品說明書。參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import GS_DACN, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from real_data import DACN, requires

pytestmark = [pytest.mark.real_samples, requires(DACN / "148*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(DACN.glob("148*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is GS_DACN and result.status == S.PASS:
            sheet = (GS_DACN.iis.read if iis else GS_DACN.read)(lines)
        out.append((path.stem[:12], iis, template, result, sheet))
    return out


def _sheets(documents):
    assert all(sheet is not None for *_, sheet in documents), "有樣本沒有辨識成 GS DACN"
    return documents


def _pairs(documents):
    by_code: dict[str, dict[bool, object]] = {}
    for code, iis, _, _, sheet in _sheets(documents):
        by_code.setdefault(code, {})[iis] = sheet
    return list(by_code.values())


def test_samples_are_current_gs_dacn(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _ in documents)
    assert seen == Counter({(False, GS_DACN.template_id): 2, (True, GS_DACN.iis.template_id): 2})
    assert all(template is GS_DACN for _, _, template, _, _ in documents), "沒有一份被認成 GS FCN"


def test_dacn_fields_of_the_term_sheets(documents):
    for pair in _pairs(documents):
        f = pair[False].f
        g = f("coupon_guaranteed_periods")
        assert g.ok and g.value == f("first_callable_period").value
        assert all(p.value.ok and p.value.value == g.value for p in f("guaranteed_places").value)
        table = f("underlying_table").value
        assert f("coupon_barrier_pct").value == table.pcts["barrier"]
        assert all("barrier" in r.prices for r in f("underlying_prices").value)
        tables = f("scenario_tables").value
        assert [t.scenario for t in tables] == [1, 2, 3, 4]
        assert all(not t.problem and t.rows and t.total is not None for t in tables)
        assert all(t.rows[0].fixed and t.rows[0].last == g.value for t in tables)
        assert tables[1].exit_period == tables[1].rows[-1].last
        assert {t.rows[-1].last for t in tables[2:]} == {f("tenor_months").value}
        annualized = [o for o in f("scenario_params").value if o.code == "scenario_annualized_return"]
        assert sorted(o.where.split("情境 ")[1][0] for o in annualized) == ["1", "2"]  # 情境 3 不交


def test_investor_sheets_match_their_term_sheets(documents):
    for pair in _pairs(documents):
        ts, iis = pair[False].f, pair[True].f
        g = ts("coupon_guaranteed_periods").value
        assert iis("guaranteed_periods").value == iis("accrual_from_periods").value == g
        assert iis("coupon_barrier_pct").value == ts("coupon_barrier_pct").value
        barriers = {r.ticker: r.prices["barrier"] for r in ts("underlying_prices").value}
        assert {r.ticker: r.prices["barrier"] for r in iis("underlying_prices").value} == barriers


def test_dacn_fields_are_all_read(documents):
    """DACN 新讀的欄位（與搬到第 14 項的期初定價）全部讀得到。"""
    dacn_fields = {"coupon_guaranteed_periods", "coupon_barrier_pct", "scenario_tables", "guaranteed_places"}
    for _, _, _, _, sheet in _sheets(documents):
        unread = {name for name, pf in sheet.fields.items() if pf.status not in READ}
        assert not unread & (dacn_fields | {"guaranteed_periods", "accrual_from_periods", "initial_pricing"}), unread

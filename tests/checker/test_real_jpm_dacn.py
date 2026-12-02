"""本機 JPM DACN 真實樣本（workflow #643）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.DACN`）。斷言與探勘結論一致（docs/checker/templates/jpm-zh-dacn.md §6、
docs/checker/rules/jpm-dacn-check-rules.md §5）：5 份說明書與 5 份投資人須知都是現行版、辨識成 JPM DACN；沒有一份被認成
JPM FCN。保證期數 g = Non-Call = 1；區間配息期別 = 第 2 期到天期；配息門檻 = 執行價；情境 (i)～(iii) 的配息算式都讀得
出來（情境 (i) 只有固定列）；投資人須知的 g、區間配息期別與配息門檻 = 同商品說明書。參考條件表要另外準備，整批核對的
試跑結果記在 PR。
"""

from collections import Counter

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import JPM, JPM_DACN, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from real_data import DACN, requires

pytestmark = [pytest.mark.real_samples, requires(DACN / "076*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(DACN.glob("076*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is JPM_DACN and result.status == S.PASS:
            sheet = (JPM_DACN.iis.read if iis else JPM_DACN.read)(lines)
        out.append((path.stem[:12], iis, template, result, sheet))
    return out


def _sheets(documents):
    assert all(sheet is not None for *_, sheet in documents), "有樣本沒有辨識成 JPM DACN"
    return documents


def _pairs(documents):
    by_code: dict[str, dict[bool, object]] = {}
    for code, iis, _, _, sheet in _sheets(documents):
        by_code.setdefault(code, {})[iis] = sheet
    return list(by_code.values())


def test_samples_are_current_jpm_dacn(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _ in documents)
    assert seen == Counter({(False, JPM_DACN.template_id): 5, (True, JPM_DACN.iis.template_id): 5})
    assert all(template is not JPM for _, _, template, _, _ in documents), "沒有一份被認成 JPM FCN"


def test_dacn_fields_of_the_term_sheets(documents):
    for pair in _pairs(documents):
        f = pair[False].f
        g, tenor = f("coupon_guaranteed_periods").value, f("tenor_months").value
        assert g == f("first_callable_period").value == 1
        assert f("accrual_range").value == (g + 1, tenor)
        assert f("coupon_barrier_pct").value == f("strike_pct").value
        scenarios = f("scenario_coupons").value
        assert [s.number for s in scenarios] == [1, 2, 3]
        assert all(not s.problem and s.rows[0].fixed and s.rows[0].last == g for s in scenarios)
        assert len(scenarios[0].rows) == 1
        assert all([(r.first, r.last) for r in s.rows[1:]] == [(g + 1, tenor)] for s in scenarios[1:])
        assert not [o for o in f("scenario_params").value if o.code == "scenario_annualized_return"]


def test_investor_sheets_match_their_term_sheets(documents):
    for pair in _pairs(documents):
        ts, iis = pair[False].f, pair[True].f
        assert iis("guaranteed_periods").value == ts("coupon_guaranteed_periods").value
        assert iis("accrual_periods").value == ts("accrual_range").value
        assert iis("coupon_barrier_pct").value == ts("coupon_barrier_pct").value


def test_all_fields_are_read(documents):
    """說明書與投資人須知的欄位全部讀得到（第 9 項條號和標題同一行的樣本也讀得到價格表）。"""
    for _, _, _, _, sheet in _sheets(documents):
        unread = {name for name, pf in sheet.fields.items() if pf.status not in READ}
        assert not unread, unread

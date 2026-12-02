"""本機 HSBC DACN 真實樣本（workflow #644）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.DACN`）。斷言與探勘結論一致（docs/checker/templates/hsbc-zh-dacn.md §6、
docs/checker/rules/hsbc-dacn-check-rules.md §6）：2 份說明書與 2 份投資人須知都是現行版、辨識成 HSBC DACN；沒有一份被認成
HSBC FCN。保證期數 g = Non-Call = 1；區間配息期別 = 第 2 期到天期；變動配息率的年利率 = 固定配息率；區間下限價欄頭讀得到 %；
情境一～三的配息算式都讀得出來（情境一、二各一行固定、一行區間，情境三只有固定列）；說明書的 DACN 專屬規則全部通過；
投資人須知的 g = 同商品說明書。參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import HSBC, HSBC_DACN, detect, detect_iis
from fcn_checker.rules.kit import IssuerContext
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from harness import CONFIG
from real_data import DACN, requires

pytestmark = [pytest.mark.real_samples, requires(DACN / "325*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc), doc.page_count


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的範本, 辨識結果, 讀出結果或 None, 頁數）。"""
    out = []
    for path in sorted(DACN.glob("325*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines, pages = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is HSBC_DACN and result.status == S.PASS:
            sheet = (HSBC_DACN.iis.read if iis else HSBC_DACN.read)(lines)
        out.append((path.stem[:12], iis, template, result, sheet, pages))
    return out


def _pairs(documents):
    assert all(doc[4] is not None for doc in documents), "有樣本沒有辨識成 HSBC DACN"
    by_code: dict[str, dict[bool, tuple]] = {}
    for code, iis, _, _, sheet, pages in documents:
        by_code.setdefault(code, {})[iis] = (sheet, pages)
    return list(by_code.values())


def test_samples_are_current_hsbc_dacn(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _, _ in documents)
    assert seen == Counter({(False, HSBC_DACN.template_id): 2, (True, HSBC_DACN.iis.template_id): 2})
    assert all(template is not HSBC for _, _, template, *_ in documents), "沒有一份被認成 HSBC FCN"


def test_dacn_fields_of_the_term_sheets(documents):
    for pair in _pairs(documents):
        f = pair[False][0].f
        g, tenor = f("coupon_guaranteed_periods").value, f("tenor_months").value
        assert g == f("first_callable_period").value == 1
        assert f("accrual_range").value == (g + 1, tenor)
        assert f("accrual_rate_pct").value == f("coupon_pa_pct").value
        assert f("coupon_barrier_pct").ok
        scenarios = f("scenario_coupons").value
        assert [s.number for s in scenarios.cases] == [1, 2, 3]
        assert all(not s.problem and s.rows[0].fixed and s.rows[0].last == g for s in scenarios.cases)
        assert [len(s.rows) for s in scenarios.cases] == [2, 2, 1]
        assert not [o for o in f("scenario_params").value if o.code == "scenario_annualized_return"]


def test_dacn_rules_pass_on_the_term_sheets(documents):
    """說明書內部規則（HSBC FCN 的價格表、日期表、名稱與幣別，加上 DACN 專屬規則）全部通過。"""
    for pair in _pairs(documents):
        ts, pages = pair[False]
        ctx = IssuerContext(ts, CONFIG.review_standard, "HSBC", {}, "參考條件表", CONFIG.exchange_calendar, pages=pages)
        bad = [(r.rule_id, r.field, r.message) for r in HSBC_DACN.rules(ctx) if r.status != S.PASS]
        assert not bad, bad


def test_investor_sheets_match_their_term_sheets(documents):
    for pair in _pairs(documents):
        ts, iis = pair[False][0].f, pair[True][0].f
        assert iis("guaranteed_periods").value == ts("coupon_guaranteed_periods").value


def test_all_fields_are_read(documents):
    for _, _, _, _, sheet, _ in documents:
        unread = {name for name, pf in sheet.fields.items() if pf.status not in READ}
        assert not unread, unread

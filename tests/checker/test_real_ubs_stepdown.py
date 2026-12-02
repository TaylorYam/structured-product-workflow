"""本機 UBS FCN_Stepdown 真實樣本（workflow #641）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.STEPDOWN`，商品代號前 3 碼 092 是 UBS）。斷言與探勘結論一致
（docs/checker/templates/ubs-zh-stepdown.md §3～§5）：每份說明書都停在 UBS FCN_Stepdown 範本，沒有一份被認成 UBS FCN 或 DACN；
每期 KO 表寫「期初價格之N%」的通過，寫「目標價格之N%」（說明書沒有定義）的判範本不支援。通過的：KO 每日觀察、記憶式、
Non-Call 1；每期 KO 表期別從 1 起連續、和配息表同期數；每期 KO% 從第 1 期起固定往下降；各標的 KO 價 = 期初價格 × 第 1 期
KO%（half-up 4 位）；每日型比價日每一期都列。投資人須知由 UBS FCN 的投資人須知範本認。
參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import UBS, UBS_DACN, UBS_STEPDOWN, detect, detect_iis
from fcn_checker.parsers import ubs_stepdown
from fcn_checker.schema import CheckStatus as S
from real_data import STEPDOWN, requires

pytestmark = [pytest.mark.real_samples, requires(STEPDOWN / "092*_TS.pdf")]
Q4 = Decimal("0.0001")


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（是否投資人須知, 原始行, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(STEPDOWN.glob("092*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is not None and result.status == S.PASS:
            sheet = (template.iis.read if iis else template.read)(lines)
        out.append((iis, lines, template, result, sheet))
    return out


def test_term_sheets_stay_in_the_stepdown_template(documents):
    """說明書都停在本範本：通過的是本範本，判不支援的也是本範本的「目標價格」那一項（不是被 FCN、DACN 認走；FCN 範本本身
    不寫「不是 Stepdown」，由範本順序擋住，#436）。"""
    term_sheets = [(lines, t, r) for iis, lines, t, r, _ in documents if not iis]
    assert term_sheets
    for lines, template, result in term_sheets:
        assert not UBS_DACN.detect(lines).matched
        stepdown = UBS_STEPDOWN.detect(lines)
        assert stepdown.matched or stepdown.unsupported
        if template is None:
            assert result.status == S.REVIEW_REQUIRED and "目標價格" in result.message
        else:
            assert template is UBS_STEPDOWN
    seen = Counter((t.template_id if t else None) for _, t, _ in term_sheets)
    assert seen[UBS_STEPDOWN.template_id] >= 1


def test_investor_sheets_use_the_ubs_fcn_template(documents):
    sheets = [(t, r) for iis, _, t, r, _ in documents if iis]
    assert sheets
    for template, result in sheets:
        assert template is UBS and result.status == S.PASS


def test_every_field_reads(documents):
    """通過的說明書每個欄位都讀得到（不適用、沒有的除外）。"""
    for iis, _, _, _, sheet in documents:
        if sheet is None or iis:
            continue
        bad = {
            k: v.status.value
            for k, v in sheet.fields.items()
            if not v.ok and v.status.value not in ("not_applicable", "absent")
        }
        assert bad == {}


def test_ko_table_lines_up_with_the_coupon_table(documents):
    for iis, _, _, _, ts in documents:
        if ts is None or iis:
            continue
        table, coupon = ts.f("ko_table").value, ts.f("coupon_table").value["rows"]
        assert [r.period for r in table] == list(range(1, len(coupon) + 1))
        assert {r.base for r in table} == {ubs_stepdown.BASE}


def test_ko_levels_step_down_by_a_fixed_step(documents):
    term_sheets = [s for iis, _, _, _, s in documents if s is not None and not iis]
    assert term_sheets
    for ts in term_sheets:
        f = ts.f
        assert f("ko_observation").value == "D" and f("ko_memory").value is True
        ko, step, levels = f("ko_pct").value, f("ko_step_pct").value, f("ko_levels").value
        assert step > 0
        assert [lv.period for lv in levels] == list(range(1, len(levels) + 1))
        assert [lv.pct for lv in levels] == [ko - step * (n - 1) for n in range(1, len(levels) + 1)]
        schedule = f("autocall_schedule").value
        assert schedule.first_callable == 1 and len(levels) == schedule.periods
        for row in f("underlying_prices").value:
            assert row.prices["ko"] == (row.prices["initial"] * ko / 100).quantize(Q4, ROUND_HALF_UP)


def test_daily_compare_dates_list_every_period(documents):
    """每日型比價日：第 1 期到最後一期每一期都列（ADR 0033），最後一期 = 期末訂價日。"""
    for iis, _, _, _, ts in documents:
        if ts is None or iis:
            continue
        schedule = ts.f("autocall_schedule").value
        assert schedule.listed
        assert sorted(schedule.dates) == list(range(1, schedule.periods + 1))
        dates = [schedule.dates[p] for p in sorted(schedule.dates)]
        assert dates == sorted(dates) and len(set(dates)) == len(dates)
        assert dates[-1] == ts.f("final_valuation_date").value

"""本機 BNP FCN_Stepdown 真實樣本（workflow #642）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.STEPDOWN`，商品代號前 3 碼 082 是 BNP），目前只有 1 組。斷言與探勘結論一致
（docs/checker/templates/bnp-zh-stepdown.md §3～§5）：說明書由 BNP FCN_Stepdown 範本認（不是 BNP FCN、DACN、Super Bull），
投資人須知由 BNP FCN_Stepdown 投資人須知範本認；KO 每期觀察、記憶式、Non-Call 1、KI 期末觀察；第 14 項日期表每一期都有
自動提前贖回評價日與 KO%，KO% 從第 1 期起固定往下降；各標的 KO 價 = 期初價格 × 第 1 期 KO%（half-up 4 位）；
投資人須知不交出 KO%。參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from decimal import ROUND_HALF_UP, Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import BNP_DACN, BNP_STEPDOWN, BNP_SUPER_BULL, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from real_data import STEPDOWN, requires

pytestmark = [pytest.mark.real_samples, requires(STEPDOWN / "082*_TS.pdf")]
Q4 = Decimal("0.0001")


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（是否投資人須知, 原始行, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(STEPDOWN.glob("082*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is not None and result.status == S.PASS:
            sheet = (template.iis.read if iis else template.read)(lines)
        out.append((iis, lines, template, result, sheet))
    return out


def term_sheets(documents):
    out = [s for iis, _, _, _, s in documents if s is not None and not iis]
    assert out
    return out


def test_every_sample_is_taken_by_the_stepdown_templates(documents):
    """說明書與投資人須知都由 Stepdown 範本認；DACN、Super Bull 範本不認（FCN 範本本身認得，由範本順序擋住，#436）。"""
    assert documents
    for iis, lines, template, result, _ in documents:
        assert template is BNP_STEPDOWN and result.status == S.PASS, result.message
        for other in (BNP_DACN, BNP_SUPER_BULL):
            assert not (other.iis.detect if iis else other.detect)(lines).matched


def test_every_field_reads(documents):
    """說明書每個欄位都讀得到（不適用、沒有的除外）。"""
    for ts in term_sheets(documents):
        bad = {
            k: v.status.value
            for k, v in ts.fields.items()
            if not v.ok and v.status.value not in ("not_applicable", "absent")
        }
        assert bad == {}


def test_investor_sheets_read_without_ko_pct(documents):
    sheets = [s for iis, _, _, _, s in documents if s is not None and iis]
    assert sheets
    for sheet in sheets:
        assert "ko_pct" not in sheet.provided and "ko_pct" not in sheet.fields
        bad = {k: v.status.value for k, v in sheet.fields.items() if k in sheet.provided and not v.ok}
        assert bad == {}


def test_ko_levels_step_down_by_a_fixed_step(documents):
    for ts in term_sheets(documents):
        f = ts.f
        assert f("ko_observation").value == "P" and f("ko_memory").value is True and f("ki_type").value == "AM"
        ko, step, levels = f("ko_pct").value, f("ko_step_pct").value, f("ko_levels").value
        assert step > 0
        assert [lv.period for lv in levels] == list(range(1, len(levels) + 1))
        assert [lv.pct for lv in levels] == [ko - step * (n - 1) for n in range(1, len(levels) + 1)]
        schedule = f("autocall_schedule").value
        assert schedule.first_callable == 1 and len(levels) == schedule.periods == f("tenor_months").value
        rows = f("date_table").value["rows"]
        assert all(r["pricing"] is not None and r["ko"] is not None for r in rows)
        for row in f("underlying_prices").value:
            assert row.prices["ko"] == (row.prices["initial"] * ko / 100).quantize(Q4, ROUND_HALF_UP)


def test_periodic_compare_dates_list_every_period(documents):
    """每期型比價日：第 1 期到最後一期每一期都有日期，最後一期 = 期末評價日。"""
    for ts in term_sheets(documents):
        schedule = ts.f("autocall_schedule").value
        assert sorted(schedule.dates) == list(range(1, schedule.periods + 1))
        dates = [schedule.dates[p] for p in sorted(schedule.dates)]
        assert dates == sorted(dates) and len(set(dates)) == len(dates)
        assert dates[-1] == ts.f("final_valuation_date").value

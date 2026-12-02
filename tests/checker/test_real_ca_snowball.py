"""本機 CA Snowball／Snowball_Stepdown 真實樣本（workflow #666）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.SNOWBALL`，商品代號前 3 碼 086 是 CA）。斷言與探勘結論一致
（docs/checker/templates/ca-zh-snowball.md §1、§5）：4 對樣本裡 2 對是現行版、辨識成 CA Snowball，2 對是舊版、停在本範本判範本
不支援（沒有一份被認成 CA FCN、Stepdown、DACN、BEN 或 Super Bull）。現行版都是記憶式、KI 期末觀察、Non-Call 1；KO 表每月一列到
天期前一個月，KO% 從第 1 期起固定往下降；各標的 KO 價 = 期初訂價 × 第 1 期 KO%（half-up 4 位）；比價日第 m 期 = 第 m 個月的
觀察日、末期 = 期末訂價日。參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import CA_SNOWBALL, detect, detect_iis
from fcn_checker.parsers import ca_snowball, ca_snowball_iis
from fcn_checker.schema import CheckStatus as S
from real_data import SNOWBALL, requires

pytestmark = [pytest.mark.real_samples, requires(SNOWBALL / "086*_TS.pdf")]
Q4 = Decimal("0.0001")


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（是否投資人須知, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(SNOWBALL.glob("086*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is not None and result.status == S.PASS:
            sheet = (template.iis.read if iis else template.read)(lines)
        out.append((iis, template, result, sheet))
    return out


def test_current_samples_are_ca_snowball_and_old_ones_stop_there(documents):
    for want_iis, old in ((False, ca_snowball.OLD_VERSION), (True, ca_snowball_iis.OLD_VERSION)):
        seen = Counter((t.template_id if t else r.reason_code) for iis, t, r, _ in documents if iis == want_iis)
        assert seen == Counter({CA_SNOWBALL.template_id: 2, "template_unsupported": 2})
        for iis, t, r, _ in documents:
            if iis == want_iis and t is None:
                assert old in r.message


def test_every_field_reads(documents):
    """現行版說明書與投資人須知每個欄位都讀得到（不適用、沒有的除外）。"""
    read = [s for _, _, _, s in documents if s is not None]
    assert len(read) == 4
    for sheet in read:
        bad = {
            k: v.status.value
            for k, v in sheet.fields.items()
            if not v.ok and v.status.value not in ("not_applicable", "absent")
        }
        assert bad == {}


def test_ko_levels_step_down_monthly_until_the_month_before_maturity(documents):
    term_sheets = [s for iis, _, _, s in documents if s is not None and not iis]
    assert len(term_sheets) == 2
    for ts in term_sheets:
        f = ts.f
        assert f("ko_observation").value == "P" and f("ko_memory").value is True and f("ki_type").value == "AM"
        tenor = f("tenor_months").value
        assert list(f("observation_months").value) == list(range(1, tenor))
        ko, step, levels = f("ko_pct").value, f("ko_step_pct").value, f("ko_levels").value
        assert step > 0
        assert [lv.pct for lv in levels] == [ko - step * (n - 1) for n in range(1, tenor)]
        for row in f("underlying_prices").value:
            assert row.prices["ko"] == (row.prices["initial"] * ko / 100).quantize(Q4, ROUND_HALF_UP)
        schedule = f("autocall_schedule").value
        assert schedule.first_callable == 1 and schedule.periods == tenor
        assert schedule.dates[tenor] == f("final_valuation_date").value
        # 年化紅利 × 天期 ÷ 12 = 第 9 項 (b)(i) 的到期紅利
        assert f("coupon_pa_pct").value * tenor / 12 == f("maturity_bonus_pct").value

"""本機 SG Snowball 真實樣本（workflow #667）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.SNOWBALL`：探勘的 2 對）。斷言與探勘結論一致（docs/checker/templates/sg-zh-snowball.md
§4、docs/checker/rules/sg-snowball-check-rules.md §6）：說明書與投資人須知都是現行版、辨識成 SG Snowball；沒有一份被認成 SG FCN、
BEN 或 DACN。都是美元、12 個月、3 檔、每期觀察記憶式、Non-Call 1、第 1 期 KO 100% 且每期固定往下降、KI 到期觀察；紅利的其他
出處 = 第 8 項；到期贖回 % = 100% + 紅利 × 期數 ÷ 12；投資人須知的紅利、到期贖回 % = 同商品說明書。說明書欄位都讀得到；投資人
須知商品簡介沒有寫 RR 等級（不交出）。參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter
from decimal import Decimal

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import SG_SNOWBALL, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from real_data import SNOWBALL, requires

pytestmark = [pytest.mark.real_samples, requires(SNOWBALL / "037*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的上手範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(SNOWBALL.glob("037*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is SG_SNOWBALL and result.status == S.PASS:
            sheet = (SG_SNOWBALL.iis.read if iis else SG_SNOWBALL.read)(lines)
        out.append((path.stem[:12], iis, template, result, sheet))
    return out


def test_samples_are_current_sg_snowball(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _ in documents)
    assert seen == Counter({(False, SG_SNOWBALL.template_id): 2, (True, SG_SNOWBALL.iis.template_id): 2})
    assert all(t is SG_SNOWBALL for _, _, t, _, _ in documents), "沒有一份被認成 SG FCN、BEN 或 DACN"


def test_every_field_of_the_samples_is_read(documents):
    unread = {
        (iis, name)
        for _, iis, _, _, sheet in documents
        if sheet is not None
        for name, pf in sheet.fields.items()
        if pf.status not in READ and (not iis or name in sheet.provided)
    }
    assert not unread, unread


def test_samples_follow_the_sampled_snowball_terms(documents):
    term_sheets = [s for _, iis, _, _, s in documents if s is not None and not iis]
    assert len(term_sheets) == 2
    for ts in term_sheets:
        f = ts.f
        bonus, tenor = f("coupon_pa_pct").value, f("tenor_months").value
        assert (f("currency_zh").value, tenor, len(f("underlyings").value)) == ("美元", 12, 3)
        assert (f("ko_observation").value, f("ko_memory").value, f("ki_type").value) == ("P", True, "AM")
        assert f("first_callable_period").value == 1
        assert f("ko_pct").value == Decimal(100) and f("ko_step_pct").value > 0
        levels = [x.pct for x in f("ko_levels").value]
        assert len(levels) == tenor and all(
            a - b == f("ko_step_pct").value for a, b in zip(levels, levels[1:], strict=False)
        )
        assert f("maturity_redemption_pct").value == 100 + bonus * tenor / 12
        assert len(ts.bonus_mentions) == 2
        assert all(m.parsed("x").value == bonus for m in ts.bonus_mentions)
        assert [s.number for s in ts.snowball.scenarios] == ["一", "二", "三", "四"]
        assert ts.ko_dates.value["dates"] == [r["pricing"] for r in f("date_table").value["rows"]]


def test_investor_sheets_agree_with_their_term_sheets(documents):
    by_code = {(code, iis): s for code, iis, _, _, s in documents if s is not None}
    pairs = [(by_code[(code, False)], s) for (code, iis), s in by_code.items() if iis]
    assert len(pairs) == 2
    for ts, iis in pairs:
        assert iis.f("coupon_pa_pct").value == ts.f("coupon_pa_pct").value
        assert iis.f("maturity_redemption_pct").value == ts.f("maturity_redemption_pct").value
        assert (iis.f("has_autocall").value, iis.f("ko_memory").value, iis.f("ki_type").value) == (True, True, "AM")
        assert "risk_level_summary" not in iis.provided

"""本機 SG BEN 真實樣本（workflow #637）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.BEN` 裡 SG 的部分：探勘 3 對中的 2 對；第 3 對在參考條件表回報包，只由本機試跑涵蓋，
見核對規則 §6）。斷言與探勘結論一致（docs/checker/templates/sg-zh-ben.md §4、
docs/checker/rules/sg-ben-check-rules.md §5）：說明書與投資人須知都是現行版、辨識成 SG BEN；沒有一份被認成 SG FCN 或 DACN。
都是 Digital（參與率 0）、單一標的、門檻價 % = 執行價 %、沒有 KO、無 KI；紅利的其他出處 = 第 8 項；投資人須知的紅利 = 同商品
說明書。說明書第二章事業名稱缺漏是文件本身的錯（交由共用規則判錯），其他欄位都讀得到。參考條件表要另外準備，整批核對的試跑
結果記在 PR。
"""

from collections import Counter

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import SG_BEN, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from real_data import BEN, requires

pytestmark = [pytest.mark.real_samples, requires(BEN / "037*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)
DOCUMENT_DEFECTS = {"distributor_name_ch2"}  # 樣本本身缺的欄位（文件錯，不是讀不到）


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的上手, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(BEN.glob("037*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        issuer, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if issuer is SG_BEN and result.status == S.PASS:
            sheet = (SG_BEN.iis.read if iis else SG_BEN.read)(lines)
        out.append((path.stem[:12], iis, issuer, result, sheet))
    return out


def test_samples_are_current_sg_ben(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _ in documents)
    assert seen == Counter({(False, SG_BEN.template_id): 2, (True, SG_BEN.iis.template_id): 2})
    assert all(issuer is SG_BEN for _, _, issuer, _, _ in documents), "沒有一份被認成 SG FCN 或 DACN"


def test_every_field_of_the_samples_is_read(documents):
    unread = {
        (iis, name)
        for _, iis, _, _, sheet in documents
        if sheet is not None
        for name, pf in sheet.fields.items()
        if pf.status not in READ
    }
    assert unread <= {(False, name) for name in DOCUMENT_DEFECTS}, unread


def test_samples_follow_the_sampled_ben_terms(documents):
    """Digital（參與率 0）、單一標的、門檻價 % = 執行價 %、沒有 KO（Non-Call = 天期、比價日只有最終評價日）、無 KI；紅利的
    其他出處（第 15 項假設、情境一）= 第 8 項紅利；價格表門檻價 = 期初價格 × 門檻價 %。"""
    term_sheets = [s for _, iis, _, _, s in documents if s is not None and not iis]
    assert len(term_sheets) == 2
    for ts in term_sheets:
        f = ts.f
        bonus, tenor = f("coupon_pa_pct").value, f("tenor_months").value
        assert f("participation_pct").value == 0
        assert len(f("underlyings").value) == 1
        assert f("coupon_barrier_pct").value == f("strike_pct").value
        assert (f("ko_observation").value, f("ko_memory").value, f("ki_type").value) == ("P", False, "none")
        assert f("first_callable_period").value == tenor
        assert list(f("autocall_schedule").value.dates) == [tenor]
        assert len(ts.bonus_mentions) == 2
        assert all(m.parsed("x").value == bonus for m in ts.bonus_mentions)
        assert [s.number for s in ts.scenarios.scenarios] == ["一", "二", "三"]


def test_investor_sheets_agree_with_their_term_sheets(documents):
    by_code = {(code, iis): s for code, iis, _, _, s in documents if s is not None}
    pairs = [(by_code[(code, False)], s) for (code, iis), s in by_code.items() if iis]
    assert len(pairs) == 2
    for ts, iis in pairs:
        assert iis.f("coupon_pa_pct").value == ts.f("coupon_pa_pct").value
        assert iis.f("has_autocall").value is False
        assert iis.f("ki_type").value == "none"

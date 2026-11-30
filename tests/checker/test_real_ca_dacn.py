"""本機 CA DACN 真實樣本（workflow #600）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本為說明書＋投資人須知成對（`real_data.DACN`）。斷言與探勘結論一致（docs/checker/templates/ca-zh-dacn.md §4、
docs/checker/rules/ca-dacn-check-rules.md §5、§6）：3 份說明書與 3 份投資人須知都是現行版、辨識成 CA DACN；沒有一份被認成
CA FCN、Stepdown、BEN 或 Super Bull；每個欄位都讀得到。全部美元、多標的、KO 每日＋記憶式、保證期數 = Non-Call = 1、
區間累積期別 = 2 到天期、配息門檻 = 執行價 %、說明書沒有年利率；第 16 項基本假設與情境二、三的 g 與期別都和第 9 項 (a)
相同。投資人須知的保證期數 = 說明書；有 2 份投資人須知的區間累積期別和說明書不同（真實文件差異，試跑判不一致）。
參考條件表要另外準備，整批核對的試跑結果記在 PR。
"""

from collections import Counter

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import CA_DACN, detect, detect_iis
from fcn_checker.schema import CheckStatus as S
from fcn_checker.schema import FieldStatus
from real_data import DACN, requires

pytestmark = [pytest.mark.real_samples, requires(DACN / "086*_TS.pdf")]
READ = (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE)


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def documents():
    """每份樣本：（商品代號, 是否投資人須知, 辨識到的範本, 辨識結果, 讀出結果或 None）。"""
    out = []
    for path in sorted(DACN.glob("086*.pdf")):
        iis = path.stem.endswith("_IIS")
        lines = _lines(path)
        template, result = (detect_iis if iis else detect)(lines)
        sheet = None
        if template is CA_DACN and result.status == S.PASS:
            sheet = (CA_DACN.iis.read if iis else CA_DACN.read)(lines)
        out.append((path.stem[:12], iis, template, result, sheet))
    return out


def test_samples_are_current_ca_dacn(documents):
    seen = Counter((iis, r.actual) for _, iis, _, r, _ in documents)
    assert seen == Counter({(False, CA_DACN.template_id): 3, (True, CA_DACN.iis.template_id): 3})
    assert all(template is CA_DACN for _, _, template, _, _ in documents), "沒有一份被認成其他 CA 範本"


def test_every_field_of_the_samples_is_read(documents):
    unread = Counter(
        (iis, name)
        for _, iis, _, _, sheet in documents
        if sheet is not None
        for name, pf in sheet.fields.items()
        if pf.status not in READ
    )
    assert unread == Counter()


def test_samples_follow_the_sampled_dacn_terms(documents):
    term_sheets = {code: s for code, iis, _, _, s in documents if s is not None and not iis}
    assert len(term_sheets) == 3
    for ts in term_sheets.values():
        f = ts.f
        tenor = f("tenor_months").value
        assert (f("ko_observation").value, f("currency_zh").value, f("ko_memory").value) == ("D", "美元", True)
        assert f("ki_type").value in ("none", "AM")
        assert len(f("underlyings").value) >= 2
        assert f("coupon_guaranteed_periods").value == f("first_callable_period").value == 1
        assert f("accrual_periods").value == (2, tenor)
        assert f("coupon_barrier_pct").value == f("strike_pct").value
        assert f("coupon_pa_pct").status == FieldStatus.NOT_APPLICABLE
        assert [p.value.value for p in f("scenario_guaranteed_places").value] == [1, 1, 1]
        assert [p.value.value for p in f("scenario_accrual_places").value] == [(2, tenor)] * 3
        calcs = f("scenario_calcs").value
        assert len(calcs) == 2 and all(c.fixed.ok and c.accrual.ok and c.total.ok for c in calcs)
        assert [c.accrual.value.days for c in calcs][1] == 0  # 情境三：天數都不符合


def test_investor_sheets_against_their_term_sheets(documents):
    term_sheets = {code: s for code, iis, _, _, s in documents if s is not None and not iis}
    differ = 0
    for code, iis, _, _, sheet in documents:
        if not iis or sheet is None:
            continue
        ts = term_sheets[code]
        assert sheet.fields["guaranteed_periods"].value == ts.f("coupon_guaranteed_periods").value
        differ += sheet.fields["accrual_periods"].value != ts.f("accrual_periods").value
    assert differ == 2  # 探勘發現的真實文件差異（核對規則 §6）

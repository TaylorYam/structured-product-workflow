"""本機 Barclays BEN 真實樣本（workflow #645）；交易資料不進 Git，CI 自動略過。測試碼不含真實商品代號或數值。

樣本只有 1 對（說明書＋投資人須知，在 `real_data.BEN`）。斷言與探勘結論一致（docs/checker/templates/barc-zh-ben.md §4）：
兩份都認得出是 Barclays BEN，交「不支援的範本版本」（只做辨識）；投資人須知不再被 BARC FCN_Stepdown 範本認走。同一資料夾
其他上手的 BEN 樣本都不會被 Barclays BEN 範本認領；BARC 其他商品家族的樣本由 `test_real_samples.py` 等既有測試涵蓋。
"""

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import BARC_BEN, detect, detect_iis
from fcn_checker.parsers import barc_ben
from real_data import BEN, requires

pytestmark = [pytest.mark.real_samples, requires(BEN / "029*_TS.pdf")]


def _lines(path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


def test_barclays_ben_samples_are_recognised_and_go_to_manual_review():
    paths = sorted(BEN.glob("029*.pdf"))
    assert {p.stem.endswith("_IIS") for p in paths} == {False, True}
    for path in paths:
        got, result = (detect_iis if path.stem.endswith("_IIS") else detect)(_lines(path))
        assert got is None and result.reason_code == "template_unsupported", (path.stem[-3:], result.message)
        assert result.message.startswith(barc_ben.DETECT_ONLY)


def test_other_issuers_ben_samples_are_not_claimed():
    others = [p for p in sorted(BEN.glob("*.pdf")) if not p.name.startswith("029")]
    assert others
    for path in others:
        detector = BARC_BEN.iis.detect if path.stem.endswith("_IIS") else BARC_BEN.detect
        d = detector(_lines(path))
        assert not (d.matched or d.unsupported or d.claimed), path.stem[-3:]

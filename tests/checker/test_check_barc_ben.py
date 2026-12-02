"""Barclays BEN 只做範本辨識（workflow #645）：合成說明書與投資人須知（barc_synth.BenSpec）。

規格見 docs/checker/templates/barc-zh-ben.md、barc-zh-ben-iis.md 與 docs/checker/rules/barc-ben-check-rules.md：認得出是 Barclays
BEN（BARC 骨架＋「紅利票息」）時，說明書與投資人須知一律交「不支援的範本版本」（轉人工、不能人工放行），不讀欄位、不跑規則；
BEN 沒有在 `[auto_check_products]` 開放給 BARC，參考條件表寫 BEN 時照「還沒開放」轉人工。
"""

from __future__ import annotations

import importlib
from dataclasses import replace
from pathlib import Path

import fitz
import pytest

from barc_synth import BenSpec, DacnSpec, Spec, StepdownSpec, build_pdf, row
from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import BARC, BARC_BEN, BARC_STEPDOWN, REGISTRY, by_code, detect, detect_iis
from fcn_checker.parsers import barc_ben
from fcn_checker.schema import CheckStatus, DetectionResult
from harness import check_all, iis_path
from reference_synth import build_reference_sheet

REVIEW = CheckStatus.REVIEW_REQUIRED
WITHOUT_BEN = tuple(replace(i, templates=tuple(t for t in i.templates if t is not BARC_BEN)) for i in REGISTRY)


def _lines(path: Path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


@pytest.fixture(scope="module")
def ben_pdf(tmp_path_factory) -> Path:
    spec = BenSpec()
    return build_pdf(tmp_path_factory.mktemp("ben") / f"{spec.product_code}_TS.pdf", spec)


@pytest.mark.parametrize(("kind", "find"), [("ts", detect), ("iis", detect_iis)])
def test_ben_documents_are_recognised_and_go_to_manual_review(ben_pdf, kind, find):
    # 前提：`issuers._detect` 只有「剛好一個」範本交 unsupported 時才報不支援的範本版本。現在 BARC 其他範本對 BEN 文件
    # 都不交 unsupported；將來 BARC FCN／Stepdown 加了版本辨識而也交 unsupported 時，這裡會變成 template_unknown（一樣轉人工，
    # 只是錯訊不同），這個測試會先失敗提醒。
    lines = _lines(ben_pdf if kind == "ts" else iis_path(ben_pdf))
    got, result = find(lines)
    assert got is None
    assert (result.status, result.reason_code) == (REVIEW, "template_unsupported"), result.message
    assert result.message.startswith(barc_ben.DETECT_ONLY)
    assert result.message.endswith("請人工核對，不能人工放行")


def test_without_the_ben_template_the_investor_sheet_would_be_taken_by_stepdown(ben_pdf):
    """BEN 投資人須知價格表只有最初價格、執行價格兩欄：沒有 BEN 範本時被 BARC FCN_Stepdown 投資人須知範本認走（真實樣本也是）。
    BEN 範本排在 BARC 最前面擋住它。"""
    got, _ = detect_iis(_lines(iis_path(ben_pdf)), WITHOUT_BEN)
    assert got is BARC_STEPDOWN
    got, result = detect(_lines(ben_pdf), WITHOUT_BEN)
    assert got is None and result.reason_code == "template_unknown"


def _batch(tmp_path: Path, ben_pdf: Path, rows: list[dict]):
    pdfs = []
    for src in (ben_pdf, iis_path(ben_pdf)):
        dst = tmp_path / src.name
        dst.write_bytes(src.read_bytes())
        pdfs.append(dst)
    sheet = build_reference_sheet(tmp_path / "FCN參考條件.xlsx", rows)
    return check_all(sheet, pdfs).items


def test_a_ben_row_is_still_not_opened_for_barc(tmp_path, ben_pdf):
    """參考條件表寫 BEN：BARC 沒有開放 BEN 自動核對，兩份都照「還沒開放」轉人工、不跑規則。"""
    items = _batch(tmp_path, ben_pdf, [row(BenSpec(), Product="BEN")])
    message = "目前樣態不支援自動核對：BARC 還沒開放「BEN」自動核對（參考條件表 Product）；請人工核對，不能人工放行"
    assert [i.problem_messages for i in items] == [(message,)] * 2
    assert all(not i.identification.checked for i in items)


@pytest.mark.parametrize(
    "rows", [[{"Product": "FCN"}], [{"Product": "FCN_Stepdown"}], []], ids=["fcn", "stepdown", "no-row"]
)
def test_ben_documents_never_pass_as_another_barc_family(tmp_path, ben_pdf, rows):
    """表上寫錯商品種類或沒有列：兩份都停在 BEN 範本（不支援的範本版本），投資人須知不再被認成 Stepdown。"""
    items = _batch(tmp_path, ben_pdf, [row(BenSpec(), **changes) for changes in rows])
    assert len(items) == 2
    for item in items:
        [r] = [r for r in item.report.results if r.rule_id == "template.detect"]
        assert (r.status, r.reason_code) == (REVIEW, "template_unsupported"), item.problem_messages
        assert item.report.template is None
        assert not any(x.rule_id.startswith(("field.", "doc.", "iis.")) for x in item.report.results)


@pytest.mark.parametrize("spec", [Spec(), StepdownSpec(), DacnSpec()], ids=["fcn", "stepdown", "dacn"])
def test_other_barc_families_are_not_claimed(tmp_path, spec):
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    for path, detector in ((pdf, BARC_BEN.detect), (iis_path(pdf), BARC_BEN.iis.detect)):
        d = detector(_lines(path))
        assert not (d.matched or d.unsupported or d.claimed), (path.name, d)
        assert any("紅利票息" in f for f in d.failed)


@pytest.mark.parametrize("module", ["ca_synth", "hsbc_synth", "ms_ben_synth", "sg_synth"])
def test_other_issuers_ben_documents_are_not_claimed(tmp_path, module):
    synth = importlib.import_module(module)
    spec = synth.BenSpec()
    pdf = synth.build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    for path, detector in ((pdf, BARC_BEN.detect), (iis_path(pdf), BARC_BEN.iis.detect)):
        d = detector(_lines(path))
        assert not (d.matched or d.unsupported or d.claimed), (module, path.name)


@pytest.mark.parametrize("kind", ["ts", "iis"])
def test_the_mark_in_another_barc_family_stops_at_ben(tmp_path, kind):
    """BARC FCN 文件出現「紅利票息」：停在 BEN 範本（不支援的範本版本，轉人工），不當 FCN 核對（保守做法）。"""
    spec = Spec()
    pdf = build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    lines = _lines(pdf if kind == "ts" else iis_path(pdf))
    marked = [*lines[:-1], replace(lines[-1], text=lines[-1].text + barc_ben.MARK)]
    got, result = (detect if kind == "ts" else detect_iis)(marked)
    assert got is None and result.reason_code == "template_unsupported", result.message


@pytest.mark.parametrize("kind", ["ts", "iis"])
def test_the_mark_without_the_barc_skeleton_is_claimed(ben_pdf, kind):
    """有「紅利票息」、但 BARC 骨架不齊（這裡拿掉第 1 頁）：停在 BEN 範本（`claimed`），不退回 BARC FCN 範本。"""
    lines = [ln for ln in _lines(ben_pdf if kind == "ts" else iis_path(ben_pdf)) if ln.page != 1]
    d = (BARC_BEN.detect if kind == "ts" else BARC_BEN.iis.detect)(lines)
    assert d.claimed and not d.matched and not d.unsupported


def test_a_detect_only_template_is_never_a_hit(tmp_path):
    """只做辨識的範本即使 `detect` 交出 matched 也不算命中（也不退回 FCN：BARC FCN 文件在這裡本來會命中 FCN），
    `read`／`rules` 不會被呼叫。"""
    spec = Spec()
    lines = _lines(build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec, iis=False))
    issuer = replace(by_code("BARC"), templates=(BARC_BEN, BARC))
    assert detect(lines, (issuer,))[0] is BARC
    always = replace(BARC_BEN, detect=lambda lines: DetectionResult(True))
    got, result = detect(lines, (replace(issuer, templates=(always, BARC)),))
    assert got is None and result.reason_code == "template_unknown"
    with pytest.raises(RuntimeError):
        BARC_BEN.read([])
    with pytest.raises(RuntimeError):
        BARC_BEN.rules(None)
    with pytest.raises(RuntimeError):
        BARC_BEN.iis.read([])

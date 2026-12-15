"""「範本 → 合成器」目錄 `synth_catalog.SYNTHS` 對照上手註冊表（workflow #728）：註冊表的每個範本剛好有一筆合成器，
新增範本時少加一筆（或刪範本時留下一筆）都在這裡明確失敗，而不是讓靠目錄取合成文件的測試悄悄少測一個範本。
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from fcn_checker.issuers import REGISTRY, SG, SG_SNOWBALL
from harness import iis_path, read_samples
from synth_catalog import SYNTHS, build_pdf, catalog_gaps, synth_of, templates


def test_every_registry_template_has_exactly_one_synth():
    ids = [t.template_id for t in templates()]
    assert len(ids) == len(set(ids)), "註冊表的 template_id 重複"
    missing, extra = catalog_gaps(REGISTRY, SYNTHS)
    assert not missing, f"註冊表有、tests/checker/synth_catalog.py 的 SYNTHS 沒有合成器的範本：{sorted(missing)}"
    assert not extra, f"SYNTHS 有、註冊表沒有的範本：{sorted(extra)}"


def test_no_synth_is_listed_twice():
    """同一個合成器（模組＋規格）不能配給兩個範本：配錯時單一範本的上手也要有測試失敗
    （每個範本合成文件辨識回自己，另見 test_fields_builder.py）。"""
    seen: dict[tuple[str, str], list[str]] = {}
    for template_id, synth in SYNTHS.items():
        seen.setdefault(synth, []).append(template_id)
    twice = {s: ids for s, ids in seen.items() if len(ids) > 1}
    assert not twice, f"同一個合成器配給多個範本：{twice}"


def _without_sg_snowball():
    return tuple(replace(i, templates=tuple(t for t in i.templates if t is not SG_SNOWBALL)) for i in REGISTRY)


@pytest.mark.parametrize(
    ("registry", "catalog", "want"),
    [
        (
            REGISTRY,
            {k: v for k, v in SYNTHS.items() if k != SG_SNOWBALL.template_id},
            ({SG_SNOWBALL.template_id}, set()),
        ),
        (_without_sg_snowball(), SYNTHS, (set(), {SG_SNOWBALL.template_id})),
    ],
    ids=["catalog-missing", "registry-missing"],
)
def test_catalog_gaps_name_the_template(registry, catalog, want):
    """少一筆、多一筆時，上面的檢查列出的是那個範本（不是空集合對空集合）。"""
    assert catalog_gaps(registry, catalog) == want


def test_read_samples_detects_and_reads_each_document(tmp_path):
    """`harness.read_samples` 用合成文件：只取上手編號開頭的 PDF、依檔名排序，`_IIS` 結尾的當投資人須知；
    辨識到指定範本才讀出，指定別的範本時不讀出（sheet 是 None）。"""
    pdf = build_pdf(SG, tmp_path)
    iis = iis_path(pdf)
    assert iis.exists()
    (tmp_path / "other.pdf").write_bytes(pdf.read_bytes())
    code = synth_of(SG)[1].product_code
    prefix = code[:3]

    samples = read_samples(tmp_path, prefix, SG)
    assert [(d.path.name, d.iis, d.code) for d in samples] == [(iis.name, True, code), (pdf.name, False, code)]
    for d in samples:
        assert d.template is SG, d.result.message
        assert d.sheet is not None
        assert d.pages >= 1 and d.lines

    assert [d.sheet for d in read_samples(tmp_path, prefix, SG_SNOWBALL)] == [None, None]
    assert all(d.sheet is not None for d in read_samples(tmp_path, prefix))

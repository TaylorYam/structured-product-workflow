"""「範本 → 合成器」目錄 `synth_catalog.SYNTHS` 對照上手註冊表（workflow #728）：註冊表的每個範本剛好有一筆合成器，
新增範本時少加一筆（或刪範本時留下一筆）都在這裡明確失敗，而不是讓靠目錄取合成文件的測試悄悄少測一個範本。
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from fcn_checker.issuers import REGISTRY, SG_SNOWBALL
from synth_catalog import SYNTHS, catalog_gaps, templates


def test_every_registry_template_has_exactly_one_synth():
    ids = [t.template_id for t in templates()]
    assert len(ids) == len(set(ids)), "註冊表的 template_id 重複"
    missing, extra = catalog_gaps(REGISTRY, SYNTHS)
    assert not missing, f"註冊表有、tests/checker/synth_catalog.py 的 SYNTHS 沒有合成器的範本：{sorted(missing)}"
    assert not extra, f"SYNTHS 有、註冊表沒有的範本：{sorted(extra)}"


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

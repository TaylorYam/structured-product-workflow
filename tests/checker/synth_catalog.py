"""「範本 → 合成器」目錄（workflow #728）：上手註冊表的每個說明書範本由哪個合成器的哪個規格類別產生合成文件，
以 `template_id` 為鍵、只寫在這裡。

上手註冊表測試（每個商品家族的合成文件剛好命中自己的範本）、欄位累積器測試（每個範本都交出範本可無的欄位）等需要
「某範本的合成文件」的測試都從這裡取，不再各列一份、也不靠範本在註冊表裡的位置配對。新增範本時測試端只在這裡加一筆；
少加或多加，`test_synth_catalog.py` 會列出是哪個範本。只做辨識的範本（`Template.detect_only`）也要有，辨識測試用得到。
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from fcn_checker.issuers import REGISTRY, Issuer, Template

if TYPE_CHECKING:
    from reference_synth import ProductSpec

# template_id → （合成器模組, 規格類別名稱）；FCN 範本用各合成器的 `Spec`
SYNTHS: dict[str, tuple[str, str]] = {
    "barc-zh-pd": ("barc_synth", "Spec"),
    "barc-zh-stepdown-pd": ("barc_synth", "StepdownSpec"),
    "barc-zh-dacn-pd": ("barc_synth", "DacnSpec"),
    "barc-zh-ben-pd": ("barc_synth", "BenSpec"),
    "bbva-zh-pd": ("bbva_synth", "Spec"),
    "bnp-zh-pd": ("bnp_synth", "Spec"),
    "bnp-zh-sb-pd": ("bnp_synth", "SbSpec"),
    "bnp-zh-dacn-pd": ("bnp_synth", "DacnSpec"),
    "bnp-zh-stepdown-pd": ("bnp_synth", "StepdownSpec"),
    "ca-zh-pd": ("ca_synth", "Spec"),
    "ca-zh-sb-pd": ("ca_synth", "SbSpec"),
    "ca-zh-ben-pd": ("ca_synth", "BenSpec"),
    "ca-zh-stepdown-pd": ("ca_synth", "StepdownSpec"),
    "ca-zh-dacn-pd": ("ca_synth", "DacnSpec"),
    "ca-zh-snowball-pd": ("ca_synth", "SnowSpec"),
    "citi-zh-pd": ("citi_synth", "Spec"),
    "dbs-zh-pd": ("dbs_synth", "Spec"),
    "dbs-zh-dacn-pd": ("dbs_synth", "DacnSpec"),
    "gs-zh-pd": ("gs_synth", "Spec"),
    "gs-zh-dacn-pd": ("gs_synth", "DacnSpec"),
    "hsbc-zh-pd": ("hsbc_synth", "Spec"),
    "hsbc-zh-sb-pd": ("hsbc_synth", "SbSpec"),
    "hsbc-zh-ben-pd": ("hsbc_synth", "BenSpec"),
    "hsbc-zh-dacn-pd": ("hsbc_synth", "DacnSpec"),
    "jpm-zh-pd": ("jpm_synth", "Spec"),
    "jpm-zh-dacn-pd": ("jpm_synth", "DacnSpec"),
    "ms-zh-pd": ("ms_synth", "Spec"),
    "ms-zh-ben-pd": ("ms_ben_synth", "BenSpec"),
    "ms-zh-dacn-pd": ("ms_synth", "DacnSpec"),
    "natixis-zh-pd": ("natixis_synth", "Spec"),
    "natixis-zh-dacn-pd": ("natixis_synth", "DacnSpec"),
    "natixis-zh-stepdown-pd": ("natixis_synth", "StepdownSpec"),
    "nomura-zh-pd": ("nomura_synth", "Spec"),
    "nomura-zh-dacn-pd": ("nomura_synth", "DacnSpec"),
    "sg-zh-pd": ("sg_synth", "Spec"),
    "sg-zh-ben-pd": ("sg_synth", "BenSpec"),
    "sg-zh-snowball-pd": ("sg_synth", "SnowballSpec"),
    "sg-zh-dacn-pd": ("sg_synth", "DacnSpec"),
    "ubs-zh-pd": ("ubs_synth", "Spec"),
    "ubs-zh-dacn-pd": ("ubs_synth", "DacnSpec"),
    "ubs-zh-stepdown-pd": ("ubs_synth", "StepdownSpec"),
}


def templates(registry: Iterable[Issuer] = REGISTRY) -> list[Template]:
    """註冊表的全部說明書範本（依上手、上手內由專到泛的順序）。"""
    return [t for issuer in registry for t in issuer.templates]


def catalog_gaps(registry: Iterable[Issuer], catalog: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """（註冊表有、目錄沒有的 template_id，目錄有、註冊表沒有的 template_id）。"""
    ids = {t.template_id for t in templates(registry)}
    return ids - set(catalog), set(catalog) - ids


def synth_of(template: Template) -> tuple[ModuleType, ProductSpec]:
    """`template` 的合成器模組與預設規格（目錄沒有這個範本時丟 KeyError，見 `test_synth_catalog.py`）。"""
    module_name, spec_name = SYNTHS[template.template_id]
    module = importlib.import_module(module_name)
    return module, getattr(module, spec_name)()


def build_pdf(template: Template, folder: Path, **kw: Any) -> Path:
    """在 `folder` 寫 `template` 預設規格的合成說明書 `<商品代號>_TS.pdf`（`kw` 照傳合成器的 `build_pdf`，例：`iis=False`）。"""
    module, spec = synth_of(template)
    return module.build_pdf(folder / f"{spec.product_code}_TS.pdf", spec, **kw)

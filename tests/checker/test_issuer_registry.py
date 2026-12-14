"""上手註冊表的屬性（Issue #436）：上手底下掛範本，同一家之內由專到泛辨識。

- 同代號有多個範本時，每個商品家族的合成說明書與投資人須知在該上手剛好命中自己的範本（取代以前「FCN 母 parser 要拒絕
  家族文件」的測試：母 parser 不再寫反向條件）。
- 「上手 X 開放商品種類 Y」只在註冊表（`Template.products`）與 `config/issuer_prefixes.toml` 的 `[auto_check_products]` 宣告，
  兩邊雙向對照；支援範圍文件的開放表也對照設定檔（workflow #716）。可核對的商品家族範本另要有審查標準的
  `[issuer.<x>.product_names.<P>]`。
- 只做範本辨識的範本（`Template.detect_only`，例：Barclays BEN，workflow #645）：合成文件在這家上手停在它（不支援的範本版本），
  不在 `[auto_check_products]` 開放、也不需要名稱樣板。
- `with_calendar` 搬到上手後，對 CA Super Bull、CA BEN 是 no-op（它只在沒有 Non-Call 時補第一個觀察日）。
"""

from __future__ import annotations

import importlib
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import takewhile
from pathlib import Path

import fitz
import pytest

from fcn_checker.extraction import extract_lines
from fcn_checker.issuers import (
    CA_BEN,
    CA_SNOWBALL,
    CA_STEPDOWN,
    CA_SUPER_BULL,
    REGISTRY,
    SG_SNOWBALL,
    Issuer,
    Template,
    by_code,
    detect,
    detect_iis,
)
from fcn_checker.products import BEN, DACN, FCN, FCN_EXPRESS, SNOWBALL
from fcn_checker.variants import ALL_ISSUERS
from harness import CONFIG, iis_path

ROOT = Path(__file__).resolve().parents[2]

# 每家有多個範本的上手：（合成器模組, Spec 類別名稱, 應命中的範本 ID）；FCN 用各合成器的 `Spec`
FAMILY_SPECS = {
    "HSBC": [("hsbc_synth", "Spec"), ("hsbc_synth", "SbSpec"), ("hsbc_synth", "BenSpec"), ("hsbc_synth", "DacnSpec")],
    "MS": [("ms_synth", "Spec"), ("ms_ben_synth", "BenSpec"), ("ms_synth", "DacnSpec")],
    "BNP": [("bnp_synth", "Spec"), ("bnp_synth", "StepdownSpec"), ("bnp_synth", "SbSpec"), ("bnp_synth", "DacnSpec")],
    "SG": [("sg_synth", "Spec"), ("sg_synth", "SnowballSpec"), ("sg_synth", "BenSpec"), ("sg_synth", "DacnSpec")],
    "NOMURA": [("nomura_synth", "Spec"), ("nomura_synth", "DacnSpec")],
    "NATIXIS": [("natixis_synth", "Spec"), ("natixis_synth", "DacnSpec"), ("natixis_synth", "StepdownSpec")],
    "BARC": [
        ("barc_synth", "Spec"),
        ("barc_synth", "StepdownSpec"),
        ("barc_synth", "DacnSpec"),
        ("barc_synth", "BenSpec"),
    ],
    "CA": [
        ("ca_synth", "Spec"),
        ("ca_synth", "SbSpec"),
        ("ca_synth", "BenSpec"),
        ("ca_synth", "StepdownSpec"),
        ("ca_synth", "DacnSpec"),
        ("ca_synth", "SnowSpec"),
    ],
    "DBS": [("dbs_synth", "Spec"), ("dbs_synth", "DacnSpec")],
    "UBS": [("ubs_synth", "Spec"), ("ubs_synth", "StepdownSpec"), ("ubs_synth", "DacnSpec")],
    "GS": [("gs_synth", "Spec"), ("gs_synth", "DacnSpec")],
    "JPM": [("jpm_synth", "Spec"), ("jpm_synth", "DacnSpec")],
}


def _lines(path: Path):
    with fitz.open(path) as doc:
        return extract_lines(doc)


def test_every_issuer_with_several_templates_is_covered():
    several = {i.code for i in REGISTRY if len(i.templates) > 1}
    assert several == set(FAMILY_SPECS)
    for code, specs in FAMILY_SPECS.items():
        assert len(specs) == len(by_code(code).templates), code


def test_issuers_are_registered_once_and_fcn_template_comes_last():
    codes = [i.code for i in REGISTRY]
    assert len(codes) == len(set(codes))
    for issuer in REGISTRY:
        *families, general = issuer.templates
        assert FCN in general.products, issuer.code
        assert all(FCN not in t.products for t in families), issuer.code


@pytest.mark.parametrize("code", sorted(FAMILY_SPECS))
def test_each_family_document_hits_exactly_its_own_template(tmp_path, code):
    """同代號的每個商品家族：合成說明書與投資人須知在這家上手剛好命中自己的範本，在整個註冊表也只有這一個命中。
    沒有自己投資人須知範本的家族（`Template.iis` 是 None，例：CA FCN_Stepdown，workflow #546），投資人須知由同上手的 FCN 範本認。
    只做辨識的範本（`detect_only`）：這家上手與整個註冊表都停在它（不支援的範本版本），沒有命中。"""
    issuer = by_code(code)
    templates = list(reversed(issuer.templates))  # FAMILY_SPECS 依 FCN、家族的順序列
    for (module, spec_name), template in zip(FAMILY_SPECS[code], templates, strict=True):
        synth = importlib.import_module(module)
        spec = getattr(synth, spec_name)()
        folder = tmp_path / spec_name
        folder.mkdir()
        pdf = synth.build_pdf(folder / f"{spec.product_code}_TS.pdf", spec)
        for fn, path in ((detect, pdf), (detect_iis, iis_path(pdf))):
            lines = _lines(path)
            if template.detect_only:
                for registry in ((issuer,), REGISTRY):
                    got, result = fn(lines, registry)
                    assert got is None and result.reason_code == "template_unsupported", (code, path.name)
                own = (template.detect if fn is detect else template.iis.detect)(lines)
                assert own.unsupported and not own.matched, (code, path.name)
                continue
            want = template if fn is detect or template.iis is not None else issuer.templates[-1]
            got, result = fn(lines, (issuer,))
            assert got is want, (code, spec_name, path.name, result.message)
            whole, _ = fn(lines)
            assert whole is got, (code, spec_name, path.name)
            hits = [
                t.template_id
                for t in issuer.templates
                if (fn is detect or t.iis is not None) and (t.detect if fn is detect else t.iis.detect)(lines).matched
            ]
            assert hits[0] == want.template_id, (code, spec_name, path.name, hits)


def _toml(name: str) -> dict:
    return tomllib.loads((ROOT / "config" / name).read_text(encoding="utf-8"))


Pair = tuple[str, str]  # （上手代號, 商品種類）


def registry_vs_opened(registry: Sequence[Issuer], table: Mapping[str, Sequence[str]]) -> tuple[set[Pair], set[Pair]]:
    """「上手 X 開放商品種類 Y」的兩處宣告（workflow #716）：註冊表的範本（`Template.products`）與 `[auto_check_products]`
    原文 `table`（`"*"` 是註冊表的全部上手）。回傳（註冊表有可核對的範本、沒開放的組合，開放了、註冊表沒有可核對範本的組合）。

    - 兩個方向都用展開後的組合比：`"*"` 展開成註冊表的每家上手，所以寫 `"*"` 的商品每家都要有範本。
    - FCN_Express 例外：每個 FCN 範本都涵蓋，但只開放給設定檔列的上手——這是設定檔多帶的資訊，只檢查反向。
    - 只做辨識的範本（`Template.detect_only`）不算可核對：開放這種組合算「沒有範本」。"""
    declared = {(i.code, p) for i in registry for t in i.templates if not t.detect_only for p in t.products}
    codes = {i.code for i in registry}
    opened = {(c, p) for p, cs in table.items() for c in (codes if ALL_ISSUERS in cs else cs)}
    return {pair for pair in declared if pair[1] != FCN_EXPRESS} - opened, opened - declared


def test_registry_and_auto_check_products_declare_the_same_pairs():
    """註冊表與 `[auto_check_products]` 雙向一致：任一邊多一組或少一組，錯訊列出是哪幾組（workflow #716）。"""
    not_opened, no_template = registry_vs_opened(REGISTRY, _toml("issuer_prefixes.toml")["auto_check_products"])

    assert not not_opened, f"註冊表有範本、[auto_check_products] 沒開放：{sorted(not_opened)}"
    assert not no_template, (
        f"[auto_check_products] 開放、註冊表沒有可核對的範本（只做辨識的不算）：{sorted(no_template)}"
    )


def _without(template: Template) -> tuple[Issuer, ...]:
    return tuple(replace(i, templates=tuple(t for t in i.templates if t is not template)) for i in REGISTRY)


def _edited(product: str, codes: list[str]) -> dict[str, list[str]]:
    return {**_toml("issuer_prefixes.toml")["auto_check_products"], product: codes}


def _lacking(product: str) -> set[Pair]:
    """註冊表沒有 `product` 可核對範本的上手（`"*"` 開放時反向該列出的組合）。"""
    return {
        (i.code, product) for i in REGISTRY if not any(product in t.products and not t.detect_only for t in i.templates)
    }


@pytest.mark.parametrize(
    ("registry", "table", "want"),
    [
        (REGISTRY, _edited(SNOWBALL, ["CA"]), ({("SG", SNOWBALL)}, set())),  # 設定檔少一組
        (_without(SG_SNOWBALL), None, (set(), {("SG", SNOWBALL)})),  # 註冊表少一組
        (REGISTRY, _edited(BEN, ["CA", "GS", "HSBC", "MS", "SG"]), (set(), {("GS", BEN)})),  # 設定檔多一組
        (REGISTRY, _edited(BEN, ["BARC", "CA", "HSBC", "MS", "SG"]), (set(), {("BARC", BEN)})),  # 只做辨識的不算
        (REGISTRY, _edited(FCN, ["BARC"]), ({(i.code, FCN) for i in REGISTRY if i.code != "BARC"}, set())),
        (REGISTRY, _edited(FCN_EXPRESS, ["BARC"]), (set(), set())),  # FCN_Express 只開放部分上手是設定檔的資訊
        (REGISTRY, _edited(DACN, [ALL_ISSUERS]), (set(), _lacking(DACN))),  # "*" 開出沒有範本的上手
        (REGISTRY, _edited("Range Accrual", [ALL_ISSUERS]), (set(), _lacking("Range Accrual"))),  # 沒有任何範本
    ],
    ids=[
        "toml-missing",
        "registry-missing",
        "toml-extra",
        "detect-only",
        "fcn-not-everywhere",
        "express-subset",
        "star-extra",
        "star-unknown-product",
    ],
)
def test_registry_comparison_names_the_pairs_that_differ(registry, table, want):
    table = table or _toml("issuer_prefixes.toml")["auto_check_products"]
    assert registry_vs_opened(registry, table) == want


def test_star_cases_are_not_empty():
    """上面 `"*"` 的兩個案例真的有該列出的組合（註冊表有上手沒有 DACN 範本），不是空集合對空集合。"""
    assert _lacking(DACN) and len(_lacking("Range Accrual")) == len(REGISTRY)


def test_family_templates_have_product_name_templates():
    """每個可核對的商品家族範本，審查標準都有該上手該商品的名稱樣板；只做辨識的範本（`detect_only`）不需要。"""
    names = _toml("review_standard.toml")["issuer"]
    for issuer in REGISTRY:
        for template in issuer.templates:
            if template.detect_only:
                continue
            for product in template.products - {FCN, FCN_EXPRESS}:
                assert product in names[issuer.code.lower()].get("product_names", {}), (issuer.code, product)


ALL_SHOWN = "全部"  # 支援範圍表上代表所有上手


def _support_matrix_table() -> dict[str, frozenset[str]]:
    """`docs/checker/support-matrix.md`「開放自動核對的商品種類」表：商品種類 → 上手代號（括號裡的 Issue 編號不看）。"""
    text = (ROOT / "docs" / "checker" / "support-matrix.md").read_text(encoding="utf-8")
    section = text.split("\n## 開放自動核對的商品種類\n", 1)[1].split("\n## ", 1)[0]
    lines = section.splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith("|"))
    table = list(takewhile(lambda line: line.startswith("|"), lines[start:]))  # 標題後的第一張表
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in table if not line.startswith("|-")]
    header, *body = rows
    assert header == ["商品種類", "開放的上手"], header
    out: dict[str, frozenset[str]] = {}
    for product, issuers in body:
        assert product not in out, f"支援範圍表 {product} 寫了兩列"
        out[product] = frozenset(c.strip() for c in re.sub(r"（[^）]*）", "", issuers).split("、"))
    return out


def test_support_matrix_table_matches_auto_check_products():
    """支援範圍文件的開放表照抄 `[auto_check_products]`（`"*"` 寫「全部」）：多一組、少一組或多一種商品都失敗（workflow #716）。"""
    table = _toml("issuer_prefixes.toml")["auto_check_products"]
    want = {p: frozenset({ALL_SHOWN} if ALL_ISSUERS in cs else cs) for p, cs in table.items()}
    shown = _support_matrix_table()

    differ = {p: (sorted(shown.get(p, ())), sorted(want.get(p, ()))) for p in shown.keys() | want.keys()}
    differ = {p: pair for p, pair in differ.items() if pair[0] != pair[1]}
    assert not differ, (
        f"docs/checker/support-matrix.md 和 [auto_check_products] 不一致（商品：（文件, 設定檔））：{differ}"
    )


@pytest.mark.parametrize(
    ("spec_name", "template"),
    [("SbSpec", CA_SUPER_BULL), ("BenSpec", CA_BEN), ("StepdownSpec", CA_STEPDOWN), ("SnowSpec", CA_SNOWBALL)],
)
def test_ca_calendar_step_leaves_super_bull_and_ben_unchanged(tmp_path, spec_name, template):
    """CA 的 `with_calendar` 掛在上手、套在每個範本的讀出結果上：Super Bull、BEN、Stepdown、Snowball 的 Non-Call ≥ 1，原樣交回。"""
    ca_synth = importlib.import_module("ca_synth")
    spec = getattr(ca_synth, spec_name)()
    pdf = ca_synth.build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    ts = template.read(_lines(pdf))
    assert by_code("CA").with_calendar(ts, CONFIG.exchange_calendar) is ts


@pytest.mark.real_samples
@pytest.mark.parametrize("family", ["super-bull", "ben"])
def test_ca_calendar_step_leaves_real_super_bull_and_ben_unchanged(family):
    """本機 CA Super Bull、BEN 真實樣本（CI 略過）：辨識到的說明書讀出結果經上手的 `with_calendar` 後原樣交回。"""
    from real_data import BEN, SUPER_BULL

    folder = SUPER_BULL if family == "super-bull" else BEN
    paths = sorted(folder.glob("086*_TS.pdf"))
    if not paths:
        pytest.skip(f"沒有 CA {family} 真實樣本")
    seen = 0
    for path in paths:
        lines = _lines(path)
        template, _ = detect(lines)
        if template not in (CA_SUPER_BULL, CA_BEN):
            continue
        ts = template.read(lines)
        assert by_code("CA").with_calendar(ts, CONFIG.exchange_calendar) is ts
        seen += 1
    assert seen > 0


# 各家族範本的標記（以前 FCN parser 的反向條件）：FCN 合成文件哪一種、標記寫法。Nomura 投資人須知的標記就是家族條件本身
# （有標記就命中或版本不支援），不會有「有標記、不符家族範本」的文件，不列
CLAIM_MARKS = [
    ("NOMURA", "nomura_synth", "pd", "實際日數："),
    ("SG", "sg_synth", "pd", "n(i)(i="),
    ("SG", "sg_synth", "iis", "[n(i)/N(i)]"),
    ("SG", "sg_synth", "pd", "門檻價："),
    ("SG", "sg_synth", "iis", "紅利="),
    ("SG", "sg_synth", "pd", "自動提前出場配息率"),
    ("SG", "sg_synth", "iis", "自動提前出場配息率"),
    ("NATIXIS", "natixis_synth", "pd", "配息界限價格"),
    ("NATIXIS", "natixis_synth", "iis", "「變動配息金額」"),
    ("DBS", "dbs_synth", "pd", "其區間下限價格"),
    ("DBS", "dbs_synth", "iis", "其區間下限價格"),
    ("BARC", "barc_synth", "pd", "配息門檻"),
    ("BARC", "barc_synth", "iis", "配息門檻"),
    ("BNP", "bnp_synth", "pd", "定界價格"),
    ("BNP", "bnp_synth", "iis", "定界價格"),
    ("UBS", "ubs_synth", "pd", "區間下限價"),
    ("UBS", "ubs_synth", "iis", "區間累計配息"),
    ("MS", "ms_synth", "pd", "區間累積配息"),
    ("MS", "ms_synth", "iis", "區間累積配息"),
    ("JPM", "jpm_synth", "pd", "x N1/N2"),
    ("JPM", "jpm_synth", "iis", "x N1/N2"),
    ("HSBC", "hsbc_synth", "pd", "高於或等於區間下限價"),
    ("HSBC", "hsbc_synth", "iis", "自動提前到期區間累計配息股權連結"),
]


@pytest.mark.parametrize(("code", "module", "kind", "mark"), CLAIM_MARKS)
def test_family_mark_keeps_the_document_from_falling_back_to_fcn(tmp_path, code, module, kind, mark):
    """FCN 文件加上家族標記、但不符家族範本：FCN 範本本身仍命中（母 parser 不寫反向條件），但同一家停在家族範本
    （`claimed`），整個註冊表沒有命中、範本未知——和 #436 以前 FCN parser 自己排除的結果相同。"""
    synth = importlib.import_module(module)
    spec = synth.Spec()
    pdf = synth.build_pdf(tmp_path / f"{spec.product_code}_TS.pdf", spec)
    lines = _lines(pdf if kind == "pd" else iis_path(pdf))
    issuer = by_code(code)
    *families, general = issuer.templates
    if kind == "iis":  # 沒有自己投資人須知範本的家族（例：UBS FCN_Stepdown）不參與投資人須知辨識
        families = [t for t in families if t.iis is not None]
    detector = (lambda t: t.detect) if kind == "pd" else (lambda t: t.iis.detect)
    find = detect if kind == "pd" else detect_iis
    assert detector(general)(lines).matched
    # 把標記加在某一行後面，找到「落在家族條件看的段落、FCN 仍命中」的那一行
    for i, line in enumerate(lines):
        marked = [*lines[:i], replace(line, text=line.text + mark), *lines[i + 1 :]]
        family = [detector(t)(marked) for t in families]
        if any(d.claimed for d in family) and detector(general)(marked).matched:
            break
    else:
        pytest.fail(f"{code} {kind}：找不到能放標記的行")
    assert not any(d.matched or d.unsupported for d in family)
    got, result = find(marked)
    assert got is None and result.reason_code == "template_unknown", result.message

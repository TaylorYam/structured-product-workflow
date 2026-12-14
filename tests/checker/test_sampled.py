"""沒有樣本的型態轉人工（`kit.Sampled`，workflow #725）：每個 aspect 的直接測試、錯訊組法，以及每個規則 module 只宣告一次的守護。

各上手的未取樣案例（經 PDF）在各自的 test_check_*.py；這裡只用合成的讀出結果直接打 `kit`。
"""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcn_checker import rules
from fcn_checker.rules import kit
from fcn_checker.schema import FieldStatus, ParsedField
from harness import PASS, REVIEW
from rule_fixtures import issuer_context, term_sheet


def ctx_of(**fields):
    return issuer_context(term_sheet(**fields))


def na(name: str, value=None) -> ParsedField:
    return ParsedField(name, FieldStatus.NOT_APPLICABLE, value=value)


# ---------------------------------------------------------------- 每個 aspect 一個直接測試


@pytest.mark.parametrize(
    "fields,memory_only,expected",
    [
        ({"ko_wording": "D", "ko_memory": True}, True, []),
        ({"ko_wording": "P", "ko_memory": True}, True, ["KO 每期觀察"]),
        ({"ko_wording": "none", "ko_memory": False}, True, ["無自動提前出場"]),  # 無自動提前出場時不看記憶式
        ({"ko_wording": "D", "ko_memory": False}, True, ["非記憶式"]),
        ({"ko_wording": "D", "ko_memory": False}, False, []),
        ({"ko_memory": False}, True, ["非記憶式"]),  # KO 寫法讀不到只報記憶式
        ({}, True, []),
    ],
)
def test_ko(fields, memory_only, expected):
    assert kit.ko(memory_only=memory_only)(ctx_of(**fields)) == expected


def test_ko_reads_the_given_field_through_kind():
    aspect = kit.ko("ko_observation", lambda v: v["type"])
    assert aspect(ctx_of(ko_observation={"type": "P"}, ko_memory=True)) == ["KO 每期觀察"]


@pytest.mark.parametrize("uls,expected", [(["A"], ["單一標的"]), (["A", "B"], []), (None, [])])
def test_baskets(uls, expected):
    assert kit.baskets(ctx_of(**({"underlyings": uls} if uls else {}))) == expected


@pytest.mark.parametrize(
    "uls,say,expected",
    [
        (["A", "B"], "有 {} 檔標的", []),
        (["A", "B", "C"], "有 {} 檔標的", ["有 3 檔標的"]),
        (["A"], "{} 檔標的", ["1 檔標的"]),
        (None, "有 {} 檔標的", []),
    ],
)
def test_underlyings(uls, say, expected):
    assert kit.underlyings(range(2, 3), say=say)(ctx_of(**({"underlyings": uls} if uls else {}))) == expected


@pytest.mark.parametrize(
    "ki,expected",
    [
        ("AM", []),
        ("D", ["KI 每日觀察"]),
        (na("ki_type", "none"), []),
        (na("ki_type", "M"), ["KI 每月觀察（Monthly KI）"]),
    ],
)
def test_ki(ki, expected):
    assert kit.ki(("none", "AM"))(ctx_of(ki_type=ki)) == expected


@pytest.mark.parametrize("ki,expected", [("P", ["每期觀察 KI 維持人工處理（#386）"]), ("AM", []), (None, [])])
def test_monthly_ki(ki, expected):
    assert kit.monthly_ki(ctx_of(**({"ki_type": ki} if ki else {}))) == expected


@pytest.mark.parametrize(
    "fields,kwargs,expected",
    [
        ({"currency_zh": "美元"}, {}, []),
        ({"currency_zh": "日圓"}, {}, ["日圓計價"]),
        ({"currency_zh": "日圓"}, {"say": "計價幣別是{}"}, ["計價幣別是日圓"]),
        ({"currency_zh": "美 元"}, {}, ["美 元計價"]),
        ({"currency_zh": "美 元"}, {"squashed": True}, []),  # SG：先去掉空白再換 ISO
        ({}, {}, []),
        (
            {"currency_zh": "美元", "underlying_prices": [SimpleNamespace(currency="日圓")]},
            {"quanto": True},
            ["Quanto（標的報價幣別和計價幣別不同）"],
        ),
        ({"currency_zh": "美元", "underlying_prices": [SimpleNamespace(currency="美元")]}, {"quanto": True}, []),
    ],
)
def test_currency(fields, kwargs, expected):
    assert kit.currency(("USD",), **kwargs)(ctx_of(**fields)) == expected


@pytest.mark.parametrize("tenor,expected", [(12, []), (6, ["天期 6 個月"]), (None, [])])
def test_tenor(tenor, expected):
    assert kit.tenor({12})(ctx_of(**({"tenor_months": tenor} if tenor else {}))) == expected


@pytest.mark.parametrize(
    "fields,field,expected",
    [
        ({"guaranteed_periods": 1}, "guaranteed_periods", []),
        ({"guaranteed_periods": 2}, "guaranteed_periods", ["保證 2 期"]),
        ({"coupon_guaranteed_periods": 3}, "coupon_guaranteed_periods", ["保證 3 期"]),
        ({"guaranteed_periods": 3}, "coupon_guaranteed_periods", []),  # 只看指定的欄位
    ],
)
def test_guaranteed(fields, field, expected):
    assert kit.guaranteed((1,), field=field)(ctx_of(**fields)) == expected


@pytest.mark.parametrize(
    "k,say,expected",
    [
        (1, "Non-Call {}", []),
        (2, "Non-Call {}", ["Non-Call 2"]),
        (3, "第 {} 期", ["第 3 期"]),
        (None, "Non-Call {}", []),
    ],
)
def test_non_call(k, say, expected):
    assert kit.non_call((1,), say=say)(ctx_of(**({"first_callable_period": k} if k else {}))) == expected


# ---------------------------------------------------------------- 錯訊組法


def only(text):
    return lambda ctx: [text]


def nothing(ctx):
    return []


def test_pending_wording_joins_unsampled_then_manual():
    sampled = kit.Sampled(
        item="DACN 型態",
        checks=(only("日圓計價"), only("單一標的")),
        manual=(only("每期觀察 KI 維持人工處理（#386）"),),
        summary="X 樣本只有美元",
    )
    r = kit.template_variant(ctx_of(), sampled)
    assert (r.rule_id, r.field, r.item.name, r.status, r.reason_code) == (
        "doc.template_variant",
        "template_variant",
        "DACN 型態",
        REVIEW,
        kit.UNVERIFIED,
    )
    assert r.message == "日圓計價、單一標的待樣本驗證（X 樣本只有美元）；每期觀察 KI 維持人工處理（#386），請人工核對"


def test_manual_only_has_no_pending_part():
    sampled = kit.Sampled(
        item="DACN 型態", checks=(nothing,), manual=(only("每期觀察 KI 維持人工處理（#386）"),), summary="X"
    )
    assert kit.template_variant(ctx_of(), sampled).message == "每期觀察 KI 維持人工處理（#386），請人工核對"


def test_no_sample_wording():
    sampled = kit.Sampled(item="BEN 型態", checks=(only("有 3 檔標的"), only("計價幣別是日圓")), wording=kit.NO_SAMPLE)
    r = kit.template_variant(ctx_of(), sampled)
    assert r.message == "有 3 檔標的；計價幣別是日圓：沒有樣本，待樣本驗證，請人工核對"


def test_manual_first_wording():
    wording = kit.Wording("、", "：沒有樣本，待樣本驗證", "；請人工核對", manual_first=True)
    sampled = kit.Sampled(
        item="BEN 型態",
        checks=(only("計價幣別是日圓"), only("有 3 檔標的")),
        manual=(only("匯率行不符"),),
        wording=wording,
    )
    r = kit.template_variant(ctx_of(), sampled)
    assert r.message == "匯率行不符；計價幣別是日圓、有 3 檔標的：沒有樣本，待樣本驗證；請人工核對"


@pytest.mark.parametrize(
    "passed,message", [("", ""), ("單一標的", "單一標的"), (lambda ctx: ctx.ts.f("ben_kind").value, "maxi")]
)
def test_passing_message(passed, message):
    sampled = kit.Sampled(item="BEN 型態", checks=(nothing,), passed=passed, wording=kit.NO_SAMPLE)
    r = kit.template_variant(ctx_of(ben_kind="maxi"), sampled)
    assert (r.status, r.reason_code, r.message) == (PASS, "", message)


def test_unreadable_needed_field_is_reviewed_before_any_aspect():
    def boom(ctx):
        raise AssertionError("依賴欄位讀不到時不看型態")

    sampled = kit.Sampled(item="BEN 型態", needs=("underlyings", "currency_zh"), checks=(boom,), wording=kit.NO_SAMPLE)
    r = kit.template_variant(ctx_of(underlyings=["A", "B"]), sampled)
    assert (r.status, r.reason_code) == (REVIEW, "document_missing")
    assert r.item.name == "BEN 型態"


def test_entry_is_the_not_covered_item():
    assert kit.Sampled(item="X", not_covered="說明").entry == {
        "rule_id": "doc.template_variants",
        "description": "說明",
    }


# ---------------------------------------------------------------- 守護：每個規則 module 只宣告一次

RULES_DIR = Path(rules.__file__).parent
MODULES = [importlib.import_module(f"fcn_checker.rules.{m.name}") for m in pkgutil.iter_modules([str(RULES_DIR)])]
DECLARING = [m for m in MODULES if isinstance(getattr(m, "SAMPLED", None), kit.Sampled)]


def test_unverified_reason_is_written_only_in_kit():
    hits = [
        p.name
        for p in RULES_DIR.glob("*.py")
        if re.search(r"""["']template_variant_unverified["']""", p.read_text(encoding="utf-8"))
    ]
    assert hits == ["kit.py"]


def test_bespoke_scope_checks_are_gone():
    """手寫的 `scope()` 只剩 MS BEN（另有型態一致與 lookback 一致兩項）；`dacn.Sampled` 已搬進 kit。"""
    assert [m.__name__ for m in MODULES if hasattr(m, "scope")] == ["fcn_checker.rules.ms_ben"]
    assert not hasattr(importlib.import_module("fcn_checker.rules.dacn"), "Sampled")


def test_every_dacn_ben_super_bull_and_snowball_module_declares_once():
    names = {m.__name__.rsplit(".", 1)[1] for m in DECLARING}
    family = re.compile(r"_(dacn|ben|super_bull|snowball)$")
    assert names == {n for n in (m.__name__.rsplit(".", 1)[1] for m in MODULES) if family.search(n)}
    assert len(names) == 21


@pytest.mark.parametrize("module", DECLARING, ids=lambda m: m.__name__.rsplit(".", 1)[1])
def test_declaration_gives_the_only_template_variants_item(module):
    entries = [x for x in module.NOT_COVERED if x["rule_id"] == "doc.template_variants"]
    assert entries == [module.SAMPLED.entry]
    assert module.SAMPLED.not_covered

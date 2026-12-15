"""測試切點：說明書封面條列（項目標籤 → 內容）的共用讀法（`parsers/common.py`，Issue #729 收攏前 Citi、SG、JPM、BNP、MS、
Nomura 各一份），以及 `Document.article_lines`。手刻幾行文字，不讀 PDF；標籤與值都是假的。"""

from __future__ import annotations

import datetime as dt
import re

import pytest

from fcn_checker.parsers import jpm
from fcn_checker.parsers.common import (
    CoverTable,
    cover_before_address,
    cover_item,
    cover_value,
    date_field,
    labelled,
    numbered_item,
)
from fcn_checker.parsers.layout import Document, LayoutSpec
from fcn_checker.schema import FieldStatus, Line, ParsedField

LABELS = ("商品中文名稱", "計價幣別", "受託機構之名稱、電話及地址")


def line(y: float, text: str, x: float = 300.0) -> Line:
    return Line(1, x, y, x + 200, y + 10, text)


def left(y: float, text: str) -> Line:
    return line(y, text, x=50.0)


def texts(lines) -> list[str]:
    return [ln.text for ln in lines]


# ---------------------------------------------------------------- 兩欄表


def test_two_column_table_groups_right_column_lines_under_the_left_label():
    table = CoverTable(LABELS, 200.0, "警語")
    cover = [
        left(10, "封面標題"),
        left(20, "商品中文名稱："),
        line(20, "測試銀行發行之"),
        line(30, "假商品"),
        left(40, "計價幣別"),
        line(40, "美元"),
        left(50, "警語：本商品…"),
        line(60, "警語之後不算"),
    ]

    items = table.items(cover)

    assert {k: texts(v) for k, v in items.items()} == {
        "商品中文名稱": ["測試銀行發行之", "假商品"],
        "計價幣別": ["美元"],
    }


def test_two_column_table_drops_bullets_and_bullet_only_lines():
    table = CoverTable(LABELS, 200.0, "警語", bullets="‧•")
    cover = [left(10, "計價幣別："), line(10, "‧"), line(20, "‧ 美元"), line(30, "• 歐元")]

    assert texts(table.items(cover)["計價幣別"]) == ["美元", "歐元"]


def test_two_column_table_without_colon_or_with_blank_values():
    strict = CoverTable(LABELS, 200.0, "警語", colon=False)
    loose = CoverTable(LABELS, 200.0, "警語", colon=False, blank_values=True)
    cover = [left(10, "計價幣別："), line(10, "日圓"), left(20, "計價幣別"), line(20, "美元"), line(30, " ")]

    assert texts(strict.items(cover)["計價幣別"]) == ["美元"], "標籤帶冒號時不認"
    assert texts(loose.items(cover)["計價幣別"]) == ["美元", " "], "右欄空行也算值行"


# ---------------------------------------------------------------- 某項的值


def test_cover_item_joins_lines_or_reports_missing():
    items = {"商品中文名稱": [line(10, "測試銀行發行之"), line(20, "假商品")], "計價幣別": []}

    name = cover_item(items, "商品中文名稱", "name_zh")
    assert (name.status, name.value, len(name.evidence)) == (FieldStatus.PRESENT, "測試銀行發行之假商品", 2)
    for label in ("計價幣別", "商品種類"):
        pf = cover_item(items, label, "x")
        assert (pf.status, pf.note) == (FieldStatus.MISSING, f"找不到封面「{label}」")


def test_cover_item_pattern_takes_group_one_or_reports_unknown_format():
    items = {"商品中文名稱": [line(10, "假商品 （下稱「本商品」）")], "計價幣別": [line(10, "美 元")]}

    named = cover_item(items, "商品中文名稱", "name_zh", r"(.+?)\s*（下稱「本商品」）")
    plain = cover_item(items, "計價幣別", "currency_zh", r"(美元)")
    squashed = cover_item(items, "計價幣別", "currency_zh", r"(美元)", squashed=True)
    noted = cover_item(items, "計價幣別", "currency_zh", r"(美元)", invalid_note="自訂說明")

    assert (named.status, named.value) == (FieldStatus.PRESENT, "假商品")
    assert (plain.status, plain.note) == (FieldStatus.INVALID, "封面「計價幣別」的值格式未知")
    assert [e.text for e in plain.evidence] == ["美 元"]
    assert (squashed.status, squashed.value) == (FieldStatus.PRESENT, "美元")
    assert noted.note == "自訂說明"


def test_cover_value_group_and_given_text():
    lns = [line(10, "原文")]

    pf = cover_value("x", "封面「代號」", lns, "甲 / 乙", r"(.+?)\s*/\s*(.+)", group=2)

    assert (pf.status, pf.value, [e.text for e in pf.evidence]) == (FieldStatus.PRESENT, "乙", ["原文"])
    assert cover_value("x", "封面「代號」", None).note == "找不到封面「代號」"
    assert cover_value("x", "封面「代號」", [], "").status == FieldStatus.PRESENT, "有這一項、只是沒有行：照樣交出"


def test_before_address_keeps_lines_up_to_address_or_phone():
    label = "受託機構之名稱、電話及地址"
    items = {label: [line(10, "測試證券股份有限公司"), line(20, "（下稱「受託機構」）"), line(30, "地址：某路1號")]}

    whole = cover_before_address(items, label, "distributor_name_cover")
    name = cover_before_address(items, label, "distributor_name_cover", r"(.+?)（下稱.*", squashed=True)
    bad = cover_before_address(items, label, "distributor_name_cover", r"(\d+)")

    assert (whole.value, len(whole.evidence)) == ("測試證券股份有限公司（下稱「受託機構」）", 2)
    assert name.value == "測試證券股份有限公司"
    assert (bad.status, bad.note, len(bad.evidence)) == (FieldStatus.INVALID, f"封面「{label}」的值格式未知", 2)
    assert cover_before_address({}, label, "x").note == f"找不到封面「{label}」"


def test_jpm_name_drops_the_trailing_product_alias_like_before():
    """JPM 以前用「結尾的 (下稱「本商品」) 去掉」判斷；改成整段比對後結果相同（含只剩別名、重複別名）。"""
    old_tail = re.compile(r"\s*[(（]下稱「本商品」[)）]\s*$")
    for text in (
        "假商品(下稱「本商品」)",
        "假商品 （下稱「本商品」）",
        "（下稱「本商品」）",
        "甲(下稱「本商品」)(下稱「本商品」)",
    ):
        pf = cover_item({"商品中文名稱": [line(10, text)]}, "商品中文名稱", "name_zh", jpm.NAME_ZH)
        assert (pf.status, pf.value) == (FieldStatus.PRESENT, old_tail.sub("", text.strip())), text
    pf = cover_item({"商品中文名稱": [line(10, "假商品")]}, "商品中文名稱", "name_zh", jpm.NAME_ZH)
    assert pf.status == FieldStatus.INVALID


# ---------------------------------------------------------------- 編號條列


class Item:
    def __init__(self, label: str, value: str, lines: tuple[Line, ...]):
        self.label, self.value, self.lines = label, value, lines


def test_numbered_item_requires_the_expected_label():
    items = {3: Item("商品種類", "結構型 商品", (line(10, "3. 商品種類：結構型 商品"),))}

    assert numbered_item(items, 3, "product_type", "商品種類").value == "結構型 商品"
    assert numbered_item(items, 3, "product_type", "商品 種類").value == "結構型 商品", "標籤去空白比對"
    assert numbered_item(items, 3, "x", "計價幣別").note == "找不到封面第 3 項「計價幣別」"
    assert numbered_item(items, 4, "x", "商品種類").note == "找不到封面第 4 項「商品種類」"
    assert numbered_item(items, 3, "x", "商品種類", r"(結構型商品)", squashed=True).value == "結構型商品"
    assert numbered_item(items, 3, "x", "商品種類", r"(結構型商品)").note == "封面第 3 項「商品種類」的值格式未知"


# ---------------------------------------------------------------- 「標籤：值」行


def test_labelled_strips_bullets_and_subitem_numbers():
    lns = [line(10, "‧ 地址：某路1號"), line(20, "(1) 事 業 名 稱 ： 測試公司"), line(30, "電話：123")]

    assert labelled("a", lns, "地址：", bullets="‧").value == "某路1號"
    assert labelled("a", lns, "地址：").status == FieldStatus.MISSING, "沒宣告的項目符號不去掉"
    assert labelled("n", lns, "事業名稱：").value == "測試公司"
    assert labelled("x", lns, "負責人姓名：").note == "找不到「負責人姓名：」"


def test_labelled_strip_and_ambiguity():
    lns = [line(10, "營業所在地：某路1號(營業活動所在地)"), line(20, "營業所在地：某路2號")]
    place = re.compile(r"\s*[(（]營業活動所在地[)）]\s*$")

    assert labelled("a", lns[:1], "營業所在地：", strip=place).value == "某路1號"
    assert labelled("a", lns, "營業所在地：").status == FieldStatus.AMBIGUOUS


# ---------------------------------------------------------------- 日期


@pytest.mark.parametrize(
    ("value", "squashed", "status", "expected"),
    [
        ("2025年1月2日／文號123", False, FieldStatus.PRESENT, dt.date(2025, 1, 2)),
        ("文號123", False, FieldStatus.INVALID, None),
        ("20 25年1月2日", False, FieldStatus.INVALID, None),
        ("20 25年1月2日", True, FieldStatus.PRESENT, dt.date(2025, 1, 2)),
    ],
)
def test_date_field(value, squashed, status, expected):
    src = ParsedField.present("approval", value, [line(10, value)])

    pf = date_field("approval_date", src, "審查通過日期", squashed=squashed)

    assert (pf.name, pf.status, pf.value) == ("approval_date", status, expected)
    assert len(pf.evidence) == 1
    if status == FieldStatus.INVALID:
        assert pf.note == "審查通過日期不是日期"


def test_date_field_keeps_a_missing_source():
    pf = date_field("approval_date", ParsedField.missing("approval", "找不到封面「日期」"), "審查通過日期")

    assert (pf.status, pf.note) == (FieldStatus.MISSING, "找不到封面「日期」")


# ---------------------------------------------------------------- 條的文字行


def test_article_lines_matches_the_article_span():
    spec = LayoutSpec(
        r"{zh}、{name}", re.compile(r"^(\d{1,2})\.(?!\d)"), 45, re.compile(r"^[(（](\d{1,2})[)）]\s*(.*)$"), 65
    )
    lines = [
        left(10, "封面"),
        left(20, "一、商品基本資料"),
        line(30, "1.", x=20),
        line(30, "商品名稱：假商品"),
        line(40, "2.", x=20),
        line(40, "幣別：美元"),
        left(50, "二、相關機構事業概況"),
        line(60, "1.", x=20),
        line(60, "發行機構"),
    ]
    doc = Document(lines, spec)

    assert texts(doc.article_lines(1)) == ["1.", "商品名稱：假商品"]
    assert texts(doc.article_lines(2)) == ["2.", "幣別：美元"]
    assert texts(doc.article_lines(1, chapter=2)) == ["1.", "發行機構"]
    assert doc.article_lines(3) == [] and doc.article_lines(1, chapter=5) == []
    assert doc.article_lines(2) == doc.span_lines(doc.articles(1).get(2))

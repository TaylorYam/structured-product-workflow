"""HSBC Super Bull 中文產品說明書（docs/checker/templates/hsbc-zh-super-bull.md）：版面、封面、標的表與第二章以後同 HSBC FCN
（parsers/hsbc.py），先照 FCN 讀出，再改讀 Super Bull 不同的條目（第 11 條沒有配息、四欄提前贖回表、無 KI 與到期公式；
第 12 條 (1) 價格表欄序；第 16、17 條沒有配息；第 18 條假設與情境一～三）。

支援舊版（自動提前贖回）、新版（自動提前到期，workflow #606）與過渡版（名稱與用字是自動提前到期、條文結構同舊版，#640）
三種寫法，字樣與表格寫法集中在 `Version`（`OLD`、`NEW`、`TRANSITION`）；中文名稱決定是哪一族（自動提前贖回：舊版；自動提前
到期：新版或過渡版），同一族裡條文特徵全部成立的那一版才支援。認得出是 HSBC Super Bull、但特徵不齊或混用時辨識交出「不支援的
範本版本」（範本規格 §1、§8、§11、§12）。
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from .. import standard_fields
from ..schema import DetectionResult, Evidence, FieldStatus, Line, ParsedField
from ..standard_fields import Money, ScenarioParam, ScenarioPrice
from . import hsbc, money, price_table
from .common import Hit, Mention, dec, derived, exactly_one, one
from .delivery import Pnl, RemainderCalc, SharesCalc, ValueCalc, pnl
from .layout import Document, TextIndex
from .super_bull import Wording, fill_schedule

TEMPLATE_ID = "hsbc-zh-sb-pd"
PARSER_VERSION = "3"  # 2：新版（自動提前到期，workflow #606）；3：過渡版、舊版寫法差異與單一標的（#640）
OLD_VERSION = "HSBC Super Bull 說明書的寫法和舊版、新版、過渡版都不同"
ISSUER_ZH = "香港上海滙豐銀行"
NAME_EN_MARK = "SuperBullNotes"  # 去空白
MUL = "[×xX]"
PCT = r"(\d+(?:\.\d+)?)%"
CCY = money.CURRENCY
N = r"([\d,]+(?:\.\d+)?)"
SN = r"(-?[\d,]+(?:\.\d+)?)"
ZH_DATE = r"(\d{4}年\d{1,2}月\d{1,2}日)"
OLD_DATE = r"(\d{4}/\d{1,2}/\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日)"
STRIKE = rf"執行價為期初股價{MUL}" + PCT
NO_COUPON_ART16 = "配息資料及其計算公式[:：]本商品不適用"
MIN_RATE = r"\(1\)最低保證配息率[:：]本商品不適用"
PARTICIPATION = r"\(2\)參與率[:：]本商品不適用"
MONTH_TOLERANCE = 7  # 決定日和「發行日 + m 個月」前後最多差幾個日曆天（範本規格 §4.1；樣本都是當天）
WORDS = Wording("HSBC", "決定日", "付款日", "最後評價日")
# 到期公式 (2) 的現金給付算式（兩版相同）
CASH_FORMULA = rf"每單位面額{MUL}\(最差表現連結標的期末股價/最差表現連結標的執行價\)"
PHYSICAL = r"以實物給付最差表現連結標的之股份數[(（]簡稱為「連結標的股數」[)）]及以現金支付零股部分。"


def _slash_date(s: str) -> dt.date | None:
    try:
        return dt.date(*map(int, s.split("/")))
    except ValueError:
        return None


def _zh_date(s: str) -> dt.date | None:
    m = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", s)
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def _old_date(s: str) -> dt.date | None:
    """舊版提前贖回表的日期：`YYYY/M/D`，或 `YYYY年M月D日`（單一標的樣本，#640）。"""
    return _slash_date(s) if "/" in s else _zh_date(s)


@dataclass(frozen=True)
class Version:
    """一版範本的字樣與表格寫法（範本規格 §1；新版 §11）。regex 都是對去空白後的文字。"""

    label: str  # 舊版／新版／過渡版
    term: str  # 自動提前贖回／自動提前到期（錯訊與項目名稱用字）
    name_mark: str  # 中文名稱的辨識字（新版、過渡版相同）
    opening: str | None  # 第 11 條開頭句（舊版不檢查）
    opening_shown: str | None  # 開頭句原文（錯訊用）
    ko_redemption: str  # 第 11 條(1) 給付金額句
    payout: str  # 給付金額的名稱
    table_name: str
    table_head: str
    table_row: str  # 一列 4 格的 regex，各組依 `row_order` 對到 ko／decision／payment／redemption
    row_order: tuple[str, str, str, str]
    date: Callable[[str], dt.date | None]
    after_table: str  # 表後緊接的字
    redemption_label: str  # 表上 100% + 紅利那一欄的名稱
    event: str  # 非記憶式事件句（原文，去空白）
    bonus: str  # 出場紅利主來源
    no_ki: str  # 到期公式裡直接比執行價的那一句
    maturity_formula: str
    ko_definition: str | None  # KO% 定義句（只有新版）
    price_table: price_table.TableSpec
    titles: tuple[tuple[str, tuple[str, ...]], ...]  # 情境標題與辨識字（以標題判斷，不以編號）
    worst: str  # 情境二、三的最差標的名稱
    s1_amount: str  # 情境一給付金額算式
    bonus_assumed: str  # 第 18 條基本假設的出場紅利開頭

    @property
    def scenario_table(self) -> price_table.TableSpec:
        return replace(self.price_table, where="第一章第 18 條情境價格表")


_OLD_NO_KI = r"\(1\)若最差表現之連結標的期末股價小於執行價"
_NEW_NO_KI = r"\(2\)如最差表現連結標的，其期末股價〔小於〕執行價"
OLD = Version(
    label="舊版",
    term="自動提前贖回",
    name_mark="自動提前贖回股權連結",
    opening=None,
    opening_shown=None,
    ko_redemption=rf"支付贖回金額=每單位面額{MUL}\(100%\+自動提前贖回配息\)",
    payout="自動提前贖回金額",
    table_name="第 11 條(1) 提前贖回表",
    # 擷取文字會把表頭拆開（`自動提前贖回價`／`自動提前贖回`／`自動提前贖`／`贖回價`／`決定日`／`回付款日`；單一標的樣本
    # `自動提前贖回價`／`自動提前贖回決`／`自動提前贖回`／`贖回價`／`定日`／`付款日`，#640）
    table_head=(
        r"自動提前贖回價自動提前贖回"
        r"(?:自動提前贖贖回價決定日回付款日|決定日自動提前贖回付款日贖回價|決自動提前贖回贖回價定日付款日)"
    ),
    # 一格一行：自動提前贖回價 %、決定日、付款日、贖回價 %（相鄰數字行之間有 `|`，見 hsbc.ScenarioIndex）；日期寫
    # `YYYY/M/D` 或 `YYYY年M月D日`（#640）
    table_row=rf"{PCT}\|?{OLD_DATE}\|?{OLD_DATE}\|?{PCT}",
    row_order=("ko", "decision", "payment", "redemption"),
    date=_old_date,
    after_table="自動提前贖回事件：",
    redemption_label="贖回價",
    event=(
        "自動提前贖回事件：若於任一自動提前贖回決定日，所有連結標的之收盤價皆大於或等於其自動提前贖回價，"
        "則自動提前贖回事件視同發生。"
    ),
    bonus=r"自動提前贖回配息為" + PCT,
    no_ki=_OLD_NO_KI,
    maturity_formula=(
        _OLD_NO_KI
        + "，"
        + PHYSICAL
        + r"\(2\)若最差表現之連結標的期末股價大於或等於執行價[:：]以現金給付"
        + CASH_FORMULA
    ),
    ko_definition=None,
    # 第 12 條 (1)：自動提前贖回價欄在執行價欄前面（欄序依表頭 x 位置）；沒有觸及不保本價格欄
    price_table=replace(
        hsbc.PRICE_TABLE,
        columns=(price_table.Column("ko", "自動提前贖回價"), price_table.Column("strike", "執行價")),
    ),
    titles=(
        ("情境分析一)", ("於第1個自動提前贖回決定日",)),
        ("情境分析二)", ("不曾發生任何自動提前贖回事件",)),
        ("情境分析三)", ("低於執行價",)),
    ),
    worst=r"最差表現連結標的[（(](.+?)[）)]期末股價為",
    s1_amount=rf"每單位面額{MUL}\(100%\+自動提前贖回配息\)={CCY}{N}{MUL}\(100%\+{PCT}\)={CCY}{N}",
    bonus_assumed="自動提前贖回配息率?[為:：]",  # 「配息率為」：4 檔與單一標的樣本（#640）
)
NEW = Version(
    label="新版",
    term="自動提前到期",
    name_mark="自動提前到期股權連結",
    opening=r"本商品主要給付項目為商品到期贖回金額\(或自動提前到期給付金額\)",
    opening_shown="本商品主要給付項目為商品到期贖回金額(或自動提前到期給付金額)",
    ko_redemption=rf"支付自動提前到期給付金額=每單位面額{MUL}\(100%\+自動提前到期配息\)",
    payout="自動提前到期給付金額",
    table_name="第 11 條(1) 提前到期表",
    table_head=r"自動提前到期決定日自動提前到期金額付款日自動提前到期價格百分比\(%\)自動提前到期給付率\(%\)",
    # 一列 4 格：決定日、付款日（`YYYY年M月D日`）、KO %、給付率 %（範本規格 §11.1）
    table_row=rf"{ZH_DATE}\|?{ZH_DATE}\|?{PCT}\|?{PCT}",
    row_order=("decision", "payment", "ko", "redemption"),
    date=_zh_date,
    after_table="自動提前到期決定頻率",
    redemption_label="給付率",
    event=(
        "自動提前到期事件係指，於任何一個自動提前到期決定日，計算代理機構決定之最差表現連結標的之評價等於或大於其"
        "自動提前到期價格。"
    ),
    bonus=r"自動提前到期配息為" + PCT,
    no_ki=_NEW_NO_KI,
    maturity_formula=(
        r"\(1\)若最差表現之連結標的期末股價大於或等於執行價[:：]以現金給付[:：]?"
        + CASH_FORMULA
        + _NEW_NO_KI
        + "[:：]"
        + PHYSICAL
    ),
    ko_definition=rf"自動提前到期價格為期初股價{MUL}" + PCT,
    # 第 12 條 (1)：欄序同 HSBC FCN（執行價在前）；沒有觸及不保本價格欄
    price_table=replace(
        hsbc.PRICE_TABLE,
        columns=(price_table.Column("strike", "執行價"), price_table.Column("ko", "自動提前到期價格")),
    ),
    titles=(
        ("情境分析一)", ("若本商品於第一個自動提前到期決定日",)),
        ("情境分析二)", ("不曾發生任何自動提前到期事件", "大於或等於其執行價")),
        ("情境分析三)", ("不曾發生任何自動提前到期事件", "低於執行價")),
    ),
    # 名稱不含括號：情境一「最差表現連結標的（甲）於第一個…之評價為」沒有「的期末股價為」，不能一路抓到情境二
    worst=r"最差表現連結標的[（(]([^（()）]+)[）)]的期末股價為",
    s1_amount=rf"每單位面額{MUL}\(100%\+自動提前到期配息\)={CCY}{N}{MUL}\(100%\+{PCT}\)={CCY}{N}",
    bonus_assumed="自動提前到期配息[為:：]",
)
# 過渡版（#640；範本規格 §12）：名稱、給付金額句、紅利句、§18 用字同新版（自動提前到期），條文結構同舊版（表的欄序與表頭拆字、
# 日期 `YYYY/M/D`、事件句在表後、到期公式順序、§12(1) KO 欄在前、沒有 KO% 定義句）
TRANSITION = replace(
    OLD,
    label="過渡版",
    term="自動提前到期",
    name_mark=NEW.name_mark,
    opening=r"本商品主要給付項目為「自動提前到期金額」或「到期贖回金額」",
    opening_shown="本商品主要給付項目為「自動提前到期金額」或「到期贖回金額」",
    ko_redemption=NEW.ko_redemption,
    payout=NEW.payout,
    table_name="第 11 條(1) 提前到期表",
    # 表頭拆字：`自動提前到期價`／`自動提前`×3／`到期決定`／`日`／`到期付款`／`日`／`到期給付`／`金額`
    table_head=r"自動提前到期價自動提前自動提前自動提前到期決定日到期付款日到期給付金額",
    after_table="自動提前到期事件：",
    redemption_label="自動提前到期給付金額",
    event=OLD.event.replace("贖回", "到期"),
    bonus=NEW.bonus,
    price_table=replace(
        OLD.price_table,
        columns=(price_table.Column("ko", "自動提前到期價"), price_table.Column("strike", "執行價")),
    ),
    titles=NEW.titles,
    # 「最差表現連結標的（假設為甲公司）期末股價為」（情境三「…）的期末股價為」）
    worst=r"最差表現連結標的[（(](?:假設為)?([^（()）]+)[）)]的?期末股價為",
    s1_amount=NEW.s1_amount,
    bonus_assumed="自動提前到期配息率?[為:：]",
)
VERSIONS = (OLD, NEW, TRANSITION)
NAME_VERSIONS = (OLD, NEW)  # 名稱決定的族（過渡版的名稱同新版）
# HSBC FCN 才有的欄位（配息表、配息期數、每日觀察起日、第 1 期整期配息句）：Super Bull 讀不到，也不交給規則
FCN_ONLY = ("coupon_table", "coupon_periods", "ko_start", "first_period_full_coupon")


# ---------------------------------------------------------------- 辨識


def version_of(zh: str | None) -> Version | None:
    """中文名稱（去空白）是哪一族：舊版（自動提前贖回）或新版（自動提前到期；過渡版名稱相同）；兩種都有或都沒有為 None。
    投資人須知只看這一族（過渡版的投資人須知同新版）。"""
    found = [v for v in NAME_VERSIONS if zh and v.name_mark in zh]
    return found[0] if len(found) == 1 else None


def _same_name(v: Version) -> list[Version]:
    """和 `v` 名稱同一族的各版（新版族：新版、過渡版）。"""
    return [x for x in VERSIONS if x.name_mark == v.name_mark]


def name_problems(zh: str | None, en: str | None) -> list[str]:
    """商品家族的名稱條件（說明書、投資人須知共用；去空白後的名稱）：中文以發行機構開頭、有 Super Bull 某一版的名稱、
    沒有「固定配息」，英文有 `SuperBull Notes`。"""
    out = []
    if not (zh and zh.startswith(ISSUER_ZH) and version_of(zh) is not None and "固定配息" not in zh):
        marks = "」或「".join(v.name_mark for v in NAME_VERSIONS)
        out.append(f"商品中文名稱不是以「{ISSUER_ZH}」開頭、沒有「{marks}」或有「固定配息」")
    if not (en and NAME_EN_MARK in en):
        out.append("商品英文名稱沒有「SuperBull Notes」")
    return out


def _cover_names(doc: Document) -> tuple[str | None, str | None]:
    """封面的中文、英文名稱（去空白）。"""
    cover = TextIndex(doc.before_chapter1()).text
    zh = re.search(r"商品代號/商品中文名稱[:：]\d{12}/(.+?)商品英文名稱[:：]", cover)
    en = re.search(r"商品英文名稱[:：](.+?)商品種類[:：]", cover)
    return (zh[1] if zh else None), (en[1] if en else None)


def detect(lines: Sequence[Line]) -> DetectionResult:
    """範本辨識（範本規格 §8）：HSBC 版面與 Super Bull 名稱（條件 1～3）都成立後，名稱那一族裡有一版的特徵（條件 4）全部
    成立、且第 11 條沒有其他版獨有的寫法才支援；否則 → 不支援的範本版本（錯訊列出最接近那一版缺的特徵）。"""
    doc = hsbc.document(lines)
    cover = TextIndex(doc.before_chapter1()).text
    arts = doc.articles(1)
    zh, en = _cover_names(doc)
    evidence = [Evidence.of(x) for x in doc.before_chapter1()[:2]]
    family = (
        (
            "中文產品說明書" in cover and "發行機構：香港商香港上海滙豐銀行股份有限公司" in cover,
            "封面缺少中文產品說明書或發行機構不是HSBC",
        ),
        (len(doc.chapters) == 5 and set(range(1, 32)) <= set(arts), "章節不完整或第一章條號 1–31 不連續"),
    )
    failed = [message for ok, message in family if not ok]
    failed += name_problems(zh, en)
    if failed:
        return DetectionResult(False, failed, evidence)
    named = version_of(zh)
    assert named is not None  # name_problems 已確認名稱是某一族
    articles = _Articles.of(doc)
    if _article_version(articles, named) is not None:
        return DetectionResult(True, [], evidence)
    family = _same_name(named)
    others = [x for x in VERSIONS if x not in family]
    if fit := [x for x in others if not articles.missing(x)]:
        problems = [f"名稱是{named.label}（{named.term}），條文卻是{fit[0].label}（{fit[0].term}）寫法"]
    else:
        v = min(family, key=lambda x: len(articles.missing(x)))  # 最接近的那一版（同數取前面的）
        problems = [f"名稱是{named.label}（{named.term}），但{message}" for message in articles.missing(v)]
        if mixed := articles.foreign(v):
            problems.append(f"名稱是{named.label}（{named.term}），第 11 條卻有{mixed[0].label}（{mixed[0].term}）寫法")
    return DetectionResult(False, problems, evidence, unsupported=OLD_VERSION)


@dataclass(frozen=True)
class _Articles:
    """辨識版本用的條文（去空白）：第 11 條全文與 (1)(2)、第 16、17 條。"""

    art11: str
    s1: str
    s2: str
    art16: str
    art17: str

    @classmethod
    def of(cls, doc: Document) -> _Articles:
        arts = doc.articles(1)
        subs11 = doc.subitems(arts.get(11))

        def text(lns: list[Line]) -> str:
            return TextIndex(lns).text

        return cls(
            text(doc.span_lines(arts.get(11))),
            *(text(doc.span_lines(subs11.get(k))) for k in (1, 2)),
            *(text(doc.span_lines(arts.get(k))) for k in (16, 17)),
        )

    def missing(self, x: Version) -> list[str]:
        """`x` 版的條文特徵缺哪些（範本規格 §8 條件 4）。"""
        features = (
            (
                x.opening is None or re.search(x.opening, self.art11) is not None,
                f"第 11 條開頭不是「{x.opening_shown}」",
            ),
            (
                re.search(x.ko_redemption, self.s1) is not None,
                f"第 11 條(1) {x.payout}不是「每單位面額 × (100% + {x.term}配息)」",
            ),
            (re.search(x.table_head, self.s1) is not None, f"{x.table_name}不是{x.label}的四欄表頭"),
            (re.search(x.maturity_formula, self.s2) is not None, f"第 11 條(2) 到期公式不是{x.label}寫法"),
            (re.search(NO_COUPON_ART16, self.art16) is not None, "第 16 條不是「本商品不適用」"),
            (
                all(re.search(p, self.art17) for p in (MIN_RATE, PARTICIPATION)),
                "第 17 條 (1)(2) 不是「本商品不適用」",
            ),
        )
        return [message for ok, message in features if not ok]

    def foreign(self, x: Version) -> list[Version]:
        """第 11 條出現其他版獨有的寫法（開頭句、給付金額句、表頭、KO% 定義句）→ 混用（範本規格 §8）；回傳是哪幾版。"""

        def marks(y: Version) -> set[str]:
            return {p for p in (y.opening, y.ko_redemption, y.table_head, y.ko_definition) if p}

        own = marks(x)
        return [y for y in VERSIONS if y is not x and any(re.search(p, self.art11) for p in marks(y) - own)]


def _article_version(articles: _Articles, named: Version) -> Version | None:
    """名稱那一族裡條文特徵全部成立、且沒有混用其他版寫法的那一版；沒有為 None。"""
    fit = [x for x in _same_name(named) if not articles.missing(x) and not articles.foreign(x)]
    return fit[0] if len(fit) == 1 else None


# ---------------------------------------------------------------- 第 11 條


def _ko_table(lines: list[Line], v: Version) -> ParsedField:
    """(1) 四欄提前贖回（到期）表（範本規格 §4.1、§11.1）：表頭之後每列 4 格（欄序依版本），沒有列號；表後緊接舊版事件句、
    新版頻率句。"""
    name = "ko_table"
    ti = hsbc.ScenarioIndex(lines)
    head = re.search(v.table_head, ti.text)
    if head is None:
        return ParsedField.missing(name, f"{v.table_name}找不到四欄表頭")
    rows, pos = [], head.end()
    row = re.compile(v.table_row)
    while (m := row.match(ti.text, pos)) is not None:
        cells = dict(zip(v.row_order, m.groups(), strict=True))
        rows.append(
            {
                "ko": Decimal(cells["ko"]),
                "decision": v.date(cells["decision"]),
                "payment": v.date(cells["payment"]),
                "redemption": Decimal(cells["redemption"]),
            }
        )
        pos = m.end()
    lns = ti.lines_for(head.start(), pos)
    if not rows or any(r["decision"] is None or r["payment"] is None for r in rows):
        return ParsedField.invalid(name, lns, f"{v.table_name}的列讀不到")
    if not ti.text.startswith(v.after_table, pos):
        return ParsedField.invalid(name, ti.lines_for(head.start(), pos + 20), f"{v.table_name}後有表格以外的文字")
    return ParsedField.present(name, rows, lns)


def _row_ko(table: ParsedField, v: Version) -> ParsedField:
    """KO% = 提前贖回（到期）表各列的 KO%（每列相同才交出；不同 → 歧義，轉人工覆核）。"""
    name = "ko_pct"
    if not table.ok:
        return derived(name, table)
    kos = sorted({r["ko"] for r in table.value})
    if len(kos) > 1:
        return ParsedField(name, FieldStatus.AMBIGUOUS, None, list(table.evidence), kos, f"{v.table_name}各列 KO% 不同")
    return ParsedField(name, FieldStatus.PRESENT, kos[0], list(table.evidence))


def _ki_type(fields: dict[str, ParsedField], maturity: list[Line], whole: TextIndex, v: Version) -> None:
    """無 KI（範本規格 §3）：全文沒有「觸及不保本」、價格表沒有觸及不保本價格欄、(2) 到期公式直接比執行價（舊版 (1)、
    新版 (2)），三者都成立。"""
    problems = []
    if "觸及不保本" in whole.text:
        problems.append("說明書有觸及不保本")
    table = fields["price_table"]
    if table.ok and "ki" in table.value.columns:
        problems.append("價格表有觸及不保本價格欄")
    if re.search(v.no_ki, TextIndex(maturity).text) is None:
        problems.append("第 11 條(2) 沒有直接比執行價的「期末股價小於執行價」句")
    if problems:
        note = "無法判定無 KI：" + "；".join(problems)
        fields["ki_type"] = ParsedField.invalid("ki_type", maturity, note)
        fields["ki_pct"] = ParsedField.invalid("ki_pct", maturity, note)
        return
    fields["ki_type"] = ParsedField.present("ki_type", "none", maturity)
    fields["ki_pct"] = ParsedField("ki_pct", FieldStatus.NOT_APPLICABLE, evidence=[Evidence.of(x) for x in maturity])


def _ko_memory(lines: list[Line], v: Version) -> ParsedField:
    """(1) 事件句：非記憶式句 → False；其他句型 → 不合法（範本規格 §3、§11.1）。"""
    pf = exactly_one("ko_memory", TextIndex(lines), re.escape(v.event), f"第 11 條(1) {v.term}事件不是非記憶式句型")
    if not pf.ok:
        return ParsedField.invalid("ko_memory", lines, pf.note)
    return ParsedField("ko_memory", FieldStatus.PRESENT, False, list(pf.evidence))


def _article11(
    fields: dict[str, ParsedField], ko: list[Line], maturity: list[Line], whole: TextIndex, v: Version
) -> None:
    fields["ko_table"] = _ko_table(ko, v)
    fields["ko_pct"] = _row_ko(fields["ko_table"], v)
    fields["ko_memory"] = _ko_memory(ko, v)
    fields["coupon_pa_pct"] = exactly_one(
        "coupon_pa_pct", TextIndex(ko), v.bonus, f"第 11 條(1) 找不到「{v.term}配息為x%」", lambda m: Decimal(m[1])
    )
    fields["ko_redemption_formula"] = exactly_one(
        "ko_redemption_formula",
        TextIndex(ko),
        v.ko_redemption,
        f"第 11 條(1) {v.payout}不是「每單位面額 × (100% + {v.term}配息)」",
    )
    # 新版 KO% 定義句（範本規格 §11.1；核對規則 §11.3）；舊版沒有這句
    fields["ko_definition"] = (
        exactly_one(
            "ko_definition",
            TextIndex(ko),
            v.ko_definition,
            "第 11 條(1) 找不到「自動提前到期價格為期初股價 × x%」",
            lambda m: Decimal(m[1]),
        )
        if v.ko_definition
        else ParsedField("ko_definition", FieldStatus.NOT_APPLICABLE, note=f"{v.label}沒有 KO% 定義句")
    )
    fields["strike_pct"] = exactly_one(
        "strike_pct",
        TextIndex(maturity),
        STRIKE,
        "第 11 條(2) 找不到「執行價為期初股價 × x%」",
        lambda m: Decimal(m[1]),
    )
    fields["maturity_formula"] = exactly_one(
        "maturity_formula",
        TextIndex(maturity),
        v.maturity_formula,
        f"第 11 條(2) 到期公式不是{v.label}寫法（小於執行價實物給付、大於或等於執行價：每單位面額 x (期末股價/執行價)）",
    )
    _ki_type(fields, maturity, whole, v)


def _schedule(fields: dict[str, ParsedField], v: Version) -> None:
    """提前贖回（到期）表只列決定日（範本規格 §4.1）：決定日和「發行日 + m 個月」前後差 7 個日曆天內。"""
    table = fields["ko_table"]
    fill_schedule(
        fields,
        table,
        lambda: [(n, r["decision"]) for n, r in enumerate(table.value, start=1)],
        table_name=v.table_name,
        words=WORDS,
        early=MONTH_TOLERANCE,
        late=MONTH_TOLERANCE,
    )


# ---------------------------------------------------------------- 第 18 條情境（範本規格 §5）


# 期末匯率兩邊的幣別字（範本規格 §5：`1 {幣別} = {幣別} 1.00`）；共用 `amounts` 不收匯率裡的金額，另交一處出處
FX_CURRENCY = rf"期末匯率為1({CCY})=({CCY})[\d.]+"
HEADING = r"情境分析([一二三四五六七八九十]+)\)"
S2_AMOUNT = rf"每單位面額{MUL}\(最差表現連結標的期末股價/最差表現連結標的執行價\)={CCY}{N}{MUL}\({N}/{N}\)={CCY}{N}"
S3_SHARES = rf"每單位面額{MUL}期末匯率/最差表現連結標的執行價={CCY}{N}{MUL}{N}/{CCY}{N}={N}股"
# 單一標的：情境三算式寫「連結標的執行價」，沒有「最差表現」（#640 單一標的樣本）
S3_SHARES_SINGLE = rf"每單位面額{MUL}期末匯率/(?:最差表現)?連結標的執行價={CCY}{N}{MUL}{N}/{CCY}{N}={N}股"
S3_WHOLE = r"在此例中為(\d+)股"
S3_FRACTION = rf"零股數\(即{N}股\)"
S3_REMAINDER = rf"期末股價{MUL}零股數/期末匯率={CCY}{N}{MUL}{N}/{N}={CCY}{N}"
S3_VALUE = rf"=\({CCY}{N}{MUL}(\d+)/{N}\)\+{CCY}{N}={CCY}{N}\(四捨五入至小數點後第二位\)"
# 損益：「…-每單位面額期初投資金額 = A - N = 損益」
PNL = rf"-每單位面額期初投資金額={CCY}{N}-{CCY}{N}={CCY}{SN}"
ANNUALIZED = r"平均年化報酬率\(以簡單平均年化報酬率之方式計算\)為?[:：](-?\d+(?:\.\d+)?)%"


class AutocallCalc(NamedTuple):
    """情境一「= N × (100% + x%) = A」。"""

    denomination: Decimal
    bonus: Decimal
    amount: Decimal


class BestCalc(NamedTuple):
    """情境二「= N × (P/K) = A」。"""

    denomination: Decimal
    close: Decimal
    strike: Decimal
    amount: Decimal


@dataclass
class SbScenarios:
    """情境一～三的算式；找不到、或在情境裡有多處時為 None（由規則轉人工覆核）。`titles` 為三個情境標題的原文行
    （情境不是剛好這三個時三個都空）。"""

    titles: tuple[list[Line], list[Line], list[Line]]
    autocall: Hit[AutocallCalc] | None = None
    autocall_pnl: Hit[Pnl] | None = None
    autocall_annualized: Hit[Decimal] | None = None
    best_name: Hit[str] | None = None
    best: Hit[BestCalc] | None = None
    best_pnl: Hit[Pnl] | None = None
    best_annualized: Hit[Decimal] | None = None
    worse_name: Hit[str] | None = None
    shares: Hit[SharesCalc] | None = None
    whole: Hit[Decimal] | None = None
    fraction: Hit[Decimal] | None = None
    remainder: Hit[RemainderCalc] | None = None
    value: Hit[ValueCalc] | None = None
    worse_pnl: Hit[Pnl] | None = None
    worse_annualized: Hit[Decimal] | None = None

    @property
    def found(self) -> bool:
        return all(self.titles)


def _scenarios(ti: hsbc.ScenarioIndex, v: Version, single: bool) -> SbScenarios:
    """以標題切出情境一～三（到下一個標題或第 18 條結束）；情境要剛好這三個、依序，標題有各自的辨識字（核對規則 §3.7、
    §11.2）。`single`（價格表只有 1 檔）時情境句的標的名稱與情境三股數算式可不寫「最差表現」（#640）。"""
    headings = list(ti.finditer(HEADING))
    if [m[0] for m in headings] != [t for t, _ in v.titles]:
        return SbScenarios(([], [], []))
    bounds = [m.start() for m in headings] + [len(ti.text)]
    if not all(mark in ti.text[a : a + 80] for (_, marks), a in zip(v.titles, bounds, strict=False) for mark in marks):
        return SbScenarios(([], [], []))
    titles = tuple(ti.lines_for(m.start(), m.end()) for m in headings)
    out = SbScenarios(titles)  # type: ignore[arg-type]

    def find(n: int, pattern: str, convert):
        lo, hi = bounds[n - 1], bounds[n]
        return one(
            [
                Hit(convert(m), tuple(ti.lines_for(m.start(), m.end())))
                for m in ti.finditer(pattern)
                if lo <= m.start() < hi
            ]
        )

    def annualized(m: re.Match[str]) -> Decimal:
        return Decimal(m[1])

    out.autocall = find(1, v.s1_amount, lambda m: AutocallCalc(dec(m[1]), Decimal(m[2]), dec(m[3])))
    out.autocall_pnl = find(1, PNL, pnl)
    out.autocall_annualized = find(1, ANNUALIZED, annualized)
    worst = v.worst.replace("最差表現連結標的", "(?:最差表現)?連結標的", 1) if single else v.worst
    out.best_name = find(2, worst, lambda m: m[1])
    out.best = find(2, S2_AMOUNT, lambda m: BestCalc(dec(m[1]), dec(m[2]), dec(m[3]), dec(m[4])))
    out.best_pnl = find(2, PNL, pnl)
    out.best_annualized = find(2, ANNUALIZED, annualized)
    out.worse_name = find(3, worst, lambda m: m[1])
    out.shares = find(
        3, S3_SHARES_SINGLE if single else S3_SHARES, lambda m: SharesCalc(dec(m[1]), dec(m[2]), dec(m[3]), dec(m[4]))
    )
    out.whole = find(3, S3_WHOLE, lambda m: Decimal(m[1]))
    out.fraction = find(3, S3_FRACTION, lambda m: dec(m[1]))
    out.remainder = find(3, S3_REMAINDER, lambda m: RemainderCalc(dec(m[1]), dec(m[2]), dec(m[3]), dec(m[4])))
    out.value = find(3, S3_VALUE, lambda m: ValueCalc(dec(m[1]), Decimal(m[2]), dec(m[3]), dec(m[4]), dec(m[5])))
    out.worse_pnl = find(3, PNL, pnl)
    out.worse_annualized = find(3, ANNUALIZED, annualized)
    return out


def worst_row(name: str | None, prices: ParsedField) -> int | None:
    """情境寫的最差標的（「（中文名稱）」，HSBC BEN 同）→ 價格表第幾檔：單一標的為第 1 檔；名稱去空白後要和價格表那一列
    完全相同（CA 的 `ca_variants.worst_row` 只比開頭），對不到或多列相同為 None（共用規則轉人工覆核）。"""
    if not prices.ok:
        return None
    if len(prices.value) == 1:
        return 1
    if name is None:
        return None
    rows = [n for n, r in enumerate(prices.value, start=1) if r.name and r.name.replace(" ", "") == name]
    return rows[0] if len(rows) == 1 else None


def _scenario_row(name: str | None, prices: ParsedField) -> int | None:
    """情境二、三寫的標的 → 價格表第幾檔。1 檔標的時情境名稱也要讀得到、且和價格表那一列相同（#640；共用的 `worst_row`
    1 檔時不看名稱，HSBC BEN 照舊）；多檔照 `worst_row`。"""
    if prices.ok and len(prices.value) == 1:
        row = prices.value[0]
        return 1 if name is not None and row.name and row.name.replace(" ", "") == name else None
    return worst_row(name, prices)


def _assumed_bonus(ti: hsbc.ScenarioIndex, end: int, v: Version) -> ParsedField:
    """基本假設「自動提前贖回（到期）配息為x%」（或「：x%」）：除了一個 % 數值外還有其他字（樣本有殘留數字）→ 值為原文，
    由規則判不一致。"""
    name = "bonus_assumed"
    found = [m for m in ti.finditer(v.bonus_assumed + "(.+?)彭博代號") if m.start() < end]
    if len(found) != 1:
        return ParsedField.missing(name, f"第 18 條假設找不到「{v.term}配息為x%」")
    m = found[0]
    lns = ti.lines_for(m.start(), m.start(1) + len(m[1]))
    single = re.fullmatch(PCT, m[1])
    return ParsedField.present(name, Decimal(single[1]) if single else m[1], lns)


def fx_currency(art18: list[Line]) -> standard_fields.Occurrence:
    """期末匯率兩邊的幣別字：承作幣別的其他出處（共用 `money.amounts` 不收匯率裡的金額）。"""
    ti = hsbc.ScenarioIndex(art18)
    found = [
        Money(m[0], m[g], tuple(Evidence.of(x) for x in ti.lines_for(m.start(), m.end())))
        for m in ti.finditer(FX_CURRENCY)
        for g in (1, 2)
    ]
    return money.scenario_occurrence(
        "scenario_fx_currency", "scenario_assumption_currency", "第 18 條情境假設期末匯率", found, art18[:1]
    )


def _article18(fields: dict[str, ParsedField], art18: list[Line], v: Version) -> SbScenarios:
    """基本假設（天期、面額、發行價格、期初投資金額、期末匯率、出場紅利）、情境價格表、情境一～三的算式（範本規格 §5）。"""
    ti = hsbc.ScenarioIndex(art18)
    first = re.search(HEADING, ti.text)
    end = first.start() if first else len(ti.text)
    where = "第 18 條情境假設"

    def assumed(code: str, pattern: str, convert) -> ParsedField:
        found = [m for m in ti.finditer(pattern) if m.start() < end]
        if len(found) != 1:
            return ParsedField.missing(code, f"{where}找不到或重複：{pattern}")
        m = found[0]
        return ParsedField.present(code, convert(m[1]), ti.lines_for(m.start(), m.end()))

    fields["scenario_fx"] = assumed("scenario_fx", rf"期末匯率為1{CCY}={CCY}{N}", dec)
    fields["bonus_assumed"] = _assumed_bonus(ti, end, v)
    params = [
        ScenarioParam("scenario_tenor", where, assumed("scenario_tenor", r"商品天期為(\d+)個月期", int)),
        ScenarioParam(
            "scenario_denomination", where, assumed("scenario_denomination", rf"每單位面額為{CCY}{N}元", dec)
        ),
        ScenarioParam("scenario_issue_price", where, assumed("scenario_issue_price", r"發行價格為" + PCT, Decimal)),
        ScenarioParam(
            "scenario_initial_investment",
            where,
            assumed("scenario_initial_investment", rf"每單位期初投資金額={CCY}{N}", dec),
        ),
    ]
    fields["scenario_params"] = standard_fields.occurrences("scenario_params", params)
    fields["scenario_table"] = _scenario_table(art18, ti, end, v)
    fields["scenario_reprint_table"] = price_table.at(
        "scenario_reprint_table", fields["scenario_table"], v.scenario_table
    )
    prices_ = fields["underlying_prices"]
    sc = _scenarios(ti, v, single=prices_.ok and len(prices_.value) == 1)
    prices = []
    for n, name, calc in ((2, sc.best_name, sc.best), (3, sc.worse_name, sc.shares)):
        place = f"第 18 條情境分析{'二三'[n - 2]})" + ("到期贖回金額算式的" if n == 2 else "股數算式的")
        strike = Mention.of_optional_hit(place, calc, lambda v: v.strike, sc.titles[n - 1]).parsed(
            f"scenario{n}_strike"
        )
        prices.append(ScenarioPrice(place, _scenario_row(name.value if name else None, prices_), "strike", strike))
    fields["scenario_prices"] = standard_fields.occurrences("scenario_prices", prices)
    return sc


def _scenario_table(art18: list[Line], ti: hsbc.ScenarioIndex, end: int, v: Version) -> ParsedField:
    """情境價格表：基本假設出場紅利那一行之後、情境分析一之前（新版表後另有一行假設天期註記，不是表格列）。沒有中文名稱欄；
    交易所欄有樣本放中文名稱，幣別與交易所不比（核對規則 §2），只讀不驗。"""
    found = [m for m in ti.finditer(v.bonus_assumed) if m.start() < end]
    if len(found) != 1 or end == len(ti.text):
        return ParsedField.missing("scenario_table", "情境價格表錨點缺漏／重複")
    a = art18.index(ti.lines_for(found[0].start(), found[0].end())[-1]) + 1
    b = art18.index(ti.lines_for(end, end + 1)[0])
    return price_table.read("scenario_table", art18[a:b], v.scenario_table)


# ---------------------------------------------------------------- 讀出


@dataclass
class HsbcSuperBullTermSheet(hsbc.HsbcTermSheet):
    version: Version
    sb_scenarios: SbScenarios
    bonus_mentions: list[
        Mention
    ]  # 出場紅利的其他出處（提前贖回表贖回價、基本假設、情境一；正式值是第 11 條(1) 的 `coupon_pa_pct`）


def read(lines: Sequence[Line]) -> HsbcSuperBullTermSheet:
    """先照 HSBC FCN 讀出，再改讀 Super Bull 不同的條目（範本辨識另由 `detect` 負責）。"""
    base = hsbc.read(lines)
    doc, fields = base.document, dict(base.fields)
    arts = doc.articles(1)
    named = version_of(_cover_names(doc)[0])
    # 辨識已確認是某一版；讀不到名稱或條文對不上時照名稱那一族的第一版（再不行照舊版）讀，欄位自然讀不到
    v = (_article_version(_Articles.of(doc), named) if named else None) or named or OLD

    def article(n: int) -> list[Line]:
        return doc.span_lines(arts.get(n))

    def sub(n: int, k: int) -> list[Line]:
        return doc.span_lines(doc.subitems(arts.get(n)).get(k))

    for name in FCN_ONLY:
        fields.pop(name, None)
    fields["monthly_coupon_pct"] = standard_fields.absent("monthly_coupon_pct", "月配息率（Super Bull 沒有配息）")

    # 第 12 條 (1) 價格表（欄序依版本）、第 11 條、提前贖回（到期）表
    fields["price_table"] = hsbc.checked_price_table("price_table", sub(12, 1), v.price_table)
    fields["underlyings"] = price_table.underlyings(fields["price_table"])
    fields["underlying_prices"] = price_table.price_rows(
        fields["price_table"],
        names=[r.texts.get("label") or None for r in fields["price_table"].value.rows]
        if fields["price_table"].ok
        else None,
    )
    fields["main_price_table"] = price_table.at("main_price_table", fields["price_table"], v.price_table)
    _article11(fields, sub(11, 1), sub(11, 2), base.full_text, v)
    _schedule(fields, v)

    # 第 16、17 條：沒有配息、參與率
    ti16, ti17 = TextIndex(article(16)), TextIndex(article(17))
    fields["no_coupon_art16"] = exactly_one("no_coupon_art16", ti16, NO_COUPON_ART16, "第 16 條不是「本商品不適用」")
    fields["no_coupon_art17"] = exactly_one(
        "no_coupon_art17", ti17, MIN_RATE, "第 17 條 (1) 最低保證配息率不是「本商品不適用」"
    )
    fields["participation_rate"] = exactly_one(
        "participation_rate", ti17, PARTICIPATION, "第 17 條 (2) 參與率不是「本商品不適用」"
    )

    # 第 18 條情境；期末匯率的幣別字併入承作幣別的其他出處（field.currency）
    scenarios = _article18(fields, article(18), v)
    fields["currency_others"] = standard_fields.occurrences(
        "currency_others", [*fields["currency_others"].value, fx_currency(article(18))]
    )
    table = fields["ko_table"]
    rows = table.value if table.ok else []
    mentions = [
        *(
            Mention(f"{v.table_name}第 {n} 列{v.redemption_label} − 100%", r["redemption"] - 100, tuple(table.evidence))
            for n, r in enumerate(rows, start=1)
        ),
        Mention.of_field(f"第 18 條情境假設「{v.term}配息為x%」", fields["bonus_assumed"]),
        Mention.of_optional_hit(
            "第 18 條情境分析一)「(100% + x%)」", scenarios.autocall, lambda c: c.bonus, scenarios.titles[0]
        ),
    ]
    return HsbcSuperBullTermSheet(
        fields, base.full_text, doc, base.scenarios, base.scenario_index, v, scenarios, mentions
    )

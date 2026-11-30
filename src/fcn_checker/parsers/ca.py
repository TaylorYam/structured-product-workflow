"""CA（東方匯理）中文產品說明書（docs/checker/templates/ca-zh-product-description.md）：章＋條號＋標籤定位，保留原文證據。

沒有獨立封面：第 1–2 頁是「● 標籤：值」清單（值可能跨行）、警語 1～12 與刊印日期。章名「第一章、商品基本資料」～
「第七章、股權連結商品的額外條款及條件」（全形頓號；第七章章名可能拆兩行，不用它定位）；條號「N.」（x≈35–41）。
每頁頁底「第N 頁，共M頁」（擷取時排在該頁第一行）不算內文。說明書有 CJK 相容字（見、若、例；投資人須知另有「年」），
一律先做 NFKC。K／KI／KO % 只在價格表表頭；價格表只有中文名稱，依列序對到第 10 項的彭博代碼。
數字、日期與句型在去空白的全文索引上讀；名稱、地址等要保留空白的值在原文合併文字（`common.RawText`）上讀。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from .. import standard_fields
from ..schema import DetectionResult, Evidence, FieldStatus, Line, ParsedField
from ..standard_fields import Occurrence, ScenarioParam
from ..text import squash
from ..trading_calendar import TradingCalendar
from . import money, price_table, ratings, schedule
from .common import RawText, capture_group, compat_normalized, derived, fee_rates, number
from .fields_builder import FieldsBuilder, ParsedTermSheet
from .layout import Document, LayoutSpec, TextIndex, capture, join_wrapped_tickers, parse_date
from .underlying_notes import NameColumn, underlying_notes

TEMPLATE_ID = "ca-zh-pd"
# 2：價格表幣別字換行的那格仍歸到同一列（Issue #278）；3：價格表改由 parsers/price_table.py 讀（Issue #287）；
# 4：重複寫出處（情境、贖回 %、說明文字幣別、警語的受託機構名稱；Issue #319）；5：日期表標準欄位與共用排程推導（Issue #289）；
# 6：情境價格表與假設值交成共用情境規則的標準欄位（Issue #294）；7：多標的非記憶式句型（Issue #344）
# 8：連結標的公司介紹交成標準欄位 underlying_notes（Issue #225）；9：信用評等交成標準欄位 issuer_ratings／guarantor_ratings（Issue #241）
# 10：FCN_Express：英文名稱、自發行日起觀察 KO（k = 0）、第一期整期配息句、情境一只寫「配息金額」（workflow #305）
# 11：FCN_Express 情境一只讀「每單位面額 × x%」的月配息率，允許「×1」（作業人員 2026-10-28 決定）
PARSER_VERSION = "11"
# 保證機構信用評等（#241）：第一章第 3 項 `保證機構名稱及其長期債務信用評等：…。截至…，其長期債務信用評等為穆迪A1/標準普爾A+/惠譽AA-`
# （後面直接接第 4 項，沒有句號）、第二章 2. 保證機構 (7) `信用評等：穆迪A1/…。`（接 (8) 保證條件）。
GUARANTOR_RATINGS = (
    ratings.RatingPlace(
        "第一章第 3 項",
        r"保證機構名稱及其長期債務信用評等：[^，。]+。截至[^，。]+，其長期債務信用評等為(?P<body>.+?)。?(?=4\.商品之發行評等)",
    ),
    ratings.RatingPlace("第二章保證機構 (7) 信用評等", r"（7）信用評等：(?P<body>[^。]+)。（8）保證條件"),
)
# 發行機構（工具公司）沒有評等：第一章第 3 項 `3.發行機構：…。` 只寫名稱，第二章發行機構 (7) 寫「發行機構無單獨信用評等」
ISSUER_UNRATED = (
    ratings.RatingPlace("第一章第 3 項", r"3\.發行機構：[^。]+。保證機構名稱及其長期債務信用評等："),
    ratings.RatingPlace("第二章發行機構 (7) 信用評等", r"（7）信用評等：發行機構無單獨信用評等[^。]*。"),
)
# 第七章章名在部分文件拆成兩行（「第七章、股權連結商」／「品的額外條款及條件」），只用前六章定位；辨識另查第七章全文
CHAPTER_NAMES = {
    1: ("一", "商品基本資料"),
    2: ("二", "相關機構事業概況"),
    3: ("三", "商品風險揭露"),
    4: ("四", "一般交易事項"),
    5: ("五", "特別記載事項"),
    6: ("六", "通知"),
}
CHAPTER7 = "第七章、股權連結商品的額外條款及條件"
# 條號「N.」x≈35–41（第 19 項起寫成「19.次級市場」，點後沒有空白）；子項「(n)」
LAYOUT = LayoutSpec(
    r"第{zh}章、{name}",
    re.compile(r"^(\d{1,2})\.(?!\d)"),
    50,
    re.compile(r"^[(（](\d{1,2})[)）]\s*(.*)$"),
    60,
    CHAPTER_NAMES,
)
ISSUER = "Crédit Agricole CIB Financial Solutions"
NAME_ZH_MARK = "計價固定配息自動提前出場結構型商品(無擔保)(不保本)"
# FCN、FCN_Express（workflow #305）
NAME_EN_MARKS = ("Fixed Coupon Autocall Note", "Fixed Coupon Express Autocall Note")
ARTICLES = 25  # 第一章條數
PAGE = re.compile(r"^第\d+ ?頁，共\d+頁$")
PAGE_Y = 740  # 頁碼在頁底（y≈765）
D = r"(\d{4}年\d{1,2}月\d{1,2}日)"
PCT = r"(\d+(?:\.\d+)?)%"
CCY = money.CURRENCY
ZH_CCY = "(?:" + "|".join(sorted(money.CURRENCY_WORDS, key=len, reverse=True)) + ")"
ISIN = r"\(ISIN：([A-Z]{2}[A-Z0-9]{10})\)"
TICKER = re.compile(r"^([A-Z0-9][A-Z0-9./-]*)\s+([A-Z]{2})$")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CN_NUM.update({f"十{k}": 10 + v for k, v in list(CN_NUM.items())[:9]})
CN_NUM.update({"二十": 20, **{f"二十{k}": 20 + v for k, v in list(CN_NUM.items())[:4]}})
# 第 9 項 (b) KO（範本規格 §4.1、§4.2）：自第 k 個配息期結束日，或沒有 Non-Call 時自發行日（不含，k = 0，FCN_Express，
# workflow #305）
KO_DAILY = (
    r"自動提前出場觀察日：自(?:第(\d{1,2})個配息期結束日\(含\)|發行日\(不含\))至期末訂價日\(含\)的每一個預定交易日。"
)
# 第 9 項 (a) 沒有 Non-Call 時第一期出場配整期息（乘數 1），之後才按天數攤（FCN_Express，workflow #305）
FIRST_PERIOD_FULL_COUPON = "若於第一個配息期結束日前發生自動提前出場事件：每單位（張）商品面額x「配息率」x乘數，乘數：1"
KO_TABLE_HEAD = "i自動提前出場觀察日自動提前出場日"
KO_EVENT = r"自動提前出場事件：(.+?)則發生自動提前出場事件。"
MEMORY_PRIOR = "或任何先前的自動提前出場觀察日"
MEMORY_SAME = "無須於同一自動提前出場觀察日"
# FCN_Stepdown（workflow #546）的第二句另一種寫法；投資人須知只有一個範本，FCN 與 Stepdown 的寫法都收
MEMORY_SAME_STEPDOWN = "無須於同一預定交易日或同一自動提前出場觀察期"
MEMORY_SAME_WORDINGS = (MEMORY_SAME, MEMORY_SAME_STEPDOWN)
# 多標的非記憶式：所有標的在同一個觀察日都達標（Issue #344，2026-10-19 確認）
NON_MEMORY_ALL = "所有連結標的於預定自動提前出場觀察日之收盤價高於或等於自動提前出場價"
# 第 9 項 (2) 界限事件（範本規格 §4.4）
KI_AM = "界限事件：若於期末訂價日"
KI_D = "界限事件：若於界限事件觀察期間之任何預定交易日"
KI_D_PERIOD = "界限事件觀察期間：從期初訂價日(含)至期末訂價日(含)"
KI_MATURITY = "若未發生界限事件"
# 第 9 項 (b)、(c) 贖回金額「商品面額x N%」（Issue #319；投資人須知二、2. 同句型）
KO_REDEMPTION = r"「自動提前出場贖回金額」：[^「]*?商品面額x" + PCT
MATURITY_REDEMPTION = r"「到期贖回金額」：[^「]*?商品面額x" + PCT
# 說明文字的幣別字（Issue #319）：到期交付股票時「以X支付剩餘金額」、提前贖回「可能低於100%X投資本金」
REMAINDER_CURRENCY = rf"以({CCY})支付剩餘金額"
PRINCIPAL_CURRENCY = rf"可能低於\d+(?:\.\d+)?%({CCY})投資本金"
INTEREST_CURRENCY = rf"(?:受|當)({CCY})利率"  # 利率風險「受X利率變動所影響，例如當X利率上漲時…當X利率下跌時」
# 價格表（第 9 項 (2)、第 16 項情境）：第 16 項沒有列號，兩張表都以價格切列；表內沒有代碼（第 10 項的代碼依列序
# 對到）。欄序 K → KI → KO，價格後接報價幣別字（可能換行）
PRICE_TABLE = price_table.TableSpec(
    where="第 9 項價格表",
    initial="期初訂價",
    columns=(
        price_table.Column("strike", "執行價"),
        price_table.Column("ki", "下限價", required=False),
        price_table.Column("ko", "自動提前出場價"),
    ),
    anchor="price",
    pct=r"之(\d+(?:\.\d+)?)%",
    pct_label="(期初訂價之X% )",
)
SCENARIO_TABLE = replace(PRICE_TABLE, where="第 16 項情境價格表")


@dataclass(frozen=True)
class ScenarioWording:
    """第 16 項情境分析的寫法（FCN 為預設；CA DACN 的基本假設沒有年化配息率、情境二、三拆成固定與區間累積兩行，
    parsers/ca_dacn.py）。"""

    table_start: str = "(年化配息率為"  # 情境價格表在這段字所在的行之後（去空白比對）
    annual: bool = True  # 基本假設寫「配息率：x%(年化配息率為y%)」（年利率的來源）
    later_coupon: str = ""  # 情境二、三的配息金額行（各組同 `SCENARIO_COUPON`；空字串 → `SCENARIO_COUPON`）
    later_months: bool = True  # 情境二、三「第 1~n 個月」的 n 交給共用情境規則（= 天期）
    annualized: tuple[int, ...] = (1, 2)  # 平均年化報酬率 = 年利率的情境（沒有 Non-Call 時情境一不列入）


@dataclass(frozen=True)
class Variant:
    """同上手其他商品家族說明書（例：parsers/ca_stepdown.py、ca_dacn.py）沿用本讀法時不同的地方：第 9 項與第 16 項價格表
    的欄、記憶式第二句收哪些寫法、第 16 項情境的寫法。和 `ca_variants.Variant`（Super Bull、BEN 第 16 項的寫法）是不同的
    東西。"""

    table: price_table.TableSpec
    memory_same: tuple[str, ...] = (MEMORY_SAME,)
    scenarios: ScenarioWording = ScenarioWording()

    @property
    def scenario_table(self) -> price_table.TableSpec:
        return replace(self.table, where="第 16 項情境價格表")


FCN = Variant(PRICE_TABLE)


def document(lines: Sequence[Line]) -> Document:
    """版面結構；頁底頁碼不算內文。"""
    body = [ln for ln in compat_normalized(lines) if not (ln.y0 >= PAGE_Y and PAGE.match(ln.text.strip()))]
    return Document(body, LAYOUT)


# ---------------------------------------------------------------- 辨識


def name_en_known(name: str) -> bool:
    """英文名稱（去空白）有 FCN 或 FCN_Express 的商品名稱（`NAME_EN_MARKS`）。"""
    return any(squash(mark) in name for mark in NAME_EN_MARKS)


def cover_names(cover_text: str) -> tuple[str | None, str | None]:
    """封面（去空白）的中英文名稱；找不到時為 None。"""
    zh = re.search(r"●商品中文名稱：(.+?)\(ISIN：", cover_text)
    en = re.search(r"●商品英文名稱：(.+?)\(ISIN：", cover_text)
    return (zh[1] if zh else None), (en[1] if en else None)


def fcn_name_problems(zh: str | None, en: str | None) -> list[str]:
    """FCN（含 FCN_Express、FCN_Stepdown）的名稱條件（範本規格 §8 條件 2、3）。"""
    issuer = squash(ISSUER)
    return [
        message
        for ok, message in (
            (
                zh is not None and zh.startswith(issuer) and NAME_ZH_MARK in zh,
                f"封面商品中文名稱不是以「{ISSUER}」開頭或沒有「{NAME_ZH_MARK}」",
            ),
            (
                en is not None and en.startswith(issuer) and name_en_known(en),
                f"封面商品英文名稱不是以「{ISSUER}」開頭或沒有「{'」或「'.join(NAME_EN_MARKS)}」",
            ),
        )
        if not ok
    ]


def detect(
    lines: Sequence[Line], name_problems: Callable[[str | None, str | None], list[str]] = fcn_name_problems
) -> DetectionResult:
    """範本辨識（範本規格 §8）：全部條件成立才是 CA 說明書；名稱條件由 `name_problems`（封面中英文名稱 → 錯訊）決定，
    預設 FCN（CA DACN 另給，parsers/ca_dacn.py）。"""
    doc = document(lines)
    cover = doc.before_chapter1()
    ti = TextIndex(cover)
    head = [squash(x.text) for x in cover[:2]]
    arts = doc.articles(1)
    rest = TextIndex(doc.lines[doc.chapters[6].start :]).text if 6 in doc.chapters else ""
    failed = []
    if not (len(head) == 2 and head[0] == "中文產品說明書" and head[1].startswith("●TDCC商品代號：")):
        failed.append("前兩行不是「中文產品說明書」「● TDCC 商品代號：…」")
    failed += name_problems(*cover_names(ti.text))
    for test, message in (
        (
            all(
                x in ti.text
                for x in ("●發行機構名稱及註冊辦公地點", "●總代理人之名稱、電話及地址：", "●保證機構之名稱及地址：")
            ),
            "封面沒有「發行機構名稱及註冊辦公地點」「總代理人之名稱、電話及地址」「保證機構之名稱及地址」",
        ),
        (
            all(n in doc.chapters for n in CHAPTER_NAMES) and CHAPTER7 in rest,
            "章名不是「第一章、商品基本資料」…「第七章、股權連結商品的額外條款及條件」或七章不完整",
        ),
        (set(range(1, ARTICLES + 1)) <= set(arts), f"第一章條號 1–{ARTICLES} 不連續"),
    ):
        if not test:
            failed.append(message)
    return DetectionResult(not failed, failed, [Evidence.of(x) for x in cover[:2]])


# ---------------------------------------------------------------- 讀出


@dataclass
class CaTermSheet(ParsedTermSheet):
    document: Document


def read(lines: Sequence[Line], variant: Variant = FCN) -> CaTermSheet:
    """讀出標準欄位與 CA 規則需要的專屬資料（範本辨識另由 `detect` 負責，不在這裡重做）；`variant` 是同上手其他商品家族
    讀法不同的地方（預設 FCN）。"""
    doc = document(lines)
    arts = doc.articles(1)
    fields = FieldsBuilder()

    def article(n: int) -> list[Line]:
        return doc.span_lines(arts.get(n))

    _cover(fields, doc.before_chapter1())

    # 第一章
    art1 = article(1)
    fields["name_art1_zh"] = RawText(art1).capture("name_art1_zh", r"1\.\s*商品名稱\s*：\s*(.+?)\s*\(ISIN")
    fields.put("isin_art1", art1, r"1\.商品名稱：.+?" + ISIN)
    fields["issuer_name_ch1"] = RawText(article(3)).capture(
        "issuer_name_ch1", r"3\.\s*發行機構\s*：\s*(.+?)\s*。\s*保證機構名稱"
    )
    art5 = article(5)
    fields.put("currency_art5", art5, rf"5\.計價幣別：({ZH_CCY})\([A-Z]{{3}}\)")
    fields.put("currency_art5_iso", art5, rf"5\.計價幣別：{ZH_CCY}\(([A-Z]{{3}})\)")
    art6 = article(6)
    denom = rf"每單位\(張\)商品面額為([\d,]+)({CCY})\([A-Z]{{3}}\)。"
    fields.put("denomination", art6, denom, number)
    fields["denomination_currency"] = capture_group(art6, denom, 2, "denomination_currency")
    issue = rf"發行價格：每單位\(張\)商品面額的{PCT}，即[\d,]+({CCY})\([A-Z]{{3}}\)"
    fields.put("issue_price_pct", art6, issue, Decimal)
    fields["issue_price_currency"] = capture_group(art6, issue, 2, "issue_price_currency")

    art9 = article(9)
    article9(fields, art9, variant)
    fields["art10_tickers"] = art10_tickers(article(10))
    fields.put("tenor_months", article(13), r"\(1\)商品年期：(\d+)個月", int)
    art13 = article(13)
    fields.put("trade_date", art13, r"\(2\)期初訂價日：" + D, parse_date)
    fields.put("issue_date", art13, r"\(3\)發行日：" + D, parse_date)
    fields.put("final_valuation_date", art13, r"\(4\)期末訂價日：" + D, parse_date)
    fields.put("maturity_date", art13, r"\(5\)到期日：" + D, parse_date)
    fields.update(guaranteed_coupon(article(15)))
    table_fields(fields)
    _schedule(fields)
    _article16(fields, article(16), variant)

    _chapter2(fields, doc)
    _chapter4(fields, doc)
    _occurrences(fields)
    _repeated(fields, doc, article)
    fields["initial_pricing"] = standard_fields.absent(
        "initial_pricing", "說明書沒有寫期初定價方式（開盤價／收盤價／VWAP）"
    )
    fields["underlying_notes"] = underlying_notes(
        doc.lines, NameColumn()
    )  # 連結標的公司介紹：兩欄表：左欄名稱、右欄簡介（Issue #225）
    fields.update(ratings.fields(doc.lines, guarantor=GUARANTOR_RATINGS, issuer_unrated=ISSUER_UNRATED))
    return CaTermSheet(fields.build(), TextIndex(doc.lines), doc)


def _cover(fields: FieldsBuilder, cover: list[Line]) -> None:
    """第 1–2 頁「● 標籤：值」清單與刊印日期。"""
    raw = RawText(cover)
    fields.put("product_code", cover, r"●TDCC商品代號：(\d{12})")
    fields.put("isin", cover, r"●商品中文名稱：.+?" + ISIN)
    fields.put("isin_en", cover, r"●商品英文名稱：.+?" + ISIN)
    fields["name_zh"] = raw.capture("name_zh", r"●\s*商品中文名稱\s*：\s*(.+?)\s*\(ISIN")
    fields["name_en"] = raw.capture("name_en", r"●\s*商品英文名稱\s*：\s*(.+?)\s*\(ISIN")
    fields.put("product_type", cover, r"●商品種類：(.+?)●")
    fields.put("currency_zh", cover, rf"●計價幣別：({ZH_CCY})\([A-Z]{{3}}\)●")
    fields.put("currency_cover_iso", cover, rf"●計價幣別：{ZH_CCY}\(([A-Z]{{3}})\)●")
    fields["issuer_name_cover"] = raw.capture(
        "issuer_name_cover", r"●\s*發行機構名稱及註冊辦公地點\s*(.+?)\s*，\s*註冊辦公地點"
    )
    dist = r"●\s*受託或銷售機構之名稱、電話及地址\s*：\s*(.+?)\s*，\s*電話\s*：\s*(.+?)\s*，\s*地址\s*：\s*(.+?)\s*●"
    fields["distributor_name_cover"] = raw.capture("distributor_name_cover", dist)
    fields["distributor_phone_cover"] = raw.capture("distributor_phone_cover", dist, group=2)
    fields["distributor_address_cover"] = raw.capture("distributor_address_cover", dist, group=3)
    fields.put("approval_date", cover, r"●受託或銷售機構審查通過之日期：" + D, parse_date)
    fields.put("print_date", cover, r"●中文產品說明書刊印日期：" + D, parse_date)


# ---------------------------------------------------------------- 第 9 項：配息表、KO、到期贖回、價格表


ROW = r"(\d{1,2})\|?"


def _rows(text: str, pattern: str) -> list[tuple]:
    """表格的列；期別須從 1 起連續，遇到不連續就停（表後的文字不算列）。"""
    out = []
    for m in re.finditer(pattern, text):
        if int(m[1]) != len(out) + 1:
            break
        out.append(m.groups())
    return out


def article9(fields: FieldsBuilder, art9: list[Line], variant: Variant = FCN) -> None:
    """第 9 項：配息表、KO 觀察寫法與記憶式、價格表、KI 型態、贖回 %（`variant` 決定價格表的欄與記憶式第二句的寫法）。"""
    plain = TextIndex(art9)  # 贖回 %、(a) 舉例的月配息率（Issue #319）
    for name, pattern in (
        ("ko_redemption_pct", KO_REDEMPTION),
        ("maturity_redemption_pct", MATURITY_REDEMPTION),
        ("coupon_note_pct", r"月配息率為" + PCT),
    ):
        fields.put(name, art9, pattern, Decimal)
    p = plain.text.find(FIRST_PERIOD_FULL_COUPON)
    lns = plain.lines_for(p, p + len(FIRST_PERIOD_FULL_COUPON)) if p >= 0 else []
    fields["first_period_full_coupon"] = ParsedField.present("first_period_full_coupon", p >= 0, lns)
    ti = TextIndex(art9, separate_digits=True)
    text = ti.text
    a = text.find("(a)「配息金額」")
    b = text.find("(b)「自動提前出場贖回金額」", a)
    c = text.find("(c)「到期贖回金額」", b)
    e = text.find("(2)連結標的：", c)
    if min(a, b, c, e) < 0:
        note = "第 9 項找不到 (a) 配息金額、(b) 自動提前出場贖回金額、(c) 到期贖回金額或 (2) 連結標的"
        for name in ("coupon_table", "monthly_coupon_pct", "ko_wording", "ko_memory", "ki_type", "underlying_table"):
            fields[name] = ParsedField.missing(name, note)
        return
    _coupon_table(fields, ti, a, b)
    _ko(fields, ti, b, c, variant.memory_same)
    table = price_table.read(
        "underlying_table", table_region(art9, "(2)連結標的：", "投資人請注意：本商品之收益"), variant.table
    )
    fields["underlying_table"] = table
    fields["main_price_table"] = price_table.at("main_price_table", table, variant.table)
    fields["ki_type"] = ki_type(ti, c, e, table)


def _coupon_table(fields: dict[str, ParsedField], ti: TextIndex, a: int, b: int) -> None:
    """配息表（範本規格 §5.2）：KO 每期「i／配息日／配息率」；KO 每日「配息期i／配息期結束日／配息日／配息率」。"""
    text = ti.text[a:b]
    ev = ti.lines_for(a, b)
    daily_head, periodic_head = "配息期i配息期結束日配息日配息率", "i配息日配息率"
    if daily_head in text:
        rows = _rows(text[text.find(daily_head) :], ROW + D + D + PCT)
        value = [
            {"period": int(p), "end": parse_date(x), "payment": parse_date(y), "rate": Decimal(r)}
            for p, x, y, r in rows
        ]
        kind = "D"
    elif periodic_head in text:
        rows = _rows(text[text.find(periodic_head) :], ROW + D + PCT)
        value = [{"period": int(p), "payment": parse_date(y), "rate": Decimal(r)} for p, y, r in rows]
        kind = "P"
    else:
        fields["coupon_table"] = ParsedField.missing("coupon_table", "第 9 項 (a) 找不到配息表")
        fields["monthly_coupon_pct"] = derived("monthly_coupon_pct", fields["coupon_table"])
        return
    if not value or any(None in r.values() for r in value):
        fields["coupon_table"] = ParsedField.invalid("coupon_table", ev, "配息表的列讀不到")
    else:
        fields["coupon_table"] = ParsedField.present("coupon_table", {"kind": kind, "rows": value}, ev)
    table = fields["coupon_table"]
    if table.ok:
        rates = sorted({r["rate"] for r in value})
        fields["monthly_coupon_pct"] = (
            ParsedField.present("monthly_coupon_pct", rates[0], ev)
            if len(rates) == 1
            else ParsedField.ambiguous("monthly_coupon_pct", rates, ev, "配息表各期配息率不同")
        )
    else:
        fields["monthly_coupon_pct"] = derived("monthly_coupon_pct", table)


def _ko(fields: dict[str, ParsedField], ti: TextIndex, b: int, c: int, same: tuple[str, ...]) -> None:
    """(b)：KO 觀察寫法（每日：起始期 k；每期：觀察日表）與記憶式（範本規格 §4.1、§4.2；第二句收 `same` 的寫法）。"""
    text = ti.text[b:c]
    ev = ti.lines_for(b, c)
    daily = list(re.finditer(KO_DAILY, text))
    has_table = KO_TABLE_HEAD in text
    if len(daily) == 1 and not has_table:
        m = daily[0]
        fields["ko_wording"] = ParsedField.present(
            "ko_wording", ("D", first_callable_of(m), []), ti.lines_for(b + m.start(), b + m.end())
        )
    elif has_table and not daily:
        rows = _rows(text[text.find(KO_TABLE_HEAD) :], ROW + D + D)
        ko_rows = [{"i": int(i), "observation": parse_date(x), "autocall": parse_date(y)} for i, x, y in rows]
        if not ko_rows or any(None in r.values() for r in ko_rows):
            fields["ko_wording"] = ParsedField.invalid("ko_wording", ev, "自動提前出場觀察日表的列讀不到")
        else:
            fields["ko_wording"] = ParsedField.present("ko_wording", ("P", None, ko_rows), ev)
    else:
        fields["ko_wording"] = ParsedField.invalid(
            "ko_wording", ev, "第 9 項 (b) 自動提前出場觀察日的寫法缺漏、重複或不在範本規格內"
        )
    events = list(re.finditer(KO_EVENT, text))
    if len(events) != 1:
        fields["ko_memory"] = ParsedField.invalid("ko_memory", ev, "第 9 項 (b) 自動提前出場事件的句型缺漏或重複")
        return
    m = events[0]
    tail = text[
        m.end() : m.end() + 40
    ]  # 「為避免疑義，所有連結標的無須於同一自動提前出場觀察日符合上開條件。」緊接在事件句後
    wording = memory_wording(m[1], tail, same)
    fields["ko_memory_wording"] = ParsedField.present(
        "ko_memory_wording", wording, ti.lines_for(b + m.start(), b + m.end() + (len(tail) if wording.same else 0))
    )
    fields["ko_memory"] = memory_of(fields["ko_memory_wording"])


def first_callable_of(m: re.Match[str]) -> int:
    """`KO_DAILY` 的比對結果 → 第一個可提前出場期 k；自發行日（不含）起觀察為 0（沒有 Non-Call）。"""
    return int(m[1]) if m[1] else 0


class MemoryWording(NamedTuple):
    """自動提前出場事件的記憶式句型：`prior` 有「或任何先前的觀察日」、`same` 有「無須於同一觀察日」、`all_same_day` 整句
    就是多標的非記憶式句「所有連結標的於預定自動提前出場觀察日之收盤價高於或等於自動提前出場價」（Issue #344）。"""

    prior: bool
    same: bool
    all_same_day: bool


def memory_wording(event: str, tail: str, same: Sequence[str] = (MEMORY_SAME,)) -> MemoryWording:
    """自動提前出場事件句（`KO_EVENT` 的第 1 組）與緊接其後的文字 → 記憶式句型；第二句是 `same` 任一種寫法都算。"""
    return MemoryWording(MEMORY_PRIOR in event, any(x in tail for x in same), event.rstrip("，,") == NON_MEMORY_ALL)


def memory_of(wording: ParsedField) -> ParsedField:
    """兩句都有 → 記憶式；兩句都沒有 → 非記憶式；只有一句 → 不合法（多標的又沒有兩句、也不是多標的非記憶式句，
    由規則轉人工覆核）。"""
    if not wording.ok:
        return derived("ko_memory", wording)
    prior, same = wording.value.prior, wording.value.same
    if prior != same:
        note = "自動提前出場事件只寫了「或任何先前的觀察日」與「無須於同一觀察日」其中一句"
        return ParsedField("ko_memory", FieldStatus.INVALID, evidence=list(wording.evidence), note=note)
    return ParsedField("ko_memory", FieldStatus.PRESENT, prior, list(wording.evidence))


def ki_type(ti: TextIndex, c: int, e: int, table: ParsedField) -> ParsedField:
    """界限事件（範本規格 §4.4）：(c) 有「若未發生界限事件」、(2) 有界限事件定義、價格表有下限價欄三者須一致。"""
    text = ti.text
    maturity = KI_MATURITY in text[c:e]
    after = text[e:]
    am, d = after.count(KI_AM), after.count(KI_D)
    period = KI_D_PERIOD in after
    lns = ti.lines_for(c, len(text))
    has_col = table.ok and "ki" in table.value.columns
    if not maturity and am + d == 0 and not period:
        if has_col:
            return ParsedField.invalid("ki_type", lns, "價格表有下限價欄，但第 9 項沒有界限事件")
        return ParsedField.present("ki_type", "none", ti.lines_for(c, e))
    if not maturity or am + d != 1 or (d == 1) != period:
        return ParsedField.invalid(
            "ki_type", lns, "第 9 項到期贖回、界限事件定義與界限事件觀察期間的寫法不一致或不在範本規格內"
        )
    if table.ok and not has_col:
        return ParsedField.invalid("ki_type", lns, "第 9 項有界限事件，但價格表沒有下限價欄")
    anchor = KI_AM if am else KI_D
    p = text.find(anchor, e)
    return ParsedField.present("ki_type", "AM" if am else "D", ti.lines_for(p, p + len(anchor)))


def table_region(lns: list[Line], start_marker: str, end_marker: str) -> list[Line]:
    """價格表的範圍：`start_marker` 那一行之後、`end_marker` 之前（去空白比對）。"""
    ti = TextIndex(lns)
    a = ti.text.find(start_marker)
    b = ti.text.find(end_marker, a + len(start_marker))
    if a < 0 or b < 0:
        return []
    return lns[ti.line_at(a + len(start_marker) - 1) + 1 : ti.line_at(b)]


def art10_tickers(art10: list[Line]) -> ParsedField:
    """第 10 項連結標的資產表的彭博代碼（`ABC UW`），依表上順序。"""
    ti = TextIndex(art10)
    a, b = ti.text.find("連結標的資產："), ti.text.find("相對權重：")
    if a < 0 or b < a:
        return ParsedField.missing("art10_tickers", "第 10 項找不到連結標的資產表")
    lines = join_wrapped_tickers(art10[ti.line_at(a) + 1 : ti.line_at(b)])
    hits = [(ln, TICKER.match(ln.text.strip())) for ln in lines]
    tickers = [(f"{m[1]} {m[2]}", ln) for ln, m in hits if m]
    if not tickers:
        return ParsedField.invalid("art10_tickers", lines, "第 10 項連結標的資產表讀不到彭博代碼")
    return ParsedField.present("art10_tickers", [t for t, _ in tickers], [ln for _, ln in tickers])


def table_fields(fields: dict[str, ParsedField]) -> None:
    """價格表＋第 10 項代碼 → 標準欄位：標的、各標的價格、K／KI／KO %（表頭是唯一來源）。"""
    table, tickers = fields["underlying_table"], fields["art10_tickers"]
    if table.ok and tickers.ok and len(table.value.rows) == len(tickers.value):
        fields["underlyings"] = ParsedField(
            "underlyings", FieldStatus.PRESENT, list(tickers.value), list(tickers.evidence)
        )
        fields["underlying_prices"] = price_table.price_rows(table, tickers.value)
    elif table.ok and tickers.ok:
        note = f"價格表 {len(table.value.rows)} 列，第 10 項連結標的資產表 {len(tickers.value)} 檔，無法依列序對到代碼"
        ev = list(table.evidence) + list(tickers.evidence)
        for key in ("underlyings", "underlying_prices"):
            fields[key] = ParsedField(key, FieldStatus.INVALID, evidence=ev, note=note)
    else:
        bad = table if not table.ok else tickers
        fields["underlyings"] = derived("underlyings", bad)
        fields["underlying_prices"] = derived("underlying_prices", bad)
    # 價格表表頭一定有執行價（price_table 檢查過）；自動提前出場價欄看 `Variant` 的價格表宣告（FCN 一定有；宣告拿掉時
    # KO% 由沿用的範本另讀）；有無下限價欄與界限事件的一致性由 ki_type 檢查
    fields["strike_pct"] = derived("strike_pct", table, table.value.pcts["strike"] if table.ok else None)
    if table.ok and "ko" not in table.value.pcts:
        fields["ko_pct"] = ParsedField.missing("ko_pct", "第 9 項價格表沒有自動提前出場價欄")
    else:
        fields["ko_pct"] = derived("ko_pct", table, table.value.pcts["ko"] if table.ok else None)
    ki = fields["ki_type"]
    if ki.ok and ki.value == "none":
        fields["ki_pct"] = ParsedField(
            "ki_pct", FieldStatus.NOT_APPLICABLE, evidence=list(ki.evidence), note="說明書無 KI（沒有界限事件）"
        )
    else:
        bad = next((p for p in (ki, table) if not p.ok), None)
        fields["ki_pct"] = derived("ki_pct", bad or table, None if bad else table.value.pcts["ki"])


def guaranteed_coupon(art15: list[Line]) -> dict[str, ParsedField]:
    """第 15 項 (4)「最低保證配息率：第一個月／前k個月配息 x%」→ 月數（`guaranteed_coupon_months`）與 x（`guaranteed_coupon_pct`）。"""
    names = ("guaranteed_coupon_months", "guaranteed_coupon_pct")
    ti = TextIndex(art15)
    found = list(ti.finditer(r"\(4\)最低保證配息率：(?:第一個月|前([一二三四五六七八九十]{1,3})個月)配息" + PCT))
    if len(found) != 1:
        note = "第 15 項找不到或有多處「(4) 最低保證配息率：…配息 x%」"
        return {n: ParsedField.missing(n, note) for n in names}
    m = found[0]
    months = CN_NUM.get(m[1]) if m[1] else 1
    lns = ti.lines_for(m.start(), m.end())
    pct = ParsedField.present(names[1], Decimal(m[2]), lns)
    if months is None:
        return {
            names[0]: ParsedField.invalid(names[0], lns, f"最低保證配息率的月數「前{m[1]}個月」無法辨識"),
            names[1]: pct,
        }
    return {names[0]: ParsedField.present(names[0], months, lns), names[1]: pct}


# ---------------------------------------------------------------- KO 排程


SCHEDULE_WHERE = "第 9 項日期表"


def _schedule_table(fields: dict[str, ParsedField]) -> ParsedField:
    """日期表：D 為配息表（觀察日 = 配息期結束日）；P 為配息日表，觀察日取自動提前出場觀察日表裡自動提前出場日 = 該期
    配息日的那一列（對不到的期別沒有觀察日）。表上沒有開始日欄（首期自發行日開始），不查期始日。"""
    wording = fields["ko_wording"]

    def build(value: dict) -> standard_fields.DateTable | ParsedField:
        if value["kind"] == "D":
            return standard_fields.DateTable(SCHEDULE_WHERE, schedule.rows_of(value["rows"], "end"))
        if not wording.ok:
            return wording
        rows = schedule.mapped_rows(value["rows"], wording.value[2] or ())
        return standard_fields.DateTable(SCHEDULE_WHERE, rows)

    return schedule.table_field(fields["coupon_table"], build)


def _schedule(fields: dict[str, ParsedField]) -> None:
    """日期表與提前出場排程（`parsers/schedule.py`，範本規格 §4.1）。

    D：k = 「自第k 個配息期結束日」，比價日為第 k 期與末期的配息期結束日（配息表須是 D 型）。
    P：k = 觀察日表第 1 列自動提前出場日在配息日表的期別（觀察日表的 i 不是期別），各列須依序對到第 k～n 期；
    比價日為每期的觀察日。"""
    wording, table = fields["ko_wording"], fields["coupon_table"]
    fields["schedule_table"] = _schedule_table(fields)
    bad = next((p for p in (wording, table) if not p.ok), None)
    if bad is not None:
        fields.update(schedule.failed(bad))
        return
    kind, k, ko_rows = wording.value
    rows = table.value["rows"]
    ev = list(wording.evidence) + list(table.evidence)
    note = ""
    if kind != table.value["kind"]:
        note = "第 9 項 (b) 的 KO 觀察寫法和配息表的種類不一致（每日型配息表要有「配息期結束日」欄）"
    elif kind == "P":
        period_of = {r["payment"]: r["period"] for r in rows}
        mapped = [period_of.get(r["autocall"]) for r in ko_rows]
        if any(p is None for p in mapped):
            note = "自動提前出場觀察日表的自動提前出場日不在配息日表內"
        elif mapped != list(range(mapped[0], len(rows) + 1)):
            note = f"自動提前出場觀察日表的期別不是第 {mapped[0]} 期到第 {len(rows)} 期連續"
        else:
            k = mapped[0]
    if note:
        fields.update(schedule.invalid(ev, note))
        return
    obs = ParsedField("ko_observation", FieldStatus.PRESENT, kind, list(wording.evidence))
    first = ParsedField("first_callable_period", FieldStatus.PRESENT, k, ev)
    fields.update(
        schedule.autocall_schedule(obs, first, fields["schedule_table"], "end" if kind == "D" else "observation")
    )
    if k == 0:  # 日期表沒有期始日：第一個觀察日由 `with_calendar` 依交易所假日表推算後再排
        fields["autocall_schedule"] = ParsedField.missing(
            "autocall_schedule", f"沒有 Non-Call：{FIRST_OBSERVATION}要依交易所假日表推算"
        )


FIRST_OBSERVATION = "第一個觀察日（發行日後下一個一籃子預定交易日）"


def with_calendar(ts: CaTermSheet, calendar: TradingCalendar) -> CaTermSheet:
    """沒有 Non-Call（k = 0，FCN_Express，workflow #305）：說明書只寫「自發行日(不含)」、日期表沒有期始日，第 1 期比價日
    = 發行日後下一個一籃子預定交易日，依交易所假日表推算後排出提前出場排程；推算不確定（讀不到標的、標的交易所不在
    假日表、超出涵蓋範圍）時排程歧義，轉人工覆核。k ≥ 1 原樣交回。"""
    f = ts.f
    first, issue, uls = f("first_callable_period"), f("issue_date"), f("underlyings")
    if not (first.ok and first.value == 0):
        return ts
    name = "first_observation"
    if not issue.ok:
        date = derived(name, issue)
    else:
        following = calendar.next_trading_day(issue.value, uls.value if uls.ok else None)
        ev = list(issue.evidence)
        date = (
            ParsedField(
                name,
                FieldStatus.AMBIGUOUS,
                evidence=ev,
                candidates=[following.day],
                note=f"{FIRST_OBSERVATION}無法確認：{following.uncertain}",
            )
            if following.uncertain
            else ParsedField(name, FieldStatus.PRESENT, following.day, ev)
        )
    found = schedule.autocall_schedule(f("ko_observation"), first, f("schedule_table"), "end", first_date=date)
    return replace(ts, fields={**ts.fields, "autocall_schedule": found["autocall_schedule"]})


# ---------------------------------------------------------------- 第 16 項情境分析


def _article16(fields: dict[str, ParsedField], art16: list[Line], variant: Variant) -> None:
    """基本假設（天期、面額、配息率與年化配息率）、情境價格表、情境一配息月數（範本規格 §4.9）；寫法依 `variant.scenarios`
    （DACN 基本假設沒有年化配息率：年利率交 absent、基本假設的配息率由 parsers/ca_dacn.py 另讀）。"""
    wording, scenario_spec = variant.scenarios, variant.scenario_table
    ti = TextIndex(art16)
    tenor = capture("scenario_tenor", ti, r"基本假設天期：(\d+)個月", int, whole_match=True)
    denom = rf"每單位面額：([\d,]+)({CCY})初始投資金額"
    denomination = capture("scenario_denomination", ti, denom, number, whole_match=True)
    fields["scenario_denomination_currency"] = capture_group(art16, denom, 2, "scenario_denomination_currency")
    invest = rf"初始投資金額：([\d,]+)({CCY})配息率"
    fields["scenario_investment_currency"] = capture_group(art16, invest, 2, "scenario_investment_currency")
    coupon = r"配息率：" + PCT + r"\(年化配息率為" + PCT + r"\)"
    if wording.annual:
        monthly = capture_group(art16, coupon, 1, "scenario_monthly_pct", Decimal)
        fields["coupon_pa_pct"] = capture_group(art16, coupon, 2, "coupon_pa_pct", Decimal)
    else:
        fields["coupon_pa_pct"] = standard_fields.absent("coupon_pa_pct", "年利率（第 16 項基本假設沒有年化配息率）")
    scenario_table = price_table.read(
        "scenario_table", table_region(art16, wording.table_start, "情境分析一"), scenario_spec
    )
    fields["scenario_reprint_table"] = price_table.at("scenario_reprint_table", scenario_table, scenario_spec)
    # 情境三的執行價不核對（未涵蓋清單 doc.scenario_calculations）
    fields["scenario_prices"] = standard_fields.absent("scenario_prices", "要核對的較差情境價格")
    assumed = [
        ScenarioParam("scenario_tenor", "第 16 項基本假設", tenor),
        ScenarioParam("scenario_denomination", "第 16 項基本假設", denomination),
    ]
    if wording.annual:
        assumed.append(ScenarioParam("scenario_monthly_coupon", "第 16 項基本假設", monthly))
    _scenarios(fields, ti, assumed, wording)
    found = list(
        ti.finditer(
            r"情境分析一：較佳情況假設於第1個自動提前出場觀察日發生自動提前出場事件。[•‧](第1(?:~(\d+))?個月)?配息金額"
        )
    )
    if len(found) == 1:
        m = found[0]
        fields["scenario_first_months"] = ParsedField.present(
            "scenario_first_months", int(m[2]) if m[2] else 1 if m[1] else 0, ti.lines_for(m.start(), m.end())
        )
    else:
        fields["scenario_first_months"] = ParsedField.missing(
            "scenario_first_months",
            "情境分析一找不到或有多處「假設於第1 個自動提前出場觀察日…（第 1(~k) 個月）配息金額」",
        )


SCENARIOS = ("一", "二", "三")
SCENARIO_END = "※請注意"
EQ = "[=＝]"
# 情境的配息金額、贖回金額行：「每單位面額 × x% ＝ 面額 × x% ＝ 金額」（Issue #319：x 兩處與面額是重複寫出的值）
SCENARIO_COUPON = rf"第1(?:~(\d+))?個月配息金額{EQ}每單位面額×{PCT}{EQ}([\d,]+)×{PCT}{EQ}"
# 沒有 Non-Call 時情境一（第 1 個觀察日出場、第一期整期配息）只寫「配息金額」，有的樣本在 % 後多寫「×1」；只核對
# 「每單位面額 × x%」的 x（作業人員 2026-10-28 決定：算式的面額與 %、平均年化報酬率不核對；FCN_Express，workflow #305）
SCENARIO_FIRST_FULL_COUPON = rf"配息金額{EQ}每單位面額×{PCT}(?:×1)?{EQ}"
SCENARIO_REDEMPTION = rf"{{}}{EQ}每單位面額×{PCT}{EQ}([\d,]+)×{PCT}{EQ}"
# 情境一、二（拿回 100% 本金）總報酬率後的「（平均年化報酬率：x%）」：x = 年利率（Issue #228）
SCENARIO_ANNUALIZED = r"平均年化報酬率[:：]" + PCT
# 情境一自動提前出場、情境二到期的贖回金額行 → (情境序號, 句首, 出處清單)；% 對應第 9 項 (b)／(c)
SCENARIO_REDEMPTIONS = (
    (1, "自動提前出場贖回金額", "scenario_ko_redemption_mentions"),
    (2, "到期贖回金額", "scenario_maturity_redemption_mentions"),
)


def _scenarios(
    fields: dict[str, ParsedField], ti: TextIndex, assumed: list[ScenarioParam], wording: ScenarioWording
) -> None:
    """情境分析一～三重複寫出的值（Issue #319，比照 BBVA #305）→ 出處清單，由規則逐處比對正式條款：

    - 共用情境規則的 `scenario_params`（Issue #294）：基本假設 `assumed`，加上配息金額行的配息率兩處（= 配息表配息率）、
      配息金額與贖回金額行代入的面額（= 第 6 項面額；沒有 Non-Call 時情境一配息金額行只核對「每單位面額 × x%」）、情境二、三「第 1~n 個月」的 n（= 天期；情境一的月數另由
      `scenario_first_months` 核對）、情境一、二（拿回 100% 本金）的平均年化報酬率（= 年利率；沒有 Non-Call 時情境一在
      發行日後第一個觀察日出場、整期配息按 1 天年化，不列入，workflow #305）
    - `scenario_ko_redemption_mentions`／`scenario_maturity_redemption_mentions`：贖回金額行的 % 兩處（= 第 9 項 (b)／(c)）
    - `scenario_currencies`：各情境金額旁的幣別（股價、股數與剩餘金額算式所在的行不列入）與情境三「以X支付剩餘金額」

    配息金額、累積配息、股數、剩餘金額、總報酬率與情境三（虧損）的平均年化報酬率不重算；情境三的執行價、收盤價跟著標的走，
    不列入。DACN（`wording`）：情境二、三的配息金額行是「第 1 個月固定配息金額」、配息月數不交（期別另核）、只有情境一核
    平均年化報酬率。
    """
    later = wording.later_coupon or SCENARIO_COUPON
    first = fields["first_callable_period"]
    express = first.ok and first.value == 0
    starts = [ti.text.find(f"情境分析{k}：") for k in SCENARIOS]
    bounds = [*starts, ti.text.find(SCENARIO_END, max(starts))]
    found = all(b >= 0 for b in bounds) and bounds == sorted(bounds)
    lists: dict[str, list[Occurrence]] = {
        name: []
        for name in (
            "scenario_coupon_mentions",
            "scenario_denomination_mentions",
            "scenario_months_mentions",
            "scenario_annualized_mentions",
            "scenario_ko_redemption_mentions",
            "scenario_maturity_redemption_mentions",
            "scenario_currencies",
        )
    }
    for n, k in enumerate(SCENARIOS, start=1):
        where = f"第一章第 16 項情境分析{k}"
        lo, hi = (bounds[n - 1], bounds[n]) if found else (-1, -1)
        full = n == 1 and express
        pattern = SCENARIO_FIRST_FULL_COUPON if full else SCENARIO_COUPON if n == 1 else later
        coupon = _one_match(ti, lo, hi, pattern, f"{where}配息金額行")
        mentions = [
            (
                "scenario_coupon_mentions",
                f"scenario{n}_coupon_pct",
                "scenario_monthly_coupon",
                "配息金額「每單位面額 × x%」",
                1 if full else 2,
                Decimal,
            ),
        ]
        if not full:  # 配息金額算式「面額 × x%」
            mentions += [
                (
                    "scenario_coupon_mentions",
                    f"scenario{n}_coupon_pct_calc",
                    "scenario_monthly_coupon",
                    "配息金額算式「面額 × x%」",
                    4,
                    Decimal,
                ),
                (
                    "scenario_denomination_mentions",
                    f"scenario{n}_coupon_denomination",
                    "scenario_denomination",
                    "配息金額算式",
                    3,
                    number,
                ),
            ]
        if n > 1 and wording.later_months:
            mentions.append(
                (
                    "scenario_months_mentions",
                    f"scenario{n}_months",
                    "scenario_coupon_months",
                    "「第 1~n 個月配息金額」",
                    1,
                    _months,
                )
            )
        for container, field, code, place, group, convert in mentions:
            lists[container].append(Occurrence(field, code, f"{where}{place}", coupon(field, group, convert)))
        if n in wording.annualized and not (n == 1 and express):
            annualized = _one_match(ti, lo, hi, SCENARIO_ANNUALIZED, f"{where}平均年化報酬率")
            field = f"scenario{n}_annualized_pct"
            occ = Occurrence(field, "scenario_annualized_return", where, annualized(field, 1, Decimal))
            lists["scenario_annualized_mentions"].append(occ)
        for m, label, container in SCENARIO_REDEMPTIONS:
            if m != n:
                continue
            line = _one_match(ti, lo, hi, SCENARIO_REDEMPTION.format(label), f"{where}{label}行")
            for field, place, group in (
                (f"scenario{n}_redemption_pct", f"{label}「每單位面額 × x%」", 1),
                (f"scenario{n}_redemption_pct_calc", f"{label}算式「面額 × x%」", 3),
            ):
                lists[container].append(
                    Occurrence(field, "redemption_pct", f"{where}{place}", line(field, group, Decimal))
                )
            field = f"scenario{n}_redemption_denomination"
            lists["scenario_denomination_mentions"].append(
                Occurrence(field, "scenario_denomination", f"{where}{label}算式", line(field, 2, number))
            )
        field = f"scenario{n}_currency"
        if found:
            amounts = money.amounts(ti, money.AMOUNT_THEN_CURRENCY, currency_group=2, start=lo, end=hi)
            occ = money.scenario_occurrence(field, "scenario_currency", where, amounts, ti.lines_for(lo, lo + 1))
        else:
            occ = Occurrence(
                field, "scenario_currency", where, ParsedField.missing(field, "第 16 項找不到情境分析一～三")
            )
        lists["scenario_currencies"].append(occ)
    lo = bounds[2] if found else -1
    lists["scenario_currencies"] += money.currency_words(
        ti.lines_for(lo, bounds[3]) if found else [],
        REMAINDER_CURRENCY,
        "scenario3_remainder_currency",
        "remainder_currency",
        "第一章第 16 項情境分析三「以X支付剩餘金額」",
    )
    params = list(assumed)
    for name, code in SCENARIO_PARAMS.items():
        params += [ScenarioParam(code, f"{occ.where}的", occ.value) for occ in lists.pop(name)]
    fields["scenario_params"] = standard_fields.occurrences("scenario_params", params)
    for name, items in lists.items():
        fields[name] = standard_fields.occurrences(name, items)


# 情境重複寫出的值交給共用情境規則的出處清單 → 出處代號
SCENARIO_PARAMS = {
    "scenario_coupon_mentions": "scenario_monthly_coupon",
    "scenario_denomination_mentions": "scenario_denomination",
    "scenario_months_mentions": "scenario_coupon_months",
    "scenario_annualized_mentions": "scenario_annualized_return",
}


def _months(x: str | None) -> int:
    """「第1~n個月」的 n；只寫「第1個月」時為 1。"""
    return int(x) if x else 1


def _one_match(ti: TextIndex, lo: int, hi: int, pattern: str, what: str) -> Callable[[str, int, Callable], ParsedField]:
    """`ti.text[lo:hi]` 內 `pattern` 恰好一處時，`get(name, group, convert)` 交出該組的值；沒有或有多處時每組都轉人工覆核。"""
    hits = [m for m in ti.finditer(pattern) if lo <= m.start() < hi] if lo >= 0 else []
    lns = [ln for m in hits for ln in ti.lines_for(m.start(), m.end())]

    def get(name: str, group: int, convert: Callable) -> ParsedField:
        if len(hits) != 1:
            note = f"{what}找不到已知寫法" if not hits else f"{what}有 {len(hits)} 處"
            return ParsedField.missing(name, note) if not hits else ParsedField.invalid(name, lns, note)
        try:
            return ParsedField.present(name, convert(hits[0][group]), lns)
        except (ValueError, TypeError, ArithmeticError):
            return ParsedField.invalid(name, lns, f"{what}「{hits[0][group]}」無法辨識")

    return get


# ---------------------------------------------------------------- 第二章、第四章


def _chapter2(fields: dict[str, ParsedField], doc: Document) -> None:
    ch2 = doc.articles(2)
    raw1 = RawText(doc.span_lines(ch2.get(1)))
    fields["issuer_name_ch2"] = raw1.capture("issuer_name_ch2", r"\(1\)\s*事業名稱\s*[:：]\s*(.+?)\s*\(2\)\s*設立日期")
    raw3 = RawText(doc.span_lines(ch2.get(3)))
    trustee = (
        r"\(5\)\s*受託或銷售機構\s*[:：]\s*\(a\)\s*事業名稱\s*[:：]\s*(.+?)\s*\(b\)\s*設立日期.*?\(c\)\s*營業所在地\s*[:：]\s*(.+?)"
        r"\s*\(d\)\s*負責人姓名\s*[:：]\s*(.+?)\s*\(6\)"
    )
    fields["distributor_name_ch2"] = raw3.capture("distributor_name_ch2", trustee)
    fields["distributor_address_ch2"] = raw3.capture("distributor_address_ch2", trustee, group=2)
    fields["chairman"] = raw3.capture("chairman", trustee, group=3)


def _chapter4(fields: FieldsBuilder, doc: Document) -> None:
    ch4 = doc.articles(4)

    def art(n: int) -> list[Line]:
        return doc.span_lines(ch4.get(n))

    fields.put("subscription_start", art(1), r"◎開始受理申購日期：" + D, parse_date)
    fields.put("subscription_end", art(1), r"◎結束受理申購日期：" + D, parse_date)
    fees = art(2)  # 表後的「附註：分銷費用…」換行後可能有一行以「分銷費用」開頭，不算費用項目
    fields.update(fee_rates(fees[: next((i for i, ln in enumerate(fees) if squash(ln.text).startswith("附註")), None)]))
    unit = r"\(相當於一單位\(張\)商品\)"
    for name, lns, pattern in (
        ("minimum_subscription", art(4), rf"最低申購金額：([\d,]+)({CCY}){unit}"),
        ("minimum_additional", art(4), rf"最低累加申購金額：商品面額([\d,]+)({CCY}){unit}"),
        ("minimum_redemption", art(8), rf"不得小於([\d,]+)({CCY}){unit}"),
    ):
        fields[name] = capture_group(lns, pattern, 1, name, number)
        fields[f"{name}_currency"] = capture_group(lns, pattern, 2, f"{name}_currency")


# ---------------------------------------------------------------- 出處清單


# 寫受託機構名稱的其他地方（Issue #319，比照投資人須知 #306）：(欄位, 位置, pattern)。第三章 6.(4) 第三處
# 「…依法不得承諾擔保」多「綜合」，依 #274 第 5 題特例放行，不列入
COVER_WARNING_NAMES = (
    ("distributor_name_w4a", "封面警語 4「本商品雖經…審查」", r"本商品雖經(.+?)審查"),
    ("distributor_name_w4b", "封面警語 4「…不負本商品投資盈虧之責」", r"之價值，(.+?)不負本商品投資盈虧之責"),
    ("distributor_name_w4c", "封面警語 4「…依法不得承諾擔保」", r"盈虧之責。(.+?)依法不得承諾"),
    ("distributor_name_w5", "封面警語 5「而非由…所保證」", r"而非由(.+?)所保證"),
    ("distributor_name_w6", "封面警語 6「(即…)負責」", r"受託或銷售機構[(（]即(.+?)[)）]負責外"),
)
CH3_WARNING_NAMES = (
    ("distributor_name_ch3_w4a", "第三章 6.(4)「本商品雖經…審查」", r"本商品雖經(.+?)審查"),
    ("distributor_name_ch3_w4b", "第三章 6.(4)「…不負本商品投資盈虧之責」", r"之價值，(.+?)不負本商品投資盈虧之責"),
    ("distributor_name_ch3_w5", "第三章 6.(5)「而非由…所保證」", r"而非由(.+?)所保證"),
)
STRUCTURE_NAMES = (
    (
        "distributor_name_structure_osu",
        "第二章 4. 交易架構（OSU）「投資人透過與…之受託買賣關係」",
        r"受託買賣時：本商品由發行機構發行，投資人透過與(.+?)之受託買賣關係",
    ),
    (
        "distributor_name_structure",
        "第二章 4. 交易架構「投資人透過與…之受託買賣關係」",
        r"總代理人為發行機構之總代理人。投資人透過與(.+?)之受託買賣關係",
    ),
)


def _occurrences(fields: FieldsBuilder) -> None:
    fields.occur("minimum_subscription", "第四章第 4 項最低申購金額")
    fields.occur("minimum_additional", "第四章第 4 項最低累加申購金額")
    fields.occur("minimum_redemption", "第四章第 8 項最低贖回金額")
    fields.occur("subscription_start", "第四章第 1 項開始受理申購日期")
    fields.occur("subscription_end", "第四章第 1 項結束受理申購日期")
    fields.occur("print_date", "第 2 頁中文產品說明書刊印日期")
    fields.update(
        standard_fields.absent_all(
            [x for x in standard_fields.DISTRIBUTOR_OTHERS if x != "distributor_names_others"],
            "受託機構地址、負責人的其他出處",
        )
    )
    # 金額旁的幣別字（Issue #170）：價格表幣別字（標的報價幣別）、情境三股價與股數算式不列入
    fields.occur("denomination_currency", "第一章第 6 項商品面額")
    fields.occur("issue_price_currency", "第一章第 6 項發行價格", code="issue_price_amount_currency")
    fields.occur("minimum_subscription_currency", "第四章第 4 項最低申購金額")
    fields.occur("minimum_additional_currency", "第四章第 4 項最低累加申購金額")
    fields.occur("minimum_redemption_currency", "第四章第 8 項最低贖回金額")
    fields.occur("scenario_denomination_currency", "第一章第 16 項基本假設每單位面額")
    fields.occur("scenario_investment_currency", "第一章第 16 項基本假設初始投資金額")
    fields.add(*fields["scenario_currencies"].value)


def _repeated(fields: FieldsBuilder, doc: Document, article: Callable[[int], list[Line]]) -> None:
    """說明文字的幣別字併入 `currency_others`；警語與交易架構的受託機構名稱 → `distributor_names_others`（Issue #319）。"""
    words = money.currency_words
    ch3, ch4 = doc.articles(3), doc.articles(4)
    principal = "可能低於100%X投資本金"
    wording = (
        *words(
            article(9),
            REMAINDER_CURRENCY,
            "redemption_currency",
            "remainder_currency",
            "第一章第 9 項 (c)「以X支付剩餘金額」",
        ),
        *words(
            article(15),
            PRINCIPAL_CURRENCY,
            "principal_currency_art15",
            "principal_currency",
            f"第一章第 15 項「{principal}」",
        ),
        *words(
            doc.chapter_lines(3),
            INTEREST_CURRENCY,
            "interest_rate_currency",
            "interest_rate_currency",
            "第三章 1.(3) 利率風險",
        ),
        *words(
            doc.chapter_lines(3),
            rf"直接導致({CCY})投資本金損失之虞",
            "risk_principal_currency",
            "principal_currency",
            "第三章 3.、4.「直接導致X投資本金損失之虞」",
        ),
        *words(
            doc.span_lines(ch4.get(9)),
            PRINCIPAL_CURRENCY,
            "principal_currency_ch4",
            "principal_currency",
            f"第四章 9.「{principal}」",
        ),
    )
    fields.add(*wording)
    names = [
        Occurrence(field, code, where, capture(field, TextIndex(lns), pattern))
        for lns, code, specs in (
            (doc.before_chapter1(), "distributor_name_warning", COVER_WARNING_NAMES),
            (doc.span_lines(ch3.get(6)), "distributor_name_warning", CH3_WARNING_NAMES),
            (doc.span_lines(doc.articles(2).get(4)), "distributor_name_structure", STRUCTURE_NAMES),
        )
        for field, where, pattern in specs
    ]
    fields["distributor_names_others"] = standard_fields.occurrences("distributor_names_others", names)

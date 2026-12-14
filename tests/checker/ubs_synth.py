"""UBS 合成說明書（docs/checker/templates/ubs-zh-product-description.md）；商品、標的與價格皆虛構。

只用 tests/checker/pdf_writer.py 排版：第 1 頁「中文產品說明書」、項號「一、」～「十二、」（x 36，值跨行時接在 x 60）、警語 1.～10.、
刊印日期；之後段名單獨一行（商品基本資料、相關機構事業概況、商品風險揭露、投資風險警語、一般交易事項、特別記載事項），
段內項號「一、」起重新起算。每頁頁底「第N頁，共M頁」。價格表（商品基本資料八、十五）表頭一格拆成兩行（欄名、
「（即期初價格的X%）」），欄序 K → KI → KO；價格後接標的報價幣別字。改字製造錯誤用 `edits`（tests/checker/pdf_writer.py 的
`Edit`），段落代號：`ts.cover`（第 1～2 頁）、`ts.warn`（第 1 頁警語）、商品基本資料各項 `ts.art{n}`（配息表
`ts.art8.coupon`、價格表 `ts.art8.table`、第九項標的表 `ts.art9.table`、情境價格表 `ts.art15.table`）、`ts.org`
（相關機構事業概況）、`ts.risk`、`ts.warnings`（投資風險警語段）、`ts.general`（一般交易事項）、`ts.special`。
投資人須知（docs/checker/templates/ubs-zh-iis.md）：`build_pdf` 旁邊另寫一份 `_IIS.pdf`（`iis=False` 時不寫），`edits` 兩份都套用；
段落代號 `iis.cover`、`iis.warn`、`iis.org`（相關機構）、`iis.summary`（商品簡介）、`iis.fees`、`iis.rest`。
DACN（`DacnSpec`，docs/checker/templates/ubs-zh-dacn.md、ubs-zh-dacn-iis.md，#549）：同一套排版，名稱改樣板 `product_names.DACN`、
八配息表公式改 `對應的配息金額=固定（變動）配息率 x 每單位面額`、八與十五多區間累計配息的固定寫法與 `區間下限價` 欄（表頭一格
兩行、逐格寫出，同真實樣本的擷取順序）、十四寫到期最低保證配息率、十五情境改 DACN 算式；投資人須知的收益分配事項寫保證期數。
段落代號相同；十四是 `ts.art14`。參考條件表 Product 填 `DACN`、配息門檻(%) 同區間下限價 %。
FCN_Stepdown（`StepdownSpec`，docs/checker/templates/ubs-zh-stepdown.md，workflow #641）：八與十五的價格表沒有 KO 欄，八的
「提前出場觀察日」句後接每期 KO 表（段落代號 `ts.art8.kotable`；表頭 `提前出場觀察日｜提前出場價`，第 n 列 = 第 n 個配息觀察
期間、`期初價格之N.NN%`，KO% 每期降 `step`）。投資人須知和 FCN 相同。參考條件表 Product 填 `FCN_Stepdown`、KO降幅(%) = `step`。
真實文件每頁的私用區字元 U+F020 合成字型畫不出來，改由 tests/checker/test_iis_ubs.py 直接以擷取後的行測刪除（說明書與投資人須知
共用 `parsers.ubs.clean_lines`）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from fcn_checker.name_template import split
from harness import STANDARD, SynthChecks, iis_path
from pdf_writer import FONT, Edit, FlowDoc, FlowLayout, require_used, text_width
from reference_synth import (
    FITCH,
    MOODYS,
    PRICING,
    SP,
    STEPDOWN_HEADERS,
    STEPDOWN_PRODUCT,
    UL,
    ProductSpec,
    Ratings,
    price,
    reference_row,
    set_dacn,
    weekday_on_or_after,
    write_notes,
)

NAME = STANDARD["issuer"]["ubs"]["product_name"]
DACN_NAME = STANDARD["issuer"]["ubs"]["product_names"]["DACN"]
WARNING = STANDARD["issuer"]["ubs"]["fixed_warning"]
ISSUER = STANDARD["issuer"]["ubs"]["issuer_name"]
RATING_NAMES = {MOODYS: "穆迪（Moody's）", SP: "標準普爾（Standard & Poor's）", FITCH: "惠譽（Fitch Ratings）"}


def ratings_text(r: Ratings, *, iis: bool = False) -> str:
    """發行機構評等（#240）：說明書 `穆迪（Moody's）Aa2/標準普爾（…）A+/惠譽（…）AA`；投資人須知以「，」分隔、標普寫「為A+」。"""
    parts = [f"{RATING_NAMES[a]}{'為' if iis and a == SP else ''}{v}" for a, v in r.stated(MOODYS, SP, FITCH)]
    return ("，" if iis else "/").join(parts)


PRODUCT_TYPE = STANDARD["issuer"]["ubs"]["product_type"]
DIST = STANDARD["distributor"]
PHONE = "+886-2-5556-1313"  # 受託機構電話的國際寫法（審查標準 phone_equivalents）
ISIN = "XS1999900092"
APPROVAL = dt.date(2026, 11, 26)
Q4 = Decimal("0.0001")
TICKERS = {
    "US": ("ZUA UW", "ZUB UN", "ZUC UW", "ZUD UN", "ZUE UW"),
    "JT": ("7301 JT", "7302 JT", "7303 JT", "7304 JT", "7305 JT"),
}
EXCHANGE = {
    "UN": "紐約證券交易所及其繼承者(如有)",
    "UW": "那斯達克證券交易所及其繼承者(如有)",
    "JT": "東京證券交易所及其繼承者(如有)",
}
QUOTE = {"US": "美元", "JT": "日圓"}  # 標的報價幣別
NAME_SUFFIX_EN = (
    "（Non Principal Guaranteed, Unsecured and Non-guaranteed）"  # 英文名稱可有可無的後綴（OOS 樣本，#475）
)
RIGHTS_ITEM = (
    "• 與投資人有關之發行機構、總代理人及受託機構之權利、義務及責任-根據產品說明書說明，發行機構將支付贖回款項。"
)
CN = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
ZH_NUM = (
    "一 二 三 四 五 六 七 八 九 十 十一 十二 十三 十四 十五 十六 十七 十八 十九 二十 二十一 二十二 二十三 二十四 二十五 二十六"
).split()


def underlyings(count: int, market: str, long_name: bool = False) -> tuple[UL, ...]:
    """UBS 合成文件的標的：美股期初價 100n + 0.45，日股 1000n + 500（說明書一律 4 位小數）；`long_name` 時第 1 檔名稱
    長到價格表裡要拆兩行（真實樣本：`甲乙丙半導體公` ／ `司`）。"""
    out = []
    for i in range(1, count + 1):
        ticker = TICKERS[market][i - 1]
        initial = Decimal(1000 * i + 500) if market == "JT" else Decimal(100 * i) + Decimal("0.45")
        name = f"虛構控股{CN[i - 1]}半導體股份有限公司" if long_name and i == 1 else f"虛構控股{CN[i - 1]}公司"
        out.append(UL(name, EXCHANGE[ticker.split()[1]], ticker, initial))
    return tuple(out)


@dataclass
class Spec(ProductSpec):
    """UBS 合成說明書的規格：商品規格加上 UBS 專屬的文件選項。預設值下說明書與參考條件表列完全一致。

    標的由 `count`、`market` 產生、最終比價日與到期日由配息表推得：`underlyings`、`final_date`、`maturity_date` 不能直接給。
    """

    issuer: str = "UBS"
    product_code: str = "092199990001"
    ko_obs: str = "D"  # D 每日（配息觀察期間表）／P 每期（配息觀察日表）
    ki: str = "none"  # none／D／P／AM
    tenor: int = 6
    first_callable: int = 1
    memory: bool = True
    annual: Decimal = Decimal("12.00")
    strike: Decimal = Decimal("70.00")
    ko: Decimal = Decimal("100.00")
    ki_pct: Decimal = Decimal("60.00")
    final_date: dt.date = field(init=False)
    maturity_date: dt.date = field(init=False)
    underlyings: tuple[UL, ...] = field(init=False)
    count: int = 3  # 標的數
    market: str = "US"  # 標的市場：US 美股、JT 日股
    pricing: str = "close"  # 參考條件表期初定價（說明書沒寫）
    approval: dt.date = APPROVAL
    iis_pages: int = 4
    trustee_label: str = "受託機構"  # 第 1 頁商品代號與受託機構名稱的標籤（新版另有「受託機構/銷售機構」）
    issue_price_amount: bool = True  # 發行價格「100%，即X幣別」；False 寫「每單位面額之100%」（沒有金額）
    ko_pct_in_clause: bool = False  # 非記憶式多標的的 KO 條款寫出「提前出場價（即期初價格的Y%）」
    long_name: bool = False  # 第 1 檔標的名稱在價格表拆兩行
    name_suffix_en: str = ""  # 英文名稱結尾多寫的一段（OOS 樣本 `NAME_SUFFIX_EN`，workflow #475）
    table_lead: str = "其中："  # 八價格表前一行；OOS 樣本也有沒有冒號的「其中」（workflow #712）

    def __post_init__(self) -> None:
        self.underlyings = underlyings(self.count, self.market, self.long_name)
        self.final_date = self.ends[-1]
        self.maturity_date = self.payments[-1]

    @property
    def ends(self) -> list[dt.date]:
        """各期配息觀察日（KO 每期）／配息觀察期間結束日（KO 每日）：每月 9 日，遇週末順延。"""
        return [weekday_on_or_after(dt.date(2030 + j // 12, j % 12 + 1, 9)) for j in range(1, self.tenor + 1)]

    @property
    def starts(self) -> list[dt.date]:
        """KO 每日型配息觀察期間開始日：第 1 期是發行日後的平日，之後是上一期結束日的下一個平日。"""
        first = weekday_on_or_after(self.issue_date + dt.timedelta(days=1))
        return [first] + [weekday_on_or_after(d + dt.timedelta(days=1)) for d in self.ends[:-1]]

    @property
    def payments(self) -> list[dt.date]:
        return [weekday_on_or_after(d + dt.timedelta(days=3)) for d in self.ends]

    @property
    def monthly(self) -> Decimal:
        return (self.annual / 12).quantize(Q4, ROUND_HALF_UP)

    @property
    def names(self) -> dict[str, Any]:
        """審查標準的商品名稱樣板（DACN 換成 `product_names.DACN`）。"""
        return NAME

    def flags(self, lang: str) -> dict[str, str]:
        return {
            f"ko_observation_{lang}": self.names[f"{'daily' if self.ko_obs == 'D' else 'periodic'}_{lang}"],
            f"memory_{lang}": self.names[f"memory_{lang}"] if self.memory else "",
            f"ki_{lang}": NAME[f"ki_{lang}"] if self.ki != "none" else "",
        }

    @property
    def name_zh(self) -> str:
        return self.names["zh"].format(**self.flags("zh"))

    @property
    def name_en(self) -> str:
        return split(self.names["en"]).body.format(**self.flags("en")) + self.name_suffix_en  # 樣板結尾的 […] 不寫出

    @staticmethod
    def date(d: dt.date) -> str:
        return f"{d.year} 年{d.month} 月{d.day} 日"

    def money(self, units: int = 1) -> str:
        return f"{Decimal(self.denom * units):,.2f} {self.currency_zh}"

    @property
    def quote(self) -> str:
        return QUOTE[self.market]

    @property
    def print_date(self) -> dt.date:
        return self.trade_date + dt.timedelta(days=1)

    @property
    def cross(self) -> bool:
        """承作幣別和標的報價幣別不同（跨幣別商品）。"""
        return self.quote != self.currency_zh

    def amount(self, value: Decimal) -> str:
        return f"{value:,.2f} {self.currency_zh}"

    @property
    def basket(self) -> str:
        return "連結標的股票" if self.count == 1 else "籃子中連結標的股票"


@dataclass
class DacnSpec(Spec):
    """UBS DACN 合成規格（docs/checker/templates/ubs-zh-dacn.md、ubs-zh-dacn-iis.md，#549）：預設照樣本型態（美元、多標的、
    KO 每日觀察＋記憶式、無 KI、配息表保證 1 期 = Non-Call 1）。`barrier` 是配息門檻 %（八、十五價格表區間下限價欄與參考條件表
    「配息門檻(%)」；None → 同轉換價）；`fixed_periods` 是配息表寫「固定配息率」的期數（None → 同 Non-Call）；`art14` 是十四
    「到期最低保證配息率：…個月有固定配息」與投資人須知收益分配事項的期數字樣；`nt_scope` 是 nt 定義的計息範圍（`all`：
    `所有連結標的股票收盤價皆…`；`single`：單一標的的 `連結標的股票收盤價…`）。名稱多標的寫 `一籃子`／`（Laggard）`。
    """

    product_code: str = "092199990002"
    barrier: Decimal | None = None
    fixed_periods: int | None = None
    art14: str = "第一"
    nt_scope: str = "all"

    @property
    def barrier_value(self) -> Decimal:
        return self.strike if self.barrier is None else self.barrier

    @property
    def g(self) -> int:
        return self.first_callable if self.fixed_periods is None else self.fixed_periods

    @property
    def names(self) -> dict[str, Any]:
        return DACN_NAME

    def flags(self, lang: str) -> dict[str, str]:
        return super().flags(lang) | {f"underlying_{lang}": DACN_NAME[f"basket_{lang}"] if self.count > 1 else ""}


@dataclass
class StepdownSpec(Spec):
    """UBS FCN_Stepdown 合成規格（workflow #641）：預設照樣本的型態（KO 每日＋記憶式、Non-Call 1、KI 期末觀察、多標的、美元），
    天期、起始 KO% 與降幅是樣本沒有的組合。

    `base` 是每期 KO 格的基準價寫法（`期初價格`；`目標價格` 是說明書沒有定義的另一種寫法，範本不支援）；`ko_pcts` 直接指定
    每期 KO 表各列的 KO%（不是固定降幅的反例）；`ko_rows` 每期 KO 表的列數（None → 天期）；`ko_numbers` 各列的期別（None →
    1 起連續）；`ko_head` 寫不寫表頭；`art8_ko_column` 價格表仍有 KO 欄（反例）。"""

    product_code: str = "092199990003"
    ki: str = "AM"
    tenor: int = 6
    ko: Decimal = Decimal("104.00")
    step: Decimal = Decimal("1.50")
    base: str = "期初價格"
    ko_pcts: tuple[Decimal, ...] | None = None
    ko_rows: int | None = None
    ko_numbers: tuple[int, ...] | None = None
    ko_head: bool = True
    art8_ko_column: bool = False

    def ko_at(self, period: int) -> Decimal:
        """每期 KO 表第 `period` 列的 KO%（第 1 列 = KO 第 1 期 = `ko`）。"""
        if self.ko_pcts is not None:
            return self.ko_pcts[period - 1]
        return self.ko - self.step * (period - 1)


LAYOUT = FlowLayout(right=560, indent=18)


def _heading(d: FlowDoc, name: str, section: str) -> None:
    """段名單獨一行（新頁）。"""
    d.w.new_page()
    d.section = section
    d.w.line(36, name, size=14, gap=22)


def _item(d: FlowDoc, n: int, text: str) -> None:
    """段內項號「一、」…（x 36）。"""
    d.text(36, f"{ZH_NUM[n - 1]}、{text}", 60)


def _warnings(doc: str = "本中文產品說明書") -> list[str]:
    """第 1 頁警語 1.～10.：1. 為固定警語。"""
    return [
        WARNING,
        "本商品係複雜的金融商品，必須經過符合資格的人員解說後再進行投資。",
        "本商品並非存款，投資不受存款保險之保障，最大損失為全部本金及利息/收益。",
        f"本商品雖經{DIST['name']}(受託機構)審查，並不代表證實申請事項或保證該境外結構型商品之價值，且{DIST['name']}(受託機構)不負本商品投資盈虧之責。"
        f"{DIST['name']}(受託機構)依法不得承諾擔保投資本金或最低收益率。",
        f"本商品持有期間如有保證配息收益或保證保本率，係由{ISSUER}經由倫敦分行(發行機構)提供，而非由{DIST['name']}(受託機構)所保證。",
        f"{doc}之內容如有虛偽或隱匿之情事者，除產品風險等級、受託對象、受託機構收取之費用及由受託機構另行訂定/提供者，"
        f"係由{DIST['name']}(受託機構)負責外，其餘內容應由虛構商虛構銀行台北分行(發行人)及其負責人依法負責。",
        "發行機構(之發行分行)有權在其註冊地(英國)的法律規定下發行本商品，於中華民國境內受託買賣。",
        "投資人對本商品所列的標的資產、證券、指數、貨幣、交換、或商品項目，不享有任何利益或權利。",
        "投資人未清楚瞭解中文產品說明書、受託契約條款及所有銷售文件內容前，請勿於相關文件簽名或蓋章。",
        "受託機構應提供專業投資人及OSU 客戶相關契約審閱期間，其審閱期間不得低於三日。",
    ]


def _fee_table(d: FlowDoc, x0: float = 36) -> None:
    """費用表：表頭「費率（百分比）」一行，其他欄表頭與它同一行；分銷費用沒有子列。"""
    w = d.w
    w.need(40)
    top = w.y
    for x, t in (
        (x0 + 43, "費用項目"),
        (x0 + 150, "費率（百分比）"),
        (x0 + 246, "收取時點"),
        (x0 + 359, "收取方式"),
        (x0 + 478, "收取人"),
    ):
        w.put(x, top, t, size=9)
    w.y = top + 18
    for cells in (
        [(x0 + 5, "申購費用"), (x0 + 140, "申購價金的 0%~5%"), (x0 + 230, "投資人向受託")],
        [(x0 + 5, "提前贖回費用"), (x0 + 140, "投資人提前贖回價金的"), (x0 + 230, "投資人向受託")],
        [(x0 + 140, "0%~5%")],
        [(x0 + 5, "管理費用（信託管理費"), (x0 + 140, "無"), (x0 + 230, "不適用")],
        [(x0 + 5, "分銷費用（如屬發行機"), (x0 + 140, "申購價金的 0%~5%"), (x0 + 230, "於本商品發行時")],
        [(x0 + 5, "保費費用"), (x0 + 140, "不適用"), (x0 + 230, "不適用")],
        [(x0 + 5, "解約費用"), (x0 + 140, "不適用"), (x0 + 230, "不適用")],
        [(x0 + 5, "其他費用"), (x0 + 140, "無"), (x0 + 230, "不適用")],
    ):
        w.row([(x, t) for x, t in cells], gap=15, size=9)
    d.text(x0, "附註：通路服務費係由投資人負擔，投資人同意其列為受託機構之報酬。")


# ---------------------------------------------------------------- 說明書


def _cover(d: FlowDoc, s: Spec) -> None:
    w = d.w
    w.line(216, "中文產品說明書", size=14, gap=22)
    label = s.trustee_label
    _item(d, 1, f"商品代號：TDCC 商品代號為{s.product_code}，{label}商品代號為{s.product_code}。")
    d.text(60, f"商品中文名稱：{s.name_zh}（下稱“本商品”）。")
    _item(d, 2, f"商品英文名稱：{s.name_en}")
    _item(d, 3, f"商品種類：{PRODUCT_TYPE}。")
    _item(d, 4, f"發行機構：{ISSUER}（下稱“瑞士銀行”或“瑞銀”），經由瑞士境外之倫敦分行發行。")
    d.text(60, "發行機構（之發行分行）註冊地：英國；商品註冊地 : 專業投資人及OSU 客戶不適用。")
    _item(d, 5, f"計價幣別：{s.currency_zh}。")
    _item(d, 6, "發行人（即依「境外結構型商品管理規則」所定義之發行機構在台分行）名稱：虛構商虛構銀行台北分行")
    d.text(60, "發行人電話/地址：+886-2-0000-0000；地址：台北市虛構路1 號。")
    _item(d, 7, f"{label}名稱：{DIST['name']}；電話：{PHONE}；地址：{DIST['address']}(營業活動所在地)")
    _item(d, 8, "公會審查通過之日期及文號：專業投資人及OSU 客戶不適用。")
    _item(d, 9, f"{s.date(s.approval)}經受託機構({DIST['name']})審查通過。")
    _item(d, 10, "投資風險警語：")
    d.section = "warn"
    for k, t in enumerate(_warnings(), 1):
        d.text(36, f"{k}. {t}", 54)
    d.section = "cover"
    _item(d, 11, "投資人應詳閱本產品說明書之內容，並應注意本商品之風險事項。（請參閱本產品說明書8 至9 頁）")
    _item(d, 12, f"本產品說明書刋印日期：{s.date(s.print_date)}刋印。")


HEAD_X = {"name": 110, "initial": 215, "strike": 300, "ki": 395, "ko": 500}


def _price_table(d: FlowDoc, s: Spec) -> None:
    """價格表：表頭兩行（「轉換價（即期初價格的」、「X%）」），「期初價格」在兩行之間；欄序 K → KI → KO；
    每檔一列，價格後接報價幣別字。DACN 另見 `_dacn_price_table`。"""
    if isinstance(s, DacnSpec):
        _dacn_price_table(d, s)
        return
    cols = [("strike", "轉換價", s.strike)]
    if s.ki != "none":
        cols.append(("ki", "下限價", s.ki_pct))
    if not isinstance(s, StepdownSpec) or s.art8_ko_column:  # Stepdown 沒有 KO 欄（workflow #641）
        cols.append(("ko", "提前出場價", s.ko))
    x = dict(HEAD_X)
    d.w.need(50 + 18 * s.count)
    d.centered_row([(x["name"], s.basket[:6]), *[(x[c], f"{t}（即期初價格的") for c, t, _ in cols]], gap=8)
    d.centered_row([(x["initial"], "期初價格")], gap=8)
    d.centered_row([(x["name"], s.basket[6:] + "名稱"), *[(x[c], f"{p}%）") for c, _, p in cols]], gap=16)
    for u in s.underlyings:
        prices = [u.initial] + [price(u.initial, p) for _, _, p in cols]
        cells = [
            (cx, f"{v:,.4f} {s.quote}")
            for cx, v in zip([x["initial"], *[x[c] for c, _, _ in cols]], prices, strict=True)
        ]
        if len(u.name) > 8:  # 名稱拆兩行，價格垂直置中在兩行之間
            d.w.need(28)
            top, cut = d.w.y, 8
            for dy, part in ((0, u.name[:cut]), (11, u.name[cut:])):
                d.w.put(x["name"] - text_width(part, 8) / 2, top + dy, part, 8)
            d.w.y = top + 5.5
            d.centered_row(cells, gap=22.5)
            continue
        d.centered_row([(x["name"], u.name), *cells], gap=16)


DACN_X = {"name": 105, "initial": 195, "barrier": 290, "strike": 390, "ko": 495}


def _dacn_price_table(d: FlowDoc, s: DacnSpec) -> None:
    """DACN 價格表（範本規格 §5.1）：欄序 區間下限價 → 轉換價 → 提前出場價，沒有下限價欄；表頭每格兩行（`區間下限價（即期初價`
    ／`格的X%）`），逐格寫出（真實樣本的擷取順序是一格一格）。"""
    cols = [("barrier", "區間下限價", s.barrier_value), ("strike", "轉換價", s.strike), ("ko", "提前出場價", s.ko)]
    w, size = d.w, LAYOUT.table_size
    w.need(50 + 18 * s.count)
    top = w.y
    head = [("name", (s.basket[:6], s.basket[6:] + "名稱")), ("initial", ("期初價格",))]
    head += [(c, (f"{t}（即期初價", f"格的{p}%）")) for c, t, p in cols]
    for c, parts in head:
        for k, part in enumerate(parts):
            dy = 9 if len(parts) == 1 else 18 * k
            w.put(DACN_X[c] - text_width(part, size) / 2, top + dy, part, size)
    w.y = top + 34
    xs = [DACN_X["initial"], *[DACN_X[c] for c, _, _ in cols]]
    for u in s.underlyings:
        prices = [u.initial] + [price(u.initial, p) for _, _, p in cols]
        cells = [(x, f"{v:,.4f} {s.quote}") for x, v in zip(xs, prices, strict=True)]
        d.centered_row([(DACN_X["name"], u.name), *cells], gap=16)


def _coupon_table(d: FlowDoc, s: Spec) -> None:
    d.section = "art8.coupon"
    w = d.w
    dacn = isinstance(s, DacnSpec)
    if s.ko_obs == "D":
        w.row(
            [
                (72, "配息觀察期間"),
                (170, "觀察期間開始日" if dacn else "配息觀察期間開始日"),
                (265, "觀察期間結束日/配息觀察日" if dacn else "配息觀察期間結束日"),
                (370, "配息給付日"),
                (450, "每單位面額配息金額公式"),
            ],
            gap=14,
            size=8,
        )
        for j in range(s.tenor):
            kind = "固定" if j < (s.g if dacn else s.first_callable) else "變動"
            w.row(
                [
                    (72, f"第{j + 1} 個配息觀察期間 {s.date(s.starts[j])} {s.date(s.ends[j])} {s.date(s.payments[j])}"),
                    (450, "對應的配息金額="),
                ],
                gap=11,
                size=8,
            )
            w.row([(450, f"{kind}配息率 x 每單位面額" if dacn else f"每單位面額x {kind}配息率")], gap=13, size=8)
    else:
        w.row([(150, "配息觀察日"), (270, "配息給付日")], gap=14, size=8)
        for j in range(s.tenor):
            w.row([(72, f"第{j + 1} 個月配息"), (150, s.date(s.ends[j])), (270, s.date(s.payments[j]))], gap=13, size=8)
    d.section = "art8"


def _ko_observation(s: Spec, *, art8: bool) -> str:
    if s.ko_obs == "D":
        head = "每日觀察，" if art8 else ""
        return f"{head}為自第{s.first_callable} 個配息觀察期間結束日（包含）至期末訂價日（含）的任一預定交易日。"
    return f"為自第{s.first_callable} 個配息觀察的每個配息觀察日。"


def _article8(d: FlowDoc, s: Spec) -> None:
    if s.issue_price_amount:
        d.text(54, f"• 發行價格：100%，即{s.money()}。（投資人請注意：實際購買價格可能跟發行價格不同。）")
    else:
        d.text(54, "• 發行價格：每單位面額之100%。（投資人請注意：實際購買價格可能跟發行價格不同。）")
    d.text(54, f"• 每單位面額：{s.money()}。")
    d.text(54, f"• 最低交易金額：{s.money(5)}。")
    d.text(54, "• 給付項目及其計算方式：")
    dacn = isinstance(s, DacnSpec)
    head = "每月潛在配息" if dacn else "每月固定配息"
    d.text(54, f"• {head}：發行機構將在每月配息給付日給付對應的配息金額（請詳閱下表）。")
    _coupon_table(d, s)
    if dacn:
        _accrual_wordings(d, s, 72)
    elif s.ko_obs == "D":
        d.text(72, f"固定配息率：{s.monthly}%。（年化配息率為{s.annual}%）。")
        d.text(72, f"變動配息率：{s.monthly}%X（nt/Nt）（年化配息率為{s.annual}%）。")
        d.text(72, "nt：指在該配息觀察期間開始日至該配息觀察期間結束日或提前出場日孰先之預定交易日天數")
        if s.first_callable < s.tenor:
            k = s.first_callable + 1
            d.text(72, f"t 係為{k} 至{s.tenor} 的數字，代表第{k} 至第{s.tenor} 個月。")
    else:
        d.text(72, f"固定配息率：{s.monthly}%（年化配息率{s.annual}%）。")
    d.text(63, "• 提前出場給付：")
    obs = _ko_observation(s, art8=True)
    if s.memory:
        d.text(
            77,
            "若籃子中所有連結標的股票在任一提前出場觀察日*皆已成為鎖定股票，則提前出場事件視同在該提前出場觀察日發生。",
        )
        d.text(77, "為避免疑慮，即使各股票在不同提前出場觀察日成為鎖定股票，提前出場事件仍被視為發生。")
    elif s.count > 1:
        pct = f"（即期初價格的{s.ko}%）" if s.ko_pct_in_clause else ""
        d.text(
            77,
            f"若所有連結標的股票在任一提前出場觀察日*之收盤價皆高於或等於其提前出場價{pct}，則提前出場事件視同在該提前出場觀察日發生。",
        )
    else:
        d.text(
            77,
            "若連結標的股票在任一提前出場觀察日*的收盤價高於或等於提前出場價，則提前出場事件視同在該提前出場觀察日發生。",
        )
    d.text(63, f"• 提前出場觀察日：{obs}")
    if isinstance(s, StepdownSpec):
        _ko_steps(d, s)
    if s.memory:
        d.text(
            63,
            "• 鎖定股票：係指籃子中任一連結標的股票在任一提前出場觀察日的收盤價高於或等於其提前出場價，則該股票被視為鎖定股票。",
        )
    who = "連結標的股票" if s.count == 1 else "籃子中任一連結標的股票"
    if s.ki != "none":
        when = {
            "D": "若在期初訂價日（含）至期末訂價日（含）間的任一預定交易日",
            "P": "若在任一配息觀察日",
            "AM": "若在期末訂價日",
        }[s.ki]
        d.text(63, "• 觸及下限事件：")
        d.text(77, f"{when}，{who}的收盤價低於下限價，則觸及下限事件視同發生。")
    d.text(63, "• 到期日給付：")
    if s.ki == "none":
        d.text(
            77,
            "（1）若於期末訂價日時最差表現的連結標的股票之收盤價高於或等於轉換價，則投資人可領回100%之每單位面額；否則，",
        )
        d.text(
            77,
            f"（2）若於期末訂價日時最差表現的連結標的股票之收盤價低於轉換價，則投資人將會收到股數，及以{s.currency_zh}支付剩餘金額（如有）。",
        )
    else:
        d.text(77, "（1）若觸及下限事件從未發生，則投資人可領回100%之每單位面額；否則，")
        d.text(77, f"（2）若觸及下限事件曾經發生，則投資人將會收到股數，及以{s.currency_zh}支付剩餘金額（如有）。")
    d.text(72, s.table_lead)
    d.section = "art8.table"
    _price_table(d, s)
    d.section = "art8"
    rounded = "區間下限價、轉換價" if dacn else "轉換價、下限價"
    d.text(72, f"上述{rounded}、提前出場價將四捨五入至小數點後第4 位")
    d.text(72, "收盤價：就一預定交易日而言，交易所於當日公佈有關連結標的股票之官方收盤價。")
    if s.cross:  # 跨幣別：股價換回承作幣別；期末匯率定義寫承作幣別（真實樣本澳幣連日股、日圓連美股）
        d.text(72, f"剩餘金額：指相等於i）畸零股數乘以ii）收盤價iii）1/期末匯率換算後的{s.currency_zh}金額。")
        d.text(72, f"期末匯率：於期末訂價日彭博資訊所顯示之匯率（以每一{s.currency_zh}可兌多少當地貨幣表達）。")
    else:
        d.text(72, f"剩餘金額：指相等於i）畸零股數乘以ii）期末訂價日的收盤價換算後的{s.currency_zh}金額。")


def _ko_steps(d: FlowDoc, s: StepdownSpec) -> None:
    """Stepdown 八的每期 KO 表（workflow #641）：表頭「提前出場觀察日｜提前出場價」，第 1 列寫「第1 個配息觀察期間結束日」、
    之後「第n 個配息觀察期間」，KO 格「期初價格之N.NN%」。"""
    d.section = "art8.kotable"
    if s.ko_head:
        d.w.row([(100, "提前出場觀察日"), (330, "提前出場價")], gap=14, size=9)
    for j in range(s.tenor if s.ko_rows is None else s.ko_rows):
        n = j + 1 if s.ko_numbers is None else s.ko_numbers[j]
        label = f"第{n} 個配息觀察期間" + ("結束日" if j == 0 else "")
        d.w.row([(100, label), (330, f"{s.base}之{s.ko_at(j + 1):.2f}%")], gap=13, size=9)
    d.section = "art8"


def _accrual_wordings(d: FlowDoc, s: DacnSpec, x: float) -> None:
    """DACN 區間累計配息的固定寫法（範本規格 §2.1）：固定配息率、變動配息率、nt、Nt 定義、t 範圍（八與十五設定參數相同）。"""
    scope = "所有連結標的股票收盤價皆" if s.nt_scope == "all" else "連結標的股票收盤價"
    k = s.g + 1
    for t in (
        f"固定配息率：{s.monthly}%。（年化配息率為{s.annual}%）。",
        f"變動配息率：{s.monthly}%X（nt/Nt）（年化配息率為{s.annual}%X（nt/Nt））。",
        f"nt：指在該配息觀察期間開始日至（i）該配息觀察期間結束日或（ii）“提前出場日“孰先，{scope}高於或等於區間下限價的"
        "交易所營業日天數",
        "Nt：指在該配息觀察期間交易所營業日總天數，若提前出場事件發生時，Nt 指在該配息觀察期間交易所預定營業日之天數，"
        "不適用中斷日之規定。",
        f"t 係為{k} 至{s.tenor} 的數字，代表第{k} 至第{s.tenor} 個月。",
    ):
        d.text(x, t)


def _article9(d: FlowDoc, s: Spec) -> None:
    d.text(54, "• 籃子中連結標的資產：")
    d.section = "art9.table"
    d.centered_row([(110, s.basket + "名稱"), (250, "彭博代碼"), (400, "交易所")], gap=16)
    for u in s.underlyings:
        d.centered_row([(110, u.name), (250, u.ticker), (400, u.exchange)], gap=16)
    d.section = "art9"
    d.text(54, "• 權重：不適用；本商品之到期贖回收益將取決於最差表現的連結標的股票。")


def _article12(d: FlowDoc, s: Spec) -> None:
    for t in (
        f"• 天期/年期：{s.tenor} 個月。",
        f"• 交易日/期初訂價日：{s.date(s.trade_date)}。",
        f"• 發行日/交割日：{s.date(s.issue_date)}。",
        f"• 提前出場觀察日：{_ko_observation(s, art8=False)}",
        "• 提前出場給付日：即提前出場觀察日後的第三個營業日。",
        f"• 期末訂價日：{s.date(s.final_date)}。",
        f"• 期末交割日/到期日：若本商品期末以現金交割方式贖回，期末訂價日加三個營業日，即現預計為{s.date(s.maturity_date)}；"
        f"若本商品期末以證券交割方式贖回，期末訂價日加三個預定交易日，即現預計為{s.date(s.maturity_date)}。",
        "• 營業日：紐約的銀行和外匯市場對外開放營業日（不含星期六及星期日）。",
    ):
        d.text(54, t, 72)


def _article15(d: FlowDoc, s: Spec) -> None:
    d.text(54, "• 情境分析之解說：")
    d.text(54, "設定參數：")
    d.text(54, f"天期：{s.tenor} 個月")
    d.text(54, f"每單位面額：{s.money()} / 發行價格：100% / 每單位面額初始投資金額：{s.money()}。")
    if isinstance(s, DacnSpec):
        d.text(54, f"配息觀察期間：每月（共{s.tenor} 個），且假設每個觀察期間皆為21 個交易所營業日（Nt）")
        d.section = "art15.table"
        _price_table(d, s)
        d.section = "art15"
        _accrual_wordings(d, s, 54)
        _dacn_scenarios(d, s)
        return
    if s.ko_obs == "D":  # 配息觀察次數（Issue #320）；KO 每期另和提前出場觀察日寫在固定配息率之後
        d.text(54, f"配息觀察期間：每月（共{s.tenor} 個），且假設每個觀察期間皆為20 個預定交易日（Nt）")
    d.section = "art15.table"
    _price_table(d, s)
    d.section = "art15"
    d.text(54, f"固定配息率：{s.monthly}%。（年化配息率為{s.annual}%）。")
    if s.ko_obs == "P":
        d.text(54, f"配息觀察日：每月（共{s.tenor} 個）；提前出場觀察日：{_ko_observation(s, art8=False)}")
    if s.ko_obs == "D":  # 真實樣本 KO 每日型十五設定參數重複八的變動配息率與 t 期別
        d.text(54, f"變動配息率：{s.monthly}%X（nt/Nt）（年化配息率為{s.annual}%）。")
        if s.first_callable < s.tenor:
            k = s.first_callable + 1
            d.text(54, f"t 係為{k} 至{s.tenor} 的數字，代表第{k} 至第{s.tenor} 個月。")
    _scenarios(d, s)


def _scenarios(d: FlowDoc, s: Spec) -> None:
    """十五情境分析一～三（Issue #320）：算式代入每單位面額與配息率，金額小數 2 位寫承作幣別，股價小數 4 位寫報價幣別。"""
    money, denom = s.money(), Decimal(s.denom)
    one = (denom * s.monthly / 100).quantize(Decimal("0.01"))
    total = one * s.tenor
    u = s.underlyings[0]
    strike = (u.initial * s.strike / 100).quantize(Q4)
    close = f"{strike / 2:,.4f} {s.quote}"
    fx = "x104" if s.cross else ""
    lines = [
        "情境分析一：在第1 個提前出場觀察日發生提前出場事件。",
        f"• 提前出場金額為每單位面額X100%={money}X100%={money}。",
        f"• 配息金額為：每單位面額X固定配息率X1={money}X{s.monthly}%X1={s.amount(one)}。",
        f"• 每單位面額結算收益：={money}+{s.amount(one)}-{money}={s.amount(one)}。",
        f"• 平均年化報酬率（以簡單平均年化報酬率之方式計算）為{s.annual}%（四捨五入至百分位後第二位）",
        "情境分析二：提前出場事件從未發生；期末訂價日最差表現的連結標的股票收盤價高於或等於其轉換價。",
        f"• 總配息金額為：每單位面額X固定配息率X配息次數={money}X{s.monthly}%X{s.tenor}={s.amount(total)}。",
        f"• 到期贖回收益為每單位面額X100%={money}X100%={money}。",
        f"以長期投資計算報酬率之平均年化報酬率為{s.annual}%（四捨五入至百分位後第二位）",
        "情境分析三：提前出場事件從未發生；期末訂價日最差表現的連結標的股票收盤價低於其轉換價。",
        f"• 總配息金額為：每單位面額X固定配息率X配息次數={money}X{s.monthly}%X{s.tenor}={s.amount(total)}。",
        f"• 最差表現的連結標的股票於期末訂價日的收盤價為{close}（低於轉換價{strike:,.4f} {s.quote}），以股票實物交割予投資人。",
        f"• 交割股數計算方式為：每單位面額/轉換價=（{money}{fx}/{strike:,.4f} {s.quote}）=71.1111股。",
        f"• 畸零股數（即0.1111股）則以{s.currency_zh}支付（“剩餘金額”），計算方式為：收盤價X畸零股數={s.amount(Decimal('3.91'))}。",
        f"• 到期贖回收益：收盤價X股數+以{s.currency_zh}支付的剩餘金額={s.amount(denom / 2)}。",
        f"• 每單位面額結算收益：={s.amount(total)}+{s.amount(denom / 2)}-{money}={s.amount(total - denom / 2)}。",
        "• 平均年化報酬率（以簡單平均年化報酬率之方式計算）為-88.00%（四捨五入至百分位後第二位）",  # 虧損情境不核對
        f"• 在最差情況下，每單位面額到期贖回價值為0{s.currency_zh}。",
        "以上情境分析相關之免責聲明",
    ]
    for t in lines:
        d.text(54, t, 72)


def _dacn_scenarios(d: FlowDoc, s: DacnSpec) -> None:
    """DACN 十五情境分析一～三（範本規格 §4.3）：第 1 期 `每單位面額X固定配息率X1`、第 2 期起 `每單位面額X變動配息率=…XX%Xn/M`；
    n/M、配息金額、結算收益、平均年化報酬率依假設算出（不核對，故意寫成和年利率不同）。"""
    money, denom = s.money(), Decimal(s.denom)
    one = (denom * s.monthly / 100).quantize(Decimal("0.01"))
    part = (denom * s.monthly / 100 * 15 / 21).quantize(Decimal("0.01"))
    strike = (s.underlyings[0].initial * s.strike / 100).quantize(Q4)
    first = f"• 第1個配息觀察期間每單位面額配息金額=每單位面額X固定配息率X1={money}X{s.monthly}%X1={s.amount(one)}。"
    later = f"每單位面額配息金額=每單位面額X變動配息率={money}X{s.monthly}%X15/21={s.amount(part)}。"
    lines = [
        "情境分析一：在第2 個提前出場觀察日發生提前出場事件。",
        f"• 提前出場金額為每單位面額X100%={money}X100%={money}。",
        first,
        f"• 第2個配息觀察期間{later}",
        f"• 每單位面額結算收益：={money}+{s.amount(one + part)}-{money}={s.amount(one + part)}。",
        "• 平均年化報酬率（以簡單平均年化報酬率之方式計算）為9.87%（四捨五入至百分位後第二位）",
        "情境分析二：提前出場事件從未發生；期末訂價日最差表現的連結標的股票收盤價高於或等於其轉換價。",
        first,
        f"• 第2至第{s.tenor}個配息觀察期間每個{later}",
        f"• 到期贖回收益為每單位面額X100%={money}X100%={money}。",
        "以長期投資計算報酬率之平均年化報酬率為6.54%（四捨五入至百分位後第二位）",
        "情境分析三：提前出場事件從未發生；期末訂價日最差表現的連結標的股票收盤價低於其轉換價。",
        first,
        f"• 最差表現的連結標的股票於期末訂價日的收盤價為{strike / 2:,.4f} {s.quote}（低於轉換價{strike:,.4f} {s.quote}），"
        "以股票實物交割予投資人。",
        f"• 畸零股數（即0.1111股）則以{s.currency_zh}支付（“剩餘金額”），計算方式為：收盤價X畸零股數={s.amount(Decimal('3.91'))}。",
        f"• 到期贖回收益：收盤價X股數+以{s.currency_zh}支付的剩餘金額={s.amount(denom / 2)}。",
        f"• 在最差情況下，每單位面額到期贖回價值為0{s.currency_zh}。",
        "以上情境分析相關之免責聲明",
    ]
    for t in lines:
        d.text(54, t, 72)


ARTICLE_TITLES = {
    1: "商品名稱：",
    3: "發行機構為",
    5: "計價幣別：",
    6: "計價貨幣本金保本率：不保本。本商品於到期的贖回可能低於投資本金。",
    7: "投資本金達成保本率之各項條件：不適用。本商品不保本。",
    8: "本商品重要條件、主要給付項目及其計算方式：",
    9: "連結標的資產（例如：指數或個股名稱等），及其相對權重、與投資績效之關連情形。",
    10: "連結標的之相關說明。",
    12: "商品相關日期",
    15: "投資收益計算方法–包含本金虧損之機率及以情境分析之解說最大可能獲利、損失及其他狀況之年化報酬率。",
    25: "ISIN 代碼：",
}


def build_pdf(path: Path, s: Spec, *, edits: Sequence[Edit] = (), iis: bool = True) -> Path:
    """合成 UBS 說明書 `<商品代號>_TS.pdf`；`edits` 依段落代號改字（兩份都套用）；`iis` 時旁邊另寫一份投資人須知。"""
    used: set[Edit] = set()
    if iis and path.stem.endswith("_TS"):
        build_iis_pdf(iis_path(path), s, edits=edits, used=used)
    d = LAYOUT.doc(edits, used)
    _cover(d, s)

    _heading(d, "商品基本資料", "art")
    for n in range(1, 27):
        d.section = f"art{n}"
        title = ARTICLE_TITLES.get(n, f"第{ZH_NUM[n - 1]}項說明（不核對）。")
        if n == 1:
            _item(d, n, f"{title}{s.name_zh}。")
        elif n == 2:
            _item(d, n, WARNING)
        elif n == 3:
            _item(
                d,
                n,
                f"{title}{ISSUER}，經由倫敦分行發行。截至本產品說明書刋印日期，其長期債務信用評等為"
                f"{ratings_text(s.ratings)}。為避免疑慮，此為發行機構之長期債務信用評等，並不代表本商品之評等。",
            )
        elif n == 5:
            _item(d, n, f"{title}{s.currency_zh}。")
        elif n == 8:
            _item(d, n, title)
            _article8(d, s)
        elif n == 9:
            _item(d, n, title)
            _article9(d, s)
        elif n == 10:
            _item(d, n, title)
            d.w.row([(75, "籃子中連結標的股票名稱"), (374, "簡介")], gap=16)
            write_notes(d.w, s.underlyings, "column", x=100, note_x=208, heading=None, width=34)
        elif n == 12:
            _item(d, n, title)
            _article12(d, s)
        elif n == 14 and isinstance(s, DacnSpec):  # 範本規格 §4.2
            _item(d, n, "到期最低保證配息率：")
            d.text(54, f"• 到期最低保證配息率：{s.art14}個月有固定配息。本商品不保本。")
        elif n == 15:
            _item(d, n, title)
            _article15(d, s)
        elif n == 25:
            _item(d, n, f"{title}{ISIN}。")
        else:
            _item(d, n, title)

    _heading(d, "相關機構事業概況", "org")
    for t in (
        "一、發行機構：",
        "（一）發行機構簡介：",
        f"• 事業名稱：{ISSUER}（UBS AG），透過其倫敦分行發行。",
        "• 發行機構（之發行分行）的主要營業地點的地址：1 Fictional Street, London。",
        f"• 截至本產品說明書刋印日期，發行機構長期債務信用評等為{ratings_text(s.ratings)}。為避免疑慮，"
        "此為發行機構之長期債務信用評等，並不代表本商品之評等。",
        "二、發行人（即依「境外結構型商品管理規則」所定義之發行機構在台分行）簡介：",
        "• 事業名稱/設立日期/營業所在地址：虛構商虛構銀行台北分行，於1998 年06 月25 日設立，地址：台北市虛構路1 號。",
        "• 負責人姓名：虛構人。",
        "三、其他相關機構簡介：",
        "（一）受託機構簡介：",
        f"• 事業名稱：{DIST['name']}，地址：{DIST['address']}(營業活動所在地)。",
        "• 設立日期：2000 年11 月20 日。",
        f"• 負責人姓名：{DIST['chairman']}。",
        "（二）計算代理機構簡介：",
        "• 事業名稱/營業所在地：虛構銀行倫敦分行，地址：1 Fictional Street, London。",
    ):
        d.text(36, t, 54)

    _heading(d, "商品風險揭露", "risk")
    d.text(36, "一、 潛在本金損失風險/最低收益風險 - 本商品並不保本。", 54)
    d.text(36, "二、 投資人提前贖回風險 - 本商品未必能在到期日前被變現/出售。", 54)

    _heading(d, "投資風險警語", "warnings")
    d.text(36, f"• {WARNING}", 54)
    d.text(36, "• 本商品係複雜的金融商品，必須經過符合資格的人員解說後再進行投資。", 54)

    _heading(d, "一般交易事項", "general")
    _item(d, 1, "申購與贖回相關日期：")
    d.text(54, f"商品申購開始受理日：{s.date(s.trade_date)}。")
    d.text(54, "商品申購結束受理日：發行日前第四個臺北營業日台北時間下午五點整。")
    redeem_from = s.date(weekday_on_or_after(s.issue_date + dt.timedelta(days=1)))
    d.text(
        54,
        f"開始受理投資人提前贖回日期：發行日後的次一個預定交易日（並須為臺北營業日）(即現預計為{redeem_from})"
        "（“受理投資人提前贖回開始日”）。",
    )
    _item(d, 2, "本商品係複委託平台項下之投資標的，投資人同意下列相關費用：")
    _fee_table(d)
    _item(d, 3, "商品交易架構：請參閱以上「相關機構事業概況」之”交易架構說明”。")
    _item(d, 4, "本商品最低申購金額及最低累加申購金額：")
    d.text(54, f"• 每單位面額：{s.money()}。")
    d.text(54, f"• 最低申購金額：{s.money(5)} （相當於五單位面額）。")
    d.text(54, f"• 最低累加申購金額：{s.money()} （相當於一單位面額）。")
    _item(d, 5, f"申購價金之計算：{s.money()} X 申購單位數X 購買價格")
    _item(d, 6, "申購手續及資金給付方式：不核對。")
    _item(d, 7, "發行不成立之情形：發行機構可根據其絕對裁量權，取消任何發行。")
    _item(d, 8, "最低贖回金額或單位數/最低累加贖回金額：")
    d.text(54, f"• 最低投資人提前贖回單位數：{s.money()}，即一單位面額。")
    d.text(54, f"• 最低累加投資人提前贖回單位數：{s.money()}，即一單位面額。")
    for n in range(9, 16):
        _item(d, n, f"第{ZH_NUM[n - 1]}項說明（不核對）。")
    _item(d, 16, "發行人協助辦理投資人權益保護之方式。")
    d.text(36, f"受託機構聯絡方式：{DIST['name']}；電話：{PHONE}")
    _item(d, 17, "商品重要相關資料可至「境外結構型商品資訊觀測站」查詢。")

    _heading(d, "特別記載事項", "special")
    _item(d, 1, "於總代理人為發行機構或保證機構之子公司之情形：不適用。")
    doc = d.number_pages("第{n}頁，共{m}頁", (268, 818))
    d.w.flush()
    doc.save(path)
    doc.close()
    require_used(edits, used)
    return path


# ---------------------------------------------------------------- 投資人須知


def build_iis_pdf(path: Path, s: Spec, *, edits: Sequence[Edit] = (), used: set[Edit] | None = None) -> Path:
    """UBS 中文投資人須知（docs/checker/templates/ubs-zh-iis.md）：與 `s` 的說明書、參考條件表列一致，預設 4 頁；`edits` 改字。"""
    d = LAYOUT.doc(edits, used, "iis", right=565)
    w = d.w
    w.line(217, "中文投資人須知", size=14, gap=20)
    d.text(36, f"商品中文名稱：{s.name_zh}（下稱“本商品”）；商品英文名稱：{s.name_en}；商品種類：{PRODUCT_TYPE}。", 36)
    w.line(36, "警語")
    d.section = "warn"
    for k, t in enumerate(_warnings("本投資人須知"), 1):
        d.text(36, f"{k}. {t}", 54)
    d.section = "cover"
    d.text(36, f"本投資人須知刋印日期：{s.date(s.print_date)}刊印。")
    d.section = "org"
    w.line(36, "相關機構")
    for t in (
        "• 發行人（即依「境外結構型商品管理規則」定義之發行機構在台分行）名稱：虛構商虛構銀行台北分行，地址：台北市虛構路1 號。",
        f"• 發行機構：{ISSUER}，經由倫敦分行發行。",
        f"• 受託機構名稱：{DIST['name']}，地址為{DIST['address']}(營業活動所在地)。",
    ):
        d.text(36, t, 54)
    d.section = "summary"
    w.line(36, "商品事項")
    uls = "，".join(f"{u.name} （彭博代碼：{u.ticker}）" for u in s.underlyings)
    for t in (
        "• 商品簡介：",
        "1. 本商品銷售對象：專業投資人及OSU 客戶。",
        "3. 本商品風險等級：參考列載於本投資人須知封面的「警語」部份第一項。",
        f"4. 發行機構長期債務信用評等：發行機構為{ISSUER}，經由倫敦分行發行。截至本投資人須知刋印日期，"
        f"其長期債務信用評等為{ratings_text(s.ratings, iis=True)}。為避免疑慮，此為發行機構之長期債務信用評等，"
        "並不代表本商品之評等。",
        "5. 商品之發行評等：專業投資人及OSU 客戶不適用。",
        f"6. 計價幣別：{s.currency_zh}。",
        "7. 計價貨幣本金保本率：不保本。詳細解釋，請參考產品說明書第六項。",
        "8. 投資本金達成保本率之各項條件：不適用。本商品不保本。",
        f"9. 連結標的資產：{uls}。",
        f"10. 天期/年期：{s.tenor} 個月。",
        f"11. 發行日/交割日：{s.date(s.issue_date)}。",
        f"12. 期末交割日/到期日：若本商品期末以現金交割方式贖回，期末訂價日加三個營業日，即現預計{s.date(s.maturity_date)}；"
        f"若本商品期末以證券交割方式贖回，期末訂價日加三個預定交易日，即現預計為{s.date(s.maturity_date)}。",
        "13. 本商品開始受理投資人提前贖回日期：發行日後的次一個預定交易日（並須為臺北營業日）（“受理投資人提前贖回開始日”）。",
        *_iis_income(s),
    ):
        d.text(41, t, 63)
    d.section = "rest"
    w.line(36, "商品風險揭露 （以下只是產品說明書商品風險揭露節錄）")
    d.text(36, "• 潛在本金損失風險/最低收益風險−本商品並不保本。", 54)
    d.section = "fees"
    d.text(36, "本商品係複委託平台項下之投資標的，投資人同意下列相關費用：")
    _fee_table(d)
    d.section = "rest"
    w.line(36, "相關機構之權利、義務及責任")
    d.text(36, RIGHTS_ITEM, 54)
    d.text(36, "• 投資人之申購及贖回，須經境外發行機構確認後始生效力。", 54)
    d.text(36, f"受託機構聯絡方式：{DIST['name']}；電話：{PHONE}。")
    doc = w.doc
    while len(doc) < s.iis_pages:
        w.new_page()
        doc = w.doc
    while len(doc) > s.iis_pages:
        doc.delete_page(len(doc) - 1)
    for n, page in enumerate(doc, 1):
        page.insert_text((262, 830), f"第{n}頁，共{s.iis_pages}頁", fontname=FONT, fontsize=9)
    return w.save(path)


def _iis_income(s: Spec) -> list[str]:
    """商品事項的收益分配事項與不成立之處理；DACN 寫保證期數、`受託不成立之處理`（範本規格 ubs-zh-dacn-iis.md §1）。"""
    if not isinstance(s, DacnSpec):
        return [
            "• 收益分配事項：有關配息及提前出場計算，請參考產品說明書「商品基本資料」第八項。",
            "• 銷售不成立之處理：",
            "1. 銷售不成立之情形：發行機構可根據其絕對裁量權，取消任何發行。",
        ]
    return [
        f"• 收益分配事項：本商品{s.art14}個月支付固定配息，之後每月係給付潛在配息。於提前出場給付日支付提前出場金額"
        "（如提前出場）。有關配息及提前出場計算，請參考產品說明書「商品基本資料」第八項。",
        "• 受託不成立之處理（以下第2項及第3項由受託機構提供並負責）：",
        "1. 受託不成立之情形：發行機構可根據其絕對裁量權，取消任何發行。",
    ]


# ---------------------------------------------------------------- 參考條件表與核對


def row(spec: Spec, **overrides: Any) -> dict[str, Any]:
    """與 `spec` 一致的參考條件表列：期初定價依 `pricing`；DACN 的 Product 填 `DACN`、配息門檻(%) 同區間下限價 %（表頭沒有
    這欄時不會寫出）。`overrides` 以 Excel 欄名覆寫。"""
    out = reference_row(spec)
    out["期初定價"] = PRICING[spec.pricing]  # 說明書沒寫期初定價（workflow #475 開放 VWAP）
    if isinstance(spec, DacnSpec):
        set_dacn(out, spec.strike, spec.barrier)
    elif isinstance(spec, StepdownSpec):  # KO(%) 與 KO 價是第 1 期（reference_row 已照 `ko` 算）
        out.update({"Product": STEPDOWN_PRODUCT, "KO降幅(%)": float(spec.step)})
    out.update(overrides)
    return out


CHECKS = SynthChecks(Spec, build_pdf, row)  # 單份核對殼（harness.SynthChecks）
STEPDOWN_CHECKS = SynthChecks(StepdownSpec, build_pdf, row, STEPDOWN_HEADERS)
check, check_item, check_iis = CHECKS.check, CHECKS.check_item, CHECKS.check_iis

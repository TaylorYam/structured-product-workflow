"""MS 合成說明書與投資人須知（docs/checker/templates/ms-zh-product-description.md、ms-zh-iis.md）；商品、標的與價格皆虛構。

只用 tests/checker/pdf_writer.py 排版：封面「N. 標籤：值」、章名「第X章、」、第一章條號「N. 標題：」與內文同一行、子項「(n)」，
表格一格一行（價格表為真實欄列版面）。`breaks` 在表格某列之後強制換頁，`iis_pages`／`iis_page_total` 改投資人須知頁數與頁底總頁數。
改字製造錯誤用 `edits`（tests/checker/pdf_writer.py 的 `Edit`），段落代號：說明書 `ts.cover`、第一章各條 `ts.art{n}`
（日期表 `ts.art14.table`、價格表 `ts.art16.table`／`ts.art18.table`、情境 `ts.scen.一`…）、其他各章 `ts.ch二`～`ts.ch六`；
投資人須知 `iis.cover`、`iis.warn`、`iis.org`、`iis.summary`、`iis.coupon`、`iis.redeem`、`iis.risk`、`iis.fees`、`iis.rest`。

DACN（`DacnSpec`，docs/checker/templates/ms-zh-dacn.md、ms-zh-dacn-iis.md，#550）：同一套排版，名稱改樣板 `product_names.DACN`、
第 15 項 (2) 與投資人須知收益分配事項改成區間累積配息的固定寫法、第 18 項情境二起有區間計息算式 `×（n/M）`。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from harness import STANDARD, SynthChecks, iis_path
from pdf_writer import FONT, Edit, FlowDoc, FlowLayout, require_used, split_digits, zh_date
from reference_synth import (
    FITCH,
    MOODYS,
    SP,
    UL,
    ProductSpec,
    Ratings,
    price,
    reference_row,
    set_dacn,
    weekday_on_or_after,
    write_notes,
)

NAME = STANDARD["issuer"]["ms"]["product_name"]
DACN_NAME = STANDARD["issuer"]["ms"]["product_names"]["DACN"]
WARNING = STANDARD["issuer"]["ms"]["fixed_warning"]
WARNING_CH1 = STANDARD["issuer"]["ms"]["fixed_warning_openings"][0] + WARNING[WARNING.index("。") + 1 :] + "。"
ISSUER = STANDARD["issuer"]["ms"]["issuer_name"]
DIST = STANDARD["distributor"]
TRADE, ISSUE, APPROVAL = dt.date(2030, 1, 7), dt.date(2030, 1, 14), dt.date(2026, 11, 26)
RATING_NAMES = {MOODYS: "穆迪(Moody's)", SP: "標準普爾(S&P)", FITCH: "惠譽(Fitch)"}


def ratings_text(r: Ratings, template: str) -> str:
    """發行機構評等（#240）：依穆迪、標普、惠譽，`template` 為每家的寫法（例：`經{name}評定為{value}`），最後一家前用「及」。"""
    parts = [template.format(name=RATING_NAMES[a], value=v) for a, v in r.stated(MOODYS, SP, FITCH)]
    return "、".join(parts[:-1]) + ("及" if len(parts) > 1 else "") + parts[-1]


def money(x: Decimal | int) -> str:
    return f"{Decimal(x):,.2f}"


def whole(x: Decimal | int) -> str:
    """情境算式金額寫到整數位（日圓樣本）。"""
    return f"{Decimal(x):,.0f}"


def underlying_name(i: int) -> str:
    """第 i 檔標的的名稱（說明書第 11 項標的表與投資人須知連結標的資產同一寫法）。"""
    return f"虛構標的{i}公司(FICTIONAL {i})"


def underlyings(count: int) -> tuple[UL, ...]:
    """MS 合成文件的標的：ZZn UW、期初價 100n。"""
    return tuple(
        UL(underlying_name(i), "那斯達克證券交易所", f"ZZ{i} UW", Decimal(100 * i)) for i in range(1, count + 1)
    )


@dataclass
class Spec(ProductSpec):
    """MS 合成說明書與投資人須知的規格：商品規格加上 MS 專屬的文件選項（受託機構商品代號、價格表欄、換頁、投資人須知頁數）。預設值下兩份文件與參考條件表列完全一致。

    標的由 `count` 產生、最終比價日與到期日由配息排程推得：`underlyings`、`final_date`、`maturity_date` 不能直接給。
    """

    issuer: str = "MS"
    product_code: str = "147199990001"
    ki: str = "AM"  # none／AM／D／P
    tenor: int = 4
    annual: Decimal = Decimal("12")  # 參考條件表年利率；說明書月配息率 = 年利率 ÷ 12
    final_date: dt.date = field(init=False)
    maturity_date: dt.date = field(init=False)
    underlyings: tuple[UL, ...] = field(init=False)
    count: int = 2  # 標的數
    trustee_code: str | None = None  # 受託機構商品代號；None 同商品代號，"" 空白
    ko_column: bool | None = None  # 價格表有無自動提前出場價欄；None 依 Non-Call < 天期
    breaks: dict[str, int] = field(default_factory=dict)  # 表格（date／price）第 n 列之後換頁
    iis_pages: int = 4  # 投資人須知頁數（多的頁只有頁底）
    iis_page_total: int | None = None  # 投資人須知頁底「共 M頁」的 M；None 同實際頁數
    integer_amounts: bool = False  # 第 18 項情境算式金額寫到整數位（日圓樣本的寫法，Issue #181）
    fee_header_split: bool = False  # 費用表表頭「費率」置中拆成兩行、比費率格右移約 20 pt（樣本的寫法，Issue #310）

    def __post_init__(self) -> None:
        self.underlyings = underlyings(self.count)
        self.final_date, self.maturity_date = self.ends[-1], self.payments[-1]

    @property
    def ends(self) -> list[dt.date]:
        """各期配息週期終止日（P 型為定價日）：每月 14 日，遇週末順延。"""
        out = []
        for j in range(1, self.tenor + 1):
            m = 1 + j
            out.append(weekday_on_or_after(dt.date(2030 + (m - 1) // 12, (m - 1) % 12 + 1, 14)))
        return out

    @property
    def payments(self) -> list[dt.date]:
        return [weekday_on_or_after(d + dt.timedelta(days=3)) for d in self.ends]

    @property
    def starts(self) -> list[dt.date]:
        return [self.issue_date] + [weekday_on_or_after(d + dt.timedelta(days=1)) for d in self.ends[:-1]]

    @property
    def tickers(self) -> list[str]:
        return [u.ticker for u in self.underlyings]

    @property
    def initials(self) -> list[Decimal]:
        return [u.initial for u in self.underlyings]

    @property
    def monthly(self) -> Decimal:
        return (self.annual / 12).quantize(Decimal("0.0001"), ROUND_HALF_UP)

    @property
    def coupon(self) -> Decimal:
        return (self.denom * self.monthly / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)

    @property
    def has_ko(self) -> bool:
        return self.first_callable < self.tenor if self.ko_column is None else self.ko_column

    @property
    def accrual(self) -> bool:
        """區間累積配息（DACN）的寫法。"""
        return False

    @property
    def names(self) -> dict:
        """審查標準的商品名稱樣板（DACN 換成 `product_names.DACN`）。"""
        return NAME

    @property
    def name_zh(self) -> str:
        names = self.names
        return names["zh"].format(
            tenor=self.tenor,
            ccy_zh=self.currency_zh,
            underlying_zh=names["basket_zh"] if len(self.underlyings) > 1 else names["single_zh"],
            memory_zh=names["memory_zh"] if self.memory else "",
        )

    @property
    def name_en(self) -> str:
        names = self.names
        return names["en"].format(
            tenor=self.tenor,
            ccy=self.ccy,
            underlying_en=names["basket_en"] if len(self.underlyings) > 1 else names["single_en"],
        )


@dataclass
class DacnSpec(Spec):
    """MS DACN 合成規格（docs/checker/templates/ms-zh-dacn.md、ms-zh-dacn-iis.md，#550）：預設照樣本型態（美元、多標的、KO 每日
    觀察＋記憶式、KI 到期觀察、第 15 項 (2)「每單位配息金額(1)」保證 1 期 = Non-Call 1）。配息門檻 = 執行價（n(j) 比執行價，
    價格表沒有另外的欄）；參考條件表「配息門檻(%)」同執行價 %（表頭沒有這欄時不會寫出）。"""

    product_code: str = "147199990002"

    @property
    def accrual(self) -> bool:
        return True

    @property
    def names(self) -> dict:
        return DACN_NAME

    @property
    def accrued(self) -> Decimal:
        """情境二起區間計息算式「面額 × X% × （10/20）」的金額（四捨五入到 2 位）。"""
        return (self.denom * self.monthly / 100 * Decimal(10) / Decimal(20)).quantize(Decimal("0.01"), ROUND_HALF_UP)


LAYOUT = FlowLayout(right=556, keep_width=True, split=split_digits, cell_gap=14)


def _article(d: FlowDoc, n: int, text: str) -> None:
    d.section = f"art{n}"
    d.text(54, f"{n}. {text}", 72)


def _sub(d: FlowDoc, n: int, text: str) -> None:
    d.text(72, f"({n}) {text}", 72)


def _price_table(d: FlowDoc, s: Spec, section: str) -> None:
    """價格表（真實欄列版面）：連結標的(k)、彭博代碼、期初價格、執行價、（下限價格）、（自動提前出場價），表頭每格拆成幾行。"""
    d.section = section
    heads = [
        (96, ["連結", "標的", "(k)"]),
        (141, ["彭博代碼", "(Bloomberg)"]),
        (216, ["期初價格"]),
        (293, ["執行價 （期", "初價格的", f"{s.strike}%）"]),
    ]
    if s.ki != "none":
        heads.append((371, ["下限價格", "（期初價格的", f"{s.ki_pct}%）"]))
    if s.has_ko:
        heads.append((448, ["自動提前出場", "價 （期初價", "格的", f"{s.ko}%）"]))
    rows = []
    for i, (ticker, initial) in enumerate(zip(s.tickers, s.initials, strict=True), 1):
        cells = [
            (96, [f"k={i}"]),
            (141, [ticker]),
            (216, [f"{initial:.4f}"]),
            (293, [f"{price(initial, s.strike):.4f}"]),
        ]
        if s.ki != "none":
            cells.append((371, [f"{price(initial, s.ki_pct):.4f}"]))
        if s.has_ko:
            cells.append((448, [f"{price(initial, s.ko):.4f}"]))
        rows.append(cells)
    brk = s.breaks.get("price")
    d.w.grid(heads, rows, size=10, gap=14, breaks=(brk + 1,) if section == "art16.table" and brk else ())


def _scenarios(d: FlowDoc, s: Spec) -> None:
    unit, a, n = s.currency_zh, s.coupon, s.tenor
    fmt = whole if s.integer_amounts else money  # 情境算式金額的寫法
    profit = []
    if s.first_callable < n:
        profit.append(("較佳情況 A" if s.first_callable + 1 < n else "較佳情況", s.first_callable))
        if s.first_callable + 1 < n:
            profit.append(("較佳情況B", s.first_callable + 1))
    profit.append(("一般情況" if s.first_callable < n else "較佳情況", n))
    zh = "一二三四五六"
    period = "配息週期終止日" if s.ko_obs == "D" else "定價日"
    for idx, (title, k) in enumerate(profit):
        d.section = f"scen.{zh[idx]}"
        d.text(72, f"情境{zh[idx]}：{title}")
        if k < n:
            d.text(
                72,
                f"假設在第{k} 個{period}，所有連結標的之收盤價皆大於或等於其自動提前出場價，即發生自動提前出場事件：",
            )
        else:
            span = "配息觀察期間" if s.ko_obs == "D" else "定價日"
            d.text(72, f"假設在第1 至第{n} 個{span}，不曾發生任何自動提前出場事件，到期日以現金結算收益：")
        d.text(72, "每單位商品面額×固定配息率")
        d.text(72, f"= 每單位商品面額×{s.monthly}%={fmt(s.denom)} {unit}×{s.monthly}%={fmt(a)} {unit}")
        if s.ko_obs == "D" and 1 < k < n:
            d.text(72, f"第{k} 個配息觀察期間配息觀察日總數 ={fmt(s.denom)} {unit}×{s.monthly}%×100% ={fmt(a)} {unit}")
        times = f"×{k}" if k > 1 else ""
        d.text(72, f"={fmt(s.denom)} {unit}+{fmt(a)} {unit}{times}-{fmt(s.denom)} {unit}={fmt(a * k)} {unit}")
        d.text(72, f"以簡單平均計算報酬率之方式以計算年化報酬率為{s.annual:.2f}%（四捨五入至百分位後第二位)")
    worse, fail = zh[len(profit)], zh[len(profit) + 1]
    d.section = f"scen.{worse}"
    d.text(72, f"情境{worse}：較差情況")
    d.text(72, "假設在所有配息觀察期間內，不曾發生任何自動提前出場事件。")
    strike = price(s.initials[0], s.strike)
    d.text(
        72,
        f"於期末定價日籃子中表現最差之連結標的（{s.tickers[0]})的收盤價=42.0000 {unit}小於其執行價={strike:.4f} {unit}，"
        "到期日以實物交割結算收益：",
    )
    d.text(72, f"= 每單位商品面額×{s.monthly}%={fmt(s.denom)} {unit}×{s.monthly}%={fmt(a)} {unit}")
    d.text(72, f"=42.0000 {unit}×142 股/1+{fmt(36)} {unit}={fmt(6000)} {unit}")
    pnl = a * n + 6000 - s.denom
    d.text(72, f"= {fmt(a)} {unit}×{n}+{fmt(6000)} {unit}-{fmt(s.denom)} {unit}={fmt(pnl)} {unit}")
    d.text(72, "以簡單平均計算報酬率之方式以計算年化報酬率為-40.00%（四捨五入至百分位後第二位)")
    # 提醒句的「收盤價格」被換行拆開；標的收盤價跟著標的走（美元），不是商品幣別的出處（Issue #179）
    d.text(72, f"*請注意，在情境分析{worse}下，若在期末定價日籃子中表現最差的連結標的（{s.tickers[0]}）收盤")
    d.text(72, "價格小於42.0000美元，投資人的本金損失可能更大。")
    d.text(72, f"在最差情況下，每單位商品面額到期贖回價值為0 {unit}。")
    d.section = f"scen.{fail}"
    d.text(72, f"情境{fail}：發行機構無法履約")
    d.text(72, "投資人要承擔發行機構之無擔保信用風險(報酬率則為-100%)。")


# 區間累積配息的 n(j) 定義（說明書第 15 項 (2) 與投資人須知收益分配事項同一句；ms-zh-dacn.md §2.1）
NJ = (
    "n(j) = 於第 j 個配息觀察期間，指在該配息週期起始日至（i）該配息週期終止日或（ii）自動提前出場事件發生日孰先，"
    "籃子中表現最差的連結標的之收盤價等於或大於其執行價的配息觀察日總數。"
)
OBSERVATION_DAY = (
    "配息觀察日：係任一共同預定交易日，即同時為所有連結標的之預定交易日之日。簡言之，任一連結標的的非預定交易日將不被視為"
    "一個配息觀察日。"
)


def _dacn_art15(d: FlowDoc, s: Spec) -> None:
    """DACN 第 15 項 (2)：第 1 期固定配息、第 2 期起區間計息（ms-zh-dacn.md §2.1 的七段固定寫法）。"""
    a = s.first_callable + 1  # 比例配息最早在 Non-Call 的下一期（同 FCN D 型）
    _sub(d, 2, f"於每月配息日，發行機構將依下列計算公式以{s.currency_zh}為計價單位給付配息金額：")
    d.text(72, "每月配息金額(j) = 配息日(j)持有之商品單位數×每單位配息金額(j)")
    d.text(72, f"每單位配息金額(1) = 每單位商品面額× 固定配息率 ({s.monthly}%)")
    d.text(72, f"每單位配息金額(j) = 每單位商品面額×{{{s.monthly}%×n(j)/N(j)}}")
    d.text(72, "(四捨五入計算至小數點後第 2 位)")
    d.text(72, "其中：")
    d.text(72, NJ)
    d.text(72, "N(j) = 於第 j 個配息觀察期間的配息觀察日總數")
    d.text(72, f"j 係為{a} 至{s.tenor} 的數字，代表第{a} 至{s.tenor} 個配息觀察期間")
    d.text(72, OBSERVATION_DAY)
    d.text(71, "投資人應注意配息後本商品價值將相對降低。")


def _annualized(s: Spec, pnl: Decimal, months: int) -> Decimal:
    """簡單平均年化報酬率 % = 損益 ÷ 面額 × 12 ÷ 月數（四捨五入到 2 位）。"""
    return (pnl / s.denom * 1200 / months).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _dacn_scenarios(d: FlowDoc, s: DacnSpec) -> None:
    """DACN 第 18 項情境（ms-zh-dacn.md §4.3）：一 第 1 期提前出場（只有固定配息，同 FCN）；二 第 2 期一半天數符合後提前出場；
    三 第 2～N 期一半天數符合、到期拿回本金；四 到期觸及下限、第 2～N 期天數為 0；五 發行機構無法履約。"""
    unit, a, b, n, m = s.currency_zh, s.coupon, s.accrued, s.tenor, s.monthly
    denom = money(s.denom)
    paid = "本商品第1 個月發放固定配息"
    d.section = "scen.一"
    d.text(72, "情境一:較佳情況 A")
    d.text(
        72, "假設在第1 個配息週期終止日，所有連結標的皆同時發生記憶事件成為自動提前出場標的，即發生自動提前出場事件："
    )
    d.text(72, f"{paid}，故本商品將在第1 個配息日支付配息金額予投資人。每單位商品面額配息金額為：")
    d.text(72, "每單位商品面額×固定配息率")
    d.text(72, f"= 每單位商品面額×{m}% = {denom} {unit}×{m}% = {money(a)} {unit}")
    d.text(72, f"= {denom} {unit}+{money(a)} {unit}x1-{denom} {unit} = {money(a)} {unit}")
    d.text(72, f"以簡單平均計算報酬率之方式以計算年化報酬率為{s.annual:.2f}%（四捨五入至百分位後第二位）")
    d.section = "scen.二"
    d.text(72, "情境二：較佳情況B")
    d.text(
        72,
        "假設在第2 個配息觀察期間，僅一半天數的觀察日中，籃子中表現最差的連結標的之收盤價大於或等於其執行價，且於第2 個"
        "配息週期終止日發生自動提前出場事件：",
    )
    d.text(
        72, f"{paid}，而後發放浮動配息，故本商品將在第1 至第2 個配息日支付配息金額予投資人。每單位商品面額配息金額為："
    )
    d.text(
        72,
        f"第1 固定配息期間每單位商品面額配息金額 = 每單位商品面額×固定配息率（{m}%） = {denom} {unit}×{m}% = {money(a)} {unit}",
    )
    d.text(
        72,
        f"第2 個配息觀察期間每單位商品面額配息金額 = 每單位商品面額×{m}%x（10/20） = {denom} {unit}×{m}%×（10/20） = "
        f"{money(b)} {unit}",
    )
    d.text(72, f"= {denom} {unit}+{money(a)} {unit}x1+{money(b)} {unit}-{denom} {unit} = {money(a + b)} {unit}")
    d.text(72, f"以簡單平均計算報酬率之方式以計算年化報酬率為{_annualized(s, a + b, 2)}%（四捨五入至百分位後第二位）")
    d.section = "scen.三"
    d.text(72, "情境三：一般情況")
    d.text(
        72,
        f"假設在第2 至第{n} 個配息觀察期間，僅一半天數的觀察日中，籃子中表現最差的連結標的之收盤價大於或等於其執行價，"
        "且不曾發生任何自動提前出場事件，到期日以現金結算收益：",
    )
    d.text(72, f"{paid}，而後發放浮動配息，故本商品將在每個配息日支付配息金額予投資人。每單位商品面額配息金額為：")
    d.text(
        72,
        f"第1 個每個配息觀察期間每單位商品面額配息金額 = 每單位商品面額×{m}% = {denom} {unit}×{m}% = {money(a)} {unit}",
    )
    d.text(
        72,
        f"第2 至第{n} 個每個配息觀察期間每單位商品面額配息金額 = 每單位商品面額×{m}%×（10/20） = {denom} {unit}×{m}%×"
        f"（10/20） = {money(b)} {unit}",
    )
    total = money(a + b * (n - 1))
    d.text(72, f"= {denom} {unit}+{money(a)} {unit}x1+{money(b)}x{n - 1}-{denom} {unit} = {total} {unit}")
    d.text(
        72,
        f"以簡單平均計算報酬率之方式以計算年化報酬率為{_annualized(s, a + b * (n - 1), n)}%（四捨五入至百分位後第二位）",
    )
    d.section = "scen.四"
    d.text(72, "情境四：較差情況")
    d.text(
        72,
        f"假設在第2 至第{n} 個配息觀察期間，不曾發生任何自動提前出場事件且於期末定價日時觸及下限事件發生，且籃子中表現"
        "最差的連結標的之收盤價在所有配息觀察期間內都低於執行價。",
    )
    strike = price(s.initials[0], s.strike)
    d.text(
        72,
        f"於期末定價日籃子中表現最差之連結標的（{s.tickers[0]}）收盤價 = 42.0000 {unit}小於其執行價 = {strike:.4f} {unit}，"
        "到期日以實物交割結算收益：",
    )
    d.text(72, f"= 42.0000 {unit}×142 股/1+{money(36)} {unit} = {money(6000)} {unit}")
    d.text(72, f"{paid}，而後發放浮動配息，故本商品將在第1 至{n} 個配息日支付配息金額予投資人。")
    d.text(
        72,
        f"第1 個月每個配息觀察期間每單位商品面額配息金額 = 每單位商品面額× 固定配息率（{m}%） = {denom} {unit}×{m}% = "
        f"{money(a)} {unit}",
    )
    d.text(
        72,
        f"第2 至第{n} 個月每個配息觀察期間每單位商品面額配息金額 = 每單位商品面額×浮動配息率（{m}%）×（0/20） = "
        f"{denom} {unit}×{m}%×（0/20） = 0 {unit}",
    )
    d.text(72, f"= {money(a)} {unit}x1+{money(6000)} {unit}-{denom} {unit} = {money(a + 6000 - s.denom)} {unit}")
    d.text(
        72,
        f"以簡單平均計算報酬率之方式以計算年化報酬率為{_annualized(s, a + 6000 - s.denom, n)}%（四捨五入至百分位後第二位）",
    )
    d.text(72, f"*請注意，在情境分析四下，若在期末定價日的籃子中表現最差的連結標的（{s.tickers[0]}）收盤")
    d.text(72, "價格小於42.0000美元，投資人的本金損失可能更大。")
    d.section = "scen.五"
    d.text(72, "情境五：發行機構無法履約")
    d.text(72, "投資人要承擔發行機構之無擔保信用風險(報酬率則為-100%)。")


def build_pdf(path: Path, s: Spec, *, edits: Sequence[Edit] = (), iis: bool = True) -> Path:
    """合成 MS 說明書；檔名是 `<商品代號>_TS.pdf` 且 `iis` 時旁邊另寫一份投資人須知，`edits` 兩份都套用（依段落代號）。"""
    used: set[Edit] = set()  # 說明書與投資人須知共用：改字換到哪一份都算
    if iis and path.stem.endswith("_TS"):
        build_iis_pdf(iis_path(path), s, edits=edits, used=used)
    d = LAYOUT.doc(edits, used)
    w = d.w
    ends, payments, starts = s.ends, s.payments, s.starts
    cover(d, s)
    d.chapter("一", "商品基本資料")
    short = s.name_zh.replace("(下稱「本商品」)", "")
    titles = {
        1: f"商品中文名稱：{short}",
        2: WARNING_CH1,
        3: f"發行機構名稱及其長期債務信用評等：本商品發行機構為{ISSUER.split('(')[0]}，截至本中文產品說明書刊印日期，"
        f"發行機構之長期債務信用評等{ratings_text(s.ratings, '經{name}評定為{value}')}。",
        5: f"計價幣別：{s.currency_zh} ({s.ccy})",
        6: f"每單位商品面額：{s.currency_zh} {money(s.denom)} 元",
        7: "發行價格：商品面額之100%",
        8: "計價貨幣本金保本率：無，本商品為不保障本金之結構型商品。",
        9: "原計價幣別投資本金達成保本之各項事件：不適用。本商品為不保障本金之結構型商品。",
        11: "連結標的資產，及其相對權重、與投資績效之關連情形：",
        12: "連結標的資產之相關說明",
        14: "商品年期、發行日、到期日及其他依個別商品性質而定之日期：",
        15: "配息資料及其計算公式：",
        16: "到期贖回計算公式、最低保證贖回率及參與率：",
        17: "自動提前出場給付：",
        18: "投資收益計算方法、本金虧損之機率及以情境分析解說最大可能獲利、損失及其他狀況之年化平均報酬率：",
    }
    for n in range(1, 30):
        _article(d, n, titles.get(n, "範本說明。"))
        if n == 11:
            underlying_table(d, s)
        elif n == 12:
            write_notes(d.w, s.underlyings, "inline", x=72, label="({k})連結標的{k}：", heading=None, width=44)
        elif n == 14:
            _sub(d, 1, f"商品年期：{s.tenor} 個月期")
            _sub(d, 2, f"交易日：{zh_date(s.trade_date)}")
            _sub(d, 3, f"發行日：{zh_date(s.issue_date)}")
            _sub(d, 4, f"到期日：{zh_date(payments[-1])}。到期日為期末定價日後至少第三個營業日之日。")
            _sub(d, 5, f"期末定價日*：{zh_date(ends[-1])}，如當日非預定交易日，次一預定交易日為之。")
            if s.ko_obs == "D":
                _sub(d, 6, "配息週期起始日、配息週期終止日與配息日：依下表所示")
                header = ["配息觀察期間(j)", "配息週期起始日（含）", "配息週期終止日（含）", "配息日"]
            else:
                _sub(d, 6, "定價日、配息日與自動提前出場日：依下表所示")
                header = ["(j)", "定價日(j)", "配息日", "自動提前出場日"]
            d.section = "art14.table"
            for x, t in zip((62, 175, 305, 473), header, strict=True):
                d.cell(x, t)
            for j in range(1, s.tenor + 1):
                if s.ko_obs == "D":
                    cells = [starts[j - 1], ends[j - 1], payments[j - 1]]
                else:
                    # 自動提前出場日：第 Non-Call 期起 = 配息日；Non-Call = 天期時全部「無」
                    auto = payments[j - 1] if s.first_callable <= j and s.first_callable < s.tenor else None
                    cells = [ends[j - 1], payments[j - 1], auto]
                d.cell(98, str(j))
                for x, c in zip((188, 318, 450), cells, strict=True):
                    d.cell(x, zh_date(c) if c else "無")
                if s.breaks.get("date") == j:
                    w.new_page()
            d.section = "art14"
            d.text(72, "如配息日非營業日，則按經調整順延制之營業日慣例調整(但配息金額不變)。")
            _sub(d, 7, "次級市場投資人提前贖回日：自開始受理贖回日期至結束受理贖回日期止。")
        elif n == 15:
            _sub(d, 1, "配息頻率：每月，金額將根據以下條款所計算")
            if s.accrual:
                _dacn_art15(d, s)
            elif s.ko_obs == "D":
                _sub(
                    d,
                    2,
                    f"於每月配息日，每單位配息金額 = 每單位商品面額 × 固定配息率 ({s.monthly}%) ，但如發生自動提前出場事件：",
                )
                d.text(72, f"每單位配息金額(j) = 每單位商品面額 ×{{{s.monthly}%×n(j)/N(j)}}")
                a = s.first_callable + 1  # 比例配息最早在 Non-Call 的下一期
                d.text(72, f"j 係為{a} 至{s.tenor} 的數字，代表第{a} 至{s.tenor} 個配息觀察期間")
            else:
                _sub(d, 2, "於每月配息日，發行機構將依下列計算公式給付配息金額：")
                d.text(72, f"每單位配息金額(j) = 每單位商品面額 ×固定配息率 ({s.monthly}%)")
                d.text(72, f"j 係為1 至{s.tenor} 的數字，代表第1 至{s.tenor} 個觀察期間")
        elif n == 16:
            if s.ki == "none":
                d.text(108, "(a)現金交割：若於期末定價日時籃子中表現最差的連結標的之收盤價高於或等於其執行價：")
                d.text(108, "(b)實物交割：若於期末定價日時籃子中表現最差的連結標的之收盤價低於其執行價，以實物交割。")
            else:
                d.text(
                    108, "(a)現金交割：若於期末定價日時觸及下限事件從未發生，發行機構將於到期日支付到期贖回金額；否則"
                )
                d.text(108, "(b)實物交割：若於期末定價日時觸及下限事件發生，以實物交割。")
                when = {
                    "AM": "期末定價日",
                    "D": "交易日（含）至期末定價日（含）間的任一共同預定交易日",
                    "P": "任一配息週期終止日(含期末定價日)",
                }[s.ki]
                d.text(
                    72, f"觸及下限事件：若在{when}，籃子中任一連結標的之收盤價低於其下限價格，則觸及下限事件視同發生。"
                )
            names = (
                ["期初價格", "執行價"]
                + (["下限價格"] if s.ki != "none" else [])
                + (["自動提前出場價"] if s.has_ko else [])
            )
            d.text(72, "、".join(names[:-1]) + "及" + names[-1] + "： 依下表所示")
            _price_table(d, s, "art16.table")
            d.section = "art16"
            _sub(d, 1, "最低保證贖回率：本商品不適用。")
            _sub(d, 2, "參與率：不適用。")
        elif n == 17:
            k, final = s.first_callable, ends[-1]
            cond = "所有連結標的之收盤價皆等於或高於" if len(s.underlyings) > 1 else "該連結標的之收盤價大於或等於"
            if s.memory:
                d.text(
                    72,
                    "自動提前出場事件：若於記憶事件觀察日所有連結標的皆發生記憶事件成為自動提前出場標的，則發生自動提前出場事件。",
                )
                d.text(72, "記憶事件：任何連結標的於記憶事件觀察日之收盤價大於或等於其自動提前出場價，則發生記憶事件。")
                if s.ko_obs == "D":
                    d.text(
                        72,
                        f"記憶事件觀察日：每日觀察，為自第{k} 個配息週期終止日（{zh_date(ends[k - 1])}）（包含）至"
                        f"期末定價日（{zh_date(final)}）（包含）的任一共同預定交易日。",
                    )
                else:
                    d.text(
                        72,
                        f"記憶事件觀察日：每一個定價日自第{k} 個定價日開始觀察，如當日非預定交易日，次一預定交易日為之。",
                    )
            elif s.ko_obs == "D":
                d.text(72, f"自動提前出場事件：若於任一觀察日{cond}其自動提前出場價，則發生自動提前出場事件。")
                d.text(
                    72,
                    f"觀察日：每日觀察，為自第{k} 個配息週期終止日（{zh_date(ends[k - 1])}）（包含）至"
                    f"期末定價日（{zh_date(final)}）（包含）的任一預定交易日。",
                )
            else:
                d.text(
                    72, f"自動提前出場事件：自第{k} 個定價日（含）開始，若於任一定價日{cond}其自動提前出場價，則發生。"
                )
            d.text(72, "自動提前出場日：自動提前出場事件發生日後的第3 個營業日。")
        elif n == 18:
            _sub(d, 3, "以情境分析解說最大可能獲利、損失及其他狀況之平均年化報酬率：")
            d.text(72, "假設：")
            d.text(72, f"▪ 總投資金額 = 1 單位商品面額 = {money(s.denom)} {s.currency_zh}")
            d.text(72, f"▪ 年期：{s.tenor} 個月")
            d.text(72, f"▪ 月配息率={s.monthly}%")
            _price_table(d, s, "art18.table")
            (_dacn_scenarios if s.accrual else _scenarios)(d, s)

    return later_chapters(d, s, edits, used, path)


def cover(d: FlowDoc, s: Spec) -> None:
    """封面 1～16 項、警語與刊印日期（MS FCN 與 BEN 同一寫法）。"""
    trustee = s.product_code if s.trustee_code is None else s.trustee_code
    d.w.line(258, "中文產品說明書", gap=16)
    for n, t in enumerate(
        [
            f"商品代號：{s.product_code}",
            f"受託機構商品代號：{trustee}",
            "國際證券編碼ISIN：XS1999900001",
            f"商品中文名稱：{s.name_zh}",
            f"商品英文名稱：{s.name_en}",
            "商品種類："
            + (
                "股票與/或指數股票型基金連結結構型債券"
                if len(s.underlyings) > 1
                else "股票或指數股票型基金連結結構型債券"
            ),
            "發行機構註冊地：英國",
            "商品註冊地：專業投資人與OSU 客戶不適用",
            f"商品計價幣別：{s.currency_zh} ({s.ccy})",
            f"發行機構：{ISSUER}",
            "發行機構之地址： 25 Fictional Square, London",
            f"報價機構名稱及地址：{ISSUER}",
            "總代理人之名稱、電話及地址：台灣虛構證券股份有限公司，電話： (02)0000-0000",
            f"受託機構之名稱、電話及地址：{DIST['name']}, 電話: +886 2 5556 1313, 地址: {DIST['address']}(營業活動所在地)",
            f"受託機構審查通過之日期及文號：{zh_date(APPROVAL)}",
            "本商品之投資風險警語：",
        ],
        1,
    ):
        d.text(36, f"{n}. {t}", 54)
    d.text(54, "1) " + WARNING, 71)
    d.text(54, "2) 本商品係複雜的金融商品，必須經過符合資格的人員解說後再進行投資。", 71)
    d.text(72, f"中文產品說明書刊印日期：{zh_date(s.trade_date)}")


def underlying_table(d: FlowDoc, s: Spec) -> None:
    """第一章第 11 項標的表（MS FCN 與 BEN 同一寫法）。"""
    d.text(72, "連結標的資產：")
    if len(s.underlyings) > 1:  # 多標的另有列號欄
        d.cell(40, "連結標的")
    d.cell(85, "股票 / 指數股票型基金")
    d.cell(250, "彭博代碼(Bloomberg)")
    d.cell(441, "交易所")
    for i, ticker in enumerate(s.tickers, 1):
        if len(s.underlyings) > 1:
            d.cell(44, str(i))
        d.cell(66, underlying_name(i))
        d.cell(283, ticker)
        d.cell(419, "那斯達克證交所")
    d.text(72, "相對權重：不適用。")


def later_chapters(d: FlowDoc, s: Spec, edits: Sequence[Edit], used: set[Edit], path: Path) -> Path:
    """第二章～第六章、頁底，存檔（MS FCN 與 BEN 同一寫法）。"""
    w = d.w
    d.chapter("二", "相關機構事業概況")
    d.text(54, "1. 發行機構")
    en = ISSUER.split("(")[1].rstrip(".)")
    d.text(72, f"(1) 事業名稱：{ISSUER.split('(')[0]}{en}，係依英格蘭及威爾士法律設立及存續之公司", 72)
    d.text(72, "(2) 設立日期：1900 年 1 月 1 日")
    d.text(72, f"(7) 信用評等：長期債務信用評等：{ratings_text(s.ratings, '{name}{value}')}", 72)
    d.text(72, "(8) 經會計師查核簽證財務報告中譯本之查核報告書：詳見附件", 72)
    d.text(54, "2. 保證機構：無")
    d.text(54, "3. 總代理人、決定代理機構、受託機構、保管機構及其他相關機構")
    for n, (who, name, addr, boss) in enumerate(
        [
            ("總代理人", "台灣虛構證券股份有限公司", "台北市虛構路1號", "虛構甲"),
            ("決定代理機構", ISSUER, "25 Fictional Square, London", "Fictional Person"),
            ("受託機構", DIST["name"], DIST["address"], DIST["chairman"]),
            ("保管機構", "虛構銀行倫敦分行", "1 Fictional Square, London", "Fictional Custodian"),
        ],
        1,
    ):
        d.text(72, f"({n}) {who}")
        d.text(72, f"◎ 事業名稱：{name}")
        d.text(72, "◎ 設立日期：2000 年11 月20 日")
        d.text(72, f"◎ 營業所在地：{addr}")
        d.text(72, f"◎ 負責人姓名：{boss}")
    d.text(54, "4. 交易架構說明：")

    d.chapter("三", "商品風險揭露")
    d.text(72, "4. 本商品之投資風險警語：")
    d.text(90, "1) " + WARNING, 108)
    d.text(90, "2) 本商品係複雜的金融商品。", 108)

    d.chapter("四", "一般交易事項")
    d.text(36, "1. 商品開始受理贖回日期及後續受理贖回日期，每營業日受理申購、贖回申請截止時間：")
    d.text(54, f"(1) 開始受理贖回日期：{zh_date(weekday_on_or_after(s.issue_date + dt.timedelta(days=1)))}")
    d.text(54, "(2) 結束受理贖回日期：期末定價日前三個營業日")
    d.text(36, "2. 投資人應負擔的各項費用及金額或計算基準之表列：")
    w.need(260)
    d.cell(103, "費用項目")
    if s.fee_header_split:
        d.cell(244, "費率")
        d.cell(232, "(百分比)")
    else:
        d.cell(226, "費率 (百分")
    d.cell(310, "收取時點")
    for label, rate in [
        ("申購費用", "0%~5%"),
        ("提前贖回費用", "0%~5%"),
        ("管理費用（信託管理費或管銷", "無"),
        ("分銷費用（如屬發行機構或發", "0%~5%"),
        ("保費費用", "不適用"),
    ]:
        d.cell(42, label)
        d.cell(223, "價金的" if rate.endswith("%") else rate)
        if rate.endswith("%"):
            d.cell(223, rate)
    d.text(36, "3. 商品交易架構：參閱以上第二章。")
    d.text(
        36,
        f"4. 最低申購金額及最低加購金額：最低申購金額為 1 單位商品面額，即{s.currency_zh}{s.denom:,} 元，並以{s.currency_zh}"
        f"{money(s.denom)} 元(1 單位商品面額)為最低加購單位。",
    )
    d.text(36, "5. 申購價金之計算：申購價金＝投資人總申購單位數×每單位商品面額×發行價格(商品面額的 100%)+ 申購費用。")
    for n in (6, 7):
        d.text(36, f"{n}. 範本說明。")
    d.text(
        36,
        f"8. 最低贖回金額或單位數：最低贖回金額為1 單位商品面額，即{s.currency_zh}{s.denom:,} 元，並以{s.currency_zh}"
        f"{money(s.denom)}元(1 單位商品面額)為累加贖回單位。",
    )
    d.chapter("五", "定義及其他條款")
    d.text(54, "1. 定義：範本說明。")
    d.chapter("六", "特別記載事項")
    d.text(54, "範本說明。")
    for i, page in enumerate(w.doc):
        page.insert_text((261, 818), f"第 {i + 1} 頁，共 {len(w.doc)}頁", fontname=FONT, fontsize=8)
    require_used(edits, used)
    return w.save(path)


def build_iis_pdf(
    path: Path,
    s: Spec,
    *,
    edits: Sequence[Edit] = (),
    used: set[Edit] | None = None,
    body: Callable[[FlowDoc, Spec], None] | None = None,
) -> Path:
    """MS 中文投資人須知（新版，docs/checker/templates/ms-zh-iis.md）：與 `s` 的說明書、參考條件表列一致，預設 4 頁；`edits` 改字。
    `body` 換掉境外結構型商品事項到主要投資風險（預設 FCN 的 `_iis_body`；BEN 見 ms_ben_synth.py）。"""
    d = LAYOUT.doc(edits, used, "iis")
    w = d.w
    dist, zh_issuer = DIST["name"], ISSUER.split("(")[0]
    kind = "股票與/或指數股票型基金連結結構型債券" if len(s.underlyings) > 1 else "股票或指數股票型基金連結結構型債券"
    w.line(130, "中文投資人須知(專業投資人/國際證券業務分公司受託買賣客戶)")
    d.text(18, f"商品中文名稱：{s.name_zh} 商品英文名稱：{s.name_en} (ISIN:XS1999900001)")
    d.text(18, f"商品種類：{kind}")
    d.section = "warn"
    d.text(
        18,
        f"本商品之投資風險警語：1) {WARNING}2) 本商品係複雜的金融商品，必須經過符合資格的人員解說後再進行投資。"
        f"3) 本商品並非存款，最大損失為全部本金及利息。4) 商品雖經{dist}審查，並不代表證實申請事項或保證該商品之價值，"
        f"且{dist}不負本商品投資盈虧之責。{dist}依法不得承諾擔保投資本金或最低收益率。5) 本商品持有期間如有保證配息"
        f"或保證保本率，係由{zh_issuer}（發行機構）保證，而非由{dist}所保證。6) 本中文產品說明書之內容如有虛偽或隱匿"
        f"之情事者，係由受託機構(即{dist})負責外，其餘內容應由總代理人台灣虛構證券股份有限公司依法負責或由發行機構"
        f"{zh_issuer}依法負責(為OSU 客戶受託買賣時)。7) 範本說明。8) 範本說明。9) {dist}應提供專業投資人及OSU 客戶"
        "相關契約審閱期間。10) 範本說明。11) 範本說明。12) 投資人應詳閱本中文產品說明書之內容。",
    )
    d.section = "org"
    d.text(18, "一、 相關機構：")
    d.text(
        18,
        f"1. 發行機構：{ISSUER}；營業所在地：25 Fictional Square, London。2. 總代理人：台灣虛構證券股份有限公司；"
        f"營業所在地：台北市虛構路1號。3. 受託機構：{dist}；營業所在地：{DIST['address']}",
    )
    (body or _iis_body)(d, s)
    w.new_page()
    d.section = "fees"
    d.text(18, "四、 費用：")
    d.text(12, "投資人應負擔的各項費用及金額或計算基準之表列：")
    for x, t in ((94, "費用項目"), (236, "費率 (百分比)"), (328, "收取時點")):
        d.cell(x, t)
    w.new_page()
    for item, cells in [
        ("申購費用", ("申購價金的", "0%~5%")),
        ("提前贖回費用", ("投資人提前贖回價金的", "0%~5%")),
        ("管理費用（信託管理費或管銷費用）", ("無",)),
        (
            "分銷費用（如屬發行機構或發行人給予受託或銷售機構之報酬、費用、折讓等各項利益應單獨列示）",
            ("申購價金的", "0%~5%"),
        ),
        ("保費費用", ("不適用",)),
    ]:
        d.cell(18, item)
        for t in cells:
            d.cell(229, t)
    d.section = "rest"
    d.text(18, "五、 相關機構之權利、義務及責任")
    d.text(18, "1. 範本說明。")
    d.text(18, "六、 協助投資人權益之保護方式")
    d.text(18, "七、 總代理人及受託機構與投資人爭議之處理方式")
    while len(w.doc) < s.iis_pages:
        w.new_page()
    while len(w.doc) > s.iis_pages:
        w.doc.delete_page(-1)
    d.section = "cover"
    # 第 1 頁右上角的刊印日期寫在最後：擷取順序同真實樣本，排在第 1 頁最後
    w.doc[0].insert_text(
        (374, 21), d.edit(f"中文投資人須知刊印日期:{zh_date(s.trade_date)}"), fontname=FONT, fontsize=8
    )
    total = s.iis_page_total or len(w.doc)
    for i, page in enumerate(w.doc):
        page.insert_text((262, 826), f"第{i + 1} 頁，共 {total}頁", fontname=FONT, fontsize=8)
    if used is None:
        require_used(edits, w.used)
    return w.save(path)


def _iis_body(d: FlowDoc, s: Spec) -> None:
    """MS FCN 投資人須知：境外結構型商品事項（商品簡介、收益分配、贖回價金）與主要投資風險。"""
    w = d.w
    ends, payments, k, final = s.ends, s.payments, s.first_callable, s.ends[-1]
    zh_issuer = ISSUER.split("(")[0]
    d.section = "summary"
    d.text(18, "二、 境外結構型商品事項：")
    d.text(18, "1. 商品簡介：")
    label = (lambda i: f"連結標的{i}") if len(s.underlyings) > 1 else (lambda i: "連結標的")
    uls = " ".join(f"({i}) {label(i)}: {underlying_name(i)}" for i in range(1, len(s.underlyings) + 1))
    redeem_from = weekday_on_or_after(s.issue_date + dt.timedelta(days=1))
    for n, t in enumerate(
        [
            "受託對象：專業投資人及OSU 客戶",
            "與國外相當之交易條件：專業投資人及OSU 客戶不適用。",
            "本商品風險程度： RR4",
            f"發行機構之長期債務信用評等：本商品發行機構為{zh_issuer}，截至本投資人須知刊印日期，"
            f"發行機構之長期債務信用評等{ratings_text(s.ratings, '{name}{value}')}。",
            "商品之發行評等：無",
            f"計價幣別：{s.currency_zh} ({s.ccy})",
            "計價貨幣本金保本率：無。",
            "投資本金達成100%保本率之各項條件：不適用。",
            f"連結標的資產：{uls}",
            f"商品年期：{s.tenor} 個月期；交易日：{zh_date(s.trade_date)}；發行日: {zh_date(s.issue_date)}；到期日："
            f"{zh_date(payments[-1])}；期末定價日：{zh_date(final)} ，如當日非預定交易日，次一預定交易日為之。",
            "配息： 於存續期間每月配息(若有) 。" if s.accrual else "配息： 於存續期間每月配息。",
            f"開始受理贖回日期：{zh_date(redeem_from)}",
            "後續受理贖回日期：範本說明。",
        ],
        1,
    ):
        d.text(18, f"{n}) {t}", 47)
    w.new_page()
    d.section = "coupon"
    if s.accrual:
        a = s.first_callable + 1
        d.text(
            18,
            f"2. 收益分配事項：於每月配息日，發行機構將依下列計算公式以{s.currency_zh}為計價單位給付配息金額(若有)：",
        )
        d.text(
            49,
            "每月配息金額(j) ＝ 配息日(j)持有之商品單位數×每單位配息金額(j)；每單位配息金額(1) = 每單位商品面額 × "
            f"固定配息率 ({s.monthly}%) ；每單位配息金額(j) = 每單位商品面額×{{{s.monthly}%×n(j)/N(j)}}(四捨五入計算至小數點"
            f"後第 2 位) 其中：{NJ}N(j) = 於第 j 個配息觀察期間的配息觀察日總數。j 係為{a} 至第{s.tenor} 的數字，代表第{a} "
            f"至第{s.tenor} 個配息觀察期間。{OBSERVATION_DAY}**投資人應注意配息後本商品價值將相對降低。",
        )
    elif s.ko_obs == "D":
        d.text(18, f"2. 收益分配事項：於每月配息日，發行機構將依下列計算公式以{s.currency_zh}為計價單位給付配息金額：")
        d.text(
            49,
            "若於相對應配息觀察期間內未發生自動提前出場事件，則每單位配息金額 = 每單位商品面額 × 固定配息率 "
            f"({s.monthly}%)，但如發生自動提前出場事件，每單位配息金額(j) = 每單位商品面額×{{{s.monthly}%×n(j)/N(j)}}。"
            f"j 係為{s.first_callable + 1} 至第{s.tenor} 的數字。",
        )
    else:
        d.text(18, f"2. 收益分配事項：於每月配息日，發行機構將依下列計算公式以{s.currency_zh}為計價單位給付配息金額：")
        d.text(49, f"每單位配息金額(j) = 每單位商品面額 × 固定配息率 ({s.monthly}%)。j 係為1 至第{s.tenor} 的數字。")
    d.section = "redeem"
    d.text(18, "3. 贖回價金之計算：")
    if s.ki == "none":
        d.text(
            18,
            "1) 到期贖回：(a)現金交割：若於期末定價日時籃子中表現最差的連結標的之收盤價高於或等於其執行價，"
            "支付到期贖回金額；否則(b)實物交割：若於期末定價日時籃子中表現最差的連結標的之收盤價低於其執行價，以實物交割。",
            47,
        )
    else:
        when = {
            "AM": "期末定價日",
            "D": "交易日（含）至期末定價日（含）間的任一共同預定交易日",
            "P": "任一配息週期終止日(含期末定價日)",
        }[s.ki]
        d.text(
            18,
            "1) 到期贖回：(a)現金交割：若於期末定價日時觸及下限事件未發生，支付到期贖回金額；否則(b)實物交割："
            f"若於期末定價日時觸及下限事件發生，以實物交割。「觸及下限事件」：若在{when}，籃子中任一連結標的之收盤價"
            "低於其下限價格，則觸及下限事件視同發生。",
            47,
        )
    plain = "所有連結標的之收盤價皆等於或高於" if len(s.underlyings) > 1 else "該連結標的之收盤價大於或等於"
    if s.ko_obs == "D":
        observed = (
            f"觀察日：每日觀察，為自第{k} 個配息週期終止日（{zh_date(ends[k - 1])}）（包含）至期末定價日"
            f"（{zh_date(final)}）（包含）的任一" + ("共同預定交易日。" if s.memory else "預定交易日。")
        )
        if s.memory:
            ko = (
                "(1)自動提前出場事件：若於記憶事件觀察日所有連結標的皆發生記憶事件成為自動提前出場標的，"
                "則發生自動提前出場事件。(2)記憶事件：任何連結標的於記憶事件觀察日之收盤價大於或等於其自動提前出場價，"
                "則發生記憶事件。(3)記憶事件" + observed
            )
        else:
            ko = f"(1)自動提前出場事件：若於任一觀察日{plain}其自動提前出場價，則發生自動提前出場事件。(2)" + observed
    elif s.memory:
        ko = (
            "若於記憶事件觀察日所有連結標的皆發生記憶事件成為自動提前出場標的，則發生自動提前出場事件。"
            f"記憶事件觀察日：每一個定價日自第{k} 期定價日（含）開始觀察，如當日非預定交易日，次一預定交易日為之。"
        )
    else:
        plain = "所有連結標的皆等於或高於" if len(s.underlyings) > 1 else plain
        ko = f"自動提前出場事件：自第{k} 個定價日（含）開始，若於任一定價日{plain}其自動提前出場價，則視同發生。"
    d.text(18, "2) 自動提前出場給付：自動提前出場贖回金額＝持有之商品單位數×每單位商品面額×100%。" + ko, 47)
    d.text(18, "4. 發行不成立之處理：範本說明。")
    d.section = "risk"
    d.text(18, "三、 主要投資風險：")
    d.text(
        18,
        "1. 基本風險資訊：範本說明。2. 個別商品風險資訊：(6)本金轉換風險：若於期末定價日時觸及下限事件發生或表現最差的"
        "連結標的之收盤價低於其執行價，投資人將收到連結標的。",
    )


def row(spec: Spec, **overrides: Any) -> dict[str, Any]:
    """與 `spec` 一致的參考條件表列；DACN 的 Product 填 `DACN`、配息門檻(%) 同執行價 %（表頭沒有這欄時不會寫出）。
    `overrides` 以 Excel 欄名覆寫。"""
    out = reference_row(spec)
    if spec.accrual:
        set_dacn(out, spec.strike, None)
    out.update(overrides)
    return out


CHECKS = SynthChecks(Spec, build_pdf, row)  # 單份核對殼（harness.SynthChecks）
check, check_pair = CHECKS.check, CHECKS.check_pair

"""SG BEN 專屬規則（docs/checker/rules/sg-ben-check-rules.md）：沒有樣本的型態、沒有 KO、無 KI、到期公式與參與率、紅利的其他
出處、門檻價欄、情境種類；代號、ISIN、名稱、幣別與名稱月數照 SG FCN（rules/sg.py），不驗算情境金額（workflow #637）。

紅利（第 8 項「紅利=X%」，`field.coupon_pa_pct`）、參與率（`field.participation_pct`）、紅利門檻（第 8 項門檻價 %，
`field.coupon_barrier_pct`）、第 15 項假設、重印價格表、較差情境執行價、審查標準（BEN 名稱樣板）與回填是各上手共用的規則。
抓不到、歧義或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from ..parsers.sg_ben import SgBenTermSheet
from ..schema import CheckResult, Item
from ..schema import CheckStatus as S
from ..text import squash
from . import ben, dacn, kit, sg
from .kit import Check, IssuerContext

ISSUER = sg.ISSUER
REFERENCE_FIELDS = sg.REFERENCE_FIELDS

# ---------------------------------------------------------------- 待 Yam 確認的暫定做法（本機疑慮記錄 BEN-637-*，核對規則 §9）
# 每項只在這裡改；說明書端另有 parsers/sg_ben.py 的 DIGITAL_PARTICIPATION、OLD_VERSION（版本只看寫法）。

# BEN-637-03：有樣本的型態（單一標的；美元、境外人民幣）；其他轉人工覆核（待樣本驗證）
SAMPLED_UNDERLYINGS = range(1, 2)
SAMPLED_CURRENCIES = frozenset({"USD", "CNH"})
# BEN-637-05：樣本的門檻價 % 都 = 執行價 %；不同時轉人工覆核（待樣本驗證）
BARRIER_EQUALS_STRIKE = True
# 第 15 項情境（範本規格 §3.4）：剛好這三個，依序
SCENARIOS = (("一", "較佳情況"), ("二", "較差情況"), ("三", "最差情況"))

NOT_COVERED = [
    *(x for x in sg.NOT_COVERED if x["rule_id"] not in ("doc.template_variants", "doc.scenario_worse_details")),
    {
        "rule_id": "doc.template_variants",
        "description": "只支援現行版範本（樣本都是 Digital：最差標的 ≥ 門檻價領面額 ×(100% + 紅利)；寫法不同轉人工覆核、不能放行，"
        "不看訂價日）；2 檔以上標的、美元與境外人民幣以外的計價、門檻價 % ≠ 執行價 % 轉人工覆核（待樣本驗證）",
    },
    {
        "rule_id": "doc.scenario_calculations",
        "description": "第 15 項情境一的到期贖回金額、總報酬率與平均年化報酬率，情境二、三的數額、應實際交付數、現金交割、持有單位、"
        "現金結算總報酬率與平均年化報酬率不驗算；情境金額旁的幣別仍要核對（Issue #170）",
    },
    {
        "rule_id": "doc.ben_skipped",
        "description": "第 8 項投資人注意段、收盤價與最終匯率定價定義、第 12 項最終評價日的中斷日條款、第 13 項（範本固定寫「若發生"
        "自動提前出場事件」）、第 14 項 (1)(2) 不核對；參考條件表 KO% 與 KO 價不核對（說明書沒有 KO）",
    },
]


def _ts(ctx: IssuerContext) -> SgBenTermSheet:
    ts = ctx.ts
    if not isinstance(ts, SgBenTermSheet):  # 註冊表只把 BEN 讀出結果交給這組規則
        raise TypeError("SG BEN 規則需要 BEN 說明書的讀出結果")
    return ts


# ---------------------------------------------------------------- 型態（核對規則 §3.1）


def scope(ctx: IssuerContext) -> CheckResult:
    """沒有樣本的型態轉人工覆核（待樣本驗證）：標的數不在 `SAMPLED_UNDERLYINGS`、承作幣別不在 `SAMPLED_CURRENCIES`、
    門檻價 % ≠ 執行價 %（`BARRIER_EQUALS_STRIKE`）。"""
    f = ctx.ts.f
    uls, cz, barrier, strike = f("underlyings"), f("currency_zh"), f("coupon_barrier_pct"), f("strike_pct")
    check = kit.doc_check(ctx, "doc.template_variant", "template_variant", "BEN 型態", uls, cz, barrier, strike)
    if (problem := check.blocked) is not None:
        return problem
    issues = []
    if len(uls.value) not in SAMPLED_UNDERLYINGS:
        issues.append(f"有 {len(uls.value)} 檔標的")
    if ctx.std.currency_zh_to_iso.get(squash(cz.value)) not in SAMPLED_CURRENCIES:
        issues.append(f"計價幣別是{cz.value}")
    if BARRIER_EQUALS_STRIKE and barrier.value != strike.value:
        issues.append(f"門檻價 {barrier.value}% 不等於執行價 {strike.value}%")
    return check.compare(
        None,
        None,
        ok=not issues,
        fail=S.REVIEW_REQUIRED,
        reason="template_variant_unverified",
        message="；".join(issues) or "單一標的、門檻價 = 執行價",
        fail_message="：沒有樣本，待樣本驗證，請人工核對",
    )


# ---------------------------------------------------------------- 沒有 KO、無 KI、到期公式、紅利（§3.2～§3.3）


def no_autocall(ctx: IssuerContext) -> CheckResult:
    return ben.no_autocall(ctx, "第 8 項開頭與第 8、12 項（沒有自動提前出場）")


def no_ki(ctx: IssuerContext) -> CheckResult:
    return ben.no_ki(ctx, "無 KI（第 8 項沒有下限價、交股句直接比執行價）")


def redemption_formula(ctx: IssuerContext) -> list[CheckResult]:
    """第 8 項 (1) 到期公式與 (2) 交股句、第 14 項 (3) 參與率「本商品不適用」（不當成參與率 0；參與率由公式推得，和參考
    條件表比是共用的 `field.participation_pct`）。"""
    return [
        ben.fixed(ctx, "doc.redemption_formula", "maturity_formula", "第 8 項 (1) 大於或等於門檻價的到期公式"),
        ben.fixed(ctx, "doc.redemption_formula", "delivery_formula", "第 8 項 (2) 小於執行價交股"),
        ben.fixed(ctx, "doc.redemption_formula", "participation_rate", "第 14 項 (3) 參與率"),
    ]


def bonus(ctx: IssuerContext) -> list[CheckResult]:
    """紅利的其他出處（第 15 項假設「配息率 = X%」、情境一「(100%+X%)」）= 第 8 項紅利，只比數值。"""
    return ben.bonus_mentions(ctx, _ts(ctx).bonus_mentions, "須等於第 8 項的紅利（只比數值）")


def barrier_prices(ctx: IssuerContext) -> list[CheckResult]:
    """第 8 項價格表門檻價欄：每列 = 期初價格 × 門檻價 %，四捨五入（half-up）到 4 位（表頭沒寫 %；第 15 項重印表的表頭 % 與
    價格由共用規則 `scenario.reprint` 和第 8 項比）。"""
    f = ctx.ts.f
    pct, rows, uls = f("coupon_barrier_pct"), f("underlying_prices"), f("underlyings")
    rid, name = "doc.barrier_prices", "第 8 項價格表門檻價"
    whole = kit.doc_check(ctx, rid, "barrier_prices", name, pct, rows)
    if (problem := whole.blocked) is not None:
        return [problem]
    out = []
    for i, row in enumerate(rows.value, start=1):
        label = uls.value[i - 1] if uls.ok and i <= len(uls.value) else f"第 {i} 檔標的"
        check = kit.doc_check(ctx, rid, f"{label} 門檻價", f"UL_{i} 門檻價", pct)
        out.append(dacn.barrier_price(check, row, pct, f"第 8 項價格表第 {i} 列讀不到門檻價"))
    return out


def scenario_terms(ctx: IssuerContext) -> CheckResult:
    """第 15 項情境剛好三個，依序「情境一：較佳情況」「情境二：較差情況」「情境三：最差情況」；不同 → 轉人工覆核（情境的
    算式讀法依這三種寫法）。"""
    sec = _ts(ctx).scenarios
    got = tuple((s.number, squash(s.title)) for s in sec.scenarios)
    check = Check("doc.scenario_terms", "scenario_terms", Item.expected("第 15 項情境種類"), ctx.document)
    shown = "、".join(f"情境{n}：{t}" for n, t in got) or "（沒有情境）"
    return check.compare(
        "、".join(f"情境{n}：{t}" for n, t in SCENARIOS),
        shown,
        ok=got == SCENARIOS,
        fail=S.REVIEW_REQUIRED,
        reason="scenario_unknown_wording",
        evidence=kit.evidence(s.lines[0] for s in sec.scenarios),
        fail_message="：情境的數量、順序或標題不在範本規格內（較佳情況、較差情況、最差情況）",
    )


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """說明書內部規則：只用讀出結果與審查標準（不讀參考條件表）。"""
    return [
        scope(ctx),
        *sg.document_info(ctx),
        *sg.periods(ctx),
        no_autocall(ctx),
        no_ki(ctx),
        *sg.ki_terms(ctx),
        *redemption_formula(ctx),
        *bonus(ctx),
        *barrier_prices(ctx),
        scenario_terms(ctx),
    ]

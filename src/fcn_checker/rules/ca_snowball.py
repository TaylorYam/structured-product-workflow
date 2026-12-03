"""CA Snowball／Snowball_Stepdown 專屬規則（docs/checker/rules/ca-snowball-check-rules.md，workflow #666）：沒有樣本的型態、
沒有配息、出場公式、到期紅利、KO 表觀察日、情境分析重算。

名稱、ISIN、幣別、名稱月數與多標的非記憶式沿用 CA FCN（rules/ca.py）；KO 表觀察日月數與順序沿用 Super Bull 共用規則；
參考條件表欄位（年化紅利 = `Coupon p.a. (%)`、KO 降幅與每期 KO%）、價格推算、情境價格表與基本假設、審查標準與回填是各上手
共用的規則。說明書內部規則不讀參考條件表。抓不到或寫法不在範本規格內一律轉人工覆核。
"""

from __future__ import annotations

from decimal import Decimal

from ..parsers.ca_snowball import KO_WHERE, CaSnowballTermSheet, Payout
from ..parsers.ca_super_bull import WORDS
from ..schema import CheckResult, ParsedField
from ..schema import CheckStatus as S
from . import ca, delivery, kit, super_bull
from .ca_super_bull import RETURN_MESSAGES, fx_issues, scenario_fx
from .kit import Check, IssuerContext
from .super_bull import AMOUNT_TOLERANCE, within_tolerance

# 有樣本的型態（2026-12-03 探勘：現行版 2 份，3 檔標的、美元、12 個月、Non-Call 1）；其他型態轉人工覆核（待樣本驗證）。
# KO 觀察月本身依 Non-Call 讀（第 Non-Call～天期 − 1 個月，workflow #670），沒有樣本的 Non-Call 只是另外轉人工
ISSUER = ca.ISSUER

SAMPLED_UNDERLYINGS = frozenset({3})
SAMPLED_CURRENCIES = frozenset({"USD"})
SAMPLED_TENORS = frozenset({12})
SAMPLED_NON_CALLS = frozenset({1})

NOT_COVERED = [
    *(x for x in ca.NOT_COVERED if x["rule_id"] not in ("doc.scenario_calculations", "doc.template_variants")),
    {
        "rule_id": "doc.template_variants",
        "description": "只支援現行版範本（舊版、非記憶式、KI 不是期末觀察、KO% 不是每期固定往下降 → 範本不支援）；境外人民幣、"
        "標的報價幣別和計價幣別不同轉人工覆核；3 檔以外的標的數、非美元、12 個月以外的天期、Non-Call ≠ 1 轉人工覆核"
        "（待樣本驗證）",
    },
    {
        "rule_id": "doc.snowball_skipped",
        "description": "第 9 項 KO 表每列的自動提前出場紅利（累積紅利）不另外重算（2026-12-03 Yam 決定不算每期累積紅利；"
        "情境一假設出場那期的紅利只和 KO 表該列比）；第 9 項 (2) 定義段、13.(7)～(10)、自動提前出場日的日期本身"
        "（只檢查晚於同列觀察日）、觀察日到出場日與期末訂價日到到期日的天數、情境的條件句與文末註記不核對",
    },
]


def _ts(ctx: IssuerContext) -> CaSnowballTermSheet:
    ts = ctx.ts
    if not isinstance(ts, CaSnowballTermSheet):  # 註冊表只把 Snowball 讀出結果交給這組規則
        raise TypeError("CA Snowball 規則需要 Snowball 說明書的讀出結果")
    return ts


# ---------------------------------------------------------------- 沒有樣本的型態（核對規則 §3.1）


def scope(ctx: IssuerContext) -> CheckResult:
    """境外人民幣轉人工覆核；跨幣別的匯率行同 CA Super Bull（`ca_super_bull.fx_issues`）；標的數、計價幣別、天期、
    Non-Call（讀得到時）不在 `SAMPLED_*` 轉人工覆核（待樣本驗證）。"""
    f = ctx.ts.f
    cz, uls, tenor, fx = f("currency_zh"), f("underlyings"), f("tenor_months"), f("scenario_fx")
    check = kit.doc_check(ctx, "doc.template_variant", "template_variant", "Snowball 型態", cz, uls, tenor, fx)
    if (problem := check.blocked) is not None:
        return problem
    iso = ctx.std.currency_zh_to_iso.get(cz.value)
    issues = fx_issues(cz.value, fx.value, f("underlying_prices"))
    unsampled = []
    if iso == "CNH":
        issues.append(f"計價幣別是{cz.value}（境外人民幣轉人工覆核）")
    elif iso not in SAMPLED_CURRENCIES:
        unsampled.append(f"計價幣別是{cz.value}")
    if len(uls.value) not in SAMPLED_UNDERLYINGS:
        unsampled.append(f"有 {len(uls.value)} 檔標的")
    if tenor.value not in SAMPLED_TENORS:
        unsampled.append(f"天期 {tenor.value} 個月")
    if (nc := f("first_callable_period")).ok and nc.value not in SAMPLED_NON_CALLS:
        unsampled.append(f"Non-Call {nc.value}")
    if unsampled:
        issues.append("、".join(unsampled) + "：沒有樣本，待樣本驗證")
    return check.compare(
        None,
        None,
        ok=not issues,
        fail=S.REVIEW_REQUIRED,
        reason="template_variant_unverified",
        message="；".join(issues) or "記憶式、KI 期末觀察、KO% 每期固定往下降",
        fail_message="；請人工核對",
    )


# ---------------------------------------------------------------- 沒有配息、出場公式、到期紅利（核對規則 §3.2～§3.3）


def no_coupon(ctx: IssuerContext) -> list[CheckResult]:
    return [
        super_bull.fixed("doc.no_coupon", field, name, ctx.ts.f(field), ctx.document)
        for field, name in (
            ("no_coupon_art9", "第 9 項 (1) 主要給付項目沒有配息"),
            ("no_coupon_art13", "第 13 項 (6) 配息日"),
            ("no_coupon_art15", "第 15 項 (4) 最低保證配息率"),
            ("participation_rate", "第 15 項 (5) 參與率"),
        )
    ]


def ko_redemption(ctx: IssuerContext) -> CheckResult:
    return super_bull.fixed(
        "doc.redemption_formula",
        "ko_redemption_formula",
        "第 9 項 (a) 自動提前出場贖回金額",
        ctx.ts.f("ko_redemption_formula"),
        ctx.document,
    )


def maturity_bonus(ctx: IssuerContext) -> CheckResult:
    """第 9 項 (b)(i)「面額 x (100%+x%)」的 x = 年化紅利 × 天期 ÷ 12，依文件位數四捨五入（12 個月時 = 年化紅利）。"""
    f = ctx.ts.f
    annual, tenor, pf = f("coupon_pa_pct"), f("tenor_months"), f("maturity_bonus_pct")
    check = kit.doc_check(ctx, "doc.maturity_bonus", "maturity_bonus_pct", "第 9 項 (b)(i) 到期紅利", annual, tenor, pf)
    if (problem := check.blocked) is not None:
        return problem
    expected = kit.shown(annual.value * tenor.value / 12, pf.value)
    return check.compare(
        expected,
        pf.value,
        tolerance="年化紅利 × 天期 ÷ 12，依文件位數四捨五入後比數值",
        fail_message=f"到期紅利須等於第 16 項年化紅利 {annual.value}% × {tenor.value} ÷ 12",
    )


# ---------------------------------------------------------------- KO 表觀察日（核對規則 §3.4）


def observation_months(ctx: IssuerContext) -> CheckResult:
    """每個觀察日的月數 m（和發行日 + m 個月差 7 個日曆天內、1 ≤ m < 天期、遞增）；Non-Call = 第 1 列的 m。"""
    return super_bull.observation_months(ctx, "第 9 項 KO 表", WORDS)


def observation_order(ctx: IssuerContext) -> CheckResult:
    """同列觀察日 < 自動提前出場日；觀察日逐列遞增；末列觀察日 < 期末訂價日。"""
    f = ctx.ts.f
    table, final = f("ko_table"), f("final_valuation_date")
    rows = [(r.n, r.observation, r.exit) for r in table.value] if table.ok else []
    return super_bull.observation_order(ctx, KO_WHERE, WORDS, table, final, rows)


# ---------------------------------------------------------------- 情境分析（核對規則 §3.5）


NAMES = {
    "assumed": "假設",
    "redemption": "贖回金額",
    "bonus": "出場紅利",
    "shares": "股數",
    "remainder": "剩餘金額",
    "return": "報酬率",
    "annualized": "年化報酬率",
}
KEYS = (
    ("assumed", "redemption", "bonus", "return", "annualized"),
    ("assumed", "redemption", "return", "annualized"),
    ("assumed", "shares", "remainder", "return", "annualized"),
)
RID = super_bull.SCENARIO_RID


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境一（出場）、二（到期未發生界限事件）、三（到期交股）依文件的算式重算；金額與報酬率容許 ±0.01。情境一的紅利另和
    KO 表第 k 列比（對不上轉人工覆核）。"""
    ts = _ts(ctx)
    f, sc = ts.f, ts.scenarios
    denom, tenor, annual, bonus = f("denomination"), f("tenor_months"), f("coupon_pa_pct"), f("maturity_bonus_pct")
    cases = [super_bull.Scenario(n, sc.titles[n - 1], NAMES) for n in (1, 2, 3)]
    bad = kit.first_bad((denom, tenor, annual, bonus))
    if bad is not None:
        return [
            Check(RID, f"{c.tag}_{key}", c.item(key), ctx.document).review(bad)
            for c, keys in zip(cases, KEYS, strict=True)
            for key in keys
        ]
    if not sc.found:
        why = "第 16 項的情境不是剛好「情境分析一：較佳情況」「情境分析二：一般情況」「情境分析三：較差情況」三個"
        return [c.unread(key, why) for c, keys in zip(cases, KEYS, strict=True) for key in keys]
    n = Decimal(denom.value)
    return [
        *_autocall(cases[0], sc, n, annual.value, f("ko_table")),
        *_maturity(cases[1], sc, n, annual.value, bonus.value),
        *delivery.worse(cases[2], sc, n, tenor.value, delivery.CA, scenario_fx(ctx)),
    ]


def _payout_issues(p: Payout, n: Decimal, bonus: Decimal | None) -> tuple[Decimal, list[str]]:
    """贖回金額算式「N × (100% + b%) = A」或「N × T% = A」：N = 面額；寫了 b 和 T 時 T = 100 + b；`bonus` 有值時 b（或 T −
    100）要等於它；A = N × T%（文件位數）。回傳（應有的 A, 問題）。"""
    issues = [] if p.denomination == n else [f"算式中的面額 {p.denomination} 不等於第一章面額 {n}"]
    total = p.total if p.total is not None else 100 + p.bonus
    if p.bonus is not None and p.total is not None and p.total != 100 + p.bonus:
        issues.append(f"{p.total}% 應為 100% + {p.bonus}% = {100 + p.bonus}%")
    written = p.bonus if p.bonus is not None else total - 100
    if bonus is not None and written != bonus:
        issues.append(f"紅利 {written}% 應等於第 9 項 (b)(i) 的到期紅利 {bonus}%")
    expected = kit.shown(n * total / 100, p.amount)
    if not within_tolerance(p.amount, expected):
        issues.append(f"贖回金額 {p.amount} 應為 {n} × {total}% = {expected}")
    return expected, issues


def _returns(c: super_bull.Scenario, hit, amount: Decimal | None, n: Decimal, annual: Decimal) -> list[CheckResult]:
    """總報酬率「(A / N) - 100% = r%」：A = 贖回金額算式、N = 面額、r = A ÷ N − 1（文件位數）；平均年化報酬率 = 年化紅利
    （文件的年化是紅利的年化率，比照 CA FCN 情境一、二年化 = 年利率）。"""
    if hit is None:
        return [c.unread(key, "找不到總報酬率算式") for key in ("return", "annualized")]
    r = hit.value
    expected, issues = super_bull.profit_return_issues(r, amount, n, RETURN_MESSAGES, tolerance=AMOUNT_TOLERANCE)
    out = [c.calc("return", issues, hit, expected=expected, actual=r.pct)]
    want = kit.shown(annual, r.annualized)
    issues = [] if r.annualized == want else [f"平均年化報酬率 {r.annualized}% 應等於第 16 項年化紅利 {annual}%"]
    out.append(c.calc("annualized", issues, hit, expected=want, actual=r.annualized))
    return out


def _autocall(c: super_bull.Scenario, sc, n: Decimal, annual: Decimal, table: ParsedField) -> list[CheckResult]:
    """情境一：假設第 k 個觀察日出場；A = 面額 × (100% + 該期紅利)；該期紅利 = KO 表第 k 列的累積紅利（`_autocall_bonus`）；
    報酬率 = A ÷ 面額 − 1；年化 = 年化紅利。"""
    out = []
    if sc.first is None:
        out.append(c.unread("assumed", "找不到「假設於第k 個自動提前出場觀察日發生自動提前出場事件」"))
    else:
        out.append(c.calc("assumed", [], sc.first, expected=None, actual=f"第{sc.first.value}個"))
    amount = None
    if sc.autocall is None:
        out.append(c.unread("redemption", "找不到「每單位面額×(100%+自動提前出場紅利) = N × (100%+x%) = A」"))
    else:
        amount = sc.autocall.value.amount
        expected, issues = _payout_issues(sc.autocall.value, n, None)
        out.append(c.calc("redemption", issues, sc.autocall, expected=expected, actual=amount))
    out.append(_autocall_bonus(c, sc, table))
    return [*out, *_returns(c, sc.autocall_return, amount, n, annual)]


def _autocall_bonus(c: super_bull.Scenario, sc, table: ParsedField) -> CheckResult:
    """情境一假設第 k 個觀察日出場：贖回比例（100% + b%，或合併寫的 T%）= KO 表第 k 列的自動提前出場紅利（含 100% 的累積
    紅利），表上的值依情境的位數四捨五入後比（Yam 2026-12-03 決定，SNOW-04）。對不上、KO 表沒有第 k 列 → 轉人工覆核，不判
    不一致（紅利欄本身不重算，未涵蓋清單 doc.snowball_skipped）。"""
    if sc.first is None or sc.autocall is None:
        return c.unread("bonus", "找不到情境一的假設出場期數或贖回金額算式，無法和 KO 表的紅利比")
    check = Check(RID, f"{c.tag}_bonus", c.item("bonus")).needs(table)
    if (problem := check.blocked) is not None:
        return problem
    k, p = sc.first.value, sc.autocall.value
    rows = {r.n: r for r in table.value}
    evidence = kit.evidence([*sc.first.lines, *sc.autocall.lines])
    if k not in rows:
        return check.result(
            S.REVIEW_REQUIRED,
            reason="document_inconsistent",
            message=f"情境一假設第 {k} 個觀察日出場，但{KO_WHERE}沒有第 {k} 列，請人工核對",
            evidence=evidence,
        )
    total = p.total if p.total is not None else 100 + p.bonus
    expected = kit.shown(rows[k].bonus, total)
    return check.compare(
        expected,
        total,
        fail=S.REVIEW_REQUIRED,
        reason="document_inconsistent",
        message=f"情境一的贖回比例 = {KO_WHERE}第 {k} 列的自動提前出場紅利 {rows[k].bonus}%（依情境位數四捨五入）",
        fail_message="；兩者不同，請人工核對",
        evidence=[*evidence, *kit.evidence(rows[k].lines)],
    )


def _maturity(c: super_bull.Scenario, sc, n: Decimal, annual: Decimal, bonus: Decimal) -> list[CheckResult]:
    """情境二：假設沒有提前出場、未發生界限事件；A = 面額 × (100% + 到期紅利)，到期紅利 = 第 9 項 (b)(i)；報酬率 = A ÷ 面額
    − 1；年化 = 年化紅利。"""
    out = []
    if sc.maturity_assumed is None:
        out.append(c.unread("assumed", "找不到「假設不曾發生任何自動提前出場事件，界限事件未發生，…」"))
    else:
        out.append(c.calc("assumed", [], sc.maturity_assumed, expected=None, actual="未出場、未發生界限事件"))
    amount = None
    if sc.maturity is None:
        out.append(c.unread("redemption", "找不到「到期贖回金額＝每單位面額×(100%+x%)＝N × T%＝A」"))
    else:
        amount = sc.maturity.value.amount
        expected, issues = _payout_issues(sc.maturity.value, n, bonus)
        out.append(c.calc("redemption", issues, sc.maturity, expected=expected, actual=amount))
    return [*out, *_returns(c, sc.maturity_return, amount, n, annual)]


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """說明書內部規則：只用讀出結果與審查標準（不讀參考條件表）。"""
    return [
        scope(ctx),
        *ca.document_info(ctx),
        *ca.periods(ctx),
        *ca.memory(ctx),
        *no_coupon(ctx),
        ko_redemption(ctx),
        maturity_bonus(ctx),
        observation_months(ctx),
        observation_order(ctx),
        *scenario_calculations(ctx),
    ]

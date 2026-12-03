"""SG Snowball 專屬規則（docs/checker/rules/sg-snowball-check-rules.md）：沒有樣本的型態、到期與自動提前出場公式、紅利的其他
出處、每期 KO% 表與日期表、情境（workflow #667）；代號、ISIN、名稱、幣別、名稱月數、有無自動提前出場與記憶式、KI 照 SG FCN
（rules/sg.py）。

紅利（第 8 項「自動提前出場配息率＝X%×(i/12)」的 X，`field.coupon_pa_pct`，Yam 2026-12-03 決定只比文字、不算每期累積紅利）、
KO 降幅與每期 KO%（`field.ko_step_pct`、`field.ko_levels`）、第 15 項假設、重印價格表、較差情境執行價、審查標準與回填是
各上手共用的規則。情境依文件自己寫的公式驗算；剩餘金額的位數寫法不確定，轉人工覆核。抓不到、歧義或寫法不在範本規格內一律
轉人工覆核。
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal

from ..parsers.sg_snowball import SgSnowballTermSheet
from ..schema import CheckResult, Item
from ..schema import CheckStatus as S
from ..text import squash
from . import ben, kit, sg
from .kit import Check, IssuerContext

ISSUER = sg.ISSUER

# ---------------------------------------------------------------- 待 Yam 確認的暫定做法（本機決策記錄 SNOW-667-*，核對規則 §9）

# SNOW-667-03：有樣本的型態（美元、12 個月、3 檔、每期觀察記憶式、Non-Call 1、第 1 期 KO 100%、KI 到期觀察）；其他轉人工覆核
SAMPLED_CURRENCIES = frozenset({"USD"})
SAMPLED_TENORS = frozenset({12})
SAMPLED_UNDERLYINGS = range(3, 4)
SAMPLED_FIRST_CALLABLE = 1
SAMPLED_FIRST_KO = Decimal(100)
SAMPLED_KI = "AM"
# 第 8 項「自動提前出場配息率＝X%×(i/12)」的分母（年化：一年 12 個月）
MONTHS_PER_YEAR = 12
# 第 15 項情境（範本規格 §3.4）：剛好這四個，依序
SCENARIOS = (("一", "較佳情況"), ("二", "中間情況"), ("三", "較差情況"), ("四", "最差情況"))
Q4 = kit.Q4

NOT_COVERED = [
    *(x for x in sg.NOT_COVERED if x["rule_id"] not in ("doc.template_variants",)),
    {
        "rule_id": "doc.template_variants",
        "description": "只支援現行版範本（樣本 2 份：記憶式、每期觀察、KO% 每期固定往下降、KI 到期觀察；寫法不同或 KO% 不是每期"
        "固定往下降轉人工覆核、不能放行）；美元以外的計價、12 個月以外的天期、3 檔以外的標的數、Non-Call ≠ 1、第 1 期 KO% ≠ 100%"
        "轉人工覆核（待樣本驗證）",
    },
    {
        "rule_id": "doc.snowball_bonus_amounts",
        "description": "每期累積紅利金額不另外計算（Yam 2026-12-03 決定：紅利只比第 8 項的紅利率文字）；情境的剩餘金額（現金交割）"
        "只寫到 2 位以內、等於四捨五入卻不等於第 8 項「無條件進入至小數點第二位」時轉人工覆核",
    },
    {
        "rule_id": "doc.snowball_skipped",
        "description": "第 8 項投資人注意段、收盤價定義、記憶事件觀察期間、第 13 項（範本固定寫「詳情請參閱第一章第 8 項」）、第 14 項 "
        "(1)(2) 不核對",
    },
]


def _ts(ctx: IssuerContext) -> SgSnowballTermSheet:
    ts = ctx.ts
    if not isinstance(ts, SgSnowballTermSheet):  # 註冊表只把 Snowball 讀出結果交給這組規則
        raise TypeError("SG Snowball 規則需要 Snowball 說明書的讀出結果")
    return ts


# ---------------------------------------------------------------- 型態（核對規則 §3.1）


def scope(ctx: IssuerContext) -> CheckResult:
    """沒有樣本的型態轉人工覆核（待樣本驗證）。"""
    f = ctx.ts.f
    deps = [f(x) for x in ("underlyings", "currency_zh", "tenor_months", "first_callable_period", "ko_pct", "ki_type")]
    uls, cz, tenor, k, ko, ki = deps
    check = kit.doc_check(ctx, "doc.template_variant", "template_variant", "Snowball 型態", *deps)
    if (problem := check.blocked) is not None:
        return problem
    issues = []
    if len(uls.value) not in SAMPLED_UNDERLYINGS:
        issues.append(f"有 {len(uls.value)} 檔標的")
    if ctx.std.currency_zh_to_iso.get(squash(cz.value)) not in SAMPLED_CURRENCIES:
        issues.append(f"計價幣別是{cz.value}")
    if tenor.value not in SAMPLED_TENORS:
        issues.append(f"天期 {tenor.value} 個月")
    if k.value != SAMPLED_FIRST_CALLABLE:
        issues.append(f"第一個可提前出場期是第 {k.value} 期")
    if ko.value != SAMPLED_FIRST_KO:
        issues.append(f"第 1 期 KO% 是 {ko.value}%")
    if ki.value != SAMPLED_KI:
        issues.append(f"KI 型態是 {ki.value}")
    return check.compare(
        None,
        None,
        ok=not issues,
        fail=S.REVIEW_REQUIRED,
        reason="template_variant_unverified",
        message="；".join(issues) or "美元、12 個月、3 檔、Non-Call 1、第 1 期 KO 100%、KI 到期觀察",
        fail_message="：沒有樣本，待樣本驗證，請人工核對",
    )


# ---------------------------------------------------------------- 名稱、KI（照 SG FCN，去掉 Snowball 沒有的項目）


def autocall_terms(ctx: IssuerContext) -> list[CheckResult]:
    """有無自動提前出場、記憶式、觀察寫法照 SG FCN；價格表沒有自動提前出場價欄（每期 KO% 在自動提前出場價表，`ko_table`）。"""
    return [r for r in sg.autocall_terms(ctx) if r.field != "underlying_table"]


def ki_terms(ctx: IssuerContext) -> list[CheckResult]:
    """KI 照 SG FCN；第 8 項沒有「連結標的(k)(k=…)表現最差者」那句，不核對最差表現 k 數。"""
    return [r for r in sg.ki_terms(ctx) if r.rule_id != "doc.worst_of_count"]


# ---------------------------------------------------------------- 公式與紅利（核對規則 §3.2～§3.3）


def formulas(ctx: IssuerContext) -> list[CheckResult]:
    """第 8 項自動提前出場贖回公式、(2) 小於下限價交股、第 14 項 (3) 參與率「本商品不適用」（固定寫法）。"""
    return [
        ben.fixed(ctx, "doc.redemption_formula", "autocall_formula", "第 8 項自動提前出場贖回公式"),
        ben.fixed(ctx, "doc.redemption_formula", "delivery_formula", "第 8 項 (2) 小於下限價交股"),
        ben.fixed(ctx, "doc.redemption_formula", "participation_rate", "第 14 項 (3) 參與率"),
    ]


def bonus_formula(ctx: IssuerContext) -> CheckResult:
    """第 8 項「自動提前出場配息率＝X%×(i/12) (i=k~N)」：分母 12（年化）、i 的範圍 = 第一個可提前出場期～期數 = 自動提前出場
    事件「任一評價日i (i=k-N)」。分母不是 12 → 轉人工覆核（寫法沒有樣本）；範圍不符 → 不一致。"""
    f = ctx.ts.f
    pf, k, wording, sched = f("bonus_formula"), f("first_callable_period"), f("ko_wording"), f("autocall_schedule")
    check = kit.doc_check(
        ctx, "doc.bonus_formula", "bonus_formula", "第 8 項自動提前出場配息率的期別", pf, k, wording, sched
    )
    if (problem := check.blocked) is not None:
        return problem
    _, n, a, b = pf.value
    periods = sched.value.periods
    if n != MONTHS_PER_YEAR:
        return check.compare(
            f"i/{MONTHS_PER_YEAR}",
            f"i/{n}",
            ok=False,
            fail=S.REVIEW_REQUIRED,
            reason="template_variant_unverified",
            fail_message="：分母不是 12，寫法沒有樣本，請人工核對",
        )
    expected = f"i={k.value}~{periods}"
    issues = []
    if (a, b) != (k.value, periods):
        issues.append(f"配息率的範圍寫 i={a}~{b}")
    if (wording.value.get("k"), wording.value.get("n")) != (a, b):
        issues.append(f"自動提前出場事件寫 i={wording.value.get('k')}-{wording.value.get('n')}")
    return check.compare(
        expected,
        f"i={a}~{b}",
        ok=not issues,
        message="；".join(issues),
        fail_message="（須為第一個可提前出場期～期數，且等於自動提前出場事件的評價日範圍）",
    )


def maturity(ctx: IssuerContext) -> CheckResult:
    """第 8 項 (1) 到期贖回金額 = 每單位面額 ×(100% + 紅利 × 期數 ÷ 12)，依說明書顯示位數四捨五入（= 最後一期自動提前出場的
    比例；樣本：12 個月、12 期）。說明書沒寫這條等式（由 2 份樣本推得，SNOW-667-13）：對不上時轉人工覆核，不判不一致。"""
    f = ctx.ts.f
    pf, bonus, sched = f("maturity_redemption_pct"), f("coupon_pa_pct"), f("autocall_schedule")
    check = kit.doc_check(ctx, "doc.redemption_pct", "maturity_redemption_pct", "第 8 項到期贖回金額", pf, bonus, sched)
    if (problem := check.blocked) is not None:
        return problem
    periods = sched.value.periods
    expected = kit.shown(100 + bonus.value * periods / MONTHS_PER_YEAR, pf.value)
    return check.compare(
        expected,
        pf.value,
        fail=S.REVIEW_REQUIRED,
        reason="document_inconsistent",
        message=f"100% + 紅利 {bonus.value}% × {periods} ÷ {MONTHS_PER_YEAR}",
        fail_message="：到期贖回比例和最後一期自動提前出場的比例不同（這條等式由樣本推得，待 Yam 確認），請人工核對",
    )


def bonus(ctx: IssuerContext) -> list[CheckResult]:
    """紅利的其他出處（第 15 項假設「自動提前出場配息率＝X% p.a.」、情境一算式「[100%+X%×(i/12)]」）= 第 8 項紅利，只比數值。"""
    return ben.bonus_mentions(ctx, _ts(ctx).bonus_mentions, "須等於第 8 項的自動提前出場配息率（只比數值）")


# ---------------------------------------------------------------- 每期 KO% 表與日期表（核對規則 §3.5）


def schedule(ctx: IssuerContext) -> list[CheckResult]:
    """第 12 項 (8) 日期表：末列標「（最終評價日）」、其他列不標；第 8 項自動提前出場事件的期數 = 日期表期數。第 8 項自動提前
    出場價表：期數與每列評價日 = 日期表、末列標「（最終評價日）」。期數、評價日與自動提前出場日順序、末期日期由共用規則
    （rules/schedule.py）檢查。"""
    f = ctx.ts.f
    table, wording, ko_dates = f("date_table"), f("ko_wording"), _ts(ctx).ko_dates
    out = []
    issues = []
    if table.ok:
        rows, last = table.value["rows"], table.value["rows"][-1]["period"]
        marked = table.value["final_label_rows"]
        if marked != [last]:
            issues.append(
                f"「（最終評價日）」標在第 {'、'.join(map(str, marked)) or '（沒有）'} 期，應只標末列第 {last} 期"
            )
        if wording.ok and wording.value.get("n") != len(rows):
            issues.append(f"第 8 項「任一評價日i (i=…-{wording.value.get('n')})」的期數不等於日期表 {len(rows)} 期")
    out.append(
        kit.structure_check(ctx, "schedule.row_labels", "row_labels", "日期表末列標籤", [table, wording], issues)
    )

    issues = []
    if table.ok and ko_dates.ok:
        pricing = [r["pricing"] for r in table.value["rows"]]
        dates = ko_dates.value["dates"]
        if len(dates) != len(pricing):
            issues.append(f"自動提前出場價表有 {len(dates)} 期，日期表有 {len(pricing)} 期")
        else:
            bad = [str(i) for i, (a, b) in enumerate(zip(dates, pricing, strict=True), start=1) if a != b]
            if bad:
                issues.append("第 " + "、".join(bad) + " 期評價日和日期表不同")
        if ko_dates.value["final"] != [len(dates)]:
            issues.append("自動提前出場價表的「（最終評價日）」不是只標在末列")
    out.append(
        kit.structure_check(
            ctx, "schedule.ko_table_dates", "ko_table_dates", "自動提前出場價表的評價日", [table, ko_dates], issues
        )
    )
    return out


# ---------------------------------------------------------------- 第 15 項情境（核對規則 §3.6）


def scenario_terms(ctx: IssuerContext) -> CheckResult:
    """第 15 項情境剛好四個，依序較佳、中間、較差、最差；不同 → 轉人工覆核（算式讀法依這四種寫法）。"""
    sec = _ts(ctx).snowball
    got = tuple((s.number, squash(s.title)) for s in sec.scenarios)
    check = Check("doc.scenario_terms", "scenario_terms", Item.expected("第 15 項情境種類"), ctx.document)
    return check.compare(
        "、".join(f"情境{n}：{t}" for n, t in SCENARIOS),
        "、".join(f"情境{n}：{t}" for n, t in got) or "（沒有情境）",
        ok=got == SCENARIOS,
        fail=S.REVIEW_REQUIRED,
        reason="scenario_unknown_wording",
        evidence=kit.evidence(s.lines[0] for s in sec.scenarios),
        fail_message="：情境的數量、順序或標題不在範本規格內（較佳、中間、較差、最差情況）",
    )


def calculations(ctx: IssuerContext) -> list[CheckResult]:
    """各情境依說明書自己寫的公式驗算（核對規則 §3.6）；情境種類不對時只出 `doc.scenario_terms`（轉人工）。"""
    ts = _ts(ctx)
    f, sec, rid = ts.f, ts.snowball, "doc.scenario_calculations"
    deps = [
        f(x)
        for x in ("denomination", "tenor_months", "first_callable_period", "coupon_pa_pct", "maturity_redemption_pct")
    ]
    if tuple((s.number, squash(s.title)) for s in sec.scenarios) != SCENARIOS:
        return []
    bad = next((p for p in deps if not p.ok), None)
    if bad is not None or sec.total is None:
        why = Check(rid, "scenario_calculations", Item.expected("第 15 項情境算式"), ctx.document)
        return [
            why.review(bad)
            if bad is not None
            else why.result(
                S.REVIEW_REQUIRED,
                reason="scenario_unknown_wording",
                message="第 15 項假設找不到「總投資金額 = U單位面額 = N」",
            )
        ]
    denom, tenor, k, bonus_pct, maturity_pct = (Decimal(p.value) for p in deps)
    units = sec.total.value.units
    total = denom * units
    out = []
    for s in sec.scenarios:
        tag = f"情境{s.number}"
        if s.number in ("一", "二"):
            out.extend(_profit(rid, tag, s, denom, units, total, tenor, k, bonus_pct, maturity_pct, s.number == "一"))
        else:
            out.extend(_worse(rid, tag, s, denom, units, total, tenor))
    return out


def _review(rid: str, field: str, name: str, why: str, s) -> CheckResult:
    return kit.calc_result(rid, field, name, [why], kit.evidence(s.lines[:1]), review=True)


def _profit(rid, tag, s, denom, units, total, tenor, k, bonus_pct, maturity_pct, autocall) -> list[CheckResult]:
    """情境一（第 k 個評價日自動提前出場）：贖回比例 = 100% + 紅利 × i/12；情境二（到期、最差標的 ≥ 下限價）：贖回比例 = 第 8 項
    到期公式。贖回金額 = 總投資金額 × 比例；總報酬率 = 贖回金額 ÷ 總投資金額 − 1；平均年化報酬率 = 總報酬率 × 12 ÷ 持有月數
    （情境一 i、情境二天期）。都依說明書顯示位數四捨五入。"""
    out = []
    months = None
    if autocall:
        if s.assumed is None:
            out.append(
                _review(
                    rid,
                    f"{tag}_assumed",
                    f"{tag}假設的自動提前出場時點",
                    "找不到「假設於第 i 個評價日，發生自動提前出場事件」",
                    s,
                )
            )
        else:
            i = s.assumed.value
            months = i
            out.append(
                kit.calc_result(
                    rid,
                    f"{tag}_assumed",
                    f"{tag}假設的自動提前出場時點",
                    [] if i >= k else [f"第 {i} 個評價日在第一個可提前出場期（第 {int(k)} 期）之前"],
                    kit.evidence(s.assumed.lines),
                    expected=f"第{int(k)}個評價日以後",
                    actual=f"第{i}個評價日",
                )
            )
    else:
        months = tenor
    name = f"{tag}{'自動提前出場' if autocall else '到期'}贖回金額"
    if s.redemption is None:
        out.append(_review(rid, f"{tag}_redemption", name, f"找不到{name}算式", s))
        return out
    r = s.redemption.value
    issues = []
    if r.units != units or r.denomination != denom:
        issues.append(f"算式的單位數 {r.units}、面額 {r.denomination} 應為假設的 {units} 單位、第一章面額 {denom}")
    if autocall:
        if r.bonus != bonus_pct or r.n != MONTHS_PER_YEAR or (months is not None and r.i != months):
            issues.append(
                f"比例應為 [100%+{bonus_pct}%×({months}/{MONTHS_PER_YEAR})]，算式寫 [100%+{r.bonus}%×({r.i}/{r.n})]"
            )
        if r.total != total:
            issues.append(f"總投資金額 {r.total} 應為 {total}")
        exact_pct = 100 + bonus_pct * Decimal(months or 0) / MONTHS_PER_YEAR
    else:
        exact_pct = maturity_pct
    want_pct = kit.shown(exact_pct, r.pct)
    if r.pct != want_pct:
        issues.append(f"贖回比例 {r.pct}% 應為 {want_pct}%")
    want_amount = kit.shown(total * exact_pct / 100, r.amount)
    if r.amount != want_amount:
        issues.append(f"贖回金額 {r.amount} 應為 {total} × {exact_pct}% = {want_amount}")
    out.append(
        kit.calc_result(
            rid,
            f"{tag}_redemption",
            name,
            issues,
            kit.evidence(s.redemption.lines),
            expected=want_amount,
            actual=r.amount,
        )
    )
    if s.profit is None:
        out.append(_review(rid, f"{tag}_return", f"{tag}總報酬率", "找不到總報酬率算式", s))
        return out
    p = s.profit.value
    exact = exact_pct - 100
    issues = []
    if p.amount != r.amount or p.total != total:
        issues.append(f"總報酬率算式寫 [{p.amount} / {p.total}]，應為 [{r.amount} / {total}]")
    want = kit.shown(exact, p.pct)
    if p.pct != want:
        issues.append(f"總報酬率 {p.pct}% 應為 {want}%")
    out.append(
        kit.calc_result(
            rid, f"{tag}_return", f"{tag}總報酬率", issues, kit.evidence(s.profit.lines), expected=want, actual=p.pct
        )
    )
    if months:
        want = kit.shown(exact * MONTHS_PER_YEAR / Decimal(months), p.annualized)
        issues = (
            [] if p.annualized == want else [f"平均年化報酬率 {p.annualized}% 應為總報酬率 × 12 ÷ {months} = {want}%"]
        )
        out.append(
            kit.calc_result(
                rid,
                f"{tag}_annualized",
                f"{tag}平均年化報酬率",
                issues,
                kit.evidence(s.profit.lines),
                expected=want,
                actual=p.annualized,
            )
        )
    return out


def _cash(w, units: int) -> tuple[list[str], bool]:
    """剩餘金額與持有現金：（不一致的說明, 是否要轉人工覆核）。剩餘金額 = 收盤價 × 畸零數無條件進入至 2 位（第 8 項的算法），
    或照實際乘積寫、小數超過 2 位（到文件位數四捨五入或無條件進入；Yam 2026-12-03 決定，SNOW-667-05）都通過；只寫到 2 位以內、
    等於四捨五入卻不等於無條件進入的寫法沒有決定，轉人工覆核。持有現金 = 剩餘金額 × 單位數（依文件位數四捨五入）。"""
    exact = w.cash_close * w.fraction
    formula = exact.quantize(kit.Q2, ROUND_CEILING)
    issues = []
    unit = Decimal(1).scaleb(w.cash.as_tuple().exponent)
    if unit < kit.Q2:  # 小數超過 2 位：實際乘積的寫法
        ok = w.cash in (formula, exact.quantize(unit, ROUND_HALF_UP), exact.quantize(unit, ROUND_CEILING))
        review = False
    else:
        ok = w.cash == formula or w.cash == kit.shown(exact, w.cash)
        review = ok and w.cash != formula
    if not ok:
        issues.append(
            f"剩餘金額 {w.cash} 應為 {w.cash_close} × {w.fraction} = {exact} 無條件進入至 2 位（{formula}），"
            "或照實際乘積寫到文件位數"
        )
    if w.total_cash is None:
        issues.append("找不到持有現金")
        return issues, False
    held = w.cash * units
    if not (w.total_cash == held or w.total_cash == kit.shown(held, w.total_cash)):
        issues.append(f"持有現金 {w.total_cash} 應為剩餘金額 {w.cash} × {units} = {held}")
    return issues, review


def _worse(rid, tag, s, denom, units, total, tenor) -> list[CheckResult]:
    """情境三、四（最差標的 < 下限價，交股）：數額 = 面額 ÷ 執行價，無條件進入 4 位；應實際交付數 = 向下取整；總單位 = 單位數 ×
    應實際交付數；現金結算總報酬率 = 收盤價 ÷ 執行價 − 1，平均年化 = 總報酬率 × 12 ÷ 天期（依顯示位數四捨五入）。收盤價是試算值
    本身不核對；執行價由共用規則 `scenario.strike` 和價格表比。剩餘金額（現金交割）與持有現金：第 8 項寫無條件進入至小數點第二位，
    = 收盤價 × 畸零數無條件進入至 2 位、持有現金 = 剩餘金額 × 單位數 → 通過；照實際乘積的位數四捨五入（樣本寫法：剩餘金額
    寫 4 位、持有現金 2 或 3 位）也通過（Yam 2026-12-03 決定，SNOW-667-05）；其他值 → 不一致（`_cash`）。"""
    w = s.worse
    out = []
    if w is None or w.close is None:
        return [
            _review(
                rid,
                f"{tag}_shares",
                f"{tag}數額與應實際交付數",
                "找不到「最差表現之連結標的(k=n)收盤價=…小於…」假設句",
                s,
            )
        ]
    if w.quantity is None or w.strike is None:
        return [_review(rid, f"{tag}_shares", f"{tag}數額與應實際交付數", "找不到數額算式", s)]
    ev = kit.evidence(s.shares_lines or s.lines[:1])
    issues = []
    if w.denomination != denom:
        issues.append(f"數額算式的面額 {w.denomination} 不等於第一章面額 {denom}")
    want_q = (denom / w.strike).quantize(Q4, ROUND_CEILING) if w.strike else None
    if w.quantity != want_q:
        issues.append(f"數額 {w.quantity} 應為 {denom} ÷ {w.strike} = {want_q}（無條件進入至 4 位）")
    whole = int(w.quantity.quantize(Decimal(1), ROUND_DOWN))
    if w.whole is None:
        issues.append("找不到應實際交付數")
    elif w.whole != whole:
        issues.append(f"應實際交付數 {w.whole} 應為 {w.quantity} 向下取整 = {whole}")
    if w.units is None or w.total_units is None:
        issues.append("找不到「總投資金額＝U單位面額，因此，到期日將獲得應實際交付數…單位」")
    elif w.units != units or w.total_units != units * whole:
        issues.append(f"到期日將獲得 {w.total_units} 單位，應為 {units} × {whole} = {units * whole}")
    out.append(
        kit.calc_result(
            rid, f"{tag}_shares", f"{tag}數額與應實際交付數", issues, ev, expected=want_q, actual=w.quantity
        )
    )

    name = f"{tag}剩餘金額（現金交割）"
    issues = []
    if w.cash is None or w.fraction is None:
        out.append(_review(rid, f"{tag}_cash", name, "找不到現金交割算式", s))
    else:
        if w.cash_close != w.close:
            issues.append(f"現金交割算式的收盤價 {w.cash_close} 與假設句的 {w.close} 不同")
        if w.fraction != w.quantity - whole:
            issues.append(f"畸零數 {w.fraction} 應為 {w.quantity} − {whole} = {w.quantity - whole}")
        if not issues:
            issues, review = _cash(w, units)
            if review and not issues:
                why = (
                    f"剩餘金額 {w.cash}：第 8 項寫無條件進入至小數點第二位，情境卻寫成四捨五入到 2 位以內的值，"
                    "請人工核對"
                )
                out.append(_review(rid, f"{tag}_cash", name, why, s))
                issues = None
        if issues is not None:
            out.append(
                kit.calc_result(
                    rid, f"{tag}_cash", name, issues, kit.evidence(s.lines[:1]), expected=None, actual=w.cash
                )
            )

    if w.pct is None:
        out.append(_review(rid, f"{tag}_return", f"{tag}總報酬率", "找不到現金結算總報酬率算式", s))
        return out
    issues = []
    if w.close2 != w.close:
        issues.append(f"總報酬率算式的收盤價 {w.close2} 與假設句的 {w.close} 不同")
    if w.strike2 != w.strike:
        issues.append(f"總報酬率算式的執行價 {w.strike2} 與數額算式的 {w.strike} 不同")
    if w.total != total or w.divisor != total:
        issues.append(f"總報酬率算式的總投資金額 {w.total}／{w.divisor} 應為 {total}")
    exact = w.close / w.strike * 100 - 100 if w.strike else None
    want = kit.shown(exact, w.pct) if exact is not None else None
    if w.pct != want:
        issues.append(f"總報酬率 {w.pct}% 應為 {w.close} ÷ {w.strike} − 1 = {want}%")
    out.append(
        kit.calc_result(
            rid, f"{tag}_return", f"{tag}總報酬率", issues, kit.evidence(s.lines[:1]), expected=want, actual=w.pct
        )
    )
    want = kit.shown(exact * MONTHS_PER_YEAR / tenor, w.annualized) if exact is not None and tenor else None
    issues = [] if w.annualized == want else [f"平均年化報酬率 {w.annualized}% 應為總報酬率 × 12 ÷ {tenor} = {want}%"]
    out.append(
        kit.calc_result(
            rid,
            f"{tag}_annualized",
            f"{tag}平均年化報酬率",
            issues,
            kit.evidence(s.lines[:1]),
            expected=want,
            actual=w.annualized,
        )
    )
    return out


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """說明書內部規則：只用讀出結果與審查標準（不讀參考條件表）。"""
    return [
        scope(ctx),
        *sg.document_info(ctx),
        *sg.periods(ctx),
        *autocall_terms(ctx),
        *ki_terms(ctx),
        *formulas(ctx),
        bonus_formula(ctx),
        maturity(ctx),
        *bonus(ctx),
        *schedule(ctx),
        scenario_terms(ctx),
        *calculations(ctx),
    ]

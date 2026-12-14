"""JPM DACN 專屬規則（docs/checker/rules/jpm-dacn-check-rules.md，workflow #643）：沒有樣本的型態、保證期數 g = Non-Call、
區間配息期別 = 第 g + 1 期到天期、第 15 項情境配息算式的期別與驗算（用文件寫的 n/N，同 #575 的決定）；其他說明書內部規則照
JPM FCN（rules/jpm.py）。

配息門檻 %（`field.coupon_barrier_pct`，N1 定義比執行價 → 執行價 %）、情境假設與配息算式的年利率、本金（`scenario.params`；
情境不交平均年化報酬率）、審查標準（名稱樣板 `product_names.DACN`）與回填是各上手共用的規則。抓不到、歧義或寫法不在範本
規格內一律轉人工覆核。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from ..parsers.dacn import CouponRow
from ..parsers.jpm_dacn import Scenario
from ..schema import CheckResult
from . import dacn, jpm, kit
from .kit import IssuerContext

ISSUER = jpm.ISSUER
REFERENCE_FIELDS = jpm.REFERENCE_FIELDS
PERIODS_RID = dacn.PERIODS_RID
CALC_RID = "doc.scenario_calculations"
TOLERANCE = "依文件寫的 n、N 驗算，四捨五入（half-up）；日圓到整數、其他幣別到小數點以下 2 位"
YEN = "日圓"  # 日圓金額寫到整數，其他幣別寫到小數點以下 2 位（探勘：5 份樣本一致）


def _basket_memory(ctx: IssuerContext) -> list[str]:
    """多標的非記憶式沒有樣本（單一標的不分記憶式，有樣本）。"""
    uls, memory = ctx.ts.f("underlyings"), ctx.ts.f("ko_memory")
    return ["多標的非記憶式"] if uls.ok and len(uls.value) > 1 and memory.ok and not memory.value else []


def _count(ctx: IssuerContext) -> list[str]:
    """標的檔數：樣本有 1、3、4 檔；2 檔同 JPM FCN 版面（有樣本），5 檔沒有。"""
    uls = ctx.ts.f("underlyings")
    return [f"{len(uls.value)} 檔標的"] if uls.ok and len(uls.value) > 4 else []


def _date_table(ctx: IssuerContext) -> list[str]:
    """日期表排法：樣本都是 D-4（評價日、配息支付日、觀察期間起始日、觀察期間終止日）。"""
    table = ctx.ts.f("date_table")
    return [f"日期表 {table.value['kind']} 排法"] if table.ok and table.value["kind"] != "D-4" else []


SAMPLED = kit.Sampled(
    item="DACN 型態",
    summary="JPM DACN 樣本只有美元、日圓計價、標的報價幣別同計價幣別、KO 每日觀察、多標的記憶式或單一標的、1～4 檔標的、KI 無或到期"
    "觀察、保證 1 期 = Non-Call 1、日期表 D-4 排法",
    checks=(
        kit.currency(("USD", "JPY"), quanto=True),
        kit.ko("ko_observation", memory_only=False),
        _basket_memory,
        _count,
        # 每期觀察（MKI）沒有樣本，另由 kit.monthly_ki 維持人工（#386），不寫「待樣本驗證」
        kit.ki(("none", "AM", "P")),
        dacn.guaranteed((1,)),
        kit.non_call((1,)),
        _date_table,
    ),
    manual=(kit.monthly_ki,),
    not_covered="依規則推得、待樣本驗證（轉人工覆核）：美元、日圓以外的計價幣別、Quanto、KO 每期觀察、多標的非記憶式、"
    "KI 每日觀察、5 檔標的、保證期數或 Non-Call 不是 1、日期表不是 D-4 排法；KI 每期觀察（MKI）維持人工（#386）；"
    "寫法和現行版不同的範本不支援（不看交易日早晚）",
)

NOT_COVERED = [
    *(x for x in jpm.NOT_COVERED if x["rule_id"] not in ("doc.scenario_calculations", "doc.template_variants")),
    {
        "rule_id": "doc.accrual_calculations",
        "description": "區間配息的 N1、N2、n 與各期實際配息金額不核對（只核對第 8 項的固定寫法、年利率、配息門檻 = 執行價、"
        "保證期數與區間配息期別；ADR 0030）",
    },
    {
        "rule_id": "doc.scenario_calculations",
        "description": "第 15 項情境核對假設價格表 = 第 9 項價格表、假設本金與各情境重複寫出的本金 = 面額、配息算式的年利率、"
        "情境 (iii) 交割股數算式的執行價 = 第 9 項、金額旁的幣別，並用文件寫的 n/N 驗算各情境配息算式（固定列、區間配息列，"
        "同 #575）；情境假設的天數 n/N 本身、平均年化報酬率、假設收盤價、適用匯率、交割股數與剩餘金額不核對",
    },
    SAMPLED.entry,
]


def accrual_range(ctx: IssuerContext) -> list[CheckResult]:
    """第 8 項區間配息 `第a~T個配息金額` 的期別 = 第 g + 1 期到天期（核對規則 §3.3）。"""
    return [
        dacn.accrual_range(
            ctx,
            "第 I 部分第 8 項區間配息期別",
            "「第a~T個配息金額」須從保證期數 g + 1 起到天期（第 12 項商品期間）",
        )
    ]


def _scenarios(ctx: IssuerContext) -> list[Scenario]:
    return list(ctx.ts.f("scenario_coupons").value)


def scenario_periods(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息算式的期別（核對規則 §3.5）：固定列只有一行 `第1~g個`（`doc.scenario_guaranteed_periods`）；情境 (ii)、(iii)
    另有一行區間配息列 `第g+1~T個`（T = 天期），情境 (i)（第 g 期出場）沒有（`doc.coupon_periods`）。"""
    f = ctx.ts.f
    g, tenor = f(dacn.GUARANTEED), f("tenor_months")
    out = []
    for sc in _scenarios(ctx):
        key = f"情境{sc.number}"
        fixed_name = f"第 I 部分第 15 項{sc.case}固定配息列的期別"
        if sc.problem:
            out.append(
                dacn.unreadable(
                    ctx, dacn.SCENARIO_GUARANTEED_RID, f"{key}_guaranteed_periods", fixed_name, sc.lines, sc.problem
                )
            )
            continue
        fixed = [r for r in sc.rows if r.fixed]
        accrual = [r for r in sc.rows if not r.fixed]
        check = dacn.scenario_guaranteed(ctx, key, fixed_name, g)
        if (problem := check.blocked) is None:
            lead = dacn.leading_fixed(sc.rows)
            out.append(
                check.compare(
                    f"1～{g.value}",
                    dacn.row_spans(fixed),
                    ok=lead is not None and lead.last == g.value,
                    evidence=dacn.row_evidence(fixed or sc.rows),
                    fail_message="第一行須是固定配息「第1個（第1~g個）配息金額」，g = 第 8 項的保證期數",
                )
            )
        else:
            out.append(problem)
        name = f"第 I 部分第 15 項{sc.case}區間配息列的期別"
        if sc.number == 1:
            check = kit.doc_check(ctx, PERIODS_RID, f"{key}_accrual_periods", name)
            out.append(
                check.compare(
                    None,
                    dacn.row_spans(accrual),
                    ok=not accrual,
                    evidence=dacn.row_evidence(sc.rows),
                    fail_message="情境 (i) 在第一個可提前出場期出場，只有固定配息列",
                )
            )
            continue
        check = kit.doc_check(ctx, PERIODS_RID, f"{key}_accrual_periods", name, g, tenor)
        if (problem := check.blocked) is not None:
            out.append(problem)
            continue
        first, last = dacn.accrual_span(g.value, tenor.value)
        ok = len(accrual) == 1 and (accrual[0].first, accrual[0].last) == (first, last)
        out.append(
            check.compare(
                f"{first}～{last}",
                dacn.row_spans(accrual),
                ok=ok and sc.rows[-1] is accrual[0],
                evidence=dacn.row_evidence(sc.rows),
                fail_message="固定配息列之後須是一行區間配息「第g+1~T個配息金額」，T = 天期",
            )
        )
    return out


def _step(row: CouponRow) -> Decimal:
    return Decimal(1) if row.currency == YEN else kit.Q2


def _issues(row: CouponRow) -> list[str]:
    step = _step(row)
    if row.fixed:
        expected = (row.denomination * row.rate / 1200).quantize(step, ROUND_HALF_UP)
        if expected == row.amount:
            return []
        places = "整數" if step == 1 else "小數點以下 2 位"
        return [f"固定配息 {row.amount} 應為 {row.denomination} × {row.rate}% ÷ 12 = {expected}（四捨五入到{places}）"]
    assert row.days is not None and row.total_days is not None
    return dacn.accrual_coupon_issues(
        "區間配息", row.amount, row.denomination, row.rate, row.days, row.total_days, step, per_year=12
    )


def scenario_calculations(ctx: IssuerContext) -> list[CheckResult]:
    """情境配息算式驗算（核對規則 §3.6）：固定列 A = D × Y% ÷ 12、區間配息列 B = D × Y% ÷ 12 × n ÷ N（四捨五入 half-up；
    日圓到整數、其他幣別到小數點以下 2 位）；每個情境一筆。N 是 0 → 轉人工覆核。年利率與面額另由共用情境規則核對。"""
    out = []
    for sc in _scenarios(ctx):
        field, name = f"情境{sc.number}_coupons", f"第 I 部分第 15 項{sc.case}配息算式"
        if sc.problem:
            out.append(dacn.unreadable(ctx, CALC_RID, field, name, sc.lines, sc.problem))
            continue
        out.append(
            dacn.verdict(
                kit.doc_check(ctx, CALC_RID, field, name),
                [x for r in sc.rows for x in _issues(r)],
                dacn.row_evidence(sc.rows),
                TOLERANCE,
                incalculable=any(r.total_days == 0 for r in sc.rows),
            )
        )
    return out


def run_all(ctx: IssuerContext) -> list[CheckResult]:
    """JPM FCN 的說明書內部規則，加上 DACN 專屬規則。"""
    return [
        *jpm.run_all(ctx),
        kit.template_variant(ctx, SAMPLED),
        dacn.guaranteed_periods(ctx, 8, source="配息公式「第1個（第1~g個）配息金額」"),
        *accrual_range(ctx),
        *scenario_periods(ctx),
        *scenario_calculations(ctx),
    ]

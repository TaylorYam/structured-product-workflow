"""核對規則的共用工具：規則的輸入（Context）、產生核對結果、缺值轉人工覆核、讀參考條件表的值、轉型與比對，以及沒有樣本的
型態轉人工（`Sampled`：每個規則 module 宣告一次）。

規則只接收標準化後的說明書欄位、參考條件表欄位與審查標準；不讀檔、不改來源值。
說明書欄位一律經 `read_standard` 以標準欄位名稱讀取（例如 `trade_date`、`strike_pct`）。
抓不到、歧義、未知值一律轉人工覆核，不猜值。
每筆結果都要帶項目（`Item`：中文名稱與預期值出處），名稱寫在規則旁；錯訊只依項目組句（Issue #91）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Container, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, NamedTuple, Protocol

from ..config import IssuerStandard, ReferenceFormat, ReviewStandard
from ..fields import PRICE_FIELDS
from ..investor_sheet import IisSheet
from ..orders.reference import OrderRecord
from ..schema import CheckResult, DocKind, Evidence, FieldStatus, Item, OrderValue, ParsedField
from ..schema import CheckStatus as S
from ..standard_fields import Occurrence, TermSheet, is_standard, not_provided
from ..text import squash
from ..trading_calendar import TradingCalendar


class RuleContext(Protocol):
    """兩種規則輸入共同的部分：結果工具（`standard_field`、`order_value`、`occurrences_of`）只依賴這些。"""

    ts: TermSheet
    document: DocKind  # 被核對的文件，訊息提到它時用它的稱呼

    @property
    def issuer_std(self) -> IssuerStandard: ...

    @property
    def sheet_source(self) -> str: ...

    def sheet_field(self, key: str) -> OrderValue | None: ...


class _IssuerStandardOf:
    std: ReviewStandard
    issuer: str  # 上手代號；上手專屬的審查標準值由 issuer_std 依此解析

    @property
    def issuer_std(self) -> IssuerStandard:
        return self.std.for_issuer(self.issuer)


@dataclass
class Context(_IssuerStandardOf):
    """各上手共用的規則（參考條件表欄位、Non-Call、回填、審查標準）與投資人須知規則的輸入：被核對文件的讀出結果、
    參考條件表的列與格式設定。

    被核對的是哪份文件只在這裡講一次（`document`）：規則的訊息提到被核對的文件時用它的稱呼，
    錯訊的文件那一邊也依結果記下的文件種類組句。投資人須知（ADR 0007）另帶頁數、檔名前 12 碼與同商品說明書。
    """

    ts: TermSheet  # 被核對文件的讀出結果（投資人須知時是 IisSheet，同樣以 f／full_text 讀欄位）
    order: OrderRecord  # 參考條件表的列：值、Excel 欄名與儲存格位置（回填規則也從這裡讀）
    std: ReviewStandard
    fmt: ReferenceFormat
    issuer: str
    document: DocKind = DocKind.TERM_SHEET
    pages: int | None = None  # 投資人須知：PDF 頁數
    file_code: str = ""  # 投資人須知：檔名前 12 碼
    term_sheet: TermSheet | None = None  # 投資人須知：同商品說明書（這批沒有、讀不到或沒有配對成功時為 None）

    @property
    def sheet_source(self) -> str:
        return self.order.source

    def sheet_field(self, key: str) -> OrderValue | None:
        return self.order.get(key)

    @property
    def iis(self) -> IisSheet:
        """投資人須知的讀出結果（投資人須知規則用；說明書沒有）。"""
        if not isinstance(self.ts, IisSheet):
            raise TypeError("核對的不是投資人須知，沒有投資人須知讀出結果")
        return self.ts

    def provides(self, name: str) -> bool:
        """投資人須知範本有沒有這個欄位；不在其中的不核對。"""
        return self.iis.provides(name)


@dataclass
class IssuerContext(_IssuerStandardOf):
    """上手說明書內部規則的輸入：讀出結果、審查標準、上手代號，不含參考條件表（ADR 0009）。

    唯一例外是上手在註冊表宣告的參考條件表欄位（`Issuer.reference_fields`），只有這些讀得到。
    """

    ts: TermSheet
    std: ReviewStandard
    issuer: str
    declared: Mapping[str, OrderValue | None]  # 上手宣告的參考條件表欄位 → 該列的值
    sheet_source: str
    calendar: TradingCalendar  # 交易所假日表：推算一籃子預定交易日（Issue #208）
    document: DocKind = DocKind.TERM_SHEET  # 上手說明書內部規則只核對說明書
    pages: int | None = None  # 說明書 PDF 頁數（含沒有文字層的頁；頁首總頁數規則用）

    def sheet_field(self, key: str) -> OrderValue | None:
        if key not in self.declared:
            raise ValueError(
                f"{self.issuer} 的說明書內部規則讀了未宣告的參考條件表欄位「{key}」（見 Issuer.reference_fields）"
            )
        return self.declared[key]


# ---------------------------------------------------------------- 兩家上手共用的項目名稱

PRICE_ITEM = {pf.key: pf.header for pf in PRICE_FIELDS}  # 同 Excel 欄名 UL_n_<名稱>
PRICE_LABEL = {"strike": "執行價", "ko": "KO 價", "ki": "下限價（觸及生效價）"}  # 價格推算結果的欄位與說明書內部規則用
HEADER_PCT_ITEM = {
    "strike": "價格表執行價格欄頭百分比",
    "ko": "價格表 KO 價格欄頭百分比",
    "ki": "價格表 KI 價格欄頭百分比",
}


def price_item(n: int, col: str) -> str:
    """第 n 檔標的（從 1 起）某價格的項目名稱，例：UL_2 KO價。"""
    return f"UL_{n} {PRICE_ITEM[col]}"


# ---------------------------------------------------------------- 共用

Q4 = Decimal("0.0001")  # 價格與月配息率四捨五入到 4 位
Q2 = Decimal("0.01")  # 金額（情境配息與損益）四捨五入到 2 位


def monthly_of_annual(annual: Decimal) -> Decimal:
    """月配息率 = 年利率 ÷ 12，四捨五入（half-up）到 4 位：GS、Natixis、CA、BBVA、UBS、Nomura 說明書與 Nomura、BBVA
    投資人須知的月配息率推算（Issue #248、#261、#297）。"""
    return (annual / 12).quantize(Q4, ROUND_HALF_UP)


TRADING_DAY_TOLERANCE = "一籃子預定交易日：跳過週末與所有標的交易所的休市日（交易所假日表）"


UNCERTAIN_TRADING_DAY = "trading_calendar_uncertain"  # 原因碼：無法確認期始日是否因交易所假日順延


class StartVerdict(NamedTuple):
    """一個期始日的判定：通過、不一致或需人工覆核，以及不通過時的說明（「應為 <日期>」，無法確認時附原因）。"""

    status: S
    note: str = ""


def period_start(ctx: IssuerContext, prev_end: dt.date, start: dt.date) -> StartVerdict:
    """提前出場觀察期的期始日 vs 前一期期末日後的下一個一籃子預定交易日（標的取自標準欄位 `underlyings`，Issue #208）。

    相等 → 通過。假日只會讓期始日往後延，所以比推算結果早、或落在週末或已知休市日，一定不一致；
    比推算結果晚、而推算結果無法確定（讀不到標的、標的交易所不在假日表、超出涵蓋範圍）時轉人工覆核。"""
    u = read_standard(ctx.ts, "underlyings")
    tickers = u.value if u.ok else None
    following = ctx.calendar.next_trading_day(prev_end, tickers)
    if start == following.day:
        return StartVerdict(S.PASS)
    note = f"應為 {following.day}"
    if following.uncertain and start > following.day and not ctx.calendar.closed(start, tickers):
        return StartVerdict(S.REVIEW_REQUIRED, f"{note}（{following.uncertain}）")
    return StartVerdict(S.MISMATCH, note)


def uncertain_start(check: Check, notes: Sequence[str], **detail: Any) -> CheckResult:
    """期始日都只是無法確認（沒有確定不一致的）：轉人工覆核並寫出各期應為哪一天與原因；`detail` 同 `Check.result`。"""
    return check.result(
        S.REVIEW_REQUIRED,
        reason=UNCERTAIN_TRADING_DAY,
        message="無法確認期始日是否因交易所假日順延：" + "；".join(notes),
        tolerance=TRADING_DAY_TOLERANCE,
        **detail,
    )


def shown(value: Decimal, like: Decimal) -> Decimal:
    """依說明書顯示位數（`like` 的小數位數）四捨五入（half-up）。"""
    exp = like.as_tuple().exponent
    return value.quantize(Decimal(1).scaleb(exp), ROUND_HALF_UP) if isinstance(exp, int) else value


SCENARIO_PRICE_ROUNDING = "等於標的表，或期初價格 × % 依文件位數四捨五入／無條件捨去"


def scenario_price_ok(actual: Decimal, table: Decimal, initial: Decimal | None, pct: Decimal | None) -> bool:
    """情境文字的執行價／下限價（Issue #259）：等於標的表的值，或等於期初價格 × `pct`% 依 `actual` 的位數四捨五入
    或無條件捨去（期初 × % 剛好在 5 時，有發行機構表上四捨五入、情境捨去）。`initial`／`pct` 讀不到時只看標的表。"""
    if actual == table:
        return True
    exp = actual.as_tuple().exponent
    if initial is None or pct is None or not isinstance(exp, int):
        return False
    exact, step = initial * pct / 100, Decimal(1).scaleb(exp)
    return actual in (exact.quantize(step, ROUND_HALF_UP), exact.quantize(step, ROUND_DOWN))


def field_value(ts: TermSheet, name: str) -> Any:
    """標準欄位讀得到時的值，否則 None（只用來輔助判斷，讀不到不另外報）。"""
    pf = read_standard(ts, name)
    return pf.value if pf.ok else None


def cumulative_coupon_issues(
    label: str, actual: Decimal, per: Decimal, periods: int, base: Decimal, rate: Decimal, step: Decimal
) -> list[str]:
    """累積配息兩種算法都接受（Issue #244；發行機構同一份說明書裡兩種都用）：四捨五入後的每期配息 `per` × 期數，
    或本金 `base` × 月配息率 `rate`% × 期數再四捨五入到每期配息的位數 `step`。兩種都不符時錯訊列出兩個預期值。"""
    rounded = per * periods
    exact = (base * rate / 100 * periods).quantize(step, ROUND_HALF_UP)
    if actual in (rounded, exact):
        return []
    other = "" if exact == rounded else f"，或 {base} × {rate}% × {periods} 期 = {exact}"
    return [f"{label} {actual} 應為每期配息 {per} × {periods} 期 = {rounded}{other}"]


def read_standard(ts: TermSheet, name: str) -> ParsedField:
    """共用規則讀說明書欄位的唯一方式：只能讀標準欄位；上手 adapter 沒交出時視為缺漏，相關規則轉人工覆核。"""
    if not is_standard(name):
        raise ValueError(f"{name} 不是標準欄位；共用規則需要的欄位要先加進 standard_fields.STANDARD_FIELDS")
    try:
        return ts.f(name)
    except KeyError:  # adapter 未照契約實作 f 時也不讓整份說明書變成執行錯誤
        return not_provided(name)


def standard_field(ctx: RuleContext, name: str) -> ParsedField:
    return read_standard(ctx.ts, name)


MISSING = object()  # 參數沒給（和明確給 None 分開）


@dataclass(frozen=True)
class Check:
    """一條核對結果的身分：規則、欄位、項目、所屬文件；掛上依賴的欄位後產生結果。

    規則的四段式只寫一次在這裡：依賴的欄位（`needs`）第一個有問題的就轉人工覆核（`blocked`，同 `doc_review`），
    都沒問題才比對（`compare`）；證據預設是全部依賴欄位的證據，參考條件表來源（`ov`）寫進 `order_source`。
    `expected` 是人工覆核時也要顯示的預期值（例：表上的值、審查標準）；`compare` 另給顯示用的預期值時以它為準。
    """

    rule_id: str
    field: str
    item: Item
    document: DocKind = DocKind.TERM_SHEET
    deps: tuple[ParsedField, ...] = ()
    ov: tuple[OrderValue | None, ...] = ()
    expected: Any = None

    def needs(self, *deps: ParsedField) -> Check:
        """掛上依賴的欄位（依序；第一個有問題的決定人工覆核的原因）。"""
        return replace(self, deps=(*self.deps, *deps))

    @property
    def blocked(self) -> CheckResult | None:
        """第一個有問題的依賴欄位的人工覆核結果；都沒問題時為 None。"""
        bad = next((pf for pf in self.deps if not pf.ok), None)
        return None if bad is None else self.review(bad)

    def review(self, pf: ParsedField, *, expected: Any = MISSING) -> CheckResult:
        """被核對文件的欄位讀不到、歧義或不合法：轉人工覆核，說明以文件稱呼開頭。"""
        reason, msg = DOC_REASON.get(pf.status, ("document_not_applicable", "判定此欄位不適用"))
        detail = f"：{pf.note}" if pf.note else ""
        return self.result(
            S.REVIEW_REQUIRED,
            expected=self.expected if expected is MISSING else expected,
            actual=pf.candidates or None,
            evidence=pf.evidence,
            reason=reason,
            message=f"{self.document}{msg}{detail}",
        )

    def not_applicable(self, pf: ParsedField) -> CheckResult:
        """被核對文件明確判定不適用的欄位（例：範本沒有）：不核對，結果為不適用並附說明。"""
        first = self.ov[0] if self.ov else None
        return self.result(
            S.NOT_APPLICABLE,
            expected=first.value if first is not None else None,
            evidence=pf.evidence,
            message=pf.note or f"{self.document}判定此欄位不適用",
        )

    def result(
        self,
        status: S,
        *,
        expected: Any = None,
        actual: Any = None,
        reason: str = "",
        message: str = "",
        tolerance: str | None = None,
        evidence: Sequence[Evidence] | None = None,
    ) -> CheckResult:
        """任意狀態的結果；證據沒給時是全部依賴欄位的證據。"""
        if evidence is None:
            evidence = [e for pf in self.deps for e in pf.evidence]
        return CheckResult(
            rule_id=self.rule_id,
            field=self.field,
            status=status,
            expected=expected,
            actual=actual,
            tolerance=tolerance,
            reason_code=reason,
            message=message,
            document_evidence=list(evidence),
            order_source=[o.source for o in self.ov if o is not None],
            item=self.item,
            document=self.document,
        )

    def compare(
        self,
        expected: Any,
        actual: Any,
        *,
        ok: bool | None = None,
        fail: S = S.MISMATCH,
        reason: str = "value_mismatch",
        message: str = "",
        fail_message: str = "",
        tolerance: str | None = None,
        evidence: Sequence[Evidence] | None = None,
    ) -> CheckResult:
        """依賴欄位都沒問題時比對（預設相等，`ok` 另給判定）：成立為 PASS，否則為 `fail` 並附 `reason`；
        `message` 一律寫，`fail_message` 只在不成立時接在後面。"""
        if (problem := self.blocked) is not None:
            return problem
        good = expected == actual if ok is None else ok
        return self.result(
            S.PASS if good else fail,
            expected=expected,
            actual=actual,
            reason="" if good else reason,
            message=message if good else message + fail_message,
            tolerance=tolerance,
            evidence=evidence,
        )


def result(rule_id: str, field: str, status: S, *, item: Item, **detail: Any) -> CheckResult:
    """`Check(...).result(...)` 的捷徑，給結果身分只用一次的呼叫端（backfill、batch、測試）：`detail` 同 `Check.result`，
    另可帶 `ov`、`pf`（證據來源）、`document`。規則檔一律直接用 `Check`。"""
    pf = detail.pop("pf", None)
    if pf is not None and detail.get("evidence") is None:
        detail["evidence"] = pf.evidence
    check = Check(
        rule_id, field, item, detail.pop("document", DocKind.TERM_SHEET), ov=tuple(detail.pop("ov", None) or ())
    )
    return check.result(status, **detail)


DOC_REASON = {  # 說明前面接被核對文件的稱呼（例：說明書抓不到此欄位）
    FieldStatus.MISSING: ("document_missing", "抓不到此欄位"),
    FieldStatus.AMBIGUOUS: ("document_ambiguous", "出現多個不同的值"),
    FieldStatus.INVALID: ("document_invalid", "的值無法辨識"),
}


def doc_review(
    rule_id: str,
    field: str,
    pf: ParsedField,
    expected: Any = None,
    ov: list[OrderValue | None] | None = None,
    *,
    item: Item,
    document: DocKind = DocKind.TERM_SHEET,
) -> CheckResult:
    """`Check(...).review(pf)` 的捷徑（結果身分只用一次的呼叫端）：被核對文件的欄位讀不到、歧義或不合法，轉人工覆核。"""
    return Check(rule_id, field, item, document, ov=tuple(ov or ()), expected=expected).review(pf)


def doc_not_applicable(
    rule_id: str,
    field: str,
    pf: ParsedField,
    ov: list[OrderValue | None] | None = None,
    *,
    item: Item,
    document: DocKind = DocKind.TERM_SHEET,
) -> CheckResult:
    """`Check(...).not_applicable(pf)` 的捷徑。"""
    return Check(rule_id, field, item, document, ov=tuple(ov or ())).not_applicable(pf)


def order_review(
    rule_id: str, field: str, ov: OrderValue | None, pf: ParsedField | None, reason: str, message: str, *, name: str
) -> CheckResult:
    """參考條件表的值有問題：項目是那一欄（以 Excel 欄名為名稱；沒有這欄時用 `name`）。"""
    return Check(rule_id, field, Item.column(name, [ov]), ov=(ov,)).result(
        S.REVIEW_REQUIRED,
        expected=ov.value if ov else None,
        actual=pf.value if pf and pf.ok else None,
        evidence=pf.evidence if pf else [],
        reason=reason,
        message=message,
    )


def to_decimal(v: Any) -> Decimal | None:
    if isinstance(v, Decimal):
        return v
    if isinstance(v, str):
        try:
            return Decimal(v.strip())
        except InvalidOperation:
            return None
    return None


def to_int(v: Any) -> int | None:
    d = to_decimal(v)
    if d is None or d != d.to_integral_value():
        return None
    return int(d)


def to_date(v: Any) -> dt.date | None:
    return v if isinstance(v, dt.date) and not isinstance(v, dt.datetime) else None


def order_value(
    ctx: RuleContext,
    key: str,
    rule_id: str,
    field: str,
    pf: ParsedField | None,
    convert: Callable[[Any], Any],
    what: str,
    *,
    name: str,
) -> tuple[Any, OrderValue | None, CheckResult | None]:
    """取得並轉換參考條件表欄位；缺漏或格式錯誤時回傳 REVIEW 結果（項目見 `order_review`）。"""
    ov = ctx.sheet_field(key)
    if ov is None or ov.value is None:
        return (
            None,
            ov,
            order_review(rule_id, field, ov, pf, "order_missing", f"{ctx.sheet_source}沒有此欄位或值為空白", name=name),
        )
    v = convert(ov.value)
    if v is None:
        problem = order_review(rule_id, field, ov, pf, "order_invalid", f"{ctx.sheet_source}的值不是{what}", name=name)
        return None, ov, problem
    return v, ov, None


KI_LABEL = {"none": "無 KI", "AM": "到期觀察", "D": "每日觀察", "P": "每期觀察", "M": "每月觀察（Monthly KI）"}


def doc_ki(pf: ParsedField) -> str | None:
    """說明書 KI 型態（標準欄位 `ki_type`）；無 KI 可用 NOT_APPLICABLE 狀態交出。抓不到或未知值回傳 None。"""
    if pf.status in (FieldStatus.PRESENT, FieldStatus.NOT_APPLICABLE) and pf.value in KI_LABEL:
        return pf.value
    return None


def cmp_pct(order_v: Decimal, doc_v: Decimal) -> tuple[bool, Decimal]:
    """百分比：下單值依說明書顯示位數四捨五入（half-up）後比對。"""
    q = shown(order_v, doc_v)
    return q == doc_v, q


def occurrences_of(
    ctx: RuleContext, rid: str, name: str, item: Item
) -> tuple[tuple[Occurrence, ...], CheckResult | None]:
    """讀出處清單型的標準欄位；上手沒交出時回傳一筆人工覆核結果（項目為 `item`），範本沒有（不適用）時沒有出處也沒有結果。"""
    container = standard_field(ctx, name)
    if container.status == FieldStatus.NOT_APPLICABLE:
        return (), None
    if not container.ok:
        return (), doc_review(rid, name, container, item=item, document=ctx.document)
    return container.value, None


# ---------------------------------------------------------------- 上手說明書內部規則共用（MS、BNP；Issue #196）


def price_cells(rows: list[dict]) -> list[str]:
    """價格表各格依列、欄順序（千分位、保留小數位），放進結果的預期值／實際值，看得出逐格比了哪些價格
    （BBVA #305、JPM #315、CA #319、DBS #321）。"""
    return [f"{v:,}" for row in rows for v in row.values()]


def first_bad(deps: Sequence[ParsedField]) -> ParsedField | None:
    """依賴欄位中第一個讀不到、歧義或不合法的；全部可用時為 None。"""
    return next((p for p in deps if not p.ok), None)


def doc_check(ctx: IssuerContext, rid: str, field: str, name: str, *deps: ParsedField) -> Check:
    """文件內部比對的結果身分：項目名稱為 `name`（預期值來自同一份文件其他位置），依賴欄位有問題轉人工覆核。"""
    return Check(rid, field, Item.expected(name), ctx.document).needs(*deps)


def structure_check(
    ctx: IssuerContext, rid: str, field: str, name: str, deps, issues: Sequence[str], tolerance: str | None = None
) -> CheckResult:
    """結構檢查（例：日期表）：`issues` 為不成立的說明，全部成立才通過。"""
    return doc_check(ctx, rid, field, name, *deps).compare(
        None, None, ok=not issues, reason="schedule_inconsistent", message="；".join(issues), tolerance=tolerance
    )


def evidence(lines) -> list[Evidence]:
    """原文行 → 證據。"""
    return [Evidence.of(ln) for ln in lines]


def calc_result(
    rid: str,
    field: str,
    item: Item | str,
    issues: Sequence[str],
    evidence: list[Evidence],
    *,
    review: bool = False,
    expected: Any = None,
    actual: Any = None,
    ov: Sequence[OrderValue | None] = (),
) -> CheckResult:
    """算式驗算的結果：`item` 為項目（或預期值來自說明書時的項目名稱）；`issues` 為不成立的說明；
    `review` 表示寫法未知（轉人工覆核）而不是算錯。"""
    item = Item.expected(item) if isinstance(item, str) else item
    return Check(rid, field, item, ov=tuple(ov)).compare(
        expected,
        actual,
        ok=not issues,
        fail=S.REVIEW_REQUIRED if review else S.MISMATCH,
        reason="scenario_unknown_wording" if review else "value_mismatch",
        message="；".join(issues),
        evidence=evidence,
    )


def annual_rate(ctx: IssuerContext, rid: str, field: str) -> tuple[Any, OrderValue | None, CheckResult | None]:
    """參考條件表年利率（上手以 reference_fields 宣告）；（值, 儲存格, 有問題時的人工覆核結果）。"""
    return order_value(ctx, "coupon_pa_pct", rid, field, None, to_decimal, "數字", name="年利率 %")


def rate_mentions(
    ctx: IssuerContext,
    rid: str,
    field: str,
    what: str,
    mentions,
    compare: Callable[[Decimal, Decimal], tuple[bool, Decimal]],
    tolerance: str,
    message: Callable[[Decimal], str],
) -> list[CheckResult]:
    """說明書每個出處（`parsers.common.Mention`）一筆，與參考條件表年利率推得的值比對；讀不到或出現多個轉人工覆核。

    `compare(年利率, 說明書值)` 回傳（是否一致, 顯示的預期值）；`message(年利率)` 為推算說明。
    """
    annual, ov, problem = annual_rate(ctx, rid, field)
    if problem:
        return [problem]
    out = []
    for m in mentions:
        check = Check(rid, field, Item.derived(f"{what} %（{m.where}）", [ov]), ctx.document, ov=(ov,))
        if m.value is None:
            out.append(
                check.result(
                    S.REVIEW_REQUIRED,
                    evidence=list(m.evidence),
                    reason="document_missing",
                    message=f"說明書{m.where}找不到{what}或出現多個",
                )
            )
            continue
        ok, shown_value = compare(annual, m.value)
        out.append(
            check.compare(
                shown_value, m.value, ok=ok, evidence=list(m.evidence), tolerance=tolerance, message=message(annual)
            )
        )
    return out


# ---------------------------------------------------------------- 沒有樣本的型態轉人工覆核（核對規則 §3.1，workflow #725）

UNVERIFIED = "template_variant_unverified"  # 原因碼：寫法或型態沒有樣本（待樣本驗證）、或維持人工的型態

# 型態的一項（Aspect）：讀出結果 → 不在樣本內的描述（依序；讀不到的欄位由各自的規則轉人工，這裡不報）
Aspect = Callable[[IssuerContext], list[str]]


@dataclass(frozen=True)
class Wording:
    """型態檢查錯訊的組法：沒有樣本的描述以 `join` 相接、後接 `unverified`（`{summary}` 換成 `Sampled.summary`）成一段；
    維持人工的描述各自一段（`manual_first` 時排在前面）；各段以「；」相接，結尾接 `close`。"""

    join: str
    unverified: str
    close: str
    manual_first: bool = False


# DACN：「日圓計價、單一標的待樣本驗證（…樣本只有…）」
PENDING = Wording("、", "待樣本驗證（{summary}）", "，請人工核對")
# HSBC、MS、SG 的 BEN／Super Bull／Snowball：「有 3 檔標的；計價幣別是日圓：沒有樣本，待樣本驗證，請人工核對」
NO_SAMPLE = Wording("；", "：沒有樣本，待樣本驗證", "，請人工核對")


@dataclass(frozen=True, kw_only=True)
class Sampled:
    """一個規則 module 有樣本的型態，只在這裡宣告一次：`checks` 依序檢查、沒有樣本的描述依 `wording` 併成錯訊；`manual` 是
    有樣本、但使用者決定維持人工的型態，描述本身就是錯訊、不寫「待樣本驗證」（例：BNP DACN 的 MKI，`monthly_ki`）。

    `item` 是項目名稱（例「DACN 型態」）；`needs` 是型態檢查依賴的欄位，第一個讀不到的轉人工覆核、不看型態——aspect 靠它保證
    這些欄位讀得到，可直接取值（DACN 不設：aspect 自己略過讀不到的欄位，由各自的規則轉人工）；`passed` 是通過時的訊息（文字或依讀出結果組）；`summary` 是錯訊括號裡的說明
    （`PENDING` 用，例「Nomura DACN 樣本只有…」）；`not_covered` 是核對紀錄 `NOT_COVERED` 的型態說明（`entry`）。"""

    item: str
    checks: Sequence[Aspect] = ()
    manual: Sequence[Aspect] = ()
    needs: tuple[str, ...] = ()
    passed: str | Callable[[IssuerContext], str] = ""
    summary: str = ""
    wording: Wording = PENDING
    not_covered: str = ""

    @property
    def entry(self) -> dict[str, str]:
        """核對紀錄 `NOT_COVERED` 的型態條目（`doc.template_variants`）。"""
        return {"rule_id": "doc.template_variants", "description": self.not_covered}


def template_variant(ctx: IssuerContext, sampled: Sampled) -> CheckResult:
    """沒有樣本的型態（待樣本驗證）與維持人工的型態轉人工覆核（核對規則 §3.1）；`needs` 的欄位讀不到時轉人工覆核。"""
    check = doc_check(ctx, "doc.template_variant", "template_variant", sampled.item, *map(ctx.ts.f, sampled.needs))
    if (problem := check.blocked) is not None:
        return problem
    w = sampled.wording
    issues = [x for aspect in sampled.checks for x in aspect(ctx)]
    group = [w.join.join(issues) + w.unverified.format(summary=sampled.summary)] if issues else []
    manual = [x for aspect in sampled.manual for x in aspect(ctx)]
    parts = [*manual, *group] if w.manual_first else [*group, *manual]
    passed = sampled.passed(ctx) if callable(sampled.passed) else sampled.passed
    return check.compare(
        None,
        None,
        ok=not parts,
        fail=S.REVIEW_REQUIRED,
        reason=UNVERIFIED,
        message="；".join(parts) + w.close if parts else passed,
    )


def ko(field: str = "ko_wording", kind: Callable[[Any], str] = lambda v: v, *, memory_only: bool = True) -> Aspect:
    """KO 每日觀察＋記憶式：`kind` 把 `field` 的值轉成 `D`／`P`／`none`（無自動提前出場時不看記憶式）；`memory_only` 為
    False 時非記憶式也有樣本（UBS、JPM、HSBC DACN）。"""

    def check(ctx: IssuerContext) -> list[str]:
        f = ctx.ts.f
        wording, memory = f(field), f("ko_memory")
        t = kind(wording.value) if wording.ok else None
        out = []
        if t is not None and t != "D":
            out.append("KO 每期觀察" if t == "P" else "無自動提前出場")
        if memory_only and memory.ok and not memory.value and t != "none":
            out.append("非記憶式")
        return out

    return check


def baskets(ctx: IssuerContext) -> list[str]:
    """多標的。"""
    uls = ctx.ts.f("underlyings")
    return ["單一標的"] if uls.ok and len(uls.value) < 2 else []


def underlyings(supported: Container[int], *, say: str = "有 {} 檔標的") -> Aspect:
    """標的數（`say` 的 `{}` 換成標的數）。"""

    def check(ctx: IssuerContext) -> list[str]:
        uls = ctx.ts.f("underlyings")
        return [say.format(len(uls.value))] if uls.ok and len(uls.value) not in supported else []

    return check


def ki(supported: tuple[str, ...]) -> Aspect:
    """KI 型態（`KI_LABEL` 的代碼）。"""

    def check(ctx: IssuerContext) -> list[str]:
        k = doc_ki(ctx.ts.f("ki_type"))
        return [f"KI {KI_LABEL[k]}"] if k is not None and k not in supported else []

    return check


def monthly_ki(ctx: IssuerContext) -> list[str]:
    """KI 每期觀察（MKI）維持人工（workflow #386／#403；有樣本也不開放，所以不寫「待樣本驗證」）。"""
    return ["每期觀察 KI 維持人工處理（#386）"] if doc_ki(ctx.ts.f("ki_type")) == "P" else []


def currency(supported: Container[str], *, quanto: bool = False, say: str = "{}計價", squashed: bool = False) -> Aspect:
    """計價幣別（ISO；`say` 的 `{}` 換成文件寫的幣別）；`quanto` 另看標的報價幣別和計價幣別相同（表1 每列的幣別）；
    `squashed` 時先去掉幣別字裡的空白再換 ISO（SG）。"""

    def check(ctx: IssuerContext) -> list[str]:
        f = ctx.ts.f
        cz = f("currency_zh")
        out = []
        if cz.ok and ctx.std.currency_zh_to_iso.get(squash(cz.value) if squashed else cz.value) not in supported:
            out.append(say.format(cz.value))
        if quanto:
            rows = f("underlying_prices")
            if cz.ok and rows.ok and any(r.currency and r.currency != cz.value for r in rows.value):
                out.append("Quanto（標的報價幣別和計價幣別不同）")
        return out

    return check


def tenor(supported: Container[int]) -> Aspect:
    """天期（月）。"""

    def check(ctx: IssuerContext) -> list[str]:
        t = ctx.ts.f("tenor_months")
        return [f"天期 {t.value} 個月"] if t.ok and t.value not in supported else []

    return check


def guaranteed(supported: tuple[int, ...], field: str = "guaranteed_periods") -> Aspect:
    """配息公式保證全額配息的期數（讀出欄位 `field`；BARC 的 `guaranteed_periods` 是提前出場表的保證配息期，配息公式的
    另叫 `coupon_guaranteed_periods`）。"""

    def check(ctx: IssuerContext) -> list[str]:
        g = ctx.ts.f(field)
        return [f"保證 {g.value} 期"] if g.ok and g.value not in supported else []

    return check


def non_call(supported: Container[int], *, say: str = "Non-Call {}") -> Aspect:
    """第一個可提前出場期（`say` 的 `{}` 換成期數）。"""

    def check(ctx: IssuerContext) -> list[str]:
        k = ctx.ts.f("first_callable_period")
        return [say.format(k.value)] if k.ok and k.value not in supported else []

    return check

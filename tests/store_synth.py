"""不連資料庫的「資料庫裡的這檔」（`product_store.Stored`，#721）：純規則的測試用它，不必走匯入管線。資料全部虛構。

`stored` 是測試裡唯一手建 `Stored` 的地方：沒給的商品欄位是空白（同資料庫的 NULL），鎖住的原因照 `read_many`
的算法。畫面的值（`fields`）用正式的 `product_record.columns_of` 換成資料庫欄位，和起單資料匯入寫進去的一樣；
個別欄位再用關鍵字參數（資料庫的欄名）蓋過。核對條件、標的價格、比價日、存續狀態等由呼叫端給。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal

from sp_workflow.product_record import PRODUCT_COLUMNS, UnderlyingPrice, columns_of
from sp_workflow.product_store import CheckTermsState, Lifecycle, PricingState, Stored, _locked_reason
from sp_workflow.status import CheckTerms, ProductSource

DENOMINATIONS = {"USD": Decimal(10000), "JPY": Decimal(1000000)}  # 幣別 → 單位面額（同 order_synth.CONFIG）
CALCULATED_AT = dt.datetime(2026, 10, 16, 9, 0, tzinfo=dt.UTC)
DONE = CheckTermsState(CheckTerms.DONE, "", dt.date(2026, 10, 16), CALCULATED_AT)  # 核對條件算到完成


def stored(
    tdcc: str,
    *,
    fields: Mapping[str, object] | None = None,
    source: str = ProductSource.ORDER,
    isin: str | None = None,
    locked_at: dt.datetime | None = None,
    check: CheckTermsState | None = None,
    prices: tuple[UnderlyingPrice, ...] = (),
    autocall: Mapping[int, dt.date | None] | None = None,
    branches: tuple[tuple[str, Decimal], ...] = (),
    lifecycle: Lifecycle | None = None,
    pricing: PricingState | None = None,
    **columns: object,
) -> Stored:
    """資料庫裡的一檔：`fields` 是畫面的值（沒給時商品欄位全部空白），`columns` 是蓋過的資料庫欄（欄名打錯時報錯）。"""
    unknown = set(columns) - set(PRODUCT_COLUMNS)
    if unknown:
        raise TypeError(f"不是 workflow.product 的欄：{sorted(unknown)}")
    values = dict.fromkeys(PRODUCT_COLUMNS) if fields is None else columns_of(fields, None, DENOMINATIONS)
    values.update(columns)
    return Stored(
        tdcc=tdcc,
        columns=values,
        source=source,
        isin=isin,
        locked_at=locked_at,
        locked_reason=_locked_reason(source, locked_at),
        check=check,
        prices=tuple(prices),
        autocall=None if autocall is None else dict(autocall),
        branches=tuple(branches),
        lifecycle=lifecycle,
        pricing=pricing,
    )

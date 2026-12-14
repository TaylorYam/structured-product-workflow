"""寫入資料庫之後接著做的事（#723，`sp_workflow.after_write`）：重算核對條件、比價、留步驟紀錄。

不連資料庫：政策本身（比價、重算的容錯與錯誤紀錄）用假的連線；「這檔這次的結果」（`Observation.of`）不用 Tk。
連資料庫：「後續失敗時寫入照樣保留」（ADR 0012）只在這裡測一組——每個接後續動作的視窗動作各一個 case，對真的
PostgreSQL，資料全部虛構；另一條連線（`pg`）看得到寫入，才算真的 commit 了。步驟紀錄的容錯在 `test_step_records`。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

import test_legacy_backfill as legacy
import test_manual_check as manual
import test_product_backfill as other
from db_synth import csv_price, price, seed_mailbox, trade, write_daily, write_price_csv
from fcn_checker.check_config import ConfigPaths
from order_synth import CONFIG, A, open_terms, order_row
from sp_workflow import after_write, window_actions
from sp_workflow.after_write import NO_CALENDAR, Observation, Outcome, observe, recalc_from, recalc_with
from sp_workflow.check_terms import CheckTermsError
from sp_workflow.lifecycle import LifecycleError
from sp_workflow.observation import EventChange, ObservationReceipt
from sp_workflow.product_store import PricingState, read
from sp_workflow.product_terms import drafts_from
from sp_workflow.status import Pricing
from sp_workflow.stock_splits import Split
from test_close_prices import write_history
from test_eln_whitelist import write_whitelist
from test_risk_level import OCT_15, import_order, import_prices, vol_price
from test_window_actions import PATHS, FakeConnection, broken_recalculation, count, error_records, no_holidays

# ---------------------------------------------------------------- 政策本身（不連資料庫）


def test_a_crashed_observation_is_recorded_and_still_kept_in_the_result(monkeypatch, installed_error_log) -> None:
    def broken(conn, calendar, **kwargs):
        raise RuntimeError("壞掉了")

    monkeypatch.setattr(after_write, "observe_all", broken)

    observation = observe(FakeConnection(), object())

    assert observation.error == "比價程式出錯（RuntimeError：壞掉了）", "畫面上的訊息不變"
    (record,) = error_records(installed_error_log)
    assert record["action"] == "比價" and record["type"] == "RuntimeError" and "broken" in record["traceback"]


def test_an_expected_observation_failure_is_not_recorded(monkeypatch, installed_error_log) -> None:
    def refused(conn, calendar, **kwargs):
        raise LifecycleError("比價日不對\n第二行")

    monkeypatch.setattr(after_write, "observe_all", refused)

    assert observe(FakeConnection(), object()).error == "比價日不對", "只放第一行"
    assert error_records(installed_error_log) == []


def test_without_a_calendar_nothing_is_observed() -> None:
    assert (
        observe(object(), None)
        == Observation(error=NO_CALENDAR)
        == Observation(error="讀不到交易所假日表，這次沒有比價")
    )


def test_a_recalculation_error_keeps_only_its_first_line(monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise CheckTermsError("找不到交易所假日表設定檔\n第二行")

    monkeypatch.setattr(after_write, "recalculate", broken)

    assert recalc_with(FakeConnection(), CONFIG) == after_write.Recalc(error="找不到交易所假日表設定檔")


def test_unreadable_settings_are_a_recalculation_error(tmp_path: Path) -> None:
    calc = recalc_from(object(), no_holidays(tmp_path))

    assert calc.receipt is None and calc.config is None
    assert "沒有這個檔.toml" in calc.error and "\n" not in calc.error


# ---------------------------------------------------------------- 這檔這次的結果（`Observation.of`，不用 Tk）

OTHER = "029199990009"
DAY = dt.date(2026, 12, 18)


def state(tdcc: str, status: str = Pricing.ON_BOOK) -> PricingState:
    return PricingState(tdcc, status, "", DAY, True)


def test_one_products_outcome_comes_from_its_own_lines() -> None:
    change = EventChange(A, (("KO", "2026-11-18", None),), ())
    found = ObservationReceipt(
        DAY,
        (state(OTHER, Pricing.EXITED), state(A)),
        (EventChange(OTHER, (), (("KO", "2026-12-17", None),)), change),
        2,
        ((OTHER, "已有顧客贖回"),),
    )
    observation = Observation(found)

    assert observation.of(A) == Outcome(True, state(A), change, None)
    assert observation.of(OTHER).write_error == "已有顧客贖回"
    assert observation.of("147199990001") == Outcome(True), "比價有跑、這檔不在範圍"
    assert observation.changes == found.changes


@pytest.mark.parametrize("observation", [Observation(), Observation(error=NO_CALENDAR)])
def test_without_a_finished_observation_there_is_no_outcome(observation: Observation) -> None:
    assert observation.of(A) == Outcome() and not observation.of(A).observed
    assert observation.changes == ()


# ---------------------------------------------------------------- 後續失敗時寫入照樣保留（連資料庫）

Run = Callable[[object, ConfigPaths], object]  # 動作的結果（`AfterWrite`、拆股登記、起單資料匯入）


@dataclass(frozen=True)
class Case:
    """一個接後續動作的視窗動作：`prepare` 準備資料、回傳執行動作的 function；`written` 是寫入看得到了。"""

    prepare: Callable[[object, Path], Run]
    written: Callable[[object], bool]
    recalcs: bool = False
    observes: bool = True
    without_calendar: Observation | None = None  # 讀不到假日表時照樣寫入：比價的結果；讀不到就不寫的是 None


def daily(pg, tmp_path: Path) -> Run:
    seed_mailbox(pg)
    path = write_daily(tmp_path / "d.xlsx", [trade(A, "Amy", "北區", 100000)], [price("AAA UW Equity")])
    return lambda settings, paths: window_actions.run_daily_import(settings, path, paths, prices=True)


def price_csv(pg, tmp_path: Path) -> Run:
    path = write_price_csv(tmp_path / "MarketData_20261015.csv", [csv_price("AAA UW")])
    return lambda settings, paths: window_actions.run_price_csv(settings, path, paths)


def close_history(pg, tmp_path: Path) -> Run:
    path = write_history(tmp_path / "HP.xlsx", [["AAA", "AAA UW Equity", "虛構", 10, 11, 12, 13, 14]])
    return lambda settings, paths: window_actions.import_close_history(settings, path, paths)


def legacy_products(pg, tmp_path: Path) -> Run:
    legacy.locked(pg, legacy.A)
    path = legacy.write_sheet(tmp_path / "庫存總表.xlsx", [legacy.sheet_row(legacy.A)])
    return lambda settings, paths: window_actions.import_legacy_products(settings, path, paths)


def other_products(pg, tmp_path: Path) -> Run:
    path = other.write_sheet(tmp_path / "x.xlsx", [other.express(other.A)])
    return lambda settings, paths: window_actions.import_other_products(settings, path, paths)


def manual_check(pg, tmp_path: Path) -> Run:
    manual.ready(pg, tmp_path)
    opened = open_terms(pg, A)
    return lambda settings, paths: window_actions.manual_check(settings, opened, manual.entry())


def autocall(pg, tmp_path: Path) -> Run:
    manual.old_layout(pg, tmp_path)
    opened = open_terms(pg, A)
    return lambda settings, paths: window_actions.correct_autocall_dates(settings, opened, manual.correction())


def stock_split(pg, tmp_path: Path) -> Run:
    (import_id,) = pg.execute(
        "INSERT INTO workflow.close_price_import (source, file_name, file_sha256, imported_by, summary)"
        " VALUES ('歷史收盤價', 'HP.xlsx', 'x', 'tester', '{}') RETURNING import_id"
    ).fetchone()
    pg.execute(
        "INSERT INTO workflow.close_price (close_date, code, close, import_id) VALUES ('2026-10-15', 'AAA UW', 10, %s)",
        (import_id,),
    )  # 拆股登記的代碼要在收盤價表上
    split = Split("AAA UW", dt.date(2026, 10, 16), 1, 2)
    return lambda settings, paths: window_actions.add_stock_split(settings, split, paths)


def whitelist(pg, tmp_path: Path) -> Run:
    import_prices(pg, tmp_path, OCT_15, [vol_price("QQQ UQ", 20), vol_price("BBB UN", 40)])
    import_order(pg, **{"BBG Code 1": "QQQ UQ"})
    path = write_whitelist(tmp_path / "白名單.xlsm")
    return lambda settings, paths: window_actions.import_eln_whitelist(settings, path, paths)


def order_sheet(pg, tmp_path: Path) -> Run:
    (draft,) = drafts_from([order_row()], CONFIG, pg)
    return lambda settings, paths: window_actions.import_order_sheet(settings, [draft], CONFIG)


def locked(pg) -> bool:
    found = read(pg, A)
    return found is not None and found.locked_at is not None


def coupon(pg) -> Decimal | None:
    row = pg.execute("SELECT coupon_pct FROM workflow.product WHERE tdcc = %s", (A,)).fetchone()
    return None if row is None else row[0]


CASES = {
    "每日匯入": Case(
        daily, lambda pg: count(pg, "workflow.trade_row") == 1, recalcs=True, without_calendar=Observation()
    ),
    "回補股價": Case(
        price_csv,
        lambda pg: count(pg, "workflow.daily_price") == 1,
        recalcs=True,
        without_calendar=Observation(error=NO_CALENDAR),
    ),
    "歷史收盤價": Case(close_history, lambda pg: count(pg, "workflow.close_price") > 0),
    "舊商品的價格與比價日": Case(
        legacy_products, lambda pg: legacy.prices(pg, legacy.A) != [], without_calendar=Observation(error=NO_CALENDAR)
    ),
    "既有的 FCN 以外商品": Case(other_products, lambda pg: read(pg, other.A) is not None),
    "人工核對完成": Case(manual_check, locked),
    "更正比價日": Case(
        autocall,
        lambda pg: manual.autocall_rows(pg)[:6] == list(enumerate(manual.MONTHLY, 1)),
    ),
    "拆股登記": Case(
        stock_split, lambda pg: count(pg, "workflow.stock_split") == 1, without_calendar=Observation(error=NO_CALENDAR)
    ),
    "可連結標的白名單": Case(
        whitelist, lambda pg: count(pg, "workflow.eln_whitelist_import") == 1, recalcs=True, observes=False
    ),
    "起單資料匯入": Case(order_sheet, lambda pg: coupon(pg) == Decimal("12.5"), recalcs=True, observes=False),
}


def cases(*, where: Callable[[Case], bool]) -> list:
    return [pytest.param(case, id=name) for name, case in CASES.items() if where(case)]


@pytest.mark.db
@pytest.mark.parametrize("case", cases(where=lambda case: True))
def test_each_write_is_followed_by_its_follow_ups(pg, pg_settings, tmp_path: Path, case: Case) -> None:
    run = case.prepare(pg, tmp_path)

    result = run(pg_settings, PATHS)

    assert case.written(pg)
    if case.recalcs:
        assert result.recalc.receipt is not None and result.recalc.error == ""
    if case.observes:
        assert result.observation.receipt is not None and result.observation.error == ""


@pytest.mark.db
@pytest.mark.parametrize("case", cases(where=lambda case: case.observes))
def test_a_crashed_observation_keeps_the_write(pg, pg_settings, tmp_path: Path, monkeypatch, case: Case) -> None:
    run = case.prepare(pg, tmp_path)

    def broken(conn, calendar, **kwargs):
        raise RuntimeError("壞掉了")

    monkeypatch.setattr(after_write, "observe_all", broken)

    result = run(pg_settings, PATHS)

    assert result.observation == Observation(error="比價程式出錯（RuntimeError：壞掉了）")
    assert case.written(pg), "寫入照樣保留"


@pytest.mark.db
@pytest.mark.parametrize("case", cases(where=lambda case: case.recalcs))
def test_a_failed_recalculation_keeps_the_write(pg, pg_settings, tmp_path: Path, monkeypatch, case: Case) -> None:
    run = case.prepare(pg, tmp_path)
    broken_recalculation(monkeypatch)

    result = run(pg_settings, PATHS)

    assert result.recalc.receipt is None and "no_such_table" in result.recalc.error
    assert case.written(pg), "寫入照樣保留"


@pytest.mark.db
@pytest.mark.parametrize("case", cases(where=lambda case: case.without_calendar is not None))
def test_a_missing_holiday_file_keeps_the_write(pg, pg_settings, tmp_path: Path, case: Case) -> None:
    run = case.prepare(pg, tmp_path)

    result = run(pg_settings, no_holidays(tmp_path))

    assert result.observation == case.without_calendar
    if case.recalcs:
        assert result.recalc.receipt is None and "沒有這個檔.toml" in result.recalc.error
    assert case.written(pg), "寫入照樣保留"


@pytest.mark.db
def test_a_failed_reload_keeps_the_sheet_import_and_the_recalculation(pg, pg_settings, monkeypatch) -> None:
    """起單資料匯入之後還重讀每檔資料庫的值：重讀失敗也只放原因。"""
    (draft,) = drafts_from([order_row()], CONFIG, pg)

    def broken(conn, tdcc):
        conn.execute("SELECT * FROM workflow.no_such_table")

    monkeypatch.setattr("sp_workflow.window_actions.read", broken)

    result = window_actions.import_order_sheet(pg_settings, [draft], CONFIG)

    assert result.recalc.receipt is not None and "no_such_table" in result.reload_error
    assert coupon(pg) == Decimal("12.5")
    assert pg.execute("SELECT count(*) FROM workflow.check_terms WHERE tdcc = %s", (A,)).fetchone()[0] == 1


@pytest.mark.db
def test_a_failed_recalculation_still_reloads_the_sheet(pg, pg_settings, monkeypatch) -> None:
    (draft,) = drafts_from([order_row()], CONFIG, pg)
    broken_recalculation(monkeypatch)

    result = window_actions.import_order_sheet(pg_settings, [draft], CONFIG)

    assert result.recalc.error and draft.stored is not None and result.reload_error == "", "重算失敗之後照樣重讀"

"""人工核對完成（#527、ADR 0032）：輸入解讀與檢查（`problems`、`correction_problems`）用不連資料庫的 `Stored`
（`store_synth`，#721）；寫入、鎖住、回填與更正紀錄、之後的比價與作業進度對真的 PostgreSQL。資料全部虛構。"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from db_synth import seed_closes, trade, write_daily
from fcn_checker.backfill import expected_slots
from fcn_checker.orders.reference import autocall_date_key
from fcn_checker.standard_fields import AutocallSchedule
from order_synth import CONFIG, VALUES, A, order_row
from sp_workflow.check_terms import DONE, recalculate
from sp_workflow.daily_import import import_daily
from sp_workflow.database import OperatorError
from sp_workflow.lifecycle import MANUAL, OBSERVATION, current_events, record_redemption
from sp_workflow.manual_check import (
    CORRECTION_FILE,
    LOG_ITEM,
    RESULT_FILE,
    AutocallCorrection,
    ManualCheck,
    ManualCheckError,
    by_period,
    confirm,
    correct_autocall,
    correction_problems,
    parse_correction,
    parse_entry,
    problems,
    slot_changes,
)
from sp_workflow.observation import Terms, observe, observe_all
from sp_workflow.product_record import UnderlyingPrice
from sp_workflow.product_store import CheckTermsState, Stored, lifecycle_status, read
from sp_workflow.product_terms import drafts_from, write_batch
from sp_workflow.progress import load_progress
from sp_workflow.reference_values import sheet_values
from sp_workflow.status import CheckTerms, Lifecycle, Pricing, Progress
from sp_workflow.window_actions import correct_autocall_dates, manual_check
from store_synth import CALCULATED_AT, stored
from store_synth import DONE as CHECK_DONE

ISIN = "XS1234567890"
FINAL = dt.date(2027, 4, 15)  # order_synth 的 Final valuation date
FIRST = dt.date(2027, 1, 15)


# ---------- 輸入解讀 ----------


def test_dates_split_on_lines_commas_and_spaces_in_any_supported_spelling() -> None:
    entry = parse_entry(A, " xs1234567890 ", "2027-01-15\n2027/2/15, 15-Mar-27、 2027-04-15\n\n", {}, " 已核對 ")

    assert entry == ManualCheck(A, ISIN, (FIRST, dt.date(2027, 2, 15), dt.date(2027, 3, 15), FINAL), {}, "已核對")


def test_unreadable_dates_and_prices_are_all_named() -> None:
    with pytest.raises(OperatorError) as raised:
        parse_entry(A, ISIN, "2027-01-15\n明年", {1: "1,234.5", 2: "abc", 3: " "})

    assert str(raised.value) == (
        "第 2 個比價日「明年」看不懂（寫成 2026-10-21，沒有比價日的期別寫 -）；UL_2 進場價「abc」不是數字"
    )


def test_a_dash_holds_a_period_without_a_date_and_trailing_dashes_are_dropped() -> None:
    """#648：照期別輸入，第 n 個是比價日_n；「-」（全形也可）佔住沒有比價日的期別。"""
    entry = parse_entry(A, ISIN, "2027-01-15\n-\n－\n–\n—\n2027-04-15\n-\n", {})

    assert entry.autocall == (FIRST, None, None, None, None, FINAL), "長破折號（Word、Excel 貼來的）也算留空"
    assert parse_entry(A, ISIN, "-\n-", {}).autocall == ()


def test_stored_dates_are_shown_by_period() -> None:
    assert by_period({1: FIRST, 2: None, 6: FINAL, 7: None}) == [FIRST, None, None, None, None, FINAL]
    assert by_period({1: None}) == [] and by_period({}) == []


def test_prices_drop_thousands_separators_and_skip_blanks() -> None:
    entry = parse_entry(A, ISIN, "2027-04-15", {1: "1,234.5", 2: ""})

    assert entry.initial == {1: Decimal("1234.5")}


# ---------- 資料庫：檢查、寫入、鎖住 ----------

OCT_16 = dt.date(2026, 10, 16)  # 比 Strike date 10/15 晚的第一份股價檔


def ready(pg, tmp_path: Path, tdcc: str = A, **changes) -> None:
    """起單資料與股價、交易明細都齊了，核對條件算到完成（還沒鎖住）。"""
    values = {"Upfront / NotePrice (%)": Decimal("97.85"), **changes}  # UF 2.15，和交易明細一致
    receipt = write_batch(pg, drafts_from([order_row(tdcc, values)], CONFIG, pg), CONFIG, user="tester")
    assert receipt.lines[0].imported, receipt.lines[0].detail
    prices = [
        ("AAA UW", "虛構公司", 100.5, 99.25, 98.0, 30.0, 12345.6),
        ("BBB UN", "虛構公司", 50.0, 49.0, 48.0, 30.0, 1.0),
    ]
    path = tmp_path / "daily.xlsx"
    import_daily(
        write_daily(path, [trade(tdcc, "Amy", "台北", 10000)], prices, price_date=dt.datetime(2026, 10, 16)), pg
    )
    (line,) = recalculate(pg, CONFIG, tdccs=[tdcc]).lines
    assert line.status == DONE or "VWAP" in line.reason, line.reason


def entry(**changes) -> ManualCheck:
    values = {"tdcc": A, "isin": ISIN, "autocall": (FIRST, FINAL), "initial": {}, "reason": "BNP 還不支援 DACN"}
    return ManualCheck(**{**values, **changes})


def confirmed(pg, found: ManualCheck):
    with pg.transaction():
        return confirm(pg, found, user="operator1")


def autocall_rows(pg) -> list[tuple[int, dt.date | None]]:
    return pg.execute("SELECT slot, value FROM workflow.autocall_date WHERE tdcc = %s ORDER BY slot", (A,)).fetchall()


# 不連資料庫的這檔（#721）：`ready` 之後的樣子，進場價同 `ready` 的股價檔，執行價 80%、KI 65%（EKI）、KO 100%
PRICES = (
    UnderlyingPrice(1, "AAA UW", Decimal("100.5"), Decimal("80.4"), Decimal("65.325"), Decimal("100.5")),
    UnderlyingPrice(2, "BBB UN", Decimal(50), Decimal(40), Decimal("32.5"), Decimal(50)),
)
LOCKED_AT = dt.datetime(2026, 10, 20, 9, 0, tzinfo=dt.UTC)


def unlocked(
    changes: dict[str, object] | None = None,
    *,
    check: CheckTermsState | None = CHECK_DONE,
    locked_at: dt.datetime | None = None,
    autocall: dict[int, dt.date | None] | None = None,
) -> Stored:
    """`ready` 之後資料庫裡的這檔（不連資料庫）：起單資料匯入（`changes` 改畫面的值）、核對條件完成、還沒鎖住
    （期初價格收盤價，VWAP 的檢查在資料庫測試）。`locked_at`、`autocall` 給鎖住之後的樣子。"""
    values = {**VALUES, "Upfront / NotePrice (%)": Decimal("97.85"), **(changes or {})}
    return stored(
        A, fields=values, issuer="Barclays", check=check, prices=PRICES, locked_at=locked_at, autocall=autocall
    )


def written(autocall: tuple[dt.date | None, ...]) -> dict[int, dt.date | None]:
    """`confirm` 寫進去的比價日：照期別放，沒用到的期別寫空白（資料庫的寫法由 `test_manual_check_writes_…` 與
    `test_the_window_action_locks_then_prices_everything` 確認，後者含「-」佔住的期別）。"""
    return {slot: day for slot, day in enumerate((*autocall, *([None] * (12 - len(autocall)))), 1)}


@pytest.mark.db
def test_manual_check_writes_isin_and_autocall_dates_then_locks_and_prices(pg, tmp_path) -> None:
    ready(pg, tmp_path)

    receipt = confirmed(pg, entry())

    stored = read(pg, A)
    assert stored is not None and stored.locked_at is not None and stored.isin == ISIN
    assert autocall_rows(pg) == [(1, FIRST), (2, FINAL), *((n, None) for n in range(3, 13))], "沒用到的期別寫空白"
    assert receipt.changes == 3, "ISIN 與兩個比價日（空白的期別不算改值）"
    logs = pg.execute(
        "SELECT item, new_value, result_file, written_by FROM workflow.backfill_log WHERE tdcc = %s ORDER BY log_id",
        (A,),
    ).fetchall()
    assert [row[0] for row in logs] == ["ISIN Code", "比價日_1", "比價日_2", LOG_ITEM]
    assert logs[-1] == (LOG_ITEM, "BNP 還不支援 DACN", RESULT_FILE, "operator1")
    (result,) = [r for r in observe_all(pg, CONFIG.calendar).results if r.tdcc == A]
    assert result.status != Pricing.TO_CONFIRM, result.reason


def test_every_problem_is_listed() -> None:
    """全部列出（任一項不過就什麼都不寫，`test_the_window_action_rejects_without_writing`）。"""
    waiting = CheckTermsState(CheckTerms.WAIT_TRADES, "", None, CALCULATED_AT)  # 沒有交易明細、沒有股價
    no_issue_date = unlocked({"Issue date": None}, check=waiting)

    found = problems(no_issue_date, entry(isin="XS123", autocall=(FINAL, FIRST)))

    assert found == [
        "核對條件不是完成（等交易明細）",
        "沒有 Issue date（鎖住後不能改，先在人工維護補上存檔）",
        "ISIN「XS123」格式不對（2 碼英文＋9 碼英數＋1 碼數字）",
        "比價日要由小到大、不重複",
        f"最後一個比價日 {FIRST} 和最終比價日 {FINAL} 不同",
    ]
    assert problems(unlocked(check=None), entry())[0] == "核對條件不是完成（還沒算）"
    assert problems(None, entry()) == ["資料庫沒有這檔的商品條件"]
    assert problems(unlocked(), entry()) == []


def test_more_than_twelve_autocall_dates_or_none_are_rejected() -> None:
    many = tuple(FINAL - dt.timedelta(days=n) for n in range(13, -1, -1))

    assert problems(unlocked(), entry(autocall=many)) == ["比價日有 14 期，最多 12 期"]
    assert problems(unlocked(), entry(autocall=())) == ["沒有比價日"]


def test_a_locked_product_cannot_be_checked_by_hand_again() -> None:
    checked = unlocked(locked_at=LOCKED_AT, autocall=written((FIRST, FINAL)))

    found = problems(checked, entry(isin="XS0000000000"))

    assert found == ["已經鎖住（核對過了），不能再人工核對"]
    assert str(ManualCheckError(A, found)) == f"{A} 沒有鎖住：已經鎖住（核對過了），不能再人工核對"


@pytest.mark.db
def test_vwap_products_need_initial_prices_and_derive_the_others(pg, tmp_path) -> None:
    ready(pg, tmp_path, 期初價格="VWAP")

    with pytest.raises(ManualCheckError) as raised:
        confirmed(pg, entry(initial={1: Decimal(50)}))
    confirmed(pg, entry(initial={1: Decimal(50), 2: Decimal("20.1")}))

    assert raised.value.problems == ("UL_2 BBB UN 期初定價是 VWAP，要輸入大於 0 的進場價",)
    stored = read(pg, A)
    assert stored is not None
    # 執行價 80%、KI 65%（EKI）、KO 100%
    assert [(p.seq, p.initial, p.strike, p.ki, p.ko) for p in stored.prices] == [
        (1, Decimal(50), Decimal(40), Decimal("32.5"), Decimal(50)),
        (2, Decimal("20.1"), Decimal("16.08"), Decimal("13.065"), Decimal("20.1")),
    ]


@pytest.mark.db
def test_the_window_action_locks_then_prices_everything(pg, pg_settings, tmp_path) -> None:
    """比價日照期別放（#648）：「-」佔住的期別寫空白，不會去掉「-」再依序往前放。"""
    ready(pg, tmp_path)

    result = manual_check(pg_settings, entry(autocall=(MONTHLY[0], None, None, None, None, FINAL)), CONFIG)

    assert result.receipt.tdcc == A and result.observation.receipt is not None
    assert [r.tdcc for r in result.observation.receipt.results] == [A]
    stored = read(pg, A)
    assert stored is not None and stored.locked_at is not None
    assert autocall_rows(pg) == [(1, MONTHLY[0]), *((n, None) for n in range(2, 6)), (6, FINAL)] + [
        (n, None) for n in range(7, 13)
    ], "第 1、6 格有值，其餘空白"


@pytest.mark.db
def test_the_window_action_rejects_without_writing(pg, pg_settings, tmp_path) -> None:
    ready(pg, tmp_path)

    with pytest.raises(ManualCheckError, match="ISIN「XS1」格式不對"):
        manual_check(pg_settings, entry(isin="XS1"), CONFIG)

    found = read(pg, A)
    assert found is not None and found.locked_at is None and found.isin is None
    assert autocall_rows(pg) == [], "檢查不過什麼都不寫"
    assert pg.execute("SELECT count(*) FROM workflow.backfill_log WHERE tdcc = %s", (A,)).fetchone() == (0,)


def test_entered_initial_prices_are_rounded_like_calculated_ones() -> None:
    assert parse_entry(A, ISIN, "2027-04-15", {1: "12.345678"}).initial == {1: Decimal("12.3457")}


def test_terms_changed_after_opening_are_not_locked() -> None:
    """打開之後重新匯入起單資料（或別人存檔）改了條件：不寫、不鎖住，請再按一次「打開」重讀。"""
    opened = unlocked()
    now = unlocked({"Coupon p.a. (%)": Decimal(11)})

    assert problems(now, entry(seen=dict(opened.fields))) == [
        "資料庫裡這檔的條件在打開之後改過了，請再按一次「打開」重讀這一檔"
    ]
    assert problems(now, entry(seen=dict(now.fields))) == []


@pytest.mark.db
def test_a_manually_checked_product_waits_for_mail_on_the_progress_page(pg, tmp_path) -> None:
    """沒跑過「4 核對」、沒有說明書的核對結果：人工核對那一筆算核對結果，鎖住後是待寄信。"""
    ready(pg, tmp_path)
    confirmed(pg, entry())

    (row,) = [r for r in load_progress(pg, CONFIG, dt.date(2026, 11, 9)) if r.tdcc == A]

    assert (row.progress, row.reason) == (Progress.TO_MAIL, "")


# ---------- 照期別放（#648）：再用資料庫來源核對時比價日對得上 ----------

EMPTY = "-"  # 參考條件表不需要填的比價日
MONTHLY = (  # 天期 6 個月：每一期的結束日（虛構）
    dt.date(2026, 11, 16),
    dt.date(2026, 12, 15),
    dt.date(2027, 1, 15),  # 第 3 期（同 FIRST 的日期，這組測試裡不是第 1 期）
    dt.date(2027, 2, 16),
    dt.date(2027, 3, 15),
    FINAL,
)
STEPDOWN = {"Product": "FCN_Stepdown", "KO Step Down (%)": Decimal(2)}


@pytest.mark.parametrize(
    ("changes", "schedule", "typed"),
    [
        pytest.param(  # 每日觀察：第一個可提前出場期與最後一期（天期那一期），中間寫 -
            {},
            AutocallSchedule("D", 1, 6, {1: MONTHLY[0], 6: FINAL}),
            f"{MONTHLY[0]}\n-\n-\n-\n-\n{FINAL}",
            id="daily",
        ),
        pytest.param(  # 每期觀察：Non-Call 3，第 3 期起每期都填，前面寫 -
            {"KO Type": "Period End", "Guaranteed Periods (m)": 3},
            AutocallSchedule("P", 3, 6, dict(enumerate(MONTHLY, 1))),
            "-\n-\n" + "\n".join(str(day) for day in MONTHLY[2:]),
            id="period",
        ),
        pytest.param(  # 每日觀察＋KO 每期往下降：每一期的結束日都填
            STEPDOWN,
            AutocallSchedule("D", 1, 6, dict(enumerate(MONTHLY, 1)), listed=True),
            "\n".join(str(day) for day in MONTHLY),
            id="daily-stepdown",
        ),
    ],
)
def test_dates_entered_by_period_match_the_check_from_the_database(changes, schedule, typed) -> None:
    """人工核對完成寫進去的比價日，和說明書核對回填的格子（`expected_slots`）一樣：之後用資料庫來源核對不會判不一致；
    比價也不會因為比價日的放法待確認。"""
    autocall = parse_entry(A, ISIN, typed, {}).autocall
    assert problems(unlocked(changes), entry(autocall=autocall)) == []

    checked = unlocked(changes, locked_at=LOCKED_AT, autocall=written(autocall))

    expected = expected_slots(schedule, 6, EMPTY)
    assert isinstance(expected, list), expected
    values = sheet_values(checked, EMPTY)
    assert [values[autocall_date_key(n)] for n in range(1, 13)] == expected
    outcome = observe(Terms.from_stored(checked), {}, CONFIG.calendar, None)
    assert outcome.status != Pricing.TO_CONFIRM, outcome.reason


def test_daily_stepdown_without_every_period_end_is_rejected() -> None:
    """#648：每日觀察＋KO 降幅只填兩個日期（依序在第 1、2 格，或中間用 - 留空）時擋下（什麼都不寫）。"""
    what = "每日觀察的 KO 每期往下降：比價日要從第一個可提前出場期起填每一期的結束日"

    in_order = problems(unlocked(STEPDOWN), entry(autocall=(MONTHLY[0], FINAL)))
    with_dashes = problems(unlocked(STEPDOWN), entry(autocall=(MONTHLY[0], None, None, None, None, FINAL)))

    assert in_order == [
        f"{what}，最後一個要放在第 6 期（天期 6 個月），現在在第 2 期；第一個可提前出場期之前的期別寫 -"
    ]
    assert with_dashes == [f"{what}，中間不能用「-」留空（第 2、3、4、5 期空白）"]


# ---------- 已鎖住商品更正比價日（#650） ----------


def test_corrections_read_dates_by_period_like_the_manual_check() -> None:
    entry = parse_correction(A, "-\n2027-01-15\n-\n2027-04-15\n-", " 放錯格 ", {"x": 1}, [FIRST, FINAL])

    assert entry == AutocallCorrection(A, (None, FIRST, None, FINAL), "放錯格", {"x": 1}, (FIRST, FINAL))
    with pytest.raises(OperatorError, match="第 2 個比價日「下個月」看不懂"):
        parse_correction(A, "2027-01-15\n下個月")


def test_slot_changes_list_every_slot_that_differs() -> None:
    before = {1: FIRST, 2: FINAL, 3: None}

    assert slot_changes(before, (FIRST, None, None, None, None, FINAL)) == [
        ("比價日_2", FINAL, None),
        ("比價日_6", None, FINAL),
    ]
    assert slot_changes(before, (FIRST, FINAL)) == [], "沒寫的期別和空白的格子一樣"


def old_layout(pg, tmp_path: Path) -> None:
    """#648 以前的放法寫進去、已鎖住：每日觀察＋KO 降幅只有第 1、2 格（第一個可提前出場日、最終比價日）。"""
    ready(pg, tmp_path, **STEPDOWN)
    confirmed(pg, entry(autocall=MONTHLY))
    pg.execute("UPDATE workflow.autocall_date SET value = NULL WHERE tdcc = %s AND slot > 1", (A,))
    pg.execute("UPDATE workflow.autocall_date SET value = %s WHERE tdcc = %s AND slot = 2", (FINAL, A))


OLD_LAYOUT = {1: MONTHLY[0], 2: FINAL, **dict.fromkeys(range(3, 13))}  # `old_layout` 之後的比價日


def old_layout_stored() -> Stored:
    """`old_layout` 之後資料庫裡的這檔（不連資料庫）。"""
    return unlocked(STEPDOWN, locked_at=LOCKED_AT, autocall=OLD_LAYOUT)


THROUGH = dt.date(2026, 12, 18)  # 收盤價比到這天：下一個觀察日在第 3 期（比價日_2 之後）
KO_DAY = dt.date(2026, 12, 17)  # 第 3 期（比價日_2 之後）裡的一天


def below_ko(through: dt.date) -> dict[str, dict[dt.date, str]]:
    """Strike date 起每個交易日的收盤價都低於 KO 價、高於 KI 價（虛構）：一直在庫。"""
    market = CONFIG.calendar.market_of("AAA UW")
    day, days = dt.date(2026, 10, 15), []
    while day <= through:
        if day.weekday() < 5 and day not in market.holidays:
            days.append(day)
        day += dt.timedelta(days=1)
    return {"AAA UW": dict.fromkeys(days, "90"), "BBB UN": dict.fromkeys(days, "45")}


def correction(pg, **changes) -> AutocallCorrection:
    """打開時的條件與比價日（同人工維護打開），`changes` 改輸入。"""
    found = read(pg, A)
    assert found is not None
    return opened_correction(found, **changes)


def opened_correction(opened: Stored, **changes) -> AutocallCorrection:
    """打開 `opened` 時的更正輸入（不連資料庫），`changes` 改輸入。"""
    values = {
        "tdcc": A,
        "autocall": MONTHLY,
        "reason": "舊放法放錯格",
        "seen": dict(opened.fields),
        "seen_autocall": tuple(by_period(opened.autocall or {})),
    }
    return AutocallCorrection(**{**values, **changes})


def corrected(pg, found: AutocallCorrection):
    with pg.transaction():
        return correct_autocall(pg, found, user="operator1")


@pytest.mark.db
def test_correcting_a_locked_products_dates_lets_observation_run_again(pg, pg_settings, tmp_path, monkeypatch) -> None:
    """已鎖住、比價日放錯格的每日觀察＋KO 降幅：比價待確認；照期別更正後比價正常，紀錄留更正前後。"""
    monkeypatch.setattr("getpass.getuser", lambda: "operator1")
    old_layout(pg, tmp_path)
    seed_closes(pg, below_ko(THROUGH))
    (before,) = [r for r in observe_all(pg, CONFIG.calendar).results if r.tdcc == A]
    assert before.status == Pricing.TO_CONFIRM and "應在比價日_6" in before.reason
    locked_at = read(pg, A).locked_at

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    receipt = result.receipt
    assert receipt.saved and receipt.exited == ""
    assert receipt.changes == (
        ("比價日_2", FINAL, MONTHLY[1]),
        *((f"比價日_{n}", None, MONTHLY[n - 1]) for n in (3, 4, 5, 6)),
    )
    stored = read(pg, A)
    assert stored is not None and stored.locked_at == locked_at, "商品維持鎖住"
    assert autocall_rows(pg) == [*enumerate(MONTHLY, 1), *((n, None) for n in range(7, 13))]
    assert result.observation is not None and result.observation.receipt is not None
    (after,) = [r for r in result.observation.receipt.results if r.tdcc == A]
    assert (after.status, after.reason) == (Pricing.ON_BOOK, "第 3 期 KO 96%"), "照更正後的期數算 KO%"
    logs = pg.execute(
        "SELECT item, old_value, new_value, result_file, written_by FROM workflow.backfill_log"
        " WHERE tdcc = %s AND result_file = %s ORDER BY log_id",
        (A, CORRECTION_FILE),
    ).fetchall()
    assert logs[0] == ("比價日_2", str(FINAL), str(MONTHLY[1]), CORRECTION_FILE, "operator1")
    assert [row[0] for row in logs] == [f"比價日_{n}" for n in (2, 3, 4, 5, 6)]
    ((reason, changes, previous, locked),) = pg.execute(
        "SELECT reason, changes, previous, locked FROM workflow.term_correction WHERE tdcc = %s", (A,)
    ).fetchall()
    assert (reason, locked) == ("舊放法放錯格", True)
    assert changes[0] == ["比價日_2", str(FINAL), str(MONTHLY[1])] and len(changes) == 5
    assert previous["final_valuation_date"] == str(FINAL), "更正前的商品欄位"
    expected = expected_slots(AutocallSchedule("D", 1, 6, dict(enumerate(MONTHLY, 1)), listed=True), 6, EMPTY)
    values = sheet_values(stored, EMPTY)
    assert [values[autocall_date_key(n)] for n in range(1, 13)] == expected, "和說明書核對回填的格子一樣"


def test_a_correction_is_checked_like_the_manual_check() -> None:
    """檢查同人工核對（不過時什麼都不寫，`test_a_rejected_correction_writes_nothing`）。"""
    opened = old_layout_stored()
    what = "每日觀察的 KO 每期往下降：比價日要從第一個可提前出場期起填每一期的結束日"

    gaps = correction_problems(opened, opened_correction(opened, autocall=(MONTHLY[0], None, None, None, None, FINAL)))
    wrong_final = correction_problems(opened, opened_correction(opened, autocall=MONTHLY[:5]))

    assert gaps == [f"{what}，中間不能用「-」留空（第 2、3、4、5 期空白）"]
    assert str(ManualCheckError(A, gaps, "沒有更正比價日")).startswith(f"{A} 沒有更正比價日：")
    assert wrong_final[0] == f"最後一個比價日 {MONTHLY[4]} 和最終比價日 {FINAL} 不同"
    assert correction_problems(opened, opened_correction(opened)) == []
    assert correction_problems(None, opened_correction(opened)) == ["資料庫沒有這檔的商品條件"]


@pytest.mark.db
def test_a_rejected_correction_writes_nothing(pg, tmp_path) -> None:
    old_layout(pg, tmp_path)

    with pytest.raises(ManualCheckError, match="中間不能用「-」留空"):
        corrected(pg, correction(pg, autocall=(MONTHLY[0], None, None, None, None, FINAL)))

    assert autocall_rows(pg)[:3] == [(1, MONTHLY[0]), (2, FINAL), (3, None)]
    assert pg.execute("SELECT count(*) FROM workflow.term_correction").fetchone() == (0,)
    logs = "SELECT count(*) FROM workflow.backfill_log WHERE tdcc = %s AND result_file = %s"
    assert pg.execute(logs, (A, CORRECTION_FILE)).fetchone() == (0,)


def test_unlocked_products_use_the_manual_check_instead() -> None:
    opened = unlocked()

    assert correction_problems(opened, opened_correction(opened, autocall=(FIRST, FINAL))) == [
        "還沒鎖住（還沒核對通過），比價日由核對或「人工核對完成…」寫入；請再按一次「打開」重讀這一檔"
    ]


@pytest.mark.db
def test_unchanged_dates_write_nothing_and_skip_observation(pg, pg_settings, tmp_path) -> None:
    old_layout(pg, tmp_path)
    corrected(pg, correction(pg))

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    assert not result.receipt.saved and result.receipt.changes == () and result.observation is None
    assert pg.execute("SELECT count(*) FROM workflow.term_correction").fetchone() == (1,), "只有第一次的更正"


def test_dates_or_terms_changed_after_opening_are_not_written() -> None:
    opened = old_layout_stored()
    entered = opened_correction(opened)
    dates_changed = unlocked(STEPDOWN, locked_at=LOCKED_AT, autocall={**OLD_LAYOUT, 3: MONTHLY[2]})
    terms_changed = unlocked({**STEPDOWN, "Coupon p.a. (%)": Decimal(11)}, locked_at=LOCKED_AT, autocall=OLD_LAYOUT)

    assert correction_problems(dates_changed, entered) == [
        "資料庫裡這檔的比價日在打開之後改過了，請再按一次「打開」重讀這一檔"
    ]
    assert correction_problems(terms_changed, entered) == [
        "資料庫裡這檔的條件在打開之後改過了，請再按一次「打開」重讀這一檔"
    ]


WRONG_KO = dt.date(2026, 11, 18)  # 舊放法（比價日在第 1、2 格）照錯的期數算出的 KO（虛構）


def exited_by_observation(pg, tmp_path: Path) -> None:
    """#648 以前的放法、已鎖住，比價當時照錯的期數算出 KO、寫了來源「比價」的出場事件（#660）。"""
    old_layout(pg, tmp_path)
    pg.execute(
        "INSERT INTO workflow.product_event (tdcc, event, event_date, source, recorded_by)"
        " VALUES (%s, 'KO', %s, %s, 'tester')",
        (A, WRONG_KO, OBSERVATION),
    )


def current(pg) -> list[tuple[str, dt.date | None, str]]:
    return [(e.event, e.event_date, e.source) for e in current_events(pg, A)]


@pytest.mark.db
def test_an_exit_wrongly_observed_under_the_old_layout_is_cleared_after_correction(pg, pg_settings, tmp_path) -> None:
    """#660：已出場、事件全部來自比價的照樣更正，標成要重新比價（收據帶更正前的出場事件）；舊放法誤算 KO 的商品
    重新比價後不再出場：出場事件清掉、變回在庫。"""
    exited_by_observation(pg, tmp_path)
    seed_closes(pg, below_ko(THROUGH))

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    assert result.receipt.saved and result.receipt.exited == "KO 2026-11-18" and result.receipt.revisit
    assert current(pg) == [], "出場事件清掉"
    assert lifecycle_status(pg, [A])[A].status == Lifecycle.IN_STOCK
    assert result.observation is not None and result.observation.receipt is not None
    found = result.observation.receipt
    (after,) = [r for r in found.results if r.tdcc == A]
    assert (after.status, after.reason) == (Pricing.ON_BOOK, "第 3 期 KO 96%")
    assert [(c.tdcc, c.previous, c.current) for c in found.changes] == [(A, (("KO", str(WRONG_KO), None),), ())]


@pytest.mark.db
def test_a_different_exit_after_correction_replaces_the_event(pg, pg_settings, tmp_path) -> None:
    """#660：照更正後的比價日重新比，出場日不同時取代原本的出場事件。"""
    exited_by_observation(pg, tmp_path)
    closes = below_ko(THROUGH)
    closes["AAA UW"][KO_DAY], closes["BBB UN"][KO_DAY] = "110", "55"  # 第 3 期裡兩個標的都高過進場價（虛構）
    seed_closes(pg, closes)

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    assert current(pg) == [("KO", KO_DAY, OBSERVATION)]
    assert lifecycle_status(pg, [A])[A].status == Lifecycle.KO
    assert result.observation is not None and result.observation.receipt is not None
    (change,) = result.observation.receipt.changes
    assert (change.previous, change.current) == ((("KO", str(WRONG_KO), None),), (("KO", str(KO_DAY), None),))


@pytest.mark.db
def test_an_exited_product_with_unchanged_dates_is_not_observed_again(pg, pg_settings, tmp_path) -> None:
    """#660：沒有改任何格子時不寫入、不比價，出場事件不動。"""
    exited_by_observation(pg, tmp_path)
    seed_closes(pg, below_ko(THROUGH))
    corrected(pg, correction(pg))  # 已經照期別放好（這裡沒有比價）

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    assert not result.receipt.saved and not result.receipt.revisit and result.observation is None
    assert current(pg) == [("KO", WRONG_KO, OBSERVATION)]


@pytest.mark.db
def test_exits_with_other_sources_are_not_observed_again(pg, pg_settings, tmp_path) -> None:
    """#660：有顧客贖回、舊清單等非比價來源事件的已出場商品不重比，事件不動、只提醒。"""
    old_layout(pg, tmp_path)
    record_redemption(pg, A, dt.date(2026, 11, 20), user="tester")
    seed_closes(pg, below_ko(THROUGH))
    before = current(pg)

    result = correct_autocall_dates(pg_settings, correction(pg), CONFIG)

    assert result.receipt.saved and result.receipt.exited == "顧客贖回 2026-11-20"
    assert not result.receipt.revisit
    assert current(pg) == before == [("顧客贖回", dt.date(2026, 11, 20), MANUAL)]
    assert result.observation is not None and result.observation.receipt is not None
    (after,) = [r for r in result.observation.receipt.results if r.tdcc == A]
    assert after.status == Pricing.EXITED and result.observation.receipt.changes == ()

"""維護者回來後照平常流程重跑備援那幾天（#618、ADR 0035）。

- 備援已把標準檔名的 PDF 放回商品資料夾：正式流程的「3 準備」仍挑到同一版（上手原檔與標準名檔內容相同只算一份），
  核對通過後「5 放回」是「已在」。
- 備援放回了 `_待確認` 那一檔：正式流程照「重新核對上手修正版」處理（有修正版用修正版、排除舊版；還沒有就沿用同一版）。
- 備援與正式兩次核對同一批 PDF：核對結果檔「回填後」的值（ISIN、發行日、比價日、明日開盤價與 VWAP 的價格）相同；
  風險等級的波動率：備援取交易日之後第一份價格檔（#708，同進場價），正式取交易日那一份，兩邊差一天；
  落在級距邊界時等級可能不同，以重跑的結果為準（`db` 測試）。

準備與放回不看條件來源，前兩個情況的正式核對沿用備援檔算出的條件（同一組資料在資料庫與備援檔排出的列逐欄相同，
見 test_backup_source 的 `db` 測試）；第三個情況正式核對讀資料庫。資料全部虛構（barc_synth、backup_synth、price_synth）。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

import barc_synth
import price_synth
from barc_synth import build_iis_pdf, build_pdf
from db_synth import price, write_daily
from fcn_checker.batch import BatchOutcome, Category
from fcn_checker.condition_source import BACKUP_STEM, ConditionSource
from fcn_checker.saving import SaveReceipt, run_batch
from harness import CONFIG
from reference_synth import UL
from sp_workflow.preparation import PREPARED, PrepareReceipt, prepare_batch
from sp_workflow.returning import (
    ALREADY_THERE,
    PENDING_ALREADY_THERE,
    PENDING_RETURNED,
    RETURNED,
    ReturnReceipt,
    return_to_folders,
)
from test_backup_source import (
    BEFORE_DAY,
    FMT,
    IMPORT,
    NEXT_DAY,
    OTHER,
    PRICE_DAY,
    RATING_LINES,
    THIRD,
    TRADE_DAY,
    backup_of,
    bbg_lines,
    from_backup,
    order_line,
    price_lines,
    spec,
    trade_line,
)

BACKUP_AT = dt.datetime(2026, 11, 6, 10, 0)  # 維護者不在：備援那天
RERUN_AT = dt.datetime(2026, 11, 10, 9, 0)  # 維護者回來重跑
TS_NAME = "BARC final 說明書.pdf"  # 上手原檔名（虛構）
IIS_NAME = "BARC 投資人須知.pdf"
REVISED_TS_NAME = "BARC final 說明書 v2.pdf"
WRONG_COUPON = Decimal("9.87")  # 上手第一版說明書寫錯的年配息率


@dataclass(frozen=True)
class Day:
    """一次「準備 → 核對 → 放回」。"""

    prepared: PrepareReceipt
    outcome: BatchOutcome
    saved: SaveReceipt
    returned: ReturnReceipt

    @property
    def result(self) -> Path:
        assert self.saved.output is not None
        return self.saved.output


def product_folder(root: Path, s: barc_synth.Spec, *, ts_spec: barc_synth.Spec | None = None) -> Path:
    """商品資料夾放上手原檔名的說明書與投資人須知；`ts_spec` 是說明書照寫的條件（寫錯時和起單建檔不同）。"""
    folder = root / s.product_code
    folder.mkdir(parents=True)
    build_pdf(folder / TS_NAME, ts_spec or s, iis=False)
    build_iis_pdf(folder / IIS_NAME, s)
    return folder


def run_day(root: Path, tmp_path: Path, name: str, tdccs: list[str], source_of, *, now: dt.datetime) -> Day:
    """準備、核對（`source_of(tdccs)` 是條件來源）、存檔，再用存下的核對結果檔放回；同備援與正式視窗的做法。"""
    out = tmp_path / name
    out.mkdir()
    prepared = prepare_batch(" ".join(tdccs), root, out, now=now)
    assert all(o.status == PREPARED for o in prepared.outcomes), prepared.outcomes
    outcome, receipt = run_batch(
        CONFIG, source_of(tdccs), list(prepared.prepared_pdfs), prepared.batch_dir, root=tmp_path, now=now
    )
    assert receipt.output is not None, receipt
    returned = return_to_folders(prepared.batch_dir, receipt.output, now=now + dt.timedelta(minutes=30))
    return Day(prepared, outcome, receipt, returned)


def backup_day(root: Path, tmp_path: Path, book: Path, tdccs: list[str], *, name: str = "備援") -> Day:
    return run_day(root, tmp_path, name, tdccs, lambda codes: from_backup(book, *codes), now=BACKUP_AT)


def sources(day: Day, tdcc: str) -> dict[str, str]:
    """這次準備挑中的來源檔名（種類 → 檔名）。"""
    [found] = [o for o in day.prepared.outcomes if o.tdcc == tdcc]
    return {d.kind.value: d.source.name for d in found.documents}


def prepared_reason(day: Day, tdcc: str) -> str:
    [found] = [o for o in day.prepared.outcomes if o.tdcc == tdcc]
    return found.reason


def returned(day: Day, tdcc: str):
    [found] = [o for o in day.returned.outcomes if o.tdcc == tdcc]
    return found


def categories(day: Day) -> dict[str, Category]:
    return {i.term_sheet.name: i.category for i in day.outcome.items}


def error_books(folder: Path) -> list[Path]:
    return sorted(folder.glob("*_錯誤訊息_*.xlsx"))


# ---------- 1. 備援放回標準名檔之後，正式流程挑到同一版、放回是「已在」 ----------


def test_rerun_after_the_backup_returned_picks_the_same_version_and_finds_it_already_there(tmp_path) -> None:
    s = spec()
    root = tmp_path / "FCN"
    folder = product_folder(root, s)
    book = backup_of(tmp_path, s)

    backup = backup_day(root, tmp_path, book, [s.product_code])
    assert backup.result.name.startswith(BACKUP_STEM)
    assert set(categories(backup).values()) == {Category.PASSED}
    assert (returned(backup, s.product_code).ts, returned(backup, s.product_code).iis) == (RETURNED, RETURNED)
    standard = {kind: (folder / f"{s.product_code}_{kind}.pdf").read_bytes() for kind in ("TS", "IIS")}

    rerun = run_day(root, tmp_path, "正式", [s.product_code], lambda codes: from_backup(book, *codes), now=RERUN_AT)

    # 上手原檔和備援放回的標準名檔內容相同，只算一份、保留上手原檔名；沒有「有 2 份候選」
    assert sources(rerun, s.product_code) == {"TS": TS_NAME, "IIS": IIS_NAME}
    assert prepared_reason(rerun, s.product_code) == ""
    for kind in ("TS", "IIS"):
        assert (rerun.prepared.batch_dir / f"{s.product_code}_{kind}.pdf").read_bytes() == standard[kind]
    assert set(categories(rerun).values()) == {Category.PASSED}
    done = returned(rerun, s.product_code)
    assert (done.ts, done.iis) == (ALREADY_THERE, ALREADY_THERE), done
    assert sorted(p.name for p in folder.glob("*.pdf")) == sorted(
        [TS_NAME, IIS_NAME, f"{s.product_code}_TS.pdf", f"{s.product_code}_IIS.pdf"]
    ), "正式流程不多放一份"


# ---------- 2. 備援放回了 `_待確認`，正式流程照「重新核對上手修正版」 ----------


@pytest.fixture
def pending_after_backup(tmp_path):
    """上手第一版說明書的年配息率寫錯：備援核對沒通過，說明書以 `_待確認` 放回、投資人須知用標準名。"""
    s = spec()
    root = tmp_path / "FCN"
    folder = product_folder(root, s, ts_spec=s.with_(annual=WRONG_COUPON))
    book = backup_of(tmp_path, s)
    backup = backup_day(root, tmp_path, book, [s.product_code])
    tdcc = s.product_code
    assert categories(backup)[f"{tdcc}_TS.pdf"] != Category.PASSED
    done = returned(backup, tdcc)
    assert (done.ts, done.iis) == (PENDING_RETURNED, RETURNED), done
    assert (folder / f"{tdcc}_TS_待確認.pdf").is_file()
    assert len(error_books(folder)) == 1
    return s, root, folder, book


def test_rerun_with_an_issuer_revision_checks_the_revision_and_excludes_the_failed_version(
    tmp_path, pending_after_backup
) -> None:
    s, root, folder, book = pending_after_backup
    tdcc = s.product_code
    build_pdf(folder / REVISED_TS_NAME, s, iis=False)  # 維護者回來前上手寄來修正版

    rerun = run_day(root, tmp_path, "正式", [tdcc], lambda codes: from_backup(book, *codes), now=RERUN_AT)

    assert sources(rerun, tdcc) == {"TS": REVISED_TS_NAME, "IIS": IIS_NAME}
    assert f"已排除舊版：{TS_NAME}" in prepared_reason(rerun, tdcc)
    assert set(categories(rerun).values()) == {Category.PASSED}
    done = returned(rerun, tdcc)
    assert (done.ts, done.iis) == (RETURNED, ALREADY_THERE), done
    assert "_待確認" in done.reason, "舊的待確認檔只提醒、不刪"
    assert (folder / f"{tdcc}_TS_待確認.pdf").is_file()
    assert (folder / f"{tdcc}_TS.pdf").read_bytes() == (folder / REVISED_TS_NAME).read_bytes()
    assert len(error_books(folder)) == 1, "通過不寫錯訊檔"


def test_rerun_without_a_revision_rechecks_the_same_failed_version(tmp_path, pending_after_backup) -> None:
    s, root, folder, book = pending_after_backup
    tdcc = s.product_code
    pending = (folder / f"{tdcc}_TS_待確認.pdf").read_bytes()

    rerun = run_day(root, tmp_path, "正式", [tdcc], lambda codes: from_backup(book, *codes), now=RERUN_AT)

    assert sources(rerun, tdcc) == {"TS": TS_NAME, "IIS": IIS_NAME}
    assert "沿用上次沒通過的版本" in prepared_reason(rerun, tdcc)
    assert (rerun.prepared.batch_dir / f"{tdcc}_TS.pdf").read_bytes() == pending
    assert categories(rerun)[f"{tdcc}_TS.pdf"] != Category.PASSED
    done = returned(rerun, tdcc)
    assert (done.ts, done.iis) == (PENDING_ALREADY_THERE, ALREADY_THERE), done
    assert not (folder / f"{tdcc}_TS.pdf").exists()
    assert len(error_books(folder)) == 1, "同一版、同樣的錯訊不多寫一份錯訊檔"


# ---------- 3. 備援與正式兩次核對同一批 PDF（資料庫） ----------

JP = UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1234.5"))
BACKFILL_COLUMNS = ("ISIN Code", "發行日", *(f"比價日_{n}" for n in range(1, 13)))


def backfilled(result: Path) -> dict[str, dict[str, object]]:
    """核對結果檔「回填後」：TDCC → 欄名 → 值（第 2 列表頭）。"""
    rows = list(openpyxl.load_workbook(result, data_only=True)["回填後"].iter_rows(min_row=2, values_only=True))
    headers = rows[0]
    return {
        str(r[headers.index("TDCC Code")]): dict(zip(headers, r, strict=True))
        for r in rows[1:]
        if r[headers.index("TDCC Code")]
    }


def into_database(
    pg, tmp_path: Path, tdccs: list[str], lines, trades, *, trade_day_prices, backup_prices, open_prices
) -> None:
    """維護者回來：每日匯入回補那幾天（交易日、備援那天、明日開盤價那天之後的股價）→ 匯入起單資料 → 算核對條件。"""
    from order_synth import write_sheet
    from sp_workflow import daily_import
    from sp_workflow.check_terms import recalculate
    from sp_workflow.order_terms import collect_orders
    from sp_workflow.product_terms import drafts_from, write_batch

    for day, rows in (
        (dt.datetime.combine(TRADE_DAY, dt.time()), trade_day_prices),
        (dt.datetime.combine(PRICE_DAY, dt.time()), backup_prices),
        (dt.datetime(2026, 11, 9), open_prices),
    ):
        daily = write_daily(tmp_path / f"每日更新_{day:%Y%m%d}.xlsx", trades, rows, price_date=day)
        daily_import.import_daily(daily, pg, calendar=IMPORT.calendar)
    sheet = write_sheet(tmp_path / "起單建檔_20261105.xlsx", lines)
    rows = collect_orders("\n".join(tdccs), sheet, IMPORT.issuer_prefixes, IMPORT.calendar)
    write_batch(pg, drafts_from(rows, IMPORT, pg), IMPORT)
    recalculate(pg, IMPORT)


def database_source(pg):
    """正式視窗「4 核對」選資料庫：條件從資料庫讀。"""
    from sp_workflow import check_source

    def source_of(tdccs: list[str]) -> ConditionSource:
        return check_source.conditions(pg, tdccs, FMT, prefixes=IMPORT.issuer_prefixes)

    return source_of


@pytest.mark.db
def test_backup_and_rerun_check_of_the_same_pdfs_backfill_the_same_values(pg, tmp_path) -> None:
    from sp_workflow.check_source import write_back

    close, opening, vwap = spec(), spec(product_code=OTHER, underlyings=(JP,)), spec(product_code=THIRD)
    lines = [
        order_line(close),
        order_line(opening, **{"期初價格": "明日開盤價"}),
        order_line(vwap, **{"期初價格": "VWAP"}),
    ]
    trades = [trade_line(s.product_code) for s in (close, opening, vwap)]
    prices = [*bbg_lines(close, vwap), price("1111 JT", 1300.0, open_=1290.0)]
    root = tmp_path / "FCN"
    for s in (close, opening, vwap):
        product_folder(root, s)
    tdccs = [s.product_code for s in (close, opening, vwap)]
    jp = {"open_": 1290.0, "today": NEXT_DAY, "today_open": float(JP.initial)}  # Strike date 那份的今日開盤價
    files = {
        TRADE_DAY: [*price_lines(close, vwap, last=BEFORE_DAY), price_synth.line("1111 JT", 1300.0, last=BEFORE_DAY)],
        PRICE_DAY: [*price_lines(close, vwap), price_synth.line("1111 JT", 1300.0, last=TRADE_DAY, **jp)],
    }
    book = backup_of(tmp_path, order_lines=lines, trades=trades, files=files, ratings=RATING_LINES)

    backup = backup_day(root, tmp_path, book, tdccs)
    assert set(categories(backup).values()) == {Category.PASSED}, categories(backup)

    # 維護者回來：明日開盤價那天之後的 BBG_Data 有同一個開盤價（最新開盤價）
    into_database(
        pg,
        tmp_path,
        tdccs,
        lines,
        trades,
        trade_day_prices=prices,
        backup_prices=prices,
        open_prices=[*bbg_lines(close, vwap), price("1111 JT", 1300.0, open_=float(JP.initial))],
    )
    rerun = run_day(root, tmp_path, "正式", tdccs, database_source(pg), now=RERUN_AT)
    assert set(categories(rerun).values()) == {Category.PASSED}, categories(rerun)
    write_back(pg, rerun.outcome, rerun.saved, FMT, prefixes=IMPORT.issuer_prefixes)  # 回填並鎖住

    ours, theirs = backfilled(backup.result), backfilled(rerun.result)
    assert set(ours) == set(theirs) == set(tdccs)
    for tdcc in tdccs:  # 「回填後」整列逐欄相同
        different = {k: (v, theirs[tdcc].get(k)) for k, v in ours[tdcc].items() if v != theirs[tdcc].get(k)}
        assert not different, (tdcc, different)
        assert all(ours[tdcc][c] not in (None, "") for c in BACKFILL_COLUMNS), ours[tdcc]
    assert ours[OTHER]["期初定價"] == "開盤價" and ours[OTHER]["UL_1_進場價"] == float(JP.initial)
    assert ours[THIRD]["期初定價"] == "VWAP"
    for n, underlying in enumerate(vwap.underlyings, 1):  # VWAP：條件空白，兩次都從說明書回填同一個價格
        assert ours[THIRD][f"UL_{n}_進場價"] == float(underlying.initial)
    for done in rerun.returned.outcomes:
        assert (done.ts, done.iis) == (ALREADY_THERE, ALREADY_THERE), done


def volatile(rows: list[tuple], volatility: float) -> list[tuple]:
    """同一批股價，200 日波動率換成 `volatility`（`db_synth.price` 的第 6 欄）。"""
    return [(*row[:5], volatility, *row[6:]) for row in rows]


@pytest.mark.db
def test_backup_takes_the_volatility_from_the_entry_price_file_and_the_rerun_from_the_trade_date(pg, tmp_path) -> None:
    """#708：備援的波動率和進場價同一份（交易日之後第一份），正式取交易日那一份（ADR 0035 已知差一天）。交易日那天的
    200 日波動率低很多（隔天那份照常）時，正式算出 RR3、說明書寫 RR4，重跑顯示「風險等級對不起來」；備援用隔天
    那份算出 RR4，沒有這句。以使用者回來重跑的結果為準。"""
    s = spec(underlyings=spec().underlyings[:1])  # 一檔標的：總分 3.26 + 波動度分 / 10，落在 RR3／RR4 邊界附近
    lines, trades, prices = [order_line(s)], [trade_line(s.product_code)], bbg_lines(s)
    root = tmp_path / "FCN"
    product_folder(root, s)
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY, vol=10.0), PRICE_DAY: price_lines(s)}
    book = backup_of(tmp_path, s, files=files)
    backup = backup_day(root, tmp_path, book, [s.product_code])

    into_database(
        pg,
        tmp_path,
        [s.product_code],
        lines,
        trades,
        trade_day_prices=volatile(prices, 10.0),
        backup_prices=prices,
        open_prices=prices,
    )
    rerun = run_day(root, tmp_path, "正式", [s.product_code], database_source(pg), now=RERUN_AT)

    for day, flagged in ((backup, False), (rerun, True)):
        items = {i.term_sheet.name: i for i in day.outcome.items}
        for kind, document in (("TS", "說明書"), ("IIS", "投資人須知")):
            item = items[f"{s.product_code}_{kind}.pdf"]
            message = f"風險等級對不起來：參考條件表 RR3／{document} RR4"
            assert (message in item.problem_messages) is flagged, item.problem_messages
            assert not any("風險等級" in m for m in item.problem_messages) or flagged, item.problem_messages

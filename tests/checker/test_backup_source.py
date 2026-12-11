"""備援核對的條件來源（#614、ADR 0035）：從備援檔算出核對條件，不連資料庫、不寫回。

- `fcn-batch --backup` 跑完預覽、核對、存檔（沒有 `.env`、不連資料庫），結果檔名與核對紀錄的來源。
- 明日開盤價取「日股開盤」、日期不等於 Strike date 時不產生列；收盤價、開盤價取 BBG_DATA，VWAP 留空。
- 交叉比對有差異、缺必填欄、缺股價等的那一檔不核對，原因在配對結果，同批其他照常。
- 同一組資料放進資料庫與備援檔，兩邊排出的核對條件列逐欄相同（`db` 測試）。
資料全部虛構（tests/checker/barc_synth.py、tests/backup_synth.py）。
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import barc_synth
from backup_synth import open_line, write_backup
from barc_synth import build_pdf
from db_synth import price, trade, write_daily
from fcn_checker.batch import Category, check_batch, preview_batch
from fcn_checker.check_config import (
    EXCHANGE_HOLIDAYS_FILE,
    ISSUER_PREFIXES_FILE,
    REFERENCE_FORMAT_FILE,
    REVIEW_STANDARD_FILE,
    RISK_LEVEL_FILE,
    ConfigPaths,
)
from fcn_checker.condition_source import BACKUP, BACKUP_STEM, ConditionSource
from fcn_checker.config import RISK_LEVEL_PENDING
from fcn_checker.ingestion import IngestionError
from fcn_checker.orders.reference import price_key
from fcn_checker.saving import run_batch
from fcn_checker.schema import CheckStatus
from harness import CONFIG, ROOT, cli_root, load_record, with_iis
from order_synth import sheet_line, write_sheet
from reference_synth import UL, Ratings
from sp_workflow.backup_book import read_backup
from sp_workflow.backup_source import NO_WRITE_BACK, BackupSource, conditions
from sp_workflow.check_source import CheckSourceError, write_back
from sp_workflow.file_tools import sha256_file
from sp_workflow.import_config import load_import_config
from sp_workflow.product_record import same_value
from sp_workflow.reference_values import ko_type

FMT = CONFIG.reference_format
PATHS = ConfigPaths(
    *(
        ROOT / "config" / name
        for name in (
            REVIEW_STANDARD_FILE,
            REFERENCE_FORMAT_FILE,
            ISSUER_PREFIXES_FILE,
            EXCHANGE_HOLIDAYS_FILE,
            RISK_LEVEL_FILE,
        )
    )
)
IMPORT = load_import_config(PATHS)
TRADE_DAY = dt.date(2026, 11, 5)  # 星期四；美股、日股都開市（2026-10-30 之後：風險等級算不出來時是待算）
PRICE_DAY = dt.datetime(2026, 11, 6)  # 備援檔那一天：BBG_DATA 的取價日（交易日的下一天）
NEXT_DAY = dt.datetime(2026, 11, 6)  # 明日開盤價的 Strike date（交易日之後下一個日股營業日）
UF = Decimal("1.59")  # 交易明細的 UF 是比例 0.0159；起單建檔放 100 − UF
OTHER = "029199990002"
THIRD = "029199990003"
BARC_RATINGS = Ratings(sp="A+", moodys="A1", fitch="AA-")
RATING_LINES = [("BARC", "發行機構", "Barclays Bank PLC", "A+", "A1", "AA-", None)]


def spec(**changes) -> barc_synth.Spec:
    """BARC 合成商品，日期換到假日表涵蓋的範圍（2026-10），發行機構評等同備援檔的評等分頁。"""
    return barc_synth.Spec(**changes).with_(
        trade_date=TRADE_DAY,
        issue_date=dt.date(2026, 11, 12),
        final_date=dt.date(2027, 5, 5),
        maturity_date=dt.date(2027, 5, 12),
        ratings=BARC_RATINGS,
    )


def order_line(s: barc_synth.Spec, **changes: object) -> dict[str, object]:
    """和合成說明書一致的起單建檔一列（`changes` 以畫面的欄名覆寫）。"""
    tickers = [u.ticker for u in s.underlyings] + [None] * (5 - len(s.underlyings))
    values: dict[str, object] = {
        "Product": "FCN",
        "Currency": s.ccy,
        "Guaranteed Periods (m)": s.first_callable,
        **{f"BBG Code {n}": t for n, t in enumerate(tickers, 1)},
        "Strike (%)": s.strike,
        "KO Type": ko_type(s.ko_obs, "Y" if s.memory else "N"),
        "KO Barrier (%)": s.ko,
        "Coupon p.a. (%)": s.annual,
        "Upfront / NotePrice (%)": Decimal(100) - UF,
        "Tenor (m)": s.tenor,
        "Barrier Type": "NONE",
        "KI Barrier (%)": None,
        "Trade date": s.trade_date,
        "Issue date": s.issue_date,
        "Final valuation date": s.final_date,
        "Maturity date": s.maturity_date,
        "期初價格": "收盤價",
    }
    return sheet_line(s.product_code, {**values, **changes})


def trade_line(tdcc: str, amount: int = 1000000, **changes: object) -> dict:
    line = {**trade(tdcc, "Amy", "台北", amount), "交易日期": dt.datetime.combine(TRADE_DAY, dt.time())}
    return {**line, "UF": float(UF / 100), **changes}


def bbg_lines(*specs: barc_synth.Spec) -> list[tuple]:
    """BBG_DATA：每個標的最新收盤價 = 合成說明書的期初價。"""
    found = {u.ticker: u.initial for s in specs for u in s.underlyings}
    return [price(code, float(initial)) for code, initial in found.items()]


def backup_of(tmp_path: Path, *specs: barc_synth.Spec, name: str = "備援檔.xlsx", **kw) -> Path:
    """和合成說明書一致的備援檔：起單建檔、交易明細、BBG_DATA、評等。`kw` 覆寫 `write_backup` 的參數。"""
    options = {
        "order_lines": [order_line(s) for s in specs],
        "trades": [trade_line(s.product_code) for s in specs],
        "prices": bbg_lines(*specs),
        "price_date": PRICE_DAY,
        "ratings": RATING_LINES,
        **kw,
    }
    return write_backup(tmp_path / name, **options)


def pdfs_of(tmp_path: Path, *specs: barc_synth.Spec) -> list[Path]:
    return with_iis([build_pdf(tmp_path / f"{s.product_code}_TS.pdf", s) for s in specs])


def from_backup(path: Path, *tdccs: str) -> ConditionSource:
    return conditions(read_backup(path), tdccs, FMT, IMPORT, digest=sha256_file(path))


def row_of(source: ConditionSource, tdcc: str):
    (found,) = [r for r in source.sheet.rows if r.product_code.value == tdcc]
    return found


def value(record, key: str):
    cell = record.get(key)
    return None if cell is None else cell.value


# ---------- fcn-batch --backup ----------


def test_cli_checks_pdfs_from_the_backup_without_a_database(tmp_path, monkeypatch, capsys) -> None:
    from fcn_checker import cli
    from sp_workflow import database

    def no_database(*args, **kwargs):
        raise AssertionError("備援核對不能連資料庫")

    monkeypatch.setattr(database, "connect", no_database)
    s = spec()
    book = backup_of(tmp_path, s)
    pdfs = pdfs_of(tmp_path, s)
    root = cli_root(tmp_path, monkeypatch)  # 執行目錄沒有 .env
    assert not (root / ".env").exists()

    code = cli.main(["--backup", str(book), *map(str, pdfs), "--out", str(tmp_path / "out")])

    out = capsys.readouterr().out
    assert code == cli.EXIT[CheckStatus.PASS], out
    [result] = (tmp_path / "out").glob("*.xlsx")
    assert result.name.startswith(f"{BACKUP_STEM}_核對結果_")
    assert NO_WRITE_BACK in out
    source = load_record(root)["metadata"]["inputs"]["reference_sheet"]
    assert source["source"] == BACKUP and source["file"] == book.name and source["sha256"] == sha256_file(book)


def test_cli_backup_and_database_cannot_be_used_together(tmp_path) -> None:
    from fcn_checker import cli

    with pytest.raises(SystemExit):
        cli.main(["--database", "--backup", str(tmp_path / "備援檔.xlsx"), str(tmp_path / f"{OTHER}_TS.pdf")])


def test_cli_unreadable_backup_is_a_whole_batch_error_naming_the_file(tmp_path, monkeypatch, capsys) -> None:
    from fcn_checker import cli

    cli_root(tmp_path, monkeypatch)
    broken = tmp_path / "壞掉的備援檔.xlsx"
    broken.write_text("不是 Excel", encoding="utf-8")

    code = cli.main(["--backup", str(broken), str(tmp_path / f"{OTHER}_TS.pdf"), "--out", str(tmp_path / "out")])

    out = capsys.readouterr()
    assert code == cli.EXIT[CheckStatus.ERROR]
    assert f"條件來源：{broken.name}" in out.out and "從備援檔讀核對條件失敗" in out.err
    assert not (tmp_path / "out").exists()


# ---------- 股價 ----------


def test_next_open_products_price_from_the_opening_page(tmp_path) -> None:
    s = spec(underlyings=(UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1500")),))
    book = backup_of(
        tmp_path,
        s,
        order_lines=[order_line(s, **{"期初價格": "明日開盤價"})],
        prices=[price("1111 JT", 1500.0, open_=1490.0)],  # BBG_DATA 的價格不用
        opens=[open_line("1111 JT", 1234.5, day=NEXT_DAY)],
    )

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == Decimal("1234.5000")
    assert value(record, price_key(1, "strike")) == Decimal("864.1500")  # 1234.5 × 70%
    assert value(record, price_key(1, "ko")) == Decimal("1234.5000")  # 1234.5 × 100%
    assert value(record, "initial_pricing") == "開盤價"


@pytest.mark.parametrize(
    ("opens", "reason"),
    [
        (
            [open_line("1111 JT", 1234.5, day=dt.datetime(2026, 11, 9))],
            "的日期 2026-11-09 不等於 Strike date 2026-11-06（例如交易日隔天休市），算不出進場價；"
            "請在 Strike date 日股開盤後，在這份備援檔重貼「日股開盤(需要再貼)」再重新載入",
        ),
        ([], "沒有開盤價；日股開盤後貼上再核對"),
        ([open_line("2222 JT", 99, day=NEXT_DAY)], "UL_1 1111 JT 沒有開盤價"),
        ([open_line("1111 JT", 1, day=NEXT_DAY), open_line("1111 JT", 2, day=NEXT_DAY)], "有好幾列、開盤價不同"),
    ],
)
def test_next_open_products_without_a_usable_open_get_no_row(tmp_path, opens, reason) -> None:
    s = spec(underlyings=(UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1500")),))
    book = backup_of(
        tmp_path,
        s,
        order_lines=[order_line(s, **{"期初價格": "明日開盤價"})],
        prices=[price("1111 JT", 1500.0)],
        opens=opens,
    )

    source = from_backup(book, s.product_code)

    assert not source.sheet.rows
    assert reason in source.sheet.absent[s.product_code], source.sheet.absent


@pytest.mark.parametrize(
    ("pricing", "initial"),
    [("收盤價", Decimal("123.4500")), ("開盤價", Decimal("99.2500")), ("VWAP", None)],
)
def test_other_products_price_from_bbg_data_and_vwap_stays_blank(tmp_path, pricing, initial) -> None:
    s = spec()
    book = backup_of(tmp_path, s, order_lines=[order_line(s, **{"期初價格": pricing})])

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == initial
    assert value(record, "initial_pricing") == pricing


# ---------- 不核對的原因 ----------


def test_problem_products_are_not_checked_and_the_rest_of_the_batch_is(tmp_path) -> None:
    good, cross, blank, priceless = spec(), spec(product_code=OTHER), spec(product_code=THIRD), "029199990004"
    absent_order, absent_trade = "029199990005", "029199990006"
    lost = spec(product_code=priceless, underlyings=(UL("沒有股價", "紐約證券交易所", "NOP UN", Decimal(1)),))
    book = backup_of(
        tmp_path,
        good,
        order_lines=[
            order_line(good),
            order_line(cross),
            order_line(blank, **{"Coupon p.a. (%)": None}),
            order_line(lost),
            order_line(spec(product_code=absent_trade)),
        ],
        trades=[
            trade_line(good.product_code),
            trade_line(OTHER, 幣別="JPY"),
            trade_line(THIRD),
            trade_line(priceless),
            trade_line(absent_order),
        ],
        prices=bbg_lines(good),
    )

    source = from_backup(book, good.product_code, OTHER, THIRD, priceless, absent_order, absent_trade)

    assert [r.product_code.value for r in source.sheet.rows] == [good.product_code]
    absent = source.sheet.absent
    assert "待確認" in absent[OTHER] and "幣別" in absent[OTHER], absent[OTHER]
    assert "Coupon p.a. (%)：必填" in absent[THIRD]
    assert "NOP UN：股價檔（取價日 2026-11-06）沒有這個代碼" in absent[priceless]
    assert absent[absent_order] == "備援檔的「起單建檔」沒有這檔，不核對"
    assert absent[absent_trade] == "備援檔的「交易明細」沒有這檔，不核對"


def test_reasons_reach_the_check_results_and_cannot_be_released(tmp_path) -> None:
    good, cross = spec(), spec(product_code=OTHER)
    book = backup_of(
        tmp_path,
        good,
        cross,
        trades=[trade_line(good.product_code), trade_line(OTHER, 幣別="JPY")],
    )
    pdfs = pdfs_of(tmp_path, good, cross)

    outcome, _ = run_batch(CONFIG, from_backup(book, good.product_code, OTHER), pdfs, tmp_path / "out", root=tmp_path)

    items = {i.term_sheet.name: i for i in outcome.items}
    assert items[f"{good.product_code}_TS.pdf"].category == Category.PASSED, "同批其他照常核對"
    for kind in ("TS", "IIS"):
        item = items[f"{OTHER}_{kind}.pdf"]
        assert item.category == Category.REVIEW
        assert any("幣別不一致" in m for m in item.problem_messages), item.problem_messages
        assert item.release_problem, "不能人工放行"


def test_cancelled_trades_and_blocked_trade_rows_are_reasons(tmp_path) -> None:
    s, other = spec(), spec(product_code=OTHER)
    book = backup_of(
        tmp_path,
        s,
        order_lines=[order_line(s), order_line(other)],
        trades=[trade_line(s.product_code, 備註="Cancel"), trade_line(OTHER, 金額=None)],
    )

    absent = from_backup(book, s.product_code, OTHER).sheet.absent

    assert absent[s.product_code] == "備援檔的「交易明細」這檔的列都已取消，不核對"
    assert "備援檔的「交易明細」這檔有問題：" in absent[OTHER] and "金額 沒有值" in absent[OTHER]


def test_a_tdcc_on_several_order_lines_is_a_reason(tmp_path) -> None:
    """備援檔的起單建檔同一檔好幾列（#680）：那一檔不核對、原因寫出列號，不是「沒有這檔」。"""
    s = spec()
    book = backup_of(tmp_path, s, order_lines=[order_line(s), order_line(s)], trades=[trade_line(s.product_code)])

    absent = from_backup(book, s.product_code).sheet.absent

    assert absent[s.product_code].startswith("備援檔的「起單建檔」這檔有問題：TDCC：起單建檔裡這檔有好幾列（第 ")
    assert absent[s.product_code].endswith("同一檔只能有一列，請改成一列；改好備援檔再核對")


# ---------- 風險等級、評等 ----------


def test_risk_level_uses_the_backup_prices_and_rating_sheet(tmp_path) -> None:
    s = spec()
    rated = from_backup(backup_of(tmp_path, s), s.product_code)
    unrated = from_backup(backup_of(tmp_path, s, name="沒有評等.xlsx", ratings=[]), s.product_code)

    record = row_of(rated, s.product_code)
    assert value(record, "risk_level") == "RR4"  # 6 個月、3 檔個股、波動率 31.5、評等最好 A+／A1／AA-
    assert value(record, "issuer_rating_sp") == "A+" and value(record, "issuer_rating_fitch") == "AA-"
    assert value(row_of(unrated, s.product_code), "risk_level") == RISK_LEVEL_PENDING
    assert rated.notes == ()
    [note] = unrated.notes  # 待算的原因（#615）：備援核對沒有進度、人工維護畫面可以查
    assert note.startswith(f"{s.product_code} 風險等級待算（RR 轉人工覆核）：") and "評等" in note, note


def test_cli_prints_why_the_risk_level_is_pending(tmp_path, monkeypatch, capsys) -> None:
    from fcn_checker import cli

    s = spec()
    book = backup_of(tmp_path, s, ratings=[])
    cli_root(tmp_path, monkeypatch)

    cli.main(["--backup", str(book), *map(str, pdfs_of(tmp_path, s)), "--out", str(tmp_path / "out")])

    assert f"{s.product_code} 風險等級待算（RR 轉人工覆核）：" in capsys.readouterr().out


# ---------- 不寫回、不連資料庫 ----------


def test_backup_source_writes_nothing_back(tmp_path) -> None:
    s = spec()
    book = backup_of(tmp_path, s)
    source = BackupSource(book, PATHS)
    conditions_ = source.conditions(pdfs_of(tmp_path, s), FMT)
    outcome, receipt = run_batch(CONFIG, conditions_, pdfs_of(tmp_path, s), tmp_path / "out", root=tmp_path)

    assert conditions_.name == BACKUP and not conditions_.is_database
    assert conditions_.files == () and conditions_.hashed == ((book, sha256_file(book)),)  # 讀取前取的 sha256
    assert source.write_back(outcome, receipt) == NO_WRITE_BACK
    with pytest.raises(CheckSourceError, match="不是資料庫來源"):
        write_back(None, outcome, receipt, FMT, prefixes=IMPORT.issuer_prefixes)  # 資料庫寫回也不收備援檔來源


def test_unreadable_backup_is_an_ingestion_error_naming_only_the_file(tmp_path) -> None:
    missing = tmp_path / "沒有這個檔.xlsx"
    with pytest.raises(IngestionError) as raised:
        BackupSource(missing, PATHS).conditions([tmp_path / f"{OTHER}_TS.pdf"], FMT)

    message = str(raised.value)
    assert raised.value.reason_code == "backup_unavailable"
    assert message.startswith(f"從備援檔讀核對條件失敗：讀不到 {missing.name}（") and message.count("讀不到") == 1
    assert str(tmp_path) not in message, "不印完整路徑"


def test_a_backup_changed_after_reading_stops_the_check(tmp_path) -> None:
    """來源快照記讀取前的 sha256：讀完之後、預覽取快照之前改了備援檔，也要擋下（不是用預覽時重算的 hash）。"""
    s = spec()
    book = backup_of(tmp_path, s)
    pdfs = pdfs_of(tmp_path, s)
    source = BackupSource(book, PATHS).conditions(pdfs, FMT)
    backup_of(tmp_path, s, trades=[trade_line(s.product_code, 2000000)])  # 同一個檔名，內容不同

    preview = preview_batch(CONFIG, source, pdfs)

    assert not preview.snapshot.still_valid()
    with pytest.raises(IngestionError) as raised:
        check_batch(preview)
    assert raised.value.reason_code == "source_changed"


def test_bbg_data_from_the_trade_date_asks_for_the_next_days_pull_in_this_backup(tmp_path) -> None:
    """BBG_DATA 取價日等於交易日（交易當天取價，價格是前一天收盤）：停在等股價，提示在同一份備援檔貼交易日隔天取價的
    BBG_DATA（一個交易日一份備援檔，#614 定案；不是換另一份備援檔，那份的交易明細沒有這檔，#618）。"""
    s = spec()
    book = backup_of(tmp_path, s, price_date=dt.datetime.combine(TRADE_DAY, dt.time()))

    source = from_backup(book, s.product_code)

    assert not source.sheet.rows
    assert source.sheet.absent[s.product_code] == (
        "備援檔「BBG_DATA」的取價日 2026-11-05 沒有晚於 Strike date 2026-11-05，還算不出進場價；"
        "請在這份備援檔貼交易日隔天取價的「BBG_DATA」，再重新載入"
    )


def test_loading_does_not_pull_in_psycopg() -> None:
    """備援核對不連資料庫（ADR 0035）：新的 Python 只 import `backup_source`，不會載入 psycopg。"""
    probe = "import sys, sp_workflow.backup_source; print('psycopg' in sys.modules)"
    found = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert found.stdout.strip() == "False"


# ---------- 和資料庫排出的列相同 ----------


@pytest.mark.db
def test_backup_rows_equal_database_rows_for_the_same_data(pg, tmp_path) -> None:
    from sp_workflow import check_source, daily_import
    from sp_workflow.check_terms import recalculate
    from sp_workflow.credit_ratings import INITIAL, load_rows
    from sp_workflow.order_terms import collect_orders
    from sp_workflow.product_terms import drafts_from, write_batch

    jp = UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1500"))
    close, open_, vwap = spec(), spec(product_code=OTHER, underlyings=(jp,)), spec(product_code=THIRD)
    missing = "029199990004"  # 交易明細沒有這檔
    lines = [
        order_line(close),
        order_line(open_, **{"期初價格": "明日開盤價"}),
        order_line(vwap, **{"期初價格": "VWAP"}),
        order_line(spec(product_code=missing)),
    ]
    trades = [trade_line(close.product_code), trade_line(OTHER, 500000), trade_line(THIRD), trade_line(OTHER, 20000)]
    prices = [*bbg_lines(close), price("1111 JT", 1500.0, open_=1490.0)]
    ratings = load_rows(pg)  # 兩邊同一份評等：資料庫的初始評等表寫進備援檔的評等分頁
    names = {e.key: e.name for e in ratings.entities}
    rating_lines = [
        (
            r.issuer,
            r.role,
            names[r.key],
            r.sp,
            r.moodys,
            r.fitch,
            None if r.effective_date == INITIAL else r.effective_date,
        )
        for r in ratings.ratings
    ]
    book = backup_of(
        tmp_path,
        order_lines=lines,
        trades=trades,
        prices=prices,
        opens=[open_line("1111 JT", 1234.5, day=NEXT_DAY)],
        ratings=rating_lines,
    )
    # 資料庫：交易日那一份股價檔（風險等級用）、備援檔那天的 BBG_Data、明日開盤價那天之後的 BBG_Data（最新開盤價 1234.5）
    for day, rows in (
        (dt.datetime.combine(TRADE_DAY, dt.time()), prices),
        (PRICE_DAY, prices),
        (dt.datetime(2026, 11, 9), [*bbg_lines(close), price("1111 JT", 1300.0, open_=1234.5)]),
    ):
        daily = write_daily(tmp_path / f"每日更新_{day:%Y%m%d}.xlsx", trades, rows, price_date=day)
        daily_import.import_daily(daily, pg, calendar=IMPORT.calendar)
    sheet = write_sheet(tmp_path / "起單建檔_20261105.xlsx", lines)
    tdccs = [close.product_code, OTHER, THIRD, missing]
    rows = collect_orders("\n".join(tdccs), sheet, IMPORT.issuer_prefixes, IMPORT.calendar)
    write_batch(pg, drafts_from(rows, IMPORT, pg), IMPORT)
    recalculate(pg, IMPORT)

    database = check_source.conditions(pg, tdccs, FMT, prefixes=IMPORT.issuer_prefixes)
    backup = from_backup(book, *tdccs)

    assert set(backup.sheet.absent) == set(database.sheet.absent) == {missing}
    assert [r.product_code.value for r in backup.sheet.rows] == [close.product_code, OTHER, THIRD]
    assert [value(r, "risk_level") for r in backup.sheet.rows] == ["RR4"] * 3  # 算得出來，不是兩邊都空白
    assert value(row_of(backup, OTHER), price_key(1, "initial")) == Decimal("1234.5000")
    assert backup.table.headers == database.table.headers
    for ours, theirs in zip(backup.table.rows, database.table.rows, strict=True):
        different = [
            (header, a, b)
            for header, a, b in zip(backup.table.headers, ours, theirs, strict=True)
            if not same_value(a, b)
        ]
        assert not different, different

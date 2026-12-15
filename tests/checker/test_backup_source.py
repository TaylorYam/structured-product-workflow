"""備援核對的條件來源（#614、#683、ADR 0035）：從備援檔（評等）、貼上的交易明細與起單建檔、價格檔算出核對條件，
不連資料庫、不寫回。

- `fcn-batch --backup --trades --orders --price-folder` 跑完預覽、核對、存檔（沒有 `.env`、不連資料庫），結果檔名與
  核對紀錄的來源（備援檔、兩份貼上檔與用到的每一份價格檔的檔名、sha256）。
- 同一天的資料用貼上（畫面顯示的字、剪貼簿的完整值，新舊交易明細版面）和用舊備援檔（兩頁貼在檔裡）算出的核對條件
  逐欄相同（#683）。
- 股價讀價格檔（#682）：收盤價、開盤價取 Strike date 之後第一份存在的檔（那一列的昨日價格日期要等於 Strike date）；
  明日開盤價取檔名等於 Strike date 那份的今日開盤價；找不到檔、日期不符、缺代碼、值衝突時不產生列、寫出原因；
  VWAP 留空。風險等級的波動率和進場價同一份：交易日之後第一份（#708）。
- 交叉比對有差異、缺必填欄、缺股價等的那一檔不核對，原因在配對結果，同批其他照常。
- 同一組資料放進資料庫與備援檔，兩邊排出的核對條件列逐欄相同（`db` 測試）。
資料全部虛構（tests/checker/barc_synth.py、tests/backup_synth.py、tests/price_synth.py）。
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import barc_synth
import price_synth
from backup_synth import order_rows, trade_rows, write_backup, write_pasted, xml_spreadsheet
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
from sp_workflow.backup_batch import ORDER_FILE, TRADE_FILE, Pasted, PreparedBatch, read_pasted
from sp_workflow.backup_book import read_backup
from sp_workflow.backup_paste import xml_text
from sp_workflow.backup_source import NO_WRITE_BACK, BackupSource, conditions, risk_of
from sp_workflow.check_source import CheckSourceError, write_back
from sp_workflow.file_tools import sha256_file
from sp_workflow.import_config import load_import_config
from sp_workflow.price_files import PriceFolder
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
BEFORE_DAY = dt.date(2026, 11, 4)  # 交易日那份價格檔的昨日價格日期
PRICE_DAY = dt.date(2026, 11, 6)  # 交易日的下一份價格檔（昨日價格日期是交易日）
NEXT_DAY = dt.date(2026, 11, 6)  # 明日開盤價的 Strike date（交易日之後下一個日股營業日）
PRICE_DIR = "價格檔"  # 合成價格檔資料夾（備援檔旁邊）
UF = Decimal("1.59")  # 交易明細的 UF 是比例 0.0159；起單建檔放 100 − UF
OTHER = "029199990002"
THIRD = "029199990003"
BARC_RATINGS = Ratings(sp="A+", moodys="A1", fitch="AA-")
RATING_LINES = [("BARC", "發行機構", "Barclays Bank PLC", "A+", "A1", "AA-", None)]


def spec(**changes) -> barc_synth.Spec:
    """BARC 合成商品，日期換到假日表涵蓋的範圍（2026-10），發行機構評等同備援檔的評等分頁。

    交易日早於 2026-11-26 的審查，封面印交易日當時最近一次的審查通過日期 2026-06-11（Issue #699）。
    """
    return barc_synth.Spec(**{"approval": dt.date(2026, 6, 11), **changes}).with_(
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
    """每日匯入的 BBG_Data（資料庫那一邊）：每個標的最新收盤價 = 合成說明書的期初價。"""
    found = {u.ticker: u.initial for s in specs for u in s.underlyings}
    return [price(code, float(initial)) for code, initial in found.items()]


def price_lines(*specs: barc_synth.Spec, last: dt.date = TRADE_DAY, **kw: object) -> list[tuple]:
    """價格檔的列：每個標的昨日收盤價 = 合成說明書的期初價，昨日價格日期是 `last`。"""
    found = {u.ticker: u.initial for s in specs for u in s.underlyings}
    return [price_synth.line(code, float(initial), last=last, **kw) for code, initial in found.items()]


def default_files(*specs: barc_synth.Spec) -> dict[dt.date, list[tuple]]:
    """交易日那份與下一份（交易日的收盤價與波動率，#708），同每天早上更新的價格檔。"""
    return {TRADE_DAY: price_lines(*specs, last=BEFORE_DAY), PRICE_DAY: price_lines(*specs)}


def prices_of(book: Path) -> Path:
    """備援檔旁邊的合成價格檔資料夾。"""
    return book.parent / PRICE_DIR


_PASTED = ("trades", "order_lines", "trade_headers", "order_headers")  # `write_pasted` 的參數


def backup_of(
    tmp_path: Path,
    *specs: barc_synth.Spec,
    name: str = "備援檔.xlsx",
    files: dict[dt.date, list[tuple]] | None = None,
    **kw,
) -> Path:
    """和合成說明書一致的備援檔（評等）；同一個資料夾存貼上的交易明細與起單建檔（同載入預覽存進批次資料夾，#683），
    旁邊的 `價格檔` 資料夾放合成價格檔（`files`：日期 → 列，預設 `default_files`；已經有的同名檔照樣覆寫）。
    `kw` 裡 `trades`、`order_lines`（與表頭）給 `write_pasted`，其他覆寫 `write_backup` 的參數。"""
    pasted = {"order_lines": [order_line(s) for s in specs], "trades": [trade_line(s.product_code) for s in specs]}
    pasted.update({key: kw.pop(key) for key in _PASTED if key in kw})
    price_synth.write_folder(tmp_path / PRICE_DIR, default_files(*specs) if files is None else files)
    write_pasted(tmp_path, **pasted)
    return write_backup(tmp_path / name, **{"ratings": RATING_LINES, **kw})


def pasted_of(book: Path) -> tuple[Path, Path]:
    """備援檔旁邊存的 (交易明細檔, 起單建檔檔)。"""
    return PreparedBatch(book.parent).files


def pdfs_of(tmp_path: Path, *specs: barc_synth.Spec) -> list[Path]:
    return with_iis([build_pdf(tmp_path / f"{s.product_code}_TS.pdf", s) for s in specs])


def from_backup(path: Path, *tdccs: str, pasted: Pasted | None = None) -> ConditionSource:
    prices = PriceFolder(prices_of(path))
    pasted = pasted or read_pasted(*pasted_of(path))
    return conditions(read_backup(path), pasted, prices, tdccs, FMT, IMPORT, digest=sha256_file(path))


def row_of(source: ConditionSource, tdcc: str):
    (found,) = [r for r in source.sheet.rows if r.product_code.value == tdcc]
    return found


def value(record, key: str):
    cell = record.get(key)
    return None if cell is None else cell.value


# ---------- fcn-batch --backup --price-folder ----------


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

    folder = prices_of(book)
    trades, orders = pasted_of(book)
    code = cli.main(
        [
            *("--backup", str(book), "--trades", str(trades), "--orders", str(orders)),
            *("--price-folder", str(folder), *map(str, pdfs), "--out", str(tmp_path / "out")),
        ]
    )

    out = capsys.readouterr().out
    assert code == cli.EXIT[CheckStatus.PASS], out
    [result] = (tmp_path / "out").glob("*.xlsx")
    assert result.name.startswith(f"{BACKUP_STEM}_核對結果_")
    assert NO_WRITE_BACK in out
    source = load_record(root)["metadata"]["inputs"]["reference_sheet"]
    assert source["source"] == BACKUP and source["file"] == book.name and source["sha256"] == sha256_file(book)
    assert source["pasted_files"] == [{"file": p.name, "sha256": sha256_file(p)} for p in (trades, orders)]
    assert [p["file"] for p in source["pasted_files"]] == [TRADE_FILE, ORDER_FILE]
    used = [folder / "20261106.xlsx"]  # 交易日之後第一份：收盤價與波動率同一份（#708），交易日那份不讀
    assert source["price_files"] == [{"file": p.name, "sha256": sha256_file(p)} for p in used]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--orders", "o", "--price-folder", "x"], "要用 --trades 指定交易明細檔"),
        (["--trades", "t", "--price-folder", "x"], "要用 --orders 指定起單建檔檔"),
        (["--trades", "t", "--orders", "o"], "要用 --price-folder 指定價格檔資料夾"),
        (["--database", "--price-folder", "x"], "--price-folder 只和 --backup 一起用"),
        (["--database", "--trades", "t"], "--trades 只和 --backup 一起用"),
        (["--database", "--orders", "o"], "--orders 只和 --backup 一起用"),
    ],
)
def test_cli_backup_files_go_with_backup_only(tmp_path, capsys, extra, message) -> None:
    from fcn_checker import cli

    backup = [] if "--database" in extra else ["--backup", str(tmp_path / "備援檔.xlsx")]
    with pytest.raises(SystemExit):
        cli.main([*backup, *extra, str(tmp_path / f"{OTHER}_TS.pdf")])
    assert message in capsys.readouterr().err


def test_cli_backup_and_database_cannot_be_used_together(tmp_path) -> None:
    from fcn_checker import cli

    with pytest.raises(SystemExit):
        cli.main(["--database", "--backup", str(tmp_path / "備援檔.xlsx"), str(tmp_path / f"{OTHER}_TS.pdf")])


def test_cli_unreadable_backup_is_a_whole_batch_error_naming_the_file(tmp_path, monkeypatch, capsys) -> None:
    from fcn_checker import cli

    cli_root(tmp_path, monkeypatch)
    broken = tmp_path / "壞掉的備援檔.xlsx"
    broken.write_text("不是 Excel", encoding="utf-8")

    code = cli.main(
        [
            *("--backup", str(broken), "--trades", "t.txt", "--orders", "o.txt"),
            "--price-folder",
            str(tmp_path),
            str(tmp_path / f"{OTHER}_TS.pdf"),
            "--out",
            str(tmp_path / "out"),
        ]
    )

    out = capsys.readouterr()
    assert code == cli.EXIT[CheckStatus.ERROR]
    assert f"條件來源：{broken.name}" in out.out and "從備援檔讀核對條件失敗" in out.err
    assert not (tmp_path / "out").exists()


# ---------- 股價（價格檔，#682） ----------


JP = UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1500"))


def next_open_backup(tmp_path: Path, files: dict[dt.date, list[tuple]], **changes) -> tuple[barc_synth.Spec, Path]:
    s = spec(underlyings=(JP,), **changes)
    book = backup_of(tmp_path, s, order_lines=[order_line(s, **{"期初價格": "明日開盤價"})], files=files)
    return s, book


def test_next_open_products_price_from_the_strike_date_file(tmp_path) -> None:
    files = {
        TRADE_DAY: [price_synth.line("1111 JT", 1500.0, last=BEFORE_DAY)],
        NEXT_DAY: [
            price_synth.line("1111 JT", 1500.0, last=TRADE_DAY, open_=1490.0, today=NEXT_DAY, today_open=1234.5)
        ],
    }
    s, book = next_open_backup(tmp_path, files)

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == Decimal("1234.5000")  # 今日開盤價，不是昨日的收盤或開盤
    assert value(record, price_key(1, "strike")) == Decimal("864.1500")  # 1234.5 × 70%
    assert value(record, price_key(1, "ko")) == Decimal("1234.5000")  # 1234.5 × 100%
    assert value(record, "initial_pricing") == "開盤價"


def test_next_open_after_a_japanese_holiday_needs_no_repaste(tmp_path) -> None:
    """交易日 11/2 的隔天 11/3 日本休市：Strike date 是 11/4，11/4 那份價格檔一出來就能核對（不用重貼）。"""
    trade_day, strike = dt.date(2026, 11, 2), dt.date(2026, 11, 4)
    files = {
        trade_day: [price_synth.line("1111 JT", 1500.0, last=dt.date(2026, 10, 30))],
        strike: [price_synth.line("1111 JT", 1500.0, last=trade_day, today=strike, today_open=1222)],
    }
    s = spec(underlyings=(JP,)).with_(trade_date=trade_day)
    book = backup_of(
        tmp_path,
        s,
        order_lines=[order_line(s, **{"期初價格": "明日開盤價"})],
        trades=[trade_line(s.product_code, 交易日期=dt.datetime.combine(trade_day, dt.time()))],
        files=files,
    )

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == Decimal("1222.0000")


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {TRADE_DAY: [price_synth.line("1111 JT", last=BEFORE_DAY)]},
            "期初價格是明日開盤價（Strike date 2026-11-06）：找不到 20261106.xlsx（價格檔資料夾：",
        ),
        (
            {NEXT_DAY: [price_synth.line("1111 JT", last=TRADE_DAY, today=dt.date(2026, 11, 5), today_open=1)]},
            "價格檔 20261106.xlsx：UL_1 1111 JT：今日價格日期是 2026-11-05，不是 2026-11-06，算不出進場價",
        ),
        ({NEXT_DAY: [price_synth.line("2222 JT", last=TRADE_DAY)]}, "UL_1 1111 JT：沒有這個代碼"),
        (
            {NEXT_DAY: [price_synth.line("1111 JT", last=TRADE_DAY, today=NEXT_DAY, today_open=None)]},
            "UL_1 1111 JT：今日開盤價空白",
        ),
        (
            {
                NEXT_DAY: [
                    price_synth.line("1111 JT", last=TRADE_DAY, today=NEXT_DAY, today_open=1),
                    price_synth.line("1111 JT", last=TRADE_DAY, today=NEXT_DAY, today_open=2),
                ]
            },
            "UL_1 1111 JT：有 2 列、今日價格日期或今日開盤價不同",
        ),
    ],
)
def test_next_open_products_without_a_usable_open_get_no_row(tmp_path, files, reason) -> None:
    s, book = next_open_backup(tmp_path, files)

    source = from_backup(book, s.product_code)

    assert not source.sheet.rows
    assert reason in source.sheet.absent[s.product_code], source.sheet.absent


@pytest.mark.parametrize(
    ("pricing", "initial"),
    [("收盤價", Decimal("123.4500")), ("開盤價", Decimal("99.2500")), ("VWAP", None)],
)
def test_other_products_price_from_the_next_file_and_vwap_stays_blank(tmp_path, pricing, initial) -> None:
    s = spec()
    book = backup_of(tmp_path, s, order_lines=[order_line(s, **{"期初價格": pricing})])

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == initial
    assert value(record, "initial_pricing") == pricing


def test_vwap_products_need_no_price_file(tmp_path) -> None:
    s = spec()
    book = backup_of(tmp_path, s, order_lines=[order_line(s, **{"期初價格": "VWAP"})], files={})

    record = row_of(from_backup(book, s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) is None
    assert value(record, "risk_level") == RISK_LEVEL_PENDING  # 交易日之後沒有價格檔：風險等級待算（另寫原因）


def test_a_missing_next_file_takes_the_first_later_one(tmp_path) -> None:
    """Strike date 11/5，11/6 的檔不存在、11/9 存在：取 11/9 那份（那一列的昨日價格日期是 11/5）。"""
    s = spec()
    later = dt.date(2026, 11, 9)
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY), later: price_lines(s)}

    record = row_of(from_backup(backup_of(tmp_path, s, files=files), s.product_code), s.product_code)

    assert value(record, price_key(1, "initial")) == Decimal("123.4500")


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {TRADE_DAY: "BEFORE", dt.date(2026, 11, 9): dt.date(2026, 11, 6)},
            "價格檔 20261109.xlsx：UL_1 {code}：昨日價格日期是 2026-11-06，不是 2026-11-05",
        ),
        (
            {TRADE_DAY: "BEFORE", PRICE_DAY: dt.date(2022, 3, 1)},  # 日期停在很久以前的 ETF
            "價格檔 20261106.xlsx：UL_1 {code}：昨日價格日期是 2022-03-01，不是 2026-11-05",
        ),
        (
            {TRADE_DAY: "BEFORE"},
            "期初價格是收盤價（Strike date 2026-11-05）：找不到 20261106.xlsx，也沒有更晚的價格檔（價格檔資料夾：",
        ),
    ],
)
def test_closing_prices_from_a_file_with_the_wrong_date_get_no_row(tmp_path, files, reason) -> None:
    s = spec()
    files = {day: price_lines(s, last=BEFORE_DAY if last == "BEFORE" else last) for day, last in files.items()}

    source = from_backup(backup_of(tmp_path, s, files=files), s.product_code)

    assert not source.sheet.rows
    assert reason.format(code=s.underlyings[0].ticker) in source.sheet.absent[s.product_code]


def test_a_conflicting_price_names_the_underlying_and_file(tmp_path) -> None:
    s = spec()
    first = s.underlyings[1].ticker
    lines = [*price_lines(s), price_synth.line(first, 1.0, last=TRADE_DAY)]
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY), PRICE_DAY: lines}

    source = from_backup(backup_of(tmp_path, s, files=files), s.product_code)

    assert (
        f"價格檔 20261106.xlsx：UL_2 {first}：有 2 列、昨日價格日期或昨日收盤價不同"
        in source.sheet.absent[s.product_code]
    )


def test_a_price_that_is_not_positive_names_the_price_file(tmp_path) -> None:
    """#722（使用者 2026-12-15 同意的行為變更）：原因寫出那一份價格檔與欄名，不再是假造的「Strike date + 1」取價日。"""
    s = spec()
    first = s.underlyings[0].ticker
    lines = [price_synth.line(first, -1.5, last=TRADE_DAY), *price_lines(s)[1:]]
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY), PRICE_DAY: lines}

    source = from_backup(backup_of(tmp_path, s, files=files), s.product_code)

    assert not source.sheet.rows
    assert source.sheet.absent[s.product_code] == (
        f"備援算出的核對條件不是「完成」：待確認（UL_1 {first}：價格檔 20261106.xlsx 的昨日收盤價 -1.5 不是正數）"
        "；改好貼上的資料或價格檔再核對"
    )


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
        files=default_files(good),
    )

    source = from_backup(book, good.product_code, OTHER, THIRD, priceless, absent_order, absent_trade)

    assert [r.product_code.value for r in source.sheet.rows] == [good.product_code]
    absent = source.sheet.absent
    assert "待確認" in absent[OTHER] and "幣別" in absent[OTHER], absent[OTHER]
    assert "Coupon p.a. (%)：必填" in absent[THIRD]
    assert "價格檔 20261106.xlsx：UL_1 NOP UN：沒有這個代碼，算不出進場價" in absent[priceless]
    assert absent[absent_order] == "貼上的「起單建檔」沒有這檔，不核對"
    assert absent[absent_trade] == "貼上的「交易明細」沒有這檔，不核對"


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

    assert absent[s.product_code] == "貼上的「交易明細」這檔的列都已取消，不核對"
    assert "貼上的「交易明細」這檔有問題：" in absent[OTHER] and "金額 沒有值" in absent[OTHER]


def test_a_tdcc_on_several_order_lines_is_a_reason(tmp_path) -> None:
    """貼上的起單建檔同一檔好幾列（#680）：那一檔不核對、原因寫出列號（貼上內容的第幾列），不是「沒有這檔」。"""
    s = spec()
    book = backup_of(tmp_path, s, order_lines=[order_line(s), order_line(s)], trades=[trade_line(s.product_code)])

    absent = from_backup(book, s.product_code).sheet.absent

    assert absent[s.product_code].startswith("貼上的「起單建檔」這檔有問題：TDCC：起單建檔裡這檔有好幾列（第 2、3 列）")
    assert absent[s.product_code].endswith("同一檔只能有一列，請改成一列；改好後重新貼上、重新載入預覽")


# ---------- 風險等級、評等 ----------


def test_risk_level_uses_the_trade_date_file_and_rating_sheet(tmp_path) -> None:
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


def risk_columns(s: barc_synth.Spec) -> dict[str, object]:
    """`risk_of` 要的商品欄：標的與天期。"""
    return {f"underlying_{n}": u.ticker for n, u in enumerate(s.underlyings, 1)} | {"tenor_months": s.tenor}


@pytest.mark.parametrize("trade_day_file", ["低波動率", "沒有這些代碼", "沒有這份"])
def test_volatility_comes_from_the_same_file_as_the_entry_price(tmp_path, trade_day_file) -> None:
    """#708（使用者 2026-12-14）：波動率和進場價用同一份價格檔，交易日之後第一份（裡面是交易日的收盤價與波動率），
    不是檔名等於交易日那一份；交易日那份缺代碼（12/11 那份的情形）或沒有都不影響。"""
    s = spec()
    files = {PRICE_DAY: price_lines(s, vol=90.0)}
    if trade_day_file == "低波動率":
        files[TRADE_DAY] = price_lines(s, last=BEFORE_DAY, vol=12.5)
    elif trade_day_file == "沒有這些代碼":
        files[TRADE_DAY] = [price_synth.line("ZZZ UN", last=BEFORE_DAY)]
    folder = price_synth.write_folder(tmp_path, files)
    ratings = read_backup(backup_of(tmp_path / "備援", s)).ratings

    risk = risk_of(s.product_code, risk_columns(s), TRADE_DAY, PriceFolder(folder), ratings, IMPORT)

    assert risk.detail is not None, risk.reason
    assert risk.detail.average_volatility == Decimal("90.00")


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("NONE", "UL_1 {code}：價格檔 20261106.xlsx 沒有這個代碼"),
        ("LATER", "波動率要用交易日之後第一份價格檔（同進場價），找不到 20261106.xlsx，也沒有更晚的價格檔"),
    ],
)
def test_a_pending_volatility_names_the_file_after_the_trade_date(tmp_path, kind, reason) -> None:
    """寄信草稿也用 `risk_of` 重算：交易日之後那一份缺代碼、或還沒有任何一份時待算，原因寫出哪一份。"""
    s = spec()
    code = s.underlyings[0].ticker
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY)}
    if kind == "NONE":
        files[PRICE_DAY] = price_lines(s)[1:]
    folder = price_synth.write_folder(tmp_path, files)
    ratings = read_backup(backup_of(tmp_path / "備援", s)).ratings

    risk = risk_of(s.product_code, risk_columns(s), TRADE_DAY, PriceFolder(folder), ratings, IMPORT)

    assert risk.detail is None
    assert reason.format(code=code) in risk.reason, risk.reason


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("BLANK", "UL_1 {code}：價格檔 20261106.xlsx 沒有 200 日波動率"),
        ("TWICE", "UL_1 {code}：價格檔 20261106.xlsx 這個代碼有好幾列、值不同"),
    ],
)
def test_a_pending_volatility_names_the_entry_price_file(tmp_path, kind, reason) -> None:
    """進場價取得到、波動率空白或好幾列不同：這檔照樣核對，風險等級待算，原因寫出取進場價的那一份。"""
    s = spec()
    code, initial = s.underlyings[0].ticker, float(s.underlyings[0].initial)
    others = price_lines(s)[1:]
    kinds = {
        "BLANK": [price_synth.line(code, initial, last=TRADE_DAY, vol=None), *others],
        "TWICE": [
            price_synth.line(code, initial, last=TRADE_DAY, vol=1),
            price_synth.line(code, initial, last=TRADE_DAY, vol=2),
            *others,
        ],
    }
    files = {TRADE_DAY: price_lines(s, last=BEFORE_DAY), PRICE_DAY: kinds[kind]}

    source = from_backup(backup_of(tmp_path, s, files=files), s.product_code)

    assert value(row_of(source, s.product_code), "risk_level") == RISK_LEVEL_PENDING
    [note] = source.notes
    assert reason.format(code=code) in note, note
    assert "交易日之後也還沒有" not in note


def test_cli_prints_why_the_risk_level_is_pending(tmp_path, monkeypatch, capsys) -> None:
    from fcn_checker import cli

    s = spec()
    book = backup_of(tmp_path, s, ratings=[])
    cli_root(tmp_path, monkeypatch)

    folder = str(prices_of(book))
    trades, orders = map(str, pasted_of(book))
    cli.main(
        [
            *("--backup", str(book), "--trades", trades, "--orders", orders),
            "--price-folder",
            folder,
            *map(str, pdfs_of(tmp_path, s)),
            "--out",
            str(tmp_path / "out"),
        ]
    )

    assert f"{s.product_code} 風險等級待算（RR 轉人工覆核）：" in capsys.readouterr().out


# ---------- 不寫回、不連資料庫 ----------


def test_backup_source_writes_nothing_back(tmp_path) -> None:
    s = spec()
    book = backup_of(tmp_path, s)
    folder = prices_of(book)
    source = BackupSource(book, *pasted_of(book), folder, PATHS)
    conditions_ = source.conditions(pdfs_of(tmp_path, s), FMT)
    outcome, receipt = run_batch(CONFIG, conditions_, pdfs_of(tmp_path, s), tmp_path / "out", root=tmp_path)

    assert conditions_.name == BACKUP and not conditions_.is_database
    used = [folder / "20261106.xlsx"]  # 收盤價與波動率同一份（#708）
    assert conditions_.files == ()
    read = (book, *pasted_of(book), *used)
    assert conditions_.hashed == tuple((p, sha256_file(p)) for p in read)  # 讀取時取的
    assert source.write_back(outcome, receipt) == NO_WRITE_BACK
    with pytest.raises(CheckSourceError, match="不是資料庫來源"):
        write_back(None, outcome, receipt, FMT, prefixes=IMPORT.issuer_prefixes)  # 資料庫寫回也不收備援檔來源


@pytest.mark.parametrize("which", ["book", "trades", "orders"])
def test_unreadable_inputs_are_an_ingestion_error_naming_only_the_file(tmp_path, which) -> None:
    book = backup_of(tmp_path, spec())
    trades, orders = pasted_of(book)
    missing = {"book": tmp_path / "沒有這個檔.xlsx", "trades": trades, "orders": orders}[which]
    if which != "book":
        missing.unlink()
    inputs = {"book": book, "trades": trades, "orders": orders, which: missing}
    with pytest.raises(IngestionError) as raised:
        BackupSource(*inputs.values(), tmp_path, PATHS).conditions([tmp_path / f"{OTHER}_TS.pdf"], FMT)

    message = str(raised.value)
    assert raised.value.reason_code == "backup_unavailable"
    assert message.startswith(f"從備援檔讀核對條件失敗：讀不到 {missing.name}（") and message.count("讀不到") == 1
    assert str(tmp_path) not in message, "不印完整路徑"


def test_a_wrong_pasted_file_names_the_file_and_the_problem(tmp_path) -> None:
    book = backup_of(tmp_path, spec())
    trades, orders = pasted_of(book)
    orders.write_bytes(trades.read_bytes())  # 交易明細存成起單建檔

    with pytest.raises(IngestionError) as raised:
        BackupSource(book, trades, orders, tmp_path, PATHS).conditions([tmp_path / f"{OTHER}_TS.pdf"], FMT)

    assert str(raised.value) == (
        f"讀貼上的交易明細、起單建檔失敗：{ORDER_FILE}：「起單建檔」那一格貼的是交易明細（表頭是交易明細的欄），"
        "請改貼到「交易明細」那一格"
    )


@pytest.mark.parametrize("changed", ["book", "trades", "orders"])
def test_an_input_changed_after_reading_stops_the_check(tmp_path, changed) -> None:
    """來源快照記讀取時的 sha256：讀完之後、預覽取快照之前改了備援檔或存下來的貼上檔，也要擋下（不是用預覽時重算的
    hash；#683）。"""
    s = spec()
    book = backup_of(tmp_path, s)
    pdfs = pdfs_of(tmp_path, s)
    source = BackupSource(book, *pasted_of(book), prices_of(book), PATHS).conditions(pdfs, FMT)
    if changed == "book":  # 同一個檔名，內容不同
        write_backup(book, ratings=[])
    elif changed == "trades":
        write_pasted(tmp_path, trades=[trade_line(s.product_code, 2000000)], order_lines=[order_line(s)])
    else:
        write_pasted(tmp_path, trades=[trade_line(s.product_code)], order_lines=[order_line(s, **{"Tenor (m)": 9})])

    preview = preview_batch(CONFIG, source, pdfs)

    assert not preview.snapshot.still_valid()
    with pytest.raises(IngestionError) as raised:
        check_batch(preview)
    assert raised.value.reason_code == "source_changed"


def test_a_price_file_changed_after_loading_stops_the_check(tmp_path) -> None:
    """載入預覽之後用到的價格檔有變（例如當天早上又更新了）：核對前擋下、要求重新載入（同備援檔，#682）。"""
    s = spec()
    book = backup_of(tmp_path, s)
    pdfs = pdfs_of(tmp_path, s)
    source = BackupSource(book, *pasted_of(book), prices_of(book), PATHS).conditions(pdfs, FMT)
    price_synth.write_prices(prices_of(book), PRICE_DAY, price_lines(s, open_=1.0))  # 同一個檔名，內容不同

    preview = preview_batch(CONFIG, source, pdfs)

    assert not preview.snapshot.still_valid()
    with pytest.raises(IngestionError) as raised:
        check_batch(preview)
    assert raised.value.reason_code == "source_changed"


def test_a_price_file_that_appears_later_does_not_stop_the_check(tmp_path) -> None:
    """沒用到的價格檔（載入之後才出現的更晚的那份）不在來源快照：不擋核對。"""
    s = spec()
    book = backup_of(tmp_path, s)
    pdfs = pdfs_of(tmp_path, s)
    source = BackupSource(book, *pasted_of(book), prices_of(book), PATHS).conditions(pdfs, FMT)
    price_synth.write_prices(prices_of(book), dt.date(2026, 11, 9), price_lines(s, last=PRICE_DAY))

    assert preview_batch(CONFIG, source, pdfs).snapshot.still_valid()


def test_loading_does_not_pull_in_psycopg() -> None:
    """備援核對不連資料庫（ADR 0035）：新的 Python 只 import `backup_source`，不會載入 psycopg。"""
    probe = "import sys, sp_workflow.backup_source; print('psycopg' in sys.modules)"
    found = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert found.stdout.strip() == "False"


# ---------- 貼上和舊備援檔（兩頁貼在檔裡）算出的核對條件相同（#683） ----------


def old_backup_inputs(path: Path, trades: list[dict], lines: list[dict], trade_headers) -> Pasted:
    """#683 以前的做法：交易明細、起單建檔兩頁貼在備援檔裡，直接讀 Excel 格子（同以前 `read_backup` 的讀法）。"""
    import openpyxl

    from sp_workflow import daily_import, order_terms

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "交易明細"
    for row in trade_rows(trades, trade_headers):
        ws.append(row)
    orders = wb.create_sheet("起單建檔")  # 同每天的起單建檔：第 2 列表頭、從 B 欄開始
    orders.append([])
    for row in order_rows(lines):
        orders.append([None, *row])
    wb.save(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        daily = daily_import.read_daily_sheets(wb["交易明細"], None)
        cells = order_terms.sheet_rows([tuple(r) for r in wb["起單建檔"].iter_rows(values_only=True)], "起單建檔")
    finally:
        wb.close()
    return Pasted(path, path, daily, cells)


@pytest.mark.parametrize("source", ["text", "xml"])
@pytest.mark.parametrize("legacy", [False, True], ids=["new", "legacy"])
def test_pasted_and_old_backup_give_the_same_conditions(tmp_path, source, legacy) -> None:
    """同一天的資料：貼上（畫面顯示的字、剪貼簿的完整值）和舊備援檔兩頁直接讀格子，算出的核對條件逐欄相同、
    沒有列的原因也相同（只差說明裡的檔名）。"""
    from db_synth import legacy_trade
    from sp_workflow.daily_import import LEGACY_TRADE_HEADERS, TRADE_HEADERS

    jp = UL("虛構日股", "東京證券交易所", "1111 JT", Decimal("1500"))
    close, open_, vwap = spec(), spec(product_code=OTHER, underlyings=(jp,)), spec(product_code=THIRD)
    cancelled = "029199990004"
    lines = [
        order_line(close, **{"Coupon p.a. (%)": Decimal("7.375")}),
        order_line(open_, **{"期初價格": "明日開盤價"}),
        order_line(vwap, **{"期初價格": "VWAP"}),
        order_line(spec(product_code=cancelled)),
    ]
    trades = [
        trade_line(close.product_code, 3000000),
        trade_line(OTHER, 500000, FC2="Bob"),
        trade_line(THIRD),
        trade_line(OTHER, 20000),
        trade_line(cancelled, 備註="Cancel"),
    ]
    headers = LEGACY_TRADE_HEADERS if legacy else TRADE_HEADERS
    if legacy:
        trades = [legacy_trade(t, "主管") for t in trades]
    jp_line = {"open_": 1490.0, "today": NEXT_DAY, "today_open": 1234.5}
    files = {
        TRADE_DAY: [*price_lines(close, last=BEFORE_DAY), price_synth.line("1111 JT", 1500.0, last=BEFORE_DAY)],
        PRICE_DAY: [*price_lines(close), price_synth.line("1111 JT", 1500.0, last=TRADE_DAY, **jp_line)],
    }
    book = backup_of(tmp_path, order_lines=lines, trades=trades, trade_headers=headers, files=files)
    if source == "xml":  # 剪貼簿的完整值轉成的文字（視窗按 Ctrl+V 時放進貼上區的）
        texts = (
            xml_text(xml_spreadsheet(trade_rows(trades, headers))),
            xml_text(xml_spreadsheet(order_rows(lines))),
        )
        for path, text in zip(pasted_of(book), texts, strict=True):
            path.write_bytes(text.encode("utf-8"))
    tdccs = [close.product_code, OTHER, THIRD, cancelled]

    pasted = from_backup(book, *tdccs)
    old = from_backup(book, *tdccs, pasted=old_backup_inputs(tmp_path / "舊備援檔.xlsx", trades, lines, headers))

    assert [r.product_code.value for r in pasted.sheet.rows] == [close.product_code, OTHER, THIRD]
    assert pasted.sheet.absent == old.sheet.absent == {cancelled: "貼上的「交易明細」這檔的列都已取消，不核對"}
    assert pasted.table.headers == old.table.headers
    assert pasted.table.rows == old.table.rows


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
    jp_line = {"open_": 1490.0, "today": NEXT_DAY, "today_open": 1234.5}
    files = {  # 價格檔：交易日那份、下一份（交易日的收盤價與波動率；日股另有 Strike date 的今日開盤價）
        TRADE_DAY: [*price_lines(close, last=BEFORE_DAY), price_synth.line("1111 JT", 1500.0, last=BEFORE_DAY)],
        PRICE_DAY: [*price_lines(close), price_synth.line("1111 JT", 1500.0, last=TRADE_DAY, **jp_line)],
    }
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
        files=files,
        ratings=rating_lines,
    )
    # 資料庫：交易日那一份股價檔（資料庫的風險等級用）、備援檔那天的 BBG_Data、明日開盤價那天之後的 BBG_Data（最新開盤價 1234.5）
    for day, rows in (
        (dt.datetime.combine(TRADE_DAY, dt.time()), prices),
        (dt.datetime.combine(PRICE_DAY, dt.time()), prices),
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

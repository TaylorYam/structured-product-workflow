"""備援的寄信草稿（#617、ADR 0035）：不連資料庫，商品資料讀核對結果檔「回填後」，FC 讀核對結果檔同一個批次資料夾
裡存下來的交易明細（#683），信箱讀備援檔，風險等級的波動率讀價格檔資料夾裡交易日之後第一份（#708，同進場價）。

- 寄信條件、收件人與副本規則、範本填值、結果清單和正式視窗同一份（`mail_drafts.draft_from`），草稿用假的建立器。
- 信箱分頁沒有固定副本、FC 名字對不到、核對結果檔沒有這檔時，原因寫進結果清單，其他檔照常。
- 同一組資料，資料庫實作與備援實作建出的草稿（收件人、副本、主旨、附件、信件表的值）相同（`db` 測試）。
表、商品、人名、信箱與日期全部虛構（tests/backup_synth.py、tests/order_synth.py、tests/db_synth.py、tests/price_synth.py）。
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

import price_synth
from backup_synth import ORDER_LINES, person, rating, write_backup, write_pasted
from db_synth import inventory, price, seed_mailbox, seed_observable, seed_products, trade, write_daily
from order_synth import A, B, sheet_line
from sp_workflow import backup_mail
from sp_workflow.backup_batch import TRADE_FILE, PreparedBatch
from sp_workflow.backup_book import MAILBOX_SHEET, read_backup
from sp_workflow.backup_mail import NO_FIXED_CC, NOT_IN_RESULT, REPEATED_IN_RESULT, create_backup_drafts
from sp_workflow.backup_source import risk_of
from sp_workflow.check_source import IssuerCodes, RatingColumns, condition_row
from sp_workflow.daily_import import import_daily
from sp_workflow.import_config import load_import_config
from sp_workflow.mail_drafts import DRAFTED, PENDING, Draft, MailDraftError, create_drafts, template_values
from sp_workflow.price_files import PriceFolder
from sp_workflow.product_record import COUPON_BARRIER_FIELD, UnderlyingPrice
from sp_workflow.product_store import read_many
from sp_workflow.risk_level import write_risk_level
from test_generic_backfill import FMT, PATHS
from test_generic_backfill_result import write_result

C = "029199990003"
NOW = dt.datetime(2026, 10, 20, 9, 0, 0)
PEOPLE = [  # 同 db_synth.seed_mailbox：Amy、Ben 是 FC，Pat 是 PM、固定副本
    person("Amy", "amy@example.com", "FC"),
    person("Ben", "ben@example.com", "FC"),
    person("Pat", "pat@example.com", "PM", "是"),
]
RATINGS = [rating(issuer="BARC"), rating(issuer="SG")]  # 029、037 開頭的上手都有評等，風險等級算得出來
TRADE_DAY = dt.date(2026, 10, 15)  # db_synth 交易列的交易日
NEXT_FILE_DAY = dt.date(2026, 10, 16)  # 交易日之後第一份價格檔（昨日價格日期是交易日）
CODES = ("AAA UW", "BBB UN")  # 合成價格檔裡的代碼


class FakeDrafter:
    def __init__(self) -> None:
        self.drafts: list[Draft] = []

    def __call__(self, draft: Draft) -> None:
        self.drafts.append(draft)


def result_line(tdcc: str, **cells) -> dict:
    """核對結果檔「回填後」的一列（同 order_synth 起單建檔的 FCN、核對回填了 ISIN 與發行日），欄名照匯入格式。"""
    row = {
        "TS/IIS完成檢核": "V",
        "交易日期": dt.datetime(2026, 10, 15),
        "Product": "FCN",
        "TDCC Code": tdcc,
        "ISIN Code": "XS0000000001",
        "UF": 1.5,
        "計價幣別": "USD",
        "單位面額": 10000,
        "分公司_1": "北區",
        "分公司_1_承作金額": 300000,
        "分公司_2": "南區",
        "分公司_2_承作金額": 100000,
        **{f"分公司_{n}": "-" for n in range(3, 8)},
        "交易日": dt.datetime(2026, 10, 15),
        "發行日": dt.datetime(2026, 10, 22),
        "最終比價日": dt.datetime(2027, 4, 15),
        "到期日": dt.datetime(2027, 4, 22),
        "期初定價": "收盤價",
        "KO(%)": 100,
        "KO(Freq)": "D",
        "KO(memo)": "Y",
        "K(%)": 80,
        "KI(%)": 65,
        "KI(Freq)": "AM",
        "Coupon p.a. (%)": 12.5,
        "天期(月)": 6,
        "Non-Call(月)": 1,
        "UL_1": "AAA UW",
        "UL_1_進場價": 100,
        "UL_1_執行價": 80,
        "UL_1_下限價": 65,
        "UL_1_KO價": 100,
        "UL_2": "BBB UN",
        "UL_2_進場價": 50,
        "UL_2_執行價": 40,
        "UL_2_下限價": 32.5,
        "UL_2_KO價": 50,
        **{f"UL_{i}{s}": "-" for i in range(3, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")},
    }
    row.update(cells)
    return row


def passed_folder(root: Path, tdcc: str) -> Path:
    folder = root / "2026" / tdcc
    folder.mkdir(parents=True)
    for kind in ("TS", "IIS"):
        (folder / f"{tdcc}_{kind}.pdf").write_bytes(b"%PDF")
    return folder


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "FCN"
    folder.mkdir()
    return folder


@pytest.fixture
def out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def prices_of(backup: Path) -> Path:
    """備援檔旁邊的價格檔資料夾；還沒有時寫交易日那份與下一份合成價格檔（AAA UW、BBB UN）。風險等級讀下一份
    （#708：交易日之後第一份，200日波動率 31.5）；交易日那份的波動率故意不同，讀錯那份時等級會不一樣。"""
    folder = backup.parent / "價格檔"
    if not folder.exists():
        before = TRADE_DAY - dt.timedelta(days=1)
        price_synth.write_prices(folder, TRADE_DAY, [price_synth.line(c, last=before, vol=90.0) for c in CODES])
        price_synth.write_prices(folder, NEXT_FILE_DAY, [price_synth.line(c, last=TRADE_DAY) for c in CODES])
    return folder


def backup_with(path: Path, *, trades=(), order_lines=ORDER_LINES, **kw) -> Path:
    """備援檔（信箱、評等）；同一個資料夾存貼上的交易明細與起單建檔（同核對頁載入預覽存進批次資料夾，#683）。"""
    write_pasted(path.parent, trades=trades, order_lines=order_lines)
    return write_backup(path, **kw)


def run(text: str, root: Path, out: Path, result: Path, backup: Path, prices: Path | None = None):
    """同視窗：交易明細、起單建檔讀核對結果檔那個資料夾裡存下來的兩份。"""
    drafter = FakeDrafter()
    folder = prices_of(backup) if prices is None else prices
    batch = PreparedBatch(result.parent)
    receipt = create_backup_drafts(text, root, out, result, backup, batch, folder, PATHS, drafter=drafter, now=NOW)
    return receipt, drafter


def source_sheet(receipt) -> list[tuple]:
    return list(openpyxl.load_workbook(receipt.list_path)["資料來源"].iter_rows(values_only=True))


def test_drafts_read_the_result_file_and_the_backup(tmp_path: Path, root: Path, out: Path) -> None:
    """商品欄位與分公司讀「回填後」、FC1／FC2 讀存下來的交易明細、收件人與固定副本讀信箱分頁；範本用內建的。"""
    trades = [trade(A, "Amy", "北區", 300000, fc2="Ben"), trade(A, "PB", "南區", 100000, number=None)]
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=trades, people=PEOPLE, ratings=RATINGS)
    result = write_result(tmp_path / "核對結果.xlsx", [result_line(A)])
    folder = passed_folder(root, A)

    receipt, drafter = run(A, root, out, result, backup)

    assert [(o.status, o.to, o.cc, o.reason) for o in receipt.outcomes] == [(DRAFTED, ("Amy", "Ben"), ("Pat",), "")]
    (draft,) = drafter.drafts
    assert draft.to == ("amy@example.com", "ben@example.com") and draft.cc == ("pat@example.com",)
    assert draft.subject == f"[中文TS/IIS] [FCN] - {A}"
    assert draft.attachments == (folder / f"{A}_TS.pdf", folder / f"{A}_IIS.pdf")
    assert draft.template_branches == ("北區", "南區") and draft.template_path is not None
    values = template_values(draft.tdcc, draft.template_product, draft.risk_level, draft.template_prices)
    assert [(line.code, line.initial, line.ko, line.strike, line.ki) for line in draft.template_prices] == [
        ("AAA UW", 100, 100, 80, 65),
        ("BBB UN", 50, 50, 40, 32.5),
    ], "價格表讀「回填後」的 UL 價格（#620）"
    assert values[(10, 3)] == "KO (100%)" and values[(12, 5)] == 32.5
    assert values[(2, 3)] == dt.datetime(2026, 10, 22, tzinfo=dt.UTC), "發行日是核對回填的值"
    assert values[(5, 10)] == "Daily Memory" and values[(5, 13)] == 98.5 and values[(5, 15)] == "EKI"
    book, prices = read_backup(backup), PriceFolder(prices_of(backup))
    level = risk_of(A, draft.template_product, TRADE_DAY, prices, book.ratings, load_import_config(PATHS))
    assert level.detail is not None and level.detail.average_volatility == Decimal("31.50"), level.reason
    assert draft.risk_level == level.level, "風險等級用核對時同一個算法重算（交易日之後第一份價格檔，#708）"
    assert receipt.last_import is None
    sources = dict(source_sheet(receipt))
    assert (sources["備援檔"], sources["核對結果檔"]) == ("備援檔.xlsx", "核對結果.xlsx")
    pasted = PreparedBatch(tmp_path).read()
    assert [(sources[what], sources[f"{what} SHA-256"]) for what in ("交易明細檔", "起單建檔檔")] == [
        (path.name, digest) for path, digest in pasted.digests
    ]


def test_reasons_go_to_the_list_and_other_products_carry_on(tmp_path: Path, root: Path, out: Path) -> None:
    """核對結果檔沒有這檔、同一檔好幾列不同、FC 名字對不到、交易明細沒有這檔、不支援的商品：原因寫進結果清單，其他檔照常。"""
    d, e, f = "029199990004", "029199990005", "029199990006"
    trades = [
        trade(A, "Amy", "北區", 1),
        trade(B, "Amy", "北區", 1),
        trade(C, "Zoe", "北區", 1),
        trade(d, "Amy", "北區", 1),
        trade(f, "Amy", "北區", 1, product="Range Accrual"),
    ]
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=trades, people=PEOPLE, ratings=RATINGS)
    rows = [result_line(A), result_line(C), result_line(d), result_line(d, **{"K(%)": 75}), result_line(e)]
    result = write_result(tmp_path / "核對結果.xlsx", rows)
    for tdcc in (A, B, C, d, e):
        passed_folder(root, tdcc)

    receipt, drafter = run(f"{A} {B} {C} {d} {e} {f}", root, out, result, backup)

    reasons = {o.tdcc: (o.status, o.reason) for o in receipt.outcomes}
    assert reasons[A] == (DRAFTED, "")
    assert reasons[B] == (PENDING, NOT_IN_RESULT)
    assert reasons[C] == (PENDING, "名字對不到信箱：Zoe")
    assert reasons[d] == (PENDING, REPEATED_IN_RESULT)
    assert reasons[e] == (PENDING, "貼上的「交易明細」沒有這檔")
    assert reasons[f][0] == PENDING and reasons[f][1].startswith("不支援的商品類型：Range Accrual")
    assert [d.tdcc for d in drafter.drafts] == [A]
    listed = list(openpyxl.load_workbook(receipt.list_path).active.iter_rows(min_row=2, values_only=True))
    assert [(r[0], r[1], r[4]) for r in listed][1] == (B, PENDING, NOT_IN_RESULT)


def test_blocked_and_cancelled_trade_rows_are_reasons(tmp_path: Path, root: Path, out: Path) -> None:
    """交易明細這檔被擋下（金額沒有值）或列都已取消：沒有 FC，原因分別寫出來（同核對）。"""
    trades = [{**trade(A, "Amy", "北區", 1), "備註": "Cancel"}, {**trade(B, "Amy", "北區", 1), "金額": None}]
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=trades, people=PEOPLE, ratings=RATINGS)
    result = write_result(tmp_path / "核對結果.xlsx", [result_line(A), result_line(B)])
    for tdcc in (A, B):
        passed_folder(root, tdcc)

    receipt, drafter = run(f"{A} {B}", root, out, result, backup)

    reasons = {o.tdcc: (o.status, o.reason) for o in receipt.outcomes}
    assert reasons[A] == (PENDING, "貼上的「交易明細」這檔的列都已取消")
    assert reasons[B][0] == PENDING and reasons[B][1].startswith("貼上的「交易明細」這檔有問題：")
    assert "金額" in reasons[B][1] and drafter.drafts == []


def test_a_file_changed_while_reading_stops_the_batch(tmp_path: Path, root: Path, out: Path, monkeypatch) -> None:
    """同核對：備援檔、核對結果檔讀前讀後的 SHA-256 不同（讀的時候被改過）就整批不做。"""
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=[trade(A, "Amy", "北區", 1)], people=PEOPLE)
    result = write_result(tmp_path / "核對結果.xlsx", [result_line(A)])
    passed_folder(root, A)
    for changed in (backup, result):
        seen: list[Path] = []

        def digest(path: Path, changed: Path = changed, seen: list[Path] = seen) -> str:
            seen.append(path)
            return f"第 {seen.count(path)} 次" if path == changed else "同一份"

        monkeypatch.setattr(backup_mail, "sha256_file", digest)
        with pytest.raises(
            MailDraftError,
            match=re.escape(f"讀取期間{'備援檔' if changed == backup else '核對結果檔'} {changed.name} 已變更"),
        ):
            run(A, root, out, result, backup)
    assert list(out.iterdir()) == []


def test_without_a_fixed_cc_every_product_waits_with_the_reason(tmp_path: Path, root: Path, out: Path) -> None:
    """信箱分頁沒有固定副本：每一檔待處理、原因寫進結果清單（其他原因照列），不建任何草稿；略過的信箱列寫在資料來源頁。"""
    people = [person("Amy", "amy@example.com", "FC"), person("Pat", "不是信箱", "PM", "是")]
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=[trade(A, "Amy", "北區", 1)], people=people)
    result = write_result(tmp_path / "核對結果.xlsx", [result_line(A)])
    passed_folder(root, A)

    receipt, drafter = run(f"{A} {B}", root, out, result, backup)

    assert [(o.status, o.reason) for o in receipt.outcomes] == [
        (PENDING, NO_FIXED_CC),
        (PENDING, f"{NOT_IN_RESULT}；貼上的「交易明細」沒有這檔；根目錄底下找不到商品資料夾；{NO_FIXED_CC}"),
    ]
    assert drafter.drafts == [] and receipt.list_path.exists()
    skipped = [value for key, value in source_sheet(receipt) if key == "信箱分頁略過"]
    assert len(skipped) == 1 and f"「{MAILBOX_SHEET}」第 3 列" in skipped[0]


def test_terms_missing_from_the_result_file_come_from_the_order_sheet(tmp_path: Path, root: Path, out: Path) -> None:
    """DACN 的配息門檻不在「回填後」：取貼上的起單建檔排出的值（同核對）；起單建檔沒有這檔時寫出缺的欄。"""
    dacn = {"Product": "DACN"}
    trades = [trade(A, "Amy", "北區", 1, product="DACN")]
    backup = write_backup(tmp_path / "備援檔.xlsx", people=PEOPLE, ratings=RATINGS)
    results = []
    for name, lines in (("有起單", [sheet_line(A, {"Product": "DACN"})]), ("沒起單", [sheet_line(B)])):
        write_pasted(tmp_path / name, trades=trades, order_lines=lines)  # 兩個批次資料夾
        results.append(write_result(tmp_path / name / "核對結果.xlsx", [result_line(A, **dacn)]))
    passed_folder(root, A)

    drafted, _ = run(A, root, out, results[0], backup)
    (out / "第二次").mkdir()
    waiting, _ = run(A, root, out / "第二次", results[1], backup)

    assert drafted.outcomes[0].status == DRAFTED, drafted.outcomes[0].reason
    assert waiting.outcomes[0].status == PENDING
    assert waiting.outcomes[0].reason == f"商品條件缺 {COUPON_BARRIER_FIELD}"


def test_unusable_files_stop_the_batch_naming_only_the_file(tmp_path: Path, root: Path, out: Path) -> None:
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=[trade(A, "Amy", "北區", 1)], people=PEOPLE)
    result = write_result(tmp_path / "核對結果.xlsx", [result_line(A)])
    elsewhere = tmp_path / "別的資料夾"
    elsewhere.mkdir()
    unpasted = write_result(elsewhere / "核對結果.xlsx", [result_line(A)])
    other = write_result(tmp_path / "別的.xlsx", [result_line(A)], title="工作表1")
    (tmp_path / "壞.xlsx").write_text("不是 Excel", encoding="utf-8")
    missing = write_backup(tmp_path / "缺頁.xlsx", drop=[MAILBOX_SHEET])
    headers = write_backup(tmp_path / "表頭.xlsx", headers={MAILBOX_SHEET: ["名字", "Email"]})
    lacking = write_result(tmp_path / "缺欄.xlsx", [result_line(A)])
    book = openpyxl.load_workbook(lacking)
    book["回填後"].cell(FMT.import_format.header_row, FMT.import_format.columns.index("KO(%)") + 1, "不是欄名")
    book.save(lacking)
    cases = [  # 作業人員看到的整句（逐字）：讀的那邊只說問題，這裡接「沒有建立任何草稿」（#731）
        (result, tmp_path / "壞.xlsx", "讀不到備援檔：壞.xlsx（不是 Excel 檔或檔案已損壞）"),
        (result, missing, f"備援檔缺少分頁：{MAILBOX_SHEET}"),
        (result, headers, "備援檔「信箱」的表頭不對，整份不讀：B1 應為「信箱」，實際是「Email」"),
        (tmp_path / "沒有.xlsx", backup, "找不到核對結果檔 沒有.xlsx"),
        (other, backup, "別的.xlsx 的第一張工作表是「工作表1」不是「回填後」，不像核對結果檔"),
        (lacking, backup, "核對結果檔 缺欄.xlsx 讀不了：參考條件表「回填後」缺少必要欄：KO(%)"),
    ]
    for result_path, backup_path, what in cases:
        with pytest.raises(MailDraftError) as caught:
            run(A, root, out, result_path, backup_path)
        assert str(caught.value) == f"{what}，沒有建立任何草稿"
    with pytest.raises(MailDraftError, match=re.escape(f"讀不到交易明細檔 {TRADE_FILE}")) as caught:
        run(A, root, out, unpasted, backup)
    message = str(caught.value)
    assert str(tmp_path) not in message and message.endswith("，沒有建立任何草稿"), message
    assert list(out.iterdir()) == []


def test_loading_does_not_pull_in_psycopg() -> None:
    """備援的寄信草稿不連資料庫（ADR 0035）：import `backup_mail` 不會載入 psycopg。"""
    probe = "import sys, sp_workflow.backup_mail; print('psycopg' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)

    assert result.stdout.strip() == "False"


@pytest.mark.db
def test_database_and_backup_build_the_same_drafts(pg, tmp_path: Path, root: Path, out: Path) -> None:
    """同一組資料放進資料庫，與放進核對結果檔「回填後」（`check_source.condition_row` 排出的那一列）＋備援檔：
    兩邊建出的草稿（收件人、副本、主旨、附件、信件表的值、分公司、風險等級）與結果清單的狀態、原因相同。"""
    no_ki = {"KI(Freq)": "-", "KI(%)": "-"}
    trades = [
        trade(A, "Amy", "北區", 300000, fc2="Ben"),
        trade(A, "PB", "南區", 100000, number=None),
        trade(B, "Ben", "北區", 1),
        trade(C, "PB", "北區", 1),
    ]
    inventories = [
        inventory(A, [("北區", 300000), ("南區", 100000)]),
        inventory(B, [("北區", 1)], Product="Super Bull", **no_ki),
        inventory(C, [("北區", 1)]),
    ]
    prices = [price("AAA UW"), price("BBB UN", 50.0)]
    backup = backup_with(tmp_path / "備援檔.xlsx", trades=trades, people=PEOPLE, ratings=RATINGS)
    book, config, folder = read_backup(backup), load_import_config(PATHS), PriceFolder(prices_of(backup))
    seed_mailbox(pg)
    import_daily(write_daily(tmp_path / "每日更新.xlsx", trades, prices), pg)
    seed_products(pg, inventories)
    # A 有核對條件算的標的價格；B 還沒算出（價格表空白，兩邊都提醒寄出前補上）
    seed_observable(pg, A, [UnderlyingPrice(1, "AAA UW", *map(Decimal, ("100.5", "80.4", "65.325", "100.5")))])
    stored = read_many(pg, [A, B, C])
    ratings = RatingColumns(book.ratings, IssuerCodes.of(config.issuer_prefixes, FMT))
    rows = []
    for tdcc, found in stored.items():
        risk = risk_of(tdcc, found.columns, found.columns["trade_date"], folder, book.ratings, config)
        with pg.transaction():
            write_risk_level(pg, tdcc, risk)
        values = condition_row(found, FMT, ratings, risk)
        rows.append(
            {h: values.get(FMT.columns[h]) if h in FMT.columns else values.get(h) for h in FMT.import_format.columns}
        )
    result = write_result(tmp_path / "核對結果.xlsx", rows)
    for tdcc in (A, B, C):
        passed_folder(root, tdcc)
    text = f"{A} {B} {C} 029199990009"

    from_db = FakeDrafter()
    db_receipt = create_drafts(text, root, out, pg, drafter=from_db, now=NOW)
    (out / "備援").mkdir()
    backup_receipt, from_backup = run(text, root, out / "備援", result, backup)

    def outcome(receipt):
        return [
            (o.tdcc, o.status, o.to, o.cc, o.to_confirm, o.reason if o.status == DRAFTED else "")
            for o in receipt.outcomes
        ]

    def drafted(drafter):
        return [
            (
                d.tdcc,
                d.to,
                d.cc,
                d.subject,
                d.attachments,
                d.template_branches,
                d.risk_level,
                d.template_prices,
                template_values(d.tdcc, d.template_product, d.risk_level, d.template_prices),
            )
            for d in drafter.drafts
        ]

    assert outcome(db_receipt) == outcome(backup_receipt)
    assert [o.status for o in db_receipt.outcomes] == [DRAFTED, DRAFTED, "不需寄送", PENDING]
    assert drafted(from_db) == drafted(from_backup)
    assert [d.tdcc for d in from_db.drafts] == [A, B]
    assert {d.risk_level for d in from_db.drafts} <= {"RR1", "RR2", "RR3", "RR4", "RR5"}, "風險等級有算出來"
    assert [len(d.template_prices) for d in from_db.drafts] == [2, 2] and from_db.drafts[0].template_prices[0].initial
    assert "價格還沒算出" in db_receipt.outcomes[1].reason, "B 的價格表空白，兩邊都提醒（#620）"

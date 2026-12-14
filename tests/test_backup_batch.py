"""備援的批次資料夾（#718、ADR 0035）：`backup_batch` 擁有「1 準備」做好的那一批裡存了什麼、缺了怎麼說、怎麼變成
起單與交易明細紀錄；不用 Tk、只用 `tmp_path`。

- 存進批次資料夾的兩份是原樣的文字；內容沒變的不重寫；sha256 取自讀進來的內容。
- 資料夾身分：說明書 PDF 都在同一個有準備清單的資料夾。缺檔的訊息只有一句，只寫資料夾名稱與檔名。
- 三個分頁開始前的檢查（核對、回填通用、寄信草稿）：缺什麼依序說、代碼給核對頁；選對了回傳要用的檔。
- 起單建檔照起單資料匯入的規則排、交易明細可用的列與沒有時的三句原因。
- 守護：「貼上的檔在不在」與 `orders_from(` 在備援這幾個 module 只有 `backup_batch` 一處；不載入 Tk、psycopg。
資料全部虛構（tests/backup_synth.py、tests/order_synth.py）。
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backup_synth import ORDER_LINES, orders_text, trades_text, write_pasted
from db_synth import trade
from order_synth import CONFIG, A, B
from sp_workflow import backup_batch
from sp_workflow.backup_batch import (
    GENERIC_NEEDS,
    MAIL_NO_BACKUP,
    MAIL_NO_PRICES,
    MAIL_NO_RESULT,
    MISSING_BACKUP,
    MISSING_PRICES,
    NO_BATCH,
    ORDER_FILE,
    TRADE_FILE,
    NoTrades,
    NotReady,
    PreparedBatch,
    check_inputs,
    generic_inputs,
    mail_inputs,
    order_rows,
    read_pasted,
    usable_trades,
)
from sp_workflow.backup_paste import PasteError
from sp_workflow.order_terms import NOT_FOUND
from sp_workflow.preparation import LIST_NAME
from sp_workflow.returning import ReturnError
from test_generic_workbook import preparation_list

SRC = Path(__file__).resolve().parents[1] / "src" / "sp_workflow"
C = "029199990003"


def prepared(folder: Path) -> PreparedBatch:
    """有準備清單、存了兩份貼上內容的批次資料夾。"""
    write_pasted(folder)
    (folder / LIST_NAME).touch()
    return PreparedBatch(folder)


def not_ready(check) -> tuple[str, str]:
    with pytest.raises(NotReady) as caught:
        check()
    return caught.value.code, str(caught.value)


# ---------------------------------------------------------------- 存進批次資料夾


def test_saved_files_hold_the_paste_as_is_and_come_back(tmp_path: Path) -> None:
    trades, orders = trades_text(), orders_text().replace("\r\n", "\n")

    files = backup_batch.save(tmp_path, trades, orders)

    assert files == (tmp_path / TRADE_FILE, tmp_path / ORDER_FILE) == PreparedBatch(tmp_path).files
    assert files[0].read_bytes() == trades.encode("utf-8") and files[1].read_bytes() == orders.encode("utf-8")
    assert set(tmp_path.iterdir()) == set(files)  # 沒有留下暫存檔


def test_unchanged_content_is_not_rewritten(tmp_path: Path) -> None:
    trade_file, _ = write_pasted(tmp_path)
    before = trade_file.stat().st_mtime_ns
    os.utime(trade_file, ns=(before - 10**9, before - 10**9))

    write_pasted(tmp_path)

    assert trade_file.stat().st_mtime_ns == before - 10**9


def test_read_pasted_hashes_what_it_read_and_names_the_file(tmp_path: Path) -> None:
    trade_file, order_file = write_pasted(tmp_path)

    pasted = PreparedBatch(tmp_path).read()

    assert pasted.digests == tuple((p, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (trade_file, order_file))
    order_file.write_text("", encoding="utf-8")
    with pytest.raises(PasteError, match=re.escape(f"{ORDER_FILE}：還沒貼「起單建檔」")):
        read_pasted(trade_file, order_file)
    order_file.write_bytes("不是 UTF-8".encode("big5"))
    with pytest.raises(PasteError, match="不是備援視窗存的文字檔"):
        read_pasted(trade_file, order_file)


# ---------------------------------------------------------------- 準備好的批次


def test_the_batch_of_pdfs_is_one_folder_with_a_preparation_list(tmp_path: Path) -> None:
    batch, other = tmp_path / "待核對_1", tmp_path / "別的"
    batch.mkdir()
    other.mkdir()
    pdfs = [batch / f"{A}_TS.pdf", batch / f"{A}_IIS.pdf"]

    assert PreparedBatch.of_pdfs(pdfs) is None, "沒有準備清單"
    (batch / LIST_NAME).touch()
    (other / LIST_NAME).touch()
    assert PreparedBatch.of_pdfs(pdfs) == PreparedBatch(batch)
    assert PreparedBatch.of_pdfs([*pdfs, other / f"{B}_TS.pdf"]) is None, "不在同一個資料夾"
    assert PreparedBatch.of_pdfs([]) is None


@pytest.mark.parametrize("remove", [(TRADE_FILE,), (ORDER_FILE,), (TRADE_FILE, ORDER_FILE)])
def test_a_missing_saved_paste_is_one_message_naming_the_folder_and_both_files(
    tmp_path: Path, remove: tuple[str, ...]
) -> None:
    batch = prepared(tmp_path / "待核對_1")
    assert batch.missing() is None
    for name in remove:
        (batch.folder / name).unlink()

    message = batch.missing()

    assert message == (
        f"批次資料夾「待核對_1」裡沒有準備時存的交易明細、起單建檔（{TRADE_FILE}、{ORDER_FILE}）；"
        "請改用「1 準備」存了這兩份的批次資料夾，或在「1 準備」貼上交易明細與起單建檔後重新準備。"
    )
    assert str(tmp_path) not in message


def test_the_batch_tdccs_come_from_the_preparation_list(tmp_path: Path) -> None:
    batch = PreparedBatch(preparation_list(tmp_path / "待核對_1", [A, B], [C]))

    assert batch.tdccs() == [A, B, C]
    with pytest.raises(ReturnError, match="找不到準備清單"):
        PreparedBatch(tmp_path / "沒有").tdccs()


# ---------------------------------------------------------------- 三個分頁開始前的檢查


def test_the_check_needs_the_backup_the_price_folder_a_batch_and_its_saved_pastes(tmp_path: Path) -> None:
    """依序說缺什麼：備援檔 → 價格檔資料夾 → 批次資料夾 → 存下來的兩份（前面的缺了，後面的缺不缺都先說前面的）。"""
    book, prices = tmp_path / "備援檔.xlsx", tmp_path / "價格檔"
    batch = prepared(tmp_path / "待核對_1")
    pdfs = [batch.folder / f"{A}_TS.pdf", batch.folder / f"{A}_IIS.pdf"]
    outside = [tmp_path / f"{A}_TS.pdf"]  # 不在批次資料夾

    assert not_ready(lambda: check_inputs(pdfs, None, None)) == ("backup_missing", MISSING_BACKUP)
    assert not_ready(lambda: check_inputs(outside, None, None)) == ("backup_missing", MISSING_BACKUP)
    assert not_ready(lambda: check_inputs(outside, None, prices)) == ("backup_missing", MISSING_BACKUP)
    assert not_ready(lambda: check_inputs(pdfs, book, None)) == ("prices_missing", MISSING_PRICES)
    assert not_ready(lambda: check_inputs(outside, book, None)) == ("prices_missing", MISSING_PRICES)
    assert not_ready(lambda: check_inputs([tmp_path / f"{A}_TS.pdf"], book, prices)) == ("batch_missing", NO_BATCH)
    assert check_inputs(pdfs, book, prices) == (book, prices, batch)
    (batch.folder / ORDER_FILE).unlink()
    assert not_ready(lambda: check_inputs(pdfs, book, prices)) == ("paste_missing", batch.missing())
    assert not_ready(lambda: check_inputs(pdfs, book, None)) == ("prices_missing", MISSING_PRICES)


def test_the_generic_backfill_needs_a_batch_folder_with_saved_pastes_and_a_result_file(tmp_path: Path) -> None:
    batch = prepared(tmp_path / "待核對_1")
    result = batch.folder / "核對結果.xlsx"

    nowhere = str(tmp_path / "沒有存檔的資料夾")  # 沒選核對結果檔時先說要選，不看資料夾裡有沒有檔
    for batch_text, result_text in (("", str(result)), (str(batch.folder), " "), ("", ""), (nowhere, "")):
        assert not_ready(lambda b=batch_text, r=result_text: generic_inputs(b, r))[1] == GENERIC_NEEDS
    assert generic_inputs(f" {batch.folder} ", f"{result}\n") == (batch, result)
    (batch.folder / TRADE_FILE).unlink()
    assert not_ready(lambda: generic_inputs(str(batch.folder), str(result))) == ("paste_missing", batch.missing())


def test_mail_drafts_read_the_saved_pastes_next_to_the_result_file(tmp_path: Path) -> None:
    """核對結果檔所在的資料夾就是批次資料夾（準備時存的兩份，#683、#704）；照舊不另外看準備清單。
    依序說缺什麼：核對結果檔 → 備援檔 → 價格檔資料夾 → 存下來的兩份（同 #718 以前的寄信草稿頁）。"""
    book, prices = tmp_path / "備援檔.xlsx", tmp_path / "價格檔"
    folder = tmp_path / "待核對_1"
    write_pasted(folder)
    result = folder / "核對結果.xlsx"
    elsewhere = tmp_path / "別的" / "核對結果.xlsx"  # 那個資料夾沒有存下來的兩份

    assert not_ready(lambda: mail_inputs("", None, None))[1] == MAIL_NO_RESULT, "什麼都沒選：先說核對結果檔"
    assert not_ready(lambda: mail_inputs(" ", book, prices))[1] == MAIL_NO_RESULT
    assert not_ready(lambda: mail_inputs(str(result), None, None))[1] == MAIL_NO_BACKUP, "只選了核對結果檔"
    assert not_ready(lambda: mail_inputs(str(elsewhere), None, None))[1] == MAIL_NO_BACKUP
    assert not_ready(lambda: mail_inputs(str(result), None, prices))[1] == MAIL_NO_BACKUP
    assert not_ready(lambda: mail_inputs(str(result), book, None))[1] == MAIL_NO_PRICES
    assert not_ready(lambda: mail_inputs(str(elsewhere), book, None))[1] == MAIL_NO_PRICES, "價格檔在存下來的檔之前"
    assert mail_inputs(f"{result} ", book, prices) == (result, book, prices, PreparedBatch(folder))
    assert not_ready(lambda: mail_inputs(str(elsewhere), book, prices)) == (
        "paste_missing",
        PreparedBatch(elsewhere.parent).missing(),
    )


# ---------------------------------------------------------------- 轉成起單與交易明細紀錄


def test_order_rows_follow_the_tdccs_once_each_or_every_pasted_product(tmp_path: Path) -> None:
    pasted = read_pasted(*write_pasted(tmp_path))

    rows = order_rows(pasted.orders, pasted.order_file, CONFIG, [B, C, B])

    assert [(row.tdcc, row.status is NOT_FOUND) for row in rows] == [(B, False), (C, True)]
    assert all(row.source == pasted.order_file for row in rows)
    assert [row.tdcc for row in pasted.order_rows(CONFIG)] == [line["TDCC"] for line in ORDER_LINES]


def test_usable_trades_skip_cancelled_rows_and_say_why_there_are_none(tmp_path: Path) -> None:
    d, e = "029199990004", "029199990005"
    trades = [
        trade(A, "Amy", "北區", 1),
        trade(A, "Amy", "北區", 2, number=2) | {"備註": "Cancel"},
        trade(B, "Bob", "南區", 3) | {"備註": "Cancel"},
        trade(d, "Dan", "北區", None),  # 金額是必填
    ]
    daily = read_pasted(*write_pasted(tmp_path, trades=trades)).daily

    [row] = usable_trades(A, daily)
    assert row["amount"] == 1 and row["fc_name"] == "Amy", "取消的列不算"
    assert usable_trades(B, daily) == NoTrades("貼上的「交易明細」這檔的列都已取消", blocked=False)
    assert usable_trades(e, daily) == NoTrades("貼上的「交易明細」沒有這檔", blocked=False)
    blocked = usable_trades(d, daily)
    assert isinstance(blocked, NoTrades) and blocked.blocked
    assert blocked.why.startswith("貼上的「交易明細」這檔有問題：") and "金額" in blocked.why


# ---------------------------------------------------------------- 守護


def _calls(pattern: str) -> dict[str, int]:
    """`src/sp_workflow` 裡備援的 module 各有幾處符合 `pattern`。"""
    found = {}
    for path in sorted(SRC.glob("backup_*.py")):
        count = len(re.findall(pattern, path.read_text(encoding="utf-8")))
        if count:
            found[path.name] = count
    return found


def test_the_saved_paste_names_and_order_rules_live_only_in_backup_batch() -> None:
    """「貼上的檔在不在」與它的訊息、起單建檔轉成起單紀錄（`orders_from(`）在備援這幾個 module 只有一處（#718）。"""
    assert _calls(r"\borders_from\(") == {"backup_batch.py": 1}
    assert set(_calls(r"\b(?:TRADE_FILE|ORDER_FILE)\b")) == {"backup_batch.py"}
    assert _calls(r"沒有準備時存的|沒有存下來的") == {"backup_batch.py": 1}
    workflow = {path.name for path in SRC.rglob("*.py") if "_貼上.txt" in path.read_text(encoding="utf-8")}
    assert workflow == {"backup_batch.py"}, "檔名只在 backup_batch"


def test_loading_does_not_pull_in_tk_or_psycopg() -> None:
    probe = "import sys, sp_workflow.backup_batch; print(sorted({'tkinter', 'psycopg'} & set(sys.modules)))"
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"

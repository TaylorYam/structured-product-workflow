"""備援核對視窗（#615、#617、ADR 0035）：不連資料庫的入口，只有準備、核對、放回、寄信草稿。

- 沒有 PostgreSQL、`.env` 沒有密碼也不問：選備援檔 → 準備 → 預覽 → 核對 → 存檔 → 放回 → 寄信草稿
  （`ImmediateBackground`；草稿用假的建立器，不碰 Outlook）。
- 沒選備援檔或價格檔資料夾（#682）不能載入預覽；換備援檔或價格檔資料夾時預覽與結果失效；讀不了或格式不對時
  顯示備援檔讀取的訊息。
- 交易明細、起單建檔在準備頁兩個固定表頭的表格貼上（#683、#704）：只貼資料列；Ctrl+V 先讀剪貼簿裡 Excel 的完整值，
  沒有時讀純文字並提示可能四捨五入（剪貼簿換成假的）；UF 照 Excel 顯示成百分比；貼錯時跳訊息、什麼都不貼；
  只能貼上、刪除選的列、清空。TDCC 由兩份交叉比對（取消的、起單建檔沒有的不準備、列出原因），開始準備時兩份補上
  表頭存進批次資料夾；核對、寄信草稿讀那兩份，PDF 不在批次資料夾或資料夾裡沒有那兩份時不載入。
- 各頁開始前的檢查（選了哪些檔、批次資料夾裡有沒有存下來的兩份）由 `backup_batch` 判斷、給訊息，組合測在
  tests/test_backup_batch.py；這裡只看分頁顯示它給的訊息（#718）。
- 風險等級待算的原因寫在核對頁的狀態列（備援核對沒有進度、人工維護畫面）。
- 選過的備援檔記在 `--install-root` 底下的 `.local/`。
- 根目錄、備援檔、價格檔資料夾、輸出位置、結果清單位置選好就記住，下次開視窗帶入；找不到的那欄留空並提示重選（#633）。
  第一次開時根目錄、備援檔、價格檔資料夾帶入寫死的預設路徑，預設不寫進紀錄（#706）。
- 視窗矮時準備頁可以捲，捲得到結果表（#706）。
- 核對存檔後，寄信草稿頁的核對結果檔帶入剛存的那份；剛開視窗時不帶舊檔（#633）。
資料全部虛構（tests/checker/barc_synth.py、tests/backup_synth.py、tests/price_synth.py）。
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import tkinter as tk
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import pytest

import fcn_checker.panel
import test_backup_generic_workbook as generic_case
from backup_synth import grid_orders_text, grid_trades_text, trade_rows, write_backup, xml_spreadsheet
from fcn_checker.batch import Category
from fcn_checker.condition_source import BACKUP_STEM
from fcn_checker.panel import CheckTab
from generic_workbook_synth import Sheet, build, row
from order_synth import A as ORDER_A
from order_synth import B as ORDER_B
from sp_workflow import app, backup_app, backup_batch, backup_paste, database, mail_drafts
from sp_workflow.after_write import AfterWrite
from sp_workflow.backup_app import (
    BACKUP_KEY,
    BACKUP_TITLE,
    PRICES_KEY,
    ROUNDED,
    BackupWindow,
    backup_memory,
    build_backup_window,
    stale_remembered,
)
from sp_workflow.backup_batch import (
    MISSING_BACKUP,
    MISSING_PRICES,
    NO_BATCH,
    ORDER_FILE,
    TRADE_FILE,
    NotReady,
    PreparedBatch,
    generic_inputs,
    mail_inputs,
)
from sp_workflow.backup_book import MAILBOX_SHEET
from sp_workflow.backup_source import NO_WRITE_BACK
from sp_workflow.file_tools import sha256_file
from sp_workflow.local_settings import FILE_NAME
from sp_workflow.preparation import LIST_NAME, PENDING_SUFFIX
from sp_workflow.returning import RETURNED, ReturnOutcome, ReturnReceipt
from sp_workflow.step_records import Recorded
from sp_workflow.tabs import base as tabs_base
from sp_workflow.tabs import returning as tabs_returning
from sp_workflow.tabs.base import set_if_chosen
from test_backup_source import OTHER, THIRD, backup_of, order_line, pdfs_of, prices_of, spec, trade_line
from test_generic_backfill import read_back as read_format
from test_generic_backfill import sheet_row as format_row
from test_generic_backfill import write_sheet as write_format
from test_generic_workbook import table as generic_table
from window_synth import texts

BUILT_IN_PATHS = dict(backup_app.DEFAULT_PATHS)  # 寫死的預設（#706）；測試期間 `no_default_paths` 換成空的


@pytest.fixture(autouse=True)
def no_default_paths(monkeypatch):
    """寫死的預設路徑（#706）在公槽上；開發機有 G: 時不能讓它影響測試，只有專門的測試換成假的預設。"""
    monkeypatch.setattr(backup_app, "DEFAULT_PATHS", {})


@pytest.fixture
def no_database(monkeypatch):
    """備援視窗不能連資料庫、不能問密碼、不能跳錯誤視窗；跳出的詢問記下來。"""

    def refuse(*args, **kwargs):
        raise AssertionError("備援視窗不能連資料庫")

    def no_prompt(*args, **kwargs):
        raise AssertionError("備援視窗不能問資料庫密碼")

    def no_error(*args, **kwargs):
        raise AssertionError(f"不應跳出錯誤視窗：{args}")

    monkeypatch.setattr(database, "connect", refuse)
    monkeypatch.setattr(tabs_base, "settings_from_env", refuse)  # 連 .env 都不讀
    monkeypatch.setattr(simpledialog, "askstring", no_prompt)
    monkeypatch.setattr(messagebox, "showerror", no_error)


def open_window(master, install: Path, immediate) -> BackupWindow:
    args = app.parse_args(["--install-root", str(install)])
    return build_backup_window(master, args, background=immediate)


def ready(window: BackupWindow, book: Path) -> None:
    """選好備援檔與它旁邊的合成價格檔資料夾；備援檔的資料夾當成準備好的批次資料夾（`as_batch`）。"""
    assert window.use_backup(book)
    assert window.use_prices(prices_of(book))
    as_batch(book.parent)


def as_batch(folder: Path) -> None:
    """`folder`（`backup_of` 存了交易明細、起單建檔，合成說明書也寫在那裡）放一份準備清單，當成準備好的批次資料夾。"""
    (folder / LIST_NAME).touch()


def paste_lines(window: BackupWindow, trades, order_lines) -> None:
    """在準備頁兩個表格貼上資料列（從 Excel 複製出來的純文字；不含表頭）。"""
    prepare = window.prepare
    assert prepare.trades.add(grid_trades_text(trades)) and prepare.orders.add(grid_orders_text(order_lines))


NOTHING_CHOSEN = (
    "備援檔：還沒選（在視窗最上方選）；價格檔資料夾：還沒選（在視窗最上方選）；"
    "交易明細、起單建檔：讀批次資料夾裡準備時存的"
)


def product_folder(root: Path, s) -> Path:
    """商品資料夾：上手檔名的說明書與投資人須知（準備時改成標準檔名）。"""
    folder = root / "虛構上手" / s.product_code
    folder.mkdir(parents=True)
    built = pdfs_of(folder, s)
    for pdf in built:
        pdf.rename(folder / f"上手_{pdf.name}")
    return folder


def test_backup_window_runs_every_step_without_a_database(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    install = tmp_path / "安裝"
    install.mkdir()
    (install / ".env").write_text("PGDATABASE=spw_fake\nPGUSER=operator1\n", encoding="utf-8")  # 沒有密碼也不問
    s = spec()
    root = tmp_path / "商品"
    folder = product_folder(root, s)
    book = backup_of(tmp_path, s)
    window = open_window(master, install, immediate)
    window.root_folder.var.set(str(root))
    (tmp_path / "批次").mkdir()
    window.prepare.out_var.set(str(tmp_path / "批次"))
    paste_lines(window, [trade_line(s.product_code)], [order_line(s)])

    window.prepare.start()  # 1 準備：TDCC 由交易明細和起單建檔交叉比對（#704）

    [batch] = (tmp_path / "批次").iterdir()
    assert (batch / LIST_NAME).is_file(), window.prepare.status_var.get()
    saved = [batch / TRADE_FILE, batch / ORDER_FILE]
    pasted = [window.prepare.trades.get(), window.prepare.orders.get()]
    assert [p.read_bytes().decode("utf-8") for p in saved] == pasted, "開始準備時兩份補上表頭存進批次資料夾"
    assert pasted[0].startswith("編號\t交易日期\t") and pasted[1].startswith("No.\tTDCC\t")
    check = window.check
    prepared = [window.prepare.table.item(i, "values") for i in window.prepare.table.get_children()]
    names = [p.name for p in window.session.term_sheets]
    assert names == [f"{s.product_code}_TS.pdf", f"{s.product_code}_IIS.pdf"], prepared
    assert "交易明細、起單建檔已存在批次資料夾），在視窗最上方選好備援檔、價格檔資料夾後，按" in check.hint.text.get()

    check.load()  # 2 核對：還沒選備援檔

    assert check.shown is None and check.status.get() == MISSING_BACKUP

    assert window.use_backup(book)
    check.load()  # 還沒選價格檔資料夾（#682）

    assert check.shown is None and check.status.get() == MISSING_PRICES

    assert window.use_prices(prices_of(book))
    check.load()  # 交易明細、起單建檔讀批次資料夾裡準備時存的那兩份

    assert check.shown is not None, check.status.get()
    check.start_check()
    assert window.session.outcome is not None and check.has_result, check.status.get()
    assert {i.category for i in window.session.outcome.batch.items} == {Category.PASSED}, check.status.get()
    check.save()  # 直接存進批次資料夾

    [result] = batch.glob(f"{BACKUP_STEM}_核對結果_*.xlsx")
    assert NO_WRITE_BACK in check.status.get()
    [record] = (install / "runtime" / "核對紀錄").rglob("*.json")
    pasted = json.loads(record.read_text(encoding="utf-8"))["metadata"]["inputs"]["reference_sheet"]["pasted_files"]
    assert [(p["file"], p["sha256"]) for p in pasted] == [(f.name, sha256_file(f)) for f in saved]
    assert window.returning.result_var.get() == str(result)
    assert window.returning.batch_var.get() == str(batch)
    assert window.returning.hint.text.get().startswith("已帶入「2 核對」剛存的核對結果檔")
    assert window.mail.result_var.get() == str(result), "寄信草稿頁也帶入剛存的核對結果檔（#633）"

    window.returning.start()  # 3 放回

    assert (folder / f"{s.product_code}_TS.pdf").is_file(), window.returning.status_var.get()
    assert (folder / f"{s.product_code}_IIS.pdf").is_file()
    assert "已把通過的 TDCC 1 筆帶到「4 寄信草稿」" in window.returning.status_var.get()
    assert any((install / "runtime" / "核對紀錄").rglob("*.json")), "核對紀錄寫在安裝資料夾底下"
    mail = window.mail
    assert mail.tdcc_text.get("1.0", tk.END).split() == [s.product_code]
    assert mail.result_var.get() == str(result), "放回用的核對結果檔一起帶入"
    assert mail.hint.text.get().startswith("已帶入「3 放回」通過的 TDCC 1 筆")
    drafts = []
    monkeypatch.setattr(mail_drafts, "OutlookDrafter", lambda: drafts.append)
    (tmp_path / "清單").mkdir()
    mail.out_var.set(str(tmp_path / "清單"))
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda title, question, **k: asked.append(question) or True)

    mail.start()  # 4 寄信草稿

    [question] = asked  # 同正式視窗：建草稿前先確認用的是哪兩份檔
    assert f"備援檔：{book.name}" in question and f"核對結果檔：{result.name}" in question
    assert f"交易明細、起單建檔：{batch.name} 裡存下來的那兩份" in question
    assert str(tmp_path) not in question, "只寫檔名"
    [listed] = (tmp_path / "清單").glob("寄信草稿清單_*.xlsx")
    assert [d.tdcc for d in drafts] == [s.product_code], mail.status_var.get()
    assert drafts[0].to == ("amy@example.com",) and drafts[0].cc == ("bob@example.com",), "收件人、副本讀備援檔信箱"
    assert drafts[0].attachments == (folder / f"{s.product_code}_TS.pdf", folder / f"{s.product_code}_IIS.pdf")
    assert f"備援檔：{book.name}；核對結果檔：{result.name}。" in mail.status_var.get()


def test_backup_window_has_only_four_steps_and_says_it_writes_no_database(
    master, tmp_path, immediate, no_database
) -> None:
    window = open_window(master, tmp_path, immediate)

    assert master.title() == BACKUP_TITLE
    assert BACKUP_TITLE in texts(master, ttk.Label)
    assert [window.notebook.tab(t, "text") for t in window.notebook.tabs()] == [
        "1 準備",
        "2 核對",
        "3 放回",
        "4 寄信草稿",
    ]
    assert str(master.cget("menu")) == "", "沒有「維護」「分析」選單"
    assert texts(window.check, ttk.Radiobutton) == [], "核對頁不出現「資料庫」選項"
    assert window.session.use_database, "條件來源固定是工作階段的來源（備援檔）"
    assert window.source_text.get() == NOTHING_CHOSEN
    assert window.returning.generic_button.winfo_manager() == "pack", "回填通用讀核對結果檔，不連資料庫（#690）"
    assert "尚未選擇：信箱、評等讀這份備援檔" in texts(master, ttk.Label)
    assert "尚未選擇：股價讀這個資料夾的每日價格檔" in texts(master, ttk.Label)
    assert "價格檔資料夾" in texts(master, ttk.Label), "頁首有價格檔資料夾那一列（#682）"


def test_chosen_backup_is_remembered_under_the_install_root(master, tk_root, tmp_path, immediate, no_database) -> None:
    book = write_backup(tmp_path / "備援檔.xlsx")
    window = open_window(master, tmp_path, immediate)
    window.use_backup(book)
    window.close()
    reopened = tk.Toplevel(tk_root)
    reopened.withdraw()

    try:
        again = open_window(reopened, tmp_path, immediate)

        assert again.choice.path == book and again.backup_var.get() == str(book)
        assert again.source_text.get().startswith(f"備援檔：{book.name}；價格檔資料夾：還沒選（在視窗最上方選）；")
        assert BACKUP_KEY in json.loads((tmp_path / ".local" / FILE_NAME).read_text(encoding="utf-8"))
    finally:
        reopened.destroy()


def test_changing_the_backup_clears_the_preview_and_results(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    s = spec()
    book = backup_of(tmp_path, s)
    other = shutil.copy(book, tmp_path / "另一份備援檔.xlsx")
    window = open_window(master, tmp_path, immediate)
    ready(window, book)
    window.check._select_pdfs(pdfs_of(tmp_path, s))
    window.check.load()
    window.check.start_check()
    assert window.session.has_unsaved_result
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)

    assert not window.use_backup(Path(other)), "沒存檔的結果，作業人員不同意就不換"
    assert window.choice.path == book and window.session.outcome is not None and len(asked) == 1

    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    assert window.use_backup(Path(other))

    assert window.session.preview is None and window.session.outcome is None
    assert window.check.shown is None and not window.check.has_result
    assert window.check.status.get() == "來源已更新，請重新載入預覽。"
    window.check.load()
    assert window.check.shown is not None


def test_a_busy_check_tab_keeps_its_backup(master, tmp_path, immediate, no_database, monkeypatch) -> None:
    window = open_window(master, tmp_path, immediate)
    shown = []
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: shown.append(a))
    chosen = []
    monkeypatch.setattr(backup_app.filedialog, "askopenfilename", lambda **k: chosen.append(k) or "")
    window.check.pending = object()  # 正在讀預覽

    window.choose_backup()

    assert shown and chosen == [] and window.choice.path is None


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        (lambda path: path.write_text("不是 Excel", encoding="utf-8"), "從備援檔讀核對條件失敗"),
        (lambda path: write_backup(path, drop=[MAILBOX_SHEET]), MAILBOX_SHEET),
    ],
)
def test_unreadable_backup_shows_the_reading_message(master, tmp_path, immediate, no_database, broken, message) -> None:
    s = spec()
    backup_of(tmp_path, s)
    path = tmp_path / "壞掉的備援檔.xlsx"
    broken(path)
    window = open_window(master, tmp_path, immediate)
    window.use_backup(path)
    window.use_prices(tmp_path)
    as_batch(tmp_path)
    window.check._select_pdfs(pdfs_of(tmp_path, s))

    window.check.load()

    status = window.check.status.get()
    assert window.check.shown is None
    assert status.startswith("從備援檔讀核對條件失敗：") and message in status, status


def test_pending_risk_level_reasons_show_on_the_check_tab(master, tmp_path, immediate, no_database) -> None:
    """評等分頁沒有這家發行機構：風險等級待算，RR 轉人工覆核；原因寫在預覽與核對後的狀態列。"""
    s = spec()
    book = backup_of(tmp_path, s, ratings=[])
    window = open_window(master, tmp_path, immediate)
    ready(window, book)
    window.check._select_pdfs(pdfs_of(tmp_path, s))

    window.check.load()

    preview_status = window.check.status.get()
    assert f"{s.product_code} 風險等級待算（RR 轉人工覆核）：" in preview_status, preview_status
    assert "評等" in preview_status.split("風險等級待算", 1)[1]

    window.check.start_check()

    assert f"{s.product_code} 風險等級待算" in window.check.status.get()


def test_pending_risk_level_reasons_stay_after_release_and_saving(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """人工放行、取消放行與存檔後，狀態列換成新的一句，待算的原因照樣接在後面（#615 審查）。"""
    s = spec()
    window = open_window(master, tmp_path, immediate)
    ready(window, backup_of(tmp_path, s, ratings=[]))
    check = window.check
    check._select_pdfs(pdfs_of(tmp_path, s))
    check.load()
    check.start_check()
    note = f"{s.product_code} 風險等級待算（RR 轉人工覆核）："
    releasable = tuple(i for i in window.session.outcome.batch.items if not window.session.release_problem(i))
    assert releasable and all(i.category != Category.PASSED for i in releasable), "RR 待算轉人工覆核、可以放行"
    monkeypatch.setattr(fcn_checker.panel.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(fcn_checker.panel.ConfirmDialog, "ask", classmethod(lambda cls, *a, **k: True))

    check.toggle_release(releasable)

    assert all(i.released for i in releasable) and note in check.status.get(), check.status.get()

    check.toggle_release(releasable)  # 取消放行

    assert not any(i.released for i in releasable) and note in check.status.get(), check.status.get()

    check.save()  # 直接存進批次資料夾

    status = check.status.get()
    assert list(tmp_path.glob(f"{BACKUP_STEM}_核對結果_*.xlsx")) and NO_WRITE_BACK in status and note in status, status


def test_return_puts_back_a_failed_product_as_pending_with_its_error_file(
    master, tmp_path, immediate, no_database
) -> None:
    """同一批一檔通過、一檔沒通過（起單建檔缺必填欄，不核對）：通過的用標準檔名放回，沒通過的加「_待確認」並寫錯訊檔。"""
    good, failed = spec(), spec(product_code=OTHER)
    root = tmp_path / "商品"
    good_folder, failed_folder = product_folder(root, good), product_folder(root, failed)
    book = backup_of(tmp_path, good, failed)
    window = open_window(master, tmp_path / "安裝", immediate)
    window.root_folder.var.set(str(root))
    (tmp_path / "批次").mkdir()
    window.prepare.out_var.set(str(tmp_path / "批次"))
    trades = [trade_line(good.product_code), trade_line(OTHER)]
    paste_lines(window, trades, [order_line(good), order_line(failed, **{"Strike (%)": None})])
    window.prepare.start()
    assert window.use_backup(book) and window.use_prices(prices_of(book))
    window.check.load()
    window.check.start_check()
    window.check.save()
    assert window.returning.result_var.get(), window.check.status.get()

    window.returning.start()

    status = window.returning.status_var.get()
    assert (good_folder / f"{good.product_code}_TS.pdf").is_file(), status
    assert (failed_folder / f"{OTHER}_TS{PENDING_SUFFIX}.pdf").is_file(), status
    assert not (failed_folder / f"{OTHER}_TS.pdf").exists()
    assert list(failed_folder.glob(f"{OTHER}_錯誤訊息_*.xlsx")), "錯訊檔同正式視窗"
    assert "1 個含「_待確認」檔" in status and "已把通過的 TDCC 1 筆帶到「4 寄信草稿」" in status, status
    rows = [window.returning.table.item(i, "values") for i in window.returning.table.get_children()]
    assert {r[0] for r in rows} == {good.product_code, OTHER}


def test_choosing_a_backup_through_the_file_dialog(master, tmp_path, immediate, no_database, monkeypatch) -> None:
    """按備援檔旁的「選擇…」：選好的檔寫進頁首、核對頁的條件來源與 .local/；下次從同一個資料夾開始選。"""
    (tmp_path / "備援").mkdir()
    book = write_backup(tmp_path / "備援" / "備援檔.xlsx")
    window = open_window(master, tmp_path, immediate)
    asked = []

    def choose(**kwargs):
        asked.append(kwargs)
        return str(book)

    monkeypatch.setattr(backup_app.filedialog, "askopenfilename", choose)

    window.backup_button.invoke()

    assert window.choice.path == book and window.backup_var.get() == str(book)
    assert window.source_text.get().startswith(f"備援檔：{book.name}；")
    assert json.loads((tmp_path / ".local" / FILE_NAME).read_text(encoding="utf-8"))[BACKUP_KEY] == str(book)
    assert asked[0]["initialdir"] is None and asked[0]["title"] == "選擇備援檔（信箱、評等）"

    window.backup_button.invoke()

    assert asked[1]["initialdir"] == str(book.parent)


def test_choosing_a_price_folder_through_the_folder_dialog(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """按價格檔資料夾旁的「選擇…」（#682）：只選資料夾、不選檔；寫進頁首、條件來源與 .local/，下次從同一個資料夾開始選。"""
    folder = tmp_path / "價格檔"
    folder.mkdir()
    window = open_window(master, tmp_path, immediate)
    asked = []

    def choose(**kwargs):
        asked.append(kwargs)
        return str(folder)

    monkeypatch.setattr(backup_app.filedialog, "askdirectory", choose)

    window.prices_button.invoke()

    assert window.choice.prices == folder and window.prices_var.get() == str(folder)
    assert f"；價格檔資料夾：{folder.name}；" in window.source_text.get()
    assert json.loads((tmp_path / ".local" / FILE_NAME).read_text(encoding="utf-8"))[PRICES_KEY] == str(folder)
    assert asked[0]["initialdir"] is None and "價格檔資料夾" in asked[0]["title"]

    window.prices_button.invoke()

    assert asked[1]["initialdir"] == str(folder)


def test_changing_the_price_folder_clears_the_preview(master, tmp_path, immediate, no_database, monkeypatch) -> None:
    s = spec()
    book = backup_of(tmp_path, s)
    other = shutil.copytree(prices_of(book), tmp_path / "另一個價格檔資料夾")
    window = open_window(master, tmp_path, immediate)
    ready(window, book)
    window.check._select_pdfs(pdfs_of(tmp_path, s))
    window.check.load()
    assert window.check.shown is not None

    assert window.use_prices(Path(other))

    assert window.session.preview is None and window.check.shown is None
    assert window.check.status.get() == "來源已更新，請重新載入預覽。"


def test_a_busy_check_tab_keeps_its_price_folder(master, tmp_path, immediate, no_database, monkeypatch) -> None:
    window = open_window(master, tmp_path, immediate)
    shown = []
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: shown.append(a))
    chosen = []
    monkeypatch.setattr(backup_app.filedialog, "askdirectory", lambda **k: chosen.append(k) or "")
    window.check.pending = object()  # 正在讀預覽

    window.choose_prices()

    assert shown and chosen == [] and window.choice.prices is None


def test_the_regular_check_tab_still_offers_both_sources(master, tmp_path) -> None:
    """正式視窗不變：核對頁照舊有「資料庫」與「Excel」兩個選項。"""
    window = app.build_window(master, app.parse_args(["--install-root", str(tmp_path)]))

    assert isinstance(window.check, CheckTab) and window.check.fixed_source is None
    assert texts(window.check, ttk.Radiobutton)[:2] == ["資料庫（依 PDF 的 TDCC）", "Excel 參考條件表"]


def test_mail_drafts_show_the_message_from_the_inputs_check(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """寄信草稿頁開始前的檢查在 `backup_batch.mail_inputs`（組合測在 test_backup_batch）：分頁跳出它給的訊息、不開始；
    都選好時先問一次用哪些檔，按「否」不建草稿。正式視窗的寄信草稿頁不變（說明寫資料庫）。"""
    window = open_window(master, tmp_path, immediate)
    mail = window.mail
    (tmp_path / "商品").mkdir()
    window.root_folder.var.set(str(tmp_path / "商品"))
    mail.out_var.set(str(tmp_path))
    mail._set_tdccs(spec().product_code)
    shown = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: shown.append(message))
    mail.result_var.set(str(tmp_path / "核對結果.xlsx"))
    window.choice.choose(tmp_path / "備援檔.xlsx")
    window.choice.choose_prices(tmp_path)

    mail.start()  # 核對結果檔那個資料夾沒有存下來的交易明細、起單建檔（#683）

    with pytest.raises(NotReady) as expected:
        mail_inputs(mail.result_var.get(), window.choice.path, window.choice.prices)
    assert shown == [str(expected.value)]
    assert not mail.working and mail.kpis.winfo_manager() == ""
    backup_batch.save(tmp_path, "存下來的", "兩份")
    asked: list[str] = []
    monkeypatch.setattr(messagebox, "askyesno", lambda title, text, **kw: asked.append(text) or False)
    mail.start()  # 確認時按「否」：不建草稿

    assert shown[1:] == [] and mail.status_var.get() == "已取消，沒有建立任何草稿。"
    assert f"交易明細、起單建檔：{tmp_path.name} 裡存下來的那兩份" in asked[0]
    assert not mail.working and not any(tmp_path.glob("寄信草稿清單_*.xlsx"))
    assert any("存下來的交易明細的承作 FC" in t for t in texts(mail.frame, ttk.Label)), "說明寫存下來的檔，不寫資料庫"


def test_mail_drafts_get_the_result_file_the_return_started_with(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """放回途中改了放回頁的核對結果檔欄位：寄信草稿頁拿的是放回開始時用的那一份（放回真正讀的）。"""
    window = open_window(master, tmp_path, immediate)
    used, tdcc = tmp_path / "用的.xlsx", spec().product_code

    def fake_return(settings, batch, result):
        assert result == used
        window.returning.result_var.set(str(tmp_path / "別的.xlsx"))  # 放回途中被改
        outcome = ReturnOutcome(tdcc, RETURNED, RETURNED)
        return AfterWrite(ReturnReceipt(tmp_path / "放回清單.xlsx", (outcome,)), recorded=Recorded(skipped=True))

    monkeypatch.setattr(tabs_returning, "run_return", fake_return)
    window.returning.batch_var.set(str(tmp_path))
    window.returning.result_var.set(str(used))

    window.returning.start()

    assert window.mail.tdcc_text.get("1.0", tk.END).split() == [tdcc]
    assert window.mail.result_var.get() == str(used)


# ---------- 放回頁的回填通用（#690） ----------


def generic_page(window: BackupWindow, tmp_path: Path):
    """放回頁選好批次資料夾（準備清單、存下來的貼上內容）與核對結果檔，回傳 (放回頁, 批次資料夾, 核對結果檔)。"""
    batch, result = generic_case.batch_folder(tmp_path), generic_case.result_file(tmp_path)
    window.returning.batch_var.set(str(batch))
    window.returning.result_var.set(str(result))
    return window.returning, batch, result


def test_generic_backfill_writes_the_generic_workbook_back_without_a_database(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    window = open_window(master, tmp_path, immediate)
    page, batch, result = generic_page(window, tmp_path)
    workbook = build(
        tmp_path / "ELN通用.xlsm",
        {generic_case.OCT: Sheet([row(ORDER_A, generic_case.EARLIER), row(ORDER_A, generic_case.DAY)])},
    )
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(workbook))
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: pytest.fail("直接寫回原檔，不問另存位置"))
    asked: list[str] = []
    monkeypatch.setattr(messagebox, "askokcancel", lambda title, text, **kw: asked.append(text) or True)

    page.start_generic()

    [question] = asked
    assert "會直接寫回這份檔：ELN通用.xlsm" in question and "請先確認沒有人開著這份檔" in question
    assert f"批次資料夾「{batch.name}」" in question and f"核對結果檔 {result.name}" in question
    assert str(tmp_path) not in question, "只寫檔名"
    assert [page.table.heading(c, "text") for c in page.table["columns"]] == ["TDCC", "Product", "回填（格）", "原因"]
    assert page.copier.rows() == [[ORDER_A, "FCN", "13", ""]]
    assert page.kpis.values == (
        ("回填（格）", 13, False),
        ("核對結果檔沒有（檔）", 0, False),
        ("有格子沒填或不一致（檔）", 0, False),
        ("有覆寫的格子（檔）", 0, False),
    )
    status = page.status_var.get()
    assert f"分頁：{generic_case.OCT}；這批的交易日：2026-10-15。已寫回：{workbook}" in status
    assert f"這批有 1 檔在通用工作簿找不到交易日期＋TDCC 相符的列：{ORDER_B}（2026-10-15）" in status
    assert [r["ISIN Code"] for r in generic_table(workbook, generic_case.OCT)] == [None, generic_case.ISIN]
    assert page.memory.load()["batch"] == str(batch)


def test_generic_backfill_stops_before_writing_when_cancelled_or_without_the_saved_pastes(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    window = open_window(master, tmp_path, immediate)
    page, batch, result = generic_page(window, tmp_path)
    workbook = build(tmp_path / "ELN通用.xlsm", {generic_case.OCT: Sheet([row(ORDER_A, generic_case.DAY)])})
    before = workbook.read_bytes()
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(workbook))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: False)

    page.start_generic()  # 確認框按取消

    assert workbook.read_bytes() == before and page.table["columns"] == ("tdcc", "ts", "iis", "reason")

    errors: list[str] = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw: errors.append(text))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: pytest.fail("缺檔時不問"))
    (batch / ORDER_FILE).unlink()

    page.start_generic()
    page.result_var.set("")
    page.start_generic()

    expected = []
    for result_text in (str(result), ""):  # 訊息由 `backup_batch.generic_inputs` 給（組合測在 test_backup_batch）
        with pytest.raises(NotReady) as missing:
            generic_inputs(str(batch), result_text)
        expected.append(str(missing.value))
    assert errors == expected
    assert workbook.read_bytes() == before


def test_generic_backfill_shows_the_error_from_the_background_and_writes_nothing_when_dates_differ(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """背景執行緒丟的錯（交易明細與起單建檔的交易日不同，#694）：跳錯誤框、狀態列寫同一段話、結果表沒有資料、
    重點數字是空的、原檔 bytes 不變。"""
    window = open_window(master, tmp_path, immediate)
    page = window.returning
    trades = [generic_case.TRADES[0], generic_case.TRADES[1] | {"交易日期": dt.datetime(2026, 10, 14)}]
    batch = generic_case.batch_folder(tmp_path, trades=trades)
    page.batch_var.set(str(batch))
    page.result_var.set(str(generic_case.result_file(tmp_path)))
    workbook = build(
        tmp_path / "ELN通用.xlsm",
        {generic_case.OCT: Sheet([row(ORDER_A, generic_case.DAY), generic_case.jp_row(ORDER_B, generic_case.DAY)])},
    )
    before = workbook.read_bytes()
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(workbook))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: True)
    errors: list[str] = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw: errors.append(text))

    page.start_generic()

    expected = (
        f"這批有 1 檔交易明細的交易日和起單建檔的 Trade date 不同：{ORDER_B}（交易明細 2026-10-14，起單建檔 2026-10-15）。"
        "整份不寫，請先更正後再按一次"
    )
    assert errors == [expected] and page.status_var.get() == expected
    assert str(tmp_path) not in errors[0]
    assert page.table.get_children() == () and page.kpis.values == ()
    assert workbook.read_bytes() == before
    assert not page.runner.working, "按鈕恢復，可以更正後再按一次"


def test_generic_backfill_explains_a_preparation_list_that_is_not_an_excel_file(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """準備清單不是可讀的 Excel 檔（#697）：錯誤框與狀態列寫中文原因、只寫檔名，不寫例外名稱與完整路徑；原檔不變。"""
    window = open_window(master, tmp_path, immediate)
    page, batch, _result = generic_page(window, tmp_path)
    (batch / LIST_NAME).write_bytes(b"not an Excel workbook")
    workbook = build(tmp_path / "ELN通用.xlsm", {generic_case.OCT: Sheet([row(ORDER_A, generic_case.DAY)])})
    before = workbook.read_bytes()
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(workbook))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: True)
    errors: list[str] = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw: errors.append(text))

    page.start_generic()

    [error] = errors
    assert (
        error.startswith(f"讀不到準備清單：{LIST_NAME}（不是 Excel 檔或檔案已損壞）；")
        and page.status_var.get() == error
    )
    assert str(tmp_path) not in error
    assert not any(name in error for name in ("BadZipFile", "InvalidFileException", "Error", "Exception"))
    assert workbook.read_bytes() == before


def test_generic_backfill_lists_products_missing_one_side_in_the_result_table(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """缺其中一邊、無法確認交易日的檔（#694）：不回填、其他照做，結果表也列一列並標成問題，同正式視窗。"""
    window = open_window(master, tmp_path, immediate)
    page = window.returning
    batch = generic_case.batch_folder(tmp_path, (ORDER_A, ORDER_B, generic_case.C))
    page.batch_var.set(str(batch))
    page.result_var.set(str(generic_case.result_file(tmp_path)))
    workbook = build(tmp_path / "ELN通用.xlsm", {generic_case.OCT: Sheet([row(ORDER_A, generic_case.DAY)])})
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(workbook))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: True)

    page.start_generic()

    missing = "無法確認交易日（貼上的「起單建檔」沒有這檔；貼上的「交易明細」沒有這檔），沒有回填"
    assert page.copier.rows() == [[ORDER_A, "FCN", "13", ""], [generic_case.C, "", "0", missing]]
    assert [bool(page.table.item(i, "tags")) for i in page.table.get_children()] == [False, True]
    assert ("有格子沒填或不一致（檔）", 0, False) in page.kpis.values, "重點數字照舊只算回填的列"
    assert f"沒有回填：{generic_case.C}（貼上的「起單建檔」沒有這檔；" in page.status_var.get(), "完成訊息照舊"
    assert [r["ISIN Code"] for r in generic_table(workbook, generic_case.OCT)] == [generic_case.ISIN]


def test_generic_backfill_still_fills_the_old_backfill_format_as_a_copy(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """選到沒有 `ELN待建檔_` 分頁的檔：照舊當 ELN 通用回補格式，選存檔位置、以核對結果檔回填另存（#616）。"""
    window = open_window(master, tmp_path, immediate)
    page, _batch, _result = generic_page(window, tmp_path)
    source = write_format(tmp_path / "回補格式.xlsx", [format_row(ORDER_A)])
    target = tmp_path / "回補格式_回填.xlsx"
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source))
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(target))
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **kw: pytest.fail("另存新檔，不問寫回原檔"))

    page.start_generic()

    assert page.copier.rows() == [[ORDER_A, "FCN", "13", ""]]
    assert ("核對結果檔沒有（檔）", 0, False) in page.kpis.values
    assert read_format(target)[ORDER_A]["ISIN Code"] == generic_case.ISIN
    assert f"回填結果：{target}" in page.status_var.get()


def reopen(tk_root, install: Path, immediate) -> tuple[tk.Toplevel, BackupWindow]:
    """關掉後重開一次備援視窗（同一個 `--install-root`）。"""
    again = tk.Toplevel(tk_root)
    again.withdraw()
    return again, open_window(again, install, immediate)


def test_chosen_paths_are_prefilled_on_the_next_launch(
    master, tk_root, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """選好根目錄、備援檔、價格檔資料夾、輸出位置、結果清單位置後（還沒按開始），下次開視窗都帶入；核對結果檔不帶舊檔（#633）。"""
    install, root, out, listed, prices = (tmp_path / name for name in ("安裝", "商品", "批次", "清單", "價格檔"))
    for folder in (install, root, out, listed, prices):
        folder.mkdir()
    book = write_backup(tmp_path / "備援檔.xlsx")
    window = open_window(master, install, immediate)
    monkeypatch.setattr(tabs_base, "ask_dir", lambda title, current: str(root))
    window.root_folder.change()  # 頁首「變更…」
    window.use_backup(book)
    window.use_prices(prices)
    set_if_chosen(window.prepare.out_var, lambda: str(out))  # 欄位旁的「選擇…」
    set_if_chosen(window.mail.out_var, lambda: str(listed))
    window._check_saved(tmp_path / "核對結果.xlsx")  # 這一回合的核對結果檔不記到下次
    window.close()
    reopened, again = reopen(tk_root, install, immediate)

    try:
        assert again.root_folder.var.get() == str(root)
        assert again.backup_var.get() == str(book) and again.choice.path == book
        assert again.prices_var.get() == str(prices) and again.choice.prices == prices
        assert again.prepare.out_var.get() == str(out)
        assert again.mail.out_var.get() == str(listed)
        assert again.mail.result_var.get() == "", "剛開視窗、還沒核對時不帶舊的核對結果檔"
        assert again.prepare.hint.text.get() == "", "全部都找得到時不提示"
    finally:
        reopened.destroy()


def test_missing_remembered_paths_are_left_blank_and_the_rest_still_prefill(
    master, tk_root, tmp_path, immediate, no_database
) -> None:
    """記住的根目錄與輸出位置已經找不到：那兩欄留空並提示重選；備援檔與結果清單位置照常帶入；記住的值不刪。"""
    install, listed = tmp_path / "安裝", tmp_path / "清單"
    listed.mkdir()
    book = write_backup(tmp_path / "備援檔.xlsx")
    gone_root, gone_out = tmp_path / "搬走的商品", tmp_path / "搬走的批次"
    memory = backup_memory(install)
    memory.remember(root=str(gone_root), out=str(gone_out), mail_out=str(listed), **{BACKUP_KEY: str(book)})

    window = open_window(master, install, immediate)

    assert window.root_folder.var.get() == "" and window.prepare.out_var.get() == ""
    assert window.backup_var.get() == str(book) and window.mail.out_var.get() == str(listed)
    hint = window.prepare.hint.text.get()
    assert "上次記住的根目錄、輸出位置已經找不到" in hint and "重新選擇" in hint, hint
    assert "尚未設定：準備、寄信草稿要用" in texts(master, ttk.Label), "根目錄旁照舊紅字提醒"
    saved = memory.load()
    assert saved["root"] == str(gone_root) and saved["out"] == str(gone_out), "公槽暫時沒連上時下次還能帶入"


def test_a_missing_backup_is_named_in_the_hint(master, tmp_path, immediate, no_database) -> None:
    """記住的備援檔已經不在：備援檔留空（核對頁寫還沒選），提示條寫出備援檔。"""
    backup_memory(tmp_path).remember(**{BACKUP_KEY: str(tmp_path / "不在的備援檔.xlsx")})

    window = open_window(master, tmp_path, immediate)

    assert window.choice.path is None and window.backup_var.get() == ""
    assert "上次記住的備援檔已經找不到" in window.prepare.hint.text.get()


def test_a_missing_price_folder_is_named_in_the_hint(master, tmp_path, immediate, no_database) -> None:
    """記住的價格檔資料夾連不上（公槽沒連上）：留空、提示條寫出價格檔資料夾；記住的值不刪。"""
    gone = tmp_path / "連不上的價格檔資料夾"
    memory = backup_memory(tmp_path)
    memory.remember(**{PRICES_KEY: str(gone)})

    window = open_window(master, tmp_path, immediate)

    assert window.choice.prices is None and window.prices_var.get() == ""
    assert "上次記住的價格檔資料夾已經找不到" in window.prepare.hint.text.get()
    assert memory.load()[PRICES_KEY] == str(gone)


def test_stale_remembered_checks_files_and_folders(tmp_path) -> None:
    """備援檔要是檔案、其他要是資料夾；沒記過的不算找不到。"""
    folder, book = tmp_path / "資料夾", tmp_path / "備援檔.xlsx"
    folder.mkdir()
    book.write_bytes(b"")

    assert stale_remembered({}) == []
    assert stale_remembered({"root": str(folder), BACKUP_KEY: str(book), PRICES_KEY: str(folder)}) == []
    assert stale_remembered({PRICES_KEY: str(book)}) == [PRICES_KEY], "價格檔資料夾要是資料夾"
    assert stale_remembered({"root": str(book), BACKUP_KEY: str(folder), "mail_out": str(tmp_path / "沒有")}) == [
        "root",
        BACKUP_KEY,
        "mail_out",
    ]


def test_settings_default_to_appdata_without_an_install_root(tmp_path, monkeypatch) -> None:
    """沒傳 `--install-root`：個人設定放 `%APPDATA%\\FCN備援核對\\.local\\`；傳了就放它底下。"""
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    assert backup_memory(None).path == tmp_path / "Roaming" / "FCN備援核對" / ".local" / FILE_NAME
    assert backup_memory(tmp_path / "別處").path == tmp_path / "別處" / ".local" / FILE_NAME


def test_the_built_in_default_paths_are_the_shared_drive_locations() -> None:
    """#706：寫死在程式裡的預設是公槽上的根目錄、備援檔與價格檔資料夾（使用者 2026-12-14 指定）。"""
    assert BUILT_IN_PATHS == {
        "root": r"G:\結構型商品",
        BACKUP_KEY: r"G:\Bond Data\Taylor益農\TS-IIS核對\TS核對資料表.xlsx",
        PRICES_KEY: r"G:\Bond Data\PM事項\0.常用工具\SN-Price",
    }


def test_the_first_launch_fills_the_header_with_the_default_paths(
    master, tk_root, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """#706：第一次開（本機沒有任何紀錄）頁首三列直接帶入預設路徑，不用自己選；預設不寫進本機紀錄。
    選過別的之後，下次開帶入選的那個。"""
    install, root, prices, other = (tmp_path / name for name in ("安裝", "商品", "價格檔", "別的價格檔"))
    for folder in (root, prices, other):
        folder.mkdir()
    book = write_backup(tmp_path / "備援檔.xlsx")
    monkeypatch.setattr(
        backup_app, "DEFAULT_PATHS", {"root": str(root), BACKUP_KEY: str(book), PRICES_KEY: str(prices)}
    )

    window = open_window(master, install, immediate)

    assert window.root_folder.var.get() == str(root)
    assert window.backup_var.get() == str(book) and window.choice.path == book
    assert window.prices_var.get() == str(prices) and window.choice.prices == prices
    assert window.prepare.hint.text.get() == ""
    set_if_chosen(window.prepare.out_var, lambda: str(tmp_path))  # 改輸出位置會記住，預設不跟著寫進紀錄
    assert set(json.loads((install / ".local" / FILE_NAME).read_text(encoding="utf-8"))) == {"out"}
    window.use_prices(other)
    window.close()
    reopened, again = reopen(tk_root, install, immediate)
    try:
        assert again.prices_var.get() == str(other), "選過的優先於預設"
        assert again.backup_var.get() == str(book) and again.root_folder.var.get() == str(root)
    finally:
        reopened.destroy()


def test_a_default_path_that_cannot_be_found_is_left_blank_with_a_hint(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """#706：預設的備援檔找不到（公槽沒連上）：留空、提示條寫「預設的備援檔」找不到，請重選。"""
    monkeypatch.setattr(backup_app, "DEFAULT_PATHS", {BACKUP_KEY: str(tmp_path / "沒連上" / "備援檔.xlsx")})

    window = open_window(master, tmp_path / "安裝", immediate)

    assert window.choice.path is None and window.backup_var.get() == ""
    assert "預設的備援檔已經找不到" in window.prepare.hint.text.get()


def test_a_short_window_scrolls_the_prepare_page_down_to_the_result_table(
    master, tmp_path, immediate, no_database
) -> None:
    """#706：兩個貼上表格加頁首三列，螢幕不夠高時準備頁下面（重點數字、結果表）被切掉、看不到。視窗矮時準備頁出現
    捲軸，滾輪往下捲看得到整個結果表；視窗夠高時沒有捲軸，結果表照舊撐滿剩下的高度。"""
    window = open_window(master, tmp_path, immediate)
    prepare = window.prepare
    master.deiconify()
    master.geometry("1200x600")
    master.update()
    table = prepare.table_area

    def bottom(widget: tk.Misc) -> int:
        return widget.winfo_rooty() + widget.winfo_height()

    assert not prepare.page.bar.instate(["disabled"]), "放不下時捲軸捲得動"
    assert bottom(table) > bottom(master), "還沒捲時結果表在視窗外"
    for _ in range(40):
        prepare.header.event_generate("<MouseWheel>", delta=-120, x=5, y=5)
    master.update()
    assert bottom(table) <= bottom(master), "捲到底看得到整個結果表"
    assert table.winfo_height() >= table.winfo_reqheight(), "結果表不被壓扁"
    prepare.page.canvas.yview_moveto(0)
    master.update()
    top = table.winfo_rooty()
    prepare.trades.table.event_generate("<MouseWheel>", delta=-120, x=5, y=5)
    master.update()
    assert table.winfo_rooty() < top, "滾輪停在不用捲的貼上表格上也捲整頁"

    master.maxsize(4000, 4000)
    master.geometry("1200x2400")
    master.update()
    assert prepare.page.bar.instate(["disabled"]), "放得下時不用捲"
    assert table.winfo_height() > table.winfo_reqheight(), "多的高度給結果表"
    assert table.winfo_rooty() >= prepare.page.winfo_rooty(), "放得下時從頂端開始排"


def test_the_result_file_from_the_check_can_still_be_changed(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    """核對存檔帶入寄信草稿頁的核對結果檔後，仍可按「選擇…」換成別份；再存一次核對就帶入新的那份。"""
    window = open_window(master, tmp_path, immediate)
    first, other, second = (tmp_path / name for name in ("第一份.xlsx", "別份.xlsx", "第二份.xlsx"))
    window._check_saved(first)
    assert window.mail.result_var.get() == str(first)
    monkeypatch.setattr(backup_app.filedialog, "askopenfilename", lambda **kwargs: str(other))

    set_if_chosen(window.mail.result_var, window.mail._ask_result)  # 欄位旁的「選擇…」

    assert window.mail.result_var.get() == str(other)
    window._check_saved(second)
    assert window.mail.result_var.get() == str(second)


# ---------- 準備頁的交易明細、起單建檔表格（#683、#704） ----------


def test_ctrl_v_prefers_the_full_values_on_the_clipboard(master, tmp_path, immediate, no_database) -> None:
    """剪貼簿有 Excel 的完整值（XML Spreadsheet）：轉成表格的列，不四捨五入、不提示；連表頭一起複製時表頭列拿掉；
    UF 照 Excel 顯示成百分比，多出來的二進位誤差不顯示（#704）。沒有完整值時讀純文字並提示，貼上的列接在後面。
    剪貼簿換成假的，不碰真的剪貼簿。"""
    window = open_window(master, tmp_path, immediate)
    grid = window.prepare.trades
    rows = trade_rows()
    rows[1][rows[0].index("UF")] = Decimal("0.0037000000000000002")  # Excel 存 0.37% 的樣子
    grid.read_xml = lambda: xml_spreadsheet(rows)
    grid.read_text = lambda: pytest.fail("有完整值時不讀純文字")

    for sequence in ("<Control-v>", "<Shift-Insert>", "<<Paste>>", "<Delete>", "<Button-3>"):
        assert grid.table.bind(sequence), sequence  # 隱藏的測試視窗收不到按鍵，直接呼叫

    grid.paste()

    shown = grid.shown_rows()
    uf = list(backup_paste.TRADE_LAYOUT.columns).index("UF")
    assert len(shown) == 2 and grid.note.get() == "" and grid.count.get() == "已貼 2 列"
    assert shown[0][uf] == "0.37%" and "\t0.0037\t" in grid.get(), "畫面是百分比，存的是格子的值"
    assert [grid.table.item(i, "text") for i in grid.table.get_children()] == ["2", "3"], "列號同存下來那份"

    grid.read_xml = lambda: None
    grid.read_text = lambda: grid_trades_text([trade_line(OTHER)])
    grid.paste()

    assert len(grid.shown_rows()) == 3 and grid.note.get() == ROUNDED
    assert ROUNDED.startswith("這次貼上的是畫面顯示的文字，小數位可能被四捨五入")

    grid.clear()

    assert grid.shown_rows() == [] and grid.get() == "" and grid.note.get() == "" and grid.count.get() == "已貼 0 列"


def test_rows_can_be_deleted_but_not_while_preparing(master, tmp_path, immediate, no_database) -> None:
    window = open_window(master, tmp_path, immediate)
    grid = window.prepare.orders
    assert grid.add(grid_orders_text())
    first, second = grid.table.get_children()
    grid.table.selection_set(first)

    grid.delete_selected()

    assert len(grid.rows) == 1 and grid.shown_rows()[0][1] == ORDER_B
    assert [grid.table.item(i, "text") for i in grid.table.get_children()] == ["2"]
    grid.set_enabled(False)  # 準備中
    grid.read_xml = lambda: None
    grid.read_text = lambda: grid_orders_text()
    grid.paste()
    grid.clear()
    assert len(grid.rows) == 1 and all(str(b.cget("state")) == tk.DISABLED for b in grid.buttons)


def test_pasting_the_wrong_rows_says_why_and_adds_nothing(
    master, tmp_path, immediate, no_database, monkeypatch
) -> None:
    window = open_window(master, tmp_path, immediate)
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **k: errors.append(message))

    assert not window.prepare.orders.add(grid_trades_text())  # 交易明細貼到起單建檔
    assert not window.prepare.trades.add(grid_orders_text())  # 起單建檔貼到交易明細（欄數太多）

    assert window.prepare.orders.rows == [] and window.prepare.trades.rows == []
    assert errors[0].startswith("「起單建檔」的 TDCC 欄（第 2 欄）沒有任何一格是 TDCC"), errors
    assert errors[1].startswith("貼上的資料有 28 欄，比「交易明細」的表頭（17 欄）多"), errors


def test_prepare_lists_products_the_cross_check_leaves_out(master, tmp_path, immediate, no_database) -> None:
    """交易明細和起單建檔交叉比對（#704）：都已取消的、起單建檔沒有的不準備，列在結果表（跳過）；準備清單只有準備的。"""
    s = spec()
    root = tmp_path / "商品"
    product_folder(root, s)
    window = open_window(master, tmp_path / "安裝", immediate)
    window.root_folder.var.set(str(root))
    (tmp_path / "批次").mkdir()
    window.prepare.out_var.set(str(tmp_path / "批次"))
    trades = [trade_line(s.product_code), trade_line(OTHER, 備註="Cancel"), trade_line(THIRD)]
    paste_lines(window, trades, [order_line(s), order_line(spec(product_code=OTHER))])

    window.prepare.start()

    rows = [window.prepare.table.item(i, "values") for i in window.prepare.table.get_children()]
    assert [r[:2] for r in rows] == [(s.product_code, "已準備"), (OTHER, "跳過"), (THIRD, "跳過")], rows
    assert rows[1][2] == backup_paste.ALL_CANCELLED and rows[2][2] == backup_paste.NOT_ORDERED
    assert window.prepare.status_var.get().startswith("完成：1 個商品已準備、2 個跳過。")
    assert [p.name for p in window.session.term_sheets] == [f"{s.product_code}_TS.pdf", f"{s.product_code}_IIS.pdf"]


@pytest.mark.parametrize(
    ("trades", "orders", "message"),
    [
        (None, None, "還沒貼「交易明細」"),
        ("cancelled", "orders", "交易明細和起單建檔對不出任何一檔可以準備："),
    ],
)
def test_nothing_to_prepare_stops_before_making_a_batch_folder(
    master, tmp_path, immediate, no_database, monkeypatch, trades, orders, message
) -> None:
    s = spec()
    window = open_window(master, tmp_path / "安裝", immediate)
    (tmp_path / "商品").mkdir()
    window.root_folder.var.set(str(tmp_path / "商品"))
    (tmp_path / "批次").mkdir()
    window.prepare.out_var.set(str(tmp_path / "批次"))
    if trades is not None:
        paste_lines(window, [trade_line(s.product_code, 備註="Cancel")], [order_line(s)])
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **k: errors.append(text))

    window.prepare.start()

    assert len(errors) == 1 and errors[0].startswith(message), errors
    assert list((tmp_path / "批次").iterdir()) == [], "不開批次資料夾"


@pytest.mark.parametrize("remove", [LIST_NAME, ORDER_FILE])
def test_the_check_tab_shows_the_message_from_the_inputs_check(
    master, tmp_path, immediate, no_database, remove
) -> None:
    """交易明細、起單建檔讀批次資料夾裡準備時存的：PDF 不在有準備清單的資料夾、或那裡少了存下來的檔時不載入，
    狀態列是 `backup_batch.check_inputs` 給的訊息（組合測在 test_backup_batch）。"""
    s = spec()
    book = backup_of(tmp_path, s)
    window = open_window(master, tmp_path / "安裝", immediate)
    ready(window, book)
    (tmp_path / remove).unlink()
    window.check._select_pdfs(pdfs_of(tmp_path, s))

    window.check.load()

    expected = NO_BATCH if remove == LIST_NAME else PreparedBatch(tmp_path).missing()
    assert window.check.shown is None and window.check.status.get() == expected


def test_a_saved_paste_changed_after_loading_blocks_the_check(master, tmp_path, immediate, no_database) -> None:
    """載入預覽之後，批次資料夾裡存下來的那兩份被改了：核對前擋下、要求重新載入（來源快照記了兩份的 sha256）。"""
    s = spec()
    book = backup_of(tmp_path, s)
    window = open_window(master, tmp_path / "安裝", immediate)
    ready(window, book)
    window.check._select_pdfs(pdfs_of(tmp_path, s))
    window.check.load()
    assert window.check.shown is not None, window.check.status.get()
    saved = tmp_path / ORDER_FILE
    saved.write_text(saved.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    window.check.start_check()

    assert window.session.outcome is None and "重新載入預覽" in window.check.status.get(), window.check.status.get()


@pytest.mark.parametrize("kind", ["truncated", "number-text", "index-huge"])
def test_malformed_clipboard_values_fall_back_to_plain_text_with_the_hint(
    master, tmp_path, immediate, no_database, kind
) -> None:
    """剪貼簿有 XML Spreadsheet 但壞掉、讀不懂（合成的壞資料）：改讀純文字，顯示同一句提示，不跳錯誤。"""
    from test_backup_paste import MALFORMED

    window = open_window(master, tmp_path, immediate)
    grid = window.prepare.orders
    grid.read_xml = lambda: MALFORMED[kind]
    grid.read_text = lambda: grid_orders_text()

    grid.paste()

    assert len(grid.rows) == 2 and grid.note.get() == ROUNDED


def test_a_failing_clipboard_read_falls_back_to_plain_text(master, tmp_path, immediate, no_database) -> None:
    window = open_window(master, tmp_path, immediate)
    grid = window.prepare.trades

    def broken() -> bytes:
        raise OSError("剪貼簿讀不了")

    grid.read_xml = broken
    grid.read_text = lambda: grid_trades_text()

    grid.paste()

    assert len(grid.rows) == 2 and grid.note.get() == ROUNDED

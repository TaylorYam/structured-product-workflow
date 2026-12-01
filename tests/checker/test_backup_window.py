"""備援核對視窗（#615、ADR 0035）：不連資料庫的入口，只有準備、核對、放回。

- 沒有 PostgreSQL、`.env` 沒有密碼也不問：選備援檔 → 準備 → 預覽 → 核對 → 存檔 → 放回（`ImmediateBackground`）。
- 沒選備援檔不能載入預覽；換備援檔時預覽與結果失效；讀不了或格式不對時顯示備援檔讀取的訊息。
- 風險等級待算的原因寫在核對頁的狀態列（備援核對沒有進度、人工維護畫面）。
- 選過的備援檔記在 `--install-root` 底下的 `.local/`。
資料全部虛構（tests/checker/barc_synth.py、tests/backup_synth.py）。
"""

from __future__ import annotations

import json
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import pytest

from backup_synth import write_backup
from fcn_checker.batch import Category
from fcn_checker.condition_source import BACKUP_STEM
from fcn_checker.panel import CheckTab
from sp_workflow import app, backup_app, database
from sp_workflow.backup_app import BACKUP_KEY, BACKUP_TITLE, MISSING_BACKUP, BackupWindow, build_backup_window
from sp_workflow.backup_book import ORDER_SHEET
from sp_workflow.backup_source import NO_WRITE_BACK
from sp_workflow.local_settings import FILE_NAME
from sp_workflow.preparation import LIST_NAME
from sp_workflow.tabs import base as tabs_base
from test_backup_source import backup_of, pdfs_of, spec
from window_synth import texts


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


def product_folder(root: Path, s) -> Path:
    """商品資料夾：上手檔名的說明書與投資人須知（準備時改成標準檔名）。"""
    folder = root / "虛構上手" / s.product_code
    folder.mkdir(parents=True)
    built = pdfs_of(folder, s)
    for pdf in built:
        pdf.rename(folder / f"上手_{pdf.name}")
    return folder


def test_backup_window_runs_prepare_check_and_return_without_a_database(
    master, tmp_path, immediate, no_database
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
    window.prepare._set_tdccs(s.product_code)

    window.prepare.start()  # 1 準備

    [batch] = (tmp_path / "批次").iterdir()
    assert (batch / LIST_NAME).is_file(), window.prepare.status_var.get()
    check = window.check
    prepared = [window.prepare.table.item(i, "values") for i in window.prepare.table.get_children()]
    names = [p.name for p in window.session.term_sheets]
    assert names == [f"{s.product_code}_TS.pdf", f"{s.product_code}_IIS.pdf"], prepared
    assert "在視窗最上方選好備援檔後" in check.hint.text.get()

    check.load()  # 2 核對：還沒選備援檔

    assert check.shown is None and check.status.get() == MISSING_BACKUP

    assert window.use_backup(book)
    check.load()

    assert check.shown is not None, check.status.get()
    check.start_check()
    assert window.session.outcome is not None and check.has_result, check.status.get()
    assert {i.category for i in window.session.outcome.batch.items} == {Category.PASSED}, check.status.get()
    check.save()  # 直接存進批次資料夾

    [result] = batch.glob(f"{BACKUP_STEM}_核對結果_*.xlsx")
    assert NO_WRITE_BACK in check.status.get()
    assert window.returning.result_var.get() == str(result)
    assert window.returning.batch_var.get() == str(batch)
    assert window.returning.hint.text.get().startswith("已帶入「2 核對」剛存的核對結果檔")

    window.returning.start()  # 3 放回

    assert (folder / f"{s.product_code}_TS.pdf").is_file(), window.returning.status_var.get()
    assert (folder / f"{s.product_code}_IIS.pdf").is_file()
    assert "共 1 筆" in window.returning.status_var.get()
    assert any((install / "runtime" / "核對紀錄").rglob("*.json")), "核對紀錄寫在安裝資料夾底下"


def test_backup_window_has_only_three_steps_and_says_it_writes_no_database(
    master, tmp_path, immediate, no_database
) -> None:
    window = open_window(master, tmp_path, immediate)

    assert master.title() == BACKUP_TITLE
    assert BACKUP_TITLE in texts(master, ttk.Label)
    assert [window.notebook.tab(t, "text") for t in window.notebook.tabs()] == ["1 準備", "2 核對", "3 放回"]
    assert str(master.cget("menu")) == "", "沒有「維護」「分析」選單"
    assert texts(window.check, ttk.Radiobutton) == [], "核對頁不出現「資料庫」選項"
    assert window.session.use_database, "條件來源固定是工作階段的來源（備援檔）"
    assert window.source_text.get() == "備援檔：還沒選（在視窗最上方選）"
    assert window.returning.generic_button.winfo_manager() == "", "回填通用要連資料庫，備援視窗不放"
    assert "尚未選擇：核對要用當天的備援檔" in texts(master, ttk.Label)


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
        assert again.source_text.get() == f"備援檔：{book.name}"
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
    window.use_backup(book)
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
        (lambda path: write_backup(path, drop=[ORDER_SHEET]), ORDER_SHEET),
    ],
)
def test_unreadable_backup_shows_the_reading_message(master, tmp_path, immediate, no_database, broken, message) -> None:
    s = spec()
    path = tmp_path / "壞掉的備援檔.xlsx"
    broken(path)
    window = open_window(master, tmp_path, immediate)
    window.use_backup(path)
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
    window.use_backup(book)
    window.check._select_pdfs(pdfs_of(tmp_path, s))

    window.check.load()

    preview_status = window.check.status.get()
    assert f"{s.product_code} 風險等級待算（RR 轉人工覆核）：" in preview_status, preview_status
    assert "評等" in preview_status.split("風險等級待算", 1)[1]

    window.check.start_check()

    assert f"{s.product_code} 風險等級待算" in window.check.status.get()


def test_the_regular_check_tab_still_offers_both_sources(master, tmp_path) -> None:
    """正式視窗不變：核對頁照舊有「資料庫」與「Excel」兩個選項。"""
    window = app.build_window(master, app.parse_args(["--install-root", str(tmp_path)]))

    assert isinstance(window.check, CheckTab) and window.check.fixed_source is None
    assert texts(window.check, ttk.Radiobutton)[:2] == ["資料庫（依 PDF 的 TDCC）", "Excel 參考條件表"]

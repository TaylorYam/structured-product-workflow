"""非預期錯誤的本機紀錄（#627）：核對頁的背景工作與 `fcn-batch` 出非預期錯誤時，traceback 記在 `.local/errors/`。

- 載入預覽時設定檔讀取丟出非預期例外：多一筆紀錄，有動作、例外類型、traceback 最後一層的函式名稱與程式版本；畫面錯訊仍是一行。
- 紀錄裡的 TDCC 遮掉、使用者家目錄換成「~」；`IngestionError` 不記。
- 紀錄寫不進去（資料夾位置被檔案占住，等同唯讀）時畫面照常顯示錯訊，不跳出另一個錯誤。
- 核對、儲存等其他背景工作也記，動作名稱分得出來；`fcn-batch` 的「執行錯誤」同樣記一筆。
資料全部虛構（TDCC、路徑、使用者名稱都是測試自己編的）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

import pytest

import fcn_checker.error_log
from barc_synth import Spec
from fcn_checker.check_config import ConfigPaths
from fcn_checker.cli import main as batch_main
from fcn_checker.error_log import SAVED_HINT, ErrorLog, masked
from fcn_checker.ingestion import IngestionError
from fcn_checker.panel import CheckTab
from test_panel import inputs, session_for

TDCC = "029199990001"  # 虛構
COMMIT = "1234567" + "a" * 33  # 虛構的程式版本：含連續數字，確認版本本身不被當成 TDCC 遮掉


@pytest.fixture(autouse=True)
def fixed_commit(monkeypatch):
    monkeypatch.setattr(fcn_checker.error_log, "program_commit", lambda root: COMMIT)


@pytest.fixture
def no_error_dialog(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"不應跳出錯誤視窗：{args}")

    monkeypatch.setattr(messagebox, "showerror", refuse)


def records(folder: Path) -> list[dict]:
    return [
        json.loads(line) for path in sorted(folder.glob("*.jsonl")) for line in path.read_text("utf-8").splitlines()
    ]


def read_name_template(*args, **kwargs):
    """注入的設定檔讀取錯誤（像 #625：程式比設定檔舊，讀到 list 卻當字串用）。"""
    raise AttributeError(f"'list' object has no attribute 'startswith'（{TDCC}_TS.pdf）")


def operator_error(*args, **kwargs):
    raise IngestionError("config_invalid", "設定檔格式不對（給作業人員看的錯誤）")


def check_tab(master, tmp_path, immediate, **kwargs) -> CheckTab:
    sheet, pdfs = inputs(tmp_path, Spec(product_code=TDCC))
    session = session_for(tmp_path, sheet, pdfs)
    return CheckTab(master, session, lambda value: int(value), background=immediate, **kwargs)


# ---------------------------------------------------------------- 紀錄本身


def test_record_has_the_fields_and_masks_tdcc_and_home(tmp_path, monkeypatch):
    home = Path("C:/Users/虛構使用者")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    log = ErrorLog(tmp_path / "errors", tmp_path, clock=lambda: datetime(2030, 2, 3, 4, 5, 6))
    try:
        raise ValueError(f"讀不到 {home}\\批次\\{TDCC}_TS.pdf；C:/Users/虛構使用者/x")
    except ValueError as e:
        assert log.record("載入預覽", e) is True

    [entry] = records(tmp_path / "errors")
    assert (tmp_path / "errors" / "2030-02-03.jsonl").is_file()
    assert entry["time"] == "2030-02-03T04:05:06"
    assert (entry["action"], entry["type"], entry["program_commit"]) == ("載入預覽", "ValueError", COMMIT)
    assert entry["message"] == "讀不到 ~\\批次\\＊_TS.pdf；~/x"
    assert "test_record_has_the_fields_and_masks_tdcc_and_home" in entry["traceback"]
    text = (tmp_path / "errors" / "2030-02-03.jsonl").read_text("utf-8")
    assert TDCC not in text and "虛構使用者" not in text


def test_masked_leaves_short_numbers_alone():
    assert masked("第 12345 列、12 檔、TDCC 0291999900") == "第 12345 列、12 檔、TDCC ＊"


def test_program_version_is_looked_up_once(tmp_path, monkeypatch):
    lookups = []
    monkeypatch.setattr(fcn_checker.error_log, "program_commit", lambda root: lookups.append(root))
    log = ErrorLog(tmp_path / "errors", tmp_path)
    assert log.record("核對", RuntimeError("一")) and log.record("儲存", RuntimeError("二"))

    assert lookups == [tmp_path], "第二筆沿用第一次查到的版本（查到 None 也一樣），不再在主執行緒跑 git"
    assert [entry["program_commit"] for entry in records(tmp_path / "errors")] == [None, None]


def test_unwritable_folder_is_skipped(tmp_path):
    blocked = tmp_path / "errors"
    blocked.write_text("不是資料夾", encoding="utf-8")
    assert ErrorLog(blocked, tmp_path).record("核對", RuntimeError("壞了")) is False


# ---------------------------------------------------------------- 核對頁


def test_unexpected_preview_error_is_recorded_with_traceback_and_version(
    master, tmp_path, immediate, monkeypatch, no_error_dialog
):
    monkeypatch.setattr(ConfigPaths, "load", read_name_template)
    tab = check_tab(master, tmp_path, immediate)
    tab.load()

    [entry] = records(tmp_path / ".local" / "errors")  # 沒給 errors_folder：工作階段根目錄底下
    assert (entry["action"], entry["type"], entry["program_commit"]) == ("載入預覽", "AttributeError", COMMIT)
    frames = [line for line in entry["traceback"].splitlines() if line.startswith("  File ")]
    assert frames[-1].endswith("in read_name_template")  # 最後一層：出錯的那個函式
    assert "load_preview" in entry["traceback"]
    status = tab.status.get()
    assert status.startswith("預覽讀取失敗") and status.endswith(f"（{SAVED_HINT}）") and "\n" not in status
    tab.close()


def test_tdcc_is_masked_in_the_record(master, tmp_path, immediate, monkeypatch):
    monkeypatch.setattr(ConfigPaths, "load", read_name_template)
    tab = check_tab(master, tmp_path, immediate, errors_folder=tmp_path / "logs")
    tab.load()

    [entry] = records(tmp_path / "logs")
    assert "＊_TS.pdf" in entry["message"] and "＊_TS.pdf" in entry["traceback"]
    assert all(TDCC not in path.read_text("utf-8") for path in (tmp_path / "logs").iterdir())
    assert TDCC in tab.status.get()  # 畫面照原本顯示，只有紀錄遮
    tab.close()


@pytest.mark.parametrize("unselected", [True, False])
def test_ingestion_error_is_not_recorded(master, tmp_path, immediate, monkeypatch, unselected):
    tab = check_tab(master, tmp_path, immediate)
    if unselected:
        tab.session.select(None, ())  # 沒選檔：請先選取…
    else:
        monkeypatch.setattr(ConfigPaths, "load", operator_error)
    tab.load()

    assert tab.status.get() and SAVED_HINT not in tab.status.get()
    assert not (tmp_path / ".local" / "errors").exists()
    tab.close()


def test_unwritable_error_log_still_shows_the_one_line_error(master, tmp_path, immediate, monkeypatch, no_error_dialog):
    blocked = tmp_path / "blocked"
    blocked.write_text("不是資料夾", encoding="utf-8")  # 資料夾建不起來，等同唯讀
    monkeypatch.setattr(ConfigPaths, "load", read_name_template)
    tab = check_tab(master, tmp_path, immediate, errors_folder=blocked)
    tab.load()

    status = tab.status.get()
    assert status.startswith("預覽讀取失敗") and "startswith" in status
    assert SAVED_HINT not in status and "\n" not in status
    tab.close()


def test_other_background_jobs_are_recorded_by_action(master, tmp_path, immediate, monkeypatch):
    def broken_check():
        raise KeyError("核對壞了")

    def broken_save(out_dir):
        raise TypeError("儲存壞了")

    tab = check_tab(master, tmp_path, immediate, result_folder=lambda: tmp_path / "out")
    tab.load()
    monkeypatch.setattr(tab.session, "start_check", broken_check)
    tab.start_check()
    assert tab.status.get().startswith("核對失敗")

    monkeypatch.setattr(tab.session, "save", broken_save)
    tab.has_result = True  # 核對失敗沒有結果；直接測儲存的背景工作
    tab.save()
    assert tab.status.get().startswith("儲存失敗")

    entries = records(tmp_path / ".local" / "errors")
    assert [(e["action"], e["type"]) for e in entries] == [("核對", "KeyError"), ("儲存", "TypeError")]
    assert "broken_check" in entries[0]["traceback"] and "broken_save" in entries[1]["traceback"]
    tab.close()


# ---------------------------------------------------------------- fcn-batch


def test_batch_unexpected_error_is_recorded_and_printed_on_one_line(tmp_path, monkeypatch, capsys):
    def broken_run(args):
        raise RuntimeError(f"批次壞了（{TDCC}）")

    monkeypatch.setattr("fcn_checker.cli._run", broken_run)
    monkeypatch.chdir(tmp_path)
    code = batch_main([str(tmp_path / "FCN參考條件.xlsx"), str(tmp_path / f"{TDCC}_TS.pdf")])

    assert code == 2
    err = capsys.readouterr().err.strip()
    assert err == f"執行錯誤：RuntimeError: 批次壞了（{TDCC}）（{SAVED_HINT}）"
    [entry] = records(tmp_path / ".local" / "errors")
    assert (entry["action"], entry["type"], entry["program_commit"]) == ("fcn-batch", "RuntimeError", COMMIT)
    assert entry["message"] == "批次壞了（＊）" and "broken_run" in entry["traceback"]


def test_batch_error_log_failure_keeps_the_original_message(tmp_path, monkeypatch, capsys):
    def broken_run(args):
        raise RuntimeError("壞了")

    monkeypatch.setattr("fcn_checker.cli._run", broken_run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".local").write_text("不是資料夾", encoding="utf-8")
    code = batch_main([str(tmp_path / "a.xlsx"), str(tmp_path / "b.pdf")])

    assert code == 2
    assert capsys.readouterr().err.strip() == "執行錯誤：RuntimeError: 壞了"

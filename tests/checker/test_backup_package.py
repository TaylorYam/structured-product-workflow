"""打包的備援核對入口（#612 第二步、ADR 0035）：`sp_workflow.backup_package`。

- 沒給的啟動參數補上：設定檔用打包進去的 `config/`，每個人的資料放 `%APPDATA%\\FCN備援核對`（Roaming）。
- 視窗標題顯示打包的版本；核對紀錄的 `program_commit` 讀同一份 `build_info.json`（打包時有沒 commit 的修改就不算）。
- 打包後 Word 轉檔子程式改用執行檔本身加 `--word-worker`。
- `--check-backup` 用打包進去的設定檔跑備援核對，核對紀錄同視窗寫在 `%APPDATA%\\FCN備援核對`（不寫執行目錄）；
  設了 `SPW_BACKUP_EXE`（打包好的執行檔）時，執行檔和原始碼跑同一批合成樣本，核對結果檔與結束碼相同，
  兩個套件的 `assets/`（含寄信範本 xlsx）都打包進去（CI 沒有執行檔，自動略過）。
- PyInstaller 看不到的模組（#632，`HIDDEN_IMPORTS`，例如寄信草稿要的 win32timezone）：打包指令逐一列出，
  `--check-imports` 讓執行檔自己載入一次（打包指令打包完先跑，少了就不發佈）。
資料全部虛構（tests/checker/barc_synth.py、tests/backup_synth.py）。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from fcn_checker import version
from fcn_checker.cli import EXIT
from fcn_checker.condition_source import BACKUP_STEM
from fcn_checker.schema import CheckStatus
from harness import ROOT, load_record
from sp_workflow import backup_app, backup_package, conversion, word_worker
from sp_workflow.backup_app import BACKUP_TITLE, build_backup_window
from sp_workflow.backup_package import (
    APP_NAME,
    CHECK_IMPORTS,
    HIDDEN_IMPORTS,
    BuildInfo,
    packaged_argv,
    read_build_info,
)
from test_backup_source import backup_of, pasted_of, pdfs_of, prices_of, spec

SHA = "0123456789abcdef0123456789abcdef01234567"
EXE_ENV = "SPW_BACKUP_EXE"
CONFIG_RECORDS = ("review_standard", "reference_format", "issuer_prefixes", "exchange_holidays")  # 核對紀錄的設定檔


def write_info(folder: Path, **changes: object) -> Path:
    info = {"version": "20261201-103000-0123456", "commit": "0123456", "sha": SHA, "dirty": False}
    info |= {"built": "2026-12-01 10:30", **changes}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / backup_package.BUILD_INFO).write_text(json.dumps(info), encoding="utf-8")
    return folder


# ---------- 啟動參數 ----------


def test_packaged_argv_uses_the_bundled_config_and_a_local_user_folder(tmp_path) -> None:
    bundle = tmp_path / "公槽" / "20261201-103000-0123456" / "_internal"
    roaming = tmp_path / "使用者" / "AppData" / "Roaming"

    args = backup_app.parse_args(
        packaged_argv([], bundle, {"APPDATA": str(roaming), "LOCALAPPDATA": str(tmp_path / "Local")})
    )

    assert args.config_dir == bundle / "config"
    assert args.builtin_config_dir == bundle / "config"
    assert args.review_standard == bundle / "config" / "review_standard.toml"
    assert args.install_root == roaming / APP_NAME  # 不放公槽，也不放登出會被清掉的 LOCALAPPDATA


def test_packaged_argv_keeps_the_arguments_that_were_given(tmp_path) -> None:
    bundle = tmp_path / "_internal"
    other = tmp_path / "另一位作業人員"

    args = backup_app.parse_args(
        packaged_argv([f"--install-root={other}", "--config-dir", str(tmp_path)], bundle, {"APPDATA": "x"})
    )

    assert args.install_root == other
    assert args.config_dir == tmp_path
    assert args.builtin_config_dir == bundle / "config"


def test_without_appdata_the_user_folder_is_under_home(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert backup_package.default_install_root({}) == tmp_path / "AppData" / "Roaming" / APP_NAME


# ---------- 版本 ----------


def test_build_info_label_shows_the_commit_and_build_time(tmp_path) -> None:
    assert read_build_info(tmp_path) is None  # 原始碼執行：沒有版本資訊
    info = read_build_info(write_info(tmp_path))

    assert info == BuildInfo("20261201-103000-0123456", "0123456", SHA, "2026-12-01 10:30")
    assert info.label == "版本 0123456（打包 2026-12-01 10:30）"
    assert (
        read_build_info(write_info(tmp_path, dirty=True)).label
        == "版本 0123456＋未 commit 修改（打包 2026-12-01 10:30）"
    )


def test_broken_build_info_is_ignored(tmp_path) -> None:
    (tmp_path / backup_package.BUILD_INFO).write_text("{不是 JSON", encoding="utf-8")
    assert read_build_info(tmp_path) is None
    write_info(tmp_path).joinpath(backup_package.BUILD_INFO).write_text('{"commit": "x"}', encoding="utf-8")
    assert read_build_info(tmp_path) is None


def test_check_record_commit_comes_from_the_build_info(tmp_path) -> None:
    bundle = tmp_path / "_internal"
    package = bundle / "fcn_checker"
    package.mkdir(parents=True)

    assert version.program_commit(tmp_path / "使用者", package=package) is None
    write_info(bundle)
    assert version.program_commit(tmp_path / "使用者", package=package) == SHA
    write_info(bundle, dirty=True)  # 打包時有沒 commit 的修改：commit 對不上程式，不記
    assert version.program_commit(tmp_path / "使用者", package=package) is None


@pytest.fixture
def no_default_paths(monkeypatch):
    """寫死的預設路徑（#706）在公槽上；開發機有 G: 時不讓開視窗去碰公槽。"""
    monkeypatch.setattr(backup_app, "DEFAULT_PATHS", {})


@pytest.mark.usefixtures("no_default_paths")
def test_window_title_shows_the_packaged_version(master, tmp_path, immediate) -> None:
    args = backup_app.parse_args(["--install-root", str(tmp_path)])

    window = build_backup_window(master, args, background=immediate, version="版本 0123456（打包 2026-12-01 10:30）")

    assert master.title() == f"{BACKUP_TITLE}　版本 0123456（打包 2026-12-01 10:30）"
    window.close()


@pytest.mark.usefixtures("no_default_paths")
def test_window_title_from_source_has_no_version(master, tmp_path, immediate) -> None:
    window = build_backup_window(master, backup_app.parse_args(["--install-root", str(tmp_path)]), background=immediate)

    assert master.title() == BACKUP_TITLE
    window.close()


# ---------- 入口 ----------


def test_main_opens_the_backup_window_with_packaged_arguments(monkeypatch, tmp_path) -> None:
    bundle = write_info(tmp_path / "_internal")
    opened: list[tuple[list[str], str]] = []
    monkeypatch.setattr(backup_package, "bundle_root", lambda: bundle)
    monkeypatch.setattr(backup_app, "main", lambda argv, *, version: opened.append((argv, version)))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    assert backup_package.main([]) == 0

    [(argv, label)] = opened
    assert backup_app.parse_args(argv).install_root == tmp_path / "Roaming" / APP_NAME
    assert label == "版本 0123456（打包 2026-12-01 10:30）"


def test_word_worker_flag_runs_the_word_worker(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(word_worker, "main", lambda argv: calls.append(argv) or 0)

    assert backup_package.main([conversion.FROZEN_WORKER_FLAG, "jobs.json", "result.json", "pid.txt"]) == 0
    assert calls == [["jobs.json", "result.json", "pid.txt"]]


def test_packaged_word_conversion_runs_the_executable_itself(monkeypatch) -> None:
    assert conversion.worker_command() == [sys.executable, "-m", "sp_workflow.word_worker"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"X:\版本\FCN備援核對.exe")

    assert conversion.worker_command() == [r"X:\版本\FCN備援核對.exe", conversion.FROZEN_WORKER_FLAG]


# ---------- 打包漏掉的模組（#632） ----------


def test_build_script_lists_every_hidden_import() -> None:
    script = (ROOT / "scripts" / "build_backup.ps1").read_text(encoding="utf-8")

    listed = re.findall(r"--hidden-import\s+([A-Za-z_][A-Za-z0-9_.]*)", script)  # 說明文字裡的不算

    assert "win32timezone" in HIDDEN_IMPORTS  # 寄信草稿寫日期進 Excel 時 pywin32 才載入它
    assert sorted(listed) == sorted(HIDDEN_IMPORTS)


def test_check_imports_flag_only_loads_the_modules(monkeypatch) -> None:
    monkeypatch.setattr(backup_package, "bundle_root", lambda: pytest.fail("不該找打包資料夾"))
    monkeypatch.setattr(backup_app, "main", lambda *a, **k: pytest.fail("不該開視窗"))

    monkeypatch.setattr(backup_package, "HIDDEN_IMPORTS", ("json",))
    assert backup_package.main([CHECK_IMPORTS]) == 0
    monkeypatch.setattr(backup_package, "HIDDEN_IMPORTS", ("json", "沒有這個模組_632"))
    assert backup_package.main([CHECK_IMPORTS]) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="pywin32 只在 Windows")
def test_hidden_imports_load_from_source() -> None:
    assert backup_package.check_imports(HIDDEN_IMPORTS) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="pywin32 只在 Windows")
def test_writing_a_draft_date_through_com_loads_win32timezone() -> None:
    """為什麼要 hidden import：寄信草稿寫進 Excel 的日期帶時區，經 COM 轉換時 pywin32 才 import win32timezone。"""
    code = (
        "import sys, datetime as dt, win32com.client\n"
        "from sp_workflow.mail_drafts import _excel_date\n"
        "assert 'win32timezone' not in sys.modules\n"
        "win32com.client.Dispatch('Scripting.Dictionary').Add('d', _excel_date(dt.date(2026, 12, 1)))\n"
        "sys.exit(0 if 'win32timezone' in sys.modules else 3)\n"
    )

    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

    assert subprocess.run([sys.executable, "-c", code], env=env, timeout=60).returncode == 0


@pytest.mark.skipif(not os.environ.get(EXE_ENV), reason=f"沒有設定 {EXE_ENV}（打包好的執行檔）；CI 沒有打包")
def test_packaged_executable_loads_the_hidden_imports() -> None:
    finished = subprocess.run([os.environ[EXE_ENV], CHECK_IMPORTS], timeout=60)

    assert finished.returncode == 0


# ---------- --check-backup ----------


def workbook_values(path: Path) -> dict[str, list[tuple]]:
    book = openpyxl.load_workbook(path)
    try:
        return {sheet.title: [tuple(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets}
    finally:
        book.close()


def sample(tmp_path: Path) -> tuple[Path, list[Path]]:
    s = spec()
    inputs = tmp_path / "輸入"
    inputs.mkdir()
    return backup_of(inputs, s), pdfs_of(inputs, s)


def prices(book: Path) -> list[str]:
    """`--trades`、`--orders`：備援檔旁邊存的貼上內容（#683）；`--price-folder`：旁邊的合成價格檔資料夾（#682）。"""
    trades, orders = pasted_of(book)
    return ["--trades", str(trades), "--orders", str(orders), "--price-folder", str(prices_of(book))]


def run_from_source(tmp_path: Path, book: Path, pdfs: list[Path]) -> tuple[int, Path]:
    """原始碼執行（設定檔用專案的 config/，即原始碼執行時的打包資料夾）；核對紀錄寫在 `--install-root`。"""
    run = tmp_path / "原始碼"
    run.mkdir()
    code = backup_package.check_backup(
        [str(book), *map(str, pdfs), *prices(book), "--out", str(run / "out"), "--install-root", str(run)], ROOT
    )
    return code, run


def test_check_backup_checks_with_the_bundled_config(tmp_path) -> None:
    book, pdfs = sample(tmp_path)

    code, run = run_from_source(tmp_path, book, pdfs)

    assert code == EXIT[CheckStatus.PASS]
    [result] = (run / "out").glob("*.xlsx")
    assert result.name.startswith(f"{BACKUP_STEM}_核對結果_")
    record = load_record(run)["metadata"]
    assert Path(record["review_standard"]["path"]).parent == (ROOT / "config").resolve()


def test_check_backup_record_goes_to_the_windows_default_folder_not_the_working_folder(tmp_path, monkeypatch) -> None:
    book, pdfs = sample(tmp_path)
    working = tmp_path / "執行目錄"
    working.mkdir()
    monkeypatch.chdir(working)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    code = backup_package.check_backup(
        [str(book), *map(str, pdfs), *prices(book), "--out", str(tmp_path / "out")], ROOT
    )

    assert code == EXIT[CheckStatus.PASS]
    assert load_record(tmp_path / "Roaming" / APP_NAME)["metadata"]["inputs"]["reference_sheet"]["file"] == book.name
    assert not any(working.iterdir())


def test_check_backup_with_an_unreadable_backup_is_an_error(tmp_path, monkeypatch) -> None:
    _book, pdfs = sample(tmp_path)
    missing = tmp_path / "沒有這份.xlsx"
    monkeypatch.chdir(tmp_path)

    code = backup_package.check_backup(
        [str(missing), *map(str, pdfs), *prices(missing), "--out", str(tmp_path / "out")], ROOT
    )

    assert code == EXIT[CheckStatus.ERROR]
    assert not (tmp_path / "out").exists()


@pytest.mark.skipif(not os.environ.get(EXE_ENV), reason=f"沒有設定 {EXE_ENV}（打包好的執行檔）；CI 沒有打包")
def test_packaged_executable_checks_the_same_as_the_source(tmp_path) -> None:
    exe = Path(os.environ[EXE_ENV])
    book, pdfs = sample(tmp_path)
    code, run = run_from_source(tmp_path, book, pdfs)
    packaged, working = tmp_path / "打包", tmp_path / "執行目錄"
    packaged.mkdir()
    working.mkdir()
    arguments = [
        str(book),
        *map(str, pdfs),
        *prices(book),
        "--out",
        str(packaged / "out"),
        "--install-root",
        str(packaged),
    ]

    finished = subprocess.run([str(exe), backup_package.CHECK_BACKUP, *arguments], cwd=working, timeout=300)

    assert finished.returncode == code == EXIT[CheckStatus.PASS]
    [source_result] = (run / "out").glob("*.xlsx")
    [packaged_result] = (packaged / "out").glob("*.xlsx")
    assert workbook_values(packaged_result) == workbook_values(source_result)
    source_record, packaged_record = load_record(run)["metadata"], load_record(packaged)["metadata"]
    for name in CONFIG_RECORDS:  # 打包進去的設定檔和專案的一模一樣
        assert packaged_record[name]["sha256"] == source_record[name]["sha256"], name
    assert packaged_record["inputs"] == source_record["inputs"]
    assert not any(working.iterdir())  # 核對紀錄不寫執行目錄


@pytest.mark.skipif(not os.environ.get(EXE_ENV), reason=f"沒有設定 {EXE_ENV}（打包好的執行檔）；CI 沒有打包")
def test_packaged_folder_has_the_assets_including_the_mail_template() -> None:
    bundle = Path(os.environ[EXE_ENV]).parent / "_internal"
    templates = [p for p in (ROOT / "src" / "sp_workflow" / "assets").glob("*.xlsx") if not p.name.startswith("~$")]
    assert templates  # 寄信範本（TS IIS 信件寄送格式）

    for package in ("sp_workflow", "fcn_checker"):
        for source in (ROOT / "src" / package / "assets").iterdir():
            if source.is_file() and not source.name.startswith("~$"):
                bundled = bundle / package / "assets" / source.name
                assert bundled.is_file(), bundled
                assert bundled.read_bytes() == source.read_bytes(), bundled

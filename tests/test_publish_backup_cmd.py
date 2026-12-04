"""維護者的一鍵發佈檔 `scripts/publish_backup.cmd`（#676）。

- 工作區不乾淨（含沒進 Git 的檔）、沒設 `SPW_BACKUP_PUBLISH_DIR` 又沒給參數：拒絕，不 pull、不打包。
- 乾淨時切到 `main`、`git pull --ff-only origin main`，再呼叫 `scripts\\build_backup.ps1`（參數照傳），結束碼照傳並說明意義。
- 檔案只用 ASCII，不寫死任何路徑。
實際執行的測試在 tmp_path 建假的 origin 與 clone，`build_backup.ps1` 換成只記下參數的假腳本；不打包、不發佈。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "scripts" / "publish_backup.cmd"

# 假的 build_backup.ps1：每次呼叫加一筆「目前分支 HEAD 參數;」，以 STUB_EXIT 結束
STUB = """\
$branch = (git rev-parse --abbrev-ref HEAD | Out-String).Trim()
$head = (git rev-parse HEAD | Out-String).Trim()
[IO.File]::AppendAllText($env:STUB_LOG, ($branch + ' ' + $head + ' ' + ($args -join '|') + ';'))
exit [int]$env:STUB_EXIT
"""


def test_wrapper_is_ascii_and_hard_codes_no_path() -> None:
    raw = WRAPPER.read_bytes()
    text = raw.decode("ascii")  # cmd 用系統字碼頁讀批次檔
    assert not re.search(r"[A-Za-z]:\\|\\\\", text)  # 沒有磁碟代號或網路路徑
    assert "SPW_BACKUP_PUBLISH_DIR" in text and "setx SPW_BACKUP_PUBLISH_DIR" in text
    # 依序：檢查工作區 → 切 main → fast-forward pull → 既有的打包腳本
    order = ["git status --porcelain", "git switch main", "git pull --ff-only origin main", "scripts\\build_backup.ps1"]
    positions = [text.index(step, text.index("setlocal")) for step in order]
    assert positions == sorted(positions)
    assert "pause" in text


def git(cwd: Path, *args: str) -> str:
    finished = subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return finished.stdout.strip()


@pytest.fixture
def project(tmp_path: Path) -> dict[str, Path]:
    """假的 origin（bare）、clone 與另一個 clone；clone 在功能分支上，origin/main 比它新一個 commit。"""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", str(origin), str(clone))
    (clone / "scripts").mkdir()
    shutil.copy(WRAPPER, clone / "scripts" / "publish_backup.cmd")
    (clone / "scripts" / "build_backup.ps1").write_text(STUB, encoding="ascii")
    (clone / "README.md").write_text("synthetic\n", encoding="ascii")
    git(clone, "add", ".")
    git(clone, "commit", "-m", "init")
    git(clone, "push", "origin", "main")
    git(clone, "switch", "-c", "feat/other")

    other = tmp_path / "other"
    git(tmp_path, "clone", str(origin), str(other))
    (other / "NEWS.md").write_text("newer\n", encoding="ascii")
    git(other, "add", ".")
    git(other, "commit", "-m", "newer main")
    git(other, "push", "origin", "main")
    return {"clone": clone, "other": other, "log": tmp_path / "stub.log", "release": tmp_path / "release"}


def run(project: dict[str, Path], *args: str, publish_dir: bool = True, code: int = 0):
    env = {k: v for k, v in os.environ.items() if k != "SPW_BACKUP_PUBLISH_DIR"}
    env.update(STUB_LOG=str(project["log"]), STUB_EXIT=str(code))
    if publish_dir:
        env["SPW_BACKUP_PUBLISH_DIR"] = str(project["release"])
    return subprocess.run(
        ["cmd", "/c", str(project["clone"] / "scripts" / "publish_backup.cmd"), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="一鍵發佈檔是 Windows 批次檔")


def assert_untouched(project: dict[str, Path], before: str) -> None:
    clone = project["clone"]
    assert not project["log"].exists()  # 沒有打包
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "feat/other"
    assert git(clone, "rev-parse", "main") == before  # 沒有 pull


@windows_only
@pytest.mark.parametrize("change", ["modified", "untracked"])
def test_dirty_working_tree_is_refused_before_pull_or_build(project, change) -> None:
    clone = project["clone"]
    before = git(clone, "rev-parse", "main")
    if change == "modified":
        (clone / "README.md").write_text("edited\n", encoding="ascii")
    else:
        (clone / "notes.txt").write_text("scratch\n", encoding="ascii")

    finished = run(project)

    assert finished.returncode == 1
    assert "working tree is not clean" in finished.stdout
    assert ("README.md" if change == "modified" else "notes.txt") in finished.stdout
    assert_untouched(project, before)


@windows_only
def test_missing_release_folder_explains_how_to_set_it(project) -> None:
    before = git(project["clone"], "rev-parse", "main")

    finished = run(project, publish_dir=False)

    assert finished.returncode == 1
    assert "SPW_BACKUP_PUBLISH_DIR is not set" in finished.stdout
    assert 'setx SPW_BACKUP_PUBLISH_DIR "<release folder on the shared drive>"' in finished.stdout
    assert '-PublishTo "<release folder>"' in finished.stdout
    assert_untouched(project, before)


@windows_only
@pytest.mark.parametrize("code", [0, 1, 2, 3])
def test_clean_tree_pulls_main_then_runs_the_build_script(project, code) -> None:
    latest = git(project["other"], "rev-parse", "HEAD")

    finished = run(project, code=code)

    assert finished.returncode == code
    assert project["log"].read_text(encoding="ascii") == f"main {latest} ;"  # 在最新的 main 上、沒有額外參數
    assert f"Exit code {code}." in finished.stdout
    assert f"\n{code} = " in finished.stdout
    assert "Unexpected exit code" not in finished.stdout


@windows_only
@pytest.mark.parametrize("change", ["longer", "shorter"])
def test_pull_that_replaces_the_wrapper_itself_still_runs_the_build_once(project, change) -> None:
    """cmd 邊跑邊從檔案讀批次檔：pull 換掉一鍵檔本身時，不能用舊的位置讀新檔（PR #677 審查必修 1）。"""
    other = project["other"]
    wrapper = other / "scripts" / "publish_backup.cmd"
    lines = wrapper.read_bytes().split(b"\r\n")
    if change == "longer":
        lines[1:1] = [b"rem synthetic extra comment line that moves every later line further down"] * 6
    else:
        del lines[1:6]
    wrapper.write_bytes(b"\r\n".join(lines))
    git(other, "commit", "-am", f"wrapper {change}")
    git(other, "push", "origin", "main")
    latest = git(other, "rev-parse", "HEAD")

    finished = run(project, code=2)

    assert finished.returncode == 2
    assert project["log"].read_text(encoding="ascii") == f"main {latest} ;"  # 剛好呼叫一次
    assert "Exit code 2." in finished.stdout
    assert "\n2 = " in finished.stdout


@windows_only
def test_unexpected_exit_code_is_explained(project) -> None:
    finished = run(project, code=7)

    assert finished.returncode == 7
    assert "Unexpected exit code; treat it as 3" in finished.stdout


@windows_only
def test_arguments_go_to_the_build_script_without_a_release_folder(project) -> None:
    latest = git(project["other"], "rev-parse", "HEAD")

    finished = run(project, "-NoPublish", publish_dir=False)

    assert finished.returncode == 0
    assert project["log"].read_text(encoding="ascii") == f"main {latest} -NoPublish;"


@windows_only
def test_diverged_main_is_not_merged(project) -> None:
    clone = project["clone"]
    git(clone, "switch", "main")
    (clone / "local.md").write_text("local only\n", encoding="ascii")
    git(clone, "add", ".")
    git(clone, "commit", "-m", "local commit")
    local = git(clone, "rev-parse", "HEAD")

    finished = run(project)

    assert finished.returncode == 1
    assert "git pull --ff-only failed" in finished.stdout
    assert "Exit code 1." in finished.stdout
    assert "\n1 = not released or not switched" in finished.stdout
    assert not project["log"].exists()
    assert git(clone, "rev-parse", "HEAD") == local  # 沒有 merge

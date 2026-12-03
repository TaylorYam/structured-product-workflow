"""程式版本（核對紀錄用）：開發用 Git 的 HEAD，或 setup_panel.cmd 安裝時記錄的版本；啟動時比對要不要重新安裝（#628）。"""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcn_checker.version import program_commit, record_installation, reinstall_needed

OLD = "1" * 40


def test_program_commit_prefers_git_then_installed_record(tmp_path):
    local = tmp_path / ".local"
    local.mkdir()
    (local / "installed.json").write_text(json.dumps({"sha": OLD}))
    installed = tmp_path / ".venv" / "Lib" / "site-packages" / "fcn_checker"

    assert program_commit(tmp_path, package=installed) == OLD, "根目錄安裝：取安裝時記錄的 commit"
    assert program_commit(tmp_path / "elsewhere", package=installed) is None, "沒有版本紀錄時為 None"

    repo = Path(__file__).resolve().parents[2]
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode == 0 and (repo / ".git").exists():
        assert program_commit(tmp_path, package=repo / "src" / "fcn_checker") == head.stdout.strip(), "開發用 Git"


def test_installed_package_inside_a_git_checkout_uses_the_installed_record(tmp_path):
    """維護者的實際環境：專案是 Git，套件裝在 .venv 裡。commit 取安裝時記錄的版本，不是之後 git pull 的 HEAD。"""
    if shutil.which("git") is None:
        pytest.skip("沒有 git")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    local = tmp_path / ".local"
    local.mkdir()
    (local / "installed.json").write_text(json.dumps({"sha": OLD}))
    installed = tmp_path / ".venv" / "Lib" / "site-packages" / "fcn_checker"
    installed.mkdir(parents=True)
    assert program_commit(tmp_path, package=installed) == OLD


def test_invalid_installed_record_is_unknown(tmp_path):
    local = tmp_path / ".local"
    local.mkdir()
    (local / "installed.json").write_text(json.dumps({"sha": "../evil"}))
    assert program_commit(tmp_path, package=tmp_path / ".venv" / "fcn_checker") is None


def test_installation_without_git_records_unknown(tmp_path, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git not installed")

    monkeypatch.setattr(subprocess, "run", no_git)
    record_installation(tmp_path)
    assert json.loads((tmp_path / ".local" / "installed.json").read_text()) == {"sha": None}
    assert program_commit(tmp_path, package=tmp_path / ".venv" / "fcn_checker") is None


def test_installation_revision_supports_chinese_windows_path(tmp_path, monkeypatch):
    root = tmp_path / "中文安裝目錄"
    root.mkdir()

    def git(args, **kwargs):
        assert kwargs["encoding"] == "utf-8"
        return SimpleNamespace(returncode=0, stdout=str(root) if args[-1] == "--show-toplevel" else OLD)

    monkeypatch.setattr(subprocess, "run", git)
    record_installation(root)
    monkeypatch.undo()
    assert program_commit(root, package=root / ".venv" / "fcn_checker") == OLD


def git_folder(tmp_path: Path) -> str:
    """虛構的專案資料夾（Git 工作目錄、一個空 commit），回傳 HEAD。"""
    if shutil.which("git") is None:
        pytest.skip("沒有 git")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    return head.stdout.strip()


def test_reinstall_needed_after_git_pull_without_setup(tmp_path):
    head = git_folder(tmp_path)
    record_installation(tmp_path)
    assert reinstall_needed(tmp_path) is False, "剛安裝：版本相同"

    (tmp_path / ".local" / "installed.json").write_text(json.dumps({"sha": OLD}))
    assert head != OLD
    assert reinstall_needed(tmp_path) is True, "git pull 後還沒重新安裝"


@pytest.mark.parametrize("record", [None, {"sha": None}, {"sha": "../evil"}, "not json"])
def test_no_usable_installed_record_needs_no_reinstall(tmp_path, monkeypatch, record):
    if record is not None:
        (tmp_path / ".local").mkdir()
        text = record if isinstance(record, str) else json.dumps(record)
        (tmp_path / ".local" / "installed.json").write_text(text)

    def git(*args, **kwargs):
        raise AssertionError("沒有可用的安裝紀錄就不查 Git")

    monkeypatch.setattr(subprocess, "run", git)
    assert reinstall_needed(tmp_path) is False


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("git not installed"), subprocess.TimeoutExpired("git", 10)], ids=["no-git", "timeout"]
)
def test_git_unavailable_needs_no_reinstall(tmp_path, monkeypatch, failure):
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local" / "installed.json").write_text(json.dumps({"sha": OLD}))
    timeouts = []

    def git(*args, **kwargs):
        timeouts.append(kwargs.get("timeout"))
        raise failure

    monkeypatch.setattr(subprocess, "run", git)
    assert reinstall_needed(tmp_path) is False
    assert timeouts and all(timeouts), "Git 查詢有逾時"


def test_folder_that_is_not_a_git_checkout_needs_no_reinstall(tmp_path):
    """ZIP 複製的資料夾（不是 Git 工作目錄），即使有舊的安裝紀錄也不提示。"""
    if shutil.which("git") is None:
        pytest.skip("沒有 git")
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local" / "installed.json").write_text(json.dumps({"sha": OLD}))
    assert reinstall_needed(tmp_path) is False

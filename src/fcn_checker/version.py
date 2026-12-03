"""程式版本（核對紀錄用）：打包的備援核對記錄的版本、開發用 Git 工作目錄的 HEAD，或 setup_panel.cmd 安裝時記錄的版本。

更新方式：在專案資料夾 `git pull` 後重新執行 `setup_panel.cmd`（核對 ADR 0006：`docs/checker/adr/0006-panel-maintainer-only-no-self-update.md`）。
只 `git pull` 時設定檔是新的、程式還是舊的，視窗啟動時用 `reinstall_needed` 提示（#628）。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
PACKAGE_DIR = Path(__file__).resolve().parent
INSTALLED_RECORD = Path(".local") / "installed.json"  # setup_panel.cmd 安裝時記錄的版本
BUILD_INFO = "build_info.json"  # 打包的備援核對（#612）：打包指令寫在套件旁邊（`_internal\`）的版本


def git_revision(root: Path) -> str | None:
    """root 本身是 Git 工作目錄時回傳 HEAD commit；不是 Git、沒有 git 或查詢失敗時為 None。"""
    root = root.resolve()
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        repository = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            creationflags=flags,
        )
        if repository.returncode == 0 and Path(repository.stdout.strip()).resolve() == root:
            revision = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
                creationflags=flags,
            )
            if revision.returncode == 0 and SHA.fullmatch(revision.stdout.strip()):
                return revision.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def program_commit(root: Path, *, package: Path = PACKAGE_DIR) -> str | None:
    """正在執行的程式的 commit（核對紀錄用）；`package` 是 fcn_checker 套件所在資料夾。

    依序：打包的備援核對寫在套件旁邊的 build_info.json（打包時有沒 commit 的修改就不算）；開發用 Git 工作目錄
    （src/fcn_checker 的上兩層）的 HEAD；根目錄安裝時記錄的 .local/installed.json。都取不到時為 None。
    """
    built = _build_commit(package.parent / BUILD_INFO)
    if built is not None:
        return built
    revision = git_revision(package.parent.parent)
    if revision is not None:
        return revision
    return _installed_commit(root)


def reinstall_needed(root: Path) -> bool:
    """視窗啟動時用（#628）：root 安裝時記錄的 commit 和 root 現在的 Git HEAD 不同時為 True。

    表示專案資料夾 `git pull`（或切了 branch）之後還沒重新執行 `setup_panel.cmd`：設定檔是新的、程式還是舊的（#625）。
    沒有 `.local/installed.json`、記錄的是未知（ZIP 安裝）或取不到 Git 版本時為 False；不連網，Git 查詢有逾時。
    """
    installed = _installed_commit(root)
    if installed is None:
        return False
    head = git_revision(root)
    return head is not None and head != installed


def _installed_commit(root: Path) -> str | None:
    try:
        sha = json.loads((root / INSTALLED_RECORD).read_text(encoding="utf-8"))["sha"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return sha if isinstance(sha, str) and SHA.fullmatch(sha) else None


def _build_commit(path: Path) -> str | None:
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        sha, dirty = info["sha"], info.get("dirty", False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return sha if isinstance(sha, str) and SHA.fullmatch(sha) and dirty is False else None


def record_installation(root: Path) -> None:
    """setup_panel.cmd 安裝成功後記錄版本；沒有 Git（例如 ZIP 安裝）時記為未知。"""
    root = root.resolve()
    sha = git_revision(root)
    target = root / INSTALLED_RECORD
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f"installed-{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps({"sha": sha}), encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--record-installation", type=Path, required=True)
    record_installation(parser.parse_args().record_installation)

"""發佈打包好的備援核對到公槽（#612 第二步）：`sp_workflow.backup_release`。

- 新版本先複製成 `.partial` 再改名，然後才改 `current.txt`；開著舊版的人不受影響，重開就是新版。
- 只留目前與上一版；更舊的還有人開著（改名失敗）就留到下次。
- 退回：`use` 把 `current.txt` 改回公槽上已有的版本。
- 打包時有沒 commit 的修改、版本已存在、不是打包資料夾：不發佈，公槽不動。
- 啟動檔只用 ASCII（cmd 用系統字碼頁讀批次檔），找不到目前版本時結束碼 1。
發佈資料夾都在 tmp_path，不碰任何真的公槽。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sp_workflow import backup_release
from sp_workflow.backup_package import APP_NAME, BUILD_INFO
from sp_workflow.backup_release import CURRENT, LAUNCHER, ReleaseError, current_version, publish, switch, versions

OLD, PREVIOUS, NEW = "20261120-090000-aaaaaaa", "20261125-091500-bbbbbbb", "20261201-103000-ccccccc"


def build(tmp_path: Path, version: str, *, dirty: bool = False) -> Path:
    """假的打包資料夾：執行檔、`_internal\\build_info.json` 與一份設定檔。"""
    folder = tmp_path / "dist" / version / APP_NAME
    (folder / "_internal" / "config").mkdir(parents=True)
    (folder / f"{APP_NAME}.exe").write_bytes(b"MZ" + version.encode())
    (folder / "_internal" / "config" / "review_standard.toml").write_text("# 虛構\n", encoding="utf-8")
    info = {"version": version, "commit": version[-7:], "sha": version[-7:] * 5 + "abcde", "built": "x", "dirty": dirty}
    (folder / "_internal" / BUILD_INFO).write_text(json.dumps(info), encoding="utf-8")
    return folder


def published(tmp_path: Path, *names: str) -> Path:
    root = tmp_path / "公槽" / APP_NAME
    for name in names:
        publish(build(tmp_path, name), root)
    return root


def test_publish_adds_a_version_folder_switches_and_writes_the_launcher(tmp_path) -> None:
    root = tmp_path / "公槽" / APP_NAME

    receipt = publish(build(tmp_path, NEW), root)

    assert receipt.version == NEW and receipt.previous is None
    assert versions(root) == [NEW]
    assert (root / NEW / f"{APP_NAME}.exe").read_bytes() == b"MZ" + NEW.encode()
    assert (root / NEW / "_internal" / "config" / "review_standard.toml").is_file()
    assert (root / CURRENT).read_bytes() == NEW.encode() + b"\r\n"
    assert (root / LAUNCHER).read_bytes() == backup_release.LAUNCHER_TEXT.encode("ascii")
    assert not list(root.glob("*.partial")) and not list(root.glob("*.tmp"))


def test_publishing_keeps_the_previous_version_and_removes_older_ones(tmp_path) -> None:
    root = published(tmp_path, OLD, PREVIOUS)

    receipt = publish(build(tmp_path, NEW), root)

    assert (receipt.previous, receipt.removed, receipt.busy) == (PREVIOUS, [OLD], [])
    assert versions(root) == [PREVIOUS, NEW]
    assert current_version(root) == NEW
    assert receipt.lines()[0] == f"已發佈並切換到 {NEW}（上一版：{PREVIOUS}）。"


def test_an_old_version_still_open_is_kept_until_the_next_release(tmp_path, monkeypatch) -> None:
    root = published(tmp_path, OLD, PREVIOUS)
    rename = Path.rename

    def in_use(self: Path, target):
        if self.name == OLD:  # 有人開著舊版：Windows 不讓改名
            raise PermissionError(32, "另一個程式正在使用")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", in_use)
    receipt = publish(build(tmp_path, NEW), root)

    assert (receipt.removed, receipt.busy) == ([], [OLD])
    assert (root / OLD / f"{APP_NAME}.exe").is_file()  # 一個檔都沒刪
    assert current_version(root) == NEW
    assert "還有人開著、下次發佈再刪" in receipt.lines()[-1]


def test_rollback_switches_back_and_the_next_release_keeps_the_rolled_back_version(tmp_path) -> None:
    root = published(tmp_path, PREVIOUS, NEW)

    assert switch(root, PREVIOUS) == NEW
    assert current_version(root) == PREVIOUS
    newer = "20261202-080000-ddddddd"
    receipt = publish(build(tmp_path, newer), root)

    assert receipt.previous == PREVIOUS  # 退回去用的那一版留著，壞掉的那一版刪掉
    assert versions(root) == [PREVIOUS, newer]


@pytest.mark.parametrize("version", ["20261125-091500-zzzzzzz", "..", "20261299-000000-eeeeeee"])
def test_switching_to_a_missing_or_odd_version_changes_nothing(tmp_path, version) -> None:
    root = published(tmp_path, NEW)

    with pytest.raises(ReleaseError):
        switch(root, version)
    assert current_version(root) == NEW


def test_dirty_or_duplicate_builds_are_not_published(tmp_path) -> None:
    root = published(tmp_path, NEW)
    before = sorted(p.name for p in root.iterdir())

    with pytest.raises(ReleaseError, match="沒 commit"):
        publish(build(tmp_path, "20261202-080000-ddddddd", dirty=True), root)
    with pytest.raises(ReleaseError, match="已經有"):
        publish(build(tmp_path / "again", NEW), root)
    with pytest.raises(ReleaseError, match="不是打包好的備援核對"):
        publish(tmp_path / "dist", root)

    assert sorted(p.name for p in root.iterdir()) == before
    assert current_version(root) == NEW


def test_a_failed_copy_leaves_the_current_version(tmp_path, monkeypatch) -> None:
    root = published(tmp_path, NEW)

    def broken(source, target):
        Path(target).mkdir()
        raise OSError("公槽連線中斷")

    monkeypatch.setattr(shutil, "copytree", broken)
    with pytest.raises(ReleaseError, match="目前版本沒有換"):
        publish(build(tmp_path, "20261202-080000-ddddddd"), root)

    assert versions(root) == [NEW] and current_version(root) == NEW
    assert not list(root.glob("*.partial"))


def test_launcher_is_ascii_with_crlf_and_is_rewritten_only_when_changed(tmp_path) -> None:
    text = backup_release.LAUNCHER_TEXT
    text.encode("ascii")
    assert "\n" not in text.replace("\r\n", "")
    root = published(tmp_path, NEW)
    launcher = root / LAUNCHER
    stamp = launcher.stat().st_mtime_ns

    publish(build(tmp_path, "20261202-080000-ddddddd"), root)

    assert launcher.stat().st_mtime_ns == stamp


@pytest.mark.skipif(sys.platform != "win32", reason="啟動檔是 Windows 批次檔")
def test_launcher_without_a_current_version_says_so_and_fails(tmp_path) -> None:
    root = tmp_path / "公槽" / APP_NAME
    root.mkdir(parents=True)
    backup_release.write_launcher(root)

    for setup in (lambda: None, lambda: (root / CURRENT).write_text(NEW, encoding="ascii")):
        setup()
        finished = subprocess.run(
            ["cmd", "/c", str(root / LAUNCHER)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60
        )
        assert finished.returncode == 1
        assert b"current version was not found" in finished.stdout


def test_command_line_publish_use_and_list(tmp_path, capsys) -> None:
    root = tmp_path / "公槽" / APP_NAME

    assert backup_release.main(["publish", str(build(tmp_path, PREVIOUS)), "--to", str(root)]) == 0
    assert backup_release.main(["publish", str(build(tmp_path, NEW)), "--to", str(root)]) == 0
    assert backup_release.main(["use", PREVIOUS, "--to", str(root)]) == 0
    assert backup_release.main(["list", "--to", str(root)]) == 0
    assert backup_release.main(["use", "20261111-000000-fffffff", "--to", str(root)]) == 1

    out, err = capsys.readouterr()
    assert f"{PREVIOUS}  ← 目前\n{NEW}\n" in out
    assert "沒有完成" in err

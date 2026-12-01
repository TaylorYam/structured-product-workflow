"""發佈打包好的備援核對到公槽（#612 第二步）：`sp_workflow.backup_release`。

- 新版本先複製成 `.partial` 再改名，然後才改 `current.txt`；開著舊版的人不受影響，重開就是新版。
- 只留目前與上一版；更舊的還有人開著（改名失敗）就留到下次。
- 退回：`use` 把 `current.txt` 改回公槽上已有的版本。
- 只從 main 發佈：打包的 commit 不是 `origin/main` 最新的（別的 branch、本機比較新或舊）、讀不到 `origin/main`
  （`git fetch` 失敗），以及打包時有沒 commit 的修改、版本已存在、不是打包資料夾：不發佈，公槽不動。
- 啟動檔只用 ASCII（cmd 用系統字碼頁讀批次檔），找不到目前版本時結束碼 1。
發佈資料夾與 Git 倉庫都在 tmp_path，不碰任何真的公槽或遠端。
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
from sp_workflow.backup_release import (
    CURRENT,
    LAUNCHER,
    ReleaseError,
    current_version,
    origin_main,
    switch,
    versions,
)

OLD, PREVIOUS, NEW = "20261120-090000-aaaaaaa", "20261125-091500-bbbbbbb", "20261201-103000-ccccccc"


def sha_of(version: str) -> str:
    """假的打包資料夾的完整 commit（40 碼，前 7 碼同版本名稱的短 commit）。"""
    return version[-7:] * 5 + "abcde"


def publish(build: Path, root: Path, *, main_sha: str | None = None) -> backup_release.PublishReceipt:
    """發佈；沒給 `main_sha` 時當作打包的就是 origin/main 最新的 commit。"""
    if main_sha is None:
        main_sha = json.loads((build / "_internal" / BUILD_INFO).read_text(encoding="utf-8"))["sha"]
    return backup_release.publish(build, root, main_sha=main_sha)


def build(tmp_path: Path, version: str, *, dirty: bool = False) -> Path:
    """假的打包資料夾：執行檔、`_internal\\build_info.json` 與一份設定檔。"""
    folder = tmp_path / "dist" / version / APP_NAME
    (folder / "_internal" / "config").mkdir(parents=True)
    (folder / f"{APP_NAME}.exe").write_bytes(b"MZ" + version.encode())
    (folder / "_internal" / "config" / "review_standard.toml").write_text("# 虛構\n", encoding="utf-8")
    info = {"version": version, "commit": version[-7:], "sha": sha_of(version), "built": "x", "dirty": dirty}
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
        publish(tmp_path / "dist", root, main_sha=sha_of(NEW))

    assert sorted(p.name for p in root.iterdir()) == before
    assert current_version(root) == NEW


def test_only_the_latest_origin_main_is_published(tmp_path) -> None:
    root = published(tmp_path, NEW)
    branch = "20261202-080000-ddddddd"

    with pytest.raises(ReleaseError, match="只能從 main 發佈：打包的 commit 是 ddddddd，origin/main 最新的是 ccccccc"):
        publish(build(tmp_path, branch), root, main_sha=sha_of(NEW))

    assert versions(root) == [NEW] and current_version(root) == NEW
    assert not list(root.glob("*.partial"))


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(repo: Path, message: str) -> str:
    (repo / "a.txt").write_text(message, encoding="utf-8")
    git(repo, "add", "a.txt")
    git(repo, "-c", "user.name=虛構", "-c", "user.email=fake@example.invalid", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def clones(tmp_path) -> tuple[Path, Path]:
    """一個假的遠端（bare）與兩份 clone：維護者的與別人的，main 上各有同一個 commit。"""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    mine, other = tmp_path / "mine", tmp_path / "other"
    subprocess.run(["git", "init", "-q", "-b", "main", str(mine)], check=True)
    commit(mine, "第一版")
    git(mine, "remote", "add", "origin", str(remote))
    git(mine, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(remote), str(other)], check=True)
    return mine, other


def test_origin_main_fetches_before_comparing(clones) -> None:
    mine, other = clones
    assert origin_main(mine) == git(mine, "rev-parse", "HEAD")

    ahead = commit(mine, "本機還沒 push")  # 本機比 origin/main 新：不是 origin/main
    assert origin_main(mine) != ahead
    git(mine, "reset", "-q", "--hard", "HEAD~1")
    pushed = commit(other, "別人 push 的")  # 本機比 origin/main 舊：fetch 之後才看得到
    git(other, "push", "-q", "origin", "main")

    assert origin_main(mine) == pushed != git(mine, "rev-parse", "HEAD")


def test_without_origin_main_nothing_is_published(tmp_path) -> None:
    repo = tmp_path / "沒有遠端"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "第一版")

    with pytest.raises(ReleaseError, match="讀不到 origin/main"):
        origin_main(repo)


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


def test_cleanup_only_touches_folders_named_like_versions(tmp_path) -> None:
    root = published(tmp_path, OLD, PREVIOUS)
    stale_partial = root / "20261110-080000-eeeeeee.partial"  # 上次複製到一半中斷
    stale_deleting = root / "20261101-080000-fffffff.deleting"  # 上次沒刪完
    others = [root / "說明", root / "notes.deleting", root / "backup.partial", root / "20261201.partial"]
    for folder in (stale_partial, stale_deleting, *others):
        folder.mkdir()
        (folder / "x.txt").write_text("x", encoding="utf-8")

    receipt = publish(build(tmp_path, NEW), root)

    assert receipt.removed == [OLD]
    assert not stale_partial.exists() and not stale_deleting.exists()
    assert all((folder / "x.txt").is_file() for folder in others)  # 不是版本名稱的一律不碰


def test_a_failed_switch_says_the_current_version_did_not_change(tmp_path, monkeypatch) -> None:
    root = published(tmp_path, PREVIOUS)

    def refuse(source, target):
        raise PermissionError(13, "拒絕存取")

    monkeypatch.setattr(backup_release.os, "replace", refuse)
    with pytest.raises(ReleaseError) as caught:
        publish(build(tmp_path, NEW), root)

    message = str(caught.value)
    assert not caught.value.switched
    assert "目前版本沒有換" in message and f"-UseVersion {NEW}" in message
    assert current_version(root) == PREVIOUS and (root / NEW).is_dir()
    assert not list(root.glob("*.tmp"))


@pytest.mark.parametrize("step", ["write_launcher", "retire"])
def test_a_failure_after_switching_says_the_version_was_switched(tmp_path, monkeypatch, step) -> None:
    root = published(tmp_path, PREVIOUS)

    def broken(*args, **kwargs):
        raise OSError("公槽連線中斷")

    monkeypatch.setattr(backup_release, step, broken)
    with pytest.raises(ReleaseError) as caught:
        publish(build(tmp_path, NEW), root)

    assert caught.value.switched
    assert str(caught.value).startswith(f"已切換到 {NEW}，但")
    assert "沒有換" not in str(caught.value)
    assert current_version(root) == NEW


def test_command_line_exit_codes_tell_how_far_it_got(tmp_path, monkeypatch, capsys) -> None:
    root = published(tmp_path, PREVIOUS, NEW)

    def broken(*args, **kwargs):
        raise OSError("公槽連線中斷")

    monkeypatch.setattr(backup_release, "write_launcher", broken)
    assert backup_release.main(["use", PREVIOUS, "--to", str(root)]) == 2  # 已換，但啟動檔沒寫好
    assert current_version(root) == PREVIOUS
    monkeypatch.setattr(backup_release, "versions", broken)
    assert backup_release.main(["list", "--to", str(root)]) == 3  # 讀寫公槽出錯

    err = capsys.readouterr().err
    assert f"沒有全部完成：已切換到 {PREVIOUS}，但啟動檔" in err
    assert "用 list 確認目前版本" in err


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


def test_command_line_publish_use_and_list(tmp_path, capsys, monkeypatch) -> None:
    root = tmp_path / "公槽" / APP_NAME
    main_sha = iter([sha_of(PREVIOUS), sha_of(NEW), sha_of(PREVIOUS)])
    repos: list[Path] = []
    monkeypatch.setattr(backup_release, "origin_main", lambda repo: repos.append(repo) or next(main_sha))

    assert backup_release.main(["publish", str(build(tmp_path, PREVIOUS)), "--to", str(root)]) == 0
    assert backup_release.main(["publish", str(build(tmp_path, NEW)), "--to", str(root)]) == 0
    assert backup_release.main(["use", PREVIOUS, "--to", str(root)]) == 0
    assert backup_release.main(["list", "--to", str(root)]) == 0
    assert backup_release.main(["use", "20261111-000000-fffffff", "--to", str(root)]) == 1
    newer = build(tmp_path, "20261202-080000-ddddddd")  # origin/main 還是 PREVIOUS：不是 main 的最新版
    assert backup_release.main(["publish", str(newer), "--to", str(root), "--repo", str(tmp_path)]) == 1
    assert repos[-1] == tmp_path and current_version(root) == PREVIOUS

    out, err = capsys.readouterr()
    assert f"{PREVIOUS}  ← 目前\n{NEW}\n" in out
    assert "沒有完成" in err and "只能從 main 發佈" in err

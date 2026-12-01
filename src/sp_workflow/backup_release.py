"""把打包好的備援核對發佈到公槽（#612 第二步、ADR 0035）；`scripts/build_backup.ps1` 打包完呼叫，維護者也可以單獨用來退回。

公槽上的發佈資料夾（位置由維護者用參數或環境變數給，程式不寫死任何路徑）：

    <發佈資料夾>\\
        FCN備援核對.cmd          作業人員雙擊的啟動檔（固定名稱，可以在桌面建捷徑指向它）
        current.txt              目前版本的資料夾名稱（一行）
        20261201-103000-1a2b3c4\\ 一個版本一個資料夾：FCN備援核對.exe 與 _internal\\
        20261125-091500-9f8e7d6\\ 上一版，留著可以退回

- 發佈：先複製成 `<版本>.partial`，複製完才改名成 `<版本>`，再改寫 `current.txt`（先寫暫存檔再取代）。
  正在執行的檔案一個都不覆蓋：開著視窗的人繼續用舊版，重開（雙擊啟動檔）就是新版。
- 只留目前版本與上一版；更舊的先改名成 `<版本>.deleting` 再刪。還有人開著時改名會失敗，就留到下次發佈再刪。
  只動名稱符合版本格式的資料夾（`<版本>`、`<版本>.deleting`、中斷留下的 `<版本>.partial`），發佈資料夾裡的其他東西不碰。
- 退回：`use <版本>` 把 `current.txt` 改回那個資料夾（資料夾要還在、裡面要有執行檔）。
- 只從 main 發佈：發佈前 `git fetch origin main`，打包的 commit（`build_info.json` 的 `sha`）要等於 `origin/main`；
  不等於、讀不到 `origin/main`，或打包時有沒 commit 的修改（`dirty`）都不發佈，公槽不動。

用法：
    python -m sp_workflow.backup_release publish <打包資料夾> --to <發佈資料夾> [--repo <專案資料夾>]
    python -m sp_workflow.backup_release use <版本> --to <發佈資料夾>
    python -m sp_workflow.backup_release list --to <發佈資料夾>
結束碼：0 完成；1 沒做成、目前版本沒有換；2 已切換版本，但之後的步驟（寫啟動檔、刪舊版）沒做完；
3 公槽讀寫出錯、不確定做到哪裡（用 list 確認目前版本）。
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sp_workflow.backup_package import APP_NAME, BUILD_INFO, read_build_info

CURRENT = "current.txt"
LAUNCHER = f"{APP_NAME}.cmd"
PARTIAL = ".partial"  # 還在複製的版本資料夾
RETIRED = ".deleting"  # 要刪的舊版本（改名成功表示沒人在用）
VERSION = re.compile(r"\d{8}-\d{6}-[0-9a-f]{7,40}")  # 打包時間＋短 commit：名稱排序就是時間順序

# 啟動檔只用 ASCII：cmd 用系統的字碼頁讀批次檔，中文會變亂碼。開 current.txt 寫的版本資料夾裡的執行檔，參數照傳。
LAUNCHER_TEXT = "\r\n".join(
    [
        "@echo off",
        "rem FCN backup check launcher (structured-product-workflow #612).",
        "rem Starts the version folder named in current.txt. Written by sp_workflow.backup_release; do not edit.",
        "setlocal",
        'set "HERE=%~dp0"',
        'set "VERSION="',
        'if exist "%HERE%current.txt" set /p VERSION=<"%HERE%current.txt"',
        "if not defined VERSION goto missing",
        'if not exist "%HERE%%VERSION%\\" goto missing',
        'for %%F in ("%HERE%%VERSION%\\*.exe") do (',
        '    start "" "%%~fF" %*',
        "    exit /b 0",
        ")",
        ":missing",
        "echo FCN backup check: the current version was not found next to this launcher.",
        "echo Please tell the maintainer.",
        "pause",
        "exit /b 1",
        "",
    ]
)


class ReleaseError(Exception):
    """發佈或切換版本做不了（訊息給維護者看）；`switched` 表示 `current.txt` 已經換成新版本。"""

    def __init__(self, message: str, *, switched: bool = False) -> None:
        super().__init__(message)
        self.switched = switched


@dataclass
class PublishReceipt:
    version: str
    previous: str | None
    removed: list[str] = field(default_factory=list)
    busy: list[str] = field(default_factory=list)  # 還有人開著、這次沒刪的舊版本

    def lines(self) -> list[str]:
        lines = [f"已發佈並切換到 {self.version}（上一版：{self.previous or '沒有'}）。"]
        if self.removed:
            lines.append(f"刪掉更舊的版本：{'、'.join(self.removed)}")
        if self.busy:
            lines.append(f"還有人開著、下次發佈再刪：{'、'.join(self.busy)}")
        return lines


def versions(root: Path) -> list[str]:
    """發佈資料夾裡的版本資料夾名稱，由舊到新。"""
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and VERSION.fullmatch(p.name))


def current_version(root: Path) -> str | None:
    """`current.txt` 寫的版本；沒有或讀不到時為 None。"""
    try:
        text = (root / CURRENT).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def _has_executable(folder: Path) -> bool:
    return folder.is_dir() and any(p.is_file() for p in folder.glob("*.exe"))


def switch(root: Path, version: str) -> str | None:
    """把 `current.txt` 改成 `version`（先寫暫存檔再取代，啟動檔不會讀到寫一半的內容）；回傳原本的版本。"""
    if not VERSION.fullmatch(version):
        raise ReleaseError(f"版本名稱不對：{version}")
    try:
        ready = _has_executable(root / version)
    except OSError as e:
        raise ReleaseError(f"讀不到發佈資料夾裡的 {version}（{e}），目前版本沒有換。") from e
    if not ready:
        raise ReleaseError(f"發佈資料夾裡沒有 {version}（或裡面沒有執行檔）。")
    previous = current_version(root)
    temporary = root / f"{CURRENT}.{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_bytes(f"{version}\r\n".encode("ascii"))
        os.replace(temporary, root / CURRENT)
    except OSError as e:
        raise ReleaseError(f"寫不進 {CURRENT}（{e}），目前版本沒有換。") from e
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return previous


def write_launcher(root: Path) -> None:
    """寫啟動檔；內容一樣就不動（避免改到正在被執行的那一份）。"""
    path = root / LAUNCHER
    try:
        if path.read_bytes() == LAUNCHER_TEXT.encode("ascii"):
            return
    except OSError:
        pass
    temporary = root / f"{LAUNCHER}.{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_bytes(LAUNCHER_TEXT.encode("ascii"))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _leftovers(root: Path, suffix: str) -> list[Path]:
    """名稱是「版本＋suffix」的資料夾（上次沒刪完的 `.deleting`、中斷留下的 `.partial`）；其他東西不算。"""
    return [
        p
        for p in root.iterdir()
        if p.name.endswith(suffix) and VERSION.fullmatch(p.name[: -len(suffix)]) and p.is_dir()
    ]


def retire(root: Path, keep: set[str]) -> tuple[list[str], list[str]]:
    """刪掉 `keep` 以外的版本、上次沒刪完的 `<版本>.deleting` 與 `keep` 以外中斷留下的 `<版本>.partial`；
    回傳（刪掉的、還有人開著沒刪的）。名稱不符合版本格式的資料夾一律不碰。

    先改名再刪：有人正在執行那個版本時改名會失敗，就整個留著，不會刪到一半讓開著的視窗讀不到設定檔。"""
    removed: list[str] = []
    busy: list[str] = []
    for name in versions(root):
        if name in keep:
            continue
        retired = root / f"{name}{RETIRED}"
        try:
            (root / name).rename(retired)
        except OSError:
            busy.append(name)
            continue
        shutil.rmtree(retired, ignore_errors=True)  # 刪不完的下次再刪
        removed.append(name)
    for leftover in _leftovers(root, RETIRED):
        shutil.rmtree(leftover, ignore_errors=True)
    for leftover in _leftovers(root, PARTIAL):
        if leftover.name[: -len(PARTIAL)] not in keep:
            shutil.rmtree(leftover, ignore_errors=True)
    return removed, busy


def origin_main(repo: Path) -> str:
    """`git fetch origin main` 後 `origin/main` 的完整 commit；讀不到時 ReleaseError（不發佈）。"""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

    def git(*args: str) -> str:
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                creationflags=flags,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ReleaseError(f"讀不到 origin/main（git {args[0]}：{e}），不發佈。") from e
        if done.returncode != 0:
            why = (done.stderr or done.stdout).strip().splitlines()
            raise ReleaseError(f"讀不到 origin/main（git {args[0]}：{why[-1] if why else done.returncode}），不發佈。")
        return done.stdout.strip()

    git("fetch", "--quiet", "origin", "main")
    return git("rev-parse", "--verify", "origin/main^{commit}")


def publish(build: Path, root: Path, *, main_sha: str) -> PublishReceipt:
    """把打包資料夾 `build`（`dist\\FCN備援核對\\`）發佈成新版本並切換；只留目前與上一版。

    `main_sha` 是 `origin/main` 最新的 commit（`origin_main`）：打包的 commit 不是它就不發佈。"""
    info = read_build_info(build / "_internal")
    if info is None:
        raise ReleaseError(f"{build} 不是打包好的備援核對（找不到 _internal\\{BUILD_INFO}）。")
    if info.dirty:
        raise ReleaseError("打包時有沒 commit 的修改，不發佈；commit 後重新打包。")
    if info.sha != main_sha:
        raise ReleaseError(
            f"只能從 main 發佈：打包的 commit 是 {info.commit}，origin/main 最新的是 {main_sha[:7]}。"
            "切到 main、git pull 後重新打包（公槽上的目前版本沒有換）。"
        )
    if not VERSION.fullmatch(info.version):
        raise ReleaseError(f"版本名稱不對：{info.version}")
    if not _has_executable(build):
        raise ReleaseError(f"{build} 裡沒有執行檔。")
    target = root / info.version
    partial = root / f"{info.version}{PARTIAL}"
    try:
        root.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ReleaseError(f"公槽上已經有 {info.version}；重新打包會產生新的版本名稱。")
        shutil.rmtree(partial, ignore_errors=True)  # 上次複製到一半中斷
        shutil.copytree(build, partial)
        partial.rename(target)
    except OSError as e:
        shutil.rmtree(partial, ignore_errors=True)
        raise ReleaseError(f"複製到公槽失敗，目前版本沒有換：{e}") from e
    try:
        previous = switch(root, info.version)
    except ReleaseError as e:
        raise ReleaseError(f"{e} 新版本已複製到 {info.version}，可以再用 -UseVersion {info.version} 切換。") from e
    done = f"已切換到 {info.version}，"
    try:
        write_launcher(root)
    except OSError as e:
        raise ReleaseError(f"{done}但啟動檔 {LAUNCHER} 寫不進去：{e}", switched=True) from e
    try:
        removed, busy = retire(root, {info.version, *([previous] if previous else [])})
    except OSError as e:
        raise ReleaseError(f"{done}但刪舊版本時出錯（下次發佈再刪）：{e}", switched=True) from e
    return PublishReceipt(info.version, previous, removed, busy)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m sp_workflow.backup_release", description="發佈備援核對到公槽")
    commands = parser.add_subparsers(dest="command", required=True)
    publishing = commands.add_parser("publish", help="發佈打包資料夾成新版本並切換")
    publishing.add_argument("build", type=Path, help="打包資料夾（dist\\FCN備援核對）")
    publishing.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="專案資料夾（比對 origin/main；預設執行目錄）"
    )
    using = commands.add_parser("use", help="切換到公槽上已有的版本（退回）")
    using.add_argument("version")
    listing = commands.add_parser("list", help="列出公槽上的版本")
    for command in (publishing, using, listing):
        command.add_argument("--to", type=Path, required=True, help="公槽上的發佈資料夾")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "publish":
            print("\n".join(publish(args.build, args.to, main_sha=origin_main(args.repo)).lines()))
        elif args.command == "use":
            previous = switch(args.to, args.version)
            print(f"已切換到 {args.version}（原本：{previous or '沒有'}）；作業人員重開後生效。")
            try:
                write_launcher(args.to)
            except OSError as e:
                raise ReleaseError(f"已切換到 {args.version}，但啟動檔 {LAUNCHER} 寫不進去：{e}", switched=True) from e
        else:
            current = current_version(args.to)
            for name in versions(args.to):
                print(f"{name}{'  ← 目前' if name == current else ''}")
    except ReleaseError as e:
        if e.switched:
            print(f"沒有全部完成：{e}", file=sys.stderr)
            return 2
        print(f"沒有完成：{e}", file=sys.stderr)
        return 1
    except OSError as e:  # 上面沒接到的公槽讀寫錯誤：不確定做到哪裡
        print(f"沒有完成：讀寫發佈資料夾出錯（{e}）；用 list 確認目前版本。", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())

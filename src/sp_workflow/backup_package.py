"""打包後的備援核對入口（#612 第二步、ADR 0035）：`scripts/build_backup.ps1` 用這個檔案當 PyInstaller 的入口。

雙擊打包資料夾裡的執行檔（或公槽上的啟動檔 `FCN備援核對.cmd`，見 `sp_workflow.backup_release`）開備援核對視窗
（`sp_workflow.backup_app`），沒給的啟動參數由這裡補上：

- 設定檔（`--config-dir`、`--builtin-config-dir`、`--review-standard`）用打包進去的 `config/`，不看執行目錄。
- 每個人自己的資料（`--install-root`：上次選的資料夾與備援檔、視窗大小、使用紀錄、核對紀錄）放本機的
  `%APPDATA%\\FCN備援核對\\`（Roaming：登出後仍保留），公槽上的版本資料夾只讀。
- 視窗標題顯示打包的版本（`build_info.json` 的 commit 與打包時間）；核對紀錄的 `program_commit` 由
  `fcn_checker.version` 讀同一份。

另外兩個不給作業人員用的參數（放在第一個）：

- `--word-worker <jobs.json> <result.json> <word_pid.txt>`：Word 轉 PDF 子程式。打包後沒有 `python -m`，
  `sp_workflow.conversion` 改用執行檔本身加這個參數另開子程式。
- `--check-backup <備援檔> <PDF…> --trades <交易明細檔> --orders <起單建檔檔> --price-folder <價格檔資料夾>
  --out <資料夾> [--install-root <資料夾>]`：用打包進去的設定檔跑一次備援核對並存
  核對結果檔（同 `fcn-batch --backup`）；核對紀錄同視窗，寫在 `--install-root`（預設 `%APPDATA%\\FCN備援核對`）的
  `runtime/核對紀錄/`，不寫執行目錄。維護者確認打包沒漏掉設定檔或資料檔用，結束碼同 `fcn-batch`。
- `--check-imports`：載入 `HIDDEN_IMPORTS` 列的模組，都載得到結束碼 0，少了任何一個 1。打包指令打包完先跑這一步，
  少了模組就不發佈（#632）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sp_workflow.conversion import FROZEN_WORKER_FLAG

APP_NAME = "FCN備援核對"  # 本機使用者資料夾、打包資料夾與執行檔的名稱
BUILD_INFO = "build_info.json"  # 打包指令寫在打包資料夾（`_internal\`）的版本資訊
CHECK_BACKUP = "--check-backup"
CHECK_IMPORTS = "--check-imports"
# PyInstaller 看不到、要在打包指令用 `--hidden-import` 補上的模組（#632）。`scripts/build_backup.ps1` 要逐一列出，
# 測試會比對兩邊。
# - win32timezone：寄信草稿把日期以帶時區的 datetime 寫進 Excel 儲存格（`mail_drafts._excel_date`），
#   pywin32 這時才在 C 程式裡 import 它；漏了就每一列都「建立草稿失敗：No module named 'win32timezone'」。
HIDDEN_IMPORTS = ("win32timezone",)


@dataclass(frozen=True)
class BuildInfo:
    """打包的版本：`commit` 是短 commit，`sha` 是完整 commit，`dirty` 表示打包時有沒 commit 的修改。"""

    version: str
    commit: str
    sha: str
    built: str
    dirty: bool = False

    @property
    def label(self) -> str:
        """視窗標題顯示的版本，例：「版本 1a2b3c4（打包 2026-12-01 10:30）」。"""
        mark = "＋未 commit 修改" if self.dirty else ""
        return f"版本 {self.commit}{mark}（打包 {self.built}）"


def bundle_root() -> Path:
    """打包後是 PyInstaller 放資料檔的資料夾（`_internal\\`）；用原始碼執行時是專案根目錄。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def read_build_info(root: Path) -> BuildInfo | None:
    """讀 `root/build_info.json`；不是打包版本（沒有這個檔）或格式不對時為 None。"""
    try:
        data = json.loads((root / BUILD_INFO).read_text(encoding="utf-8"))
        info = BuildInfo(
            version=str(data["version"]),
            commit=str(data["commit"]),
            sha=str(data["sha"]),
            built=str(data["built"]),
            dirty=bool(data.get("dirty", False)),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return info


def default_install_root(environ: Mapping[str, str] = os.environ) -> Path:
    """每個人自己的資料夾：`%APPDATA%\\FCN備援核對`（Roaming，登出後不會被清掉）；沒有 APPDATA 時放使用者家目錄底下。"""
    base = environ.get("APPDATA")
    return (Path(base) if base else Path.home() / "AppData" / "Roaming") / APP_NAME


def packaged_argv(argv: Sequence[str], bundle: Path, environ: Mapping[str, str] = os.environ) -> list[str]:
    """補上沒給的啟動參數：設定檔用打包進去的 `config/`，`--install-root` 用本機使用者資料夾。給了的照用。"""
    config = bundle / "config"
    defaults = {
        "--config-dir": config,
        "--builtin-config-dir": config,
        "--review-standard": config / "review_standard.toml",
        "--install-root": default_install_root(environ),
    }
    given = {arg.split("=", 1)[0] for arg in argv if arg.startswith("--")}
    added = [part for flag, value in defaults.items() if flag not in given for part in (flag, str(value))]
    return [*added, *argv]


def bundled_config(bundle: Path):
    """打包進去的設定檔位置（同視窗：`config/` 有的就用，審查標準固定用它）。"""
    from fcn_checker.check_config import REVIEW_STANDARD_FILE, ConfigPaths

    config = bundle / "config"
    return ConfigPaths.with_fallback(config / REVIEW_STANDARD_FILE, config, config)


def check_backup(argv: Sequence[str], bundle: Path) -> int:
    """`--check-backup`：用打包進去的設定檔從備援檔核對一批 PDF 並存核對結果檔；結束碼同 `fcn-batch`。"""
    from fcn_checker.cli import EXIT
    from fcn_checker.ingestion import IngestionError
    from fcn_checker.saving import run_batch
    from fcn_checker.schema import CheckStatus
    from sp_workflow.backup_source import BackupSource

    parser = argparse.ArgumentParser(prog=f"{APP_NAME} {CHECK_BACKUP}")
    parser.add_argument("backup", type=Path, help="備援檔")
    parser.add_argument("pdfs", type=Path, nargs="+", help="說明書與投資人須知 PDF")
    parser.add_argument(
        "--trades", type=Path, required=True, help="交易明細檔（備援視窗存進批次資料夾的貼上內容，#683）"
    )
    parser.add_argument(
        "--orders", type=Path, required=True, help="起單建檔檔（備援視窗存進批次資料夾的貼上內容，#683）"
    )
    parser.add_argument(
        "--price-folder", type=Path, required=True, help="價格檔資料夾（每日價格檔 YYYYMMDD.xlsx，#682）"
    )
    parser.add_argument("--out", type=Path, required=True, help="核對結果檔存在這個資料夾")
    parser.add_argument(
        "--install-root", type=Path, default=None, help="核對紀錄寫在它底下的 runtime/核對紀錄（預設同視窗）"
    )
    args = parser.parse_args(list(argv))
    root = args.install_root or default_install_root()
    paths = bundled_config(bundle)
    try:
        config = paths.load()
        source = BackupSource(args.backup, args.trades, args.orders, args.price_folder, paths).conditions(
            args.pdfs, config.reference_format
        )
    except IngestionError:  # 設定檔、備援檔或貼上檔有問題：整批錯誤
        return EXIT[CheckStatus.ERROR]
    outcome, receipt = run_batch(config, source, args.pdfs, args.out, root=root)
    return EXIT[receipt.status]


def check_imports(names: Sequence[str] = HIDDEN_IMPORTS) -> int:
    """`--check-imports`：`names` 的模組都載得到為 0，少了任何一個為 1（打包的執行檔沒有主控台，只看結束碼）。"""
    import importlib

    for name in names:
        try:
            importlib.import_module(name)
        except ImportError:
            return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """打包執行檔的入口：依第一個參數分給 Word 轉檔子程式、打包驗證或備援核對視窗。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == [FROZEN_WORKER_FLAG]:
        from sp_workflow import word_worker

        return word_worker.main(args[1:])
    if args[:1] == [CHECK_IMPORTS]:
        return check_imports(HIDDEN_IMPORTS)
    bundle = bundle_root()
    if args[:1] == [CHECK_BACKUP]:
        return check_backup(args[1:], bundle)
    from sp_workflow import backup_app

    info = read_build_info(bundle)
    backup_app.main(packaged_argv(args, bundle), version=info.label if info is not None else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())

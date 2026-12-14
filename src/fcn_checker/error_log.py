"""非預期錯誤的本機紀錄（#627）：視窗的背景工作與 `fcn-batch` 出了非預期錯誤時，把完整的錯誤追蹤（traceback）記在本機。

畫面上的錯訊只有一行，維護的人事後靠這份紀錄找出是哪一行程式出錯（#625 就是因為沒有 traceback 查了很久）。

- 核對頁（`CheckTab`）與 `fcn-batch` 各自拿一個 `ErrorLog` 直接記。
- 其他分頁與子視窗（#720）：視窗啟動時（`spw-panel`、`spw-backup` 的 `main`）用 `install` 把核對頁那一個裝成全程式共用的紀錄，
  `sp_workflow.tabs.base.ActionRunner` 與吞掉程式錯誤的視窗動作（`sp_workflow.window_actions` 的比價、自動拆股登記）
  用 `report` 記到這裡；沒裝時（測試、只呼叫 function 的程式）`report` 什麼都不做。背景執行緒也可以呼叫。
- 只記非預期錯誤：`IngestionError`、`OperatorError` 這類給作業人員看的錯誤由呼叫端先接走，不會進來。
- 存在 `.local/errors/YYYY-MM-DD.jsonl`（跟使用紀錄 `.local/usage/` 同一層），一行一筆：時間（`time`）、哪個動作（`action`，
  例：「載入預覽」「fcn-batch」）、例外類型（`type`）、訊息（`message`）、traceback（`traceback`）、
  程式版本（`program_commit`，同核對紀錄，取不到時為 null；第一次記錄時查一次後沿用，免得每筆都在主執行緒跑 git）。
- 隱私比照使用紀錄（`sp_workflow.usage_log`、#560）：動作名稱、訊息與 traceback 裡的 TDCC（連續 6 位以上的數字）寫入前換成「＊」，
  使用者家目錄換成「~」（路徑裡不留 Windows 使用者名稱）；不記檔案內容，traceback 也不含變數的值。
- 寫不進去（資料夾唯讀、磁碟滿）或組紀錄時出錯一律略過，`record` 回傳 False；不能讓畫面另跳錯誤或擋住原本的錯訊。
"""

from __future__ import annotations

import json
import re
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .version import program_commit

FOLDER_NAME = "errors"
ERRORS_FOLDER = Path(".local") / FOLDER_NAME  # 根目錄底下
SAVED_HINT = "詳細錯誤已記在 .local/errors"  # 記好時接在畫面錯訊後面
TDCC_MASK = "＊"  # 同使用紀錄
_TDCC = re.compile(r"\d{6,}")


class ErrorLog:
    """一天一個 jsonl 檔；`root` 是根目錄，用來查程式版本（同核對紀錄的 `program_commit`）。"""

    def __init__(self, folder: Path, root: Path, clock: Callable[[], datetime] = datetime.now) -> None:
        self.folder = folder
        self.root = root
        self.clock = clock
        self._commit: tuple[str | None] | None = None  # 查過的程式版本（查到 None 也記住）

    def record(self, action: str, error: BaseException) -> bool:
        """記一筆 `action` 時發生的 `error`；記好回傳 True，記不了回傳 False（不丟例外）。"""
        try:
            now = self.clock()
            entry = {
                "time": now.isoformat(timespec="seconds"),
                "action": masked(action),
                "type": type(error).__name__,
                "message": masked(str(error)),
                "traceback": masked("".join(traceback.format_exception(error))),
                "program_commit": self._program_commit(),
            }
            self.folder.mkdir(parents=True, exist_ok=True)
            with (self.folder / f"{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001 — 紀錄只是輔助，不能另外出錯
            return False
        return True

    def _program_commit(self) -> str | None:
        if self._commit is None:
            self._commit = (program_commit(self.root),)
        return self._commit[0]


def masked(text: str) -> str:
    """使用者家目錄換成「~」（正斜線、反斜線都算）、TDCC 換成「＊」。"""
    home = str(Path.home()).rstrip("\\/")
    if len(home) > 2:  # 家目錄是磁碟根目錄（「C:\\」「/」）時不換
        pattern = r"[\\/]".join(re.escape(part) for part in re.split(r"[\\/]", home))
        text = re.sub(pattern, "~", text, flags=re.IGNORECASE)
    return _TDCC.sub(TDCC_MASK, text)


_installed: ErrorLog | None = None  # `install` 裝上的全程式共用紀錄（#720）


def install(log: ErrorLog | None) -> None:
    """把 `log` 裝成全程式共用的紀錄（視窗的 `main` 呼叫一次）；None 拿掉（測試用）。"""
    global _installed
    _installed = log


def report(action: str, error: BaseException) -> bool:
    """記到 `install` 裝上的紀錄；記好回傳 True，沒裝或記不了回傳 False（不丟例外）。"""
    log = _installed
    return log is not None and log.record(action, error)

"""各步驟共用的小工具（#139）：檔案與位元組的 SHA-256、寫一張簡單的 Excel 表。

簡單的表：第 1 列粗體表頭、凍結第一列，欄寬與格子格式由呼叫端決定；存檔時先寫暫存檔再換名，
寫不進去時丟 `OSError`、暫存檔刪掉、原本的同名檔不動。核對結果檔與回報包的 Excel 有自己的版面，不用這裡。
給作業人員看的「檔案寫不進去」是 `FileWriteError`（#207，例：`import_run.error_book`）；讀的那一邊是 `FileReadError`：
Excel 工作簿一律用 `open_workbook` 開，讀不了的原因（鎖住、不存在、壞檔、不是 Excel）只在這裡決定用語（#719）。
`save_rows`：值照資料庫型別寫成一張有篩選的表，出場清單匯出用（#204 從 `product_export` 搬來；商品條件與進度的匯出已拿掉，#558）。
自己排版的匯出（例：商品總表，#291）用 `excel_value`、`text_cell` 寫值，`save_export` 存檔。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from sp_workflow.database import OperatorError

MAX_WIDTH = 40  # `save_rows` 的欄寬上限
NOT_EXCEL = "不是 Excel 檔或檔案已損壞"  # 讀 Excel 檔失敗、又不是 OSError 時的原因（#697）
UNOPENABLE = "檔案打不開"  # OSError 沒有系統原因時（#697）


class FileWriteError(OperatorError):
    """檔案寫不進去（#207）；訊息是給作業人員看的中文，`path` 是那個檔，`error` 是原本的 `OSError`。"""

    def __init__(self, message: str, path: Path, error: OSError) -> None:
        super().__init__(message)
        self.path = path
        self.error = error


class FileReadError(OperatorError):
    """檔案讀不了（#719，`FileWriteError` 的讀取版）；由 `read_error` 組。

    訊息是「讀不到<名稱>：<檔>（<原因>）」，`<檔>` 是完整路徑或只寫檔名（`full_path`）；`brief` 一律只寫檔名。
    `reason` 是括號裡的原因（`read_reason`），`path` 是那個檔，`error` 是原本的例外。只說問題、不說後果：
    各流程接住後換成自己的錯誤類別（`DailyImportError`、`ReturnError`…），自己接上後果（例：「，整份不處理」）。"""

    def __init__(self, message: str, brief: str, path: Path, reason: str, error: BaseException) -> None:
        super().__init__(message)
        self.brief = brief
        self.path = path
        self.reason = reason
        self.error = error


def system_reason(exc: OSError, fallback: str = UNOPENABLE) -> str:
    """`OSError` 給作業人員看的原因：系統原因（`strerror`：被鎖住、不存在、權限不足…）；沒有時寫 `fallback`，
    不寫例外類別名（#719）。"""
    return exc.strerror or fallback


def read_reason(exc: BaseException) -> str:
    """讀檔失敗的原因：`OSError` 照 `system_reason`；其他都當壞檔或不是 Excel（openpyxl 丟的例外型別不固定：
    `BadZipFile`、`InvalidFileException`、`KeyError`…，例外名稱與原文作業人員看不懂，#697）。"""
    return system_reason(exc) if isinstance(exc, OSError) else NOT_EXCEL


def read_error(path: Path, label: str, exc: BaseException, *, full_path: bool = False) -> FileReadError:
    """`path`（作業人員叫它 `label`，例：「準備清單」）讀不了時給作業人員看的錯誤。`full_path=False` 只寫檔名
    （備援視窗與原本就只寫檔名的流程）；正式流程原本印完整路徑的照舊傳 True。"""
    reason = read_reason(exc)
    brief = f"讀不到{label}：{path.name}（{reason}）"
    message = f"讀不到{label}：{path}（{reason}）" if full_path else brief
    return FileReadError(message, brief, path, reason, exc)


def open_workbook(
    path: Path, label: str, *, full_path: bool = False, read_only: bool = False, data_only: bool = False
) -> openpyxl.Workbook:
    """開一份 Excel 工作簿（`openpyxl.load_workbook`，`read_only`、`data_only` 照傳）；讀不了時丟 `FileReadError`
    （`read_error`：鎖住、不存在寫系統原因，壞檔、不是 Excel 寫「不是 Excel 檔或檔案已損壞」）。
    `src/sp_workflow/` 讀 Excel 工作簿都經過這裡（#719）。"""
    try:
        return openpyxl.load_workbook(path, read_only=read_only, data_only=data_only)
    except Exception as exc:  # openpyxl 對壞檔丟的例外型別不固定
        raise read_error(Path(path), label, exc, full_path=full_path) from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def tdcc_as_text(cell: Cell) -> None:
    """第 1 欄（TDCC）存成文字格式，保留前導零。"""
    if cell.column == 1:
        cell.number_format = "@"


def table_book(
    title: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[object]],
    *,
    widths: Sequence[float] = (),
    style: Callable[[Cell], None] | None = None,
    auto_filter: bool = False,
) -> openpyxl.Workbook:
    """一張工作表（`title`）的活頁簿：粗體表頭、每列寫完交給 `style` 設格式、依序設欄寬、凍結第一列。"""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title
    sheet.append(list(headers))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append(list(row))
        if style is not None:
            for cell in sheet[sheet.max_row]:
                style(cell)
    for i, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    sheet.freeze_panes = "A2"
    if auto_filter:
        sheet.auto_filter.ref = sheet.dimensions
    return book


def save_book(
    book: openpyxl.Workbook, path: Path, *, overwrite: bool = True, finish: Callable[[Path], None] | None = None
) -> None:
    """先寫 `<檔名>.tmp` 再換名。`overwrite=False` 時同名檔已存在就失敗（Windows 的 `os.rename`），不覆蓋。
    `finish` 在換名前處理暫存檔（例：補動態陣列中繼資料，#293）。"""
    temp = path.with_name(path.name + ".tmp")
    try:
        book.save(temp)
        if finish is not None:
            finish(temp)
        if overwrite:
            temp.replace(path)
        else:
            os.rename(temp, path)
    finally:
        temp.unlink(missing_ok=True)  # 換名成功時已經不在


def excel_value(value: object) -> object:
    """資料庫的值 → 寫進 Excel 的值。"""
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    return value


def save_rows(path: Path, title: str, columns: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    """一張工作表（`title`）：第 1 列粗體欄名、凍結窗格、自動篩選、欄寬依內容；值照型別寫入（有時區的時間換成本機
    時間、Excel 不收的控制字元拿掉、文字不當公式）。先寫暫存檔再換名；寫不進去時丟 `FileWriteError`。
    商品匯出、進度與出場清單匯出共用（#156、#204）。
    """
    values = [[excel_value(value) for value in row] for row in rows]
    widths = [len(name) for name in columns]
    for row in values:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], len(str(value or "")))
    book = table_book(
        title,
        columns,
        values,
        widths=[min(width + 2, MAX_WIDTH) for width in widths],
        style=text_cell,
        auto_filter=True,
    )
    save_export(book, path)


def save_export(book: openpyxl.Workbook, path: Path, *, finish: Callable[[Path], None] | None = None) -> None:
    """匯出檔存檔（`save_book`）；寫不進去時丟給作業人員看的 `FileWriteError`。"""
    try:
        save_book(book, path, finish=finish)
    except OSError as exc:
        raise FileWriteError(
            f"寫不進 {path}：{exc.strerror or exc}。同名檔開在 Excel 時請先關掉，或換一個檔名再匯出。", path, exc
        ) from exc


def text_cell(cell: Cell) -> None:
    if isinstance(cell.value, str):
        cell.data_type = "s"  # 「=」開頭的文字照文字寫，不當公式
        cell.number_format = "@"  # TDCC 等文字保留前導零

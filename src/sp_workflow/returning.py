"""放回資料夾：把批次資料夾的 `<TDCC>_TS.pdf`、`<TDCC>_IIS.pdf` 複製回各自的商品資料夾（#5、#9、#17）。

對外是 `return_to_folders`，以及回填通用直接寫回通用工作簿（#691）取這批 TDCC 用的 `batch_tdccs`。依據是核對工具存下的核對結果檔：
- 「回填後」工作表 `TS/IIS完成檢核` 為 `V` 的商品（說明書與投資人須知都通過或人工放行）用標準檔名放回；
- 「錯誤清單」上的 PDF（沒通過、也沒人工放行）檔名加 `_待確認` 放回，同商品通過的那份仍用標準檔名；
- 核對結果檔裡沒出現的商品（還沒核對）不放回。
這次新放回了 `_待確認` 檔，或同一版重複核對而錯訊和最新一份錯訊檔不同時，另在商品資料夾寫一份
`<TDCC>_錯誤訊息_<日期時間>.xlsx`（一條錯訊一列，附錯誤清單的 PDF 頁碼與應改為，#19、#23、#343）。
放回標準檔名時，商品資料夾若還有同種的舊 `_待確認` 檔或舊錯訊檔，只提醒、不刪。
目的地取準備清單記的商品資料夾；放回前重算指紋，和準備清單不符就不放。
商品資料夾已有同名檔：內容相同算已在，內容不同不覆蓋、整個商品不放回。一個商品的兩份要嘛都處理、要嘛都不動。
只複製；批次資料夾與準備清單不改。核對結果檔格式以 fcn-term-sheet-checker 現行版本為準（觀察基準 `34837cd`）。
"""

from __future__ import annotations

import datetime as dt
import math
import os
import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment

from sp_workflow import import_run
from sp_workflow.database import OperatorError
from sp_workflow.documents import DocKind, content_key
from sp_workflow.file_tools import FileWriteError, save_book, sha256_file, table_book, tdcc_as_text
from sp_workflow.preparation import LIST_NAME, PENDING_SUFFIX, PREPARED
from sp_workflow.sheet_cells import TDCC_DIGITS

RETURNED = "已放回"
ALREADY_THERE = "已在"
NOT_RETURNED = "不放回"
PENDING_RETURNED = f"{RETURNED}（待確認）"
PENDING_ALREADY_THERE = f"{ALREADY_THERE}（待確認）"

_PREP_COLUMNS = ("TDCC", "種類", "商品資料夾", "輸出檔名", "SHA-256", "狀態")  # 讀準備清單用到的欄

RESULT_SHEET = "回填後"
RESULT_HEADER_ROW = 2
RESULT_TDCC_COLUMN = "TDCC Code"
RESULT_CHECKED_COLUMN = "TS/IIS完成檢核"
RESULT_CHECKED_VALUE = "V"
ERROR_SHEET = "錯誤清單"
ERROR_HEADER_ROW = 1
ERROR_TDCC_COLUMN = "TDCC Code"
ERROR_PDF_COLUMN = "PDF 檔名"
ERROR_MESSAGE_COLUMN = "錯訊"
ERROR_PAGES_COLUMN = "PDF 頁碼"  # 核對工具 acb5dbd（#350）起才有；舊格式沒有這欄也能讀（#25）
ERROR_FIX_COLUMN = "應改為"  # #339 起才有；舊格式沒有這欄也能讀（#343）

NOT_CHECKED_REASON = "核對結果檔沒有這個商品（還沒核對）"
NOT_EXCEL = "不是 Excel 檔或檔案已損壞"  # 讀 Excel 檔失敗、又不是 OSError 時的原因（#697）
UNOPENABLE = "檔案打不開"  # OSError 沒有系統原因時（#697）
_TEMP_SUFFIX = ".spw-tmp"  # 放回時先寫成暫存名，確認指紋後才改成正式檔名

# 放回清單的欄（欄名, 欄寬）
LIST_COLUMNS = (("TDCC", 15), ("TS", 10), ("IIS", 10), ("原因", 80))
ERROR_BOOK_MARK = "_錯誤訊息_"  # 錯訊檔名：<TDCC>_錯誤訊息_<YYYYMMDD-HHMMSS>.xlsx
# 錯訊檔的欄（欄名, 欄寬）
ERROR_BOOK_COLUMNS = (("TDCC", 15), ("種類", 6), ("放回檔名", 28), ("PDF 頁碼", 10), ("錯訊", 100), ("應改為", 60))


class _ErrorLine(NamedTuple):
    """錯誤清單上的一條錯訊與它的 PDF 頁碼（文字，例：`9`、`9、10`；沒有頁碼時空白）及應改為（沒有時空白）。"""

    pages: str
    message: str
    fix: str = ""

    def text(self) -> str:
        return f"{self.message}（第 {self.pages} 頁）" if self.pages else self.message


class ReturnError(OperatorError):
    """整批無法放回（核對結果檔或準備清單有問題）；訊息是給作業人員看的中文。

    `brief` 是同一件事、只寫檔名不寫完整路徑的說法（備援視窗的回填通用用，#694）；讀準備清單（`batch_tdccs`）的
    每個錯誤都有，其他是 None。"""

    def __init__(self, message: str, brief: str | None = None) -> None:
        super().__init__(message)
        self.brief = brief


@dataclass(frozen=True)
class ReturnOutcome:
    tdcc: str
    ts: str
    iis: str
    reason: str = ""

    @property
    def blocked(self) -> bool:
        """這個商品沒有放回。"""
        return NOT_RETURNED in (self.ts, self.iis)

    @property
    def pending(self) -> bool:
        """有一份以 `_待確認` 檔名放回（或已在）。"""
        return any(s in (PENDING_RETURNED, PENDING_ALREADY_THERE) for s in (self.ts, self.iis))


@dataclass(frozen=True)
class ReturnReceipt:
    list_path: Path
    outcomes: tuple[ReturnOutcome, ...]


@dataclass(frozen=True)
class _Prepared:
    """準備清單上一個商品的一種文件。"""

    kind: DocKind
    folder: Path
    output_name: str
    sha256: str


def return_to_folders(batch_dir: Path, result_file: Path, *, now: dt.datetime | None = None) -> ReturnReceipt:
    """放回核對過的商品；回傳放回清單路徑與逐商品結果。

    依序列「回填後」的商品、錯誤清單的商品，再列這批已準備、但核對結果檔沒有的商品（還沒核對，不放回）。
    """
    prepared, skipped = _read_preparation_list(batch_dir / LIST_NAME)
    passed, all_failed = _read_result(result_file)
    failed = {t: msgs for t, msgs in all_failed.items() if t not in passed}  # 兩張表都有時以回填後為準
    stamp = f"{(now or dt.datetime.now()):%Y%m%d-%H%M%S}"  # 放回清單與錯訊檔用同一個時間戳
    list_path = batch_dir / f"放回清單_{stamp}.xlsx"
    if list_path.exists():
        raise ReturnError(f"放回清單已存在：{list_path}")

    outcomes = []
    for tdcc in [*passed, *failed]:
        if tdcc in prepared:
            outcomes.append(_return_product(tdcc, prepared[tdcc], batch_dir, failed.get(tdcc, {}), stamp))
        else:
            reason = "準備時已跳過這個商品" if tdcc in skipped else "這批準備清單沒有這個商品"
            outcomes.append(ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, reason))
    for tdcc in prepared:
        if tdcc not in passed and tdcc not in failed:
            outcomes.append(ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, NOT_CHECKED_REASON))
    try:
        _write_list(list_path, outcomes)
    except OSError as exc:
        returned = sum(any(s.startswith(RETURNED) for s in (o.ts, o.iis)) for o in outcomes)
        raise ReturnError(f"已放回 {returned} 個商品，但放回清單寫不進去：{list_path}（{exc}）") from None
    return ReturnReceipt(list_path, tuple(outcomes))


def batch_tdccs(batch_dir: Path) -> list[str]:
    """這批準備清單上的 TDCC（已準備的依清單順序，再來是準備時跳過的），不重複；回填通用直接寫回通用工作簿用（#691）。
    找不到或讀不了準備清單時丟 `ReturnError`。"""
    prepared, skipped = _read_preparation_list(batch_dir / LIST_NAME)
    return [tdcc for tdcc in dict.fromkeys([*prepared, *sorted(skipped)]) if tdcc]


def _read_preparation_list(path: Path) -> tuple[dict[str, dict[DocKind, _Prepared]], set[str]]:
    """準備清單上已準備的商品（兩種文件都在），以及準備時跳過的 TDCC。"""
    if not path.is_file():
        raise ReturnError(f"批次資料夾裡找不到準備清單：{path}", f"批次資料夾裡找不到準備清單：{path.name}")
    rows = _read_rows(path, None, "準備清單")
    if not rows:
        raise ReturnError(f"準備清單是空的：{path}", f"準備清單是空的：{path.name}")
    header = [str(h) if h is not None else "" for h in rows[0]]
    missing = [c for c in _PREP_COLUMNS if c not in header]
    if missing:
        lacks = f"準備清單少了欄：{'、'.join(missing)}"
        raise ReturnError(f"{lacks}（{path}）", f"{lacks}（{path.name}）")
    prepared: dict[str, dict[DocKind, _Prepared]] = {}
    skipped: set[str] = set()
    for row_number, row in enumerate(rows[1:], start=2):
        record = dict(zip(header, row, strict=False))
        tdcc = str(record["TDCC"] or "")
        if record["狀態"] != PREPARED:
            skipped.add(tdcc)
            continue
        try:
            kind = DocKind(record["種類"])
        except ValueError:
            wrong = f"準備清單第 {row_number} 列的種類看不懂：{record['種類']}"
            raise ReturnError(f"{wrong}（{path}）", f"{wrong}（{path.name}）") from None
        if not all(record[c] for c in ("商品資料夾", "輸出檔名", "SHA-256")):
            lacks = f"準備清單第 {row_number} 列缺少商品資料夾、輸出檔名或 SHA-256"
            raise ReturnError(f"{lacks}（{path}）", f"{lacks}（{path.name}）")
        prepared.setdefault(tdcc, {})[kind] = _Prepared(
            kind, Path(str(record["商品資料夾"])), str(record["輸出檔名"]), str(record["SHA-256"])
        )
    complete = {tdcc: docs for tdcc, docs in prepared.items() if set(docs) == set(DocKind)}
    return complete, skipped


def _read_result(path: Path) -> tuple[list[str], dict[str, dict[str, tuple[_ErrorLine, ...]]]]:
    """讀核對結果檔（開一次）：「回填後」打 V 的 TDCC（去重、保留順序），以及「錯誤清單」{TDCC: {PDF 檔名: 各條錯訊}}。

    錯誤清單現行格式一條錯訊一列（同一份 PDF 多列，依序累積）；舊格式一份 PDF 一列、多條錯訊換行寫在同一格，也照樣拆開。
    """
    backfill, errors = _read_sheets(path, (RESULT_SHEET, ERROR_SHEET), "核對結果檔")
    rows, (tdcc_col, checked_col) = _columns(
        backfill, RESULT_SHEET, RESULT_HEADER_ROW, (RESULT_TDCC_COLUMN, RESULT_CHECKED_COLUMN)
    )
    passed = [
        _normalize_tdcc(row[tdcc_col]) for row in rows if str(row[checked_col] or "").strip() == RESULT_CHECKED_VALUE
    ]
    rows, (code_col, pdf_col, message_col, pages_col, fix_col) = _columns(
        errors,
        ERROR_SHEET,
        ERROR_HEADER_ROW,
        (ERROR_TDCC_COLUMN, ERROR_PDF_COLUMN, ERROR_MESSAGE_COLUMN),
        optional=(ERROR_PAGES_COLUMN, ERROR_FIX_COLUMN),
    )
    failed: dict[str, dict[str, list[_ErrorLine]]] = {}
    for row in rows:
        tdcc, name = _normalize_tdcc(row[code_col]), str(row[pdf_col] or "").strip()
        if tdcc and name:
            lines = failed.setdefault(tdcc, {}).setdefault(name, [])  # 錯訊空白的列：PDF 仍算在錯誤清單上
            pages, fix = _page_text(_cell(row, pages_col)), str(_cell(row, fix_col) or "").strip()
            for line in str(row[message_col] or "").splitlines():  # 舊格式：多條錯訊在同一格換行（沒有應改為欄）
                if line.strip():
                    lines.append(_ErrorLine(pages, line.strip(), fix))
    passed_tdccs = list(dict.fromkeys(t for t in passed if t))
    return passed_tdccs, {t: {n: tuple(lines) for n, lines in docs.items()} for t, docs in failed.items()}


def _page_text(value: object) -> str:
    """PDF 頁碼欄：一頁是數字、多頁是「9、10」，一律轉成文字；空白回傳空字串。"""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return str(int(value)) if value.is_integer() else str(value)
    return str(value).strip()


def _columns(
    rows: list[tuple], sheet: str, header_row: int, required: tuple[str, ...], optional: tuple[str, ...] = ()
) -> tuple[list[tuple], list[int | None]]:
    """表頭在第 header_row 列的工作表：回傳表頭以下、必要欄都有值位的列，以及必要欄、選填欄的位置。

    缺必要欄時整批停止；選填欄沒有時位置為 None，列太短時讀到的值也當成空白（見 `_cell`）。
    """
    rows = rows[header_row - 1 :]
    header = [str(h).strip() if h is not None else "" for h in (rows[0] if rows else ())]
    missing = [c for c in required if c not in header]
    if missing:
        raise ReturnError(f"核對結果檔「{sheet}」第 {header_row} 列找不到欄：{'、'.join(missing)}")
    indices = [header.index(c) for c in required]
    data = [row for row in rows[1:] if len(row) > max(indices)]
    return data, [*indices, *(header.index(c) if c in header else None for c in optional)]


def _cell(row: tuple, index: int | None) -> object:
    """選填欄的值：沒有這欄或這列比較短時為 None。"""
    return row[index] if index is not None and index < len(row) else None


def _pending_name(output_name: str) -> str:
    """`<TDCC>_TS.pdf` → `<TDCC>_TS_待確認.pdf`。"""
    path = Path(output_name)
    return f"{path.stem}{PENDING_SUFFIX}{path.suffix}"


def _read_rows(path: Path, sheet: str | None, label: str) -> list[tuple]:
    """讀一張工作表的所有列（sheet 為 None 時讀第一張）。"""
    [rows] = _read_sheets(path, (sheet,), label)
    return rows


def _read_sheets(path: Path, sheets: tuple[str | None, ...], label: str) -> list[list[tuple]]:
    """一次讀幾張工作表的所有列（None 表示第一張），讀完就關檔，不鎖住檔案。"""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except OSError as exc:  # 權限不足、檔案被占用等：原文帶完整路徑，只寫檔名時改寫系統原因
        why = exc.strerror or UNOPENABLE
        raise ReturnError(f"讀不到{label}：{path}（{exc}）", f"讀不到{label}：{path.name}（{why}）") from None
    # 其他都是不是 Excel 檔或壞檔：openpyxl 丟出的例外型別不固定（BadZipFile、InvalidFileException…），
    # 例外名稱與原文作業人員看不懂，正式、備援視窗都只寫中文原因與檔名（#697）
    except Exception:
        broken = f"讀不到{label}：{path.name}（{NOT_EXCEL}）"
        raise ReturnError(broken, broken) from None
    try:
        for sheet in sheets:
            if sheet is not None and sheet not in wb.sheetnames:
                found = f"{label}裡找不到「{sheet}」工作表"
                raise ReturnError(f"{found}：{path}", f"{found}：{path.name}")
        return [list((wb[s] if s else wb.worksheets[0]).iter_rows(values_only=True)) for s in sheets]
    finally:
        wb.close()


def _normalize_tdcc(value: object) -> str:
    """TDCC 以文字處理；Excel 存成數字、掉了前導零時補回 12 碼。

    和 `sheet_cells.tdcc` 不同（#207）：不檢查是不是數字、空白回傳空字串，對不到的由呼叫端列出來。
    """
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int | float):
        return str(int(value)).zfill(TDCC_DIGITS)
    return str(value).strip()


def _return_product(
    tdcc: str, docs: dict[DocKind, _Prepared], batch_dir: Path, failed: dict[str, tuple[_ErrorLine, ...]], stamp: str
) -> ReturnOutcome:
    """failed 是這個商品在錯誤清單上的 PDF 與錯訊；它們以 `_待確認` 檔名放回，其餘用標準檔名。"""
    messages = {name.lower(): message for name, message in failed.items()}  # 檔名大小寫不同也算同一份
    unknown = sorted(set(messages) - {doc.output_name.lower() for doc in docs.values()})
    if unknown:
        return ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, f"錯誤清單上的檔名對不到這批的檔：{'、'.join(unknown)}")
    pending = {kind for kind, doc in docs.items() if doc.output_name.lower() in messages}
    names = {kind: _pending_name(doc.output_name) if kind in pending else doc.output_name for kind, doc in docs.items()}
    check_notes = [  # 多條錯訊接成一行，視窗看得完整
        f"核對沒通過（{kind.value}）：{'／'.join(line.text() for line in messages[docs[kind].output_name.lower()])}"
        for kind in DocKind
        if kind in pending
    ]
    problems = []
    for doc in docs.values():
        batch_file = batch_dir / doc.output_name
        if not batch_file.is_file():
            problems.append(f"批次資料夾裡找不到 {doc.output_name}")
        elif sha256_file(batch_file) != doc.sha256:
            problems.append(f"批次資料夾裡的 {doc.output_name} 和準備清單的指紋不符")
    folder = docs[DocKind.TS].folder
    if not folder.is_dir():
        problems.append(f"商品資料夾不存在：{folder}")
    if problems:
        return ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, "；".join(problems))

    copy_needed: dict[DocKind, bool] = {}
    for kind, doc in docs.items():
        target = folder / names[kind]
        if not target.exists():
            copy_needed[kind] = True
        elif target.is_file() and _same_version(target, batch_dir / doc.output_name, doc.sha256):
            copy_needed[kind] = False
        else:
            problems.append(f"商品資料夾已有內容不同的 {names[kind]}，請確認要留哪一份")
    if problems:
        return ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, "；".join([*problems, *check_notes]))

    to_copy = [kind for kind in docs if copy_needed[kind]]
    temps = {kind: folder / (names[kind] + _TEMP_SUFFIX) for kind in to_copy}
    placed: list[Path] = []
    try:
        # 先寫成暫存名並確認指紋，兩份都好了才改成正式檔名；複製到一半失敗也不會留下半個檔
        for kind in to_copy:
            shutil.copyfile(batch_dir / docs[kind].output_name, temps[kind])
            if sha256_file(temps[kind]) != docs[kind].sha256:
                raise OSError(f"{names[kind]} 複製後指紋不符")
        for kind in to_copy:
            target = folder / names[kind]
            os.rename(temps[kind], target)  # Windows 上目的地已存在時會失敗，不會覆蓋
            placed.append(target)
    except OSError as exc:
        for path in [*temps.values(), *placed]:  # 兩份要嘛都放、要嘛都不放
            path.unlink(missing_ok=True)
        return ReturnOutcome(tdcc, NOT_RETURNED, NOT_RETURNED, f"複製失敗：{exc}")

    def status(kind: DocKind) -> str:
        if kind in pending:
            return PENDING_RETURNED if copy_needed[kind] else PENDING_ALREADY_THERE
        return RETURNED if copy_needed[kind] else ALREADY_THERE

    notes = list(check_notes)
    old_books = sorted(p.name for p in folder.glob(f"{tdcc}{ERROR_BOOK_MARK}*.xlsx"))  # 寫新的之前就有的錯訊檔
    rows = [
        (tdcc, kind.value, names[kind], line.pages, line.message, line.fix)
        for kind in DocKind
        if kind in pending
        for line in messages[docs[kind].output_name.lower()] or (_ErrorLine("", "（錯誤清單沒有寫錯訊）"),)
    ]
    # 新放回待確認檔時寫；同一版重複核對（待確認檔已在）時，錯訊和最新一份錯訊檔不同才寫，相同就不多一份
    wrote_new = bool(pending) and (
        any(copy_needed[kind] for kind in pending) or _error_rows(_latest_error_book(folder, tdcc)) != rows
    )
    if wrote_new:
        notes.append(_error_book_note(folder / f"{tdcc}{ERROR_BOOK_MARK}{stamp}.xlsx", rows))
    for kind in DocKind:
        standard, old_pending = docs[kind].output_name, _pending_name(docs[kind].output_name)
        if kind in pending and (folder / standard).exists():  # 例：UBS 上手本來就給標準檔名
            notes.append(f"資料夾已有標準檔名的 {standard}，不是這次核對確認的版本，請留意")
        if kind not in pending and (folder / old_pending).exists():
            notes.append(f"資料夾仍有舊的 {old_pending}，請確認後刪除")
    # 有文件從待確認變成通過（資料夾還有它的舊待確認檔，舊錯訊已過時），或這次又寫了新的錯訊檔時，提醒舊的錯訊檔
    now_passing = any(
        kind not in pending and (folder / _pending_name(docs[kind].output_name)).exists() for kind in DocKind
    )
    if old_books and (now_passing or wrote_new):
        notes.append(f"資料夾仍有舊的錯訊檔 {'、'.join(old_books)}，請確認後刪除")
    return ReturnOutcome(tdcc, status(DocKind.TS), status(DocKind.IIS), "；".join(notes))


def _same_version(existing: Path, batch_file: Path, batch_sha256: str) -> bool:
    """資料夾裡的同名檔和批次這份是同一版：位元組相同，或全文相同。

    同一份 Word 每次轉出的 PDF 位元組不同但文字相同；沿用 Word 舊版重複核對時不能因此擋下（#25）。
    """
    return sha256_file(existing) == batch_sha256 or content_key(existing) == content_key(batch_file)


def _latest_error_book(folder: Path, tdcc: str) -> Path | None:
    """名稱剛好是 `<TDCC>_錯誤訊息_<YYYYMMDD-HHMMSS>.xlsx` 的錯訊檔裡最新的一份（複本之類的檔不算）。"""
    pattern = re.compile(rf"{re.escape(tdcc)}{ERROR_BOOK_MARK}\d{{8}}-\d{{6}}\.xlsx")
    books = sorted(p for p in folder.iterdir() if pattern.fullmatch(p.name))
    return books[-1] if books else None


def _error_rows(path: Path | None) -> list[tuple] | None:
    """錯訊檔的資料列（不含表頭）；沒有或讀不到時回傳 None。"""
    if path is None:
        return None
    try:
        rows = _read_rows(path, None, "錯訊檔")
    except ReturnError:
        return None
    return [tuple("" if v is None else str(v) for v in row[: len(ERROR_BOOK_COLUMNS)]) for row in rows[1:]]


def _error_book_note(path: Path, rows: list[tuple[str, ...]]) -> str:
    """在商品資料夾寫錯訊檔（不覆蓋）；回傳要寫進原因欄的說明。寫不進去不影響已放回的檔。"""
    if path.exists():
        return f"錯訊檔已存在，沒有覆蓋：{path.name}"
    try:
        import_run.error_book(
            path,
            "錯誤訊息",
            [name for name, _ in ERROR_BOOK_COLUMNS],
            rows,
            widths=[width for _, width in ERROR_BOOK_COLUMNS],
            style=_error_cell,
            overwrite=False,
        )
    except FileWriteError as exc:
        return f"錯訊檔寫不進去：{path.name}（{exc.error}）"
    return f"錯訊寫在 {path.name}"


def _error_cell(cell: Cell) -> None:
    cell.data_type = "s"  # 一律存成文字：錯訊以「=」開頭也不會變成公式
    cell.alignment = Alignment(wrap_text=True, vertical="top")  # 應改為的差異片段一處一行
    tdcc_as_text(cell)


def _write_list(path: Path, outcomes: Iterable[ReturnOutcome]) -> None:
    book = table_book(
        "放回清單",
        [name for name, _ in LIST_COLUMNS],
        ([o.tdcc, o.ts, o.iis, o.reason or None] for o in outcomes),
        widths=[width for _, width in LIST_COLUMNS],
        style=tdcc_as_text,
    )
    save_book(book, path)

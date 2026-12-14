"""每個讀 Excel 工作簿的入口：壞檔、不是 Excel、不存在、被鎖住都丟各流程自己的錯誤，訊息是中文原因（#719）。

讀不了的用語只在 `sp_workflow.file_tools`（`open_workbook`、`read_error`）決定；這裡確認每個入口都接得到、
訊息寫檔名與原因，不寫例外類別名。被鎖住以 `OSError` 模擬（換掉 `openpyxl.load_workbook`）。全部是合成檔案。
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from pathlib import Path

import openpyxl
import pytest

from fcn_checker.config import load_reference_format
from sp_workflow.backup_book import BackupBookError, read_backup
from sp_workflow.backup_mail import result_rows
from sp_workflow.close_prices import ClosePriceError, import_history
from sp_workflow.daily_import import DailyImportError, read_daily
from sp_workflow.eln_whitelist import WhitelistError, read_whitelist
from sp_workflow.file_tools import NOT_EXCEL
from sp_workflow.generic_backfill import GenericBackfillError, backfill, result_sheet
from sp_workflow.legacy_backfill import LegacyBackfillError, backfill_legacy
from sp_workflow.order_terms import OrderTermsError, read_sheet
from sp_workflow.price_files import read_price_file
from sp_workflow.product_backfill import ProductBackfillError, backfill_products
from sp_workflow.returning import LIST_NAME, ReturnError, batch_tdccs

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
FMT = load_reference_format(CONFIG_DIR / "reference_sheet.toml")
EXCEPTION_NAMES = (
    "BadZipFile",
    "InvalidFileException",
    "KeyError",
    "FileNotFoundError",
    "PermissionError",
    "OSError",
    "Error",
    "Exception",
)
LOCKED = "Permission denied"


def _valid_bytes() -> bytes:
    data = io.BytesIO()
    openpyxl.Workbook().save(data)
    return data.getvalue()


def _zip_bytes() -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("說明.txt", "這是 zip，不是 Excel")
    return data.getvalue()


CONTENTS = {
    "broken": _valid_bytes()[:200],  # 存到一半的 .xlsx
    "text": "TDCC,交易日\n".encode(),  # 不是 Excel（文字檔改了副檔名）
    "zip": _zip_bytes(),  # 是 zip、不是 Excel（openpyxl 丟 KeyError）
}

# (名稱, 檔名, 預期的錯誤類別, 讀檔)
ENTRIES: list[tuple[str, str, type[Exception], Callable[[Path], object]]] = [
    ("每日匯入", "每日更新.xlsx", DailyImportError, lambda p: read_daily(p, prices=True)),
    ("準備清單", LIST_NAME, ReturnError, lambda p: batch_tdccs(p.parent)),
    ("價格檔", "20261211.xlsx", ValueError, read_price_file),
    ("起單建檔", "起單建檔.xlsx", OrderTermsError, read_sheet),
    ("歷史收盤價", "HP.xlsx", ClosePriceError, lambda p: import_history(p, None, None)),  # type: ignore[arg-type]
    ("白名單", "白名單.xlsx", WhitelistError, read_whitelist),
    ("回補檔", "通用.xlsx", GenericBackfillError, lambda p: backfill(None, p, p.with_name("out.xlsx"), FMT)),  # type: ignore[arg-type]
    ("核對結果檔", "r.xlsx", GenericBackfillError, lambda p: result_sheet(p, FMT)),
    ("寄信草稿的核對結果檔", "r.xlsx", GenericBackfillError, lambda p: result_rows(p, FMT)),
    ("備援檔", "備援.xlsx", BackupBookError, read_backup),
    ("舊商品匯入", "舊商品.xlsx", LegacyBackfillError, lambda p: backfill_legacy(None, p, FMT)),  # type: ignore[arg-type]
    ("補商品", "補商品.xlsx", ProductBackfillError, lambda p: backfill_products(None, p, FMT, None)),  # type: ignore[arg-type]
]
IDS = [name for name, *_ in ENTRIES]


def _message(error: type[Exception], read: Callable[[Path], object], path: Path) -> str:
    with pytest.raises(error) as raised:
        read(path)
    text = str(raised.value)
    assert path.name in text
    assert not any(name in text for name in EXCEPTION_NAMES), text
    return text


@pytest.mark.parametrize("content", sorted(CONTENTS))
@pytest.mark.parametrize(("name", "file", "error", "read"), ENTRIES, ids=IDS)
def test_a_broken_or_non_excel_file_is_explained_in_chinese(
    tmp_path: Path, content: str, name: str, file: str, error: type[Exception], read: Callable[[Path], object]
) -> None:
    path = tmp_path / file
    path.write_bytes(CONTENTS[content])

    assert f"（{NOT_EXCEL}）" in _message(error, read, path)


@pytest.mark.parametrize(("name", "file", "error", "read"), ENTRIES, ids=IDS)
def test_a_missing_file_is_explained(
    tmp_path: Path, name: str, file: str, error: type[Exception], read: Callable[[Path], object]
) -> None:
    _message(error, read, tmp_path / file)


@pytest.mark.parametrize(("name", "file", "error", "read"), ENTRIES, ids=IDS)
def test_a_locked_file_gives_the_system_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    file: str,
    error: type[Exception],
    read: Callable[[Path], object],
) -> None:
    path = tmp_path / file
    path.write_bytes(CONTENTS["text"])

    def locked(filename, *args, **kwargs):
        raise PermissionError(13, LOCKED, str(filename))

    monkeypatch.setattr(openpyxl, "load_workbook", locked)

    assert f"（{LOCKED}）" in _message(error, read, path)

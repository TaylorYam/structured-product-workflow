"""核對條件來源（#445）：核對的是哪份條件——型別化的列（`ReferenceSheet`：列＋表上沒有某檔的原因）加一個憑證。

三個 adapter：
- Excel 參考條件表（`excel`）：讀檔成列；憑證是檔案路徑，內容的 sha256 在來源快照（`SourceSnapshot`）裡，存檔、
  回報包前照舊確認檔案沒變。核對結果檔與回報包從原表排版。
- 資料庫（`database`）：流程端（`sp_workflow.check_source`）交來排好的表（`Table`），不寫檔；憑證是表內容的
  sha256。列在記憶體裡不會變，所以來源快照不必管它；資料庫在核對後被改，由寫回前比對（現在的條件建出的列 ≠ 憑證那時的列）
  擋下。核對結果檔與回報包從記憶體中排好的表排版，內容和以前產生的參考條件表檔案相同。
- 備援檔（`backup`，#614、ADR 0035）：流程端（`sp_workflow.backup_source`）從備援檔（信箱、評等）、貼上的交易明細與
  起單建檔（存在批次資料夾的兩份檔，#683）與價格檔（#682）在記憶體裡排好的表，不連資料庫、不寫檔；憑證是備援檔、
  兩份貼上檔與用到的每一份價格檔的檔名與 sha256（都是讀取時取）。來源快照直接記這些 sha256（`hashed`，不再重算），
  所以讀取之後任何一份有改變，核對、存檔、回報包前都會擋下。
  排版同資料庫來源。備援檔來源另帶給作業人員看的補充說明（`notes`，
  #615：風險等級待算的原因；備援核對沒有進度、人工維護畫面可以查），核對頁與 `fcn-batch` 照原樣顯示，不影響核對。

來源快照、存檔、回報包、寫回前比對都拿這裡的列與憑證，不需要一個可以重開的檔案。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl.workbook.workbook import Workbook

from .config import ReferenceFormat
from .ingestion import SourceSnapshot
from .orders.reference import ReferenceSheet, Table, as_read, load_reference_sheet, table_sheet

DATABASE = "資料庫"  # 資料庫來源的名稱（排好的表的工作表名稱、核對紀錄的來源）
NO_CONDITIONS = (
    "資料庫（沒有讀到條件）"  # 資料庫來源整批錯誤（設定檔或資料庫有問題）、沒讀到條件時的來源說明（#464：不寫假路徑）
)
DATABASE_STEM = "參考條件表_資料庫"  # 資料庫來源的核對結果檔、回報包檔名開頭
DATE_FORMAT = "yyyy/m/d"  # 資料庫來源排表的日期格式（同以前產生的參考條件表）
BACKUP = "備援檔"  # 備援檔來源的名稱（#614：排好的表的工作表名稱、核對紀錄的來源）
BACKUP_STEM = "參考條件表_備援"  # 備援檔來源的核對結果檔、回報包檔名開頭


@dataclass(frozen=True)
class ConditionSource:
    """一次核對的條件來源：型別化的列加憑證（Excel：檔案路徑；資料庫：表內容的 sha256；備援檔：檔案與 sha256）。"""

    sheet: ReferenceSheet
    name: str  # 給人看的來源名稱：Excel 檔名，資料庫寫「資料庫」，備援檔寫「備援檔」
    stem: str  # 核對結果檔、回報包的檔名開頭
    path: Path | None = None  # Excel 來源的檔案
    table: Table | None = field(default=None, repr=False)  # 資料庫、備援檔來源排好的表
    digest: str | None = None  # 資料庫來源：表內容的 sha256；備援檔來源：備援檔的 sha256（讀取前取）
    backup: Path | None = None  # 備援檔來源的備援檔（#614）
    price_files: tuple[tuple[Path, str], ...] = ()  # 備援檔來源用到的價格檔（路徑, 讀取前取的 sha256；#682）
    pasted_files: tuple[tuple[Path, str], ...] = ()  # 備援檔來源貼上的交易明細、起單建檔（路徑, sha256；#683）
    notes: tuple[str, ...] = ()  # 給作業人員看的補充說明（備援檔：風險等級待算的原因，#615）；不影響核對

    @classmethod
    def excel(cls, path: Path, fmt: ReferenceFormat) -> ConditionSource:
        """讀 Excel 參考條件表；讀不到或格式不對時丟出 IngestionError（整批不核對）。"""
        path = Path(path)
        return cls(load_reference_sheet(path, fmt), path.name, path.stem, path=path)

    @classmethod
    def database(cls, fmt: ReferenceFormat, table: Table, absent: Mapping[str, str]) -> ConditionSource:
        """資料庫交來的表（`absent`：表上沒有某檔的原因，配對不到時寫進結果）。"""
        sheet = table_sheet(fmt, DATABASE, table, absent)
        return cls(sheet, DATABASE, DATABASE_STEM, table=table, digest=_digest(table, absent))

    @classmethod
    def from_backup(
        cls,
        fmt: ReferenceFormat,
        table: Table,
        absent: Mapping[str, str],
        book: Path,
        digest: str,
        notes: Sequence[str] = (),
        price_files: Sequence[tuple[Path, str]] = (),
        pasted_files: Sequence[tuple[Path, str]] = (),
    ) -> ConditionSource:
        """備援檔排好的表（#614）：`book` 是備援檔、`digest` 是讀取前取的 sha256（核對紀錄的憑證）；
        `notes` 是給作業人員看的補充說明（#615）；`price_files` 是用到的價格檔與讀取前取的 sha256（#682）；
        `pasted_files` 是貼上的交易明細、起單建檔存成的兩份檔與讀取時取的 sha256（#683）。"""
        sheet = table_sheet(fmt, BACKUP, table, absent)
        return cls(
            sheet,
            BACKUP,
            BACKUP_STEM,
            table=table,
            digest=digest,
            backup=Path(book),
            price_files=tuple((Path(p), h) for p, h in price_files),
            pasted_files=tuple((Path(p), h) for p, h in pasted_files),
            notes=tuple(notes),
        )

    @property
    def is_database(self) -> bool:
        """資料庫來源（核對後可以寫回資料庫）；Excel、備援檔都不是。"""
        return self.table is not None and self.backup is None

    @property
    def files(self) -> tuple[Path, ...]:
        """來源快照要（在預覽讀取前）取 hash 的檔案：Excel 參考條件表；資料庫、備援檔來源沒有。"""
        return (self.path,) if self.path is not None else ()

    @property
    def hashed(self) -> tuple[tuple[Path, str | None], ...]:
        """已經取過 hash 的來源檔案（路徑, sha256），原樣放進來源快照：備援檔、貼上的兩份檔與用到的價格檔是讀取時取的
        sha256（#614、#682、#683），預覽時不重算，讀取之後被改過就會失效。"""
        if self.backup is None:
            return ()
        return ((self.backup, self.digest), *self.pasted_files, *self.price_files)

    def meta(self, snapshot: SourceSnapshot) -> dict[str, Any]:
        """核對紀錄的來源憑證：Excel 是檔名、路徑與 sha256；資料庫是來源名稱與表內容的 sha256；
        備援檔是來源名稱、備援檔的檔名、路徑與讀取前取的 sha256，加上貼上的交易明細、起單建檔兩份檔（#683）與用到的
        每一份價格檔（#682）的檔名與 sha256。"""
        if self.path is not None:
            return snapshot.meta(self.path)
        if self.backup is not None:
            pasted = [{"file": p.name, "sha256": snapshot.sha256(p)} for p, _ in self.pasted_files]
            prices = [{"file": p.name, "sha256": snapshot.sha256(p)} for p, _ in self.price_files]
            meta = {"source": BACKUP, **snapshot.meta(self.backup)}  # sha256 都是讀取時取的
            return {**meta, "pasted_files": pasted, "price_files": prices}
        return {"source": DATABASE, "sha256": self.digest}

    def workbook(self) -> Workbook:
        """排核對結果檔與回報包用的參考條件表（讀值）：Excel 開原檔、資料庫與備援檔是記憶體中排好的表；
        讀不到時 IngestionError。"""
        if self.path is not None:
            from .result_file import open_reference  # result_file 會 import openpyxl 排版那一套，只有 Excel 來源需要

            return open_reference(self.path)
        assert self.table is not None
        return self.table.workbook(self.name, DATE_FORMAT)


def _digest(table: Table, absent: Mapping[str, str]) -> str:
    """表內容的 sha256：固定的序列（docs/checker/data-contract.md §5）—— JSON `{"headers", "rows", "absent"}`，
    鍵排序、不轉義中文、不留空白；值取核對讀到的樣子（`as_read`）再寫成固定字串（`_canonical`），所以讀到同樣條件
    （例：75 與 75.0）就是同一個 hash；沒有列的 TDCC（`absent`）依代號排序。"""
    payload = {
        "headers": list(table.headers),
        "rows": [[_canonical(as_read(v)) for v in row] for row in table.rows],
        "absent": dict(sorted(absent.items())),
    }
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(v: Any) -> Any:
    """None、布林、字串照原樣；數字（int、Decimal、float）寫成十進位字串；日期、時間寫 ISO 字串。"""
    if v is None or isinstance(v, bool | str):
        return v
    if isinstance(v, int | Decimal):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)

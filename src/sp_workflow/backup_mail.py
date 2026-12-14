"""備援的寄信草稿（#617、ADR 0035、路線圖 #611）：不連資料庫，`mail_drafts.MailSource` 的備援實作 `BackupMail`。

寄信條件、收件人與副本規則、範本填值、結果清單都在 `mail_drafts`（同正式視窗），這裡只讀資料：
- 商品欄位、分公司與價格表（#620）：核對結果檔「回填後」那一列（表 → 資料庫欄的對映用 `reference_values.sheet_columns`、
  `sheet_underlying`；UF、分公司欄不是標準欄位，直接讀格子）。發行日、ISIN、VWAP 價格是核對回填的值。「回填後」沒有的欄（配息門檻、KO 降幅、Strike date、
  發行機構）取貼上存下來的起單建檔（#683）照起單資料匯入規則排出的值（`product_terms.import_columns`，同核對）；
  起單建檔沒有這檔或有問題時空白，必填的會寫在原因。
  「回填後」沒有這檔（沒通過核對、或不是這一批的核對結果檔）或同一檔好幾列、值不同時，那一檔待處理。
- 風險等級：「回填後」沒有風險等級欄（匯入格式不含），用核對時同一個算法重算（`backup_source.risk_of`：波動率取
  價格檔資料夾裡交易日之後第一份，同進場價，#708；評等取備援檔的評等分頁）；待算時草稿寫「待確認」，同正式視窗。
- FC1、FC2：貼上存下來的交易明細（#683；取消的列不算，同每日匯入；PB 由 `mail_drafts` 略過），順序同現行；交易明細
  這檔被擋下時寫出原因。不支援的商品：交易明細略過的（`DailyFile.other_products`）。兩份貼上檔在核對結果檔同一個
  批次資料夾（準備時存的，#704），由視窗帶入。
- 信箱與固定副本：備援檔的信箱分頁。沒有固定副本時每一檔待處理、原因寫進結果清單（`no_fixed_cc`），其他原因照列。
- 結果清單「資料來源」頁：備援檔、交易明細檔、起單建檔檔、核對結果檔的檔名與 SHA-256（取代「最近一次每日匯入」），
  以及信箱分頁略過的列。
整批不能用（設定檔、備援檔、貼上檔或核對結果檔讀不了，或讀的時候被改過：讀前讀後的 SHA-256 不同）時丟 `MailDraftError`，
訊息只寫檔名。只建草稿、不寄出，不寫資料庫、不留步驟紀錄；範本用內建的寄信格式範本（不讀 `.env`）。
這個 module 不 import `psycopg`。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import openpyxl

from fcn_checker.orders.reference import UNDERLYING_SLOTS, header_columns, locate, normalize_cell, underlying_key
from sp_workflow.backup_book import MAILBOX_SHEET, BackupBook, BackupBookError, read_backup
from sp_workflow.backup_paste import TRADES, Pasted, PasteError, read_pasted
from sp_workflow.backup_source import book_problem, risk_of
from sp_workflow.file_tools import sha256_file
from sp_workflow.generic_backfill import GenericBackfillError, result_sheet
from sp_workflow.import_config import ImportConfig, ImportConfigError, load_import_config
from sp_workflow.mail_drafts import (
    BUNDLED_MAIL_TEMPLATE,
    Drafter,
    DraftReceipt,
    MailBatch,
    MailDraftError,
    MailFacts,
    PriceLine,
    draft_from,
)
from sp_workflow.order_terms import orders_from
from sp_workflow.price_files import PriceFolder
from sp_workflow.product_record import PRODUCT_COLUMNS
from sp_workflow.product_terms import import_columns
from sp_workflow.reference_values import cell_value, sheet_columns, sheet_underlying

if TYPE_CHECKING:
    from fcn_checker.check_config import ConfigPaths
    from fcn_checker.config import ReferenceFormat
    from fcn_checker.orders.reference import OrderRecord

NOTHING_DRAFTED = "，沒有建立任何草稿"
NOT_IN_RESULT = "核對結果檔「回填後」沒有這檔（還沒核對通過，或不是這一批的核對結果檔）"
REPEATED_IN_RESULT = "核對結果檔「回填後」這檔有好幾列、值不同，不知道用哪一列"
NO_FIXED_CC = "備援檔的「信箱」分頁沒有任何固定副本（固定副本欄填「是」），補上後再建草稿"


def create_backup_drafts(
    text: str,
    root: Path,
    out_parent: Path,
    result: Path,
    backup: Path,
    pasted: tuple[Path, Path],
    prices: Path,
    paths: ConfigPaths,
    *,
    drafter: Drafter | None = None,
    now: dt.datetime | None = None,
    template_path: Path | None = BUNDLED_MAIL_TEMPLATE,
) -> DraftReceipt:
    """備援視窗的寄信草稿：商品資料讀核對結果檔 `result`，信箱讀備援檔 `backup`，FC 讀貼上存下來的
    (交易明細檔, 起單建檔檔) `pasted`（#683），風險等級的波動率讀價格檔資料夾 `prices`（#682），不連資料庫（模組說明）。"""
    source = BackupMail(result, backup, pasted, prices, paths)
    return draft_from(source, text, root, out_parent, drafter=drafter, now=now, template_path=template_path)


@dataclass(frozen=True)
class ResultRow:
    """核對結果檔「回填後」的一列：商品條件的欄（表上有的欄）、分公司（依序）與價格表（UL_1～UL_5 有代碼的標的）。"""

    columns: dict[str, Any]
    branches: tuple[str, ...]
    prices: tuple[PriceLine, ...] = ()


@dataclass(frozen=True)
class _Loaded:
    book: BackupBook
    pasted: Pasted
    prices: PriceFolder
    config: ImportConfig
    rows: dict[str, list[ResultRow]]


class BackupMail:
    """`mail_drafts.MailSource` 的備援實作（#617）：`batch` 讀一次設定檔、備援檔與核對結果檔，`facts` 每檔從讀好的資料取。"""

    def __init__(self, result: Path, backup: Path, pasted: tuple[Path, Path], prices: Path, paths: ConfigPaths) -> None:
        self.result = Path(result)
        self.backup = Path(backup)
        self.trades, self.orders = (Path(p) for p in pasted)
        self.prices = Path(prices)
        self.paths = paths
        self._loaded: _Loaded | None = None

    def batch(self) -> MailBatch:
        from fcn_checker.config import load_reference_format
        from fcn_checker.ingestion import IngestionError

        try:
            fmt = load_reference_format(self.paths.reference_format)
            config = load_import_config(self.paths)
        except IngestionError as exc:
            raise MailDraftError(f"{str(exc).splitlines()[0]}{NOTHING_DRAFTED}") from exc
        except ImportConfigError as exc:
            raise MailDraftError(f"{exc}{NOTHING_DRAFTED}") from exc
        book, backup_digest = self._snapshot(self.backup, "備援檔", read_backup)
        pasted = self._read(self.trades, "交易明細檔", lambda _path: read_pasted(self.trades, self.orders))
        rows, result_digest = self._snapshot(self.result, "核對結果檔", lambda path: result_rows(path, fmt))
        self._loaded = _Loaded(book, pasted, PriceFolder(self.prices), config, rows)
        skipped = [str(p) for p in book.problems if p.sheet == book.sheets[MAILBOX_SHEET]]
        info = (
            ("備援檔", self.backup.name),
            ("備援檔 SHA-256", backup_digest),
            *(
                line
                for what, (path, digest) in zip(("交易明細檔", "起單建檔檔"), pasted.digests, strict=True)
                for line in ((what, path.name), (f"{what} SHA-256", digest))
            ),
            ("核對結果檔", self.result.name),
            ("核對結果檔 SHA-256", result_digest),
            *(("信箱分頁略過", text) for text in skipped),
        )
        return MailBatch(book.mailbox, info)

    def _snapshot(self, path: Path, what: str, read: Callable[[Path], Any]) -> tuple[Any, str]:
        """讀一個檔，回傳讀到的與 SHA-256；同 `BackupSource.conditions`，讀前讀後各算一次，不一樣（讀的時候被改過）就整批
        不做。讀前算不了（找不到、打不開）時交給 `read` 寫出清楚的原因。"""
        try:
            before: str | None = sha256_file(path)
        except OSError:
            before = None
        value = self._read(path, what, read)
        after = self._read(path, what, sha256_file)
        if after != before:
            raise MailDraftError(f"讀取期間{what} {path.name} 已變更，請重新建立草稿{NOTHING_DRAFTED}")
        return value, after

    def _read(self, path: Path, what: str, read: Callable[[Path], Any]) -> Any:
        """讀一個檔；讀不了時丟 `MailDraftError`（只寫檔名，不印完整路徑）。"""
        try:
            return read(path)
        except BackupBookError as exc:
            raise MailDraftError(f"{book_problem(exc, path)}{NOTHING_DRAFTED}") from exc
        except PasteError as exc:
            raise MailDraftError(f"{exc}{NOTHING_DRAFTED}") from exc
        except GenericBackfillError as exc:
            raise MailDraftError(f"{str(exc).removesuffix('，整份不處理')}{NOTHING_DRAFTED}") from exc
        except OSError as exc:
            why = exc.strerror or type(exc).__name__
            name = Path(exc.filename).name if exc.filename else path.name
            raise MailDraftError(f"讀不到{what} {name}（{why}）{NOTHING_DRAFTED}") from exc

    def facts(self, tdcc: str) -> MailFacts:
        loaded = self._loaded
        assert loaded is not None, "先呼叫 batch()"
        book, pasted, config = loaded.book, loaded.pasted, loaded.config
        found = loaded.rows.get(tdcc, [])
        product, branches, prices, no_product = None, (), (), NOT_IN_RESULT
        if found and any(row != found[0] for row in found):
            no_product = REPEATED_IN_RESULT
        elif found:
            product = {**_order_columns(tdcc, pasted, config), **found[0].columns}
            branches, prices = found[0].branches, found[0].prices
        trade_date = None if product is None else product.get("trade_date")
        risk = None
        if isinstance(trade_date, dt.date):
            risk = risk_of(tdcc, product, trade_date, loaded.prices, book.ratings, config)
        fc_names, no_trades = _fc_names(tdcc, pasted)
        return MailFacts(
            product=product,
            no_product=no_product,
            fc_names=fc_names,
            no_trades=no_trades,
            branches=branches,
            risk=risk,
            other_product=pasted.daily.other_products.get(tdcc),
            prices=prices,
        )

    def no_fixed_cc(self) -> str:
        return NO_FIXED_CC


def result_rows(path: Path, fmt: ReferenceFormat) -> dict[str, list[ResultRow]]:
    """核對結果檔「回填後」每一列 → TDCC → [列]（依表上順序）；不是核對結果檔或讀不了時丟 `GenericBackfillError`。"""
    sheet = result_sheet(path, fmt)
    book = openpyxl.load_workbook(path, data_only=True)  # UF、分公司不是標準欄位：直接讀格子
    try:
        ws = book[sheet.sheet]
        by_header = header_columns(ws, locate(book, fmt))

        def extra(row: int, name: str) -> Any:
            columns = by_header.get(name)
            return None if not columns else normalize_cell(ws.cell(row=row, column=columns[0]).value)

        out: dict[str, list[ResultRow]] = {}
        for record in sheet.rows:
            names = (extra(record.row, name) for name, _amount in fmt.extra.branch_columns())
            branches = tuple(str(name) for name in names if name not in (None, fmt.empty_value))
            columns = sheet_columns(record, fmt, extra(record.row, fmt.extra.upfront))
            prices = _price_lines(record, fmt)
            out.setdefault(str(record.product_code.value), []).append(ResultRow(columns, branches, prices))
        return out
    finally:
        book.close()


def _price_lines(record: OrderRecord, fmt: ReferenceFormat) -> tuple[PriceLine, ...]:
    """價格表（#620）：UL_1～UL_5 有代碼的標的依序一列，四個價格取「回填後」（執行價是核對比的原始執行價，同資料庫的
    `Stored.original_strike`；空白與空值寫法是 None）。"""
    lines = []
    for seq in range(1, UNDERLYING_SLOTS + 1):
        code = cell_value(record, underlying_key(seq), fmt)
        if code is not None:
            price = sheet_underlying(record, seq, str(code), fmt)
            lines.append(PriceLine(price.code, price.initial, price.ko, price.strike, price.ki))
    return tuple(lines)


def _order_columns(tdcc: str, pasted: Pasted, config: ImportConfig) -> dict[str, object]:
    """「回填後」沒有的欄的底：貼上的起單建檔照起單資料匯入規則排出的商品條件；沒有這檔或有問題時全部空白。"""
    (row,) = orders_from([tdcc], pasted.orders, pasted.order_file, config.issuer_prefixes, config.calendar)
    columns = import_columns(row, config)[0] if row.found else None
    return dict(columns) if columns is not None else dict.fromkeys(PRODUCT_COLUMNS)


def _fc_names(tdcc: str, pasted: Pasted) -> tuple[tuple[str, ...], str]:
    """貼上的交易明細裡這檔的 FC1、FC2（交易列順序，每列先 FC1 再 FC2），與沒有時的原因。"""
    daily = pasted.daily
    blocked = [line.detail for line in daily.blocked if line.tdcc == tdcc]
    if blocked:
        return (), f"貼上的「{TRADES}」這檔有問題：{'；'.join(blocked)}"
    names = tuple(n for t in daily.trades.get(tdcc, []) for n in (t.get("fc_name"), t.get("fc2_name")) if n is not None)
    why = "這檔的列都已取消" if daily.fcn_tdccs.get(tdcc) is False else "沒有這檔"
    return names, f"貼上的「{TRADES}」{why}"

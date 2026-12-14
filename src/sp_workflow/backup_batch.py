"""備援的批次資料夾（#718、ADR 0035、路線圖 #611）：「1 準備」做好的那一批裡存了什麼、缺了怎麼說、怎麼變成起單與
交易明細紀錄，都在這裡；不依賴 Tk、不連資料庫、不 import `psycopg`。

- 開始準備（`prepare_pasted`，#704）：交易明細和起單建檔交叉比對出 TDCC（`backup_paste.prepare_list`）、照現行準備
  （`preparation.prepare_batch`），兩份貼上內容補上表頭後原樣存進新的批次資料夾（`save`：`TRADE_FILE`、`ORDER_FILE`，
  UTF-8）。
- 準備好的批次（`PreparedBatch`）：資料夾身分（說明書 PDF 都在同一個有準備清單的資料夾，`of_pdfs`）、存下來的兩份
  （`trade_file`、`order_file`）、缺檔的用語（`missing`：檢查與訊息只有這一處）、讀兩份（`read`）、這批的 TDCC
  （`tdccs`，讀準備清單）。核對、寄信草稿、回填通用與 `fcn-batch --backup` 都讀這兩份，不讀畫面上的表格。
- 讀存下來的兩份（`read_pasted`、`read_orders_file`）：讀法同貼上時（`backup_paste.read_trades`、`read_orders`）；
  sha256 取自讀進來的內容。內容不能用時丟 `PasteError`（訊息帶檔名）；檔案讀不了時丟 `OSError`。
- 轉成起單與交易明細紀錄：起單建檔照起單資料匯入的規則（`order_rows`，`order_terms.orders_from`：交易所假日表），
  交易明細可用的列與沒有時的三句原因（`usable_trades`：這檔的列有問題、都已取消、沒有這檔；取消的列不算，同每日匯入）。
- 三個分頁的前置檢查（`check_inputs`、`generic_inputs`、`mail_inputs`）：缺什麼丟 `NotReady`（訊息給作業人員看，
  分頁照原樣顯示）；選對了回傳要用的檔。
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from sp_workflow import preparation
from sp_workflow.backup_paste import TRADES, PasteError, prepare_list, read_orders, read_trades
from sp_workflow.database import OperatorError
from sp_workflow.file_tools import system_reason
from sp_workflow.order_terms import OrderRow, orders_from
from sp_workflow.returning import batch_tdccs

if TYPE_CHECKING:
    from sp_workflow.conversion import Converter
    from sp_workflow.daily_import import DailyFile
    from sp_workflow.import_config import ImportConfig

TRADE_FILE = "交易明細_貼上.txt"  # 存在批次資料夾的檔名
ORDER_FILE = "起單建檔_貼上.txt"
ENCODING = "utf-8"

OrderCells = Mapping[str, list[tuple[int, dict[str, object]]]]  # 起單建檔的原始格子，同 `order_terms.read_sheet`


# ---------- 開始準備：存進新的批次資料夾 ----------


def prepare_pasted(
    trades: str,
    orders: str,
    root: Path,
    out_parent: Path,
    *,
    now: dt.datetime | None = None,
    converter: Converter | None = None,
) -> preparation.PrepareReceipt:
    """備援視窗的「開始準備」（#704）：交叉比對出 TDCC（`backup_paste.prepare_list`）→ 照現行準備
    （`preparation.prepare_batch`，`now`、`converter` 照傳）→ 兩份貼上內容存進新的批次資料夾（`save`）。回傳的結果另外
    列出交叉比對不準備的那幾檔（跳過），準備清單只有交給準備的那幾檔。"""
    listed = prepare_list(trades, orders)
    receipt = preparation.prepare_batch("\n".join(listed.tdccs), root, out_parent, now=now, converter=converter)
    try:
        save(receipt.batch_dir, trades, orders)
    except OSError as exc:
        why = system_reason(exc, "寫不進去")
        raise PasteError(
            f"貼上的交易明細、起單建檔存不進批次資料夾 {receipt.batch_dir.name}（{why}）；請重新準備"
        ) from exc
    skipped = tuple(preparation.ProductOutcome(t, preparation.SKIPPED, reason) for t, reason in listed.skipped)
    return dataclasses.replace(receipt, outcomes=(*receipt.outcomes, *skipped))


def save(folder: Path, trades: str, orders: str) -> tuple[Path, Path]:
    """把兩份貼上的內容原樣（UTF-8）存進批次資料夾，回傳 (交易明細檔, 起單建檔檔)。內容沒變的不重寫；
    先寫暫存檔再換掉，寫到一半不會留下半份。"""
    written = []
    for name, text in ((TRADE_FILE, trades), (ORDER_FILE, orders)):
        path = folder / name
        data = text.encode(ENCODING)
        if not (path.is_file() and path.read_bytes() == data):
            temp = folder / f".{name}.tmp"
            temp.write_bytes(data)
            os.replace(temp, path)
        written.append(path)
    return written[0], written[1]


# ---------- 準備好的批次 ----------


@dataclass(frozen=True)
class PreparedBatch:
    """「1 準備」做好的一個批次資料夾（`folder`）：裡面存著準備時貼上的交易明細與起單建檔（不管在不在；在不在看
    `missing`）。核對頁由說明書 PDF 找（`of_pdfs`），放回頁是選的批次資料夾，寄信草稿頁是核對結果檔所在的資料夾。"""

    folder: Path

    @classmethod
    def of_pdfs(cls, pdfs: Sequence[Path]) -> PreparedBatch | None:
        """說明書 PDF 都在同一個有準備清單的資料夾時，那就是這批（`preparation.batch_of`）；不是時 None。"""
        folder = preparation.batch_of(pdfs)
        return None if folder is None else cls(folder)

    @property
    def trade_file(self) -> Path:
        return self.folder / TRADE_FILE

    @property
    def order_file(self) -> Path:
        return self.folder / ORDER_FILE

    @property
    def files(self) -> tuple[Path, Path]:
        """(交易明細檔, 起單建檔檔)。"""
        return self.trade_file, self.order_file

    def missing(self) -> str | None:
        """存下來的兩份少了任何一份時給作業人員看的一句（只寫資料夾名稱與檔名，不印完整路徑）；兩份都在時 None。"""
        if all(path.is_file() for path in self.files):
            return None
        return (
            f"批次資料夾「{self.folder.name}」裡沒有準備時存的交易明細、起單建檔（{TRADE_FILE}、{ORDER_FILE}）；"
            "請改用「1 準備」存了這兩份的批次資料夾，或在「1 準備」貼上交易明細與起單建檔後重新準備。"
        )

    def read(self) -> Pasted:
        """讀存下來的兩份（`read_pasted`）。"""
        return read_pasted(self.trade_file, self.order_file)

    def tdccs(self) -> list[str]:
        """這批準備清單上的 TDCC（`returning.batch_tdccs`：已準備的依清單順序，再來是跳過的）；找不到或讀不了準備清單時
        丟 `ReturnError`。"""
        return batch_tdccs(self.folder)


# ---------- 讀存下來的兩份 ----------


@dataclass(frozen=True)
class Pasted:
    """`read_pasted` 讀出的兩份貼上內容。`digests` 是兩份檔的 (路徑, sha256)，取自讀進來的那份內容。"""

    trade_file: Path
    order_file: Path
    daily: DailyFile  # 交易明細（沒有股價：`daily.prices` 是 None；股價讀價格檔，#682）
    orders: OrderCells  # 起單建檔的原始格子，同 `order_terms.read_sheet`
    digests: tuple[tuple[Path, str], ...] = ()

    def order_rows(self, config: ImportConfig, tdccs: Sequence[str] | None = None) -> tuple[OrderRow, ...]:
        """起單建檔每一檔的解讀結果（`order_rows`）：`tdccs` 依序（沒有這檔的是 `NOT_FOUND`），沒給時是貼上的每一檔。"""
        return order_rows(self.orders, self.order_file, config, tdccs)


def read_pasted(trade_file: Path, order_file: Path) -> Pasted:
    """讀存下來的交易明細檔與起單建檔檔（`fcn-batch --backup` 指定的、或批次資料夾裡的）。每份只讀一次，sha256 取自
    讀進來的內容。內容不能用時丟 `PasteError`（訊息帶檔名）；檔案讀不了時丟 `OSError`。"""
    trades, trade_hash = _load(Path(trade_file))
    orders, order_hash = _load(Path(order_file))
    try:
        daily = read_trades(trades)
    except PasteError as exc:
        raise PasteError(f"{Path(trade_file).name}：{exc}") from exc
    try:
        cells = read_orders(orders)
    except PasteError as exc:
        raise PasteError(f"{Path(order_file).name}：{exc}") from exc
    return Pasted(
        Path(trade_file),
        Path(order_file),
        daily,
        cells,
        ((Path(trade_file), trade_hash), (Path(order_file), order_hash)),
    )


def read_orders_file(order_file: Path) -> tuple[OrderCells, str]:
    """只讀存下來的起單建檔檔（回填通用用）：(原始格子, sha256)；不能用時同 `read_pasted`。"""
    text, digest = _load(Path(order_file))
    try:
        return read_orders(text), digest
    except PasteError as exc:
        raise PasteError(f"{Path(order_file).name}：{exc}") from exc


def _load(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    return _decode(data, path.name), hashlib.sha256(data).hexdigest()


def _decode(data: bytes, name: str) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PasteError(f"{name} 不是備援視窗存的文字檔（要是 UTF-8 文字）") from exc


# ---------- 轉成起單與交易明細紀錄 ----------


def order_rows(
    orders: OrderCells, order_file: Path, config: ImportConfig, tdccs: Sequence[str] | None = None
) -> tuple[OrderRow, ...]:
    """存下來的起單建檔（原始格子）→ 每一檔照起單資料匯入的規則解讀的結果（`order_terms.orders_from`：上手編號對照、
    交易所假日表）；`tdccs` 依序、重複只留一個（沒有這檔的是 `NOT_FOUND`），沒給時是貼上的每一檔。`order_file` 記在
    `OrderRow.source`。"""
    codes = tuple(orders) if tdccs is None else tuple(dict.fromkeys(tdccs))
    return orders_from(codes, orders, order_file, config.issuer_prefixes, config.calendar)


class NoTrades(NamedTuple):
    """存下來的交易明細沒有這檔能用的列：原因，以及是不是這檔的列有問題（`blocked`；否則是沒有這檔或都已取消）。"""

    why: str
    blocked: bool


def usable_trades(tdcc: str, daily: DailyFile) -> list[dict[str, Any]] | NoTrades:
    """存下來的交易明細裡這檔能用的列（取消的不算，同每日匯入）；沒有時回傳原因（`NoTrades`）。核對、回填通用的
    交易日與寄信草稿的 FC 共用，各自在原因後面接自己的說法。"""
    blocked = [line.detail for line in daily.blocked if line.tdcc == tdcc]
    if blocked:
        return NoTrades(f"貼上的「{TRADES}」這檔有問題：{'；'.join(blocked)}", blocked=True)
    found = daily.trades.get(tdcc)
    if not found:
        why = "這檔的列都已取消" if daily.fcn_tdccs.get(tdcc) is False else "沒有這檔"
        return NoTrades(f"貼上的「{TRADES}」{why}", blocked=False)
    return found


# ---------- 三個分頁的前置檢查 ----------

MISSING_BACKUP = "請先在視窗最上方按「選擇…」選備援檔（信箱、評等），再載入預覽。"
MISSING_PRICES = "請先在視窗最上方按「選擇…」選價格檔資料夾（每天早上更新的 YYYYMMDD.xlsx 那個資料夾），再載入預覽。"
NO_BATCH = (
    "說明書 PDF 要是「1 準備」準備好的同一個批次資料夾裡的（交易明細、起單建檔在準備時存在那裡）；"
    "請選那個資料夾裡的 PDF 再載入預覽。"
)
GENERIC_NEEDS = (
    "回填通用要先選這批的批次資料夾（有準備清單、存下來的交易明細與起單建檔的那個）與核對結果檔"
    "（回填值讀它的「回填後」）。"
)
MAIL_NO_RESULT = "請先選擇核對結果檔（商品資料讀它的「回填後」）。"
MAIL_NO_BACKUP = "請先在視窗最上方按「選擇…」選備援檔（信箱、評等）。"
MAIL_NO_PRICES = "請先在視窗最上方按「選擇…」選價格檔資料夾。"


class NotReady(OperatorError):
    """分頁還不能開始：缺什麼、怎麼補（給作業人員看的中文）。`code` 是核對頁的 `IngestionError` 代碼。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class CheckInputs(NamedTuple):
    book: Path
    prices: Path
    batch: PreparedBatch


class GenericInputs(NamedTuple):
    batch: PreparedBatch
    result: Path


class MailInputs(NamedTuple):
    result: Path
    book: Path
    prices: Path
    batch: PreparedBatch


def check_inputs(term_sheets: Sequence[Path], book: Path | None, prices: Path | None) -> CheckInputs:
    """核對頁載入預覽前：要選了備援檔與價格檔資料夾，說明書 PDF 要在準備好的批次資料夾裡，那裡要有存下來的兩份。"""
    if book is None:
        raise NotReady("backup_missing", MISSING_BACKUP)
    if prices is None:
        raise NotReady("prices_missing", MISSING_PRICES)
    batch = PreparedBatch.of_pdfs(term_sheets)
    if batch is None:
        raise NotReady("batch_missing", NO_BATCH)
    _has_pastes(batch)
    return CheckInputs(book, prices, batch)


def generic_inputs(batch_text: str, result_text: str) -> GenericInputs:
    """放回頁的回填通用開始前：批次資料夾與核對結果檔都要選，批次資料夾裡要有存下來的兩份。"""
    batch_text, result_text = batch_text.strip(), result_text.strip()
    if not batch_text or not result_text:
        raise NotReady("generic_inputs_missing", GENERIC_NEEDS)
    batch = PreparedBatch(Path(batch_text))
    _has_pastes(batch)
    return GenericInputs(batch, Path(result_text))


def mail_inputs(result_text: str, book: Path | None, prices: Path | None) -> MailInputs:
    """寄信草稿頁開始前：要選了核對結果檔、備援檔與價格檔資料夾；核對結果檔所在的資料夾（準備時存兩份的批次資料夾，
    #683、#704）要有存下來的兩份。"""
    result_text = result_text.strip()
    if not result_text:
        raise NotReady("result_missing", MAIL_NO_RESULT)
    if book is None:
        raise NotReady("backup_missing", MAIL_NO_BACKUP)
    if prices is None:
        raise NotReady("prices_missing", MAIL_NO_PRICES)
    result = Path(result_text)
    batch = PreparedBatch(result.parent)
    _has_pastes(batch)
    return MailInputs(result, book, prices, batch)


def _has_pastes(batch: PreparedBatch) -> None:
    missing = batch.missing()
    if missing is not None:
        raise NotReady("paste_missing", missing)

"""`fcn-batch` 指令：批量入口（多份說明書＋參考條件表）的薄包裝。

`--database`（#68）：不給參考條件表，改依 PDF 檔名的 TDCC 從流程資料庫產生（連線設定讀 `.env`），
核對結果檔存好後寫回資料庫；寫回失敗只提示，核對結果檔照樣保留。
`--backup <備援檔.xlsx> --trades <交易明細檔> --orders <起單建檔檔> --price-folder <價格檔資料夾>`（#614、#682、#683、
ADR 0035）：不連資料庫（沒有 `.env` 也能跑），依 PDF 檔名的 TDCC 從備援檔（信箱、評等）、備援視窗存下來的交易明細檔與
起單建檔檔、價格檔算出核對條件（`sp_workflow.backup_source`），不寫回資料庫。
參考條件表、`--database`、`--backup` 三選一；`--trades`、`--orders`、`--price-folder` 只和 `--backup` 一起用，而且一定要給。
結束碼：0 = 整體 PASS；1 = 有 MISMATCH 或 REVIEW_REQUIRED（含未支援上手）；2 = ERROR。
非預期錯誤（「執行錯誤」）畫面只印一行，完整 traceback 記在執行目錄的 `.local/errors/`（同視窗，`error_log`，#627）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .batch import BatchOutcome, failed_batch
from .check_config import DEFAULTS, ConfigPaths
from .condition_source import ConditionSource
from .error_log import ERRORS_FOLDER, SAVED_HINT, ErrorLog
from .ingestion import IngestionError
from .messages import STATUS_ZH
from .saving import SaveReceipt, run_batch
from .schema import CheckStatus

EXIT = {CheckStatus.PASS: 0, CheckStatus.MISMATCH: 1, CheckStatus.REVIEW_REQUIRED: 1, CheckStatus.ERROR: 2}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fcn-batch",
        description=(
            "以參考條件表（Excel 第一張工作表，必要欄都在即可）批量核對多份說明書 PDF；結果存成一份核對結果檔"
            "（「回填後」：說明書與投資人須知都通過、TS、IIS 打 V 並回填 ISIN、發行日、比價日的列；「錯誤清單」：沒通過的說明書與錯訊），"
            "原檔不動；另在執行目錄的 runtime/核對紀錄/ 寫一份內部核對紀錄（JSON）。"
        ),
    )
    p.add_argument(
        "paths",
        type=Path,
        nargs="+",
        metavar="參考條件表 說明書",
        help="參考條件表 Excel（.xlsx），後面接說明書 PDF（可多份；檔名前三碼為上手編號）；用 --database 或 --backup 時只給 PDF",
    )
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "--database",
        action="store_true",
        help="條件從流程資料庫讀（依 PDF 檔名的 TDCC，連線設定讀 .env），存檔後把回填值寫回資料庫",
    )
    source.add_argument(
        "--backup",
        type=Path,
        default=None,
        metavar="備援檔",
        help="條件從備援檔（.xlsx，信箱、評等）算（依 PDF 檔名的 TDCC，不連資料庫、不寫回資料庫）；"
        "要同時給 --trades、--orders、--price-folder",
    )
    p.add_argument(
        "--trades",
        type=Path,
        default=None,
        metavar="交易明細檔",
        help="用 --backup 時交易明細讀這份（備援視窗載入預覽時存在批次資料夾的 交易明細_貼上.txt）",
    )
    p.add_argument(
        "--orders",
        type=Path,
        default=None,
        metavar="起單建檔檔",
        help="用 --backup 時起單建檔讀這份（備援視窗載入預覽時存在批次資料夾的 起單建檔_貼上.txt）",
    )
    p.add_argument(
        "--price-folder",
        type=Path,
        default=None,
        metavar="價格檔資料夾",
        help="用 --backup 時股價讀這個資料夾裡的每日價格檔（YYYYMMDD.xlsx），依 Strike date／交易日自動找對應的那一份",
    )
    p.add_argument("--env-file", type=Path, default=None, help="資料庫連線設定檔（預設同 FCN Workflow 視窗）")
    p.add_argument(
        "--review-standard",
        type=Path,
        default=DEFAULTS.review_standard,
        help=f"審查標準設定檔（預設 {DEFAULTS.review_standard.as_posix()}）",
    )
    p.add_argument(
        "--reference-format",
        type=Path,
        default=DEFAULTS.reference_format,
        help=f"參考條件表格式設定檔（預設 {DEFAULTS.reference_format.as_posix()}）",
    )
    p.add_argument(
        "--issuer-prefixes",
        type=Path,
        default=DEFAULTS.issuer_prefixes,
        help=f"上手編號對照設定檔（預設 {DEFAULTS.issuer_prefixes.as_posix()}）",
    )
    p.add_argument(
        "--exchange-holidays",
        type=Path,
        default=DEFAULTS.exchange_holidays,
        help=f"交易所假日表設定檔（預設 {DEFAULTS.exchange_holidays.as_posix()}）",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=Path("runtime/reports"),
        help="核對結果檔的輸出資料夾（預設 runtime/reports）",
    )
    return p


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _config_paths(args: argparse.Namespace) -> ConfigPaths:
    return ConfigPaths(args.review_standard, args.reference_format, args.issuer_prefixes, args.exchange_holidays)


def _run(args: argparse.Namespace) -> tuple[BatchOutcome, SaveReceipt]:
    reference = args.reference_sheet  # 整批錯誤時記的條件來源：資料庫讀不到條件時沒有檔案可記（#464）
    if args.backup is not None:
        reference = args.backup  # 備援檔讀不到時記備援檔（#614）
    try:
        config = _config_paths(args).load()
        if args.source is not None:
            source = args.source.conditions(args.term_sheets, config.reference_format)
            return run_batch(config, source, args.term_sheets, args.out, root=Path.cwd())
    except IngestionError as e:  # 設定檔有問題、讀不到資料庫或備援檔：整批錯誤，不核對任何說明書
        outcome = failed_batch(reference, e)
        return outcome, SaveReceipt.nothing_to_save(outcome)
    return run_batch(config, args.reference_sheet, args.term_sheets, args.out, root=Path.cwd())


def _database_source(args: argparse.Namespace):
    """流程資料庫的來源（sp_workflow）；`.env` 沒有密碼時在這裡問。核對條件直接從資料庫讀成列，不產生檔案（#445）。"""
    from getpass import getpass

    from sp_workflow.check_source import WorkflowDatabase
    from sp_workflow.database import default_env_path, settings_from_env

    settings = settings_from_env(args.env_file or default_env_path())
    if settings.password is None:
        settings = settings.with_password(getpass(f"{settings.user}@{settings.host} 的資料庫密碼（不顯示）："))
    return WorkflowDatabase(lambda: settings, issuer_prefixes=args.issuer_prefixes)


def _backup_source(args: argparse.Namespace):
    """備援檔的來源（sp_workflow，#614）：不讀 `.env`、不連資料庫；條件在讀預覽時從備援檔算。"""
    from sp_workflow.backup_source import BackupSource

    return BackupSource(args.backup, args.trades, args.orders, args.price_folder, _config_paths(args))


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = _parser()
    args = parser.parse_args(argv)
    backup_only = (
        ("trades", "--trades", "交易明細檔（備援視窗存的 交易明細_貼上.txt）"),
        ("orders", "--orders", "起單建檔檔（備援視窗存的 起單建檔_貼上.txt）"),
        ("price_folder", "--price-folder", "價格檔資料夾（股價讀每日價格檔）"),
    )
    for name, flag, what in backup_only:
        if args.backup is not None and getattr(args, name) is None:
            parser.error(f"用 --backup 時要用 {flag} 指定{what}")
        if args.backup is None and getattr(args, name) is not None:
            parser.error(f"{flag} 只和 --backup 一起用")
    if args.database or args.backup is not None:
        args.reference_sheet, args.term_sheets = None, args.paths
    elif len(args.paths) < 2:
        parser.error("請給參考條件表與至少一份說明書 PDF（或用 --database 從資料庫、--backup 從備援檔讀條件）")
    else:
        args.reference_sheet, args.term_sheets = args.paths[0], args.paths[1:]
    args.source = None
    write_back = ""
    try:
        if args.database:
            args.source = _database_source(args)
        elif args.backup is not None:
            args.source = _backup_source(args)
        outcome, receipt = _run(args)
        if args.source is not None and receipt.sources_unchanged:  # 核對結果檔沒寫成也寫回（#443）；備援檔不寫
            try:
                write_back = args.source.write_back(outcome, receipt)
            except Exception as e:  # 寫回失敗只提示（#68）
                result = "核對結果檔也沒寫成" if receipt.result_file_error else "核對結果檔已存好"
                write_back = f"[警告] 寫回資料庫失敗：{e}；{result}，排除後請重新核對並儲存"
    except Exception as e:  # 非預期錯誤：回報一行、traceback 記在本機（#627），以 ERROR 結束
        root = Path.cwd()  # 同核對紀錄：執行目錄是根目錄
        saved = ErrorLog(root / ERRORS_FOLDER, root).record("fcn-batch", e)
        print(f"執行錯誤：{type(e).__name__}: {e}{f'（{SAVED_HINT}）' if saved else ''}", file=sys.stderr)
        return EXIT[CheckStatus.ERROR]
    for item in outcome.items:  # 「已回填」指回填進核對結果檔；資料庫寫回的結果另印在最後（#443）
        reason = f"  {item.not_filled_reason}" if item.not_filled_reason else ""
        print(f"{item.status_label}  {item.term_sheet.name}{'  已回填' if receipt.filled(item) else ''}{reason}")
    if not outcome.items:  # 整批錯誤：說明是哪個條件來源（資料庫來源沒讀到條件時寫固定文字，#464）
        print(f"條件來源：{outcome.source_name}")
    if isinstance(outcome.source, ConditionSource):  # 備援檔：風險等級待算的原因（#615）
        for note in outcome.source.notes:
            print(note)
    for e in (*outcome.errors, *receipt.errors):
        print(f"  [ERROR] {e.field}：{e.message}", file=sys.stderr)
    print(f"整體狀態：{receipt.status.value}（{STATUS_ZH[receipt.status]}）")
    if receipt.output is not None:
        print(f"核對結果檔：{receipt.output}")
    elif receipt.result_file_error:
        print(f"核對結果檔沒寫成：{receipt.result_file_error}")
    if receipt.record is not None:
        print(f"核對紀錄：{receipt.record}")
    if write_back:
        print(write_back, file=sys.stderr if write_back.startswith("[警告]") else sys.stdout)
    return EXIT[receipt.status]


if __name__ == "__main__":
    raise SystemExit(main())

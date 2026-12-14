"""「5 放回」分頁：選批次資料夾與核對結果檔，把核對通過的 TS／IIS 複製回商品資料夾；登入了資料庫時同時留步驟紀錄（#151）。
放回完成後把通過的 TDCC 帶到「6 寄信草稿」（#281）。
「回填通用」：選 ELN 通用工作簿（有 `ELN待建檔_yyyymm` 分頁）時直接寫回原檔（#691，`sp_workflow.generic_workbook`）：
這批是這頁選的批次資料夾準備清單上的 TDCC，每檔的交易日取資料庫（交易明細和起單建檔要一致），寫之前先確認沒有人開著這份檔；
選的檔沒有 `ELN待建檔_` 分頁時照舊當 ELN 通用回補格式，以 TDCC 從資料庫回填、另存新檔（#364，`sp_workflow.generic_backfill`）。
結果表換成回填通用的欄，再放回時換回來。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from fcn_checker.check_config import ConfigPaths
from fcn_checker.ui import Background, HintBar, NextButton
from sp_workflow.after_write import AfterWrite
from sp_workflow.generic_backfill import DATABASE, GenericReceipt
from sp_workflow.generic_workbook import has_month_sheets
from sp_workflow.local_settings import FolderMemory
from sp_workflow.returning import PENDING_SUFFIX, ReturnReceipt
from sp_workflow.tabs.base import TITLE, BackgroundFactory, DatabaseLogin, Tab, ask_dir, record_note
from sp_workflow.window_actions import fill_generic, fill_generic_workbook, run_return

RETURN_COLUMNS = (("tdcc", "TDCC", 130), ("ts", "TS", 70), ("iis", "IIS", 70), ("reason", "原因", 450))
GENERIC_COLUMNS = (
    ("tdcc", "TDCC", 130),
    ("product", "Product", 100),
    ("filled", "回填（格）", 80),
    ("reason", "原因", 450),
)
GENERIC_MEMORY = "generic_backfill"  # 回填通用上次選的資料夾


class ReturnTab(Tab):
    MAIL_PAGE = "6 寄信草稿"  # 帶入通過 TDCC 的那一頁（完成訊息寫的名稱；備援視窗的步驟編號不同，#617）
    GENERIC_SOURCE = DATABASE  # 回填通用的值從哪裡來（結果表的寫法；備援視窗是核對結果檔，#690）

    def __init__(
        self,
        notebook: ttk.Notebook,
        memory: FolderMemory,
        db: DatabaseLogin,
        on_returned: Callable[[Sequence[str]], bool],
        on_next: Callable[[], None],
        config_paths: Callable[[], ConfigPaths],
        *,
        background: BackgroundFactory = Background,
    ) -> None:
        """on_returned 把通過的 TDCC 帶到寄信草稿頁、回傳是否帶入；on_next 切到寄信草稿頁（#281）；
        config_paths 給回填通用讀參考條件表格式（#364）。"""
        super().__init__(notebook, "放回", RETURN_COLUMNS, db, background)
        self.memory = memory
        self.config_paths = config_paths
        self.on_returned = on_returned
        self.batch_var = tk.StringVar(value=memory.load().get("batch", ""))
        self.result_var = tk.StringVar()
        self.handed_off: tuple[str, str] | None = None  # 從核對帶入的（批次資料夾, 核對結果檔）
        self.status_var.set("選批次資料夾與「核對」分頁存下的核對結果檔，按「放回資料夾」。")

        self.page_header(
            "放回商品資料夾",
            f"把核對通過的 TS／IIS 用標準檔名複製回商品資料夾；沒通過的那份檔名加「{PENDING_SUFFIX}」。",
        )
        self.hint = HintBar(self.frame)
        self.hint.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self.hint.hide()
        body = self.body(self.card(2))
        row = self.field(body, 0, "批次資料夾", self.batch_var, lambda: ask_dir("選擇批次資料夾", self.batch_var))
        row = self.field(body, row, "核對結果檔", self.result_var, self._ask_result)
        self.result_area(body, row)
        self.start_button = ttk.Button(self.buttons, text="放回資料夾", command=self.start, style="Primary.TButton")
        self.start_button.pack(side=tk.LEFT)
        self.generic_button = ttk.Button(self.buttons, text="回填通用", command=self.start_generic)
        self.generic_button.pack(side=tk.LEFT, padx=(12, 0))
        self.next_button = NextButton(self.buttons, "下一步：寄信草稿 →", on_next)
        self.place_table(3)
        for var in (self.batch_var, self.result_var):
            var.trace_add("write", lambda *_: self._hide_hint_if_changed())

    def receive(self, result: Path, batch: Path | None, *, from_page: str = "4 核對") -> None:
        """核對存檔後帶入剛存的核對結果檔與這批的批次資料夾（#76）；不切頁、不自動放回。
        `from_page` 是提示條寫的核對頁名稱（備援視窗的步驟編號不同，#615）。"""
        self.restart()  # 換了一批要放回的，上一次的結果收起來
        self.use_columns(RETURN_COLUMNS)  # 上一次是回填通用時換回放回的欄
        self.next_button.withdraw()
        if batch is not None:
            self.batch_var.set(str(batch))
        self.result_var.set(str(result))
        self.handed_off = (self.batch_var.get(), self.result_var.get())
        where = (
            f"批次資料夾：{batch}"
            if batch is not None
            else "批次資料夾沒有帶入（核對的 PDF 不在同一個批次資料夾），請自己確認。"
        )
        self.hint.show(f"已帶入「{from_page}」剛存的核對結果檔：\n{result}\n{where}")

    def _hide_hint_if_changed(self) -> None:
        """自己改了帶入的批次資料夾或核對結果檔，提示條就收起來。"""
        if self.handed_off is not None and (self.batch_var.get(), self.result_var.get()) != self.handed_off:
            self.handed_off = None
            self.hint.hide()

    def _ask_result(self) -> str:
        return filedialog.askopenfilename(
            title="選擇核對結果檔",
            initialdir=self.batch_var.get() or None,
            filetypes=[("Excel", "*.xlsx"), ("全部檔案", "*.*")],
        )

    def start(self) -> None:
        batch_text, result_text = self.batch_var.get().strip(), self.result_var.get().strip()
        if not batch_text or not result_text:
            messagebox.showerror(TITLE, "請先選擇批次資料夾與核對結果檔。")
            return
        batch, result = Path(batch_text), Path(result_text)

        def starting() -> None:
            self.memory.remember(batch=str(batch))
            self.next_button.withdraw()
            self.use_columns(RETURN_COLUMNS)

        self.runner.run_maybe(  # 沒有連線設定或取消登入：照樣放回，不留步驟紀錄
            lambda settings: run_return(settings, batch, result),
            "放回中…",
            self._done,
            before=starting,
            database_error=lambda returned: returned.recorded.database_error,
        )

    def _busy(self, busy: bool) -> None:
        for button in (self.start_button, self.generic_button):
            button.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def start_generic(self) -> None:
        """回填通用：選 ELN 通用工作簿（直接寫回，#691）或 ELN 通用回補格式（另存新檔，#364），在背景回填。"""
        if self.working:
            return
        chosen = filedialog.askopenfilename(
            title="選擇 ELN 通用工作簿（或 ELN 通用回補格式）",
            initialdir=self.memory.load().get(GENERIC_MEMORY) or None,
            filetypes=[("Excel", "*.xlsm *.xlsx"), ("全部檔案", "*.*")],
        )
        if not chosen:
            return
        source = Path(chosen)
        self.memory.remember(**{GENERIC_MEMORY: str(source.parent)})
        if has_month_sheets(source):
            self._start_workbook(source)
        else:
            self._start_format(source)

    def _start_workbook(self, workbook: Path) -> None:
        """直接寫回 ELN 通用工作簿（#691）：這批取這頁的批次資料夾；寫之前確認沒有人開著這份檔。"""
        batch_text = self.batch_var.get().strip()
        if not batch_text:
            messagebox.showerror(
                TITLE,
                "直接寫回通用工作簿要知道這批是哪幾檔、哪幾天：請先選這批的批次資料夾（有準備清單的那個）。",
            )
            return
        batch, paths = Path(batch_text), self.config_paths()
        if not messagebox.askokcancel(
            TITLE,
            f"會直接寫回這份檔：{workbook.name}\n請先確認沒有人開著這份檔（包括自己的 Excel）。\n\n"
            f"只回填 TDCC 是這批、交易日期是那一檔交易日的列（這批：批次資料夾「{batch.name}」準備清單上的商品，"
            "交易日取資料庫）。表上是公式的格子會直接寫成值。要繼續嗎？",
            icon=messagebox.WARNING,
        ):
            return
        self.memory.remember(batch=str(batch))
        self.runner.run_action(
            lambda settings: fill_generic_workbook(settings, workbook, batch, paths),
            "回填中…",
            self._filled,
            before=self._starting_generic,
        )

    def _start_format(self, source: Path) -> None:
        """ELN 通用回補格式（#364）：選存檔位置（預設在原檔旁、檔名加「_回填」）後回填、另存。"""
        target = self._format_target(source)
        if target is None:
            return
        paths = self.config_paths()
        self.runner.run_action(
            lambda settings: fill_generic(settings, source, target, paths),
            "回填中…",
            self._filled,
            before=self._starting_generic,
        )

    def _format_target(self, source: Path) -> Path | None:
        """回補格式的回填結果存在哪裡（預設在原檔旁、檔名加「_回填」）；取消時 None。"""
        saved = filedialog.asksaveasfilename(
            title="回填結果存成",
            initialdir=str(source.parent),
            initialfile=f"{source.stem}_回填.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel 活頁簿", "*.xlsx")],
        )
        return Path(saved) if saved else None

    def _starting_generic(self) -> None:
        self.next_button.withdraw()
        self.use_columns(GENERIC_COLUMNS)

    def _filled(self, receipt: GenericReceipt) -> None:
        for line in receipt.lines:
            # 覆寫的格子（比價日「-」、公式）也列出，但不算問題（#418）
            why = "；".join((*line.reasons, *line.overwritten))
            self.add_row((line.tdcc, line.product, str(line.filled), why), problem=bool(line.reasons))
        for tdcc, why in receipt.unconfirmed:  # 缺其中一邊、無法確認交易日而沒有回填的檔（#694；只列出，回填不變）
            self.add_row((tdcc, "", "0", f"無法確認交易日（{why}），沒有回填"), problem=True)
        where = self.GENERIC_SOURCE
        kpis = (
            ("回填（格）", receipt.cells, False),
            (f"{where}沒有（檔）", receipt.not_found, receipt.not_found > 0),
            ("有格子沒填或不一致（檔）", receipt.with_reasons, receipt.with_reasons > 0),
            ("有覆寫的格子（檔）", receipt.with_overwrites, False),  # 比價日「-」改成來源日期、公式改成值（#694）
        )
        if receipt.sheets:  # 直接寫回通用工作簿（#691）
            days = "、".join(day.isoformat() for day in receipt.trade_dates)
            status = (
                f"完成：{len(receipt.lines)} 列，回填 {receipt.cells} 格；{where}沒有的 {receipt.not_found} 檔維持空白。"
                f"分頁：{'、'.join(receipt.sheets)}；這批的交易日：{days}。已寫回：{receipt.path}"
            )
        else:
            status = (
                f"完成：{len(receipt.lines)} 檔，回填 {receipt.cells} 格；{where}沒有的 {receipt.not_found} 檔維持空白。"
                f"回填結果：{receipt.path}"
            )
        self.finish(kpis, "\n".join((status, *receipt.notes)))

    def _done(self, result: AfterWrite[ReturnReceipt]) -> None:
        recorded, receipt = result.recorded, result.receipt
        for o in receipt.outcomes:
            self.add_row((o.tdcc, o.ts, o.iis, o.reason), problem=o.blocked or o.pending or bool(o.reason))
        blocked = sum(o.blocked for o in receipt.outcomes)
        pending = sum(o.pending and not o.blocked for o in receipt.outcomes)
        returned = len(receipt.outcomes) - blocked - pending
        kpis = (
            ("已放回或已在（檔）", returned, False),
            ("含待確認（檔）", pending, pending > 0),
            ("不放回（檔）", blocked, blocked > 0),
        )
        status = (
            f"完成：{returned} 個商品已放回或已在、{pending} 個含「{PENDING_SUFFIX}」檔、"
            f"{blocked} 個不放回。放回清單：{receipt.list_path}" + record_note(recorded)
        )
        self.finish(kpis, status)
        # 先顯示這次的結果，再帶入寄信草稿頁（可能先問要不要換，#286）
        self.status_var.set(f"{status}\n{self._hand_off(receipt)}")

    def _hand_off(self, receipt: ReturnReceipt) -> str:
        """把通過的 TDCC（TS、IIS 都用標準檔名放回或已在）帶到寄信草稿頁（#281）；真的帶入了才有下一步。
        回傳寫在完成訊息的一句。"""
        tdccs = list(dict.fromkeys(o.tdcc for o in receipt.outcomes if not o.blocked and not o.pending))
        if not tdccs:
            return "沒有通過的 TDCC（TS、IIS 都用標準檔名放回或已在），寄信草稿頁沒有帶入。"
        if not self.on_returned(tdccs):
            return "寄信草稿頁沒有帶入（正在處理，或保留原本的 TDCC）。"
        self.next_button.offer()
        return f"已把通過的 TDCC {len(tdccs)} 筆帶到「{self.MAIL_PAGE}」。"

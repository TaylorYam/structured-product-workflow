"""「6 寄信草稿」分頁：貼核對通過的 TDCC，在 Outlook 建 TS／IIS 草稿給承作的 FC（#29），同時留步驟紀錄（#151）。
放回完成後帶入通過的 TDCC（#281）。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Sequence
from tkinter import messagebox, ttk

from fcn_checker.ui import Background
from sp_workflow.after_write import AfterWrite
from sp_workflow.daily_import import ImportInfo
from sp_workflow.database import OperatorError
from sp_workflow.local_settings import FolderMemory
from sp_workflow.mail_drafts import DRAFTED, NOT_NEEDED, DraftReceipt, mail_template_from_env
from sp_workflow.tabs.base import TITLE, BackgroundFactory, DatabaseLogin, RootFolder, Tab, ask_dir, record_note
from sp_workflow.window_actions import make_mail_drafts, read_latest_import


class MailDraftTab(Tab):
    """正式視窗的寄信草稿頁；備援視窗（`backup_app.BackupMailTab`，#617）繼承它，換說明、多一個欄位、換資料來源。"""

    READY_TEXT = (
        "貼上核對通過的 TDCC，選結果清單位置，按「建立草稿」（在最上方的根目錄底下找商品資料夾）。只建草稿，不會寄出。"
    )
    DESCRIPTION = "依資料庫的承作 FC 與信箱，在 Outlook 建 TS／IIS 寄信草稿；只建草稿，不會寄出。"
    RETURN_PAGE = "5 放回"  # 帶入 TDCC 的那一頁（提示條寫的名稱）

    def __init__(
        self,
        notebook: ttk.Notebook,
        memory: FolderMemory,
        db: DatabaseLogin,
        root_folder: RootFolder,
        *,
        background: BackgroundFactory = Background,
    ) -> None:
        columns = (("tdcc", "TDCC", 130), ("status", "狀態", 80), ("to", "收件人", 160), ("reason", "原因", 380))
        super().__init__(notebook, "寄信草稿", columns, db, background)
        self.memory = memory
        self.root_folder = root_folder
        self.out_var = tk.StringVar(value=memory.load().get("mail_out", ""))
        self.status_var.set(self.READY_TEXT)

        self.page_header("建立寄信草稿", self.DESCRIPTION)
        self.tdcc_hint(1)  # 從放回帶入的 TDCC
        card = self.card(2)
        self.tdcc_column(card)
        body = self.body(card, column=1)
        row = self.field(
            body,
            0,
            "結果清單位置",
            self.out_var,
            lambda: ask_dir("選擇寄信草稿清單要存在哪裡", self.out_var),
            "寄信草稿清單存在這裡",
        )
        row = self._more_fields(body, row)
        self.result_area(body, row)
        self.start_button = ttk.Button(self.buttons, text="建立草稿", command=self.start, style="Primary.TButton")
        self.start_button.pack(side=tk.LEFT)
        self.place_table(3)

    def _more_fields(self, body: ttk.Frame, row: int) -> int:
        """結果清單位置之後的欄位（子類別加）；回傳下一個可用的列。"""
        return row

    def receive_tdccs(self, tdccs: Sequence[str]) -> bool:
        """放回完成後帶入通過的 TDCC（#281）；回傳是否帶入。不切頁、不自動建草稿。"""
        return self.hand_in_tdccs(
            tdccs,
            "放回通過的 TDCC",
            f"已帶入「{self.RETURN_PAGE}」通過的 TDCC {len(tdccs)} 筆（TS、IIS 都用標準檔名放回或已在），"
            "選好結果清單位置後按「建立草稿」。",
        )

    def _clear_results(self) -> None:
        """帶入新的 TDCC 前收起上一次的結果（#286），狀態列回到說明。"""
        super()._clear_results()
        self.status_var.set(self.READY_TEXT)

    def _busy(self, busy: bool) -> None:
        self.start_button.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def start(self) -> None:
        text = self.tdcc_text.get("1.0", tk.END)
        paths = self.root_folder.with_output(self.out_var, "結果清單位置")
        if paths is None:
            return
        root, out = paths
        try:
            template_path = mail_template_from_env(self.db.env_path)
        except OperatorError as exc:  # 連線設定檔或範本有問題
            messagebox.showerror(TITLE, str(exc), parent=self.master)
            return

        def confirm(info: ImportInfo | None) -> None:
            # 先讓作業人員看到用的是哪一次每日匯入，確認後才建草稿，避免用到舊資料
            question = (
                f"最近一次每日匯入：{_import_text(info)}\n\n要用這份資料建立草稿嗎？"
                if info is not None
                else "資料庫還沒有任何每日匯入紀錄。仍要繼續嗎？"
            )
            if not messagebox.askyesno(TITLE, question, parent=self.master):
                self.status_var.set("已取消，沒有建立任何草稿。")
                return
            self.runner.run_action(
                lambda settings: make_mail_drafts(settings, text, root, out, template_path=template_path),
                "建立草稿中…（在根目錄底下搜尋商品資料夾）",
                self._done,
            )

        self.runner.run_action(
            read_latest_import,
            "讀取最近一次每日匯入…",
            confirm,
            before=lambda: self.memory.remember(mail_out=str(out)),
        )

    def _done(self, result: AfterWrite[DraftReceipt]) -> None:
        receipt = result.receipt
        last = _import_text(receipt.last_import) if receipt.last_import else "沒有匯入紀錄"
        self.show_receipt(receipt, f"最近一次每日匯入：{last}。", record_note(result.recorded))

    def show_receipt(self, receipt: DraftReceipt, source: str, note: str = "") -> None:
        """結果表與完成訊息；`source` 是用的資料（例：最近一次每日匯入），`note` 接在最後（步驟紀錄的提示）。"""
        problems = [o.status not in (DRAFTED, NOT_NEEDED) for o in receipt.outcomes]  # 不需寄送的不算問題
        for o, problem in zip(receipt.outcomes, problems, strict=True):
            # 建了草稿、但風險等級待確認（#239）或價格表有空白（#620）也標出來
            self.add_row((o.tdcc, o.status, "、".join(o.to), o.reason), problem=problem or o.to_confirm)
        drafted = sum(o.status == DRAFTED for o in receipt.outcomes)
        not_drafted = len(receipt.outcomes) - drafted
        status = (
            f"完成：{drafted} 封草稿已建立（在 Outlook 草稿匣，請確認後再寄出）、"
            f"{not_drafted} 檔沒有建立。{source}結果清單：{receipt.list_path}"
        )
        if receipt.unreadable_dirs:
            status += f"\n注意：搜尋時有 {len(receipt.unreadable_dirs)} 個資料夾讀不到（例如 {receipt.unreadable_dirs[0]}），裡面的商品資料夾找不到。"
        status += note
        self.finish((("已建草稿（檔）", drafted, False), ("沒有建立（檔）", not_drafted, any(problems))), status)


def _import_text(info: ImportInfo) -> str:
    return f"{info.imported_at:%Y-%m-%d %H:%M}（第 {info.run_id} 次，{info.file_name}）"

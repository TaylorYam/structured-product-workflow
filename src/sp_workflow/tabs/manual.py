"""「7 人工維護」分頁（#115、#116、#122、#291、#527、#650）：檢查缺資料的商品、補齊或更正資料庫裡的商品條件與交易明細、
人工核對完成（跳過自動核對、鎖住）、更正已鎖住商品的比價日、匯出商品總表。存檔被擋（打開之後資料庫改過）時，再按一次「打開」重讀這一檔（#558）。"""

from __future__ import annotations

import datetime as dt
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from fcn_checker.check_config import ConfigPaths
from fcn_checker.fields import LOOKBACK_FIELD
from fcn_checker.ui import NUMBER_FONT, Background, CopyArea, WrapLabel
from sp_workflow.check_terms import is_vwap
from sp_workflow.database import ConnectionSettings
from sp_workflow.import_config import ImportConfig
from sp_workflow.local_settings import FolderMemory
from sp_workflow.manual_check import (
    BLANK_SLOT,
    AutocallCorrection,
    ManualCheck,
    by_period,
    filled,
    parse_correction,
    parse_entry,
    slot_changes,
)
from sp_workflow.order_terms import format_field
from sp_workflow.preparation import parse_tdccs
from sp_workflow.product_export import ExportReceipt, summary_name
from sp_workflow.product_record import LISTED as REQUIRED_LISTED
from sp_workflow.product_record import PRICING_FIELD, UNDERLYINGS, product_rule
from sp_workflow.product_store import Stored, lookback_text
from sp_workflow.product_terms import Draft, MissingProduct, Receipt
from sp_workflow.status import OrderReview, Pricing
from sp_workflow.tabs.base import (
    CELL_COPY_HINT,
    TITLE,
    BackgroundFactory,
    DatabaseLogin,
    Tab,
    events_text,
    observation_text,
)
from sp_workflow.tabs.cell_table import CellTable
from sp_workflow.tabs.editor import OrderEditor, TradeRowsEditor
from sp_workflow.tabs.forms import Form, ask_form
from sp_workflow.tabs.recalc import calc_status
from sp_workflow.trade_rows import TradeRowsDraft
from sp_workflow.window_actions import (
    AutocallResult,
    Checked,
    ManualCheckResult,
    Opened,
    check_missing,
    correct_autocall_dates,
    export_product_summary,
    manual_check,
    open_product,
    save_product,
)


class MaintenanceTab(Tab):
    """「7 人工維護」（#115、ADR 0017）：檢查缺資料的商品，手動補齊、修改資料庫裡的商品條件。

    左邊是「檢查」的結果（`CellTable`，缺的格子淺紅底），也可以輸入 TDCC 打開任何一檔；右邊是和起單資料頁
    同一套的編輯區。已鎖住的照更正的規則存檔（ADR 0014），還沒鎖住的可以留空白；每次存檔都留紀錄。
    """

    READY_TEXT = "按「檢查」列出還沒鎖住、缺資料的商品；或輸入 TDCC 按「打開」，改任何一檔（包括已鎖住的）。"
    INTROS = {
        OrderReview.LOCKED: (
            "已核對通過、條件已鎖住：存檔照更正的規則，商品維持鎖住、核對結果不動，算過核對條件的商品會重算價格。"
            "不能留空白；Issue date 由 TS 回填，不能改。比價日放錯期別時按「更正比價日…」照說明書改正。"
        ),
        OrderReview.UNLOCKED: (
            "還沒鎖住：存檔寫進資料庫並重算核對條件。必填欄可以先空著（淺紅底），缺欄時核對條件停在待確認、不能核對；"
            "重新匯入起單資料時照舊整檔覆蓋。系統不能自動核對的（例如不支援的上手），自己核對完說明書後按"
            "「人工核對完成…」輸入 ISIN 與比價日，鎖住後就會比價。"
        ),
        OrderReview.TRADES_ONLY: (
            "資料庫還沒有這檔的商品條件（只有交易明細）：存檔時新增，上手依上手編號對照。"
            "必填欄可以先空著，缺欄時核對條件停在待確認、不能核對。"
        ),
    }
    LISTED = REQUIRED_LISTED  # 列出的欄：任一商品種類的必填欄（共同的必填欄加上配息門檻，#367、#434）
    COLUMNS = (("issuer", "上手"), ("status", "狀態"), *((name, name) for name in LISTED))

    def __init__(
        self,
        notebook: ttk.Notebook,
        memory: FolderMemory,
        db: DatabaseLogin,
        config_paths: Callable[[], ConfigPaths],
        *,
        background: BackgroundFactory = Background,
    ) -> None:
        super().__init__(notebook, "人工維護", (), db, background)
        self.memory = memory
        self.config_paths = config_paths
        self.config: ImportConfig | None = None  # 最近一次檢查或打開時讀的設定
        self.stored: Stored | None = None  # 打開時資料庫存的這檔（人工核對帶出已有的 ISIN、比價日）
        self.checked: dict[str, MissingProduct] = {}  # 最近一次檢查的結果（依 TDCC 排）
        self.status_var.set(self.READY_TEXT)

        self.page_header(
            "維護商品條件",
            "檢查還缺資料的商品，手動補齊或修改資料庫裡的商品條件；已鎖住的照更正的規則，每次存檔都留紀錄。",
        )
        self.header.grid_configure(columnspan=3)
        body = self.body(self.card(1))
        title = ttk.Frame(body, style="CardBody.TFrame")
        title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        ttk.Label(title, text="TDCC", style="Card.TLabel").pack(side=tk.LEFT)
        ttk.Label(title, text="直接打開任何一檔，包括已鎖住、沒缺資料的", style="CardMuted.TLabel").pack(
            side=tk.LEFT, padx=(10, 0)
        )
        self.tdcc_var = tk.StringVar()
        entry = ttk.Entry(body, textvariable=self.tdcc_var, width=18, font=(NUMBER_FONT, 11))
        entry.grid(row=1, column=0, sticky="w")
        entry.bind("<Return>", lambda _event: self.open_typed())
        self.open_button = ttk.Button(body, text="打開", command=self.open_typed)
        self.open_button.grid(row=1, column=1, sticky="w", padx=(8, 0))
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        self.result_area(body, 2)
        self.check_button = ttk.Button(self.buttons, text="檢查", command=self.check, style="Primary.TButton")
        self.check_button.pack(side=tk.LEFT)
        self.summary_button = ttk.Button(self.buttons, text="匯出商品總表…", command=self.export_summary)
        self.summary_button.pack(side=tk.LEFT, padx=(8, 0))

        self.cell_area = CopyArea(self.frame, CELL_COPY_HINT)  # #121
        self.cell_area.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(16, 0))
        self.cells = CellTable(self.cell_area.card, ("tdcc", "TDCC"), self.COLUMNS, self._selected)
        self.cells.grid(row=0, column=0, sticky="nsew")
        self.frame.rowconfigure(2, weight=1)
        self.frame.columnconfigure(2, weight=1)
        side = ttk.Frame(self.frame)
        side.grid(row=1, rowspan=2, column=2, sticky="nsew", padx=(16, 0))  # 從卡片那一列拉到底
        self.intro_var = tk.StringVar()
        intro = WrapLabel(side, textvariable=self.intro_var, style="Muted.TLabel", justify=tk.LEFT)
        intro.pack(anchor="w", fill=tk.X)
        side.bind("<Configure>", lambda event: intro.configure(wraplength=max(240, event.width - 20)))
        self.editor = OrderEditor(
            side,
            lambda: self.config,
            self._edited,
            placeholder="點左邊的商品，或輸入 TDCC 打開",
        )
        self.editor.pack(fill=tk.BOTH, expand=True, pady=(6, 8))
        self.trade_editor = TradeRowsEditor(self.editor, lambda trades: self._edited_tdcc(trades.tdcc))
        actions = ttk.Frame(side, style="Card.TFrame", padding=(14, 10))
        actions.pack(fill=tk.X)
        actions.columnconfigure(1, weight=1)
        ttk.Label(actions, text="原因（選填）", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.reason_var = tk.StringVar()
        self.reason_entry = ttk.Entry(actions, textvariable=self.reason_var)
        self.reason_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        buttons = ttk.Frame(actions, style="CardBody.TFrame")
        buttons.grid(row=1, column=0, columnspan=2, sticky="e", pady=(10, 0))
        self.save_button = ttk.Button(buttons, text="存檔", command=self.save, style="Primary.TButton")
        self.save_button.pack(side=tk.LEFT)
        self.manual_check_button = ttk.Button(buttons, text="人工核對完成…", command=self.manual_check)
        self.manual_check_button.pack(side=tk.LEFT, padx=(8, 0))
        self.autocall_button = ttk.Button(buttons, text="更正比價日…", command=self.correct_autocall)
        self.autocall_button.pack(side=tk.LEFT, padx=(8, 0))
        self._busy(False)

    def _busy(self, busy: bool) -> None:
        """處理中：按鈕與編輯區都不能用；還沒打開任何一檔時不能存檔。

        做完時檢查結果選回打開的那一檔（處理中點了別列、讀不到要打開的那一檔時都選回來）。
        """
        if not busy:
            self.cells.select(self._current_tdcc())
        self.editor.set_frozen(busy)
        self.trade_editor.set_frozen(busy)
        state = tk.DISABLED if busy else tk.NORMAL
        for widget in (self.check_button, self.open_button, self.summary_button):
            widget.configure(state=state)
        has_draft = state if self.editor.draft is not None else tk.DISABLED
        for widget in (self.save_button, self.reason_entry):
            widget.configure(state=has_draft)
        review = None if self.editor.draft is None else self.editor.draft.review
        self.manual_check_button.configure(state=state if review == OrderReview.UNLOCKED else tk.DISABLED)
        self.autocall_button.configure(state=state if review == OrderReview.LOCKED else tk.DISABLED)

    def has_unsaved(self) -> bool:
        """有改過、還沒存檔的內容（先把編輯區還沒解讀的輸入解讀掉），包括交易明細。"""
        self.editor.commit()
        self.trade_editor.commit()
        draft, trades = self.editor.draft, self.trade_editor.trades
        terms = draft is not None and bool(draft.edits() or draft.input_errors)
        return terms or (trades is not None and bool(trades.edits() or trades.has_input_errors()))

    def _may_discard(self, action: str) -> bool:
        return not self.has_unsaved() or messagebox.askyesno(
            TITLE,
            f"人工維護頁有改過、還沒存檔的內容，{action}後會不見。\n\n確定要繼續嗎？",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        )

    def _current_tdcc(self) -> str | None:
        return None if self.editor.draft is None else self.editor.draft.tdcc

    # ---------- 檢查 ----------

    def check(self) -> None:
        paths = self.config_paths()
        self.runner.run_action(
            lambda settings: check_missing(settings, paths), "檢查中…", self._checked, clear=False, before=self.restart
        )

    def _checked(self, result: Checked) -> None:
        self.config = result.config
        self.checked = {product.tdcc: product for product in result.products}
        self._fill_cells()
        found = len(self.checked)
        new = sum(product.status == OrderReview.TRADES_ONLY for product in self.checked.values())
        if found:
            status = (
                f"檢查完了：{found} 檔還沒鎖住而且缺資料（其中 {new} 檔只有交易明細）。"
                "缺的格子是淺紅底，點一列在右邊補齊。"
            )
        else:
            status = "檢查完了：沒有還沒鎖住、缺資料的商品。"
        self.finish((("缺資料（檔）", found, found > 0), ("只有交易明細（檔）", new, False)), status)

    def _fill_cells(self) -> None:
        rows = [
            (
                product.tdcc,
                {
                    "issuer": product.issuer,
                    "status": product.status,
                    **{name: format_field(product.values.get(name)) for name in self.LISTED},
                },
                product.missing,
            )
            for product in self.checked.values()
        ]
        self.cells.set_rows(rows)
        self.cells.select(self._current_tdcc())

    # ---------- 匯出商品總表（#291；匯出商品條件 #122 已拿掉，#558） ----------

    def export_summary(self) -> None:
        """選存放位置，把資料庫所有商品照新商品總表的欄位匯出成 Excel；按取消時不連資料庫。"""
        self._export(
            "匯出商品總表",
            summary_name(),
            lambda settings, path: export_product_summary(settings, path),  # 寫成呼叫，參數契約才檢查得到（#208）
            "匯出商品總表中…",
            "商品總表",
        )

    def _export(
        self,
        title: str,
        name: str,
        action: Callable[[ConnectionSettings, Path], ExportReceipt],
        busy: str,
        what: str,
    ) -> None:
        """匯出：選檔（記住上次的資料夾）、背景匯出、狀態列寫匯出了什麼（`what`）。"""
        if self.working:
            return
        chosen = filedialog.asksaveasfilename(
            title=title,
            initialdir=self.memory.load().get("product_export") or None,
            initialfile=name,
            defaultextension=".xlsx",
            filetypes=[("Excel 活頁簿", "*.xlsx")],
            parent=self.master,
        )
        if not chosen:
            return
        path = Path(chosen)
        unsaved = self.has_unsaved()

        def starting() -> None:
            self.memory.remember(product_export=str(path.parent))
            self.mark_done(False)

        self.runner.run_action(
            lambda settings: action(settings, path),
            busy,
            lambda result: self._exported(result, unsaved, what),
            clear=False,
            before=starting,
        )

    def _exported(self, result: ExportReceipt, unsaved: bool, what: str) -> None:
        status = f"已匯出資料庫的{what}{result.count} 檔：{result.path}"
        if unsaved:
            status += "\n注意：畫面上還沒存檔的修改不在匯出檔裡。"
        self.status_var.set(status)
        self.mark_done(True)

    # ---------- 打開 ----------

    def _selected(self, tdcc: str) -> None:
        if self.working or tdcc == self._current_tdcc():
            self.cells.select(self._current_tdcc())
            return
        self.open(tdcc)

    def open_typed(self) -> None:
        tdccs = parse_tdccs(self.tdcc_var.get())
        if len(tdccs) != 1:
            messagebox.showerror(TITLE, "請輸入一筆 TDCC。", parent=self.master)
            return
        self.open(tdccs[0])

    def open(self, tdcc: str) -> None:
        """讀這檔目前的條件到右邊；有改過、還沒存檔的先問。打開的就是同一檔時也重讀（存檔被擋時用，#558）。"""
        if self.working or not self._may_discard(f"打開 {tdcc}"):
            self.cells.select(self._current_tdcc())
            return
        paths = self.config_paths()
        if not self.runner.run_action(
            lambda settings: open_product(settings, tdcc, paths), f"讀取 {tdcc} 的條件中…", self._opened, clear=False
        ):
            self.cells.select(self._current_tdcc())

    def _opened(self, result: Opened) -> None:
        self.config = result.config
        self.stored = result.stored
        self.tdcc_var.set(result.draft.tdcc)  # 從檢查結果點開的也填上，存檔被擋時再按「打開」就重讀這一檔（#558）
        self._show(result.draft, result.trades)
        if shown := lookback_text(result.stored):  # 回顧期初價格由比價寫入，只顯示（#374）
            self.intro_var.set(f"{self.intro_var.get()}\n回顧期初價格（比價算出，執行價已改成回顧執行價）：{shown}")
        self.status_var.set(f"已打開 {result.draft.tdcc}（{result.draft.review}），改好按「存檔」。")

    def _show(self, draft: Draft, trades: TradeRowsDraft | None) -> None:
        self.editor.fixed = draft.fixed
        self.editor.typed = {}
        self.editor.show(draft)
        self.trade_editor.show(trades)
        self.intro_var.set(self.INTROS[draft.review])
        self.reason_var.set("")

    def _edited(self, draft: Draft) -> None:
        self._edited_tdcc(draft.tdcc)

    def _edited_tdcc(self, tdcc: str) -> None:
        self.mark_done(False)
        self.status_var.set(f"{tdcc} 有改過、還沒存檔。")

    # ---------- 存檔 ----------

    def save(self) -> None:
        draft, trades, config = self.editor.draft, self.trade_editor.trades, self.config
        if self.working or draft is None or config is None:
            return
        self.editor.commit()
        self.trade_editor.commit()
        reason = self.reason_var.get()
        self.runner.run_action(  # 出錯時畫面上的值不動，可以改好再存，或再按「打開」重讀
            lambda settings: save_product(settings, draft, config, trades=trades, reason=reason),
            f"存檔中…（{draft.tdcc}）",
            self._saved,
            clear=False,
            before=lambda: self.mark_done(False),
        )

    def _saved(self, result: Receipt) -> None:
        draft = self.editor.draft
        if result.saved and draft is not None:
            # 已換成資料庫存的值：黃色的差異清掉，只有交易明細的新增了商品條件時變成未鎖住
            self._show(draft, self.trade_editor.trades)
        if result.correction_id is not None and draft is not None:
            self._update_checked(result, draft)
        self.status_var.set(correction_text(result))
        self.mark_done(result.saved)

    def _update_checked(self, receipt: Receipt, draft: Draft) -> None:
        """檢查結果裡有這檔時跟著更新：補齊了就拿掉，還缺的寫入後的值與缺的欄。"""
        if receipt.tdcc not in self.checked:
            return
        if receipt.missing:
            listed = self.checked[receipt.tdcc]
            self.checked[receipt.tdcc] = MissingProduct(
                receipt.tdcc, listed.issuer, OrderReview.UNLOCKED, dict(draft.values), receipt.missing
            )
        else:
            del self.checked[receipt.tdcc]
        self._fill_cells()

    # ---------- 人工核對完成（#527） ----------

    def manual_check(self) -> None:
        """還沒鎖住的商品：自己核對完說明書後輸入 ISIN、比價日（VWAP 加進場價），寫入、鎖住、比價。"""
        draft, config = self.editor.draft, self.config
        if self.working or draft is None or config is None or draft.review != OrderReview.UNLOCKED:
            return
        if self.has_unsaved():
            messagebox.showerror(TITLE, "有改過、還沒存檔的內容，請先存檔再人工核對。", parent=self.master)
            return
        stored = self.stored if self.stored is not None and self.stored.tdcc == draft.tdcc else None
        vwap = is_vwap(draft.values.get(PRICING_FIELD))
        underlyings = [(n, str(code)) for n, name in enumerate(UNDERLYINGS, 1) if (code := draft.values.get(name))]
        final = draft.values.get("Final valuation date")
        rule = product_rule(draft.values.get("Product"))  # 有回顧期間的商品種類（BEN）提醒先填回顧結束日
        form = ManualCheckForm(
            self.master,
            draft.tdcc,
            isin=(stored.isin if stored else None) or "",
            autocall=by_period(stored.autocall or {}) if stored else [],
            final=final if isinstance(final, dt.date) else None,
            vwap=underlyings if vwap else (),
            reason=self.reason_var.get(),
            seen=draft.stored,
            lookback=rule is not None and rule.has_term(LOOKBACK_FIELD),
        )
        entry = ask_form(form)
        if not isinstance(entry, ManualCheck):
            return
        prices = "與各標的的價格" if entry.initial else ""
        days = filled(entry.autocall)
        slots = "、".join(f"比價日_{slot} {day}" for slot, day in days)
        if not messagebox.askyesno(
            TITLE,
            f"確定 {draft.tdcc} 已經人工核對過說明書？\n\n"
            f"會寫入 ISIN {entry.isin}、{len(days)} 個比價日{prices}，然後鎖住（跳過自動核對），接著比價。\n"
            f"比價日照期別放：{slots}（其他期別空白）。\n"
            "鎖住後商品條件只能照更正的規則改。",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        ):
            return
        self.runner.run_action(
            lambda settings: manual_check(settings, entry, config),
            f"人工核對寫入中…（{draft.tdcc}）",
            self._manual_checked,
            clear=False,
            before=lambda: self.mark_done(False),
        )

    def _manual_checked(self, result: ManualCheckResult) -> None:
        tdcc = result.receipt.tdcc
        text = (
            f"已人工核對並鎖住 {tdcc}（寫入 {result.receipt.changes} 個值）。"
            f"{observation_text(result.observation, '鎖住')}"
        )
        if self.checked.pop(tdcc, None) is not None:
            self._fill_cells()
        paths = self.config_paths()

        def reopened(opened: Opened) -> None:  # 重新打開：畫面換成鎖住後（更正）的規則
            self._opened(opened)
            self.status_var.set(text)
            self.mark_done(True)

        self.runner.run_action(
            lambda settings: open_product(settings, tdcc, paths), f"重新讀取 {tdcc}…", reopened, clear=False
        )

    # ---------- 更正已鎖住商品的比價日（#650） ----------

    def correct_autocall(self) -> None:
        """已鎖住的商品：照期別重新輸入比價日，寫入改了的格子、留紀錄、比價；商品維持鎖住。"""
        draft, config, stored = self.editor.draft, self.config, self.stored
        if self.working or draft is None or config is None or draft.review != OrderReview.LOCKED:
            return
        if stored is None or stored.tdcc != draft.tdcc:
            return
        if self.has_unsaved():
            messagebox.showerror(TITLE, "有改過、還沒存檔的內容，請先存檔再更正比價日。", parent=self.master)
            return
        before = stored.autocall or {}
        final = draft.values.get("Final valuation date")
        form = AutocallForm(
            self.master,
            draft.tdcc,
            autocall=by_period(before),
            final=final if isinstance(final, dt.date) else None,
            reason=self.reason_var.get(),
            seen=draft.stored,
        )
        entry = ask_form(form)
        if not isinstance(entry, AutocallCorrection):
            return
        changes = slot_changes(before, entry.autocall)
        if not changes:
            self.status_var.set(f"{draft.tdcc} 沒有改任何比價日，沒有寫入。")
            return
        listed = _dates_text(changes, "\n")
        if not messagebox.askyesno(
            TITLE,
            f"確定照說明書更正 {draft.tdcc} 的比價日？\n\n{listed}\n\n商品維持鎖住、核對結果不動；寫入後比價全部。",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        ):
            return
        self.runner.run_action(
            lambda settings: correct_autocall_dates(settings, entry, config),
            f"更正比價日中…（{draft.tdcc}）",
            self._autocall_corrected,
            clear=False,
            before=lambda: self.mark_done(False),
        )

    def _autocall_corrected(self, result: AutocallResult) -> None:
        text = autocall_text(result)
        if not result.receipt.saved:
            self.status_var.set(text)
            self.mark_done(True)
            return
        tdcc, paths = result.receipt.tdcc, self.config_paths()

        def reopened(opened: Opened) -> None:  # 重新打開：帶出更正後的比價日
            self._opened(opened)
            self.status_var.set(text)
            self.mark_done(True)

        self.runner.run_action(
            lambda settings: open_product(settings, tdcc, paths), f"重新讀取 {tdcc}…", reopened, clear=False
        )


class _DatesForm(Form):
    """有比價日輸入框的視窗（人工核對完成、更正比價日）：一行一期、照期別，沒有比價日的期別寫「-」（#648）。"""

    dates: tk.Text

    def dates_field(self, autocall: Sequence[dt.date | None], final: dt.date | None) -> None:
        self.label("比價日")
        self.dates = tk.Text(self.body, width=20, height=12, font=(NUMBER_FONT, 10), undo=True)
        self.dates.insert("1.0", "\n".join(BLANK_SLOT if day is None else day.isoformat() for day in autocall))
        self.dates.grid(row=self.row, column=1, sticky="w", pady=(0, 4))
        self.dates.bind("<Return>", self._newline)  # Enter 換行，不送出
        self.fields.append(self.dates)
        self.row += 1
        shown = "空白" if final is None else final.isoformat()
        self.note(
            "一行一期、照期別（第 n 行是比價日_n），1～12 期；沒有比價日的期別寫 -；"
            f"最後一個要等於 Final valuation date {shown}。"
        )
        self.note(
            "照說明書核對回填的放法：每期觀察從第一個可提前出場期起每期都填；每日觀察填第一個可提前出場期與最後一期"
            "（天期那一期，例如 6 個月放第 6 行），中間寫 -；每日觀察的 KO 每期往下降從第一個可提前出場期起填每一期的結束日，Non-Call 期間的期別寫 -。"
        )

    def _newline(self, _event: tk.Event) -> str:
        self.dates.insert(tk.INSERT, "\n")
        return "break"


class ManualCheckForm(_DatesForm):
    """人工核對完成的輸入視窗：ISIN、比價日（一行一期，照期別；沒有比價日的期別寫「-」，#648）、
    期初定價 VWAP 時各標的的進場價。"""

    def __init__(
        self,
        parent: tk.Misc,
        tdcc: str,
        *,
        isin: str,
        autocall: Sequence[dt.date | None],
        final: dt.date | None,
        vwap: Sequence[tuple[int, str]],
        reason: str,
        seen: Mapping[str, object] | None = None,
        lookback: bool = False,
    ) -> None:
        super().__init__(parent, f"人工核對完成：{tdcc}")
        self.tdcc, self.reason, self.seen = tdcc, reason, seen
        self.note(
            "自己核對完說明書後，照說明書輸入下面的值。按確定會先檢查，再問一次才寫入、鎖住（跳過自動核對），接著比價。"
        )
        self.isin_var = self.entry("ISIN", isin, width=20)
        self.dates_field(autocall, final)
        if lookback:
            self.note(
                "BEN：說明書有回顧期間（lookback）時，先在編輯區填 Lookback end date 存檔再按這裡；鎖住後比價照它算。"
            )
        self.prices: dict[int, tk.StringVar] = {}
        if vwap:
            self.note("期初定價是 VWAP：輸入說明書上各標的的進場價，執行價、KI、KO 價依比例算。")
        for seq, code in vwap:
            self.prices[seq] = self.entry(f"UL_{seq} {code} 進場價", "", width=16)
        self.finish_layout()

    def read(self) -> ManualCheck:
        return parse_entry(
            self.tdcc,
            self.isin_var.get(),
            self.dates.get("1.0", tk.END),
            {seq: var.get() for seq, var in self.prices.items()},
            self.reason,
            self.seen,
        )


class AutocallForm(_DatesForm):
    """更正已鎖住商品的比價日（#650）：帶出資料庫目前的比價日（照格子，空白的期別帶「-」），照說明書改正。"""

    def __init__(
        self,
        parent: tk.Misc,
        tdcc: str,
        *,
        autocall: Sequence[dt.date | None],
        final: dt.date | None,
        reason: str,
        seen: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(parent, f"更正比價日：{tdcc}")
        self.tdcc, self.reason, self.seen, self.opened = tdcc, reason, seen, tuple(autocall)
        self.note(
            "已鎖住的商品：照說明書把比價日放到正確的期別。按確定會先檢查，再列出改了哪幾格問一次才寫入；"
            "商品維持鎖住、核對結果不動，接著比價。"
        )
        self.dates_field(autocall, final)
        self.finish_layout()

    def read(self) -> AutocallCorrection:
        return parse_correction(self.tdcc, self.dates.get("1.0", tk.END), self.reason, self.seen, self.opened)


def autocall_text(result: AutocallResult) -> str:
    """更正比價日的結果：改了哪幾格、紀錄編號、這檔比價後的狀態。已出場、事件全部來自比價的重新比價，寫出事件怎麼變
    （#660）；有非比價來源事件的提醒存續事件不會跟著改。"""
    receipt = result.receipt
    if not receipt.saved:
        return f"{receipt.tdcc} 沒有改任何比價日，沒有寫入。"
    text = (
        f"已更正 {receipt.tdcc} 的比價日（第 {receipt.correction_id} 次更正）：{_dates_text(receipt.changes)}。"
        "商品維持鎖住，核對結果沒有變。"
    )
    if result.observation is not None:
        text += "\n" + observation_text(result.observation, "更正")
        found = result.observation.receipt
        mine = [r for r in (found.results if found else ()) if r.tdcc == receipt.tdcc]
        if mine:
            reason = f"（{mine[0].reason}）" if mine[0].reason else ""
            text += f"這檔比價：{mine[0].status}{reason}。"
    if receipt.exited and receipt.revisit:
        text += "\n" + _revisited_text(result)
    elif receipt.exited:
        text += (
            f"\n注意：這檔已出場（{receipt.exited}），不再比價，存續事件不會跟著改；"
            "結果和上手通知不同時，到「8 進度」提出異議。"
        )
    return text


def _revisited_text(result: AutocallResult) -> str:
    """已出場、事件全部來自比價的商品更正比價日後重新比價（#660）：出場事件怎麼變。事件清掉時，重比結果是在庫才寫
    變回在庫；待確認、等股價還沒有結論，寫出實際狀態、請作業人員確認（#696）。"""
    receipt = result.receipt
    found = None if result.observation is None else result.observation.receipt
    if found is None:
        return (
            f"注意：這檔已出場（{receipt.exited}），比價沒有跑，出場事件沒有重新比；"
            "結果和上手通知不同時，到「8 進度」提出異議。"
        )
    if any(tdcc == receipt.tdcc for tdcc, _ in found.errors):
        return f"注意：這檔已出場（{receipt.exited}），重新比價後的出場事件寫不進去，存續事件沒有變。"
    change = next((c for c in found.changes if c.tdcc == receipt.tdcc), None)
    if change is None:
        return f"這檔已出場（{receipt.exited}），照更正後的比價日重新比價，結果相同，出場事件沒有變。"
    if not change.current:
        cleared = events_text(change.previous)
        state = next((r for r in found.results if r.tdcc == receipt.tdcc), None)
        if state is not None and state.status == Pricing.ON_BOOK:
            return f"這檔照更正後的比價日重新比價，不再出場：出場事件（{cleared}）已清掉、變回在庫。"
        status = "" if state is None else f"，結果{state.status}" + (f"（{state.reason}）" if state.reason else "")
        return f"注意：這檔照更正後的比價日重新比價{status}，還沒有結論：原本的出場事件（{cleared}）已清掉，請確認。"
    return (
        f"這檔照更正後的比價日重新比價，出場事件由 {events_text(change.previous)} 改為 {events_text(change.current)}。"
    )


def _dates_text(changes: Iterable[tuple[str, dt.date | None, dt.date | None]], sep: str = "、") -> str:
    return sep.join(f"{item} {before or '空白'} → {after or '空白'}" for item, before, after in changes)


def correction_text(receipt: Receipt) -> str:
    """人工維護存檔（已鎖住的是更正）的結果：改了什麼（前 → 後）、重算後的核對條件、對不到信箱的 FC 名字。"""
    if not receipt.saved:
        return f"{receipt.tdcc} 沒有改任何欄位，沒有寫入。"
    tdcc, text = receipt.tdcc, ""
    changes = _changes_text(receipt.changes)
    if receipt.correction_id is not None and receipt.locked:
        text += f"已更正 {tdcc}（第 {receipt.correction_id} 次更正）：{changes}。"
    elif receipt.correction_id is not None:
        action = "新增" if receipt.created else "存檔"
        text += f"已{action} {tdcc} 的商品條件（第 {receipt.correction_id} 筆紀錄）：{changes}。"
    if receipt.trade_correction_id is not None:
        rows = _changes_text(
            (f"第 {seq} 列 {name}", before, after) for seq, name, before, after in receipt.trade_changes
        )
        text += f"已改 {tdcc} 的交易明細（第 {receipt.trade_correction_id} 筆紀錄）：{rows}。"
        if receipt.correction_id is None and receipt.changes:
            text += f"重算後改變的價格：{changes}。"
    if receipt.locked:
        text += "商品維持鎖住，核對結果沒有變。"
    if receipt.calc is not None:
        text += f"\n核對條件重算後：{calc_status(receipt.calc)}。"
    if receipt.exited:
        text += (
            f"\n注意：這檔已出場（{receipt.exited}），不再比價，存續事件不會跟著改；"
            "結果和上手通知不同時，到「8 進度」提出異議。"
        )
    if receipt.unmatched:
        names = "、".join(receipt.unmatched)
        text += f"\n注意：FC 名字對不到信箱：{names}（寄信草稿找不到收件人；請確認名字或在信箱表補上）。"
    return text


def _changes_text(changes: Iterable[tuple[str, object, object]]) -> str:
    return "、".join(
        f"{name} {format_field(before) or '空白'} → {format_field(after) or '空白'}" for name, before, after in changes
    )

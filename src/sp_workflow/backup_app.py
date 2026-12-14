"""FCN 備援核對視窗（#615、#617、#683、#704、ADR 0035、路線圖 #611）：維護者不在、沒有資料庫時，其他作業人員用固定的
備援檔（信箱、評等）、在準備頁貼上的交易明細與起單建檔和價格檔做準備、核對、放回、寄信草稿。

和正式的 FCN Workflow（`sp_workflow.app`）同一個外殼與分頁，只放四步，沒有「維護」「分析」選單，正式視窗不變：
- 視窗標題與頁首寫「FCN 備援核對（不寫資料庫）」，和正式視窗分得開。
- 最上方三列：根目錄（同正式視窗）、備援檔（信箱、評等，不用每天換，#683）與價格檔資料夾（#682：股價讀每天早上更新的
  價格檔，程式依每檔的 Strike date／交易日自動找對應日期的那一份；作業人員只選資料夾，不選檔）。
- 準備頁（`BackupPrepareTab`，#704）由上到下是「交易明細」「起單建檔」兩個固定表頭的貼上表格（`PasteGrid`）、
  輸出位置與「開始準備」：作業人員從 Excel 複製資料列（不含表頭）貼上；表格只能貼上、刪除選的列、清空。
  Ctrl+V、右鍵或「貼上」按鈕優先讀剪貼簿裡 Excel 的完整值（`backup_paste.clipboard_xml`、`xml_text`），沒有時才讀
  純文字，並在表格上方提示小數位可能被四捨五入。TDCC 不另外貼：交易明細和起單建檔交叉比對
  （`backup_paste.prepare_list`），按「開始準備」時兩份內容補上表頭存進新的批次資料夾（`backup_paste.prepare_pasted`），
  核對、放回的回填通用與寄信草稿都讀那兩份。準備完之後再改表格不影響這批（要用新內容就重新準備）。
- 記住路徑（#633）：根目錄、備援檔、價格檔資料夾、準備頁的輸出位置與寄信草稿頁的結果清單位置，選好就記在每個人本機的設定
  （`%APPDATA%\\FCN備援核對\\.local\\`；啟動時有傳 `--install-root` 就放它底下的 `.local/`），下次開視窗自動帶入。
  記住的路徑已經找不到時（搬走、改名、公槽沒連上）那一欄留空、準備頁的提示條請作業人員重選，其他欄照常帶入；
  記住的值不刪，連得上時下次照常帶入。第一次開（本機還沒選過）時根目錄、備援檔、價格檔資料夾帶入寫死的公槽路徑
  （`DEFAULT_PATHS`，#706）；選過就以記住的為準，預設不寫進本機的紀錄。
- 核對頁的條件來源固定是備援檔、批次資料夾裡準備時存的兩份貼上內容加價格檔（`BackupChoice` →
  `backup_source.BackupSource`），不出現「資料庫」選項：沒選備援檔或價格檔資料夾、PDF 不在準備好的批次資料夾、
  存下來的內容不能用時載入預覽會說清楚；換備援檔或價格檔資料夾時預覽與結果失效
  （同換檔）；讀不了或格式不對時顯示讀取的訊息。載入預覽之後備援檔、存下來的兩份貼上檔或用到的價格檔有變，核對、
  存檔、回報包前擋下、要求重新載入。
  存檔照舊存進批次資料夾，不寫回資料庫（畫面寫 `NO_WRITE_BACK`）。風險等級待算的原因寫在核對頁的狀態列。
- 準備、放回照現行，但從不登入資料庫（`NoDatabase`）：不讀 `.env`、不問密碼、不留步驟紀錄。
- 放回頁的「回填通用」（#690）同正式視窗的按鈕與流程，但不連資料庫（`BackupReturnTab`）：選 ELN 通用工作簿時直接寫回
  原檔（核心同正式視窗 #691），回填值讀這頁選的核對結果檔「回填後」，這批是這頁選的批次資料夾準備清單上的 TDCC，
  每檔的交易日讀那個批次資料夾存下來的交易明細與起單建檔（兩邊不同時整份不寫）；選到沒有 `ELN待建檔_` 分頁的檔時
  照舊當 ELN 通用回補格式另存。放回完成後把通過的 TDCC 連同放回用的核對結果檔帶到寄信草稿頁（同正式視窗）。
- 核對存檔後，放回頁與寄信草稿頁的「核對結果檔」都帶入剛存的那份（#633；仍可按「選擇…」換）。剛開視窗、
  還沒核對時寄信草稿頁的核對結果檔是空的，不帶舊檔。
- 寄信草稿頁（`BackupMailTab`，#617）：寄信條件、收件人與副本、範本填值同正式視窗，商品資料讀核對結果檔「回填後」，
  FC 讀核對結果檔同一個批次資料夾裡準備時存的交易明細（#683、#704）、信箱讀最上方的備援檔、風險等級的波動率讀最上方的價格檔
  資料夾（`backup_mail`）；範本用內建的，只建草稿、不寄出。
- 打包的執行檔（#612，`sp_workflow.backup_package`）在視窗標題後面加上打包的版本（commit 與打包時間）。
"""

from __future__ import annotations

import argparse
import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from fcn_checker import error_log
from fcn_checker.ingestion import IngestionError
from fcn_checker.panel import CheckTab
from fcn_checker.panel_workflow import PanelSession
from fcn_checker.ui import (
    BACKGROUND,
    BORDER,
    DANGER,
    FONT,
    SURFACE,
    Background,
    apply_style,
    apply_window_icon,
    enable_windows_dpi_awareness,
    set_windows_app_id,
)
from sp_workflow import backup_paste, usage_log
from sp_workflow.app import StepSidebar, WindowSize, _style_shell, batch_folder, batch_of, parse_args
from sp_workflow.backup_mail import create_backup_drafts
from sp_workflow.backup_package import default_install_root
from sp_workflow.backup_source import NO_WRITE_BACK, BackupSource, fill_generic, fill_generic_workbook
from sp_workflow.generic_backfill import RESULT_FILE
from sp_workflow.local_settings import FILE_NAME, FolderMemory
from sp_workflow.preparation import PrepareReceipt
from sp_workflow.tabs.base import BackgroundFactory, DatabaseLogin, RootFolder
from sp_workflow.tabs.mail import MailDraftTab
from sp_workflow.tabs.prepare import PrepareTab
from sp_workflow.tabs.returning import ReturnTab
from sp_workflow.window_actions import PrepareResult

if TYPE_CHECKING:
    from fcn_checker.batch import BatchOutcome
    from fcn_checker.check_config import ConfigPaths
    from fcn_checker.condition_source import ConditionSource
    from fcn_checker.config import ReferenceFormat
    from fcn_checker.saving import SaveReceipt

BACKUP_TITLE = "FCN 備援核對（不寫資料庫）"
BACKUP_KEY = "backup_book"  # 上次選的備援檔（記在 .local/ 的上次選的資料夾紀錄）
PRICES_KEY = "price_folder"  # 上次選的價格檔資料夾（#682）
ROOT_KEY, OUT_KEY, MAIL_OUT_KEY = "root", "out", "mail_out"  # 同正式視窗的根目錄、準備輸出位置、寄信結果清單位置
# 開視窗時帶入的記住路徑（#633）：(紀錄的名稱, 畫面上的欄名, 要是檔案還是資料夾)
REMEMBERED = (
    (ROOT_KEY, "根目錄", Path.is_dir),
    (BACKUP_KEY, "備援檔", Path.is_file),
    (PRICES_KEY, "價格檔資料夾", Path.is_dir),
    (OUT_KEY, "輸出位置", Path.is_dir),
    (MAIL_OUT_KEY, "結果清單位置", Path.is_dir),
)
# 第一次開（本機還沒選過）時頁首三列帶入的公槽路徑（#706，使用者 2026-12-14 指定）；選過就以記住的為準
DEFAULT_PATHS = {
    ROOT_KEY: r"G:\結構型商品",
    BACKUP_KEY: r"G:\Bond Data\Taylor益農\TS-IIS核對\TS核對資料表.xlsx",
    PRICES_KEY: r"G:\Bond Data\PM事項\0.常用工具\SN-Price",
}
WINDOW_FILE = "backup_window.json"  # 視窗大小；和正式視窗的分開記
STEP_GROUPS = (("備援流程", 4),)
MISSING_BACKUP = "請先在視窗最上方按「選擇…」選備援檔（信箱、評等），再載入預覽。"
MISSING_PRICES = "請先在視窗最上方按「選擇…」選價格檔資料夾（每天早上更新的 YYYYMMDD.xlsx 那個資料夾），再載入預覽。"
NO_BATCH = (
    "說明書 PDF 要是「1 準備」準備好的同一個批次資料夾裡的（交易明細、起單建檔在準備時存在那裡）；"
    "請選那個資料夾裡的 PDF 再載入預覽。"
)
NO_PASTE = (
    "批次資料夾「{batch}」裡沒有準備時存的交易明細、起單建檔（{files}）；"
    "請在「1 準備」貼上交易明細與起單建檔後重新準備，再選新的批次資料夾裡的 PDF。"
)
ROUNDED = "這次貼上的是畫面顯示的文字，小數位可能被四捨五入（剪貼簿沒有 Excel 的完整值）；從 Excel 直接複製再貼一次可以讀到完整的值"
CHECK_DESCRIPTION = (
    "選這批 PDF（同一檔商品的 _TS 與 _IIS 一起選）；核對條件從「1 準備」存進這批批次資料夾的交易明細、起單建檔，"
    "加上視窗最上方的備援檔（信箱、評等）與價格檔資料夾算，確認每份對到的條件後再開始核對。上手由 PDF 檔名前三碼決定。"
    "按「儲存核對結果」才會寫出核對結果檔；備援核對不寫回資料庫。錯誤清單上的說明書請交由人工核對。"
)


class BackupMemory(FolderMemory):
    """備援視窗的個人設定：畫面帶入時還沒選過的欄位補上預設路徑（`prefill`，#706）；記住時照舊只寫自己選的，預設不
    寫進紀錄（之後改了預設，還沒選過的人下次開就帶新的）。"""

    def __init__(self, path: Path, prefill: Mapping[str, str]) -> None:
        super().__init__(path, defaults={})
        self.prefill = dict(prefill)

    def load(self) -> dict[str, str]:
        return {**self.prefill, **self.saved()}


def backup_memory(install_root: Path | None) -> BackupMemory:
    """備援視窗的個人設定（#633）：`--install-root` 底下的 `.local/`；沒傳時用每個人本機的 `%APPDATA%\\FCN備援核對\\`
    （同打包的執行檔）。還沒選過的根目錄、備援檔、價格檔資料夾帶入 `DEFAULT_PATHS`（#706）。"""
    return BackupMemory((install_root or default_install_root()) / ".local" / FILE_NAME, prefill=DEFAULT_PATHS)


def stale_remembered(remembered: Mapping[str, str]) -> list[str]:
    """記住的路徑裡已經找不到的（檔案或資料夾不在、公槽沒連上）：回傳紀錄的名稱，照 `REMEMBERED` 的順序。"""
    return [key for key, _label, exists in REMEMBERED if remembered.get(key) and not exists(Path(remembered[key]))]


class NoDatabase(DatabaseLogin):
    """備援視窗的資料庫登入：永遠沒有連線設定。不讀 `.env`、不問密碼；準備、放回照樣做、不留步驟紀錄。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, Path())

    def settings(self, *, quiet: bool = False) -> None:
        return None

    def log_in(self) -> bool:
        return False

    def current(self) -> None:
        return None


class BackupChoice:
    """視窗最上方選的備援檔與價格檔資料夾，也是核對頁的條件來源（`fcn_checker.panel_workflow.DatabaseSource` 的
    備援實作）：交易明細、起單建檔讀選的 PDF 那個批次資料夾裡準備時存的兩份（#704）。

    `paths` 給設定檔位置（核對工作階段的 `ConfigPaths`）。開視窗時沿用上次選的備援檔與價格檔資料夾（還在才用）。"""

    def __init__(self, memory: FolderMemory, paths: Callable[[], ConfigPaths]) -> None:
        self.memory = memory
        self.paths = paths
        remembered = memory.load()
        book, prices = remembered.get(BACKUP_KEY, ""), remembered.get(PRICES_KEY, "")
        self.path: Path | None = Path(book) if book and Path(book).is_file() else None
        self.prices: Path | None = Path(prices) if prices and Path(prices).is_dir() else None

    def choose(self, path: Path) -> None:
        self.path = path
        self.memory.remember(**{BACKUP_KEY: str(path)})

    def choose_prices(self, folder: Path) -> None:
        self.prices = folder
        self.memory.remember(**{PRICES_KEY: str(folder)})

    @property
    def text(self) -> str:
        """核對頁「條件來源」那一列與收起時的摘要。"""
        book = f"備援檔：{self.path.name}" if self.path is not None else "備援檔：還沒選（在視窗最上方選）"
        folder = self.prices
        prices = (
            f"價格檔資料夾：{folder.name or folder}" if folder is not None else "價格檔資料夾：還沒選（在視窗最上方選）"
        )
        return f"{book}；{prices}；交易明細、起單建檔：讀批次資料夾裡準備時存的"

    def conditions(self, term_sheets: Sequence[Path], fmt: ReferenceFormat) -> ConditionSource:
        path, prices = self.path, self.prices  # 背景執行緒讀一次；換檔時外殼先確認核對頁沒在處理
        if path is None:
            raise IngestionError("backup_missing", MISSING_BACKUP)
        if prices is None:
            raise IngestionError("prices_missing", MISSING_PRICES)
        batch = batch_of(term_sheets)
        if batch is None:
            raise IngestionError("batch_missing", NO_BATCH)
        trade_file, order_file = backup_paste.files_in(batch)
        if not (trade_file.is_file() and order_file.is_file()):
            files = f"{backup_paste.TRADE_FILE}、{backup_paste.ORDER_FILE}"
            raise IngestionError("paste_missing", NO_PASTE.format(batch=batch.name, files=files))
        return BackupSource(path, trade_file, order_file, prices, self.paths()).conditions(term_sheets, fmt)

    def write_back(self, batch: BatchOutcome, receipt: SaveReceipt) -> str:
        return NO_WRITE_BACK


class PasteGrid:
    """準備頁的一個貼上表格（#704）：表頭固定（`backup_paste.Layout`），作業人員只貼資料列；只能貼上、刪除選的列、
    清空，不能逐格修改（要改在 Excel 改好再貼）。最左邊的「列」是存進批次資料夾那份的列號（表頭是第 1 列），
    和核對、錯誤訊息寫的列號一樣。

    Ctrl+V、Shift+Insert、右鍵與「貼上」按鈕都走 `paste`：先讀剪貼簿裡 Excel 的完整值（`read_xml`，預設
    `backup_paste.clipboard_xml`），轉成 tab 分隔的文字；沒有時才讀純文字（`read_text`，預設 Tk 的剪貼簿）並在表格
    上方提示可能四捨五入（清空前一直顯示）。貼上的列接在最後面；貼錯（欄數太多、TDCC 欄不對）時跳訊息、什麼都不貼。
    測試換掉 `read_xml`、`read_text`，不碰真的剪貼簿。"""

    def __init__(self, parent: tk.Misc, layout: backup_paste.Layout, *, height: int = 5) -> None:
        self.layout = layout
        self.rows: list[tuple[str, ...]] = []
        self.rounded = False
        self.enabled = True
        self.read_xml: Callable[[], bytes | None] = backup_paste.clipboard_xml
        self.frame = ttk.Frame(parent, style="CardBody.TFrame")
        self.frame.columnconfigure(0, weight=1)
        title = ttk.Frame(self.frame, style="CardBody.TFrame")
        title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        ttk.Label(title, text=layout.label, style="CardSection.TLabel").pack(side=tk.LEFT)
        ttk.Label(
            title, text="從 Excel 複製資料列（不含表頭）貼上；要改內容請在 Excel 改好再貼", style="CardMuted.TLabel"
        ).pack(side=tk.LEFT, padx=(10, 0))
        self.count = tk.StringVar(value="已貼 0 列")
        ttk.Label(title, textvariable=self.count, style="CardMuted.TLabel").pack(side=tk.LEFT, padx=(10, 0))
        self.note = tk.StringVar()
        ttk.Label(self.frame, textvariable=self.note, style="PasteWarning.TLabel", wraplength=720).grid(
            row=1, column=0, columnspan=2, sticky="w"
        )
        columns = [str(i) for i in range(len(layout.columns))]
        self.table = ttk.Treeview(self.frame, columns=columns, show="tree headings", height=height)
        self.table.heading("#0", text="列")
        self.table.column("#0", width=44, minwidth=44, stretch=False, anchor=tk.E)
        for column, name in zip(columns, layout.columns, strict=True):
            self.table.heading(column, text=name)
            self.table.column(column, width=max(72, 9 * len(name) + 16), minwidth=40, stretch=False)
        self.table.grid(row=2, column=0, sticky="nsew")
        down = ttk.Scrollbar(self.frame, orient=tk.VERTICAL, command=self.table.yview)
        down.grid(row=2, column=1, sticky="ns")
        across = ttk.Scrollbar(self.frame, orient=tk.HORIZONTAL, command=self.table.xview)
        across.grid(row=3, column=0, sticky="ew")
        self.table.configure(yscrollcommand=down.set, xscrollcommand=across.set)
        buttons = ttk.Frame(self.frame, style="CardBody.TFrame")
        buttons.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.buttons = [
            ttk.Button(buttons, text="貼上", command=self.paste),
            ttk.Button(buttons, text="刪除選的列", command=self.delete_selected),
            ttk.Button(buttons, text="清空", command=self.clear),
        ]
        for button in self.buttons:
            button.pack(side=tk.LEFT, padx=(0, 8))
        for sequence in ("<Control-v>", "<Control-V>", "<Shift-Insert>", "<<Paste>>"):
            self.table.bind(sequence, self.paste)
        self.table.bind("<Delete>", self.delete_selected)
        self.table.bind("<Button-1>", lambda _event: self.table.focus_set(), add="+")
        self.menu = tk.Menu(self.table, tearoff=False)
        self.menu.add_command(label="貼上", command=self.paste)
        self.menu.add_command(label="刪除選的列", command=self.delete_selected)
        self.menu.add_command(label="清空", command=self.clear)
        self.table.bind("<Button-3>", self._show_menu)

    def read_text(self) -> str:
        return self.table.clipboard_get()

    def paste(self, _event: object = None) -> str:
        """貼上剪貼簿：Excel 的完整值優先，沒有時讀純文字並提示（類別說明）。"""
        if not self.enabled:
            return "break"
        text = None
        try:
            data = self.read_xml()
        except OSError:  # 讀剪貼簿失敗：當成沒有完整值，照純文字貼
            data = None
        if data:
            try:
                text = backup_paste.xml_text(data)
            except ValueError:  # 完整值壞掉、讀不懂：照純文字貼並提示（督導 2026-12-12）
                text = None
        rounded = text is None
        if text is None:
            try:
                text = self.read_text()
            except tk.TclError:  # 剪貼簿是空的或不是文字
                return "break"
        self.add(text, rounded=rounded)
        return "break"

    def add(self, text: str, *, rounded: bool = False) -> bool:
        """把 tab 分隔的文字（剪貼簿的內容）接在最後面；貼錯時跳訊息、什麼都不貼，回傳是否貼上。"""
        try:
            rows = backup_paste.pasted_rows(self.layout, text)
        except backup_paste.PasteError as exc:
            messagebox.showerror(BACKUP_TITLE, str(exc), parent=self.frame)
            return False
        self.rows += rows
        self.rounded = self.rounded or rounded
        self._refresh()
        return True

    def delete_selected(self, _event: object = None) -> str:
        if self.enabled:
            chosen = {int(item) for item in self.table.selection()}
            self.rows = [row for i, row in enumerate(self.rows) if i not in chosen]
            self._refresh()
        return "break"

    def clear(self) -> None:
        if self.enabled:
            self.rows = []
            self._refresh()

    def set_enabled(self, enabled: bool) -> None:
        """處理中不能改（準備時讀的是按下「開始準備」那一刻的內容）。"""
        self.enabled = enabled
        for button in self.buttons:
            button.configure(state=tk.NORMAL if enabled else tk.DISABLED)

    def get(self) -> str:
        """存進批次資料夾的文字：補上表頭（`backup_paste.layout_text`）；沒有列時空字串。"""
        return backup_paste.layout_text(self.layout, self.rows)

    def shown_rows(self) -> list[tuple[str, ...]]:
        """表格上每一列顯示的字（不含列號）。"""
        return [tuple(self.table.item(item, "values")) for item in self.table.get_children()]

    def _refresh(self) -> None:
        if not self.rows:
            self.rounded = False
        self.table.delete(*self.table.get_children())
        for i, row in enumerate(self.rows):
            values = [backup_paste.shown(self.layout, column, cell) for column, cell in enumerate(row)]
            self.table.insert("", tk.END, iid=str(i), text=str(i + 2), values=values)
        self.count.set(f"已貼 {len(self.rows)} 列")
        self.note.set(ROUNDED if self.rounded else "")

    def _show_menu(self, event: tk.Event) -> None:
        self.table.focus_set()
        self.menu.tk_popup(event.x_root, event.y_root)


class BackupPrepareTab(PrepareTab):
    """準備頁（#704）：由上到下是交易明細、起單建檔兩個貼上表格（`PasteGrid`），下面是輸出位置與「開始準備」。
    不另外貼 TDCC：按「開始準備」時交易明細和起單建檔交叉比對出這批的 TDCC，照現行準備，兩份內容補上表頭存進新的
    批次資料夾（`backup_paste.prepare_pasted`）；交叉比對不準備的那幾檔列在結果表（跳過）。不連資料庫、不留步驟紀錄。

    兩個表格加上視窗頂端三列，螢幕不夠高時放不下：整頁可以上下捲（`SCROLLS`，#706），下面的重點數字與結果表捲得到。"""

    SCROLLS = True

    READY_TEXT = (
        "貼上交易明細與起單建檔，選好輸出位置後按「開始準備」"
        "（TDCC 由兩份交叉比對；在最上方的根目錄底下找商品資料夾）。"
    )
    DESCRIPTION = (
        "從交易清單、起單建檔的 Excel 各複製資料列貼在下面兩個表格；TDCC 由兩份交叉比對（取消的、起單建檔沒有的不準備），"
        "在最上方的根目錄底下找出每檔的中文說明書與投資人須知，改成標準檔名放進新的批次資料夾，兩份貼上內容也存進去。"
        "商品資料夾只讀不改。"
    )

    def _build_inputs(self, card: ttk.Frame) -> tuple[ttk.Frame, int]:
        body = self.body(card)
        self.trades = PasteGrid(body, backup_paste.TRADE_LAYOUT)
        self.trades.frame.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.orders = PasteGrid(body, backup_paste.ORDER_LAYOUT)
        self.orders.frame.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
        return body, 2

    def _busy(self, busy: bool) -> None:
        super()._busy(busy)
        self.trades.set_enabled(not busy)
        self.orders.set_enabled(not busy)

    def start(self) -> None:
        trades, orders = self.trades.get(), self.orders.get()  # 按下那一刻的內容（主執行緒）
        paths = self.root_folder.with_output(self.out_var, "輸出位置")
        if paths is None:
            return
        root, out = paths

        def starting() -> None:
            self.memory.remember(out=str(out))
            self.next_button.withdraw()

        self.runner.run_local(
            lambda: PrepareResult(backup_paste.prepare_pasted(trades, orders, root, out)),
            "處理中…（交叉比對交易明細與起單建檔，在根目錄底下搜尋商品資料夾，公槽上可能要一點時間）",
            self._done,
            before=starting,
        )


class BackupReturnTab(ReturnTab):
    """放回頁：照現行放回，完成後把通過的 TDCC 帶到寄信草稿頁（同正式視窗）。

    「回填通用」（#690）同正式視窗的按鈕與流程，但不連資料庫：回填值讀這頁選的核對結果檔「回填後」，這批是這頁選的
    批次資料夾準備清單上的 TDCC，每檔的交易日讀同一個批次資料夾存下來的交易明細與起單建檔（兩邊要相同）。
    - 選到 ELN 通用工作簿（有 `ELN待建檔_yyyymm` 分頁）：確認沒有人開著後直接寫回原檔
      （`backup_source.fill_generic_workbook`，核心同正式視窗 #691）。
    - 選到沒有那種分頁的檔：照舊當 ELN 通用回補格式，選存檔位置後另存（`backup_source.fill_generic`，#616）。"""

    MAIL_PAGE = "4 寄信草稿"
    GENERIC_SOURCE = RESULT_FILE

    def __init__(self, notebook: ttk.Notebook, memory: FolderMemory, db: DatabaseLogin, **kwargs) -> None:
        super().__init__(notebook, memory, db, **kwargs)
        self.started_result = ""  # 放回開始時的核對結果檔：完成時帶到寄信草稿頁（欄位在放回途中可能被改）

    def start(self) -> None:
        self.started_result = self.result_var.get().strip()
        super().start()

    def _generic_inputs(self) -> tuple[Path, Path] | None:
        """回填通用要的 (批次資料夾, 核對結果檔)：兩個都要選，批次資料夾裡要有準備時存的交易明細、起單建檔；
        不行時說清楚、回傳 None。"""
        batch_text, result_text = self.batch_var.get().strip(), self.result_var.get().strip()
        if not batch_text or not result_text:
            messagebox.showerror(
                BACKUP_TITLE,
                "回填通用要先選這批的批次資料夾（有準備清單、存下來的交易明細與起單建檔的那個）與核對結果檔"
                "（回填值讀它的「回填後」）。",
                parent=self.frame,
            )
            return None
        batch = Path(batch_text)
        if not all(path.is_file() for path in backup_paste.files_in(batch)):
            messagebox.showerror(
                BACKUP_TITLE,
                f"批次資料夾「{batch.name}」裡沒有存下來的交易明細、起單建檔（{backup_paste.TRADE_FILE}、"
                f"{backup_paste.ORDER_FILE}，準備時存的）。\n\n請選核對時用的那個批次資料夾。",
                parent=self.frame,
            )
            return None
        return batch, Path(result_text)

    def _start_workbook(self, workbook: Path) -> None:
        """直接寫回 ELN 通用工作簿（#690）：寫之前確認沒有人開著這份檔；不連資料庫。"""
        inputs = self._generic_inputs()
        if inputs is None:
            return
        batch, result = inputs
        paths = self.config_paths()
        if not messagebox.askokcancel(
            BACKUP_TITLE,
            f"會直接寫回這份檔：{workbook.name}\n請先確認沒有人開著這份檔（包括自己的 Excel）。\n\n"
            f"只回填 TDCC 是這批、交易日期是那一檔交易日的列（這批：批次資料夾「{batch.name}」準備清單上的商品，"
            f"交易日取那裡存下來的交易明細與起單建檔，兩邊要相同）。回填值讀核對結果檔 {result.name} 的「回填後」。"
            "表上是公式的格子會直接寫成值。要繼續嗎？",
            icon=messagebox.WARNING,
            parent=self.frame,
        ):
            return
        self.memory.remember(batch=str(batch))
        self.runner.run_local(
            lambda: fill_generic_workbook(workbook, batch, result, paths),
            "回填中…",
            self._filled,
            before=self._starting_generic,
        )

    def _start_format(self, source: Path) -> None:
        """ELN 通用回補格式（#616）：選存檔位置後以核對結果檔回填、另存；明日開盤價看批次資料夾存下來的起單建檔。"""
        inputs = self._generic_inputs()
        if inputs is None:
            return
        batch, result = inputs
        target = self._format_target(source)
        if target is None:
            return
        orders, paths = backup_paste.files_in(batch)[1], self.config_paths()
        self.runner.run_local(
            lambda: fill_generic(source, result, orders, target, paths),
            "回填中…",
            self._filled,
            before=self._starting_generic,
        )


class BackupMailTab(MailDraftTab):
    """寄信草稿頁（#617）：同正式視窗的寄信草稿，商品資料讀核對結果檔「回填後」、FC 讀核對結果檔同一個批次資料夾裡
    準備時存的交易明細（#683、#704）、信箱讀視窗最上方的備援檔（`backup_mail`）。不連資料庫、不讀 `.env`（範本用內建的）、
    不留步驟紀錄；只建草稿，不寄出。"""

    READY_TEXT = (
        "貼上核對通過的 TDCC，選核對結果檔與結果清單位置，按「建立草稿」（在最上方的根目錄底下找商品資料夾，"
        "FC 讀核對結果檔那個批次資料夾裡存下來的交易明細，信箱讀最上方的備援檔，風險等級讀最上方的價格檔資料夾）。"
        "只建草稿，不會寄出。"
    )
    DESCRIPTION = (
        "依核對結果檔的商品資料、存下來的交易明細的承作 FC 與備援檔的信箱，在 Outlook 建 TS／IIS 寄信草稿；"
        "只建草稿，不會寄出、不寫資料庫。"
    )
    RETURN_PAGE = "3 放回"

    def __init__(
        self,
        notebook: ttk.Notebook,
        memory: FolderMemory,
        db: DatabaseLogin,
        root_folder: RootFolder,
        choice: BackupChoice,
        config_paths: Callable[[], ConfigPaths],
        **kwargs,
    ) -> None:
        self.choice = choice
        self.config_paths = config_paths
        self.result_var = tk.StringVar()
        super().__init__(notebook, memory, db, root_folder, **kwargs)

    def _more_fields(self, body: ttk.Frame, row: int) -> int:
        return self.field(body, row, "核對結果檔", self.result_var, self._ask_result, "商品資料讀這份的「回填後」")

    def _ask_result(self) -> str:
        current = self.result_var.get().strip()
        return filedialog.askopenfilename(
            parent=self.master,
            title="選擇核對結果檔",
            initialdir=str(Path(current).parent) if current else None,
            filetypes=[("Excel", "*.xlsx"), ("全部檔案", "*.*")],
        )

    def receive_returned(self, tdccs: Sequence[str], result: str) -> bool:
        """放回完成：帶入通過的 TDCC，帶入了才連同放回用的核對結果檔一起帶入；回傳是否帶入。"""
        if not self.receive_tdccs(tdccs):
            return False
        if result.strip():
            self.result_var.set(result.strip())
        return True

    def start(self) -> None:
        text = self.tdcc_text.get("1.0", tk.END)
        paths = self.root_folder.with_output(self.out_var, "結果清單位置")
        if paths is None:
            return
        root, out = paths
        result_text, backup, prices = self.result_var.get().strip(), self.choice.path, self.choice.prices
        if not result_text:
            messagebox.showerror(BACKUP_TITLE, "請先選擇核對結果檔（商品資料讀它的「回填後」）。", parent=self.master)
            return
        if backup is None:
            messagebox.showerror(
                BACKUP_TITLE, "請先在視窗最上方按「選擇…」選備援檔（信箱、評等）。", parent=self.master
            )
            return
        if prices is None:
            messagebox.showerror(BACKUP_TITLE, "請先在視窗最上方按「選擇…」選價格檔資料夾。", parent=self.master)
            return
        result, config = Path(result_text), self.config_paths()
        pasted = backup_paste.files_in(result.parent)  # 準備時存在同一個批次資料夾（#683、#704）
        if not all(path.is_file() for path in pasted):
            messagebox.showerror(
                BACKUP_TITLE,
                f"核對結果檔所在的資料夾沒有存下來的交易明細、起單建檔（{backup_paste.TRADE_FILE}、"
                f"{backup_paste.ORDER_FILE}，準備時存的）。\n\n請選批次資料夾裡的核對結果檔。",
                parent=self.master,
            )
            return
        question = (  # 同正式視窗：先讓作業人員看到用的是哪些檔，確認後才建草稿
            f"備援檔：{backup.name}\n核對結果檔：{result.name}\n"
            f"交易明細、起單建檔：{result.parent.name} 裡存下來的那兩份\n\n要用這些檔建立草稿嗎？"
        )
        if not messagebox.askyesno(BACKUP_TITLE, question, parent=self.master):
            self.status_var.set("已取消，沒有建立任何草稿。")
            return
        self.runner.run_local(
            lambda: create_backup_drafts(text, root, out, result, backup, pasted, prices, config),
            "建立草稿中…（在根目錄底下搜尋商品資料夾）",
            lambda receipt: self.show_receipt(receipt, f"備援檔：{backup.name}；核對結果檔：{result.name}。"),
            before=lambda: self.memory.remember(mail_out=str(out)),
        )


def _style_backup(master: tk.Misc) -> None:
    """頁首的「備援核對（不寫資料庫）」用紅字，和正式視窗一眼分得開。"""
    style = ttk.Style(master)
    style.configure("BackupTitle.TLabel", background=BACKGROUND, foreground=DANGER, font=(FONT, 12, "bold"))
    style.configure("PasteWarning.TLabel", background=SURFACE, foreground=DANGER)


class BackupWindow:
    """備援核對的整個視窗：頁首三列（根目錄、備援檔、價格檔資料夾）、步驟欄與準備、核對、放回、寄信草稿四頁。"""

    def __init__(
        self,
        master: tk.Tk,
        memory: BackupMemory,
        session: PanelSession,
        choice: BackupChoice,
        *,
        background: BackgroundFactory = Background,
        version: str = "",
    ) -> None:
        """`session` 是核對的工作階段，條件來源是 `choice`（`build_backup_window` 組好）；`background` 同正式視窗。

        `version` 是打包的版本（例：「版本 1a2b3c4（打包 2026-12-01 10:30）」），接在視窗標題後面；原始碼執行時空白。"""
        self.master = master
        self.memory = memory
        self.session = session
        self.choice = choice
        self.db = NoDatabase(master)
        self.size = WindowSize(memory.path.with_name(WINDOW_FILE))
        master.title(f"{BACKUP_TITLE}　{version}" if version else BACKUP_TITLE)
        self.pixels = pixels = apply_style(master)
        _style_shell(master, pixels)
        _style_backup(master)
        top_bar = ttk.Frame(master, style="Header.TFrame", padding=(pixels(20), pixels(10)))
        top_bar.pack(fill=tk.X)
        top_bar.columnconfigure(1, weight=1)
        ttk.Label(top_bar, text=BACKUP_TITLE, style="BackupTitle.TLabel").grid(
            row=0, column=0, rowspan=3, sticky="w", padx=(0, pixels(32))
        )
        root_bar = ttk.Frame(top_bar, style="Header.TFrame")
        root_bar.grid(row=0, column=1, sticky="ew")
        self.root_folder = RootFolder(memory)
        self.root_folder.build_bar(root_bar, pixels)
        backup_bar = ttk.Frame(top_bar, style="Header.TFrame")
        backup_bar.grid(row=1, column=1, sticky="ew", pady=(pixels(6), 0))
        self.backup_var = tk.StringVar(value=str(choice.path) if choice.path is not None else "")
        self.source_text = tk.StringVar(value=choice.text)
        self._build_backup_bar(backup_bar)
        prices_bar = ttk.Frame(top_bar, style="Header.TFrame")
        prices_bar.grid(row=2, column=1, sticky="ew", pady=(pixels(6), 0))
        self.prices_var = tk.StringVar(value=str(choice.prices) if choice.prices is not None else "")
        self._build_prices_bar(prices_bar)
        tk.Frame(master, height=1, background=BORDER).pack(fill=tk.X)
        body = ttk.Frame(master)
        body.pack(fill=tk.BOTH, expand=True)
        self.notebook = ttk.Notebook(body, style="Workflow.TNotebook")
        self.prepare = BackupPrepareTab(
            self.notebook,
            memory,
            self.db,
            self.root_folder,
            on_prepared=self._prepared,
            on_next=lambda: self.notebook.select(self.check),
            background=background,
        )
        self.check = CheckTab(
            self.notebook,
            session,
            pixels,
            on_saved=self._check_saved,
            result_folder=lambda: batch_folder(self.session),
            fixed_source=self.source_text,
            description=CHECK_DESCRIPTION,
            background=background,
            errors_folder=memory.path.parent / error_log.FOLDER_NAME,  # 非預期錯誤紀錄跟使用紀錄同一層（#627）
        )
        self.check.add_next_step("下一步：放回 →", lambda: self.notebook.select(self.returning.page))
        self.notebook.add(self.check, text="核對")
        self.returning = BackupReturnTab(
            self.notebook,
            memory,
            self.db,
            on_returned=lambda tdccs: self.mail.receive_returned(tdccs, self.returning.started_result),
            on_next=lambda: self.notebook.select(self.mail.page),
            config_paths=lambda: self.session.paths,
            background=background,
        )
        self.mail = BackupMailTab(
            self.notebook,
            memory,
            self.db,
            self.root_folder,
            choice,
            lambda: self.session.paths,
            background=background,
        )
        self._prefill(memory.load())
        tabs = self.notebook.tabs()
        for number, tab in enumerate(tabs, 1):
            self.notebook.tab(tab, text=f"{number} {self.notebook.tab(tab, 'text')}")
        self.pages = (self.prepare, self.returning, self.mail)
        for page, tab in (
            (self.prepare.page, self.prepare),
            (self.check, self.check),
            (self.returning.page, self.returning),
            (self.mail.page, self.mail),
        ):
            tab.show_step(f"步驟 {self.notebook.index(page) + 1}／{len(tabs)}")
        self.sidebar = StepSidebar(body, self.notebook, pixels, STEP_GROUPS)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        tk.Frame(body, width=1, background=BORDER).pack(side=tk.LEFT, fill=tk.Y)
        self.notebook.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.notebook.select(0)
        self.sidebar.refresh()
        master.protocol("WM_DELETE_WINDOW", self.close)

    def _build_backup_bar(self, bar: ttk.Frame) -> None:
        """頁首第二列：備援檔（信箱、評等）與「選擇…」（只能用按鈕換，避免打錯）；還沒選時旁邊用紅字提醒。"""
        pixels = self.pixels
        ttk.Label(bar, text="備援檔（信箱、評等）", style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Entry(bar, textvariable=self.backup_var, state="readonly", style="Path.TEntry").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=pixels(10)
        )
        self.backup_button = ttk.Button(bar, text="選擇…", command=self.choose_backup)
        self.backup_button.pack(side=tk.RIGHT)
        missing = ttk.Label(bar, text="尚未選擇：信箱、評等讀這份備援檔", style="HeaderWarning.TLabel")

        def show_missing(*_args: object) -> None:
            if self.backup_var.get():
                missing.pack_forget()
            else:
                missing.pack(side=tk.RIGHT, padx=(0, pixels(10)))

        self.backup_var.trace_add("write", show_missing)
        show_missing()

    def _build_prices_bar(self, bar: ttk.Frame) -> None:
        """頁首第三列：價格檔資料夾與「選擇…」（#682；只能用按鈕換）；還沒選時旁邊用紅字提醒。"""
        pixels = self.pixels
        ttk.Label(bar, text="價格檔資料夾", style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Entry(bar, textvariable=self.prices_var, state="readonly", style="Path.TEntry").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=pixels(10)
        )
        self.prices_button = ttk.Button(bar, text="選擇…", command=self.choose_prices)
        self.prices_button.pack(side=tk.RIGHT)
        missing = ttk.Label(bar, text="尚未選擇：股價讀這個資料夾的每日價格檔", style="HeaderWarning.TLabel")

        def show_missing(*_args: object) -> None:
            if self.prices_var.get():
                missing.pack_forget()
            else:
                missing.pack(side=tk.RIGHT, padx=(0, pixels(10)))

        self.prices_var.trace_add("write", show_missing)
        show_missing()

    def _prefill(self, remembered: Mapping[str, str]) -> None:
        """開視窗時帶入記住的路徑（#633；還沒選過的帶預設，#706）：找不到的那幾欄留空、準備頁的提示條請作業人員重選
        （寫出是上次記住的還是預設的），其他欄照常帶入。
        記住的值不刪（公槽暫時沒連上時，下次開還會帶入）。之後輸出位置與結果清單位置一改就記住（根目錄、備援檔與
        價格檔資料夾由「變更…」「選擇…」記住）。"""
        stale = stale_remembered(remembered)
        fields = {ROOT_KEY: self.root_folder.var, OUT_KEY: self.prepare.out_var, MAIL_OUT_KEY: self.mail.out_var}
        for key in stale:
            if key in fields:
                fields[key].set("")
        if stale:
            labels = "、".join(label for key, label, _exists in REMEMBERED if key in stale)
            saved = self.memory.saved()
            chosen = sum(key in saved for key in stale)
            if chosen == len(stale):
                whose = "上次記住的"
            elif chosen:
                whose = "上次記住或預設的"
            else:
                whose = "預設的"
            self.prepare.hint.show(
                f"{whose}{labels}已經找不到（可能搬走、改名或公槽沒連上），已留空；請按旁邊的按鈕重新選擇。"
            )
        for key in (OUT_KEY, MAIL_OUT_KEY):
            fields[key].trace_add("write", lambda *_args, key=key: self._remember(key, fields[key].get()))

    def _remember(self, key: str, value: str) -> None:
        """輸出位置或結果清單位置改了就記住；清空時不記（留著上次的）。"""
        if value.strip():
            self.memory.remember(**{key: value.strip()})

    def page_name(self, page: tk.Misc) -> str:
        """分頁編好號的名稱，例：「1 準備」。"""
        return str(self.notebook.tab(page, "text"))

    def choose_backup(self) -> None:
        """換備援檔：核對頁在處理時不換；有還沒存檔的核對結果時先問。換了之後核對頁的預覽與結果失效。"""
        if self.check.working:
            messagebox.showinfo(BACKUP_TITLE, "核對頁正在處理，備援檔沒有換；處理完後再選。", parent=self.master)
            return
        current = self.choice.path
        chosen = filedialog.askopenfilename(
            parent=self.master,
            title="選擇備援檔（信箱、評等）",
            initialdir=str(current.parent) if current is not None else None,
            filetypes=[("Excel 備援檔", "*.xlsx *.xlsm"), ("全部檔案", "*.*")],
        )
        if not chosen:
            return
        self.use_backup(Path(chosen))

    def choose_prices(self) -> None:
        """換價格檔資料夾（#682）：同換備援檔，核對頁在處理時不換；換了之後核對頁的預覽與結果失效。"""
        if self.check.working:
            messagebox.showinfo(BACKUP_TITLE, "核對頁正在處理，價格檔資料夾沒有換；處理完後再選。", parent=self.master)
            return
        current = self.choice.prices
        chosen = filedialog.askdirectory(
            parent=self.master,
            title="選擇價格檔資料夾（每天早上更新的 YYYYMMDD.xlsx）",
            initialdir=str(current) if current is not None else None,
            mustexist=True,
        )
        if not chosen:
            return
        self.use_prices(Path(chosen))

    def use_prices(self, folder: Path) -> bool:
        """改用 `folder` 這個價格檔資料夾（選資料夾對話框選好之後）；回傳是否換了。"""
        if self.session.has_unsaved_result and not messagebox.askyesno(
            BACKUP_TITLE,
            "核對頁還有沒存檔的核對結果，換價格檔資料夾會清掉它。\n\n要換嗎？",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        ):
            return False
        self.choice.choose_prices(folder)
        self.prices_var.set(str(folder))
        self.source_text.set(self.choice.text)
        self.check.condition_source_changed()
        return True

    def use_backup(self, path: Path) -> bool:
        """改用 `path` 這份備援檔（選檔對話框選好之後）；回傳是否換了。"""
        if self.session.has_unsaved_result and not messagebox.askyesno(
            BACKUP_TITLE,
            "核對頁還有沒存檔的核對結果，換備援檔會清掉它。\n\n要換嗎？",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        ):
            return False
        self.choice.choose(path)
        self.backup_var.set(str(path))
        self.source_text.set(self.choice.text)
        self.check.condition_source_changed()
        return True

    def _prepared(self, receipt: PrepareReceipt) -> bool:
        """準備完成：放回頁帶入批次資料夾；核對頁帶入已準備的 PDF 並顯示提示條（同正式視窗，不切頁、不自動核對）。"""
        self.returning.batch_var.set(str(receipt.batch_dir))
        pdfs = receipt.prepared_pdfs
        missing = [
            name for name, chosen in (("備援檔", self.choice.path), ("價格檔資料夾", self.choice.prices)) if not chosen
        ]
        then = f"在視窗最上方選好{'、'.join(missing)}後，" if missing else ""
        return bool(pdfs) and self.check.receive_pdfs(
            pdfs,
            f"已帶入「{self.page_name(self.prepare.page)}」的批次（{len(pdfs)} 份 PDF；交易明細、起單建檔已存在批次資料夾），"
            f"{then}按「載入／重新載入預覽」：\n{receipt.batch_dir}",
        )

    def _check_saved(self, result: Path) -> None:
        """核對存檔：放回頁帶入剛存的核對結果檔與這批的批次資料夾；寄信草稿頁的核對結果檔也帶入同一份（#633，
        可按「選擇…」換；放回完成時再帶一次放回用的那份）。"""
        self.returning.receive(result, batch_folder(self.session), from_page=self.page_name(self.check))
        self.mail.result_var.set(str(result))

    def restore_size(self) -> None:
        self.size.restore(self.master, self.pixels)

    def _close_warning(self) -> tuple[str, tk.Misc] | None:
        if self.check.working:
            return "核對頁還在處理（讀檔、核對或存檔），關閉後要重新來。", self.check
        if self.session.has_unsaved_result:
            return "核對結果還沒儲存，關閉後要重新核對。", self.check
        return None

    def close(self) -> None:
        """核對頁還在處理或有還沒存檔的核對結果時先問一次；關閉前記住視窗大小。"""
        warning = self._close_warning()
        if warning and not messagebox.askyesno(
            BACKUP_TITLE,
            f"{warning[0]}\n\n確定要關閉嗎？",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self.master,
        ):
            self.notebook.select(warning[1])
            return
        self.size.remember(self.master)
        self.check.close()
        for page in self.pages:
            page.background.close()
        self.master.destroy()


def build_backup_window(
    master: tk.Tk, args: argparse.Namespace, *, background: BackgroundFactory = Background, version: str = ""
) -> BackupWindow:
    """依啟動參數組備援視窗：個人設定（`backup_memory`）與備援檔 → 條件來源是備援檔的核對工作階段 → 視窗。
    不讀 `.env`。"""
    memory = backup_memory(args.install_root)
    session: PanelSession | None = None
    choice = BackupChoice(memory, lambda: session.paths)  # 設定檔位置跟著核對工作階段
    session = PanelSession(
        args.review_standard,
        args.config_dir,
        builtin_config_dir=args.builtin_config_dir,
        install_root=args.install_root,
        database=choice,
    )
    return BackupWindow(master, memory, session, choice, background=background, version=version)


def main(argv: list[str] | None = None, *, version: str = "") -> None:
    """`spw-backup`：開 FCN 備援核對視窗；參數同 `spw-panel`（`--install-root` 決定 .local/ 與核對紀錄的位置；
    沒傳時個人設定放 `%APPDATA%\\FCN備援核對\\.local\\`）。

    `version` 是打包的版本，打包的入口（`sp_workflow.backup_package`）傳入，顯示在視窗標題。"""
    args = parse_args(
        argv, description=f"{BACKUP_TITLE}：不連資料庫，用備援檔、貼上的交易明細與起單建檔做準備、核對、放回。"
    )
    enable_windows_dpi_awareness()
    set_windows_app_id()
    master = tk.Tk()
    window = build_backup_window(master, args, version=version)
    window.restore_size()
    apply_window_icon(master)
    usage_log.install(master, window.memory.path.parent / usage_log.FOLDER_NAME)  # 同正式視窗，只記在本機
    error_log.install(window.check.errors)  # 其他分頁與子視窗的非預期錯誤跟核對頁記在同一處（#720）
    master.mainloop()


if __name__ == "__main__":
    main()

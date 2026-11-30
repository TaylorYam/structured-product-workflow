"""備援核對打包試驗視窗（#612 第一步）。

打包成不必安裝的執行檔資料夾（`scripts/build_backup.ps1`）放到公槽，在另一位作業人員的電腦雙擊，
確認公司電腦能從公槽執行。開啟後自動做四件事，各自顯示成功或失敗與秒數：

1. 開 Tk 視窗（秒數是從程式啟動到視窗出現）
2. 用 PyMuPDF 寫一份 PDF 再讀回來
3. 用 Microsoft Word 把一份 Word 轉成 PDF（同正式版的 `word_worker.convert`）
4. 在 Outlook 建一封草稿（只存草稿、沒有收件人，不會寄出）

不需要使用者提供檔案；暫存檔放在系統暫存資料夾，做完就刪。不連資料庫、不寫設定。
"""

from __future__ import annotations

import ctypes
import json
import platform
import queue
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TITLE = "FCN 備援核對打包試驗"
DRAFT_SUBJECT = "FCN 備援核對打包試驗草稿（可直接刪除）"
BUILD_INFO = "build_info.json"  # 打包指令寫進打包資料夾的版本資訊

TK = "Tk 視窗"
PDF = "PyMuPDF 讀 PDF"
WORD = "Word 轉 PDF"
OUTLOOK = "Outlook 草稿"
ROWS = (TK, PDF, WORD, OUTLOOK)
REPORT_TIMEOUT = 180.0  # --report 最多等幾秒（Word 或 Outlook 可能卡在詢問視窗）


@dataclass(frozen=True)
class Outcome:
    """一件事的結果：成功或失敗、花幾秒、補充說明（失敗時是錯誤訊息）。"""

    name: str
    ok: bool
    seconds: float
    detail: str = ""

    def status(self) -> str:
        mark = "成功" if self.ok else "失敗"
        tail = f"：{self.detail}" if self.detail else ""
        return f"{mark}　{self.seconds:.1f} 秒{tail}"

    def line(self) -> str:
        return f"{self.name}　{self.status()}"


def timed(name: str, action: Callable[[], str], clock: Callable[[], float] = time.perf_counter) -> Outcome:
    """執行一件事並計時；任何例外都變成失敗結果，不讓視窗當掉。"""
    start = clock()
    try:
        detail = action()
    except Exception as exc:  # 試驗要把所有失敗原因原樣顯示給使用者回報
        return Outcome(name, False, clock() - start, f"{type(exc).__name__}: {exc}")
    return Outcome(name, True, clock() - start, detail)


# ---- 四件事 -----------------------------------------------------------------


def check_pdf(folder: Path) -> str:
    """用 PyMuPDF 寫一份一頁的 PDF，再開啟讀出文字。"""
    import fitz

    path = folder / "pilot.pdf"
    marker = "FCN backup pilot"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), marker)
        doc.save(path)
    with fitz.open(path) as doc:
        text = doc[0].get_text()
        pages = doc.page_count
    if marker not in text:
        raise RuntimeError("讀回的 PDF 沒有寫進去的文字")
    return f"{pages} 頁，PyMuPDF {fitz.VersionBind}"


_DOCX_PARTS = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    ),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="word/document.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
        "</Relationships>"
    ),
    "word/document.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>FCN 備援核對打包試驗</w:t></w:r></w:p></w:body>"
        "</w:document>"
    ),
}


def write_docx(path: Path) -> Path:
    """寫一份最小的 Word 檔（只用標準函式庫），給 Word 轉 PDF 用。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, xml in _DOCX_PARTS.items():
            package.writestr(name, xml)
    return path


def check_word(folder: Path) -> str:
    """用正式版的 `word_worker.convert` 把一份 Word 轉成 PDF（這裡在背景執行緒直接呼叫，不另開子程式）。"""
    from sp_workflow import word_worker

    source = write_docx(folder / "pilot.docx")
    target = folder / "pilot-word.pdf"
    result = word_worker.convert([[str(source), str(target)]], folder / "word_pid.txt")
    if "fatal" in result:
        raise RuntimeError(f"開不了 Word：{result['fatal']}")
    (only,) = result["results"]
    if not only["ok"]:
        raise RuntimeError(only["error"])
    return f"PDF {target.stat().st_size:,} bytes"


def check_outlook(_: Path) -> str:
    """在 Outlook 預設信箱建一封沒有收件人的草稿；只呼叫 Save()，不會寄出。"""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()  # 在背景執行緒呼叫 COM
    outlook = mail = None
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        mail = outlook.CreateItem(0)  # 0 = olMailItem
        mail.Subject = DRAFT_SUBJECT
        mail.Body = "這是備援核對打包試驗建的草稿，沒有收件人、不會寄出，確認後可以直接刪除。"
        mail.Save()
    finally:
        del mail, outlook  # COM 物件要在 CoUninitialize 之前釋放
        pythoncom.CoUninitialize()
    return "已存到草稿匣（沒有收件人）"


CHECKS: tuple[tuple[str, Callable[[Path], str]], ...] = ((PDF, check_pdf), (WORD, check_word), (OUTLOOK, check_outlook))


def run_checks(
    checks: tuple[tuple[str, Callable[[Path], str]], ...],
    report: Callable[[Outcome], None],
    begin: Callable[[str], None] = lambda name: None,
) -> list[Outcome]:
    """在暫存資料夾依序做每件事，開始時與做完時各回報一次；做完刪掉暫存資料夾。

    Word 或 Outlook 跳出詢問視窗時這裡會停住、沒有逾時；開始的回報讓視窗知道哪一件卡住、卡了多久。
    """
    outcomes = []
    with tempfile.TemporaryDirectory(prefix="fcn-backup-pilot-", ignore_cleanup_errors=True) as tmp:
        for name, check in checks:
            begin(name)
            outcome = timed(name, lambda check=check: check(Path(tmp)))
            outcomes.append(outcome)
            report(outcome)
    return outcomes


# ---- 環境資訊 ---------------------------------------------------------------


def bundle_root() -> Path:
    """打包後是 PyInstaller 解出資料的資料夾；用原始碼執行時是專案根目錄。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def build_info(root: Path) -> str:
    """打包版本（commit 與打包日期）；用原始碼執行或讀不到時寫「原始碼」。"""
    try:
        info = json.loads((root / BUILD_INFO).read_text(encoding="utf-8"))
        return f"{info['commit']}（打包 {info['built']}）"
    except (OSError, ValueError, KeyError, TypeError):
        return "原始碼（未打包）"


def bundled_files(root: Path) -> str:
    """打包進去的設定檔與資料檔數量，確認 config/ 與 assets/ 沒漏掉。"""
    packages = root if getattr(sys, "frozen", False) else root / "src"  # 原始碼執行時套件在 src/ 底下
    config = list((root / "config").glob("*.toml"))
    assets = [
        p for name in ("fcn_checker", "sp_workflow") for p in (packages / name / "assets").glob("*") if p.is_file()
    ]
    return f"設定檔 {len(config)} 個、資料檔 {len(assets)} 個"


def seconds_since_process_start() -> float | None:
    """從作業系統建立這個程序到現在的秒數（含 Python 與套件載入），取不到時回傳 None。"""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")  # 自己的實例，設定 argtypes 不影響其他模組的 windll
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE  # 64 位元的 handle，不能用預設的 int
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_ulonglong)] * 4]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    created, exited, kernel, user, now = (ctypes.c_ulonglong() for _ in range(5))
    if not kernel32.GetProcessTimes(
        kernel32.GetCurrentProcess(),
        ctypes.byref(created),
        ctypes.byref(exited),
        ctypes.byref(kernel),
        ctypes.byref(user),
    ):
        return None
    kernel32.GetSystemTimeAsFileTime(ctypes.byref(now))
    return (now.value - created.value) / 10_000_000  # FILETIME 以 100 奈秒為單位


# ---- 視窗 -------------------------------------------------------------------


class PilotWindow:
    """一列一件事；開啟後自動跑一次，可以再跑、可以複製結果貼到 Issue。"""

    def __init__(
        self,
        root,
        on_done: Callable[[PilotWindow], None] | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.root = root
        self.on_done = on_done  # 每次跑完呼叫（--report 用來寫檔並關閉視窗）
        self.clock = clock
        self.updates: queue.Queue[Outcome | tuple[str, float] | None] = queue.Queue()
        self.outcomes: dict[str, Outcome] = {}
        self.started: dict[str, float] = {}  # 開始了、還沒做完的事 → 開始的時間
        self.running = False
        bundle = bundle_root()
        self.environment = [
            f"版本：{build_info(bundle)}",
            f"執行位置：{sys.executable}",
            f"電腦：Windows {platform.release()}（{platform.version()}），Python {platform.python_version()}",
            f"打包內容：{bundled_files(bundle)}",
        ]

        root.title(TITLE)
        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        ttk.Label(frame, text="開啟後會自動做下面四件事；做完請按「複製結果」貼回 Issue。").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.labels: dict[str, tk.StringVar] = {}
        for row, name in enumerate(ROWS, start=1):
            ttk.Label(frame, text=name, width=16).grid(row=row, column=0, sticky="w", pady=2)
            var = tk.StringVar(value="等待中…")
            ttk.Label(frame, textvariable=var, wraplength=560).grid(row=row, column=1, sticky="w", pady=2)
            self.labels[name] = var
        ttk.Label(frame, text="\n".join(self.environment), foreground="#555", wraplength=720).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(12, 8)
        )
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, sticky="w")
        self.again = ttk.Button(buttons, text="再試一次", command=self.start)
        self.again.grid(row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text="複製結果", command=self.copy).grid(row=0, column=1)
        # 子元件的 <Map> 也會傳到視窗的 binding，只看視窗本身第一次出現
        root.bind("<Map>", lambda event: self.window_opened() if event.widget is root else None, add="+")

    def window_opened(self) -> None:
        """視窗第一次出現在畫面上時記下 Tk 那一列：秒數是從程式啟動到現在。"""
        if TK in self.outcomes:
            return
        self.root.update_idletasks()
        elapsed = seconds_since_process_start()
        detail = "從雙擊到視窗出現" if elapsed is not None else "取不到程式啟動時間"
        self._show(Outcome(TK, True, elapsed or 0.0, detail))

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self.again.state(["disabled"])
        for name, _ in CHECKS:
            self.labels[name].set("等待中…")
            self.outcomes.pop(name, None)
            self.started.pop(name, None)
        threading.Thread(target=self._work, daemon=True).start()
        self.root.after(100, self._poll)

    def _work(self) -> None:
        try:
            run_checks(CHECKS, self.updates.put, lambda name: self.updates.put((name, self.clock())))
        finally:
            self.updates.put(None)

    def _poll(self) -> None:
        while True:
            try:
                item = self.updates.get_nowait()
            except queue.Empty:
                self.root.after(100, self._poll)
                return
            if item is None:
                self.running = False
                self.again.state(["!disabled"])
                if self.on_done is not None:
                    self.on_done(self)
                return
            if isinstance(item, Outcome):
                self._show(item)
            else:
                self._begin(*item)

    def _begin(self, name: str, at: float) -> None:
        self.started[name] = at
        self.labels[name].set("執行中…")

    def _show(self, outcome: Outcome) -> None:
        self.started.pop(outcome.name, None)
        self.outcomes[outcome.name] = outcome
        self.labels[outcome.name].set(outcome.status())

    def report(self) -> str:
        """四列都列出來：做完的寫結果，卡住的寫已執行幾秒，還沒輪到的寫未開始。"""
        now = self.clock()
        lines = []
        for name in ROWS:
            if outcome := self.outcomes.get(name):
                lines.append(outcome.line())
            elif name in self.started:
                lines.append(f"{name}　未完成（已執行 {now - self.started[name]:.1f} 秒）")
            else:
                lines.append(f"{name}　未開始")
        return "\n".join([TITLE, *lines, *self.environment])

    def copy(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.report())


def write_report_and_close(path: Path) -> Callable[[PilotWindow], None]:
    """`--report <檔案>`：跑完（或逾時）把當下的結果寫進檔案並關閉視窗，給維護者在打包後自己驗證用。"""
    written = False

    def done(window: PilotWindow) -> None:
        nonlocal written
        if written:
            return
        written = True
        path.write_text(window.report() + "\n", encoding="utf-8")
        window.root.destroy()

    return done


def main(argv: list[str] | None = None) -> None:
    import argparse
    import tkinter as tk

    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--report", type=Path, help="跑完把結果寫進這個檔案並關閉視窗")
    parser.add_argument(
        "--timeout", type=float, default=REPORT_TIMEOUT, help="--report 最多等幾秒；時間到就寫下當下的結果"
    )
    args = parser.parse_args(argv)
    root = tk.Tk()
    finish = write_report_and_close(args.report) if args.report else None
    window = PilotWindow(root, finish)
    if finish is not None:  # Word 或 Outlook 卡在詢問視窗時，背景執行緒不會結束
        root.after(int(args.timeout * 1000), lambda: finish(window))
    root.after(200, window.start)
    root.mainloop()


if __name__ == "__main__":
    main()

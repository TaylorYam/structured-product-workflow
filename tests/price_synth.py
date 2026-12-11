"""每日價格檔（#682）的虛構資料：用程式現建的 `YYYYMMDD.xlsx`，版面同 `sp_workflow.price_files` 認的格式。資料全部虛構。

一張工作表，第 1 列表頭（同使用者提供的格式），之後每列一檔；中間放區段標題列（只有第一格有字）。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path

import openpyxl

HEADERS = (
    "BBG Code",
    "公司名稱_中文",
    "公司名稱_英文",
    "主要交易所",
    "類型",
    "昨日價格日期",
    "昨日收盤價",
    "昨日開盤價",
    "今日價格日期",
    "今日開盤價",
    "200日波動率",
    "市值(USD/百萬)",
)
SECTIONS = ("US_Index_Component", "JP_HK_Index_Component", "US_LISTED_ETF")  # 區段標題列（只有第一格有字）


def line(
    code: str,
    close: object = 100.5,
    *,
    last: object,
    open_: object = 99.25,
    today: object = None,
    today_open: object = None,
    vol: object = 31.5,
) -> tuple:
    """價格檔的一列：`last` 是昨日價格日期；`today`、`today_open` 只有日股才有。"""
    return (
        code,
        "虛構公司",
        "Fictional Co",
        "虛構交易所",
        "Equity",
        last,
        close,
        open_,
        today,
        today_open,
        vol,
        1234.5,
    )


def write_prices(folder: Path, day: dt.date, lines: Sequence[tuple], *, headers: Sequence[str] = HEADERS) -> Path:
    """在 `folder` 寫一份 `YYYYMMDD.xlsx`：第 1 列表頭，區段標題列夾在資料列之間。"""
    folder.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "工作表1"
    ws.append(list(headers))
    ws.append([SECTIONS[0]])
    half = (len(lines) + 1) // 2
    for row in lines[:half]:
        ws.append(list(row))
    ws.append([SECTIONS[1]])
    for row in lines[half:]:
        ws.append(list(row))
    ws.append([SECTIONS[2]])
    path = folder / f"{day:%Y%m%d}.xlsx"
    wb.save(path)
    return path


def write_folder(folder: Path, files: Mapping[dt.date, Sequence[tuple]]) -> Path:
    """一次寫好好幾份價格檔（日期 → 列）；回傳資料夾。"""
    folder.mkdir(parents=True, exist_ok=True)
    for day, lines in files.items():
        write_prices(folder, day, lines)
    return folder

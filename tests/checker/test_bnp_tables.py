"""BNP 標的表的真實版面（Issue #240）：表格跨頁、列標籤與第一檔名稱換行。

合成 PDF 的標的表一格一行、各格同一個 x，排不出真實樣本「一欄一個 x」的版面，這裡直接用擷取後的行測解析。
標的、名稱與價格皆虛構；行的順序與座標照真實樣本擷取的結果（一頁讀完才換頁、格內文字依寬度拆行）。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from fcn_checker.parsers import bnp, bnp_tables
from fcn_checker.schema import Line

LABEL_X, COLS = 50.0, (150.0, 250.0)


def ln(page: int, x: float, y: float, text: str) -> Line:
    return Line(page, x, y, x + 90, y + 10, text)


def cells(page: int, y: float, *texts: str) -> list[Line]:
    return [ln(page, x, y, t) for x, t in zip(COLS, texts, strict=True)]


def test_reprinted_table_split_across_pages_is_stitched_back():
    """第 18 項重印表跨頁：期初價格標籤後半、自動提前贖回價格的標籤後半與各格後半都印在下一頁頂端。"""
    lines = [
        ln(13, LABEL_X, 676, "連結標的名稱："),
        *cells(13, 676, "虛構甲公司", "虛構乙公司"),
        ln(13, LABEL_X, 692, "期初價格(Initial Price)："),
        *cells(13, 692, "400.0000", "200.0000"),
        ln(13, LABEL_X, 722, "執行價格(Strike"),
        ln(13, LABEL_X, 735, "Price)："),
        ln(13, COLS[0], 722, "320.0000，即期"),
        ln(13, COLS[0], 735, "初價格之80.00%"),
        ln(13, COLS[1], 722, "160.0000，即期"),
        ln(13, COLS[1], 735, "初價格之80.00%"),
        ln(13, LABEL_X, 767, "自動提前贖回價"),
        *cells(13, 766, "400.0000，即期", "200.0000，即期"),
        ln(14, LABEL_X, 79, "格(Automatic"),
        ln(14, LABEL_X, 92, "Early Redemption"),
        ln(14, LABEL_X, 104, "Price)："),
        ln(14, COLS[0], 80, "初價格之"),
        ln(14, COLS[0], 92, "100.00%"),
        ln(14, COLS[1], 80, "初價格之"),
        ln(14, COLS[1], 92, "100.00%"),
        ln(14, LABEL_X, 121, "下限價格(Knock-In"),
        ln(14, LABEL_X, 134, "Price)："),
        *cells(14, 121, "280.0000，即期初價格之70.00%", "140.0000，即期初價格之70.00%"),
        ln(14, LABEL_X, 151, "貨幣(Currency)："),
        *cells(14, 151, "美元", "美元"),
    ]
    table = bnp_tables.price_table("scenario_table", lines, with_tickers=False)
    assert table.ok, table.note
    rows = table.value["rows"]
    assert [r["prices"]["ko"] for r in rows] == [Decimal("400.0000"), Decimal("200.0000")]
    assert [r["prices"]["ki"] for r in rows] == [Decimal("280.0000"), Decimal("140.0000")]
    assert table.value["pcts"]["ko"] == [Decimal("100.00"), Decimal("100.00")]


def test_label_pieces_on_the_same_row_after_a_page_break_are_joined():
    """BNP DACN 投資人須知標的表跨頁（#548）：下一頁頂端的列標籤後半被擷取成同一列的兩段（`格(Automatic`、`Early`），
    後一段落在標籤欄與第一個價格欄之間；接回標籤欄那一行才對得到欄。表多定界價格列（`DACN_PRICE_LABELS`）。"""
    lines = [
        ln(1, LABEL_X, 700, "連結標的名稱："),
        *cells(1, 700, "虛構甲公司", "虛構乙公司"),
        ln(1, LABEL_X, 720, "期初價格(Initial Price)："),
        *cells(1, 720, "400.0000", "200.0000"),
        ln(1, LABEL_X, 740, "執行價格(Strike Price):"),
        *cells(1, 740, "280.0000,即期初價格之70.00%", "140.0000,即期初價格之70.00%"),
        ln(1, LABEL_X, 767, "自動提前贖回價"),
        *cells(1, 766, "400.0000,即期", "200.0000,即期"),
        ln(2, LABEL_X, 79, "格(Automatic"),
        ln(2, 100.0, 79, "Early"),
        ln(2, LABEL_X, 92, "Redemption Price)："),
        *cells(2, 80, "初價格之100.00%", "初價格之100.00%"),
        ln(2, LABEL_X, 121, "下限價格(Knock-In Price)："),
        *cells(2, 121, "240.0000,即期初價格之60.00%", "120.0000,即期初價格之60.00%"),
        ln(2, LABEL_X, 141, "定界價格(Barrier Price)："),
        *cells(2, 141, "280.0000,即期初價格之70.00%", "140.0000,即期初價格之70.00%"),
        ln(2, LABEL_X, 160, "貨幣(Currency)："),
        *cells(2, 160, "美元", "美元"),
    ]
    table = bnp_tables.price_table("underlying_table", lines, with_tickers=False, labels=bnp_tables.DACN_PRICE_LABELS)
    assert table.ok, table.note
    rows = table.value["rows"]
    assert [r["prices"]["ko"] for r in rows] == [Decimal("400.0000"), Decimal("200.0000")]
    assert [r["prices"]["barrier"] for r in rows] == [Decimal("280.0000"), Decimal("140.0000")]
    assert table.value["pcts"]["barrier"] == [Decimal("70.00"), Decimal("70.00")]


def test_barrier_label_glued_to_the_first_price_is_split():
    """BNP DACN 投資人須知（#548）：定界價格列標籤和第一檔價格擷取成同一行（`定界價格(Barrier Price)： 1.0000,即期初價格之`），
    後半在下一行；拆開後照欄讀（`split_merged_cells`，範本規格 bnp-zh-dacn-iis.md §3）。"""
    lines = [
        ln(1, LABEL_X, 100, "連結標的名稱："),
        *cells(1, 100, "虛構甲公司", "虛構乙公司"),
        ln(1, LABEL_X, 120, "期初價格(Initial Price)："),
        *cells(1, 120, "400.0000", "200.0000"),
        ln(1, LABEL_X, 140, "執行價格(Strike Price):"),
        *cells(1, 140, "280.0000,即期初價格之70.00%", "140.0000,即期初價格之70.00%"),
        ln(1, LABEL_X, 160, "自動提前贖回價格(Automatic Early Redemption Price)："),
        *cells(1, 160, "400.0000,即期初價格之100.00%", "200.0000,即期初價格之100.00%"),
        merged(1, 180, (LABEL_X, "定界價格(Barrier Price)："), (COLS[0], "280.0000,即期初價格之")),
        ln(1, COLS[0], 192, "70.00%"),
        ln(1, COLS[1], 180, "140.0000,即期初價格之"),
        ln(1, COLS[1], 192, "70.00%"),
        ln(1, LABEL_X, 210, "貨幣(Currency)："),
        *cells(1, 210, "美元", "美元"),
    ]
    table = bnp_tables.price_table("underlying_table", lines, with_tickers=False, labels=bnp_tables.DACN_PRICE_LABELS)
    assert table.ok, table.note
    assert [r["prices"]["barrier"] for r in table.value["rows"]] == [Decimal("280.0000"), Decimal("140.0000")]
    assert table.value["pcts"]["barrier"] == [Decimal("70.00"), Decimal("70.00")]


def test_fcn_table_without_a_barrier_row_reads_as_before():
    """標的表列標籤由呼叫端給：FCN（預設 `PRICE_LABELS`）照舊；DACN 標籤遇到沒有定界價格列的表照讀、只是沒有該列
    （配息門檻由 `parsers/bnp_dacn.barrier_pct` 判讀不到，範本辨識另判不支援的版本）。"""
    lines = [
        ln(1, LABEL_X, 100, "連結標的名稱："),
        *cells(1, 100, "虛構甲公司", "虛構乙公司"),
        ln(1, LABEL_X, 120, "期初價格(Initial Price)："),
        *cells(1, 120, "400.0000", "200.0000"),
        ln(1, LABEL_X, 140, "執行價格(Strike Price):"),
        *cells(1, 140, "280.0000,即期初價格之70.00%", "140.0000,即期初價格之70.00%"),
        ln(1, LABEL_X, 160, "自動提前贖回價格(Automatic Early Redemption Price)："),
        *cells(1, 160, "400.0000,即期初價格之100.00%", "200.0000,即期初價格之100.00%"),
        ln(1, LABEL_X, 180, "貨幣(Currency)："),
        *cells(1, 180, "美元", "美元"),
    ]
    fcn = bnp_tables.price_table("underlying_table", lines, with_tickers=False)
    assert fcn.ok, fcn.note
    assert "barrier" not in fcn.value["pcts"]
    dacn = bnp_tables.price_table("underlying_table", lines, with_tickers=False, labels=bnp_tables.DACN_PRICE_LABELS)
    assert dacn.ok, dacn.note
    assert dacn.value["pcts"] == fcn.value["pcts"]


def test_initial_price_label_split_across_pages():
    """跨頁的只有期初價格標籤後半（`Price)：` 在下一頁頂端、排在各格之後）。"""
    lines = [
        ln(13, LABEL_X, 738, "連結標的名稱："),
        *cells(13, 738, "虛構甲公司", "虛構乙公司"),
        ln(13, LABEL_X, 767, "期初價格(Initial"),
        *cells(13, 767, "400.0000", "200.0000"),
        ln(14, LABEL_X, 79, "Price)："),
        ln(14, LABEL_X, 96, "執行價格(Strike Price)："),
        *cells(14, 96, "320.0000，即期初價格之80.00%", "160.0000，即期初價格之80.00%"),
        ln(14, LABEL_X, 127, "自動提前贖回價格(Automatic Early Redemption Price)："),
        *cells(14, 127, "400.0000，即期初價格之100.00%", "200.0000，即期初價格之100.00%"),
        ln(14, LABEL_X, 160, "貨幣(Currency)："),
        *cells(14, 160, "美元", "美元"),
    ]
    table = bnp_tables.price_table("scenario_table", lines, with_tickers=False)
    assert table.ok, table.note
    assert [r["prices"]["initial"] for r in table.value["rows"]] == [Decimal("400.0000"), Decimal("200.0000")]


def _art11(name_lines: list[Line]) -> list[Line]:
    return [
        ln(4, 50, 114, "11."),
        ln(4, 80, 116, "連結標的資產價格，及其相對權重、與投資績效之關連情形："),
        *name_lines,
        ln(4, LABEL_X, 171, "彭博代碼："),
        *cells(4, 170, "ZBA UW", "ZBB UN"),
        ln(4, LABEL_X, 188, "交易所："),
        *cells(4, 188, "那斯達克全球精選", "紐約證券交易所"),
        ln(4, LABEL_X, 219, "期初價格(Initial Price)："),
        *cells(4, 219, "400.0000", "200.0000"),
        ln(4, LABEL_X, 260, "執行價格(Strike Price):"),
        *cells(4, 260, "320.0000 即期初價格之80.00%", "160.0000 即期初價格之80.00%"),
        ln(4, LABEL_X, 302, "自動提前贖回價格(Automatic Early Redemption Price)："),
        *cells(4, 302, "400.0000 即期初價格之100.00%", "200.0000 即期初價格之100.00%"),
        ln(4, LABEL_X, 340, "貨幣(Currency)："),
        *cells(4, 340, "美元", "美元"),
    ]


def test_name_label_wrapped_onto_two_lines():
    """「連結標的名稱：」在標籤欄換行成「連結標的名」「稱：」：仍找得到第 11 項標的表與各檔名稱。"""
    art11 = _art11(
        [
            ln(4, LABEL_X, 141, "連結標的名"),
            ln(4, LABEL_X, 154, "稱："),
            ln(4, COLS[0], 141, "虛構甲公司（德"),
            ln(4, COLS[0], 154, "拉瓦州）"),
            ln(4, COLS[1], 141, "虛構乙公司"),
        ]
    )
    table = bnp_tables.price_table("underlying_table", bnp._art11_region(art11), with_tickers=True)
    assert table.ok, table.note
    assert table.value["tickers"] == ["ZBA UW", "ZBB UN"]
    assert table.value["names"] == ["虛構甲公司（德拉瓦州）", "虛構乙公司"]


def test_first_name_on_the_label_line_wrapped():
    """第一檔名稱和標籤同一行又換行（「連結標的名稱：  虛構甲乙」＋「丙丁公司」）：接成同一檔。"""
    art11 = _art11(
        [
            ln(4, LABEL_X, 126, "連結標的名稱：  虛構甲乙"),
            ln(4, COLS[0], 139, "丙丁公司"),
            ln(4, COLS[1], 126, "虛構戊己公"),
            ln(4, COLS[1], 139, "司"),
        ]
    )
    table = bnp_tables.price_table("underlying_table", bnp._art11_region(art11), with_tickers=True)
    assert table.ok, table.note
    assert table.value["names"] == ["虛構甲乙丙丁公司", "虛構戊己公司"]


def merged(page: int, y: float, *parts: tuple[float, str]) -> Line:
    """擷取時併成一行的多格（各段從自己的 x 起排，每字寬 5）：帶逐字位置，`split_merged_cells` 才拆得開。"""
    text, spans = "", []
    for x, part in parts:
        if text:
            text += " "
            spans.append((spans[-1][1], spans[-1][1] + 1))
        text += part
        spans += [(x + 5 * i, x + 5 * i + 5) for i in range(len(part))]
    return Line(page, parts[0][0], y, spans[-1][1], y + 10, text, char_spans=tuple(spans))


def test_cells_merged_into_one_line_before_a_page_break_are_split_back():
    """投資人須知標的表在頁尾跨頁（#311）：執行價格列的標籤與各格前半被擷取成同一行，各格後半在下一頁頂端。"""
    lines = [
        ln(1, LABEL_X, 700, "連結標的名稱："),
        *cells(1, 700, "虛構甲公司", "虛構乙公司"),
        ln(1, LABEL_X, 720, "期初價格(Initial Price)："),
        *cells(1, 720, "400.0000", "200.0000"),
        merged(
            1,
            760,
            (LABEL_X, "執行價格(Strike Price):"),
            (COLS[0], "280.0000,即期初價格之"),
            (COLS[1], "140.0000,即期初價格之"),
        ),
        *cells(2, 60, "70.00%", "70.00%"),
        ln(2, LABEL_X, 80, "自動提前贖回價格(Automatic Early Redemption Price)："),
        *cells(2, 80, "280.0000,即期初價格之70.00%", "140.0000,即期初價格之70.00%"),
        ln(2, LABEL_X, 100, "貨幣(Currency)："),
        *cells(2, 100, "美元", "美元"),
    ]
    split = bnp_tables.split_merged_cells(lines)
    assert [(x.x0, x.text) for x in split[6:9]] == [
        (LABEL_X, "執行價格(Strike Price):"),
        (COLS[0], "280.0000,即期初價格之"),
        (COLS[1], "140.0000,即期初價格之"),
    ]
    table = bnp_tables.price_table("scenario_table", lines, with_tickers=False)
    assert table.ok, table.note
    assert table.value["pcts"]["strike"] == [Decimal("70.00"), Decimal("70.00")]
    assert [r["prices"]["strike"] for r in table.value["rows"]] == [Decimal("280.0000"), Decimal("140.0000")]


# ---------------------------------------------------------------- FCN_Stepdown 日期表 KO 欄（workflow #642）


def _date_table(*rows: tuple[str, ...], header: tuple[str, ...] | None = None) -> list[Line]:
    """第 14 項 P 型日期表：表頭「j」、各欄表頭，之後每列「期別、各格」一格一行（照真實樣本的擷取順序）；日期虛構。"""
    header = header or ("自動提前贖回評價日", "配息日", "自動提前贖回價格", "(Automatic Early", "Redemption Price)")
    out = [ln(11, 68, 200, "j"), *(ln(11, 120 + 100 * i, 200 + i, t) for i, t in enumerate(header))]
    for k, row in enumerate(rows, start=1):
        y = 240 + 18 * k
        out += [ln(11, 67, y, str(k)), *(ln(11, 120 + 150 * i, y, t) for i, t in enumerate(row))]
    return [*out, ln(11, 63, 420, "(9) 營業日：虛構城市之營業日。")]


def test_stepdown_date_table_reads_the_ko_column():
    table = bnp_tables.date_table(
        _date_table(
            ("2031 年3 月10 日", "2031 年3 月13 日", "即期初價格之101.00%"),
            ("2031 年4 月10 日", "2031 年4 月15 日", "即期初價格之99.50%"),
        )
    )
    assert table.ok, table.note
    assert table.value["type"] == "P"
    assert [r["ko"] for r in table.value["rows"]] == [Decimal("101.00"), Decimal("99.50")]


def test_fcn_date_table_has_no_ko_key():
    header = ("自動提前贖回評價日", "配息日")
    table = bnp_tables.date_table(_date_table(("2031 年3 月10 日", "2031 年3 月13 日"), header=header))
    assert table.ok and "ko" not in table.value["rows"][0]


@pytest.mark.parametrize(
    "row",
    [
        ("2031 年3 月10 日", "即期初價格之101.00%", "2031 年3 月13 日"),  # KO 格在配息日欄
        ("2031 年3 月10 日", "2031 年3 月13 日", "2031 年3 月14 日"),  # KO 欄是日期
        ("2031 年3 月10 日", "2031 年3 月13 日", "即期初價格之101.0%"),  # 不是 2 位小數
        ("2031 年3 月10 日", "2031 年3 月13 日"),  # 少一格
    ],
    ids=["ko-in-payment-column", "date-in-ko-column", "one-decimal", "missing-cell"],
)
def test_stepdown_date_table_rows_out_of_shape_are_invalid(row):
    assert not bnp_tables.date_table(_date_table(row)).ok


def test_ko_column_after_a_daily_header_is_not_a_known_header():
    """KO 每日觀察（D 型）加 KO 欄沒有樣本：表頭不認得（說明書範本判不支援）。"""
    header = ("配息期開始日", "配息期結束日", "配息日", "自動提前贖回價格", "(Automatic Early", "Redemption Price)")
    row = ("2031 年2 月10 日", "2031 年3 月10 日", "2031 年3 月13 日", "即期初價格之101.00%")
    table = bnp_tables.date_table(_date_table(row, header=header))
    assert not table.ok and "表頭" in table.note

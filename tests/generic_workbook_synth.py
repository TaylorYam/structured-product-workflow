"""合成的 ELN 通用工作簿（#691）：直接用 XML 組出 `.xlsm`，有 VBA 部件、公式（一般、共用公式、陣列公式）、外部連結、
圖形、表單控制項、註解、定義名稱、calcChain（每個公式格一筆），以及多張 `ELN待建檔_yyyymm` 分頁。商品、TDCC、價格與日期
全部虛構。

一列是 {欄名: 值}；值是文字、數字、日期，或 `F`（公式與上次算出來的值）、`Shared`（共用公式的主格或子格）、`Array`、
`Error`（Excel 錯誤值格，`t="e"`；也可以當 `F` 上次算出來的值）。表頭列、欄的順序可以換（測試「表頭往下移」
「欄位順序打亂」）。資料列沒值的欄寫成有樣式的空白格（像真的工作簿那樣先拉好格式）。
"""

from __future__ import annotations

import datetime as dt
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel

HEADERS = [
    "TS/IIS完成檢核", "交易日期", "Product", "TDCC Code", "ISIN Code", "私銀註記", "UF", "計價幣別", "單位面額",
    "分公司_1", "分公司_1_承作金額", "交易日", "發行日", *(f"比價日_{n}" for n in range(1, 13)), "下一比價日",
    "最終比價日", "到期日", "期初定價", "KO(%)", "KO(Freq)", "KO(memo)", "K(%)", "KI(%)", "KI(Freq)",
    "Coupon p.a. (%)", "天期(月)", "Non-Call(月)",
    *(f"UL_{i}{s}" for i in range(1, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價", "_Memo")),
]  # fmt: skip

DATE_STYLE, BLANK_STYLE = 1, 2  # cellXfs：1 是日期格式（yyyy/m/d），2 是一般格式的空白格（有底色）
VBA = b"VBA-PROJECT-SYNTHETIC\x00\x01\x02" * 50
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@dataclass(frozen=True)
class F:
    """公式格：公式與上次算出來的值。"""

    formula: str
    cached: Any = None


@dataclass(frozen=True)
class Error:
    """Excel 錯誤值（`#N/A`、`#DIV/0!`…）：格子寫成 `t="e"`。"""

    text: str


@dataclass(frozen=True)
class Shared:
    """共用公式（shared formula）的格子：主格有 `formula` 與 `ref`（整組的範圍），子格只有 `si`。"""

    si: int
    cached: Any = None
    formula: str | None = None
    ref: str | None = None


@dataclass(frozen=True)
class Array:
    """陣列公式的主格（`ref` 是整個陣列的範圍；範圍內其他格只有值）。"""

    formula: str
    ref: str
    cached: Any = None


@dataclass
class Sheet:
    rows: list[dict[str, Any]]
    headers: list[str] = field(default_factory=lambda: list(HEADERS))
    header_row: int = 2
    merges: list[str] = field(default_factory=list)


def row(tdcc: str, day: dt.date | str | int, **cells: Any) -> dict[str, Any]:
    """一列待建檔：ISIN、比價日空白，兩檔標的、收盤價（價格已填）。`day` 是交易日期（日期、文字或數字 20261211）。"""
    out: dict[str, Any] = {
        "TS/IIS完成檢核": F('IF(E3="","待檢核","V")', "待檢核"),
        "交易日期": day,
        "Product": "FCN",
        "TDCC Code": tdcc,
        "私銀註記": "V",
        "UF": 2.15,
        "計價幣別": "USD",
        "單位面額": 10000,
        "分公司_1": "測試分行",
        "分公司_1_承作金額": 30000,
        "交易日": day,
        "期初定價": "收盤價",
        "UL_1": "AAA UW",
        "UL_1_進場價": 100,
        "UL_1_執行價": 80,
        "UL_1_下限價": 65,
        "UL_1_KO價": 100,
        "UL_2": "BBB UN",
        "UL_2_進場價": 50.5,
        "UL_2_執行價": 40.4,
        "UL_2_下限價": 32.825,
        "UL_2_KO價": 50.5,
        **{f"UL_{i}{s}": "-" for i in range(3, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")},
    }
    out.update(cells)
    return out


class _Strings:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.index: dict[str, int] = {}

    def add(self, text: str) -> int:
        if text not in self.index:
            self.index[text] = len(self.items)
            self.items.append(text)
        return self.index[text]

    def xml(self) -> str:
        sis = "".join(f"<si><t>{escape(s)}</t></si>" for s in self.items)
        return f'<sst xmlns="{MAIN_NS}" count="{len(self.items)}" uniqueCount="{len(self.items)}">{sis}</sst>'


def _cell(ref: str, value: Any, strings: _Strings, formulas: list[str]) -> str:
    if value is None:
        return f'<c r="{ref}" s="{BLANK_STYLE}"/>'
    if isinstance(value, Shared):
        formulas.append(ref)
        shown = "" if value.cached is None else f"<v>{value.cached}</v>"
        if value.formula is None:
            return f'<c r="{ref}"><f t="shared" si="{value.si}"/>{shown}</c>'
        return f'<c r="{ref}"><f t="shared" ref="{value.ref}" si="{value.si}">{escape(value.formula)}</f>{shown}</c>'
    if isinstance(value, Array):
        formulas.append(ref)
        return f'<c r="{ref}"><f t="array" ref="{value.ref}">{escape(value.formula)}</f><v>{value.cached}</v></c>'
    if isinstance(value, Error):
        return f'<c r="{ref}" t="e"><v>{escape(value.text)}</v></c>'
    if isinstance(value, F):
        formulas.append(ref)
        cached = value.cached
        if isinstance(cached, Error):
            return f'<c r="{ref}" t="e"><f>{escape(value.formula)}</f><v>{escape(cached.text)}</v></c>'
        if isinstance(cached, str):
            return f'<c r="{ref}" t="str"><f>{escape(value.formula)}</f><v>{escape(cached)}</v></c>'
        if isinstance(cached, dt.date):
            return f'<c r="{ref}" s="{DATE_STYLE}"><f>{escape(value.formula)}</f><v>{to_excel(cached)}</v></c>'
        shown = "" if cached is None else f"<v>{cached}</v>"
        return f'<c r="{ref}"><f>{escape(value.formula)}</f>{shown}</c>'
    if isinstance(value, dt.date):
        return f'<c r="{ref}" s="{DATE_STYLE}"><v>{to_excel(value)}</v></c>'
    if isinstance(value, int | float | Decimal):
        return f'<c r="{ref}"><v>{value}</v></c>'
    return f'<c r="{ref}" t="s"><v>{strings.add(str(value))}</v></c>'


def _sheet_xml(sheet: Sheet, strings: _Strings, formulas: list[str], *, decorated: bool) -> str:
    rows = []
    top = sheet.header_row - 1  # 表頭以上：最上面一列放「最新交易日」公式，其他留空
    if top >= 1:
        cells = f'<c r="A1" t="s"><v>{strings.add("最新交易日")}</v></c>' + _cell(
            "B1", F("MAX(B:B)", dt.date(2026, 12, 11)), strings, formulas
        )
        rows.append(f'<row r="1" spans="1:2">{cells}</row>')
        for r in range(2, sheet.header_row):
            rows.append(f'<row r="{r}"><c r="A{r}" t="s"><v>{strings.add(f"說明第 {r} 列")}</v></c></row>')
    header = "".join(
        _cell(f"{get_column_letter(c)}{sheet.header_row}", name, strings, formulas)
        for c, name in enumerate(sheet.headers, start=1)
    )
    rows.append(f'<row r="{sheet.header_row}">{header}</row>')
    for n, values in enumerate(sheet.rows, start=sheet.header_row + 1):
        cells = "".join(
            _cell(f"{get_column_letter(c)}{n}", values.get(name), strings, formulas)
            for c, name in enumerate(sheet.headers, start=1)
        )
        rows.append(f'<row r="{n}" spans="1:{len(sheet.headers)}">{cells}</row>')
    last = sheet.header_row + len(sheet.rows) + 2
    rows.append(f'<row r="{last}" s="{BLANK_STYLE}" customFormat="1"/>')  # 空白、只有格式的列
    merged = "".join(f'<mergeCell ref="{m}"/>' for m in sheet.merges)
    merges = f'<mergeCells count="{len(sheet.merges)}">{merged}</mergeCells>' if sheet.merges else ""
    tail = (
        '<dataValidations count="1"><dataValidation type="list" sqref="F3:F99"><formula1>"V,-"</formula1>'
        "</dataValidation></dataValidations>"
    )
    if decorated:
        tail += '<drawing r:id="rId1"/><legacyDrawing r:id="rId2"/>'
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<worksheet xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        f'<sheetPr codeName="Sheet"/><dimension ref="A1:{get_column_letter(len(sheet.headers))}{last}"/>'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="2" topLeftCell="A3" state="frozen"/></sheetView>'
        '</sheetViews><sheetFormatPr defaultRowHeight="13.5"/>'
        f'<cols><col min="1" max="{len(sheet.headers)}" width="12" style="{BLANK_STYLE}" customWidth="1"/></cols>'
        f"<sheetData>{''.join(rows)}</sheetData>{merges}{tail}</worksheet>"
    )


STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<styleSheet xmlns="{MAIN_NS}">'
    '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy/m/d"/></numFmts>'
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFFFFF00"/></patternFill></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="2" borderId="0" xfId="0" applyFill="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
)


def build(path: Path, sheets: dict[str, Sheet], *, macro: bool = True) -> Path:
    """組出通用工作簿：第一張是不相關的說明分頁，接著 `sheets`（第一張月份分頁掛圖形、表單控制項與註解）。"""
    strings = _Strings()
    parts: dict[str, str | bytes] = {}
    sheet_entries, wb_rels, overrides, calc = [], [], [], []
    names = ["說明", *sheets]
    for n, name in enumerate(names, start=1):
        formulas: list[str] = []
        if n == 1:
            xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<worksheet xmlns="{MAIN_NS}">'
                f'<sheetData><row r="1"><c r="A1" t="s"><v>{strings.add("每月一張待建檔分頁")}</v></c>'
                '<c r="B1"><f>[1]Data!$A$1</f><v>42</v></c></row></sheetData></worksheet>'
            )
            formulas.append("B1")
        else:
            xml = _sheet_xml(sheets[name], strings, formulas, decorated=n == 2)
        parts[f"xl/worksheets/sheet{n}.xml"] = xml
        calc += [f'<c r="{ref}" i="{n}"/>' for ref in formulas]
        sheet_entries.append(f'<sheet name="{escape(name)}" sheetId="{n}" r:id="rId{n}"/>')
        wb_rels.append(f'<Relationship Id="rId{n}" Type="{DOC_REL}/worksheet" Target="worksheets/sheet{n}.xml"/>')
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{n}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    count = len(names)
    wb_rels += [
        f'<Relationship Id="rId{count + 1}" Type="{DOC_REL}/styles" Target="styles.xml"/>',
        f'<Relationship Id="rId{count + 2}" Type="{DOC_REL}/sharedStrings" Target="sharedStrings.xml"/>',
        f'<Relationship Id="rId{count + 3}" Type="{DOC_REL}/externalLink" Target="externalLinks/externalLink1.xml"/>',
        f'<Relationship Id="rId{count + 4}" Type="{DOC_REL}/calcChain" Target="calcChain.xml"/>',
    ]
    if macro:
        wb_rels.append(
            f'<Relationship Id="rId{count + 5}" Type="http://schemas.microsoft.com/office/2006/relationships/vbaProject"'
            ' Target="vbaProject.bin"/>'
        )
        parts["xl/vbaProject.bin"] = VBA
    first_month = 2
    parts["xl/worksheets/_rels/sheet2.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{DOC_REL}/drawing" Target="../drawings/drawing1.xml"/>'
        f'<Relationship Id="rId2" Type="{DOC_REL}/vmlDrawing" Target="../drawings/vmlDrawing1.vml"/>'
        f'<Relationship Id="rId3" Type="{DOC_REL}/comments" Target="../comments1.xml"/>'
        f'<Relationship Id="rId4" Type="{DOC_REL}/ctrlProp" Target="../ctrlProps/ctrlProp1.xml"/>'
        "</Relationships>"
    )
    parts["xl/drawings/drawing1.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<xdr:wsDr '
        'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><xdr:twoCellAnchor>'
        "<xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
        "<xdr:to><xdr:col>2</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
        '<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="2" name="Button 1"/><xdr:cNvSpPr/></xdr:nvSpPr><xdr:spPr/></xdr:sp>'
        "<xdr:clientData/></xdr:twoCellAnchor></xdr:wsDr>"
    )
    parts["xl/drawings/vmlDrawing1.vml"] = (
        '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">'
        '<v:shape id="_x0000_s1025" type="#_x0000_t201"><x:ClientData ObjectType="Button">'
        "<x:FmlaMacro>[0]!RunMacro</x:FmlaMacro></x:ClientData></v:shape></xml>"
    )
    parts["xl/comments1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<comments xmlns="{MAIN_NS}"><authors>'
        '<author>作業</author></authors><commentList><comment ref="A1" authorId="0"><text><t>合成註解</t></text>'
        "</comment></commentList></comments>"
    )
    parts["xl/ctrlProps/ctrlProp1.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        '<formControlPr xmlns="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main" objectType="Button" '
        'lockText="1"/>'
    )
    parts["xl/externalLinks/externalLink1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<externalLink xmlns="{MAIN_NS}" '
        f'xmlns:r="{REL_NS}"><externalBook r:id="rId1"><sheetNames><sheetName val="Data"/></sheetNames>'
        '<sheetDataSet><sheetData sheetId="0"><row r="1"><cell r="A1"><v>42</v></cell></row></sheetData>'
        "</sheetDataSet></externalBook></externalLink>"
    )
    parts["xl/externalLinks/_rels/externalLink1.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{DOC_REL}/externalLinkPath" Target="other.xlsx" TargetMode="External"/>'
        "</Relationships>"
    )
    parts["xl/calcChain.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<calcChain xmlns="{MAIN_NS}">{"".join(calc)}</calcChain>'
    )
    month = names[first_month - 1]
    parts["xl/workbook.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        '<workbookPr codeName="ThisWorkbook"/><bookViews><workbookView activeTab="1"/></bookViews>'
        f"<sheets>{''.join(sheet_entries)}</sheets>"
        f'<externalReferences><externalReference r:id="rId{count + 3}"/></externalReferences>'
        f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="1" hidden="1">'
        f"'{escape(month)}'!$A$2:$D$9</definedName><definedName name=\"批次\">'{escape(month)}'!$B$1</definedName>"
        '</definedNames><calcPr calcId="191029"/></workbook>'
    )
    parts["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(wb_rels)}'
        "</Relationships>"
    )
    parts["xl/styles.xml"] = STYLES
    parts["xl/sharedStrings.xml"] = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' + strings.xml()
    main_type = (
        "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
        if macro
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/>'
        '<Default Extension="vml" ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{main_type}"/>{"".join(overrides)}'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/calcChain.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.calcChain+xml"/>'
        '<Override PartName="/xl/externalLinks/externalLink1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"/>'
        '<Override PartName="/xl/drawings/drawing1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
        '<Override PartName="/xl/comments1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"/>'
        '<Override PartName="/xl/ctrlProps/ctrlProp1.xml" ContentType="application/vnd.ms-excel.controlproperties+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{DOC_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        for name, data in parts.items():
            z.writestr(name, data)
    return path


def members(path: Path) -> dict[str, bytes]:
    """zip 成員 → 內容（依原順序）。"""
    with zipfile.ZipFile(path) as z:
        return {info.filename: z.read(info) for info in z.infolist()}


def sheet_part(path: Path, name: str) -> str:
    """分頁名稱 → 分頁 XML 的 zip 路徑（合成檔：說明是 sheet1，之後依序）。"""
    import re

    with zipfile.ZipFile(path) as z:
        workbook = z.read("xl/workbook.xml").decode()
    ids = re.findall(r'<sheet name="([^"]*)" sheetId="\d+" r:id="rId(\d+)"/>', workbook)
    return next(f"xl/worksheets/sheet{n}.xml" for sheet, n in ids if sheet == name)


def row_xml(path: Path, name: str) -> dict[int, str]:
    """分頁每一列的原始 XML（逐字比對沒回填的列）。"""
    import re

    xml = members(path)[sheet_part(path, name)].decode()
    return {int(m.group(1)): m.group(0) for m in re.finditer(r'<row r="(\d+)"[^>]*?(?:/>|>.*?</row>)', xml, re.S)}


def column(header: str) -> str:
    """欄名 → 標準欄序（`HEADERS`）時的欄位字母。"""
    return get_column_letter(HEADERS.index(header) + 1)

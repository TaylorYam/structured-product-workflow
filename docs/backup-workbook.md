# 備援檔格式／Backup Workbook Format

> 本文件中英並列：上半為繁體中文，下半為英文，兩者內容相同。修改時兩區必須同步更新；若內容不一致，以英文版為準。
>
> This document is bilingual: Traditional Chinese first, English below, with the same content. Update both sections together; if they differ, the English version prevails.

[繁體中文](#繁體中文) | [English](#english)

## 繁體中文

備援核對（[ADR 0035](adr/0035-database-free-backup-check.md)、路線圖 #611）的輸入是一個交易日一份的 Excel（備援檔）：交易明細是哪一天，就做哪一天（使用者 2026-12-01 定案，#614）。讀取在 `sp_workflow.backup_book.read_backup`（#613）：只讀檔、不連資料庫。空白範本由程式產生（`backup_book.write_template`），四個分頁用正式名稱、只有表頭、沒有任何資料，信箱與評等兩頁隱藏；repo 不放填好的範本或樣本。

股價不在備援檔（#682，使用者 2026-12-11 定案）：改讀價格檔資料夾裡每天早上更新的每日價格檔，見下面「價格檔」。以前的 BBG_DATA、日股開盤(需要再貼) 兩頁拿掉，不留備案。

### 分頁

| 分頁 | 誰填 | 版面 | 讀成 |
| --- | --- | --- | --- |
| 交易明細 | 作業人員貼那個交易日的 | 同每日更新的交易明細：第 1 列欄名，新版面（FC1、FC2、新加坡）或舊版面都可以 | 同每日匯入（`DailyFile`，只有交易明細、沒有股價） |
| 起單建檔 | 作業人員貼那個交易日的 | 同每天的起單建檔：表頭在前 5 列（目前第 2 列、從 B 欄開始），欄名不分大小寫、不看位置 | 原始格子同 `order_terms.read_sheet`；`BackupBook.order_rows` 解讀成 `OrderRow` |
| 信箱（隱藏） | 人維護 | 第 1 列表頭：名字、信箱、單位、固定副本、別名；一人一列 | `mailbox.Mailbox` |
| 評等（隱藏） | 人維護 | 第 1 列表頭：上手、角色、名稱、標準普爾、穆迪、惠譽、生效日；一個機構一個生效日一列 | `credit_ratings.RatingRows` |

正式分頁名稱是上表第一欄、範本上的名稱（使用者 2026-12-01 定案）。比對時不管前後空白、全半形與大小寫。同一個分頁出現兩種寫法時不知道讀哪一個，整份不讀。其他分頁不讀：#682 以前的備援檔多 BBG_DATA、日股開盤(需要再貼) 兩頁時照樣讀，那兩頁不讀。

信箱、評等是人維護的副本，範本裡隱藏（Excel 的「取消隱藏」可以打開來改）；讀取時隱藏或不隱藏都照讀。

### 各分頁的規則

- **交易明細、起單建檔**：和每日匯入、起單資料讀單獨的檔案是同一個讀取端，規則一字不改（`daily_import.read_daily_sheets`、`order_terms.sheet_rows`）。
- **信箱**：名字、信箱必填；信箱格式同資料庫的檢查（要像 `name@example.com`）；單位空白存成沒有；固定副本填「是」（也收 Y、V、TRUE、1），空白或「否」是不是。別名用「、」「,」「;」或換行分開。名字、別名不分大小寫不能重複。
- **評等**：上手代碼是大寫英文字母、角色是「發行機構」或「保證機構」、名稱必填（同評等維護畫面）。評等寫法統一（`a－` → `A-`），格式不對的不收；`-`、`—` 或空白是沒有那家評等，三家至少要有一家。生效日空白或「最初」是第一批評等（不設起始日）；「-」不算空白，記成問題。同一個機構同一個生效日只能一列；同一個機構好幾列的名稱以第一列為準。

### 錯誤

- **整份不讀**（`BackupBookError`，是 `OperatorError`，訊息點名分頁）：打不開；缺分頁（一次列出全部）；同一個分頁兩種寫法；任何一頁的表頭不對；交易明細照每日匯入整份不匯入的情況；起單建檔找不到表頭或少欄。
- **個別列**（其他列照讀）：交易明細的問題同每日匯入記在 `DailyFile`（擋下、取消）；起單建檔的格子讀不懂記在那一檔的 `OrderRow.notes`；信箱、評等的問題記在 `BackupBook.problems`（分頁、列號、說明），那一列（或那個別名）不讀。

### 價格檔（#682）

讀取在 `sp_workflow.price_files`：只讀檔、不連資料庫。平常的每日匯入（資料庫、`BBG_Data`）不用它，也沒有改。

- **資料夾**：公槽上每天早上更新的價格檔資料夾，一天一份、檔名 `YYYYMMDD.xlsx`。作業人員**只選資料夾、不選檔**（備援視窗最上方的「價格檔資料夾」，選了記在每個人本機的設定，同 #633；指令版 `fcn-batch --backup … --price-folder <資料夾>`）。程式不帶任何預設路徑。檔名不是八位數日期加 `.xlsx` 的（例如 Excel 開著時的 `~$…`）不看。
- **格式**：第一張工作表（目前叫「工作表1」），第 1 列表頭：BBG Code、公司名稱_中文、公司名稱_英文、主要交易所、類型、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率、市值(USD/百萬)。依欄名找欄、位置不拘；讀 BBG Code、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率，缺任何一欄時那一份不能用。中間的區段標題列（`US_Index_Component`、`JP_HK_Index_Component`、`US_LISTED_ADR`、`US_LISTED_ETF`、`JP&HK_LISTED_ETF`）只有第一格有字，略過。代碼寫法同起單建檔（`AAPL UW`、`7203 JT`），只去頭尾空白。每一列有自己的日期；日股才有今日價格日期與今日開盤價，港股沒有。檔內沒有指數。
- **取哪一份、哪一欄**（使用者 2026-12-11 定案；不用「今天」或「最新一份」：晚幾天才核對時，最新那份的昨日收盤已經不是 Strike date 的收盤）：

| 用途 | 取哪一份 | 取哪一欄 | 那一列要符合 |
| --- | --- | --- | --- |
| 收盤價、開盤價進場 | 從 Strike date 的下一天往後找第一份存在的檔（通常是隔一個營業日） | 昨日收盤價（開盤價進場取昨日開盤價） | 昨日價格日期＝Strike date |
| 明日開盤價 | 檔名＝Strike date 的那一份 | 今日開盤價 | 今日價格日期＝Strike date |
| 風險等級的波動率 | 檔名＝交易日的那一份（同資料庫的正式算法：交易日早上取價那份） | 200日波動率 | — |

- **不能用時**（那一檔不核對、寫出原因、同批其他照常）：找不到該用的檔（寫「找不到 YYYYMMDD.xlsx」與資料夾；資料夾打不開時寫可能是公槽沒連上）、那一列的日期不符（例：日期停在 2022 年的 ETF）、沒有這個代碼、同一個代碼好幾列而且那一欄（或它的日期）不同、價格空白或不是數字、表頭缺欄、打不開。原因點名 UL_n、代碼與哪一份檔。VWAP 的商品不讀價格檔。
- **紀錄**：用到的每一份價格檔記檔名與 sha256（讀取前取），寫進核對紀錄；讀取前後 sha256 不同時那一份算讀不了。

### 算出核對條件（#614）

`sp_workflow.backup_source` 從備援檔與價格檔在記憶體裡算出核對條件，交給現有的核對（`fcn-batch --backup <備援檔.xlsx> --price-folder <價格檔資料夾> <PDF…>`，視窗版是備援核對視窗 `spw-backup` 的「2 核對」，#615）；不連資料庫、不寫回資料庫。規則與公式都呼叫現有的：商品條件照起單資料匯入的規則（`product_terms.import_columns`），核對條件用 `check_terms.calculate`，風險等級用 `risk_level.assess`，排列用 `check_source.condition_row` 與 `Table.of`；同一組資料放進資料庫與備援檔加價格檔，排出的列逐欄相同（含風險等級）。

- **股價**：照上面「價格檔」的取價規則。每一列的日期都核對過，所以價格當成「Strike date 的下一天」那份股價檔交給 `calculate`：假日表檢查照舊（Strike date 要是該市場的交易日），中間的營業日不用再推。交易日隔天日本休市時，明日開盤價的商品等 Strike date 那份價格檔一出來就能核對，不用重貼。VWAP 留空由 TS 回填。
- **風險等級**：波動率取交易日那一份價格檔（同資料庫，#682 起 ADR 0035「備援比正式晚一天」的已知差異消失），評等取評等分頁，ETF 清單只看設定檔（備用清單加補充 ETF）。待算時 RR 轉人工覆核，原因（例：評等分頁沒有這家發行機構、找不到交易日那一份價格檔）寫在核對頁的狀態列與 `fcn-batch` 的輸出（#615）。
- **不核對的那一份**（需人工覆核、不能人工放行，同批其他照常）：起單建檔沒有這檔或有問題（缺必填欄、同一檔好幾列…）、交易明細沒有這檔（或都已取消、交易列有問題）、價格檔取不到價格（見上面）、算出的核對條件不是「完成」（交叉比對有差異、假日表…）。交叉比對的差異不能放行。
- **輸出**：核對結果檔與回報包檔名開頭 `參考條件表_備援`，核對紀錄的來源記 `{"source": "備援檔", "file", "path", "sha256", "price_files": [{"file", "sha256"}, …]}`（都是讀取前取的 sha256）；來源快照直接記這些 sha256，讀取之後備援檔或用到的價格檔有任何改變，核對、存檔與回報包前都會擋下、要求重新載入預覽。載入之後才出現的價格檔（沒用到）不影響。

### 已定案（使用者 2026-12-01、2026-12-11）

- 信箱、評等兩頁由程式寫進範本、隱藏，欄位照維護畫面（上表）；仍是必要分頁。
- 正式分頁名稱用範本上的名稱：交易明細、起單建檔、信箱、評等。
- 備援檔一個交易日一份：交易明細是哪一天，就做哪一天（#614）。程式不看交易明細的日期。
- 股價改讀價格檔（#682，2026-12-11）：拿掉 BBG_DATA、日股開盤(需要再貼) 兩頁，不留備案；作業人員只選價格檔資料夾，程式依每檔的 Strike date／交易日找對應日期的那一份。

## English

The backup check ([ADR 0035](adr/0035-database-free-backup-check.md), roadmap #611) takes one Excel workbook per trade date (the backup workbook): whatever day the trade rows are, that is the day being done (decided by the user on 2026-12-01, #614). `sp_workflow.backup_book.read_backup` (#613) reads it without touching the database. The blank template is generated by code (`backup_book.write_template`): the four sheets under their official names, headers only, no data, with the 信箱 and 評等 sheets hidden; the repository holds no filled template or sample.

Prices are not in the backup workbook (#682, decided by the user on 2026-12-11): they come from the daily price files updated every morning in the price folder; see "Price files" below. The former BBG_DATA and 日股開盤(需要再貼) sheets are gone, with no fallback.

### Sheets

| Sheet | Filled by | Layout | Read into |
| --- | --- | --- | --- |
| 交易明細 | operator pastes that trade date's | same as the daily update's 交易明細: column names in row 1, new layout (FC1, FC2, 新加坡) or the legacy layout | the daily import's `DailyFile` (trade rows only, no prices) |
| 起單建檔 | operator pastes that trade date's | same as the daily order sheet: header within the first 5 rows (currently row 2 from column B), column names case-insensitive and in any position | raw cells as from `order_terms.read_sheet`; `BackupBook.order_rows` parses them into `OrderRow` |
| 信箱 (hidden) | maintained by hand | row 1 headers: 名字、信箱、單位、固定副本、別名; one person per row | `mailbox.Mailbox` |
| 評等 (hidden) | maintained by hand | row 1 headers: 上手、角色、名稱、標準普爾、穆迪、惠譽、生效日; one row per entity and effective date | `credit_ratings.RatingRows` |

The official sheet names are those in the first column above, as printed on the template (decided by the user on 2026-12-01). Names are matched ignoring surrounding spaces, full-/half-width forms, and case. If one sheet appears under two names the reader cannot tell which to use and rejects the workbook. Other sheets are ignored: a pre-#682 workbook with the extra BBG_DATA and 日股開盤(需要再貼) sheets still reads, and those two sheets are not read.

信箱 and 評等 are hand-kept copies and are hidden in the template (Excel's Unhide opens them for editing); the reader reads them whether hidden or not.

### Per-sheet rules

- **交易明細, 起單建檔**: the same readers as the daily import and the order sheet use for standalone files, rules unchanged (`daily_import.read_daily_sheets`, `order_terms.sheet_rows`).
- **信箱**: 名字 and 信箱 are required; the address format matches the database check (like `name@example.com`); a blank 單位 is stored as none; 固定副本 is 「是」 (also Y, V, TRUE, 1), blank or 「否」 means no. Aliases are separated by 「、」, 「,」, 「;」, or line breaks. Names and aliases must be unique ignoring case.
- **評等**: the issuer code is uppercase letters, the role is 發行機構 or 保證機構, and the name is required (as in the ratings window). Ratings are normalized (`a－` → `A-`) and malformed ones are rejected; `-`, `—`, or blank means no rating from that agency, and at least one of the three is required. A blank 生效日 or 「最初」 is the first batch (no start date); `-` is not blank and is reported as a problem. One row per entity and effective date; when an entity's rows disagree on the name, the first row wins.

### Errors

- **Whole workbook rejected** (`BackupBookError`, an `OperatorError` whose message names the sheet): cannot open; missing sheets (all listed at once); one sheet under two names; wrong headers on any sheet; any case where the daily import rejects 交易明細; an order sheet without a header or with missing columns.
- **Single rows** (other rows still read): 交易明細 problems are kept in `DailyFile` as in the daily import (blocked, cancelled); unreadable order-sheet cells go into that product's `OrderRow.notes`; problems on 信箱 and 評等 go into `BackupBook.problems` (sheet, row number, detail), and that row (or alias) is skipped.

### Price files (#682)

`sp_workflow.price_files` reads them without touching the database. The regular daily import (database, `BBG_Data`) does not use it and is unchanged.

- **Folder**: the price folder on the shared drive updated every morning, one file per day named `YYYYMMDD.xlsx`. Operators **choose only the folder, never a file** (「價格檔資料夾」 at the top of the backup window, remembered in each person's local settings as in #633; on the command line `fcn-batch --backup … --price-folder <folder>`). The program carries no default path. Names other than an eight-digit date plus `.xlsx` (such as Excel's `~$…` lock files) are ignored.
- **Format**: the first worksheet (currently 「工作表1」), row 1 headers: BBG Code、公司名稱_中文、公司名稱_英文、主要交易所、類型、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率、市值(USD/百萬). Columns are found by name in any position; BBG Code, 昨日價格日期, 昨日收盤價, 昨日開盤價, 今日價格日期, 今日開盤價, and 200日波動率 are read, and a file missing any of them is unusable. Section title rows in between (`US_Index_Component`, `JP_HK_Index_Component`, `US_LISTED_ADR`, `US_LISTED_ETF`, `JP&HK_LISTED_ETF`) have text only in the first cell and are skipped. Codes are written as in the order sheet (`AAPL UW`, `7203 JT`) and only trimmed. Each row carries its own dates; only Japanese stocks have 今日價格日期 and 今日開盤價, Hong Kong stocks do not. The files hold no indices.
- **Which file and column** (decided by the user on 2026-12-11; never "today" or "the latest file": when checking days later, the latest file's previous close is no longer the Strike date's close):

| Use | Which file | Which column | The row must have |
| --- | --- | --- | --- |
| Initial price at the close or open | the first existing file after the Strike date (usually the next business day) | 昨日收盤價 (昨日開盤價 for the open) | 昨日價格日期 = Strike date |
| 明日開盤價 | the file named after the Strike date | 今日開盤價 | 今日價格日期 = Strike date |
| Risk-level volatility | the file named after the trade date (as the database's regular rule: the file pulled on the trade date's morning) | 200日波動率 | — |

- **When unusable** (that product is not checked and gets a reason; the rest of the batch goes on): the needed file is missing (the reason says 「找不到 YYYYMMDD.xlsx」 and the folder; an unreachable folder says the shared drive may be disconnected), the row's date does not match (for example an ETF whose dates stopped in 2022), the code is missing, one code has several rows that differ in that column (or its date), the price is blank or not a number, a header is missing, or the file cannot be opened. Reasons name UL_n, the code, and the file. VWAP products read no price file.
- **Record**: every price file used is recorded with its name and sha256 (taken before reading) in the check record; a file whose sha256 differs before and after reading counts as unreadable.

### Calculating check terms (#614)

`sp_workflow.backup_source` calculates check terms from the backup workbook and the price files in memory and hands them to the existing checker (`fcn-batch --backup <backup.xlsx> --price-folder <price folder> <PDFs…>`, or 「2 核對」 in the `spw-backup` backup check window, #615), without connecting to or writing back to the database. Every rule and formula is the existing one: product terms follow the order-data import rules (`product_terms.import_columns`), check terms use `check_terms.calculate`, the risk level uses `risk_level.assess`, and rows are laid out by `check_source.condition_row` and `Table.of`; the same data in the database and in a backup workbook plus price files gives identical rows, column by column (risk level included).

- **Prices**: by the price-file rules above. Every row's date has been checked, so the prices go to `calculate` as the price file of the day after the Strike date: the holiday-calendar checks stay (the Strike date must be a trading day of the market), and no business days in between need to be inferred. When Japan is closed the day after the trade date, a 明日開盤價 product can be checked as soon as the Strike date's price file exists, with nothing to re-paste. VWAP prices stay blank for the term sheet to fill.
- **Risk level**: volatility comes from the trade date's price file (as in the database; since #682 ADR 0035's known "backup one day later" gap is gone), ratings from the 評等 sheet, and the ETF list from the configuration only (the fallback list plus supplementary ETFs). When it is pending, RR goes to manual review and the reason (for example, the issuer is missing from the 評等 sheet, or the trade date's price file cannot be found) is shown in the check tab's status line and in `fcn-batch`'s output (#615).
- **Products not checked** (manual review, no manual release, the rest of the batch goes on): missing from the order sheet or with problems there (blank required fields, a TDCC on several rows…), missing from 交易明細 (or all cancelled, or with bad trade rows), no usable price from the price files (see above), or calculated check terms that are not 「完成」 (cross-check differences, the holiday calendar…). Cross-check differences cannot be released.
- **Output**: result workbook and report bundle names start with `參考條件表_備援`; the check record stores the source as `{"source": "備援檔", "file", "path", "sha256", "price_files": [{"file", "sha256"}, …]}` (all sha256 taken before reading); the source snapshot keeps those sha256, so any change to the workbook or a price file used after reading stops checking, saving, and the report bundle until the preview is reloaded. A price file that appears after loading (and was not used) does not matter.

### Decided (by the user on 2026-12-01 and 2026-12-11)

- The 信箱 and 評等 sheets are written into the template by code and hidden, with the maintenance windows' columns (table above); they remain required.
- The official sheet names are the template's: 交易明細, 起單建檔, 信箱, 評等.
- One backup workbook per trade date: whatever day the trade rows are, that is the day being done (#614). The program does not read the trade-row dates.
- Prices come from the price files (#682, 2026-12-11): the BBG_DATA and 日股開盤(需要再貼) sheets are removed with no fallback; operators choose only the price folder, and the program finds the file for each product's Strike date or trade date.

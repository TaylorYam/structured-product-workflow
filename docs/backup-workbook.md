# 備援檔格式／Backup Workbook Format

> 本文件中英並列：上半為繁體中文，下半為英文，兩者內容相同。修改時兩區必須同步更新；若內容不一致，以英文版為準。
>
> This document is bilingual: Traditional Chinese first, English below, with the same content. Update both sections together; if they differ, the English version prevails.

[繁體中文](#繁體中文) | [English](#english)

## 繁體中文

備援核對（[ADR 0035](adr/0035-database-free-backup-check.md)、路線圖 #611）的輸入有三樣，都不連資料庫：

| 輸入 | 是什麼 | 誰、什麼時候 |
| --- | --- | --- |
| 備援檔 | 只有信箱、評等兩頁的 Excel（#683 起） | 維護者維護的固定檔，不用每天動 |
| 交易明細、起單建檔 | 在備援視窗「1 準備」的兩個表格貼上（#683、#704），開始準備時存進那一批的批次資料夾 | 作業人員每批貼那個交易日的 |
| 價格檔 | 公槽上每天早上更新的每日價格檔（#682） | 作業人員只選一次資料夾 |

備援檔的讀取在 `sp_workflow.backup_book.read_backup`（#613），貼上內容的讀取在 `sp_workflow.backup_paste`（#683），存進批次資料夾的兩份、缺檔的訊息與轉成起單、交易明細紀錄在 `sp_workflow.backup_batch`（#718），價格檔在 `sp_workflow.price_files`（#682）。空白範本由程式產生（`backup_book.write_template`）：信箱、評等兩頁用正式名稱、只有表頭、沒有任何資料；repo 不放填好的範本或樣本。

交易明細是哪一天，就做哪一天（使用者 2026-12-01 定案，#614）。#683（使用者 2026-12-11 定案）以前交易明細、起單建檔是備援檔裡的兩頁，作業人員每個交易日複製一份備援檔來貼；#682 以前股價也在備援檔（BBG_DATA、日股開盤(需要再貼) 兩頁）。

### 備援檔的分頁

| 分頁 | 誰填 | 版面 | 讀成 |
| --- | --- | --- | --- |
| 信箱 | 人維護 | 第 1 列表頭：名字、信箱、單位、固定副本、別名；一人一列 | `mailbox.Mailbox` |
| 評等 | 人維護 | 第 1 列表頭：上手、角色、名稱、標準普爾、穆迪、惠譽、生效日；一個機構一個生效日一列 | `credit_ratings.RatingRows` |

正式分頁名稱是上表第一欄、範本上的名稱（使用者 2026-12-01 定案）。比對時不管前後空白、全半形與大小寫。同一個分頁出現兩種寫法時不知道讀哪一個，整份不讀。其他分頁不讀：以前的備援檔多交易明細、起單建檔（#683 以前）或 BBG_DATA、日股開盤(需要再貼)（#682 以前）幾頁時照樣讀，那幾頁不讀（內容是什麼都不影響）。

信箱、評等是人維護的副本。#683 以前的範本把這兩頁隱藏；現在範本只有這兩頁，Excel 至少要有一頁看得到，所以兩頁都不隱藏。讀取時隱藏或不隱藏都照讀。

- **信箱**：名字、信箱必填；信箱格式同資料庫的檢查（要像 `name@example.com`）；單位空白存成沒有；固定副本填「是」（也收 Y、V、TRUE、1），空白或「否」是不是。別名用「、」「,」「;」或換行分開。名字、別名不分大小寫不能重複。
- **評等**：上手代碼是大寫英文字母、角色是「發行機構」或「保證機構」、名稱必填（同評等維護畫面）。評等寫法統一（`a－` → `A-`），格式不對的不收；`-`、`—` 或空白是沒有那家評等，三家至少要有一家。生效日空白或「最初」是第一批評等（不設起始日）；「-」不算空白，記成問題。同一個機構同一個生效日只能一列；同一個機構好幾列的名稱以第一列為準。
- **整份不讀**（`BackupBookError`，是 `OperatorError`，訊息點名分頁）：打不開；缺分頁（一次列出全部）；同一個分頁兩種寫法；任何一頁的表頭不對。
- **個別列**（其他列照讀）：信箱、評等的問題記在 `BackupBook.problems`（分頁、列號、說明），那一列（或那個別名）不讀。

### 貼上的交易明細與起單建檔（#683、#704）

- **怎麼貼**（#704，使用者 2026-12-14 定案）：「1 準備」由上到下是「交易明細」「起單建檔」兩個表格（`backup_app.PasteGrid`），表頭由程式固定（`backup_paste.TRADE_LAYOUT`、`ORDER_LAYOUT`）。在交易清單、起單建檔的 Excel 只選要核對的資料列（從第一欄到最後一欄，不用選表頭），複製，貼在對應的表格（Ctrl+V、右鍵或表格下面的「貼上」）；貼上的列接在最後面。
  - 交易明細：新版面 17 欄，`daily_import.TRADE_HEADERS` 的順序（編號、交易日期、Product、TDCC、幣別、金額、FC1、FC2、分公司、新加坡、UF、期初價格、備註、募集、TS/IIS 核對、核對TS/IIS人員、起單人員）；舊版面不收。
  - 起單建檔：現行起單建檔的 28 欄（`backup_paste.ORDER_COLUMNS`：No.、TDCC、Product、Currency、Guaranteed Periods (m)、BBG Code 1～5、Strike (%)、KO Type、KO Barrier (%)、Coupon p.a. (%)、UF (%)、Tenor (m)、Barrier Type、KI Barrier (%)、Observation Frequency (m)、OTC、Funding Spread (bps)、Effective Date Offset(Calendar Days)、Trade date、Issue date、Final valuation date、Maturity date、期初價格、起單FC；本機真實樣本 2026-10 起都是這 28 欄）；No.、Observation Frequency 到 Effective Date Offset 四欄、起單FC 照貼但不讀。Observation Frequency (m)、OTC、Funding Spread (bps) 在起單建檔上是隱藏欄：一般 Ctrl+C 會一起複製；只複製看得到的格子時剪貼簿少這三欄（每列不超過 25 欄），貼上時在那三欄的位置補空白（使用者 2026-12-14 貼在 Issue 的表頭就是這 25 欄）。
  - 空白列略過；TDCC 那一格是「TDCC」的列（不小心連表頭一起複製；比對時不管空白、換行與大小寫）拿掉；點列號選整列時前面多出的空白欄（表格從 B 欄開始）拿掉（TDCC 往右幾格才對得上、每列前面那幾格都空白時）。欄數比表頭多、TDCC 欄沒有任何一格像 TDCC（貼錯表格、沒從第一欄開始複製），或日期欄（交易明細的交易日期；起單建檔的 Trade date、Issue date、Final valuation date、Maturity date）有不是日期的值、交易明細的 UF 有不是數字的值（空白、`-` 可以；欄位沒對齊，或貼的是舊版面：舊版面 TDCC、交易日期同位置，UF 那一格是期初價格的文字）時跳出訊息、什麼都不貼（`backup_paste.pasted_rows`）。欄數少的補空白。
  - 表格只能貼上、刪除選的列（Delete 鍵或按鈕）、清空，不能逐格修改：要改在 Excel 改好再貼。最左邊的「列」是存下來那份的列號（表頭是第 1 列），和核對、錯誤訊息寫的列號一樣。
- **讀到的是格子存的值**：Excel 複製時剪貼簿裡有兩種內容：畫面顯示的文字，與格子實際存的值（Excel 的「XML Spreadsheet」格式）。貼上時優先讀後者，轉成 tab 分隔的文字：數字取 Excel 的 15 位有效數字（#704：多出來的位數是二進位誤差，例：0.37% 存成 `0.0037000000000000002`，取成 `0.0037`），不四捨五入成畫面顯示的位數（例：`97.1234`）；日期寫成 `2026/12/10`；百分比格式的 UF 寫成存的小數（`0.0159`）；會被看成數字或日期的文字格子前面加 `'`（同 Excel）。表格上交易明細的 UF 照 Excel 顯示成百分比（`0.37%`、`1.59%`），存的值不變（`backup_paste.shown`）。
- **限制**：剪貼簿沒有 Excel 的完整值時（例如從記事本或別的程式複製），只能貼畫面顯示的文字，表格上方用紅字提示（清空前一直顯示）「這次貼上的是畫面顯示的文字，小數位可能被四捨五入」。這時顯示的位數比格子少的值讀到的是四捨五入後的值（例：格子 97.1234 顯示 97.12，讀到 97.12）；請從 Excel 直接複製再貼一次（督導 2026-12-12 定案）。
- **文字換回格子的值**（`backup_paste.excel_value`，兩種貼法都用；讀出來和直接讀 Excel 格子一樣，#571 的教訓）：`2026/12/10`、`2026-12-10`（可帶時間）是日期；`3,000,000`、`97.1234`、會計格式的 `(1,000.00)`、前後的空白都照數字讀（整數、有小數的分開，同 openpyxl 讀格子）；`85%`、`1.59%` 是 0.85、0.0159；空白格是沒有值；`'` 開頭的是後面那段文字。只有數字、開頭是 0 或 12 位以上的（TDCC 這類代號）照字留著。其他字照原樣交給讀取端。
- **讀取規則一字不改**：存檔時第 1 列補上表頭（`backup_paste.layout_text`），交易明細用 `daily_import.read_daily_sheets`（取消列、擋下的列、FC1／FC2 同每日匯入），起單建檔用 `order_terms.sheet_rows` 與 `orders_from`（同起單資料）。列號是存下來那份的第幾列（表頭是第 1 列）。同一天的資料用貼上與用舊備援檔（兩頁貼在檔裡）算出的核對條件逐欄相同（測試 `tests/checker/test_backup_source.py`）。
- **準備：交叉比對出 TDCC**（#704，`backup_paste.prepare_list`）：不另外貼 TDCC。交易明細上支援的商品、有沒取消的列的 TDCC（取消看交易明細的「備註」是不是 Cancel；重複只留一個，依交易明細的順序），起單建檔也有這檔的才準備。交易明細的列都已取消、起單建檔沒有這檔、不支援的商品不準備，列在準備頁的結果表（跳過）並寫原因；準備清單只有準備的那幾檔。起單建檔多出來的列（其他交易日的）不管。一檔都不能準備時跳出訊息，不開批次資料夾。
- **整份不能用**（`PasteError`，不準備、什麼都不存，訊息寫出是哪一份、怎麼改；兩份都有問題時一次列出）：還沒貼（空白）、表頭不對或少欄（同每日匯入、起單資料整份不收的情況）。讀存下來的檔（`fcn-batch --backup` 指定的）時另外擋只有表頭、少了表頭（第一列看起來是資料）、貼錯（交易明細的檔給成起單建檔或反過來）。個別列的問題同每日匯入、起單資料：交易列擋下、取消記在 `DailyFile`；起單建檔的格子讀不懂記在那一檔的 `OrderRow.notes`。
- **存在哪裡**：按「開始準備」時，兩個表格的內容補上表頭（UTF-8 文字）存成新批次資料夾裡的 `交易明細_貼上.txt`、`起單建檔_貼上.txt`（`backup_batch.prepare_pasted`）。核對讀說明書 PDF 那個批次資料夾裡的這兩份：PDF 要是「1 準備」準備好的批次資料夾裡的（有準備清單），那個資料夾沒有這兩份時不載入。核對、寄信草稿、回填通用與 `fcn-batch --backup` 都讀這兩份檔，不讀畫面上的表格。
- **改了以後**：準備完之後再改表格不影響這一批（使用者 2026-12-14 定案）：要用新的內容就從頭重新準備。批次資料夾裡的兩份檔被改了，核對、存檔前擋下、要求重新載入預覽（同備援檔、價格檔）。關掉視窗再開不會帶回表格的內容；以前的批次資料夾裡存著那天的兩份，重新核對時直接選那裡的 PDF。

### 價格檔（#682）

讀取在 `sp_workflow.price_files`：只讀檔、不連資料庫。平常的每日匯入（資料庫、`BBG_Data`）不用它，也沒有改。

- **資料夾**：公槽上每天早上更新的價格檔資料夾，一天一份、檔名 `YYYYMMDD.xlsx`。作業人員**只選資料夾、不選檔**（備援視窗最上方的「價格檔資料夾」，選了記在每個人本機的設定，同 #633；指令版 `fcn-batch --backup … --price-folder <資料夾>`）。還沒選過時帶入公槽上的預設資料夾 `G:\Bond Data\PM事項\0.常用工具\SN-Price`（#706）。檔名不是八位數日期加 `.xlsx` 的（例如 Excel 開著時的 `~$…`）不看。
- **格式**：第一張工作表（目前叫「工作表1」），第 1 列表頭：BBG Code、公司名稱_中文、公司名稱_英文、主要交易所、類型、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率、市值(USD/百萬)。依欄名找欄、位置不拘；讀 BBG Code、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率，缺任何一欄時那一份不能用。中間的區段標題列（`US_Index_Component`、`JP_HK_Index_Component`、`US_LISTED_ADR`、`US_LISTED_ETF`、`JP&HK_LISTED_ETF`）只有第一格有字，略過。代碼寫法同起單建檔（`AAPL UW`、`7203 JT`），只去頭尾空白。每一列有自己的日期；日股才有今日價格日期與今日開盤價，港股沒有。檔內沒有指數。
- **取哪一份、哪一欄**（使用者 2026-12-11 定案；不用「今天」或「最新一份」：晚幾天才核對時，最新那份的昨日收盤已經不是 Strike date 的收盤）：

| 用途 | 取哪一份 | 取哪一欄 | 那一列要符合 |
| --- | --- | --- | --- |
| 收盤價、開盤價進場 | 從 Strike date 的下一天往後找第一份存在的檔（通常是隔一個營業日） | 昨日收盤價（開盤價進場取昨日開盤價） | 昨日價格日期＝Strike date |
| 明日開盤價 | 檔名＝Strike date 的那一份 | 今日開盤價 | 今日價格日期＝Strike date |
| 風險等級的波動率 | 和進場價同一份：交易日之後第一份存在的檔（#708，使用者 2026-12-14 定案；裡面是交易日的收盤價與波動率） | 200日波動率 | — |

- **不能用時**（那一檔不核對、寫出原因、同批其他照常）：找不到該用的檔（寫「找不到 YYYYMMDD.xlsx」與資料夾；資料夾打不開時寫可能是公槽沒連上）、那一列的日期不符（例：日期停在 2022 年的 ETF）、沒有這個代碼、同一個代碼好幾列而且那一欄（或它的日期）不同、價格空白或不是數字、表頭缺欄、打不開。原因點名 UL_n、代碼與哪一份檔。VWAP 的商品不讀價格檔。
- **紀錄**：用到的每一份價格檔記檔名與 sha256（讀取前取），寫進核對紀錄；讀取前後 sha256 不同時那一份算讀不了。

### 算出核對條件（#614）

`sp_workflow.backup_source` 從備援檔（評等）、貼上存下來的交易明細與起單建檔、價格檔在記憶體裡算出核對條件，交給現有的核對（`fcn-batch --backup <備援檔.xlsx> --trades <交易明細_貼上.txt> --orders <起單建檔_貼上.txt> --price-folder <價格檔資料夾> <PDF…>`，視窗版是備援核對視窗 `spw-backup` 的「2 核對」，#615）；不連資料庫、不寫回資料庫。規則與公式都呼叫現有的：商品條件照起單資料匯入的規則（`product_terms.import_columns`），核對條件用 `check_terms.calculate`，風險等級用 `risk_level.assess`，排列用 `check_source.condition_row` 與 `Table.of`；同一組資料放進資料庫與備援檔加貼上內容加價格檔，排出的列逐欄相同（含風險等級）。

- **股價**：照上面「價格檔」的取價規則。價格檔資料夾是 `calculate` 的價格來源（`backup_source.FileEntryPrices`，#722）：每一列的日期都核對過是 Strike date，所以假日表只確認 Strike date 是該市場的交易日，中間的營業日不用再推。交易日隔天日本休市時，明日開盤價的商品等 Strike date 那份價格檔一出來就能核對，不用重貼。VWAP 留空由 TS 回填。
- **風險等級**：波動率和進場價用同一份價格檔，取交易日之後第一份（#708；收盤價、開盤價進場時就是取進場價那一份，明日開盤價就是 Strike date 那一份）。資料庫的正式算法取交易日那一份，兩邊差一天，落在級距邊界時等級可能不同，以使用者回來重跑的結果為準。評等取評等分頁，ETF 清單只看設定檔（備用清單加補充 ETF）。待算時 RR 轉人工覆核，原因（例：評等分頁沒有這家發行機構、交易日之後還沒有價格檔）寫在核對頁的狀態列與 `fcn-batch` 的輸出（#615）。
- **不核對的那一份**（需人工覆核、不能人工放行，同批其他照常）：貼上的起單建檔沒有這檔或有問題（缺必填欄、同一檔好幾列…）、貼上的交易明細沒有這檔（或都已取消、交易列有問題）、價格檔取不到價格（見上面）、算出的核對條件不是「完成」（交叉比對有差異、假日表…）。交叉比對的差異不能放行。原因寫「貼上的「起單建檔」…」「貼上的「交易明細」…」。
- **輸出**：核對結果檔與回報包檔名開頭 `參考條件表_備援`，核對紀錄的來源記 `{"source": "備援檔", "file", "path", "sha256", "pasted_files": [{"file", "sha256"}, …], "price_files": [{"file", "sha256"}, …]}`（`pasted_files` 是交易明細、起單建檔那兩份；都是讀取時取的 sha256）；來源快照直接記這些 sha256，讀取之後備援檔、兩份貼上檔或用到的價格檔有任何改變，核對、存檔與回報包前都會擋下、要求重新載入預覽。載入之後才出現的價格檔（沒用到）不影響。

### 已定案（使用者 2026-12-01、2026-12-11，督導 2026-12-12）

- 信箱、評等兩頁由程式寫進範本，欄位照維護畫面（上表）；仍是必要分頁。正式分頁名稱用範本上的名稱：信箱、評等。
- 交易明細是哪一天，就做哪一天（#614）。程式不看交易明細的日期。
- 股價改讀價格檔（#682，2026-12-11）：拿掉 BBG_DATA、日股開盤(需要再貼) 兩頁，不留備案；作業人員只選價格檔資料夾，程式依每檔的 Strike date／交易日找對應日期的那一份。
- 交易明細、起單建檔改在備援視窗貼上（#683，2026-12-11）：備援檔只剩信箱、評等，變成不用每天動的固定檔；貼上的內容載入預覽時原樣存進批次資料夾。貼上時優先讀剪貼簿裡格子存的值，沒有時讀畫面顯示的文字並提示可能四捨五入（督導 2026-12-12）。
- 貼上區改成固定表頭的表格、搬到「1 準備」（#704，使用者 2026-12-14）：只貼資料列；TDCC 由交易明細和起單建檔交叉比對；開始準備時存進批次資料夾；剪貼簿的數字取 15 位有效數字、UF 顯示成百分比。

## English

The backup check ([ADR 0035](adr/0035-database-free-backup-check.md), roadmap #611) has three inputs, none of them a database:

| Input | What it is | Who and when |
| --- | --- | --- |
| Backup workbook | an Excel workbook with only the 信箱 and 評等 sheets (since #683) | a fixed file kept by the maintainer, not touched daily |
| 交易明細 and 起單建檔 | pasted into the two tables on 「1 準備」 in the backup window (#683, #704) and saved into the batch folder when preparing | the operator pastes that trade date's for each batch |
| Price files | the daily price files updated every morning on the shared drive (#682) | the operator chooses the folder once |

`sp_workflow.backup_book.read_backup` (#613) reads the workbook, `sp_workflow.backup_paste` (#683) reads the pasted content, `sp_workflow.backup_batch` (#718) owns the two files saved in the batch folder, the message when one is missing, and the conversion into order and trade records, and `sp_workflow.price_files` (#682) reads the price files. The blank template is generated by code (`backup_book.write_template`): the 信箱 and 評等 sheets under their official names, headers only, no data; the repository holds no filled template or sample.

Whatever day the trade rows are, that is the day being done (decided by the user on 2026-12-01, #614). Before #683 (decided by the user on 2026-12-11), 交易明細 and 起單建檔 were two sheets in the backup workbook and operators copied the workbook for every trade date to paste them; before #682 the prices were in it too (the BBG_DATA and 日股開盤(需要再貼) sheets).

### Backup workbook sheets

| Sheet | Filled by | Layout | Read into |
| --- | --- | --- | --- |
| 信箱 | maintained by hand | row 1 headers: 名字、信箱、單位、固定副本、別名; one person per row | `mailbox.Mailbox` |
| 評等 | maintained by hand | row 1 headers: 上手、角色、名稱、標準普爾、穆迪、惠譽、生效日; one row per entity and effective date | `credit_ratings.RatingRows` |

The official sheet names are those in the first column above, as printed on the template (decided by the user on 2026-12-01). Names are matched ignoring surrounding spaces, full-/half-width forms, and case. If one sheet appears under two names the reader cannot tell which to use and rejects the workbook. Other sheets are ignored: an older workbook with the extra 交易明細 and 起單建檔 sheets (before #683) or BBG_DATA and 日股開盤(需要再貼) sheets (before #682) still reads, and those sheets are not read (whatever they hold).

信箱 and 評等 are hand-kept copies. Before #683 the template hid them; the template now has only these two sheets and Excel needs at least one visible sheet, so neither is hidden. The reader reads them whether hidden or not.

- **信箱**: 名字 and 信箱 are required; the address format matches the database check (like `name@example.com`); a blank 單位 is stored as none; 固定副本 is 「是」 (also Y, V, TRUE, 1), blank or 「否」 means no. Aliases are separated by 「、」, 「,」, 「;」, or line breaks. Names and aliases must be unique ignoring case.
- **評等**: the issuer code is uppercase letters, the role is 發行機構 or 保證機構, and the name is required (as in the ratings window). Ratings are normalized (`a－` → `A-`) and malformed ones are rejected; `-`, `—`, or blank means no rating from that agency, and at least one of the three is required. A blank 生效日 or 「最初」 is the first batch (no start date); `-` is not blank and is reported as a problem. One row per entity and effective date; when an entity's rows disagree on the name, the first row wins.
- **Whole workbook rejected** (`BackupBookError`, an `OperatorError` whose message names the sheet): cannot open; missing sheets (all listed at once); one sheet under two names; wrong headers on any sheet.
- **Single rows** (other rows still read): problems on 信箱 and 評等 go into `BackupBook.problems` (sheet, row number, detail), and that row (or alias) is skipped.

### Pasted 交易明細 and 起單建檔 (#683, #704)

- **How to paste** (#704, decided by the user on 2026-12-14): 「1 準備」 has two tables (`backup_app.PasteGrid`), 「交易明細」 above 「起單建檔」, whose headers the program fixes (`backup_paste.TRADE_LAYOUT`, `ORDER_LAYOUT`). In the trade list and order sheet workbooks select only the data rows to check (from the first column to the last, no header), copy, and paste into the matching table (Ctrl+V, right-click, or 「貼上」 below the table); pasted rows are appended.
  - 交易明細: the new layout's 17 columns in `daily_import.TRADE_HEADERS` order (編號, 交易日期, Product, TDCC, 幣別, 金額, FC1, FC2, 分公司, 新加坡, UF, 期初價格, 備註, 募集, TS/IIS 核對, 核對TS/IIS人員, 起單人員); the legacy layout is not accepted.
  - 起單建檔: the current order sheet's 28 columns (`backup_paste.ORDER_COLUMNS`: No., TDCC, Product, Currency, Guaranteed Periods (m), BBG Code 1–5, Strike (%), KO Type, KO Barrier (%), Coupon p.a. (%), UF (%), Tenor (m), Barrier Type, KI Barrier (%), Observation Frequency (m), OTC, Funding Spread (bps), Effective Date Offset(Calendar Days), Trade date, Issue date, Final valuation date, Maturity date, 期初價格, 起單FC; every local real sample since 2026-10 has these 28); No., the four columns from Observation Frequency to Effective Date Offset, and 起單FC are pasted but not read. Observation Frequency (m), OTC, and Funding Spread (bps) are hidden columns in the order sheet: a normal Ctrl+C copies them too; copying only the visible cells leaves them off the clipboard (no row longer than 25 columns), and pasting puts blanks in their place (the header the user pasted into the Issue on 2026-12-14 is those 25).
  - Blank rows are skipped; a row whose TDCC cell is 「TDCC」 (a header copied by mistake; compared ignoring spaces, line breaks, and case) is dropped; the blank leading column brought along by selecting whole rows (the sheets start at column B) is dropped (when the TDCC lines up a few cells to the right and every row's leading cells are blank). More columns than the header, a TDCC column with nothing that looks like a TDCC (the wrong table, or not copied from the first column), a value that is not a date in a date column (the trade rows' 交易日期; the order sheet's Trade date, Issue date, Final valuation date, Maturity date), or a trade-row UF that is not a number (blank and `-` are fine; columns out of line, or the legacy layout: its TDCC and 交易日期 sit in the same places, but its UF cell holds the 期初價格 text) shows a message and pastes nothing (`backup_paste.pasted_rows`). Short rows are padded with blanks.
  - The tables only take pastes, deleting the selected rows (Delete key or button), and clearing; cells cannot be edited one by one: fix the content in Excel and paste again. The leftmost 「列」 is the row number in the saved file (the header is row 1), matching the row numbers in check and error messages.
- **What is read is the stored cell value**: when Excel copies, the clipboard carries both the displayed text and the values the cells actually hold (Excel's "XML Spreadsheet" format). Pasting prefers the latter and turns it into tab-separated text: numbers keep Excel's 15 significant digits (#704: further digits are binary noise, e.g. 0.37% stored as `0.0037000000000000002` becomes `0.0037`) and are not rounded to the displayed decimals (for example `97.1234`); dates are written `2026/12/10`; a percent-formatted UF is written as the stored fraction (`0.0159`); and a text cell that would read as a number or date gets a leading `'` (as in Excel). On the table the trade rows' UF is shown as a percentage, as in Excel (`0.37%`, `1.59%`); the stored value is unchanged (`backup_paste.shown`).
- **Limitation**: when the clipboard has no full Excel values (for example when copying from Notepad or another program), only the displayed text can be pasted, and a red note above the table (shown until it is cleared) says 「這次貼上的是畫面顯示的文字，小數位可能被四捨五入」 ("this paste is the displayed text; decimals may be rounded"). Values shown with fewer digits than the cell holds are then read rounded (a cell holding 97.1234 shown as 97.12 reads as 97.12); copy from Excel directly and paste again (decided by the supervisor on 2026-12-12).
- **Turning text back into cell values** (`backup_paste.excel_value`, used for both kinds of paste, so values read the same as reading the Excel cells directly, the #571 lesson): `2026/12/10` and `2026-12-10` (optionally with a time) are dates; `3,000,000`, `97.1234`, accounting-style `(1,000.00)`, and surrounding spaces read as numbers (integers and decimals kept apart, as openpyxl reads cells); `85%` and `1.59%` are 0.85 and 0.0159; a blank cell has no value; a leading `'` means the text after it. Digit-only text that starts with 0 or has 12 or more digits (codes such as a TDCC) stays text. Anything else goes to the readers as written.
- **Reading rules unchanged**: saving adds the header as row 1 (`backup_paste.layout_text`); 交易明細 uses `daily_import.read_daily_sheets` (cancelled rows, blocked rows, FC1/FC2 as in the daily import) and 起單建檔 uses `order_terms.sheet_rows` and `orders_from` (as in the order data). Row numbers count the lines of the saved file (the header is row 1). The same day's data pasted or in an old backup workbook (the two sheets in the file) gives identical check terms column by column (tested in `tests/checker/test_backup_source.py`).
- **Preparing: TDCCs from the cross-check** (#704, `backup_paste.prepare_list`): no separate TDCC list. A TDCC of a supported product with a trade row not cancelled (cancellation is the trade row's 備註 being Cancel; duplicates kept once, in trade-row order) is prepared when the order sheet also has it. A TDCC whose trade rows are all cancelled, one missing from the order sheet, and unsupported products are not prepared and are listed in the prepare tab's result table (skipped) with the reason; the preparation list holds only the prepared ones. Extra order-sheet rows (other trade dates) are ignored. When nothing can be prepared a message says so and no batch folder is made.
- **Whole paste rejected** (`PasteError`: nothing prepared or saved, the message names the table and the fix; problems in both are listed together): nothing pasted (blank) or wrong or missing columns (where the daily import or order data would reject the whole file). Reading saved files (given to `fcn-batch --backup`) also rejects headers only, a missing header (the first row looks like data), and the files swapped (a trade-row file given as the order sheet or the other way round). Single-row problems are as in the daily import and order data: blocked and cancelled trade rows are kept in `DailyFile`; unreadable order-sheet cells go into that product's `OrderRow.notes`.
- **Where it is saved**: on 「開始準備」 the two tables, with their headers added, are saved (UTF-8 text) as `交易明細_貼上.txt` and `起單建檔_貼上.txt` in the new batch folder (`backup_batch.prepare_pasted`). Checking reads these two files in the term-sheet PDFs' batch folder: the PDFs must be in a batch folder prepared by 「1 準備」 (it has the preparation list), and the preview does not load when that folder lacks the two files. Checking, mail drafts, the generic backfill, and `fcn-batch --backup` read these two files, never the tables on screen.
- **After changes**: editing the tables after preparing does not affect that batch (decided by the user on 2026-12-14): to use new content, prepare again from the start. If either saved file in the batch folder changes, checking and saving stop and ask for the preview to be reloaded (as for the workbook and price files). Reopening the window does not bring the tables back; an earlier batch folder keeps that day's two files, so recheck by choosing the PDFs there.

### Price files (#682)

`sp_workflow.price_files` reads them without touching the database. The regular daily import (database, `BBG_Data`) does not use it and is unchanged.

- **Folder**: the price folder on the shared drive updated every morning, one file per day named `YYYYMMDD.xlsx`. Operators **choose only the folder, never a file** (「價格檔資料夾」 at the top of the backup window, remembered in each person's local settings as in #633; on the command line `fcn-batch --backup … --price-folder <folder>`). Before one is chosen, the default folder on the shared drive, `G:\Bond Data\PM事項\0.常用工具\SN-Price`, is prefilled (#706). Names other than an eight-digit date plus `.xlsx` (such as Excel's `~$…` lock files) are ignored.
- **Format**: the first worksheet (currently 「工作表1」), row 1 headers: BBG Code、公司名稱_中文、公司名稱_英文、主要交易所、類型、昨日價格日期、昨日收盤價、昨日開盤價、今日價格日期、今日開盤價、200日波動率、市值(USD/百萬). Columns are found by name in any position; BBG Code, 昨日價格日期, 昨日收盤價, 昨日開盤價, 今日價格日期, 今日開盤價, and 200日波動率 are read, and a file missing any of them is unusable. Section title rows in between (`US_Index_Component`, `JP_HK_Index_Component`, `US_LISTED_ADR`, `US_LISTED_ETF`, `JP&HK_LISTED_ETF`) have text only in the first cell and are skipped. Codes are written as in the order sheet (`AAPL UW`, `7203 JT`) and only trimmed. Each row carries its own dates; only Japanese stocks have 今日價格日期 and 今日開盤價, Hong Kong stocks do not. The files hold no indices.
- **Which file and column** (decided by the user on 2026-12-11; never "today" or "the latest file": when checking days later, the latest file's previous close is no longer the Strike date's close):

| Use | Which file | Which column | The row must have |
| --- | --- | --- | --- |
| Initial price at the close or open | the first existing file after the Strike date (usually the next business day) | 昨日收盤價 (昨日開盤價 for the open) | 昨日價格日期 = Strike date |
| 明日開盤價 | the file named after the Strike date | 今日開盤價 | 今日價格日期 = Strike date |
| Risk-level volatility | the same file as the entry price: the first existing file after the trade date (#708, decided by the user on 2026-12-14; it holds the trade date's close and volatility) | 200日波動率 | — |

- **When unusable** (that product is not checked and gets a reason; the rest of the batch goes on): the needed file is missing (the reason says 「找不到 YYYYMMDD.xlsx」 and the folder; an unreachable folder says the shared drive may be disconnected), the row's date does not match (for example an ETF whose dates stopped in 2022), the code is missing, one code has several rows that differ in that column (or its date), the price is blank or not a number, a header is missing, or the file cannot be opened. Reasons name UL_n, the code, and the file. VWAP products read no price file.
- **Record**: every price file used is recorded with its name and sha256 (taken before reading) in the check record; a file whose sha256 differs before and after reading counts as unreadable.

### Calculating check terms (#614)

`sp_workflow.backup_source` calculates check terms from the backup workbook (ratings), the saved pasted 交易明細 and 起單建檔, and the price files in memory and hands them to the existing checker (`fcn-batch --backup <backup.xlsx> --trades <交易明細_貼上.txt> --orders <起單建檔_貼上.txt> --price-folder <price folder> <PDFs…>`, or 「2 核對」 in the `spw-backup` backup check window, #615), without connecting to or writing back to the database. Every rule and formula is the existing one: product terms follow the order-data import rules (`product_terms.import_columns`), check terms use `check_terms.calculate`, the risk level uses `risk_level.assess`, and rows are laid out by `check_source.condition_row` and `Table.of`; the same data in the database and in a backup workbook plus pasted content plus price files gives identical rows, column by column (risk level included).

- **Prices**: by the price-file rules above. The price folder is `calculate`'s price source (`backup_source.FileEntryPrices`, #722): every row's date has been checked against the Strike date, so the holiday calendar only confirms that the Strike date is a trading day of the market, and no business days in between need to be inferred. When Japan is closed the day after the trade date, a 明日開盤價 product can be checked as soon as the Strike date's price file exists, with nothing to re-paste. VWAP prices stay blank for the term sheet to fill.
- **Risk level**: volatility comes from the same price file as the entry price, the first one after the trade date (#708; for an initial price at the close or open that is the entry-price file, for 明日開盤價 the Strike date's file). The database's regular rule takes the trade date's file, so the two differ by one day and a total score on a band boundary may give a different level; the user's rerun prevails. Ratings come from the 評等 sheet, and the ETF list from the configuration only (the fallback list plus supplementary ETFs). When it is pending, RR goes to manual review and the reason (for example, the issuer is missing from the 評等 sheet, or no price file exists after the trade date yet) is shown in the check tab's status line and in `fcn-batch`'s output (#615).
- **Products not checked** (manual review, no manual release, the rest of the batch goes on): missing from the pasted order sheet or with problems there (blank required fields, a TDCC on several rows…), missing from the pasted 交易明細 (or all cancelled, or with bad trade rows), no usable price from the price files (see above), or calculated check terms that are not 「完成」 (cross-check differences, the holiday calendar…). Cross-check differences cannot be released. Reasons read 「貼上的「起單建檔」…」 and 「貼上的「交易明細」…」.
- **Output**: result workbook and report bundle names start with `參考條件表_備援`; the check record stores the source as `{"source": "備援檔", "file", "path", "sha256", "pasted_files": [{"file", "sha256"}, …], "price_files": [{"file", "sha256"}, …]}` (`pasted_files` are the 交易明細 and 起單建檔 files; every sha256 is taken when reading); the source snapshot keeps those sha256, so any change to the workbook, either pasted file, or a price file used after reading stops checking, saving, and the report bundle until the preview is reloaded. A price file that appears after loading (and was not used) does not matter.

### Decided (by the user on 2026-12-01 and 2026-12-11, and the supervisor on 2026-12-12)

- The 信箱 and 評等 sheets are written into the template by code, with the maintenance windows' columns (table above); they remain required. The official sheet names are the template's: 信箱, 評等.
- Whatever day the trade rows are, that is the day being done (#614). The program does not read the trade-row dates.
- Prices come from the price files (#682, 2026-12-11): the BBG_DATA and 日股開盤(需要再貼) sheets are removed with no fallback; operators choose only the price folder, and the program finds the file for each product's Strike date or trade date.
- 交易明細 and 起單建檔 are pasted in the backup window (#683, 2026-12-11): the backup workbook keeps only 信箱 and 評等 and becomes a fixed file not touched daily; the pasted content is saved verbatim into the batch folder when the preview loads. Pasting prefers the stored cell values on the clipboard and otherwise reads the displayed text with a note that decimals may be rounded (supervisor, 2026-12-12).
- The paste areas become fixed-header tables on 「1 準備」 (#704, the user, 2026-12-14): only data rows are pasted; TDCCs come from cross-checking the trade rows against the order sheet; both are saved into the batch folder when preparing; clipboard numbers keep 15 significant digits and UF is shown as a percentage.

# 0035: 不需資料庫的備援核對／Database-Free Backup Check

- 狀態／Status: Accepted（已實作：備援檔讀取 #613、核對條件與 `fcn-batch --backup` #614、入口視窗 `spw-backup` #615、回填通用 #616、寄信草稿 #617、打包與發佈 #612、作業說明與回來重跑的驗證 #618、股價改讀每日價格檔 #682、交易明細與起單建檔改在視窗貼上 #683；公司電腦從公槽執行的實測仍待 #612，備援視窗放回頁還沒有「回填通用」按鈕／implemented: reading the backup workbook (#613), check terms with `fcn-batch --backup` (#614), the `spw-backup` entry window (#615), the generic backfill (#616), mail drafts (#617), packaging and release (#612), the operator guide with rerun verification (#618), prices from the daily price files (#682), and trade rows and the order sheet pasted in the window (#683); running from the shared drive on company computers is still to be tested in #612, and the backup window's return tab has no 回填通用 button yet）
- 日期／Date: 2026-11-30
- 追蹤／Tracking: #608（提案／proposal）、#611（施作路線／implementation roadmap）
- 補充／Completes: [ADR 0001](0001-postgresql-workflow-storage.md)（公司伺服器上線前的備援）、[ADR 0013](0013-check-from-database.md)（資料庫是正式紀錄）／ADR 0001 (a fallback until the company server exists) and ADR 0013 (the database is the record of truth)

## 繁體中文

### 背景

資料庫目前只在使用者（維護者）的電腦上，[ADR 0001](0001-postgresql-workflow-storage.md) 的公司伺服器還沒有。每日匯入、起單資料、核對的資料庫來源、寄信草稿與回填通用都要連它。使用者請假或無法到公司時，其他作業人員的電腦沒有資料庫，`setup_panel.cmd` 在沒有 PostgreSQL 時也會中止，所以當天的 TS／IIS 核對與寄送做不了。

盤點現況（2026-11-30）：

- 本來就不需要資料庫：「3 準備」「5 放回」（沒有連線設定時照做、不留步驟紀錄），以及核對選 Excel 參考條件表（`fcn-batch <參考條件表.xlsx>`）。
- 計算本身不碰資料庫：核對條件 `check_terms.calculate`、風險等級 `risk_level.assess`、讀每日更新 `daily_import.read_daily`、讀起單建檔 `order_terms.collect_orders`。核對的條件來源已是型別化的 `fcn_checker.condition_source.ConditionSource`（[ADR 0013](0013-check-from-database.md) 的 #445 補充）。
- 只存在資料庫：信箱（[ADR 0004](0004-mailbox-maintained-in-database.md)）、發行機構評等（#237）、可連結標的白名單（設定檔有備用 ETF 清單）、核對寫回的回填值（寄信草稿與回填通用讀它）。

### 決策

使用者 2026-11-30 決定：

- **做「備援核對」**：同一個套件、同一套核對規則，多一個不連資料庫的入口。不另開專案、不複製規則（[ADR 0005](0005-merge-checker-into-workflow.md)）。
- **輸入是一份 Excel（備援檔），一天一份**：交易明細、起單建檔，以及分成兩頁的股價（BBG_Data、今日日股開盤），由作業人員把當天的資料貼上。信箱與發行機構評等另放兩個分頁，由人維護。
- **明日開盤價用「今日日股開盤」**：BBG_Data 在日股開盤前取價（[ADR 0008](0008-daily-prices-denomination-and-order-dates.md)），裡面沒有當天的開盤價。起單建檔的期初價格是「明日開盤價」的商品（[ADR 0011](0011-strike-date.md)；交易明細也有期初價格欄，不看它）改從「今日日股開盤」那一頁取進場價，交易日隔天就能核對；其他商品照舊用 BBG_Data。
- **功能只有五樣**：準備、核對、放回、寄信草稿、回填通用。每日匯入、人工維護、進度、出場清單、比價與分析都不做。
- **備援核對放在公槽**：打包成不必安裝的執行檔資料夾，其他作業人員的電腦不用放專案、不用裝 Python 與 PostgreSQL；維護者更新時在自己的電腦重新打包、換掉公槽上的版本。原始碼與規則仍和正式的 FCN Workflow 同一份；正式的 FCN Workflow 照舊裝在本機。
- **備援核對不寫資料庫**，資料庫仍是唯一的正式紀錄。使用者回來後照平常流程補那幾天：每日匯入回補（[ADR 0015](0015-price-csv-backfill.md)）、匯入起單資料、拿同一批 PDF 再核對一次（回填並鎖住）、批次登記已寄出。這次重跑同時是備援結果的第二次驗證。

做法方向（細節在實作規格定）：交易明細、起單建檔與兩頁股價讀成記憶體裡的商品條件，經同一個 `calculate`、`assess` 算出核對條件與風險等級，排成 `ConditionSource` 交給現有的核對；寄信草稿與回填通用改讀核對結果檔「回填後」與備援檔的信箱分頁。風險等級的 ETF 清單用設定檔的備用清單。

### 考慮過的替代方案

- **另開獨立專案，或複製一份核對程式**：規則變成兩份，上手改版要改兩處，走回 ADR 0005 之前。
- **讓其他作業人員的電腦連使用者電腦的 PostgreSQL**：不用寫新功能、九個分頁都能用、資料不會分岔；但那台電腦要開著，公司網路與防火牆也要允許。使用者選不依賴那台電腦。
- **公司伺服器（ADR 0001 的目標）**：根本解法，仍待 IT。本決策不取代它；伺服器上線後，備援核對只在伺服器連不上時用。
- **其他電腦各裝 PostgreSQL、還原備份**：安裝與維護重，資料分岔之後很難合併。
- **只用現有的 Excel 條件來源，由人手做參考條件表**：不用寫程式，但四個價格、分公司配置與風險等級都要人算，容易錯。
- **把整個專案資料夾（含 `.venv`）放公槽**：`.venv` 記著本機 Python 的絕對路徑，每台電腦都要裝同一個位置的 Python；視窗開著時程式檔被鎖住、沒辦法更新（#110）；`.local/` 與 `runtime/核對紀錄/` 會變成所有人共用。改成打包的執行檔，一個版本一個資料夾，每個人的設定與核對紀錄放自己的電腦。
- **備援核對留一份紀錄，回來一鍵匯入資料庫**：使用者回來省事，但多一條寫進資料庫的路，要另做匯入與防重複。使用者選照平常流程重跑。
- **備援那幾天不進資料庫**：資料庫會有缺口，那幾天的商品之後不比價。
- **信箱與評等由主系統自動匯出成檔案**：不會和資料庫不同步，但使用者選放在備援檔、由人維護。

### 後果

- 使用者不在時，核對與寄送不中斷；核對規則仍只有一份。
- 備援那幾天要做兩次（備援一次、使用者回來重跑一次）。重跑之前資料庫沒有那幾天的商品，進度、比價、出場清單與曝險都不含它們。
- 信箱與評等分頁是人工副本，可能和資料庫不同步（新的 FC、評等調整）。ADR 0004「信箱在資料庫維護」不變；副本由誰、何時更新要在規格訂。
- 備援檔只有當天的股價：上手隔幾天寄來修正版時，要用交易那天的備援檔重新核對。「明日開盤價」的商品靠「今日日股開盤」當天就能算；那一頁要在日股開盤後取價，而且只有 Strike date 等於備援檔那一天時才有價格（交易日隔天日本休市的，要等到 Strike date 那天的備援檔）。
- 明日開盤價的進場價來源和資料庫不同：資料庫等再下一份 BBG_Data 的「最新開盤價」，備援用當天的「今日日股開盤」。兩者應該是同一個價格，使用者回來重跑時會對出不一樣的。
- 風險等級的波動率差一天：正式算法用取價日等於交易日那一份股價檔，備援檔只有隔天那一份。總分落在級距邊界時等級可能不同，以使用者回來重跑的資料庫結果為準。
- 備援核對沒有鎖住、沒有「核對後條件又被改」的檢查、沒有步驟紀錄，核對結果也不進資料庫；留下的只有核對結果檔、放回清單、寄信草稿清單與本機核對紀錄。
- 多一個打包與發佈的步驟（開發用的打包工具，只加進 `dev` 相依套件）：每次改版要重新打包到公槽，否則備援核對用的是舊規則；視窗要顯示打包的版本。
- 公司電腦能不能執行公槽上的執行檔（防毒、公司政策）要先驗證（#612）；被擋下時改成公槽只放安裝來源、第一次執行時複製到本機。
- `setup_panel.cmd` 不用改：其他作業人員不跑安裝器（它在沒有 PostgreSQL 時照舊中止）。
- 實作依路線圖 #611 的子 Issue 逐步做。待規格確定：備援檔的版面（含「今日日股開盤」的欄位，等使用者提供整份範例）、入口的樣子、寄信草稿與回填通用讀哪個檔、信箱與評等分頁的格式與維護方式、回來重跑流程的驗證。

### 補充（2026-12-01，#614、#618）

使用者 2026-12-01 決定：備援檔**一個交易日一份**，交易明細是哪一天就做哪一天。上面「一天一份」「交易日隔天日本休市的，要等到 Strike date 那天的備援檔」改成：

- 那個交易日的備援檔貼那天的交易明細與起單建檔，BBG_DATA 貼交易日隔一個營業日早上取價的那一份（取價日要晚於 Strike date，裡面才有交易日的收盤價）。程式不看交易明細的日期，只依 TDCC 配對。
- 明日開盤價的商品在 Strike date 日股開盤後，在**同一份**備援檔重貼「日股開盤(需要再貼)」再核對；交易日隔天日本休市時也一樣，不換成別天的備援檔（別天的交易明細沒有這檔）。核對畫面的原因照這個寫（#618）。
- 上手隔幾天寄來修正版時，仍用交易日那一份備援檔重新核對。

作業說明見 [README](../../README.md)「備援核對」，格式見[備援檔格式](../backup-workbook.md)。

### 補充（2026-12-11，#682）

使用者 2026-12-11 決定：股價**改讀公槽上每天更新的價格檔**（一天一份 `YYYYMMDD.xlsx`），備援檔拿掉 BBG_DATA、日股開盤(需要再貼) 兩頁，不留備案。上面「輸入是一份 Excel…分成兩頁的股價」「明日開盤價用今日日股開盤」與 2026-12-01 補充裡貼 BBG_DATA、重貼日股開盤的做法改成：

- 作業人員只選一次「價格檔資料夾」（視窗頁首，記在每個人本機的設定；指令版 `--price-folder`），不挑檔、程式不帶預設路徑。程式依每一檔的 Strike date、交易日找對應日期的那一份，不用「今天」或「最新」那一份。
- 收盤價（開盤價）進場：Strike date 之後第一份存在的價格檔的昨日收盤價（昨日開盤價），那一列的昨日價格日期要等於 Strike date。明日開盤價：檔名是 Strike date 那一份的今日開盤價，今日價格日期要等於 Strike date；交易日隔天日本休市時不用重貼，等那一份出來重新載入即可。
- 每一列的日期都核對過，所以假日表只檢查 Strike date 是標的市場的交易日，不再推中間的營業日；以前「BBG_DATA 和 Strike date 之間跨過交易日」轉人工的情況消失。
- 風險等級的波動率取檔名是交易日那一份的 200日波動率，和資料庫的正式算法相同：上面後果裡「風險等級的波動率差一天」與「明日開盤價的進場價來源和資料庫不同（今日日股開盤）」的已知差異消失。明日開盤價改用價格檔的今日開盤價，使用者回來重跑時仍會對出和資料庫不一樣的。
- 日期不符、沒有這個代碼、同一個代碼好幾列不同、價格空白、找不到該用的檔：那一檔不核對、原因點名 UL_n、代碼與哪一份檔，同批其他照常。
- 核對紀錄記用到的每一份價格檔（檔名、sha256）；載入之後用到的價格檔有改變，核對、存檔與回報包前要求重新載入（同備援檔）。
- 讀價格檔是獨立的模組（`sp_workflow.price_files`），不綁備援檔的分頁，之後在視窗貼交易明細與起單建檔（#683）沿用。平常的每日匯入（資料庫、BBG_Data）不變。

### 補充（2026-12-11，#683）

使用者 2026-12-11 決定：交易明細、起單建檔**改在備援視窗貼上**，備援檔只剩信箱、評等，變成不用每天動的固定檔。上面「輸入是一份 Excel」與 2026-12-01 補充裡「備援檔一個交易日一份、貼那天的交易明細與起單建檔」的做法改成：

- 「2 核對」多兩個貼上區（交易明細、起單建檔），從交易清單、起單建檔的 Excel 複製（含表頭列）貼上；欄名與讀取規則同以前備援檔那兩頁（`daily_import.read_daily_sheets`、`order_terms.sheet_rows`），新舊交易明細版面都收。只貼表頭、少了表頭、貼錯區、空白、表頭不對時整份不讀、訊息寫出是哪一格。
- 按「載入預覽」時兩格的內容原樣存進這批的批次資料夾（`交易明細_貼上.txt`、`起單建檔_貼上.txt`，UTF-8）；核對、寄信草稿、回填通用與 `fcn-batch --backup --trades --orders` 都讀這兩份。核對紀錄的來源多記這兩份的檔名與 sha256（`pasted_files`）；載入之後檔案被改過，同備援檔與價格檔，核對、存檔前擋下要求重新載入。改了畫面上的貼上區時預覽失效。重開視窗時從記住的批次資料夾帶回兩格。
- Excel 複製出來的純文字是畫面顯示的樣子（`2026/12/10`、`3,000,000`、`85%`），顯示的位數也可能比格子少。督導 2026-12-12 定案：貼上時優先讀剪貼簿的 XML Spreadsheet 格式（格子存的值），轉成同樣的 tab 分隔文字放進貼上區；剪貼簿沒有這個格式時照純文字讀，視窗明確提示「這次貼上的是畫面顯示的文字，小數位可能被四捨五入」。兩種文字都用同一套規則把每一格換回 Excel 格子的值（日期、千分位、百分比、會計格式的負數、代號），所以同一天的資料用貼上與用舊備援檔算出的核對條件逐欄相同（#571 的教訓）。
- 備援檔範本只剩信箱、評等兩頁；Excel 至少要有一頁看得到，所以兩頁都不隱藏（以前隱藏）。以前多交易明細、起單建檔幾頁的備援檔照樣讀、那幾頁不讀（同 #682 拿掉的兩頁）。
- 寄信草稿的 FC 讀核對結果檔那個批次資料夾裡存下來的交易明細，信箱仍讀備援檔；回填通用判斷明日開盤價的 Strike date 讀存下來的起單建檔。平常的每日匯入、起單資料不變。

## English

### Context

The database lives only on the user's (maintainer's) computer; the company server of [ADR 0001](0001-postgresql-workflow-storage.md) does not exist yet. The daily import, the order sheet, the check's database source, mail drafts, and the generic backfill all connect to it. When the user is on leave or cannot reach the office, the other operators' computers have no database, and `setup_panel.cmd` also stops without PostgreSQL, so that day's TS/IIS checking and distribution cannot be done.

Current state (2026-11-30):

- Already database-free: "3 準備" and "5 放回" (they run without connection settings and leave no step records), and checking against an Excel reference workbook (`fcn-batch <reference.xlsx>`).
- The calculations themselves do not touch the database: check terms `check_terms.calculate`, the risk level `risk_level.assess`, reading the daily update `daily_import.read_daily`, and reading the order sheet `order_terms.collect_orders`. The check's condition source is already the typed `fcn_checker.condition_source.ConditionSource` (the #445 addendum of [ADR 0013](0013-check-from-database.md)).
- Only in the database: the mailbox ([ADR 0004](0004-mailbox-maintained-in-database.md)), issuer credit ratings (#237), the linkable-underlying whitelist (the settings file has a fallback ETF list), and the values the check writes back (read by mail drafts and the generic backfill).

### Decision

Decided by the user on 2026-11-30:

- **Build a "backup check"**: the same package and the same checking rules, with one more entry point that never connects to the database. No separate project and no copied rules ([ADR 0005](0005-merge-checker-into-workflow.md)).
- **The input is one Excel workbook (the backup workbook) per day**: trade rows, the order sheet, and prices split into two sheets (BBG_Data and 今日日股開盤, today's Japanese opening prices), pasted in by the operator. The mailbox and issuer ratings sit in two more sheets maintained by hand.
- **明日開盤價 uses 今日日股開盤**: BBG_Data is pulled before the Japanese market opens ([ADR 0008](0008-daily-prices-denomination-and-order-dates.md)), so it lacks that day's open. A product whose order-sheet 期初價格 is 明日開盤價 ([ADR 0011](0011-strike-date.md); the trade rows' 期初價格 column is not used) takes its initial price from the 今日日股開盤 sheet instead and can be checked the day after the trade date; other products still use BBG_Data.
- **Five functions only**: preparation, checking, returning, mail drafts, and the generic backfill. The daily import, manual maintenance, progress, the exit list, observation, and analysis are out of scope.
- **The backup check lives on the shared drive**: it is packaged as a no-install executable folder, so other operators' computers need neither the project nor Python nor PostgreSQL; to update, the maintainer repackages on their own computer and swaps the version on the shared drive. The source and the rules stay the same as the regular FCN Workflow, which is still installed locally.
- **The backup check writes nothing to the database**, which stays the only record of truth. After returning, the user catches up through the normal workflow: the daily-import backfill ([ADR 0015](0015-price-csv-backfill.md)), the order-sheet import, checking the same PDFs again (backfill and lock), and the batch 已寄出 mark. That rerun is also a second verification of the backup results.

Approach (details belong to the implementation spec): the trade rows, the order sheet, and the two price sheets are read into in-memory product terms, the same `calculate` and `assess` produce check terms and risk levels, and the result is laid out as a `ConditionSource` for the existing check; mail drafts and the generic backfill read the result workbook's 「回填後」 sheet and the backup workbook's mailbox sheet instead. The risk level's ETF list comes from the settings file's fallback list.

### Alternatives considered

- **A separate project, or a copy of the checker**: two rule sets, every issuer template change made twice, back to the state before ADR 0005.
- **Letting other operators' computers connect to PostgreSQL on the user's computer**: no new feature, all nine tabs work, and data never diverges, but that computer must stay on and the company network and firewall must allow it. The user chose not to depend on that computer.
- **The company server (ADR 0001's target)**: the real fix, still waiting for IT. This decision does not replace it; once the server exists, the backup check is only for when the server is unreachable.
- **PostgreSQL plus a restored backup on each other computer**: heavy to install and maintain, and diverged data is hard to merge.
- **Only the existing Excel condition source with a hand-made reference workbook**: no code, but the four prices, branch allocation, and risk level would be calculated by hand and are easy to get wrong.
- **Putting the whole project folder (with `.venv`) on the shared drive**: `.venv` stores the absolute path of a local Python, so every computer would need Python at the same location; program files are locked while a window is open, blocking updates (#110); and `.local/` and `runtime/核對紀錄/` would be shared by everyone. A packaged executable with one folder per version, and each person's settings and check records on their own computer, avoids all three.
- **A backup record imported into the database in one step after returning**: less work for the user, but a second write path into the database with its own import and duplicate protection. The user chose to rerun the normal workflow.
- **Leaving the backup days out of the database**: a gap in the database, and those products would never be observed.
- **Mailbox and ratings exported automatically by the main system**: never out of sync with the database, but the user chose sheets in the backup workbook maintained by hand.

### Consequences

- Checking and distribution continue while the user is away, and there is still one set of checking rules.
- The backup days are done twice (once in backup, once in the user's rerun). Until the rerun the database lacks those products, so progress, observation, the exit list, and exposure do not include them.
- The mailbox and ratings sheets are hand-kept copies and may drift from the database (new FCs, rating changes). ADR 0004's "the mailbox is maintained in the database" stands; who updates the copies and when is for the spec.
- The backup workbook holds only that day's prices: an issuer revision arriving days later must be rechecked with the trade day's backup workbook. A 明日開盤價 product is calculated the same day from 今日日股開盤; that sheet must be pulled after the Japanese open and only has a price when the Strike date is the backup workbook's day (when Japan is closed the day after the trade date, the product waits for the Strike date's workbook).
- The initial price of a 明日開盤價 product comes from a different source than in the database: the database waits for the following BBG_Data's 最新開盤價, while the backup uses the day's 今日日股開盤. They should be the same price, and the user's rerun shows any difference.
- The risk level's volatility is one day off: the normal rule uses the price file dated on the trade date, while the backup workbook only has the next day's. A total score on a band boundary may give a different level; the database result of the user's rerun prevails.
- The backup check has no lock, no "terms changed after checking" guard, no step records, and stores no check results in the database; what remains is the result workbook, the return list, the mail-draft list, and the local check record.
- There is one more packaging and release step (a development-only packaging tool in the `dev` dependencies): every change must be repackaged to the shared drive, or the backup check runs old rules; the window must show the packaged version.
- Whether company computers may run an executable from the shared drive (antivirus, company policy) must be verified first (#612); if blocked, the shared drive holds only the install source and the first run copies it locally.
- `setup_panel.cmd` needs no change: other operators do not run the installer (it still stops without PostgreSQL).
- Implementation follows the child Issues of roadmap #611. For the spec to settle: the backup workbook's layout (including the columns of 今日日股開盤, pending the user's sample workbook), what the entry point looks like, which file mail drafts and the generic backfill read, the format and upkeep of the mailbox and ratings sheets, and verifying the rerun after returning.

### Addendum (2026-12-01, #614, #618)

Decided by the user on 2026-12-01: **one backup workbook per trade date**; whatever day the trade rows are, that is the day being done. This replaces "one workbook per day" and "when Japan is closed the day after the trade date, the product waits for the Strike date's workbook" above:

- A trade date's workbook holds that day's trade rows and order sheet, and the BBG_DATA pulled on the morning of the next business day (its price date must be later than the Strike date, so it holds the trade date's close). The program does not read the trade-row dates and matches by TDCC only.
- For 明日開盤價 products, re-paste 「日股開盤(需要再貼)」 in the **same** workbook after the Japanese open on the Strike date and check again; the same applies when Japan is closed the day after the trade date, rather than switching to another day's workbook (whose trade rows lack the product). The check screen's reasons say so (#618).
- An issuer revision arriving days later is still rechecked with the trade date's workbook.

The operator guide is the [README](../../README.md) section "Backup check"; the format is in [backup workbook format](../backup-workbook.md).

### Addendum (2026-12-11, #682)

Decided by the user on 2026-12-11: prices **come from the price files updated daily on the shared drive** (one `YYYYMMDD.xlsx` per day), and the backup workbook drops the BBG_DATA and 日股開盤(需要再貼) sheets with no fallback. This replaces "prices split into two sheets" and "明日開盤價 uses 今日日股開盤" above, and the pasting of BBG_DATA and re-pasting of 日股開盤 in the 2026-12-01 addendum:

- Operators choose the 「價格檔資料夾」 (price folder) once (in the window header, remembered in each person's local settings; `--price-folder` on the command line), never pick a file, and the program carries no default path. The program finds the file for each product's Strike date or trade date, never "today's" or "the latest" file.
- Initial price at the close (open): 昨日收盤價 (昨日開盤價) from the first existing price file after the Strike date, whose row must have 昨日價格日期 equal to the Strike date. 明日開盤價: 今日開盤價 from the file named after the Strike date, with 今日價格日期 equal to the Strike date; when Japan is closed the day after the trade date nothing is re-pasted, and reloading once that file exists is enough.
- Every row's date is checked, so the holiday calendar only checks that the Strike date is a trading day of the underlying's market and no longer infers the business days in between; the former manual case "BBG_DATA and the Strike date span a trading day" disappears.
- Risk-level volatility is 200日波動率 from the file named after the trade date, the same as the database's regular rule: the known gaps "the risk level's volatility is one day off" and "the initial price of a 明日開盤價 product comes from a different source (今日日股開盤)" in the consequences above are gone. 明日開盤價 now uses the price file's 今日開盤價, and the user's rerun still shows any difference from the database.
- A date mismatch, a missing code, a code with several differing rows, a blank price, or a missing file: that product is not checked, with a reason naming UL_n, the code, and the file; the rest of the batch goes on.
- The check record lists every price file used (name, sha256); if a price file used changes after loading, checking, saving, and the report bundle require a reload (as for the backup workbook).
- Reading price files is a separate module (`sp_workflow.price_files`), not tied to the backup workbook's sheets, for reuse when trade rows and the order sheet are pasted in the window (#683). The regular daily import (database, BBG_Data) is unchanged.

### Addendum (2026-12-11, #683)

Decided by the user on 2026-12-11: the trade rows and order sheet **are pasted in the backup window**, and the backup workbook keeps only the mailbox and ratings, becoming a fixed file not touched daily. This replaces "the input is one Excel workbook" above and "one backup workbook per trade date holding that day's trade rows and order sheet" in the 2026-12-01 addendum:

- 「2 核對」 gets two paste areas (交易明細 and 起單建檔); operators copy from the trade list and order sheet workbooks (header row included) and paste. Column names and reading rules are those of the former two workbook sheets (`daily_import.read_daily_sheets`, `order_terms.sheet_rows`), new and legacy trade layouts alike. Headers only, a missing header, the wrong area, blank, or wrong headers reject the whole paste with a message naming the area.
- On 「載入預覽」 both areas are saved verbatim into the batch folder (`交易明細_貼上.txt`, `起單建檔_貼上.txt`, UTF-8); checking, mail drafts, the generic backfill, and `fcn-batch --backup --trades --orders` read those two files. The check record's source also lists their names and sha256 (`pasted_files`); if either file changes after loading, checking and saving stop and ask for a reload, as for the workbook and price files. Editing a paste area on screen invalidates the preview. Reopening the window restores both areas from the remembered batch folder.
- Plain text copied from Excel is what the screen shows (`2026/12/10`, `3,000,000`, `85%`), possibly with fewer digits than the cell holds. Decided by the supervisor on 2026-12-12: pasting prefers the clipboard's XML Spreadsheet format (the values the cells hold) and turns it into the same tab-separated text in the paste area; when the clipboard lacks that format the plain text is read and the window says clearly 「這次貼上的是畫面顯示的文字，小數位可能被四捨五入」 ("this paste is the displayed text; decimals may be rounded"). Both kinds of text go through one set of rules that turns each cell back into the Excel cell value (dates, thousands separators, percentages, accounting negatives, codes), so the same day's data pasted or in an old backup workbook gives identical check terms column by column (the #571 lesson).
- The backup workbook template has only the 信箱 and 評等 sheets; Excel needs at least one visible sheet, so neither is hidden (they used to be). An older workbook with the extra 交易明細 and 起單建檔 sheets still reads, and those sheets are not read (like the two sheets #682 removed).
- Mail drafts read the FCs from the trade rows saved in the result workbook's batch folder, and the mailbox still from the backup workbook; the generic backfill reads the 明日開盤價 Strike date from the saved order sheet. The regular daily import and order data are unchanged.

# 0035: 不需資料庫的備援核對／Database-Free Backup Check

- 狀態／Status: Accepted（已實作：備援檔讀取 #613、核對條件與 `fcn-batch --backup` #614、入口視窗 `spw-backup` #615、回填通用 #616、寄信草稿 #617、打包與發佈 #612、作業說明與回來重跑的驗證 #618、股價改讀每日價格檔 #682、交易明細與起單建檔改在視窗貼上 #683、正式視窗的回填通用直接寫回 ELN 通用工作簿 #691、備援視窗放回頁的回填通用 #690（共用 #691 的核心）、貼上區改成準備頁固定表頭的表格 #704、核對條件與風險等級向價格來源取價 #722；公司電腦從公槽執行的實測仍待 #612／implemented: reading the backup workbook (#613), check terms with `fcn-batch --backup` (#614), the `spw-backup` entry window (#615), the generic backfill (#616), mail drafts (#617), packaging and release (#612), the operator guide with rerun verification (#618), prices from the daily price files (#682), trade rows and the order sheet pasted in the window (#683), the regular window's generic backfill writing straight into the ELN generic workbook (#691), the backup window's return-tab generic backfill (#690, reusing the #691 core), fixed-header paste tables on the prepare tab (#704), and check terms and risk levels taking prices from a price source (#722); running from the shared drive on company computers is still to be tested in #612）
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

- 作業人員只選一次「價格檔資料夾」（視窗頁首，記在每個人本機的設定；指令版 `--price-folder`），不挑檔。程式本來不帶預設路徑；#706（使用者 2026-12-14）起還沒選過時帶入公槽上的價格檔資料夾，根目錄與備援檔也一樣。程式依每一檔的 Strike date、交易日找對應日期的那一份，不用「今天」或「最新」那一份。
- 收盤價（開盤價）進場：Strike date 之後第一份存在的價格檔的昨日收盤價（昨日開盤價），那一列的昨日價格日期要等於 Strike date。明日開盤價：檔名是 Strike date 那一份的今日開盤價，今日價格日期要等於 Strike date；交易日隔天日本休市時不用重貼，等那一份出來重新載入即可。
- 每一列的日期都核對過，所以假日表只檢查 Strike date 是標的市場的交易日，不再推中間的營業日；以前「BBG_DATA 和 Strike date 之間跨過交易日」轉人工的情況消失。
- 風險等級的波動率取檔名是交易日那一份的 200日波動率，和資料庫的正式算法相同：上面後果裡「風險等級的波動率差一天」與「明日開盤價的進場價來源和資料庫不同（今日日股開盤）」的已知差異消失。**#708（使用者 2026-12-14）改成和進場價用同一份**：交易日之後第一份存在的價格檔（裡面是交易日的收盤價與波動率），所以「風險等級的波動率差一天」的已知差異回來了，以使用者回來重跑的結果為準。明日開盤價改用價格檔的今日開盤價，使用者回來重跑時仍會對出和資料庫不一樣的。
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

### 補充（2026-12-12，#691）

使用者 2026-12-12 決定：回填通用**直接寫回 ELN 通用工作簿**（原檔），省掉「複製當天的列到 ELN 通用回補格式 → 回填另存 `_回填` 檔 → 貼回通用工作簿」兩個中間步驟；欄位依欄名、列以交易日期＋TDCC 交叉比對，不寫死位置。先做正式視窗（#691），使用者確認沒問題後備援視窗放回頁才接上（#690）。共用核心是 `sp_workflow.generic_workbook.write_back`（#724 起是一次呼叫：取交易日兩邊 → 判斷一致 → 寫回 → 合併說明與無法確認的檔）：這批的 TDCC、交易日兩邊的來源（`TradeDateSource`）與回填值的來源（`ValueSource`）都由呼叫端傳入。

- **找分頁與列**：依這批交易日的年月找 `ELN待建檔_yyyymm`（跨月每張都處理，缺分頁整份不寫）；表頭是前 `header_search_rows`（10）列裡同時有 `TDCC Code` 與 `交易日期` 的那一列；只回填 TDCC 是這批的一檔、而且 `交易日期`（日期、文字或數字 yyyymmdd）是那一檔自己交易日的列，同一個交易日期＋TDCC 有好幾列時不填並寫原因；交易日期是這批的交易日、但 TDCC 不是這批那天的列列在完成訊息。每格規則沿用 `generic_backfill` 的每格決策（#724 起是純函式 `decide_row`，舊格式另存的 `fill_row` 也用它）。
- **正式視窗的「這批」與交易日**：這批是放回頁選的批次資料夾準備清單上的 TDCC（已準備與準備時跳過的），每檔的交易日要交易明細的交易日（`workflow.trade_row`）和起單建檔的 Trade date（`workflow.product.trade_date`）兩邊相同（使用者 2026-12-12 決定：兩邊應該永遠一致，以哪邊為主之後再定，先「一致才繼續」）：有任何一檔不同時報錯、整份不寫；缺其中一邊的檔不回填、列在完成訊息，結果表也各列一列、標成問題（#694，只是顯示）。不問作業人員日期。比較過的其他做法：最近一次每日匯入的交易日（回補、隔天才回填時會拿錯天）、交易明細原檔（正式視窗沒有存下來）；準備清單＋資料庫和備援（#690，讀批次資料夾存下來的貼上內容）一樣都以「這批」為準。
- **安全寫回**：不用 openpyxl 存整份（不保留表單控制項、部分圖形，外部連結與 calcChain 也有風險），也不用 Excel COM。zip 裡只有被改的月份分頁 XML 換掉要寫的那幾個 `<c>`（文字寫 inline string、不動 sharedStrings；樣式沿用原格子，日期格不是日期格式時沿用同一欄或這張表其他日期格的樣式，都沒有才在 styles 加一個短日期格式），拆開的合併儲存格從 `<mergeCells>` 拿掉；workbook.xml 只在 `calcPr` 加 `fullCalcOnLoad="1"`（Excel 開檔時重算引用回填格的公式）。其他成員逐位元組保留、順序與壓縮方式不變。**公式格直接覆蓋**（使用者 2026-12-12 決定，和舊流程貼回時一樣用值蓋掉公式）：要寫的格子是公式時換成值，`<f>` 一起拿掉；共用公式（shared formula）同一組有格子被覆寫時（主格或子格），這一組其他格展開成各自的一般公式（主格公式依位置平移參照，`openpyxl` 的 `Translator`），其他列的公式不變；有公式被覆寫時拿掉 calcChain（連同 workbook 關聯檔與 `[Content_Types].xml` 的登記），Excel 開檔時自己重建，不會因為 calcChain 指向已經不是公式的格子而要求修復。要寫的格子在多格陣列公式的範圍裡時整份不寫。
- **寫入順序**：先寫同資料夾的暫存檔，重開檢查（zip 完整、成員與順序相同、沒改的成員內容相同、改過的 XML 讀得了、寫的格子讀回來是要寫的值），確認原檔這段期間沒被改過，才 `os.replace` 取代原檔；任何一步失敗原檔不動、暫存檔刪掉。開工前與取代時都檢查鎖定（無法以寫入方式開啟、取代失敗）：報錯只寫檔名、什麼都不寫。不看 `~$` 鎖定檔：公槽上常留著舊的鎖定檔，沒人開也會卡住（#713）。不另留備份：只填空白格（價格欄照原規則覆寫），結果表逐檔列出回填格數與原因，備份檔反而會在共用資料夾越積越多。沒有要寫的格子時不重寫檔案。
- **舊流程保留**：選的檔沒有 `ELN待建檔_` 分頁時照舊當 ELN 通用回補格式回填、另存（#364），成本只有一個判斷。
- 已用本機真實工作簿的副本驗證：只有被改的分頁 XML 與 workbook.xml 不同（覆寫公式時另有 calcChain 與它的登記），VBA 與其他成員逐位元組相同，OOXML 結構驗證沒有錯誤。真實工作簿不進 repo，測試只用程式產生的合成 `.xlsm`。

### 補充（2026-12-12，#690）

使用者 2026-12-12 確認正式視窗（#691）沒問題後，備援視窗放回頁接上「回填通用」，**核心同一個**（`generic_workbook.write_back`），分頁、表頭、欄名、選列、公式格直接覆蓋、安全寫回與鎖定檢查都不另寫；只換兩個輸入，不連資料庫：

- **回填值**：放回頁選的核對結果檔「回填後」（`ResultFileValues`）；明日開盤價的 Strike date 由批次資料夾存下來的起單建檔算（`backup_source.later_strikes`）。
- **這批與交易日**：這批同正式視窗，是放回頁選的批次資料夾準備清單上的 TDCC；每檔的交易日讀同一個批次資料夾存下來的貼上內容（#683 的 `交易明細_貼上.txt`、`起單建檔_貼上.txt`）：交易明細每一列（取消的不算）的交易日和起單建檔的 Trade date 要相同。判斷和正式視窗共用一段（#724 起在 `generic_workbook.write_back` 裡，備援只給交易日來源 `backup_source.PastedTradeDates`；行為與訊息不變）：有任何一檔不同時報錯、整份不寫，列出是哪幾檔、兩邊各是哪天；缺其中一邊（貼上的內容沒有這檔、這檔的列都已取消、Trade date 空白、這檔的列有問題）的檔不回填、列在完成訊息與結果表（標成問題，#694），每一檔都缺時報錯。不問作業人員日期。
- **畫面**：按鈕、確認框（會直接寫回這份檔，請先確認沒有人開著）與結果表同正式視窗，原因與重點數字寫「核對結果檔」。批次資料夾裡沒有存下來的兩份貼上檔時先提示、不開始。
- **舊流程保留**：選到沒有 `ELN待建檔_` 分頁的檔時照舊當 ELN 通用回補格式、另存（#616 的 `backup_source.fill_generic`，明日開盤價讀同一個批次資料夾存下來的起單建檔），成本只有一個判斷。
- 回填通用的模組都不 import `psycopg`，備援執行檔的相依不變。

### 補充（2026-12-14，#704）

作業人員試用 #683 後的回饋，使用者 2026-12-14 定案。上面 #683 補充裡「核對頁兩個貼上區、連表頭一起貼、載入預覽時存檔、重開視窗帶回」改成：

- **剪貼簿的數字取 15 位有效數字**：Excel 存的 0.37% 是 `0.0037000000000000002` 這類有二進位誤差的數字，#683 原樣寫出，貼上區出現一長串小數。讀到的值本來就和格子一樣、不影響核對；現在轉文字時取 Excel 自己的精度（15 位有效數字），`0.0037` 就是 `0.0037`。比 15 位多出的差距（約 1e-15）不影響任何比對。
- **固定表頭的表格、只貼資料列**：兩個貼上區改成表格，表頭由程式固定（交易明細新版面 17 欄、起單建檔照現行起單建檔 28 欄，其中三欄是起單建檔上的隱藏欄、只複製看得到的格子時補空白；舊版面不收），作業人員只貼資料列；不小心連表頭一起貼時表頭列拿掉，欄數太多、TDCC 欄不對或日期欄不是日期（欄位沒對齊）時什麼都不貼。表格只能貼上、刪除選的列、清空，不能逐格修改（不加新套件，用 `ttk.Treeview`）。存檔時補上表頭，所以讀取規則、存下來的檔與 `fcn-batch --backup` 都不變。交易明細的 UF 在表格上照 Excel 顯示成百分比。
- **搬到「1 準備」、TDCC 交叉比對**：準備頁由上到下是交易明細、起單建檔兩個表格，下面是開始準備；核對頁拿掉貼上區。準備頁不再貼 TDCC：交易明細上沒取消的 TDCC（重複只留一個）、起單建檔也有的才準備；都已取消的、起單建檔沒有的、不支援的商品不準備並在結果表寫原因；起單建檔多出來的列（其他交易日的）不管。按「開始準備」時兩份內容存進新的批次資料夾，核對、回填通用、寄信草稿讀那兩份。
- **準備後改表格不處理**：要用新內容就從頭重新準備。拿掉「改了貼上區時預覽失效」與「重開視窗帶回、從批次資料夾帶回」：核對讀的是批次資料夾裡的檔，以前的批次資料夾本來就存著那天的兩份。

### 補充（2026-12-15，#722）

「同一個 `calculate`、`assess`、不複製規則」的接點改成價格來源：核對條件與風險等級向價格來源要價格（`check_terms.EntryPrices`、`risk_level.VolatilitySource`），資料庫是股價表（`StoredEntryPrices`、`StoredVolatilities`），備援是價格檔資料夾（`backup_source.FileEntryPrices`、`FileVolatilities`）。選哪一份、怎麼確認是要的日期、每個代碼的原因怎麼寫，留在各自的實作；期初定價種類、`UL_n` 前綴、進場價要是正數、執行價／下限價／KO 價與評分仍只在 `calculate`、`assess` 寫一次。備援不再把價格檔說成「Strike date + 1」的股價檔，也不再改寫 `assess` 寫好的原因。

備援的輸出有三項變更（正式流程不變）；前兩項使用者 2026-12-15 同意：

- 價格檔裡的價格不是正數：原因從「股價檔（取價日 Strike date + 1）的最新收盤價 X 不是正數」改成「價格檔 YYYYMMDD.xlsx 的昨日收盤價 X 不是正數」。欄名是讀的那一欄：開盤價進場是「昨日開盤價」、明日開盤價是「今日開盤價」（原本都寫「最新開盤價」）。
- Strike date 剛好是假日表涵蓋範圍的最後一天：以前檢查 Strike date～Strike date + 1、擋下（待確認）；現在價格檔的列已核對是 Strike date 的價格，假日表只確認 Strike date，照常算出、照常核對。
- Strike date 整個落在假日表涵蓋範圍之外：照舊擋下（待確認），原因不再寫假造的 Strike date + 1。例：原本「UL_1 AAA UW：2026-10-15～2026-10-16 不在美國假日表的涵蓋範圍（…）」，現在「UL_1 AAA UW：2026-10-15 不在美國假日表的涵蓋範圍（…）」。

備援風險等級的 `RiskLevel.price_date` 照舊存交易日。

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

- Operators choose the 「價格檔資料夾」 (price folder) once (in the window header, remembered in each person's local settings; `--price-folder` on the command line), never pick a file. The program originally carried no default path; since #706 (user, 2026-12-14) the shared-drive price folder is prefilled until one is chosen, as are the root folder and the backup workbook. The program finds the file for each product's Strike date or trade date, never "today's" or "the latest" file.
- Initial price at the close (open): 昨日收盤價 (昨日開盤價) from the first existing price file after the Strike date, whose row must have 昨日價格日期 equal to the Strike date. 明日開盤價: 今日開盤價 from the file named after the Strike date, with 今日價格日期 equal to the Strike date; when Japan is closed the day after the trade date nothing is re-pasted, and reloading once that file exists is enough.
- Every row's date is checked, so the holiday calendar only checks that the Strike date is a trading day of the underlying's market and no longer infers the business days in between; the former manual case "BBG_DATA and the Strike date span a trading day" disappears.
- Risk-level volatility is 200日波動率 from the file named after the trade date, the same as the database's regular rule: the known gaps "the risk level's volatility is one day off" and "the initial price of a 明日開盤價 product comes from a different source (今日日股開盤)" in the consequences above are gone. **#708 (user, 2026-12-14) changed it to the same file as the entry price**: the first existing price file after the trade date (holding the trade date's close and volatility), so the known gap "the risk level's volatility is one day off" is back, and the user's rerun prevails. 明日開盤價 now uses the price file's 今日開盤價, and the user's rerun still shows any difference from the database.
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

### Addendum (2026-12-12, #691)

Decided by the user on 2026-12-12: the generic backfill **writes straight into the ELN generic workbook** (the source file), dropping the two intermediate steps "copy the day's rows into the ELN generic backfill format → backfill and save a `_回填` copy → paste it back into the generic workbook"; columns go by header name and rows by trade date + TDCC, with no fixed positions. The regular window comes first (#691); the backup window's return tab follows once the user has confirmed it (#690). The shared core is `sp_workflow.generic_workbook.write_back` (one call since #724: take both sides of the trade dates → check they agree → write back → merge the notes and the unconfirmed products): the batch's TDCCs, the trade-date source (`TradeDateSource`), and the value source (`ValueSource`) are all passed in by the caller.

- **Sheets and rows**: the `ELN待建檔_yyyymm` sheet of each trade date's month (every sheet when a batch spans months; a missing sheet stops everything); the header is the row among the first `header_search_rows` (10) holding both `TDCC Code` and `交易日期`; only rows whose TDCC is a batch product and whose `交易日期` (a date, text, or a yyyymmdd number) is that product's own trade date are filled, a trade date + TDCC on several rows is not filled, with the reason shown, and rows on a batch date whose TDCC is not a batch product of that day are listed in the completion message. Per-cell rules stay `generic_backfill`'s per-cell decisions (since #724 the pure function `decide_row`, which the old format's `fill_row` also uses).
- **The regular window's batch and trade dates**: the batch is the TDCCs on the preparation list of the batch folder chosen on the return tab (prepared and skipped), and each product's trade date must be the same in the trade rows (`workflow.trade_row`) and the order sheet's Trade date (`workflow.product.trade_date`) (decided by the user on 2026-12-12: the two should always agree, which one is primary is left for later, and for now work continues only when they agree): any product with differing dates is an error and nothing is written; products missing one side are not filled and are listed in the completion message, each also as a result-table row marked as a problem (#694, display only). Operators are not asked for dates. Alternatives considered: the latest daily import's trade date (wrong after a catch-up or a next-day backfill) and the trade rows file (the regular window does not keep it); the preparation list plus the database ties the dates to "this batch", like the backup (#690, which reads the pasted content saved in the batch folder).
- **Safe write-back**: no openpyxl save of the whole workbook (it drops form controls and some drawings and puts external links and calcChain at risk), and no Excel COM. In the zip, only the changed month sheets' XML is touched, replacing just the `<c>` elements to write (text as inline strings, leaving sharedStrings alone; the cell's style is kept, and a date going into a cell without a date format reuses the style of a date cell in the same column or elsewhere in the sheet, or as a last resort a short-date format added to styles); merged ranges that had to be split leave `<mergeCells>`; workbook.xml only gains `fullCalcOnLoad="1"` on `calcPr` (Excel recalculates formulas reading the filled cells on open). Every other member is kept byte for byte, in the same order and compression. **Formula cells are overwritten** (decided by the user on 2026-12-12, matching the old flow, where pasting back replaced formulas with values): a cell to write that holds a formula gets the value and loses its `<f>`; when any cell of a shared formula group is overwritten (master or child), the group's other cells are expanded into plain formulas of their own (the master's formula with references shifted by position, using `openpyxl`'s `Translator`), so other rows' formulas are unchanged; when any formula is overwritten, calcChain is removed (together with its workbook relationship and `[Content_Types].xml` entry) and Excel rebuilds it on open, instead of asking to repair a calcChain pointing at cells that no longer hold formulas. A cell to write inside a multi-cell array formula stops everything.
- **Write order**: a temporary file in the same folder is written and reopened for checks (an intact zip, the same members in the same order, unchanged members identical, changed XML parseable, written cells reading back as intended), the source is confirmed unchanged meanwhile, and only then does `os.replace` swap it in; any failure leaves the source untouched and removes the temporary file. Locks are checked before starting and when replacing (no write access, a failed replace): the error names only the file and nothing is written. Excel `~$` lock files are not checked: stale ones are often left on the shared drive and would block writing when nobody has the file open (#713). No extra backup is kept: only blank cells are filled (price cells are overwritten per the existing rule), the result table lists each product's filled cells and reasons, and backups would pile up in the shared folder. Nothing is rewritten when there is nothing to write.
- **The old flow stays**: a chosen file without `ELN待建檔_` sheets is still filled as an ELN generic backfill format and saved as a copy (#364); keeping it costs one check.
- Verified on a local copy of a real workbook: only the changed sheet XML and workbook.xml differ (plus calcChain and its entries when formulas are overwritten), VBA and every other member are byte-identical, and OOXML schema validation reports no errors. The real workbook stays out of the repository; tests use only synthetic `.xlsm` files built in code.

### Addendum (2026-12-12, #690)

After the user confirmed the regular window (#691) on 2026-12-12, the backup window's return tab gets 「回填通用」 on **the same core** (`generic_workbook.write_back`): sheets, header, column names, row selection, overwriting formula cells, safe write-back, and lock checks are not written again. Only two inputs change, and the database is never used:

- **Values**: the 回填後 sheet of the result workbook chosen on the return tab (`ResultFileValues`); the next-day-open Strike date is computed from the order sheet saved in the batch folder (`backup_source.later_strikes`).
- **Batch and trade dates**: the batch is, as in the regular window, the TDCCs on the preparation list of the batch folder chosen on the return tab; each product's trade date comes from the pasted content saved in that batch folder (#683's `交易明細_貼上.txt` and `起單建檔_貼上.txt`): the trade date of every trade row (cancelled rows excluded) must equal the order sheet's Trade date. The check is shared with the regular window (since #724 inside `generic_workbook.write_back`, the backup only supplying the trade-date source `backup_source.PastedTradeDates`; behaviour and messages unchanged): any product whose dates differ is an error and nothing is written, naming the products and both dates; a product missing one side (absent from the pasted content, all its rows cancelled, a blank Trade date, or a row with problems) is not filled and is listed in the completion message and in the result table (marked as a problem, #694), and an error is raised when every product lacks a side. Operators are not asked for dates.
- **Screen**: the button, the confirmation (the file is written in place, so make sure nobody has it open), and the result table are those of the regular window, with reasons and key figures naming 核對結果檔. Without the two saved paste files in the batch folder it says so and does not start.
- **The old flow stays**: a chosen file without `ELN待建檔_` sheets is still filled as an ELN generic backfill format and saved as a copy (#616's `backup_source.fill_generic`, with next-day-open products read from the order sheet saved in the same batch folder); keeping it costs one check.
- None of the generic-backfill modules imports `psycopg`, so the backup executable's dependencies are unchanged.

### Addendum (2026-12-14, #704)

Operator feedback after trying #683, decided by the user on 2026-12-14. The #683 addendum's "two paste areas on the check tab, pasted with headers, saved when the preview loads, restored on reopening" becomes:

- **Clipboard numbers keep 15 significant digits**: Excel stores 0.37% as a number with binary noise such as `0.0037000000000000002`; #683 wrote it out verbatim and the paste area showed a long tail of decimals. The value read was already the cell's and did not affect checking; the text conversion now keeps Excel's own precision (15 significant digits), so `0.0037` is `0.0037`. Differences beyond 15 digits (about 1e-15) affect no comparison.
- **Fixed-header tables, data rows only**: both paste areas become tables whose headers the program fixes (the trade rows' new 17-column layout and the current order sheet's 28 columns, three of them hidden in the order sheet and filled with blanks when only visible cells are copied; the legacy layout is not accepted), and operators paste only data rows; a header row copied by mistake is dropped, and too many columns, a wrong TDCC column, or a date column without dates (columns out of line) pastes nothing. The tables only take pastes, deleting the selected rows, and clearing; no cell-by-cell editing (no new dependency: `ttk.Treeview`). Saving adds the header, so the reading rules, the saved files, and `fcn-batch --backup` are unchanged. The trade rows' UF is shown as a percentage on the table, as in Excel.
- **Moved to 「1 準備」, TDCCs from a cross-check**: the prepare tab has the trade-row and order-sheet tables above 「開始準備」; the check tab loses its paste areas. The prepare tab no longer takes TDCCs: a TDCC with a trade row not cancelled (duplicates kept once) is prepared when the order sheet also has it; one whose rows are all cancelled, one missing from the order sheet, and unsupported products are not prepared, with the reason in the result table; extra order-sheet rows (other trade dates) are ignored. 「開始準備」 saves both into the new batch folder, which checking, the generic backfill, and mail drafts read.
- **Editing the tables after preparing is not handled**: to use new content, prepare again from the start. "Editing a paste area invalidates the preview" and "restore on reopening / 從批次資料夾帶回" are removed: checking reads the batch folder's files, and an earlier batch folder already keeps that day's two files.

### Addendum (2026-12-15, #722)

The seam behind "the same `calculate` and `assess`, no copied rules" is now a price source: check terms and risk levels ask a price source for prices (`check_terms.EntryPrices`, `risk_level.VolatilitySource`); the database implementation is the price tables (`StoredEntryPrices`, `StoredVolatilities`) and the backup one is the price folder (`backup_source.FileEntryPrices`, `FileVolatilities`). Which file to use, how to confirm it is for the wanted date, and how each code's reason reads stay in each implementation; the initial pricing kind, the `UL_n` prefix, the positive entry price rule, the strike/KI/KO prices, and the scoring are still written once in `calculate` and `assess`. The backup no longer presents a price file as the price file of "Strike date + 1" and no longer rewrites the reasons `assess` wrote.

The backup's output changes in three ways (the regular workflow is unchanged); the user agreed to the first two on 2026-12-15:

- A price in a price file that is not positive: the reason changes from 「股價檔（取價日 Strike date + 1）的最新收盤價 X 不是正數」 to 「價格檔 YYYYMMDD.xlsx 的昨日收盤價 X 不是正數」. The column named is the one read: 昨日開盤價 for an initial price at the open and 今日開盤價 for 明日開盤價 (both used to read 最新開盤價).
- A Strike date on the last day covered by the holiday calendar: it used to check Strike date to Strike date + 1 and stop (待確認); since the price file's row is already confirmed as the Strike date's price, the calendar now checks only the Strike date, and the product is calculated and checked as usual.
- A Strike date entirely outside the holiday calendar's coverage: still stopped (待確認), but the reason no longer shows the fabricated Strike date + 1. For example, 「UL_1 AAA UW：2026-10-15～2026-10-16 不在美國假日表的涵蓋範圍（…）」 becomes 「UL_1 AAA UW：2026-10-15 不在美國假日表的涵蓋範圍（…）」.

The backup risk level's `RiskLevel.price_date` still stores the trade date.

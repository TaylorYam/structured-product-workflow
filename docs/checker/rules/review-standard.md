# 審查標準（Review Standard）

- 設定檔：[`config/review_standard.toml`](../../../config/review_standard.toml)
- 狀態：2026-10-01 與使用者確認；已實作為 `standard.*` 規則（Issue #7），並在本機以 14 份 BARC 樣本驗證（結果同 §3）。HSBC 差異（§2.2、§3.1）已確認並實作（Issue #32、#34）；MS 差異（§2.6）已確認並實作（Issue #132、#135）；BNP 差異（§2.7）已確認並實作（Issue #189、#191）；SG 差異（§2.8）已確認並實作（Issue #192、#194）

## 1. 為什麼要獨立成設定檔

有些核對基準不是來自單筆交易，而是**受託機構的審查結果或公司規定**，會隨時間改變（例如受託機構重新審查後，審查通過日期就會更新）。這些基準集中放在 `config/review_standard.toml`：

- 基準改變時，只修改設定檔，不改程式；
- 每次修改要更新 `version` 與 `effective_date`，並透過 PR 留下變更原因；
- 設定檔只放公開的條款文字與日期，不放客戶或交易資料。

核對開始時先載入審查標準；報告要記錄本次使用的審查標準版本。

**版面**（Issue #128）：所有上手共用的基準放在頂層各表（`[distributor]`、`[risk]`、`[fees]`、`[issue_price]`、`[wording]`、`[currency]`、`[currency_code_aliases]`、`[denomination]`、`[iis]`）；上手不同的基準**每家上手一張表** `[issuer.<上手代號小寫>]`（例 `[issuer.bnp]`，商品名稱樣板等子表為 `[issuer.bnp.product_name]`）。上手表可用的欄位、檢查與沒寫時的值只定義在 `src/fcn_checker/config.py` 的 `ISSUER_KEYS`（一個鍵一列，Issue #490），下表 `issuer.<上手>.*` 各列即這些欄位；寫錯欄位名稱或值時載入設定就回報。沒寫的欄位：`fixed_warning`、`fixed_warning_occurrences` 用 `[risk]` 的共用值，`risk_level_formats` 為【{level}】，其他視為該上手沒有這項基準（依各列說明轉人工覆核或不核對）。規則一律讀已解析的上手審查標準，沒有依上手代號的分支，所以新上手只加一張表、不改程式。

舊版面（每種基準一個表、底下分上手，例如 `[product_name.<上手>]`、`[risk.level_formats]`）載入時會停止並提示轉換指令。一次性轉換：在專案資料夾執行 `fcn-config-migrate config/review_standard.toml`（沒有這個指令時用 `python -m fcn_checker.config_migrate config/review_standard.toml`）；舊表裡每個上手的值連同註解搬到該上手的表，舊表開頭的說明收在上手表前，原檔另存 `review_standard.toml.bak`。轉換前後的值完全相同才會寫入。

## 2. 內容與規則

| 設定 | 目前值 | 檢查位置 | 規則 |
|---|---|---|---|
| `distributor.approval_dates` | 2024-03-20、2024-08-28、2025-06-24、2025-12-18、2026-06-11、2026-11-26（歷次日期，由舊到新；最新 2026-11-26，Issue #699） | 封面「受託或銷售機構審查通過之日期」 | 等於清單中「交易日當天或之前最近一次」的日期（§2.5） |
| `distributor.chairman` | 林晋輝 | 第二章「受託或銷售機構」→「負責人姓名」 | 逐字相等（含字碼）；「晋」是古字 U+664B，寫成「晉」U+6649 即為錯誤 |
| `distributor.name`／`phone`／`address` | 玉山綜合證券股份有限公司／02-5556-1313／台北市松山區民生東路三段158號6樓 | 封面「受託或銷售機構之名稱、電話及地址」；第二章「受託或銷售機構」→「事業名稱」「營業所在地」 | 忽略空白與換行後逐字相等（2026-10-02，Issue #41） |
| `distributor.phone_equivalents` | `+886-2-5556-1313`（國際寫法，HSBC 封面使用）、`+886 2 5556 1313`（MS 封面使用） | 封面受託或銷售機構電話 | 電話除 `phone` 外，忽略空白後等於清單中任一寫法也算相符；**所有上手適用**；清單沒列的寫法判定不一致（2026-10-02，Issue #52）。要接受新的寫法時在清單加一筆，不改程式 |
| `distributor.address_equivalents` | `台北市民生東路三段158號6樓`（沒有「松山區」，MS 第二章使用） | 封面與第二章受託或銷售機構地址（投資人須知各處地址同） | 用法同 `phone_equivalents`：忽略空白後等於清單中任一寫法也算相符；**所有上手適用**（2026-10-09，Issue #135） |
| `issuer.<上手>.issuer_name` | BARC：英商巴克萊銀行股份有限公司（Barclays Bank PLC） | 封面「發行機構」；第二章「發行機構」→「事業名稱」；範本有只寫中文的出處時（MS 第一章 §3）只比中文 | 忽略空白與換行後逐字相等；缺該上手分節時轉人工覆核 |
| `issuer.<上手>.issuer_name_ignore` | MS：`brackets`、`trailing_period` | 同上 | 該上手比對時另外忽略括號（全形／半形）、英文名結尾的句點；沒列出的上手不忽略 |
| `fees` | 申購費用、提前贖回費用、分銷費用皆為 0%~5% | 第四章「投資人應負擔的各項費用」表的費率欄 | 忽略空白後逐字相等；只核對列出的費用項目 |
| `issue_price.pct` | 100 | 第一章 §6「發行價格為商品面額之N%」；範本另有出處時每處一筆（MS 第四章 §5 申購價金） | 相等；不相等時**轉人工覆核**（不直接判錯） |
| `risk.level` | RR4 | 全文所有【RRn】（寫法不同的上手見 `issuer.<上手>.risk_level_formats`） | 全部等於 RR 的期望值：參考條件表「風險等級」欄（資料庫匯出的是自算風險等級，ADR 0023）；參考條件表沒有這一欄（舊 Excel）時才用 `risk.level`。風險等級待算、空白或不是 RR1～RR5 時轉人工覆核（見 §2.21，2026-10-26，workflow Issue #239） |
| `issuer.<上手>.risk_level_formats` | MS：`風險程度等級為{level}`、`風險程度為{level}`、`歸類為{level}` | 全文 | 該上手的風險等級寫法（`{level}` 為 RRn）；沒列出的上手為【RRn】 |
| `risk.fixed_warning` | 固定風險警語全文（我方提供給上手；這檔商品的風險等級寫 `{level}`） | 全文 | `{level}` 代入 RR 的期望值（同 `risk.level` 列）後，忽略空白與換行逐字相等，且出現次數 = `fixed_warning_occurrences`（BARC 為 3 次：封面警語 1、第一章 §2、第三章投資風險警語）；警語裡的 `*` 少一個也算一次（各上手版本都適用；Yam 2026-12-03 決定，workflow #670）；沒有期望值時轉人工覆核（§2.21） |
| `issuer.<上手>.fixed_warning_occurrences` | Nomura 2（封面(一)、第三章 6.(1)；2026-10-15，Issue #239） | 說明書全文 | 該上手說明書的固定警語次數；沒列出的上手用 `fixed_warning_occurrences`（3） |
| `issuer.<上手>.fixed_warning` | 依上手不同的固定警語版本（`hsbc`、`ms`） | 同上 | 有該上手版本時改用該版本比對；沒有時用 `risk.fixed_warning` |
| `issuer.<上手>.fixed_warning_openings` | MS：`本商品風險程度為{level}。` | 同上 | 開頭句（到第一個「。」）的其他允許寫法；只換開頭句、其餘逐字相同的版本也算一次（`{level}` 同 `risk.fixed_warning`） |
| `wording.forbidden` ／ `allowed_phrases` | 禁用「受託投資」；允許「受託投資或受託買賣」「受託投資、受託買賣或為投資型保單」（HSBC）、「受託投資、受託買賣之投資標的」「受託投資或銷售本商品」（Citi，2026-10-14 確認，Issue #220） | 全文 | 片語以外出現「受託投資」即為錯誤（SOP：須改為「受託買賣」）；`wording.exempt_until` 特例見 §2.12 |
| `issuer.<上手>.osu_clients` ／ `osu.exempt_until` | 不能承作 OSU 客戶：BBVA、Citi、GS、DBS（`false`）；其他上手沒寫為可以。特例日期 2026-12-31 | 全文；受託對象 | 不能承作：遮掉固定警語與受託機構名稱後全文不得出現 `OSU`、`國際證券業務`；可以承作：每處受託對象要寫到 OSU 客戶。見 §2.19 |
| `distributor.established` | 2000-11-20 | 說明書第二章「受託或銷售機構」→「設立日期」（範本另有受託機構明細時每處都核對，例：BBVA 第 1 頁 (ii)） | 日期相等；`西元` 前綴、冒號全半形、空白不計。日期不同判不一致，寫成其他格式（例：民國年）轉人工覆核，找不到轉人工覆核。見 §2.20 |
| `distributor.name`／`name_equivalents`（全文） | 同上 | 說明書與投資人須知全文每個「玉山…」 | 必須是 `name` 或 `name_equivalents` 之一，後面可接角色括號（例：`（受託機構）`）；錯字或其他簡稱判不一致，列出頁碼與原文；`issuer.<上手>.distributor_name_exempt` 列出的寫法只在該上手特例放行（CA）。見 §2.20 |
| `principal_protection.non_protected` | `不保本`、`本商品不保本`、`無`、`不適用`、`0%`、`0.00%`（樣本看過的寫法） | 說明書第一章、投資人須知商品簡介：「計價貨幣本金保本率」「投資本金達成保本率之各項條件」 | 值以清單中一個寫法開頭（可接說明句）為通過；寫成非 0 的保本率（例：`100%`）判不一致；其他寫法轉人工覆核；找不到該項轉人工覆核。見 §2.20 |
| `issuer.<上手>.product_name.zh` ／ `en` | 名稱樣板（依上手分節，例如 `issuer.barc.product_name`；缺該上手分節時轉人工覆核） | 封面「商品中文名稱」「商品英文名稱」 | 用說明書欄位填佔位符組出預期名稱後逐字比對（§2.3）；全形／半形括號差異不算錯 |
| `issuer.<上手>.guarantor_name` | BNP：`cover`、`ch1`、`ch2` 三處各一個寫法 | 封面「保證機構之名稱及地址」、第一章「保證機構：」、第二章「保證機構」事業名稱；BNP 投資人須知寫全名處（相關機構 3）用 `cover`、寫簡稱處（警語 5 兩處、投資風險「信用風險」）用 `ch1`（2026-10-14，Issue #197） | 忽略空白、英文重音字母視為無重音後逐字相等（例：`Société Générale` = `Societe Generale`，預先組好的重音字和分解式的組合用重音都算；Yam 2026-12-03 決定，workflow #670）；沒有該上手分節的上手不核對（沒有保證機構） |
| `issuer.<上手>.guarantor_name_equivalents` | SG：`法商法國興業銀行股份有限公司Societe Generale`（投資人須知相關機構壹 2.，2026-10-14，Issue #213） | 投資人須知相關機構的保證機構名稱（只有這一處；說明書與投資人須知警語仍用 `guarantor_name` 的固定值） | 除 `cover` 的固定值外，忽略空白（與英文重音字母）後與其中之一相等也視為相符 |
| `issuer.<上手>.agent_name` | SG：`cover`、`ch2` | 封面「總代理人」、第二章總代理人事業名稱；投資人須知相關機構壹 3.（用 `cover`） | 忽略空白後逐字相等；沒有該上手分節的上手不核對 |
| `issuer.<上手>.product_type` | BNP：`股權連結結構型商品` | 封面「商品種類」 | 忽略空白後逐字相等；沒有設定的上手不核對（MS 依標的數由上手規則核對） |
| `issuer.<上手>.minimum_issue_size` | BNP：`(等值)300,000 美元` | 第四章「發行不成立之情形」的最低有效申購金額 | 忽略空白後逐字相等；沒有設定的上手不核對 |
| `issuer.<上手>.min_amount_multiples` | BNP：最低申購、最低贖回 5，最低加購、增加贖回單位 1 | 第四章各最低金額（`field.min_amounts`） | 各出處 = 參考條件表單位面額 × 倍數；沒列的出處倍數為 1（BARC、HSBC、MS 不變） |
| `currency` | 美元／美金→USD（美金是 SG Snowball 投資人須知的寫法，Yam 2026-12-03 決定為美元的別名，workflow #670）、日幣／日圓→JPY、人民幣／境外人民幣→CNH、港幣／港元→HKD、澳幣→AUD、歐元→EUR、英鎊→GBP、南非幣→ZAR（樣本看過的寫法，加上使用者同意的同義寫法）。表裡沒有的寫法（例：澳元、南非蘭特）未確認前不放：封面幣別轉人工覆核一次，其他出處寫同一個字時不重複報（2026-10-10 使用者決定；AUD、EUR、GBP、ZAR 有樣本後於 2026-10-13 加入，Issue #185） | 封面計價幣別；金額旁的幣別字（§2.4 `field.currency` 其他出處） | 不在表內的幣別轉人工覆核；金額旁的幣別字 parser 認得的寫法在 `src/fcn_checker/parsers/money.py`，新幣別兩邊都要加 |
| `currency_code_aliases` | CNH：`CNY`、`RMB`（GS `人民幣（CNY）`、DBS `人民幣(RMB)`、SG 風險揭露 `以人民幣(RMB)計值的債券`；2026-10-25，Issue #227） | 說明書與投資人須知全文「中文幣別(代碼)」 | 括號內代碼也接受的其他寫法（`standard.currency_code`，見[共用核對規則](shared-check-rules.md) §9） |
| `denomination` | USD／AUD／EUR／GBP 10,000；JPY 1,000,000；CNH／HKD／ZAR 100,000（2026-10-10 使用者提供的承作幣別表） | §6 商品面額 | 等於該幣別預設值；不等於時**轉人工審查**（客戶可要求不同面額，不直接判錯） |
| `iis.pages` | 4 | 投資人須知（Issue #124） | 頁數剛好等於設定值（比外規「不超過 5 頁」嚴格） |
| `issuer.<上手>.iis_fixed_warning_occurrences` | BARC 1、HSBC 2、MS 1（警語 1)，2026-10-09，Issue #137）、BNP 2（警語 1 與商品簡介「商品風險程度」，2026-10-14，Issue #197）、SG 1（警語一，2026-10-14，Issue #213）、Citi 1（警語 1.，2026-10-14，Issue #220）、Nomura 1（警語(一)，2026-10-15，Issue #239） | 投資人須知全文 | 固定警語（依上手版本）出現次數；沒列出的上手轉人工覆核 |

### 2.1 商品名稱樣板（BARC，依最新 5 份說明書）

- 中文：`英商巴克萊銀行{天期}個月{幣別中文}計價連結股權{記憶式}自動提前出場結構型商品（不保本）（無擔保及無保證機構）（下稱「本商品」）`
- 英文：`{天期} Months {幣別代碼} {Memory }Autocallable Equity Linked Note issued by Barclays Bank PLC (unsecured and non-guaranteed)`
- `{記憶式}`／`{Memory }` 只在記憶式商品出現。
- 中文名稱必須包含「（不保本）」；英文名稱不加 principal protection 相關字樣。
- **DACN 商品名稱樣板**（`issuer.barc.product_names.DACN`，workflow #547；參考條件表 Product 是 DACN 時用這個樣板）：和上面的 FCN 樣板同一句（5 份樣本的中英文名稱和 FCN 相同，沒有「區間」字樣）。其他審查標準和 BARC FCN 相同（[BARC DACN 核對規則](barc-dacn-check-rules.md) §3.7）。作業人員獨立標記不做（路線圖 #551 指示）。
- **FCN_Stepdown 商品名稱樣板**（`issuer.barc.product_names.FCN_Stepdown`，workflow #544；參考條件表 Product 是 FCN_Stepdown 時用這個樣板）：中文 `英商巴克萊銀行{tenor}個月{ccy_zh}計價連結股權{memory_zh}自動提前出場結構型商品（不保本）（無擔保及無保證機構）（下稱「本商品」）`，英文 `{tenor} Months {ccy} {memory_en}Autocallable Equity Linked Note issued by Barclays Bank PLC (unsecured and non-guaranteed)`；和上面的 FCN 樣板同一句（6 份樣本的中英文名稱和 FCN 相同，不能用名稱辨識 Stepdown），佔位符（`memory_zh = "記憶式"`、`memory_en = "Memory "`）與比對方式同 FCN。其他審查標準和 BARC FCN 相同（[BARC Stepdown 核對規則](barc-stepdown-check-rules.md) 檔頭、§1）。

### 2.2 HSBC 的差異（2026-10-01 確認，Issue #32）

審查通過日期、負責人、風險等級、刊印日期規則、幣別與面額預設值與 BARC 相同。不同的只有：

- **固定警語**：HSBC 版本把前 4 處「受託機構」寫成「受託或銷售機構」，第 5 處「依受託機構審核」不變，其餘逐字相同；視為正確，存於 `issuer.hsbc.fixed_warning`。同樣出現 3 次（封面警語 1、第一章 §2、第三章）。
- **允許片語**：HSBC 封面警語 7 與第三章使用法規列舉寫法「於臺灣境內受託投資、受託買賣或為投資型保單之投資標的」，片語「受託投資、受託買賣或為投資型保單」加入 `allowed_phrases`（對所有上手適用）。
- **商品名稱樣板**（`issuer.hsbc.product_name`，依 8 份樣本推得）：
  - 中文：`香港上海滙豐銀行{天期}個月{幣別中文}計價{記憶式}自動提前到期固定配息股權連結（無保證機構無擔保）（不保本）結構型商品（以下簡稱「本商品」）`
  - 英文：`{Maxi }{Daily }{Memory }Autocallable Fixed Coupon Notes (Non Guaranteed, Unsecured)`；`Maxi ` 標的數 ≥ 2、`Daily ` 提前出場每日觀察、`Memory ` 記憶式。
  - 英文名稱在 PDF 換行處常黏字，比對時忽略所有空白（`normalize_en = ["whitespace"]`）；中文括號全半形不計。
- **Super Bull 商品名稱樣板**（`issuer.hsbc.product_names."Super Bull"`，workflow #314；參考條件表 Product 是 Super Bull 時用這個樣板，其他照 `issuer.hsbc.product_name`）：中文 `香港上海滙豐銀行{天期}個月{幣別中文}計價自動提前贖回股權連結（無保證機構無擔保）（不保本）結構型商品（以下簡稱「本商品」）`（沒有 `固定配息`；新版範本把「自動提前贖回」改成「自動提前到期」，中文樣板寫成兩個的清單、任一相符就通過，workflow #606），英文 `SuperBull Notes (Non Guaranteed, Unsecured)`；英文名稱前面多的字（例：`Maxi `）不核對（看不出規則，#314 使用者確認；英文樣板開頭寫 `*`：英文只比結尾，錯訊容差註明「名稱前面多的字不核對」）；比對方式同 FCN。其他審查標準和 HSBC FCN 相同（[HSBC Super Bull 核對規則](hsbc-super-bull-check-rules.md) §3.6）。
- **BEN 商品名稱樣板**（`issuer.hsbc.product_names.BEN`，workflow #375 規格、實作另開；參考條件表 Product 是 BEN 時用這個樣板）：HSBC BEN 有兩種型態，依範本辨識出的型態選樣板（[HSBC BEN 核對規則](hsbc-ben-check-rules.md) §3.6）。作業人員獨立標記先略過，2026-10-30 使用者決定。
  - Maxi：中文 `香港上海滙豐銀行{天期}個月{幣別中文}計價紅利表現股權連結（無保證機構無擔保）（不保本）結構型商品（以下簡稱「本商品」）`，英文 `Bonus Enhanced Notes (Non Guaranteed, Unsecured)`；英文名稱前面的 `Maxi ` 不核對（比照 Super Bull，英文樣板開頭寫 `*`）。
  - Digital：中文 `香港上海滙豐銀行{天期}個月{幣別中文}計價紅利配息股權連結（無保證機構無擔保）（不保本）結構型商品（以下簡稱「本商品」）`，英文 `Reverse Convertible with Digital Coupon Notes (Non Guaranteed, Unsecured)`。
- **DACN 商品名稱樣板**（`issuer.hsbc.product_names.DACN`，workflow #644；參考條件表 Product 是 DACN 時用這個樣板）：中文 `香港上海滙豐銀行{天期}個月{幣別中文}計價{記憶式}自動提前到期區間累計配息股權連結（無保證機構無擔保）（不保本）結構型商品（以下簡稱「本商品」）`；英文 `{Maxi }{Daily }{Memory }Autocallable Floored Accrual Notes (Non Guaranteed, Unsecured)`。和 FCN 只差產品字樣（`固定配息` → `區間累計配息`、`Fixed Coupon Notes` → `Floored Accrual Notes`），佔位符與比對方式同 FCN（Maxi、Daily、記憶式依說明書推得；英文忽略空白）。2 份樣本（記憶式與非記憶式各 1）都符合。
  - 比對方式同 FCN；其他審查標準和 HSBC FCN 相同。

### 2.3 依上手解析與商品名稱佔位符（Issue #52）

核對每份說明書時，先依辨識出的上手代號取出「該上手適用的審查標準」，共用規則只用這份已解析的標準，不再各自判斷上手：

- 固定警語：有 `issuer.<上手>.fixed_warning` 就用，否則用 `risk.fixed_warning`。
- 商品名稱樣板 `issuer.<上手>.product_name`、發行機構全名 `issuer.<上手>.issuer_name`：缺該上手的值時轉人工覆核（`standard_missing`）。
- 受託機構名稱、電話（含 `phone_equivalents`）、地址（含 `address_equivalents`）：所有上手共用。範本另有名稱、地址、負責人的出處時，adapter 交出出處清單 `distributor_names_others`、`distributor_addresses_others`、`chairman_others`（每處各一筆，規則同封面與第二章；範本沒有時交 `absent`，Issue #305；目前有 BBVA 第 1 頁明細，與 Natixis 封面、第三章警語、第四章 10.、14. 的受託機構名稱，Issue #318）。

商品名稱樣板的佔位符一律由說明書欄位填入，不依上手分支：

| 佔位符 | 填入內容 |
|---|---|
| `{tenor}` | 天期月數；天期 1 個月時英文樣板緊接的 `Months` 改成單數 `Month`（`{tenor} Months`、`{tenor}Months` 都適用，只接受單數；其他天期照舊 `Months`；寫 `-Month` 的上手不受影響；2026-10-19 確認，Issue #343） |
| `{ccy_zh}`／`{ccy}` | 幣別中文／ISO 代碼 |
| `{memory_zh}`／`{memory_en}` | 記憶式時填入該上手樣板的 `memory_zh`／`memory_en`，否則空白 |
| `{maxi_zh}`／`{maxi_en}` | 標的數 ≥ 2 時填入 `maxi_zh`／`maxi_en`，否則空白 |
| `{daily_zh}`／`{daily_en}` | 提前出場每日觀察（KO D 型）時填入 `daily_zh`／`daily_en`，否則空白 |
| `{underlying_zh}`／`{underlying_en}` | 標的寫法：標的 1 檔填 `single_zh`／`single_en`、2 檔以上填 `basket_zh`／`basket_en`（兩組不同字串，不是「多檔才加前綴」；Issue #135） |
| `{autocall_zh}`／`{autocall_en}` | 第一個可提前出場期早於到期（Non-Call < 天期）時填入 `autocall_zh`／`autocall_en`，否則空白（BNP，Issue #191）；會提前出場且記憶式、樣板另有 `autocall_memory_zh`／`autocall_memory_en` 時改填它（SG 中文「（記憶式自動提前出場）」，Issue #194） |
| `{ko_observation_zh}`／`{ko_observation_en}` | 提前出場每日觀察（KO D 型）時填入 `daily_zh`／`daily_en`、每期觀察（P 型）時填入 `periodic_zh`／`periodic_en`（UBS 名稱兩種都有字樣，`{daily_*}` 在每期時是空白不夠用；Issue #279） |
| `{ki_zh}`／`{ki_en}` | 有 KI（KI 型態不是「無」）時填入 `ki_zh`／`ki_en`，否則空白（DBS 中文「及定價日觸發(歐式)」、英文「European Knock-In 」，Issue #280；UBS 中文「（含觸及下限價事件）」、英文「Kick-In Event and 」，Issue #279） |
| `{quanto_zh}`／`{quanto_en}` | 承作幣別和任一檔標的報價幣別（說明書價格旁的幣別字）不同時填入 `quanto_zh`／`quanto_en`，否則空白；幣別字讀不到或不在幣別對照時轉人工覆核（DBS「Quanto」，Issue #280） |
| `{express_zh}`／`{express_en}` | 說明書推得的第一個可提前出場期為 0（沒有 Non-Call，FCN_Express）時填入 `express_zh`／`express_en`，否則空白；提前出場排程讀不到時轉人工覆核（CA「Fixed Coupon Express Autocall Note」、HSBC「Autocallable Express Fixed Coupon Notes」的 `Express `，workflow #305、#306） |
| `{payoff_zh}`／`{payoff_en}` | BEN 的到期給付型態：說明書參與率為 0（Digital）時填入 `digital_zh`／`digital_en`，否則填 `enhanced_zh`／`enhanced_en`；參與率讀不到時轉人工覆核（HSBC「紅利表現」／「紅利配息」，workflow #375） |
| `{ccy}` 的別名 | 樣板的 `ccy_aliases`（ISO 代碼 → 名稱用的代碼）：SG 英文名稱把 CNH 寫成 CNY（Issue #194）；GS、BNP 同（BNP 境外人民幣版，Issue #345）；DBS 寫 RMB（Issue #296） |

樣板語法與比對前的正規化（`src/fcn_checker/name_template.py`，Issue #488 由四個開關改寫）：

| 寫法 | 意思 | 舊寫法（version 39 以前） |
|---|---|---|
| 樣板開頭 `*` | 名稱前面多的字不核對，只比結尾；容差說明加「名稱前面多的字不核對」 | `ignore_prefix_en = true` |
| 樣板結尾 `[…]` | 這一段可有可無；容差說明加「結尾的「…」可有可無」 | `optional_suffix_en = "…"` |
| 樣板清單 `zh = ["…", "…"]` | 同一商品有幾種範本版本的名稱（HSBC Super Bull 新舊版，workflow #606）：任一個相符就通過；都不符時錯訊列出全部預期名稱。每個樣板各自照本表語法檢查 | — |
| `normalize_zh = ["brackets"]` | 中文全形／半形括號不計（中文一律忽略空白）；不寫也是這個預設 | `normalize_brackets = true` |
| `normalize_en = ["whitespace"]` | 英文忽略所有空白與換行；不寫時連續空白視為一個 | `ignore_whitespace_en = true` |

`*`、`[`、`]` 是保留字，只能用在上表兩個位置（各最多一處、`[…]` 不能巢狀）；寫錯位置或還用舊鍵時，載入審查標準就回報設定錯誤並寫出新寫法。`[…]` 裡也可以寫佔位符，一樣會填值；天期 1 個月時 `Months` 改單數只作用在主體，不動 `[…]` 那一段。

樣板設 `single_unsupported = true` 時，標的只有 1 檔的名稱轉人工覆核（沒有樣本、寫法未知；`single_*` 可不設，DBS，Issue #280）。樣板出現上表以外的佔位符，或用了 `{underlying_*}` 卻沒設定 `single_*`（`single_unsupported` 時免設）／`basket_*` 時，載入審查標準就回報設定錯誤（`config_invalid`，整批不核對），不會在核對途中才出錯。`issuer.<上手>.risk_level_formats`、`issuer.<上手>.fixed_warning_openings`、`issuer_name_ignore` 寫法有誤時同樣在載入時回報。

### 2.4 各上手共用的出處規則（Issue #55）

下列規則在 `rules/review_standard.py` 只實作一次，所有上手共用，語意與 rule_id 採 BARC 版本。各上手只用標準欄位交出該規則涵蓋的出處清單（`standard_fields.Occurrence`），每處出處各產生一筆結果：

| rule_id | 規則 | 出處清單（標準欄位） |
|---|---|---|
| `doc.denomination` | 面額 = 該幣別的 `denomination` 預設值，不同時轉人工覆核（`denomination_non_default`） | `denomination` |
| `field.min_amounts` | 各最低金額 = 參考條件表「單位面額」× 該出處的倍數（`issuer.<上手>.min_amount_multiples`，沒設定為 1；讀參考條件表，所以放在 `rules/reference.py`；2026-10-02 使用者決定、2026-10-13 加倍數） | `min_amounts`：BARC 最低申購、最低贖回；HSBC 最低交易、最低申購、最低加購；MS 第四章四個；BNP 第四章四個（申購、贖回 5 倍） |
| `field.currency`（其他出處） | 金額旁的幣別字與承作幣別的其他出處 = 參考條件表「承作幣別」（中文幣別依 `currency` 對照；寫法不在對照表時只由封面那筆報，和封面寫同一個字的出處不重複）；表上承作幣別空白或格式不對時只由封面那筆報。**商品幣別不必等於標的幣別**（FCN 高度客製化，例：連結日股、美元計價；連結美股、人民幣計價，2026-10-10 使用者決定，Issue #170）：承作幣別只影響面額、配息、本金這類金額，執行價、收盤價、觸及不保本價格等股價跟著標的走，股價與含「股」的實物交割算式所在的行整行不列入出處（同一行的商品幣別金額也不核對）。關鍵字落在上一行（算式說明在上一行、數字在下一行）或被換行拆開（`收盤價`／`格小於…`）時，看同一句裡金額前面的文字（到上一個「。，；：」或上一個算式結束為止），同樣不列入，但算式的結果（`=` 後面、後面不再接運算，例：以承作幣別支付的剩餘金額、到期贖回價值）仍列入，同一句裡不在 `=` 後面的金額不列入（已知限制：一句跨多行都沒有標點、前面又出現股價字眼時，後面的配息、本金也不列入；現有樣本都有標點，2026-10-12 使用者決定暫不收緊）；匯率寫法（`1 日圓 = 美元 0.006`）是兩種幣別的換算，不列入（2026-10-12，Issue #179）；情境試算每個情境一筆，列出該情境裡幣別不符的金額。parser 只認得 `parsers/money.py` 列的幣別寫法，寫法不在清單時那一處是「抓不到」轉人工覆核 | `currency_others`：BARC §6 面額、第四章最低申購／最低贖回金額、§16 情境假設面額、§16 (i)～(iii) 各情境；MS 第一章 §6 面額、第四章 §4、§8 四個最低金額、§18 假設總投資金額、§18 各情境（較差情境的收盤價、執行價不算）；HSBC §6 面額、§7 最低交易金額、第四章最低申購／加購金額、§18 情境假設與各情境（執行價、觸及不保本價格不算；§12 價格表幣別格跟著標的走，不核對，取代 Issue #167）；投資人須知：BARC 每單位商品面額、最低申購金額，HSBC 每單位面額，BNP 商品面額、最低申購金額 |
| `doc.subscription_start_date` | 受理申購日 ≤ 交易日（2026-10-15，#254） | `subscription_dates`：BARC 開始受理日；HSBC 開始受理日、申購結束受理日 |
| `doc.print_date` | 交易日（含）≤ 刊印日期 < 發行日（不含）；發行日取同一份文件（2026-10-15，#254）。說明書同一種刊印日期寫了好幾處時，第 2 處起另須等於第一處（封面或第 1 頁；Issue #227） | `print_dates`：BARC 一個；HSBC 封面與第三章警語 (9) 的參考性審閱版、最終版各兩處 |
| `standard.redemption_start` | 開始受理贖回日期寫文字時，須以 `issuer.<上手>.redemption_start_wordings` 列出的寫法之一開頭（說明書與投資人須知；Issue #227，見[共用核對規則](shared-check-rules.md) §6.2）；寫日期的上手（MS、Citi、BBVA）不設，日期另由 `doc.redemption_start_date` 核對 = 發行日的次一臺北營業日 | 全文的「開始受理贖回日期：」標籤（不經出處清單） |
| `standard.currency_code` | 全文每一處「中文幣別(代碼)」的代碼 = `currency` 對到的 ISO 代碼或 `currency_code_aliases`；說明書與投資人須知各一筆（Issue #227） | 全文（不經上手交出） |
| `standard.underlying_currency` | 價格表每一列的幣別 = 交易所假日表（`config/exchange_holidays.toml`）依彭博交易所碼對到的市場 `currency`；說明書與投資人須知各一筆（Issue #227） | `underlying_prices`（`PriceRow.currency`） |

**刊印日期與受理申購日（2026-10-15 確認，Issue #254）**：

OOS 中 HSBC 週五交易、下週一刊印，以及受理申購從交易日前幾天開始的說明書被判錯，作業人員決定放寬（所有上手）：

- **刊印日期**（`doc.print_date`）：交易日（含）≤ 刊印日期 < 發行日（不含）。發行日取同一份文件（說明書或投資人須知）的發行日，讀不到時轉人工覆核。取代原本的「交易日當天到 +1 個日曆日」（設定 `dates.print_date_max_days_after_trade` 已移除）。
- **受理申購日**（`doc.subscription_start_date`）：每個出處（開始、結束）不晚於交易日即可，取代原本的「= 交易日」。

### 2.5 審查通過日期依交易日核對（Issue #120）

受託或銷售機構約每半年重新審查一次（時間不固定），每次產生新的審查通過日期；歷次日期都保留在 `distributor.approval_dates`。

- 預期值 = 清單中交易日當天或之前最近一次的日期；說明書日期不同即判不一致。交易日在新日期之後仍印舊日期也判不一致，不設寬限期（上手沿用舊範本正是要抓出的情況；確認可接受時用人工放行）。
- 讀不到交易日（`trade_date_unavailable`），或交易日早於清單中最早的日期（`approval_date_not_configured`）：轉人工覆核。
- 清單至少一筆、只能放日期、不能重複，否則設定檔載入失敗。
- 維護：在 FCN Workflow 視窗「維護」→「審查通過日期…」新增晚於最新一筆的日期，或修改／刪除最新一筆；較早的日期不能在 PANEL 修改。存檔時自動 `version` + 1、`effective_date` 改為當天，其餘內容與註解不動。改完提交到 main。
- 不做審查到期提醒（重新審查時間不固定）。固定風險警語與商品名稱樣板只保留目前版本，不依交易日保留歷史。

### 2.6 MS 的差異（2026-10-08 確認，Issue #132；Issue #135 實作）

細節見 [MS 核對規則](ms-check-rules.md) §3.2、§3.6。審查通過日期、負責人、風險等級、受託機構名稱與地址、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.ms.fixed_warning`）：現行版本去掉【】，結尾沒有句號；第一章 §2 開頭寫成「本商品風險程度為RR4。」（少「等級」）也視為正確（`issuer.ms.fixed_warning_openings`）。出現 3 次。
- **風險等級**（`issuer.ms.risk_level_formats`）：沒有【】，以「風險程度等級為RRn」「風險程度為RRn」「歸類為RRn」找出每一處。
- **商品名稱樣板**（`issuer.ms.product_name`）：中文 `英商摩根士丹利發行{天期}個月期{幣別中文}計價連結{標的寫法}固定配息{記憶式}結構型商品(無保證機構)(無擔保)(不保本)(下稱「本商品」)`，英文 `Morgan Stanley & Co. International Plc issuance of {天期} Months {幣別代碼} Fixed Coupon Notes linked to {標的寫法} (non-guaranteed)(unsecured)(non-principal protected)`。標的寫法依 1 檔／多檔是兩組不同字串，用佔位符 `{underlying_zh}`／`{underlying_en}`（§2.3）。
- **BEN 商品名稱樣板**（`issuer.ms.product_names.BEN`，workflow #376；參考條件表 Product 是 BEN 時用這個樣板）：MS BEN 有兩種型態，依範本辨識出的型態選樣板（[MS BEN 核對規則](ms-ben-check-rules.md) §3.6）；lookback 不改名稱。作業人員獨立標記先略過，2026-10-30 使用者決定。
  - 一般 BEN：中文 `英商摩根士丹利發行{天期}個月期{幣別中文}計價連結{標的寫法}紅利表現結構型商品(無保證機構)(無擔保)(不保本)(下稱「本商品」)`，英文 `Morgan Stanley & Co. International Plc issuance of {天期} Months {幣別代碼} Bonus Enhanced Notes linked to {標的寫法} (non-guaranteed)(unsecured)(non-principal protected)`。
  - Digital：中文 `英商摩根士丹利發行{天期}個月期{幣別中文}計價連結{標的寫法}結構型商品(無保證機構)(無擔保)(不保本)(下稱「本商品」)`（沒有產品字樣），英文 `… {幣別代碼} Equity Linked Notes linked to {標的寫法} (non-guaranteed)(unsecured)(non-principal protected)`；名稱太通用，還要範本辨識的 Digital 條件都成立才用（2026-11-02 使用者確認（BEN-376-03），詳見本機疑慮記錄）。
  - 標的寫法佔位符、1 個月單數 `Month` 與比對方式同 MS FCN；其他審查標準和 MS FCN 相同。
- **DACN 商品名稱樣板**（`issuer.ms.product_names.DACN`，workflow #550；參考條件表 Product 是 DACN 時用這個樣板）：中文 `英商摩根士丹利發行{tenor}個月期{ccy_zh}計價連結{underlying_zh}區間累積配息{memory_zh}結構型商品(無保證機構)(無擔保)(不保本)(下稱「本商品」)`，英文 `Morgan Stanley & Co. International Plc issuance of {tenor} Months {ccy} Autocallable Range Accrual Notes linked to {underlying_en} (non-guaranteed)(unsecured)(non-principal protected)`；和 FCN 樣板只差產品字樣，標的寫法、記憶式字樣與比對方式同 FCN；2 份樣本都符合。其他審查標準和 MS FCN 相同（[MS DACN 核對規則](ms-dacn-check-rules.md) §3.6）。作業人員獨立標記不做（路線圖 #551）。
- **發行機構全名**（`issuer.ms.issuer_name`）：英商摩根士丹利國際股份有限公司(Morgan Stanley & Co. International Plc.)；第二章寫法沒有括號與英文結尾句點，比對時忽略（`issuer.ms.issuer_name_ignore`）；第一章 §3 只寫中文，只比中文。
- **受託機構電話**：封面寫 `+886 2 5556 1313`，`phone_equivalents` 加這個寫法。
- **受託機構地址**：第二章「◎ 營業所在地」寫 `台北市民生東路三段158號6樓`（少「松山區」），2026-10-09 確認視為正確，`address_equivalents` 加這個寫法。
- **受理申購日**：MS 範本沒有；改由 MS 專屬規則核對開始受理贖回日期。
- 審查通過日期只以 2026 年後的文件為準，不為 2025 年的舊審查日期加清單。

### 2.7 BNP 的差異（2026-10-13 確認，Issue #189；Issue #191 實作）

細節見 [BNP 核對規則](bnp-check-rules.md) §3.2、§3.6。審查通過日期（含月份補零的寫法）、負責人、風險等級值、受託機構名稱、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.bnp.fixed_warning`）：現行版本的 `【RR4】` 改為 `[RR4]`（半形方括號）、`【證券交易所交易證券】` 去掉【】、沒有 `*`；結尾有句號。出現 3 次（封面警語 (1)、第一章 §2、第三章 §6(1)）。固定警語只算 (1) 段，(2)～(9) 不核對。
- **風險等級**（`issuer.bnp.risk_level_formats`）：`風險程度等級為[RRn]`、`歸類為[RRn]`。
- **商品名稱樣板**（`issuer.bnp.product_name`）：中文 `法國巴黎銀行{天期}個月期{幣別中文}計價固定配息{自動提前贖回}連結{單一|一籃子}股票/交易所買賣基金結構型商品(不保本)(無擔保)`，英文 `{天期} Months {幣別代碼} Fixed Coupon {Early Redeemable }Note linked to {a Single Share/ETI|a Basket of Shares/ETIs} issued by BNP Paribas Issuance B.V. (unsecured)`。標的寫法用 `{underlying_zh}`／`{underlying_en}`；「自動提前贖回／Early Redeemable」只在 Non-Call < 天期時出現，用佔位符 `{autocall_zh}`／`{autocall_en}`（§2.3）。沒有記憶式字樣。
- **Super Bull 商品名稱樣板**（`issuer.bnp.product_names."Super Bull"`，workflow #311；參考條件表 Product 是 Super Bull 時用這個樣板，其他照 `issuer.bnp.product_name`）：中文 `法國巴黎銀行{天期}個月期{幣別中文}計價自動提前贖回連結{單一|一籃子}股票/交易所買賣基金結構型商品(不保本)(無擔保)`（沒有 `固定配息`），英文 `{天期} Months {幣別代碼} Super Bull Early Redeemable Note linked to {a Single Share/ETI|a Basket of Shares/ETIs} issued by BNP Paribas Issuance B.V. (unsecured)`；比對方式同 FCN。其他審查標準和 BNP FCN 相同（[BNP Super Bull 核對規則](bnp-super-bull-check-rules.md) §3.6）。
- **DACN 商品名稱樣板**（`issuer.bnp.product_names.DACN`，workflow #548；參考條件表 Product 是 DACN 時用這個樣板）：中文 `法國巴黎銀行{天期}個月期{幣別中文}計價{自動提前贖回}連結{單一|一籃子}股票/交易所買賣基金結構型商品(不保本)(無擔保)`（沒有 `固定配息`，和 Super Bull 中文同一句），英文 `{天期} Months {幣別代碼} Daily Accrual {Early Redeemable }Note linked to {a Single Share/ETI|a Basket of Shares/ETIs} issued by BNP Paribas Issuance B.V. (unsecured)`；佔位符與比對方式同 FCN。其他審查標準和 BNP FCN 相同（[BNP DACN 核對規則](bnp-dacn-check-rules.md) §3.8）。作業人員獨立標記不做（路線圖 #551 指示）。
- **FCN_Stepdown 商品名稱樣板**（`issuer.bnp.product_names.FCN_Stepdown`，workflow #642；參考條件表 Product 是 FCN_Stepdown 時用這個樣板）：中文 `法國巴黎銀行{tenor}個月期{ccy_zh}計價固定配息{autocall_zh}連結{underlying_zh}股票/交易所買賣基金結構型商品(不保本)(無擔保)`，英文 `{tenor} Months {ccy} Fixed Coupon {autocall_en}Note linked to {underlying_en} issued by BNP Paribas Issuance B.V. (unsecured)`；和 FCN 樣板同一句（1 份樣本的名稱和 FCN 相同，不能用名稱辨識 Stepdown），標的寫法、`{autocall_*}`、`ccy_aliases = { CNH = "CNY" }` 與比對方式同 FCN。其他審查標準和 BNP FCN 相同（[BNP Stepdown 核對規則](bnp-stepdown-check-rules.md) 檔頭、§1）。
- **發行機構全名**（`issuer.bnp.issuer_name`）：`BNP Paribas Issuance B.V.`（只有英文法人名）；封面 5、第一章 §3、第二章 §1(1) 三處寫法相同。
- **保證機構名稱**（BNP 特有，新增 `issuer.bnp.guarantor_name`）：封面 11 `法商法國巴黎銀行股份有限公司 (BNP Paribas)`、第一章 §3 `法國巴黎銀行`、第二章 §2(1) `法國巴黎銀行 (BNP Paribas)`，三處各自固定；地址不核對。
- **商品種類**：封面 4 固定 `股權連結結構型商品`，不隨標的數改變（MS 依標的數）。
- **最低金額倍數**（BNP 專屬，2026-10-13 使用者確認）：最低申購金額、最低贖回金額 = 5 × 單位面額；最低加購金額、增加贖回單位 = 單位面額（`issuer.bnp.min_amount_multiples`，共用 `field.min_amounts` 依出處乘上倍數）。
- **發行不成立門檻**：第四章 §7 `(等值)300,000 美元` 為固定值（`issuer.bnp.minimum_issue_size`，2026-10-13 確認納入）。
- **保證機構名稱**與**商品種類**分別放在 `issuer.bnp.guarantor_name`、`issuer.bnp.product_type`（上表）。
- **受託機構電話**：封面與第四章 §16 寫 `+886 (2) 5556 1313`，`phone_equivalents` 加這個寫法。
- **受託機構地址**：封面與第二章寫 `臺北市105 民生東路三段158 號6 樓`（「臺」、郵遞區號、沒有「松山區」），`address_equivalents` 加 `臺北市105民生東路三段158號6樓`。
- **幣別對照**：加 `英鎊 = GBP`（BNP 樣本已確認中文寫法）。
- 總代理人、基本公開說明書日期（只做文件內一致）不核對。受託機構設立日期原本不核對，2026-10-25 起由共用規則核對（§2.20，Issue #226）。

### 2.8 SG 的差異（2026-10-13 確認，Issue #192；已實作 Issue #194）

細節見 [SG 核對規則](sg-check-rules.md) §3.2、§3.6。實作新增的設定鍵：`issuer.<上手>.fixed_warning_variants`（固定警語的其他完整寫法，每處都算一次）、`issuer.<上手>.agent_name`（總代理人名稱，出處 cover／ch2）、`distributor.name_equivalents`（受託機構名稱等價寫法）、`issuer.<上手>.min_amount_multiples.<出處>` 可寫成依幣別的表、`issuer.<上手>.product_name` 的 `autocall_memory_zh`／`autocall_memory_en` 與 `ccy_aliases`。審查通過日期（含月份補零的寫法）、負責人、風險等級值、受託機構電話、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.sg.fixed_warning`）：= MS 版本（無【】、有 `*`）加結尾句號。出現 3 次（封面警語一、第一章 §2、第三章 §5 一）。第一章 §2 的風險等級寫 `[RR4]`（半形方括號），封面與第三章寫 `RR4`：比對前把方括號寫法正規化，不得因此判不一致。固定警語只算警語一段，二～十不核對；警語七「為於／於中華民國境內受託買賣」兩種都允許。
- **風險等級**（`issuer.sg.risk_level_formats`）：`風險程度等級為RRn`、`歸類為RRn`、`風險程度等級為[RRn]`、`歸類為[RRn]`。
- **商品名稱樣板**（`issuer.sg.product_name`）：中文 `SG ISSUER {幣別中文}計價{天期}個月固定配息{autocall_zh}股權連結結構型商品（不保本及無擔保）`，英文 `SG ISSUER {幣別代碼} {天期}-month {Memory }{Autocallable }Fixed Coupon Equity Linked Notes (Non Principal Guaranteed and Unsecured)`。`{autocall_zh}` 為三值：記憶式 `（記憶式自動提前出場）`、非記憶式有自動提前出場 `可自動提前出場`、無自動提前出場空白（BNP `{autocall_*}` 佔位符的延伸，實作時加入 §2.3 表）；英文 `{memory_en}` = `Memory `、`{autocall_en}` = `Autocallable `。沒有單一／一籃子字樣。幣別代碼 CNH 在英文名稱寫 `CNY`。比對時中文忽略空白與全形括號。
- **DACN 商品名稱樣板**（`issuer.sg.product_names.DACN`，workflow #369 已實作；參考條件表 Product 是 DACN 時用這個樣板，其他照 `issuer.sg.product_name`）：中文 `SG ISSUER {幣別中文}計價{天期}個月區間累積配息{autocall_zh}股權連結結構型商品（不保本及無擔保）`（`固定配息` 改成 `區間累積配息`）；英文 `SG ISSUER {幣別代碼} {天期}-month {Memory }{Autocallable }Range Accrual Equity Linked Notes (Non Principal Guaranteed and Unsecured)`（`Fixed Coupon` 改成 `Range Accrual`）；`{autocall_*}`、`{memory_en}`、幣別代碼與比對方式同 FCN 樣板。其他審查標準和 SG FCN 相同（[SG DACN 核對規則](sg-dacn-check-rules.md) §3.7）。作業人員獨立標記先略過，2026-10-30 使用者決定。
- **BEN 商品名稱樣板**（`issuer.sg.product_names.BEN`，workflow #637；參考條件表 Product 是 BEN 時用這個樣板）：中文 `SG ISSUER {幣別中文}計價{天期}個月股權連結結構型商品（不保本及無擔保）`（沒有 `固定配息`）；英文 `SG ISSUER {幣別代碼} {天期}-month Equity Linked Notes (Non Principal Guaranteed and Unsecured)`（沒有 `Fixed Coupon`）；沒有自動提前出場與記憶式字樣（`memory_*` 空白）。境外人民幣樣本英文寫 `CNH`，照寫（沒有 `CNY` 別名，待 Yam 確認）。其他審查標準和 SG FCN 相同（[SG BEN 核對規則](sg-ben-check-rules.md) §3.5）。開發者與作業人員的螢光標記都先略過、以 AGENT 標記為準（待 Yam 確認）。
- **Snowball 商品名稱樣板**（`issuer.sg.product_names.Snowball`，workflow #667；參考條件表 Product 是 Snowball 時用這個樣板）：中文 `SG ISSUER {幣別中文}計價{天期}個月{autocall_zh}股權連結結構型商品（不保本及無擔保）`（沒有 `固定配息`；樣本是記憶式 `（記憶式自動提前出場）`）；英文 `SG ISSUER {幣別代碼} {天期}-month {Memory }{Autocallable }Basket of Equity Linked Notes (Non Principal Guaranteed and Unsecured)`（`Fixed Coupon` 改成 `Basket of`）。其他審查標準和 SG FCN 相同（[SG Snowball 核對規則](sg-snowball-check-rules.md) §3.4）。由 2 份樣本推得、開發者與作業人員的螢光標記都先略過、以 AGENT 標記為準（Yam 2026-12-03 決定維持，workflow #670）。
- **發行機構全名**（`issuer.sg.issuer_name`）：`SG ISSUER`（只有英文法人名）；封面與第二章 §1(1) 兩處相同，第一章沒有出處（`issuer_name_ch1` 交 `absent`）。
- **保證機構名稱**（SG 特有，`issuer.sg.guarantor_name`，一個值）：封面、第一章 §3、第二章 §2(1) 皆 `法商法國興業銀行股份有限公司(Societe Generale)`；地址電話不核對。
- **總代理人名稱**（SG 特有，`issuer.sg.agent_name`）：封面、第二章 §3(1) 皆 `法商法國興業銀行股份有限公司台北分行`；地址電話、負責人不核對。
- **商品種類**：封面固定 `股權連結結構型債券`（寫「債券」；不隨標的數改變）。
- **最低申購金額倍數**（SG 專屬，依幣別，2026-10-13 使用者確認）：USD 10 × 單位面額、JPY／CNH 1 × 單位面額（其他幣別沒有樣本，轉人工覆核）；最低加購金額、最低贖回金額 = 單位面額。
- **受託機構名稱**：第二章 §3(4) 寫簡稱 `玉山證券` → 加名稱等價寫法。
- **受託機構地址**：封面寫 `台北市松山區民生東路3段158號6樓`（阿拉伯數字「3段」）→ `address_equivalents` 加入；第二章寫 `三段` 與現行值相同。
- **配息率**：= 年利率 ÷ 12，固定四捨五入 4 位（JPY 也 4 位）；情境配息金額 2 位。
- 發行不成立門檻、發行機構／總代理人／保證機構地址電話、基本公開說明書日期、參考條件表「期初定價」欄不核對。
- **投資人須知**（2026-10-14 確認並實作，Issue #213）：固定警語只在警語一出現 1 次（`issuer.sg.iis_fixed_warning_occurrences = 1`）；風險等級沒有 `[RRn]` 寫法；保證機構名稱在警語五 = `issuer.sg.guarantor_name`，相關機構壹 2. 寫 `法商法國興業銀行股份有限公司Societe Generale`（英文名沒有括號）視為等價寫法；總代理人只核對相關機構壹 3. 全名；受託機構簡稱 `玉山證券`、地址「3段」沿用上面的等價寫法。細節見[投資人須知核對規則](iis-check-rules.md) §3。

### 2.9 Citi 的差異（2026-10-14 確認，Issue #220；已實作）

細節見 [Citi 核對規則](citi-check-rules.md) §3.2、§3.6。審查通過日期、負責人、風險等級（預設【RRn】寫法）、受託機構名稱與地址、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.citi.fixed_warning`）：Citi 商品 **OSU 客戶不能承作**，Citi 版本沒有 OSU 客戶段，屬特例、視為正確（2026-10-14 確認）。其餘差異：`【證券交易所交易證券】` 無【】、`在綜合評量` 寫 `再綜合評量`、`受託機構受託買賣…審查管理辦法` 寫 `受託機構或銷售機構受託買賣…`、`受託機構將風險等級區分`／`由受託機構釐定` 寫 `受託或銷售機構`；結尾 `…投資本商品之專業投資人(專業投資人以下簡稱「投資人」)。`。說明書出現 3 次（封面 1.、第一章 §2、第三章 §4(1)）；投資人須知 1 次（`issuer.citi.iis_fixed_warning_occurrences = 1`）。
- **禁用語允許片語**（`wording.allowed_phrases`，所有上手生效）：加入「受託投資、受託買賣之投資標的」（警語 7.）、「受託投資或銷售本商品」（投資人須知警語 9.）。當時片語刻意寫窄，未連帶允許 CA 的其他寫法；CA 導入後已另加入 5 個允許片語（§2.15，Issue #274）。現行以 `wording.allowed_phrases` 為準。
- **商品名稱樣板**（`issuer.citi.product_name`）：中文 `CGMHI {天期} 個月{幣別中文}計價{autocall_zh}連結{underlying_zh}並由花旗集團保證之固定配息結構型商品(無擔保) (不保本)（下稱「本商品」）`，`autocall_memory_zh = "(記憶式自動提前出場)"`、`autocall_zh = "(自動提前出場)"`（無自動提前出場空白）、`single_zh = "單一連結標的"`、`basket_zh = "一籃子連結標的中表現最差"`；英文 `{天期}-Month {幣別代碼} Fixed Coupon {autocall_en}Note linked to {underlying_en} issued by Citigroup Global Markets Holdings Inc. and guaranteed by Citigroup Inc. (Unsecured) (Non-principal protected)`，`autocall_en = "Autocall "`（記憶式同）、`single_en = "Single Underlying"`、`basket_en = "the Worst Performing Underlying in the basket"`；CNH 英文名稱寫 `CNH`。比對時忽略空白、括號全半形。只用 §2.3 現有佔位符，不需要新機制。
- **發行機構全名**（`issuer.citi.issuer_name`）：`Citigroup Global Markets Holdings Inc.`（只有英文法人名）；封面、第一章 §3、第二章 §1(1) 三處相同；封面名稱後的 `(“CGMHI”)` 不算名稱。
- **保證機構名稱**（`issuer.citi.guarantor_name`，cover／ch1／ch2）：三處皆 `Citigroup Inc.花旗集團`；地址不核對。投資人須知警語 5. 用 cover；相關機構 2. 只寫中文 `花旗集團`，視為等價寫法（`issuer.citi.guarantor_name_equivalents = ["花旗集團"]`，2026-10-14 確認）。
- **總代理人名稱**（`issuer.citi.agent_name`，cover／ch2）：`花旗環球證券股份有限公司`；地址電話、負責人不核對。
- **商品種類**（`issuer.citi.product_type`）：`連結股權結構型商品`，不隨標的數改變。
- **發行不成立門檻**（`issuer.citi.minimum_issue_size`）：第四章 §7 `等值30 萬美元`（JPY、CNH 商品也寫美元；2026-10-14 確認納入）。
- **最低金額倍數**：最低申購、最低加購、最低贖回都 = 單位面額（不需要 `issuer.citi.min_amount_multiples`）。
- **受託機構電話**：封面寫 `(+886)2-5556-1313` → `phone_equivalents` 加入。
- **配息率**：= 年利率 ÷ 12 四捨五入 4 位，文件可能去尾零（`0.375%`），比數值。
- 發行機構／保證機構／總代理人地址電話、情境分析算式不核對。

### 2.10 JPM 的差異（2026-10-15 確認，Issue #233；已實作）

細節見 [JPM 核對規則](jpm-check-rules.md) §3.2、§3.6。審查通過日期、負責人、受託機構名稱與電話（`+886 2 5556 1313` 已在 `phone_equivalents`）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.jpm.fixed_warning`，2026-10-15 確認視為正確）：`【RR4】`、`【證券交易所交易證券】` 無【】；4 處 `受託機構` 寫 `受託或銷售機構`；OSU 段改寫成 `…投資本商品之專業投資人(包括OSU客戶)以下稱「投資人」)。`（括號不成對，照原文）；結尾多一句 `本商品風險等級(Product Risk Rating)由受託機構釐定及提供，發行機構及總代理人不對此評級之準確性負任何責任。`。說明書出現 3 次（封面 1.、第 I 部分第 2 項、第 III 部分 6.(1)）；投資人須知 1 次（`issuer.jpm.iis_fixed_warning_occurrences = 1`）。
- **風險等級寫法**（`issuer.jpm.risk_level_formats`）：沒有【】，寫在 `風險程度等級為`、`歸類為` 之後（同 MS 的無括號寫法）。
- **禁用語允許片語**（`wording.allowed_phrases`，所有上手生效）：加入「受託投資/受託買賣」（警語 7.，說明書 2 次、投資人須知 1 次）。本機全部樣本只有 JPM 有這個寫法，其他上手結果不變。
- **商品名稱樣板**（`issuer.jpm.product_name`）：中文 `摩根大通{天期}個月{幣別中文}計價連結股權固定配息可自動提前出場結構型商品(無擔保)(不保本)(下稱「本商品」)`；英文 `JPMorgan {天期}Months {幣別代碼} Link to Equity Securities Callable Fixed Coupon Note (Unsecured)(Non-Principal Protected)`。**不分記憶式、KI、標的數**，不用 `{autocall_*}`、`{underlying_*}` 佔位符；英文忽略空白比對（`normalize_en = ["whitespace"]`）。
- **DACN 商品名稱樣板**（`issuer.jpm.product_names.DACN`，workflow #643；參考條件表 Product 是 DACN 時用這個樣板）：中文 `摩根大通{天期}個月{幣別中文}計價連結股權區間配息可自動提前出場結構型商品(無擔保)(不保本)`；英文 `JPMorgan {天期}Months {幣別代碼} Link to Equity Securities Callable Range Accrual Coupon Note (Unsecured)(Non-Principal Protected)`。和 FCN 只差產品字樣（`固定配息` → `區間配息`、`Fixed Coupon` → `Range Accrual Coupon`），其他同 FCN（不分記憶式、KI、標的數；英文忽略空白比對，樣本有 `6 Months` 帶空白的寫法）。
- **發行機構全名**（`issuer.jpm.issuer_name`）：`荷蘭商J.P. Morgan Structured Products B.V.`；封面（`發行機構註冊地：` 句內）、第 II 部分 1.(1) 兩處相同；第 I 部分沒有出處。JPM 目前只有這一個發行主體（2026-10-15 確認）。
- **保證機構名稱**（`issuer.jpm.guarantor_name`）：cover、ch2 = `美商摩根大通銀行股份有限公司(JPMorgan Chase Bank, N.A.)`；ch1（第 I 部分第 3 項簡稱）= `美商摩根大通銀行股份有限公司`；地址不核對。投資人須知相關機構 2. 用 cover、警語 5. 用 ch1。
- **總代理人名稱**（`issuer.jpm.agent_name`，cover／ch2）：`美商摩根大通銀行股份有限公司台北分公司`；地址電話、負責人不核對。
- **商品種類**（`issuer.jpm.product_type`）：`股權連結結構型商品`，不隨標的數改變（同 BNP）。
- **發行不成立門檻**：範本沒有金額門檻（只寫保證機構信用評等條件），不設 `issuer.jpm.minimum_issue_size`。
- **最低金額倍數**：最低申購、最低加購、最低贖回都 = 單位面額（不需要 `issuer.jpm.min_amount_multiples`）。
- **受託機構地址**：封面、第 II 部分 3.(3)、投資人須知一、4. 結尾的 `(營業活動所在地)` 不屬於地址（同 HSBC、MS），去掉後 = `distributor.address`。
- **受理申購日期**：只有開始受理申購日期 1 處（≤ 交易日）。
- **年利率**：說明書只寫 `每單位面額 x Y% x 1/12`，沒有月配息率，不做月配息率推算。
- 發行機構／保證機構／總代理人地址電話、情境分析算式不核對。

### 2.11 Nomura 的差異（2026-10-15 確認並實作，Issue #239）

細節見 [Nomura 核對規則](nomura-check-rules.md) §3.2、§3.6。負責人、受託機構名稱、電話（`+886 2 5556 1313` 已在 `phone_equivalents`）與地址（`台北市民生東路三段158號6樓` 已在 `address_equivalents`）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **審查通過日期**（`distributor.approval_dates`，所有上手生效）：加入 **2025-06-24**（2026-10-15 作業人員確認是受託機構真實的歷次審查日期；Nomura 2025 年的兩份樣本寫這一天）。比現有最早一筆早，PANEL 只能加較晚的日期，所以直接改設定檔。交易日早於 2025-12-18 的既有上手樣本從「轉人工覆核（`approval_date_not_configured`）」改成和 2025-06-24 比：本機其他上手樣本只有 2 份結果改變（SG、MS 各 1 份 2025 年下半年交易、寫 2025-06-24 的說明書，由轉人工覆核改為通過），其餘不變。
- **固定警語**（`issuer.nomura.fixed_warning`，2026-10-15 確認視為正確）：= SG 版本（無【】、有「*」、結尾有句號）。說明書只出現 **2 次**（封面(一)、第三章 6.(1)；第一章第 2 項只寫等級）——新增上手別的說明書次數設定 `issuer.nomura.fixed_warning_occurrences = 2`（沒列出的上手沿用 `fixed_warning_occurrences = 3`）；投資人須知 1 次（`issuer.nomura.iis_fixed_warning_occurrences = 1`）。
- **風險等級寫法**（`issuer.nomura.risk_level_formats`）：沒有【】，寫在 `風險程度等級為`、`歸類為` 之後；另有 `商品風險程度：RR4`（說明書第一章第 2 項）、`本商品風險程度：RR4`（投資人須知第二 3.）。
- **商品名稱樣板**（`issuer.nomura.product_name`）：中文 `Nomura International Funding Pte. Ltd.發行{天期}個月{幣別中文}計價固定配息({記憶式}自動提前出場){標的}結構型商品(無擔保)`（`memory_zh = "記憶式"`；`single_zh = "股票連結"`、`basket_zh = "連結一籃子股票"`）；英文 `{天期}-Month {幣別代碼} Autocall Fixed Coupon Notes {記憶式}linked to {標的} issued by Nomura International Funding Pte. Ltd. (unsecured)`（`memory_en = "with Memory Knock-Out "`；`single_en = "a Single Stock"`、`basket_en = "a basket of stocks"`）。不分 KI、Non-Call；英文忽略空白比對（`normalize_en = ["whitespace"]`）。封面名稱後的 `(ISIN No. … / TDCC…)` 不屬於名稱。
- **DACN 商品名稱樣板**（`issuer.nomura.product_names.DACN`，workflow #368 已實作；參考條件表 Product 是 DACN 時用這個樣板，其他照 `issuer.nomura.product_name`）：中文 `Nomura International Funding Pte. Ltd.發行{天期}個月{幣別中文}計價每日計息({記憶式}自動提前出場){標的}結構型商品(無擔保)`（`固定配息` 改成 `每日計息`）；英文 `{天期}-Month {幣別代碼} Autocall Daily Range Accrual Notes {記憶式}linked to {標的} issued by Nomura International Funding Pte. Ltd. (unsecured)`；記憶式、標的的寫法與比對方式同 FCN 樣板。其他審查標準和 Nomura FCN 相同（[Nomura DACN 核對規則](nomura-dacn-check-rules.md) §3.7）。作業人員獨立標記先略過，2026-10-30 使用者決定。
- **發行機構全名**（`issuer.nomura.issuer_name`）：`Nomura International Funding Pte. Ltd.`（只有英文名）；封面、第二章 1.(1) 兩處相同；第一章沒有出處。Nomura 目前只有這一個發行主體（2026-10-15 確認）。
- **保證機構名稱**（`issuer.nomura.guarantor_name`）：cover = ch1 = ch2 = `Nomura Holdings, Inc.`；地址電話不核對。投資人須知第一 2. 用 cover。
- **總代理人名稱**（`issuer.nomura.agent_name`，cover／ch2）：`香港商野村國際證券有限公司台北分公司`；地址電話、負責人不核對。
- **商品種類**（`issuer.nomura.product_type`）：`連結股權之結構型債券`，不隨標的數改變。
- **發行不成立門檻**（`issuer.nomura.minimum_issue_size`）：`三十萬美元`（說明書第四章 7.、投資人須知第五 1.；AUD、JPY 商品也寫美元）。
- **最低金額倍數**：最低申購、最低加價申購、最低贖回、增加贖回單位（第四章、第一章第 16 項(1)）都 = 單位面額（不需要 `issuer.nomura.min_amount_multiples`）。
- **受託機構電話**：封面與第四章第 15 項 `受託機構聯絡方式：`（`distributor_phone_ch4`，同 BNP）；投資人須知第九 1.。
- **受理申購日期**：開始受理申購日期、接受申購截止日 2 處（≤ 交易日）。
- **配息率**：說明書條款只寫每期（每月）配息率；年利率取第 14 項情境一、二年化報酬率（和參考條件表比），每期配息率 = 年利率 ÷ 12 四捨五入到 4 位（2026-10-15 確認；2026-10-16 改方向，Issue #297）。
- 發行機構／保證機構／總代理人地址電話、情境三算式不核對。

### 2.12 禁用語特例：改版前的舊範本（2026-10-15 確認，Issue #247）

OOS 多家上手的舊範本寫「受託投資」（SG 投資人須知警語七、HSBC 投資人須知等）。作業人員 2026-10-15 已通知各上手改版，改版前的文件特例通過；2026-10-17 將截止日延至 2026-10-30（含）（Issue #338）：

- `wording.exempt_until = 2026-10-30`：**參考條件表交易日**在這天（含）以前的文件，片語以外出現禁用語時狀態為**通過**，結果說明註明「交易日 … 在 2026-10-30（含）以前，已通知上手改版，特例通過」，保留出現處數與證據。
- 說明書與投資人須知都適用；交易日由呼叫端從參考條件表傳入（審查標準規則唯一讀參考條件表的地方）。讀不到交易日時照原規則判。
- 交易日 2026-10-31 起照原規則判不一致。拿掉 `exempt_until` 即恢復一律判錯。

### 2.13 GS 的差異（2026-10-15 確認並實作，Issue #248）

細節見 [GS 核對規則](gs-check-rules.md) §3.2、§3.6。審查通過日期、負責人、風險等級（預設【RRn】寫法）、受託機構名稱與電話（`+886 2 5556 1313` 已在 `phone_equivalents`）、費率、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.gs.fixed_warning`，2026-10-15 確認視為正確）：= HSBC 版本**去掉 OSU 客戶段**——有【】、有「*」，4 處 `受託機構` 寫 `受託或銷售機構`，結尾 `…投資本商品之專業投資人(以下稱「投資人」)。`（同 Citi 沒有 OSU 段的處理）。說明書出現 3 次（第 1 頁 13.(1)、第一章第 2 項、第三章 5.(1)；沿用 `fixed_warning_occurrences = 3`）；投資人須知 1 次（`issuer.gs.iis_fixed_warning_occurrences = 1`）。
- **禁用語「受託投資」**：說明書沒有；投資人須知警語六、七有，**不加允許片語**，依參考條件表交易日 2026-10-30（含）以前特例通過（各上手共用的特例，Issue #247）。
- **商品名稱樣板**（`issuer.gs.product_name`）：中文 `{天期}個月英商高盛國際公司{幣別中文}計價固定配息{記憶式}自動提前出場股權連結結構型商品（無擔保）（不保本）`（`memory_zh = "記憶式"`）；英文 `{天期} Months {幣別代碼} {記憶式}Autocallable Fixed Coupon Equity Linked Notes by Goldman Sachs International (Unsecured) (Non-principal protected)`（`memory_en = "Memory "`；`ccy_aliases = { CNH = "CNY" }`，同 SG）。不分 KI、標的數、Non-Call；中英文都忽略空白比對。名稱後的 `（TDCC商品代號為…）`、`(TDCC Product Code: …)` 不屬於名稱。
- **DACN 商品名稱樣板**（`issuer.gs.product_names.DACN`，workflow #601；參考條件表 Product 是 DACN 時用這個樣板）：中文 `{天期}個月英商高盛國際公司{幣別中文}計價區間累計配息{記憶式}自動提前出場股權連結結構型商品（無擔保）（不保本）`；英文 `{天期} Months {幣別代碼} {Memory }Autocallable Range Accrual Equity Linked Notes by Goldman Sachs International (Unsecured) (Non-principal protected)`；記憶式字樣、CNH 別名、比對方式同 FCN（2 份說明書都符合）。其他審查標準和 GS FCN 相同（[GS DACN 核對規則](gs-dacn-check-rules.md) §3.6）。作業人員獨立標記不做（同 DACN 第一、二波）。
- **發行機構全名**（`issuer.gs.issuer_name`）：`英商高盛國際公司（Goldman Sachs International）`；第 1 頁第 7 項、第一章第 3 項、第二章 1.(1) 三處相同；投資人須知一. 1. 只寫中文，比中文部分（同 HSBC）。GS 目前只有這一個發行主體（2026-10-15 確認）。
- **保證機構（兩家）、總代理人名稱**：**不核對**（2026-10-15 確認），不設 `issuer.gs.guarantor_name`、`issuer.gs.agent_name`。
- **商品種類**（`issuer.gs.product_type`）：`股權連結結構型債券`，不隨標的數改變（同 SG）。
- **發行不成立門檻**：**不核對**（2026-10-15 確認），不設 `issuer.gs.minimum_issue_size`。
- **最低金額倍數**（`issuer.gs.min_amount_multiples`，依幣別，比照 SG）：最低申購 USD 5 × 單位面額、JPY／CNH 1 ×（其他幣別沒有樣本，轉人工覆核）；最低加購、最低贖回、增加贖回單位 = 單位面額。說明書寫**單位數**（`最低申購為N單位`、`最低贖回單位數為1單位`），parser 換算成金額。
- **發行價格**：範本沒有「發行價格」欄位，以第四章 5. `申購單位數 × 每單位面額 × 100%` 為出處（= `issue_price.pct`，不符轉人工覆核；2026-10-15 確認）。
- **受託機構地址**：第 1 頁第 10 項結尾 `(營業活動所在地)` 不屬於地址（同 HSBC、MS、JPM），去掉後 = `distributor.address`。
- **受理申購日期**：開始受理申購日期、結束受理申購日期 2 處（= 交易日）。
- **配息率**：第一章第 14 項 `指年利率X% / 12（約為Y%）`：Y = X ÷ 12 四捨五入 4 位。
- 發行機構地址電話、情境分析算式（只核對配息率、情境 1 期別、情境 4 第 1 檔價格）不核對。

### 2.14 Natixis 的差異（2026-10-15 確認並實作，Issue #261）

細節見 [Natixis 核對規則](natixis-check-rules.md) §3.2、§3.6。負責人、受託機構名稱、電話（`+886 2 5556 1313` 已在 `phone_equivalents`）與地址（`台北市民生東路三段158號6樓` 已在 `address_equivalents`）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **審查通過日期**（`distributor.approval_dates`，所有上手生效）：加入 **2024-03-20**、**2024-08-28**（2026-10-15 作業人員確認都是受託機構真實的歷次審查日期；Natixis 2024 年的樣本 NX1 寫 2024-03-20，實作比對時發現 Citi CT1 寫 2024-08-28）。比現有最早一筆（2025-06-24）早，PANEL 只能加較晚的日期，所以直接改設定檔。交易日早於 2025-06-24 的既有上手樣本從「轉人工覆核（`approval_date_not_configured`）」改成和這兩天比：本機其他上手樣本只有 Citi CT1 這一項由轉人工覆核改為通過，其餘不變。
- **固定警語**（`issuer.natixis.fixed_warning`，2026-10-15 確認視為正確）：= BNP 版本（`[RR4]`、`證券交易所交易證券` 沒有【】）在 `投資人請注意` 前加「*」；5 處都寫 `受託機構`，有 OSU 客戶段。說明書 3 次（封面警語 (1)、第一章第 2 項、第三章 5.(1)；沿用 `fixed_warning_occurrences = 3`）；投資人須知 2 次（警語 (1)、商品簡介；`issuer.natixis.iis_fixed_warning_occurrences = 2`）。新舊兩版文件（封面寫「受託機構」或「受託或銷售機構」）的固定警語相同。
- **風險等級寫法**（`issuer.natixis.risk_level_formats`）：`風險程度等級為[{level}]`、`歸類為[{level}]`（同 BNP）。
- **商品名稱樣板**（`issuer.natixis.product_name`）：中文 `法國外貿銀行{天期}個月{幣別中文}計價固定配息(自動提前到期)連結一籃子標的結構型商品(不保本、無擔保及無保證機構)`；英文 `Natixis – {天期}-Month {幣別代碼} – Autocallable Fixed Coupon Note Linked to Basket of Equities (Non-Principal Protected, Unsecured and Non-Guaranteed)`。只有天期、幣別兩個佔位符：不分標的數（單一標的也寫「一籃子」）、記憶式、KI、Non-Call；中英文都忽略空白比對。名稱後的 `(下稱「本商品」)` 不屬於名稱。第一章第 1 項與投資人須知的英文名稱寫 `Non Principal`（沒有連字號），視為一致（2026-10-15 確認）；封面寫 `Non Principal` 也視為一致（2026-11-09，workflow #531）。
- **發行機構全名**（`issuer.natixis.issuer_name`）：`法國外貿銀行`（只有中文）；封面、第一章第 3 項、第二章 1.(1)、投資人須知壹 1. 都相同。Natixis 目前只有這一個發行主體（2026-10-15 確認）。
- **DACN 商品名稱樣板**（`issuer.natixis.product_names.DACN`，workflow #371 已實作；參考條件表 Product 是 DACN 時用這個樣板，其他照 `issuer.natixis.product_name`）：中文 `法國外貿銀行{天期}個月{幣別中文}計價區間計息(自動提前到期)連結一籃子標的結構型商品(不保本、無擔保及無保證機構)`（`固定配息` 改成 `區間計息`）；英文 `Natixis – {天期}-Month {幣別代碼} – Autocallable Daily Range Accrual Note Linked to Basket of Equities (Non-Principal Protected, Unsecured and Non-Guaranteed)`（`Fixed Coupon` 改成 `Daily Range Accrual`）；佔位符與比對方式同 FCN 樣板。其他審查標準和 Natixis FCN 相同（[Natixis DACN 核對規則](natixis-dacn-check-rules.md) §3.7）。作業人員獨立標記先略過，2026-10-30 使用者決定。
- **FCN_Stepdown 商品名稱樣板**（`issuer.natixis.product_names.FCN_Stepdown`，workflow #545；參考條件表 Product 是 FCN_Stepdown 時用這個樣板）：中文 `法國外貿銀行{tenor}個月{ccy_zh}計價固定配息(自動提前到期)連結一籃子標的結構型商品(不保本、無擔保及無保證機構)`，英文 `Natixis – {tenor}-Month {ccy} – Autocallable Fixed Coupon Note Linked to Basket of Equities (Non-Principal Protected, Unsecured and Non-Guaranteed)`；和 FCN 樣板同一句（7 份樣本的名稱和 FCN 相同，不能用名稱辨識 Stepdown），佔位符與比對方式同 FCN。其他審查標準和 Natixis FCN 相同（[Natixis Stepdown 核對規則](natixis-stepdown-check-rules.md) 檔頭、§1）。
- **發行人（法國外貿銀行台北分行）、保證機構（無）**：**不核對**（2026-10-15 確認），不設 `issuer.natixis.agent_name`、`issuer.natixis.guarantor_name`。
- **商品種類**（`issuer.natixis.product_type`）：`股權連結結構型商品`（同 BNP、JPM）。
- **發行不成立門檻**：**不核對**（2026-10-15 確認），不設 `issuer.natixis.minimum_issue_size`。
- **最低金額倍數**：最低申購、累加申購、最低贖回、累加贖回（第四章 4.、8.）都 = 單位面額（不需要 `issuer.natixis.min_amount_multiples`）。
- **發行價格**：第一章第 5 項(3) `發行價格：100%`，第四章 5. 申購價金 `發行價格(100%)` 為其他出處。
- **受託機構電話**：只有封面（第二章、第四章沒有；`distributor_phone_ch4` 交 `absent`）。
- **受理申購日期**：開始受理申購日期、結束受理申購日期 2 處（= 交易日）。
- **配息率**：第一章第 13 項 `月配息率：x% (即年利率y%)`：x = y ÷ 12 四捨五入 4 位。
- 發行機構地址電話、情境分析算式（只核對情境假設、情境價格表、情境一期別）不核對。

### 2.15 CA 的差異（2026-10-15 確認並實作，Issue #274）

細節見 [CA 核對規則](ca-check-rules.md) §3.2、§3.6。審查通過日期、負責人、受託機構名稱、電話與地址（封面 `02-5556-1313`、`台北市松山區民生東路三段158號6樓` 都是標準寫法）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.ca.fixed_warning`，2026-10-15 確認視為正確）：= HSBC 版本（【RR4】、【證券交易所交易證券】、有「*」、有 OSU 客戶段），且 **5 處都寫 `受託或銷售機構`**（HSBC 第 5 處 `依受託機構審核`，CA 寫 `依受託或銷售機構審核`）。說明書 3 次（封面警語 1、第一章第 2 項、第三章 6.(1)；沿用 `fixed_warning_occurrences = 3`）；**第一章第 2 項是同一段去掉【】**，登記為 `issuer.ca.fixed_warning_variants`，也算一次；投資人須知 1 次（警語 1.；`issuer.ca.iis_fixed_warning_occurrences = 1`）。
- **風險等級寫法**（`issuer.ca.risk_level_formats`）：`【{level}】`、`風險程度等級為{level}`、`歸類為{level}`、`本商品風險等級為{level}`（說明書第一章第 2 項沒有【】；投資人須知二、1.(3) `本商品風險等級為RR4`；2026-10-15 確認都核對）。
- **商品名稱樣板**（`issuer.ca.product_name`）：中文 `Crédit Agricole CIB Financial Solutions {天期} 個月{幣別中文}計價固定配息自動提前出場結構型商品(無擔保) (不保本)`；英文 `Crédit Agricole CIB Financial Solutions {幣別代碼} {天期}-Month Fixed Coupon Autocall Note (Unsecured)(Non-principal protected)`。只有天期、幣別兩個佔位符：不分標的數、記憶式、KI、Non-Call；中英文都忽略空白比對。名稱後的 `(ISIN：…)`、`(下稱「商品」或「本商品」)` 不屬於名稱。
- **Super Bull 商品名稱樣板**（`issuer.ca.product_names."Super Bull"`，workflow #312；參考條件表 Product 是 Super Bull 時用這個樣板，其他照 `issuer.ca.product_name`）：中文 `Crédit Agricole CIB Financial Solutions {天期} 個月{幣別中文}計價連結表現自動提前出場結構型商品(無擔保) (不保本)`；英文 `Crédit Agricole CIB Financial Solutions {幣別代碼} {天期}-Month Performance Autocall Note (Unsecured)(Non-principal protected)`；比對方式同 FCN。其他審查標準和 CA FCN 相同（[CA Super Bull 核對規則](ca-super-bull-check-rules.md) §3.6）。
- **BEN 商品名稱樣板**（`issuer.ca.product_names.BEN`，workflow #377；參考條件表 Product 是 BEN 時用這個樣板）：中文 `Crédit Agricole CIB Financial Solutions {天期} 個月{幣別中文}計價紅利結構型商品(無擔保) (不保本)`；英文 `Crédit Agricole CIB Financial Solutions {幣別代碼} {天期}-Month Bonus Note (Unsecured)(Non-principal protected)`；比對方式同 FCN。Digital（英文 `Digital Coupon Note`，中文和 Bonus 相同）目前轉人工，不設樣板（2026-11-02 使用者確認（BEN-377-03），詳見本機疑慮記錄）。其他審查標準和 CA FCN 相同（[CA BEN 核對規則](ca-ben-check-rules.md) §3.5）。作業人員獨立標記先略過，2026-10-30 使用者決定。
- **DACN 商品名稱樣板**（`issuer.ca.product_names.DACN`，workflow #600；參考條件表 Product 是 DACN 時用這個樣板）：中文 `Crédit Agricole CIB Financial Solutions {天期} 個月{幣別中文}計價區間計息自動提前出場結構型商品(無擔保) (不保本)`；英文 `Crédit Agricole CIB Financial Solutions {幣別代碼} {天期}-Month Range Accrual Autocall Note (Unsecured)(Non-principal protected)`；比對方式同 FCN（3 份說明書都符合）。其他審查標準和 CA FCN 相同（[CA DACN 核對規則](ca-dacn-check-rules.md) §3.6）。作業人員獨立標記不做（同 DACN 第一、二波）。
- **Snowball、Snowball_Stepdown 商品名稱樣板**（`issuer.ca.product_names.Snowball`、`issuer.ca.product_names.Snowball_Stepdown`，workflow #666；參考條件表 Product 是這兩種時用，兩者相同）：中文 `Crédit Agricole CIB Financial Solutions {天期} 個月{幣別中文}計價自動提前出場結構型商品(無擔保) (不保本)`（沒有 `固定配息`），英文 `Crédit Agricole CIB Financial Solutions {幣別代碼} {天期}-Month Classic Autocall Note (Unsecured)(Non-principal protected)`；佔位符與比對方式同 FCN；2 份現行版樣本都符合。其他審查標準和 CA FCN 相同（[CA Snowball 核對規則](ca-snowball-check-rules.md) §3.8）。開發者與作業人員的螢光標記都略過、以 AGENT 標記為準（Yam 2026-12-03 決定維持，workflow #670）。
- **FCN_Stepdown 商品名稱樣板**（`issuer.ca.product_names.FCN_Stepdown`，workflow #546；參考條件表 Product 是 FCN_Stepdown 時用這個樣板）：中文 `Crédit Agricole CIB Financial Solutions {tenor} 個月{ccy_zh}計價固定配息自動提前出場結構型商品(無擔保) (不保本)`，英文 `Crédit Agricole CIB Financial Solutions {ccy} {tenor}-Month Fixed Coupon Autocall Note (Unsecured)(Non-principal protected)`；和 FCN 樣板同一句（3 份樣本的名稱和 FCN 相同，不能用名稱辨識 Stepdown），只是英文沒有 `{express_en}`（Stepdown 的 Non-Call ≥ 1，不會是 Express）；佔位符與比對方式同 FCN。其他審查標準和 CA FCN 相同（[CA Stepdown 核對規則](ca-stepdown-check-rules.md) 檔頭、§1）。
- **發行機構全名**（`issuer.ca.issuer_name`）：`Crédit Agricole CIB Financial Solutions`（只有英文）；封面、第一章第 3 項、第二章 1.(1)、投資人須知一、1. 都相同。CA 目前只有這一個發行主體（2026-10-15 確認）。
- **保證機構（法商東方匯理銀行股份有限公司）、總代理人（…臺北／台北分公司）**：**不核對**（2026-10-15 確認），不設 `issuer.ca.guarantor_name`、`issuer.ca.agent_name`。
- **商品種類**（`issuer.ca.product_type`）：`股權連結結構型商品`（同 BBVA、BNP、JPM、Natixis）。
- **禁用語允許片語**（`wording.allowed_phrases`，所有上手生效；2026-10-15 確認加入，不走 §2.12 特例）：`受託投資或銷售時`、`受託投資，受託買賣或為投資型保單`、`受託投資或銷售或OSU`、`客戶受託投資之特別風險警語`、`受託投資或受託銷售時`（出處見 CA 核對規則 §3.6）。
- **受託機構名稱**：第三章 6.(4) 有一處寫成 `玉山綜合證券綜合股份有限公司`（多「綜合」，5 份都有）。不在共用規則的名稱出處（封面、第二章），特例放行（2026-10-15 確認）；全文名稱規則（§2.20，Issue #226）也放行，寫法登記在 `issuer.ca.distributor_name_exempt`（2026-10-25 使用者確認維持特例）。
- **發行不成立門檻**：**不核對**（2026-10-15 確認），不設 `issuer.ca.minimum_issue_size`。
- **最低金額倍數**：最低申購、最低累加申購、最低贖回（第四章 4.、8.）都 = 單位面額（不需要 `issuer.ca.min_amount_multiples`）。
- **發行價格**：第一章第 6 項 `發行價格：每單位(張)商品面額的100%`；沒有其他出處。
- **受託機構電話**：只有封面（第二章、第四章沒有；`distributor_phone_ch4` 交 `absent`）。
- **受理申購日期**：開始受理申購日期、結束受理申購日期 2 處（= 交易日）。
- **配息率**：第一章第 9 項配息表每期 `配息率` x = 第 16 項 `年化配息率為y%` 的 y ÷ 12 四捨五入 4 位。
- 保證機構與總代理人資訊、發行機構註冊辦公地點、情境分析算式（只核對基本假設、情境價格表、情境一月數）不核對。

### 2.16 BBVA 的差異（2026-10-15 確認並實作，Issue #269）

細節見 [BBVA 核對規則](bbva-check-rules.md) §3.2、§3.6。審查通過日期、負責人、風險等級（預設【RRn】寫法）、受託機構名稱、電話（`+886 2 5556 1313` 已在 `phone_equivalents`）與地址（= `distributor.address`）、費率、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.bbva.fixed_warning`，2026-10-15 確認視為正確）：= **GS 版本**（逐字相同：有【】與「*」、4 處 `受託或銷售機構`、沒有 OSU 客戶段）。說明書 3 次（第 1 頁警語 (1)、第一章第 2 項、第三章 5.(1)；沿用 `fixed_warning_occurrences = 3`）；投資人須知 2 次（警語 1.、二、 1.(3)；`issuer.bbva.iis_fixed_warning_occurrences = 2`）。BV1 第三章多貼的一段不完整警語不算次數、也不另判錯。
- **禁用語「受託投資」**：警語 (7) 與第三章是允許片語 `受託投資或受託買賣`；說明書第四章 7.、投資人須知二、 4.(1) 的 `受託投資本商品之總金額` **不加允許片語**，依參考條件表交易日 2026-10-30（含）以前特例通過（§2.12，Issue #247）。
- **商品名稱樣板**（`issuer.bbva.product_name`）：中文 `BBVA GLOBAL MARKETS, B.V. {天期} 個月期{幣別中文}計價自動提前贖回連結一籃子股票結構型商品 (無擔保及不保本)`；英文 `BBVA GLOBAL MARKETS, B.V. {幣別代碼} {天期}-month Autocallable Basket of Equity Linked Notes (Non Principal Guaranteed and Unsecured)`。只有天期、幣別兩個佔位符：不分標的數（單一標的也寫「一籃子」）、記憶式、KO／KI 型態、Non-Call；中英文都忽略空白比對。名稱後的 `(下稱「本商品」)`、`(the "Product")` 不屬於名稱。
- **發行機構全名**（`issuer.bbva.issuer_name`）：`荷蘭商BBVA GLOBAL MARKETS, B.V.`（第二章 1.(1)(a)、投資人須知一、 1.）；第一章 3.(1) 寫 `BBVA GLOBAL MARKETS, B.V.`（沒有「荷蘭商」）也算一致；第 1 頁沒有發行機構名稱欄，不報缺漏（`issuer_name_cover` 交 `absent`；共用規則對不適用的封面出處不產生結果，同第一章）。第一章由 parser 補上「荷蘭商」後交出（證據保留原文）。BBVA 目前只有這一個發行主體（2026-10-15 確認）。
- **保證機構（西班牙對外銀行）、總代理人（臺北分公司）**：**不核對**（2026-10-15 確認），不設 `issuer.bbva.guarantor_name`、`issuer.bbva.agent_name`。
- **第 1 頁受託機構明細**（13. 審查日期後的 `(i) 事業名稱～(iv) 負責人`，部分樣本才有）：(i) 名稱、(iii) 地址、(iv) 負責人有這段就核對，沒有不報缺漏（2026-10-16 改，Issue #305）；(ii) 設立日期由共用規則核對（§2.20，2026-10-25 改，Issue #226；原 2026-10-15 決定不核對）。
- **商品種類**（`issuer.bbva.product_type`）：`股權連結結構型商品`（同 BNP、JPM、Natixis）。
- **發行不成立門檻**：範本沒有，不設 `issuer.bbva.minimum_issue_size`。
- **最低金額倍數**：最低申購、最低加購、最低贖回（第四章 4.、8.）都 = 單位面額（不需要 `issuer.bbva.min_amount_multiples`）。
- **發行價格**：範本沒有獨立欄位，以第四章 5. `發行價格(商品面額的100%)` 為出處（同 GS）。
- **受託機構電話**：只有第 1 頁 11.（第二章、第四章沒有；`distributor_phone_ch4` 交 `absent`）。
- **受理申購日期**：只有開始受理申購日期 1 處（= 交易日）。
- **配息率**：KO 每日型第一章第 13 項直接寫年利率；KO 每期型第 13 項每期 `配息率` = 年利率 ÷ 12 四捨五入 4 位，第 16 項 `年利率相當於約y%` 的 y = 年利率。
- 發行機構地址電話、日圓商品的轉換匯率、情境分析算式（只核對情境假設年期面額利率、情境價格表、情境第 1 期配息率）不核對。

### 2.17 UBS 的差異（2026-10-15 確認並實作，Issue #279）

細節見 [UBS 核對規則](ubs-check-rules.md) §3.2、§3.6。審查通過日期、負責人、風險等級（預設【RRn】寫法）、受託機構名稱、電話（`+886-2-5556-1313` 已在 `phone_equivalents`）與地址（= `distributor.address`，`(營業活動所在地)` 不屬於地址）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.ubs.fixed_warning`，2026-10-15 確認視為正確）：= 共用版本（`risk.fixed_warning`）只差 3 處：開頭 `本商品風險程度為【RR4】`（少「等級」）、`連結標的為證券交易所交易證券`（沒有【】）、`再綜合評量`（共用版「在綜合」）；有「*」、有 OSU 客戶段、5 處都寫 `受託機構`。說明書 3 次（第 1 頁警語 1.、商品基本資料二、投資風險警語段第一點；沿用 `fixed_warning_occurrences = 3`）；投資人須知 1 次（警語 1.；`issuer.ubs.iis_fixed_warning_occurrences = 1`）。新版文件每頁有私用區字元 U+F020，可能夾在警語中間，比對前刪除。
- **商品名稱樣板**（`issuer.ubs.product_name`）：中文 `瑞銀{ko_observation_zh}{memory_zh}提前出場固定配息連結股票（不保本）{ki_zh}（無擔保）（無保證機構）結構型商品`；英文 `UBS {ko_observation_en} {memory_en}Callable Variable Maturity Equity Linked Notes with {ki_en}Fixed Coupon`。觀察方式 `每日觀察`／`定期觀察`（`Daily`／`Periodic`）**要和 KO 型態一致**、記憶式 `記憶式`（`Memory `）、KI `（含觸及下限價事件）`（`Kick-In Event and `）；不分幣別、天期、標的數。需要新佔位符 `{ko_observation_*}`、`{ki_*}`（§2.3）。中英文都忽略空白、括號統一、句尾 `。` 忽略；**`瑞銀（定期觀察）`／`瑞銀（每日觀察）`（觀察方式加括號）視為等價寫法**（2026-10-15 確認）。名稱後的 `（下稱“本商品”）` 不屬於名稱。英文名稱結尾的 `（Non Principal Guaranteed, Unsecured and Non-guaranteed）` 可有可無（OOS 樣本說明書與投資人須知都有；英文樣板結尾寫成 `[…]`，2026-11-06 使用者決定，workflow #475）；其他後綴判不一致。
- **發行機構全名**（`issuer.ubs.issuer_name`）：`瑞士銀行`；第 1 頁四、（後接 `（下稱…）`）、商品基本資料三、相關機構事業概況一、(一)（後接 `（UBS AG）`）、投資人須知相關機構都相同。**發行分行**（`倫敦分行`）由 UBS 專屬規則另外核對：`經由瑞士境外之倫敦分行`、`經由倫敦分行`、`透過其倫敦分行` 等價，其他分行轉人工覆核（2026-10-15 確認 UBS 只有倫敦分行）。
- **發行人（瑞士商瑞士銀行台北分行）**：**不核對**（2026-10-15 確認）。範本**沒有保證機構與總代理人**，不設 `issuer.ubs.guarantor_name`、`issuer.ubs.agent_name`；固定警語、費用表、特別記載事項的「總代理人」字樣照原文放行。
- **商品種類**（`issuer.ubs.product_type`）：`股權結構型商品`（舊版 `股權結構型債券` 不支援，範本辨識失敗）。
- **最低金額倍數**（`issuer.ubs.min_amount_multiples`）：`minimum_trade = 5`（商品基本資料八 `最低交易金額`）、`minimum_subscription = 5`、`minimum_additional = 1`、`minimum_redemption = 1`、`redemption_increment = 1`（一般交易事項四、八）；不分幣別（USD、JPY、AUD 樣本都相同）。
- **發行不成立門檻**：範本沒有（`發行機構可根據其絕對裁量權，取消任何發行`），不設 `issuer.ubs.minimum_issue_size`。
- **DACN 商品名稱樣板**（`issuer.ubs.product_names.DACN`，workflow #549；參考條件表 Product 是 DACN 時用這個樣板）：中文 `瑞銀{ko_observation_zh}{memory_zh}提前出場區間累計配息連結{underlying_zh}股票（不保本）（無擔保）（無保證機構）結構型商品`（`{underlying_zh}` 多標的填 `一籃子`），英文 `UBS {ko_observation_en} {memory_en}Callable Variable Maturity Range Accrual Equity Linked{underlying_en} Notes`（多標的填 `（Laggard）`）；單一標的沒有樣本、名稱轉人工；觀察方式字樣、記憶式與比對方式同 FCN。3 份樣本 KO 都是每日卻寫 `定期觀察`，1 份多標的沒有 `一籃子`／`（Laggard）`，暫定判不一致、待使用者決定。其他審查標準和 UBS FCN 相同（[UBS DACN 核對規則](ubs-dacn-check-rules.md) §3.8）。作業人員獨立標記不做（路線圖 #551 指示）。
- **FCN_Stepdown 商品名稱樣板**（`issuer.ubs.product_names.FCN_Stepdown`，workflow #641；參考條件表 Product 是 FCN_Stepdown 時用這個樣板）：中文 `瑞銀{ko_observation_zh}{memory_zh}提前出場固定配息連結股票（不保本）{ki_zh}（無擔保）（無保證機構）結構型商品`，英文 `UBS {ko_observation_en} {memory_en}Callable Variable Maturity Equity Linked Notes with {ki_en}Fixed Coupon[（Non Principal Guaranteed, Unsecured and Non-guaranteed）]`；和 FCN 樣板同一句（2 份樣本的名稱和 FCN 相同，不能用名稱辨識 Stepdown），觀察方式字樣（要和 KO 型態一致）、記憶式、KI 字樣、結尾 `[…]` 可有可無與比對方式同 FCN。其他審查標準和 UBS FCN 相同（[UBS Stepdown 核對規則](ubs-stepdown-check-rules.md) 檔頭、§1）。
- **發行價格**：商品基本資料八 `發行價格：100%，即X幣別` 或 `每單位面額之100%`；沒有其他出處。
- **受託機構電話**：第 1 頁七、與一般交易事項十六 `受託機構聯絡方式`（`distributor_phone_ch4`）；投資人須知末頁 `受託機構聯絡方式` 也核對。
- **受理申購日期**：只有 `商品申購開始受理日` 1 處（= 交易日）；結束受理日只有文字，不核對。
- **配息率**：商品基本資料八 `固定配息率：x%（年化配息率為y%）`：x = y ÷ 12 四捨五入 4 位。
- **刊印日期**：標籤寫異體字 `刋印`（也有 `刊印`），兩種都收。
- 發行人與受託機構以外的機構資訊、發行機構註冊地、情境分析算式（只核對設定參數與情境價格表）不核對（發行機構信用評等 2026-10-26 起核對，見[共用規則](shared-check-rules.md) §10）。

### 2.18 DBS 的差異（2026-10-15 確認並實作，Issue #280）

細節見 [DBS 核對規則](dbs-check-rules.md) §3.2、§3.6。審查通過日期、負責人、受託機構地址（`臺北市105民生東路三段158號6樓` 已在 `address_equivalents`）、費率、發行價格、面額預設值、刊印日期規則與 BARC 相同。不同的有：

- **固定警語**（`issuer.dbs.fixed_warning`，2026-10-15 確認視為正確）：= **CA 版本**（【RR4】、【證券交易所交易證券】、有「*」、有 OSU 客戶段、5 處都寫 `受託或銷售機構`），在 `依據國際證券業務分公司(下稱「OSU」)辦理受託買賣相關規定` 之後多 `(下稱「OSU相關規範」)`。說明書 **2 次**（封面警語 1.、商品主要風險揭露 五、1.；`issuer.dbs.fixed_warning_occurrences = 2`）；投資人須知 1 次（警語 1.；`issuer.dbs.iis_fixed_warning_occurrences = 1`）。
- **風險等級寫法**（`issuer.dbs.risk_level_formats`）：`【{level}】`、`風險程度：{level}`（說明書商品基本資料 `商品風險程度：RR4`、投資人須知商品簡介 `本商品風險程度：RR4`；2026-10-15 確認都核對）。
- **商品名稱樣板**（`issuer.dbs.product_name`）：中文 `星展銀行{天期}個月期{幣別中文}計價{quanto_zh}固定利率記憶型每日觀察自動提前出場{ki_zh}一籃子中表現最差股權連結結構型商品(無擔保及無保證機構)(不保本)`；英文 `DBS Bank Ltd {天期}-Month {幣別代碼} {quanto_en}Fixed Coupon Memory Daily Knock-Out {ki_en}Worst of Basket Equity Linked Notes (unsecured and non-guaranteed) (non-principal protected)`。佔位符 `{quanto_*}`（`Quanto`／`Quanto `，計價幣別 ≠ 標的報價幣別時填入）、`{ki_*}`（`及定價日觸發(歐式)`／`European Knock-In `，有 KI 時填入）、`{underlying_*}`（2 檔以上 `一籃子中表現最差`／`Worst of Basket `）（§2.3）。中英文都忽略空白、括號統一；名稱後的 `(下稱「本商品」)` 不屬於名稱。單一標的沒有樣本，`single_unsupported = true`：名稱轉人工覆核。人民幣英文名稱寫 `RMB`（`ccy_aliases = { CNH = "RMB" }`，計價幣別括號內的代碼同樣寫 `RMB`；2026-10-16 確認，Issue #296）。
- **DACN 商品名稱樣板**（`issuer.dbs.product_names.DACN`，workflow #370 已實作；參考條件表 Product 是 DACN 時用這個樣板，其他照 `issuer.dbs.product_name`）：中文 `星展銀行{天期}個月期{幣別中文}計價{quanto_zh}區間累計配息記憶型每日觀察自動提前出場{ki_zh}一籃子中表現最差股權連結結構型商品(無擔保及無保證機構)(不保本)`（`固定利率` 改成 `區間累計配息`）；英文 `DBS Bank Ltd {天期}-Month {幣別代碼} {quanto_en}Range Accrual Memory Daily Knock-Out {ki_en}Worst of Basket Equity Linked Notes (unsecured and non-guaranteed) (non-principal protected)`（`Fixed Coupon` 改成 `Range Accrual`）；佔位符、`single_unsupported` 與比對方式同 FCN 樣板。其他審查標準和 DBS FCN 相同（[DBS DACN 核對規則](dbs-dacn-check-rules.md) §3.7）。作業人員獨立標記先略過，2026-10-30 使用者決定。
- **發行機構全名**（`issuer.dbs.issuer_name`）：`新加坡商星展銀行股份有限公司(DBS Bank Ltd)`；封面、相關機構事業概況 1.(1)、投資人須知相關機構 1. 都相同；沒有只寫中文的出處。DBS 目前只有這一個發行主體（2026-10-15 確認）。
- **發行人（台北分公司）、保證機構（無）**：**不核對**（2026-10-15 確認），不設 `issuer.dbs.guarantor_name`、`issuer.dbs.agent_name`。
- **商品種類**（`issuer.dbs.product_type`）：`股權連結債券`（2026-10-15 確認）。
- **受託機構等價寫法**（所有上手生效；2026-10-15 確認加入）：名稱 `玉山綜合證券股份有限公司(含國際證券業務分公司)`（`distributor.name_equivalents`；說明書封面、投資人須知相關機構 3.）、電話 `(02)5556-1313`（`distributor.phone_equivalents`；說明書封面）。
- **發行不成立門檻**：範本沒有，不設 `issuer.dbs.minimum_issue_size`。
- **最低金額倍數**（`issuer.dbs.min_amount_multiples`，2026-10-15 確認）：最低申購依幣別 `{ USD = 5, AUD = 7, JPY = 8, CNH = 4 }`（CNH 2026-10-16 依 1 份 OOS 樣本確認，Issue #296；其他幣別轉人工覆核），最低加購、最低贖回、增加贖回單位 1 倍（比照 GS）。
- **發行價格**：商品基本資料 `發行價格：商品面額的100.00%`；沒有其他出處。
- **受託機構電話**：只有封面（相關機構事業概況、一般交易事項沒有；`distributor_phone_ch4` 交 `absent`）。
- **受理申購日期**：只有開始受理申購日期 1 處（= 交易日）。
- **配息率**：`最大利率值：…為a%（即y%/12），無條件進位至小數點後第四位`：y = 年利率，a = y ÷ 12 **無條件進位**到 4 位（其他上手是四捨五入；DBS 專屬規則 `derive.monthly_coupon` 與投資人須知範本專屬規則 `iis.monthly_coupon` 依此核對）。
- **觀察起始日**：= 交易日的次一預定交易日（交易所假日表），不符轉人工覆核並寫出預期日期（DBS 專屬規則 `doc.observation_start`，Issue #227）。
- 封面 `(請參閱第a-b頁)` 頁碼、利息金額位數、Quanto 匯率條款、支付日城市、情境分析算式（只核對基本假設、情境價格表、情境一期別、情境二年化報酬率）不核對。

### 2.19 受託對象與 OSU 客戶（2026-10-25 確認，Issue #224）

作業人員紅標「受託對象」：BBVA、Citi、GS、DBS 四家**不能承作 OSU 客戶**（2026-10-25 使用者確認），其他十家可以。規則 `standard.osu_clients`（說明書與投資人須知都核對，所有上手生效）：

- `issuer.<上手>.osu_clients = false`（BBVA、Citi、GS、DBS）：全文不得出現 `OSU` 或 `國際證券業務`。該上手的固定警語由固定警語規則核對，先遮掉不算（少一個 `*` 的寫法固定警語規則算通過，也一樣遮掉，workflow #670）；受託機構名稱的等價寫法（括號全半形不計）（DBS `玉山綜合證券股份有限公司(含國際證券業務分公司)`）是機構名稱、不是受託對象，也遮掉不算。結果一筆，預期 0 處，每處出現各附一筆出處。
- 沒寫 `osu_clients`（可以承作）：每處受託對象要寫到 OSU 客戶（含 `OSU` 或 `國際證券業務`）。受託對象包括欄位 `受託對象：`／`受託或銷售對象：`／`受託及銷售對象：`（SG、MS）／`銷售對象：`（BNP、UBS），以及敘述「受託對象僅限於…」「受託或銷售對象以…為限」「受託對象為…」；固定警語的「受託對象僅限依據…」不算（固定警語規則核對）。值到下一項（句號、分號、項目符號、下一個編號、「本商品」或「為限」）為止。文件沒有寫受託對象時不產生結果。
- **特例**（`osu.exempt_until = 2026-12-31`；原訂 2026-11-30，2026-12-03 使用者決定延至 12/31（含），上手還沒改好，Issue #232）：參考條件表交易日在這天（含）以前的文件，不一致時狀態為**通過**，結果說明註明「上手改版前的舊範本，特例通過」，保留出現處數與證據；讀不到交易日時照原規則判。拿掉 `exempt_until` 即恢復一律判錯。目前適用的舊範本：
  - **DBS**：說明書封面警語、封面「僅限於專業投資人及OSU客戶」、投資人須知受託對象都寫 OSU 客戶（DBS 不能承作，已請上手改版；2026-10-25 使用者決定舊範本先放行）。DBS 固定警語仍是有 OSU 客戶段的版本，不在本規則範圍。
  - **JPM**：可以承作，但投資人須知受託對象只寫「專業投資人」（2026-10-25 使用者確認是上手寫錯，要補 OSU 客戶）。

### 2.20 受託機構設立日期、全文受託機構名稱、保本率敘述（2026-10-25，Issue #226）

三條規則所有上手生效，從全文找（不靠各上手 parser 的欄位）；全文先把 CJK 相容字（U+F900–U+FAFF，例：BNP 的「設立日期」）轉成標準字、括號統一成全形。

- **受託機構設立日期**（`standard.distributor_established`，只核對說明書；投資人須知沒有設立日期）：每個 `設立日期`（標題「設立日期及簡介」不算）屬於哪家機構，看它和前一個 `設立日期` 之間最後一個 `名稱` 之後有沒有 `玉山`；屬於受託機構的每處各一筆結果，日期要等於 `distributor.established`。少數 DBS 說明書寫成 `2000年8月2日`，判不一致。
- **全文受託機構名稱**（`standard.distributor_names`，說明書與投資人須知）：每個 `玉山` 開頭的寫法依最長者優先比對 `name` 與 `name_equivalents`；比對到的名稱後面若又接 `綜合`、`證券`、`股份`、`有限`、`公司`（例：`玉山證券股份有限公司`），視為另一個寫法。該上手 `issuer.<上手>.distributor_name_exempt` 列出的寫法特例放行（目前只有 CA 第三章 6.(4) 的 `玉山綜合證券綜合股份有限公司`，§2.15），說明註明放行處數。結果一筆，預期 0 處錯誤；說明列出每處 `第 N 頁「原文」`，證據附該處文字。
- **保本率敘述**（`standard.principal_protection`，說明書第一章與投資人須知商品簡介）：「計價貨幣本金保本率」（含「原計價幣別本金保本率」）與「投資本金達成保本率之各項條件」（含「…保本之各項條件」、MS 的「…之各項事件」）每處一筆，文件沒有某一項時轉人工覆核。值以 `principal_protection.non_protected` 的寫法開頭、後面不是中文字（可接標點、說明句或下一項編號）為通過；`％` 視同 `%`。寫成非 0 的百分比判不一致（`principal_protected`），其他寫法轉人工覆核（`wording_not_listed`）；要接受新的寫法時在清單加一筆，不改程式。

### 2.21 風險等級改用自算等級（2026-10-26，workflow Issue #239）

風險等級以前寫死 RR4（`risk.level`）。流程程式自己照承辦的 Generator 試算表算出每檔商品的風險等級（workflow ADR 0023），經資料庫匯出的參考條件表帶進核對（核對仍只讀參考條件表，ADR 0013）。RR 相關的三項都用同一個期望值，說明書與投資人須知都適用：

- **期望值**：參考條件表「風險等級」欄（`reference_sheet.toml` 的 `風險等級` → `risk_level`，不是必要欄）。資料庫匯出寫 RR1～RR5（缺資料、2026-10-30 以前交易的「回填」是 RR4，照常比對），算不出來的寫「待算」，還沒算過的空白。參考條件表**沒有這一欄**（舊 Excel）時用 `risk.level`（RR4），行為同以前；結果的項目出處分別記「參考條件表」（附儲存格）或「審查標準」。
- **全文風險等級**（`standard.risk_level`）、**投資人須知商品簡介的 RR**（`standard.risk_level`／`risk_level_summary`）：文件寫的和期望值不同判不一致，訊息寫出兩邊的值（例：`風險等級對不起來：參考條件表 RR3／說明書 RR4`）。
- **固定警語裡的 RR**（`standard.fixed_warning`）：共用與各上手的固定警語（含 `fixed_warning_openings`、`fixed_warning_variants`）把這檔商品的風險等級寫成佔位符 `{level}`，比對時代入期望值；RR3 商品的警語寫 RR3 才算一次。警語裡「RR1~RR5，RR1、RR2為保守型，RR3、RR4為穩健型…」是分類說明，不是佔位符。不能承作 OSU 客戶的規則遮蔽固定警語時，任何 RRn 都算警語。
- **沒有期望值**：風險等級是「待算」（`risk_level_pending`）、空白（`order_missing`）或不是 RR1～RR5（`order_invalid`）時，上面三項都轉人工覆核並寫出原因；資料補齊、流程重算出等級後重新核對。

## 3. 對 14 份 BARC 樣本的驗證結果（2026-10-01，本機探勘）

| 檢查 | 結果 |
|---|---|
| 固定風險警語（3 次） | 14 份全部符合 |
| 風險等級 RR4 | 14 份全部符合 |
| 受託機構負責人「林晋輝」（古字晋） | 14 份全部符合 |
| 「受託投資」只出現在允許片語內 | 14 份全部符合（每份 8 次，皆為「受託投資或受託買賣」） |
| 英文商品名稱 | 14 份全部符合 |
| 刊印日期 | 14 份全部符合（交易日當天 2 份、隔天 12 份） |
| 審查通過日期 | 新系列 8 份為 2026-06-11、舊系列 6 份為 2025-12-18，皆為交易日當時最近一次審查的日期；依交易日核對（§2.5）14 份全部符合 |
| 中文商品名稱含「（不保本）」 | 最新格式的 7 份符合；較早的 7 份尚未加入「（不保本）」，屬預期內 |
| 發行機構全名、受託機構名稱／電話／地址、三項費用區間、發行價格 100%（2026-10-02 補驗） | 14 份全部符合 |

### 3.1 對 8 份 HSBC 樣本的驗證結果（2026-10-01，本機探勘）

| 檢查 | 結果 |
|---|---|
| 固定風險警語（HSBC 版本，3 次） | 8 份全部符合；BARC 與 SG、BNP、Nomura 樣本中 HSBC 版本皆出現 0 次 |
| 風險等級 RR4、負責人「林晋輝」 | 8 份全部符合 |
| 「受託投資」只出現在允許片語內 | 8 份全部符合（每份 2 次） |
| 中英文商品名稱 | 8 份全部符合 |
| 刊印日期 | 8 份全部符合（參考性審閱版 = 交易日；最終版 = 交易日隔天） |
| 審查通過日期 | 5 份為 2026-06-11、較早的 3 份為 2025-12-18；依交易日核對（§2.5）8 份全部符合 |

審查通過日期保存歷次日期（§2.5），舊文件重新核對仍正確；其他基準只保存「目前」的版本，舊文件的中文名稱沒有「（不保本）」仍會判不一致。

## 4. 不在審查標準內（使用者確認不核對）

- 銷售說明書（Offering Circular）版本日期
- 發行機構財報年度、發行總值、信用評等（信用評等 2026-10-26 起 14 家上手都改為核對（#240～#243）：BARC、HSBC、MS、DBS、Natixis、UBS 核對發行機構評等，Citi、GS、BNP、BBVA 發行機構與保證機構都核對，CA、JPM、Nomura、SG 核對保證機構評等；見[共用規則](shared-check-rules.md) §10）
- 發行機構、總代理人、計算代理機構等巴克萊方的負責人
- 情境分析中取決於假設持有期間與價格的試算（有利情況年化率、最差情況報酬率）；其餘情境項目見 [BARC 核對規則](barc-check-rules.md) §3.7
- 投資人須知（IIS）另見[投資人須知核對規則](iis-check-rules.md) §3 C 類（2026-10-08）：沿用本檔基準，固定警語次數另訂

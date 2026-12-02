# 核對規則：HSBC DACN 中文產品說明書與投資人須知

- 文件側：[HSBC DACN 範本規格](../templates/hsbc-zh-dacn.md)（`hsbc-zh-dacn-pd`）、[HSBC DACN 投資人須知範本規格](../templates/hsbc-zh-dacn-iis.md)（`hsbc-zh-dacn-iis`）
- 下單側：參考條件表，見[參考條件表格式](../order-formats/reference-sheet.md)與 [HSBC DACN 下單資料格式](../order-formats/hsbc-dacn-reference.md)
- 商品：DACN（workflow ADR 0030、#366、#367）；路線圖 #638 開放 HSBC（workflow #644）
- 狀態：已實作（workflow #644）。核對範圍以 agent 依探勘做的標記為準；**開發者（Yam）親自螢光標記與作業人員獨立標記都先略過**（§7），待 Yam 確認的事項見 §9
- 本文件只寫和 [HSBC 核對規則](hsbc-check-rules.md)（FCN）不同或 DACN 特有的部分。沒提到的（審查標準、HSBC 版固定警語與次數、發行機構名稱、信用評等、商品種類、幣別、費率、最低金額、受理申購日、刊印日期、審查通過日期、價格表欄頭 %、日期表與 Nt、KO／KI／記憶式的內部一致、名稱與幣別一致、情境的假設價格表與較差情境寫出的執行價）照 HSBC FCN

## 1. 範圍

- 只支援現行版範本（範本規格 §8）；辨識得出是 HSBC DACN、但現行版特徵不成立 → 不支援的範本版本，轉人工覆核、不能人工放行（作業人員可改走「人工核對完成」，workflow ADR 0032）。版本只看寫法、不看交易日（workflow #409）。
- 依第 11 條(1) nt 定義（比 `區間下限價`）辨識商品家族；名稱另當條件（`自動提前到期區間累計配息股權連結`／`Autocallable Floored Accrual Notes`）。同一家上手由專到泛：DACN → BEN → Super Bull → FCN（workflow #436）。
- 支援樣態內、但 DACN 沒有樣本的型態 → 轉人工覆核，錯訊寫「待樣本驗證」（§3.1）。KI 每期觀察（MKI）照 workflow #386：HSBC 的不支援樣態清單已有 KI 每期觀察（停止條件核對），說明書讀到時另寫「每期觀察 KI 維持人工處理（#386）」。
- 兩份都通過或人工放行才打 `TS`／`IIS` 的 `V` 並回填（ADR 0007）。

## 2. 不核對的項目

- 照 HSBC FCN。
- **區間配息的計算**：nt、Nt 與各期實際配息金額（workflow #366 不在範圍內；ADR 0030 不追蹤每日計息）。第 11 條(1) nt、Nt 定義只當固定寫法（辨識，範本規格 §2.1）；日期表的 Nt 欄照 HSBC FCN 核對。
- 情境分析：假設段的天數（`每個計息期間皆為20個預定交易日`）本身不核對，只用配息算式寫的 n/Nt 驗算（§3.6）；**情境一～三的平均年化報酬率都不核對**（情境二只拿部分區間配息，≠ 年利率）；情境三的交割股數、零股與損益同 HSBC FCN 不重算。
- HSBC FCN 的情境重算規則（`hsbc_scenario`：固定配息合計、年化報酬率 = 年利率）對 DACN 不適用、不跑，改由 §3.5、§3.6。

## 3. 核對規則

### 3.1 樣態與分流

| 檢查 | 規則 |
|---|---|
| 開放 | `[auto_check_products]` 的 `DACN` 加 `HSBC`；沒開放的上手照不支援樣態轉人工 |
| 範本版本 | 寫法和現行版不同 → 不支援的範本版本（`template.detect`，原因 `template_unsupported`），錯訊列出缺的特徵；不看交易日 |
| 商品種類一致 | 辨識到的範本商品家族 ≠ Product → 轉人工覆核（共用 `template.product_family`）；Product 空白視為 FCN |
| 沒有樣本的型態 | 說明書讀出的型態不是「美元計價、KO 每日觀察（記憶式或非記憶式）、4 檔標的、無 KI、保證期數 g = Non-Call = 1」→ 轉人工覆核（`doc.template_variant`，DACN 共用 `dacn.template_variant`），錯訊寫出哪一項待樣本驗證；KI 每期觀察另寫「維持人工處理（#386）」 |

標的數：樣本只有 4 檔。HSBC FCN 的 2～3 檔版面相同，但 DACN 沒有樣本，保守只開放 4 檔（待 Yam 確認，§9）。

### 3.2 參考條件表欄位（共用 `rules/reference.py`、`backfill.py`）

| 標準欄位 | 規則 | DACN 差異 |
|---|---|---|
| 商品代號、ISIN、幣別、面額、各日期、天期、年利率、K／KI／KO %、KO 型態、記憶式、KI 型態、標的、各標的價格、比價日 | 共用 `field.*`、`backfill.*` | 同 HSBC FCN |
| 配息門檻 % | 第 12 條(1) 區間下限價欄頭 % → 共用 `field.coupon_barrier_pct`（表上有 `配息門檻(%)` 欄且有數字 → 和欄比；有欄但空白或 `-`、或沒有這欄 → 和 `K(%)` 比並註明；說明書讀不到 → 轉人工覆核） | DACN 新增 |

### 3.3 年利率與期別

| 檢查 | 規則 |
|---|---|
| 年利率 | 第 11 條(1) `固定配息率=Y%×1/12` 和參考條件表比（共用 `field.coupon_pa_pct`） |
| 變動配息率的年利率 | `變動配息率=Y%×1/12×(nt/Nt)` 的 Y = 固定配息率的 Y（`doc.coupon_mentions`，欄位 `accrual_rate_pct`） |
| 保證期數 = Non-Call | 第 11 條(1) `第1個`／`第1至g個` 的 g = KO 起始期（第 11 條(2)）（DACN 共用 `doc.guaranteed_periods`） |
| 區間配息期別 | 第 11 條(1) `第a至T個計息期間：每單位面額x變動配息率` 的 a～T = g + 1～天期（`doc.coupon_periods`，欄位 `accrual_range`） |

### 3.4 配息門檻（區間下限價）

| 檢查 | 規則 |
|---|---|
| 欄頭 % | 第 12 條(1) `區間下限價(即期初股價的B%)` 的 B 就是配息門檻 %（nt 比區間下限價，範本規格 §4.1）；和參考條件表比見 §3.2 |
| 每列價格 | 每列區間下限價 = 期初股價 × B%，四捨五入（half-up）到 4 位（`doc.coupon_barrier`，每檔一筆；DACN 共用 `dacn.barrier_price`） |
| 情境價格表 | 第 18 條情境價格表的區間下限價欄逐格 = 第 12 條(1)（共用 `scenario.reprint`） |
| 表後註記 | `註3：[連結標的可替換為其他標的…]` 是範本固定寫法（通過）；其他方括號殘留 → 不一致（`doc.template_residue`，同 HSBC BEN） |

區間下限價 % 不限定等於執行價 %（兩者是不同欄；2 份樣本相等）。

### 3.5 情境期別

| 檢查 | 規則 |
|---|---|
| 固定配息列 | 每個情境第一行算式 `第1個至第g個計息期間每單位面額配息金額 … 固定配息率` 的期別 = 1～g、`×c` 的 c（沒寫視為 1）= 期數，且 `本商品於第1個至第g個計息期間發放固定配息` 的 g 相同（`doc.scenario_guaranteed_periods`，每個情境一筆） |
| 區間配息列 | 情境一只有一行 `第g+1個計息期間 … 變動配息率`（在第 g+1 期提前到期）；情境二只有一行 `第g+1個至第T個計息期間 … 各為 … × (T−g)`，T = 天期；情境三沒有區間配息列，寫 `第g+1個至第T個計息期間皆無累積配息`（`doc.coupon_periods`，每個情境一筆） |

### 3.6 情境驗算

用文件自己寫的 n、Nt 驗算，假設值本身不核（同各家 DACN，路線圖 #575）：

- 期初投資金額 = 面額 × 發行價格（`initial_investment`）。
- 固定列 A = D × Y% ÷ 12 × c；區間配息列 B = D × Y% ÷ 12 × n ÷ Nt × c。**年利率 ÷ 12 不先進位**（2 份樣本的金額都這樣算；用寫出的 4 位月利率算，HD2 會差 0.01），四捨五入（half-up）到小數點以下 2 位。D、寫出的月利率由共用 `scenario.params` 和面額、年利率 ÷ 12（4 位）比。
- Nt 是 0 → 轉人工覆核（各家一致）。每個情境一筆（`doc.scenario_calculations`，欄位 `情境N_coupons`）。
- 情境一：`自動提前到期給付金額為每單位面額×100%=D×100%=金額` 的 D 與金額 = 面額（`情境1_principal`）。
- 情境一、二損益：各項依序 = 面額、各配息算式的金額、−期初投資金額，結果 = 各項加總（差 ≤ 0.01，同 HSBC FCN）（`情境N_profit`）。情境三（實物交割）不重算。
- 情境找不到或讀不到配息算式 → 轉人工覆核，不跳過後宣稱通過。

### 3.7 投資人須知

照[投資人須知核對規則](iis-check-rules.md) §3 的 HSBC 欄；不同的地方：

| 檢查點 | DACN |
|---|---|
| 名稱 | = 審查標準 DACN 樣板、= 說明書（同 FCN） |
| 保證期數 | 第二 收益分配事項 `第1個`／`第1至g個` 的 g = 說明書 g（`iis.guaranteed_periods`，DACN 共用）；讀不到 → 轉人工覆核 |
| 頁數、頁首總頁數 | 照共用規則（剛好 4 頁）；2 份樣本都是 5 頁、會判不一致，HSBC DACN 投資人須知目前不會自動通過（§9，追蹤 workflow #663） |

## 4. 判定原則

同 HSBC FCN：必核欄位抓不到、抓到多個不同值、或寫法不在範本規格內，一律轉人工覆核。配息門檻、保證期數都由明確的固定寫法推得（Issue #297 的原則），不由關鍵字有無推測。

## 5. 探勘比對結果（2026-12-02）

| 範圍 | 結果 |
|---|---|
| 現行 HSBC 範本讀 DACN | HSBC FCN、BEN、Super Bull 的名稱條件都不成立，不會認走；第一章骨架（31 條）、第 11 條(2)(3)、第 15 條日期表、第二～五章和 HSBC FCN 每日觀察型相同 |
| 和 HSBC FCN 的差異 | 只在名稱、第 11 條(1) 配息公式與 nt、Nt 定義、第 12 條(1) 多一欄區間下限價與表後註記、第 18 條情境；其他條相同 |
| 型態 | 2 份同一範本版本；美元、4 檔、KO 每日、無 KI、g = Non-Call = 1；HD1 非記憶式 9 個月、HD2 記憶式 12 個月 |
| 配息門檻 | nt 比區間下限價；區間下限價欄頭 % = 執行價 %；每列價格 = 期初 × %（4 位） |
| 情境 | 情境一固定列＋第 2 期區間配息列、二固定列＋第 2～T 期、三固定列＋`皆無累積配息`；依 §3.6（年利率 ÷ 12 不先進位）全部一致 |
| 投資人須知 | 收益分配事項 g = 說明書；2 份都是 5 頁（第 5 頁頁首 `共 4 頁`） |
| 名稱 | 2 份說明書與投資人須知都符合審查標準 DACN 樣板（英文忽略空白） |
| 家族標記 | 本機 144 份 HSBC 非 DACN 文件（FCN、FCN_Express、Super Bull、BEN 說明書與投資人須知）全文（去空白）都沒有 `區間下限價`、`區間累計配息`、`FlooredAccrual`（26 份 FCN_Express 有 `nt/Nt`，不是家族條件）；沒有一份被辨識成 DACN |
| HSBC 回歸 | 本機 144 份 HSBC 非 DACN 文件用註冊表辨識到的範本讀出的每個欄位（狀態、值、說明、證據）和 main 完全相同；本機其他上手全部文件的辨識結果和 main 相同 |

## 6. 試跑（實作 PR 的驗收）

以私人雲端倉庫的 2 組樣本在本機跑完整核對；參考條件表用同商品說明書整理（只放本機），另以合成測試涵蓋有配息門檻欄、沒有欄與改錯。

2026-12-02 試跑結果：4 份都辨識成 `hsbc-zh-dacn-pd`／`hsbc-zh-dacn-iis`；說明書除參考條件表沒有評等欄的發行機構信用評等（本機整理的表沒填，同 JPM DACN）外全部通過；投資人須知另有 `iis.pages`、`iis.page_totals` 判不一致（5 頁，§9）。新規則 `doc.template_variant`、`doc.guaranteed_periods`、`doc.coupon_periods`、`doc.coupon_mentions`、`doc.coupon_barrier`、`doc.template_residue`、`doc.scenario_guaranteed_periods`、`doc.scenario_calculations`、`iis.guaranteed_periods` 與 `field.coupon_barrier_pct`、`standard.product_name` 都有結果且通過。

## 7. 核對範圍（agent 標記，2026-12-02）

**開發者（Yam）親自螢光標記與作業人員獨立標記都先略過**；範圍以 agent 依探勘做的標記為準（記在 Issue #644 留言），待 Yam 確認。標在 1 組樣本上（2 組同一版本）。說明書 D01～D16、投資人須知 I01～I06：

| 標記 | 條號／欄位 | 決定 |
|---|---|---|
| D01～D03 | 封面：商品代號、中英文名稱、商品種類、計價幣別、發行機構、審查日期、刊印日期、受託機構、警語 | 照 HSBC FCN；名稱樣板 `issuer.hsbc.product_names.DACN`；名稱是辨識條件 |
| D04 | 第一章 1.～10. | 照 HSBC FCN |
| D05 | 11.(1) 配息公式兩行 | 保證期數 g = Non-Call、區間配息期別（§3.3）；現行版特徵 |
| D06 | 11.(1) 固定配息率、變動配息率 | 年利率主來源；變動配息率的年利率 = 固定（§3.3）；現行版特徵 |
| D07 | 11.(1) nt、Nt 定義 | 配息門檻比區間下限價（§3.4）；商品家族辨識條件；天數不核算 |
| D08 | 11.(1) 配息期數、日期表（含 Nt） | 照 HSBC FCN |
| D09 | 11.(2)(3) 提前到期、到期贖回 | 照 HSBC FCN（KO %、每日觀察、記憶式、Non-Call、K%） |
| D10 | 12.(1) 價格表（執行價、自動提前到期價格） | 照 HSBC FCN |
| D11 | 12.(1) 區間下限價欄 | 欄頭 % = 配息門檻；每列價格（§3.4） |
| D12 | 12.(1) 表後 `註3：[…]` | 範本固定寫法；其他方括號判不一致（§3.4） |
| D13 | 13.～17.、19.～31. | 照 HSBC FCN |
| D14 | 18. 假設段、情境價格表 | 天期、面額、發行價格、期初投資金額、固定與變動配息率、配息期數（§3.6、共用 `scenario.params`）；價格表照 HSBC FCN（含區間下限價欄） |
| D15 | 18. 情境一、二 | 固定與區間配息算式的期別與驗算、提前到期給付金額、損益（§3.5、§3.6）；平均年化報酬率不核 |
| D16 | 18. 情境三 | 固定列、`皆無累積配息` 的期別（§3.5）、固定列驗算；交割股數算式的執行價照 HSBC FCN；損益不重算 |
| I01～I03 | 第 1 頁名稱、警語、相關機構 | 照 HSBC FCN 投資人須知；名稱是辨識條件 |
| I04 | 第一 商品簡介 | 照 HSBC FCN |
| I05 | 第二 收益分配事項 | g = 說明書（§3.7）；現行版特徵 |
| I06 | 第三～八、費用、頁數 | 照 HSBC FCN 與共用規則 |

每條新規則都有合成反例，特別是「正式條款正確、但其他出處錯」：保證期數 ≠ Non-Call；區間配息終點 ≠ 天期；變動配息率的年利率 ≠ 固定；區間下限價欄頭 % 或每列價格錯；表後多一個方括號註記；情境固定列期別 ≠ g；情境二區間配息列終點 ≠ 天期；情境三 `皆無累積配息` 終點 ≠ 天期；投資人須知 g ≠ 說明書；KI 每期觀察（不支援樣態）；固定列、區間配息列金額算錯（含用寫出的月利率算）；Nt = 0；提前到期給付金額、損益總額、期初投資金額錯；情境月利率錯；參考條件表配息門檻不同。讀不到也各有反例（轉人工覆核、不宣稱通過）：區間下限價欄頭沒有 %、區間下限價格子讀不到；某情境找不到配息算式；情境一找不到提前到期給付金額或損益算式。

## 8. 實作方式（workflow #644）

| 內容 | 位置 |
|---|---|
| 範本辨識與讀出 | `parsers/hsbc_dacn.py`：讀出照 `hsbc.read(lines, hsbc.Variant)`：價格表多區間下限價欄、`table_lines` 去掉表後 `註3：[…]`（同 HSBC BEN 的 `hsbc_ben.table_lines`）、第 18 條情境照 DACN 寫法讀（`scenarios`）；另讀第 11 條(1) 保證期數、區間配息期別、變動配息率的年利率、區間下限價欄頭 %、表後殘留註記與第 18 條各情境算式 |
| 投資人須知 | `parsers/hsbc_dacn_iis.py`：照 `hsbc_iis.read`，另讀收益分配事項的 `guaranteed_periods` |
| HSBC FCN parser | `hsbc.Variant`（價格表、情境價格表、表格範圍、情境讀法）；預設值 `hsbc.FCN` 讓 HSBC FCN 讀出結果不變；`hsbc.Mentions`、`hsbc.scenario_prices`、`hsbc.monthly_coupon` 抽出共用 |
| 上手註冊 | `issuers.py` 登記 `HSBC_DACN`（`products=frozenset({DACN})`，上手代號同 `HSBC`），排在 HSBC 各範本最前面 |
| 規則 | `rules/hsbc_dacn.py`（§3.1 型態宣告、§3.3、§3.4、§3.5、§3.6；其餘沿用 `rules/hsbc.py` 的價格表欄頭、日期表、文件資訊，不跑 `hsbc_scenario`）；`rules/hsbc_dacn_iis.py`（§3.7） |
| 設定 | `[auto_check_products]` 的 `DACN` 加 `HSBC`（版本 +1）；審查標準加 `[issuer.hsbc.product_names.DACN]`（版本 +1） |
| 測試 | 合成 PDF（`tests/checker/hsbc_synth.py` 加 `DacnSpec`）；§7 的反例（`tests/checker/test_check_hsbc_dacn.py`）；本機真實樣本辨識、讀取與說明書規則測試（`tests/checker/test_real_hsbc_dacn.py`，`FCN_DACN_DIR` 指向本機樣本，不進 repo） |

## 9. 決策紀錄與待確認事項

| 日期 | 決定 |
|---|---|
| 2026-12-02 | Yam 親自螢光標記與作業人員獨立標記先略過，核對範圍以 agent 標記為準（§7）（待 Yam 確認） |
| 2026-12-02 | 依第 11 條(1) nt 比 `區間下限價` 辨識 DACN；名稱另當條件；名稱或 nt 定義成立就停在 DACN 範本（#436） |
| 2026-12-02 | 配息門檻 = 第 12 條(1) 區間下限價欄頭 %；不限定 = 執行價 |
| 2026-12-02 | 保證期數 g 取第 11 條(1) `第1個`／`第1至g個`，須 = Non-Call；區間配息期別 = g + 1 到天期 |
| 2026-12-02 | 情境用文件自己寫的 n、Nt 驗算；年利率 ÷ 12 不先進位、half-up 到 2 位（依 2 份樣本）；平均年化報酬率都不核（待 Yam 確認） |
| 2026-12-02 | 沒有樣本的型態（美元以外、KO 每期、有 KI、4 檔以外、g 或 Non-Call 不是 1）→ 轉人工，錯訊寫「待樣本驗證」；記憶式與非記憶式都有樣本；MKI 由 HSBC 的不支援樣態清單擋（4 檔以外保守轉人工，待 Yam 確認） |
| 2026-12-02 | 表後 `註3：[…]` 視為範本固定寫法（同 HSBC BEN Digital） |
| 2026-12-02 | 投資人須知 5 頁照共用規則判不一致，不為 HSBC DACN 另開例外；這組商品的投資人須知因此一律人工核對（待 Yam 確認：維持、改審查標準或加上手例外，追蹤 workflow #663） |
| 2026-12-02 | 版本只看寫法、不看交易日（同 #409）：2 份寫法相同，同一版本 |

## 10. 規則對照

| 核對規則 | rule_id |
|---|---|
| §3.1 範本版本、商品種類一致、沒有樣本的型態 | `template.detect`（`template_unsupported`）、`template.product_family`、`doc.template_variant` |
| §3.2 參考條件表欄位 | 共用 `field.*`、`backfill.*`；配息門檻 `field.coupon_barrier_pct` |
| §3.3 年利率與期別 | 共用 `field.coupon_pa_pct`、`scenario.params`；`doc.coupon_mentions`（`accrual_rate_pct`）、`doc.guaranteed_periods`（DACN 共用）、`doc.coupon_periods`（`accrual_range`） |
| §3.4 配息門檻 | `doc.coupon_barrier`（每檔區間下限價）、共用 `scenario.reprint`、`doc.template_residue` |
| §3.5 情境期別 | `doc.scenario_guaranteed_periods`（固定列）、`doc.coupon_periods`（`情境N_accrual_periods`） |
| §3.6 情境驗算 | `doc.scenario_calculations`：`initial_investment`、`情境N_coupons`、`情境1_principal`、`情境N_profit` |
| §3.7 投資人須知 | 照 HSBC FCN 投資人須知（`iis.*`）；`iis.guaranteed_periods`（DACN 共用） |

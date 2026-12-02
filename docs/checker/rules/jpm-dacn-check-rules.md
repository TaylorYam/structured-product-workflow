# 核對規則：JPM DACN 中文產品說明書與投資人須知

- 文件側：[JPM DACN 範本規格](../templates/jpm-zh-dacn.md)（`jpm-zh-dacn-pd`）、[JPM DACN 投資人須知範本規格](../templates/jpm-zh-dacn-iis.md)（`jpm-zh-dacn-iis`）
- 下單側：參考條件表，見[參考條件表格式](../order-formats/reference-sheet.md)與 [JPM DACN 下單資料格式](../order-formats/jpm-dacn-reference.md)
- 商品：DACN（workflow ADR 0030、#366、#367）；路線圖 #638 開放 JPM（workflow #643）
- 狀態：已實作（workflow #643）。核對範圍以開發者凍結的螢光標記為準；**作業人員獨立標記不做（Issue #643 做法第 2 點）**（§7）
- 本文件只寫和 [JPM 核對規則](jpm-check-rules.md)（FCN）不同或 DACN 特有的部分。沒提到的（審查標準、JPM 版固定警語與次數、發行機構、保證機構與總代理人名稱、商品種類、幣別、費率、最低申購與贖回金額、日期表、KO／KI 寫法、價格表、情境的假設價格表與本金、交割股數算式的執行價）照 JPM FCN

## 1. 範圍

- 只支援現行版範本（範本規格 §8）；辨識得出是 JPM DACN、但現行版特徵不成立 → 不支援的範本版本，轉人工覆核、不能人工放行（作業人員可改走「人工核對完成」，workflow ADR 0032）。版本只看寫法、不看交易日（workflow #409）。
- 依第 8 項 N1 定義（比 `執行價`）與 `x N1/N2` 辨識商品家族；名稱另當條件（`連結股權區間配息`／`Callable Range Accrual Coupon Note`）。同一家上手由專到泛：DACN → FCN（workflow #436）。
- JPM 另有連結利率的 Range Accrual（RA，不是 ELN、不做）：名稱沒有 `Link to Equity Securities`、沒有比執行價的 N1 定義，名稱條件就不成立，不會辨識成本範本；RA 的 Product 不在 `[auto_check_products]` 白名單，本來就不核對。
- 支援樣態內、但 DACN 沒有樣本的型態 → 轉人工覆核，錯訊寫「待樣本驗證」（§3.1）。KI 每期觀察（MKI）照 workflow #386：JPM 的不支援樣態清單已有 KI 每期觀察（停止條件核對），說明書讀到時另寫「每期觀察 KI 維持人工處理（#386）」。
- 兩份都通過或人工放行才打 `TS`／`IIS` 的 `V` 並回填（ADR 0007）。

## 2. 不核對的項目

- 照 JPM FCN §2。
- **區間配息的計算**：N1、N2、n 與各期實際配息金額（workflow #366 不在範圍內；ADR 0030 不追蹤每日計息）。第 8 項 N1、N2、n 定義只當固定寫法（辨識，範本規格 §2.1）。
- 情境分析：假設句的天數（`N1=10、N2=20` 之類）本身不核對，只用配息算式寫的 n/N 驗算（§3.6）；**情境 (i)～(iii) 的平均年化報酬率都不核對**（情境 (ii) 只拿部分區間配息，≠ 年利率；Issue #643 驗收條件）。

## 3. 核對規則

### 3.1 樣態與分流

| 檢查 | 規則 |
|---|---|
| 開放 | `[auto_check_products]` 的 `DACN` 加 `JPM`；沒開放的上手照不支援樣態轉人工 |
| 範本版本 | 寫法和現行版不同 → 不支援的範本版本（`template.detect`，原因 `template_unsupported`），錯訊列出缺的特徵；不看交易日 |
| 商品種類一致 | 辨識到的範本商品家族 ≠ Product → 轉人工覆核（共用 `template.product_family`）；Product 空白視為 FCN |
| 沒有樣本的型態 | 說明書讀出的型態不是「美元或日圓計價、標的報價幣別同計價幣別、KO 每日觀察、多標的記憶式或單一標的、1～4 檔標的、KI 無或到期觀察、保證期數 g = Non-Call = 1、日期表 D-4 排法」→ 轉人工覆核（`doc.template_variant`，DACN 共用 `dacn.template_variant`），錯訊寫出哪一項待樣本驗證；KI 每期觀察另寫「維持人工處理（#386）」 |

標的數：樣本有 1、3、4 檔；2 檔標的的版面和 JPM FCN 相同（有 FCN 樣本），所以開放 1～4 檔，5 檔待樣本驗證。

### 3.2 參考條件表欄位（共用 `rules/reference.py`、`backfill.py`）

| 標準欄位 | 規則 | DACN 差異 |
|---|---|---|
| 商品代號、ISIN、幣別、面額、各日期、天期、年利率、K／KI／KO %、KO 型態、記憶式、KI 型態、標的、各標的價格、比價日 | 共用 `field.*`、`backfill.*` | 同 JPM FCN |
| 配息門檻 % | 第 8 項 N1 定義比 `執行價` → 執行價 % → 共用 `field.coupon_barrier_pct`（表上有 `配息門檻(%)` 欄且有數字 → 和欄比；有欄但空白或 `-`、或沒有這欄 → 和 `K(%)` 比並註明；說明書讀不到 → 轉人工覆核） | DACN 新增 |

### 3.3 年利率與期別

| 檢查 | 規則 |
|---|---|
| 年利率 | 第 8 項 `第1個配息金額`、`第a~T個配息金額` 兩處的 Y 是同一個標準欄位出處（不同值 → 歧義、轉人工覆核）；和參考條件表比（共用 `field.coupon_pa_pct`） |
| 年利率其他出處 | 第 8 項 `自動提前出場配息金額 … x n/N2` 的 Y = 年利率（照 JPM FCN `derive.coupon_pa_mentions`）；情境配息算式的 Y（共用 `scenario.params`） |
| 保證期數 = Non-Call | 第 8 項 `第1個`／`第1~g個` 的 g = `自動提前出場評價日：於評價日(t)(t=k)…` 的 k（DACN 共用 `doc.guaranteed_periods`） |
| 區間配息期別 | 第 8 項 `第a~T個配息金額 … xN1/N2` 的 a～T = g + 1～天期（第 12 項 `商品期間`）（`doc.coupon_periods`，欄位 `accrual_range`） |

### 3.4 配息門檻

配息門檻 = 執行價 %（§3.2），說明書價格表沒有另外的配息門檻欄，執行價的價格照 JPM FCN 推算。

### 3.5 情境期別

| 檢查 | 規則 |
|---|---|
| 固定配息列 | 每個情境第一行算式 `第1個（第1~g個）配息金額 = …` 的期別 = 1～g，且只有一行固定列（`doc.scenario_guaranteed_periods`，每個情境一筆） |
| 區間配息列 | 情境 (ii)、(iii) 在固定列之後只有一行 `第g+1~T個配息金額 = … x n/N`，T = 天期；情境 (i)（第一個可提前出場期出場）沒有區間配息列（`doc.coupon_periods`，每個情境一筆） |

### 3.6 情境驗算

用文件自己寫的 n、N 驗算，假設值本身不核（同各家 DACN，路線圖 #575）：

- 固定列 A = D × Y% ÷ 12；區間配息列 B = D × Y% ÷ 12 × n ÷ N（共用 `dacn.accrual_coupon`，`per_year = 12`）。D、Y 由共用 `scenario.params` 和面額、年利率比。
- 進位：四捨五入（half-up）；日圓到整數，其他幣別到小數點以下 2 位（5 份樣本都相符）。
- N 是 0 → 轉人工覆核（各家一致）。每個情境一筆（`doc.scenario_calculations`，欄位 `情境N_coupons`）。
- 情境找不到或讀不到配息算式 → 轉人工覆核，不跳過後宣稱通過。沒有總配息金額那一行，不核總額。

### 3.7 投資人須知

照[投資人須知核對規則](iis-check-rules.md) §3 的 JPM 欄與 JPM FCN 投資人須知專屬規則（`iis.coupon_pa_mentions`）；不同的地方：

| 檢查點 | DACN |
|---|---|
| 名稱 | = 審查標準 DACN 樣板、= 說明書（同 FCN） |
| 年利率 | 二、2. `第1個配息金額`、`第a~T個配息金額` 的 Y（同一值）和參考條件表比；贖回價金段 `x n/N2` 的 Y = 主來源（`iis.coupon_pa_mentions`） |
| 保證期數 | 二、2. `第1個`／`第1~g個` 的 g = 說明書 g（`iis.guaranteed_periods`，DACN 共用）；讀不到 → 轉人工覆核 |
| 區間配息期別 | 二、2. `第a~T個` = 說明書第 8 項（`iis.coupon_periods`） |
| 配息門檻 | N1 比執行價 → 執行價 %；和參考條件表比（共用 `field.coupon_barrier_pct`） |

## 4. 判定原則

同 JPM FCN §4：必核欄位抓不到、抓到多個不同值、或寫法不在範本規格內，一律轉人工覆核。配息門檻、保證期數都由明確的固定寫法推得（Issue #297 的原則），不由關鍵字有無推測。

## 5. 探勘比對結果（2026-12-02）

| 範圍 | 結果 |
|---|---|
| 現行 JPM FCN parser 讀 DACN | 名稱條件不成立（英文名稱是 `Callable Range Accrual Coupon Note`），JPM FCN 範本不會認走；骨架（封面、第 I 部分 26 條、第 II～V 部分）相同；除了 JD1 第 9 項條號和標題同一行（價格表定位修正後讀得到）外，FCN 欄位全部讀得到 |
| 和 JPM FCN 的差異 | 只在名稱、第 8 項配息公式與 N1、N2、n、觀察期間、觀察日定義、`x n/N2`、「為免疑義」句、第 15 項情境配息算式；其他條逐字相同 |
| 型態 | 5 份同一範本版本；KO 每日、g = Non-Call = 1、日期表 D-4；JD1 日圓、3 檔日股、記憶式、KI 到期；JD2、JD3 美元 3 檔記憶式、無 KI；JD4 美元 4 檔記憶式、無 KI；JD5 美元單一標的、無 KI |
| 配息門檻 | N1、n 都比執行價；= 執行價 % |
| 保證期數 | 第 8 項 `第1個` = Non-Call 1；區間配息 `第2~T個` 的 T = 天期 = 日期表列數 |
| 情境 | 情境 (i) 只有固定列、(ii) 固定列＋區間配息列 `x 10/20`、(iii) 固定列＋`x 0/20`；依 §3.6 驗算全部一致；情境 (i) 平均年化報酬率 = 年利率、(ii) 低於年利率（不核） |
| 投資人須知 | 收益分配事項與贖回價金之計算和說明書第 8 項逐字相同；g、區間配息期別、配息門檻 = 說明書 |
| 名稱 | 5 份說明書與投資人須知都符合審查標準 DACN 樣板（英文忽略空白） |
| 家族標記 | 本機 56 份 JPM 非 DACN 文件（FCN 說明書與投資人須知、BEN）全文（去空白）都沒有 `區間配息`、`RangeAccrual`、`N1/N2`、`N1：`；沒有一份被辨識成 DACN |
| JPM FCN 回歸 | 本機 66 份 JPM 文件用 JPM FCN parser 讀出的每個欄位（狀態、值、說明、證據）和 main 完全相同 |

## 6. 試跑（實作 PR 的驗收）

以私人雲端倉庫的 5 組樣本在本機跑完整核對；參考條件表用同商品說明書整理（只放本機），另以合成測試涵蓋有配息門檻欄、沒有欄、欄空白與改錯。

2026-12-02 試跑結果：10 份都辨識成 `jpm-zh-dacn-pd`／`jpm-zh-dacn-iis`；除參考條件表沒有評等欄的保證機構信用評等（同 JPM FCN）外全部通過；新規則 `doc.template_variant`、`doc.guaranteed_periods`、`doc.coupon_periods`、`doc.scenario_guaranteed_periods`、`doc.scenario_calculations`、`iis.guaranteed_periods`、`iis.coupon_periods` 與 `field.coupon_barrier_pct`、`standard.product_name` 都有結果且通過。

## 7. 核對範圍（開發者螢光標記，2026-12-02）

**作業人員獨立標記不做**；範圍以開發者凍結的標記為準（Issue #643 留言）。標在 1 組美元 3 檔樣本上（5 組同一版本）。說明書 D01～D19、投資人須知 I01～I08：

| 標記 | 條號／欄位 | 決定 |
|---|---|---|
| D01～D04 | 封面：商品代號、ISIN、中英文名稱、商品種類、發行機構註冊地、計價幣別、總代理人、保證機構、受託機構、審查日期、警語 1.～10.、刊印日期 | 照 JPM FCN；名稱樣板 `issuer.jpm.product_names.DACN`；名稱是辨識條件 |
| D05 | 第 I 部分 1.～5.（名稱、風險等級、保證機構評等、發行評等、發行價格、面額、幣別） | 照 JPM FCN |
| D06 | 8. `第1個配息金額` | 年利率主來源；保證期數 g = Non-Call（§3.3） |
| D07 | 8. `第a~T個配息金額 … x N1/N2` | 年利率同一值；區間配息期別（§3.3）；現行版特徵 |
| D08 | 8. N1、N2 定義 | 配息門檻 = 執行價（§3.2）；商品家族辨識條件；天數不核算 |
| D09 | 8. 自動提前出場贖回金額、`自動提前出場配息金額 … x n/N2`、n 定義 | 年利率其他出處照 JPM FCN；n 定義是現行版特徵 |
| D10 | 8. 自動提前出場事件、評價日、自動提前出場價 | 照 JPM FCN（KO %、記憶式、Non-Call） |
| D11 | 8. 觀察期間、觀察日定義、「為免疑義」句 | 現行版特徵（不另核） |
| D12 | 8. 到期贖回金額、觸碰事件、執行價、觸碰價 | 照 JPM FCN |
| D13 | 9. 價格表 | 照 JPM FCN |
| D14 | 12. 商品期間、各日期、日期表 | 照 JPM FCN；只開放 D-4 排法（§3.1） |
| D15 | 15. 假設本金、假設價格表 | 照 JPM FCN |
| D16 | 15. 情境 (i) | 只有固定配息算式（§3.5）、驗算（§3.6）；年利率、本金照 JPM FCN；平均年化報酬率不核 |
| D17 | 15. 情境 (ii) | 固定＋區間配息算式的期別與驗算（§3.5、§3.6）；平均年化報酬率不核 |
| D18 | 15. 情境 (iii) | 同 D17；交割股數算式的執行價照 JPM FCN |
| D19 | 第 II～V 部分 | 照 JPM FCN |
| I01～I03 | 封面、警語、一、相關機構 | 照 JPM FCN 投資人須知；名稱是辨識條件 |
| I04 | 二、1. 商品簡介 | 照 JPM FCN |
| I05 | 二、2. `第1個配息金額` | 年利率主來源；g = 說明書（§3.7） |
| I06 | 二、2. `第a~T個配息金額 … x N1/N2`、N1、N2 | 區間配息期別 = 說明書；配息門檻；辨識條件（§3.7） |
| I07 | 二、3. 贖回價金之計算 | 照 JPM FCN；DACN 寫法是現行版特徵 |
| I08 | 三～七、費用 | 照 JPM FCN |

每條新規則都有合成反例，特別是「正式條款正確、但其他出處錯」：保證期數 ≠ Non-Call；區間配息終點 ≠ 天期；情境固定列期別 ≠ g；情境 (i) 多一行區間配息列；情境區間配息列終點 ≠ 天期；投資人須知 g 或區間配息期別 ≠ 說明書；固定列、區間配息列金額算錯（含剛好在進位點、日圓沒有進位到整數）；N = 0；第 8 項區間配息那行的年利率和固定配息不同；`x n/N2` 的年利率錯；參考條件表配息門檻不同；參考條件表 KO % 不同（只有 KO % 判錯）。

## 8. 實作方式（workflow #643）

| 內容 | 位置 |
|---|---|
| 範本辨識與讀出 | `parsers/jpm_dacn.py`：骨架條件共用 `jpm.detect`（名稱條件由呼叫端給 `names`），讀出照 `jpm.read(lines, jpm.Variant)`：情境配息算式寫 `第a~b個配息金額`、可有 `x n/N`、情境不交平均年化報酬率；另讀第 8 項保證期數與區間配息期別、N1 定義推得的配息門檻、第 15 項各情境配息算式 |
| 投資人須知 | `parsers/jpm_dacn_iis.py`：照 `jpm_iis.read`，英文名稱條件由 `jpm_iis.detect(lines, en_body)` 給，另讀 `guaranteed_periods`、`accrual_periods` 與配息門檻 |
| JPM FCN parser | `jpm.table_region` 比對開頭前去掉行首條號（JD1 第 9 項）；`jpm.Variant` 的預設值 `jpm.FCN` 讓 JPM FCN 讀出結果不變 |
| 上手註冊 | `issuers.py` 登記 `JPM_DACN`（`products=frozenset({DACN})`，上手代號同 `JPM`），排在 JPM FCN 前面 |
| 規則 | `rules/jpm_dacn.py`（§3.1 型態宣告、§3.3 保證期數與區間配息期別、§3.5 情境期別、§3.6 情境驗算，其餘沿用 `rules/jpm.py`；`dacn.accrual_coupon_issues` 沿用）；`rules/jpm_dacn_iis.py`（§3.7） |
| 設定 | `[auto_check_products]` 的 `DACN` 加 `JPM`（版本 +1）；審查標準加 `[issuer.jpm.product_names.DACN]`（版本 +1） |
| 測試 | 合成 PDF（`tests/checker/jpm_synth.py` 加 `DacnSpec`）；§7 的反例（`tests/checker/test_check_jpm_dacn.py`）；本機真實樣本辨識與讀取測試（`tests/checker/test_real_jpm_dacn.py`，`FCN_DACN_DIR` 指向本機樣本，不進 repo） |

## 9. 決策紀錄

| 日期 | 決定 |
|---|---|
| 2026-12-02 | 作業人員獨立標記不做（Issue #643 做法第 2 點），核對範圍以開發者凍結的標記為準 |
| 2026-12-02 | 依第 8 項 N1 定義（比 `執行價`）與 `x N1/N2` 辨識 DACN；名稱另當條件；名稱或 `x N1/N2` 成立就停在 DACN 範本（#436） |
| 2026-12-02 | 配息門檻 = 執行價 %（N1 比執行價），不另讀價格表欄 |
| 2026-12-02 | 保證期數 g 取第 8 項 `第1個`／`第1~g個`，須 = Non-Call；區間配息期別 = g + 1 到天期 |
| 2026-12-02 | 情境用文件自己寫的 n、N 驗算固定列與區間配息列（同路線圖 #575）；half-up、日圓到整數、其他幣別到 2 位；平均年化報酬率都不核（Issue #643 驗收條件） |
| 2026-12-02 | 沒有樣本的型態（Quanto、美元與日圓以外、KO 每期、多標的非記憶式、5 檔、KI 每日、g 或 Non-Call 不是 1、日期表 D-3／P）→ 轉人工，錯訊寫「待樣本驗證」；單一標的（不分記憶式）有樣本；MKI 由 JPM 的不支援樣態清單擋 |
| 2026-12-02 | 版本只看寫法、不看交易日（同 #409）：5 份寫法相同，同一版本 |

## 10. 規則對照

| 核對規則 | rule_id |
|---|---|
| §3.1 範本版本、商品種類一致、沒有樣本的型態 | `template.detect`（`template_unsupported`）、`template.product_family`、`doc.template_variant` |
| §3.2 參考條件表欄位 | 共用 `field.*`、`backfill.*`；配息門檻 `field.coupon_barrier_pct` |
| §3.3 年利率與期別 | 共用 `field.coupon_pa_pct`、`scenario.params`；照 JPM FCN `derive.coupon_pa_mentions`；`doc.guaranteed_periods`（DACN 共用）、`doc.coupon_periods`（`accrual_range`） |
| §3.5 情境期別 | `doc.scenario_guaranteed_periods`（固定列）、`doc.coupon_periods`（`情境N_accrual_periods`） |
| §3.6 情境驗算 | `doc.scenario_calculations`：每個情境 `情境N_coupons` |
| §3.7 投資人須知 | 照 JPM FCN 投資人須知（`iis.*`）；`iis.guaranteed_periods`（DACN 共用）、`iis.coupon_periods`（區間配息期別） |

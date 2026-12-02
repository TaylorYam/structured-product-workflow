# 核對規則：BNP FCN_Stepdown 中文產品說明書與投資人須知

- 文件側：[BNP FCN_Stepdown 範本規格](../templates/bnp-zh-stepdown.md)（`bnp-zh-stepdown-pd`）、[投資人須知範本規格](../templates/bnp-zh-stepdown-iis.md)（`bnp-zh-stepdown-iis`）
- 下單側：參考條件表，見[參考條件表格式](../order-formats/reference-sheet.md)與 [BNP FCN_Stepdown 下單資料格式](../order-formats/bnp-stepdown-reference.md)
- 商品：FCN_Stepdown（workflow ADR 0033、#537）；BARC（workflow #544）、Natixis（workflow #545）、CA（workflow #546）、UBS（workflow #641）已開放，本文件是第五家（路線圖 #638、workflow #642）。KO 降幅與每期 KO% 的核對、KO% 期數檢查沿用共用層（`parsers/stepdown.py`、`field.ko_step_pct`、`field.ko_levels`，[共用核對規則](shared-check-rules.md) §11）
- 狀態：已實作（workflow #642：`rules/bnp_stepdown.py`；投資人須知沿用 `rules/iis.py` 的 BNP 欄）。核對範圍以 agent 依探勘凍結的螢光標記為準；**開發者本人親自標註、作業人員獨立標記都略過**（待 Yam 確認，§7）
- 本文件只寫和 [BNP 核對規則](bnp-check-rules.md)（FCN）不同或 Stepdown 特有的部分。沒提到的（審查標準、固定警語、名稱、保證機構、幣別、費率、最低申購、配息率、價格推算、KI、日期表、Non-Call、情境分析、重複寫出處）照 BNP FCN

## 1. 範圍

- 依第一章第 14 項日期表表頭的 `自動提前贖回價格(Automatic Early Redemption Price)` 欄辨識商品家族（只看表頭），不靠名稱（Stepdown 名稱和 FCN 相同）；同一家上手由專到泛，依序試 DACN、Super Bull、Stepdown、FCN 範本（`issuers.py`，#436；範本規格 §4）。說明書辨識結果和參考條件表 Product 不一致時轉人工覆核。
- 認得出 Stepdown、但寫法或型態不在範本規格內（KO% 不是每期固定往下降、某一格讀不到、非記憶式、KO 每日、Non-Call ≥ 2、KI 不是到期觀察、單一標的、標的表仍有 KO 列等）→ 不支援的範本版本（`template_unsupported`），轉人工覆核、不能人工放行；作業人員人工核對完，在 workflow「7 人工維護」用「人工核對完成…」輸入 ISIN 與比價日、鎖住（workflow #527，ADR 0032）。
- 投資人須知另立範本 `bnp-zh-stepdown-iis`（§3.6）。
- 兩份都通過或人工放行才打 `TS`／`IIS` 的 `V` 並回填（ADR 0007）。

## 2. 不核對的項目

- 照 BNP FCN §2。
- 第 11 項標的表與第 18 項重印表的自動提前贖回價格列：Stepdown 沒有（價格推算與重印表比對沒有 KO 那一項）。
- 第 2 期以後各標的的 KO 價：說明書沒有寫，系統也不存（ADR 0033 比價時才算），只核對每期 KO%。
- 投資人須知：沒有 KO%、降幅或 KO 價，不核對這幾項（範本不交出 `ko_pct`）。

## 3. 核對規則

### 3.1 樣態與分流

| 檢查 | 規則 |
|---|---|
| 開放 | `[auto_check_products]` 的 `FCN_Stepdown` 含 `BNP`；沒開放的上手照未開放商品轉人工 |
| 範本版本 | 寫法或型態和範本規格 §4 不同 → 不支援的範本版本（`template.detect`，原因 `template_unsupported`），錯訊列出所有不成立的條件 |
| 商品種類一致 | 說明書、投資人須知辨識到的範本商品家族 ≠ Product → 轉人工覆核（共用 `template.product_family`）；Product 空白視為 FCN |
| 不支援樣態 | 照 BNP FCN |

### 3.2 參考條件表欄位（共用 `rules/reference.py`、`backfill.py`）

| 標準欄位 | 規則 | Stepdown 差異 |
|---|---|---|
| `ko_pct` | 共用 `field.ko_pct` | 說明書值 = 第 14 項日期表第 1 期 KO%（BNP FCN 是第 11 項標的表） |
| `ko_step_pct` | 共用 `field.ko_step_pct`（#544） | — |
| `ko_levels` | 共用 `field.ko_levels`（#544） | — |
| `ko_memory` | 共用 `field.ko_memory` | 照 BNP FCN |
| 各標的 KO 價 | 共用 `field.underlying_prices` | 說明書值 = 期初價格 × 第 1 期 KO%，四捨五入（half-up）到 4 位（adapter 推算，範本規格 §2.3） |
| 比價日 | 共用 `backfill.compare_dates` | P 型照 BNP FCN：`比價日_1`～`比價日_{天期}` 每一期都填 |
| 其他 | 共用 `field.*`、`backfill.*` | 同 BNP FCN |

### 3.3 KO 降幅與每期 KO%

照 [BARC FCN_Stepdown 核對規則](barc-stepdown-check-rules.md) §3.3（共用規則，所有上手的 Stepdown 共用）：說明書降幅 = 表上 `KO降幅(%)`；第 n 期 KO% = 表上 `KO(%)` − `KO降幅(%)` ×（n − 1），逐期比；表上沒有降幅欄、空白、`-`、0、負數、非數字 → 轉人工覆核。共用讀法的期數檢查（#545）照常：讀出的期數須 = 天期 − Non-Call + 1，不符 → `ko_levels` 讀不出（轉人工覆核）。

### 3.4 比價日（P 型）

照 BNP FCN P 型：`比價日_{Non-Call}`～`比價日_{天期}` = 日期表每一期的自動提前贖回評價日，最晚的比價日 = 期末評價日。P 型本來就每一期都填，Stepdown 不另加規則。

### 3.5 說明書內部交叉驗證

照 BNP FCN §3。不同的地方：

| 檢查 | Stepdown |
|---|---|
| 日期表 KO 欄 | 每一列都有 `即期初價格之N.NN%`、每期固定往下降；不成立是範本不支援（§3.1），不另設規則 |
| 表頭 %、價格推算 | 第 11 項標的表只有執行價格、下限價格列（共用 `derive.prices` 只算這兩項）；KO 價是 adapter 推算的，同其他上手的 Stepdown |
| 重印表 | 共用 `scenario.reprint` 照常逐格比第 11 項標的表（兩張都沒有 KO 列） |
| KO 型態、Non-Call | 只有 P 型、Non-Call 1（範本規格 §4）；第 14 項自動提前贖回評價日寫法照 BNP FCN 檢查 |

### 3.6 投資人須知

`bnp-zh-stepdown-iis` 照 [投資人須知核對規則](iis-check-rules.md) §3 的 BNP 欄核對。不同的地方：

| 檢查點 | Stepdown |
|---|---|
| 範本 | 收益分配事項有參照說明書第 14 項的那一句才是本範本（範本規格 §2）；標的表仍有 KO 列 → 範本不支援 |
| KO% | 不核對（標的表沒有 KO 列，範本不交出 `ko_pct`） |
| 商品種類一致 | 範本商品家族是 `FCN_Stepdown`：Product 是 `FCN` 時轉人工覆核（共用 `template.product_family`） |
| 其他 | 照 BNP 欄（標的、期初、執行、下限價、KO 觀察方式、記憶式、KI 等） |

## 4. 判定原則

同 BNP FCN：必核欄位抓不到、抓到多個不同值、或寫法不在範本規格內，一律轉人工覆核。每期 KO% 只由第 14 項日期表的數字推得，不由名稱或關鍵字推測。

## 5. 探勘比對結果（2026-12-02）

探勘腳本（本機 `data/tmp/bnp_stepdown/`）用現有 BNP parser 讀 BS1 說明書與投資人須知，並比對本機 119 組 BNP 說明書＋投資人須知（238 份 PDF）：

| 範圍 | 結果 |
|---|---|
| 現行 BNP FCN 範本 | BS1 說明書被辨識成 `bnp-zh-pd`（名稱、骨架相同）；標的表找不到自動提前贖回價格列 → `ko_pct` 讀不到。投資人須知辨識成 `bnp-zh-iis`，同樣讀不到 KO% |
| 日期表 KO 欄 | BS1 是 P 型、Non-Call 1；每一列都有 `即期初價格之N.NN%`，每期固定降整數百分點 |
| 範本標記 | 第 14 項日期表表頭的 KO 欄只出現在 BS1 說明書；投資人須知參照第 14 項的那一句只出現在 BS1-IIS |
| 回歸 | main 與本分支逐份比對 238 份 BNP PDF（辨識結果與每個讀出欄位）：只有 BS1 一組改判本範本（說明書與投資人須知都通過）；1 組本來就認不出範本的文件錯訊多列本範本的不符原因，結果不變 |

## 6. 試跑預期（實作 PR 的驗收）

以私人雲端倉庫的 BS1、商品總表的參考條件（`Product` = `FCN_Stepdown`、`KO降幅(%)` 有值）在本機跑完整核對：

- BS1 說明書辨識成 `bnp-zh-stepdown-pd`、投資人須知辨識成 `bnp-zh-stepdown-iis`，商品種類一致；沒有被 BNP FCN、DACN、Super Bull 範本認走。
- KO%、降幅、每期 KO%、第 1 期 KO 價、記憶式和參考條件表一致；改錯降幅或 KO% 時判不一致。
- P 型比價日每一期都回填。
- BNP FCN、DACN、Super Bull 與其他上手既有測試、本機真實樣本結果不變。

## 7. 核對範圍（螢光標記，2026-12-02）

**開發者本人親自標註略過**，由 agent 依探勘結果標註並凍結（待 Yam 確認）；**作業人員獨立標記略過**（同 BARC、Natixis、CA、UBS Stepdown）。代表樣本：BS1 說明書與投資人須知。標記檔、清單與凍結雜湊在本機 `data/tmp/bnp_stepdown/marks/`。說明書 B01～B14，投資人須知 W01～W07。

| 標記 | 條號／欄位 | 決定 |
|---|---|---|
| B01 | 封面一～九 | 照 BNP FCN（名稱與 FCN 相同，不能用名稱辨識） |
| B02 | 封面警語、第 2 條 | 照 BNP FCN |
| B03 | 第 1 條、第 3 條 | 照 BNP FCN（名稱、發行機構、保證機構） |
| B04 | 第 5～7 條 | 照 BNP FCN（幣別不限南非幣，workflow #659） |
| B05 | 第 11 條標的表（沒有自動提前贖回價格列） | 標的、期初、執行、下限價照 BNP FCN；KO 價 = 期初價格 × 第 1 期 KO%（§3.2）；標的表有 KO 列 → 範本不支援；單一標的沒有樣本 → 範本不支援 |
| B06 | 第 14 條 (1)～(5) 日期 | 照 BNP FCN |
| B07 | 第 14 條 (6)(7) 配息日、自動提前贖回評價日 `如下表所列之日期` | 照 BNP FCN P 型；KO 每日沒有樣本 → 範本不支援 |
| B08 | 第 14 條日期表表頭 `自動提前贖回價格(Automatic Early Redemption Price)` | Stepdown 範本辨識（FCN 的 KO% 在第 11 條標的表） |
| B09 | 第 14 條日期表自動提前贖回價格欄 | 第 1 期 = `KO(%)`；降幅 = `KO降幅(%)`；每期 = 起始 − 降幅 ×（n − 1）（§3.3）；不是每期固定往下降、某一格讀不到 → 範本不支援 |
| B10 | 第 14 條日期表自動提前贖回評價日、配息日欄 | 照 BNP FCN（比價日每一期都填）；有 `不適用`（Non-Call ≥ 2）沒有樣本 → 範本不支援 |
| B11 | 第 15 條配息資料 | 照 BNP FCN |
| B12 | 第 16 條、第 20(1) 條自動提前贖回事件 | 記憶式照 BNP FCN；非記憶式沒有樣本 → 範本不支援 |
| B13 | 第 17 條觸及生效事件 | KI 型態照 BNP FCN；期末觀察以外沒有樣本 → 範本不支援 |
| B14 | 第 18 條重印表（沒有 KO 列）、情境 | 照 BNP FCN（共用情境規則） |
| W01 | 投資人須知名稱、商品種類、商品代號、ISIN | 照 BNP FCN 投資人須知（= 說明書） |
| W02 | 警語、刊印日期 | 照 BNP FCN 投資人須知 |
| W03 | 相關機構 | 照 BNP FCN 投資人須知 |
| W04 | 商品簡介標的表（沒有自動提前贖回價格列） | 標的、期初、執行、下限價照 BNP FCN 投資人須知；KO% 不核（§3.6）；有 KO 列 → 範本不支援 |
| W05 | 商品簡介日期、自動提前贖回評價日 | 照 BNP FCN 投資人須知 |
| W06 | 收益分配事項：配息、自動提前贖回事件、參照說明書第 14 項那一句 | 配息、記憶式照 BNP FCN；那一句是 Stepdown 投資人須知範本辨識 |
| W07 | 費用表、發行不成立 | 照 BNP FCN 投資人須知 |

每條新規則實作時都有合成反例：表上 `KO降幅(%)` 和說明書不同；表上降幅空白、`-`；表上沒有降幅欄；表上 `KO(%)` 不是第 1 期；表上 KO 價 ≠ 期初價格 × 第 1 期 KO%；某一期 KO% 寫錯、末期寫錯、降幅不等距、每期相同、往上升（範本不支援）；KO 格不是 2 位小數、KO 格寫 `不適用`（範本不支援，錯訊寫 KO 格）；日期表跨頁（第 2、6、9 列後換頁，照常通過）；BNP FCN 說明書其他段落出現 KO 欄那串字（不是標記，照 FCN 認）；非記憶式、Non-Call 2、KO 每日、無 KI、KI 每日、單一標的（範本不支援）；美元、日圓、境外人民幣、英鎊（標的美元、含匯率）的說明書與投資人須知照常通過（workflow #659）；非南非幣的 Stepdown 表上承作幣別和說明書不同、說明書第 5 項計價幣別和其他出處不同（照 BNP FCN 報不一致，workflow #659）；標的表有 KO 列（說明書、投資人須知都範本不支援）；錯訊列出所有不成立的條件；有 Stepdown 標記但骨架不成立（停在本範本、範本未知）；第 14 項自動提前贖回評價日寫法讀不出（照 BNP FCN 轉人工覆核，不判範本不支援）；投資人須知沒有參照第 14 項那一句（由 BNP FCN 投資人須知範本認、轉人工）；Product 是 FCN 但文件是 Stepdown（及反過來）；BNP FCN（每日、每期）、Super Bull、DACN 不被 Stepdown 範本認走，四種範本同一批各自辨識。

## 8. 實作方式（workflow #642）

| 內容 | 位置 |
|---|---|
| Stepdown 共用讀法 | 沿用 `parsers/stepdown.py`（#544、#545）：`ko_terms`、`apply_ko_terms`（期數檢查、KO 價）、`step_problem` |
| 日期表 KO 欄 | `parsers/bnp_tables.py`：`date_headers` 列出各日期表表頭（給商品家族辨識）；`date_table` 認得 P 型表頭後面接 `自動提前贖回價格(Automatic Early Redemption Price)` 的寫法，每列多一個 `ko`（`即期初價格之N.NN%`，`不適用` 是 None）；FCN 的表沒有 `ko`，行為不變。標的表宣告 `STEPDOWN_PRICE_LABELS` 拿掉 KO 列，必要列只檢查宣告裡有的 |
| 範本辨識與讀出 | `parsers/bnp_stepdown.py`（新）：沿用 `bnp.detect`（條件 1）與 `bnp.read`（標的表宣告拿掉 KO 列），再讀日期表 KO 欄換掉 KO% 與 KO 價 |
| 投資人須知 | `parsers/bnp_stepdown_iis.py`（新）：沿用 `bnp_iis.detect`、`bnp_iis.read`（標的表宣告拿掉 KO 列），不交出 `ko_pct` |
| 上手註冊 | `issuers.py` 登記 `BNP_STEPDOWN`（`products=frozenset({FCN_STEPDOWN})`，上手代號同 `BNP`，順序 DACN → Super Bull → Stepdown → FCN），掛自己的投資人須知範本 |
| 規則 | `rules/bnp_stepdown.py`：沿用 `rules/bnp.py`（`NOT_COVERED` 換掉 `doc.template_variants` 一項） |
| 設定 | `[auto_check_products]` 的 `FCN_Stepdown` 加 `BNP`（上手編號設定 v33）；`[issuer.bnp.product_names.FCN_Stepdown]`（寫法同 FCN；審查標準 v54） |
| 測試 | 合成 PDF（`bnp_synth.StepdownSpec`：日期表加 KO 欄、標的表拿掉 KO 列、投資人須知加參照第 14 項那一句）；§7 的反例；日期表 KO 欄的單元測試；本機真實樣本辨識與讀取測試（`FCN_STEPDOWN_DIR` 指向本機樣本，不進 repo）；BNP 本機樣本 main 與分支逐欄比對（回歸）；試跑（§6） |

## 9. 決策紀錄

| 日期 | 決定 |
|---|---|
| 2026-12-02 | 開發者本人親自標註與作業人員獨立標記都略過，核對範圍以 agent 依探勘凍結的標記為準（待 Yam 確認） |
| 2026-12-02 | 依第 14 項日期表表頭的 KO 欄辨識 Stepdown 說明書（審查建議：只看表頭，不在全文找），不看名稱（和 FCN 相同）；版本只看寫法、不看交易日（#409） |
| 2026-12-02 | 沒有樣本的型態（非記憶式、KO 每日、Non-Call ≥ 2、KI 不是到期觀察、單一標的、南非幣以外）一律判範本不支援（workflow #642，同 UBS；待 Yam 確認是否放寬幣別、KI、標的數） |
| 2026-12-02 | Yam 確認幣別寫法和 BNP FCN 一樣：拿掉「南非幣以外 → 範本不支援」，計價幣別照 BNP FCN（workflow #659）。KI、標的數等其他沒有樣本的型態維持範本不支援 |
| 2026-12-02 | 日期表 KO 格讀不到或形狀不對時判範本不支援（不能人工放行），不轉可放行的人工覆核：KO% 是 Stepdown 的核心欄位，讀不到時無從核對（待 Yam 確認） |
| 2026-12-02 | 投資人須知另立範本 `bnp-zh-stepdown-iis`：BNP FCN 投資人須知的標的表有 KO 列、`ko_pct` 是必要欄位，沿用會轉人工；Stepdown 的另有參照第 14 項那一句可辨識 |
| 2026-12-02 | 規格與實作合成一個 PR（workflow #642） |

## 10. 規則對照

| 核對規則 | rule_id |
|---|---|
| §3.1 範本版本、商品種類一致 | `template.detect`（`template_unsupported`）、`template.product_family` |
| §3.2 參考條件表欄位 | 共用 `field.*`、`backfill.*` |
| §3.3 KO 降幅與每期 KO% | `field.ko_step_pct`、`field.ko_levels`（共用，#544）；`field.ko_pct` |
| §3.4 比價日 | 共用 `backfill.compare_dates` |
| §3.5 內部交叉驗證 | 照 BNP FCN（`doc.*`、`derive.prices`、`scenario.*`） |
| §3.6 投資人須知 | 共用 `iis.*`（照 BNP FCN） |

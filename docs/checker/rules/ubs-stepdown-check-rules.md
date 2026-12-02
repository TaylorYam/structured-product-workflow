# 核對規則：UBS FCN_Stepdown 中文產品說明書與投資人須知

- 文件側：[UBS FCN_Stepdown 範本規格](../templates/ubs-zh-stepdown.md)（`ubs-zh-stepdown-pd`）；投資人須知用 UBS FCN 的 [`ubs-zh-iis`](../templates/ubs-zh-iis.md)（§3.6）
- 下單側：參考條件表，見[參考條件表格式](../order-formats/reference-sheet.md)與 [UBS FCN_Stepdown 下單資料格式](../order-formats/ubs-stepdown-reference.md)
- 商品：FCN_Stepdown（workflow ADR 0033、#537）；BARC（workflow #544）、Natixis（workflow #545）、CA（workflow #546）已開放，本文件是第四家（路線圖 #638、workflow #641）。KO 降幅與每期 KO% 的核對、D 型每期比價日、KO% 期數檢查沿用共用層（`parsers/stepdown.py`、`field.ko_step_pct`、`field.ko_levels`，[共用核對規則](shared-check-rules.md) §11）
- 狀態：已實作（workflow #641：`rules/ubs_stepdown.py`；投資人須知沿用 `rules/ubs_iis.py`）。核對範圍以 agent 依探勘凍結的螢光標記為準；**開發者本人親自標註、作業人員獨立標記都略過**（待 Yam 確認，§7）
- 本文件只寫和 [UBS 核對規則](ubs-check-rules.md)（FCN）不同或 Stepdown 特有的部分。沒提到的（審查標準、固定警語、名稱、發行分行、幣別、費率、最低申購與贖回、配息率、價格推算、KI、配息表、Non-Call、情境分析、重複寫出處）照 UBS FCN

## 1. 範圍

- 依商品基本資料八有 `價格之N%` 辨識商品家族，不靠名稱（Stepdown 名稱和 FCN 相同）；同一家上手由專到泛，依序試 DACN、Stepdown、FCN 範本（`issuers.py`，#436；範本規格 §4）。說明書辨識結果和參考條件表 Product 不一致時轉人工覆核。
- 認得出 Stepdown、但寫法或型態不在範本規格內（`目標價格之N%`、KO% 不是每期固定往下降、非記憶式、KO 每期、k ≥ 2、KI 不是到期觀察、單一標的、美元以外、價格表仍有 KO 欄、每期 KO 表期別和配息表對不上等）→ 不支援的範本版本（`template_unsupported`），轉人工覆核、不能人工放行；作業人員人工核對完，在 workflow「7 人工維護」用「人工核對完成…」輸入 ISIN 與比價日、鎖住（workflow #527，ADR 0032）。
- 投資人須知沒有 Stepdown 寫法，不另立範本：`ubs-zh-iis` 同時涵蓋 FCN、FCN_Express 與 FCN_Stepdown（§3.6）。
- 兩份都通過或人工放行才打 `TS`／`IIS` 的 `V` 並回填（ADR 0007）。

## 2. 不核對的項目

- 照 UBS FCN §2。
- 八的價格表與十五情境價格表的 KO 欄與表頭 KO %：Stepdown 沒有（表頭 % 檢查沒有 KO 欄就不產生 KO 那一項）；KO 條款也沒有寫出 KO %（`doc.ko_pct_mentions` 不產生結果）。
- 第 2 期以後各標的的 KO 價：說明書沒有寫，系統也不存（ADR 0033 比價時才算），只核對每期 KO%。
- 每期 KO 表的日期：表上只有期別（`第n 個配息觀察期間`），沒有日期，不另外核對（期別由範本辨識對齊配息表，§3.5）。
- 投資人須知：沒有 KO%、降幅或價格，不核對這幾項（同 UBS FCN 投資人須知）。

## 3. 核對規則

### 3.1 樣態與分流

| 檢查 | 規則 |
|---|---|
| 開放 | `[auto_check_products]` 的 `FCN_Stepdown` 含 `UBS`；沒開放的上手照未開放商品轉人工 |
| 範本版本 | 寫法或型態和範本規格 §4 不同 → 不支援的範本版本（`template.detect`，原因 `template_unsupported`），錯訊列出所有不成立的條件 |
| 商品種類一致 | 說明書辨識到的範本商品家族 ≠ Product → 轉人工覆核（共用 `template.product_family`）；Product 空白視為 FCN。投資人須知見 §3.6 |
| 不支援樣態 | 照 UBS FCN（`UBS = ["non_call_equals_tenor"]`） |

### 3.2 參考條件表欄位（共用 `rules/reference.py`、`backfill.py`）

| 標準欄位 | 規則 | Stepdown 差異 |
|---|---|---|
| `ko_pct` | 共用 `field.ko_pct` | 說明書值 = 八每期 KO 表第 1 期百分比（UBS FCN 是價格表表頭） |
| `ko_step_pct` | 共用 `field.ko_step_pct`（#544） | — |
| `ko_levels` | 共用 `field.ko_levels`（#544） | — |
| `ko_memory` | 共用 `field.ko_memory` | 照 UBS FCN |
| 各標的 KO 價 | 共用 `field.underlying_prices` | 說明書值 = 期初價格 × 第 1 期 KO%，四捨五入（half-up）到 4 位（adapter 推算，範本規格 §2.3） |
| 比價日 | 共用 `backfill.compare_dates` | D 型每一期期末日都填（§3.4） |
| 其他 | 共用 `field.*`、`backfill.*` | 同 UBS FCN |

### 3.3 KO 降幅與每期 KO%

照 [BARC FCN_Stepdown 核對規則](barc-stepdown-check-rules.md) §3.3（共用規則，所有上手的 Stepdown 共用）：說明書降幅 = 表上 `KO降幅(%)`；第 n 期 KO% = 表上 `KO(%)` − `KO降幅(%)` ×（n − 1），逐期比；表上沒有降幅欄、空白、0、負數、非數字 → 轉人工覆核。共用讀法的期數檢查（#545）照常：讀出的期數須 = 天期 − Non-Call + 1，不符 → `ko_levels` 讀不出（轉人工覆核）。UBS 在範本辨識時已要求每期 KO 表期別從 1 起連續、列數 = 配息表列數（範本規格 §4），這個檢查是共用層的保險。

### 3.4 比價日（D 型）

`比價日_{Non-Call}`～`比價日_{天期}` = 八配息表第 k 期到末期每一期的配息觀察期間結束日（ADR 0033「有 KO 降幅的每日型要填每一期的結束日」，共用 `stepdown.every_period`）；最晚的比價日 = 期末訂價日。表上空白的格子通過後回填，有值的格子比對。UBS FCN D 型只填開始與最後兩格，不受影響。

### 3.5 說明書內部交叉驗證

照 UBS FCN §3.5。不同的地方：

| 檢查 | Stepdown |
|---|---|
| 每期 KO 表期別 | 第 n 列寫第 n 個配息觀察期間（從 1 起連續），列數 = 配息表列數；對不上是範本不支援（§3.1），不另設規則（表上沒有日期可比） |
| 表頭 %、價格推算 | 八的價格表只有轉換價、下限價欄（共用 `derive.prices` 只算這兩欄；表頭 % 沒有 KO 那一項）；KO 價是 adapter 推算的，同其他上手的 Stepdown |
| 情境價格表 | 共用 `scenario.reprint` 照常逐格比八的價格表（兩張都沒有 KO 欄） |
| KO 條款 KO % | Stepdown 的提前出場給付不寫 KO %，`doc.ko_pct_mentions` 不產生結果 |
| KO 型態、Non-Call | 只有 D 型、k = 1（範本規格 §4）；八與十二 `提前出場觀察日：` 照 UBS FCN 檢查 |

### 3.6 投資人須知

UBS Stepdown 的投資人須知和 FCN 的寫法相同：沒有 KO%、降幅、價格表或 Stepdown 特有的字句（收益分配只寫參照說明書）。因此：

| 檢查點 | Stepdown |
|---|---|
| 範本 | 用 `ubs-zh-iis`，不另立 Stepdown 投資人須知範本；範本辨識條件不變 |
| 商品種類一致 | 投資人須知範本自己宣告涵蓋的商品種類（`IisTemplate.products`，workflow #546）：`ubs-zh-iis` 涵蓋 `FCN`、`FCN_Express`、`FCN_Stepdown`，所以 Product 是 `FCN_Stepdown` 的投資人須知不會被 `template.product_family` 擋下；Product 是 `DACN` 配 `ubs-zh-iis` 照舊轉人工。Stepdown 和 FCN 的分辨只由說明書把關（§3.1） |
| 其他 | 照 [投資人須知核對規則](iis-check-rules.md) §3 的 UBS 欄 |

## 4. 判定原則

同 UBS FCN §4：必核欄位抓不到、抓到多個不同值、或寫法不在範本規格內，一律轉人工覆核。每期 KO% 只由八每期 KO 表的數字推得，不由名稱或關鍵字推測。

## 5. 探勘比對結果（2026-12-02）

探勘腳本（本機 `data/tmp/ubs_stepdown/`）用現有 UBS parser 讀 2 份 Stepdown 說明書與投資人須知，並比對本機 28 份 UBS FCN、DACN 說明書：

| 範圍 | 結果 |
|---|---|
| 現行 UBS FCN 範本 | 2 份說明書都被辨識成 `ubs-zh-pd`（名稱、骨架相同）；價格表找不到 `提前出場價` 欄 → 讀出失敗。投資人須知 2 份辨識成 `ubs-zh-iis`，全部讀得到 |
| 每期 KO 表 | 2 份都是 D 型、k = 1；期別從 1 起連續、列數 = 配息表列數；每期固定降整數百分點（兩份降幅不同），起始 KO% 都是 100。US2 寫 `期初價格之N.NN%`，US1 寫 `目標價格之N.NN%`（說明書沒有定義「目標價格」） |
| 範本標記 | 八有 `價格之N%` 只出現在 2 份 Stepdown；本機 28 份 UBS FCN、DACN 說明書都沒有 |
| 回歸 | main 與本分支逐份比對 62 份 UBS PDF（辨識結果與每個讀出欄位）：只有 2 份 Stepdown 改判本範本（US2 通過、US1 範本不支援）；1 份舊版說明書錯訊多列本範本的不符原因，結果不變 |

## 6. 試跑預期（實作 PR 的驗收）

以私人雲端倉庫的 2 組樣本、商品總表的參考條件（`Product` = `FCN_Stepdown`、`KO降幅(%)` 有值）在本機跑完整核對：

- US2 說明書辨識成 `ubs-zh-stepdown-pd`；US1 判範本不支援（`目標價格`，轉人工）；投資人須知 2 份辨識成 `ubs-zh-iis` 且商品種類一致。沒有一份 Stepdown 說明書被 UBS FCN、DACN 範本認走。
- KO%、降幅、每期 KO%、第 1 期 KO 價、記憶式和參考條件表一致；改錯降幅或 KO% 時判不一致。
- D 型比價日每一期都回填。
- UBS FCN、DACN 與其他上手既有測試、本機真實樣本結果不變。

## 7. 核對範圍（螢光標記，2026-12-02）

**開發者本人親自標註略過**，由 agent 依探勘結果標註並凍結（待 Yam 確認）；**作業人員獨立標記略過**（同 BARC、Natixis、CA Stepdown）。代表樣本：US2 說明書與投資人須知；US1 只標 `目標價格` 那一處（U09b）。標記檔、清單與凍結雜湊在本機 `data/tmp/ubs_stepdown/marks/`。說明書 U01～U17、U09b，投資人須知 W01～W06。

| 標記 | 條號／欄位 | 決定 |
|---|---|---|
| U01 | 第 1 頁一～十二 | 照 UBS FCN（名稱與 FCN 相同，不能用名稱辨識） |
| U02 | 第 1 頁十、警語 | 照 UBS FCN |
| U03 | 商品基本資料一 | 照 UBS FCN（= 第 1 頁名稱） |
| U04 | 商品基本資料三、五 | 照 UBS FCN |
| U05 | 八 發行價格、面額、最低交易金額 | 照 UBS FCN |
| U06 | 八 配息表、配息率 | 照 UBS FCN（D 型） |
| U07 | 八 提前出場給付記憶式句、鎖定股票 | 照 UBS FCN；非記憶式沒有樣本 → 範本不支援 |
| U08 | 八 每期 KO 表表頭 | Stepdown 範本辨識（FCN 的 KO% 在價格表表頭） |
| U09 | 八 每期 KO 表提前出場價欄 | 第 1 期 = `KO(%)`；降幅 = `KO降幅(%)`；每期 = 起始 − 降幅 ×（n − 1）（§3.3）；不是每期固定往下降 → 範本不支援 |
| U09b | 八 每期 KO 表 `目標價格之N.NN%`（US1） | 說明書沒有定義「目標價格」→ 保守判範本不支援（待 Yam 確認） |
| U10 | 八 每期 KO 表提前出場觀察日欄 | 第 1 列 = 第 k 期（k = 1）、期別連續、列數 = 配息表列數；對不上 → 範本不支援 |
| U11 | 八 `•*提前出場觀察日`、十二 提前出場觀察日 | 照 UBS FCN（KO 每日、Non-Call）；KO 每期、k ≥ 2 沒有樣本 → 範本不支援；比價日每一期都填（§3.4） |
| U12 | 八 觸及下限事件 | KI 型態照 UBS FCN；到期觀察以外沒有樣本 → 範本不支援 |
| U13 | 八 價格表（沒有提前出場價欄） | 標的、期初價格、轉換價、下限價照 UBS FCN；KO 價 = 期初價格 × 第 1 期 KO%（§3.2）；價格表有 KO 欄 → 範本不支援 |
| U14 | 九 標的表 | 照 UBS FCN；單一標的沒有樣本 → 範本不支援 |
| U15 | 十二 日期 | 照 UBS FCN |
| U16 | 十五 設定參數、情境價格表（沒有 KO 欄）、情境算式 | 照 UBS FCN（共用情境規則） |
| U17 | 一般交易事項一、二、四、五、八 | 照 UBS FCN |
| W01 | 投資人須知名稱、商品種類 | 照 UBS FCN 投資人須知（= 說明書） |
| W02 | 警語、刊印日期 | 照 UBS FCN 投資人須知 |
| W03 | 相關機構 | 照 UBS FCN 投資人須知 |
| W04 | 商品簡介 | 照 UBS FCN 投資人須知 |
| W05 | 收益分配事項（只寫參照說明書） | 沒有 KO%、降幅：不核，不另立範本（§3.6） |
| W06 | 費用表 | 照 UBS FCN 投資人須知 |

每條新規則實作時都有合成反例：表上 `KO降幅(%)` 和說明書不同；表上降幅空白、`-`、0、負數、非數字；表上沒有降幅欄；表上 `KO(%)` 不是第 1 期；表上 KO 價 ≠ 期初價格 × 第 1 期 KO%；KO% 每期相同、往上升或某一期寫錯（範本不支援）；`目標價格`（範本不支援）；非記憶式、k ≥ 2、KO 每期、無 KI、KI 每日、單一標的、日圓（範本不支援）；價格表有 KO 欄（範本不支援）；每期 KO 表列數 ≠ 配息表、期別不連續、沒有表頭、某一格讀不到（範本不支援）；錯訊列出所有不成立的條件；UBS FCN 說明書多一個 `期初價格之N%`（停在本範本、範本不支援）；Product 是 FCN 但說明書是 Stepdown（及反過來）；UBS FCN、DACN 說明書不被 Stepdown 範本認走；D 型比價日表上只填開始與最後（中間格回填、已有值的格子比對）；Product 是 `FCN_Stepdown`、`FCN` 的投資人須知用 `ubs-zh-iis` 通過、`DACN` 轉人工；UBS FCN D 型比價日仍只填兩格（回歸）。

## 8. 實作方式（workflow #641）

| 內容 | 位置 |
|---|---|
| Stepdown 共用讀法 | 沿用 `parsers/stepdown.py`（#544、#545）：`ko_terms`、`apply_ko_terms`（期數檢查、KO 價、每期比價日）、`step_problem` |
| 範本辨識與讀出 | `parsers/ubs_stepdown.py`（新）：沿用 `ubs.skeleton`（條件 1）與 `ubs.read`（價格表欄宣告拿掉 KO 欄，十五情境價格表跟著用），再讀八的每期 KO 表，換掉 KO%、價格與比價日。`parsers/ubs.py` 只改一處：價格表沒有 KO 欄時 `ko_pct` 寫「讀不到」（UBS FCN 的 KO 欄是必要欄，行為不變） |
| 投資人須知 | 沿用 `parsers/ubs_iis.py`；`ubs-zh-iis` 宣告 `products` = `FCN`、`FCN_Express`、`FCN_Stepdown` |
| 上手註冊 | `issuers.py` 登記 `UBS_STEPDOWN`（`products=frozenset({FCN_STEPDOWN})`，上手代號同 `UBS`，順序 DACN → Stepdown → FCN）。**不掛投資人須知範本**（`iis=None`，同 CA） |
| 規則 | `rules/ubs_stepdown.py`：沿用 `rules/ubs.py`（`NOT_COVERED` 換掉 `doc.template_variants` 一項） |
| 設定 | `[auto_check_products]` 的 `FCN_Stepdown` 加 `UBS`（上手編號設定 v30）；`[issuer.ubs.product_names.FCN_Stepdown]`（寫法同 FCN；審查標準 v51） |
| 測試 | 合成 PDF（`ubs_synth.StepdownSpec`：八加每期 KO 表、價格表與情境價格表拿掉 KO 欄）；§7 的反例；本機真實樣本辨識與讀取測試（`FCN_STEPDOWN_DIR` 指向本機樣本，不進 repo）；UBS 本機樣本 main 與分支逐欄比對（回歸）；試跑（§6） |

## 9. 決策紀錄

| 日期 | 決定 |
|---|---|
| 2026-12-02 | 開發者本人親自標註與作業人員獨立標記都略過，核對範圍以 agent 依探勘凍結的標記為準（待 Yam 確認） |
| 2026-12-02 | 依八有 `價格之N%` 辨識 Stepdown 說明書，不看名稱（和 FCN 相同）；版本只看寫法、不看交易日（#409） |
| 2026-12-02 | 每期 KO 格只開放 `期初價格之N.NN%`；`目標價格之N.NN%`（說明書沒有定義）判範本不支援（待 Yam 確認） |
| 2026-12-02 | 沒有樣本的型態（非記憶式、KO 每期、k ≥ 2、KI 不是到期觀察、單一標的、美元以外）一律判範本不支援（workflow #641；和 CA 照 FCN 讀法接受 KI、標的數、幣別不同，待 Yam 確認是否放寬） |
| 2026-12-02 | 投資人須知不另立範本：`ubs-zh-iis` 同時涵蓋 FCN、FCN_Express、FCN_Stepdown（`IisTemplate.products`），商品種類由說明書把關；`UBS_STEPDOWN` 不掛投資人須知範本（`iis=None`，同 CA #546） |
| 2026-12-02 | 規格與實作合成一個 PR（workflow #641） |

## 10. 規則對照

| 核對規則 | rule_id |
|---|---|
| §3.1 範本版本、商品種類一致 | `template.detect`（`template_unsupported`）、`template.product_family` |
| §3.2 參考條件表欄位 | 共用 `field.*`、`backfill.*` |
| §3.3 KO 降幅與每期 KO% | `field.ko_step_pct`、`field.ko_levels`（共用，#544）；`field.ko_pct` |
| §3.4 比價日 | 共用 `backfill.compare_dates` |
| §3.5 內部交叉驗證 | 照 UBS FCN（`doc.*`、`derive.prices`、`scenario.*`） |
| §3.6 投資人須知 | 共用 `iis.*`（照 UBS FCN） |

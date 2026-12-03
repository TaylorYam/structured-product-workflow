# 下單資料格式：SG Snowball（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #667）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [SG FCN 下單資料格式](sg-fcn-reference.md) 相同的不重寫，本文件只寫 Snowball 的差異

## 1. 結構

和 SG FCN 相同（商品代號前 3 碼 `037`，`發行機構` 欄寫 `SG`）。商品種類看 `Product` = `Snowball`：辨識到的範本是 `sg-zh-snowball-pd`／`sg-zh-snowball-iis` 時，該列 Product 必須是 `Snowball`；Product 是 `Snowball`、文件卻是 SG FCN 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。

Snowball 沿用 FCN 那組欄（ADR 0033）：`Coupon p.a. (%)` 存紅利（年化的自動提前出場配息率）、`KO(%)` 存第 1 期 KO%、`KO降幅(%)` 存每期降幅（Snowball 可以空白 = 不降）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 加 `Snowball = ["SG"]`（workflow #667）。`Snowball_Stepdown` 沒有 SG 樣本，不開放（Yam 2026-12-03 決定）。

## 2. 欄位對照（只列和 SG FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/sg-zh-snowball.md)） |
|---|---|---|
| Product | — | `Snowball`：決定能不能自動核對、選範本（商品種類一致） |
| Coupon p.a. (%) | `coupon_pa_pct` | 紅利：第 8 項 `自動提前出場配息率＝X%×(i/12)` 的 X；依說明書顯示位數比（只比文字，不算每期累積紅利，同 BEN） |
| KO(%) | `ko_pct` | 第 8 項自動提前出場價表第 1 期 KO% |
| KO降幅(%) | `ko_step_pct` | 第 8 項自動提前出場價表的每期降幅（共用 `field.ko_step_pct`、`field.ko_levels`，§3） |
| UL_n_KO價 | `underlying_n_ko_price` | 價格表沒有 KO 價欄：期初價格 × 第 1 期 KO%，四捨五入到 4 位（同 Stepdown，ADR 0033） |
| KO(Freq)／KO(memo) | `ko_observation`／`ko_memory` | `P`／`Y`（第 8 項自動提前出場事件與記憶事件） |
| KI(Freq) | `ki_type` | `AM`（第 8 項 (1)(2) 最終評價日比下限價） |
| 比價日_1～12 | `autocall_date_n` | 第 12 項 (8) 表的評價日（照 SG FCN P 型） |

## 3. KO 降幅（共用規則 `field.ko_step_pct`，workflow #667、#666）

| 表上 KO降幅(%) | 說明書每期 KO% 固定往下降（現行版） |
|---|---|
| 大於 0 | 和說明書降幅比（依說明書顯示位數），每期 KO% 也逐期比（同 Stepdown） |
| 空白、`-` 等空值寫法或 0 | 視為不降（降幅 0）：說明書有降幅 → 不一致（和 CA Snowball 共用；workflow #670） |
| 負數、不是數字 | 轉人工覆核 |
| 表上沒有這欄 | 轉人工覆核 |

說明書 KO% 每期相同（降幅空白的 Snowball）沒有樣本：辨識交出不支援的範本版本，不跑上面的規則。

## 4. 允許值

| 欄 | 值 | 其他值 |
|---|---|---|
| 承作幣別 | `USD` | 其他幣別轉人工覆核、錯訊寫「待樣本驗證」 |
| 天期(月) | `12` | 其他轉人工覆核（待樣本驗證） |
| UL_1～UL_5 | 3 檔 | 其他檔數轉人工覆核（待樣本驗證） |
| Non-Call(月) | `1` | 其他轉人工覆核（待樣本驗證） |
| KO(%) | `100` | 其他轉人工覆核（待樣本驗證） |

最低申購金額照 SG FCN 的審查標準（`issuer.sg.min_amount_multiples`：USD 10 倍）。兩份樣本的最低申購 = 1 倍面額，照現行標準判不一致（同 SG BEN；SNOW-667-08，Yam 2026-12-03 決定維持，[核對規則](../rules/sg-snowball-check-rules.md) §9）。

## 5. 不核對的欄位

同 SG FCN §5（`期初定價` 只檢查是允許值；VWAP 列照 Issue #122）。

## 6. 試跑時發現的表上狀況（2026-12-03）

以資料庫匯出的商品總表 2 列（Product = Snowball、發行機構 SG）在本機試跑：參考條件表的值和說明書都一致（紅利、KO、KO 降幅、每期 KO%、KI、執行價、標的價格、日期）；表上沒有信用評等欄（舊版匯出）→ 保證機構評等轉人工覆核。其他判錯都是文件和審查標準的差異（[核對規則](../rules/sg-snowball-check-rules.md) §6）。

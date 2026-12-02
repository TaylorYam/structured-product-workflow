# 下單資料格式：BNP FCN_Stepdown（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #642）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [BNP FCN](bnp-fcn-reference.md) 相同的不重寫，本文件只寫 FCN_Stepdown 的差異

## 1. 結構

和 BNP FCN 相同（商品代號前 3 碼 `082`，`發行機構` 欄寫 `BNP`）。商品種類看 `Product` = `FCN_Stepdown`：辨識到的範本是 `bnp-zh-stepdown-pd`／`bnp-zh-stepdown-iis` 時，該列 Product 必須是 `FCN_Stepdown`；Product 是 `FCN_Stepdown`、文件卻是 BNP FCN 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `FCN_Stepdown` 含 `BNP`（workflow #642）。

## 2. 欄位對照（只列和 BNP FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/bnp-zh-stepdown.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `FCN_Stepdown` 才能用 Stepdown 範本（§1） |
| KO(%) | `ko_pct` | 第一章第 14 項日期表**第 1 列**（KO 第 1 期）的 `即期初價格之N.NN%`（BNP FCN 是第 11 項標的表自動提前贖回價格列） |
| KO降幅(%) | `ko_step_pct` | 日期表相鄰兩期的差（每期相同）；表上空白、`-`、0、負數、非數字 → 轉人工覆核（共用 `field.ko_step_pct`，#544） |
| （沒有單獨的欄） | `ko_levels` | 日期表每一期的百分比 = `KO(%)` − `KO降幅(%)` ×（期數 − 1） |
| UL_n_KO價 | `underlying_prices` 的 KO 價 | 第 1 期 KO 價 = 第 11 項期初價格 × 第 1 期 KO%，四捨五入（half-up）到 4 位（標的表沒有 KO 列） |

其他欄（代號、ISIN、幣別、面額、各日期、天期、K／KI %、KO／KI 型態、KO(memo)、Non-Call、標的、期初價格、執行價、下限價、期初定價、年利率、比價日）照 BNP FCN。

## 3. 允許值與 Stepdown 差異

| 欄 | 值 | 說明 |
|---|---|---|
| Product | `FCN_Stepdown` | 不分大小寫（共用） |
| KO降幅(%) | 大於 0 的數字 | BS1 是整數百分點 |
| KO(Freq)、KO(memo)、Non-Call | `P`；`Y`；`1` | BS1 是 P 型、記憶式、Non-Call 1；其他沒有樣本（範本不支援） |
| KI(Freq) | `AM` | BS1 是到期觀察；KI 每日、每期觀察與無 KI 沒有樣本（範本不支援） |
| 承作幣別 | 照 BNP FCN | BS1 是南非幣；其他幣別照 BNP FCN（審查標準幣別對照有的幣別照常核對，說明書幣別寫法不在對照表 → 轉人工覆核；workflow #659） |

## 4. 比價日填法

P 型照 BNP FCN：`比價日_{Non-Call}`～`比價日_{天期}` = 日期表每一期的自動提前贖回評價日（末期 = 期末評價日）。P 型本來就每一期都填，比價時第 n 期用第 n 期的 KO%（ADR 0033）。

## 5. 不核對的欄位

同 BNP FCN。

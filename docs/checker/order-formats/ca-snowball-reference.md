# 下單資料格式：CA Snowball／Snowball_Stepdown（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #666）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [CA FCN](ca-fcn-reference.md)、[CA FCN_Stepdown](ca-stepdown-reference.md) 相同的不重寫，本文件只寫 Snowball 的差異

## 1. 結構

和 CA FCN 相同（商品代號前 3 碼 `086`，`發行機構` 欄寫 `CA`）。商品種類看 `Product` = `Snowball` 或 `Snowball_Stepdown`：說明書辨識到的範本是 `ca-zh-snowball-pd`（投資人須知 `ca-zh-snowball-iis`）時，該列 Product 必須是這兩種之一；Product 是 Snowball 類、文件卻是其他 CA 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。兩種商品的說明書寫法相同，**KO 降幅的核法也不看 Product**（§3；Yam 2026-12-03 決定，workflow #670）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `Snowball`、`Snowball_Stepdown` 含 `CA`（workflow #666）。

## 2. 欄位對照（只列和 CA FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/ca-zh-snowball.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `Snowball` 或 `Snowball_Stepdown` 才能用 Snowball 範本（§1） |
| Coupon p.a. (%) | `coupon_pa_pct` | 16.(3) 基本假設 `自動提前出場紅利：x%(年化)` 的 x（年化紅利），比數值（比照 BEN；CA FCN 是年利率） |
| KO(%) | `ko_pct` | 第 9 項 KO 表**第 1 列**的自動提前出場價 % |
| KO降幅(%) | `ko_step_pct` | KO 表相鄰兩列的差（每期相同）；§3 |
| （沒有單獨的欄） | `ko_levels` | KO 表每一列的 % = `KO(%)` − `KO降幅(%)` ×（列號 − 1） |
| KO(Freq)、KO(memo) | `ko_observation`、`ko_memory` | `P`、記憶式（第 9 項 (a)） |
| UL_n_KO價 | `underlying_prices` 的 KO 價 | 期初訂價 × 第 1 期 KO%，四捨五入（half-up）到 4 位（價格表沒有 KO 欄） |
| 比價日_1～12 | `autocall_schedule` | §4 |

其他欄（代號、ISIN、幣別、面額、各日期、天期、K／KI %、KI 型態、Non-Call、標的、期初訂價、執行價、下限價、期初定價）照 CA FCN。

## 3. KO 降幅（不看 Product）

Snowball 就是降幅 0 的 Snowball_Stepdown（Yam 2026-12-03 決定，workflow #670、SNOW-02）：Product 寫 `Snowball` 或 `Snowball_Stepdown` 都照下表核（共用 `field.ko_step_pct`、`field.ko_levels`，`ProductRule.ko_step_zero_ok`）。

| 表上 `KO降幅(%)` | 核對 |
|---|---|
| 大於 0 的數字 | 說明書降幅 = 表上降幅、每期 KO% 逐期比；不同 → 不一致 |
| 空白、`-` 或 0 | **視為不降（降幅 0）**：說明書每期往下降 → `field.ko_step_pct` 與 `field.ko_levels` 判不一致，空白時訊息寫「KO 降幅空白：{Product} 視為不降（降幅 0）」 |
| 沒有這欄、負數、非數字 | 兩項都轉人工覆核 |

起單建檔時 `Snowball_Stepdown` 仍要填 KO 降幅（工作流程的必填欄不變），只有核對不分。

目前只有每期往下降的 CA Snowball 說明書有樣本；KO% 每期不降的說明書辨識時停在不支援的範本版本（範本規格 §1），所以 Snowball 降幅空白、說明書也不降的組合現在走不到核對。

## 4. 比價日填法

`比價日_m`（m = Non-Call～天期 − 1）= KO 表第 m − Non-Call + 1 列的自動提前出場觀察日；`比價日_{天期}` = 13.(4) 期末訂價日（範本規格 §2.2）。Non-Call = KO 表第 1 列的月數（樣本都是 1；KO 月份依 Non-Call，workflow #670）。表上已有值的格子照常比對，不同時判不一致、保留原值。

## 5. 允許值

| 欄 | 值 | 說明 |
|---|---|---|
| KO(Freq)、KO(memo)、Non-Call | `P`；`Y`；`1` | 兩份現行版樣本都是；非記憶式沒有樣本（範本不支援）；Non-Call ≠ 1 的 KO 月份與比價日照 Non-Call 讀，但沒有樣本，轉人工覆核（核對規則 §3.1） |
| KI(Freq) | `AM` | 兩份現行版樣本都是期末觀察；其他 KI 型態沒有樣本（範本不支援） |
| 承作幣別、天期、標的數 | `USD`、12、3 檔 | 其他值轉人工覆核，待樣本驗證（核對規則 §3.1） |

## 6. 不核對的欄位

同 CA FCN（`期初定價` 只檢查是允許值、`UL_n_Memo` 不核對等）。KO 表每列的累積紅利沒有對應欄，不核對。

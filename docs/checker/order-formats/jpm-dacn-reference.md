# 下單資料格式：JPM DACN（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #643）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [JPM 下單資料格式](jpm-fcn-reference.md)（FCN）相同的不重寫，本文件只寫 DACN 的差異

## 1. 結構

和 JPM FCN 相同（商品代號前 3 碼 `076`，`發行機構` 欄寫 `JPM`；支援樣態表照舊，KI 每期觀察是 JPM 的不支援樣態）。商品種類看 `Product` = `DACN`：辨識到的範本是 `jpm-zh-dacn-pd`／`jpm-zh-dacn-iis` 時，該列 Product 要是 `DACN`，反之亦然（`template.product_family`，共用）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `DACN` 加 `JPM`。DACN 沒有樣本的型態由範本專屬規則轉人工（[核對規則](../rules/jpm-dacn-check-rules.md) §3.1）。

探勘用的參考條件表：試跑時用同商品說明書整理一份只放本機的表（[核對規則](../rules/jpm-dacn-check-rules.md) §6）。

## 2. 欄位對照（只列和 JPM FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/jpm-zh-dacn.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `DACN` 才能用 DACN 範本（§1） |
| 配息門檻(%) | `coupon_barrier_pct` | 第 8 項 N1 定義比 `執行價` → 執行價 %。表上**沒有這欄**或**有這欄但該列空白或 `-`** → 拿說明書的配息門檻和 `K(%)` 比（共用 `field.coupon_barrier_pct`） |
| Non-Call(月) | `first_callable_period` | 同 JPM FCN（第 8 項 `自動提前出場評價日：於評價日(t)(t=k)…` 的 k）；另核 = 第 8 項保證期數 g |
| Coupon p.a. (%)、K(%)、KO／KI 各欄、各價格 | 同 JPM FCN | 同 JPM FCN（樣本：KO `D`、記憶式 `Y`（單一標的 `N`）、KI `-` 與 `AM`） |

配息門檻價格沒有表上欄位，說明書價格表也沒有另外一欄（配息門檻 = 執行價）。

## 3. 允許值與 DACN 差異

| 欄 | 值 | 說明 |
|---|---|---|
| Product | `DACN` | 不分大小寫（共用） |
| 配息門檻(%) | 數字（= `K(%)`） | 資料庫匯出的參考條件表 DACN 一定有值；舊總表、待建檔表可能沒有這欄 |
| KO(Freq) | `D` | 只有每日有樣本；`P` 沒有樣本（轉人工） |
| KO(memo) | `Y`；單一標的 `N` | 多標的非記憶式沒有樣本（轉人工） |
| KI(Freq) | `-`、`AM` | 無 KI 與到期觀察都有樣本；`D` 沒有樣本（轉人工）；`P`（MKI）是 JPM 的不支援樣態（停止條件核對、不能人工放行，workflow #386） |
| Non-Call(月) | `1` | = 保證期數 g；其他值沒有樣本（轉人工） |
| 計價幣別 | `USD`、`JPY` | 標的報價幣別要和計價幣別相同；其他幣別與 Quanto 沒有樣本（轉人工） |

## 4. 比價日填法

同 JPM FCN D 型（[JPM 下單資料格式](jpm-fcn-reference.md) §4）。

## 5. 不核對的欄位

同 JPM FCN §5。DACN 不追蹤每日計息（N1、N2、n、各期實際配息金額），沒有對應的欄位要核對（ADR 0030）。

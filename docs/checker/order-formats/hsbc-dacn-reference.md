# 下單資料格式：HSBC DACN（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #644）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [HSBC 下單資料格式](hsbc-fcn-reference.md)（FCN）相同的不重寫，本文件只寫 DACN 的差異

## 1. 結構

和 HSBC FCN 相同（商品代號前 3 碼 `325`，`發行機構` 欄寫 `HSBC`；支援樣態表照舊，KI 每期觀察是 HSBC 的不支援樣態）。商品種類看 `Product` = `DACN`：辨識到的範本是 `hsbc-zh-dacn-pd`／`hsbc-zh-dacn-iis` 時，該列 Product 要是 `DACN`，反之亦然（`template.product_family`，共用）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `DACN` 加 `HSBC`。DACN 沒有樣本的型態由範本專屬規則轉人工（[核對規則](../rules/hsbc-dacn-check-rules.md) §3.1）。

探勘用的參考條件表：試跑時用同商品說明書整理一份只放本機的表（[核對規則](../rules/hsbc-dacn-check-rules.md) §6）。

## 2. 欄位對照（只列和 HSBC FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/hsbc-zh-dacn.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `DACN` 才能用 DACN 範本（§1） |
| 配息門檻(%) | `coupon_barrier_pct` | 第 12 條(1) `區間下限價(即期初股價的B%)` 的 B（第 11 條(1) nt 比區間下限價）。表上**沒有這欄**或**有這欄但該列空白或 `-`** → 拿說明書的配息門檻和 `K(%)` 比（共用 `field.coupon_barrier_pct`） |
| Non-Call(月) | `first_callable_period` | 同 HSBC FCN（第 11 條(2) KO 起始期）；另核 = 第 11 條(1) 保證期數 g |
| Coupon p.a. (%)、K(%)、KO／KI 各欄、各價格 | 同 HSBC FCN | 同 HSBC FCN（樣本：KO `D`、記憶式 `Y` 與 `N`、KI `-`） |

區間下限價（配息門檻價格）沒有表上欄位；說明書第 12 條(1) 每列的區間下限價由範本專屬規則核對 = 期初股價 × B%（[核對規則](../rules/hsbc-dacn-check-rules.md) §3.4）。

## 3. 允許值與 DACN 差異

| 欄 | 值 | 說明 |
|---|---|---|
| Product | `DACN` | 不分大小寫（共用） |
| 配息門檻(%) | 數字 | 資料庫匯出的參考條件表 DACN 一定有值；舊總表、待建檔表可能沒有這欄（樣本的 B% = K%） |
| KO(Freq) | `D` | 只有每日有樣本；`P` 沒有樣本（轉人工） |
| KO(memo) | `Y`、`N` | 記憶式與非記憶式都有樣本 |
| KI(Freq) | `-` | 只有無 KI 有樣本；`AM`、`D` 沒有樣本（轉人工）；`P`（MKI）是 HSBC 的不支援樣態（停止條件核對、不能人工放行，workflow #386） |
| Non-Call(月) | `1` | = 保證期數 g；其他值沒有樣本（轉人工） |
| 計價幣別 | `USD` | 其他幣別沒有樣本（轉人工） |
| 標的數 | 4 | 其他檔數沒有樣本（轉人工） |

## 4. 比價日填法

同 HSBC FCN D 型（[HSBC 下單資料格式](hsbc-fcn-reference.md)）。

## 5. 不核對的欄位

同 HSBC FCN。DACN 不追蹤每日計息（nt、Nt、各期實際配息金額），沒有對應的欄位要核對（ADR 0030）。

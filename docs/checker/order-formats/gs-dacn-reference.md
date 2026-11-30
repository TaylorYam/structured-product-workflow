# 下單資料格式：GS DACN（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #601）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [GS 下單資料格式](gs-fcn-reference.md)（FCN）相同的不重寫，本文件只寫 DACN 的差異

## 1. 結構

和 GS FCN 相同（商品代號前 3 碼 `148`，`發行機構` 欄寫 `GS`；支援樣態表照舊，KO 每期觀察、KI 每期觀察、Non-Call = 天期是 GS 的不支援樣態）。商品種類看 `Product` = `DACN`：辨識到的範本是 `gs-zh-dacn-pd`／`gs-zh-dacn-iis` 時，該列 Product 必須是 `DACN`；Product 是 `DACN`、文件卻是 GS FCN 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `DACN` 加 `GS`。DACN 沒有樣本的型態由範本專屬規則轉人工（[核對規則](../rules/gs-dacn-check-rules.md) §3.1）。

探勘用的參考條件表：GD1 在私人雲端倉庫的商品總表（有 `配息門檻(%)` 欄）；GD2 是 2026-11 的新商品，總表沒有，試跑時另用同商品說明書整理一份只放本機的表（[核對規則](../rules/gs-dacn-check-rules.md) §6）。

## 2. 欄位對照（只列和 GS FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/gs-zh-dacn.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `DACN` 才能用 DACN 範本（§1） |
| 配息門檻(%) | `coupon_barrier_pct` | 第 14 項 `「應計執行價格(i)」…初始參考價格(i)之X%` 的 X（= 第 15 項價格表 `應計執行價格(i)` 表頭）。表上**沒有這欄**或**有這欄但該列空白或 `-`** → 拿說明書的配息門檻和 `K(%)` 比（共用 `field.coupon_barrier_pct`，同第一、二波 DACN） |
| Non-Call(月) | `first_callable_period` | 同 GS FCN（第 16 項 `自第k個觀察期間結束日` 的 k）；另核 = 第 9 項 (1)(a) 保證期數 g |
| Coupon p.a. (%)、K(%)、KO／KI 各欄、各價格 | 同 GS FCN | 同 GS FCN（樣本：KO `D`、記憶式 `Y`、KI `-` 與 `AM`） |

配息門檻價格（各檔應計執行價格）沒有表上欄位：說明書價格表的應計執行價格 = 初始參考價格 × 配息門檻 %（核對規則 §3.4）。

## 3. 允許值與 DACN 差異

| 欄 | 值 | 說明 |
|---|---|---|
| Product | `DACN` | 不分大小寫（共用） |
| 配息門檻(%) | 數字（樣本都 = `K(%)`） | 資料庫匯出的參考條件表 DACN 一定有值；舊總表、待建檔表可能沒有這欄 |
| KO(Freq) | `D` | 只有每日有樣本；`P` 是 GS 的不支援樣態 |
| KO(memo) | `Y` | 樣本都是記憶式；`N` 沒有樣本（轉人工） |
| KI(Freq) | `-`、`AM` | 無 KI 與到期觀察都有樣本；`D` 沒有樣本（轉人工）；`P`（MKI）是 GS 的不支援樣態（停止條件核對、不能人工放行，workflow #386） |
| Non-Call(月) | `1`、`2` | = 保證期數 g；GS FCN 的範圍（≥ 1、< 天期）照舊 |
| 計價幣別 | `USD` | 樣本都是美元；其他幣別沒有樣本（轉人工） |

## 4. 比價日填法

同 GS FCN D 型（[GS 下單資料格式](gs-fcn-reference.md) §4）：`比價日_{Non-Call}` = 觀察時程表第 Non-Call 期 `觀察期間結束日(含)`、`比價日_{天期}` = 評價日，其他寫 `-`（GD1 總表也只填這兩欄）。

## 5. 不核對的欄位

同 GS FCN §5。DACN 不追蹤每日計息（n、N、應計日、各期實際配息金額），沒有對應的欄位要核對（ADR 0030）。

## 6. 探勘時發現的表上狀況（2026-11-30）

- GD1 總表的天期、K／KI %、KI 型態、Non-Call、配息門檻和說明書相同；實作 PR 的試跑整列逐欄比對與比價日填法都通過（[核對規則](../rules/gs-dacn-check-rules.md) §6）。
- 總表的 `配息門檻(%)` = 說明書應計執行價格 % = `K(%)`。

# 下單資料格式：CA DACN（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #600）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [CA 下單資料格式](ca-fcn-reference.md)（FCN）相同的不重寫，本文件只寫 DACN 的差異

## 1. 結構

和 CA FCN 相同（商品代號前 3 碼 `086`，`發行機構` 欄寫 `CA`；支援樣態表照舊）。商品種類看 `Product` = `DACN`：辨識到的範本是 `ca-zh-dacn-pd`／`ca-zh-dacn-iis` 時，該列 Product 必須是 `DACN`；Product 是 `DACN`、文件卻是 CA FCN、FCN_Stepdown、BEN 或 Super Bull 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `DACN` 加 `CA`。DACN 沒有樣本的型態由範本專屬規則轉人工（[核對規則](../rules/ca-dacn-check-rules.md) §3.1）。

探勘用的參考條件表是私人雲端倉庫的舊總表（第一張工作表，只涵蓋 CD1）；CD2、CD3 是 2026-11 的新商品，舊總表沒有，試跑時另用同商品說明書整理一份只放本機的表（[核對規則](../rules/ca-dacn-check-rules.md) §6）。舊總表沒有 `配息門檻(%)` 欄。

## 2. 欄位對照（只列和 CA FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/ca-zh-dacn.md)） |
|---|---|---|
| Product | `product` | 不和說明書比；= `DACN` 才能用 DACN 範本（§1） |
| 配息門檻(%) | `coupon_barrier_pct` | 第 9 項 (2) 價格表 `執行價/配息觸發價 (期初訂價之X% )` 的 X（n 比配息觸發價）。表上**沒有這欄**（舊 Excel）或**有這欄但該列空白或 `-`** → 拿說明書的配息門檻和 `K(%)` 比（共用 `field.coupon_barrier_pct`，同第一、二波 DACN） |
| Coupon p.a. (%) | `coupon_pa_pct` | **說明書沒有年利率**（第 16 項沒有 `年化配息率`）：不和說明書直接比；配息表配息率 = 年利率 ÷ 12、情境一平均年化報酬率 = 年利率、投資人須知 `換算年利率為Y%` = 年利率（核對規則 §3.3、§3.7、§3.8；CA FCN 是和第 16 項年化配息率比） |
| K(%) | `strike_pct` | 價格表表頭 `執行價/配息觸發價 (期初訂價之X% )` |
| Non-Call(月) | `first_callable_period` | 同 CA FCN D 型（第 9 項 (b) `自動提前出場觀察日：自第k 個配息期結束日…` 的 k）；另核 = 第 9 項 (a) 保證期數 g |
| KO(Freq)／KO(memo)／KI(Freq)／KO(%)／KI(%)／各價格 | 同 CA FCN | 同 CA FCN（樣本：`D`、`Y`、KI `-` 與 `AM`） |

配息門檻價格 = 各標的執行價，沒有另外的表上欄位（核對規則 §3.4）。

## 3. 允許值與 DACN 差異

| 欄 | 值 | 說明 |
|---|---|---|
| Product | `DACN` | 不分大小寫（共用） |
| 配息門檻(%) | 數字（樣本都 = `K(%)`） | 資料庫匯出的參考條件表 DACN 一定有值；舊總表、待建檔表沒有這欄 |
| KO(Freq) | `D` | 只有每日有樣本；`P` 沒有樣本（轉人工） |
| KO(memo) | `Y` | 樣本都是記憶式；`N` 沒有樣本（轉人工） |
| KI(Freq) | `-`、`AM` | 無 KI 與到期觀察都有樣本；`D` 沒有樣本（轉人工）；`P`（MKI）是 CA 的不支援樣態（停止條件核對、不能人工放行，workflow #386） |
| Non-Call(月) | `1` | 樣本都是 1（= 保證期數）；其他值沒有樣本（轉人工） |
| 計價幣別 | `USD` | 樣本都是美元；其他幣別沒有樣本（轉人工） |

## 4. 比價日填法

同 CA FCN D 型（[CA 下單資料格式](ca-fcn-reference.md) §4）：`比價日_{Non-Call}` = 配息表第 Non-Call 期的 `配息期結束日`、`比價日_{天期}` = 期末訂價日（= 配息表末列結束日），其他寫 `-`。CD1 舊總表的比價日和這個填法相同。

## 5. 不核對的欄位

同 CA FCN §5（期初定價說明書沒寫，只檢查允許值）。DACN 不追蹤每日計息（n、N、區間累積配息觀察日、各期實際配息金額），沒有對應的欄位要核對（ADR 0030）。

## 6. 探勘時發現的表上狀況（2026-11-30）

- CD1 的舊總表欄位（代號、ISIN、面額、各日期、天期、K／KI／KO %、KO 型態、記憶式、KI、Non-Call、比價日、各標的代號與期初價格、年利率）和說明書一致；舊總表沒有評等欄（信用評等照 CA FCN 轉人工）。
- 舊總表的 `K(%)` 等於說明書的執行價 %（= 配息門檻）；表上沒有配息門檻欄，試跑時另做加欄、改錯版本（核對規則 §6）。

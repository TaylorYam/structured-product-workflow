# 下單資料格式：SG BEN（參考條件表）

- 設定檔：所有上手共用的 [`config/reference_sheet.toml`](../../../config/reference_sheet.toml)
- 狀態：已實作（workflow #637）。共用的版面、配對、回填規則見[參考條件表格式](reference-sheet.md)；和 [SG FCN 下單資料格式](sg-fcn-reference.md) 相同的不重寫，本文件只寫 BEN 的差異

## 1. 結構

和 SG FCN 相同（商品代號前 3 碼 `037`，`發行機構` 欄寫 `SG`）。商品種類看 `Product` = `BEN`：辨識到的範本是 `sg-zh-ben-pd`／`sg-zh-ben-iis` 時，該列 Product 必須是 `BEN`；Product 是 `BEN`、文件卻是 SG FCN 範本（或反過來）→ 商品種類不一致，轉人工覆核（共用 `template.product_family`）。

BEN 沿用 FCN 那組欄（ADR 0029）：`Coupon p.a. (%)` 存紅利、`Non-Call(月)` = 天期、比價日只放最終比價日；另有選填欄「參與率(%)」（#373）與「配息門檻(%)」（紅利門檻，#406）。

開放自動核對：`config/issuer_prefixes.toml` `[auto_check_products]` 的 `BEN` 加 `SG`（workflow #637）。

## 2. 欄位對照（只列和 SG FCN 不同的）

| Excel 欄 | 標準欄位 | 說明書來源（見[範本規格](../templates/sg-zh-ben.md)） |
|---|---|---|
| Product | — | `BEN`：決定能不能自動核對、選範本（商品種類一致）、Non-Call 規則（= 天期） |
| Coupon p.a. (%) | `coupon_pa_pct` | 紅利（不年化）：第 8 項 `紅利=X%` |
| 參與率(%) | `participation_pct` | 樣本都是 Digital：到期公式 `×(100%+紅利)` 推得 0（第 14 項 (3) 寫「本商品不適用」）。沒有這欄或空白 → 轉人工覆核（同 HSBC、MS、CA BEN） |
| 配息門檻(%) | `coupon_barrier_pct` | 紅利門檻：第 8 項 `門檻價：連結標的期初價格的X%`（不是由執行價推得）；共用規則 `field.coupon_barrier_pct` 和表上比，表上沒有這欄（舊 Excel）時和 `K(%)` 比，有這欄但空白或 `-` 轉人工覆核 |
| K(%) | `strike_pct` | 第 8 項 `執行價：連結標的期初價格的X%` |
| KO(%) | `ko_pct` | 說明書沒有 KO：不核對（同其他上手的 BEN，ADR 0029、#406） |
| KI(%) | `ki_pct` | 無 KI，表上必須是 `-` |
| KO(Freq) | `ko_observation` | 固定 `P` |
| KO(memo) | `ko_memory` | 固定 `N` |
| KI(Freq) | `ki_type` | 無 KI → `-` |
| Non-Call(月) | `first_callable_period` | = 天期 |
| 比價日_1～12 | `autocall_date_n` | 見 §4 |
| UL_n_KO價 | `underlying_n_ko_price` | 說明書沒有 KO 價：不核對 |
| UL_n_下限價 | `underlying_n_ki_price` | 無 KI，表上是 `-` 或空白 |

## 3. 允許值

| 欄 | 值 | 其他值 |
|---|---|---|
| 參與率(%) | `0`（Digital） | 和說明書不同 → 不一致；空白 → 轉人工覆核 |
| 承作幣別 | `USD`、`CNH` | 其他幣別轉人工覆核、錯訊寫「待樣本驗證」 |
| UL_1～UL_5 | 1 檔 | 2 檔以上轉人工覆核（待樣本驗證） |
| 配息門檻(%) | = `K(%)` | 說明書門檻價 % ≠ 執行價 % → 轉人工覆核（待樣本驗證） |
| KO(Freq)／KO(memo)／KI(Freq)／Non-Call(月) | `P`／`N`／`-`／= 天期 | 不一致 |

最低申購金額照 SG FCN 的審查標準（`issuer.sg.min_amount_multiples`：USD 10 倍、CNH 1 倍）。兩份美元樣本的最低申購 = 1 倍面額（SG FCN 美元是 10 倍），照現行標準判不一致（待 Yam 確認，[核對規則](../rules/sg-ben-check-rules.md) §9）。

## 4. 比價日填法

BEN Non-Call = 天期，照[參考條件表格式](reference-sheet.md) §4 的「Non-Call = 天期時只填最後一格」：`比價日_{天期}` = 第 12 項 (5) 最終評價日，其他格 `-`。例（虛構）：2 個月期 → `比價日_2` = 最終評價日，其餘 `-`。表上空白時通過後回填；有值時逐格比對，不同就不一致、保留原值（共用 `backfill.compare_dates`）。

## 5. 不核對的欄位

同 SG FCN §5（`期初定價` 只檢查是允許值；VWAP 列照 Issue #122）；另外 `KO(%)`、`UL_n_KO價` 不核對（§2）。

## 6. 試跑時發現的表上狀況（2026-12-02）

以資料庫匯出的商品總表 3 列（Product = BEN、發行機構 SG）在本機試跑：

- 1 列參與率是 100（Digital 應為 0）→ 判不一致（作業人員起單時用了預設值；待 Yam 確認是否請作業人員更正）。
- 1 列期初定價寫 `-`（不在允許值內）→ 轉人工覆核。
- 資料庫匯出的空值寫 `-`：ISIN 與比價日還沒回填的列，匯出成 `-` 時回填規則會當成有值比對；試跑把這兩種欄的 `-` 當成空白。

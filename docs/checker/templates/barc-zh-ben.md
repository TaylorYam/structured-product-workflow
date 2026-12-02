# 範本規格：巴克萊（Barclays）BEN 中文產品說明書（只做範本辨識）

> 現行上手／樣態限制見[支援範圍](../support-matrix.md)。本文件的樣本數、探勘結論與日期決策保留當時觀察，不代表目前所有交易或公司上線驗收都已通過。

- 範本代號：`barc-zh-ben-pd`
- 對應投資人須知範本：[`barc-zh-ben-iis`](barc-zh-ben-iis.md)；一檔商品一份說明書＋一份投資人須知（[ADR 0007](../adr/0007-iis-paired-with-term-sheet.md)）
- 依據：2026-12-02 對 1 對真實樣本（BB01，說明書與投資人須知成對）的探勘與 AGENT 螢光標記（workflow #645）。**開發者本人（Yam）與作業人員的螢光標記都先略過（待 Yam 確認）**
- 狀態：已實作範本辨識（workflow #645）。**只做辨識**（Yam 2026-12-02 決定）：認得出是 Barclays BEN 時一律交「不支援的範本版本」，轉人工、不能人工放行；不讀欄位、沒有核對規則（[核對規則](../rules/barc-ben-check-rules.md)）

> 真實樣本與擷取文字只放在被 Git 忽略的 `data/`。本文件不寫真實數值；樣本代號與真實商品代號的對照只存在本機（`data/tmp/barc_ben_645/sample_map.txt`）。

## 1. 文件特性

- 文字層 PDF，版面、章名、條號格式同 [BARC FCN 說明書](barc-zh-product-description.md)（`barc-zh-pd`）：封面兩欄、第一章條號 `n.`、子項 `(n)`。
- 和 BARC FCN 不同的地方（只記錄，不讀出）：
  - 名稱沒有「自動提前出場」：中文 `英商巴克萊銀行{天期}個月{幣別}計價連結股權結構型商品（不保本）（無擔保及無保證機構）`，英文 `{天期} Months {幣別} Digital Equity Linked Note issued by Barclays Bank PLC (unsecured and non-guaranteed)`。
  - 第 13 條沒有配息支付日、指定提前贖回事件子項（(1) 商品年期～(5) 到期日、(6) 評價日、(7) 附註及相關定義）。
  - 第 14 條 `本商品無配息。`
  - 第 15 條 (1)(a) 現金交割：最終價格 ≥ 執行價格時給付 `每單位商品面額 × (100% + 紅利票息)`，下一行 `其中紅利票息 = X%`；(b) 實物交割：< 執行價格時交付最終實物贖回權益；價格表只有最初價格、執行價格兩欄；(2) `參與率：0.00%`。
  - 第 16 條 (3) 三個情境（有利、一般、最差）。

## 2. 型態

| 型態 | 樣本 | 處理 |
|---|---|---|
| Digital（參與率 0）、單一標的、美元 | BB01 | 辨識為 Barclays BEN → 不支援的範本版本（只做辨識） |
| 一般 BEN（有參與率）、多標的、非美元 | 沒有 | 寫法未知。有「紅利票息」時同上；沒有時落到 BARC FCN 範本（名稱、第 13 條對不上 → 範本不符），一樣轉人工 |

## 3. 範本辨識（`parsers/barc_ben.py`）

| 條件 | 內容 |
|---|---|
| 1. BARC 骨架 | 第 1 頁有「中文產品說明書」；封面「發行機構」含 `Barclays Bank PLC`；有「第一章 商品基本資料」 |
| 2. 商品家族標記 | 全文（去空白）有 `紅利票息` |

- 1、2 都成立 → 不支援的範本版本（`DetectionResult.unsupported`，錯訊「Barclays BEN 目前只做範本辨識（樣本只有 1 份），還沒有核對規則」）。本範本永遠不交 `matched`（`Template.detect_only`）。
- 2 成立、1 不成立 → `claimed`：同上手停在本範本、不退回 BARC FCN 範本（範本不符，轉人工）。
- 2 不成立 → 不是本範本，照 BARC DACN → Stepdown → FCN 辨識。
- 本範本排在 BARC 範本清單最前面（BEN → DACN → Stepdown → FCN）。
- 標記的依據：本機 172 份 BARC FCN、FCN_Express、DACN、FCN_Stepdown 說明書與投資人須知，以及 114 份其他上手 BEN，都沒有「紅利票息」；BB01 兩份都有。

## 4. 探勘結論（2026-12-02）

- 改之前：BB01 說明書範本不符（BARC FCN、DACN、Stepdown 都因名稱與第 13 條子項不符）；投資人須知**被 BARC FCN_Stepdown 投資人須知範本認走**（BARC FCN 投資人須知範本也命中）。
- 改之後：兩份都辨識為 Barclays BEN，交不支援的範本版本；其他本機樣本的辨識結果都不變（回歸掃描）。

## 5. 樣本總表

| 代號 | 型態 | 標的數 | 計價 | 辨識 |
|---|---|---|---|---|
| BB01 | Digital | 1 | 美元 | `barc-zh-ben-pd` 不支援的範本版本 |
